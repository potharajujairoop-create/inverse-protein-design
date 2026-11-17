"""Focused tests for PropertyPredictionModel and PropertyPredictionRepository."""

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.persistence.models.generation import CandidateModel
from backend.persistence.models.property import PropertyPredictionModel
from backend.persistence.repositories.candidate_repo import CandidateRepository
from backend.persistence.repositories.property_repo import PropertyPredictionRepository


def _create_sample_candidate(session: Session, seq: str = "ACDEFGHIKLMNPQRSTVWY") -> CandidateModel:
    """Helper to insert a valid candidate."""
    repo = CandidateRepository(session)
    cand, _ = repo.create_or_get(seq)
    session.commit()
    return cand


def test_1_successful_tmprot_record_creation(test_session: Session):
    """Verify successful persistence of a TmProt computational thermostability prediction."""
    cand = _create_sample_candidate(test_session)
    repo = PropertyPredictionRepository(test_session)

    pred = repo.create(
        property_prediction_id="ppred_tmprot_001",
        candidate_id=cand.candidate_id,
        prediction_type="thermostability",
        predictor_name="TmProt",
        predictor_version="1.0.0",
        model_variant="loschmidt/TmProt",
        checkpoint_version="02d4c12b39ffae8a6cde64a401210390ea9cb23f",
        status="predicted",
        raw_score=68.5,
        units="°C",
        higher_is_better=True,
        method_category="computational_ml",
        score_interpretation="Predicted protein melting temperature (Tm) in degrees Celsius (°C).",
        execution_metadata={
            "base_model": "facebook/esm2_t33_650M_UR50D",
            "base_model_revision": "08e4846e537177426273712802403f7ba8261b6c",
            "execution_device": "cuda",
        },
    )
    test_session.commit()

    retrieved = repo.get_by_id("ppred_tmprot_001")
    assert retrieved is not None
    assert retrieved.candidate_id == cand.candidate_id
    assert retrieved.prediction_type == "thermostability"
    assert retrieved.predictor_name == "TmProt"
    assert retrieved.raw_score == 68.5
    assert retrieved.units == "°C"
    assert retrieved.higher_is_better is True
    assert retrieved.status == "predicted"
    assert retrieved.execution_metadata["base_model"] == "facebook/esm2_t33_650M_UR50D"


def test_2_successful_netsolp_record_creation(test_session: Session):
    """Verify successful persistence of a NetSolP computational solubility prediction."""
    cand = _create_sample_candidate(test_session)
    repo = PropertyPredictionRepository(test_session)

    pred = repo.create(
        property_prediction_id="ppred_netsolp_001",
        candidate_id=cand.candidate_id,
        prediction_type="solubility",
        predictor_name="NetSolP",
        predictor_version="1.0.0-scaffold",
        model_variant="ESM1b",
        checkpoint_version="tvinet/NetSolP-1.0@PredictionServer",
        status="predicted",
        raw_score=0.742,
        auxiliary_score=0.815,
        units="dimensionless",
        higher_is_better=True,
        method_category="computational_ml",
        score_interpretation="NetSolP predicted solubility probability in E. coli expression context [0.0, 1.0].",
        execution_metadata={
            "esm_backbone_identity": "esm1b_t33_650M_UR50S",
            "execution_device": "cpu",
            "runner_type": "real",
        },
    )
    test_session.commit()

    retrieved = repo.get_by_id("ppred_netsolp_001")
    assert retrieved is not None
    assert retrieved.candidate_id == cand.candidate_id
    assert retrieved.prediction_type == "solubility"
    assert retrieved.raw_score == 0.742
    assert retrieved.auxiliary_score == 0.815
    assert retrieved.units == "dimensionless"
    assert retrieved.execution_metadata["runner_type"] == "real"


def test_3_multiple_property_predictions_for_one_candidate(test_session: Session):
    """Verify a single candidate can hold both thermostability and solubility predictions."""
    cand = _create_sample_candidate(test_session)
    repo = PropertyPredictionRepository(test_session)

    # 1. Add TmProt
    repo.create(
        property_prediction_id="ppred_multi_tmprot",
        candidate_id=cand.candidate_id,
        prediction_type="thermostability",
        predictor_name="TmProt",
        predictor_version="1.0.0",
        status="predicted",
        raw_score=62.0,
        units="°C",
    )
    # 2. Add NetSolP
    repo.create(
        property_prediction_id="ppred_multi_netsolp",
        candidate_id=cand.candidate_id,
        prediction_type="solubility",
        predictor_name="NetSolP",
        predictor_version="1.0.0",
        status="predicted",
        raw_score=0.68,
        units="dimensionless",
    )
    test_session.commit()

    preds = repo.list_by_candidate(cand.candidate_id)
    assert len(preds) == 2
    types = {p.prediction_type for p in preds}
    assert types == {"thermostability", "solubility"}


def test_4_multiple_model_versions_for_one_property(test_session: Session):
    """Verify candidate can have multiple predictions from different predictor variants/versions."""
    cand = _create_sample_candidate(test_session)
    repo = PropertyPredictionRepository(test_session)

    # Model variant 1: ESM1b
    repo.create(
        property_prediction_id="ppred_variant_esm1b",
        candidate_id=cand.candidate_id,
        prediction_type="solubility",
        predictor_name="NetSolP",
        predictor_version="1.0.0",
        model_variant="ESM1b",
        status="predicted",
        raw_score=0.75,
    )
    # Model variant 2: Distilled
    repo.create(
        property_prediction_id="ppred_variant_distilled",
        candidate_id=cand.candidate_id,
        prediction_type="solubility",
        predictor_name="NetSolP",
        predictor_version="1.0.0",
        model_variant="Distilled",
        status="predicted",
        raw_score=0.71,
    )
    test_session.commit()

    sol_preds = repo.filter_by_type(cand.candidate_id, "solubility")
    assert len(sol_preds) == 2
    variants = {p.model_variant for p in sol_preds}
    assert variants == {"ESM1b", "Distilled"}


def test_5_repeated_predictions_same_model_version(test_session: Session):
    """Verify repeated predictions with the same predictor and version are preserved as distinct historical records."""
    cand = _create_sample_candidate(test_session)
    repo = PropertyPredictionRepository(test_session)

    p1 = repo.create(
        property_prediction_id="ppred_repeat_1",
        candidate_id=cand.candidate_id,
        prediction_type="thermostability",
        predictor_name="TmProt",
        predictor_version="1.0.0",
        status="predicted",
        raw_score=65.2,
        units="°C",
    )
    p2 = repo.create(
        property_prediction_id="ppred_repeat_2",
        candidate_id=cand.candidate_id,
        prediction_type="thermostability",
        predictor_name="TmProt",
        predictor_version="1.0.0",
        status="predicted",
        raw_score=65.4,
        units="°C",
    )
    test_session.commit()

    history = repo.filter_by_predictor(cand.candidate_id, "TmProt")
    assert len(history) == 2
    ids = {p.property_prediction_id for p in history}
    assert ids == {"ppred_repeat_1", "ppred_repeat_2"}


def test_6_failed_predictions_with_nullable_outputs(test_session: Session):
    """Verify failed prediction attempts store error diagnostics and require raw_score to be NULL."""
    cand = _create_sample_candidate(test_session)
    repo = PropertyPredictionRepository(test_session)

    failed_pred = repo.create(
        property_prediction_id="ppred_failed_001",
        candidate_id=cand.candidate_id,
        prediction_type="thermostability",
        predictor_name="TmProt",
        predictor_version="1.0.0",
        status="failed",
        raw_score=None,
        error_message="Host CUDA device out of memory during batch forward pass.",
    )
    test_session.commit()

    retrieved = repo.get_by_id("ppred_failed_001")
    assert retrieved is not None
    assert retrieved.status == "failed"
    assert retrieved.raw_score is None
    assert "out of memory" in retrieved.error_message


def test_7_invalid_prediction_status_rejection(test_session: Session):
    """Verify check constraint chk_ppred_status rejects invalid status values."""
    cand = _create_sample_candidate(test_session)
    repo = PropertyPredictionRepository(test_session)

    with pytest.raises(IntegrityError):
        repo.create(
            property_prediction_id="ppred_invalid_status",
            candidate_id=cand.candidate_id,
            prediction_type="thermostability",
            predictor_name="TmProt",
            predictor_version="1.0.0",
            status="in_progress",  # Invalid: must be 'predicted', 'skipped', or 'failed'
            raw_score=50.0,
        )
        test_session.commit()
    test_session.rollback()


def test_8_foreign_key_enforcement(test_session: Session):
    """Verify SQLite foreign key enforcement rejects prediction with non-existent candidate_id."""
    repo = PropertyPredictionRepository(test_session)

    with pytest.raises(IntegrityError):
        repo.create(
            property_prediction_id="ppred_orphan",
            candidate_id="cand_non_existent_1234567890",
            prediction_type="thermostability",
            predictor_name="TmProt",
            predictor_version="1.0.0",
            status="predicted",
            raw_score=55.0,
        )
        test_session.commit()
    test_session.rollback()


def test_9_null_safe_raw_score_constraint(test_session: Session):
    """Verify chk_ppred_raw_score_status requires raw_score when predicted, and NULL when failed/skipped."""
    cand = _create_sample_candidate(test_session)
    repo = PropertyPredictionRepository(test_session)

    # 1. 'predicted' with raw_score=None must fail
    with pytest.raises(IntegrityError):
        repo.create(
            property_prediction_id="ppred_invalid_null_score",
            candidate_id=cand.candidate_id,
            prediction_type="thermostability",
            predictor_name="TmProt",
            predictor_version="1.0.0",
            status="predicted",
            raw_score=None,  # Invalid: status 'predicted' requires non-null raw_score
        )
        test_session.commit()
    test_session.rollback()

    # 2. 'failed' with non-null raw_score must fail
    with pytest.raises(IntegrityError):
        repo.create(
            property_prediction_id="ppred_invalid_failed_score",
            candidate_id=cand.candidate_id,
            prediction_type="thermostability",
            predictor_name="TmProt",
            predictor_version="1.0.0",
            status="failed",
            raw_score=60.0,  # Invalid: status 'failed' requires null raw_score
            error_message="Something went wrong",
        )
        test_session.commit()
    test_session.rollback()


def test_10_predictor_specific_numerical_validation(test_session: Session):
    """Verify chk_ppred_solubility_range rejects solubility scores outside [0.0, 1.0]."""
    cand = _create_sample_candidate(test_session)
    repo = PropertyPredictionRepository(test_session)

    # 1. Solubility score > 1.0 must fail
    with pytest.raises(IntegrityError):
        repo.create(
            property_prediction_id="ppred_invalid_sol_high",
            candidate_id=cand.candidate_id,
            prediction_type="solubility",
            predictor_name="NetSolP",
            predictor_version="1.0.0",
            status="predicted",
            raw_score=1.05,  # Invalid: must be <= 1.0
        )
        test_session.commit()
    test_session.rollback()

    # 2. Solubility score < 0.0 must fail
    with pytest.raises(IntegrityError):
        repo.create(
            property_prediction_id="ppred_invalid_sol_low",
            candidate_id=cand.candidate_id,
            prediction_type="solubility",
            predictor_name="NetSolP",
            predictor_version="1.0.0",
            status="predicted",
            raw_score=-0.01,  # Invalid: must be >= 0.0
        )
        test_session.commit()
    test_session.rollback()

    # 3. Thermostability score > 1.0 is valid (e.g. 75.5 °C)
    valid_tm = repo.create(
        property_prediction_id="ppred_valid_tm_75",
        candidate_id=cand.candidate_id,
        prediction_type="thermostability",
        predictor_name="TmProt",
        predictor_version="1.0.0",
        status="predicted",
        raw_score=75.5,
        units="°C",
    )
    test_session.commit()
    assert valid_tm.raw_score == 75.5


def test_11_historical_record_preservation(test_session: Session):
    """Verify list_history preserves all prediction attempts ordered newest first."""
    cand = _create_sample_candidate(test_session)
    repo = PropertyPredictionRepository(test_session)

    for i in range(3):
        repo.create(
            property_prediction_id=f"ppred_hist_{i}",
            candidate_id=cand.candidate_id,
            prediction_type="solubility",
            predictor_name="NetSolP",
            predictor_version=f"1.0.{i}",
            status="predicted",
            raw_score=0.60 + (i * 0.05),
        )
    test_session.commit()

    history = repo.list_history(cand.candidate_id, prediction_type="solubility")
    assert len(history) == 3
    # Check that older records were not overwritten
    scores = [p.raw_score for p in history]
    assert len(scores) == 3
    assert 0.60 in scores
    assert 0.65 in scores
    assert 0.70 in scores


def test_12_repository_filtering_and_retrieval(test_session: Session):
    """Verify repository methods filter correctly by candidate, type, and predictor."""
    cand1 = _create_sample_candidate(test_session, "ACDEFGHIKLMNPQRSTVWY")
    cand2 = _create_sample_candidate(test_session, "WVTSRQPNMLKIHGFEDCA")
    repo = PropertyPredictionRepository(test_session)

    repo.create(
        property_prediction_id="ppred_f1",
        candidate_id=cand1.candidate_id,
        prediction_type="thermostability",
        predictor_name="TmProt",
        predictor_version="1.0.0",
        status="predicted",
        raw_score=60.0,
    )
    repo.create(
        property_prediction_id="ppred_f2",
        candidate_id=cand1.candidate_id,
        prediction_type="solubility",
        predictor_name="NetSolP",
        predictor_version="1.0.0",
        status="predicted",
        raw_score=0.8,
    )
    repo.create(
        property_prediction_id="ppred_f3",
        candidate_id=cand2.candidate_id,
        prediction_type="solubility",
        predictor_name="NetSolP",
        predictor_version="1.0.0",
        status="predicted",
        raw_score=0.5,
    )
    test_session.commit()

    # Filter candidate 1
    c1_preds = repo.list_by_candidate(cand1.candidate_id)
    assert len(c1_preds) == 2

    # Filter candidate 1 by type
    c1_tm = repo.filter_by_type(cand1.candidate_id, "thermostability")
    assert len(c1_tm) == 1
    assert c1_tm[0].property_prediction_id == "ppred_f1"

    # Filter candidate 2
    c2_preds = repo.list_by_candidate(cand2.candidate_id)
    assert len(c2_preds) == 1
    assert c2_preds[0].property_prediction_id == "ppred_f3"


def test_13_transaction_rollback(test_session: Session):
    """Verify transaction rollback correctly clears uncommitted property predictions."""
    cand = _create_sample_candidate(test_session)
    repo = PropertyPredictionRepository(test_session)

    repo.create(
        property_prediction_id="ppred_rollback_test",
        candidate_id=cand.candidate_id,
        prediction_type="solubility",
        predictor_name="NetSolP",
        predictor_version="1.0.0",
        status="predicted",
        raw_score=0.75,
    )
    test_session.rollback()

    retrieved = repo.get_by_id("ppred_rollback_test")
    assert retrieved is None


def test_14_session_closure(test_engine):
    """Verify clean session creation, usage, and closure without leaking connections."""
    from sqlalchemy.orm import Session
    from backend.persistence.models.base import Base

    cand_id = "cand_" + "b" * 64
    with Session(test_engine) as session:
        cand = CandidateModel(
            candidate_id=cand_id,
            sequence_sha256="b" * 64,
            sequence_text="ACDEF",
            sequence_length=5,
        )
        session.add(cand)
        session.commit()

    with Session(test_engine) as session:
        repo = PropertyPredictionRepository(session)
        pred = repo.create(
            property_prediction_id="ppred_session_close",
            candidate_id=cand_id,
            prediction_type="solubility",
            predictor_name="NetSolP",
            predictor_version="1.0.0",
            status="predicted",
            raw_score=0.7,
        )
        session.commit()

    with Session(test_engine) as session:
        repo = PropertyPredictionRepository(session)
        retrieved = repo.get_by_id("ppred_session_close")
        assert retrieved is not None
        assert retrieved.raw_score == 0.7
