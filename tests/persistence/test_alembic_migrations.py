"""Tests for Alembic migration upgrade, downgrade, and re-upgrade on isolated SQLite databases."""

import os
import tempfile
from pathlib import Path
from sqlalchemy import create_engine, inspect
from alembic.config import Config
from alembic import command

from backend.persistence.config import get_project_root


def test_alembic_upgrade_downgrade_lifecycle():
    """Verify Alembic migrations apply cleanly from scratch, roll back to base, and re-apply."""
    project_root = get_project_root()
    alembic_ini_path = project_root / "alembic.ini"
    assert alembic_ini_path.exists(), "alembic.ini must exist in project root"

    with tempfile.TemporaryDirectory() as tmpdir:
        test_db_path = Path(tmpdir) / "migration_test.db"
        test_db_url = f"sqlite:///{test_db_path.as_posix()}"

        orig_env_url = os.environ.get("IPDP_DATABASE_URL")
        os.environ["IPDP_DATABASE_URL"] = test_db_url
        try:
            cfg = Config(str(alembic_ini_path))
            cfg.set_main_option("sqlalchemy.url", test_db_url)
            # Ensure alembic script_location resolves properly
            cfg.set_main_option("script_location", str(project_root / "backend" / "persistence" / "migrations"))

            # 1. Upgrade from empty to head
            command.upgrade(cfg, "head")

            engine = create_engine(test_db_url)
            try:
                inspector = inspect(engine)
                tables = set(inspector.get_table_names())
                assert "generations" in tables
                assert "candidates" in tables
                assert "generation_candidates" in tables
                assert "property_predictions" in tables
                assert "structure_predictions" in tables
                assert "structural_evaluations" in tables
                assert "alembic_version" in tables

                # Verify columns on candidates
                cand_cols = {c["name"] for c in inspector.get_columns("candidates")}
                assert {"candidate_id", "sequence_sha256", "sequence_text", "sequence_length", "created_at"}.issubset(cand_cols)

                # Verify columns on structural_evaluations
                seval_cols = {c["name"] for c in inspector.get_columns("structural_evaluations")}
                assert {"evaluation_id", "prediction_id", "candidate_id", "evaluation_status", "ca_rmsd_angstrom", "fixed_alignment_tm_score", "rotation_matrix", "translation_vector"}.issubset(seval_cols)

                # 2. Downgrade back to base
                command.downgrade(cfg, "base")
                inspector = inspect(engine)
                tables_after_downgrade = set(inspector.get_table_names())
                assert "generations" not in tables_after_downgrade
                assert "candidates" not in tables_after_downgrade
                assert "generation_candidates" not in tables_after_downgrade
                assert "property_predictions" not in tables_after_downgrade
                assert "structure_predictions" not in tables_after_downgrade
                assert "structural_evaluations" not in tables_after_downgrade

                # 3. Re-upgrade back to head
                command.upgrade(cfg, "head")
                inspector = inspect(engine)
                tables_reupgraded = set(inspector.get_table_names())
                assert "generations" in tables_reupgraded
                assert "candidates" in tables_reupgraded
                assert "generation_candidates" in tables_reupgraded
                assert "property_predictions" in tables_reupgraded
                assert "structure_predictions" in tables_reupgraded
                assert "structural_evaluations" in tables_reupgraded
            finally:
                engine.dispose()
        finally:
            if orig_env_url is not None:
                os.environ["IPDP_DATABASE_URL"] = orig_env_url
            else:
                os.environ.pop("IPDP_DATABASE_URL", None)
