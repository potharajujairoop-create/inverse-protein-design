"""Unit tests for DGIF candidate provenance models."""
import pytest

from dgif_guided_generation.models import DGIFProvenanceRecord
from backend.schemas.candidate import ModelProvenanceRecord


def test_dgif_provenance_record_creation():
    """DGIFProvenanceRecord correctly stores all audit metadata."""
    rec = DGIFProvenanceRecord(
        guidance_objective="both",
        thermostability_weight=1.5,
        solubility_weight=2.0,
        step_size=0.08,
        num_iterations=2,
        kl_scale=0.5,
        temperature=0.8,
        random_seed=999,
        device="cpu",
        structure_id="1L2Y_A",
        is_mock=False,
        discriminator_metadata={
            "thermo_checkpoint": "/checkpoints/thermo.pt",
            "thermo_dataset": "Megascale",
            "sol_checkpoint": "/checkpoints/sol.pt",
            "sol_dataset": "Khurana",
        },
        raw_score=-1.54,
    )

    assert rec.model_name == "esmif1"
    assert rec.generation_type == "dgif_guided"
    assert rec.guidance_objective == "both"
    assert rec.is_mock is False
    assert rec.raw_score == -1.54


def test_dgif_provenance_conversion_to_shared_schema():
    """DGIFProvenanceRecord converts cleanly to project standard ModelProvenanceRecord."""
    rec = DGIFProvenanceRecord(
        guidance_objective="thermostability",
        thermostability_weight=2.0,
        solubility_weight=0.0,
        step_size=0.1,
        num_iterations=2,
        kl_scale=0.5,
        temperature=1.0,
        random_seed=42,
        device="cpu",
        structure_id="1L2Y_A",
        is_mock=True,
        discriminator_metadata={"is_mock": True},
        raw_score=-1.75,
    )

    shared_rec = rec.to_model_provenance_record()

    assert isinstance(shared_rec, ModelProvenanceRecord)
    assert shared_rec.model_name == "esmif1"
    assert shared_rec.generation_type == "dgif_guided"
    assert shared_rec.raw_score == -1.75
    assert shared_rec.generation_parameters["guidance_objective"] == "thermostability"
    assert shared_rec.generation_parameters["is_mock"] is True
    assert shared_rec.generation_parameters["thermostability_weight"] == 2.0
    assert shared_rec.generation_parameters["solubility_weight"] == 0.0
