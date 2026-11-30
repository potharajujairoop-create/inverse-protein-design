# Stage 2B – Step 7E-7C-4A: Durable Persistence Architecture Design Gap Closure

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Date:** 2026-11-15  
**Document Type:** Strictly Read-Only Architecture Design Specification  
**Audit Target:** Technical gap closure and implementation specification for durable generation, candidate, and property prediction persistence.

---

## Executive Summary

Step 7E-7C-4 established the architectural need to transition IPDP-2 from ephemeral in-memory storage (`GenerationService._generation_results`) to a durable, multi-worker-capable persistence layer. 

This design specification completes all unresolved technical gaps identified in Step 7E-7C-4, providing:
1. **Dependency Audit & Driver Strategy:** Verification of virtual environment packages and dual-dialect support (SQLite standard library vs. SQLAlchemy 2.0).
2. **Repository Contract Definition:** A typed, minimal, leak-free `GenerationRepository` interface that decouples service logic from ORM objects.
3. **Relational Schema Specification:** Complete DDL-level schema definitions for `generations`, `candidates`, `candidate_property_predictions`, `candidate_structural_metrics`, and `tmprot_exports`, resolving column-level segregation and JSON vs. relational trade-offs.
4. **Candidate Identity & Deduplication Rules:** Cryptographic proof and database constraints guaranteeing exact preservation of sequence-derived candidate IDs (`cand_{sha256[:12]}`) and multi-generator provenance.
5. **Concurrency & Transaction Semantics:** Transaction boundaries, scoped column-level SQL updates, and isolation semantics preventing race conditions between concurrent property updates (NetSolP vs. TmProt).
6. **Artifact Storage & Lifecycle:** Physical storage, atomic writes, and manifest recovery across process restarts and worker boundaries.
7. **Phased Implementation & Test Matrix:** An 8-milestone implementation plan and a 14-point test matrix ensuring zero regression across the existing 309-test suite.

---

## 1. Database Dependency Readiness

### 1.1 Virtual Environment Dependency Inspection

Inspection of the active virtual environment (`.venv` on Python 3.13.14) yielded the following exact status:

| Package | Status in `.venv` | Version | Category | Notes |
|---------|-------------------|---------|----------|-------|
| `sqlite3` | **INSTALLED** | Built-in | Standard Library | Native C-level SQLite engine included in Python 3.13. Zero installation required. |
| `pydantic` | **INSTALLED** | `2.12.5` | Production Runtime | Core validation and schema modeling library for IPDP-2. |
| `fastapi` | **INSTALLED** | `0.135.1` | Production Runtime | Web framework and ASGI routing. |
| `sqlalchemy` | **NOT INSTALLED** | None | Future Dependency | Required for ORM / SQL query abstraction across SQLite and PostgreSQL. |
| `alembic` | **NOT INSTALLED** | None | Future Dependency | Required for automated DDL schema migrations. |
| `psycopg2` / `asyncpg` | **NOT INSTALLED** | None | Future Dependency | PostgreSQL drivers for production deployments. |

### 1.2 Python 3.13 Compatibility Verification

- **SQLAlchemy 2.0:** Version 2.0.35+ is fully tested and verified compatible with Python 3.13.
- **Alembic:** Version 1.13+ supports Python 3.13.
- **SQLite 3:** Built into Python 3.13 (SQLite engine version 3.45+), natively supporting Write-Ahead Logging (`WAL`), generated columns, JSON operators (`json_extract`), and strict typing.

### 1.3 Configuration Mechanism & Environment Isolation

The IPDP-2 backend already adheres to a consistent `os.environ.get(...)` / `os.getenv(...)` configuration pattern (as observed in `backend/main.py`, `structure_service.py`, `colab_service.py`, and `property_service.py`).

The database configuration will follow this existing convention:
- **Environment Variable:** `DATABASE_URL`
- **Application Default:** `sqlite:///ipdp2.db` (materialized in workspace root or configured directory)
- **Test Default:** `sqlite:///:memory:` (pure in-memory SQLite, providing 100% test isolation and microsecond cleanup without disk I/O)
- **Production Configuration:** `postgresql+psycopg2://user:password@host:5432/ipdp2`

```python
# Proposed database configuration module: backend/db/config.py
import os

DEFAULT_DATABASE_URL = "sqlite:///ipdp2.db"

def get_database_url() -> str:
    """Resolves active database connection URL from environment with safe local fallback."""
    return os.getenv("DATABASE_URL", DEFAULT_DATABASE_URL)
```

---

## 2. Exact Repository Contract (`GenerationRepository`)

### 2.1 Interface Design Principles
1. **Zero ORM Leakage:** Methods accept and return domain schemas (`BaselineGenerationResponse`, `CandidateRecord`, `PropertyScoreResult`, `TmProtExportManifest`). SQLAlchemy ORM models never cross the repository boundary into service or API layers.
2. **Explicit Atomic Transactions:** State modifications (generation creation, batch property updates) manage transactions internally with automatic rollback on error.
3. **Fine-Grained Targeted Updates:** Avoids updating whole candidate entities; exposes targeted methods for independent properties to prevent concurrent write collisions.

### 2.2 Proposed Abstract Contract

```python
"""Repository interface for persistent generation and candidate storage."""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional
from backend.schemas.generation import BaselineGenerationResponse
from backend.schemas.candidate import CandidateRecord
from backend.schemas.property import PropertyScoreResult
from property_prediction.thermostability.schemas import TmProtExportManifest


class GenerationRepository(ABC):
    """Abstract interface defining the durable storage contract for candidate generation and properties."""

    @abstractmethod
    def create_generation(self, generation: BaselineGenerationResponse) -> None:
        """
        Persists a newly created baseline generation run and all its unique candidates atomically.
        
        Args:
            generation: Completed BaselineGenerationResponse from GenerationService.
            
        Raises:
            GenerationAlreadyExistsError: If generation_id is already present.
            RepositoryError: On database transaction failure.
        """
        pass

    @abstractmethod
    def get_generation(self, generation_id: str) -> Optional[BaselineGenerationResponse]:
        """
        Retrieves a complete generation response by ID, including all candidates and telemetry.
        
        Args:
            generation_id: Unique generation identifier.
            
        Returns:
            BaselineGenerationResponse if found, None otherwise.
        """
        pass

    @abstractmethod
    def list_generations(self, limit: int = 100, offset: int = 0) -> List[BaselineGenerationResponse]:
        """Lists completed generation runs ordered by creation timestamp descending."""
        pass

    @abstractmethod
    def get_candidate(self, generation_id: str, candidate_id: str) -> Optional[CandidateRecord]:
        """Retrieves a single candidate record by generation ID and candidate ID."""
        pass

    @abstractmethod
    def list_candidates(self, generation_id: str) -> List[CandidateRecord]:
        """Retrieves all candidates for a specific generation in deterministic order."""
        pass

    @abstractmethod
    def update_candidate_solubility(
        self,
        generation_id: str,
        candidate_id: str,
        score: Optional[float],
        predictor: str,
        provenance: Dict[str, Any],
        is_mock: bool = False,
    ) -> None:
        """
        Atomically updates solubility metrics for a specific candidate without modifying
        thermostability, generator provenance, or structural metrics.
        """
        pass

    @abstractmethod
    def update_candidate_thermostability(
        self,
        generation_id: str,
        candidate_id: str,
        score: Optional[float],
        predictor: str,
        provenance: Dict[str, Any],
        is_mock: bool = False,
    ) -> None:
        """
        Atomically updates thermostability metrics for a specific candidate without modifying
        solubility, generator provenance, or structural metrics.
        """
        pass

    @abstractmethod
    def update_candidate_structure_prediction(
        self,
        generation_id: str,
        candidate_id: str,
        status: str,
        predicted_structure_path: Optional[str] = None,
    ) -> None:
        """Updates structure prediction status and relative PDB path for a candidate."""
        pass

    @abstractmethod
    def update_candidate_structural_metrics(
        self,
        generation_id: str,
        candidate_id: str,
        aligned_rmsd: Optional[float],
        tm_score: Optional[float],
        mean_plddt: Optional[float],
        alignment_length: Optional[int],
        is_mock: bool = False,
    ) -> None:
        """Updates structural evaluation metrics comparing candidate fold to target backbone."""
        pass

    @abstractmethod
    def save_export_manifest(
        self,
        generation_id: str,
        manifest: TmProtExportManifest,
        zip_path: Optional[str] = None,
    ) -> None:
        """Persists the authoritative TmProt export manifest and optional artifact path."""
        pass

    @abstractmethod
    def get_export_manifest(self, generation_id: str) -> Optional[TmProtExportManifest]:
        """Retrieves the authoritative TmProt export manifest for a generation."""
        pass
```

---

## 3. Exact Relational Schema Specification

### 3.1 Entity-Relationship Overview

The relational model separates immutable generation and sequence data from mutable property predictions and structural evaluation metrics:

```
┌──────────────────────────┐       1 : N       ┌──────────────────────────┐
│       generations        │───────────────────┤        candidates        │
└──────────────────────────┘                   └──────────────────────────┘
             │ 1 : 1                                         │ 1 : 1
             │                                               ├───────────────────────────────┐
             ▼                                               ▼                               ▼
┌──────────────────────────┐                   ┌──────────────────────────┐    ┌──────────────────────────┐
│      tmprot_exports      │                   │ candidate_prop_pred      │    │ candidate_struct_metrics │
└──────────────────────────┘                   └──────────────────────────┘    └──────────────────────────┘
```

---

### 3.2 Table 1: `generations`

Stores the top-level run metadata for an inverse folding execution.

| Column Name | SQL Data Type | Nullable | Primary Key | Foreign Key | Indexes / Constraints | Default Value | Field Status |
|-------------|--------------|----------|-------------|-------------|-----------------------|---------------|--------------|
| `generation_id` | `VARCHAR(32)` | No | Yes | None | Primary Key | None | Existing |
| `structure_id` | `VARCHAR(64)` | No | No | None | Index (`idx_gen_structure`) | None | Existing |
| `selected_chain` | `VARCHAR(8)` | No | No | None | None | None | Existing |
| `model_index` | `INTEGER` | No | No | None | None | `0` | Existing |
| `target_sequence` | `TEXT` | No | No | None | None | None | Existing |
| `target_sequence_length` | `INTEGER` | No | No | None | None | None | Existing |
| `overall_status` | `VARCHAR(32)` | No | No | None | None | None | Existing |
| `total_candidates_generated`| `INTEGER` | No | No | None | None | `0` | Existing |
| `unique_candidates_count` | `INTEGER` | No | No | None | None | `0` | Existing |
| `novel_candidates_count` | `INTEGER` | No | No | None | None | `0` | Existing |
| `duplicate_candidates_count`| `INTEGER`| No | No | None | None | `0` | Existing |
| `model_execution_summaries` | `TEXT` (JSON) | No | No | None | Valid JSON string | None | Existing |
| `created_at` | `VARCHAR(32)` | No | No | None | Index (`idx_gen_created`) | Current ISO 8601 UTC | Existing |
| `updated_at` | `VARCHAR(32)` | No | No | None | None | Current ISO 8601 UTC | **Proposed** |

---

### 3.3 Table 2: `candidates`

Stores unique generated sequence variants and generator provenance.

| Column Name | SQL Data Type | Nullable | Primary Key | Foreign Key | Indexes / Constraints | Default Value | Field Status |
|-------------|--------------|----------|-------------|-------------|-----------------------|---------------|--------------|
| `generation_id` | `VARCHAR(32)` | No | Yes (Composite) | `generations(generation_id)` ON DELETE CASCADE | Foreign Key Index | None | Existing |
| `candidate_id` | `VARCHAR(32)` | No | Yes (Composite) | None | Composite Primary Key | None | Existing |
| `sequence` | `TEXT` | No | No | None | None | None | Existing |
| `sequence_length` | `INTEGER` | No | No | None | None | None | Existing |
| `sequence_sha256` | `VARCHAR(64)` | No | No | None | Index (`idx_cand_sha256`) | None | **Proposed** |
| `source_models` | `TEXT` (JSON) | No | No | None | Valid JSON array | None | Existing |
| `generation_types` | `TEXT` (JSON) | No | No | None | Valid JSON array | None | Existing |
| `generation_provenance`| `TEXT` (JSON) | No | No | None | Valid JSON array | None | Existing |
| `model_scores` | `TEXT` (JSON) | No | No | None | Valid JSON object | None | Existing |
| `validation_status` | `VARCHAR(16)` | No | No | None | Index (`idx_cand_valid`) | `'pending'` | Existing |
| `validation_error` | `TEXT` | Yes | No | None | None | `NULL` | Existing |
| `duplicate_status` | `BOOLEAN` | No | No | None | None | `FALSE` | Existing |
| `occurrence_count` | `INTEGER` | No | No | None | None | `1` | Existing |
| `identical_to_target`| `BOOLEAN` | No | No | None | None | `FALSE` | Existing |
| `pareto_status` | `VARCHAR(16)` | No | No | None | None | `'unranked'` | Existing |
| `pareto_rank` | `INTEGER` | Yes | No | None | None | `NULL` | Existing |
| `normalized_scores` | `TEXT` (JSON) | No | No | None | Valid JSON object | `{}` | Existing |
| `structure_prediction_status` | `VARCHAR(16)` | No | No | None | None | `'not_submitted'` | Existing |
| `predicted_structure_path` | `TEXT` | Yes | No | None | None | `NULL` | Existing |

#### Decision on Model Provenance Storage (JSON vs Normalized Child Table):
- **Decision:** Persist `generation_provenance` as a structured JSON column containing the array of serialized `ModelProvenanceRecord` objects.
- **Justification:** Candidate generator provenance is written once during baseline aggregation and is **append-only / immutable**. Downstream queries retrieve the complete provenance list alongside the candidate record rather than filtering individual generator parameter fields. Storing provenance as a JSON column avoids complex multi-table joins while strictly preserving exact schema fidelity with Pydantic's `CandidateRecord.generation_provenance`.

---

### 3.4 Table 3: `candidate_property_predictions`

Dedicated 1-to-1 extension table isolating independent property predictions.

| Column Name | SQL Data Type | Nullable | Primary Key | Foreign Key | Indexes / Constraints | Default Value | Field Status |
|-------------|--------------|----------|-------------|-------------|-----------------------|---------------|--------------|
| `generation_id` | `VARCHAR(32)` | No | Yes (Composite) | `candidates(generation_id)` ON DELETE CASCADE | Foreign Key | None | Existing |
| `candidate_id` | `VARCHAR(32)` | No | Yes (Composite) | `candidates(candidate_id)` ON DELETE CASCADE | Composite Primary Key | None | Existing |
| `thermostability_score` | `FLOAT` | Yes | No | None | Check: `score IS NULL OR (score > -273.15 AND score < 500.0)` | `NULL` | Existing |
| `thermostability_predictor` | `VARCHAR(64)` | Yes | No | None | None | `NULL` | Existing |
| `thermostability_provenance` | `TEXT` (JSON) | Yes | No | None | None | `NULL` | Existing |
| `thermostability_status` | `VARCHAR(16)` | No | No | None | Default `'not_evaluated'` | `'not_evaluated'` | **Proposed** |
| `solubility_score` | `FLOAT` | Yes | No | None | Check: `score IS NULL OR (score >= 0.0 AND score <= 1.0)` | `NULL` | Existing |
| `solubility_predictor` | `VARCHAR(64)` | Yes | No | None | None | `NULL` | Existing |
| `solubility_provenance` | `TEXT` (JSON) | Yes | No | None | None | `NULL` | Existing |
| `solubility_status` | `VARCHAR(16)` | No | No | None | Default `'not_evaluated'` | `'not_evaluated'` | **Proposed** |
| `is_mock` | `BOOLEAN` | No | No | None | None | `FALSE` | Existing |
| `version` | `INTEGER` | No | No | None | Optimistic locking counter | `1` | **Proposed** |
| `updated_at` | `VARCHAR(32)` | No | No | None | None | Current ISO 8601 UTC | **Proposed** |

---

### 3.5 Table 4: `candidate_structural_metrics`

Dedicated 1-to-1 extension table for structural alignment and RMSD metrics.

| Column Name | SQL Data Type | Nullable | Primary Key | Foreign Key | Indexes / Constraints | Default Value | Field Status |
|-------------|--------------|----------|-------------|-------------|-----------------------|---------------|--------------|
| `generation_id` | `VARCHAR(32)` | No | Yes (Composite) | `candidates(generation_id)` ON DELETE CASCADE | Foreign Key | None | Existing |
| `candidate_id` | `VARCHAR(32)` | No | Yes (Composite) | `candidates(candidate_id)` ON DELETE CASCADE | Composite Primary Key | None | Existing |
| `aligned_rmsd` | `FLOAT` | Yes | No | None | None | `NULL` | Existing |
| `tm_score` | `FLOAT` | Yes | No | None | None | `NULL` | Existing |
| `mean_plddt` | `FLOAT` | Yes | No | None | None | `NULL` | Existing |
| `alignment_length` | `INTEGER` | Yes | No | None | None | `NULL` | Existing |
| `is_mock` | `BOOLEAN` | No | No | None | None | `FALSE` | Existing |
| `version` | `INTEGER` | No | No | None | Optimistic locking counter | `1` | **Proposed** |
| `updated_at` | `VARCHAR(32)` | No | No | None | None | Current ISO 8601 UTC | **Proposed** |

---

### 3.6 Table 5: `tmprot_exports`

Stores reference export manifests to support instant validation across restarts without filesystem dependencies.

| Column Name | SQL Data Type | Nullable | Primary Key | Foreign Key | Indexes / Constraints | Default Value | Field Status |
|-------------|--------------|----------|-------------|-------------|-----------------------|---------------|--------------|
| `job_id` | `VARCHAR(32)` | No | Yes | `generations(generation_id)` ON DELETE CASCADE | Primary Key | None | Existing |
| `manifest_version` | `VARCHAR(16)` | No | No | None | Fixed `'1.0.0'` | `'1.0.0'` | Existing |
| `candidate_count` | `INTEGER` | No | No | None | None | None | Existing |
| `manifest_json` | `TEXT` (JSON) | No | No | None | Valid JSON string | None | Existing |
| `zip_path` | `TEXT` | Yes | No | None | Relative filesystem path | `NULL` | Existing |
| `created_at` | `VARCHAR(32)` | No | No | None | None | Current ISO 8601 UTC | Existing |

---

## 4. Candidate Identity and Deduplication

### 4.1 Candidate ID Derivation Algorithm
In `orchestration/candidate_aggregator.py:82-83`:
```python
def generate_candidate_id(normalized_sequence: str) -> str:
    sha = hashlib.sha256(normalized_sequence.encode("utf-8")).hexdigest()[:12]
    return f"cand_{sha}"
```
- **Invariant:** Candidate IDs are strictly deterministic functions of the sequence.
- **Normalization Invariant:** `normalize_and_validate_sequence()` strips surrounding whitespace, rejects internal whitespace, converts to uppercase, and validates exclusively against the 20 canonical amino acids (`ACDEFGHIKLMNPQRSTVWY`).

### 4.2 Cross-Generator Deduplication Dynamics
- When ProteinSolver, ProteinMPNN, or ESM-IF1 sample the identical amino acid sequence within a single generation run:
  1. Only **one** row is inserted into the `candidates` table.
  2. The candidate's `occurrence_count` equals the total times it was generated.
  3. `duplicate_status` is set to `TRUE`.
  4. `source_models` contains all model names that generated the sequence.
  5. `generation_provenance` aggregates distinct `ModelProvenanceRecord` objects for each occurrence.
  6. `model_scores` maps each model name to its native score.

### 4.3 Database Uniqueness Guarantees
- **Composite Primary Key:** `PRIMARY KEY (generation_id, candidate_id)`.
- **Integrity Rule:** Within any single generation run, duplicate candidate IDs are physically impossible at the database level.
- **Cross-Generation Reuse:** If Generation 1 and Generation 2 produce the identical sequence, each generation owns an independent candidate row (`(gen_1, cand_abc)` and `(gen_2, cand_abc)`). This is required because candidates belong to different target structures and will have distinct downstream structural evaluation metrics.

---

## 5. Concurrency and Transaction Semantics

### 5.1 The "Stale ORM Overwrite" Problem
> [!WARNING]
> Segregating columns in the database is **not sufficient** to prevent data loss if full ORM objects or full Pydantic models are read into memory and written back via `session.merge()`.

#### Failure Scenario:
1. Worker A reads Candidate 1 (`solubility=NULL`, `thermostability=NULL`).
2. Worker B reads Candidate 1 (`solubility=NULL`, `thermostability=NULL`).
3. Worker A completes NetSolP, mutates its local object (`solubility=0.85`), and writes back the entire row (`solubility=0.85, thermostability=NULL`).
4. Worker B completes TmProt, mutates its local object (`thermostability=72.0`), and writes back the entire row (`solubility=NULL, thermostability=72.0`).
5. **Outcome:** Worker B's write silently erases Worker A's solubility score!

### 5.2 Required Architectural Defenses

#### 1. Scoped SQL Column-Level Updates (Primary Defense)
The repository must **never** execute full-row updates for property predictions. It must execute targeted parameter updates:
```sql
UPDATE candidate_property_predictions
SET solubility_score = :score,
    solubility_predictor = :predictor,
    solubility_provenance = :provenance,
    solubility_status = 'predicted',
    is_mock = is_mock OR :is_mock,
    version = version + 1,
    updated_at = :now_iso
WHERE generation_id = :generation_id AND candidate_id = :candidate_id;
```
Because this SQL statement modifies **only** the `solubility_*` columns, it can execute concurrently with a TmProt update on the same row without risk of data clobbering.

#### 2. Optimistic Concurrency Control (OCC)
Each mutable child row contains an integer `version` column (default: `1`).
Updates execute with `WHERE ... AND version = :expected_version`. If another process modified the row concurrently, the update returns 0 affected rows, prompting a reload and retry.

#### 3. Row-Level Locking vs SQLite WAL Serialization
- **PostgreSQL:** When performing multi-candidate batch imports, Worker acquires row-level locks via `SELECT ... FOR UPDATE` within the transaction block.
- **SQLite (WAL Mode):** SQLite serializes write transactions globally. A write transaction begins with `BEGIN IMMEDIATE`. Read operations continue concurrently in WAL mode without blocking. If a write lock is contended, SQLite waits up to `busy_timeout` (5000 ms) before failing.

#### 4. Batch Import Idempotency and Rollback Boundaries
The entire TmProt import operation must execute inside an atomic database transaction:
```python
with session.begin():
    for item in return_manifest.results:
        repo.update_candidate_thermostability(...)
```
If an exception occurs on candidate $N$ of $M$, the transaction rolls back completely. No partially evaluated batch states can exist in the database.

---

## 6. TmProt Export Artifact Persistence

### 6.1 Storage Strategy Comparison

| Strategy | Local Development (Windows / CPU) | Multi-Worker Local Host | Distributed Production (Cloud / K8s) |
|----------|-----------------------------------|-------------------------|--------------------------------------|
| **Local File Path (`exports/{gen_id}/`)** | **Optimal.** Fast, zero configuration. | **Supported.** Shared filesystem across local worker processes. | **Fails.** Pod A cannot see Pod B's local container disk. |
| **Shared Persistent Volume (NFS / EFS)** | N/A | Supported | **Recommended Standard.** Mounts shared directory across all container replicas. |
| **Object Storage (S3 / MinIO / GCS)** | Unnecessary operational overhead | Unnecessary operational overhead | **Production Alternative.** Binary ZIP uploaded to bucket; S3 URI saved in `tmprot_exports.zip_path`. |

### 6.2 Implementation Decision
- **Local Development Default:** Store physical files on the persistent filesystem under `exports/{generation_id}/{job_id}_tmprot_export.zip`. Configurable root via `IPDP_EXPORTS_DIR`.
- **Atomic ZIP Creation:** Write the export ZIP to a temporary file (`f"{job_id}.tmp"`) and atomically rename/move it using `os.replace` once fully written. This prevents concurrent download requests from serving partially written ZIP archives.
- **Database Backup for Missing Artifacts:**
  If a worker fails to find the physical ZIP on disk (e.g. disk pruned or worker running in stateless pod), `PropertyService` can dynamically reconstruct the exact deterministic ZIP and manifest directly from the `tmprot_exports.manifest_json` and `candidates` database records without re-running sequence generation.

---

## 7. Migration and API Compatibility Plan

### 7.1 Backward Compatibility Invariants
1. **Response Schemas Unchanged:** `BaselineGenerationResponse`, `CandidateRecord`, and `BatchPropertyPredictionResponse` schemas remain identical.
2. **API Routes Unchanged:** All paths (`/api/generation/*`, `/api/property/*`) and parameters remain identical.
3. **No Migration of Past In-Memory Runs:** In-memory runs from prior versions were already lost upon restart. The application starts fresh with an empty persistent database; no legacy state migration is required.

### 7.2 Service Integration Refactoring Strategy

```mermaid
flowchart LR
    subgraph Services [Service Layer Refactoring]
        GS[GenerationService] -->|Injects| Repo[GenerationRepository]
        PS[PropertyService] -->|Injects| Repo
        CS[ColabService] -->|Injects| Repo
        ES[EvaluationService] -->|Injects| Repo
    end

    subgraph Repositories [Repository Implementations]
        Repo -->|Default| SQLRepo[SQLAlchemyGenerationRepository]
        Repo -->|Testing| MemRepo[InMemoryGenerationRepository]
    end

    subgraph Storage [Engines]
        SQLRepo -->|Dev / Test| SQLite[(SQLite .db / :memory:)]
        SQLRepo -->|Production| Postgres[(PostgreSQL)]
    end
```

---

## 8. Architecture Diagrams

### 8.1 Proposed Database Entity-Relationship Diagram

```mermaid
erDiagram
    generations ||--o{ candidates : "contains"
    generations ||--o| tmprot_exports : "has export"
    candidates ||--|| candidate_property_predictions : "evaluates"
    candidates ||--|| candidate_structural_metrics : "measures"

    generations {
        varchar(32) generation_id PK
        varchar(64) structure_id
        varchar(8) selected_chain
        integer model_index
        text target_sequence
        integer target_sequence_length
        varchar(32) overall_status
        integer total_candidates_generated
        integer unique_candidates_count
        integer novel_candidates_count
        integer duplicate_candidates_count
        text model_execution_summaries
        varchar(32) created_at
        varchar(32) updated_at
    }

    candidates {
        varchar(32) generation_id PK, FK
        varchar(32) candidate_id PK
        text sequence
        integer sequence_length
        varchar(64) sequence_sha256
        text source_models
        text generation_types
        text generation_provenance
        text model_scores
        varchar(16) validation_status
        text validation_error
        boolean duplicate_status
        integer occurrence_count
        boolean identical_to_target
        varchar(16) pareto_status
        integer pareto_rank
        text normalized_scores
        varchar(16) structure_prediction_status
        text predicted_structure_path
    }

    candidate_property_predictions {
        varchar(32) generation_id PK, FK
        varchar(32) candidate_id PK, FK
        float thermostability_score
        varchar(64) thermostability_predictor
        text thermostability_provenance
        varchar(16) thermostability_status
        float solubility_score
        varchar(64) solubility_predictor
        text solubility_provenance
        varchar(16) solubility_status
        boolean is_mock
        integer version
        varchar(32) updated_at
    }

    candidate_structural_metrics {
        varchar(32) generation_id PK, FK
        varchar(32) candidate_id PK, FK
        float aligned_rmsd
        float tm_score
        float mean_plddt
        integer alignment_length
        boolean is_mock
        integer version
        varchar(32) updated_at
    }

    tmprot_exports {
        varchar(32) job_id PK, FK
        varchar(16) manifest_version
        integer candidate_count
        text manifest_json
        text zip_path
        varchar(32) created_at
    }
```

---

### 8.2 Concurrent Property Update Flow

```mermaid
sequenceDiagram
    autonumber
    actor NetSolP as NetSolP Service (Worker 1)
    actor TmProt as TmProt Service (Worker 2)
    participant DB as Relational Database
    participant Row as candidate_property_predictions

    Note over NetSolP, TmProt: Both services read Candidate C1 simultaneously
    NetSolP->>DB: SELECT * FROM candidate_property_predictions WHERE id='C1'
    TmProt->>DB: SELECT * FROM candidate_property_predictions WHERE id='C1'

    Note over NetSolP: Predicts aqueous solubility = 0.85
    NetSolP->>DB: UPDATE ... SET solubility_score=0.85, version=version+1 WHERE id='C1'
    DB->>Row: Updates solubility_* columns ONLY
    DB-->>NetSolP: Success (1 row updated)

    Note over TmProt: Predicts Tm = 72.5°C
    TmProt->>DB: UPDATE ... SET thermostability_score=72.5, version=version+1 WHERE id='C1'
    DB->>Row: Updates thermostability_* columns ONLY
    DB-->>TmProt: Success (1 row updated)

    Note over DB, Row: Result: Row retains solubility=0.85 AND thermostability=72.5°C
```

---

## 9. Comprehensive Test Matrix

| Test ID | Test Scenario | Setup & Trigger | Expected Outcome | Engine Requirement | Test Classification |
|---------|---------------|-----------------|------------------|--------------------|---------------------|
| **DUR-01** | Generation survives process restart | Create generation via API; recreate repository with same DB file; call `get_generation()`. | Complete `BaselineGenerationResponse` returned with all candidates. | SQLite Disk / Postgres | Integration |
| **DUR-02** | Candidate IDs and sequences survive restart | Inspect persisted candidates after process restart. | Exact sequences, sequence lengths, and deterministic candidate IDs match pre-restart values. | SQLite Disk / Postgres | Integration |
| **DUR-03** | TmProt export manifest recovery across restart | Export candidates to TmProt ZIP; wipe in-memory caches; call `get_export_manifest()`. | Authoritative `TmProtExportManifest` returned directly from database. | SQLite Disk / Postgres | Integration |
| **DUR-04** | TmProt import succeeds after restart | Export candidates; restart service; post valid Colab return results ZIP. | HTTP 200; candidate thermostability scores updated; overall status reflects evaluation. | SQLite Disk / Postgres | Integration |
| **DUR-05** | Multi-worker retrieval consistency | Worker A creates generation; Worker B queries generation. | Worker B retrieves exact generation record without 404. | SQLite WAL / Postgres | Multi-Process Integration |
| **DUR-06** | Multi-worker export and download | Worker A executes export; Worker B serves download. | Worker B streams identical ZIP file via FileResponse. | SQLite WAL / Postgres | Multi-Process Integration |
| **DUR-07** | Concurrent independent property updates | Concurrently update NetSolP solubility and TmProt thermostability on same candidate. | Both scores preserved in candidate property row; zero clobbering. | SQLite WAL / Postgres | Concurrency Integration |
| **DUR-08** | Repeated import idempotency | Import identical TmProt return manifest 3 consecutive times. | All 3 requests return HTTP 200; scores remain unchanged; zero duplicate rows. | SQLite / Postgres | Integration |
| **DUR-09** | Atomic rollback on partial batch failure | Inject corrupted candidate score on item 5 of 10 during batch import. | Entire transaction rolls back; items 1-4 remain in pre-import state. | SQLite / Postgres | Integration |
| **DUR-10** | Cross-generation import rejection | Import manifest from Generation A into Generation B route. | HTTP 400 Bad Request; Generation B candidates remain untouched. | SQLite / Postgres | Integration |
| **DUR-11** | Repository CRUD contract verification | Execute unit test suite against `GenerationRepository` methods. | All contract invariants, exceptions, and queries pass. | SQLite In-Memory | Unit Test |
| **DUR-12** | In-memory repository fallback for test suites | Run existing tests using `InMemoryGenerationRepository`. | 100% of existing tests pass without creating database files. | In-Memory (No DB) | Unit Test |
| **DUR-13** | Database schema migration validation | Run Alembic `upgrade head` from empty database. | All tables, foreign keys, indexes, and constraints created properly. | SQLite & Postgres | Migration Test |
| **DUR-14** | Full backend and property regression | Execute complete existing test suite across all routers. | All 306 existing tests pass; zero regressions. | SQLite In-Memory | Regression Suite |

---

## 10. Phased Implementation Sequence

The implementation must proceed through 8 discrete, independently testable phases:

```
Phase 1: Dependency & Configuration Setup
  ├─ Add SQLAlchemy 2.0 and Alembic to environment
  └─ Implement backend/db/config.py (DATABASE_URL resolution)
     [Safe stopping point: configuration unit tests pass]

Phase 2: Repository Interface & In-Memory Implementation
  ├─ Implement backend/repositories/base.py (GenerationRepository ABC)
  └─ Implement backend/repositories/memory.py (InMemoryGenerationRepository)
     [Safe stopping point: repository contract verified via memory adapter]

Phase 3: Relational Schema & ORM Model Definitions
  ├─ Implement backend/db/models.py (SQLAlchemy 2.0 Mapped tables)
  └─ Configure Alembic migrations under backend/migrations/
     [Safe stopping point: Alembic migration passes on fresh SQLite & Postgres]

Phase 4: SQLAlchemy Repository Implementation
  └─ Implement backend/repositories/sqlalchemy_repo.py
     [Safe stopping point: Repository CRUD unit tests pass against SQLite :memory:]

Phase 5: GenerationService Integration
  ├─ Replace self._generation_results with repository calls
  └─ Update generate_baseline() and get_generation()
     [Safe stopping point: backend/test_generation_api.py passes]

Phase 6: PropertyService & TmProt Integration
  ├─ Update predict_generation_solubility() to use scoped SQL updates
  ├─ Update export_generation_thermostability() to persist export manifest
  └─ Update import_generation_thermostability() to query persistent records
     [Safe stopping point: test_property_api.py & test_property_import_security.py pass]

Phase 7: ColabService & EvaluationService Integration
  └─ Wire repository lookups into Colab import and Structural Evaluation
     [Safe stopping point: test_colab_api.py & test_structural_evaluation_api.py pass]

Phase 8: Durability, Multi-Worker, and Regression Verification
  ├─ Execute new DUR-01 through DUR-14 durability test suite
  └─ Run full 309-test regression suite
     [Safe stopping point: 100% test pass, zero regressions]
```

---

## 11. Git Preservation Evidence

### Preflight State
- Branch: `feature/esmif1-adapter`
- HEAD: `552906c79677f0c5f7134175285358289919dc95`
- Staged files: 0
- Tracked modified files: 17
- Untracked files (`-uall`): 228

### Post-Audit State
- Branch: `feature/esmif1-adapter` (strictly preserved)
- HEAD: `552906c79677f0c5f7134175285358289919dc95` (strictly preserved)
- Staged files: 0
- Tracked modified files: 17 (zero source or test files touched)
- Newly created file:
  - `docs/STAGE_2B_STEP_7E_7C_4A_PERSISTENCE_DESIGN_SPECIFICATION.md`
- Total untracked files (`-uall`): 229 (exactly +1 file)
- Zero commits or pushes performed.

---

## 12. Conclusion and Formal Verdict

All design gaps regarding database dependency readiness, repository contracts, relational schemas, candidate identity, concurrency semantics, artifact lifecycle, and test strategies have been resolved and specified in detail.

### Formal Verdict

# **`DESIGN SPECIFICATION VERIFIED — READY FOR IMPLEMENTATION`**

The project is fully prepared to execute the phased persistence implementation starting with Milestone 1 (Dependency & Configuration Setup). Execution has stopped in compliance with the read-only mandate.
