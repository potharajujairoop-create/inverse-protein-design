"""Repository for GenerationModel and GenerationCandidateModel persistence."""

from typing import Optional, List, Dict, Any
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from backend.persistence.models.generation import GenerationModel, GenerationCandidateModel
from backend.persistence.repositories.base import BaseRepository


class GenerationRepository(BaseRepository):
    """Encapsulates querying and persisting generation runs and candidate provenance events."""

    def get_by_id(self, generation_id: str) -> Optional[GenerationModel]:
        """Retrieve generation run by primary key."""
        return self._session.get(GenerationModel, generation_id)

    def create(
        self,
        generation_id: str,
        prompt_source: str,
        status: str = "pending",
        total_candidates: int = 0,
    ) -> GenerationModel:
        """Create and persist a new GenerationModel."""
        gen = GenerationModel(
            generation_id=generation_id,
            prompt_source=prompt_source,
            status=status,
            total_candidates=total_candidates,
        )
        self._session.add(gen)
        self._session.flush()
        return gen

    def update_status(
        self,
        generation_id: str,
        status: str,
        total_candidates: Optional[int] = None,
    ) -> GenerationModel:
        """Update status and candidate count for a generation run."""
        gen = self.get_by_id(generation_id)
        if gen is None:
            raise KeyError(f"Generation '{generation_id}' not found.")
        gen.status = status
        if total_candidates is not None:
            gen.total_candidates = total_candidates
        self._session.flush()
        return gen

    def add_provenance(
        self,
        provenance_id: str,
        generation_id: str,
        candidate_id: str,
        generator_name: str,
        attempt_number: int,
        model_name: str,
        model_version: str,
        temperature: Optional[float] = None,
        seed: Optional[int] = None,
        score: Optional[float] = None,
        raw_metadata: Optional[Dict[str, Any]] = None,
    ) -> GenerationCandidateModel:
        """Record a single candidate generation provenance event."""
        prov = GenerationCandidateModel(
            provenance_id=provenance_id,
            generation_id=generation_id,
            candidate_id=candidate_id,
            generator_name=generator_name,
            attempt_number=attempt_number,
            model_name=model_name,
            model_version=model_version,
            temperature=temperature,
            seed=seed,
            score=score,
            raw_metadata=raw_metadata,
        )
        self._session.add(prov)
        self._session.flush()
        return prov

    def get_provenance_records(self, generation_id: str) -> List[GenerationCandidateModel]:
        """Retrieve all provenance records associated with a generation run."""
        stmt = (
            select(GenerationCandidateModel)
            .where(GenerationCandidateModel.generation_id == generation_id)
            .options(joinedload(GenerationCandidateModel.candidate))
            .order_by(GenerationCandidateModel.attempt_number)
        )
        return list(self._session.scalars(stmt).all())
