"""FastAPI router for multi-objective Pareto candidate ranking and retrieval."""

import logging
from typing import Optional
from fastapi import APIRouter, HTTPException, Query, status

from backend.schemas.ranking import (
    ParetoRankingResponse,
    RankingCohortRequest,
)
from backend.services.ranking_service import ranking_service

logger = logging.getLogger("backend.api.ranking")

router = APIRouter(prefix="/api/ranking", tags=["Candidate Pareto Ranking"])


@router.post(
    "/cohort",
    response_model=ParetoRankingResponse,
    status_code=status.HTTP_200_OK,
    summary="Execute and persist Pareto candidate ranking for a generation cohort",
    description=(
        "Executes multi-objective Pareto optimization (Profile A: NetSolP solubility maximization "
        "and TmProt melting temperature maximization) on candidate sequences from the specified "
        "generation run. Evaluates complete-case eligibility, coalesces duplicate sequences, enforces "
        "provenance compatibility, assigns non-dominated fronts, and atomically persists the run "
        "and candidate-level results to SQLite."
    ),
)
def rank_cohort(request: RankingCohortRequest) -> ParetoRankingResponse:
    """Execute Profile A Pareto ranking across candidates in a generation run and persist results."""
    return ranking_service.rank_and_persist_generation(
        generation_id=request.generation_id,
        profile_id=request.profile_id,
        allow_mock=request.allow_mock,
        require_complete_provenance=request.require_complete_provenance,
        min_alignment_coverage=request.min_alignment_coverage,
    )


@router.get(
    "/runs/{ranking_run_id}",
    response_model=ParetoRankingResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve specific historical immutable Pareto ranking run by ID",
    description=(
        "Retrieves a specific immutable historical Pareto ranking execution run by its unique identifier."
    ),
)
def get_ranking_run(ranking_run_id: str) -> ParetoRankingResponse:
    """Retrieve an immutable historical ranking run by its ID."""
    return ranking_service.get_ranking_run_by_id(ranking_run_id=ranking_run_id)


@router.get(
    "/{generation_id}",
    response_model=ParetoRankingResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve latest persisted Pareto ranking for a generation",
    description=(
        "Retrieves the latest persisted Pareto ranking results for the specified generation, "
        "optionally filtered by objective profile. Performs no re-execution, mutation, or inference "
        "during retrieval (strictly read-only). When profile_id is explicitly requested, retrieval is "
        "strictly isolated to runs of that profile. When omitted, preserves global latest retrieval. "
        "Checks and reports whether newer predictions have made this ranking run stale."
    ),
)
def get_latest_ranking(
    generation_id: str,
    profile_id: Optional[str] = Query(
        None,
        description="Optional objective profile identifier (e.g. 'profile_a_biophysical', 'profile_b_structural')",
    ),
) -> ParetoRankingResponse:
    """Retrieve the latest immutable ranking run for a generation, optionally filtered by profile."""
    return ranking_service.get_latest_ranking_for_generation(
        generation_id=generation_id,
        profile_id=profile_id,
    )
