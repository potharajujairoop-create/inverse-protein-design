"""Repository for CandidateModel queries and persistence."""

import hashlib
from typing import Optional, Tuple
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.persistence.models.generation import CandidateModel
from backend.persistence.repositories.base import BaseRepository
from orchestration.candidate_aggregator import normalize_and_validate_sequence


class CandidateSequenceCollisionError(ValueError):
    """Raised when an incoming candidate sequence collides with an existing candidate ID but has different sequence text."""

    def __init__(self, candidate_id: str, existing_sequence: str, incoming_sequence: str):
        self.candidate_id = candidate_id
        self.existing_sequence = existing_sequence
        self.incoming_sequence = incoming_sequence
        super().__init__(
            f"Candidate collision detected for '{candidate_id}': "
            f"stored sequence (len={len(existing_sequence)}) does not match incoming sequence (len={len(incoming_sequence)})."
        )


class CandidateRepository(BaseRepository):
    """Encapsulates querying and persisting candidate amino acid sequences."""

    def get_by_id(self, candidate_id: str) -> Optional[CandidateModel]:
        """
        Retrieve candidate record by primary key or truncated candidate_id prefix.
        
        If candidate_id is 69 characters (canonical 'cand_' + 64 hex), performs a direct primary key lookup.
        If shorter (e.g. 17-char 'cand_' + 12 hex), delegates to get_by_truncated_id.
        """
        if len(candidate_id) == 69:
            return self._session.get(CandidateModel, candidate_id)
        return self.get_by_truncated_id(candidate_id)

    def get_by_truncated_id(self, truncated_id: str) -> Optional[CandidateModel]:
        """
        Retrieve candidate record matching a truncated candidate_id prefix.
        
        Returns:
            CandidateModel if exactly one candidate matches the prefix, or None if no match.
            
        Raises:
            CandidateSequenceCollisionError: If multiple distinct candidate records match
            the same prefix.
        """
        stmt = select(CandidateModel).where(CandidateModel.candidate_id.startswith(truncated_id))
        matches = list(self._session.scalars(stmt).all())
        if not matches:
            return None
        if len(matches) == 1:
            return matches[0]
        # Ambiguous prefix / collision detected
        raise CandidateSequenceCollisionError(
            candidate_id=truncated_id,
            existing_sequence=matches[0].sequence_text,
            incoming_sequence=matches[1].sequence_text,
        )

    def get_by_sha256(self, sequence_sha256: str) -> Optional[CandidateModel]:
        """Retrieve candidate record by exact 64-character SHA-256 digest."""
        stmt = select(CandidateModel).where(CandidateModel.sequence_sha256 == sequence_sha256)
        return self._session.scalars(stmt).first()

    def create_or_get(self, sequence_text: str) -> Tuple[CandidateModel, bool]:
        """
        Normalize sequence, derive SHA-256 and candidate_id, and retrieve or insert candidate.
        
        Returns:
            Tuple[CandidateModel, bool]: (candidate, True) if newly inserted,
            or (candidate, False) if an identical existing record was found.
            
        Raises:
            CandidateSequenceCollisionError: If an existing record with the same ID
            has a different sequence text.
        """
        normalized = normalize_and_validate_sequence(sequence_text)
        seq_sha = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        cand_id = f"cand_{seq_sha}"

        existing = self.get_by_id(cand_id)
        if existing is not None:
            if existing.sequence_text != normalized:
                raise CandidateSequenceCollisionError(
                    candidate_id=cand_id,
                    existing_sequence=existing.sequence_text,
                    incoming_sequence=normalized,
                )
            return existing, False

        candidate = CandidateModel(
            candidate_id=cand_id,
            sequence_sha256=seq_sha,
            sequence_text=normalized,
            sequence_length=len(normalized),
        )
        self._session.add(candidate)
        self._session.flush()
        return candidate, True

    def add(self, candidate: CandidateModel) -> CandidateModel:
        """Add a new CandidateModel instance directly to session."""
        self._session.add(candidate)
        self._session.flush()
        return candidate
