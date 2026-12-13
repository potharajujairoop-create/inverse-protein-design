"""
Comprehensive isolated tests for Stage 3D-3C-2 Additive Structural Evaluation
Reconciliation Infrastructure.

Covers all 39 scenarios across:
- A. Ledger model, SQLite constraints, append-only triggers, and Alembic upgrade/downgrade
- B. Strict reconciliation verification service (modern config, legacy recomputation, SCV anchor, adversarial failures)
- C. Downstream StructuralMetricExtractor, StructuralProvenanceVerifier, and Pareto Ranking Profiles A/B/C integration

All tests use temporary/in-memory SQLite databases and temporary artifact files.
Never touches data/ipdp.db or historical repository artifacts.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import math
import os
import threading
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session, sessionmaker

from backend.persistence.config import get_project_root
from backend.persistence.models.base import Base
from backend.persistence.models.generation import (
    CandidateModel,
    GenerationCandidateModel,
    GenerationModel,
)
from backend.persistence.models.property import PropertyPredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.models.structural_provenance import (
    StructuralBatchArchiveModel,
    StructuralCandidateVerificationModel,
    StructuralEvaluationReconciliationModel,
)
from backend.persistence.models.structure import StructurePredictionModel
from backend.services.evaluation_service import EVALUATION_CONFIG_VERSION, EvaluationService
from backend.services.generation_service import generation_service
from backend.services.property_service import property_service
from backend.services.ranking_service import (
    AVAILABLE_PROFILES,
    RankingService,
)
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
from backend.services.structural_reconciliation_service import (
    CLASSIFICATION_EXACT_EQUIVALENCE,
    CLASSIFICATION_LEGACY_REPRODUCED,
    ReconciliationAlreadyCurrentError,
    ReconciliationAlreadyExistsError,
    ReconciliationChainError,
    ReconciliationConcurrencyError,
    ReconciliationTransactionError,
    ReconciliationVerificationError,
    StructuralReconciliationService,
    begin_reconciliation_write_transaction,
    compute_group_digest_sha256,
)
from backend.services.structure_service import structure_service
from structure_evaluation.comparison import StructuralComparator
from structure_evaluation.structure_parser import PDB_MOCK_MARKER, StructureParser


TRIGGER_SER_NO_UPDATE = """
CREATE TRIGGER IF NOT EXISTS trg_ser_no_update
BEFORE UPDATE ON structural_evaluation_reconciliations
BEGIN
    SELECT RAISE(ABORT, 'structural_evaluation_reconciliations is append-only: UPDATE operations are strictly prohibited');
END;
"""

TRIGGER_SER_NO_DELETE = """
CREATE TRIGGER IF NOT EXISTS trg_ser_no_delete
BEFORE DELETE ON structural_evaluation_reconciliations
BEGIN
    SELECT RAISE(ABORT, 'structural_evaluation_reconciliations is append-only: DELETE operations are strictly prohibited');
END;
"""

TRIGGER_SER_VALIDATE_SUPERSESSION = """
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


def _compute_real_comparison(
    target_pdb_bytes: bytes,
    target_structure_id: str,
    target_chain_id: str,
    cand_pdb_bytes: bytes,
    candidate_id: str,
    candidate_sequence: str,
) -> Tuple[Any, Dict[str, Any]]:
    """Run real Biotite StructureParser + StructuralComparator in memory."""
    parser = StructureParser()
    comparator = StructuralComparator()
    t_rec = parser.parse(
        file_input=target_pdb_bytes,
        structure_id=target_structure_id,
        chain_id=target_chain_id,
        is_mock=False,
    )
    c_rec = parser.parse(
        file_input=cand_pdb_bytes,
        structure_id=candidate_id,
        candidate_sequence=candidate_sequence,
        is_mock=False,
    )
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


@pytest.fixture
def isolated_env(tmp_path):
    """Create isolated file-backed SQLite DB with full schema, FK enforcement, and append-only triggers."""
    db_path = tmp_path / f"reconcile_{uuid.uuid4().hex[:8]}.db"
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
    with engine.connect() as conn:
        conn.execute(text(TRIGGER_SER_NO_UPDATE))
        conn.execute(text(TRIGGER_SER_NO_DELETE))
        conn.execute(text(TRIGGER_SER_VALIDATE_SUPERSESSION))
        conn.commit()

    orig_struct_map = dict(structure_service._structures)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    try:
        yield {
            "engine": engine,
            "session_factory": session_factory,
            "tmp_path": tmp_path,
            "db_path": db_path,
        }
    finally:
        structure_service._structures.clear()
        structure_service._structures.update(orig_struct_map)
        engine.dispose()


def _seed_duplicate_fixture(
    session: Session,
    tmp_path: Path,
    *,
    num_duplicates: int = 2,
    legacy_mode: bool = False,
    with_archive_and_scv: bool = False,
    archive_model_override: Optional[StructuralBatchArchiveModel] = None,
    with_properties: bool = False,
    sequence: str = "ACDEFGHIKLMNPQRSTVWY",
    target_structure_id: Optional[str] = None,
    generation_id: Optional[str] = None,
    solubility_prob: float = 0.82,
    tm_celsius: float = 68.5,
    mean_plddt: float = 88.5,
) -> Dict[str, Any]:
    """Seed generation, candidate, structure prediction, target PDB, batch ZIP, SCV, and duplicate evaluations."""
    now = datetime.now(timezone.utc)
    gen_id = generation_id or f"gen_{uuid.uuid4().hex[:12]}"
    tgt_id = target_structure_id or f"struct_{uuid.uuid4().hex[:10]}"
    tgt_chain = "A"

    if session.get(GenerationModel, gen_id) is None:
        session.add(
            GenerationModel(
                generation_id=gen_id,
                prompt_source=f"{tgt_id}:{tgt_chain}",
                status="completed",
                total_candidates=1,
                created_at=now,
                updated_at=now,
            )
        )

    seq_clean = sequence.strip().upper()
    seq_sha = hashlib.sha256(seq_clean.encode("utf-8")).hexdigest().lower()
    cand_id = f"cand_{seq_sha}"
    if session.get(CandidateModel, cand_id) is None:
        session.add(
            CandidateModel(
                candidate_id=cand_id,
                sequence_text=seq_clean,
                sequence_sha256=seq_sha,
                sequence_length=len(seq_clean),
                created_at=now,
            )
        )
        session.add(
            GenerationCandidateModel(
                provenance_id=f"gprov_{uuid.uuid4().hex[:12]}",
                generation_id=gen_id,
                candidate_id=cand_id,
                generator_name="esmif1",
                attempt_number=1,
                model_name="esmif1",
                model_version="1.0.0",
                temperature=0.8,
                raw_metadata={
                    "structure_id": tgt_id,
                    "selected_chain": tgt_chain,
                    "target_sequence_length": len(seq_clean),
                },
                created_at=now,
            )
        )

    target_pdb_path = tmp_path / "uploads" / f"{tgt_id}.pdb"
    target_pdb_path.parent.mkdir(parents=True, exist_ok=True)
    if not target_pdb_path.exists():
        target_pdb_bytes = _make_pdb_text(seq_clean, chain_id=tgt_chain, b_factor=90.0).encode("utf-8")
        target_pdb_path.write_bytes(target_pdb_bytes)
    else:
        target_pdb_bytes = target_pdb_path.read_bytes()
    target_sha = hashlib.sha256(target_pdb_bytes).hexdigest().lower()
    structure_service._structures[tgt_id] = str(target_pdb_path)

    cand_pdb_bytes = _make_pdb_text(seq_clean, chain_id="A", b_factor=mean_plddt, coord_offset=0.25).encode("utf-8")
    cand_sha = hashlib.sha256(cand_pdb_bytes).hexdigest().lower()

    pred_dir = tmp_path / "predicted_structures" / gen_id
    pred_dir.mkdir(parents=True, exist_ok=True)
    cand_pdb_path = pred_dir / f"{cand_id}.pdb"
    cand_pdb_path.write_bytes(cand_pdb_bytes)

    pred_id = f"spred_{uuid.uuid4().hex[:12]}"
    session.add(
        StructurePredictionModel(
            prediction_id=pred_id,
            candidate_id=cand_id,
            predictor_name="esmfold",
            predictor_version="colab_esmfold_v1",
            status="completed",
            output_structure_path=f"{gen_id}/{cand_id}.pdb",
            output_structure_format="pdb",
            structure_file_sha256=cand_sha,
            mean_plddt=mean_plddt,
            confidence_provenance="user_declared",
            is_mock=False,
            execution_metadata={"generation_id": gen_id, "runtime_device": "Tesla T4"},
            created_at=now,
            completed_at=now,
        )
    )

    comp, cfg = _compute_real_comparison(
        target_pdb_bytes=target_pdb_bytes,
        target_structure_id=tgt_id,
        target_chain_id=tgt_chain,
        cand_pdb_bytes=cand_pdb_bytes,
        candidate_id=cand_id,
        candidate_sequence=seq_clean,
    )

    eval_ids: List[str] = []
    eval_models: List[StructuralEvaluationModel] = []
    for i in range(num_duplicates):
        eid = f"seval_{i}_{uuid.uuid4().hex[:10]}"
        eval_ids.append(eid)
        warnings_payload: Any
        if legacy_mode:
            warnings_payload = list(comp.comparison_warnings)
        else:
            warnings_payload = {
                "warnings": list(comp.comparison_warnings),
                "evaluation_config": dict(cfg),
            }
        ev = StructuralEvaluationModel(
            evaluation_id=eid,
            prediction_id=pred_id,
            candidate_id=cand_id,
            target_structure_id=tgt_id,
            target_chain_id=tgt_chain,
            evaluation_status="evaluated",
            ca_rmsd_angstrom=float(comp.ca_rmsd_angstrom),
            fixed_alignment_tm_score=float(comp.fixed_alignment_tm_score),
            tm_score_type="fixed_alignment_tm_score",
            d0_angstrom=float(comp.d0_angstrom),
            sequence_identity=float(comp.sequence_identity),
            target_coordinate_coverage=float(comp.target_coordinate_coverage),
            candidate_coordinate_coverage=float(comp.candidate_coordinate_coverage),
            valid_coordinate_pair_count=int(comp.valid_coordinate_pair_count),
            geometry_valid=bool(comp.geometry_valid),
            rotation_matrix=[list(r) for r in comp.rotation_matrix],
            translation_vector=list(comp.translation_vector),
            is_mock=False,
            warnings_json=warnings_payload,
            artifact_sha256=cand_sha,
            artifact_bytes=cand_pdb_bytes,
            created_at=now,
        )
        session.add(ev)
        eval_models.append(ev)

    archive_model = archive_model_override
    scv_model = None
    zip_path = None
    if with_archive_and_scv and archive_model is None:
        archive_dir = tmp_path / "imports" / gen_id
        archive_dir.mkdir(parents=True, exist_ok=True)
        zip_path = archive_dir / f"batch-export-{gen_id}_colab_results_v2.zip"
        manifest = {
            "batch_id": f"batch-{gen_id}",
            "generation_id": gen_id,
            "candidates": [
                {
                    "candidate_id": cand_id,
                    "sequence": seq_clean,
                    "sequence_sha256": seq_sha,
                    "structure_file": f"{cand_id}.pdb",
                    "confidence": {
                        "mean_plddt": mean_plddt,
                        "plddt_values": [mean_plddt] * len(seq_clean),
                    },
                }
            ],
        }
        manifest_bytes = json.dumps(manifest, sort_keys=True).encode("utf-8")
        manifest_sha = hashlib.sha256(manifest_bytes).hexdigest().lower()
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("manifest.json", manifest_bytes)
            zf.writestr(f"{cand_id}.pdb", cand_pdb_bytes)
        zip_bytes = zip_path.read_bytes()
        zip_sha = hashlib.sha256(zip_bytes).hexdigest().lower()

        archive_id = f"sba_{uuid.uuid4().hex[:12]}"
        archive_model = StructuralBatchArchiveModel(
            archive_id=archive_id,
            generation_id=gen_id,
            canonical_archive_path=str(zip_path),
            archive_sha256=zip_sha,
            archive_size_bytes=len(zip_bytes),
            verifier_version="1.0.0",
            schema_version="1.0.0",
            verification_status="verified",
            manifest_sha256=manifest_sha,
            candidate_count=1,
            verified_at=now,
            created_at=now,
        )
        session.add(archive_model)

    if with_archive_and_scv and archive_model is not None:
        scv_model = StructuralCandidateVerificationModel(
            verification_id=f"scv_{uuid.uuid4().hex[:12]}",
            archive_id=archive_model.archive_id,
            generation_id=gen_id,
            candidate_id=cand_id,
            sequence_sha256=seq_sha,
            prediction_id=pred_id,
            structural_evaluation_id=sorted(eval_ids)[0],
            target_structure_id=tgt_id,
            target_chain_id=tgt_chain,
            candidate_pdb_sha256=cand_sha,
            manifest_member_sha256=cand_sha,
            evidence_level=StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED.value,
            is_verified=True,
            is_execution_authenticated=False,
            verification_status="verified",
            verified_checks=["BATCH_ARCHIVE_CONTAINER_HASH_VERIFIED", "BATCH_MANIFEST_VERIFIED"],
            failed_checks=[],
            machine_readable_exclusion_codes=[],
            verified_at=now,
            created_at=now,
        )
        session.add(scv_model)

    if with_properties:
        session.add(
            PropertyPredictionModel(
                property_prediction_id=f"ppred_sol_{uuid.uuid4().hex[:10]}",
                candidate_id=cand_id,
                prediction_type="solubility",
                predictor_name="netsolp",
                predictor_version="1.0.0",
                model_variant="Ecoli",
                status="predicted",
                raw_score=solubility_prob,
                normalized_score=solubility_prob,
                units="probability",
                higher_is_better=True,
                is_mock=False,
                execution_metadata={
                    "generation_id": gen_id,
                    "predictor_name": "netsolp",
                    "predictor_version": "1.0.0",
                    "model_variant": "Ecoli",
                },
                created_at=now,
                completed_at=now,
            )
        )
        session.add(
            PropertyPredictionModel(
                property_prediction_id=f"ppred_tm_{uuid.uuid4().hex[:10]}",
                candidate_id=cand_id,
                prediction_type="thermostability",
                predictor_name="tmprot",
                predictor_version="1.0.0",
                model_variant="esm2_t33_650M_UR50D",
                status="predicted",
                raw_score=tm_celsius,
                units="celsius",
                higher_is_better=True,
                is_mock=False,
                execution_metadata={
                    "generation_id": gen_id,
                    "predictor_name": "tmprot",
                    "predictor_version": "1.0.0",
                    "adapter_revision": "tmprot_rev1",
                    "base_model": "esm2_t33_650M_UR50D",
                },
                created_at=now,
                completed_at=now,
            )
        )

    session.commit()
    return {
        "generation_id": gen_id,
        "candidate_id": cand_id,
        "sequence": seq_clean,
        "sequence_sha256": seq_sha,
        "prediction_id": pred_id,
        "target_structure_id": tgt_id,
        "target_chain_id": tgt_chain,
        "target_pdb_path": target_pdb_path,
        "target_pdb_bytes": target_pdb_bytes,
        "target_sha256": target_sha,
        "cand_pdb_path": cand_pdb_path,
        "cand_pdb_bytes": cand_pdb_bytes,
        "cand_sha256": cand_sha,
        "eval_ids": sorted(eval_ids),
        "eval_models": eval_models,
        "comp": comp,
        "config": cfg,
        "archive": archive_model,
        "scv": scv_model,
        "zip_path": zip_path,
    }


def _make_direct_ledger_row(fx: Dict[str, Any], **overrides: Any) -> StructuralEvaluationReconciliationModel:
    """Build a StructuralEvaluationReconciliationModel directly for schema constraint testing."""
    now = datetime.now(timezone.utc)
    canonical_id = overrides.pop("canonical_evaluation_id", fx["eval_ids"][0])
    reconciled_ids = overrides.pop("reconciled_evaluation_ids", fx["eval_ids"])
    reconciled_count = overrides.pop("reconciled_count", len(reconciled_ids))
    digest = overrides.pop(
        "group_digest_sha256",
        compute_group_digest_sha256(
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            artifact_sha256=fx["cand_sha256"],
            target_artifact_sha256=fx["target_sha256"],
            reconciled_evaluation_ids=reconciled_ids,
            canonical_evaluation_id=canonical_id,
            classification=CLASSIFICATION_EXACT_EQUIVALENCE,
            verified_evaluation_config=fx["config"],
            reference_eval=fx["eval_models"][0],
        ),
    )
    defaults: Dict[str, Any] = {
        "reconciliation_id": f"srec_{uuid.uuid4().hex[:12]}",
        "generation_id": fx["generation_id"],
        "candidate_id": fx["candidate_id"],
        "prediction_id": fx["prediction_id"],
        "target_structure_id": fx["target_structure_id"],
        "target_chain_id": fx["target_chain_id"],
        "artifact_sha256": fx["cand_sha256"],
        "target_artifact_sha256": fx["target_sha256"],
        "canonical_evaluation_id": canonical_id,
        "reconciled_evaluation_ids": reconciled_ids,
        "reconciled_count": reconciled_count,
        "group_digest_sha256": digest,
        "classification": CLASSIFICATION_EXACT_EQUIVALENCE,
        "verified_evaluation_config": fx["config"],
        "provenance_anchor_verification_id": fx["scv"].verification_id if fx.get("scv") else None,
        "operator_id": "stage_3d_3c_test",
        "audit_reason": "Duplicate idempotent evaluation group verification test",
        "verification_summary": {"status": "verified"},
        "reconciled_at": now,
        "created_at": now,
    }
    defaults.update(overrides)
    return StructuralEvaluationReconciliationModel(**defaults)


# =============================================================================
# A. Ledger Model, Constraints, SQLite Triggers, and Alembic Migrations (1-13)
# =============================================================================

def test_01_valid_reconciliation_row_insertion_succeeds(isolated_env):
    sf = isolated_env["session_factory"]
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        row = _make_direct_ledger_row(fx)
        s.add(row)
        s.commit()
        persisted = s.get(StructuralEvaluationReconciliationModel, row.reconciliation_id)
        assert persisted is not None
        assert persisted.classification == CLASSIFICATION_EXACT_EQUIVALENCE
        assert persisted.reconciled_count == 2


def test_02_sql_update_rejected_by_trigger(isolated_env):
    sf = isolated_env["session_factory"]
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        row = _make_direct_ledger_row(fx)
        s.add(row)
        s.commit()

        with pytest.raises(Exception, match="append-only: UPDATE operations are strictly prohibited"):
            s.execute(
                text("UPDATE structural_evaluation_reconciliations SET audit_reason = 'tamper' WHERE reconciliation_id = :rid"),
                {"rid": row.reconciliation_id},
            )
            s.commit()
        s.rollback()


def test_03_sql_delete_rejected_by_trigger(isolated_env):
    sf = isolated_env["session_factory"]
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        row = _make_direct_ledger_row(fx)
        s.add(row)
        s.commit()

        with pytest.raises(Exception, match="append-only: DELETE operations are strictly prohibited"):
            s.execute(
                text("DELETE FROM structural_evaluation_reconciliations WHERE reconciliation_id = :rid"),
                {"rid": row.reconciliation_id},
            )
            s.commit()
        s.rollback()


def test_04_missing_or_blank_operator_id_rejected(isolated_env):
    sf = isolated_env["session_factory"]
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        row = _make_direct_ledger_row(fx, operator_id="   ")
        s.add(row)
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()


def test_05_missing_or_blank_audit_reason_rejected(isolated_env):
    sf = isolated_env["session_factory"]
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        row = _make_direct_ledger_row(fx, audit_reason="")
        s.add(row)
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()


@pytest.mark.parametrize(
    "field_name,bad_val",
    [
        ("artifact_sha256", "not_hex_" + "a" * 56),
        ("target_artifact_sha256", "ab" * 16),
        ("group_digest_sha256", "Z" * 64),
    ],
)
def test_06_malformed_sha256_digests_rejected(isolated_env, field_name, bad_val):
    sf = isolated_env["session_factory"]
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        row = _make_direct_ledger_row(fx, **{field_name: bad_val})
        s.add(row)
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()


def test_07_invalid_classification_rejected(isolated_env):
    sf = isolated_env["session_factory"]
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        row = _make_direct_ledger_row(fx, classification="TIMESTAMP_NEWEST_WINNER")
        s.add(row)
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()


def test_08_reconciled_count_lt_2_rejected(isolated_env):
    sf = isolated_env["session_factory"]
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        row = _make_direct_ledger_row(
            fx,
            reconciled_evaluation_ids=[fx["eval_ids"][0]],
            reconciled_count=1,
        )
        s.add(row)
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()


def test_09_reconciled_eval_ids_count_mismatch_rejected(isolated_env):
    sf = isolated_env["session_factory"]
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        row = _make_direct_ledger_row(
            fx,
            reconciled_evaluation_ids=fx["eval_ids"],
            reconciled_count=3,
        )
        s.add(row)
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()


def test_10_duplicate_group_uniqueness_enforced(isolated_env):
    sf = isolated_env["session_factory"]
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        s.add(_make_direct_ledger_row(fx))
        s.commit()
        s.add(_make_direct_ledger_row(fx, reconciliation_id=f"srec_{uuid.uuid4().hex[:12]}"))
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()


def test_11_foreign_key_restrict_prevents_parent_deletion(isolated_env):
    sf = isolated_env["session_factory"]
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], with_archive_and_scv=True)
        row = _make_direct_ledger_row(fx)
        s.add(row)
        s.commit()

        with pytest.raises(IntegrityError):
            s.execute(
                text("DELETE FROM structural_evaluations WHERE evaluation_id = :eid"),
                {"eid": fx["eval_ids"][0]},
            )
            s.commit()
        s.rollback()

        with pytest.raises(IntegrityError):
            s.execute(
                text("DELETE FROM structural_candidate_verifications WHERE verification_id = :vid"),
                {"vid": fx["scv"].verification_id},
            )
            s.commit()
        s.rollback()


def test_12_and_13_alembic_upgrade_downgrade_reupgrade_lifecycle(tmp_path):
    project_root = get_project_root()
    test_db_path = tmp_path / "alembic_reconcile_lifecycle.db"
    test_db_url = f"sqlite:///{test_db_path.as_posix()}"

    orig_env = os.environ.get("IPDP_DATABASE_URL")
    orig_struct_map = dict(structure_service._structures)
    os.environ["IPDP_DATABASE_URL"] = test_db_url
    try:
        cfg = Config(str(project_root / "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", test_db_url)
        cfg.set_main_option("script_location", str(project_root / "backend" / "persistence" / "migrations"))

        # Upgrade to d6e0f3a502b9 and seed existing fixture row
        command.upgrade(cfg, "d6e0f3a502b9")
        engine = create_engine(test_db_url)
        try:
            with engine.connect() as conn:
                seq = "ACDEFGHIKL"
                seq_sha = hashlib.sha256(seq.encode("utf-8")).hexdigest().lower()
                cid = f"cand_{seq_sha}"
                conn.execute(
                    text(
                        "INSERT INTO generations (generation_id, prompt_source, status, total_candidates, created_at, updated_at) "
                        "VALUES ('gen_mig', 'unit_test', 'completed', 1, '2026-12-10 00:00:00', '2026-12-10 00:00:00')"
                    )
                )
                conn.execute(
                    text(
                        "INSERT INTO candidates (candidate_id, sequence_text, sequence_sha256, sequence_length, created_at) "
                        "VALUES (:cid, :seq, :sha, :slen, '2026-12-10 00:00:00')"
                    ),
                    {"cid": cid, "seq": seq, "sha": seq_sha, "slen": len(seq)},
                )
                conn.commit()

            # Test 12: Upgrade to e7f1a4b603c2 (head)
            command.upgrade(cfg, "e7f1a4b603c2")
            with engine.connect() as conn:
                rev = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()[0]
                assert rev == "e7f1a4b603c2"
                tables = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()}
                assert "structural_evaluation_reconciliations" in tables
                triggers = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='trigger'")).fetchall()}
                assert {"trg_ser_no_update", "trg_ser_no_delete"}.issubset(triggers)
                assert conn.execute(text("SELECT count(*) FROM candidates")).fetchone()[0] == 1

            # Test 13: Downgrade back to d6e0f3a502b9 and verify clean rollback + preserved data
            command.downgrade(cfg, "d6e0f3a502b9")
            with engine.connect() as conn:
                rev_down = conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()[0]
                assert rev_down == "d6e0f3a502b9"
                tables_down = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()}
                assert "structural_evaluation_reconciliations" not in tables_down
                triggers_down = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='trigger'")).fetchall()}
                assert "trg_ser_no_update" not in triggers_down
                assert "trg_ser_no_delete" not in triggers_down
                assert conn.execute(text("SELECT count(*) FROM candidates")).fetchone()[0] == 1

            # Re-upgrade cleanly back to head
            command.upgrade(cfg, "e7f1a4b603c2")
            with engine.connect() as conn:
                assert conn.execute(text("SELECT version_num FROM alembic_version")).fetchone()[0] == "e7f1a4b603c2"
                tables_re = {r[0] for r in conn.execute(text("SELECT name FROM sqlite_master WHERE type='table'")).fetchall()}
                assert "structural_evaluation_reconciliations" in tables_re
        finally:
            engine.dispose()
    finally:
        structure_service._structures.clear()
        structure_service._structures.update(orig_struct_map)
        if orig_env is not None:
            os.environ["IPDP_DATABASE_URL"] = orig_env
        else:
            os.environ.pop("IPDP_DATABASE_URL", None)


# =============================================================================
# B. Verification Service Scenarios (14-28)
# =============================================================================

def test_14_verify_modern_duplicates_exact_equivalence(isolated_env):
    sf = isolated_env["session_factory"]
    svc = StructuralReconciliationService()
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], legacy_mode=False)
        res = svc.verify_reconciliation_group(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            target_structure_path=fx["target_pdb_path"],
        )
        assert res.is_valid is True
        assert res.classification == CLASSIFICATION_EXACT_EQUIVALENCE
        assert res.reconciled_evaluation_ids == fx["eval_ids"]
        assert res.canonical_evaluation_id == fx["eval_ids"][0]
        assert "MODERN_EVALUATION_CONFIG_VERIFIED" in res.verified_checks


def test_15_verify_legacy_duplicates_independent_recomputation(isolated_env):
    sf = isolated_env["session_factory"]
    svc = StructuralReconciliationService()
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], legacy_mode=True)
        res = svc.verify_reconciliation_group(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            target_structure_path=fx["target_pdb_path"],
        )
        assert res.is_valid is True
        assert res.classification == CLASSIFICATION_LEGACY_REPRODUCED
        assert res.verified_evaluation_config["target_artifact_sha256"] == fx["target_sha256"]
        assert "LEGACY_INDEPENDENT_RECOMPUTATION_VERIFIED" in res.verified_checks


def test_16_legacy_recomputation_mismatch_rejected(isolated_env):
    sf = isolated_env["session_factory"]
    svc = StructuralReconciliationService()
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], legacy_mode=True)
        # Perturb both legacy rows identically on ca_rmsd_angstrom so group matches itself but fails recomputation
        for ev in fx["eval_models"]:
            ev.ca_rmsd_angstrom = float(ev.ca_rmsd_angstrom) + 0.5
        s.commit()

        res = svc.verify_reconciliation_group(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            target_structure_path=fx["target_pdb_path"],
        )
        assert res.is_valid is False
        assert "LEGACY_RECOMPUTATION_MISMATCH" in res.failure_codes


def test_17_mismatched_evaluation_config_rejected(isolated_env):
    sf = isolated_env["session_factory"]
    svc = StructuralReconciliationService()
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], legacy_mode=False)
        mod_cfg = dict(fx["config"])
        mod_cfg["alignment_matrix"] = "BLOSUM50"
        fx["eval_models"][1].warnings_json = {"warnings": list(fx["comp"].comparison_warnings), "evaluation_config": mod_cfg}
        s.commit()

        res = svc.verify_reconciliation_group(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            target_structure_path=fx["target_pdb_path"],
        )
        assert res.is_valid is False
        assert "EVALUATION_CONFIG_MISMATCH" in res.failure_codes


def test_18_divergent_tm_score_rejected(isolated_env):
    sf = isolated_env["session_factory"]
    svc = StructuralReconciliationService()
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        fx["eval_models"][1].fixed_alignment_tm_score = max(0.0, float(fx["eval_models"][1].fixed_alignment_tm_score) - 0.05)
        s.commit()
        res = svc.verify_reconciliation_group(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            target_structure_path=fx["target_pdb_path"],
        )
        assert res.is_valid is False
        assert "SCIENTIFIC_METRIC_MISMATCH" in res.failure_codes


def test_19_divergent_rmsd_rejected(isolated_env):
    sf = isolated_env["session_factory"]
    svc = StructuralReconciliationService()
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        fx["eval_models"][1].ca_rmsd_angstrom = float(fx["eval_models"][1].ca_rmsd_angstrom) + 0.1
        s.commit()
        res = svc.verify_reconciliation_group(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            target_structure_path=fx["target_pdb_path"],
        )
        assert res.is_valid is False
        assert "SCIENTIFIC_METRIC_MISMATCH" in res.failure_codes


def test_20_divergent_coverage_or_pairs_rejected(isolated_env):
    sf = isolated_env["session_factory"]
    svc = StructuralReconciliationService()
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        fx["eval_models"][1].valid_coordinate_pair_count = int(fx["eval_models"][1].valid_coordinate_pair_count) - 1
        s.commit()
        res = svc.verify_reconciliation_group(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            target_structure_path=fx["target_pdb_path"],
        )
        assert res.is_valid is False
        assert "SCIENTIFIC_METRIC_MISMATCH" in res.failure_codes


def test_21_divergent_rotation_or_translation_rejected(isolated_env):
    sf = isolated_env["session_factory"]
    svc = StructuralReconciliationService()
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        tvec = list(fx["eval_models"][1].translation_vector)
        tvec[0] = float(tvec[0]) + 1.0
        fx["eval_models"][1].translation_vector = tvec
        s.commit()
        res = svc.verify_reconciliation_group(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            target_structure_path=fx["target_pdb_path"],
        )
        assert res.is_valid is False
        assert "SCIENTIFIC_METRIC_MISMATCH" in res.failure_codes


def test_22_artifact_byte_corruption_rejected(isolated_env):
    sf = isolated_env["session_factory"]
    svc = StructuralReconciliationService()
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        fx["eval_models"][1].artifact_bytes = fx["cand_pdb_bytes"].replace(b"ESMFOLD", b"TAMPERD")
        s.commit()
        res = svc.verify_reconciliation_group(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            target_structure_path=fx["target_pdb_path"],
        )
        assert res.is_valid is False
        assert "ARTIFACT_INTEGRITY_FAILED" in res.failure_codes


def test_23_artifact_sha256_mismatch_with_prediction_rejected(isolated_env):
    sf = isolated_env["session_factory"]
    svc = StructuralReconciliationService()
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        pred = s.get(StructurePredictionModel, fx["prediction_id"])
        pred.structure_file_sha256 = "f" * 64
        s.commit()
        res = svc.verify_reconciliation_group(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            target_structure_path=fx["target_pdb_path"],
        )
        assert res.is_valid is False
        assert "PREDICTION_ARTIFACT_SHA256_MISMATCH" in res.failure_codes


def test_24_target_artifact_sha256_mismatch_or_missing_rejected(isolated_env):
    sf = isolated_env["session_factory"]
    svc = StructuralReconciliationService()
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        # Overwrite target PDB file on disk so SHA diverges from modern evaluation_config
        alt_target = _make_pdb_text(fx["sequence"], chain_id="A", b_factor=91.0, coord_offset=5.0).encode("utf-8")
        fx["target_pdb_path"].write_bytes(alt_target)
        res = svc.verify_reconciliation_group(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            target_structure_path=fx["target_pdb_path"],
        )
        assert res.is_valid is False
        assert "TARGET_ARTIFACT_SHA256_MISMATCH" in res.failure_codes

        # Missing target artifact path also fails
        res_missing = svc.verify_reconciliation_group(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            target_structure_path=isolated_env["tmp_path"] / "does_not_exist.pdb",
        )
        assert res_missing.is_valid is False
        assert "MISSING_TARGET_STRUCTURE_ARTIFACT" in res_missing.failure_codes


def test_25_candidate_sequence_concordance_mismatch_rejected(isolated_env):
    sf = isolated_env["session_factory"]
    svc = StructuralReconciliationService()
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        # Replace candidate PDB bytes AND hashes consistently with wrong residue sequence
        wrong_seq = "A" * len(fx["sequence"])
        bad_pdb = _make_pdb_text(wrong_seq, chain_id="A", b_factor=88.5).encode("utf-8")
        bad_sha = hashlib.sha256(bad_pdb).hexdigest().lower()
        pred = s.get(StructurePredictionModel, fx["prediction_id"])
        pred.structure_file_sha256 = bad_sha
        for ev in fx["eval_models"]:
            ev.artifact_bytes = bad_pdb
            ev.artifact_sha256 = bad_sha
        s.commit()

        res = svc.verify_reconciliation_group(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            target_structure_path=fx["target_pdb_path"],
        )
        assert res.is_valid is False
        assert "CANDIDATE_SEQUENCE_CONCORDANCE_MISMATCH" in res.failure_codes


def test_26_mock_evaluation_rejected(isolated_env):
    sf = isolated_env["session_factory"]
    svc = StructuralReconciliationService()
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        fx["eval_models"][0].is_mock = True
        s.commit()
        res = svc.verify_reconciliation_group(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            target_structure_path=fx["target_pdb_path"],
        )
        assert res.is_valid is False
        assert "MOCK_EVALUATION_NOT_ALLOWED" in res.failure_codes


def test_27_scv_anchor_mismatch_rejected(isolated_env):
    sf = isolated_env["session_factory"]
    svc = StructuralReconciliationService()
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], with_archive_and_scv=True)
        wrong_canonical = fx["eval_ids"][1]
        assert wrong_canonical != fx["scv"].structural_evaluation_id
        res = svc.verify_reconciliation_group(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            target_structure_path=fx["target_pdb_path"],
            canonical_evaluation_id=wrong_canonical,
        )
        assert res.is_valid is False
        assert "CANONICAL_EVALUATION_ANCHOR_MISMATCH" in res.failure_codes


def test_28_incomplete_evaluation_subset_rejected_and_create_appends_only(isolated_env):
    sf = isolated_env["session_factory"]
    svc = StructuralReconciliationService()
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], num_duplicates=3, with_archive_and_scv=True)
        res_subset = svc.verify_reconciliation_group(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            evaluation_ids=fx["eval_ids"][:2],
            target_structure_path=fx["target_pdb_path"],
        )
        assert res_subset.is_valid is False
        assert "EVALUATION_SET_MISMATCH" in res_subset.failure_codes
        s.rollback()  # end read-only verification snapshot cleanly before acquiring write lock

        # Creating verified reconciliation on full 3-element set succeeds & preserves all 3 original rows
        ledger = svc.create_verified_reconciliation(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            operator_id="audit_admin",
            audit_reason="Verified 3-way idempotent duplicate group",
            target_structure_path=fx["target_pdb_path"],
        )
        s.commit()
        assert ledger.reconciled_count == 3
        assert ledger.canonical_evaluation_id == fx["scv"].structural_evaluation_id
        remaining_evals = list(
            s.scalars(select(StructuralEvaluationModel).where(StructuralEvaluationModel.candidate_id == fx["candidate_id"])).all()
        )
        assert len(remaining_evals) == 3
        s.rollback()

        with pytest.raises(ReconciliationAlreadyExistsError):
            svc.create_verified_reconciliation(
                s,
                generation_id=fx["generation_id"],
                candidate_id=fx["candidate_id"],
                prediction_id=fx["prediction_id"],
                target_structure_id=fx["target_structure_id"],
                target_chain_id=fx["target_chain_id"],
                operator_id="audit_admin",
                audit_reason="Duplicate append rejected",
                target_structure_path=fx["target_pdb_path"],
            )


# =============================================================================
# C. Downstream Extractor, Provenance Verifier & Pareto Ranking (29-39)
# =============================================================================

def _make_isolated_verifier(tmp_path: Path) -> StructuralProvenanceVerifier:
    return StructuralProvenanceVerifier(
        predicted_structures_dir=str(tmp_path / "predicted_structures"),
        target_structures_dir=str(tmp_path / "uploads"),
        exports_dir=str(tmp_path / "imports"),
    )


def test_29_without_reconciliation_duplicates_fail_closed(isolated_env):
    sf = isolated_env["session_factory"]
    extractor = StructuralMetricExtractor()
    verifier = _make_isolated_verifier(isolated_env["tmp_path"])
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], with_archive_and_scv=True)
        ext = extractor.extract_for_candidate(
            session=s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
        )
        assert ext.tm_score_status == StructuralExtractionStatus.AMBIGUOUS
        assert ext.tm_score_exclusion_code == StructuralExclusionReason.AMBIGUOUS_STRUCTURAL_EVALUATIONS
        assert ext.is_eligible_for_profile_b is False

        ver = verifier.verify_candidate(
            session=s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
        )
        assert ver.is_verified is False
        assert ProvenanceExclusionCode.AMBIGUOUS_STRUCTURAL_EVALUATIONS.value in ver.machine_readable_exclusion_codes


def test_30_and_31_with_reconciliation_extractor_and_verifier_resolve(isolated_env):
    sf = isolated_env["session_factory"]
    rec_svc = StructuralReconciliationService()
    extractor = StructuralMetricExtractor()
    verifier = _make_isolated_verifier(isolated_env["tmp_path"])

    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], legacy_mode=True, with_archive_and_scv=True)
        ledger = rec_svc.create_verified_reconciliation(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            operator_id="reconcile_bot",
            audit_reason="Reconciled legacy duplicate batch",
            target_structure_path=fx["target_pdb_path"],
        )
        s.commit()

        # Test 30: StructuralMetricExtractor
        ext = extractor.extract_for_candidate(
            session=s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            target_chain_length=len(fx["sequence"]),
            candidate_sequence_length=len(fx["sequence"]),
            verify_provenance=True,
        )
        assert ext.tm_score_status == StructuralExtractionStatus.EXTRACTED
        assert ext.evaluation_id == fx["scv"].structural_evaluation_id
        assert ext.is_eligible_for_profile_b is True
        assert ext.is_provenance_verified is True
        assert ext.reconciliation_id == ledger.reconciliation_id
        assert ext.reconciled_from_evaluation_ids == fx["eval_ids"]
        assert ext.reconciliation_classification == CLASSIFICATION_LEGACY_REPRODUCED

        # Test 31: StructuralProvenanceVerifier
        ver = verifier.verify_candidate(
            session=s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
        )
        assert ver.is_verified is True
        assert ver.is_eligible_for_profile_b is True
        assert ver.structural_evaluation_id == fx["scv"].structural_evaluation_id
        assert "STRUCTURAL_EVALUATION_RECONCILED" in ver.verified_checks
        assert ver.reconciliation_id == ledger.reconciliation_id
        assert ver.reconciled_from_evaluation_ids == fx["eval_ids"]
        assert ver.reconciliation_classification == CLASSIFICATION_LEGACY_REPRODUCED


def test_32_third_evaluation_invalidates_reconciliation_automatically(isolated_env):
    sf = isolated_env["session_factory"]
    rec_svc = StructuralReconciliationService()
    extractor = StructuralMetricExtractor()
    verifier = _make_isolated_verifier(isolated_env["tmp_path"])

    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], with_archive_and_scv=True)
        rec_svc.create_verified_reconciliation(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            operator_id="reconcile_bot",
            audit_reason="Reconciled initial pair",
            target_structure_path=fx["target_pdb_path"],
        )
        # Insert a 3rd identical evaluated record AFTER reconciliation
        first = fx["eval_models"][0]
        s.add(
            StructuralEvaluationModel(
                evaluation_id=f"seval_3rd_{uuid.uuid4().hex[:8]}",
                prediction_id=first.prediction_id,
                candidate_id=first.candidate_id,
                target_structure_id=first.target_structure_id,
                target_chain_id=first.target_chain_id,
                evaluation_status="evaluated",
                ca_rmsd_angstrom=first.ca_rmsd_angstrom,
                fixed_alignment_tm_score=first.fixed_alignment_tm_score,
                tm_score_type=first.tm_score_type,
                d0_angstrom=first.d0_angstrom,
                sequence_identity=first.sequence_identity,
                target_coordinate_coverage=first.target_coordinate_coverage,
                candidate_coordinate_coverage=first.candidate_coordinate_coverage,
                valid_coordinate_pair_count=first.valid_coordinate_pair_count,
                geometry_valid=first.geometry_valid,
                rotation_matrix=first.rotation_matrix,
                translation_vector=first.translation_vector,
                is_mock=False,
                warnings_json=first.warnings_json,
                artifact_sha256=first.artifact_sha256,
                artifact_bytes=first.artifact_bytes,
                created_at=datetime.now(timezone.utc),
            )
        )
        s.commit()

        ext = extractor.extract_for_candidate(
            session=s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
        )
        assert ext.tm_score_status == StructuralExtractionStatus.AMBIGUOUS
        assert ext.tm_score_exclusion_code == StructuralExclusionReason.AMBIGUOUS_STRUCTURAL_EVALUATIONS

        ver = verifier.verify_candidate(
            session=s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
        )
        assert ver.is_verified is False
        assert ProvenanceExclusionCode.AMBIGUOUS_STRUCTURAL_EVALUATIONS.value in ver.machine_readable_exclusion_codes


def test_33_corrupted_artifact_after_reconciliation_fails_closed(isolated_env):
    sf = isolated_env["session_factory"]
    rec_svc = StructuralReconciliationService()
    extractor = StructuralMetricExtractor()
    verifier = _make_isolated_verifier(isolated_env["tmp_path"])

    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], with_archive_and_scv=True)
        rec_svc.create_verified_reconciliation(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            operator_id="reconcile_bot",
            audit_reason="Reconciled initial pair",
            target_structure_path=fx["target_pdb_path"],
        )
        fx["eval_models"][1].artifact_bytes = b"CORRUPTED_BYTES"
        s.commit()

        ext = extractor.extract_for_candidate(
            session=s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
        )
        assert ext.tm_score_status == StructuralExtractionStatus.AMBIGUOUS
        assert ext.tm_score_exclusion_code == StructuralExclusionReason.AMBIGUOUS_STRUCTURAL_EVALUATIONS

        ver = verifier.verify_candidate(
            session=s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
        )
        assert ver.is_verified is False
        assert ProvenanceExclusionCode.AMBIGUOUS_STRUCTURAL_EVALUATIONS.value in ver.machine_readable_exclusion_codes


def test_34_tampered_metric_breaking_digest_fails_closed(isolated_env):
    sf = isolated_env["session_factory"]
    rec_svc = StructuralReconciliationService()
    extractor = StructuralMetricExtractor()
    verifier = _make_isolated_verifier(isolated_env["tmp_path"])

    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], with_archive_and_scv=True)
        rec_svc.create_verified_reconciliation(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            operator_id="reconcile_bot",
            audit_reason="Reconciled initial pair",
            target_structure_path=fx["target_pdb_path"],
        )
        # Mutate both evaluation rows identically AFTER ledger write so group_digest_sha256 detects tampering
        for ev in fx["eval_models"]:
            ev.fixed_alignment_tm_score = 0.99
        s.commit()

        ext = extractor.extract_for_candidate(
            session=s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
        )
        assert ext.tm_score_status == StructuralExtractionStatus.AMBIGUOUS

        ver = verifier.verify_candidate(
            session=s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
        )
        assert ver.is_verified is False
        assert ProvenanceExclusionCode.AMBIGUOUS_STRUCTURAL_EVALUATIONS.value in ver.machine_readable_exclusion_codes


def test_35_scv_anchor_mismatch_after_reconciliation_fails_closed(isolated_env):
    sf = isolated_env["session_factory"]
    extractor = StructuralMetricExtractor()
    verifier = _make_isolated_verifier(isolated_env["tmp_path"])

    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], with_archive_and_scv=True)
        wrong_canonical = fx["eval_ids"][1]
        # Force insert a ledger row pointing at the non-SCV evaluation ID directly
        row = _make_direct_ledger_row(fx, canonical_evaluation_id=wrong_canonical)
        s.add(row)
        s.commit()

        ext = extractor.extract_for_candidate(
            session=s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
        )
        assert ext.tm_score_status == StructuralExtractionStatus.AMBIGUOUS
        assert ext.tm_score_exclusion_code == StructuralExclusionReason.AMBIGUOUS_STRUCTURAL_EVALUATIONS

        ver = verifier.verify_candidate(
            session=s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
        )
        assert ver.is_verified is False
        assert ProvenanceExclusionCode.AMBIGUOUS_STRUCTURAL_EVALUATIONS.value in ver.machine_readable_exclusion_codes


def test_36_partial_cohort_reconciled_vs_unreconciled(isolated_env):
    sf = isolated_env["session_factory"]
    rec_svc = StructuralReconciliationService()
    extractor = StructuralMetricExtractor()

    with sf() as s:
        fx_a = _seed_duplicate_fixture(
            s,
            isolated_env["tmp_path"],
            sequence="ACDEFGHIKLMNPQRSTVWY",
            target_structure_id="struct_shared_tgt",
            generation_id="gen_partial_cohort",
            with_archive_and_scv=True,
        )
        fx_b = _seed_duplicate_fixture(
            s,
            isolated_env["tmp_path"],
            sequence="ACDEFGHIKLMNPQRSTVAA",
            target_structure_id="struct_shared_tgt",
            generation_id="gen_partial_cohort",
            with_archive_and_scv=False,
        )
        rec_svc.create_verified_reconciliation(
            s,
            generation_id=fx_a["generation_id"],
            candidate_id=fx_a["candidate_id"],
            prediction_id=fx_a["prediction_id"],
            target_structure_id=fx_a["target_structure_id"],
            target_chain_id=fx_a["target_chain_id"],
            operator_id="reconcile_bot",
            audit_reason="Reconciled candidate A only",
            target_structure_path=fx_a["target_pdb_path"],
        )
        s.commit()

        results = extractor.extract_for_generation(
            session=s,
            generation_id="gen_partial_cohort",
            candidate_ids=[fx_a["candidate_id"], fx_b["candidate_id"]],
            target_structure_id="struct_shared_tgt",
            target_chain_id="A",
            target_chain_length=20,
            candidate_sequence_lengths={fx_a["candidate_id"]: 20, fx_b["candidate_id"]: 20},
        )
        assert results[fx_a["candidate_id"]].tm_score_status == StructuralExtractionStatus.EXTRACTED
        assert results[fx_a["candidate_id"]].is_eligible_for_profile_b is True
        assert results[fx_b["candidate_id"]].tm_score_status == StructuralExtractionStatus.AMBIGUOUS
        assert results[fx_b["candidate_id"]].tm_score_exclusion_code == StructuralExclusionReason.AMBIGUOUS_STRUCTURAL_EVALUATIONS
        assert results[fx_b["candidate_id"]].is_eligible_for_profile_b is False


def test_37_38_39_ranking_profiles_abc_with_reconciliation(isolated_env):
    sf = isolated_env["session_factory"]
    rec_svc = StructuralReconciliationService()
    gen_id = "gen_rank_reconcile"
    tgt_id = "struct_rank_tgt"
    seq1 = "ACDEFGHIKLMNPQRSTVWY"
    seq2 = "ACDEFGHIKLMNPQRSTVAA"

    with sf() as s:
        fx1 = _seed_duplicate_fixture(
            s,
            isolated_env["tmp_path"],
            sequence=seq1,
            target_structure_id=tgt_id,
            generation_id=gen_id,
            with_archive_and_scv=True,
            with_properties=True,
            solubility_prob=0.88,
            tm_celsius=72.0,
            mean_plddt=91.0,
        )
        fx2 = _seed_duplicate_fixture(
            s,
            isolated_env["tmp_path"],
            sequence=seq2,
            target_structure_id=tgt_id,
            generation_id=gen_id,
            with_archive_and_scv=True,
            archive_model_override=fx1["archive"],
            with_properties=True,
            solubility_prob=0.65,
            tm_celsius=81.0,
            mean_plddt=85.0,
        )
        # Update shared batch archive ZIP so both candidates appear in manifest.json
        zip_path = fx1["zip_path"]
        manifest = {
            "batch_id": f"batch-{gen_id}",
            "generation_id": gen_id,
            "candidates": [
                {
                    "candidate_id": fx["candidate_id"],
                    "sequence": fx["sequence"],
                    "sequence_sha256": fx["sequence_sha256"],
                    "structure_file": f"{fx['candidate_id']}.pdb",
                    "confidence": {
                        "mean_plddt": m_plddt,
                        "plddt_values": [m_plddt] * len(fx["sequence"]),
                    },
                }
                for fx, m_plddt in ((fx1, 91.0), (fx2, 85.0))
            ],
        }
        manifest_bytes = json.dumps(manifest, sort_keys=True).encode("utf-8")
        with zipfile.ZipFile(zip_path, "w") as zf:
            zf.writestr("manifest.json", manifest_bytes)
            zf.writestr(f"{fx1['candidate_id']}.pdb", fx1["cand_pdb_bytes"])
            zf.writestr(f"{fx2['candidate_id']}.pdb", fx2["cand_pdb_bytes"])
        zip_bytes = zip_path.read_bytes()
        arch = s.get(StructuralBatchArchiveModel, fx1["archive"].archive_id)
        arch.archive_sha256 = hashlib.sha256(zip_bytes).hexdigest().lower()
        arch.archive_size_bytes = len(zip_bytes)
        arch.manifest_sha256 = hashlib.sha256(manifest_bytes).hexdigest().lower()
        arch.candidate_count = 2
        s.commit()

    # Swap singleton session factories temporarily under try/finally for isolated RankingService execution
    orig_gen_sf = generation_service._session_factory
    orig_prop_sf = property_service._session_factory
    orig_struct_map = dict(structure_service._structures)
    generation_service._session_factory = sf
    property_service._session_factory = sf
    structure_service._structures[tgt_id] = str(fx1["target_pdb_path"])

    custom_profiles = {
        **AVAILABLE_PROFILES,
        "profile_c_combined": AVAILABLE_PROFILES["profile_c_combined"].model_copy(
            update={"is_production_ready": True}
        ),
    }
    rank_svc = RankingService(session_factory=sf, profiles=custom_profiles)
    try:
        # Profile A invariant BEFORE reconciliation
        prof_a_before = rank_svc.rank_and_persist_generation(
            generation_id=gen_id,
            profile_id="profile_a_biophysical",
        )
        assert prof_a_before.eligible_candidates_count == 2
        assert {c.sequence_sha256 for c in prof_a_before.candidates if c.eligibility_status == "eligible"} == {fx1["sequence_sha256"], fx2["sequence_sha256"]}

        # Reconcile both duplicate structural evaluation groups
        with sf() as s:
            for fx in (fx1, fx2):
                rec_svc.create_verified_reconciliation(
                    s,
                    generation_id=fx["generation_id"],
                    candidate_id=fx["candidate_id"],
                    prediction_id=fx["prediction_id"],
                    target_structure_id=fx["target_structure_id"],
                    target_chain_id=fx["target_chain_id"],
                    operator_id="reconcile_bot",
                    audit_reason="Reconcile isolated ranking cohort",
                    target_structure_path=fx["target_pdb_path"],
                )
            s.commit()

        # Test 37: Profile B succeeds cleanly on reconciled structural metrics
        prof_b = rank_svc.rank_and_persist_generation(
            generation_id=gen_id,
            profile_id="profile_b_structural",
            target_chain_length=len(seq1),
            require_complete_provenance=True,
        )
        assert prof_b.eligible_candidates_count == 2
        assert prof_b.ineligible_candidates_count == 0
        assert {c.sequence_sha256 for c in prof_b.candidates if c.eligibility_status == "eligible"} == {fx1["sequence_sha256"], fx2["sequence_sha256"]}

        # Test 38: Profile C succeeds with reconciled structural + biophysical objectives
        prof_c = rank_svc.rank_and_persist_generation(
            generation_id=gen_id,
            profile_id="profile_c_combined",
            target_chain_length=len(seq1),
            require_complete_provenance=True,
        )
        assert prof_c.eligible_candidates_count == 2
        assert prof_c.ineligible_candidates_count == 0

        # Test 39: Profile A remains identical after reconciliation
        prof_a_after = rank_svc.rank_and_persist_generation(
            generation_id=gen_id,
            profile_id="profile_a_biophysical",
        )
        assert [c.candidate_id for c in prof_a_after.candidates] == [c.candidate_id for c in prof_a_before.candidates]
        assert [c.pareto_rank for c in prof_a_after.candidates] == [c.pareto_rank for c in prof_a_before.candidates]
    finally:
        generation_service._session_factory = orig_gen_sf
        property_service._session_factory = orig_prop_sf
        structure_service._structures.clear()
        structure_service._structures.update(orig_struct_map)


# =============================================================================
# D. Stage 3D-3C-2B Revisioning, Concurrency, Digest & Downgrade Safety (40-51)
# =============================================================================

def _make_additional_eval(first: StructuralEvaluationModel, eid: str) -> StructuralEvaluationModel:
    return StructuralEvaluationModel(
        evaluation_id=eid,
        prediction_id=first.prediction_id,
        candidate_id=first.candidate_id,
        target_structure_id=first.target_structure_id,
        target_chain_id=first.target_chain_id,
        evaluation_status="evaluated",
        ca_rmsd_angstrom=first.ca_rmsd_angstrom,
        fixed_alignment_tm_score=first.fixed_alignment_tm_score,
        tm_score_type=first.tm_score_type,
        d0_angstrom=first.d0_angstrom,
        sequence_identity=first.sequence_identity,
        target_coordinate_coverage=first.target_coordinate_coverage,
        candidate_coordinate_coverage=first.candidate_coordinate_coverage,
        valid_coordinate_pair_count=first.valid_coordinate_pair_count,
        geometry_valid=first.geometry_valid,
        rotation_matrix=first.rotation_matrix,
        translation_vector=first.translation_vector,
        is_mock=False,
        warnings_json=first.warnings_json,
        artifact_sha256=first.artifact_sha256,
        artifact_bytes=first.artifact_bytes,
        created_at=datetime.now(timezone.utc),
    )


def test_40_linear_revision_2way_to_3way_supersession_and_resolution(isolated_env):
    sf = isolated_env["session_factory"]
    rec_svc = StructuralReconciliationService()
    extractor = StructuralMetricExtractor()
    verifier = _make_isolated_verifier(isolated_env["tmp_path"])

    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], with_archive_and_scv=True)
        rev1 = rec_svc.create_verified_reconciliation(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            operator_id="reconcile_admin",
            audit_reason="Initial 2-way root reconciliation",
            target_structure_path=fx["target_pdb_path"],
        )
        s.commit()
        assert rev1.revision_number == 1
        assert rev1.supersedes_reconciliation_id is None

        # Insert 3rd equivalent evaluation -> invalidates rev1 until superseded
        e3_id = f"seval_2_{uuid.uuid4().hex[:10]}"
        s.add(_make_additional_eval(fx["eval_models"][0], e3_id))
        s.commit()

        ext_drift = extractor.extract_for_candidate(
            session=s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
        )
        assert ext_drift.tm_score_status == StructuralExtractionStatus.AMBIGUOUS
        assert ext_drift.tm_score_exclusion_code == StructuralExclusionReason.AMBIGUOUS_STRUCTURAL_EVALUATIONS
        s.rollback()  # close read snapshot from extractor before acquiring BEGIN IMMEDIATE write lock

        # Independently verify and append rev2 superseding rev1
        rev2 = rec_svc.create_verified_reconciliation(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            operator_id="reconcile_admin",
            audit_reason="Supersede rev1 after verifying 3rd equivalent evaluation",
            target_structure_path=fx["target_pdb_path"],
        )
        s.commit()
        assert rev2.revision_number == 2
        assert rev2.supersedes_reconciliation_id == rev1.reconciliation_id
        assert rev2.canonical_evaluation_id == rev1.canonical_evaluation_id == fx["scv"].structural_evaluation_id
        assert set(rev2.reconciled_evaluation_ids) == set(fx["eval_ids"] + [e3_id])

        # Both historical ledger rows preserved intact
        all_rows = list(
            s.scalars(
                select(StructuralEvaluationReconciliationModel).where(
                    StructuralEvaluationReconciliationModel.candidate_id == fx["candidate_id"]
                )
            ).all()
        )
        assert len(all_rows) == 2

        # Both downstream consumers resolve ONLY rev2 head
        ext_ok = extractor.extract_for_candidate(
            session=s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            target_chain_length=len(fx["sequence"]),
            candidate_sequence_length=len(fx["sequence"]),
            verify_provenance=True,
        )
        assert ext_ok.tm_score_status == StructuralExtractionStatus.EXTRACTED
        assert ext_ok.reconciliation_id == rev2.reconciliation_id
        assert set(ext_ok.reconciled_from_evaluation_ids or []) == set(fx["eval_ids"] + [e3_id])

        ver_ok = verifier.verify_candidate(
            session=s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
        )
        assert ver_ok.is_verified is True
        assert ver_ok.reconciliation_id == rev2.reconciliation_id
        assert ver_ok.structural_evaluation_id == fx["scv"].structural_evaluation_id


def test_41_same_set_and_non_superset_revision_rejected(isolated_env):
    sf = isolated_env["session_factory"]
    rec_svc = StructuralReconciliationService()

    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], with_archive_and_scv=True)
        rev1 = rec_svc.create_verified_reconciliation(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            operator_id="reconcile_admin",
            audit_reason="Root reconciliation",
            target_structure_path=fx["target_pdb_path"],
        )
        s.commit()

        with pytest.raises(ReconciliationAlreadyCurrentError, match="RECONCILIATION_ALREADY_CURRENT"):
            rec_svc.create_verified_reconciliation(
                s,
                generation_id=fx["generation_id"],
                candidate_id=fx["candidate_id"],
                prediction_id=fx["prediction_id"],
                target_structure_id=fx["target_structure_id"],
                target_chain_id=fx["target_chain_id"],
                operator_id="reconcile_admin",
                audit_reason="Redundant append on unchanged set",
                target_structure_path=fx["target_pdb_path"],
            )
        s.rollback()

        # Non-superset rev2 (replacing eval_ids[1] with eval_3 instead of expanding) rejected
        e3 = _make_additional_eval(fx["eval_models"][0], f"seval_2_{uuid.uuid4().hex[:8]}")
        s.add(e3)
        s.commit()
        non_superset = _make_direct_ledger_row(
            fx,
            reconciliation_id=f"srec_{uuid.uuid4().hex[:12]}",
            revision_number=2,
            supersedes_reconciliation_id=rev1.reconciliation_id,
            reconciled_evaluation_ids=[fx["eval_ids"][0], e3.evaluation_id],
            reconciled_count=2,
            group_digest_sha256=compute_group_digest_sha256(
                generation_id=fx["generation_id"],
                candidate_id=fx["candidate_id"],
                prediction_id=fx["prediction_id"],
                target_structure_id=fx["target_structure_id"],
                target_chain_id=fx["target_chain_id"],
                artifact_sha256=fx["cand_sha256"],
                target_artifact_sha256=fx["target_sha256"],
                reconciled_evaluation_ids=[fx["eval_ids"][0], e3.evaluation_id],
                canonical_evaluation_id=fx["scv"].structural_evaluation_id,
                classification=CLASSIFICATION_EXACT_EQUIVALENCE,
                verified_evaluation_config=fx["config"],
                reference_eval=fx["eval_models"][0],
                revision_number=2,
                supersedes_reconciliation_id=rev1.reconciliation_id,
            ),
        )
        s.add(non_superset)
        s.commit()

        res = rec_svc.resolve_reconciled_evaluation(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            evaluated_records=[fx["eval_models"][0], fx["eval_models"][1], e3],
            target_artifact_sha256=fx["target_sha256"],
        )
        assert res.reconciled is False
        assert res.failure_code == "NON_SUPERSET_REVISION_EXPANSION"


def test_42_database_constraints_and_triggers_reject_invalid_chains(isolated_env):
    sf = isolated_env["session_factory"]
    with sf() as s:
        fx1 = _seed_duplicate_fixture(s, isolated_env["tmp_path"], num_duplicates=3)
        fx2 = _seed_duplicate_fixture(s, isolated_env["tmp_path"], sequence="ACDEFGHIKLMNPQRSTVAA")
        r1 = _make_direct_ledger_row(fx1, reconciled_evaluation_ids=fx1["eval_ids"][:2], reconciled_count=2)
        s.add(r1)
        s.commit()

        # Self-supersession rejected by CHECK
        s.add(_make_direct_ledger_row(fx2, reconciliation_id="srec_self", revision_number=2, supersedes_reconciliation_id="srec_self"))
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()

        # Revision 1 with non-null parent rejected by CHECK
        s.add(_make_direct_ledger_row(fx2, revision_number=1, supersedes_reconciliation_id=r1.reconciliation_id))
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()

        # Revision 2 with null parent rejected by CHECK
        s.add(_make_direct_ledger_row(fx2, revision_number=2, supersedes_reconciliation_id=None))
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()

        # Cross-identity parent rejected by BEFORE INSERT trigger
        s.add(
            _make_direct_ledger_row(
                fx2,
                revision_number=2,
                supersedes_reconciliation_id=r1.reconciliation_id,
                group_digest_sha256=compute_group_digest_sha256(
                    generation_id=fx2["generation_id"],
                    candidate_id=fx2["candidate_id"],
                    prediction_id=fx2["prediction_id"],
                    target_structure_id=fx2["target_structure_id"],
                    target_chain_id=fx2["target_chain_id"],
                    artifact_sha256=fx2["cand_sha256"],
                    target_artifact_sha256=fx2["target_sha256"],
                    reconciled_evaluation_ids=fx2["eval_ids"],
                    canonical_evaluation_id=fx2["eval_ids"][0],
                    classification=CLASSIFICATION_EXACT_EQUIVALENCE,
                    verified_evaluation_config=fx2["config"],
                    reference_eval=fx2["eval_models"][0],
                    revision_number=2,
                    supersedes_reconciliation_id=r1.reconciliation_id,
                ),
            )
        )
        with pytest.raises(Exception, match="Child revision must match parent scientific identity"):
            s.commit()
        s.rollback()

        # Gap (rev 1 -> rev 3) rejected by BEFORE INSERT trigger
        s.add(
            _make_direct_ledger_row(
                fx1,
                revision_number=3,
                supersedes_reconciliation_id=r1.reconciliation_id,
                group_digest_sha256=compute_group_digest_sha256(
                    generation_id=fx1["generation_id"],
                    candidate_id=fx1["candidate_id"],
                    prediction_id=fx1["prediction_id"],
                    target_structure_id=fx1["target_structure_id"],
                    target_chain_id=fx1["target_chain_id"],
                    artifact_sha256=fx1["cand_sha256"],
                    target_artifact_sha256=fx1["target_sha256"],
                    reconciled_evaluation_ids=fx1["eval_ids"],
                    canonical_evaluation_id=fx1["eval_ids"][0],
                    classification=CLASSIFICATION_EXACT_EQUIVALENCE,
                    verified_evaluation_config=fx1["config"],
                    reference_eval=fx1["eval_models"][0],
                    revision_number=3,
                    supersedes_reconciliation_id=r1.reconciliation_id,
                ),
            )
        )
        with pytest.raises(Exception, match="equal parent revision_number \\+ 1"):
            s.commit()
        s.rollback()

        # Fork (second child pointing to r1) rejected by uq_ser_single_successor
        r2a = _make_direct_ledger_row(
            fx1,
            reconciliation_id="srec_r2a",
            revision_number=2,
            supersedes_reconciliation_id=r1.reconciliation_id,
            group_digest_sha256=compute_group_digest_sha256(
                generation_id=fx1["generation_id"],
                candidate_id=fx1["candidate_id"],
                prediction_id=fx1["prediction_id"],
                target_structure_id=fx1["target_structure_id"],
                target_chain_id=fx1["target_chain_id"],
                artifact_sha256=fx1["cand_sha256"],
                target_artifact_sha256=fx1["target_sha256"],
                reconciled_evaluation_ids=fx1["eval_ids"],
                canonical_evaluation_id=fx1["eval_ids"][0],
                classification=CLASSIFICATION_EXACT_EQUIVALENCE,
                verified_evaluation_config=fx1["config"],
                reference_eval=fx1["eval_models"][0],
                revision_number=2,
                supersedes_reconciliation_id=r1.reconciliation_id,
            ),
        )
        s.add(r2a)
        s.commit()
        r2b = _make_direct_ledger_row(
            fx1,
            reconciliation_id="srec_r2b",
            revision_number=2,
            supersedes_reconciliation_id=r1.reconciliation_id,
            group_digest_sha256=r2a.group_digest_sha256,
        )
        s.add(r2b)
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()


def test_43_service_chain_validator_fails_closed_and_never_falls_back(isolated_env, tmp_path):
    rec_svc = StructuralReconciliationService()
    extractor = StructuralMetricExtractor()

    # Subcase A: Corrupted rev2 head NEVER falls back to valid rev1
    sf = isolated_env["session_factory"]
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], with_archive_and_scv=True)
        rev1 = rec_svc.create_verified_reconciliation(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            operator_id="reconcile_admin",
            audit_reason="Valid root rev1",
            target_structure_path=fx["target_pdb_path"],
        )
        e3 = _make_additional_eval(fx["eval_models"][0], f"seval_3rd_{uuid.uuid4().hex[:8]}")
        s.add(e3)
        # Insert rev2 with bad digest hash directly (simulating tampered latest revision)
        rev2_bad = _make_direct_ledger_row(
            fx,
            reconciliation_id=f"srec_{uuid.uuid4().hex[:12]}",
            revision_number=2,
            supersedes_reconciliation_id=rev1.reconciliation_id,
            reconciled_evaluation_ids=fx["eval_ids"] + [e3.evaluation_id],
            reconciled_count=3,
            group_digest_sha256="0" * 64,
        )
        s.add(rev2_bad)
        s.commit()

        # Downstream extraction MUST fail closed (never fall back to rev1!)
        ext = extractor.extract_for_candidate(
            session=s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
        )
        assert ext.tm_score_status == StructuralExtractionStatus.AMBIGUOUS
        assert ext.tm_score_exclusion_code == StructuralExclusionReason.AMBIGUOUS_STRUCTURAL_EVALUATIONS

        res = rec_svc.resolve_reconciled_evaluation(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            evaluated_records=[fx["eval_models"][0], fx["eval_models"][1], e3],
            target_artifact_sha256=fx["target_sha256"],
        )
        assert res.reconciled is False
        assert res.failure_code == "GROUP_DIGEST_MISMATCH"

    # Subcase B: Service-level defense on un-constrained DB detects cycle, missing root, multiple roots
    raw_db = tmp_path / "unconstrained_chain.db"
    raw_eng = create_engine(f"sqlite:///{raw_db}")
    with raw_eng.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE structural_evaluation_reconciliations (
                    reconciliation_id VARCHAR(64) PRIMARY KEY,
                    generation_id VARCHAR(64),
                    candidate_id VARCHAR(72),
                    prediction_id VARCHAR(64),
                    target_structure_id VARCHAR(64),
                    target_chain_id VARCHAR(16),
                    revision_number INTEGER,
                    supersedes_reconciliation_id VARCHAR(64),
                    artifact_sha256 VARCHAR(64),
                    target_artifact_sha256 VARCHAR(64),
                    canonical_evaluation_id VARCHAR(64),
                    reconciled_evaluation_ids JSON,
                    reconciled_count INTEGER,
                    group_digest_sha256 VARCHAR(64),
                    classification VARCHAR(64),
                    verified_evaluation_config JSON,
                    provenance_anchor_verification_id VARCHAR(64),
                    operator_id VARCHAR(128),
                    audit_reason TEXT,
                    verification_summary JSON,
                    reconciled_at DATETIME,
                    created_at DATETIME
                )
                """
            )
        )
    raw_sf = sessionmaker(bind=raw_eng)
    try:
        from backend.services.structural_reconciliation_service import _inspect_reconciliation_chain

        # Cycle with no root (r1 -> r2 -> r1)
        with raw_sf() as rs:
            for rid, rnum, sup in (("r1", 1, "r2"), ("r2", 2, "r1")):
                rs.execute(
                    text(
                        "INSERT INTO structural_evaluation_reconciliations VALUES "
                        "(:rid,'g','c','p','t','A',:rn,:sup,:sha,:sha,'se1','[\"se1\",\"se2\"]',2,:sha,"
                        "'EXACT_EQUIVALENCE_PROVEN','{}',NULL,'op','reason text','{}','2026-12-10','2026-12-10')"
                    ),
                    {"rid": rid, "rn": rnum, "sup": sup, "sha": "a" * 64},
                )
            rs.commit()
            chain, err = _inspect_reconciliation_chain(
                rs, generation_id="g", candidate_id="c", prediction_id="p", target_structure_id="t", target_chain_id="A"
            )
            assert chain == [] and err is not None and err[0] == "MISSING_RECONCILIATION_ROOT"

        # Cycle detached from valid root (r0 root, plus r1 <-> r2)
        with raw_sf() as rs:
            rs.execute(text("DELETE FROM structural_evaluation_reconciliations"))
            for rid, rnum, sup, ids in (
                ("r0", 1, None, '["se1","se2"]'),
                ("r1", 2, "r2", '["se1","se2","se3"]'),
                ("r2", 3, "r1", '["se1","se2","se3","se4"]'),
            ):
                rs.execute(
                    text(
                        "INSERT INTO structural_evaluation_reconciliations VALUES "
                        "(:rid,'g','c','p','t','A',:rn,:sup,:sha,:sha,'se1',:ids,:cnt,:sha,"
                        "'EXACT_EQUIVALENCE_PROVEN','{}',NULL,'op','reason text','{}','2026-12-10','2026-12-10')"
                    ),
                    {"rid": rid, "rn": rnum, "sup": sup, "ids": ids, "cnt": rnum + 1, "sha": "a" * 64},
                )
            rs.commit()
            chain2, err2 = _inspect_reconciliation_chain(
                rs, generation_id="g", candidate_id="c", prediction_id="p", target_structure_id="t", target_chain_id="A"
            )
            assert chain2 == [] and err2 is not None and err2[0] == "DISCONNECTED_RECONCILIATION_CHAIN"
    finally:
        raw_eng.dispose()


def test_44_target_artifact_missing_or_mismatched_fails_closed_everywhere(isolated_env):
    sf = isolated_env["session_factory"]
    rec_svc = StructuralReconciliationService()
    extractor = StructuralMetricExtractor()
    verifier = _make_isolated_verifier(isolated_env["tmp_path"])

    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], with_archive_and_scv=True)
        rec_svc.create_verified_reconciliation(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            operator_id="reconcile_admin",
            audit_reason="Reconciled initial pair",
            target_structure_path=fx["target_pdb_path"],
        )
        s.commit()

        # Remove target PDB from disk & unregister -> MUST fail closed (not silently accept None!)
        fx["target_pdb_path"].unlink()
        structure_service._structures.pop(fx["target_structure_id"], None)

        res_missing = rec_svc.resolve_reconciled_evaluation(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            evaluated_records=fx["eval_models"],
        )
        assert res_missing.reconciled is False
        assert res_missing.failure_code == "TARGET_ARTIFACT_UNVERIFIABLE"

        ext_missing = extractor.extract_for_candidate(
            session=s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
        )
        assert ext_missing.tm_score_status == StructuralExtractionStatus.AMBIGUOUS
        assert ext_missing.tm_score_exclusion_code == StructuralExclusionReason.AMBIGUOUS_STRUCTURAL_EVALUATIONS

        ver_missing = verifier.verify_candidate(
            session=s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
        )
        assert ver_missing.is_verified is False
        assert ProvenanceExclusionCode.AMBIGUOUS_STRUCTURAL_EVALUATIONS.value in ver_missing.machine_readable_exclusion_codes


def test_45_digest_signed_zero_normalization_and_nonfinite_rejection(isolated_env):
    sf = isolated_env["session_factory"]
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])
        ev_pos = fx["eval_models"][0]
        ev_pos.translation_vector = [0.0, 1.5, 0.0]
        cfg_pos = {**fx["config"], "zero_check": 0.0}
        dig_pos = compute_group_digest_sha256(
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            artifact_sha256=fx["cand_sha256"],
            target_artifact_sha256=fx["target_sha256"],
            reconciled_evaluation_ids=fx["eval_ids"],
            canonical_evaluation_id=fx["eval_ids"][0],
            classification=CLASSIFICATION_EXACT_EQUIVALENCE,
            verified_evaluation_config=cfg_pos,
            reference_eval=ev_pos,
        )

        ev_neg = _make_additional_eval(ev_pos, "se_neg_zero")
        ev_neg.translation_vector = [-0.0, 1.5, -0.0]
        cfg_neg = {**fx["config"], "zero_check": -0.0}
        dig_neg = compute_group_digest_sha256(
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            artifact_sha256=fx["cand_sha256"],
            target_artifact_sha256=fx["target_sha256"],
            reconciled_evaluation_ids=fx["eval_ids"],
            canonical_evaluation_id=fx["eval_ids"][0],
            classification=CLASSIFICATION_EXACT_EQUIVALENCE,
            verified_evaluation_config=cfg_neg,
            reference_eval=ev_neg,
        )
        assert dig_pos == dig_neg

        # Non-finite values (NaN, +Inf, -Inf) must raise ValueError
        for bad in (float("nan"), float("inf"), float("-inf")):
            ev_bad = _make_additional_eval(ev_pos, "se_bad")
            ev_bad.ca_rmsd_angstrom = bad
            with pytest.raises(ValueError, match="Non-finite|cannot be None"):
                compute_group_digest_sha256(
                    generation_id=fx["generation_id"],
                    candidate_id=fx["candidate_id"],
                    prediction_id=fx["prediction_id"],
                    target_structure_id=fx["target_structure_id"],
                    target_chain_id=fx["target_chain_id"],
                    artifact_sha256=fx["cand_sha256"],
                    target_artifact_sha256=fx["target_sha256"],
                    reconciled_evaluation_ids=fx["eval_ids"],
                    canonical_evaluation_id=fx["eval_ids"][0],
                    classification=CLASSIFICATION_EXACT_EQUIVALENCE,
                    verified_evaluation_config=cfg_pos,
                    reference_eval=ev_bad,
                )


def test_46_audit_actor_and_reason_validation(isolated_env):
    sf = isolated_env["session_factory"]
    rec_svc = StructuralReconciliationService()
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"])

        bad_cases = [
            (None, "Valid audit reason text"),
            ("op", None),
            ("   ", "Valid audit reason text"),
            ("op_1", "   "),
            ("a" * 129, "Valid audit reason text"),
            ("op_1", "ok"),
            ("op\n1", "Valid audit reason text"),
            ("op_1", "bad\x00reason"),
        ]
        for bad_op, bad_reason in bad_cases:
            with pytest.raises(ValueError):
                rec_svc.create_verified_reconciliation(
                    s,
                    generation_id=fx["generation_id"],
                    candidate_id=fx["candidate_id"],
                    prediction_id=fx["prediction_id"],
                    target_structure_id=fx["target_structure_id"],
                    target_chain_id=fx["target_chain_id"],
                    operator_id=bad_op,  # type: ignore[arg-type]
                    audit_reason=bad_reason,  # type: ignore[arg-type]
                    target_structure_path=fx["target_pdb_path"],
                )

        # DB CHECK constraints reject oversized operator_id and short audit_reason
        s.add(_make_direct_ledger_row(fx, operator_id="x" * 129))
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()

        s.add(_make_direct_ledger_row(fx, audit_reason="tiny"))
        with pytest.raises(IntegrityError):
            s.commit()
        s.rollback()


def test_47_transaction_ownership_contract(isolated_env):
    sf = isolated_env["session_factory"]
    rec_svc = StructuralReconciliationService()

    with sf() as s:
        fx1 = _seed_duplicate_fixture(s, isolated_env["tmp_path"], sequence="ACDEFGHIKLMNPQRSTVWY")
        fx2 = _seed_duplicate_fixture(s, isolated_env["tmp_path"], sequence="ACDEFGHIKLMNPQRSTVAA")

        # Start an unowned DEFERRED transaction by reading first
        _ = s.execute(select(GenerationModel)).first()
        assert s.in_transaction()

        with pytest.raises(ReconciliationTransactionError, match="unowned transaction"):
            rec_svc.create_verified_reconciliation(
                s,
                generation_id=fx1["generation_id"],
                candidate_id=fx1["candidate_id"],
                prediction_id=fx1["prediction_id"],
                target_structure_id=fx1["target_structure_id"],
                target_chain_id=fx1["target_chain_id"],
                operator_id="reconcile_admin",
                audit_reason="Should fail without silently committing",
                target_structure_path=fx1["target_pdb_path"],
            )
        # Caller transaction was NOT silently committed or rolled back
        assert s.in_transaction()
        s.rollback()

        # Explicit caller-owned batch write transaction succeeds cleanly for multiple appends
        begin_reconciliation_write_transaction(s)
        r1 = rec_svc.create_verified_reconciliation(
            s,
            generation_id=fx1["generation_id"],
            candidate_id=fx1["candidate_id"],
            prediction_id=fx1["prediction_id"],
            target_structure_id=fx1["target_structure_id"],
            target_chain_id=fx1["target_chain_id"],
            operator_id="reconcile_admin",
            audit_reason="Batched root fx1",
            target_structure_path=fx1["target_pdb_path"],
        )
        r2 = rec_svc.create_verified_reconciliation(
            s,
            generation_id=fx2["generation_id"],
            candidate_id=fx2["candidate_id"],
            prediction_id=fx2["prediction_id"],
            target_structure_id=fx2["target_structure_id"],
            target_chain_id=fx2["target_chain_id"],
            operator_id="reconcile_admin",
            audit_reason="Batched root fx2",
            target_structure_path=fx2["target_pdb_path"],
        )
        assert r1.revision_number == 1 and r2.revision_number == 1
        s.commit()


def _make_independent_sqlite_session_factory(db_path: Path, timeout_sec: float = 5.0) -> Tuple[Any, sessionmaker]:
    eng = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": timeout_sec},
        echo=False,
    )

    @event.listens_for(eng, "connect")
    def _on_connect(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute(f"PRAGMA busy_timeout={int(timeout_sec * 1000)}")
        cur.close()

    return eng, sessionmaker(bind=eng, autoflush=False, autocommit=False)


def test_48_concurrent_root_creation_two_connections(isolated_env):
    sf = isolated_env["session_factory"]
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], with_archive_and_scv=True)

    eng_a, sf_a = _make_independent_sqlite_session_factory(isolated_env["db_path"])
    eng_b, sf_b = _make_independent_sqlite_session_factory(isolated_env["db_path"])
    barrier = threading.Barrier(2)

    def worker(worker_sf: sessionmaker, op_name: str):
        svc = StructuralReconciliationService()
        barrier.wait(timeout=5.0)
        with worker_sf() as ws:
            try:
                rec = svc.create_verified_reconciliation(
                    ws,
                    generation_id=fx["generation_id"],
                    candidate_id=fx["candidate_id"],
                    prediction_id=fx["prediction_id"],
                    target_structure_id=fx["target_structure_id"],
                    target_chain_id=fx["target_chain_id"],
                    operator_id=op_name,
                    audit_reason=f"Concurrent root attempt by {op_name}",
                    target_structure_path=fx["target_pdb_path"],
                )
                ws.commit()
                return ("created", rec.reconciliation_id, rec.revision_number)
            except ReconciliationAlreadyCurrentError:
                ws.rollback()
                return ("already_current", None, None)

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(worker, sf_a, "worker_a")
            f2 = pool.submit(worker, sf_b, "worker_b")
            outcomes = sorted([f1.result(timeout=15.0), f2.result(timeout=15.0)], key=lambda x: x[0])

        assert outcomes[0][0] == "already_current"
        assert outcomes[1][0] == "created" and outcomes[1][2] == 1

        with sf() as s:
            rows = list(
                s.scalars(
                    select(StructuralEvaluationReconciliationModel).where(
                        StructuralEvaluationReconciliationModel.candidate_id == fx["candidate_id"]
                    )
                ).all()
            )
            assert len(rows) == 1
            assert rows[0].revision_number == 1 and rows[0].supersedes_reconciliation_id is None
    finally:
        eng_a.dispose()
        eng_b.dispose()


def test_49_concurrent_successor_creation_two_connections(isolated_env):
    sf = isolated_env["session_factory"]
    rec_svc = StructuralReconciliationService()
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], with_archive_and_scv=True)
        rev1 = rec_svc.create_verified_reconciliation(
            s,
            generation_id=fx["generation_id"],
            candidate_id=fx["candidate_id"],
            prediction_id=fx["prediction_id"],
            target_structure_id=fx["target_structure_id"],
            target_chain_id=fx["target_chain_id"],
            operator_id="init_op",
            audit_reason="Initial 2-way root before concurrent expansion",
            target_structure_path=fx["target_pdb_path"],
        )
        rev1_id = rev1.reconciliation_id
        s.add(_make_additional_eval(fx["eval_models"][0], f"seval_3rd_{uuid.uuid4().hex[:8]}"))
        s.commit()

    eng_a, sf_a = _make_independent_sqlite_session_factory(isolated_env["db_path"])
    eng_b, sf_b = _make_independent_sqlite_session_factory(isolated_env["db_path"])
    barrier = threading.Barrier(2)

    def worker(worker_sf: sessionmaker, op_name: str):
        svc = StructuralReconciliationService()
        barrier.wait(timeout=5.0)
        with worker_sf() as ws:
            try:
                rec = svc.create_verified_reconciliation(
                    ws,
                    generation_id=fx["generation_id"],
                    candidate_id=fx["candidate_id"],
                    prediction_id=fx["prediction_id"],
                    target_structure_id=fx["target_structure_id"],
                    target_chain_id=fx["target_chain_id"],
                    operator_id=op_name,
                    audit_reason=f"Concurrent rev2 attempt by {op_name}",
                    target_structure_path=fx["target_pdb_path"],
                )
                ws.commit()
                return ("created", rec.reconciliation_id, rec.revision_number, rec.supersedes_reconciliation_id)
            except ReconciliationAlreadyCurrentError:
                ws.rollback()
                return ("already_current", None, None, None)

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(worker, sf_a, "worker_a")
            f2 = pool.submit(worker, sf_b, "worker_b")
            outcomes = sorted([f1.result(timeout=15.0), f2.result(timeout=15.0)], key=lambda x: x[0])

        assert outcomes[0][0] == "already_current"
        assert outcomes[1][0] == "created" and outcomes[1][2] == 2 and outcomes[1][3] == rev1_id

        with sf() as s:
            rows = list(
                s.scalars(
                    select(StructuralEvaluationReconciliationModel)
                    .where(StructuralEvaluationReconciliationModel.candidate_id == fx["candidate_id"])
                    .order_by(StructuralEvaluationReconciliationModel.revision_number.asc())
                ).all()
            )
            assert [r.revision_number for r in rows] == [1, 2]
            assert rows[1].supersedes_reconciliation_id == rows[0].reconciliation_id
    finally:
        eng_a.dispose()
        eng_b.dispose()


def test_50_concurrent_eval_insertion_race_and_busy_timeout(isolated_env, monkeypatch):
    sf = isolated_env["session_factory"]
    with sf() as s:
        fx = _seed_duplicate_fixture(s, isolated_env["tmp_path"], with_archive_and_scv=True)

    # Part A: Busy timeout raises clean ReconciliationConcurrencyError when write lock held
    eng_hold, sf_hold = _make_independent_sqlite_session_factory(isolated_env["db_path"], timeout_sec=0.1)
    eng_wait, sf_wait = _make_independent_sqlite_session_factory(isolated_env["db_path"], timeout_sec=0.1)
    try:
        with sf_hold() as hs:
            hs.execute(text("BEGIN IMMEDIATE"))
            hs.execute(
                text(
                    "UPDATE generations SET total_candidates = total_candidates WHERE generation_id = :gid"
                ),
                {"gid": fx["generation_id"]},
            )
            with sf_wait() as ws:
                svc_wait = StructuralReconciliationService()
                with pytest.raises(ReconciliationConcurrencyError, match="BEGIN IMMEDIATE"):
                    svc_wait.create_verified_reconciliation(
                        ws,
                        generation_id=fx["generation_id"],
                        candidate_id=fx["candidate_id"],
                        prediction_id=fx["prediction_id"],
                        target_structure_id=fx["target_structure_id"],
                        target_chain_id=fx["target_chain_id"],
                        operator_id="contending_op",
                        audit_reason="Should fail with lock timeout error",
                        target_structure_path=fx["target_pdb_path"],
                    )
            hs.rollback()
    finally:
        eng_hold.dispose()
        eng_wait.dispose()

    # Part B: Pre-insert recheck aborts cleanly if a 3rd evaluation slips in before insert
    svc_race = StructuralReconciliationService()
    orig_verify = svc_race.verify_reconciliation_group
    eng_extra, sf_extra = _make_independent_sqlite_session_factory(isolated_env["db_path"], timeout_sec=0.1)
    try:
        with sf() as s:
            # Verify SQLite lock actually blocks concurrent writer until reconciliation commits
            def _race_verify(*args, **kwargs):
                res = orig_verify(*args, **kwargs)
                with sf_extra() as xs:
                    with pytest.raises(OperationalError, match="database is locked"):
                        xs.execute(text("BEGIN IMMEDIATE"))
                return res

            monkeypatch.setattr(svc_race, "verify_reconciliation_group", _race_verify)
            rec = svc_race.create_verified_reconciliation(
                s,
                generation_id=fx["generation_id"],
                candidate_id=fx["candidate_id"],
                prediction_id=fx["prediction_id"],
                target_structure_id=fx["target_structure_id"],
                target_chain_id=fx["target_chain_id"],
                operator_id="lock_owner_op",
                audit_reason="Serialized write lock blocks concurrent eval insert",
                target_structure_path=fx["target_pdb_path"],
            )
            s.commit()
            assert rec.revision_number == 1
    finally:
        eng_extra.dispose()

    # Verify pre-insert recheck directly when an in-session/hook mutation introduces se_3 after verify
    with sf() as s2:
        fx_b = _seed_duplicate_fixture(s2, isolated_env["tmp_path"], sequence="ACDEFGHIKLMNPQRSTVAA")
        svc_recheck = StructuralReconciliationService()
        orig_ver_b = svc_recheck.verify_reconciliation_group

        def _inject_after_verify(*args, **kwargs):
            res = orig_ver_b(*args, **kwargs)
            s2.add(_make_additional_eval(fx_b["eval_models"][0], f"seval_late_{uuid.uuid4().hex[:8]}"))
            s2.flush()
            return res

        monkeypatch.setattr(svc_recheck, "verify_reconciliation_group", _inject_after_verify)
        with pytest.raises(ReconciliationConcurrencyError, match="Concurrent evaluation change detected prior to insert"):
            svc_recheck.create_verified_reconciliation(
                s2,
                generation_id=fx_b["generation_id"],
                candidate_id=fx_b["candidate_id"],
                prediction_id=fx_b["prediction_id"],
                target_structure_id=fx_b["target_structure_id"],
                target_chain_id=fx_b["target_chain_id"],
                operator_id="recheck_op",
                audit_reason="Abort rather than persist stale 2-eval subset",
                target_structure_path=fx_b["target_pdb_path"],
            )
        s2.rollback()
        rows_b = list(
            s2.scalars(
                select(StructuralEvaluationReconciliationModel).where(
                    StructuralEvaluationReconciliationModel.candidate_id == fx_b["candidate_id"]
                )
            ).all()
        )
        assert len(rows_b) == 0


def test_51_alembic_downgrade_refuses_nonempty_and_permits_empty(tmp_path):
    project_root = get_project_root()
    test_db_path = tmp_path / "alembic_downgrade_safety.db"
    test_db_url = f"sqlite:///{test_db_path.as_posix()}"

    orig_env = os.environ.get("IPDP_DATABASE_URL")
    orig_struct_map = dict(structure_service._structures)
    os.environ["IPDP_DATABASE_URL"] = test_db_url
    try:
        cfg = Config(str(project_root / "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", test_db_url)
        cfg.set_main_option("script_location", str(project_root / "backend" / "persistence" / "migrations"))

        command.upgrade(cfg, "e7f1a4b603c2")
        # Empty table permits clean downgrade to d6e0f3a502b9
        command.downgrade(cfg, "d6e0f3a502b9")
        eng_check = create_engine(test_db_url)
        with eng_check.connect() as c:
            assert c.execute(text("SELECT version_num FROM alembic_version")).fetchone()[0] == "d6e0f3a502b9"
            assert not c.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='structural_evaluation_reconciliations'")
            ).fetchall()
        eng_check.dispose()

        # Re-upgrade, seed representative reconciliation record, and attempt downgrade -> MUST REFUSE!
        command.upgrade(cfg, "e7f1a4b603c2")
        eng_seed = create_engine(test_db_url)
        @event.listens_for(eng_seed, "connect")
        def _fk(db_conn, _r):
            cur = db_conn.cursor(); cur.execute("PRAGMA foreign_keys=ON"); cur.close()
        sf_seed = sessionmaker(bind=eng_seed, autoflush=False, autocommit=False)
        with sf_seed() as s:
            fx = _seed_duplicate_fixture(s, tmp_path)
            row = _make_direct_ledger_row(fx)
            s.add(row)
            s.commit()
            rid = row.reconciliation_id
        eng_seed.dispose()

        with pytest.raises(RuntimeError, match="Refusing Alembic downgrade of 'structural_evaluation_reconciliations'"):
            command.downgrade(cfg, "d6e0f3a502b9")

        # Verify Alembic version, ledger table, row, triggers, and indexes all remain intact
        eng_verify = create_engine(test_db_url)
        try:
            with eng_verify.connect() as c:
                assert c.execute(text("SELECT version_num FROM alembic_version")).fetchone()[0] == "e7f1a4b603c2"
                assert c.execute(
                    text("SELECT count(*) FROM structural_evaluation_reconciliations WHERE reconciliation_id = :rid"),
                    {"rid": rid},
                ).fetchone()[0] == 1
                triggers = {r[0] for r in c.execute(text("SELECT name FROM sqlite_master WHERE type='trigger'")).fetchall()}
                assert {"trg_ser_no_update", "trg_ser_no_delete", "trg_ser_validate_supersession"}.issubset(triggers)
                idxs = {r[0] for r in c.execute(text("SELECT name FROM sqlite_master WHERE type='index'")).fetchall()}
                assert {"uq_ser_single_root", "idx_ser_lookup"}.issubset(idxs)
        finally:
            eng_verify.dispose()
    finally:
        structure_service._structures.clear()
        structure_service._structures.update(orig_struct_map)
        if orig_env is not None:
            os.environ["IPDP_DATABASE_URL"] = orig_env
        else:
            os.environ.pop("IPDP_DATABASE_URL", None)
