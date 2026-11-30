"""Tests for S4PRED secondary structure prediction API endpoints."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app

client = TestClient(app)


def test_s4pred_status_endpoint():
    """Verifies that GET /api/evaluation/secondary-structure/status returns valid status."""
    res = client.get("/api/evaluation/secondary-structure/status")
    assert res.status_code == 200
    data = res.json()
    assert data["model_name"] == "S4PRED-AWD-GRU-Ensemble"
    assert data["is_loaded"] is True
    assert "cpu" in data["device"].lower()


def test_predict_single_sequence_endpoint():
    """Verifies POST /api/evaluation/secondary-structure/sequence."""
    payload = {
        "sequence": "NLYIQWLKDGGPSSGRPPPS",
        "candidate_id": "api_test_cand_1",
        "source_models": ["esmif1"],
    }
    res = client.post("/api/evaluation/secondary-structure/sequence", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "calculated"
    assert data["candidate_id"] == "api_test_cand_1"
    assert data["sequence_length"] == 20
    assert len(data["predicted_states"]) == 20
    assert len(data["residue_predictions"]) == 20
    assert data["source_models"] == ["esmif1"]
    assert 0 <= data["mean_confidence"] <= 9


def test_predict_single_sequence_endpoint_with_psea():
    """Verifies POST /api/evaluation/secondary-structure/sequence with P-SEA target comparison."""
    payload = {
        "sequence": "NLYIQWLKDGGPSSGRPPPS",
        "candidate_id": "api_test_cand_psea",
        "target_pdb_path": "sample_data/1L2Y.pdb",
        "chain_id": "A",
    }
    res = client.post("/api/evaluation/secondary-structure/sequence", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "calculated"
    assert data["target_comparison"] is not None
    assert data["target_comparison"]["q3_target_agreement"] is not None
    assert data["target_comparison"]["comparable_residues"] == 20


def test_predict_batch_endpoint():
    """Verifies POST /api/evaluation/secondary-structure/batch."""
    payload = {
        "candidates": [
            {"candidate_id": "c1", "sequence": "NLYIQWLKDGGPSSGRPPPS", "source_models": ["proteinsolver"]},
            {"candidate_id": "c2", "sequence": "EAAAKEAAAKEAAAKEAAAK", "source_models": ["proteinmpnn"]},
        ]
    }
    res = client.post("/api/evaluation/secondary-structure/batch", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["total_candidates"] == 2
    assert data["successful_predictions"] == 2
    assert len(data["predictions"]) == 2


def test_evaluate_sequence_with_secondary_structure_flag():
    """Verifies that POST /api/evaluation/sequence can optionally compute secondary structure."""
    payload = {
        "sequence": "NLYIQWLKDGGPSSGRPPPS",
        "candidate_id": "combined_test_cand",
        "predict_secondary_structure": True,
    }
    res = client.post("/api/evaluation/sequence", json=payload)
    assert res.status_code == 200
    data = res.json()
    assert data["validation_status"] == "valid"
    assert data["secondary_structure"] is not None
    assert data["secondary_structure"]["status"] == "calculated"
    assert len(data["secondary_structure"]["predicted_states"]) == 20
