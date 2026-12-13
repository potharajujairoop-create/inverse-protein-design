"""Service coordinating 3D structural evaluation and target comparison for generation candidates."""

import hashlib
import logging
import math
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union
from fastapi import HTTPException, status
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from backend.persistence.models.generation import CandidateModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.repositories.candidate_repo import (
    CandidateRepository,
    CandidateSequenceCollisionError,
)
from backend.persistence.repositories.structural_evaluation_repository import (
    StructuralEvaluationRepository,
    EvaluationArtifactPayload,
    PredictionArtifactMismatchError,
)
from backend.persistence.repositories.structure_repo import (
    StructurePredictionRepository,
)
from backend.persistence.session import session_scope
from backend.schemas.evaluation import (
    CandidateStructuralEvaluationItem,
    GenerationStructuralEvaluationResponse,
)
from backend.services.generation_service import (
    GenerationService,
    generation_service as default_generation_service,
)
from backend.services.structure_service import (
    StructureService,
    structure_service,
)
from structure_evaluation.comparison import StructuralComparator
from structure_evaluation.structure_parser import StructureParser, PDB_MOCK_MARKER

logger = logging.getLogger("backend.evaluation_service")

EVALUATION_CONFIG_VERSION = "1.0.0"

_GENERATION_EVAL_LOCKS_GUARD = threading.Lock()
_GENERATION_EVAL_LOCKS: Dict[str, threading.Lock] = {}


def _get_generation_evaluation_lock(generation_id: str) -> threading.Lock:
    """Return a re-usable per-generation mutex lock for serializing concurrent evaluations."""
    with _GENERATION_EVAL_LOCKS_GUARD:
        lock = _GENERATION_EVAL_LOCKS.get(generation_id)
        if lock is None:
            lock = threading.Lock()
            _GENERATION_EVAL_LOCKS[generation_id] = lock
        return lock


def _float_values_equal(val_a: Optional[float], val_b: Optional[float], tol: float = 1e-12) -> bool:
    """Compare two optional floating point metrics strictly for deterministic equivalence."""
    if val_a is None and val_b is None:
        return True
    if val_a is None or val_b is None:
        return False
    if not (math.isfinite(float(val_a)) and math.isfinite(float(val_b))):
        return False
    return abs(float(val_a) - float(val_b)) <= tol * max(1.0, abs(float(val_a)), abs(float(val_b)))


class CandidateNotFoundError(ValueError):
    """Raised when a candidate ID cannot be found in the accepted persistence layer."""
    pass


class StructurePredictionNotFoundError(ValueError):
    """Raised when a candidate structure prediction cannot be found in the persistence layer."""
    pass


class StructurePredictionMismatchError(ValueError):
    """Raised when a candidate structure prediction does not match expected candidate or status."""
    pass


def _validate_recorded_sha256(prediction_id: str, stored_hash: Optional[str]) -> str:
    """
    Validates that a structure prediction's stored hash is present, non-empty,
    and a valid 64-character hexadecimal SHA-256 string.

    Enforces:
    1. stored_hash is not NULL / None.
    2. stored_hash is not empty or whitespace-only.
    3. stored_hash is a valid 64-character hexadecimal SHA-256 digest.

    Raises:
        PredictionArtifactMismatchError: if any validation condition fails.
    """
    if stored_hash is None:
        raise PredictionArtifactMismatchError(
            f"Structure prediction '{prediction_id}' has missing recorded SHA-256 hash. "
            f"Exact artifact integrity cannot be established; evaluation rejected."
        )

    clean_hash = stored_hash.strip() if isinstance(stored_hash, str) else str(stored_hash).strip()
    if not clean_hash:
        raise PredictionArtifactMismatchError(
            f"Structure prediction '{prediction_id}' has empty recorded SHA-256 hash. "
            f"Exact artifact integrity cannot be established; evaluation rejected."
        )

    if len(clean_hash) != 64 or any(c not in "0123456789abcdefABCDEF" for c in clean_hash):
        raise PredictionArtifactMismatchError(
            f"Structure prediction '{prediction_id}' has invalid SHA-256 format '{stored_hash}'. "
            f"Recorded hash must be exactly 64 hexadecimal characters."
        )

    return clean_hash.lower()


def _verify_artifact_bytes_sha256(
    prediction_id: str,
    stored_hash: Optional[str],
    artifact_bytes: bytes,
) -> str:
    """
    Strictly verifies that a structure prediction record has a valid recorded SHA-256
    and that the calculated SHA-256 of the in-memory artifact bytes matches it exactly.

    Raises:
        PredictionArtifactMismatchError: if recorded hash is invalid or byte hash mismatches.
    """
    clean_hash = _validate_recorded_sha256(prediction_id, stored_hash)
    calculated_hash = hashlib.sha256(artifact_bytes).hexdigest().lower()

    if calculated_hash != clean_hash:
        raise PredictionArtifactMismatchError(
            f"Evaluated structure file hash '{calculated_hash}' does not match "
            f"prediction '{prediction_id}' recorded SHA-256 '{stored_hash}'."
        )

    return calculated_hash


def _verify_artifact_sha256(
    prediction_id: str,
    stored_hash: Optional[str],
    artifact_path: Path,
) -> str:
    """
    Strictly verifies that a structure prediction record has a valid recorded SHA-256
    and that the physical artifact on disk matches it. Always reads bytes from disk.
    Does NOT accept precomputed hashes.

    Raises:
        PredictionArtifactMismatchError: if read fails or hash verification fails.
    """
    try:
        raw_bytes = artifact_path.read_bytes()
    except Exception as e:
        raise PredictionArtifactMismatchError(
            f"Failed to read structure artifact at '{artifact_path}' for prediction '{prediction_id}': {str(e)}"
        )
    return _verify_artifact_bytes_sha256(
        prediction_id=prediction_id,
        stored_hash=stored_hash,
        artifact_bytes=raw_bytes,
    )


def _validate_prediction_generation_identity(
    prediction: Any,
    requested_generation_id: str,
    canonical_pred_root: Optional[Path] = None,
) -> None:
    """
    Assert that the structure prediction record has an authoritative generation
    identity matching the requested generation being evaluated.

    Enforces:
    1. Authoritative generation identity:
       - execution_metadata must be present and must be a dictionary.
       - execution_metadata must contain a non-empty string 'generation_id'.
       - clean_gid must exactly equal requested_generation_id.
       - If execution_metadata is missing, None, not a dict, lacks 'generation_id',
         or has empty/whitespace 'generation_id', generation identity cannot be established.
         Such records MUST fail closed with StructurePredictionMismatchError.
       - A canonical filesystem path CANNOT substitute for missing generation identity.
    2. Consistency with physical artifact path:
       - If output_structure_path is present and has directory partitioning,
         it must not conflict with requested_generation_id (e.g. partitioned under
         a foreign generation directory).
       - Both metadata identity and path integrity must be satisfied.

    Raises:
        StructurePredictionMismatchError: if generation identity cannot be established or mismatches.
    """
    pred_id = getattr(prediction, "prediction_id", "unknown")
    meta = getattr(prediction, "execution_metadata", None)

    if meta is None:
        raise StructurePredictionMismatchError(
            f"Prediction '{pred_id}' lacks authoritative generation metadata (execution_metadata is None). "
            f"Generation identity cannot be established; evaluation rejected."
        )

    if not isinstance(meta, dict):
        raise StructurePredictionMismatchError(
            f"Prediction '{pred_id}' execution_metadata is not a valid dictionary."
        )

    if "generation_id" not in meta:
        raise StructurePredictionMismatchError(
            f"Prediction '{pred_id}' execution_metadata lacks mandatory 'generation_id' field. "
            f"Generation identity cannot be established; evaluation rejected."
        )

    meta_gid_val = meta["generation_id"]
    if not isinstance(meta_gid_val, str) or not meta_gid_val.strip():
        raise StructurePredictionMismatchError(
            f"Prediction '{pred_id}' has invalid generation_id in execution_metadata: {meta_gid_val!r}."
        )

    clean_gid = meta_gid_val.strip()
    if clean_gid != requested_generation_id:
        raise StructurePredictionMismatchError(
            f"Prediction '{pred_id}' recorded generation '{clean_gid}' does not match "
            f"requested evaluation generation '{requested_generation_id}'."
        )

    # Validate that output_structure_path (if present) does not contradict the authoritative generation_id
    raw_path_val = getattr(prediction, "output_structure_path", None)
    raw_str = raw_path_val.strip() if isinstance(raw_path_val, str) else (str(raw_path_val).strip() if raw_path_val else "")

    if raw_str:
        raw_norm = raw_str.replace("\\", "/").lstrip("/")
        legacy_prefix = "results/predicted_structures/"
        if raw_norm.startswith(legacy_prefix):
            rel_norm = raw_norm[len(legacy_prefix):].lstrip("/")
        else:
            rel_norm = raw_norm

        parts = rel_norm.split("/")
        if len(parts) > 1 and parts[0] != requested_generation_id:
            if canonical_pred_root is not None:
                raw_path = Path(raw_str)
                resolved_p = raw_path.resolve() if raw_path.is_absolute() else (canonical_pred_root / raw_path).resolve()
                expected_gen_dir = (canonical_pred_root / requested_generation_id).resolve()
                try:
                    is_rel = resolved_p.is_relative_to(expected_gen_dir) and resolved_p != expected_gen_dir
                except AttributeError:
                    try:
                        resolved_p.relative_to(expected_gen_dir)
                        is_rel = (resolved_p != expected_gen_dir)
                    except ValueError:
                        is_rel = False
                if not is_rel:
                    raise StructurePredictionMismatchError(
                        f"Prediction '{pred_id}' recorded generation '{requested_generation_id}' conflicts with "
                        f"artifact path '{raw_str}' partitioned under '{parts[0]}'."
                    )
            else:
                raise StructurePredictionMismatchError(
                    f"Prediction '{pred_id}' recorded generation '{requested_generation_id}' conflicts with "
                    f"artifact path '{raw_str}' partitioned under '{parts[0]}'."
                )


def _resolve_candidate_model(
    cand_repo: CandidateRepository,
    session: Session,
    candidate_id: str,
    expected_sequence: str,
) -> CandidateModel:
    """
    Resolves the canonical CandidateModel corresponding to a candidate_id and expected sequence.

    Guarantees:
    - Resolves public 17-char or canonical 69-char IDs safely via CandidateRepository.
    - Strictly fails closed if the candidate is not found in the persistence layer.
      Zero fallback candidate records are created in E4.
    - Verifies sequence consistency; raises CandidateSequenceCollisionError on mismatch.
    - Returns a CandidateModel whose candidate_id is strictly the 69-character canonical ID.
    """
    clean_seq = (expected_sequence or "").strip().upper()
    seq_sha = hashlib.sha256(clean_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{seq_sha}"

    # Try resolving candidate by the given identifier (canonical or 17-char prefix)
    cand_model = cand_repo.get_by_id(candidate_id)
    if cand_model is None and candidate_id == canonical_id:
        cand_model = cand_repo.get_by_id(canonical_id)

    if cand_model is None:
        raise CandidateNotFoundError(
            f"Candidate '{candidate_id}' does not exist in the accepted persistence layer."
        )

    if cand_model.sequence_text != clean_seq:
        raise CandidateSequenceCollisionError(
            candidate_id=cand_model.candidate_id,
            existing_sequence=cand_model.sequence_text,
            incoming_sequence=clean_seq,
        )

    if candidate_id.startswith("cand_") and not cand_model.candidate_id.startswith(candidate_id):
        raise CandidateSequenceCollisionError(
            candidate_id=candidate_id,
            existing_sequence=cand_model.sequence_text,
            incoming_sequence=clean_seq,
        )

    return cand_model


def _format_utc_iso(dt_val: Union[datetime, str, None]) -> Optional[str]:
    """
    Format a datetime or ISO string to a canonical ISO 8601 string with explicit UTC offset (+00:00).
    Interprets naive datetimes as UTC per persistence storage contract.
    """
    if dt_val is None:
        return None
    if isinstance(dt_val, str):
        val = dt_val.strip()
        if not val:
            return None
        if val.endswith("Z"):
            return val[:-1] + "+00:00"
        if "+" in val[10:] or "-" in val[10:]:
            return val
        return val + "+00:00"
    if isinstance(dt_val, datetime):
        if dt_val.tzinfo is None:
            dt_val = dt_val.replace(tzinfo=timezone.utc)
        else:
            dt_val = dt_val.astimezone(timezone.utc)
        return dt_val.isoformat()
    return None


class EvaluationService:
    """Service evaluating imported predicted structures against original target structures."""

    def __init__(
        self,
        parser: Optional[StructureParser] = None,
        comparator: Optional[StructuralComparator] = None,
        predicted_structures_dir: Optional[Path] = None,
        session_factory: Optional[sessionmaker[Session]] = None,
        generation_service_instance: Optional[GenerationService] = None,
        structure_service_instance: Optional[StructureService] = None,
    ):
        self.parser = parser or StructureParser()
        self.comparator = comparator or StructuralComparator()
        self.predicted_structures_dir = Path(predicted_structures_dir or "results/predicted_structures")
        self._session_factory = session_factory
        self._generation_service = generation_service_instance or default_generation_service
        self._structure_service = structure_service_instance or structure_service
        self._structural_evaluations: Dict[str, CandidateStructuralEvaluationItem] = {}
        self._generation_evaluations: Dict[str, GenerationStructuralEvaluationResponse] = {}
        self._chain_length_cache: Dict[Tuple[str, str], Optional[int]] = {}

    @property
    def snapshots_dir(self) -> Path:
        """Directory storing immutable, content-addressed artifact snapshots."""
        return self.predicted_structures_dir / ".snapshots"

    def set_session_factory(self, factory: Optional[sessionmaker[Session]]) -> None:
        """Injects SQLAlchemy sessionmaker factory for durable persistence."""
        self._session_factory = factory

    def set_generation_service(self, gen_service: GenerationService) -> None:
        """Injects GenerationService instance."""
        self._generation_service = gen_service

    def set_structure_service(self, struct_service: StructureService) -> None:
        """Injects StructureService instance."""
        self._structure_service = struct_service

    def clear(self) -> None:
        """Clears cached evaluation results (for test isolation)."""
        self._structural_evaluations.clear()
        self._generation_evaluations.clear()
        self._chain_length_cache.clear()
        self.predicted_structures_dir = Path("results/predicted_structures")

    def _resolve_target_chain_length(
        self,
        target_structure_id: Optional[str],
        target_chain_id: Optional[str],
    ) -> Optional[int]:
        """Resolves the chain-specific sequence length for a target structure.

        Queries StructureService for the target structure's chain discovery response,
        matching target_chain_id. Returns None if target structure, chain, or length
        cannot be reliably resolved. Never silently falls back to total_residues.
        """
        if not target_structure_id or not target_chain_id or not self._structure_service:
            return None

        cache_key = (target_structure_id, target_chain_id)
        if cache_key in self._chain_length_cache:
            return self._chain_length_cache[cache_key]

        resolved_length: Optional[int] = None
        try:
            discovery = self._structure_service.get_structure_chains(target_structure_id)
            if discovery and discovery.chains:
                for chain_summary in discovery.chains:
                    if chain_summary.chain_id == target_chain_id:
                        length = chain_summary.sequence_length or chain_summary.num_residues
                        if length and length > 0:
                            resolved_length = length
                        break
        except Exception as exc:
            logger.warning(
                "Could not resolve chain-specific target length for structure '%s', chain '%s': %s",
                target_structure_id,
                target_chain_id,
                exc,
            )

        self._chain_length_cache[cache_key] = resolved_length
        return resolved_length

    def _get_evaluation_config(
        self,
        target_artifact_sha256: Optional[str],
        detected_mock: bool,
    ) -> Dict[str, Any]:
        """Build canonical scientific and methodological configuration fingerprint for idempotency."""
        aligner = getattr(self.comparator, "aligner", None)
        superimposer = getattr(self.comparator, "superimposer", None)
        return {
            "config_version": EVALUATION_CONFIG_VERSION,
            "tm_score_type": str(getattr(self.comparator, "tm_score_type", "fixed_alignment_tm_score")),
            "alignment_method": str(getattr(aligner, "alignment_method", "global_needleman_wunsch")),
            "alignment_matrix": str(getattr(aligner, "matrix_name", "BLOSUM62")),
            "gap_open_score": float(getattr(aligner, "gap_open_score", -10.0)),
            "gap_extend_score": float(getattr(aligner, "gap_extend_score", -0.5)),
            "superposition_method": str(getattr(superimposer, "superposition_method", "kabsch_svd_proper_rotation")),
            "collinearity_threshold": float(getattr(superimposer, "collinearity_threshold", 1e-6)),
            "parser_name": str(getattr(self.parser, "parser_name", "BiotiteStructureParser")),
            "parser_version": str(getattr(self.parser, "parser_version", "2.0.0")),
            "d0_formula": "zhang_skolnick_target_length",
            "min_valid_coordinate_pairs": int(getattr(self.comparator, "min_valid_coordinate_pairs", 3)),
            "coverage_policy": str(getattr(self.comparator, "coverage_policy", "target_and_candidate_resolved_ca")),
            "target_artifact_sha256": target_artifact_sha256.lower() if target_artifact_sha256 else None,
            "is_mock": bool(detected_mock),
        }

    @staticmethod
    def _is_default_scientific_config(config: Dict[str, Any]) -> bool:
        """Check whether the active comparator/parser configuration matches legacy defaults."""
        return (
            config.get("tm_score_type") == "fixed_alignment_tm_score"
            and config.get("alignment_method") == "global_needleman_wunsch"
            and config.get("alignment_matrix") == "BLOSUM62"
            and _float_values_equal(config.get("gap_open_score"), -10.0)
            and _float_values_equal(config.get("gap_extend_score"), -0.5)
            and config.get("superposition_method") == "kabsch_svd_proper_rotation"
            and _float_values_equal(config.get("collinearity_threshold"), 1e-6)
            and config.get("parser_name") == "BiotiteStructureParser"
            and config.get("parser_version") == "2.0.0"
            and config.get("d0_formula") == "zhang_skolnick_target_length"
            and config.get("min_valid_coordinate_pairs") == 3
            and config.get("coverage_policy") == "target_and_candidate_resolved_ca"
        )

    @staticmethod
    def _extract_record_evaluation_config(rec: StructuralEvaluationModel) -> Optional[Dict[str, Any]]:
        """Extract stored evaluation_config dictionary from warnings_json when present."""
        warn_obj = rec.warnings_json
        if isinstance(warn_obj, dict) and isinstance(warn_obj.get("evaluation_config"), dict):
            return warn_obj["evaluation_config"]
        return None

    @staticmethod
    def _configs_equal(stored_cfg: Dict[str, Any], expected_cfg: Dict[str, Any]) -> bool:
        """Compare stored and expected evaluation configuration dictionaries strictly."""
        if set(stored_cfg.keys()) != set(expected_cfg.keys()):
            return False
        for k, exp_v in expected_cfg.items():
            got_v = stored_cfg.get(k)
            if isinstance(exp_v, float) and isinstance(got_v, (int, float)):
                if not _float_values_equal(float(got_v), exp_v):
                    return False
            elif got_v != exp_v:
                return False
        return True

    def _validate_single_reusable_record(
        self,
        rec: StructuralEvaluationModel,
        expected_sha256: str,
        expected_config: Dict[str, Any],
        allow_mock: bool,
    ) -> Tuple[bool, Optional[str]]:
        """Validate integrity, metric bounds, mock quarantine, and configuration compatibility."""
        if rec.evaluation_status != "evaluated":
            return False, "Only completed evaluated records are eligible for reuse."
        if (rec.artifact_sha256 or "").strip().lower() != expected_sha256.lower():
            return False, "Artifact SHA-256 does not match existing evaluation."
        if rec.artifact_bytes is None or not rec.verify_artifact_integrity():
            return False, f"Stored artifact payload integrity check failed for evaluation '{rec.evaluation_id}'."
        if bool(rec.is_mock) != bool(expected_config["is_mock"]):
            return False, "Mock provenance flag mismatch."
        if rec.is_mock and not allow_mock:
            return False, "Mock evaluation record is quarantined when allow_mock=False."
        if not rec.geometry_valid:
            return False, "Existing evaluation does not have valid Kabsch geometry."
        min_pairs = int(expected_config.get("min_valid_coordinate_pairs", 3))
        if rec.valid_coordinate_pair_count is None or rec.valid_coordinate_pair_count < min_pairs:
            return False, "Insufficient valid coordinate pairs in existing evaluation."
        if rec.ca_rmsd_angstrom is None or not math.isfinite(float(rec.ca_rmsd_angstrom)) or float(rec.ca_rmsd_angstrom) < 0.0:
            return False, "Invalid C-alpha RMSD in existing evaluation."
        if (
            rec.fixed_alignment_tm_score is None
            or not math.isfinite(float(rec.fixed_alignment_tm_score))
            or float(rec.fixed_alignment_tm_score) < 0.0
            or float(rec.fixed_alignment_tm_score) > 1.0
        ):
            return False, "Invalid fixed-alignment TM-like score in existing evaluation."
        if rec.tm_score_type != expected_config["tm_score_type"]:
            return False, "TM-score metric implementation type mismatch."

        stored_cfg = self._extract_record_evaluation_config(rec)
        if stored_cfg is not None:
            if not self._configs_equal(stored_cfg, expected_config):
                return False, "Scientific evaluation configuration mismatch."
        else:
            if not self._is_default_scientific_config(expected_config):
                return False, "Legacy evaluation record lacks config verification for non-default parameters."
        return True, None

    @staticmethod
    def _records_scientifically_equivalent(recs: List[StructuralEvaluationModel]) -> bool:
        """Return True iff all evaluated records agree on identity, artifacts, metrics, and geometry."""
        if len(recs) < 2:
            return True
        ref = recs[0]
        for other in recs[1:]:
            if (ref.artifact_sha256 or "").lower() != (other.artifact_sha256 or "").lower():
                return False
            if not _float_values_equal(ref.fixed_alignment_tm_score, other.fixed_alignment_tm_score):
                return False
            if not _float_values_equal(ref.ca_rmsd_angstrom, other.ca_rmsd_angstrom):
                return False
            if not _float_values_equal(ref.d0_angstrom, other.d0_angstrom):
                return False
            if not _float_values_equal(ref.sequence_identity, other.sequence_identity):
                return False
            if not _float_values_equal(ref.target_coordinate_coverage, other.target_coordinate_coverage):
                return False
            if not _float_values_equal(ref.candidate_coordinate_coverage, other.candidate_coordinate_coverage):
                return False
            if ref.valid_coordinate_pair_count != other.valid_coordinate_pair_count:
                return False
            if bool(ref.geometry_valid) != bool(other.geometry_valid):
                return False
            if bool(ref.is_mock) != bool(other.is_mock):
                return False
            if ref.tm_score_type != other.tm_score_type:
                return False
            if ref.rotation_matrix != other.rotation_matrix or ref.translation_vector != other.translation_vector:
                return False
        return True

    def _inspect_existing_evaluations(
        self,
        session: Session,
        candidate_id: str,
        prediction_id: str,
        target_structure_id: str,
        target_chain_id: str,
        artifact_sha256: str,
        expected_config: Dict[str, Any],
        allow_mock: bool,
    ) -> Tuple[str, Optional[StructuralEvaluationModel], Optional[str]]:
        """
        Inspect persisted 'evaluated' records for this evaluation identity without timestamp selection.

        Returns tuple (action, selected_record, diagnostic_reason):
            - ("compute_new", None, None): No matching evaluation exists for this identity/config.
            - ("reuse", rec, None): Exactly one valid matching evaluation exists and can be reused.
            - ("reuse_equivalent", rec, warning_msg): Multiple scientifically & provenance-equivalent
              records already exist; do not create another record and pick deterministically without timestamp.
            - ("quarantine_ambiguous", None, error_msg): Conflicting or unverified duplicates exist;
              fail closed without creating, updating, or deleting records.
        """
        eval_repo = StructuralEvaluationRepository(session)
        id_evals = eval_repo.list_for_identity(
            candidate_id=candidate_id,
            prediction_id=prediction_id,
            target_structure_id=target_structure_id,
            target_chain_id=target_chain_id,
            evaluation_status="evaluated",
        )
        same_artifact_evals = [
            r for r in id_evals
            if (r.artifact_sha256 or "").strip().lower() == artifact_sha256.lower()
        ]
        if not same_artifact_evals:
            return "compute_new", None, None

        matching_config_evals: List[StructuralEvaluationModel] = []
        legacy_unconfigured_evals: List[StructuralEvaluationModel] = []
        for rec in same_artifact_evals:
            stored_cfg = self._extract_record_evaluation_config(rec)
            if stored_cfg is None:
                legacy_unconfigured_evals.append(rec)
            elif self._configs_equal(stored_cfg, expected_config):
                matching_config_evals.append(rec)

        relevant_pool = matching_config_evals + legacy_unconfigured_evals
        if not relevant_pool:
            # Existing record(s) only match a different scientific configuration.
            return "compute_new", None, None

        if len(relevant_pool) == 1:
            rec = relevant_pool[0]
            ok, reason = self._validate_single_reusable_record(
                rec=rec,
                expected_sha256=artifact_sha256,
                expected_config=expected_config,
                allow_mock=allow_mock,
            )
            if ok:
                return "reuse", rec, None
            stored_cfg = self._extract_record_evaluation_config(rec)
            if stored_cfg is None and not self._is_default_scientific_config(expected_config):
                # Legacy unconfigured row cannot be reused under changed non-default parameters.
                return "compute_new", None, None
            return "quarantine_ambiguous", None, (
                f"AMBIGUOUS_STRUCTURAL_EVALUATIONS: Existing structural evaluation '{rec.evaluation_id}' "
                f"failed reuse verification ({reason})."
            )

        # Multiple existing records match the target evaluation identity.
        for rec in relevant_pool:
            ok, reason = self._validate_single_reusable_record(
                rec=rec,
                expected_sha256=artifact_sha256,
                expected_config=expected_config,
                allow_mock=allow_mock,
            )
            if not ok:
                return "quarantine_ambiguous", None, (
                    f"AMBIGUOUS_STRUCTURAL_EVALUATIONS: Multiple structural evaluations found ({len(relevant_pool)}) "
                    f"and equivalence/integrity could not be verified ({reason}); candidate quarantined without modifying records."
                )

        if not self._records_scientifically_equivalent(relevant_pool):
            return "quarantine_ambiguous", None, (
                f"AMBIGUOUS_STRUCTURAL_EVALUATIONS: Conflicting structural evaluation records ({len(relevant_pool)}) "
                f"exist for candidate '{candidate_id}' and target '{target_structure_id}:{target_chain_id}'; "
                "candidate quarantined without selecting by timestamp or creating new records."
            )

        # Deterministic selection strictly by evaluation_id ascending (never timestamp).
        canonical_rec = sorted(relevant_pool, key=lambda r: r.evaluation_id)[0]
        return "reuse_equivalent", canonical_rec, (
            f"Multiple scientifically equivalent structural evaluation records ({len(relevant_pool)}) already exist; "
            f"reusing canonical record '{canonical_rec.evaluation_id}' without creating additional rows."
        )

    @staticmethod
    def _validate_and_extract_transform(
        rec: StructuralEvaluationModel,
        prediction_rec: Optional[Any] = None,
    ) -> Tuple[Optional[List[List[float]]], Optional[List[float]], Optional[bool], Optional[str]]:
        """
        Validate persisted Kabsch transform, geometry validity, and artifact integrity
        before exposing an overlay transformation.

        Preserves exact persisted row-vector matrix R and translation t (never transposes):
            Q_target_frame = Q_candidate @ R + t

        Returns:
            (rotation_matrix, translation_vector, geometry_valid, diagnostic_warning)
        """
        if rec.evaluation_status != "evaluated":
            return (None, None, False if rec.evaluation_status == "failed" else None, None)

        try:
            artifact_ok = rec.verify_artifact_integrity()
        except Exception:
            artifact_ok = False
        if not artifact_ok:
            return (
                None,
                None,
                False,
                f"Structural evaluation '{rec.evaluation_id}' failed artifact integrity verification; overlay transform withheld.",
            )

        if (
            prediction_rec is not None
            and getattr(prediction_rec, "structure_file_sha256", None)
            and rec.artifact_sha256
            and str(prediction_rec.structure_file_sha256).strip().lower() != str(rec.artifact_sha256).strip().lower()
        ):
            return (
                None,
                None,
                False,
                f"Structural evaluation '{rec.evaluation_id}' artifact SHA-256 does not match prediction digest; overlay transform withheld.",
            )

        if rec.geometry_valid is not True:
            return (
                None,
                None,
                False,
                f"Structural evaluation '{rec.evaluation_id}' has invalid superposition geometry (geometry_valid={rec.geometry_valid!r}); overlay transform withheld.",
            )

        raw_rot = rec.rotation_matrix
        raw_trans = rec.translation_vector
        if not isinstance(raw_rot, (list, tuple)) or len(raw_rot) != 3:
            return (
                None,
                None,
                False,
                f"Structural evaluation '{rec.evaluation_id}' lacks a valid 3x3 rotation matrix; overlay transform withheld.",
            )

        rot_rows: List[List[float]] = []
        for row in raw_rot:
            if not isinstance(row, (list, tuple)) or len(row) != 3:
                return (
                    None,
                    None,
                    False,
                    f"Structural evaluation '{rec.evaluation_id}' has malformed rotation matrix dimensions; overlay transform withheld.",
                )
            clean_row: List[float] = []
            for cell in row:
                if isinstance(cell, bool) or not isinstance(cell, (int, float)):
                    return (
                        None,
                        None,
                        False,
                        f"Structural evaluation '{rec.evaluation_id}' contains non-numeric rotation entry; overlay transform withheld.",
                    )
                fval = float(cell)
                if not math.isfinite(fval):
                    return (
                        None,
                        None,
                        False,
                        f"Structural evaluation '{rec.evaluation_id}' contains non-finite rotation entry; overlay transform withheld.",
                    )
                clean_row.append(fval)
            rot_rows.append(clean_row)

        if not isinstance(raw_trans, (list, tuple)) or len(raw_trans) != 3:
            return (
                None,
                None,
                False,
                f"Structural evaluation '{rec.evaluation_id}' lacks a valid 3-element translation vector; overlay transform withheld.",
            )

        trans_vec: List[float] = []
        for cell in raw_trans:
            if isinstance(cell, bool) or not isinstance(cell, (int, float)):
                return (
                    None,
                    None,
                    False,
                    f"Structural evaluation '{rec.evaluation_id}' contains non-numeric translation entry; overlay transform withheld.",
                )
            fval = float(cell)
            if not math.isfinite(fval):
                return (
                    None,
                    None,
                    False,
                    f"Structural evaluation '{rec.evaluation_id}' contains non-finite translation entry; overlay transform withheld.",
                )
            trans_vec.append(fval)

        # Verify proper 3D rotation: det(R) ≈ +1 and R^T R ≈ I
        r00, r01, r02 = rot_rows[0]
        r10, r11, r12 = rot_rows[1]
        r20, r21, r22 = rot_rows[2]
        det_r = (
            r00 * (r11 * r22 - r12 * r21)
            - r01 * (r10 * r22 - r12 * r20)
            + r02 * (r10 * r21 - r11 * r20)
        )
        if not math.isfinite(det_r) or abs(det_r - 1.0) > 1e-3:
            return (
                None,
                None,
                False,
                f"Rotation matrix determinant ({det_r:.6f}) deviates from +1.0; overlay transform withheld.",
            )

        max_ortho_err = 0.0
        for i in range(3):
            for j in range(3):
                dot_ij = sum(rot_rows[k][i] * rot_rows[k][j] for k in range(3))
                expected = 1.0 if i == j else 0.0
                max_ortho_err = max(max_ortho_err, abs(dot_ij - expected))
        if max_ortho_err > 1e-2:
            return (
                None,
                None,
                False,
                f"Rotation matrix is not orthogonal (max |R^T R - I| = {max_ortho_err:.4e}); overlay transform withheld.",
            )

        return rot_rows, trans_vec, True, None

    def _resolve_canonical_record_for_history(
        self,
        session: Session,
        records: List[StructuralEvaluationModel],
        struct_repo: StructurePredictionRepository,
        generation_id: Optional[str] = None,
    ) -> Tuple[
        Optional[StructuralEvaluationModel],
        Optional[Any],
        Optional[str],
        Optional[List[str]],
        bool,
        Optional[str],
    ]:
        """
        Deterministically select canonical structural evaluation record using
        StructuralReconciliationService.resolve_reconciled_evaluation whenever multiple
        evaluated records exist. Fails closed (no arbitrary timestamp selection, transform withheld)
        on unreconciled, conflicting, or multi-identity evaluations.

        Returns:
            (selected_rec, matching_pred, reconciliation_id, reconciled_eval_ids, has_ambiguous, diag_warning)
        """
        if not records:
            return None, None, None, None, False, None

        evaluated_recs = [r for r in records if r.evaluation_status == "evaluated"]
        if not evaluated_recs:
            deterministic_other = sorted(records, key=lambda r: r.evaluation_id)[0]
            pred_rec = struct_repo.get_by_id(deterministic_other.prediction_id)
            return deterministic_other, pred_rec, None, None, False, None

        if len(evaluated_recs) == 1:
            rec = evaluated_recs[0]
            pred_rec = struct_repo.get_by_id(rec.prediction_id)
            return rec, pred_rec, None, None, False, None

        # Multiple evaluated records exist: group by exact core evaluation identity
        identities = {
            (r.candidate_id, r.prediction_id, r.target_structure_id, r.target_chain_id)
            for r in evaluated_recs
        }
        sorted_evals = sorted(evaluated_recs, key=lambda r: r.evaluation_id)
        if len(identities) > 1:
            fallback_rec = evaluated_recs[0]
            pred_rec = struct_repo.get_by_id(fallback_rec.prediction_id)
            return (
                fallback_rec,
                pred_rec,
                None,
                None,
                True,
                f"Ambiguous structural evaluations: {len(evaluated_recs)} evaluated records span {len(identities)} distinct evaluation identities; overlay transform withheld.",
            )

        cand_id, pred_id, target_struct_id, target_chain_id = next(iter(identities))
        pred_rec = struct_repo.get_by_id(pred_id)
        eff_gen_id = generation_id
        if not eff_gen_id and pred_rec is not None and isinstance(pred_rec.execution_metadata, dict):
            raw_gid = pred_rec.execution_metadata.get("generation_id")
            if isinstance(raw_gid, str) and raw_gid.strip():
                eff_gen_id = raw_gid.strip()

        if not eff_gen_id:
            return (
                evaluated_recs[0],
                pred_rec,
                None,
                None,
                True,
                f"Ambiguous structural evaluations ({len(evaluated_recs)} records) without authoritative generation_id attribution; cannot resolve reconciliation ledger; overlay transform withheld.",
            )

        from backend.services.structural_reconciliation_service import structural_reconciliation_service

        target_dir = (
            Path(self._structure_service.upload_dir)
            if self._structure_service is not None and getattr(self._structure_service, "upload_dir", None)
            else None
        )
        outcome = structural_reconciliation_service.resolve_reconciled_evaluation(
            session,
            generation_id=eff_gen_id,
            candidate_id=cand_id,
            prediction_id=pred_id,
            target_structure_id=target_struct_id,
            target_chain_id=target_chain_id,
            evaluated_records=evaluated_recs,
            prediction_record=pred_rec,
            target_structures_dir=target_dir,
        )
        if outcome.reconciled and outcome.selected_evaluation_id:
            canonical_rec = next(
                (r for r in sorted_evals if r.evaluation_id == outcome.selected_evaluation_id),
                None,
            )
            if canonical_rec is not None:
                return (
                    canonical_rec,
                    pred_rec,
                    outcome.reconciliation_id,
                    list(outcome.reconciled_evaluation_ids) if outcome.reconciled_evaluation_ids else None,
                    False,
                    None,
                )

        diag = (
            f"AMBIGUOUS_STRUCTURAL_EVALUATIONS ({outcome.failure_code or 'UNRECONCILED'}): "
            f"{outcome.failure_reason or 'Multiple evaluated records lack a valid canonical reconciliation.'} "
            "Overlay transform withheld."
        )
        return (
            evaluated_recs[0],
            pred_rec,
            outcome.reconciliation_id,
            None,
            True,
            diag,
        )

    def _assemble_item_from_model(
        self,
        *,
        rec: StructuralEvaluationModel,
        display_candidate_id: str,
        target_len: Optional[int],
        cand_len: Optional[int],
        mean_plddt: Optional[float],
        matching_pred: Optional[Any] = None,
        reconciliation_id: Optional[str] = None,
        reconciled_evaluation_ids: Optional[List[str]] = None,
        has_ambiguous_evaluations: bool = False,
        extra_warnings: Optional[List[Optional[str]]] = None,
    ) -> CandidateStructuralEvaluationItem:
        """Assemble CandidateStructuralEvaluationItem with validated transform and reconciliation metadata."""
        warn_list: List[str] = []
        if isinstance(rec.warnings_json, dict):
            raw_warns = rec.warnings_json.get("warnings", [])
            if isinstance(raw_warns, list):
                warn_list = [str(w) for w in raw_warns]
        if extra_warnings:
            for ew in extra_warnings:
                if ew and ew not in warn_list:
                    warn_list.append(ew)

        valid_pairs = rec.valid_coordinate_pair_count
        t_aln_cov = (
            round(float(valid_pairs) / float(target_len), 4)
            if (valid_pairs is not None and target_len and target_len > 0)
            else None
        )
        c_aln_cov = (
            round(float(valid_pairs) / float(cand_len), 4)
            if (valid_pairs is not None and cand_len and cand_len > 0)
            else None
        )

        aln_pair_id = None
        if (
            rec.sequence_identity is not None
            and target_len
            and target_len > 0
            and valid_pairs
            and valid_pairs > 0
        ):
            id_pairs = round(rec.sequence_identity * target_len)
            aln_pair_id = round(float(id_pairs) / float(valid_pairs), 4)

        if has_ambiguous_evaluations:
            rot_out: Optional[List[List[float]]] = None
            trans_out: Optional[List[float]] = None
            geom_out: Optional[bool] = False
        else:
            rot_out, trans_out, geom_out, geom_warn = self._validate_and_extract_transform(
                rec, prediction_rec=matching_pred
            )
            if geom_warn and geom_warn not in warn_list:
                warn_list.append(geom_warn)

        return CandidateStructuralEvaluationItem(
            candidate_id=display_candidate_id,
            evaluation_id=rec.evaluation_id,
            status=rec.evaluation_status,
            prediction_id=rec.prediction_id,
            aligned_rmsd=rec.ca_rmsd_angstrom,
            tm_score=rec.fixed_alignment_tm_score,
            tm_score_type=rec.tm_score_type or "fixed_alignment_tm_score",
            d0_angstrom=rec.d0_angstrom,
            alignment_length=valid_pairs,
            sequence_identity=rec.sequence_identity,
            aligned_pair_identity=aln_pair_id,
            target_structure_id=rec.target_structure_id,
            target_chain_id=rec.target_chain_id,
            candidate_chain_id=rec.candidate_chain_id,
            mean_plddt=mean_plddt,
            target_coordinate_coverage=rec.target_coordinate_coverage,
            candidate_coordinate_coverage=rec.candidate_coordinate_coverage,
            target_alignment_coverage=t_aln_cov,
            candidate_alignment_coverage=c_aln_cov,
            is_mock=rec.is_mock,
            error_message=rec.error_message,
            skip_reason=rec.skip_reason,
            comparison_warnings=warn_list,
            evaluated_at=_format_utc_iso(rec.created_at),
            rotation_matrix=rot_out,
            translation_vector=trans_out,
            geometry_valid=geom_out,
            reconciliation_id=reconciliation_id,
            reconciled_evaluation_ids=reconciled_evaluation_ids,
            has_ambiguous_evaluations=has_ambiguous_evaluations,
        )

    def _build_reused_evaluation_item(
        self,
        rec: StructuralEvaluationModel,
        display_candidate_id: str,
        target_len: Optional[int],
        cand_len: Optional[int],
        mean_plddt: Optional[float],
        extra_warning: Optional[str] = None,
    ) -> CandidateStructuralEvaluationItem:
        """Construct CandidateStructuralEvaluationItem from a persisted StructuralEvaluationModel."""
        return self._assemble_item_from_model(
            rec=rec,
            display_candidate_id=display_candidate_id,
            target_len=target_len,
            cand_len=cand_len,
            mean_plddt=mean_plddt,
            has_ambiguous_evaluations=False,
            extra_warnings=[extra_warning] if extra_warning else None,
        )

    @staticmethod
    def _build_quarantine_evaluation_item(
        display_candidate_id: str,
        prediction_id: Optional[str],
        target_structure_id: str,
        target_chain_id: str,
        candidate_chain_id: Optional[str],
        mean_plddt: Optional[float],
        is_mock: bool,
        diag_msg: Optional[str],
        evaluated_at: str,
    ) -> CandidateStructuralEvaluationItem:
        """Build a fail-closed quarantine item for ambiguous or unverified structural evaluations."""
        return CandidateStructuralEvaluationItem(
            candidate_id=display_candidate_id,
            evaluation_id=None,
            status="failed",
            prediction_id=prediction_id,
            target_structure_id=target_structure_id,
            target_chain_id=target_chain_id,
            candidate_chain_id=candidate_chain_id,
            mean_plddt=mean_plddt,
            is_mock=is_mock,
            error_message=diag_msg,
            comparison_warnings=[diag_msg] if diag_msg else [],
            evaluated_at=evaluated_at,
        )

    def evaluate_generation_candidate_structures(
        self,
        generation_id: str,
        allow_mock: bool = False,
    ) -> GenerationStructuralEvaluationResponse:
        """
        Evaluates all eligible predicted candidate structures in a generation against the target structure.

        Args:
            generation_id: Unique generation identifier.
            allow_mock: Explicit opt-in required to allow comparisons involving synthetic mock doubles.

        Returns:
            GenerationStructuralEvaluationResponse summarizing evaluated, skipped, and failed candidates.

        Raises:
            HTTPException: 400 if generation_id is unsafe or escapes canonical prediction root.
                           404 if generation or target structure not found.
                           400 if target structure fails parsing or mock quarantine.
        """
        # 1. Validate generation_id as a safe single path component (Level A Containment)
        if not generation_id or not isinstance(generation_id, str) or not generation_id.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Generation ID must be a non-empty string.",
            )

        gen_id_clean = generation_id.strip()
        if (
            ".." in gen_id_clean
            or "/" in gen_id_clean
            or "\\" in gen_id_clean
            or ":" in gen_id_clean
            or gen_id_clean in {".", ".."}
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid generation ID '{generation_id}': contains unsafe path traversal or separator characters.",
            )

        # 2. Resolve configured canonical prediction root and generation directory
        canonical_pred_root = self.predicted_structures_dir.resolve()
        gen_prediction_dir = (canonical_pred_root / gen_id_clean).resolve()

        # Enforce Generation-Directory Containment (Level A):
        # - Must not equal the prediction root itself
        # - Must be a strict descendant of canonical_pred_root
        # - Symlinks that resolve outside canonical_pred_root are rejected
        try:
            is_valid_gen_dir = (
                gen_prediction_dir.is_relative_to(canonical_pred_root)
                and gen_prediction_dir != canonical_pred_root
            )
        except (ValueError, TypeError, AttributeError):
            is_valid_gen_dir = False

        if not is_valid_gen_dir:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Generation prediction directory '{gen_id_clean}' escapes canonical prediction root.",
            )

        # Acquire per-generation serialization lock to prevent same-process concurrent duplicate inserts
        gen_lock = _get_generation_evaluation_lock(gen_id_clean)
        with gen_lock:
            return self._evaluate_generation_candidate_structures_locked(
                generation_id=gen_id_clean,
                allow_mock=allow_mock,
            )

    def _evaluate_generation_candidate_structures_locked(
        self,
        generation_id: str,
        allow_mock: bool = False,
    ) -> GenerationStructuralEvaluationResponse:
        gen_id_clean = generation_id
        canonical_pred_root = self.predicted_structures_dir.resolve()
        gen_prediction_dir = (canonical_pred_root / gen_id_clean).resolve()

        # 3. Retrieve generation job
        gen_resp = self._generation_service.get_generation(gen_id_clean)

        # 4. Retrieve target structure metadata and path
        target_meta = self._structure_service.get_structure(gen_resp.structure_id)
        if not target_meta:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Target structure '{gen_resp.structure_id}' not found in storage.",
            )

        if isinstance(target_meta, str):
            target_path = Path(target_meta)
        elif hasattr(target_meta, "file_path"):
            target_path = Path(target_meta.file_path)
        else:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Target structure metadata for '{gen_resp.structure_id}' is invalid.",
            )

        if not target_path.exists() or not target_path.is_file():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Target structure file for '{gen_resp.structure_id}' is missing from disk.",
            )

        # 5. Parse target structure
        try:
            target_record = self.parser.parse(
                file_input=target_path,
                structure_id=gen_resp.structure_id,
                chain_id=gen_resp.selected_chain,
                is_mock=False,
            )
        except Exception as err:
            logger.error("Failed to parse target structure '%s': %s", gen_resp.structure_id, str(err))
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Failed to parse target structure: {str(err)}",
            )

        if not allow_mock and target_record.metadata.is_mock:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Target structure is flagged as mock test fixture and rejected by mock quarantine policy.",
            )

        target_artifact_sha256 = (
            target_record.metadata.source_file_sha256.lower()
            if getattr(target_record.metadata, "source_file_sha256", None)
            else hashlib.sha256(target_path.read_bytes()).hexdigest().lower()
        )

        # 6. Process each candidate
        total_candidates = len(gen_resp.candidates)
        evaluated_count = 0
        skipped_count = 0
        failed_count = 0
        items: List[CandidateStructuralEvaluationItem] = []
        db_ops: List[Dict[str, Any]] = []

        batch_eval_time = datetime.now(timezone.utc)
        now_iso = _format_utc_iso(batch_eval_time)

        for cand in gen_resp.candidates:
            cid = cand.candidate_id
            mean_plddt = cand.structural_metrics.mean_plddt
            is_mock_cand = cand.structural_metrics.is_mock

            # Case A: Candidate has not completed structure prediction
            if cand.structure_prediction_status != "completed" or not cand.predicted_structure_path:
                skipped_count += 1
                skip_reason = (
                    f"Candidate does not have a completed 3D structure prediction "
                    f"(status: '{cand.structure_prediction_status}')."
                )
                item = CandidateStructuralEvaluationItem(
                    candidate_id=cid,
                    status="skipped",
                    skip_reason=skip_reason,
                    mean_plddt=mean_plddt,
                    is_mock=is_mock_cand,
                    evaluated_at=now_iso,
                )
                items.append(item)
                db_ops.append({
                    "cand": cand,
                    "item": item,
                    "comp_result": None,
                    "cand_record": None,
                    "detected_mock": is_mock_cand,
                })
                continue

            # Defensively resolve predicted structure path and verify containment (Level B)
            raw_val = cand.predicted_structure_path
            raw_str = raw_val.strip() if isinstance(raw_val, str) else str(raw_val).strip()
            raw_path = Path(raw_str)

            # Canonical path convention: {generation_id}/{candidate_id}.pdb (relative to canonical_pred_root)
            # Absolute paths are accepted only if they reside strictly inside gen_prediction_dir
            # Explicit legacy compatibility: 'results/predicted_structures/{generation_id}/{candidate_id}.pdb'
            legacy_prefix = "results/predicted_structures/"
            legacy_prefix_win = "results\\predicted_structures\\"

            if raw_path.is_absolute():
                candidate_full_path = raw_path
            elif raw_str.startswith(legacy_prefix):
                cleaned_rel = raw_str[len(legacy_prefix):]
                candidate_full_path = canonical_pred_root / cleaned_rel
            elif raw_str.startswith(legacy_prefix_win):
                cleaned_rel = raw_str[len(legacy_prefix_win):]
                candidate_full_path = canonical_pred_root / cleaned_rel
            else:
                candidate_full_path = canonical_pred_root / raw_path

            resolved_cand_path = candidate_full_path.resolve()

            # Path Containment:
            # 1. Path must be a strict descendant of gen_prediction_dir
            # 2. Cannot escape through symlinks, parent directory traversal (..), or absolute paths
            # 3. Cannot point to the directory itself
            try:
                is_descendant = (
                    resolved_cand_path.is_relative_to(gen_prediction_dir)
                    and resolved_cand_path != gen_prediction_dir
                )
            except (ValueError, TypeError, AttributeError):
                is_descendant = False

            if not is_descendant:
                failed_count += 1
                item = CandidateStructuralEvaluationItem(
                    candidate_id=cid,
                    status="failed",
                    error_message="Predicted structure path is outside permitted generation prediction directory.",
                    mean_plddt=mean_plddt,
                    is_mock=is_mock_cand,
                    evaluated_at=now_iso,
                )
                items.append(item)
                db_ops.append({
                    "cand": cand,
                    "item": item,
                    "comp_result": None,
                    "cand_record": None,
                    "detected_mock": is_mock_cand,
                })
                continue

            # Case B: File does not exist
            if not resolved_cand_path.exists():
                failed_count += 1
                item = CandidateStructuralEvaluationItem(
                    candidate_id=cid,
                    status="failed",
                    error_message="Predicted structure file not found on disk.",
                    mean_plddt=mean_plddt,
                    is_mock=is_mock_cand,
                    evaluated_at=now_iso,
                )
                items.append(item)
                db_ops.append({
                    "cand": cand,
                    "item": item,
                    "comp_result": None,
                    "cand_record": None,
                    "detected_mock": is_mock_cand,
                })
                continue

            # Case C: Path points to a directory rather than a regular file
            if resolved_cand_path.is_dir():
                failed_count += 1
                item = CandidateStructuralEvaluationItem(
                    candidate_id=cid,
                    status="failed",
                    error_message="Predicted structure path is a directory, not a regular file.",
                    mean_plddt=mean_plddt,
                    is_mock=is_mock_cand,
                    evaluated_at=now_iso,
                )
                items.append(item)
                db_ops.append({
                    "cand": cand,
                    "item": item,
                    "comp_result": None,
                    "cand_record": None,
                    "detected_mock": is_mock_cand,
                })
                continue

            if not resolved_cand_path.is_file():
                failed_count += 1
                item = CandidateStructuralEvaluationItem(
                    candidate_id=cid,
                    status="failed",
                    error_message="Predicted structure path is not a regular file.",
                    mean_plddt=mean_plddt,
                    is_mock=is_mock_cand,
                    evaluated_at=now_iso,
                )
                items.append(item)
                db_ops.append({
                    "cand": cand,
                    "item": item,
                    "comp_result": None,
                    "cand_record": None,
                    "detected_mock": is_mock_cand,
                })
                continue

            # Case D: File empty (0 bytes)
            try:
                file_size = resolved_cand_path.stat().st_size
            except Exception as e:
                failed_count += 1
                item = CandidateStructuralEvaluationItem(
                    candidate_id=cid,
                    status="failed",
                    error_message=f"Failed to access predicted structure file: {str(e)}",
                    mean_plddt=mean_plddt,
                    is_mock=is_mock_cand,
                    evaluated_at=now_iso,
                )
                items.append(item)
                db_ops.append({
                    "cand": cand,
                    "item": item,
                    "comp_result": None,
                    "cand_record": None,
                    "detected_mock": is_mock_cand,
                    "artifact_bytes": None,
                    "snapshot_sha256": None,
                    "snapshot_path": None,
                    "pred_id": None,
                })
                continue

            if file_size == 0:
                failed_count += 1
                item = CandidateStructuralEvaluationItem(
                    candidate_id=cid,
                    status="failed",
                    error_message="Predicted structure file is empty (0 bytes).",
                    mean_plddt=mean_plddt,
                    is_mock=is_mock_cand,
                    evaluated_at=now_iso,
                )
                items.append(item)
                db_ops.append({
                    "cand": cand,
                    "item": item,
                    "comp_result": None,
                    "cand_record": None,
                    "detected_mock": is_mock_cand,
                    "artifact_bytes": None,
                    "snapshot_sha256": None,
                    "snapshot_path": None,
                    "pred_id": None,
                })
                continue

            # Read authoritative artifact byte snapshot from disk ONCE
            try:
                artifact_bytes = resolved_cand_path.read_bytes()
            except Exception as read_err:
                failed_count += 1
                item = CandidateStructuralEvaluationItem(
                    candidate_id=cid,
                    status="failed",
                    error_message=f"Failed to read predicted structure file: {str(read_err)}",
                    mean_plddt=mean_plddt,
                    is_mock=is_mock_cand,
                    evaluated_at=now_iso,
                )
                items.append(item)
                db_ops.append({
                    "cand": cand,
                    "item": item,
                    "comp_result": None,
                    "cand_record": None,
                    "detected_mock": is_mock_cand,
                    "artifact_bytes": None,
                    "snapshot_sha256": None,
                    "snapshot_path": None,
                    "pred_id": None,
                })
                continue

            snapshot_sha256 = hashlib.sha256(artifact_bytes).hexdigest().lower()

            # Case E: Mock quarantine inspection from snapshot bytes
            sample_text = artifact_bytes[:4000].decode("latin1", errors="ignore")
            detected_mock = (PDB_MOCK_MARKER in sample_text) or is_mock_cand
            if detected_mock and not allow_mock:
                failed_count += 1
                item = CandidateStructuralEvaluationItem(
                    candidate_id=cid,
                    status="failed",
                    error_message="Candidate structure rejected by scientific mock quarantine policy.",
                    mean_plddt=mean_plddt,
                    is_mock=True,
                    evaluated_at=now_iso,
                )
                items.append(item)
                db_ops.append({
                    "cand": cand,
                    "item": item,
                    "comp_result": None,
                    "cand_record": None,
                    "detected_mock": True,
                    "artifact_bytes": artifact_bytes,
                    "snapshot_sha256": snapshot_sha256,
                    "snapshot_path": None,
                    "pred_id": None,
                })
                continue

            # Case F: Parse candidate structure directly from verified in-memory byte snapshot
            try:
                cand_record = self.parser.parse(
                    file_input=artifact_bytes,
                    structure_id=cid,
                    candidate_sequence=cand.sequence,
                    is_mock=detected_mock,
                )
            except Exception as parse_err:
                failed_count += 1
                item = CandidateStructuralEvaluationItem(
                    candidate_id=cid,
                    status="failed",
                    error_message=f"Failed to parse predicted structure: {str(parse_err)}",
                    mean_plddt=mean_plddt,
                    is_mock=detected_mock,
                    evaluated_at=now_iso,
                )
                items.append(item)
                db_ops.append({
                    "cand": cand,
                    "item": item,
                    "comp_result": None,
                    "cand_record": None,
                    "detected_mock": detected_mock,
                    "snapshot_sha256": snapshot_sha256,
                    "snapshot_path": None,
                    "pred_id": None,
                })
                continue

            # Byte-identity verification: Cryptographically assert that parsed coordinates match snapshot
            if cand_record.metadata.source_file_sha256.lower() != snapshot_sha256.lower():
                raise PredictionArtifactMismatchError(
                    f"Parsed candidate record hash '{cand_record.metadata.source_file_sha256}' "
                    f"diverged from verified snapshot hash '{snapshot_sha256}'."
                )

            # Mandatory Artifact Integrity Verification (Pre-Evaluation):
            # Before structural comparison or coordinate evaluation begins:
            # 1. Resolve exact StructurePredictionModel row (explicit prediction_id or unique path fallback).
            # 2. Verify structure_file_sha256 is NOT NULL, NOT empty, and valid 64-char hexadecimal.
            # 3. Cryptographically verify that in-memory byte snapshot matches recorded SHA-256.
            # 4. If any condition fails, raise PredictionArtifactMismatchError (or specific structural error).
            associated_pred_id = getattr(cand, "prediction_id", None)
            if self._session_factory is not None:
                with session_scope(self._session_factory) as pre_session:
                    cand_repo_pre = CandidateRepository(pre_session)
                    struct_repo_pre = StructurePredictionRepository(pre_session)
                    cand_model_pre = _resolve_candidate_model(
                        cand_repo=cand_repo_pre,
                        session=pre_session,
                        candidate_id=cand.candidate_id,
                        expected_sequence=cand.sequence,
                    )
                    if getattr(cand, "prediction_id", None):
                        target_pid = cand.prediction_id
                        exact_pred = struct_repo_pre.get_by_id(target_pid)
                        if exact_pred is None:
                            raise StructurePredictionNotFoundError(
                                f"Prediction ID '{target_pid}' referenced by candidate '{cand.candidate_id}' not found."
                            )
                        if exact_pred.candidate_id != cand_model_pre.candidate_id:
                            raise StructurePredictionMismatchError(
                                f"Prediction ID '{target_pid}' belongs to candidate '{exact_pred.candidate_id}', not '{cand_model_pre.candidate_id}'."
                            )
                        if exact_pred.status != "completed":
                            raise StructurePredictionMismatchError(
                                f"Prediction ID '{target_pid}' has status '{exact_pred.status}', expected 'completed'."
                            )
                        if exact_pred.output_structure_path:
                            p_raw = Path(exact_pred.output_structure_path)
                            p_resolved = p_raw.resolve() if p_raw.is_absolute() else (canonical_pred_root / p_raw).resolve()
                            if p_resolved != resolved_cand_path:
                                raise PredictionArtifactMismatchError(
                                    f"Prediction '{target_pid}' artifact path '{exact_pred.output_structure_path}' does not match evaluated file path."
                                )
                        _validate_prediction_generation_identity(
                            prediction=exact_pred,
                            requested_generation_id=generation_id,
                            canonical_pred_root=canonical_pred_root,
                        )
                        _verify_artifact_bytes_sha256(
                            prediction_id=target_pid,
                            stored_hash=exact_pred.structure_file_sha256,
                            artifact_bytes=artifact_bytes,
                        )
                        associated_pred_id = exact_pred.prediction_id
                    else:
                        preds_pre = struct_repo_pre.list_history(cand_model_pre.candidate_id)
                        completed_preds = [p for p in preds_pre if p.status == "completed"]
                        if not completed_preds:
                            raise StructurePredictionNotFoundError(
                                f"Candidate '{cand.candidate_id}' has no completed structure prediction in persistence."
                            )
                        path_matches = []
                        for p in completed_preds:
                            if not p.output_structure_path:
                                continue
                            p_raw = Path(p.output_structure_path)
                            p_resolved = p_raw.resolve() if p_raw.is_absolute() else (canonical_pred_root / p_raw).resolve()
                            if p_resolved == resolved_cand_path:
                                path_matches.append(p)
                        if not path_matches:
                            raise StructurePredictionNotFoundError(
                                f"No completed structure prediction found matching artifact path for candidate '{cand.candidate_id}'."
                            )
                        if len(path_matches) == 1:
                            fallback_pred = path_matches[0]
                            _validate_prediction_generation_identity(
                                prediction=fallback_pred,
                                requested_generation_id=generation_id,
                                canonical_pred_root=canonical_pred_root,
                            )
                        else:
                            # Disambiguate by generation_id in execution_metadata
                            gen_matches = [
                                p for p in path_matches
                                if p.execution_metadata and p.execution_metadata.get("generation_id") == generation_id
                            ]
                            if len(gen_matches) == 1:
                                fallback_pred = gen_matches[0]
                                _validate_prediction_generation_identity(
                                    prediction=fallback_pred,
                                    requested_generation_id=generation_id,
                                    canonical_pred_root=canonical_pred_root,
                                )
                            else:
                                raise StructurePredictionMismatchError(
                                    f"Multiple completed structure predictions match artifact for candidate '{cand.candidate_id}'. Explicit prediction_id required."
                                )
                        _verify_artifact_bytes_sha256(
                            prediction_id=fallback_pred.prediction_id,
                            stored_hash=fallback_pred.structure_file_sha256,
                            artifact_bytes=artifact_bytes,
                        )
                        associated_pred_id = fallback_pred.prediction_id

            # Store immutable content-addressed artifact snapshot
            snapshot_filename = f"{snapshot_sha256}.pdb"
            snapshot_rel_path = f".snapshots/{snapshot_filename}"
            snapshot_full_path = self.snapshots_dir / snapshot_filename
            try:
                self.snapshots_dir.mkdir(parents=True, exist_ok=True)
                need_write = True
                if snapshot_full_path.exists():
                    try:
                        existing_bytes = snapshot_full_path.read_bytes()
                        if hashlib.sha256(existing_bytes).hexdigest().lower() == snapshot_sha256.lower():
                            need_write = False
                    except Exception:
                        need_write = True
                if need_write:
                    import os
                    temp_path = self.snapshots_dir / f".tmp_{uuid.uuid4().hex}"
                    temp_path.write_bytes(artifact_bytes)
                    os.replace(temp_path, snapshot_full_path)
            except Exception as snap_err:
                logger.warning("Failed to write convenience snapshot to '%s': %s", snapshot_full_path, snap_err)

            # Case F: Candidate sequence concordance verification
            norm_cand_seq = (cand.sequence or "").strip().upper()
            norm_pdb_seq = (cand_record.extracted_sequence or "").strip().upper()
            if norm_cand_seq != norm_pdb_seq:
                failed_count += 1
                item = CandidateStructuralEvaluationItem(
                    candidate_id=cid,
                    status="failed",
                    error_message=(
                        f"Predicted structure sequence does not match candidate sequence "
                        f"(expected {len(norm_cand_seq)} aa, observed {len(norm_pdb_seq)} aa in structure)."
                    ),
                    mean_plddt=mean_plddt,
                    is_mock=detected_mock,
                    evaluated_at=now_iso,
                )
                items.append(item)
                db_ops.append({
                    "cand": cand,
                    "item": item,
                    "comp_result": None,
                    "cand_record": cand_record,
                    "detected_mock": detected_mock,
                    "artifact_bytes": artifact_bytes,
                    "snapshot_sha256": snapshot_sha256,
                    "snapshot_path": snapshot_full_path,
                    "pred_id": associated_pred_id,
                })
                continue

            expected_eval_config = self._get_evaluation_config(
                target_artifact_sha256=target_artifact_sha256,
                detected_mock=detected_mock,
            )

            # Idempotency & ambiguity check against existing persisted evaluations before computation
            if self._session_factory is not None and associated_pred_id:
                reused_item: Optional[CandidateStructuralEvaluationItem] = None
                quarantine_item: Optional[CandidateStructuralEvaluationItem] = None
                with session_scope(self._session_factory) as idemp_session:
                    cand_repo_idemp = CandidateRepository(idemp_session)
                    cand_model_idemp = _resolve_candidate_model(
                        cand_repo=cand_repo_idemp,
                        session=idemp_session,
                        candidate_id=cand.candidate_id,
                        expected_sequence=cand.sequence,
                    )
                    action, existing_rec, diag_msg = self._inspect_existing_evaluations(
                        session=idemp_session,
                        candidate_id=cand_model_idemp.candidate_id,
                        prediction_id=associated_pred_id,
                        target_structure_id=gen_resp.structure_id,
                        target_chain_id=target_record.selected_chain,
                        artifact_sha256=snapshot_sha256,
                        expected_config=expected_eval_config,
                        allow_mock=allow_mock,
                    )
                    if action in ("reuse", "reuse_equivalent") and existing_rec is not None:
                        reused_item = self._build_reused_evaluation_item(
                            rec=existing_rec,
                            display_candidate_id=cid,
                            target_len=target_record.sequence_length,
                            cand_len=cand_record.sequence_length,
                            mean_plddt=mean_plddt,
                            extra_warning=diag_msg,
                        )
                    elif action == "quarantine_ambiguous":
                        quarantine_item = self._build_quarantine_evaluation_item(
                            display_candidate_id=cid,
                            prediction_id=associated_pred_id,
                            target_structure_id=gen_resp.structure_id,
                            target_chain_id=target_record.selected_chain,
                            candidate_chain_id=cand_record.selected_chain,
                            mean_plddt=mean_plddt,
                            is_mock=detected_mock,
                            diag_msg=diag_msg,
                            evaluated_at=now_iso,
                        )

                if reused_item is not None:
                    evaluated_count += 1
                    items.append(reused_item)
                    continue

                if quarantine_item is not None:
                    failed_count += 1
                    items.append(quarantine_item)
                    continue

            # Case G: Execute 3D structural comparison
            try:
                comp_result = self.comparator.compare(
                    target_record=target_record,
                    candidate_record=cand_record,
                    allow_mock=allow_mock,
                )
            except Exception as comp_err:
                failed_count += 1
                item = CandidateStructuralEvaluationItem(
                    candidate_id=cid,
                    status="failed",
                    error_message=f"Structural comparison computation failed: {str(comp_err)}",
                    mean_plddt=mean_plddt,
                    is_mock=detected_mock,
                    evaluated_at=now_iso,
                )
                items.append(item)
                db_ops.append({
                    "cand": cand,
                    "item": item,
                    "comp_result": None,
                    "cand_record": cand_record,
                    "detected_mock": detected_mock,
                    "artifact_bytes": artifact_bytes,
                    "snapshot_sha256": snapshot_sha256,
                    "snapshot_path": snapshot_full_path,
                    "pred_id": associated_pred_id,
                })
                continue

            # Case H: Validate comparison geometry and coordinate sufficiency
            if not comp_result.geometry_valid or comp_result.valid_coordinate_pair_count < 3:
                failed_count += 1
                err_msg = (
                    "; ".join(comp_result.comparison_errors)
                    if comp_result.comparison_errors
                    else "; ".join(comp_result.comparison_warnings)
                )
                item = CandidateStructuralEvaluationItem(
                    candidate_id=cid,
                    status="failed",
                    aligned_rmsd=None,
                    tm_score=None,
                    tm_score_type="fixed_alignment_tm_score",
                    d0_angstrom=comp_result.d0_angstrom,
                    alignment_length=comp_result.valid_coordinate_pair_count,
                    sequence_identity=comp_result.sequence_identity,
                    target_structure_id=gen_resp.structure_id,
                    target_chain_id=target_record.selected_chain,
                    candidate_chain_id=cand_record.selected_chain,
                    mean_plddt=mean_plddt,
                    is_mock=detected_mock,
                    error_message=err_msg or "Insufficient mutually resolved C-alpha coordinates for 3D superposition.",
                    comparison_warnings=comp_result.comparison_warnings,
                    evaluated_at=now_iso,
                )
                items.append(item)
                db_ops.append({
                    "cand": cand,
                    "item": item,
                    "comp_result": comp_result,
                    "cand_record": cand_record,
                    "detected_mock": detected_mock,
                    "artifact_bytes": artifact_bytes,
                    "snapshot_sha256": snapshot_sha256,
                    "snapshot_path": snapshot_full_path,
                    "pred_id": associated_pred_id,
                })
                continue

            # Successful evaluation!
            evaluated_count += 1

            t_len = target_record.sequence_length
            c_len = cand_record.sequence_length
            t_aln_cov = (
                round(float(comp_result.valid_coordinate_pair_count) / float(t_len), 4)
                if t_len and t_len > 0
                else None
            )
            c_aln_cov = (
                round(float(comp_result.valid_coordinate_pair_count) / float(c_len), 4)
                if c_len and c_len > 0
                else None
            )

            aln_pair_id = None
            if (
                comp_result.valid_coordinate_pair_count
                and comp_result.valid_coordinate_pair_count > 0
            ):
                if (
                    comp_result.alignment_result
                    and hasattr(comp_result.alignment_result, "identity_count")
                    and comp_result.alignment_result.identity_count is not None
                ):
                    aln_pair_id = round(
                        float(comp_result.alignment_result.identity_count)
                        / float(comp_result.valid_coordinate_pair_count),
                        4,
                    )
                elif comp_result.sequence_identity is not None and t_len and t_len > 0:
                    id_pairs = round(comp_result.sequence_identity * t_len)
                    aln_pair_id = round(float(id_pairs) / float(comp_result.valid_coordinate_pair_count), 4)

            item = CandidateStructuralEvaluationItem(
                candidate_id=cid,
                status="evaluated",
                prediction_id=associated_pred_id,
                aligned_rmsd=comp_result.ca_rmsd_angstrom,
                tm_score=comp_result.fixed_alignment_tm_score,
                tm_score_type="fixed_alignment_tm_score",
                d0_angstrom=comp_result.d0_angstrom,
                alignment_length=comp_result.valid_coordinate_pair_count,
                sequence_identity=comp_result.sequence_identity,
                aligned_pair_identity=aln_pair_id,
                target_structure_id=gen_resp.structure_id,
                target_chain_id=target_record.selected_chain,
                candidate_chain_id=cand_record.selected_chain,
                mean_plddt=mean_plddt,
                target_coordinate_coverage=comp_result.target_coordinate_coverage,
                candidate_coordinate_coverage=comp_result.candidate_coordinate_coverage,
                target_alignment_coverage=t_aln_cov,
                candidate_alignment_coverage=c_aln_cov,
                is_mock=detected_mock,
                comparison_warnings=comp_result.comparison_warnings,
                evaluated_at=now_iso,
                rotation_matrix=(
                    [list(row) for row in comp_result.rotation_matrix]
                    if comp_result.geometry_valid and comp_result.rotation_matrix
                    else None
                ),
                translation_vector=(
                    list(comp_result.translation_vector)
                    if comp_result.geometry_valid and comp_result.translation_vector
                    else None
                ),
                geometry_valid=comp_result.geometry_valid,
                has_ambiguous_evaluations=False,
            )
            items.append(item)
            db_ops.append({
                "cand": cand,
                "item": item,
                "item_idx": len(items) - 1,
                "comp_result": comp_result,
                "cand_record": cand_record,
                "detected_mock": detected_mock,
                "artifact_bytes": artifact_bytes,
                "snapshot_sha256": snapshot_sha256,
                "snapshot_path": snapshot_full_path,
                "pred_id": associated_pred_id,
                "expected_eval_config": expected_eval_config,
            })

        # 7. Persist structural evaluations if session factory is configured
        if self._session_factory is not None:
            try:
                with session_scope(self._session_factory) as session:
                    # Acquire SQLite RESERVED write lock explicitly BEFORE any query/PRAGMA in this session.
                    # This avoids SQLAlchemy's autobegin running a prior statement before BEGIN IMMEDIATE;
                    # sqlite3 connection timeout / configure_sqlite_engine busy_timeout protects initial wait.
                    if session.bind is not None and session.bind.dialect.name == "sqlite" and not session.in_transaction():
                        session.execute(text("BEGIN IMMEDIATE"))
                        session.execute(text("PRAGMA busy_timeout = 5000"))

                    cand_repo = CandidateRepository(session)
                    struct_repo = StructurePredictionRepository(session)
                    eval_repo = StructuralEvaluationRepository(session)

                    for op in db_ops:
                        cand_ref = op["cand"]
                        eval_item = op["item"]
                        c_result = op["comp_result"]
                        c_rec = op["cand_record"]
                        is_mock_flag = op["detected_mock"]
                        snap_sha = op.get("snapshot_sha256")
                        snap_full_path = op.get("snapshot_path")
                        pred_id = op.get("pred_id")

                        cand_model = _resolve_candidate_model(
                            cand_repo=cand_repo,
                            session=session,
                            candidate_id=cand_ref.candidate_id,
                            expected_sequence=cand_ref.sequence,
                        )

                        if eval_item.status == "evaluated":
                            if not pred_id:
                                raise StructurePredictionNotFoundError(
                                    f"No structure prediction resolved for candidate '{cand_ref.candidate_id}'."
                                )
                            eval_item.prediction_id = pred_id

                            # Re-verify idempotency inside write-locked SQLite transaction against concurrent writers
                            op_config = op.get("expected_eval_config") or self._get_evaluation_config(
                                target_artifact_sha256=target_artifact_sha256,
                                detected_mock=is_mock_flag,
                            )
                            if snap_sha:
                                tx_action, tx_existing, tx_msg = self._inspect_existing_evaluations(
                                    session=session,
                                    candidate_id=cand_model.candidate_id,
                                    prediction_id=pred_id,
                                    target_structure_id=gen_resp.structure_id,
                                    target_chain_id=target_record.selected_chain,
                                    artifact_sha256=snap_sha,
                                    expected_config=op_config,
                                    allow_mock=allow_mock,
                                )
                                if tx_action in ("reuse", "reuse_equivalent") and tx_existing is not None:
                                    reused_tx_item = self._build_reused_evaluation_item(
                                        rec=tx_existing,
                                        display_candidate_id=cand_ref.candidate_id,
                                        target_len=target_record.sequence_length,
                                        cand_len=c_rec.sequence_length if c_rec else None,
                                        mean_plddt=cand_ref.structural_metrics.mean_plddt,
                                        extra_warning=tx_msg,
                                    )
                                    idx_pos = op.get("item_idx")
                                    if isinstance(idx_pos, int) and 0 <= idx_pos < len(items):
                                        items[idx_pos] = reused_tx_item
                                    continue
                                if tx_action == "quarantine_ambiguous":
                                    idx_pos = op.get("item_idx")
                                    quarantine_tx_item = self._build_quarantine_evaluation_item(
                                        display_candidate_id=cand_ref.candidate_id,
                                        prediction_id=pred_id,
                                        target_structure_id=gen_resp.structure_id,
                                        target_chain_id=target_record.selected_chain,
                                        candidate_chain_id=c_rec.selected_chain if c_rec else None,
                                        mean_plddt=cand_ref.structural_metrics.mean_plddt,
                                        is_mock=is_mock_flag,
                                        diag_msg=tx_msg,
                                        evaluated_at=now_iso,
                                    )
                                    if isinstance(idx_pos, int) and 0 <= idx_pos < len(items):
                                        items[idx_pos] = quarantine_tx_item
                                    evaluated_count = max(0, evaluated_count - 1)
                                    failed_count += 1
                                    continue

                        elif eval_item.status == "failed":
                            if not pred_id:
                                # Fallback prediction resolution for failed candidates (e.g. unreadable, empty, or unparsable files)
                                cand_artifact_path = None
                                if cand_ref.predicted_structure_path:
                                    raw_val = cand_ref.predicted_structure_path
                                    raw_str = raw_val.strip() if isinstance(raw_val, str) else str(raw_val).strip()
                                    raw_path = Path(raw_str)
                                    legacy_prefix = "results/predicted_structures/"
                                    legacy_prefix_win = "results\\predicted_structures\\"
                                    if raw_path.is_absolute():
                                        cand_full = raw_path
                                    elif raw_str.startswith(legacy_prefix):
                                        cleaned_rel = raw_str[len(legacy_prefix):]
                                        cand_full = canonical_pred_root / cleaned_rel
                                    elif raw_str.startswith(legacy_prefix_win):
                                        cleaned_rel = raw_str[len(legacy_prefix_win):]
                                        cand_full = canonical_pred_root / cleaned_rel
                                    else:
                                        cand_full = canonical_pred_root / raw_path
                                    try:
                                        cand_artifact_path = cand_full.resolve()
                                    except Exception:
                                        pass

                                preds = struct_repo.list_history(cand_model.candidate_id)
                                if getattr(cand_ref, "prediction_id", None):
                                    target_pid = cand_ref.prediction_id
                                    exact_pred = struct_repo.get_by_id(target_pid)
                                    if exact_pred and exact_pred.candidate_id == cand_model.candidate_id:
                                        try:
                                            _validate_prediction_generation_identity(
                                                prediction=exact_pred,
                                                requested_generation_id=generation_id,
                                                canonical_pred_root=canonical_pred_root,
                                            )
                                            pred_id = exact_pred.prediction_id
                                        except Exception:
                                            pass
                                elif cand_ref.predicted_structure_path and cand_artifact_path:
                                    path_matches = []
                                    for p in preds:
                                        if not p.output_structure_path:
                                            continue
                                        p_raw = Path(p.output_structure_path)
                                        p_resolved = p_raw.resolve() if p_raw.is_absolute() else (canonical_pred_root / p_raw).resolve()
                                        if p_resolved == cand_artifact_path:
                                            path_matches.append(p)
                                    if len(path_matches) == 1:
                                        try:
                                            _validate_prediction_generation_identity(
                                                prediction=path_matches[0],
                                                requested_generation_id=generation_id,
                                                canonical_pred_root=canonical_pred_root,
                                            )
                                            pred_id = path_matches[0].prediction_id
                                        except Exception:
                                            pass
                                    elif len(path_matches) > 1:
                                        gen_matches = [
                                            p for p in path_matches
                                            if p.execution_metadata and p.execution_metadata.get("generation_id") == generation_id
                                        ]
                                        if len(gen_matches) == 1:
                                            try:
                                                _validate_prediction_generation_identity(
                                                    prediction=gen_matches[0],
                                                    requested_generation_id=generation_id,
                                                    canonical_pred_root=canonical_pred_root,
                                                )
                                                pred_id = gen_matches[0].prediction_id
                                            except Exception:
                                                pass

                            if not pred_id:
                                continue
                            eval_item.prediction_id = pred_id

                        elif eval_item.status == "skipped":
                            continue

                        eval_id = f"seval_{uuid.uuid4().hex}"[:64]
                        eval_item.evaluation_id = eval_id

                        warnings_dict: Dict[str, Any] = {
                            "warnings": (c_result.comparison_warnings if c_result else (eval_item.comparison_warnings or [])) or []
                        }
                        if op.get("expected_eval_config") and eval_item.status == "evaluated":
                            warnings_dict["evaluation_config"] = op["expected_eval_config"]
                        if snap_sha:
                            warnings_dict["verified_artifact_sha256"] = snap_sha
                            warnings_dict["artifact_snapshot_path"] = f".snapshots/{snap_sha}.pdb"
                            warnings_dict["source_structure_path"] = cand_ref.predicted_structure_path

                        eval_created_dt = datetime.now(timezone.utc)
                        if eval_item.status == "evaluated":
                            created_rec = eval_repo.create(
                                evaluation_id=eval_id,
                                prediction_id=pred_id,
                                candidate_id=cand_model.candidate_id,
                                target_structure_id=gen_resp.structure_id,
                                target_chain_id=target_record.selected_chain,
                                candidate_chain_id=c_rec.selected_chain if c_rec else None,
                                evaluation_status="evaluated",
                                ca_rmsd_angstrom=c_result.ca_rmsd_angstrom,
                                fixed_alignment_tm_score=c_result.fixed_alignment_tm_score,
                                tm_score_type="fixed_alignment_tm_score",
                                d0_angstrom=c_result.d0_angstrom,
                                sequence_identity=c_result.sequence_identity,
                                valid_coordinate_pair_count=c_result.valid_coordinate_pair_count,
                                target_coordinate_coverage=c_result.target_coordinate_coverage,
                                candidate_coordinate_coverage=c_result.candidate_coordinate_coverage,
                                geometry_valid=c_result.geometry_valid,
                                rotation_matrix=[list(row) for row in c_result.rotation_matrix] if c_result.rotation_matrix else None,
                                translation_vector=list(c_result.translation_vector) if c_result.translation_vector else None,
                                is_mock=is_mock_flag,
                                error_message=None,
                                skip_reason=None,
                                warnings_json=warnings_dict,
                                created_at=eval_created_dt,
                                artifact_bytes=op.get("artifact_bytes"),
                                artifact_sha256=snap_sha,
                            )
                            eval_item.evaluated_at = _format_utc_iso(created_rec.created_at or eval_created_dt)
                        else:
                            eval_repo.create(
                                evaluation_id=eval_id,
                                prediction_id=pred_id,
                                candidate_id=cand_model.candidate_id,
                                target_structure_id=gen_resp.structure_id,
                                target_chain_id=target_record.selected_chain,
                                candidate_chain_id=c_rec.selected_chain if c_rec else None,
                                evaluation_status=eval_item.status,
                                ca_rmsd_angstrom=None,
                                fixed_alignment_tm_score=None,
                                tm_score_type="fixed_alignment_tm_score",
                                d0_angstrom=c_result.d0_angstrom if c_result else None,
                                sequence_identity=c_result.sequence_identity if c_result else None,
                                valid_coordinate_pair_count=c_result.valid_coordinate_pair_count if c_result else None,
                                target_coordinate_coverage=None,
                                candidate_coordinate_coverage=None,
                                geometry_valid=False if eval_item.status == "failed" else None,
                                rotation_matrix=None,
                                translation_vector=None,
                                is_mock=is_mock_flag or cand_ref.structural_metrics.is_mock,
                                error_message=eval_item.error_message,
                                skip_reason=eval_item.skip_reason,
                                warnings_json=warnings_dict,
                                artifact_bytes=op.get("artifact_bytes") if op.get("artifact_bytes") and snap_sha else None,
                                artifact_sha256=snap_sha if op.get("artifact_bytes") and snap_sha else None,
                            )

                    # Step 7Q: Database-backed evaluations and artifact payloads commit atomically
                    # within session_scope without requiring optional filesystem snapshot existence.

                    # If a batch results archive exists for this generation, automatically anchor structural candidate verifications
                    try:
                        from backend.services.structural_provenance_verifier import structural_provenance_verifier
                        structural_provenance_verifier.verify_and_persist_generation(
                            session=session,
                            generation_id=generation_id,
                            target_structure_id=gen_resp.structure_id,
                            target_chain_id=target_record.selected_chain,
                        )
                    except Exception as prov_err:
                        logger.debug("Automatic structural provenance verification deferred or skipped for '%s': %s", generation_id, prov_err)
            except Exception as exc:
                logger.error(
                    "Failed to persist structural evaluations for generation '%s': %s",
                    generation_id,
                    str(exc),
                    exc_info=True,
                )
                if isinstance(exc, (HTTPException, CandidateSequenceCollisionError, CandidateNotFoundError, StructurePredictionNotFoundError, PredictionArtifactMismatchError, StructurePredictionMismatchError)):
                    raise
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Failed to persist structural evaluations to durable storage: {str(exc)}",
                )

        # Apply in-memory state mutations only after successful transaction commit
        cand_by_id = {c.candidate_id: c for c in gen_resp.candidates}
        for item in items:
            if item.status == "evaluated":
                cand_ref = cand_by_id.get(item.candidate_id)
                if cand_ref is not None:
                    cand_ref.structural_metrics.aligned_rmsd = item.aligned_rmsd
                    cand_ref.structural_metrics.tm_score = item.tm_score
                    cand_ref.structural_metrics.alignment_length = item.alignment_length
            self._structural_evaluations[item.candidate_id] = item

        # 8. Determine overall batch status
        if evaluated_count == 0 and failed_count == 0:
            batch_status = "no_eligible_candidates"
        elif failed_count == 0 and skipped_count == 0:
            batch_status = "completed"
        elif evaluated_count > 0:
            batch_status = "partially_completed"
        else:
            batch_status = "failed"

        not_evaluated_count = total_candidates - evaluated_count - skipped_count - failed_count
        if not_evaluated_count < 0:
            not_evaluated_count = 0

        response = GenerationStructuralEvaluationResponse(
            generation_id=generation_id,
            target_structure_id=gen_resp.structure_id,
            selected_chain=gen_resp.selected_chain,
            status=batch_status,
            total_candidates=total_candidates,
            evaluated_candidates=evaluated_count,
            skipped_candidates=skipped_count,
            not_evaluated_candidates=not_evaluated_count,
            failed_candidates=failed_count,
            items=items,
            timestamp=now_iso,
        )

        self._generation_evaluations[generation_id] = response
        return response

    def get_generation_structural_evaluation(
        self,
        generation_id: str,
    ) -> GenerationStructuralEvaluationResponse:
        """
        Retrieves the persisted structural evaluation results for all candidates in a generation run.

        Reconstructs the full batch evaluation response from durable SQLite storage if session factory
        is available, preserving authoritative candidate associations, metric values, and prediction provenance.
        Falls back to in-memory cache if persistence is not configured.

        Args:
            generation_id: Unique generation identifier.

        Returns:
            GenerationStructuralEvaluationResponse containing per-candidate evaluation outcomes.

        Raises:
            HTTPException: 400 if generation_id is malformed or contains unsafe path characters.
                           404 if generation run does not exist.
        """
        # 1. Validate generation_id as a safe single path component (Level A Containment)
        if not generation_id or not isinstance(generation_id, str) or not generation_id.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Generation ID must be a non-empty string.",
            )

        gen_id_clean = generation_id.strip()
        if (
            ".." in gen_id_clean
            or "/" in gen_id_clean
            or "\\" in gen_id_clean
            or ":" in gen_id_clean
            or gen_id_clean in {".", ".."}
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid generation ID '{generation_id}': contains unsafe path traversal or separator characters.",
            )

        # 2. Retrieve generation run metadata (raises 404 if unknown generation)
        gen_resp = self._generation_service.get_generation(gen_id_clean)

        # 3. If session factory is available, reconstruct deterministically from durable SQLite storage
        if self._session_factory is not None:
            try:
                with session_scope(self._session_factory) as session:
                    cand_repo = CandidateRepository(session)
                    struct_repo = StructurePredictionRepository(session)
                    eval_repo = StructuralEvaluationRepository(session)

                    items: List[CandidateStructuralEvaluationItem] = []
                    evaluated_count = 0
                    skipped_count = 0
                    failed_count = 0
                    not_evaluated_count = 0
                    latest_eval_time: Optional[str] = None

                    for cand_ref in gen_resp.candidates:
                        cid = cand_ref.candidate_id
                        cand_model = _resolve_candidate_model(
                            cand_repo=cand_repo,
                            session=session,
                            candidate_id=cid,
                            expected_sequence=cand_ref.sequence,
                        )

                        # Retrieve ALL evaluations for this candidate matching the generation's target structure
                        history = eval_repo.list_history(
                            cand_model.candidate_id,
                            target_structure_id=gen_resp.structure_id,
                        )

                        # Filter strictly to evaluations linked to predictions belonging to this generation_id
                        matching_recs: List[StructuralEvaluationModel] = []
                        pred_cache: Dict[str, Optional[Any]] = {}
                        for rec in history:
                            pred_rec = pred_cache.get(rec.prediction_id)
                            if rec.prediction_id not in pred_cache:
                                pred_rec = struct_repo.get_by_id(rec.prediction_id)
                                pred_cache[rec.prediction_id] = pred_rec
                            if pred_rec is not None:
                                meta = getattr(pred_rec, "execution_metadata", None)
                                if isinstance(meta, dict) and meta.get("generation_id") == gen_id_clean:
                                    matching_recs.append(rec)

                        (
                            canonical_rec,
                            matching_pred,
                            rec_ledger_id,
                            rec_eval_ids,
                            has_ambiguous,
                            ambig_diag,
                        ) = self._resolve_canonical_record_for_history(
                            session=session,
                            records=matching_recs,
                            struct_repo=struct_repo,
                            generation_id=gen_id_clean,
                        )

                        if canonical_rec is not None:
                            mean_plddt = matching_pred.mean_plddt if matching_pred else cand_ref.structural_metrics.mean_plddt
                            iso_created = _format_utc_iso(canonical_rec.created_at)
                            if iso_created and (latest_eval_time is None or iso_created > latest_eval_time):
                                latest_eval_time = iso_created

                            status_val = canonical_rec.evaluation_status
                            if status_val == "evaluated":
                                evaluated_count += 1
                            elif status_val == "failed":
                                failed_count += 1
                            elif status_val == "skipped":
                                skipped_count += 1
                            else:
                                not_evaluated_count += 1

                            cand_len = (
                                cand_model.sequence_length
                                or (len(cand_model.sequence_text) if cand_model.sequence_text else None)
                                or len(cand_ref.sequence)
                            )
                            target_struct_id = canonical_rec.target_structure_id or gen_resp.structure_id
                            target_ch_id = canonical_rec.target_chain_id or gen_resp.selected_chain
                            target_chain_len = self._resolve_target_chain_length(
                                target_struct_id,
                                target_ch_id,
                            )

                            item = self._assemble_item_from_model(
                                rec=canonical_rec,
                                display_candidate_id=cid,
                                target_len=target_chain_len,
                                cand_len=cand_len,
                                mean_plddt=mean_plddt,
                                matching_pred=matching_pred,
                                reconciliation_id=rec_ledger_id,
                                reconciled_evaluation_ids=rec_eval_ids,
                                has_ambiguous_evaluations=has_ambiguous,
                                extra_warnings=[ambig_diag] if ambig_diag else None,
                            )
                            items.append(item)
                            self._structural_evaluations[cid] = item
                        else:
                            # Candidate has not been evaluated for this generation
                            not_evaluated_count += 1
                            if cand_ref.structure_prediction_status != "completed":
                                skip_reason_text = (
                                    f"No persisted structural evaluation exists and no completed prediction is currently available "
                                    f"(prediction status: '{cand_ref.structure_prediction_status}')."
                                )
                            else:
                                skip_reason_text = "No persisted structural evaluation exists for this candidate."

                            item = CandidateStructuralEvaluationItem(
                                candidate_id=cid,
                                evaluation_id=None,
                                status="not_evaluated",
                                mean_plddt=cand_ref.structural_metrics.mean_plddt,
                                is_mock=cand_ref.structural_metrics.is_mock,
                                skip_reason=skip_reason_text,
                                has_ambiguous_evaluations=False,
                            )
                            items.append(item)

                    # Determine overall batch status
                    if evaluated_count == 0 and skipped_count == 0 and failed_count == 0:
                        batch_status = "not_evaluated"
                    elif not_evaluated_count == len(items):
                        batch_status = "not_evaluated"
                    elif failed_count == 0 and not_evaluated_count == 0 and skipped_count == 0 and evaluated_count > 0:
                        batch_status = "completed"
                    elif evaluated_count > 0:
                        batch_status = "partially_completed"
                    elif failed_count > 0:
                        batch_status = "failed"
                    elif skipped_count > 0:
                        batch_status = "no_eligible_candidates"
                    else:
                        batch_status = "not_evaluated"

                    response = GenerationStructuralEvaluationResponse(
                        generation_id=gen_id_clean,
                        target_structure_id=gen_resp.structure_id,
                        selected_chain=gen_resp.selected_chain,
                        status=batch_status,
                        total_candidates=len(items),
                        evaluated_candidates=evaluated_count,
                        skipped_candidates=skipped_count,
                        failed_candidates=failed_count,
                        not_evaluated_candidates=not_evaluated_count,
                        items=items,
                        timestamp=latest_eval_time or _format_utc_iso(datetime.now(timezone.utc)),
                    )
                    self._generation_evaluations[gen_id_clean] = response
                    return response
            except HTTPException:
                raise
            except Exception as exc:
                logger.warning(
                    "Could not reconstruct generation structural evaluation from database for '%s': %s",
                    gen_id_clean,
                    str(exc),
                )

        # 4. Fallback to in-memory cache if persistence is not configured or raised unexpected error
        cached = self._generation_evaluations.get(gen_id_clean)
        if cached is not None:
            return cached

        # If known generation has no evaluation in memory and no persistence
        items_empty = [
            CandidateStructuralEvaluationItem(
                candidate_id=cand.candidate_id,
                evaluation_id=None,
                status="not_evaluated",
                mean_plddt=cand.structural_metrics.mean_plddt,
                is_mock=cand.structural_metrics.is_mock,
                skip_reason="Structural evaluation has not been performed for this candidate.",
            )
            for cand in gen_resp.candidates
        ]
        return GenerationStructuralEvaluationResponse(
            generation_id=gen_id_clean,
            target_structure_id=gen_resp.structure_id,
            selected_chain=gen_resp.selected_chain,
            status="not_evaluated",
            total_candidates=len(items_empty),
            evaluated_candidates=0,
            skipped_candidates=0,
            failed_candidates=0,
            not_evaluated_candidates=len(items_empty),
            items=items_empty,
            timestamp=_format_utc_iso(datetime.now(timezone.utc)),
        )

    def get_candidate_structural_evaluation(
        self,
        candidate_id: str,
    ) -> CandidateStructuralEvaluationItem:
        """
        Retrieves the canonical stored structural evaluation record for an individual candidate.

        Uses durable SQLite storage with canonical reconciliation resolution whenever session_factory
        is configured, ensuring consistent selection with generation-level evaluation retrieval and
        avoiding stale in-memory cache masks. Falls back to in-memory cache only when persistence is
        not configured.
        """
        if self._session_factory is not None:
            try:
                with session_scope(self._session_factory) as session:
                    cand_repo = CandidateRepository(session)
                    cand_model = cand_repo.get_by_id(candidate_id)
                    if cand_model is None and not candidate_id.startswith("cand_"):
                        cand_model = cand_repo.get_by_id(f"cand_{candidate_id}")

                    if cand_model is not None:
                        eval_repo = StructuralEvaluationRepository(session)
                        struct_repo = StructurePredictionRepository(session)
                        history = eval_repo.list_history(cand_model.candidate_id)
                        if history:
                            (
                                canonical_rec,
                                pred_rec,
                                rec_ledger_id,
                                rec_eval_ids,
                                has_ambiguous,
                                ambig_diag,
                            ) = self._resolve_canonical_record_for_history(
                                session=session,
                                records=history,
                                struct_repo=struct_repo,
                            )
                            if canonical_rec is not None:
                                mean_plddt = pred_rec.mean_plddt if pred_rec else None
                                cand_len = (
                                    cand_model.sequence_length
                                    or (len(cand_model.sequence_text) if cand_model.sequence_text else None)
                                )
                                target_chain_len = self._resolve_target_chain_length(
                                    canonical_rec.target_structure_id,
                                    canonical_rec.target_chain_id,
                                )
                                reconstructed = self._assemble_item_from_model(
                                    rec=canonical_rec,
                                    display_candidate_id=candidate_id,
                                    target_len=target_chain_len,
                                    cand_len=cand_len,
                                    mean_plddt=mean_plddt,
                                    matching_pred=pred_rec,
                                    reconciliation_id=rec_ledger_id,
                                    reconciled_evaluation_ids=rec_eval_ids,
                                    has_ambiguous_evaluations=has_ambiguous,
                                    extra_warnings=[ambig_diag] if ambig_diag else None,
                                )
                                self._structural_evaluations[candidate_id] = reconstructed
                                return reconstructed
            except HTTPException:
                raise
            except Exception as exc:
                logger.warning(
                    "Could not retrieve structural evaluation from database for candidate '%s': %s",
                    candidate_id,
                    str(exc),
                )

        item = self._structural_evaluations.get(candidate_id)
        if item is not None:
            return item

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Structural evaluation for candidate '{candidate_id}' not found.",
        )

    def get_candidate_evaluation_history(
        self,
        candidate_id: str,
        target_structure_id: Optional[str] = None,
    ) -> List[StructuralEvaluationModel]:
        """
        Retrieves all historical structural evaluation records for a candidate from durable storage.

        Args:
            candidate_id: Unique candidate identifier (public or canonical).
            target_structure_id: Optional filter for a specific target structure.

        Returns:
            List of detached StructuralEvaluationModel instances ordered newest first.

        Raises:
            CandidateNotFoundError: If candidate is not found in database.
            HTTPException: 500 if session factory is not configured.
        """
        if self._session_factory is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Persistence session factory is not configured.",
            )

        with session_scope(self._session_factory) as session:
            cand_repo = CandidateRepository(session)
            cand_model = cand_repo.get_by_id(candidate_id)
            if cand_model is None and not candidate_id.startswith("cand_"):
                cand_model = cand_repo.get_by_id(f"cand_{candidate_id}")

            if cand_model is None:
                raise CandidateNotFoundError(
                    f"Candidate '{candidate_id}' does not exist in the accepted persistence layer."
                )

            eval_repo = StructuralEvaluationRepository(session)
            records = eval_repo.list_history(
                candidate_id=cand_model.candidate_id,
                target_structure_id=target_structure_id,
            )
            session.expunge_all()
            return records

    def get_evaluation_artifact_payload(
        self,
        evaluation_id: str,
    ) -> Optional[EvaluationArtifactPayload]:
        """
        Retrieves and cryptographically verifies the stored artifact payload from the database.

        Args:
            evaluation_id: Unique structural evaluation identifier.

        Returns:
            EvaluationArtifactPayload containing exact evaluated bytes and digest, or None if legacy record.

        Raises:
            PredictionArtifactMismatchError: If the stored payload fails cryptographic verification.
            HTTPException: If persistence session factory is not configured.
        """
        if self._session_factory is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Persistence session factory is not configured.",
            )
        with session_scope(self._session_factory) as session:
            eval_repo = StructuralEvaluationRepository(session)
            return eval_repo.get_artifact_payload(evaluation_id)


# Singleton instance
evaluation_service = EvaluationService()
