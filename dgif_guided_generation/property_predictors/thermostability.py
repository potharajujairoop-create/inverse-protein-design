"""Thermostability discriminator architecture for DGIF guidance."""
import torch
import torch.nn as nn
from typing import Optional

from dgif_guided_generation.config import DiscriminatorCheckpointMetadata
from dgif_guided_generation.property_predictors.base import BasePropertyDiscriminator


class ThermostabilityDiscriminator(BasePropertyDiscriminator):
    """
    Thermostability discriminator evaluating folding stability propensity.
    
    Architecture aligns with the official ESM-IF1-DG reference RegressionHead:
        Linear(512, 512) -> ReLU -> Linear(512, 1)
    State dict keys:
        'hidden.weight', 'hidden.bias', 'mlp.weight', 'mlp.bias'
    """
    CANONICAL_PROPERTY = "thermostability"

    def __init__(
        self,
        metadata: DiscriminatorCheckpointMetadata,
        input_dim: int = 512,
        hidden_dim: int = 512,
    ):
        super().__init__(metadata)
        self.input_dim = input_dim
        self.hidden_dim = hidden_dim
        self.output_dim = 1
        self.hidden = nn.Linear(input_dim, hidden_dim)
        self.relu = nn.ReLU()
        self.mlp = nn.Linear(hidden_dim, 1)

    @property
    def fc1(self) -> nn.Linear:
        """Backward-compatibility alias pointing to self.hidden."""
        return self.hidden

    @property
    def fc2(self) -> nn.Linear:
        """Backward-compatibility alias pointing to self.mlp."""
        return self.mlp

    @property
    def property_name(self) -> str:
        return "thermostability"

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        Differentiable forward pass.
        
        Args:
            x: Input feature tensor [..., input_dim].
            
        Returns:
            Scalar stability logit tensor [..., 1].
        """
        if x.shape[-1] != self.input_dim:
            raise ValueError(
                f"ThermostabilityDiscriminator input feature dim ({x.shape[-1]}) does not match expected ({self.input_dim})."
            )
        if not torch.all(torch.isfinite(x)):
            raise ValueError("ThermostabilityDiscriminator input contains non-finite values (NaN or Inf).")
        return self.mlp(self.relu(self.hidden(x)))

