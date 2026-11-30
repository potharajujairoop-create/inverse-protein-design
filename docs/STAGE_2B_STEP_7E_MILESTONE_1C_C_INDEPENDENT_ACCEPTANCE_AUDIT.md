# Stage 2B – Step 7E – Milestone 1C-C: Independent Structural Evaluation Persistence Acceptance Audit Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Audit Date:** 2026-11-16  
**Auditor:** Independent Technical Auditor / Persistence Specialist (Antigravity)  
**Status:** **IMPLEMENTATION ACCEPTED**  

---

## 1. Executive Summary & Verdict

### **FINAL VERDICT: IMPLEMENTATION ACCEPTED**

A rigorous, strictly read-only technical audit of Milestone 1C-C (Structural Evaluation Persistence Implementation) was performed against the codebase, active SQLite runtime, Alembic migration metadata, and test suites.

### Key Audit Findings
1. **Model & Relational Architecture:** `StructuralEvaluationModel` implements all required fields, data types, nullability rules, and indexes. It correctly enforces both direct candidate foreign key (`candidates.candidate_id`) and composite prediction/candidate foreign key (`structure_predictions(prediction_id, candidate_id)`), both with `ON DELETE RESTRICT`. Mismatched cross-candidate predictions are strictly rejected at the database level.
2. **Database Constraint Integrity:** All 15 database CHECK constraints (status domain, evaluated requirements with NULL-safe geometry, failed/skipped metric and transformation NULL enforcement, JSON syntax validation via `json_valid()`, numerical range checks, and boolean domain enforcement) are active in table metadata and verified empirically against SQLite.
3. **SQL NULL vs JSON `null`:** The use of `JSON(none_as_null=True)` guarantees that Python `None` maps to SQL `NULL` rather than JSON `'null'` text, ensuring strict compliance with `chk_seval_failed_metrics`.
4. **Historical Record Preservation & Repository Discipline:** `StructuralEvaluationRepository` implements flush-only transaction discipline (`create()` flushes without committing), exposes zero `update()` or `delete()` methods, and applies deterministic ordering via `created_at.desc(), evaluation_id.desc()` (history) and `created_at.asc(), evaluation_id.asc()` (queries).
5. **Test Coverage & Zero Regressions:**
   - 17/17 focused structural evaluation persistence tests pass.
   - 75/75 total persistence tests pass.
   - 162/162 backend tests pass (2 skipped).
   - Zero mapper warnings or errors emitted (`configure_mappers()` verified with `-W error`).
6. **Git Preservation:** Branch `feature/esmif1-adapter` and HEAD `552906c79677f0c5f7134175285358289919dc95` are unchanged. All 17 pre-existing modified tracked files remain intact. Only authorized persistence components and documentation were introduced.

---

## 2. Git and Scope Audit

### 2.1 Git Status Verification
- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Staged Changes:** Exactly `0`.
- **Pre-existing Modified Tracked Files:** Exactly `17` (untouched, verified via `git diff --stat`):
  - `ARCHITECTURE.md`
  - `README.md`
  - `backend/schemas/__init__.py`
  - `backend/schemas/candidate.py`
  - `backend/schemas/structure.py`
  - `backend/services/__init__.py`
  - `property_prediction/__init__.py`
  - `property_prediction/solubility/__init__.py`
  - `property_prediction/thermostability/__init__.py`
  - `sequence_generation/common/__init__.py`
  - `sequence_generation/esmif1/adapter.py`
  - `sequence_generation/proteinmpnn/adapter.py`
  - `sequence_generation/proteinsolver/adapter.py`
  - `sequence_validation/__init__.py`
  - `stability_analysis/__init__.py`
  - `structure_evaluation/__init__.py`
  - `structure_prediction/__init__.py`
- **Untracked File Baseline:** The pre-implementation baseline was 300 files. Post-implementation shows 304 untracked files, corresponding exactly to the baseline + 4 newly created authorized files (`structural_evaluation.py`, `structural_evaluation_repository.py`, `test_structural_evaluation_persistence.py`, and implementation report).

### 2.2 Investigation of Modified Pre-Existing Files

| File | Exact Changed Symbols | Necessity & Scope Authority | Effect on Existing Behavior | Unrelated Changes? |
|---|---|---|---|---|
| `backend/persistence/models/structure.py` | Added `UniqueConstraint("prediction_id", "candidate_id", name="uq_spred_prediction_candidate")`; added relationship `structural_evaluations` | **Required by composite FK contract**. The composite FK `(prediction_id, candidate_id)` on `structural_evaluations` requires a matching UNIQUE or PRIMARY KEY on the target table. | None. `prediction_id` is already the primary key, so the composite constraint is logically redundant for uniqueness but syntactically required for composite FK reference. All existing structure persistence tests pass (21/21). | None |
| `backend/persistence/models/generation.py` | Added relationship `structural_evaluations = relationship(...)` on `CandidateModel` with `overlaps="prediction,structural_evaluations"` | **Authorized relational navigation**. Permits bidirectional ORM navigation from candidate to evaluations. | None. Does not alter candidate persistence, hashing, or provenance behavior. All generation and candidate tests pass. | None |
| `backend/persistence/models/__init__.py` | Exported `StructuralEvaluationModel` | **Explicitly permitted**. Makes new model discoverable by Base.metadata and Alembic. | None | None |
| `backend/persistence/repositories/__init__.py` | Exported `StructuralEvaluationRepository` | **Explicitly permitted**. Discovers repository in persistence layer. | None | None |
| `backend/persistence/__init__.py` | Exported `StructuralEvaluationModel`, `StructuralEvaluationRepository` | **Explicitly permitted**. Top-level persistence discovery. | None | None |

### 2.3 Status of `uq_spred_prediction_candidate`
- **Finding:** The composite unique constraint `uq_spred_prediction_candidate` was **newly introduced** in `backend/persistence/models/structure.py` during Milestone 1C-C.
- **Justification:** In relational database systems (and specifically SQLite/PostgreSQL), a composite foreign key referencing multiple columns (`(prediction_id, candidate_id)`) cannot reference the target table unless the target table defines an explicit composite `UNIQUE` constraint on those exact columns. Because `prediction_id` is already unique, adding this composite constraint introduces zero logical overhead, causes zero performance degradation, and was strictly required to satisfy the composite foreign key requirement specified in the Milestone 1C-C prompt.

---

## 3. ORM and Relationship Audit

### 3.1 Model Definition Inspection
`StructuralEvaluationModel` (`backend/persistence/models/structural_evaluation.py`) specifies:
- `evaluation_id`: `String(64)`, `primary_key=True`, `nullable=False`.
- `prediction_id`: `String(64)`, `nullable=False`.
- `candidate_id`: `String(72)`, `ForeignKey("candidates.candidate_id", ondelete="RESTRICT")`, `nullable=False`.
- `target_structure_id`: `String(64)`, `nullable=False`.
- `target_chain_id`: `String(16)`, `nullable=False`.
- `candidate_chain_id`: `String(16)`, `nullable=True`.
- `evaluation_status`: `String(32)`, `nullable=False`.
- Metrics (`ca_rmsd_angstrom`, `fixed_alignment_tm_score`, `d0_angstrom`, `sequence_identity`, `valid_coordinate_pair_count`, coverages): Explicitly typed and nullable.
- `tm_score_type`: `String(64)`, `nullable=False`, default `"fixed_alignment_tm_score"`.
- `geometry_valid`: `Boolean`, `nullable=True`.
- `rotation_matrix`: `JSON(none_as_null=True)`, `nullable=True`.
- `translation_vector`: `JSON(none_as_null=True)`, `nullable=True`.
- `warnings_json`: `JSON(none_as_null=True)`, `nullable=True`.
- `is_mock`: `Boolean`, `nullable=False`, default `False`.
- `created_at`: `DateTime(timezone=True)`, `nullable=False`, default `utc_now`.

### 3.2 Foreign Key and Relationship Verification
1. **Direct Candidate FK:** `candidate_id -> candidates.candidate_id ON DELETE RESTRICT`. Verified that attempting to delete a candidate with evaluations raises `IntegrityError (FOREIGN KEY constraint failed)`.
2. **Composite FK:** `(prediction_id, candidate_id) -> structure_predictions(prediction_id, candidate_id) ON DELETE RESTRICT`. Verified that attempting to delete a referenced prediction raises `IntegrityError (FOREIGN KEY constraint failed)`.
3. **Cross-Candidate Protection:** Verified that pairing a `prediction_id` belonging to Candidate A with `candidate_id` of Candidate B raises `IntegrityError (FOREIGN KEY constraint failed)`.
4. **Mapper Configuration:** Running `configure_mappers()` with Python `-W error` completed with exit code 0 and zero warnings. Disambiguation between direct candidate FK and composite prediction FK is fully achieved via `foreign_keys` and `overlaps`.

---

## 4. Database Constraint Audit

The actual table definition includes 15 distinct CHECK constraints plus column-level NOT NULL definitions:

### 4.1 Constraint Definitions & Behavior Matrix

| Constraint Name | Target Columns / Rules | SQLite Behavior Verified |
|---|---|---|
| `chk_seval_status` | `evaluation_status IN ('evaluated', 'skipped', 'failed')` | Rejects any string outside domain (e.g. `'pending'`) |
| Column NOT NULL | `evaluation_status VARCHAR(32) NOT NULL` | Rejects SQL `NULL` |
| `chk_seval_tm_type` | `tm_score_type = 'fixed_alignment_tm_score'` | Prevents misrepresenting metrics as TM-align |
| `chk_seval_rmsd_range` | `ca_rmsd_angstrom IS NULL OR ca_rmsd_angstrom >= 0.0` | Rejects negative RMSD |
| `chk_seval_tm_range` | `fixed_alignment_tm_score IS NULL OR (score >= 0.0 AND score <= 1.0)` | Rejects TM scores $< 0.0$ or $> 1.0$ |
| `chk_seval_seq_id_range` | `sequence_identity IS NULL OR (seq_id >= 0.0 AND seq_id <= 1.0)` | Rejects sequence identity $< 0.0$ or $> 1.0$ |
| `chk_seval_target_cov` | `target_coordinate_coverage IS NULL OR (cov >= 0.0 AND cov <= 1.0)` | Rejects coverage $< 0.0$ or $> 1.0$ |
| `chk_seval_cand_cov` | `candidate_coordinate_coverage IS NULL OR (cov >= 0.0 AND cov <= 1.0)` | Rejects coverage $< 0.0$ or $> 1.0$ |
| `chk_seval_d0_range` | `d0_angstrom IS NULL OR d0_angstrom > 0.0` | Rejects $d_0 \le 0.0$ |
| `chk_seval_coord_count` | `valid_coordinate_pair_count IS NULL OR count >= 0` | Rejects negative coordinate counts |
| `chk_seval_geom_bool` | `geometry_valid IS NULL OR geometry_valid IN (0, 1)` | Rejects integer injection (e.g. `geometry_valid = 2`) |
| `chk_seval_rot_json` | `rotation_matrix IS NULL OR json_valid(rotation_matrix)` | Rejects malformed JSON strings; accepts NULL |
| `chk_seval_trans_json` | `translation_vector IS NULL OR json_valid(translation_vector)` | Rejects malformed JSON strings; accepts NULL |
| `chk_seval_warn_json` | `warnings_json IS NULL OR json_valid(warnings_json)` | Rejects malformed JSON strings; accepts NULL |
| `chk_seval_evaluated_metrics` | `status != 'evaluated' OR (rmsd NOT NULL AND tm NOT NULL AND count >= 3 AND geometry_valid IS NOT NULL AND geometry_valid = 1 AND rot NOT NULL AND trans NOT NULL)` | Rejects evaluated rows missing any metric or transformation, or where `geometry_valid` is 0 or NULL |
| `chk_seval_failed_metrics` | `status NOT IN ('failed', 'skipped') OR (rmsd IS NULL AND tm IS NULL AND rot IS NULL AND trans IS NULL)` | Rejects failed/skipped rows containing non-NULL metrics or transformations |

### 4.2 SQL NULL vs JSON `null` & `none_as_null=True`
- **Issue Tested:** In SQLAlchemy, default JSON columns serialize Python `None` as the JSON literal string `"null"`. In SQLite, storing the string `"null"` causes `v IS NULL` to evaluate to `FALSE`.
- **Implementation Audit:** `rotation_matrix`, `translation_vector`, and `warnings_json` are explicitly defined using `JSON(none_as_null=True)`.
- **Empirical Proof:** Passing `rotation_matrix=None` to `repo.create()` on a failed record persists actual SQL `NULL` (`NULL`), cleanly satisfying `chk_seval_failed_metrics`. Attempting to insert the literal string `'null'` via raw SQL triggers `chk_seval_failed_metrics`, confirming proper enforcement.
- **Scope of `json_valid()`:** Confirmed that `json_valid()` validates JSON syntax only. It does not validate matrix dimensions ($3 \times 3$), determinant ($\approx +1.0$), or numeric finiteness, which remain validated in the application layer (`KabschSuperposition`).

---

## 5. Repository and History Audit

### 5.1 Repository Method Audit
`StructuralEvaluationRepository` (`backend/persistence/repositories/structural_evaluation_repository.py`) provides:
1. `get_by_id(evaluation_id: str) -> Optional[StructuralEvaluationModel]`: Primary key lookup via `self._session.get()`.
2. `create(...) -> StructuralEvaluationModel`: Instantiates the model, adds it to `self._session`, and executes `self._session.flush()`. It does **not** call `self._session.commit()`. Transaction scope and boundary remain with the caller.
3. `list_by_candidate(candidate_id: str) -> List[StructuralEvaluationModel]`: Retrieves all candidate evaluations ordered deterministically by `created_at.asc(), evaluation_id.asc()`.
4. `list_by_prediction(prediction_id: str) -> List[StructuralEvaluationModel]`: Retrieves all prediction evaluations ordered deterministically by `created_at.asc(), evaluation_id.asc()`.
5. `filter_by_status(candidate_id: str, evaluation_status: str) -> List[StructuralEvaluationModel]`: Filters by status ordered by `created_at.asc(), evaluation_id.asc()`.
6. `list_history(candidate_id: str, target_structure_id: Optional[str] = None) -> List[StructuralEvaluationModel]`: Newest-first history listing ordered by `created_at.desc(), evaluation_id.desc()`.

### 5.2 Immutability and Transaction Discipline
- **No Mutating Operations:** The repository contains no `update()`, `delete()`, `delete_by_id()`, or `save_or_update()` methods.
- **Rollback Proof:** `test_16_repository_flush_only_no_implicit_commit` verifies that calling `test_session.rollback()` after `repo.create()` completely evicts the uncommitted entity from the database.

---

## 6. Test Audit and Warning Analysis

### 6.1 Test Suite Execution
Tests were run via `pytest` with Python 3.13.14:
1. **`tests/persistence/test_structural_evaluation_persistence.py`:**
   - Command: `pytest tests/persistence/test_structural_evaluation_persistence.py -v`
   - Exit Code: `0`
   - Result: `17 passed in 0.32s`
2. **Full Persistence Test Suite (`tests/persistence/`):**
   - Command: `pytest tests/persistence/ -v`
   - Exit Code: `0`
   - Result: `75 passed, 1 warning in 1.34s`
3. **Full Backend Test Suite (`tests/backend/`):**
   - Command: `pytest tests/backend/ -q`
   - Exit Code: `0`
   - Result: `162 passed, 2 skipped, 1 warning in 10.00s`

### 6.2 Thorough Examination of All Reported Warnings

#### Warning 1: `SAWarning: New instance <CandidateModel ...> conflicts with persistent instance`
- **Location:** `tests/persistence/test_models_and_constraints.py:165` (inside `test_duplicate_candidate_identity_rejection`).
- **Cause Analysis:** The test deliberately attempts to insert a second `CandidateModel` instance sharing the identical primary key (`candidate_id`) within the same session to verify that SQLite rejects duplicate identities. SQLAlchemy's identity map detects two distinct in-memory Python objects sharing the same primary key prior to emission and emits an informational `SAWarning`.
- **Verdict:** Expected and harmless. It is part of the pre-existing test suite validating primary key collision rejection.

#### Warning 2: `UserWarning: Duplicate name: 'manifest.json'`
- **Location:** `tests/backend/test_property_import_security.py::test_8_duplicate_zip_entry_names` (originating in standard library `zipfile.py:1661`).
- **Cause Analysis:** This security test intentionally crafts a malicious ZIP archive containing duplicate entry names (`manifest.json`) to verify that the ZIP security scanner detects and rejects directory traversal or overwrite exploits. Python's `zipfile` module emits a `UserWarning` when writing duplicate entry names.
- **Verdict:** Expected security test behavior; zero defect.

---

## 7. Complete Alembic 13-Difference Classification

Alembic metadata comparison was executed using `compare_metadata(mc, Base.metadata)` against the SQLite database. Exactly 13 differences were reported:

| Difference # | Item Type | Target Name / Definition | Classification | Technical Explanation |
|---|---|---|---|---|
| **1** | `add_table` | `property_predictions` | **Pre-existing unmigrated model (Milestone 1C-A)** | Property prediction model accepted in Milestone 1C-A; slated for consolidated migration in Milestone 1C-D. |
| **2** | `add_index` | `idx_ppred_candidate` | **Pre-existing unmigrated index (Milestone 1C-A)** | Index on `property_predictions.candidate_id`. |
| **3** | `add_index` | `idx_ppred_lookup` | **Pre-existing unmigrated index (Milestone 1C-A)** | Composite index on `(candidate_id, predictor_name, status)`. |
| **4** | `add_index` | `idx_ppred_type` | **Pre-existing unmigrated index (Milestone 1C-A)** | Composite index on `(candidate_id, prediction_type)`. |
| **5** | `add_table` | `structure_predictions` | **Pre-existing unmigrated model (Milestone 1C-B)** | Structure prediction model accepted in Milestone 1C-B; slated for consolidated migration in Milestone 1C-D. |
| **6** | `add_index` | `idx_spred_candidate` | **Pre-existing unmigrated index (Milestone 1C-B)** | Index on `structure_predictions.candidate_id`. |
| **7** | `add_index` | `idx_spred_lookup` | **Pre-existing unmigrated index (Milestone 1C-B)** | Composite index on `(candidate_id, status)`. |
| **8** | `add_index` | `idx_spred_predictor` | **Pre-existing unmigrated index (Milestone 1C-B)** | Composite index on `(candidate_id, predictor_name)`. |
| **9** | `add_table` | `structural_evaluations` | **Expected structural evaluation discovery (Milestone 1C-C)** | Newly introduced table discovered cleanly by Alembic autogenerate. |
| **10** | `add_index` | `idx_seval_candidate` | **Expected structural evaluation discovery (Milestone 1C-C)** | Newly introduced index on `structural_evaluations.candidate_id`. |
| **11** | `add_index` | `idx_seval_lookup` | **Expected structural evaluation discovery (Milestone 1C-C)** | Newly introduced index on `(candidate_id, evaluation_status)`. |
| **12** | `add_index` | `idx_seval_prediction` | **Expected structural evaluation discovery (Milestone 1C-C)** | Newly introduced index on `structural_evaluations.prediction_id`. |
| **13** | `add_index` | `idx_seval_target` | **Expected structural evaluation discovery (Milestone 1C-C)** | Newly introduced index on `(target_structure_id, target_chain_id)`. |

- **Summary:** Zero unexpected or potentially destructive schema differences were detected. All differences represent intentional persistence entities spanning Milestones 1C-A, 1C-B, and 1C-C awaiting consolidated Alembic migration in Milestone 1C-D.
- **Migration File Integrity:** Confirmed that no migration script in `backend/persistence/migrations/versions/` was created or modified.

---

## 8. Scientific Semantics Audit

1. **RMSD Metric:** Accurately persisted as `ca_rmsd_angstrom` (C-alpha RMSD in Ångströms after optimal Kabsch superposition).
2. **TM-Score Differentiation:** Formally identified as `fixed_alignment_tm_score` accompanied by column `tm_score_type` constrained to `'fixed_alignment_tm_score'`. It is nowhere named or conflated with standard iterative TM-align.
3. **Normalization Parameter ($d_0$):** Retained as `d0_angstrom`, strictly constrained to $> 0.0$.
4. **Coverage & Sequence Identity:** Retained as unit interval floats in $[0.0, 1.0]$.
5. **Geometry Semantics:** Evaluated state strictly requires `geometry_valid IS NOT NULL AND geometry_valid = 1`, matching the mathematical guarantee from `KabschSuperposition` (collinearity and determinant divergence checks).

---

## 9. Final Conclusion & Recommendation

The Milestone 1C-C implementation satisfies all database integrity, mathematical invariant, relational safety, repository discipline, and test verification standards without any defects or regressions.

### **FINAL VERDICT: IMPLEMENTATION ACCEPTED**

The persistence foundation is ready for **Milestone 1C-D (Consolidated Alembic Migration Implementation)** upon user direction.
