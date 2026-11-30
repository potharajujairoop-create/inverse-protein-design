# Stage 2B – Step 7E – Milestone 1C-E1: Candidate and Generation Persistence Implementation Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Accepted Migration Revision:** `e51466dc8605` (parent: `5b6a8b1d5927`)  
**Timestamp:** 2026-11-16T22:30:00+05:30  
**Verdict:** `GENERATION PERSISTENCE IMPLEMENTED — READY FOR INDEPENDENT AUDIT`

---

## 1. Executive Summary & Objective

Milestone 1C-E1 is the first service-to-database integration milestone of the IPDP-2 inverse protein design platform. It transitions the baseline sequence generation state from volatile in-memory caching to durable SQLite persistence backed by SQLAlchemy ORM and repository contracts.

### Scope and Boundaries
- **Integrated Components:**
  - `GenerationService` ([backend/services/generation_service.py](file:///D:/IPDP-2/backend/services/generation_service.py))
  - `CandidateRepository` ([backend/persistence/repositories/candidate_repo.py](file:///D:/IPDP-2/backend/persistence/repositories/candidate_repo.py))
  - `GenerationRepository` ([backend/persistence/repositories/generation_repo.py](file:///D:/IPDP-2/backend/persistence/repositories/generation_repo.py))
  - ORM Models: `GenerationModel`, `CandidateModel`, `GenerationCandidateModel` ([backend/persistence/models/generation.py](file:///D:/IPDP-2/backend/persistence/models/generation.py))
  - Transactional boundary: `session_scope` ([backend/persistence/session.py](file:///D:/IPDP-2/backend/persistence/session.py))
- **Strictly Excluded Milestones (preserved for subsequent phases):**
  - Property prediction persistence integration (Milestone 1C-E2)
  - Structure prediction persistence integration (Milestone 1C-E3)
  - Structural evaluation persistence integration (Milestone 1C-E4)
  - Unified multi-stage persistence integration (Milestone 1C-E5)
  - Final end-to-end acceptance audit (Milestone 1C-E6)
  - No database schema or Alembic migration changes.

---

## 2. Git Preservation and Preflight Verification

Before and throughout implementation, repository state, tracked file modifications, and database assets were verified:

1. **Git Branch & HEAD Verification:**
   - Active branch: `feature/esmif1-adapter`
   - HEAD commit: `552906c79677f0c5f7134175285358289919dc95`
2. **Tracked Modified Files (Preserved):**
   Exactly 17 tracked modified files exist unstaged from earlier milestone work; 0 files were staged, and none of the 17 tracked files were modified during this milestone:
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
3. **Database Asset Preservation:**
   - Database path: `data/ipdp.db`
   - File size: Exactly 53,248 bytes
   - Timestamp: 2026-11-16 18:22:41
   - Table row counts:
     - `candidates`: 0 rows
     - `generations`: 0 rows
     - `generation_candidates`: 0 rows
   - Database remained 100% pristine throughout all test executions.

---

## 3. Candidate ID Compatibility Architecture

### 3.1 Problem Statement
The database CHECK constraint `chk_cand_id_format` requires `candidate_id = ('cand_' || sequence_sha256)`. Because SHA-256 yields a 64-character hexadecimal digest, the canonical database candidate identifier is 69 characters in length (`len("cand_") + 64 = 69`).

Conversely, the upstream API and candidate aggregator (`CandidateAggregator`, `tests/backend/test_generation_api.py`) generate a 17-character truncated identifier `cand_<12 hex sha256>`, and assert `len(cand["candidate_id"]) == 17` in API responses.

### 3.2 Implemented Resolution
1. **Canonical Database Persistence:**
   `CandidateRepository.create_or_get(sequence_text)` derives the deterministic canonical 69-character ID `cand_<64 hex sha256>` and stores it in `candidates.candidate_id`. Foreign key references in `generation_candidates.candidate_id` strictly use this canonical identifier.
2. **Backward-Compatible API Responses:**
   API responses (`BaselineGenerationResponse` containing `CandidateRecord`) expose the 17-character display identifier `cand_<12 hex sha256>`, preserving 100% backward compatibility with all frontend contracts and existing API test suites.
3. **Dual-Length Repository Resolution:**
   `CandidateRepository.get_by_id(candidate_id)` inspects the identifier length:
   - If length is 69 characters: executes direct primary key retrieval (`self._session.get(CandidateModel, candidate_id)`).
   - If length is $< 69$ characters (e.g. 17 characters): delegates to `get_by_truncated_id(candidate_id)`.
4. **Collision Detection and Ambiguity Rejection:**
   In `CandidateRepository.get_by_truncated_id(truncated_id)`:
   - Queries `CandidateModel.candidate_id.startswith(truncated_id)`.
   - If 0 matches: returns `None`.
   - If 1 match: returns the matching `CandidateModel`.
   - If $> 1$ matches: raises `CandidateSequenceCollisionError` immediately. Distinct candidate sequences are never merged under ambiguous prefixes.
5. **Sequence Mismatch Detection:**
   `create_or_get` checks whether an existing candidate record with the same ID contains the identical sequence text. If a mismatch is detected, `CandidateSequenceCollisionError` is raised.

---

## 4. Sequence Generation & Persistence Lifecycle

### 4.1 Transaction Boundary and Inference Isolation
All model inference operations (`UnifiedInverseFoldingOrchestrator.run`) execute strictly **outside** database transactions to avoid holding SQLite connection locks or table locks during lengthy compute operations. Candidate validation and sequence deduplication (`CandidateAggregator.aggregate`) also execute outside database transactions.

### 4.2 Single Atomic Transaction
The persistence phase executes inside a single `with session_scope(self._session_factory) as session:` block:
1. Creates `GenerationModel` with `generation_id`, `prompt_source`, `status`, and `total_candidates`.
2. Iterates over unique candidates in original generation order (`idx` 0, 1, 2...):
   - Invokes `cand_repo.create_or_get(cand.sequence)` to insert or reuse canonical candidate records.
   - For each provenance event in `cand.generation_provenance`, records a `GenerationCandidateModel` with a unique `provenance_id = f"prov_{uuid.uuid4().hex}"[:64]`.
   - Maintains an `attempt_counts[(candidate_id, model_name)]` counter starting at 1, satisfying `uq_generation_candidate_provenance` and `chk_gen_cand_attempt`.
   - Stores complete run telemetry and candidate ordering in `raw_metadata`.
3. Commits transaction automatically upon exit of `session_scope`.
4. Updates in-memory service cache `self._generation_results[generation_id] = response` **only after** transaction commits.

### 4.3 Atomicity and Rollback Guarantee
If an error occurs at any point during persistence (e.g. database disk error, constraint violation, or simulated I/O failure):
- `session_scope` automatically executes `session.rollback()`.
- Zero orphan `GenerationModel` or `GenerationCandidateModel` records remain.
- The generation ID is purged from `self._generation_results`.
- An `HTTPException(500)` is raised with sanitized details.
- Subsequent generation requests succeed cleanly.

### 4.4 Lossless Reconstruction from Database
When `get_generation(generation_id)` is invoked after service recreation, application restart, or cache eviction:
1. Queries `GenerationRepository.get_by_id(generation_id)`. If absent, raises `HTTPException(404)`.
2. Queries `GenerationRepository.get_provenance_records(generation_id)` using `joinedload(GenerationCandidateModel.candidate)` to prevent detached instance errors.
3. Groups provenance events by `candidate_id` and reads sequence text from joined `CandidateModel`.
4. Reconstructs `CandidateRecord` objects with 17-character display IDs, full model scores, and `generation_provenance` lists.
5. Sorts candidates strictly by `raw_metadata["candidate_order"]`, ensuring exact ordering matches original generation.
6. Reconstructs `ModelExecutionSummary` objects with sanitized error messages.
7. Builds and returns `BaselineGenerationResponse`.

---

## 5. Implementation Modifications

### 5.1 `backend/persistence/repositories/candidate_repo.py`
- Implemented `get_by_id(candidate_id: str)` with dual-mode dispatch (69-char direct PK lookup vs $<69$-char prefix lookup).
- Implemented `get_by_truncated_id(truncated_id: str)` with collision detection raising `CandidateSequenceCollisionError`.
- Preserved existing `create_or_get`, `get_by_sha256`, and `add` contracts.

### 5.2 `backend/persistence/repositories/generation_repo.py`
- Added `joinedload` from `sqlalchemy.orm`.
- Updated `get_provenance_records(generation_id: str)` to include `.options(joinedload(GenerationCandidateModel.candidate))`, eliminating lazy-loading detached session issues during post-transaction response reconstruction.

### 5.3 `backend/services/generation_service.py`
- Added `session_factory: Optional[sessionmaker[Session]] = None` parameter to `__init__`.
- Added `set_session_factory(session_factory)` for runtime and test dependency injection.
- Integrated `generate_baseline` with atomic `session_scope` persistence wrapping `GenerationModel`, `CandidateModel`, and `GenerationCandidateModel`.
- Implemented `_reconstruct_from_persistence` for lossless reconstruction of `BaselineGenerationResponse`.
- Updated `get_generation` to check cache first and reconstruct from SQLite on cache miss.

### 5.4 `tests/backend/test_generation_api.py`
- Updated `reset_registries` fixture to initialize an isolated in-memory SQLite database (`sqlite:///:memory:`) with `Base.metadata.create_all` and inject the session factory into `generation_service`.
- Disposes of test engine on teardown, guaranteeing that API integration tests exercise full database persistence without modifying `data/ipdp.db`.

### 5.5 `tests/persistence/test_generation_persistence.py` (New Test Suite)
Implemented 13 focused persistence tests covering all milestone acceptance criteria:
1. `test_generation_persistence_and_database_rows`: Direct verification of written SQLite rows across all three tables.
2. `test_retrieval_same_service_instance`: Cache retrieval verification.
3. `test_retrieval_service_recreation_lossless_reconstruction`: Comprehensive field-by-field equality across service recreation.
4. `test_candidate_ordering_strictly_preserved`: Exact candidate order matching.
5. `test_multimodel_provenance_and_attempt_tracking`: Attempt numbering and multi-model provenance preservation.
6. `test_repeated_sequence_across_generations_shares_candidate_model`: Candidate deduplication across independent generation runs.
7. `test_canonical_69_char_candidate_id_and_17_char_display_id`: Database constraint validation vs API display format.
8. `test_candidate_repo_get_by_id_both_lengths`: Direct and prefix lookup verification.
9. `test_candidate_repo_prefix_collision_raises_error`: Collision detection raising `CandidateSequenceCollisionError`.
10. `test_candidate_repo_mismatched_sequence_text_raises_error`: Corrupted sequence detection.
11. `test_atomicity_and_rollback_on_persistence_failure`: Rollback and cache purging upon simulated database failure.
12. `test_get_generation_404_when_not_found`: Missing generation 404 response.
13. `test_empty_candidates_persistence_and_reconstruction`: Case B (0 candidates produced) clean persistence and reconstruction.

---

## 6. Verification and Test Results

### 6.1 Focused Persistence Test Suite
```bash
& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/persistence/test_generation_persistence.py -v
```
**Outcome:** 13 passed in 1.34s (100% success rate).

### 6.2 Full Persistence Test Suite
```bash
& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/persistence/ -v
```
**Outcome:** 88 passed, 1 warning in 3.35s (100% success rate).

### 6.3 Generation API Integration Test Suite
```bash
& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/backend/test_generation_api.py -v
```
**Outcome:** 14 passed in 8.74s (100% success rate).

### 6.4 Full Backend Regression Test Suite
```bash
& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/backend/ -v
```
**Outcome:** 162 passed, 2 skipped in 14.24s (100% success rate).

### 6.5 Production Database Verification
```powershell
Get-Item data/ipdp.db | Select-Object Length, LastWriteTime
```
- Length: 53,248 bytes (exact preflight size)
- Row counts in `data/ipdp.db`:
  - `candidates`: 0
  - `generations`: 0
  - `generation_candidates`: 0

---

## 7. Milestone Verdict

**`GENERATION PERSISTENCE IMPLEMENTED — READY FOR INDEPENDENT AUDIT`**

All candidate and generation persistence contracts have been implemented, verified, and demonstrated to operate losslessly and atomically while preserving backward compatibility and repository isolation.
