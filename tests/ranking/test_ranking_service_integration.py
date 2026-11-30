"""
Integration tests for RankingService database persistence, cohort loading,
stale status detection, and historical run preservation.
"""

import datetime
import hashlib
import uuid
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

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
from backend.persistence.repositories.ranking_repo import RankingRepository
from backend.persistence.session import configure_sqlite_engine, session_scope
from backend.schemas.candidate import CandidateRecord, ModelProvenanceRecord
from backend.schemas.generation import BaselineGenerationResponse
from backend.services.generation_service import generation_service
from backend.services.property_service import property_service
from backend.services.ranking_service import ranking_service


def _make_sha(seq: str) -> str:
    return hashlib.sha256(seq.strip().upper().encode("utf-8")).hexdigest()


@pytest.fixture
def service_db_setup():
    """Sets up an isolated in-memory SQLite database wired to all services."""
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

    yield session_factory

    generation_service.clear()
    generation_service.set_session_factory(None)
    property_service.clear()
    property_service.set_session_factory(None)
    ranking_service.set_session_factory(None)
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _seed_generation_with_predictions(
    session_factory,
    generation_id: str,
    candidates_data: list[dict],
):
    """
    Seeds a generation, candidates, and their property predictions directly in DB.
    Also registers generation in generation_service.
    """
    candidate_records = []
    seen_cids = set()
    with session_scope(session_factory) as session:
        gen = GenerationModel(
            generation_id=generation_id,
            prompt_source="1l2y_A",
            status="completed",
            total_candidates=len(candidates_data),
        )
        session.add(gen)

        for cdata in candidates_data:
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

            # Solubility prediction
            if cdata.get("solubility") is not None or cdata.get("sol_status") in ("failed", "skipped"):
                sol_pred = PropertyPredictionModel(
                    property_prediction_id=f"pp_sol_{uuid.uuid4().hex[:12]}",
                    candidate_id=cid,
                    prediction_type="solubility",
                    predictor_name="netsolp-1.0",
                    predictor_version="1.0",
                    status=cdata.get("sol_status", "predicted"),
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

            # Melting temperature prediction
            if cdata.get("melting_temperature") is not None or cdata.get("tm_status") in ("failed", "skipped"):
                tm_pred = PropertyPredictionModel(
                    property_prediction_id=f"pp_tm_{uuid.uuid4().hex[:12]}",
                    candidate_id=cid,
                    prediction_type="thermostability",
                    predictor_name="TmProt",
                    predictor_version="1.0",
                    status=cdata.get("tm_status", "predicted"),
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
# Tests
# =============================================================================

def test_service_rank_and_persist_generation_success(service_db_setup):
    """
    Tests end-to-end execution of rank_and_persist_generation:
    3 distinct candidates, two Pareto-optimal (Front 1), one dominated (Front 2).
    Verifies persisted database records match in-memory response.
    """
    seq1 = "ACDEFGHIKLMNPQRSTVWY"  # high sol, high tm
    seq2 = "CDEFGHIKLMNPQRSTVWYA"  # higher sol, lower tm
    seq3 = "DEFGHIKLMNPQRSTVWYAC"  # low sol, low tm (dominated)

    cands_data = [
        {"sequence": seq1, "solubility": 0.85, "melting_temperature": 65.0},
        {"sequence": seq2, "solubility": 0.92, "melting_temperature": 55.0},
        {"sequence": seq3, "solubility": 0.70, "melting_temperature": 50.0},
    ]
    _seed_generation_with_predictions(service_db_setup, "gen_succ_01", cands_data)

    resp = ranking_service.rank_and_persist_generation(
        generation_id="gen_succ_01",
        profile_id="profile_a_biophysical",
        allow_mock=False,
    )

    assert resp.ranking_run_id.startswith("rr_")
    assert resp.generation_id == "gen_succ_01"
    assert resp.profile_id == "profile_a_biophysical"
    assert resp.total_input_candidates == 3
    assert resp.unique_sequences_count == 3
    assert resp.eligible_candidates_count == 3
    assert resp.ineligible_candidates_count == 0
    assert resp.total_fronts == 2
    assert resp.front_counts == {1: 2, 2: 1}

    # Verify candidate ranks
    cands_by_sha = {c.sequence_sha256: c for c in resp.candidates}
    assert cands_by_sha[_make_sha(seq1)].pareto_rank == 1
    assert cands_by_sha[_make_sha(seq1)].pareto_status == "pareto_optimal"
    assert cands_by_sha[_make_sha(seq2)].pareto_rank == 1
    assert cands_by_sha[_make_sha(seq2)].pareto_status == "pareto_optimal"
    assert cands_by_sha[_make_sha(seq3)].pareto_rank == 2
    assert cands_by_sha[_make_sha(seq3)].pareto_status == "dominated"

    # Verify database persistence
    with session_scope(service_db_setup) as session:
        repo = RankingRepository(session)
        run_model = repo.get_run_by_id(resp.ranking_run_id)
        assert run_model is not None
        assert run_model.total_candidates == 3
        assert run_model.eligible_candidates == 3
        assert run_model.total_fronts == 2
        assert run_model.status == "completed"

        results = repo.get_results_for_run(resp.ranking_run_id)
        assert len(results) == 3
        res_by_sha = {r.sequence_sha256: r for r in results}
        assert res_by_sha[_make_sha(seq1)].pareto_rank == 1
        assert res_by_sha[_make_sha(seq3)].pareto_rank == 2


def test_service_rank_and_persist_duplicate_coalescence(service_db_setup):
    """
    Tests coalescing of duplicate occurrences across models in persistence:
    Same sequence produced twice.
    """
    seq = "ACDEFGHIKLMNPQRSTVWY"
    cands_data = [
        {"sequence": seq, "solubility": 0.85, "melting_temperature": 65.0, "generator": "proteinmpnn"},
        {"sequence": seq, "solubility": 0.85, "melting_temperature": 65.0, "generator": "esmif1"},
    ]
    _seed_generation_with_predictions(service_db_setup, "gen_dups_01", cands_data)

    resp = ranking_service.rank_and_persist_generation(
        generation_id="gen_dups_01",
        profile_id="profile_a_biophysical",
        allow_mock=False,
    )

    assert resp.total_input_candidates == 2
    assert resp.unique_sequences_count == 1
    assert resp.eligible_candidates_count == 1
    assert len(resp.candidates) == 1
    rep = resp.candidates[0]
    assert rep.is_duplicate is True
    assert rep.occurrence_count == 2
    assert set(rep.source_models) == {"proteinmpnn", "esmif1"}

    # Verify persisted candidate result
    with session_scope(service_db_setup) as session:
        repo = RankingRepository(session)
        results = repo.get_results_for_run(resp.ranking_run_id)
        assert len(results) == 1
        assert results[0].is_duplicate is True
        assert results[0].occurrence_count == 2
        assert set(results[0].source_models) == {"proteinmpnn", "esmif1"}


def test_service_rank_generation_missing_generation_404(service_db_setup):
    """Verifies 404 HTTPException when generation does not exist."""
    with pytest.raises(HTTPException) as exc_info:
        ranking_service.rank_and_persist_generation("gen_non_existent")
    assert exc_info.value.status_code == 404


def test_service_rank_generation_unsupported_profile_422(service_db_setup):
    """Verifies 422 HTTPException when profile is unsupported."""
    seq = "ACDEFGHIKLMNPQRSTVWY"
    cands_data = [{"sequence": seq, "solubility": 0.85, "melting_temperature": 65.0}]
    _seed_generation_with_predictions(service_db_setup, "gen_unsupp_01", cands_data)

    with pytest.raises(HTTPException) as exc_info:
        ranking_service.rank_and_persist_generation(
            generation_id="gen_unsupp_01",
            profile_id="profile_x_unknown",
        )
    assert exc_info.value.status_code == 422


def test_service_mock_prediction_quarantine(service_db_setup):
    """
    Verifies that mock predictions are quarantined as ineligible by default (allow_mock=False),
    but permitted when allow_mock=True.
    """
    seq = "ACDEFGHIKLMNPQRSTVWY"
    cands_data = [
        {
            "sequence": seq,
            "solubility": 0.85,
            "melting_temperature": 65.0,
            "is_mock_sol": True,  # NetSolP was a mock
        }
    ]
    _seed_generation_with_predictions(service_db_setup, "gen_mock_01", cands_data)

    # 1. allow_mock = False -> candidate is ineligible
    resp_no_mock = ranking_service.rank_and_persist_generation(
        generation_id="gen_mock_01",
        profile_id="profile_a_biophysical",
        allow_mock=False,
    )
    assert resp_no_mock.eligible_candidates_count == 0
    assert resp_no_mock.ineligible_candidates_count == 1
    cand_no_mock = resp_no_mock.candidates[0]
    assert cand_no_mock.eligibility_status == "ineligible"
    assert cand_no_mock.pareto_rank is None
    assert "Mock quarantine" in (cand_no_mock.exclusion_reason or "")

    # 2. allow_mock = True -> candidate is eligible
    resp_with_mock = ranking_service.rank_and_persist_generation(
        generation_id="gen_mock_01",
        profile_id="profile_a_biophysical",
        allow_mock=True,
    )
    assert resp_with_mock.eligible_candidates_count == 1
    assert resp_with_mock.ineligible_candidates_count == 0
    cand_with_mock = resp_with_mock.candidates[0]
    assert cand_with_mock.eligibility_status == "eligible"
    assert cand_with_mock.pareto_rank == 1


def test_service_stale_detection(service_db_setup):
    """
    Verifies that get_latest_ranking_for_generation flags is_stale=True
    when newer property predictions are added after the ranking run was created.
    """
    seq = "ACDEFGHIKLMNPQRSTVWY"
    sha = _make_sha(seq)
    cid = f"cand_{sha}"

    past_time = utc_now() - datetime.timedelta(hours=2)
    cands_data = [
        {
            "sequence": seq,
            "solubility": 0.80,
            "melting_temperature": 60.0,
            "created_at": past_time,
        }
    ]
    _seed_generation_with_predictions(service_db_setup, "gen_stale_01", cands_data)

    # Execute initial ranking
    ranking_service.rank_and_persist_generation(
        generation_id="gen_stale_01",
        profile_id="profile_a_biophysical",
        allow_mock=False,
    )

    # Fetch latest ranking - should NOT be stale
    latest_clean = ranking_service.get_latest_ranking_for_generation("gen_stale_01")
    assert latest_clean.is_stale is False
    assert latest_clean.stale_reason is None

    # Now simulate an updated property prediction inserted at future time
    future_time = utc_now() + datetime.timedelta(hours=1)
    with session_scope(service_db_setup) as session:
        updated_pred = PropertyPredictionModel(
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
            created_at=future_time,
        )
        session.add(updated_pred)

    # Fetch latest ranking again - should now be flagged as STALE
    latest_stale = ranking_service.get_latest_ranking_for_generation("gen_stale_01")
    assert latest_stale.is_stale is True
    assert "Newer property predictions were persisted" in (latest_stale.stale_reason or "")


def test_service_historical_runs_preservation(service_db_setup):
    """
    Verifies that re-running ranking preserves prior historical runs rather than overwriting.
    Both runs are retrievable by their specific run IDs.
    """
    seq1 = "ACDEFGHIKLMNPQRSTVWY"
    seq2 = "CDEFGHIKLMNPQRSTVWYA"
    cands_data = [
        {"sequence": seq1, "solubility": 0.85, "melting_temperature": 65.0},
        {"sequence": seq2, "solubility": 0.90, "melting_temperature": 55.0},
    ]
    _seed_generation_with_predictions(service_db_setup, "gen_hist_01", cands_data)

    # Run 1
    run1 = ranking_service.rank_and_persist_generation(
        generation_id="gen_hist_01",
        profile_id="profile_a_biophysical",
        allow_mock=False,
    )

    # Run 2
    run2 = ranking_service.rank_and_persist_generation(
        generation_id="gen_hist_01",
        profile_id="profile_a_biophysical",
        allow_mock=False,
    )

    assert run1.ranking_run_id != run2.ranking_run_id

    # Retrieve Run 1 by ID
    run1_retrieved = ranking_service.get_ranking_run_by_id(run1.ranking_run_id)
    assert run1_retrieved.ranking_run_id == run1.ranking_run_id
    assert run1_retrieved.total_input_candidates == 2

    # Retrieve Run 2 by ID
    run2_retrieved = ranking_service.get_ranking_run_by_id(run2.ranking_run_id)
    assert run2_retrieved.ranking_run_id == run2.ranking_run_id
    assert run2_retrieved.total_input_candidates == 2

    # Retrieve latest run for generation -> must be run 2
    latest = ranking_service.get_latest_ranking_for_generation("gen_hist_01")
    assert latest.ranking_run_id == run2.ranking_run_id


def test_service_get_ranking_run_not_found(service_db_setup):
    """Verifies 404 HTTPException when run ID or generation ranking does not exist."""
    with pytest.raises(HTTPException) as exc_info1:
        ranking_service.get_ranking_run_by_id("rr_nonexistent_id")
    assert exc_info1.value.status_code == 404

    # Seed generation without ranking
    _seed_generation_with_predictions(
        service_db_setup,
        "gen_no_runs",
        [{"sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.8, "melting_temperature": 60.0}],
    )
    with pytest.raises(HTTPException) as exc_info2:
        ranking_service.get_latest_ranking_for_generation("gen_no_runs")
    assert exc_info2.value.status_code == 404


def test_service_ranking_response_status_synchronization(service_db_setup):
    """
    Verifies that rank_and_persist_generation() synchronizes returned ranking_resp.status
    with the persisted database status across all cohort eligibility scenarios:
    1. Ineligible cohort (candidates supplied, 0 eligible) -> 'no_eligible_candidates'
    2. Eligible cohort (candidates supplied, >= 1 eligible) -> 'completed'
    3. Empty cohort (0 candidates) -> 'completed'
    """
    # 1. Ineligible cohort: candidates present but all quarantined as mock
    seq = "ACDEFGHIKLMNPQRSTVWY"
    ineligible_cands = [
        {
            "sequence": seq,
            "solubility": 0.85,
            "melting_temperature": 65.0,
            "is_mock_sol": True,
        }
    ]
    _seed_generation_with_predictions(service_db_setup, "gen_sync_ineligible", ineligible_cands)

    resp_ineligible = ranking_service.rank_and_persist_generation(
        generation_id="gen_sync_ineligible",
        profile_id="profile_a_biophysical",
        allow_mock=False,
    )
    # The returned response status must match 'no_eligible_candidates'
    assert resp_ineligible.eligible_candidates_count == 0
    assert resp_ineligible.ineligible_candidates_count == 1
    assert resp_ineligible.status == "no_eligible_candidates"

    # The persisted DB row must have status 'no_eligible_candidates'
    with session_scope(service_db_setup) as session:
        repo = RankingRepository(session)
        persisted_run = repo.get_run_by_id(resp_ineligible.ranking_run_id)
        assert persisted_run is not None
        assert persisted_run.status == "no_eligible_candidates"

    # GET latest ranking must return status 'no_eligible_candidates'
    latest_ineligible = ranking_service.get_latest_ranking_for_generation("gen_sync_ineligible")
    assert latest_ineligible.ranking_run_id == resp_ineligible.ranking_run_id
    assert latest_ineligible.status == "no_eligible_candidates"

    # GET run by ID must return status 'no_eligible_candidates'
    by_id_ineligible = ranking_service.get_ranking_run_by_id(resp_ineligible.ranking_run_id)
    assert by_id_ineligible.status == "no_eligible_candidates"

    # 2. Eligible cohort: candidate permitted
    resp_eligible = ranking_service.rank_and_persist_generation(
        generation_id="gen_sync_ineligible",
        profile_id="profile_a_biophysical",
        allow_mock=True,
    )
    assert resp_eligible.eligible_candidates_count == 1
    assert resp_eligible.status == "completed"

    latest_eligible = ranking_service.get_latest_ranking_for_generation("gen_sync_ineligible")
    assert latest_eligible.ranking_run_id == resp_eligible.ranking_run_id
    assert latest_eligible.status == "completed"

    # 3. Empty cohort: 0 input candidates
    _seed_generation_with_predictions(service_db_setup, "gen_sync_empty", [])
    resp_empty = ranking_service.rank_and_persist_generation(
        generation_id="gen_sync_empty",
        profile_id="profile_a_biophysical",
        allow_mock=False,
    )
    assert resp_empty.total_input_candidates == 0
    assert resp_empty.eligible_candidates_count == 0
    assert resp_empty.status == "completed"

    latest_empty = ranking_service.get_latest_ranking_for_generation("gen_sync_empty")
    assert latest_empty.ranking_run_id == resp_empty.ranking_run_id
    assert latest_empty.status == "completed"

