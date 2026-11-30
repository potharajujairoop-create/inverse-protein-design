"""
Comprehensive unit and integration tests for Structural Metric Extraction (Stage 5B-4F-5A-2).

Verifies:
1. Exact extraction and bitwise correspondence for all 12 candidates in gen_4cb21ac2da85 against authoritative Stage 5B-4F-4A-3 records.
2. Missing structure prediction handling (explicit status and machine-readable reason).
3. Missing structural evaluation handling (explicit status and machine-readable reason).
4. Generation scoping (rejects/ignores records from other generations, e.g. gen_09bdc39d3461).
5. Target structure and chain validation (rejects mismatched targets and chains).
6. Ambiguous / conflicting records (detects duplicate completed records, rejects picking merely by newest timestamp).
7. Invalid pLDDT values (NaN, +Inf, -Inf, negative, >100.0).
8. Invalid fixed-alignment TM-like scores (NaN, +Inf, -Inf, negative, >1.0).
9. Candidate generation membership validation (rejects candidates not in cohort).
10. Explicit machine-readable exclusion reasons.
11. Preservation of descriptive structural quality metadata (valid pairs, coverage, RMSD) without Pareto substitution.
12. Preservation of Profile A ranking behaviour and production readiness gating for Profiles B & C.
"""

import hashlib
import json
import math
import sqlite3
from typing import Any, Dict, List, Optional
import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.persistence.session import configure_sqlite_engine

from backend.persistence.models.base import Base
from backend.persistence.models.generation import (
    GenerationModel,
    CandidateModel,
    GenerationCandidateModel,
)
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.schemas.ranking import (
    AVAILABLE_PROFILES,
    BIOPHYSICAL_PROFILE_A,
    STRUCTURAL_PROFILE_B,
    COMBINED_PROFILE_C,
    RankingCandidateInput,
)
from backend.services.ranking_service import RankingService
from backend.services.structural_metric_extractor import (
    StructuralMetricExtractor,
    StructuralExtractionStatus,
    StructuralExclusionReason,
    CandidateStructuralMetricExtraction,
    structural_metric_extractor,
)


# Authoritative reference data established in Stage 5B-4F-4A-3 for gen_4cb21ac2da85
AUTHORITATIVE_STAGE_5B_4F_4A_3 = {
    "cand_00ea61fa8c0f": {
        "mean_plddt": 57.05,
        "fixed_alignment_tm_score": 0.0084,
        "ca_rmsd_angstrom": 7.6666,
        "valid_coordinate_pair_count": 20,
        "prediction_id": "spred_b21c72dd03c34a7794f6a9c4b22972dd",
        "evaluation_id": "seval_cf81b135e55048848b07c31d4c8cd33b",
    },
    "cand_05f49a2aa487": {
        "mean_plddt": 57.9,
        "fixed_alignment_tm_score": 0.0151,
        "ca_rmsd_angstrom": 7.7869,
        "valid_coordinate_pair_count": 20,
        "prediction_id": "spred_0b90635fb43344e492ab18fa4e410924",
        "evaluation_id": "seval_4f552f258256427c9072d9ca1e18f03d",
    },
    "cand_0d61f16c0539": {
        "mean_plddt": 82.3,
        "fixed_alignment_tm_score": 0.0115,
        "ca_rmsd_angstrom": 7.4452,
        "valid_coordinate_pair_count": 20,
        "prediction_id": "spred_7e525b8197fc4bd787a75dc1ddda4dfb",
        "evaluation_id": "seval_cacd490594814d1aa4fba181f93d11cd",
    },
    "cand_2393c2d99b3e": {
        "mean_plddt": 82.1,
        "fixed_alignment_tm_score": 0.0085,
        "ca_rmsd_angstrom": 7.9035,
        "valid_coordinate_pair_count": 20,
        "prediction_id": "spred_77c1e075ef6d471c8438e29b4ff101f8",
        "evaluation_id": "seval_bee131aa53bd4dfca48010248bb497d6",
    },
    "cand_30bec766fb13": {
        "mean_plddt": 61.75,
        "fixed_alignment_tm_score": 0.085,
        "ca_rmsd_angstrom": 2.5297,
        "valid_coordinate_pair_count": 20,
        "prediction_id": "spred_7adb1e970e7d4288a73c8e609f3917c8",
        "evaluation_id": "seval_02c89b8d28a046c7a417f0eac1f1a82a",
    },
    "cand_81e767a3d563": {
        "mean_plddt": 64.05,
        "fixed_alignment_tm_score": 0.0397,
        "ca_rmsd_angstrom": 7.9418,
        "valid_coordinate_pair_count": 20,
        "prediction_id": "spred_050ecb9fd1024df1bbb8d8b9e1d81d11",
        "evaluation_id": "seval_245061fc083e43b6bfa663ed5ba7371d",
    },
    "cand_99fb2842c652": {
        "mean_plddt": 53.95,
        "fixed_alignment_tm_score": 0.012,
        "ca_rmsd_angstrom": 8.5497,
        "valid_coordinate_pair_count": 20,
        "prediction_id": "spred_ebd9deeb14764926855febc61e0ff8fa",
        "evaluation_id": "seval_c10600745fb1400189a86fb299d95b2e",
    },
    "cand_ac9a0677e5a8": {
        "mean_plddt": 66.9,
        "fixed_alignment_tm_score": 0.016,
        "ca_rmsd_angstrom": 5.8693,
        "valid_coordinate_pair_count": 20,
        "prediction_id": "spred_cdb8e15d223940199feccbdae9000c3d",
        "evaluation_id": "seval_8ba5f884885a4907a9bde732209e5e10",
    },
    "cand_b15eb4a3dc46": {
        "mean_plddt": 75.1,
        "fixed_alignment_tm_score": 0.2082,
        "ca_rmsd_angstrom": 1.7313,
        "valid_coordinate_pair_count": 20,
        "prediction_id": "spred_898875b544014767bb317f4d4e56e40d",
        "evaluation_id": "seval_995feff31887484c982e3c4fc2c68bfc",
    },
    "cand_cffba7dce0e5": {
        "mean_plddt": 57.8,
        "fixed_alignment_tm_score": 0.0535,
        "ca_rmsd_angstrom": 3.6307,
        "valid_coordinate_pair_count": 20,
        "prediction_id": "spred_c55f5ca7ddbb4105966bbcd49d49ab20",
        "evaluation_id": "seval_9f446169e7764173aa9283645f609fcf",
    },
    "cand_eb1beba0cc15": {
        "mean_plddt": 63.6,
        "fixed_alignment_tm_score": 0.0086,
        "ca_rmsd_angstrom": 3.6475,
        "valid_coordinate_pair_count": 8,
        "prediction_id": "spred_f6597e756e9d4e9e90c1fe40e1827963",
        "evaluation_id": "seval_2749be9aacde485c86f3fcc3d314794e",
    },
    "cand_f38d4bc898d3": {
        "mean_plddt": 77.25,
        "fixed_alignment_tm_score": 0.0107,
        "ca_rmsd_angstrom": 6.9574,
        "valid_coordinate_pair_count": 20,
        "prediction_id": "spred_911fc3dbd9fc43af83fb6be411cd1f32",
        "evaluation_id": "seval_545354e2ed7d4737b0ed5ef6da095dcc",
    },
}


# =============================================================================
# Fixtures and Helpers
# =============================================================================

def make_test_candidate(seq: str = "ACDEFGHIKLMNPQRSTVWY"):
    """Creates a valid CandidateModel instance satisfying SQLite check constraints."""
    seq_sha = hashlib.sha256(seq.encode("utf-8")).hexdigest()
    cid = f"cand_{seq_sha}"
    return CandidateModel(
        candidate_id=cid,
        sequence_sha256=seq_sha,
        sequence_text=seq,
        sequence_length=len(seq),
    )


def make_test_prediction(
    candidate_id: str,
    prediction_id: str = "spred_01",
    generation_id: str = "gen_test_01",
    status: str = "completed",
    mean_plddt: Optional[float] = 75.0,
    error_message: Optional[str] = None,
):
    """Creates a valid StructurePredictionModel instance satisfying table constraints."""
    kwargs = {
        "prediction_id": prediction_id,
        "candidate_id": candidate_id,
        "predictor_name": "esmfold",
        "predictor_version": "v1",
        "status": status,
        "mean_plddt": mean_plddt,
        "error_message": error_message,
        "execution_metadata": {"generation_id": generation_id},
    }
    if status == "completed":
        kwargs["output_structure_path"] = "structures/test.pdb"
        kwargs["output_structure_format"] = "pdb"
        kwargs["structure_file_sha256"] = "a" * 64
        kwargs["confidence_provenance"] = "user_declared"
    return StructurePredictionModel(**kwargs)


def make_test_evaluation(
    candidate_id: str,
    prediction_id: str = "spred_01",
    evaluation_id: str = "seval_01",
    target_structure_id: str = "struct_test",
    target_chain_id: str = "A",
    evaluation_status: str = "evaluated",
    fixed_alignment_tm_score: Optional[float] = 0.15,
    ca_rmsd_angstrom: Optional[float] = 5.0,
    error_message: Optional[str] = None,
    skip_reason: Optional[str] = None,
):
    """Creates a valid StructuralEvaluationModel instance satisfying table constraints."""
    kwargs = {
        "evaluation_id": evaluation_id,
        "prediction_id": prediction_id,
        "candidate_id": candidate_id,
        "target_structure_id": target_structure_id,
        "target_chain_id": target_chain_id,
        "evaluation_status": evaluation_status,
        "fixed_alignment_tm_score": fixed_alignment_tm_score,
        "ca_rmsd_angstrom": ca_rmsd_angstrom,
        "error_message": error_message,
        "skip_reason": skip_reason,
    }
    if evaluation_status == "evaluated":
        kwargs["valid_coordinate_pair_count"] = 20
        kwargs["target_coordinate_coverage"] = 1.0
        kwargs["candidate_coordinate_coverage"] = 1.0
        kwargs["geometry_valid"] = 1
        kwargs["rotation_matrix"] = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
        kwargs["translation_vector"] = [0.0, 0.0, 0.0]
        kwargs["tm_score_type"] = "fixed_alignment_tm_score"
    return StructuralEvaluationModel(**kwargs)


@pytest.fixture
def prod_db_session():
    """Provides a read-only session to the existing data/ipdp.db for target cohort validation."""
    engine = create_engine("sqlite:///data/ipdp.db")
    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def isolated_db_session():
    """Provides an isolated in-memory SQLite database session with PRAGMA ignore_check_constraints."""
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA ignore_check_constraints = ON")
        cursor.close()

    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def isolated_session_factory():
    """Provides an isolated in-memory SQLite session factory for ranking service tests."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    configure_sqlite_engine(engine)
    Base.metadata.create_all(bind=engine)
    return sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


@pytest.fixture
def extractor():
    return StructuralMetricExtractor()


# =============================================================================
# 1. Target Generation gen_4cb21ac2da85 Extraction Tests
# =============================================================================

def test_extract_all_12_candidates_gen_4cb21ac2da85(prod_db_session, extractor):
    """
    Verifies that all 12 candidates in gen_4cb21ac2da85 are extracted with 100% precision,
    matching the authoritative Stage 5B-4F-4A-3 reference records bit-for-bit.
    """
    generation_id = "gen_4cb21ac2da85"
    target_structure_id = "struct_1c99d862e9c1"
    target_chain_id = "A"

    extracted_dict = extractor.extract_for_generation(
        session=prod_db_session,
        generation_id=generation_id,
        target_structure_id=target_structure_id,
        target_chain_id=target_chain_id,
        target_chain_length=20,
    )

    assert len(extracted_dict) == 12

    for short_prefix, expected in AUTHORITATIVE_STAGE_5B_4F_4A_3.items():
        matching_cids = [cid for cid in extracted_dict if cid.startswith(short_prefix)]
        assert len(matching_cids) == 1, f"Expected 1 matching candidate for {short_prefix}"
        cid = matching_cids[0]
        res = extracted_dict[cid]

        # Verify extraction status
        assert res.plddt_status == StructuralExtractionStatus.EXTRACTED
        assert res.tm_score_status == StructuralExtractionStatus.EXTRACTED
        assert res.is_eligible_for_profile_b is True
        assert res.is_eligible_for_profile_c is True

        # Exact numerical value checks
        assert res.mean_plddt == expected["mean_plddt"]
        assert res.fixed_alignment_tm_score == expected["fixed_alignment_tm_score"]

        # Exact record ID linkages
        assert res.plddt_prediction_id == expected["prediction_id"]
        assert res.evaluation_id == expected["evaluation_id"]

        # Quality metadata checks
        assert res.quality_metadata is not None
        assert res.quality_metadata.valid_coordinate_pair_count == expected["valid_coordinate_pair_count"]
        assert res.quality_metadata.ca_rmsd_angstrom == expected["ca_rmsd_angstrom"]
        assert res.quality_metadata.target_coordinate_coverage == 1.0
        assert res.quality_metadata.candidate_coordinate_coverage == 1.0
        assert res.quality_metadata.geometry_valid is True

        # Partial alignment verification for cand_eb1b
        if short_prefix == "cand_eb1beba0cc15":
            assert res.quality_metadata.valid_coordinate_pair_count == 8
            assert res.quality_metadata.alignment_coverage == 0.40
        else:
            assert res.quality_metadata.valid_coordinate_pair_count == 20
            assert res.quality_metadata.alignment_coverage == 1.0


def test_generation_scoping_ignores_other_generation_records(prod_db_session, extractor):
    """
    Verifies that candidates possessing records in multiple generations (e.g. cand_0d61f16c0539
    which has a pending record in gen_09bdc39d3461) correctly select only the gen_4cb21ac2da85 record.
    """
    res = extractor.extract_for_candidate(
        session=prod_db_session,
        generation_id="gen_4cb21ac2da85",
        candidate_id="cand_0d61f16c0539",
        target_structure_id="struct_1c99d862e9c1",
        target_chain_id="A",
    )
    assert res.plddt_status == StructuralExtractionStatus.EXTRACTED
    assert res.mean_plddt == 82.3
    assert res.plddt_prediction_id == "spred_7e525b8197fc4bd787a75dc1ddda4dfb"


# =============================================================================
# 2. Candidate Membership Validation Tests
# =============================================================================

def test_candidate_not_in_generation_rejected(prod_db_session, extractor):
    """Verifies that querying a candidate not belonging to the generation cohort is rejected."""
    res = extractor.extract_for_candidate(
        session=prod_db_session,
        generation_id="gen_4cb21ac2da85",
        candidate_id="cand_non_existent_candidate_hash",
        target_structure_id="struct_1c99d862e9c1",
        target_chain_id="A",
    )
    assert res.plddt_status == StructuralExtractionStatus.INELIGIBLE
    assert res.tm_score_status == StructuralExtractionStatus.INELIGIBLE
    assert res.plddt_exclusion_code == StructuralExclusionReason.CANDIDATE_NOT_IN_GENERATION
    assert res.tm_score_exclusion_code == StructuralExclusionReason.CANDIDATE_NOT_IN_GENERATION
    assert res.is_eligible_for_profile_b is False


# =============================================================================
# 2B. Candidate Prefix Resolution Hardening Tests (Stage 5B-4F-5A-2B)
# =============================================================================

def test_unique_short_candidate_id_resolves_successfully(isolated_db_session, extractor):
    """Verifies that a unique 17-character short candidate ID resolves to its canonical ID and extracts metrics."""
    sha = "a" * 12 + "1" * 52
    cid = f"cand_{sha}"
    short_id = f"cand_{sha[:12]}"

    cand = CandidateModel(candidate_id=cid, sequence_sha256=sha, sequence_text="A"*20, sequence_length=20)
    gen = GenerationModel(generation_id="gen_prefix_01", prompt_source="test", status="completed", total_candidates=1)
    prov = GenerationCandidateModel(provenance_id="prov_p1", generation_id="gen_prefix_01", candidate_id=cid, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")
    pred = make_test_prediction(candidate_id=cid, prediction_id="spred_p1", generation_id="gen_prefix_01", status="completed", mean_plddt=78.5)
    evaluation = make_test_evaluation(candidate_id=cid, prediction_id="spred_p1", evaluation_id="seval_p1", target_structure_id="struct_test", target_chain_id="A", evaluation_status="evaluated", fixed_alignment_tm_score=0.123)

    isolated_db_session.add_all([gen, cand, prov, pred, evaluation])
    isolated_db_session.commit()

    res = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_prefix_01",
        candidate_id=short_id,
        target_structure_id="struct_test",
        target_chain_id="A",
    )
    assert res.plddt_status == StructuralExtractionStatus.EXTRACTED
    assert res.tm_score_status == StructuralExtractionStatus.EXTRACTED
    assert res.mean_plddt == 78.5
    assert res.fixed_alignment_tm_score == 0.123
    assert res.candidate_id == short_id
    assert res.canonical_candidate_id == cid
    assert res.is_eligible_for_profile_b is True


def test_canonical_candidate_id_resolves_successfully(isolated_db_session, extractor):
    """Verifies that a full 69-character canonical candidate ID resolves directly and extracts metrics."""
    sha = "b" * 12 + "2" * 52
    cid = f"cand_{sha}"

    cand = CandidateModel(candidate_id=cid, sequence_sha256=sha, sequence_text="C"*20, sequence_length=20)
    gen = GenerationModel(generation_id="gen_prefix_02", prompt_source="test", status="completed", total_candidates=1)
    prov = GenerationCandidateModel(provenance_id="prov_p2", generation_id="gen_prefix_02", candidate_id=cid, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")
    pred = make_test_prediction(candidate_id=cid, prediction_id="spred_p2", generation_id="gen_prefix_02", status="completed", mean_plddt=85.0)
    evaluation = make_test_evaluation(candidate_id=cid, prediction_id="spred_p2", evaluation_id="seval_p2", target_structure_id="struct_test", target_chain_id="A", evaluation_status="evaluated", fixed_alignment_tm_score=0.456)

    isolated_db_session.add_all([gen, cand, prov, pred, evaluation])
    isolated_db_session.commit()

    res = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_prefix_02",
        candidate_id=cid,
        target_structure_id="struct_test",
        target_chain_id="A",
    )
    assert res.plddt_status == StructuralExtractionStatus.EXTRACTED
    assert res.tm_score_status == StructuralExtractionStatus.EXTRACTED
    assert res.mean_plddt == 85.0
    assert res.fixed_alignment_tm_score == 0.456
    assert res.canonical_candidate_id == cid
    assert res.is_eligible_for_profile_b is True


def test_unknown_candidate_id_rejected_as_not_in_generation(isolated_db_session, extractor):
    """Verifies that an unknown candidate ID returns CANDIDATE_NOT_IN_GENERATION."""
    gen = GenerationModel(generation_id="gen_prefix_03", prompt_source="test", status="completed", total_candidates=0)
    isolated_db_session.add(gen)
    isolated_db_session.commit()

    res = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_prefix_03",
        candidate_id="cand_unknown_prefix_12345",
        target_structure_id="struct_test",
        target_chain_id="A",
    )
    assert res.plddt_status == StructuralExtractionStatus.INELIGIBLE
    assert res.tm_score_status == StructuralExtractionStatus.INELIGIBLE
    assert res.plddt_exclusion_code == StructuralExclusionReason.CANDIDATE_NOT_IN_GENERATION
    assert res.tm_score_exclusion_code == StructuralExclusionReason.CANDIDATE_NOT_IN_GENERATION
    assert res.canonical_candidate_id is None
    assert res.is_eligible_for_profile_b is False


def test_two_candidates_sharing_prefix_ambiguity_rejection(isolated_db_session, extractor):
    """
    Verifies that when two distinct candidates in the same generation share the supplied prefix,
    resolution is rejected with AMBIGUOUS_CANDIDATE_PREFIX.
    """
    shared_prefix_hex = "c" * 12
    sha1 = shared_prefix_hex + "1" * 52
    sha2 = shared_prefix_hex + "2" * 52
    cid1 = f"cand_{sha1}"
    cid2 = f"cand_{sha2}"
    query_prefix = f"cand_{shared_prefix_hex}"

    cand1 = CandidateModel(candidate_id=cid1, sequence_sha256=sha1, sequence_text="D"*20, sequence_length=20)
    cand2 = CandidateModel(candidate_id=cid2, sequence_sha256=sha2, sequence_text="E"*20, sequence_length=20)
    gen = GenerationModel(generation_id="gen_prefix_04", prompt_source="test", status="completed", total_candidates=2)
    prov1 = GenerationCandidateModel(provenance_id="prov_p4_1", generation_id="gen_prefix_04", candidate_id=cid1, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")
    prov2 = GenerationCandidateModel(provenance_id="prov_p4_2", generation_id="gen_prefix_04", candidate_id=cid2, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")

    isolated_db_session.add_all([gen, cand1, cand2, prov1, prov2])
    isolated_db_session.commit()

    res = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_prefix_04",
        candidate_id=query_prefix,
        target_structure_id="struct_test",
        target_chain_id="A",
    )
    assert res.plddt_status == StructuralExtractionStatus.AMBIGUOUS
    assert res.tm_score_status == StructuralExtractionStatus.AMBIGUOUS
    assert res.plddt_exclusion_code == StructuralExclusionReason.AMBIGUOUS_CANDIDATE_PREFIX
    assert res.tm_score_exclusion_code == StructuralExclusionReason.AMBIGUOUS_CANDIDATE_PREFIX
    assert res.canonical_candidate_id is None
    assert "matches 2 candidates" in str(res.plddt_exclusion_reason)
    assert res.is_eligible_for_profile_b is False
    assert res.is_eligible_for_profile_c is False


def test_ambiguous_prefix_does_not_extract_metrics_from_either_candidate(isolated_db_session, extractor):
    """
    Verifies that when a prefix is ambiguous, no metrics are extracted from either candidate,
    even if both candidates have complete and valid structure predictions and evaluations.
    """
    shared_prefix_hex = "d" * 12
    sha1 = shared_prefix_hex + "1" * 52
    sha2 = shared_prefix_hex + "2" * 52
    cid1 = f"cand_{sha1}"
    cid2 = f"cand_{sha2}"
    query_prefix = f"cand_{shared_prefix_hex}"

    cand1 = CandidateModel(candidate_id=cid1, sequence_sha256=sha1, sequence_text="F"*20, sequence_length=20)
    cand2 = CandidateModel(candidate_id=cid2, sequence_sha256=sha2, sequence_text="G"*20, sequence_length=20)
    gen = GenerationModel(generation_id="gen_prefix_05", prompt_source="test", status="completed", total_candidates=2)
    prov1 = GenerationCandidateModel(provenance_id="prov_p5_1", generation_id="gen_prefix_05", candidate_id=cid1, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")
    prov2 = GenerationCandidateModel(provenance_id="prov_p5_2", generation_id="gen_prefix_05", candidate_id=cid2, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")

    pred1 = make_test_prediction(candidate_id=cid1, prediction_id="spred_p5_1", generation_id="gen_prefix_05", status="completed", mean_plddt=90.0)
    eval1 = make_test_evaluation(candidate_id=cid1, prediction_id="spred_p5_1", evaluation_id="seval_p5_1", target_structure_id="struct_test", target_chain_id="A", evaluation_status="evaluated", fixed_alignment_tm_score=0.88)

    pred2 = make_test_prediction(candidate_id=cid2, prediction_id="spred_p5_2", generation_id="gen_prefix_05", status="completed", mean_plddt=70.0)
    eval2 = make_test_evaluation(candidate_id=cid2, prediction_id="spred_p5_2", evaluation_id="seval_p5_2", target_structure_id="struct_test", target_chain_id="A", evaluation_status="evaluated", fixed_alignment_tm_score=0.55)

    isolated_db_session.add_all([gen, cand1, cand2, prov1, prov2, pred1, eval1, pred2, eval2])
    isolated_db_session.commit()

    res = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_prefix_05",
        candidate_id=query_prefix,
        target_structure_id="struct_test",
        target_chain_id="A",
    )
    # Crucial guarantee: neither candidate's values leaked into the result
    assert res.plddt_status == StructuralExtractionStatus.AMBIGUOUS
    assert res.tm_score_status == StructuralExtractionStatus.AMBIGUOUS
    assert res.mean_plddt is None
    assert res.fixed_alignment_tm_score is None
    assert res.plddt_prediction_id is None
    assert res.evaluation_id is None
    assert res.quality_metadata is None
    assert res.canonical_candidate_id is None
    assert res.is_eligible_for_profile_b is False


def test_generation_scoping_disambiguates_shared_prefix_across_generations(isolated_db_session, extractor):
    """
    Verifies that candidates sharing a prefix in DIFFERENT generations do not trigger ambiguity,
    because candidate membership is strictly scoped to the requested generation.
    """
    shared_prefix_hex = "e" * 12
    sha1 = shared_prefix_hex + "1" * 52
    sha2 = shared_prefix_hex + "2" * 52
    cid1 = f"cand_{sha1}"
    cid2 = f"cand_{sha2}"
    query_prefix = f"cand_{shared_prefix_hex}"

    cand1 = CandidateModel(candidate_id=cid1, sequence_sha256=sha1, sequence_text="H"*20, sequence_length=20)
    cand2 = CandidateModel(candidate_id=cid2, sequence_sha256=sha2, sequence_text="I"*20, sequence_length=20)
    gen1 = GenerationModel(generation_id="gen_prefix_06A", prompt_source="test", status="completed", total_candidates=1)
    gen2 = GenerationModel(generation_id="gen_prefix_06B", prompt_source="test", status="completed", total_candidates=1)

    prov1 = GenerationCandidateModel(provenance_id="prov_p6_1", generation_id="gen_prefix_06A", candidate_id=cid1, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")
    prov2 = GenerationCandidateModel(provenance_id="prov_p6_2", generation_id="gen_prefix_06B", candidate_id=cid2, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")

    pred1 = make_test_prediction(candidate_id=cid1, prediction_id="spred_p6_1", generation_id="gen_prefix_06A", status="completed", mean_plddt=95.0)
    eval1 = make_test_evaluation(candidate_id=cid1, prediction_id="spred_p6_1", evaluation_id="seval_p6_1", target_structure_id="struct_test", target_chain_id="A", evaluation_status="evaluated", fixed_alignment_tm_score=0.92)

    isolated_db_session.add_all([gen1, gen2, cand1, cand2, prov1, prov2, pred1, eval1])
    isolated_db_session.commit()

    # Query in gen_prefix_06A: only cid1 belongs to gen_prefix_06A, so it unambiguously resolves to cid1
    res1 = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_prefix_06A",
        candidate_id=query_prefix,
        target_structure_id="struct_test",
        target_chain_id="A",
    )
    assert res1.plddt_status == StructuralExtractionStatus.EXTRACTED
    assert res1.canonical_candidate_id == cid1
    assert res1.mean_plddt == 95.0
    assert res1.fixed_alignment_tm_score == 0.92

    # Query in gen_prefix_06C (non-existent generation): rejected as CANDIDATE_NOT_IN_GENERATION
    res_none = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_prefix_06C",
        candidate_id=query_prefix,
        target_structure_id="struct_test",
        target_chain_id="A",
    )
    assert res_none.plddt_status == StructuralExtractionStatus.INELIGIBLE
    assert res_none.plddt_exclusion_code == StructuralExclusionReason.CANDIDATE_NOT_IN_GENERATION


# =============================================================================
# 3. Missing and Incomplete Data Tests (Isolated DB)
# =============================================================================

def test_missing_structure_prediction_explicit_reason(isolated_db_session, extractor):
    """Verifies that missing structure predictions return explicit status and machine-readable code."""
    cand = make_test_candidate("ACDEFGHIKLMNPQRSTVWY")
    gen = GenerationModel(generation_id="gen_test_01", prompt_source="test", status="completed", total_candidates=1)
    prov = GenerationCandidateModel(provenance_id="prov_01", generation_id="gen_test_01", candidate_id=cand.candidate_id, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")
    isolated_db_session.add_all([gen, cand, prov])
    isolated_db_session.commit()

    res = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_test_01",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
    )
    assert res.plddt_status == StructuralExtractionStatus.MISSING
    assert res.plddt_exclusion_code == StructuralExclusionReason.MISSING_STRUCTURE_PREDICTION
    assert res.is_eligible_for_profile_b is False


def test_pending_structure_prediction_explicit_reason(isolated_db_session, extractor):
    """Verifies that pending structure predictions return pending status and code."""
    cand = make_test_candidate("ACDEFGHIKLMNPQRSTVWY")
    gen = GenerationModel(generation_id="gen_test_01", prompt_source="test", status="completed", total_candidates=1)
    prov = GenerationCandidateModel(provenance_id="prov_01", generation_id="gen_test_01", candidate_id=cand.candidate_id, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")
    pred = make_test_prediction(
        candidate_id=cand.candidate_id,
        prediction_id="spred_01",
        generation_id="gen_test_01",
        status="pending",
        mean_plddt=None,
    )
    isolated_db_session.add_all([gen, cand, prov, pred])
    isolated_db_session.commit()

    res = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_test_01",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
    )
    assert res.plddt_status == StructuralExtractionStatus.PENDING
    assert res.plddt_exclusion_code == StructuralExclusionReason.PREDICTION_PENDING
    assert res.mean_plddt is None
    assert res.is_eligible_for_profile_b is False


def test_failed_structure_prediction_explicit_reason(isolated_db_session, extractor):
    """Verifies that failed structure predictions preserve the failure error message."""
    cand = make_test_candidate("ACDEFGHIKLMNPQRSTVWY")
    gen = GenerationModel(generation_id="gen_test_01", prompt_source="test", status="completed", total_candidates=1)
    prov = GenerationCandidateModel(provenance_id="prov_01", generation_id="gen_test_01", candidate_id=cand.candidate_id, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")
    pred = make_test_prediction(
        candidate_id=cand.candidate_id,
        prediction_id="spred_01",
        generation_id="gen_test_01",
        status="failed",
        mean_plddt=None,
        error_message="CUDA out of memory",
    )
    isolated_db_session.add_all([gen, cand, prov, pred])
    isolated_db_session.commit()

    res = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_test_01",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
    )
    assert res.plddt_status == StructuralExtractionStatus.FAILED
    assert res.plddt_exclusion_code == StructuralExclusionReason.PREDICTION_FAILED
    assert "CUDA out of memory" in res.plddt_exclusion_reason


def test_missing_structural_evaluation_explicit_reason(isolated_db_session, extractor):
    """Verifies that a completed prediction lacking an evaluation record returns explicit missing evaluation status."""
    cand = make_test_candidate("ACDEFGHIKLMNPQRSTVWY")
    gen = GenerationModel(generation_id="gen_test_01", prompt_source="test", status="completed", total_candidates=1)
    prov = GenerationCandidateModel(provenance_id="prov_01", generation_id="gen_test_01", candidate_id=cand.candidate_id, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")
    pred = make_test_prediction(
        candidate_id=cand.candidate_id,
        prediction_id="spred_01",
        generation_id="gen_test_01",
        status="completed",
        mean_plddt=78.5,
    )
    isolated_db_session.add_all([gen, cand, prov, pred])
    isolated_db_session.commit()

    res = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_test_01",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
    )
    assert res.plddt_status == StructuralExtractionStatus.EXTRACTED
    assert res.mean_plddt == 78.5
    assert res.tm_score_status == StructuralExtractionStatus.MISSING
    assert res.tm_score_exclusion_code == StructuralExclusionReason.MISSING_STRUCTURAL_EVALUATION
    assert res.is_eligible_for_profile_b is False


# =============================================================================
# 4. Target Structure and Chain Validation Tests
# =============================================================================

def test_wrong_target_structure_or_chain_rejected(isolated_db_session, extractor):
    """Verifies that structural evaluations matching wrong target structure or chain are rejected."""
    cand = make_test_candidate("ACDEFGHIKLMNPQRSTVWY")
    gen = GenerationModel(generation_id="gen_test_01", prompt_source="test", status="completed", total_candidates=1)
    prov = GenerationCandidateModel(provenance_id="prov_01", generation_id="gen_test_01", candidate_id=cand.candidate_id, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")
    pred = make_test_prediction(
        candidate_id=cand.candidate_id,
        prediction_id="spred_01",
        generation_id="gen_test_01",
        status="completed",
        mean_plddt=78.5,
    )
    evaluation = make_test_evaluation(
        candidate_id=cand.candidate_id,
        prediction_id="spred_01",
        evaluation_id="seval_01",
        target_structure_id="struct_WRONG",
        target_chain_id="B",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.45,
    )
    isolated_db_session.add_all([gen, cand, prov, pred, evaluation])
    isolated_db_session.commit()

    res = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_test_01",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_EXPECTED",
        target_chain_id="A",
    )
    assert res.tm_score_status == StructuralExtractionStatus.MISSING
    assert res.tm_score_exclusion_code == StructuralExclusionReason.WRONG_TARGET_STRUCTURE
    assert res.is_eligible_for_profile_b is False


# =============================================================================
# 5. Ambiguity and Conflict Detection Tests
# =============================================================================

def test_ambiguous_multiple_completed_predictions_detected(isolated_db_session, extractor):
    """
    Verifies that multiple completed structure predictions for a candidate are rejected as ambiguous,
    preventing arbitrary selection merely by newest timestamp.
    """
    cand = make_test_candidate("ACDEFGHIKLMNPQRSTVWY")
    gen = GenerationModel(generation_id="gen_test_01", prompt_source="test", status="completed", total_candidates=1)
    prov = GenerationCandidateModel(provenance_id="prov_01", generation_id="gen_test_01", candidate_id=cand.candidate_id, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")
    pred1 = make_test_prediction(
        candidate_id=cand.candidate_id,
        prediction_id="spred_01",
        generation_id="gen_test_01",
        status="completed",
        mean_plddt=75.0,
    )
    pred2 = make_test_prediction(
        candidate_id=cand.candidate_id,
        prediction_id="spred_02",
        generation_id="gen_test_01",
        status="completed",
        mean_plddt=80.0,
    )
    isolated_db_session.add_all([gen, cand, prov, pred1, pred2])
    isolated_db_session.commit()

    res = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_test_01",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
    )
    assert res.plddt_status == StructuralExtractionStatus.AMBIGUOUS
    assert res.plddt_exclusion_code == StructuralExclusionReason.AMBIGUOUS_STRUCTURE_PREDICTIONS
    assert "merely by newest timestamp" in res.plddt_exclusion_reason
    assert res.is_eligible_for_profile_b is False


def test_ambiguous_multiple_completed_evaluations_detected(isolated_db_session, extractor):
    """Verifies that multiple completed structural evaluations for a candidate and target are rejected as ambiguous."""
    cand = make_test_candidate("ACDEFGHIKLMNPQRSTVWY")
    gen = GenerationModel(generation_id="gen_test_01", prompt_source="test", status="completed", total_candidates=1)
    prov = GenerationCandidateModel(provenance_id="prov_01", generation_id="gen_test_01", candidate_id=cand.candidate_id, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")
    pred = make_test_prediction(
        candidate_id=cand.candidate_id,
        prediction_id="spred_01",
        generation_id="gen_test_01",
        status="completed",
        mean_plddt=75.0,
    )
    eval1 = make_test_evaluation(
        candidate_id=cand.candidate_id,
        prediction_id="spred_01",
        evaluation_id="seval_01",
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.15,
    )
    eval2 = make_test_evaluation(
        candidate_id=cand.candidate_id,
        prediction_id="spred_01",
        evaluation_id="seval_02",
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.25,
    )
    isolated_db_session.add_all([gen, cand, prov, pred, eval1, eval2])
    isolated_db_session.commit()

    res = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_test_01",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
    )
    assert res.tm_score_status == StructuralExtractionStatus.AMBIGUOUS
    assert res.tm_score_exclusion_code == StructuralExclusionReason.AMBIGUOUS_STRUCTURAL_EVALUATIONS
    assert res.is_eligible_for_profile_b is False


# =============================================================================
# 6. Domain Bounds and Non-Finite Value Rejection Tests
# =============================================================================

@pytest.mark.parametrize("invalid_plddt,expected_code", [
    (None, StructuralExclusionReason.NULL_PLDDT_VALUE),
    (float("inf"), StructuralExclusionReason.NON_FINITE_PLDDT_VALUE),
    (float("-inf"), StructuralExclusionReason.NON_FINITE_PLDDT_VALUE),
    (-0.01, StructuralExclusionReason.OUT_OF_BOUNDS_PLDDT),
    (100.01, StructuralExclusionReason.OUT_OF_BOUNDS_PLDDT),
])
def test_invalid_plddt_values_rejected(isolated_db_session, extractor, invalid_plddt, expected_code):
    """Verifies that null, Inf, -Inf, and out-of-domain [0.0, 100.0] pLDDT values are rejected."""
    cand = make_test_candidate("ACDEFGHIKLMNPQRSTVWY")
    gen = GenerationModel(generation_id="gen_test_01", prompt_source="test", status="completed", total_candidates=1)
    prov = GenerationCandidateModel(provenance_id="prov_01", generation_id="gen_test_01", candidate_id=cand.candidate_id, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")
    pred = make_test_prediction(
        candidate_id=cand.candidate_id,
        prediction_id="spred_01",
        generation_id="gen_test_01",
        status="completed",
        mean_plddt=invalid_plddt,
    )
    isolated_db_session.add_all([gen, cand, prov, pred])
    isolated_db_session.commit()

    res = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_test_01",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
    )
    assert res.plddt_status == StructuralExtractionStatus.INVALID
    assert res.plddt_exclusion_code == expected_code
    assert res.is_eligible_for_profile_b is False


def test_nan_plddt_value_rejected(isolated_db_session, extractor, monkeypatch):
    """
    Verifies that NaN pLDDT values are explicitly caught as NON_FINITE_PLDDT_VALUE.
    Note: Standard SQLite converts Python float('nan') to SQL NULL on write, so we inject
    float('nan') directly on the retrieved record to test extractor non-finite handling.
    """
    cand = make_test_candidate("ACDEFGHIKLMNPQRSTVWY")
    gen = GenerationModel(generation_id="gen_test_01", prompt_source="test", status="completed", total_candidates=1)
    prov = GenerationCandidateModel(provenance_id="prov_01", generation_id="gen_test_01", candidate_id=cand.candidate_id, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")
    pred = make_test_prediction(
        candidate_id=cand.candidate_id,
        prediction_id="spred_01",
        generation_id="gen_test_01",
        status="completed",
        mean_plddt=75.0,
    )
    isolated_db_session.add_all([gen, cand, prov, pred])
    isolated_db_session.commit()

    orig_scalars = isolated_db_session.scalars
    def mock_scalars(statement, *args, **kwargs):
        res = orig_scalars(statement, *args, **kwargs)
        all_objs = list(res.all())
        for obj in all_objs:
            if isinstance(obj, StructurePredictionModel):
                obj.mean_plddt = float("nan")
        class ResultWrapper:
            def all(self): return all_objs
            def first(self): return all_objs[0] if all_objs else None
        return ResultWrapper()
    monkeypatch.setattr(isolated_db_session, "scalars", mock_scalars)

    res = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_test_01",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
    )
    assert res.plddt_status == StructuralExtractionStatus.INVALID
    assert res.plddt_exclusion_code == StructuralExclusionReason.NON_FINITE_PLDDT_VALUE
    assert res.is_eligible_for_profile_b is False


@pytest.mark.parametrize("invalid_tm,expected_code", [
    (None, StructuralExclusionReason.NULL_TM_SCORE_VALUE),
    (float("inf"), StructuralExclusionReason.NON_FINITE_TM_SCORE_VALUE),
    (float("-inf"), StructuralExclusionReason.NON_FINITE_TM_SCORE_VALUE),
    (-0.001, StructuralExclusionReason.OUT_OF_BOUNDS_TM_SCORE),
    (1.001, StructuralExclusionReason.OUT_OF_BOUNDS_TM_SCORE),
])
def test_invalid_tm_score_values_rejected(isolated_db_session, extractor, invalid_tm, expected_code):
    """Verifies that null, Inf, -Inf, and out-of-domain [0.0, 1.0] TM-like scores are rejected."""
    cand = make_test_candidate("ACDEFGHIKLMNPQRSTVWY")
    gen = GenerationModel(generation_id="gen_test_01", prompt_source="test", status="completed", total_candidates=1)
    prov = GenerationCandidateModel(provenance_id="prov_01", generation_id="gen_test_01", candidate_id=cand.candidate_id, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")
    pred = make_test_prediction(
        candidate_id=cand.candidate_id,
        prediction_id="spred_01",
        generation_id="gen_test_01",
        status="completed",
        mean_plddt=75.0,
    )
    evaluation = make_test_evaluation(
        candidate_id=cand.candidate_id,
        prediction_id="spred_01",
        evaluation_id="seval_01",
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=invalid_tm,
    )
    isolated_db_session.add_all([gen, cand, prov, pred, evaluation])
    isolated_db_session.commit()

    res = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_test_01",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
    )
    assert res.tm_score_status == StructuralExtractionStatus.INVALID
    assert res.tm_score_exclusion_code == expected_code
    assert res.is_eligible_for_profile_b is False


def test_nan_tm_score_value_rejected(isolated_db_session, extractor, monkeypatch):
    """
    Verifies that NaN TM-like scores are explicitly caught as NON_FINITE_TM_SCORE_VALUE.
    Note: Standard SQLite converts Python float('nan') to SQL NULL on write, so we inject
    float('nan') directly on the retrieved record to test extractor non-finite handling.
    """
    cand = make_test_candidate("ACDEFGHIKLMNPQRSTVWY")
    gen = GenerationModel(generation_id="gen_test_01", prompt_source="test", status="completed", total_candidates=1)
    prov = GenerationCandidateModel(provenance_id="prov_01", generation_id="gen_test_01", candidate_id=cand.candidate_id, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")
    pred = make_test_prediction(
        candidate_id=cand.candidate_id,
        prediction_id="spred_01",
        generation_id="gen_test_01",
        status="completed",
        mean_plddt=75.0,
    )
    evaluation = make_test_evaluation(
        candidate_id=cand.candidate_id,
        prediction_id="spred_01",
        evaluation_id="seval_01",
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.15,
    )
    isolated_db_session.add_all([gen, cand, prov, pred, evaluation])
    isolated_db_session.commit()

    orig_scalars = isolated_db_session.scalars
    def mock_scalars(statement, *args, **kwargs):
        res = orig_scalars(statement, *args, **kwargs)
        all_objs = list(res.all())
        for obj in all_objs:
            if isinstance(obj, StructuralEvaluationModel):
                obj.fixed_alignment_tm_score = float("nan")
        class ResultWrapper:
            def all(self): return all_objs
            def first(self): return all_objs[0] if all_objs else None
        return ResultWrapper()
    monkeypatch.setattr(isolated_db_session, "scalars", mock_scalars)

    res = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_test_01",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
    )
    assert res.tm_score_status == StructuralExtractionStatus.INVALID
    assert res.tm_score_exclusion_code == StructuralExclusionReason.NON_FINITE_TM_SCORE_VALUE
    assert res.is_eligible_for_profile_b is False


# =============================================================================
# 7. Quality Metadata & Zero-Imputation Tests
# =============================================================================

def test_rmsd_is_never_substituted_for_pareto_objectives(prod_db_session, extractor):
    """
    Verifies that CA RMSD is captured strictly as quality metadata and is NEVER substituted
    into mean_plddt or fixed_alignment_tm_score.
    """
    res = extractor.extract_for_candidate(
        session=prod_db_session,
        generation_id="gen_4cb21ac2da85",
        candidate_id="cand_b15eb4a3dc46",
        target_structure_id="struct_1c99d862e9c1",
        target_chain_id="A",
    )
    assert res.quality_metadata is not None
    assert res.quality_metadata.ca_rmsd_angstrom == 1.7313
    assert res.fixed_alignment_tm_score == 0.2082
    assert res.mean_plddt == 75.1
    # Ensure no cross-substitution
    assert res.fixed_alignment_tm_score != res.quality_metadata.ca_rmsd_angstrom
    assert res.mean_plddt != res.quality_metadata.ca_rmsd_angstrom


def test_missing_values_are_never_imputed_as_zero(isolated_db_session, extractor):
    """Verifies that missing structural metrics remain None and are never silently converted to 0.0."""
    cand = make_test_candidate("ACDEFGHIKLMNPQRSTVWY")
    gen = GenerationModel(generation_id="gen_test_01", prompt_source="test", status="completed", total_candidates=1)
    prov = GenerationCandidateModel(provenance_id="prov_01", generation_id="gen_test_01", candidate_id=cand.candidate_id, generator_name="gen", attempt_number=1, model_name="m1", model_version="1.0")
    isolated_db_session.add_all([gen, cand, prov])
    isolated_db_session.commit()

    res = extractor.extract_for_candidate(
        session=isolated_db_session,
        generation_id="gen_test_01",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
    )
    assert res.mean_plddt is None
    assert res.fixed_alignment_tm_score is None
    assert res.mean_plddt != 0.0
    assert res.fixed_alignment_tm_score != 0.0


# =============================================================================
# 8. Profile Production Readiness Gating & Profile A Invariance Tests
# =============================================================================

def test_production_readiness_flags():
    """Verifies that Profile A, Profile B, and Profile C are production ready following Stage 5B-4F-6D-4F-2."""
    assert BIOPHYSICAL_PROFILE_A.is_production_ready is True
    assert STRUCTURAL_PROFILE_B.is_production_ready is True
    assert COMBINED_PROFILE_C.is_production_ready is True


def test_ranking_service_blocks_premature_profile_c_ranking(isolated_session_factory):
    """
    Verifies that Profile C passes the production readiness gate (is_production_ready=True),
    while an unapproved profile is strictly blocked with HTTP 422,
    and calling Profile C with missing generation records fails closed with validation error.
    Explicitly uses an isolated in-memory database to prevent production access.
    """
    service = RankingService(session_factory=isolated_session_factory)
    assert service._session_factory is not None
    assert "memory" in str(service._session_factory.kw["bind"].url)

    # 1. Profile C is approved and production ready
    assert COMBINED_PROFILE_C.is_production_ready is True

    # 2. An unapproved custom profile is strictly blocked with 422
    from fastapi import HTTPException
    from backend.schemas.ranking import ObjectiveProfile
    unapproved_profile = ObjectiveProfile(
        profile_id="profile_unapproved_test",
        name="Unapproved Test Profile",
        description="Testing readiness gate",
        objectives=COMBINED_PROFILE_C.objectives,
        is_production_ready=False,
    )
    service_with_unapproved = RankingService(
        profiles={"profile_unapproved_test": unapproved_profile},
        session_factory=isolated_session_factory,
    )
    with pytest.raises(HTTPException) as exc_info_unapproved:
        service_with_unapproved.rank_and_persist_generation(
            generation_id="gen_4cb21ac2da85",
            profile_id="profile_unapproved_test",
        )
    assert exc_info_unapproved.value.status_code == 422
    assert "not approved for production ranking" in str(exc_info_unapproved.value.detail)

    # 3. Profile C proceeds past readiness check and fails closed on missing generation evidence
    with pytest.raises((HTTPException, ValueError)) as exc_info_c:
        service.rank_and_persist_generation(
            generation_id="gen_nonexistent",
            profile_id="profile_c_combined",
        )
    detail_str = str(getattr(exc_info_c.value, "detail", exc_info_c.value))
    assert "not approved for production ranking" not in detail_str


def test_ranking_service_test_isolation_regression(isolated_session_factory):
    """
    Regression test: Verifies that any RankingService instance used for persistence testing
    must have an explicitly configured isolated session factory bound to in-memory SQLite,
    and fails if left with an unconfigured session factory (None) or bound to the production database.
    """
    # 1. An unconfigured service instance has _session_factory as None
    unconfigured_service = RankingService()
    assert unconfigured_service._session_factory is None

    # Regression assertion: A test helper or harness checking isolation must fail if _session_factory is None
    def verify_persistence_isolation(svc: RankingService) -> None:
        if svc._session_factory is None:
            raise AssertionError(
                "TEST ISOLATION DEFECT: RankingService._session_factory is unconfigured (None)! "
                "Tests invoking persistence operations must explicitly set an isolated in-memory session factory "
                "to prevent accidental writes to production data/ipdp.db."
            )
        bind_url = str(svc._session_factory.kw.get("bind").url if hasattr(svc._session_factory, "kw") else "")
        if "data/ipdp.db" in bind_url:
            raise AssertionError(f"TEST ISOLATION DEFECT: RankingService is bound to production database: {bind_url}")
        if "memory" not in bind_url and "test" not in bind_url:
            raise AssertionError(f"TEST ISOLATION DEFECT: RankingService is not bound to in-memory test database: {bind_url}")

    # Must fail on unconfigured service
    with pytest.raises(AssertionError) as exc_info:
        verify_persistence_isolation(unconfigured_service)
    assert "TEST ISOLATION DEFECT" in str(exc_info.value)

    # Must pass on properly configured isolated service
    isolated_service = RankingService(session_factory=isolated_session_factory)
    verify_persistence_isolation(isolated_service)
    assert isolated_service._session_factory is isolated_session_factory


def test_from_candidate_records_incorporates_structural_results(prod_db_session, extractor):
    """
    Verifies that from_candidate_records maps extracted structural results into
    RankingCandidateInput while preserving backwards compatibility.
    """
    from backend.services.generation_service import generation_service

    gen = generation_service.get_generation("gen_4cb21ac2da85")
    struct_exts = extractor.extract_for_generation(
        session=prod_db_session,
        generation_id="gen_4cb21ac2da85",
        target_structure_id="struct_1c99d862e9c1",
        target_chain_id="A",
    )

    ranking_inputs = RankingService.from_candidate_records(
        candidates=gen.candidates,
        generation_id="gen_4cb21ac2da85",
        structural_results=struct_exts,
    )

    assert len(ranking_inputs) == 12
    cand_b15 = next(c for c in ranking_inputs if c.candidate_id.startswith("cand_b15eb4a3dc46"))
    assert cand_b15.mean_plddt.status == "predicted"
    assert cand_b15.mean_plddt.raw_score == 75.1
    assert cand_b15.fixed_alignment_tm_score.status == "predicted"
    assert cand_b15.fixed_alignment_tm_score.raw_score == 0.2082


# =============================================================================
# 7. Ambiguity Reason Preservation Regression Tests (Stage 5B-4F-5A-2E)
# =============================================================================

def test_ambiguity_diagnostic_survives_to_candidate_output():
    """
    1. Extractor returns AMBIGUOUS; diagnostic reaches RankingCandidateOutput.exclusion_reason.
    3. Both pLDDT and fixed-alignment TM-like diagnostics survive.
    5. Ambiguous candidates remain ineligible with no Pareto rank.
    """
    from backend.schemas.generation import CandidateRecord
    from backend.schemas.ranking import ParetoRankingRequest

    ambig_ext = CandidateStructuralMetricExtraction(
        candidate_id="cand_ambig_prefix",
        canonical_candidate_id=None,
        generation_id="gen_test_ambig",
        plddt_status=StructuralExtractionStatus.AMBIGUOUS,
        tm_score_status=StructuralExtractionStatus.AMBIGUOUS,
        plddt_exclusion_reason="Candidate prefix 'cand_ambig_prefix' is ambiguous in generation 'gen_test_ambig': matches 2 candidates",
        tm_score_exclusion_reason="Candidate prefix 'cand_ambig_prefix' is ambiguous in generation 'gen_test_ambig': matches 2 candidates",
        plddt_exclusion_code=StructuralExclusionReason.AMBIGUOUS_CANDIDATE_PREFIX,
        tm_score_exclusion_code=StructuralExclusionReason.AMBIGUOUS_CANDIDATE_PREFIX,
        is_eligible_for_profile_b=False,
        is_eligible_for_profile_c=False,
    )

    cand_rec = CandidateRecord(
        candidate_id="cand_ambig_prefix",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        sequence_length=20,
        generation_types=["test"],
        source_models=["test"],
    )

    ranking_inputs = RankingService.from_candidate_records(
        candidates=[cand_rec],
        generation_id="gen_test_ambig",
        structural_results={"cand_ambig_prefix": ambig_ext},
    )

    service = RankingService()
    req = ParetoRankingRequest(
        generation_id="gen_test_ambig",
        profile_id="profile_b_structural",
        candidates=ranking_inputs,
    )
    resp = service.rank_cohort(req)

    assert len(resp.candidates) == 1
    out_cand = resp.candidates[0]
    assert out_cand.eligibility_status == "ineligible"
    assert out_cand.pareto_rank is None
    assert out_cand.pareto_status == "unranked"
    assert "AMBIGUOUS_CANDIDATE_PREFIX" in out_cand.exclusion_reason
    assert "mean_plddt" in out_cand.exclusion_reason
    assert "fixed_alignment_tm_score" in out_cand.exclusion_reason
    assert out_cand.raw_objectives["mean_plddt"] is None
    assert out_cand.raw_objectives["fixed_alignment_tm_score"] is None


def test_multiple_dictionary_keys_match_prefix_retains_diagnostic():
    """
    2. Multiple dictionary keys match a candidate prefix; diagnostic is retained.
    """
    from backend.schemas.generation import CandidateRecord
    from backend.schemas.ranking import ParetoRankingRequest

    ext1 = CandidateStructuralMetricExtraction(
        candidate_id="cand_pref_01",
        canonical_candidate_id="cand_pref_01",
        generation_id="gen_test_dict",
        plddt_status=StructuralExtractionStatus.EXTRACTED,
        tm_score_status=StructuralExtractionStatus.EXTRACTED,
        mean_plddt=80.0,
        fixed_alignment_tm_score=0.8,
        is_eligible_for_profile_b=True,
        is_eligible_for_profile_c=True,
    )
    ext2 = CandidateStructuralMetricExtraction(
        candidate_id="cand_pref_02",
        canonical_candidate_id="cand_pref_02",
        generation_id="gen_test_dict",
        plddt_status=StructuralExtractionStatus.EXTRACTED,
        tm_score_status=StructuralExtractionStatus.EXTRACTED,
        mean_plddt=75.0,
        fixed_alignment_tm_score=0.75,
        is_eligible_for_profile_b=True,
        is_eligible_for_profile_c=True,
    )

    cand_rec = CandidateRecord(
        candidate_id="cand_pref",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        sequence_length=20,
        generation_types=["test"],
        source_models=["test"],
    )

    ranking_inputs = RankingService.from_candidate_records(
        candidates=[cand_rec],
        generation_id="gen_test_dict",
        structural_results={"cand_pref_01": ext1, "cand_pref_02": ext2},
    )

    service = RankingService()
    req = ParetoRankingRequest(
        generation_id="gen_test_dict",
        profile_id="profile_b_structural",
        candidates=ranking_inputs,
    )
    resp = service.rank_cohort(req)

    assert len(resp.candidates) == 1
    out_cand = resp.candidates[0]
    assert out_cand.eligibility_status == "ineligible"
    assert out_cand.pareto_rank is None
    assert "AMBIGUOUS_CANDIDATE_PREFIX" in out_cand.exclusion_reason
    assert "cand_pref_01" in out_cand.exclusion_reason
    assert "cand_pref_02" in out_cand.exclusion_reason


def test_duplicate_occurrences_preserve_ambiguity_and_missing_reasons():
    """
    4. Duplicate occurrences preserve ambiguity and missing reasons.
    """
    from backend.schemas.generation import CandidateRecord
    from backend.schemas.ranking import ParetoRankingRequest

    ambig_ext = CandidateStructuralMetricExtraction(
        candidate_id="cand_dup_occ1",
        canonical_candidate_id=None,
        generation_id="gen_test_dup",
        plddt_status=StructuralExtractionStatus.AMBIGUOUS,
        tm_score_status=StructuralExtractionStatus.AMBIGUOUS,
        plddt_exclusion_reason="Candidate prefix 'cand_dup_occ1' is ambiguous",
        tm_score_exclusion_reason="Candidate prefix 'cand_dup_occ1' is ambiguous",
        plddt_exclusion_code=StructuralExclusionReason.AMBIGUOUS_CANDIDATE_PREFIX,
        tm_score_exclusion_code=StructuralExclusionReason.AMBIGUOUS_CANDIDATE_PREFIX,
        is_eligible_for_profile_b=False,
        is_eligible_for_profile_c=False,
    )

    cand_rec1 = CandidateRecord(
        candidate_id="cand_dup_occ1",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        sequence_length=20,
        generation_types=["test"],
        source_models=["test"],
    )
    cand_rec2 = CandidateRecord(
        candidate_id="cand_dup_occ2",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        sequence_length=20,
        generation_types=["test"],
        source_models=["test"],
    )

    ranking_inputs = RankingService.from_candidate_records(
        candidates=[cand_rec1, cand_rec2],
        generation_id="gen_test_dup",
        structural_results={"cand_dup_occ1": ambig_ext},
    )

    service = RankingService()
    req = ParetoRankingRequest(
        generation_id="gen_test_dup",
        profile_id="profile_b_structural",
        candidates=ranking_inputs,
    )
    resp = service.rank_cohort(req)

    assert len(resp.candidates) == 1
    out_cand = resp.candidates[0]
    assert out_cand.occurrence_count == 2
    assert out_cand.is_duplicate is True
    assert out_cand.eligibility_status == "ineligible"
    assert out_cand.pareto_rank is None
    assert "AMBIGUOUS_CANDIDATE_PREFIX" in out_cand.exclusion_reason
    assert "across all duplicate occurrences" in out_cand.exclusion_reason


def test_profile_a_results_remain_unchanged_with_ambiguous_structural_records():
    """
    6. Profile A results remain unchanged when structural metrics are ambiguous.
    """
    from backend.schemas.generation import CandidateRecord
    from backend.schemas.ranking import ParetoRankingRequest, PredictionValueInput

    ambig_ext = CandidateStructuralMetricExtraction(
        candidate_id="cand_prof_a",
        canonical_candidate_id=None,
        generation_id="gen_test_pa",
        plddt_status=StructuralExtractionStatus.AMBIGUOUS,
        tm_score_status=StructuralExtractionStatus.AMBIGUOUS,
        plddt_exclusion_reason="Prefix ambiguity in structure",
        tm_score_exclusion_reason="Prefix ambiguity in structure",
        plddt_exclusion_code=StructuralExclusionReason.AMBIGUOUS_CANDIDATE_PREFIX,
        tm_score_exclusion_code=StructuralExclusionReason.AMBIGUOUS_CANDIDATE_PREFIX,
        is_eligible_for_profile_b=False,
        is_eligible_for_profile_c=False,
    )

    cand_rec = CandidateRecord(
        candidate_id="cand_prof_a",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        sequence_length=20,
        generation_types=["test"],
        source_models=["test"],
    )

    ranking_inputs = RankingService.from_candidate_records(
        candidates=[cand_rec],
        generation_id="gen_test_pa",
        structural_results={"cand_prof_a": ambig_ext},
    )
    ranking_inputs[0].solubility = PredictionValueInput(
        raw_score=0.85,
        status="predicted",
        predictor_name="netsolp",
        predictor_version="1.0",
        is_mock=False,
    )
    ranking_inputs[0].melting_temperature = PredictionValueInput(
        raw_score=68.5,
        status="predicted",
        predictor_name="tmprot",
        predictor_version="1.0",
        is_mock=False,
    )

    service = RankingService()
    req = ParetoRankingRequest(
        generation_id="gen_test_pa",
        profile_id="profile_a_biophysical",
        candidates=ranking_inputs,
    )
    resp = service.rank_cohort(req)

    assert len(resp.candidates) == 1
    out_cand = resp.candidates[0]
    assert out_cand.eligibility_status == "eligible"
    assert out_cand.pareto_rank == 1
    assert out_cand.pareto_status == "pareto_optimal"
    assert out_cand.exclusion_reason is None
    assert out_cand.raw_objectives["solubility"] == 0.85
    assert out_cand.raw_objectives["melting_temperature"] == 68.5


def test_ordinary_missing_predictions_retain_generic_message():
    """
    7. Ordinary missing predictions retain their existing generic message.
    """
    from backend.schemas.generation import CandidateRecord
    from backend.schemas.ranking import ParetoRankingRequest

    cand_rec = CandidateRecord(
        candidate_id="cand_ord_missing",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        sequence_length=20,
        generation_types=["test"],
        source_models=["test"],
    )

    ranking_inputs = RankingService.from_candidate_records(
        candidates=[cand_rec],
        generation_id="gen_test_ord",
        structural_results={},
    )

    service = RankingService()
    req = ParetoRankingRequest(
        generation_id="gen_test_ord",
        profile_id="profile_b_structural",
        candidates=ranking_inputs,
    )
    resp = service.rank_cohort(req)

    assert len(resp.candidates) == 1
    out_cand = resp.candidates[0]
    assert out_cand.eligibility_status == "ineligible"
    assert out_cand.pareto_rank is None
    assert out_cand.exclusion_reason == "Objective 'mean_plddt' prediction is missing; Objective 'fixed_alignment_tm_score' prediction is missing"


def test_persistence_receives_preserved_exclusion_reason(isolated_db_session):
    """
    8. Persistence receives the preserved exclusion reason using an isolated test database.
    """
    from backend.persistence.models.generation import GenerationModel, CandidateModel
    from backend.persistence.models.ranking import RankingRunModel, CandidateRankingResultModel
    from backend.persistence.repositories.ranking_repo import RankingRepository
    from backend.schemas.generation import CandidateRecord
    from backend.schemas.ranking import ParetoRankingRequest

    gen = GenerationModel(generation_id="gen_test_persist", prompt_source="test", status="completed", total_candidates=1)
    cand = make_test_candidate("ACDEFGHIKLMNPQRSTVWY")
    isolated_db_session.add_all([gen, cand])
    isolated_db_session.commit()

    ambig_ext = CandidateStructuralMetricExtraction(
        candidate_id=cand.candidate_id,
        canonical_candidate_id=None,
        generation_id="gen_test_persist",
        plddt_status=StructuralExtractionStatus.AMBIGUOUS,
        tm_score_status=StructuralExtractionStatus.AMBIGUOUS,
        plddt_exclusion_reason=f"Candidate prefix '{cand.candidate_id}' is ambiguous in generation 'gen_test_persist'",
        tm_score_exclusion_reason=f"Candidate prefix '{cand.candidate_id}' is ambiguous in generation 'gen_test_persist'",
        plddt_exclusion_code=StructuralExclusionReason.AMBIGUOUS_CANDIDATE_PREFIX,
        tm_score_exclusion_code=StructuralExclusionReason.AMBIGUOUS_CANDIDATE_PREFIX,
        is_eligible_for_profile_b=False,
        is_eligible_for_profile_c=False,
    )

    cand_rec = CandidateRecord(
        candidate_id=cand.candidate_id,
        sequence=cand.sequence_text,
        sequence_length=cand.sequence_length,
        generation_types=["test"],
        source_models=["test"],
    )

    ranking_inputs = RankingService.from_candidate_records(
        candidates=[cand_rec],
        generation_id="gen_test_persist",
        structural_results={cand.candidate_id: ambig_ext},
    )

    service = RankingService()
    req = ParetoRankingRequest(
        generation_id="gen_test_persist",
        profile_id="profile_b_structural",
        candidates=ranking_inputs,
    )
    resp = service.rank_cohort(req)

    out_cand = resp.candidates[0]
    assert "AMBIGUOUS_CANDIDATE_PREFIX" in out_cand.exclusion_reason

    repo = RankingRepository(isolated_db_session)
    run_rec = repo.create_run(
        ranking_run_id="rr_test_ambig",
        generation_id="gen_test_persist",
        profile_id="profile_b_structural",
        profile_name="Profile B: Structural Quality Dual-Objective",
        total_candidates=1,
        unique_sequences=1,
        eligible_candidates=0,
        ineligible_candidates=1,
        total_fronts=0,
    )
    repo.add_candidate_result(
        ranking_result_id="cr_test_ambig",
        ranking_run_id=run_rec.ranking_run_id,
        generation_id="gen_test_persist",
        candidate_id=cand.candidate_id,
        sequence_sha256=out_cand.sequence_sha256,
        sequence_length=out_cand.sequence_length,
        pareto_rank=out_cand.pareto_rank,
        pareto_status=out_cand.pareto_status,
        eligibility_status=out_cand.eligibility_status,
        exclusion_reason=out_cand.exclusion_reason,
        raw_objectives=out_cand.raw_objectives,
        missing_objectives=out_cand.missing_objectives,
    )
    isolated_db_session.commit()

    persisted = isolated_db_session.get(CandidateRankingResultModel, "cr_test_ambig")
    assert persisted is not None
    assert persisted.eligibility_status == "ineligible"
    assert persisted.pareto_rank is None
    assert persisted.exclusion_reason is not None
    assert "AMBIGUOUS_CANDIDATE_PREFIX" in persisted.exclusion_reason
    assert "Candidate prefix" in persisted.exclusion_reason
