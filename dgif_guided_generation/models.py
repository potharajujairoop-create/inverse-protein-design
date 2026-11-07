"""Audit and provenance models for DGIF-guided candidate sequences."""
from datetime import datetime, timezone
from typing import Dict, Optional, Any, Literal
from pydantic import BaseModel, Field

from backend.schemas.candidate import ModelProvenanceRecord


class DGIFProvenanceRecord(BaseModel):
    """
    Detailed audit provenance record capturing all parameters, objectives,
    checkpoint identities, and mock flags for a DGIF generation event.
    """
    model_name: Literal["esmif1"] = Field(
        "esmif1",
        description="Base inverse-folding generative architecture"
    )
    generation_type: Literal["dgif_guided"] = Field(
        "dgif_guided",
        description="Design pathway indicating discriminator guidance was applied"
    )
    guidance_objective: Literal["thermostability", "solubility", "both"] = Field(
        ...,
        description="Selected design objective"
    )
    thermostability_weight: float = Field(
        ...,
        description="Weight coefficient beta_thermo applied during guidance"
    )
    solubility_weight: float = Field(
        ...,
        description="Weight coefficient beta_sol applied during guidance"
    )
    step_size: float = Field(
        ...,
        description="Gradient step size alpha"
    )
    num_iterations: int = Field(
        ...,
        description="Guidance update iterations per decoding step"
    )
    kl_scale: float = Field(
        ...,
        description="Kullback-Leibler divergence regularizer scale lambda_KL"
    )
    temperature: float = Field(
        ...,
        description="Softmax sampling temperature"
    )
    random_seed: Optional[int] = Field(
        None,
        description="Random seed for reproducibility"
    )
    device: str = Field(
        "cpu",
        description="Compute device used"
    )
    structure_id: str = Field(
        ...,
        description="Target backbone structure identifier"
    )
    is_mock: bool = Field(
        False,
        description="Audit flag indicating whether synthetic test doubles were used for guidance"
    )
    discriminator_metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="Metadata on checkpoints, SHA256 hashes, and training datasets of active discriminators"
    )
    raw_score: Optional[float] = Field(
        None,
        description="Primary native inverse-folding score (e.g. conditional log-likelihood)"
    )
    timestamp: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="ISO 8601 UTC timestamp of candidate generation"
    )

    def to_model_provenance_record(self) -> ModelProvenanceRecord:
        """
        Converts this DGIF provenance into the project's standard ModelProvenanceRecord.
        
        Preserves all guidance parameters, objective details, and audit metadata.
        """
        return ModelProvenanceRecord(
            model_name="esmif1",
            generation_type="dgif_guided",
            raw_score=self.raw_score,
            generation_parameters={
                "guidance_objective": self.guidance_objective,
                "thermostability_weight": self.thermostability_weight,
                "solubility_weight": self.solubility_weight,
                "step_size": self.step_size,
                "num_iterations": self.num_iterations,
                "kl_scale": self.kl_scale,
                "temperature": self.temperature,
                "random_seed": self.random_seed,
                "device": self.device,
                "structure_id": self.structure_id,
                "is_mock": self.is_mock,
                "discriminator_metadata": self.discriminator_metadata,
            },
            timestamp=self.timestamp,
        )
