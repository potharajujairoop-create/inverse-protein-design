"""Repository for RankingRunModel and CandidateRankingResultModel persistence."""

from typing import Any, Dict, List, Optional
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from backend.persistence.models.ranking import (
    RankingRunModel,
    CandidateRankingResultModel,
)
from backend.persistence.repositories.base import BaseRepository


class RankingRepository(BaseRepository):
    """Encapsulates querying and persisting multi-objective Pareto ranking runs and results."""

    def create_run(
        self,
        ranking_run_id: str,
        generation_id: str,
        profile_id: str,
        profile_name: str,
        algorithm_version: str = "deb_fast_non_dominated_sort_v1",
        status: str = "completed",
        total_candidates: int = 0,
        unique_sequences: int = 0,
        eligible_candidates: int = 0,
        ineligible_candidates: int = 0,
        total_fronts: int = 0,
        front_counts: Optional[Dict[str, int]] = None,
        cohort_fingerprint: Optional[str] = None,
        allow_mock: bool = False,
        warnings: Optional[List[str]] = None,
        execution_metadata: Optional[Dict[str, Any]] = None,
    ) -> RankingRunModel:
        """
        Create and persist a new RankingRunModel instance.
        
        Flushes session to assign persistence state without premature commit.
        """
        record = RankingRunModel(
            ranking_run_id=ranking_run_id,
            generation_id=generation_id,
            profile_id=profile_id,
            profile_name=profile_name,
            algorithm_version=algorithm_version,
            status=status,
            total_candidates=total_candidates,
            unique_sequences=unique_sequences,
            eligible_candidates=eligible_candidates,
            ineligible_candidates=ineligible_candidates,
            total_fronts=total_fronts,
            front_counts=front_counts,
            cohort_fingerprint=cohort_fingerprint,
            allow_mock=allow_mock,
            warnings=warnings,
            execution_metadata=execution_metadata,
        )
        self._session.add(record)
        self._session.flush()
        return record

    def add_candidate_result(
        self,
        ranking_result_id: str,
        ranking_run_id: str,
        generation_id: str,
        candidate_id: str,
        sequence_sha256: str,
        sequence_length: int,
        pareto_status: str,
        eligibility_status: str,
        pareto_rank: Optional[int] = None,
        exclusion_reason: Optional[str] = None,
        solubility_score: Optional[float] = None,
        melting_temperature_score: Optional[float] = None,
        raw_objectives: Optional[Dict[str, Optional[float]]] = None,
        missing_objectives: Optional[List[str]] = None,
        occurrence_count: int = 1,
        is_duplicate: bool = False,
        aggregated_candidate_ids: Optional[List[str]] = None,
        source_models: Optional[List[str]] = None,
        is_mock: bool = False,
        provenance_snapshot: Optional[Dict[str, Any]] = None,
    ) -> CandidateRankingResultModel:
        """Record an individual candidate's ranking evaluation result."""
        result = CandidateRankingResultModel(
            ranking_result_id=ranking_result_id,
            ranking_run_id=ranking_run_id,
            generation_id=generation_id,
            candidate_id=candidate_id,
            sequence_sha256=sequence_sha256,
            sequence_length=sequence_length,
            pareto_rank=pareto_rank,
            pareto_status=pareto_status,
            eligibility_status=eligibility_status,
            exclusion_reason=exclusion_reason,
            solubility_score=solubility_score,
            melting_temperature_score=melting_temperature_score,
            raw_objectives=raw_objectives,
            missing_objectives=missing_objectives,
            occurrence_count=occurrence_count,
            is_duplicate=is_duplicate,
            aggregated_candidate_ids=aggregated_candidate_ids,
            source_models=source_models,
            is_mock=is_mock,
            provenance_snapshot=provenance_snapshot,
        )
        self._session.add(result)
        self._session.flush()
        return result

    def get_run_by_id(self, ranking_run_id: str) -> Optional[RankingRunModel]:
        """Retrieve ranking run by primary key, eagerly loading candidate results."""
        stmt = (
            select(RankingRunModel)
            .where(RankingRunModel.ranking_run_id == ranking_run_id)
            .options(selectinload(RankingRunModel.results))
        )
        return self._session.scalars(stmt).first()

    def get_latest_run_for_generation(
        self,
        generation_id: str,
        profile_id: Optional[str] = None,
    ) -> Optional[RankingRunModel]:
        """Retrieve the latest ranking run for a generation, optionally filtered by profile_id."""
        stmt = select(RankingRunModel).where(RankingRunModel.generation_id == generation_id)
        if profile_id is not None:
            stmt = stmt.where(RankingRunModel.profile_id == profile_id)
        stmt = (
            stmt.options(selectinload(RankingRunModel.results))
            .order_by(
                RankingRunModel.created_at.desc(),
                RankingRunModel.ranking_run_id.desc(),
            )
        )
        return self._session.scalars(stmt).first()

    def list_runs_for_generation(self, generation_id: str) -> List[RankingRunModel]:
        """Retrieve all historical ranking runs for a generation, ordered newest first."""
        stmt = (
            select(RankingRunModel)
            .where(RankingRunModel.generation_id == generation_id)
            .order_by(RankingRunModel.created_at.desc())
        )
        return list(self._session.scalars(stmt).all())

    def get_results_for_run(self, ranking_run_id: str) -> List[CandidateRankingResultModel]:
        """Retrieve all candidate ranking results for a specific run."""
        stmt = (
            select(CandidateRankingResultModel)
            .where(CandidateRankingResultModel.ranking_run_id == ranking_run_id)
            .order_by(
                CandidateRankingResultModel.pareto_rank.nulls_last(),
                CandidateRankingResultModel.candidate_id,
            )
        )
        return list(self._session.scalars(stmt).all())
