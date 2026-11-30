# Stage 2B – Step 7E-7C-4: Durable Generation and Candidate Persistence Architecture Discovery Audit

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Audit Date:** 2026-11-15  
**Audit Scope:** Strictly Read-Only Architecture Discovery and Persistence Specification  

---

## Executive Summary

The IPDP-2 inverse protein design pipeline currently relies on in-memory storage (`GenerationService._generation_results: Dict[str, BaselineGenerationResponse]`) for all candidate sequences, multi-model generator provenance, property predictions, and structural evaluation metrics. 

As established in Step 7E-7C-3A, this architectural characteristic creates two fundamental operational limitations:
1. **Zero Process-Restart Durability:** When the backend process terminates or restarts, all generation records and candidate sequences are permanently lost. Downstream asynchronous workflows—specifically remote Google Colab GPU inference for TmProt thermostability—cannot import results after a backend restart, failing with `HTTP 404 Not Found`.
2. **Multi-Worker State Fragmentation:** When running under multiple ASGI workers (e.g., `uvicorn --workers 4`), process heap memory is not shared. Requests load-balanced across workers fail with `HTTP 404 Not Found` whenever a query is routed to a worker process other than the one that generated the candidates.

This audit establishes the comprehensive architectural blueprint for introducing durable, relational persistence into IPDP-2. It details the complete generation lifecycle, provides an exhaustive field-level persistence inventory, evaluates persistence technologies, models concurrency and multi-worker behavior, specifies a clean Repository pattern abstraction, presents Mermaid architectural diagrams, and outlines a rigorous test strategy.

---

## 1. Audit of the Existing Generation Lifecycle

### 1.1 Complete Lifecycle Trace and File Map

```
1. Client POST /api/generation/baseline (backend/api/generation.py)
   │
   ▼
2. GenerationService.generate_baseline() (backend/services/generation_service.py)
   ├─► Preprocessing & Structure Validation (backend/services/structure_service.py)
   ├─► Multi-Model Execution (orchestration/orchestrator.py)
   │   ├─► ProteinSolverAdapter.generate_candidates()
   │   ├─► ProteinMPNNAdapter.generate_candidates()
   │   └─► ESMIF1Adapter.generate_candidates()
   ├─► Candidate Aggregation & Deduplication (orchestration/candidate_aggregator.py)
   │   ├─► normalize_and_validate_sequence()
   │   ├─► generate_candidate_id() -> "cand_{sha256[:12]}"
   │   └─► CandidateRecord construction with ModelProvenanceRecord
   ├─► Generation ID Creation -> "gen_{uuid.uuid4().hex[:12]}"
   └─► In-Memory Storage: self._generation_results[generation_id] = response
   │
   ▼
3. Downstream Service Invocations
   ├─► GET /api/generation/{generation_id} (backend/api/generation.py)
   │   └─► generation_service.get_generation()
   ├─► POST /api/property/{generation_id}/solubility (backend/api/property.py)
   │   ├─► property_service.predict_generation_solubility()
   │   └─► Updates cand.property_predictions.solubility_* in-place
   ├─► POST /api/property/{generation_id}/thermostability/export (backend/api/property.py)
   │   ├─► property_service.export_generation_thermostability()
   │   └─► TmProtBatchExporter.export_batch() -> exports/{gen_id}/*.zip
   ├─► POST /api/property/{generation_id}/thermostability/import (backend/api/property.py)
   │   ├─► property_service.import_generation_thermostability()
   │   ├─► TmProtBatchImporter.import_from_archive_or_path()
   │   └─► Updates cand.property_predictions.thermostability_* in-place
   ├─► GET /api/property/{generation_id}/status (backend/api/property.py)
   │   └─► property_service.get_generation_property_status()
   ├─► POST /api/generation/{generation_id}/import/colab (backend/api/colab.py)
   │   ├─► colab_service.import_colab_results_stream()
   │   └─► Updates cand.structure_prediction_status and predicted_structure_path
   └─► POST /api/evaluation/{generation_id}/evaluate (backend/api/evaluation.py)
       ├─► evaluation_service.evaluate_generation_candidate_structures()
       └─► Updates cand.structural_metrics in-place
```

### 1.2 Exact Methods Responsible for State Mutations

| Operation | Service & Method | File & Line Range | State Mutation Mechanism |
|-----------|------------------|-------------------|--------------------------|
| **Create Generation** | `GenerationService.generate_baseline` | `backend/services/generation_service.py:81-287` | Constructs `BaselineGenerationResponse`; assigns to `self._generation_results[generation_id]`. |
| **Retrieve Generation** | `GenerationService.get_generation` | `backend/services/generation_service.py:288-307` | Key lookup in `self._generation_results`; raises HTTP 404 if missing. |
| **Update Solubility** | `PropertyService.predict_generation_solubility` | `backend/services/property_service.py:233-348` | Fetches `gen_resp = get_generation()`; mutates `cand.property_predictions.solubility_*` in memory. |
| **Export Thermostability** | `PropertyService.export_generation_thermostability` | `backend/services/property_service.py:349-399` | Writes artifacts to `exports/{generation_id}/`; caches manifest in `self._export_manifests[clean_gen_id]`. |
| **Update Thermostability** | `PropertyService.import_generation_thermostability` | `backend/services/property_service.py:420-557` | Fetches `gen_resp = get_generation()`; mutates `cand.property_predictions.thermostability_*` in memory. |
| **Update Structure Prediction** | `ColabService._process_extracted_archive` | `backend/services/colab_service.py:480-600` | Fetches `gen_resp = get_generation()`; mutates `cand.structure_prediction_status` in memory. |
| **Update Structural Metrics** | `EvaluationService.evaluate_generation_candidate_structures` | `backend/services/evaluation_service.py:42-240` | Fetches `gen_resp = get_generation()`; mutates `cand.structural_metrics` in memory. |

**Key Architectural Takeaway:** The existing design treats `gen_resp.candidates` as mutable Python objects in memory. Downstream services obtain a reference to the `BaselineGenerationResponse` and mutate `CandidateRecord` fields in place. When durable persistence is introduced, these in-place mutations must be translated into explicit transactional repository updates.

---

## 2. Complete Persistence Field Inventory

### 2.1 Generation Entity (`generations` Table)

| Field Name | Data Type | Nullable | Source Schema Field | Description & Persistence Requirements | Status |
|------------|-----------|----------|---------------------|---------------------------------------|--------|
| `generation_id` | `VARCHAR(32)` | No | `BaselineGenerationResponse.generation_id` | Primary Key. Format: `gen_{12_hex_chars}`. | Existing |
| `structure_id` | `VARCHAR(64)` | No | `BaselineGenerationResponse.structure_id` | Target structure ID (e.g. `1l2y`). | Existing |
| `selected_chain` | `VARCHAR(8)` | No | `BaselineGenerationResponse.selected_chain` | Evaluated chain ID (e.g. `A`). | Existing |
| `model_index` | `INTEGER` | No | `BaselineGenerationResponse.model_index` | PDB model index (default: `0`). | Existing |
| `target_sequence` | `TEXT` | No | `BaselineGenerationResponse.target_sequence` | Native target amino acid sequence. | Existing |
| `target_sequence_length` | `INTEGER` | No | `BaselineGenerationResponse.target_sequence_length` | Length of native target sequence. | Existing |
| `overall_status` | `VARCHAR(32)` | No | `BaselineGenerationResponse.overall_status` | Status: `success`, `partial_success`, `failed`, `no_candidates_produced`. | Existing |
| `total_candidates_generated` | `INTEGER` | No | `BaselineGenerationResponse.total_candidates_generated` | Total raw candidate occurrences before deduplication. | Existing |
| `unique_candidates_count` | `INTEGER` | No | `BaselineGenerationResponse.unique_candidates_count` | Count of unique candidate sequences. | Existing |
| `novel_candidates_count` | `INTEGER` | No | `BaselineGenerationResponse.novel_candidates_count` | Count of unique candidates differing from target. | Existing |
| `duplicate_candidates_count`| `INTEGER` | No | `BaselineGenerationResponse.duplicate_candidates_count`| Count of duplicate sequences merged. | Existing |
| `temperature` | `FLOAT` | Yes | `BaselineGenerationRequest.temperature` | Sampling temperature requested. | Proposed |
| `random_seed` | `BIGINT` | Yes | `BaselineGenerationRequest.seed` | Random seed requested. | Proposed |
| `fixed_positions` | `JSON` | Yes | `BaselineGenerationRequest.fixed_positions` | Constrained residue positions. | Proposed |
| `model_execution_summaries` | `JSON` | No | `BaselineGenerationResponse.model_execution_summaries`| Serialized telemetry for ProteinSolver, ProteinMPNN, ESM-IF1. | Existing |
| `created_at` | `TIMESTAMP WITH TZ` | No | `BaselineGenerationResponse.timestamp` | ISO 8601 UTC creation timestamp. | Existing |
| `updated_at` | `TIMESTAMP WITH TZ` | No | N/A | Timestamp of last modification/import. | Proposed |

---

### 2.2 Candidate Entity (`candidates` Table)

| Field Name | Data Type | Nullable | Source Schema Field | Description & Persistence Requirements | Status |
|------------|-----------|----------|---------------------|---------------------------------------|--------|
| `generation_id` | `VARCHAR(32)` | No | N/A | Foreign Key referencing `generations.generation_id`. | Existing |
| `candidate_id` | `VARCHAR(32)` | No | `CandidateRecord.candidate_id` | Composite Primary Key `(generation_id, candidate_id)`. Format: `cand_{12_hex_chars}`. | Existing |
| `sequence` | `TEXT` | No | `CandidateRecord.sequence` | Canonical uppercase 20-amino-acid sequence. | Existing |
| `sequence_length` | `INTEGER` | No | `CandidateRecord.sequence_length` | Sequence length. Must equal target length. | Existing |
| `sequence_sha256` | `VARCHAR(64)` | No | N/A (Derived) | Full 64-character SHA-256 hex digest for cryptographic integrity checks. | Proposed |
| `source_models` | `JSON` | No | `CandidateRecord.source_models` | Array of models producing this candidate (e.g. `["proteinmpnn", "esmif1"]`). | Existing |
| `generation_types` | `JSON` | No | `CandidateRecord.generation_types` | Array of pathways (e.g. `["ordinary"]`). | Existing |
| `generation_provenance` | `JSON` | No | `CandidateRecord.generation_provenance` | Array of `ModelProvenanceRecord` objects preserving scores and parameters. | Existing |
| `model_scores` | `JSON` | No | `CandidateRecord.model_scores` | Map of model names to raw scores. | Existing |
| `validation_status` | `VARCHAR(16)` | No | `CandidateRecord.validation_status` | Status: `valid`, `invalid`, `pending`. | Existing |
| `validation_error` | `TEXT` | Yes | `CandidateRecord.validation_error` | Detailed message if validation failed. | Existing |
| `duplicate_status` | `BOOLEAN` | No | `CandidateRecord.duplicate_status` | True if generated by multiple models/samples. | Existing |
| `occurrence_count` | `INTEGER` | No | `CandidateRecord.occurrence_count` | Number of times sampled. | Existing |
| `identical_to_target` | `BOOLEAN` | No | `CandidateRecord.identical_to_target` | True if matches native target sequence. | Existing |
| `pareto_status` | `VARCHAR(16)` | No | `CandidateRecord.pareto_status` | Status: `pareto_optimal`, `dominated`, `unranked`. | Existing |
| `pareto_rank` | `INTEGER` | Yes | `CandidateRecord.pareto_rank` | Non-dominated front rank (1 = first front). | Existing |
| `normalized_scores` | `JSON` | No | `CandidateRecord.normalized_scores` | Standardized objective scores. | Existing |
| `structure_prediction_status`| `VARCHAR(16)`| No | `CandidateRecord.structure_prediction_status` | Status: `not_submitted`, `pending`, `completed`, `failed`, `skipped`. | Existing |
| `predicted_structure_path` | `TEXT` | Yes | `CandidateRecord.predicted_structure_path` | Relative path to PDB file (`{gen_id}/{cand_id}.pdb`). | Existing |
| `created_at` | `TIMESTAMP WITH TZ` | No | N/A | Creation timestamp. | Proposed |
| `updated_at` | `TIMESTAMP WITH TZ` | No | N/A | Last update timestamp. | Proposed |

---

### 2.3 Property Prediction Entity (`candidate_property_predictions` Table)

To guarantee the **strict independence** of thermostability (TmProt) and solubility (NetSolP) without risk of one predictor overwriting the other, property predictions can either be stored in dedicated columns or a dedicated 1-to-1 extension table:

| Field Name | Data Type | Nullable | Source Schema Field | Description & Persistence Requirements |
|------------|-----------|----------|---------------------|---------------------------------------|
| `generation_id` | `VARCHAR(32)` | No | N/A | Foreign Key referencing `candidates(generation_id)`. |
| `candidate_id` | `VARCHAR(32)` | No | N/A | Foreign Key referencing `candidates(candidate_id)`. |
| **Thermostability Fields** | | | | |
| `thermostability_score` | `FLOAT` | Yes | `PropertyPredictionMetrics.thermostability_score` | Predicted Tm in °C (finite float). |
| `thermostability_predictor` | `VARCHAR(64)` | Yes | `PropertyPredictionMetrics.thermostability_predictor` | Predictor identifier (e.g. `tmprot:1.0.0`). |
| `thermostability_provenance`| `JSON` | Yes | `PropertyPredictionMetrics.thermostability_provenance` | Upstream model provenance, adapter revision, timestamps. |
| `thermostability_status` | `VARCHAR(16)` | No | Derived | `not_evaluated`, `predicted`, `failed`, `skipped`. |
| **Solubility Fields** | | | | |
| `solubility_score` | `FLOAT` | Yes | `PropertyPredictionMetrics.solubility_score` | Aqueous solubility propensity `[0.0, 1.0]`. |
| `solubility_predictor` | `VARCHAR(64)` | Yes | `PropertyPredictionMetrics.solubility_predictor` | Predictor identifier (e.g. `netsolp_distilled:1.0.0`). |
| `solubility_provenance` | `JSON` | Yes | `PropertyPredictionMetrics.solubility_provenance` | NetSolP runtime, command arguments, isolated env details. |
| `solubility_status` | `VARCHAR(16)` | No | Derived | `not_evaluated`, `predicted`, `failed`, `skipped`. |
| **Shared Metadata** | | | | |
| `is_mock` | `BOOLEAN` | No | `PropertyPredictionMetrics.is_mock` | True if any evaluated property used a mock double. |
| `updated_at` | `TIMESTAMP WITH TZ` | No | N/A | Timestamp of last property prediction write. |

---

### 2.4 Structural Evaluation Entity (`candidate_structural_metrics` Table)

| Field Name | Data Type | Nullable | Source Schema Field | Description |
|------------|-----------|----------|---------------------|-------------|
| `generation_id` | `VARCHAR(32)` | No | N/A | Foreign Key referencing `candidates`. |
| `candidate_id` | `VARCHAR(32)` | No | N/A | Foreign Key referencing `candidates`. |
| `aligned_rmsd` | `FLOAT` | Yes | `StructuralEvaluationMetrics.aligned_rmsd` | C-alpha RMSD in Ångströms after alignment. |
| `tm_score` | `FLOAT` | Yes | `StructuralEvaluationMetrics.tm_score` | Template Modeling score `[0.0, 1.0]`. |
| `mean_plddt` | `FLOAT` | Yes | `StructuralEvaluationMetrics.mean_plddt` | Average predicted lDDT `[0.0, 100.0]`. |
| `alignment_length` | `INTEGER` | Yes | `StructuralEvaluationMetrics.alignment_length` | Number of aligned residue pairs. |
| `is_mock` | `BOOLEAN` | No | `StructuralEvaluationMetrics.is_mock` | True if mock evaluation was performed. |

---

### 2.5 Export Manifest Artifact Entity (`tmprot_exports` Table)

To decouple export manifest continuity from filesystem caches and allow instant validation across backend restarts:

| Field Name | Data Type | Nullable | Description |
|------------|-----------|----------|-------------|
| `job_id` | `VARCHAR(32)` | No | Primary Key. Matches `generation_id`. |
| `generation_id` | `VARCHAR(32)` | No | Foreign Key referencing `generations`. |
| `manifest_version` | `VARCHAR(16)` | No | Manifest schema version (`1.0.0`). |
| `candidate_count` | `INTEGER` | No | Count of candidates in export. |
| `manifest_json` | `JSON` | No | Full canonical `TmProtExportManifest` JSON payload. |
| `zip_path` | `TEXT` | Yes | Relative filesystem path to generated ZIP bundle. |
| `created_at` | `TIMESTAMP WITH TZ` | No | UTC creation timestamp. |

---

## 3. Persistence Technology Evaluation

### 3.1 Technology Comparison Matrix

| Evaluation Dimension | 1. SQLite (WAL Mode) | 2. PostgreSQL | 3. Repository Abstraction (SQLAlchemy / SQLModel) |
|----------------------|----------------------|---------------|---------------------------------------------------|
| **Windows Development Compatibility** | **Exceptional.** Built into Python standard library (`sqlite3`). Zero setup required. | **Moderate.** Requires running local Windows service or Docker Desktop container. | **Exceptional.** Uses SQLite by default on Windows development, PostgreSQL in CI/Prod. |
| **Local CPU Development** | **Optimal.** Single `.db` file in workspace. Zero external processes or background daemons. | **Overhead.** Requires managing port 5432, credentials, database creation scripts. | **Optimal.** Developers run tests with zero environment setup. |
| **Multi-Worker Access (`uvicorn --workers 4`)** | **Supported via WAL mode.** Multiple workers can read concurrently without blocking. Writers acquire a short serial write lock. | **Superior.** Native MVCC and row-level locking handles high concurrent write volume. | **Supported.** Fully functional on both engines. |
| **Concurrent Property Updates** | **Supported.** Serialized at transaction level. A 5000ms busy timeout prevents lock collisions. | **Superior.** Concurrent updates to different rows or columns never block each other. | **Superior.** Generates clean SQL `UPDATE` statements for both dialects. |
| **Candidate Querying & Filtering** | **Fast.** Full SQL indexing on `generation_id`, `candidate_id`, `validation_status`, `pareto_rank`. | **Fast & Feature-Rich.** Advanced JSON indexing (`jsonb_path_ops`) and parallel query execution. | **Unified.** Identical query syntax across both backends. |
| **Migration & Schema Evolution** | **Alembic Supported.** Requires `batch_alter_table` mode for column modifications. | **Alembic Native.** Complete DDL migration support with zero constraints. | **Standardized.** Alembic handles dialect differences cleanly. |
| **Backup and Recovery** | **Trivial.** Copy single `.db` file or execute `.backup()` API. | **Standard.** `pg_dump` and continuous WAL archiving. | **Agnostic.** Compatible with standard tooling. |
| **Operational Complexity** | **Zero.** No networking, no credentials, no firewall rules, no maintenance. | **Moderate/High.** Database user management, connection pooling, connection drop recovery. | **Low.** Abstracted behind clean connection string (`DATABASE_URL`). |

### 3.2 Evaluation Recommendation and Justification

**Recommendation: Implement a Repository Pattern backed by SQLAlchemy 2.0 with Dual-Dialect Support (SQLite default, PostgreSQL optional via `DATABASE_URL`).**

#### Justification:
1. **Developer Velocity & Platform Invariants:** IPDP-2 runs primarily on Windows workstations with local CPU virtual environments. Forcing PostgreSQL as a mandatory requirement would disrupt development workflows for any contributor lacking Docker Desktop or administrative rights to run background services.
2. **Production Scalability:** Cloud deployments or multi-container Kubernetes clusters require PostgreSQL to handle network-distributed pods. A clean Repository pattern using SQLAlchemy abstracts the underlying engine, enabling zero-code-change switching:
   - Development default: `sqlite:///ipdp2.db`
   - Testing default: `sqlite:///:memory:` (instant, fully isolated in RAM)
   - Staging/Production: `postgresql://user:pass@host:5432/ipdp2`
3. **SQLite WAL Mode Readiness:** SQLite configured with `PRAGMA journal_mode=WAL` and `PRAGMA busy_timeout=5000` is fully capable of handling 4 to 8 local Uvicorn workers during inverse-folding generation and property import workflows.

---

## 4. TmProt Export/Import Persistence Requirements

### 4.1 Distributed Import Continuity

The audit of Step 7E-7C-3A revealed that `PropertyService.import_generation_thermostability()` failed if the backend was restarted, because it called `generation_service.get_generation(clean_gen_id)` before evaluating client manifests.

With durable persistence, the workflow is robust against restarts and worker hops:

```
[Worker A] POST /api/generation/baseline
   │ Persists generation & candidates to Database
   ▼
[Worker A] POST /api/property/{gen_id}/thermostability/export
   │ 1. Loads candidates from DB
   │ 2. Exports manifest.json & candidates.fasta to exports/{gen_id}/*.zip
   │ 3. Persists export manifest JSON to tmprot_exports table
   │ 4. Returns download URL to client
   ▼
[User / Browser] GET /api/property/{gen_id}/thermostability/export/download
   │ Downloads ZIP package
   ▼
[User in Google Colab] Executes GPU inference (hours/days offline)
   │
   x ─── [BACKEND RESTARTS / HOST REBOOTS] ───
   │
   ▼
[Worker B] POST /api/property/{gen_id}/thermostability/import
   │ 1. Loads generation record from DB (Succeeds! Found in DB)
   │ 2. Loads authoritative reference manifest from tmprot_exports table in DB
   │ 3. Validates return manifest candidate IDs & sequence SHA-256 against DB records
   │ 4. Applies thermostability scores transactionally to candidate_property_predictions
   │ 5. Returns HTTP 200 with updated candidate property status
```

### 4.2 Manifest Storage Strategy: Dual-Source Reconciliation
- **Stored Export Manifest:** The export manifest must be persisted in the `tmprot_exports` table when generated.
- **Dynamic Reconstitution Fallback:** If an export record is missing or was created prior to database migration, the repository dynamically reconstitutes the reference manifest by querying the authoritative `candidates` table for that `generation_id`.
- **Authoritative Hash Source:** The return manifest sequence hashes are verified against the authoritative database hashes (`candidates.sequence_sha256`), guaranteeing that no corrupted or manipulated sequence from Colab can update the candidate's metrics.

### 4.3 Filesystem Artifact Storage vs Database Persistence
> [!IMPORTANT]
> A shared database alone does not solve physical file sharing across distributed worker nodes.
> While metadata and JSON manifests reside in the database, physical ZIP files in `exports/{generation_id}/*.zip` reside on the filesystem.
> - **Single-Host Deployment (Local Dev / Single VM):** All Uvicorn workers share the local disk (`exports/`). Worker B can read Worker A's exported ZIP without issue.
> - **Multi-Node Deployment (Kubernetes / Cloud Containers):** The `exports/` and `results/` directories must be mounted from a shared persistent volume (e.g. AWS EFS, NFS), or export ZIP binaries must be stored directly in an Object Storage service (S3 / MinIO / GCS) referenced by URI in the database.

---

## 5. Multi-Worker and Concurrency Requirements

### 5.1 Concurrency Scenarios and Defenses

```mermaid
flowchart TD
    subgraph Scenario1 [Scenario 1: Worker Separation]
        WA1[Worker A: Generates Candidates] -->|Commit TX| DB[(Shared Database)]
        DB -->|Query| WB1[Worker B: Retrieves Candidates]
    end

    subgraph Scenario2 [Scenario 2: Independent Property Updates]
        WA2[Worker A: NetSolP Solubility Update] -->|UPDATE solubility_*| Row[Candidate Row]
        WB2[Worker B: TmProt Thermostability Import] -->|UPDATE thermostability_*| Row
        Row -->|Result| CleanMerge[Both Properties Preserved In Row]
    end

    subgraph Scenario3 [Scenario 3: Concurrent Import Collision]
        WA3[Worker A: Import Results ZIP] -->|Acquire Lock| Lock{Row / Generation Lock}
        WB3[Worker B: Concurrent Duplicate Import] -->|Wait / Retry| Lock
        Lock -->|Execute Idempotent Update| DB
    end
```

### 5.2 Concurrency Defenses Matrix

| Concurrency Scenario | Potential Risk | Architectural Defense |
|----------------------|----------------|----------------------|
| **Worker A creates, Worker B retrieves** | Data not visible; HTTP 404 | **Read Committed Isolation.** Worker A commits generation and candidate records within a single database transaction before returning the HTTP 200 response. |
| **Worker A exports, Worker B serves download** | ZIP file missing; HTTP 404 | **Shared Directory / EFS.** Export directory configured to shared persistent path; export record in database points to verified relative path. |
| **Concurrent Property Updates (Solubility vs Thermostability)** | Race condition; overwriting concurrent predictions | **Column-Level Segregation.** NetSolP writes exclusively to `solubility_*` columns. TmProt writes exclusively to `thermostability_*` columns. SQL `UPDATE` statements specify only their respective property columns, eliminating write collisions. |
| **Simultaneous Imports for Same Generation** | Duplicate inserts or deadlocks | **Idempotent Upsert & Row Locking.** `SELECT ... FOR UPDATE` (Postgres) or SQLite serialized write transaction. Predictions are applied using idempotent upsert logic (`ON CONFLICT (generation_id, candidate_id) DO UPDATE`). |
| **Process Crash During Import** | Partially updated candidates; inconsistent batch state | **Atomic Transaction Boundaries.** The entire batch import is wrapped in a single database transaction: `with session.begin(): ...`. If an exception or crash occurs midway through candidate processing, all changes roll back completely. |

---

## 6. Migration and Backward Compatibility Plan

### 6.1 The Repository Pattern Abstraction

To decouple business logic from storage mechanisms, define a formal `GenerationRepository` interface:

```python
from abc import ABC, abstractmethod
from typing import Dict, List, Optional
from backend.schemas.generation import BaselineGenerationResponse
from backend.schemas.candidate import CandidateRecord
from property_prediction.thermostability.schemas import TmProtExportManifest

class GenerationRepository(ABC):
    """Abstract interface for generation and candidate persistence."""

    @abstractmethod
    def create_generation(self, generation: BaselineGenerationResponse) -> None:
        """Persists a new generation run and all associated candidate records atomically."""
        pass

    @abstractmethod
    def get_generation(self, generation_id: str) -> Optional[BaselineGenerationResponse]:
        """Retrieves a generation response by ID with all candidates and execution summaries."""
        pass

    @abstractmethod
    def list_generations(self, limit: int = 100, offset: int = 0) -> List[BaselineGenerationResponse]:
        """Lists completed generation runs ordered by creation timestamp."""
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
        """Atomically updates solubility prediction metrics for a candidate."""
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
        """Atomically updates thermostability prediction metrics for a candidate."""
        pass

    @abstractmethod
    def save_export_manifest(self, generation_id: str, manifest: TmProtExportManifest, zip_path: Optional[str] = None) -> None:
        """Persists a generated TmProt export manifest and associated artifact path."""
        pass

    @abstractmethod
    def get_export_manifest(self, generation_id: str) -> Optional[TmProtExportManifest]:
        """Retrieves the authoritative export manifest for a generation."""
        pass
```

### 6.2 Backward Compatibility Guarantees

1. **Zero API Schema Changes:** `BaselineGenerationRequest`, `BaselineGenerationResponse`, `CandidateRecord`, and all `property` response schemas remain byte-for-byte identical.
2. **Stable Deterministic IDs:** Generation IDs (`gen_{12hex}`) and Candidate IDs (`cand_{12hex}`) retain their existing generation logic (`generate_candidate_id(sequence)`).
3. **Preservation of Existing In-Memory Fixtures in Tests:**
   - Provide an `InMemoryGenerationRepository` (mirroring the current dictionary implementation).
   - In unit tests where disk persistence is undesirable, inject `InMemoryGenerationRepository` into `GenerationService`.
   - In integration and API tests, configure SQLite in-memory: `sqlite:///:memory:`.
4. **Database Initialization & Schema Migrations:**
   - Use **Alembic** to manage database migrations under `backend/migrations/`.
   - Application startup (`backend/main.py`) executes lightweight table creation (`Base.metadata.create_all(bind=engine)`) if running under SQLite in development mode.

---

## 7. Architecture Diagrams

### 7.1 Current In-Memory Architecture (Step 7E-7C-3B)

```mermaid
graph TD
    subgraph Process1 ["ASGI Worker Process 1 (Memory Heap)"]
        API1["FastAPI Routes (/api/generation, /api/property)"]
        GS1["GenerationService._generation_results (Dict)"]
        PS1["PropertyService._export_manifests (Dict)"]
        CandMem1["CandidateRecord Objects in RAM"]

        API1 --> GS1
        API1 --> PS1
        GS1 --> CandMem1
        PS1 -.->|In-Place Mutation| CandMem1
    end

    subgraph Process2 ["ASGI Worker Process 2 (Memory Heap)"]
        API2["FastAPI Routes (/api/generation, /api/property)"]
        GS2["GenerationService._generation_results (EMPTY)"]
        API2 --> GS2
    end

    Client[Frontend / Client Request] -->|Load Balanced| API1
    Client -.->|Routed to Worker 2: HTTP 404!| API2

    Disk["Local Filesystem (exports/{gen_id}/*.zip)"]
    PS1 -->|Write ZIP| Disk

    classDef danger fill:#ffdddd,stroke:#red,stroke-width:2px;
    class GS2,Process2 danger;
```

---

### 7.2 Proposed Durable Persistence Architecture

```mermaid
graph TD
    subgraph API_Layer ["API & Service Layer (Multi-Worker Safe)"]
        W1["Worker 1: FastAPI"]
        W2["Worker 2: FastAPI"]
        W3["Worker 3: FastAPI"]
        Repo["GenerationRepository Interface"]

        W1 --> Repo
        W2 --> Repo
        W3 --> Repo
    end

    subgraph Database_Layer ["Relational Storage Engine (SQLite / PostgreSQL)"]
        DB[(IPDP-2 Relational Database)]
        T_Gen["generations Table"]
        T_Cand["candidates Table"]
        T_Prop["candidate_property_predictions Table"]
        T_Struct["candidate_structural_metrics Table"]
        T_Exp["tmprot_exports Table"]

        DB --- T_Gen
        DB --- T_Cand
        DB --- T_Prop
        DB --- T_Struct
        DB --- T_Exp

        T_Gen -->|1 : N| T_Cand
        T_Cand -->|1 : 1| T_Prop
        T_Cand -->|1 : 1| T_Struct
        T_Gen -->|1 : 1| T_Exp
    end

    subgraph Storage_Layer ["Persistent Artifact Storage"]
        FS["Shared Artifact Storage (exports/{gen_id}/, results/predicted_structures/)"]
    end

    Repo -->|SQLAlchemy 2.0 (ACID Transactions)| DB
    W1 -->|Write / Stream ZIP| FS
    W2 -->|Read / Download ZIP| FS
```

---

### 7.3 Generation Creation and Candidate Persistence Flow

```mermaid
sequenceDiagram
    autonumber
    actor Client as Frontend Client
    participant API as Generation API Router
    participant GS as GenerationService
    participant Agg as CandidateAggregator
    participant Repo as GenerationRepository
    participant DB as Relational Database

    Client->>API: POST /api/generation/baseline (structure_id, num_seq, temp)
    API->>GS: generate_baseline(request)
    GS->>GS: Preprocessing & Compatibility Validation
    GS->>GS: Multi-Model Inverse Folding (ProteinSolver, MPNN, ESM-IF1)
    GS->>Agg: aggregate(orchestration_result)
    Agg-->>GS: CandidateAggregationResult (unique_candidates, occurrences)
    GS->>GS: Construct BaselineGenerationResponse (gen_id, summaries)
    GS->>Repo: create_generation(response)
    activate Repo
    Repo->>DB: BEGIN TRANSACTION
    Repo->>DB: INSERT INTO generations (...)
    Repo->>DB: INSERT INTO candidates (...) (batch insert)
    Repo->>DB: INSERT INTO candidate_property_predictions (default empty)
    Repo->>DB: COMMIT TRANSACTION
    Repo-->>GS: Success
    deactivate Repo
    GS-->>API: BaselineGenerationResponse
    API-->>Client: HTTP 200 (BaselineGenerationResponse JSON)
```

---

### 7.4 TmProt Export/Import Across Backend Restarts & Multiple Workers

```mermaid
sequenceDiagram
    autonumber
    actor Client as User / Colab
    participant W1 as Worker 1
    participant W2 as Worker 2
    participant Repo as GenerationRepository
    participant DB as Relational Database
    participant FS as Shared Disk (exports/)

    Note over Client, FS: Phase A: Candidate Export on Worker 1
    Client->>W1: POST /api/property/{gen_id}/thermostability/export
    W1->>Repo: get_generation(gen_id)
    Repo->>DB: SELECT * FROM generations WHERE id = gen_id
    Repo->>DB: SELECT * FROM candidates WHERE generation_id = gen_id
    Repo-->>W1: Candidate Records
    W1->>FS: Write manifest.json, fasta, and ZIP package
    W1->>Repo: save_export_manifest(gen_id, manifest_dict, zip_path)
    Repo->>DB: INSERT INTO tmprot_exports (...)
    W1-->>Client: HTTP 200 (download_url, manifest)

    Note over Client, FS: Phase B: Colab Inference & Server Restart
    Client->>Client: Colab GPU Inference Execution
    Note over W1, DB: === SERVER RESTARTS / NEW WORKERS SPAWN ===

    Note over Client, FS: Phase C: Prediction Import on Worker 2
    Client->>W2: POST /api/property/{gen_id}/thermostability/import (results.zip)
    W2->>W2: Validate ZIP security & upload size bounds
    W2->>Repo: get_generation(gen_id)
    Repo->>DB: SELECT * FROM generations WHERE id = gen_id (Found!)
    W2->>Repo: get_export_manifest(gen_id)
    Repo->>DB: SELECT manifest_json FROM tmprot_exports WHERE id = gen_id
    Repo-->>W2: Authoritative Export Manifest
    W2->>W2: Reconcile candidate IDs & sequence SHA-256
    W2->>Repo: update_candidate_thermostability(gen_id, scores)
    Repo->>DB: BEGIN TRANSACTION
    Repo->>DB: UPDATE candidate_property_predictions SET thermostability_*
    Repo->>DB: COMMIT TRANSACTION
    W2-->>Client: HTTP 200 (BatchPropertyPredictionResponse)
```

---

## 8. Comprehensive Implementation Test Strategy

A test suite for the upcoming persistence milestone must include the following 12 verification gates:

| # | Test Scenario | Execution Environment | Expected Assertion |
|---|---------------|----------------------|--------------------|
| 1 | **Generation survives application restart** | SQLite Disk / Postgres | Create generation; re-instantiate `GenerationService` with a new connection; verify `get_generation()` returns complete record. |
| 2 | **Candidate IDs and sequences survive restart** | SQLite Disk / Postgres | Verify all candidate IDs, sequences, sequence lengths, and SHA-256 digests match original generation. |
| 3 | **Property status survives restart** | SQLite Disk / Postgres | Add NetSolP solubility; restart service; call `GET /api/property/{gen_id}/status`; verify status and scores are intact. |
| 4 | **TmProt import succeeds after restart** | SQLite Disk / Postgres | Export TmProt bundle; wipe in-memory caches; import valid return manifest; verify import succeeds with HTTP 200. |
| 5 | **TmProt import succeeds through different worker** | Multi-Worker Uvicorn / Separate Sessions | Worker 1 exports; Worker 2 imports; verify cross-worker consistency. |
| 6 | **Cross-generation candidate substitution rejected** | SQLite / Postgres | Attempt importing candidates from Generation A into Generation B; assert HTTP 400 rejection and DB rollback. |
| 7 | **Concurrent updates preserve both properties** | SQLite WAL / Postgres | Run concurrent NetSolP solubility and TmProt thermostability updates; verify candidate retains both scores. |
| 8 | **Repeated imports are idempotent** | SQLite / Postgres | Re-import identical return manifest 3 times; verify HTTP 200, unchanged scores, and zero duplicate rows. |
| 9 | **Failed transactions roll back completely** | SQLite / Postgres | Inject a validation failure on candidate N of M; verify entire transaction rolls back; candidate records remain clean. |
| 10 | **Database initialization and migration** | SQLite Disk & Postgres | Execute fresh Alembic migration from scratch; verify all tables, foreign keys, and indexes are created properly. |
| 11 | **Repository Unit Test Suite** | In-Memory SQLite | Verify all `GenerationRepository` CRUD methods against contract specifications. |
| 12 | **Full Regression Suite** | SQLite In-Memory | Execute all 309 existing unit and API integration tests to ensure 100% backward compatibility. |

---

## 9. Git Preservation Evidence

### Preflight State
- Branch: `feature/esmif1-adapter`
- HEAD: `552906c79677f0c5f7134175285358289919dc95`
- Staged files: 0
- Tracked modified files: 17
- Untracked files (`-uall`): 227

### Post-Audit State
- Branch: `feature/esmif1-adapter` (strictly maintained)
- HEAD: `552906c79677f0c5f7134175285358289919dc95` (strictly maintained)
- Staged files: 0
- Tracked modified files: 17 (zero source or test files modified)
- Newly created file:
  - `docs/STAGE_2B_STEP_7E_7C_4_DURABLE_PERSISTENCE_ARCHITECTURE_AUDIT.md`
- Total untracked files (`-uall`): 228 (exactly +1 file)
- Zero commits or pushes performed.

---

## 10. Conclusion and Formal Verdict

The architectural investigation is complete. The exact lifecycle, schema requirements, database entities, concurrency boundaries, and repository abstractions necessary to implement durable generation and candidate persistence have been established without modifying the application code.

### Formal Verdict

# **`ARCHITECTURE VERIFIED — READY FOR PERSISTENCE IMPLEMENTATION`**

The project is fully prepared to proceed to the persistence implementation milestone following the repository abstraction and dual SQLite/PostgreSQL design outlined in this specification.
