"""Offline batch import engine for results returned by mentor Colab GPU sessions."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import shutil
import tempfile
from typing import Any, Dict, List, Optional, Tuple
import uuid

import numpy as np

from structure_evaluation.exceptions import StructureParsingError
from structure_evaluation.structure_parser import StructureParser
from structure_prediction.cache_key import compute_prediction_cache_key
from structure_prediction.exceptions import (
    AlignmentAmbiguityError,
    MockContaminationError,
    PAEValidationError,
    PredictionOutputValidationError,
    SequenceStructureMismatchError,
    StructureFileNotFoundError,
)
from structure_prediction.external_import import (
    align_and_classify_concordance,
    create_default_pairwise_aligner,
    validate_pae_matrix_file,
)
from structure_prediction.plddt_scaling import (
    validate_canonical_plddt_b_factors,
    validate_scale_metadata,
)
from structure_prediction.models import (
    ConfidenceMetadata,
    ConfidenceProvenance,
    ConfidenceSource,
    PAEIndexingConvention,
    StructurePredictionResult,
)
from structure_prediction.pae_mapping import map_pae_to_residues
from structure_prediction.prediction_cache import StructurePredictionCache
from structure_prediction.zip_security import SecureZipExtractor, ZipSecurityViolationError

logger = logging.getLogger(__name__)


class BatchImportError(Exception):
    """Raised when batch import fails critically at the archive or manifest level."""
    pass


class BatchImportItemResult:
    """Record of an individual candidate's import outcome."""

    def __init__(
        self,
        candidate_id: str,
        target_id: str,
        sequence_sha256: str,
        status: str,
        cache_key: Optional[str] = None,
        error_message: Optional[str] = None,
        diagnostics: Optional[Dict[str, Any]] = None,
    ):
        self.candidate_id = candidate_id
        self.target_id = target_id
        self.sequence_sha256 = sequence_sha256
        self.status = status  # 'imported', 'failed', 'skipped_already_cached'
        self.cache_key = cache_key
        self.error_message = error_message
        self.diagnostics = diagnostics or {}


class StructurePredictionBatchImporter:
    """
    Imports and validates prediction batches returned as ZIP archives from Colab GPU runs.

    Guarantees:
    - Pre-extraction ZIP security inspection (Zip Slip, zip bombs, symlinks, absolute paths).
    - Manifest parsing and identity verification.
    - Structural parsing and coordinate coverage validation via StructureParser.
    - Sequence concordance verification (rejects mutations, insertions, deletions).
    - Synthetic mock detection and rejection.
    - Rigorous numerical PAE validation (finiteness, non-negativity, dimension matching).
    - Partial batch success: valid candidates are committed to cache even if other candidates fail.
    - Diagnostic recording for every failed item in the database.
    - Complete cleanup of temporary extraction workspaces.
    """

    def __init__(
        self,
        cache: StructurePredictionCache,
        parser: Optional[StructureParser] = None,
        zip_extractor: Optional[SecureZipExtractor] = None,
        assert_trusted_batch: bool = True,
    ):
        self.cache = cache
        self.parser = parser or StructureParser()
        self.zip_extractor = zip_extractor or SecureZipExtractor()
        self.aligner = create_default_pairwise_aligner()
        self.assert_trusted_batch = assert_trusted_batch

    def import_zip_archive(
        self,
        zip_path: Path,
        expected_batch_id: Optional[str] = None,
        allow_mock: bool = False,
    ) -> Dict[str, Any]:
        """
        Validates and imports a ZIP archive from mentor's Colab run.

        Args:
            zip_path: Path to the input ZIP archive.
            expected_batch_id: Optional batch_id to verify against manifest.
            allow_mock: Whether synthetic mock predictions are permitted (default: False).

        Returns:
            Dict summarizing import outcomes: batch_id, total, imported, failed, skipped, items.
        """
        zip_path = Path(zip_path).resolve()
        if not zip_path.exists():
            raise StructureFileNotFoundError(f"Import ZIP archive does not exist: {zip_path}")

        temp_extract_dir = Path(tempfile.mkdtemp(prefix="ipdp2_batch_import_"))
        try:
            # 1. Secure bounded extraction
            extracted_files = self.zip_extractor.extract_safe(zip_path, temp_extract_dir)

            # 2. Locate and parse manifest
            manifest_path = temp_extract_dir / "manifest.json"
            if not manifest_path.exists():
                # Check subdirectories if archive had a root wrapper folder
                candidates = list(temp_extract_dir.glob("**/manifest.json"))
                if candidates:
                    manifest_path = candidates[0]
                else:
                    raise BatchImportError(
                        f"ZIP archive '{zip_path.name}' is missing mandatory 'manifest.json' file."
                    )

            try:
                manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
            except Exception as err:
                raise BatchImportError(f"Failed to parse manifest.json as valid JSON: {str(err)}") from err

            # 3. Validate manifest metadata
            batch_id = str(manifest_data.get("batch_id") or f"import-{uuid.uuid4().hex[:8]}")
            if expected_batch_id and batch_id != expected_batch_id:
                raise BatchImportError(
                    f"Manifest batch_id '{batch_id}' does not match expected_batch_id '{expected_batch_id}'."
                )

            predictor_name = str(manifest_data.get("predictor_name") or manifest_data.get("predictor_requested") or "esmfold")
            predictor_version = str(manifest_data.get("predictor_version") or "1.0.0")
            checkpoint_version = manifest_data.get("checkpoint_version")

            candidates_meta = manifest_data.get("candidates")
            if not candidates_meta or not isinstance(candidates_meta, list):
                raise BatchImportError("manifest.json contains no valid 'candidates' list.")

            base_dir = manifest_path.parent

            # 4. Process each candidate with partial batch resilience
            results: List[BatchImportItemResult] = []
            imported_count = 0
            failed_count = 0
            skipped_count = 0

            for entry in candidates_meta:
                cand_res = self._process_candidate_entry(
                    entry=entry,
                    base_dir=base_dir,
                    batch_id=batch_id,
                    default_predictor=predictor_name,
                    default_version=predictor_version,
                    default_checkpoint=checkpoint_version,
                    allow_mock=allow_mock,
                )
                results.append(cand_res)

                # Update database item status
                if cand_res.status == "imported":
                    imported_count += 1
                    self.cache.update_batch_item_status(
                        batch_id=batch_id,
                        target_id=cand_res.target_id,
                        candidate_id=cand_res.candidate_id,
                        status="imported",
                        cache_key=cand_res.cache_key,
                        structure_file_name=cand_res.diagnostics.get("structure_file"),
                    )
                elif cand_res.status == "skipped_already_cached":
                    skipped_count += 1
                    self.cache.update_batch_item_status(
                        batch_id=batch_id,
                        target_id=cand_res.target_id,
                        candidate_id=cand_res.candidate_id,
                        status="skipped_already_cached",
                        cache_key=cand_res.cache_key,
                    )
                else:
                    failed_count += 1
                    self.cache.update_batch_item_status(
                        batch_id=batch_id,
                        target_id=cand_res.target_id,
                        candidate_id=cand_res.candidate_id,
                        status="failed",
                        error_message=cand_res.error_message,
                        diagnostics=cand_res.diagnostics,
                    )

            # Finalize overall batch status
            if failed_count == 0:
                final_batch_status = "completed"
            elif imported_count > 0:
                final_batch_status = "partially_completed"
            else:
                final_batch_status = "failed"

            notes = f"Imported {imported_count}/{len(candidates_meta)} candidates. Failed: {failed_count}, Skipped: {skipped_count}."
            self.cache.finalize_batch(batch_id=batch_id, status=final_batch_status, notes=notes)

            return {
                "batch_id": batch_id,
                "status": final_batch_status,
                "total_candidates": len(candidates_meta),
                "imported_count": imported_count,
                "failed_count": failed_count,
                "skipped_count": skipped_count,
                "items": [
                    {
                        "candidate_id": r.candidate_id,
                        "target_id": r.target_id,
                        "status": r.status,
                        "cache_key": r.cache_key,
                        "error": r.error_message,
                    }
                    for r in results
                ],
            }

        finally:
            # Clean up all extracted files in temporary directory
            shutil.rmtree(temp_extract_dir, ignore_errors=True)

    def _process_candidate_entry(
        self,
        entry: Dict[str, Any],
        base_dir: Path,
        batch_id: str,
        default_predictor: str,
        default_version: str,
        default_checkpoint: Optional[str],
        allow_mock: bool,
    ) -> BatchImportItemResult:
        """Validates and persists an individual candidate from the batch."""
        cand_id = str(entry.get("candidate_id") or "").strip()
        target_id = str(entry.get("target_id") or "default_target").strip()
        expected_seq_sha = str(entry.get("sequence_sha256") or "").strip().lower()
        sequence = entry.get("sequence")

        if not cand_id:
            return BatchImportItemResult(
                candidate_id="unknown",
                target_id=target_id,
                sequence_sha256=expected_seq_sha,
                status="failed",
                error_message="Entry is missing candidate_id.",
            )

        # 1. Locate predicted structure file
        struct_file_rel = entry.get("structure_file") or f"{cand_id}.pdb"
        struct_path = base_dir / struct_file_rel
        if not struct_path.exists():
            # Check mmCIF alternative
            cif_alt = base_dir / f"{cand_id}.cif"
            if cif_alt.exists():
                struct_path = cif_alt
            else:
                return BatchImportItemResult(
                    candidate_id=cand_id,
                    target_id=target_id,
                    sequence_sha256=expected_seq_sha,
                    status="failed",
                    error_message=f"Predicted structure file '{struct_file_rel}' not found in archive.",
                )

        struct_format = "pdb" if struct_path.suffix.lower() == ".pdb" else "mmcif"
        struct_bytes = struct_path.read_bytes()
        if len(struct_bytes) == 0:
            return BatchImportItemResult(
                candidate_id=cand_id,
                target_id=target_id,
                sequence_sha256=expected_seq_sha,
                status="failed",
                error_message=f"Predicted structure file '{struct_path.name}' is empty (0 bytes).",
            )
        file_sha256 = hashlib.sha256(struct_bytes).hexdigest()

        # 2. Parse structure with StructureParser
        try:
            parsed_record = self.parser.parse(
                file_input=struct_path,
                structure_id=cand_id,
            )
        except Exception as parse_err:
            return BatchImportItemResult(
                candidate_id=cand_id,
                target_id=target_id,
                sequence_sha256=expected_seq_sha,
                status="failed",
                error_message=f"Structural parsing failed: {str(parse_err)}",
            )

        if parsed_record.validation_result.resolved_ca_count == 0:
            return BatchImportItemResult(
                candidate_id=cand_id,
                target_id=target_id,
                sequence_sha256=expected_seq_sha,
                status="failed",
                error_message="Structure contains zero resolved C-alpha coordinates.",
            )

        # 3. Mock Quarantine Check
        is_mock_detected = bool(
            entry.get("is_mock", False)
            or parsed_record.metadata.is_mock
            or "REMARK 999 SYNTHETIC TEST FIXTURE" in struct_bytes.decode("utf-8", errors="ignore")
        )
        if is_mock_detected and not allow_mock:
            return BatchImportItemResult(
                candidate_id=cand_id,
                target_id=target_id,
                sequence_sha256=expected_seq_sha,
                status="failed",
                error_message="Mock structure rejected by scientific mock quarantine policy.",
            )

        # 4. Sequence Concordance
        observed_seq = parsed_record.extracted_sequence
        if not observed_seq:
            return BatchImportItemResult(
                candidate_id=cand_id,
                target_id=target_id,
                sequence_sha256=expected_seq_sha,
                status="failed",
                error_message="No amino acid sequence could be extracted from structure.",
            )

        candidate_seq = sequence or observed_seq
        cand_seq_sha = hashlib.sha256(candidate_seq.encode("utf-8")).hexdigest()

        if expected_seq_sha and cand_seq_sha != expected_seq_sha:
            return BatchImportItemResult(
                candidate_id=cand_id,
                target_id=target_id,
                sequence_sha256=expected_seq_sha,
                status="failed",
                error_message=f"Candidate sequence SHA-256 mismatch (expected {expected_seq_sha}, observed {cand_seq_sha}).",
            )

        concordance = align_and_classify_concordance(
            candidate_sequence=candidate_seq,
            observed_sequence=observed_seq,
            aligner=self.aligner,
        )

        if not concordance.get("is_alignment_unique", True):
            return BatchImportItemResult(
                candidate_id=cand_id,
                target_id=target_id,
                sequence_sha256=cand_seq_sha,
                status="failed",
                error_message="Alignment ambiguity: multiple co-optimal sequence alignments detected.",
            )

        if concordance.get("sequence_mismatch", False):
            subs = concordance.get("substitutions", 0)
            dels = concordance.get("internal_deletions", 0)
            inss = concordance.get("internal_insertions", 0)
            return BatchImportItemResult(
                candidate_id=cand_id,
                target_id=target_id,
                sequence_sha256=cand_seq_sha,
                status="failed",
                error_message=f"Sequence-structure mismatch: {subs} substitution(s), {dels} deletion(s), {inss} insertion(s).",
            )

        # 5. Confidence & PAE Validation
        conf_data = entry.get("confidence") or entry.get("confidence_metadata") or {}
        plddt_vals = conf_data.get("plddt_values")
        mean_plddt = conf_data.get("mean_plddt")
        plddt_source: ConfidenceSource = conf_data.get("plddt_source", "direct_output" if plddt_vals else "none")

        if plddt_vals:
            # Enforce canonical pLDDT scale and provenance metadata validation
            scale_ok, scale_err = validate_canonical_plddt_b_factors(
                b_factors=plddt_vals,
                declared_scale=conf_data.get("plddt_scale"),
                provenance_metadata=conf_data,
            )
            if not scale_ok:
                return BatchImportItemResult(
                    candidate_id=cand_id,
                    target_id=target_id,
                    sequence_sha256=cand_seq_sha,
                    status="failed",
                    error_message=f"pLDDT scale validation failed: {scale_err}",
                )

        if plddt_vals and mean_plddt is None:
            mean_plddt = float(np.mean(plddt_vals))

        # Provenance Tier
        if is_mock_detected:
            provenance: ConfidenceProvenance = "unverified"
        elif self.assert_trusted_batch:
            provenance = "adapter_verified"
        else:
            provenance = "unverified"

        # PAE sidecar handling
        pae_file_rel = entry.get("pae_file") or conf_data.get("pae_matrix_path")
        pae_path: Optional[Path] = None
        has_pae = False
        pae_indexing: Optional[PAEIndexingConvention] = conf_data.get("pae_indexing_convention", "candidate_sequence")
        mapped_residues = None
        is_complete_mapping = None
        unmapped_indices = []

        if pae_file_rel:
            raw_pae_path = base_dir / str(pae_file_rel)
            if raw_pae_path.exists():
                try:
                    expected_lens = [len(candidate_seq), len(parsed_record.residues)]
                    pae_arr = validate_pae_matrix_file(raw_pae_path, expected_lengths=expected_lens)
                    res_mapping = concordance.get("residue_mapping", {})
                    mapped_residues, is_complete_mapping, unmapped_indices = map_pae_to_residues(
                        raw_pae=pae_arr,
                        indexing_convention=pae_indexing,
                        candidate_sequence=candidate_seq,
                        structure_record=parsed_record,
                        residue_mapping=res_mapping,
                        is_alignment_unique=True,
                    )
                    pae_path = raw_pae_path
                    has_pae = True
                except (PAEValidationError, AlignmentAmbiguityError) as pae_err:
                    return BatchImportItemResult(
                        candidate_id=cand_id,
                        target_id=target_id,
                        sequence_sha256=cand_seq_sha,
                        status="failed",
                        error_message=f"PAE validation failed: {str(pae_err)}",
                    )

        confidence_meta = ConfidenceMetadata(
            plddt_values=plddt_vals,
            plddt_source=plddt_source,
            mean_plddt=mean_plddt,
            pae_matrix_path=pae_path,
            pae_source="colab_gpu_run" if has_pae else None,
            confidence_method=conf_data.get("confidence_method", "esmfold_trunk"),
            confidence_available=bool(plddt_vals is not None or has_pae),
            confidence_provenance=provenance,
            pae_indexing_convention=pae_indexing if has_pae else None,
            pae_mapped_residues=mapped_residues,
            pae_is_complete_mapping=is_complete_mapping,
            pae_unmapped_indices=unmapped_indices,
            confidence_warnings=list(conf_data.get("warnings", [])),
        )

        pred_name = str(entry.get("predictor_name") or default_predictor)
        pred_version = str(entry.get("predictor_version") or default_version)
        ckpt_ver = entry.get("checkpoint_version") or default_checkpoint
        params = entry.get("parameters") or {}

        # 6. Construct StructurePredictionResult
        pred_id = f"colab-{batch_id}-{cand_id}"
        pred_result = StructurePredictionResult(
            prediction_id=pred_id,
            candidate_id=cand_id,
            input_sequence=candidate_seq,
            sequence_sha256=cand_seq_sha,
            predictor_name=pred_name,
            predictor_version=pred_version,
            checkpoint_version=ckpt_ver,
            prediction_timestamp=datetime.now(timezone.utc),
            prediction_status="completed",
            output_structure_path=struct_path,
            output_structure_format=struct_format,
            confidence_metadata=confidence_meta,
            warnings=[f"Imported from Colab GPU batch '{batch_id}'."],
            errors=[],
            is_mock=is_mock_detected,
            observed_sequence=observed_seq,
            structure_file_sha256=file_sha256,
            selected_chain=parsed_record.selected_chain,
            concordance_classification=concordance,
            partial_coverage_info={
                "partial_coverage": concordance.get("partial_coverage", False),
                "missing_n_term": concordance.get("missing_n_term", 0),
                "missing_c_term": concordance.get("missing_c_term", 0),
            },
        )

        # 7. Store in Cache (Atomic Filesystem & SQLite Transaction)
        try:
            cache_key = self.cache.store(
                result=pred_result,
                target_id=target_id,
                prediction_parameters=params,
            )
            return BatchImportItemResult(
                candidate_id=cand_id,
                target_id=target_id,
                sequence_sha256=cand_seq_sha,
                status="imported",
                cache_key=cache_key,
                diagnostics={"structure_file": struct_path.name, "mean_plddt": mean_plddt},
            )
        except Exception as store_err:
            return BatchImportItemResult(
                candidate_id=cand_id,
                target_id=target_id,
                sequence_sha256=cand_seq_sha,
                status="failed",
                error_message=f"Failed to persist prediction in cache: {str(store_err)}",
            )
