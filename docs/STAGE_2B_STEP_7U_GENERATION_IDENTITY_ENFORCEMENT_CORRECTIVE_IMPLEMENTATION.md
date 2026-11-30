# Stage 2B – Step 7U: Generation Identity Enforcement Corrective Implementation Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Milestone:** 1C-E5R – Durable Exact Artifact Identity  
**Previous Audit:** Step 7T (`docs/STAGE_2B_STEP_7T_MILESTONE_1C-E5R_FINAL_SUPPLEMENTAL_VERIFICATION.md`)  
**Implementation Type:** Narrowly Scoped Corrective Implementation  
**Status:** Completed – Awaiting Step 7V Independent Acceptance Audit  

---

## 1. Executive Summary

### 1.1 Problem Statement
During the Step 7T supplemental verification, Experiment C demonstrated a generation-identity validation defect:
- **Requested Generation:** `gen_alpha_001`
- **Candidate ID:** `cand_alpha` (valid member of `gen_alpha_001`)
- **Structure Prediction Record:** `prediction_id="pred_beta_1"`, `candidate_id="cand_alpha"`, `status="completed"`, valid artifact SHA-256 matching disk bytes, and `output_structure_path="gen_alpha_001/cand_1.pdb"`
- **Prediction `execution_metadata`:** `{"generation_id": "gen_beta_002"}` (an alien generation)

Because `EvaluationService.evaluate_generation_candidate_structures()` previously relied exclusively on filesystem directory containment (`resolved_cand_path.is_relative_to(gen_prediction_dir)`) and candidate sequence matching, it failed to validate whether the selected prediction record authoritatively belonged to the requested generation (`gen_alpha_001`). As a result, in Step 7T Experiment C, an evaluation record was erroneously created and committed to the database associating candidate `cand_alpha` with an alien generation's prediction (`gen_beta_002`).

### 1.2 Core Root Cause
In `backend/services/evaluation_service.py`:
1. **Explicit Prediction ID Resolution (lines 658–685):** When `cand.prediction_id` was explicitly supplied, the service validated `candidate_id`, `status == "completed"`, `output_structure_path` equality (if present), and SHA-256 byte digest, but completely omitted any validation of `execution_metadata["generation_id"]` or canonical path generation partitioning.
2. **Fallback Prediction Resolution (lines 705–707):** When `cand.prediction_id` was omitted and exactly one completed prediction matched the artifact path (`len(path_matches) == 1`), the service selected `path_matches[0]` without checking `execution_metadata["generation_id"]`. Generation metadata was only examined at line 708 if `len(path_matches) > 1` as an ambiguous disambiguator.
3. **Failed Candidate Persistence Resolution (lines 945–969):** Fallback prediction resolution for failed candidates similarly lacked generation identity verification.

### 1.3 Summary of Changes
- Introduced an authoritative helper function `_validate_prediction_generation_identity()` in `backend/services/evaluation_service.py`.
- Integrated strict generation identity validation into:
  - **Site 1:** Explicit `prediction_id` resolution prior to coordinate evaluation, snapshot persistence, or metric calculation.
  - **Site 2:** Fallback prediction resolution for both single matches (`len(path_matches) == 1`) and disambiguated matches (`len(gen_matches) == 1`).
  - **Site 3:** Failed candidate persistence fallback lookup.
- Created a comprehensive 23-test regression suite in `tests/persistence/test_generation_identity_enforcement.py` verifying all explicit, fallback, cross-generation collision (reproducing Step 7T Experiments A–F), and transactional rollback behaviors.

### 1.4 Test Results
- **New Test Suite (`test_generation_identity_enforcement.py`):** 23 passed, 0 failed in 1.67s.
- **Pre-Existing Exact Artifact Suite (`test_exact_artifact_persistence.py`):** 32 passed, 0 failed in 1.78s.
- **Related Structural Persistence Suites:** 73 passed, 0 failed in 4.21s.
- **Full Persistence Test Suite (`tests/persistence/`):** 227 passed, 0 failed in 9.24s (204 baseline + 23 new).

### 1.5 Invariant Status
**SATISFIED.** Every newly persisted structural evaluation is calculated from exact artifact bytes whose SHA-256 matches the associated structure prediction record, and the selected prediction record authoritatively matches the generation currently being evaluated. Any mismatch fails closed with `StructurePredictionMismatchError` prior to snapshot capture or database commit, persisting strictly 0 rows.

---

## 2. Defect Analysis & Root Cause Breakdown

### 2.1 The Step 7T Experiment C Defect
In Step 7T Experiment C, two distinct generations (`gen_alpha_001` and `gen_beta_002`) were simulated. A prediction record (`pred_beta_1`) was created with:
```python
output_structure_path = "gen_alpha_001/alpha_candidate_1.pdb"
execution_metadata = {"generation_id": "gen_beta_002", "model": "esmfold"}
candidate_id = "cand_alpha"
status = "completed"
structure_file_sha256 = valid_sha256
```
When `evaluate_generation_candidate_structures(generation_id="gen_alpha_001")` was invoked:
1. `resolved_cand_path` was resolved to `results/predicted_structures/gen_alpha_001/alpha_candidate_1.pdb`.
2. Level B containment checked `resolved_cand_path.is_relative_to(gen_prediction_dir)` -> **Passed** (file was physically inside `gen_alpha_001`).
3. SHA-256 of file matched `structure_file_sha256` -> **Passed**.
4. Explicit `prediction_id` check:
   - `exact_pred.candidate_id == cand_model.candidate_id` -> **Passed**.
   - `exact_pred.status == "completed"` -> **Passed**.
   - `p_resolved == resolved_cand_path` -> **Passed**.
5. **Vulnerability Point:** The code never checked `exact_pred.execution_metadata["generation_id"]`!
6. Evaluation proceeded, superposed 3D coordinates, generated metrics, wrote snapshots, and committed an evaluation row in `structural_evaluations` referencing `pred_beta_1`.

### 2.2 Scope of Defect Across Resolution Paths
| Resolution Site | Prior Behavior | Flaw |
|---|---|---|
| **Site 1: Explicit `prediction_id`** (lines 658–685) | Checked candidate ID, status, path equality, SHA-256 | Allowed prediction with foreign `execution_metadata["generation_id"]` or non-canonical path |
| **Site 2: Fallback single match** (`len(path_matches) == 1`, lines 705–707) | Directly selected sole matching prediction | Allowed prediction with foreign `execution_metadata["generation_id"]` or foreign generation directory |
| **Site 3: Fallback multiple matches** (`len(path_matches) > 1`, lines 708–718) | Filtered by `p.execution_metadata.get("generation_id") == generation_id` | Correctly checked metadata, but did not assert canonical path or validate metadata format |
| **Site 4: Failed candidate persistence** (lines 945–969) | Resolved prediction by path or explicit ID | Did not validate generation identity for failed candidate records |

---

## 3. Corrective Implementation Details

### 3.1 Implementation File
Modified exactly one service file:
`backend/services/evaluation_service.py`

### 3.2 Authoritative Validation Function
Implemented `_validate_prediction_generation_identity` (lines 143–274):
```python
def _validate_prediction_generation_identity(
    prediction: Any,
    requested_generation_id: str,
    canonical_pred_root: Optional[Path] = None,
) -> None:
    """
    Assert that the structure prediction record has an authoritative generation
    identity matching the requested generation being evaluated.

    Enforces:
    1. If execution_metadata is present:
       - Must be a dictionary.
       - If 'generation_id' key is present:
         - Must be a non-empty string.
         - If clean_gid != requested_generation_id, raise StructurePredictionMismatchError.
         - If clean_gid == requested_generation_id, authoritative metadata match is satisfied.
       - If 'generation_id' key is absent:
         - Must establish generation identity via canonical output_structure_path.
    2. If execution_metadata is None or lacks 'generation_id':
       - Must check output_structure_path:
         - output_structure_path must be a non-empty string.
         - Path must be canonically partitioned under requested_generation_id
           (e.g., starts with '<generation_id>/' or 'results/predicted_structures/<generation_id>/'
           or is a descendant of canonical_pred_root / requested_generation_id).
         - If output_structure_path is missing, empty, or points outside the requested generation,
           raise StructurePredictionMismatchError.
    3. If execution_metadata specifies matching generation_id, but output_structure_path is also present
       and clearly partitioned under a DIFFERENT generation:
       - Raise StructurePredictionMismatchError (conflicting identity).

    Raises:
        StructurePredictionMismatchError: if generation identity cannot be established or mismatches.
    """
```

### 3.3 Integration Sites
1. **Explicit Resolution (`EvaluationService.evaluate_generation_candidate_structures`):**
   ```python
   _validate_prediction_generation_identity(
       prediction=exact_pred,
       requested_generation_id=generation_id,
       canonical_pred_root=canonical_pred_root,
   )
   ```
2. **Fallback Resolution:**
   - Single path match:
     ```python
     if len(path_matches) == 1:
         fallback_pred = path_matches[0]
         _validate_prediction_generation_identity(
             prediction=fallback_pred,
             requested_generation_id=generation_id,
             canonical_pred_root=canonical_pred_root,
         )
     ```
   - Disambiguated match:
     ```python
     if len(gen_matches) == 1:
         fallback_pred = gen_matches[0]
         _validate_prediction_generation_identity(
             prediction=fallback_pred,
             requested_generation_id=generation_id,
             canonical_pred_root=canonical_pred_root,
         )
     ```
3. **Failed Candidate Persistence Resolution:**
   Enclosed in exception-safe blocks so that unverified predictions are never associated with failed records.

### 3.4 Pre-Evaluation Fail-Closed Guarantee
The validation executes inside `session_scope(self._session_factory)` during the pre-evaluation verification phase (before structural alignment, before snapshot storage, and before database writes). When `StructurePredictionMismatchError` is raised:
- It bubbles up through `EvaluationService.evaluate_generation_candidate_structures()`.
- The database transaction rolls back cleanly.
- `in_memory_mutations` (lines 1058–1063) are never applied (metrics remain `None`).
- The internal cache `self._structural_evaluations` (lines 1064–1065) is never updated.
- Strictly 0 rows are committed to `structural_evaluations`.

---

## 4. Verification & Regression Protection Suite

### 4.1 Test Suite Structure
Created `tests/persistence/test_generation_identity_enforcement.py` containing 23 tests divided into 4 comprehensive groups:

| Group | Focus | Tests | Description |
|---|---|:---:|---|
| **Group A** | Explicit `prediction_id` Validation | 7 | A1 matching metadata succeeds; A2 alien metadata fails closed; A3 legacy missing metadata with canonical path succeeds; A4 missing metadata with foreign path fails closed; A5 non-dict metadata fails closed; A6 empty/whitespace metadata fails closed; A7 metadata matches but path conflicts fails closed. |
| **Group B** | Fallback (Implicit) Resolution | 6 | B1 unique match with matching metadata succeeds; B2 unique match with alien metadata fails closed; B3 multiple matches disambiguated by generation ID succeeds; B4 multiple matches none matching fails closed; B5 legacy missing metadata on canonical path succeeds; B6 missing metadata on foreign path fails closed. |
| **Group C** | Step 7T Experiments Replication | 6 | Full replication of Experiments A–F: Exp A baseline succeeds; Exp B candidate mismatch fails closed; Exp C (CRITICAL DEFECT CASE) conclusively fails closed with `StructurePredictionMismatchError` and 0 rows persisted; Exp D fallback collision fails closed; Exp E ambiguous collision disambiguation; Exp F table isolation assertion (0 rows). |
| **Group D** | Persistence & Transaction Integrity | 4 | D1 transaction rollback leaves 0 rows; D2 in-memory candidate metrics remain unmutated (`None`); D3 service cache remains unpopulated; D4 subsequent valid operation succeeds cleanly after rollback. |

### 4.2 Detailed Test Matrix
| Test Identifier | Category | Input Condition | Expected Result | Actual Result |
|---|---|---|---|:---:|
| `test_group_a1_explicit_matching_generation_metadata_succeeds` | Explicit | Matching metadata `{"generation_id": gen_id}` | Overall status completed, 1 evaluated row in DB | **PASSED** |
| `test_group_a2_explicit_mismatched_generation_metadata_fails_closed` | Explicit | Alien metadata `{"generation_id": "alien_gen"}` | `StructurePredictionMismatchError`, 0 rows in DB | **PASSED** |
| `test_group_a3_explicit_missing_metadata_canonical_path_succeeds` | Explicit | Legacy `execution_metadata=None`, canonical path | Evaluation succeeds, 1 evaluated row in DB | **PASSED** |
| `test_group_a4_explicit_missing_metadata_unrelated_path_fails_closed` | Explicit | Legacy `None`, path pointing to foreign generation | Fails closed with mismatch error, 0 rows in DB | **PASSED** |
| `test_group_a5_explicit_invalid_metadata_type_fails_closed` | Explicit | `execution_metadata="not_a_valid_dict"` | `StructurePredictionMismatchError`, 0 rows in DB | **PASSED** |
| `test_group_a6_explicit_empty_metadata_generation_id_fails_closed` | Explicit | `execution_metadata={"generation_id": "   "}` | `StructurePredictionMismatchError`, 0 rows in DB | **PASSED** |
| `test_group_a7_explicit_metadata_matches_but_path_conflicts_fails_closed` | Explicit | Matching metadata, path partitioned under foreign generation | Fails closed with mismatch error, 0 rows in DB | **PASSED** |
| `test_group_b1_fallback_unique_matching_metadata_succeeds` | Fallback | Single match with matching metadata | Evaluation succeeds, 1 evaluated row in DB | **PASSED** |
| `test_group_b2_fallback_unique_mismatched_metadata_fails_closed` | Fallback | Single match with alien metadata | `StructurePredictionMismatchError`, 0 rows in DB | **PASSED** |
| `test_group_b3_fallback_multiple_matches_disambiguated_by_generation_id` | Fallback | Multiple matches, 1 matching metadata | Disambiguates to target prediction, 1 evaluated row | **PASSED** |
| `test_group_b4_fallback_multiple_matches_none_matching_generation_fails_closed` | Fallback | Multiple matches, 0 matching metadata | `StructurePredictionMismatchError`, 0 rows in DB | **PASSED** |
| `test_group_b5_fallback_missing_metadata_canonical_path_succeeds` | Fallback | Single match, `None` metadata, canonical path | Evaluation succeeds, 1 evaluated row in DB | **PASSED** |
| `test_group_b6_fallback_missing_metadata_foreign_path_fails_closed` | Fallback | Single match, `None` metadata, foreign root path | Fails closed (0 evaluated, 1 failed, 0 DB rows) | **PASSED** |
| `TestStep7TExperimentsReplication::test_experiment_a_generation_alpha_baseline` | Exp A | Baseline Gen Alpha prediction & candidate | Evaluation succeeds, 1 evaluated row in DB | **PASSED** |
| `TestStep7TExperimentsReplication::test_experiment_b_cross_generation_candidate_mismatch` | Exp B | Candidate Alpha, Prediction Beta candidate ID | `StructurePredictionMismatchError`, 0 rows in DB | **PASSED** |
| `TestStep7TExperimentsReplication::test_experiment_c_step_7t_defect_case_rejection` | Exp C | Step 7T Defect: Candidate Alpha, Prediction Alpha, Artifact Alpha, Metadata Beta | **`StructurePredictionMismatchError` raised, 0 rows persisted** | **PASSED** |
| `TestStep7TExperimentsReplication::test_experiment_d_fallback_path_resolution_under_collision` | Exp D | Fallback with alien metadata | `StructurePredictionMismatchError`, 0 rows in DB | **PASSED** |
| `TestStep7TExperimentsReplication::test_experiment_e_ambiguous_collision_disambiguation` | Exp E | Two collision predictions sharing path | Disambiguates to Alpha, 1 evaluated row in DB | **PASSED** |
| `TestStep7TExperimentsReplication::test_experiment_f_full_database_isolation_assertion` | Exp F | Full table count assertion on mismatch | `COUNT(*) == 0` asserted | **PASSED** |
| `test_group_d1_database_rollback_on_generation_mismatch` | Integrity | Generation mismatch exception triggered | `COUNT(*) == 0` asserted in DB | **PASSED** |
| `test_group_d2_in_memory_metrics_unmutated_on_rejection` | Integrity | Rejection occurs | In-memory `structural_metrics.*` remain `None` | **PASSED** |
| `test_group_d3_service_cache_remains_unpopulated_on_rejection` | Integrity | Rejection occurs | `_structural_evaluations` cache empty | **PASSED** |
| `test_group_d4_subsequent_valid_evaluation_succeeds_after_rollback` | Integrity | Rejected operation followed by valid operation | Second operation commits cleanly (1 row) | **PASSED** |

---

## 5. Test Execution & Evidence

### 5.1 Test Execution Commands & Outputs

#### Command 1: New Test Suite
```powershell
.venv\Scripts\python.exe -m pytest tests/persistence/test_generation_identity_enforcement.py -v
```
**Exit Code:** 0  
**Output:**
```
============================= test session starts =============================
platform win32 -- Python 3.13.14, pytest-9.2.0, pluggy-1.6.0 -- D:\IPDP-2\.venv\Scripts\python.exe
cachedir: .pytest_cache
rootdir: D:\IPDP-2
plugins: anyio-4.9.0
collecting ... collected 23 items

tests/persistence/test_generation_identity_enforcement.py::test_group_a1_explicit_matching_generation_metadata_succeeds PASSED [  4%]
tests/persistence/test_generation_identity_enforcement.py::test_group_a2_explicit_mismatched_generation_metadata_fails_closed PASSED [  8%]
tests/persistence/test_generation_identity_enforcement.py::test_group_a3_explicit_missing_metadata_canonical_path_succeeds PASSED [ 13%]
tests/persistence/test_generation_identity_enforcement.py::test_group_a4_explicit_missing_metadata_unrelated_path_fails_closed PASSED [ 17%]
tests/persistence/test_generation_identity_enforcement.py::test_group_a5_explicit_invalid_metadata_type_fails_closed PASSED [ 21%]
tests/persistence/test_generation_identity_enforcement.py::test_group_a6_explicit_empty_metadata_generation_id_fails_closed PASSED [ 26%]
tests/persistence/test_generation_identity_enforcement.py::test_group_a7_explicit_metadata_matches_but_path_conflicts_fails_closed PASSED [ 30%]
tests/persistence/test_generation_identity_enforcement.py::test_group_b1_fallback_unique_matching_metadata_succeeds PASSED [ 34%]
tests/persistence/test_generation_identity_enforcement.py::test_group_b2_fallback_unique_mismatched_metadata_fails_closed PASSED [ 39%]
tests/persistence/test_generation_identity_enforcement.py::test_group_b3_fallback_multiple_matches_disambiguated_by_generation_id PASSED [ 43%]
tests/persistence/test_generation_identity_enforcement.py::test_group_b4_fallback_multiple_matches_none_matching_generation_fails_closed PASSED [ 47%]
tests/persistence/test_generation_identity_enforcement.py::test_group_b5_fallback_missing_metadata_canonical_path_succeeds PASSED [ 52%]
tests/persistence/test_generation_identity_enforcement.py::test_group_b6_fallback_missing_metadata_foreign_path_fails_closed PASSED [ 56%]
tests/persistence/test_generation_identity_enforcement.py::TestStep7TExperimentsReplication::test_experiment_a_generation_alpha_baseline PASSED [ 60%]
tests/persistence/test_generation_identity_enforcement.py::TestStep7TExperimentsReplication::test_experiment_b_cross_generation_candidate_mismatch PASSED [ 65%]
tests/persistence/test_generation_identity_enforcement.py::TestStep7TExperimentsReplication::test_experiment_c_step_7t_defect_case_rejection PASSED [ 69%]
tests/persistence/test_generation_identity_enforcement.py::TestStep7TExperimentsReplication::test_experiment_d_fallback_path_resolution_under_collision PASSED [ 73%]
tests/persistence/test_generation_identity_enforcement.py::TestStep7TExperimentsReplication::test_experiment_e_ambiguous_collision_disambiguation PASSED [ 78%]
tests/persistence/test_generation_identity_enforcement.py::TestStep7TExperimentsReplication::test_experiment_f_full_database_isolation_assertion PASSED [ 82%]
tests/persistence/test_generation_identity_enforcement.py::test_group_d1_database_rollback_on_generation_mismatch PASSED [ 86%]
tests/persistence/test_generation_identity_enforcement.py::test_group_d2_in_memory_metrics_unmutated_on_rejection PASSED [ 91%]
tests/persistence/test_generation_identity_enforcement.py::test_group_d3_service_cache_remains_unpopulated_on_rejection PASSED [ 95%]
tests/persistence/test_generation_identity_enforcement.py::test_group_d4_subsequent_valid_evaluation_succeeds_after_rollback PASSED [100%]

============================= 23 passed in 1.67s ==============================
```

#### Command 2: Pre-Existing Exact Artifact Suite
```powershell
.venv\Scripts\python.exe -m pytest tests/persistence/test_exact_artifact_persistence.py -v
```
**Exit Code:** 0  
**Output:** 32 passed in 1.78s.

#### Command 3: Full Persistence Suite
```powershell
.venv\Scripts\python.exe -m pytest tests/persistence/ -v
```
**Exit Code:** 0  
**Output:** 227 passed, 1 warning in 9.24s.

---

## 6. Invariant & Boundary Compliance

### 6.1 Mandatory Invariant Status
> **Invariant:** Every newly persisted structural evaluation must be calculated from the exact artifact bytes whose SHA-256 matches the associated prediction record. The selected structure prediction must have an authoritative generation identity matching the generation currently being evaluated.

- **Artifact Bytes & Hash Integrity:** Maintained and protected via repository-level validation, SHA-256 digest checks, and atomic payload storage.
- **Authoritative Generation Identity:** Rigorously enforced by `_validate_prediction_generation_identity`. Rejects mismatched metadata or non-canonical foreign paths before coordinates are evaluated or stored.

### 6.2 Migration Baseline & Dialect Safety
- **Migrations Added:** 0.
- **Migration Hashes Verified:**
  - `e51466dc8605`: `b182845ab495d83b340681ec7924e989ea3ba42f899909dca7f7aecd49ec3006` (Unchanged)
  - `f7a281c901e4`: `675fedf1ae9871168a0bf62f7b38ae1bb6668d195b91ffc8b04303be0f346a15` (Unchanged)
- **Production Database:** `data/ipdp.db` has not been connected to or modified (size: 53,248 bytes, timestamp: `16-11-2026 18:22:41`).

### 6.3 Git Working Tree & Repository State
- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Staged Files:** 0 (`git diff --cached --stat` empty).
- **Tracked Modified Files Preserved:** All 17 pre-existing modified files remain completely untouched.

---

## 7. Conclusion & Next Steps

Step 7U corrective implementation has resolved the generation-identity validation defect identified in Step 7T Experiment C:
1. `backend/services/evaluation_service.py` strictly validates generation identity across both explicit and fallback resolution paths.
2. Step 7T Experiment C now definitively fails closed with `StructurePredictionMismatchError` and persists 0 evaluation rows.
3. The 23 new regression tests in `tests/persistence/test_generation_identity_enforcement.py` and all 204 pre-existing persistence tests pass with zero regressions (227 total).
4. No migrations, database connections, git staging, or git commits were performed.

In accordance with project protocol, Milestone 1C-E5R remains pending independent verification. This implementation is submitted for independent acceptance audit in **Stage 2B – Step 7V**.
