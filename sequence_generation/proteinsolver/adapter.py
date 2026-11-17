"""Main adapter coordinating input conversion, inference, and candidate extraction for ProteinSolver."""

from typing import List, Optional

from input_processing.models import ProcessedStructureResult
from backend.schemas.candidate import CandidateRecord
from sequence_generation.proteinsolver.config import ProteinSolverConfig
from sequence_generation.proteinsolver.models import (
    ProteinSolverInputGraph,
    ProteinSolverInferenceResult,
)
from sequence_generation.proteinsolver.input_converter import ProteinSolverInputConverter
from sequence_generation.proteinsolver.model_loader import ProteinSolverModelLoader
from sequence_generation.proteinsolver.inference import ProteinSolverInferenceEngine
from sequence_generation.proteinsolver.candidate_converter import ProteinSolverCandidateConverter


class ProteinSolverAdapter:
    """
    High-level adapter executing ProteinSolver candidate sequence generation
    conditioned on target structures parsed and validated in Phase 2.
    """

    def __init__(self, config: Optional[ProteinSolverConfig] = None):
        self.config = config or ProteinSolverConfig()
        if not self.config.use_mock and self.config.checkpoint_path is None:
            from sequence_generation.common.checkpoint_resolution import resolve_checkpoint_path
            self.config.checkpoint_path = resolve_checkpoint_path("proteinsolver", None)
        self.model = ProteinSolverModelLoader.load_model(self.config)
        self.engine = ProteinSolverInferenceEngine(self.model, self.config)

    @property
    def model_name(self) -> str:
        return "proteinsolver"

    def prepare_input(
        self,
        structure_result: ProcessedStructureResult,
        fixed_positions: Optional[List[int]] = None
    ) -> ProteinSolverInputGraph:
        """
        Transforms Phase 2 ProcessedStructureResult into a ProteinSolver contact graph.
        """
        return ProteinSolverInputConverter.convert_structure(
            structure_result=structure_result,
            cutoff_distance=self.config.cutoff_distance,
            fixed_positions=fixed_positions
        )

    def generate_candidates(
        self,
        structure_result: ProcessedStructureResult,
        fixed_positions: Optional[List[int]] = None
    ) -> List[CandidateRecord]:
        """
        Executes end-to-end sequence design for the given protein structure.
        
        Args:
            structure_result: Validated ProcessedStructureResult from Phase 2.
            fixed_positions: Optional list of residues to fix to native identity.
            
        Returns:
            List of CandidateRecord instances conforming to the shared candidate schema.
        """
        # 1. Convert structural coordinates to contact graph
        input_graph = self.prepare_input(structure_result, fixed_positions=fixed_positions)

        # 2. Run inference / candidate sampling
        inference_result = self.engine.sample_candidates(input_graph)

        # 3. Convert generated candidates into unified CandidateRecord objects
        candidate_records = ProteinSolverCandidateConverter.convert_results(
            inference_result=inference_result,
            input_graph=input_graph
        )

        return candidate_records
