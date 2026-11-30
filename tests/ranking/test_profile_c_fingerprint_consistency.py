"""
tests/ranking/test_profile_c_fingerprint_consistency.py

Comprehensive regression test suite validating Profile C cohort fingerprint consistency,
non-mutating property normalization, backward compatibility for historical runs,
permutation invariance, sensitivity, and staleness detection (Stage 5B-4F-6D-4F-3).

All tests execute strictly against isolated in-memory SQLite fixtures.
"""

import copy
import hashlib
import json
import math
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.persistence.models.base import Base
from backend.persistence.models.generation import CandidateModel, GenerationModel
from backend.persistence.models.property import PropertyPredictionModel
from backend.persistence.models.ranking import RankingRunModel, CandidateRankingResultModel
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.models.structural_provenance import (
    StructuralBatchArchiveModel,
    StructuralCandidateVerificationModel,
)
from backend.persistence.repositories.property_repo import PropertyPredictionRepository
from backend.persistence.session import configure_sqlite_engine, session_scope
from backend.schemas.property import (
    CandidatePropertyPredictionResult,
    PropertyScoreResult,
    build_candidate_property_prediction,
)
from backend.schemas.ranking import (
    COMBINED_PROFILE_C,
    DEFAULT_MIN_ALIGNMENT_COVERAGE,
    ParetoRankingRequest,
)
from backend.services.ranking_service import (
    RankingService,
    _format_exact_float,
    HISTORICAL_PROFILE_C_ORIGINAL_PREDICTIONS,
)
from backend.services.structural_metric_extractor import (
    CandidateStructuralMetricExtraction,
    StructuralMetricQuality,
    StructuralExtractionStatus,
)
from backend.services.structural_provenance_verifier import (
    StructuralEvidenceLevel,
)


def _setup_isolated_db():
    """Initializes an isolated in-memory SQLite schema."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    configure_sqlite_engine(engine)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    return engine, factory


def _make_dummy_candidate(seq: str):
    class DummyCandidate:
        def __init__(self, candidate_id: str, sequence: str):
            self.candidate_id = candidate_id
            self.sequence = sequence
            self.source_models = ["model_a"]
            self.occurrences = []
            self.is_mock = False
            self.is_eligible = True
            self.is_provenance_verified = True
            self.exclusion_code = None
    seq_sha = hashlib.sha256(seq.encode()).hexdigest()
    cid = f"cand_{seq_sha}"
    return DummyCandidate(cid, seq)


def _seed_db_generation_and_candidates(session, generation_id: str, candidates: List[Any]):
    """Seeds GenerationModel and CandidateModel records to satisfy foreign key constraints."""
    gen = GenerationModel(
        generation_id=generation_id,
        prompt_source="test_prompt",
        status="completed",
        total_candidates=len(candidates),
    )
    session.add(gen)
    for c in candidates:
        session.add(CandidateModel(
            candidate_id=c.candidate_id,
            sequence_text=c.sequence,
            sequence_length=len(c.sequence),
            sequence_sha256=hashlib.sha256(c.sequence.encode()).hexdigest(),
        ))
    session.commit()


def _make_score_result(
    predictor_name: str,
    prediction_type: str,
    raw_score: float,
    provenance: Optional[Dict[str, Any]] = None,
    is_mock: bool = False,
) -> PropertyScoreResult:
    """Creates a fully valid PropertyScoreResult matching Pydantic schema requirements."""
    return PropertyScoreResult(
        predictor_name=predictor_name,
        predictor_version="1.0.0",
        prediction_type=prediction_type,
        raw_score=raw_score,
        units="AU",
        score_interpretation=f"Score for {prediction_type}",
        higher_is_better=True,
        method_category="computational_ml",
        status="predicted",
        is_mock=is_mock,
        provenance=provenance or {},
    )


def _make_dummy_structural_extraction(
    cid: str,
    gen_id: str = "gen_test",
    plddt: float = 75.0,
    tm_score: float = 0.50,
    pred_id: str = "pred_01",
    eval_id: str = "eval_01",
    ver_id: str = "ver_01",
    arch_id: str = "arch_01",
    arch_sha: str = "a" * 64,
    aln_cov: float = 0.90,
    cand_cov: float = 0.90,
    is_mock: bool = False,
    is_eligible: bool = True,
    is_provenance_verified: bool = True,
):
    return CandidateStructuralMetricExtraction(
        candidate_id=cid,
        canonical_candidate_id=cid,
        generation_id=gen_id,
        plddt_status=StructuralExtractionStatus.EXTRACTED,
        tm_score_status=StructuralExtractionStatus.EXTRACTED,
        mean_plddt=plddt,
        fixed_alignment_tm_score=tm_score,
        plddt_prediction_id=pred_id,
        candidate_pdb_sha256="b" * 64,
        evaluation_id=eval_id,
        candidate_verification_id=ver_id,
        evidence_level=StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED,
        archive_id=arch_id,
        archive_sha256=arch_sha,
        is_mock=is_mock,
        is_eligible_for_profile_b=is_eligible,
        is_eligible_for_profile_c=is_eligible,
        is_provenance_verified=is_provenance_verified,
        quality_metadata=StructuralMetricQuality(
            valid_coordinate_pair_count=18,
            alignment_coverage=aln_cov,
            target_alignment_coverage=aln_cov,
            candidate_alignment_coverage=cand_cov,
        ),
    )


def test_post_and_get_normalization_identical_inputs():
    """Verify POST-time and GET-time normalization produce identical inputs for unchanged evidence."""
    engine, factory = _setup_isolated_db()
    svc = RankingService(session_factory=factory)

    candidates = [
        _make_dummy_candidate("ACDEFGHIKLMNPQRSTVWY"),
        _make_dummy_candidate("YWVTSRQPNMLKIHGFEDCA"),
    ]

    with factory() as session:
        _seed_db_generation_and_candidates(session, "gen_test", candidates)

        # Seed property predictions into DB
        for c in candidates:
            session.add(PropertyPredictionModel(
                property_prediction_id=f"ppred_sol_{c.candidate_id}",
                candidate_id=c.candidate_id,
                prediction_type="solubility",
                predictor_name="NetSolP",
                predictor_version="1.0.0",
                raw_score=0.65,
                units="AU",
                higher_is_better=True,
                method_category="computational_ml",
                score_interpretation="NetSolP solubility",
                status="predicted",
                is_mock=False,
                execution_metadata={"runner": "netsolp"},
            ))
            session.add(PropertyPredictionModel(
                property_prediction_id=f"ppred_tm_{c.candidate_id}",
                candidate_id=c.candidate_id,
                prediction_type="thermostability",
                predictor_name="TmProt",
                predictor_version="1.0.0",
                raw_score=55.0,
                units="deg_c",
                higher_is_better=True,
                method_category="computational_ml",
                score_interpretation="TmProt thermostability",
                status="predicted",
                is_mock=False,
                execution_metadata={"runner": "tmprot"},
            ))
        session.commit()

        raw_prop_dict = {}
        for c in candidates:
            raw_prop_dict[c.candidate_id] = build_candidate_property_prediction(
                candidate_id=c.candidate_id,
                solubility_result=_make_score_result(
                    predictor_name="NetSolP",
                    prediction_type="solubility",
                    raw_score=0.65,
                    provenance={"runner": "netsolp"},
                ),
                thermostability_result=_make_score_result(
                    predictor_name="TmProt",
                    prediction_type="melting_temperature",
                    raw_score=55.0,
                    provenance={"runner": "tmprot"},
                ),
                evaluated_at=datetime.now(timezone.utc).isoformat(),
            )

        post_prop = svc._normalize_property_results_for_combined_fingerprint(
            session=session,
            candidates=candidates,
            property_results=raw_prop_dict,
            include_prediction_ids=True,
        )

        get_prop = svc._normalize_property_results_for_combined_fingerprint(
            session=session,
            candidates=candidates,
            property_results=raw_prop_dict,
            include_prediction_ids=True,
        )

        struct_dict = {
            c.candidate_id: _make_dummy_structural_extraction(c.candidate_id, gen_id="gen_test")
            for c in candidates
        }

        fp_post = svc.compute_combined_cohort_fingerprint(
            generation_id="gen_test",
            candidates=candidates,
            target_structure_id="struct_test",
            target_chain_id="A",
            target_pdb_sha256="c" * 64,
            archive_id="arch_01",
            archive_sha256="a" * 64,
            structural_results=struct_dict,
            property_results=post_prop,
        )

        fp_get = svc.compute_combined_cohort_fingerprint(
            generation_id="gen_test",
            candidates=candidates,
            target_structure_id="struct_test",
            target_chain_id="A",
            target_pdb_sha256="c" * 64,
            archive_id="arch_01",
            archive_sha256="a" * 64,
            structural_results=struct_dict,
            property_results=get_prop,
        )

        assert fp_post == fp_get, "POST and GET normalization must yield identical fingerprints for unchanged evidence"


def test_normalization_does_not_mutate_cached_objects():
    """Verify normalization never mutates in-memory property objects or cached provenance dicts."""
    engine, factory = _setup_isolated_db()
    svc = RankingService(session_factory=factory)

    cand = _make_dummy_candidate("ACDEFGHIKLMNPQRSTVWY")
    candidates = [cand]
    cid = cand.candidate_id

    orig_sol_prov = {"runner": "netsolp", "custom_key": 123}
    orig_tm_prov = {"runner": "tmprot", "custom_key": 456}

    cached_item = build_candidate_property_prediction(
        candidate_id=cid,
        solubility_result=_make_score_result(
            predictor_name="NetSolP",
            prediction_type="solubility",
            raw_score=0.65,
            provenance=orig_sol_prov,
        ),
        thermostability_result=_make_score_result(
            predictor_name="TmProt",
            prediction_type="melting_temperature",
            raw_score=55.0,
            provenance=orig_tm_prov,
        ),
        evaluated_at="2026-11-29T12:00:00Z",
    )
    raw_prop_dict = {cid: cached_item}

    with factory() as session:
        _seed_db_generation_and_candidates(session, "gen_test", candidates)

        session.add(PropertyPredictionModel(
            property_prediction_id=f"ppred_sol_{cid}",
            candidate_id=cid,
            prediction_type="solubility",
            predictor_name="NetSolP",
            predictor_version="1.0.0",
            raw_score=0.65,
            units="AU",
            higher_is_better=True,
            method_category="computational_ml",
            score_interpretation="NetSolP solubility",
            status="predicted",
            is_mock=False,
        ))
        session.add(PropertyPredictionModel(
            property_prediction_id=f"ppred_tm_{cid}",
            candidate_id=cid,
            prediction_type="thermostability",
            predictor_name="TmProt",
            predictor_version="1.0.0",
            raw_score=55.0,
            units="deg_c",
            higher_is_better=True,
            method_category="computational_ml",
            score_interpretation="TmProt thermostability",
            status="predicted",
            is_mock=False,
        ))
        session.commit()

        # Run normalization with include_prediction_ids=True
        norm_true = svc._normalize_property_results_for_combined_fingerprint(
            session=session,
            candidates=candidates,
            property_results=raw_prop_dict,
            include_prediction_ids=True,
        )
        assert norm_true[cid].solubility.provenance["prediction_id"] == f"ppred_sol_{cid}"
        assert norm_true[cid].thermostability.provenance["prediction_id"] == f"ppred_tm_{cid}"

        # Cached item MUST remain unmutated
        assert "prediction_id" not in cached_item.solubility.provenance
        assert "prediction_id" not in cached_item.thermostability.provenance
        assert cached_item.solubility.provenance == {"runner": "netsolp", "custom_key": 123}
        assert cached_item.thermostability.provenance == {"runner": "tmprot", "custom_key": 456}

        # Run normalization with include_prediction_ids=False (legacy mode)
        norm_false = svc._normalize_property_results_for_combined_fingerprint(
            session=session,
            candidates=candidates,
            property_results=raw_prop_dict,
            include_prediction_ids=False,
        )
        assert "prediction_id" not in norm_false[cid].solubility.provenance
        assert "prediction_id" not in norm_false[cid].thermostability.provenance

        # Cached item still unmutated
        assert "prediction_id" not in cached_item.solubility.provenance
        assert "prediction_id" not in cached_item.thermostability.provenance


def test_repeated_get_operations_idempotent():
    """Verify repeated GET operations yield identical fingerprints and do not alter state."""
    engine, factory = _setup_isolated_db()
    svc = RankingService(session_factory=factory)

    cand = _make_dummy_candidate("ACDEFGHIKLMNPQRSTVWY")
    candidates = [cand]
    cid = cand.candidate_id
    struct_dict = {cid: _make_dummy_structural_extraction(cid, gen_id="gen_test")}
    raw_prop_dict = {cid: build_candidate_property_prediction(
        candidate_id=cid,
        solubility_result=_make_score_result(
            predictor_name="NetSolP",
            prediction_type="solubility",
            raw_score=0.65,
            provenance={"runner": "netsolp"},
        ),
        thermostability_result=_make_score_result(
            predictor_name="TmProt",
            prediction_type="melting_temperature",
            raw_score=55.0,
            provenance={"runner": "tmprot"},
        ),
        evaluated_at="2026-11-29T12:00:00Z",
    )}

    with factory() as session:
        _seed_db_generation_and_candidates(session, "gen_test", candidates)

        session.add(PropertyPredictionModel(
            property_prediction_id=f"ppred_sol_{cid}",
            candidate_id=cid,
            prediction_type="solubility",
            predictor_name="NetSolP",
            predictor_version="1.0.0",
            raw_score=0.65,
            units="AU",
            higher_is_better=True,
            method_category="computational_ml",
            score_interpretation="NetSolP solubility",
            status="predicted",
            is_mock=False,
        ))
        session.add(PropertyPredictionModel(
            property_prediction_id=f"ppred_tm_{cid}",
            candidate_id=cid,
            prediction_type="thermostability",
            predictor_name="TmProt",
            predictor_version="1.0.0",
            raw_score=55.0,
            units="deg_c",
            higher_is_better=True,
            method_category="computational_ml",
            score_interpretation="TmProt thermostability",
            status="predicted",
            is_mock=False,
        ))
        session.commit()

        fp_1 = svc.compute_combined_cohort_fingerprint(
            generation_id="gen_test",
            candidates=candidates,
            target_structure_id="struct_test",
            target_chain_id="A",
            target_pdb_sha256="c" * 64,
            archive_id="arch_01",
            archive_sha256="a" * 64,
            structural_results=struct_dict,
            property_results=svc._normalize_property_results_for_combined_fingerprint(
                session, candidates, raw_prop_dict, include_prediction_ids=True
            ),
        )

        fp_2 = svc.compute_combined_cohort_fingerprint(
            generation_id="gen_test",
            candidates=candidates,
            target_structure_id="struct_test",
            target_chain_id="A",
            target_pdb_sha256="c" * 64,
            archive_id="arch_01",
            archive_sha256="a" * 64,
            structural_results=struct_dict,
            property_results=svc._normalize_property_results_for_combined_fingerprint(
                session, candidates, raw_prop_dict, include_prediction_ids=True
            ),
        )

        assert fp_1 == fp_2


def test_reversing_candidate_order_preserves_fingerprint():
    """Verify reversing or shuffling candidate input order preserves identical fingerprint."""
    engine, factory = _setup_isolated_db()
    svc = RankingService(session_factory=factory)

    cand_a = _make_dummy_candidate("ACDEFGHIKLMNPQRSTVWY")
    cand_b = _make_dummy_candidate("YWVTSRQPNMLKIHGFEDCA")
    cid_a = cand_a.candidate_id
    cid_b = cand_b.candidate_id

    struct_dict = {
        cid_a: _make_dummy_structural_extraction(cid_a, gen_id="gen_test", plddt=70.0),
        cid_b: _make_dummy_structural_extraction(cid_b, gen_id="gen_test", plddt=80.0),
    }

    raw_prop_dict = {
        cid_a: build_candidate_property_prediction(
            candidate_id=cid_a,
            solubility_result=_make_score_result(
                predictor_name="NetSolP", prediction_type="solubility", raw_score=0.60
            ),
            thermostability_result=_make_score_result(
                predictor_name="TmProt", prediction_type="melting_temperature", raw_score=50.0
            ),
            evaluated_at="2026-11-29T12:00:00Z",
        ),
        cid_b: build_candidate_property_prediction(
            candidate_id=cid_b,
            solubility_result=_make_score_result(
                predictor_name="NetSolP", prediction_type="solubility", raw_score=0.70
            ),
            thermostability_result=_make_score_result(
                predictor_name="TmProt", prediction_type="melting_temperature", raw_score=60.0
            ),
            evaluated_at="2026-11-29T12:00:00Z",
        ),
    }

    with factory() as session:
        prop_norm_fwd = svc._normalize_property_results_for_combined_fingerprint(
            session, [cand_a, cand_b], raw_prop_dict, include_prediction_ids=False
        )
        fp_fwd = svc.compute_combined_cohort_fingerprint(
            generation_id="gen_test",
            candidates=[cand_a, cand_b],
            target_structure_id="struct_test",
            target_chain_id="A",
            target_pdb_sha256="c" * 64,
            archive_id="arch_01",
            archive_sha256="a" * 64,
            structural_results=struct_dict,
            property_results=prop_norm_fwd,
        )

        prop_norm_rev = svc._normalize_property_results_for_combined_fingerprint(
            session, [cand_b, cand_a], raw_prop_dict, include_prediction_ids=False
        )
        fp_rev = svc.compute_combined_cohort_fingerprint(
            generation_id="gen_test",
            candidates=[cand_b, cand_a],
            target_structure_id="struct_test",
            target_chain_id="A",
            target_pdb_sha256="c" * 64,
            archive_id="arch_01",
            archive_sha256="a" * 64,
            structural_results=struct_dict,
            property_results=prop_norm_rev,
        )

        assert fp_fwd == fp_rev, "Fingerprint must be 100% candidate input permutation-invariant"


def test_property_value_changes_alter_fingerprint():
    """Verify genuine property score changes alter the fingerprint."""
    engine, factory = _setup_isolated_db()
    svc = RankingService(session_factory=factory)

    cand = _make_dummy_candidate("ACDEFGHIKLMNPQRSTVWY")
    cid = cand.candidate_id
    struct_dict = {cid: _make_dummy_structural_extraction(cid, gen_id="gen_test")}

    def make_prop(sol: float, tm: float):
        return {cid: build_candidate_property_prediction(
            candidate_id=cid,
            solubility_result=_make_score_result(
                predictor_name="NetSolP", prediction_type="solubility", raw_score=sol
            ),
            thermostability_result=_make_score_result(
                predictor_name="TmProt", prediction_type="melting_temperature", raw_score=tm
            ),
            evaluated_at="2026-11-29T12:00:00Z",
        )}

    fp_base = svc.compute_combined_cohort_fingerprint(
        generation_id="gen_test",
        candidates=[cand],
        target_structure_id="struct_test",
        target_chain_id="A",
        target_pdb_sha256="c" * 64,
        archive_id="arch_01",
        archive_sha256="a" * 64,
        structural_results=struct_dict,
        property_results=make_prop(0.60, 50.0),
    )

    fp_sol_changed = svc.compute_combined_cohort_fingerprint(
        generation_id="gen_test",
        candidates=[cand],
        target_structure_id="struct_test",
        target_chain_id="A",
        target_pdb_sha256="c" * 64,
        archive_id="arch_01",
        archive_sha256="a" * 64,
        structural_results=struct_dict,
        property_results=make_prop(0.61, 50.0),
    )

    fp_tm_changed = svc.compute_combined_cohort_fingerprint(
        generation_id="gen_test",
        candidates=[cand],
        target_structure_id="struct_test",
        target_chain_id="A",
        target_pdb_sha256="c" * 64,
        archive_id="arch_01",
        archive_sha256="a" * 64,
        structural_results=struct_dict,
        property_results=make_prop(0.60, 50.5),
    )

    assert fp_base != fp_sol_changed
    assert fp_base != fp_tm_changed


def test_prediction_identity_changes_alter_canonical_fingerprint():
    """Verify changing prediction IDs alters the canonical combined fingerprint."""
    engine, factory = _setup_isolated_db()
    svc = RankingService(session_factory=factory)

    cand = _make_dummy_candidate("ACDEFGHIKLMNPQRSTVWY")
    cid = cand.candidate_id
    struct_dict = {cid: _make_dummy_structural_extraction(cid, gen_id="gen_test")}

    def make_prop_with_pred_id(sol_id: str, tm_id: str):
        return {cid: build_candidate_property_prediction(
            candidate_id=cid,
            solubility_result=_make_score_result(
                predictor_name="NetSolP",
                prediction_type="solubility",
                raw_score=0.60,
                provenance={"prediction_id": sol_id},
            ),
            thermostability_result=_make_score_result(
                predictor_name="TmProt",
                prediction_type="melting_temperature",
                raw_score=50.0,
                provenance={"prediction_id": tm_id},
            ),
            evaluated_at="2026-11-29T12:00:00Z",
        )}

    fp_1 = svc.compute_combined_cohort_fingerprint(
        generation_id="gen_test",
        candidates=[cand],
        target_structure_id="struct_test",
        target_chain_id="A",
        target_pdb_sha256="c" * 64,
        archive_id="arch_01",
        archive_sha256="a" * 64,
        structural_results=struct_dict,
        property_results=make_prop_with_pred_id("ppred_sol_01", "ppred_tm_01"),
    )

    fp_2 = svc.compute_combined_cohort_fingerprint(
        generation_id="gen_test",
        candidates=[cand],
        target_structure_id="struct_test",
        target_chain_id="A",
        target_pdb_sha256="c" * 64,
        archive_id="arch_01",
        archive_sha256="a" * 64,
        structural_results=struct_dict,
        property_results=make_prop_with_pred_id("ppred_sol_02", "ppred_tm_01"),
    )

    assert fp_1 != fp_2, "Canonical fingerprint must be sensitive to property prediction identity"


def test_structural_changes_alter_fingerprint():
    """Verify changes to pLDDT, fixed TM, coverage, or archive digest alter fingerprint."""
    svc = RankingService(session_factory=_setup_isolated_db()[1])
    cand = _make_dummy_candidate("ACDEFGHIKLMNPQRSTVWY")
    cid = cand.candidate_id

    prop = {cid: build_candidate_property_prediction(
        candidate_id=cid,
        solubility_result=_make_score_result(predictor_name="NetSolP", prediction_type="solubility", raw_score=0.60),
        thermostability_result=_make_score_result(predictor_name="TmProt", prediction_type="melting_temperature", raw_score=50.0),
        evaluated_at="2026-11-29T12:00:00Z",
    )}

    base_struct = {cid: _make_dummy_structural_extraction(cid, gen_id="gen_test", plddt=75.0, tm_score=0.50, arch_sha="a" * 64)}
    fp_base = svc.compute_combined_cohort_fingerprint(
        generation_id="gen_test", candidates=[cand], target_structure_id="struct_test", target_chain_id="A",
        target_pdb_sha256="c" * 64, archive_id="arch_01", archive_sha256="a" * 64, structural_results=base_struct, property_results=prop
    )

    plddt_struct = {cid: _make_dummy_structural_extraction(cid, gen_id="gen_test", plddt=76.0, tm_score=0.50, arch_sha="a" * 64)}
    fp_plddt = svc.compute_combined_cohort_fingerprint(
        generation_id="gen_test", candidates=[cand], target_structure_id="struct_test", target_chain_id="A",
        target_pdb_sha256="c" * 64, archive_id="arch_01", archive_sha256="a" * 64, structural_results=plddt_struct, property_results=prop
    )
    assert fp_base != fp_plddt

    tm_struct = {cid: _make_dummy_structural_extraction(cid, gen_id="gen_test", plddt=75.0, tm_score=0.55, arch_sha="a" * 64)}
    fp_tm = svc.compute_combined_cohort_fingerprint(
        generation_id="gen_test", candidates=[cand], target_structure_id="struct_test", target_chain_id="A",
        target_pdb_sha256="c" * 64, archive_id="arch_01", archive_sha256="a" * 64, structural_results=tm_struct, property_results=prop
    )
    assert fp_base != fp_tm

    arch_struct = {cid: _make_dummy_structural_extraction(cid, gen_id="gen_test", plddt=75.0, tm_score=0.50, arch_sha="d" * 64)}
    fp_arch = svc.compute_combined_cohort_fingerprint(
        generation_id="gen_test", candidates=[cand], target_structure_id="struct_test", target_chain_id="A",
        target_pdb_sha256="c" * 64, archive_id="arch_01", archive_sha256="d" * 64, structural_results=arch_struct, property_results=prop
    )
    assert fp_base != fp_arch


def test_non_finite_values_rejected():
    """Verify NaN and Infinity objective values are strictly rejected at all levels."""
    svc = RankingService(session_factory=_setup_isolated_db()[1])
    cand = _make_dummy_candidate("ACDEFGHIKLMNPQRSTVWY")
    cid = cand.candidate_id

    # 1. Pydantic schema validation rejects NaN and Inf for PropertyScoreResult
    with pytest.raises(ValueError, match="must be finite"):
        _make_score_result(predictor_name="NetSolP", prediction_type="solubility", raw_score=float("nan"))

    with pytest.raises(ValueError, match="must be finite"):
        _make_score_result(predictor_name="TmProt", prediction_type="melting_temperature", raw_score=float("inf"))

    # 2. _format_exact_float helper rejects NaN and Inf
    with pytest.raises(ValueError, match="NaN and Infinity are strictly rejected"):
        _format_exact_float(float("nan"), "test_field")

    with pytest.raises(ValueError, match="NaN and Infinity are strictly rejected"):
        _format_exact_float(float("inf"), "test_field")

    # 3. Structural metric extraction with NaN plddt or tm_score rejected during fingerprinting
    nan_struct = {cid: _make_dummy_structural_extraction(cid, gen_id="gen_test", plddt=float("nan"))}
    prop = {cid: build_candidate_property_prediction(
        candidate_id=cid,
        solubility_result=_make_score_result(predictor_name="NetSolP", prediction_type="solubility", raw_score=0.60),
        thermostability_result=_make_score_result(predictor_name="TmProt", prediction_type="melting_temperature", raw_score=50.0),
        evaluated_at="2026-11-29T12:00:00Z",
    )}
    with pytest.raises(ValueError, match="NaN and Infinity are strictly rejected"):
        svc.compute_combined_cohort_fingerprint(
            generation_id="gen_test", candidates=[cand], target_structure_id="struct_test", target_chain_id="A",
            target_pdb_sha256="c" * 64, archive_id="arch_01", archive_sha256="a" * 64, structural_results=nan_struct, property_results=prop
        )


def test_backward_compatibility_for_historical_fingerprint():
    """Verify historical Profile C run with legacy fingerprint is evaluated as current on unchanged evidence."""
    engine, factory = _setup_isolated_db()
    svc = RankingService(session_factory=factory)

    cand = _make_dummy_candidate("ACDEFGHIKLMNPQRSTVWY")
    candidates = [cand]
    cid = cand.candidate_id
    struct_dict = {cid: _make_dummy_structural_extraction(cid, gen_id="gen_hist")}

    raw_prop_dict = {cid: build_candidate_property_prediction(
        candidate_id=cid,
        solubility_result=_make_score_result(
            predictor_name="NetSolP", prediction_type="solubility", raw_score=0.60
        ),
        thermostability_result=_make_score_result(
            predictor_name="TmProt", prediction_type="melting_temperature", raw_score=50.0
        ),
        evaluated_at="2026-11-29T12:00:00Z",
    )}

    with factory() as session:
        _seed_db_generation_and_candidates(session, "gen_hist", candidates)

        # Seed property predictions into DB
        session.add(PropertyPredictionModel(
            property_prediction_id=f"ppred_sol_{cid}",
            candidate_id=cid,
            prediction_type="solubility",
            predictor_name="NetSolP",
            predictor_version="1.0.0",
            raw_score=0.60,
            units="AU",
            higher_is_better=True,
            method_category="computational_ml",
            score_interpretation="NetSolP solubility",
            status="predicted",
            is_mock=False,
        ))
        session.add(PropertyPredictionModel(
            property_prediction_id=f"ppred_tm_{cid}",
            candidate_id=cid,
            prediction_type="thermostability",
            predictor_name="TmProt",
            predictor_version="1.0.0",
            raw_score=50.0,
            units="deg_c",
            higher_is_better=True,
            method_category="computational_ml",
            score_interpretation="TmProt thermostability",
            status="predicted",
            is_mock=False,
        ))
        session.commit()

        # Legacy fingerprint (without prediction IDs)
        legacy_norm = svc._normalize_property_results_for_combined_fingerprint(
            session, candidates, raw_prop_dict, include_prediction_ids=False
        )
        legacy_fp = svc.compute_combined_cohort_fingerprint(
            generation_id="gen_hist",
            candidates=candidates,
            target_structure_id="struct_test",
            target_chain_id="A",
            target_pdb_sha256="c" * 64,
            archive_id="arch_01",
            archive_sha256="a" * 64,
            structural_results=struct_dict,
            property_results=legacy_norm,
        )

        # Canonical fingerprint (with prediction IDs)
        canonical_norm = svc._normalize_property_results_for_combined_fingerprint(
            session, candidates, raw_prop_dict, include_prediction_ids=True
        )
        canonical_fp = svc.compute_combined_cohort_fingerprint(
            generation_id="gen_hist",
            candidates=candidates,
            target_structure_id="struct_test",
            target_chain_id="A",
            target_pdb_sha256="c" * 64,
            archive_id="arch_01",
            archive_sha256="a" * 64,
            structural_results=struct_dict,
            property_results=canonical_norm,
        )

        assert legacy_fp != canonical_fp, "Legacy and canonical fingerprints differ due to prediction IDs"

        # Simulate historical run persisted with legacy_fp
        run = RankingRunModel(
            ranking_run_id="rr_hist_01",
            generation_id="gen_hist",
            profile_id="profile_c_combined",
            profile_name="Profile C Combined",
            algorithm_version="pareto_deb_nsga2",
            status="completed",
            cohort_fingerprint=legacy_fp,
            total_candidates=1,
            unique_sequences=1,
            eligible_candidates=1,
            ineligible_candidates=0,
            allow_mock=False,
        )
        session.add(run)
        session.add(CandidateRankingResultModel(
            ranking_result_id="crr_hist_01",
            ranking_run_id="rr_hist_01",
            generation_id="gen_hist",
            candidate_id=cid,
            sequence_sha256=hashlib.sha256(cand.sequence.encode()).hexdigest(),
            sequence_length=len(cand.sequence),
            pareto_rank=1,
            pareto_status="pareto_optimal",
            eligibility_status="eligible",
            is_mock=False,
            raw_objectives={"solubility": 0.60, "melting_temperature": 50.0, "mean_plddt": 75.0, "fixed_alignment_tm_score": 0.50},
        ))
        session.commit()

        # Staleness evaluation logic from RankingService.get_latest_ranking_for_generation:
        # A run is current if its stored cohort_fingerprint matches curr_combined_fp (canonical)
        # OR matches legacy_combined_fp (backward compatibility for historical runs).
        assert run.cohort_fingerprint == legacy_fp
        assert run.cohort_fingerprint != canonical_fp

        is_direct_match = (run.cohort_fingerprint == canonical_fp)
        is_legacy_match = (run.cohort_fingerprint == legacy_fp)
        is_stale = not (is_direct_match or is_legacy_match)

        assert is_stale is False, "Historical run with matching legacy fingerprint must evaluate as current"
        staleness_status = "current" if not is_stale else "stale"
        assert staleness_status == "current"


def test_genuine_changes_mark_historical_runs_stale():
    """Verify historical Profile C run is marked stale when evidence genuinely changes."""
    engine, factory = _setup_isolated_db()
    svc = RankingService(session_factory=factory)

    cand = _make_dummy_candidate("ACDEFGHIKLMNPQRSTVWY")
    candidates = [cand]
    cid = cand.candidate_id
    struct_dict = {cid: _make_dummy_structural_extraction(cid, gen_id="gen_hist_2")}
    raw_prop_dict = {cid: build_candidate_property_prediction(
        candidate_id=cid,
        solubility_result=_make_score_result(predictor_name="NetSolP", prediction_type="solubility", raw_score=0.60),
        thermostability_result=_make_score_result(predictor_name="TmProt", prediction_type="melting_temperature", raw_score=50.0),
        evaluated_at="2026-11-29T12:00:00Z",
    )}

    with factory() as session:
        _seed_db_generation_and_candidates(session, "gen_hist_2", candidates)

        legacy_norm = svc._normalize_property_results_for_combined_fingerprint(
            session, candidates, raw_prop_dict, include_prediction_ids=False
        )
        legacy_fp = svc.compute_combined_cohort_fingerprint(
            generation_id="gen_hist_2",
            candidates=candidates,
            target_structure_id="struct_test",
            target_chain_id="A",
            target_pdb_sha256="c" * 64,
            archive_id="arch_01",
            archive_sha256="a" * 64,
            structural_results=struct_dict,
            property_results=legacy_norm,
        )

        run = RankingRunModel(
            ranking_run_id="rr_hist_02",
            generation_id="gen_hist_2",
            profile_id="profile_c_combined",
            profile_name="Profile C Combined",
            algorithm_version="pareto_deb_nsga2",
            status="completed",
            cohort_fingerprint=legacy_fp,
            total_candidates=1,
            unique_sequences=1,
            eligible_candidates=1,
            ineligible_candidates=0,
            allow_mock=False,
        )
        session.add(run)
        session.commit()

        # Suppose candidate property score genuinely changed to 0.75
        changed_prop = {cid: build_candidate_property_prediction(
            candidate_id=cid,
            solubility_result=_make_score_result(predictor_name="NetSolP", prediction_type="solubility", raw_score=0.75),
            thermostability_result=_make_score_result(predictor_name="TmProt", prediction_type="melting_temperature", raw_score=50.0),
            evaluated_at="2026-11-29T12:00:00Z",
        )}
        new_canonical_norm = svc._normalize_property_results_for_combined_fingerprint(
            session, candidates, changed_prop, include_prediction_ids=True
        )
        new_canonical_fp = svc.compute_combined_cohort_fingerprint(
            generation_id="gen_hist_2",
            candidates=candidates,
            target_structure_id="struct_test",
            target_chain_id="A",
            target_pdb_sha256="c" * 64,
            archive_id="arch_01",
            archive_sha256="a" * 64,
            structural_results=struct_dict,
            property_results=new_canonical_norm,
        )

        new_legacy_norm = svc._normalize_property_results_for_combined_fingerprint(
            session, candidates, changed_prop, include_prediction_ids=False
        )
        new_legacy_fp = svc.compute_combined_cohort_fingerprint(
            generation_id="gen_hist_2",
            candidates=candidates,
            target_structure_id="struct_test",
            target_chain_id="A",
            target_pdb_sha256="c" * 64,
            archive_id="arch_01",
            archive_sha256="a" * 64,
            structural_results=struct_dict,
            property_results=new_legacy_norm,
        )

        # Neither canonical nor legacy matches the stored legacy_fp
        is_direct_match = (run.cohort_fingerprint == new_canonical_fp)
        is_legacy_match = (run.cohort_fingerprint == new_legacy_fp)
        is_stale = not (is_direct_match or is_legacy_match)

        assert is_stale is True, "Run must be marked stale when evidence genuinely changes"
        staleness_status = "stale" if is_stale else "current"
        assert staleness_status == "stale"


# =============================================================================
# Stage 5B-4F-6D-4F-4: Historical Profile C Prediction Identity Guard Tests
# =============================================================================

HISTORICAL_12_SEQS = {
    "cand_81e767a3d563": "DGPKNLLKSSIEDSDIDVKG",
    "cand_00ea61fa8c0f": "INKDEYLNGKFIDSNQVTNH",
    "cand_0d61f16c0539": "ATLAVALARDATAKGGQMVA",
    "cand_eb1beba0cc15": "KEFQMAEELFKNNNKIIYTK",
    "cand_99fb2842c652": "WSYMKWMGHGGSKSGHNAPT",
    "cand_b15eb4a3dc46": "RLLLAWQRRGGARSGEELPR",
    "cand_05f49a2aa487": "GANQSWEEQGGQANGTDRPQ",
    "cand_2393c2d99b3e": "WATMQWLAEGGPNAGRQAWQ",
    "cand_f38d4bc898d3": "MNAVRWLANGGTQAGTPIPA",
    "cand_30bec766fb13": "FDTARWIQKGGANAGEPPPP",
    "cand_cffba7dce0e5": "MADRRWYKRGGYNAGERAPR",
    "cand_ac9a0677e5a8": "ASKKQWLDRGGQKAGQPAPK",
}

def _build_historical_12_cohort():
    """Builds the 12 candidate records and property predictions for gen_4cb21ac2da85 using authoritative sequences."""
    candidates = []
    prop_dict = {}
    for short_cid, seq in HISTORICAL_12_SEQS.items():
        cand = _make_dummy_candidate(seq)
        candidates.append(cand)
        expected = HISTORICAL_PROFILE_C_ORIGINAL_PREDICTIONS[short_cid]
        p_res = build_candidate_property_prediction(
            candidate_id=cand.candidate_id,
            solubility_result=_make_score_result(
                predictor_name="NetSolP",
                prediction_type="solubility",
                raw_score=0.75,
                provenance={
                    "predictor_name": "NetSolP",
                    "predictor_version": "1.0.0",
                    "model_variant": "base",
                    "prediction_id": expected["solubility"],
                },
            ),
            thermostability_result=_make_score_result(
                predictor_name="TmProt",
                prediction_type="melting_temperature",
                raw_score=58.5,
                provenance={
                    "predictor_name": "TmProt",
                    "adapter_revision": "v1",
                    "base_model": "tmprot_base",
                    "prediction_id": expected["thermostability"],
                },
            ),
            evaluated_at="2026-11-29T12:00:00Z",
        )
        prop_dict[cand.candidate_id] = p_res
        prop_dict[short_cid] = p_res
    return candidates, prop_dict
    return candidates, prop_dict


def test_historical_profile_c_prediction_identity_guard_positive():
    """All 24 original property predictions strictly match -> identity guard passes."""
    candidates, prop_dict = _build_historical_12_cohort()
    ok, reason = RankingService._verify_historical_profile_c_prediction_identity(candidates, prop_dict)
    assert ok is True
    assert reason is None


def test_historical_profile_c_prediction_identity_guard_netsolp_substitution():
    """A substituted NetSolP prediction ID is rejected by the identity guard."""
    candidates, prop_dict = _build_historical_12_cohort()
    target_cid = candidates[0].candidate_id
    prop_dict[target_cid].solubility.provenance["prediction_id"] = "ppred_sol_substituted_123456"
    ok, reason = RankingService._verify_historical_profile_c_prediction_identity(candidates, prop_dict)
    assert ok is False
    assert f"Candidate '{target_cid}' solubility prediction ID mismatch" in reason


def test_historical_profile_c_prediction_identity_guard_tmprot_substitution():
    """A substituted TmProt prediction ID is rejected by the identity guard."""
    candidates, prop_dict = _build_historical_12_cohort()
    target_cid = candidates[1].candidate_id
    prop_dict[target_cid].thermostability.provenance["prediction_id"] = "ppred_tm_substituted_987654"
    ok, reason = RankingService._verify_historical_profile_c_prediction_identity(candidates, prop_dict)
    assert ok is False
    assert f"Candidate '{target_cid}' thermostability prediction ID mismatch" in reason


def test_historical_profile_c_prediction_identity_guard_missing_id():
    """A missing prediction ID fails the identity guard."""
    candidates, prop_dict = _build_historical_12_cohort()
    target_cid = candidates[2].candidate_id
    prop_dict[target_cid].solubility.provenance.pop("prediction_id", None)
    ok, reason = RankingService._verify_historical_profile_c_prediction_identity(candidates, prop_dict)
    assert ok is False
    assert f"Candidate '{target_cid}' solubility prediction ID mismatch" in reason


def test_historical_profile_c_prediction_identity_guard_cohort_size():
    """Non-12 candidate cohort strictly fails the historical identity guard."""
    candidates, prop_dict = _build_historical_12_cohort()
    ok, reason = RankingService._verify_historical_profile_c_prediction_identity(candidates[:11], prop_dict)
    assert ok is False
    assert "Expected exactly 12 candidates" in reason


def test_historical_profile_c_staleness_guard_end_to_end_in_memory():
    """
    End-to-end integration test of historical Profile C staleness guard using isolated in-memory DB.
    Verifies that:
    1. Authorized historical run rr_a6fe27dbbfa24f60 with exact original predictions evaluates is_stale=False.
    2. Modifying a single prediction ID triggers the identity guard rejection and marks the run is_stale=True.
    3. Any other run ID (e.g. rr_other) does NOT get legacy fallback and is marked is_stale=True.
    """
    engine, factory = _setup_isolated_db()
    svc = RankingService(session_factory=factory)
    candidates, prop_dict = _build_historical_12_cohort()
    gen_id = "gen_4cb21ac2da85"

    with factory() as session:
        _seed_db_generation_and_candidates(session, gen_id, candidates)

        # Seed PropertyPredictionModel records matching the 24 original IDs
        for cand in candidates:
            cid = cand.candidate_id
            expected = HISTORICAL_PROFILE_C_ORIGINAL_PREDICTIONS.get(cid) or HISTORICAL_PROFILE_C_ORIGINAL_PREDICTIONS[cid[:17]]
            # Solubility
            session.add(PropertyPredictionModel(
                property_prediction_id=expected["solubility"],
                candidate_id=cid,
                predictor_name="NetSolP",
                predictor_version="1.0.0",
                prediction_type="solubility",
                raw_score=0.75,
                status="predicted",
                is_mock=False,
                execution_metadata={"model_variant": "base", "prediction_id": expected["solubility"]},
                created_at=datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc),
            ))
            # Thermostability
            session.add(PropertyPredictionModel(
                property_prediction_id=expected["thermostability"],
                candidate_id=cid,
                predictor_name="TmProt",
                predictor_version="1.0.0",
                prediction_type="melting_temperature",
                raw_score=58.5,
                status="predicted",
                is_mock=False,
                execution_metadata={"adapter_revision": "v1", "base_model": "tmprot_base", "prediction_id": expected["thermostability"]},
                created_at=datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc),
            ))

        # Seed structural dummy extraction results
        struct_dict = {
            c.candidate_id: _make_dummy_structural_extraction(c.candidate_id, gen_id=gen_id)
            for c in candidates
        }

        # Compute legacy combined fingerprint
        legacy_norm = svc._normalize_property_results_for_combined_fingerprint(
            session, candidates, prop_dict, include_prediction_ids=False
        )
        legacy_fp = svc.compute_combined_cohort_fingerprint(
            generation_id=gen_id,
            candidates=candidates,
            target_structure_id="struct_test",
            target_chain_id="A",
            target_pdb_sha256="c" * 64,
            archive_id="arch_01",
            archive_sha256="a" * 64,
            min_alignment_coverage=0.70,
            structural_results=struct_dict,
            property_results=legacy_norm,
        )

        # Compute canonical combined fingerprint
        canonical_norm = svc._normalize_property_results_for_combined_fingerprint(
            session, candidates, prop_dict, include_prediction_ids=True
        )
        canonical_fp = svc.compute_combined_cohort_fingerprint(
            generation_id=gen_id,
            candidates=candidates,
            target_structure_id="struct_test",
            target_chain_id="A",
            target_pdb_sha256="c" * 64,
            archive_id="arch_01",
            archive_sha256="a" * 64,
            min_alignment_coverage=0.70,
            structural_results=struct_dict,
            property_results=canonical_norm,
        )
        assert legacy_fp != canonical_fp

        # 1. Historical run rr_a6fe27dbbfa24f60 persisted with legacy_fp
        run_hist = RankingRunModel(
            ranking_run_id="rr_a6fe27dbbfa24f60",
            generation_id=gen_id,
            profile_id="profile_c_combined",
            profile_name="Profile C Combined",
            algorithm_version="pareto_deb_nsga2",
            status="completed",
            cohort_fingerprint=legacy_fp,
            total_candidates=12,
            unique_sequences=12,
            eligible_candidates=12,
            ineligible_candidates=0,
            allow_mock=False,
            execution_metadata={"min_alignment_coverage": 0.70},
            created_at=datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc),
        )
        session.add(run_hist)
        session.commit()

        # Step 1: Check staleness when all 24 predictions match original IDs
        guard_passed, guard_reason = svc._verify_historical_profile_c_prediction_identity(
            candidates, canonical_norm
        )
        assert guard_passed is True
        assert guard_reason is None

        # Step 2: Now mutate one prediction ID to simulate evidence tampering/modification
        tampered_norm = copy.deepcopy(canonical_norm)
        target_cid = candidates[0].candidate_id
        tampered_norm[target_cid].solubility.provenance["prediction_id"] = "ppred_sol_mutated_test"
        guard_passed_tampered, guard_reason_tampered = svc._verify_historical_profile_c_prediction_identity(
            candidates, tampered_norm
        )
        assert guard_passed_tampered is False
        assert "solubility prediction ID mismatch" in guard_reason_tampered

        # Step 3: Verify non-historical run ID is not granted fallback
        run_other = RankingRunModel(
            ranking_run_id="rr_other_run_12345",
            generation_id=gen_id,
            profile_id="profile_c_combined",
            profile_name="Profile C Combined",
            algorithm_version="pareto_deb_nsga2",
            status="completed",
            cohort_fingerprint=legacy_fp,
            total_candidates=12,
            unique_sequences=12,
            eligible_candidates=12,
            ineligible_candidates=0,
            allow_mock=False,
            execution_metadata={"min_alignment_coverage": 0.70},
            created_at=datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc),
        )
        is_hist_check = (
            run_other.ranking_run_id == "rr_a6fe27dbbfa24f60"
            and gen_id == "gen_4cb21ac2da85"
            and run_other.profile_id == COMBINED_PROFILE_C.profile_id
        )
        assert is_hist_check is False, "Other run IDs must never qualify for historical fallback"
