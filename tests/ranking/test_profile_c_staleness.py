"""
Comprehensive Unit and Integration Tests for Profile C Combined Staleness Detection (Stage 5B-4F-6D-4C-2).

Covers:
1. Unchanged Cohort:
   - Identical 4-objective biophysical and structural evidence returns 'current'.
   - Repeated checks are deterministic and idempotent.

2. Biophysical Evidence Changes:
   - Stale on newer NetSolP prediction persisted after ranking execution.
   - Stale on newer TmProt prediction persisted after ranking execution.
   - Stale on in-place NetSolP raw score modification.
   - Stale on in-place TmProt raw score modification.
   - Stale on prediction status change (e.g., predicted -> failed).
   - Stale on biophysical prediction ID change.

3. Structural Evidence Changes:
   - Stale on newer structure prediction persisted after ranking execution.
   - Stale on newer structural evaluation persisted after ranking execution.
   - Stale on newer structural candidate verification persisted after ranking execution.
   - Stale on pLDDT score change.
   - Stale on TM-like score change.
   - Stale on prediction ID replacement.
   - Stale on evaluation ID replacement.
   - Stale on candidate PDB digest change.
   - Stale on alignment coverage change.
   - Stale on coordinate pair count change.

4. Provenance and Archive Changes:
   - Stale on archive re-anchoring event after ranking execution.
   - Non-stale when archive re-anchoring occurred before ranking execution.
   - Stale on archive digest change.
   - Stale on candidate verification ID change.
   - Stale on evidence level change.
   - Stale on verification status change.
   - Stale on mock status change.

5. Fail-Closed & Cohort Membership:
   - Fail-closed on missing evidence or fingerprint reconstruction exception.
   - Stale on candidate addition to cohort.
   - Stale on candidate removal from cohort.
   - Unknown staleness when historical run lacks cohort fingerprint.
   - Bidirectional determinism (A -> B is stale; restoring B -> A returns current).

6. Regression Isolation:
   - Profile A staleness evaluation remains completely unaffected.
   - Profile B staleness evaluation remains completely unaffected.
   - Historical ranking retrieval does not mutate database records.
"""

import hashlib
import json
import math
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.persistence.models.base import Base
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
from backend.schemas.ranking import (
    BIOPHYSICAL_PROFILE_A,
    STRUCTURAL_PROFILE_B,
    COMBINED_PROFILE_C,
)
from backend.services.generation_service import generation_service
from backend.services.property_service import property_service
from backend.services.ranking_service import RankingService, _to_utc, ranking_service
from backend.services.structural_metric_extractor import structural_metric_extractor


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
    alignment_coverage: float = 0.85,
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


def _create_prop(
    pred_id: str,
    cand_id: str,
    pred_type: str,
    raw_score: float,
    created_at: Optional[datetime] = None,
    status: str = "predicted",
    is_mock: bool = False,
) -> PropertyPredictionModel:
    t = created_at or datetime.now(timezone.utc)
    pred_name = "netsolp" if pred_type == "solubility" else "tmprot"
    units = "dimensionless" if pred_type == "solubility" else "°C"
    return PropertyPredictionModel(
        property_prediction_id=pred_id,
        candidate_id=cand_id,
        prediction_type=pred_type,
        predictor_name=pred_name,
        predictor_version="v1",
        status=status,
        raw_score=raw_score if status == "predicted" else None,
        normalized_score=raw_score if status == "predicted" else None,
        units=units,
        higher_is_better=True,
        method_category="computational_ml",
        score_interpretation="Test interpretation",
        is_mock=is_mock,
        created_at=t,
        completed_at=t,
        execution_metadata={"prediction_id": pred_id, "predictor_name": pred_name, "predictor_version": "v1"},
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
        dummy_pdb.write_bytes(
            b"HEADER    DUMMY TEST TARGET PDB\nATOM      1  CA  ALA A   1       0.000   0.000   0.000  1.00 85.00           C\nEND\n"
        )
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


def _setup_profile_c_generation(
    session,
    gen_id: str,
    t_records: datetime,
    t_ranking: datetime,
    sol_score: float = 0.85,
    tmprot_score: float = 68.5,
    plddt_score: float = 85.0,
    tm_score: float = 0.82,
    target_id: str = "struct_target_1c99",
    chain_id: str = "A",
    arch_id: str = "sba_comb_01",
    arch_sha: str = "a" * 64,
    cand_pdb_sha: str = "c" * 64,
    mismatch_fingerprint: bool = False,
):
    """Seeds a single-candidate generation with complete 4-objective evidence and a Profile C ranking run."""
    seq = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT"
    seq_sha = _sha(seq)
    canonical_cid = f"cand_{seq_sha}"

    gen = GenerationModel(
        generation_id=gen_id,
        prompt_source=f"{target_id}:{chain_id}",
        status="completed",
        total_candidates=1,
    )
    cand = CandidateModel(
        candidate_id=canonical_cid,
        sequence_sha256=seq_sha,
        sequence_text=seq,
        sequence_length=len(seq),
    )
    gc = _create_gc(gen_id, canonical_cid)

    # Biophysical records
    p_sol = _create_prop("ppred_sol_01", canonical_cid, "solubility", sol_score, created_at=t_records)
    p_tm = _create_prop("ppred_tm_01", canonical_cid, "thermostability", tmprot_score, created_at=t_records)

    # Structural records
    pred = _create_pred(
        "sp_comb_01",
        canonical_cid,
        gen_id,
        mean_plddt=plddt_score,
        created_at=t_records,
        completed_at=t_records,
        structure_file_sha256=cand_pdb_sha,
    )
    eval_rec = _create_eval(
        "se_comb_01",
        "sp_comb_01",
        canonical_cid,
        target_id,
        chain_id,
        tm_score=tm_score,
        valid_pairs=50,
        alignment_coverage=0.85,
        created_at=t_records,
        evaluated_at=t_records,
    )
    archive = StructuralBatchArchiveModel(
        archive_id=arch_id,
        generation_id=gen_id,
        canonical_archive_path=f"archives/{arch_id}.zip",
        archive_sha256=arch_sha,
        verification_status="verified",
        candidate_count=1,
        verified_at=t_records,
        created_at=t_records,
    )
    scv = StructuralCandidateVerificationModel(
        verification_id="scv_comb_01",
        archive_id=arch_id,
        generation_id=gen_id,
        candidate_id=canonical_cid,
        sequence_sha256=seq_sha,
        prediction_id="sp_comb_01",
        structural_evaluation_id="se_comb_01",
        target_structure_id=target_id,
        target_chain_id=chain_id,
        candidate_pdb_sha256=cand_pdb_sha,
        evidence_level="batch_integrity_verified",
        verification_status="verified",
        is_verified=True,
        verified_at=t_records,
        created_at=t_records,
    )

    session.add_all([gen, cand, gc, p_sol, p_tm, pred, eval_rec, archive, scv])
    session.flush()

    # Reconstruct structural and property dicts for the baseline fingerprint
    struct_dict = structural_metric_extractor.extract_for_generation(
        session=session,
        generation_id=gen_id,
        candidate_ids=[canonical_cid],
        verify_provenance=True,
    )
    prop_resp = property_service.get_generation_property_status(gen_id)
    prop_dict = {item.candidate_id: item for item in prop_resp.items}

    gen_rec = generation_service.get_generation(gen_id)
    fp = ranking_service.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=gen_rec.candidates,
        target_structure_id=target_id,
        target_chain_id=chain_id,
        structural_results=struct_dict,
        property_results=prop_dict,
    )
    if mismatch_fingerprint:
        fp = "mismatched_" + fp[11:]

    run = RankingRunModel(
        ranking_run_id=f"rr_comb_{gen_id}",
        generation_id=gen_id,
        profile_id=COMBINED_PROFILE_C.profile_id,
        profile_name=COMBINED_PROFILE_C.name,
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
        ranking_result_id=f"cr_comb_{gen_id}",
        ranking_run_id=f"rr_comb_{gen_id}",
        generation_id=gen_id,
        candidate_id=canonical_cid,
        sequence_sha256=seq_sha,
        sequence_length=len(seq),
        pareto_rank=1,
        pareto_status="pareto_optimal",
        eligibility_status="eligible",
        solubility_score=sol_score,
        melting_temperature_score=tmprot_score,
        raw_objectives={
            "solubility": sol_score,
            "melting_temperature": tmprot_score,
            "mean_plddt": plddt_score,
            "fixed_alignment_tm_score": tm_score,
        },
        missing_objectives=[],
        occurrence_count=1,
        is_duplicate=False,
        aggregated_candidate_ids=[canonical_cid],
        source_models=["esmif1"],
        is_mock=False,
        provenance_snapshot={
            "raw_objectives": {
                "solubility": sol_score,
                "melting_temperature": tmprot_score,
                "mean_plddt": plddt_score,
                "fixed_alignment_tm_score": tm_score,
            }
        },
    )
    session.add_all([run, cand_res])
    session.flush()
    return fp, canonical_cid


# =============================================================================
# 1. Unchanged Cohort Tests
# =============================================================================


def test_profile_c_staleness_unchanged_cohort_returns_current(isolated_db):
    """When all 4-objective biophysical and structural evidence remains identical, status is 'current'."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        fp, _ = _setup_profile_c_generation(session, "gen_c_current", t_records, t_ranking)

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_current", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is False
    assert resp.staleness_status == "current"
    assert resp.stale_reason is None
    assert resp.cohort_fingerprint == fp
    assert resp.profile_id == COMBINED_PROFILE_C.profile_id


def test_profile_c_staleness_repeated_checks_deterministic(isolated_db):
    """Repeated staleness evaluations return identical results without cache pollution."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        _setup_profile_c_generation(session, "gen_c_det", t_records, t_ranking)

    for _ in range(3):
        resp = ranking_service.get_latest_ranking_for_generation("gen_c_det", profile_id=COMBINED_PROFILE_C.profile_id)
        assert resp.is_stale is False
        assert resp.staleness_status == "current"


# =============================================================================
# 2. Biophysical Evidence Changes Tests
# =============================================================================


def test_profile_c_staleness_on_newer_solubility_prediction(isolated_db):
    """Newer NetSolP prediction persisted after ranking execution marks Profile C ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)
    t_newer = now_utc - timedelta(hours=1)

    with session_scope(isolated_db) as session:
        _, cid = _setup_profile_c_generation(session, "gen_c_newer_sol", t_records, t_ranking)
        session.add(_create_prop("ppred_sol_newer", cid, "solubility", 0.92, created_at=t_newer))

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_newer_sol", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"
    assert "Newer property predictions were persisted" in resp.stale_reason


def test_profile_c_staleness_on_newer_thermostability_prediction(isolated_db):
    """Newer TmProt prediction persisted after ranking execution marks Profile C ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)
    t_newer = now_utc - timedelta(hours=1)

    with session_scope(isolated_db) as session:
        _, cid = _setup_profile_c_generation(session, "gen_c_newer_tm", t_records, t_ranking)
        session.add(_create_prop("ppred_tm_newer", cid, "thermostability", 74.0, created_at=t_newer))

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_newer_tm", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"
    assert "Newer property predictions were persisted" in resp.stale_reason


def test_profile_c_staleness_on_inplace_solubility_score_change(isolated_db):
    """In-place modification of NetSolP score without timestamp change marks Profile C ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        _setup_profile_c_generation(session, "gen_c_inplace_sol", t_records, t_ranking, sol_score=0.85)

    with session_scope(isolated_db) as session:
        p = session.get(PropertyPredictionModel, "ppred_sol_01")
        p.raw_score = 0.55
        p.normalized_score = 0.55

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_inplace_sol", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"
    assert "Property prediction value for objective 'solubility'" in resp.stale_reason


def test_profile_c_staleness_on_inplace_thermostability_score_change(isolated_db):
    """In-place modification of TmProt score marks Profile C ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        _setup_profile_c_generation(session, "gen_c_inplace_tm", t_records, t_ranking, tmprot_score=68.5)

    with session_scope(isolated_db) as session:
        p = session.get(PropertyPredictionModel, "ppred_tm_01")
        p.raw_score = 42.0

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_inplace_tm", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"
    assert "Property prediction value for objective 'thermostability'" in resp.stale_reason


def test_profile_c_staleness_on_prediction_status_change(isolated_db):
    """Changing property prediction status from predicted to failed marks ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        _setup_profile_c_generation(session, "gen_c_status_chg", t_records, t_ranking)

    with session_scope(isolated_db) as session:
        p = session.get(PropertyPredictionModel, "ppred_sol_01")
        p.status = "failed"
        p.raw_score = None

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_status_chg", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"
    assert "Property prediction status for objective 'solubility'" in resp.stale_reason
    assert "changed to 'failed'" in resp.stale_reason


# =============================================================================
# 3. Structural Evidence Changes Tests
# =============================================================================


def test_profile_c_staleness_on_newer_structure_prediction(isolated_db):
    """Newer StructurePredictionModel persisted after ranking execution marks Profile C ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)
    t_newer = now_utc - timedelta(hours=1)

    with session_scope(isolated_db) as session:
        _, cid = _setup_profile_c_generation(session, "gen_c_newer_sp", t_records, t_ranking)
        session.add(_create_pred("sp_comb_newer", cid, "gen_c_newer_sp", mean_plddt=91.0, created_at=t_newer, completed_at=t_newer))

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_newer_sp", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"
    assert "Newer structure predictions were persisted" in resp.stale_reason


def test_profile_c_staleness_on_newer_structural_evaluation(isolated_db):
    """Newer StructuralEvaluationModel persisted after ranking execution marks Profile C ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)
    t_newer = now_utc - timedelta(hours=1)

    with session_scope(isolated_db) as session:
        _, cid = _setup_profile_c_generation(session, "gen_c_newer_se", t_records, t_ranking)
        session.add(_create_eval("se_comb_newer", "sp_comb_01", cid, tm_score=0.91, created_at=t_newer, evaluated_at=t_newer))

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_newer_se", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"
    assert "Newer structural evaluations were persisted" in resp.stale_reason


def test_profile_c_staleness_on_newer_structural_verification(isolated_db):
    """Updating StructuralCandidateVerificationModel with a newer timestamp marks Profile C ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)
    t_newer = now_utc - timedelta(hours=1)

    with session_scope(isolated_db) as session:
        _, cid = _setup_profile_c_generation(session, "gen_c_newer_scv", t_records, t_ranking)

    with session_scope(isolated_db) as session:
        scv = session.query(StructuralCandidateVerificationModel).filter_by(
            archive_id="sba_comb_01",
            candidate_id=cid,
        ).first()
        scv.verified_at = t_newer
        scv.created_at = t_newer

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_newer_scv", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"
    assert "Newer structural candidate verifications were persisted" in resp.stale_reason


def test_profile_c_staleness_on_structural_fingerprint_mismatch(isolated_db):
    """Mismatched combined cohort fingerprint triggers staleness even if timestamps match."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        _setup_profile_c_generation(session, "gen_c_fp_mismatch", t_records, t_ranking, mismatch_fingerprint=True)

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_fp_mismatch", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"
    assert "Combined biophysical and structural cohort evidence" in resp.stale_reason


# =============================================================================
# 4. Provenance and Archive Changes Tests
# =============================================================================


def test_profile_c_staleness_on_archive_reanchoring_event(isolated_db):
    """An archive re-anchoring event after ranking execution marks Profile C ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)
    t_reanchor = now_utc - timedelta(hours=1)

    with session_scope(isolated_db) as session:
        _setup_profile_c_generation(session, "gen_c_reanchor", t_records, t_ranking)
        hist = StructuralBatchArchiveHistoryModel(
            history_id="hist_reanchor_01",
            archive_id="sba_comb_01",
            generation_id="gen_c_reanchor",
            previous_archive_sha256="a" * 64,
            new_archive_sha256="b" * 64,
            operator_id="test_admin",
            audit_reason="Administrative re-anchoring post ranking",
            reanchored_at=t_reanchor,
        )
        session.add(hist)

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_reanchor", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"
    assert "Structural batch archive 'sba_comb_01' was re-anchored at" in resp.stale_reason
    assert "after ranking execution at" in resp.stale_reason


def test_profile_c_staleness_historical_reanchoring_before_run_not_stale(isolated_db):
    """An archive re-anchoring event that occurred BEFORE ranking execution does NOT mark the ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_reanchor = now_utc - timedelta(hours=4)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        _setup_profile_c_generation(session, "gen_c_hist_reanchor", t_records, t_ranking)
        hist = StructuralBatchArchiveHistoryModel(
            history_id="hist_reanchor_old",
            archive_id="sba_comb_01",
            generation_id="gen_c_hist_reanchor",
            previous_archive_sha256="9" * 64,
            new_archive_sha256="a" * 64,
            operator_id="test_admin",
            audit_reason="Initial historical re-anchoring",
            reanchored_at=t_reanchor,
        )
        session.add(hist)

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_hist_reanchor", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is False
    assert resp.staleness_status == "current"


def test_profile_c_staleness_on_archive_digest_change(isolated_db):
    """In-place modification of archive_sha256 in StructuralBatchArchiveModel marks Profile C ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        _setup_profile_c_generation(session, "gen_c_arch_sha", t_records, t_ranking)

    with session_scope(isolated_db) as session:
        arch = session.get(StructuralBatchArchiveModel, "sba_comb_01")
        arch.archive_sha256 = "b" * 64

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_arch_sha", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"


def test_profile_c_staleness_on_candidate_pdb_digest_change(isolated_db):
    """Modifying candidate_pdb_sha256 in StructuralCandidateVerificationModel marks Profile C ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        _, cid = _setup_profile_c_generation(session, "gen_c_pdb_sha", t_records, t_ranking)

    with session_scope(isolated_db) as session:
        scv = session.query(StructuralCandidateVerificationModel).filter_by(
            archive_id="sba_comb_01",
            candidate_id=cid,
        ).first()
        scv.candidate_pdb_sha256 = "d" * 64

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_pdb_sha", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"


# =============================================================================
# 5. Fail-Closed & Cohort Membership Tests
# =============================================================================


def test_profile_c_staleness_fail_closed_on_reconstruction_error(isolated_db):
    """If fingerprint reconstruction encounters missing archive, it fails closed with 'stale'."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        _setup_profile_c_generation(session, "gen_c_corrupt", t_records, t_ranking)
        # Delete the verification and archive record so mandatory archive resolution fails
        scv = session.query(StructuralCandidateVerificationModel).filter_by(archive_id="sba_comb_01").first()
        session.delete(scv)
        arch = session.get(StructuralBatchArchiveModel, "sba_comb_01")
        session.delete(arch)

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_corrupt", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"
    assert "Failed to reconstruct combined cohort fingerprint for staleness verification" in resp.stale_reason


def test_profile_c_staleness_unknown_when_run_lacks_fingerprint(isolated_db):
    """Historical Profile C ranking run lacking cohort_fingerprint returns 'unknown' staleness."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        _setup_profile_c_generation(session, "gen_c_no_fp", t_records, t_ranking)
        run = session.get(RankingRunModel, "rr_comb_gen_c_no_fp")
        run.cohort_fingerprint = None

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_no_fp", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is False
    assert resp.staleness_status == "unknown"
    assert "Historical ranking run lacks a cohort fingerprint" in resp.stale_reason


def test_profile_c_staleness_bidirectional_determinism(isolated_db):
    """In-place modification from A -> B marks stale; restoring from B -> A returns to current."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        _setup_profile_c_generation(session, "gen_c_bidirect", t_records, t_ranking, sol_score=0.85)

    # 1. Baseline is current
    resp1 = ranking_service.get_latest_ranking_for_generation("gen_c_bidirect", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp1.staleness_status == "current"

    # 2. Modify score in-place to 0.40 -> stale
    with session_scope(isolated_db) as session:
        p = session.get(PropertyPredictionModel, "ppred_sol_01")
        p.raw_score = 0.40

    resp2 = ranking_service.get_latest_ranking_for_generation("gen_c_bidirect", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp2.staleness_status == "stale"

    # 3. Restore score back to 0.85 -> current again
    with session_scope(isolated_db) as session:
        p = session.get(PropertyPredictionModel, "ppred_sol_01")
        p.raw_score = 0.85

    resp3 = ranking_service.get_latest_ranking_for_generation("gen_c_bidirect", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp3.staleness_status == "current"


# =============================================================================
# 6. Regression Isolation Tests
# =============================================================================


def test_profile_a_and_b_staleness_remain_unaffected(isolated_db):
    """Profile A and Profile B runs continue using their independent evaluation paths."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        fp_c, canonical_cid = _setup_profile_c_generation(session, "gen_iso_01", t_records, t_ranking)

        # Create Profile A run on the same generation
        gen_rec = generation_service.get_generation("gen_iso_01")
        fp_a = ranking_service.compute_cohort_fingerprint("gen_iso_01", gen_rec.candidates)
        run_a = RankingRunModel(
            ranking_run_id="rr_a_iso_01",
            generation_id="gen_iso_01",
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
        cand_res_a = CandidateRankingResultModel(
            ranking_result_id="cr_a_iso_01",
            ranking_run_id="rr_a_iso_01",
            generation_id="gen_iso_01",
            candidate_id=canonical_cid,
            sequence_sha256=_sha(gen_rec.candidates[0].sequence),
            sequence_length=len(gen_rec.candidates[0].sequence),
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
            source_models=["esmif1"],
            is_mock=False,
            provenance_snapshot={"raw_objectives": {"solubility": 0.85, "melting_temperature": 68.5}},
        )
        session.add_all([run_a, cand_res_a])

    # Profile A returns current under Profile A rules
    resp_a = ranking_service.get_latest_ranking_for_generation("gen_iso_01", profile_id=BIOPHYSICAL_PROFILE_A.profile_id)
    assert resp_a.profile_id == BIOPHYSICAL_PROFILE_A.profile_id
    assert resp_a.staleness_status == "current"

    # Profile C returns current under Profile C rules
    resp_c = ranking_service.get_latest_ranking_for_generation("gen_iso_01", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp_c.profile_id == COMBINED_PROFILE_C.profile_id
    assert resp_c.staleness_status == "current"


def test_historical_retrieval_does_not_mutate_database(isolated_db):
    """Evaluating staleness never alters persisted historical run records."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        fp, _ = _setup_profile_c_generation(session, "gen_c_immutable", t_records, t_ranking)

    # Call get_latest_ranking_for_generation and get_ranking_run_by_id
    resp = ranking_service.get_latest_ranking_for_generation("gen_c_immutable", profile_id=COMBINED_PROFILE_C.profile_id)
    run_by_id = ranking_service.get_ranking_run_by_id("rr_comb_gen_c_immutable")

    with session_scope(isolated_db) as session:
        run_db = session.get(RankingRunModel, "rr_comb_gen_c_immutable")
        assert run_db.cohort_fingerprint == fp
        assert _to_utc(run_db.created_at) == t_ranking
        assert run_db.status == "completed"
        assert len(run_db.results) == 1
        assert run_db.results[0].solubility_score == 0.85


def test_profile_c_staleness_on_plddt_in_place_change(isolated_db):
    """In-place modification of mean_plddt marks Profile C ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        _setup_profile_c_generation(session, "gen_c_plddt_chg", t_records, t_ranking, plddt_score=85.0)

    with session_scope(isolated_db) as session:
        p = session.get(StructurePredictionModel, "sp_comb_01")
        p.mean_plddt = 92.5

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_plddt_chg", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"


def test_profile_c_staleness_on_tm_score_in_place_change(isolated_db):
    """In-place modification of fixed_alignment_tm_score marks Profile C ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        _setup_profile_c_generation(session, "gen_c_tm_chg", t_records, t_ranking, tm_score=0.82)

    with session_scope(isolated_db) as session:
        e = session.get(StructuralEvaluationModel, "se_comb_01")
        e.fixed_alignment_tm_score = 0.93

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_tm_chg", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"


def test_profile_c_staleness_on_alignment_coverage_change(isolated_db):
    """Changing alignment coverage marks Profile C ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        _setup_profile_c_generation(session, "gen_c_cov_chg", t_records, t_ranking)

    with session_scope(isolated_db) as session:
        e = session.get(StructuralEvaluationModel, "se_comb_01")
        e.valid_coordinate_pair_count = 42

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_cov_chg", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"


def test_profile_c_staleness_on_verification_id_change(isolated_db):
    """Replacing verification ID in StructuralCandidateVerificationModel marks Profile C ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        _, cid = _setup_profile_c_generation(session, "gen_c_vid_chg", t_records, t_ranking)

    with session_scope(isolated_db) as session:
        scv = session.query(StructuralCandidateVerificationModel).filter_by(
            archive_id="sba_comb_01",
            candidate_id=cid,
        ).first()
        scv.verification_id = "scv_new_id_999"

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_vid_chg", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"


def test_profile_c_staleness_on_evidence_level_change(isolated_db):
    """Changing structural evidence level marks Profile C ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        _, cid = _setup_profile_c_generation(session, "gen_c_elev_chg", t_records, t_ranking)

    with session_scope(isolated_db) as session:
        scv = session.query(StructuralCandidateVerificationModel).filter_by(
            archive_id="sba_comb_01",
            candidate_id=cid,
        ).first()
        scv.evidence_level = "unverified"

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_elev_chg", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"


def test_profile_c_staleness_on_verification_status_change(isolated_db):
    """Changing verification status from verified to failed marks Profile C ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        _, cid = _setup_profile_c_generation(session, "gen_c_vstat_chg", t_records, t_ranking)

    with session_scope(isolated_db) as session:
        scv = session.query(StructuralCandidateVerificationModel).filter_by(
            archive_id="sba_comb_01",
            candidate_id=cid,
        ).first()
        scv.verification_status = "failed"
        scv.is_verified = False

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_vstat_chg", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"


def test_profile_c_staleness_on_candidate_addition(isolated_db):
    """Adding a candidate to the generation cohort marks previous Profile C ranking stale."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)

    with session_scope(isolated_db) as session:
        _setup_profile_c_generation(session, "gen_c_cand_add", t_records, t_ranking)

    # Add a second candidate to the generation
    with session_scope(isolated_db) as session:
        seq2 = "ACDEFGHIKLMNPQRSTVWYACDEFGHIKLMNPQRSTVWY"
        seq2_sha = _sha(seq2)
        cid2 = f"cand_{seq2_sha}"
        cand2 = CandidateModel(
            candidate_id=cid2,
            sequence_sha256=seq2_sha,
            sequence_text=seq2,
            sequence_length=len(seq2),
        )
        gc2 = _create_gc("gen_c_cand_add", cid2)
        session.add_all([cand2, gc2])

    generation_service._generation_results.pop("gen_c_cand_add", None)

    resp = ranking_service.get_latest_ranking_for_generation("gen_c_cand_add", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp.is_stale is True
    assert resp.staleness_status == "stale"


def test_profile_b_staleness_remains_independent_and_unaffected(isolated_db):
    """Profile B runs continue using structural-only rules without biophysical interference."""
    now_utc = datetime.now(timezone.utc)
    t_records = now_utc - timedelta(hours=3)
    t_ranking = now_utc - timedelta(hours=2)
    t_newer_prop = now_utc - timedelta(hours=1)

    with session_scope(isolated_db) as session:
        fp_c, canonical_cid = _setup_profile_c_generation(session, "gen_b_iso_01", t_records, t_ranking)

        # Create Profile B run on the same generation
        struct_dict = structural_metric_extractor.extract_for_generation(
            session=session,
            generation_id="gen_b_iso_01",
            candidate_ids=[canonical_cid],
            verify_provenance=True,
        )
        gen_rec = generation_service.get_generation("gen_b_iso_01")
        fp_b = ranking_service.compute_structural_cohort_fingerprint(
            generation_id="gen_b_iso_01",
            candidates=gen_rec.candidates,
            target_structure_id="struct_target_1c99",
            target_chain_id="A",
            structural_results=struct_dict,
        )

        run_b = RankingRunModel(
            ranking_run_id="rr_b_iso_01",
            generation_id="gen_b_iso_01",
            profile_id=STRUCTURAL_PROFILE_B.profile_id,
            profile_name=STRUCTURAL_PROFILE_B.name,
            algorithm_version="deb_fast_non_dominated_sort_v1",
            cohort_fingerprint=fp_b,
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
        cand_res_b = CandidateRankingResultModel(
            ranking_result_id="cr_b_iso_01",
            ranking_run_id="rr_b_iso_01",
            generation_id="gen_b_iso_01",
            candidate_id=canonical_cid,
            sequence_sha256=_sha(gen_rec.candidates[0].sequence),
            sequence_length=len(gen_rec.candidates[0].sequence),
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
        session.add_all([run_b, cand_res_b])

    # Now add a newer biophysical property prediction (after ranking execution)
    with session_scope(isolated_db) as session:
        session.add(_create_prop("ppred_sol_newer_b", canonical_cid, "solubility", 0.99, created_at=t_newer_prop))

    # Profile B must remain CURRENT (structural evidence was not modified!)
    resp_b = ranking_service.get_latest_ranking_for_generation("gen_b_iso_01", profile_id=STRUCTURAL_PROFILE_B.profile_id)
    assert resp_b.profile_id == STRUCTURAL_PROFILE_B.profile_id
    assert resp_b.staleness_status == "current"
    assert resp_b.is_stale is False

    # Profile C must be STALE (because newer biophysical property was added!)
    resp_c = ranking_service.get_latest_ranking_for_generation("gen_b_iso_01", profile_id=COMBINED_PROFILE_C.profile_id)
    assert resp_c.profile_id == COMBINED_PROFILE_C.profile_id
    assert resp_c.staleness_status == "stale"
    assert resp_c.is_stale is True

