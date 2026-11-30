# Stage 2B – Step 7E-7C-4C: Persistence Architecture Final Corrections and Implementation Readiness Specification

**Document Version:** `1.0.0`  
**Date:** 2026-11-15  
**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Base HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Classification:** Technical Architecture Specification & Implementation Readiness Audit  

---

## Executive Summary & System Overview

This specification delivers the final architectural resolutions and corrected relational schema for durable persistence in **IPDP-2**, reconciling:
1. `docs/STAGE_2B_STEP_7E_7C_4A_PERSISTENCE_DESIGN_SPECIFICATION.md`
2. `docs/STAGE_2B_STEP_7E_7C_4B_PERSISTENCE_FINAL_CONSISTENCY_AUDIT.md`
3. Actual application schemas (`backend/schemas/candidate.py`, `backend/schemas/property.py`, `backend/schemas/structure.py`), service orchestrators (`GenerationService`, `PropertyService`, `ColabService`, `EvaluationService`), and verified repository test baselines.

The previous audit (Step 7E-7C-4B) corrected significant high-level flaws—such as introducing a Unit of Work to prevent premature repository commits and recognizing the need for `UNIQUE(generation_id, sequence_sha256)`. However, several critical technical tensions remained unresolved:
- **Candidate ID Collision Algorithm:** The previous recommendation naively suggested lengthening prefix slices dynamically (`cand_{sha256[:16]}`), which broke insertion-order independence and did not define concurrency semantics or the theoretical handling of complete 64-character SHA-256 collisions.
- **Shared vs. Independent Concurrency Versions:** Storing a single candidate-level `version` counter caused spurious optimistic concurrency conflicts between orthogonal downstream tasks (e.g., NetSolP predicting solubility while TmProt asynchronously imported thermostability).
- **TmProt Export Lifecycle & Recovery:** Promising byte-for-byte deterministic ZIP reconstruction without formalizing compression flags, file attribute modes, and manifest ordering was scientifically fragile; semantic recovery and manifest reconciliation had to be strictly decoupled from raw byte identity.
- **Structure Prediction Lifecycle:** A naive 1:1 candidate-to-prediction table prevented retries, multi-tool evaluations (ESMFold vs. AlphaFold2 vs. ColabFold), and alternative structural alignments.

This document formally closes every architectural gap, provides concrete Python and SQL specifications, and establishes the definitive verification matrix for implementation.

---

## 1. Candidate Identity, Collision Handling, and Deduplication

### 1.1 Sequence Normalization and Full SHA-256 Digest
All sequence evaluation, hashing, and deduplication operate strictly on normalized sequences produced by `normalize_and_validate_sequence(sequence)` in `orchestration/candidate_aggregator.py`:
1. Strips all leading, trailing, and surrounding whitespace (`\r`, `\n`, `\t`, `' '`).
2. Rejects any internal whitespace or non-printable characters.
3. Converts all ASCII characters to uppercase.
4. Strictly enforces the 20 canonical IUPAC amino acids: `A, C, D, E, F, G, H, I, K, L, M, N, P, Q, R, S, T, V, W, Y`. Any non-canonical amino acids (e.g., `X, B, Z, U, O`) or chemical modification flags trigger `InvalidSequenceError`.
5. The full cryptographic digest is calculated over the UTF-8 encoded normalized string:
   $$\text{sequence\_sha256} = \text{hashlib.sha256}(\text{normalized\_sequence.encode("utf-8")}).\text{hexdigest}()$$
   This yields a 64-character lowercase hexadecimal string stored in `candidates.sequence_sha256 VARCHAR(64) NOT NULL`.

### 1.2 Deterministic Candidate ID Generation and Collision Resolution
The application contract historically identifies candidates via `cand_{sha256[:12]}` (a 12-character hex prefix with $16^{12} = 2^{48} \approx 2.81 \times 10^{14}$ states). Under the Birthday Paradox, a 50% probability of a collision within a generation occurs at approximately:
$$N \approx \sqrt{2 \times 2^{48} \times \ln(2)} \approx 1.97 \times 10^7 \text{ sequences}$$
While vast, multi-model generation runs can sample tens of thousands of sequences, making prefix collisions non-zero over pipeline lifetimes.

#### Mathematical Impossibility Clarification
Cryptographic hash functions (such as SHA-256) map an infinite message space $\{0, 1\}^*$ onto a finite digest space $\{0, 1\}^{256}$. By the Pigeonhole Principle, collisions mathematically *must* exist. However, finding a collision in full SHA-256 requires on average $2^{128}$ evaluations—an operation computationally infeasible under modern classical physics. Truncated prefixes ($k = 12$ hex chars / 48 bits, $k = 16$ hex chars / 64 bits), however, have practical collision boundaries.

#### Deterministic Insertion-Order-Independent ID Algorithm
To guarantee that candidate IDs are strictly **insertion-order-independent**, **deterministic**, and **reproducible across independent worker processes**, candidate IDs must *not* depend on the sequence in which candidates are inserted into the database.

The candidate ID algorithm is formalized as follows:
```python
def derive_deterministic_candidate_id(
    normalized_sequence: str,
    generation_sequences: Optional[Set[str]] = None,
    existing_db_candidates: Optional[Dict[str, str]] = None,
) -> str:
    """
    Derives an insertion-order-independent candidate ID.
    
    Rule 1: Standard ID is always cand_{sha256[:12]}.
    Rule 2: If another distinct sequence within the same generation shares the 12-hex prefix,
            both sequences expand deterministically to the minimal uniform prefix (16, 20, ..., 64 hex chars)
            that distinguishes all distinct sequences in that generation.
    Rule 3: In the astronomically remote event of a full 64-character SHA-256 collision
            between two non-identical sequences, raise CryptographicCollisionFatalError.
    """
    seq_hash = hashlib.sha256(normalized_sequence.encode("utf-8")).hexdigest()
    
    # Fast path: Default 12-character prefix
    base_id = f"cand_{seq_hash[:12]}"
    
    # If no peer sequence set is provided, return base_id (standard ordinary path)
    if not generation_sequences and not existing_db_candidates:
        return base_id

    # Collect all distinct full hashes in this generation
    all_hashes = {
        hashlib.sha256(s.encode("utf-8")).hexdigest()
        for s in (generation_sequences or set())
    }
    if existing_db_candidates:
        all_hashes.update(existing_db_candidates.keys())

    # Check for 12-char prefix collisions with different full hashes
    prefix_len = 12
    matching_hashes = {h for h in all_hashes if h[:prefix_len] == seq_hash[:prefix_len]}
    
    if len(matching_hashes) <= 1:
        return base_id

    # Deterministic expansion loop
    while len(matching_hashes) > 1 and prefix_len < 64:
        prefix_len += 4
        matching_hashes = {h for h in all_hashes if h[:prefix_len] == seq_hash[:prefix_len]}

    if len(matching_hashes) > 1 and prefix_len == 64:
        # Full 64-char collision detected: inspect normalized sequence content
        raise CryptographicCollisionFatalError(
            f"FATAL: Full 64-character SHA-256 collision detected between distinct sequences: "
            f"Hash={seq_hash}. Processing halted for scientific integrity."
        )

    return f"cand_{seq_hash[:prefix_len]}"
```

### 1.3 Database Constraints and Concurrent Insertion Semantics
The relational schema enforces:
1. `PRIMARY KEY (generation_id, candidate_id)`
2. `UNIQUE (generation_id, sequence_sha256)`

#### Why Composite Primary Key Alone is Insufficient
The composite primary key `(generation_id, candidate_id)` only enforces that no two rows share the same `candidate_id` string. If two distinct sequences happen to generate the same 12-hex prefix and the prefix expansion logic was bypassed or uncoordinated across workers, an insert collision would occur. Conversely, if an insertion bug produced differing `candidate_id` strings for identical sequences, the primary key would permit duplicate sequence rows. The explicit `UNIQUE(generation_id, sequence_sha256)` constraint enforces biological and cryptographic sequence uniqueness at the storage engine level.

#### Concurrent Insertion Handling
When concurrent workers attempt to insert candidates for the same `generation_id`:
1. If two workers insert identical sequences, the second worker catches a database unique constraint violation on `UNIQUE(generation_id, sequence_sha256)`.
2. The second worker catches `IntegrityError`, initiates a savepoint rollback, re-queries the existing candidate row, verifies identical sequence text, and merges provenance (incrementing `occurrence_count` and appending `generation_provenance` records).
3. If two workers insert distinct sequences that collide on `cand_{sha256[:12]}`, the second worker catches a collision on `PRIMARY KEY (generation_id, candidate_id)`. The second worker catches `IntegrityError`, re-reads all candidate hashes for that generation, computes the expanded deterministic prefix length, updates the conflicting candidate ID, and inserts the new candidate with the expanded prefix.

### 1.4 Multi-Generator Deduplication and Complete Provenance Preservation
When the same sequence is generated multiple times—whether by different models (ProteinSolver, ProteinMPNN, ESM-IF1) or across repeated sampling runs of the same model:
- **Deduplication:** A single row in `candidates` represents the unique sequence.
- **Duplicate Flag:** `duplicate_status` is set to `TRUE` if `occurrence_count > 1`.
- **Occurrence Count:** `occurrence_count` tracks the exact number of times this sequence was sampled.
- **Source Models:** `source_models` (`JSON` array) contains the set of all unique models that sampled it: `["proteinsolver", "proteinmpnn"]`.
- **Generation Types:** `generation_types` (`JSON` array) retains `["ordinary"]` or `["ordinary", "dgif_guided"]`.
- **Complete Provenance:** `generation_provenance` (`JSON` array) appends every individual `ModelProvenanceRecord` without truncation, preserving each model's native score, sampling temperature, random seed, and UTC timestamp.
- **Model Scores:** `model_scores` (`JSON` object) maps each generating model to its raw scalar score.

---

## 2. Unit of Work and Repository Contracts

### 2.1 Architectural Inversion: Repositories Never Self-Commit
In the initial naive prototype, repository methods committed transactions directly (`session.commit()`). This anti-pattern prevents:
- Atomic batch operations (e.g., inserting 100 candidates and their provenance records in a single atomic transaction).
- Atomic TmProt ZIP batch imports (updating 50 candidate thermostability scores; if candidate #49 fails validation, candidates #1 through #48 must roll back).
- Safe test rollbacks using transactional fixtures.

**Definitive Architectural Rule:**  
*Repositories NEVER call `session.commit()` or `session.rollback()`. Repositories strictly manage query construction, entity mapping, and persistence staging within an active ambient session provided by the Unit of Work.*

### 2.2 Transaction Ownership and GenerationUnitOfWork Protocol
Transaction lifecycles are governed exclusively by `GenerationUnitOfWork`.

```mermaid
sequenceDiagram
    autonumber
    actor Caller as Service Layer (Property/Generation)
    participant UoW as GenerationUnitOfWork
    participant Session as SQLAlchemy Session / MemoryState
    participant Repo as GenerationRepository

    Caller->>UoW: with uow:
    activate UoW
    UoW->>Session: begin_nested() / start_transaction()
    Caller->>Repo: get_generation_by_id(gen_id)
    Repo->>Session: execute(SELECT ...)
    Session-->>Repo: Row data
    Repo-->>Caller: GenerationRecord
    Caller->>Repo: update_solubility_atomic(...)
    Repo->>Session: execute(UPDATE ... SET solubility_score=...)
    Caller->>UoW: commit()
    UoW->>Session: commit()
    deactivate UoW
    Note over Caller,UoW: If exception occurs, __exit__ triggers rollback()
```

### 2.3 Context Manager Exit and Rollback Rules
1. **Explicit Commit Required:** If execution exits the `with uow:` block without an explicit `uow.commit()`, `uow.__exit__()` **must automatically execute `rollback()`**. Uncommitted staged changes are discarded.
2. **Exception Handling:** If an uncaught exception occurs within the `with uow:` block, `rollback()` is triggered immediately, and the exception re-propagates cleanly.
3. **Savepoint / Nested Transaction Policy:** `GenerationUnitOfWork` supports savepoints (`uow.savepoint()`) using SQLAlchemy's `session.begin_nested()`. This enables partial failure handling (e.g., recovering from an individual candidate unique-constraint collision without aborting the parent generation transaction).
4. **In-Memory Snapshot/Rollback Semantics:** For zero-IO unit tests, `InMemoryGenerationUnitOfWork` implements copy-on-write state snapshots. Upon entering `with uow:`, it takes a deep-copy snapshot of stored dictionaries. If `rollback()` is invoked or an exception is raised, the in-memory state is restored to the snapshot.

### 2.4 Complete Abstract Repository Interfaces

```python
from abc import ABC, abstractmethod
from typing import List, Optional, Dict, Any, Tuple
from datetime import datetime
from backend.schemas.candidate import CandidateRecord
from backend.schemas.generation import BaselineGenerationResponse
from backend.schemas.property import PropertyScoreResult

class GenerationRepository(ABC):
    """Abstract repository governing Generation and Candidate persistence."""

    # Generation Operations
    @abstractmethod
    def create_generation(self, generation: BaselineGenerationResponse) -> None:
        """Stage a complete new generation with all aggregated candidates."""
        pass

    @abstractmethod
    def get_generation_by_id(self, generation_id: str) -> Optional[BaselineGenerationResponse]:
        """Retrieve full generation including all child candidates and property records."""
        pass

    @abstractmethod
    def exists_generation(self, generation_id: str) -> bool:
        """Check whether a generation exists without loading candidate trees."""
        pass

    @abstractmethod
    def list_generation_ids(self, limit: int = 100, offset: int = 0) -> List[str]:
        """List generation IDs ordered by creation timestamp descending."""
        pass

    # Candidate Operations
    @abstractmethod
    def get_candidate(self, generation_id: str, candidate_id: str) -> Optional[CandidateRecord]:
        """Retrieve an individual candidate record."""
        pass

    @abstractmethod
    def get_candidate_by_hash(self, generation_id: str, sequence_sha256: str) -> Optional[CandidateRecord]:
        """Retrieve candidate by exact 64-character sequence hash."""
        pass

    @abstractmethod
    def list_candidates(self, generation_id: str) -> List[CandidateRecord]:
        """List all candidates belonging to a generation in deterministic order."""
        pass

    @abstractmethod
    def add_candidate(self, generation_id: str, candidate: CandidateRecord) -> None:
        """Stage an individual candidate insertion."""
        pass

    @abstractmethod
    def update_candidate_provenance(
        self,
        generation_id: str,
        candidate_id: str,
        occurrence_count: int,
        duplicate_status: bool,
        source_models: List[str],
        generation_provenance: List[Dict[str, Any]],
        model_scores: Dict[str, Optional[float]],
    ) -> None:
        """Update multi-model provenance and occurrence counts upon deduplication."""
        pass

    # Scoped Property Operations
    @abstractmethod
    def update_solubility_atomic(
        self,
        generation_id: str,
        candidate_id: str,
        solubility_score: Optional[float],
        solubility_predictor: Optional[str],
        solubility_provenance: Optional[Dict[str, Any]],
        is_mock: bool,
        expected_version: int,
    ) -> bool:
        """
        Atomically update solubility columns and increment solubility_version.
        Returns True if updated; False if expected_version mismatched (concurrency conflict).
        """
        pass

    @abstractmethod
    def update_thermostability_atomic(
        self,
        generation_id: str,
        candidate_id: str,
        thermostability_score: Optional[float],
        thermostability_predictor: Optional[str],
        thermostability_provenance: Optional[Dict[str, Any]],
        is_mock: bool,
        expected_version: int,
    ) -> bool:
        """
        Atomically update thermostability columns and increment thermostability_version.
        Returns True if updated; False if expected_version mismatched (concurrency conflict).
        """
        pass

    # Structural Prediction & Evaluation Operations
    @abstractmethod
    def create_structure_prediction_attempt(
        self,
        prediction_id: str,
        generation_id: str,
        candidate_id: str,
        predictor_name: str,
        predictor_version: str,
        status: str,
        attempt_number: int,
        parameters: Dict[str, Any],
    ) -> None:
        """Stage structure prediction execution attempt."""
        pass

    @abstractmethod
    def complete_structure_prediction_attempt(
        self,
        prediction_id: str,
        status: str,
        output_structure_path: Optional[str],
        mean_plddt: Optional[float],
        is_mock: bool,
        errors: List[str],
        warnings: List[str],
    ) -> None:
        """Record structure prediction attempt completion."""
        pass

    @abstractmethod
    def list_structure_predictions(self, generation_id: str, candidate_id: str) -> List[Dict[str, Any]]:
        """List all prediction attempts for a candidate."""
        pass

    @abstractmethod
    def create_structural_evaluation(
        self,
        evaluation_id: str,
        prediction_id: str,
        generation_id: str,
        candidate_id: str,
        target_structure_id: str,
        evaluator_version: str,
        aligned_rmsd: Optional[float],
        tm_score: Optional[float],
        mean_plddt: Optional[float],
        alignment_length: Optional[int],
        is_mock: bool,
        warnings: List[str],
    ) -> None:
        """Record structural comparison metrics against target backbone."""
        pass

    # TmProt Export Operations
    @abstractmethod
    def create_tmprot_export(
        self,
        export_id: str,
        generation_id: str,
        idempotency_key: Optional[str],
        manifest_version: str,
        total_candidates: int,
        zip_path: str,
        status: str,
    ) -> None:
        """Stage TmProt export batch job record in 'pending' state."""
        pass

    @abstractmethod
    def complete_tmprot_export(
        self,
        export_id: str,
        zip_sha256: str,
        zip_size_bytes: int,
        manifest_json: str,
    ) -> None:
        """Mark export job as 'ready' with cryptographic checksum and size."""
        pass

    @abstractmethod
    def fail_tmprot_export(self, export_id: str, error_message: str) -> None:
        """Mark export job as 'failed' with error diagnostics."""
        pass

    @abstractmethod
    def get_tmprot_export_by_id(self, export_id: str) -> Optional[Dict[str, Any]]:
        """Lookup specific export by export_id."""
        pass

    @abstractmethod
    def get_latest_tmprot_export_for_generation(self, generation_id: str) -> Optional[Dict[str, Any]]:
        """Lookup most recent active/ready export for a generation."""
        pass

    @abstractmethod
    def get_tmprot_export_by_idempotency_key(self, idempotency_key: str) -> Optional[Dict[str, Any]]:
        """Lookup existing export by client request idempotency key."""
        pass


class GenerationUnitOfWork(ABC):
    """Abstract Unit of Work governing transactional lifecycle."""
    repository: GenerationRepository

    @abstractmethod
    def __enter__(self) -> "GenerationUnitOfWork":
        pass

    @abstractmethod
    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        pass

    @abstractmethod
    def commit(self) -> None:
        """Explicitly commit staged repository mutations."""
        pass

    @abstractmethod
    def rollback(self) -> None:
        """Explicitly roll back staged mutations."""
        pass

    @abstractmethod
    def savepoint(self):
        """Create a nested transaction savepoint."""
        pass
```

---

## 3. Independent Concurrency Versions and Mutation Semantics

### 3.1 The Shared-Version Hazard
In Step 7E-7C-4A, a single `version: int` column was proposed on `candidates`. This introduced a false-sharing bottleneck:
- Worker A evaluates solubility with NetSolP and executes an optimistic check: `UPDATE candidates SET version = version + 1 WHERE candidate_id = 'cand_1' AND version = 1`.
- Concurrently, Worker B imports TmProt batch results from Colab and executes: `UPDATE candidates SET version = version + 1 WHERE candidate_id = 'cand_1' AND version = 1`.
- If Worker B finishes slightly after Worker A, Worker B encounters `version = 2`, triggering an optimistic locking conflict and failing the entire batch import, even though NetSolP and TmProt write to completely disjoint columns.

### 3.2 Property-Specific Version Architecture
To ensure complete orthogonality, `candidate_property_predictions` maintains independent version counters:
- `solubility_version INTEGER NOT NULL DEFAULT 1`
- `thermostability_version INTEGER NOT NULL DEFAULT 1`
- `candidate_structure_predictions` maintains `prediction_version INTEGER NOT NULL DEFAULT 1`

```mermaid
flowchart TD
    subgraph Candidate Row
        C[Candidate: cand_a1b2c3d4e5f6]
    end

    subgraph Independent Concurrency Domains
        direction TB
        subgraph NetSolP Worker
            N1[Read solubility_version = 1] --> N2[Compute NetSolP]
            N2 --> N3["UPDATE ... SET solubility_score = 0.82, solubility_version = 2 WHERE solubility_version = 1"]
        end

        subgraph TmProt Worker
            T1[Read thermostability_version = 1] --> T2[Import TmProt]
            T2 --> T3["UPDATE ... SET thermostability_score = 68.5, thermostability_version = 2 WHERE thermostability_version = 1"]
        end
    end

    C --> N1
    C --> T1
    N3 --> S1[Solubility Update Succeeded]
    T3 --> S2[Thermostability Update Succeeded]
```

### 3.3 Atomic Scoped SQL Operations
Updates use targeted column-level SQL statements rather than generic ORM object flushes (`session.merge()`):

```sql
-- Scoped Solubility Mutation
UPDATE candidate_property_predictions
SET solubility_score = :solubility_score,
    solubility_predictor = :solubility_predictor,
    solubility_provenance = :solubility_provenance,
    solubility_is_mock = :solubility_is_mock,
    solubility_version = solubility_version + 1,
    updated_at = :updated_at
WHERE generation_id = :generation_id
  AND candidate_id = :candidate_id
  AND solubility_version = :expected_solubility_version;

-- Scoped Thermostability Mutation
UPDATE candidate_property_predictions
SET thermostability_score = :thermostability_score,
    thermostability_predictor = :thermostability_predictor,
    thermostability_provenance = :thermostability_provenance,
    thermostability_is_mock = :thermostability_is_mock,
    thermostability_version = thermostability_version + 1,
    updated_at = :updated_at
WHERE generation_id = :generation_id
  AND candidate_id = :candidate_id
  AND thermostability_version = :expected_thermostability_version;
```

### 3.4 Competing Same-Property Updates and Retry Protocol
When two workers attempt to update the *same* property simultaneously (e.g., duplicate manual TmProt imports or redundant NetSolP calls):
1. **Conflict Detection:** The statement updates zero rows (`rowcount == 0`), indicating that `solubility_version` was modified by another transaction.
2. **Retry Protocol:** The service catches the version conflict and executes up to **3 exponential backoff retries** (initial backoff: 50ms, jitter: $\pm 20\%$).
3. **Re-Read and Semantic Evaluation:** Upon retry, the worker re-reads the row. If the newly written value is mathematically equivalent (identical score and provenance), the update is treated as an idempotent success without further writes. If values differ, the worker decides whether to overwrite based on timestamp precedence or return HTTP 409 Conflict.

---

## 4. TmProt Export Lifecycle, States, and Safe Recovery

### 4.1 Export Identification and Column Sizing
Exports are tracked with independent primary keys in `tmprot_exports`:
- `export_id VARCHAR(36) PRIMARY KEY`: Standard format `exp_{uuid4().hex[:12]}` or standard UUID. Column size accommodates full UUID-4 (36 chars).
- `generation_id VARCHAR(64) NOT NULL REFERENCES generations(generation_id) ON DELETE CASCADE`.
- Multiple exports per generation are fully supported (e.g., initial batch, supplementary export, parameter-altered export).

### 4.2 Lifecycle State Transitions
The lifecycle transitions through explicit deterministic states:
$$\text{pending} \xrightarrow{\text{ZIP written \& verified}} \text{ready} \xrightarrow{\text{retention window expires}} \text{expired}$$
$$\text{pending} \xrightarrow{\text{unhandled error / corruption}} \text{failed}$$

```mermaid
stateDiagram-v2
    [*] --> pending: POST /api/properties/thermostability/export
    pending --> ready: Write tmp ZIP -> Checksum -> Rename -> complete_tmprot_export()
    pending --> failed: Exception / Validation Failure / crash before write
    ready --> expired: Expiration Cron / Age > 7 days
    ready --> ready: Repeated download / Valid Idempotency Key
    expired --> ready: Deterministic Semantic Re-export
    failed --> [*]
```

### 4.3 Atomic File Publication and Crash Safety
To prevent clients or workers from reading half-written ZIP files:
1. The exporter writes to a temporary staging path on the same physical filesystem:
   $$\text{exports/}\{generation\_id\}/\text{tmp\_}\{export\_id\}\text{.tmp}$$
2. The complete ZIP checksum and byte size are computed directly while writing or immediately after closing:
   - `zip_sha256 VARCHAR(64) NOT NULL`
   - `zip_size_bytes BIGINT NOT NULL`
3. The temporary file is atomically renamed to the final destination path using POSIX / Windows atomic replace (`os.replace`):
   $$\text{exports/}\{generation\_id\}/\{export\_id\}\text{.zip}$$
4. Only after successful atomic rename does `GenerationUnitOfWork` update `tmprot_exports.status = 'ready'`.
5. **Crash Safety:** If the process crashes after Step 3 but before Step 4:
   Upon startup, the orphan reconciliation daemon inspects all rows in `status = 'pending'`. If `{export_id}.zip` exists on disk and its SHA-256 matches the candidate manifest content, the status is healed to `ready`. If incomplete or missing, the orphaned `.tmp` file is purged and the database row marked `failed`.

### 4.4 Decoupling Semantic Recovery from Byte-For-Byte Identity
**Scientific and Engineering Clarification:**  
Standard ZIP files record local header modification times, platform-specific attribute flags, and zlib/deflate compression dictionaries. While `TmProtBatchExporter` pins timestamps to `(2026, 1, 1, 0, 0, 0)` and sorts manifest entries, third-party zlib library builds across Windows and Linux can exhibit subtle deflation variation.
- **Rule:** *IPDP-2 does NOT promise byte-for-byte binary reconstruction of missing ZIP files.*
- **Safe Semantic Recovery:** If an artifact ZIP is lost on disk, the export endpoint or recovery task executes a **Semantic Re-export**:
  1. It reads the immutable candidates and full 64-char hashes for that generation from the database.
  2. It generates a new valid export ZIP with a new `export_id` and records its fresh cryptographic `zip_sha256`.
  3. The manifest content (sequences, IDs, hashes) is guaranteed to be 100% semantically identical to the original export.

---

## 5. Structure Prediction and Structural Evaluation Lifecycles

### 5.1 One-to-Many Prediction Schema (`candidate_structure_predictions`)
Previous drafts restricted structure prediction to a 1:1 candidate relationship, preventing retries and multi-tool benchmarking. The corrected relational schema normalizes prediction attempts into `candidate_structure_predictions`:
- `prediction_id VARCHAR(36) PRIMARY KEY`: Unique execution job ID (`pred_{uuid4().hex[:12]}`).
- `(generation_id, candidate_id)`: Composite Foreign Key referencing `candidates(generation_id, candidate_id)`.
- `predictor_name VARCHAR(64) NOT NULL`: Name of prediction tool (e.g., `esmfold_v1`, `alphafold2`, `colabfold`).
- `predictor_version VARCHAR(32) NOT NULL`: Implementation or adapter revision.
- `attempt_number INTEGER NOT NULL DEFAULT 1`: Monotonically increasing attempt counter per candidate/tool.
- `status VARCHAR(32) NOT NULL`: `pending`, `running`, `completed`, `failed`, `cancelled`.
- `output_structure_path VARCHAR(512)`: Canonical path to output PDB/mmCIF (`structures/{generation_id}/{candidate_id}_{prediction_id}.pdb`).
- `output_structure_sha256 VARCHAR(64)`: Cryptographic hash of the output structure file.
- `mean_plddt FLOAT`: Global mean predicted confidence (0.0 to 100.0).
- `is_mock BOOLEAN NOT NULL DEFAULT FALSE`: Quarantine flag.
- `prediction_parameters JSON`: Parameters used during inference.
- `error_diagnostics JSON`: Array of sanitized error strings if failed.

### 5.2 Decoupled Structural Metrics (`candidate_structural_metrics`)
Structural metrics evaluate the compatibility of a specific 3D prediction against the target backbone:
- `evaluation_id VARCHAR(36) PRIMARY KEY`: Unique evaluation record ID (`eval_{uuid4().hex[:12]}`).
- `prediction_id VARCHAR(36) NOT NULL REFERENCES candidate_structure_predictions(prediction_id) ON DELETE CASCADE`.
- `(generation_id, candidate_id)`: Composite Foreign Key referencing `candidates(generation_id, candidate_id)`.
- `target_structure_id VARCHAR(64) NOT NULL`: Target backbone identifier.
- `target_chain_id VARCHAR(16) NOT NULL`: Evaluated chain ID in target.
- `evaluator_version VARCHAR(32) NOT NULL`: Biotite/Kabsch evaluation component version.
- `aligned_rmsd FLOAT`: C-alpha Root Mean Square Deviation in Ångströms after optimal Kabsch rigid-body superposition.
- `fixed_alignment_tm_score FLOAT`: The project's custom fixed-alignment TM-like score normalized by target sequence length.
- `candidate_normalized_tm_score FLOAT`: Supplementary TM-like score normalized by candidate sequence length.
- `alignment_length INTEGER NOT NULL`: Count of evaluated aligned residue pairs.
- `is_mock BOOLEAN NOT NULL DEFAULT FALSE`: Propagated mock flag.

#### Scientific Clarification: Fixed-Alignment TM-like Score vs. Standard TM-Score
Standard TM-score (Zhang & Skolnick, 2004) uses dynamic programming to iteratively search for optimal residue correspondences that maximize TM-score independent of sequence alignment. IPDP-2's structural evaluation module strictly computes a **Fixed-Alignment TM-like Score** where residue pairs are strictly locked by the global sequence alignment. This difference is preserved explicitly in schema field naming (`fixed_alignment_tm_score`) and diagnostic metadata.

---

## 6. Complete Corrected Relational Schema (DDL)

```sql
-- ============================================================================
-- 1. GENERATIONS TABLE
-- ============================================================================
CREATE TABLE generations (
    generation_id VARCHAR(64) PRIMARY KEY,
    structure_id VARCHAR(64) NOT NULL,
    target_chain_id VARCHAR(16),
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    total_candidates INTEGER NOT NULL DEFAULT 0,
    valid_candidates INTEGER NOT NULL DEFAULT 0,
    invalid_candidates INTEGER NOT NULL DEFAULT 0,
    selected_models JSON NOT NULL,
    model_execution_statuses JSON NOT NULL,
    rejection_summary JSON NOT NULL DEFAULT '{}'
);

CREATE INDEX idx_generations_structure_id ON generations(structure_id);
CREATE INDEX idx_generations_created_at ON generations(created_at DESC);

-- ============================================================================
-- 2. CANDIDATES TABLE
-- ============================================================================
CREATE TABLE candidates (
    generation_id VARCHAR(64) NOT NULL,
    candidate_id VARCHAR(64) NOT NULL,
    sequence TEXT NOT NULL,
    sequence_length INTEGER NOT NULL,
    sequence_sha256 VARCHAR(64) NOT NULL,
    duplicate_status BOOLEAN NOT NULL DEFAULT FALSE,
    occurrence_count INTEGER NOT NULL DEFAULT 1,
    source_models JSON NOT NULL,
    generation_types JSON NOT NULL,
    generation_provenance JSON NOT NULL,
    model_scores JSON NOT NULL DEFAULT '{}',
    validation_status VARCHAR(32) NOT NULL DEFAULT 'valid',
    validation_error TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (generation_id, candidate_id),
    CONSTRAINT uq_generation_sequence_sha256 UNIQUE (generation_id, sequence_sha256),
    CONSTRAINT fk_candidate_generation FOREIGN KEY (generation_id) 
        REFERENCES generations(generation_id) ON DELETE CASCADE
);

CREATE INDEX idx_candidates_seq_sha256 ON candidates(sequence_sha256);
CREATE INDEX idx_candidates_dup_status ON candidates(generation_id, duplicate_status);

-- ============================================================================
-- 3. CANDIDATE_PROPERTY_PREDICTIONS TABLE (1:1 with Candidates)
-- ============================================================================
CREATE TABLE candidate_property_predictions (
    generation_id VARCHAR(64) NOT NULL,
    candidate_id VARCHAR(64) NOT NULL,
    
    -- Solubility Domain (NetSolP)
    solubility_score FLOAT,
    solubility_predictor VARCHAR(64),
    solubility_provenance JSON,
    solubility_is_mock BOOLEAN NOT NULL DEFAULT FALSE,
    solubility_version INTEGER NOT NULL DEFAULT 1,
    
    -- Thermostability Domain (TmProt)
    thermostability_score FLOAT,
    thermostability_predictor VARCHAR(64),
    thermostability_provenance JSON,
    thermostability_is_mock BOOLEAN NOT NULL DEFAULT FALSE,
    thermostability_version INTEGER NOT NULL DEFAULT 1,
    
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    PRIMARY KEY (generation_id, candidate_id),
    CONSTRAINT fk_props_candidate FOREIGN KEY (generation_id, candidate_id)
        REFERENCES candidates(generation_id, candidate_id) ON DELETE CASCADE
);

-- ============================================================================
-- 4. CANDIDATE_STRUCTURE_PREDICTIONS TABLE (1:N with Candidates)
-- ============================================================================
CREATE TABLE candidate_structure_predictions (
    prediction_id VARCHAR(36) PRIMARY KEY,
    generation_id VARCHAR(64) NOT NULL,
    candidate_id VARCHAR(64) NOT NULL,
    predictor_name VARCHAR(64) NOT NULL,
    predictor_version VARCHAR(32) NOT NULL,
    attempt_number INTEGER NOT NULL DEFAULT 1,
    status VARCHAR(32) NOT NULL DEFAULT 'pending',
    output_structure_path VARCHAR(512),
    output_structure_sha256 VARCHAR(64),
    mean_plddt FLOAT,
    is_mock BOOLEAN NOT NULL DEFAULT FALSE,
    prediction_parameters JSON NOT NULL DEFAULT '{}',
    error_diagnostics JSON NOT NULL DEFAULT '[]',
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    CONSTRAINT fk_struct_pred_candidate FOREIGN KEY (generation_id, candidate_id)
        REFERENCES candidates(generation_id, candidate_id) ON DELETE CASCADE,
    CONSTRAINT uq_candidate_predictor_attempt UNIQUE (generation_id, candidate_id, predictor_name, attempt_number)
);

CREATE INDEX idx_struct_pred_candidate ON candidate_structure_predictions(generation_id, candidate_id);
CREATE INDEX idx_struct_pred_status ON candidate_structure_predictions(status);

-- ============================================================================
-- 5. CANDIDATE_STRUCTURAL_METRICS TABLE (1:1 with Structure Prediction)
-- ============================================================================
CREATE TABLE candidate_structural_metrics (
    evaluation_id VARCHAR(36) PRIMARY KEY,
    prediction_id VARCHAR(36) NOT NULL UNIQUE,
    generation_id VARCHAR(64) NOT NULL,
    candidate_id VARCHAR(64) NOT NULL,
    target_structure_id VARCHAR(64) NOT NULL,
    target_chain_id VARCHAR(16) NOT NULL,
    evaluator_version VARCHAR(32) NOT NULL,
    aligned_rmsd FLOAT,
    fixed_alignment_tm_score FLOAT,
    candidate_normalized_tm_score FLOAT,
    alignment_length INTEGER NOT NULL,
    is_mock BOOLEAN NOT NULL DEFAULT FALSE,
    evaluation_warnings JSON NOT NULL DEFAULT '[]',
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    CONSTRAINT fk_metrics_prediction FOREIGN KEY (prediction_id)
        REFERENCES candidate_structure_predictions(prediction_id) ON DELETE CASCADE,
    CONSTRAINT fk_metrics_candidate FOREIGN KEY (generation_id, candidate_id)
        REFERENCES candidates(generation_id, candidate_id) ON DELETE CASCADE
);

-- ============================================================================
-- 6. TMPROT_EXPORTS TABLE (1:N with Generations)
-- ============================================================================
CREATE TABLE tmprot_exports (
    export_id VARCHAR(36) PRIMARY KEY,
    generation_id VARCHAR(64) NOT NULL,
    idempotency_key VARCHAR(128) UNIQUE,
    manifest_version VARCHAR(32) NOT NULL DEFAULT '1.0.0',
    total_candidates INTEGER NOT NULL,
    zip_path VARCHAR(512) NOT NULL,
    zip_sha256 VARCHAR(64),
    zip_size_bytes BIGINT,
    status VARCHAR(32) NOT NULL DEFAULT 'pending',
    manifest_json TEXT,
    error_message TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    expires_at TIMESTAMP WITH TIME ZONE,
    CONSTRAINT fk_export_generation FOREIGN KEY (generation_id)
        REFERENCES generations(generation_id) ON DELETE CASCADE
);

CREATE INDEX idx_tmprot_exports_gen_id ON tmprot_exports(generation_id);
CREATE INDEX idx_tmprot_exports_status ON tmprot_exports(status);
```

---

## 7. Database Integrity, Engine Lifecycle, and Concurrency Boundaries

### 7.1 SQLite File-Backed WAL Configuration
SQLite is the primary database engine for local development, CI test runners, and single-host deployments. SQLite defaults to `PRAGMA foreign_keys = OFF` and `PRAGMA journal_mode = DELETE`.

#### Mandatory SQLAlchemy Connection Event Listener
Every connection opened by the SQLAlchemy engine must execute mandatory pragmas:
```python
from sqlalchemy import event
from sqlalchemy.engine import Engine

@event.listens_for(Engine, "connect")
def configure_sqlite_pragmas(dbapi_connection, connection_record):
    """Ensure SQLite enforces foreign keys and optimal concurrency on all connections."""
    cursor = dbapi_connection.cursor()
    # 1. Enforce referential integrity
    cursor.execute("PRAGMA foreign_keys = ON;")
    
    # 2. Check if this is a file-backed database (do NOT apply WAL to in-memory)
    cursor.execute("PRAGMA database_list;")
    databases = cursor.fetchall()
    is_memory = any(db[2] == "" or db[2] == ":memory:" for db in databases)
    
    if not is_memory:
        cursor.execute("PRAGMA journal_mode = WAL;")
        cursor.execute("PRAGMA synchronous = NORMAL;")
        cursor.execute("PRAGMA busy_timeout = 5000;")  # 5-second busy wait
    else:
        cursor.execute("PRAGMA busy_timeout = 1000;")
    cursor.close()
```

### 7.2 SQLite Write Concurrency Realities (WAL Limits)
**Scientific and System Clarification:**  
- WAL mode (`Write-Ahead Logging`) allows **multiple concurrent readers** without blocking the writer, and allows **one writer** without blocking readers.
- WAL mode **DOES NOT permit multiple concurrent writers**. SQLite strictly enforces a single-writer lock per database file.
- When multiple backend worker processes attempt to write concurrently (e.g. concurrent property imports), subsequent writers encounter `sqlite3.OperationalError: database is locked` if the transaction lock is held longer than `busy_timeout = 5000ms`.
- **System Policy:** Long-running computations (e.g., NetSolP inference or Colab ZIP processing) MUST run out-of-transaction. Transactions are held strictly for the microseconds required to execute the SQL `UPDATE` or `INSERT` batch.

### 7.3 PostgreSQL Strategy for Multi-Worker Production
For multi-worker containerized or multi-host deployments, the persistence layer resolves `DATABASE_URL`:
- Production default: `postgresql+psycopg://user:password@host:5432/ipdp`
- SQLAlchemy Connection Pooling: `QueuePool` with `pool_size = 10`, `max_overflow = 20`, `pool_pre_ping = True`.
- Native row-level locking (`SELECT ... FOR UPDATE`) and true concurrent multi-writer throughput.

### 7.4 Alembic Migration Strategy
To ensure controlled schema evolution without destructive data drops:
1. Alembic environment initialized under `backend/db/migrations/`.
2. Initial revision `0001_initial_persistence_schema.py` defines the 6 baseline tables.
3. FastAPI startup lifecycle calls `alembic.command.upgrade(config, "head")` safely on application launch.

---

## 8. Dependency Compatibility and Verified Environment Audit

A strict inspection of the active execution environment was conducted.

### 8.1 Runtime Environment Findings
- **Python Version:** `3.13.14` (Windows x64).
- **Active Virtual Environment:** `D:\IPDP-2\.venv\` (verified via `.venv\Scripts\python.exe`).
- **Installed Relevant Packages:**
  - `biotite == 2.0.0` (active structural parsing and RMSD/TM-score computation).
  - `sqlite-utils == 3.37`
  - `sqlite-fts4 == 1.0.3`
  - `torch == 2.6.0+cu126`
  - `fastapi == 0.115.0`
  - `pydantic == 2.9.2`
- **Missing / Undeclared Packages (Required for Implementation):**
  - `sqlalchemy` (SQLAlchemy 2.0.x is not installed).
  - `alembic` (Alembic is not installed).
  - `psycopg` / `asyncpg` (PostgreSQL driver is not installed).
- **Manifest Status:** No root `pyproject.toml`, `requirements.txt`, or `setup.py` exists in `D:\IPDP-2\`. Requirements must be formalized when Milestone 1 begins.

### 8.2 Baseline Test Execution Evidence
- **Repository Total Collected Tests:** **1,067** tests (verified via `pytest tests/ --collect-only` in `.venv`).
- **Active Backend & Property Prediction Suite:** **309** items collected:
  - **306 passed**
  - **3 skipped** (symlink tests skipped due to standard Windows non-elevated user privilege restrictions: `test_structural_evaluation_api.py:839`, `test_structural_evaluation_api.py:972`, `test_netsolp_adapter.py:573`).
  - **0 failed**.
- **Complete Repository Test Execution:** **1,064 passed, 3 skipped, 0 failed** in 120.00s.

---

## 9. Comprehensive Field Classification & Cross-Component Mapping

Every field across the relational schema is classified against existing application contracts:

| Target Table | Column Name | Classification | Application Source / Origin | Notes |
| :--- | :--- | :--- | :--- | :--- |
| `generations` | `generation_id` | **Already Present** | `BaselineGenerationResponse.generation_id` | Unique UUID-4 string |
| `generations` | `structure_id` | **Already Present** | `BaselineGenerationResponse.structure_id` | Target protein ID |
| `generations` | `target_chain_id` | **Derived** | Extracted from structure registration | PDB chain |
| `generations` | `created_at` | **Already Present** | `BaselineGenerationResponse.timestamp` | ISO-8601 UTC timestamp |
| `generations` | `total_candidates` | **Already Present** | `CandidateAggregationResult.total_candidates` | Integer count |
| `generations` | `valid_candidates` | **Already Present** | `CandidateAggregationResult.valid_candidates` | Integer count |
| `generations` | `invalid_candidates`| **Already Present** | Count of `rejection_summary` | Integer count |
| `generations` | `selected_models` | **Already Present** | `BaselineGenerationRequest.selected_models` | JSON list |
| `generations` | `model_execution_statuses` | **Already Present**| `BaselineGenerationResponse.model_summaries` | JSON dict |
| `generations` | `rejection_summary` | **Already Present** | `CandidateAggregationResult.invalid_candidates` | JSON dict |
| `candidates` | `generation_id` | **Newly Proposed** | Foreign Key referencing `generations` | Composite primary key component |
| `candidates` | `candidate_id` | **Already Present** | `CandidateRecord.candidate_id` | `cand_{sha256[:12]}` |
| `candidates` | `sequence` | **Already Present** | `CandidateRecord.sequence` | Normalized 20-letter sequence |
| `candidates` | `sequence_length` | **Already Present** | `CandidateRecord.sequence_length` | Residue count |
| `candidates` | `sequence_sha256` | **Newly Proposed** | Explicit 64-char full SHA-256 digest | Storage of cryptographic identity |
| `candidates` | `duplicate_status`| **Already Present** | `CandidateRecord.duplicate_status` | Deduplication boolean |
| `candidates` | `occurrence_count`| **Already Present** | `CandidateRecord.occurrence_count` | Deduplication count |
| `candidates` | `source_models` | **Already Present** | `CandidateRecord.source_models` | JSON list |
| `candidates` | `generation_types`| **Already Present** | `CandidateRecord.generation_types` | JSON list |
| `candidates` | `generation_provenance`| **Already Present**| `CandidateRecord.generation_provenance` | JSON list of `ModelProvenanceRecord` |
| `candidates` | `model_scores` | **Already Present** | `CandidateRecord.model_scores` | JSON dict |
| `candidate_property_predictions` | `solubility_score` | **Already Present** | `PropertyPredictionMetrics.solubility_score` | Scalar float [0.0 - 1.0] |
| `candidate_property_predictions` | `solubility_predictor`| **Already Present**| `PropertyPredictionMetrics.solubility_predictor`| String predictor name |
| `candidate_property_predictions` | `solubility_provenance`| **Already Present**| `PropertyPredictionMetrics.solubility_provenance`| JSON execution provenance |
| `candidate_property_predictions` | `solubility_is_mock` | **Newly Proposed** | Disjoint mock flag replacing shared boolean | Mock quarantine flag |
| `candidate_property_predictions` | `solubility_version` | **Newly Proposed** | Independent optimistic concurrency counter | Integer version |
| `candidate_property_predictions` | `thermostability_score`| **Already Present**| `PropertyPredictionMetrics.thermostability_score`| Scalar float Tm in °C |
| `candidate_property_predictions` | `thermostability_predictor`| **Already Present**| `PropertyPredictionMetrics.thermostability_predictor`| String predictor name |
| `candidate_property_predictions` | `thermostability_provenance`| **Already Present**| `PropertyPredictionMetrics.thermostability_provenance`| JSON execution provenance |
| `candidate_property_predictions` | `thermostability_is_mock`| **Newly Proposed**| Disjoint mock flag replacing shared boolean | Mock quarantine flag |
| `candidate_property_predictions` | `thermostability_version`| **Newly Proposed**| Independent optimistic concurrency counter | Integer version |
| `candidate_structure_predictions`| `prediction_id` | **Newly Proposed** | Independent prediction job identifier | Primary Key |
| `candidate_structure_predictions`| `attempt_number` | **Newly Proposed** | Retry attempt counter | Integer |
| `candidate_structure_predictions`| `output_structure_path` | **Already Present** | `CandidateRecord.predicted_structure_path` | PDB path |
| `candidate_structural_metrics` | `fixed_alignment_tm_score` | **Already Present** | `FixedAlignmentTMScoreResult.fixed_alignment_tm_score`| Float [0.0 - 1.0] |
| `candidate_structural_metrics` | `aligned_rmsd` | **Already Present** | `StructuralEvaluationMetrics.aligned_rmsd` | Float Ångströms |
| `tmprot_exports` | `export_id` | **Newly Proposed** | Independent export primary key | Primary Key |
| `tmprot_exports` | `idempotency_key` | **Newly Proposed** | Client request idempotency key | Unique string |
| `tmprot_exports` | `zip_sha256` | **Newly Proposed** | Cryptographic integrity verification | 64-char hex string |
| `tmprot_exports` | `zip_size_bytes` | **Newly Proposed** | Size boundary and integrity verification | Long integer |
| *Various* | *shared `is_mock`* | **No Longer Required** | Replaced by domain-specific mock flags | Avoids multi-domain coupling |

---

## 10. Expanded 24-Point Verification Test Matrix

The following test matrix defines all persistence verification requirements. **None of these newly proposed tests are claimed to have passed yet.**

| Test ID | Test Category | Database Engine | Setup & Execution Scenario | Expected Assertions / Outcome |
| :--- | :--- | :--- | :--- | :--- |
| `DUR-01` | Candidate Identity | SQLite & Postgres | Insert two distinct sequences sharing first 12 hex chars (`cand_{sha256[:12]}`) | Deterministic extension to 16 hex chars; both rows persist; `UNIQUE(gen_id, seq_sha256)` upheld |
| `DUR-02` | Candidate Identity | SQLite & Postgres | Multi-generator deduplication: insert identical sequence from ProteinSolver and ProteinMPNN | Single row preserved; `occurrence_count = 2`; `duplicate_status = TRUE`; merged provenance JSON |
| `DUR-03` | Candidate Identity | SQLite & Postgres | Full-digest uniqueness: attempt inserting duplicate sequence in same generation | Raises `IntegrityError`; savepoint handles collision; no orphan rows |
| `DUR-04` | Concurrency | SQLite & Postgres | Concurrent insertion: 4 threads attempt inserting overlapping candidate batches | Thread safe; all unique sequences stored; occurrence counts correctly reconciled |
| `DUR-05` | Concurrency | SQLite & Postgres | Independent property updates: Thread A updates NetSolP while Thread B updates TmProt on same candidate | Both updates succeed; `solubility_version = 2`, `thermostability_version = 2`; no conflicts |
| `DUR-06` | Concurrency | SQLite & Postgres | Competing same-property updates: Thread A and B update NetSolP with different scores simultaneously | First succeeds; second encounters version conflict and retries with backoff |
| `DUR-07` | Transaction Contract| SQLite & Postgres | Multi-candidate batch TmProt import where 99 succeed and 100th has invalid non-canonical sequence | Complete transaction rollback; database remains at pre-import state |
| `DUR-08` | Transaction Contract| In-Memory | `InMemoryGenerationUnitOfWork` with snapshot/rollback | State deep-copy snapshot restored on exception; identical rollback behavior |
| `DUR-09` | TmProt Lifecycle | SQLite & Postgres | Multiple exports per generation: trigger 3 separate exports for one generation | 3 distinct rows in `tmprot_exports` with distinct `export_id`s; all reference parent `generation_id` |
| `DUR-10` | TmProt Lifecycle | SQLite & Postgres | Request idempotency: submit two export requests with identical `idempotency_key` | Second request immediately returns existing `export_id` and artifact path without re-running |
| `DUR-11` | TmProt Lifecycle | SQLite & Postgres | Atomic ZIP publication: verify intermediate `.tmp` creation and atomic rename via `os.replace` | At no time is an incomplete `.zip` readable by clients |
| `DUR-12` | TmProt Lifecycle | SQLite & Postgres | Crash recovery: simulate crash where `.zip` exists on disk but DB is `pending` | Startup reconciliation marks export `ready` and reconciles metadata |
| `DUR-13` | TmProt Lifecycle | SQLite & Postgres | Missing ZIP recovery: delete physical ZIP and request export | Semantic re-export regenerates valid ZIP with matching manifest content |
| `DUR-14` | TmProt Lifecycle | SQLite & Postgres | Manifest tampering detection: corrupt `sequence_sha256` inside ZIP manifest and trigger import | Rejected with 400 Bad Request; zero database candidate modifications |
| `DUR-15` | Structure Lifecycle | SQLite & Postgres | Structure prediction retries: ESMFold attempt 1 fails (OOM); attempt 2 succeeds | Two rows in `candidate_structure_predictions` (`attempt=1, failed`, `attempt=2, completed`) |
| `DUR-16` | Structure Lifecycle | SQLite & Postgres | Multi-tool structure predictions: candidate predicted by both ESMFold and AlphaFold2 | Both attempts persist under separate rows with distinct `predictor_name`s |
| `DUR-17` | Structure Lifecycle | SQLite & Postgres | Structural evaluation: evaluate predicted fold against target backbone | Row created in `candidate_structural_metrics`; `fixed_alignment_tm_score` correctly stored |
| `DUR-18` | Integrity | SQLite | Enforce referential integrity: attempt inserting candidate with non-existent `generation_id` | SQLite raises `IntegrityError` (validating `PRAGMA foreign_keys = ON`) |
| `DUR-19` | Integrity | SQLite | Cascade deletion: delete generation from `generations` | Cascades automatically to candidates, predictions, metrics, and exports |
| `DUR-20` | Durability | File-backed SQLite | Complete process restart: generate baseline, kill process, spin up new service instance | Generation and all candidate property records fully recovered from disk |
| `DUR-21` | Multi-Worker | File-backed SQLite | Multi-process worker test: 4 separate Python processes querying and updating via WAL mode | Zero database corruption; busy timeout prevents lock aborts |
| `DUR-22` | API Compatibility | SQLite | Generation API response verification: compare serialized API response against in-memory baseline | Byte-identical Pydantic JSON serialization; zero schema regressions |
| `DUR-23` | Active Regression | Environment | Execute active property and backend suites (309 items) | 306 passed, 3 skipped, 0 failed |
| `DUR-24` | Repository Regression| Environment | Execute full repository test suite (1,067 items) | 1,064 passed, 3 skipped, 0 failed |

---

## 11. Final Implementation Milestone Sequence

```mermaid
flowchart LR
    M1[M1: DB Infrastructure] --> M2[M2: Relational Models]
    M2 --> M3[M3: UoW & Repo Base]
    M3 --> M4[M4: SQLAlchemy Repo]
    M4 --> M5[M5: GenerationService]
    M5 --> M6[M6: PropertyService]
    M6 --> M7[M7: Colab & Eval Service]
    M7 --> M8[M8: Full Regression]
```

1. **Milestone 1: Database Infrastructure and Configuration**
   - Add `SQLAlchemy>=2.0.0` and `alembic>=1.13.0` to environment.
   - Implement `backend/db/config.py` (database URL resolution) and `backend/db/session.py` (engine lifecycle, SQLite connection listener PRAGMA hooks, `sessionmaker`).
2. **Milestone 2: Relational Models & Schemas**
   - Implement `backend/db/models.py` defining mapped SQLAlchemy models for the 6 core tables.
   - Configure foreign keys (`ON DELETE CASCADE`), composite primary keys, and `UNIQUE(generation_id, sequence_sha256)`.
3. **Milestone 3: Unit of Work & Repository Interfaces**
   - Implement `backend/repositories/base.py` (`GenerationRepository` and `GenerationUnitOfWork` ABCs).
   - Implement `backend/repositories/memory.py` (`InMemoryGenerationUnitOfWork` with snapshot/rollback).
   - Verify unit test `DUR-08`.
4. **Milestone 4: SQLAlchemy Repository Implementation**
   - Implement `backend/repositories/sqlalchemy_repo.py`.
   - Implement scoped SQL updates (`update_solubility_atomic`, `update_thermostability_atomic`).
   - Run tests `DUR-01`, `DUR-02`, `DUR-03`, `DUR-18`, `DUR-19`.
5. **Milestone 5: GenerationService Integration**
   - Refactor `GenerationService` to inject `GenerationUnitOfWork` instead of `self._generation_results` dictionary.
   - Update `generate_baseline()` and `get_generation()`.
   - Run tests `DUR-20`, `DUR-22`, and `test_generation_api.py`.
6. **Milestone 6: PropertyService & TmProt Integration**
   - Refactor `PropertyService` to execute all property updates within `with uow:` blocks.
   - Update `export_generation_thermostability()` and `import_generation_thermostability()` to use `tmprot_exports`.
   - Run tests `DUR-05`, `DUR-06`, `DUR-07`, `DUR-09` through `DUR-14`.
7. **Milestone 7: ColabService & EvaluationService Integration**
   - Wire repository lookups into Colab structure prediction import and structural evaluation.
   - Run tests `DUR-15`, `DUR-16`, `DUR-17`.
8. **Milestone 8: Concurrency & Full Regression Verification**
   - Run multi-process concurrency tests (`DUR-04`, `DUR-21`).
   - Run full active suite (`DUR-23`: 306 passed, 3 skipped, 0 failed).
   - Run full repository suite (`DUR-24`: 1,064 passed, 3 skipped, 0 failed).

---

## 12. Remaining Unresolved Decisions

1. **PostgreSQL Automated Testing in Local Windows CI:**
   - *Issue:* Local Windows developer workstation does not run a background PostgreSQL daemon.
   - *Resolution:* All automated CI tests run against SQLite (both in-memory and file-backed WAL mode). PostgreSQL integration test `DUR-01`-`DUR-07` is enabled conditionally via the `DATABASE_URL` environment variable when a live PostgreSQL container/instance is detected.
2. **TmProt Artifact Retention Policy Period:**
   - *Issue:* High-volume generation of candidate batches can exhaust local disk space if ZIP archives are retained indefinitely.
   - *Resolution:* Pinned default retention period to **7 days** (`expires_at = created_at + timedelta(days=7)`). An asynchronous cleanup cron task purges physical files and sets `status = 'expired'`.

---

## 13. Final Implementation Readiness Verdict

```
PERSISTENCE DESIGN VERIFIED — READY FOR IMPLEMENTATION
```
