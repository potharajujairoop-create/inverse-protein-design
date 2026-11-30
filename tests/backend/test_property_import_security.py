"""Security, upload limit, and ZIP hardening integration tests for Property Prediction API.

Verifies:
1. Upload just below the configured size limit.
2. Upload exactly at the configured size limit.
3. Upload exceeding the configured size limit.
4. Oversized upload without a Content-Length header.
5. Malformed ZIP upload through the actual API route.
6. ZIP path traversal attempts.
7. Windows-style path traversal attempts.
8. Duplicate ZIP entry names.
9. Symlink or unusual ZIP entry types.
10. Excessive ZIP entry count.
11. Excessive uncompressed archive size.
12. Valid ZIP import regression.
13. Valid JSON import regression.
14. Cross-generation import rejection.
15. Repeated import behavior.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
import zipfile

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.main import app
from backend.persistence.models.base import Base
from backend.persistence.session import configure_sqlite_engine
from backend.schemas.candidate import CandidateRecord, ModelProvenanceRecord
from backend.schemas.generation import BaselineGenerationResponse
from backend.services.generation_service import generation_service
from backend.services.property_service import property_service
from property_prediction.thermostability.schemas import (
    CURRENT_MANIFEST_SCHEMA_VERSION,
    ESM2_BASE_MODEL_IDENTIFIER,
    ESM2_BASE_MODEL_REVISION,
    TMPROT_ADAPTER_REVISION,
    TMPROT_MODEL_IDENTIFIER,
)


def make_candidate(
    candidate_id: str,
    sequence: str = "MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG",
    source_models: Optional[List[str]] = None,
) -> CandidateRecord:
    """Helper to construct a valid CandidateRecord."""
    return CandidateRecord(
        candidate_id=candidate_id,
        sequence=sequence,
        sequence_length=len(sequence),
        source_models=source_models or ["proteinmpnn"],
        generation_types=["ordinary"],
        generation_provenance=[
            ModelProvenanceRecord(
                model_name="proteinmpnn",
                generation_type="ordinary",
                raw_score=-1.25,
                generation_parameters={"temperature": 1.0, "seed": 42},
                timestamp="2026-11-15T12:00:00Z",
            )
        ],
        model_scores={"proteinmpnn": -1.25},
    )


def make_generation_response(
    generation_id: str,
    candidates: List[CandidateRecord],
    structure_id: str = "1l2y",
) -> BaselineGenerationResponse:
    """Helper to construct a BaselineGenerationResponse."""
    return BaselineGenerationResponse(
        generation_id=generation_id,
        structure_id=structure_id,
        selected_chain="A",
        model_index=0,
        target_sequence="MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG",
        target_sequence_length=76,
        overall_status="success",
        total_candidates_generated=len(candidates),
        unique_candidates_count=len(candidates),
        novel_candidates_count=len(candidates),
        duplicate_candidates_count=0,
        candidates=candidates,
        model_execution_summaries={},
        timestamp="2026-11-15T12:00:00Z",
    )


def make_valid_return_payload(
    job_id: str,
    candidates: List[CandidateRecord],
    tm_score: float = 68.5,
) -> Dict[str, Any]:
    """Helper to construct a valid TmProt return manifest dictionary."""
    results = []
    for cand in candidates:
        sha = hashlib.sha256(cand.sequence.encode("utf-8")).hexdigest()
        results.append({
            "candidate_id": cand.candidate_id,
            "target_id": "1l2y",
            "sequence_sha256": sha,
            "status": "predicted",
            "prediction_type": "melting_temperature",
            "raw_score": tm_score,
            "units": "°C",
            "higher_is_better": True,
            "error_message": None,
            "skip_reason": None,
            "model_name": TMPROT_MODEL_IDENTIFIER,
            "adapter_revision": TMPROT_ADAPTER_REVISION,
            "base_model": ESM2_BASE_MODEL_IDENTIFIER,
            "base_model_revision": ESM2_BASE_MODEL_REVISION,
            "execution_device": "cuda",
            "predicted_at": "2026-11-15T12:05:00Z",
            "is_computational": True,
            "is_experimental": False,
            "score_interpretation": "Predicted Tm in °C",
        })

    return {
        "manifest_version": CURRENT_MANIFEST_SCHEMA_VERSION,
        "job_id": job_id,
        "created_at": "2026-11-15T12:00:00Z",
        "completed_at": "2026-11-15T12:05:00Z",
        "results": results,
    }


def make_zip_from_manifest(
    manifest_dict: Dict[str, Any],
    manifest_filename: str = "manifest.json",
    extra_files: Optional[Dict[str, bytes]] = None,
) -> bytes:
    """Helper to build a ZIP archive in memory containing manifest and optional extra files."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(manifest_filename, json.dumps(manifest_dict, indent=2))
        if extra_files:
            for fname, fbytes in extra_files.items():
                zf.writestr(fname, fbytes)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def clean_services():
    """Ensure clean service states between tests with isolated in-memory DB."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    configure_sqlite_engine(engine)
    Base.metadata.create_all(bind=engine)
    session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    generation_service.clear()
    generation_service.set_session_factory(session_factory)
    property_service.clear()
    property_service.set_session_factory(session_factory)
    yield
    generation_service.clear()
    property_service.clear()


@pytest.fixture
def test_client():
    """Create a FastAPI TestClient instance."""
    return TestClient(app)


def test_1_upload_just_below_configured_size_limit(test_client):
    """Test 1: Upload just below the configured maximum size limit succeeds with HTTP 200."""
    gen_id = "gen_upload_below"
    cand = make_candidate("cand_below_1")
    gen_resp = make_generation_response(gen_id, [cand])
    generation_service._generation_results[gen_id] = gen_resp

    payload = make_valid_return_payload(gen_id, [cand])
    raw_json = json.dumps(payload).encode("utf-8")
    payload_size = len(raw_json)

    # Set upload limit 100 bytes above payload size
    property_service.max_upload_size = payload_size + 100

    res = test_client.post(
        f"/api/property/{gen_id}/thermostability/import",
        content=raw_json,
        headers={"Content-Type": "application/json"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["items"][0]["thermostability"]["raw_score"] == 68.5


def test_2_upload_exactly_at_configured_size_limit(test_client):
    """Test 2: Upload exactly at the configured maximum size limit succeeds with HTTP 200."""
    gen_id = "gen_upload_exact"
    cand = make_candidate("cand_exact_1")
    gen_resp = make_generation_response(gen_id, [cand])
    generation_service._generation_results[gen_id] = gen_resp

    target_size = 4096
    property_service.max_upload_size = target_size

    payload = make_valid_return_payload(gen_id, [cand])
    base_json = json.dumps(payload, indent=2).encode("utf-8")
    padding_needed = target_size - len(base_json)
    assert padding_needed >= 0, "Base JSON payload is larger than target_size"
    exact_json_bytes = base_json + (b" " * padding_needed)
    assert len(exact_json_bytes) == target_size

    res = test_client.post(
        f"/api/property/{gen_id}/thermostability/import",
        content=exact_json_bytes,
        headers={"Content-Type": "application/json"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["items"][0]["thermostability"]["raw_score"] == 68.5


def test_3_upload_exceeding_configured_size_limit(test_client):
    """Test 3: Upload exceeding the configured size limit is rejected with HTTP 413."""
    gen_id = "gen_upload_exceed"
    cand = make_candidate("cand_exceed_1")
    gen_resp = make_generation_response(gen_id, [cand])
    generation_service._generation_results[gen_id] = gen_resp

    limit_size = 2048
    property_service.max_upload_size = limit_size

    payload = make_valid_return_payload(gen_id, [cand])
    base_json = json.dumps(payload, indent=2).encode("utf-8")
    oversized_bytes = base_json + (b" " * (limit_size + 100))
    assert len(oversized_bytes) > limit_size

    res = test_client.post(
        f"/api/property/{gen_id}/thermostability/import",
        content=oversized_bytes,
        headers={"Content-Type": "application/json"},
    )
    assert res.status_code == 413
    assert "exceeds maximum allowed" in res.json()["detail"].lower()


def test_4_oversized_upload_without_content_length_header(test_client):
    """Test 4: Oversized upload using chunked transfer (no Content-Length) is rejected with HTTP 413."""
    gen_id = "gen_no_cl"
    cand = make_candidate("cand_no_cl_1")
    gen_resp = make_generation_response(gen_id, [cand])
    generation_service._generation_results[gen_id] = gen_resp

    limit_size = 1024
    property_service.max_upload_size = limit_size

    # Generator streaming payload without Content-Length
    def chunk_generator():
        # Yield 5 chunks of 500 bytes = 2500 bytes > 1024 limit
        for _ in range(5):
            yield b'{"dummy": "' + (b"A" * 480) + b'"}'

    res = test_client.post(
        f"/api/property/{gen_id}/thermostability/import",
        content=chunk_generator(),
        headers={"Content-Type": "application/json"},
    )
    assert res.status_code == 413
    assert "exceeds maximum allowed" in res.json()["detail"].lower()


def test_5_malformed_zip_upload_through_api_route(test_client):
    """Test 5: Corrupt/malformed ZIP uploads return safe client error (HTTP 400) without path leakage."""
    gen_id = "gen_malformed_zip"
    cand = make_candidate("cand_malformed_1")
    gen_resp = make_generation_response(gen_id, [cand])
    generation_service._generation_results[gen_id] = gen_resp

    # Malformed ZIP bytes
    corrupted_zip_bytes = b"PK\x03\x04corrupted-garbage-header-not-a-zip"

    res = test_client.post(
        f"/api/property/{gen_id}/thermostability/import",
        files={"file": ("results.zip", corrupted_zip_bytes, "application/zip")},
    )
    assert res.status_code == 400
    detail = res.json()["detail"]
    assert "not a valid zip archive" in detail.lower() or "corrupted" in detail.lower()
    # Verify no local filesystem path leakage
    assert "c:" not in detail.lower()
    assert "users" not in detail.lower()
    assert "appdata" not in detail.lower()
    assert "\\" not in detail


def test_6_zip_path_traversal_attempts(test_client):
    """Test 6: ZIP archives with Unix-style directory traversal ('../') are rejected with HTTP 400."""
    gen_id = "gen_traversal_unix"
    cand = make_candidate("cand_trav_1")
    gen_resp = make_generation_response(gen_id, [cand])
    generation_service._generation_results[gen_id] = gen_resp

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zi = zipfile.ZipInfo("../manifest.json")
        zf.writestr(zi, json.dumps(make_valid_return_payload(gen_id, [cand])))
    malicious_zip = buf.getvalue()

    res = test_client.post(
        f"/api/property/{gen_id}/thermostability/import",
        files={"file": ("results.zip", malicious_zip, "application/zip")},
    )
    assert res.status_code == 400
    assert "unsafe" in res.json()["detail"].lower() or "traversal" in res.json()["detail"].lower()


def test_7_windows_path_traversal_attempts(test_client):
    """Test 7: ZIP archives with Windows-style traversal or drive letters are rejected with HTTP 400."""
    gen_id = "gen_traversal_win"
    cand = make_candidate("cand_trav_win")
    gen_resp = make_generation_response(gen_id, [cand])
    generation_service._generation_results[gen_id] = gen_resp

    # Drive-qualified path attempt
    buf1 = io.BytesIO()
    with zipfile.ZipFile(buf1, "w") as zf:
        zi = zipfile.ZipInfo("C://manifest.json")
        zf.writestr(zi, json.dumps(make_valid_return_payload(gen_id, [cand])))

    res1 = test_client.post(
        f"/api/property/{gen_id}/thermostability/import",
        files={"file": ("results.zip", buf1.getvalue(), "application/zip")},
    )
    assert res1.status_code == 400
    assert "unsafe" in res1.json()["detail"].lower() or "path" in res1.json()["detail"].lower()

    # Windows double backslash / traversal attempt
    buf2 = io.BytesIO()
    with zipfile.ZipFile(buf2, "w") as zf:
        zi = zipfile.ZipInfo("..//..//manifest.json")
        zf.writestr(zi, json.dumps(make_valid_return_payload(gen_id, [cand])))

    res2 = test_client.post(
        f"/api/property/{gen_id}/thermostability/import",
        files={"file": ("results.zip", buf2.getvalue(), "application/zip")},
    )
    assert res2.status_code == 400


def test_8_duplicate_zip_entry_names(test_client):
    """Test 8: ZIP archives with duplicate member entries are rejected with HTTP 400."""
    gen_id = "gen_duplicate_entries"
    cand = make_candidate("cand_dup_entry")
    gen_resp = make_generation_response(gen_id, [cand])
    generation_service._generation_results[gen_id] = gen_resp

    payload = make_valid_return_payload(gen_id, [cand])
    buf = io.BytesIO()
    zf = zipfile.ZipFile(buf, "w")
    zf.writestr("manifest.json", json.dumps(payload))
    zf.writestr("manifest.json", json.dumps(payload))
    zf.close()

    res = test_client.post(
        f"/api/property/{gen_id}/thermostability/import",
        files={"file": ("results.zip", buf.getvalue(), "application/zip")},
    )
    assert res.status_code == 400
    assert "duplicate entry" in res.json()["detail"].lower()


def test_9_symlink_or_unusual_zip_entry_types(test_client):
    """Test 9: ZIP archives containing symbolic links are rejected with HTTP 400."""
    gen_id = "gen_symlink"
    cand = make_candidate("cand_symlink")
    gen_resp = make_generation_response(gen_id, [cand])
    generation_service._generation_results[gen_id] = gen_resp

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zi = zipfile.ZipInfo("manifest.json")
        zi.external_attr = 0o120777 << 16  # S_IFLNK (symlink mode)
        zf.writestr(zi, b"/etc/passwd")

    res = test_client.post(
        f"/api/property/{gen_id}/thermostability/import",
        files={"file": ("results.zip", buf.getvalue(), "application/zip")},
    )
    assert res.status_code == 400
    assert "forbidden entry type" in res.json()["detail"].lower() or "symlink" in res.json()["detail"].lower()


def test_10_excessive_zip_entry_count(test_client):
    """Test 10: ZIP archives containing > 1000 members are rejected with HTTP 400."""
    gen_id = "gen_excess_entries"
    cand = make_candidate("cand_excess_entries")
    gen_resp = make_generation_response(gen_id, [cand])
    generation_service._generation_results[gen_id] = gen_resp

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("manifest.json", json.dumps(make_valid_return_payload(gen_id, [cand])))
        for i in range(1005):
            zf.writestr(f"extra_file_{i}.txt", b"x")

    res = test_client.post(
        f"/api/property/{gen_id}/thermostability/import",
        files={"file": ("results.zip", buf.getvalue(), "application/zip")},
    )
    assert res.status_code == 400
    assert "member count" in res.json()["detail"].lower() and "exceeds maximum limit" in res.json()["detail"].lower()


def test_11_excessive_uncompressed_archive_size(test_client):
    """Test 11: ZIP archives with excessive compression ratio (zip bomb) are rejected with HTTP 400."""
    gen_id = "gen_zip_bomb"
    cand = make_candidate("cand_bomb")
    gen_resp = make_generation_response(gen_id, [cand])
    generation_service._generation_results[gen_id] = gen_resp

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(make_valid_return_payload(gen_id, [cand])))
        # 500 KB of zeros compresses to ~400 bytes, giving ratio > 1000:1 (threshold is 100:1)
        zf.writestr("bomb.txt", b"\x00" * 500000)

    res = test_client.post(
        f"/api/property/{gen_id}/thermostability/import",
        files={"file": ("results.zip", buf.getvalue(), "application/zip")},
    )
    assert res.status_code == 400
    assert "compression ratio" in res.json()["detail"].lower() or "zip bomb" in res.json()["detail"].lower()


def test_12_valid_zip_import_regression(test_client):
    """Test 12: Standard valid ZIP archive import completes successfully and updates candidate thermostability."""
    gen_id = "gen_valid_zip_reg"
    cand = make_candidate("cand_reg_zip_1", sequence="MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG")
    gen_resp = make_generation_response(gen_id, [cand])
    generation_service._generation_results[gen_id] = gen_resp

    payload = make_valid_return_payload(gen_id, [cand], tm_score=74.2)
    valid_zip = make_zip_from_manifest(payload)

    res = test_client.post(
        f"/api/property/{gen_id}/thermostability/import",
        files={"file": ("results.zip", valid_zip, "application/zip")},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "partially_completed"
    item = data["items"][0]
    assert item["thermostability"]["raw_score"] == 74.2
    assert item["thermostability"]["status"] == "predicted"
    assert item["overall_status"] == "partially_completed"


def test_13_valid_json_import_regression(test_client):
    """Test 13: Standard valid JSON payload import completes successfully and updates candidate thermostability."""
    gen_id = "gen_valid_json_reg"
    cand = make_candidate("cand_reg_json_1")
    gen_resp = make_generation_response(gen_id, [cand])
    generation_service._generation_results[gen_id] = gen_resp

    payload = make_valid_return_payload(gen_id, [cand], tm_score=81.0)

    res = test_client.post(
        f"/api/property/{gen_id}/thermostability/import",
        json=payload,
    )
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "partially_completed"
    item = data["items"][0]
    assert item["thermostability"]["raw_score"] == 81.0
    assert item["thermostability"]["status"] == "predicted"


def test_14_cross_generation_import_rejection(test_client):
    """Test 14: Return results belonging to Generation A cannot be imported into Generation B."""
    gen_a_id = "gen_cross_a"
    gen_b_id = "gen_cross_b"
    cand_a = make_candidate("cand_a_1")
    cand_b = make_candidate("cand_b_1")

    generation_service._generation_results[gen_a_id] = make_generation_response(gen_a_id, [cand_a])
    generation_service._generation_results[gen_b_id] = make_generation_response(gen_b_id, [cand_b])

    # Build payload for Generation A
    payload_a = make_valid_return_payload(gen_a_id, [cand_a], tm_score=65.0)

    # Attempt to import Generation A's return results to Generation B route
    res = test_client.post(
        f"/api/property/{gen_b_id}/thermostability/import",
        json=payload_a,
    )
    assert res.status_code == 400
    detail = res.json()["detail"].lower()
    assert "job id mismatch" in detail or "unexpected candidate_id" in detail

    # Verify Generation B candidates were NOT modified
    status_res = test_client.get(f"/api/property/{gen_b_id}/status")
    assert status_res.status_code == 200
    cand_b_item = status_res.json()["items"][0]
    assert cand_b_item["thermostability"] is None


def test_15_repeated_import_behavior(test_client):
    """Test 15: Repeated valid imports for the same generation do not corrupt candidates or overwrite unrelated metrics."""
    gen_id = "gen_repeated_import"
    cand = make_candidate("cand_repeat_1")
    # Pre-set existing solubility metrics
    cand.property_predictions.solubility_score = 0.88
    cand.property_predictions.solubility_predictor = "netsolp_distilled:1.0.0"
    cand.property_predictions.solubility_provenance = {"status": "predicted", "model": "netsolp"}

    gen_resp = make_generation_response(gen_id, [cand])
    generation_service._generation_results[gen_id] = gen_resp

    payload_1 = make_valid_return_payload(gen_id, [cand], tm_score=70.0)
    res_1 = test_client.post(f"/api/property/{gen_id}/thermostability/import", json=payload_1)
    assert res_1.status_code == 200
    data_1 = res_1.json()
    assert data_1["items"][0]["thermostability"]["raw_score"] == 70.0
    assert data_1["items"][0]["solubility"]["raw_score"] == 0.88

    # Repeated import with updated score
    payload_2 = make_valid_return_payload(gen_id, [cand], tm_score=72.5)
    res_2 = test_client.post(f"/api/property/{gen_id}/thermostability/import", json=payload_2)
    assert res_2.status_code == 200
    data_2 = res_2.json()
    assert data_2["items"][0]["thermostability"]["raw_score"] == 72.5
    # Verify existing solubility metrics remain completely intact
    assert data_2["items"][0]["solubility"]["raw_score"] == 0.88
    assert data_2["items"][0]["solubility"]["predictor_name"] == "netsolp_distilled"
    # Overall status should now be completed (both evaluated)
    assert data_2["items"][0]["overall_status"] == "completed"
