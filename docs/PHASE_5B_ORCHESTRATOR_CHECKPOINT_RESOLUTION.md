# Phase 5B — Orchestrator Checkpoint Configuration Fix Report

**Project:** IPDP-2 — Inverse Protein Design Pipeline  
**Workspace:** `D:\IPDP-2`  
**Current Branch:** `feature/esmif1-adapter`  
**Repository HEAD:** `552906c79677f0c5f7134175285358289919dc95` (`feat: integrate DGIF-guided protein sequence generation`)  
**Phase Objective:** Resolve default checkpoint configuration for `UnifiedInverseFoldingOrchestrator` and baseline adapters  
**Date:** 2026-11-08  

---

## 1. Executive Summary

In Phase 5A, baseline inverse-folding model integration verification confirmed that all three baseline models (**ProteinSolver**, **ProteinMPNN**, **ESM-IF1**) deserialized cleanly on CPU and generated sequences when explicit checkpoint paths were provided. However, default execution through [`UnifiedInverseFoldingOrchestrator`](file:///d:/IPDP-2/orchestration/orchestrator.py#L28-L60) failed with `ModelLoadingError` across all three models because default configurations instantiated with `checkpoint_path=None`.

Phase 5B designed, implemented, and verified a robust, directory-agnostic canonical checkpoint resolution system:
- **Centralized Resolution Helper:** Created [`sequence_generation/common/checkpoint_resolution.py`](file:///d:/IPDP-2/sequence_generation/common/checkpoint_resolution.py) anchoring checkpoint resolution dynamically to the repository root via `Path(__file__).resolve().parent.parent.parent`.
- **Three Canonical Baseline Checkpoints Resolved:**
  1. **ProteinSolver:** `checkpoints/proteinsolver/e53-s1952148-d93703104.state` (2.17 MB)
  2. **ProteinMPNN:** `sequence_generation/proteinmpnn/checkpoints/v_48_020.pt` (6.37 MB)
  3. **ESM-IF1:** `sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt` (1.70 GB)
- **Layered Architecture Integration:**
  - Standardized wrappers ([`ProteinSolverWrapper`](file:///d:/IPDP-2/sequence_generation/common/wrappers/proteinsolver_wrapper.py#L19-L88), [`ProteinMPNNWrapper`](file:///d:/IPDP-2/sequence_generation/common/wrappers/proteinmpnn_wrapper.py#L19-L88), [`ESMIF1Wrapper`](file:///d:/IPDP-2/sequence_generation/common/wrappers/esmif1_wrapper.py#L21-L90)) automatically resolve canonical checkpoint paths if `checkpoint_path is None` and `use_mock=False`.
  - Underlying adapters ([`ProteinSolverAdapter`](file:///d:/IPDP-2/sequence_generation/proteinsolver/adapter.py#L18-L30), [`ProteinMPNNAdapter`](file:///d:/IPDP-2/sequence_generation/proteinmpnn/adapter.py#L18-L30), [`ESMIF1Adapter`](file:///d:/IPDP-2/sequence_generation/esmif1/adapter.py#L21-L35)) auto-resolve canonical paths when instantiated without custom configurations.
  - Lower-level model loaders ([`ProteinSolverModelLoader`](file:///d:/IPDP-2/sequence_generation/proteinsolver/model_loader.py#L9-L65), [`ProteinMPNNModelLoader`](file:///d:/IPDP-2/sequence_generation/proteinmpnn/model_loader.py#L23-L65), [`ESMIF1ModelLoader`](file:///d:/IPDP-2/sequence_generation/esmif1/model_loader.py#L66-L165)) retain strict contracts, raising model-specific `CheckpointNotFoundError` when explicit `checkpoint_path=None` is passed directly in unit test fixtures.
  - The orchestrator respects `model_options["checkpoint_path"]` overrides when supplied.
- **End-to-End Real Inference Verified:** Default orchestrator execution on `sample_data/1L2Y.pdb` Chain A generated 6 candidates across all three baseline models in **8.25s** on CPU without requiring manual path injection, followed by complete candidate deduplication and aggregation via [`CandidateAggregator`](file:///d:/IPDP-2/orchestration/candidate_aggregator.py#L86-L100).
- **Comprehensive Test Results:** **412 tests passed** (232 sequence generation + orchestration + input processing, 180 DGIF tests). Zero failures, zero regressions.

---

## 2. Root Cause Analysis (Phase 5A Limitation)

### 2.1 The Issue
The Phase 5A integration audit discovered that executing the orchestrator out-of-the-box:
```python
orchestrator = UnifiedInverseFoldingOrchestrator(device="cpu")
result = orchestrator.run(structure)
```
Failed with:
```text
ModelLoadingError: Failed to load ProteinSolver model: No ProteinSolver checkpoint path provided.
ModelLoadingError: Failed to load ProteinMPNN model: No ProteinMPNN checkpoint path provided.
ModelLoadingError: Failed to load ESM-IF1 model: No checkpoint path was provided in ESMIF1Config and use_mock=False.
```

### 2.2 Mechanism of Failure
1. `orchestrator.get_adapter(model_name)` lazily initialized `ProteinSolverWrapper(device=self.device)`, `ProteinMPNNWrapper(device=self.device)`, and `ESMIF1Wrapper(device=self.device)` with `config=None`.
2. Each wrapper defaulted `self.config` to `ProteinSolverConfig()`, `ProteinMPNNConfig()`, and `ESMIF1Config()`.
3. In all three config dataclasses, `checkpoint_path: Optional[str] = None`.
4. When `adapter.load_model(device=...)` executed, the loader checked `if not config.checkpoint_path: raise CheckpointNotFoundError(...)`.
5. Although the real checkpoint files physically existed on disk, neither the configs, wrappers, nor orchestrator knew their canonical default filesystem locations.

---

## 3. Architecture & Checkpoint Resolution Implementation

### 3.1 Design Principles
1. **Dynamic Project Root Anchoring:** Never rely solely on `os.getcwd()` or relative paths from the active working directory. Checkpoint paths are resolved relative to the immutable project root discovered via `Path(__file__).resolve().parent.parent.parent`.
2. **Explicit Path Priority:** If caller passes a custom `checkpoint_path`, that path takes strict precedence.
3. **Transparent Directory Navigation:** If caller passes a relative path like `checkpoints/proteinsolver/...` from a subdirectory (e.g. `tests/`), the resolver automatically resolves it against both CWD and the project root.
4. **Lower-Level Contract Preservation:** Model loaders continue to assert strict `CheckpointNotFoundError` when explicitly passed `checkpoint_path=None`, ensuring full backwards-compatibility with low-level test assertions.
5. **Zero Dynamic Downloads:** If a checkpoint file is missing on disk, clear errors are raised; silent downloads or network requests remain strictly prohibited.

### 3.2 Canonical Checkpoint Map
Defined in [`sequence_generation/common/checkpoint_resolution.py`](file:///d:/IPDP-2/sequence_generation/common/checkpoint_resolution.py):

| Model Name | Canonical Relative Path (from Project Root) | Physical Checkpoint File on Disk | Size |
| :--- | :--- | :--- | :--- |
| `proteinsolver` | `checkpoints/proteinsolver/e53-s1952148-d93703104.state` | `D:\IPDP-2\checkpoints\proteinsolver\e53-s1952148-d93703104.state` | 2.17 MB |
| `proteinmpnn` | `sequence_generation/proteinmpnn/checkpoints/v_48_020.pt` | `D:\IPDP-2\sequence_generation\proteinmpnn\checkpoints\v_48_020.pt` | 6.37 MB |
| `esmif1` | `sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt` | `D:\IPDP-2\sequence_generation\esmif1\checkpoints\esm_if1_gvp4_t16_142M_UR50.pt` | 1.70 GB |

### 3.3 Key Resolution Functions
- `get_project_root() -> Path`: Computes project root anchor `D:\IPDP-2`.
- `get_canonical_relative_path(model_name: str) -> str`: Maps canonical model name to relative path.
- `resolve_canonical_checkpoint_path(model_name: str) -> Path`: Joins project root with canonical relative path.
- `resolve_checkpoint_path(model_name: str, explicit_path: Optional[str] = None, verify_exists: bool = False) -> str`: Normalizes explicit paths or resolves to canonical path with CWD-independent resolution.

---

## 4. Modified & New Files Manifest

| File | Status | Description of Changes |
| :--- | :---: | :--- |
| `sequence_generation/common/checkpoint_resolution.py` | **NEW** | Canonical checkpoint resolution module providing project root discovery, canonical path mapping, and explicit path resolution. |
| `sequence_generation/common/__init__.py` | **MODIFIED** | Exported `resolve_checkpoint_path`, `resolve_canonical_checkpoint_path`, `get_project_root`, and `CANONICAL_CHECKPOINTS`. |
| `sequence_generation/common/wrappers/proteinsolver_wrapper.py` | **MODIFIED** | Auto-resolves canonical checkpoint in `__init__` and `load_model` if `checkpoint_path is None` and `not use_mock`. |
| `sequence_generation/common/wrappers/proteinmpnn_wrapper.py` | **MODIFIED** | Auto-resolves canonical checkpoint in `__init__` and `load_model` if `checkpoint_path is None` and `not use_mock`. |
| `sequence_generation/common/wrappers/esmif1_wrapper.py` | **MODIFIED** | Auto-resolves canonical checkpoint in `__init__` and `load_model` if `checkpoint_path is None` and `not use_mock`. |
| `orchestration/orchestrator.py` | **MODIFIED** | Imported `resolve_checkpoint_path`; applied per-model `checkpoint_path` overrides from `model_options` before model load. |
| `sequence_generation/proteinsolver/adapter.py` | **MODIFIED** | Auto-resolves canonical checkpoint path in `__init__` if `checkpoint_path is None` and `not use_mock`. |
| `sequence_generation/proteinmpnn/adapter.py` | **MODIFIED** | Auto-resolves canonical checkpoint path in `__init__` if `checkpoint_path is None` and `not use_mock`. |
| `sequence_generation/esmif1/adapter.py` | **MODIFIED** | Auto-resolves canonical checkpoint path in `__init__` if `checkpoint_path is None` and `not use_mock`. |
| `tests/orchestration/test_checkpoint_resolution.py` | **NEW** | 9 unit and regression tests verifying root detection, canonical paths, explicit paths, CWD shifts, wrapper resolution, and orchestrator integration. |
| `scripts/validate_phase_5b_orchestrator_default_resolution.py` | **NEW** | Live end-to-end multi-model inference and aggregation validation script on `sample_data/1L2Y.pdb`. |

---

## 5. Live Multi-Model Inference Evidence (Task 4)

Executed via [`scripts/validate_phase_5b_orchestrator_default_resolution.py`](file:///d:/IPDP-2/scripts/validate_phase_5b_orchestrator_default_resolution.py) on CPU:

```text
================================================================================
PHASE 5B: ORCHESTRATOR DEFAULT CHECKPOINT RESOLUTION VALIDATION
================================================================================

--- Step 1: Processing Target Structure 1L2Y (Chain A) ---
PDB Parsed in 0.157s. Structure ID: 1L2Y, Length: 20
Native sequence: NLYIQWLKDGGPSSGRPPPS
Compatibility: PS=True, MPNN=True, ESM=True

--- Step 2: Instantiating Default Orchestrator (device='cpu') ---
Orchestrator instantiated successfully.
  Model 'proteinsolver' resolved checkpoint: D:\IPDP-2\checkpoints\proteinsolver\e53-s1952148-d93703104.state
  Model 'proteinmpnn' resolved checkpoint: D:\IPDP-2\sequence_generation\proteinmpnn\checkpoints\v_48_020.pt
  Model 'esmif1' resolved checkpoint: D:\IPDP-2\sequence_generation\esmif1\checkpoints\esm_if1_gvp4_t16_142M_UR50.pt

--- Step 3: Executing Multi-Model Inverse Folding (2 candidates/model) ---
Orchestration completed in 8.25s.
Overall Status: success
Total Candidates Generated: 6

  [PROTEINSOLVER] Status: success, Generated: 2, Time: 3.35s
    Candidate #1: KRLKNLLPSDIDKGESSVKG | Scores: {'proteinsolver': 10.6854}
    Candidate #2: INKDEYLNGIFDKANQVTPS | Scores: {'proteinsolver': 17.1696}

  [PROTEINMPNN] Status: success, Generated: 2, Time: 0.28s
    Candidate #1: WSYMKWMGHGGSKSGHNAPT | Scores: {'proteinmpnn': 2.3348}
    Candidate #2: RLLLAWQRRGGARSGEELPR | Scores: {'proteinmpnn': 1.6566}

  [ESMIF1] Status: success, Generated: 2, Time: 4.61s
    Candidate #1: MNAVRWNANGGTQAGTPEPA | Scores: {'esmif1': -1.9348665237426759}
    Candidate #2: FDTARWIQKGGGNAGEPPPP | Scores: {'esmif1': -1.569013500213623}

--- Step 4: Aggregation and Exact Deduplication ---
Aggregated Unique Candidates: 6
Total Occurrences: 6
Unique Sequence Count: 6
Duplicate Occurrences: 0
Models Contributing: ['proteinsolver', 'proteinmpnn', 'esmif1']
  Candidate #1 [cand_9ba8c5ed7b92]: KRLKNLLPSDIDKGESSVKG | Sources: ['proteinsolver'] | Scores: {'proteinsolver': 10.6854}
  Candidate #2 [cand_45f856150779]: INKDEYLNGIFDKANQVTPS | Sources: ['proteinsolver'] | Scores: {'proteinsolver': 17.1696}
  Candidate #3 [cand_99fb2842c652]: WSYMKWMGHGGSKSGHNAPT | Sources: ['proteinmpnn'] | Scores: {'proteinmpnn': 2.3348}
  Candidate #4 [cand_b15eb4a3dc46]: RLLLAWQRRGGARSGEELPR | Sources: ['proteinmpnn'] | Scores: {'proteinmpnn': 1.6566}
  Candidate #5 [cand_be7a645b9cbb]: MNAVRWNANGGTQAGTPEPA | Sources: ['esmif1'] | Scores: {'esmif1': -1.9348665237426759}
  Candidate #6 [cand_cb15fbd9b4c1]: FDTARWIQKGGGNAGEPPPP | Sources: ['esmif1'] | Scores: {'esmif1': -1.569013500213623}

================================================================================
PHASE 5B VALIDATION SUCCESSFUL: All three baseline models auto-resolved checkpoints and executed correctly.
================================================================================
```

---

## 6. Comprehensive Test Results (Task 5)

| Test Suite | Path | Test Count | Pass Rate | Execution Time |
| :--- | :--- | :---: | :---: | :---: |
| Checkpoint Resolution | `tests/orchestration/test_checkpoint_resolution.py` | 9 | 100% (9/9) | 3.41s |
| Orchestration Suite | `tests/orchestration/` | 71 | 100% (71/71) | 5.22s |
| ProteinSolver Suite | `tests/sequence_generation/proteinsolver/` | 19 | 100% (19/19) | 5.01s |
| ProteinMPNN Suite | `tests/sequence_generation/proteinmpnn/` | 38 | 100% (38/38) | 6.84s |
| ESM-IF1 Suite | `tests/sequence_generation/esmif1/` | 45 | 100% (45/45) | 21.72s |
| Common Adapter Suite | `tests/sequence_generation/common/` | 27 | 100% (27/27) | 4.31s |
| Input Processing Suite | `tests/input_processing/` | 32 | 100% (32/32) | 1.85s |
| DGIF Guided Generation | `tests/dgif_guided_generation/` | 180 | 100% (180/180) | 58.54s |
| **Combined Project Tests** | All verified test suites | **412** | **100% (412/412)** | **~106s** |

---

## 7. Safety Rules & Repository State Audit (Task 7)

- **Branch:** `feature/esmif1-adapter` (unmodified).
- **HEAD:** `552906c79677f0c5f7134175285358289919dc95` (unmodified).
- **DGIF Implementation:** Completely untouched (`tests/dgif_guided_generation` 180/180 passing).
- **PDB Input Processing:** Completely untouched (`tests/input_processing` 32/32 passing).
- **Model Checkpoints:** No weights downloaded, no formats changed, no architectures modified.
- **RaSP Exclusion:** Permanently excluded; zero mutation ΔΔG components introduced.
- **Git State:** Exactly 0 files staged (`git diff --cached --stat` empty), zero commits created, zero pushes executed.

---

## 8. Conclusion & Sign-Off

Phase 5B has successfully resolved the checkpoint configuration issue identified in Phase 5A. The `UnifiedInverseFoldingOrchestrator` now initializes cleanly and runs multi-model inverse folding across ProteinSolver, ProteinMPNN, and ESM-IF1 out-of-the-box with full candidate aggregation, exact deduplication, and complete score provenance preservation.
