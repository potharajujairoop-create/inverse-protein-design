"""Configuration schema and validation for the ESM-IF1 adapter."""

from typing import Optional, Literal
from pydantic import BaseModel, Field, field_validator


class ESMIF1Config(BaseModel):
    """Configuration settings for ESM-IF1 inverse folding sequence generation."""

    # Model and checkpoint identifiers
    model_name: str = Field(
        default="esm_if1_gvp4_t16_142M_UR50",
        description="Official model architecture name identifier"
    )
    checkpoint_path: Optional[str] = Field(
        default=None,
        description="Filesystem path to the official pretrained .pt checkpoint"
    )
    
    # Execution device
    device: Literal["cpu", "cuda"] = Field(
        default="cpu",
        description="Target compute device ('cpu' or 'cuda')"
    )
    
    # Generation parameters
    temperature: float = Field(
        default=1.0,
        description="Softmax sampling temperature (> 0.0). Lower values increase recovery; higher values increase diversity."
    )
    num_sequences: int = Field(
        default=1,
        description="Number of candidate sequences to sample"
    )
    random_seed: Optional[int] = Field(
        default=42,
        description="Random seed for reproducible autoregressive generation"
    )
    max_length: Optional[int] = Field(
        default=1024,
        description="Maximum supported sequence length"
    )
    
    # Missing-coordinate & span masking policy
    enable_span_masking: bool = Field(
        default=False,
        description="If True, residues missing all N, CA, C coordinates are masked to np.inf instead of raising an error"
    )
    
    # Scoring configuration
    score_mode: Literal["withcoord", "fullseq"] = Field(
        default="withcoord",
        description="Metric used as primary candidate score: 'withcoord' (structured positions only) or 'fullseq' (all positions)"
    )
    
    # Test double / mock flag
    use_mock: bool = Field(
        default=False,
        description="Enable deterministic mock model for offline development and testing without weights"
    )

    # Audited architectural reference constants
    gvp_layers: int = Field(default=4, description="Number of GVP-GNN message passing layers")
    gvp_node_dims: tuple[int, int] = Field(default=(1024, 256), description="GVP node scalar and vector dimensions")
    gvp_edge_dims: tuple[int, int] = Field(default=(64, 32), description="GVP edge scalar and vector dimensions")
    k_neighbors: int = Field(default=30, description="Nearest neighbors in 3D contact graph")
    encoder_layers: int = Field(default=8, description="Transformer structural encoder layers")
    decoder_layers: int = Field(default=8, description="Transformer autoregressive decoder layers")
    embed_dim: int = Field(default=512, description="Hidden embedding dimension")
    attention_heads: int = Field(default=8, description="Multi-head attention count")
    encoder_ffn_dim: int = Field(default=2048, description="Encoder feed-forward dimension")
    decoder_ffn_dim: int = Field(default=2048, description="Decoder feed-forward dimension")

    @field_validator("temperature")
    @classmethod
    def validate_temperature(cls, v: float) -> float:
        if v <= 0.0:
            raise ValueError(f"Temperature must be positive, got {v}")
        return v

    @field_validator("num_sequences")
    @classmethod
    def validate_num_sequences(cls, v: int) -> int:
        if v < 1:
            raise ValueError(f"num_sequences must be at least 1, got {v}")
        return v
