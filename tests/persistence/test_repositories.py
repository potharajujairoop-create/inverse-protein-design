"""Tests for CandidateRepository and GenerationRepository abstractions."""

import collections.abc
import hashlib
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.persistence.models.generation import CandidateModel
from backend.persistence.repositories.candidate_repo import (
    CandidateRepository,
    CandidateSequenceCollisionError,
)
from backend.persistence.repositories.generation_repo import GenerationRepository


def test_candidate_repository_create_or_get(test_session: Session):
    """Verify CandidateRepository normalizes sequences, returns (candidate, created) tuple, and avoids duplicate insertions."""
    repo = CandidateRepository(test_session)

    # Sequence with mixed case and leading/trailing whitespace
    raw_seq = "  nlyiqwlkdggpssgrppps  "
    cand1, created1 = repo.create_or_get(raw_seq)
    test_session.commit()

    assert created1 is True
    assert isinstance(cand1, CandidateModel)
    assert cand1.sequence_text == "NLYIQWLKDGGPSSGRPPPS"
    assert cand1.sequence_length == 20
    assert cand1.candidate_id.startswith("cand_")

    # Second invocation with exact same or normalized sequence should return identical row with created=False
    cand2, created2 = repo.create_or_get("NLYIQWLKDGGPSSGRPPPS")
    assert created2 is False
    assert cand1.candidate_id == cand2.candidate_id


def test_candidate_repository_get_by_sha256(test_session: Session):
    """Verify lookup by exact SHA-256 digest."""
    repo = CandidateRepository(test_session)
    cand, created = repo.create_or_get("ACDEFGHIKLMNPQRSTVWY")
    assert created is True
    test_session.commit()

    found = repo.get_by_sha256(cand.sequence_sha256)
    assert found is not None
    assert found.candidate_id == cand.candidate_id


def test_generation_repository_workflow(test_session: Session):
    """Verify GenerationRepository creation, status update, and provenance retrieval."""
    cand_repo = CandidateRepository(test_session)
    gen_repo = GenerationRepository(test_session)

    cand, created = cand_repo.create_or_get("ACDEFGHIKLMNPQRSTVWY")
    assert created is True
    gen = gen_repo.create("gen_repo_test", "1L2Y_A", status="pending")
    test_session.commit()

    assert gen.status == "pending"
    assert gen.total_candidates == 0

    # Update generation status
    gen_repo.update_status("gen_repo_test", status="completed", total_candidates=1)
    test_session.commit()

    updated = gen_repo.get_by_id("gen_repo_test")
    assert updated.status == "completed"
    assert updated.total_candidates == 1

    # Attach provenance
    gen_repo.add_provenance(
        provenance_id="prov_repo_1",
        generation_id="gen_repo_test",
        candidate_id=cand.candidate_id,
        generator_name="proteinmpnn",
        attempt_number=1,
        model_name="proteinmpnn",
        model_version="v_48_020",
        score=0.95,
    )
    test_session.commit()

    provs = gen_repo.get_provenance_records("gen_repo_test")
    assert len(provs) == 1
    assert provs[0].generator_name == "proteinmpnn"
    assert provs[0].score == 0.95


def test_candidate_creation_and_digest_agreement(test_session: Session):
    """Verify newly created candidate returns (CandidateModel, True) with digest agreement."""
    repo = CandidateRepository(test_session)
    seq = "ACDEFGHIKLMNPQRSTVWY"
    result = repo.create_or_get(seq)
    test_session.commit()

    # 1. New candidate returns a two-element tuple
    assert isinstance(result, tuple)
    assert len(result) == 2

    # 2. Tuple element zero is a CandidateModel
    cand, created = result
    assert isinstance(cand, CandidateModel)

    # 3. Tuple element one is exactly True for a new candidate
    assert created is True

    expected_sha = hashlib.sha256(seq.encode("utf-8")).hexdigest()
    assert cand.sequence_text == seq
    assert cand.sequence_sha256 == expected_sha
    assert cand.candidate_id == f"cand_{expected_sha}"
    assert cand.sequence_length == len(seq)


def test_candidate_deduplication_whitespace_and_case(test_session: Session):
    """Verify deduplication works for variations in whitespace and case."""
    repo = CandidateRepository(test_session)

    # 1. First insert lowercase with spaces
    cand1, created1 = repo.create_or_get("  acdefghiklmnpqrstvwy  ")
    test_session.commit()
    assert created1 is True
    assert cand1.sequence_text == "ACDEFGHIKLMNPQRSTVWY"

    # 2. Re-request with canonical uppercase sequence
    cand2, created2 = repo.create_or_get("ACDEFGHIKLMNPQRSTVWY")
    assert created2 is False
    assert cand2.candidate_id == cand1.candidate_id
    assert cand2.sequence_text == cand1.sequence_text

    # 3. Re-request with trailing newline and lowercase
    cand3, created3 = repo.create_or_get("acdefghiklmnpqrstvwy\n")
    assert created3 is False
    assert cand3.candidate_id == cand1.candidate_id

    # Verify database has exactly 1 row
    candidates_count = len(test_session.scalars(select(CandidateModel)).all())
    assert candidates_count == 1


def test_candidate_model_not_iterable(test_session: Session):
    """Verify CandidateModel is a normal SQLAlchemy entity and does not implement __iter__."""
    repo = CandidateRepository(test_session)
    cand, created = repo.create_or_get("ACDEFGHIKLMNPQRSTVWY")
    test_session.commit()

    # 1. CandidateModel is not iterable
    assert not isinstance(cand, collections.abc.Iterable)
    assert not hasattr(cand, "__iter__")

    # 2. list(candidate) raises TypeError
    with pytest.raises(TypeError, match="'CandidateModel' object is not iterable"):
        list(cand)

    # 3. Cannot iterate over candidate
    with pytest.raises(TypeError, match="'CandidateModel' object is not iterable"):
        for _ in cand:
            pass

    # 4. No runtime _created or created property on CandidateModel
    assert not hasattr(cand, "_created")
    assert not hasattr(cand, "created")


def test_candidate_simulated_sha256_collision_detection(test_session: Session, monkeypatch):
    """Verify simulated SHA-256 collision raises CandidateSequenceCollisionError and leaves DB unchanged."""
    repo = CandidateRepository(test_session)

    # 1. Establish initial legitimate candidate in DB
    seq_orig = "ACDEFGHIKLMNPQRSTVWY"
    cand_orig, created_orig = repo.create_or_get(seq_orig)
    test_session.commit()

    orig_id = cand_orig.candidate_id
    orig_sha = cand_orig.sequence_sha256
    assert created_orig is True

    # 2. Define an incoming sequence with different residues
    seq_colliding = "WVTSRQPNMLKIHGFEDCA"

    class CollidingShaMock:
        def __init__(self, digest_val):
            self._digest_val = digest_val

        def hexdigest(self):
            return self._digest_val

    real_sha256 = hashlib.sha256

    def mock_sha256(data):
        # If hashing the colliding sequence, return orig_sha digest
        if data == seq_colliding.encode("utf-8"):
            return CollidingShaMock(orig_sha)
        return real_sha256(data)

    monkeypatch.setattr("backend.persistence.repositories.candidate_repo.hashlib.sha256", mock_sha256)

    # 3. Attempt create_or_get with the colliding sequence - must raise CandidateSequenceCollisionError
    with pytest.raises(CandidateSequenceCollisionError) as exc_info:
        repo.create_or_get(seq_colliding)

    # 4. Verify explicit error attributes
    assert exc_info.value.candidate_id == orig_id
    assert exc_info.value.existing_sequence == seq_orig
    assert exc_info.value.incoming_sequence == seq_colliding
    assert "Candidate collision detected" in str(exc_info.value)

    # 5. Confirm existing database record remains unchanged
    stored_candidate = repo.get_by_id(orig_id)
    assert stored_candidate is not None
    assert stored_candidate.sequence_text == seq_orig
    assert stored_candidate.sequence_length == len(seq_orig)

    # 6. Verify safe transaction rollback
    test_session.rollback()

    # Re-verify database state after rollback
    stored_after_rollback = repo.get_by_id(orig_id)
    assert stored_after_rollback is not None
    assert stored_after_rollback.sequence_text == seq_orig

    all_cands = test_session.scalars(select(CandidateModel)).all()
    assert len(all_cands) == 1
    assert all_cands[0].sequence_text == seq_orig

    # Verify session remains operational for further legitimate operations
    cand_new, created_new = repo.create_or_get("MNKLLQW")
    test_session.commit()
    assert created_new is True
    assert cand_new.sequence_text == "MNKLLQW"
    assert len(test_session.scalars(select(CandidateModel)).all()) == 2
