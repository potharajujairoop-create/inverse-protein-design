"""Tests verifying live Colab prediction persistence, safe recovery, and lifecycle guarantees."""

from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
from typing import Any, Dict, List
import uuid
import zipfile

import pytest
from fastapi import HTTPException, UploadFile
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, Session

from backend.persistence.models.base import Base
from backend.persistence.models.generation import (
    CandidateModel,
    GenerationModel,
    GenerationCandidateModel,
)
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.repositories.candidate_repo import CandidateRepository
from backend.persistence.repositories.generation_repo import GenerationRepository
from backend.persistence.repositories.structure_repo import StructurePredictionRepository
from backend.schemas.candidate import CandidateRecord
from backend.schemas.generation import BaselineGenerationResponse
from backend.services.colab_service import ColabService, compute_sequence_sha256, colab_service
from backend.services.evaluation_service import EvaluationService
from backend.services.generation_service import GenerationService, generation_service
from backend.services.structure_service import structure_service
from backend.main import configure_services, lifespan, app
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
        lines.append(PDB_MOCK_MARKER)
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
def sqlite_fixture():
    """Isolated SQLite database fixture for persistence testing."""
    engine = create_engine("sqlite:///:memory:", echo=False)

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


def seed_test_generation(
    session: Session,
    generation_id: str,
    structure_id: str,
    target_sequence: str,
    candidate_sequences: List[str],
    selected_chain: str = "A",
) -> List[CandidateModel]:
    """Helper to seed GenerationModel and CandidateModels with provenance in SQLite."""
    gen_repo = GenerationRepository(session)
    cand_repo = CandidateRepository(session)
    prompt_source = f"{structure_id}:{selected_chain}"
    gen_repo.create(
        generation_id=generation_id,
        prompt_source=prompt_source,
        status="completed",
        total_candidates=len(candidate_sequences),
    )
    models = []
    for idx, seq in enumerate(candidate_sequences):
        cand_m, _ = cand_repo.create_or_get(seq)
        models.append(cand_m)
        prov_id = f"prov_{uuid.uuid4().hex}"[:64]
        meta_payload = {
            "candidate_order": idx,
            "identical_to_target": seq == target_sequence,
            "occurrence_count": 1,
            "duplicate_status": False,
            "validation_status": "valid",
            "model_scores": {"proteinmpnn": 1.23},
            "source_models": ["proteinmpnn"],
            "generation_types": ["ordinary"],
            "run_metadata": {
                "structure_id": structure_id,
                "selected_chain": selected_chain,
                "model_index": 0,
                "target_sequence": target_sequence,
                "target_sequence_length": len(target_sequence),
                "overall_status": "success",
                "total_candidates_generated": len(candidate_sequences),
                "unique_candidates_count": len(candidate_sequences),
                "novel_candidates_count": len(candidate_sequences),
                "duplicate_candidates_count": 0,
                "model_execution_summaries": {},
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
        }
        gen_repo.add_provenance(
            provenance_id=prov_id,
            generation_id=generation_id,
            candidate_id=cand_m.candidate_id,
            generator_name="proteinmpnn",
            attempt_number=1,
            model_name="proteinmpnn",
            model_version="1.0.0",
            score=1.23,
            raw_metadata=meta_payload,
        )
    session.commit()
    return models


def test_application_startup_wires_persistence_services(sqlite_fixture):
    """Verifies that application lifecycle explicitly wires persistence session factory into services."""
    from fastapi.testclient import TestClient

    # Reset factories to ensure clean state
    colab_service.set_session_factory(None)
    generation_service.set_session_factory(None)

    # Test that normal application startup (lifespan) wires persistence
    with TestClient(app):
        assert colab_service._session_factory is not None
        assert generation_service._session_factory is not None

    # Test direct configuration with custom factory
    configure_services(sqlite_fixture)
    assert colab_service._session_factory is sqlite_fixture
    assert generation_service._session_factory is sqlite_fixture

    # Clean up to avoid leaking into subsequent in-memory tests
    colab_service.set_session_factory(None)
    generation_service.set_session_factory(None)


@pytest.mark.anyio
async def test_colab_import_creates_complete_prediction_record(tmp_path, sqlite_fixture):
    """Verifies that normal Colab import persists complete prediction record in SQLite."""
    gen_id = f"gen_{uuid.uuid4().hex[:12]}"
    struct_id = f"struct_{uuid.uuid4().hex[:12]}"
    target_seq = "ACDEFGHIKLMNPQRSTVWY"
    cand_seq = "ACDEFGHIKLMNPQRSTVWY"
    cand_seq_hash = compute_sequence_sha256(cand_seq)
    canonical_cid = f"cand_{cand_seq_hash}"
    display_cid = canonical_cid[:17]

    with sqlite_fixture() as session:
        cand_models = seed_test_generation(session, gen_id, struct_id, target_seq, [cand_seq])
        saved_candidate_id = cand_models[0].candidate_id

    gen_service = GenerationService(session_factory=sqlite_fixture)
    pred_dir = tmp_path / "results" / "predicted_structures"
    colab = ColabService(
        session_factory=sqlite_fixture,
        predicted_structures_dir=pred_dir,
        generation_service_instance=gen_service,
    )

    pdb_text = make_test_pdb(cand_seq, chain_id="A", b_factor=91.5)
    pdb_sha = hashlib.sha256(pdb_text.encode("utf-8")).hexdigest()

    manifest = {
        "generation_id": gen_id,
        "batch_id": f"batch_{gen_id}",
        "candidates": [
            {
                "candidate_id": display_cid,
                "sequence": cand_seq,
                "sequence_sha256": cand_seq_hash,
                "structure_file": f"{display_cid}.pdb",
                "mean_plddt": 91.5,
                "is_mock": False,
            }
        ],
    }

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr(f"{display_cid}.pdb", pdb_text)
    buf.seek(0)
    upload_file = UploadFile(file=buf, filename="results.zip")

    import_resp = await colab.import_colab_results_stream(gen_id, upload_file)
    assert import_resp.status == "completed"
    assert import_resp.imported_count == 1

    with sqlite_fixture() as session:
        s_repo = StructurePredictionRepository(session)
        history = s_repo.list_history(saved_candidate_id, "esmfold")
        assert len(history) == 1
        rec = history[0]
        assert rec.candidate_id == saved_candidate_id
        assert rec.status == "completed"
        assert rec.predictor_name == "esmfold"
        assert rec.mean_plddt == pytest.approx(91.5, abs=0.1)
        assert rec.structure_file_sha256 == pdb_sha
        assert rec.is_mock is False
        assert rec.execution_metadata.get("generation_id") == gen_id


@pytest.mark.anyio
async def test_colab_import_retry_idempotency_does_not_duplicate_records(tmp_path, sqlite_fixture):
    """Verifies that re-importing predictions updates existing records without creating duplicates."""
    gen_id = f"gen_{uuid.uuid4().hex[:12]}"
    struct_id = f"struct_{uuid.uuid4().hex[:12]}"
    cand_seq = "ACDEFGHIKLMNPQRSTVWY"
    cand_seq_hash = compute_sequence_sha256(cand_seq)
    canonical_cid = f"cand_{cand_seq_hash}"
    display_cid = canonical_cid[:17]

    with sqlite_fixture() as session:
        cand_models = seed_test_generation(session, gen_id, struct_id, cand_seq, [cand_seq])
        saved_candidate_id = cand_models[0].candidate_id

    gen_service = GenerationService(session_factory=sqlite_fixture)
    pred_dir = tmp_path / "results" / "predicted_structures"
    colab = ColabService(
        session_factory=sqlite_fixture,
        predicted_structures_dir=pred_dir,
        generation_service_instance=gen_service,
    )

    pdb_text = make_test_pdb(cand_seq, chain_id="A", b_factor=88.0)
    manifest = {
        "generation_id": gen_id,
        "batch_id": f"batch_{gen_id}",
        "candidates": [
            {
                "candidate_id": display_cid,
                "sequence": cand_seq,
                "sequence_sha256": cand_seq_hash,
                "structure_file": f"{display_cid}.pdb",
                "mean_plddt": 88.0,
                "is_mock": False,
            }
        ],
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr(f"{display_cid}.pdb", pdb_text)

    # First import
    buf.seek(0)
    await colab.import_colab_results_stream(gen_id, UploadFile(file=buf, filename="results.zip"))

    # Second import (retry)
    buf.seek(0)
    await colab.import_colab_results_stream(gen_id, UploadFile(file=buf, filename="results.zip"))

    with sqlite_fixture() as session:
        s_repo = StructurePredictionRepository(session)
        history = s_repo.list_history(saved_candidate_id, "esmfold")
        assert len(history) == 1
        assert history[0].status == "completed"


@pytest.mark.anyio
async def test_colab_import_db_failure_preserves_disk_artifact_and_rolls_back(tmp_path, sqlite_fixture, monkeypatch):
    """Verifies that DB persistence failure preserves imported PDB on disk, reports 500, and commits no record."""
    gen_id = f"gen_{uuid.uuid4().hex[:12]}"
    struct_id = f"struct_{uuid.uuid4().hex[:12]}"
    cand_seq = "ACDEFGHIKLMNPQRSTVWY"
    cand_seq_hash = compute_sequence_sha256(cand_seq)
    canonical_cid = f"cand_{cand_seq_hash}"
    display_cid = canonical_cid[:17]

    with sqlite_fixture() as session:
        seed_test_generation(session, gen_id, struct_id, cand_seq, [cand_seq])

    gen_service = GenerationService(session_factory=sqlite_fixture)
    pred_dir = tmp_path / "results" / "predicted_structures"
    colab = ColabService(
        session_factory=sqlite_fixture,
        predicted_structures_dir=pred_dir,
        generation_service_instance=gen_service,
    )

    pdb_text = make_test_pdb(cand_seq, chain_id="A", b_factor=88.0)
    expected_pdb_sha = hashlib.sha256(pdb_text.encode("utf-8")).hexdigest()

    manifest = {
        "generation_id": gen_id,
        "batch_id": f"batch_{gen_id}",
        "candidates": [
            {
                "candidate_id": display_cid,
                "sequence": cand_seq,
                "sequence_sha256": cand_seq_hash,
                "structure_file": f"{display_cid}.pdb",
                "mean_plddt": 88.0,
                "is_mock": False,
            }
        ],
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr(f"{display_cid}.pdb", pdb_text)
    buf.seek(0)

    def mock_create(*args, **kwargs):
        raise RuntimeError("Simulated database failure during persistence update")

    monkeypatch.setattr(StructurePredictionRepository, "create", mock_create)

    # 3. Confirms the API reports a persistence failure (500)
    with pytest.raises(HTTPException) as exc_info:
        await colab.import_colab_results_stream(gen_id, UploadFile(file=buf, filename="results.zip"))

    assert exc_info.value.status_code == 500
    assert "Failed to persist structure predictions" in exc_info.value.detail

    # 4. Confirms the imported PDB still exists and its SHA-256 is unchanged
    imported_file = pred_dir / gen_id / f"{display_cid}.pdb"
    assert imported_file.exists(), "Imported PDB file must remain on disk even if DB transaction fails"
    actual_sha = hashlib.sha256(imported_file.read_bytes()).hexdigest()
    assert actual_sha == expected_pdb_sha

    # 5. Confirms no completed prediction record was committed
    with sqlite_fixture() as session:
        s_repo = StructurePredictionRepository(session)
        history = s_repo.list_history(canonical_cid, "esmfold")
        assert len(history) == 0


def test_generation_reconstruct_restores_prediction_after_restart(tmp_path, sqlite_fixture):
    """Verifies that GenerationService reconstructs prediction status from DB and disk."""
    gen_id = f"gen_{uuid.uuid4().hex[:12]}"
    struct_id = f"struct_{uuid.uuid4().hex[:12]}"
    cand_seq = "ACDEFGHIKLMNPQRSTVWY"
    cand_seq_hash = compute_sequence_sha256(cand_seq)
    canonical_cid = f"cand_{cand_seq_hash}"
    display_cid = canonical_cid[:17]
    now_utc = datetime.now(timezone.utc)

    pred_dir = Path("results/predicted_structures") / gen_id
    pred_dir.mkdir(parents=True, exist_ok=True)
    pdb_path = pred_dir / f"{display_cid}.pdb"
    pdb_text = make_test_pdb(cand_seq, chain_id="A", b_factor=85.5)
    pdb_path.write_text(pdb_text, encoding="utf-8")
    pdb_sha = hashlib.sha256(pdb_text.encode("utf-8")).hexdigest()

    try:
        pred_id = f"spred_{uuid.uuid4().hex[:16]}"
        with sqlite_fixture() as session:
            cand_models = seed_test_generation(session, gen_id, struct_id, cand_seq, [cand_seq])
            saved_candidate_id = cand_models[0].candidate_id
            s_repo = StructurePredictionRepository(session)
            s_repo.create(
                prediction_id=pred_id,
                candidate_id=saved_candidate_id,
                predictor_name="esmfold",
                predictor_version="esm-2.0.0",
                checkpoint_version="esmfold_v1",
                status="completed",
                prediction_parameters={"output_format": "pdb"},
                output_structure_path=f"{gen_id}/{display_cid}.pdb",
                output_structure_format="pdb",
                structure_file_sha256=pdb_sha,
                mean_plddt=85.5,
                confidence_provenance="adapter_verified",
                has_pae=False,
                pae_matrix_path=None,
                is_mock=False,
                error_message=None,
                execution_metadata={"generation_id": gen_id},
                started_at=now_utc,
                completed_at=now_utc,
            )
            session.commit()

        gen_service = GenerationService(session_factory=sqlite_fixture)
        resp = gen_service.get_generation(gen_id)

        assert resp.generation_id == gen_id
        assert len(resp.candidates) == 1
        c = resp.candidates[0]
        assert c.structure_prediction_status == "completed"
        assert c.prediction_id == pred_id
        assert c.predicted_structure_path == f"{gen_id}/{display_cid}.pdb"
        assert c.structural_metrics.mean_plddt == pytest.approx(85.5, abs=0.1)
    finally:
        if pdb_path.exists():
            pdb_path.unlink()
        if pred_dir.exists():
            try:
                pred_dir.rmdir()
            except Exception:
                pass


def test_generation_reconstruct_ignores_orphaned_filesystem_pdb_without_db_record(tmp_path, sqlite_fixture):
    """Verifies that orphaned PDB on disk without DB record is NOT marked completed (no fabricated prediction_id)."""
    gen_id = f"gen_{uuid.uuid4().hex[:12]}"
    struct_id = f"struct_{uuid.uuid4().hex[:12]}"
    cand_seq = "ACDEFGHIKLMNPQRSTVWY"
    cand_seq_hash = compute_sequence_sha256(cand_seq)
    canonical_cid = f"cand_{cand_seq_hash}"
    display_cid = canonical_cid[:17]

    pred_dir = Path("results/predicted_structures") / gen_id
    pred_dir.mkdir(parents=True, exist_ok=True)
    pdb_path = pred_dir / f"{display_cid}.pdb"
    pdb_text = make_test_pdb(cand_seq, chain_id="A", b_factor=85.5)
    pdb_path.write_text(pdb_text, encoding="utf-8")

    try:
        with sqlite_fixture() as session:
            seed_test_generation(session, gen_id, struct_id, cand_seq, [cand_seq])

        gen_service = GenerationService(session_factory=sqlite_fixture)
        resp = gen_service.get_generation(gen_id)

        assert len(resp.candidates) == 1
        c = resp.candidates[0]
        assert c.structure_prediction_status in (None, "not_submitted")
        assert c.prediction_id is None
    finally:
        if pdb_path.exists():
            pdb_path.unlink()
        if pred_dir.exists():
            try:
                pred_dir.rmdir()
            except Exception:
                pass


def test_evaluation_service_respects_not_submitted_candidate_without_db_override(tmp_path, sqlite_fixture):
    """Verifies that EvaluationService respects not_submitted status and does not override it from DB."""
    gen_id = f"gen_{uuid.uuid4().hex[:12]}"
    struct_id = f"struct_{uuid.uuid4().hex[:12]}"
    cand_seq = "ACDEFGHIKLMNPQRSTVWY"
    cand_seq_hash = compute_sequence_sha256(cand_seq)
    canonical_cid = f"cand_{cand_seq_hash}"
    display_cid = canonical_cid[:17]
    now_utc = datetime.now(timezone.utc)

    # Seed target structure
    target_pdb = tmp_path / f"{struct_id}.pdb"
    target_pdb.write_text(make_test_pdb(cand_seq, chain_id="A"), encoding="utf-8")
    structure_service._structures[struct_id] = str(target_pdb)

    pred_dir = tmp_path / "results" / "predicted_structures"
    gen_pred_dir = pred_dir / gen_id
    gen_pred_dir.mkdir(parents=True, exist_ok=True)

    # Seed DB with generation, candidate, and completed prediction in DB
    pred_id = f"spred_{uuid.uuid4().hex[:16]}"
    with sqlite_fixture() as session:
        cand_models = seed_test_generation(session, gen_id, struct_id, cand_seq, [cand_seq])
        saved_candidate_id = cand_models[0].candidate_id
        s_repo = StructurePredictionRepository(session)
        s_repo.create(
            prediction_id=pred_id,
            candidate_id=saved_candidate_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            checkpoint_version="esmfold_v1",
            status="completed",
            prediction_parameters={"output_format": "pdb"},
            output_structure_path=f"{gen_id}/{display_cid}.pdb",
            output_structure_format="pdb",
            structure_file_sha256="0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
            mean_plddt=85.5,
            confidence_provenance="adapter_verified",
            has_pae=False,
            pae_matrix_path=None,
            is_mock=False,
            error_message=None,
            execution_metadata={"generation_id": gen_id},
            started_at=now_utc,
            completed_at=now_utc,
        )
        session.commit()

    # Create candidate deliberately marked as 'not_submitted' in generation_service in-memory cache
    cand_rec = CandidateRecord(
        candidate_id=display_cid,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        structure_prediction_status="not_submitted",
        prediction_id=None,
        predicted_structure_path=None,
    )
    gen_resp = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=struct_id,
        selected_chain="A",
        model_index=0,
        target_sequence=cand_seq,
        target_sequence_length=len(cand_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=1,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp=now_utc.isoformat(),
    )

    gen_service = GenerationService(session_factory=sqlite_fixture)
    gen_service._generation_results[gen_id] = gen_resp

    eval_service = EvaluationService(
        predicted_structures_dir=pred_dir,
        session_factory=sqlite_fixture,
        generation_service_instance=gen_service,
    )

    eval_resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id)

    assert eval_resp.total_candidates == 1
    assert eval_resp.evaluated_candidates == 0
    assert eval_resp.skipped_candidates == 1
    assert eval_resp.items[0].status == "skipped"
    assert "does not have a completed 3D structure prediction" in eval_resp.items[0].skip_reason


def test_cross_generation_prediction_isolation(tmp_path, sqlite_fixture):
    """Verifies that a prediction belonging to gen_A is never restored into gen_B even if both share the sequence."""
    gen_a = f"gen_a_{uuid.uuid4().hex[:8]}"
    gen_b = f"gen_b_{uuid.uuid4().hex[:8]}"
    struct_id = f"struct_{uuid.uuid4().hex[:8]}"
    shared_seq = "ACDEFGHIKLMNPQRSTVWY"
    seq_hash = compute_sequence_sha256(shared_seq)
    canonical_cid = f"cand_{seq_hash}"
    display_cid = canonical_cid[:17]
    now_utc = datetime.now(timezone.utc)

    # Seed gen_a with candidate
    with sqlite_fixture() as session:
        cand_models_a = seed_test_generation(session, gen_a, struct_id, shared_seq, [shared_seq])
        saved_cid = cand_models_a[0].candidate_id
        # Seed gen_b with the exact same candidate
        gen_repo = GenerationRepository(session)
        gen_repo.create(generation_id=gen_b, prompt_source=f"{struct_id}:A", status="completed", total_candidates=1)
        prov_id_b = f"prov_{uuid.uuid4().hex}"[:64]
        gen_repo.add_provenance(
            provenance_id=prov_id_b,
            generation_id=gen_b,
            candidate_id=saved_cid,
            generator_name="proteinmpnn",
            attempt_number=1,
            model_name="proteinmpnn",
            model_version="1.0.0",
            score=1.5,
            raw_metadata={"candidate_order": 0},
        )
        session.commit()

    # Create physical PDB on disk
    pred_dir = Path("results/predicted_structures") / gen_a
    pred_dir.mkdir(parents=True, exist_ok=True)
    pdb_path = pred_dir / f"{display_cid}.pdb"
    pdb_text = make_test_pdb(shared_seq, chain_id="A", b_factor=89.0)
    pdb_path.write_text(pdb_text, encoding="utf-8")
    pdb_sha = hashlib.sha256(pdb_text.encode("utf-8")).hexdigest()

    try:
        # Create completed prediction record for gen_a
        pred_id_a = f"spred_a_{uuid.uuid4().hex[:12]}"
        with sqlite_fixture() as session:
            s_repo = StructurePredictionRepository(session)
            s_repo.create(
                prediction_id=pred_id_a,
                candidate_id=saved_cid,
                predictor_name="esmfold",
                predictor_version="esm-2.0.0",
                checkpoint_version="esmfold_v1",
                status="completed",
                prediction_parameters={"output_format": "pdb"},
                output_structure_path=f"{gen_a}/{display_cid}.pdb",
                output_structure_format="pdb",
                structure_file_sha256=pdb_sha,
                mean_plddt=89.0,
                confidence_provenance="adapter_verified",
                has_pae=False,
                pae_matrix_path=None,
                is_mock=False,
                error_message=None,
                execution_metadata={"generation_id": gen_a},
                started_at=now_utc,
                completed_at=now_utc,
            )
            session.commit()

        gen_service = GenerationService(session_factory=sqlite_fixture)

        # 1. gen_a recovers the prediction
        resp_a = gen_service.get_generation(gen_a)
        assert resp_a.candidates[0].structure_prediction_status == "completed"
        assert resp_a.candidates[0].prediction_id == pred_id_a

        # 2. gen_b MUST NOT recover gen_a's prediction
        resp_b = gen_service.get_generation(gen_b)
        assert resp_b.candidates[0].structure_prediction_status in (None, "not_submitted")
        assert resp_b.candidates[0].prediction_id is None
        assert resp_b.candidates[0].predicted_structure_path is None
    finally:
        if pdb_path.exists():
            pdb_path.unlink()
        if pred_dir.exists():
            try:
                pred_dir.rmdir()
            except Exception:
                pass


def test_recovery_safeguards_strictly_exclude_invalid_conditions(tmp_path, sqlite_fixture):
    """Verifies that mock, non-esmfold, failed status, and sequence discordance are never recovered."""
    gen_id = f"gen_safe_{uuid.uuid4().hex[:8]}"
    struct_id = f"struct_{uuid.uuid4().hex[:8]}"
    cand_seq = "ACDEFGHIKLMNPQRSTVWY"
    seq_hash = compute_sequence_sha256(cand_seq)
    canonical_cid = f"cand_{seq_hash}"
    display_cid = canonical_cid[:17]
    now_utc = datetime.now(timezone.utc)

    with sqlite_fixture() as session:
        cand_models = seed_test_generation(session, gen_id, struct_id, cand_seq, [cand_seq])
        saved_cid = cand_models[0].candidate_id

    pred_dir = Path("results/predicted_structures") / gen_id
    pred_dir.mkdir(parents=True, exist_ok=True)
    pdb_path = pred_dir / f"{display_cid}.pdb"
    # Write valid PDB
    pdb_path.write_text(make_test_pdb(cand_seq, chain_id="A", b_factor=85.0), encoding="utf-8")

    try:
        gen_service = GenerationService(session_factory=sqlite_fixture)

        # Case 1: is_mock = True -> must be excluded
        dummy_sha = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
        with sqlite_fixture() as session:
            s_repo = StructurePredictionRepository(session)
            s_repo.create(
                prediction_id=f"spred_mock_{uuid.uuid4().hex[:8]}",
                candidate_id=saved_cid,
                predictor_name="esmfold",
                predictor_version="esm-2.0.0",
                status="completed",
                output_structure_path=f"{gen_id}/{display_cid}.pdb",
                output_structure_format="pdb",
                structure_file_sha256=dummy_sha,
                mean_plddt=85.0,
                is_mock=True,
                execution_metadata={"generation_id": gen_id},
                started_at=now_utc,
                completed_at=now_utc,
            )
            session.commit()

        resp = gen_service.get_generation(gen_id)
        assert resp.candidates[0].structure_prediction_status in (None, "not_submitted")

        # Case 2: predictor_name != 'esmfold' -> must be excluded
        with sqlite_fixture() as session:
            s_repo = StructurePredictionRepository(session)
            s_repo.create(
                prediction_id=f"spred_af_{uuid.uuid4().hex[:8]}",
                candidate_id=saved_cid,
                predictor_name="alphafold",
                predictor_version="2.0.0",
                status="completed",
                output_structure_path=f"{gen_id}/{display_cid}.pdb",
                output_structure_format="pdb",
                structure_file_sha256=dummy_sha,
                mean_plddt=85.0,
                is_mock=False,
                execution_metadata={"generation_id": gen_id},
                started_at=now_utc,
                completed_at=now_utc,
            )
            session.commit()

        resp = gen_service.get_generation(gen_id)
        assert resp.candidates[0].structure_prediction_status in (None, "not_submitted")

        # Case 3: status != 'completed' (e.g. failed) -> must be excluded
        with sqlite_fixture() as session:
            s_repo = StructurePredictionRepository(session)
            s_repo.create(
                prediction_id=f"spred_fail_{uuid.uuid4().hex[:8]}",
                candidate_id=saved_cid,
                predictor_name="esmfold",
                predictor_version="esm-2.0.0",
                status="failed",
                output_structure_path=f"{gen_id}/{display_cid}.pdb",
                output_structure_format=None,
                structure_file_sha256=None,
                mean_plddt=None,
                is_mock=False,
                error_message="Simulated failure",
                execution_metadata={"generation_id": gen_id},
                started_at=now_utc,
                completed_at=now_utc,
            )
            session.commit()

        resp = gen_service.get_generation(gen_id)
        assert resp.candidates[0].structure_prediction_status in (None, "not_submitted")

        # Case 4: Sequence mismatch in PDB -> must be excluded
        diff_seq = "WCDEFGHIKLMNPQRSTVWY"  # mutated first residue
        pdb_path.write_text(make_test_pdb(diff_seq, chain_id="A", b_factor=85.0), encoding="utf-8")
        diff_sha = hashlib.sha256(pdb_path.read_bytes()).hexdigest()
        with sqlite_fixture() as session:
            s_repo = StructurePredictionRepository(session)
            s_repo.create(
                prediction_id=f"spred_mismatch_{uuid.uuid4().hex[:8]}",
                candidate_id=saved_cid,
                predictor_name="esmfold",
                predictor_version="esm-2.0.0",
                status="completed",
                output_structure_path=f"{gen_id}/{display_cid}.pdb",
                output_structure_format="pdb",
                structure_file_sha256=diff_sha,
                mean_plddt=85.0,
                is_mock=False,
                execution_metadata={"generation_id": gen_id},
                started_at=now_utc,
                completed_at=now_utc,
            )
            session.commit()

        resp = gen_service.get_generation(gen_id)
        assert resp.candidates[0].structure_prediction_status in (None, "not_submitted")
    finally:
        if pdb_path.exists():
            pdb_path.unlink()
        if pred_dir.exists():
            try:
                pred_dir.rmdir()
            except Exception:
                pass
