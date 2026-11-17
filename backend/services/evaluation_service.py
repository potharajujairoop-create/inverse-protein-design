"""Service coordinating 3D structural evaluation and target comparison for generation candidates."""

import hashlib
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from fastapi import HTTPException, status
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
from backend.services.structure_service import structure_service
from structure_evaluation.comparison import StructuralComparator
from structure_evaluation.structure_parser import StructureParser, PDB_MOCK_MARKER

logger = logging.getLogger("backend.evaluation_service")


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


class EvaluationService:
    """Service evaluating imported predicted structures against original target structures."""

    def __init__(
        self,
        parser: Optional[StructureParser] = None,
        comparator: Optional[StructuralComparator] = None,
        predicted_structures_dir: Optional[Path] = None,
        session_factory: Optional[sessionmaker[Session]] = None,
        generation_service_instance: Optional[GenerationService] = None,
    ):
        self.parser = parser or StructureParser()
        self.comparator = comparator or StructuralComparator()
        self.predicted_structures_dir = Path(predicted_structures_dir or "results/predicted_structures")
        self._session_factory = session_factory
        self._generation_service = generation_service_instance or default_generation_service
        self._structural_evaluations: Dict[str, CandidateStructuralEvaluationItem] = {}
        self._generation_evaluations: Dict[str, GenerationStructuralEvaluationResponse] = {}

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

    def clear(self) -> None:
        """Clears cached evaluation results (for test isolation)."""
        self._structural_evaluations.clear()
        self._generation_evaluations.clear()
        self.predicted_structures_dir = Path("results/predicted_structures")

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

        # 3. Retrieve generation job
        gen_resp = self._generation_service.get_generation(gen_id_clean)

        # 4. Retrieve target structure metadata and path
        target_meta = structure_service._structures.get(gen_resp.structure_id)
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

        # 6. Process each candidate
        total_candidates = len(gen_resp.candidates)
        evaluated_count = 0
        skipped_count = 0
        failed_count = 0
        items: List[CandidateStructuralEvaluationItem] = []
        db_ops: List[Dict[str, Any]] = []
        in_memory_mutations: List[Tuple[Any, Optional[float], Optional[float], Optional[int]]] = []

        now_iso = datetime.now(timezone.utc).isoformat()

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
            associated_pred_id = None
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

            item = CandidateStructuralEvaluationItem(
                candidate_id=cid,
                status="evaluated",
                aligned_rmsd=comp_result.ca_rmsd_angstrom,
                tm_score=comp_result.fixed_alignment_tm_score,
                tm_score_type="fixed_alignment_tm_score",
                d0_angstrom=comp_result.d0_angstrom,
                alignment_length=comp_result.valid_coordinate_pair_count,
                sequence_identity=comp_result.sequence_identity,
                target_structure_id=gen_resp.structure_id,
                target_chain_id=target_record.selected_chain,
                candidate_chain_id=cand_record.selected_chain,
                mean_plddt=mean_plddt,
                is_mock=detected_mock,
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
            in_memory_mutations.append((
                cand,
                comp_result.ca_rmsd_angstrom,
                comp_result.fixed_alignment_tm_score,
                comp_result.valid_coordinate_pair_count,
            ))

        # 7. Persist structural evaluations if session factory is configured
        if self._session_factory is not None:
            try:
                with session_scope(self._session_factory) as session:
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

                        warnings_dict: Dict[str, Any] = {
                            "warnings": (c_result.comparison_warnings if c_result else (eval_item.comparison_warnings or [])) or []
                        }
                        if snap_sha:
                            warnings_dict["verified_artifact_sha256"] = snap_sha
                            warnings_dict["artifact_snapshot_path"] = f".snapshots/{snap_sha}.pdb"
                            warnings_dict["source_structure_path"] = cand_ref.predicted_structure_path

                        if eval_item.status == "evaluated":
                            eval_repo.create(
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
                                artifact_bytes=op.get("artifact_bytes"),
                                artifact_sha256=snap_sha,
                            )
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
        for cand_ref, rmsd, tm, aln_len in in_memory_mutations:
            cand_ref.structural_metrics.aligned_rmsd = rmsd
            cand_ref.structural_metrics.tm_score = tm
            cand_ref.structural_metrics.alignment_length = aln_len

        for item in items:
            self._structural_evaluations[item.candidate_id] = item

        # 8. Determine overall batch status
        if evaluated_count == 0 and failed_count == 0:
            batch_status = "no_eligible_candidates"
        elif failed_count == 0:
            batch_status = "completed"
        elif evaluated_count > 0:
            batch_status = "partially_completed"
        else:
            batch_status = "failed"

        response = GenerationStructuralEvaluationResponse(
            generation_id=generation_id,
            target_structure_id=gen_resp.structure_id,
            selected_chain=gen_resp.selected_chain,
            status=batch_status,
            total_candidates=total_candidates,
            evaluated_candidates=evaluated_count,
            skipped_candidates=skipped_count,
            failed_candidates=failed_count,
            items=items,
            timestamp=now_iso,
        )

        self._generation_evaluations[generation_id] = response
        return response

    def get_candidate_structural_evaluation(
        self,
        candidate_id: str,
    ) -> CandidateStructuralEvaluationItem:
        """
        Retrieves the stored structural evaluation record for an individual candidate.

        Checks in-memory cache first; falls back to durable SQLite database reconstruction.

        Args:
            candidate_id: Unique candidate identifier.

        Returns:
            CandidateStructuralEvaluationItem containing stored structural metrics.

        Raises:
            HTTPException: 404 if candidate evaluation has not been performed or does not exist.
        """
        item = self._structural_evaluations.get(candidate_id)
        if item is not None:
            return item

        # Attempt retrieval from durable database if session factory is available
        if self._session_factory is not None:
            try:
                with session_scope(self._session_factory) as session:
                    cand_repo = CandidateRepository(session)
                    cand_model = cand_repo.get_by_id(candidate_id)
                    if cand_model is None and not candidate_id.startswith("cand_"):
                        cand_model = cand_repo.get_by_id(f"cand_{candidate_id}")

                    if cand_model is not None:
                        eval_repo = StructuralEvaluationRepository(session)
                        history = eval_repo.list_history(cand_model.candidate_id)
                        if history:
                            rec = history[0]
                            # Retrieve mean_plddt from prediction record if available
                            struct_repo = StructurePredictionRepository(session)
                            pred_rec = struct_repo.get_by_id(rec.prediction_id)
                            mean_plddt = pred_rec.mean_plddt if pred_rec else None

                            warn_list = []
                            if rec.warnings_json and isinstance(rec.warnings_json, dict):
                                warn_list = rec.warnings_json.get("warnings", [])

                            reconstructed = CandidateStructuralEvaluationItem(
                                candidate_id=candidate_id,
                                status=rec.evaluation_status,
                                aligned_rmsd=rec.ca_rmsd_angstrom,
                                tm_score=rec.fixed_alignment_tm_score,
                                tm_score_type=rec.tm_score_type,
                                d0_angstrom=rec.d0_angstrom,
                                alignment_length=rec.valid_coordinate_pair_count,
                                sequence_identity=rec.sequence_identity,
                                target_structure_id=rec.target_structure_id,
                                target_chain_id=rec.target_chain_id,
                                candidate_chain_id=rec.candidate_chain_id,
                                prediction_id=rec.prediction_id,
                                mean_plddt=mean_plddt,
                                is_mock=rec.is_mock,
                                error_message=rec.error_message,
                                skip_reason=rec.skip_reason,
                                comparison_warnings=warn_list,
                                evaluated_at=rec.created_at.isoformat() if rec.created_at else None,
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
