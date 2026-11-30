"""
Cohort fingerprint and stale-result detection tests for Stage 4 Step 4D-2.

Verifies:
1. Cohort fingerprint: query-order invariance.
2. Cohort fingerprint: candidate addition changes hash.
3. Cohort fingerprint: candidate removal changes hash.
4. Cohort fingerprint: duplicate occurrence change changes hash.
5. Cohort fingerprint: display metadata invariance.
6. Cohort fingerprint: historical run without fingerprint returns 'unknown' staleness.
7. Cohort fingerprint: new ranking run stores current fingerprint.
8. Staleness: later NetSolP update marks stale.
9. Staleness: later TmProt import marks stale.
10. Staleness: unchanged cohort and predictions remain current.
11. Staleness: new candidate membership marks stale.
12. Staleness: duplicate occurrence change marks stale.
13. Timestamps: naive UTC comparison.
14. Timestamps: aware UTC comparison.
15. Timestamps: mixed naive/aware comparison.
16. Read-only GET: GET performs zero database writes.
17. Read-only GET: GET does not invoke ranking or inference.
"""

import hashlib
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.persistence.models.base import Base, utc_now
from backend.persistence.models.generation import CandidateModel, GenerationCandidateModel, GenerationModel
from backend.persistence.models.property import PropertyPredictionModel
from backend.persistence.models.ranking import RankingRunModel
from backend.persistence.repositories.ranking_repo import RankingRepository
from backend.persistence.session import configure_sqlite_engine, session_scope
from backend.schemas.candidate import CandidateRecord, ModelProvenanceRecord
from backend.schemas.generation import BaselineGenerationResponse
from backend.services.generation_service import generation_service
from backend.services.property_service import property_service
from backend.services.ranking_service import RankingService, _to_utc, ranking_service


def _sha(seq: str) -> str:
    return hashlib.sha256(seq.strip().upper().encode("utf-8")).hexdigest()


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

    yield session_factory

    generation_service.clear()
    generation_service.set_session_factory(None)
    property_service.clear()
    property_service.set_session_factory(None)
    ranking_service.set_session_factory(None)
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def _seed_cohort(
    session_factory,
    generation_id: str,
    candidates: list[dict],
):
    candidate_records = []
    seen = set()
    with session_scope(session_factory) as session:
        gen = GenerationModel(
            generation_id=generation_id,
            prompt_source="1l2y_A",
            status="completed",
            total_candidates=len(candidates),
        )
        session.add(gen)

        for cdata in candidates:
            seq = cdata["sequence"]
            sha = _sha(seq)
            cid = f"cand_{sha}"

            if cid not in seen:
                seen.add(cid)
                if not session.query(CandidateModel).filter_by(candidate_id=cid).first():
                    session.add(
                        CandidateModel(
                            candidate_id=cid,
                            sequence_sha256=sha,
                            sequence_text=seq,
                            sequence_length=len(seq),
                        )
                    )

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

            if "solubility" in cdata:
                sol = PropertyPredictionModel(
                    property_prediction_id=f"pp_sol_{uuid.uuid4().hex[:12]}",
                    candidate_id=cid,
                    prediction_type="solubility",
                    predictor_name="netsolp-1.0",
                    predictor_version="1.0",
                    status="predicted",
                    raw_score=cdata["solubility"],
                    normalized_score=cdata["solubility"],
                    units="probability",
                    is_mock=False,
                    execution_metadata={
                        "predictor_name": "netsolp-1.0",
                        "predictor_version": "1.0",
                        "model_variant": "Distilled",
                    },
                    created_at=cdata.get("created_at", utc_now()),
                )
                session.add(sol)

            if "melting_temperature" in cdata:
                tm = PropertyPredictionModel(
                    property_prediction_id=f"pp_tm_{uuid.uuid4().hex[:12]}",
                    candidate_id=cid,
                    prediction_type="thermostability",
                    predictor_name="TmProt",
                    predictor_version="1.0",
                    status="predicted",
                    raw_score=cdata["melting_temperature"],
                    normalized_score=cdata["melting_temperature"],
                    units="°C",
                    is_mock=False,
                    execution_metadata={
                        "predictor_name": "tmprot",
                        "model_name": "loschmidt/TmProt",
                        "adapter_revision": "02d4c12b39ffae8a6cde64a401210390ea9cb23f",
                        "base_model": "facebook/esm2_t33_650M_UR50D",
                        "units": "°C",
                    },
                    created_at=cdata.get("created_at", utc_now()),
                )
                session.add(tm)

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
                            model_version="v1.0",
                            generation_type="ordinary",
                            attempt_number=1,
                            timestamp=datetime.now(timezone.utc).isoformat(),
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
# Cohort Fingerprint Tests
# =============================================================================

def test_fingerprint_query_order_invariance():
    """1. Same cohort in different query orders produces identical hashes."""
    c1 = {"candidate_id": "c1", "sequence": "ACDEFGHIK", "source_models": ["esmif1", "proteinmpnn"]}
    c2 = {"candidate_id": "c2", "sequence": "LMNPQRSTV", "source_models": ["proteinmpnn"]}
    c3 = {"candidate_id": "c3", "sequence": "WYACDEFGH", "source_models": ["esmif1"]}

    fp1 = RankingService.compute_cohort_fingerprint("gen_order_test", [c1, c2, c3])
    fp2 = RankingService.compute_cohort_fingerprint("gen_order_test", [c3, c1, c2])
    fp3 = RankingService.compute_cohort_fingerprint("gen_order_test", [c2, c3, c1])

    assert fp1 == fp2 == fp3


def test_fingerprint_candidate_addition_changes_hash():
    """2. Adding a candidate changes the hash."""
    c1 = {"candidate_id": "c1", "sequence": "ACDEFGHIK", "source_models": ["proteinmpnn"]}
    c2 = {"candidate_id": "c2", "sequence": "LMNPQRSTV", "source_models": ["proteinmpnn"]}
    c3 = {"candidate_id": "c3", "sequence": "WYACDEFGH", "source_models": ["esmif1"]}

    fp_base = RankingService.compute_cohort_fingerprint("gen_add_test", [c1, c2])
    fp_added = RankingService.compute_cohort_fingerprint("gen_add_test", [c1, c2, c3])

    assert fp_base != fp_added


def test_fingerprint_candidate_removal_changes_hash():
    """3. Removing a candidate changes the hash."""
    c1 = {"candidate_id": "c1", "sequence": "ACDEFGHIK", "source_models": ["proteinmpnn"]}
    c2 = {"candidate_id": "c2", "sequence": "LMNPQRSTV", "source_models": ["proteinmpnn"]}

    fp_full = RankingService.compute_cohort_fingerprint("gen_rem_test", [c1, c2])
    fp_removed = RankingService.compute_cohort_fingerprint("gen_rem_test", [c1])

    assert fp_full != fp_removed


def test_fingerprint_duplicate_occurrence_change_changes_hash():
    """4. Changing duplicate occurrence membership changes the hash."""
    c1 = {"candidate_id": "c1", "sequence": "ACDEFGHIK", "source_models": ["proteinmpnn"]}
    c2_dup = {"candidate_id": "c2", "sequence": "ACDEFGHIK", "source_models": ["esmif1"]}
    c2_diff = {"candidate_id": "c2", "sequence": "ACDEFGHIK", "source_models": ["proteinmpnn"]}

    fp1 = RankingService.compute_cohort_fingerprint("gen_dup_test", [c1, c2_dup])
    fp2 = RankingService.compute_cohort_fingerprint("gen_dup_test", [c1, c2_diff])

    assert fp1 != fp2


def test_fingerprint_display_metadata_invariance():
    """5. Changing only display metadata does not change the hash."""
    c1_a = {"candidate_id": "c1", "sequence": "ACDEFGHIK", "source_models": ["proteinmpnn"], "display_name": "Seq Alpha", "notes": "good"}
    c1_b = {"candidate_id": "c1", "sequence": "ACDEFGHIK", "source_models": ["proteinmpnn"], "display_name": "Seq Beta", "notes": "better"}

    fp_a = RankingService.compute_cohort_fingerprint("gen_meta_test", [c1_a])
    fp_b = RankingService.compute_cohort_fingerprint("gen_meta_test", [c1_b])

    assert fp_a == fp_b


def test_fingerprint_historical_run_without_fingerprint_returns_unknown(isolated_db):
    """6. Historical run without fingerprint returns unknown staleness."""
    gen_id = "gen_historical_01"
    cands = [
        {"candidate_id": "c1", "sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.85, "melting_temperature": 65.0}
    ]
    _seed_cohort(isolated_db, gen_id, cands)

    # Rank and persist
    resp = ranking_service.rank_and_persist_generation(gen_id)

    # Manually wipe cohort_fingerprint in DB to simulate historical run
    with session_scope(isolated_db) as session:
        run = session.query(RankingRunModel).filter_by(ranking_run_id=resp.ranking_run_id).first()
        run.cohort_fingerprint = None
        session.commit()

    # GET latest ranking
    retrieved = ranking_service.get_latest_ranking_for_generation(gen_id)
    assert retrieved.cohort_fingerprint is None
    assert retrieved.staleness_status == "unknown"
    assert retrieved.is_stale is False
    assert "Historical ranking run lacks a cohort fingerprint" in (retrieved.stale_reason or "")


def test_fingerprint_new_run_stores_fingerprint(isolated_db):
    """7. New ranking run stores the current fingerprint."""
    gen_id = "gen_new_run_01"
    cands = [
        {"candidate_id": "c1", "sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.85, "melting_temperature": 65.0}
    ]
    _seed_cohort(isolated_db, gen_id, cands)

    resp = ranking_service.rank_and_persist_generation(gen_id)
    assert resp.cohort_fingerprint is not None
    assert resp.staleness_status == "current"

    with session_scope(isolated_db) as session:
        repo = RankingRepository(session)
        run_in_db = repo.get_run_by_id(resp.ranking_run_id)
        assert run_in_db.cohort_fingerprint == resp.cohort_fingerprint


# =============================================================================
# Staleness & Timestamp Normalization Tests
# =============================================================================

def test_stale_on_later_netsolp_update(isolated_db):
    """1. Later NetSolP update marks stale."""
    gen_id = "gen_stale_sol"
    t0 = utc_now() - timedelta(minutes=10)
    cands = [
        {"candidate_id": "c1", "sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.80, "melting_temperature": 60.0, "created_at": t0}
    ]
    _seed_cohort(isolated_db, gen_id, cands)

    resp = ranking_service.rank_and_persist_generation(gen_id)
    assert resp.is_stale is False
    assert resp.staleness_status == "current"

    # Simulate subsequent NetSolP update with newer timestamp
    canonical_cid = f"cand_{_sha('ACDEFGHIKLMNPQRSTVWY')}"
    with session_scope(isolated_db) as session:
        sol_newer = PropertyPredictionModel(
            property_prediction_id=f"pp_sol_{uuid.uuid4().hex[:12]}",
            candidate_id=canonical_cid,
            prediction_type="solubility",
            predictor_name="netsolp-1.0",
            predictor_version="1.0",
            status="predicted",
            raw_score=0.92,
            created_at=utc_now() + timedelta(minutes=5),
        )
        session.add(sol_newer)
        session.commit()

    retrieved = ranking_service.get_latest_ranking_for_generation(gen_id)
    assert retrieved.is_stale is True
    assert retrieved.staleness_status == "stale"
    assert "Newer property predictions were persisted" in (retrieved.stale_reason or "")


def test_stale_on_later_tmprot_import(isolated_db):
    """2. Later TmProt import marks stale."""
    gen_id = "gen_stale_tm"
    t0 = utc_now() - timedelta(minutes=10)
    cands = [
        {"candidate_id": "c1", "sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.80, "melting_temperature": 60.0, "created_at": t0}
    ]
    _seed_cohort(isolated_db, gen_id, cands)

    resp = ranking_service.rank_and_persist_generation(gen_id)

    canonical_cid = f"cand_{_sha('ACDEFGHIKLMNPQRSTVWY')}"
    # Subsequent TmProt update
    with session_scope(isolated_db) as session:
        tm_newer = PropertyPredictionModel(
            property_prediction_id=f"pp_tm_{uuid.uuid4().hex[:12]}",
            candidate_id=canonical_cid,
            prediction_type="thermostability",
            predictor_name="TmProt",
            predictor_version="1.0",
            status="predicted",
            raw_score=78.5,
            created_at=utc_now() + timedelta(minutes=5),
        )
        session.add(tm_newer)
        session.commit()

    retrieved = ranking_service.get_latest_ranking_for_generation(gen_id)
    assert retrieved.is_stale is True
    assert retrieved.staleness_status == "stale"


def test_unchanged_cohort_remains_current(isolated_db):
    """3. Unchanged cohort and predictions remain current."""
    gen_id = "gen_current_test"
    cands = [
        {"candidate_id": "c1", "sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.85, "melting_temperature": 65.0}
    ]
    _seed_cohort(isolated_db, gen_id, cands)

    ranking_service.rank_and_persist_generation(gen_id)
    retrieved = ranking_service.get_latest_ranking_for_generation(gen_id)
    assert retrieved.is_stale is False
    assert retrieved.staleness_status == "current"
    assert retrieved.stale_reason is None


def test_stale_on_new_candidate_membership(isolated_db):
    """4. New candidate membership marks stale via fingerprint mismatch."""
    gen_id = "gen_stale_add_cand"
    cands = [
        {"candidate_id": "c1", "sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.85, "melting_temperature": 65.0}
    ]
    _seed_cohort(isolated_db, gen_id, cands)

    resp = ranking_service.rank_and_persist_generation(gen_id)
    assert resp.is_stale is False

    # Add a new candidate to the generation
    new_seq = "LMNPQRSTVWYACDEFGHIK"
    new_cand = CandidateRecord(
        candidate_id=f"cand_{_sha(new_seq)}",
        sequence=new_seq,
        sequence_length=len(new_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        generation_provenance=[],
    )
    gen_resp = generation_service.get_generation(gen_id)
    updated_cands = gen_resp.candidates + [new_cand]
    generation_service._generation_results[gen_id] = gen_resp.model_copy(update={"candidates": updated_cands})

    # GET latest ranking: should detect cohort change without any new predictions
    retrieved = ranking_service.get_latest_ranking_for_generation(gen_id)
    assert retrieved.is_stale is True
    assert retrieved.staleness_status == "stale"
    assert "Generation candidate cohort has changed" in (retrieved.stale_reason or "")


def test_stale_on_duplicate_occurrence_change(isolated_db):
    """5. Duplicate occurrence change marks stale via fingerprint mismatch."""
    gen_id = "gen_stale_dup_cand"
    cands = [
        {"candidate_id": "c1", "sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.85, "melting_temperature": 65.0}
    ]
    _seed_cohort(isolated_db, gen_id, cands)

    ranking_service.rank_and_persist_generation(gen_id)

    # Add duplicate candidate with different candidate ID or generator
    dup_cand = CandidateRecord(
        candidate_id=f"cand_{_sha('ACDEFGHIKLMNPQRSTVWY')}",
        sequence="ACDEFGHIKLMNPQRSTVWY",
        sequence_length=20,
        source_models=["esmif1"],
        generation_types=["ordinary"],
        generation_provenance=[],
    )
    gen_resp = generation_service.get_generation(gen_id)
    generation_service._generation_results[gen_id] = gen_resp.model_copy(update={"candidates": gen_resp.candidates + [dup_cand]})

    retrieved = ranking_service.get_latest_ranking_for_generation(gen_id)
    assert retrieved.is_stale is True
    assert retrieved.staleness_status == "stale"


# Timestamp Normalization Unit Tests
def test_timestamp_normalization_naive_utc():
    """6. Naive UTC timestamp normalization."""
    naive_dt = datetime(2026, 11, 19, 10, 0, 0)
    norm = _to_utc(naive_dt)
    assert norm.tzinfo == timezone.utc
    assert norm.year == 2026 and norm.hour == 10


def test_timestamp_normalization_aware_utc():
    """7. Aware UTC timestamp normalization."""
    aware_dt = datetime(2026, 11, 19, 10, 0, 0, tzinfo=timezone.utc)
    norm = _to_utc(aware_dt)
    assert norm.tzinfo == timezone.utc
    assert norm == aware_dt


def test_timestamp_normalization_mixed_naive_aware_comparison():
    """8. Mixed naive/aware comparison handles safely without TypeError."""
    naive_older = datetime(2026, 11, 19, 9, 0, 0)
    aware_newer = datetime(2026, 11, 19, 10, 0, 0, tzinfo=timezone.utc)

    # Direct naive_older < aware_newer raises TypeError in Python
    with pytest.raises(TypeError):
        _ = naive_older < aware_newer

    # Normalized comparison succeeds
    assert _to_utc(naive_older) < _to_utc(aware_newer)


def test_read_only_get_performs_no_database_writes(isolated_db):
    """9. GET performs no database writes."""
    gen_id = "gen_readonly_test"
    cands = [
        {"candidate_id": "c1", "sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.85, "melting_temperature": 65.0}
    ]
    _seed_cohort(isolated_db, gen_id, cands)
    ranking_service.rank_and_persist_generation(gen_id)

    with session_scope(isolated_db) as session:
        initial_run_count = session.query(RankingRunModel).count()

    # Issue multiple GET requests
    for _ in range(5):
        _ = ranking_service.get_latest_ranking_for_generation(gen_id)

    with session_scope(isolated_db) as session:
        final_run_count = session.query(RankingRunModel).count()

    assert initial_run_count == final_run_count


def test_read_only_get_does_not_invoke_ranking_or_inference(isolated_db, monkeypatch):
    """10. GET does not invoke ranking or inference."""
    gen_id = "gen_no_re_rank"
    cands = [
        {"candidate_id": "c1", "sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.85, "melting_temperature": 65.0}
    ]
    _seed_cohort(isolated_db, gen_id, cands)
    ranking_service.rank_and_persist_generation(gen_id)

    # Monkeypatch rank_cohort and inference to verify they are never invoked during GET
    def mock_fail(*args, **kwargs):
        raise AssertionError("rank_cohort or inference was unexpectedly called during GET!")

    monkeypatch.setattr(ranking_service, "rank_cohort", mock_fail)

    # Should succeed purely from persistence reconstruction
    resp = ranking_service.get_latest_ranking_for_generation(gen_id)
    assert resp.generation_id == gen_id
    assert len(resp.candidates) == 1


def test_fingerprint_generation_identity_changes_hash():
    """11. Same candidates in different generation IDs produce different fingerprints."""
    c1 = {"candidate_id": "c1", "sequence": "ACDEFGHIK", "source_models": ["proteinmpnn"]}
    c2 = {"candidate_id": "c2", "sequence": "LMNPQRSTV", "source_models": ["esmif1"]}

    fp_gen_a = RankingService.compute_cohort_fingerprint("gen_A", [c1, c2])
    fp_gen_b = RankingService.compute_cohort_fingerprint("gen_B", [c1, c2])

    assert fp_gen_a != fp_gen_b


def test_fingerprint_duplicate_membership_aggregated_ids_changes_hash():
    """12. Changing duplicate membership (aggregated candidate IDs) changes the hash."""
    c1 = {"candidate_id": "c1", "sequence": "ACDEFGHIK", "source_models": ["proteinmpnn"], "aggregated_candidate_ids": ["c1"]}
    c1_dup = {"candidate_id": "c1", "sequence": "ACDEFGHIK", "source_models": ["proteinmpnn"], "aggregated_candidate_ids": ["c1", "c1_copy"]}

    fp1 = RankingService.compute_cohort_fingerprint("gen_dup_ids", [c1])
    fp2 = RankingService.compute_cohort_fingerprint("gen_dup_ids", [c1_dup])

    assert fp1 != fp2


def test_stale_on_inplace_prediction_value_update(isolated_db):
    """13. In-place update to prediction raw_score marks snapshot stale."""
    gen_id = "gen_stale_inplace_val"
    t0 = utc_now() - timedelta(minutes=10)
    cands = [
        {"candidate_id": "c1", "sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.80, "melting_temperature": 60.0, "created_at": t0}
    ]
    _seed_cohort(isolated_db, gen_id, cands)

    resp = ranking_service.rank_and_persist_generation(gen_id)
    assert resp.is_stale is False

    # Update raw_score in-place on existing prediction without changing created_at to the future
    canonical_cid = f"cand_{_sha('ACDEFGHIKLMNPQRSTVWY')}"
    with session_scope(isolated_db) as session:
        pred = session.query(PropertyPredictionModel).filter_by(
            candidate_id=canonical_cid, prediction_type="solubility"
        ).first()
        pred.raw_score = 0.99
        session.commit()

    retrieved = ranking_service.get_latest_ranking_for_generation(gen_id)
    assert retrieved.is_stale is True
    assert retrieved.staleness_status == "stale"
    assert "was modified since ranking execution" in (retrieved.stale_reason or "")


def test_stale_on_inplace_prediction_status_change(isolated_db):
    """14. In-place change of prediction status to non-predicted marks snapshot stale."""
    gen_id = "gen_stale_inplace_status"
    t0 = utc_now() - timedelta(minutes=10)
    cands = [
        {"candidate_id": "c1", "sequence": "ACDEFGHIKLMNPQRSTVWY", "solubility": 0.80, "melting_temperature": 60.0, "created_at": t0}
    ]
    _seed_cohort(isolated_db, gen_id, cands)

    resp = ranking_service.rank_and_persist_generation(gen_id)
    assert resp.is_stale is False

    canonical_cid = f"cand_{_sha('ACDEFGHIKLMNPQRSTVWY')}"
    with session_scope(isolated_db) as session:
        pred = session.query(PropertyPredictionModel).filter_by(
            candidate_id=canonical_cid, prediction_type="thermostability"
        ).first()
        pred.status = "failed"
        pred.raw_score = None
        session.commit()

    retrieved = ranking_service.get_latest_ranking_for_generation(gen_id)
    assert retrieved.is_stale is True
    assert retrieved.staleness_status == "stale"
    assert "changed to 'failed' since ranking execution" in (retrieved.stale_reason or "")
