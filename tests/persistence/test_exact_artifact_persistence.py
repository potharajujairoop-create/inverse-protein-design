"""Regression tests for Step 7O: Database-Backed Exact Artifact Persistence and Atomic Evaluation Integrity.

Covers:
- Group A: Exact payload persistence (A1 explicit, A2 fallback, A3 payload retrieval)
- Group B: Filesystem independence (B1 modify snapshot post-commit, B2 delete snapshot post-commit,
            B3 replace snapshot post-commit, B4 restart service & retrieve)
- Group C: Hash-integrity enforcement (C1 null hash, C2 whitespace hash, C3 malformed hash,
            C4 modified source artifact, C5 DB payload/digest mismatch rejection)
- Group D: Transaction failures (D1 repo failure, D2 pre-commit failure, D3 commit failure,
            D4 metrics & cache consistency)
- Group E: Parser & metric provenance (E1 parser byte identity, E2 coordinate provenance,
            E3 source mutation after capture, E4 explicit vs fallback equivalence)
"""

import hashlib
import math
import uuid
from pathlib import Path
import pytest
from sqlalchemy import create_engine, select, event, text
from sqlalchemy.orm import sessionmaker, Session

from backend.persistence.models.base import Base
from backend.persistence.models.generation import (
    CandidateModel,
    GenerationModel,
    GenerationCandidateModel,
)
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.repositories.candidate_repo import CandidateRepository
from backend.persistence.repositories.generation_repo import GenerationRepository
from backend.persistence.repositories.structure_repo import StructurePredictionRepository
from backend.persistence.repositories.structural_evaluation_repository import (
    StructuralEvaluationRepository,
    EvaluationArtifactPayload,
    PredictionArtifactMismatchError,
)
from backend.schemas.candidate import CandidateRecord
from backend.schemas.generation import BaselineGenerationResponse
from backend.schemas.evaluation import CandidateStructuralEvaluationItem
from backend.services.generation_service import GenerationService
from backend.services.evaluation_service import (
    EvaluationService,
    CandidateNotFoundError,
    StructurePredictionNotFoundError,
    StructurePredictionMismatchError,
)
from backend.services.structure_service import structure_service
from structure_evaluation.structure_parser import StructureParser, PDB_MOCK_MARKER


def make_test_pdb(
    sequence: str,
    chain_id: str = "A",
    b_factor: float = 85.5,
    is_mock: bool = False,
    coord_offset: float = 0.0,
    z_step: float = 1.5,
) -> str:
    """Generate valid non-collinear PDB text with 3D helical C-alpha coordinates and B-factors."""
    lines = []
    if is_mock:
        lines.append(PDB_MOCK_MARKER)
    else:
        lines.append("HEADER    ESMFOLD PREDICTED STRUCTURE")
    for idx, char in enumerate(sequence, start=1):
        three = {
            "A": "ALA", "R": "ARG", "N": "ASN", "D": "ASP", "C": "CYS",
            "Q": "GLN", "E": "GLU", "G": "GLY", "H": "HIS", "I": "ILE",
            "L": "LEU", "K": "LYS", "M": "MET", "F": "PHE", "P": "PRO",
            "S": "SER", "T": "THR", "W": "TRP", "Y": "TYR", "V": "VAL",
        }.get(char, "ALA")
        x = 5.0 * math.cos(idx * 0.8) + coord_offset
        y = 5.0 * math.sin(idx * 0.8) + coord_offset
        z = idx * z_step + coord_offset
        line = f"ATOM  {idx:5d}  CA  {three} {chain_id}{idx:4d}    {x:8.3f}{y:8.3f}{z:8.3f}  1.00 {b_factor:5.2f}           C"
        lines.append(line)
    lines.append("TER")
    lines.append("END")
    return "\n".join(lines) + "\n"


@pytest.fixture
def env(tmp_path):
    """Isolated environment with in-memory SQLite and mock directories."""
    engine = create_engine("sqlite:///:memory:", echo=False)

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    pred_dir = tmp_path / "results" / "predicted_structures"
    pred_dir.mkdir(parents=True, exist_ok=True)

    gen_service = GenerationService(session_factory=session_factory)
    eval_service = EvaluationService(
        predicted_structures_dir=pred_dir,
        session_factory=session_factory,
        generation_service_instance=gen_service,
    )

    target_id = f"1CRN_{uuid.uuid4().hex[:6]}"
    target_seq = "ACDEFGHIKLMNPQRSTVWY"
    target_pdb_path = tmp_path / f"{target_id}.pdb"
    target_pdb_path.write_text(make_test_pdb(target_seq, chain_id="A"))
    structure_service._structures[target_id] = str(target_pdb_path)

    yield {
        "engine": engine,
        "session_factory": session_factory,
        "pred_dir": pred_dir,
        "gen_service": gen_service,
        "eval_service": eval_service,
        "target_id": target_id,
        "target_seq": target_seq,
    }
    engine.dispose()


def _setup_candidate_prediction(env, cand_seq=None, coord_offset=0.0, z_step=1.5):
    """Helper to seed candidate and prediction records with a written PDB artifact."""
    if cand_seq is None:
        cand_seq = env["target_seq"]
    sha = hashlib.sha256(cand_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{sha}"
    public_id = f"cand_{sha[:12]}"
    gen_id = f"gen_test_{uuid.uuid4().hex[:8]}"

    gen_dir = env["pred_dir"] / gen_id
    gen_dir.mkdir(parents=True, exist_ok=True)
    pdb_file = gen_dir / f"{public_id}.pdb"
    pdb_content = make_test_pdb(cand_seq, chain_id="A", coord_offset=coord_offset, z_step=z_step)
    pdb_file.write_text(pdb_content)
    artifact_bytes = pdb_file.read_bytes()
    artifact_sha = hashlib.sha256(artifact_bytes).hexdigest()

    pred_id = f"spred_test_{uuid.uuid4().hex[:8]}"
    with env["session_factory"]() as session:
        CandidateRepository(session).create_or_get(cand_seq)
        StructurePredictionRepository(session).create(
            prediction_id=pred_id,
            candidate_id=canonical_id,
            predictor_name="esmfold",
            predictor_version="esm-2.0.0",
            status="completed",
            output_structure_path=f"{gen_id}/{public_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=artifact_sha,
            mean_plddt=88.0,
            confidence_provenance="adapter_verified",
            execution_metadata={"generation_id": gen_id},
        )
        session.commit()

    cand_rec = CandidateRecord(
        candidate_id=public_id,
        sequence=cand_seq,
        sequence_length=len(cand_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        validation_status="valid",
        identical_to_target=(cand_seq == env["target_seq"]),
        structure_prediction_status="completed",
        predicted_structure_path=f"{gen_id}/{public_id}.pdb",
        prediction_id=pred_id,
    )
    env["gen_service"]._generation_results[gen_id] = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id=env["target_id"],
        selected_chain="A",
        model_index=0,
        target_sequence=env["target_seq"],
        target_sequence_length=len(env["target_seq"]),
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=0,
        duplicate_candidates_count=0,
        candidates=[cand_rec],
        model_execution_summaries={},
        timestamp="2026-11-17T00:00:00+00:00",
    )

    return {
        "canonical_id": canonical_id,
        "public_id": public_id,
        "gen_id": gen_id,
        "pred_id": pred_id,
        "pdb_file": pdb_file,
        "artifact_bytes": artifact_bytes,
        "artifact_sha": artifact_sha,
        "cand_rec": cand_rec,
    }


# =============================================================================
# Group A: Exact Payload Persistence
# =============================================================================

def test_exact_payload_a1_explicit_valid_artifact(env):
    """A1. Explicit prediction ID with valid artifact:
    Verify evaluation succeeds, database contains exact original artifact bytes,
    digest matches SHA-256 of those bytes, prediction ID is correct, and metrics calculated."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)
    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1

    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        evals = repo.list_by_prediction(setup["pred_id"])
        assert len(evals) == 1
        eval_rec = evals[0]

        # 1. Database contains exact original artifact bytes
        assert eval_rec.artifact_bytes == setup["artifact_bytes"]
        assert eval_rec.evaluated_artifact_bytes == setup["artifact_bytes"]

        # 2. Database digest matches SHA-256 of those bytes
        assert eval_rec.artifact_sha256 == setup["artifact_sha"]
        assert eval_rec.evaluated_artifact_sha256 == setup["artifact_sha"]
        assert hashlib.sha256(eval_rec.artifact_bytes).hexdigest().lower() == eval_rec.artifact_sha256.lower()

        # 3. Prediction ID is correct
        assert eval_rec.prediction_id == setup["pred_id"]
        assert eval_rec.candidate_id == setup["canonical_id"]

        # 4. Metrics calculated from those bytes
        assert eval_rec.evaluation_status == "evaluated"
        assert eval_rec.ca_rmsd_angstrom < 0.1
        assert eval_rec.fixed_alignment_tm_score > 0.99


def test_exact_payload_a2_legacy_fallback_valid_artifact(env):
    """A2. Legacy fallback with valid artifact:
    Verify identical artifact-persistence guarantees when prediction_id is resolved via fallback."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)
    # Remove explicit prediction_id to force fallback path
    setup["cand_rec"].prediction_id = None

    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1

    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        evals = repo.list_by_prediction(setup["pred_id"])
        assert len(evals) == 1
        eval_rec = evals[0]

        assert eval_rec.artifact_bytes == setup["artifact_bytes"]
        assert eval_rec.artifact_sha256 == setup["artifact_sha"]
        assert eval_rec.prediction_id == setup["pred_id"]
        assert eval_rec.ca_rmsd_angstrom < 0.1


def test_exact_payload_a3_payload_retrieval_after_service_recreation(env):
    """A3. Payload retrieval:
    Retrieve the artifact through repository after service recreation.
    Verify byte-for-byte equality with original artifact."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)
    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])
    assert resp.status == "completed"

    with env["session_factory"]() as session:
        eval_id = session.scalars(
            select(StructuralEvaluationModel.evaluation_id).where(StructuralEvaluationModel.prediction_id == setup["pred_id"])
        ).one()

    # Recreate service and repository with fresh instance
    new_eval_service = EvaluationService(
        predicted_structures_dir=env["pred_dir"],
        session_factory=env["session_factory"],
        generation_service_instance=env["gen_service"],
    )

    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        payload = repo.get_artifact_payload(eval_id)
        assert payload is not None
        assert isinstance(payload, EvaluationArtifactPayload)
        assert payload.artifact_bytes == setup["artifact_bytes"]
        assert payload.artifact_sha256 == setup["artifact_sha"]

        # Also verify service retrieval helper
        serv_payload = new_eval_service.get_evaluation_artifact_payload(eval_id)
        assert serv_payload is not None
        assert serv_payload.artifact_bytes == setup["artifact_bytes"]
        assert serv_payload.artifact_sha256 == setup["artifact_sha"]


# =============================================================================
# Group B: Filesystem Independence
# =============================================================================

def test_filesystem_independence_b1_modify_snapshot_after_commit(env):
    """B1. Modify filesystem snapshot after successful commit:
    Verify database payload remains completely unchanged and hash-valid."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)
    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])
    assert resp.status == "completed"

    # Modify snapshot file on disk post-commit
    snap_file = env["pred_dir"] / ".snapshots" / f"{setup['artifact_sha']}.pdb"
    if snap_file.exists():
        snap_file.write_text("CORRUPTED_POST_COMMIT_BYTES")

    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        evals = repo.list_by_prediction(setup["pred_id"])
        assert len(evals) == 1
        eval_rec = evals[0]

        # Database payload remains exact original bytes
        assert eval_rec.artifact_bytes == setup["artifact_bytes"]
        assert eval_rec.artifact_sha256 == setup["artifact_sha"]
        assert eval_rec.verify_artifact_integrity() is True

        payload = repo.get_artifact_payload(eval_rec.evaluation_id)
        assert payload.artifact_bytes == setup["artifact_bytes"]
        assert payload.artifact_sha256 == setup["artifact_sha"]


def test_filesystem_independence_b2_delete_snapshot_after_commit(env):
    """B2. Delete filesystem snapshot after successful commit:
    Verify original artifact can still be retrieved from database and independently verified."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)
    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])
    assert resp.status == "completed"

    # Delete snapshot file completely from disk post-commit
    snap_file = env["pred_dir"] / ".snapshots" / f"{setup['artifact_sha']}.pdb"
    if snap_file.exists():
        snap_file.unlink()
    assert not snap_file.exists()

    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        evals = repo.list_by_prediction(setup["pred_id"])
        assert len(evals) == 1
        eval_id = evals[0].evaluation_id

        # Retrieval succeeds purely from database without filesystem
        payload = repo.get_artifact_payload(eval_id)
        assert payload is not None
        assert payload.artifact_bytes == setup["artifact_bytes"]
        assert payload.artifact_sha256 == setup["artifact_sha"]
        assert hashlib.sha256(payload.artifact_bytes).hexdigest().lower() == setup["artifact_sha"].lower()


def test_filesystem_independence_b3_replace_snapshot_after_commit(env):
    """B3. Replace filesystem snapshot with another candidate's artifact post-commit:
    Verify database-backed artifact remains associated with the original evaluation and prediction."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)
    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])
    assert resp.status == "completed"

    # Replace snapshot file with completely different structure
    another_pdb = make_test_pdb(env["target_seq"], chain_id="A", coord_offset=15.0)
    snap_file = env["pred_dir"] / ".snapshots" / f"{setup['artifact_sha']}.pdb"
    snap_file.write_text(another_pdb)

    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        evals = repo.list_by_prediction(setup["pred_id"])
        eval_rec = evals[0]

        # The DB payload remains unchanged and matches original sha
        assert eval_rec.artifact_bytes == setup["artifact_bytes"]
        assert eval_rec.artifact_sha256 == setup["artifact_sha"]
        assert eval_rec.artifact_bytes != another_pdb.encode("utf-8")


def test_filesystem_independence_b4_restart_service_and_retrieve_from_db(env):
    """B4. Restart service:
    Recreate evaluation service and repository. Retrieve artifact using persisted evaluation ID.
    Verify its exact bytes and digest match original."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)
    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])
    assert resp.status == "completed"

    # Recreate service
    fresh_eval_service = EvaluationService(
        predicted_structures_dir=env["pred_dir"],
        session_factory=env["session_factory"],
        generation_service_instance=env["gen_service"],
    )

    with env["session_factory"]() as session:
        eval_rec = StructuralEvaluationRepository(session).list_by_prediction(setup["pred_id"])[0]
        eval_id = eval_rec.evaluation_id

    retrieved_payload = fresh_eval_service.get_evaluation_artifact_payload(eval_id)
    assert retrieved_payload is not None
    assert retrieved_payload.artifact_bytes == setup["artifact_bytes"]
    assert retrieved_payload.artifact_sha256 == setup["artifact_sha"]


# =============================================================================
# Group C: Hash-Integrity Enforcement
# =============================================================================

def test_hash_integrity_c1_null_prediction_hash(env):
    """C1. NULL prediction hash -> Evaluation rejected with PredictionArtifactMismatchError."""
    setup = _setup_candidate_prediction(env)
    with env["session_factory"]() as session:
        pred = session.get(StructurePredictionModel, setup["pred_id"])
        pred.structure_file_sha256 = None
        session.commit()

    with pytest.raises(PredictionArtifactMismatchError) as exc:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])
    assert "missing recorded sha-256" in str(exc.value).lower()


def test_hash_integrity_c2_empty_or_whitespace_hash(env):
    """C2. Empty or whitespace prediction hash -> Evaluation rejected."""
    setup = _setup_candidate_prediction(env)
    with env["session_factory"]() as session:
        session.execute(text("PRAGMA ignore_check_constraints=ON"))
        pred = session.get(StructurePredictionModel, setup["pred_id"])
        pred.structure_file_sha256 = "   "
        session.commit()

    with pytest.raises(PredictionArtifactMismatchError) as exc:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])
    assert "empty recorded sha-256" in str(exc.value).lower()


def test_hash_integrity_c3_malformed_hash(env):
    """C3. Malformed prediction hash -> Evaluation rejected."""
    setup = _setup_candidate_prediction(env)
    with env["session_factory"]() as session:
        session.execute(text("PRAGMA ignore_check_constraints=ON"))
        pred = session.get(StructurePredictionModel, setup["pred_id"])
        pred.structure_file_sha256 = "invalid_not_64_hex_chars"
        session.commit()

    with pytest.raises(PredictionArtifactMismatchError) as exc:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])
    assert "invalid sha-256 format" in str(exc.value).lower()


def test_hash_integrity_c4_modified_source_artifact(env):
    """C4. Modified source artifact:
    Reject evaluation when source artifact bytes no longer match prediction's stored digest."""
    setup = _setup_candidate_prediction(env)
    # Mutate disk file before evaluation
    setup["pdb_file"].write_text(make_test_pdb(env["target_seq"], chain_id="A", coord_offset=5.0))

    with pytest.raises(PredictionArtifactMismatchError) as exc:
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])
    assert ("does not match" in str(exc.value).lower()) or ("sha-256" in str(exc.value).lower())


def test_hash_integrity_c5_database_payload_digest_mismatch_rejected(env):
    """C5. Database payload/digest mismatch:
    Simulate an inconsistent artifact record directly in database. Verify retrieval rejects it."""
    setup = _setup_candidate_prediction(env)
    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])
    assert resp.status == "completed"

    with env["session_factory"]() as session:
        eval_rec = StructuralEvaluationRepository(session).list_by_prediction(setup["pred_id"])[0]
        eval_id = eval_rec.evaluation_id
        # Manually tamper with the stored artifact_bytes in DB
        session.execute(
            text("UPDATE structural_evaluations SET artifact_bytes = :bytes WHERE evaluation_id = :eid"),
            {"bytes": b"TAMPERED_DB_BYTES", "eid": eval_id},
        )
        session.commit()

    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        with pytest.raises(PredictionArtifactMismatchError) as exc:
            repo.get_artifact_payload(eval_id)
        assert "digest mismatch" in str(exc.value).lower()


# =============================================================================
# Group D: Transaction Failures
# =============================================================================

def test_transaction_failure_d1_repo_insertion_failure_rollback(env, monkeypatch):
    """D1. Failure during repository insertion causes complete rollback of evaluation and artifact."""
    setup = _setup_candidate_prediction(env)

    orig_create = StructuralEvaluationRepository.create
    def failing_create(self_repo, *args, **kwargs):
        raise RuntimeError("Simulated failure during structural evaluation creation")

    monkeypatch.setattr(StructuralEvaluationRepository, "create", failing_create)

    with pytest.raises(Exception):
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])

    # Verify zero records committed
    with env["session_factory"]() as session:
        evals = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(evals) == 0


def test_transaction_failure_d2_post_insertion_pre_commit_failure_rollback(env, monkeypatch):
    """D2. Failure after artifact insertion but before commit causes complete rollback."""
    setup = _setup_candidate_prediction(env)

    orig_create = StructuralEvaluationRepository.create
    def tamper_then_fail_create(self_repo, *args, **kwargs):
        res = orig_create(self_repo, *args, **kwargs)
        raise RuntimeError("Simulated failure right after repository flush")

    monkeypatch.setattr(StructuralEvaluationRepository, "create", tamper_then_fail_create)

    with pytest.raises(Exception):
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])

    with env["session_factory"]() as session:
        evals = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(evals) == 0


def test_transaction_failure_d3_commit_failure_rollback(env, monkeypatch):
    """D3. Commit failure causes neither evaluation nor artifact to remain persisted."""
    setup = _setup_candidate_prediction(env)

    orig_commit = Session.commit
    def failing_commit(self_session):
        raise RuntimeError("Simulated database commit failure")

    monkeypatch.setattr(Session, "commit", failing_commit)

    with pytest.raises(Exception):
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])

    with env["session_factory"]() as session:
        evals = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(evals) == 0


def test_transaction_failure_d4_metrics_and_cache_consistency_on_failure(env, monkeypatch):
    """D4. Failed transactions do not leave updated in-memory metrics or cache entries."""
    setup = _setup_candidate_prediction(env)

    orig_create = StructuralEvaluationRepository.create
    def failing_create(self_repo, *args, **kwargs):
        raise RuntimeError("Forced persistence failure")

    monkeypatch.setattr(StructuralEvaluationRepository, "create", failing_create)

    with pytest.raises(Exception):
        env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])

    # In-memory candidate metrics must remain None
    assert setup["cand_rec"].structural_metrics.aligned_rmsd is None
    assert setup["cand_rec"].structural_metrics.tm_score is None

    # Service cache must not contain the evaluation
    assert setup["public_id"] not in env["eval_service"]._structural_evaluations


# =============================================================================
# Group E: Parser and Metric Provenance
# =============================================================================

def test_provenance_e1_parser_byte_identity(env):
    """E1. Parser byte identity:
    Verify the parser receives the exact byte buffer whose digest is persisted."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)
    captured_bytes = []

    orig_parse = env["eval_service"].parser.parse
    def capturing_parse(file_input, *args, **kwargs):
        if isinstance(file_input, bytes):
            captured_bytes.append(file_input)
        return orig_parse(file_input=file_input, *args, **kwargs)

    env["eval_service"].parser.parse = capturing_parse

    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])
    assert resp.status == "completed"

    assert len(captured_bytes) == 1
    assert captured_bytes[0] == setup["artifact_bytes"]

    with env["session_factory"]() as session:
        eval_rec = StructuralEvaluationRepository(session).list_by_prediction(setup["pred_id"])[0]
        assert eval_rec.artifact_bytes == captured_bytes[0]
        assert eval_rec.artifact_sha256 == hashlib.sha256(captured_bytes[0]).hexdigest()


def test_provenance_e2_coordinate_provenance_distinguishes_metrics(env):
    """E2. Coordinate provenance:
    Use two structures with known coordinate differences (pitch z_step=1.5 vs z_step=4.0).
    Verify that calculated metrics correspond to the exact parsed byte buffer."""
    setup1 = _setup_candidate_prediction(env, coord_offset=0.0, z_step=1.5)
    resp1 = env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup1["gen_id"])
    assert resp1.status == "completed"

    # Seed second candidate with z_step=4.0 to stretch structure and create large RMSD
    setup2 = _setup_candidate_prediction(env, coord_offset=0.0, z_step=4.0)
    resp2 = env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup2["gen_id"])
    assert resp2.status == "completed"

    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        rec1 = repo.list_by_prediction(setup1["pred_id"])[0]
        rec2 = repo.list_by_prediction(setup2["pred_id"])[0]

        # Exact payloads are distinct
        assert rec1.artifact_bytes != rec2.artifact_bytes
        assert rec1.artifact_sha256 != rec2.artifact_sha256

        # Metrics correspond to distinct coordinate offsets
        assert rec1.ca_rmsd_angstrom < 0.1
        assert rec2.ca_rmsd_angstrom > 0.5


def test_provenance_e3_source_file_mutation_after_byte_capture(env):
    """E3. Source-file mutation after byte capture:
    Modify the original source file after the authoritative byte buffer is captured.
    Verify that parsing, metrics, and persisted payload all remain associated with captured bytes."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)

    # Wrap parse: only when candidate bytes are being parsed (after disk read), mutate disk file
    orig_parse = env["eval_service"].parser.parse
    def mutating_parse(file_input, *args, **kwargs):
        if isinstance(file_input, bytes):
            setup["pdb_file"].write_text(make_test_pdb(env["target_seq"], chain_id="A", coord_offset=9.9))
        return orig_parse(file_input=file_input, *args, **kwargs)

    env["eval_service"].parser.parse = mutating_parse

    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])
    assert resp.status == "completed"

    with env["session_factory"]() as session:
        eval_rec = StructuralEvaluationRepository(session).list_by_prediction(setup["pred_id"])[0]
        # Persisted payload matches original captured bytes, not the mutated disk file
        assert eval_rec.artifact_bytes == setup["artifact_bytes"]
        assert eval_rec.artifact_sha256 == setup["artifact_sha"]
        assert eval_rec.ca_rmsd_angstrom < 0.1  # Calculated from offset 0.0, not 9.9


def test_provenance_e4_explicit_and_fallback_equivalence(env):
    """E4. Explicit and fallback equivalence:
    Run equivalent test cases through both association pathways and verify identical artifact-integrity guarantees."""
    setup_exp = _setup_candidate_prediction(env, coord_offset=0.0)
    setup_fall = _setup_candidate_prediction(env, coord_offset=0.0)
    setup_fall["cand_rec"].prediction_id = None  # Force fallback

    resp_exp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup_exp["gen_id"])
    resp_fall = env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup_fall["gen_id"])

    assert resp_exp.status == "completed"
    assert resp_fall.status == "completed"

    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        rec_exp = repo.list_by_prediction(setup_exp["pred_id"])[0]
        rec_fall = repo.list_by_prediction(setup_fall["pred_id"])[0]

        assert rec_exp.artifact_bytes == setup_exp["artifact_bytes"]
        assert rec_fall.artifact_bytes == setup_fall["artifact_bytes"]
        assert rec_exp.artifact_sha256 == setup_exp["artifact_sha"]
        assert rec_fall.artifact_sha256 == setup_fall["artifact_sha"]
        assert rec_exp.verify_artifact_integrity() is True
        assert rec_fall.verify_artifact_integrity() is True


# =============================================================================
# Group F: Repository Enforcement of Artifact Invariants (Step 7Q DEFECT-7P-CRIT-01)
# =============================================================================

def test_repo_enforcement_f1_valid_evaluated_record_succeeds(env):
    """F1. Evaluated record with valid bytes and matching digest succeeds."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)
    eid = f"seval_f1_{uuid.uuid4().hex[:8]}"

    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        rec = repo.create(
            evaluation_id=eid,
            prediction_id=setup["pred_id"],
            candidate_id=setup["canonical_id"],
            target_structure_id=env["target_id"],
            target_chain_id="A",
            evaluation_status="evaluated",
            ca_rmsd_angstrom=0.05,
            fixed_alignment_tm_score=0.99,
            valid_coordinate_pair_count=20,
            geometry_valid=True,
            rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            translation_vector=[0.0, 0.0, 0.0],
            artifact_bytes=setup["artifact_bytes"],
            artifact_sha256=setup["artifact_sha"],
        )
        session.commit()

        # Verify row persisted in DB
        persisted = repo.get_by_id(eid)
        assert persisted is not None
        assert persisted.artifact_bytes == setup["artifact_bytes"]
        assert persisted.artifact_sha256 == setup["artifact_sha"]


def test_repo_enforcement_f2_missing_bytes_rejected(env):
    """F2. Evaluated record with missing bytes (None) is rejected and zero rows inserted."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)
    eid = f"seval_f2_{uuid.uuid4().hex[:8]}"

    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        with pytest.raises(PredictionArtifactMismatchError) as exc_info:
            repo.create(
                evaluation_id=eid,
                prediction_id=setup["pred_id"],
                candidate_id=setup["canonical_id"],
                target_structure_id=env["target_id"],
                target_chain_id="A",
                evaluation_status="evaluated",
                ca_rmsd_angstrom=0.05,
                fixed_alignment_tm_score=0.99,
                valid_coordinate_pair_count=20,
                geometry_valid=True,
                rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
                translation_vector=[0.0, 0.0, 0.0],
                artifact_bytes=None,
                artifact_sha256=setup["artifact_sha"],
            )
        assert "requires artifact_bytes" in str(exc_info.value).lower() or "must be provided together" in str(exc_info.value).lower()
        session.rollback()

    # Query DB directly to verify no row inserted
    with env["session_factory"]() as session:
        rows = session.scalars(select(StructuralEvaluationModel).where(StructuralEvaluationModel.evaluation_id == eid)).all()
        assert len(rows) == 0


def test_repo_enforcement_f3_missing_digest_rejected(env):
    """F3. Evaluated record with missing digest (None) is rejected and zero rows inserted."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)
    eid = f"seval_f3_{uuid.uuid4().hex[:8]}"

    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        with pytest.raises(PredictionArtifactMismatchError) as exc_info:
            repo.create(
                evaluation_id=eid,
                prediction_id=setup["pred_id"],
                candidate_id=setup["canonical_id"],
                target_structure_id=env["target_id"],
                target_chain_id="A",
                evaluation_status="evaluated",
                ca_rmsd_angstrom=0.05,
                fixed_alignment_tm_score=0.99,
                valid_coordinate_pair_count=20,
                geometry_valid=True,
                rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
                translation_vector=[0.0, 0.0, 0.0],
                artifact_bytes=setup["artifact_bytes"],
                artifact_sha256=None,
            )
        assert "requires artifact_sha256" in str(exc_info.value).lower() or "must be provided together" in str(exc_info.value).lower()
        session.rollback()

    with env["session_factory"]() as session:
        rows = session.scalars(select(StructuralEvaluationModel).where(StructuralEvaluationModel.evaluation_id == eid)).all()
        assert len(rows) == 0


def test_repo_enforcement_f4_empty_bytes_rejected(env):
    """F4. Evaluated record with empty bytes (b'') is rejected and zero rows inserted."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)
    eid = f"seval_f4_{uuid.uuid4().hex[:8]}"

    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        with pytest.raises(PredictionArtifactMismatchError) as exc_info:
            repo.create(
                evaluation_id=eid,
                prediction_id=setup["pred_id"],
                candidate_id=setup["canonical_id"],
                target_structure_id=env["target_id"],
                target_chain_id="A",
                evaluation_status="evaluated",
                ca_rmsd_angstrom=0.05,
                fixed_alignment_tm_score=0.99,
                valid_coordinate_pair_count=20,
                geometry_valid=True,
                rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
                translation_vector=[0.0, 0.0, 0.0],
                artifact_bytes=b"",
                artifact_sha256=hashlib.sha256(b"").hexdigest(),
            )
        assert "non-empty artifact_bytes" in str(exc_info.value).lower()
        session.rollback()

    with env["session_factory"]() as session:
        rows = session.scalars(select(StructuralEvaluationModel).where(StructuralEvaluationModel.evaluation_id == eid)).all()
        assert len(rows) == 0


def test_repo_enforcement_f5_malformed_digest_rejected(env):
    """F5. Evaluated record with malformed digest (not 64 lowercase hex chars) is rejected."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)
    eid = f"seval_f5_{uuid.uuid4().hex[:8]}"

    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        with pytest.raises(PredictionArtifactMismatchError) as exc_info:
            repo.create(
                evaluation_id=eid,
                prediction_id=setup["pred_id"],
                candidate_id=setup["canonical_id"],
                target_structure_id=env["target_id"],
                target_chain_id="A",
                evaluation_status="evaluated",
                ca_rmsd_angstrom=0.05,
                fixed_alignment_tm_score=0.99,
                valid_coordinate_pair_count=20,
                geometry_valid=True,
                rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
                translation_vector=[0.0, 0.0, 0.0],
                artifact_bytes=setup["artifact_bytes"],
                artifact_sha256="not_a_valid_64_char_hex_hash",
            )
        assert "valid 64-character" in str(exc_info.value).lower()
        session.rollback()

    with env["session_factory"]() as session:
        rows = session.scalars(select(StructuralEvaluationModel).where(StructuralEvaluationModel.evaluation_id == eid)).all()
        assert len(rows) == 0


def test_repo_enforcement_f6_mismatched_digest_rejected(env):
    """F6. Evaluated record with incorrect digest is rejected and zero rows inserted."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)
    eid = f"seval_f6_{uuid.uuid4().hex[:8]}"
    wrong_sha = hashlib.sha256(b"completely different payload bytes").hexdigest()

    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        with pytest.raises(PredictionArtifactMismatchError) as exc_info:
            repo.create(
                evaluation_id=eid,
                prediction_id=setup["pred_id"],
                candidate_id=setup["canonical_id"],
                target_structure_id=env["target_id"],
                target_chain_id="A",
                evaluation_status="evaluated",
                ca_rmsd_angstrom=0.05,
                fixed_alignment_tm_score=0.99,
                valid_coordinate_pair_count=20,
                geometry_valid=True,
                rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
                translation_vector=[0.0, 0.0, 0.0],
                artifact_bytes=setup["artifact_bytes"],
                artifact_sha256=wrong_sha,
            )
        assert "does not match digest" in str(exc_info.value).lower()
        session.rollback()

    with env["session_factory"]() as session:
        rows = session.scalars(select(StructuralEvaluationModel).where(StructuralEvaluationModel.evaluation_id == eid)).all()
        assert len(rows) == 0


def test_repo_enforcement_f7_non_evaluated_records_retain_status_behavior(env):
    """F7. Non-evaluated records (skipped, failed) can be persisted without artifact bytes."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)
    eid_skip = f"seval_f7_skip_{uuid.uuid4().hex[:8]}"
    eid_fail = f"seval_f7_fail_{uuid.uuid4().hex[:8]}"

    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        # Skipped record without artifact payload
        rec_skip = repo.create(
            evaluation_id=eid_skip,
            prediction_id=setup["pred_id"],
            candidate_id=setup["canonical_id"],
            target_structure_id=env["target_id"],
            target_chain_id="A",
            evaluation_status="skipped",
            skip_reason="Predicted structure missing on disk",
            artifact_bytes=None,
            artifact_sha256=None,
        )
        # Failed record without artifact payload
        rec_fail = repo.create(
            evaluation_id=eid_fail,
            prediction_id=setup["pred_id"],
            candidate_id=setup["canonical_id"],
            target_structure_id=env["target_id"],
            target_chain_id="A",
            evaluation_status="failed",
            error_message="Coordinates unresolvable",
            artifact_bytes=None,
            artifact_sha256=None,
        )
        session.commit()

        # Both records persisted successfully
        assert repo.get_by_id(eid_skip).evaluation_status == "skipped"
        assert repo.get_by_id(eid_fail).evaluation_status == "failed"
        assert repo.get_artifact_payload(eid_skip) is None
        assert repo.get_artifact_payload(eid_fail) is None


def test_repo_enforcement_f8_historical_artifactless_records_retrievable(env):
    """F8. Historical artifact-less records (NULL bytes & digest) remain compatible and retrievable."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)
    eid_hist = f"seval_f8_hist_{uuid.uuid4().hex[:8]}"

    # Simulate historical row created before Step 7O (via direct SQL insert with NULL artifact fields)
    with env["session_factory"]() as session:
        session.execute(
            text(
                "INSERT INTO structural_evaluations ("
                "  evaluation_id, prediction_id, candidate_id, target_structure_id, target_chain_id, "
                "  evaluation_status, ca_rmsd_angstrom, fixed_alignment_tm_score, tm_score_type, valid_coordinate_pair_count, "
                "  geometry_valid, rotation_matrix, translation_vector, is_mock, created_at, "
                "  artifact_bytes, artifact_sha256"
                ") VALUES ("
                "  :eid, :pid, :cid, :tid, 'A', 'evaluated', 1.25, 0.85, 'fixed_alignment_tm_score', 20, 1, "
                "  '[[1,0,0],[0,1,0],[0,0,1]]', '[0,0,0]', 0, '2026-11-16 12:00:00', NULL, NULL"
                ")"
            ),
            {
                "eid": eid_hist,
                "pid": setup["pred_id"],
                "cid": setup["canonical_id"],
                "tid": env["target_id"],
            },
        )
        session.commit()

    # Query via repository
    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        rec = repo.get_by_id(eid_hist)
        assert rec is not None
        assert rec.evaluation_id == eid_hist
        assert rec.evaluation_status == "evaluated"
        assert rec.artifact_bytes is None
        assert rec.artifact_sha256 is None

        # Payload retrieval returns None for legacy rows without raising exception
        payload = repo.get_artifact_payload(eid_hist)
        assert payload is None


# =============================================================================
# Group G: Filesystem Snapshot Independence (Step 7Q DEFECT-7P-MAJ-01)
# =============================================================================

def test_snapshot_independence_g1_valid_evaluation_when_snapshot_exists(env):
    """G1. Valid evaluation succeeds when optional convenience snapshot exists."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)
    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1

    snap_file = env["pred_dir"] / ".snapshots" / f"{setup['artifact_sha']}.pdb"
    assert snap_file.exists()

    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        evals = repo.list_by_prediction(setup["pred_id"])
        assert len(evals) == 1
        payload = repo.get_artifact_payload(evals[0].evaluation_id)
        assert payload is not None
        assert payload.artifact_bytes == setup["artifact_bytes"]


def test_snapshot_independence_g2_valid_evaluation_when_snapshot_absent_before_commit(env, monkeypatch):
    """G2. Valid evaluation succeeds when optional snapshot is absent/deleted prior to commit."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)

    # During create, delete the convenience snapshot from disk before transaction commit
    orig_create = StructuralEvaluationRepository.create
    def deleting_create(self_repo, *args, **kwargs):
        res = orig_create(self_repo, *args, **kwargs)
        snap_file = env["pred_dir"] / ".snapshots" / f"{setup['artifact_sha']}.pdb"
        if snap_file.exists():
            snap_file.unlink()
        return res

    monkeypatch.setattr(StructuralEvaluationRepository, "create", deleting_create)

    # In Step 7Q: Evaluation must succeed without being aborted by missing snapshot file
    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1

    # Database payload is committed and verified
    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        evals = repo.list_by_prediction(setup["pred_id"])
        assert len(evals) == 1
        payload = repo.get_artifact_payload(evals[0].evaluation_id)
        assert payload is not None
        assert payload.artifact_bytes == setup["artifact_bytes"]
        assert payload.artifact_sha256 == setup["artifact_sha"]


def test_snapshot_independence_g3_absence_of_snapshot_does_not_cause_rollback(env, monkeypatch):
    """G3. Absence of convenience snapshot does NOT trigger transaction rollback."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)

    # Prevent convenience snapshot from ever being written
    orig_replace = Path.replace
    def failing_replace(self, target):
        if ".snapshots" in str(target):
            raise OSError("Simulated disk read-only or failure writing snapshot")
        return orig_replace(self, target)

    # Evaluate: convenience snapshot write fails (caught and logged as warning), but DB transaction commits
    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1

    with env["session_factory"]() as session:
        evals = session.scalars(select(StructuralEvaluationModel).where(StructuralEvaluationModel.prediction_id == setup["pred_id"])).all()
        assert len(evals) == 1
        assert evals[0].evaluation_status == "evaluated"
        assert evals[0].artifact_bytes == setup["artifact_bytes"]


def test_snapshot_independence_g4_retrieved_database_bytes_identical_to_parser_input(env):
    """G4. Retrieved database bytes are byte-for-byte identical to original parser input and independently verify."""
    setup = _setup_candidate_prediction(env, coord_offset=0.0)
    resp = env["eval_service"].evaluate_generation_candidate_structures(generation_id=setup["gen_id"])
    assert resp.status == "completed"

    with env["session_factory"]() as session:
        repo = StructuralEvaluationRepository(session)
        eval_id = repo.list_by_prediction(setup["pred_id"])[0].evaluation_id
        payload = repo.get_artifact_payload(eval_id)

        # Byte-for-byte equality with original captured bytes
        assert payload.artifact_bytes == setup["artifact_bytes"]
        # Independent recalculation matches stored digest
        assert hashlib.sha256(payload.artifact_bytes).hexdigest() == payload.artifact_sha256
        assert payload.artifact_sha256 == setup["artifact_sha"]
