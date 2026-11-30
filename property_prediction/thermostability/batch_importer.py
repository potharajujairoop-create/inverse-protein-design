"""TmProt remote batch import engine for Google Colab GPU prediction results.

Validates and ingests remote prediction manifests returned from Colab GPU inference sessions.
Guarantees sequence concordance, finite score validation, provenance preservation,
and detects missing, duplicated, or unexpected candidates without silently discarding failures.

Licensing note:
TmProt licensing remains unresolved pending upstream clarification. IPDP-2 does not vendor
TmProt source code, bundle its checkpoints, or import the TmProt package into its backend.
The out-of-process batch interface provides architectural separation but does not constitute
a legal determination of licensing obligations.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Union
import zipfile

from backend.schemas.property import (
    CandidatePropertyPredictionResult,
    PropertyScoreResult,
    build_candidate_property_prediction,
)
from property_prediction.thermostability.exceptions import (
    TmProtBatchImportError,
    TmProtCandidateMappingError,
    TmProtManifestVersionError,
    TmProtScoreValidationError,
    TmProtSequenceMismatchError,
)
from property_prediction.thermostability.schemas import (
    CURRENT_MANIFEST_SCHEMA_VERSION,
    ESM2_BASE_MODEL_IDENTIFIER,
    ESM2_BASE_MODEL_REVISION,
    SUPPORTED_MANIFEST_VERSIONS,
    TMPROT_ADAPTER_REVISION,
    TMPROT_MODEL_IDENTIFIER,
    TmProtBatchImportResponse,
    TmProtExportManifest,
    TmProtPredictionRecord,
    TmProtReturnManifest,
)

logger = logging.getLogger(__name__)


# Security thresholds for imported ZIP archives
MAX_ZIP_MEMBER_COUNT: int = 1000
MAX_ZIP_SINGLE_FILE_BYTES: int = 50 * 1024 * 1024  # 50 MB
MAX_ZIP_TOTAL_BYTES: int = 100 * 1024 * 1024       # 100 MB
MAX_ZIP_COMPRESSION_RATIO: float = 100.0

DANGEROUS_EXTENSIONS: Set[str] = {
    ".exe", ".bat", ".cmd", ".sh", ".bash", ".ps1", ".vbs",
    ".dll", ".so", ".dylib", ".com", ".scr", ".msi", ".jar",
}


class TmProtBatchImporter:
    """
    Imports and validates remote thermostability prediction batches from Colab GPU sessions.

    Guarantees:
    - Validates manifest schema versions against SUPPORTED_MANIFEST_VERSIONS.
    - Reconciles candidate IDs against the original export manifest.
    - Enforces sequence-to-result correspondence via SHA-256 hash validation.
    - Validates that raw prediction scores are finite numeric floats (rejects NaN, +Inf, -Inf).
    - Preserves exact raw scalar floating-point precision without premature rounding.
    - Strictly enforces units ('°C') and directionality ('higher_is_better=True').
    - Detects missing, duplicated, and unexpected candidate entries.
    - Converts results seamlessly to typed IPDP-2 PropertyScoreResult and CandidatePropertyPredictionResult.
    - Preserves complete upstream model provenance, execution metadata, and benchmark generalization caveats.
    """

    def __init__(
        self,
        require_provenance: bool = True,
        strict_candidate_set: bool = True,
    ):
        self.require_provenance = require_provenance
        self.strict_candidate_set = strict_candidate_set

    def import_from_archive_or_path(
        self,
        source: Union[Path, str, Dict[str, Any]],
        export_manifest: Optional[Union[TmProtExportManifest, Dict[str, Any], Path, str]] = None,
    ) -> TmProtBatchImportResponse:
        """
        Ingests prediction results from a ZIP archive path, JSON manifest path, or raw dictionary.

        Args:
            source: Path to return ZIP archive, Path to results JSON manifest, or manifest dict.
            export_manifest: Optional reference export manifest (dict, object, or file path).

        Returns:
            TmProtBatchImportResponse with validated prediction records.
        """
        # Resolve reference export manifest if provided as path
        ref_manifest: Optional[TmProtExportManifest] = None
        if export_manifest is not None:
            if isinstance(export_manifest, TmProtExportManifest):
                ref_manifest = export_manifest
            elif isinstance(export_manifest, dict):
                ref_manifest = TmProtExportManifest.model_validate(export_manifest)
            else:
                p = Path(export_manifest)
                if not p.is_file():
                    raise TmProtBatchImportError(f"Export manifest file not found: {p}")
                with open(p, "r", encoding="utf-8") as f:
                    ref_manifest = TmProtExportManifest.model_validate(json.load(f))

        # Parse source payload
        manifest_data: Dict[str, Any]
        if isinstance(source, dict):
            manifest_data = source
        else:
            source_path = Path(source)
            if not source_path.exists():
                raise TmProtBatchImportError(f"Source results path does not exist: {source_path}")

            if source_path.suffix.lower() == ".zip":
                manifest_data = self._read_manifest_from_zip(source_path)
            elif source_path.suffix.lower() == ".json":
                with open(source_path, "r", encoding="utf-8") as f:
                    manifest_data = json.load(f)
            else:
                raise TmProtBatchImportError(
                    f"Unsupported results format '{source_path.suffix}'. Expected .zip or .json."
                )

        return self.import_manifest(manifest_data, export_manifest=ref_manifest)

    def import_manifest(
        self,
        manifest_data: Dict[str, Any],
        export_manifest: Optional[TmProtExportManifest] = None,
    ) -> TmProtBatchImportResponse:
        """
        Validates and processes raw return manifest dictionary.

        Args:
            manifest_data: Dict conforming to TmProtReturnManifest.
            export_manifest: Optional original TmProtExportManifest for reconciliation.

        Returns:
            Validated TmProtBatchImportResponse.
        """
        if not isinstance(manifest_data, dict):
            raise TmProtBatchImportError(f"Manifest data must be a dictionary, got {type(manifest_data).__name__}")

        # 1. Version validation
        schema_version = str(manifest_data.get("manifest_version") or "").strip()
        if not schema_version:
            raise TmProtManifestVersionError("Manifest missing required 'manifest_version' field.")
        if schema_version not in SUPPORTED_MANIFEST_VERSIONS:
            raise TmProtManifestVersionError(
                f"Unsupported manifest version '{schema_version}'. Supported versions: {sorted(list(SUPPORTED_MANIFEST_VERSIONS))}"
            )

        job_id = str(manifest_data.get("job_id") or "").strip()
        if not job_id:
            raise TmProtBatchImportError("Manifest missing required 'job_id' field.")

        # Reconcile job_id if export manifest provided
        if export_manifest and export_manifest.job_id != job_id:
            raise TmProtCandidateMappingError(
                f"Job ID mismatch: return manifest has '{job_id}', "
                f"export manifest has '{export_manifest.job_id}'."
            )

        raw_results = manifest_data.get("results")
        if raw_results is None or not isinstance(raw_results, list):
            raise TmProtBatchImportError("Return manifest missing 'results' list.")
        if len(raw_results) == 0:
            raise TmProtBatchImportError("Return manifest contains an empty 'results' list: no predictions found.")

        # Build lookup table from export manifest if available
        export_cand_map: Dict[str, str] = {}  # cand_id -> sequence_sha256
        export_target_map: Dict[str, str] = {}  # cand_id -> target_id
        if export_manifest:
            for item in export_manifest.candidates:
                export_cand_map[item.candidate_id] = item.sequence_sha256
                export_target_map[item.candidate_id] = item.target_id

        seen_candidate_ids: Set[str] = set()
        validated_records: List[TmProtPredictionRecord] = []
        predicted_count = 0
        failed_count = 0
        skipped_count = 0

        for idx, item_data in enumerate(raw_results):
            if not isinstance(item_data, dict):
                raise TmProtBatchImportError(f"Result entry at index {idx} is not a dictionary.")

            cand_id = str(item_data.get("candidate_id") or "").strip()
            if not cand_id:
                raise TmProtCandidateMappingError(f"Result entry at index {idx} has an empty 'candidate_id'.")

            # Check duplicate candidate IDs
            if cand_id in seen_candidate_ids:
                raise TmProtCandidateMappingError(
                    f"Duplicate candidate_id '{cand_id}' detected in return manifest results."
                )
            seen_candidate_ids.add(cand_id)

            # Check unexpected candidate ID
            if export_manifest and self.strict_candidate_set:
                if cand_id not in export_cand_map:
                    raise TmProtCandidateMappingError(
                        f"Unexpected candidate_id '{cand_id}' found in return manifest "
                        f"that was not in the export manifest."
                    )

            # Validate sequence concordance via SHA-256
            item_sha256 = str(item_data.get("sequence_sha256") or "").strip().lower()
            if not item_sha256:
                raise TmProtSequenceMismatchError(
                    f"Candidate '{cand_id}' result missing 'sequence_sha256'."
                )

            if export_manifest and cand_id in export_cand_map:
                expected_sha256 = export_cand_map[cand_id].lower()
                if item_sha256 != expected_sha256:
                    raise TmProtSequenceMismatchError(
                        f"Sequence SHA-256 mismatch for candidate '{cand_id}': "
                        f"expected {expected_sha256}, got {item_sha256}. Sequence corruption detected."
                    )

            # Validate prediction record via Pydantic model
            try:
                rec = TmProtPredictionRecord.model_validate(item_data)
                # Retain target_id from export manifest if not provided in return item
                if rec.target_id is None and cand_id in export_target_map:
                    rec.target_id = export_target_map[cand_id]
            except Exception as e:
                raise TmProtScoreValidationError(
                    f"Validation failed for candidate '{cand_id}' prediction record: {e}"
                ) from e

            # Verify model provenance integrity if required
            if self.require_provenance:
                if rec.model_name != TMPROT_MODEL_IDENTIFIER:
                    raise TmProtBatchImportError(
                        f"Candidate '{cand_id}' has unexpected model_name '{rec.model_name}', "
                        f"expected '{TMPROT_MODEL_IDENTIFIER}'."
                    )
                if rec.adapter_revision != TMPROT_ADAPTER_REVISION:
                    raise TmProtBatchImportError(
                        f"Candidate '{cand_id}' has unexpected adapter_revision '{rec.adapter_revision}', "
                        f"expected '{TMPROT_ADAPTER_REVISION}'."
                    )
                if rec.base_model != ESM2_BASE_MODEL_IDENTIFIER:
                    raise TmProtBatchImportError(
                        f"Candidate '{cand_id}' has unexpected base_model '{rec.base_model}', "
                        f"expected '{ESM2_BASE_MODEL_IDENTIFIER}'."
                    )
                if rec.base_model_revision != ESM2_BASE_MODEL_REVISION:
                    raise TmProtBatchImportError(
                        f"Candidate '{cand_id}' has unexpected base_model_revision '{rec.base_model_revision}', "
                        f"expected '{ESM2_BASE_MODEL_REVISION}'."
                    )

            if rec.status == "predicted":
                predicted_count += 1
            elif rec.status == "failed":
                failed_count += 1
            elif rec.status == "skipped":
                skipped_count += 1

            validated_records.append(rec)

        # Check missing candidates if export manifest provided
        if export_manifest and self.strict_candidate_set:
            missing_candidates = set(export_cand_map.keys()) - seen_candidate_ids
            if missing_candidates:
                raise TmProtCandidateMappingError(
                    f"Return manifest is missing results for {len(missing_candidates)} "
                    f"expected candidates: {sorted(list(missing_candidates))}."
                )

        # Determine overall import status
        overall_status: str
        if failed_count == 0 and skipped_count == 0:
            overall_status = "completed"
        elif predicted_count > 0:
            overall_status = "partially_completed"
        else:
            overall_status = "failed"

        return TmProtBatchImportResponse(
            job_id=job_id,
            manifest_version=schema_version,
            total_candidates=len(validated_records),
            predicted_count=predicted_count,
            failed_count=failed_count,
            skipped_count=skipped_count,
            status=overall_status,
            predictions=validated_records,
            imported_at=datetime.now(timezone.utc).isoformat(),
        )

    def to_property_score_results(
        self,
        import_response: TmProtBatchImportResponse,
    ) -> Dict[str, PropertyScoreResult]:
        """
        Converts validated TmProtPredictionRecords to standard PropertyScoreResult objects
        keyed by candidate_id.
        """
        results: Dict[str, PropertyScoreResult] = {}
        for rec in import_response.predictions:
            results[rec.candidate_id] = PropertyScoreResult(
                predictor_name=rec.model_name,
                predictor_version=f"{rec.adapter_revision[:8]}",
                prediction_type="melting_temperature",
                raw_score=rec.raw_score,
                normalized_score=None,
                units=rec.units,
                score_interpretation=rec.score_interpretation,
                higher_is_better=rec.higher_is_better,
                method_category="computational_ml",
                status=rec.status,
                error_message=rec.error_message,
                skip_reason=rec.skip_reason,
                is_mock=False,
                is_computational=True,
                is_experimental=False,
                predicted_at=rec.predicted_at,
                provenance={
                    **rec.model_dump(),
                    "predictor_name": rec.model_name,
                },
            )
        return results

    def to_candidate_property_results(
        self,
        import_response: TmProtBatchImportResponse,
    ) -> Dict[str, CandidatePropertyPredictionResult]:
        """
        Converts validated TmProtPredictionRecords to unified CandidatePropertyPredictionResult
        objects ready for evaluation service or candidate record persistence.
        """
        score_results = self.to_property_score_results(import_response)
        candidate_results: Dict[str, CandidatePropertyPredictionResult] = {}
        for cand_id, score_res in score_results.items():
            candidate_results[cand_id] = build_candidate_property_prediction(
                candidate_id=cand_id,
                thermostability_result=score_res,
                solubility_result=None,
            )
        return candidate_results

    def _read_manifest_from_zip(self, zip_path: Path) -> Dict[str, Any]:
        """Extracts and parses manifest.json from a results ZIP archive securely without filesystem extraction.

        Guarantees:
        - Rejects path traversal (Unix and Windows style, '..', drive letters).
        - Rejects absolute paths and drive-qualified paths.
        - Rejects symlinks and unusual UNIX file types (FIFO, device nodes, sockets).
        - Rejects duplicate member names.
        - Enforces max member count (1,000), max single file size (50 MB), max total uncompressed size (100 MB).
        - Detects suspicious compression ratios (zip bombs).
        - Rejects dangerous executable file extensions.
        - Detects and rejects ambiguous or multiple manifest files.
        - Does not extract files to disk; parses manifest strictly in memory.
        - Does not leak server filesystem paths in error messages.
        """
        try:
            zf = zipfile.ZipFile(zip_path, "r")
        except zipfile.BadZipFile as e:
            raise TmProtBatchImportError("Uploaded file is not a valid ZIP archive or is corrupted.") from e
        except Exception as e:
            raise TmProtBatchImportError("Failed to open uploaded ZIP archive.") from e

        with zf:
            infolist = zf.infolist()
            if len(infolist) == 0:
                raise TmProtBatchImportError("ZIP archive is empty (contains no files).")

            if len(infolist) > MAX_ZIP_MEMBER_COUNT:
                raise TmProtBatchImportError(
                    f"ZIP archive member count ({len(infolist)}) exceeds maximum limit ({MAX_ZIP_MEMBER_COUNT})."
                )

            seen_names: Set[str] = set()
            manifest_members: List[zipfile.ZipInfo] = []
            total_uncompressed = 0

            for member in infolist:
                raw_name = member.filename
                norm_name = raw_name.replace("\\", "/")

                # 1. Absolute and drive-qualified path check (Unix & Windows)
                if (
                    norm_name.startswith("/")
                    or norm_name.startswith("//")
                    or (len(norm_name) > 1 and norm_name[1] == ":")
                    or (len(raw_name) > 1 and raw_name[1] == ":")
                    or raw_name.startswith("\\\\")
                ):
                    raise TmProtBatchImportError(
                        f"Unsafe absolute or drive-qualified path detected in ZIP archive: '{raw_name}'."
                    )

                # 2. Path traversal check (Zip Slip - Unix & Windows)
                parts = [p for p in norm_name.split("/") if p]
                if ".." in parts or any(p.startswith("..") for p in parts):
                    raise TmProtBatchImportError(
                        f"Unsafe directory traversal detected in ZIP archive: '{raw_name}'."
                    )

                # 3. Duplicate entry name check (case-insensitive lookup)
                clean_lookup_name = norm_name.rstrip("/").lower()
                if clean_lookup_name in seen_names:
                    raise TmProtBatchImportError(
                        f"Duplicate entry name detected in ZIP archive: '{raw_name}'."
                    )
                seen_names.add(clean_lookup_name)

                # 4. Symbolic links and unusual entry types (UNIX mode check)
                unix_mode = (member.external_attr >> 16) & 0o170000
                if unix_mode in {
                    0o120000,  # S_IFLNK (symlink)
                    0o020000,  # S_IFCHR (character device)
                    0o060000,  # S_IFBLK (block device)
                    0o010000,  # S_IFIFO (FIFO)
                    0o140000,  # S_IFSOCK (socket)
                }:
                    raise TmProtBatchImportError(
                        f"Forbidden entry type (e.g. symlink/device/socket) detected in ZIP archive: '{raw_name}'."
                    )

                # 5. Dangerous file extensions
                ext = Path(norm_name).suffix.lower()
                if ext in DANGEROUS_EXTENSIONS:
                    raise TmProtBatchImportError(
                        f"Forbidden file extension '{ext}' detected in ZIP archive: '{raw_name}'."
                    )

                # 6. File size and total uncompressed size checks
                if not member.is_dir():
                    if member.file_size > MAX_ZIP_SINGLE_FILE_BYTES:
                        raise TmProtBatchImportError(
                            f"ZIP member '{raw_name}' uncompressed size ({member.file_size} bytes) "
                            f"exceeds limit ({MAX_ZIP_SINGLE_FILE_BYTES} bytes)."
                        )
                    total_uncompressed += member.file_size
                    if total_uncompressed > MAX_ZIP_TOTAL_BYTES:
                        raise TmProtBatchImportError(
                            f"Total uncompressed ZIP size ({total_uncompressed} bytes) "
                            f"exceeds limit ({MAX_ZIP_TOTAL_BYTES} bytes)."
                        )

                    # 7. Zip bomb / compression ratio check
                    if member.file_size > 1024 and member.compress_size > 0:
                        ratio = member.file_size / member.compress_size
                        if ratio > MAX_ZIP_COMPRESSION_RATIO:
                            raise TmProtBatchImportError(
                                f"Suspicious compression ratio ({ratio:.1f}:1) for entry '{raw_name}' (potential zip bomb)."
                            )

                    # Check for manifest / results file
                    base_name = Path(norm_name).name.lower()
                    if base_name in {"manifest.json", "results.json"}:
                        manifest_members.append(member)

            # 8. Manifest presence and ambiguity check
            if len(manifest_members) == 0:
                raise TmProtBatchImportError(
                    "No manifest.json or results.json found in ZIP archive."
                )
            if len(manifest_members) > 1:
                manifest_names = [m.filename for m in manifest_members]
                raise TmProtBatchImportError(
                    f"Ambiguous manifest files detected in ZIP archive; expected exactly one manifest, found: {manifest_names}."
                )

            manifest_info = manifest_members[0]
            try:
                with zf.open(manifest_info) as mf:
                    content = mf.read().decode("utf-8")
                    return json.loads(content)
            except json.JSONDecodeError as e:
                raise TmProtBatchImportError("Invalid JSON in manifest within ZIP archive.") from e
            except Exception as e:
                raise TmProtBatchImportError(f"Failed to read manifest from ZIP archive: {str(e)}") from e
