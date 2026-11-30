"""Tests for FastAPI candidate evaluation endpoints (Feature G)."""
import pytest
from fastapi.testclient import TestClient
from backend.main import app


@pytest.fixture
def client():
    return TestClient(app)


def test_health_check_endpoint(client):
    """Verifies that the root health check endpoint returns 200 OK."""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "ipdp-2-api"


def test_evaluate_single_sequence_endpoint(client):
    """Verifies POST /api/evaluation/sequence endpoint."""
    payload = {
        "sequence": "NLYIQWLKDGGPSSGRPPPS",
        "candidate_id": "cand_api_001",
        "reference_sequence": "NLYIQWLKDGGPSSGRPPPS",
        "reference_sequence_id": "1L2Y",
    }
    response = client.post("/api/evaluation/sequence", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["candidate_id"] == "cand_api_001"
    assert data["validation_status"] == "valid"
    assert data["physicochemical_properties"]["status"] == "calculated"
    assert data["physicochemical_properties"]["molecular_weight_da"] is not None
    assert data["alignment"]["sequence_identity"] == 1.0

    eval_id = data["evaluation_id"]

    # Test retrieval by evaluation_id
    get_res = client.get(f"/api/evaluation/evaluations/{eval_id}")
    assert get_res.status_code == 200
    assert get_res.json()["candidate_id"] == "cand_api_001"


def test_evaluate_batch_endpoint(client):
    """Verifies POST /api/evaluation/batch endpoint."""
    payload = {
        "candidates": [
            "NLYIQWLKDGGPSSGRPPPS",
            "NLYAQWLKDGGPSSGRPPPS",
        ],
        "reference_sequence": "NLYIQWLKDGGPSSGRPPPS",
        "structure_id": "1L2Y",
        "selected_chain": "A",
    }
    response = client.post("/api/evaluation/batch", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["total_candidates"] == 2
    assert data["valid_candidates"] == 2
    assert data["unique_candidates"] == 2
    assert len(data["evaluations"]) == 2
    assert len(data["position_wise_frequencies"]) == 20

    batch_id = data["batch_id"]

    # Test retrieval by batch_id
    batch_get = client.get(f"/api/evaluation/runs/{batch_id}")
    assert batch_get.status_code == 200
    assert batch_get.json()["batch_id"] == batch_id


def test_composition_statistics_endpoint(client):
    """Verifies POST /api/evaluation/composition endpoint."""
    payload = {
        "sequences": ["AAA", "AAC", "AAG"],
        "reference_sequence": "AAA",
    }
    response = client.post("/api/evaluation/composition", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert data["total_candidates"] == 3
    assert data["unique_candidates"] == 3
    assert data["collection_diversity"] is not None
    assert len(data["position_wise_frequencies"]) == 3


def test_not_found_handling(client):
    """Verifies that non-existent IDs return 404 Not Found."""
    res_batch = client.get("/api/evaluation/runs/non_existent_batch_id")
    assert res_batch.status_code == 404

    res_eval = client.get("/api/evaluation/evaluations/non_existent_eval_id")
    assert res_eval.status_code == 404
