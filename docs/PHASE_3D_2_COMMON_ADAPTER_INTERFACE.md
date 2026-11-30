# Phase 3D.2 — Common Inverse-Folding Adapter Interface Implementation Report

**Project:** Comparative and Discriminator-Guided Inverse Protein Design for Multi-Property Protein Optimization  
**Workspace:** `D:\IPDP-2`  
**Current Branch:** `feature/esmif1-adapter`  
**Expected HEAD Commit:** `da428478be8eba1fa4070e43e169851736ee8b16`  
**Date:** November 2026  
**Status:** IMPLEMENTED & VERIFIED (161/161 Tests Passing)  

---

## 1. Executive Summary

Phase 3D.2 establishes a standardized, extensible common adapter interface across all three inverse-folding model families (**ProteinSolver**, **ProteinMPNN**, and **ESM-IF1**) without modifying or destabilizing the existing underlying implementations.

By introducing an abstract base class (`BaseInverseFoldingAdapter`), explicit capability declarations (`ModelCapabilities`), unified request/response data types (`GenerationRequest`, `ScoringRequest`, `ScoringResult`), and three non-invasive lightweight wrappers (`ProteinSolverWrapper`, `ProteinMPNNWrapper`, `ESMIF1Wrapper`), Phase 3D.2 delivers:
- **Strict Lazy Loading:** Prevents premature model deserialization, ensuring large checkpoints (such as ESM-IF1's 1.70 GB weights) are only loaded into process RAM when explicitly invoked.
- **Unified Parameter Translation:** Maps standardized generation arguments (`num_candidates`, `temperature`, `random_seed`, `fixed_positions`) into model-specific configuration parameters (`num_sequences`, `cutoff_distance`, etc.).
- **Rigorous Capability Enforcement:** Rejects unsupported features (such as passing non-empty `fixed_positions` to ESM-IF1) via explicit `UnsupportedParameterError` rather than silent degradation.
- **Preservation of Native Scoring:** Maintains model-specific score isolation in `model_scores: Dict[str, Optional[float]]` without unscientific cross-model score flattening.
- **100% Test Pass Rate:** 27 new unit tests passed, and all 161 workspace regression tests passed with zero failures.

---

## 2. Shared Interface Architecture (`sequence_generation/common/`)

The common interface components reside under `sequence_generation/common/`:

```text
sequence_generation/common/
    __init__.py
    base_adapter.py            # BaseInverseFoldingAdapter abstract base class
    capabilities.py            # ModelCapabilities structured declaration
    adapter_types.py           # GenerationRequest, ScoringRequest, ScoringResult
    exceptions.py              # Common exception taxonomy
    wrappers/
        __init__.py
        proteinsolver_wrapper.py   # ProteinSolverWrapper
        proteinmpnn_wrapper.py     # ProteinMPNNWrapper
        esmif1_wrapper.py          # ESMIF1Wrapper
```

### 2.1 Abstract Base Class: `BaseInverseFoldingAdapter`

Defined in [`sequence_generation/common/base_adapter.py`](file:///D:/IPDP-2/sequence_generation/common/base_adapter.py):

```python
class BaseInverseFoldingAdapter(ABC):
    @property
    @abstractmethod
    def model_name(self) -> str: ...

    @property
    @abstractmethod
    def capabilities(self) -> ModelCapabilities: ...

    @abstractmethod
    def is_loaded(self) -> bool: ...

    @abstractmethod
    def load_model(self, device: Optional[str] = None) -> None: ...

    @abstractmethod
    def is_compatible(self, structure: ProcessedStructureResult) -> bool: ...

    @abstractmethod
    def generate_candidates(
        self,
        structure: ProcessedStructureResult,
        num_candidates: int = 10,
        temperature: float = 1.0,
        random_seed: Optional[int] = 42,
        fixed_positions: Optional[List[int]] = None,
        **model_options: Any,
    ) -> List[CandidateRecord]: ...

    def score_sequence(
        self,
        structure: ProcessedStructureResult,
        sequence: str,
    ) -> ScoringResult: ...
```

---

## 3. Capability Representation (`ModelCapabilities`)

The `ModelCapabilities` schema ([`sequence_generation/common/capabilities.py`](file:///D:/IPDP-2/sequence_generation/common/capabilities.py)) explicitly reflects the empirical implementation facts of each model:

| Capability Field | ProteinSolver | ProteinMPNN | ESM-IF1 | Architectural Rationale |
| :--- | :---: | :---: | :---: | :--- |
| `supports_fixed_positions` | **True** | **True** | **False** | ESM-IF1 adapter public API does not expose inpainting/fixed positions. |
| `supports_temperature` | **True** | **True** | **True** | All three models support softmax temperature scaling during sampling. |
| `supports_random_seed` | **True** | **True** | **True** | All three models support deterministic reproducible sampling with random seeds. |
| `supports_greedy_generation` | **True** | **True** | **False** | ProteinSolver supports `map`, ProteinMPNN supports `map`. ESM-IF1 public API is stochastic. |
| `supports_scoring` | **False** | **False** | **True** | ESM-IF1 provides official `score_sequence`; ProteinSolver/ProteinMPNN only score during generation. |
| `supports_batch_generation` | **True** | **True** | **True** | All three generate multiple candidate sequences in a single request. |
| `supports_cpu` | **True** | **True** | **True** | Verified and tested on CPU. |
| `supports_cuda` | **False** | **False** | **False** | CPU-only mandate honored; CUDA is unverified on physical GPU hardware. |
| `required_backbone_atoms` | `["CA"]` | `["N", "CA", "C", "O"]` | `["N", "CA", "C"]` | Exact atomic coordinate requirements for structure featurization. |
| `coordinate_format` | `"[L, 3]"` | `"[L, 4, 3]"` | `"[L, 3, 3]"` | Tensor / array shape dimensions. |
| `native_score_names` | `pseudo_perplexity`, `mean_log_prob` | `nll_score`, `sequence_recovery` | `ll_fullseq`, `ll_withcoord`, `perplexity` | Named metrics returned in candidate records or scoring results. |

---

## 4. Wrapper Mapping & Delegation Details

### 4.1 ProteinSolverWrapper ([`proteinsolver_wrapper.py`](file:///D:/IPDP-2/sequence_generation/common/wrappers/proteinsolver_wrapper.py))
- **Parameter Translation:** Maps standardized `num_candidates` to `config.num_candidates = num_candidates`.
- **Fixed Positions:** Forwards `fixed_positions` directly to `ProteinSolverAdapter.generate_candidates(structure, fixed_positions=fixed_positions)`.
- **Options Forwarded:** `value_selection_strategy`, `random_position`, `cutoff_distance`.
- **Scoring Behavior:** Standalone `score_sequence` raises `UnsupportedCapabilityError`.

### 4.2 ProteinMPNNWrapper ([`proteinmpnn_wrapper.py`](file:///D:/IPDP-2/sequence_generation/common/wrappers/proteinmpnn_wrapper.py))
- **Parameter Translation:** Maps standardized `num_candidates` to `config.num_sequences = num_candidates`.
- **Fixed Positions:** Forwards `fixed_positions` directly to `ProteinMPNNAdapter.generate_candidates(structure, fixed_positions=fixed_positions)`.
- **Options Forwarded:** `sampling_strategy`, `ca_only`, `backbone_noise`.
- **Scoring Behavior:** Standalone `score_sequence` raises `UnsupportedCapabilityError`.

### 4.3 ESMIF1Wrapper ([`esmif1_wrapper.py`](file:///D:/IPDP-2/sequence_generation/common/wrappers/esmif1_wrapper.py))
- **Parameter Translation:** Maps standardized `num_candidates` to `config.num_sequences = num_candidates`.
- **Fixed Positions:** Explicitly checks `fixed_positions`. If `fixed_positions` is non-empty, raises `UnsupportedParameterError` with informative diagnostics. If `fixed_positions=None` or `[]`, proceeds without error.
- **Options Forwarded:** `enable_span_masking`, `score_mode`.
- **Scoring Behavior:** Implements `score_sequence(structure, sequence) -> ScoringResult`, calling `ESMIF1Adapter.score_sequence()` and returning named metrics (`ll_fullseq`, `ll_withcoord`, `perplexity`).

---

## 5. Lazy Loading & Device Handling

### 5.1 Strictly Deferred Model Loading
- When a wrapper (`ProteinSolverWrapper`, `ProteinMPNNWrapper`, or `ESMIF1Wrapper`) is instantiated, its underlying adapter reference `self._adapter` is `None`.
- `is_loaded()` returns `False`.
- The neural network weights are deserialized only when `load_model()` is explicitly called or upon the first invocation of `generate_candidates()`.
- **Memory Protection Benefit:** In multi-model pipelines or single-model jobs, ESM-IF1's 1.70 GB checkpoint is never loaded into RAM unless ESM-IF1 is explicitly requested.

### 5.2 Device Handling Policy
- Standardized device argument: `'cpu'` or `'cuda'`.
- If `'cuda'` is requested on a system without CUDA support (`torch.cuda.is_available() == False`), the wrapper raises `DeviceNotAvailableError`.
- **No Silent Fallback:** Silent degradation to CPU when the caller requested CUDA is strictly prohibited.

---

## 6. Common Exception Taxonomy

Defined in [`sequence_generation/common/exceptions.py`](file:///D:/IPDP-2/sequence_generation/common/exceptions.py):

```mermaid
flowchart TD
    AdapterError[AdapterError] --> ModelCompatibilityError[ModelCompatibilityError]
    AdapterError --> UnsupportedParameterError[UnsupportedParameterError]
    AdapterError --> UnsupportedCapabilityError[UnsupportedCapabilityError]
    AdapterError --> CandidateGenerationError[CandidateGenerationError]
    AdapterError --> ModelLoadingError[ModelLoadingError]
    ModelLoadingError --> DeviceNotAvailableError[DeviceNotAvailableError]
```

Underlying model exceptions are caught and wrapped with `from e`, preserving the full original traceback and context.

---

## 7. Verification and Testing Results

### 7.1 Common Interface Unit Tests (`tests/sequence_generation/common/`)

All 27 newly implemented unit tests passed cleanly:

| Test Module | Coverage | Status |
| :--- | :--- | :---: |
| `test_base_adapter.py` | Abstract class enforcement, abstract methods, default scoring rejection | **3 PASSED** |
| `test_capabilities.py` | Capabilities declarations for all 3 models, CUDA verification check | **4 PASSED** |
| `test_adapter_types.py` | `GenerationRequest` bounds validation, `ScoringResult` structure | **3 PASSED** |
| `test_wrappers.py` | Lazy loading, parameter translation, fixed position handling, device validation, scoring delegation | **17 PASSED** |
| **Subtotal** | Common Adapter Subsystem | **27 PASSED** |

### 7.2 Full Project Regression Baseline

Executed across the entire project test suite:
```bash
.\.venv\Scripts\python.exe -m pytest
```

| Test Subsystem | Module Path | Test Count | Status |
| :--- | :--- | :---: | :---: |
| **Phase 2 PDB Processing** | `tests/input_processing/` | 32 | **32 PASSED** |
| **Phase 3A ProteinSolver** | `tests/sequence_generation/proteinsolver/` | 19 | **19 PASSED** |
| **Phase 3B ProteinMPNN** | `tests/sequence_generation/proteinmpnn/` | 38 | **38 PASSED** |
| **Phase 3C ESM-IF1** | `tests/sequence_generation/esmif1/` | 45 | **45 PASSED** |
| **Phase 3D.2 Common Adapter** | `tests/sequence_generation/common/` | 27 | **27 PASSED** |
| **Total Workspace** | Complete Test Suite | **161** | **161 PASSED (100%)** |

---

## 8. Git Status

```bash
git status --short
# Output:
# ?? docs/PHASE_3D_1_UNIFIED_ORCHESTRATOR_ARCHITECTURE_AUDIT.md
# ?? docs/PHASE_3D_2_COMMON_ADAPTER_INTERFACE.md
# ?? scripts/
# ?? sequence_generation/common/
# ?? tests/sequence_generation/common/
```

- **Branch:** `feature/esmif1-adapter`
- **HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`
- **Tracked Modifications:** Zero tracked files modified.
- **Untracked Directories:** `scripts/`, `sequence_generation/common/`, `tests/sequence_generation/common/`, and documentation docs.
- **No files staged, committed, or pushed.**

---

## 9. Next Steps for Phase 3D.3

With the common adapter interface and wrappers established, Phase 3D.3 can directly implement the unified orchestration layer in `orchestration/`:
1. **`AdapterRegistry`:** Automatically register and lazily instantiate `ProteinSolverWrapper`, `ProteinMPNNWrapper`, and `ESMIF1Wrapper`.
2. **`UnifiedInverseFoldingOrchestrator`:** Accept multi-model job requests, check compatibility, dispatch generation sequentially, and aggregate candidates.
3. **`CandidateAggregator`:** Deduplicate identical amino acid sequences, increment `occurrence_count`, set `duplicate_status=True`, and merge `model_scores` and `generation_provenance`.
