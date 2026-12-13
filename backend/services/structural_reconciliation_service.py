"""
Strict verification, revisioned append-only persistence, transaction-locked creation,
and fail-closed downstream resolution for structural evaluation reconciliations.

Stage 3D-3C-2B: Supports strictly linear append-only reconciliation revisions
(rev 1 -> rev 2 -> ... -> head) with explicit SQLite BEGIN IMMEDIATE write
serialization, normalized cryptographic group digests, shared target artifact
verification, and strict audit actor/reason validation.
"""

from __future__ import annotations

import hashlib
import json
import math
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple, Union

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from backend.persistence.models.generation import CandidateModel, GenerationCandidateModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.models.structural_provenance import (
    StructuralCandidateVerificationModel,
    StructuralEvaluationReconciliationModel,
)
from backend.persistence.models.structure import StructurePredictionModel
from backend.services.evaluation_service import (
    EVALUATION_CONFIG_VERSION,
    EvaluationService,
    _float_values_equal,
)
from structure_evaluation.comparison import StructuralComparator
from structure_evaluation.structure_parser import StructureParser


CLASSIFICATION_EXACT_EQUIVALENCE = "EXACT_EQUIVALENCE_PROVEN"
CLASSIFICATION_LEGACY_REPRODUCED = "LEGACY_REPRODUCED_EQUIVALENT"
VALID_RECONCILIATION_CLASSIFICATIONS = frozenset({
    CLASSIFICATION_EXACT_EQUIVALENCE,
    CLASSIFICATION_LEGACY_REPRODUCED,
})

EXPECTED_TM_SCORE_TYPE = "fixed_alignment_tm_score"
MIN_VALID_COORDINATE_PAIRS = 3
DEFAULT_SQLITE_BUSY_TIMEOUT_MS = 5000
MAX_OPERATOR_ID_LENGTH = 128
MIN_AUDIT_REASON_LENGTH = 5
_WRITE_TX_INFO_KEY = "_srec_write_tx_obj"


class ReconciliationVerificationError(ValueError):
    """Raised when a duplicate evaluation group fails strict reconciliation verification."""


class ReconciliationChainError(ReconciliationVerificationError):
    """Raised when an append-only reconciliation revision chain is malformed or inconsistent."""


class ReconciliationAlreadyExistsError(ValueError):
    """Raised when a reconciliation already covers the current exact evaluation set."""


class ReconciliationAlreadyCurrentError(ReconciliationAlreadyExistsError):
    """Raised with RECONCILIATION_ALREADY_CURRENT when live evaluation IDs match current head."""


class ReconciliationTransactionError(RuntimeError):
    """Raised when session transaction state prevents safe write-lock acquisition."""


class ReconciliationConcurrencyError(RuntimeError):
    """Raised when SQLite write lock contention or concurrent unique constraint collision occurs."""


class ReconciliationVerificationResult(BaseModel):
    """Structured outcome of read-only structural evaluation reconciliation verification."""

    model_config = ConfigDict(frozen=True)

    is_valid: bool
    generation_id: str
    candidate_id: str
    prediction_id: str
    target_structure_id: str
    target_chain_id: str
    revision_number: int = 1
    supersedes_reconciliation_id: Optional[str] = None
    artifact_sha256: Optional[str] = None
    target_artifact_sha256: Optional[str] = None
    canonical_evaluation_id: Optional[str] = None
    reconciled_evaluation_ids: List[str] = Field(default_factory=list)
    reconciled_count: int = 0
    group_digest_sha256: Optional[str] = None
    classification: Optional[str] = None
    verified_evaluation_config: Optional[Dict[str, Any]] = None
    provenance_anchor_verification_id: Optional[str] = None
    verified_checks: List[str] = Field(default_factory=list)
    failure_reasons: List[str] = Field(default_factory=list)
    failure_codes: List[str] = Field(default_factory=list)
    verification_summary: Dict[str, Any] = Field(default_factory=dict)


class ResolvedReconciliationOutcome(BaseModel):
    """Deterministic downstream resolution result consumed by MetricExtractor and ProvenanceVerifier."""

    model_config = ConfigDict(frozen=True)

    reconciled: bool
    selected_evaluation_id: Optional[str] = None
    reconciliation_id: Optional[str] = None
    revision_number: Optional[int] = None
    supersedes_reconciliation_id: Optional[str] = None
    classification: Optional[str] = None
    group_digest_sha256: Optional[str] = None
    reconciled_evaluation_ids: List[str] = Field(default_factory=list)
    failure_code: Optional[str] = None
    failure_reason: Optional[str] = None
    provenance_anchor_verification_id: Optional[str] = None


def _is_valid_sha256_hex(val: Optional[str]) -> bool:
    if not isinstance(val, str) or len(val) != 64:
        return False
    lowered = val.lower()
    return all(c in "0123456789abcdef" for c in lowered)


def _is_finite_float(val: Any) -> bool:
    if val is None or isinstance(val, bool):
        return False
    try:
        return math.isfinite(float(val))
    except (TypeError, ValueError):
        return False


def _canonicalize_digest_value(val: Any, context: str = "value") -> Any:
    """
    Canonicalize numbers and nested JSON containers for deterministic hashing.
    - Converts -0.0 to 0.0.
    - Rejects NaN, +Inf, and -Inf.
    """
    if isinstance(val, bool) or val is None or isinstance(val, (str, int)):
        return val
    if isinstance(val, float):
        if not math.isfinite(val):
            raise ValueError(f"Non-finite floating-point value ({val}) is prohibited in {context}.")
        return 0.0 if val == 0.0 else float(val)
    if isinstance(val, (list, tuple)):
        return [_canonicalize_digest_value(item, context=f"{context}[{idx}]") for idx, item in enumerate(val)]
    if isinstance(val, dict):
        return {
            str(k): _canonicalize_digest_value(v, context=f"{context}.{k}")
            for k, v in sorted(val.items(), key=lambda kv: str(kv[0]))
        }
    raise ValueError(f"Unsupported type '{type(val).__name__}' in canonical digest {context}.")


def _is_valid_3x3_matrix(mat: Any) -> bool:
    if not isinstance(mat, (list, tuple)) or len(mat) != 3:
        return False
    for row in mat:
        if not isinstance(row, (list, tuple)) or len(row) != 3:
            return False
        if not all(_is_finite_float(cell) for cell in row):
            return False
    return True


def _is_valid_3_vector(vec: Any) -> bool:
    if not isinstance(vec, (list, tuple)) or len(vec) != 3:
        return False
    return all(_is_finite_float(cell) for cell in vec)


def _matrices_equal(mat_a: Any, mat_b: Any, tol: float = 1e-12) -> bool:
    if not (_is_valid_3x3_matrix(mat_a) and _is_valid_3x3_matrix(mat_b)):
        return False
    for r_idx in range(3):
        for c_idx in range(3):
            if not _float_values_equal(float(mat_a[r_idx][c_idx]), float(mat_b[r_idx][c_idx]), tol=tol):
                return False
    return True


def _vectors_equal(vec_a: Any, vec_b: Any, tol: float = 1e-12) -> bool:
    if not (_is_valid_3_vector(vec_a) and _is_valid_3_vector(vec_b)):
        return False
    for idx in range(3):
        if not _float_values_equal(float(vec_a[idx]), float(vec_b[idx]), tol=tol):
            return False
    return True


def _extract_warnings_list(rec: StructuralEvaluationModel) -> List[str]:
    warn_obj = rec.warnings_json
    if warn_obj is None:
        return []
    if isinstance(warn_obj, list):
        return [str(item) for item in warn_obj]
    if isinstance(warn_obj, dict):
        inner = warn_obj.get("warnings")
        if isinstance(inner, list):
            return [str(item) for item in inner]
        return []
    return [str(warn_obj)]


def _build_legacy_baseline_config(
    target_artifact_sha256: str,
    parser: Optional[StructureParser] = None,
    comparator: Optional[StructuralComparator] = None,
) -> Dict[str, Any]:
    active_parser = parser or StructureParser()
    active_comparator = comparator or StructuralComparator()
    aligner = getattr(active_comparator, "aligner", None)
    superimposer = getattr(active_comparator, "superimposer", None)
    return {
        "config_version": EVALUATION_CONFIG_VERSION,
        "tm_score_type": str(getattr(active_comparator, "tm_score_type", EXPECTED_TM_SCORE_TYPE)),
        "alignment_method": str(getattr(aligner, "alignment_method", "global_needleman_wunsch")),
        "alignment_matrix": str(getattr(aligner, "matrix_name", "BLOSUM62")),
        "gap_open_score": float(getattr(aligner, "gap_open_score", -10.0)),
        "gap_extend_score": float(getattr(aligner, "gap_extend_score", -0.5)),
        "superposition_method": str(getattr(superimposer, "superposition_method", "kabsch_svd_proper_rotation")),
        "collinearity_threshold": float(getattr(superimposer, "collinearity_threshold", 1e-6)),
        "parser_name": str(getattr(active_parser, "parser_name", "BiotiteStructureParser")),
        "parser_version": str(getattr(active_parser, "parser_version", "2.0.0")),
        "d0_formula": "zhang_skolnick_target_length",
        "min_valid_coordinate_pairs": int(getattr(active_comparator, "min_valid_coordinate_pairs", MIN_VALID_COORDINATE_PAIRS)),
        "coverage_policy": str(getattr(active_comparator, "coverage_policy", "target_and_candidate_resolved_ca")),
        "target_artifact_sha256": target_artifact_sha256.lower(),
        "is_mock": False,
    }


def resolve_target_artifact_path_and_sha256(
    target_structure_id: Optional[str],
    *,
    explicit_path: Optional[Union[str, Path]] = None,
    target_structures_dir: Optional[Union[str, Path]] = None,
) -> Tuple[Optional[Path], Optional[str]]:
    """
    Shared deterministic target structure PDB resolution & SHA-256 verification.

    Checks in priority order:
    1. Explicit path override (fails closed if supplied and missing/empty).
    2. Configured `target_structures_dir/{target_structure_id}.pdb` (when supplied and exists).
    3. Active `structure_service.get_structure(target_structure_id)` path.
    4. Fallback `tmp/uploads/{target_structure_id}.pdb`.
    """
    if explicit_path is not None:
        cand_path = Path(explicit_path)
        if not cand_path.exists() or not cand_path.is_file():
            return None, None
        try:
            raw_bytes = cand_path.read_bytes()
        except Exception:
            return None, None
        if not raw_bytes:
            return None, None
        return cand_path, hashlib.sha256(raw_bytes).hexdigest().lower()

    if not target_structure_id or not str(target_structure_id).strip():
        return None, None
    clean_tid = str(target_structure_id).strip()

    candidates: List[Path] = []
    if target_structures_dir is not None:
        candidates.append(Path(target_structures_dir) / f"{clean_tid}.pdb")

    try:
        from backend.services.structure_service import structure_service

        meta = structure_service.get_structure(clean_tid)
        if isinstance(meta, str) and meta.strip():
            candidates.append(Path(meta.strip()))
        elif meta is not None and getattr(meta, "file_path", None):
            candidates.append(Path(meta.file_path))
    except Exception:
        pass

    candidates.append(Path("tmp/uploads") / f"{clean_tid}.pdb")

    seen: Set[str] = set()
    for path_obj in candidates:
        key = str(path_obj)
        if key in seen:
            continue
        seen.add(key)
        if path_obj.exists() and path_obj.is_file():
            try:
                raw_bytes = path_obj.read_bytes()
            except Exception:
                return None, None
            if not raw_bytes:
                return None, None
            return path_obj, hashlib.sha256(raw_bytes).hexdigest().lower()

    return None, None


def compute_group_digest_sha256(
    *,
    generation_id: str,
    candidate_id: str,
    prediction_id: str,
    target_structure_id: str,
    target_chain_id: str,
    artifact_sha256: str,
    target_artifact_sha256: str,
    reconciled_evaluation_ids: Sequence[str],
    canonical_evaluation_id: str,
    classification: str,
    verified_evaluation_config: Dict[str, Any],
    reference_eval: StructuralEvaluationModel,
    revision_number: int = 1,
    supersedes_reconciliation_id: Optional[str] = None,
) -> str:
    """
    Compute deterministic SHA-256 digest binding the identity group, revision position,
    sorted evaluation IDs, canonical evaluation, classification, config, and metrics.

    Canonicalizes -0.0 -> 0.0 and rejects NaN / +/-Inf anywhere in numeric inputs.
    """
    if isinstance(revision_number, bool) or not isinstance(revision_number, int) or revision_number < 1:
        raise ValueError(f"Invalid revision_number '{revision_number}' for group digest.")
    if revision_number == 1 and supersedes_reconciliation_id is not None:
        raise ValueError("Revision 1 cannot reference a superseded reconciliation ID in digest.")
    if revision_number > 1 and (not isinstance(supersedes_reconciliation_id, str) or not supersedes_reconciliation_id.strip()):
        raise ValueError("Revisions > 1 must include non-empty supersedes_reconciliation_id in digest.")

    sorted_eval_ids = sorted(str(eid) for eid in reconciled_evaluation_ids)

    raw_metrics = {
        "ca_rmsd_angstrom": _canonicalize_digest_value(float(reference_eval.ca_rmsd_angstrom), "ca_rmsd_angstrom")
        if _is_finite_float(reference_eval.ca_rmsd_angstrom)
        else _canonicalize_digest_value(reference_eval.ca_rmsd_angstrom, "ca_rmsd_angstrom"),
        "fixed_alignment_tm_score": _canonicalize_digest_value(
            float(reference_eval.fixed_alignment_tm_score), "fixed_alignment_tm_score"
        )
        if _is_finite_float(reference_eval.fixed_alignment_tm_score)
        else _canonicalize_digest_value(reference_eval.fixed_alignment_tm_score, "fixed_alignment_tm_score"),
        "tm_score_type": str(reference_eval.tm_score_type),
        "d0_angstrom": _canonicalize_digest_value(float(reference_eval.d0_angstrom), "d0_angstrom")
        if _is_finite_float(reference_eval.d0_angstrom)
        else _canonicalize_digest_value(reference_eval.d0_angstrom, "d0_angstrom"),
        "valid_coordinate_pair_count": int(reference_eval.valid_coordinate_pair_count),
        "target_coordinate_coverage": _canonicalize_digest_value(
            float(reference_eval.target_coordinate_coverage), "target_coordinate_coverage"
        )
        if _is_finite_float(reference_eval.target_coordinate_coverage)
        else _canonicalize_digest_value(reference_eval.target_coordinate_coverage, "target_coordinate_coverage"),
        "candidate_coordinate_coverage": _canonicalize_digest_value(
            float(reference_eval.candidate_coordinate_coverage), "candidate_coordinate_coverage"
        )
        if _is_finite_float(reference_eval.candidate_coordinate_coverage)
        else _canonicalize_digest_value(reference_eval.candidate_coordinate_coverage, "candidate_coordinate_coverage"),
        "geometry_valid": bool(reference_eval.geometry_valid),
        "sequence_identity": (
            _canonicalize_digest_value(float(reference_eval.sequence_identity), "sequence_identity")
            if reference_eval.sequence_identity is not None and _is_finite_float(reference_eval.sequence_identity)
            else _canonicalize_digest_value(reference_eval.sequence_identity, "sequence_identity")
        ),
        "rotation_matrix": _canonicalize_digest_value(
            [[float(x) for x in row] for row in reference_eval.rotation_matrix], "rotation_matrix"
        ),
        "translation_vector": _canonicalize_digest_value(
            [float(x) for x in reference_eval.translation_vector], "translation_vector"
        ),
        "warnings": _extract_warnings_list(reference_eval),
    }
    if raw_metrics["ca_rmsd_angstrom"] is None or raw_metrics["fixed_alignment_tm_score"] is None or raw_metrics["d0_angstrom"] is None:
        raise ValueError("Required scientific metrics cannot be None in group digest.")

    payload = {
        "generation_id": str(generation_id),
        "candidate_id": str(candidate_id),
        "prediction_id": str(prediction_id),
        "target_structure_id": str(target_structure_id),
        "target_chain_id": str(target_chain_id),
        "revision_number": int(revision_number),
        "supersedes_reconciliation_id": str(supersedes_reconciliation_id) if supersedes_reconciliation_id else None,
        "artifact_sha256": str(artifact_sha256).lower(),
        "target_artifact_sha256": str(target_artifact_sha256).lower(),
        "reconciled_evaluation_ids": sorted_eval_ids,
        "canonical_evaluation_id": str(canonical_evaluation_id),
        "classification": str(classification),
        "verified_evaluation_config": _canonicalize_digest_value(verified_evaluation_config, "verified_evaluation_config"),
        "canonical_metrics": raw_metrics,
    }
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest().lower()


def _validate_audit_actor_and_reason(operator_id: Any, audit_reason: Any) -> Tuple[str, str]:
    """Strictly validate audit actor and justification strings."""
    if not isinstance(operator_id, str):
        raise ValueError("operator_id must be a string.")
    if not isinstance(audit_reason, str):
        raise ValueError("audit_reason must be a string.")

    if any(ord(ch) < 32 or ord(ch) == 127 for ch in operator_id):
        raise ValueError("operator_id must not contain control characters.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in audit_reason):
        raise ValueError("audit_reason must not contain control characters.")

    op_clean = operator_id.strip()
    reason_clean = audit_reason.strip()
    if not op_clean:
        raise ValueError("operator_id must be a non-empty string.")
    if len(op_clean) > MAX_OPERATOR_ID_LENGTH:
        raise ValueError(f"operator_id exceeds maximum length of {MAX_OPERATOR_ID_LENGTH} characters.")
    if not reason_clean:
        raise ValueError("audit_reason must be a non-empty string.")
    if len(reason_clean) < MIN_AUDIT_REASON_LENGTH:
        raise ValueError(f"audit_reason must be a meaningful explanation (at least {MIN_AUDIT_REASON_LENGTH} characters).")
    return op_clean, reason_clean


def begin_reconciliation_write_transaction(session: Session) -> None:
    """
    Explicitly start a SQLite BEGIN IMMEDIATE write transaction on an idle session
    for callers batching multiple reconciliation appends atomically.

    Raises ReconciliationTransactionError if an unowned transaction is already active,
    or ReconciliationConcurrencyError if SQLite lock acquisition fails/times out.
    """
    bind = session.get_bind()
    if bind is None or bind.dialect.name != "sqlite":
        return

    if session.in_transaction():
        if session.get_transaction() is session.info.get(_WRITE_TX_INFO_KEY):
            return
        raise ReconciliationTransactionError(
            "Session already has an active unowned transaction; commit or roll back before starting a write-locked reconciliation transaction."
        )

    try:
        session.execute(text("BEGIN IMMEDIATE"))
        bt = session.execute(text("PRAGMA busy_timeout")).scalar()
        if bt is None or int(bt) <= 0:
            session.execute(text(f"PRAGMA busy_timeout = {DEFAULT_SQLITE_BUSY_TIMEOUT_MS}"))
        session.info[_WRITE_TX_INFO_KEY] = session.get_transaction()
    except OperationalError as op_err:
        if session.in_transaction():
            session.rollback()
        raise ReconciliationConcurrencyError(
            f"Failed to acquire SQLite BEGIN IMMEDIATE write lock for reconciliation: {op_err}"
        ) from op_err


def _validate_single_evaluated_record_basics(
    rec: StructuralEvaluationModel,
    expected_candidate_id: str,
    expected_prediction_id: str,
    expected_target_structure_id: str,
    expected_target_chain_id: str,
) -> Optional[Tuple[str, str]]:
    """Validate identity, completion status, non-mock provenance, bounds, and artifact bytes."""
    eid = rec.evaluation_id
    if rec.evaluation_status != "evaluated":
        return "INVALID_EVALUATION_STATUS", f"Evaluation '{eid}' has status '{rec.evaluation_status}', expected 'evaluated'."
    if (
        rec.candidate_id != expected_candidate_id
        or rec.prediction_id != expected_prediction_id
        or rec.target_structure_id != expected_target_structure_id
        or rec.target_chain_id != expected_target_chain_id
    ):
        return "EVALUATION_IDENTITY_MISMATCH", f"Evaluation '{eid}' does not match expected identity group."
    if rec.is_mock:
        return "MOCK_EVALUATION_NOT_ALLOWED", f"Evaluation '{eid}' is flagged as mock."
    if (rec.error_message and rec.error_message.strip()) or (rec.skip_reason and rec.skip_reason.strip()):
        return "EVALUATION_HAS_ERROR_OR_SKIP_REASON", f"Evaluation '{eid}' contains unexpected error/skip reason."
    if not rec.geometry_valid:
        return "INVALID_KABSCH_GEOMETRY", f"Evaluation '{eid}' does not have valid Kabsch geometry."
    if rec.valid_coordinate_pair_count is None or int(rec.valid_coordinate_pair_count) < MIN_VALID_COORDINATE_PAIRS:
        return "INSUFFICIENT_COORDINATE_PAIRS", f"Evaluation '{eid}' has fewer than {MIN_VALID_COORDINATE_PAIRS} valid C-alpha pairs."
    if not _is_finite_float(rec.ca_rmsd_angstrom) or float(rec.ca_rmsd_angstrom) < 0.0:
        return "INVALID_RMSD_METRIC", f"Evaluation '{eid}' has invalid C-alpha RMSD."
    if not _is_finite_float(rec.fixed_alignment_tm_score) or not (0.0 <= float(rec.fixed_alignment_tm_score) <= 1.0):
        return "INVALID_TM_SCORE_METRIC", f"Evaluation '{eid}' has invalid fixed-alignment TM-like score."
    if not _is_finite_float(rec.d0_angstrom) or float(rec.d0_angstrom) <= 0.0:
        return "INVALID_D0_METRIC", f"Evaluation '{eid}' has missing or non-positive d0_angstrom."
    if not _is_finite_float(rec.target_coordinate_coverage) or not (0.0 <= float(rec.target_coordinate_coverage) <= 1.0):
        return "INVALID_COVERAGE_METRIC", f"Evaluation '{eid}' has invalid target_coordinate_coverage."
    if not _is_finite_float(rec.candidate_coordinate_coverage) or not (0.0 <= float(rec.candidate_coordinate_coverage) <= 1.0):
        return "INVALID_COVERAGE_METRIC", f"Evaluation '{eid}' has invalid candidate_coordinate_coverage."
    if rec.sequence_identity is not None and (not _is_finite_float(rec.sequence_identity) or not (0.0 <= float(rec.sequence_identity) <= 1.0)):
        return "INVALID_SEQUENCE_IDENTITY", f"Evaluation '{eid}' has invalid sequence_identity."
    if rec.tm_score_type != EXPECTED_TM_SCORE_TYPE:
        return "INVALID_TM_SCORE_TYPE", f"Evaluation '{eid}' has tm_score_type '{rec.tm_score_type}', expected '{EXPECTED_TM_SCORE_TYPE}'."
    if not _is_valid_3x3_matrix(rec.rotation_matrix) or not _is_valid_3_vector(rec.translation_vector):
        return "INVALID_TRANSFORM_METADATA", f"Evaluation '{eid}' has invalid rotation_matrix or translation_vector."
    if not _is_valid_sha256_hex(rec.artifact_sha256):
        return "MISSING_OR_INVALID_ARTIFACT_SHA256", f"Evaluation '{eid}' has invalid artifact_sha256."
    if rec.artifact_bytes is None or len(rec.artifact_bytes) == 0:
        return "MISSING_ARTIFACT_BYTES", f"Evaluation '{eid}' is missing persisted artifact_bytes."
    if not rec.verify_artifact_integrity():
        return "ARTIFACT_INTEGRITY_FAILED", f"Evaluation '{eid}' failed artifact byte SHA-256 integrity verification."
    return None


def _check_group_metrics_and_artifacts_equivalent(
    evaluated_recs: List[StructuralEvaluationModel],
    expected_candidate_sha256: Optional[str] = None,
) -> Optional[Tuple[str, str]]:
    """Verify exact artifact-byte, hash, scientific metric, transform, and warning equality across records."""
    if len(evaluated_recs) < 2:
        return "INSUFFICIENT_DUPLICATE_EVALUATIONS", "At least 2 evaluated records are required."

    ref = evaluated_recs[0]
    ref_sha = (ref.artifact_sha256 or "").lower()
    if expected_candidate_sha256 and ref_sha != expected_candidate_sha256.lower():
        return (
            "PREDICTION_ARTIFACT_SHA256_MISMATCH",
            f"Evaluation artifact SHA-256 '{ref_sha}' does not match prediction SHA-256 '{expected_candidate_sha256.lower()}'.",
        )

    if not EvaluationService._records_scientifically_equivalent(evaluated_recs):
        return (
            "SCIENTIFIC_METRIC_MISMATCH",
            "Duplicate structural evaluation records diverge on scientific metrics, coverage, geometry, or transforms.",
        )

    ref_warnings = _extract_warnings_list(ref)
    for other in evaluated_recs[1:]:
        if other.artifact_bytes != ref.artifact_bytes:
            return (
                "ARTIFACT_BYTES_MISMATCH",
                f"Evaluation '{other.evaluation_id}' artifact_bytes differ from '{ref.evaluation_id}'.",
            )
        if not _matrices_equal(ref.rotation_matrix, other.rotation_matrix) or not _vectors_equal(
            ref.translation_vector, other.translation_vector
        ):
            return (
                "TRANSFORM_MISMATCH",
                f"Evaluation '{other.evaluation_id}' rigid-body transform diverges from '{ref.evaluation_id}'.",
            )
        if _extract_warnings_list(other) != ref_warnings:
            return (
                "WARNINGS_MISMATCH",
                f"Evaluation '{other.evaluation_id}' comparison warnings differ from '{ref.evaluation_id}'.",
            )
    return None


def _inspect_scv_anchors(
    session: Session,
    generation_id: str,
    candidate_id: str,
    prediction_id: str,
    target_structure_id: str,
    target_chain_id: str,
    candidate_pdb_sha256: str,
    sequence_sha256: Optional[str],
    evaluated_ids: Set[str],
) -> Tuple[Optional[StructuralCandidateVerificationModel], Optional[Tuple[str, str]]]:
    """Inspect structural_candidate_verifications anchor rows for strict agreement."""
    scv_stmt = (
        select(StructuralCandidateVerificationModel)
        .where(
            StructuralCandidateVerificationModel.generation_id == generation_id,
            StructuralCandidateVerificationModel.candidate_id == candidate_id,
        )
        .order_by(StructuralCandidateVerificationModel.verification_id.asc())
    )
    scv_rows = list(session.scalars(scv_stmt.execution_options(populate_existing=True)).all())
    if not scv_rows:
        return None, None

    failed_rows = [r for r in scv_rows if r.verification_status != "verified" or not bool(r.is_verified)]
    if failed_rows:
        return None, (
            "PROVENANCE_ANCHOR_INVALID",
            f"Persisted candidate verification '{failed_rows[0].verification_id}' is not verified (status='{failed_rows[0].verification_status}').",
        )

    anchor_eval_ids = {r.structural_evaluation_id for r in scv_rows}
    if len(anchor_eval_ids) > 1:
        return None, (
            "CONFLICTING_PROVENANCE_ANCHORS",
            f"Multiple structural_candidate_verifications rows reference conflicting structural_evaluation_ids: {sorted(anchor_eval_ids)}.",
        )

    primary = scv_rows[0]
    for row in scv_rows:
        if row.prediction_id != prediction_id:
            return None, (
                "PROVENANCE_ANCHOR_PREDICTION_MISMATCH",
                f"SCV anchor '{row.verification_id}' prediction_id '{row.prediction_id}' != '{prediction_id}'.",
            )
        if row.target_structure_id != target_structure_id or row.target_chain_id != target_chain_id:
            return None, (
                "PROVENANCE_ANCHOR_TARGET_MISMATCH",
                f"SCV anchor '{row.verification_id}' target '{row.target_structure_id}:{row.target_chain_id}' != '{target_structure_id}:{target_chain_id}'.",
            )
        if (row.candidate_pdb_sha256 or "").lower() != candidate_pdb_sha256.lower():
            return None, (
                "PROVENANCE_ANCHOR_PDB_SHA256_MISMATCH",
                f"SCV anchor '{row.verification_id}' candidate_pdb_sha256 does not match evaluation artifact_sha256.",
            )
        if sequence_sha256 and (row.sequence_sha256 or "").lower() != sequence_sha256.lower():
            return None, (
                "PROVENANCE_ANCHOR_SEQ_SHA256_MISMATCH",
                f"SCV anchor '{row.verification_id}' sequence_sha256 does not match candidate sequence_sha256.",
            )
        if row.structural_evaluation_id not in evaluated_ids:
            return None, (
                "PROVENANCE_ANCHOR_EVAL_NOT_IN_GROUP",
                f"SCV anchor '{row.verification_id}' structural_evaluation_id '{row.structural_evaluation_id}' is not in the duplicate evaluation set.",
            )

    return primary, None


def _inspect_reconciliation_chain(
    session: Session,
    *,
    generation_id: str,
    candidate_id: str,
    prediction_id: str,
    target_structure_id: str,
    target_chain_id: str,
) -> Tuple[List[StructuralEvaluationReconciliationModel], Optional[Tuple[str, str]]]:
    """
    Validate all reconciliation rows for one scientific identity as a strictly
    linear, unbranched, acyclic, contiguous revision chain:
      revision 1 -> revision 2 -> ... -> current head
    """
    rows = list(
        session.scalars(
            select(StructuralEvaluationReconciliationModel)
            .where(
                StructuralEvaluationReconciliationModel.generation_id == generation_id,
                StructuralEvaluationReconciliationModel.candidate_id == candidate_id,
                StructuralEvaluationReconciliationModel.prediction_id == prediction_id,
                StructuralEvaluationReconciliationModel.target_structure_id == target_structure_id,
                StructuralEvaluationReconciliationModel.target_chain_id == target_chain_id,
            )
            .order_by(
                StructuralEvaluationReconciliationModel.revision_number.asc(),
                StructuralEvaluationReconciliationModel.reconciliation_id.asc(),
            )
            .execution_options(populate_existing=True)
        ).all()
    )

    if not rows:
        return [], None

    by_id: Dict[str, StructuralEvaluationReconciliationModel] = {r.reconciliation_id: r for r in rows}
    group_ids = set(by_id.keys())

    # Reject any row outside this identity group pointing into this chain
    external_children = list(
        session.scalars(
            select(StructuralEvaluationReconciliationModel)
            .where(StructuralEvaluationReconciliationModel.supersedes_reconciliation_id.in_(list(group_ids)))
            .execution_options(populate_existing=True)
        ).all()
    )
    for ext_child in external_children:
        if ext_child.reconciliation_id not in group_ids:
            return [], (
                "CROSS_IDENTITY_SUPERSESSION",
                f"Reconciliation '{ext_child.reconciliation_id}' supersedes a revision from a different scientific identity.",
            )

    # Individual row invariants & duplicate revision numbers
    seen_rev_nums: Set[int] = set()
    children_map: Dict[Optional[str], List[StructuralEvaluationReconciliationModel]] = {}
    for row in rows:
        if row.supersedes_reconciliation_id == row.reconciliation_id:
            return [], (
                "SELF_SUPERSESSION",
                f"Reconciliation '{row.reconciliation_id}' cannot supersede itself.",
            )
        if row.revision_number < 1:
            return [], (
                "INVALID_REVISION_NUMBER",
                f"Reconciliation '{row.reconciliation_id}' has invalid revision_number={row.revision_number}.",
            )
        if row.revision_number in seen_rev_nums:
            return [], (
                "DUPLICATE_REVISION_NUMBER",
                f"Duplicate revision_number={row.revision_number} found for identity group.",
            )
        seen_rev_nums.add(row.revision_number)

        if row.classification not in VALID_RECONCILIATION_CLASSIFICATIONS:
            return [], (
                "INVALID_RECONCILIATION_CLASSIFICATION",
                f"Reconciliation '{row.reconciliation_id}' has unsupported classification '{row.classification}'.",
            )
        if (
            not _is_valid_sha256_hex(row.artifact_sha256)
            or not _is_valid_sha256_hex(row.target_artifact_sha256)
            or not _is_valid_sha256_hex(row.group_digest_sha256)
        ):
            return [], (
                "INVALID_LEDGER_SHA256",
                f"Reconciliation '{row.reconciliation_id}' has invalid SHA-256 digests.",
            )
        ids_raw = row.reconciled_evaluation_ids
        if (
            not isinstance(ids_raw, list)
            or len(ids_raw) < 2
            or len(ids_raw) != row.reconciled_count
            or len(set(ids_raw)) != len(ids_raw)
        ):
            return [], (
                "INVALID_RECONCILIATION_EVAL_SET",
                f"Reconciliation '{row.reconciliation_id}' has malformed or duplicate reconciled_evaluation_ids.",
            )
        if row.canonical_evaluation_id not in set(str(x) for x in ids_raw):
            return [], (
                "CANONICAL_EVALUATION_NOT_IN_SET",
                f"Reconciliation '{row.reconciliation_id}' canonical_evaluation_id is absent from reconciled_evaluation_ids.",
            )

        parent_id = row.supersedes_reconciliation_id
        if parent_id is not None and parent_id not in by_id:
            return [], (
                "CROSS_IDENTITY_OR_MISSING_SUPERSESSION",
                f"Reconciliation '{row.reconciliation_id}' references missing or foreign parent '{parent_id}'.",
            )
        children_map.setdefault(parent_id, []).append(row)

    roots = children_map.get(None, [])
    if not roots:
        return [], (
            "MISSING_RECONCILIATION_ROOT",
            "Reconciliation chain has no root revision (supersedes_reconciliation_id IS NULL).",
        )
    if len(roots) > 1:
        return [], (
            "MULTIPLE_RECONCILIATION_ROOTS",
            f"Reconciliation chain has {len(roots)} root revisions; expected exactly 1.",
        )

    root = roots[0]
    if root.revision_number != 1:
        return [], (
            "INVALID_ROOT_REVISION_NUMBER",
            f"Root reconciliation '{root.reconciliation_id}' must have revision_number=1, found {root.revision_number}.",
        )

    ordered: List[StructuralEvaluationReconciliationModel] = []
    visited: Set[str] = set()
    curr: Optional[StructuralEvaluationReconciliationModel] = root

    while curr is not None:
        if curr.reconciliation_id in visited:
            return [], (
                "CYCLE_IN_RECONCILIATION_CHAIN",
                f"Cycle detected at reconciliation '{curr.reconciliation_id}'.",
            )
        visited.add(curr.reconciliation_id)
        if ordered:
            prev = ordered[-1]
            if curr.revision_number != prev.revision_number + 1:
                return [], (
                    "REVISION_GAP_OR_ORDER_ERROR",
                    f"Revision '{curr.reconciliation_id}' has revision_number={curr.revision_number}, expected {prev.revision_number + 1}.",
                )
            if curr.canonical_evaluation_id != prev.canonical_evaluation_id:
                return [], (
                    "CANONICAL_EVALUATION_DRIFT_ACROSS_REVISIONS",
                    f"Revision '{curr.reconciliation_id}' changed canonical_evaluation_id from '{prev.canonical_evaluation_id}' to '{curr.canonical_evaluation_id}'.",
                )
            if (
                curr.artifact_sha256.lower() != prev.artifact_sha256.lower()
                or curr.target_artifact_sha256.lower() != prev.target_artifact_sha256.lower()
            ):
                return [], (
                    "ARTIFACT_IDENTITY_DRIFT_ACROSS_REVISIONS",
                    f"Revision '{curr.reconciliation_id}' altered candidate or target artifact SHA-256.",
                )
            if (curr.provenance_anchor_verification_id or None) != (prev.provenance_anchor_verification_id or None):
                return [], (
                    "PROVENANCE_ANCHOR_DRIFT_ACROSS_REVISIONS",
                    f"Revision '{curr.reconciliation_id}' altered provenance_anchor_verification_id.",
                )
            prev_ids = set(str(x) for x in prev.reconciled_evaluation_ids)
            curr_ids = set(str(x) for x in curr.reconciled_evaluation_ids)
            if not (prev_ids < curr_ids):
                return [], (
                    "NON_SUPERSET_REVISION_EXPANSION",
                    f"Revision '{curr.reconciliation_id}' evaluation ID set is not a strict superset of '{prev.reconciliation_id}'.",
                )
        ordered.append(curr)

        next_children = children_map.get(curr.reconciliation_id, [])
        if len(next_children) > 1:
            return [], (
                "FORKED_RECONCILIATION_CHAIN",
                f"Revision '{curr.reconciliation_id}' has {len(next_children)} successors; branching is prohibited.",
            )
        curr = next_children[0] if next_children else None

    if len(visited) != len(rows):
        return [], (
            "DISCONNECTED_RECONCILIATION_CHAIN",
            "Reconciliation rows contain disconnected cycles or unreachable revisions.",
        )

    return ordered, None


class StructuralReconciliationService:
    """Coordinates read-only verification, transaction-safe revisioned appends, and downstream resolution."""

    def verify_reconciliation_group(
        self,
        session: Session,
        *,
        generation_id: str,
        candidate_id: str,
        prediction_id: str,
        target_structure_id: str,
        target_chain_id: str,
        evaluation_ids: Optional[Sequence[str]] = None,
        target_structure_path: Optional[Union[str, Path]] = None,
        target_structures_dir: Optional[Union[str, Path]] = None,
        allow_legacy_recomputation: bool = True,
        canonical_evaluation_id: Optional[str] = None,
        provenance_anchor_verification_id: Optional[str] = None,
        revision_number: int = 1,
        supersedes_reconciliation_id: Optional[str] = None,
    ) -> ReconciliationVerificationResult:
        """
        Strictly verify whether a duplicate structural evaluation identity group is
        cryptographically, scientifically, and provenance-wise equivalent and reconcilable.

        This method is read-only and never modifies existing evaluations, rankings, or ledger rows.
        """
        gen_clean = (generation_id or "").strip()
        cand_clean = (candidate_id or "").strip()
        pred_clean = (prediction_id or "").strip()
        tgt_id_clean = (target_structure_id or "").strip()
        tgt_chain_clean = (target_chain_id or "").strip()

        verified_checks: List[str] = []
        failure_reasons: List[str] = []
        failure_codes: List[str] = []

        def _fail(code: str, reason: str, **extra: Any) -> ReconciliationVerificationResult:
            return ReconciliationVerificationResult(
                is_valid=False,
                generation_id=gen_clean,
                candidate_id=extra.get("canonical_cid", cand_clean),
                prediction_id=pred_clean,
                target_structure_id=tgt_id_clean,
                target_chain_id=tgt_chain_clean,
                revision_number=revision_number,
                supersedes_reconciliation_id=supersedes_reconciliation_id,
                artifact_sha256=extra.get("artifact_sha256"),
                target_artifact_sha256=extra.get("target_artifact_sha256"),
                canonical_evaluation_id=None,
                reconciled_evaluation_ids=extra.get("reconciled_evaluation_ids", []),
                reconciled_count=len(extra.get("reconciled_evaluation_ids", [])),
                group_digest_sha256=None,
                classification=None,
                verified_evaluation_config=None,
                provenance_anchor_verification_id=extra.get("anchor_id"),
                verified_checks=verified_checks,
                failure_reasons=[reason],
                failure_codes=[code],
                verification_summary={"status": "rejected", "failure_code": code, "failure_reason": reason},
            )

        if not all([gen_clean, cand_clean, pred_clean, tgt_id_clean, tgt_chain_clean]):
            return _fail(
                "INVALID_IDENTITY_PARAMETERS",
                "All identity parameters (generation, candidate, prediction, target structure, target chain) must be non-empty.",
            )

        cand_model = session.get(CandidateModel, cand_clean)
        if cand_model is None:
            return _fail("CANDIDATE_NOT_FOUND", f"Candidate '{cand_clean}' does not exist.")
        canonical_cid = cand_model.candidate_id

        gen_link = session.scalars(
            select(GenerationCandidateModel).where(
                GenerationCandidateModel.generation_id == gen_clean,
                GenerationCandidateModel.candidate_id == canonical_cid,
            )
        ).first()
        if gen_link is None:
            return _fail(
                "CANDIDATE_NOT_IN_GENERATION",
                f"Candidate '{canonical_cid}' is not a member of generation '{gen_clean}'.",
                canonical_cid=canonical_cid,
            )
        verified_checks.append("GENERATION_MEMBERSHIP_VERIFIED")

        pred_model = session.scalars(
            select(StructurePredictionModel)
            .where(StructurePredictionModel.prediction_id == pred_clean)
            .execution_options(populate_existing=True)
        ).first()
        if pred_model is None:
            return _fail("PREDICTION_NOT_FOUND", f"Prediction '{pred_clean}' not found.", canonical_cid=canonical_cid)
        if pred_model.candidate_id != canonical_cid:
            return _fail(
                "PREDICTION_CANDIDATE_MISMATCH",
                f"Prediction '{pred_clean}' belongs to '{pred_model.candidate_id}', not '{canonical_cid}'.",
                canonical_cid=canonical_cid,
            )
        if pred_model.status != "completed":
            return _fail(
                "PREDICTION_NOT_COMPLETED",
                f"Prediction '{pred_clean}' status is '{pred_model.status}', expected 'completed'.",
                canonical_cid=canonical_cid,
            )
        if pred_model.is_mock:
            return _fail("MOCK_PREDICTION_NOT_ALLOWED", f"Prediction '{pred_clean}' is flagged as mock.", canonical_cid=canonical_cid)
        if isinstance(pred_model.execution_metadata, dict):
            meta_gen = pred_model.execution_metadata.get("generation_id")
            if meta_gen is not None and str(meta_gen).strip() != gen_clean:
                return _fail(
                    "PREDICTION_GENERATION_MISMATCH",
                    f"Prediction '{pred_clean}' generation metadata '{meta_gen}' != '{gen_clean}'.",
                    canonical_cid=canonical_cid,
                )
        if not _is_valid_sha256_hex(pred_model.structure_file_sha256):
            return _fail(
                "MISSING_OR_INVALID_PREDICTION_SHA256",
                f"Prediction '{pred_clean}' lacks a valid 64-hex structure_file_sha256.",
                canonical_cid=canonical_cid,
            )
        pred_sha = pred_model.structure_file_sha256.lower()
        verified_checks.append("PREDICTION_OWNERSHIP_VERIFIED")

        eval_stmt = (
            select(StructuralEvaluationModel)
            .where(
                StructuralEvaluationModel.candidate_id == canonical_cid,
                StructuralEvaluationModel.prediction_id == pred_clean,
                StructuralEvaluationModel.target_structure_id == tgt_id_clean,
                StructuralEvaluationModel.target_chain_id == tgt_chain_clean,
            )
            .order_by(StructuralEvaluationModel.evaluation_id.asc())
            .execution_options(populate_existing=True)
        )
        all_group_evals = list(session.scalars(eval_stmt).all())
        evaluated_recs = [r for r in all_group_evals if r.evaluation_status == "evaluated"]
        sorted_eval_ids = sorted(r.evaluation_id for r in evaluated_recs)

        if len(evaluated_recs) < 2:
            return _fail(
                "INSUFFICIENT_DUPLICATE_EVALUATIONS",
                f"Found {len(evaluated_recs)} evaluated record(s) for identity group; at least 2 are required for reconciliation.",
                canonical_cid=canonical_cid,
                reconciled_evaluation_ids=sorted_eval_ids,
            )

        if evaluation_ids is not None:
            requested_ids = [str(x).strip() for x in evaluation_ids]
            if len(requested_ids) != len(set(requested_ids)):
                return _fail(
                    "DUPLICATE_EVALUATION_IDS_INPUT",
                    "Requested evaluation_ids list contains duplicate entries.",
                    canonical_cid=canonical_cid,
                    reconciled_evaluation_ids=sorted_eval_ids,
                )
            if set(requested_ids) != set(sorted_eval_ids):
                return _fail(
                    "EVALUATION_SET_MISMATCH",
                    f"Requested evaluation IDs {sorted(requested_ids)} do not match the full persisted evaluated set {sorted_eval_ids}.",
                    canonical_cid=canonical_cid,
                    reconciled_evaluation_ids=sorted_eval_ids,
                )

        for rec in evaluated_recs:
            err = _validate_single_evaluated_record_basics(
                rec=rec,
                expected_candidate_id=canonical_cid,
                expected_prediction_id=pred_clean,
                expected_target_structure_id=tgt_id_clean,
                expected_target_chain_id=tgt_chain_clean,
            )
            if err is not None:
                return _fail(err[0], err[1], canonical_cid=canonical_cid, reconciled_evaluation_ids=sorted_eval_ids)
        verified_checks.append("EVALUATION_RECORDS_VALIDITY_VERIFIED")

        eq_err = _check_group_metrics_and_artifacts_equivalent(
            evaluated_recs=evaluated_recs,
            expected_candidate_sha256=pred_sha,
        )
        if eq_err is not None:
            return _fail(eq_err[0], eq_err[1], canonical_cid=canonical_cid, reconciled_evaluation_ids=sorted_eval_ids)

        cand_bytes = evaluated_recs[0].artifact_bytes
        cand_sha = evaluated_recs[0].artifact_sha256.lower()
        verified_checks.append("ARTIFACT_BYTES_AND_METRICS_EQUIVALENT")

        parser = StructureParser()
        try:
            cand_struct_record = parser.parse(
                file_input=cand_bytes,
                structure_id=canonical_cid,
                candidate_sequence=cand_model.sequence_text,
                is_mock=False,
            )
        except Exception as parse_err:
            return _fail(
                "CANDIDATE_PDB_PARSE_FAILED",
                f"Failed to parse persisted candidate PDB artifact bytes: {parse_err}",
                canonical_cid=canonical_cid,
                artifact_sha256=cand_sha,
                reconciled_evaluation_ids=sorted_eval_ids,
            )
        if cand_struct_record.metadata.is_mock:
            return _fail(
                "MOCK_CANDIDATE_PDB_DETECTED",
                "Parsed candidate PDB artifact is flagged as mock.",
                canonical_cid=canonical_cid,
                artifact_sha256=cand_sha,
                reconciled_evaluation_ids=sorted_eval_ids,
            )
        if (cand_struct_record.metadata.source_file_sha256 or "").lower() != cand_sha:
            return _fail(
                "CANDIDATE_PARSE_SHA256_MISMATCH",
                "Parsed candidate structure SHA-256 diverged from persisted artifact_sha256.",
                canonical_cid=canonical_cid,
                artifact_sha256=cand_sha,
                reconciled_evaluation_ids=sorted_eval_ids,
            )
        if (cand_struct_record.extracted_sequence or "").strip().upper() != (cand_model.sequence_text or "").strip().upper():
            return _fail(
                "CANDIDATE_SEQUENCE_CONCORDANCE_MISMATCH",
                "Candidate PDB extracted sequence does not match persisted candidate sequence.",
                canonical_cid=canonical_cid,
                artifact_sha256=cand_sha,
                reconciled_evaluation_ids=sorted_eval_ids,
            )
        verified_checks.append("CANDIDATE_SEQUENCE_CONCORDANCE_VERIFIED")

        resolved_target_path, target_sha = resolve_target_artifact_path_and_sha256(
            tgt_id_clean,
            explicit_path=target_structure_path,
            target_structures_dir=target_structures_dir,
        )
        if resolved_target_path is None or target_sha is None:
            return _fail(
                "MISSING_TARGET_STRUCTURE_ARTIFACT",
                f"Target structure PDB file for '{tgt_id_clean}' could not be resolved or is empty.",
                canonical_cid=canonical_cid,
                artifact_sha256=cand_sha,
                reconciled_evaluation_ids=sorted_eval_ids,
            )
        target_bytes = resolved_target_path.read_bytes()

        try:
            target_struct_record = parser.parse(
                file_input=target_bytes,
                structure_id=tgt_id_clean,
                chain_id=tgt_chain_clean,
                is_mock=False,
            )
        except Exception as tgt_err:
            return _fail(
                "TARGET_PDB_PARSE_FAILED",
                f"Failed to parse target structure '{tgt_id_clean}' chain '{tgt_chain_clean}': {tgt_err}",
                canonical_cid=canonical_cid,
                artifact_sha256=cand_sha,
                target_artifact_sha256=target_sha,
                reconciled_evaluation_ids=sorted_eval_ids,
            )
        if target_struct_record.metadata.is_mock:
            return _fail(
                "MOCK_TARGET_PDB_DETECTED",
                "Target structure PDB is flagged as mock.",
                canonical_cid=canonical_cid,
                artifact_sha256=cand_sha,
                target_artifact_sha256=target_sha,
                reconciled_evaluation_ids=sorted_eval_ids,
            )
        verified_checks.append("TARGET_STRUCTURE_ARTIFACT_VERIFIED")

        extracted_configs = [EvaluationService._extract_record_evaluation_config(r) for r in evaluated_recs]
        has_config_flags = [cfg is not None for cfg in extracted_configs]

        if any(has_config_flags) and not all(has_config_flags):
            return _fail(
                "MIXED_EVALUATION_CONFIG_METADATA",
                "Cannot reconcile mixed group where some evaluations carry evaluation_config and others do not.",
                canonical_cid=canonical_cid,
                artifact_sha256=cand_sha,
                target_artifact_sha256=target_sha,
                reconciled_evaluation_ids=sorted_eval_ids,
            )

        ref_eval = evaluated_recs[0]
        classification: str
        verified_config: Dict[str, Any]

        if all(has_config_flags):
            base_cfg = extracted_configs[0]
            assert base_cfg is not None
            for cfg_other in extracted_configs[1:]:
                assert cfg_other is not None
                if not EvaluationService._configs_equal(cfg_other, base_cfg):
                    return _fail(
                        "EVALUATION_CONFIG_MISMATCH",
                        "Evaluations carry mismatched scientific evaluation_config dictionaries.",
                        canonical_cid=canonical_cid,
                        artifact_sha256=cand_sha,
                        target_artifact_sha256=target_sha,
                        reconciled_evaluation_ids=sorted_eval_ids,
                    )
            cfg_tgt_sha = base_cfg.get("target_artifact_sha256")
            if not _is_valid_sha256_hex(cfg_tgt_sha) or str(cfg_tgt_sha).lower() != target_sha:
                return _fail(
                    "TARGET_ARTIFACT_SHA256_MISMATCH",
                    f"Stored evaluation_config target_artifact_sha256 '{cfg_tgt_sha}' != verified target SHA-256 '{target_sha}'.",
                    canonical_cid=canonical_cid,
                    artifact_sha256=cand_sha,
                    target_artifact_sha256=target_sha,
                    reconciled_evaluation_ids=sorted_eval_ids,
                )
            if bool(base_cfg.get("is_mock", False)):
                return _fail(
                    "MOCK_CONFIG_NOT_ALLOWED",
                    "Stored evaluation_config reports is_mock=True.",
                    canonical_cid=canonical_cid,
                    artifact_sha256=cand_sha,
                    target_artifact_sha256=target_sha,
                    reconciled_evaluation_ids=sorted_eval_ids,
                )
            classification = CLASSIFICATION_EXACT_EQUIVALENCE
            verified_config = json.loads(json.dumps(base_cfg, sort_keys=True))
            verified_checks.append("MODERN_EVALUATION_CONFIG_VERIFIED")
        else:
            if not allow_legacy_recomputation:
                return _fail(
                    "LEGACY_RECOMPUTATION_DISALLOWED",
                    "Legacy records lack evaluation_config and allow_legacy_recomputation=False.",
                    canonical_cid=canonical_cid,
                    artifact_sha256=cand_sha,
                    target_artifact_sha256=target_sha,
                    reconciled_evaluation_ids=sorted_eval_ids,
                )
            comparator = StructuralComparator()
            try:
                recomputed = comparator.compare(
                    target_record=target_struct_record,
                    candidate_record=cand_struct_record,
                    allow_mock=False,
                )
            except Exception as comp_err:
                return _fail(
                    "LEGACY_RECOMPUTATION_FAILED",
                    f"Independent structural comparison recomputation failed: {comp_err}",
                    canonical_cid=canonical_cid,
                    artifact_sha256=cand_sha,
                    target_artifact_sha256=target_sha,
                    reconciled_evaluation_ids=sorted_eval_ids,
                )
            if recomputed.comparison_errors:
                return _fail(
                    "LEGACY_RECOMPUTATION_ERRORS",
                    f"Independent structural recomputation reported errors: {recomputed.comparison_errors}",
                    canonical_cid=canonical_cid,
                    artifact_sha256=cand_sha,
                    target_artifact_sha256=target_sha,
                    reconciled_evaluation_ids=sorted_eval_ids,
                )

            recomp_mismatches: List[str] = []
            if not _float_values_equal(recomputed.ca_rmsd_angstrom, ref_eval.ca_rmsd_angstrom):
                recomp_mismatches.append("ca_rmsd_angstrom")
            if not _float_values_equal(recomputed.fixed_alignment_tm_score, ref_eval.fixed_alignment_tm_score):
                recomp_mismatches.append("fixed_alignment_tm_score")
            if not _float_values_equal(recomputed.d0_angstrom, ref_eval.d0_angstrom):
                recomp_mismatches.append("d0_angstrom")
            if not _float_values_equal(recomputed.sequence_identity, ref_eval.sequence_identity):
                recomp_mismatches.append("sequence_identity")
            if not _float_values_equal(recomputed.target_coordinate_coverage, ref_eval.target_coordinate_coverage):
                recomp_mismatches.append("target_coordinate_coverage")
            if not _float_values_equal(recomputed.candidate_coordinate_coverage, ref_eval.candidate_coordinate_coverage):
                recomp_mismatches.append("candidate_coordinate_coverage")
            if recomputed.valid_coordinate_pair_count != ref_eval.valid_coordinate_pair_count:
                recomp_mismatches.append("valid_coordinate_pair_count")
            if bool(recomputed.geometry_valid) != bool(ref_eval.geometry_valid):
                recomp_mismatches.append("geometry_valid")
            if not _matrices_equal(recomputed.rotation_matrix, ref_eval.rotation_matrix):
                recomp_mismatches.append("rotation_matrix")
            if not _vectors_equal(recomputed.translation_vector, ref_eval.translation_vector):
                recomp_mismatches.append("translation_vector")
            if list(recomputed.comparison_warnings) != _extract_warnings_list(ref_eval):
                recomp_mismatches.append("comparison_warnings")

            if recomp_mismatches:
                return _fail(
                    "LEGACY_RECOMPUTATION_MISMATCH",
                    f"Independent structural recomputation diverged from persisted legacy evaluations on: {', '.join(recomp_mismatches)}.",
                    canonical_cid=canonical_cid,
                    artifact_sha256=cand_sha,
                    target_artifact_sha256=target_sha,
                    reconciled_evaluation_ids=sorted_eval_ids,
                )

            classification = CLASSIFICATION_LEGACY_REPRODUCED
            verified_config = _build_legacy_baseline_config(
                target_artifact_sha256=target_sha,
                parser=parser,
                comparator=comparator,
            )
            verified_checks.append("LEGACY_INDEPENDENT_RECOMPUTATION_VERIFIED")

        anchor_row, anchor_err = _inspect_scv_anchors(
            session=session,
            generation_id=gen_clean,
            candidate_id=canonical_cid,
            prediction_id=pred_clean,
            target_structure_id=tgt_id_clean,
            target_chain_id=tgt_chain_clean,
            candidate_pdb_sha256=cand_sha,
            sequence_sha256=cand_model.sequence_sha256,
            evaluated_ids=set(sorted_eval_ids),
        )
        if anchor_err is not None:
            return _fail(
                anchor_err[0],
                anchor_err[1],
                canonical_cid=canonical_cid,
                artifact_sha256=cand_sha,
                target_artifact_sha256=target_sha,
                reconciled_evaluation_ids=sorted_eval_ids,
            )

        selected_canonical_id: str
        anchor_id: Optional[str] = None
        selection_basis: str

        if anchor_row is not None:
            anchor_id = anchor_row.verification_id
            if provenance_anchor_verification_id and provenance_anchor_verification_id != anchor_id:
                return _fail(
                    "PROVENANCE_ANCHOR_ID_MISMATCH",
                    f"Requested anchor '{provenance_anchor_verification_id}' != persisted '{anchor_id}'.",
                    canonical_cid=canonical_cid,
                    artifact_sha256=cand_sha,
                    target_artifact_sha256=target_sha,
                    reconciled_evaluation_ids=sorted_eval_ids,
                    anchor_id=anchor_id,
                )
            if canonical_evaluation_id and canonical_evaluation_id != anchor_row.structural_evaluation_id:
                return _fail(
                    "CANONICAL_EVALUATION_ANCHOR_MISMATCH",
                    f"Requested canonical_evaluation_id '{canonical_evaluation_id}' disagrees with persisted SCV anchor '{anchor_row.structural_evaluation_id}'.",
                    canonical_cid=canonical_cid,
                    artifact_sha256=cand_sha,
                    target_artifact_sha256=target_sha,
                    reconciled_evaluation_ids=sorted_eval_ids,
                    anchor_id=anchor_id,
                )
            selected_canonical_id = anchor_row.structural_evaluation_id
            selection_basis = "scv_provenance_anchor"
            verified_checks.append("PROVENANCE_ANCHOR_VERIFIED")
        else:
            if provenance_anchor_verification_id:
                return _fail(
                    "MISSING_PROVENANCE_ANCHOR",
                    f"Requested provenance_anchor_verification_id '{provenance_anchor_verification_id}' does not exist.",
                    canonical_cid=canonical_cid,
                    artifact_sha256=cand_sha,
                    target_artifact_sha256=target_sha,
                    reconciled_evaluation_ids=sorted_eval_ids,
                )
            if canonical_evaluation_id is not None:
                if canonical_evaluation_id not in set(sorted_eval_ids):
                    return _fail(
                        "INVALID_CANONICAL_EVALUATION_ID",
                        f"Requested canonical_evaluation_id '{canonical_evaluation_id}' is not in evaluated set {sorted_eval_ids}.",
                        canonical_cid=canonical_cid,
                        artifact_sha256=cand_sha,
                        target_artifact_sha256=target_sha,
                        reconciled_evaluation_ids=sorted_eval_ids,
                    )
                selected_canonical_id = canonical_evaluation_id
                selection_basis = "explicit_after_proven_equivalence"
            else:
                selected_canonical_id = sorted_eval_ids[0]
                selection_basis = "lexicographic_after_proven_equivalence"

        canonical_ref = next(r for r in evaluated_recs if r.evaluation_id == selected_canonical_id)
        group_digest = compute_group_digest_sha256(
            generation_id=gen_clean,
            candidate_id=canonical_cid,
            prediction_id=pred_clean,
            target_structure_id=tgt_id_clean,
            target_chain_id=tgt_chain_clean,
            artifact_sha256=cand_sha,
            target_artifact_sha256=target_sha,
            reconciled_evaluation_ids=sorted_eval_ids,
            canonical_evaluation_id=selected_canonical_id,
            classification=classification,
            verified_evaluation_config=verified_config,
            reference_eval=canonical_ref,
            revision_number=revision_number,
            supersedes_reconciliation_id=supersedes_reconciliation_id,
        )

        summary: Dict[str, Any] = {
            "status": "verified",
            "revision_number": revision_number,
            "supersedes_reconciliation_id": supersedes_reconciliation_id,
            "classification": classification,
            "canonical_selection_basis": selection_basis,
            "reconciled_count": len(sorted_eval_ids),
            "reconciled_evaluation_ids": sorted_eval_ids,
            "canonical_evaluation_id": selected_canonical_id,
            "provenance_anchor_verification_id": anchor_id,
            "artifact_sha256": cand_sha,
            "target_artifact_sha256": target_sha,
            "group_digest_sha256": group_digest,
            "verified_checks": list(verified_checks),
        }

        return ReconciliationVerificationResult(
            is_valid=True,
            generation_id=gen_clean,
            candidate_id=canonical_cid,
            prediction_id=pred_clean,
            target_structure_id=tgt_id_clean,
            target_chain_id=tgt_chain_clean,
            revision_number=revision_number,
            supersedes_reconciliation_id=supersedes_reconciliation_id,
            artifact_sha256=cand_sha,
            target_artifact_sha256=target_sha,
            canonical_evaluation_id=selected_canonical_id,
            reconciled_evaluation_ids=sorted_eval_ids,
            reconciled_count=len(sorted_eval_ids),
            group_digest_sha256=group_digest,
            classification=classification,
            verified_evaluation_config=verified_config,
            provenance_anchor_verification_id=anchor_id,
            verified_checks=verified_checks,
            failure_reasons=failure_reasons,
            failure_codes=failure_codes,
            verification_summary=summary,
        )

    def create_verified_reconciliation(
        self,
        session: Session,
        *,
        generation_id: str,
        candidate_id: str,
        prediction_id: str,
        target_structure_id: str,
        target_chain_id: str,
        operator_id: str,
        audit_reason: str,
        evaluation_ids: Optional[Sequence[str]] = None,
        target_structure_path: Optional[Union[str, Path]] = None,
        target_structures_dir: Optional[Union[str, Path]] = None,
        allow_legacy_recomputation: bool = True,
        canonical_evaluation_id: Optional[str] = None,
        provenance_anchor_verification_id: Optional[str] = None,
    ) -> StructuralEvaluationReconciliationModel:
        """
        Verify a duplicate structural evaluation group (or strict-superset expansion
        of an existing linear chain) under a serialized SQLite BEGIN IMMEDIATE write
        lock and append one immutable revision to `structural_evaluation_reconciliations`.

        Transaction ownership contract:
        - If `session` has no active transaction, acquires BEGIN IMMEDIATE before any read
          (respecting/ensuring SQLite busy_timeout) and flushes without silently committing.
        - Multiple calls inside one caller write session batch safely once started via
          `begin_reconciliation_write_transaction(session)` or an initial call.
        - If `session` already has an active unowned (e.g., DEFERRED read) transaction,
          fails fast with ReconciliationTransactionError rather than risking a stale snapshot.
        """
        op_clean, reason_clean = _validate_audit_actor_and_reason(operator_id, audit_reason)
        begin_reconciliation_write_transaction(session)

        gen_clean = (generation_id or "").strip()
        cand_clean = (candidate_id or "").strip()
        pred_clean = (prediction_id or "").strip()
        tgt_id_clean = (target_structure_id or "").strip()
        tgt_chain_clean = (target_chain_id or "").strip()

        cand_lookup = session.scalars(
            select(CandidateModel).where(CandidateModel.candidate_id == cand_clean).execution_options(populate_existing=True)
        ).first()
        effective_cid = cand_lookup.candidate_id if cand_lookup is not None else cand_clean

        ordered_chain, chain_err = _inspect_reconciliation_chain(
            session=session,
            generation_id=gen_clean,
            candidate_id=effective_cid,
            prediction_id=pred_clean,
            target_structure_id=tgt_id_clean,
            target_chain_id=tgt_chain_clean,
        )
        if chain_err is not None:
            raise ReconciliationChainError(f"Existing reconciliation chain is invalid ({chain_err[0]}): {chain_err[1]}")

        if ordered_chain:
            prior_head = ordered_chain[-1]
            next_revision = prior_head.revision_number + 1
            supersedes_id: Optional[str] = prior_head.reconciliation_id
            effective_canonical = canonical_evaluation_id or prior_head.canonical_evaluation_id
            effective_anchor = provenance_anchor_verification_id or prior_head.provenance_anchor_verification_id
        else:
            prior_head = None
            next_revision = 1
            supersedes_id = None
            effective_canonical = canonical_evaluation_id
            effective_anchor = provenance_anchor_verification_id

        ver_res = self.verify_reconciliation_group(
            session=session,
            generation_id=gen_clean,
            candidate_id=effective_cid,
            prediction_id=pred_clean,
            target_structure_id=tgt_id_clean,
            target_chain_id=tgt_chain_clean,
            evaluation_ids=evaluation_ids,
            target_structure_path=target_structure_path,
            target_structures_dir=target_structures_dir,
            allow_legacy_recomputation=allow_legacy_recomputation,
            canonical_evaluation_id=effective_canonical,
            provenance_anchor_verification_id=effective_anchor,
            revision_number=next_revision,
            supersedes_reconciliation_id=supersedes_id,
        )
        if not ver_res.is_valid:
            codes_str = ", ".join(ver_res.failure_codes)
            reasons_str = "; ".join(ver_res.failure_reasons)
            raise ReconciliationVerificationError(f"Reconciliation verification failed ({codes_str}): {reasons_str}")

        new_eval_set = set(ver_res.reconciled_evaluation_ids)
        if prior_head is not None:
            prior_eval_set = set(str(x) for x in prior_head.reconciled_evaluation_ids)
            if new_eval_set == prior_eval_set:
                raise ReconciliationAlreadyCurrentError(
                    f"RECONCILIATION_ALREADY_CURRENT: Head revision '{prior_head.reconciliation_id}' "
                    f"(rev {prior_head.revision_number}) already reconciles the exact live evaluation set {sorted(new_eval_set)}."
                )
            if not (prior_eval_set < new_eval_set):
                raise ReconciliationChainError(
                    f"NON_SUPERSET_REVISION_EXPANSION: New evaluation set {sorted(new_eval_set)} must be a strict "
                    f"superset of prior head '{prior_head.reconciliation_id}' set {sorted(prior_eval_set)}."
                )
            if ver_res.canonical_evaluation_id != prior_head.canonical_evaluation_id:
                raise ReconciliationChainError(
                    f"CANONICAL_EVALUATION_DRIFT_ACROSS_REVISIONS: Resolved canonical '{ver_res.canonical_evaluation_id}' "
                    f"!= prior head '{prior_head.canonical_evaluation_id}'."
                )
            if (ver_res.artifact_sha256 or "").lower() != prior_head.artifact_sha256.lower():
                raise ReconciliationChainError("ARTIFACT_IDENTITY_DRIFT_ACROSS_REVISIONS: Candidate artifact SHA-256 changed.")
            if (ver_res.target_artifact_sha256 or "").lower() != prior_head.target_artifact_sha256.lower():
                raise ReconciliationChainError("ARTIFACT_IDENTITY_DRIFT_ACROSS_REVISIONS: Target artifact SHA-256 changed.")
            if (ver_res.provenance_anchor_verification_id or None) != (prior_head.provenance_anchor_verification_id or None):
                raise ReconciliationChainError("PROVENANCE_ANCHOR_DRIFT_ACROSS_REVISIONS: SCV anchor changed across revisions.")

        # Pre-insert final live recheck inside the write transaction before flush
        live_evals_recheck = list(
            session.scalars(
                select(StructuralEvaluationModel)
                .where(
                    StructuralEvaluationModel.candidate_id == ver_res.candidate_id,
                    StructuralEvaluationModel.prediction_id == ver_res.prediction_id,
                    StructuralEvaluationModel.target_structure_id == ver_res.target_structure_id,
                    StructuralEvaluationModel.target_chain_id == ver_res.target_chain_id,
                    StructuralEvaluationModel.evaluation_status == "evaluated",
                )
                .order_by(StructuralEvaluationModel.evaluation_id.asc())
                .execution_options(populate_existing=True)
            ).all()
        )
        live_recheck_ids = sorted(e.evaluation_id for e in live_evals_recheck)
        if live_recheck_ids != ver_res.reconciled_evaluation_ids:
            raise ReconciliationConcurrencyError(
                f"Concurrent evaluation change detected prior to insert: expected {ver_res.reconciled_evaluation_ids}, observed {live_recheck_ids}."
            )

        recheck_chain, recheck_err = _inspect_reconciliation_chain(
            session=session,
            generation_id=ver_res.generation_id,
            candidate_id=ver_res.candidate_id,
            prediction_id=ver_res.prediction_id,
            target_structure_id=ver_res.target_structure_id,
            target_chain_id=ver_res.target_chain_id,
        )
        if recheck_err is not None:
            raise ReconciliationChainError(f"Concurrent chain corruption detected: {recheck_err[0]} - {recheck_err[1]}")
        recheck_head_id = recheck_chain[-1].reconciliation_id if recheck_chain else None
        if recheck_head_id != supersedes_id:
            raise ReconciliationConcurrencyError(
                f"Concurrent reconciliation revision detected: expected chain head '{supersedes_id}', observed '{recheck_head_id}'."
            )

        pred_recheck = session.scalars(
            select(StructurePredictionModel)
            .where(StructurePredictionModel.prediction_id == ver_res.prediction_id)
            .execution_options(populate_existing=True)
        ).first()
        if pred_recheck is None or (pred_recheck.structure_file_sha256 or "").lower() != ver_res.artifact_sha256:
            raise ReconciliationConcurrencyError(
                "Prediction record or SHA-256 changed concurrently prior to reconciliation insert."
            )

        now_utc = datetime.now(timezone.utc)
        rec_model = StructuralEvaluationReconciliationModel(
            reconciliation_id=f"srec_{uuid.uuid4().hex[:12]}",
            generation_id=ver_res.generation_id,
            candidate_id=ver_res.candidate_id,
            prediction_id=ver_res.prediction_id,
            target_structure_id=ver_res.target_structure_id,
            target_chain_id=ver_res.target_chain_id,
            revision_number=next_revision,
            supersedes_reconciliation_id=supersedes_id,
            artifact_sha256=ver_res.artifact_sha256,
            target_artifact_sha256=ver_res.target_artifact_sha256,
            canonical_evaluation_id=ver_res.canonical_evaluation_id,
            reconciled_evaluation_ids=list(ver_res.reconciled_evaluation_ids),
            reconciled_count=ver_res.reconciled_count,
            group_digest_sha256=ver_res.group_digest_sha256,
            classification=ver_res.classification,
            verified_evaluation_config=dict(ver_res.verified_evaluation_config or {}),
            provenance_anchor_verification_id=ver_res.provenance_anchor_verification_id,
            operator_id=op_clean,
            audit_reason=reason_clean,
            verification_summary=dict(ver_res.verification_summary),
            reconciled_at=now_utc,
            created_at=now_utc,
        )
        session.add(rec_model)
        try:
            session.flush()
        except (IntegrityError, OperationalError) as db_err:
            raise ReconciliationConcurrencyError(
                f"Database write constraint or lock prevented appending reconciliation revision: {db_err}"
            ) from db_err
        return rec_model

    def resolve_reconciled_evaluation(
        self,
        session: Session,
        *,
        generation_id: str,
        candidate_id: str,
        prediction_id: str,
        target_structure_id: str,
        target_chain_id: str,
        evaluated_records: Sequence[StructuralEvaluationModel],
        prediction_record: Optional[StructurePredictionModel] = None,
        target_artifact_sha256: Optional[str] = None,
        target_structures_dir: Optional[Union[str, Path]] = None,
    ) -> ResolvedReconciliationOutcome:
        """
        Single shared downstream resolution helper used by both StructuralMetricExtractor
        and StructuralProvenanceVerifier when len(evaluated_records) > 1.

        Loads and validates the complete linear revision chain, selects ONLY the unique
        terminal head, never falls back to older revisions if head is invalid, and enforces
        exact-set, artifact, target SHA-256, config, SCV anchor, and live digest checks.
        """
        gen_clean = (generation_id or "").strip()
        cand_clean = (candidate_id or "").strip()
        pred_clean = (prediction_id or "").strip()
        tgt_id_clean = (target_structure_id or "").strip()
        tgt_chain_clean = (target_chain_id or "").strip()

        def _reject(code: str, reason: str, ledger_id: Optional[str] = None) -> ResolvedReconciliationOutcome:
            return ResolvedReconciliationOutcome(
                reconciled=False,
                selected_evaluation_id=None,
                reconciliation_id=ledger_id,
                failure_code=code,
                failure_reason=reason,
            )

        if len(evaluated_records) < 2:
            return _reject("INSUFFICIENT_DUPLICATE_EVALUATIONS", "Fewer than 2 evaluated records passed to reconciliation resolver.")

        ordered_chain, chain_err = _inspect_reconciliation_chain(
            session=session,
            generation_id=gen_clean,
            candidate_id=cand_clean,
            prediction_id=pred_clean,
            target_structure_id=tgt_id_clean,
            target_chain_id=tgt_chain_clean,
        )
        if chain_err is not None:
            return _reject(chain_err[0], chain_err[1])
        if not ordered_chain:
            return _reject(
                "NO_RECONCILIATION_RECORD",
                f"{len(evaluated_records)} evaluated records found without an explicit reconciliation ledger entry.",
            )

        head = ordered_chain[-1]
        lid = head.reconciliation_id

        live_evals = sorted(evaluated_records, key=lambda r: r.evaluation_id)
        live_id_set = {r.evaluation_id for r in live_evals}
        head_id_set = set(str(x) for x in head.reconciled_evaluation_ids)
        if live_id_set != head_id_set:
            return _reject(
                "RECONCILIATION_EVALUATION_SET_DRIFT",
                f"Live evaluated set {sorted(live_id_set)} does not match head '{lid}' set {sorted(head_id_set)}. Reconciliation invalidated.",
                ledger_id=lid,
            )

        for rec in live_evals:
            err = _validate_single_evaluated_record_basics(
                rec=rec,
                expected_candidate_id=cand_clean,
                expected_prediction_id=pred_clean,
                expected_target_structure_id=tgt_id_clean,
                expected_target_chain_id=tgt_chain_clean,
            )
            if err is not None:
                return _reject(err[0], err[1], ledger_id=lid)

        if prediction_record is not None:
            if prediction_record.is_mock:
                return _reject("MOCK_PREDICTION_NOT_ALLOWED", "Associated structure prediction is flagged as mock.", ledger_id=lid)
            if (prediction_record.structure_file_sha256 or "").lower() != head.artifact_sha256.lower():
                return _reject(
                    "PREDICTION_ARTIFACT_SHA256_MISMATCH",
                    "Structure prediction SHA-256 diverged from reconciled artifact_sha256.",
                    ledger_id=lid,
                )

        # Shared strict target artifact SHA-256 check (fail closed if unresolvable)
        eff_target_sha = target_artifact_sha256
        if eff_target_sha is None:
            _, eff_target_sha = resolve_target_artifact_path_and_sha256(
                tgt_id_clean,
                target_structures_dir=target_structures_dir,
            )
        if not _is_valid_sha256_hex(eff_target_sha):
            return _reject(
                "TARGET_ARTIFACT_UNVERIFIABLE",
                f"Target structure PDB file for '{tgt_id_clean}' could not be resolved or hashed; failing closed.",
                ledger_id=lid,
            )
        if str(eff_target_sha).lower() != head.target_artifact_sha256.lower():
            return _reject(
                "TARGET_ARTIFACT_SHA256_MISMATCH",
                f"Verified target SHA-256 '{str(eff_target_sha).lower()}' != reconciled target_artifact_sha256 '{head.target_artifact_sha256.lower()}'.",
                ledger_id=lid,
            )

        eq_err = _check_group_metrics_and_artifacts_equivalent(
            evaluated_recs=live_evals,
            expected_candidate_sha256=head.artifact_sha256.lower(),
        )
        if eq_err is not None:
            return _reject(eq_err[0], eq_err[1], ledger_id=lid)

        if not isinstance(head.verified_evaluation_config, dict):
            return _reject("INVALID_LEDGER_CONFIG", f"Reconciliation '{lid}' lacks verified_evaluation_config object.", ledger_id=lid)
        cfg_tgt = head.verified_evaluation_config.get("target_artifact_sha256")
        if not _is_valid_sha256_hex(cfg_tgt) or str(cfg_tgt).lower() != head.target_artifact_sha256.lower():
            return _reject("LEDGER_CONFIG_TARGET_SHA256_MISMATCH", "verified_evaluation_config target_artifact_sha256 mismatch.", ledger_id=lid)
        if bool(head.verified_evaluation_config.get("is_mock", False)):
            return _reject("MOCK_LEDGER_CONFIG_NOT_ALLOWED", "verified_evaluation_config has is_mock=True.", ledger_id=lid)

        extracted_configs = [EvaluationService._extract_record_evaluation_config(r) for r in live_evals]
        if head.classification == CLASSIFICATION_EXACT_EQUIVALENCE:
            if not all(cfg is not None for cfg in extracted_configs):
                return _reject("MISSING_MODERN_EVALUATION_CONFIG", "EXACT_EQUIVALENCE_PROVEN requires evaluation_config on all evaluations.", ledger_id=lid)
            for cfg in extracted_configs:
                assert cfg is not None
                if not EvaluationService._configs_equal(cfg, head.verified_evaluation_config):
                    return _reject("EVALUATION_CONFIG_DRIFT", "Persisted evaluation_config differs from reconciled verified_evaluation_config.", ledger_id=lid)
        else:
            if any(cfg is not None for cfg in extracted_configs):
                return _reject("UNEXPECTED_CONFIG_FOR_LEGACY_LEDGER", "LEGACY_REPRODUCED_EQUIVALENT cannot reconcile modern records carrying evaluation_config.", ledger_id=lid)
            if not EvaluationService._is_default_scientific_config(head.verified_evaluation_config):
                return _reject("NON_BASELINE_LEGACY_CONFIG", "LEGACY_REPRODUCED_EQUIVALENT requires baseline legacy scientific config.", ledger_id=lid)

        cand_model = session.get(CandidateModel, cand_clean)
        seq_sha = cand_model.sequence_sha256 if cand_model is not None else None
        anchor_row, anchor_err = _inspect_scv_anchors(
            session=session,
            generation_id=gen_clean,
            candidate_id=cand_clean,
            prediction_id=pred_clean,
            target_structure_id=tgt_id_clean,
            target_chain_id=tgt_chain_clean,
            candidate_pdb_sha256=head.artifact_sha256.lower(),
            sequence_sha256=seq_sha,
            evaluated_ids=head_id_set,
        )
        if anchor_err is not None:
            return _reject(anchor_err[0], anchor_err[1], ledger_id=lid)

        if anchor_row is not None:
            if anchor_row.structural_evaluation_id != head.canonical_evaluation_id:
                return _reject(
                    "CANONICAL_EVALUATION_ANCHOR_MISMATCH",
                    f"Reconciliation canonical_evaluation_id '{head.canonical_evaluation_id}' != SCV anchor '{anchor_row.structural_evaluation_id}'.",
                    ledger_id=lid,
                )
            if head.provenance_anchor_verification_id and head.provenance_anchor_verification_id != anchor_row.verification_id:
                return _reject(
                    "LEDGER_ANCHOR_ID_MISMATCH",
                    f"Reconciliation provenance_anchor_verification_id '{head.provenance_anchor_verification_id}' != SCV '{anchor_row.verification_id}'.",
                    ledger_id=lid,
                )
        elif head.provenance_anchor_verification_id is not None:
            return _reject(
                "MISSING_PROVENANCE_ANCHOR",
                f"Reconciliation references SCV anchor '{head.provenance_anchor_verification_id}', which is absent.",
                ledger_id=lid,
            )

        # Verify cryptographic digest for EVERY revision in the chain (prevents historical or head tampering)
        canonical_ref = next(r for r in live_evals if r.evaluation_id == head.canonical_evaluation_id)
        head_recomputed_digest: str = ""
        for rev in ordered_chain:
            if not isinstance(rev.verified_evaluation_config, dict):
                return _reject("INVALID_LEDGER_CONFIG", f"Revision '{rev.reconciliation_id}' lacks verified_evaluation_config.", ledger_id=lid)
            try:
                rev_digest = compute_group_digest_sha256(
                    generation_id=gen_clean,
                    candidate_id=cand_clean,
                    prediction_id=pred_clean,
                    target_structure_id=tgt_id_clean,
                    target_chain_id=tgt_chain_clean,
                    artifact_sha256=rev.artifact_sha256.lower(),
                    target_artifact_sha256=rev.target_artifact_sha256.lower(),
                    reconciled_evaluation_ids=sorted(str(x) for x in rev.reconciled_evaluation_ids),
                    canonical_evaluation_id=rev.canonical_evaluation_id,
                    classification=rev.classification,
                    verified_evaluation_config=rev.verified_evaluation_config,
                    reference_eval=canonical_ref,
                    revision_number=rev.revision_number,
                    supersedes_reconciliation_id=rev.supersedes_reconciliation_id,
                )
            except ValueError as dig_err:
                return _reject("INVALID_DIGEST_INPUT", f"Digest recomputation failed for '{rev.reconciliation_id}': {dig_err}", ledger_id=lid)
            if rev_digest != rev.group_digest_sha256.lower():
                return _reject(
                    "GROUP_DIGEST_MISMATCH",
                    f"Live recomputed group digest '{rev_digest}' != stored '{rev.group_digest_sha256.lower()}' on '{rev.reconciliation_id}'.",
                    ledger_id=lid,
                )
            if rev.reconciliation_id == lid:
                head_recomputed_digest = rev_digest

        return ResolvedReconciliationOutcome(
            reconciled=True,
            selected_evaluation_id=head.canonical_evaluation_id,
            reconciliation_id=lid,
            revision_number=head.revision_number,
            supersedes_reconciliation_id=head.supersedes_reconciliation_id,
            classification=head.classification,
            group_digest_sha256=head_recomputed_digest,
            reconciled_evaluation_ids=sorted(head_id_set),
            provenance_anchor_verification_id=anchor_row.verification_id if anchor_row else head.provenance_anchor_verification_id,
        )


structural_reconciliation_service = StructuralReconciliationService()
