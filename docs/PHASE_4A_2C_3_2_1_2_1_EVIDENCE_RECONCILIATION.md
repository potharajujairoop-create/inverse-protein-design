# PHASE 4A.2C.3.2.1.2.1 — READ-ONLY EVIDENCE RECONCILIATION REPORT

**Audit Date:** 2026-11-07  
**Mode:** Strictly READ-ONLY Evidence Reconciliation  
**Workspace:** `D:\IPDP-2`  
**Git Branch:** `feature/esmif1-adapter`  
**Base HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`  
**Objective:** Resolve the evidence inconsistencies in the Phase 4A.2C.3.2.1.2 report regarding Git status, file representation, and test counting.

---

## 1. Task A — Git Reconciliation

### 1.1 Exact Git Command Outputs

#### 1. `git branch --show-current`
```text
feature/esmif1-adapter
```

#### 2. `git rev-parse HEAD`
```text
da428478be8eba1fa4070e43e169851736ee8b16
```

#### 3. `git status --short`
```text
 M dgif_guided_generation/__init__.py
 M dgif_guided_generation/property_predictors/__init__.py
 M sequence_generation/common/__init__.py
?? dgif_guided_generation/config.py
?? dgif_guided_generation/exceptions.py
?? dgif_guided_generation/guidance_objective.py
?? dgif_guided_generation/guidance_session.py
?? dgif_guided_generation/guided_generator.py
?? dgif_guided_generation/kv_cache_perturber.py
?? dgif_guided_generation/models.py
?? dgif_guided_generation/objective_contracts.py
?? dgif_guided_generation/property_predictors/base.py
?? dgif_guided_generation/property_predictors/mock.py
?? dgif_guided_generation/property_predictors/solubility.py
?? dgif_guided_generation/property_predictors/thermostability.py
?? dgif_guided_generation/representation_extractor.py
?? docs/PHASE_3D_1_UNIFIED_ORCHESTRATOR_ARCHITECTURE_AUDIT.md
?? docs/PHASE_3D_2_COMMON_ADAPTER_INTERFACE.md
?? docs/PHASE_3D_3_UNIFIED_ORCHESTRATOR_IMPLEMENTATION.md
?? docs/PHASE_3D_4_CANDIDATE_AGGREGATION_AND_DEDUPLICATION.md
?? docs/PHASE_4A_2B_1_ACTIVITY_LOG.md
?? docs/PHASE_4A_2B_1_KV_CACHE_SHAPE_AND_AUTOGRAD_AUDIT.md
?? docs/PHASE_4A_2B_2_ACTIVITY_LOG.md
?? docs/PHASE_4A_2B_2_AUTOGRAD_RECONCILIATION.md
?? docs/PHASE_4A_2C_1_ACTIVITY_LOG.md
?? docs/PHASE_4A_2C_1_KV_CACHE_PERTURBATION.md
?? docs/PHASE_4A_2C_2_1_ACTIVITY_LOG.md
?? docs/PHASE_4A_2C_2_1_READ_ONLY_AUDIT.md
?? docs/PHASE_4A_2C_2_ACTIVITY_LOG.md
?? docs/PHASE_4A_2C_2_GUIDANCE_OBJECTIVE.md
?? docs/PHASE_4A_2C_3_1_1_ACTIVITY_LOG.md
?? docs/PHASE_4A_2C_3_1_1_TOKEN_SAMPLING_AUDIT.md
?? docs/PHASE_4A_2C_3_1_ACTIVITY_LOG.md
?? docs/PHASE_4A_2C_3_1_GENERATION_ARCHITECTURE_AUDIT.md
?? docs/PHASE_4A_2C_3_2_0_1_ACTIVITY_LOG.md
?? docs/PHASE_4A_2C_3_2_0_1_CACHE_SYNCHRONIZATION_AUDIT.md
?? docs/PHASE_4A_2C_3_2_0_ACTIVITY_LOG.md
?? docs/PHASE_4A_2C_3_2_0_GENERATOR_IMPLEMENTATION_PLAN.md
?? docs/PHASE_4A_2C_3_2_1_1_ACTIVITY_LOG.md
?? docs/PHASE_4A_2C_3_2_1_1_IMPLEMENTATION_AUDIT.md
?? docs/PHASE_4A_2C_3_2_1_2_ACTIVITY_LOG.md
?? docs/PHASE_4A_2C_3_2_1_2_PARTIAL_SEQUENCE_SAFETY.md
?? docs/PHASE_4A_2C_3_2_1_ACTIVITY_LOG.md
?? docs/PHASE_4A_2C_3_2_1_GENERATOR_CORE.md
?? orchestration/
?? scripts/
?? sequence_generation/common/adapter_types.py
?? sequence_generation/common/base_adapter.py
?? sequence_generation/common/capabilities.py
?? sequence_generation/common/exceptions.py
?? sequence_generation/common/wrappers/
?? tests/dgif_guided_generation/
?? tests/orchestration/
?? tests/sequence_generation/common/
```

#### 4. `git diff --stat`
```text
 dgif_guided_generation/__init__.py                 | 193 +++++++++++++++++++++
 .../property_predictors/__init__.py                |  13 +-
 sequence_generation/common/__init__.py             |  46 ++++-
 3 files changed, 250 insertions(+), 2 deletions(-)
```

#### 5. `git diff --cached --stat`
*(No output — exit code 0. Zero staged files.)*

#### 6. `git diff -- dgif_guided_generation/guided_generator.py tests/dgif_guided_generation/test_guided_generator.py`
*(No output — exit code 0.)*

#### 7. `git diff --cached -- dgif_guided_generation/guided_generator.py tests/dgif_guided_generation/test_guided_generator.py`
*(No output — exit code 0.)*

---

### 1.2 Git Representation Analysis: Why `git diff` on `guided_generator.py` is Empty

The Phase 4A.2C.3.2.1.2 report stated:
> "Modified: `dgif_guided_generation/guided_generator.py`, `tests/dgif_guided_generation/test_guided_generator.py`"

In Git's internal index and tracking tree:
1. **Both files are untracked files (`??`)**:
   - `dgif_guided_generation/guided_generator.py` was authored during Phase 4A.2C.3.2.1 and updated during Phase 4A.2C.3.2.1.2.
   - `tests/dgif_guided_generation/test_guided_generator.py` (and the entire `tests/dgif_guided_generation/` directory) was authored during Phase 4A.2C.3.2.1 and updated during Phase 4A.2C.3.2.1.2.
   - Because of the strict restriction across all phases (**"Do not commit or push. Do not stage, commit, push, stash, reset, clean, or switch branches"**), neither file has ever been added (`git add`) to the Git staging index.
2. **Behavior of `git diff`**:
   - `git diff` only computes diffs between the working tree and the index for **tracked** files. Untracked files are ignored by `git diff`.
   - `git diff --cached` only computes diffs between the index and `HEAD` for **staged** files.
3. **Exact Classification in Working Tree**:
   - `dgif_guided_generation/guided_generator.py`: **Untracked file (`??`)**, present in working tree on disk.
   - `tests/dgif_guided_generation/test_guided_generator.py`: **Untracked file (`??`)** within untracked directory `tests/dgif_guided_generation/`, present in working tree on disk.
   - The term "Modified" in the Phase 4A.2C.3.2.1.2 report was used in the human/file-system sense (editing an existing file created in the prior sub-phase), not in the Git-tracked sense (`M`). In Git, both files are strictly **untracked files**.

---

## 2. Task B — Test-Count Reconciliation

### 2.1 Pytest Execution Summaries

#### Command 1: Focused Generator Tests
- **Command:** `.venv\Scripts\python.exe -m pytest tests/dgif_guided_generation/test_guided_generator.py -v`
- **Collected:** 31
- **Passed:** 31
- **Failed:** 0
- **Skipped:** 0
- **Warnings:** 173
- **Duration:** 13.88s
- **Exit Code:** 0

#### Command 2: All DGIF Tests
- **Command:** `.venv\Scripts\python.exe -m pytest tests/dgif_guided_generation/ -v`
- **Collected:** 163
- **Passed:** 163
- **Failed:** 0
- **Skipped:** 0
- **Warnings:** 385
- **Duration:** 24.41s
- **Exit Code:** 0

#### Command 3: Full Project Test Suite
- **Command:** `.venv\Scripts\python.exe -m pytest tests/ -v`
- **Collected:** 386
- **Passed:** 386
- **Failed:** 0
- **Skipped:** 0
- **Warnings:** 649
- **Duration:** 42.36s
- **Exit Code:** 0

---

### 2.2 Identification of Official ESM-IF1 Checkpoint Tests vs. Mock/Synthetic Tests

A code-level audit was conducted across all 163 tests in `tests/dgif_guided_generation/`. Rather than relying on the string "real" in test names, each test was inspected for whether it actually loads the official 142M parameter ESM-IF1 checkpoint file (`esm_if1_gvp4_t16_142M_UR50.pt` via `esm.pretrained.load_model_and_alphabet_local` or `ESMIF1Adapter(..., use_mock=False)`).

#### Exact Test Node IDs Using Official ESM-IF1 Checkpoint (7 Tests):
1. `tests/dgif_guided_generation/test_guidance_objective.py::test_real_esm_if1_guidance_objective_integration`
2. `tests/dgif_guided_generation/test_guidance_session.py::test_real_esm_guidance_session_integration`
3. `tests/dgif_guided_generation/test_guided_generator.py::test_real_esmif1_model_integration_and_generation`
4. `tests/dgif_guided_generation/test_guided_generator.py::test_baseline_esmif1_regression_unchanged`
5. `tests/dgif_guided_generation/test_guided_generator.py::test_partial_seq_rejection_on_real_esmif1_model`
6. `tests/dgif_guided_generation/test_kv_cache_perturber.py::test_real_esm_kv_cache_perturbation_integration`
7. `tests/dgif_guided_generation/test_representation_extractor.py::test_real_esm_representation_extraction`

#### Tests Using Mock / Synthetic / Unit Infrastructure:
- All other 156 tests in `tests/dgif_guided_generation/` (e.g. `SyntheticModelDouble`, `Synthetic35TokenAlphabet`, `MockPropertyDiscriminator`, contract validation, telemetry models, configuration checks).

---

### 2.3 Reconciliation of Test-Count Discrepancy

In the Phase 4A.2C.3.2.1.2 report, the following text appeared:
> - Collected: 163 items
> - Mock-predictor / synthetic double tests: 157 tests passed
> - Official ESM-IF1 checkpoint integration tests: 7 tests passed

#### Cause of Discrepancy:
- $157 + 7 = 164 \ne 163$.
- In Phase 4A.2C.3.2.1.1 (prior to Phase 4A.2C.3.2.1.2), the DGIF test suite contained **157 total tests**, consisting of:
  - 6 real-checkpoint tests
  - 151 synthetic/mock tests ($151 + 6 = 157$)
- In Phase 4A.2C.3.2.1.2, **6 new tests** were added to `test_guided_generator.py`:
  - 5 synthetic tests (`test_partial_seq_none_retains_existing_behavior`, `test_non_empty_partial_seq_raises_not_implemented_error`, `test_empty_partial_seq_raises_not_implemented_error`, `test_partial_seq_rejection_message_clarity`, `test_partial_seq_rejection_occurs_before_coordinate_validation_and_inference`).
  - 1 real-checkpoint test (`test_partial_seq_rejection_on_real_esmif1_model`).
- This brought the true totals to:
  - Total tests: $157 + 6 = \mathbf{163}$
  - Real checkpoint tests: $6 + 1 = \mathbf{7}$
  - Synthetic / mock / unit tests: $151 + 5 = \mathbf{156}$
- **Reconciliation:** The author of the previous report accidentally pasted the previous phase's *total* count (157) into the "mock-predictor" field while updating the real count to 7. The correct arithmetic breakdown is strictly:
  $$\mathbf{156} \text{ (mock/synthetic)} + \mathbf{7} \text{ (official ESM-IF1 checkpoint)} = \mathbf{163} \text{ total DGIF tests}$$

#### Breakdown for `test_guided_generator.py` (31 tests total):
- Real ESM-IF1 checkpoint tests: **3**
  1. `test_real_esmif1_model_integration_and_generation`
  2. `test_baseline_esmif1_regression_unchanged`
  3. `test_partial_seq_rejection_on_real_esmif1_model`
- Synthetic / mock / unit tests: **28**
- Total: $28 + 3 = \mathbf{31}$

---

## 3. Task C — Correction Verification

Direct read-only inspection of `dgif_guided_generation/guided_generator.py` and `tests/dgif_guided_generation/test_guided_generator.py` confirms all required safety contracts.

### 3.1 Source Code Verification (`dgif_guided_generation/guided_generator.py`)

- **Method Signature Preserved (Lines 339–348):**
  ```python
  def generate(
      self,
      coords: Union[np.ndarray, torch.Tensor, List],
      partial_seq: Optional[str] = None,
      temperature: Optional[float] = None,
      guidance_config: Optional[DGIFGuidanceConfig] = None,
      seed: Optional[int] = None,
      structure_id: Optional[str] = "target_structure",
      target_chain: Optional[str] = "A",
  ) -> DGIFGenerationResult:
  ```
- **Docstring Documentation (Lines 354, 366):**
  - Line 354: `partial_seq: Optional partial sequence string. Currently unsupported; passing any non-None value immediately raises NotImplementedError.`
  - Line 366: `NotImplementedError: If partial_seq is not None (partial-sequence conditioning is unsupported).`
- **Fail-Fast Step 0 Check (Lines 372–377):**
  ```python
  # 0. Fail-fast safety check for unsupported partial sequence conditioning
  if partial_seq is not None:
      raise NotImplementedError(
          "Partial-sequence conditioning is not implemented in DGIFGuidedGenerator. "
          "Fixed residues and partial sequence constraints are currently unsupported."
      )
  ```
- **Precedes All Coordinate Validation and Inference (Line 379):**
  ```python
  # 1. Validate coordinates
  coords_tensor = self.validate_coordinates(coords)
  ```
  Step 0 executes before Step 1, before hyperparameter validation, before batch conversion, and before model inference.
- **Preserves `partial_seq=None` Behavior:**
  When `partial_seq is None`, the check evaluates to `False` and execution flows seamlessly into Step 1.

### 3.2 Test Verification (`tests/dgif_guided_generation/test_guided_generator.py`)

The following test functions in Section 9 directly verify this behavior:
1. `test_partial_seq_none_retains_existing_behavior` (Lines 645–655): Confirms `partial_seq=None` produces identical results to default unconstrained generation.
2. `test_non_empty_partial_seq_raises_not_implemented_error` (Lines 657–666): Confirms non-empty partial sequence raises `NotImplementedError`.
3. `test_empty_partial_seq_raises_not_implemented_error` (Lines 668–676): Confirms empty partial sequence `""` raises `NotImplementedError`.
4. `test_partial_seq_rejection_message_clarity` (Lines 678–688): Confirms error message explicitly disclaims partial sequences and fixed residues.
5. `test_partial_seq_rejection_occurs_before_coordinate_validation_and_inference` (Lines 690–703): Confirms `NotImplementedError` is raised even when `coords=None` or `coords="invalid_type"`, proving fail-fast occurs before any coordinate validation or inference.
6. `test_partial_seq_rejection_on_real_esmif1_model` (Lines 705–717): Confirms fail-fast rejection on the real ESM-IF1 model without invoking model inference.

---

## 4. Preserved Scientific Limitations

1. **Questionable Reference Solubility Semantics:** The reference solubility formulation optimizes class 1 probability, which exhibits questionable training semantics in the original literature.
2. **Audited Double-Sigmoid Thermostability:** The reference thermostability formulation uses an unvalidated double-sigmoid BCE loss for direct scalar regression.
3. **Unvalidated Corrected Objectives:** Corrected experimental objectives resolve gradient behavior but remain bench-unvalidated.
4. **Thermostability vs. Mutation $\Delta\Delta G$:** Native-state stability ($T_m$) and RaSP $\Delta\Delta G$ are fundamentally different physical quantities.
5. **Real Discriminator Checkpoint Absence:** Real discriminator weights remain absent from the codebase; all production runs fail closed, and test runs strictly require `use_mock_discriminators=True`.

---

## 5. Stop Condition

All evidence has been reconciled and verified in strictly read-only mode. Antigravity has stopped and is awaiting user instructions before beginning Phase 4A.2C.3.2.2.
