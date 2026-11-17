"""Provenance recording for NetSolP property predictions."""

from __future__ import annotations

from dataclasses import dataclass, asdict
from datetime import datetime, timezone
import hashlib
import sys
from typing import Any, Dict, List, Optional


@dataclass
class NetSolPProvenance:
    """Structured provenance metadata for NetSolP predictions."""

    predictor_name: str
    predictor_version: str
    model_variant: str
    checkpoint_filenames: List[str]
    checkpoint_sha256: Dict[str, str]
    esm_backbone_identity: Optional[str]
    execution_device: str
    python_version: str
    timestamp_utc: str
    sequence_sha256: str
    runner_version: str
    runner_type: str
    upstream_revision: str
    metadata: Dict[str, Any]

    @classmethod
    def create(
        cls,
        sequence: str,
        predictor_name: str = "NetSolP",
        predictor_version: str = "1.0.0-scaffold",
        model_variant: str = "ESM1b",
        checkpoint_filenames: Optional[List[str]] = None,
        checkpoint_sha256: Optional[Dict[str, str]] = None,
        esm_backbone_identity: Optional[str] = None,
        execution_device: str = "cpu",
        runner_version: str = "scaffold-unverified-upstream",
        runner_type: str = "mock",
        upstream_revision: str = "tvinet/NetSolP-1.0@PredictionServer",
        extra_metadata: Optional[Dict[str, Any]] = None,
    ) -> NetSolPProvenance:
        seq_hash = hashlib.sha256(sequence.encode("utf-8")).hexdigest()
        now_iso = datetime.now(timezone.utc).isoformat()
        py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"

        if esm_backbone_identity is None:
            if model_variant == "ESM1b":
                esm_backbone_identity = "esm1b_t33_650M_UR50S"
            elif model_variant == "ESM12":
                esm_backbone_identity = "esm12_t12_85M_UR50S"
            elif model_variant == "Distilled":
                esm_backbone_identity = "esm1b_t33_650M_UR50S_distilled"
            else:
                esm_backbone_identity = "unknown_esm_backbone"

        return cls(
            predictor_name=predictor_name,
            predictor_version=predictor_version,
            model_variant=model_variant,
            checkpoint_filenames=checkpoint_filenames or [],
            checkpoint_sha256=checkpoint_sha256 or {},
            esm_backbone_identity=esm_backbone_identity,
            execution_device=execution_device,
            python_version=py_ver,
            timestamp_utc=now_iso,
            sequence_sha256=seq_hash,
            runner_version=runner_version,
            runner_type=runner_type,
            upstream_revision=upstream_revision,
            metadata=extra_metadata or {},
        )

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
