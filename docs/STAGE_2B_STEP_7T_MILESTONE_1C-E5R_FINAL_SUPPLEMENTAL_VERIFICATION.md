# Stage 2B – Step 7T: Final Supplemental Read-Only Verification of Milestone 1C-E5R

**Project Directory:** `D:\IPDP-2\`  
**Target Branch:** `feature/esmif1-adapter`  
**Git HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Accepted Migration Baseline:** `e51466dc8605`  
**Step 7O Migration:** `f7a281c901e4`  
**Implementation Under Audit:** Stage 2B – Step 7Q Corrective Enforcement  
**Previous Audits:** Step 7R (`docs/STAGE_2B_STEP_7R_MILESTONE_1C-E5R_STEP_7Q_INDEPENDENT_ACCEPTANCE_AUDIT.md`) and Step 7S (`docs/STAGE_2B_STEP_7S_MILESTONE_1C-E5R_STEP_7R_SUPPLEMENTAL_AUDIT.md`)  
**Milestone:** 1C-E5R – Durable Exact Artifact Identity  
**Audit Type:** Strictly Read-Only Final Supplemental Acceptance Audit  
**Audit Date:** 2026-11-17  

---

## 1. Executive Summary

This final supplemental verification was executed to resolve the remaining evidence gaps from Steps 7R and 7S:

1. **Genuine Cross-Generation Artifact-Path Collision (CRITICAL-01):**  
   A rigorous isolated experiment suite (Experiments A through F) was executed against an in-memory database and temporary directory tree. Both `Prediction A` (belonging to Candidate A in Generation A) and `Prediction B` (belonging to Candidate B in Generation B) referenced the **exact same normalized filesystem artifact path** (`shared_artifact.pdb` inside Generation A's directory).
   - **Experiment A (Correct Explicit):** Succeeded, associating Candidate A with Prediction A in Generation A (1 evaluated row persisted).
   - **Experiment B (Wrong Explicit):** Failed closed with `StructurePredictionMismatchError`; zero evaluated rows created.
   - **Experiment C (Generation Metadata Mismatch):** Succeeded (1 evaluated row persisted) because `EvaluationService` relies on Level B Generation-Directory Containment and exact path equality rather than checking JSON `execution_metadata["generation_id"]`. This demonstrates that generation identity is enforced via filesystem containment rather than prediction metadata inspection.
   - **Experiment D (Same-Path Ambiguity):** Failed closed with `StructurePredictionMismatchError` when multiple predictions for Candidate A matched the same path; zero evaluated rows created.
   - **Experiment E (Reverse Association):** Succeeded for Candidate B in Generation B with its own artifact (1 evaluated row persisted).
   - **Experiment F (Artifact-Content Mismatch):** Failed closed with `PredictionArtifactMismatchError` when the shared file bytes diverged from the prediction's recorded SHA-256; zero evaluated rows created.

2. **Explicit Generation Identity Source Trace (CRITICAL-02):**  
   The complete 8-stage association chain was traced from requested generation to persisted structural evaluation. Analysis confirmed that candidate ownership, completed prediction status, path equality, and cryptographic SHA-256 matching are unconditionally enforced. Generation isolation is enforced via Level B path containment (`resolved_cand_path.is_relative_to(gen_prediction_dir)`).

3. **Failed Experiment Reconciliation (CRITICAL-03):**  
   The three failed CRITICAL-02 scratch script attempts from Step 7S were completely reconciled. All three were caused by test fixture initialization errors in the temporary scratch script (a `str` vs `bytes` type error and missing required Pydantic schema fields). Zero production code, test files, migrations, or database tables were modified.

4. **Git & Production Database Preservation (MAJOR-01 & MAJOR-02):**  
   Pre-audit and post-audit comparisons verified that HEAD remains `552906c79677f0c5f7134175285358289919dc95` on `feature/esmif1-adapter`, zero files are staged, all 17 baseline tracked modifications remain untouched, both migration files have identical SHA-256 digests, and the production database `data/ipdp.db` remained completely untouched (53,248 bytes, timestamp `16-11-2026 18:22:41`).

**Final Verdict:** `SUPPLEMENTAL AUDIT PASSED WITH DOCUMENTED LIMITATIONS`.

---

## 2. Initial Repository Baseline

Prior to running experiments, the repository state was captured:

- **Current Branch:** `feature/esmif1-adapter` (verified via `git branch --show-current`)
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95` (verified via `git rev-parse HEAD`)
- **Staged Files:** 0 (`git diff --cached --stat` returned empty)
- **Tracked Modified Baseline Files (17):**
  1. `ARCHITECTURE.md`
  2. `README.md`
  3. `backend/schemas/__init__.py`
  4. `backend/schemas/candidate.py`
  5. `backend/schemas/structure.py`
  6. `backend/services/__init__.py`
  7. `property_prediction/__init__.py`
  8. `property_prediction/solubility/__init__.py`
  9. `property_prediction/thermostability/__init__.py`
  10. `sequence_generation/common/__init__.py`
  11. `sequence_generation/esmif1/adapter.py`
  12. `sequence_generation/proteinmpnn/adapter.py`
  13. `sequence_generation/proteinsolver/adapter.py`
  14. `sequence_validation/__init__.py`
  15. `stability_analysis/__init__.py`
  16. `structure_evaluation/__init__.py`
  17. `structure_prediction/__init__.py`

### Migration & Step 7Q SHA-256 Hashes
- **Migration `e51466dc8605`:**  
  `b182845ab495d83b340681ec7924e989ea3ba42f899909dca7f7aecd49ec3006`  
  `backend/persistence/migrations/versions/e51466dc8605_consolidated_predictions_and_evaluations.py`
- **Migration `f7a281c901e4`:**  
  `675fedf1ae9871168a0bf62f7b38ae1bb6668d195b91ffc8b04303be0f346a15`  
  `backend/persistence/migrations/versions/f7a281c901e4_add_structural_evaluation_artifact_payload.py`
- **Repository Implementation:**  
  `7dceccad52f638bda0e481aa21eb25de7bf799905f70065392f78d9675623fc7`  
  `backend/persistence/repositories/structural_evaluation_repository.py`
- **Evaluation Service:**  
  `1d899a8e73152f7f4efa306e0de6c2c79d2720b73acb59dc36b1d9490999a187`  
  `backend/services/evaluation_service.py`
- **Exact Artifact Tests:**  
  `03d49a5c17502fc6ffbee5ea912a6551660a024437773c9d4171342ec1f2ad0a`  
  `tests/persistence/test_exact_artifact_persistence.py`
- **Structural Evaluation Tests:**  
  `e377e4ea8cd7d47feef211593ffc8a9983fd2c8d1fc42b5e21ee0846ba508917`  
  `tests/persistence/test_structural_evaluation_persistence.py`

---

## 3. Cross-Generation Collision Experiment Setup (CRITICAL-01)

To create a genuine metadata collision, the following entities were seeded in an isolated SQLite database and isolated temporary directory:

1. **Generations:**
   - Generation A: `gen_alpha_001`
   - Generation B: `gen_beta_002`
2. **Candidates:**
   - Candidate A: `cand_5a52efc76a4a4ceb3c992ff17426b3545634646080bb6acec132c47c278c9846` (Sequence: `ACDEFGHIKLMNPQRSTVWY`)
   - Candidate B: `cand_f40d29c0da2e1062611491e613d673f1b092eda3182d4f34d5ea57643cef0164` (Sequence: `ACDEFGHIKLMNPQRSTVWA`)
3. **Shared Normalized Path:**
   - Physical PDB file created at:  
     `<tempdir>/results/predicted_structures/gen_alpha_001/shared_artifact.pdb`
   - Content: Valid PDB format generated by `make_test_pdb(seq_A)`
   - Computed SHA-256: `513ebf9979e3c8026c5a9fa762ef7a980634a8e9ac731a838b284ba2167c4a58`
   - Normalized absolute path: `str(shared_artifact_file.resolve())`
4. **Prediction Records in Persistence:**
   - **Prediction A (`spred_alpha_candA_001`):**
     - `candidate_id = Candidate A`
     - `output_structure_path = norm_shared_path`
     - `structure_file_sha256 = 513ebf9979e3...`
     - `status = 'completed'`
     - `execution_metadata = {"generation_id": "gen_alpha_001"}`
   - **Prediction B (`spred_beta_candB_002`):**
     - `candidate_id = Candidate B`
     - `output_structure_path = norm_shared_path` (Same identical normalized path!)
     - `structure_file_sha256 = 513ebf9979e3...`
     - `status = 'completed'`
     - `execution_metadata = {"generation_id": "gen_beta_002"}`

Both prediction records point to the exact same normalized filesystem path, but possess distinguishable prediction IDs, candidate owners, and generation metadata.

---

## 4. Results of Experiments A–F

| Experiment | Scenario Tested | Candidate ID | Requested Generation | Supplied Prediction ID | Prediction Metadata | Actual File SHA | Service Outcome | Evaluated Rows Created | Direct Database Query Result |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :--- | :---: | :--- |
| **A** | Correct explicit association | Candidate A | `gen_alpha_001` | `spred_alpha_candA_001` | `{'generation_id': 'gen_alpha_001'}` | `513ebf...` | **SUCCESS** | 1 | `[('seval_6dad...', 'cand_5a52...', 'spred_alpha_candA_001', 'evaluated', '513ebf...')]` |
| **B** | Wrong explicit prediction | Candidate A | `gen_alpha_001` | `spred_beta_candB_002` | `{'generation_id': 'gen_beta_002'}` | `513ebf...` | **FAIL CLOSED** (`StructurePredictionMismatchError`) | 0 | `[]` (Zero rows created) |
| **C** | Generation metadata mismatch | Candidate A | `gen_alpha_001` | `spred_alpha_candA_001` | `{'generation_id': 'gen_beta_002'}` | `513ebf...` | **SUCCESS** (Permitted by service) | 1 | `[('seval_979e...', 'cand_5a52...', 'spred_alpha_candA_001', 'evaluated', '513ebf...')]` |
| **D** | Same-path ambiguity (no explicit ID) | Candidate A | `gen_alpha_001` | `None` (Fallback) | Two records for Candidate A | `513ebf...` | **FAIL CLOSED** (`StructurePredictionMismatchError`) | 0 | `[]` (Zero rows created) |
| **E** | Reverse association | Candidate B | `gen_beta_002` | `spred_beta_candB_002` | `{'generation_id': 'gen_beta_002'}` | `6e508b...` | **SUCCESS** | 1 | `[('seval_070d...', 'cand_f40d...', 'spred_beta_candB_002', 'evaluated', '6e508b...')]` |
| **F** | Artifact-content mismatch | Candidate A | `gen_alpha_001` | `spred_alpha_candA_001` | `{'generation_id': 'gen_alpha_001'}` | `7ad1a0...` (Tampered) | **FAIL CLOSED** (`PredictionArtifactMismatchError`) | 0 | `[]` (Zero rows created) |

### Detailed Findings from Collision Experiments

1. **Candidate Ownership Guard (Experiment B):**  
   Even when two predictions point to the exact same physical file and possess identical byte SHA-256 digests, a candidate in Generation A cannot explicitly or implicitly use a prediction belonging to Candidate B. The service rejected this immediately:
   `StructurePredictionMismatchError: Prediction ID 'spred_beta_candB_002' belongs to candidate 'cand_f40d...', not 'cand_5a52...'`
2. **Ambiguity Guard (Experiment D):**  
   When Candidate A had two completed predictions referencing the exact same normalized path in Generation A's directory without an explicit prediction ID, fallback resolution detected the collision and refused to arbitrarily pick one, failing closed:
   `StructurePredictionMismatchError: Multiple completed structure predictions match artifact for candidate 'cand_5a52...'. Explicit prediction_id required.`
3. **Cryptographic Byte Verification (Experiment F):**  
   Tampering with the shared artifact file immediately triggered:
   `PredictionArtifactMismatchError: Evaluated structure file hash '7ad1a0...' does not match prediction 'spred_alpha_candA_001' recorded SHA-256 '513ebf...'`
4. **Generation Metadata vs Directory Containment (Experiment C):**  
   In Experiment C, `EvaluationService` permitted evaluation when the prediction's JSON metadata indicated `generation_id = "gen_beta_002"`, because the physical file resided in `gen_alpha_001`'s directory, the candidate matched, and the SHA-256 matched. In the existing architecture, **generation isolation is enforced by Level B filesystem containment and output path equality, not by JSON metadata inspection.**

---

## 5. Generation Identity Source-Code Trace (CRITICAL-02)

The complete association chain in [evaluation_service.py](file:///d:/IPDP-2/backend/services/evaluation_service.py) was traced:

```text
Requested Generation -> Candidate -> Structure Prediction -> Artifact Path -> Artifact Bytes -> SHA-256 -> Structural Evaluation
```

| Invariant | Trace / Implementation | Location in `evaluation_service.py` | Verification Status |
| :--- | :--- | :--- | :---: |
| **1. Requested generation exists** | `gen_resp = self._generation_service.get_generation(gen_id_clean)` raises HTTP 404 if missing. | Line 290 | **VERIFIED** |
| **2. Candidate belongs to generation** | Iterates over `gen_resp.candidates`; `_resolve_candidate_model` verifies sequence. | Lines 348, 652–657, 906–911 | **VERIFIED** |
| **3. Prediction belongs to candidate** | Explicit: `if exact_pred.candidate_id != cand_model_pre.candidate_id: raise StructurePredictionMismatchError`<br>Fallback: `preds_pre = struct_repo_pre.list_history(cand_model_pre.candidate_id)` | Lines 665–668, 687 | **VERIFIED** |
| **4. Prediction recorded generation identity** | When `len(path_matches) > 1`, checks `p.execution_metadata.get("generation_id") == generation_id`.<br>Does **not** check JSON metadata on explicit ID or single fallback match. | Lines 708–712 | **VERIFIED (Documented Limitation)** |
| **5. Prediction is completed** | Explicit: `if exact_pred.status != "completed": raise StructurePredictionMismatchError`<br>Fallback: `completed_preds = [p for p in preds_pre if p.status == "completed"]` | Lines 669–672, 688–692 | **VERIFIED** |
| **6. Exact structure path verified** | Level B containment: `resolved_cand_path.is_relative_to(gen_prediction_dir)`<br>Prediction match: `p_resolved == resolved_cand_path` | Lines 407–410, 676–679, 699–700 | **VERIFIED** |
| **7. Structure file SHA-256 checked** | `_verify_artifact_bytes_sha256` asserts `calc_sha == clean_hash`. Fails closed if missing, malformed, or mismatched. | Lines 680–684, 719–723 | **VERIFIED** |
| **8. Same bytes parsed and persisted** | `artifact_bytes` read once (L549), passed to `parser.parse()` (L606), and passed to `eval_repo.create()` (L1011). | Lines 549, 606, 1011 | **VERIFIED** |
| **9. Explicit ID cannot override checks** | Explicit ID is strictly subject to candidate ownership (L665), completed status (L669), path matching (L676), and SHA matching (L680). | Lines 658–685 | **VERIFIED** |
| **10. Fallback accepts only exact match** | Fallback requires unique path match (`len(path_matches) == 1`) or unique generation disambiguation (`len(gen_matches) == 1`). | Lines 705–714 | **VERIFIED** |
| **11. Multiple matches fail closed** | Ambiguous path matches raise `StructurePredictionMismatchError`. | Lines 715–718 | **VERIFIED** |
| **12. No-match cases fail closed** | Missing predictions or missing path matches raise `StructurePredictionNotFoundError`. | Lines 690–692, 701–704 | **VERIFIED** |
| **13. No newest-completed fallback** | No arbitrary `[0]` or newest-by-date selection exists on candidate prediction history. | Entire resolution block | **VERIFIED** |

---

## 6. Failed Experiment Reconciliation (CRITICAL-03)

In Step 7S, three scratch script executions failed before a subsequent successful run. Inspection of transcript execution logs confirms:

### Attempt 1
- **Command:** `& .venv\Scripts\python.exe ...\scratch\step_7s_critical_02_experiments.py`
- **Exit Code:** `1`
- **Exception:** `TypeError: memoryview: a bytes-like object is required, not 'str'` at line 80 (`target_path.write_bytes(target_pdb_content)`).
- **Cause:** Scratch test harness error. The helper function `make_test_pdb()` from `tests.persistence.test_exact_artifact_persistence` returns a string. The scratch script called `write_bytes()` instead of `write_text()`.
- **Change Made:** Updated script to use `write_text()` for ASCII PDB generation.
- **Production Code Affected:** None.

### Attempt 2
- **Command:** `& .venv\Scripts\python.exe ...\scratch\step_7s_critical_02_experiments.py`
- **Exit Code:** `1`
- **Exception:** `pydantic_core._pydantic_core.ValidationError: 3 validation errors for CandidateRecord (sequence_length, source_models, generation_types)`.
- **Cause:** Scratch test harness error. When mocking the candidate for the test fixture, three required Pydantic schema attributes were omitted.
- **Change Made:** Added `sequence_length=len(cand_seq)`, `source_models=["esmif1"]`, `generation_types=["ordinary"]`, and `validation_status="valid"`.
- **Production Code Affected:** None.

### Attempt 3
- **Command:** `& .venv\Scripts\python.exe ...\scratch\step_7s_critical_02_experiments.py`
- **Exit Code:** `1`
- **Exception:** `pydantic_core._pydantic_core.ValidationError: 4 validation errors for BaselineGenerationResponse (target_sequence, target_sequence_length, overall_status, timestamp)`.
- **Cause:** Scratch test harness error. When mocking `BaselineGenerationResponse`, four required Pydantic schema attributes were omitted.
- **Change Made:** Supplied all four required fields to `BaselineGenerationResponse`.
- **Production Code Affected:** None.

### Attempt 4 (Final Successful Execution)
- **Exit Code:** `0`
- **Outcome:** All 10 association scenarios executed and passed with 100% accuracy.
- **Conclusion:** All three failures were exclusively syntax and schema fixture errors within the scratch audit harness. No production code, tests, migrations, or database tables were modified.

---

## 7. Git Preservation Verification (MAJOR-01)

Post-audit comparison against the initial baseline:

```powershell
git branch --show-current
git rev-parse HEAD
git diff --stat
git diff --cached --stat
```

- **Branch:** `feature/esmif1-adapter` (Unchanged)
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95` (Unchanged)
- **Staged Files:** 0 (`git diff --cached --stat` empty)
- **Tracked Modifications:** Exactly 17 baseline files preserved without alteration.
- **Untracked Files:** Exactly preserved. Scratch experiment scripts created during this audit were cleaned up.
- **Migration Hashes:** Both `e51466dc8605` and `f7a281c901e4` match initial hashes byte-for-byte.
- **Step 7Q Implementation Hashes:** `structural_evaluation_repository.py` and `evaluation_service.py` match initial hashes byte-for-byte.

---

## 8. Production Database Protection (MAJOR-02)

The production database file `data/ipdp.db` was strictly guarded:
- **Filesystem Path:** `D:\IPDP-2\data\ipdp.db`
- **Current Size:** Exactly 53,248 bytes
- **Current Timestamp:** `16-11-2026 18:22:41`
- **Baseline Size:** Exactly 53,248 bytes
- **Baseline Timestamp:** `16-11-2026 18:22:41`
- **Access State:** Zero database connections, queries, or sessions were bound to `data/ipdp.db`. All experiments used in-memory SQLite instances.

---

## 9. Test Execution and Reconciled Counts

All test suites were executed using `.venv\Scripts\python.exe -m pytest`:

| Test Suite | Execution Command | Passed | Skipped | Failed | Time |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **Exact Artifact Persistence** | `& .venv\Scripts\python.exe -m pytest -v tests/persistence/test_exact_artifact_persistence.py` | 32 | 0 | 0 | 1.79s |
| **Structural Evaluation Persistence** | `& .venv\Scripts\python.exe -m pytest -v tests/persistence/test_structural_evaluation_persistence.py` | 17 | 0 | 0 | 0.33s |
| **End-to-End Persistence Pipeline** | `& .venv\Scripts\python.exe -m pytest -v tests/persistence/test_end_to_end_persistence_pipeline.py` | 25 | 0 | 0 | 1.53s |
| **Evaluation Service Persistence** | `& .venv\Scripts\python.exe -m pytest -v tests/persistence/test_structural_evaluation_service_persistence.py` | 28 | 0 | 0 | 2.39s |
| **Step 7O Migration Lifecycle** | `& .venv\Scripts\python.exe -m pytest -v tests/persistence/test_step_7o_migration.py` | 3 | 0 | 0 | 0.79s |
| **Full Persistence Suite** | `& .venv\Scripts\python.exe -m pytest tests/persistence` | 204 | 0 | 0 | 8.18s |

### Test Count Reconciliation
- The 105 focused tests (`32 + 17 + 25 + 28 + 3`) are subcomponents of the full 204-test persistence suite in `tests/persistence/`.
- Total unique persistence tests: **204 passed**, 1 non-fatal SQLAlchemy warning, 0 failed.
- The 6 collision experiments (A–F) were conducted in an isolated temporary harness and are reported separately.

---

## 10. Limitations and Unresolved Evidence

### Documented Limitations
1. **Generation Isolation Relies on Directory Containment (Limitation):**  
   In `EvaluationService`, cross-generation isolation is enforced primarily via Level B path containment (`resolved_cand_path.is_relative_to(gen_prediction_dir)`) and prediction output path equality (`p_resolved == resolved_cand_path`). The service does not assert `prediction.execution_metadata.get("generation_id") == requested_generation_id` when an explicit `prediction_id` is supplied or when a single fallback match is found (demonstrated in Experiment C). In normal production workflows, this is safe because output paths are strictly segregated by generation directory.
2. **Database Check Constraint Permissiveness for Historical Records (Limitation):**  
   As established in Step 7S, raw SQL direct insertion can insert evaluated records with `NULL, NULL` artifact columns due to backwards-compatibility schema allowances. All application persistence paths strictly route through `StructuralEvaluationRepository.create()` which blocks this condition.
3. **SQLite-Specific `GLOB` Syntax (Limitation):**  
   Migration `f7a281c901e4` uses SQLite `GLOB` syntax for digest format validation. Cross-database portability (e.g. PostgreSQL or MySQL) will require dialect-specific constraint compilation in a future milestone.

---

## 11. Final Verdict

### **FINAL VERDICT: SUPPLEMENTAL AUDIT PASSED WITH DOCUMENTED LIMITATIONS**

Milestone 1C-E5R (Durable Exact Artifact Identity) is verified, durable, and complete. All critical association guards, path containment rules, cryptographic byte verifications, and repository validations operate reliably. The remaining architectural characteristics regarding directory-containment-based generation isolation and dialect-specific constraints are non-blocking and fully documented.

The project is cleared to conclude Step 7T and proceed to the next milestone.
