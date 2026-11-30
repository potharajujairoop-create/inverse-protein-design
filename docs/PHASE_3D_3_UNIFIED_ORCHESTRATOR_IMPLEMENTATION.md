# Phase 3D.3 — Unified Inverse-Folding Orchestrator Implementation

## 1. Executive Summary

Phase 3D.3 implements the **Unified Inverse-Folding Orchestrator** for the Comparative and Discriminator-Guided Inverse Protein Design (IPDP-2) pipeline. Building upon the Phase 3D.1 architectural audit and the Phase 3D.2 standardized adapter wrappers (`ProteinSolverWrapper`, `ProteinMPNNWrapper`, and `ESMIF1Wrapper`), the orchestrator coordinates multi-model sequence generation across the three canonical inverse-folding models through a single, consistent interface.

The implementation strictly satisfies the architectural principles established in Phase 3D.1:
- **Lazy loading:** Neural network weights and model checkpoints are only loaded into memory when a selected model is validated as compatible with the input structure.
- **Strictly sequential execution:** Models execute one at a time to prevent host memory exhaustion (particularly important given the 1.7 GB ESM-IF1 checkpoint).
- **Distinction between incompatibility and failure:** Structural coordinate mismatches are caught before model loading and marked as `incompatible`, while runtime errors during generation are caught and marked as `failed`.
- **Fault isolation:** An error in one model never halts the execution of subsequent models.
- **Provenance preservation without premature deduplication:** Per-model candidate lists, raw native scores, and full provenance records are preserved without cross-model score normalization or candidate merging. Candidate deduplication and multi-model aggregation are strictly reserved for Phase 3D.4.

---

## 2. Canonical Model Identifiers

The orchestrator recognizes three canonical inverse-folding model identifiers:
```python
CANONICAL_MODELS = ("proteinsolver", "proteinmpnn", "esmif1")
```

Any request specifying an unrecognized identifier raises `InvalidModelSelectionError` with actionable diagnostic details. Empty selection lists are explicitly rejected. If `selected_models=None`, the orchestrator defaults to executing all three canonical models in standard order. If duplicate models are requested, they are normalized preserving first-seen order.

---

## 3. Architecture & File Structure

The orchestration layer is organized as follows:

```
orchestration/
├── __init__.py           # Public exports: orchestrator, models, exceptions
├── orchestrator.py       # UnifiedInverseFoldingOrchestrator class
├── models.py             # ModelExecutionResult, OrchestrationConfig, OrchestrationResult
└── exceptions.py         # OrchestrationError, InvalidModelSelectionError, AllModelsFailedError

tests/orchestration/
├── __init__.py
├── test_model_selection.py  # Model selection, validation, normalization, error tests
├── test_compatibility.py    # Backbone compatibility checks & pre-load rejection
├── test_execution.py        # Sequential execution, option forwarding, candidate provenance
├── test_error_handling.py   # Fault isolation, exception capture, edge cases
└── test_lazy_loading.py     # Deferred initialization, memory safety, caching
```

---

## 4. Component Details

### 4.1 Orchestrator Core (`orchestration/orchestrator.py`)

`UnifiedInverseFoldingOrchestrator` provides the top-level execution interface:

```python
class UnifiedInverseFoldingOrchestrator:
    def __init__(
        self,
        adapters: Optional[Dict[str, BaseInverseFoldingAdapter]] = None,
        adapter_factories: Optional[Dict[str, Callable[[str], BaseInverseFoldingAdapter]]] = None,
        device: str = "cpu",
    ): ...
```

#### Key Capabilities:
1. **Dependency Injection & Testing Support:** Accepts pre-instantiated adapters or lazy adapter factories, allowing deterministic unit testing without requiring GPU hardware or 1.7 GB model weight files.
2. **Lazy Registry:** Default wrappers (`ProteinSolverWrapper`, `ProteinMPNNWrapper`, `ESMIF1Wrapper`) are instantiated only when their model is requested and validated.
3. **Model Selection Validation (`validate_model_selection`):** Validates and normalizes model lists, rejecting invalid names and deduplicating while preserving order.
4. **Execution Pipeline (`run`):**
   - Validates input `ProcessedStructureResult`.
   - Iterates sequentially through requested models.
   - Evaluates `adapter.is_compatible(structure)`.
     - If incompatible: logs warning, creates `ModelExecutionResult(status="incompatible", is_compatible=False, ...)`, and skips loading.
     - If compatible: checks `adapter.is_loaded()`, loads weights via `adapter.load_model(device)` if needed, and executes `adapter.generate_candidates(...)`.
   - Captures runtime exceptions per model: logs error and creates `ModelExecutionResult(status="failed", error_type=..., error_message=...)`.
   - Computes overall status:
     - `"success"`: all requested models completed successfully.
     - `"partial_success"`: at least one model succeeded and at least one model failed or was incompatible.
     - `"failed"`: no model succeeded.
   - Returns typed `OrchestrationResult`.

### 4.2 Data Schemas (`orchestration/models.py`)

#### `ModelExecutionResult`
Detailed per-model execution outcome:
- `model_name`: Canonical identifier (`proteinsolver`, `proteinmpnn`, `esmif1`).
- `status`: `"success"`, `"incompatible"`, or `"failed"`.
- `is_compatible`: Boolean indicating backbone compatibility.
- `compatibility_details`: Diagnostic message if rejected.
- `model_loaded`: Whether weights are currently resident in memory.
- `num_candidates_requested`: Integer count requested.
- `num_candidates_generated`: Integer count successfully generated.
- `candidates`: List of `CandidateRecord` instances adhering to the unified schema.
- `error_type` / `error_message`: Captured exception diagnostics if failed.
- `execution_time_seconds`: Wall-clock duration for model check, loading, and sampling.
- `generation_parameters`: Snapshot of parameters supplied to the model.

#### `OrchestrationConfig`
Typed configuration for multi-model runs:
- `num_candidates_per_model`: Default 10.
- `temperature`: Softmax sampling temperature (default 1.0).
- `random_seed`: Seed for reproducible generation (default 42).
- `device`: Compute device (`cpu` or `cuda`, default `cpu`).
- `fixed_positions`: Optional list of 0-indexed residue positions to preserve.
- `model_options`: Per-model dictionary of specific parameter overrides.

#### `OrchestrationResult`
Consolidated orchestration report:
- `structure_id`: Target structure identifier.
- `selected_models`: List of models evaluated in execution order.
- `overall_status`: `"success"`, `"partial_success"`, or `"failed"`.
- `total_candidates_generated`: Aggregate count across all models.
- `model_results`: Dictionary mapping canonical model name to `ModelExecutionResult`.
- `generation_config`: Snapshot of parameters used during orchestration.
- `total_duration_seconds`: Total wall-clock time.
- `timestamp`: UTC ISO 8601 completion timestamp.
- Helper properties: `successful_models`, `failed_models`, `incompatible_models`, `all_candidates`.

### 4.3 Exceptions (`orchestration/exceptions.py`)

- `OrchestrationError`: Base exception with `message` and `details` dictionary.
- `InvalidModelSelectionError`: Raised on empty or unknown model names.
- `AllModelsFailedError`: Base exception for complete orchestration failure.

---

## 5. Strict Scope Boundaries (Preserved for Phase 3D.4)

In accordance with project architecture and Phase 3D boundaries:
1. **No Candidate Deduplication:** Candidate sequences generated by different models are kept completely distinct within their respective `ModelExecutionResult.candidates` lists. If two models generate the exact same amino acid sequence, both records remain separate with `occurrence_count=1`. Sequence deduplication, identity clustering, and occurrence tracking are strictly reserved for Phase 3D.4.
2. **No Unscientific Score Aggregation:** Model scores (`proteinsolver` pseudo-perplexity, `proteinmpnn` NLL loss, `esmif1` log-likelihood and perplexity) have fundamentally different mathematical definitions. The orchestrator preserves each score in its model's `model_scores` and `ModelProvenanceRecord` without performing unscientific cross-model comparisons or synthetic score merging.
3. **No Downstream Tasks:** Pareto optimization, DGIF guidance, property prediction (thermostability, solubility), and AlphaFold structural validation are not invoked in Phase 3D.3.

---

## 6. Verification and Test Results

The orchestration layer is verified by 25 new automated unit tests:
- `tests/orchestration/test_model_selection.py` (8 tests): Canonical models constant, default selection, single model selection, custom ordering preservation, deduplication of duplicate selections, empty selection rejection, unknown model rejection, unknown adapter rejection.
- `tests/orchestration/test_compatibility.py` (3 tests): Full compatibility success, mixed compatibility partial success with pre-load rejection, all-incompatible failure.
- `tests/orchestration/test_execution.py` (5 tests): Sequential order preservation, parameter forwarding, model-specific options isolation, candidate provenance retention without deduplication, OrchestrationConfig support.
- `tests/orchestration/test_error_handling.py` (5 tests): Fault isolation (failure in model 1 does not halt model 2), model loading failure isolation, all-models failure status, unsupported parameter error capture, None structure rejection.
- `tests/orchestration/test_lazy_loading.py` (4 tests): Zero loading on initialization, unselected models never instantiated, model caching across multiple runs, incompatible structure preventing weight loading.

### Full Project Regression Suite:
```
tests/input_processing/ ................................ [ 17%]
tests/orchestration/ ................................... [ 30%]
tests/sequence_generation/common/ ...................... [ 45%]
tests/sequence_generation/esmif1/ ...................... [ 85%]
tests/sequence_generation/proteinmpnn/ ................. [ 90%]
tests/sequence_generation/proteinsolver/ ............... [100%]

===================== 186 passed, 266 warnings in 29.12s ======================
```
- Total test count: **186 passed, 0 failed**.
- Existing regression tests (161 tests): 100% passing.
- New orchestration tests (25 tests): 100% passing.
