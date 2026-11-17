"""Candidate aggregator and sequence-based deduplicator for multi-model inverse-folding outputs."""
import hashlib
import logging
from collections import defaultdict
from datetime import datetime, timezone
from typing import List, Dict, Set, Optional, Any

from backend.schemas.candidate import CandidateRecord, ModelProvenanceRecord
from orchestration.models import OrchestrationResult
from orchestration.aggregation_models import (
    CandidateAggregationResult,
    AggregationStatistics,
    InvalidCandidateRecord,
)
from orchestration.exceptions import InvalidSequenceError

logger = logging.getLogger(__name__)

CANONICAL_AMINO_ACIDS: Set[str] = set("ACDEFGHIKLMNPQRSTVWY")
CANONICAL_ALPHABET_STR: str = "ACDEFGHIKLMNPQRSTVWY"


def normalize_and_validate_sequence(sequence: Any) -> str:
    """
    Normalizes representation differences and validates sequence against the 20 canonical amino acids.
    
    Normalization rules:
    - Surrounding whitespace is stripped.
    - Letter case is converted to uppercase.
    
    Validation rules:
    - Sequence must be a non-empty string.
    - Internal whitespace is strictly rejected (to avoid silent sequence mutation).
    - All characters must strictly belong to the 20 canonical amino acid alphabet.
    - Non-canonical symbols (e.g. 'X', 'B', 'Z', numbers, punctuation) are strictly rejected.
    
    Args:
        sequence: Input sequence string to validate.
        
    Returns:
        Normalized uppercase amino acid string.
        
    Raises:
        InvalidSequenceError: If validation or normalization fails.
    """
    if not isinstance(sequence, str):
        raise InvalidSequenceError(
            f"Candidate sequence must be a string, got {type(sequence).__name__}."
        )

    # 1. Strip surrounding whitespace
    stripped = sequence.strip()
    if not stripped:
        raise InvalidSequenceError("Candidate sequence is empty or contains only whitespace.")

    # 2. Check for internal whitespace (spaces, tabs, newlines)
    if any(c.isspace() for c in stripped):
        raise InvalidSequenceError(
            "Candidate sequence contains internal whitespace; rejected to prevent silent sequence corruption."
        )

    # 3. Normalize to uppercase
    normalized = stripped.upper()

    # 4. Strictly validate against the 20 standard canonical amino acids
    invalid_chars = sorted(set(normalized) - CANONICAL_AMINO_ACIDS)
    if invalid_chars:
        raise InvalidSequenceError(
            f"Candidate sequence contains non-canonical residue symbol(s): {invalid_chars}. "
            f"Only the 20 standard amino acids are permitted ({CANONICAL_ALPHABET_STR})."
        )

    return normalized


def generate_candidate_id(normalized_sequence: str) -> str:
    """
    Derives a deterministic, collision-resistant candidate identifier from the normalized sequence.
    
    Uses SHA-256 digest truncated to 12 hex characters matching project conventions.
    """
    sha = hashlib.sha256(normalized_sequence.encode("utf-8")).hexdigest()[:12]
    return f"cand_{sha}"


class CandidateAggregator:
    """
    Aggregates candidate sequences from Phase 3D.3 multi-model orchestration, performs
    sequence-based deduplication, merges multi-source provenance, and computes summary metrics.
    
    Adheres to core scientific and architectural principles:
    - Strictly exact sequence identity for deduplication (no similarity thresholds or alignment).
    - Preserves all model-specific native scores in provenance without cross-model averaging or normalization.
    - Maintains complete provenance histories for multiple occurrences (across models or within the same model).
    - Guarantees deterministic candidate ordering and ID stability.
    - Leaves source OrchestrationResult untouched (zero in-place mutation).
    """

    def aggregate(self, orchestration_result: OrchestrationResult) -> CandidateAggregationResult:
        """
        Processes an OrchestrationResult into a consolidated CandidateAggregationResult.
        
        Args:
            orchestration_result: Completed multi-model result from UnifiedInverseFoldingOrchestrator.
            
        Returns:
            CandidateAggregationResult containing deduplicated unique candidates, merged
            provenance, rejection logs, and aggregation statistics.
            
        Raises:
            ValueError: If orchestration_result is None.
        """
        if orchestration_result is None:
            raise ValueError("orchestration_result cannot be None.")

        structure_id = orchestration_result.structure_id
        selected_models = orchestration_result.selected_models or list(orchestration_result.model_results.keys())

        # Snapshot model execution statuses
        model_execution_statuses: Dict[str, str] = {
            m: res.status for m, res in orchestration_result.model_results.items()
        }

        total_occurrences = 0
        valid_occurrences = 0
        invalid_candidates: List[InvalidCandidateRecord] = []

        model_candidate_counts: Dict[str, int] = defaultdict(int)
        model_unique_sets: Dict[str, Set[str]] = defaultdict(set)
        single_model_multi_occurrences: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))

        unique_candidates_map: Dict[str, CandidateRecord] = {}
        unique_candidates_order: List[str] = []

        # Iterate through models in deterministic selected_models order
        for model_name in selected_models:
            if model_name not in orchestration_result.model_results:
                continue

            model_res = orchestration_result.model_results[model_name]
            candidates = model_res.candidates or []

            for cand in candidates:
                total_occurrences += 1
                raw_seq = cand.sequence

                # Normalization & Validation
                try:
                    norm_seq = normalize_and_validate_sequence(raw_seq)
                except InvalidSequenceError as err:
                    logger.warning(
                        "Candidate from model '%s' rejected during aggregation: %s",
                        model_name,
                        str(err),
                    )
                    invalid_candidates.append(
                        InvalidCandidateRecord(
                            sequence=str(raw_seq) if raw_seq is not None else "",
                            source_model=model_name,
                            reason=str(err),
                            candidate_id=getattr(cand, "candidate_id", None),
                            raw_metadata=cand.model_dump() if hasattr(cand, "model_dump") else {},
                        )
                    )
                    continue

                # Passed validation
                valid_occurrences += 1
                model_candidate_counts[model_name] += 1
                model_unique_sets[model_name].add(norm_seq)
                single_model_multi_occurrences[norm_seq][model_name] += 1
                cand_id = generate_candidate_id(norm_seq)

                # Clone provenance records to avoid mutating original objects
                cloned_provenance: List[ModelProvenanceRecord] = []
                if cand.generation_provenance:
                    for prov in cand.generation_provenance:
                        cloned_prov = prov.model_copy(deep=True)
                        # Ensure structure_id context is preserved
                        if "structure_id" not in cloned_prov.generation_parameters:
                            cloned_prov.generation_parameters["structure_id"] = structure_id
                        cloned_provenance.append(cloned_prov)
                else:
                    # Fallback provenance if record had none
                    now_iso = datetime.now(timezone.utc).isoformat()
                    cloned_provenance.append(
                        ModelProvenanceRecord(
                            model_name=model_name,  # type: ignore
                            generation_type="ordinary",
                            raw_score=cand.model_scores.get(model_name),
                            generation_parameters={
                                "structure_id": structure_id,
                                **dict(cand.model_scores),
                            },
                            timestamp=now_iso,
                        )
                    )

                if norm_seq not in unique_candidates_map:
                    # First observation of this sequence
                    new_scores = dict(cand.model_scores)
                    new_record = CandidateRecord(
                        candidate_id=cand_id,
                        sequence=norm_seq,
                        sequence_length=len(norm_seq),
                        source_models=[model_name],
                        generation_types=list(cand.generation_types) if cand.generation_types else ["ordinary"],
                        generation_provenance=cloned_provenance,
                        model_scores=new_scores,
                        validation_status="valid",
                        validation_error=None,
                        duplicate_status=False,
                        occurrence_count=1,
                    )
                    unique_candidates_map[norm_seq] = new_record
                    unique_candidates_order.append(norm_seq)
                else:
                    # Subsequent observation (duplicate across models or within the same model)
                    existing_record = unique_candidates_map[norm_seq]
                    existing_record.occurrence_count += 1
                    existing_record.duplicate_status = True

                    # Add source model if not already tracked
                    if model_name not in existing_record.source_models:
                        existing_record.source_models.append(model_name)

                    # Merge generation types
                    if cand.generation_types:
                        for gt in cand.generation_types:
                            if gt not in existing_record.generation_types:
                                existing_record.generation_types.append(gt)

                    # Append complete provenance history
                    existing_record.generation_provenance.extend(cloned_provenance)

                    # Preserve native model scores
                    for m_key, score_val in cand.model_scores.items():
                        if m_key not in existing_record.model_scores:
                            existing_record.model_scores[m_key] = score_val
                        # Note: If the same model produced multiple observations, the primary score
                        # in model_scores is retained from the first observation, while each observation's
                        # distinct raw_score and parameters are strictly preserved in its provenance record.

        # Compute summary metrics
        unique_sequence_count = len(unique_candidates_order)
        duplicate_occurrences = valid_occurrences - unique_sequence_count
        models_contributing = [m for m in selected_models if model_candidate_counts[m] > 0]
        model_unique_counts = {m: len(seqs) for m, seqs in model_unique_sets.items()}

        shared_sequence_counts = sum(
            1 for seq in unique_candidates_order if len(unique_candidates_map[seq].source_models) >= 2
        )
        multi_occurrence_single_model_counts = sum(
            1 for seq in unique_candidates_order if any(cnt > 1 for cnt in single_model_multi_occurrences[seq].values())
        )

        statistics = AggregationStatistics(
            total_candidate_occurrences=total_occurrences,
            valid_candidate_occurrences=valid_occurrences,
            invalid_candidate_occurrences=len(invalid_candidates),
            unique_sequence_count=unique_sequence_count,
            duplicate_occurrences=duplicate_occurrences,
            models_contributing=models_contributing,
            model_candidate_counts=dict(model_candidate_counts),
            model_unique_counts=model_unique_counts,
            shared_sequence_counts=shared_sequence_counts,
            multi_occurrence_single_model_counts=multi_occurrence_single_model_counts,
        )

        # Determine overall aggregation status
        if total_occurrences == 0:
            # Check model execution outcomes
            all_succeeded = all(status == "success" for status in model_execution_statuses.values())
            if all_succeeded:
                agg_status = "success"  # Empty but valid run
            else:
                any_succeeded = any(status == "success" for status in model_execution_statuses.values())
                agg_status = "partial_success" if any_succeeded else "failed"
        elif valid_occurrences == 0:
            agg_status = "failed"
        else:
            all_models_succeeded = all(
                model_execution_statuses.get(m) == "success" for m in selected_models
            )
            has_invalids = len(invalid_candidates) > 0
            if all_models_succeeded and not has_invalids:
                agg_status = "success"
            else:
                agg_status = "partial_success"

        unique_candidates = [unique_candidates_map[seq] for seq in unique_candidates_order]

        return CandidateAggregationResult(
            structure_id=structure_id,
            unique_candidates=unique_candidates,
            total_candidate_occurrences=total_occurrences,
            unique_sequence_count=unique_sequence_count,
            duplicate_occurrences=duplicate_occurrences,
            models_contributing=models_contributing,
            model_candidate_counts=dict(model_candidate_counts),
            invalid_candidate_count=len(invalid_candidates),
            invalid_candidates=invalid_candidates,
            model_execution_statuses=model_execution_statuses,
            aggregation_status=agg_status,
            statistics=statistics,
        )
