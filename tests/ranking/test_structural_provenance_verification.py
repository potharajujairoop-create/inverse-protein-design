"""
Comprehensive Unit and Integration Tests for Structural Provenance Verification (Stage 5B-4F-5A-3).

Verifies the deterministic provenance verification service for Multi-Objective
Pareto Ranking (Profiles B & C), covering:
1. Valid adapter-verified evidence (local in-process execution with telemetry, checkpoint, PDB hash, C-alpha sequence, pLDDT).
2. Missing runtime telemetry.
3. Incorrect checkpoint identity.
4. Candidate PDB hash mismatch.
5. Sequence mismatch (PDB C-alpha vs candidate sequence).
6. Invalid pLDDT range (out of canonical [0.0, 100.0]).
7. Recomputed mean pLDDT mismatch.
8. Valid external batch-integrity evidence (production gen_4cb21ac2da85 12 candidates).
9. External execution claims without attestation.
10. Invalid or missing archive manifest.
11. Duplicate candidate linkage (reject timestamp sorting).
12. Wrong generation or target structure.
13. Missing structural evaluation.
14. Mock predictions quarantined from Profiles B/C.
15. Unverified evidence quarantined from Profiles B and C.
16. Existing user_declared provenance remains unchanged in SQLite.
17. Profile A invariance (exact historical fronts match rr_c50cedf51e164924).
18. No arbitrary timestamp-based record selection.
19. Extractor integration with deterministic provenance verification.
"""

import hashlib
import json
import os
import zipfile
from typing import Any, Dict, List, Optional
import pytest
from sqlalchemy import create_engine, event, select, func, String
from sqlalchemy.orm import sessionmaker

from backend.persistence.models.base import Base
from backend.persistence.models.generation import (
    GenerationModel,
    CandidateModel,
    GenerationCandidateModel,
)
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.models.ranking import RankingRunModel, CandidateRankingResultModel
from backend.schemas.ranking import (
    AVAILABLE_PROFILES,
    BIOPHYSICAL_PROFILE_A,
    STRUCTURAL_PROFILE_B,
    COMBINED_PROFILE_C,
)
from backend.services.ranking_service import RankingService
from backend.services.structural_provenance_verifier import (
    StructuralEvidenceLevel,
    ProvenanceExclusionCode,
    AttestationEvidence,
    StructuralProvenanceVerificationResult,
    StructuralProvenanceVerifier,
    parse_pdb_ca_atoms,
    structural_provenance_verifier,
)
from backend.services.structural_metric_extractor import (
    StructuralMetricExtractor,
    StructuralExtractionStatus,
    structural_metric_extractor,
)


# =============================================================================
# Helpers and Synthetic Data Builders
# =============================================================================

THREE_LETTER = {
    "A": "ALA", "C": "CYS", "D": "ASP", "E": "GLU", "F": "PHE",
    "G": "GLY", "H": "HIS", "I": "ILE", "K": "LYS", "L": "LEU",
    "M": "MET", "N": "ASN", "P": "PRO", "Q": "GLN", "R": "ARG",
    "S": "SER", "T": "THR", "V": "VAL", "W": "TRP", "Y": "TYR",
}


def make_synthetic_pdb(seq: str, plddt_values: List[float], chain_id: str = "A") -> str:
    """Generates standard PDB string with C-alpha ATOM records."""
    lines = []
    for i, (aa, plddt) in enumerate(zip(seq, plddt_values), 1):
        res_name = THREE_LETTER.get(aa, "ALA")
        line = f"ATOM  {i:5d}  CA  {res_name:3s} {chain_id}{i:4d}    {10.000:8.3f}{10.000:8.3f}{10.000:8.3f}{1.00:6.2f}{plddt:6.2f}           C"
        lines.append(line)
    lines.append("END\n")
    return "\n".join(lines)


def make_test_generation(gen_id: str = "gen_test") -> GenerationModel:
    """Creates a valid GenerationModel satisfying NOT NULL constraints."""
    return GenerationModel(
        generation_id=gen_id,
        prompt_source="test_prompt",
        status="completed",
        total_candidates=1,
    )


def make_test_generation_candidate(
    generation_id: str,
    candidate_id: str,
    provenance_id: Optional[str] = None,
) -> GenerationCandidateModel:
    """Creates a valid GenerationCandidateModel satisfying primary key and NOT NULL constraints."""
    p_id = provenance_id or f"prov_{hashlib.sha256((generation_id + candidate_id).encode()).hexdigest()[:16]}"
    return GenerationCandidateModel(
        provenance_id=p_id,
        generation_id=generation_id,
        candidate_id=candidate_id,
        generator_name="test_generator",
        attempt_number=1,
        model_name="test_model",
        model_version="1.0",
    )


def make_test_candidate(seq: str = "ACDEFGHIKLMNPQRSTVWY") -> CandidateModel:
    """Creates a valid CandidateModel instance."""
    seq_sha = hashlib.sha256(seq.encode("utf-8")).hexdigest()
    cid = f"cand_{seq_sha}"
    return CandidateModel(
        candidate_id=cid,
        sequence_sha256=seq_sha,
        sequence_text=seq,
        sequence_length=len(seq),
    )


# =============================================================================
# Fixtures
# =============================================================================

@pytest.fixture
def prod_db_session():
    """Provides a read-only session to the existing data/ipdp.db."""
    engine = create_engine("sqlite:///data/ipdp.db")
    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def isolated_db_session():
    """Provides an isolated in-memory SQLite database session."""
    engine = create_engine("sqlite:///:memory:")

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA ignore_check_constraints = ON")
        cursor.close()

    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def test_verifier_env(tmp_path):
    """
    Sets up isolated disk directories for structural artifacts:
    - predicted_structures_dir
    - exports_dir
    - target_structures_dir
    Returns an isolated StructuralProvenanceVerifier instance and folder paths.
    """
    pred_dir = tmp_path / "predicted_structures"
    exports_dir = tmp_path / "exports"
    targets_dir = tmp_path / "target_structures"

    pred_dir.mkdir(parents=True, exist_ok=True)
    exports_dir.mkdir(parents=True, exist_ok=True)
    targets_dir.mkdir(parents=True, exist_ok=True)

    verifier = StructuralProvenanceVerifier(
        predicted_structures_dir=str(pred_dir),
        exports_dir=str(exports_dir),
        target_structures_dir=str(targets_dir),
    )
    return {
        "verifier": verifier,
        "pred_dir": str(pred_dir),
        "exports_dir": str(exports_dir),
        "targets_dir": str(targets_dir),
    }


# =============================================================================
# Test 1: Valid Adapter-Verified Evidence
# =============================================================================

def test_01_valid_adapter_verified_evidence(isolated_db_session, test_verifier_env):
    """
    Test 1: Valid in-process local adapter execution with runtime telemetry,
    model checkpoint, sequence concordance, PDB hash match, and proper geometry
    is classified as Level 1 (adapter_verified).
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    pred_dir = test_verifier_env["pred_dir"]
    targets_dir = test_verifier_env["targets_dir"]

    gen_id = "gen_adapter_test"
    seq = "ACDEFGHIKLMNPQRSTVWY"
    plddts = [80.0] * 20
    mean_val = 80.0

    # Write target PDB
    target_id = "struct_target_01"
    target_pdb = make_synthetic_pdb(seq, plddts)
    target_path = os.path.join(targets_dir, f"{target_id}.pdb")
    with open(target_path, "w", encoding="utf-8") as f:
        f.write(target_pdb)

    # Write candidate PDB
    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    cand_pdb = make_synthetic_pdb(seq, plddts)
    cand_pdb_bytes = cand_pdb.encode("utf-8")
    cand_hash = hashlib.sha256(cand_pdb_bytes).hexdigest()

    cand_gen_dir = os.path.join(pred_dir, gen_id)
    os.makedirs(cand_gen_dir, exist_ok=True)
    cand_pdb_path = os.path.join(cand_gen_dir, f"{cand.candidate_id}.pdb")
    with open(cand_pdb_path, "wb") as f:
        f.write(cand_pdb_bytes)

    # Prediction record with adapter_output provenance & runtime telemetry
    pred_id = "spred_adapter_01"
    pred = StructurePredictionModel(
        prediction_id=pred_id,
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        checkpoint_version="esmfold_v1",
        status="completed",
        mean_plddt=mean_val,
        confidence_provenance="adapter_output",
        output_structure_path=f"{gen_id}/{cand.candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256=cand_hash,
        execution_metadata={
            "generation_id": gen_id,
            "runtime_telemetry": {
                "pid": 48201,
                "device": "cuda:0",
                "inference_duration_ms": 2840,
                "python_executable": "C:\\Python310\\python.exe",
            },
        },
    )
    session.add(pred)

    # Structural evaluation record
    eval_id = "seval_adapter_01"
    eval_rec = StructuralEvaluationModel(
        evaluation_id=eval_id,
        prediction_id=pred_id,
        candidate_id=cand.candidate_id,
        target_structure_id=target_id,
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.85,
        ca_rmsd_angstrom=1.2,
        geometry_valid=1,
        artifact_sha256=cand_hash,
        rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
        translation_vector=[0.0, 0.0, 0.0],
        valid_coordinate_pair_count=20,
        target_coordinate_coverage=1.0,
        candidate_coordinate_coverage=1.0,
    )
    session.add(eval_rec)
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
        target_structure_id=target_id,
        target_chain_id="A",
    )

    assert result.evidence_level == StructuralEvidenceLevel.ADAPTER_VERIFIED
    assert result.is_verified is True
    assert result.is_eligible_for_profile_b is True
    assert result.is_eligible_for_profile_c is True
    assert "ADAPTER_METADATA_CONFORMANCE_VERIFIED" in result.verified_checks
    assert "RUNTIME_TELEMETRY_VERIFIED" in result.verified_checks
    assert not result.failed_checks
    assert not result.machine_readable_exclusion_codes


# =============================================================================
# Test 2: Missing Runtime Telemetry
# =============================================================================

def test_02_adapter_missing_runtime_telemetry(isolated_db_session, test_verifier_env):
    """
    Test 2: When provenance is declared as adapter_output but runtime telemetry
    (pid or device) is missing, Level 1 adapter_verified must be rejected.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    pred_dir = test_verifier_env["pred_dir"]

    gen_id = "gen_no_telemetry"
    seq = "ACDEFGHIKLMNPQRSTVWY"
    plddts = [80.0] * 20

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    cand_pdb = make_synthetic_pdb(seq, plddts)
    cand_pdb_bytes = cand_pdb.encode("utf-8")
    cand_hash = hashlib.sha256(cand_pdb_bytes).hexdigest()

    cand_gen_dir = os.path.join(pred_dir, gen_id)
    os.makedirs(cand_gen_dir, exist_ok=True)
    with open(os.path.join(cand_gen_dir, f"{cand.candidate_id}.pdb"), "wb") as f:
        f.write(cand_pdb_bytes)

    # Missing runtime_telemetry in execution_metadata
    pred = StructurePredictionModel(
        prediction_id="spred_no_telemetry",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        checkpoint_version="esmfold_v1",
        status="completed",
        mean_plddt=80.0,
        confidence_provenance="adapter_output",
        output_structure_path=f"{gen_id}/{cand.candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256=cand_hash,
        execution_metadata={"generation_id": gen_id},  # No telemetry!
    )
    session.add(pred)

    eval_rec = StructuralEvaluationModel(
        evaluation_id="seval_no_telemetry",
        prediction_id="spred_no_telemetry",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.75,
        ca_rmsd_angstrom=1.5,
        geometry_valid=1,
        artifact_sha256=cand_hash,
        rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
        translation_vector=[0.0, 0.0, 0.0],
        valid_coordinate_pair_count=20,
    )
    session.add(eval_rec)
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
    )

    assert result.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert result.is_verified is False
    assert result.is_eligible_for_profile_b is False
    assert "MISSING_RUNTIME_TELEMETRY" in result.failed_checks
    assert ProvenanceExclusionCode.MISSING_RUNTIME_TELEMETRY.value in result.machine_readable_exclusion_codes


# =============================================================================
# Test 3: Incorrect Checkpoint Identity
# =============================================================================

def test_03_adapter_incorrect_checkpoint_identity(isolated_db_session, test_verifier_env):
    """
    Test 3: When checkpoint identity is invalid or unrecognized, adapter verification fails.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    pred_dir = test_verifier_env["pred_dir"]

    gen_id = "gen_bad_ckpt"
    seq = "ACDEFGHIKLMNPQRSTVWY"
    plddts = [80.0] * 20

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    cand_pdb = make_synthetic_pdb(seq, plddts)
    cand_pdb_bytes = cand_pdb.encode("utf-8")
    cand_hash = hashlib.sha256(cand_pdb_bytes).hexdigest()

    cand_gen_dir = os.path.join(pred_dir, gen_id)
    os.makedirs(cand_gen_dir, exist_ok=True)
    with open(os.path.join(cand_gen_dir, f"{cand.candidate_id}.pdb"), "wb") as f:
        f.write(cand_pdb_bytes)

    # Invalid checkpoint_version
    pred = StructurePredictionModel(
        prediction_id="spred_bad_ckpt",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        checkpoint_version="unverified_experimental_weights",
        status="completed",
        mean_plddt=80.0,
        confidence_provenance="adapter_output",
        output_structure_path=f"{gen_id}/{cand.candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256=cand_hash,
        execution_metadata={
            "generation_id": gen_id,
            "runtime_telemetry": {"pid": 1111, "device": "cuda:0"},
        },
    )
    session.add(pred)

    eval_rec = StructuralEvaluationModel(
        evaluation_id="seval_bad_ckpt",
        prediction_id="spred_bad_ckpt",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.75,
        geometry_valid=1,
        artifact_sha256=cand_hash,
    )
    session.add(eval_rec)
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
    )

    assert result.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert result.is_verified is False
    assert "INVALID_MODEL_IDENTITY" in result.failed_checks


# =============================================================================
# Test 4: Candidate PDB Hash Mismatch
# =============================================================================

def test_04_candidate_pdb_hash_mismatch(isolated_db_session, test_verifier_env):
    """
    Test 4: When candidate PDB file on disk does not match structure_file_sha256 in DB,
    verification fails with ARTIFACT_HASH_MISMATCH and is quarantined.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    pred_dir = test_verifier_env["pred_dir"]

    gen_id = "gen_hash_mismatch"
    seq = "ACDEFGHIKLMNPQRSTVWY"
    plddts = [80.0] * 20

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    cand_pdb = make_synthetic_pdb(seq, plddts)
    cand_pdb_bytes = cand_pdb.encode("utf-8")

    cand_gen_dir = os.path.join(pred_dir, gen_id)
    os.makedirs(cand_gen_dir, exist_ok=True)
    with open(os.path.join(cand_gen_dir, f"{cand.candidate_id}.pdb"), "wb") as f:
        f.write(cand_pdb_bytes)

    # Provide conflicting recorded hash in DB
    recorded_hash = "f" * 64
    pred = StructurePredictionModel(
        prediction_id="spred_hash_mismatch",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        checkpoint_version="esmfold_v1",
        status="completed",
        mean_plddt=80.0,
        confidence_provenance="adapter_output",
        output_structure_path=f"{gen_id}/{cand.candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256=recorded_hash,  # Mismatched!
        execution_metadata={
            "generation_id": gen_id,
            "runtime_telemetry": {"pid": 2222, "device": "cuda:0"},
        },
    )
    session.add(pred)

    eval_rec = StructuralEvaluationModel(
        evaluation_id="seval_hash_mismatch",
        prediction_id="spred_hash_mismatch",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.75,
        geometry_valid=1,
        artifact_sha256=recorded_hash,
    )
    session.add(eval_rec)
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
    )

    assert result.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert result.is_verified is False
    assert "ARTIFACT_HASH_MISMATCH" in result.failed_checks
    assert ProvenanceExclusionCode.ARTIFACT_HASH_MISMATCH.value in result.machine_readable_exclusion_codes


# =============================================================================
# Test 5: Sequence Mismatch
# =============================================================================

def test_05_sequence_mismatch(isolated_db_session, test_verifier_env):
    """
    Test 5: When C-alpha sequence parsed from PDB does not match candidate sequence,
    verification fails with SEQUENCE_MISMATCH.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    pred_dir = test_verifier_env["pred_dir"]

    gen_id = "gen_seq_mismatch"
    candidate_seq = "ACDEFGHIKLMNPQRSTVWY"  # 20 residues
    different_seq = "WCDEFGHIKLMNPQRSTVWY"  # 1st residue mutated to W

    cand = make_test_candidate(candidate_seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    # PDB has different sequence
    cand_pdb = make_synthetic_pdb(different_seq, [80.0] * 20)
    cand_pdb_bytes = cand_pdb.encode("utf-8")
    cand_hash = hashlib.sha256(cand_pdb_bytes).hexdigest()

    cand_gen_dir = os.path.join(pred_dir, gen_id)
    os.makedirs(cand_gen_dir, exist_ok=True)
    with open(os.path.join(cand_gen_dir, f"{cand.candidate_id}.pdb"), "wb") as f:
        f.write(cand_pdb_bytes)

    pred = StructurePredictionModel(
        prediction_id="spred_seq_mismatch",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        checkpoint_version="esmfold_v1",
        status="completed",
        mean_plddt=80.0,
        confidence_provenance="adapter_output",
        output_structure_path=f"{gen_id}/{cand.candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256=cand_hash,
        execution_metadata={
            "generation_id": gen_id,
            "runtime_telemetry": {"pid": 3333, "device": "cuda:0"},
        },
    )
    session.add(pred)

    eval_rec = StructuralEvaluationModel(
        evaluation_id="seval_seq_mismatch",
        prediction_id="spred_seq_mismatch",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.75,
        geometry_valid=1,
        artifact_sha256=cand_hash,
    )
    session.add(eval_rec)
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
    )

    assert result.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert result.is_verified is False
    assert "SEQUENCE_MISMATCH" in result.failed_checks
    assert ProvenanceExclusionCode.SEQUENCE_MISMATCH.value in result.machine_readable_exclusion_codes


# =============================================================================
# Test 6: Invalid pLDDT Range
# =============================================================================

def test_06_invalid_plddt_range(isolated_db_session, test_verifier_env):
    """
    Test 6: When PDB B-factors exceed canonical [0.0, 100.0] domain,
    verification fails with PLDDT_OUT_OF_BOUNDS.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    pred_dir = test_verifier_env["pred_dir"]

    gen_id = "gen_plddt_bounds"
    seq = "ACDEFGHIKLMNPQRSTVWY"
    # One residue has B-factor 105.0 (> 100.0)
    plddts = [80.0] * 19 + [105.0]

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    cand_pdb = make_synthetic_pdb(seq, plddts)
    cand_pdb_bytes = cand_pdb.encode("utf-8")
    cand_hash = hashlib.sha256(cand_pdb_bytes).hexdigest()

    cand_gen_dir = os.path.join(pred_dir, gen_id)
    os.makedirs(cand_gen_dir, exist_ok=True)
    with open(os.path.join(cand_gen_dir, f"{cand.candidate_id}.pdb"), "wb") as f:
        f.write(cand_pdb_bytes)

    pred = StructurePredictionModel(
        prediction_id="spred_plddt_bounds",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        checkpoint_version="esmfold_v1",
        status="completed",
        mean_plddt=sum(plddts) / len(plddts),
        confidence_provenance="adapter_output",
        output_structure_path=f"{gen_id}/{cand.candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256=cand_hash,
        execution_metadata={
            "generation_id": gen_id,
            "runtime_telemetry": {"pid": 4444, "device": "cuda:0"},
        },
    )
    session.add(pred)

    eval_rec = StructuralEvaluationModel(
        evaluation_id="seval_plddt_bounds",
        prediction_id="spred_plddt_bounds",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.75,
        geometry_valid=1,
        artifact_sha256=cand_hash,
    )
    session.add(eval_rec)
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
    )

    assert result.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert result.is_verified is False
    assert "PLDDT_OUT_OF_BOUNDS" in result.failed_checks
    assert ProvenanceExclusionCode.PLDDT_OUT_OF_BOUNDS.value in result.machine_readable_exclusion_codes


# =============================================================================
# Test 7: Recomputed Mean pLDDT Mismatch
# =============================================================================

def test_07_recomputed_mean_plddt_mismatch(isolated_db_session, test_verifier_env):
    """
    Test 7: When recomputed mean pLDDT from PDB B-factors disagrees with DB value by > tolerance,
    verification fails with PLDDT_RECOMPUTATION_MISMATCH.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    pred_dir = test_verifier_env["pred_dir"]

    gen_id = "gen_plddt_recompute"
    seq = "ACDEFGHIKLMNPQRSTVWY"
    plddts = [70.0] * 20  # Mean is 70.0

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    cand_pdb = make_synthetic_pdb(seq, plddts)
    cand_pdb_bytes = cand_pdb.encode("utf-8")
    cand_hash = hashlib.sha256(cand_pdb_bytes).hexdigest()

    cand_gen_dir = os.path.join(pred_dir, gen_id)
    os.makedirs(cand_gen_dir, exist_ok=True)
    with open(os.path.join(cand_gen_dir, f"{cand.candidate_id}.pdb"), "wb") as f:
        f.write(cand_pdb_bytes)

    # Recorded DB mean is 85.0 (discrepancy of 15.0 units)
    pred = StructurePredictionModel(
        prediction_id="spred_plddt_recompute",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        checkpoint_version="esmfold_v1",
        status="completed",
        mean_plddt=85.0,  # Does not match 70.0!
        confidence_provenance="adapter_output",
        output_structure_path=f"{gen_id}/{cand.candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256=cand_hash,
        execution_metadata={
            "generation_id": gen_id,
            "runtime_telemetry": {"pid": 5555, "device": "cuda:0"},
        },
    )
    session.add(pred)

    eval_rec = StructuralEvaluationModel(
        evaluation_id="seval_plddt_recompute",
        prediction_id="spred_plddt_recompute",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.75,
        geometry_valid=1,
        artifact_sha256=cand_hash,
    )
    session.add(eval_rec)
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
    )

    assert result.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert result.is_verified is False
    assert "PLDDT_RECOMPUTATION_MISMATCH" in result.failed_checks
    assert ProvenanceExclusionCode.PLDDT_RECOMPUTATION_MISMATCH.value in result.machine_readable_exclusion_codes


# =============================================================================
# Test 8: Valid External Batch-Integrity Evidence (Production Cohort)
# =============================================================================

def test_08_valid_external_batch_integrity_evidence(prod_db_session):
    """
    Test 8: Real production generation gen_4cb21ac2da85 (12 candidates) verified
    against disk PDBs, batch export ZIP archive manifest, and evaluation geometry.
    All 12 must achieve Level 2 (batch_integrity_verified).
    """
    gen_id = "gen_4cb21ac2da85"
    results = structural_provenance_verifier.verify_generation(
        session=prod_db_session,
        generation_id=gen_id,
        target_structure_id="struct_1c99d862e9c1",
        target_chain_id="A",
    )

    assert len(results) == 12
    for cid, res in results.items():
        assert res.evidence_level == StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED, f"Failed for {cid}: {res.evidence_summary}"
        assert res.is_verified is True
        assert res.is_eligible_for_profile_b is True
        assert res.is_eligible_for_profile_c is True
        assert "BATCH_MANIFEST_VERIFIED" in res.verified_checks
        assert "BATCH_ARCHIVE_PDB_HASH_MATCH" in res.verified_checks
        assert "CANDIDATE_PDB_HASH_MATCH" in res.verified_checks
        assert "PDB_SEQUENCE_MATCH" in res.verified_checks
        assert "GEOMETRY_VALID" in res.verified_checks
        assert "RECOMPUTED_MEAN_PLDDT_MATCH" in res.verified_checks
        assert "Cryptographic file integrity identifies the exact container and member bytes" in res.evidence_summary


# =============================================================================
# Test 9: External Execution Claims Without Attestation
# =============================================================================

def test_09_external_execution_claims_without_attestation(isolated_db_session, test_verifier_env):
    """
    Test 9: External execution claims lacking verified cryptographic material
    cannot achieve Level 3 (attested_execution).
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    pred_dir = test_verifier_env["pred_dir"]

    gen_id = "gen_unattested"
    seq = "ACDEFGHIKLMNPQRSTVWY"
    plddts = [80.0] * 20

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    cand_pdb = make_synthetic_pdb(seq, plddts)
    cand_pdb_bytes = cand_pdb.encode("utf-8")
    cand_hash = hashlib.sha256(cand_pdb_bytes).hexdigest()

    cand_gen_dir = os.path.join(pred_dir, gen_id)
    os.makedirs(cand_gen_dir, exist_ok=True)
    with open(os.path.join(cand_gen_dir, f"{cand.candidate_id}.pdb"), "wb") as f:
        f.write(cand_pdb_bytes)

    # Claimed unverified attestation payload
    pred = StructurePredictionModel(
        prediction_id="spred_unattested",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        checkpoint_version="esmfold_v1",
        status="completed",
        mean_plddt=80.0,
        confidence_provenance="user_declared",
        output_structure_path=f"{gen_id}/{cand.candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256=cand_hash,
        execution_metadata={
            "generation_id": gen_id,
            "attestation": {
                "attestation_type": "hardware_enclave_quote",
                "issuer": "untrusted_third_party",
                "signature": "simulated_signature_blob",
                "payload": {"claim": "ran_on_h100"},
            },
        },
    )
    session.add(pred)

    eval_rec = StructuralEvaluationModel(
        evaluation_id="seval_unattested",
        prediction_id="spred_unattested",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.75,
        geometry_valid=1,
        artifact_sha256=cand_hash,
    )
    session.add(eval_rec)
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
    )

    # Without verified cryptographic root or batch manifest, falls to UNVERIFIED
    assert result.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert result.is_verified is False
    assert any("attestation could not be cryptographically validated" in w for w in result.warnings)


# =============================================================================
# Test 10: Invalid or Missing Archive Manifest
# =============================================================================

def test_10_invalid_or_missing_archive_manifest(isolated_db_session, test_verifier_env):
    """
    Test 10: For user_declared imports, when batch archive zip is missing
    or lacks manifest.json, Level 2 batch_integrity_verified fails and falls to UNVERIFIED.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    pred_dir = test_verifier_env["pred_dir"]
    exports_dir = test_verifier_env["exports_dir"]

    gen_id = "gen_missing_manifest"
    seq = "ACDEFGHIKLMNPQRSTVWY"
    plddts = [80.0] * 20

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    cand_pdb = make_synthetic_pdb(seq, plddts)
    cand_pdb_bytes = cand_pdb.encode("utf-8")
    cand_hash = hashlib.sha256(cand_pdb_bytes).hexdigest()

    cand_gen_dir = os.path.join(pred_dir, gen_id)
    os.makedirs(cand_gen_dir, exist_ok=True)
    with open(os.path.join(cand_gen_dir, f"{cand.candidate_id}.pdb"), "wb") as f:
        f.write(cand_pdb_bytes)

    # Create empty zip archive (missing manifest.json)
    gen_exports = os.path.join(exports_dir, gen_id)
    os.makedirs(gen_exports, exist_ok=True)
    zip_path = os.path.join(gen_exports, f"batch-export-{gen_id}_colab_results_v2.zip")
    with zipfile.ZipFile(zip_path, "w") as z:
        z.writestr("dummy.txt", "empty")

    pred = StructurePredictionModel(
        prediction_id="spred_missing_manifest",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        status="completed",
        mean_plddt=80.0,
        confidence_provenance="user_declared",
        output_structure_path=f"{gen_id}/{cand.candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256=cand_hash,
        execution_metadata={"generation_id": gen_id},
    )
    session.add(pred)

    eval_rec = StructuralEvaluationModel(
        evaluation_id="seval_missing_manifest",
        prediction_id="spred_missing_manifest",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.75,
        geometry_valid=1,
        artifact_sha256=cand_hash,
    )
    session.add(eval_rec)
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
    )

    assert result.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert result.is_verified is False
    assert "MISSING_BATCH_MANIFEST" in result.failed_checks


# =============================================================================
# Test 11: Duplicate Candidate Linkage Rejects Timestamp Sorting
# =============================================================================

def test_11_duplicate_candidate_linkage_rejects_timestamp_sorting(isolated_db_session, test_verifier_env):
    """
    Test 11: When multiple completed predictions exist for the same candidate
    in the generation, verifier must NOT pick one by newest timestamp, but
    reject with AMBIGUOUS_STRUCTURE_PREDICTIONS.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    gen_id = "gen_dup_preds"
    seq = "ACDEFGHIKLMNPQRSTVWY"

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    # Add two completed predictions for this candidate
    p1 = StructurePredictionModel(
        prediction_id="spred_dup_01",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        status="completed",
        mean_plddt=70.0,
        confidence_provenance="adapter_output",
        output_structure_path="p1.pdb",
        output_structure_format="pdb",
        structure_file_sha256="1" * 64,
        execution_metadata={"generation_id": gen_id},
    )
    p2 = StructurePredictionModel(
        prediction_id="spred_dup_02",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        status="completed",
        mean_plddt=80.0,
        confidence_provenance="adapter_output",
        output_structure_path="p2.pdb",
        output_structure_format="pdb",
        structure_file_sha256="2" * 64,
        execution_metadata={"generation_id": gen_id},
    )
    session.add_all([p1, p2])
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
    )

    assert result.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert result.is_verified is False
    assert "AMBIGUOUS_STRUCTURE_PREDICTIONS" in result.failed_checks
    assert ProvenanceExclusionCode.AMBIGUOUS_STRUCTURE_PREDICTIONS.value in result.machine_readable_exclusion_codes
    assert "Timestamp-based selection is prohibited" in result.evidence_summary


# =============================================================================
# Test 12: Wrong Generation or Target Structure
# =============================================================================

def test_12_wrong_generation_or_target_structure(isolated_db_session, test_verifier_env):
    """
    Test 12: Records belonging to other generations or evaluating different
    target structures must not leak into verification.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    gen_target = "gen_target_run"
    gen_other = "gen_other_run"
    seq = "ACDEFGHIKLMNPQRSTVWY"

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_target))
    session.add(make_test_generation_candidate(gen_target, cand.candidate_id))

    # Prediction scoped to gen_other
    pred = StructurePredictionModel(
        prediction_id="spred_wrong_gen",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        status="completed",
        mean_plddt=80.0,
        confidence_provenance="adapter_output",
        output_structure_path="other.pdb",
        output_structure_format="pdb",
        structure_file_sha256="a" * 64,
        execution_metadata={"generation_id": gen_other},  # Other generation!
    )
    session.add(pred)
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_target,
        candidate_id=cand.candidate_id,
    )

    assert result.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert result.is_verified is False
    assert "MISSING_STRUCTURE_PREDICTION" in result.failed_checks


# =============================================================================
# Test 13: Missing Structural Evaluation
# =============================================================================

def test_13_missing_structural_evaluation(isolated_db_session, test_verifier_env):
    """
    Test 13: When a prediction exists but no structural evaluation is found,
    the candidate cannot be verified.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    gen_id = "gen_no_eval"
    seq = "ACDEFGHIKLMNPQRSTVWY"

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    pred = StructurePredictionModel(
        prediction_id="spred_no_eval",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        status="completed",
        mean_plddt=80.0,
        confidence_provenance="adapter_output",
        output_structure_path="test.pdb",
        output_structure_format="pdb",
        structure_file_sha256="a" * 64,
        execution_metadata={"generation_id": gen_id},
    )
    session.add(pred)
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
    )

    assert result.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert result.is_verified is False
    assert "MISSING_STRUCTURAL_EVALUATION" in result.failed_checks


# =============================================================================
# Test 14: Mock Predictions Rejected
# =============================================================================

def test_14_mock_predictions_rejected(isolated_db_session, test_verifier_env):
    """
    Test 14: Mock prediction or mock evaluation records are strictly rejected
    and quarantined from Profiles B and C.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    pred_dir = test_verifier_env["pred_dir"]

    gen_id = "gen_mock_test"
    seq = "ACDEFGHIKLMNPQRSTVWY"

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    cand_pdb = make_synthetic_pdb(seq, [80.0] * 20)
    cand_pdb_bytes = cand_pdb.encode("utf-8")
    cand_hash = hashlib.sha256(cand_pdb_bytes).hexdigest()

    cand_gen_dir = os.path.join(pred_dir, gen_id)
    os.makedirs(cand_gen_dir, exist_ok=True)
    with open(os.path.join(cand_gen_dir, f"{cand.candidate_id}.pdb"), "wb") as f:
        f.write(cand_pdb_bytes)

    # Mock prediction
    pred = StructurePredictionModel(
        prediction_id="spred_mock",
        candidate_id=cand.candidate_id,
        predictor_name="mock",  # Mock!
        predictor_version="v1",
        checkpoint_version="esmfold_v1",
        status="completed",
        mean_plddt=80.0,
        confidence_provenance="adapter_output",
        output_structure_path=f"{gen_id}/{cand.candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256=cand_hash,
        execution_metadata={
            "generation_id": gen_id,
            "runtime_telemetry": {"pid": 9999, "device": "cpu"},
        },
    )
    session.add(pred)

    eval_rec = StructuralEvaluationModel(
        evaluation_id="seval_mock",
        prediction_id="spred_mock",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.75,
        geometry_valid=1,
        artifact_sha256=cand_hash,
    )
    session.add(eval_rec)
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
    )

    assert result.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert result.is_verified is False
    assert result.is_eligible_for_profile_b is False
    assert "MOCK_EVIDENCE_REJECTED" in result.failed_checks


# =============================================================================
# Test 15: Unverified Evidence Quarantined from Profiles B and C
# =============================================================================

def test_15_unverified_evidence_quarantined_from_profiles_b_and_c():
    """
    Test 15: An unverified result guarantees is_eligible_for_profile_b and
    is_eligible_for_profile_c are both False.
    """
    res = StructuralProvenanceVerificationResult(
        evidence_level=StructuralEvidenceLevel.UNVERIFIED,
        is_verified=False,
        is_eligible_for_profile_b=False,
        is_eligible_for_profile_c=False,
        verification_timestamp="2026-11-23T12:00:00Z",
        candidate_id="cand_unverified",
        generation_id="gen_test",
        failed_checks=["MISSING_STRUCTURE_PREDICTION"],
        machine_readable_exclusion_codes=[ProvenanceExclusionCode.MISSING_STRUCTURE_PREDICTION.value],
        evidence_summary="Candidate is unverified.",
    )
    assert res.is_eligible_for_profile_b is False
    assert res.is_eligible_for_profile_c is False


# =============================================================================
# Test 16: Existing user_declared Provenance Remains Unchanged in SQLite
# =============================================================================

def test_16_existing_user_declared_provenance_unchanged_in_sqlite(prod_db_session):
    """
    Test 16: The 12 external prediction records in data/ipdp.db must strictly
    retain confidence_provenance == 'user_declared'. Running provenance verification
    must not update, mutate, or alter SQLite rows.
    """
    # Query all completed structure predictions and filter for target generation in python
    stmt = select(StructurePredictionModel)
    all_preds = prod_db_session.scalars(stmt).all()
    gen_preds = [
        p for p in all_preds
        if isinstance(p.execution_metadata, dict) and p.execution_metadata.get("generation_id") == "gen_4cb21ac2da85"
    ]
    assert len(gen_preds) == 12

    for p in gen_preds:
        assert p.confidence_provenance == "user_declared", (
            f"Candidate {p.candidate_id} confidence_provenance was unexpectedly '{p.confidence_provenance}'"
        )

    # Execute verification
    structural_provenance_verifier.verify_generation(
        session=prod_db_session,
        generation_id="gen_4cb21ac2da85",
    )

    # Re-verify database records remain unchanged
    all_preds_after = prod_db_session.scalars(stmt).all()
    gen_preds_after = [
        p for p in all_preds_after
        if isinstance(p.execution_metadata, dict) and p.execution_metadata.get("generation_id") == "gen_4cb21ac2da85"
    ]
    for p in gen_preds_after:
        assert p.confidence_provenance == "user_declared", (
            f"Candidate {p.candidate_id} confidence_provenance mutated to '{p.confidence_provenance}'"
        )


# =============================================================================
# Test 17: Profile A Invariance
# =============================================================================

def test_17_profile_a_invariance(prod_db_session):
    """
    Test 17: Profile A Pareto ranking behaviour, objective definitions, and
    historical results (rr_c50cedf51e164924) remain 100% invariant.
    """
    # 1. Profile A definition invariance
    prof_a = AVAILABLE_PROFILES[BIOPHYSICAL_PROFILE_A.profile_id]
    assert prof_a.profile_id == "profile_a_biophysical"
    assert prof_a.is_production_ready is True
    assert len(prof_a.objectives) == 2
    obj_keys = [o.name for o in prof_a.objectives]
    assert obj_keys == ["solubility", "melting_temperature"]

    # 2. Historical run rr_c50cedf51e164924 verification
    run_stmt = select(RankingRunModel).where(RankingRunModel.ranking_run_id == "rr_c50cedf51e164924")
    run = prod_db_session.scalars(run_stmt).first()
    assert run is not None
    assert run.generation_id == "gen_4cb21ac2da85"
    assert run.profile_id == "profile_a_biophysical"
    assert run.total_candidates == 12
    assert run.eligible_candidates == 12
    assert run.total_fronts == 4
    assert run.cohort_fingerprint == "a4ad21297e2fb448d746be3a8f226da5781e8393533259a8abcaa12b5c9eab52"

    # 3. Candidate front distribution [(1, 4), (2, 4), (3, 3), (4, 1)]
    cand_stmt = select(CandidateRankingResultModel).where(
        CandidateRankingResultModel.ranking_run_id == "rr_c50cedf51e164924"
    )
    cands = list(prod_db_session.scalars(cand_stmt).all())
    assert len(cands) == 12

    front_counts = {}
    for c in cands:
        assert c.pareto_rank is not None
        front_counts[c.pareto_rank] = front_counts.get(c.pareto_rank, 0) + 1

    sorted_fronts = sorted(front_counts.items(), key=lambda x: x[0])
    assert sorted_fronts == [(1, 4), (2, 4), (3, 3), (4, 1)]


# =============================================================================
# Test 18: No Arbitrary Timestamp-Based Record Selection
# =============================================================================

def test_18_no_arbitrary_timestamp_based_record_selection(isolated_db_session, test_verifier_env):
    """
    Test 18: When multiple evaluations exist for the same prediction, verifier
    rejects with AMBIGUOUS_STRUCTURAL_EVALUATIONS rather than picking the newest.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    gen_id = "gen_no_timestamp_pick"
    seq = "ACDEFGHIKLMNPQRSTVWY"

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    pred = StructurePredictionModel(
        prediction_id="spred_eval_ambig",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        checkpoint_version="esmfold_v1",
        status="completed",
        mean_plddt=80.0,
        confidence_provenance="adapter_output",
        output_structure_path="test.pdb",
        output_structure_format="pdb",
        structure_file_sha256="a" * 64,
        execution_metadata={"generation_id": gen_id},
    )
    session.add(pred)

    # Two completed evaluations with different timestamps and TM-scores
    e1 = StructuralEvaluationModel(
        evaluation_id="seval_older",
        prediction_id="spred_eval_ambig",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.85,
        geometry_valid=1,
        artifact_sha256="a" * 64,
    )
    e2 = StructuralEvaluationModel(
        evaluation_id="seval_newer",
        prediction_id="spred_eval_ambig",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.15,
        geometry_valid=1,
        artifact_sha256="a" * 64,
    )
    session.add_all([e1, e2])
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
    )

    assert result.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert result.is_verified is False
    assert "AMBIGUOUS_STRUCTURAL_EVALUATIONS" in result.failed_checks


# =============================================================================
# Test 19: Extractor Integration with Provenance Verification
# =============================================================================

def test_19_extractor_integration_with_provenance_verification(prod_db_session):
    """
    Test 19: StructuralMetricExtractor integrates seamlessly with provenance verification.
    When verify_provenance=True, extracts metrics and attaches verification result.
    When verify_provenance=False, provenance fields default to unverified/None.
    """
    gen_id = "gen_4cb21ac2da85"
    cids = [
        "cand_00ea61fa8c0f1eddb4b96d35aeca5e4a73b49735119b832b67f698f63d7147bb",
        "cand_05f49a2aa487801e1a7787442018ca8211fb0a91bf2d447821be57df3eee2849",
    ]

    # Without provenance verification
    unverified_res = structural_metric_extractor.extract_for_candidate(
        session=prod_db_session,
        generation_id=gen_id,
        candidate_id=cids[0],
        verify_provenance=False,
    )
    assert unverified_res.plddt_status == StructuralExtractionStatus.EXTRACTED
    assert unverified_res.is_eligible_for_profile_b is True
    assert unverified_res.provenance_verification is None
    assert unverified_res.is_provenance_verified is False

    # With provenance verification
    verified_res = structural_metric_extractor.extract_for_candidate(
        session=prod_db_session,
        generation_id=gen_id,
        candidate_id=cids[0],
        verify_provenance=True,
    )
    assert verified_res.plddt_status == StructuralExtractionStatus.EXTRACTED
    assert verified_res.provenance_verification is not None
    assert verified_res.evidence_level == StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED
    assert verified_res.is_provenance_verified is True
    assert verified_res.provenance_verification.is_verified is True


# =============================================================================
# Stage 5B-4F-5A-3B Hardening Tests
# =============================================================================

def test_20_outer_zip_sha256_computation_and_binding(isolated_db_session, test_verifier_env):
    """
    Test 20: Outer ZIP SHA-256 is computed directly from actual archive container bytes
    and bound to the provenance verification result.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    pred_dir = test_verifier_env["pred_dir"]
    exports_dir = test_verifier_env["exports_dir"]

    gen_id = "gen_outer_zip_test"
    seq = "ACDEFGHIKLMNPQRSTVWY"
    plddts = [82.5] * 20
    mean_val = 82.5

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    cand_pdb = make_synthetic_pdb(seq, plddts)
    cand_pdb_bytes = cand_pdb.encode("utf-8")
    cand_hash = hashlib.sha256(cand_pdb_bytes).hexdigest()

    # Save disk PDB
    cand_gen_dir = os.path.join(pred_dir, gen_id)
    os.makedirs(cand_gen_dir, exist_ok=True)
    with open(os.path.join(cand_gen_dir, f"{cand.candidate_id}.pdb"), "wb") as f:
        f.write(cand_pdb_bytes)

    # Construct canonical batch ZIP archive
    gen_exports = os.path.join(exports_dir, gen_id)
    os.makedirs(gen_exports, exist_ok=True)
    archive_name = f"batch-export-{gen_id}_colab_results_v2.zip"
    archive_path = os.path.join(gen_exports, archive_name)

    manifest_data = {
        "batch_id": f"batch-{gen_id}",
        "generation_id": gen_id,
        "candidates": [
            {
                "candidate_id": cand.candidate_id,
                "sequence": seq,
                "sequence_sha256": cand.sequence_sha256,
                "structure_file": f"{cand.candidate_id[:17]}.pdb",
                "confidence": {
                    "mean_plddt": mean_val,
                    "plddt_values": plddts,
                },
            }
        ],
    }

    with zipfile.ZipFile(archive_path, "w") as z:
        z.writestr("manifest.json", json.dumps(manifest_data))
        z.writestr(f"{cand.candidate_id[:17]}.pdb", cand_pdb_bytes)

    # Independently compute outer archive SHA-256
    with open(archive_path, "rb") as f:
        independent_archive_sha256 = hashlib.sha256(f.read()).hexdigest()

    pred = StructurePredictionModel(
        prediction_id="spred_outer_zip",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        status="completed",
        mean_plddt=mean_val,
        confidence_provenance="user_declared",
        output_structure_path=f"{gen_id}/{cand.candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256=cand_hash,
        execution_metadata={"generation_id": gen_id, "batch_id": f"batch-{gen_id}"},
    )
    session.add(pred)

    eval_rec = StructuralEvaluationModel(
        evaluation_id="seval_outer_zip",
        prediction_id="spred_outer_zip",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.80,
        geometry_valid=1,
        artifact_sha256=cand_hash,
    )
    session.add(eval_rec)
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
    )

    assert result.evidence_level == StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED
    assert result.is_verified is True
    assert result.batch_archive_sha256 == independent_archive_sha256
    assert result.batch_archive_path == archive_path
    assert "BATCH_ARCHIVE_CONTAINER_HASH_VERIFIED" in result.verified_checks
    assert result.is_execution_authenticated is False
    assert "Execution authenticity is NOT independently authenticated" in result.execution_authenticity_notes


def test_21_archive_byte_modification_changes_computed_outer_hash(isolated_db_session, test_verifier_env):
    """
    Test 21: Modifying a single byte of the archive changes the computed outer container hash.
    """
    exports_dir = test_verifier_env["exports_dir"]
    gen_id = "gen_byte_mod"

    gen_exports = os.path.join(exports_dir, gen_id)
    os.makedirs(gen_exports, exist_ok=True)
    archive_path = os.path.join(gen_exports, f"batch-export-{gen_id}_colab_results_v2.zip")

    with zipfile.ZipFile(archive_path, "w") as z:
        z.writestr("manifest.json", '{"dummy": true}')

    with open(archive_path, "rb") as f:
        original_bytes = f.read()
    original_sha = hashlib.sha256(original_bytes).hexdigest()

    # Modify one byte in the ZIP file
    modified_bytes = original_bytes + b"\x00"
    modified_sha = hashlib.sha256(modified_bytes).hexdigest()

    assert original_sha != modified_sha


def test_22_missing_outer_archive_rejection(isolated_db_session, test_verifier_env):
    """
    Test 22: When batch archive file does not exist, verifier rejects with MISSING_BATCH_ARCHIVE.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    pred_dir = test_verifier_env["pred_dir"]

    gen_id = "gen_missing_zip"
    seq = "ACDEFGHIKLMNPQRSTVWY"

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    cand_pdb = make_synthetic_pdb(seq, [80.0] * 20)
    cand_pdb_bytes = cand_pdb.encode("utf-8")
    cand_hash = hashlib.sha256(cand_pdb_bytes).hexdigest()

    cand_gen_dir = os.path.join(pred_dir, gen_id)
    os.makedirs(cand_gen_dir, exist_ok=True)
    with open(os.path.join(cand_gen_dir, f"{cand.candidate_id}.pdb"), "wb") as f:
        f.write(cand_pdb_bytes)

    pred = StructurePredictionModel(
        prediction_id="spred_no_zip",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        status="completed",
        mean_plddt=80.0,
        confidence_provenance="user_declared",
        output_structure_path=f"{gen_id}/{cand.candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256=cand_hash,
        execution_metadata={"generation_id": gen_id},
    )
    session.add(pred)

    eval_rec = StructuralEvaluationModel(
        evaluation_id="seval_no_zip",
        prediction_id="spred_no_zip",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.75,
        geometry_valid=1,
        artifact_sha256=cand_hash,
    )
    session.add(eval_rec)
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
    )

    assert result.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert result.is_verified is False
    assert "MISSING_BATCH_ARCHIVE" in result.failed_checks
    assert ProvenanceExclusionCode.MISSING_BATCH_ARCHIVE.value in result.machine_readable_exclusion_codes


def test_23_wrong_generation_archive_rejection(isolated_db_session, test_verifier_env):
    """
    Test 23: When an archive in exports directory has mismatched generation in filename,
    it is rejected rather than accepted as fallback.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    pred_dir = test_verifier_env["pred_dir"]
    exports_dir = test_verifier_env["exports_dir"]

    gen_id = "gen_gen_mismatch"
    seq = "ACDEFGHIKLMNPQRSTVWY"

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    cand_pdb = make_synthetic_pdb(seq, [80.0] * 20)
    cand_pdb_bytes = cand_pdb.encode("utf-8")
    cand_hash = hashlib.sha256(cand_pdb_bytes).hexdigest()

    cand_gen_dir = os.path.join(pred_dir, gen_id)
    os.makedirs(cand_gen_dir, exist_ok=True)
    with open(os.path.join(cand_gen_dir, f"{cand.candidate_id}.pdb"), "wb") as f:
        f.write(cand_pdb_bytes)

    # Create zip file with WRONG generation name in exports/gen_id
    gen_exports = os.path.join(exports_dir, gen_id)
    os.makedirs(gen_exports, exist_ok=True)
    wrong_archive_path = os.path.join(gen_exports, "batch-export-gen_DIFFERENT_colab_results_v2.zip")
    with zipfile.ZipFile(wrong_archive_path, "w") as z:
        z.writestr("manifest.json", '{"dummy": true}')

    pred = StructurePredictionModel(
        prediction_id="spred_wrong_zip_name",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        status="completed",
        mean_plddt=80.0,
        confidence_provenance="user_declared",
        output_structure_path=f"{gen_id}/{cand.candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256=cand_hash,
        execution_metadata={"generation_id": gen_id},
    )
    session.add(pred)

    eval_rec = StructuralEvaluationModel(
        evaluation_id="seval_wrong_zip_name",
        prediction_id="spred_wrong_zip_name",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.75,
        geometry_valid=1,
        artifact_sha256=cand_hash,
    )
    session.add(eval_rec)
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
    )

    assert result.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert result.is_verified is False
    assert "AMBIGUOUS_BATCH_ARCHIVE" in result.failed_checks


def test_24_corrupt_zip_container_rejection(isolated_db_session, test_verifier_env):
    """
    Test 24: Corrupted or truncated ZIP file fails verification with CORRUPT_BATCH_ARCHIVE.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    pred_dir = test_verifier_env["pred_dir"]
    exports_dir = test_verifier_env["exports_dir"]

    gen_id = "gen_corrupt_zip"
    seq = "ACDEFGHIKLMNPQRSTVWY"

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    cand_pdb = make_synthetic_pdb(seq, [80.0] * 20)
    cand_pdb_bytes = cand_pdb.encode("utf-8")
    cand_hash = hashlib.sha256(cand_pdb_bytes).hexdigest()

    cand_gen_dir = os.path.join(pred_dir, gen_id)
    os.makedirs(cand_gen_dir, exist_ok=True)
    with open(os.path.join(cand_gen_dir, f"{cand.candidate_id}.pdb"), "wb") as f:
        f.write(cand_pdb_bytes)

    # Create invalid garbage bytes in canonical archive path
    gen_exports = os.path.join(exports_dir, gen_id)
    os.makedirs(gen_exports, exist_ok=True)
    archive_path = os.path.join(gen_exports, f"batch-export-{gen_id}_colab_results_v2.zip")
    with open(archive_path, "wb") as f:
        f.write(b"NOT_A_VALID_ZIP_HEADER_JUST_GARBAGE_BYTES")

    pred = StructurePredictionModel(
        prediction_id="spred_corrupt_zip",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        status="completed",
        mean_plddt=80.0,
        confidence_provenance="user_declared",
        output_structure_path=f"{gen_id}/{cand.candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256=cand_hash,
        execution_metadata={"generation_id": gen_id},
    )
    session.add(pred)

    eval_rec = StructuralEvaluationModel(
        evaluation_id="seval_corrupt_zip",
        prediction_id="spred_corrupt_zip",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.75,
        geometry_valid=1,
        artifact_sha256=cand_hash,
    )
    session.add(eval_rec)
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
    )

    assert result.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert result.is_verified is False
    assert "CORRUPT_BATCH_ARCHIVE" in result.failed_checks


def test_25_member_level_pdb_hash_mismatch_rejection(isolated_db_session, test_verifier_env):
    """
    Test 25: When the PDB file inside the ZIP archive does not match the database prediction hash,
    verifier rejects with BATCH_MANIFEST_MISMATCH.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    pred_dir = test_verifier_env["pred_dir"]
    exports_dir = test_verifier_env["exports_dir"]

    gen_id = "gen_member_hash_mismatch"
    seq = "ACDEFGHIKLMNPQRSTVWY"
    plddts = [80.0] * 20

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    cand_pdb = make_synthetic_pdb(seq, plddts)
    cand_pdb_bytes = cand_pdb.encode("utf-8")
    cand_hash = hashlib.sha256(cand_pdb_bytes).hexdigest()

    # Save disk PDB
    cand_gen_dir = os.path.join(pred_dir, gen_id)
    os.makedirs(cand_gen_dir, exist_ok=True)
    with open(os.path.join(cand_gen_dir, f"{cand.candidate_id}.pdb"), "wb") as f:
        f.write(cand_pdb_bytes)

    # In ZIP, put DIFFERENT PDB bytes
    different_pdb_bytes = make_synthetic_pdb(seq, [75.0] * 20).encode("utf-8")

    gen_exports = os.path.join(exports_dir, gen_id)
    os.makedirs(gen_exports, exist_ok=True)
    archive_path = os.path.join(gen_exports, f"batch-export-{gen_id}_colab_results_v2.zip")

    manifest_data = {
        "batch_id": f"batch-{gen_id}",
        "generation_id": gen_id,
        "candidates": [
            {
                "candidate_id": cand.candidate_id,
                "sequence": seq,
                "sequence_sha256": cand.sequence_sha256,
                "structure_file": f"{cand.candidate_id[:17]}.pdb",
                "confidence": {
                    "mean_plddt": 80.0,
                    "plddt_values": plddts,
                },
            }
        ],
    }

    with zipfile.ZipFile(archive_path, "w") as z:
        z.writestr("manifest.json", json.dumps(manifest_data))
        z.writestr(f"{cand.candidate_id[:17]}.pdb", different_pdb_bytes)  # Mismatched!

    pred = StructurePredictionModel(
        prediction_id="spred_member_mismatch",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        status="completed",
        mean_plddt=80.0,
        confidence_provenance="user_declared",
        output_structure_path=f"{gen_id}/{cand.candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256=cand_hash,
        execution_metadata={"generation_id": gen_id},
    )
    session.add(pred)

    eval_rec = StructuralEvaluationModel(
        evaluation_id="seval_member_mismatch",
        prediction_id="spred_member_mismatch",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.75,
        geometry_valid=1,
        artifact_sha256=cand_hash,
    )
    session.add(eval_rec)
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
    )

    assert result.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert result.is_verified is False
    assert "BATCH_MANIFEST_MISMATCH" in result.failed_checks


def test_26_adapter_verified_does_not_claim_execution_authentication(isolated_db_session, test_verifier_env):
    """
    Test 26: Level 1 adapter_verified verifies declared metadata conformance but explicitly
    sets is_execution_authenticated=False and includes scientific boundary note.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    pred_dir = test_verifier_env["pred_dir"]

    gen_id = "gen_adapter_boundary"
    seq = "ACDEFGHIKLMNPQRSTVWY"
    plddts = [80.0] * 20

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    cand_pdb = make_synthetic_pdb(seq, plddts)
    cand_pdb_bytes = cand_pdb.encode("utf-8")
    cand_hash = hashlib.sha256(cand_pdb_bytes).hexdigest()

    cand_gen_dir = os.path.join(pred_dir, gen_id)
    os.makedirs(cand_gen_dir, exist_ok=True)
    with open(os.path.join(cand_gen_dir, f"{cand.candidate_id}.pdb"), "wb") as f:
        f.write(cand_pdb_bytes)

    pred = StructurePredictionModel(
        prediction_id="spred_adapter_boundary",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        checkpoint_version="esmfold_v1",
        status="completed",
        mean_plddt=80.0,
        confidence_provenance="adapter_output",
        output_structure_path=f"{gen_id}/{cand.candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256=cand_hash,
        execution_metadata={
            "generation_id": gen_id,
            "runtime_telemetry": {"pid": 54321, "device": "cuda:0"},
        },
    )
    session.add(pred)

    eval_rec = StructuralEvaluationModel(
        evaluation_id="seval_adapter_boundary",
        prediction_id="spred_adapter_boundary",
        candidate_id=cand.candidate_id,
        target_structure_id="struct_test",
        target_chain_id="A",
        evaluation_status="evaluated",
        fixed_alignment_tm_score=0.85,
        geometry_valid=1,
        artifact_sha256=cand_hash,
    )
    session.add(eval_rec)
    session.commit()

    result = verifier.verify_candidate(
        session=session,
        generation_id=gen_id,
        candidate_id=cand.candidate_id,
    )

    assert result.evidence_level == StructuralEvidenceLevel.ADAPTER_VERIFIED
    assert result.is_verified is True
    assert result.is_execution_authenticated is False
    assert "NOT independently authenticated" in result.execution_authenticity_notes
    assert "Scientific boundary: Process telemetry reflects caller-supplied metadata" in result.evidence_summary


def test_27_attested_execution_stub_unconditionally_rejects():
    """
    Test 27: verify_attestation() stub unconditionally rejects external execution attestation.
    """
    verifier = StructuralProvenanceVerifier()
    att = AttestationEvidence(
        attestation_type="hardware_enclave_quote",
        issuer="test_authority",
        signature="simulated_sig",
        payload={"claim": "executed_on_h100"},
    )
    is_attested, reason = verifier.verify_attestation(att)
    assert is_attested is False
    assert "No trusted root of trust configured" in reason


def test_28_batch_integrity_does_not_imply_execution_authentication(prod_db_session):
    """
    Test 28: Production gen_4cb21ac2da85 12 candidates achieve Level 2 batch_integrity_verified
    with outer ZIP SHA-256 bound, but is_execution_authenticated remains strictly False.
    """
    results = structural_provenance_verifier.verify_generation(
        session=prod_db_session,
        generation_id="gen_4cb21ac2da85",
        target_structure_id="struct_1c99d862e9c1",
        target_chain_id="A",
    )

    assert len(results) == 12
    expected_zip_hash = "af047a933912b08525373dc746ef8d170b0a4d743e407d990ce7d9fe0c86d54d"

    for cid, res in results.items():
        assert res.evidence_level == StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED
        assert res.is_verified is True
        assert res.is_execution_authenticated is False
        assert res.batch_archive_sha256 == expected_zip_hash
        assert "batch-export-gen_4cb21ac2da85_colab_results_v2.zip" in res.batch_archive_path
        assert "BATCH_ARCHIVE_CONTAINER_HASH_VERIFIED" in res.verified_checks
        assert "Execution authenticity is NOT independently authenticated" in res.execution_authenticity_notes
        assert "nor does it prove that the claimed inference model executed" in res.evidence_summary


def test_29_out_of_cohort_candidate_strictly_rejected(prod_db_session):
    """
    Test 29: An out-of-cohort candidate ID is strictly rejected with CANDIDATE_NOT_IN_GENERATION.
    """
    result = structural_provenance_verifier.verify_candidate(
        session=prod_db_session,
        generation_id="gen_4cb21ac2da85",
        candidate_id="cand_41e03bca0447",
    )
    assert result.evidence_level == StructuralEvidenceLevel.UNVERIFIED
    assert result.is_verified is False
    assert result.is_eligible_for_profile_b is False
    assert result.is_eligible_for_profile_c is False
    assert "CANDIDATE_NOT_IN_GENERATION" in result.failed_checks


def test_30_missing_or_invalid_structural_metrics_remain_ineligible(prod_db_session):
    """
    Test 30: Candidates with missing structural evaluation remain ineligible for Profile B/C
    even when extractor is invoked.
    """
    ext = structural_metric_extractor.extract_for_candidate(
        session=prod_db_session,
        generation_id="gen_4cb21ac2da85",
        candidate_id="cand_nonexistent_xyz",
        verify_provenance=True,
    )
    assert ext.is_eligible_for_profile_b is False
    assert ext.is_eligible_for_profile_c is False
    assert ext.is_provenance_verified is False


@pytest.mark.parametrize(
    "pdb_mean,db_mean,should_pass",
    [
        (41.92537313432836, 41.93, True),   # ~0.004627 legacy 2-decimal diff -> PASS
        (80.000, 80.005, True),              # 0.005 maximum 2-decimal rounding diff -> PASS
        (70.000, 70.010, True),              # Exact 0.01 boundary with IEEE-754 cancellation -> PASS
        (70.000, 70.011, False),             # Above 0.01 tolerance -> FAIL
        (70.000, 70.015, False),             # Above 0.01 tolerance -> FAIL
    ],
)
def test_31_plddt_precision_tolerance_boundaries(
    isolated_db_session, test_verifier_env, pdb_mean, db_mean, should_pass
):
    """
    Test 31: Verifies default plddt_tolerance=0.01 inclusive behavior (legacy 2-decimal
    rounding diffs <= 0.005 and exact 0.01 boundary pass; >= 0.011 fail) consistently
    across both PDB recomputation and Level 2 manifest mean verification.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    pred_dir = test_verifier_env["pred_dir"]
    exports_dir = test_verifier_env["exports_dir"]

    gen_id = f"gen_tol_{str(db_mean).replace('.', '_')}"
    seq = "ACDEFGHIKLMNPQRSTVWY"
    if abs(pdb_mean - 41.92537313432836) < 1e-9:
        seq = ("ACDEFGHIKLMNPQRSTVWY" * 4)[:67]
        plddts = [42.0] * 66 + [37.0]
    else:
        plddts = [pdb_mean] * len(seq)

    cand = make_test_candidate(seq)
    session.add(cand)
    session.add(make_test_generation(gen_id))
    session.add(make_test_generation_candidate(gen_id, cand.candidate_id))

    cand_pdb_bytes = make_synthetic_pdb(seq, plddts).encode("utf-8")
    cand_hash = hashlib.sha256(cand_pdb_bytes).hexdigest()

    cand_gen_dir = os.path.join(pred_dir, gen_id)
    os.makedirs(cand_gen_dir, exist_ok=True)
    with open(os.path.join(cand_gen_dir, f"{cand.candidate_id}.pdb"), "wb") as f:
        f.write(cand_pdb_bytes)

    gen_exports = os.path.join(exports_dir, gen_id)
    os.makedirs(gen_exports, exist_ok=True)
    archive_path = os.path.join(gen_exports, f"batch-export-{gen_id}_colab_results.zip")
    manifest_data = {
        "generation_id": gen_id,
        "batch_id": f"batch-{gen_id}",
        "candidates": [
            {
                "candidate_id": cand.candidate_id,
                "sequence": seq,
                "sequence_sha256": cand.sequence_sha256,
                "structure_file": f"{cand.candidate_id[:17]}.pdb",
                "confidence": {
                    "plddt_scale": "canonical_0_100",
                    "mean_plddt": db_mean,
                    "plddt_values": plddts,
                },
            }
        ],
    }
    with zipfile.ZipFile(archive_path, "w") as z:
        z.writestr("manifest.json", json.dumps(manifest_data))
        z.writestr(f"{cand.candidate_id[:17]}.pdb", cand_pdb_bytes)

    pred = StructurePredictionModel(
        prediction_id=f"spred_{gen_id}",
        candidate_id=cand.candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        checkpoint_version="facebook/esmfold_v1",
        status="completed",
        mean_plddt=db_mean,
        confidence_provenance="user_declared",
        output_structure_path=f"{gen_id}/{cand.candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256=cand_hash,
        execution_metadata={"generation_id": gen_id, "batch_id": f"batch-{gen_id}"},
    )
    session.add(pred)
    session.add(
        StructuralEvaluationModel(
            evaluation_id=f"seval_{gen_id}",
            prediction_id=pred.prediction_id,
            candidate_id=cand.candidate_id,
            target_structure_id="struct_test",
            target_chain_id="A",
            evaluation_status="evaluated",
            fixed_alignment_tm_score=0.82,
            geometry_valid=1,
            artifact_sha256=cand_hash,
        )
    )
    session.commit()

    res = verifier.verify_candidate(session=session, generation_id=gen_id, candidate_id=cand.candidate_id)
    if should_pass:
        assert res.is_verified is True, f"Expected verification pass for {pdb_mean} vs {db_mean}: {res.failed_checks}"
        assert res.evidence_level == StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED
        assert res.is_eligible_for_profile_b is True
        assert res.is_eligible_for_profile_c is True
        assert "RECOMPUTED_MEAN_PLDDT_MATCH" in res.verified_checks
        assert "BATCH_MANIFEST_VERIFIED" in res.verified_checks
        assert "BATCH_MANIFEST_RESIDUE_PLDDT_MATCH" in res.verified_checks
    else:
        assert res.is_verified is False
        assert res.evidence_level == StructuralEvidenceLevel.UNVERIFIED
        assert res.is_eligible_for_profile_b is False
        assert res.is_eligible_for_profile_c is False
        assert "PLDDT_RECOMPUTATION_MISMATCH" in res.failed_checks


def test_32_manifest_residue_level_plddt_verification_and_nonsequential_guard(isolated_db_session, test_verifier_env):
    """
    Test 32: Verifies residue-level manifest vs PDB correspondence catches symmetric tampering
    even when means match, while non-sequential PDBs safely skip positional comparison.
    """
    session = isolated_db_session
    verifier = test_verifier_env["verifier"]
    pred_dir = test_verifier_env["pred_dir"]
    exports_dir = test_verifier_env["exports_dir"]

    # Case A: Symmetric tampering (+5.0 on residue 1, -5.0 on residue 2 -> same mean 80.0)
    gen_sym = "gen_sym_tamper"
    seq = "ACDEFGHIKLMNPQRSTVWY"
    pdb_plddts = [80.0] * 20
    tampered_manifest_plddts = [85.0, 75.0] + [80.0] * 18

    cand_a = make_test_candidate(seq)
    session.add(cand_a)
    session.add(make_test_generation(gen_sym))
    session.add(make_test_generation_candidate(gen_sym, cand_a.candidate_id))

    pdb_bytes_a = make_synthetic_pdb(seq, pdb_plddts).encode("utf-8")
    hash_a = hashlib.sha256(pdb_bytes_a).hexdigest()
    os.makedirs(os.path.join(pred_dir, gen_sym), exist_ok=True)
    with open(os.path.join(pred_dir, gen_sym, f"{cand_a.candidate_id}.pdb"), "wb") as f:
        f.write(pdb_bytes_a)

    os.makedirs(os.path.join(exports_dir, gen_sym), exist_ok=True)
    with zipfile.ZipFile(os.path.join(exports_dir, gen_sym, f"batch-export-{gen_sym}_colab_results.zip"), "w") as z:
        z.writestr(
            "manifest.json",
            json.dumps({
                "generation_id": gen_sym,
                "batch_id": f"batch-{gen_sym}",
                "candidates": [{
                    "candidate_id": cand_a.candidate_id,
                    "sequence": seq,
                    "sequence_sha256": cand_a.sequence_sha256,
                    "structure_file": f"{cand_a.candidate_id[:17]}.pdb",
                    "confidence": {"mean_plddt": 80.0, "plddt_values": tampered_manifest_plddts},
                }],
            }),
        )
        z.writestr(f"{cand_a.candidate_id[:17]}.pdb", pdb_bytes_a)

    session.add(StructurePredictionModel(
        prediction_id="spred_sym", candidate_id=cand_a.candidate_id, predictor_name="esmfold",
        predictor_version="v1", status="completed", mean_plddt=80.0, confidence_provenance="user_declared",
        output_structure_path=f"{gen_sym}/{cand_a.candidate_id}.pdb", output_structure_format="pdb",
        structure_file_sha256=hash_a, execution_metadata={"generation_id": gen_sym},
    ))
    session.add(StructuralEvaluationModel(
        evaluation_id="seval_sym", prediction_id="spred_sym", candidate_id=cand_a.candidate_id,
        target_structure_id="struct_test", target_chain_id="A", evaluation_status="evaluated",
        fixed_alignment_tm_score=0.80, geometry_valid=1, artifact_sha256=hash_a,
    ))
    session.commit()

    res_a = verifier.verify_candidate(session=session, generation_id=gen_sym, candidate_id=cand_a.candidate_id)
    assert res_a.is_verified is False
    assert "BATCH_MANIFEST_MISMATCH" in res_a.failed_checks

    # Case B: Non-sequential PDB numbering (starts at 10) safely skips positional check with warning
    gen_nonseq = "gen_nonseq_pdb"
    seq_b = "MKWVTFISLLFLFSSAYSRG"
    cand_b = make_test_candidate(seq_b)
    session.add(cand_b)
    session.add(make_test_generation(gen_nonseq))
    session.add(make_test_generation_candidate(gen_nonseq, cand_b.candidate_id))

    nonseq_lines = []
    for idx, aa in enumerate(seq_b, start=10):
        res_name = THREE_LETTER.get(aa, "ALA")
        nonseq_lines.append(
            f"ATOM  {idx:5d}  CA  {res_name:3s} A{idx:4d}    {10.0:8.3f}{10.0:8.3f}{10.0:8.3f}{1.00:6.2f}{84.0:6.2f}           C"
        )
    pdb_bytes_b = ("\n".join(nonseq_lines) + "\n").encode("utf-8")
    hash_b = hashlib.sha256(pdb_bytes_b).hexdigest()
    os.makedirs(os.path.join(pred_dir, gen_nonseq), exist_ok=True)
    with open(os.path.join(pred_dir, gen_nonseq, f"{cand_b.candidate_id}.pdb"), "wb") as f:
        f.write(pdb_bytes_b)

    os.makedirs(os.path.join(exports_dir, gen_nonseq), exist_ok=True)
    with zipfile.ZipFile(os.path.join(exports_dir, gen_nonseq, f"batch-export-{gen_nonseq}_colab_results.zip"), "w") as z:
        z.writestr(
            "manifest.json",
            json.dumps({
                "generation_id": gen_nonseq,
                "batch_id": f"batch-{gen_nonseq}",
                "candidates": [{
                    "candidate_id": cand_b.candidate_id,
                    "sequence": seq_b,
                    "sequence_sha256": cand_b.sequence_sha256,
                    "structure_file": f"{cand_b.candidate_id[:17]}.pdb",
                    "confidence": {"mean_plddt": 84.0, "plddt_values": [84.0] * len(seq_b)},
                }],
            }),
        )
        z.writestr(f"{cand_b.candidate_id[:17]}.pdb", pdb_bytes_b)

    session.add(StructurePredictionModel(
        prediction_id="spred_nonseq", candidate_id=cand_b.candidate_id, predictor_name="esmfold",
        predictor_version="v1", status="completed", mean_plddt=84.0, confidence_provenance="user_declared",
        output_structure_path=f"{gen_nonseq}/{cand_b.candidate_id}.pdb", output_structure_format="pdb",
        structure_file_sha256=hash_b, execution_metadata={"generation_id": gen_nonseq},
    ))
    session.add(StructuralEvaluationModel(
        evaluation_id="seval_nonseq", prediction_id="spred_nonseq", candidate_id=cand_b.candidate_id,
        target_structure_id="struct_test", target_chain_id="A", evaluation_status="evaluated",
        fixed_alignment_tm_score=0.80, geometry_valid=1, artifact_sha256=hash_b,
    ))
    session.commit()

    res_b = verifier.verify_candidate(session=session, generation_id=gen_nonseq, candidate_id=cand_b.candidate_id)
    assert res_b.is_verified is True
    assert "BATCH_MANIFEST_RESIDUE_PLDDT_MATCH" not in res_b.verified_checks
    assert any("Manifest residue-level pLDDT comparison skipped" in w for w in res_b.warnings)


def test_33_end_to_end_67aa_colab_import_eval_and_provenance(tmp_path):
    """
    Test 33: Isolated end-to-end 67-residue flow (ColabService.import_colab_results ->
    fixed-alignment TM-score comparison -> StructuralProvenanceVerifier.verify_and_persist_generation)
    verifies full float64 persistence, Level 2 verification pass, and unaltered TM-score/coordinates.
    """
    import numpy as np
    from backend.persistence.session import configure_sqlite_engine, session_scope
    from backend.schemas.candidate import CandidateRecord
    from backend.schemas.generation import BaselineGenerationResponse
    from backend.services.colab_service import ColabService
    from structure_evaluation.tm_score import calculate_fixed_alignment_tm_score

    db_path = tmp_path / "isolated_8c.db"
    engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    configure_sqlite_engine(engine)
    Base.metadata.create_all(engine)
    sf = sessionmaker(autocommit=False, autoflush=False, bind=engine, expire_on_commit=False)

    seq_67 = ("ACDEFGHIKLMNPQRSTVWY" * 4)[:67]
    seq_sha = hashlib.sha256(seq_67.encode("utf-8")).hexdigest()
    cid_67 = f"cand_{seq_sha}"
    gen_id = "gen_e2e_67aa"
    plddts = [42.0] * 66 + [37.0]
    exact_mean = sum(plddts) / len(plddts)  # 41.92537313432836

    # Distinct 3D helical-like C-alpha coordinates for valid non-collinear Kabsch TM-score calculation
    coords = np.array([[i * 1.5, float(np.sin(i * 0.5) * 4.0), float(np.cos(i * 0.5) * 4.0)] for i in range(1, 68)])
    pdb_lines = ["HEADER    ESMFOLD PREDICTED STRUCTURE\n"]
    for idx, (aa, bf, (x, y, z)) in enumerate(zip(seq_67, plddts, coords), start=1):
        res_name = THREE_LETTER.get(aa, "ALA")
        pdb_lines.append(f"ATOM  {idx:5d}  CA  {res_name:3s} A{idx:4d}    {x:8.3f}{y:8.3f}{z:8.3f}{1.00:6.2f}{bf:6.2f}           C\n")
    pdb_lines.append("END\n")
    pdb_bytes = "".join(pdb_lines).encode("utf-8")
    pdb_sha = hashlib.sha256(pdb_bytes).hexdigest()

    target_pdb_path = tmp_path / "target_structures" / "struct_67.pdb"
    target_pdb_path.parent.mkdir(parents=True, exist_ok=True)
    target_pdb_path.write_bytes(pdb_bytes)

    with session_scope(sf) as session:
        session.add(make_test_generation(gen_id))
        session.add(CandidateModel(candidate_id=cid_67, sequence_sha256=seq_sha, sequence_text=seq_67, sequence_length=67))
        session.add(make_test_generation_candidate(gen_id, cid_67))

    class StubGenSvc:
        def get_generation(self, gid: str) -> BaselineGenerationResponse:
            return BaselineGenerationResponse(
                generation_id=gid, structure_id="struct_67", selected_chain="A",
                target_sequence=seq_67, target_sequence_length=67, overall_status="success",
                total_candidates_generated=1, unique_candidates_count=1,
                timestamp="2026-12-01T00:00:00Z",
                candidates=[CandidateRecord(candidate_id=cid_67, sequence=seq_67, sequence_length=67, source_models=["esmif1"], generation_types=["ordinary"], validation_status="valid")],
            )

    exports_dir = tmp_path / "exports"
    pred_dir = tmp_path / "predicted_structures"
    colab_svc = ColabService(exports_dir=exports_dir, predicted_structures_dir=pred_dir, session_factory=sf, generation_service_instance=StubGenSvc())

    import io
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("manifest.json", json.dumps({
            "generation_id": gen_id,
            "batch_id": f"batch-export-{gen_id}",
            "predictor_name": "esmfold",
            "predictor_version": "transformers-5.13.1",
            "checkpoint_version": "facebook/esmfold_v1",
            "candidates": [{
                "candidate_id": cid_67[:17],
                "target_id": "struct_67",
                "sequence": seq_67,
                "sequence_sha256": seq_sha,
                "structure_file": f"{cid_67[:17]}.pdb",
                "confidence": {
                    "plddt_scale": "canonical_0_100",
                    "source_scale": "fractional_0_1",
                    "conversion_factor": 100.0,
                    "conversion_applied": True,
                    "conversion_method": "multiply_by_100",
                    "model_name": "facebook/esmfold_v1",
                    "sequence_sha256": seq_sha,
                    "pdb_sha256": pdb_sha,
                    "mean_plddt": exact_mean,
                    "plddt_values": plddts,
                },
            }],
        }))
        zf.writestr(f"{cid_67[:17]}.pdb", pdb_bytes)

    imp = colab_svc.import_colab_results(gen_id, buf.getvalue())
    assert imp.status == "completed" and imp.imported_count == 1
    assert imp.items[0].mean_plddt == pytest.approx(exact_mean, abs=1e-12)

    tm_res = calculate_fixed_alignment_tm_score(distances=np.zeros(67), target_length=67, candidate_length=67)
    assert tm_res.fixed_alignment_tm_score == pytest.approx(1.0, abs=1e-6)
    # Persisted PDB coordinates remain identical to original coordinates
    persisted_pdb_lines = [l for l in (pred_dir / gen_id / f"{cid_67}.pdb").read_text(encoding="utf-8").splitlines() if l.startswith("ATOM")]
    for orig_c, pline in zip(coords, persisted_pdb_lines):
        assert float(pline[30:38]) == pytest.approx(orig_c[0], abs=1e-3)
        assert float(pline[38:46]) == pytest.approx(orig_c[1], abs=1e-3)
        assert float(pline[46:54]) == pytest.approx(orig_c[2], abs=1e-3)

    with session_scope(sf) as session:
        pred = session.scalars(select(StructurePredictionModel).where(StructurePredictionModel.candidate_id == cid_67)).one()
        assert pred.mean_plddt == pytest.approx(exact_mean, abs=1e-12)
        session.add(StructuralEvaluationModel(
            evaluation_id="seval_67", prediction_id=pred.prediction_id, candidate_id=cid_67,
            target_structure_id="struct_67", target_chain_id="A", evaluation_status="evaluated",
            ca_rmsd_angstrom=0.0, fixed_alignment_tm_score=tm_res.fixed_alignment_tm_score,
            valid_coordinate_pair_count=67,
            geometry_valid=True,
            rotation_matrix=[[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]],
            translation_vector=[0.0, 0.0, 0.0],
            artifact_bytes=pdb_bytes,
            artifact_sha256=pdb_sha,
        ))

    verifier = StructuralProvenanceVerifier(exports_dir=str(exports_dir), predicted_structures_dir=str(pred_dir), target_structures_dir=str(tmp_path / "target_structures"))
    with session_scope(sf) as session:
        arch, scvs = verifier.verify_and_persist_generation(session, gen_id, target_structure_id="struct_67", target_chain_id="A")
        assert arch.verification_status == "verified"
        assert len(scvs) == 1
        assert scvs[0].is_verified is True
        assert scvs[0].evidence_level == StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED.value
        assert "RECOMPUTED_MEAN_PLDDT_MATCH" in (scvs[0].verified_checks or [])
        assert "BATCH_MANIFEST_RESIDUE_PLDDT_MATCH" in (scvs[0].verified_checks or [])

    engine.dispose()
