"""Service coordinating Google Colab ESMFold batch export and import workflows."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
from typing import Any, Dict, List, Optional, Set, Tuple
import uuid
import zipfile

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from backend.schemas.candidate import CandidateRecord
from backend.schemas.colab import (
    ColabExportCandidateInfo,
    ColabExcludedCandidateInfo,
    ColabExportResponse,
    ColabImportItemResult,
    ColabImportResponse,
    ColabPredictionStatusResponse,
)
from backend.services._pdb_security import (
    read_regular_file_bytes_no_follow,
    validate_single_path_identifier,
)
from backend.services.generation_service import (
    GenerationService,
    generation_service as default_generation_service,
)
from backend.services.structure_service import structure_service
from backend.persistence.session import session_scope, get_session_factory
from backend.persistence.models.generation import CandidateModel, GenerationCandidateModel
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.repositories.candidate_repo import (
    CandidateRepository,
    CandidateSequenceCollisionError,
)
from backend.persistence.repositories.generation_repo import GenerationRepository
from backend.persistence.repositories.structure_repo import StructurePredictionRepository
from structure_prediction.plddt_scaling import (
    validate_canonical_plddt_b_factors,
    validate_scale_metadata,
)
from structure_prediction.zip_security import SecureZipExtractor, ZipSecurityViolationError

logger = logging.getLogger("backend.colab_service")

# Canonical 20 amino acid alphabet
CANONICAL_AMINO_ACIDS: Set[str] = set("ACDEFGHIKLMNPQRSTVWY")

# 3-to-1 letter amino acid mapping
THREE_TO_ONE: Dict[str, str] = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
    "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
    "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
    "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
}

PDB_MOCK_MARKER = "REMARK 999 SYNTHETIC TEST FIXTURE"

# Upload and streaming limits
DEFAULT_MAX_UPLOAD_SIZE_BYTES: int = 50 * 1024 * 1024  # 50 MB
UPLOAD_CHUNK_SIZE_BYTES: int = 64 * 1024  # 64 KB


class CandidateNotFoundError(ValueError):
    """Raised when a candidate ID cannot be found in the accepted persistence layer."""
    pass


def compute_sequence_sha256(sequence: str) -> str:
    """Computes SHA-256 digest of normalized sequence string."""
    return hashlib.sha256(sequence.encode("utf-8")).hexdigest()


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
    - If not found by candidate_id, also checks by canonical ID f"cand_{seq_sha}".
    - Strictly fails closed if the candidate is not found in the persistence layer.
      NO fallback candidate records are created in E3.
    - Verifies sequence consistency; raises CandidateSequenceCollisionError on mismatch.
    - Returns a CandidateModel whose candidate_id is strictly the 69-character canonical ID.
    """
    clean_seq = (expected_sequence or "").strip().upper()
    seq_sha = hashlib.sha256(clean_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{seq_sha}"

    cand_model = cand_repo.get_by_id(candidate_id)
    if cand_model is None:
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

    return cand_model


class ColabService:
    """Coordinates preparation of Colab export bundles and ingestion of predicted structures."""

    def __init__(
        self,
        exports_dir: Optional[Path] = None,
        predicted_structures_dir: Optional[Path] = None,
        zip_extractor: Optional[SecureZipExtractor] = None,
        allow_mock: bool = False,
        max_upload_size: Optional[int] = None,
        upload_chunk_size: Optional[int] = None,
        session_factory: Optional[sessionmaker[Session]] = None,
        generation_service_instance: Optional[GenerationService] = None,
    ):
        self.exports_dir = Path(exports_dir or "exports").resolve()
        self.predicted_structures_dir = Path(predicted_structures_dir or "results/predicted_structures").resolve()
        self.zip_extractor = zip_extractor or SecureZipExtractor()
        self.allow_mock = allow_mock
        env_max = os.environ.get("PROTEONOVA_MAX_COLAB_UPLOAD_SIZE")
        if max_upload_size is not None:
            self.max_upload_size = max_upload_size
        elif env_max is not None:
            try:
                self.max_upload_size = int(env_max)
            except ValueError:
                self.max_upload_size = DEFAULT_MAX_UPLOAD_SIZE_BYTES
        else:
            self.max_upload_size = DEFAULT_MAX_UPLOAD_SIZE_BYTES

        self.upload_chunk_size = upload_chunk_size or UPLOAD_CHUNK_SIZE_BYTES
        self._export_bundles: Dict[str, Path] = {}
        self._import_results: Dict[str, ColabImportResponse] = {}
        self._session_factory = session_factory
        self._generation_service = generation_service_instance or default_generation_service

    def clear(self) -> None:
        """Reset internal registries for test isolation."""
        self._export_bundles.clear()
        self._import_results.clear()

    def set_session_factory(self, session_factory: Optional[sessionmaker[Session]]) -> None:
        """Sets the SQLAlchemy session factory for durable persistence."""
        self._session_factory = session_factory

    def get_candidate_prediction_history(
        self, candidate_id: str, predictor_name: Optional[str] = "esmfold"
    ) -> List[StructurePredictionModel]:
        """
        Retrieves structural prediction history for a candidate, ordered newest first.
        
        Detaches returned ORM objects from the session to allow safe access after session closure.
        """
        if self._session_factory is None:
            return []

        try:
            with session_scope(self._session_factory) as session:
                cand_repo = CandidateRepository(session)
                struct_repo = StructurePredictionRepository(session)
                cand_model = cand_repo.get_by_id(candidate_id)
                target_id = cand_model.candidate_id if cand_model else candidate_id
                records = struct_repo.list_history(target_id, predictor_name)
                session.expunge_all()
                return records
        except Exception:
            return []

    def import_predicted_structures_from_file(
        self,
        generation_id: str,
        file_path: Union[str, Path],
    ) -> ColabImportResponse:
        """Convenience method to import results directly from a local ZIP file path."""
        p = Path(file_path)
        return self.import_colab_results(
            generation_id=generation_id,
            zip_bytes=p.read_bytes(),
            archive_filename=p.name,
        )

    def export_candidates_for_colab(
        self,
        generation_id: str,
        output_dir: Optional[Path] = None,
    ) -> ColabExportResponse:
        """
        Creates an organized ZIP bundle for ESMFold prediction in Google Colab.

        Bundle contents:
        - candidates.fasta: candidate IDs and sequences
        - sequences.fasta: sequence hashes and sequences (for deduplicated execution)
        - manifest.json: generation and candidate metadata, provenance, and parameters
        - target_metadata.json: native target structure details
        - README.md: step-by-step Colab execution instructions

        Args:
            generation_id: Completed baseline generation run identifier.
            output_dir: Optional directory to store the generated ZIP bundle.

        Returns:
            ColabExportResponse metadata.
        """
        # 1. Fetch generation job
        gen_resp = self._generation_service.get_generation(generation_id)

        # 2. Check candidate availability
        if not gen_resp.candidates:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Generation run '{generation_id}' contains zero candidates to export."
            )

        # 3. Retrieve target structure metadata
        struct_result = None
        if gen_resp.structure_id in structure_service._processed_results:
            struct_result = structure_service.get_internal_processed_result(gen_resp.structure_id)

        # 4. Filter candidates: export only valid candidates, capture excluded
        exported_candidates_meta: List[ColabExportCandidateInfo] = []
        excluded_candidates_meta: List[ColabExcludedCandidateInfo] = []
        unique_sequences: Dict[str, str] = {}  # sha256 -> sequence

        for cand in gen_resp.candidates:
            cid = cand.candidate_id
            seq = (cand.sequence or "").strip().upper()

            # Validation check
            if cand.validation_status != "valid":
                excluded_candidates_meta.append(
                    ColabExcludedCandidateInfo(
                        candidate_id=cid,
                        sequence=seq,
                        reason=cand.validation_error or "Candidate validation_status is not 'valid'."
                    )
                )
                continue

            if not seq:
                excluded_candidates_meta.append(
                    ColabExcludedCandidateInfo(
                        candidate_id=cid,
                        sequence="",
                        reason="Candidate sequence is empty."
                    )
                )
                continue

            invalid_chars = sorted(set(seq) - CANONICAL_AMINO_ACIDS)
            if invalid_chars:
                excluded_candidates_meta.append(
                    ColabExcludedCandidateInfo(
                        candidate_id=cid,
                        sequence=seq,
                        reason=f"Candidate sequence contains non-canonical residue symbols: {invalid_chars}."
                    )
                )
                continue

            seq_sha = compute_sequence_sha256(seq)
            unique_sequences[seq_sha] = seq

            exported_candidates_meta.append(
                ColabExportCandidateInfo(
                    candidate_id=cid,
                    sequence=seq,
                    sequence_sha256=seq_sha,
                    sequence_length=len(seq),
                    identical_to_target=cand.identical_to_target,
                    source_models=list(cand.source_models),
                    model_scores=dict(cand.model_scores),
                )
            )

        if not exported_candidates_meta:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Generation run '{generation_id}' contains no valid candidate sequences for export. "
                    f"All {len(gen_resp.candidates)} candidates were excluded."
                )
            )

        # 5. Build bundle manifest
        now_iso = datetime.now(timezone.utc).isoformat()
        batch_id = f"batch-export-{generation_id}"

        manifest_data: Dict[str, Any] = {
            "api_version": "1.0",
            "generation_id": generation_id,
            "batch_id": batch_id,
            "created_at": now_iso,
            "predictor_requested": "esmfold",
            "target_structure_id": gen_resp.structure_id,
            "selected_chain": gen_resp.selected_chain,
            "model_index": gen_resp.model_index,
            "target_sequence": gen_resp.target_sequence,
            "target_sequence_length": gen_resp.target_sequence_length,
            "total_candidates_in_job": len(gen_resp.candidates),
            "exported_candidates_count": len(exported_candidates_meta),
            "excluded_candidates_count": len(excluded_candidates_meta),
            "candidates": [
                {
                    "candidate_id": c.candidate_id,
                    "target_id": gen_resp.structure_id,
                    "sequence": c.sequence,
                    "sequence_sha256": c.sequence_sha256,
                    "sequence_length": c.sequence_length,
                    "identical_to_target": c.identical_to_target,
                    "source_models": c.source_models,
                    "model_scores": c.model_scores,
                    "generation_provenance": [
                        p.model_dump()
                        for cand_rec in gen_resp.candidates
                        if cand_rec.candidate_id == c.candidate_id
                        for p in cand_rec.generation_provenance
                    ],
                    "parameters": {"output_format": "pdb"},
                    "requested_output_format": "pdb",
                }
                for c in exported_candidates_meta
            ],
            "excluded_candidates": [
                c.model_dump() for c in excluded_candidates_meta
            ],
            "unique_sequences": [
                {
                    "sequence_sha256": sha,
                    "sequence": s,
                    "length": len(s),
                }
                for sha, s in unique_sequences.items()
            ],
        }

        # 6. Build target metadata
        target_meta: Dict[str, Any] = {
            "structure_id": gen_resp.structure_id,
            "selected_chain": gen_resp.selected_chain,
            "model_index": gen_resp.model_index,
            "target_sequence": gen_resp.target_sequence,
            "target_sequence_length": gen_resp.target_sequence_length,
            "validation_status": struct_result.validation_status if struct_result else "UNKNOWN",
            "proteinsolver_compatible": struct_result.proteinsolver_compatible if struct_result else None,
            "proteinmpnn_compatible": struct_result.proteinmpnn_compatible if struct_result else None,
            "esmif1_compatible": struct_result.esmif1_compatible if struct_result else None,
            "missing_residues": struct_result.missing_residues if struct_result else [],
            "chain_breaks": struct_result.chain_breaks if struct_result else [],
        }

        # 7. Build README instructions
        readme_text = (
            f"# Proteonova Colab ESMFold Prediction Bundle\n\n"
            f"**Generation ID:** `{generation_id}`  \n"
            f"**Target Structure:** `{gen_resp.structure_id}` (Chain `{gen_resp.selected_chain}`, Model `{gen_resp.model_index}`)  \n"
            f"**Exported Candidates:** {len(exported_candidates_meta)}  \n"
            f"**Created At:** {now_iso}  \n\n"
            f"## Instructions for Google Colab GPU Execution\n\n"
            f"1. Open Google Colab in your browser.\n"
            f"2. Open `notebooks/colab_esmfold_batch.ipynb` from the repository.\n"
            f"3. Select **Runtime -> Change runtime type -> GPU (T4 / V100 / A100)**.\n"
            f"4. Run Cell 1 to verify active GPU hardware.\n"
            f"5. Run Cell 2 to install dependencies (`fair-esm`, `biopython`).\n"
            f"6. Run Cell 3 and upload this export ZIP bundle.\n"
            f"7. Run remaining cells to perform sequential ESMFold structure prediction.\n"
            f"8. Download the resulting `{batch_id}_colab_results.zip`.\n"
            f"9. In Proteonova, import the results archive via POST `/api/generation/{generation_id}/import/colab`.\n"
        )

        # 8. Write ZIP archive
        target_dir = Path(output_dir) if output_dir else (self.exports_dir / generation_id)
        target_dir.mkdir(parents=True, exist_ok=True)
        zip_filename = f"{generation_id}_colab_export.zip"
        zip_path = target_dir / zip_filename

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            # candidates.fasta
            fasta_lines = []
            for c in exported_candidates_meta:
                fasta_lines.append(f">{c.candidate_id}\n{c.sequence}\n")
            zf.writestr("candidates.fasta", "".join(fasta_lines))

            # sequences.fasta (deduplicated sha256 headers for notebook execution)
            seq_fasta_lines = []
            for sha, s in unique_sequences.items():
                seq_fasta_lines.append(f">{sha}\n{s}\n")
            zf.writestr("sequences.fasta", "".join(seq_fasta_lines))

            # manifest.json
            zf.writestr("manifest.json", json.dumps(manifest_data, indent=2))

            # target_metadata.json
            zf.writestr("target_metadata.json", json.dumps(target_meta, indent=2))

            # README.md
            zf.writestr("README.md", readme_text)

        # 9. Persist pending structure predictions if session factory is configured
        if self._session_factory is not None:
            try:
                with session_scope(self._session_factory) as session:
                    cand_repo = CandidateRepository(session)
                    struct_repo = StructurePredictionRepository(session)

                    for c in exported_candidates_meta:
                        cand_model = _resolve_candidate_model(
                            cand_repo=cand_repo,
                            session=session,
                            candidate_id=c.candidate_id,
                            expected_sequence=c.sequence,
                        )
                        pred_id = f"spred_{uuid.uuid4().hex}"[:64]
                        struct_repo.create(
                            prediction_id=pred_id,
                            candidate_id=cand_model.candidate_id,
                            predictor_name="esmfold",
                            predictor_version="esm-2.0.0",
                            checkpoint_version="esmfold_v1",
                            status="pending",
                            prediction_parameters={"output_format": "pdb"},
                            output_structure_path=None,
                            output_structure_format=None,
                            structure_file_sha256=None,
                            mean_plddt=None,
                            confidence_provenance=None,
                            has_pae=False,
                            pae_matrix_path=None,
                            is_mock=False,
                            error_message=None,
                            execution_metadata={
                                "generation_id": generation_id,
                                "batch_id": batch_id,
                                "exported_at": now_iso,
                            },
                            started_at=datetime.now(timezone.utc),
                            completed_at=None,
                        )
            except Exception as exc:
                if zip_path.exists():
                    try:
                        zip_path.unlink()
                    except Exception:
                        pass
                logger.error(
                    "Failed to persist pending structure predictions for export '%s': %s",
                    generation_id,
                    str(exc),
                    exc_info=True,
                )
                if isinstance(exc, (HTTPException, CandidateSequenceCollisionError, CandidateNotFoundError)):
                    raise
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Failed to persist pending structure predictions to durable storage: {str(exc)}",
                )

        self._export_bundles[generation_id] = zip_path

        return ColabExportResponse(
            generation_id=generation_id,
            batch_id=batch_id,
            target_structure_id=gen_resp.structure_id,
            selected_chain=gen_resp.selected_chain,
            model_index=gen_resp.model_index,
            target_sequence_length=gen_resp.target_sequence_length,
            total_candidates_in_job=len(gen_resp.candidates),
            exported_candidates_count=len(exported_candidates_meta),
            excluded_candidates_count=len(excluded_candidates_meta),
            export_zip_filename=zip_filename,
            download_url=f"/api/generation/{generation_id}/export/colab/download",
            exported_candidates=exported_candidates_meta,
            excluded_candidates=excluded_candidates_meta,
            created_at=now_iso,
        )

    def get_export_bundle_path(self, generation_id: str) -> Path:
        """Retrieves path to previously built export ZIP bundle."""
        if generation_id in self._export_bundles:
            path = self._export_bundles[generation_id]
            if path.exists():
                return path

        # Check default location
        candidate_path = self.exports_dir / generation_id / f"{generation_id}_colab_export.zip"
        if candidate_path.exists():
            self._export_bundles[generation_id] = candidate_path
            return candidate_path

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Export bundle for generation '{generation_id}' not found. Call POST export first."
        )

    async def import_colab_results_stream(
        self,
        generation_id: str,
        file: UploadFile,
    ) -> ColabImportResponse:
        """
        Streams uploaded Colab results ZIP in bounded chunks, enforcing size limits,
        and proceeds with structure ingestion.

        Args:
            generation_id: Associated generation job ID.
            file: FastAPI UploadFile representing uploaded ZIP.

        Returns:
            ColabImportResponse with per-candidate import outcomes.
        """
        # Validate generation exists (checks memory and DB persistence)
        self._generation_service.get_generation(generation_id)

        temp_dir = Path(tempfile.mkdtemp(prefix="ipdp2_colab_import_"))
        temp_zip = temp_dir / "uploaded.zip"

        try:
            total_bytes = 0
            with open(temp_zip, "wb") as out_f:
                while True:
                    chunk = await file.read(self.upload_chunk_size)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > self.max_upload_size:
                        raise HTTPException(
                            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                            detail=(
                                f"Uploaded ZIP file exceeds maximum allowed size of "
                                f"{self.max_upload_size} bytes ({self.max_upload_size // (1024 * 1024)} MB)."
                            ),
                        )
                    out_f.write(chunk)

            if total_bytes == 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Uploaded ZIP archive is empty (0 bytes)."
                )

            return self._process_extracted_archive(
                generation_id=generation_id,
                temp_dir=temp_dir,
                temp_zip=temp_zip,
            )
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def import_colab_results(
        self,
        generation_id: str,
        zip_bytes: bytes,
        archive_filename: str = "colab_results.zip",
    ) -> ColabImportResponse:
        """
        Validates and imports predicted 3D structures from a Colab results ZIP bundle.

        Args:
            generation_id: Associated generation job ID.
            zip_bytes: Raw bytes of uploaded results ZIP archive.
            archive_filename: Source archive filename for diagnostic tracking.

        Returns:
            ColabImportResponse with per-candidate import outcomes.
        """
        # Validate generation exists (checks memory and DB persistence)
        self._generation_service.get_generation(generation_id)

        if len(zip_bytes) == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded ZIP archive is empty (0 bytes)."
            )

        if len(zip_bytes) > self.max_upload_size:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=(
                    f"Uploaded ZIP file exceeds maximum allowed size of "
                    f"{self.max_upload_size} bytes ({self.max_upload_size // (1024 * 1024)} MB)."
                ),
            )

        temp_dir = Path(tempfile.mkdtemp(prefix="ipdp2_colab_import_"))
        temp_zip = temp_dir / "uploaded.zip"

        try:
            temp_zip.write_bytes(zip_bytes)
            return self._process_extracted_archive(
                generation_id=generation_id,
                temp_dir=temp_dir,
                temp_zip=temp_zip,
            )
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def _process_extracted_archive(
        self,
        generation_id: str,
        temp_dir: Path,
        temp_zip: Path,
    ) -> ColabImportResponse:
        """
        Internal processing pipeline for extracted Colab results ZIP archives.

        Enforces:
        - Strict pre-extraction ZIP security inspection.
        - Manifest sequence and SHA-256 identity verification against generation candidates.
        - PDB structural parsing, non-emptiness, and CA coordinate resolution.
        - Alternate location deduplication and sequence concordance across all discovered chains.
        - Rejection of ambiguous multi-chain matches.
        - Protection of previously successful predictions against regressions.
        - Confidence extraction (pLDDT) and mock quarantine enforcement.
        - Candidate record provenance preservation (never overwriting target PDB).
        """
        gen_resp = self._generation_service.get_generation(generation_id)
        candidates_by_id: Dict[str, CandidateRecord] = {}
        candidates_by_seq_sha: Dict[str, CandidateRecord] = {}
        for c in gen_resp.candidates:
            candidates_by_id[c.candidate_id] = c
            if c.candidate_id.startswith("cand_") and len(c.candidate_id) > 17:
                candidates_by_id[c.candidate_id[:17]] = c
            if getattr(c, "sequence", None):
                c_seq_sha = compute_sequence_sha256(c.sequence)
                candidates_by_seq_sha[c_seq_sha.lower()] = c

        # 1. Defensive ZIP validation and bounded extraction
        try:
            self.zip_extractor.extract_safe(temp_zip, temp_dir)
        except ZipSecurityViolationError as sec_err:
            logger.warning("Security violation during Colab ZIP extraction: %s", str(sec_err))
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"ZIP security violation: {str(sec_err)}"
            )

        # Early detection of accidental re-upload of export bundle (candidates.fasta present but zero 3D structure models)
        extracted_pdb_cif = list(temp_dir.glob("**/*.pdb")) + list(temp_dir.glob("**/*.cif"))
        has_fasta = bool(list(temp_dir.glob("**/candidates.fasta"))) or bool(list(temp_dir.glob("**/sequences.fasta")))
        if has_fasta and not extracted_pdb_cif:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Uploaded ZIP appears to be an export bundle (containing candidates.fasta and no predicted structures), "
                    "not a prediction results archive. Please run Google Colab ESMFold with the exported bundle and "
                    "upload the resulting predictions ZIP archive."
                ),
            )

        def _is_safe_file_within(candidate_path: Path, root_dir: Path) -> bool:
            try:
                resolved_root = root_dir.resolve()
                resolved_candidate = candidate_path.resolve()
                return candidate_path.is_file() and resolved_candidate.is_relative_to(resolved_root)
            except Exception:
                return False

        def _find_unambiguous_member(member_name: str, context_label: str) -> Optional[Path]:
            if not member_name or member_name in (".", ".."):
                return None
            matches = sorted(
                (p for p in temp_dir.rglob("*") if p.is_file() and p.name == member_name),
                key=lambda p: str(p),
            )
            if len(matches) > 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Ambiguous archive member '{member_name}': found {len(matches)} matching files "
                        f"{context_label}. Archive must contain an unambiguous match for '{member_name}'."
                    ),
                )
            return matches[0] if len(matches) == 1 else None

        # 2. Locate and parse manifest.json
        manifest_path = temp_dir / "manifest.json"
        if not _is_safe_file_within(manifest_path, temp_dir):
            nested_manifest = _find_unambiguous_member("manifest.json", "in archive subdirectories")
            if nested_manifest is not None:
                manifest_path = nested_manifest
            else:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Import archive is missing mandatory 'manifest.json' file."
                )

        try:
            manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as json_err:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Failed to parse manifest.json as valid JSON: {str(json_err)}"
            )

        # 3. Check generation identity (strictly mandatory in manifest; no batch_id fallback)
        manifest_gen_id = manifest_data.get("generation_id")
        if not manifest_gen_id or not isinstance(manifest_gen_id, str) or not manifest_gen_id.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="manifest.json is missing mandatory 'generation_id' field.",
            )

        if manifest_gen_id.strip() != generation_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Manifest generation_id '{manifest_gen_id}' does not match "
                    f"target generation_id '{generation_id}'."
                ),
            )

        manifest_batch_id = manifest_data.get("batch_id")
        expected_batch_id = f"batch-export-{generation_id}"
        batch_id = str(manifest_batch_id).strip() if manifest_batch_id else expected_batch_id
        manifest_candidates = manifest_data.get("candidates")
        if not isinstance(manifest_candidates, list):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="manifest.json must contain a 'candidates' list."
            )

        base_dir = manifest_path.parent
        managed_dest_dir = self.predicted_structures_dir / generation_id

        items_results: List[ColabImportItemResult] = []
        candidate_updates: List[Tuple[CandidateRecord, str, Optional[str], Optional[float], bool, bool]] = []
        db_operations: List[Dict[str, Any]] = []
        pending_file_writes: List[Tuple[str, bytes]] = []
        written_files: List[Path] = []
        imported_count = 0
        failed_count = 0

        # 4. Process each candidate entry
        for entry in manifest_candidates:
            cid = str(entry.get("candidate_id") or "").strip()
            entry_seq_sha = str(entry.get("sequence_sha256") or "").strip().lower()

            target_candidate = None
            if cid in candidates_by_id:
                target_candidate = candidates_by_id[cid]
            elif entry_seq_sha and entry_seq_sha in candidates_by_seq_sha:
                target_candidate = candidates_by_seq_sha[entry_seq_sha]
            else:
                for cand_key, c_obj in candidates_by_id.items():
                    if cid and (cand_key.startswith(cid) or cid.startswith(cand_key)):
                        target_candidate = c_obj
                        break

            # Unknown candidate check
            if target_candidate is None:
                failed_count += 1
                items_results.append(
                    ColabImportItemResult(
                        candidate_id=cid or "unknown",
                        status="failed",
                        sequence_concordance=False,
                        error_message=f"Candidate ID '{cid}' is unknown or does not belong to generation '{generation_id}'."
                    )
                )
                continue

            canonical_cid = target_candidate.candidate_id
            expected_seq = target_candidate.sequence
            struct_file_rel = entry.get("structure_file") or f"{cid}.pdb"

            # Check if this candidate already has a truly valid, readable, intact completed prediction to protect from regressions
            was_already_completed = self._is_valid_existing_prediction(
                candidate_id=canonical_cid,
                generation_id=generation_id,
                expected_sequence=expected_seq,
                target_candidate=target_candidate,
            )

            def mark_failure(err_msg: str, chain: Optional[str] = None, is_mock_val: bool = False) -> None:
                nonlocal failed_count
                failed_count += 1
                items_results.append(
                    ColabImportItemResult(
                        candidate_id=canonical_cid,
                        status="failed",
                        structure_file=struct_file_rel,
                        chain_id=chain,
                        sequence_concordance=False,
                        error_message=err_msg,
                    )
                )
                candidate_updates.append((target_candidate, "failed", None, None, is_mock_val, was_already_completed))
                db_operations.append({
                    "candidate_id": canonical_cid,
                    "expected_sequence": expected_seq,
                    "status": "failed",
                    "error_message": err_msg,
                    "is_mock": is_mock_val,
                    "target_candidate": target_candidate,
                    "item_result": items_results[-1],
                    "execution_metadata": {
                        "generation_id": generation_id,
                        "batch_id": batch_id,
                        "structure_file": struct_file_rel,
                        "chain_id": chain,
                    },
                })

            # Mandatory manifest sequence verification
            manifest_seq = entry.get("sequence")
            if not manifest_seq or not isinstance(manifest_seq, str) or not manifest_seq.strip():
                mark_failure(
                    f"Manifest entry for candidate '{cid}' is missing mandatory 'sequence' field."
                )
                continue

            norm_manifest_seq = manifest_seq.strip().upper()
            invalid_chars = sorted(set(norm_manifest_seq) - CANONICAL_AMINO_ACIDS)
            if invalid_chars:
                mark_failure(
                    f"Manifest sequence for candidate '{cid}' contains non-canonical amino acids: {invalid_chars}."
                )
                continue

            if norm_manifest_seq != expected_seq:
                mark_failure(
                    f"Manifest sequence tampering detected for '{cid}': manifest sequence does not match generation candidate sequence."
                )
                continue

            # Mandatory manifest SHA-256 verification
            manifest_hash = entry.get("sequence_sha256")
            if not manifest_hash or not isinstance(manifest_hash, str) or not manifest_hash.strip():
                mark_failure(
                    f"Manifest entry for candidate '{cid}' is missing mandatory 'sequence_sha256' field."
                )
                continue

            expected_hash = compute_sequence_sha256(expected_seq)
            if str(manifest_hash).strip().lower() != expected_hash.lower():
                mark_failure(
                    f"Manifest sequence SHA-256 mismatch for '{cid}': got '{manifest_hash}', expected '{expected_hash}'."
                )
                continue

            # Locate structure file: search exact relative paths first, then unambiguous recursive fallback
            rel_candidate = Path(str(struct_file_rel).replace("\\", "/"))
            struct_path: Optional[Path] = None
            if not rel_candidate.is_absolute():
                base_candidate = base_dir / rel_candidate
                root_candidate = temp_dir / rel_candidate
                if _is_safe_file_within(base_candidate, temp_dir):
                    struct_path = base_candidate
                elif _is_safe_file_within(root_candidate, temp_dir):
                    struct_path = root_candidate

            if struct_path is None:
                struct_path = _find_unambiguous_member(rel_candidate.name, "in archive")
                if struct_path is None:
                    struct_path = _find_unambiguous_member(f"{canonical_cid[:17]}.pdb", "in archive")

            if struct_path is None or not struct_path.is_file():
                mark_failure(f"Predicted structure file '{struct_file_rel}' not found in archive.")
                continue

            # Empty file check
            struct_bytes = struct_path.read_bytes()
            if len(struct_bytes) == 0:
                mark_failure(f"Predicted structure file '{struct_file_rel}' is empty (0 bytes).")
                continue

            # Mock quarantine check
            struct_text = struct_bytes.decode("utf-8", errors="ignore")
            is_mock_flag = bool(entry.get("is_mock", False) or PDB_MOCK_MARKER in struct_text)
            if is_mock_flag and not self.allow_mock:
                mark_failure("Mock structure rejected by scientific mock quarantine policy.", is_mock_val=is_mock_flag)
                continue

            conf = entry.get("confidence") or {}
            declared_scale = conf.get("plddt_scale")

            # Parse PDB: evaluate all chains without assuming single-chain A, rejecting ambiguous matches
            parse_ok, chain_id, plddt_val, err_msg = self._parse_and_validate_structure_chains(
                struct_text=struct_text,
                expected_sequence=expected_seq,
                declared_scale=declared_scale,
                provenance_metadata=conf,
            )

            if not parse_ok:
                mark_failure(err_msg or "PDB structural validation failed.", chain=chain_id, is_mock_val=is_mock_flag)
                continue

            # Stage structure bytes for persistence after all archive members resolve unambiguously
            pending_file_writes.append((canonical_cid, struct_bytes))
            rel_path = f"{generation_id}/{canonical_cid}.pdb"
            file_sha256 = hashlib.sha256(struct_bytes).hexdigest()

            # Verify manifest PDB SHA-256 matches packaged PDB bytes if declared
            manifest_pdb_sha = conf.get("pdb_sha256")
            if manifest_pdb_sha:
                if manifest_pdb_sha.lower() != file_sha256.lower():
                    mark_failure(f"PDB file SHA-256 mismatch against manifest confidence metadata (expected {manifest_pdb_sha}, calculated {file_sha256}).")
                    continue

            imported_count += 1
            items_results.append(
                ColabImportItemResult(
                    candidate_id=cid,
                    status="imported",
                    chain_id=chain_id,
                    sequence_concordance=True,
                    mean_plddt=plddt_val,
                    structure_file=struct_file_rel,
                    predicted_structure_path=rel_path,
                )
            )
            # Confidence provenance validation:
            # External Colab results cannot claim adapter_verified.
            # Preserve user_declared, fallback to user_declared if omitted.
            raw_prov = conf.get("confidence_provenance")
            if raw_prov is None:
                prov_val = "user_declared"
            elif raw_prov in ("user_declared", "unverified"):
                prov_val = raw_prov
            else:
                mark_failure(f"Unsupported confidence provenance '{raw_prov}' for external Colab prediction.")
                continue

            # Validate scale metadata contract
            meta_ok, meta_err = validate_scale_metadata(conf)
            if not meta_ok:
                mark_failure(f"Invalid scale provenance metadata: {meta_err}")
                continue

            # Manifest pLDDT scale declaration check
            plddt_scale = conf.get("plddt_scale")
            if plddt_scale is not None:
                if plddt_scale in ("fractional_0_1", "fractional"):
                    mark_failure(f"Fractional pLDDT scale declared ('{plddt_scale}'); canonical [0.0, 100.0] scale is required.")
                    continue
                if plddt_scale not in ("canonical_0_100", "canonical"):
                    mark_failure(f"Unsupported pLDDT scale declaration '{plddt_scale}'. Expected 'canonical_0_100'.")
                    continue

            # Manifest pLDDT consistency and range validation
            manifest_mean = conf.get("mean_plddt")
            if manifest_mean is not None:
                if not isinstance(manifest_mean, (int, float)) or not math.isfinite(manifest_mean) or manifest_mean < 0.0 or manifest_mean > 100.0:
                    mark_failure(f"Invalid or out-of-range manifest mean_plddt ({manifest_mean}); canonical [0.0, 100.0] scale required.")
                    continue
                # Conflict check: fractional manifest vs canonical PDB
                if manifest_mean <= 1.0 and plddt_val > 1.0:
                    mark_failure(f"Manifest mean_plddt ({manifest_mean}) indicates fractional scale while PDB B-factors are canonical.")
                    continue
                if manifest_mean > 1.0 and plddt_val <= 1.0 and plddt_scale not in ("canonical_0_100", "canonical"):
                    mark_failure("Conflicting scale between manifest mean_plddt and PDB.")
                    continue

            manifest_plddts = conf.get("plddt_values")
            if manifest_plddts is not None:
                if not isinstance(manifest_plddts, list) or len(manifest_plddts) != len(expected_seq):
                    mark_failure(f"Manifest plddt_values length mismatch with sequence length {len(expected_seq)}.")
                    continue
                if any(not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0.0 or v > 100.0 for v in manifest_plddts):
                    mark_failure("Manifest plddt_values contains invalid, negative, or out-of-range values.")
                    continue
                if plddt_val > 1.0 and all(v <= 1.0 for v in manifest_plddts):
                    mark_failure("Manifest plddt_values are fractional while PDB B-factors are canonical.")
                    continue

            candidate_updates.append((target_candidate, "completed", rel_path, plddt_val, is_mock_flag, was_already_completed))
            db_operations.append({
                "candidate_id": cid,
                "expected_sequence": expected_seq,
                "status": "completed",
                "output_structure_path": rel_path,
                "structure_file_sha256": file_sha256,
                "mean_plddt": plddt_val,
                "confidence_provenance": prov_val,
                "is_mock": is_mock_flag,
                "target_candidate": target_candidate,
                "item_result": items_results[-1],
                "execution_metadata": {
                    "generation_id": generation_id,
                    "batch_id": batch_id,
                    "chain_id": chain_id,
                    "structure_file": struct_file_rel,
                    "format_validation": {
                        "status": "passed",
                        "pdb_syntax": "passed",
                        "coordinates_finite": True,
                        "chain_validated": chain_id,
                        "sequence_correspondence": "exact",
                        "ca_coverage_validated": True,
                        "plddt_scale": "canonical_0_100",
                    },
                },
            })

        # Write staged structure artifacts only after all entries resolved without archive-level HTTP errors
        if pending_file_writes:
            managed_dest_dir.mkdir(parents=True, exist_ok=True)
            for canonical_cid, struct_bytes in pending_file_writes:
                dest_pdb_path = managed_dest_dir / f"{canonical_cid}.pdb"
                dest_pdb_path.write_bytes(struct_bytes)
                written_files.append(dest_pdb_path)
                if len(canonical_cid) > 17:
                    short_dest = managed_dest_dir / f"{canonical_cid[:17]}.pdb"
                    if not short_dest.exists():
                        try:
                            short_dest.write_bytes(struct_bytes)
                            written_files.append(short_dest)
                        except Exception:
                            pass

        # 5. Database persistence of prediction outcomes
        now_utc = datetime.now(timezone.utc)
        now_iso = now_utc.isoformat()

        if self._session_factory is not None:
            try:
                with session_scope(self._session_factory) as session:
                    cand_repo = CandidateRepository(session)
                    struct_repo = StructurePredictionRepository(session)

                    for op in db_operations:
                        cand_model = _resolve_candidate_model(
                            cand_repo=cand_repo,
                            session=session,
                            candidate_id=op["candidate_id"],
                            expected_sequence=op["expected_sequence"],
                        )
                        # Check existing prediction for this candidate and generation (idempotent retry)
                        history = struct_repo.list_history(cand_model.candidate_id, "esmfold")
                        pending_records = [r for r in history if r.status in ("pending", "running")]
                        pending_rec = pending_records[0] if pending_records else None
                        target_rec = pending_rec
                        if op["status"] == "completed" and op.get("structure_file_sha256"):
                            identical_records = [
                                r for r in history
                                if r.status == "completed"
                                and r.structure_file_sha256 == op["structure_file_sha256"]
                                and (isinstance(r.execution_metadata, dict) and r.execution_metadata.get("generation_id") == generation_id)
                            ]
                            if identical_records:
                                target_rec = identical_records[0]

                        op_metadata = dict(op["execution_metadata"])
                        op_metadata["imported_at"] = now_iso

                        if op["status"] == "completed":
                            if target_rec is not None:
                                actual_pred_id = target_rec.prediction_id
                                struct_repo.update_completed(
                                    prediction_id=actual_pred_id,
                                    output_structure_path=op["output_structure_path"],
                                    output_structure_format="pdb",
                                    structure_file_sha256=op["structure_file_sha256"],
                                    mean_plddt=op["mean_plddt"],
                                    confidence_provenance=op.get("confidence_provenance", "user_declared"),
                                    has_pae=False,
                                    pae_matrix_path=None,
                                    is_mock=op["is_mock"],
                                    execution_metadata=op_metadata,
                                    completed_at=now_utc,
                                )
                            else:
                                actual_pred_id = f"spred_{uuid.uuid4().hex}"[:64]
                                struct_repo.create(
                                    prediction_id=actual_pred_id,
                                    candidate_id=cand_model.candidate_id,
                                    predictor_name="esmfold",
                                    predictor_version="esm-2.0.0",
                                    checkpoint_version="esmfold_v1",
                                    status="completed",
                                    prediction_parameters={"output_format": "pdb"},
                                    output_structure_path=op["output_structure_path"],
                                    output_structure_format="pdb",
                                    structure_file_sha256=op["structure_file_sha256"],
                                    mean_plddt=op["mean_plddt"],
                                    confidence_provenance=op.get("confidence_provenance", "user_declared"),
                                    has_pae=False,
                                    pae_matrix_path=None,
                                    is_mock=op["is_mock"],
                                    error_message=None,
                                    execution_metadata=op_metadata,
                                    started_at=now_utc,
                                    completed_at=now_utc,
                                )
                            op["actual_pred_id"] = actual_pred_id
                        elif op["status"] == "failed":
                            if target_rec is not None:
                                actual_pred_id = target_rec.prediction_id
                                struct_repo.update_failed(
                                    prediction_id=actual_pred_id,
                                    error_message=op["error_message"],
                                    is_mock=op["is_mock"],
                                    execution_metadata=op_metadata,
                                    completed_at=now_utc,
                                )
                            else:
                                actual_pred_id = f"spred_{uuid.uuid4().hex}"[:64]
                                struct_repo.create(
                                    prediction_id=actual_pred_id,
                                    candidate_id=cand_model.candidate_id,
                                    predictor_name="esmfold",
                                    predictor_version="esm-2.0.0",
                                    checkpoint_version="esmfold_v1",
                                    status="failed",
                                    prediction_parameters={"output_format": "pdb"},
                                    output_structure_path=None,
                                    output_structure_format=None,
                                    structure_file_sha256=None,
                                    mean_plddt=None,
                                    confidence_provenance=None,
                                    has_pae=False,
                                    pae_matrix_path=None,
                                    is_mock=op["is_mock"],
                                    error_message=op["error_message"],
                                    execution_metadata=op_metadata,
                                    started_at=now_utc,
                                    completed_at=now_utc,
                                )
                            op["actual_pred_id"] = actual_pred_id
            except Exception as exc:
                logger.error(
                    "Failed to persist structure predictions for generation '%s': %s",
                    generation_id,
                    str(exc),
                    exc_info=True,
                )
                if isinstance(exc, (HTTPException, CandidateSequenceCollisionError, CandidateNotFoundError)):
                    raise
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail=f"Failed to persist structure predictions to durable storage: {str(exc)}",
                )

        # 6. Update in-memory candidate records ONLY AFTER successful database commit
        for target_candidate, st, pred_path, plddt_val, is_mock_flag, was_already_completed in candidate_updates:
            if st == "completed":
                target_candidate.structure_prediction_status = "completed"
                target_candidate.predicted_structure_path = pred_path
                target_candidate.structural_metrics.mean_plddt = plddt_val
                target_candidate.structural_metrics.is_mock = is_mock_flag
            elif st == "failed":
                if not was_already_completed:
                    target_candidate.structure_prediction_status = "failed"

        for op in db_operations:
            actual_pred_id = op.get("actual_pred_id")
            target_cand = op.get("target_candidate")
            item_res = op.get("item_result")
            if item_res and actual_pred_id:
                item_res.prediction_id = actual_pred_id
            if target_cand and actual_pred_id:
                target_cand.prediction_id = actual_pred_id

        # 5B. If any structures were successfully imported, copy the outer archive and anchor provenance record
        if imported_count > 0:
            try:
                gen_exports_dir = self.exports_dir / generation_id
                gen_exports_dir.mkdir(parents=True, exist_ok=True)
                canonical_zip_path = gen_exports_dir / f"batch-export-{generation_id}_colab_results.zip"
                shutil.copy2(temp_zip, canonical_zip_path)

                archive_bytes = temp_zip.read_bytes()
                arch_sha = hashlib.sha256(archive_bytes).hexdigest()
                manifest_bytes = manifest_path.read_bytes()
                m_sha = hashlib.sha256(manifest_bytes).hexdigest()

                from backend.services.structural_provenance_verifier import structural_provenance_verifier
                if self._session_factory:
                    with session_scope(self._session_factory) as session:
                        structural_provenance_verifier.persist_archive_record(
                            session=session,
                            generation_id=generation_id,
                            canonical_archive_path=str(canonical_zip_path),
                            archive_sha256=arch_sha,
                            manifest_sha256=m_sha,
                            archive_size_bytes=len(archive_bytes),
                            candidate_count=len(manifest_candidates),
                        )
            except Exception as anchor_err:
                logger.warning("Failed to anchor structural batch archive for '%s': %s", generation_id, anchor_err)

        # Determine overall import batch status
        if failed_count == 0:
            batch_status = "completed"
        elif imported_count > 0:
            batch_status = "partially_completed"
        else:
            batch_status = "failed"

        response = ColabImportResponse(
            generation_id=generation_id,
            batch_id=batch_id,
            status=batch_status,
            total_candidates_in_archive=len(manifest_candidates),
            imported_count=imported_count,
            failed_count=failed_count,
            skipped_count=0,
            items=items_results,
            timestamp=now_iso,
        )

        self._import_results[generation_id] = response
        return response

    def get_import_status(self, generation_id: str) -> ColabPredictionStatusResponse:
        """Retrieves prediction status for all candidates in a generation job."""
        gen_resp = self._generation_service.get_generation(generation_id)

        # Reconstruct candidate status from persistence if missing in memory
        if self._session_factory is not None:
            try:
                with session_scope(self._session_factory) as session:
                    cand_repo = CandidateRepository(session)
                    struct_repo = StructurePredictionRepository(session)
                    for c in gen_resp.candidates:
                        if c.structure_prediction_status in (None, "not_submitted"):
                            try:
                                cand_model = _resolve_candidate_model(
                                    cand_repo=cand_repo,
                                    session=session,
                                    candidate_id=c.candidate_id,
                                    expected_sequence=c.sequence,
                                )
                                history = struct_repo.list_history(cand_model.candidate_id, "esmfold")
                                # Scoped matching: only match prediction belonging specifically to this generation
                                gen_preds = [
                                    r for r in history
                                    if (isinstance(r.execution_metadata, dict) and r.execution_metadata.get("generation_id") == generation_id)
                                ]
                                if gen_preds:
                                    gen_pred = gen_preds[0]
                                    c.structure_prediction_status = gen_pred.status
                                    c.prediction_id = gen_pred.prediction_id
                                    if gen_pred.status == "completed":
                                        c.predicted_structure_path = gen_pred.output_structure_path
                                        c.structural_metrics.mean_plddt = gen_pred.mean_plddt
                                        c.structural_metrics.is_mock = gen_pred.is_mock
                                    elif gen_pred.status == "failed":
                                        c.predicted_structure_path = None
                                        c.structural_metrics.is_mock = gen_pred.is_mock
                            except Exception:
                                pass
            except Exception:
                pass

        total = len(gen_resp.candidates)
        completed = sum(1 for c in gen_resp.candidates if c.structure_prediction_status == "completed")
        failed = sum(1 for c in gen_resp.candidates if c.structure_prediction_status == "failed")

        if completed == total and total > 0:
            status_summary = "fully_imported"
        elif completed > 0 or failed > 0:
            status_summary = "partially_imported"
        else:
            status_summary = "not_imported"

        cand_status_map = {c.candidate_id: c.structure_prediction_status for c in gen_resp.candidates}

        return ColabPredictionStatusResponse(
            generation_id=generation_id,
            total_candidates=total,
            structures_predicted=completed,
            structures_failed=failed,
            status=status_summary,
            candidates_status=cand_status_map,
        )

    def _is_valid_existing_prediction(
        self,
        candidate_id: str,
        generation_id: str,
        expected_sequence: str,
        target_candidate: CandidateRecord,
    ) -> bool:
        """
        Validates whether an existing candidate prediction is intact, readable, and structurally valid.

        Enforces:
        - Candidate status must be 'completed'.
        - File must exist on disk and be non-empty.
        - PDB must be parseable with single model and valid C-alpha coordinates.
        - Reconstructed coordinate sequence must match expected candidate sequence.
        - All coordinates and pLDDT scores must be finite and within range.
        - Mock structures must comply with allow_mock policy.
        """
        if target_candidate.structure_prediction_status != "completed":
            return False

        candidate_dest_file = self.predicted_structures_dir / generation_id / f"{candidate_id}.pdb"
        pred_path = Path(target_candidate.predicted_structure_path) if target_candidate.predicted_structure_path else None

        active_path: Optional[Path] = None
        if candidate_dest_file.exists() and candidate_dest_file.is_file():
            active_path = candidate_dest_file
        elif pred_path:
            pred_resolved = pred_path if pred_path.is_absolute() else (self.predicted_structures_dir / pred_path)
            if pred_resolved.exists() and pred_resolved.is_file():
                active_path = pred_resolved

        if not active_path:
            return False

        try:
            content_bytes = active_path.read_bytes()
        except Exception:
            return False

        if len(content_bytes) == 0:
            return False

        struct_text = content_bytes.decode("utf-8", errors="ignore")
        if PDB_MOCK_MARKER in struct_text and not self.allow_mock:
            return False

        parse_ok, _chain_id, _plddt, _err = self._parse_and_validate_structure_chains(
            struct_text=struct_text,
            expected_sequence=expected_sequence,
        )
        return parse_ok

    def _parse_and_validate_structure_chains(
        self,
        struct_text: str,
        expected_sequence: str,
        declared_scale: Optional[str] = None,
        provenance_metadata: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bool, Optional[str], float, Optional[str]]:
        """
        Parses PDB text, inspecting all chains without assuming single-chain 'A'.

        Validates:
        - Detects MODEL/ENDMDL boundaries. Rejects ambiguous multi-model PDBs.
        - Resolves CA coordinates for each residue position within a chain.
        - Rejects conflicting residue identities at the same residue position.
        - Deterministically selects alternate location conformers:
          1. Prefer blank / shared alternate location (altLoc in ('', ' ')).
          2. Otherwise select the conformer with highest occupancy.
          3. Deterministic tie-breaker: alphabetical order by altLoc.
        - Finiteness of CA coordinates (no NaN, non-infinite).
        - Valid B-factor (pLDDT in [0.0, 100.0]).
        - Identifies chain matching expected candidate sequence exactly.
        - Rejects ambiguous multi-chain matches where multiple chains match.

        Returns:
            Tuple of (is_valid: bool, matched_chain: Optional[str], mean_plddt: float, error_message: Optional[str]).
        """
        pdb_lines = struct_text.splitlines()

        # 1. Strict model boundary state machine
        # States: "NO_MODEL", "IN_MODEL", "MODEL_CLOSED"
        state = "NO_MODEL"
        model_open_line: Optional[int] = None
        endmdl_line: Optional[int] = None
        atom_lines_before_model: List[int] = []
        atom_lines: List[Tuple[int, str]] = []

        for line_idx, line in enumerate(pdb_lines, start=1):
            is_atom = line.startswith("ATOM  ") or line.startswith("ATOM ")

            # Syntax validation: check for MODEL record candidates
            if line.startswith("MODELS") or line.startswith("MODELING"):
                # Ordinary header, title, or remark record containing 'MODEL' as a word; not a MODEL record
                pass
            elif (
                line.strip() == "MODEL"
                or line.startswith("MODEL ")
                or line.startswith("MODEL\t")
                or (line.startswith("MODEL") and len(line) >= 5 and line[4] == "L")
            ):
                # This line is a MODEL record candidate
                if state == "IN_MODEL":
                    # Case G: Nested MODEL
                    return (
                        False,
                        None,
                        0.0,
                        f"Malformed PDB model boundaries: nested MODEL record encountered at line {line_idx} "
                        f"while MODEL opened at line {model_open_line} is still open."
                    )
                elif state == "MODEL_CLOSED":
                    # Case G: Repeated MODEL / multiple MODEL blocks
                    return (
                        False,
                        None,
                        0.0,
                        f"Ambiguous multi-model PDB structure: repeated MODEL record encountered at line {line_idx}. "
                        f"Colab ESMFold structure import requires single-model PDBs."
                    )
                elif state == "NO_MODEL":
                    if atom_lines_before_model:
                        # Case C: ATOM before MODEL
                        return (
                            False,
                            None,
                            0.0,
                            f"Malformed PDB model boundaries: ATOM record at line {atom_lines_before_model[0]} "
                            f"precedes explicit MODEL record at line {line_idx}. Atoms outside explicit models are not permitted."
                        )

                    # Strict fixed-column PDB MODEL validation (PDB v3.30 specification)
                    # Columns 1-6: Exactly 'MODEL '
                    # Columns 7-10: Exactly '    ' (four blank spaces)
                    # Columns 11-14: Right-justified integer serial field
                    # Columns 15 onward: Whitespace only
                    if line.strip() == "MODEL":
                        return (
                            False,
                            None,
                            0.0,
                            f"Malformed PDB MODEL record at line {line_idx}: missing model serial number (bare MODEL record).",
                        )
                    if "\t" in line and (line.startswith("MODEL\t") or (line.startswith("MODEL") and "\t" in line[:14])):
                        return (
                            False,
                            None,
                            0.0,
                            f"Malformed PDB MODEL record at line {line_idx}: tabs are not permitted in PDB record format.",
                        )
                    if not line.startswith("MODEL "):
                        return (
                            False,
                            None,
                            0.0,
                            f"Malformed PDB MODEL record at line {line_idx}: missing required space between MODEL and serial number.",
                        )
                    if len(line) < 14:
                        early_content = line[6:].strip()
                        if early_content:
                            return (
                                False,
                                None,
                                0.0,
                                f"Malformed PDB MODEL record at line {line_idx}: model serial '{early_content}' placed too early; serial must be in columns 11-14.",
                            )
                        return (
                            False,
                            None,
                            0.0,
                            f"Malformed PDB MODEL record at line {line_idx}: missing model serial number.",
                        )

                    # Line length is at least 14 columns
                    if line[:6] != "MODEL ":
                        return (
                            False,
                            None,
                            0.0,
                            f"Malformed PDB MODEL record at line {line_idx}: columns 1-6 must be exactly 'MODEL '.",
                        )
                    if line[6:10] != "    ":
                        misplaced = line[6:10].strip()
                        return (
                            False,
                            None,
                            0.0,
                            f"Malformed PDB MODEL record at line {line_idx}: columns 7-10 must be blank spaces; found '{misplaced}'.",
                        )

                    serial_raw = line[10:14]
                    serial_field = serial_raw.strip()
                    if not serial_field:
                        return (
                            False,
                            None,
                            0.0,
                            f"Malformed PDB MODEL record at line {line_idx}: columns 11-14 missing model serial number.",
                        )

                    # Enforce exact right-alignment and canonical representation: '   1'
                    if serial_raw == "1   ":
                        return (
                            False,
                            None,
                            0.0,
                            f"Malformed PDB MODEL record at line {line_idx}: columns 11-14 model serial '1   ' is left-aligned; expected right-aligned '   1'.",
                        )
                    if serial_field == "1" and serial_raw != "   1":
                        return (
                            False,
                            None,
                            0.0,
                            f"Malformed PDB MODEL record at line {line_idx}: columns 11-14 model serial '{serial_raw}' is incorrectly positioned; expected right-aligned '   1'.",
                        )
                    if "+" in serial_raw:
                        return (
                            False,
                            None,
                            0.0,
                            f"Malformed PDB MODEL record at line {line_idx}: columns 11-14 model serial '{serial_raw}' is signed; signed representation is not permitted; expected '   1'.",
                        )
                    if "001" in serial_raw or (serial_field.isdigit() and serial_field.startswith("0") and serial_field != "0"):
                        return (
                            False,
                            None,
                            0.0,
                            f"Malformed PDB MODEL record at line {line_idx}: columns 11-14 model serial '{serial_raw}' is an invalid zero-padded representation; expected '   1'.",
                        )

                    try:
                        model_serial = int(serial_raw)
                    except ValueError:
                        return (
                            False,
                            None,
                            0.0,
                            f"Malformed PDB MODEL record at line {line_idx}: columns 11-14 model serial '{serial_field}' is non-numeric.",
                        )

                    # Single-structure ESMFold import policy: strictly require model serial 1
                    if model_serial != 1 or serial_raw != "   1":
                        return (
                            False,
                            None,
                            0.0,
                            f"Invalid PDB MODEL record at line {line_idx}: expected model serial 1 for single-structure import, but got {model_serial}.",
                        )

                    # Columns 15 onward: must be whitespace only
                    trailing = line[14:].strip()
                    if trailing:
                        return (
                            False,
                            None,
                            0.0,
                            f"Malformed PDB MODEL record at line {line_idx}: unexpected trailing characters '{trailing}' after column 14.",
                        )

                    state = "IN_MODEL"
                    model_open_line = line_idx

            # Syntax validation: check for ENDMDL record candidates
            elif line.startswith("ENDMDL"):
                trailing = line[6:].strip()
                if trailing:
                    return (
                        False,
                        None,
                        0.0,
                        f"Malformed PDB ENDMDL record name at line {line_idx}: unexpected trailing characters '{trailing}' in record name field."
                    )
                if state == "NO_MODEL":
                    # Case E: ENDMDL without MODEL
                    return (
                        False,
                        None,
                        0.0,
                        f"Malformed PDB model boundaries: ENDMDL record encountered at line {line_idx} "
                        f"without preceding MODEL record."
                    )
                elif state == "IN_MODEL":
                    state = "MODEL_CLOSED"
                    endmdl_line = line_idx
                elif state == "MODEL_CLOSED":
                    # Case E: ENDMDL when no MODEL is open (duplicate ENDMDL)
                    return (
                        False,
                        None,
                        0.0,
                        f"Malformed PDB model boundaries: unexpected ENDMDL record at line {line_idx} "
                        f"when no MODEL block is currently open."
                    )
            elif is_atom:
                if state == "NO_MODEL":
                    atom_lines_before_model.append(line_idx)
                    atom_lines.append((line_idx, line))
                elif state == "IN_MODEL":
                    atom_lines.append((line_idx, line))
                elif state == "MODEL_CLOSED":
                    # Case F: ATOM after ENDMDL
                    return (
                        False,
                        None,
                        0.0,
                        f"Malformed PDB model boundaries: ATOM record encountered at line {line_idx} "
                        f"after explicit MODEL was closed by ENDMDL at line {endmdl_line}."
                    )

        # End-of-file boundary checks
        if state == "IN_MODEL":
            # Case D: MODEL without ENDMDL
            return (
                False,
                None,
                0.0,
                f"Malformed PDB model boundaries: explicit MODEL record opened at line {model_open_line} "
                f"was not terminated by an ENDMDL record before end of file."
            )

        if state == "MODEL_CLOSED" and not atom_lines:
            # Case H: Empty explicit model
            return (
                False,
                None,
                0.0,
                f"Invalid PDB structure: explicit MODEL opened at line {model_open_line} "
                f"and closed at line {endmdl_line} contains zero ATOM records."
            )

        if not atom_lines:
            return False, None, 0.0, "Structure contains zero resolved C-alpha atom records."

        active_atom_lines = atom_lines

        # 2. Parse ATOM lines and group CA records by chain and residue key (res_seq, icode)
        chain_order: List[str] = []
        ordered_res_keys: Dict[str, List[Tuple[str, str]]] = {}
        chain_ca_conformer_map: Dict[str, Dict[Tuple[str, str], List[Dict[str, Any]]]] = {}

        for line_idx, line in active_atom_lines:
            stripped = line.rstrip("\r\n")
            if len(stripped) < 54:
                return False, None, 0.0, f"Malformed ATOM record at line {line_idx}."

            atom_name = stripped[12:16].strip()
            if atom_name == "CA":
                chain_id = stripped[21].strip() or "A"
                res_name = stripped[17:20].strip()
                res_char = THREE_TO_ONE.get(res_name)

                if not res_char:
                    return False, chain_id, 0.0, f"Non-standard amino acid '{res_name}' at line {line_idx}."

                # Parse coordinates
                try:
                    x = float(stripped[30:38].strip())
                    y = float(stripped[38:46].strip())
                    z = float(stripped[46:54].strip())
                except ValueError:
                    return False, chain_id, 0.0, f"Malformed coordinates at line {line_idx}."

                if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
                    return False, chain_id, 0.0, f"Non-finite coordinates encountered at line {line_idx}."

                # Alternate location indicator (col 17, 0-indexed 16)
                alt_loc = stripped[16].strip() if len(stripped) > 16 else ""

                # Occupancy (cols 55-60)
                occupancy = 1.0
                if len(stripped) >= 60:
                    try:
                        occupancy = float(stripped[54:60].strip())
                    except ValueError:
                        occupancy = 1.0

                if not math.isfinite(occupancy) or occupancy < 0.0:
                    occupancy = 0.0

                # pLDDT (cols 61-66)
                if len(stripped) < 66:
                    return False, chain_id, 0.0, f"Malformed ATOM record with length < 66 chars at line {line_idx}."
                try:
                    b_factor = float(stripped[60:66].strip())
                except ValueError:
                    return False, chain_id, 0.0, f"Non-numeric pLDDT score '{stripped[60:66]}' at line {line_idx}."

                if not math.isfinite(b_factor):
                    return False, chain_id, 0.0, f"Non-finite pLDDT score at line {line_idx}."

                if b_factor < 0.0 or b_factor > 100.0:
                    return False, chain_id, 0.0, f"Invalid pLDDT score {b_factor} outside canonical [0.0, 100.0] range at line {line_idx}."

                res_seq = stripped[22:26].strip()
                icode = stripped[26].strip() if len(stripped) > 26 else ""
                res_key = (res_seq, icode)

                if chain_id not in chain_ca_conformer_map:
                    chain_order.append(chain_id)
                    ordered_res_keys[chain_id] = []
                    chain_ca_conformer_map[chain_id] = {}

                if res_key not in chain_ca_conformer_map[chain_id]:
                    ordered_res_keys[chain_id].append(res_key)
                    chain_ca_conformer_map[chain_id][res_key] = []

                chain_ca_conformer_map[chain_id][res_key].append({
                    "res_name": res_name,
                    "res_char": res_char,
                    "alt_loc": alt_loc,
                    "occupancy": occupancy,
                    "plddt": b_factor,
                    "line_idx": line_idx,
                })

        if not chain_ca_conformer_map:
            return False, None, 0.0, "Structure contains zero resolved C-alpha atom records."

        # 3. Resolve residues and conformers per chain
        chain_sequences: Dict[str, str] = {}
        chain_plddts: Dict[str, List[float]] = {}

        for ch_id in chain_order:
            seq_chars: List[str] = []
            res_plddts: List[float] = []

            for res_key in ordered_res_keys[ch_id]:
                conformers = chain_ca_conformer_map[ch_id][res_key]
                res_seq, icode = res_key

                # Check for conflicting residue identities at the same position
                first_res_name = conformers[0]["res_name"]
                conflicting = [c for c in conformers if c["res_name"] != first_res_name]
                if conflicting:
                    conf_name = conflicting[0]["res_name"]
                    return (
                        False,
                        ch_id,
                        0.0,
                        f"Conflicting residue identities at position {res_seq}{icode} in chain '{ch_id}': "
                        f"'{first_res_name}' vs '{conf_name}'."
                    )

                # Deterministic conformer selection:
                # 1. Prefer blank / shared alternate location
                blank_records = [c for c in conformers if c["alt_loc"] == ""]
                if blank_records:
                    selected_conformer = blank_records[0]
                else:
                    # 2. Select conformer with highest occupancy; tie-break alphabetically by alt_loc
                    sorted_conformers = sorted(
                        conformers,
                        key=lambda c: (-c["occupancy"], c["alt_loc"])
                    )
                    selected_conformer = sorted_conformers[0]

                seq_chars.append(selected_conformer["res_char"])
                res_plddts.append(selected_conformer["plddt"])

            chain_sequences[ch_id] = "".join(seq_chars)
            chain_plddts[ch_id] = res_plddts

        # 4. Inspect all chains to discover matching sequence and guard against ambiguous multi-chain matches
        matching_chains: List[str] = []

        for ch_id in chain_order:
            if chain_sequences[ch_id] == expected_sequence:
                matching_chains.append(ch_id)

        if len(matching_chains) > 1:
            return (
                False,
                None,
                0.0,
                f"Ambiguous chain match: multiple chains {matching_chains} match candidate sequence exactly."
            )

        if not matching_chains:
            lengths = {ch: len(chain_sequences[ch]) for ch in chain_order}
            chain_diagnostics = []
            for ch in chain_order:
                obs_seq = chain_sequences[ch]
                mismatches = [
                    f"pos {i+1} (exp '{exp}', obs '{obs}')"
                    for i, (exp, obs) in enumerate(zip(expected_sequence, obs_seq))
                    if exp != obs
                ]
                if len(obs_seq) != len(expected_sequence):
                    mismatches.append(f"length {len(obs_seq)} != expected {len(expected_sequence)}")
                diag = f"chain '{ch}': " + (
                    ", ".join(mismatches[:5]) + (f" and {len(mismatches)-5} more mismatches" if len(mismatches) > 5 else "")
                    if mismatches else "no residue mismatches but length differs"
                )
                chain_diagnostics.append(diag)

            return (
                False,
                chain_order[0] if chain_order else None,
                0.0,
                f"Sequence mismatch: extracted sequence from chains {chain_order} (lengths {lengths}) "
                f"does not match expected candidate sequence (length {len(expected_sequence)}). "
                f"Diagnostics: {'; '.join(chain_diagnostics)}."
            )

        matched_chain = matching_chains[0]
        matched_records_plddt = chain_plddts[matched_chain]

        # Enforce canonical [0.0, 100.0] pLDDT scale with boundary safety
        scale_ok, scale_err = validate_canonical_plddt_b_factors(
            b_factors=matched_records_plddt,
            declared_scale=declared_scale,
            provenance_metadata=provenance_metadata,
        )
        if not scale_ok:
            return False, matched_chain, 0.0, scale_err

        mean_plddt = (
            math.fsum(matched_records_plddt) / len(matched_records_plddt)
            if matched_records_plddt
            else 0.0
        )
        return True, matched_chain, mean_plddt, None

    def get_candidate_pdb_artifact(
        self,
        generation_id: str,
        candidate_id: str,
    ) -> Tuple[bytes, Dict[str, str], str]:
        """
        Securely retrieve the verified ESMFold PDB artifact bytes for a specific candidate
        belonging to a specific generation.

        Enforces strictly:
        - Safe single-component identifier syntax for generation_id and candidate_id.
        - Configured persistence session factory (fails closed if missing).
        - Generation and candidate existence, plus explicit generation_candidates membership.
        - Generation-scoped StructurePredictionModel lookup (execution_metadata.generation_id);
          legacy predictions lacking generation attribution fail closed.
        - Ambiguity rejection when multiple completed predictions exist for the same identity.
        - Completed status, 'pdb' format, mock quarantine rejection, and SHA-256 verification.
        - Path containment (plus symlink rejection) strictly under predicted_structures_dir / generation_id.

        Returns:
            Tuple of (pdb_bytes, response_headers_dict, safe_download_filename).
        """
        gen_id_clean = validate_single_path_identifier(generation_id, "generation_id")
        cand_id_clean = validate_single_path_identifier(candidate_id, "candidate_id")

        if self._session_factory is None:
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Persistence session factory is not configured.",
            )

        raw_root = Path(self.predicted_structures_dir)
        if raw_root.is_symlink():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Predicted structures root directory cannot be a symlink.",
            )

        canonical_root = raw_root.resolve()
        raw_gen_dir = canonical_root / gen_id_clean
        if raw_gen_dir.is_symlink():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Generation prediction directory cannot be a symlink.",
            )

        gen_dir = raw_gen_dir.resolve()
        if not gen_dir.is_relative_to(canonical_root) or gen_dir == canonical_root:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid generation prediction directory containment.",
            )

        with session_scope(self._session_factory) as session:
            gen_repo = GenerationRepository(session)
            cand_repo = CandidateRepository(session)
            struct_repo = StructurePredictionRepository(session)

            if gen_repo.get_by_id(gen_id_clean) is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Generation '{gen_id_clean}' not found.",
                )

            try:
                cand_model = cand_repo.get_by_id(cand_id_clean)
            except CandidateSequenceCollisionError:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"Candidate identifier '{cand_id_clean}' is ambiguous.",
                )

            if cand_model is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Candidate '{cand_id_clean}' not found.",
                )

            membership = session.scalars(
                select(GenerationCandidateModel).where(
                    GenerationCandidateModel.generation_id == gen_id_clean,
                    GenerationCandidateModel.candidate_id == cand_model.candidate_id,
                )
            ).first()
            if membership is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Candidate '{cand_id_clean}' does not belong to generation '{gen_id_clean}'.",
                )

            all_preds = struct_repo.list_by_candidate(cand_model.candidate_id)
            gen_preds: List[StructurePredictionModel] = []
            for pred in all_preds:
                meta = pred.execution_metadata
                if isinstance(meta, dict):
                    meta_gid = meta.get("generation_id")
                    if isinstance(meta_gid, str) and meta_gid.strip() == gen_id_clean:
                        gen_preds.append(pred)

            if not gen_preds:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=(
                        f"No generation-attributed structure prediction found for candidate "
                        f"'{cand_id_clean}' in generation '{gen_id_clean}'."
                    ),
                )

            completed_preds = [p for p in gen_preds if p.status == "completed"]
            if len(completed_preds) > 1:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"Multiple ambiguous completed structure predictions ({len(completed_preds)}) exist "
                        f"for candidate '{cand_id_clean}' in generation '{gen_id_clean}'."
                    ),
                )

            if len(completed_preds) == 0:
                statuses = sorted({p.status for p in gen_preds})
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=(
                        f"No completed structure prediction available for candidate '{cand_id_clean}' "
                        f"in generation '{gen_id_clean}' (recorded status: {', '.join(statuses)})."
                    ),
                )

            selected_pred = completed_preds[0]

            if bool(selected_pred.is_mock):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Mock structure prediction rejected by scientific mock quarantine policy.",
                )

            fmt = (selected_pred.output_structure_format or "").strip().lower()
            if fmt != "pdb":
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Unsupported structure format '{selected_pred.output_structure_format}'; only PDB artifacts are served.",
                )

            raw_path_str = (selected_pred.output_structure_path or "").strip()
            if not raw_path_str:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="Predicted structure artifact path is missing.",
                )

            stored_sha = (selected_pred.structure_file_sha256 or "").strip().lower()
            if not re.fullmatch(r"^[0-9a-f]{64}$", stored_sha):
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Stored structure artifact SHA-256 digest is missing or invalid.",
                )

            prediction_id = selected_pred.prediction_id
            confidence_prov = selected_pred.confidence_provenance or "unverified"
            canonical_cid = cand_model.candidate_id

        # Validate relative path discipline, reject absolute paths, and walk EVERY unresolved component
        raw_norm = raw_path_str.replace("\\", "/")
        raw_path_obj = Path(raw_path_str)
        if raw_path_obj.is_absolute() or bool(raw_path_obj.drive) or raw_norm.startswith("/"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Absolute predicted structure artifact paths are not permitted.",
            )

        raw_parts = [p for p in raw_norm.split("/") if p not in ("", ".")]
        if (
            not raw_parts
            or any(p == ".." for p in raw_parts)
            or any(part == ".." for part in raw_path_obj.parts)
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Predicted structure path contains disallowed traversal segments.",
            )

        if len(raw_parts) >= 2 and raw_parts[0] == "results" and raw_parts[1] == "predicted_structures":
            rel_parts = raw_parts[2:]
        else:
            rel_parts = raw_parts

        if len(rel_parts) < 2 or rel_parts[0] != gen_id_clean:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Predicted structure path is outside permitted generation prediction directory.",
            )

        probe = canonical_root
        for part in rel_parts:
            probe = probe / part
            if probe.is_symlink():
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Predicted structure path traverses or targets a symlink, which is not permitted.",
                )

        try:
            resolved_path = probe.resolve()
            is_contained = (
                resolved_path.is_relative_to(canonical_root)
                and resolved_path.is_relative_to(gen_dir)
                and resolved_path != canonical_root
                and resolved_path != gen_dir
            )
        except Exception:
            is_contained = False

        if not is_contained:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Predicted structure path is outside permitted generation prediction directory.",
            )

        if resolved_path.suffix.lower() != ".pdb":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Predicted structure artifact does not have a .pdb extension.",
            )

        if not probe.exists():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Predicted structure PDB file not found on disk.",
            )

        if not probe.is_file():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Predicted structure target is not a regular file.",
            )

        pdb_bytes = read_regular_file_bytes_no_follow(
            probe,
            not_found_detail="Predicted structure PDB file not found on disk.",
        )

        if len(pdb_bytes) == 0:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Predicted structure PDB file is empty.",
            )

        if PDB_MOCK_MARKER in pdb_bytes[:4000].decode("latin1", errors="ignore"):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Mock structure artifact content rejected by scientific mock quarantine policy.",
            )

        actual_sha = hashlib.sha256(pdb_bytes).hexdigest().lower()
        if actual_sha != stored_sha:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Predicted structure artifact SHA-256 verification failed against stored digest.",
            )

        safe_filename = f"{canonical_cid[:17]}.pdb"
        headers = {
            "Content-Disposition": f'inline; filename="{safe_filename}"',
            "X-Artifact-SHA256": actual_sha,
            "X-Prediction-ID": prediction_id,
            "X-Confidence-Provenance": confidence_prov,
            "X-Generation-ID": gen_id_clean,
            "X-Candidate-ID": canonical_cid,
            "Cache-Control": "no-store",
        }
        return pdb_bytes, headers, safe_filename


# Singleton instance
colab_service = ColabService()
