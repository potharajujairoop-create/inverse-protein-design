"""Candidate converter transforming ESM-IF1 inference outputs into unified CandidateRecord instances."""

import hashlib
from datetime import datetime, timezone
from typing import List

from backend.schemas.candidate import (
    CandidateRecord,
    ModelProvenanceRecord,
)
from sequence_generation.esmif1.models import (
    ESMIF1InferenceResult,
    ESMIF1InputTensors,
)


class ESMIF1CandidateConverter:
    """Transforms raw ESM-IF1 inference outputs into standardized candidate records with full provenance."""

    @staticmethod
    def _generate_candidate_id(sequence: str) -> str:
        """Computes deterministic candidate ID from amino acid sequence."""
        sha = hashlib.sha256(sequence.encode("utf-8")).hexdigest()[:12]
        return f"cand_{sha}"

    @classmethod
    def convert_results(
        cls,
        inference_result: ESMIF1InferenceResult,
        input_tensors: ESMIF1InputTensors,
    ) -> List[CandidateRecord]:
        """
        Converts ESMIF1InferenceResult into a list of unified CandidateRecord instances.

        Args:
            inference_result: Raw sequences, log-likelihood scores, and execution metadata.
            input_tensors: Input structural tensor representation.

        Returns:
            List of CandidateRecord instances preserving full provenance.
        """
        records: List[CandidateRecord] = []
        now_iso = datetime.now(timezone.utc).isoformat()

        for idx, seq in enumerate(inference_result.sequences):
            cand_id = cls._generate_candidate_id(seq)
            score = inference_result.scores[idx] if idx < len(inference_result.scores) else None
            ll_full = inference_result.log_likelihoods_fullseq[idx] if idx < len(inference_result.log_likelihoods_fullseq) else None
            ll_coord = inference_result.log_likelihoods_withcoord[idx] if idx < len(inference_result.log_likelihoods_withcoord) else None
            ppl = inference_result.perplexities[idx] if idx < len(inference_result.perplexities) else None

            provenance = ModelProvenanceRecord(
                model_name="esmif1",
                generation_type="ordinary",
                raw_score=score,
                generation_parameters={
                    "structure_id": input_tensors.structure_id,
                    "chain_id": input_tensors.chain_id,
                    "is_mock": inference_result.is_mock,
                    "log_likelihood_fullseq": ll_full,
                    "log_likelihood_withcoord": ll_coord,
                    "perplexity": ppl,
                    **inference_result.generation_parameters,
                },
                timestamp=now_iso,
            )

            record = CandidateRecord(
                candidate_id=cand_id,
                sequence=seq,
                sequence_length=len(seq),
                source_models=["esmif1"],
                generation_types=["ordinary"],
                generation_provenance=[provenance],
                model_scores={"esmif1": score},
                validation_status="valid",
                duplicate_status=False,
                occurrence_count=1,
            )
            records.append(record)

        return records
