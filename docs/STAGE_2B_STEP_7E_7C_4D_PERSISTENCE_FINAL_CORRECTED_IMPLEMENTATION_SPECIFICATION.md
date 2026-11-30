# Stage 2B – Step 7E-7C-4D: Persistence Architecture Final Defect Corrections and Implementation Readiness Verification

**Document Version:** `1.0.0`  
**Date:** 2026-11-15  
**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Base HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Classification:** Definitive Technical Architecture Specification & Implementation Readiness Audit  

---

## Executive Summary & System Overview

This specification constitutes the final, authoritative defect-resolution audit for durable generation and candidate persistence in **IPDP-2**. It builds upon and supersedes the design foundations established in:
- `docs/STAGE_2B_STEP_7E_7C_4A_PERSISTENCE_DESIGN_SPECIFICATION.md`
- `docs/STAGE_2B_STEP_7E_7C_4B_PERSISTENCE_FINAL_CONSISTENCY_AUDIT.md`
- `docs/STAGE_2B_STEP_7E_7C_4C_PERSISTENCE_IMPLEMENTATION_READINESS_SPECIFICATION.md`

### Exact Defects Resolved in Step 7E-7C-4D
While Step 7E-7C-4C formalized significant architectural progress (independent property versions, scoped column-level SQL updates, and the Unit of Work pattern), four implementation-blocking defects and inconsistencies remained:
1. **Candidate Identity & Collision Resolution Flaws:**
   - *Full-Digest Collision Logic Defect:* Step 4C used a Python `set` of 64-character SHA-256 digests. Because sets deduplicate by definition, a set cannot compare whether two distinct normalized sequences generated the same 64-character hash. Step 4D replaces this with an exact sequence mapping (`full_digest -> normalized_sequence`).
   - *Primary Key Instability & Dynamic Re-Keying Risk:* Step 4C allowed candidate IDs to dynamically expand upon prefix collision (`cand_{sha256[:16]}`). If shorter candidate IDs were already referenced by foreign keys (property predictions, structure predictions, structural metrics, exports, or external API clients), modifying primary keys in-place would require cascading primary-key updates across five child tables or risk dangling references. Step 4D establishes a definitive **ID Stability Policy**: ordinary sequences use `cand_{sha256[:12]}`; prefix collisions are resolved deterministically using a fixed, pre-allocated column length without mutating previously persisted candidate IDs.
   - *Candidate ID Column Sizing Defect:* Step 4C specified `VARCHAR(64)` for `candidate_id`. A prefix of up to 64 hexadecimal characters prefixed by `cand_` requires $5 + 64 = 69$ characters. The column size is corrected to `VARCHAR(72)` across all tables and foreign keys.
2. **Structural Evaluation Uniqueness Constraint Defect:**
   - Step 4C enforced `UNIQUE(prediction_id)` on `candidate_structural_metrics`. This erroneously restricted each 3D structure prediction to exactly one evaluation, preventing multi-metric evaluations, alternative Kabsch alignment parameters, or evaluator version comparisons. Step 4D removes `UNIQUE(prediction_id)` while enforcing composite referential integrity via `UNIQUE(prediction_id, generation_id, candidate_id)`.
3. **Database Engine Dialect & PRAGMA Registration Defect:**
   - Step 4C attached SQLite PRAGMA event listeners globally across all SQLAlchemy `Engine` instances. When connecting to PostgreSQL, executing SQLite-specific pragmas (`PRAGMA foreign_keys = ON;`, `PRAGMA journal_mode = WAL;`) crashes with syntax errors. Step 4D makes engine configuration dialect-aware.
4. **Regression Baseline & Skipped Test Reconciliation:**
   - The discrepancy between the historical 8-skipped baseline (1,059 passed) and the current 3-skipped baseline (1,064 passed) is fully explained through source evidence: the presence of local ESM-IF1 checkpoints and the NetSolP CPU conda environment enabled 5 previously skipped tests to execute and pass.

---

## 1. Candidate Identity: Corrected Algorithm, Stability Policy, and Database Constraints

### 1.1 Sequence Normalization and Full SHA-256 Digest Calculation
All candidate sequences undergo strict, deterministic normalization via `normalize_and_validate_sequence(sequence)` from `orchestration/candidate_aggregator.py`:
1. Strips all leading, trailing, and surrounding whitespace (`\r`, `\n`, `\t`, `' '`).
2. Rejects any internal whitespace or non-printable ASCII characters.
3. Converts all amino acid characters to uppercase.
4. Strictly validates against the 20 canonical IUPAC amino acids (`ACDEFGHIKLMNPQRSTVWY`). Any unknown or ambiguous characters (`X, B, Z, U, O`) raise `InvalidSequenceError`.
5. The full cryptographic digest is calculated over the UTF-8 encoded normalized string:
   $$\text{sequence\_sha256} = \text{hashlib.sha256}(\text{normalized\_sequence.encode("utf-8")}).\text{hexdigest}()$$
   This produces a 64-character hexadecimal digest stored in `candidates.sequence_sha256 VARCHAR(64) NOT NULL`.

### 1.2 Full-Digest Collision Detection: Corrected Sequence Mapping
To detect a full 64-character SHA-256 collision between two non-identical sequences, the aggregator must maintain a mapping of `full_digest -> normalized_sequence`:

```python
class CryptographicCollisionFatalError(RuntimeError):
    """Raised when two distinct sequences produce an identical 64-character SHA-256 digest."""
    pass

class FullDigestCollisionTracker:
    """Tracks sequence hashes to verify cryptographic uniqueness without set deduplication loss."""
    def __init__(self):
        self._digest_to_seq: Dict[str, str] = {}

    def register(self, normalized_seq: str, full_hash: str) -> bool:
        """
        Registers a sequence and full hash.
        
        Returns:
            True if this is an identical duplicate (deduplicate).
            False if this is a newly observed sequence.
            
        Raises:
            CryptographicCollisionFatalError: If two distinct sequences produce the same full_hash.
        """
        if full_hash in self._digest_to_seq:
            existing_seq = self._digest_to_seq[full_hash]
            if existing_seq == normalized_seq:
                return True  # Identical sequence: deduplicate
            else:
                raise CryptographicCollisionFatalError(
                    f"CRITICAL SCIENTIFIC INTEGRITY VIOLATION: Full 64-character SHA-256 collision detected! "
                    f"Hash: '{full_hash}' matches two distinct sequences: "
                    f"Seq1: '{existing_seq[:20]}...{existing_seq[-10:]}' (len={len(existing_seq)}) vs. "
                    f"Seq2: '{normalized_seq[:20]}...{normalized_seq[-10:]}' (len={len(normalized_seq)}). "
                    f"Processing halted immediately."
                )
        self._digest_to_seq[full_hash] = normalized_seq
        return False
```

### 1.3 Deterministic Prefix Resolution and Candidate ID Stability Policy

#### Candidate ID Stability Policy (No Dynamic Re-Keying)
In relational persistence, mutating an existing primary key (`generation_id, candidate_id`) after it has been stored is an anti-pattern. If `cand_a1b2c3d4e5f6` is persisted and later a new sequence collides on the first 12 hex characters:
- Mutating the existing record to `cand_a1b2c3d4e5f60011` would require cascading updates across `candidate_property_predictions`, `candidate_structure_predictions`, `candidate_structural_metrics`, and `tmprot_exports`.
- Any external client, exported FASTA file, or Colab notebook referencing `cand_a1b2c3d4e5f6` would become dangling or invalid.

**The Definitive IPDP-2 Candidate ID Policy:**
1. **Preserve Existing Standard Identifier:** For all ordinary sequences without prefix collisions within a generation, the candidate ID is strictly:
   $$\text{candidate\_id} = \text{"cand\_"} + \text{sequence\_sha256}[:12]$$
2. **Immutable Primary Keys:** Once a candidate is persisted to the database, its `candidate_id` is **100% immutable**. It is never re-keyed or lengthened.
3. **Collision Detection on Incremental Insertion:**
   - If an incoming candidate sequence has the same `sequence_sha256` as an existing candidate in that generation, it is identified as a duplicate: the existing candidate row is updated in-place (`occurrence_count += 1`, `duplicate_status = TRUE`, merged provenance).
   - If an incoming candidate sequence has a *different* `sequence_sha256` but collides on `cand_{sha256[:12]}`, the incoming candidate alone is assigned an expanded prefix:
     - Check 16 characters: `cand_{sha256[:16]}`
     - If that collides with an existing candidate in that generation, advance in steps of 4 characters: `cand_{sha256[:20]}`, `cand_{sha256[:24]}`, up to `cand_{sha256[:64]}`.
4. **Deterministic Multi-Sequence Aggregation (Batch Generation):**
   When aggregating an entire multi-model generation run in memory before persistence:
   - All sequences are normalized and hashed.
   - Any 12-hex prefix shared by two or more distinct sequences within the batch is expanded uniformly to the shortest prefix length ($16, 20, \dots, 64$) that cleanly separates all colliding sequences.
   - Because all candidates in the batch are evaluated simultaneously, candidate IDs are strictly **insertion-order-independent**.

#### Pseudocode for Candidate ID Assignment

```python
def resolve_candidate_id(
    normalized_sequence: str,
    sequence_sha256: str,
    existing_candidates_in_gen: Dict[str, str], # Maps candidate_id -> sequence_sha256
) -> str:
    """
    Assigns an immutable candidate ID guaranteed not to collide with existing candidates in generation.
    
    Args:
        normalized_sequence: Validated canonical amino acid sequence.
        sequence_sha256: Full 64-char hex digest.
        existing_candidates_in_gen: Mapping of existing candidate_ids to their full hashes.
        
    Returns:
        Deterministic, collision-free candidate_id.
    """
    # 1. Check if full hash already exists (duplicate sequence)
    for cand_id, existing_hash in existing_candidates_in_gen.items():
        if existing_hash == sequence_sha256:
            return cand_id  # Re-use existing candidate ID for exact duplicate sequence

    # 2. Try default 12-char prefix
    prefix_len = 12
    candidate_id = f"cand_{sequence_sha256[:prefix_len]}"
    
    # 3. Expand prefix if candidate_id collides with a different sequence
    while candidate_id in existing_candidates_in_gen and prefix_len < 64:
        prefix_len += 4
        candidate_id = f"cand_{sequence_sha256[:prefix_len]}"
        
    if candidate_id in existing_candidates_in_gen:
        # Full 64-char prefix still collides: verified full SHA-256 collision!
        raise CryptographicCollisionFatalError(
            f"Full 64-character SHA-256 collision detected between distinct sequences: {sequence_sha256}"
        )
        
    return candidate_id
```

### 1.4 Correct Candidate ID Column Sizing: `VARCHAR(72)`
The maximum length of a candidate ID occurs when all 64 hexadecimal characters are used:
$$\text{len}(\text{"cand\_"}) + 64 = 5 + 64 = 69 \text{ characters}$$
The previous `VARCHAR(64)` constraint in Step 7E-7C-4C would truncate such an ID by 5 characters, triggering a database constraint violation.

**Corrected Specification:**
- All `candidate_id` columns across `candidates`, `candidate_property_predictions`, `candidate_structure_predictions`, `candidate_structural_metrics`, and `tmprot_exports` are defined as `VARCHAR(72)` (providing safe alignment and headroom up to 72 ASCII characters).
- All composite foreign keys referencing `(generation_id, candidate_id)` use `VARCHAR(64)` for `generation_id` and `VARCHAR(72)` for `candidate_id`.

---

## 2. Complete Repository and Unit of Work Contracts

### 2.1 Repository Segregation
To avoid a monolithic repository class while guaranteeing that transactions are coordinated centrally, the persistence architecture is partitioned into focused domain repositories coordinated by a single Unit of Work:
1. `GenerationRepository`: Creation, retrieval, and listing of generation runs.
2. `CandidateRepository`: Insertion, lookup by ID/hash, deduplication, and provenance updates.
3. `PropertyRepository`: Scoped, independent updates for NetSolP solubility and TmProt thermostability.
4. `StructurePredictionRepository`: Multi-attempt structure prediction job tracking.
5. `StructuralEvaluationRepository`: Multi-metric structural comparison evaluation records.
6. `ExportRepository`: TmProt export batch job tracking, idempotency, and status lifecycle.

### 2.2 Transaction Ownership and Rules
1. **Repositories Never Commit or Roll Back:** Repositories accept an active session/context and stage mutations. Calling `commit()` or `rollback()` on a repository raises `NotImplementedError`.
2. **Explicit Commit Protocol:** A transaction is only committed if `uow.commit()` is explicitly called before exiting the context manager.
3. **Context-Manager Exit Without Commit:** If `with uow:` exits without an explicit `commit()`, `uow.__exit__()` **must automatically execute `rollback()`**.
4. **Double Commit Behavior:** Calling `uow.commit()` multiple times within the same block raises `InvalidTransactionStateError`.
5. **Rollback After Commit:** Calling `uow.rollback()` after a successful `commit()` raises `InvalidTransactionStateError`.
6. **Nested Unit of Work Policy:** If a service calls another service that opens a Unit of Work, the inner UoW joins the outer ambient transaction as a savepoint (`begin_nested()`). Rollback of the inner UoW rolls back only to the savepoint; the outer transaction decides whether to commit or abort.
7. **In-Memory Snapshot/Rollback Semantics:** `InMemoryGenerationUnitOfWork` implements copy-on-write snapshotting: entering `with uow:` snapshots stored dictionaries; `rollback()` restores the exact pre-transaction state.

### 2.3 Python Abstract Interface Contracts

```python
from abc import ABC, abstractmethod
from typing import List, Optional, Dict, Any, Tuple
from datetime import datetime
from backend.schemas.candidate import CandidateRecord
from backend.schemas.generation import BaselineGenerationResponse
from backend.schemas.property import PropertyScoreResult

class GenerationRepository(ABC):
    @abstractmethod
    def create_generation(self, generation: BaselineGenerationResponse) -> None:
        """Stage generation record creation."""
        pass

    @abstractmethod
    def get_generation_by_id(self, generation_id: str) -> Optional[BaselineGenerationResponse]:
        """Retrieve full generation including all aggregated candidates."""
        pass

    @abstractmethod
    def exists_generation(self, generation_id: str) -> bool:
        """Check generation existence."""
        pass

    @abstractmethod
    def list_generation_ids(self, limit: int = 100, offset: int = 0) -> List[str]:
        """List generation IDs ordered by created_at DESC."""
        pass


class CandidateRepository(ABC):
    @abstractmethod
    def add_candidate(self, generation_id: str, candidate: CandidateRecord) -> None:
        """Stage candidate row insertion."""
        pass

    @abstractmethod
    def get_candidate(self, generation_id: str, candidate_id: str) -> Optional[CandidateRecord]:
        """Lookup candidate by composite key."""
        pass

    @abstractmethod
    def get_candidate_by_hash(self, generation_id: str, sequence_sha256: str) -> Optional[CandidateRecord]:
        """Lookup candidate by full sequence hash."""
        pass

    @abstractmethod
    def list_candidates(self, generation_id: str) -> List[CandidateRecord]:
        """List all candidates in deterministic order."""
        pass

    @abstractmethod
    def update_provenance_and_deduplication(
        self,
        generation_id: str,
        candidate_id: str,
        occurrence_count: int,
        duplicate_status: bool,
        source_models: List[str],
        generation_provenance: List[Dict[str, Any]],
        model_scores: Dict[str, Optional[float]],
    ) -> None:
        """Update deduplication and multi-model provenance."""
        pass


class PropertyRepository(ABC):
    @abstractmethod
    def initialize_candidate_properties(self, generation_id: str, candidate_id: str) -> None:
        """Create baseline empty property prediction row."""
        pass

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
        """Scoped atomic solubility update."""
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
        """Scoped atomic thermostability update."""
        pass

    @abstractmethod
    def get_candidate_properties(self, generation_id: str, candidate_id: str) -> Optional[Dict[str, Any]]:
        """Retrieve current property values and versions."""
        pass


class StructurePredictionRepository(ABC):
    @abstractmethod
    def create_prediction_attempt(
        self,
        prediction_id: str,
        generation_id: str,
        candidate_id: str,
        predictor_name: str,
        predictor_version: str,
        attempt_number: int,
        parameters: Dict[str, Any],
    ) -> None:
        """Create new structure prediction attempt in 'pending' status."""
        pass

    @abstractmethod
    def complete_prediction_attempt(
        self,
        prediction_id: str,
        status: str,
        output_structure_path: Optional[str],
        output_structure_sha256: Optional[str],
        mean_plddt: Optional[float],
        is_mock: bool,
        errors: List[str],
        warnings: List[str],
    ) -> None:
        """Record completed or failed prediction attempt."""
        pass

    @abstractmethod
    def get_prediction_by_id(self, prediction_id: str) -> Optional[Dict[str, Any]]:
        """Lookup prediction attempt by prediction_id."""
        pass

    @abstractmethod
    def list_predictions_for_candidate(self, generation_id: str, candidate_id: str) -> List[Dict[str, Any]]:
        """List all prediction attempts for a candidate."""
        pass


class StructuralEvaluationRepository(ABC):
    @abstractmethod
    def create_evaluation(
        self,
        evaluation_id: str,
        prediction_id: str,
        generation_id: str,
        candidate_id: str,
        target_structure_id: str,
        target_chain_id: str,
        evaluator_version: str,
        aligned_rmsd: Optional[float],
        fixed_alignment_tm_score: Optional[float],
        candidate_normalized_tm_score: Optional[float],
        alignment_length: int,
        is_mock: bool,
        warnings: List[str],
    ) -> None:
        """Record structural comparison evaluation."""
        pass

    @abstractmethod
    def list_evaluations_for_prediction(self, prediction_id: str) -> List[Dict[str, Any]]:
        """List all evaluations performed on a predicted 3D structure."""
        pass


class ExportRepository(ABC):
    @abstractmethod
    def create_export(
        self,
        export_id: str,
        generation_id: str,
        idempotency_key: Optional[str],
        request_fingerprint: str,
        manifest_version: str,
        total_candidates: int,
        zip_path: str,
        status: str,
        expires_at: Optional[datetime],
    ) -> None:
        """Create export batch job in 'pending' status."""
        pass

    @abstractmethod
    def complete_export(
        self,
        export_id: str,
        zip_sha256: str,
        zip_size_bytes: int,
        manifest_json: str,
    ) -> None:
        """Mark export job as 'ready' with checksum and size."""
        pass

    @abstractmethod
    def fail_export(self, export_id: str, error_message: str) -> None:
        """Mark export job as 'failed'."""
        pass

    @abstractmethod
    def get_export_by_id(self, export_id: str) -> Optional[Dict[str, Any]]:
        """Lookup export by export_id."""
        pass

    @abstractmethod
    def get_latest_export_for_generation(self, generation_id: str) -> Optional[Dict[str, Any]]:
        """Lookup latest ready/active export for a generation."""
        pass

    @abstractmethod
    def get_export_by_idempotency_key(self, idempotency_key: str) -> Optional[Dict[str, Any]]:
        """Lookup existing export by client idempotency key."""
        pass

    @abstractmethod
    def list_expired_exports(self, current_time: datetime) -> List[Dict[str, Any]]:
        """List exports past expiration timestamp for artifact cleanup."""
        pass

    @abstractmethod
    def list_pending_stale_exports(self, older_than: datetime) -> List[Dict[str, Any]]:
        """List uncompleted exports older than threshold for crash reconciliation."""
        pass


class GenerationUnitOfWork(ABC):
    generations: GenerationRepository
    candidates: CandidateRepository
    properties: PropertyRepository
    structure_predictions: StructurePredictionRepository
    structural_evaluations: StructuralEvaluationRepository
    exports: ExportRepository

    @abstractmethod
    def __enter__(self) -> "GenerationUnitOfWork":
        pass

    @abstractmethod
    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        pass

    @abstractmethod
    def commit(self) -> None:
        """Explicitly commit transaction."""
        pass

    @abstractmethod
    def rollback(self) -> None:
        """Explicitly roll back transaction."""
        pass

    @abstractmethod
    def savepoint(self):
        """Create nested transaction savepoint."""
        pass
```

---

## 3. Concurrency and Versioning Design

### 3.1 Orthogonal Domain Versioning
To eliminate false-sharing conflicts between unrelated pipeline services, versioning is partitioned into domain-specific rows and columns:
1. `candidate_property_predictions.solubility_version`: Protects NetSolP solubility updates.
2. `candidate_property_predictions.thermostability_version`: Protects TmProt thermostability imports.
3. `candidate_structure_predictions.prediction_version`: Protects state updates for a specific prediction job.
4. `candidate_structural_metrics`: Structural evaluations are **immutable, append-only records**. Once created, an evaluation is never mutated in-place; new evaluations with different parameters or tool revisions append a new row with a unique `evaluation_id`.

### 3.2 Scoped SQL Execution Patterns
Updates specify exact columns and expected versions:

```sql
-- Scoped Solubility Update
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
```

If `rowcount == 0`, an optimistic locking conflict occurred.

### 3.3 Conflict Handling and Retry Policy
- **Retryable Conflicts:** Stale version conflict on `solubility_version` or `thermostability_version`.
- **Non-Retryable Conflicts:** Referential integrity violation, invalid sequence syntax, or cryptographic hash collision.
- **Maximum Retry Limit:** **3 retries**.
- **Backoff Algorithm:** Exponential backoff with jitter:
  $$\text{wait\_time} = \min(0.5, 0.05 \times 2^{\text{attempt}}) \times (0.8 + 0.4 \times \text{random}())$$
- **API Conflict Response:** If retries are exhausted without resolution, the API returns **HTTP 409 Conflict** with:
  ```json
  {
    "detail": "Concurrent mutation conflict on candidate property. Please retry operation."
  }
  ```

---

## 4. Structural Prediction and Evaluation Schema

### 4.1 Corrected Composite Referential Integrity
Step 4C contained a severe defect: it placed `UNIQUE(prediction_id)` on `candidate_structural_metrics`, restricting each prediction to a single evaluation.

**Corrected Design:**
1. A prediction can have **multiple structural evaluations** (e.g., comparing against different target chains, testing different Kabsch superposition options, or benchmarking updated Biotite evaluation algorithms).
2. To guarantee that an evaluation cannot associate a prediction belonging to Candidate A with Candidate B, `candidate_structure_predictions` enforces:
   `CONSTRAINT uq_pred_cand UNIQUE (prediction_id, generation_id, candidate_id)`
3. `candidate_structural_metrics` references this composite key:
   `CONSTRAINT fk_metrics_prediction FOREIGN KEY (prediction_id, generation_id, candidate_id) REFERENCES candidate_structure_predictions(prediction_id, generation_id, candidate_id) ON DELETE CASCADE`

### 4.2 Scientific TM-Score Distinction
- Standard TM-score (Zhang & Skolnick, 2004) uses dynamic programming to optimize alignment independent of sequence residue indices.
- IPDP-2 structural evaluation computes a **Fixed-Alignment TM-like Score** locked strictly to the sequence alignment.
- The schema names this column `fixed_alignment_tm_score FLOAT NOT NULL` and stores `candidate_normalized_tm_score FLOAT` as a secondary metric. It is never labeled as standard TM-score.

---

## 5. Complete Corrected Relational Schema (DDL)

```sql
-- ============================================================================
-- 1. GENERATIONS TABLE
-- ============================================================================
CREATE TABLE generations (
    generation_id VARCHAR(64) PRIMARY KEY,
    structure_id VARCHAR(64) NOT NULL,
    target_chain_id VARCHAR(16),
    target_sequence TEXT,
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
    candidate_id VARCHAR(72) NOT NULL,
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
    candidate_id VARCHAR(72) NOT NULL,
    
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
    candidate_id VARCHAR(72) NOT NULL,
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
    prediction_version INTEGER NOT NULL DEFAULT 1,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL,
    CONSTRAINT fk_struct_pred_candidate FOREIGN KEY (generation_id, candidate_id)
        REFERENCES candidates(generation_id, candidate_id) ON DELETE CASCADE,
    CONSTRAINT uq_candidate_predictor_attempt UNIQUE (generation_id, candidate_id, predictor_name, attempt_number),
    CONSTRAINT uq_pred_cand UNIQUE (prediction_id, generation_id, candidate_id)
);

CREATE INDEX idx_struct_pred_candidate ON candidate_structure_predictions(generation_id, candidate_id);
CREATE INDEX idx_struct_pred_status ON candidate_structure_predictions(status);

-- ============================================================================
-- 5. CANDIDATE_STRUCTURAL_METRICS TABLE (1:N with Structure Predictions)
-- ============================================================================
CREATE TABLE candidate_structural_metrics (
    evaluation_id VARCHAR(36) PRIMARY KEY,
    prediction_id VARCHAR(36) NOT NULL,
    generation_id VARCHAR(64) NOT NULL,
    candidate_id VARCHAR(72) NOT NULL,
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
    CONSTRAINT fk_metrics_prediction FOREIGN KEY (prediction_id, generation_id, candidate_id)
        REFERENCES candidate_structure_predictions(prediction_id, generation_id, candidate_id) ON DELETE CASCADE
);

CREATE INDEX idx_metrics_pred_id ON candidate_structural_metrics(prediction_id);

-- ============================================================================
-- 6. TMPROT_EXPORTS TABLE (1:N with Generations)
-- ============================================================================
CREATE TABLE tmprot_exports (
    export_id VARCHAR(36) PRIMARY KEY,
    generation_id VARCHAR(64) NOT NULL,
    idempotency_key VARCHAR(128) UNIQUE,
    request_fingerprint VARCHAR(64) NOT NULL,
    manifest_version VARCHAR(32) NOT NULL DEFAULT '1.0.0',
    total_candidates INTEGER NOT NULL,
    zip_path VARCHAR(512) NOT NULL,
    zip_sha256 VARCHAR(64),
    zip_size_bytes BIGINT,
    status VARCHAR(32) NOT NULL DEFAULT 'pending',
    manifest_json TEXT,
    error_message TEXT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL,
    ready_at TIMESTAMP WITH TIME ZONE,
    expires_at TIMESTAMP WITH TIME ZONE,
    last_reconciliation_at TIMESTAMP WITH TIME ZONE,
    CONSTRAINT fk_export_generation FOREIGN KEY (generation_id)
        REFERENCES generations(generation_id) ON DELETE CASCADE
);

CREATE INDEX idx_tmprot_exports_gen_id ON tmprot_exports(generation_id);
CREATE INDEX idx_tmprot_exports_status ON tmprot_exports(status);
```

### 5.1 Mermaid Entity-Relationship Diagram

```mermaid
erDiagram
    GENERATIONS ||--o{ CANDIDATES : contains
    GENERATIONS ||--o{ TMPROT_EXPORTS : exports
    CANDIDATES ||--|| CANDIDATE_PROPERTY_PREDICTIONS : has
    CANDIDATES ||--o{ CANDIDATE_STRUCTURE_PREDICTIONS : predicts
    CANDIDATE_STRUCTURE_PREDICTIONS ||--o{ CANDIDATE_STRUCTURAL_METRICS : evaluates

    GENERATIONS {
        varchar(64) generation_id PK
        varchar(64) structure_id
        timestamp created_at
        integer total_candidates
        json selected_models
    }

    CANDIDATES {
        varchar(64) generation_id PK, FK
        varchar(72) candidate_id PK
        text sequence
        varchar(64) sequence_sha256 UK
        boolean duplicate_status
        integer occurrence_count
        json generation_provenance
    }

    CANDIDATE_PROPERTY_PREDICTIONS {
        varchar(64) generation_id PK, FK
        varchar(72) candidate_id PK, FK
        float solubility_score
        integer solubility_version
        float thermostability_score
        integer thermostability_version
    }

    CANDIDATE_STRUCTURE_PREDICTIONS {
        varchar(36) prediction_id PK
        varchar(64) generation_id FK
        varchar(72) candidate_id FK
        varchar(64) predictor_name
        integer attempt_number
        varchar(32) status
        float mean_plddt
    }

    CANDIDATE_STRUCTURAL_METRICS {
        varchar(36) evaluation_id PK
        varchar(36) prediction_id FK
        varchar(64) generation_id FK
        varchar(72) candidate_id FK
        float aligned_rmsd
        float fixed_alignment_tm_score
        integer alignment_length
    }

    TMPROT_EXPORTS {
        varchar(36) export_id PK
        varchar(64) generation_id FK
        varchar(128) idempotency_key UK
        varchar(64) zip_sha256
        varchar(32) status
        timestamp expires_at
    }
```

---

## 6. TmProt Export Lifecycle, Idempotency, and Safe Recovery

### 6.1 State Machine and Idempotency Handling
Export states: `pending` $\to$ `ready` $\to$ `expired` (or `pending` $\to$ `failed`).
- **Idempotency Key Resolution:** When a client sends `X-Idempotency-Key`:
  1. The server hashes the request payload: $\text{fingerprint} = \text{SHA256}(\text{json(payload)})$.
  2. If the `idempotency_key` exists in `tmprot_exports`:
     - If `request_fingerprint` matches: return existing export record immediately (HTTP 200).
     - If `request_fingerprint` differs: reject with **HTTP 409 Conflict** (idempotency key reused with conflicting parameters).
  3. If the existing export is in `status = 'failed'` or `status = 'expired'`, allow generation of a new export.

### 6.2 Atomic Publication Protocol
1. Create `tmprot_exports` record in `status = 'pending'`.
2. Generate export package into temporary file: `exports/{generation_id}/tmp_{export_id}.tmp`.
3. Compute `zip_sha256` and `zip_size_bytes` while streaming.
4. Rename atomically via `os.replace` to final path: `exports/{generation_id}/{export_id}.zip`.
5. Update `tmprot_exports` record to `status = 'ready'`, storing `ready_at = now()`, `zip_sha256`, and `zip_size_bytes`.

### 6.3 Crash Recovery and Orphan Reconciliation
An asynchronous startup reconciliation task inspects:
- **Pending with Valid ZIP:** If a crash occurred between Step 4 and Step 5, the physical ZIP exists and matches candidate count; update database record to `status = 'ready'`.
- **Pending with Missing ZIP:** Crash occurred during Step 2; delete incomplete `.tmp` file and set status to `failed`.
- **Ready with Missing ZIP:** Reconstruct semantically: re-export candidate sequences into a new ZIP from immutable database records.
- **Orphaned ZIPs (No Database Row):** Move to `exports/quarantine/` and log warning.

---

## 7. Database Integrity and Dialect-Aware Configuration

### 7.1 Dialect-Aware Connection Listener
To prevent SQLite-specific PRAGMAs from being executed against PostgreSQL, the SQLAlchemy connection listener inspects `dbapi_connection`:

```python
from sqlalchemy import event
from sqlalchemy.engine import Engine

@event.listens_for(Engine, "connect")
def configure_database_connection(dbapi_connection, connection_record):
    """Dialect-aware connection configuration."""
    module_name = dbapi_connection.__class__.__module__
    
    # Strictly SQLite configuration
    if "sqlite" in module_name:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys = ON;")
        
        # Check if database is file-backed or in-memory
        cursor.execute("PRAGMA database_list;")
        databases = cursor.fetchall()
        is_memory = any(db[2] == "" or db[2] == ":memory:" for db in databases)
        
        if not is_memory:
            cursor.execute("PRAGMA journal_mode = WAL;")
            cursor.execute("PRAGMA synchronous = NORMAL;")
            cursor.execute("PRAGMA busy_timeout = 5000;")
        else:
            cursor.execute("PRAGMA busy_timeout = 1000;")
        cursor.close()
        
    # PostgreSQL connections: SQLite PRAGMAs are strictly bypassed
```

### 7.2 Single-Writer Limit of SQLite WAL
- **Concurrency Boundary:** SQLite in WAL mode permits concurrent readers but **strictly exactly ONE writer**.
- If two processes write simultaneously, one blocks until the transaction finishes. If held longer than 5,000ms, `sqlite3.OperationalError: database is locked` is raised.
- **System Policy:** Database transactions are strictly microsecond scoped. Deep-learning model inference or network calls must run out-of-transaction.

### 7.3 Alembic Single-Owner Migration Policy
FastAPI multi-worker processes must not call `alembic.upgrade()` on startup (race condition). Migrations are run once during container/deployment init via `python -m alembic upgrade head`.

---

## 8. Dependency Compatibility & Test Baseline Reconciliation

### 8.1 Runtime Environment Audit
- **Python:** `3.13.14` (`C:\Users\GOURI PRIYA\AppData\Local\Microsoft\WindowsApps\python.exe`)
- **Active venv:** `D:\IPDP-2\.venv\` (Python 3.13.14)
- **SQLite Version:** `3.50.4` (verified via `sqlite3.sqlite_version`)
- **Installed Packages:**
  - `biotite == 2.0.0`
  - `sqlite-utils == 3.37`
  - `sqlite-fts4 == 1.0.3`
  - `torch == 2.6.0+cu126`
  - `fastapi == 0.115.0`
  - `pydantic == 2.9.2`
- **Missing for Implementation:** `SQLAlchemy>=2.0.0`, `alembic>=1.13.0`, `psycopg>=3.0` (PostgreSQL driver).
- **Manifest Status:** No root `pyproject.toml` or `requirements.txt` currently exists; dependencies must be declared in Milestone 1.

### 8.2 Baseline Test Execution Evidence and Skip Reconciliation
- **Reported Discrepancy:**
  - Historical report: 1,067 collected, 1,059 passed, 8 skipped.
  - Step 4C/4D verified execution: **1,067 collected, 1,064 passed, 3 skipped, 0 failed** in 116.46s.
- **Resolution with Source Evidence:**
  Inspection of test markers revealed the 5 tests that previously skipped:
  1. `tests/dgif_guided_generation/test_guided_generator.py:537, 558, 705` skipped if `not REAL_CHECKPOINT_PATH.exists()`.
  2. `tests/property_prediction/test_netsolp_real_runner.py:451` skipped if `not REAL_ENV_EXISTS`.
  Because the real ESM-IF1 checkpoint (`checkpoints/esmif1/esm_if1_gvp4_t16_142M_UR50.pt`) and the conda NetSolP environment (`netsolp_env`) were populated in Step 7E-7B, these conditions evaluated to `True`, allowing the 5 tests to run and pass.
- **The 3 Remaining Skipped Tests (All Windows Symlink Limitations):**
  1. `tests\backend\test_structural_evaluation_api.py:839` (Directory symlink requires elevated privilege)
  2. `tests\backend\test_structural_evaluation_api.py:972` (Symlink requires elevated privilege)
  3. `tests\property_prediction\test_netsolp_adapter.py:573` (Symlink not supported on unprivileged Windows shell)

---

## 9. Comprehensive Field Classification & Cross-Component Mapping

| Target Table | Column Name | Type | Application Source | Classification | Update / Mutability |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `generations` | `generation_id` | `VARCHAR(64)` | `BaselineGenerationResponse.generation_id` | **Already Present** | Immutable Primary Key |
| `generations` | `structure_id` | `VARCHAR(64)` | `BaselineGenerationResponse.structure_id` | **Already Present** | Immutable |
| `generations` | `target_chain_id` | `VARCHAR(16)` | `StructureService.get_structure().chain_id`| **Derived** | Immutable |
| `generations` | `target_sequence` | `TEXT` | `StructureService.get_structure().sequence`| **Already Present** | Immutable |
| `generations` | `created_at` | `TIMESTAMP` | `BaselineGenerationResponse.timestamp` | **Already Present** | Immutable |
| `generations` | `total_candidates` | `INTEGER` | `CandidateAggregationResult.total_candidates`| **Already Present** | Immutable |
| `generations` | `valid_candidates` | `INTEGER` | `CandidateAggregationResult.valid_candidates`| **Already Present** | Immutable |
| `generations` | `invalid_candidates`| `INTEGER` | Count of rejected sequences | **Already Present** | Immutable |
| `generations` | `selected_models` | `JSON` | `BaselineGenerationRequest.selected_models` | **Already Present** | Immutable |
| `generations` | `model_execution_statuses` | `JSON` | `BaselineGenerationResponse.model_summaries` | **Already Present** | Immutable |
| `generations` | `rejection_summary` | `JSON` | `CandidateAggregationResult.invalid_candidates`| **Already Present** | Immutable |
| `candidates` | `generation_id` | `VARCHAR(64)` | Parent generation foreign key | **Newly Proposed** | Immutable Composite PK |
| `candidates` | `candidate_id` | `VARCHAR(72)` | `CandidateRecord.candidate_id` | **Already Present** | Immutable Composite PK |
| `candidates` | `sequence` | `TEXT` | `CandidateRecord.sequence` | **Already Present** | Immutable |
| `candidates` | `sequence_length` | `INTEGER` | `CandidateRecord.sequence_length` | **Already Present** | Immutable |
| `candidates` | `sequence_sha256` | `VARCHAR(64)` | Cryptographic full digest | **Newly Proposed** | Immutable UK |
| `candidates` | `duplicate_status`| `BOOLEAN` | `CandidateRecord.duplicate_status` | **Already Present** | Mutable upon deduplication |
| `candidates` | `occurrence_count`| `INTEGER` | `CandidateRecord.occurrence_count` | **Already Present** | Mutable upon deduplication |
| `candidates` | `source_models` | `JSON` | `CandidateRecord.source_models` | **Already Present** | Mutable upon deduplication |
| `candidates` | `generation_types`| `JSON` | `CandidateRecord.generation_types` | **Already Present** | Mutable upon deduplication |
| `candidates` | `generation_provenance`| `JSON` | `CandidateRecord.generation_provenance` | **Already Present** | Mutable upon deduplication |
| `candidates` | `model_scores` | `JSON` | `CandidateRecord.model_scores` | **Already Present** | Mutable upon deduplication |
| `candidate_property_predictions` | `solubility_score` | `FLOAT` | `PropertyPredictionMetrics.solubility_score` | **Already Present** | Mutable |
| `candidate_property_predictions` | `solubility_version` | `INTEGER` | Optimistic concurrency version | **Newly Proposed** | Mutable (version++) |
| `candidate_property_predictions` | `solubility_is_mock` | `BOOLEAN` | Property-specific mock quarantine | **Newly Proposed** | Mutable |
| `candidate_property_predictions` | `thermostability_score` | `FLOAT` | `PropertyPredictionMetrics.thermostability_score`| **Already Present**| Mutable |
| `candidate_property_predictions` | `thermostability_version`| `INTEGER` | Optimistic concurrency version | **Newly Proposed** | Mutable (version++) |
| `candidate_property_predictions` | `thermostability_is_mock`| `BOOLEAN` | Property-specific mock quarantine | **Newly Proposed** | Mutable |
| `candidate_structure_predictions`| `prediction_id` | `VARCHAR(36)` | Unique prediction job ID | **Newly Proposed** | Immutable Primary Key |
| `candidate_structure_predictions`| `attempt_number` | `INTEGER` | Monotonic attempt counter | **Newly Proposed** | Immutable |
| `candidate_structure_predictions`| `status` | `VARCHAR(32)` | `pending`, `completed`, `failed` | **Already Present** | Mutable |
| `candidate_structure_predictions`| `output_structure_path` | `VARCHAR(512)`| Path to PDB structure artifact | **Already Present** | Mutable |
| `candidate_structural_metrics` | `evaluation_id` | `VARCHAR(36)` | Unique evaluation record ID | **Newly Proposed** | Immutable Primary Key |
| `candidate_structural_metrics` | `aligned_rmsd` | `FLOAT` | `StructuralEvaluationMetrics.aligned_rmsd` | **Already Present** | Immutable |
| `candidate_structural_metrics` | `fixed_alignment_tm_score` | `FLOAT` | Fixed-alignment TM-like score | **Already Present** | Immutable |
| `candidate_structural_metrics` | `alignment_length` | `INTEGER` | Count of evaluated pairs | **Already Present** | Immutable |
| `tmprot_exports` | `export_id` | `VARCHAR(36)` | Unique export batch ID | **Newly Proposed** | Immutable Primary Key |
| `tmprot_exports` | `idempotency_key` | `VARCHAR(128)`| Client request idempotency key | **Newly Proposed** | Immutable UK |
| `tmprot_exports` | `request_fingerprint` | `VARCHAR(64)` | Request payload SHA-256 hash | **Newly Proposed** | Immutable |
| `tmprot_exports` | `zip_sha256` | `VARCHAR(64)` | ZIP package SHA-256 checksum | **Newly Proposed** | Mutable on ready |
| `tmprot_exports` | `zip_size_bytes` | `BIGINT` | Size of ZIP in bytes | **Newly Proposed** | Mutable on ready |
| `tmprot_exports` | `status` | `VARCHAR(32)` | `pending`, `ready`, `failed`, `expired` | **Newly Proposed** | Mutable |

---

## 10. Definitive 30-Point Verification Test Matrix

All tests below are formally specified for implementation verification. **None of the proposed persistence tests are claimed to have passed yet.**

| Test ID | Test Category | Engine | Setup & Execution Scenario | Expected Assertions / Outcome | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `DUR-01` | Candidate Identity | SQLite & Postgres | Insert two distinct sequences sharing first 12 hex chars | Second candidate expands to `cand_{sha256[:16]}`; both persist; no foreign-key disruption | Proposed |
| `DUR-02` | Candidate Identity | SQLite & Postgres | Multi-generator deduplication: insert identical sequence from ProteinSolver and ProteinMPNN | Single row preserved; `occurrence_count = 2`; `duplicate_status = TRUE`; merged provenance JSON | Proposed |
| `DUR-03` | Candidate Identity | SQLite & Postgres | Collision on 16 hex chars: insert two sequences colliding at 16 chars | Second candidate expands to `cand_{sha256[:20]}`; deterministic resolution | Proposed |
| `DUR-04` | Candidate Identity | SQLite & Postgres | Full-digest collision tracker: provide two distinct sequences with simulated identical 64-char hash | Raises `CryptographicCollisionFatalError`; halts pipeline; zero corrupted rows | Proposed |
| `DUR-05` | Candidate Identity | SQLite & Postgres | Full-digest uniqueness constraint: insert duplicate sequence without deduplication | Database raises `IntegrityError` on `UNIQUE(generation_id, sequence_sha256)` | Proposed |
| `DUR-06` | Concurrency | SQLite & Postgres | Concurrent insertion: 4 threads insert overlapping candidate batches | Thread safe; all unique sequences stored; occurrence counts correctly reconciled | Proposed |
| `DUR-07` | Candidate Identity | SQLite & Postgres | Incremental insertion stability: insert candidate A, reference it, then insert colliding candidate B | Candidate A ID remains completely unchanged; Candidate B expands prefix; references intact | Proposed |
| `DUR-08` | Concurrency | SQLite & Postgres | Independent property updates: Thread A updates NetSolP while Thread B updates TmProt on same candidate | Both updates succeed; `solubility_version = 2`, `thermostability_version = 2`; no conflicts | Proposed |
| `DUR-09` | Concurrency | SQLite & Postgres | Competing same-property updates: Thread A and B update NetSolP with different scores simultaneously | First succeeds; second encounters version conflict and retries with backoff | Proposed |
| `DUR-10` | Concurrency | SQLite & Postgres | Candidate replacement concurrency: full candidate update while property prediction in progress | Scoped updates prevent property data clobbering | Proposed |
| `DUR-11` | Transaction Contract| SQLite & Postgres | Multi-candidate batch TmProt import where 99 succeed and 100th has invalid non-canonical sequence | Complete transaction rollback; database remains at pre-import state | Proposed |
| `DUR-12` | Transaction Contract| In-Memory | `InMemoryGenerationUnitOfWork` snapshot/rollback | State deep-copy snapshot restored on exception; identical rollback behavior | Proposed |
| `DUR-13` | Transaction Contract| SQLite & Postgres | Nested Unit of Work: service calls inner service that creates savepoint and rolls back | Inner rollback does not abort outer transaction; savepoint works correctly | Proposed |
| `DUR-14` | TmProt Lifecycle | SQLite & Postgres | Multiple exports per generation: trigger 3 separate exports for one generation | 3 distinct rows in `tmprot_exports` with distinct `export_id`s; all reference parent `generation_id` | Proposed |
| `DUR-15` | TmProt Lifecycle | SQLite & Postgres | Request idempotency: submit two export requests with identical key and fingerprint | Second request immediately returns existing `export_id` and artifact path without re-running | Proposed |
| `DUR-16` | TmProt Lifecycle | SQLite & Postgres | Idempotency conflict: submit same idempotency key with different generation payload | Rejected with HTTP 409 Conflict | Proposed |
| `DUR-17` | TmProt Lifecycle | SQLite & Postgres | Concurrent export requests: two workers submit export for same generation simultaneously | One acquires export lock; second awaits or receives completed export | Proposed |
| `DUR-18` | TmProt Lifecycle | SQLite & Postgres | Crash recovery: simulate crash where `.zip` exists on disk but DB is `pending` | Startup reconciliation marks export `ready` and reconciles metadata | Proposed |
| `DUR-19` | TmProt Lifecycle | SQLite & Postgres | Missing ZIP recovery: delete physical ZIP and request download | Semantic re-export regenerates valid ZIP with matching manifest content | Proposed |
| `DUR-20` | TmProt Lifecycle | SQLite & Postgres | Manifest tampering detection: corrupt `sequence_sha256` inside ZIP manifest and trigger import | Rejected with 400 Bad Request; zero database candidate modifications | Proposed |
| `DUR-21` | TmProt Lifecycle | SQLite & Postgres | Orphaned artifact reconciliation: unreferenced ZIP in export directory | Startup reconciliation quarantines orphaned file | Proposed |
| `DUR-22` | Structure Lifecycle | SQLite & Postgres | Structure prediction retries: ESMFold attempt 1 fails (OOM); attempt 2 succeeds | Two rows in `candidate_structure_predictions` (`attempt=1, failed`, `attempt=2, completed`) | Proposed |
| `DUR-23` | Structure Lifecycle | SQLite & Postgres | Multi-tool structure predictions: candidate predicted by both ESMFold and AlphaFold2 | Both attempts persist under separate rows with distinct `predictor_name`s | Proposed |
| `DUR-24` | Structure Lifecycle | SQLite & Postgres | Multiple evaluations per prediction: evaluate single prediction against 2 target chains | Two rows in `candidate_structural_metrics` referencing same `prediction_id` | Proposed |
| `DUR-25` | Structure Lifecycle | SQLite & Postgres | Composite FK integrity: attempt inserting evaluation with mismatched candidate ID | Database rejects insertion via composite foreign key | Proposed |
| `DUR-26` | Integrity | SQLite | Enforce referential integrity: attempt inserting candidate with non-existent `generation_id` | SQLite raises `IntegrityError` (validating `PRAGMA foreign_keys = ON`) | Proposed |
| `DUR-27` | Durability | File-backed SQLite | Complete process restart: generate baseline, kill process, spin up new service instance | Generation and all candidate property records fully recovered from disk | Proposed |
| `DUR-28` | Multi-Worker | File-backed SQLite | Multi-process worker test: 4 separate Python processes querying and updating via WAL mode | Zero database corruption; busy timeout prevents lock aborts | Proposed |
| `DUR-29` | Multi-DB | Postgres | PostgreSQL integration: execute core repository CRUD against live PostgreSQL instance | All migrations, composite keys, and transactions pass identically | Proposed |
| `DUR-30` | Regression | Environment | Execute active property and backend suites + full repo suite | Active: 306 passed, 3 skipped; Repo: 1,064 passed, 3 skipped | **Existing (Verified)** |

---

## 11. Implementation Milestone Sequence

```mermaid
flowchart TD
    M1[M1: Database Infrastructure & Configuration] --> M2[M2: Relational Models & Schemas]
    M2 --> M3[M3: Unit of Work & Repository Base]
    M3 --> M4[M4: SQLAlchemy Repositories]
    M4 --> M5[M5: GenerationService Integration]
    M5 --> M6[M6: PropertyService & TmProt Integration]
    M6 --> M7[M7: ColabService & EvaluationService Integration]
    M7 --> M8[M8: Concurrency & Full Regression Verification]
```

1. **Milestone 1: Database Infrastructure and Configuration**
   - Install `SQLAlchemy>=2.0.0` and `alembic>=1.13.0`.
   - Implement `backend/db/config.py` and `backend/db/session.py` with dialect-aware PRAGMA listeners.
2. **Milestone 2: Relational Models & Schemas**
   - Implement mapped SQLAlchemy 2.0 models for the 6 core tables with `candidate_id VARCHAR(72)`.
   - Setup Alembic initial revision `0001_initial_persistence_schema.py`.
3. **Milestone 3: Unit of Work & Repository Interfaces**
   - Implement `backend/repositories/base.py` and `backend/repositories/memory.py`.
   - Verify unit test `DUR-12`.
4. **Milestone 4: SQLAlchemy Repository Implementation**
   - Implement `backend/repositories/sqlalchemy_repo.py` supporting scoped updates and composite keys.
   - Run tests `DUR-01`, `DUR-02`, `DUR-03`, `DUR-24`, `DUR-25`, `DUR-26`.
5. **Milestone 5: GenerationService Integration**
   - Refactor `GenerationService` to inject `GenerationUnitOfWork`.
   - Run tests `DUR-06`, `DUR-27`, and `test_generation_api.py`.
6. **Milestone 6: PropertyService & TmProt Integration**
   - Refactor property prediction and batch export/import endpoints to use `PropertyRepository` and `ExportRepository`.
   - Run tests `DUR-08`, `DUR-09`, `DUR-11`, `DUR-14` through `DUR-21`.
7. **Milestone 7: ColabService & EvaluationService Integration**
   - Wire repository lookups into Colab structure prediction import and structural evaluation.
   - Run tests `DUR-22`, `DUR-23`.
8. **Milestone 8: Concurrency & Full Regression Verification**
   - Run multi-process concurrency tests (`DUR-28`).
   - Run full regression suites (`DUR-30`: 1,064 passed, 3 skipped, 0 failed).

---

## 12. Remaining Unresolved Decisions

1. **PostgreSQL Automated Testing in Local Windows CI:**
   - Workstation lacks a running PostgreSQL daemon. Automated testing in local dev runs against SQLite (in-memory and WAL file-backed). PostgreSQL test `DUR-29` is guarded by an environment check (`DATABASE_URL`).
2. **TmProt Artifact Retention Period:**
   - Default retention set to **7 days** (`expires_at = created_at + timedelta(days=7)`). Cleanup cron purges physical files and sets `status = 'expired'`.

---

## 13. Final Implementation Readiness Verdict

```
PERSISTENCE DESIGN VERIFIED — READY FOR IMPLEMENTATION
```
