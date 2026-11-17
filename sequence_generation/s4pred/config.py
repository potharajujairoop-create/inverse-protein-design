"""Configuration data models and parameters for S4PRED secondary structure prediction."""
from __future__ import annotations

from pathlib import Path
from typing import Optional
from pydantic import BaseModel, Field


class S4PREDConfig(BaseModel):
    """Configuration settings for S4PRED predictor initialization and execution."""
    checkpoint_dir: Optional[str] = Field(
        None,
        description="Path to directory containing weights_1.pt to weights_5.pt (defaults to canonical path)"
    )
    device: str = Field(
        "cpu",
        description="Target compute device ('cpu' or 'cuda')"
    )
    strict_validation: bool = Field(
        True,
        description="If True, strictly rejects sequences with non-canonical amino acid symbols"
    )
    threads: Optional[int] = Field(
        None,
        description="Number of CPU threads to allocate for PyTorch inference (None uses default)"
    )
    verify_checksums: bool = Field(
        True,
        description="If True, verifies SHA-256 hashes against manifest if present"
    )
