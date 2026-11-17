"""Unified Inverse-Folding Orchestrator coordinating ProteinSolver, ProteinMPNN, and ESM-IF1."""
import logging
import time
from typing import List, Dict, Optional, Any, Callable

from input_processing.models import ProcessedStructureResult
from sequence_generation.common.base_adapter import BaseInverseFoldingAdapter
from sequence_generation.common.checkpoint_resolution import resolve_checkpoint_path
from sequence_generation.common.wrappers import (
    ProteinSolverWrapper,
    ProteinMPNNWrapper,
    ESMIF1Wrapper,
)
from orchestration.exceptions import (
    InvalidModelSelectionError,
    OrchestrationError,
)
from orchestration.models import (
    ModelExecutionResult,
    OrchestrationConfig,
    OrchestrationResult,
)

logger = logging.getLogger(__name__)

CANONICAL_MODELS = ("proteinsolver", "proteinmpnn", "esmif1")


class UnifiedInverseFoldingOrchestrator:
    """
    Coordinates multi-model sequence generation across canonical inverse-folding models.
    
    Adheres to the architectural contracts established in Phase 3D.1 and Phase 3D.2:
    - Lazy model loading: weights are only deserialized when a selected model is compatible.
    - Sequential execution: models execute one at a time to prevent host RAM exhaustion.
    - Incompatibility vs Failure: distinguishes coordinate mismatches from runtime errors.
    - Provenance preservation: retains model-specific scores and audit metadata without
      deduplication or premature cross-model aggregation (reserved for Phase 3D.4).
    """

    def __init__(
        self,
        adapters: Optional[Dict[str, BaseInverseFoldingAdapter]] = None,
        adapter_factories: Optional[Dict[str, Callable[[str], BaseInverseFoldingAdapter]]] = None,
        device: str = "cpu",
    ):
        """
        Initializes the orchestrator.
        
        Args:
            adapters: Optional pre-instantiated adapters keyed by canonical model identifier.
                      Enables dependency injection for testing and mocked inference.
            adapter_factories: Optional factory callables creating adapters lazily on demand.
            device: Default compute device ('cpu' or 'cuda') for execution.
        """
        self.device = device
        self._adapters: Dict[str, BaseInverseFoldingAdapter] = dict(adapters or {})
        self._adapter_factories: Dict[str, Callable[[str], BaseInverseFoldingAdapter]] = dict(
            adapter_factories or {}
        )

    @classmethod
    def get_canonical_models(cls) -> List[str]:
        """Returns the list of supported canonical model identifiers."""
        return list(CANONICAL_MODELS)

    def validate_model_selection(self, selected_models: Optional[List[str]]) -> List[str]:
        """
        Validates and normalizes the requested list of model identifiers.
        
        Args:
            selected_models: List of model names, or None to execute all canonical models.
            
        Returns:
            Normalized list of canonical model identifiers with duplicates removed,
            preserving first-seen ordering.
            
        Raises:
            InvalidModelSelectionError: If the selection is empty or contains unrecognized models.
        """
        if selected_models is None:
            return list(CANONICAL_MODELS)

        if not selected_models:
            raise InvalidModelSelectionError(
                "Model selection list cannot be empty. Specify at least one canonical model.",
                {"canonical_models": list(CANONICAL_MODELS)},
            )

        unknown_models = [m for m in selected_models if m not in CANONICAL_MODELS]
        if unknown_models:
            raise InvalidModelSelectionError(
                f"Unknown model identifier(s): {unknown_models}. "
                f"Supported canonical models are: {list(CANONICAL_MODELS)}",
                {
                    "unknown_models": unknown_models,
                    "canonical_models": list(CANONICAL_MODELS),
                },
            )

        # Deduplicate while strictly preserving original ordering
        return list(dict.fromkeys(selected_models))

    def get_adapter(self, model_name: str) -> BaseInverseFoldingAdapter:
        """
        Retrieves or lazily instantiates the adapter for the given canonical model name.
        
        Args:
            model_name: Canonical model identifier ('proteinsolver', 'proteinmpnn', 'esmif1').
            
        Returns:
            BaseInverseFoldingAdapter instance.
            
        Raises:
            InvalidModelSelectionError: If model_name is not canonical.
        """
        if model_name not in CANONICAL_MODELS:
            raise InvalidModelSelectionError(
                f"Cannot get adapter for non-canonical model '{model_name}'.",
                {"requested_model": model_name, "canonical_models": list(CANONICAL_MODELS)},
            )

        if model_name not in self._adapters:
            # Check for custom factory injection
            if model_name in self._adapter_factories:
                self._adapters[model_name] = self._adapter_factories[model_name](self.device)
            elif model_name == "proteinsolver":
                self._adapters[model_name] = ProteinSolverWrapper(device=self.device)
            elif model_name == "proteinmpnn":
                self._adapters[model_name] = ProteinMPNNWrapper(device=self.device)
            elif model_name == "esmif1":
                self._adapters[model_name] = ESMIF1Wrapper(device=self.device)

        return self._adapters[model_name]

    def is_model_loaded(self, model_name: str) -> bool:
        """Checks if the underlying weights for a canonical model are currently loaded in memory."""
        if model_name not in self._adapters:
            return False
        return self._adapters[model_name].is_loaded()

    def run(
        self,
        structure: ProcessedStructureResult,
        selected_models: Optional[List[str]] = None,
        num_candidates: Optional[int] = None,
        temperature: Optional[float] = None,
        random_seed: Optional[int] = None,
        device: Optional[str] = None,
        fixed_positions: Optional[List[int]] = None,
        model_options: Optional[Dict[str, Dict[str, Any]]] = None,
        config: Optional[OrchestrationConfig] = None,
    ) -> OrchestrationResult:
        """
        Executes inverse folding sequentially across the selected models.
        
        Args:
            structure: Phase 2 validated protein structure.
            selected_models: List of model identifiers to run. Defaults to all canonical models.
            num_candidates: Number of candidates requested per model (overrides config).
            temperature: Softmax sampling temperature (overrides config).
            random_seed: Random seed for reproducibility (overrides config).
            device: Compute device ('cpu' or 'cuda') for this execution.
            fixed_positions: 0-indexed residue positions to preserve.
            model_options: Per-model specific parameter overrides keyed by model name.
            config: Optional OrchestrationConfig supplying default execution parameters.
            
        Returns:
            OrchestrationResult containing detailed outcomes for every evaluated model.
            
        Raises:
            ValueError: If structure is None.
            InvalidModelSelectionError: If selected_models is invalid.
        """
        if structure is None:
            raise ValueError("A valid ProcessedStructureResult must be provided for orchestration.")

        cfg = config or OrchestrationConfig()
        effective_num_candidates = num_candidates if num_candidates is not None else cfg.num_candidates_per_model
        effective_temperature = temperature if temperature is not None else cfg.temperature
        effective_seed = random_seed if random_seed is not None else cfg.random_seed
        effective_device = device if device is not None else (self.device or cfg.device)
        effective_fixed_positions = fixed_positions if fixed_positions is not None else cfg.fixed_positions
        effective_model_options = dict(cfg.model_options)
        if model_options:
            for m_key, m_val in model_options.items():
                effective_model_options.setdefault(m_key, {}).update(m_val)

        models_to_run = self.validate_model_selection(selected_models)
        start_time = time.perf_counter()

        generation_config_snapshot = {
            "num_candidates_per_model": effective_num_candidates,
            "temperature": effective_temperature,
            "random_seed": effective_seed,
            "device": effective_device,
            "fixed_positions": effective_fixed_positions,
            "model_options": effective_model_options,
        }

        model_results: Dict[str, ModelExecutionResult] = {}

        # Strictly sequential execution to control memory usage
        for model_name in models_to_run:
            m_start = time.perf_counter()
            adapter = self.get_adapter(model_name)
            opts = effective_model_options.get(model_name, {})

            if "checkpoint_path" in opts and hasattr(adapter, "config"):
                adapter.config.checkpoint_path = resolve_checkpoint_path(
                    model_name, opts["checkpoint_path"]
                )

            params_snapshot = {
                "num_candidates": effective_num_candidates,
                "temperature": effective_temperature,
                "random_seed": effective_seed,
                "fixed_positions": effective_fixed_positions,
                **opts,
            }

            try:
                # 1. Check compatibility BEFORE loading model weights
                is_compat = adapter.is_compatible(structure)
                if not is_compat:
                    compat_details = (
                        f"Structure '{structure.structure_id}' is incompatible with {model_name} "
                        f"backbone coordinate or sequence length requirements."
                    )
                    logger.warning(
                        "Model '%s' rejected structure '%s' as incompatible.",
                        model_name,
                        structure.structure_id,
                    )
                    m_duration = time.perf_counter() - m_start
                    model_results[model_name] = ModelExecutionResult(
                        model_name=model_name,
                        status="incompatible",
                        is_compatible=False,
                        compatibility_details=compat_details,
                        model_loaded=adapter.is_loaded(),
                        num_candidates_requested=effective_num_candidates,
                        num_candidates_generated=0,
                        candidates=[],
                        execution_time_seconds=m_duration,
                        generation_parameters=params_snapshot,
                    )
                    continue

                # 2. Lazy loading: load weights only if compatible and not yet loaded
                if not adapter.is_loaded():
                    logger.info("Lazily loading weights for model '%s' on %s", model_name, effective_device)
                    adapter.load_model(device=effective_device)

                # 3. Generate candidate sequences
                candidates = adapter.generate_candidates(
                    structure=structure,
                    num_candidates=effective_num_candidates,
                    temperature=effective_temperature,
                    random_seed=effective_seed,
                    fixed_positions=effective_fixed_positions,
                    **opts,
                )

                m_duration = time.perf_counter() - m_start
                model_results[model_name] = ModelExecutionResult(
                    model_name=model_name,
                    status="success",
                    is_compatible=True,
                    compatibility_details=None,
                    model_loaded=adapter.is_loaded(),
                    num_candidates_requested=effective_num_candidates,
                    num_candidates_generated=len(candidates),
                    candidates=candidates,
                    execution_time_seconds=m_duration,
                    generation_parameters=params_snapshot,
                )
                logger.info(
                    "Model '%s' generated %d candidates in %.3fs",
                    model_name,
                    len(candidates),
                    m_duration,
                )

            except Exception as exc:
                m_duration = time.perf_counter() - m_start
                logger.error(
                    "Execution failed for model '%s': %s: %s",
                    model_name,
                    type(exc).__name__,
                    str(exc),
                )
                model_results[model_name] = ModelExecutionResult(
                    model_name=model_name,
                    status="failed",
                    is_compatible=True,
                    compatibility_details=None,
                    model_loaded=adapter.is_loaded(),
                    num_candidates_requested=effective_num_candidates,
                    num_candidates_generated=0,
                    candidates=[],
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                    execution_time_seconds=m_duration,
                    generation_parameters=params_snapshot,
                )

        total_duration = time.perf_counter() - start_time
        num_success = sum(1 for r in model_results.values() if r.status == "success")
        total_generated = sum(r.num_candidates_generated for r in model_results.values())

        if num_success == len(models_to_run):
            overall_status = "success"
        elif num_success > 0:
            overall_status = "partial_success"
        else:
            overall_status = "failed"

        return OrchestrationResult(
            structure_id=structure.structure_id,
            selected_models=models_to_run,
            overall_status=overall_status,
            total_candidates_generated=total_generated,
            model_results=model_results,
            generation_config=generation_config_snapshot,
            total_duration_seconds=total_duration,
        )
