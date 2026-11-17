"""FastAPI router for multi-model baseline sequence generation and candidate retrieval."""

from fastapi import APIRouter, status

from backend.schemas.generation import (
    BaselineGenerationRequest,
    BaselineGenerationResponse,
)
from backend.services.generation_service import generation_service

router = APIRouter(prefix="/api/generation", tags=["Candidate Sequence Generation"])


@router.post(
    "/baseline",
    response_model=BaselineGenerationResponse,
    status_code=status.HTTP_200_OK,
    summary="Execute multi-model baseline inverse-folding sequence generation",
    description=(
        "Executes ProteinSolver, ProteinMPNN, and ESM-IF1 sequentially on the target structure chain, "
        "aggregates and deduplicates candidate sequences while preserving native model scores and provenance."
    ),
)
def generate_baseline(request: BaselineGenerationRequest) -> BaselineGenerationResponse:
    """Generate candidate sequences using all three baseline models automatically."""
    return generation_service.generate_baseline(request)


@router.get(
    "/{generation_id}",
    response_model=BaselineGenerationResponse,
    status_code=status.HTTP_200_OK,
    summary="Retrieve previously generated candidate collection",
    description="Fetches a completed baseline generation run by its unique generation ID.",
)
def get_generation(generation_id: str) -> BaselineGenerationResponse:
    """Retrieve generation outcomes and deduplicated candidates for a previous run."""
    return generation_service.get_generation(generation_id)
