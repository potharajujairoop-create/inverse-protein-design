"""Configuration models and checkpoint contracts for DGIF guidance."""
from typing import Optional, Literal
from pydantic import BaseModel, Field, model_validator

from dgif_guided_generation.exceptions import InvalidGuidanceConfigError


class DiscriminatorCheckpointMetadata(BaseModel):
    """
    Contract defining expected metadata and integrity parameters for a discriminator checkpoint.
    
    Prevents silent fallback to random weights and verifies checkpoint compatibility.
    """
    property_name: Literal["thermostability", "solubility"] = Field(
        ...,
        description="Target physicochemical property predicted by this discriminator"
    )
    checkpoint_path: str = Field(
        ...,
        description="Absolute or relative filesystem path to the PyTorch .pt/.ckpt file"
    )
    sha256_hash: Optional[str] = Field(
        None,
        description="Optional SHA-256 cryptographic digest for file integrity verification"
    )
    file_size_bytes: Optional[int] = Field(
        None,
        description="Expected file size in bytes for preliminary integrity check"
    )
    input_dim: int = Field(
        512,
        gt=0,
        description="Expected input representation dimension (e.g. 512 for ESM-IF1 decoder hidden states)"
    )
    hidden_dim: int = Field(
        512,
        gt=0,
        description="Hidden layer dimension for the 2-layer MLP architecture"
    )
    training_dataset: Optional[str] = Field(
        None,
        description="Source experimental training dataset name (e.g. 'Megascale', 'Khurana')"
    )
    target_metric: Optional[str] = Field(
        None,
        description="Experimental target label definition (e.g. 'ddG_classification', 'solubility_binary')"
    )
    is_mock: bool = Field(
        False,
        description="Strict audit flag: True ONLY if this represents synthetic/test double weights"
    )


class DGIFGuidanceConfig(BaseModel):
    """
    Configuration governing multi-property discriminator guidance.
    
    Validates objective selections, property weights, sampling hyperparameters,
    and mock mode safety boundaries.
    """
    objective: Literal["thermostability", "solubility", "both"] = Field(
        "both",
        description="Target design objective: single property ('thermostability', 'solubility') or joint ('both')"
    )
    thermostability_weight: float = Field(
        1.0,
        ge=0.0,
        le=10.0,
        description="Guidance loss weighting coefficient beta_thermo"
    )
    solubility_weight: float = Field(
        1.0,
        ge=0.0,
        le=10.0,
        description="Guidance loss weighting coefficient beta_sol"
    )
    step_size: float = Field(
        0.1,
        gt=0.0,
        le=1.0,
        description="Guidance gradient step size alpha"
    )
    num_iterations: int = Field(
        2,
        ge=1,
        le=10,
        description="Number of gradient update iterations K per decoding step"
    )
    kl_scale: float = Field(
        0.5,
        ge=0.0,
        le=5.0,
        description="Kullback-Leibler divergence regularizer scale lambda_KL"
    )
    temperature: float = Field(
        1.0,
        gt=0.01,
        le=2.0,
        description="Softmax sampling temperature (> 0.0)"
    )
    num_candidates: int = Field(
        10,
        ge=1,
        le=100,
        description="Number of guided candidate sequences to sample"
    )
    random_seed: Optional[int] = Field(
        42,
        description="Random seed for reproducible stochastic generation"
    )
    device: str = Field(
        "cpu",
        description="Compute device ('cpu' or 'cuda')"
    )
    use_mock_discriminators: bool = Field(
        False,
        description="Explicit safety flag allowing deterministic mock discriminators for offline unit tests. "
                    "When False, real checkpoints must be provided."
    )

    @model_validator(mode="after")
    def validate_objective_weights(self) -> "DGIFGuidanceConfig":
        """Ensures active objective has non-zero guidance weight and inactive objectives are zeroed."""
        if self.objective == "thermostability":
            if self.thermostability_weight <= 0.0:
                raise InvalidGuidanceConfigError(
                    "Objective is 'thermostability' but thermostability_weight is <= 0.0.",
                    {"objective": self.objective, "thermostability_weight": self.thermostability_weight}
                )
            self.solubility_weight = 0.0

        elif self.objective == "solubility":
            if self.solubility_weight <= 0.0:
                raise InvalidGuidanceConfigError(
                    "Objective is 'solubility' but solubility_weight is <= 0.0.",
                    {"objective": self.objective, "solubility_weight": self.solubility_weight}
                )
            self.thermostability_weight = 0.0

        elif self.objective == "both":
            if self.thermostability_weight <= 0.0 or self.solubility_weight <= 0.0:
                raise InvalidGuidanceConfigError(
                    "Objective is 'both' but one or both property weights are <= 0.0.",
                    {
                        "objective": self.objective,
                        "thermostability_weight": self.thermostability_weight,
                        "solubility_weight": self.solubility_weight,
                    }
                )

        return self
