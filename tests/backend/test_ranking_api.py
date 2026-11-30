"""
Focused integration tests for the Pareto Ranking FastAPI endpoints.

Verifies:
1. POST /api/ranking/cohort returns 200 with valid Pareto ranking response.
2. POST /api/ranking/cohort with unknown generation returns 404.
3. POST /api/ranking/cohort with invalid/unsafe generation ID returns 400.
4. POST /api/ranking/cohort with unsupported profile returns 422.
5. POST /api/ranking/cohort mock quarantine behavior (allow_mock=False vs allow_mock=True).
6. GET /api/ranking/{generation_id} returns 200 with latest run and does not create new runs (read-only).
7. GET /api/ranking/{generation_id} when generation exists but has no ranking returns 404.
8. GET /api/ranking/{generation_id} with unknown generation returns 404.
9. GET /api/ranking/{generation_id} flags is_stale=True when property predictions are updated after run.
10. GET /api/ranking/runs/{ranking_run_id} returns 200 for known run, 404 for unknown run.
11. Multiple POST /api/ranking/cohort calls create distinct historical runs, both retrievable by ID.
"""

import datetime
import hashlib
from typing import Any, Dict, List, Optional
import uuid
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.main import app
from backend.persistence.models.base import Base, utc_now
from backend.persistence.models.generation import (
    CandidateModel,
    GenerationCandidateModel,
    GenerationModel,
)
from backend.persistence.models.property import PropertyPredictionModel
from backend.persistence.models.ranking import (
    CandidateRankingResultModel,
    RankingRunModel,
)
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.models.structural_provenance import (
    StructuralBatchArchiveModel,
    StructuralCandidateVerificationModel,
    StructuralBatchArchiveHistoryModel,
)
from backend.persistence.session import configure_sqlite_engine, session_scope
from backend.schemas.candidate import CandidateRecord, ModelProvenanceRecord
from backend.schemas.generation import BaselineGenerationResponse
from backend.schemas.ranking import (
    BIOPHYSICAL_PROFILE_A,
    STRUCTURAL_PROFILE_B,
)
from backend.services.generation_service import generation_service
from backend.services.property_service import property_service
from backend.services.ranking_service import ranking_service
from backend.services.structural_metric_extractor import structural_metric_extractor


def _make_sha(seq: str) -> str:
    return hashlib.sha256(seq.strip().upper().encode("utf-8")).hexdigest()


@pytest.fixture
def ranking_api_client():
    """Sets up an isolated in-memory SQLite database wired to services and yields TestClient."""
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

    client = TestClient(app)
    yield client, session_factory

    generation_service.clear()
    generation_service.set_session_factory(None)
    property_service.clear()
    property_service.set_session_factory(None)
    ranking_service.set_session_factory(None)
    structural_metric_extractor.set_session_factory(None)
    property_service.clear()
    property_service.set_session_factory(None)
    ranking_service.set_session_factory(None)
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _seed_test_cohort(
    session_factory,
    generation_id: str,
    candidates_spec: list[dict],
):
    """Helper to populate database with generation, candidates, and predictions."""
    seen_cids = set()
    candidate_records = []

    with session_scope(session_factory) as session:
        gen = GenerationModel(
            generation_id=generation_id,
            prompt_source="1l2y_A",
            status="completed",
            total_candidates=len(candidates_spec),
        )
        session.add(gen)

        for cdata in candidates_spec:
            seq = cdata["sequence"]
            sha = _make_sha(seq)
            cid = f"cand_{sha}"

            if cid not in seen_cids:
                seen_cids.add(cid)
                existing_cand = session.query(CandidateModel).filter_by(candidate_id=cid).first()
                if not existing_cand:
                    cand = CandidateModel(
                        candidate_id=cid,
                        sequence_sha256=sha,
                        sequence_text=seq,
                        sequence_length=len(seq),
                    )
                    session.add(cand)

            prov = GenerationCandidateModel(
                provenance_id=f"prov_{uuid.uuid4().hex[:12]}",
                generation_id=generation_id,
                candidate_id=cid,
                generator_name=cdata.get("generator", "proteinmpnn"),
                attempt_number=1,
                model_name=cdata.get("generator", "proteinmpnn"),
                model_version="v1.0",
                created_at=utc_now(),
            )
            session.add(prov)

            # Solubility
            if cdata.get("solubility") is not None:
                sol_pred = PropertyPredictionModel(
                    property_prediction_id=f"pp_sol_{uuid.uuid4().hex[:12]}",
                    candidate_id=cid,
                    prediction_type="solubility",
                    predictor_name="netsolp-1.0",
                    predictor_version="1.0",
                    status="predicted",
                    raw_score=cdata.get("solubility"),
                    normalized_score=cdata.get("solubility"),
                    units="probability",
                    is_mock=cdata.get("is_mock_sol", False),
                    execution_metadata=cdata.get("sol_prov", {
                        "predictor_name": "netsolp-1.0",
                        "predictor_version": "1.0",
                        "model_variant": "Distilled",
                    }),
                    created_at=cdata.get("created_at", utc_now()),
                )
                session.add(sol_pred)

            # Melting temperature
            if cdata.get("melting_temperature") is not None:
                tm_pred = PropertyPredictionModel(
                    property_prediction_id=f"pp_tm_{uuid.uuid4().hex[:12]}",
                    candidate_id=cid,
                    prediction_type="thermostability",
                    predictor_name="TmProt",
                    predictor_version="1.0",
                    status="predicted",
                    raw_score=cdata.get("melting_temperature"),
                    normalized_score=cdata.get("melting_temperature"),
                    units="°C",
                    is_mock=cdata.get("is_mock_tm", False),
                    execution_metadata=cdata.get("tm_prov", {
                        "predictor_name": "tmprot",
                        "model_name": "loschmidt/TmProt",
                        "adapter_revision": "02d4c12b39ffae8a6cde64a401210390ea9cb23f",
                        "base_model": "facebook/esm2_t33_650M_UR50D",
                        "units": "°C",
                    }),
                    created_at=cdata.get("created_at", utc_now()),
                )
                session.add(tm_pred)

            candidate_records.append(
                CandidateRecord(
                    candidate_id=cid,
                    sequence=seq,
                    sequence_length=len(seq),
                    source_models=[cdata.get("generator", "proteinmpnn")],
                    generation_types=["ordinary"],
                    generation_provenance=[
                        ModelProvenanceRecord(
                            model_name=cdata.get("generator", "proteinmpnn"),
                            generation_type="ordinary",
                            raw_score=-1.0,
                            generation_parameters={},
                            timestamp="2026-11-19T00:00:00Z",
                        )
                    ],
                )
            )

    gen_resp = BaselineGenerationResponse(
        generation_id=generation_id,
        structure_id="1l2y",
        selected_chain="A",
        model_index=0,
        target_sequence="MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG",
        target_sequence_length=76,
        overall_status="success",
        total_candidates_generated=len(candidate_records),
        unique_candidates_count=len(candidate_records),
        novel_candidates_count=len(candidate_records),
        duplicate_candidates_count=0,
        candidates=candidate_records,
        model_execution_summaries={},
        timestamp="2026-11-19T00:00:00Z",
    )
    generation_service._generation_results[generation_id] = gen_resp


# =============================================================================
# API Endpoint Tests
# =============================================================================

def test_post_ranking_cohort_success(ranking_api_client):
    """Verifies POST /api/ranking/cohort with valid input returns 200 and Pareto ranking."""
    client, session_factory = ranking_api_client
    gen_id = "gen_api_01"

    seq1 = "ACDEFGHIKLMNPQRSTVWY"  # Pareto optimal
    seq2 = "CDEFGHIKLMNPQRSTVWYA"  # Dominated
    _seed_test_cohort(
        session_factory,
        gen_id,
        [
            {"sequence": seq1, "solubility": 0.88, "melting_temperature": 68.0},
            {"sequence": seq2, "solubility": 0.70, "melting_temperature": 50.0},
        ],
    )

    payload = {
        "generation_id": gen_id,
        "profile_id": "profile_a_biophysical",
        "allow_mock": False,
    }
    response = client.post("/api/ranking/cohort", json=payload)
    assert response.status_code == 200
    data = response.json()

    assert data["generation_id"] == gen_id
    assert data["profile_id"] == "profile_a_biophysical"
    assert data["ranking_run_id"].startswith("rr_")
    assert data["algorithm_version"] == "deb_fast_non_dominated_sort_v1"
    assert data["total_input_candidates"] == 2
    assert data["unique_sequences_count"] == 2
    assert data["eligible_candidates_count"] == 2
    assert data["total_fronts"] == 2

    cands = data["candidates"]
    assert len(cands) == 2
    # Verify Front 1 and Front 2
    cands_by_sha = {c["sequence_sha256"]: c for c in cands}
    assert cands_by_sha[_make_sha(seq1)]["pareto_rank"] == 1
    assert cands_by_sha[_make_sha(seq1)]["pareto_status"] == "pareto_optimal"
    assert cands_by_sha[_make_sha(seq2)]["pareto_rank"] == 2
    assert cands_by_sha[_make_sha(seq2)]["pareto_status"] == "dominated"


def test_post_ranking_cohort_unknown_generation_404(ranking_api_client):
    """Verifies POST /api/ranking/cohort returns 404 when generation_id does not exist."""
    client, _ = ranking_api_client
    response = client.post(
        "/api/ranking/cohort",
        json={"generation_id": "gen_does_not_exist", "profile_id": "profile_a_biophysical"},
    )
    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


def test_post_ranking_cohort_invalid_generation_id_400(ranking_api_client):
    """Verifies POST /api/ranking/cohort returns 400 on path traversal or unsafe characters."""
    client, _ = ranking_api_client
    response = client.post(
        "/api/ranking/cohort",
        json={"generation_id": "../etc/passwd", "profile_id": "profile_a_biophysical"},
    )
    assert response.status_code == 400


def test_post_ranking_cohort_unsupported_profile_422(ranking_api_client):
    """Verifies POST /api/ranking/cohort returns 422 when profile_id is unknown."""
    client, session_factory = ranking_api_client
    gen_id = "gen_api_unsupp"
    _seed_test_cohort(
        session_factory,
        gen_id,
        [{"sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.8, "melting_temperature": 60.0}],
    )

    response = client.post(
        "/api/ranking/cohort",
        json={"generation_id": gen_id, "profile_id": "profile_xyz"},
    )
    assert response.status_code == 422


def test_post_ranking_cohort_mock_quarantine(ranking_api_client):
    """Verifies mock prediction rejection by default and override with allow_mock=True."""
    client, session_factory = ranking_api_client
    gen_id = "gen_api_mock"
    _seed_test_cohort(
        session_factory,
        gen_id,
        [{"sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.8, "melting_temperature": 60.0, "is_mock_sol": True}],
    )

    # 1. Default (allow_mock=False) -> Ineligible
    resp1 = client.post(
        "/api/ranking/cohort",
        json={"generation_id": gen_id, "profile_id": "profile_a_biophysical", "allow_mock": False},
    )
    assert resp1.status_code == 200
    data1 = resp1.json()
    assert data1["eligible_candidates_count"] == 0
    assert data1["ineligible_candidates_count"] == 1
    assert "Mock quarantine" in data1["candidates"][0]["exclusion_reason"]

    # 2. allow_mock=True -> Eligible
    resp2 = client.post(
        "/api/ranking/cohort",
        json={"generation_id": gen_id, "profile_id": "profile_a_biophysical", "allow_mock": True},
    )
    assert resp2.status_code == 200
    data2 = resp2.json()
    assert data2["eligible_candidates_count"] == 1
    assert data2["ineligible_candidates_count"] == 0
    assert data2["candidates"][0]["pareto_rank"] == 1


def test_get_ranking_by_generation_id_latest_read_only(ranking_api_client):
    """
    Verifies GET /api/ranking/{generation_id} returns latest run and does NOT create new runs.
    """
    client, session_factory = ranking_api_client
    gen_id = "gen_api_get_01"
    _seed_test_cohort(
        session_factory,
        gen_id,
        [{"sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.8, "melting_temperature": 60.0}],
    )

    # 1. Post to create initial ranking
    post_resp = client.post(
        "/api/ranking/cohort",
        json={"generation_id": gen_id, "profile_id": "profile_a_biophysical"},
    )
    assert post_resp.status_code == 200
    initial_run_id = post_resp.json()["ranking_run_id"]

    # Check total runs in DB
    with session_scope(session_factory) as session:
        runs_count_before = session.query(RankingRunModel).count()
        assert runs_count_before == 1

    # 2. GET /api/ranking/{generation_id} multiple times
    get_resp1 = client.get(f"/api/ranking/{gen_id}")
    assert get_resp1.status_code == 200
    data1 = get_resp1.json()
    assert data1["ranking_run_id"] == initial_run_id
    assert data1["is_stale"] is False

    get_resp2 = client.get(f"/api/ranking/{gen_id}")
    assert get_resp2.status_code == 200

    # Ensure no new records were created (read-only verification)
    with session_scope(session_factory) as session:
        runs_count_after = session.query(RankingRunModel).count()
        assert runs_count_after == 1


def test_get_ranking_by_generation_id_no_run_404(ranking_api_client):
    """Verifies GET /api/ranking/{generation_id} returns 404 if no ranking run exists."""
    client, session_factory = ranking_api_client
    gen_id = "gen_api_no_run"
    _seed_test_cohort(
        session_factory,
        gen_id,
        [{"sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.8, "melting_temperature": 60.0}],
    )

    resp = client.get(f"/api/ranking/{gen_id}")
    assert resp.status_code == 404
    assert "no ranking run found" in resp.json()["detail"].lower()


def test_get_ranking_by_generation_id_unknown_generation_404(ranking_api_client):
    """Verifies GET /api/ranking/{generation_id} returns 404 for unknown generation."""
    client, _ = ranking_api_client
    resp = client.get("/api/ranking/gen_unknown_abc")
    assert resp.status_code == 404


def test_get_ranking_by_generation_stale_detection(ranking_api_client):
    """
    Verifies that GET /api/ranking/{generation_id} reports is_stale=True
    when newer property predictions are persisted after the ranking run.
    """
    client, session_factory = ranking_api_client
    gen_id = "gen_api_stale"
    seq = "ACDEFGHIKLMNPQRSTVWY"
    past_time = utc_now() - datetime.timedelta(hours=2)
    _seed_test_cohort(
        session_factory,
        gen_id,
        [{"sequence": seq, "solubility": 0.8, "melting_temperature": 60.0, "created_at": past_time}],
    )

    # Execute ranking
    client.post("/api/ranking/cohort", json={"generation_id": gen_id, "profile_id": "profile_a_biophysical"})

    # Check fresh status
    resp_fresh = client.get(f"/api/ranking/{gen_id}")
    assert resp_fresh.json()["is_stale"] is False

    # Simulate updated prediction in future
    future_time = utc_now() + datetime.timedelta(hours=1)
    with session_scope(session_factory) as session:
        cand_id = f"cand_{_make_sha(seq)}"
        pred = PropertyPredictionModel(
            property_prediction_id=f"pp_sol_{uuid.uuid4().hex[:12]}",
            candidate_id=cand_id,
            prediction_type="solubility",
            predictor_name="netsolp-1.0",
            predictor_version="1.0",
            status="predicted",
            raw_score=0.99,
            normalized_score=0.99,
            units="probability",
            is_mock=False,
            created_at=future_time,
        )
        session.add(pred)

    # Check stale status
    resp_stale = client.get(f"/api/ranking/{gen_id}")
    data_stale = resp_stale.json()
    assert data_stale["is_stale"] is True
    assert "Newer property predictions were persisted" in data_stale["stale_reason"]


def test_get_ranking_run_by_id_success_and_404(ranking_api_client):
    """Verifies GET /api/ranking/runs/{ranking_run_id} returns exact run, and 404 if missing."""
    client, session_factory = ranking_api_client
    gen_id = "gen_api_run_by_id"
    _seed_test_cohort(
        session_factory,
        gen_id,
        [{"sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.8, "melting_temperature": 60.0}],
    )

    post_resp = client.post(
        "/api/ranking/cohort",
        json={"generation_id": gen_id, "profile_id": "profile_a_biophysical"},
    )
    run_id = post_resp.json()["ranking_run_id"]

    # 1. Successful lookup
    get_resp = client.get(f"/api/ranking/runs/{run_id}")
    assert get_resp.status_code == 200
    assert get_resp.json()["ranking_run_id"] == run_id

    # 2. Unknown run ID
    get_404 = client.get("/api/ranking/runs/rr_unknown_999")
    assert get_404.status_code == 404


def test_multiple_ranking_runs_preservation_via_api(ranking_api_client):
    """
    Verifies that calling POST /api/ranking/cohort multiple times preserves prior runs
    as immutable historical versions in the database.
    """
    client, session_factory = ranking_api_client
    gen_id = "gen_api_hist"
    _seed_test_cohort(
        session_factory,
        gen_id,
        [{"sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.8, "melting_temperature": 60.0}],
    )

    # First POST
    resp1 = client.post(
        "/api/ranking/cohort",
        json={"generation_id": gen_id, "profile_id": "profile_a_biophysical"},
    )
    run1_id = resp1.json()["ranking_run_id"]

    # Second POST
    resp2 = client.post(
        "/api/ranking/cohort",
        json={"generation_id": gen_id, "profile_id": "profile_a_biophysical"},
    )
    run2_id = resp2.json()["ranking_run_id"]

    assert run1_id != run2_id

    # Verify both runs can be retrieved by their specific IDs
    get1 = client.get(f"/api/ranking/runs/{run1_id}")
    assert get1.status_code == 200
    assert get1.json()["ranking_run_id"] == run1_id

    get2 = client.get(f"/api/ranking/runs/{run2_id}")
    assert get2.status_code == 200
    assert get2.json()["ranking_run_id"] == run2_id

    # Verify latest run endpoint returns the second run
    latest = client.get(f"/api/ranking/{gen_id}")
    assert latest.status_code == 200
    assert latest.json()["ranking_run_id"] == run2_id


def test_api_parameter_forwarding_explicit_true(ranking_api_client):
    """Verifies that an explicit true for require_complete_provenance reaches service and rejects incomplete."""
    client, session_factory = ranking_api_client
    gen_id = "gen_fwd_true"
    # Seed with incomplete provenance (missing model_variant in sol_prov)
    _seed_test_cohort(
        session_factory,
        gen_id,
        [
            {
                "sequence": "ACDEFGHIKLMNPQRSTVWY",
                "solubility": 0.85,
                "melting_temperature": 65.0,
                "sol_prov": {"predictor_name": "netsolp-1.0", "predictor_version": "1.0"},  # incomplete
            }
        ],
    )

    resp = client.post(
        "/api/ranking/cohort",
        json={
            "generation_id": gen_id,
            "profile_id": "profile_a_biophysical",
            "require_complete_provenance": True,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["require_complete_provenance"] is True
    assert data["eligible_candidates_count"] == 0
    assert data["ineligible_candidates_count"] == 1
    assert "missing mandatory fields" in data["candidates"][0]["exclusion_reason"]


def test_api_parameter_forwarding_explicit_false(ranking_api_client):
    """Verifies that an explicit false for require_complete_provenance reaches service and accepts incomplete."""
    client, session_factory = ranking_api_client
    gen_id = "gen_fwd_false"
    # Seed with incomplete provenance
    _seed_test_cohort(
        session_factory,
        gen_id,
        [
            {
                "sequence": "ACDEFGHIKLMNPQRSTVWY",
                "solubility": 0.85,
                "melting_temperature": 65.0,
                "sol_prov": {"predictor_name": "netsolp-1.0", "predictor_version": "1.0"},  # incomplete
            }
        ],
    )

    resp = client.post(
        "/api/ranking/cohort",
        json={
            "generation_id": gen_id,
            "profile_id": "profile_a_biophysical",
            "require_complete_provenance": False,
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["require_complete_provenance"] is False
    assert data["eligible_candidates_count"] == 1
    assert data["candidates"][0]["eligibility_status"] == "eligible"


def test_api_parameter_forwarding_default_strict(ranking_api_client):
    """Verifies that the default API request (omitting require_complete_provenance) enforces strict provenance."""
    client, session_factory = ranking_api_client
    gen_id = "gen_fwd_default"
    _seed_test_cohort(
        session_factory,
        gen_id,
        [
            {
                "sequence": "ACDEFGHIKLMNPQRSTVWY",
                "solubility": 0.85,
                "melting_temperature": 65.0,
                "sol_prov": {"predictor_name": "netsolp-1.0"},  # incomplete
            }
        ],
    )

    resp = client.post(
        "/api/ranking/cohort",
        json={"generation_id": gen_id, "profile_id": "profile_a_biophysical"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["require_complete_provenance"] is True
    assert data["eligible_candidates_count"] == 0
    assert data["ineligible_candidates_count"] == 1


def test_persisted_ranking_snapshot_reflects_effective_policy(ranking_api_client):
    """Verifies that persisted database run record preserves the effective policy in execution_metadata."""
    client, session_factory = ranking_api_client
    gen_id = "gen_fwd_persisted"
    _seed_test_cohort(
        session_factory,
        gen_id,
        [{"sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.85, "melting_temperature": 65.0}],
    )

    # Post with explicit false
    resp_false = client.post(
        "/api/ranking/cohort",
        json={"generation_id": gen_id, "require_complete_provenance": False},
    )
    run_id_false = resp_false.json()["ranking_run_id"]

    # Post with explicit true (default)
    resp_true = client.post(
        "/api/ranking/cohort",
        json={"generation_id": gen_id, "require_complete_provenance": True},
    )
    run_id_true = resp_true.json()["ranking_run_id"]

    with session_scope(session_factory) as session:
        run_false = session.query(RankingRunModel).filter_by(ranking_run_id=run_id_false).first()
        run_true = session.query(RankingRunModel).filter_by(ranking_run_id=run_id_true).first()

        assert run_false.execution_metadata["require_complete_provenance"] is False
        assert run_true.execution_metadata["require_complete_provenance"] is True

    # Check via GET endpoint
    get_false = client.get(f"/api/ranking/runs/{run_id_false}")
    assert get_false.json()["require_complete_provenance"] is False

    get_true = client.get(f"/api/ranking/runs/{run_id_true}")
    assert get_true.json()["require_complete_provenance"] is True


def test_post_ranking_cohort_status_synchronization_api(ranking_api_client):
    """
    Verifies that POST /api/ranking/cohort returns the synchronized status
    matching the persisted ranking run and subsequent GET endpoints:
    1. Returns 'no_eligible_candidates' when all candidates are ineligible.
    2. Persisted run record stores 'no_eligible_candidates'.
    3. GET /api/ranking/{generation_id} returns 'no_eligible_candidates'.
    4. GET /api/ranking/runs/{run_id} returns 'no_eligible_candidates'.
    5. Returns 'completed' when eligible candidates exist.
    """
    client, session_factory = ranking_api_client
    gen_id = "gen_api_status_sync_01"
    _seed_test_cohort(
        session_factory,
        gen_id,
        [
            {
                "sequence": "ACDEFGHIKLMNPQRSTVWY",
                "solubility": 0.85,
                "melting_temperature": 65.0,
                "is_mock_sol": True,
            }
        ],
    )

    # 1. POST ranking with allow_mock=False -> candidate is quarantined
    post_resp = client.post(
        "/api/ranking/cohort",
        json={
            "generation_id": gen_id,
            "profile_id": "profile_a_biophysical",
            "allow_mock": False,
        },
    )
    assert post_resp.status_code == 200
    post_data = post_resp.json()
    run_id = post_data["ranking_run_id"]

    # Verify POST response reports 'no_eligible_candidates'
    assert post_data["status"] == "no_eligible_candidates"
    assert post_data["eligible_candidates_count"] == 0
    assert post_data["ineligible_candidates_count"] == 1
    assert post_data["total_fronts"] == 0

    # Verify persisted database row stores 'no_eligible_candidates'
    with session_scope(session_factory) as session:
        run_row = session.query(RankingRunModel).filter_by(ranking_run_id=run_id).first()
        assert run_row is not None
        assert run_row.status == "no_eligible_candidates"

    # Verify GET by generation reports 'no_eligible_candidates'
    get_gen_resp = client.get(f"/api/ranking/{gen_id}")
    assert get_gen_resp.status_code == 200
    get_gen_data = get_gen_resp.json()
    assert get_gen_data["ranking_run_id"] == run_id
    assert get_gen_data["status"] == "no_eligible_candidates"

    # Verify GET by run ID reports 'no_eligible_candidates'
    get_run_resp = client.get(f"/api/ranking/runs/{run_id}")
    assert get_run_resp.status_code == 200
    assert get_run_resp.json()["status"] == "no_eligible_candidates"

    # 2. POST ranking with allow_mock=True -> candidate is eligible
    post_ok = client.post(
        "/api/ranking/cohort",
        json={
            "generation_id": gen_id,
            "profile_id": "profile_a_biophysical",
            "allow_mock": True,
        },
    )
    assert post_ok.status_code == 200
    post_ok_data = post_ok.json()
    assert post_ok_data["status"] == "completed"
    assert post_ok_data["eligible_candidates_count"] == 1

    # Verify GET reflects 'completed'
    get_ok = client.get(f"/api/ranking/{gen_id}")
    assert get_ok.json()["status"] == "completed"


def _seed_ranking_run_record(
    session_factory,
    generation_id: str,
    ranking_run_id: str,
    profile_id: str = "profile_b_structural",
    profile_name: str = "ESMFold pLDDT + TM-score to Target",
    created_at: Optional[datetime.datetime] = None,
    cohort_fingerprint: Optional[str] = "fp_structural_test_123",
    status: str = "completed",
    total_candidates: int = 1,
    eligible_candidates: int = 1,
    candidates: Optional[List[Dict[str, Any]]] = None,
):
    """Directly persists a RankingRunModel and associated CandidateRankingResultModel records."""
    with session_scope(session_factory) as session:
        run = RankingRunModel(
            ranking_run_id=ranking_run_id,
            generation_id=generation_id,
            profile_id=profile_id,
            profile_name=profile_name,
            algorithm_version="deb_fast_non_dominated_sort_v1",
            cohort_fingerprint=cohort_fingerprint,
            status=status,
            total_candidates=total_candidates,
            unique_sequences=total_candidates,
            eligible_candidates=eligible_candidates,
            ineligible_candidates=total_candidates - eligible_candidates,
            total_fronts=1 if eligible_candidates > 0 else 0,
            front_counts={"1": eligible_candidates} if eligible_candidates > 0 else {},
            allow_mock=False,
            created_at=created_at or utc_now(),
        )
        session.add(run)

        if candidates:
            for i, c in enumerate(candidates):
                seq = c.get("sequence", "ACDEFGHIKLMNPQRSTVWY")
                seq_sha = hashlib.sha256(seq.encode("utf-8")).hexdigest()
                cid = c.get("candidate_id", f"cand_{seq_sha}")
                raw_obj = c.get(
                    "raw_objectives",
                    {"mean_plddt": 85.0, "fixed_alignment_tm_score": 0.82}
                    if "structural" in profile_id
                    else {"solubility": 0.85, "melting_temperature": 65.0},
                )
                sol_score = raw_obj.get("solubility")
                tm_score = raw_obj.get("melting_temperature")
                res = CandidateRankingResultModel(
                    ranking_result_id=f"cr_{ranking_run_id}_{i}",
                    ranking_run_id=ranking_run_id,
                    generation_id=generation_id,
                    candidate_id=cid,
                    sequence_sha256=seq_sha,
                    sequence_length=len(seq),
                    pareto_rank=1,
                    pareto_status="pareto_optimal",
                    eligibility_status="eligible",
                    solubility_score=sol_score,
                    melting_temperature_score=tm_score,
                    raw_objectives=raw_obj,
                    missing_objectives=[],
                    occurrence_count=1,
                    is_mock=False,
                )
                session.add(res)


def test_get_ranking_explicit_profile_a(ranking_api_client):
    """
    Verifies that GET /api/ranking/{generation_id}?profile_id=profile_a_biophysical
    returns HTTP 200 with the latest Profile A ranking run.
    """
    client, session_factory = ranking_api_client
    gen_id = "gen_prof_a_explicit_01"
    _seed_test_cohort(
        session_factory,
        gen_id,
        [
            {
                "sequence": "ACDEFGHIKLMNPQRSTVWY",
                "solubility": 0.85,
                "melting_temperature": 65.0,
            }
        ],
    )

    post_resp = client.post(
        "/api/ranking/cohort",
        json={"generation_id": gen_id, "profile_id": "profile_a_biophysical"},
    )
    assert post_resp.status_code == 200
    expected_run_id = post_resp.json()["ranking_run_id"]

    get_resp = client.get(f"/api/ranking/{gen_id}?profile_id=profile_a_biophysical")
    assert get_resp.status_code == 200
    data = get_resp.json()
    assert data["ranking_run_id"] == expected_run_id
    assert data["profile_id"] == "profile_a_biophysical"
    assert data["profile_name"] == BIOPHYSICAL_PROFILE_A.name
    assert data["status"] == "completed"
    assert data["eligible_candidates_count"] == 1


def test_get_ranking_explicit_profile_b_isolated(ranking_api_client):
    """
    Verifies that GET /api/ranking/{generation_id}?profile_id=profile_b_structural
    returns HTTP 200 with the seeded Profile B ranking run in an isolated test environment.
    """
    client, session_factory = ranking_api_client
    gen_id = "gen_prof_b_explicit_01"
    cand_seq = "ACDEFGHIKLMNPQRSTVWY"
    _seed_test_cohort(session_factory, gen_id, [{"sequence": cand_seq}])

    run_id_b = "rr_struct_b_explicit_01"
    _seed_ranking_run_record(
        session_factory,
        generation_id=gen_id,
        ranking_run_id=run_id_b,
        profile_id="profile_b_structural",
        profile_name=STRUCTURAL_PROFILE_B.name,
        created_at=utc_now(),
        candidates=[{"sequence": cand_seq}],
    )

    get_resp = client.get(f"/api/ranking/{gen_id}?profile_id=profile_b_structural")
    assert get_resp.status_code == 200
    data = get_resp.json()
    assert data["ranking_run_id"] == run_id_b
    assert data["profile_id"] == "profile_b_structural"
    assert data["profile_name"] == STRUCTURAL_PROFILE_B.name
    assert data["eligible_candidates_count"] == 1


def test_get_ranking_cross_profile_isolation(ranking_api_client):
    """
    Verifies strict cross-profile isolation:
    When a generation has both Profile A and Profile B runs:
    - GET with ?profile_id=profile_a_biophysical returns only the Profile A run (even if older).
    - GET with ?profile_id=profile_b_structural returns only the Profile B run (even if newer).
    - Cross-profile leakage is completely prevented.
    """
    client, session_factory = ranking_api_client
    gen_id = "gen_cross_isolation_01"
    cand_seq = "ACDEFGHIKLMNPQRSTVWY"
    _seed_test_cohort(
        session_factory,
        gen_id,
        [{"sequence": cand_seq, "solubility": 0.88, "melting_temperature": 70.0}],
    )

    t_base = utc_now()
    t_prof_a = t_base - datetime.timedelta(minutes=10)
    t_prof_b = t_base

    run_id_a = "rr_cross_prof_a_older"
    _seed_ranking_run_record(
        session_factory,
        generation_id=gen_id,
        ranking_run_id=run_id_a,
        profile_id="profile_a_biophysical",
        profile_name=BIOPHYSICAL_PROFILE_A.name,
        created_at=t_prof_a,
        candidates=[{"sequence": cand_seq}],
    )

    run_id_b = "rr_cross_prof_b_newer"
    _seed_ranking_run_record(
        session_factory,
        generation_id=gen_id,
        ranking_run_id=run_id_b,
        profile_id="profile_b_structural",
        profile_name=STRUCTURAL_PROFILE_B.name,
        created_at=t_prof_b,
        candidates=[{"sequence": cand_seq}],
    )

    # 1. Explicit Profile A retrieval returns Run A (older) and NOT Run B (newer)
    resp_a = client.get(f"/api/ranking/{gen_id}?profile_id=profile_a_biophysical")
    assert resp_a.status_code == 200
    data_a = resp_a.json()
    assert data_a["ranking_run_id"] == run_id_a
    assert data_a["profile_id"] == "profile_a_biophysical"

    # 2. Explicit Profile B retrieval returns Run B (newer) and NOT Run A
    resp_b = client.get(f"/api/ranking/{gen_id}?profile_id=profile_b_structural")
    assert resp_b.status_code == 200
    data_b = resp_b.json()
    assert data_b["ranking_run_id"] == run_id_b
    assert data_b["profile_id"] == "profile_b_structural"


def test_get_ranking_missing_profile_404(ranking_api_client):
    """
    Verifies that querying a profile that has no ranking runs for an existing generation
    returns HTTP 404 with a specific, informative error detail mentioning the requested profile.
    """
    client, session_factory = ranking_api_client
    gen_id = "gen_missing_prof_01"
    cand_seq = "ACDEFGHIKLMNPQRSTVWY"
    _seed_test_cohort(
        session_factory,
        gen_id,
        [{"sequence": cand_seq, "solubility": 0.88, "melting_temperature": 70.0}],
    )

    # Seed only Profile A run
    run_id_a = "rr_missing_check_a"
    _seed_ranking_run_record(
        session_factory,
        generation_id=gen_id,
        ranking_run_id=run_id_a,
        profile_id="profile_a_biophysical",
        profile_name=BIOPHYSICAL_PROFILE_A.name,
        candidates=[{"sequence": cand_seq}],
    )

    # Query for Profile B (which has never been executed for this generation)
    resp = client.get(f"/api/ranking/{gen_id}?profile_id=profile_b_structural")
    assert resp.status_code == 404
    detail = resp.json()["detail"]
    assert "profile_b_structural" in detail
    assert "No ranking run found for generation" in detail
    assert gen_id in detail


def test_get_ranking_unsupported_profile_422(ranking_api_client):
    """
    Verifies that querying with an unrecognized / unsupported profile_id
    returns HTTP 422 Unprocessable Entity with allowed profile names.
    """
    client, session_factory = ranking_api_client
    gen_id = "gen_unsupported_prof_01"
    _seed_test_cohort(session_factory, gen_id, [{"sequence": "ACDEFGHIKLMNPQRSTVWY"}])

    resp = client.get(f"/api/ranking/{gen_id}?profile_id=profile_unknown_quantum")
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert "Unsupported objective profile 'profile_unknown_quantum'" in detail
    assert "profile_a_biophysical" in detail


def test_get_ranking_empty_or_whitespace_profile_422(ranking_api_client):
    """
    Verifies that querying with an empty or whitespace-only profile_id returns HTTP 422.
    """
    client, session_factory = ranking_api_client
    gen_id = "gen_empty_prof_01"
    _seed_test_cohort(session_factory, gen_id, [{"sequence": "ACDEFGHIKLMNPQRSTVWY"}])

    # Empty string query param
    resp_empty = client.get(f"/api/ranking/{gen_id}?profile_id=")
    assert resp_empty.status_code == 422
    assert "Unsupported objective profile ''" in resp_empty.json()["detail"]
    assert "profile_a_biophysical" in resp_empty.json()["detail"]

    # Whitespace-only query param
    resp_ws = client.get(f"/api/ranking/{gen_id}?profile_id=%20%20%20")
    assert resp_ws.status_code == 422
    assert "Unsupported objective profile '   '" in resp_ws.json()["detail"]
    assert "profile_a_biophysical" in resp_ws.json()["detail"]


def test_get_ranking_omitted_profile_preserves_latest(ranking_api_client):
    """
    Verifies backward compatibility:
    When profile_id is omitted from GET /api/ranking/{generation_id},
    the globally latest ranking run is returned regardless of profile.
    """
    client, session_factory = ranking_api_client
    gen_id = "gen_omitted_latest_01"
    cand_seq = "ACDEFGHIKLMNPQRSTVWY"
    _seed_test_cohort(
        session_factory,
        gen_id,
        [{"sequence": cand_seq, "solubility": 0.88, "melting_temperature": 70.0}],
    )

    t_base = utc_now()
    t_older = t_base - datetime.timedelta(minutes=10)
    t_newer = t_base

    run_a = "rr_omitted_prof_a_older"
    _seed_ranking_run_record(
        session_factory,
        generation_id=gen_id,
        ranking_run_id=run_a,
        profile_id="profile_a_biophysical",
        profile_name=BIOPHYSICAL_PROFILE_A.name,
        created_at=t_older,
        candidates=[{"sequence": cand_seq}],
    )

    run_b = "rr_omitted_prof_b_newer"
    _seed_ranking_run_record(
        session_factory,
        generation_id=gen_id,
        ranking_run_id=run_b,
        profile_id="profile_b_structural",
        profile_name=STRUCTURAL_PROFILE_B.name,
        created_at=t_newer,
        candidates=[{"sequence": cand_seq}],
    )

    # Omitted profile_id returns run_b (the latest)
    resp = client.get(f"/api/ranking/{gen_id}")
    assert resp.status_code == 200
    assert resp.json()["ranking_run_id"] == run_b
    assert resp.json()["profile_id"] == "profile_b_structural"

    # Now add an even newer Profile A run
    t_newest = t_base + datetime.timedelta(minutes=10)
    run_a_new = "rr_omitted_prof_a_newest"
    _seed_ranking_run_record(
        session_factory,
        generation_id=gen_id,
        ranking_run_id=run_a_new,
        profile_id="profile_a_biophysical",
        profile_name=BIOPHYSICAL_PROFILE_A.name,
        created_at=t_newest,
        candidates=[{"sequence": cand_seq}],
    )

    # Omitted profile_id now returns run_a_new
    resp2 = client.get(f"/api/ranking/{gen_id}")
    assert resp2.status_code == 200
    assert resp2.json()["ranking_run_id"] == run_a_new
    assert resp2.json()["profile_id"] == "profile_a_biophysical"


def test_get_ranking_timestamp_tie_breaker_deterministic(ranking_api_client):
    """
    Verifies that when multiple runs share the exact same created_at timestamp,
    the repository and API resolve ties deterministically using ranking_run_id DESC.
    """
    client, session_factory = ranking_api_client
    gen_id = "gen_tie_breaker_01"
    cand_seq = "ACDEFGHIKLMNPQRSTVWY"
    _seed_test_cohort(session_factory, gen_id, [{"sequence": cand_seq}])

    t_tie = utc_now()
    # Insert in order rr_tie_001 then rr_tie_002
    _seed_ranking_run_record(
        session_factory,
        generation_id=gen_id,
        ranking_run_id="rr_tie_001",
        profile_id="profile_b_structural",
        created_at=t_tie,
        candidates=[{"sequence": cand_seq}],
    )
    _seed_ranking_run_record(
        session_factory,
        generation_id=gen_id,
        ranking_run_id="rr_tie_002",
        profile_id="profile_b_structural",
        created_at=t_tie,
        candidates=[{"sequence": cand_seq}],
    )

    # ranking_run_id DESC orders "rr_tie_002" > "rr_tie_001"
    resp = client.get(f"/api/ranking/{gen_id}?profile_id=profile_b_structural")
    assert resp.status_code == 200
    assert resp.json()["ranking_run_id"] == "rr_tie_002"

    # Repeated queries remain 100% deterministic
    for _ in range(3):
        assert (
            client.get(f"/api/ranking/{gen_id}?profile_id=profile_b_structural").json()["ranking_run_id"]
            == "rr_tie_002"
        )


def test_get_ranking_run_id_retrieval_unchanged(ranking_api_client):
    """
    Verifies that historical run retrieval by ID (GET /api/ranking/runs/{ranking_run_id})
    remains completely invariant to profile filtering, correctly retrieving each run
    with its respective profile_id, profile_name, and candidate results.
    """
    client, session_factory = ranking_api_client
    gen_id = "gen_run_id_unchanged_01"
    cand_seq = "ACDEFGHIKLMNPQRSTVWY"
    _seed_test_cohort(session_factory, gen_id, [{"sequence": cand_seq}])

    run_a = "rr_hist_prof_a_01"
    _seed_ranking_run_record(
        session_factory,
        generation_id=gen_id,
        ranking_run_id=run_a,
        profile_id="profile_a_biophysical",
        profile_name=BIOPHYSICAL_PROFILE_A.name,
        candidates=[{"sequence": cand_seq}],
    )

    run_b = "rr_hist_prof_b_01"
    _seed_ranking_run_record(
        session_factory,
        generation_id=gen_id,
        ranking_run_id=run_b,
        profile_id="profile_b_structural",
        profile_name=STRUCTURAL_PROFILE_B.name,
        candidates=[{"sequence": cand_seq}],
    )

    resp_a = client.get(f"/api/ranking/runs/{run_a}")
    assert resp_a.status_code == 200
    data_a = resp_a.json()
    assert data_a["ranking_run_id"] == run_a
    assert data_a["profile_id"] == "profile_a_biophysical"
    assert data_a["profile_name"] == BIOPHYSICAL_PROFILE_A.name

    resp_b = client.get(f"/api/ranking/runs/{run_b}")
    assert resp_b.status_code == 200
    data_b = resp_b.json()
    assert data_b["ranking_run_id"] == run_b
    assert data_b["profile_id"] == "profile_b_structural"
    assert data_b["profile_name"] == STRUCTURAL_PROFILE_B.name


def test_profile_staleness_independence(ranking_api_client):
    """
    Verifies that staleness evaluation is strictly profile-independent:
    1. Biophysical property updates trigger staleness for Profile A runs,
       but do NOT trigger staleness for Profile B runs.
    2. Structural evidence updates trigger staleness for Profile B runs,
       while Profile A runs evaluate staleness strictly under biophysical rules.
    """
    from unittest.mock import patch

    client, session_factory = ranking_api_client
    gen_id = "gen_staleness_indep_01"
    cand_seq = "ACDEFGHIKLMNPQRSTVWY"
    seq_sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    cid = f"cand_{seq_sha}"

    t_base = utc_now()

    _seed_test_cohort(
        session_factory,
        gen_id,
        [
            {
                "sequence": cand_seq,
                "solubility": 0.80,
                "melting_temperature": 60.0,
            }
        ],
    )

    # 1. Post initial Profile A ranking run via API
    post_a = client.post(
        "/api/ranking/cohort",
        json={"generation_id": gen_id, "profile_id": "profile_a_biophysical"},
    )
    assert post_a.status_code == 200
    run_a = post_a.json()["ranking_run_id"]

    with session_scope(session_factory) as session:
        run_a_model = session.query(RankingRunModel).filter_by(ranking_run_id=run_a).first()
        t_base = run_a_model.created_at

    # 2. Seed Profile B run with known fingerprint at same baseline timestamp
    fp_b = "fp_structural_indep_test"
    run_b = "rr_stale_indep_prof_b"
    _seed_ranking_run_record(
        session_factory,
        generation_id=gen_id,
        ranking_run_id=run_b,
        profile_id="profile_b_structural",
        profile_name=STRUCTURAL_PROFILE_B.name,
        created_at=t_base,
        cohort_fingerprint=fp_b,
        candidates=[{"sequence": cand_seq, "candidate_id": cid}],
    )

    # Mock structural extractor and fingerprint reconstruction so Profile B structural evidence matches
    with patch(
        "backend.services.structural_metric_extractor.structural_metric_extractor.extract_for_generation",
        return_value={},
    ), patch(
        "backend.services.ranking_service.RankingService.compute_structural_cohort_fingerprint",
        return_value=fp_b,
    ):
        # Initial check: Profile A is current, Profile B is current
        get_a_init = client.get(f"/api/ranking/{gen_id}?profile_id=profile_a_biophysical")
        assert get_a_init.status_code == 200
        assert get_a_init.json()["is_stale"] is False
        assert get_a_init.json()["staleness_status"] == "current"

        get_b_init = client.get(f"/api/ranking/{gen_id}?profile_id=profile_b_structural")
        assert get_b_init.status_code == 200
        assert get_b_init.json()["is_stale"] is False
        assert get_b_init.json()["staleness_status"] == "current"

        # Now mutate biophysical property predictions: add a newer prediction after t_base
        with session_scope(session_factory) as session:
            newer_prop = PropertyPredictionModel(
                property_prediction_id=f"pp_sol_{uuid.uuid4().hex[:12]}",
                candidate_id=cid,
                prediction_type="solubility",
                predictor_name="netsolp-1.0",
                predictor_version="1.0",
                status="predicted",
                raw_score=0.95,
                normalized_score=0.95,
                units="probability",
                is_mock=False,
                execution_metadata={"predictor_name": "netsolp-1.0"},
                created_at=t_base + datetime.timedelta(minutes=5),
            )
            session.add(newer_prop)

        # Profile A must now be detected as STALE
        get_a_stale = client.get(f"/api/ranking/{gen_id}?profile_id=profile_a_biophysical")
        assert get_a_stale.status_code == 200
        assert get_a_stale.json()["is_stale"] is True
        assert get_a_stale.json()["staleness_status"] == "stale"
        assert "property" in get_a_stale.json()["stale_reason"].lower()

        # Profile B must remain CURRENT (unaffected by biophysical property modifications)
        get_b_still_current = client.get(f"/api/ranking/{gen_id}?profile_id=profile_b_structural")
        assert get_b_still_current.status_code == 200
        assert get_b_still_current.json()["is_stale"] is False
        assert get_b_still_current.json()["staleness_status"] == "current"

        # Now add a newer structure prediction after t_base
        with session_scope(session_factory) as session:
            newer_struct = StructurePredictionModel(
                prediction_id=f"sp_{uuid.uuid4().hex[:12]}",
                candidate_id=cid,
                predictor_name="esmfold",
                predictor_version="1.0",
                output_structure_path="/dummy/path.pdb",
                output_structure_format="pdb",
                status="completed",
                mean_plddt=89.5,
                created_at=t_base + datetime.timedelta(minutes=15),
            )
            session.add(newer_struct)

        # Profile B must now be detected as STALE due to newer structural prediction
        get_b_now_stale = client.get(f"/api/ranking/{gen_id}?profile_id=profile_b_structural")
        assert get_b_now_stale.status_code == 200
        assert get_b_now_stale.json()["is_stale"] is True
        assert get_b_now_stale.json()["staleness_status"] == "stale"
        assert "structure predictions were persisted" in get_b_now_stale.json()["stale_reason"]


