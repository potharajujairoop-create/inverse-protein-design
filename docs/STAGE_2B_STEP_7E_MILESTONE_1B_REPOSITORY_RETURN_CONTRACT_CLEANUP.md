# Stage 2B – Step 7E – Milestone 1B: Candidate Repository Return Contract Cleanup Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Date:** 2026-11-16  
**Status:** Complete  
**Deliverable:** Return Contract Cleanup Report for Milestone 1B  

---

## 1. Executive Summary

This report documents the removal of the experimental iterable behavior from `CandidateModel` and the restoration of a conventional, unambiguous return contract for `CandidateRepository.create_or_get()`.

### Key Outcomes
1. **`CandidateModel` Cleaned:** Removed `__iter__`, runtime `_created` attribute, and the `created` property from `CandidateModel`. The model is once again a standard, unencumbered SQLAlchemy declarative mapped entity.
2. **Conventional Repository Return Contract:** `CandidateRepository.create_or_get(sequence_text)` now strictly returns a standard two-element tuple `Tuple[CandidateModel, bool]`:
   - `(candidate, True)` when a genuine new candidate is inserted.
   - `(candidate, False)` when an identical normalized sequence already exists in the database.
   - Raises `CandidateSequenceCollisionError(ValueError)` if an existing candidate with matching ID has different sequence text.
3. **Tests Updated and Expanded:** All repository tests in `tests/persistence/test_repositories.py` were updated to unpack the `(candidate, created)` tuple. A dedicated test was added confirming that `CandidateModel` is not iterable and that calling `list(candidate)` raises `TypeError`.
4. **Full Regression Cleanliness:** All 23 persistence tests passed in 0.55s; all 162 backend tests passed in 9.98s (zero regressions).
5. **Git Preservation Maintained:** All 17 pre-existing modified tracked files remain intact, 0 staged changes, and no Git commits or pushes were performed.

---

## 2. Why `CandidateModel.__iter__` Was Removed

In the previous correction step, `__iter__` was added to `CandidateModel` as a dual-interface compromise to allow callers doing `cand = repo.create_or_get(...)` to receive the model object while also permitting `cand, created = repo.create_or_get(...)` via iteration.

The independent audit determined that this compromise introduced significant architectural risks:
1. **Violation of Container Semantics:** An ORM entity represents an individual domain object/record, not a collection or sequence. Implementing `__iter__` caused `isinstance(candidate, collections.abc.Iterable)` to evaluate to `True`.
2. **Serialization Fragility:** Frameworks and serializers (e.g., JSON encoders, FastAPI response processors, or collection utilities) that check `isinstance(obj, Iterable)` would treat `CandidateModel` as an iterable container rather than an object with attributes, yielding `[<CandidateModel>, False]`. Calling `dict(candidate)` raised a confusing `TypeError`.
3. **Hidden In-Memory State:** Relying on in-memory instance attributes (`instance._created`) created inconsistent state across session boundaries, where newly queried instances outside `create_or_get()` lacked the attribute.
4. **Zero Production Necessity:** An exhaustive search confirmed zero production callers in `backend/` depended on direct model return. Repository integration into application services will occur in Milestone 1C, making this the ideal moment to establish a clean, standard contract.

---

## 3. Exact Repository Return Contract

### 3.1 Method Signature and Behavior
In `backend/persistence/repositories/candidate_repo.py`:
```python
def create_or_get(self, sequence_text: str) -> Tuple[CandidateModel, bool]:
    """
    Normalize sequence, derive SHA-256 and candidate_id, and retrieve or insert candidate.
    
    Returns:
        Tuple[CandidateModel, bool]: (candidate, True) if newly inserted,
        or (candidate, False) if an identical existing record was found.
        
    Raises:
        CandidateSequenceCollisionError: If an existing record with the same ID
        has a different sequence text.
    """
    normalized = normalize_and_validate_sequence(sequence_text)
    seq_sha = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    cand_id = f"cand_{seq_sha}"

    existing = self.get_by_id(cand_id)
    if existing is not None:
        if existing.sequence_text != normalized:
            raise CandidateSequenceCollisionError(
                candidate_id=cand_id,
                existing_sequence=existing.sequence_text,
                incoming_sequence=normalized,
            )
        return existing, False

    candidate = CandidateModel(
        candidate_id=cand_id,
        sequence_sha256=seq_sha,
        sequence_text=normalized,
        sequence_length=len(normalized),
    )
    self._session.add(candidate)
    self._session.flush()
    return candidate, True
```

### 3.2 Formal Contract Specification
| Scenario | Sequence Input | Result Type | Tuple Element 0 (`candidate`) | Tuple Element 1 (`created`) |
|---|---|---|---|---|
| **New Candidate** | Valid novel sequence | `Tuple[CandidateModel, bool]` | Newly persisted `CandidateModel` instance | `True` |
| **Existing Match** | Valid existing sequence (or case/whitespace variant) | `Tuple[CandidateModel, bool]` | Existing persisted `CandidateModel` instance | `False` |
| **Digest Collision** | Sequence matching hash but differing text | Exception | None | Raises `CandidateSequenceCollisionError` |
| **Invalid Sequence** | Non-canonical AAs or internal whitespace | Exception | None | Raises `InvalidSequenceError` |

---

## 4. Files Changed

1. **`backend/persistence/models/generation.py`:**
   - Removed `_created: bool = False` class attribute.
   - Removed `@property def created(self)`.
   - Removed `@created.setter def created(self, val)`.
   - Removed `def __iter__(self)`.
   - `CandidateModel` is now an ordinary SQLAlchemy mapped entity.
2. **`backend/persistence/repositories/candidate_repo.py`:**
   - Updated import: `from typing import Optional, Tuple`.
   - Updated `create_or_get()` return type annotation to `Tuple[CandidateModel, bool]`.
   - Returns `existing, False` on cache hit.
   - Returns `candidate, True` on successful new insertion.
   - Removed all runtime attribute assignments to candidate instances.
3. **`tests/persistence/test_repositories.py`:**
   - Updated existing test callers to unpack `cand, created = repo.create_or_get(...)`.
   - Added `test_candidate_model_not_iterable()` verifying `CandidateModel` does not implement `__iter__`, is not an `Iterable`, and raises `TypeError` when `list(cand)` is invoked.
   - Preserved all collision, deduplication, digest agreement, and rollback tests.
4. **`docs/STAGE_2B_STEP_7E_MILESTONE_1B_REPOSITORY_RETURN_CONTRACT_CLEANUP.md`:**
   - Created this report.

---

## 5. Tests and Results

### 5.1 Persistence Test Suite
**Command:**
```bash
.venv\Scripts\python.exe -m pytest tests/persistence/ -v
```
**Results:**
- **Status:** PASSED (Exit Code: `0`)
- **Total Tests:** 23 passed in 0.55s
- **Focused Verifications in `test_repositories.py`:**
  - `test_candidate_repository_create_or_get`: PASSED (verifies tuple return and `created=False` deduplication).
  - `test_candidate_repository_get_by_sha256`: PASSED.
  - `test_generation_repository_workflow`: PASSED (verifies caller unpacks tuple before attaching provenance).
  - `test_candidate_creation_and_digest_agreement`: PASSED (verifies element zero is `CandidateModel`, element one is `True`, digest agrees with normalized sequence).
  - `test_candidate_deduplication_whitespace_and_case`: PASSED (verifies `created=True` on initial, `created=False` on subsequent uppercase/trimmed requests).
  - `test_candidate_model_not_iterable`: PASSED (asserts `not isinstance(cand, collections.abc.Iterable)`, `list(cand)` raises `TypeError`, `not hasattr(cand, "created")`).
  - `test_candidate_simulated_sha256_collision_detection`: PASSED (verifies simulated collision raises `CandidateSequenceCollisionError`, DB record unchanged, safe transaction rollback).

### 5.2 Backend Test Suite
**Command:**
```bash
.venv\Scripts\python.exe -m pytest tests/backend/ -q
```
**Results:**
- **Status:** PASSED (Exit Code: `0`)
- **Total Tests:** 162 passed, 2 skipped, 1 warning in 9.98s
- **Confirmation:** Zero regressions across all backend endpoints, services, and domain components.

---

## 6. Git Preservation Evidence

### Repository Status
- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Staged Changes:** `0`
- **Tracked Modified Files:** Exactly `17` pre-existing modified tracked files preserved untouched:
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
- **Untracked Count (-uall):** `282` (reflects addition of this single report).
- **Destructive Operations:** None executed. No commits or pushes performed.

---

## 7. Remaining Limitations

1. **Service-Layer Integration:** Candidate persistence is not yet connected to the live FastAPI endpoints (`/api/generation`, `/api/property`, `/api/structure`). This is the intended scope of **Milestone 1C**.
2. **Production Provenance Retention Policy:** As established in earlier audits, the database foreign keys define `ON DELETE CASCADE`. Prior to production deployment, an architectural decision is required to formalize whether candidate provenance should be protected by an append-only/soft-delete policy (`is_archived`) or `RESTRICT`.

---

## 8. Conclusion

The return contract cleanup is complete. `CandidateModel` is restored to a clean SQLAlchemy entity without iterator side effects, and `CandidateRepository.create_or_get` returns a standard Python `Tuple[CandidateModel, bool]`. Milestone 1B is finalized and ready for Milestone 1C.
