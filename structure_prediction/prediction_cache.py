"""Persistent SQLite and filesystem cache for protein structure predictions."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import sqlite3
import threading
from typing import Any, Dict, List, Literal, Optional, Tuple
import uuid

from pydantic import BaseModel, Field

from structure_prediction.cache_key import compute_prediction_cache_key, normalize_prediction_parameters
from structure_prediction.exceptions import (
    PredictionOutputValidationError,
    StructureFileNotFoundError,
)
from structure_prediction.models import (
    ConfidenceMetadata,
    ConfidenceProvenance,
    ConfidenceSource,
    PAEIndexingConvention,
    PAEResidueMappingEntry,
    StructureFormat,
    StructurePredictionRequest,
    StructurePredictionResult,
)

logger = logging.getLogger(__name__)

CacheLookupStatus = Literal[
    "STRUCTURE_CACHED",
    "STRUCTURE_NOT_CACHED",
    "IMPORT_PENDING",
    "IMPORT_FAILED",
    "PREDICTION_REQUIRED",
]


class CacheLookupResult(BaseModel):
    """Result of a cache lookup inquiry."""
    status: CacheLookupStatus
    cache_key: str
    result: Optional[StructurePredictionResult] = None
    target_id: Optional[str] = None
    candidate_id: Optional[str] = None
    error_message: Optional[str] = None
    diagnostics: Dict[str, Any] = Field(default_factory=dict)


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS predictions (
    cache_key TEXT PRIMARY KEY,
    prediction_id TEXT NOT NULL,
    sequence_sha256 TEXT NOT NULL,
    canonical_sequence TEXT NOT NULL,
    predictor_name TEXT NOT NULL,
    predictor_version TEXT NOT NULL,
    checkpoint_version TEXT NOT NULL,
    prediction_parameters_json TEXT NOT NULL,
    structure_rel_path TEXT NOT NULL,
    structure_format TEXT NOT NULL,
    structure_sha256 TEXT NOT NULL,
    confidence_metadata_json TEXT NOT NULL,
    mean_plddt REAL,
    confidence_provenance TEXT NOT NULL,
    has_pae INTEGER NOT NULL DEFAULT 0,
    pae_rel_path TEXT,
    is_mock INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'completed',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_predictions_seq_hash ON predictions(sequence_sha256);
CREATE INDEX IF NOT EXISTS idx_predictions_predictor ON predictions(predictor_name, predictor_version);

CREATE TABLE IF NOT EXISTS candidate_associations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_id TEXT NOT NULL,
    candidate_id TEXT NOT NULL,
    cache_key TEXT NOT NULL REFERENCES predictions(cache_key),
    prediction_id TEXT NOT NULL,
    sequence_sha256 TEXT NOT NULL,
    associated_at TEXT NOT NULL,
    UNIQUE(target_id, candidate_id, cache_key)
);

CREATE INDEX IF NOT EXISTS idx_assoc_target_cand ON candidate_associations(target_id, candidate_id);
CREATE INDEX IF NOT EXISTS idx_assoc_cache_key ON candidate_associations(cache_key);

CREATE TABLE IF NOT EXISTS prediction_batches (
    batch_id TEXT PRIMARY KEY,
    batch_type TEXT NOT NULL,
    target_ids_json TEXT NOT NULL,
    candidate_count INTEGER NOT NULL,
    predictor_name TEXT NOT NULL,
    predictor_version TEXT NOT NULL,
    checkpoint_version TEXT,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    completed_at TEXT,
    manifest_json TEXT,
    notes TEXT
);

CREATE TABLE IF NOT EXISTS batch_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL REFERENCES prediction_batches(batch_id),
    target_id TEXT NOT NULL,
    candidate_id TEXT NOT NULL,
    sequence_sha256 TEXT NOT NULL,
    cache_key TEXT,
    status TEXT NOT NULL,
    structure_file_name TEXT,
    error_message TEXT,
    diagnostics_json TEXT,
    attempted_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_batch_items_batch ON batch_items(batch_id);
CREATE INDEX IF NOT EXISTS idx_batch_items_cand ON batch_items(target_id, candidate_id);
"""


class StructurePredictionCache:
    """
    Persistent SQLite and filesystem storage engine for protein structure predictions.

    Architecture:
    - Metadata and relational provenance are tracked in a persistent SQLite database.
    - Physical coordinate files (PDB/mmCIF) and PAE sidecar JSONs are stored in
      `<cache_dir>/structures/<cache_key>/`.
    - Atomic writes: files are written to `.tmp` files and moved via atomic `os.replace`.
    - SQLite transactions guarantee that no completed cache entry exists without
      the physical file verified on disk.
    - Consistency checks verify file checksums on lookup to prevent silent tampering.
    """

    def __init__(self, cache_dir: Path):
        self.cache_dir = Path(cache_dir).resolve()
        self.db_path = self.cache_dir / "prediction_cache.db"
        self.structures_dir = self.cache_dir / "structures"
        self.staging_dir = self.cache_dir / "staging"
        self._lock = threading.RLock()

        self._initialize_storage()

    def _initialize_storage(self) -> None:
        """Creates storage directories and ensures SQLite schema is initialized."""
        with self._lock:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            self.structures_dir.mkdir(parents=True, exist_ok=True)
            self.staging_dir.mkdir(parents=True, exist_ok=True)

            with self._get_connection() as conn:
                conn.executescript(SCHEMA_SQL)
                conn.commit()

    def _get_connection(self) -> sqlite3.Connection:
        """Returns SQLite connection with WAL mode and foreign keys enabled."""
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=30.0,
            check_same_thread=False,
        )
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        return conn

    # =========================================================================
    # Cache Lookup
    # =========================================================================

    def lookup(
        self,
        request: StructurePredictionRequest,
        target_id: Optional[str] = None,
        predictor_version: Optional[str] = None,
        checkpoint_version: Optional[str] = None,
    ) -> CacheLookupResult:
        """
        Calculates expected cache key and retrieves verified cached prediction if available.

        Lookup lifecycle:
        1. Computes cache key from request sequence hash, predictor name/version, and parameters.
        2. Queries SQLite for completed prediction.
        3. If not found in `predictions`, checks `batch_items` to determine if import is pending or failed.
        4. If found in `predictions`: validates that referenced files exist on disk and
           their SHA-256 matches stored checksums.
        5. If valid: returns `STRUCTURE_CACHED` with reconstructed StructurePredictionResult.
        6. If file is missing or corrupted: marks record status in DB, returns `STRUCTURE_NOT_CACHED`.
        """
        cand_id = request.candidate_id
        pred_ver = predictor_version or "1.0.0"
        ckpt_ver = checkpoint_version

        cache_key = compute_prediction_cache_key(
            sequence_sha256=request.sequence_sha256,
            predictor_name=request.predictor_name,
            predictor_version=pred_ver,
            checkpoint_version=ckpt_ver,
            prediction_parameters=request.prediction_parameters,
        )

        with self._lock, self._get_connection() as conn:
            # 1. Check completed predictions table
            row = conn.execute(
                "SELECT * FROM predictions WHERE cache_key = ? AND status = 'completed'",
                (cache_key,)
            ).fetchone()

            if row is not None:
                struct_path = self.cache_dir / row["structure_rel_path"]

                # Integrity check 1: File existence
                if not struct_path.exists() or not struct_path.is_file():
                    logger.warning(
                        "Cache integrity failure: structure file missing on disk for cache key %s: %s",
                        cache_key, struct_path
                    )
                    conn.execute(
                        "UPDATE predictions SET status = 'missing_file', updated_at = ? WHERE cache_key = ?",
                        (datetime.now(timezone.utc).isoformat(), cache_key)
                    )
                    conn.commit()
                    return CacheLookupResult(
                        status="STRUCTURE_NOT_CACHED",
                        cache_key=cache_key,
                        target_id=target_id,
                        candidate_id=cand_id,
                        error_message=f"Cached structure file was deleted or moved: {struct_path.name}",
                        diagnostics={"cache_key": cache_key, "expected_file": str(struct_path)},
                    )

                # Integrity check 2: SHA-256 checksum
                current_sha = hashlib.sha256(struct_path.read_bytes()).hexdigest()
                if current_sha != row["structure_sha256"]:
                    logger.warning(
                        "Cache integrity failure: SHA-256 mismatch for %s (expected %s, got %s)",
                        struct_path, row["structure_sha256"], current_sha
                    )
                    conn.execute(
                        "UPDATE predictions SET status = 'checksum_mismatch', updated_at = ? WHERE cache_key = ?",
                        (datetime.now(timezone.utc).isoformat(), cache_key)
                    )
                    conn.commit()
                    return CacheLookupResult(
                        status="STRUCTURE_NOT_CACHED",
                        cache_key=cache_key,
                        target_id=target_id,
                        candidate_id=cand_id,
                        error_message="Cached structure file checksum mismatch (file may be corrupted)",
                        diagnostics={
                            "cache_key": cache_key,
                            "expected_sha": row["structure_sha256"],
                            "observed_sha": current_sha,
                        },
                    )

                # Integrity check 3: PAE sidecar if declared
                pae_path: Optional[Path] = None
                if row["has_pae"] and row["pae_rel_path"]:
                    candidate_pae = self.cache_dir / row["pae_rel_path"]
                    if candidate_pae.exists():
                        pae_path = candidate_pae

                # Reconstruct ConfidenceMetadata
                conf_dict = json.loads(row["confidence_metadata_json"])
                conf_meta = ConfidenceMetadata.model_validate(conf_dict)
                if pae_path:
                    conf_meta = conf_meta.model_copy(update={"pae_matrix_path": pae_path})

                # Ensure candidate association is recorded
                if target_id:
                    self._record_association_locked(
                        conn=conn,
                        target_id=target_id,
                        candidate_id=cand_id,
                        cache_key=cache_key,
                        prediction_id=row["prediction_id"],
                        sequence_sha256=request.sequence_sha256,
                    )
                    conn.commit()

                # Reconstruct StructurePredictionResult
                pred_result = StructurePredictionResult(
                    prediction_id=row["prediction_id"],
                    candidate_id=cand_id,
                    input_sequence=request.input_sequence,
                    sequence_sha256=request.sequence_sha256,
                    predictor_name=row["predictor_name"],
                    predictor_version=row["predictor_version"],
                    checkpoint_version=row["checkpoint_version"] if row["checkpoint_version"] != "unknown" else None,
                    prediction_timestamp=datetime.fromisoformat(row["created_at"]),
                    prediction_status="completed",
                    output_structure_path=struct_path,
                    output_structure_format=row["structure_format"],
                    confidence_metadata=conf_meta,
                    warnings=["Retrieved from persistent local structure prediction cache."],
                    errors=[],
                    is_mock=bool(row["is_mock"]),
                    observed_sequence=row["canonical_sequence"],
                    structure_file_sha256=current_sha,
                )

                return CacheLookupResult(
                    status="STRUCTURE_CACHED",
                    cache_key=cache_key,
                    result=pred_result,
                    target_id=target_id,
                    candidate_id=cand_id,
                )

            # 2. Check batch items for pending or failed imports
            item_row = None
            if target_id:
                item_row = conn.execute(
                    """
                    SELECT status, error_message, diagnostics_json FROM batch_items
                    WHERE target_id = ? AND candidate_id = ? AND sequence_sha256 = ?
                    ORDER BY id DESC LIMIT 1
                    """,
                    (target_id, cand_id, request.sequence_sha256)
                ).fetchone()

            if item_row is not None:
                item_status = item_row["status"]
                if item_status == "pending":
                    return CacheLookupResult(
                        status="IMPORT_PENDING",
                        cache_key=cache_key,
                        target_id=target_id,
                        candidate_id=cand_id,
                        error_message="Candidate sequence exported for Colab GPU prediction; results pending import.",
                    )
                elif item_status == "failed":
                    diag = json.loads(item_row["diagnostics_json"] or "{}")
                    return CacheLookupResult(
                        status="IMPORT_FAILED",
                        cache_key=cache_key,
                        target_id=target_id,
                        candidate_id=cand_id,
                        error_message=item_row["error_message"] or "Offline batch import failed for candidate.",
                        diagnostics=diag,
                    )

            # Not cached and no pending import
            return CacheLookupResult(
                status="PREDICTION_REQUIRED",
                cache_key=cache_key,
                target_id=target_id,
                candidate_id=cand_id,
                error_message="No cached structure prediction available for this sequence and configuration.",
            )

    # =========================================================================
    # Cache Storage (Atomic File Writes & Commit)
    # =========================================================================

    def store(
        self,
        result: StructurePredictionResult,
        target_id: Optional[str] = None,
        prediction_parameters: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Stores a completed StructurePredictionResult atomically into persistent storage.

        Guarantees:
        - Output structure file is copied/moved atomically via a temporary file in staging.
        - PAE sidecar matrix file (if present) is stored alongside structure.
        - SQLite record is inserted/updated in a single transaction.
        - Candidate and Target association is recorded without mutating the prediction cache key.
        """
        if result.prediction_status != "completed":
            raise ValueError(f"Cannot cache prediction with status '{result.prediction_status}'.")
        if result.output_structure_path is None or not Path(result.output_structure_path).exists():
            raise StructureFileNotFoundError(
                f"Result output_structure_path does not exist: {result.output_structure_path}"
            )

        src_struct = Path(result.output_structure_path)
        struct_bytes = src_struct.read_bytes()
        struct_sha = hashlib.sha256(struct_bytes).hexdigest()

        ckpt_id = result.checkpoint_version or "unknown"
        cache_key = compute_prediction_cache_key(
            sequence_sha256=result.sequence_sha256,
            predictor_name=result.predictor_name,
            predictor_version=result.predictor_version,
            checkpoint_version=ckpt_id,
            prediction_parameters=prediction_parameters or {},
        )

        with self._lock:
            key_dir = self.structures_dir / cache_key
            key_dir.mkdir(parents=True, exist_ok=True)

            ext = "pdb" if (result.output_structure_format or "pdb") == "pdb" else "cif"
            dest_struct_name = f"{result.prediction_id}.{ext}"
            dest_struct_path = key_dir / dest_struct_name

            # 1. Atomic write of structure file
            temp_struct_path = self.staging_dir / f"{uuid.uuid4().hex}.tmp"
            try:
                temp_struct_path.write_bytes(struct_bytes)
                os.replace(temp_struct_path, dest_struct_path)
            except Exception as e:
                if temp_struct_path.exists():
                    temp_struct_path.unlink(missing_ok=True)
                raise PredictionOutputValidationError(f"Failed to write cached structure: {str(e)}") from e

            # 2. Atomic write of PAE sidecar if present
            pae_rel_path: Optional[str] = None
            has_pae = 0
            if result.confidence_metadata and result.confidence_metadata.pae_matrix_path:
                src_pae = Path(result.confidence_metadata.pae_matrix_path)
                if src_pae.exists():
                    dest_pae_name = f"{result.prediction_id}_pae.json"
                    dest_pae_path = key_dir / dest_pae_name
                    temp_pae_path = self.staging_dir / f"{uuid.uuid4().hex}_pae.tmp"
                    try:
                        temp_pae_path.write_bytes(src_pae.read_bytes())
                        os.replace(temp_pae_path, dest_pae_path)
                        pae_rel_path = str(dest_pae_path.relative_to(self.cache_dir)).replace("\\", "/")
                        has_pae = 1
                    except Exception as pae_err:
                        logger.warning("Failed to store PAE sidecar file: %s", str(pae_err))
                        if temp_pae_path.exists():
                            temp_pae_path.unlink(missing_ok=True)

            # Relative path to store in DB
            struct_rel_path = str(dest_struct_path.relative_to(self.cache_dir)).replace("\\", "/")

            # Prepare confidence JSON
            cm = result.confidence_metadata
            cm_dump = cm.model_dump(mode="json")
            if "pae_matrix_path" in cm_dump:
                cm_dump["pae_matrix_path"] = pae_rel_path

            now_iso = datetime.now(timezone.utc).isoformat()
            canon_params_json = normalize_prediction_parameters(prediction_parameters)

            # 3. SQLite transaction
            with self._get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO predictions (
                        cache_key, prediction_id, sequence_sha256, canonical_sequence,
                        predictor_name, predictor_version, checkpoint_version,
                        prediction_parameters_json, structure_rel_path, structure_format,
                        structure_sha256, confidence_metadata_json, mean_plddt,
                        confidence_provenance, has_pae, pae_rel_path, is_mock,
                        status, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'completed', ?, ?)
                    ON CONFLICT(cache_key) DO UPDATE SET
                        prediction_id = excluded.prediction_id,
                        structure_rel_path = excluded.structure_rel_path,
                        structure_sha256 = excluded.structure_sha256,
                        confidence_metadata_json = excluded.confidence_metadata_json,
                        mean_plddt = excluded.mean_plddt,
                        confidence_provenance = excluded.confidence_provenance,
                        has_pae = excluded.has_pae,
                        pae_rel_path = excluded.pae_rel_path,
                        status = 'completed',
                        updated_at = excluded.updated_at
                    """,
                    (
                        cache_key,
                        result.prediction_id,
                        result.sequence_sha256,
                        result.input_sequence,
                        result.predictor_name,
                        result.predictor_version,
                        ckpt_id,
                        canon_params_json,
                        struct_rel_path,
                        result.output_structure_format or "pdb",
                        struct_sha,
                        json.dumps(cm_dump),
                        cm.mean_plddt,
                        cm.confidence_provenance,
                        has_pae,
                        pae_rel_path,
                        1 if result.is_mock else 0,
                        now_iso,
                        now_iso,
                    )
                )

                # Associate target/candidate if target_id provided
                if target_id:
                    self._record_association_locked(
                        conn=conn,
                        target_id=target_id,
                        candidate_id=result.candidate_id,
                        cache_key=cache_key,
                        prediction_id=result.prediction_id,
                        sequence_sha256=result.sequence_sha256,
                    )

                conn.commit()

        return cache_key

    def _record_association_locked(
        self,
        conn: sqlite3.Connection,
        target_id: str,
        candidate_id: str,
        cache_key: str,
        prediction_id: str,
        sequence_sha256: str,
    ) -> None:
        """Records candidate association inside an existing connection."""
        now_iso = datetime.now(timezone.utc).isoformat()
        conn.execute(
            """
            INSERT OR REPLACE INTO candidate_associations (
                target_id, candidate_id, cache_key, prediction_id, sequence_sha256, associated_at
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (target_id, candidate_id, cache_key, prediction_id, sequence_sha256, now_iso)
        )

    # =========================================================================
    # Batch Lifecycle Management (Exports & Imports)
    # =========================================================================

    def record_batch_export(
        self,
        batch_id: str,
        target_ids: List[str],
        candidate_count: int,
        predictor_name: str,
        predictor_version: str,
        checkpoint_version: Optional[str],
        manifest_dict: Dict[str, Any],
        items: List[Dict[str, Any]],
    ) -> None:
        """Records an exported batch and its individual items."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock, self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO prediction_batches (
                    batch_id, batch_type, target_ids_json, candidate_count,
                    predictor_name, predictor_version, checkpoint_version,
                    status, created_at, manifest_json
                ) VALUES (?, 'export', ?, ?, ?, ?, ?, 'exported', ?, ?)
                """,
                (
                    batch_id,
                    json.dumps(target_ids),
                    candidate_count,
                    predictor_name,
                    predictor_version,
                    checkpoint_version,
                    now_iso,
                    json.dumps(manifest_dict),
                )
            )

            for it in items:
                conn.execute(
                    """
                    INSERT INTO batch_items (
                        batch_id, target_id, candidate_id, sequence_sha256,
                        cache_key, status, attempted_at
                    ) VALUES (?, ?, ?, ?, ?, 'pending', ?)
                    """,
                    (
                        batch_id,
                        it["target_id"],
                        it["candidate_id"],
                        it["sequence_sha256"],
                        it.get("cache_key"),
                        now_iso,
                    )
                )

            conn.commit()

    def update_batch_item_status(
        self,
        batch_id: str,
        target_id: str,
        candidate_id: str,
        status: Literal["imported", "failed", "skipped_already_cached"],
        cache_key: Optional[str] = None,
        structure_file_name: Optional[str] = None,
        error_message: Optional[str] = None,
        diagnostics: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Updates individual batch item import status and diagnostics."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock, self._get_connection() as conn:
            conn.execute(
                """
                UPDATE batch_items SET
                    status = ?,
                    cache_key = COALESCE(?, cache_key),
                    structure_file_name = ?,
                    error_message = ?,
                    diagnostics_json = ?,
                    attempted_at = ?
                WHERE batch_id = ? AND target_id = ? AND candidate_id = ?
                """,
                (
                    status,
                    cache_key,
                    structure_file_name,
                    error_message,
                    json.dumps(diagnostics or {}) if diagnostics else None,
                    now_iso,
                    batch_id,
                    target_id,
                    candidate_id,
                )
            )
            conn.commit()

    def finalize_batch(
        self,
        batch_id: str,
        status: Literal["completed", "partially_completed", "failed"],
        notes: Optional[str] = None,
    ) -> None:
        """Finalizes batch execution status and timestamp."""
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock, self._get_connection() as conn:
            conn.execute(
                """
                UPDATE prediction_batches SET
                    status = ?,
                    completed_at = ?,
                    notes = ?
                WHERE batch_id = ?
                """,
                (status, now_iso, notes, batch_id)
            )
            conn.commit()

    # =========================================================================
    # Cache Integrity Verification & Cleanup
    # =========================================================================

    def verify_and_repair_cache(self) -> Dict[str, int]:
        """
        Scans all cache entries, verifies file existence and checksums,
        and cleans up orphaned staging files from interrupted operations.

        Returns:
            Dictionary with counts: verified, missing, corrupted, cleaned_staging.
        """
        verified = 0
        missing = 0
        corrupted = 0
        cleaned_staging = 0

        with self._lock:
            # 1. Clean staging directory of leftover temporary files
            if self.staging_dir.exists():
                for tmp_file in self.staging_dir.glob("*.tmp"):
                    try:
                        tmp_file.unlink(missing_ok=True)
                        cleaned_staging += 1
                    except Exception:
                        pass

            # 2. Check DB entries against filesystem
            with self._get_connection() as conn:
                rows = conn.execute("SELECT cache_key, structure_rel_path, structure_sha256 FROM predictions WHERE status = 'completed'").fetchall()
                for row in rows:
                    p = self.cache_dir / row["structure_rel_path"]
                    if not p.exists():
                        missing += 1
                        conn.execute("UPDATE predictions SET status = 'missing_file' WHERE cache_key = ?", (row["cache_key"],))
                    else:
                        sha = hashlib.sha256(p.read_bytes()).hexdigest()
                        if sha != row["structure_sha256"]:
                            corrupted += 1
                            conn.execute("UPDATE predictions SET status = 'checksum_mismatch' WHERE cache_key = ?", (row["cache_key"],))
                        else:
                            verified += 1
                conn.commit()

        return {
            "verified": verified,
            "missing": missing,
            "corrupted": corrupted,
            "cleaned_staging": cleaned_staging,
        }
