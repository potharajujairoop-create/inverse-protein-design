"""Configuration dataclass for the ProteinSolver generation adapter."""

from typing import Optional, Literal
from pydantic import BaseModel, Field


class ProteinSolverConfig(BaseModel):
    """
    Runtime configuration settings for the ProteinSolver model and inference.
    Default parameters conform directly to official ProteinSolver specifications:
    Reference: proteinsolver/models/proteinnet.py & notebooks/30_design_dashboard.ipynb
    """
    checkpoint_path: Optional[str] = Field(
        None,
        description="Path to local pretrained model checkpoint (.pt or .state file)"
    )
    device: Literal["cpu", "cuda"] = Field(
        "cpu",
        description="Execution compute device ('cpu' or 'cuda')"
    )
    cutoff_distance: float = Field(
        12.0,
        gt=4.0,
        le=20.0,
        description="Cα-Cα contact cutoff distance in Angstroms (official default: 12.0 Å)"
    )
    temperature: float = Field(
        1.0,
        gt=0.01,
        le=5.0,
        description="Softmax temperature for candidate sequence sampling (official default: 1.0)"
    )
    value_selection_strategy: Literal["multinomial", "map"] = Field(
        "multinomial",
        description="Official residue selection strategy: 'multinomial' (stochastic sampling) or 'map' (greedy argmax)"
    )
    random_position: bool = Field(
        False,
        description="If True, select next unmasking position randomly; if False, select by maximum confidence (official default: False)"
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

    # Official network architecture dimensions
    x_input_size: int = Field(21, description="Input node vocabulary size (20 amino acids + 1 mask)")
    adj_input_size: int = Field(2, description="Edge feature dimension: [norm_cart_dist, norm_seq_dist]")
    hidden_size: int = Field(128, description="Hidden layer dimension (official: 128)")
    output_size: int = Field(20, description="Output projection vocabulary size (20 canonical amino acids)")
