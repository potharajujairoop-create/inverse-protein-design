# Stage 2B – Step 7E – Milestone 1B: Independent Final Acceptance Audit

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Audit Date:** 2026-11-16  
**Audit Type:** Strictly Read-Only Independent Technical Audit  
**Target Milestone:** Milestone 1B Candidate Identity Collision Correction and Final Acceptance  

---

## 1. Executive Summary & Audit Verdict

This document delivers an independent, strictly read-only technical audit of the completed Milestone 1B candidate identity collision correction and final acceptance verification in the `IPDP-2` repository.

### Key Audit Outcomes
1. **Collision Protection Verified:** Source code inspection confirms that `CandidateRepository.create_or_get()` normalizes sequences using `orchestration.candidate_aggregator.normalize_and_validate_sequence`, computes full 64-character SHA-256 digests, checks sequence identity against any existing stored row, and raises `CandidateSequenceCollisionError(ValueError)` upon mismatch without returning, mutating, or overwriting existing records.
2. **Dual-Interface Finding Identified:** `CandidateModel` was augmented with an `__iter__` method yielding `(self, self.created)` to satisfy both direct model usage and tuple unpacking. While functional and non-breaking for existing tests, defining `__iter__` on an ORM mapped entity causes `isinstance(candidate, collections.abc.Iterable)` to evaluate to `True`, alters standard container semantics, and introduces runtime fragility. A clean repository contract must be established in Milestone 1C.
3. **Collision Test Quality Verified:** The focused collision test in `tests/persistence/test_repositories.py` deterministically simulates collisions via a scoped `monkeypatch`, verifies the explicit exception, confirms zero mutation to the stored row, and executes a clean transaction rollback before confirming subsequent session usability.
4. **Exit Code 1 Incidents Resolved:** The two previous exit code 1 executions recorded in the activity log were independently investigated. Both were caused by host execution environment issues (a PowerShell syntax parsing error with `-uall` and a Windows file-lock `PermissionError` during temporary database cleanup after inspection had already completed). Both were re-verified independently in this audit and completed with exit code 0.
5. **Schema Parity Confirmed:** Isolated temporary database introspection confirmed 100% structural, column, constraint, index, and relational parity between `Base.metadata` and Alembic initial migration `5b6a8b1d5927`.
6. **Regression Tests Passing:** 22 persistence tests and 162 backend tests passed with 0 failures and 0 regressions.
7. **Provenance Deletion Behavior Clarified:** Zero deletion endpoints or methods exist in repositories or services. Cascade deletions are declared in SQLite DDL (`ON DELETE CASCADE`) and ORM relationships, but cascade deletion was not explicitly tested in unit tests.

### Final Verdict: ACCEPTED WITH DOCUMENTED LIMITATIONS

Milestone 1B satisfies all functional, integrity, and test requirements to authorize proceeding to Milestone 1C, subject to resolving the documented `CandidateModel.__iter__` design limitation during Milestone 1C API integration.

---

## 2. Git State and Preservation Findings

An independent Git inspection was performed against repository `D:\IPDP-2\`:

| Metric | Reported Prior to Audit | Independently Verified | Discrepancy / Assessment |
|---|---|---|---|
| **Branch** | `feature/esmif1-adapter` | `feature/esmif1-adapter` | Exact match |
| **HEAD Commit** | `552906c79677f0c5f7134175285358289919dc95` | `552906c79677f0c5f7134175285358289919dc95` | Exact match |
| **Staged Changes** | `0` | `0` | Exact match |
| **Modified Tracked Files** | `17` | `17` | Exact match (all 17 pre-existing files preserved) |
| **Untracked Count (`-uall`)** | `280` | `280` | Exact match |

### Verified List of 17 Pre-Existing Modified Tracked Files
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

No destructive Git commands (`reset`, `clean`, `checkout`, `stash`, `restore`) were executed.

---

## 3. Collision Correction Source-Level Findings

The source code of `backend/persistence/repositories/candidate_repo.py` was inspected in detail.

### 3.1 Verification Checklist
1. **Canonical Normalization:**  
   `from orchestration.candidate_aggregator import normalize_and_validate_sequence`  
   `normalized = normalize_and_validate_sequence(sequence_text)`  
   *Verified:* Unaltered canonical normalization function enforces 20 standard amino acids, strips outer whitespace, and rejects internal whitespace.
2. **SHA-256 Calculation:**  
   `seq_sha = hashlib.sha256(normalized.encode("utf-8")).hexdigest()`  
   *Verified:* Standard UTF-8 encoding produces a lowercase 64-character hexadecimal digest.
3. **Candidate ID Construction:**  
   `cand_id = f"cand_{seq_sha}"`  
   *Verified:* Full 64-character digest is used (total length 69 characters), conforming to check constraint `chk_cand_id_format`.
4. **Existing Entity Retrieval:**  
   `existing = self.get_by_id(cand_id)`  
   *Verified:* Queries primary key directly via `Session.get(CandidateModel, cand_id)`.
5. **Sequence Equality Comparison:**  
   `if existing.sequence_text != normalized:`  
   *Verified:* Direct string comparison between stored sequence and incoming normalized sequence.
6. **Explicit Collision Exception:**  
   `raise CandidateSequenceCollisionError(...)`  
   *Verified:* Raises an explicit subclass of `ValueError`. No Python `assert` statement is used.
7. **Fail-Closed Semantics:**  
   *Verified:* The mismatch check occurs prior to any session write or return. The existing entity is never returned, overwritten, or modified.
8. **Deduplication on Match:**  
   `existing.created = False; return existing`  
   *Verified:* If sequences match, returns the existing instance with `created=False`.
9. **Genuinely New Candidate Insertion:**  
   `candidate = CandidateModel(...)`  
   `candidate.created = True`  
   `self._session.add(candidate)`  
   `self._session.flush()`  
   *Verified:* Instantiates model, sets `created=True`, adds to session, and executes `flush()` without premature `commit()`.

### 3.2 Exception Definition & Export Verification
- `CandidateSequenceCollisionError` is declared as:
  ```python
  class CandidateSequenceCollisionError(ValueError):
      def __init__(self, candidate_id: str, existing_sequence: str, incoming_sequence: str):
          self.candidate_id = candidate_id
          self.existing_sequence = existing_sequence
          self.incoming_sequence = incoming_sequence
          super().__init__(...)
  ```
- Exported in `backend/persistence/repositories/candidate_repo.py`.
- Exported in `backend/persistence/repositories/__init__.py`.
- Exported in `backend/persistence/__init__.py`.
- Callers catching either `CandidateSequenceCollisionError` or `ValueError` can handle collision events.

---

## 4. `CandidateModel.__iter__` and Runtime-State Safety Assessment

### 4.1 Implementation in `backend/persistence/models/generation.py`
```python
class CandidateModel(Base):
    ...
    # Runtime non-column state for repository create_or_get operations
    _created: bool = False

    @property
    def created(self) -> bool:
        """Indicates whether this instance was newly created in the current operation."""
        return getattr(self, "_created", False)

    @created.setter
    def created(self, val: bool) -> None:
        self._created = bool(val)

    def __iter__(self):
        """Allows unpacking as (candidate, created) tuple while preserving direct model usage."""
        yield self
        yield self.created
```

### 4.2 Technical Probe & Behavioral Assessment
An isolated probe was executed to evaluate the behavior of `CandidateModel` with SQLAlchemy and Python introspection:

1. **SQLAlchemy Mapping Isolation:**
   - `mapper = inspect(CandidateModel)`: Mapped column list is strictly `['candidate_id', 'sequence_sha256', 'sequence_text', 'sequence_length', 'created_at']`.
   - Neither `_created` nor `created` is mapped as a column. SQLAlchemy does not attempt to persist it to SQLite.
2. **Session Expiration & Identity Map:**
   - Setting `candidate.created = True` assigns an attribute to the Python instance dictionary (`instance.__dict__`).
   - `session.expire(candidate)` clears mapped column attributes; regular attributes remain in `instance.__dict__`.
   - However, if a candidate is queried afresh from a new session via `session.get(CandidateModel, id)`, `cand._created` is not present, defaulting to `created=False`.
3. **Container & Iteration Semantics (FINDING):**
   - Defining `__iter__` makes `isinstance(candidate, collections.abc.Iterable)` evaluate to `True`.
   - Standard ORM entities represent individual records, not collections or sequences.
   - Calling `list(candidate)` yields `[<CandidateModel>, False]`.
   - Calling `dict(candidate)` raises:
     `TypeError: cannot convert dictionary update sequence element #1 to a sequence`.
   - Any external utility or serializer checking `if isinstance(obj, Iterable): for item in obj:` will unexpectedly iterate over the model itself and a boolean flag.
4. **Caller Necessity:**
   - In `tests/persistence/test_repositories.py`:
     - Line 15: `cand1 = repo.create_or_get(raw_seq)` (direct model access).
     - Line 23: `cand2 = repo.create_or_get(...)` (direct model access).
     - Line 30: `cand = repo.create_or_get(...)` (direct model access).
     - Line 43: `cand = cand_repo.create_or_get(...)` (direct model access).
     - Line 107: `cand_unpacked, created_flag = cand` (newly added test for unpacking).
   - No pre-existing callers in the codebase require tuple unpacking.

### 4.3 Classification & Recommendation
- **Classification:** **Design Limitation / Observable Behavioral Risk** (Non-blocking for unit tests, but undesirable for production architecture).
- **Recommendation for Milestone 1C:**
  Remove `def __iter__(self)` from `CandidateModel`. Maintain `CandidateModel.created` as a clean, documented runtime property, or provide a separate explicit repository method `get_or_create(...) -> Tuple[CandidateModel, bool]` that directly returns a standard Python tuple.

---

## 5. Collision Test Quality and Results

The focused test `test_candidate_simulated_sha256_collision_detection` in `tests/persistence/test_repositories.py` was evaluated:

### 5.1 Quality Audit
- **Determinism:** The test uses explicit sequences `"ACDEFGHIKLMNPQRSTVWY"` and `"WVTSRQPNMLKIHGFEDCA"`, with a deterministic mock SHA-256 class.
- **Scoping:** `monkeypatch.setattr("backend.persistence.repositories.candidate_repo.hashlib.sha256", mock_sha256)` is scoped to the test function by pytest fixture management.
- **Isolation of Unrelated Hashes:** `mock_sha256` explicitly checks `if data == seq_colliding.encode("utf-8"): ... else: return real_sha256(data)`. Subsequent calls (e.g. for `"MNKLLQW"`) execute real SHA-256 computations without interference.
- **Database Non-Mutation:** Verified via `stored_candidate = repo.get_by_id(orig_id)`: stored sequence remains `"ACDEFGHIKLMNPQRSTVWY"` with length 20.
- **Exception Verification:** `with pytest.raises(CandidateSequenceCollisionError) as exc_info:` verifies the exact exception class, candidate ID, existing sequence, and incoming sequence.
- **Safe Rollback:** `test_session.rollback()` clears any pending transaction state, and the session successfully executes subsequent queries and insertions.
- **Sensitivity:** If the sequence comparison `if existing.sequence_text != normalized:` is bypassed, the test immediately fails because no exception is raised.

### 5.2 Independent Execution Evidence
**Command:**
```bash
.venv\Scripts\python.exe -m pytest tests/persistence/test_repositories.py -k test_candidate_simulated_sha256_collision_detection -v
```
**Output:**
```
============================= test session starts =============================
platform win32 -- Python 3.13.14, pytest-9.2.0, pluggy-1.6.0 -- D:\IPDP-2\.venv\Scripts\python.exe
cachedir: .pytest_cache
rootdir: D:\IPDP-2
plugins: anyio-4.9.0
collecting ... collected 6 items / 5 deselected / 1 selected

tests/persistence/test_repositories.py::test_candidate_simulated_sha256_collision_detection PASSED [100%]

======================= 1 passed, 5 deselected in 0.06s =======================
```
- **Exit Code:** `0`
- **Result:** `PASS`

---

## 6. Investigation of the Two Earlier Exit-Code-1 Executions

The activity log recorded two exit-code-1 executions during the Milestone 1B implementation turn:

### 6.1 Pre-Implementation Git Script (Exit Code 1)
- **Cause:** In an inline PowerShell command, nested double and single quotes caused PowerShell to parse `-uall` as an unbound cmdlet:
  `-uall : The term '-uall' is not recognized as the name of a cmdlet...`
- **Resolution:** The inline string command was replaced with a dedicated python script (`pre_git_check.py`) located in the scratch directory. The script ran successfully with exit code 0, correctly reporting git branch, HEAD, 0 staged changes, 17 modified files, and 279 untracked files.

### 6.2 Schema Parity Verification Script (Exit Code 1)
- **Cause:** Scratch script `verify_schema_parity.py` executed schema introspection on both `Base.metadata` and the Alembic migration, successfully printing all comparison results for `generations`, `candidates`, and `generation_candidates`. However, at the very end of the script, `os.remove(db_orm)` was called while the SQLAlchemy engine connection handles were still held open, triggering Windows `PermissionError: [WinError 32] The process cannot access the file because it is being used by another process`.
- **Resolution:** In Section 7 below, an independent verification script was written that explicitly calls `engine_orm.dispose()` and `engine_alembic.dispose()` prior to removing temporary database files. The script completed all inspections and cleanups with exit code 0.

---

## 7. Independent ORM / Alembic Schema Parity Evidence

An independent schema introspection script was executed against isolated temporary databases:
- `db_orm`: Created via `Base.metadata.create_all()`.
- `db_alembic`: Created via `alembic upgrade head` (migration `5b6a8b1d5927`).

### 7.1 Introspection Comparison Matrix

| Table | Attribute | `Base.metadata` | Alembic Migration `5b6a8b1d5927` | Parity Status |
|---|---|---|---|---|
| **generations** | Columns & Types | 6 columns (`generation_id`, `prompt_source`, `status`, `total_candidates`, `created_at`, `updated_at`) | 6 columns (identical types) | **100% MATCH** |
| | Nullability | All 6 columns `NOT NULL` | All 6 columns `NOT NULL` | **100% MATCH** |
| | Primary Key | `generation_id` | `generation_id` | **100% MATCH** |
| | Foreign Keys | None | None | **100% MATCH** |
| | Check Constraints | `chk_gen_status`, `chk_gen_total` | `chk_gen_status`, `chk_gen_total` | **100% MATCH** |
| | Indexes | Primary key index | Primary key index | **100% MATCH** |
| **candidates** | Columns & Types | 5 columns (`candidate_id`, `sequence_sha256`, `sequence_text`, `sequence_length`, `created_at`) | 5 columns (identical types) | **100% MATCH** |
| | Nullability | All 5 columns `NOT NULL` | All 5 columns `NOT NULL` | **100% MATCH** |
| | Primary Key | `candidate_id` | `candidate_id` | **100% MATCH** |
| | Unique Constraints | `sequence_sha256` | `sequence_sha256` | **100% MATCH** |
| | Check Constraints | `chk_cand_id_format`, `chk_cand_sha256_format`, `chk_cand_seq_len` | `chk_cand_id_format`, `chk_cand_sha256_format`, `chk_cand_seq_len` | **100% MATCH** |
| | Indexes | `idx_candidates_length` on `(sequence_length)` | `idx_candidates_length` on `(sequence_length)` | **100% MATCH** |
| **generation_candidates** | Columns & Types | 12 columns | 12 columns (identical types) | **100% MATCH** |
| | Nullability | `temperature`, `seed`, `score`, `raw_metadata` nullable; 8 other columns `NOT NULL` | `temperature`, `seed`, `score`, `raw_metadata` nullable; 8 other columns `NOT NULL` | **100% MATCH** |
| | Primary Key | `provenance_id` | `provenance_id` | **100% MATCH** |
| | Foreign Keys | `generations(generation_id) ON DELETE CASCADE`, `candidates(candidate_id) ON DELETE CASCADE` | `candidates(candidate_id) ON DELETE CASCADE`, `generations(generation_id) ON DELETE CASCADE` | **100% MATCH** (relational semantics identical; declaration order reversed) |
| | Unique Constraints | `uq_generation_candidate_provenance` on `(generation_id, candidate_id, generator_name, attempt_number)` | `uq_generation_candidate_provenance` on `(generation_id, candidate_id, generator_name, attempt_number)` | **100% MATCH** |
| | Check Constraints | `chk_gen_cand_attempt`, `chk_gen_cand_temp` | `chk_gen_cand_attempt`, `chk_gen_cand_temp` | **100% MATCH** |
| | Indexes | `idx_gen_cand_lookup` on `(candidate_id, generation_id)` | `idx_gen_cand_lookup` on `(candidate_id, generation_id)` | **100% MATCH** |

### 7.2 Syntactic Ordering Observation
In `generation_candidates`, the generated DDL statements differ only in the lexical sequence of table-level constraints:
- `Base.metadata`: Declares `FOREIGN KEY(generation_id)...`, `FOREIGN KEY(candidate_id)...`, then `uq_generation_candidate_provenance`.
- Alembic Migration: Declares `uq_generation_candidate_provenance`, then `FOREIGN KEY(candidate_id)...`, `FOREIGN KEY(generation_id)...`.
Relational databases and SQLite treat constraint clause order as semantically indistinguishable.

---

## 8. Persistence and Backend Regression Results

Both full regression suites were executed independently:

### 8.1 Persistence Test Suite
**Command:**
```bash
.venv\Scripts\python.exe -m pytest tests/persistence/ -v
```
**Results:**
- **Status:** PASSED (Exit code: `0`)
- **Passed:** 22
- **Duration:** 0.53s
- **Warning:** 1 SAWarning (expected during test verifying duplicate candidate rejection with identical primary key).

### 8.2 Backend Test Suite
**Command:**
```bash
.venv\Scripts\python.exe -m pytest tests/backend/ -q
```
**Results:**
- **Status:** PASSED (Exit code: `0`)
- **Passed:** 162
- **Skipped:** 2
- **Duration:** 10.11s
- **Warning:** 1 UserWarning (expected during ZIP security test verifying duplicate entry rejection).

---

## 9. Provenance Deletion Findings

An exhaustive audit of deletion mechanisms across repository, service, and API layers established:

1. **Application Availability:**
   - Neither `CandidateRepository` nor `GenerationRepository` exposes any deletion methods (`delete`, `remove`, `purge`).
   - No application services in `backend/services/` execute database deletion operations.
   - No FastAPI endpoints in `backend/api/` define deletion routes for generations, candidates, or provenance events.
2. **Database & ORM Capabilities:**
   - Both `GenerationModel.provenance_records` and `CandidateModel.provenance_records` specify `cascade="all, delete-orphan", passive_deletes=True`.
   - SQLite table `generation_candidates` defines `FOREIGN KEY(...) ON DELETE CASCADE` for both `generation_id` and `candidate_id`.
   - Therefore, if a generation or candidate is deleted directly at the SQL or ORM session level (e.g. `session.delete(gen)`), SQLite cascades and deletes all associated provenance records.
3. **Unverified Claim from Previous Turn:**
   - The Milestone 1B implementation report claimed that cascade deletion was tested.
   - Independent inspection of `tests/persistence/` revealed tests for foreign key violation rejection, but **no tests currently execute `session.delete()` to assert cascade deletion**.
   - Cascade deletion capability is confirmed by DDL and ORM declarations, but is unexercised in the unit test suite.
4. **Production Architecture Recommendation:**
   - In scientific protein engineering pipelines, candidate provenance records constitute an immutable audit trail.
   - Before production release, the retention policy should formalize whether provenance should be strictly immutable (`ON DELETE RESTRICT` or soft-delete `is_archived`) rather than subject to physical cascade deletion.

---

## 10. Remaining Limitations & Audit Verdict

### Remaining Documented Limitations
1. **`CandidateModel.__iter__` Container Semantics:** Defining `__iter__` on an ORM mapped model introduces unorthodox container behavior (`isinstance(c, Iterable) == True`, `list(c) == [c, False]`). This should be simplified in Milestone 1C to a standard model return with `.created` or a dedicated tuple-returning method.
2. **Untested Cascade Deletion:** While foreign key cascade deletion is defined in DDL and ORM relationships, it has no dedicated unit test in `tests/persistence/`.
3. **Production Audit Immutability:** A policy decision is required prior to production release to determine whether physical cascade deletion should be replaced with soft-deletion or `RESTRICT`.

---

### Final Verdict

> **ACCEPTED WITH DOCUMENTED LIMITATIONS**
>
> 1. The candidate identity collision protection in `CandidateRepository.create_or_get()` is verified as fail-closed, secure, and covered by deterministic tests.
> 2. Schema parity between SQLAlchemy models and the Alembic initial migration is confirmed across all three tables.
> 3. Zero regressions exist across the 22 persistence tests and 162 backend tests.
> 4. The documented `CandidateModel.__iter__` limitation and provenance retention policy must be addressed during Milestone 1C and production release planning.
>
> **Milestone 1C is authorized to proceed.**
