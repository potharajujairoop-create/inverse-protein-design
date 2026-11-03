"""Configuration dataclass for the ProteinMPNN generation adapter."""

from typing import Optional, Literal
from pydantic import BaseModel, Field


class ProteinMPNNConfig(BaseModel):
    """
    Runtime configuration settings for the ProteinMPNN model and inference engine.
    Default parameters conform directly to official ProteinMPNN specifications:
    Reference: Dauparas et al., Science 378, 49-56 (2022).
    """

    checkpoint_path: Optional[str] = Field(
        None,
        description="Path to local pretrained model weights checkpoint (.pt file)"
    )
    model_name: str = Field(
        "v_48_020",
        description="Official ProteinMPNN model identifier (e.g. 'v_48_020', 'v_48_002', 'v_48_010', 'v_48_030')"
    )
    device: Literal["cpu", "cuda"] = Field(
        "cpu",
        description="Execution compute device ('cpu' or 'cuda')"
    )
    temperature: float = Field(
        1.0,
        gt=0.01,
        le=5.0,
        description="Sampling temperature for autoregressive decoding (official default: 1.0)"
    )
    sampling_strategy: Literal["stochastic", "map"] = Field(
        "stochastic",
        description="Sequence sampling strategy: 'stochastic' (multinomial sampling) or 'map' (greedy argmax)"
    )
    num_sequences: int = Field(
        10,
        ge=1,
        le=100,
        description="Number of candidate sequences to sample per structure"
    )
    random_seed: Optional[int] = Field(
        42,
        description="Random seed for deterministic decoding order and sampling"
    )
    use_mock: bool = Field(
        False,
        description="If True, uses deterministic mock inference without requiring checkpoint weights"
    )

    # Official network architecture hyperparameters
    hidden_dim: int = Field(128, description="Hidden layer dimension (official: 128)")
    num_encoder_layers: int = Field(3, description="Number of message-passing encoder layers (official: 3)")
    num_decoder_layers: int = Field(3, description="Number of message-passing decoder layers (official: 3)")
    k_neighbors: int = Field(48, description="Number of nearest neighbors in spatial contact graph (official: 48)")
    ca_only: bool = Field(False, description="If True, use Cα-only architecture and features instead of full backbone")
    backbone_noise: float = Field(0.00, ge=0.0, le=0.5, description="Gaussian noise added to backbone coordinates during inference")
