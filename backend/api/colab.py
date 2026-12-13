"""FastAPI router for Google Colab ESMFold batch export, download, and import workflows."""

from fastapi import APIRouter, File, HTTPException, Response, UploadFile, status
from fastapi.responses import FileResponse

from backend.schemas.colab import (
    ColabExportResponse,
    ColabImportResponse,
    ColabPredictionStatusResponse,
)
from backend.services.colab_service import colab_service

router = APIRouter(prefix="/api/generation", tags=["Google Colab ESMFold Integration"])


@router.post(
    "/{generation_id}/export/colab",
    response_model=ColabExportResponse,
    status_code=status.HTTP_200_OK,
    summary="Export candidate sequences and manifest for Google Colab ESMFold prediction",
    description=(
        "Prepares a secure ZIP bundle containing validated candidates (candidates.fasta), "
        "unique sequences (sequences.fasta), export manifest (manifest.json), target metadata, "
        "and README instructions for GPU execution in Google Colab."
    ),
)
def export_candidates_for_colab(generation_id: str) -> ColabExportResponse:
    """Generate Colab export ZIP package for a completed baseline generation run."""
    return colab_service.export_candidates_for_colab(generation_id)


@router.get(
    "/{generation_id}/export/colab/download",
    status_code=status.HTTP_200_OK,
    summary="Download Colab export ZIP package",
    description="Downloads the exported ZIP archive prepared for Google Colab ESMFold inference.",
)
def download_colab_export_bundle(generation_id: str) -> FileResponse:
    """Download previously generated export ZIP archive."""
    bundle_path = colab_service.get_export_bundle_path(generation_id)
    return FileResponse(
        path=str(bundle_path),
        media_type="application/zip",
        filename=f"{generation_id}_colab_export.zip",
    )


@router.post(
    "/{generation_id}/import/colab",
    response_model=ColabImportResponse,
    status_code=status.HTTP_200_OK,
    summary="Import ESMFold predicted 3D structures from Google Colab results archive",
    description=(
        "Accepts a results ZIP archive from a Google Colab session, streams it in bounded chunks "
        "enforcing upload size limits, validates ZIP integrity against directory traversal, "
        "matches structures to generation candidates, validates PDB coordinates and sequence concordance "
        "across all chains, and updates candidate records while protecting previously completed predictions."
    ),
)
async def import_colab_results(
    generation_id: str,
    file: UploadFile = File(..., description="Results ZIP bundle returned from Google Colab"),
) -> ColabImportResponse:
    """Import and validate predicted candidate structures from Colab results ZIP."""
    if not (file.filename and file.filename.lower().endswith(".zip")):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file must be a ZIP archive (.zip).",
        )

    return await colab_service.import_colab_results_stream(
        generation_id=generation_id,
        file=file,
    )


@router.get(
    "/{generation_id}/import/colab/status",
    response_model=ColabPredictionStatusResponse,
    status_code=status.HTTP_200_OK,
    summary="Get structure prediction import status for a generation job",
    description="Retrieves the current structure prediction and import status across all candidates in a generation job.",
)
def get_colab_import_status(generation_id: str) -> ColabPredictionStatusResponse:
    """Retrieve candidate structure prediction statuses for a generation job."""
    return colab_service.get_import_status(generation_id)


@router.get(
    "/{generation_id}/candidates/{candidate_id}/pdb",
    status_code=status.HTTP_200_OK,
    summary="Retrieve verified ESMFold candidate PDB artifact for a generation",
    description=(
        "Verifies generation-candidate membership, strict generation attribution, mock quarantine, "
        "path containment, and SHA-256 integrity before returning the raw candidate PDB bytes."
    ),
)
def get_candidate_predicted_pdb(generation_id: str, candidate_id: str) -> Response:
    """Serve verified candidate ESMFold PDB artifact without exposing filesystem paths."""
    pdb_bytes, headers, _ = colab_service.get_candidate_pdb_artifact(
        generation_id=generation_id,
        candidate_id=candidate_id,
    )
    return Response(
        content=pdb_bytes,
        media_type="chemical/x-pdb",
        headers=headers,
    )
