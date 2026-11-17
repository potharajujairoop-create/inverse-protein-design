"""FastAPI router for candidate property prediction (NetSolP solubility and TmProt thermostability)."""

from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import tempfile
from typing import Any, Dict, Optional, Union

from fastapi import (
    APIRouter,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse

from backend.schemas.property import (
    BatchPropertyPredictionResponse,
    TmProtExportResponse,
)
from backend.services.property_service import (
    DEFAULT_MAX_PROPERTY_UPLOAD_SIZE,
    property_service,
)

logger = logging.getLogger("backend.api.property")

# Bounded chunk size for streaming file uploads (64 KB)
UPLOAD_CHUNK_SIZE: int = 64 * 1024


def get_max_property_upload_size() -> int:
    """Returns the effective maximum upload size in bytes for property predictions."""
    return property_service.max_upload_size


router = APIRouter(prefix="/api/property", tags=["Candidate Property Prediction"])


@router.post(
    "/{generation_id}/solubility",
    response_model=BatchPropertyPredictionResponse,
    status_code=status.HTTP_200_OK,
    summary="Execute NetSolP solubility prediction for generation candidates",
    description=(
        "Executes NetSolP Distilled aqueous solubility prediction on all candidate sequences "
        "associated with the specified generation run. Preserves generator provenance, maintains "
        "existing thermostability scores, and handles individual candidate failures gracefully."
    ),
)
def predict_solubility(generation_id: str) -> BatchPropertyPredictionResponse:
    """Predict aqueous solubility for all candidates in a baseline generation run."""
    return property_service.predict_generation_solubility(
        generation_id=generation_id,
        allow_mock=False,
    )


@router.post(
    "/{generation_id}/thermostability/export",
    response_model=TmProtExportResponse,
    status_code=status.HTTP_200_OK,
    summary="Export candidate sequences and manifest for remote TmProt thermostability prediction",
    description=(
        "Prepares a deterministic ZIP package containing candidates.fasta and manifest.json "
        "for remote GPU execution in Google Colab. Returns download link and export manifest."
    ),
)
def export_thermostability(generation_id: str) -> TmProtExportResponse:
    """Export generation candidates into a downloadable TmProt package."""
    clean_gen_id = property_service._validate_generation_id(generation_id)
    export_res = property_service.export_generation_thermostability(
        generation_id=clean_gen_id,
        create_zip=True,
    )

    job_id = export_res["job_id"]
    zip_path = Path(export_res["zip_path"]) if export_res.get("zip_path") else None
    zip_name = zip_path.name if zip_path else f"{job_id}_tmprot_export.zip"
    download_url = f"/api/property/{clean_gen_id}/thermostability/export/download"
    manifest_dict = (
        export_res["manifest_dict"]
        if "manifest_dict" in export_res
        else export_res["manifest"].model_dump()
    )

    return TmProtExportResponse(
        generation_id=clean_gen_id,
        job_id=job_id,
        candidate_count=export_res["candidate_count"],
        export_zip_filename=zip_name,
        download_url=download_url,
        manifest=manifest_dict,
        created_at=datetime.now(timezone.utc).isoformat(),
    )


@router.get(
    "/{generation_id}/thermostability/export/download",
    status_code=status.HTTP_200_OK,
    summary="Download TmProt batch export ZIP bundle",
    description=(
        "Downloads the exported ZIP package containing candidates.fasta and manifest.json "
        "prepared for remote Google Colab GPU inference."
    ),
)
def download_tmprot_export(generation_id: str) -> FileResponse:
    """Download previously generated TmProt export ZIP archive."""
    zip_path = property_service.get_export_zip_path(generation_id)
    return FileResponse(
        path=str(zip_path),
        media_type="application/zip",
        filename=zip_path.name,
    )


@router.post(
    "/{generation_id}/thermostability/import",
    response_model=BatchPropertyPredictionResponse,
    status_code=status.HTTP_200_OK,
    summary="Import remote TmProt thermostability predictions",
    description=(
        "Accepts a results ZIP archive or JSON payload returned from a Google Colab GPU session, "
        "reconciles candidate IDs and sequence SHA-256 hashes against the export manifest, and updates "
        "candidate thermostability metrics while preserving existing solubility scores."
    ),
)
async def import_thermostability(
    generation_id: str,
    request: Request,
) -> BatchPropertyPredictionResponse:
    """Import and validate remote TmProt prediction results."""
    clean_gen_id = property_service._validate_generation_id(generation_id)
    content_type = request.headers.get("content-type", "")
    max_upload_size = get_max_property_upload_size()

    # 1. Early Content-Length header verification
    content_length_hdr = request.headers.get("content-length")
    if content_length_hdr:
        try:
            cl_val = int(content_length_hdr.strip())
            if cl_val > max_upload_size:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=(
                        f"Request payload ({cl_val} bytes) exceeds maximum allowed "
                        f"upload size of {max_upload_size} bytes."
                    ),
                )
        except ValueError:
            pass

    # 2. Bounded stream receive wrapper (catches requests lacking Content-Length or using chunked encoding)
    original_receive = request._receive
    bytes_streamed = 0

    async def bounded_receive():
        nonlocal bytes_streamed
        msg = await original_receive()
        if msg.get("type") == "http.request":
            body = msg.get("body", b"")
            bytes_streamed += len(body)
            if bytes_streamed > max_upload_size:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail=f"Request stream exceeds maximum allowed upload size of {max_upload_size} bytes.",
                )
        return msg

    request._receive = bounded_receive

    source: Union[Path, Dict[str, Any]]
    ref_manifest: Optional[Union[Dict[str, Any], Path, str]] = None
    temp_zip: Optional[tempfile.NamedTemporaryFile] = None

    try:
        if "multipart/form-data" in content_type.lower():
            try:
                form = await request.form()
            except HTTPException:
                raise
            except Exception as err:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Failed to parse multipart form data: {str(err)}",
                )

            file = form.get("file")
            if file is None or not hasattr(file, "filename"):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Multipart import request must include a 'file' parameter with results ZIP or JSON.",
                )

            filename = str(file.filename or "").lower()
            if filename.endswith(".zip"):
                temp_zip = tempfile.NamedTemporaryFile(suffix=".zip", delete=False)
                total_file_bytes = 0
                while True:
                    chunk = await file.read(UPLOAD_CHUNK_SIZE)
                    if not chunk:
                        break
                    total_file_bytes += len(chunk)
                    if total_file_bytes > max_upload_size:
                        temp_zip.close()
                        raise HTTPException(
                            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                            detail=f"Uploaded ZIP file exceeds maximum allowed size of {max_upload_size} bytes.",
                        )
                    temp_zip.write(chunk)
                temp_zip.flush()
                temp_zip.close()

                if total_file_bytes == 0:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Uploaded ZIP archive is empty (0 bytes).",
                    )
                source = Path(temp_zip.name)

            elif filename.endswith(".json"):
                total_file_bytes = 0
                json_chunks = []
                while True:
                    chunk = await file.read(UPLOAD_CHUNK_SIZE)
                    if not chunk:
                        break
                    total_file_bytes += len(chunk)
                    if total_file_bytes > max_upload_size:
                        raise HTTPException(
                            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                            detail=f"Uploaded JSON file exceeds maximum allowed size of {max_upload_size} bytes.",
                        )
                    json_chunks.append(chunk)

                if total_file_bytes == 0:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Uploaded JSON file is empty (0 bytes).",
                    )
                contents = b"".join(json_chunks)
                try:
                    source = json.loads(contents.decode("utf-8"))
                except Exception as err:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Malformed JSON in uploaded results file: {str(err)}",
                    )
            else:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Uploaded results file must be a .zip archive or .json file; got '{file.filename}'.",
                )

            # Check for client-supplied export manifest for distributed/stateless continuity
            manifest_file = form.get("export_manifest_file")
            manifest_str = form.get("export_manifest_json") or form.get("export_manifest")

            if manifest_file and hasattr(manifest_file, "read"):
                m_total = 0
                m_chunks = []
                while True:
                    m_chunk = await manifest_file.read(UPLOAD_CHUNK_SIZE)
                    if not m_chunk:
                        break
                    m_total += len(m_chunk)
                    if m_total > max_upload_size:
                        raise HTTPException(
                            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                            detail=f"Export manifest file exceeds maximum allowed size of {max_upload_size} bytes.",
                        )
                    m_chunks.append(m_chunk)
                m_bytes = b"".join(m_chunks)
                try:
                    ref_manifest = json.loads(m_bytes.decode("utf-8"))
                except Exception as err:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Malformed JSON in export_manifest_file: {str(err)}",
                    )
            elif manifest_str and isinstance(manifest_str, str):
                if len(manifest_str.encode("utf-8")) > max_upload_size:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail=f"Export manifest string exceeds maximum allowed size of {max_upload_size} bytes.",
                    )
                try:
                    ref_manifest = json.loads(manifest_str)
                except Exception as err:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Malformed JSON in export_manifest string: {str(err)}",
                    )

        elif "application/json" in content_type.lower():
            total_json_bytes = 0
            body_chunks = []
            async for chunk in request.stream():
                total_json_bytes += len(chunk)
                if total_json_bytes > max_upload_size:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail=f"JSON request body exceeds maximum allowed size of {max_upload_size} bytes.",
                    )
                body_chunks.append(chunk)

            if total_json_bytes == 0:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="JSON request body is empty.",
                )

            try:
                body = json.loads(b"".join(body_chunks).decode("utf-8"))
            except Exception as err:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Malformed JSON request body: {str(err)}",
                )

            if not isinstance(body, dict):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="JSON request body must be a return manifest dictionary.",
                )

            ref_manifest = body.pop("export_manifest", None)
            source = body

        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Request Content-Type must be 'multipart/form-data' or 'application/json'.",
            )

        # Ingest and validate through PropertyService
        response = property_service.import_generation_thermostability(
            generation_id=clean_gen_id,
            source=source,
            export_manifest=ref_manifest,
            allow_mock=False,
        )
        return response

    finally:
        # Clean up temporary uploaded zip if created
        if temp_zip is not None:
            try:
                p = Path(temp_zip.name)
                if p.is_file():
                    p.unlink(missing_ok=True)
            except Exception:
                pass


@router.get(
    "/{generation_id}/status",
    response_model=BatchPropertyPredictionResponse,
    status_code=status.HTTP_200_OK,
    summary="Get property prediction status across candidates in a generation run",
    description=(
        "Retrieves independent thermostability and solubility prediction statuses and scores "
        "across all candidates in the specified generation job."
    ),
)
def get_property_status(generation_id: str) -> BatchPropertyPredictionResponse:
    """Retrieve consolidated property evaluation status for a generation run."""
    return property_service.get_generation_property_status(generation_id=generation_id)
