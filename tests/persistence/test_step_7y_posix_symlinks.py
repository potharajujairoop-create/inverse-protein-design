"""
Linux-Native POSIX Symlink Security Regression Tests (Milestone 1C-E5R / Step 7Y).

Verifies POSIX symbolic link containment and exact artifact persistence invariants in:
    backend/services/evaluation_service.py

Test Scenarios:
- Test A (test_a_symlink_escapes_prediction_root):
    Symlink escapes prediction root -> Level B containment rejects; 1 failed evaluation row
    persisted with associated prediction ID, NULL artifact bytes, and NULL artifact SHA-256.
- Test B (test_b_symlink_points_into_another_generation):
    Symlink points into another generation directory -> Level B containment rejects; 1 failed
    evaluation row persisted with associated prediction ID, NULL artifact bytes, and NULL artifact SHA-256.
- Test C (test_c_symlink_chain_escapes_generation_directory):
    Symlink chain resolves outside generation directory -> Level B containment rejects; 1 failed
    evaluation row persisted with associated prediction ID, NULL artifact bytes, and NULL artifact SHA-256.
- Test D (test_d_symlink_points_to_valid_file_within_same_generation):
    Symlink points to a valid file within the same generation -> Evaluated; 1 row persisted with exact bytes and digest.
- Test E (test_e_ordinary_regular_file_control):
    Ordinary regular-file control -> Evaluated; 1 row persisted with exact bytes and digest.

Execution Policy:
    Tests A-D require native POSIX symlinks and are skipped on non-POSIX operating systems (Windows/NT).
    Test E is an ordinary regular-file control and executes across all platforms.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import uuid

import pytest
from sqlalchemy import select

from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from tests.persistence.test_structural_evaluation_service_persistence import (  # noqa: F401
    db_session_factory,
    make_test_pdb,
    test_setup,
)

_posix_only = pytest.mark.skipif(
    os.name != "posix",
    reason="POSIX symlink security tests require a native POSIX operating system",
)


def _restrict_to_candidate_1(test_setup: dict) -> None:
    """Restricts the in-memory generation response to candidate 1 only."""
    gen_service = test_setup["gen_service"]
    gen_id = test_setup["gen_id"]
    gen_resp = gen_service._generation_results[gen_id]
    gen_resp.candidates = [gen_resp.candidates[0]]
    gen_resp.total_candidates_generated = 1
    gen_resp.unique_candidates_count = 1


@_posix_only
def test_a_symlink_escapes_prediction_root(test_setup, tmp_path):
    """Test A: Symlink escapes prediction root (fails Level B containment; 1 failed evaluation row persisted with NULL artifact payload)."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    cand1_pdb = test_setup["cand1_pdb"]
    db_factory = test_setup["db_session_factory"]

    # 1. Create a valid PDB file outside pred_dir
    outside_dir = tmp_path / f"outside_root_{uuid.uuid4().hex[:6]}"
    outside_dir.mkdir(parents=True, exist_ok=True)
    outside_pdb = outside_dir / "external.pdb"
    outside_pdb.write_text(make_test_pdb(test_setup["seq1"]))

    # 2. Replace candidate 1's PDB file with a symbolic link pointing to that external file
    cand1_pdb.unlink()
    cand1_pdb.symlink_to(outside_pdb)
    assert cand1_pdb.is_symlink()

    # Restrict to candidate 1
    _restrict_to_candidate_1(test_setup)

    # 3. Run structural evaluation
    resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    # 4. Verify the candidate is rejected in the service response
    assert resp.status == "failed"
    assert resp.failed_candidates == 1
    assert resp.evaluated_candidates == 0
    assert len(resp.items) == 1
    item = resp.items[0]
    assert item.candidate_id == test_setup["pub_id1"]
    assert item.status == "failed"
    assert "outside permitted generation prediction directory" in (item.error_message or "")

    # 5. Verify direct database persistence: exactly 1 failed evaluation row
    with db_factory() as session:
        rows = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(rows) == 1
        eval_row = rows[0]

        # Invariant checks for failed evaluation persistence
        assert eval_row.evaluation_status == "failed"
        assert eval_row.prediction_id == test_setup["pred_id1"]
        assert eval_row.candidate_id == test_setup["can_id1"]
        assert eval_row.artifact_bytes is None
        assert eval_row.artifact_sha256 is None
        assert eval_row.ca_rmsd_angstrom is None
        assert eval_row.fixed_alignment_tm_score is None
        assert eval_row.error_message is not None
        assert "outside permitted generation prediction directory" in eval_row.error_message


@_posix_only
def test_b_symlink_points_into_another_generation(test_setup):
    """Test B: Symlink points into another generation (fails containment; 1 failed evaluation row persisted with NULL artifact payload)."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    pred_dir = test_setup["pred_dir"]
    cand1_pdb = test_setup["cand1_pdb"]
    db_factory = test_setup["db_session_factory"]

    # 1. Create another generation directory inside pred_dir
    other_gen_id = f"gen_foreign_{uuid.uuid4().hex[:8]}"
    other_gen_dir = pred_dir / other_gen_id
    other_gen_dir.mkdir(parents=True, exist_ok=True)

    # 2. Place a valid PDB file inside that directory
    other_pdb = other_gen_dir / f"{test_setup['pub_id1']}.pdb"
    other_pdb.write_text(make_test_pdb(test_setup["seq1"]))

    # 3. Replace candidate 1's PDB file with a symlink to the other generation's file
    cand1_pdb.unlink()
    cand1_pdb.symlink_to(other_pdb)
    assert cand1_pdb.is_symlink()

    # Restrict to candidate 1
    _restrict_to_candidate_1(test_setup)

    # 4. Run evaluation
    resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    # 5. Verify rejection in the service response
    assert resp.status == "failed"
    assert resp.failed_candidates == 1
    assert resp.evaluated_candidates == 0
    assert len(resp.items) == 1
    item = resp.items[0]
    assert item.candidate_id == test_setup["pub_id1"]
    assert item.status == "failed"
    assert "outside permitted generation prediction directory" in (item.error_message or "")

    # 6. Verify direct database persistence: exactly 1 failed evaluation row
    with db_factory() as session:
        rows = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(rows) == 1
        eval_row = rows[0]

        # Invariant checks for failed evaluation persistence
        assert eval_row.evaluation_status == "failed"
        assert eval_row.prediction_id == test_setup["pred_id1"]
        assert eval_row.candidate_id == test_setup["can_id1"]
        assert eval_row.artifact_bytes is None
        assert eval_row.artifact_sha256 is None
        assert eval_row.ca_rmsd_angstrom is None
        assert eval_row.fixed_alignment_tm_score is None
        assert eval_row.error_message is not None
        assert "outside permitted generation prediction directory" in eval_row.error_message


@_posix_only
def test_c_symlink_chain_escapes_generation_directory(test_setup, tmp_path):
    """Test C: Symlink chain escapes generation directory (resolves outside; 1 failed evaluation row persisted with NULL artifact payload)."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    cand1_pdb = test_setup["cand1_pdb"]
    db_factory = test_setup["db_session_factory"]

    # 1. Create an external valid PDB file outside the candidate generation directory
    outside_dir = tmp_path / f"outside_chain_{uuid.uuid4().hex[:6]}"
    outside_dir.mkdir(parents=True, exist_ok=True)
    external_target = outside_dir / "external_final.pdb"
    external_target.write_text(make_test_pdb(test_setup["seq1"]))

    # 2. Create an intermediate symlink inside the candidate generation directory pointing to that external file
    intermediate_link = cand1_pdb.parent / f"intermediate_{uuid.uuid4().hex[:6]}.link"
    intermediate_link.symlink_to(external_target)
    assert intermediate_link.is_symlink()

    # 3. Replace candidate 1's PDB file with another symlink pointing to the intermediate symlink
    cand1_pdb.unlink()
    cand1_pdb.symlink_to(intermediate_link)
    assert cand1_pdb.is_symlink()

    # Restrict to candidate 1
    _restrict_to_candidate_1(test_setup)

    # 4. Run evaluation
    resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    # 5. Verify the resolved chain is rejected in the service response
    assert resp.status == "failed"
    assert resp.failed_candidates == 1
    assert resp.evaluated_candidates == 0
    assert len(resp.items) == 1
    item = resp.items[0]
    assert item.candidate_id == test_setup["pub_id1"]
    assert item.status == "failed"
    assert "outside permitted generation prediction directory" in (item.error_message or "")

    # 6. Verify direct database persistence: exactly 1 failed evaluation row
    with db_factory() as session:
        rows = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(rows) == 1
        eval_row = rows[0]

        # Invariant checks for failed evaluation persistence
        assert eval_row.evaluation_status == "failed"
        assert eval_row.prediction_id == test_setup["pred_id1"]
        assert eval_row.candidate_id == test_setup["can_id1"]
        assert eval_row.artifact_bytes is None
        assert eval_row.artifact_sha256 is None
        assert eval_row.ca_rmsd_angstrom is None
        assert eval_row.fixed_alignment_tm_score is None
        assert eval_row.error_message is not None
        assert "outside permitted generation prediction directory" in eval_row.error_message


@_posix_only
def test_d_symlink_points_to_valid_file_within_same_generation(test_setup):
    """Test D: Symlink points to a valid file within the same generation (succeeds; 1 evaluation row, exact bytes and SHA-256 persisted)."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    cand1_pdb = test_setup["cand1_pdb"]
    db_factory = test_setup["db_session_factory"]

    # 1. Preserve candidate 1's exact original PDB bytes
    orig_bytes = cand1_pdb.read_bytes()
    orig_sha256 = hashlib.sha256(orig_bytes).hexdigest()

    # 2. Move or copy those bytes into a different regular file within the same generation directory
    internal_target = cand1_pdb.parent / f"internal_valid_{uuid.uuid4().hex[:6]}.pdb"
    internal_target.write_bytes(orig_bytes)

    # 3. Replace candidate 1's canonical PDB path with a symlink to that file
    cand1_pdb.unlink()
    cand1_pdb.symlink_to(internal_target)
    assert cand1_pdb.is_symlink()

    # 4. Keep the database prediction path and SHA-256 consistent with the resolved artifact
    # Note: cand1_pdb path (f"{gen_id}/{pub_id1}.pdb") is preserved as symlink pointing to internal_target.
    # The database structure prediction record sp1 already references f"{gen_id}/{pub_id1}.pdb" and orig_sha256.

    # Restrict to candidate 1
    _restrict_to_candidate_1(test_setup)

    # 5. Run evaluation
    resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    # 6. Verify successful evaluation
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1
    assert resp.failed_candidates == 0
    assert len(resp.items) == 1
    assert resp.items[0].status == "evaluated"

    # 7. Verify exactly one evaluated row
    with db_factory() as session:
        rows = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(rows) == 1
        eval_row = rows[0]

        # 8. Verify the associated prediction ID is correct
        assert eval_row.prediction_id == test_setup["pred_id1"]
        assert eval_row.candidate_id == test_setup["can_id1"]
        assert eval_row.evaluation_status == "evaluated"

        # 9. Verify persisted artifact_bytes exactly equal the original PDB bytes
        assert eval_row.artifact_bytes == orig_bytes

        # 10. Verify persisted artifact_sha256 equals hashlib.sha256(original_bytes).hexdigest()
        assert eval_row.artifact_sha256 == orig_sha256


def test_e_ordinary_regular_file_control(test_setup):
    """Test E: Ordinary regular-file control (succeeds; 1 evaluation row, exact bytes and SHA-256 persisted)."""
    eval_service = test_setup["eval_service"]
    gen_id = test_setup["gen_id"]
    cand1_pdb = test_setup["cand1_pdb"]
    db_factory = test_setup["db_session_factory"]

    # 1. Use candidate 1's original regular PDB file without a symlink
    assert not cand1_pdb.is_symlink()
    orig_bytes = cand1_pdb.read_bytes()
    orig_sha256 = hashlib.sha256(orig_bytes).hexdigest()

    # Restrict to candidate 1
    _restrict_to_candidate_1(test_setup)

    # 2. Run evaluation
    resp = eval_service.evaluate_generation_candidate_structures(generation_id=gen_id, allow_mock=False)

    # 3. Verify successful evaluation
    assert resp.status == "completed"
    assert resp.evaluated_candidates == 1
    assert resp.failed_candidates == 0
    assert len(resp.items) == 1
    assert resp.items[0].status == "evaluated"

    # 4. Verify exactly one evaluated row
    with db_factory() as session:
        rows = session.scalars(select(StructuralEvaluationModel)).all()
        assert len(rows) == 1
        eval_row = rows[0]

        # 5. Verify exact artifact bytes and SHA-256 persistence
        assert eval_row.prediction_id == test_setup["pred_id1"]
        assert eval_row.candidate_id == test_setup["can_id1"]
        assert eval_row.evaluation_status == "evaluated"
        assert eval_row.artifact_bytes == orig_bytes
        assert eval_row.artifact_sha256 == orig_sha256
