"""Structured capability declarations for inverse-folding model adapters."""
from typing import List
from pydantic import BaseModel, Field


class ModelCapabilities(BaseModel):
    """
    Explicit specification of an inverse-folding model's operational capabilities,
    input requirements, and supported scoring metrics.
    """

    model_name: str = Field(
        ...,
        description="Canonical model identifier ('proteinsolver', 'proteinmpnn', 'esmif1')"
    )
    supports_fixed_positions: bool = Field(
        ...,
        description="True if the model can fix specific residues to native identities during design"
    )
    supports_temperature: bool = Field(
        ...,
        description="True if the model supports softmax temperature scaling for stochastic sampling"
    )
    supports_random_seed: bool = Field(
        ...,
        description="True if the model supports deterministic generation via random seed"
    )
    supports_greedy_generation: bool = Field(
        ...,
        description="True if the model supports greedy / MAP argmax generation"
    )
    supports_scoring: bool = Field(
        ...,
        description="True if the model exposes a public standalone sequence-scoring interface"
    )
    supports_batch_generation: bool = Field(
        ...,
        description="True if multiple candidate sequences can be sampled in a single execution call"
    )
    supports_cpu: bool = Field(
        True,
        description="True if the model runs and is verified on CPU"
    )
    supports_cuda: bool = Field(
        False,
        description="True only if CUDA execution is verified on actual hardware (False for CPU-only audits)"
    )
    required_backbone_atoms: List[str] = Field(
        ...,
        description="List of required atomic coordinates (e.g. ['CA'], ['N', 'CA', 'C', 'O'], ['N', 'CA', 'C'])"
    )
    coordinate_format: str = Field(
        ...,
        description="Dimensional shape description of coordinate array, e.g. '[L, 3]', '[L, 4, 3]', '[L, 3, 3]'"
    )
    native_score_names: List[str] = Field(
        ...,
        description="Names of native score metrics returned by the model"
    )
