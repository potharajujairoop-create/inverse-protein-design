"""
Comprehensive Unit and Integration Tests for Structural Profile Fingerprinting and Staleness (Stage 5B-4F-6D-3B).

Covers:
1. Structural-Profile-Specific Cohort Fingerprinting:
   - Invariance to candidate query input ordering.
   - Sensitivity to objective values (mean_plddt, fixed_alignment_tm_score).
   - Sensitivity to target structure identity (structure_id, chain_id, target_pdb_sha256).
   - Sensitivity to batch archive identity (archive_id, archive_sha256).
   - Sensitivity to candidate artifact identity (candidate_pdb_sha256).
   - Sensitivity to record linkage (prediction_id, evaluation_id, verification_id, evidence_level).
   - Sensitivity to coordinate alignment quality (valid_pairs, alignment_coverage).
   - Sensitivity to mock status (True, False, None / unknown).
   - Sensitivity to cohort membership (candidate additions, removals, duplicate occurrences).
   - Invariance to volatile timestamps and non-identifying metadata.
   - Exact numerical canonical serialization format (.4f float representation).

2. Exact Persisted Archive Identity and Active-Anchor Verification:
   - Valid verified archive succeeds and populates archive_sha256 and candidate_pdb_sha256.
   - Missing referenced archive_id fails closed (PROVENANCE_RECORD_MISMATCH).
   - Generation mismatch between archive and candidate fails closed.
   - Non-verified archive verification_status fails closed.
   - Missing or malformed archive_sha256 fails closed.
   - Re-anchoring event occurring after candidate verification marks record stale (fails closed).
   - Historical re-anchoring event occurring before candidate verification succeeds.

3. Structural-Profile-Specific Staleness Detection:
   - Current ranking run with unchanged evidence returns 'current'.
   - Stale on archive re-anchoring event occurred after ranking execution.
   - Stale on newer structure prediction persisted after ranking execution.
   - Stale on newer structural evaluation persisted after ranking execution.
   - Stale on newer structural candidate verification persisted after ranking execution.
   - Stale on in-place modification of objective values or extraction records.
   - Stale on target structure modification or target PDB digest change.
   - Historical Profile A ranking run remains unaffected and evaluated under Profile A rules.
"""

import hashlib
import json
import math
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.persistence.models.base import Base, utc_now
from backend.persistence.models.generation import CandidateModel, GenerationCandidateModel, GenerationModel
from backend.persistence.models.property import PropertyPredictionModel
from backend.persistence.models.ranking import RankingRunModel, CandidateRankingResultModel
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.models.structural_provenance import (
    StructuralBatchArchiveModel,
    StructuralCandidateVerificationModel,
    StructuralBatchArchiveHistoryModel,
)
from backend.persistence.repositories.ranking_repo import RankingRepository
from backend.persistence.session import configure_sqlite_engine, session_scope
from backend.schemas.candidate import CandidateRecord
from backend.schemas.ranking import (
    BIOPHYSICAL_PROFILE_A,
    STRUCTURAL_PROFILE_B,
    RankingCandidateInput,
    RankingCandidateOutput,
    PredictionValueInput,
)
from backend.services.generation_service import generation_service
from backend.services.property_service import property_service
from backend.services.ranking_service import RankingService, _to_utc, ranking_service
from backend.services.structure_service import structure_service
from backend.services.structural_metric_extractor import (
    StructuralMetricExtractor,
    StructuralExtractionStatus,
    StructuralExclusionReason,
    CandidateStructuralMetricExtraction,
    StructuralMetricQuality,
    structural_metric_extractor,
)
from backend.services.structural_provenance_verifier import (
    StructuralEvidenceLevel,
    StructuralProvenanceVerificationResult,
)


def _sha(text: str) -> str:
    return hashlib.sha256(text.strip().upper().encode("utf-8")).hexdigest()


def _create_gc(gen_id: str, cand_id: str) -> GenerationCandidateModel:
    return GenerationCandidateModel(
        provenance_id=f"prov_{uuid.uuid4().hex[:16]}",
        generation_id=gen_id,
        candidate_id=cand_id,
        generator_name="esmif1",
        model_name="esmif1",
        model_version="v1.0",
        attempt_number=1,
    )


def _create_pred(
    pred_id: str,
    cand_id: str,
    gen_id: str,
    mean_plddt: float = 85.0,
    created_at: Optional[datetime] = None,
    completed_at: Optional[datetime] = None,
    status: str = "completed",
    is_mock: bool = False,
    structure_file_sha256: Optional[str] = None,
) -> StructurePredictionModel:
    t = created_at or datetime.now(timezone.utc)
    return StructurePredictionModel(
        prediction_id=pred_id,
        candidate_id=cand_id,
        predictor_name="esmfold",
        predictor_version="v1",
        status=status,
        output_structure_path=f"structures/{pred_id}.pdb" if status == "completed" else None,
        output_structure_format="pdb" if status == "completed" else None,
        structure_file_sha256=structure_file_sha256 or ("c" * 64 if status == "completed" else None),
        mean_plddt=mean_plddt,
        is_mock=is_mock,
        created_at=t,
        completed_at=completed_at or t,
        execution_metadata=json.dumps({"generation_id": gen_id}),
    )


def _create_eval(
    eval_id: str,
    pred_id: str,
    cand_id: str,
    target_id: str = "struct_target_1c99",
    chain_id: str = "A",
    tm_score: float = 0.82,
    valid_pairs: int = 50,
    created_at: Optional[datetime] = None,
    evaluated_at: Optional[datetime] = None,
    status: str = "evaluated",
    is_mock: bool = False,
) -> StructuralEvaluationModel:
    t = created_at or datetime.now(timezone.utc)
    is_evaluated = (status == "evaluated")
    return StructuralEvaluationModel(
        evaluation_id=eval_id,
        prediction_id=pred_id,
        candidate_id=cand_id,
        target_structure_id=target_id,
        target_chain_id=chain_id,
        evaluation_status=status,
        fixed_alignment_tm_score=tm_score if is_evaluated else None,
        valid_coordinate_pair_count=valid_pairs if is_evaluated else None,
        ca_rmsd_angstrom=1.45 if is_evaluated else None,
        geometry_valid=True if is_evaluated else None,
        rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]] if is_evaluated else None,
        translation_vector=[0.0, 0.0, 0.0] if is_evaluated else None,
        is_mock=is_mock,
        created_at=t,
    )


@pytest.fixture
def isolated_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    configure_sqlite_engine(engine)
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    generation_service.clear()
    generation_service.set_session_factory(session_factory)
    property_service.clear()
    property_service.set_session_factory(session_factory)
    ranking_service.set_session_factory(session_factory)
    structural_metric_extractor.set_session_factory(session_factory)

    dummy_pdb = Path("tmp/uploads/struct_target_1c99.pdb")
    created_dummy = False
    if not dummy_pdb.exists():
        dummy_pdb.parent.mkdir(parents=True, exist_ok=True)
        dummy_pdb.write_bytes(b"HEADER    DUMMY TEST TARGET PDB\nATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 85.00           C\nEND\n")
        created_dummy = True

    yield session_factory

    if created_dummy and dummy_pdb.exists():
        try:
            dummy_pdb.unlink()
        except Exception:
            pass

    generation_service.clear()
    generation_service.set_session_factory(None)
    property_service.clear()
    property_service.set_session_factory(None)
    ranking_service.set_session_factory(None)
    structural_metric_extractor.set_session_factory(None)
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


# =============================================================================
# 1. Structural Cohort Fingerprinting Tests
# =============================================================================

DEFAULT_STRUCTURAL_HEADER = {
    "target_structure_id": "struct_target_1",
    "target_chain_id": "A",
    "target_pdb_sha256": "a" * 64,
    "archive_id": "arch_01",
    "archive_sha256": "b" * 64,
}


def test_structural_fingerprint_query_order_invariance():
    """Verifies that shuffling candidate input list produces the identical structural cohort fingerprint."""
    gen_id = "gen_structural_test_01"
    cand_a = {
        "candidate_id": "cand_seq_a",
        "sequence": "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT",
        "source_models": ["esmif1"],
        "mean_plddt": 88.5,
        "fixed_alignment_tm_score": 0.825,
        "is_mock": False,
    }
    cand_b = {
        "candidate_id": "cand_seq_b",
        "sequence": "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQY",
        "source_models": ["diff_v1"],
        "mean_plddt": 79.2,
        "fixed_alignment_tm_score": 0.741,
        "is_mock": False,
    }

    fp_1 = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_a, cand_b],
        **DEFAULT_STRUCTURAL_HEADER,
    )
    fp_2 = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_b, cand_a],
        **DEFAULT_STRUCTURAL_HEADER,
    )

    assert fp_1 == fp_2, "Structural fingerprint must be strictly invariant to candidate query order"


def test_sub_four_decimal_plddt_changes():
    """Small pLDDT changes beyond the 4th decimal place generate distinct fingerprints."""
    gen_id = "gen_structural_test_01"
    base_cand = {
        "candidate_id": "cand_seq_a",
        "sequence": "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT",
        "fixed_alignment_tm_score": 0.825,
        "is_mock": False,
    }

    fp_1 = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[dict(base_cand, mean_plddt=88.50001)],
        **DEFAULT_STRUCTURAL_HEADER,
    )
    fp_2 = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[dict(base_cand, mean_plddt=88.50004)],
        **DEFAULT_STRUCTURAL_HEADER,
    )

    assert fp_1 != fp_2, "Sub-four-decimal pLDDT changes (88.50001 vs 88.50004) must generate different fingerprints"


def test_sub_four_decimal_tm_score_changes():
    """Small TM-like score changes (e.g. 0.82501 vs 0.82504) generate distinct fingerprints."""
    gen_id = "gen_structural_test_01"
    base_cand = {
        "candidate_id": "cand_seq_a",
        "sequence": "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT",
        "mean_plddt": 88.5,
        "is_mock": False,
    }

    fp_1 = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[dict(base_cand, fixed_alignment_tm_score=0.82501)],
        **DEFAULT_STRUCTURAL_HEADER,
    )
    fp_2 = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[dict(base_cand, fixed_alignment_tm_score=0.82504)],
        **DEFAULT_STRUCTURAL_HEADER,
    )

    assert fp_1 != fp_2, "Sub-four-decimal TM-score changes (0.82501 vs 0.82504) must generate different fingerprints"


def test_exact_deterministic_float_serialization():
    """Repeated serialization of identical float values produces identical fingerprints, and NaN/Inf are strictly rejected."""
    gen_id = "gen_structural_test_01"
    cand = {
        "candidate_id": "cand_seq_a",
        "sequence": "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT",
        "mean_plddt": 88.500123456789,
        "fixed_alignment_tm_score": 0.825098765432,
        "is_mock": False,
    }

    fp_runs = [
        RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=[cand],
            **DEFAULT_STRUCTURAL_HEADER,
        )
        for _ in range(5)
    ]
    assert len(set(fp_runs)) == 1, "Repeated serialization of identical floating-point values must be 100% deterministic"

    # NaN rejection
    with pytest.raises(ValueError, match="NaN and Infinity are strictly rejected"):
        RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=[dict(cand, mean_plddt=float("nan"))],
            **DEFAULT_STRUCTURAL_HEADER,
        )

    # Infinity rejection
    with pytest.raises(ValueError, match="NaN and Infinity are strictly rejected"):
        RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=[dict(cand, fixed_alignment_tm_score=float("inf"))],
            **DEFAULT_STRUCTURAL_HEADER,
        )


def test_missing_mandatory_fingerprint_inputs():
    """Missing mandatory header inputs or missing evidence on eligible candidates raises ValueError and fails closed."""
    gen_id = "gen_structural_test_01"
    cand = {
        "candidate_id": "cand_seq_a",
        "sequence": "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT",
        "mean_plddt": 88.5,
        "fixed_alignment_tm_score": 0.825,
        "is_mock": False,
    }

    # 1. Missing generation_id
    with pytest.raises(ValueError, match="Missing mandatory structural fingerprint input: generation_id"):
        RankingService.compute_structural_cohort_fingerprint(
            generation_id="",
            candidates=[cand],
            **DEFAULT_STRUCTURAL_HEADER,
        )

    # 2. Missing target_structure_id
    hdr_no_tid = dict(DEFAULT_STRUCTURAL_HEADER, target_structure_id="")
    with pytest.raises(ValueError, match="Missing mandatory structural fingerprint input: target_structure_id"):
        RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=[cand],
            **hdr_no_tid,
        )

    # 3. Missing target_chain_id
    hdr_no_chain = dict(DEFAULT_STRUCTURAL_HEADER, target_chain_id="")
    with pytest.raises(ValueError, match="Missing mandatory structural fingerprint input: target_chain_id"):
        RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=[cand],
            **hdr_no_chain,
        )

    # 4. Missing/invalid target_pdb_sha256
    hdr_bad_tsha = dict(DEFAULT_STRUCTURAL_HEADER, target_pdb_sha256="invalid_short_hash")
    with pytest.raises(ValueError, match="target_pdb_sha256"):
        RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=[cand],
            **hdr_bad_tsha,
        )

    # 5. Missing archive_id
    hdr_no_arch = dict(DEFAULT_STRUCTURAL_HEADER, archive_id="")
    with pytest.raises(ValueError, match="Missing mandatory structural fingerprint input: archive_id"):
        RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=[cand],
            **hdr_no_arch,
        )

    # 6. Missing/invalid archive_sha256
    hdr_bad_asha = dict(DEFAULT_STRUCTURAL_HEADER, archive_sha256="too_short")
    with pytest.raises(ValueError, match="archive_sha256"):
        RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=[cand],
            **hdr_bad_asha,
        )

    # 7. Candidate explicitly marked eligible but missing mandatory structural linkages
    cand_missing_pred = {
        "candidate_id": "cand_eligible_missing_pred",
        "sequence": "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT",
        "mean_plddt": 88.5,
        "fixed_alignment_tm_score": 0.825,
        "is_eligible": True,
    }
    with pytest.raises(ValueError, match="missing mandatory structural evidence"):
        RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=[cand_missing_pred],
            **DEFAULT_STRUCTURAL_HEADER,
        )


def test_optional_null_metadata():
    """Optional metadata (source_models, aggregated_candidate_ids) serialize canonically as null when omitted."""
    gen_id = "gen_structural_test_01"
    cand_null_opt = {
        "candidate_id": "cand_null_opt",
        "sequence": "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT",
        "mean_plddt": 88.5,
        "fixed_alignment_tm_score": 0.825,
        "is_mock": False,
        "source_models": None,
        "aggregated_candidate_ids": None,
    }
    cand_with_opt = {
        "candidate_id": "cand_null_opt",
        "sequence": "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT",
        "mean_plddt": 88.5,
        "fixed_alignment_tm_score": 0.825,
        "is_mock": False,
        "source_models": ["esmif1"],
        "aggregated_candidate_ids": ["cand_null_opt", "cand_null_opt_dup"],
    }

    fp_null = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_null_opt],
        **DEFAULT_STRUCTURAL_HEADER,
    )
    fp_opt = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_with_opt],
        **DEFAULT_STRUCTURAL_HEADER,
    )

    assert fp_null != fp_opt, "Populating optional metadata must yield a distinct fingerprint from null metadata"


def test_structural_fingerprint_plddt_value_sensitivity():
    """Modifying mean_plddt changes the cohort fingerprint."""
    gen_id = "gen_structural_test_01"
    cand = {
        "candidate_id": "cand_seq_a",
        "sequence": "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT",
        "mean_plddt": 88.5000,
        "fixed_alignment_tm_score": 0.8250,
        "is_mock": False,
    }

    fp_baseline = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand],
        **DEFAULT_STRUCTURAL_HEADER,
    )

    cand_mod = dict(cand, mean_plddt=88.5001)
    fp_mod = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod],
        **DEFAULT_STRUCTURAL_HEADER,
    )

    assert fp_baseline != fp_mod, "Changing mean_plddt must alter structural fingerprint"


def test_structural_fingerprint_tm_score_sensitivity():
    """Modifying fixed_alignment_tm_score changes the cohort fingerprint."""
    gen_id = "gen_structural_test_01"
    cand = {
        "candidate_id": "cand_seq_a",
        "sequence": "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT",
        "mean_plddt": 88.5000,
        "fixed_alignment_tm_score": 0.8250,
        "is_mock": False,
    }

    fp_baseline = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand],
        **DEFAULT_STRUCTURAL_HEADER,
    )

    cand_mod = dict(cand, fixed_alignment_tm_score=0.8260)
    fp_mod = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod],
        **DEFAULT_STRUCTURAL_HEADER,
    )

    assert fp_baseline != fp_mod, "Changing fixed_alignment_tm_score must alter structural fingerprint"


def test_structural_fingerprint_target_structure_sensitivity():
    """Modifying target_structure_id, target_chain_id, or target_pdb_sha256 changes the cohort fingerprint."""
    gen_id = "gen_structural_test_01"
    cand = {
        "candidate_id": "cand_seq_a",
        "sequence": "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT",
        "mean_plddt": 88.5,
        "fixed_alignment_tm_score": 0.825,
        "is_mock": False,
    }

    fp_baseline = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand],
        target_structure_id="struct_target_1",
        target_chain_id="A",
        target_pdb_sha256="1" * 64,
        archive_id="arch_01",
        archive_sha256="b" * 64,
    )

    # Different structure ID
    fp_diff_struct = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand],
        target_structure_id="struct_target_2",
        target_chain_id="A",
        target_pdb_sha256="1" * 64,
        archive_id="arch_01",
        archive_sha256="b" * 64,
    )
    assert fp_baseline != fp_diff_struct

    # Different chain ID
    fp_diff_chain = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand],
        target_structure_id="struct_target_1",
        target_chain_id="B",
        target_pdb_sha256="1" * 64,
        archive_id="arch_01",
        archive_sha256="b" * 64,
    )
    assert fp_baseline != fp_diff_chain

    # Different target PDB SHA-256
    fp_diff_sha = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand],
        target_structure_id="struct_target_1",
        target_chain_id="A",
        target_pdb_sha256="2" * 64,
        archive_id="arch_01",
        archive_sha256="b" * 64,
    )
    assert fp_baseline != fp_diff_sha


def test_structural_fingerprint_archive_identity_sensitivity():
    """Modifying archive_id or archive_sha256 changes the cohort fingerprint."""
    gen_id = "gen_structural_test_01"
    cand = {
        "candidate_id": "cand_seq_a",
        "sequence": "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT",
        "mean_plddt": 88.5,
        "fixed_alignment_tm_score": 0.825,
        "is_mock": False,
    }

    fp_baseline = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand],
        target_structure_id="struct_target_1",
        target_chain_id="A",
        target_pdb_sha256="a" * 64,
        archive_id="arch_alpha",
        archive_sha256="a" * 64,
    )
    fp_diff_arch_id = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand],
        target_structure_id="struct_target_1",
        target_chain_id="A",
        target_pdb_sha256="a" * 64,
        archive_id="arch_beta",
        archive_sha256="a" * 64,
    )
    assert fp_baseline != fp_diff_arch_id

    fp_diff_arch_sha = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand],
        target_structure_id="struct_target_1",
        target_chain_id="A",
        target_pdb_sha256="a" * 64,
        archive_id="arch_alpha",
        archive_sha256="b" * 64,
    )
    assert fp_baseline != fp_diff_arch_sha


def test_structural_fingerprint_mock_status_sensitivity():
    """Distinguishes explicit True, explicit False, and None (unknown) mock status."""
    gen_id = "gen_structural_test_01"
    base_cand = {
        "candidate_id": "cand_seq_a",
        "sequence": "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT",
        "mean_plddt": 88.5,
        "fixed_alignment_tm_score": 0.825,
    }

    fp_false = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[dict(base_cand, is_mock=False)],
        **DEFAULT_STRUCTURAL_HEADER,
    )
    fp_true = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[dict(base_cand, is_mock=True)],
        **DEFAULT_STRUCTURAL_HEADER,
    )
    fp_none = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[dict(base_cand, is_mock=None)],
        **DEFAULT_STRUCTURAL_HEADER,
    )

    assert fp_false != fp_true, "Explicit False and explicit True mock status must produce distinct hashes"
    assert fp_false != fp_none, "Explicit False and unknown (None) mock status must produce distinct hashes"
    assert fp_true != fp_none, "Explicit True and unknown (None) mock status must produce distinct hashes"


def test_structural_fingerprint_membership_changes():
    """Candidate addition, removal, and duplicate occurrence modification changes the hash."""
    gen_id = "gen_structural_test_01"
    c1 = {"candidate_id": "c1", "sequence": "ACDEFGHIKL", "mean_plddt": 80.0, "fixed_alignment_tm_score": 0.70}
    c2 = {"candidate_id": "c2", "sequence": "MNPQRSTVWY", "mean_plddt": 85.0, "fixed_alignment_tm_score": 0.75}

    fp_both = RankingService.compute_structural_cohort_fingerprint(gen_id, [c1, c2], **DEFAULT_STRUCTURAL_HEADER)
    fp_only_c1 = RankingService.compute_structural_cohort_fingerprint(gen_id, [c1], **DEFAULT_STRUCTURAL_HEADER)
    assert fp_both != fp_only_c1, "Candidate removal must change fingerprint"

    # Duplicate occurrence
    c1_dup = dict(c1, aggregated_candidate_ids=["c1", "c1_dup"])
    fp_dup = RankingService.compute_structural_cohort_fingerprint(gen_id, [c1_dup, c2], **DEFAULT_STRUCTURAL_HEADER)
    assert fp_both != fp_dup, "Duplicate occurrence addition must change fingerprint"


# =============================================================================
# 2. Exact Persisted Archive Identity and Active-Anchor Verification Tests
# =============================================================================

def test_archive_identity_valid_record(isolated_db):
    """Candidate verification backed by a valid, verified archive record succeeds and populates archive_sha256."""
    gen_id = "gen_archive_test_01"
    cand_id = "cand_test_valid_01"
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    canonical_cid = f"cand_{seq_sha}"
    target_id = "struct_target_1c99"
    chain_id = "A"
    arch_id = "sba_test_01"
    arch_sha = "c" * 64
    cand_pdb_sha = "d" * 64

    with session_scope(isolated_db) as session:
        # 1. Base generation & candidate
        gen = GenerationModel(generation_id=gen_id, prompt_source=f"{target_id}:{chain_id}", status="completed", total_candidates=1)
        cand = CandidateModel(candidate_id=canonical_cid, sequence_sha256=seq_sha, sequence_text=seq, sequence_length=len(seq))
        gc = _create_gc(gen_id, canonical_cid)
        session.add_all([gen, cand, gc])

        # 2. Structure prediction & evaluation
        pred = _create_pred("sp_01", canonical_cid, gen_id)
        eval_rec = _create_eval("se_01", "sp_01", canonical_cid, target_id, chain_id)
        session.add_all([pred, eval_rec])

        # 3. Structural batch archive
        archive = StructuralBatchArchiveModel(
            archive_id=arch_id,
            generation_id=gen_id,
            canonical_archive_path=f"archives/{arch_id}.zip",
            archive_sha256=arch_sha,
            verification_status="verified",
            candidate_count=1,
            verified_at=datetime.now(timezone.utc),
        )
        session.add(archive)

        # 4. Candidate verification
        scv = StructuralCandidateVerificationModel(
            verification_id="scv_01",
            archive_id=arch_id,
            generation_id=gen_id,
            candidate_id=canonical_cid,
            sequence_sha256=seq_sha,
            prediction_id="sp_01",
            structural_evaluation_id="se_01",
            target_structure_id=target_id,
            target_chain_id=chain_id,
            candidate_pdb_sha256=cand_pdb_sha,
            evidence_level="batch_integrity_verified",
            verification_status="verified",
            is_verified=True,
            verified_at=datetime.now(timezone.utc),
        )
        session.add(scv)

    with session_scope(isolated_db) as session:
        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=canonical_cid,
            target_structure_id=target_id,
            target_chain_id=chain_id,
            target_chain_length=60,
            verify_provenance=True,
        )

        assert ext.is_provenance_verified is True
        assert ext.is_eligible_for_profile_b is True
        assert ext.archive_sha256 == arch_sha
        assert ext.candidate_pdb_sha256 == cand_pdb_sha
        assert ext.archive_id == arch_id
        assert ext.candidate_verification_id == "scv_01"


def test_archive_identity_missing_archive_fails_closed(isolated_db):
    """Referenced archive_id not found in structural_batch_archives fails closed."""
    gen_id = "gen_archive_test_02"
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    canonical_cid = f"cand_{seq_sha}"
    target_id = "struct_target_1c99"
    chain_id = "A"
    arch_id = "sba_test_02"

    with session_scope(isolated_db) as session:
        gen = GenerationModel(generation_id=gen_id, prompt_source=f"{target_id}:{chain_id}", status="completed", total_candidates=1)
        cand = CandidateModel(candidate_id=canonical_cid, sequence_sha256=seq_sha, sequence_text=seq, sequence_length=len(seq))
        gc = _create_gc(gen_id, canonical_cid)
        pred = _create_pred("sp_02", canonical_cid, gen_id)
        eval_rec = _create_eval("se_02", "sp_02", canonical_cid, target_id, chain_id)
        archive = StructuralBatchArchiveModel(
            archive_id=arch_id,
            generation_id=gen_id,
            canonical_archive_path=f"archives/{arch_id}.zip",
            archive_sha256="c" * 64,
            verification_status="verified",
            candidate_count=1,
            verified_at=datetime.now(timezone.utc),
        )
        session.add_all([gen, cand, gc, pred, eval_rec, archive])

        # Candidate verification references archive_id
        scv = StructuralCandidateVerificationModel(
            verification_id="scv_02",
            archive_id=arch_id,
            generation_id=gen_id,
            candidate_id=canonical_cid,
            sequence_sha256=seq_sha,
            prediction_id="sp_02",
            structural_evaluation_id="se_02",
            target_structure_id=target_id,
            target_chain_id=chain_id,
            candidate_pdb_sha256="d" * 64,
            evidence_level="batch_integrity_verified",
            verification_status="verified",
            is_verified=True,
            verified_at=datetime.now(timezone.utc),
        )
        session.add(scv)

    with session_scope(isolated_db) as session:
        real_get = session.get
        with patch.object(
            session,
            "get",
            side_effect=lambda model, key, **kw: None if model == StructuralBatchArchiveModel else real_get(model, key, **kw),
        ):
            ext = structural_metric_extractor.extract_for_candidate(
                session=session,
                generation_id=gen_id,
                candidate_id=canonical_cid,
                target_structure_id=target_id,
                target_chain_id=chain_id,
                target_chain_length=60,
                verify_provenance=True,
            )

        assert ext.is_provenance_verified is False
        assert ext.is_eligible_for_profile_b is False
        assert ext.plddt_exclusion_code == StructuralExclusionReason.PROVENANCE_RECORD_MISMATCH
        assert "not found in structural_batch_archives" in ext.plddt_exclusion_reason


def test_archive_identity_generation_mismatch_fails_closed(isolated_db):
    """Archive generation_id mismatch against candidate generation_id fails closed."""
    gen_id = "gen_archive_test_03"
    wrong_gen_id = "gen_other_generation_99"
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    canonical_cid = f"cand_{seq_sha}"
    target_id = "struct_target_1c99"
    chain_id = "A"
    arch_id = "sba_test_wrong_gen"

    with session_scope(isolated_db) as session:
        gen = GenerationModel(generation_id=gen_id, prompt_source=f"{target_id}:{chain_id}", status="completed", total_candidates=1)
        gen_wrong = GenerationModel(generation_id=wrong_gen_id, prompt_source="test", status="completed", total_candidates=1)
        cand = CandidateModel(candidate_id=canonical_cid, sequence_sha256=seq_sha, sequence_text=seq, sequence_length=len(seq))
        gc = _create_gc(gen_id, canonical_cid)
        pred = _create_pred("sp_03", canonical_cid, gen_id)
        eval_rec = _create_eval("se_03", "sp_03", canonical_cid, target_id, chain_id)
        archive = StructuralBatchArchiveModel(
            archive_id=arch_id,
            generation_id=wrong_gen_id,  # Wrong generation!
            canonical_archive_path=f"archives/{arch_id}.zip",
            archive_sha256="e" * 64,
            verification_status="verified",
            candidate_count=1,
            verified_at=datetime.now(timezone.utc),
        )
        scv = StructuralCandidateVerificationModel(
            verification_id="scv_03",
            archive_id=arch_id,
            generation_id=gen_id,
            candidate_id=canonical_cid,
            sequence_sha256=seq_sha,
            prediction_id="sp_03",
            structural_evaluation_id="se_03",
            target_structure_id=target_id,
            target_chain_id=chain_id,
            candidate_pdb_sha256="d" * 64,
            evidence_level="batch_integrity_verified",
            verification_status="verified",
            is_verified=True,
            verified_at=datetime.now(timezone.utc),
        )
        session.add_all([gen, gen_wrong, cand, gc, pred, eval_rec, archive, scv])

    with session_scope(isolated_db) as session:
        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=canonical_cid,
            target_structure_id=target_id,
            target_chain_id=chain_id,
            target_chain_length=60,
            verify_provenance=True,
        )

        assert ext.is_provenance_verified is False
        assert ext.is_eligible_for_profile_b is False
        assert "archive generation_id mismatch" in ext.plddt_exclusion_reason


def test_archive_reanchor_history_stale_verification(isolated_db):
    """If an archive was re-anchored after candidate verification, the verification is marked stale and fails closed."""
    gen_id = "gen_archive_reanchor_01"
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    canonical_cid = f"cand_{seq_sha}"
    target_id = "struct_target_1c99"
    chain_id = "A"
    arch_id = "sba_reanchor_test"
    old_sha = "1" * 64
    new_sha = "2" * 64

    now_utc = datetime.now(timezone.utc)
    verified_at = now_utc - timedelta(hours=2)
    reanchored_at = now_utc - timedelta(hours=1)  # Reanchored AFTER candidate verification!

    with session_scope(isolated_db) as session:
        gen = GenerationModel(generation_id=gen_id, prompt_source=f"{target_id}:{chain_id}", status="completed", total_candidates=1)
        cand = CandidateModel(candidate_id=canonical_cid, sequence_sha256=seq_sha, sequence_text=seq, sequence_length=len(seq))
        gc = _create_gc(gen_id, canonical_cid)
        pred = _create_pred("sp_reanchor", canonical_cid, gen_id)
        eval_rec = _create_eval("se_reanchor", "sp_reanchor", canonical_cid, target_id, chain_id)
        archive = StructuralBatchArchiveModel(
            archive_id=arch_id,
            generation_id=gen_id,
            canonical_archive_path=f"archives/{arch_id}.zip",
            archive_sha256=new_sha,
            verification_status="verified",
            candidate_count=1,
            verified_at=reanchored_at,
        )
        scv = StructuralCandidateVerificationModel(
            verification_id="scv_reanchor",
            archive_id=arch_id,
            generation_id=gen_id,
            candidate_id=canonical_cid,
            sequence_sha256=seq_sha,
            prediction_id="sp_reanchor",
            structural_evaluation_id="se_reanchor",
            target_structure_id=target_id,
            target_chain_id=chain_id,
            candidate_pdb_sha256="d" * 64,
            evidence_level="batch_integrity_verified",
            verification_status="verified",
            is_verified=True,
            verified_at=verified_at,  # Earlier than reanchored_at!
        )
        history = StructuralBatchArchiveHistoryModel(
            history_id="hist_01",
            archive_id=arch_id,
            generation_id=gen_id,
            previous_archive_sha256=old_sha,
            new_archive_sha256=new_sha,
            operator_id="test_admin",
            audit_reason="Administrative archive re-anchoring test",
            reanchored_at=reanchored_at,
        )
        session.add_all([gen, cand, gc, pred, eval_rec, archive, scv, history])

    with session_scope(isolated_db) as session:
        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=canonical_cid,
            target_structure_id=target_id,
            target_chain_id=chain_id,
            target_chain_length=60,
            verify_provenance=True,
        )

        assert ext.is_provenance_verified is False
        assert ext.is_eligible_for_profile_b is False
        assert "verification record is stale" in ext.plddt_exclusion_reason
        assert "archive was re-anchored at" in ext.plddt_exclusion_reason


def test_archive_reanchor_history_prior_to_verification_succeeds(isolated_db):
    """If candidate verification occurred AFTER archive re-anchoring, the verification is valid and succeeds."""
    gen_id = "gen_archive_reanchor_02"
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    canonical_cid = f"cand_{seq_sha}"
    target_id = "struct_target_1c99"
    chain_id = "A"
    arch_id = "sba_reanchor_test_2"
    old_sha = "1" * 64
    new_sha = "2" * 64

    now_utc = datetime.now(timezone.utc)
    reanchored_at = now_utc - timedelta(hours=2)
    verified_at = now_utc - timedelta(hours=1)  # Verified AFTER re-anchoring!

    with session_scope(isolated_db) as session:
        gen = GenerationModel(generation_id=gen_id, prompt_source=f"{target_id}:{chain_id}", status="completed", total_candidates=1)
        cand = CandidateModel(candidate_id=canonical_cid, sequence_sha256=seq_sha, sequence_text=seq, sequence_length=len(seq))
        gc = _create_gc(gen_id, canonical_cid)
        pred = _create_pred("sp_reanchor_2", canonical_cid, gen_id)
        eval_rec = _create_eval("se_reanchor_2", "sp_reanchor_2", canonical_cid, target_id, chain_id)
        archive = StructuralBatchArchiveModel(
            archive_id=arch_id,
            generation_id=gen_id,
            canonical_archive_path=f"archives/{arch_id}.zip",
            archive_sha256=new_sha,
            verification_status="verified",
            candidate_count=1,
            verified_at=reanchored_at,
        )
        scv = StructuralCandidateVerificationModel(
            verification_id="scv_reanchor_2",
            archive_id=arch_id,
            generation_id=gen_id,
            candidate_id=canonical_cid,
            sequence_sha256=seq_sha,
            prediction_id="sp_reanchor_2",
            structural_evaluation_id="se_reanchor_2",
            target_structure_id=target_id,
            target_chain_id=chain_id,
            candidate_pdb_sha256="d" * 64,
            evidence_level="batch_integrity_verified",
            verification_status="verified",
            is_verified=True,
            verified_at=verified_at,  # Verified AFTER reanchoring
        )
        history = StructuralBatchArchiveHistoryModel(
            history_id="hist_02",
            archive_id=arch_id,
            generation_id=gen_id,
            previous_archive_sha256=old_sha,
            new_archive_sha256=new_sha,
            operator_id="test_admin",
            audit_reason="Previous archive re-anchoring event",
            reanchored_at=reanchored_at,
        )
        session.add_all([gen, cand, gc, pred, eval_rec, archive, scv, history])

    with session_scope(isolated_db) as session:
        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=canonical_cid,
            target_structure_id=target_id,
            target_chain_id=chain_id,
            target_chain_length=60,
            verify_provenance=True,
        )

        assert ext.is_provenance_verified is True
        assert ext.is_eligible_for_profile_b is True
        assert ext.archive_sha256 == new_sha


def test_archive_reanchor_unrelated_archive_does_not_invalidate_candidate(isolated_db):
    """An administrative re-anchor of an unrelated archive in the same generation does not invalidate candidate."""
    gen_id = "gen_archive_unrelated_01"
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    canonical_cid = f"cand_{seq_sha}"
    target_id = "struct_target_1c99"
    chain_id = "A"
    arch_cand = "sba_candidate_archive"
    arch_other = "sba_unrelated_archive"
    sha_cand = "c" * 64
    sha_other_old = "1" * 64
    sha_other_new = "2" * 64

    now_utc = datetime.now(timezone.utc)
    t_cand_verified = now_utc - timedelta(hours=2)
    t_other_reanchor = now_utc - timedelta(hours=1)

    with session_scope(isolated_db) as session:
        gen = GenerationModel(generation_id=gen_id, prompt_source=f"{target_id}:{chain_id}", status="completed", total_candidates=1)
        cand = CandidateModel(candidate_id=canonical_cid, sequence_sha256=seq_sha, sequence_text=seq, sequence_length=len(seq))
        gc = _create_gc(gen_id, canonical_cid)
        pred = _create_pred("sp_unrelated_01", canonical_cid, gen_id)
        eval_rec = _create_eval("se_unrelated_01", "sp_unrelated_01", canonical_cid, target_id, chain_id)

        # 1. Candidate's referenced archive
        archive_cand = StructuralBatchArchiveModel(
            archive_id=arch_cand,
            generation_id=gen_id,
            canonical_archive_path=f"archives/{arch_cand}.zip",
            archive_sha256=sha_cand,
            verification_status="verified",
            candidate_count=1,
            verified_at=t_cand_verified,
        )

        # 2. Unrelated archive in same generation that gets re-anchored
        archive_other = StructuralBatchArchiveModel(
            archive_id=arch_other,
            generation_id=gen_id,
            canonical_archive_path=f"archives/{arch_other}.zip",
            archive_sha256=sha_other_new,
            verification_status="verified",
            candidate_count=1,
            verified_at=t_other_reanchor,
        )

        # 3. Candidate verification pointing ONLY to arch_cand
        scv = StructuralCandidateVerificationModel(
            verification_id="scv_unrelated_01",
            archive_id=arch_cand,
            generation_id=gen_id,
            candidate_id=canonical_cid,
            sequence_sha256=seq_sha,
            prediction_id="sp_unrelated_01",
            structural_evaluation_id="se_unrelated_01",
            target_structure_id=target_id,
            target_chain_id=chain_id,
            candidate_pdb_sha256="d" * 64,
            evidence_level="batch_integrity_verified",
            verification_status="verified",
            is_verified=True,
            verified_at=t_cand_verified,
        )

        # 4. History record belongs strictly to arch_other
        history_other = StructuralBatchArchiveHistoryModel(
            history_id="hist_other_01",
            archive_id=arch_other,
            generation_id=gen_id,
            previous_archive_sha256=sha_other_old,
            new_archive_sha256=sha_other_new,
            operator_id="test_admin",
            audit_reason="Re-anchoring unrelated archive",
            reanchored_at=t_other_reanchor,
        )

        session.add_all([gen, cand, gc, pred, eval_rec, archive_cand, archive_other, scv, history_other])

    with session_scope(isolated_db) as session:
        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=canonical_cid,
            target_structure_id=target_id,
            target_chain_id=chain_id,
            target_chain_length=60,
            verify_provenance=True,
        )

        assert ext.is_provenance_verified is True
        assert ext.is_eligible_for_profile_b is True
        assert ext.archive_id == arch_cand
        assert ext.archive_sha256 == sha_cand


def test_archive_digest_inconsistent_with_latest_history_fails_closed(isolated_db):
    """If current archive digest does not match latest re-anchor history new_archive_sha256, extraction fails closed."""
    gen_id = "gen_archive_inconsistent_01"
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    canonical_cid = f"cand_{seq_sha}"
    target_id = "struct_target_1c99"
    chain_id = "A"
    arch_id = "sba_inconsistent_01"
    current_sha = "c" * 64
    history_new_sha = "d" * 64  # Inconsistent with archive_sha256!

    now_utc = datetime.now(timezone.utc)

    with session_scope(isolated_db) as session:
        gen = GenerationModel(generation_id=gen_id, prompt_source=f"{target_id}:{chain_id}", status="completed", total_candidates=1)
        cand = CandidateModel(candidate_id=canonical_cid, sequence_sha256=seq_sha, sequence_text=seq, sequence_length=len(seq))
        gc = _create_gc(gen_id, canonical_cid)
        pred = _create_pred("sp_inconsistent_01", canonical_cid, gen_id)
        eval_rec = _create_eval("se_inconsistent_01", "sp_inconsistent_01", canonical_cid, target_id, chain_id)
        archive = StructuralBatchArchiveModel(
            archive_id=arch_id,
            generation_id=gen_id,
            canonical_archive_path=f"archives/{arch_id}.zip",
            archive_sha256=current_sha,
            verification_status="verified",
            candidate_count=1,
            verified_at=now_utc,
        )
        scv = StructuralCandidateVerificationModel(
            verification_id="scv_inconsistent_01",
            archive_id=arch_id,
            generation_id=gen_id,
            candidate_id=canonical_cid,
            sequence_sha256=seq_sha,
            prediction_id="sp_inconsistent_01",
            structural_evaluation_id="se_inconsistent_01",
            target_structure_id=target_id,
            target_chain_id=chain_id,
            candidate_pdb_sha256="e" * 64,
            evidence_level="batch_integrity_verified",
            verification_status="verified",
            is_verified=True,
            verified_at=now_utc,
        )
        history = StructuralBatchArchiveHistoryModel(
            history_id="hist_inconsistent_01",
            archive_id=arch_id,
            generation_id=gen_id,
            previous_archive_sha256="1" * 64,
            new_archive_sha256=history_new_sha,
            operator_id="test_admin",
            audit_reason="Corrupted re-anchor simulation",
            reanchored_at=now_utc - timedelta(minutes=5),
        )
        session.add_all([gen, cand, gc, pred, eval_rec, archive, scv, history])

    with session_scope(isolated_db) as session:
        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=canonical_cid,
            target_structure_id=target_id,
            target_chain_id=chain_id,
            target_chain_length=60,
            verify_provenance=True,
        )

        assert ext.is_provenance_verified is False
        assert ext.is_eligible_for_profile_b is False
        assert "is inconsistent with latest re-anchor history" in ext.plddt_exclusion_reason


def test_conflicting_or_broken_archive_history_fails_closed(isolated_db):
    """A broken archive re-anchor history chain fails closed with PROVENANCE_RECORD_MISMATCH."""
    gen_id = "gen_archive_broken_chain_01"
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    canonical_cid = f"cand_{seq_sha}"
    target_id = "struct_target_1c99"
    chain_id = "A"
    arch_id = "sba_broken_chain_01"

    now_utc = datetime.now(timezone.utc)
    t1 = now_utc - timedelta(hours=3)
    t2 = now_utc - timedelta(hours=2)
    t_ver = now_utc - timedelta(hours=1)

    sha_0 = "0" * 64
    sha_1 = "1" * 64
    sha_2_broken = "2" * 64
    sha_3 = "3" * 64

    with session_scope(isolated_db) as session:
        gen = GenerationModel(generation_id=gen_id, prompt_source=f"{target_id}:{chain_id}", status="completed", total_candidates=1)
        cand = CandidateModel(candidate_id=canonical_cid, sequence_sha256=seq_sha, sequence_text=seq, sequence_length=len(seq))
        gc = _create_gc(gen_id, canonical_cid)
        pred = _create_pred("sp_broken_01", canonical_cid, gen_id)
        eval_rec = _create_eval("se_broken_01", "sp_broken_01", canonical_cid, target_id, chain_id)
        archive = StructuralBatchArchiveModel(
            archive_id=arch_id,
            generation_id=gen_id,
            canonical_archive_path=f"archives/{arch_id}.zip",
            archive_sha256=sha_3,
            verification_status="verified",
            candidate_count=1,
            verified_at=t2,
        )
        scv = StructuralCandidateVerificationModel(
            verification_id="scv_broken_01",
            archive_id=arch_id,
            generation_id=gen_id,
            candidate_id=canonical_cid,
            sequence_sha256=seq_sha,
            prediction_id="sp_broken_01",
            structural_evaluation_id="se_broken_01",
            target_structure_id=target_id,
            target_chain_id=chain_id,
            candidate_pdb_sha256="f" * 64,
            evidence_level="batch_integrity_verified",
            verification_status="verified",
            is_verified=True,
            verified_at=t_ver,
        )
        # History 1: sha_0 -> sha_1
        h1 = StructuralBatchArchiveHistoryModel(
            history_id="hist_chain_01",
            archive_id=arch_id,
            generation_id=gen_id,
            previous_archive_sha256=sha_0,
            new_archive_sha256=sha_1,
            operator_id="test_admin",
            audit_reason="Step 1 re-anchor",
            reanchored_at=t1,
        )
        # History 2: sha_2_broken (does not match sha_1!) -> sha_3
        h2 = StructuralBatchArchiveHistoryModel(
            history_id="hist_chain_02",
            archive_id=arch_id,
            generation_id=gen_id,
            previous_archive_sha256=sha_2_broken,
            new_archive_sha256=sha_3,
            operator_id="test_admin",
            audit_reason="Step 2 broken chain",
            reanchored_at=t2,
        )
        session.add_all([gen, cand, gc, pred, eval_rec, archive, scv, h1, h2])

    with session_scope(isolated_db) as session:
        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=canonical_cid,
            target_structure_id=target_id,
            target_chain_id=chain_id,
            target_chain_length=60,
            verify_provenance=True,
        )

        assert ext.is_provenance_verified is False
        assert ext.is_eligible_for_profile_b is False
        assert "broken archive re-anchor history chain" in ext.plddt_exclusion_reason


# =============================================================================
# 3. Structural Staleness Detection Tests
# =============================================================================

def test_structural_staleness_unchanged_evidence_is_current(isolated_db):
    """A persisted Profile B ranking run with unchanged authoritative structural records returns 'current'."""
    gen_id = "gen_stale_test_01"
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    canonical_cid = f"cand_{seq_sha}"
    target_id = "struct_target_1c99"
    chain_id = "A"
    arch_id = "sba_stale_01"
    arch_sha = "a" * 64
    cand_pdb_sha = "b" * 64

    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=2)
    t_ranking = now_utc - timedelta(hours=1)

    with session_scope(isolated_db) as session:
        gen = GenerationModel(generation_id=gen_id, prompt_source=f"{target_id}:{chain_id}", status="completed", total_candidates=1)
        cand = CandidateModel(candidate_id=canonical_cid, sequence_sha256=seq_sha, sequence_text=seq, sequence_length=len(seq))
        gc = _create_gc(gen_id, canonical_cid)
        pred = _create_pred("sp_stale_01", canonical_cid, gen_id, created_at=t_records, completed_at=t_records)
        eval_rec = _create_eval("se_stale_01", "sp_stale_01", canonical_cid, target_id, chain_id, created_at=t_records, evaluated_at=t_records)
        archive = StructuralBatchArchiveModel(archive_id=arch_id, generation_id=gen_id, canonical_archive_path=f"archives/{arch_id}.zip", archive_sha256=arch_sha, verification_status="verified", candidate_count=1, verified_at=t_records, created_at=t_records)
        scv = StructuralCandidateVerificationModel(verification_id="scv_stale_01", archive_id=arch_id, generation_id=gen_id, candidate_id=canonical_cid, sequence_sha256=seq_sha, prediction_id="sp_stale_01", structural_evaluation_id="se_stale_01", target_structure_id=target_id, target_chain_id=chain_id, candidate_pdb_sha256=cand_pdb_sha, evidence_level="batch_integrity_verified", verification_status="verified", is_verified=True, verified_at=t_records, created_at=t_records)
        session.add_all([gen, cand, gc, pred, eval_rec, archive, scv])

    # Reconstruct structural extraction and compute structural cohort fingerprint
    with session_scope(isolated_db) as session:
        struct_dict = structural_metric_extractor.extract_for_generation(session=session, generation_id=gen_id, verify_provenance=True)
        gen_rec = generation_service.get_generation(gen_id)
        fp = RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=gen_rec.candidates,
            target_structure_id=target_id,
            target_chain_id=chain_id,
            structural_results=struct_dict,
        )

        # Persist ranking run
        run = RankingRunModel(
            ranking_run_id="rr_structural_01",
            generation_id=gen_id,
            profile_id=STRUCTURAL_PROFILE_B.profile_id,
            profile_name=STRUCTURAL_PROFILE_B.name,
            algorithm_version="deb_fast_non_dominated_sort_v1",
            cohort_fingerprint=fp,
            status="completed",
            total_candidates=1,
            unique_sequences=1,
            eligible_candidates=1,
            ineligible_candidates=0,
            total_fronts=1,
            front_counts={"1": 1},
            allow_mock=False,
            created_at=t_ranking,
        )
        cand_res = CandidateRankingResultModel(
            ranking_result_id="cr_stale_01",
            ranking_run_id="rr_structural_01",
            generation_id=gen_id,
            candidate_id=canonical_cid,
            sequence_sha256=seq_sha,
            sequence_length=len(seq),
            pareto_rank=1,
            pareto_status="pareto_optimal",
            eligibility_status="eligible",
            raw_objectives={"mean_plddt": 85.0, "fixed_alignment_tm_score": 0.82},
            missing_objectives=[],
            occurrence_count=1,
            is_duplicate=False,
            aggregated_candidate_ids=[canonical_cid],
            source_models=["esmif1"],
            is_mock=False,
            provenance_snapshot={"raw_objectives": {"mean_plddt": 85.0, "fixed_alignment_tm_score": 0.82}},
        )
        session.add_all([run, cand_res])

    # Retrieve latest ranking and assert current
    resp = ranking_service.get_latest_ranking_for_generation(gen_id)
    assert resp.is_stale is False
    assert resp.staleness_status == "current"
    assert resp.cohort_fingerprint == fp


def test_structural_staleness_on_archive_reanchoring(isolated_db):
    """Archive re-anchoring occurring after ranking execution marks the Profile B ranking run stale."""
    gen_id = "gen_stale_test_reanchor"
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    canonical_cid = f"cand_{seq_sha}"
    target_id = "struct_target_1c99"
    chain_id = "A"
    arch_id = "sba_stale_reanchor"
    old_sha = "a" * 64
    new_sha = "b" * 64

    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)
    t_reanchor = now_utc - timedelta(hours=1)  # Re-anchored AFTER ranking execution!

    with session_scope(isolated_db) as session:
        gen = GenerationModel(generation_id=gen_id, prompt_source=f"{target_id}:{chain_id}", status="completed", total_candidates=1)
        cand = CandidateModel(candidate_id=canonical_cid, sequence_sha256=seq_sha, sequence_text=seq, sequence_length=len(seq))
        gc = _create_gc(gen_id, canonical_cid)
        pred = _create_pred("sp_sr_01", canonical_cid, gen_id, created_at=t_records, completed_at=t_records)
        eval_rec = _create_eval("se_sr_01", "sp_sr_01", canonical_cid, target_id, chain_id, created_at=t_records, evaluated_at=t_records)
        archive = StructuralBatchArchiveModel(archive_id=arch_id, generation_id=gen_id, canonical_archive_path=f"archives/{arch_id}.zip", archive_sha256=old_sha, verification_status="verified", candidate_count=1, verified_at=t_records, created_at=t_records)
        scv = StructuralCandidateVerificationModel(verification_id="scv_sr_01", archive_id=arch_id, generation_id=gen_id, candidate_id=canonical_cid, sequence_sha256=seq_sha, prediction_id="sp_sr_01", structural_evaluation_id="se_sr_01", target_structure_id=target_id, target_chain_id=chain_id, candidate_pdb_sha256="c" * 64, evidence_level="batch_integrity_verified", verification_status="verified", is_verified=True, verified_at=t_records, created_at=t_records)
        session.add_all([gen, cand, gc, pred, eval_rec, archive, scv])

    with session_scope(isolated_db) as session:
        struct_dict = structural_metric_extractor.extract_for_generation(session=session, generation_id=gen_id, verify_provenance=True)
        gen_rec = generation_service.get_generation(gen_id)
        fp = RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=gen_rec.candidates,
            target_structure_id=target_id,
            target_chain_id=chain_id,
            structural_results=struct_dict,
        )

        run = RankingRunModel(
            ranking_run_id="rr_stale_reanchor_01",
            generation_id=gen_id,
            profile_id=STRUCTURAL_PROFILE_B.profile_id,
            profile_name=STRUCTURAL_PROFILE_B.name,
            algorithm_version="deb_fast_non_dominated_sort_v1",
            cohort_fingerprint=fp,
            status="completed",
            total_candidates=1,
            unique_sequences=1,
            eligible_candidates=1,
            ineligible_candidates=0,
            total_fronts=1,
            front_counts={"1": 1},
            allow_mock=False,
            created_at=t_ranking,
        )
        cand_res = CandidateRankingResultModel(
            ranking_result_id="cr_sr_01",
            ranking_run_id="rr_stale_reanchor_01",
            generation_id=gen_id,
            candidate_id=canonical_cid,
            sequence_sha256=seq_sha,
            sequence_length=len(seq),
            pareto_rank=1,
            pareto_status="pareto_optimal",
            eligibility_status="eligible",
            raw_objectives={"mean_plddt": 85.0, "fixed_alignment_tm_score": 0.82},
            missing_objectives=[],
            occurrence_count=1,
            is_duplicate=False,
            aggregated_candidate_ids=[canonical_cid],
            source_models=["esmif1"],
            is_mock=False,
            provenance_snapshot={"raw_objectives": {"mean_plddt": 85.0, "fixed_alignment_tm_score": 0.82}},
        )
        session.add_all([run, cand_res])

    # Now simulate an archive re-anchoring event occurring at t_reanchor (after t_ranking)
    with session_scope(isolated_db) as session:
        arch = session.get(StructuralBatchArchiveModel, arch_id)
        arch.archive_sha256 = new_sha
        hist = StructuralBatchArchiveHistoryModel(
            history_id="hist_stale_01",
            archive_id=arch_id,
            generation_id=gen_id,
            previous_archive_sha256=old_sha,
            new_archive_sha256=new_sha,
            operator_id="test_admin",
            audit_reason="Administrative re-anchoring post ranking",
            reanchored_at=t_reanchor,
        )
        session.add(hist)

    # Retrieval must detect staleness
    resp = ranking_service.get_latest_ranking_for_generation(gen_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"
    assert "was re-anchored at" in resp.stale_reason
    assert "after ranking execution at" in resp.stale_reason


def test_structural_staleness_on_newer_prediction(isolated_db):
    """A newer structure prediction persisted after ranking execution marks the run stale."""
    gen_id = "gen_stale_newer_pred"
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    canonical_cid = f"cand_{seq_sha}"
    target_id = "struct_target_1c99"
    chain_id = "A"
    arch_id = "sba_stale_pred"
    arch_sha = "a" * 64

    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)
    t_newer_pred = now_utc - timedelta(hours=1)

    with session_scope(isolated_db) as session:
        gen = GenerationModel(generation_id=gen_id, prompt_source=f"{target_id}:{chain_id}", status="completed", total_candidates=1)
        cand = CandidateModel(candidate_id=canonical_cid, sequence_sha256=seq_sha, sequence_text=seq, sequence_length=len(seq))
        gc = _create_gc(gen_id, canonical_cid)
        pred = _create_pred("sp_snp_01", canonical_cid, gen_id, created_at=t_records, completed_at=t_records)
        eval_rec = _create_eval("se_snp_01", "sp_snp_01", canonical_cid, target_id, chain_id, created_at=t_records, evaluated_at=t_records)
        archive = StructuralBatchArchiveModel(archive_id=arch_id, generation_id=gen_id, canonical_archive_path=f"archives/{arch_id}.zip", archive_sha256=arch_sha, verification_status="verified", candidate_count=1, verified_at=t_records, created_at=t_records)
        scv = StructuralCandidateVerificationModel(verification_id="scv_snp_01", archive_id=arch_id, generation_id=gen_id, candidate_id=canonical_cid, sequence_sha256=seq_sha, prediction_id="sp_snp_01", structural_evaluation_id="se_snp_01", target_structure_id=target_id, target_chain_id=chain_id, candidate_pdb_sha256="c" * 64, evidence_level="batch_integrity_verified", verification_status="verified", is_verified=True, verified_at=t_records, created_at=t_records)
        session.add_all([gen, cand, gc, pred, eval_rec, archive, scv])

    with session_scope(isolated_db) as session:
        struct_dict = structural_metric_extractor.extract_for_generation(session=session, generation_id=gen_id, verify_provenance=True)
        gen_rec = generation_service.get_generation(gen_id)
        fp = RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=gen_rec.candidates,
            target_structure_id=target_id,
            target_chain_id=chain_id,
            structural_results=struct_dict,
        )

        run = RankingRunModel(
            ranking_run_id="rr_stale_pred_01",
            generation_id=gen_id,
            profile_id=STRUCTURAL_PROFILE_B.profile_id,
            profile_name=STRUCTURAL_PROFILE_B.name,
            algorithm_version="deb_fast_non_dominated_sort_v1",
            cohort_fingerprint=fp,
            status="completed",
            total_candidates=1,
            unique_sequences=1,
            eligible_candidates=1,
            ineligible_candidates=0,
            total_fronts=1,
            front_counts={"1": 1},
            allow_mock=False,
            created_at=t_ranking,
        )
        cand_res = CandidateRankingResultModel(
            ranking_result_id="cr_snp_01",
            ranking_run_id="rr_stale_pred_01",
            generation_id=gen_id,
            candidate_id=canonical_cid,
            sequence_sha256=seq_sha,
            sequence_length=len(seq),
            pareto_rank=1,
            pareto_status="pareto_optimal",
            eligibility_status="eligible",
            raw_objectives={"mean_plddt": 85.0, "fixed_alignment_tm_score": 0.82},
            missing_objectives=[],
            occurrence_count=1,
            is_duplicate=False,
            aggregated_candidate_ids=[canonical_cid],
            source_models=["esmif1"],
            is_mock=False,
            provenance_snapshot={"raw_objectives": {"mean_plddt": 85.0, "fixed_alignment_tm_score": 0.82}},
        )
        session.add_all([run, cand_res])

    # Persist a newer prediction record
    with session_scope(isolated_db) as session:
        newer_p = _create_pred(
            "sp_snp_newer",
            canonical_cid,
            gen_id,
            mean_plddt=89.0,
            created_at=t_newer_pred,
            completed_at=t_newer_pred,
        )
        session.add(newer_p)

    resp = ranking_service.get_latest_ranking_for_generation(gen_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"
    assert "Newer structure predictions were persisted" in resp.stale_reason


def test_structural_staleness_on_newer_evaluation(isolated_db):
    """A newer structural evaluation persisted after ranking execution marks the run stale."""
    gen_id = "gen_stale_newer_eval"
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    canonical_cid = f"cand_{seq_sha}"
    target_id = "struct_target_1c99"
    chain_id = "A"
    arch_id = "sba_stale_eval"
    arch_sha = "a" * 64

    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)
    t_newer_eval = now_utc - timedelta(hours=1)

    with session_scope(isolated_db) as session:
        gen = GenerationModel(generation_id=gen_id, prompt_source=f"{target_id}:{chain_id}", status="completed", total_candidates=1)
        cand = CandidateModel(candidate_id=canonical_cid, sequence_sha256=seq_sha, sequence_text=seq, sequence_length=len(seq))
        gc = _create_gc(gen_id, canonical_cid)
        pred = _create_pred("sp_sne_01", canonical_cid, gen_id, created_at=t_records, completed_at=t_records)
        eval_rec = _create_eval("se_sne_01", "sp_sne_01", canonical_cid, target_id, chain_id, created_at=t_records, evaluated_at=t_records)
        archive = StructuralBatchArchiveModel(archive_id=arch_id, generation_id=gen_id, canonical_archive_path=f"archives/{arch_id}.zip", archive_sha256=arch_sha, verification_status="verified", candidate_count=1, verified_at=t_records, created_at=t_records)
        scv = StructuralCandidateVerificationModel(verification_id="scv_sne_01", archive_id=arch_id, generation_id=gen_id, candidate_id=canonical_cid, sequence_sha256=seq_sha, prediction_id="sp_sne_01", structural_evaluation_id="se_sne_01", target_structure_id=target_id, target_chain_id=chain_id, candidate_pdb_sha256="c" * 64, evidence_level="batch_integrity_verified", verification_status="verified", is_verified=True, verified_at=t_records, created_at=t_records)
        session.add_all([gen, cand, gc, pred, eval_rec, archive, scv])

    with session_scope(isolated_db) as session:
        struct_dict = structural_metric_extractor.extract_for_generation(session=session, generation_id=gen_id, verify_provenance=True)
        gen_rec = generation_service.get_generation(gen_id)
        fp = RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=gen_rec.candidates,
            target_structure_id=target_id,
            target_chain_id=chain_id,
            structural_results=struct_dict,
        )

        run = RankingRunModel(
            ranking_run_id="rr_stale_eval_01",
            generation_id=gen_id,
            profile_id=STRUCTURAL_PROFILE_B.profile_id,
            profile_name=STRUCTURAL_PROFILE_B.name,
            algorithm_version="deb_fast_non_dominated_sort_v1",
            cohort_fingerprint=fp,
            status="completed",
            total_candidates=1,
            unique_sequences=1,
            eligible_candidates=1,
            ineligible_candidates=0,
            total_fronts=1,
            front_counts={"1": 1},
            allow_mock=False,
            created_at=t_ranking,
        )
        cand_res = CandidateRankingResultModel(
            ranking_result_id="cr_sne_01",
            ranking_run_id="rr_stale_eval_01",
            generation_id=gen_id,
            candidate_id=canonical_cid,
            sequence_sha256=seq_sha,
            sequence_length=len(seq),
            pareto_rank=1,
            pareto_status="pareto_optimal",
            eligibility_status="eligible",
            raw_objectives={"mean_plddt": 85.0, "fixed_alignment_tm_score": 0.82},
            missing_objectives=[],
            occurrence_count=1,
            is_duplicate=False,
            aggregated_candidate_ids=[canonical_cid],
            source_models=["esmif1"],
            is_mock=False,
            provenance_snapshot={"raw_objectives": {"mean_plddt": 85.0, "fixed_alignment_tm_score": 0.82}},
        )
        session.add_all([run, cand_res])

    # Persist a newer evaluation record
    with session_scope(isolated_db) as session:
        newer_e = _create_eval(
            "se_sne_newer",
            "sp_sne_01",
            canonical_cid,
            target_id,
            chain_id,
            tm_score=0.88,
            valid_pairs=52,
            created_at=t_newer_eval,
            evaluated_at=t_newer_eval,
        )
        session.add(newer_e)

    resp = ranking_service.get_latest_ranking_for_generation(gen_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"
    assert "Newer structural evaluations were persisted" in resp.stale_reason


def test_structural_staleness_on_fingerprint_mismatch(isolated_db):
    """If candidate cohort fingerprint changes, the Profile B ranking run is marked stale."""
    gen_id = "gen_stale_fp_mismatch"
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    canonical_cid = f"cand_{seq_sha}"
    target_id = "struct_target_1c99"
    chain_id = "A"
    arch_id = "sba_stale_fp"
    arch_sha = "a" * 64

    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        gen = GenerationModel(generation_id=gen_id, prompt_source=f"{target_id}:{chain_id}", status="completed", total_candidates=1)
        cand = CandidateModel(candidate_id=canonical_cid, sequence_sha256=seq_sha, sequence_text=seq, sequence_length=len(seq))
        gc = _create_gc(gen_id, canonical_cid)
        pred = _create_pred("sp_sfp_01", canonical_cid, gen_id, created_at=t_records, completed_at=t_records)
        eval_rec = _create_eval("se_sfp_01", "sp_sfp_01", canonical_cid, target_id, chain_id, created_at=t_records, evaluated_at=t_records)
        archive = StructuralBatchArchiveModel(archive_id=arch_id, generation_id=gen_id, canonical_archive_path=f"archives/{arch_id}.zip", archive_sha256=arch_sha, verification_status="verified", candidate_count=1, verified_at=t_records, created_at=t_records)
        scv = StructuralCandidateVerificationModel(verification_id="scv_sfp_01", archive_id=arch_id, generation_id=gen_id, candidate_id=canonical_cid, sequence_sha256=seq_sha, prediction_id="sp_sfp_01", structural_evaluation_id="se_sfp_01", target_structure_id=target_id, target_chain_id=chain_id, candidate_pdb_sha256="c" * 64, evidence_level="batch_integrity_verified", verification_status="verified", is_verified=True, verified_at=t_records, created_at=t_records)
        session.add_all([gen, cand, gc, pred, eval_rec, archive, scv])

    with session_scope(isolated_db) as session:
        # Deliberately store a mismatched cohort fingerprint in the ranking run
        run = RankingRunModel(
            ranking_run_id="rr_stale_fp_01",
            generation_id=gen_id,
            profile_id=STRUCTURAL_PROFILE_B.profile_id,
            profile_name=STRUCTURAL_PROFILE_B.name,
            algorithm_version="deb_fast_non_dominated_sort_v1",
            cohort_fingerprint="f" * 64,  # Mismatched fingerprint
            status="completed",
            total_candidates=1,
            unique_sequences=1,
            eligible_candidates=1,
            ineligible_candidates=0,
            total_fronts=1,
            front_counts={"1": 1},
            allow_mock=False,
            created_at=t_ranking,
        )
        cand_res = CandidateRankingResultModel(
            ranking_result_id="cr_sfp_01",
            ranking_run_id="rr_stale_fp_01",
            generation_id=gen_id,
            candidate_id=canonical_cid,
            sequence_sha256=seq_sha,
            sequence_length=len(seq),
            pareto_rank=1,
            pareto_status="pareto_optimal",
            eligibility_status="eligible",
            raw_objectives={"mean_plddt": 85.0, "fixed_alignment_tm_score": 0.82},
            missing_objectives=[],
            occurrence_count=1,
            is_duplicate=False,
            aggregated_candidate_ids=[canonical_cid],
            source_models=["esmif1"],
            is_mock=False,
            provenance_snapshot={"raw_objectives": {"mean_plddt": 85.0, "fixed_alignment_tm_score": 0.82}},
        )
        session.add_all([run, cand_res])

    resp = ranking_service.get_latest_ranking_for_generation(gen_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"
    assert "Structural cohort evidence, metrics, or target configuration have changed" in resp.stale_reason


def test_profile_a_staleness_remains_independent_and_unaffected(isolated_db):
    """Profile A runs continue to use biophysical property staleness detection without structural interference."""
    gen_id = "gen_profile_a_isolation"
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    canonical_cid = f"cand_{seq_sha}"

    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        gen = GenerationModel(generation_id=gen_id, prompt_source="test_a", status="completed", total_candidates=1)
        cand = CandidateModel(candidate_id=canonical_cid, sequence_sha256=seq_sha, sequence_text=seq, sequence_length=len(seq))
        gc = _create_gc(gen_id, canonical_cid)
        prop_sol = PropertyPredictionModel(
            property_prediction_id="prop_sol_01",
            candidate_id=canonical_cid,
            prediction_type="solubility",
            predictor_name="netsolp",
            predictor_version="v1",
            status="predicted",
            raw_score=0.85,
            is_mock=False,
            created_at=t_records,
            completed_at=t_records,
        )
        prop_tm = PropertyPredictionModel(
            property_prediction_id="prop_tm_01",
            candidate_id=canonical_cid,
            prediction_type="thermostability",
            predictor_name="tmprot",
            predictor_version="v1",
            status="predicted",
            raw_score=68.5,
            is_mock=False,
            created_at=t_records,
            completed_at=t_records,
        )
        session.add_all([gen, cand, gc, prop_sol, prop_tm])

    with session_scope(isolated_db) as session:
        gen_rec = generation_service.get_generation(gen_id)
        fp_a = RankingService.compute_cohort_fingerprint(gen_id, gen_rec.candidates)

        run = RankingRunModel(
            ranking_run_id="rr_profile_a_01",
            generation_id=gen_id,
            profile_id=BIOPHYSICAL_PROFILE_A.profile_id,
            profile_name=BIOPHYSICAL_PROFILE_A.name,
            algorithm_version="deb_fast_non_dominated_sort_v1",
            cohort_fingerprint=fp_a,
            status="completed",
            total_candidates=1,
            unique_sequences=1,
            eligible_candidates=1,
            ineligible_candidates=0,
            total_fronts=1,
            front_counts={"1": 1},
            allow_mock=False,
            created_at=t_ranking,
        )
        cand_res = CandidateRankingResultModel(
            ranking_result_id="cr_pa_01",
            ranking_run_id="rr_profile_a_01",
            generation_id=gen_id,
            candidate_id=canonical_cid,
            sequence_sha256=seq_sha,
            sequence_length=len(seq),
            pareto_rank=1,
            pareto_status="pareto_optimal",
            eligibility_status="eligible",
            solubility_score=0.85,
            melting_temperature_score=68.5,
            raw_objectives={"solubility": 0.85, "melting_temperature": 68.5},
            missing_objectives=[],
            occurrence_count=1,
            is_duplicate=False,
            aggregated_candidate_ids=[canonical_cid],
            source_models=["baseline"],
            is_mock=False,
            provenance_snapshot={"raw_objectives": {"solubility": 0.85, "melting_temperature": 68.5}},
        )
        session.add_all([run, cand_res])

    resp = ranking_service.get_latest_ranking_for_generation(gen_id)
    assert resp.is_stale is False
    assert resp.staleness_status == "current"
    assert resp.profile_id == BIOPHYSICAL_PROFILE_A.profile_id
    assert resp.cohort_fingerprint == fp_a


# =============================================================================
# 4. Multi-Archive Per-Candidate Fingerprint Binding & Staleness Tests (Stage 5B-4F-6D-3B-3)
# =============================================================================


def _setup_two_candidate_two_archive_generation(
    session,
    gen_id: str,
    arch_a_id: str = "sba_multi_a",
    arch_a_sha: str = "1" * 64,
    arch_b_id: str = "sba_multi_b",
    arch_b_sha: str = "2" * 64,
    t_records: Optional[datetime] = None,
):
    """Helper to seed a generation with two candidates referencing two distinct verified archives."""
    t_rec = t_records or (datetime.now(timezone.utc) - timedelta(hours=3))
    target_id = "struct_target_1c99"
    chain_id = "A"
    seq_a = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_b = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQY"
    sha_a = _sha(seq_a)
    sha_b = _sha(seq_b)
    cid_a = f"cand_{sha_a}"
    cid_b = f"cand_{sha_b}"

    gen = GenerationModel(generation_id=gen_id, prompt_source=f"{target_id}:{chain_id}", status="completed", total_candidates=2)
    cand_a = CandidateModel(candidate_id=cid_a, sequence_sha256=sha_a, sequence_text=seq_a, sequence_length=len(seq_a))
    cand_b = CandidateModel(candidate_id=cid_b, sequence_sha256=sha_b, sequence_text=seq_b, sequence_length=len(seq_b))
    gc_a = _create_gc(gen_id, cid_a)
    gc_b = _create_gc(gen_id, cid_b)

    pred_a = _create_pred("sp_ma_01", cid_a, gen_id, mean_plddt=88.0, created_at=t_rec, completed_at=t_rec)
    pred_b = _create_pred("sp_mb_01", cid_b, gen_id, mean_plddt=82.0, created_at=t_rec, completed_at=t_rec)
    eval_a = _create_eval("se_ma_01", "sp_ma_01", cid_a, target_id, chain_id, tm_score=0.84, created_at=t_rec, evaluated_at=t_rec)
    eval_b = _create_eval("se_mb_01", "sp_mb_01", cid_b, target_id, chain_id, tm_score=0.79, created_at=t_rec, evaluated_at=t_rec)

    archive_a = StructuralBatchArchiveModel(
        archive_id=arch_a_id,
        generation_id=gen_id,
        canonical_archive_path=f"archives/{arch_a_id}.zip",
        archive_sha256=arch_a_sha,
        verification_status="verified",
        candidate_count=1,
        verified_at=t_rec,
        created_at=t_rec,
    )
    archive_b = StructuralBatchArchiveModel(
        archive_id=arch_b_id,
        generation_id=gen_id,
        canonical_archive_path=f"archives/{arch_b_id}.zip",
        archive_sha256=arch_b_sha,
        verification_status="verified",
        candidate_count=1,
        verified_at=t_rec,
        created_at=t_rec,
    )
    scv_a = StructuralCandidateVerificationModel(
        verification_id="scv_ma_01",
        archive_id=arch_a_id,
        generation_id=gen_id,
        candidate_id=cid_a,
        sequence_sha256=sha_a,
        prediction_id="sp_ma_01",
        structural_evaluation_id="se_ma_01",
        target_structure_id=target_id,
        target_chain_id=chain_id,
        candidate_pdb_sha256="c" * 64,
        evidence_level="batch_integrity_verified",
        verification_status="verified",
        is_verified=True,
        verified_at=t_rec,
        created_at=t_rec,
    )
    scv_b = StructuralCandidateVerificationModel(
        verification_id="scv_mb_01",
        archive_id=arch_b_id,
        generation_id=gen_id,
        candidate_id=cid_b,
        sequence_sha256=sha_b,
        prediction_id="sp_mb_01",
        structural_evaluation_id="se_mb_01",
        target_structure_id=target_id,
        target_chain_id=chain_id,
        candidate_pdb_sha256="d" * 64,
        evidence_level="batch_integrity_verified",
        verification_status="verified",
        is_verified=True,
        verified_at=t_rec,
        created_at=t_rec,
    )
    session.add_all([gen, cand_a, cand_b, gc_a, gc_b, pred_a, pred_b, eval_a, eval_b, archive_a, archive_b, scv_a, scv_b])
    return cid_a, cid_b, sha_a, sha_b, seq_a, seq_b


def test_multi_archive_two_candidates_eligible_and_exact_archive_binding(isolated_db):
    """Two candidates can independently reference different verified archives and remain eligible."""
    gen_id = "gen_multi_arch_01"
    arch_a_id, arch_a_sha = "sba_multi_a", "1" * 64
    arch_b_id, arch_b_sha = "sba_multi_b", "2" * 64

    with session_scope(isolated_db) as session:
        cid_a, cid_b, _, _, _, _ = _setup_two_candidate_two_archive_generation(
            session, gen_id, arch_a_id=arch_a_id, arch_a_sha=arch_a_sha, arch_b_id=arch_b_id, arch_b_sha=arch_b_sha
        )

    with session_scope(isolated_db) as session:
        struct_dict = structural_metric_extractor.extract_for_generation(
            session=session, generation_id=gen_id, verify_provenance=True
        )
        assert len(struct_dict) == 2
        ext_a = struct_dict[cid_a]
        ext_b = struct_dict[cid_b]
        assert ext_a.is_eligible_for_profile_b is True
        assert ext_a.is_provenance_verified is True
        assert ext_a.archive_id == arch_a_id
        assert ext_a.archive_sha256 == arch_a_sha
        assert ext_b.is_eligible_for_profile_b is True
        assert ext_b.is_provenance_verified is True
        assert ext_b.archive_id == arch_b_id
        assert ext_b.archive_sha256 == arch_b_sha


def test_multi_archive_per_candidate_archive_sensitivity_and_order_invariance(isolated_db):
    """
    Changing candidate A's archive ID or SHA, or candidate B's archive identity, changes the fingerprint,
    while candidate retrieval order does not affect the fingerprint.
    """
    gen_id = "gen_multi_arch_fp_01"
    with session_scope(isolated_db) as session:
        cid_a, cid_b, _, _, _, _ = _setup_two_candidate_two_archive_generation(session, gen_id)

    with session_scope(isolated_db) as session:
        struct_dict = structural_metric_extractor.extract_for_generation(
            session=session, generation_id=gen_id, verify_provenance=True
        )
        gen_rec = generation_service.get_generation(gen_id)

        fp_baseline = RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=gen_rec.candidates,
            target_structure_id="struct_target_1c99",
            target_chain_id="A",
            structural_results=struct_dict,
        )

        # 6. Candidate retrieval order does not affect the fingerprint
        reversed_cands = list(reversed(gen_rec.candidates))
        reversed_struct = {k: struct_dict[k] for k in reversed(list(struct_dict.keys()))}
        fp_reversed = RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=reversed_cands,
            target_structure_id="struct_target_1c99",
            target_chain_id="A",
            structural_results=reversed_struct,
        )
        assert fp_baseline == fp_reversed

        # 3. Changing only candidate A's archive ID changes the cohort fingerprint (even with fixed header)
        mod_a_id = dict(struct_dict)
        mod_a_id[cid_a] = struct_dict[cid_a].model_copy(update={"archive_id": "sba_multi_a_changed"})
        fp_a_id = RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=gen_rec.candidates,
            target_structure_id="struct_target_1c99",
            target_chain_id="A",
            archive_id="sba_fixed_hdr",
            archive_sha256="f" * 64,
            structural_results=mod_a_id,
        )
        fp_hdr_baseline = RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=gen_rec.candidates,
            target_structure_id="struct_target_1c99",
            target_chain_id="A",
            archive_id="sba_fixed_hdr",
            archive_sha256="f" * 64,
            structural_results=struct_dict,
        )
        assert fp_hdr_baseline != fp_a_id

        # 4. Changing only candidate A's archive SHA changes the fingerprint
        mod_a_sha = dict(struct_dict)
        mod_a_sha[cid_a] = struct_dict[cid_a].model_copy(
            update={
                "archive_sha256": "9" * 64,
                "provenance_verification": struct_dict[cid_a].provenance_verification.model_copy(
                    update={"batch_archive_sha256": "9" * 64}
                ),
            }
        )
        fp_a_sha = RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=gen_rec.candidates,
            target_structure_id="struct_target_1c99",
            target_chain_id="A",
            archive_id="sba_fixed_hdr",
            archive_sha256="f" * 64,
            structural_results=mod_a_sha,
        )
        assert fp_hdr_baseline != fp_a_sha

        # 5. Changing candidate B's archive identity (ID or SHA) does not leave the fingerprint unchanged
        mod_b_id = dict(struct_dict)
        mod_b_id[cid_b] = struct_dict[cid_b].model_copy(update={"archive_id": "sba_multi_b_changed"})
        fp_b_id = RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=gen_rec.candidates,
            target_structure_id="struct_target_1c99",
            target_chain_id="A",
            archive_id="sba_fixed_hdr",
            archive_sha256="f" * 64,
            structural_results=mod_b_id,
        )
        assert fp_hdr_baseline != fp_b_id

        mod_b_sha = dict(struct_dict)
        mod_b_sha[cid_b] = struct_dict[cid_b].model_copy(
            update={
                "archive_sha256": "8" * 64,
                "provenance_verification": struct_dict[cid_b].provenance_verification.model_copy(
                    update={"batch_archive_sha256": "8" * 64}
                ),
            }
        )
        fp_b_sha = RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=gen_rec.candidates,
            target_structure_id="struct_target_1c99",
            target_chain_id="A",
            archive_id="sba_fixed_hdr",
            archive_sha256="f" * 64,
            structural_results=mod_b_sha,
        )
        assert fp_hdr_baseline != fp_b_sha


@pytest.mark.parametrize("reanchor_target", ["archive_a", "archive_b", "unrelated"])
def test_multi_archive_reanchor_staleness_behavior(isolated_db, reanchor_target):
    """
    Re-anchoring candidate A's or candidate B's referenced archive makes the ranking stale,
    while re-anchoring an unrelated archive does not make the ranking stale.
    """
    gen_id = f"gen_multi_reanchor_{reanchor_target}"
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)
    t_reanchor = now_utc - timedelta(hours=1)

    with session_scope(isolated_db) as session:
        cid_a, cid_b, sha_a, sha_b, seq_a, seq_b = _setup_two_candidate_two_archive_generation(
            session, gen_id, t_records=t_records
        )
        unrelated_arch = StructuralBatchArchiveModel(
            archive_id="sba_unrelated",
            generation_id=gen_id,
            canonical_archive_path="archives/sba_unrelated.zip",
            archive_sha256="e" * 64,
            verification_status="verified",
            candidate_count=0,
            verified_at=t_records,
            created_at=t_records,
        )
        session.add(unrelated_arch)

    with session_scope(isolated_db) as session:
        struct_dict = structural_metric_extractor.extract_for_generation(
            session=session, generation_id=gen_id, verify_provenance=True
        )
        gen_rec = generation_service.get_generation(gen_id)
        fp = RankingService.compute_structural_cohort_fingerprint(
            generation_id=gen_id,
            candidates=gen_rec.candidates,
            target_structure_id="struct_target_1c99",
            target_chain_id="A",
            structural_results=struct_dict,
        )
        run = RankingRunModel(
            ranking_run_id=f"rr_{reanchor_target}",
            generation_id=gen_id,
            profile_id=STRUCTURAL_PROFILE_B.profile_id,
            profile_name=STRUCTURAL_PROFILE_B.name,
            algorithm_version="deb_fast_non_dominated_sort_v1",
            cohort_fingerprint=fp,
            status="completed",
            total_candidates=2,
            unique_sequences=2,
            eligible_candidates=2,
            ineligible_candidates=0,
            total_fronts=1,
            front_counts={"1": 2},
            allow_mock=False,
            created_at=t_ranking,
        )
        cr_a = CandidateRankingResultModel(
            ranking_result_id=f"cr_a_{reanchor_target}",
            ranking_run_id=f"rr_{reanchor_target}",
            generation_id=gen_id,
            candidate_id=cid_a,
            sequence_sha256=sha_a,
            sequence_length=len(seq_a),
            pareto_rank=1,
            pareto_status="pareto_optimal",
            eligibility_status="eligible",
            raw_objectives={"mean_plddt": 88.0, "fixed_alignment_tm_score": 0.84},
            missing_objectives=[],
            occurrence_count=1,
            is_duplicate=False,
            aggregated_candidate_ids=[cid_a],
            source_models=["esmif1"],
            is_mock=False,
            provenance_snapshot={"raw_objectives": {"mean_plddt": 88.0, "fixed_alignment_tm_score": 0.84}},
        )
        cr_b = CandidateRankingResultModel(
            ranking_result_id=f"cr_b_{reanchor_target}",
            ranking_run_id=f"rr_{reanchor_target}",
            generation_id=gen_id,
            candidate_id=cid_b,
            sequence_sha256=sha_b,
            sequence_length=len(seq_b),
            pareto_rank=2,
            pareto_status="dominated",
            eligibility_status="eligible",
            raw_objectives={"mean_plddt": 82.0, "fixed_alignment_tm_score": 0.79},
            missing_objectives=[],
            occurrence_count=1,
            is_duplicate=False,
            aggregated_candidate_ids=[cid_b],
            source_models=["esmif1"],
            is_mock=False,
            provenance_snapshot={"raw_objectives": {"mean_plddt": 82.0, "fixed_alignment_tm_score": 0.79}},
        )
        session.add_all([run, cr_a, cr_b])

    # Re-anchor the target archive
    target_arch_map = {
        "archive_a": ("sba_multi_a", "1" * 64),
        "archive_b": ("sba_multi_b", "2" * 64),
        "unrelated": ("sba_unrelated", "e" * 64),
    }
    target_arch_id, old_sha = target_arch_map[reanchor_target]
    new_sha = "7" * 64

    with session_scope(isolated_db) as session:
        arch = session.get(StructuralBatchArchiveModel, target_arch_id)
        arch.archive_sha256 = new_sha
        hist = StructuralBatchArchiveHistoryModel(
            history_id=f"sah_{reanchor_target}",
            archive_id=target_arch_id,
            generation_id=gen_id,
            previous_archive_sha256=old_sha,
            new_archive_sha256=new_sha,
            operator_id="test_admin",
            audit_reason="test reanchor",
            reanchored_at=t_reanchor,
        )
        session.add(hist)

    resp = ranking_service.get_latest_ranking_for_generation(gen_id)
    if reanchor_target in ("archive_a", "archive_b"):
        assert resp.is_stale is True
        assert resp.staleness_status == "stale"
        assert target_arch_id in resp.stale_reason
    else:
        assert resp.is_stale is False
        assert resp.staleness_status == "current"


def test_per_candidate_archive_identity_missing_invalid_inconsistent_fails_closed(isolated_db):
    """Missing, invalid, or inconsistent per-candidate archive identity must fail closed."""
    gen_id = "gen_multi_arch_fail_01"
    with session_scope(isolated_db) as session:
        cid_a, _, _, _, _, _ = _setup_two_candidate_two_archive_generation(session, gen_id)

    with session_scope(isolated_db) as session:
        struct_dict = structural_metric_extractor.extract_for_generation(
            session=session, generation_id=gen_id, verify_provenance=True
        )
        gen_rec = generation_service.get_generation(gen_id)

        # 1. Missing per-candidate archive_id on eligible candidate (even when global header provides archive_id)
        bad_no_id = dict(struct_dict)
        bad_no_id[cid_a] = struct_dict[cid_a].model_copy(update={"archive_id": None})
        with pytest.raises(ValueError, match="archive_id"):
            RankingService.compute_structural_cohort_fingerprint(
                generation_id=gen_id,
                candidates=gen_rec.candidates,
                target_structure_id="struct_target_1c99",
                target_chain_id="A",
                archive_id="sba_hdr_substitute",
                archive_sha256="a" * 64,
                structural_results=bad_no_id,
            )

        # 2. Missing per-candidate archive_sha256 on eligible candidate
        bad_no_sha = dict(struct_dict)
        bad_no_sha[cid_a] = struct_dict[cid_a].model_copy(update={"archive_sha256": None})
        with pytest.raises(ValueError, match="archive_sha256"):
            RankingService.compute_structural_cohort_fingerprint(
                generation_id=gen_id,
                candidates=gen_rec.candidates,
                target_structure_id="struct_target_1c99",
                target_chain_id="A",
                archive_id="sba_hdr_substitute",
                archive_sha256="a" * 64,
                structural_results=bad_no_sha,
            )

        # 3. Invalid per-candidate archive_sha256 (uppercase or short)
        for invalid_sha in ("1" * 63, "A" * 64, "g" * 64):
            bad_inv_sha = dict(struct_dict)
            bad_inv_sha[cid_a] = struct_dict[cid_a].model_copy(
                update={
                    "archive_sha256": invalid_sha,
                    "provenance_verification": struct_dict[cid_a].provenance_verification.model_copy(
                        update={"batch_archive_sha256": invalid_sha}
                    ),
                }
            )
            with pytest.raises(ValueError, match="archive_sha256"):
                RankingService.compute_structural_cohort_fingerprint(
                    generation_id=gen_id,
                    candidates=gen_rec.candidates,
                    target_structure_id="struct_target_1c99",
                    target_chain_id="A",
                    structural_results=bad_inv_sha,
                )

        # 4. Inconsistent archive_sha256 between extraction and provenance_verification
        bad_conflict = dict(struct_dict)
        bad_conflict[cid_a] = struct_dict[cid_a].model_copy(
            update={
                "archive_sha256": "1" * 64,
                "provenance_verification": struct_dict[cid_a].provenance_verification.model_copy(
                    update={"batch_archive_sha256": "9" * 64}
                ),
            }
        )
        with pytest.raises(ValueError, match="conflicting archive_sha256"):
            RankingService.compute_structural_cohort_fingerprint(
                generation_id=gen_id,
                candidates=gen_rec.candidates,
                target_structure_id="struct_target_1c99",
                target_chain_id="A",
                structural_results=bad_conflict,
            )

        # 5. Missing candidate_verification_id on eligible candidate
        bad_no_ver = dict(struct_dict)
        bad_no_ver[cid_a] = struct_dict[cid_a].model_copy(update={"candidate_verification_id": None})
        with pytest.raises(ValueError, match="candidate_verification_id"):
            RankingService.compute_structural_cohort_fingerprint(
                generation_id=gen_id,
                candidates=gen_rec.candidates,
                target_structure_id="struct_target_1c99",
                target_chain_id="A",
                structural_results=bad_no_ver,
            )


# =============================================================================
# 5. F-01 Structural Eligibility Consistency Tests (Stage 5B-4F-6D-3B-5)
# =============================================================================


def test_f01_missing_verification_clears_structural_eligibility(isolated_db):
    """Test A: Missing verification record clears is_eligible_for_profile_b and sets statuses to INELIGIBLE."""
    gen_id = "gen_f01_missing_scv"
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    cid = f"cand_{seq_sha}"
    target_id = "struct_target_1c99"
    chain_id = "A"
    t_rec = datetime.now(timezone.utc) - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        gen = GenerationModel(generation_id=gen_id, prompt_source=f"{target_id}:{chain_id}", status="completed", total_candidates=1)
        cand = CandidateModel(candidate_id=cid, sequence_sha256=seq_sha, sequence_text=seq, sequence_length=len(seq))
        gc = _create_gc(gen_id, cid)
        pred = _create_pred("sp_f01_a", cid, gen_id, created_at=t_rec, completed_at=t_rec)
        eval_rec = _create_eval("se_f01_a", "sp_f01_a", cid, target_id, chain_id, created_at=t_rec, evaluated_at=t_rec)
        session.add_all([gen, cand, gc, pred, eval_rec])

    with session_scope(isolated_db) as session:
        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=cid,
            target_structure_id=target_id,
            target_chain_id=chain_id,
            target_chain_length=50,
            verify_provenance=True,
        )
        assert ext.is_eligible_for_profile_b is False
        assert ext.is_eligible_for_profile_c is False
        assert ext.is_provenance_verified is False
        assert ext.archive_id is None
        assert ext.archive_sha256 is None
        assert ext.plddt_status == StructuralExtractionStatus.INELIGIBLE
        assert ext.tm_score_status == StructuralExtractionStatus.INELIGIBLE
        assert ext.plddt_exclusion_code == StructuralExclusionReason.UNVERIFIED_PROVENANCE
        assert ext.provenance_verification is not None
        assert ext.provenance_verification.is_eligible_for_profile_b is False


def test_f01_multiple_verification_records_clears_structural_eligibility(isolated_db):
    """Test B: Multiple verification records for one candidate/generation fail closed with INELIGIBLE status."""
    gen_id = "gen_f01_multi_scv"
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    cid = f"cand_{seq_sha}"
    target_id = "struct_target_1c99"
    chain_id = "A"
    t_rec = datetime.now(timezone.utc) - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        gen = GenerationModel(generation_id=gen_id, prompt_source=f"{target_id}:{chain_id}", status="completed", total_candidates=1)
        cand = CandidateModel(candidate_id=cid, sequence_sha256=seq_sha, sequence_text=seq, sequence_length=len(seq))
        gc = _create_gc(gen_id, cid)
        pred = _create_pred("sp_f01_b", cid, gen_id, created_at=t_rec, completed_at=t_rec)
        eval_rec = _create_eval("se_f01_b", "sp_f01_b", cid, target_id, chain_id, created_at=t_rec, evaluated_at=t_rec)
        arch_1 = StructuralBatchArchiveModel(
            archive_id="sba_f01_1", generation_id=gen_id, canonical_archive_path="archives/1.zip",
            archive_sha256="1" * 64, verification_status="verified", candidate_count=1, verified_at=t_rec, created_at=t_rec,
        )
        arch_2 = StructuralBatchArchiveModel(
            archive_id="sba_f01_2", generation_id=gen_id, canonical_archive_path="archives/2.zip",
            archive_sha256="2" * 64, verification_status="verified", candidate_count=1, verified_at=t_rec, created_at=t_rec,
        )
        scv_1 = StructuralCandidateVerificationModel(
            verification_id="scv_f01_1", archive_id="sba_f01_1", generation_id=gen_id, candidate_id=cid,
            sequence_sha256=seq_sha, prediction_id="sp_f01_b", structural_evaluation_id="se_f01_b",
            target_structure_id=target_id, target_chain_id=chain_id, candidate_pdb_sha256="c" * 64,
            evidence_level="batch_integrity_verified", verification_status="verified", is_verified=True,
            verified_at=t_rec, created_at=t_rec,
        )
        scv_2 = StructuralCandidateVerificationModel(
            verification_id="scv_f01_2", archive_id="sba_f01_2", generation_id=gen_id, candidate_id=cid,
            sequence_sha256=seq_sha, prediction_id="sp_f01_b", structural_evaluation_id="se_f01_b",
            target_structure_id=target_id, target_chain_id=chain_id, candidate_pdb_sha256="c" * 64,
            evidence_level="batch_integrity_verified", verification_status="verified", is_verified=True,
            verified_at=t_rec, created_at=t_rec,
        )
        session.add_all([gen, cand, gc, pred, eval_rec, arch_1, arch_2, scv_1, scv_2])

    with session_scope(isolated_db) as session:
        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=cid,
            target_structure_id=target_id,
            target_chain_id=chain_id,
            target_chain_length=50,
            verify_provenance=True,
        )
        assert ext.is_eligible_for_profile_b is False
        assert ext.is_eligible_for_profile_c is False
        assert ext.is_provenance_verified is False
        assert ext.archive_id is None
        assert ext.archive_sha256 is None
        assert ext.plddt_status == StructuralExtractionStatus.INELIGIBLE
        assert ext.tm_score_status == StructuralExtractionStatus.INELIGIBLE
        assert ext.plddt_exclusion_code == StructuralExclusionReason.PROVENANCE_RECORD_MISMATCH
        assert ext.provenance_verification is not None
        assert ext.provenance_verification.is_eligible_for_profile_b is False


def test_f01_valid_unique_verification_retains_eligibility_and_archive(isolated_db):
    """Test C: Candidate with one valid verification record retains eligibility and archive identity."""
    gen_id = "gen_f01_valid_scv"
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    cid = f"cand_{seq_sha}"
    target_id = "struct_target_1c99"
    chain_id = "A"
    t_rec = datetime.now(timezone.utc) - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        gen = GenerationModel(generation_id=gen_id, prompt_source=f"{target_id}:{chain_id}", status="completed", total_candidates=1)
        cand = CandidateModel(candidate_id=cid, sequence_sha256=seq_sha, sequence_text=seq, sequence_length=len(seq))
        gc = _create_gc(gen_id, cid)
        pred = _create_pred("sp_f01_c", cid, gen_id, created_at=t_rec, completed_at=t_rec)
        eval_rec = _create_eval("se_f01_c", "sp_f01_c", cid, target_id, chain_id, created_at=t_rec, evaluated_at=t_rec)
        arch = StructuralBatchArchiveModel(
            archive_id="sba_f01_valid", generation_id=gen_id, canonical_archive_path="archives/valid.zip",
            archive_sha256="a" * 64, verification_status="verified", candidate_count=1, verified_at=t_rec, created_at=t_rec,
        )
        scv = StructuralCandidateVerificationModel(
            verification_id="scv_f01_valid", archive_id="sba_f01_valid", generation_id=gen_id, candidate_id=cid,
            sequence_sha256=seq_sha, prediction_id="sp_f01_c", structural_evaluation_id="se_f01_c",
            target_structure_id=target_id, target_chain_id=chain_id, candidate_pdb_sha256="c" * 64,
            evidence_level="batch_integrity_verified", verification_status="verified", is_verified=True,
            verified_at=t_rec, created_at=t_rec,
        )
        session.add_all([gen, cand, gc, pred, eval_rec, arch, scv])

    with session_scope(isolated_db) as session:
        ext = structural_metric_extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=cid,
            target_structure_id=target_id,
            target_chain_id=chain_id,
            target_chain_length=50,
            verify_provenance=True,
        )
        assert ext.is_eligible_for_profile_b is True
        assert ext.is_eligible_for_profile_c is True
        assert ext.is_provenance_verified is True
        assert ext.archive_id == "sba_f01_valid"
        assert ext.archive_sha256 == "a" * 64
        assert ext.plddt_status == StructuralExtractionStatus.EXTRACTED
        assert ext.tm_score_status == StructuralExtractionStatus.EXTRACTED
        assert ext.plddt_exclusion_code is None
        assert ext.provenance_verification is not None
        assert ext.provenance_verification.is_eligible_for_profile_b is True
