"""Configuration dataclass for the ProteinSolver generation adapter."""

from typing import Optional, Literal
from pydantic import BaseModel, Field


class ProteinSolverConfig(BaseModel):
    """Runtime configuration settings for the ProteinSolver model and inference."""
    checkpoint_path: Optional[str] = Field(
        None,
        description="Path to local pretrained model checkpoint (.pt or .pth file)"
    )
    device: Literal["cpu", "cuda"] = Field(
        "cpu",
        description="Execution compute device ('cpu' or 'cuda')"
    )
    cutoff_distance: float = Field(
        12.0,
        gt=4.0,
        le=20.0,
        description="Cα-Cα contact cutoff distance in Angstroms"
    )
    temperature: float = Field(
        0.2,
        gt=0.01,
        le=5.0,
        description="Softmax temperature for candidate sequence sampling"
    )
    sampling_strategy: Literal["iterative", "parallel"] = Field(
        "iterative",
        description="Sampling method: 'iterative' (CSP stepwise unmasking) or 'parallel' (single forward pass)"
    )
    random_seed: Optional[int] = Field(
        42,
        description="Random seed for reproducibility"
    )
    use_mock: bool = Field(
        False,
        description="If True, uses deterministic mock inference instead of requiring checkpoint weights"
    )
    num_candidates: int = Field(
        10,
        ge=1,
        le=100,
        description="Number of candidate sequences to sample per run"
    )
