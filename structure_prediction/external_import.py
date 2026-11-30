"""External structure import adapter for IPDP-2 structure prediction framework."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import itertools
import json
import math
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional, Tuple, Union
import uuid

from Bio.Align import PairwiseAligner
import numpy as np

from structure_evaluation.exceptions import StructureParsingError, StructureValidationError
from structure_evaluation.models import StructureRecord
from structure_evaluation.structure_parser import StructureParser
from structure_prediction.base_adapter import BaseStructurePredictionAdapter
from structure_prediction.exceptions import (
    AlignmentAmbiguityError,
    AmbiguousChainError,
    InvalidPredictionRequestError,
    PAEValidationError,
    PredictionOutputValidationError,
    SequenceStructureMismatchError,
    StructureFileNotFoundError,
    UnsupportedSequenceError,
)
from structure_prediction.models import (
    ConfidenceMetadata,
    ConfidenceProvenance,
    ConfidenceSource,
    PAEIndexingConvention,
    PAEResidueMappingEntry,
    StructurePredictionRequest,
    StructurePredictionResult,
    StructurePredictorCapabilities,
)
from structure_prediction.pae_mapping import map_pae_to_residues
from structure_prediction.plddt_scaling import (
    validate_canonical_plddt_b_factors,
    validate_scale_metadata,
)


def validate_pae_matrix_file(
    pae_path: Union[Path, str],
    expected_lengths: Optional[List[int]] = None,
) -> np.ndarray:
    """
    Validates a sidecar Predicted Aligned Error (PAE) matrix file (JSON or NPY format).

    Performs rigorous checks:
    - File existence on disk
    - File readability and valid format
    - Numeric 2D square matrix (L x L)
    - All elements finite (strictly rejecting NaN, +inf, -inf)
    - All elements non-negative (>= 0.0)
    - Length correspondence against expected candidate / structure residue counts

    Note:
    Matrix symmetry is NOT enforced because AlphaFold2 / ColabFold PAE is fundamentally
    asymmetric (error at position x when aligned on position y differs from error at y aligned on x).

    Raises:
        StructureFileNotFoundError: If declared PAE file does not exist.
        PAEValidationError: If matrix file is corrupt, malformed, non-numeric, non-finite,
                            negative, non-square, or length mismatch.
    """
    p = Path(pae_path)
    if not p.exists():
        raise StructureFileNotFoundError(f"Declared PAE matrix file does not exist: '{p.resolve()}'")
    if not p.is_file():
        raise PAEValidationError(f"Declared PAE path is not a file: '{p.resolve()}'")
    if p.stat().st_size == 0:
        raise PAEValidationError(f"PAE matrix file is empty (0 bytes): '{p.name}'")

    suffix = p.suffix.lower()

    if suffix == ".json":
        try:
            raw_text = p.read_text(encoding="utf-8")
            data = json.loads(raw_text)
        except Exception as err:
            raise PAEValidationError(f"Failed to read/parse PAE JSON file '{p.name}': {str(err)}") from err

        matrix_obj = None
        if isinstance(data, list):
            if not data:
                raise PAEValidationError(f"PAE JSON file '{p.name}' contains an empty list.")
            if isinstance(data[0], dict):
                matrix_obj = data[0].get("predicted_aligned_error") or data[0].get("pae")
                if matrix_obj is None:
                    raise PAEValidationError(
                        f"PAE JSON dictionary in '{p.name}' missing 'predicted_aligned_error' or 'pae' key."
                    )
            elif isinstance(data[0], list):
                matrix_obj = data
            else:
                raise PAEValidationError(f"Unexpected JSON list structure in PAE file '{p.name}'.")
        elif isinstance(data, dict):
            matrix_obj = data.get("predicted_aligned_error") or data.get("pae") or data.get("matrix")
            if matrix_obj is None:
                raise PAEValidationError(
                    f"PAE JSON dictionary in '{p.name}' missing 'predicted_aligned_error' or 'pae' key."
                )
        else:
            raise PAEValidationError(f"PAE JSON file '{p.name}' must contain a list or dictionary.")

        try:
            arr = np.asarray(matrix_obj, dtype=float)
        except (ValueError, TypeError) as err:
            raise PAEValidationError(f"PAE matrix in '{p.name}' contains non-numeric elements: {str(err)}") from err

    elif suffix == ".npy":
        try:
            arr = np.load(str(p), allow_pickle=False)
        except Exception as err:
            raise PAEValidationError(f"Failed to load NPY PAE file '{p.name}': {str(err)}") from err

        if not np.issubdtype(arr.dtype, np.number):
            raise PAEValidationError(f"PAE NPY matrix '{p.name}' is non-numeric (dtype: {arr.dtype}).")
        arr = arr.astype(float)
    else:
        raise PAEValidationError(
            f"Unsupported PAE file format '{suffix}' for '{p.name}'. Only .json and .npy formats are supported."
        )

    # 1. Dimensionality
    if arr.ndim != 2:
        raise PAEValidationError(f"PAE matrix must be 2-dimensional (L x L), observed {arr.ndim} dimensions.")

    n_rows, n_cols = arr.shape
    if n_rows == 0 or n_cols == 0:
        raise PAEValidationError("PAE matrix cannot be empty (0x0).")

    # 2. Square matrix
    if n_rows != n_cols:
        raise PAEValidationError(
            f"PAE matrix must be square (L x L), observed dimensions {n_rows} x {n_cols}."
        )

    # 3. Finite numbers (no NaN, Inf)
    if not np.all(np.isfinite(arr)):
        raise PAEValidationError(f"PAE matrix in '{p.name}' contains non-finite values (NaN or Infinity).")

    # 4. Non-negative values
    if np.any(arr < 0.0):
        min_val = float(np.min(arr))
        raise PAEValidationError(
            f"PAE matrix in '{p.name}' contains negative distance error values (min value: {min_val:.3f})."
        )

    # 5. Length correspondence
    if expected_lengths:
        valid_lengths = set(expected_lengths)
        if n_rows not in valid_lengths:
            raise PAEValidationError(
                f"PAE matrix dimension ({n_rows}x{n_rows}) does not match expected residue count(s) {sorted(valid_lengths)}."
            )

    return arr


def create_default_pairwise_aligner() -> PairwiseAligner:
    """Creates a Biopython PairwiseAligner configured with standard free end-gap parameters."""
    aligner = PairwiseAligner()
    aligner.mode = "global"
    aligner.match_score = 2.0
    aligner.mismatch_score = -2.5
    aligner.open_gap_score = -2.0
    aligner.extend_gap_score = -0.5
    aligner.end_insertion_score = 0.0
    aligner.end_deletion_score = 0.0
    return aligner


def align_and_classify_concordance(
    candidate_sequence: str,
    observed_sequence: str,
    aligner: Optional[PairwiseAligner] = None,
) -> Dict[str, Any]:
    """
    Aligns candidate sequence against observed structure sequence using free end-gap alignment.
    
    Classifies sequence relationship rigorously into:
    - exact_match: True if sequences are identical
    - partial_coverage: True ONLY if observed is a terminal sub-sequence with 100% identity,
                        zero internal deletions, and zero internal insertions
    - sequence_mismatch: True if substitutions, internal deletions, internal insertions,
                         or extra flanking residues exist
    - identity: fraction of matching residues over aligned columns
    - aligned_length: number of matched or substituted columns (excluding end gaps)
    - mismatches: list of (position_in_candidate, expected_aa, observed_aa)
    - missing_n_term: count of candidate residues unmodeled at N-terminus
    - missing_c_term: count of candidate residues unmodeled at C-terminus
    - internal_deletions: count of missing internal residues in structure
    - internal_insertions: count of extra internal residues in structure
    - extra_n_term: count of non-candidate residues prepended to structure N-terminus
    - extra_c_term: count of non-candidate residues appended to structure C-terminus
    - is_alignment_unique: False if multiple co-optimal alignments produce conflicting residue mappings
    - co_optimal_count: number of co-optimal alignments found
    - residue_mapping: Dict mapping candidate sequence 0-based index to observed sequence 0-based index
    """
    if aligner is None:
        aligner = create_default_pairwise_aligner()

    if candidate_sequence == observed_sequence:
        return {
            "exact_match": True,
            "partial_coverage": False,
            "sequence_mismatch": False,
            "identity": 1.0,
            "aligned_length": len(candidate_sequence),
            "matches": len(candidate_sequence),
            "substitutions": 0,
            "mismatches": [],
            "missing_n_term": 0,
            "missing_c_term": 0,
            "internal_deletions": 0,
            "internal_insertions": 0,
            "extra_n_term": 0,
            "extra_c_term": 0,
            "unmodeled_termini_count": 0,
            "is_alignment_unique": True,
            "co_optimal_count": 1,
            "residue_mapping": {i: i for i in range(len(candidate_sequence))},
        }

    try:
        alignments_iter = aligner.align(candidate_sequence, observed_sequence)
        sample_alignments = list(itertools.islice(alignments_iter, 101))
    except Exception as e:
        raise SequenceStructureMismatchError(f"Pairwise sequence alignment execution failed: {str(e)}") from e

    if not sample_alignments:
        return {
            "exact_match": False,
            "partial_coverage": False,
            "sequence_mismatch": True,
            "identity": 0.0,
            "aligned_length": 0,
            "matches": 0,
            "substitutions": 0,
            "mismatches": [],
            "missing_n_term": len(candidate_sequence),
            "missing_c_term": 0,
            "internal_deletions": 0,
            "internal_insertions": 0,
            "extra_n_term": 0,
            "extra_c_term": 0,
            "unmodeled_termini_count": len(candidate_sequence),
            "is_alignment_unique": True,
            "co_optimal_count": 0,
            "residue_mapping": {},
        }

    best_score = float(sample_alignments[0].score)
    co_optimal = [
        aln for aln in sample_alignments
        if math.isclose(float(aln.score), best_score, rel_tol=1e-5, abs_tol=1e-5)
    ]
    co_optimal_count = len(co_optimal)

    # Extract residue mapping from alignment
    def extract_mapping(aln: Any) -> Dict[int, int]:
        c_str = str(aln[0])
        s_str = str(aln[1])
        c_pos = 0
        s_pos = 0
        m: Dict[int, int] = {}
        for c_char, s_char in zip(c_str, s_str):
            c_idx = c_pos if c_char != "-" else None
            s_idx = s_pos if s_char != "-" else None
            if c_char != "-":
                c_pos += 1
            if s_char != "-":
                s_pos += 1
            if c_idx is not None and s_idx is not None:
                m[c_idx] = s_idx
        return m

    primary_mapping = extract_mapping(co_optimal[0])
    is_alignment_unique = True
    for other_aln in co_optimal[1:]:
        if extract_mapping(other_aln) != primary_mapping:
            is_alignment_unique = False
            break

    primary_aln = co_optimal[0]
    cand_aln = str(primary_aln[0])
    struct_aln = str(primary_aln[1])

    cand_indices = [k for k, c in enumerate(cand_aln) if c != "-"]
    struct_indices = [k for k, s in enumerate(struct_aln) if s != "-"]

    if not cand_indices or not struct_indices:
        return {
            "exact_match": False,
            "partial_coverage": False,
            "sequence_mismatch": True,
            "identity": 0.0,
            "aligned_length": 0,
            "matches": 0,
            "substitutions": 0,
            "mismatches": [],
            "missing_n_term": len(candidate_sequence),
            "missing_c_term": 0,
            "internal_deletions": 0,
            "internal_insertions": 0,
            "extra_n_term": 0,
            "extra_c_term": 0,
            "unmodeled_termini_count": len(candidate_sequence),
            "is_alignment_unique": is_alignment_unique,
            "co_optimal_count": co_optimal_count,
            "residue_mapping": {},
        }

    min_c_col = min(cand_indices)
    max_c_col = max(cand_indices)

    min_s_col = min(struct_indices)
    max_s_col = max(struct_indices)

    # 1. Missing N-term in structure: candidate residues before structure begins
    missing_n_term = sum(1 for k in range(min_s_col) if cand_aln[k] != "-")

    # 2. Missing C-term in structure: candidate residues after structure ends
    missing_c_term = sum(1 for k in range(max_s_col + 1, len(cand_aln)) if cand_aln[k] != "-")

    # 3. Internal deletions in structure: gap in structure between min_s_col and max_s_col where candidate has a residue
    internal_deletions = sum(
        1 for k in range(min_s_col, max_s_col + 1)
        if struct_aln[k] == "-" and cand_aln[k] != "-"
    )

    # 4. Internal insertions in structure: residue in structure between min_c_col and max_c_col where candidate has a gap
    internal_insertions = sum(
        1 for k in range(min_c_col, max_c_col + 1)
        if cand_aln[k] == "-" and struct_aln[k] != "-"
    )

    # 5. Extra flanking residues in structure (e.g. purification tags, linkers)
    extra_n_term = sum(1 for k in range(min_c_col) if struct_aln[k] != "-")
    extra_c_term = sum(1 for k in range(max_c_col + 1, len(struct_aln)) if struct_aln[k] != "-")

    # 6. Matches and Substitutions across aligned columns (both non-gap)
    matches = 0
    substitutions = 0
    mismatches: List[Tuple[int, str, str]] = []
    cand_idx = 0

    for c_aa, s_aa in zip(cand_aln, struct_aln):
        if c_aa != "-":
            cand_idx += 1
        if c_aa != "-" and s_aa != "-":
            if c_aa == s_aa:
                matches += 1
            else:
                substitutions += 1
                mismatches.append((cand_idx, c_aa, s_aa))

    aligned_cols = matches + substitutions
    identity = (float(matches) / float(aligned_cols)) if aligned_cols > 0 else 0.0

    has_indels = (internal_deletions > 0) or (internal_insertions > 0)
    has_extra_flanks = (extra_n_term > 0) or (extra_c_term > 0)
    has_substitutions = (substitutions > 0)

    is_exact = (
        matches == len(candidate_sequence)
        and len(observed_sequence) == len(candidate_sequence)
        and not has_indels
        and not has_extra_flanks
        and not has_substitutions
    )

    # Scientific guardrail: ONLY terminal unmodeled coverage qualifies as valid partial structural coverage
    is_partial = (
        not is_exact
        and not has_indels
        and not has_extra_flanks
        and not has_substitutions
        and (missing_n_term > 0 or missing_c_term > 0)
        and matches > 0
    )

    # Anything with substitutions, internal indels, or extra flanking residues is a mismatch
    is_mismatch = has_substitutions or has_indels or has_extra_flanks

    unmodeled_termini = missing_n_term + missing_c_term

    return {
        "exact_match": is_exact,
        "partial_coverage": is_partial,
        "sequence_mismatch": is_mismatch,
        "identity": round(identity, 4),
        "aligned_length": aligned_cols,
        "matches": matches,
        "substitutions": substitutions,
        "mismatches": mismatches,
        "missing_n_term": missing_n_term,
        "missing_c_term": missing_c_term,
        "internal_deletions": internal_deletions,
        "internal_insertions": internal_insertions,
        "extra_n_term": extra_n_term,
        "extra_c_term": extra_c_term,
        "unmodeled_termini_count": unmodeled_termini,
        "is_alignment_unique": is_alignment_unique,
        "co_optimal_count": co_optimal_count,
        "residue_mapping": primary_mapping,
    }


class ExternalStructureImportAdapter(BaseStructurePredictionAdapter):
    """
    Adapter that ingests, validates, and standardizes externally generated 3D protein structures
    (PDB or mmCIF) into the IPDP-2 prediction framework.
    
    GUARANTEES:
    1. Zero silent truncation, padding, mutation, or renumbering of candidate sequences.
    2. Strict distinction between exact match, partial structural coverage, sequence mismatch,
       internal deletions, internal insertions, missing residues, and ambiguous chain selection.
    3. Rejection of arbitrary crystallographic B-factors as pLDDT unless explicit provenance is declared.
    4. Preservation of mock flags and REMARK 999 markers throughout the import lifecycle.
    5. Complete cryptographic SHA-256 provenance tracking of imported files.
    """

    def __init__(
        self,
        parser: Optional[StructureParser] = None,
        adapter_version: str = "1.0.0",
        min_sequence_identity: float = 1.0,
        allow_partial_coverage: bool = True,
    ):
        self._parser = parser or StructureParser()
        self._version = adapter_version
        self._min_sequence_identity = min_sequence_identity
        self._allow_partial_coverage = allow_partial_coverage

        # Reusable PairwiseAligner for sequence concordance analysis
        self._aligner = PairwiseAligner()
        self._aligner.mode = "global"
        self._aligner.match_score = 2.0
        self._aligner.mismatch_score = -2.5
        self._aligner.open_gap_score = -2.0
        self._aligner.extend_gap_score = -0.5
        # Free end gaps to evaluate partial structural coverage without penalizing unmodeled termini
        self._aligner.end_insertion_score = 0.0
        self._aligner.end_deletion_score = 0.0

    def get_predictor_name(self) -> str:
        return "external_import"

    def get_predictor_version(self) -> str:
        return self._version

    def get_capabilities(self) -> StructurePredictorCapabilities:
        return StructurePredictorCapabilities(
            predictor_name=self.get_predictor_name(),
            predictor_version=self._version,
            supports_plddt=True,
            supports_pae=True,
            is_local=True,
            requires_gpu=False,
            max_sequence_length=None,
            accepted_input_formats=["raw_sequence"],
            accepted_output_formats=["pdb", "mmcif"],
            hardware_requirements={"cpu_cores": 1, "ram_gb": 0.1},
            is_mock=False,
        )

    def is_available(self) -> bool:
        return True

    def validate_environment(self) -> Tuple[bool, List[str]]:
        return True, ["External structure import runtime operational (Biotite/Biopython parser available)."]

    def _align_and_classify_concordance(
        self,
        candidate_sequence: str,
        observed_sequence: str,
    ) -> Dict[str, Any]:
        """Aligns candidate sequence against observed structure sequence using free end-gap alignment."""
        return align_and_classify_concordance(
            candidate_sequence=candidate_sequence,
            observed_sequence=observed_sequence,
            aligner=self._aligner,
        )

    def import_structure(
        self,
        structure_path: Path | str,
        candidate_id: str,
        candidate_sequence: str,
        chain_id: Optional[str] = None,
        confidence_provenance: ConfidenceProvenance = "unverified",
        confidence_method: Optional[str] = None,
        pae_matrix_path: Optional[Path | str] = None,
        pae_indexing_convention: Optional[PAEIndexingConvention] = None,
        declared_predictor_name: Optional[str] = None,
        declared_checkpoint_version: Optional[str] = None,
        plddt_scale: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        is_mock: bool = False,
    ) -> StructurePredictionResult:
        """
        High-level convenience method to import an external structure file.
        """
        request = StructurePredictionRequest.create(
            candidate_id=candidate_id,
            input_sequence=candidate_sequence,
            predictor_name=self.get_predictor_name(),
            prediction_parameters={
                "structure_path": str(structure_path),
                "chain_id": chain_id,
                "confidence_provenance": confidence_provenance,
                "confidence_method": confidence_method,
                "pae_matrix_path": str(pae_matrix_path) if pae_matrix_path else None,
                "pae_indexing_convention": pae_indexing_convention,
                "declared_predictor_name": declared_predictor_name,
                "declared_checkpoint_version": declared_checkpoint_version,
                "plddt_scale": plddt_scale,
                "metadata": metadata,
                "is_mock": is_mock,
            },
        )
        return self.predict(request)

    def predict(self, request: StructurePredictionRequest) -> StructurePredictionResult:
        """
        Validates and imports an externally provided structure file for the requested candidate.
        """
        self.validate_request(request)

        prediction_id = f"import-pred-{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)
        warnings: List[str] = []

        params = request.prediction_parameters
        structure_path_raw = params.get("structure_path") or params.get("file_path")
        if not structure_path_raw:
            raise InvalidPredictionRequestError(
                "ExternalStructureImportAdapter requires 'structure_path' in prediction_parameters."
            )

        struct_path = Path(structure_path_raw)
        if not struct_path.exists():
            raise StructureFileNotFoundError(
                f"External structure file does not exist: '{struct_path.resolve()}'"
            )
        if not struct_path.is_file():
            raise PredictionOutputValidationError(
                f"External structure path is not a file: '{struct_path.resolve()}'"
            )
        if struct_path.stat().st_size == 0:
            raise PredictionOutputValidationError(
                f"External structure file is empty (0 bytes): '{struct_path.resolve()}'"
            )

        # Detect format
        fmt = self._parser.detect_format(struct_path)
        if fmt not in ("pdb", "mmcif"):
            raise PredictionOutputValidationError(
                f"Unsupported structure format '{fmt}' for file '{struct_path.name}'. Must be PDB or mmCIF."
            )

        # Inspect file text for mock markers
        is_mock_declared = params.get("is_mock", False)
        is_mock_detected = False
        try:
            sample_header = struct_path.read_text(encoding="utf-8", errors="ignore")[:4000]
            if "REMARK 999 SYNTHETIC TEST FIXTURE" in sample_header:
                is_mock_detected = True
        except Exception:
            pass
        final_is_mock = bool(is_mock_declared or is_mock_detected)
        if final_is_mock:
            warnings.append(
                "QUARANTINE WARNING: Imported structure is identified as a synthetic test double (mock). "
                "It is strictly excluded from scientific ranking."
            )

        # Chain selection and multi-chain ambiguity check
        chain_id = params.get("chain_id")
        confidence_provenance: ConfidenceProvenance = params.get("confidence_provenance", "unverified")

        try:
            # First parse without chain_id to discover available chains
            initial_record = self._parser.parse(
                file_input=struct_path,
                structure_id=request.candidate_id,
                chain_id=chain_id,
                confidence_provenance=confidence_provenance,
                is_mock=final_is_mock,
            )
        except StructureParsingError as parse_err:
            raise PredictionOutputValidationError(
                f"Failed to parse imported structure '{struct_path.name}': {str(parse_err)}"
            ) from parse_err

        available_chains = initial_record.available_chains
        if chain_id is None and len(available_chains) > 1:
            raise AmbiguousChainError(
                f"Structure '{struct_path.name}' contains multiple protein chains {available_chains}. "
                "Explicit 'chain_id' parameter is required to resolve chain selection ambiguity."
            )

        selected_record = initial_record
        observed_sequence = selected_record.extracted_sequence

        # Sequence concordance and alignment analysis
        concordance = self._align_and_classify_concordance(
            candidate_sequence=request.input_sequence,
            observed_sequence=observed_sequence,
        )

        # Co-optimal alignment ambiguity check
        if not concordance["is_alignment_unique"]:
            raise AlignmentAmbiguityError(
                f"Multiple co-optimal sequence alignments detected ({concordance['co_optimal_count']} alignments with conflicting residue mappings). "
                "Residue correspondence between candidate and structure is ambiguous and cannot be deterministically resolved."
            )

        if concordance["sequence_mismatch"]:
            reasons = []
            if concordance["substitutions"] > 0:
                mismatch_details = [
                    f"pos {pos}: expected {exp_aa}, observed {obs_aa}"
                    for pos, exp_aa, obs_aa in concordance["mismatches"]
                ]
                reasons.append(f"amino acid substitutions: {mismatch_details}")
            if concordance["internal_deletions"] > 0:
                reasons.append(f"{concordance['internal_deletions']} internal deletion(s) in structure")
            if concordance["internal_insertions"] > 0:
                reasons.append(f"{concordance['internal_insertions']} internal insertion(s) in structure")
            if concordance["extra_n_term"] > 0 or concordance["extra_c_term"] > 0:
                reasons.append(
                    f"extra flanking residues in structure (N-term: {concordance['extra_n_term']}, C-term: {concordance['extra_c_term']})"
                )

            discrepancy_str = "; ".join(reasons)
            # Internal indels and extra flanking residues strictly raise SequenceStructureMismatchError
            if (
                not self._allow_partial_coverage
                or concordance["identity"] < self._min_sequence_identity
                or concordance["internal_deletions"] > 0
                or concordance["internal_insertions"] > 0
                or concordance["extra_n_term"] > 0
                or concordance["extra_c_term"] > 0
            ):
                raise SequenceStructureMismatchError(
                    f"Imported structure sequence does not match candidate sequence. "
                    f"Discrepancies: {discrepancy_str}. "
                    f"Aligned identity: {concordance['identity']:.2%} (min required: {self._min_sequence_identity:.2%})."
                )
            else:
                warnings.append(
                    f"Sequence substitutions observed between candidate and structure: {discrepancy_str}"
                )

        if concordance["partial_coverage"]:
            unmodeled = concordance["unmodeled_termini_count"]
            warnings.append(
                f"Partial structural coverage detected: structure covers {concordance['aligned_length']} of "
                f"{len(request.input_sequence)} candidate residues (N-term unmodeled: {concordance['missing_n_term']}, "
                f"C-term unmodeled: {concordance['missing_c_term']})."
            )

        # Coordinate availability check
        resolved_ca_count = selected_record.validation_result.resolved_ca_count
        missing_ca_positions = selected_record.validation_result.missing_ca_positions
        if missing_ca_positions:
            warnings.append(
                f"Structure contains {len(missing_ca_positions)} unresolved C-alpha residues at indices {missing_ca_positions}."
            )

        if resolved_ca_count == 0:
            raise PredictionOutputValidationError(
                f"Imported structure '{struct_path.name}' contains zero resolved C-alpha coordinates."
            )

        # Confidence Metadata and Warnings
        confidence_warnings: List[str] = []

        # PAE Matrix Validation and Biological Residue Mapping
        pae_path_raw = params.get("pae_matrix_path")
        pae_indexing_convention = params.get("pae_indexing_convention")
        pae_path: Optional[Path] = None
        pae_mapped_residues = None
        pae_is_complete_mapping = None
        pae_unmapped_indices: List[int] = []

        if pae_path_raw:
            pae_file = Path(pae_path_raw)
            if pae_indexing_convention == "candidate_sequence":
                expected_lens = [len(request.input_sequence)]
            elif pae_indexing_convention == "structure_residue_order":
                expected_lens = [len(selected_record.residues)]
            elif pae_indexing_convention is None:
                expected_lens = [len(request.input_sequence), len(selected_record.residues)]
            else:
                raise PAEValidationError(
                    f"Invalid PAE indexing convention '{pae_indexing_convention}'. "
                    "Must be 'candidate_sequence' or 'structure_residue_order'."
                )

            raw_pae = validate_pae_matrix_file(
                pae_path=pae_file,
                expected_lengths=expected_lens,
            )
            pae_path = pae_file.resolve()

            if pae_indexing_convention:
                pae_mapped_residues, pae_is_complete_mapping, pae_unmapped_indices = map_pae_to_residues(
                    raw_pae=raw_pae,
                    indexing_convention=pae_indexing_convention,
                    candidate_sequence=request.input_sequence,
                    structure_record=selected_record,
                    residue_mapping=concordance["residue_mapping"],
                    is_alignment_unique=concordance["is_alignment_unique"],
                )
                if not pae_is_complete_mapping:
                    confidence_warnings.append(
                        f"PAE matrix residue mapping is incomplete ({len(pae_unmapped_indices)} unmapped/unresolved indices). "
                        "Downstream evaluation must not assume full coverage."
                    )
            else:
                pae_is_complete_mapping = False
                confidence_warnings.append(
                    "PAE indexing convention was not declared. Raw matrix validated for format and finiteness, "
                    "but biological residue mapping was rejected to prevent unsafe coordinate assumptions."
                )

        # Confidence Metadata Handling
        confidence_method = params.get("confidence_method")
        confidence_source: ConfidenceSource = "none"
        confidence_available = False
        plddt_values = None
        mean_plddt = None

        # External predictions must remain user_declared or unverified; they cannot acquire adapter_verified
        if confidence_provenance == "adapter_verified":
            confidence_warnings.append(
                "External structure import cannot establish 'adapter_verified' provenance without direct runtime adapter execution; quarantined to 'user_declared'."
            )
            confidence_provenance = "user_declared"

        if confidence_provenance == "user_declared":
            prov_meta = params.get("metadata") or params.get("confidence_metadata")
            meta_ok = True
            if prov_meta is not None:
                if not isinstance(prov_meta, dict):
                    meta_ok = False
                    confidence_warnings.append("Confidence metadata must be a dictionary.")
                else:
                    meta_valid, meta_err = validate_scale_metadata(prov_meta, require_provenance=True)
                    if not meta_valid:
                        meta_ok = False
                        confidence_warnings.append(f"Confidence metadata contract validation failed: {meta_err}")
                    else:
                        # Verify PDB hash and sequence hash if supplied in metadata
                        file_sha = hashlib.sha256(struct_path.read_bytes()).hexdigest()
                        meta_pdb_sha = prov_meta.get("pdb_sha256")
                        if meta_pdb_sha and meta_pdb_sha.lower() != file_sha.lower():
                            meta_ok = False
                            confidence_warnings.append(
                                f"PDB file SHA-256 mismatch against metadata (expected {meta_pdb_sha}, calculated {file_sha})."
                            )
                        meta_seq_sha = prov_meta.get("sequence_sha256")
                        expected_seq_sha = request.sequence_sha256 or hashlib.sha256(request.input_sequence.encode("utf-8")).hexdigest()
                        if meta_seq_sha and meta_seq_sha.lower() != expected_seq_sha.lower():
                            meta_ok = False
                            confidence_warnings.append(
                                f"Sequence SHA-256 mismatch against metadata (expected {meta_seq_sha}, calculated {expected_seq_sha})."
                            )

            if not meta_ok:
                confidence_warnings.append("Confidence extraction rejected due to invalid, incomplete, or contradictory metadata.")
            elif selected_record.mean_plddt is not None:
                # Validate scale provenance across extracted B-factors
                valid_bfs = [p for p in selected_record.plddt_per_residue if p is not None] if selected_record.plddt_per_residue else []
                declared_scale = params.get("plddt_scale") or (prov_meta.get("plddt_scale") if isinstance(prov_meta, dict) else None)
                scale_ok, scale_err = validate_canonical_plddt_b_factors(
                    valid_bfs,
                    declared_scale=declared_scale,
                    provenance_metadata=prov_meta if isinstance(prov_meta, dict) else None,
                )
                if not scale_ok:
                    confidence_warnings.append(
                        f"Confidence extraction rejected by scale validator: {scale_err}"
                    )
                else:
                    confidence_source = "b_factor"
                    confidence_available = True
                    mean_plddt = selected_record.mean_plddt
                    plddt_values = [p for p in selected_record.plddt_per_residue] if selected_record.plddt_per_residue else None
                    confidence_warnings.append(
                        "Confidence extracted based strictly on unverified user declaration of B-factor pLDDT."
                    )
            else:
                confidence_warnings.append(
                    "User-declared confidence was requested, but no valid B-factor pLDDT values in [0, 100] were present."
                )
        else:  # "unverified"
            confidence_warnings.append(
                "Confidence provenance is 'unverified'. Arbitrary PDB B-factor values were not extracted as pLDDT."
            )

        confidence_meta = ConfidenceMetadata(
            plddt_values=plddt_values,
            plddt_source=confidence_source,
            mean_plddt=mean_plddt,
            pae_matrix_path=pae_path,
            pae_source="sidecar_file" if pae_path else None,
            pae_indexing_convention=pae_indexing_convention,
            pae_mapped_residues=pae_mapped_residues,
            pae_is_complete_mapping=pae_is_complete_mapping,
            pae_unmapped_indices=pae_unmapped_indices,
            confidence_method=confidence_method or ("plddt_b_factor" if confidence_available else None),
            confidence_available=confidence_available,
            confidence_provenance=confidence_provenance,
            confidence_warnings=confidence_warnings,
        )

        declared_predictor = params.get("declared_predictor_name") or self.get_predictor_name()
        declared_checkpoint = params.get("declared_checkpoint_version")

        partial_info = (
            {
                "missing_n_term": concordance["missing_n_term"],
                "missing_c_term": concordance["missing_c_term"],
                "unmodeled_termini_count": concordance["unmodeled_termini_count"],
                "covered_residues": concordance["matches"],
                "total_candidate_residues": len(request.input_sequence),
            }
            if concordance["partial_coverage"]
            else None
        )

        residue_mapping_info = {
            "mapping": concordance["residue_mapping"],
            "is_alignment_unique": concordance["is_alignment_unique"],
            "co_optimal_count": concordance["co_optimal_count"],
        }

        return StructurePredictionResult(
            prediction_id=prediction_id,
            candidate_id=request.candidate_id,
            input_sequence=request.input_sequence,
            sequence_sha256=request.sequence_sha256,
            predictor_name=declared_predictor,
            predictor_version=self.get_predictor_version(),
            checkpoint_version=declared_checkpoint,
            prediction_timestamp=now,
            prediction_status="completed",
            output_structure_path=struct_path.resolve(),
            output_structure_format=fmt,  # type: ignore
            confidence_metadata=confidence_meta,
            warnings=warnings,
            errors=[],
            is_mock=final_is_mock,
            observed_sequence=observed_sequence,
            structure_file_sha256=selected_record.metadata.source_file_sha256,
            selected_chain=selected_record.selected_chain,
            concordance_classification=concordance,
            partial_coverage_info=partial_info,
            residue_mapping_provenance=residue_mapping_info,
        )
