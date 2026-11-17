"""Main adapter coordinating input conversion, inference, and candidate extraction for ProteinMPNN."""

from typing import List, Optional

from input_processing.models import ProcessedStructureResult
from backend.schemas.candidate import CandidateRecord
from sequence_generation.proteinmpnn.config import ProteinMPNNConfig
from sequence_generation.proteinmpnn.models import (
    ProteinMPNNInputTensors,
    ProteinMPNNInferenceResult,
)
from sequence_generation.proteinmpnn.input_converter import ProteinMPNNInputConverter
from sequence_generation.proteinmpnn.model_loader import ProteinMPNNModelLoader
from sequence_generation.proteinmpnn.inference import ProteinMPNNInferenceEngine
from sequence_generation.proteinmpnn.candidate_converter import ProteinMPNNCandidateConverter


class ProteinMPNNAdapter:
    """
    High-level adapter executing ProteinMPNN candidate sequence generation
    conditioned on target structures parsed and validated in Phase 2.
    """

    def __init__(self, config: Optional[ProteinMPNNConfig] = None):
        self.config = config or ProteinMPNNConfig()
        if not self.config.use_mock and self.config.checkpoint_path is None:
            from sequence_generation.common.checkpoint_resolution import resolve_checkpoint_path
            self.config.checkpoint_path = resolve_checkpoint_path("proteinmpnn", None)
        self.model = ProteinMPNNModelLoader.load_model(self.config)
        self.engine = ProteinMPNNInferenceEngine(self.model, self.config)

    @property
    def model_name(self) -> str:
        return "proteinmpnn"

    def prepare_input(
        self,
        structure_result: ProcessedStructureResult,
        fixed_positions: Optional[List[int]] = None,
    ) -> ProteinMPNNInputTensors:
        """
        Transforms Phase 2 ProcessedStructureResult into ProteinMPNN tensor inputs.
        """
        return ProteinMPNNInputConverter.convert_structure(
            structure_result=structure_result,
            fixed_positions=fixed_positions,
            ca_only=self.config.ca_only,
        )

    def generate_candidates(
        self,
        structure_result: ProcessedStructureResult,
        fixed_positions: Optional[List[int]] = None,
    ) -> List[CandidateRecord]:
        """
        Executes end-to-end sequence design for the given protein structure.

        Args:
            structure_result: Validated ProcessedStructureResult from Phase 2.
            fixed_positions: Optional list of residues to fix to native identity.

        Returns:
            List of CandidateRecord instances conforming to the shared candidate schema.
        """
        # 1. Convert structural coordinates to ProteinMPNN tensors
        input_tensors = self.prepare_input(structure_result, fixed_positions=fixed_positions)

        # 2. Run inference / sequence sampling
        inference_result = self.engine.sample_candidates(input_tensors)

        # 3. Convert generated candidates into unified CandidateRecord objects
        candidate_records = ProteinMPNNCandidateConverter.convert_results(
            inference_result=inference_result,
            input_tensors=input_tensors,
        )

        return candidate_records
