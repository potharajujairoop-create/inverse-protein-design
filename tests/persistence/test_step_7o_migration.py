"""Migration and schema integrity tests for Step 7O migration f7a281c901e4.

Tests:
1. Upgrade from e51466dc8605 to f7a281c901e4 on an isolated SQLite database.
2. Correct creation of new artifact columns and index.
3. Historical-row compatibility: legacy rows created at e51466dc8605 survive upgrade.
4. New evaluation artifact persistence with exact payload and digest.
5. Database check constraints:
   - Format constraint: rejects non-64 hex char digests.
   - Coexistence constraint: rejects bytes without hash or hash without bytes.
6. Downgrade from f7a281c901e4 back to e51466dc8605.
"""

import os
import tempfile
import hashlib
from pathlib import Path
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from alembic.config import Config
from alembic import command

from backend.persistence.config import get_project_root


@pytest.fixture
def migration_test_db():
    """Sets up an isolated SQLite database for migration lifecycle testing."""
    project_root = get_project_root()
    alembic_ini_path = project_root / "alembic.ini"
    assert alembic_ini_path.exists()

    with tempfile.TemporaryDirectory() as tmpdir:
        test_db_path = Path(tmpdir) / "step_7o_mig_test.db"
        test_db_url = f"sqlite:///{test_db_path.as_posix()}"

        orig_env_url = os.environ.get("IPDP_DATABASE_URL")
        os.environ["IPDP_DATABASE_URL"] = test_db_url

        cfg = Config(str(alembic_ini_path))
        cfg.set_main_option("sqlalchemy.url", test_db_url)
        cfg.set_main_option("script_location", str(project_root / "backend" / "persistence" / "migrations"))

        try:
            yield {
                "cfg": cfg,
                "db_url": test_db_url,
                "db_path": test_db_path,
            }
        finally:
            if orig_env_url is not None:
                os.environ["IPDP_DATABASE_URL"] = orig_env_url
            else:
                os.environ.pop("IPDP_DATABASE_URL", None)


def test_migration_upgrade_and_historical_row_compatibility(migration_test_db):
    """Test upgrade from e51466dc8605 to f7a281c901e4, verifying historical row compatibility."""
    cfg = migration_test_db["cfg"]
    db_url = migration_test_db["db_url"]

    # 1. Upgrade to parent revision e51466dc8605
    command.upgrade(cfg, "e51466dc8605")

    engine = create_engine(db_url)
    try:
        # Seed candidate, prediction, and legacy evaluation record at e51466dc8605
        seq_bytes = b"ACDEF"
        sha = hashlib.sha256(seq_bytes).hexdigest()
        cand_id = f"cand_{sha}"
        with engine.begin() as conn:
            conn.execute(text("PRAGMA foreign_keys=ON"))
            conn.execute(
                text(
                    "INSERT INTO candidates (candidate_id, sequence_sha256, sequence_text, sequence_length, created_at) "
                    "VALUES (:cid, :sha, 'ACDEF', 5, '2026-11-16T12:00:00+00:00')"
                ),
                {"cid": cand_id, "sha": sha},
            )
            conn.execute(
                text(
                    "INSERT INTO structure_predictions (prediction_id, candidate_id, predictor_name, predictor_version, status, output_structure_path, output_structure_format, created_at) "
                    "VALUES ('spred_legacy_001', :cid, 'esmfold', '1.0', 'completed', 'data/legacy.pdb', 'pdb', '2026-11-16T12:00:00+00:00')"
                ),
                {"cid": cand_id},
            )
            conn.execute(
                text(
                    "INSERT INTO structural_evaluations (evaluation_id, prediction_id, candidate_id, target_structure_id, target_chain_id, evaluation_status, ca_rmsd_angstrom, fixed_alignment_tm_score, valid_coordinate_pair_count, geometry_valid, rotation_matrix, translation_vector, is_mock, created_at) "
                    "VALUES ('seval_legacy_001', 'spred_legacy_001', :cid, '1CRN', 'A', 'evaluated', 1.25, 0.85, 5, 1, '[[1,0,0],[0,1,0],[0,0,1]]', '[0,0,0]', 0, '2026-11-16T12:00:00+00:00')"
                ),
                {"cid": cand_id},
            )

        # 2. Upgrade to f7a281c901e4 (HEAD)
        command.upgrade(cfg, "f7a281c901e4")

        # 3. Verify columns and index on structural_evaluations
        inspector = inspect(engine)
        cols = {c["name"]: c for c in inspector.get_columns("structural_evaluations")}
        assert "artifact_bytes" in cols
        assert "artifact_sha256" in cols
        assert cols["artifact_bytes"]["nullable"] is True
        assert cols["artifact_sha256"]["nullable"] is True

        indexes = {idx["name"]: idx for idx in inspector.get_indexes("structural_evaluations")}
        assert "idx_seval_artifact_sha256" in indexes

        # 4. Verify historical row preserved with NULL artifact bytes and sha256
        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT evaluation_id, artifact_bytes, artifact_sha256, ca_rmsd_angstrom FROM structural_evaluations WHERE evaluation_id = 'seval_legacy_001'")
            ).mappings().one()
            assert row["evaluation_id"] == "seval_legacy_001"
            assert row["artifact_bytes"] is None
            assert row["artifact_sha256"] is None
            assert row["ca_rmsd_angstrom"] == 1.25

        # 5. Insert new evaluation record with valid artifact_bytes and artifact_sha256
        test_bytes = b"HEADER TEST PDB BYTES FOR STEP 7O MIGRATION"
        test_sha = hashlib.sha256(test_bytes).hexdigest()
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO structural_evaluations (evaluation_id, prediction_id, candidate_id, target_structure_id, target_chain_id, evaluation_status, ca_rmsd_angstrom, fixed_alignment_tm_score, valid_coordinate_pair_count, geometry_valid, rotation_matrix, translation_vector, is_mock, created_at, artifact_bytes, artifact_sha256) "
                    "VALUES ('seval_new_002', 'spred_legacy_001', :cid, '1CRN', 'A', 'evaluated', 0.95, 0.90, 5, 1, '[[1,0,0],[0,1,0],[0,0,1]]', '[0,0,0]', 0, '2026-11-17T02:00:00+00:00', :bytes, :sha)"
                ),
                {"cid": cand_id, "bytes": test_bytes, "sha": test_sha},
            )

        with engine.connect() as conn:
            row = conn.execute(
                text("SELECT evaluation_id, artifact_bytes, artifact_sha256 FROM structural_evaluations WHERE evaluation_id = 'seval_new_002'")
            ).mappings().one()
            assert row["evaluation_id"] == "seval_new_002"
            assert row["artifact_bytes"] == test_bytes
            assert row["artifact_sha256"] == test_sha

    finally:
        engine.dispose()


def test_migration_constraints_enforcement(migration_test_db):
    """Verify check constraints added in f7a281c901e4 reject inconsistent or malformed artifact rows."""
    cfg = migration_test_db["cfg"]
    db_url = migration_test_db["db_url"]

    command.upgrade(cfg, "f7a281c901e4")

    engine = create_engine(db_url)
    try:
        seq_bytes = b"ACDEF"
        sha = hashlib.sha256(seq_bytes).hexdigest()
        cand_id = f"cand_{sha}"
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO candidates (candidate_id, sequence_sha256, sequence_text, sequence_length, created_at) "
                    "VALUES (:cid, :sha, 'ACDEF', 5, '2026-11-16T12:00:00+00:00')"
                ),
                {"cid": cand_id, "sha": sha},
            )
            conn.execute(
                text(
                    "INSERT INTO structure_predictions (prediction_id, candidate_id, predictor_name, predictor_version, status, output_structure_path, output_structure_format, created_at) "
                    "VALUES ('spred_c_001', :cid, 'esmfold', '1.0', 'completed', 'data/c.pdb', 'pdb', '2026-11-16T12:00:00+00:00')"
                ),
                {"cid": cand_id},
            )

        # 1. Reject bytes without hash (coexistence constraint)
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO structural_evaluations (evaluation_id, prediction_id, candidate_id, target_structure_id, target_chain_id, evaluation_status, is_mock, created_at, artifact_bytes, artifact_sha256) "
                        "VALUES ('seval_err_1', 'spred_c_001', :cid, '1CRN', 'A', 'skipped', 0, '2026-11-17T00:00:00+00:00', :bytes, NULL)"
                    ),
                    {"cid": cand_id, "bytes": b"SOMETHING"},
                )

        # 2. Reject hash without bytes (coexistence constraint)
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO structural_evaluations (evaluation_id, prediction_id, candidate_id, target_structure_id, target_chain_id, evaluation_status, is_mock, created_at, artifact_bytes, artifact_sha256) "
                        "VALUES ('seval_err_2', 'spred_c_001', :cid, '1CRN', 'A', 'skipped', 0, '2026-11-17T00:00:00+00:00', NULL, :sha)"
                    ),
                    {"cid": cand_id, "sha": "a" * 64},
                )

        # 3. Reject malformed hash format (format constraint: length != 64 or non-hex)
        with pytest.raises(IntegrityError):
            with engine.begin() as conn:
                conn.execute(
                    text(
                        "INSERT INTO structural_evaluations (evaluation_id, prediction_id, candidate_id, target_structure_id, target_chain_id, evaluation_status, is_mock, created_at, artifact_bytes, artifact_sha256) "
                        "VALUES ('seval_err_3', 'spred_c_001', :cid, '1CRN', 'A', 'skipped', 0, '2026-11-17T00:00:00+00:00', :bytes, :sha)"
                    ),
                    {"cid": cand_id, "bytes": b"SOMETHING", "sha": "not_a_valid_hex_string"},
                )

    finally:
        engine.dispose()


def test_migration_downgrade_to_parent(migration_test_db):
    """Verify clean downgrade from f7a281c901e4 back to e51466dc8605."""
    cfg = migration_test_db["cfg"]
    db_url = migration_test_db["db_url"]

    # Upgrade to head
    command.upgrade(cfg, "f7a281c901e4")

    # Downgrade back to e51466dc8605
    command.downgrade(cfg, "e51466dc8605")

    engine = create_engine(db_url)
    try:
        inspector = inspect(engine)
        cols = {c["name"] for c in inspector.get_columns("structural_evaluations")}
        assert "artifact_bytes" not in cols
        assert "artifact_sha256" not in cols
        assert "evaluation_id" in cols
        assert "ca_rmsd_angstrom" in cols
    finally:
        engine.dispose()
