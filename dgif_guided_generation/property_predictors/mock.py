"""Deterministic mock property discriminator for offline testing and verification."""
from typing import Literal
import torch
import torch.nn as nn

from dgif_guided_generation.config import DiscriminatorCheckpointMetadata
from dgif_guided_generation.property_predictors.base import BasePropertyDiscriminator


class MockPropertyDiscriminator(BasePropertyDiscriminator):
    """
    Explicit test double implementing property discrimination for offline tests.
    
    Adheres strictly to scientific safety standards:
    - Guaranteed audit traceability: is_mock is always True.
    - Fully differentiable forward pass enabling gradient flow testing.
    - Deterministic initialization with seeded synthetic parameters.
    - Cannot be presented as real biological predictions.
    """

    def __init__(
        self,
        property_name: Literal["thermostability", "solubility"] = "thermostability",
        input_dim: int = 512,
        hidden_dim: int = 64,
        output_dim: int = 1,
        seed: int = 42,
    ):
        metadata = DiscriminatorCheckpointMetadata(
            property_name=property_name,
            checkpoint_path="mock://synthetic_in_memory",
            input_dim=input_dim,
            hidden_dim=hidden_dim,
            training_dataset="synthetic_test_double",
            target_metric="mock_synthetic_score",
            is_mock=True,
        )
        super().__init__(metadata)
        self._property_name = property_name
        self.input_dim = input_dim
        self.hidden_dim = hidden_dim
        self.output_dim = output_dim

        # Deterministic synthetic weight initialization for test reproducibility
        gen = torch.Generator().manual_seed(seed)
        self.fc1 = nn.Linear(input_dim, hidden_dim)
        self.fc2 = nn.Linear(hidden_dim, output_dim)

        with torch.no_grad():
            self.fc1.weight.copy_(torch.randn((hidden_dim, input_dim), generator=gen) * 0.05)
            self.fc1.bias.copy_(torch.zeros(hidden_dim))
            self.fc2.weight.copy_(torch.randn((output_dim, hidden_dim), generator=gen) * 0.05)
            self.fc2.bias.copy_(torch.zeros(output_dim))

        self.act = nn.Tanh()

    @property
    def property_name(self) -> str:
        return self._property_name

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        Differentiable forward pass for testing gradient propagation.
        
        Args:
            x: Input representation [..., input_dim].
            
        Returns:
            Scalar synthetic score [..., 1].
        """
        h = self.act(self.fc1(x))
        return self.fc2(h)
