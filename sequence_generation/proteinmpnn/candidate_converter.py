"""Candidate converter transforming ProteinMPNN outputs into shared CandidateRecord objects."""

import hashlib
from datetime import datetime, timezone
from typing import List

from backend.schemas.candidate import (
    CandidateRecord,
    ModelProvenanceRecord,
)
from sequence_generation.proteinmpnn.models import (
    ProteinMPNNInferenceResult,
    ProteinMPNNInputTensors,
)


class ProteinMPNNCandidateConverter:
    """Transforms raw ProteinMPNN inference outputs into standard candidate records with full provenance."""

    @staticmethod
    def _generate_candidate_id(sequence: str) -> str:
        """Computes deterministic candidate ID from amino acid sequence."""
        sha = hashlib.sha256(sequence.encode("utf-8")).hexdigest()[:12]
        return f"cand_{sha}"

    @classmethod
    def convert_results(
        cls,
        inference_result: ProteinMPNNInferenceResult,
        input_tensors: ProteinMPNNInputTensors,
    ) -> List[CandidateRecord]:
        """
        Converts ProteinMPNNInferenceResult into a list of unified CandidateRecord instances.

        Args:
            inference_result: Raw sequences, NLL scores, and execution metadata.
            input_tensors: Input structural tensor representation.

        Returns:
            List of CandidateRecord instances preserving full provenance.
        """
        records: List[CandidateRecord] = []
        now_iso = datetime.now(timezone.utc).isoformat()

        for idx, seq in enumerate(inference_result.sequences):
            cand_id = cls._generate_candidate_id(seq)
            score = inference_result.scores[idx] if idx < len(inference_result.scores) else None
            rec_rate = inference_result.sequence_recovery_rates[idx] if idx < len(inference_result.sequence_recovery_rates) else None

            provenance = ModelProvenanceRecord(
                model_name="proteinmpnn",
                generation_type="ordinary",
                raw_score=score,
                generation_parameters={
                    "structure_id": input_tensors.structure_id,
                    "chain_id": input_tensors.chain_id,
                    "sequence_recovery_rate": rec_rate,
                    "is_mock": inference_result.is_mock,
                    **inference_result.generation_parameters
                },
                timestamp=now_iso
            )

            record = CandidateRecord(
                candidate_id=cand_id,
                sequence=seq,
                sequence_length=len(seq),
                source_models=["proteinmpnn"],
                generation_types=["ordinary"],
                generation_provenance=[provenance],
                model_scores={"proteinmpnn": score},
                validation_status="pending",
                duplicate_status=False,
                occurrence_count=1
            )
            records.append(record)

        return records
