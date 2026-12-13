"""Isolated API and security tests for Stage 2 Structure Studio backend endpoints.

Covers:
1. Target PDB serving (GET /api/structure/{structure_id}/pdb)
2. Candidate ESMFold PDB serving (GET /api/generation/{generation_id}/candidates/{candidate_id}/pdb)
3. Canonical Kabsch transform & reconciliation exposure in structural evaluation GET endpoints

All tests run strictly against temporary SQLite databases and temporary artifact directories.
Production data/ipdp.db and historical artifacts are never read or mutated.
"""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
from typing import Any, Dict, List, Optional
import uuid
from unittest.mock import patch

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.orm import Session, sessionmaker

from backend.main import app
from backend.persistence.models.base import Base
from backend.persistence.models.generation import (
    CandidateModel,
    GenerationCandidateModel,
    GenerationModel,
)
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.models.structural_provenance import StructuralEvaluationReconciliationModel
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.session import configure_sqlite_engine
from backend.services.colab_service import colab_service
from backend.services.evaluation_service import EVALUATION_CONFIG_VERSION, evaluation_service
from backend.services.generation_service import generation_service
from backend.services.property_service import property_service
from backend.services.ranking_service import ranking_service
from backend.services.structural_reconciliation_service import structural_reconciliation_service
from backend.services.structure_service import structure_service
from structure_evaluation.comparison import StructuralComparator
from structure_evaluation.structure_parser import PDB_MOCK_MARKER, StructureParser


TEST_SEQ = "NLYIQWLKDGGPSSGRPPPS"  # 20 aa matching sample_data/1L2Y.pdb chain A
THREE_MAP = {
    "A": "ALA", "R": "ARG", "N": "ASN", "D": "ASP", "C": "CYS",
    "Q": "GLN", "E": "GLU", "G": "GLY", "H": "HIS", "I": "ILE",
    "L": "LEU", "K": "LYS", "M": "MET", "F": "PHE", "P": "PRO",
    "S": "SER", "T": "THR", "W": "TRP", "Y": "TYR", "V": "VAL",
}


def _make_noncollinear_pdb(
    sequence: str,
    *,
    chain_id: str = "A",
    plddt: float = 88.5,
    rot_deg: float = 18.0,
    shift: tuple[float, float, float] = (4.0, -2.5, 6.0),
    is_mock: bool = False,
) -> bytes:
    """Create valid single-model helical PDB bytes with deterministic rigid transformation."""
    lines: List[str] = []
    if is_mock:
        lines.append(PDB_MOCK_MARKER)
    else:
        lines.append("HEADER    ESMFOLD PREDICTED STRUCTURE")
    theta = math.radians(rot_deg)
    c, s = math.cos(theta), math.sin(theta)
    atom_num = 1
    for i, aa in enumerate(sequence, start=1):
        res3 = THREE_MAP.get(aa, "ALA")
        angle = i * 0.65
        x0 = 2.3 * math.cos(angle)
        y0 = 2.3 * math.sin(angle)
        z0 = 1.5 * i
        x = c * x0 - s * y0 + shift[0]
        y = s * x0 + c * y0 + shift[1]
        z = z0 + shift[2]
        bf = min(100.0, max(0.0, plddt + ((i % 5) - 2) * 0.5))
        lines.append(
            f"ATOM  {atom_num:5d}  CA  {res3:3s} {chain_id}{i:4d}    "
            f"{x:8.3f}{y:8.3f}{z:8.3f}  1.00{bf:6.2f}           C"
        )
        atom_num += 1
    lines.extend(["TER", "END"])
    return ("\n".join(lines) + "\n").encode("utf-8")


@pytest.fixture
def studio_env(tmp_path: Path, monkeypatch):
    """Isolated FastAPI TestClient + temp SQLite DB + temp target/predicted structure directories."""
    db_file = tmp_path / f"studio_{uuid.uuid4().hex[:8]}.db"
    upload_dir = tmp_path / "uploads"
    pred_dir = tmp_path / "predicted_structures"
    upload_dir.mkdir(parents=True, exist_ok=True)
    pred_dir.mkdir(parents=True, exist_ok=True)

    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False},
        echo=False,
    )
    configure_sqlite_engine(engine)

    # Create tables + append-only triggers for reconciliations
    Base.metadata.create_all(bind=engine)
    trigger_no_update = """
    CREATE TRIGGER IF NOT EXISTS trg_ser_no_update
    BEFORE UPDATE ON structural_evaluation_reconciliations
    BEGIN
        SELECT RAISE(ABORT, 'structural_evaluation_reconciliations is append-only: UPDATE operations are strictly prohibited');
    END;
    """
    trigger_no_delete = """
    CREATE TRIGGER IF NOT EXISTS trg_ser_no_delete
    BEFORE DELETE ON structural_evaluation_reconciliations
    BEGIN
        SELECT RAISE(ABORT, 'structural_evaluation_reconciliations is append-only: DELETE operations are strictly prohibited');
    END;
    """
    trigger_validate_supersession = """
    CREATE TRIGGER IF NOT EXISTS trg_ser_validate_supersession
    BEFORE INSERT ON structural_evaluation_reconciliations
    WHEN NEW.supersedes_reconciliation_id IS NOT NULL
    BEGIN
        SELECT CASE
            WHEN NOT EXISTS (
                SELECT 1 FROM structural_evaluation_reconciliations parent
                WHERE parent.reconciliation_id = NEW.supersedes_reconciliation_id
            ) THEN RAISE(ABORT, 'Superseded parent reconciliation_id does not exist')
            WHEN NOT EXISTS (
                SELECT 1 FROM structural_evaluation_reconciliations parent
                WHERE parent.reconciliation_id = NEW.supersedes_reconciliation_id
                  AND parent.generation_id = NEW.generation_id
                  AND parent.candidate_id = NEW.candidate_id
                  AND parent.prediction_id = NEW.prediction_id
                  AND parent.target_structure_id = NEW.target_structure_id
                  AND parent.target_chain_id = NEW.target_chain_id
                  AND parent.revision_number = NEW.revision_number - 1
            ) THEN RAISE(ABORT, 'Child revision must match parent scientific identity and equal parent revision_number + 1')
        END;
    END;
    """

    with engine.connect() as conn:
        for ddl in (trigger_no_update, trigger_no_delete, trigger_validate_supersession):
            conn.execute(text(ddl))
        conn.commit()

    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    orig_upload_dir = structure_service.upload_dir
    orig_colab_dir = colab_service.predicted_structures_dir
    orig_eval_dir = evaluation_service.predicted_structures_dir
    orig_colab_sf = colab_service._session_factory
    orig_gen_sf = generation_service._session_factory
    orig_eval_sf = evaluation_service._session_factory
    orig_prop_sf = property_service._session_factory
    orig_rank_sf = ranking_service._session_factory

    structure_service.clear()
    generation_service.clear()
    colab_service.clear()
    evaluation_service.clear()

    structure_service.upload_dir = str(upload_dir)
    colab_service.predicted_structures_dir = pred_dir
    evaluation_service.predicted_structures_dir = pred_dir
    monkeypatch.setattr("backend.main.get_session_factory", lambda: factory)

    try:
        with TestClient(app) as client:
            yield {
                "client": client,
                "factory": factory,
                "upload_dir": upload_dir,
                "pred_dir": pred_dir,
                "tmp_path": tmp_path,
            }
    finally:
        structure_service.clear()
        generation_service.clear()
        colab_service.clear()
        evaluation_service.clear()
        structure_service.upload_dir = orig_upload_dir
        colab_service.predicted_structures_dir = orig_colab_dir
        evaluation_service.predicted_structures_dir = orig_eval_dir
        colab_service.set_session_factory(orig_colab_sf)
        generation_service.set_session_factory(orig_gen_sf)
        evaluation_service.set_session_factory(orig_eval_sf)
        property_service.set_session_factory(orig_prop_sf)
        ranking_service.set_session_factory(orig_rank_sf)
        engine.dispose()


def _seed_cohort_and_prediction(
    factory: sessionmaker,
    pred_dir: Path,
    *,
    generation_id: str = "gen_studio_test01",
    structure_id: str = "struct_target_01",
    sequence: str = TEST_SEQ,
    pdb_bytes: Optional[bytes] = None,
    pred_status: str = "completed",
    pred_format: Optional[str] = "pdb",
    is_mock: bool = False,
    omit_sha: bool = False,
    wrong_sha: Optional[str] = None,
    omit_gen_metadata: bool = False,
    rel_path_override: Optional[str] = None,
) -> Dict[str, Any]:
    """Seed generation, candidate, and structure prediction records in isolated DB."""
    seq_sha = hashlib.sha256(sequence.encode("utf-8")).hexdigest()
    cand_id = f"cand_{seq_sha}"
    pred_id = f"spred_{uuid.uuid4().hex[:24]}"
    raw_bytes = pdb_bytes if pdb_bytes is not None else _make_noncollinear_pdb(sequence, is_mock=is_mock)
    file_sha = hashlib.sha256(raw_bytes).hexdigest().lower()

    if rel_path_override is not None:
        rel_path = rel_path_override
    else:
        rel_path = f"{generation_id}/{cand_id}.pdb"
        target_file = pred_dir / rel_path
        target_file.parent.mkdir(parents=True, exist_ok=True)
        target_file.write_bytes(raw_bytes)

    stored_sha = None if omit_sha else (wrong_sha or file_sha)
    exec_meta = None if omit_gen_metadata else {"generation_id": generation_id, "chain_id": "A"}

    with factory() as session:
        if session.get(GenerationModel, generation_id) is None:
            session.add(
                GenerationModel(
                    generation_id=generation_id,
                    prompt_source=f"{structure_id}:A",
                    status="completed",
                    total_candidates=1,
                )
            )
        if session.get(CandidateModel, cand_id) is None:
            session.add(
                CandidateModel(
                    candidate_id=cand_id,
                    sequence_sha256=seq_sha,
                    sequence_text=sequence,
                    sequence_length=len(sequence),
                )
            )
        session.add(
            GenerationCandidateModel(
                provenance_id=f"gc_{uuid.uuid4().hex[:20]}",
                generation_id=generation_id,
                candidate_id=cand_id,
                generator_name="proteinmpnn",
                attempt_number=1,
                model_name="proteinmpnn",
                model_version="v1",
            )
        )
        session.add(
            StructurePredictionModel(
                prediction_id=pred_id,
                candidate_id=cand_id,
                predictor_name="esmfold",
                predictor_version="esm-2.0.0",
                status=pred_status,
                output_structure_path=rel_path if pred_status == "completed" else None,
                output_structure_format=pred_format if pred_status == "completed" else None,
                structure_file_sha256=stored_sha if pred_status == "completed" else None,
                mean_plddt=88.5 if pred_status == "completed" else None,
                confidence_provenance="user_declared" if pred_status == "completed" else None,
                is_mock=is_mock,
                execution_metadata=exec_meta,
            )
        )
        session.commit()

    return {
        "generation_id": generation_id,
        "candidate_id": cand_id,
        "short_candidate_id": cand_id[:17],
        "prediction_id": pred_id,
        "pdb_bytes": raw_bytes,
        "sha256": file_sha,
    }


def _compute_real_eval_artifacts(
    target_pdb_bytes: bytes,
    target_id: str,
    cand_pdb_bytes: bytes,
    cand_id: str,
    sequence: str,
):
    """Run real Biotite parser & Kabsch comparator on test fixtures."""
    parser = StructureParser()
    comparator = StructuralComparator()
    t_rec = parser.parse(target_pdb_bytes, structure_id=target_id, chain_id="A", is_mock=False)
    c_rec = parser.parse(cand_pdb_bytes, structure_id=cand_id, candidate_sequence=sequence, is_mock=False)
    comp = comparator.compare(t_rec, c_rec, allow_mock=False)
    t_sha = hashlib.sha256(target_pdb_bytes).hexdigest().lower()
    cfg = {
        "config_version": EVALUATION_CONFIG_VERSION,
        "tm_score_type": "fixed_alignment_tm_score",
        "alignment_method": "global_needleman_wunsch",
        "alignment_matrix": "BLOSUM62",
        "gap_open_score": -10.0,
        "gap_extend_score": -0.5,
        "superposition_method": "kabsch_svd_proper_rotation",
        "collinearity_threshold": 1e-6,
        "parser_name": "BiotiteStructureParser",
        "parser_version": "2.0.0",
        "d0_formula": "zhang_skolnick_target_length",
        "min_valid_coordinate_pairs": 3,
        "coverage_policy": "target_and_candidate_resolved_ca",
        "target_artifact_sha256": t_sha,
        "is_mock": False,
    }
    return comp, cfg


# =============================================================================
# Part 1 — Target PDB Retrieval Tests (GET /api/structure/{structure_id}/pdb)
# =============================================================================

def test_target_pdb_exact_bytes_and_rehydration_without_processing(studio_env):
    client: TestClient = studio_env["client"]
    src_bytes = Path("sample_data/1L2Y.pdb").read_bytes()

    up = client.post(
        "/api/structure/upload",
        files={"file": ("1L2Y.pdb", src_bytes, "application/octet-stream")},
    )
    assert up.status_code == 201
    struct_id = up.json()["structure_id"]

    # Simulate fresh process restart: clear in-memory _structures and _processed_results
    structure_service.clear()

    res = client.get(f"/api/structure/{struct_id}/pdb")
    assert res.status_code == 200
    assert res.content == src_bytes
    assert "chemical/x-pdb" in res.headers["content-type"]
    assert f'filename="{struct_id}.pdb"' in res.headers["content-disposition"]
    assert res.headers["x-artifact-sha256"] == hashlib.sha256(src_bytes).hexdigest().lower()
    # Must never leak server filesystem paths
    assert str(studio_env["upload_dir"]) not in res.headers["content-disposition"]
    # Processing POST was never called
    assert struct_id not in structure_service._processed_results


def test_target_pdb_missing_invalid_and_traversal_rejected(studio_env):
    client: TestClient = studio_env["client"]

    # Unknown valid-format ID -> 404
    missing = client.get("/api/structure/struct_missing_999/pdb")
    assert missing.status_code == 404
    assert "uploads" not in missing.text.lower()

    # Traversal / unsafe IDs
    for bad_id in ("..%2Fsecret", "bad:colon", "bad$char"):
        r = client.get(f"/api/structure/{bad_id}/pdb")
        assert r.status_code in (400, 404)

    # Direct service-level traversal check
    with pytest.raises(Exception) as exc_info:
        structure_service.get_structure_pdb_bytes("../escape")
    assert exc_info.value.status_code == 400


def _require_real_symlinks() -> bool:
    """Return True when real OS symlinks are mandatory (POSIX or strict CI env)."""
    return os.name == "posix" or os.environ.get("PROTEONOVA_REQUIRE_REAL_SYMLINKS") == "1"


@contextmanager
def _symlink_or_windows_fallback(
    link_path: Path,
    target_path: Path,
    *,
    target_is_directory: bool = False,
    fallback_setup=None,
):
    """Create a real symlink; allow mocked Path.is_symlink ONLY on unprivileged Windows."""
    real_is_symlink = Path.is_symlink
    try:
        link_path.symlink_to(target_path, target_is_directory=target_is_directory)
    except OSError as exc:
        if _require_real_symlinks():
            raise AssertionError(
                f"Real filesystem symlink creation is required on POSIX / when "
                f"PROTEONOVA_REQUIRE_REAL_SYMLINKS=1, failed for {link_path} -> {target_path}: {exc}"
            ) from exc
        if fallback_setup is not None:
            fallback_setup()
        with patch.object(
            Path,
            "is_symlink",
            autospec=True,
            side_effect=lambda p: True if p == link_path else real_is_symlink(p),
        ):
            yield True
    else:
        yield False


def test_target_pdb_symlink_escape_internal_and_root_rejected(studio_env):
    client: TestClient = studio_env["client"]
    upload_dir: Path = studio_env["upload_dir"]
    src_bytes = Path("sample_data/1L2Y.pdb").read_bytes()

    outside_file = studio_env["tmp_path"] / "outside_secret.pdb"
    outside_file.write_bytes(src_bytes)

    real_internal = upload_dir / "struct_real_internal.pdb"
    real_internal.write_bytes(src_bytes)

    def _run_symlink_check(link_path: Path, target_path: Path, target_is_dir: bool = False):
        def _fallback():
            if not link_path.exists() and not target_is_dir:
                link_path.write_bytes(src_bytes)

        with _symlink_or_windows_fallback(
            link_path,
            target_path,
            target_is_directory=target_is_dir,
            fallback_setup=_fallback,
        ) as used_mock:
            if _require_real_symlinks():
                assert not used_mock
            return client.get("/api/structure/struct_symlink_test/pdb")

    # 1. External symlink escape from upload_dir
    res_ext = _run_symlink_check(upload_dir / "struct_symlink_test.pdb", outside_file)
    assert res_ext.status_code == 400
    assert "symlink" in res_ext.json()["detail"].lower()
    if (upload_dir / "struct_symlink_test.pdb").exists() or (upload_dir / "struct_symlink_test.pdb").is_symlink():
        (upload_dir / "struct_symlink_test.pdb").unlink()

    # 2. Internal symlink inside upload_dir (pointing to another valid file in upload_dir)
    res_int = _run_symlink_check(upload_dir / "struct_symlink_test.pdb", real_internal)
    assert res_int.status_code == 400
    assert "symlink" in res_int.json()["detail"].lower()
    if (upload_dir / "struct_symlink_test.pdb").exists() or (upload_dir / "struct_symlink_test.pdb").is_symlink():
        (upload_dir / "struct_symlink_test.pdb").unlink()

    # 3. Symlinked upload root directory
    sym_root = studio_env["tmp_path"] / "uploads_symlink_root"
    orig_upload_dir = structure_service.upload_dir
    try:
        structure_service.upload_dir = str(sym_root)
        with _symlink_or_windows_fallback(
            sym_root,
            upload_dir,
            target_is_directory=True,
            fallback_setup=lambda: sym_root.mkdir(parents=True, exist_ok=True),
        ) as used_mock:
            if _require_real_symlinks():
                assert not used_mock
            res_root = client.get("/api/structure/struct_real_internal/pdb")
        assert res_root.status_code == 400
        assert "symlink" in res_root.json()["detail"].lower()
    finally:
        structure_service.upload_dir = orig_upload_dir


# =============================================================================
# Part 2 — Candidate PDB Retrieval Tests
# =============================================================================

def test_candidate_pdb_valid_retrieval_and_no_db_mutation(studio_env):
    client: TestClient = studio_env["client"]
    factory: sessionmaker = studio_env["factory"]
    pred_dir: Path = studio_env["pred_dir"]

    seeded = _seed_cohort_and_prediction(factory, pred_dir, generation_id="gen_cand_ok_01")

    with factory() as s:
        before_preds = s.scalar(select(func.count(StructurePredictionModel.prediction_id)))
        before_evals = s.scalar(select(func.count(StructuralEvaluationModel.evaluation_id)))

    # Accepts both canonical and 17-char prefix candidate IDs
    for req_cid in (seeded["candidate_id"], seeded["short_candidate_id"]):
        res = client.get(f"/api/generation/{seeded['generation_id']}/candidates/{req_cid}/pdb")
        assert res.status_code == 200
        assert res.content == seeded["pdb_bytes"]
        assert "chemical/x-pdb" in res.headers["content-type"]
        actual_sha = hashlib.sha256(res.content).hexdigest().lower()
        assert res.headers["x-artifact-sha256"] == actual_sha == seeded["sha256"]
        assert res.headers["x-prediction-id"] == seeded["prediction_id"]
        assert res.headers["x-confidence-provenance"] == "user_declared"
        assert str(pred_dir) not in res.headers["content-disposition"]

    with factory() as s:
        assert s.scalar(select(func.count(StructurePredictionModel.prediction_id))) == before_preds
        assert s.scalar(select(func.count(StructuralEvaluationModel.evaluation_id))) == before_evals


def test_candidate_pdb_wrong_gen_and_non_member_rejected(studio_env):
    client: TestClient = studio_env["client"]
    factory: sessionmaker = studio_env["factory"]
    pred_dir: Path = studio_env["pred_dir"]

    seeded = _seed_cohort_and_prediction(factory, pred_dir, generation_id="gen_owner_01")
    with factory() as s:
        s.add(GenerationModel(generation_id="gen_other_02", prompt_source="struct_x:A", status="completed", total_candidates=0))
        s.commit()

    # Non-existent generation
    assert client.get(f"/api/generation/gen_unknown_99/candidates/{seeded['candidate_id']}/pdb").status_code == 404
    # Candidate does not belong to gen_other_02
    res_other = client.get(f"/api/generation/gen_other_02/candidates/{seeded['candidate_id']}/pdb")
    assert res_other.status_code == 404


def test_candidate_pdb_missing_and_ambiguous_predictions(studio_env):
    client: TestClient = studio_env["client"]
    factory: sessionmaker = studio_env["factory"]
    pred_dir: Path = studio_env["pred_dir"]

    # Missing completed prediction (failed status)
    s_fail = _seed_cohort_and_prediction(
        factory, pred_dir, generation_id="gen_missing_pred", pred_status="failed"
    )
    assert client.get(f"/api/generation/gen_missing_pred/candidates/{s_fail['candidate_id']}/pdb").status_code == 404

    # Multiple ambiguous completed predictions in same generation
    s_ambig = _seed_cohort_and_prediction(factory, pred_dir, generation_id="gen_ambig_pred")
    with factory() as s:
        s.add(
            StructurePredictionModel(
                prediction_id=f"spred_{uuid.uuid4().hex[:24]}",
                candidate_id=s_ambig["candidate_id"],
                predictor_name="esmfold",
                predictor_version="esm-2.0.0",
                status="completed",
                output_structure_path=f"gen_ambig_pred/{s_ambig['candidate_id']}.pdb",
                output_structure_format="pdb",
                structure_file_sha256=s_ambig["sha256"],
                mean_plddt=88.5,
                confidence_provenance="user_declared",
                is_mock=False,
                execution_metadata={"generation_id": "gen_ambig_pred"},
            )
        )
        s.commit()

    res_ambig = client.get(f"/api/generation/gen_ambig_pred/candidates/{s_ambig['candidate_id']}/pdb")
    assert res_ambig.status_code == 409
    assert "ambiguous" in res_ambig.json()["detail"].lower()


def test_candidate_pdb_security_corrupted_missing_hash_mock_format_legacy_and_escapes(studio_env):
    client: TestClient = studio_env["client"]
    factory: sessionmaker = studio_env["factory"]
    pred_dir: Path = studio_env["pred_dir"]

    # 1. SHA-256 mismatch
    s_sha = _seed_cohort_and_prediction(
        factory, pred_dir, generation_id="gen_bad_sha", wrong_sha="a" * 64
    )
    assert client.get(f"/api/generation/gen_bad_sha/candidates/{s_sha['candidate_id']}/pdb").status_code == 409

    # 2. Missing persisted SHA-256
    s_nosha = _seed_cohort_and_prediction(
        factory, pred_dir, generation_id="gen_no_sha", omit_sha=True
    )
    assert client.get(f"/api/generation/gen_no_sha/candidates/{s_nosha['candidate_id']}/pdb").status_code == 409

    # 3. Mock prediction flag
    s_mock = _seed_cohort_and_prediction(
        factory, pred_dir, generation_id="gen_mock_flag", is_mock=True
    )
    assert client.get(f"/api/generation/gen_mock_flag/candidates/{s_mock['candidate_id']}/pdb").status_code == 403

    # 4. Unsupported format ('mmcif')
    s_fmt = _seed_cohort_and_prediction(
        factory, pred_dir, generation_id="gen_bad_fmt", pred_format="mmcif"
    )
    assert client.get(f"/api/generation/gen_bad_fmt/candidates/{s_fmt['candidate_id']}/pdb").status_code == 400

    # 5. Legacy prediction missing execution_metadata.generation_id (fail closed)
    s_leg = _seed_cohort_and_prediction(
        factory, pred_dir, generation_id="gen_legacy_no_meta", omit_gen_metadata=True
    )
    assert client.get(f"/api/generation/gen_legacy_no_meta/candidates/{s_leg['candidate_id']}/pdb").status_code == 404

    # 6. Missing artifact on disk
    s_miss = _seed_cohort_and_prediction(
        factory,
        pred_dir,
        generation_id="gen_missing_file",
        rel_path_override="gen_missing_file/does_not_exist.pdb",
    )
    assert client.get(f"/api/generation/gen_missing_file/candidates/{s_miss['candidate_id']}/pdb").status_code == 404

    # 7. Path traversal escape (`../outside.pdb`)
    outside = studio_env["tmp_path"] / "outside.pdb"
    outside_bytes = _make_noncollinear_pdb(TEST_SEQ)
    outside.write_bytes(outside_bytes)
    s_trav = _seed_cohort_and_prediction(
        factory,
        pred_dir,
        generation_id="gen_traversal",
        pdb_bytes=outside_bytes,
        rel_path_override="../outside.pdb",
    )
    assert client.get(f"/api/generation/gen_traversal/candidates/{s_trav['candidate_id']}/pdb").status_code == 400

    # 8. Direct leaf symlink escape (real symlink on POSIX; targeted fallback only on unprivileged Windows)
    s_sym = _seed_cohort_and_prediction(
        factory,
        pred_dir,
        generation_id="gen_symlink",
        pdb_bytes=outside_bytes,
        rel_path_override="gen_symlink/link.pdb",
    )
    sym_target = pred_dir / "gen_symlink" / "link.pdb"
    sym_target.parent.mkdir(parents=True, exist_ok=True)
    with _symlink_or_windows_fallback(
        sym_target,
        outside,
        fallback_setup=lambda: sym_target.write_bytes(outside_bytes),
    ) as used_mock:
        if _require_real_symlinks():
            assert not used_mock
        res_sym = client.get(f"/api/generation/gen_symlink/candidates/{s_sym['candidate_id']}/pdb")
        assert res_sym.status_code == 400
        assert "symlink" in res_sym.json()["detail"].lower()


def test_candidate_pdb_stage2b_finding_a_b_and_nonregular_hardening(studio_env):
    """Tests Stage 2B Findings A & B: gen_dir aliasing, absolute paths, cross-gen paths, parent symlinks, non-regular files, legacy prefix."""
    client: TestClient = studio_env["client"]
    factory: sessionmaker = studio_env["factory"]
    pred_dir: Path = studio_env["pred_dir"]
    canonical_root = pred_dir.resolve()

    outside_dir = studio_env["tmp_path"] / "outside_gen_dir"
    outside_dir.mkdir(parents=True, exist_ok=True)
    outside_pdb_bytes = _make_noncollinear_pdb(TEST_SEQ)

    # 1. Valid legacy 'results/predicted_structures/{gen_id}/{cand}.pdb' continues working
    valid_bytes = _make_noncollinear_pdb(TEST_SEQ)
    valid_sha = hashlib.sha256(valid_bytes).hexdigest().lower()
    (pred_dir / "gen_legacy_ok").mkdir(parents=True, exist_ok=True)
    seq_sha = hashlib.sha256(TEST_SEQ.encode("utf-8")).hexdigest()
    cid_canon = f"cand_{seq_sha}"
    (pred_dir / "gen_legacy_ok" / f"{cid_canon}.pdb").write_bytes(valid_bytes)
    s_leg_ok = _seed_cohort_and_prediction(
        factory,
        pred_dir,
        generation_id="gen_legacy_ok",
        pdb_bytes=valid_bytes,
        rel_path_override=f"results/predicted_structures/gen_legacy_ok/{cid_canon}.pdb",
    )
    assert s_leg_ok["sha256"] == valid_sha
    assert client.get(f"/api/generation/gen_legacy_ok/candidates/{cid_canon}/pdb").status_code == 200

    # 2. Relative artifact path referencing ANOTHER generation directory inside canonical_root
    (pred_dir / "gen_victim").mkdir(parents=True, exist_ok=True)
    (pred_dir / "gen_victim" / f"{cid_canon}.pdb").write_bytes(outside_pdb_bytes)
    _seed_cohort_and_prediction(
        factory,
        pred_dir,
        generation_id="gen_attacker_rel",
        pdb_bytes=outside_pdb_bytes,
        rel_path_override=f"gen_victim/{cid_canon}.pdb",
    )
    res_cross = client.get(f"/api/generation/gen_attacker_rel/candidates/{cid_canon}/pdb")
    assert res_cross.status_code == 400
    assert "outside permitted generation" in res_cross.json()["detail"].lower()

    # 3. Finding A (External): Generation directory symlink pointing OUTSIDE canonical_root
    _seed_cohort_and_prediction(
        factory,
        pred_dir,
        generation_id="gen_dir_sym_ext",
        pdb_bytes=outside_pdb_bytes,
        rel_path_override=f"gen_dir_sym_ext/{cid_canon}.pdb",
    )
    gen_sym_ext = canonical_root / "gen_dir_sym_ext"
    (outside_dir / f"{cid_canon}.pdb").write_bytes(outside_pdb_bytes)
    import shutil
    if gen_sym_ext.exists():
        shutil.rmtree(gen_sym_ext)
    with _symlink_or_windows_fallback(
        gen_sym_ext,
        outside_dir,
        target_is_directory=True,
        fallback_setup=lambda: gen_sym_ext.mkdir(parents=True, exist_ok=True),
    ) as used_mock:
        if _require_real_symlinks():
            assert not used_mock
        res_ext_dir = client.get(f"/api/generation/gen_dir_sym_ext/candidates/{cid_canon}/pdb")
        assert res_ext_dir.status_code == 400
        assert "symlink" in res_ext_dir.json()["detail"].lower()

    # 4. Finding A (Internal alias): gen_alpha -> gen_victim inside canonical_root even if path points to gen_victim/...
    _seed_cohort_and_prediction(
        factory,
        pred_dir,
        generation_id="gen_alias_alpha",
        pdb_bytes=outside_pdb_bytes,
        rel_path_override=f"gen_victim/{cid_canon}.pdb",
    )
    gen_alpha_dir = canonical_root / "gen_alias_alpha"
    with _symlink_or_windows_fallback(
        gen_alpha_dir,
        canonical_root / "gen_victim",
        target_is_directory=True,
        fallback_setup=lambda: gen_alpha_dir.mkdir(parents=True, exist_ok=True),
    ) as used_mock:
        if _require_real_symlinks():
            assert not used_mock
        res_alias = client.get(f"/api/generation/gen_alias_alpha/candidates/{cid_canon}/pdb")
        assert res_alias.status_code == 400
        assert "symlink" in res_alias.json()["detail"].lower()

    # 5. Finding B: Absolute path OUTSIDE canonical_root & absolute path INSIDE canonical_root (bypass attempt)
    outside_abs = studio_env["tmp_path"] / "abs_outside.pdb"
    outside_abs.write_bytes(outside_pdb_bytes)
    _seed_cohort_and_prediction(
        factory,
        pred_dir,
        generation_id="gen_abs_outside",
        pdb_bytes=outside_pdb_bytes,
        rel_path_override=str(outside_abs.resolve()),
    )
    res_abs_out = client.get(f"/api/generation/gen_abs_outside/candidates/{cid_canon}/pdb")
    assert res_abs_out.status_code == 400
    assert "absolute" in res_abs_out.json()["detail"].lower()

    (pred_dir / "gen_abs_inside").mkdir(parents=True, exist_ok=True)
    inside_abs_file = (canonical_root / "gen_abs_inside" / f"{cid_canon}.pdb").resolve()
    inside_abs_file.write_bytes(outside_pdb_bytes)
    _seed_cohort_and_prediction(
        factory,
        pred_dir,
        generation_id="gen_abs_inside",
        pdb_bytes=outside_pdb_bytes,
        rel_path_override=str(inside_abs_file),
    )
    res_abs_in = client.get(f"/api/generation/gen_abs_inside/candidates/{cid_canon}/pdb")
    assert res_abs_in.status_code == 400
    assert "absolute" in res_abs_in.json()["detail"].lower()

    # 6. Symlinked intermediate parent directory inside generation dir (`gen_sub_sym/sub/cand.pdb`)
    real_sub_dir = canonical_root / "gen_sub_sym" / "real_sub"
    real_sub_dir.mkdir(parents=True, exist_ok=True)
    (real_sub_dir / f"{cid_canon}.pdb").write_bytes(outside_pdb_bytes)
    _seed_cohort_and_prediction(
        factory,
        pred_dir,
        generation_id="gen_sub_sym",
        pdb_bytes=outside_pdb_bytes,
        rel_path_override=f"gen_sub_sym/sub/{cid_canon}.pdb",
    )
    sub_dir = canonical_root / "gen_sub_sym" / "sub"

    def _sub_dir_fallback():
        sub_dir.mkdir(parents=True, exist_ok=True)
        (sub_dir / f"{cid_canon}.pdb").write_bytes(outside_pdb_bytes)

    with _symlink_or_windows_fallback(
        sub_dir,
        real_sub_dir,
        target_is_directory=True,
        fallback_setup=_sub_dir_fallback,
    ) as used_mock:
        if _require_real_symlinks():
            assert not used_mock
        res_sub_sym = client.get(f"/api/generation/gen_sub_sym/candidates/{cid_canon}/pdb")
        assert res_sub_sym.status_code == 400
        assert "symlink" in res_sub_sym.json()["detail"].lower()

    # 7. Non-regular artifact path (directory named *.pdb, and FIFO-like non-regular fstat mode)
    dir_artifact = canonical_root / "gen_dir_artifact" / "dir_target.pdb"
    dir_artifact.mkdir(parents=True, exist_ok=True)
    _seed_cohort_and_prediction(
        factory,
        pred_dir,
        generation_id="gen_dir_artifact",
        pdb_bytes=outside_pdb_bytes,
        rel_path_override="gen_dir_artifact/dir_target.pdb",
    )
    res_dir_art = client.get(f"/api/generation/gen_dir_artifact/candidates/{cid_canon}/pdb")
    assert res_dir_art.status_code == 400
    assert "not a regular file" in res_dir_art.json()["detail"].lower()

    # Mocked FIFO st_mode on fstat in descriptor reader
    import stat as stat_mod
    _seed_cohort_and_prediction(
        factory,
        pred_dir,
        generation_id="gen_fifo_stat",
        pdb_bytes=outside_pdb_bytes,
    )
    fake_stat = os.stat_result((stat_mod.S_IFIFO | 0o600, 0, 0, 1, 0, 0, 10, 0, 0, 0))
    with patch("backend.services._pdb_security.os.fstat", return_value=fake_stat):
        res_fifo = client.get(f"/api/generation/gen_fifo_stat/candidates/{cid_canon}/pdb")
        assert res_fifo.status_code == 400
        assert "not a regular file" in res_fifo.json()["detail"].lower()


# =============================================================================
# Part 3 — Evaluation Transform & Reconciliation Exposure Tests
# =============================================================================

def test_single_evaluation_returns_row_vector_transform_and_agrees(studio_env):
    client: TestClient = studio_env["client"]
    factory: sessionmaker = studio_env["factory"]
    upload_dir: Path = studio_env["upload_dir"]
    pred_dir: Path = studio_env["pred_dir"]

    target_id = "struct_single_t1"
    target_bytes = Path("sample_data/1L2Y.pdb").read_bytes()
    (upload_dir / f"{target_id}.pdb").write_bytes(target_bytes)

    seeded = _seed_cohort_and_prediction(
        factory, pred_dir, generation_id="gen_eval_single", structure_id=target_id
    )
    comp, cfg = _compute_real_eval_artifacts(
        target_bytes, target_id, seeded["pdb_bytes"], seeded["candidate_id"], TEST_SEQ
    )

    eval_id = f"seval_{uuid.uuid4().hex[:24]}"
    with factory() as s:
        s.add(
            StructuralEvaluationModel(
                evaluation_id=eval_id,
                prediction_id=seeded["prediction_id"],
                candidate_id=seeded["candidate_id"],
                target_structure_id=target_id,
                target_chain_id="A",
                candidate_chain_id="A",
                evaluation_status="evaluated",
                ca_rmsd_angstrom=comp.ca_rmsd_angstrom,
                fixed_alignment_tm_score=comp.fixed_alignment_tm_score,
                tm_score_type="fixed_alignment_tm_score",
                d0_angstrom=comp.d0_angstrom,
                sequence_identity=comp.sequence_identity,
                valid_coordinate_pair_count=comp.valid_coordinate_pair_count,
                target_coordinate_coverage=comp.target_coordinate_coverage,
                candidate_coordinate_coverage=comp.candidate_coordinate_coverage,
                geometry_valid=True,
                rotation_matrix=[list(r) for r in comp.rotation_matrix],
                translation_vector=list(comp.translation_vector),
                is_mock=False,
                warnings_json={"warnings": [], "evaluation_config": cfg},
                artifact_bytes=seeded["pdb_bytes"],
                artifact_sha256=seeded["sha256"],
            )
        )
        s.commit()

    gen_res = client.get("/api/evaluation/structural/generation/gen_eval_single")
    cand_res = client.get(f"/api/evaluation/structural/candidate/{seeded['candidate_id']}")
    assert gen_res.status_code == 200
    assert cand_res.status_code == 200

    g_item = gen_res.json()["items"][0]
    c_item = cand_res.json()

    for item in (g_item, c_item):
        assert item["evaluation_id"] == eval_id
        assert item["geometry_valid"] is True
        assert item["has_ambiguous_evaluations"] is False
        assert item["reconciliation_id"] is None
        assert item["reconciled_evaluation_ids"] is None
        assert item["rotation_matrix"] == [list(r) for r in comp.rotation_matrix]
        assert item["translation_vector"] == list(comp.translation_vector)

    # Mathematical row-vector verification: Q_target = Q_cand @ R + t reproduces exact RMSD
    R = np.array(g_item["rotation_matrix"], dtype=np.float64)
    t = np.array(g_item["translation_vector"], dtype=np.float64)
    parser = StructureParser()
    t_rec = parser.parse(target_bytes, structure_id=target_id, chain_id="A", is_mock=False)
    c_rec = parser.parse(seeded["pdb_bytes"], structure_id=seeded["candidate_id"], chain_id="A", is_mock=False)
    p_coords = np.array([r.ca_coordinates for r in t_rec.residues], dtype=np.float64)
    q_coords = np.array([r.ca_coordinates for r in c_rec.residues], dtype=np.float64)
    q_superposed = q_coords @ R + t
    rmsd_check = round(float(np.sqrt(np.mean(np.sum((p_coords - q_superposed) ** 2, axis=1)))), 4)
    assert rmsd_check == g_item["aligned_rmsd"]


def test_reconciled_duplicates_and_drift_fail_closed(studio_env):
    client: TestClient = studio_env["client"]
    factory: sessionmaker = studio_env["factory"]
    upload_dir: Path = studio_env["upload_dir"]
    pred_dir: Path = studio_env["pred_dir"]

    target_id = "struct_reconcile_t2"
    target_bytes = Path("sample_data/1L2Y.pdb").read_bytes()
    (upload_dir / f"{target_id}.pdb").write_bytes(target_bytes)

    seeded = _seed_cohort_and_prediction(
        factory, pred_dir, generation_id="gen_eval_rec", structure_id=target_id
    )
    comp, cfg = _compute_real_eval_artifacts(
        target_bytes, target_id, seeded["pdb_bytes"], seeded["candidate_id"], TEST_SEQ
    )

    e1 = "seval_0001_aaaa"
    e2 = "seval_0002_bbbb"
    with factory() as s:
        for eid in (e1, e2):
            s.add(
                StructuralEvaluationModel(
                    evaluation_id=eid,
                    prediction_id=seeded["prediction_id"],
                    candidate_id=seeded["candidate_id"],
                    target_structure_id=target_id,
                    target_chain_id="A",
                    candidate_chain_id="A",
                    evaluation_status="evaluated",
                    ca_rmsd_angstrom=comp.ca_rmsd_angstrom,
                    fixed_alignment_tm_score=comp.fixed_alignment_tm_score,
                    tm_score_type="fixed_alignment_tm_score",
                    d0_angstrom=comp.d0_angstrom,
                    sequence_identity=comp.sequence_identity,
                    valid_coordinate_pair_count=comp.valid_coordinate_pair_count,
                    target_coordinate_coverage=comp.target_coordinate_coverage,
                    candidate_coordinate_coverage=comp.candidate_coordinate_coverage,
                    geometry_valid=True,
                    rotation_matrix=[list(r) for r in comp.rotation_matrix],
                    translation_vector=list(comp.translation_vector),
                    is_mock=False,
                    warnings_json={"warnings": [], "evaluation_config": cfg},
                    artifact_bytes=seeded["pdb_bytes"],
                    artifact_sha256=seeded["sha256"],
                )
            )
        s.commit()

    # Before reconciliation -> fails closed (ambiguous, no transform)
    pre_gen = client.get("/api/evaluation/structural/generation/gen_eval_rec").json()["items"][0]
    assert pre_gen["has_ambiguous_evaluations"] is True
    assert pre_gen["rotation_matrix"] is None
    assert pre_gen["translation_vector"] is None
    assert pre_gen["geometry_valid"] is False

    # Create verified revision-1 reconciliation
    with factory() as s:
        rec_row = structural_reconciliation_service.create_verified_reconciliation(
            s,
            generation_id="gen_eval_rec",
            candidate_id=seeded["candidate_id"],
            prediction_id=seeded["prediction_id"],
            target_structure_id=target_id,
            target_chain_id="A",
            operator_id="test_auditor",
            audit_reason="Reconcile exact duplicates for Stage 2 test",
            target_structures_dir=upload_dir,
        )
        s.commit()
        rec_id_1 = rec_row.reconciliation_id

    rec_gen = client.get("/api/evaluation/structural/generation/gen_eval_rec").json()["items"][0]
    rec_cand = client.get(f"/api/evaluation/structural/candidate/{seeded['candidate_id']}").json()
    for item in (rec_gen, rec_cand):
        assert item["has_ambiguous_evaluations"] is False
        assert item["evaluation_id"] == e1
        assert item["reconciliation_id"] == rec_id_1
        assert item["reconciled_evaluation_ids"] == [e1, e2]
        assert item["geometry_valid"] is True
        assert item["rotation_matrix"] == [list(r) for r in comp.rotation_matrix]

    # Add a 3rd duplicate evaluation -> revision 1 must become invalid (exact set mismatch!) until revision 2 exists
    e3 = "seval_0003_cccc"
    with factory() as s:
        s.add(
            StructuralEvaluationModel(
                evaluation_id=e3,
                prediction_id=seeded["prediction_id"],
                candidate_id=seeded["candidate_id"],
                target_structure_id=target_id,
                target_chain_id="A",
                candidate_chain_id="A",
                evaluation_status="evaluated",
                ca_rmsd_angstrom=comp.ca_rmsd_angstrom,
                fixed_alignment_tm_score=comp.fixed_alignment_tm_score,
                tm_score_type="fixed_alignment_tm_score",
                d0_angstrom=comp.d0_angstrom,
                sequence_identity=comp.sequence_identity,
                valid_coordinate_pair_count=comp.valid_coordinate_pair_count,
                target_coordinate_coverage=comp.target_coordinate_coverage,
                candidate_coordinate_coverage=comp.candidate_coordinate_coverage,
                geometry_valid=True,
                rotation_matrix=[list(r) for r in comp.rotation_matrix],
                translation_vector=list(comp.translation_vector),
                is_mock=False,
                warnings_json={"warnings": [], "evaluation_config": cfg},
                artifact_bytes=seeded["pdb_bytes"],
                artifact_sha256=seeded["sha256"],
            )
        )
        s.commit()
        before_rec_count = s.scalar(select(func.count(StructuralEvaluationReconciliationModel.reconciliation_id)))

    drift_gen = client.get("/api/evaluation/structural/generation/gen_eval_rec").json()["items"][0]
    drift_cand = client.get(f"/api/evaluation/structural/candidate/{seeded['candidate_id']}").json()
    for item in (drift_gen, drift_cand):
        assert item["has_ambiguous_evaluations"] is True
        assert item["rotation_matrix"] is None
        assert item["translation_vector"] is None
        assert item["geometry_valid"] is False

    # Verify GET created zero reconciliation or evaluation rows
    with factory() as s:
        assert s.scalar(select(func.count(StructuralEvaluationReconciliationModel.reconciliation_id))) == before_rec_count
        assert s.scalar(select(func.count(StructuralEvaluationModel.evaluation_id))) == 3

    # Create revision-2 reconciliation superseding rev-1 for {e1, e2, e3}
    with factory() as s:
        rec_row_2 = structural_reconciliation_service.create_verified_reconciliation(
            s,
            generation_id="gen_eval_rec",
            candidate_id=seeded["candidate_id"],
            prediction_id=seeded["prediction_id"],
            target_structure_id=target_id,
            target_chain_id="A",
            operator_id="test_auditor",
            audit_reason="Supersede rev 1 after e3 appeared",
            target_structures_dir=upload_dir,
        )
        s.commit()
        rec_id_2 = rec_row_2.reconciliation_id

    recovered_gen = client.get("/api/evaluation/structural/generation/gen_eval_rec").json()["items"][0]
    recovered_cand = client.get(f"/api/evaluation/structural/candidate/{seeded['candidate_id']}").json()
    for item in (recovered_gen, recovered_cand):
        assert item["has_ambiguous_evaluations"] is False
        assert item["reconciliation_id"] == rec_id_2
        assert item["reconciled_evaluation_ids"] == [e1, e2, e3]
        assert item["geometry_valid"] is True
        assert item["rotation_matrix"] == [list(r) for r in comp.rotation_matrix]


def test_conflicting_invalid_geometry_and_corrupt_artifact_withhold_transform(studio_env):
    client: TestClient = studio_env["client"]
    factory: sessionmaker = studio_env["factory"]
    upload_dir: Path = studio_env["upload_dir"]
    pred_dir: Path = studio_env["pred_dir"]

    target_id = "struct_invalid_t3"
    target_bytes = Path("sample_data/1L2Y.pdb").read_bytes()
    (upload_dir / f"{target_id}.pdb").write_bytes(target_bytes)

    seeded = _seed_cohort_and_prediction(
        factory, pred_dir, generation_id="gen_eval_invalid", structure_id=target_id
    )
    comp, cfg = _compute_real_eval_artifacts(
        target_bytes, target_id, seeded["pdb_bytes"], seeded["candidate_id"], TEST_SEQ
    )

    # Case D: Reflection matrix (det = -1) even if persisted row marked geometry_valid=True
    improper_rot = [list(r) for r in comp.rotation_matrix]
    improper_rot[2] = [-x for x in improper_rot[2]]

    eval_bad_geom = f"seval_bad_geom_{uuid.uuid4().hex[:12]}"
    with factory() as s:
        s.add(
            StructuralEvaluationModel(
                evaluation_id=eval_bad_geom,
                prediction_id=seeded["prediction_id"],
                candidate_id=seeded["candidate_id"],
                target_structure_id=target_id,
                target_chain_id="A",
                candidate_chain_id="A",
                evaluation_status="evaluated",
                ca_rmsd_angstrom=comp.ca_rmsd_angstrom,
                fixed_alignment_tm_score=comp.fixed_alignment_tm_score,
                tm_score_type="fixed_alignment_tm_score",
                d0_angstrom=comp.d0_angstrom,
                sequence_identity=comp.sequence_identity,
                valid_coordinate_pair_count=comp.valid_coordinate_pair_count,
                target_coordinate_coverage=comp.target_coordinate_coverage,
                candidate_coordinate_coverage=comp.candidate_coordinate_coverage,
                geometry_valid=True,
                rotation_matrix=improper_rot,
                translation_vector=list(comp.translation_vector),
                is_mock=False,
                warnings_json={"warnings": [], "evaluation_config": cfg},
                artifact_bytes=seeded["pdb_bytes"],
                artifact_sha256=seeded["sha256"],
            )
        )
        s.commit()

    bad_item = client.get("/api/evaluation/structural/generation/gen_eval_invalid").json()["items"][0]
    assert bad_item["status"] == "evaluated"
    assert bad_item["geometry_valid"] is False
    assert bad_item["rotation_matrix"] is None
    assert bad_item["translation_vector"] is None
    assert any("withheld" in w.lower() for w in bad_item["comparison_warnings"])

    # Case E: Corrupt artifact_bytes in SQLite (digest mismatch) withholds transform
    with factory() as s:
        rec = s.get(StructuralEvaluationModel, eval_bad_geom)
        rec.rotation_matrix = [list(r) for r in comp.rotation_matrix]
        rec.artifact_bytes = b"CORRUPTED_BYTES"
        s.commit()

    corrupt_item = client.get(f"/api/evaluation/structural/candidate/{seeded['candidate_id']}").json()
    assert corrupt_item["geometry_valid"] is False
    assert corrupt_item["rotation_matrix"] is None
    assert corrupt_item["translation_vector"] is None
    assert any("integrity" in w.lower() for w in corrupt_item["comparison_warnings"])

    # Case C (Conflicting duplicate evaluations without reconciliation): withholds arbitrary transform
    eval_conflict = f"seval_conflict_{uuid.uuid4().hex[:12]}"
    with factory() as s:
        rec = s.get(StructuralEvaluationModel, eval_bad_geom)
        rec.artifact_bytes = seeded["pdb_bytes"]
        s.add(
            StructuralEvaluationModel(
                evaluation_id=eval_conflict,
                prediction_id=seeded["prediction_id"],
                candidate_id=seeded["candidate_id"],
                target_structure_id=target_id,
                target_chain_id="A",
                candidate_chain_id="A",
                evaluation_status="evaluated",
                ca_rmsd_angstrom=comp.ca_rmsd_angstrom + 1.5,
                fixed_alignment_tm_score=max(0.0, comp.fixed_alignment_tm_score - 0.15),
                tm_score_type="fixed_alignment_tm_score",
                d0_angstrom=comp.d0_angstrom,
                sequence_identity=comp.sequence_identity,
                valid_coordinate_pair_count=comp.valid_coordinate_pair_count,
                target_coordinate_coverage=comp.target_coordinate_coverage,
                candidate_coordinate_coverage=comp.candidate_coordinate_coverage,
                geometry_valid=True,
                rotation_matrix=[list(r) for r in comp.rotation_matrix],
                translation_vector=[x + 5.0 for x in comp.translation_vector],
                is_mock=False,
                warnings_json={"warnings": [], "evaluation_config": cfg},
                artifact_bytes=seeded["pdb_bytes"],
                artifact_sha256=seeded["sha256"],
            )
        )
        s.commit()

    conflict_gen = client.get("/api/evaluation/structural/generation/gen_eval_invalid").json()["items"][0]
    conflict_cand = client.get(f"/api/evaluation/structural/candidate/{seeded['candidate_id']}").json()
    for item in (conflict_gen, conflict_cand):
        assert item["has_ambiguous_evaluations"] is True
        assert item["rotation_matrix"] is None
        assert item["translation_vector"] is None
        assert item["geometry_valid"] is False
        assert any("withheld" in w.lower() for w in item["comparison_warnings"])
