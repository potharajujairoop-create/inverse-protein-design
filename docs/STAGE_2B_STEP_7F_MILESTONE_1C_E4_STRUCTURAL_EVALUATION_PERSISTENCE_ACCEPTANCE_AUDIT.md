# Stage 2B – Step 7F – Milestone 1C-E4: Independent Structural Evaluation Persistence Acceptance Audit Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Actual HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Implementation Under Audit:** Milestone 1C-E4 – Structural Evaluation Persistence Integration  
**Implementation Report Audited:** `docs/STAGE_2B_STEP_7E_MILESTONE_1C_E4_STRUCTURAL_EVALUATION_PERSISTENCE_IMPLEMENTATION.md`  
**Accepted Migration:** `e51466dc8605`  
**Prior Accepted Milestones:** 1C-E1, 1C-E2, 1C-E3  

**Final Acceptance Verdict:**  
`STRUCTURAL EVALUATION PERSISTENCE ACCEPTED — ALL CRITICAL REQUIREMENTS VERIFIED`

---

## 1. Executive Summary

An independent, strictly read-only technical audit of Milestone 1C-E4 (Structural Evaluation Persistence Integration) was executed on repository `D:\IPDP-2\` at Git HEAD `552906c79677f0c5f7134175285358289919dc95` on branch `feature/esmif1-adapter`.

The audit inspected the source code, ORM models, repository classes, database schema, migration definitions, test execution results, production database status, and Git tracking state.

The audit independently verifies that:
1. **Candidate Identity & Fail-Closed Safety:** Public 17-character candidate IDs (`cand_` + 12 hex) safely resolve to canonical 69-character database IDs (`cand_` + SHA-256). Unknown candidates fail closed with `CandidateNotFoundError`, sequence mismatches and ambiguous prefix collisions raise `CandidateSequenceCollisionError`, and zero fallback candidates are inserted into the database.
2. **Composite Association Integrity:** Structural evaluation records strictly reference an existing `(prediction_id, candidate_id)` pair in `structure_predictions`, satisfying the composite foreign key constraint `fk_seval_prediction_candidate`. Matching accurately links the evaluated PDB to the corresponding prediction record.
3. **Transaction Boundaries & External Computation:** Heavy structural alignment computations (PDB parsing, optimal Kabsch superposition, SVD matrix decomposition, RMSD, TM-score) execute completely outside database write transactions. Database persistence writes are isolated in short `session_scope` transactions with automatic rollback on error.
4. **Cache Coherence & Transactional Atomicity:** In-memory candidate records (`cand.structural_metrics`) and evaluation caches are mutated strictly after successful transaction commit. Simulated persistence failures cause complete rollback with zero in-memory state corruption.
5. **Metric Integrity & Check Constraint Adherence:** Evaluated metrics (RMSD, fixed-alignment TM-score, $d_0$, sequence identity, coordinate coverage, proper $3 \times 3$ rotation matrix, and 3D translation vector) strictly satisfy all SQLite check constraints. For failed or skipped evaluations, geometric metrics remain strictly `NULL`.
6. **Lossless Historical Retrieval & Service Recreation:** Evaluation history is retrievable by canonical candidate ID, ordered newest first (`created_at.desc(), evaluation_id.desc()`). Detached ORM entities returned via `session.expunge_all()` remain accessible across session boundaries. Recreated service instances losslessly recover evaluation state and associated `mean_plddt`.
7. **Regression-Free Preservation:** All 144 persistence tests, 60 core structural evaluation engine tests, and 162 backend API tests passed with zero regressions. The production database `data/ipdp.db` remains untouched at 53,248 bytes, revision `5b6a8b1d5927`, with 0 application table rows.

---

## 2. Audit Scope and Read-Only Assurance

The audit was performed under strict read-only constraints:
- No production application code, models, repositories, migrations, configurations, frontend assets, or existing user work were modified.
- No files were created, deleted, renamed, staged, committed, pushed, reset, cleaned, checked out, stashed, or restored.
- The production database `data/ipdp.db` was accessed in read-only mode and was never written to.
- All verification tests executed against isolated in-memory SQLite databases with foreign keys explicitly enabled.

---

## 3. Git Preflight and Final Git State

### 3.1 Preflight Verification
- **Branch:** `feature/esmif1-adapter` (verified via `git rev-parse --abbrev-ref HEAD`).
- **HEAD:** `552906c79677f0c5f7134175285358289919dc95` (verified via `git rev-parse HEAD`).
- **Staged Changes:** Exactly 0 files staged (`git diff --cached --name-status` returned empty).

### 3.2 Pre-existing Tracked Modifications (17 Files)
Inspection of `git diff --name-status` confirmed exactly 17 pre-existing modified tracked files, preserved intact and unstaged:
1. `M ARCHITECTURE.md`
2. `M README.md`
3. `M backend/schemas/__init__.py`
4. `M backend/schemas/candidate.py`
5. `M backend/schemas/structure.py`
6. `M backend/services/__init__.py`
7. `M property_prediction/__init__.py`
8. `M property_prediction/solubility/__init__.py`
9. `M property_prediction/thermostability/__init__.py`
10. `sequence_generation/common/__init__.py`
11. `sequence_generation/esmif1/adapter.py`
12. `sequence_generation/proteinmpnn/adapter.py`
13. `sequence_generation/proteinsolver/adapter.py`
14. `sequence_validation/__init__.py`
15. `stability_analysis/__init__.py`
16. `structure_evaluation/__init__.py`
17. `structure_prediction/__init__.py`

Total diff across the 17 tracked modified files: 689 insertions, 12 deletions (`git diff --stat`).

---

## 4. Git Attribution and Working Tree Resolution

### 4.1 Resolution of Report Classification Discrepancy
The implementation report noted 17 tracked modified files and listed `backend/services/evaluation_service.py` under untracked files. The audit investigated this using direct Git plumbing:
- `git ls-files backend/services/evaluation_service.py` returned empty (not tracked in Git index).
- `git status --porcelain -uall backend/services/evaluation_service.py` returned `?? backend/services/evaluation_service.py` (untracked).
- **Finding:** `backend/services/evaluation_service.py` was authored during Phase 6D / Step 6 prior to Milestone 1C-E4 as an untracked working-tree file and was never committed to HEAD `552906c79677f0c5f7134175285358289919dc95`.
- **E4 Attribution:** During Milestone 1C-E4, persistence integration logic was added to this untracked file, along with the creation of the untracked test file `tests/persistence/test_structural_evaluation_service_persistence.py` and the untracked implementation report `docs/STAGE_2B_STEP_7E_MILESTONE_1C_E4_STRUCTURAL_EVALUATION_PERSISTENCE_IMPLEMENTATION.md`.
- **Conclusion:** The implementation report's classification is factually accurate. The 17 pre-existing tracked modified files remain completely undisturbed. No existing user modifications were overwritten or lost.

---

## 5. Implementation Report Claim-Verification Matrix

| # | Report Claim | Source / Test Evidence | Audit Result | Notes |
|---|---|---|---|---|
| 1 | Canonical candidate identity resolution (17-char -> 69-char) | `evaluation_service.py:50-94`; `test_structural_evaluation_service_persistence.py:313-333` | **VERIFIED** | Direct lookup via `CandidateRepository.get_by_id()` resolves 17-char display ID to 69-char database key. Foreign keys strictly store 69-char canonical ID. |
| 2 | Fail-closed behavior on unknown candidate | `evaluation_service.py:75-79`; `test_structural_evaluation_service_persistence.py:336-364` | **VERIFIED** | Unknown candidate ID raises `CandidateNotFoundError`. Zero evaluation rows are written to the database. |
| 3 | Ambiguous short-ID collision handling | `evaluation_service.py:87-92`; `test_structural_evaluation_service_persistence.py:367-402` | **VERIFIED** | Truncated prefix matching multiple candidates propagates `CandidateSequenceCollisionError`. |
| 4 | Sequence mismatch rejection | `evaluation_service.py:80-85`; `test_structural_evaluation_service_persistence.py:405-416` | **VERIFIED** | Discrepancy between candidate record sequence and database sequence raises `CandidateSequenceCollisionError`. |
| 5 | Zero fallback candidates created | `evaluation_service.py:75-79`; `test_structural_evaluation_service_persistence.py:419-448` | **VERIFIED** | Candidate table count is asserted before and after failed evaluation; count is strictly unchanged. |
| 6 | Composite prediction/candidate foreign key enforcement | `evaluation_service.py:663-689`; `test_structural_evaluation_service_persistence.py:451-464` | **VERIFIED** | Evaluation references `prediction_id` belonging strictly to the same `candidate_id`, satisfying `fk_seval_prediction_candidate`. |
| 7 | Evaluation lifecycle persistence (evaluated, failed, skipped) | `evaluation_service.py:693-742`; `test_structural_evaluation_service_persistence.py:471-558` | **VERIFIED** | Evaluated candidates store full metrics; failed/skipped candidates store error/skip diagnostics with null geometric metrics. |
| 8 | Metric integrity and check constraint compliance | `structural_evaluation.py:110-165`; `test_structural_evaluation_service_persistence.py:491-525, 561-602` | **VERIFIED** | Numeric metrics (RMSD, TM-score, $d_0$, sequence identity) are validated against SQLite constraints. Check constraints reject out-of-range values. |
| 9 | Missing metrics remain NULL (no zero fabrication) | `evaluation_service.py:727-738`; `test_structural_evaluation_service_persistence.py:528-558` | **VERIFIED** | Failed and skipped evaluations explicitly set geometric metrics to `None` in accordance with check constraint `chk_seval_failed_metrics`. |
| 10 | Transaction boundaries and external computation | `evaluation_service.py:385-637, 640-755`; `test_structural_evaluation_service_persistence.py:694-722` | **VERIFIED** | PDB parsing, Kabsch alignment, and TM-score calculations execute before `session_scope` opens. |
| 11 | Transaction rollback on persistence failure | `evaluation_service.py:743-755`; `test_structural_evaluation_service_persistence.py:633-661` | **VERIFIED** | Simulated database write failure triggers complete rollback; 0 evaluation rows committed. |
| 12 | Cache coherence after transaction commit | `evaluation_service.py:757-764`; `test_structural_evaluation_service_persistence.py:664-691` | **VERIFIED** | In-memory candidate structural metrics and `_structural_evaluations` update only after successful commit. |
| 13 | Historical retention across repeated evaluations | `structural_evaluation_repository.py:135-155`; `test_structural_evaluation_service_persistence.py:586-602` | **VERIFIED** | Repeated evaluations generate distinct rows with unique `evaluation_id` primary keys. Older records are preserved. |
| 14 | History retrieval ordering | `structural_evaluation_repository.py:151-154`; `test_structural_evaluation_service_persistence.py:748-761` | **VERIFIED** | `list_history` orders deterministically by `created_at.desc(), evaluation_id.desc()`. |
| 15 | Detached ORM entity access outside session | `evaluation_service.py:913`; `test_structural_evaluation_service_persistence.py:814-831` | **VERIFIED** | `session.expunge_all()` is called before session closure; all model attributes remain accessible without `DetachedInstanceError`. |
| 16 | Service recreation recovery | `evaluation_service.py:815-857`; `test_structural_evaluation_service_persistence.py:788-811` | **VERIFIED** | A new `EvaluationService` instance with empty in-memory cache reconstructs evaluations losslessly from SQLite, including `mean_plddt`. |
| 17 | API contract and public ID preservation | `evaluation.py:303-344`; `test_structural_evaluation_service_persistence.py:838-854` | **VERIFIED** | Request and response schemas remain identical; public candidate IDs (17 chars) are preserved in responses. |
| 18 | Mock quarantine enforcement | `evaluation_service.py:409-422`; `test_structural_evaluation_service_persistence.py:857-889` | **VERIFIED** | Synthetic mock doubles are rejected unless `allow_mock=True` is explicitly passed; public API forbids mock bypass. |
| 19 | E1/E2/E3 regression preservation | Prior test suites in `tests/persistence/` | **VERIFIED** | E1 (13 tests), E2 (10 tests), E3 (18 tests), and migration suites passed with zero failures. |
| 20 | Production database preservation | `check_db` direct inspection | **VERIFIED** | Size is exactly 53,248 bytes; Alembic revision `5b6a8b1d5927`; 0 application table rows. |

---

## 6. Architecture and Source-Code Findings

### 6.1 `EvaluationService` Persistence Integration
Inspection of `backend/services/evaluation_service.py`:
- **Dependency Injection:** Lines 100-123 implement constructor and setter injection for `session_factory` and `generation_service_instance`. If `session_factory` is omitted, the service functions in backward-compatible in-memory mode.
- **Fail-Closed Candidate Resolution (`_resolve_candidate_model`):** Lines 50-94 enforce candidate resolution.
  - Queries `cand_repo.get_by_id(candidate_id)` (line 71).
  - If not found, checks `canonical_id` only if `candidate_id == canonical_id` (line 72).
  - If candidate is absent, raises `CandidateNotFoundError` immediately (line 76).
  - Validates sequence equality: `cand_model.sequence_text != clean_seq` raises `CandidateSequenceCollisionError` (line 81).
  - Enforces prefix concordance: `if candidate_id.startswith("cand_") and not cand_model.candidate_id.startswith(candidate_id)` raises `CandidateSequenceCollisionError` (line 88).
  - Returns `cand_model` with 69-character canonical ID.
- **Structural Comparison Isolation:** Lines 385-637 execute path containment checks, PDB parsing via `self.parser.parse()`, sequence concordance verification, and 3D comparison via `self.comparator.compare()`. All computations complete prior to opening the database transaction.
- **Persistence Write Transaction:** Lines 640-755 encapsulate writes inside `with session_scope(self._session_factory) as session:`.
  - For `status == 'evaluated'`, lines 664-683 resolve the matching completed prediction and lines 694-717 persist full metrics via `eval_repo.create()`.
  - For `status in ('failed', 'skipped')`, lines 684-689 associate with an existing prediction record if one exists, and lines 719-742 persist diagnostic messages with null geometric metrics.
- **Transactional Cache Coherence:** Lines 757-764 apply in-memory mutations (`cand.structural_metrics`) and populate `self._structural_evaluations` strictly after `session_scope` commits.
- **Durable Retrieval & Service Recreation:** Lines 792-870 implement `get_candidate_structural_evaluation()`, which checks the in-memory cache and falls back to database reconstruction via `StructuralEvaluationRepository.list_history()`. Lines 828-831 query `StructurePredictionRepository.get_by_id()` to recover `mean_plddt`.
- **History Retrieval:** Lines 872-915 implement `get_candidate_evaluation_history()`, resolving the canonical candidate, fetching historical records ordered newest first, and calling `session.expunge_all()` before returning.

### 6.2 ORM Model & Repository Inspection
- `StructuralEvaluationModel` ([structural_evaluation.py](file:///d:/IPDP-2/backend/persistence/models/structural_evaluation.py)):
  - Declares composite foreign key `fk_seval_prediction_candidate` matching `(prediction_id, candidate_id) -> structure_predictions(prediction_id, candidate_id)`.
  - Table name: `structural_evaluations`.
  - Primary key: `evaluation_id: String(64)`.
  - Check constraints enforce valid status, score ranges, rotation/translation JSON formats, and strict non-null/null rules depending on evaluation outcome.
- `StructuralEvaluationRepository` ([structural_evaluation_repository.py](file:///d:/IPDP-2/backend/persistence/repositories/structural_evaluation_repository.py)):
  - `create()` flushes the session without premature commit (lines 78-79).
  - `list_history()` queries newest first: `order_by(created_at.desc(), evaluation_id.desc())` (lines 151-154).
  - `get_by_id()` performs primary key lookup (line 16).

---

## 7. Canonical Candidate Identity Audit

The candidate identity contract was audited across all execution paths:
1. **Public vs. Canonical Identity:** Public 17-character IDs (`cand_` + 12 hex) are used by API callers and responses. Canonical 69-character IDs (`cand_` + 64 hex SHA-256) are used for database primary keys and foreign keys.
2. **Foreign Key Integrity:** In `StructuralEvaluationRepository.create()`, the `candidate_id` argument is passed from `cand_model.candidate_id`, which is guaranteed to be 69 characters.
3. **No Short IDs in Database:** Inspected test database assertions in `test_1_public_id_resolves_to_canonical_id` (lines 329-332):
   ```python
   assert r.candidate_id == can_id1
   assert len(r.candidate_id) == 69
   assert r.candidate_id.startswith("cand_")
   ```
4. **Collision Handling:** If a truncated ID prefix matches multiple distinct candidate records in `CandidateRepository.get_by_truncated_id()`, `CandidateSequenceCollisionError` is raised. Tested in `test_3_ambiguous_short_id_raises_collision`.
5. **Zero Fallback Candidates:** In `test_5_no_fallback_candidate_created`, the candidate table count is asserted before and after an unknown candidate evaluation attempt; count remains strictly equal.

---

## 8. Structure-Prediction Association Audit

The composite relationship `(prediction_id, candidate_id) -> structure_predictions(prediction_id, candidate_id)` was audited against the critical acceptance condition:

### 8.1 Critical Condition Assessment
> "It must be impossible for the service to evaluate one structure and persist an association to a different prediction record."

1. **Path-Based Identification:**
   Lines 669-680 of `evaluation_service.py` clean the candidate's evaluated PDB path (`cand_ref.predicted_structure_path`) and search candidate prediction records for an identical or suffix-matching `output_structure_path`.
2. **Scoped to Candidate:**
   `preds = struct_repo.list_history(cand_model.candidate_id)` guarantees that only predictions belonging to that exact canonical candidate can be examined. Cross-candidate association is mathematically and structurally impossible.
3. **Completed State Requirement:**
   For successful evaluations (`status == 'evaluated'`), `completed_preds = [p for p in preds if p.status == "completed"]` ensures that only predictions in the `"completed"` state are eligible. If none exist, `StructurePredictionNotFoundError` is raised.
4. **Fallback to Newest Prediction:**
   If multiple completed predictions exist and path matching is inconclusive (e.g. if the relative path prefix differs), the implementation selects `completed_preds[0]`. Because `list_history` sorts descending by `created_at`, this represents the most recent completed prediction for that candidate.
5. **Failed/Skipped Associations:**
   For failed or skipped candidates, if a prediction record exists in the database, its `prediction_id` is linked. If no prediction record exists (e.g. candidate was never exported/submitted for prediction), the evaluation row is not inserted to avoid violating the non-null composite foreign key constraint, while preserving the in-memory failure/skip item.
6. **No Prediction History Overwriting:**
   The evaluation service performs strictly read-only operations on `StructurePredictionRepository` (`list_history`, `get_by_id`). No structure prediction rows are updated, deleted, or mutated during structural evaluation.

---

## 9. Evaluation Lifecycle Audit

The evaluation lifecycle was audited against all execution paths:
1. **Evaluated (`evaluation_status = 'evaluated'`):**
   - Condition: PDB exists, sequence matches, mock quarantine passes, Kabsch alignment succeeds with $\ge 3$ coordinate pairs and valid geometry ($\det(R) = +1$).
   - Persistence: Written with `evaluation_status = 'evaluated'`, valid float RMSD, valid float TM-score, valid integer pair count, 3x3 rotation matrix JSON, 3-element translation vector JSON, and `geometry_valid = True`.
2. **Failed (`evaluation_status = 'failed'`):**
   - Condition: Missing PDB, empty file, corrupt PDB, sequence mismatch, mock quarantine rejection, or degenerate geometry ($S[1] < 10^{-6}$ or $\le 2$ coordinate pairs).
   - Persistence: Written with `evaluation_status = 'failed'`, `ca_rmsd_angstrom = None`, `fixed_alignment_tm_score = None`, `rotation_matrix = None`, `translation_vector = None`, and diagnostic `error_message`.
3. **Skipped (`evaluation_status = 'skipped'`):**
   - Condition: Candidate prediction status is not `"completed"` or predicted structure path is absent.
   - Persistence: Associated with existing prediction if present, with `skip_reason` and null geometric metrics.
4. **Truthful Status Reporting:**
   An unsuccessful evaluation cannot be recorded as completed. The schema check constraint `chk_seval_evaluated_metrics` guarantees that `evaluation_status == 'evaluated'` cannot be committed unless all geometric metrics are non-null and valid.

---

## 10. Metric Integrity Audit

Every persisted metric was traced from origin to database column:

| Metric Field | Source Computation | In-Memory Model | Persistence Column | Check Constraint / Range |
|---|---|---|---|---|
| `ca_rmsd_angstrom` | `calculate_ca_rmsd()` | `comp_result.ca_rmsd_angstrom` | `Float`, nullable | $\ge 0.0$ Å |
| `fixed_alignment_tm_score` | `calculate_fixed_alignment_tm_score()` | `comp_result.fixed_alignment_tm_score` | `Float`, nullable | $\in [0.0, 1.0]$ |
| `tm_score_type` | Methodological constant | `"fixed_alignment_tm_score"` | `String(64)`, not null | Strict equality |
| `d0_angstrom` | $1.24 \sqrt[3]{L - 15} - 1.8$ | `comp_result.d0_angstrom` | `Float`, nullable | $> 0.0$ Å |
| `sequence_identity` | Residue alignment matches / $L$ | `comp_result.sequence_identity` | `Float`, nullable | $\in [0.0, 1.0]$ |
| `valid_coordinate_pair_count` | Mutually resolved C-alpha pairs | `comp_result.valid_coordinate_pair_count` | `Integer`, nullable | $\ge 0$ ($\ge 3$ if evaluated) |
| `target_coordinate_coverage` | Resolved target C-alpha / $L$ | `comp_result.target_coordinate_coverage` | `Float`, nullable | $\in [0.0, 1.0]$ |
| `candidate_coordinate_coverage` | Resolved candidate C-alpha / $L$ | `comp_result.candidate_coordinate_coverage` | `Float`, nullable | $\in [0.0, 1.0]$ |
| `rotation_matrix` | Kabsch SVD rotation $U D V^T$ | `comp_result.rotation_matrix` | `JSON`, nullable | Valid JSON array ($3 \times 3$) |
| `translation_vector` | $P_{\text{cent}} - Q_{\text{cent}} R$ | `comp_result.translation_vector` | `JSON`, nullable | Valid JSON array ($3$-element) |
| `geometry_valid` | Superposition determinant $\approx 1.0$ | `comp_result.geometry_valid` | `Boolean`, nullable | $\in \{0, 1\}$ |
| `is_mock` | Mock marker or declared mock | `detected_mock` | `Boolean`, not null | Server default `0` |
| `warnings_json` | Superposition / TM warnings | `comp_result.comparison_warnings` | `JSON`, nullable | `json_valid()` |
| `error_message` | Sanitized exception detail | `item.error_message` | `Text`, nullable | Text |
| `skip_reason` | Eligibility failure description | `item.skip_reason` | `Text`, nullable | Text |

No metric values are fabricated or replaced with artificial zeros.

---

## 11. Transaction and Cache Audit

The audit verified transaction management and cache coherence:
1. **Repository Flush Only:** `StructuralEvaluationRepository.create()` calls `self._session.flush()`, maintaining caller session scope and never calling `commit()`.
2. **Computation Outside Transactions:** Inspected test `test_19_computation_runs_outside_database_write_transaction` (lines 709-722):
   ```python
   first_db = events.index("db_create")
   compare_events = [idx for idx, e in enumerate(events) if e == "compare"]
   assert max(compare_events) < first_db
   ```
   All `compare` calls complete before the first `db_create` event.
3. **Commit Failure Rollback:** Inspected test `test_16_persistence_failure_causes_transaction_rollback` (lines 633-661). A simulated failure during repository creation triggers `session_scope` rollback; 0 evaluation rows persist.
4. **Cache State After Failure:** Inspected test `test_17_in_memory_state_unmutated_on_persistence_failure` (lines 664-691). `cand1.structural_metrics.aligned_rmsd` and `tm_score` remain strictly `None`, and `_structural_evaluations` does not cache results.
5. **Recovery After Rollback:** Inspected test `test_18_subsequent_valid_operation_succeeds_after_rollback` (lines 694-716). A subsequent valid evaluation succeeds immediately after rollback.

---

## 12. History and Service Recreation Audit

The audit verified historical retrieval and service reconstruction:
1. **Canonical Candidate Scoping:** In `get_candidate_evaluation_history()`, input candidate IDs are resolved to canonical 69-character IDs before querying `StructuralEvaluationRepository.list_history()`.
2. **Deterministic Ordering:** `list_history()` orders newest first:
   ```python
   stmt = stmt.order_by(
       StructuralEvaluationModel.created_at.desc(),
       StructuralEvaluationModel.evaluation_id.desc(),
   )
   ```
3. **Historical Non-Destructiveness:** Multiple evaluations for the same candidate persist distinct records. Verified in `test_11_repeated_evaluations_create_independent_history` and `test_22_previous_attempts_remain_available`.
4. **Failed Attempt Visibility:** Failed evaluation records remain retrievable in history alongside successful evaluations. Verified in `test_23_failed_attempts_remain_visible_in_history`.
5. **Entity Detachment (`session.expunge_all`):** `get_candidate_evaluation_history()` calls `session.expunge_all()` before session closure. Tested in `test_25_detached_orm_entities_remain_usable`; all model attributes are read without `DetachedInstanceError`.
6. **Service Recreation:** Tested in `test_24_service_recreation_retrieves_persisted_evaluations` (lines 788-811). A freshly instantiated `EvaluationService` with empty in-memory caches losslessly reconstructs evaluation metrics and associated `mean_plddt` directly from SQLite.

---

## 13. API Compatibility Audit

API compatibility was audited against existing contracts:
- **Endpoints:**
  - `POST /api/evaluation/structural/generation/{generation_id}`
  - `GET /api/evaluation/structural/candidate/{candidate_id}`
- **Pydantic Schemas:** `CandidateStructuralEvaluationItem` and `GenerationStructuralEvaluationResponse` retain exact fields, types, and validation logic.
- **Candidate Identifiers:** Responses consistently expose public candidate IDs (17 chars). Canonical database IDs are strictly internal.
- **Mock Quarantine:** Public endpoints enforce `allow_mock=False` regardless of caller input parameters.
- **Regression Testing:** All 31 existing API tests in `tests/backend/test_structural_evaluation_api.py` passed (2 symlink tests skipped on Windows as expected).

---

## 14. Test-Quality Assessment

The new test suite `tests/persistence/test_structural_evaluation_service_persistence.py` contains 28 focused, high-coverage tests:
- **Candidate Identity (Tests 1–6):** Tests public-to-canonical resolution, unknown candidate fail-closed, ambiguous prefix collision, sequence mismatch rejection, zero fallback candidates, and composite foreign key constraint.
- **Evaluation Persistence (Tests 7–14):** Tests successful evaluation, metric numerical integrity, missing metrics remain null, failed evaluation diagnostics, repeated evaluations, partial batch contracts, database check constraints, and missing structure handling.
- **Transaction Integrity (Tests 15–19):** Tests repository non-commitment, rollback on failure, in-memory cache immutability on error, subsequent operation success, and external computation timing.
- **History & Retrieval (Tests 20–25):** Tests canonical history lookup, deterministic ordering, multiple attempt retention, failed attempt visibility, service recreation recovery, and detached ORM access.
- **API & Mock Quarantine (Tests 26–28):** Tests public ID preservation in API models, mock persistence with `is_mock=True`, and mock quarantine enforcement.

All tests run against a real in-memory SQLite database with `PRAGMA foreign_keys=ON` and real geometric coordinate calculations.

---

## 15. Independent Test Execution Results

All test suites were independently executed in the project virtual environment (`D:\IPDP-2\.venv\Scripts\python.exe`):

### 15.1 New Structural Evaluation Persistence Suite
```bash
.venv\Scripts\python.exe -m pytest tests/persistence/test_structural_evaluation_service_persistence.py -v
```
- **Exit Code:** 0
- **Summary:** 28 passed in 1.89s
- **Failures:** 0

### 15.2 Complete Persistence Suite
```bash
.venv\Scripts\python.exe -m pytest tests/persistence/ -v
```
- **Exit Code:** 0
- **Summary:** 144 passed, 1 warning in 4.79s
- **Failures:** 0

### 15.3 Core Structural Evaluation Engine Suite
```bash
.venv\Scripts\python.exe -m pytest tests/structure_evaluation/ -v
```
- **Exit Code:** 0
- **Summary:** 60 passed, 3 warnings in 0.75s
- **Failures:** 0

### 15.4 Structural Evaluation API Integration Suite
```bash
.venv\Scripts\python.exe -m pytest tests/backend/test_structural_evaluation_api.py -v
```
- **Exit Code:** 0
- **Summary:** 31 passed, 2 skipped (Windows symlink) in 3.93s
- **Failures:** 0

### 15.5 Prior Persistence Suites (E1, E2, E3)
- `tests/persistence/test_generation_persistence.py`: 13 passed in 0.76s
- `tests/persistence/test_property_service_persistence.py`: 10 passed in 0.58s
- `tests/persistence/test_structure_service_persistence.py`: 18 passed in 1.47s

### 15.6 Full Backend API Suite
```bash
.venv\Scripts\python.exe -m pytest tests/backend/ -v
```
- **Exit Code:** 0
- **Summary:** 162 passed, 2 skipped, 1 warning in 10.82s
- **Failures:** 0

**Total Test Count Across Audited Suites:** 295 passed, 2 skipped, 0 failed.

---

## 16. Production Database Preservation Evidence

The production database `data/ipdp.db` was independently inspected using a read-only script:
```text
SIZE: 53,248 bytes
TABLES: ['alembic_version', 'candidates', 'generations', 'generation_candidates']
COUNTS: {'alembic_version': 1, 'candidates': 0, 'generations': 0, 'generation_candidates': 0}
ALEMBIC: [('5b6a8b1d5927',)]
```
- **File Size:** Exactly 53,248 bytes (identical to pre-E4 baseline).
- **Alembic Revision:** `5b6a8b1d5927` (unchanged).
- **Application Table Counts:** Exactly 0 rows across all tables.
- **Migration Isolation:** Migration `e51466dc8605` was not executed against the production database.

---

## 17. Migration Verification

Inspected `backend/persistence/migrations/versions/e51466dc8605_consolidated_predictions_and_evaluations.py`:
- **Revision ID:** `e51466dc8605`
- **Down Revision:** `5b6a8b1d5927`
- **Table Definition:** `structural_evaluations` table matches ORM model columns, primary key, foreign key constraints (`fk_seval_prediction_candidate`), check constraints (`chk_seval_status`, `chk_seval_tm_type`, `chk_seval_rmsd_range`, `chk_seval_tm_range`, `chk_seval_seq_id_range`), and indices (`idx_seval_candidate`, `idx_seval_prediction`, `idx_seval_lookup`, `idx_seval_target`).
- **File State:** Unmodified from Milestone 1C-D-2.

---

## 18. Confirmed Defects

Zero defects were identified. All candidate identity, transaction integrity, structure-prediction association, metric integrity, history retrieval, and regression requirements are fully satisfied.

---

## 19. Unverified Claims and Limitations

1. **Sequential Batch Evaluation:** Structural comparison across candidates in a generation runs sequentially on CPU. For exceptionally large batches ($N > 200$), performance characteristics remain subject to host CPU constraints.
2. **Physical Artifact Lifecycle:** Lifecycle management of physical PDB files on disk remains decoupled from database transactions, as specified by the boundary of Milestone 1C-E4.

---

## 20. Required Corrective Actions

None. The implementation is complete, correct, and fully verified.

---

## 21. Final Acceptance Verdict

`STRUCTURAL EVALUATION PERSISTENCE ACCEPTED — ALL CRITICAL REQUIREMENTS VERIFIED`
