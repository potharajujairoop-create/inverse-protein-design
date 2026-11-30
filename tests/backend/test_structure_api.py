"""Comprehensive integration tests for Structure Intake and Preprocessing API."""

import io
import os
import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.services.structure_service import structure_service


@pytest.fixture(autouse=True)
def reset_service_registry():
    """Ensure in-memory structure registry is pristine before each test."""
    structure_service.clear()
    yield
    structure_service.clear()


@pytest.fixture
def client():
    """Test client instance for the FastAPI backend application."""
    return TestClient(app)


REAL_1L2Y_PATH = os.path.join("sample_data", "1L2Y.pdb")
REAL_1UBQ_PATH = os.path.join("sample_data", "targets", "1ubq.pdb")
REAL_1CRN_PATH = os.path.join("sample_data", "targets", "1crn.pdb")


def test_upload_valid_1l2y_pdb(client):
    """Verifies successful upload, model parsing, and chain discovery for authentic 1L2Y."""
    assert os.path.exists(REAL_1L2Y_PATH), f"Target {REAL_1L2Y_PATH} missing"
    with open(REAL_1L2Y_PATH, "rb") as f:
        file_bytes = f.read()

    response = client.post(
        "/api/structure/upload",
        files={"file": ("1L2Y.pdb", file_bytes, "application/octet-stream")},
    )
    assert response.status_code == 201
    data = response.json()
    assert "structure_id" in data
    assert data["structure_id"].startswith("struct_")
    assert data["filename"] == "1L2Y.pdb"
    assert data["available_chains"] == ["A"]
    assert data["model_count"] == 38  # 1L2Y NMR ensemble has 38 models
    assert data["total_residues"] == 20
    assert "successfully" in data["message"].lower()


def test_upload_empty_file_rejected(client):
    """Verifies that an empty PDB upload is rejected with HTTP 400."""
    response = client.post(
        "/api/structure/upload",
        files={"file": ("empty.pdb", b"", "application/octet-stream")},
    )
    assert response.status_code == 400
    assert "empty" in response.json()["detail"].lower()


def test_upload_malformed_pdb_content_rejected(client):
    """Verifies that non-PDB arbitrary text content is rejected with HTTP 400."""
    garbage_bytes = b"This is not a PDB file.\nJust random invalid text content.\n"
    response = client.post(
        "/api/structure/upload",
        files={"file": ("corrupt.pdb", garbage_bytes, "application/octet-stream")},
    )
    assert response.status_code == 400
    detail = response.json()["detail"].lower()
    assert "error" in detail or "failed" in detail or "parsing" in detail or "no protein residues" in detail


def test_upload_unsupported_file_extension(client):
    """Verifies that non-.pdb file extensions are rejected with HTTP 400."""
    # Test .txt
    res_txt = client.post(
        "/api/structure/upload",
        files={"file": ("sequence.txt", b"ATOM      1  N   ALA A   1      0.000   0.000   0.000", "text/plain")},
    )
    assert res_txt.status_code == 400
    assert "only .pdb files are supported" in res_txt.json()["detail"].lower()

    # Test .cif
    res_cif = client.post(
        "/api/structure/upload",
        files={"file": ("structure.cif", b"data_1L2Y\n#\n", "text/plain")},
    )
    assert res_cif.status_code == 400
    assert "only .pdb files are supported" in res_cif.json()["detail"].lower()


def test_upload_oversized_file_rejected_413(client):
    """Verifies that an upload larger than 10 MB is rejected with HTTP 413."""
    # 10 MB limit + 512 KB
    oversized_bytes = b"HEADER    OVERSIZED\n" + (b"ATOM  " * (1024 * 1024 * 2))
    assert len(oversized_bytes) > 10 * 1024 * 1024

    response = client.post(
        "/api/structure/upload",
        files={"file": ("oversized.pdb", oversized_bytes, "application/octet-stream")},
    )
    assert response.status_code == 413
    assert "exceeds" in response.json()["detail"].lower()
    # Confirm no orphan file was left in upload_dir
    files_in_dir = os.listdir(structure_service.upload_dir)
    assert not any("oversized" in f for f in files_in_dir)


def test_upload_path_traversal_filename_safe(client):
    """Verifies that path traversal filenames like '../../traversal.pdb' are safely neutralized."""
    with open(REAL_1L2Y_PATH, "rb") as f:
        file_bytes = f.read()

    response = client.post(
        "/api/structure/upload",
        files={"file": ("../../traversal.pdb", file_bytes, "application/octet-stream")},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["filename"] == "traversal.pdb"
    assert ".." not in data["filename"]
    # Check that traversal.pdb was NOT created in root or parent directories
    assert not os.path.exists("traversal.pdb")
    assert not os.path.exists(os.path.join("..", "traversal.pdb"))
    assert not os.path.exists(os.path.join("tmp", "traversal.pdb"))
    # Verify file is stored as struct_*.pdb inside upload_dir
    struct_id = data["structure_id"]
    expected_path = os.path.join(structure_service.upload_dir, f"{struct_id}.pdb")
    assert os.path.exists(expected_path)


def test_get_chains_endpoint_success(client):
    """Verifies GET /api/structure/{id}/chains returns chain summaries."""
    with open(REAL_1L2Y_PATH, "rb") as f:
        file_bytes = f.read()

    upload_res = client.post(
        "/api/structure/upload",
        files={"file": ("1L2Y.pdb", file_bytes, "application/octet-stream")},
    )
    assert upload_res.status_code == 201
    struct_id = upload_res.json()["structure_id"]

    chains_res = client.get(f"/api/structure/{struct_id}/chains")
    assert chains_res.status_code == 200
    data = chains_res.json()
    assert data["structure_id"] == struct_id
    assert data["available_chains"] == ["A"]
    assert len(data["chains"]) == 1
    chain_a = data["chains"][0]
    assert chain_a["chain_id"] == "A"
    assert chain_a["sequence_length"] == 20
    assert chain_a["num_residues"] == 20
    assert chain_a["has_missing_backbone"] is False
    assert chain_a["first_residue_index"] == 1
    assert chain_a["last_residue_index"] == 20


def test_get_chains_nonexistent_structure_returns_404(client):
    """Verifies GET /api/structure/{id}/chains returns 404 for unknown structure."""
    response = client.get("/api/structure/nonexistent_struct_99999/chains")
    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


def test_process_structure_success(client):
    """Verifies POST /api/structure/{id}/process runs canonical preprocessing pipeline."""
    with open(REAL_1L2Y_PATH, "rb") as f:
        file_bytes = f.read()

    upload_res = client.post(
        "/api/structure/upload",
        files={"file": ("1L2Y.pdb", file_bytes, "application/octet-stream")},
    )
    struct_id = upload_res.json()["structure_id"]

    # Process chain A of model 0
    process_res = client.post(
        f"/api/structure/{struct_id}/process",
        json={"selected_chain_id": "A", "model_index": 0},
    )
    assert process_res.status_code == 200
    data = process_res.json()

    assert data["selected_chain"] == "A"
    assert data["extracted_sequence"] == "NLYIQWLKDGGPSSGRPPPS"
    assert data["sequence_length"] == 20
    assert data["validation_status"] in ["PASSED", "WARNINGS"]
    assert len(data["backbone_coordinates"]["CA"]) == 20
    assert len(data["residue_mappings"]) == 20
    assert data["proteinsolver_compatible"] is True
    assert data["proteinmpnn_compatible"] is True
    assert data["esmif1_compatible"] is True

    # Security check: verify no server filesystem paths are exposed
    assert data["input_filename"] == "1L2Y.pdb"
    assert not os.path.isabs(data["input_filename"])
    assert ":\\" not in data["input_filename"]
    assert "tmp" not in data["input_filename"]

    # Internal check: verify service retains absolute path in internal cache
    internal_res = structure_service.get_internal_processed_result(struct_id)
    assert os.path.isabs(internal_res.input_filename)


def test_process_structure_default_auto_chain(client):
    """Verifies POST /api/structure/{id}/process auto-selects single chain if None provided."""
    with open(REAL_1L2Y_PATH, "rb") as f:
        file_bytes = f.read()

    upload_res = client.post(
        "/api/structure/upload",
        files={"file": ("1L2Y.pdb", file_bytes, "application/octet-stream")},
    )
    struct_id = upload_res.json()["structure_id"]

    # Omit selected_chain_id to test default single-chain auto-selection
    process_res = client.post(
        f"/api/structure/{struct_id}/process",
        json={},
    )
    assert process_res.status_code == 200
    data = process_res.json()
    assert data["selected_chain"] == "A"
    assert data["sequence_length"] == 20
    assert data["input_filename"] == "1L2Y.pdb"


def test_process_structure_invalid_chain_rejected(client):
    """Verifies POST /api/structure/{id}/process rejects a non-existent chain with 400."""
    with open(REAL_1L2Y_PATH, "rb") as f:
        file_bytes = f.read()

    upload_res = client.post(
        "/api/structure/upload",
        files={"file": ("1L2Y.pdb", file_bytes, "application/octet-stream")},
    )
    struct_id = upload_res.json()["structure_id"]

    process_res = client.post(
        f"/api/structure/{struct_id}/process",
        json={"selected_chain_id": "Z", "model_index": 0},
    )
    assert process_res.status_code == 400
    assert "not found" in process_res.json()["detail"].lower()


def test_process_structure_invalid_model_index_rejected_400(client):
    """Verifies that invalid model indices (e.g. 999 or -1) return HTTP 400."""
    with open(REAL_1L2Y_PATH, "rb") as f:
        file_bytes = f.read()

    upload_res = client.post(
        "/api/structure/upload",
        files={"file": ("1L2Y.pdb", file_bytes, "application/octet-stream")},
    )
    assert upload_res.status_code == 201
    struct_id = upload_res.json()["structure_id"]

    # Test out-of-range model index (1L2Y has 38 models, indices 0..37)
    res_high = client.post(
        f"/api/structure/{struct_id}/process",
        json={"selected_chain_id": "A", "model_index": 999},
    )
    assert res_high.status_code == 400
    assert "out of range" in res_high.json()["detail"].lower()

    # Test negative model index
    res_neg = client.post(
        f"/api/structure/{struct_id}/process",
        json={"selected_chain_id": "A", "model_index": -1},
    )
    assert res_neg.status_code == 400
    assert "out of range" in res_neg.json()["detail"].lower()


def test_upload_and_process_structurally_fragmented_pdb(client):
    """Verifies that a validly formatted but structurally incomplete PDB reports validation failure accurately."""
    # MET residue missing CA atom
    fragmented_pdb_text = (
        "HEADER    FRAGMENTED TEST PDB                     01-JAN-26   XXXX              \n"
        "ATOM      1  N   MET A   1       0.000   0.000   0.000  1.00 20.00           N  \n"
        "ATOM      2  C   MET A   1       2.400   0.000   0.000  1.00 20.00           C  \n"
        "ATOM      3  O   MET A   1       2.400   1.200   0.000  1.00 20.00           O  \n"
        "TER       4      MET A   1                                                      \n"
        "END\n"
    )
    upload_res = client.post(
        "/api/structure/upload",
        files={"file": ("fragmented.pdb", fragmented_pdb_text.encode("utf-8"), "application/octet-stream")},
    )
    assert upload_res.status_code == 201
    struct_id = upload_res.json()["structure_id"]

    process_res = client.post(
        f"/api/structure/{struct_id}/process",
        json={"selected_chain_id": "A", "model_index": 0},
    )
    assert process_res.status_code == 200
    data = process_res.json()
    assert data["validation_status"] == "FAILED"
    assert data["proteinsolver_compatible"] is False
    assert data["proteinmpnn_compatible"] is False
    assert data["esmif1_compatible"] is False
    assert any("MISSING_CA" in err for err in data["validation_errors"])
    # Verify no absolute paths exposed
    assert data["input_filename"] == "fragmented.pdb"
    assert not os.path.isabs(data["input_filename"])


def test_process_nonexistent_structure_returns_404(client):
    """Verifies POST /api/structure/{id}/process returns 404 for unknown structure ID."""
    response = client.post(
        "/api/structure/struct_unknown_12345/process",
        json={"selected_chain_id": "A"},
    )
    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


def test_get_processed_structure_caching_and_lifecycle(client):
    """Verifies GET /api/structure/{id}/processed 404 before process and 200 after process."""
    with open(REAL_1L2Y_PATH, "rb") as f:
        file_bytes = f.read()

    upload_res = client.post(
        "/api/structure/upload",
        files={"file": ("1L2Y.pdb", file_bytes, "application/octet-stream")},
    )
    struct_id = upload_res.json()["structure_id"]

    # Before processing: should return 404
    get_before = client.get(f"/api/structure/{struct_id}/processed")
    assert get_before.status_code == 404
    assert "not been processed yet" in get_before.json()["detail"].lower()

    # Now execute processing
    proc_res = client.post(
        f"/api/structure/{struct_id}/process",
        json={"selected_chain_id": "A", "model_index": 0},
    )
    assert proc_res.status_code == 200

    # After processing: should return cached result matching proc_res
    get_after = client.get(f"/api/structure/{struct_id}/processed")
    assert get_after.status_code == 200
    assert get_after.json()["extracted_sequence"] == "NLYIQWLKDGGPSSGRPPPS"
    assert get_after.json()["sequence_length"] == 20

    # Verify input_filename is sanitized
    assert get_after.json()["input_filename"] == "1L2Y.pdb"
    assert not os.path.isabs(get_after.json()["input_filename"])
    assert ":\\" not in get_after.json()["input_filename"]


def test_get_processed_nonexistent_structure_returns_404(client):
    """Verifies GET /api/structure/{id}/processed returns 404 for unknown structure ID."""
    response = client.get("/api/structure/struct_unknown_99999/processed")
    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


def test_cors_preflight_and_response_headers(client):
    """Verifies that CORS middleware returns allowed origin headers for frontend origins."""
    allowed_origin = "http://localhost:5173"

    # Preflight OPTIONS request
    preflight_res = client.options(
        "/api/structure/upload",
        headers={
            "Origin": allowed_origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert preflight_res.status_code == 200
    assert preflight_res.headers.get("access-control-allow-origin") == allowed_origin
    assert "POST" in preflight_res.headers.get("access-control-allow-methods", "")

    # Normal GET with Origin header
    health_res = client.get("/health", headers={"Origin": allowed_origin})
    assert health_res.status_code == 200
    assert health_res.headers.get("access-control-allow-origin") == allowed_origin


def test_health_check_endpoint_regression(client):
    """Verifies /health endpoint remains functional."""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "ipdp-2-api"
    assert data["version"] == "1.0.0"


def test_evaluation_api_regression(client):
    """Verifies existing evaluation endpoint POST /api/evaluation/sequence remains operational."""
    payload = {
        "sequence": "NLYIQWLKDGGPSSGRPPPS",
        "candidate_id": "test_regression_001",
        "reference_sequence": "NLYIQWLKDGGPSSGRPPPS",
        "reference_sequence_id": "1L2Y",
    }
    response = client.post("/api/evaluation/sequence", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["candidate_id"] == "test_regression_001"
    assert data["validation_status"] == "valid"


def test_upload_and_process_1ubq_and_1crn(client):
    """Verifies multi-target support on real 1UBQ and 1CRN structures."""
    for target_path, expected_len, expected_seq_start in [
        (REAL_1UBQ_PATH, 76, "MQIFV"),
        (REAL_1CRN_PATH, 46, "TTCCPS"),
    ]:
        if not os.path.exists(target_path):
            continue
        with open(target_path, "rb") as f:
            b = f.read()
        up_res = client.post(
            "/api/structure/upload",
            files={"file": (os.path.basename(target_path), b, "application/octet-stream")},
        )
        assert up_res.status_code == 201
        sid = up_res.json()["structure_id"]
        assert "A" in up_res.json()["available_chains"]

        # Process
        pr_res = client.post(
            f"/api/structure/{sid}/process",
            json={"selected_chain_id": "A", "model_index": 0},
        )
        assert pr_res.status_code == 200
        pr_data = pr_res.json()
        assert pr_data["sequence_length"] == expected_len
        assert pr_data["extracted_sequence"].startswith(expected_seq_start)
        assert not os.path.isabs(pr_data["input_filename"])
