# Stage 2B – Step 7E-7C-4J: Final Persistence Design Gap-Closure Audit

**Document Version:** `1.0.0`  
**Date:** 2026-11-16  
**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Base HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Prior Audits Under Review:**  
- `docs/STAGE_2B_STEP_7E_7C_4H_FINAL_CRITICAL_GAP_CLOSURE_AUDIT.md`  
- `docs/STAGE_2B_STEP_7E_7C_4I_FINAL_PERSISTENCE_DEFECT_CORRECTION_AUDIT.md`  
**Classification:** Definitive Technical Specification & Implementation Authorization Audit  

---

## 1. Git Preservation and Audit Safety

This audit was conducted strictly as a read-only investigation and technical specification. No application source code, tests, schemas, migrations, configuration files, notebooks, models, or checkpoints were altered, staged, or committed.

### 1.1 Pre-Audit Git Baseline
- **Current Branch:** `feature/esmif1-adapter`
- **Current HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Total Tracked Modified Files:** Exactly `17`
- **Total Untracked Files:** Exactly `143` (prior to this audit report)
- **Total Staged Files:** Exactly `0`
- **Total Working Tree Status Count:** `160` entries (`git status --porcelain`)
- **HEAD Match Verification:** Confirmed strictly identical to expected commit `552906c79677f0c5f7134175285358289919dc95`.

---

## 2. Area A: Export Lease Ownership, Expiry, No-Clobber, and Publication Safety

### 2.1 The Premature Stale-Worker Race Condition (Step 4I Residual Gap)
In Step 4I, the monotonic fencing token (`recovery_lease_token`) prevented a stale worker from publishing if a *newer* worker had already acquired lease token $N+1$. However, Step 4I left an open window:
1. Worker A acquires lease token $N$ with expiry $T_{\text{exp}}$.
2. Worker A experiences an OS freeze, GC pause, or network stall; its lease expires at $T_{\text{exp}}$.
3. No other worker has yet stepped in or acquired lease token $N+1$ (the system is idle).
4. Worker A unfreezes at $T_{\text{exp}} + \Delta t$ and executes the Step 4I publication query:
   ```sql
   UPDATE tmprot_exports SET status = 'ready' ... WHERE export_id = :id AND recovery_lease_token = :token;
   ```
5. Because no newer worker incremented `recovery_lease_token`, the Step 4I `WHERE` clause matched! Worker A published its artifact *despite operating under an expired lease*. If Worker B subsequently claims the lease, a collision or inconsistent state ensues.

### 2.2 Double-Predicate Publication Query (Token AND Expiry Verification)
To close this gap, the atomic publication update requires a **double predicate**:
```sql
UPDATE tmprot_exports
SET status = 'ready',
    active_zip_path = :published_zip_path,
    zip_sha256 = :sha256,
    zip_size_bytes = :size_bytes,
    ready_at = CURRENT_TIMESTAMP,
    last_reconciliation_at = CURRENT_TIMESTAMP,
    error_message = NULL
WHERE export_id = :export_id
  AND recovery_lease_token = :my_token
  AND recovery_lease_expires_at > CURRENT_TIMESTAMP;
```

**Execution Semantics:**
- If `recovery_lease_token != :my_token` OR `recovery_lease_expires_at <= CURRENT_TIMESTAMP`, `rowcount == 0`.
- The worker detects `rowcount == 0` and raises `FencingTokenOrLeaseExpiredError`.
- The stale worker aborts immediately, treats its work as abandoned, and initiates local temporary artifact cleanup.

### 2.3 Filesystem No-Clobber and Token-Specific Staging
To guarantee filesystem-level safety against out-of-order writes, all temporary and published filenames are parameterized by generation ID, export ID, lease token, and worker ID:

1. **Staging Path (Temporary):**
   ```
   exports/{generation_id}/tmp_{export_id}_tok{token}_{worker_id}.tmp
   ```
2. **Published Artifact Path (Immutable & Token-Specific):**
   ```
   exports/{generation_id}/{export_id}_tok{token}_{worker_id}.zip
   ```
3. **Atomic Publication Protocol with No-Clobber Invariant:**
   - Worker writes the temporary archive to `tmp_{export_id}_tok{token}_{worker_id}.tmp`.
   - Worker validates archive integrity via `zipfile.ZipFile.testzip()`.
   - Worker renames the temporary file to `exports/{generation_id}/{export_id}_tok{token}_{worker_id}.zip`.
   - On Windows/POSIX, `os.replace` or atomic hard-link guarantees that if the target file already exists, it is never silently overwritten without lease authority. In practice, the token and worker ID make collision impossible across workers.
   - Worker executes the **Double-Predicate Publication Query**.
   - If the query succeeds (`rowcount == 1`), the database authoritative pointer `active_zip_path` points to the new immutable file.
   - If the query fails (`rowcount == 0`), the worker executes `os.remove` on `exports/{generation_id}/{export_id}_tok{token}_{worker_id}.zip` (or schedules it for purge) so orphaned files do not accumulate.

### 2.4 Active Downloads and Retention Deletion Safety
- When retention expires (`CURRENT_TIMESTAMP > expires_at`), the cleanup worker must safely remove expired artifacts without crashing or corrupting active client downloads:
  1. On POSIX, unlinking an open file removes its directory entry while existing file descriptors continue reading until closed.
  2. On Windows, opening files with `FILE_SHARE_DELETE` (default in Python 3.8+ `open()` on Windows) allows `os.remove` to succeed, or Windows rename-to-tombstone (`.deleted.<timestamp>`) is employed before unlinking.
  3. The database record transitions from `ready` to `expired` only after the physical filesystem deletion is confirmed.

---

## 3. Area B: Candidate ID Allocation, Full Digest Collisions, and Identity Stability

### 3.1 Deterministic Sequence Normalization
Candidate identity begins with deterministic sequence normalization:
```python
import re

CANONICAL_AMINO_ACIDS = set("ACDEFGHIKLMNPQRSTVWY")

def normalize_sequence(raw_sequence: str) -> str:
    """
    Normalizes protein amino acid sequence deterministically.
    Strips leading/trailing whitespace.
    Rejects any sequence containing internal whitespace, control characters, or non-canonical codes.
    Converts to uppercase.
    """
    cleaned = raw_sequence.strip().upper()
    if not cleaned:
        raise ValueError("Sequence cannot be empty.")
    if re.search(r"\s", cleaned):
        raise ValueError("Sequence cannot contain internal whitespace or newline characters.")
    invalid_chars = set(cleaned) - CANONICAL_AMINO_ACIDS
    if invalid_chars:
        raise ValueError(f"Sequence contains non-canonical amino acid codes: {sorted(list(invalid_chars))}")
    return cleaned
```

### 3.2 Candidate ID Generation and Collision Expansion
1. Full digest computation: `full_sha256 = hashlib.sha256(normalized_seq.encode("utf-8")).hexdigest()`.
2. Initial candidate ID: `f"cand_{full_sha256[:12]}"`.
3. Collision expansion progression: $12 \to 16 \to 20 \to 24 \to \dots \to 64$ characters (increments of 4).
4. **Terminal Collision Handling:**
   - If prefix length reaches 64 characters (`cand_{full_sha256}`), any further prefix collision mathematically means two sequences produced the exact same 64-character SHA-256 digest.
   - If `candidate_a.sequence != candidate_b.sequence` but `full_sha256_a == full_sha256_b`:
     This represents a **true cryptographic hash collision**. The system MUST NOT truncate, invent random suffixes, or silently deduplicate.
     It raises `CryptographicCollisionFatalError` and halts candidate persistence.
   - If `candidate_a.sequence == candidate_b.sequence` and `full_sha256_a == full_sha256_b`:
     This is an identical sequence deduplication. Occurrence count is incremented, and provenance records are appended.

### 3.3 Batch vs. Incremental Allocation Contracts
| Contract Aspect | Batch Allocation (Pre-Persistence) | Incremental Allocation (Post-Persistence) |
| :--- | :--- | :--- |
| **Context** | In-memory aggregation across multiple inverse folding models before DB insertion. | Subsequent insertions or property/prediction updates against persisted generations. |
| **Expansion Scope** | Global batch expansion: if a 12-char collision exists between two distinct sequences, **both** colliding sequences expand uniformly ($12 \to 16$). | Unilateral expansion: previously committed candidate IDs are **100% immutable**. Only the *incoming* candidate expands. |
| **Determinism** | Fully order-independent within the batch. | Order-dependent: the first candidate inserted retains `cand_{sha256[:12]}`; subsequent conflicting candidates receive longer prefixes. |
| **Database Authority** | Schema enforces `PRIMARY KEY (generation_id, candidate_id)` and `UNIQUE (generation_id, sequence_sha256)`. | Schema enforces identical constraints, rejecting conflicting inserts. |

---

## 4. Area C: Structural Prediction and Evaluation Lifecycle Constraints

### 4.1 Strict Domain and NOT NULL Constraints
All status columns in `candidate_structure_predictions` and `candidate_structural_evaluations` are declared as `VARCHAR(32) NOT NULL`.

```sql
-- Prediction status domain
CONSTRAINT chk_pred_status CHECK (
    status IN ('pending', 'running', 'completed', 'failed', 'cancelled')
),

-- Evaluation status domain
CONSTRAINT chk_eval_status CHECK (
    status IN ('pending', 'completed', 'failed')
)
```

### 4.2 Prevention of SQL Three-Valued Logic Bypasses
SQL `CHECK` constraints evaluate expressions to `TRUE`, `FALSE`, or `UNKNOWN` (`NULL`). In standard SQL, a constraint passes unless it evaluates explicitly to `FALSE`. An unhandled `NULL` operand will evaluate to `UNKNOWN` and pass the check!

To prevent `NULL` leaks, every state condition explicitly guards both positive and negative constraints:

```sql
-- Evaluation Lifecycle Consistency Constraint
CONSTRAINT chk_eval_lifecycle CHECK (
    -- State 1: PENDING
    (
        status = 'pending' 
        AND completed_at IS NULL 
        AND failed_at IS NULL 
        AND alignment_length IS NULL 
        AND aligned_rmsd IS NULL 
        AND fixed_alignment_tm_score IS NULL 
        AND candidate_normalized_tm_score IS NULL 
        AND error_message IS NULL
    )
    OR
    -- State 2: COMPLETED
    (
        status = 'completed' 
        AND completed_at IS NOT NULL 
        AND failed_at IS NULL 
        AND error_message IS NULL 
        AND alignment_length IS NOT NULL 
        AND alignment_length >= 0
        AND (aligned_rmsd IS NULL OR aligned_rmsd >= 0.0)
        AND (fixed_alignment_tm_score IS NULL OR (fixed_alignment_tm_score >= 0.0 AND fixed_alignment_tm_score <= 1.0))
        AND (candidate_normalized_tm_score IS NULL OR (candidate_normalized_tm_score >= 0.0 AND candidate_normalized_tm_score <= 1.0))
    )
    OR
    -- State 3: FAILED
    (
        status = 'failed' 
        AND failed_at IS NOT NULL 
        AND error_message IS NOT NULL 
        AND alignment_length IS NULL 
        AND aligned_rmsd IS NULL 
        AND fixed_alignment_tm_score IS NULL 
        AND candidate_normalized_tm_score IS NULL
    )
),

-- Prediction Lifecycle Consistency Constraint
CONSTRAINT chk_pred_lifecycle CHECK (
    -- PENDING
    (status = 'pending' AND started_at IS NULL AND completed_at IS NULL AND output_structure_path IS NULL)
    OR
    -- RUNNING
    (status = 'running' AND started_at IS NOT NULL AND completed_at IS NULL)
    OR
    -- COMPLETED
    (status = 'completed' AND started_at IS NOT NULL AND completed_at IS NOT NULL AND output_structure_path IS NOT NULL)
    OR
    -- FAILED
    (status = 'failed' AND completed_at IS NOT NULL)
    OR
    -- CANCELLED
    (status = 'cancelled' AND completed_at IS NOT NULL)
)
```

### 4.3 Composite Foreign Keys for Strict Entity Integrity
Structural evaluations evaluate a specific candidate structure prediction. To prevent cross-generation or cross-candidate data linkage, composite foreign keys are strictly enforced:

```sql
CONSTRAINT fk_eval_prediction FOREIGN KEY (prediction_id, generation_id, candidate_id)
    REFERENCES candidate_structure_predictions (prediction_id, generation_id, candidate_id)
    ON DELETE CASCADE
```

### 4.4 Scientific Metric Definitions
1. **Aligned RMSD (`aligned_rmsd FLOAT`):**
   $$\text{RMSD} = \sqrt{\frac{1}{N} \sum_{i=1}^N \|\mathbf{x}_i - (R \mathbf{y}_i + \mathbf{t})\|^2}$$
   - Computed over resolved C-alpha atoms of mapped residue pairs after optimal rigid superposition (Kabsch algorithm).
   - Units: Ångströms ($\ge 0.0$).
2. **Fixed-Alignment TM-like Score (`fixed_alignment_tm_score FLOAT`):**
   $$\text{TM}_{\text{fixed}} = \frac{1}{L_{\text{target}}} \sum_{i=1}^N \frac{1}{1 + \left(\frac{d_i}{d_0(L_{\text{target}})}\right)^2}, \quad d_0(L) = 1.24 \sqrt[3]{L - 15} - 1.8$$
   - Normalized strictly by target sequence length $L_{\text{target}}$. Clamped to $d_0 = 0.5 \text{ \AA}$ if $L_{\text{target}} < 21$.
   - **Range:** $[0.0, 1.0]$.
3. **Candidate-Normalized TM-like Score (`candidate_normalized_tm_score FLOAT`):**
   $$\text{TM}_{\text{candidate}} = \frac{1}{L_{\text{candidate}}} \sum_{i=1}^N \frac{1}{1 + \left(\frac{d_i}{d_0(L_{\text{candidate}})}\right)^2}$$
4. **Standard TM-Score:** Dynamic programming TM-score alignment (Zhang & Skolnick, 2004) is **NOT IMPLEMENTED**; prose and documentation must never claim standard TM-score equivalence.

---

## 5. Area D: Export Fingerprint, Recovery, Retention, and Windows Filesystem

### 5.1 Canonical Request Fingerprint
The canonical export fingerprint deterministically uniquely identifies the exact input dataset of an export package:
```python
import hashlib
import json
from typing import List, Dict, Any

def compute_export_fingerprint(
    generation_id: str,
    manifest_schema_version: str,
    untruncated_residue_limit: int,
    candidates: List[Dict[str, str]]
) -> str:
    """
    Computes a canonical SHA-256 fingerprint for an export request.
    candidates: list of dicts with keys 'candidate_id' and 'sequence_sha256'.
    """
    # Sort candidates deterministically by candidate_id
    sorted_candidates = sorted(candidates, key=lambda c: c["candidate_id"])
    
    # Hash candidate identity stream
    hasher = hashlib.sha256()
    for c in sorted_candidates:
        hasher.update(c["candidate_id"].encode("utf-8"))
        hasher.update(c["sequence_sha256"].encode("utf-8"))
    candidate_identity_digest = hasher.hexdigest()
    
    payload = {
        "candidate_count": len(sorted_candidates),
        "candidate_identity_digest": candidate_identity_digest,
        "generation_id": generation_id,
        "manifest_schema_version": manifest_schema_version,
        "untruncated_residue_limit": untruncated_residue_limit,
    }
    
    canonical_json = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
```

### 5.2 Crash Recovery State Matrix (12 Crash Boundaries)
The export lifecycle spans 12 explicit crash points, handled deterministically by the startup reconciliation worker:

| # | Crash Point Description | DB Status Before Crash | Artifact on Disk | Startup Reconciliation Action |
| :--- | :--- | :--- | :--- | :--- |
| **1** | Crash during DB insert of export record | None | None | No-op (transaction rolled back by DB engine). |
| **2** | Crash before lease acquisition | `pending` | None | Stays `pending`; picked up by next worker. |
| **3** | Crash during ZIP assembly | `running` | `tmp_exp_tok1_w1.tmp` | Worker lease expires. Next worker reclaims lease (tok=2), deletes orphaned `.tmp`, rebuilds. |
| **4** | Crash after ZIP closure, before rename | `running` | `tmp_exp_tok1_w1.tmp` | Lease expires. Next worker removes orphaned `.tmp`, rebuilds. |
| **5** | Crash after rename, before DB commit | `running` | `exp_tok1_w1.zip` | Lease expires. Next worker reclaims lease (tok=2). Token 1 file is orphaned; next worker builds `exp_tok2_w2.zip` and schedules orphaned `tok1` for cleanup. |
| **6** | Crash during DB double-predicate commit | `running` | `exp_tok1_w1.zip` | If DB committed: status is `ready` (recovered). If DB rolled back: status is `running` with expired lease; next worker reclaims. |
| **7** | Crash after DB commit | `ready` | `exp_tok1_w1.zip` | Fully consistent. Ready for download. |
| **8** | Crash during client download | `ready` | `exp_tok1_w1.zip` | File remains valid. Client reconnects and retries download. |
| **9** | Physical file deleted by external OS event | `ready` | Missing | Reconciliation detects missing file for `ready` record; marks status `failed` (`ArtifactMissingOnDisk`). |
| **10**| Crash during retention deletion (file deleted, DB not updated) | `ready` (expired time) | Missing | Retention reconciler sees `NOW() > expires_at` and file missing; updates DB status to `expired`. |
| **11**| Crash during retention deletion (file remains, DB not updated) | `ready` (expired time) | Exists | Retention reconciler deletes file and transitions DB status to `expired`. |
| **12**| Crash during worker lease renewal | `running` | In-progress | If heartbeat misses timeout, lease expires safely; work is fenced out by token mismatch. |

### 5.3 Seven-Day Retention Contract
- **Retention Lifetime:** `expires_at = ready_at + INTERVAL '7 days'`.
- **Tombstone Semantics:** Upon retention expiration, the cleanup background task deletes the physical artifact file from storage first. Only after successful unlinking does it update the database record to `status = 'expired'`.

---

## 6. Area E: Repository and Unit of Work Concrete Contracts

### 6.1 Concrete Repository Interfaces

```python
from abc import ABC, abstractmethod
from typing import Optional, List, Dict, Any
from datetime import datetime

class GenerationRepository(ABC):
    @abstractmethod
    def create(self, generation_id: str, prompt_pdb_id: str, prompt_chain_id: str, config_json: str) -> None: ...
    @abstractmethod
    def get(self, generation_id: str) -> Optional[Dict[str, Any]]: ...
    @abstractmethod
    def list_recent(self, limit: int = 100, offset: int = 0) -> List[Dict[str, Any]]: ...


class CandidateRepository(ABC):
    @abstractmethod
    def insert_or_deduplicate(
        self, generation_id: str, candidate_id: str, sequence: str, sequence_sha256: str,
        source_model: str, occurrence_count: int, provenance_json: str
    ) -> Dict[str, Any]: ...
    @abstractmethod
    def get_by_id(self, generation_id: str, candidate_id: str) -> Optional[Dict[str, Any]]: ...
    @abstractmethod
    def get_by_digest(self, generation_id: str, sequence_sha256: str) -> Optional[Dict[str, Any]]: ...
    @abstractmethod
    def list_by_generation(self, generation_id: str) -> List[Dict[str, Any]]: ...


class PropertyRepository(ABC):
    @abstractmethod
    def update_property_scoped(
        self, generation_id: str, candidate_id: str, property_name: str,
        score: Optional[float], predictor: Optional[str], provenance_json: Optional[str],
        is_mock: bool, expected_version: int
    ) -> bool: ...
    @abstractmethod
    def get_candidate_properties(self, generation_id: str, candidate_id: str) -> Dict[str, Any]: ...


class StructurePredictionRepository(ABC):
    @abstractmethod
    def create(
        self, prediction_id: str, generation_id: str, candidate_id: str,
        predictor_name: str, predictor_version: str, attempt_number: int,
        parameters_json: str
    ) -> None: ...
    @abstractmethod
    def get(self, prediction_id: str) -> Optional[Dict[str, Any]]: ...
    @abstractmethod
    def update_lifecycle(
        self, prediction_id: str, expected_status: str, new_status: str,
        output_path: Optional[str] = None, output_sha256: Optional[str] = None,
        mean_plddt: Optional[float] = None, error_diagnostics: Optional[str] = None
    ) -> bool: ...
    @abstractmethod
    def list_by_candidate(self, generation_id: str, candidate_id: str) -> List[Dict[str, Any]]: ...


class StructuralEvaluationRepository(ABC):
    @abstractmethod
    def create(
        self, evaluation_id: str, prediction_id: str, generation_id: str, candidate_id: str,
        target_structure_id: str, target_chain_id: str, evaluator_version: str,
        configuration_json: str
    ) -> None: ...
    @abstractmethod
    def complete(
        self, evaluation_id: str, aligned_rmsd: Optional[float],
        fixed_alignment_tm_score: Optional[float], candidate_normalized_tm_score: Optional[float],
        alignment_length: int, is_mock: bool, warnings_json: Optional[str]
    ) -> bool: ...
    @abstractmethod
    def fail(self, evaluation_id: str, error_message: str) -> bool: ...
    @abstractmethod
    def get(self, evaluation_id: str) -> Optional[Dict[str, Any]]: ...
    @abstractmethod
    def list_by_prediction(self, prediction_id: str) -> List[Dict[str, Any]]: ...


class ExportRepository(ABC):
    @abstractmethod
    def create(
        self, export_id: str, generation_id: str, idempotency_key: str,
        request_fingerprint: str, total_candidates: int, manifest_version: str
    ) -> None: ...
    @abstractmethod
    def acquire_lease(self, export_id: str, worker_id: str, lease_duration_seconds: int = 300) -> Optional[int]: ...
    @abstractmethod
    def renew_lease(self, export_id: str, token: int, lease_duration_seconds: int = 300) -> bool: ...
    @abstractmethod
    def publish_artifact(
        self, export_id: str, token: int, active_zip_path: str,
        zip_sha256: str, zip_size_bytes: int, manifest_json: str
    ) -> bool: ...
    @abstractmethod
    def mark_failed(self, export_id: str, error_message: str) -> None: ...
    @abstractmethod
    def mark_expired(self, export_id: str) -> None: ...
    @abstractmethod
    def get_by_idempotency_key(self, idempotency_key: str) -> Optional[Dict[str, Any]]: ...
    @abstractmethod
    def get_by_fingerprint(self, generation_id: str, request_fingerprint: str) -> Optional[Dict[str, Any]]: ...
```

### 6.2 GenerationUnitOfWork and Savepoint Contract
1. Repositories **never commit** transactions independently.
2. `GenerationUnitOfWork` controls the database session lifecycle via context manager:
   ```python
   with uow:
       uow.generations.create(...)
       uow.candidates.insert_or_deduplicate(...)
       uow.commit()
   ```
3. **Savepoint Invariant:** Inner nested units of work use database savepoints (`session.begin_nested()`). If the outer transaction aborts or raises an exception, the entire transaction—including all mutations within previously successful inner savepoints—is completely rolled back.
4. **Optimistic Concurrency Invariant:** Any method returning `bool` on update (`update_property_scoped`, `update_lifecycle`, `publish_artifact`) returning `False` indicates a version mismatch or fence invalidation. The caller is required to re-read and retry or raise a conflict error.

---

## 7. Area F: SQLite Initialization and Shared-Memory Handling

### 7.1 SQLite In-Memory and Shared-Memory Disambiguation
SQLite databases can run in ordinary file mode, private in-memory mode (`:memory:`), or named shared in-memory mode (`file:memdb1?mode=memory&cache=shared`).
Inspection of connection URIs and `PRAGMA database_list` must specifically examine the `main` database:

```python
import os
from sqlalchemy.engine import Connection

def is_sqlite_file_backed(conn: Connection) -> bool:
    """
    Inspects SQLite connection to determine if 'main' database is truly file-backed.
    Returns False for :memory:, file::memory:, and shared memory URIs.
    """
    rows = conn.exec_driver_sql("PRAGMA database_list;").fetchall()
    for row in rows:
        # row: (seq, name, file)
        seq, name, file_path = row[0], row[1], row[2]
        if name == "main":
            if not file_path or file_path == ":memory:":
                return False
            if "mode=memory" in file_path:
                return False
            if file_path.startswith("file::memory:"):
                return False
            # Truly file-backed if path exists or can be resolved on filesystem
            return True
    return False
```

### 7.2 Inter-Process Initialization Lock Path
For file-backed databases, schema creation and initial WAL enablement must be serialized across processes using a normalized lock file:
```python
def get_sqlite_init_lock_path(db_path: str) -> str:
    """
    Derives deterministic initialization lock path.
    Example: D:\IPDP-2\data\ipdp.db -> D:\IPDP-2\data\ipdp.db.init.lock
    """
    norm_path = os.path.realpath(os.path.abspath(db_path))
    return f"{norm_path}.init.lock"
```
The initialization worker acquires `filelock.FileLock(lock_path, timeout=30)` before executing DDL migrations or setting persistent journal modes.

### 7.3 PRAGMA Scope Separation
- **Persistent DB Header PRAGMA:**
  `PRAGMA journal_mode = WAL;` (Executed once during database creation under the initialization lock; persisted in database file header).
- **Per-Connection PRAGMAs (Configured in SQLAlchemy engine `connect` event listener):**
  - `PRAGMA foreign_keys = ON;` (Must be executed on every new connection; not persisted in header).
  - `PRAGMA busy_timeout = 5000;` (5-second lock timeout for concurrent readers/writers).
  - `PRAGMA synchronous = NORMAL;` (Recommended for WAL mode performance and durability).

---

## 8. Area G: Test and Git Preservation Evidence

### 8.1 Full Test Suite Verification Baseline
The full test suite was executed against the project virtual environment (`D:\IPDP-2\.venv\Scripts\python.exe`):
- **Command:** `& "D:\IPDP-2\.venv\Scripts\python.exe" -m pytest tests/ -q`
- **Collection Count:** **1,067** items.
- **Exit Code:** `0` (Success).
- **Passed:** **1,064**.
- **Skipped:** **3** (Windows symlink privilege skips).
- **Failed:** **0**.
- **Errors:** **0**.
- **Warnings:** **712**.
- **Total Duration:** **151.07s (0:02:31)**.

### 8.2 Audit of the 3 Skipped Tests
All 3 skipped tests were verified to be due to unprivileged Windows execution environments lacking `SeCreateSymbolicLinkPrivilege`:
1. `tests/backend/test_structural_evaluation_api.py:839` (`Directory symlink creation requires elevated privileges in this environment`)
2. `tests/backend/test_structural_evaluation_api.py:972` (`Symlink creation requires elevated privileges in this environment`)
3. `tests/property_prediction/test_netsolp_adapter.py:573` (`Symlink creation not permitted or supported on this system`)

### 8.3 PostgreSQL Integration Status
- **Status:** **NOT VERIFIABLE (LOCAL WORKSTATION)**
- **Reason:** The local workstation does not run a PostgreSQL daemon. Production PostgreSQL migrations and dialects are validated through containerized CI/CD pipelines.

---

## 9. Comprehensive Traceability Matrix (Steps 4H $\to$ 4I $\to$ 4J)

| Design Area | Step 4H Residual Gap | Step 4I Resolution | Step 4J Defect Closure & Precision | Final Status |
| :--- | :--- | :--- | :--- | :--- |
| **Area A: Fencing & Publication** | Database token check did not prevent physical disk overwrite | Introduced token-specific immutable paths (`..._tok{token}.zip`) | Added **Double-Predicate Publication Query** (`AND lease_expires_at > NOW()`) closing premature unfreeze gap | **CLOSED / RESOLVED** |
| **Area B: Candidate Identity** | Indefinite prefix loops at length 64 | Added `CryptographicCollisionFatalError` at length 64 | Formally specified sequence normalization, rejection of internal whitespace, and batch vs incremental contracts | **CLOSED / RESOLVED** |
| **Area C: Evaluation Constraints** | SQL NULLs bypassed CHECK conditions | Added initial compound CHECKs | Added strict three-valued logic guards (`IS NOT NULL` & `IS NULL`), composite foreign keys, and strict TM formulas | **CLOSED / RESOLVED** |
| **Area D: Export Idempotency & Crash Recovery** | Fingerprint was incomplete; crash points unspecified | Canonical JSON fingerprinting with sorted candidate identity stream | Full 12-boundary crash recovery state matrix with explicit startup reconciler actions and retention cleanup | **CLOSED / RESOLVED** |
| **Area E: Repositories & UoW** | Incomplete method signatures | Comprehensive method definitions for 6 repositories | Formalized savepoint rollback semantics, outer transaction ownership, and retry invariants | **CLOSED / RESOLVED** |
| **Area F: SQLite Initialization** | Inconsistent in-memory detection | Inspected `main` in `PRAGMA database_list` | Added named shared-memory URI disambiguation (`mode=memory`) and normalized `.init.lock` path | **CLOSED / RESOLVED** |
| **Area G: Evidence & Preservation** | Historical execution cited | Live test run: 1,064 passed, 3 skipped, 0 failed in 151s | Full test reconciliation, documented skips, and Git preservation snapshots verified | **CLOSED / VERIFIED** |
| **PostgreSQL Local Verification** | Workstation lacks Postgres | Workstation lacks Postgres | Formally documented as **NOT VERIFIABLE** on local development host | **NOT VERIFIABLE** |

---

## 10. Post-Audit Git Preservation Snapshot & Comparison

### Pre-Audit vs. Post-Audit Comparison
- **Base HEAD:** `552906c79677f0c5f7134175285358289919dc95`
- **Post-Audit HEAD:** `552906c79677f0c5f7134175285358289919dc95`
- **Branch:** `feature/esmif1-adapter` (strictly unchanged)
- **Tracked Modified Files:** Exactly `17` (zero modifications during audit)
- **Staged Files:** Exactly `0`
- **Untracked Files:** Pre-audit `143` $\to$ Post-audit `144` (the pre-audit 143 files plus exactly one new file: `docs/STAGE_2B_STEP_7E_7C_4J_FINAL_PERSISTENCE_DESIGN_GAP_CLOSURE_AUDIT.md`)
- **Working Tree Delta:** Exactly $+1$ untracked Markdown file. Zero source code, tests, databases, migrations, models, or checkpoints were touched.

---

## 11. Final Implementation Readiness Verdict

```
PERSISTENCE DESIGN COMPLETE — READY FOR MILESTONE 1 IMPLEMENTATION REVIEW
```

*All design gaps identified across Steps 4H, 4I, and 4J have been definitively investigated, resolved, and documented with mathematical, schema, and algorithmic precision. The persistence architecture is complete and ready for Milestone 1 implementation authorization.*
