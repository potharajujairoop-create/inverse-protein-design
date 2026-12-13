"""FastAPI router for PDB structure intake, chain discovery, and preprocessing."""

from typing import Optional
from fastapi import APIRouter, File, Response, UploadFile, status

from backend.schemas.structure import (
    StructureUploadResponse,
    ChainDiscoveryResponse,
    StructureProcessRequest,
    ProcessedStructureResponse,
)
from backend.services.structure_service import structure_service

router = APIRouter(prefix="/api/structure", tags=["Structure Intake & Preprocessing"])


@router.post(
    "/upload",
    response_model=StructureUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload and parse a target PDB file",
    description="Accepts a multipart PDB file, verifies format and size, parses coordinates, and returns available chains.",
)
async def upload_structure(
    file: UploadFile = File(..., description="Target protein PDB file (.pdb format)"),
) -> StructureUploadResponse:
    """Upload a PDB structure file and perform initial structural parsing."""
    return await structure_service.save_and_parse_upload(file)


@router.get(
    "/{structure_id}/chains",
    response_model=ChainDiscoveryResponse,
    summary="Discover available chains and per-chain metrics",
    description="Inspects the uploaded structure and returns all protein chains with residue and backbone metrics.",
)
def get_chains(structure_id: str) -> ChainDiscoveryResponse:
    """Retrieve available chains for an uploaded structure."""
    return structure_service.get_structure_chains(structure_id)


@router.post(
    "/{structure_id}/process",
    response_model=ProcessedStructureResponse,
    summary="Execute full input preprocessing pipeline on a chain",
    description="Extracts backbone coordinates, validates integrity, aligns residue mappings, and tests model compatibility.",
)
def process_structure(
    structure_id: str,
    request: StructureProcessRequest = StructureProcessRequest(),
) -> ProcessedStructureResponse:
    """Preprocess target structure for a selected chain."""
    return structure_service.process_structure(
        structure_id=structure_id,
        selected_chain_id=request.selected_chain_id,
        model_index=request.model_index,
    )


@router.get(
    "/{structure_id}/processed",
    response_model=ProcessedStructureResponse,
    summary="Retrieve previously processed structure payload",
    description="Fetches cached preprocessed structure result containing backbone coordinates, mappings, and compatibility.",
)
def get_processed_structure(structure_id: str) -> ProcessedStructureResponse:
    """Retrieve cached preprocessing result for an uploaded structure."""
    return structure_service.get_processed_structure(structure_id)


@router.get(
    "/{structure_id}/pdb",
    status_code=status.HTTP_200_OK,
    summary="Retrieve the complete original uploaded target PDB file",
    description=(
        "Serves the exact raw PDB file uploaded for target structure visualization without "
        "invoking structure preprocessing or exposing server filesystem paths."
    ),
)
def get_target_structure_pdb(structure_id: str) -> Response:
    """Serve original uploaded target PDB content safely."""
    pdb_bytes, safe_filename, sha256_hex = structure_service.get_structure_pdb_bytes(structure_id)
    return Response(
        content=pdb_bytes,
        media_type="chemical/x-pdb",
        headers={
            "Content-Disposition": f'inline; filename="{safe_filename}"',
            "X-Structure-ID": structure_id.strip(),
            "X-Artifact-SHA256": sha256_hex,
            "Cache-Control": "no-store",
        },
    )
