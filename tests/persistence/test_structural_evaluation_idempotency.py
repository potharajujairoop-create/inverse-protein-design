"""Comprehensive idempotency, conflict-quarantine, and concurrency tests for Structural Evaluation (Stage 3D-3B-1).

All tests run strictly against isolated temporary directories and temporary SQLite databases.
Never mutates data/ipdp.db or shared repository fixtures.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import threading
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, func, select, text
from sqlalchemy.orm import sessionmaker

from backend.main import app
from backend.persistence.models.base import Base
from backend.persistence.session import (
    create_database_engine,
    create_session_factory,
)
from backend.persistence.models.generation import (
    CandidateModel,
    GenerationCandidateModel,
    GenerationModel,
)
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.repositories.candidate_repo import CandidateRepository
from backend.persistence.repositories.generation_repo import GenerationRepository
from backend.persistence.repositories.structure_repo import StructurePredictionRepository
from backend.persistence.repositories.structural_evaluation_repository import (
    StructuralEvaluationRepository,
)
from backend.schemas.candidate import CandidateRecord
from backend.schemas.generation import BaselineGenerationResponse
from backend.services.colab_service import colab_service
from backend.services.evaluation_service import EvaluationService, evaluation_service
from backend.services.generation_service import GenerationService, generation_service
from backend.services.property_service import property_service
from backend.services.ranking_service import ranking_service
from backend.services.structure_service import StructureService, structure_service
from structure_evaluation.comparison import StructuralComparator
from structure_evaluation.residue_alignment import ResidueAligner
from structure_evaluation.structure_parser import PDB_MOCK_MARKER
from backend.services.structural_metric_extractor import (
    StructuralExclusionReason,
    StructuralExtractionStatus,
    StructuralMetricExtractor,
)
from backend.services.structural_provenance_verifier import (
    ProvenanceExclusionCode,
    StructuralEvidenceLevel,
    StructuralProvenanceVerifier,
)


def _make_pdb_text(
    sequence: str,
    chain_id: str = "A",
    b_factor: float = 88.5,
    coord_offset: float = 0.0,
) -> str:
    """Create valid non-collinear 3D helical C-alpha PDB text."""
    three_map = {
        "A": "ALA", "R": "ARG", "N": "ASN", "D": "ASP", "C": "CYS",
        "Q": "GLN", "E": "GLU", "G": "GLY", "H": "HIS", "I": "ILE",
        "L": "LEU", "K": "LYS", "M": "MET", "F": "PHE", "P": "PRO",
        "S": "SER", "T": "THR", "W": "TRP", "Y": "TYR", "V": "VAL",
    }
    lines = ["HEADER    ESMFOLD PREDICTED STRUCTURE"]
    for idx, char in enumerate(sequence, start=1):
        three = three_map.get(char, "ALA")
        x = 5.0 * math.cos(idx * 0.8) + coord_offset
        y = 5.0 * math.sin(idx * 0.8) + coord_offset
        z = idx * 1.5 + coord_offset
        lines.append(
            f"ATOM  {idx:5d}  CA  {three} {chain_id}{idx:4d}    "
            f"{x:8.3f}{y:8.3f}{z:8.3f}  1.00 {b_factor:5.2f}           C"
        )
    lines.extend(["TER", "END"])
    return "\n".join(lines) + "\n"


@pytest.fixture
def isolated_env(tmp_path):
    """Build an isolated file-backed SQLite DB and isolated Structure/Generation/Evaluation services."""
    db_path = tmp_path / f"idemp_{uuid.uuid4().hex[:8]}.db"
    engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
        echo=False,
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragmas(dbapi_conn, _conn_record):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(bind=engine)
    db_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    upload_dir = tmp_path / "uploads"
    pred_dir = tmp_path / "predicted_structures"
    upload_dir.mkdir(parents=True, exist_ok=True)
    pred_dir.mkdir(parents=True, exist_ok=True)

    struct_service = StructureService(upload_dir=str(upload_dir))
    gen_service = GenerationService(session_factory=db_factory)
    eval_service = EvaluationService(
        predicted_structures_dir=pred_dir,
        session_factory=db_factory,
        generation_service_instance=gen_service,
        structure_service_instance=struct_service,
    )

    target_id = f"struct_{uuid.uuid4().hex[:10]}"
    target_seq = "ACDEFGHIKLMNPQRSTVWY"
    target_pdb_path = upload_dir / f"{target_id}.pdb"
    target_pdb_path.write_text(
        _make_pdb_text(target_seq, chain_id="A") + _make_pdb_text(target_seq, chain_id="B", coord_offset=2.0),
        encoding="utf-8",
    )
    struct_service._structures[target_id] = str(target_pdb_path)

    gen_id = f"gen_{uuid.uuid4().hex[:12]}"
    gen_sub = pred_dir / gen_id
    gen_sub.mkdir(parents=True, exist_ok=True)

    cand_seq = "ACDEFGHIKLMNPQRSTVWA"
    seq_sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    pub_id = f"cand_{seq_sha[:12]}"
    can_id = f"cand_{seq_sha}"

    cand_pdb_path = gen_sub / f"{pub_id}.pdb"
    cand_bytes = _make_pdb_text(cand_seq, chain_id="A", b_factor=89.0, coord_offset=0.5).encode("utf-8")
    cand_pdb_path.write_bytes(cand_bytes)
    cand_sha = hashlib.sha256(cand_bytes).hexdigest()

    pred_id = f"spred_{uuid.uuid4().hex[:12]}"
    with db_factory() as session:
        gen_repo = GenerationRepository(session)
        cand_repo = CandidateRepository(session)
        struct_repo = StructurePredictionRepository(session)

        gen_repo.create(
            generation_id=gen_id,
            prompt_source=f"{target_id}:A",
            status="completed",
            total_candidates=1,
        )
        cand_model, _ = cand_repo.create_or_get(cand_seq)
        assert cand_model.candidate_id == can_id
        session.add(
            GenerationCandidateModel(
                provenance_id=f"prov_{uuid.uuid4().hex[:12]}",
                generation_id=gen_id,
                candidate_id=can_id,
                generator_name="proteinmpnn",
                attempt_number=1,
                model_name="proteinmpnn",
                model_version="1.0.0",
            )
        )
        struct_repo.create(
            prediction_id=pred_id,
            candidate_id=can_id,
            predictor_name="esmfold",
            predictor_version="2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{pub_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=cand_sha,
            mean_plddt=89.0,
            is_mock=False,
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    cand_rec = CandidateRecord(
        candidate_id=pub_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        model_scores={"proteinmpnn": 0.9},
        validation_status="valid",
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{pub_id}.pdb",
        prediction_id=pred_id,
    )
    cand_rec.structural_metrics.mean_plddt = 89.0

    gen_service._generation_results[gen_id] = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence=target_seq,
        target_sequence_length=len(target_seq),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=1,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        timestamp="2026-12-10T12:00:00+00:00",
    )

    try:
        yield {
            "tmp_path": tmp_path,
            "db_path": db_path,
            "db_factory": db_factory,
            "upload_dir": upload_dir,
            "pred_dir": pred_dir,
            "struct_service": struct_service,
            "gen_service": gen_service,
            "eval_service": eval_service,
            "target_id": target_id,
            "target_pdb_path": target_pdb_path,
            "target_seq": target_seq,
            "gen_id": gen_id,
            "pub_id": pub_id,
            "can_id": can_id,
            "cand_seq": cand_seq,
            "cand_pdb_path": cand_pdb_path,
            "cand_bytes": cand_bytes,
            "cand_sha": cand_sha,
            "pred_id": pred_id,
        }
    finally:
        engine.dispose()


def test_01_to_04_first_evaluation_persists_once_and_repeats_reuse_exact_id(isolated_env, monkeypatch):
    """
    Tests 1-4:
    1. First evaluation creates one record.
    2. Repeating the same evaluation reuses the existing record (without re-running comparator.compare).
    3. Repeated requests return the same evaluation_id.
    4. No additional database rows are created for identical evaluations.
    """
    eval_svc = isolated_env["eval_service"]
    db_factory = isolated_env["db_factory"]
    gen_id = isolated_env["gen_id"]

    resp1 = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    assert resp1.status == "completed"
    assert resp1.evaluated_candidates == 1
    first_item = resp1.items[0]
    assert first_item.evaluation_id is not None
    assert first_item.evaluation_id.startswith("seval_")

    with db_factory() as session:
        assert session.scalar(select(func.count(StructuralEvaluationModel.evaluation_id))) == 1

    # Ensure second and third calls reuse DB directly rather than recomputing Kabsch comparison
    compare_calls = 0
    orig_compare = eval_svc.comparator.compare

    def tracked_compare(*args, **kwargs):
        nonlocal compare_calls
        compare_calls += 1
        return orig_compare(*args, **kwargs)

    monkeypatch.setattr(eval_svc.comparator, "compare", tracked_compare)

    resp2 = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    resp3 = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)

    assert compare_calls == 0
    assert resp2.status == "completed"
    assert resp2.evaluated_candidates == 1
    assert resp2.items[0].evaluation_id == first_item.evaluation_id
    assert resp2.items[0].aligned_rmsd == first_item.aligned_rmsd
    assert resp2.items[0].tm_score == first_item.tm_score
    assert resp3.items[0].evaluation_id == first_item.evaluation_id

    with db_factory() as session:
        rows = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(rows) == 1
        assert rows[0].evaluation_id == first_item.evaluation_id


def test_05_different_prediction_ids_create_distinct_evaluations(isolated_env):
    """Test 5: Different prediction IDs are treated as different evaluations."""
    eval_svc = isolated_env["eval_service"]
    gen_svc = isolated_env["gen_service"]
    db_factory = isolated_env["db_factory"]
    gen_id = isolated_env["gen_id"]
    can_id = isolated_env["can_id"]
    cand_bytes = isolated_env["cand_bytes"]
    cand_sha = isolated_env["cand_sha"]
    pub_id = isolated_env["pub_id"]

    resp1 = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    eval_id_1 = resp1.items[0].evaluation_id

    # Register a second distinct prediction record for the same candidate/generation
    pred_id_2 = f"spred_{uuid.uuid4().hex[:12]}"
    with db_factory() as session:
        struct_repo = StructurePredictionRepository(session)
        struct_repo.create(
            prediction_id=pred_id_2,
            candidate_id=can_id,
            predictor_name="esmfold",
            predictor_version="2.0.1",
            status="completed",
            output_structure_path=f"{gen_id}/{pub_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=cand_sha,
            mean_plddt=89.0,
            is_mock=False,
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    gen_svc._generation_results[gen_id].candidates[0].prediction_id = pred_id_2
    resp2 = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    eval_id_2 = resp2.items[0].evaluation_id

    assert eval_id_2 != eval_id_1
    assert resp2.items[0].prediction_id == pred_id_2
    with db_factory() as session:
        assert session.scalar(select(func.count(StructuralEvaluationModel.evaluation_id))) == 2


def test_06_different_target_chains_create_distinct_evaluations(isolated_env):
    """Test 6: Different target chains are treated as different evaluations."""
    eval_svc = isolated_env["eval_service"]
    gen_svc = isolated_env["gen_service"]
    db_factory = isolated_env["db_factory"]
    gen_id = isolated_env["gen_id"]

    resp_a = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    eval_id_a = resp_a.items[0].evaluation_id
    assert resp_a.items[0].target_chain_id == "A"

    # Switch generation target chain to B (target PDB fixture contains both Chain A and Chain B)
    gen_svc._generation_results[gen_id].selected_chain = "B"
    resp_b = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    eval_id_b = resp_b.items[0].evaluation_id

    assert resp_b.items[0].target_chain_id == "B"
    assert eval_id_b != eval_id_a
    with db_factory() as session:
        assert session.scalar(select(func.count(StructuralEvaluationModel.evaluation_id))) == 2


def test_07_changed_artifact_hash_is_not_silently_reused(isolated_env):
    """Test 7: Changed candidate artifact bytes / SHA-256 are never silently reused."""
    eval_svc = isolated_env["eval_service"]
    db_factory = isolated_env["db_factory"]
    gen_id = isolated_env["gen_id"]
    pred_id = isolated_env["pred_id"]
    cand_seq = isolated_env["cand_seq"]
    cand_pdb_path = isolated_env["cand_pdb_path"]

    resp1 = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    eval_id_1 = resp1.items[0].evaluation_id

    # Update candidate coordinates/artifact hash for the prediction
    new_bytes = _make_pdb_text(cand_seq, chain_id="A", b_factor=91.0, coord_offset=4.5).encode("utf-8")
    cand_pdb_path.write_bytes(new_bytes)
    new_sha = hashlib.sha256(new_bytes).hexdigest()
    assert new_sha != isolated_env["cand_sha"]

    with db_factory() as session:
        pred = session.get(StructurePredictionModel, pred_id)
        pred.structure_file_sha256 = new_sha
        session.commit()

    resp2 = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    eval_id_2 = resp2.items[0].evaluation_id

    assert eval_id_2 != eval_id_1
    with db_factory() as session:
        rows = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(rows) == 2
        hashes = {r.artifact_sha256 for r in rows}
        assert hashes == {isolated_env["cand_sha"], new_sha}


def test_08_changed_scientific_configuration_is_not_silently_reused(isolated_env):
    """Test 8: Changed scientific parameters or target PDB bytes are never silently reused."""
    eval_svc = isolated_env["eval_service"]
    db_factory = isolated_env["db_factory"]
    gen_id = isolated_env["gen_id"]

    resp1 = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    eval_id_1 = resp1.items[0].evaluation_id

    # 8a. Change alignment gap penalty
    eval_svc.comparator.aligner.gap_open_score = -12.0
    resp2 = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    eval_id_2 = resp2.items[0].evaluation_id
    assert eval_id_2 != eval_id_1

    # 8b. Repeating with same changed config now reuses eval_id_2
    resp2_repeat = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    assert resp2_repeat.items[0].evaluation_id == eval_id_2

    # 8c. Change target structure file content on disk -> target_artifact_sha256 changes -> new evaluation
    target_seq = isolated_env["target_seq"]
    isolated_env["target_pdb_path"].write_text(
        _make_pdb_text(target_seq, chain_id="A", coord_offset=5.0),
        encoding="utf-8",
    )
    resp3 = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    eval_id_3 = resp3.items[0].evaluation_id
    assert eval_id_3 not in {eval_id_1, eval_id_2}

    with db_factory() as session:
        assert session.scalar(select(func.count(StructuralEvaluationModel.evaluation_id))) == 3


def test_09a_conflicting_historical_evaluations_are_quarantined_and_never_reused(isolated_env):
    """Test 9a: Pre-existing conflicting evaluations fail closed without selecting newest or adding rows."""
    eval_svc = isolated_env["eval_service"]
    db_factory = isolated_env["db_factory"]
    gen_id = isolated_env["gen_id"]
    can_id = isolated_env["can_id"]
    pred_id = isolated_env["pred_id"]
    target_id = isolated_env["target_id"]
    cand_bytes = isolated_env["cand_bytes"]
    cand_sha = isolated_env["cand_sha"]

    with db_factory() as session:
        repo = StructuralEvaluationRepository(session)
        repo.create(
            evaluation_id="seval_conflict_old",
            prediction_id=pred_id,
            candidate_id=can_id,
            target_structure_id=target_id,
            target_chain_id="A",
            evaluation_status="evaluated",
            ca_rmsd_angstrom=1.0,
            fixed_alignment_tm_score=0.85,
            valid_coordinate_pair_count=20,
            geometry_valid=True,
            rotation_matrix=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            translation_vector=[0, 0, 0],
            artifact_bytes=cand_bytes,
            artifact_sha256=cand_sha,
            created_at=datetime(2026, 12, 10, 10, 0, 0, tzinfo=timezone.utc),
        )
        repo.create(
            evaluation_id="seval_conflict_new",
            prediction_id=pred_id,
            candidate_id=can_id,
            target_structure_id=target_id,
            target_chain_id="A",
            evaluation_status="evaluated",
            ca_rmsd_angstrom=4.5,
            fixed_alignment_tm_score=0.25,
            valid_coordinate_pair_count=20,
            geometry_valid=True,
            rotation_matrix=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            translation_vector=[0, 0, 0],
            artifact_bytes=cand_bytes,
            artifact_sha256=cand_sha,
            created_at=datetime(2026, 12, 10, 11, 0, 0, tzinfo=timezone.utc),
        )
        session.commit()

    resp = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    assert resp.status == "failed"
    assert resp.evaluated_candidates == 0
    assert resp.failed_candidates == 1
    assert resp.items[0].status == "failed"
    assert resp.items[0].evaluation_id is None
    assert "AMBIGUOUS_STRUCTURAL_EVALUATIONS" in (resp.items[0].error_message or "")

    # Conflicting rows remain untouched and zero additional rows were inserted
    with db_factory() as session:
        rows = session.scalars(select(StructuralEvaluationModel).order_by(StructuralEvaluationModel.evaluation_id)).all()
        assert [r.evaluation_id for r in rows] == ["seval_conflict_new", "seval_conflict_old"]

        # Downstream extractor & provenance verifier still reject conflicting records cleanly
        extractor = StructuralMetricExtractor(session_factory=db_factory)
        ext = extractor.extract_for_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=can_id,
            target_structure_id=target_id,
            target_chain_id="A",
        )
        assert ext.tm_score_status == StructuralExtractionStatus.AMBIGUOUS
        assert ext.tm_score_exclusion_code == StructuralExclusionReason.AMBIGUOUS_STRUCTURAL_EVALUATIONS

        verifier = StructuralProvenanceVerifier(
            predicted_structures_dir=str(isolated_env["pred_dir"]),
            target_structures_dir=str(isolated_env["upload_dir"]),
        )
        ver = verifier.verify_candidate(
            session=session,
            generation_id=gen_id,
            candidate_id=can_id,
            target_structure_id=target_id,
            target_chain_id="A",
        )
        assert ver.evidence_level == StructuralEvidenceLevel.UNVERIFIED
        assert ver.is_verified is False
        assert ProvenanceExclusionCode.AMBIGUOUS_STRUCTURAL_EVALUATIONS.value in ver.machine_readable_exclusion_codes


def test_09b_equivalent_duplicate_historical_records_do_not_create_more_rows_or_use_timestamp(isolated_env):
    """Test 9b: Scientifically equivalent duplicate rows do not insert a 3rd row and do not pick newest."""
    eval_svc = isolated_env["eval_service"]
    db_factory = isolated_env["db_factory"]
    gen_id = isolated_env["gen_id"]
    can_id = isolated_env["can_id"]
    pred_id = isolated_env["pred_id"]
    target_id = isolated_env["target_id"]
    cand_bytes = isolated_env["cand_bytes"]
    cand_sha = isolated_env["cand_sha"]

    with db_factory() as session:
        repo = StructuralEvaluationRepository(session)
        # Newer timestamp has higher lexicographical evaluation_id 'seval_zzz_newer'
        repo.create(
            evaluation_id="seval_zzz_newer",
            prediction_id=pred_id,
            candidate_id=can_id,
            target_structure_id=target_id,
            target_chain_id="A",
            evaluation_status="evaluated",
            ca_rmsd_angstrom=0.42,
            fixed_alignment_tm_score=0.95,
            d0_angstrom=0.5,
            sequence_identity=0.95,
            valid_coordinate_pair_count=20,
            target_coordinate_coverage=1.0,
            candidate_coordinate_coverage=1.0,
            geometry_valid=True,
            rotation_matrix=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            translation_vector=[0, 0, 0],
            artifact_bytes=cand_bytes,
            artifact_sha256=cand_sha,
            created_at=datetime(2026, 12, 10, 12, 0, 0, tzinfo=timezone.utc),
        )
        # Older timestamp has lower lexicographical evaluation_id 'seval_aaa_older'
        repo.create(
            evaluation_id="seval_aaa_older",
            prediction_id=pred_id,
            candidate_id=can_id,
            target_structure_id=target_id,
            target_chain_id="A",
            evaluation_status="evaluated",
            ca_rmsd_angstrom=0.42,
            fixed_alignment_tm_score=0.95,
            d0_angstrom=0.5,
            sequence_identity=0.95,
            valid_coordinate_pair_count=20,
            target_coordinate_coverage=1.0,
            candidate_coordinate_coverage=1.0,
            geometry_valid=True,
            rotation_matrix=[[1, 0, 0], [0, 1, 0], [0, 0, 1]],
            translation_vector=[0, 0, 0],
            artifact_bytes=cand_bytes,
            artifact_sha256=cand_sha,
            created_at=datetime(2026, 12, 10, 10, 0, 0, tzinfo=timezone.utc),
        )
        session.commit()

    resp = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    assert resp.status == "completed"
    # Selected deterministically by evaluation_id ascending ('seval_aaa_older'), NOT newest timestamp ('seval_zzz_newer')
    assert resp.items[0].evaluation_id == "seval_aaa_older"
    assert any("already exist" in w for w in resp.items[0].comparison_warnings)

    with db_factory() as session:
        assert session.scalar(select(func.count(StructuralEvaluationModel.evaluation_id))) == 2


def test_10_failed_and_skipped_records_never_reused_as_completed(isolated_env):
    """Test 10: Prior failed or skipped evaluation records never substitute for completed evaluations."""
    eval_svc = isolated_env["eval_service"]
    db_factory = isolated_env["db_factory"]
    gen_id = isolated_env["gen_id"]
    can_id = isolated_env["can_id"]
    pred_id = isolated_env["pred_id"]
    target_id = isolated_env["target_id"]

    with db_factory() as session:
        repo = StructuralEvaluationRepository(session)
        repo.create(
            evaluation_id="seval_prior_failed",
            prediction_id=pred_id,
            candidate_id=can_id,
            target_structure_id=target_id,
            target_chain_id="A",
            evaluation_status="failed",
            geometry_valid=False,
            error_message="Prior transient parse error",
        )
        repo.create(
            evaluation_id="seval_prior_skipped",
            prediction_id=pred_id,
            candidate_id=can_id,
            target_structure_id=target_id,
            target_chain_id="A",
            evaluation_status="skipped",
            skip_reason="Prior skip",
        )
        session.commit()

    resp = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1
    new_eval_id = resp.items[0].evaluation_id
    assert new_eval_id not in {"seval_prior_failed", "seval_prior_skipped"}

    with db_factory() as session:
        rows = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(rows) == 3
        evaluated_rows = [r for r in rows if r.evaluation_status == "evaluated"]
        assert len(evaluated_rows) == 1
        assert evaluated_rows[0].evaluation_id == new_eval_id


def test_11_completed_record_survives_failed_subsequent_attempt(isolated_env):
    """Test 11: A previously completed valid evaluation survives unmodified if a later attempt fails."""
    eval_svc = isolated_env["eval_service"]
    db_factory = isolated_env["db_factory"]
    gen_id = isolated_env["gen_id"]
    cand_pdb_path = isolated_env["cand_pdb_path"]

    resp1 = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    assert resp1.status == "completed"
    valid_eval_id = resp1.items[0].evaluation_id
    orig_rmsd = resp1.items[0].aligned_rmsd
    orig_tm = resp1.items[0].tm_score

    # Subsequent attempt fails because PDB file on disk was emptied
    cand_pdb_path.write_text("", encoding="utf-8")
    resp2 = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    assert resp2.status == "failed"
    assert resp2.failed_candidates == 1

    with db_factory() as session:
        valid_rec = session.get(StructuralEvaluationModel, valid_eval_id)
        assert valid_rec is not None
        assert valid_rec.evaluation_status == "evaluated"
        assert valid_rec.ca_rmsd_angstrom == orig_rmsd
        assert valid_rec.fixed_alignment_tm_score == orig_tm
        assert valid_rec.verify_artifact_integrity() is True


def test_12_concurrent_duplicate_requests_create_only_one_evaluated_record(isolated_env):
    """Test 12a: Concurrent threads calling separate EvaluationService instances create only 1 record."""
    db_factory = isolated_env["db_factory"]
    pred_dir = isolated_env["pred_dir"]
    gen_svc = isolated_env["gen_service"]
    struct_svc = isolated_env["struct_service"]
    gen_id = isolated_env["gen_id"]

    workers = 4
    barrier = threading.Barrier(workers)

    def run_worker():
        svc = EvaluationService(
            predicted_structures_dir=pred_dir,
            session_factory=db_factory,
            generation_service_instance=gen_svc,
            structure_service_instance=struct_svc,
        )
        barrier.wait(timeout=10)
        return svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(run_worker) for _ in range(workers)]
        results = [f.result(timeout=30) for f in futures]

    eval_ids = {r.items[0].evaluation_id for r in results}
    assert len(eval_ids) == 1
    for r in results:
        assert r.status == "completed"
        assert r.evaluated_candidates == 1

    with db_factory() as session:
        assert session.scalar(select(func.count(StructuralEvaluationModel.evaluation_id))) == 1


def test_12b_sqlite_immediate_tx_prevents_duplicates_even_without_process_lock(isolated_env, monkeypatch):
    """
    Test 12b: Even if two workers bypass the per-generation Python mutex lock and race past
    the pre-check, the BEGIN IMMEDIATE write-transaction re-check prevents duplicate inserts.
    """
    db_factory = isolated_env["db_factory"]
    pred_dir = isolated_env["pred_dir"]
    gen_svc = isolated_env["gen_service"]
    struct_svc = isolated_env["struct_service"]
    gen_id = isolated_env["gen_id"]

    # Force each caller to use an independent dummy lock so both run comparator.compare concurrently
    class NoOpLock:
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    import sys

    eval_mod = sys.modules["backend.services.evaluation_service"]
    monkeypatch.setattr(
        eval_mod,
        "_get_generation_evaluation_lock",
        lambda _gid: NoOpLock(),
    )

    workers = 3
    compare_barrier = threading.Barrier(workers)

    def run_worker():
        svc = EvaluationService(
            predicted_structures_dir=pred_dir,
            session_factory=db_factory,
            generation_service_instance=gen_svc,
            structure_service_instance=struct_svc,
        )
        orig_compare = svc.comparator.compare

        def synced_compare(*args, **kwargs):
            compare_barrier.wait(timeout=10)
            return orig_compare(*args, **kwargs)

        svc.comparator.compare = synced_compare
        return svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)

    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(run_worker) for _ in range(workers)]
        results = [f.result(timeout=30) for f in futures]

    eval_ids = {r.items[0].evaluation_id for r in results}
    assert len(eval_ids) == 1
    with db_factory() as session:
        assert session.scalar(select(func.count(StructuralEvaluationModel.evaluation_id))) == 1


def test_13_cross_process_concurrent_requests_create_only_one_record(isolated_env):
    """Test 13: Separate OS subprocesses evaluating the same isolated DB synchronize safely via SQLite."""
    db_path = isolated_env["db_path"]
    pred_dir = isolated_env["pred_dir"]
    gen_id = isolated_env["gen_id"]
    target_id = isolated_env["target_id"]
    target_pdb_path = isolated_env["target_pdb_path"]
    tmp_path = isolated_env["tmp_path"]

    gen_resp_file = tmp_path / "gen_resp.json"
    gen_resp_file.write_text(
        isolated_env["gen_service"]._generation_results[gen_id].model_dump_json(),
        encoding="utf-8",
    )

    repo_root = str(Path(__file__).resolve().parents[2])
    worker_script = tmp_path / "cross_proc_worker.py"
    worker_script.write_text(
        """
import json
import sys
import time
from pathlib import Path

from backend.persistence.session import create_database_engine, create_session_factory
from backend.schemas.generation import BaselineGenerationResponse
from backend.services.evaluation_service import EvaluationService
from backend.services.generation_service import GenerationService
from backend.services.structure_service import StructureService

worker_idx = int(sys.argv[1])
num_workers = int(sys.argv[2])
sync_dir = Path(sys.argv[3])
db_file = Path(sys.argv[4])
pred_dir = Path(sys.argv[5])
upload_dir = Path(sys.argv[6])
gen_id = sys.argv[7]
target_id = sys.argv[8]
target_pdb = sys.argv[9]
gen_resp_path = Path(sys.argv[10])

engine = create_database_engine(f"sqlite:///{db_file.as_posix()}")
factory = create_session_factory(engine)
try:
    struct_svc = StructureService(upload_dir=str(upload_dir))
    struct_svc._structures[target_id] = target_pdb
    gen_svc = GenerationService(session_factory=factory)
    gen_svc._generation_results[gen_id] = BaselineGenerationResponse.model_validate_json(
        gen_resp_path.read_text(encoding="utf-8")
    )
    eval_svc = EvaluationService(
        predicted_structures_dir=pred_dir,
        session_factory=factory,
        generation_service_instance=gen_svc,
        structure_service_instance=struct_svc,
    )
    orig_compare = eval_svc.comparator.compare

    def delayed_compare(*args, **kwargs):
        time.sleep(0.15)
        return orig_compare(*args, **kwargs)

    eval_svc.comparator.compare = delayed_compare

    (sync_dir / f"ready_{worker_idx}").write_text("1", encoding="utf-8")
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if all((sync_dir / f"ready_{i}").exists() for i in range(num_workers)):
            break
        time.sleep(0.01)

    resp = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    print(json.dumps({
        "status": resp.status,
        "evaluated": resp.evaluated_candidates,
        "evaluation_id": resp.items[0].evaluation_id,
    }))
finally:
    engine.dispose()
""",
        encoding="utf-8",
    )

    worker_env = dict(os.environ)
    existing_pp = worker_env.get("PYTHONPATH", "")
    worker_env["PYTHONPATH"] = f"{repo_root}{os.pathsep}{existing_pp}" if existing_pp else repo_root

    sync_dir = tmp_path / "sync"
    sync_dir.mkdir(parents=True, exist_ok=True)
    num_workers = 2
    procs = [
        subprocess.Popen(
            [
                sys.executable,
                str(worker_script),
                str(idx),
                str(num_workers),
                str(sync_dir),
                str(db_path),
                str(pred_dir),
                str(isolated_env["upload_dir"]),
                gen_id,
                target_id,
                str(target_pdb_path),
                str(gen_resp_file),
            ],
            cwd=repo_root,
            env=worker_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for idx in range(num_workers)
    ]

    outputs = []
    for p in procs:
        stdout, stderr = p.communicate(timeout=30)
        assert p.returncode == 0, f"Subprocess failed (rc={p.returncode}): {stderr}"
        outputs.append(json.loads(stdout.strip().splitlines()[-1]))

    assert all(out["status"] == "completed" and out["evaluated"] == 1 for out in outputs), f"Unexpected subprocess outputs: {outputs}"
    eval_ids = {out["evaluation_id"] for out in outputs}
    assert len(eval_ids) == 1

    with isolated_env["db_factory"]() as session:
        assert session.scalar(select(func.count(StructuralEvaluationModel.evaluation_id))) == 1


def test_14_allow_mock_false_refuses_reuse_of_existing_mock_evaluation(isolated_env):
    """Test 14: Existing is_mock=True evaluation is never reused when allow_mock=False."""
    eval_svc = isolated_env["eval_service"]
    db_factory = isolated_env["db_factory"]
    gen_id = isolated_env["gen_id"]
    pred_id = isolated_env["pred_id"]
    cand_seq = isolated_env["cand_seq"]
    cand_pdb_path = isolated_env["cand_pdb_path"]

    # Convert candidate prediction artifact to mock fixture and persist mock evaluation via allow_mock=True
    mock_bytes = (PDB_MOCK_MARKER + "\n" + _make_pdb_text(cand_seq, chain_id="A")).encode("utf-8")
    cand_pdb_path.write_bytes(mock_bytes)
    mock_sha = hashlib.sha256(mock_bytes).hexdigest()

    with db_factory() as session:
        pred = session.get(StructurePredictionModel, pred_id)
        pred.structure_file_sha256 = mock_sha
        pred.is_mock = True
        session.commit()

    mock_resp = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=True)
    assert mock_resp.status == "completed"
    assert mock_resp.items[0].is_mock is True
    mock_eval_id = mock_resp.items[0].evaluation_id

    # Calling with allow_mock=False MUST fail closed and never reuse the mock evaluation
    prod_resp = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    assert prod_resp.status == "failed"
    assert prod_resp.evaluated_candidates == 0
    assert prod_resp.failed_candidates == 1
    assert prod_resp.items[0].status == "failed"
    assert prod_resp.items[0].evaluation_id != mock_eval_id
    assert "mock quarantine" in (prod_resp.items[0].error_message or "").lower()


def test_15_corrupted_persisted_artifact_bytes_fail_integrity_and_never_reused(isolated_env):
    """Test 15: Persisted row with corrupted artifact_bytes fails integrity and is never reused."""
    eval_svc = isolated_env["eval_service"]
    db_factory = isolated_env["db_factory"]
    gen_id = isolated_env["gen_id"]

    resp1 = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    assert resp1.status == "completed"
    seval_1 = resp1.items[0].evaluation_id

    # Corrupt stored artifact_bytes in SQLite while preserving artifact_sha256
    with db_factory() as session:
        session.execute(
            text("UPDATE structural_evaluations SET artifact_bytes = :corrupt WHERE evaluation_id = :eid"),
            {"corrupt": b"CORRUPTED_PDB_PAYLOAD", "eid": seval_1},
        )
        session.commit()

    resp2 = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    assert resp2.status == "failed"
    assert resp2.evaluated_candidates == 0
    assert resp2.failed_candidates == 1
    assert resp2.items[0].evaluation_id is None
    assert "integrity check failed" in (resp2.items[0].error_message or "").lower()

    with db_factory() as session:
        assert session.scalar(select(func.count(StructuralEvaluationModel.evaluation_id))) == 1


def test_16_config_matrix_collinearity_and_parser_version_prevent_reuse(isolated_env):
    """Test 16: Changes to alignment matrix, collinearity threshold, or parser version prevent silent reuse."""
    eval_svc = isolated_env["eval_service"]
    db_factory = isolated_env["db_factory"]
    gen_id = isolated_env["gen_id"]

    resp1 = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    id1 = resp1.items[0].evaluation_id

    # Change alignment substitution matrix
    eval_svc.comparator = StructuralComparator(residue_aligner=ResidueAligner(matrix_name="BLOSUM45"))
    resp2 = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    id2 = resp2.items[0].evaluation_id
    assert id2 != id1

    # Change Kabsch collinearity threshold
    eval_svc.comparator.superimposer.collinearity_threshold = 1e-4
    resp3 = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    id3 = resp3.items[0].evaluation_id
    assert id3 not in {id1, id2}

    # Change StructureParser version
    eval_svc.parser.parser_version = "2.1.0"
    resp4 = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    id4 = resp4.items[0].evaluation_id
    assert id4 not in {id1, id2, id3}

    # Repeating with unchanged customized configuration reuses id4
    resp4_repeat = eval_svc.evaluate_generation_candidate_structures(gen_id, allow_mock=False)
    assert resp4_repeat.items[0].evaluation_id == id4

    with db_factory() as session:
        assert session.scalar(select(func.count(StructuralEvaluationModel.evaluation_id))) == 4


def test_17_fastapi_repeated_post_requests_return_same_evaluation_id(isolated_env, monkeypatch):
    """Test 17: Repeated FastAPI POST requests against an isolated persistent DB reuse the exact evaluation_id."""
    db_factory = isolated_env["db_factory"]
    gen_id = isolated_env["gen_id"]
    target_id = isolated_env["target_id"]
    target_pdb_path = isolated_env["target_pdb_path"]
    pred_dir = isolated_env["pred_dir"]

    orig_colab = colab_service._session_factory
    orig_gen = generation_service._session_factory
    orig_eval = evaluation_service._session_factory
    orig_prop = property_service._session_factory
    orig_rank = ranking_service._session_factory
    orig_pred_dir = evaluation_service.predicted_structures_dir
    orig_gen_cache = dict(generation_service._generation_results)
    orig_struct_cache = dict(structure_service._structures)

    monkeypatch.setattr("backend.main.get_session_factory", lambda: db_factory)

    try:
        with TestClient(app) as client:
            evaluation_service.predicted_structures_dir = pred_dir
            structure_service._structures[target_id] = str(target_pdb_path)
            generation_service._generation_results[gen_id] = isolated_env["gen_service"]._generation_results[gen_id]

            r1 = client.post(f"/api/evaluation/structural/generation/{gen_id}")
            r2 = client.post(f"/api/evaluation/structural/generation/{gen_id}")

            assert r1.status_code == 200
            assert r2.status_code == 200
            d1 = r1.json()
            d2 = r2.json()
            assert d1["status"] == "completed"
            assert d2["status"] == "completed"
            assert d1["items"][0]["evaluation_id"] == d2["items"][0]["evaluation_id"]

        with db_factory() as session:
            assert session.scalar(select(func.count(StructuralEvaluationModel.evaluation_id))) == 1
    finally:
        colab_service.set_session_factory(orig_colab)
        generation_service.set_session_factory(orig_gen)
        evaluation_service.set_session_factory(orig_eval)
        property_service.set_session_factory(orig_prop)
        ranking_service.set_session_factory(orig_rank)
        evaluation_service.predicted_structures_dir = orig_pred_dir
        generation_service._generation_results.clear()
        generation_service._generation_results.update(orig_gen_cache)
        structure_service._structures.clear()
        structure_service._structures.update(orig_struct_cache)
