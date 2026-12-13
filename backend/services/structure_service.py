"""Service layer for structure intake, validation, caching, and preprocessing."""

import os
import re
import uuid
import hashlib
import logging
import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from fastapi import UploadFile, HTTPException, status
from pydantic import BaseModel, Field

from input_processing.models import ProcessedStructureResult
from input_processing.preprocessing import process_target_pdb
from input_processing.pdb_parser import ProteinPDBParser, is_protein_residue
from input_processing.chain_selector import ChainSelector
from input_processing.exceptions import (
    InputProcessingError,
    PDBParsingError,
    ChainSelectionError,
)
from backend.services._pdb_security import (
    read_regular_file_bytes_no_follow,
    validate_single_path_identifier,
)
from backend.schemas.structure import (
    StructureUploadResponse,
    ChainDiscoveryResponse,
    ChainSummary,
    ProcessedStructureResponse,
)

logger = logging.getLogger("backend.structure_service")

MAX_UPLOAD_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB limit
CHUNK_SIZE_BYTES = 1024 * 1024  # 1 MB chunk for streaming read


class StructureMetadata(BaseModel):
    """Internal metadata representation for an uploaded structure."""
    structure_id: str
    original_filename: Optional[str] = Field(
        None,
        description="Original client upload filename if known; None for structures rehydrated from disk storage."
    )
    file_path: str
    upload_timestamp: Optional[str] = Field(
        None,
        description="ISO 8601 upload timestamp if known; None for structures rehydrated from disk storage."
    )
    disk_storage_filename: Optional[str] = Field(
        None,
        description="Basename of the file in server storage (e.g. '{structure_id}.pdb')."
    )
    disk_modified_timestamp: Optional[str] = Field(
        None,
        description="Filesystem last-modified timestamp (ISO 8601) of the storage file."
    )
    rehydrated_from_disk: bool = Field(
        False,
        description="True if metadata was reconstructed from on-disk storage rather than an active upload session."
    )
    available_chains: List[str]
    model_count: int
    total_residues: int


class StructureService:
    """Service handling structure storage, chain inspection, and pipeline preprocessing."""

    def __init__(self, upload_dir: Optional[str] = None):
        if upload_dir is None:
            upload_dir = os.environ.get(
                "PROTEONOVA_UPLOAD_DIR",
                os.path.join(os.getcwd(), "tmp", "uploads")
            )
        self.upload_dir = os.path.abspath(upload_dir)
        os.makedirs(self.upload_dir, exist_ok=True)
        self._structures: Dict[str, StructureMetadata] = {}
        self._processed_results: Dict[str, ProcessedStructureResult] = {}

    def clear(self) -> None:
        """Clear registered structures and cached results (useful for test isolation)."""
        self._structures.clear()
        self._processed_results.clear()

    def get_structure(self, structure_id: str) -> Optional[StructureMetadata]:
        """
        Retrieve structure metadata by ID, lazy-rehydrating from disk if not in memory.

        If the structure is already registered in memory, it is returned immediately.
        Otherwise, if a valid PDB file exists in the upload directory matching the ID,
        its metadata is reconstructed, cached in memory, and returned.

        Args:
            structure_id: Unique structure identifier (e.g. 'struct_77df052e21d7').

        Returns:
            StructureMetadata if found and valid, or None if not found, malformed, or invalid.
        """
        if not structure_id or not isinstance(structure_id, str):
            return None

        # Check in-memory cache first
        if structure_id in self._structures:
            return self._structures[structure_id]

        # Security & path traversal validations
        if any(c in structure_id for c in ("/", "\\", ":", "\0")) or ".." in structure_id:
            return None
        if not re.fullmatch(r"^[A-Za-z0-9_-]+$", structure_id):
            return None

        try:
            upload_dir_path = Path(self.upload_dir).resolve()
            candidate_file = (upload_dir_path / f"{structure_id}.pdb").resolve()
            if not candidate_file.is_relative_to(upload_dir_path):
                return None
            if not candidate_file.is_file():
                return None

            parser = ProteinPDBParser(quiet=True)
            structure = parser.parse_file(str(candidate_file), structure_id=structure_id)
            models = list(structure.get_models())
            if not models:
                return None

            model_0 = models[0]
            available_chains = ChainSelector.get_available_chains(model_0)
            total_residues = sum(
                len([res for res in chain.get_residues() if is_protein_residue(res)])
                for chain in model_0.get_chains()
            )
            if total_residues <= 0:
                return None

            try:
                mtime = candidate_file.stat().st_mtime
                disk_mtime = datetime.datetime.fromtimestamp(
                    mtime, tz=datetime.timezone.utc
                ).isoformat()
            except Exception:
                disk_mtime = None

            meta = StructureMetadata(
                structure_id=structure_id,
                original_filename=None,  # Not known from disk; do not invent original client filename
                file_path=str(candidate_file),
                upload_timestamp=None,    # Not known from disk; do not invent historical upload timestamp
                disk_storage_filename=candidate_file.name,
                disk_modified_timestamp=disk_mtime,
                rehydrated_from_disk=True,
                available_chains=available_chains,
                model_count=len(models),
                total_residues=total_residues,
            )
            self._structures[structure_id] = meta
            logger.info("Successfully rehydrated structure '%s' from disk: %s", structure_id, candidate_file)
            return meta
        except Exception as e:
            logger.warning("Failed to rehydrate structure '%s' from disk: %s", structure_id, e)
            return None

    async def save_and_parse_upload(self, file: UploadFile) -> StructureUploadResponse:
        """
        Validate, stream-save, and inspect an uploaded PDB file.

        Enforces size limits incrementally via chunks without whole-file buffering.
        Cleans up partial files immediately if upload exceeds limits or fails parsing.

        Args:
            file: Multipart UploadFile instance.

        Returns:
            StructureUploadResponse with structure ID, chains, and residue counts.

        Raises:
            HTTPException: 400 for bad format / invalid PDB, 413 if oversized.
        """
        raw_filename = file.filename or "unknown.pdb"
        # Sanitize filename by stripping directory path components
        safe_filename = os.path.basename(raw_filename)

        # Validate file extension
        if not safe_filename.lower().endswith(".pdb"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Unsupported file format for '{safe_filename}'. Only .pdb files are supported."
            )

        # Generate unique structure ID and destination path with safe creation
        structure_id = f"struct_{uuid.uuid4().hex[:12]}"
        dest_path = os.path.join(self.upload_dir, f"{structure_id}.pdb")

        total_bytes = 0
        try:
            # Open in exclusive creation mode ('xb') to prevent overwriting existing files
            with open(dest_path, "xb") as out_f:
                while True:
                    chunk = await file.read(CHUNK_SIZE_BYTES)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > MAX_UPLOAD_SIZE_BYTES:
                        out_f.close()
                        if os.path.exists(dest_path):
                            os.remove(dest_path)
                        raise HTTPException(
                            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                            detail=f"File size exceeds the 10 MB maximum permitted limit ({MAX_UPLOAD_SIZE_BYTES} bytes)."
                        )
                    out_f.write(chunk)
        except HTTPException:
            if os.path.exists(dest_path):
                try:
                    os.remove(dest_path)
                except OSError:
                    pass
            raise
        except FileExistsError:
            if os.path.exists(dest_path):
                try:
                    os.remove(dest_path)
                except OSError:
                    pass
            logger.error("Storage conflict generating unique ID %s", structure_id)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Storage conflict generating unique structure ID. Please retry."
            )
        except Exception as e:
            if os.path.exists(dest_path):
                try:
                    os.remove(dest_path)
                except OSError:
                    pass
            logger.error("Failed to persist uploaded structure: %s", str(e), exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to persist uploaded structure."
            )

        # Validate non-empty content
        if total_bytes == 0:
            if os.path.exists(dest_path):
                try:
                    os.remove(dest_path)
                except OSError:
                    pass
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded file is empty."
            )

        # Parse using canonical ProteinPDBParser
        parser = ProteinPDBParser(quiet=True)
        try:
            structure = parser.parse_file(dest_path, structure_id=structure_id)
            models = list(structure.get_models())
            if not models:
                raise PDBParsingError("Structure contains no models", {"structure_id": structure_id})

            model_0 = models[0]
            available_chains = ChainSelector.get_available_chains(model_0)
            total_residues = sum(
                1 for chain in model_0.get_chains()
                for res in chain.get_residues()
                if is_protein_residue(res)
            )

            if total_residues == 0:
                raise PDBParsingError(
                    "PDB file contains no protein residues (ATOM records).",
                    {"structure_id": structure_id}
                )

        except PDBParsingError as e:
            if os.path.exists(dest_path):
                try:
                    os.remove(dest_path)
                except OSError:
                    pass
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"PDB parsing error: {e.message}"
            )
        except Exception as e:
            if os.path.exists(dest_path):
                try:
                    os.remove(dest_path)
                except OSError:
                    pass
            logger.warning("PDB parsing failure for structure %s: %s", structure_id, str(e), exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Failed to parse PDB structure."
            )

        meta = StructureMetadata(
            structure_id=structure_id,
            original_filename=safe_filename,
            file_path=dest_path,
            upload_timestamp=datetime.datetime.now(datetime.timezone.utc).isoformat(),
            disk_storage_filename=Path(dest_path).name,
            disk_modified_timestamp=None,
            rehydrated_from_disk=False,
            available_chains=available_chains,
            model_count=len(models),
            total_residues=total_residues,
        )
        self._structures[structure_id] = meta

        return StructureUploadResponse(
            structure_id=structure_id,
            filename=safe_filename,
            available_chains=available_chains,
            model_count=len(models),
            total_residues=total_residues,
            message="Structure uploaded and parsed successfully"
        )

    def get_structure_chains(self, structure_id: str) -> ChainDiscoveryResponse:
        """
        Retrieve available chains and per-chain metrics for an uploaded structure.

        Args:
            structure_id: Unique structure identifier.

        Returns:
            ChainDiscoveryResponse with chain list and ChainSummary objects.

        Raises:
            HTTPException: 404 if structure_id not registered.
        """
        meta = self.get_structure(structure_id)
        if not meta:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Structure '{structure_id}' not found."
            )

        if not os.path.exists(meta.file_path):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"PDB file for structure '{structure_id}' is missing from storage."
            )

        parser = ProteinPDBParser(quiet=True)
        structure = parser.parse_file(meta.file_path, structure_id=structure_id)
        model_0 = parser.get_model(structure, 0)
        available_chains = ChainSelector.get_available_chains(model_0)

        chain_summaries: List[ChainSummary] = []
        for chain in model_0.get_chains():
            protein_residues = [res for res in chain.get_residues() if is_protein_residue(res)]
            if not protein_residues:
                continue
            has_missing = any(
                not all(atom in res for atom in ["N", "CA", "C", "O"])
                for res in protein_residues
            )
            first_idx = protein_residues[0].id[1]
            last_idx = protein_residues[-1].id[1]
            chain_summaries.append(ChainSummary(
                chain_id=chain.id,
                sequence_length=len(protein_residues),
                num_residues=len(protein_residues),
                has_missing_backbone=has_missing,
                first_residue_index=first_idx,
                last_residue_index=last_idx,
            ))

        return ChainDiscoveryResponse(
            structure_id=structure_id,
            available_chains=available_chains,
            chains=chain_summaries,
        )

    def process_structure(
        self,
        structure_id: str,
        selected_chain_id: Optional[str] = None,
        model_index: int = 0
    ) -> ProcessedStructureResponse:
        """
        Execute full input preprocessing pipeline on the selected chain.

        Validates model index and chain presence, caches internal ProcessedStructureResult,
        and returns a sanitized ProcessedStructureResponse free of server filesystem paths.

        Args:
            structure_id: Unique structure identifier.
            selected_chain_id: Target chain ID (e.g. 'A').
            model_index: Model index to process (defaults to 0).

        Returns:
            ProcessedStructureResponse containing sanitized public coordinates and metadata.

        Raises:
            HTTPException: 404 if structure_id not found, 400 if chain or model is invalid.
        """
        meta = self.get_structure(structure_id)
        if not meta:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Structure '{structure_id}' not found."
            )

        if not os.path.exists(meta.file_path):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"PDB file for structure '{structure_id}' is missing from storage."
            )

        # Validate model index against known model count
        if model_index < 0 or model_index >= meta.model_count:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Model index {model_index} out of range. Structure contains {meta.model_count} model(s)."
            )

        # Validate chain against model 0 if model 0 is requested
        if selected_chain_id is not None and model_index == 0:
            if selected_chain_id not in meta.available_chains:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Selected chain '{selected_chain_id}' not found in structure '{structure_id}'. "
                        f"Available chains: {meta.available_chains}"
                    )
                )

        try:
            result = process_target_pdb(
                pdb_file_path=meta.file_path,
                selected_chain_id=selected_chain_id,
                model_index=model_index,
            )
        except ChainSelectionError as e:
            detail = e.message if hasattr(e, "message") else str(e)
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)
        except InputProcessingError as e:
            detail = e.message if hasattr(e, "message") else str(e)
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=detail)
        except Exception as e:
            logger.error("Preprocessing unexpected failure for %s: %s", structure_id, str(e), exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Structure preprocessing failed due to an internal error."
            )

        # Store unaltered scientific output internally (retaining absolute input_filename)
        self._processed_results[structure_id] = result

        # Return sanitized public representation
        safe_fn = meta.original_filename or meta.disk_storage_filename or f"{meta.structure_id}.pdb"
        return ProcessedStructureResponse.from_processed_result(
            result=result,
            safe_filename=safe_fn
        )

    def get_processed_structure(self, structure_id: str) -> ProcessedStructureResponse:
        """
        Retrieve sanitized preprocessing result for an already-processed structure.

        Args:
            structure_id: Unique structure identifier.

        Returns:
            ProcessedStructureResponse free of server filesystem paths.

        Raises:
            HTTPException: 404 if structure not found or not yet processed.
        """
        meta = self.get_structure(structure_id)
        if not meta:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Structure '{structure_id}' not found."
            )

        if structure_id not in self._processed_results:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=(
                    f"Structure '{structure_id}' has not been processed yet. "
                    f"Call POST /api/structure/{structure_id}/process first."
                )
            )

        raw_result = self._processed_results[structure_id]
        safe_fn = meta.original_filename or meta.disk_storage_filename or f"{meta.structure_id}.pdb"

        return ProcessedStructureResponse.from_processed_result(
            result=raw_result,
            safe_filename=safe_fn
        )

    def get_internal_processed_result(self, structure_id: str) -> ProcessedStructureResult:
        """
        Access raw internal ProcessedStructureResult preserving absolute filesystem paths.

        Intended for downstream scientific components (e.g. sequence generation orchestrator)
        operating within the server environment.

        Args:
            structure_id: Unique structure identifier.

        Returns:
            Internal ProcessedStructureResult instance.
        """
        if not self.get_structure(structure_id):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Structure '{structure_id}' not found."
            )

        if structure_id not in self._processed_results:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Structure '{structure_id}' has not been processed yet."
            )

        return self._processed_results[structure_id]

    def get_structure_pdb_bytes(self, structure_id: str) -> Tuple[bytes, str, str]:
        """
        Securely retrieve the exact original uploaded PDB file bytes for a structure ID.

        Validates identifier format, enforces strict Path containment (including root and leaf
        symlink rejection before .resolve()) inside self.upload_dir, rehydrates metadata without
        requiring POST /process or in-memory _processed_results, and never exposes server paths.

        Returns:
            Tuple of (raw_pdb_bytes, safe_download_filename, sha256_hex).
        """
        clean_id = validate_single_path_identifier(structure_id, "Structure ID")

        raw_upload_dir = Path(self.upload_dir)
        if raw_upload_dir.is_symlink():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Structure upload root directory cannot be a symlink.",
            )

        upload_dir_path = raw_upload_dir.resolve()
        candidate_file = upload_dir_path / f"{clean_id}.pdb"

        if candidate_file.is_symlink():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Structure file path cannot be a symlink.",
            )

        try:
            resolved_file = candidate_file.resolve()
            is_contained = (
                resolved_file.is_relative_to(upload_dir_path)
                and resolved_file != upload_dir_path
            )
        except Exception:
            is_contained = False

        if not is_contained:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Structure path is outside permitted upload directory.",
            )

        if not candidate_file.exists():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Structure '{clean_id}' not found.",
            )

        if not candidate_file.is_file():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Structure '{clean_id}' target is not a regular file.",
            )

        meta = self.get_structure(clean_id)
        if not meta:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Structure '{clean_id}' not found or unreadable as a valid PDB.",
            )

        pdb_bytes = read_regular_file_bytes_no_follow(
            candidate_file,
            not_found_detail=f"Structure '{clean_id}' not found.",
            max_bytes=MAX_UPLOAD_SIZE_BYTES,
        )

        if len(pdb_bytes) == 0:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"PDB file for structure '{clean_id}' is empty.",
            )

        sha256_hex = hashlib.sha256(pdb_bytes).hexdigest().lower()
        return pdb_bytes, f"{clean_id}.pdb", sha256_hex


# Singleton service instance
structure_service = StructureService()
