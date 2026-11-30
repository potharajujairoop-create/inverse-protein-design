# Stage 2B – Step 7E – Milestone 1B: Final Repository Contract Acceptance Audit

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Audit Date:** 2026-11-16  
**Audit Scope:** Strictly Read-Only Final Technical Audit of Candidate Repository Return Contract Cleanup  

---

## 1. Executive Summary & Audit Verdict

This document delivers an independent, strictly read-only technical audit of the completed Candidate Repository Return Contract Cleanup in the `IPDP-2` repository.

### Key Audit Outcomes
1. **Source Verification:** Confirmed that `CandidateModel` in `backend/persistence/models/generation.py` has been completely stripped of `__iter__`, runtime `_created` attributes, and the `created` property. It is restored to an ordinary SQLAlchemy mapped entity.
2. **Contract Consistency:** `CandidateRepository.create_or_get(sequence_text)` consistently returns a standard Python two-element tuple `Tuple[CandidateModel, bool]` across all execution paths:
   - Genuine new candidate insertion returns `(candidate, True)`.
   - Existing identical candidate retrieval returns `(candidate, False)`.
   - Sequence/digest collision raises `CandidateSequenceCollisionError(ValueError)`.
   - Invalid sequences raise `InvalidSequenceError(ValueError)`.
3. **Zero Compatibility Wrappers:** No temporary wrappers, monkeypatches, or alternative return routes exist.
4. **Caller Audit:** An exhaustive codebase search confirmed that zero production callers exist in `backend/` (service integration is reserved for Milestone 1C), and all 10 calls in `tests/persistence/test_repositories.py` unpack the tuple contract correctly.
5. **Non-Iterable Verification:** A dedicated unit test `test_candidate_model_not_iterable()` confirms `isinstance(candidate, collections.abc.Iterable)` evaluates to `False`, and invoking `list(candidate)` raises `TypeError`.
6. **Regression Verification:** All 23 persistence tests passed in 0.54s; all 162 backend tests passed in 10.02s (zero regressions).
7. **Git Preservation:** Exactly 17 pre-existing modified tracked files preserved untouched; 0 staged changes; untracked count strictly reflects documentation additions.

### Final Verdict: ACCEPTED FOR MILESTONE 1C

---

## 2. Source Code Verification

The source code of the relevant modules was audited directly on disk:

### 2.1 `backend/persistence/models/generation.py`
Inspection of `CandidateModel` (lines 55–87):
- **Columns:** `candidate_id` (`String(72)`, PK), `sequence_sha256` (`String(64)`, UNIQUE), `sequence_text` (`Text`), `sequence_length` (`Integer`), `created_at` (`DateTime(timezone=True)`).
- **Constraints:** `chk_cand_id_format`, `chk_cand_sha256_format`, `chk_cand_seq_len`, `idx_candidates_length`.
- **Relationships:** `provenance_records` relationship to `GenerationCandidateModel`.
- **Removed Attributes:**
  - `_created: bool = False` (REMOVED)
  - `created` property getter and setter (REMOVED)
  - `__iter__` method (REMOVED)
- **Status:** **VERIFIED**. `CandidateModel` is an unencumbered, standard SQLAlchemy declarative class.

### 2.2 `backend/persistence/repositories/candidate_repo.py`
Inspection of `CandidateRepository.create_or_get(sequence_text)` (lines 38–72):
- **Signature:** `def create_or_get(self, sequence_text: str) -> Tuple[CandidateModel, bool]:`
- **Execution Flow:**
  1. Calls `normalize_and_validate_sequence(sequence_text)` from `orchestration.candidate_aggregator`.
  2. Computes UTF-8 SHA-256 digest: `hashlib.sha256(normalized.encode("utf-8")).hexdigest()`.
  3. Derives `cand_id = f"cand_{seq_sha}"`.
  4. Looks up existing candidate via `self.get_by_id(cand_id)`.
  5. If found:
     - Checks `if existing.sequence_text != normalized:` $\to$ raises `CandidateSequenceCollisionError`.
     - Returns `existing, False`.
  6. If not found:
     - Instantiates `CandidateModel(...)`.
     - Adds to session and flushes: `self._session.add(candidate); self._session.flush()`.
     - Returns `candidate, True`.
- **Status:** **VERIFIED**. Returns strictly `(CandidateModel, bool)`. No lingering instance mutations or compatibility shims exist.

### 2.3 `tests/persistence/test_repositories.py`
- All calls to `repo.create_or_get()` unpack the two-element tuple.
- Added `test_candidate_model_not_iterable()` directly verifying:
  - `assert not isinstance(cand, collections.abc.Iterable)`
  - `assert not hasattr(cand, "__iter__")`
  - `assert not hasattr(cand, "_created")`
  - `assert not hasattr(cand, "created")`
  - `with pytest.raises(TypeError, match="'CandidateModel' object is not iterable"): list(cand)`
  - `with pytest.raises(TypeError, match="'CandidateModel' object is not iterable"): for _ in cand: pass`
- **Status:** **VERIFIED**.

---

## 3. Caller Audit Across Repository

An exhaustive search across all files in `D:\IPDP-2\` (tracked, untracked, and working tree) was conducted for occurrences of `create_or_get`:

| Category | File Path | Usage / Context | Contract Handling |
|---|---|---|---|
| **Repository Definition** | `backend/persistence/repositories/candidate_repo.py` | Line 38: Method definition returning `Tuple[CandidateModel, bool]` | Defines contract |
| **Production Code** | Entire `backend/` (`api/`, `services/`, `schemas/`), `orchestration/`, `property_prediction/`, `structure_prediction/`, `sequence_generation/` | **Zero occurrences.** No production services or API routes invoke `CandidateRepository.create_or_get()` prior to Milestone 1C. | N/A (Not yet wired) |
| **Unit Tests** | `tests/persistence/test_repositories.py` | Line 23: `cand1, created1 = repo.create_or_get(raw_seq)` | Unpacks `(cand, bool)` |
| | | Line 33: `cand2, created2 = repo.create_or_get("NLYIQWLKDGGPSSGRPPPS")` | Unpacks `(cand, bool)` |
| | | Line 41: `cand, created = repo.create_or_get("ACDEFGHIKLMNPQRSTVWY")` | Unpacks `(cand, bool)` |
| | | Line 55: `cand, created = cand_repo.create_or_get("ACDEFGHIKLMNPQRSTVWY")` | Unpacks `(cand, bool)` |
| | | Line 94: `result = repo.create_or_get(seq)` (followed by checking `isinstance(result, tuple)`, `len(result) == 2`, and `cand, created = result`) | Tests explicit tuple return |
| | | Line 120: `cand1, created1 = repo.create_or_get("  acdefghiklmnpqrstvwy  ")` | Unpacks `(cand, bool)` |
| | | Line 126: `cand2, created2 = repo.create_or_get("ACDEFGHIKLMNPQRSTVWY")` | Unpacks `(cand, bool)` |
| | | Line 132: `cand3, created3 = repo.create_or_get("acdefghiklmnpqrstvwy\n")` | Unpacks `(cand, bool)` |
| | | Line 144: `cand, created = repo.create_or_get("ACDEFGHIKLMNPQRSTVWY")` | Unpacks `(cand, bool)` |
| | | Line 171: `cand_orig, created_orig = repo.create_or_get(seq_orig)` | Unpacks `(cand, bool)` |
| | | Line 200: `repo.create_or_get(seq_colliding)` (inside `pytest.raises`) | Exception tested |
| | | Line 227: `cand_new, created_new = repo.create_or_get("MNKLLQW")` | Unpacks `(cand, bool)` |
| **Documentation** | `docs/STAGE_2B_STEP_7E_MILESTONE_1B_INDEPENDENT_INTEGRITY_AUDIT.md` | Historical audit documentation | N/A |
| | `docs/STAGE_2B_STEP_7E_MILESTONE_1B_FINAL_ACCEPTANCE_REPORT.md` | Historical acceptance report | N/A |
| | `docs/STAGE_2B_STEP_7E_MILESTONE_1B_INDEPENDENT_FINAL_ACCEPTANCE_AUDIT.md` | Previous audit identifying `__iter__` finding | N/A |
| | `docs/STAGE_2B_STEP_7E_MILESTONE_1B_REPOSITORY_RETURN_CONTRACT_CLEANUP.md` | Cleanup implementation report | N/A |
| **Scratch Files** | None in repository | N/A | N/A |

**Finding:** 100% of callers in the codebase handle the `(candidate, created)` tuple return contract correctly.

---

## 4. Test Verification Evidence

Both test suites were executed independently in the environment:

### 4.1 Persistence Suite
**Command:**
```bash
.venv\Scripts\python.exe -m pytest tests/persistence/ -v
```
**Results:**
- **Status:** PASSED
- **Exit Code:** `0`
- **Tests:** 23 passed, 1 warning in 0.54s
- **Breakdown:**
  - `tests/persistence/test_alembic_migrations.py`: 1 passed (full migration upgrade/downgrade/upgrade cycle)
  - `tests/persistence/test_engine_and_session.py`: 5 passed (engine, WAL pragma, foreign keys, session rollback, path resolution)
  - `tests/persistence/test_models_and_constraints.py`: 10 passed (constraints, cascade foreign keys, check constraints, attempt checks)
  - `tests/persistence/test_repositories.py`: 7 passed (create_or_get tuple contract, digest agreement, whitespace/case deduplication, non-iterable model assertion, simulated collision detection and rollback)

### 4.2 Backend Suite
**Command:**
```bash
.venv\Scripts\python.exe -m pytest tests/backend/ -q
```
**Results:**
- **Status:** PASSED
- **Exit Code:** `0`
- **Tests:** 162 passed, 2 skipped, 1 warning in 10.02s
- **Confirmation:** Zero regressions across all pre-existing backend modules.

---

## 5. Git Verification

Git state was captured via independent script execution against `D:\IPDP-2\`:

| Parameter | Expected State | Verified State | Status |
|---|---|---|---|
| **Branch** | `feature/esmif1-adapter` | `feature/esmif1-adapter` | **PASS** |
| **HEAD Commit** | `552906c79677f0c5f7134175285358289919dc95` | `552906c79677f0c5f7134175285358289919dc95` | **PASS** |
| **Staged Changes** | `0` | `0` | **PASS** |
| **Modified Tracked Files** | Exactly `17` | Exactly `17` | **PASS** |
| **Untracked Count (`-uall`)** | `282` | `282` (pre-report) | **PASS** |

### Verified 17 Pre-Existing Modified Tracked Files Preserved:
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

No Git operations (`stage`, `commit`, `push`, `reset`, `clean`, `checkout`, `stash`, `restore`) were performed.

---

## 6. Remaining Limitations

1. **Service-Layer Binding Deferred to Milestone 1C:** The persistence layer (`backend/persistence/`) remains intentionally decoupled from live FastAPI service lifecycles (`backend/services/generation_service.py`, etc.). Milestone 1C will bind `session_scope()` and repository calls to the endpoint request-response lifecycle.
2. **Production Audit Immutability:** Foreign key constraints currently declare `ON DELETE CASCADE`. As documented in earlier audits, a production release decision should formalize whether candidate provenance should transition to an immutable append-only/soft-delete retention policy (`RESTRICT` or `is_archived = True`).

---

## 7. Final Acceptance Verdict

> **ACCEPTED FOR MILESTONE 1C**
>
> 1. `CandidateModel` is restored to a clean, ordinary SQLAlchemy mapped entity with no `__iter__` or runtime iterator side effects.
> 2. `CandidateRepository.create_or_get()` consistently returns a standard `Tuple[CandidateModel, bool]`.
> 3. Candidate identity collision protection is fail-closed, rigorously tested, and deterministic.
> 4. All 23 persistence tests and 162 backend tests pass with zero regressions.
> 5. 100% of pre-existing modified tracked files remain preserved.
>
> **Milestone 1 persistence foundation is complete and authorized for Milestone 1C.**
