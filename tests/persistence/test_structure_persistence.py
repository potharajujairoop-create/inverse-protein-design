"""Focused tests for StructurePredictionModel and StructurePredictionRepository."""

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.persistence.models.generation import CandidateModel
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.repositories.candidate_repo import CandidateRepository
from backend.persistence.repositories.structure_repo import StructurePredictionRepository


def _create_sample_candidate(session: Session, seq: str = "ACDEFGHIKLMNPQRSTVWY") -> CandidateModel:
    """Helper to insert a valid candidate."""
    repo = CandidateRepository(session)
    cand, _ = repo.create_or_get(seq)
    session.commit()
    return cand


def test_1_successful_structural_record_creation(test_session: Session):
    """Verify successful persistence of a structural prediction record."""
    cand = _create_sample_candidate(test_session)
    repo = StructurePredictionRepository(test_session)

    pred = repo.create(
        prediction_id="spred_esmfold_001",
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        checkpoint_version="esmfold_v1",
        prediction_parameters={"num_recycles": 4},
        status="completed",
        output_structure_path="data/structures/spred_esmfold_001.pdb",
        output_structure_format="pdb",
        structure_file_sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        mean_plddt=87.5,
        confidence_provenance="adapter_verified",
        has_pae=True,
        pae_matrix_path="data/structures/spred_esmfold_001_pae.json",
        is_mock=False,
    )
    test_session.commit()

    retrieved = repo.get_by_id("spred_esmfold_001")
    assert retrieved is not None
    assert retrieved.candidate_id == cand.candidate_id
    assert retrieved.predictor_name == "ESMFold"
    assert retrieved.predictor_version == "1.0.3"
    assert retrieved.status == "completed"
    assert retrieved.output_structure_path == "data/structures/spred_esmfold_001.pdb"
    assert retrieved.output_structure_format == "pdb"
    assert retrieved.mean_plddt == 87.5
    assert retrieved.has_pae is True


def test_2_multiple_predictions_for_one_candidate(test_session: Session):
    """Verify one candidate can hold multiple structural predictions."""
    cand = _create_sample_candidate(test_session)
    repo = StructurePredictionRepository(test_session)

    repo.create(
        prediction_id="spred_multi_1",
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        status="completed",
        output_structure_path="data/structures/spred_multi_1.pdb",
        output_structure_format="pdb",
    )
    repo.create(
        prediction_id="spred_multi_2",
        candidate_id=cand.candidate_id,
        predictor_name="AlphaFold2",
        predictor_version="2.3.1",
        status="completed",
        output_structure_path="data/structures/spred_multi_2.pdb",
        output_structure_format="pdb",
    )
    test_session.commit()

    records = repo.list_by_candidate(cand.candidate_id)
    assert len(records) == 2


def test_3_different_predictors_for_one_candidate(test_session: Session):
    """Verify different predictors can predict the same candidate and be filtered."""
    cand = _create_sample_candidate(test_session)
    repo = StructurePredictionRepository(test_session)

    repo.create(
        prediction_id="spred_diff_1",
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        status="completed",
        output_structure_path="data/structures/1.pdb",
        output_structure_format="pdb",
    )
    repo.create(
        prediction_id="spred_diff_2",
        candidate_id=cand.candidate_id,
        predictor_name="ColabFold",
        predictor_version="1.5.2",
        status="completed",
        output_structure_path="data/structures/2.pdb",
        output_structure_format="pdb",
    )
    test_session.commit()

    esm = repo.filter_by_predictor(cand.candidate_id, "ESMFold")
    colab = repo.filter_by_predictor(cand.candidate_id, "ColabFold")
    assert len(esm) == 1
    assert esm[0].prediction_id == "spred_diff_1"
    assert len(colab) == 1
    assert colab[0].prediction_id == "spred_diff_2"


def test_4_different_parameter_configurations(test_session: Session):
    """Verify predictions with different parameter sets are preserved distinctly."""
    cand = _create_sample_candidate(test_session)
    repo = StructurePredictionRepository(test_session)

    p1 = repo.create(
        prediction_id="spred_params_1",
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        prediction_parameters={"num_recycles": 1},
        status="completed",
        output_structure_path="data/structures/p1.pdb",
        output_structure_format="pdb",
    )
    p2 = repo.create(
        prediction_id="spred_params_2",
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        prediction_parameters={"num_recycles": 4},
        status="completed",
        output_structure_path="data/structures/p2.pdb",
        output_structure_format="pdb",
    )
    test_session.commit()

    assert p1.prediction_parameters["num_recycles"] == 1
    assert p2.prediction_parameters["num_recycles"] == 4


def test_5_repeated_attempts_same_predictor_and_parameters(test_session: Session):
    """Verify repeated executions with same model & parameters do not collide."""
    cand = _create_sample_candidate(test_session)
    repo = StructurePredictionRepository(test_session)

    repo.create(
        prediction_id="spred_repeat_1",
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        prediction_parameters={"seed": 42},
        status="completed",
        output_structure_path="data/structures/r1.pdb",
        output_structure_format="pdb",
    )
    repo.create(
        prediction_id="spred_repeat_2",
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        prediction_parameters={"seed": 42},
        status="completed",
        output_structure_path="data/structures/r2.pdb",
        output_structure_format="pdb",
    )
    test_session.commit()

    records = repo.list_by_candidate(cand.candidate_id)
    assert len(records) == 2


def test_6_pending_prediction_without_artifacts(test_session: Session):
    """Verify pending predictions are valid without artifact paths or hashes."""
    cand = _create_sample_candidate(test_session)
    repo = StructurePredictionRepository(test_session)

    pred = repo.create(
        prediction_id="spred_pending_01",
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        status="pending",
    )
    test_session.commit()

    retrieved = repo.get_by_id("spred_pending_01")
    assert retrieved is not None
    assert retrieved.status == "pending"
    assert retrieved.output_structure_path is None
    assert retrieved.structure_file_sha256 is None


def test_7_failed_prediction_without_artifacts(test_session: Session):
    """Verify failed predictions are valid without artifacts and preserve error messages."""
    cand = _create_sample_candidate(test_session)
    repo = StructurePredictionRepository(test_session)

    pred = repo.create(
        prediction_id="spred_failed_01",
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        status="failed",
        error_message="CUDA out of memory during ESMFold forward pass",
    )
    test_session.commit()

    retrieved = repo.get_by_id("spred_failed_01")
    assert retrieved is not None
    assert retrieved.status == "failed"
    assert retrieved.output_structure_path is None
    assert "CUDA out of memory" in retrieved.error_message


def test_8_completed_prediction_with_valid_artifact_metadata(test_session: Session):
    """Verify completed predictions require artifact path and format."""
    cand = _create_sample_candidate(test_session)
    repo = StructurePredictionRepository(test_session)

    # Missing output_structure_path for completed status must fail DB check
    with pytest.raises(IntegrityError):
        repo.create(
            prediction_id="spred_comp_invalid",
            candidate_id=cand.candidate_id,
            predictor_name="ESMFold",
            predictor_version="1.0.3",
            status="completed",
            output_structure_path=None,  # Invalid for completed
            output_structure_format="pdb",
        )
        test_session.commit()
    test_session.rollback()


def test_9_invalid_status_rejection(test_session: Session):
    """Verify SQLite rejects invalid lifecycle status."""
    cand = _create_sample_candidate(test_session)
    repo = StructurePredictionRepository(test_session)

    with pytest.raises(IntegrityError):
        repo.create(
            prediction_id="spred_bad_status",
            candidate_id=cand.candidate_id,
            predictor_name="ESMFold",
            predictor_version="1.0.3",
            status="in_progress",  # Invalid, must be pending/running/completed/failed/cancelled
        )
        test_session.commit()
    test_session.rollback()


def test_10_null_safe_pending_running_no_artifacts(test_session: Session):
    """Verify pending and running predictions cannot have output artifacts set."""
    cand = _create_sample_candidate(test_session)
    repo = StructurePredictionRepository(test_session)

    with pytest.raises(IntegrityError):
        repo.create(
            prediction_id="spred_pending_bad",
            candidate_id=cand.candidate_id,
            predictor_name="ESMFold",
            predictor_version="1.0.3",
            status="pending",
            output_structure_path="premature.pdb",
        )
        test_session.commit()
    test_session.rollback()


def test_11_invalid_sha256_format_rejection(test_session: Session):
    """Verify malformed SHA-256 strings are rejected by database check constraint."""
    cand = _create_sample_candidate(test_session)
    repo = StructurePredictionRepository(test_session)

    # Not 64 hex chars
    with pytest.raises(IntegrityError):
        repo.create(
            prediction_id="spred_bad_sha",
            candidate_id=cand.candidate_id,
            predictor_name="ESMFold",
            predictor_version="1.0.3",
            status="completed",
            output_structure_path="valid.pdb",
            output_structure_format="pdb",
            structure_file_sha256="not_a_valid_sha256_hash",
        )
        test_session.commit()
    test_session.rollback()


def test_12_foreign_key_enforcement(test_session: Session):
    """Verify predictions referencing nonexistent candidate_id are rejected."""
    repo = StructurePredictionRepository(test_session)

    with pytest.raises(IntegrityError):
        repo.create(
            prediction_id="spred_fk_violation",
            candidate_id="cand_nonexistent_sequence_hash_value_12345",
            predictor_name="ESMFold",
            predictor_version="1.0.3",
            status="pending",
        )
        test_session.commit()
    test_session.rollback()


def test_13_candidate_deletion_restricted_when_predictions_exist(test_session: Session):
    """Verify candidate cannot be deleted when structural predictions exist (ON DELETE RESTRICT)."""
    cand = _create_sample_candidate(test_session)
    repo = StructurePredictionRepository(test_session)

    repo.create(
        prediction_id="spred_restrict_01",
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        status="pending",
    )
    test_session.commit()

    with pytest.raises(IntegrityError):
        test_session.delete(cand)
        test_session.commit()
    test_session.rollback()


def test_14_multiple_confidence_metadata_combinations(test_session: Session):
    """Verify various valid combinations of confidence fields (pLDDT, PAE)."""
    cand = _create_sample_candidate(test_session)
    repo = StructurePredictionRepository(test_session)

    # Case A: pLDDT only
    pA = repo.create(
        prediction_id="spred_conf_A",
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        status="completed",
        output_structure_path="A.pdb",
        output_structure_format="pdb",
        mean_plddt=82.0,
        confidence_provenance="adapter_verified",
        has_pae=False,
    )

    # Case B: pLDDT + PAE
    pB = repo.create(
        prediction_id="spred_conf_B",
        candidate_id=cand.candidate_id,
        predictor_name="AlphaFold2",
        predictor_version="2.3.1",
        status="completed",
        output_structure_path="B.pdb",
        output_structure_format="pdb",
        mean_plddt=91.4,
        confidence_provenance="adapter_verified",
        has_pae=True,
        pae_matrix_path="B_pae.json",
    )

    # Case C: No confidence metrics (heuristic / mock)
    pC = repo.create(
        prediction_id="spred_conf_C",
        candidate_id=cand.candidate_id,
        predictor_name="MockPredictor",
        predictor_version="1.0.0",
        status="completed",
        output_structure_path="C.pdb",
        output_structure_format="pdb",
        mean_plddt=None,
        confidence_provenance=None,
        has_pae=False,
        is_mock=True,
    )
    test_session.commit()

    assert pA.has_pae is False
    assert pB.has_pae is True
    assert pC.mean_plddt is None


def test_15_repository_retrieval_by_prediction_id(test_session: Session):
    """Verify retrieval by prediction ID and non-existent ID behavior."""
    cand = _create_sample_candidate(test_session)
    repo = StructurePredictionRepository(test_session)

    repo.create(
        prediction_id="spred_find_me",
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        status="pending",
    )
    test_session.commit()

    found = repo.get_by_id("spred_find_me")
    assert found is not None
    assert found.prediction_id == "spred_find_me"

    not_found = repo.get_by_id("spred_nonexistent")
    assert not_found is None


def test_16_candidate_specific_history(test_session: Session):
    """Verify list_by_candidate isolates predictions belonging strictly to target candidate."""
    cand1 = _create_sample_candidate(test_session, seq="ACDEFGHIKLMNPQRSTVWY")
    cand2 = _create_sample_candidate(test_session, seq="YWVTSRQPNMLKIHGFEDCA")
    repo = StructurePredictionRepository(test_session)

    repo.create(
        prediction_id="spred_c1_1",
        candidate_id=cand1.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        status="pending",
    )
    repo.create(
        prediction_id="spred_c2_1",
        candidate_id=cand2.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        status="pending",
    )
    test_session.commit()

    c1_preds = repo.list_by_candidate(cand1.candidate_id)
    c2_preds = repo.list_by_candidate(cand2.candidate_id)
    assert len(c1_preds) == 1
    assert c1_preds[0].prediction_id == "spred_c1_1"
    assert len(c2_preds) == 1
    assert c2_preds[0].prediction_id == "spred_c2_1"


def test_17_predictor_and_status_filtering(test_session: Session):
    """Verify repository filtering by status and predictor name."""
    cand = _create_sample_candidate(test_session)
    repo = StructurePredictionRepository(test_session)

    repo.create(
        prediction_id="spred_stat_1",
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        status="pending",
    )
    repo.create(
        prediction_id="spred_stat_2",
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        status="completed",
        output_structure_path="s.pdb",
        output_structure_format="pdb",
    )
    test_session.commit()

    pending = repo.filter_by_status(cand.candidate_id, "pending")
    completed = repo.filter_by_status(cand.candidate_id, "completed")
    assert len(pending) == 1
    assert pending[0].prediction_id == "spred_stat_1"
    assert len(completed) == 1
    assert completed[0].prediction_id == "spred_stat_2"


def test_18_deterministic_history_ordering(test_session: Session):
    """Verify list_history returns newest predictions first without mutating records."""
    cand = _create_sample_candidate(test_session)
    repo = StructurePredictionRepository(test_session)

    repo.create(
        prediction_id="spred_hist_1",
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        status="pending",
    )
    repo.create(
        prediction_id="spred_hist_2",
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        status="pending",
    )
    test_session.commit()

    history = repo.list_history(cand.candidate_id)
    assert len(history) == 2
    # Reverse chronological: spred_hist_2 before spred_hist_1
    assert history[0].prediction_id == "spred_hist_2"
    assert history[1].prediction_id == "spred_hist_1"


def test_19_transaction_rollback(test_session: Session):
    """Verify uncommitted predictions are cleaned up upon session rollback."""
    cand = _create_sample_candidate(test_session)
    repo = StructurePredictionRepository(test_session)

    repo.create(
        prediction_id="spred_rollback_01",
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        status="pending",
    )
    test_session.rollback()

    assert repo.get_by_id("spred_rollback_01") is None


def test_20_session_closure(test_engine):
    """Verify session isolation and query execution after fresh session creation."""
    from backend.persistence.session import create_session_factory
    SessionFactory = create_session_factory(test_engine)

    with SessionFactory() as session1:
        cand = _create_sample_candidate(session1)
        repo1 = StructurePredictionRepository(session1)
        repo1.create(
            prediction_id="spred_session_close",
            candidate_id=cand.candidate_id,
            predictor_name="ESMFold",
            predictor_version="1.0.3",
            status="pending",
        )
        session1.commit()

    # Query in independent session
    with SessionFactory() as session2:
        repo2 = StructurePredictionRepository(session2)
        record = repo2.get_by_id("spred_session_close")
        assert record is not None
        assert record.prediction_id == "spred_session_close"


def test_21_existing_property_and_generation_persistence_regression(test_session: Session):
    """Verify coexistence of GenerationModel, CandidateModel, PropertyPredictionModel, and StructurePredictionModel."""
    from backend.persistence.models.generation import GenerationModel
    from backend.persistence.models.property import PropertyPredictionModel
    from backend.persistence.repositories.generation_repo import GenerationRepository
    from backend.persistence.repositories.property_repo import PropertyPredictionRepository

    cand = _create_sample_candidate(test_session)

    # 1. Generation provenance
    gen_repo = GenerationRepository(test_session)
    gen = gen_repo.create("gen_test_coexist", "test_coexist")
    gen_repo.add_provenance(
        provenance_id="prov_coexist_01",
        generation_id=gen.generation_id,
        candidate_id=cand.candidate_id,
        generator_name="esmif1",
        attempt_number=1,
        model_name="esmif1_model",
        model_version="1.0",
    )

    # 2. Property prediction
    prop_repo = PropertyPredictionRepository(test_session)
    prop_repo.create(
        property_prediction_id="ppred_coexist_01",
        candidate_id=cand.candidate_id,
        prediction_type="thermostability",
        predictor_name="TmProt",
        predictor_version="1.0.0",
        status="predicted",
        raw_score=62.4,
    )

    # 3. Structure prediction
    struct_repo = StructurePredictionRepository(test_session)
    struct_repo.create(
        prediction_id="spred_coexist_01",
        candidate_id=cand.candidate_id,
        predictor_name="ESMFold",
        predictor_version="1.0.3",
        status="completed",
        output_structure_path="coexist.pdb",
        output_structure_format="pdb",
        mean_plddt=84.5,
    )

    test_session.commit()

    # Query candidate with both relationships
    candidate_loaded = test_session.get(CandidateModel, cand.candidate_id)
    assert len(candidate_loaded.provenance_records) == 1
    assert len(candidate_loaded.property_predictions) == 1
    assert len(candidate_loaded.structure_predictions) == 1
    assert candidate_loaded.structure_predictions[0].prediction_id == "spred_coexist_01"
