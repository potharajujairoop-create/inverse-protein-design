# Stage 2B – Step 7E-7C-4R: Persistence Architecture Final Specification Reconciliation Audit

**Date:** 2026-11-16  
**Project Workspace:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Observed HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Previous Audit Inspected:** Step 7E-7C-4Q (`docs/STAGE_2B_STEP_7E_7C_4Q_INDEPENDENT_PERSISTENCE_DEFECT_CLOSURE_AUDIT.md`)  
**Previous Audit Hashes:**
- Step 4Q: `F2062413818195F602487CD9E5A8D74FE90303DF2ED0465285EF562E2272F19F`
- Step 4P: `6E4E7B0D5D4664902D3E3C2F1325BFC1BD2B618082D1FB8841D3DEA6AFAE2320`
- Step 4O: `C498C15F85A05C7749FA1EDA8654F6D30998C59B7EE54AD2C436D35A34782BEE`  
**Audit Report File:** `docs/STAGE_2B_STEP_7E_7C_4R_PERSISTENCE_FINAL_SPECIFICATION_RECONCILIATION.md`  

---

## 1. Executive Summary and Scope Boundaries

### 1.1 Objective and Strict Scope Boundaries
This audit performs the final, strictly read-only specification reconciliation of the persistence architecture across Steps 4A through 4Q. Step 4Q established that while the persistence architecture is mathematically sound and verified at the OS primitive level, it remains entirely "design-only":
- Zero production database tables or migrations exist.
- No repository classes or Unit of Work have been implemented.
- The backend generation and property services operate entirely on in-memory dictionaries.
- PostgreSQL runtime behavior remains unverified locally due to workstation platform constraints.

The objective of Step 4R is to resolve all remaining architectural ambiguities, trade-offs, and specification gaps across twelve critical reconciliation areas (4R-01 through 4R-12) to produce the definitive, authoritative technical baseline required for Milestone 1 implementation authorization review.

**Strict Preservation Constraints Observed:**
- **Zero Modifications to Application Code:** No production files, scripts, or adapters were modified.
- **Zero Modifications to Tests:** No existing test files in `tests/` were altered.
- **Zero Schema/Migration Execution:** No Alembic migrations, SQL DDL executions, or database schema creations were performed.
- **Zero Scratch Files inside Repository:** All inspections executed memory-only via standard input.
- **Zero Git State Violations:** No commits, branch changes, resets, stashes, or unstaged modifications were introduced.
- **Exactly One Permitted Deliverable:** This report (`STAGE_2B_STEP_7E_7C_4R_...md`) is the sole file added to the repository.

---

## 2. Initial Git Preservation Snapshot

Prior to performing inspections, the Git state was verified:
- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Tracked Modified Files:** Exactly 17 files (baseline from prior steps):
  - `ARCHITECTURE.md`, `README.md`
  - `backend/schemas/__init__.py`, `backend/schemas/candidate.py`, `backend/schemas/structure.py`
  - `backend/services/__init__.py`
  - `property_prediction/__init__.py`, `property_prediction/solubility/__init__.py`, `property_prediction/thermostability/__init__.py`
  - `sequence_generation/common/__init__.py`, `sequence_generation/esmif1/adapter.py`, `sequence_generation/proteinmpnn/adapter.py`, `sequence_generation/proteinsolver/adapter.py`
  - `sequence_validation/__init__.py`, `stability_analysis/__init__.py`, `structure_evaluation/__init__.py`, `structure_prediction/__init__.py`
- **Staged Git Changes:** Exactly 0 files (`git diff --cached --stat` empty).
- **Untracked File Count:** 245 files (including Step 4Q report).

---

## 3. Source-of-Truth Reconciliation Hierarchy

The following precedence hierarchy is strictly applied to resolve conflicting decisions across previous reports:
1. **Existing project behavior and compatibility requirements:** Canonical 20-amino-acid alphabet, `derive_candidate_id(sequence)` returning `cand_{hash[:12]}`, Pydantic models in `backend/schemas/`, and export timestamp `(2026, 1, 1, 0, 0, 0)`.
2. **Explicit user-approved architectural requirements:** Durable persistence surviving process restart, composite referential integrity, independent versioned property predictions.
3. **Corrected decisions established in Step 4Q:** Formal recognition of the arrival-order trade-off for short candidate IDs; distinction between diagnostic probe queries and transactional rollbacks; Win32 file-sharing flags requirement (`FILE_SHARE_DELETE`).
4. **Decisions consistently established by earlier audits (Step 4O & 4P):** Individual relational download claim model; two-phase publication and tombstone lifecycle; explicit NULL-safe SQL CHECK constraints.
5. **New recommendations:** Clearly identified as recommendations for Milestone 1.

---

## 4. Required Reconciliation Areas (4R-01 through 4R-12)

### 4R-01 — Candidate Identity, Digest Allocation, and Deduplication
- **Canonical Sequence Normalization Rule:**
  Inspected existing source code in `sequence_validation/evaluator.py:34-75`:
  1. Input must be string; `None` or non-string rejected.
  2. Surrounding whitespace stripped via `.strip()`.
  3. Internal whitespace strictly rejected (raises error).
  4. Case normalized to uppercase: `.upper()`.
  5. Alphabet strictly validated against 20 canonical amino acids: `CANONICAL_AMINO_ACIDS = set("ACDEFGHIKLMNPQRSTVWY")`. Ambiguous residues (`B, Z, X, J`), gaps (`-`), stop codons (`*`), and numbers are strictly rejected.
  6. Digest calculation: SHA-256 computed over ASCII/UTF-8 encoded uppercase canonical string: `hashlib.sha256(cleaned_sequence.encode('utf-8')).hexdigest()`.
- **Full Digest vs. Short-Prefix Collisions:**
  - `sequence_hash VARCHAR(64) NOT NULL` stores the full 256-bit SHA-256 hex digest.
  - If `sequence_hash` matches an existing record: The sequence is identical. It is deduplicated rather than inserted as a new candidate.
  - If `sequence_hash` differs but the 12-char prefix matches: This is a short-prefix collision.
- **Definitive Identity Policy Reconciliation:**
  - *Evaluation of Policy Options:*
    - Option A: Immutable first-arrival short IDs with deterministic collision expansion.
    - Option B: Full-digest-derived candidate IDs (`cand_{sha256}`).
    - Option C: Pure surrogate UUIDs.
  - *Recommended & Reconciled Policy:* **Policy A (Hybrid Compatibility Model)**.
    - Base format: `cand_{sequence_hash[:12]}`. Column capacity: `VARCHAR(72)`.
    - If a collision occurs on `candidate_id` with a distinct `sequence_hash`, the incoming sequence expands its prefix length: $12 \to 16 \to 20 \dots 64$.
    - *Immutability vs. Arrival Order Trade-off Formalization:* Once committed, a candidate ID is permanently immutable. Intra-batch deterministic allocation is guaranteed by pre-sorting sequences lexicographically by full `sequence_hash` prior to ID assignment. Inter-batch concurrent arrival ordering follows first-committed precedence.
  - *Deduplication & Provenance Preservation:*
    - Candidate records are deduplicated at the sequence level.
    - Multiple generators or generation jobs producing the identical sequence are tracked in a dedicated relational association table: `generation_candidates(generation_id, candidate_id, provenance_json, model_scores_json, created_at)`. No generator provenance is ever overwritten.

---

### 4R-02 — Export Download and Cleanup State Machine
- **State Machine Definition:**
  - Export Lifecycle: `creating` $\to$ `published` $\to$ `downloadable` $\to$ `tombstoning` $\to$ `deleted` (or `failed`).
  - Download Claim Lifecycle: `active` $\to$ `completed` (or `aborted`, `expired`).
- **Atomic Claim-and-Open Protocol:**
  1. *Serialization Anchor:* The row in `tmprot_exports` acts as the exclusive serialization anchor.
  2. *Locking Query:*
     - PostgreSQL: `SELECT status, file_path, file_size_bytes FROM tmprot_exports WHERE export_id = :id AND status = 'downloadable' AND expires_at > clock_timestamp() FOR UPDATE;`
     - SQLite: Executed within `BEGIN IMMEDIATE` write transaction.
  3. *File Descriptor Opening:*
     - On Windows: The physical file must be opened using Win32 `CreateFileW` with flags `GENERIC_READ` and `FILE_SHARE_READ | FILE_SHARE_DELETE`. This guarantees Windows file-system locking allows renaming to tombstone while an active handle reads, but prevents accidental premature unlinking.
     - On POSIX: Standard `open(file_path, "rb")` operates with POSIX unlink-on-close semantics.
  4. *Claim Commitment:*
     - After `open()` succeeds, insert row into `export_download_claims(download_claim_id, export_id, claim_owner, lease_expires_at, status='active')` with 300s initial lease.
     - Commit the transaction. The file descriptor remains open and safely pinned.
  5. *In-Flight Heartbeat:* Streaming chunk generator asynchronously updates `lease_expires_at = clock_timestamp() + INTERVAL '300s'` every 60 seconds.
  6. *Protection Against Deletion:* The cleanup worker requires `NOT EXISTS (SELECT 1 FROM export_download_claims WHERE export_id = :id AND status = 'active' AND lease_expires_at > clock_timestamp())` before transitioning an export to `tombstoning`.

---

### 4R-03 — Export Publication, Tombstoning, and Crash Recovery
- **Exclusive Staging and Durability Protocol:**
  1. Temporary file created on same filesystem volume: `exports/{gen_id}/tmp/temp_export_{uuid}.zip`.
  2. Data block flushing: `file.flush()` followed by OS flush (`FlushFileBuffers(handle)` on Windows; `os.fdatasync(fd)` on POSIX).
  3. Parent directory sync: `os.fsync(dir_fd)` on POSIX.
  4. Atomic publication: Win32 `MoveFileExW` (flags = 0, no replace) on Windows; `os.link` + `os.unlink` on POSIX.
- **Comprehensive Crash-Point Recovery Matrix:**

| Crash Point | Possible DB State | Possible FS State | Recovery Action on Startup/Scan | Safe to Retry? |
| :--- | :--- | :--- | :--- | :---: |
| **CP-01: During ZIP write** | `creating` | Incomplete `temp_*.zip` in tmp/ | Temp file ignored; removed by orphan scanner after job lease expires. | Yes |
| **CP-02: After ZIP write, pre-flush** | `creating` | Complete file, unbuffered data | Temp file unlinked; job fails or retries cleanly. | Yes |
| **CP-03: Pre-publication** | `creating` | Fully synced temp file in tmp/ | Temp file remains unreferenced; purged after job timeout. | Yes |
| **CP-04: Post-FS publish, pre-DB commit** | `creating` | Published file at target path | Recovery detects published file matching job hash; commits DB row to `published`. | Yes (Idempotent) |
| **CP-05: Pre-tombstone rename** | `downloadable` | Primary file at `file_path` | Re-evaluate active claims; if expired, re-attempt tombstone transition. | Yes |
| **CP-06: Post-tombstone move, pre-DB update** | `tombstoning` | File moved to `.tombstone_*.zip` | Recovery checks DB `tombstone_path`; finds file; proceeds to unlink. | Yes |
| **CP-07: Post-DB tombstone update, pre-unlink**| `tombstoning` | Tombstone file exists on disk | Recovery sees `status='tombstoning'`, unlinks tombstone file, sets `status='deleted'`. | Yes |
| **CP-08: During unlink** | `tombstoning` | Partially unlinked/locked file | Re-attempt `os.remove()`; upon success, transition DB to `deleted`. | Yes |
| **CP-09: Post-unlink, pre-DB final commit** | `tombstoning` | File absent from disk | DB detects file absent; transitions status to `deleted` immediately. | Yes |

---

### 4R-04 — Cleanup and Orphan Reconciliation
- **Authoritative Cleanup Rules (Eliminating Fragile Age-Only Deletion):**
  1. *Rule 1 (Active DB Protection):* Files referenced by `tmprot_exports` in `creating`, `published`, or `downloadable` are strictly protected from deletion.
  2. *Rule 2 (Active Lease Protection):* If any unexpired claim exists in `export_download_claims`, cleanup must skip the export.
  3. *Rule 3 (Tombstone Recovery):* If a `.tombstone_*.zip` file exists on disk:
     - Check `tmprot_exports` for matching `tombstone_path`.
     - If status is `tombstoning` or `deleted`: Unlink file immediately.
     - If status is `downloadable`: Log critical alert (inconsistent state) and quarantine file.
  4. *Rule 4 (Staged Temporary Files):* Files in `tmp/temp_export_*.zip` may only be deleted if:
     - The associated `export_id` is in terminal state (`failed`, `deleted`, `aborted`), OR
     - No database record references the staging file AND the file modification time exceeds 2 hours with no active writer process.
  5. *Rule 5 (Audit Logging):* All deletions, reconciliations, and quarantine events log structured JSON audit records.

---

### 4R-05 — Relational Schema and Lifecycle Invariants
- **Definitive Relational Entity Model:**
  1. `generations`: `(generation_id PK, status, model_name, parameters_json, version, created_at, updated_at)`.
  2. `candidates`: `(candidate_id PK VARCHAR(72), sequence_hash VARCHAR(64) UNIQUE, sequence TEXT, sequence_length INT, created_at)`.
  3. `generation_candidates`: `(generation_id FK, candidate_id FK, provenance_json, model_scores_json, created_at, PRIMARY KEY (generation_id, candidate_id))`.
  4. `candidate_property_thermostability`: `(property_id PK, candidate_id FK, status, tm_score FLOAT, model_version, created_at, updated_at)`.
  5. `candidate_property_solubility`: `(property_id PK, candidate_id FK, status, solubility_score FLOAT, model_version, created_at, updated_at)`.
  6. `candidate_structure_predictions`: `(prediction_id PK, generation_id FK, candidate_id FK, status, output_structure_path, output_structure_sha256, mean_plddt, error_message, started_at, completed_at, cancelled_at, UNIQUE (prediction_id, generation_id, candidate_id))`.
  7. `candidate_structural_evaluations`: `(evaluation_id PK, prediction_id, generation_id, candidate_id, evaluation_method, status, aligned_rmsd, tm_score, alignment_length, error_message, created_at, completed_at, cancelled_at, FOREIGN KEY (prediction_id, generation_id, candidate_id) REFERENCES candidate_structure_predictions(prediction_id, generation_id, candidate_id) ON DELETE CASCADE)`.
  8. `tmprot_exports`: `(export_id PK, generation_id FK, request_fingerprint VARCHAR(64) UNIQUE, status, file_path, file_size_bytes, sha256_hash, tombstone_path, created_at, expires_at, deleted_at)`.
  9. `export_download_claims`: `(download_claim_id PK, export_id FK, claim_owner, lease_acquired_at, lease_expires_at, status, released_at)`.

---

### 4R-06 — Repository Architecture and Unit of Work
- **Core Persistence Boundary Contracts:**
  - `GenerationRepository`: `get_by_id`, `create`, `update_status(expected_version)`.
  - `CandidateRepository`: `get_by_id`, `get_by_sequence_hash`, `insert_batch(candidates)`.
  - `CandidateProvenanceRepository`: `record_generation_associations(generation_id, candidate_provenances)`.
  - `PropertyRepository`: `get_thermostability`, `get_solubility`, `upsert_thermostability`, `upsert_solubility`.
  - `StructurePredictionRepository`: `get_by_id`, `create`, `update_lifecycle`.
  - `StructuralEvaluationRepository`: `get_by_id`, `list_for_prediction`, `create_evaluation`, `update_metrics`.
  - `ExportRepository`: `get_by_fingerprint`, `create_export`, `update_published`, `transition_tombstone`.
  - `DownloadClaimRepository`: `acquire_claim(export_id, owner)`, `renew_lease(claim_id)`, `release_claim(claim_id)`.
- **Unit of Work Failure & Exception Safety Contract:**
  - Repositories never call `session.commit()`.
  - `GenerationUnitOfWork.__exit__` guarantees:
    1. If application exception occurred: Rollback transaction unconditionally. If rollback fails, invoke `session.invalidate()` to close and discard the poisoned connection from the pool, attach rollback note via `exc_val.add_note()`, and propagate the original application exception.
    2. If commit fails: Rollback transaction, invalidate connection, and raise `UnitOfWorkCommitError` chained from original cause.

---

### 4R-07 — SQLite and PostgreSQL Portability
- **Dialect Separation and Feature Guarantees:**
  - *SQLite Configuration:*
    - PRAGMAs executed on connect: `foreign_keys=ON; journal_mode=WAL; synchronous=NORMAL; busy_timeout=10000;`.
    - Writer sessions bind `execution_options(sqlite_immediate=True)` triggering engine `begin` listener: `conn.exec_driver_sql("BEGIN IMMEDIATE")`.
    - Total retry deadline: Exponential jittered backoff ($50\text{--}150\text{ ms} \times 2^{\text{attempt}}$) capped at 5 attempts ($\approx 3.1\text{ s}$).
  - *PostgreSQL Configuration:*
    - Row-level locking: `SELECT ... FOR UPDATE` with `NOW()` / `clock_timestamp()`.
    - SQLSTATE extraction: Evaluates `e.orig.sqlstate` (psycopg3) and `e.orig.pgcode` (psycopg2).
    - Uniqueness collision identification: Extracts `e.orig.diag.constraint_name == 'candidates_pkey'`.
    - CI Plan: Containerized GitHub Actions running PostgreSQL 16 on Linux.

---

### 4R-08 — Optimistic Concurrency and Update Disambiguation
- **Atomic Predicate & Version Increment:**
  - SQL: `UPDATE generations SET status = :new_status, version = version + 1 WHERE generation_id = :id AND version = :expected_version;`
- **Zero-Row Disambiguation Contract:**
  - A zero-row return immediately triggers rollback.
  - A diagnostic query (`SELECT version, status FROM generations WHERE generation_id = :id`) is executed strictly to populate descriptive exception details (`StaleObjectVersionError` vs `GenerationNotFoundError`). The transaction is already aborted, ensuring no race hazard.

---

### 4R-09 — Canonical Manifest, Fingerprint, and Reproducibility
- **Manifest Canonicalization Contract:**
  - Number policy: IEEE 754 64-bit float. Negative zero (`-0.0`) normalized to `0.0`. `NaN` and `Infinity` strictly rejected (`allow_nan=False`).
  - Key ordering: Sorted by Unicode codepoint (`sort_keys=True`).
  - Whitespace: Stripped outside literals (`separators=(',', ':')`).
  - Encoding: UTF-8 without BOM.
- **Reproducibility Tiers:**
  1. *Logical Idempotency:* Guaranteed across all platforms via SHA-256 fingerprint over the 10 material domain fields.
  2. *Same-Runtime Byte Reproducibility:* Guaranteed on Python 3.13 host via fixed ZIP entry timestamps `(2026, 1, 1, 0, 0, 0)`, fixed permissions `0o644 << 16`, and fixed compression level 6.
  3. *Cross-Platform Byte Reproducibility:* Classified as unverified across different operating system zlib implementations; logical artifact equivalence is the primary architectural invariant.

---

### 4R-10 — API and Existing-Service Integration
- **Preservation of Existing Public APIs:**
  - All existing routes (`POST /api/generation/generate`, `GET /api/generation/{id}`, `POST /api/property/thermostability/jobs`, etc.) retain identical request and response schemas (`CandidateResponse`, `GenerationResponse`).
  - `GenerationService` and `PropertyService` swap their internal memory dictionaries (`self._generation_results`) for `GenerationUnitOfWork` repository calls.
  - Process restart survival is enabled seamlessly without altering frontend or external client contracts.

---

### 4R-11 — Milestone 1 Implementation Sequence

The implementation is broken into ten dependency-ordered modules:

```mermaid
flowchart TD
    M01["Module 1: Database Engine & Dialect Listeners"] --> M02["Module 2: Alembic Migrations & Relational Schema"]
    M02 --> M03["Module 3: Candidate Identity & Sequence Normalization"]
    M03 --> M04["Module 4: Generation Repository & Unit of Work"]
    M04 --> M05["Module 5: Independent Property Persistence"]
    M04 --> M06["Module 6: Structure Prediction & Evaluation Repositories"]
    M05 --> M07["Module 7: Export Staging, Publication & Recovery"]
    M07 --> M08["Module 8: Download Claims & Cleanup Worker"]
    M06 --> M09["Module 9: Service Layer Integration (Generation, Property, Structure)"]
    M08 --> M09
    M09 --> M10["Module 10: Multiworker, Concurrency & Restart Verification"]
```

1. **Module 1: Database Engine & Dialect Listeners:** Configure SQLite PRAGMAs, `BEGIN IMMEDIATE` begin listener, and PostgreSQL connection factory.
2. **Module 2: Alembic Migrations & Relational Schema:** Author initial migration creating all 9 tables with explicit CHECK constraints.
3. **Module 3: Candidate Identity & Sequence Normalization:** Implement uppercase ASCII normalization, `derive_candidate_id`, and prefix-expansion allocator.
4. **Module 4: Generation Repository & Unit of Work:** Implement `GenerationRepository`, `CandidateRepository`, and `GenerationUnitOfWork` with exception preservation.
5. **Module 5: Independent Property Persistence:** Implement `PropertyRepository` for thermostability and solubility.
6. **Module 6: Structure Prediction & Evaluation Repositories:** Implement `StructurePredictionRepository` and append-only `StructuralEvaluationRepository`.
7. **Module 7: Export Staging, Publication & Recovery:** Implement Win32/POSIX no-clobber publication and crash-recovery scanner.
8. **Module 8: Download Claims & Cleanup Worker:** Implement `DownloadClaimRepository`, in-flight heartbeats, and safe tombstone cleanup.
9. **Module 9: Service Layer Integration:** Refactor `GenerationService`, `PropertyService`, and `StructureService` to use Unit of Work.
10. **Module 10: Concurrency & Restart Verification:** Execute the full 18-scenario verification suite.

---

### 4R-12 — Acceptance Criteria and Verification Matrix

| Test ID | Scenario | Expected Outcome | Failure Condition | Target Platform | Test Type |
| :---: | :--- | :--- | :--- | :---: | :---: |
| **AC-01** | Candidate Deduplication | Identical sequence returns existing ID; adds association | Duplicate candidate row created | SQLite / PostgreSQL | Unit / Integration |
| **AC-02** | Short Prefix Collision | Colliding prefix expands $12 \to 16$; committed ID immutable | Overwrites existing ID or crashes | SQLite / PostgreSQL | Concurrency |
| **AC-03** | Concurrent Candidate Insert | Row lock or retry resolves conflict cleanly | Unhandled unique violation | SQLite / PostgreSQL | Concurrency |
| **AC-04** | Prediction Lifecycle CHECKs | Null fields in completed state or metrics in failed state rejected | Invalid state persists | SQLite / PostgreSQL | Schema / DB |
| **AC-05** | Degenerate Alignment ($N < 3$) | Superposition fails; status $\to$ `'failed'`; metrics NULL | Non-null metric written | Any | Unit / Domain |
| **AC-06** | Evaluation Immutability | Update on completed/failed evaluation row rejected | Terminal row mutated | SQLite / PostgreSQL | Schema / Concurrency |
| **AC-07** | Unit of Work Rollback | Application exception preserved via `add_note`; connection discarded | Exception swallowed or poisoned conn | SQLite / PostgreSQL | Unit / Integration |
| **AC-08** | SQLite `BEGIN IMMEDIATE` | Writer transaction acquires immediate lock; readers unaffected | Deadlock on lock upgrade | SQLite | Concurrency |
| **AC-09** | Windows `MoveFileExW` | Target collision returns error 183; does not overwrite | Destination clobbered | Windows | Host Primitive |
| **AC-10** | Crash Recovery Tombstone | Incomplete tombstone reconciled and unlinked on scan | Dangling tombstone remains | Any | Recovery |
| **AC-11** | Download Claim Race | File opened under active DB lock; cleanup blocks | Download streams truncated file | Windows / Linux | Concurrency |
| **AC-12** | In-Flight Heartbeat Renewal | Active download lease extended; cleanup skips | Valid download severed | Any | Integration |
| **AC-13** | ZIP Byte Reproducibility | Identical inputs produce byte-identical archive | Hash mismatch across runs | Windows / Linux | Unit / Domain |
| **AC-14** | Process Restart Recovery | Generation and property records load cleanly after reboot | In-memory loss on reboot | SQLite / PostgreSQL | Integration / E2E |

---

## 5. Design Decision Register

| ID | Decision | Final Reconciled Policy | Alternatives Rejected | Compatibility Impact | Verification Required |
| :---: | :--- | :--- | :--- | :--- | :--- |
| **DDR-01** | Candidate ID Format | Hybrid compatibility: `cand_{hash[:12]}` expanding to 16..64 on collision. | Pure UUID; Full 64-char ID. | Preserves existing 12-char IDs; supports up to 72 chars. | Unit test prefix expansion. |
| **DDR-02** | Intra-Batch ID Order | Lexicographical sort of full SHA-256 before allocation within batch. | Insertion-order allocation. | Guaranteed order independence within any single batch. | Multi-order batch test. |
| **DDR-03** | Download File Opening | Open file descriptor under active DB lock *before* committing claim. | Commit claim before open. | Prevents cleanup deleting file during open window. | Concurrency race test. |
| **DDR-04** | Windows File Sharing | Use Win32 `CreateFileW` with `FILE_SHARE_READ \| FILE_SHARE_DELETE`. | Standard Python `open()`. | Enables atomic tombstone rename while open on Windows. | Win32 ctypes test. |
| **DDR-05** | Cleanup Policy | Require unexpired lease = False AND job status in terminal state. | Age-based threshold (2 hours). | Live long-running exports protected from deletion. | Cleanup worker test. |
| **DDR-06** | SQLite Begin Strategy | Scoped engine `begin` listener conditioned on `sqlite_immediate=True`. | Global `BEGIN IMMEDIATE`. | Prevents write locks on SELECT and Alembic introspection. | SQLite concurrency test. |
| **DDR-07** | UoW Exception Safety | Unconditional rollback with `session.invalidate()` and `exc_val.add_note()`. | Ignore rollback failures. | Original application exception never swallowed. | UoW failure test. |
| **DDR-08** | Evaluation State Machine | 5 discrete states; cancelled jobs terminate cleanly; retries create new records. | Mutate failed rows in-place. | Preserves audit trail and append-only evaluation history. | State machine unit test. |
| **DDR-09** | Diagnostic Probe Locking | Document post-update SELECT as diagnostic-only; rollback occurs regardless. | Assume SELECT is race-free. | Zero race vulnerability on optimistic locking failure. | Stale update test. |
| **DDR-10** | Manifest Canonicalization | Normalize negative zero to `0.0`, disallow NaN/Inf, sort keys, UTF-8. | Plain `json.dumps()`. | RFC 8785 compliant canonicalization. | Serialization unit test. |

---

## 6. Remaining Blockers and Platform Limitations

1. **PostgreSQL Execution Environment:**
   - Workstation lacks local PostgreSQL server and `psycopg` drivers in `.venv`.
   - *Status:* Classified as a platform boundary. Specification is 100% complete; empirical testing is scheduled for Linux containerized CI during Milestone 1. Does not block specification authorization.
2. **SQLAlchemy and Alembic Local Installation:**
   - Packages are declared in design specifications but not yet installed in `.venv`.
   - *Status:* Package installation will occur in Module 1 of Milestone 1 upon authorization.

---

## 7. Final Readiness Verdict

All twelve reconciliation areas (4R-01 through 4R-12) have been thoroughly investigated, conflicting proposals across prior audits have been formally reconciled, and complete specifications for schemas, state machines, repositories, crash recovery, and implementation sequencing are established.

$$\mathbf{READY\ FOR\ MILESTONE\ 1\ IMPLEMENTATION\ AUTHORIZATION\ REVIEW}$$

*(Explicit Declaration: Milestone 1 implementation has NOT commenced and is NOT authorized by this audit. No code, tables, migrations, repositories, or services were created or modified.)*

---

## 8. Final Git Preservation Verification

- **Branch:** `feature/esmif1-adapter` (Unchanged)
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95` (Unchanged)
- **Tracked Modified Files:** Exactly 17 files (Identical to pre-audit baseline, zero modified)
- **Staged Changes:** Exactly 0 files
- **Untracked File Delta:** Pre-audit 245 files $\to$ Post-audit 246 files (Strictly $+1$ new report: `docs/STAGE_2B_STEP_7E_7C_4R_PERSISTENCE_FINAL_SPECIFICATION_RECONCILIATION.md`)
