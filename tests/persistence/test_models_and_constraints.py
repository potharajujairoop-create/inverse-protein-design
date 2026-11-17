"""Tests for ORM models, relational foreign keys, check constraints, and unique indexes."""

import hashlib
import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.persistence.models.generation import (
    GenerationModel,
    CandidateModel,
    GenerationCandidateModel,
)


def _make_candidate(seq: str = "NLYIQWLKDGGPSSGRPPPS") -> CandidateModel:
    seq_sha = hashlib.sha256(seq.encode("utf-8")).hexdigest()
    cand_id = f"cand_{seq_sha}"
    return CandidateModel(
        candidate_id=cand_id,
        sequence_sha256=seq_sha,
        sequence_text=seq,
        sequence_length=len(seq),
    )


def test_generation_insertion_and_retrieval(test_session: Session):
    """Verify GenerationModel can be inserted and queried with status check."""
    gen = GenerationModel(
        generation_id="gen_001",
        prompt_source="1L2Y_A",
        status="pending",
        total_candidates=10,
    )
    test_session.add(gen)
    test_session.commit()

    retrieved = test_session.get(GenerationModel, "gen_001")
    assert retrieved is not None
    assert retrieved.generation_id == "gen_001"
    assert retrieved.prompt_source == "1L2Y_A"
    assert retrieved.status == "pending"
    assert retrieved.total_candidates == 10


def test_candidate_insertion_and_retrieval(test_session: Session):
    """Verify CandidateModel insertion and format retrieval."""
    cand = _make_candidate()
    test_session.add(cand)
    test_session.commit()

    retrieved = test_session.get(CandidateModel, cand.candidate_id)
    assert retrieved is not None
    assert retrieved.candidate_id == cand.candidate_id
    assert retrieved.sequence_sha256 == cand.sequence_sha256
    assert retrieved.sequence_text == "NLYIQWLKDGGPSSGRPPPS"
    assert retrieved.sequence_length == 20


def test_provenance_insertion(test_session: Session):
    """Verify GenerationCandidateModel relates generations to candidates."""
    gen = GenerationModel(generation_id="gen_prov_1", prompt_source="1L2Y_A", status="completed")
    cand = _make_candidate()
    test_session.add_all([gen, cand])
    test_session.commit()

    prov = GenerationCandidateModel(
        provenance_id="prov_001",
        generation_id="gen_prov_1",
        candidate_id=cand.candidate_id,
        generator_name="proteinmpnn",
        attempt_number=1,
        model_name="proteinmpnn",
        model_version="v_48_020",
        temperature=0.1,
        seed=42,
        score=1.45,
        raw_metadata={"recovery": 0.85},
    )
    test_session.add(prov)
    test_session.commit()

    retrieved = test_session.get(GenerationCandidateModel, "prov_001")
    assert retrieved is not None
    assert retrieved.generator_name == "proteinmpnn"
    assert retrieved.generation.prompt_source == "1L2Y_A"
    assert retrieved.candidate.sequence_text == "NLYIQWLKDGGPSSGRPPPS"


def test_foreign_key_violation_rejection(test_session: Session):
    """Verify SQLite foreign key enforcement rejects orphan provenance records."""
    cand = _make_candidate()
    test_session.add(cand)
    test_session.commit()

    # Orphan generation_id 'non_existent_gen'
    orphan_prov = GenerationCandidateModel(
        provenance_id="prov_orphan",
        generation_id="non_existent_gen",
        candidate_id=cand.candidate_id,
        generator_name="esmif1",
        attempt_number=1,
        model_name="esmif1",
        model_version="v1",
    )
    test_session.add(orphan_prov)
    with pytest.raises(IntegrityError):
        test_session.commit()
    test_session.rollback()


def test_candidate_id_format_mismatch_rejection(test_session: Session):
    """Verify chk_cand_id_format rejects candidate_id not matching ('cand_' || sequence_sha256)."""
    valid_sha = hashlib.sha256(b"ACDEF").hexdigest()
    invalid_cand = CandidateModel(
        candidate_id="cand_wrong_hash_1234567890",
        sequence_sha256=valid_sha,
        sequence_text="ACDEF",
        sequence_length=5,
    )
    test_session.add(invalid_cand)
    with pytest.raises(IntegrityError):
        test_session.commit()
    test_session.rollback()


def test_sha256_format_validation_rejection(test_session: Session):
    """Verify chk_cand_sha256_format rejects uppercase, short, or non-hex digests."""
    # 1. Uppercase characters
    upper_sha = "A" + "a" * 63
    cand_upper = CandidateModel(
        candidate_id=f"cand_{upper_sha}",
        sequence_sha256=upper_sha,
        sequence_text="ACDEF",
        sequence_length=5,
    )
    test_session.add(cand_upper)
    with pytest.raises(IntegrityError):
        test_session.commit()
    test_session.rollback()

    # 2. Length != 64
    short_sha = "a" * 63
    cand_short = CandidateModel(
        candidate_id=f"cand_{short_sha}",
        sequence_sha256=short_sha,
        sequence_text="ACDEF",
        sequence_length=5,
    )
    test_session.add(cand_short)
    with pytest.raises(IntegrityError):
        test_session.commit()
    test_session.rollback()


def test_duplicate_candidate_identity_rejection(test_session: Session):
    """Verify primary key and unique constraint prevent duplicate candidate sequence hashes."""
    cand1 = _make_candidate("ACDEF")
    cand2 = _make_candidate("ACDEF")

    test_session.add(cand1)
    test_session.commit()

    test_session.add(cand2)
    with pytest.raises(IntegrityError):
        test_session.commit()
    test_session.rollback()


def test_multiple_provenance_events_without_accidental_collapse(test_session: Session):
    """Verify separate generator models or runs can reference the same candidate sequence."""
    gen = GenerationModel(generation_id="gen_multi_prov", prompt_source="1L2Y_A", status="completed")
    cand = _make_candidate()
    test_session.add_all([gen, cand])
    test_session.commit()

    # Provenance 1: ProteinMPNN
    prov1 = GenerationCandidateModel(
        provenance_id="prov_multi_1",
        generation_id="gen_multi_prov",
        candidate_id=cand.candidate_id,
        generator_name="proteinmpnn",
        attempt_number=1,
        model_name="proteinmpnn",
        model_version="v1",
    )
    # Provenance 2: ESM-IF1 (same candidate, same generation, different generator)
    prov2 = GenerationCandidateModel(
        provenance_id="prov_multi_2",
        generation_id="gen_multi_prov",
        candidate_id=cand.candidate_id,
        generator_name="esmif1",
        attempt_number=1,
        model_name="esmif1",
        model_version="v1",
    )
    # Provenance 3: ProteinMPNN retry/attempt 2
    prov3 = GenerationCandidateModel(
        provenance_id="prov_multi_3",
        generation_id="gen_multi_prov",
        candidate_id=cand.candidate_id,
        generator_name="proteinmpnn",
        attempt_number=2,
        model_name="proteinmpnn",
        model_version="v1",
    )
    test_session.add_all([prov1, prov2, prov3])
    test_session.commit()

    # Verify all 3 distinct provenance events were preserved
    provs = test_session.query(GenerationCandidateModel).filter_by(generation_id="gen_multi_prov").all()
    assert len(provs) == 3
    assert {p.generator_name for p in provs} == {"proteinmpnn", "esmif1"}


def test_duplicate_provenance_event_collision(test_session: Session):
    """Verify unique constraint prevents identical (generation, candidate, generator, attempt)."""
    gen = GenerationModel(generation_id="gen_dup_prov", prompt_source="1L2Y_A", status="completed")
    cand = _make_candidate()
    test_session.add_all([gen, cand])
    test_session.commit()

    prov1 = GenerationCandidateModel(
        provenance_id="prov_dup_1",
        generation_id="gen_dup_prov",
        candidate_id=cand.candidate_id,
        generator_name="proteinmpnn",
        attempt_number=1,
        model_name="proteinmpnn",
        model_version="v1",
    )
    prov2 = GenerationCandidateModel(
        provenance_id="prov_dup_2",
        generation_id="gen_dup_prov",
        candidate_id=cand.candidate_id,
        generator_name="proteinmpnn",
        attempt_number=1,  # Same attempt number and generator!
        model_name="proteinmpnn",
        model_version="v1",
    )
    test_session.add(prov1)
    test_session.commit()

    test_session.add(prov2)
    with pytest.raises(IntegrityError):
        test_session.commit()
    test_session.rollback()


def test_positive_attempt_number_check(test_session: Session):
    """Verify chk_gen_cand_attempt rejects attempt_number < 1."""
    gen = GenerationModel(generation_id="gen_neg_attempt", prompt_source="1L2Y_A", status="completed")
    cand = _make_candidate()
    test_session.add_all([gen, cand])
    test_session.commit()

    prov_invalid = GenerationCandidateModel(
        provenance_id="prov_invalid_att",
        generation_id="gen_neg_attempt",
        candidate_id=cand.candidate_id,
        generator_name="proteinmpnn",
        attempt_number=0,  # Invalid: must be >= 1
        model_name="proteinmpnn",
        model_version="v1",
    )
    test_session.add(prov_invalid)
    with pytest.raises(IntegrityError):
        test_session.commit()
    test_session.rollback()
