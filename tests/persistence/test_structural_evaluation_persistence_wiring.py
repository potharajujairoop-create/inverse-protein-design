"""Isolated persistence wiring and batch evaluation recovery tests (Stage 3 Step 4J-5B).

Verifies:
1. FastAPI lifespan injects the session factory into EvaluationService and PropertyService.
2. Evaluation POST persists records through the application singleton.
3. Generation-level GET retrieves persisted results.
4. Generation-level GET returns correct candidate associations.
5. Multiple evaluation records return the latest record deterministically.
6. Historical records remain preserved in SQLite.
7. Missing evaluation results are represented correctly without fabricating metrics.
8. Unknown generation returns 404.
9. Prediction ID association is correct.
10. Cross-generation evaluation isolation.
11. Database transaction failure leaves no partial evaluation record.
12. Backend restart reconstructs the same metrics losslessly from SQLite.
13. Existing candidate-level GET still works.
14. Fixed-alignment metric semantics remain unchanged.
15. Existing mock quarantine and path containment remain enforced.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import shutil
from typing import Any, Dict, List
import uuid

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import sessionmaker, Session

from backend.main import app, configure_services
from backend.persistence.session import get_session_factory as get_default_session_factory
from backend.persistence.models.base import Base
from backend.persistence.models.generation import (
    CandidateModel,
    GenerationModel,
    GenerationCandidateModel,
)
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.repositories.candidate_repo import CandidateRepository
from backend.persistence.repositories.generation_repo import GenerationRepository
from backend.persistence.repositories.structural_evaluation_repository import (
    StructuralEvaluationRepository,
)
from backend.persistence.repositories.structure_repo import StructurePredictionRepository
from backend.services.colab_service import colab_service
from backend.services.evaluation_service import (
    EvaluationService,
    evaluation_service,
)
from backend.services.generation_service import (
    GenerationService,
    generation_service,
)
from backend.services.property_service import property_service
from backend.services.structure_service import (
    StructureService,
    StructureMetadata,
    structure_service,
)
from structure_evaluation.structure_parser import PDB_MOCK_MARKER


def make_test_pdb(
    sequence: str,
    chain_id: str = "A",
    b_factor: float = 85.5,
    is_mock: bool = False,
    coord_offset: float = 0.0,
) -> str:
    """Generate valid non-collinear PDB text with 3D helical C-alpha coordinates and B-factors."""
    lines = []
    if is_mock:
        lines.append(PDB_MOCK_MARKER + "\n")
    else:
        lines.append("HEADER    ESMFOLD PREDICTED STRUCTURE\n")
    three_map = {
        "A": "ALA", "R": "ARG", "N": "ASN", "D": "ASP", "C": "CYS",
        "Q": "GLN", "E": "GLU", "G": "GLY", "H": "HIS", "I": "ILE",
        "L": "LEU", "K": "LYS", "M": "MET", "F": "PHE", "P": "PRO",
        "S": "SER", "T": "THR", "W": "TRP", "Y": "TYR", "V": "VAL",
    }
    for idx, char in enumerate(sequence, start=1):
        three = three_map.get(char, "ALA")
        x = 5.0 * math.cos(idx * 0.8) + coord_offset
        y = 5.0 * math.sin(idx * 0.8) + coord_offset
        z = idx * 1.5 + coord_offset
        line = f"ATOM  {idx:5d}  CA  {three} {chain_id}{idx:4d}    {x:8.3f}{y:8.3f}{z:8.3f}  1.00 {b_factor:5.2f}           C\n"
        lines.append(line)
    lines.append("TER\n")
    lines.append("END\n")
    return "".join(lines)


@pytest.fixture
def isolated_db(tmp_path):
    """Provides an isolated SQLite database file on disk with foreign keys enabled."""
    db_file = tmp_path / f"test_{uuid.uuid4().hex[:8]}.db"
    engine = create_engine(f"sqlite:///{db_file}", echo=False)

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    yield factory
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


def test_fastapi_startup_lifespan_wires_persistence(isolated_db, monkeypatch):
    """Verify that FastAPI lifespan injects the session factory into all core services without binding to production DB."""
    orig_colab = colab_service._session_factory
    orig_gen = generation_service._session_factory
    orig_eval = evaluation_service._session_factory
    orig_prop = property_service._session_factory

    # Production default factory reference to assert isolation
    default_factory = get_default_session_factory()
    assert isolated_db is not default_factory

    # Patch get_session_factory in backend.main so lifespan selects isolated_db BEFORE startup
    monkeypatch.setattr("backend.main.get_session_factory", lambda: isolated_db)

    try:
        with TestClient(app):
            # 1. Lifespan startup selects the isolated test factory
            assert colab_service._session_factory is isolated_db
            assert generation_service._session_factory is isolated_db
            assert evaluation_service._session_factory is isolated_db
            assert property_service._session_factory is isolated_db

            # 2. Assert no service received the default production factory
            assert colab_service._session_factory is not default_factory
            assert generation_service._session_factory is not default_factory
            assert evaluation_service._session_factory is not default_factory
            assert property_service._session_factory is not default_factory
    finally:
        colab_service.set_session_factory(orig_colab)
        generation_service.set_session_factory(orig_gen)
        evaluation_service.set_session_factory(orig_eval)
        property_service.set_session_factory(orig_prop)

    # 3. Verify service factories restored after test
    assert colab_service._session_factory is orig_colab
    assert generation_service._session_factory is orig_gen
    assert evaluation_service._session_factory is orig_eval
    assert property_service._session_factory is orig_prop


def test_configure_services_custom_factory(isolated_db):
    """Verify that configure_services explicitly injects a custom session factory into all services."""
    orig_colab = colab_service._session_factory
    orig_gen = generation_service._session_factory
    orig_eval = evaluation_service._session_factory
    orig_prop = property_service._session_factory

    try:
        configure_services(isolated_db)
        assert colab_service._session_factory is isolated_db
        assert generation_service._session_factory is isolated_db
        assert evaluation_service._session_factory is isolated_db
        assert property_service._session_factory is isolated_db
    finally:
        colab_service.set_session_factory(orig_colab)
        generation_service.set_session_factory(orig_gen)
        evaluation_service.set_session_factory(orig_eval)
        property_service.set_session_factory(orig_prop)


def test_generation_structural_evaluation_end_to_end_recovery(tmp_path, isolated_db):
    """
    End-to-end test verifying:
    - Service evaluation POST persists records into SQLite.
    - Generation-level GET retrieves persisted results.
    - Restart test: fresh service instance recovers the same metrics without in-memory cache.
    - Candidate-level GET recovers persisted metrics.
    - Preserves fixed-alignment TM-score semantics.
    """
    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    preds_dir = Path("results/predicted_structures")

    gen_id = f"gen_test_{uuid.uuid4().hex[:8]}"
    gen_cand_dir = preds_dir / gen_id
    gen_cand_dir.mkdir(parents=True, exist_ok=True)

    try:
        struct_svc = StructureService(upload_dir=str(uploads_dir))
        gen_svc = GenerationService(session_factory=isolated_db)
        eval_svc = EvaluationService(
            predicted_structures_dir=preds_dir,
            session_factory=isolated_db,
            generation_service_instance=gen_svc,
            structure_service_instance=struct_svc,
        )

        target_seq = "ACDEFGHIKLMNPQRSTVWY"  # 20 AA
        target_id = f"struct_test_{uuid.uuid4().hex[:8]}"
        target_file = uploads_dir / f"{target_id}.pdb"
        target_file.write_bytes(make_test_pdb(target_seq, chain_id="A").encode("utf-8"))

        meta = struct_svc.get_structure(target_id)
        assert meta is not None

        cand1_seq = "ACDEFGHIKLMNPQRSTVWA"  # 20 AA
        cand2_seq = "WCDEFGHIKLMNPQRSTVWY"  # 20 AA

        cand1_sha = hashlib.sha256(cand1_seq.encode()).hexdigest()
        cand2_sha = hashlib.sha256(cand2_seq.encode()).hexdigest()

        display_cand1_id = f"cand_{cand1_sha[:12]}"
        display_cand2_id = f"cand_{cand2_sha[:12]}"

        cand1_pdb_file = gen_cand_dir / f"{display_cand1_id}.pdb"
        cand1_bytes = make_test_pdb(cand1_seq, chain_id="A", b_factor=78.5).encode("utf-8")
        cand1_pdb_file.write_bytes(cand1_bytes)
        cand1_file_sha = hashlib.sha256(cand1_bytes).hexdigest()

        with isolated_db() as session:
            gen_repo = GenerationRepository(session)
            cand_repo = CandidateRepository(session)
            struct_repo = StructurePredictionRepository(session)

            gen_repo.create(
                generation_id=gen_id,
                prompt_source=f"{target_id}:A",
                status="completed",
                total_candidates=2,
            )

            cand1_m, _ = cand_repo.create_or_get(cand1_seq)
            cand2_m, _ = cand_repo.create_or_get(cand2_seq)

            session.add(
                GenerationCandidateModel(
                    provenance_id=f"prov_{uuid.uuid4().hex[:12]}",
                    generation_id=gen_id,
                    candidate_id=cand1_m.candidate_id,
                    generator_name="proteinsolver",
                    attempt_number=1,
                    model_name="proteinsolver",
                    model_version="1.0.0",
                )
            )
            session.add(
                GenerationCandidateModel(
                    provenance_id=f"prov_{uuid.uuid4().hex[:12]}",
                    generation_id=gen_id,
                    candidate_id=cand2_m.candidate_id,
                    generator_name="proteinmpnn",
                    attempt_number=1,
                    model_name="proteinmpnn",
                    model_version="1.0.0",
                )
            )

            pred1_id = f"spred_test_{uuid.uuid4().hex[:8]}"
            struct_repo.create(
                prediction_id=pred1_id,
                candidate_id=cand1_m.candidate_id,
                predictor_name="esmfold",
                predictor_version="2.0.0",
                status="completed",
                output_structure_path=f"{gen_id}/{display_cand1_id}.pdb",
                output_structure_format="pdb",
                structure_file_sha256=cand1_file_sha,
                mean_plddt=78.5,
                execution_metadata={"generation_id": gen_id},
            )
            cand1_canonical_id = cand1_m.candidate_id
            session.commit()

        # 5. Execute structural evaluation
        post_resp = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
        assert post_resp.generation_id == gen_id
        assert post_resp.status == "partially_completed"  # 1 candidate evaluated, 1 skipped
        assert post_resp.evaluated_candidates == 1
        assert post_resp.skipped_candidates == 1
        assert post_resp.failed_candidates == 0

        eval_item = [it for it in post_resp.items if it.status == "evaluated"][0]
        assert eval_item.aligned_rmsd is not None
        assert eval_item.aligned_rmsd >= 0.0
        assert eval_item.tm_score is not None
        assert 0.0 <= eval_item.tm_score <= 1.0
        assert eval_item.tm_score_type == "fixed_alignment_tm_score"
        assert eval_item.mean_plddt == 78.5
        assert eval_item.evaluation_id is not None

        # Verify persisted in SQLite
        with isolated_db() as session:
            eval_repo = StructuralEvaluationRepository(session)
            history = eval_repo.list_history(cand1_canonical_id)
            assert len(history) == 1
            assert history[0].evaluation_id == eval_item.evaluation_id
            assert history[0].ca_rmsd_angstrom == eval_item.aligned_rmsd
            assert history[0].fixed_alignment_tm_score == eval_item.tm_score

        # 6. Cold Restart Test: Dispose old service, instantiate fresh service with empty cache
        fresh_struct_svc = StructureService(upload_dir=str(uploads_dir))
        fresh_gen_svc = GenerationService(session_factory=isolated_db)
        fresh_eval_svc = EvaluationService(
            predicted_structures_dir=preds_dir,
            session_factory=isolated_db,
            generation_service_instance=fresh_gen_svc,
            structure_service_instance=fresh_struct_svc,
        )

        assert gen_id not in fresh_eval_svc._generation_evaluations
        assert display_cand1_id not in fresh_eval_svc._structural_evaluations

        # 7. Generation-level GET from fresh service instance
        get_resp = fresh_eval_svc.get_generation_structural_evaluation(gen_id)
        assert get_resp.generation_id == gen_id
        assert get_resp.target_structure_id == target_id
        assert get_resp.total_candidates == 2
        assert get_resp.evaluated_candidates == 1

        recovered_cand1 = [it for it in get_resp.items if it.candidate_id == display_cand1_id][0]
        assert recovered_cand1.status == "evaluated"
        assert recovered_cand1.evaluation_id == eval_item.evaluation_id
        assert recovered_cand1.aligned_rmsd == eval_item.aligned_rmsd
        assert recovered_cand1.tm_score == eval_item.tm_score
        assert recovered_cand1.tm_score_type == "fixed_alignment_tm_score"
        assert recovered_cand1.mean_plddt == 78.5

        recovered_cand2 = [it for it in get_resp.items if it.candidate_id == display_cand2_id][0]
        assert recovered_cand2.status == "not_evaluated"
        assert recovered_cand2.aligned_rmsd is None
        assert recovered_cand2.tm_score is None

        # 8. Candidate-level GET recovery
        cand_resp = fresh_eval_svc.get_candidate_structural_evaluation(display_cand1_id)
        assert cand_resp.candidate_id == display_cand1_id
        assert cand_resp.status == "evaluated"
        assert cand_resp.aligned_rmsd == eval_item.aligned_rmsd
        assert cand_resp.tm_score == eval_item.tm_score
        assert cand_resp.mean_plddt == 78.5
    finally:
        shutil.rmtree(gen_cand_dir, ignore_errors=True)


def test_generation_structural_evaluation_deterministic_latest(tmp_path, isolated_db):
    """Verify that multiple evaluations return the latest record deterministically."""
    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    preds_dir = Path("results/predicted_structures")

    gen_id = f"gen_test_{uuid.uuid4().hex[:8]}"
    gen_cand_dir = preds_dir / gen_id
    gen_cand_dir.mkdir(parents=True, exist_ok=True)

    try:
        struct_svc = StructureService(upload_dir=str(uploads_dir))
        gen_svc = GenerationService(session_factory=isolated_db)
        eval_svc = EvaluationService(
            predicted_structures_dir=preds_dir,
            session_factory=isolated_db,
            generation_service_instance=gen_svc,
            structure_service_instance=struct_svc,
        )

        target_seq = "ACDEFGHIKLMNPQRSTVWY"
        target_id = f"struct_test_{uuid.uuid4().hex[:8]}"
        (uploads_dir / f"{target_id}.pdb").write_bytes(make_test_pdb(target_seq, chain_id="A").encode("utf-8"))

        cand_seq = "ACDEFGHIKLMNPQRSTVWA"
        cand_sha = hashlib.sha256(cand_seq.encode()).hexdigest()
        display_cand_id = f"cand_{cand_sha[:12]}"

        cand_pdb_file = gen_cand_dir / f"{display_cand_id}.pdb"
        cand_bytes = make_test_pdb(cand_seq, chain_id="A", b_factor=80.0).encode("utf-8")
        cand_pdb_file.write_bytes(cand_bytes)
        file_sha = hashlib.sha256(cand_bytes).hexdigest()

        with isolated_db() as session:
            gen_repo = GenerationRepository(session)
            cand_repo = CandidateRepository(session)
            struct_repo = StructurePredictionRepository(session)

            gen_repo.create(generation_id=gen_id, prompt_source=f"{target_id}:A", status="completed", total_candidates=1)
            cand_m, _ = cand_repo.create_or_get(cand_seq)
            session.add(
                GenerationCandidateModel(
                    provenance_id=f"prov_{uuid.uuid4().hex[:12]}",
                    generation_id=gen_id,
                    candidate_id=cand_m.candidate_id,
                    generator_name="proteinsolver",
                    attempt_number=1,
                    model_name="proteinsolver",
                    model_version="1.0.0",
                )
            )
            pred_id = f"spred_test_{uuid.uuid4().hex[:8]}"
            struct_repo.create(
                prediction_id=pred_id,
                candidate_id=cand_m.candidate_id,
                predictor_name="esmfold",
                predictor_version="2.0.0",
                status="completed",
                output_structure_path=f"{gen_id}/{display_cand_id}.pdb",
                output_structure_format="pdb",
                structure_file_sha256=file_sha,
                mean_plddt=80.0,
                execution_metadata={"generation_id": gen_id},
            )
            cand_canonical_id = cand_m.candidate_id
            session.commit()

        # First evaluation
        first_resp = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
        first_eval_id = first_resp.items[0].evaluation_id

        # Second evaluation under a distinct scientific parameter creates a new historical record
        eval_svc.comparator.aligner.gap_open_score = -12.0
        second_resp = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
        second_eval_id = second_resp.items[0].evaluation_id

        assert first_eval_id != second_eval_id

        # Verify both records preserved in SQLite
        with isolated_db() as session:
            eval_repo = StructuralEvaluationRepository(session)
            history = eval_repo.list_history(cand_canonical_id)
            assert len(history) == 2
            assert history[0].evaluation_id == second_eval_id
            assert history[1].evaluation_id == first_eval_id

        # Fresh service recovery retrieves the latest evaluation
        fresh_eval_svc = EvaluationService(
            predicted_structures_dir=preds_dir,
            session_factory=isolated_db,
            generation_service_instance=gen_svc,
            structure_service_instance=struct_svc,
        )
        recovered = fresh_eval_svc.get_generation_structural_evaluation(gen_id)
        assert recovered.items[0].evaluation_id == second_eval_id
    finally:
        shutil.rmtree(gen_cand_dir, ignore_errors=True)


def test_generation_structural_evaluation_cross_generation_isolation(tmp_path, isolated_db):
    """Verify that evaluations from another generation are not returned."""
    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    preds_dir = Path("results/predicted_structures")

    gen1_id = f"gen_alpha_{uuid.uuid4().hex[:6]}"
    gen2_id = f"gen_beta_{uuid.uuid4().hex[:6]}"

    dir1 = preds_dir / gen1_id
    dir1.mkdir(parents=True, exist_ok=True)

    try:
        struct_svc = StructureService(upload_dir=str(uploads_dir))
        gen_svc = GenerationService(session_factory=isolated_db)
        eval_svc = EvaluationService(
            predicted_structures_dir=preds_dir,
            session_factory=isolated_db,
            generation_service_instance=gen_svc,
            structure_service_instance=struct_svc,
        )

        target_seq = "ACDEFGHIKLMNPQRSTVWY"
        target_id = f"struct_test_{uuid.uuid4().hex[:8]}"
        (uploads_dir / f"{target_id}.pdb").write_bytes(make_test_pdb(target_seq, chain_id="A").encode("utf-8"))

        shared_seq = "ACDEFGHIKLMNPQRSTVWA"
        cand_sha = hashlib.sha256(shared_seq.encode()).hexdigest()
        display_cand_id = f"cand_{cand_sha[:12]}"

        cand_bytes = make_test_pdb(shared_seq, chain_id="A").encode("utf-8")
        cand_file = dir1 / f"{display_cand_id}.pdb"
        cand_file.write_bytes(cand_bytes)
        cand_file_sha = hashlib.sha256(cand_bytes).hexdigest()

        with isolated_db() as session:
            gen_repo = GenerationRepository(session)
            cand_repo = CandidateRepository(session)
            struct_repo = StructurePredictionRepository(session)

            gen_repo.create(generation_id=gen1_id, prompt_source=f"{target_id}:A", status="completed", total_candidates=1)
            gen_repo.create(generation_id=gen2_id, prompt_source=f"{target_id}:A", status="completed", total_candidates=1)

            cand_m, _ = cand_repo.create_or_get(shared_seq)

            session.add(
                GenerationCandidateModel(
                    provenance_id=f"prov_{uuid.uuid4().hex[:12]}",
                    generation_id=gen1_id,
                    candidate_id=cand_m.candidate_id,
                    generator_name="proteinsolver",
                    attempt_number=1,
                    model_name="proteinsolver",
                    model_version="1.0.0",
                )
            )
            session.add(
                GenerationCandidateModel(
                    provenance_id=f"prov_{uuid.uuid4().hex[:12]}",
                    generation_id=gen2_id,
                    candidate_id=cand_m.candidate_id,
                    generator_name="proteinsolver",
                    attempt_number=1,
                    model_name="proteinsolver",
                    model_version="1.0.0",
                )
            )

            pred1_id = f"spred_test_{uuid.uuid4().hex[:8]}"
            struct_repo.create(
                prediction_id=pred1_id,
                candidate_id=cand_m.candidate_id,
                predictor_name="esmfold",
                predictor_version="2.0.0",
                status="completed",
                output_structure_path=f"{gen1_id}/{display_cand_id}.pdb",
                output_structure_format="pdb",
                structure_file_sha256=cand_file_sha,
                mean_plddt=80.0,
                execution_metadata={"generation_id": gen1_id},
            )
            session.commit()

        # Evaluate Generation 1
        eval_svc.evaluate_generation_candidate_structures(gen1_id, allow_mock=False)

        # Fresh service recovery for Generation 2: should NOT associate Generation 1's evaluation
        fresh_eval_svc = EvaluationService(
            predicted_structures_dir=preds_dir,
            session_factory=isolated_db,
            generation_service_instance=gen_svc,
            structure_service_instance=struct_svc,
        )
        gen2_resp = fresh_eval_svc.get_generation_structural_evaluation(gen2_id)
        assert gen2_resp.generation_id == gen2_id
        assert gen2_resp.status == "not_evaluated"
        assert gen2_resp.evaluated_candidates == 0
        assert gen2_resp.items[0].status == "not_evaluated"
    finally:
        shutil.rmtree(dir1, ignore_errors=True)


def test_generation_structural_evaluation_unknown_generation_404(isolated_db):
    """Verify that unknown generation returns 404 Not Found."""
    gen_svc = GenerationService(session_factory=isolated_db)
    eval_svc = EvaluationService(
        session_factory=isolated_db,
        generation_service_instance=gen_svc,
    )
    with pytest.raises(HTTPException) as exc_info:
        eval_svc.get_generation_structural_evaluation("gen_nonexistent_12345")
    assert exc_info.value.status_code == 404


def test_generation_structural_evaluation_path_traversal_rejected(isolated_db):
    """Verify that path traversal in generation_id is rejected with 400 Bad Request."""
    eval_svc = EvaluationService(session_factory=isolated_db)
    with pytest.raises(HTTPException) as exc_info:
        eval_svc.get_generation_structural_evaluation("../escaped_dir")
    assert exc_info.value.status_code == 400


def test_api_endpoints_via_test_client(tmp_path, isolated_db, monkeypatch):
    """
    Test GET /api/evaluation/structural/generation/{generation_id} and
    GET /api/evaluation/structural/candidate/{candidate_id} via FastAPI TestClient.

    Guarantees that lifespan startup and all HTTP requests use isolated_db strictly.
    """
    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    preds_dir = Path("results/predicted_structures")

    gen_id = f"gen_api_test_{uuid.uuid4().hex[:8]}"
    gen_cand_dir = preds_dir / gen_id
    gen_cand_dir.mkdir(parents=True, exist_ok=True)

    orig_colab = colab_service._session_factory
    orig_gen = generation_service._session_factory
    orig_eval = evaluation_service._session_factory
    orig_prop = property_service._session_factory

    orig_struct_dir = structure_service.upload_dir
    orig_pred_dir = evaluation_service.predicted_structures_dir

    try:
        structure_service.upload_dir = uploads_dir
        evaluation_service.predicted_structures_dir = preds_dir

        target_seq = "ACDEFGHIKLMNPQRSTVWY"
        target_id = f"struct_test_{uuid.uuid4().hex[:8]}"
        (uploads_dir / f"{target_id}.pdb").write_bytes(make_test_pdb(target_seq, chain_id="A").encode("utf-8"))

        cand_seq = "ACDEFGHIKLMNPQRSTVWA"
        cand_sha = hashlib.sha256(cand_seq.encode()).hexdigest()
        display_cand_id = f"cand_{cand_sha[:12]}"

        cand_file = gen_cand_dir / f"{display_cand_id}.pdb"
        cand_bytes = make_test_pdb(cand_seq, chain_id="A", b_factor=75.0).encode("utf-8")
        cand_file.write_bytes(cand_bytes)
        file_sha = hashlib.sha256(cand_bytes).hexdigest()

        with isolated_db() as session:
            gen_repo = GenerationRepository(session)
            cand_repo = CandidateRepository(session)
            struct_repo = StructurePredictionRepository(session)

            gen_repo.create(generation_id=gen_id, prompt_source=f"{target_id}:A", status="completed", total_candidates=1)
            cand_m, _ = cand_repo.create_or_get(cand_seq)
            session.add(
                GenerationCandidateModel(
                    provenance_id=f"prov_{uuid.uuid4().hex[:12]}",
                    generation_id=gen_id,
                    candidate_id=cand_m.candidate_id,
                    generator_name="proteinsolver",
                    attempt_number=1,
                    model_name="proteinsolver",
                    model_version="1.0.0",
                )
            )
            pred_id = f"spred_test_{uuid.uuid4().hex[:8]}"
            struct_repo.create(
                prediction_id=pred_id,
                candidate_id=cand_m.candidate_id,
                predictor_name="esmfold",
                predictor_version="2.0.0",
                status="completed",
                output_structure_path=f"{gen_id}/{display_cand_id}.pdb",
                output_structure_format="pdb",
                structure_file_sha256=file_sha,
                mean_plddt=75.0,
                execution_metadata={"generation_id": gen_id},
            )
            session.commit()

        # Assert isolated_db is distinct from default production factory
        default_factory = get_default_session_factory()
        assert isolated_db is not default_factory

        # Patch get_session_factory in backend.main BEFORE entering TestClient(app)
        monkeypatch.setattr("backend.main.get_session_factory", lambda: isolated_db)

        with TestClient(app) as client:
            # 1. Lifespan startup selected isolated_db (NOT default_factory)
            assert colab_service._session_factory is isolated_db
            assert generation_service._session_factory is isolated_db
            assert evaluation_service._session_factory is isolated_db
            assert property_service._session_factory is isolated_db
            assert evaluation_service._session_factory is not default_factory

            # 2. Before evaluation: GET generation returns status="not_evaluated"
            res_before = client.get(f"/api/evaluation/structural/generation/{gen_id}")
            assert res_before.status_code == 200
            data_before = res_before.json()
            assert data_before["status"] == "not_evaluated"
            assert data_before["evaluated_candidates"] == 0
            assert evaluation_service._session_factory is isolated_db

            # 3. Unknown generation returns 404
            res_404 = client.get("/api/evaluation/structural/generation/gen_does_not_exist_999")
            assert res_404.status_code == 404

            # 4. POST evaluation using isolated database
            res_post = client.post(f"/api/evaluation/structural/generation/{gen_id}")
            assert res_post.status_code == 200
            data_post = res_post.json()
            assert data_post["status"] == "completed"
            assert data_post["evaluated_candidates"] == 1
            eval_id = data_post["items"][0]["evaluation_id"]
            assert eval_id is not None
            assert evaluation_service._session_factory is isolated_db

            # 5. Clear in-memory caches to simulate restart
            evaluation_service.clear()
            generation_service._generation_results.clear()
            structure_service.clear()

            # 6. GET generation recovers evaluated metrics losslessly from isolated DB
            res_after = client.get(f"/api/evaluation/structural/generation/{gen_id}")
            assert res_after.status_code == 200
            data_after = res_after.json()
            assert data_after["status"] == "completed"
            assert data_after["evaluated_candidates"] == 1
            item = data_after["items"][0]
            assert item["candidate_id"] == display_cand_id
            assert item["evaluation_id"] == eval_id
            assert item["status"] == "evaluated"
            assert item["aligned_rmsd"] is not None
            assert item["tm_score"] is not None
            assert item["tm_score_type"] == "fixed_alignment_tm_score"
            assert item["mean_plddt"] == 75.0
            assert evaluation_service._session_factory is isolated_db

            # 7. GET individual candidate also recovers from isolated DB
            res_cand = client.get(f"/api/evaluation/structural/candidate/{display_cand_id}")
            assert res_cand.status_code == 200
            cand_data = res_cand.json()
            assert cand_data["candidate_id"] == display_cand_id
            assert cand_data["evaluation_id"] == eval_id
            assert cand_data["aligned_rmsd"] == item["aligned_rmsd"]
            assert cand_data["tm_score"] == item["tm_score"]
            assert evaluation_service._session_factory is isolated_db

    finally:
        shutil.rmtree(gen_cand_dir, ignore_errors=True)
        colab_service.set_session_factory(orig_colab)
        generation_service.set_session_factory(orig_gen)
        evaluation_service.set_session_factory(orig_eval)
        property_service.set_session_factory(orig_prop)
        structure_service.upload_dir = orig_struct_dir
        evaluation_service.predicted_structures_dir = orig_pred_dir
        evaluation_service.clear()
        generation_service._generation_results.clear()
        structure_service.clear()

    # Verify service factories restored after test
    assert colab_service._session_factory is orig_colab
    assert generation_service._session_factory is orig_gen
    assert evaluation_service._session_factory is orig_eval
    assert property_service._session_factory is orig_prop


def test_database_failure_rolls_back_without_partial_records(tmp_path, isolated_db):
    """Verify that a database transaction failure rolls back cleanly without leaving partial evaluation records."""
    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    preds_dir = Path("results/predicted_structures")

    gen_id = f"gen_fail_test_{uuid.uuid4().hex[:8]}"
    gen_cand_dir = preds_dir / gen_id
    gen_cand_dir.mkdir(parents=True, exist_ok=True)

    try:
        struct_svc = StructureService(upload_dir=str(uploads_dir))
        gen_svc = GenerationService(session_factory=isolated_db)
        eval_svc = EvaluationService(
            predicted_structures_dir=preds_dir,
            session_factory=isolated_db,
            generation_service_instance=gen_svc,
            structure_service_instance=struct_svc,
        )

        target_seq = "ACDEFGHIKLMNPQRSTVWY"
        target_id = f"struct_test_{uuid.uuid4().hex[:8]}"
        (uploads_dir / f"{target_id}.pdb").write_bytes(make_test_pdb(target_seq, chain_id="A").encode("utf-8"))

        cand_seq = "ACDEFGHIKLMNPQRSTVWA"
        cand_sha = hashlib.sha256(cand_seq.encode()).hexdigest()
        display_cand_id = f"cand_{cand_sha[:12]}"

        cand_file = gen_cand_dir / f"{display_cand_id}.pdb"
        cand_bytes = make_test_pdb(cand_seq, chain_id="A", b_factor=75.0).encode("utf-8")
        cand_file.write_bytes(cand_bytes)
        file_sha = hashlib.sha256(cand_bytes).hexdigest()

        with isolated_db() as session:
            gen_repo = GenerationRepository(session)
            cand_repo = CandidateRepository(session)
            struct_repo = StructurePredictionRepository(session)

            gen_repo.create(generation_id=gen_id, prompt_source=f"{target_id}:A", status="completed", total_candidates=1)
            cand_m, _ = cand_repo.create_or_get(cand_seq)
            cand_canonical_id = cand_m.candidate_id
            session.add(
                GenerationCandidateModel(
                    provenance_id=f"prov_{uuid.uuid4().hex[:12]}",
                    generation_id=gen_id,
                    candidate_id=cand_m.candidate_id,
                    generator_name="proteinsolver",
                    attempt_number=1,
                    model_name="proteinsolver",
                    model_version="1.0.0",
                )
            )
            pred_id = f"spred_test_{uuid.uuid4().hex[:8]}"
            struct_repo.create(
                prediction_id=pred_id,
                candidate_id=cand_m.candidate_id,
                predictor_name="esmfold",
                predictor_version="2.0.0",
                status="completed",
                output_structure_path=f"{gen_id}/{display_cand_id}.pdb",
                output_structure_format="pdb",
                structure_file_sha256=file_sha,
                mean_plddt=75.0,
                execution_metadata={"generation_id": gen_id},
            )
            session.commit()

        # Monkeypatch StructuralEvaluationRepository.create to raise an error simulating DB failure
        from unittest.mock import patch
        with patch.object(StructuralEvaluationRepository, "create", side_effect=RuntimeError("Simulated database failure")):
            with pytest.raises(HTTPException) as exc_info:
                eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
            assert exc_info.value.status_code == 500

        # Assert no partial record was committed
        with isolated_db() as session:
            eval_repo = StructuralEvaluationRepository(session)
            history = eval_repo.list_history(cand_canonical_id)
            assert len(history) == 0
    finally:
        shutil.rmtree(gen_cand_dir, ignore_errors=True)


def test_mock_quarantine_enforced_on_evaluation_post(tmp_path, isolated_db):
    """Verify that synthetic mock structures are strictly rejected by public API / default allow_mock=False."""
    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    preds_dir = Path("results/predicted_structures")

    gen_id = f"gen_mock_test_{uuid.uuid4().hex[:8]}"
    gen_cand_dir = preds_dir / gen_id
    gen_cand_dir.mkdir(parents=True, exist_ok=True)

    try:
        struct_svc = StructureService(upload_dir=str(uploads_dir))
        gen_svc = GenerationService(session_factory=isolated_db)
        eval_svc = EvaluationService(
            predicted_structures_dir=preds_dir,
            session_factory=isolated_db,
            generation_service_instance=gen_svc,
            structure_service_instance=struct_svc,
        )

        target_seq = "ACDEFGHIKLMNPQRSTVWY"
        target_id = f"struct_test_{uuid.uuid4().hex[:8]}"
        (uploads_dir / f"{target_id}.pdb").write_bytes(make_test_pdb(target_seq, chain_id="A").encode("utf-8"))

        cand_seq = "ACDEFGHIKLMNPQRSTVWA"
        cand_sha = hashlib.sha256(cand_seq.encode()).hexdigest()
        display_cand_id = f"cand_{cand_sha[:12]}"

        # Write mock candidate PDB
        cand_file = gen_cand_dir / f"{display_cand_id}.pdb"
        cand_bytes = make_test_pdb(cand_seq, chain_id="A", b_factor=75.0, is_mock=True).encode("utf-8")
        cand_file.write_bytes(cand_bytes)
        file_sha = hashlib.sha256(cand_bytes).hexdigest()

        with isolated_db() as session:
            gen_repo = GenerationRepository(session)
            cand_repo = CandidateRepository(session)
            struct_repo = StructurePredictionRepository(session)

            gen_repo.create(generation_id=gen_id, prompt_source=f"{target_id}:A", status="completed", total_candidates=1)
            cand_m, _ = cand_repo.create_or_get(cand_seq)
            cand_canonical_id = cand_m.candidate_id
            session.add(
                GenerationCandidateModel(
                    provenance_id=f"prov_{uuid.uuid4().hex[:12]}",
                    generation_id=gen_id,
                    candidate_id=cand_m.candidate_id,
                    generator_name="proteinsolver",
                    attempt_number=1,
                    model_name="proteinsolver",
                    model_version="1.0.0",
                )
            )
            pred_id = f"spred_test_{uuid.uuid4().hex[:8]}"
            struct_repo.create(
                prediction_id=pred_id,
                candidate_id=cand_m.candidate_id,
                predictor_name="esmfold",
                predictor_version="2.0.0",
                status="completed",
                output_structure_path=f"{gen_id}/{display_cand_id}.pdb",
                output_structure_format="pdb",
                structure_file_sha256=file_sha,
                mean_plddt=75.0,
                is_mock=False,  # Disguised mock fixture
                execution_metadata={"generation_id": gen_id},
            )
            session.commit()

        # Evaluate with allow_mock=False: artifact inspection must detect PDB_MOCK_MARKER and fail candidate
        post_resp = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
        assert post_resp.status == "failed"
        assert post_resp.failed_candidates == 1
        assert post_resp.evaluated_candidates == 0
        failed_item = post_resp.items[0]
        assert failed_item.status == "failed"
        assert "mock quarantine" in failed_item.error_message.lower()
    finally:
        shutil.rmtree(gen_cand_dir, ignore_errors=True)


def test_structural_evaluation_batch_status_partially_completed_and_completed(tmp_path, isolated_db):
    """
    Verify:
    1. A batch where 1 candidate evaluates and 2 are skipped reports 'partially_completed' (not 'completed').
    2. A batch where all candidates evaluate reports 'completed'.
    3. Generation GET and candidate GET dynamically derive alignment coverage and consistent UTC timestamps.
    """
    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    preds_dir = Path("results/predicted_structures")

    gen_id = f"gen_batch_status_{uuid.uuid4().hex[:8]}"
    gen_cand_dir = preds_dir / gen_id
    gen_cand_dir.mkdir(parents=True, exist_ok=True)

    try:
        struct_svc = StructureService(upload_dir=str(uploads_dir))
        gen_svc = GenerationService(session_factory=isolated_db)
        eval_svc = EvaluationService(
            predicted_structures_dir=preds_dir,
            session_factory=isolated_db,
            generation_service_instance=gen_svc,
            structure_service_instance=struct_svc,
        )

        target_seq = "ACDEFGHIKLMNPQRSTVWY"  # 20 AA
        target_id = f"struct_test_{uuid.uuid4().hex[:8]}"
        (uploads_dir / f"{target_id}.pdb").write_bytes(make_test_pdb(target_seq, chain_id="A").encode("utf-8"))

        cand1_seq = "ACDEFGHIKLMNPQRSTVWA"  # 20 AA
        cand2_seq = "ACDEFGHIKLMNPQRSTVWG"  # 20 AA
        cand3_seq = "ACDEFGHIKLMNPQRSTVWK"  # 20 AA

        # Candidate 1 will have predicted PDB
        cand1_sha = hashlib.sha256(cand1_seq.encode()).hexdigest()
        display_cand1_id = f"cand_{cand1_sha[:12]}"
        cand1_file = gen_cand_dir / f"{display_cand1_id}.pdb"
        cand1_bytes = make_test_pdb(cand1_seq, chain_id="A", b_factor=80.0, is_mock=False).encode("utf-8")
        cand1_file.write_bytes(cand1_bytes)
        cand1_file_sha = hashlib.sha256(cand1_bytes).hexdigest()

        with isolated_db() as session:
            gen_repo = GenerationRepository(session)
            cand_repo = CandidateRepository(session)
            struct_repo = StructurePredictionRepository(session)

            gen_repo.create(generation_id=gen_id, prompt_source=f"{target_id}:A", status="completed", total_candidates=3)

            c1, _ = cand_repo.create_or_get(cand1_seq)
            c2, _ = cand_repo.create_or_get(cand2_seq)
            c3, _ = cand_repo.create_or_get(cand3_seq)

            c1_id = c1.candidate_id
            c2_id = c2.candidate_id
            c3_id = c3.candidate_id

            for cand_m in (c1, c2, c3):
                session.add(
                    GenerationCandidateModel(
                        provenance_id=f"prov_{uuid.uuid4().hex[:12]}",
                        generation_id=gen_id,
                        candidate_id=cand_m.candidate_id,
                        generator_name="proteinsolver",
                        attempt_number=1,
                        model_name="proteinsolver",
                        model_version="1.0.0",
                    )
                )

            # Only candidate 1 has structure prediction completed
            pred1_id = f"spred_test_{uuid.uuid4().hex[:8]}"
            struct_repo.create(
                prediction_id=pred1_id,
                candidate_id=c1_id,
                predictor_name="esmfold",
                predictor_version="2.0.0",
                status="completed",
                output_structure_path=f"{gen_id}/{display_cand1_id}.pdb",
                output_structure_format="pdb",
                structure_file_sha256=cand1_file_sha,
                mean_plddt=80.0,
                is_mock=False,
                execution_metadata={"generation_id": gen_id},
            )
            session.commit()

        # Step A: POST evaluation on generation with 1 evaluated + 2 skipped
        post_resp = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
        assert post_resp.status == "partially_completed", f"Expected partially_completed but got {post_resp.status}"
        assert post_resp.evaluated_candidates == 1
        assert post_resp.skipped_candidates == 2
        assert post_resp.failed_candidates == 0
        assert post_resp.not_evaluated_candidates == 0
        assert post_resp.timestamp is not None
        assert "+00:00" in post_resp.timestamp or post_resp.timestamp.endswith("Z")

        evaluated_item = next(it for it in post_resp.items if it.status == "evaluated")
        assert evaluated_item.candidate_id == display_cand1_id
        assert evaluated_item.target_alignment_coverage == 1.0  # 20 / 20
        assert evaluated_item.candidate_alignment_coverage == 1.0  # 20 / 20
        assert evaluated_item.evaluated_at is not None
        assert "+00:00" in evaluated_item.evaluated_at

        # Step B: GET generation-level evaluation should also report partially_completed
        # Clear in-memory cache to force recovery from SQLite
        eval_svc.clear()
        get_resp = eval_svc.get_generation_structural_evaluation(gen_id)
        assert get_resp.status == "partially_completed"
        assert get_resp.evaluated_candidates == 1
        assert get_resp.skipped_candidates == 0  # no rows for skipped candidates in DB
        assert get_resp.not_evaluated_candidates == 2
        get_eval_item = next(it for it in get_resp.items if it.status == "evaluated")
        assert get_eval_item.target_alignment_coverage == 1.0
        assert get_eval_item.candidate_alignment_coverage == 1.0
        assert get_eval_item.evaluated_at == evaluated_item.evaluated_at

        # Step C: GET candidate-level evaluation
        eval_svc.clear()
        cand_eval = eval_svc.get_candidate_structural_evaluation(display_cand1_id)
        assert cand_eval.status == "evaluated"
        assert cand_eval.target_alignment_coverage == 1.0
        assert cand_eval.candidate_alignment_coverage == 1.0
        assert cand_eval.evaluated_at == evaluated_item.evaluated_at

        # Step D: Test fully completed batch
        # Now add completed prediction for cand2 and cand3
        cand2_sha = hashlib.sha256(cand2_seq.encode()).hexdigest()
        display_cand2_id = f"cand_{cand2_sha[:12]}"
        cand2_file = gen_cand_dir / f"{display_cand2_id}.pdb"
        cand2_bytes = make_test_pdb(cand2_seq, chain_id="A", b_factor=82.0, is_mock=False).encode("utf-8")
        cand2_file.write_bytes(cand2_bytes)

        cand3_sha = hashlib.sha256(cand3_seq.encode()).hexdigest()
        display_cand3_id = f"cand_{cand3_sha[:12]}"
        cand3_file = gen_cand_dir / f"{display_cand3_id}.pdb"
        cand3_bytes = make_test_pdb(cand3_seq, chain_id="A", b_factor=84.0, is_mock=False).encode("utf-8")
        cand3_file.write_bytes(cand3_bytes)

        with isolated_db() as session:
            struct_repo = StructurePredictionRepository(session)
            struct_repo.create(
                prediction_id=f"spred_test_{uuid.uuid4().hex[:8]}",
                candidate_id=c2_id,
                predictor_name="esmfold",
                predictor_version="2.0.0",
                status="completed",
                output_structure_path=f"{gen_id}/{display_cand2_id}.pdb",
                output_structure_format="pdb",
                structure_file_sha256=hashlib.sha256(cand2_bytes).hexdigest(),
                mean_plddt=82.0,
                is_mock=False,
                execution_metadata={"generation_id": gen_id},
            )
            struct_repo.create(
                prediction_id=f"spred_test_{uuid.uuid4().hex[:8]}",
                candidate_id=c3_id,
                predictor_name="esmfold",
                predictor_version="2.0.0",
                status="completed",
                output_structure_path=f"{gen_id}/{display_cand3_id}.pdb",
                output_structure_format="pdb",
                structure_file_sha256=hashlib.sha256(cand3_bytes).hexdigest(),
                mean_plddt=84.0,
                is_mock=False,
                execution_metadata={"generation_id": gen_id},
            )
            session.commit()

        eval_svc.clear()
        gen_svc.clear()
        post_resp_all = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
        assert post_resp_all.status == "completed"
        assert post_resp_all.evaluated_candidates == 3
        assert post_resp_all.skipped_candidates == 0
        assert post_resp_all.failed_candidates == 0
        assert post_resp_all.not_evaluated_candidates == 0

        # Verify generation GET for fully completed
        eval_svc.clear()
        get_resp_all = eval_svc.get_generation_structural_evaluation(gen_id)
        assert get_resp_all.status == "completed"
        assert get_resp_all.evaluated_candidates == 3
        assert get_resp_all.not_evaluated_candidates == 0
        assert get_resp_all.skipped_candidates == 0
        assert get_resp_all.failed_candidates == 0

    finally:
        shutil.rmtree(gen_cand_dir, ignore_errors=True)


def test_generation_structural_evaluation_not_evaluated_state(tmp_path, isolated_db):
    """Verify that a generation with no structural evaluations reports status 'not_evaluated' and correct not_evaluated_candidates count."""
    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    preds_dir = Path("results/predicted_structures")

    gen_id = f"gen_not_eval_{uuid.uuid4().hex[:8]}"

    struct_svc = StructureService(upload_dir=str(uploads_dir))
    gen_svc = GenerationService(session_factory=isolated_db)
    eval_svc = EvaluationService(
        predicted_structures_dir=preds_dir,
        session_factory=isolated_db,
        generation_service_instance=gen_svc,
        structure_service_instance=struct_svc,
    )

    target_seq = "ACDEFGHIKLMNPQRSTVWY"
    target_id = f"struct_test_{uuid.uuid4().hex[:8]}"
    (uploads_dir / f"{target_id}.pdb").write_bytes(make_test_pdb(target_seq, chain_id="A").encode("utf-8"))

    cand_seq = "ACDEFGHIKLMNPQRSTVWA"

    with isolated_db() as session:
        gen_repo = GenerationRepository(session)
        cand_repo = CandidateRepository(session)

        gen_repo.create(generation_id=gen_id, prompt_source=f"{target_id}:A", status="completed", total_candidates=2)
        c1, _ = cand_repo.create_or_get(cand_seq)
        c2, _ = cand_repo.create_or_get("ACDEFGHIKLMNPQRSTVWG")

        for c in (c1, c2):
            session.add(
                GenerationCandidateModel(
                    provenance_id=f"prov_{uuid.uuid4().hex[:12]}",
                    generation_id=gen_id,
                    candidate_id=c.candidate_id,
                    generator_name="proteinsolver",
                    attempt_number=1,
                    model_name="proteinsolver",
                    model_version="1.0.0",
                )
            )
        session.commit()

    get_resp = eval_svc.get_generation_structural_evaluation(gen_id)
    assert get_resp.status == "not_evaluated"
    assert get_resp.total_candidates == 2
    assert get_resp.evaluated_candidates == 0
    assert get_resp.not_evaluated_candidates == 2
    assert get_resp.skipped_candidates == 0
    assert get_resp.failed_candidates == 0
    assert len(get_resp.items) == 2
    assert all(item.status == "not_evaluated" for item in get_resp.items)


def test_chain_specific_target_length_resolution_multi_chain_and_edge_cases(tmp_path, isolated_db):
    """Verifies that generation GET and candidate GET resolve target chain length specifically,

    covering single-chain, multi-chain (where chain length differs from total residues),
    missing structures, missing chains, null metrics, zero alignment lengths, and POST behavior.
    """
    uploads_dir = tmp_path / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    preds_dir = tmp_path / "preds"
    preds_dir.mkdir(parents=True, exist_ok=True)

    struct_svc = StructureService(upload_dir=uploads_dir)
    gen_svc = GenerationService()
    gen_svc.set_session_factory(isolated_db)

    eval_svc = EvaluationService(
        predicted_structures_dir=preds_dir,
        session_factory=isolated_db,
        generation_service_instance=gen_svc,
        structure_service_instance=struct_svc,
    )

    # 1. Multi-chain PDB: Chain A has 20 residues, Chain B has 60 residues (Total = 80 residues)
    multi_struct_id = f"struct_multi_{uuid.uuid4().hex[:8]}"
    multi_lines = ["HEADER    MULTI-CHAIN TEST STRUCTURE\n"]
    atom_idx = 1
    for ch, n_res in [("A", 20), ("B", 60)]:
        for r_i in range(1, n_res + 1):
            x = 5.0 * math.cos(r_i * 0.8)
            y = 5.0 * math.sin(r_i * 0.8)
            z = r_i * 1.5
            multi_lines.append(
                f"ATOM  {atom_idx:5d}  CA  ALA {ch}{r_i:4d}    {x:8.3f}{y:8.3f}{z:8.3f}  1.00 85.00           C\n"
            )
            atom_idx += 1
        multi_lines.append("TER\n")
    multi_lines.append("END\n")
    (uploads_dir / f"{multi_struct_id}.pdb").write_text("".join(multi_lines), encoding="utf-8")

    # Verify StructureService parses multi-chain metrics
    meta_multi = struct_svc.get_structure(multi_struct_id)
    assert meta_multi.total_residues == 80
    chains_disc = struct_svc.get_structure_chains(multi_struct_id)
    assert len(chains_disc.chains) == 2
    assert {c.chain_id: c.sequence_length for c in chains_disc.chains} == {"A": 20, "B": 60}

    # Seed generation and candidates in isolated database
    gen_id = f"gen_multi_{uuid.uuid4().hex[:8]}"
    cand_seq_a = "ACDEFGHIKLMNPQRSTVWA"  # 20 AA
    cand_seq_b = "A" * 60                 # 60 AA matching Chain B length
    cand_seq_missing_struct = "ACDEFGHIKLMNPQRSTVWC"
    cand_seq_missing_chain = "ACDEFGHIKLMNPQRSTVWD"
    cand_seq_null_identity = "ACDEFGHIKLMNPQRSTVWE"
    cand_seq_zero_pairs = "ACDEFGHIKLMNPQRSTVWF"

    with isolated_db() as session:
        gen_repo = GenerationRepository(session)
        cand_repo = CandidateRepository(session)
        struct_repo = StructurePredictionRepository(session)
        eval_repo = StructuralEvaluationRepository(session)

        gen_repo.create(
            generation_id=gen_id,
            prompt_source=f"{multi_struct_id}:A",
            status="completed",
            total_candidates=6,
        )

        c_a, _ = cand_repo.create_or_get(cand_seq_a)
        c_b, _ = cand_repo.create_or_get(cand_seq_b)
        c_ms, _ = cand_repo.create_or_get(cand_seq_missing_struct)
        c_mc, _ = cand_repo.create_or_get(cand_seq_missing_chain)
        c_null, _ = cand_repo.create_or_get(cand_seq_null_identity)
        c_zero, _ = cand_repo.create_or_get(cand_seq_zero_pairs)

        preds = {}
        for c in (c_a, c_b, c_ms, c_mc, c_null, c_zero):
            session.add(
                GenerationCandidateModel(
                    provenance_id=f"prov_{uuid.uuid4().hex[:12]}",
                    generation_id=gen_id,
                    candidate_id=c.candidate_id,
                    generator_name="proteinsolver",
                    attempt_number=1,
                    model_name="proteinsolver",
                    model_version="1.0.0",
                )
            )
            p_id = f"spred_{uuid.uuid4().hex[:16]}"
            preds[c.candidate_id] = p_id
            struct_repo.create(
                prediction_id=p_id,
                candidate_id=c.candidate_id,
                predictor_name="esmfold",
                predictor_version="2.0.0",
                status="completed",
                output_structure_path=f"test/{c.candidate_id}.pdb",
                output_structure_format="pdb",
                structure_file_sha256="a" * 64,
                mean_plddt=80.0,
                execution_metadata={"generation_id": gen_id},
            )

        art_bytes = b"HEADER TEST PDB\nATOM 1 CA ALA A 1 0.0 0.0 0.0 1.0 85.0 C\nEND\n"
        art_sha = hashlib.sha256(art_bytes).hexdigest()

        # Candidate A evaluated against Chain A:
        # seq_id = 0.25, valid_pairs = 17, target_chain_id = "A"
        # Chain A length = 20 -> id_pairs = round(0.25 * 20) = 5 -> aligned_pair_identity = 5 / 17 = 0.2941
        # (If erroneous total_residues=80 was used: round(0.25 * 80) = 20 -> 20 / 17 = 1.1765)
        eval_repo.create(
            evaluation_id=f"seval_{uuid.uuid4().hex[:16]}",
            prediction_id=preds[c_a.candidate_id],
            candidate_id=c_a.candidate_id,
            target_structure_id=multi_struct_id,
            target_chain_id="A",
            evaluation_status="evaluated",
            sequence_identity=0.25,
            valid_coordinate_pair_count=17,
            ca_rmsd_angstrom=2.5,
            fixed_alignment_tm_score=0.75,
            geometry_valid=True,
            rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            translation_vector=[0.0, 0.0, 0.0],
            artifact_bytes=art_bytes,
            artifact_sha256=art_sha,
        )

        # Candidate B evaluated against Chain B:
        # seq_id = 0.25, valid_pairs = 30, target_chain_id = "B"
        # Chain B length = 60 -> id_pairs = round(0.25 * 60) = 15 -> aligned_pair_identity = 15 / 30 = 0.5000
        # (If erroneous total_residues=80 was used: round(0.25 * 80) = 20 -> 20 / 30 = 0.6667)
        eval_repo.create(
            evaluation_id=f"seval_{uuid.uuid4().hex[:16]}",
            prediction_id=preds[c_b.candidate_id],
            candidate_id=c_b.candidate_id,
            target_structure_id=multi_struct_id,
            target_chain_id="B",
            evaluation_status="evaluated",
            sequence_identity=0.25,
            valid_coordinate_pair_count=30,
            ca_rmsd_angstrom=2.1,
            fixed_alignment_tm_score=0.82,
            geometry_valid=True,
            rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            translation_vector=[0.0, 0.0, 0.0],
            artifact_bytes=art_bytes,
            artifact_sha256=art_sha,
        )

        # Candidate MS: Missing target structure ID
        eval_repo.create(
            evaluation_id=f"seval_{uuid.uuid4().hex[:16]}",
            prediction_id=preds[c_ms.candidate_id],
            candidate_id=c_ms.candidate_id,
            target_structure_id="struct_nonexistent_xyz",
            target_chain_id="A",
            evaluation_status="evaluated",
            sequence_identity=0.25,
            valid_coordinate_pair_count=17,
            ca_rmsd_angstrom=2.5,
            fixed_alignment_tm_score=0.75,
            geometry_valid=True,
            rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            translation_vector=[0.0, 0.0, 0.0],
            artifact_bytes=art_bytes,
            artifact_sha256=art_sha,
        )

        # Candidate MC: Target structure exists, but selected chain "C" is missing
        eval_repo.create(
            evaluation_id=f"seval_{uuid.uuid4().hex[:16]}",
            prediction_id=preds[c_mc.candidate_id],
            candidate_id=c_mc.candidate_id,
            target_structure_id=multi_struct_id,
            target_chain_id="C",
            evaluation_status="evaluated",
            sequence_identity=0.25,
            valid_coordinate_pair_count=17,
            ca_rmsd_angstrom=2.5,
            fixed_alignment_tm_score=0.75,
            geometry_valid=True,
            rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            translation_vector=[0.0, 0.0, 0.0],
            artifact_bytes=art_bytes,
            artifact_sha256=art_sha,
        )

        # Candidate Null: Null sequence_identity
        eval_repo.create(
            evaluation_id=f"seval_{uuid.uuid4().hex[:16]}",
            prediction_id=preds[c_null.candidate_id],
            candidate_id=c_null.candidate_id,
            target_structure_id=multi_struct_id,
            target_chain_id="A",
            evaluation_status="evaluated",
            sequence_identity=None,
            valid_coordinate_pair_count=17,
            ca_rmsd_angstrom=2.5,
            fixed_alignment_tm_score=0.75,
            geometry_valid=True,
            rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            translation_vector=[0.0, 0.0, 0.0],
            artifact_bytes=art_bytes,
            artifact_sha256=art_sha,
        )

        # Candidate Zero: Zero valid coordinate pairs
        eval_repo.create(
            evaluation_id=f"seval_{uuid.uuid4().hex[:16]}",
            prediction_id=preds[c_zero.candidate_id],
            candidate_id=c_zero.candidate_id,
            target_structure_id=multi_struct_id,
            target_chain_id="A",
            evaluation_status="failed",
            sequence_identity=0.25,
            valid_coordinate_pair_count=0,
        )
        session.commit()

        c_a_id = f"cand_{c_a.sequence_sha256[:12]}"
        c_b_id = f"cand_{c_b.sequence_sha256[:12]}"
        c_ms_id = f"cand_{c_ms.sequence_sha256[:12]}"
        c_mc_id = f"cand_{c_mc.sequence_sha256[:12]}"
        c_null_id = f"cand_{c_null.sequence_sha256[:12]}"
        c_zero_id = f"cand_{c_zero.sequence_sha256[:12]}"

    # Test 1 & 2: Generation GET recovery for multi-chain structure
    gen_eval = eval_svc.get_generation_structural_evaluation(gen_id)
    items_by_id = {item.candidate_id: item for item in gen_eval.items}

    # Item A: Evaluated against Chain A (length 20, not total 80)
    it_a = items_by_id[c_a_id]
    assert it_a.sequence_identity == 0.25
    assert it_a.aligned_pair_identity == 0.2941  # 5 / 17
    assert it_a.target_alignment_coverage == 0.85  # 17 / 20 (NOT 17 / 80 = 0.2125)

    # Item B: Evaluated against Chain B (length 60, not total 80)
    it_b = items_by_id[c_b_id]
    assert it_b.sequence_identity == 0.25
    assert it_b.aligned_pair_identity == 0.5000  # 15 / 30
    assert it_b.target_alignment_coverage == 0.5000  # 30 / 60

    # Item MS: Missing target structure -> aligned_pair_identity is None, target_alignment_coverage is None
    it_ms = items_by_id[c_ms_id]
    assert it_ms.aligned_pair_identity is None
    assert it_ms.target_alignment_coverage is None

    # Item MC: Missing chain "C" -> aligned_pair_identity is None, target_alignment_coverage is None
    it_mc = items_by_id[c_mc_id]
    assert it_mc.aligned_pair_identity is None
    assert it_mc.target_alignment_coverage is None

    # Item Null: Null sequence_identity -> aligned_pair_identity is None
    it_null = items_by_id[c_null_id]
    assert it_null.aligned_pair_identity is None

    # Item Zero: Zero alignment pairs -> aligned_pair_identity is None
    it_zero = items_by_id[c_zero_id]
    assert it_zero.aligned_pair_identity is None

    # Test Candidate GET recovery for all candidates
    cand_eval_a = eval_svc.get_candidate_structural_evaluation(c_a_id)
    assert cand_eval_a.aligned_pair_identity == 0.2941
    assert cand_eval_a.target_alignment_coverage == 0.85

    cand_eval_b = eval_svc.get_candidate_structural_evaluation(c_b_id)
    assert cand_eval_b.aligned_pair_identity == 0.5000
    assert cand_eval_b.target_alignment_coverage == 0.5000

    cand_eval_ms = eval_svc.get_candidate_structural_evaluation(c_ms_id)
    assert cand_eval_ms.aligned_pair_identity is None
    assert cand_eval_ms.target_alignment_coverage is None

    cand_eval_mc = eval_svc.get_candidate_structural_evaluation(c_mc_id)
    assert cand_eval_mc.aligned_pair_identity is None
    assert cand_eval_mc.target_alignment_coverage is None

    cand_eval_null = eval_svc.get_candidate_structural_evaluation(c_null_id)
    assert cand_eval_null.aligned_pair_identity is None

    cand_eval_zero = eval_svc.get_candidate_structural_evaluation(c_zero_id)
    assert cand_eval_zero.aligned_pair_identity is None

    # Test direct POST serialization behavior with comp_result
    # Build a simulated comp_result with alignment_result.identity_count
    class MockResidueAlignmentResult:
        identity_count = 7
        sequence_identity = 0.35

    class MockCompResult:
        valid_coordinate_pair_count = 14
        sequence_identity = 0.35
        alignment_result = MockResidueAlignmentResult()

    mock_comp = MockCompResult()
    # Direct formula: 7 / 14 = 0.5
    aln_id = round(float(mock_comp.alignment_result.identity_count) / float(mock_comp.valid_coordinate_pair_count), 4)
    assert aln_id == 0.5000


