"""Candidate converter transforming ProteinSolver outputs into shared CandidateRecord objects."""

import hashlib
from datetime import datetime, timezone
from typing import List

from backend.schemas.candidate import (
    CandidateRecord,
    ModelProvenanceRecord,
)
from sequence_generation.proteinsolver.models import (
    ProteinSolverInferenceResult,
    ProteinSolverInputGraph,
)


class ProteinSolverCandidateConverter:
    """Transforms raw inference outputs into standard candidate records with complete provenance."""

    @staticmethod
    def _generate_candidate_id(sequence: str) -> str:
        """Computes deterministic candidate ID from amino acid sequence."""
        sha = hashlib.sha256(sequence.encode("utf-8")).hexdigest()[:12]
        return f"cand_{sha}"

    @classmethod
    def convert_results(
        cls,
        inference_result: ProteinSolverInferenceResult,
        input_graph: ProteinSolverInputGraph,
    ) -> List[CandidateRecord]:
        """
        Converts ProteinSolverInferenceResult into a list of unified CandidateRecord instances.
        
        Args:
            inference_result: Generated sequences, scores, and parameters.
            input_graph: Contact graph used for generation.
            
        Returns:
            List of CandidateRecord instances preserving full provenance.
        """
        records: List[CandidateRecord] = []
        now_iso = datetime.now(timezone.utc).isoformat()

        for idx, seq in enumerate(inference_result.sequences):
            cand_id = cls._generate_candidate_id(seq)
            raw_score = inference_result.raw_scores[idx] if idx < len(inference_result.raw_scores) else None
            mean_log_prob = inference_result.log_probabilities[idx] if idx < len(inference_result.log_probabilities) else None

            provenance = ModelProvenanceRecord(
                model_name="proteinsolver",
                generation_type="ordinary",
                raw_score=raw_score,
                generation_parameters={
                    "structure_id": input_graph.structure_id,
                    "chain_id": input_graph.chain_id,
                    "cutoff_distance": input_graph.cutoff_distance,
                    "mean_log_prob": mean_log_prob,
                    "is_mock": inference_result.is_mock,
                    **inference_result.generation_parameters
                },
                timestamp=now_iso
            )

            record = CandidateRecord(
                candidate_id=cand_id,
                sequence=seq,
                sequence_length=len(seq),
                source_models=["proteinsolver"],
                generation_types=["ordinary"],
                generation_provenance=[provenance],
                model_scores={"proteinsolver": raw_score},
                validation_status="pending",
                duplicate_status=False,
                occurrence_count=1
            )
            records.append(record)

        return records
