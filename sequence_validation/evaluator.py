"""Core candidate sequence evaluator providing validation, reference comparison, composition, and biophysical profiling."""
import hashlib
import math
import logging
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import List, Dict, Set, Optional, Any, Union, Tuple

from Bio import Align
from Bio.Align import substitution_matrices
from Bio.SeqUtils.ProtParam import ProteinAnalysis

from sequence_validation.models import (
    CandidateSequenceEvaluation,
    SequenceEvaluationBatchResult,
    AlignmentResult,
    SubstitutionDetail,
    InsertionDetail,
    DeletionDetail,
    PhysicochemicalMetrics,
    CollectionPositionFrequency,
)
from sequence_validation.exceptions import (
    SequenceEvaluationError,
    InvalidSequenceValidationError,
    AlignmentEvaluationError,
    PhysicochemicalCalculationError,
)

logger = logging.getLogger(__name__)

CANONICAL_AMINO_ACIDS: Set[str] = set("ACDEFGHIKLMNPQRSTVWY")
CANONICAL_ALPHABET_ORDER: str = "ACDEFGHIKLMNPQRSTVWY"
AMBIGUOUS_AMINO_ACIDS: Set[str] = set("BZXJ")


def derive_candidate_id(sequence: str) -> str:
    """Derives a deterministic SHA-256 candidate identifier (12 hex chars)."""
    return f"cand_{hashlib.sha256(sequence.encode('utf-8')).hexdigest()[:12]}"


class CandidateSequenceEvaluator:
    """
    Evaluator for protein design candidate sequences.
    
    Provides:
    1. Strict sequence validation against canonical 20-amino-acid alphabet.
    2. Global pairwise alignment and mutation mapping against target reference sequence.
    3. Integration with PDB residue coordinate mappings (resseq, icode, chain).
    4. Canonical amino acid composition and positional frequency analysis.
    5. In silico physicochemical descriptors (MW, GRAVY, pI, Instability Index).
    6. Complete preservation of generator-specific scores and provenance.
    """

    def __init__(self, gap_open: float = -10.0, gap_extend: float = -0.5):
        """
        Initializes the sequence evaluator with Biopython PairwiseAligner and BLOSUM62.
        
        Args:
            gap_open: Penalty for opening a gap in alignment.
            gap_extend: Penalty for extending a gap in alignment.
        """
        self.gap_open = gap_open
        self.gap_extend = gap_extend
        self._aligner = Align.PairwiseAligner()
        self._aligner.mode = "global"
        self._substitution_matrix = substitution_matrices.load("BLOSUM62")
        self._aligner.substitution_matrix = self._substitution_matrix
        self._aligner.open_gap_score = gap_open
        self._aligner.extend_gap_score = gap_extend
        self._s4pred_predictor: Optional[Any] = None

    def _get_s4pred_predictor(self) -> Any:
        """Lazily initializes and returns the S4PRED secondary structure predictor."""
        if self._s4pred_predictor is None:
            from sequence_generation.s4pred import S4PREDPredictor
            pred = S4PREDPredictor()
            pred.load_model()
            self._s4pred_predictor = pred
        return self._s4pred_predictor

    def validate_sequence(self, sequence: Any) -> Tuple[bool, List[str], str]:
        """
        Validates raw candidate sequence for type, emptiness, whitespace, and alphabet.
        
        Rules:
        - Must be a non-empty string.
        - Surrounding whitespace is stripped; internal whitespace is strictly rejected.
        - Characters must strictly belong to the 20 canonical amino acids.
        - Ambiguous symbols ('B', 'Z', 'J', 'X') are detected and rejected.
        - Non-amino acid characters (numbers, punctuation, symbols) are rejected.
        
        Args:
            sequence: Raw sequence object.
            
        Returns:
            Tuple of (is_valid: bool, errors: List[str], cleaned_sequence: str)
        """
        errors: List[str] = []
        if sequence is None:
            return False, ["Sequence is None; string expected."], ""

        if not isinstance(sequence, str):
            return False, [f"Sequence must be a string, got {type(sequence).__name__}."], ""

        stripped = sequence.strip()
        if not stripped:
            return False, ["Sequence is empty or contains only whitespace."], ""

        if any(c.isspace() for c in stripped):
            errors.append("Sequence contains internal whitespace; rejected to prevent silent sequence corruption.")

        uppercase_seq = stripped.upper()

        # Check for ambiguous amino acids specifically
        ambiguous_found = sorted(set(uppercase_seq).intersection(AMBIGUOUS_AMINO_ACIDS))
        if ambiguous_found:
            errors.append(f"Sequence contains ambiguous amino acid symbol(s): {ambiguous_found}.")

        # Check for any non-canonical characters
        invalid_chars = sorted(set(uppercase_seq) - CANONICAL_AMINO_ACIDS)
        if invalid_chars:
            errors.append(
                f"Sequence contains non-canonical character(s): {invalid_chars}. "
                f"Only the 20 standard canonical amino acids ({CANONICAL_ALPHABET_ORDER}) are accepted."
            )

        is_valid = (len(errors) == 0)
        return is_valid, errors, uppercase_seq

    def calculate_composition(self, sequence: str) -> Tuple[Dict[str, int], Dict[str, float]]:
        """
        Calculates canonical amino acid counts and percentages for a sequence.
        
        Args:
            sequence: Cleaned uppercase amino acid sequence.
            
        Returns:
            Tuple of (counts_dict, percentages_dict) across the 20 canonical amino acids.
        """
        counts = {aa: 0 for aa in CANONICAL_ALPHABET_ORDER}
        raw_counts = Counter(sequence)
        for aa in CANONICAL_ALPHABET_ORDER:
            counts[aa] = raw_counts.get(aa, 0)

        seq_len = len(sequence)
        percentages: Dict[str, float] = {}
        if seq_len > 0:
            for aa in CANONICAL_ALPHABET_ORDER:
                percentages[aa] = round((counts[aa] / seq_len) * 100.0, 4)
        else:
            percentages = {aa: 0.0 for aa in CANONICAL_ALPHABET_ORDER}

        return counts, percentages

    def calculate_physicochemical_properties(
        self, sequence: str
    ) -> PhysicochemicalMetrics:
        """
        Calculates theoretical physicochemical descriptors via Biopython ProtParam.
        
        Descriptors:
        - Molecular Weight (Da): polypeptide molecular weight with terminal H2O.
        - GRAVY: Grand Average of Hydropathy on Kyte & Doolittle scale.
        - Isoelectric Point (pI): theoretical pH of zero net electrical charge.
        - Instability Index: Guruprasad et al. statistical stability index.
        
        Args:
            sequence: Validated uppercase canonical amino acid sequence.
            
        Returns:
            PhysicochemicalMetrics instance with calculation status and values.
        """
        if not sequence:
            return PhysicochemicalMetrics(
                status="failed",
                error_message="Cannot compute physicochemical properties for empty sequence."
            )

        # Validate that all characters are canonical before ProtParam execution
        non_canonical = set(sequence) - CANONICAL_AMINO_ACIDS
        if non_canonical:
            return PhysicochemicalMetrics(
                status="unsupported",
                error_message=f"ProtParam requires canonical amino acids; found unsupported: {sorted(non_canonical)}."
            )

        try:
            analysis = ProteinAnalysis(sequence)
            mw = round(analysis.molecular_weight(), 3)
            gravy = round(analysis.gravy(), 3)
            p_i = round(analysis.isoelectric_point(), 4)
            instability = round(analysis.instability_index(), 3)

            return PhysicochemicalMetrics(
                molecular_weight_da=mw,
                gravy=gravy,
                isoelectric_point=p_i,
                instability_index=instability,
                status="calculated",
            )
        except Exception as err:
            logger.warning("Error calculating physicochemical properties: %s", str(err))
            return PhysicochemicalMetrics(
                status="failed",
                error_message=str(err)
            )

    def align_to_reference(
        self,
        candidate_sequence: str,
        reference_sequence: str,
        residue_mappings: Optional[Any] = None,
        chain_id: Optional[str] = None,
    ) -> AlignmentResult:
        """
        Performs global pairwise alignment against the reference sequence and maps mutations.
        
        Preserves distinction between:
        - reference sequence index (0-indexed)
        - candidate sequence index (0-indexed)
        - original PDB residue sequence number (resseq)
        - original PDB insertion code (icode)
        - PDB chain ID
        
        Args:
            candidate_sequence: Validated candidate amino acid sequence.
            reference_sequence: Validated reference amino acid sequence.
            residue_mappings: Optional ResidueMapper instance or List[ResidueMapping].
            chain_id: Optional target chain ID.
            
        Returns:
            AlignmentResult with substitutions, indels, identity, and similarity.
        """
        ref_clean = reference_sequence.strip().upper()
        cand_clean = candidate_sequence.strip().upper()

        if not ref_clean:
            raise AlignmentEvaluationError("Reference sequence cannot be empty.")
        if not cand_clean:
            raise AlignmentEvaluationError("Candidate sequence cannot be empty.")

        ref_len = len(ref_clean)

        # Build mapping lookup helper
        mapper_by_idx: Dict[int, Any] = {}
        if residue_mappings is not None:
            if hasattr(residue_mappings, "get_by_sequence_index"):
                # ResidueMapper instance
                for i in range(ref_len):
                    m = residue_mappings.get_by_sequence_index(i)
                    if m is not None:
                        mapper_by_idx[i] = m
            elif isinstance(residue_mappings, list):
                # List of ResidueMapping objects
                for m in residue_mappings:
                    if hasattr(m, "sequence_index"):
                        mapper_by_idx[m.sequence_index] = m

        try:
            alignments = self._aligner.align(ref_clean, cand_clean)
            if not alignments:
                raise AlignmentEvaluationError("Pairwise alignment produced no valid alignments.")
            top_aln = alignments[0]
        except Exception as err:
            raise AlignmentEvaluationError(f"Pairwise alignment failed: {str(err)}") from err

        ref_aligned = str(top_aln[0])
        cand_aligned = str(top_aln[1])

        curr_ref_idx = 0
        curr_cand_idx = 0
        matches = 0
        conservative_subs = 0
        substitutions: List[SubstitutionDetail] = []
        insertions: List[InsertionDetail] = []
        deletions: List[DeletionDetail] = []
        aligned_ref_positions = 0

        for col in range(len(ref_aligned)):
            r_char = ref_aligned[col]
            c_char = cand_aligned[col]

            if r_char == "-" and c_char != "-":
                # Insertion in candidate
                insertions.append(
                    InsertionDetail(
                        cand_index=curr_cand_idx,
                        cand_aa=c_char,
                        aligned_ref_index=curr_ref_idx if curr_ref_idx < ref_len else ref_len - 1,
                    )
                )
                curr_cand_idx += 1

            elif r_char != "-" and c_char == "-":
                # Deletion in candidate (present in reference, absent in candidate)
                m = mapper_by_idx.get(curr_ref_idx)
                pdb_num = getattr(m, "pdb_resseq", None) if m else None
                pdb_ic = getattr(m, "pdb_icode", " ") if m else " "
                deletions.append(
                    DeletionDetail(
                        ref_index=curr_ref_idx,
                        ref_aa=r_char,
                        pdb_resseq=pdb_num,
                        pdb_icode=pdb_ic,
                        chain_id=chain_id,
                    )
                )
                curr_ref_idx += 1

            elif r_char != "-" and c_char != "-":
                # Aligned pair
                aligned_ref_positions += 1
                if r_char == c_char:
                    matches += 1
                else:
                    # Substitution
                    score = None
                    if (r_char, c_char) in self._substitution_matrix:
                        score = float(self._substitution_matrix[r_char, c_char])
                    is_cons = (score is not None and score > 0.0)
                    if is_cons:
                        conservative_subs += 1

                    m = mapper_by_idx.get(curr_ref_idx)
                    pdb_num = getattr(m, "pdb_resseq", None) if m else None
                    pdb_ic = getattr(m, "pdb_icode", " ") if m else " "

                    # Construct standard mutation code
                    if pdb_num is not None:
                        ic_str = f"^{pdb_ic.strip()}" if pdb_ic and pdb_ic.strip() else ""
                        code_str = f"{r_char}{pdb_num}{ic_str}{c_char}"
                    else:
                        code_str = f"{r_char}[{curr_ref_idx}]{c_char}"

                    substitutions.append(
                        SubstitutionDetail(
                            ref_index=curr_ref_idx,
                            cand_index=curr_cand_idx,
                            ref_aa=r_char,
                            cand_aa=c_char,
                            pdb_resseq=pdb_num,
                            pdb_icode=pdb_ic,
                            chain_id=chain_id,
                            is_conservative=is_cons,
                            blosum62_score=score,
                            code=code_str,
                        )
                    )

                curr_ref_idx += 1
                curr_cand_idx += 1

        seq_identity = round(matches / ref_len, 4) if ref_len > 0 else 0.0
        seq_similarity = round((matches + conservative_subs) / ref_len, 4) if ref_len > 0 else 0.0
        coverage = round(aligned_ref_positions / ref_len, 4) if ref_len > 0 else 0.0

        return AlignmentResult(
            alignment_method="Biopython PairwiseAligner (BLOSUM62)",
            alignment_score=round(float(top_aln.score), 2),
            sequence_identity=seq_identity,
            sequence_similarity=seq_similarity,
            alignment_coverage=coverage,
            num_matches=matches,
            num_substitutions=len(substitutions),
            num_insertions=len(insertions),
            num_deletions=len(deletions),
            substitutions=substitutions,
            insertions=insertions,
            deletions=deletions,
            formatted_alignment=format(top_aln),
        )

    def evaluate_candidate(
        self,
        candidate: Union[str, Any],
        reference_sequence: Optional[str] = None,
        reference_sequence_id: Optional[str] = None,
        residue_mappings: Optional[Any] = None,
        chain_id: Optional[str] = None,
        candidate_id: Optional[str] = None,
        predict_secondary_structure: bool = False,
    ) -> CandidateSequenceEvaluation:
        """
        Executes comprehensive sequence evaluation for an individual candidate.
        
        Args:
            candidate: Candidate sequence string OR CandidateRecord instance.
            reference_sequence: Optional target reference sequence for alignment.
            reference_sequence_id: Optional reference structure or sequence identifier.
            residue_mappings: Optional ResidueMapper or list of ResidueMapping.
            chain_id: Optional target chain ID.
            candidate_id: Explicit candidate ID override if string passed.
            predict_secondary_structure: If True, executes S4PRED secondary structure prediction.
            
        Returns:
            CandidateSequenceEvaluation instance.
        """
        raw_sequence: str = ""
        source_models: List[str] = []
        model_scores: Dict[str, Optional[float]] = {}
        provenance_params: Dict[str, Any] = {}

        # 1. Extract sequence and metadata if candidate is CandidateRecord or dict
        if isinstance(candidate, str):
            raw_sequence = candidate
            cand_id = candidate_id or derive_candidate_id(raw_sequence)
        elif hasattr(candidate, "sequence"):
            raw_sequence = candidate.sequence
            cand_id = getattr(candidate, "candidate_id", None) or derive_candidate_id(raw_sequence)
            source_models = list(getattr(candidate, "source_models", []))
            model_scores = dict(getattr(candidate, "model_scores", {}))
        elif isinstance(candidate, dict):
            raw_sequence = candidate.get("sequence", "")
            cand_id = candidate.get("candidate_id") or derive_candidate_id(raw_sequence)
            source_models = list(candidate.get("source_models", []))
            model_scores = dict(candidate.get("model_scores", {}))
        else:
            raw_sequence = str(candidate)
            cand_id = candidate_id or derive_candidate_id(raw_sequence)

        # 2. Validation
        is_valid, validation_errors, cleaned_sequence = self.validate_sequence(raw_sequence)

        metric_status: Dict[str, str] = {
            "validation": "valid" if is_valid else "invalid",
            "composition": "calculated" if is_valid else "skipped",
            "physicochemical": "calculated" if is_valid else "skipped",
            "alignment": "skipped",
        }

        eval_id = f"eval_{cand_id}_{int(datetime.now(timezone.utc).timestamp())}"

        # 3. Composition
        counts: Dict[str, int] = {}
        percentages: Dict[str, float] = {}
        if is_valid:
            counts, percentages = self.calculate_composition(cleaned_sequence)

        # 4. Physicochemical properties
        physico_metrics: Optional[PhysicochemicalMetrics] = None
        if is_valid:
            physico_metrics = self.calculate_physicochemical_properties(cleaned_sequence)
            metric_status["physicochemical"] = physico_metrics.status

        # 5. Reference alignment (if reference sequence supplied)
        alignment_result: Optional[AlignmentResult] = None
        if is_valid and reference_sequence:
            try:
                alignment_result = self.align_to_reference(
                    candidate_sequence=cleaned_sequence,
                    reference_sequence=reference_sequence,
                    residue_mappings=residue_mappings,
                    chain_id=chain_id,
                )
                metric_status["alignment"] = "calculated"
            except Exception as err:
                logger.warning("Alignment to reference failed: %s", str(err))
                metric_status["alignment"] = f"failed: {str(err)}"

        # 6. S4PRED secondary structure prediction (if requested)
        secondary_structure_result = None
        if is_valid and predict_secondary_structure:
            try:
                predictor = self._get_s4pred_predictor()
                secondary_structure_result = predictor.predict_sequence(
                    sequence=cleaned_sequence,
                    candidate_id=cand_id,
                    source_models=source_models,
                )
                metric_status["secondary_structure"] = "calculated"
            except Exception as err:
                logger.warning("S4PRED secondary structure prediction failed: %s", str(err))
                metric_status["secondary_structure"] = f"failed: {str(err)}"

        return CandidateSequenceEvaluation(
            evaluation_id=eval_id,
            candidate_id=cand_id,
            sequence=cleaned_sequence if is_valid else raw_sequence,
            sequence_length=len(cleaned_sequence) if is_valid else len(raw_sequence),
            validation_status="valid" if is_valid else "invalid",
            validation_errors=validation_errors,
            reference_sequence_id=reference_sequence_id,
            reference_sequence=reference_sequence,
            alignment=alignment_result,
            amino_acid_counts=counts,
            amino_acid_percentages=percentages,
            physicochemical_properties=physico_metrics,
            secondary_structure=secondary_structure_result,
            source_models=source_models,
            model_scores=model_scores,
            metric_status=metric_status,
            calculation_metadata={
                "gap_open": self.gap_open,
                "gap_extend": self.gap_extend,
                "substitution_matrix": "BLOSUM62",
            },
        )

    def evaluate_batch(
        self,
        candidates: List[Union[str, Any]],
        reference_sequence: Optional[str] = None,
        structure_id: Optional[str] = None,
        selected_chain: Optional[str] = None,
        residue_mappings: Optional[Any] = None,
        predict_secondary_structure: bool = False,
    ) -> SequenceEvaluationBatchResult:
        """
        Evaluates a collection of candidate sequences with fault-isolation and collection statistics.
        
        Args:
            candidates: List of candidate strings or CandidateRecord objects.
            reference_sequence: Optional target reference sequence.
            structure_id: Optional target PDB structure ID.
            selected_chain: Optional target chain ID.
            residue_mappings: Optional ResidueMapper or list of ResidueMapping.
            
        Returns:
            SequenceEvaluationBatchResult containing individual evaluations, position frequencies,
            and aggregate population metrics.
        """
        evaluations: List[CandidateSequenceEvaluation] = []
        valid_evaluations: List[CandidateSequenceEvaluation] = []
        invalid_count = 0

        for cand in candidates:
            try:
                eval_record = self.evaluate_candidate(
                    candidate=cand,
                    reference_sequence=reference_sequence,
                    reference_sequence_id=structure_id,
                    residue_mappings=residue_mappings,
                    chain_id=selected_chain,
                    predict_secondary_structure=predict_secondary_structure,
                )
                evaluations.append(eval_record)
                if eval_record.validation_status == "valid":
                    valid_evaluations.append(eval_record)
                else:
                    invalid_count += 1
            except Exception as err:
                logger.error("Unexpected candidate evaluation crash: %s", str(err))
                # Isolate failure: record as invalid candidate
                invalid_count += 1
                seq_str = cand.sequence if hasattr(cand, "sequence") else str(cand)
                cand_id = getattr(cand, "candidate_id", None) or derive_candidate_id(seq_str)
                evaluations.append(
                    CandidateSequenceEvaluation(
                        evaluation_id=f"eval_err_{cand_id}",
                        candidate_id=cand_id,
                        sequence=seq_str,
                        sequence_length=len(seq_str),
                        validation_status="invalid",
                        validation_errors=[f"Fatal evaluation error: {str(err)}"],
                    )
                )

        total_count = len(evaluations)
        valid_count = len(valid_evaluations)
        unique_sequences = {e.sequence for e in valid_evaluations}
        unique_count = len(unique_sequences)

        # Collection-wide position-wise frequencies
        position_frequencies: List[CollectionPositionFrequency] = []
        if valid_evaluations:
            # Check if all valid candidates have uniform length matching reference or uniform among themselves
            lengths = {e.sequence_length for e in valid_evaluations}
            if len(lengths) == 1:
                L = lengths.pop()
                mapper_by_idx: Dict[int, Any] = {}
                if residue_mappings is not None:
                    if hasattr(residue_mappings, "get_by_sequence_index"):
                        for i in range(L):
                            m = residue_mappings.get_by_sequence_index(i)
                            if m:
                                mapper_by_idx[i] = m
                    elif isinstance(residue_mappings, list):
                        for m in residue_mappings:
                            if hasattr(m, "sequence_index"):
                                mapper_by_idx[m.sequence_index] = m

                for pos in range(L):
                    pos_residues = [e.sequence[pos] for e in valid_evaluations]
                    counter = Counter(pos_residues)
                    freqs = {aa: round(counter.get(aa, 0) / valid_count, 4) for aa in CANONICAL_ALPHABET_ORDER}
                    consensus_aa, _ = counter.most_common(1)[0]

                    # Shannon entropy H = - sum(p * log2(p))
                    entropy = 0.0
                    for p in freqs.values():
                        if p > 0.0:
                            entropy -= p * math.log2(p)

                    m = mapper_by_idx.get(pos)
                    pdb_num = getattr(m, "pdb_resseq", None) if m else None
                    pdb_ic = getattr(m, "pdb_icode", " ") if m else " "
                    ref_aa = reference_sequence[pos] if (reference_sequence and pos < len(reference_sequence)) else None

                    position_frequencies.append(
                        CollectionPositionFrequency(
                            position=pos,
                            pdb_resseq=pdb_num,
                            pdb_icode=pdb_ic,
                            chain_id=selected_chain,
                            reference_aa=ref_aa,
                            counts={aa: counter.get(aa, 0) for aa in CANONICAL_ALPHABET_ORDER},
                            frequencies=freqs,
                            consensus_aa=consensus_aa,
                            shannon_entropy=round(entropy, 4),
                        )
                    )

        # Collection diversity: average pairwise sequence divergence
        collection_diversity: Optional[float] = None
        unique_list = list(unique_sequences)
        if len(unique_list) > 1:
            divergence_sum = 0.0
            pair_count = 0
            for i in range(len(unique_list)):
                for j in range(i + 1, len(unique_list)):
                    s1 = unique_list[i]
                    s2 = unique_list[j]
                    max_len = max(len(s1), len(s2))
                    if max_len > 0:
                        min_len = min(len(s1), len(s2))
                        diff = sum(1 for k in range(min_len) if s1[k] != s2[k]) + abs(len(s1) - len(s2))
                        divergence_sum += diff / max_len
                        pair_count += 1
            if pair_count > 0:
                collection_diversity = round(divergence_sum / pair_count, 4)
        elif len(unique_list) == 1:
            collection_diversity = 0.0

        # Aggregate summary metrics
        mean_identity: Optional[float] = None
        identities = [
            e.alignment.sequence_identity
            for e in valid_evaluations
            if e.alignment and e.alignment.sequence_identity is not None
        ]
        if identities:
            mean_identity = round(sum(identities) / len(identities), 4)

        mws = [
            e.physicochemical_properties.molecular_weight_da
            for e in valid_evaluations
            if e.physicochemical_properties and e.physicochemical_properties.molecular_weight_da is not None
        ]
        mean_mw = round(sum(mws) / len(mws), 3) if mws else None

        gravys = [
            e.physicochemical_properties.gravy
            for e in valid_evaluations
            if e.physicochemical_properties and e.physicochemical_properties.gravy is not None
        ]
        mean_gravy = round(sum(gravys) / len(gravys), 3) if gravys else None

        pis = [
            e.physicochemical_properties.isoelectric_point
            for e in valid_evaluations
            if e.physicochemical_properties and e.physicochemical_properties.isoelectric_point is not None
        ]
        mean_pi = round(sum(pis) / len(pis), 4) if pis else None

        instabilities = [
            e.physicochemical_properties.instability_index
            for e in valid_evaluations
            if e.physicochemical_properties and e.physicochemical_properties.instability_index is not None
        ]
        mean_instability = round(sum(instabilities) / len(instabilities), 3) if instabilities else None

        # Aggregate secondary structure summary if requested
        sec_struct_summary = None
        if predict_secondary_structure and valid_count > 0:
            valid_ss = [
                e.secondary_structure for e in valid_evaluations
                if e.secondary_structure is not None and getattr(e.secondary_structure, "status", None) == "calculated"
            ]
            if valid_ss:
                sec_struct_summary = {
                    "mean_helix_percentage": round(sum(s.helix_percentage for s in valid_ss) / len(valid_ss), 2),
                    "mean_strand_percentage": round(sum(s.strand_percentage for s in valid_ss) / len(valid_ss), 2),
                    "mean_coil_percentage": round(sum(s.coil_percentage for s in valid_ss) / len(valid_ss), 2),
                    "mean_confidence": round(sum(s.mean_confidence for s in valid_ss) / len(valid_ss), 2),
                    "total_evaluated": len(valid_ss),
                }

        batch_id = f"batch_{int(datetime.now(timezone.utc).timestamp())}_{total_count}"

        return SequenceEvaluationBatchResult(
            batch_id=batch_id,
            structure_id=structure_id,
            selected_chain=selected_chain,
            reference_sequence=reference_sequence,
            reference_sequence_length=len(reference_sequence) if reference_sequence else None,
            total_candidates=total_count,
            valid_candidates=valid_count,
            invalid_candidates=invalid_count,
            unique_candidates=unique_count,
            evaluations=evaluations,
            position_wise_frequencies=position_frequencies,
            collection_diversity=collection_diversity,
            mean_identity_to_reference=mean_identity,
            mean_molecular_weight=mean_mw,
            mean_gravy=mean_gravy,
            mean_isoelectric_point=mean_pi,
            mean_instability_index=mean_instability,
            secondary_structure_summary=sec_struct_summary,
        )
