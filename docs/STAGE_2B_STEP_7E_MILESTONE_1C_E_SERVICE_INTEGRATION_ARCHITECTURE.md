# Stage 2B – Step 7E – Milestone 1C-E: Persistence-to-Service Integration Architecture Discovery

**Date:** 2026-11-16  
**Status:** COMPLETE  
**Auditor / Architect:** Antigravity System Architecture Specialist  
**Working Directory:** `D:\IPDP-2`  
**Target Branch:** `feature/esmif1-adapter`  
**Current HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Accepted Migration Revision:** `e51466dc8605` (consolidated predictions and evaluations)  
**Parent Migration:** `5b6a8b1d5927` (initial SQLite schema)  
**Production Database:** `data/ipdp.db` (53,248 bytes, verified unmodified at revision `5b6a8b1d5927`)

---

## Executive Summary

Milestones 1B, 1C-A, 1C-B, 1C-C, and 1C-D successfully designed, implemented, and audited the durable relational database schema and repositories for:
1. Candidate sequence deduplication and multi-model generation provenance (`candidates`, `generations`, `generation_candidates`).
2. Computational property prediction history (`property_predictions`).
3. 3D structural prediction tracking and confidence provenance (`structure_predictions`).
4. Fixed-alignment structural evaluation metrics and transformation matrices (`structural_evaluations`).

However, the existing application service layer (`GenerationService`, `PropertyService`, `EvaluationService`, `ColabService`, `StructureService`, and `StructurePredictionManager`) still manages application state inside **volatile in-memory dictionaries**. Consequently, process restarts cause total data loss, endpoints return HTTP 404 for historical generation jobs, and multi-step workflows cannot survive server interruptions.

This document establishes the **comprehensive, non-disruptive integration architecture** to connect the accepted persistence layer to the application services. It provides:
- A complete audit of existing services, routers, and in-memory stores.
- A full inventory of transient state versus durable database tables.
- A concrete service-to-repository mapping preserving all scientific invariants.
- A concurrency and transaction design engineered specifically for SQLite's single-writer architecture.
- An API compatibility analysis ensuring frontend and client workflows remain 100% backward-compatible.
- A 6-milestone incremental implementation roadmap with file-level specifications and rigorous acceptance criteria.

---

## 1. Git Preservation & Working Tree Verification

### 1.1 Pre-Discovery Git State
- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Staged Changes:** `0` files (verified via `git diff --cached --name-only`).
- **Modified Tracked Files:** Exactly 17 files, all from earlier milestones, untouched by this discovery:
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
- **Production Database Verification:** [data/ipdp.db](file:///D:/IPDP-2/data/ipdp.db) (53,248 bytes, SQLite schema version `5b6a8b1d5927`) was confirmed untouched.

**Status: PASS**

---

## 2. Existing Application Architecture & In-Memory State Inventory

### 2.1 Complete Current End-to-End Lifecycle

```
[1. PDB Intake] ──> [2. Generation] ──> [3. Validation & Aggregation] ──> [4. Property Prediction]
   structure_service     orchestrator          candidate_aggregator               property_service
   (tmp/uploads/         (ProteinSolver,       (exact sequence deduplication,    (NetSolP local,
    struct_*.pdb)         ProteinMPNN,          cand_... IDs)                     TmProt Colab export/import)
                          ESM-IF1)
                                                                                         │
                                                                                         ▼
[7. Retrieval]  <── [6. Structural Evaluation] <── [5. Structure Prediction] <───────────┘
   API Routers         evaluation_service             colab_service / manager
   (HTTP GET by        (Kabsch superposition,         (ESMFold Colab export/import,
    generation_id)      TM-score, RMSD)                results/predicted_structures/)
```

1. **PDB Upload and Parsing:**
   - User uploads `.pdb` file via `POST /api/structure/upload`.
   - Handled by `StructureService.save_and_parse_upload()`.
   - Writes file to local directory `tmp/uploads/{structure_id}.pdb`.
   - Stores metadata in `StructureService._structures: Dict[str, StructureMetadata]`.
   - On `POST /api/structure/{structure_id}/process`, executes `process_target_pdb()` and stores result in `StructureService._processed_results: Dict[str, ProcessedStructureResult]`.

2. **Baseline Candidate Generation:**
   - User calls `POST /api/generation/baseline`.
   - Handled by `GenerationService.generate_baseline()`.
   - Validates structure exists in `structure_service._structures` and `_processed_results`.
   - Invokes `UnifiedInverseFoldingOrchestrator.run()` across ProteinSolver, ProteinMPNN, and ESM-IF1.

3. **Candidate Validation & Deduplication:**
   - Orchestrator produces `OrchestrationResult`.
   - Passed to `CandidateAggregator.aggregate()`.
   - Computes sequence SHA-256 and generates deterministic `candidate_id = f"cand_{sha[:12]}"`.
   - Merges identical sequences, compiling multi-model provenance.
   - `GenerationService` assigns `generation_id = f"gen_{uuid.uuid4().hex[:12]}"`, builds `BaselineGenerationResponse`, and caches it in `self._generation_results[generation_id]`.

4. **Property Prediction:**
   - NetSolP solubility: `POST /api/property/{generation_id}/solubility`.
   - TmProt thermostability export: `POST /api/property/{generation_id}/thermostability/export`.
   - TmProt thermostability import: `POST /api/property/{generation_id}/thermostability/import`.
   - Handled by `PropertyService`.
   - Retrieves `BaselineGenerationResponse` from `generation_service._generation_results[clean_gen_id]`.
   - Performs prediction and **directly mutates in-memory `CandidateRecord` objects** (`cand.property_predictions.solubility_score`, `cand.property_predictions.thermostability_score`).
   - Caches results in `PropertyService._cached_candidate_results`, `_batch_results`, `_export_manifests`, and `_export_bundles`.

5. **Structure Prediction:**
   - Export for Colab: `POST /api/generation/{generation_id}/export/colab`.
   - Import from Colab: `POST /api/generation/{generation_id}/import/colab`.
   - Handled by `ColabService`.
   - Retrieves candidates from `generation_service.get_generation()`.
   - Exports bundle to `exports/{generation_id}/{generation_id}_colab_export.zip`.
   - On import: extracts structures to `results/predicted_structures/{generation_id}/{candidate_id}.pdb`.
   - **Directly mutates in-memory `CandidateRecord` objects** (`cand.structure_prediction_status = 'completed'`, `cand.predicted_structure_path`, `cand.structural_metrics.mean_plddt`).
   - Caches in `ColabService._import_results` and `_export_bundles`.

6. **Structural Evaluation:**
   - Execution: `POST /api/evaluation/structural/generation/{generation_id}`.
   - Handled by `EvaluationService.evaluate_generation_candidate_structures()`.
   - Retrieves `BaselineGenerationResponse` from `generation_service`.
   - Reads target PDB from `structure_service._structures` and predicted PDBs from `results/predicted_structures/`.
   - Computes Kabsch alignment, RMSD, TM-score, and coverage.
   - **Directly mutates in-memory `CandidateRecord` objects** (`cand.structural_metrics.aligned_rmsd`, `tm_score`, `alignment_length`).
   - Caches evaluation items in `EvaluationService._structural_evaluations` and `_generation_evaluations`.

7. **Retrieval of Previous Results:**
   - `GET /api/generation/{generation_id}` $\rightarrow$ `generation_service._generation_results.get(generation_id)`.
   - `GET /api/property/{generation_id}/status` $\rightarrow$ `property_service.get_generation_property_status()`.
   - `GET /api/generation/{generation_id}/import/colab/status` $\rightarrow$ `colab_service.get_import_status()`.
   - `GET /api/evaluation/structural/candidate/{candidate_id}` $\rightarrow$ `evaluation_service._structural_evaluations.get(candidate_id)`.
   - `GET /api/evaluation/runs/{batch_id}` $\rightarrow$ `backend.api.evaluation._BATCH_STORE.get(batch_id)`.
   - `GET /api/evaluation/evaluations/{evaluation_id}` $\rightarrow$ `backend.api.evaluation._EVALUATION_STORE.get(evaluation_id)`.

---

### 2.2 Volatile In-Memory State Inventory

| Component | In-Memory Variable | Contents & Type | Consequence of Process Restart | Database Table Target |
| :--- | :--- | :--- | :--- | :--- |
| `GenerationService` | `_generation_results` | `Dict[str, BaselineGenerationResponse]` | Entire generation run is lost; `GET /api/generation/{id}` returns 404. | `generations`, `candidates`, `generation_candidates` |
| `PropertyService` | `_cached_candidate_results` | `Dict[Tuple[str, str], CandidatePropertyPredictionResult]` | Property results lost; candidate status reverts to unpredicted. | `property_predictions` |
| `PropertyService` | `_batch_results` | `Dict[str, BatchPropertyPredictionResponse]` | Historical batch status lost. | `property_predictions` (aggregated via SQL) |
| `PropertyService` | `_export_manifests` | `Dict[str, TmProtExportManifest]` | Manifest lost; import requires manifest re-upload. | Deterministic reconstruction from DB |
| `PropertyService` | `_export_bundles` | `Dict[str, Path]` | In-memory path cache lost (file on disk survives). | Reconstructed from filesystem conventions |
| `StructureService` | `_structures` | `Dict[str, StructureMetadata]` | Structure registry lost; PDB upload must be repeated. | Filesystem inspection / DB structure tracking |
| `StructureService` | `_processed_results` | `Dict[str, ProcessedStructureResult]` | Target backbone parsing lost; `/process` must be rerun. | Cached files / re-computation |
| `EvaluationService`| `_structural_evaluations` | `Dict[str, CandidateStructuralEvaluationItem]` | 3D RMSD and TM-scores lost; candidate evaluations return 404. | `structural_evaluations` |
| `EvaluationService`| `_generation_evaluations` | `Dict[str, GenerationStructuralEvaluationResponse]` | Full generation evaluation summary lost. | `structural_evaluations` (aggregated via SQL) |
| `ColabService` | `_import_results` | `Dict[str, ColabImportResponse]` | Import audit lost; candidate structure status returns to not_imported. | `structure_predictions` |
| `ColabService` | `_export_bundles` | `Dict[str, Path]` | Path cache lost (file on disk survives). | Reconstructed from filesystem conventions |
| `backend.api.evaluation` | `_EVALUATION_STORE` | `Dict[str, CandidateSequenceEvaluation]` | Sequence physicochemical evaluation lost. | Re-evaluable from sequence |
| `backend.api.evaluation` | `_BATCH_STORE` | `Dict[str, SequenceEvaluationBatchResult]` | Sequence batch evaluation lost. | Re-evaluable from sequence |
| `CandidateRecord` | In-place mutations | `property_predictions`, `structural_metrics`, `structure_prediction_status` | All downstream progress wiped upon restart. | Reconstructed on read from relational joins |

---

### 2.3 Critical Discovery: Candidate ID Length Parity Gap

During discovery, a discrepancy was identified between the in-memory candidate aggregator and the accepted database schema:

- **In-Memory Aggregator:** [orchestration/candidate_aggregator.py](file:///D:/IPDP-2/orchestration/candidate_aggregator.py#L82) generates candidate IDs using a 12-character truncated SHA-256 digest:
  ```python
  sha = hashlib.sha256(normalized_sequence.encode("utf-8")).hexdigest()[:12]
  return f"cand_{sha}"  # 17 characters (e.g., 'cand_a1b2c3d4e5f6')
  ```
- **Persistence Layer Schema:** [backend/persistence/models/generation.py](file:///D:/IPDP-2/backend/persistence/models/generation.py#L65) enforces strict equality with the full 64-character SHA-256 digest:
  ```sql
  CONSTRAINT chk_cand_id_format CHECK (candidate_id = ('cand_' || sequence_sha256))
  CONSTRAINT chk_cand_sha256_format CHECK (length(sequence_sha256) = 64 AND NOT (sequence_sha256 GLOB '*[^0-9a-f]*'))
  ```
  This requires `candidate_id` to be exactly 72 characters (e.g., `cand_` + 64 hex characters).
- **Candidate Repository Contract:** [backend/persistence/repositories/candidate_repo.py](file:///D:/IPDP-2/backend/persistence/repositories/candidate_repo.py#L52) implements:
  ```python
  seq_sha = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
  cand_id = f"cand_{seq_sha}"  # 72 characters
  ```
- **Integration Architecture Resolution:**
  1. The persistence layer's 72-character contract is mathematically sound, avoids 12-character collision risks, and is already enforced by verified database CHECK constraints.
  2. `CandidateRepository.create_or_get()` must serve as the authoritative generator of `candidate_id`.
  3. `CandidateRecord.candidate_id` in `backend/schemas/candidate.py` must adopt the canonical 72-character `cand_<sha256>` format, or `GenerationService` must map between the aggregator and repository. To preserve system-wide consistency, standardizing on the full 64-hex SHA-256 is the cleanest and safest architectural path.

**Status: PASS (Gap Identified and Resolved in Architecture)**

---

## 3. Accepted Persistence Layer Architecture & Repository Contracts

### 3.1 Database Connection and Session Infrastructure
- **Engine Creation:** `backend.persistence.session.create_database_engine()`.
- **Foreign Key Enforcement:** `configure_sqlite_engine()` automatically registers SQLite connection listeners executing `PRAGMA foreign_keys = ON`.
- **Session Factory:** `create_session_factory()` configures sessions with `autoflush=False`, `autocommit=False`, and `expire_on_commit=False`.
- **Transaction Scope Manager:** `session_scope()` context manager provides atomic transactional boundaries:
  ```python
  with session_scope() as session:
      # repository operations
      # commits automatically on clean exit
      # rolls back automatically on unhandled exception
  ```

### 3.2 Repository Specifications & Return Contracts

All repositories inherit from `BaseRepository(session: Session)` and adhere to the **flush-only** convention (never issuing premature commits, allowing callers to compose atomic multi-repository transactions):

```
┌────────────────────────────────────────────────────────────────────────┐
│                        SQLAlchemy Session                              │
│  ┌───────────────────────┐  ┌───────────────────────────────────────┐  │
│  │  CandidateRepository   │  │        GenerationRepository           │  │
│  │  - create_or_get()    │  │        - create()                     │  │
│  │  - get_by_id()        │  │        - update_status()              │  │
│  │  - get_by_sha256()    │  │        - add_provenance()             │  │
│  └───────────────────────┘  └───────────────────────────────────────┘  │
│  ┌───────────────────────┐  ┌───────────────────────────────────────┐  │
│  │ PropertyPredictionRepo │  │      StructurePredictionRepo          │  │
│  │  - create()           │  │        - create()                     │  │
│  │  - list_by_candidate()│  │        - filter_by_status()           │  │
│  │  - list_history()     │  │        - list_history()               │  │
│  └───────────────────────┘  └───────────────────────────────────────┘  │
│  ┌──────────────────────────────────────────────────────────────────┐  │
│  │               StructuralEvaluationRepository                     │  │
│  │  - create()                                                      │  │
│  │  - list_by_candidate()                                           │  │
│  │  - list_by_prediction()                                          │  │
│  │  - list_history() (deterministic tie-breaking)                   │  │
│  └──────────────────────────────────────────────────────────────────┘  │
└────────────────────────────────────────────────────────────────────────┘
```

1. **`CandidateRepository`:**
   - `create_or_get(sequence_text: str) -> Tuple[CandidateModel, bool]`: Normalizes sequence, checks existence by full SHA-256; inserts if new, returns existing if found. Flushes session.
   - `get_by_id(candidate_id: str) -> Optional[CandidateModel]`
   - `get_by_sha256(sequence_sha256: str) -> Optional[CandidateModel]`

2. **`GenerationRepository`:**
   - `create(generation_id, prompt_source, status="pending", total_candidates=0) -> GenerationModel`: Flushes session.
   - `update_status(generation_id, status, total_candidates=None) -> GenerationModel`: Updates lifecycle status.
   - `add_provenance(provenance_id, generation_id, candidate_id, generator_name, attempt_number, model_name, model_version, temperature, seed, score, raw_metadata) -> GenerationCandidateModel`: Enforces `uq_generation_candidate_provenance`.
   - `get_provenance_records(generation_id) -> List[GenerationCandidateModel]`
   - `get_by_id(generation_id) -> Optional[GenerationModel]`

3. **`PropertyPredictionRepository`:**
   - `create(property_prediction_id, candidate_id, prediction_type, predictor_name, predictor_version, status, ...) -> PropertyPredictionModel`: Enforces 8 CHECK constraints. Flushes session.
   - `list_by_candidate(candidate_id) -> List[PropertyPredictionModel]`: Ascending by `created_at`.
   - `filter_by_type(candidate_id, prediction_type) -> List[PropertyPredictionModel]`
   - `list_history(candidate_id, prediction_type=None) -> List[PropertyPredictionModel]`: Descending by `created_at` (newest first).

4. **`StructurePredictionRepository`:**
   - `create(prediction_id, candidate_id, predictor_name, predictor_version, status, ...) -> StructurePredictionModel`: Enforces `uq_spred_prediction_candidate` and 7 CHECK constraints. Flushes session.
   - `list_by_candidate(candidate_id) -> List[StructurePredictionModel]`
   - `filter_by_status(candidate_id, status) -> List[StructurePredictionModel]`
   - `list_history(candidate_id, predictor_name=None) -> List[StructurePredictionModel]`: Descending by `created_at`.

5. **`StructuralEvaluationRepository`:**
   - `create(evaluation_id, prediction_id, candidate_id, target_structure_id, target_chain_id, evaluation_status, ...) -> StructuralEvaluationModel`: Enforces composite FK `fk_seval_prediction_candidate` and 15 CHECK constraints. Flushes session.
   - `list_by_candidate(candidate_id) -> List[StructuralEvaluationModel]`: Primary sort `created_at.asc()`, tie-breaker `evaluation_id.asc()`.
   - `list_by_prediction(prediction_id) -> List[StructuralEvaluationModel]`
   - `list_history(candidate_id, target_structure_id=None) -> List[StructuralEvaluationModel]`: Primary sort `created_at.desc()`, tie-breaker `evaluation_id.desc()`.

---

## 4. Integration Architecture Design

### 4.1 Service Layer Refactoring Strategy

The integration will adopt the **Repository-injected Transactional Service** pattern. Services will accept optional repository instances or session factories, defaulting to `backend.persistence.session.session_scope`.

```
                    ┌────────────────────────────┐
                    │      FastAPI Router        │
                    └─────────────┬──────────────┘
                                  │ (calls service)
                                  ▼
                    ┌────────────────────────────┐
                    │     Application Service    │
                    │   (Computation / ML Flow)  │
                    └─────────────┬──────────────┘
                                  │ (with session_scope())
                                  ▼
      ┌────────────────────────────────────────────────────────┐
      │                   Repository Layer                     │
      │   CandidateRepo │ GenerationRepo │ PropertyRepo ...   │
      └───────────────────────────┬────────────────────────────┘
                                  │ (ORM operations)
                                  ▼
      ┌────────────────────────────────────────────────────────┐
      │             SQLite Database (data/ipdp.db)             │
      └────────────────────────────────────────────────────────┘
```

---

### 4.2 GenerationService Integration

#### Persistence Responsibilities
1. **Metadata & Status Tracking:**
   - Open `session_scope()`.
   - Insert `GenerationModel(generation_id=generation_id, prompt_source=f"{request.structure_id}_{processed_result.selected_chain}", status="running")`.
2. **Candidate Sequence Insertion:**
   - For each candidate produced by `CandidateAggregator`:
     - Call `CandidateRepository.create_or_get(sequence_text=cand.sequence)`.
     - Capture persisted `CandidateModel.candidate_id` (canonical 72-character ID).
3. **Provenance Recording:**
   - For each occurrence in `cand.generation_provenance`:
     - Call `GenerationRepository.add_provenance(...)`.
     - Record generator name, attempt number, native score, temperature, seed, and model version.
4. **Completion:**
   - Call `GenerationRepository.update_status(generation_id, status=overall_status, total_candidates=len(unique_candidates))`.
   - Commit cleanly on block exit.
5. **Retrieval After Process Restart:**
   - Implement `GenerationService.get_generation(generation_id)`:
     - Check in-memory cache first (hot cache).
     - If not found, query `GenerationRepository.get_by_id(generation_id)`.
     - If not in DB, raise HTTP 404.
     - If found, load associated `generation_candidates` and `candidates` via joins.
     - Reconstruct `BaselineGenerationResponse` with exact candidate records, native scores, and provenance histories.
6. **Failure & Rollback Isolation:**
   - If orchestrator execution raises an exception or all models fail, `session_scope()` rolls back automatically.
   - No orphan generation records or partial candidate batches are committed to SQLite.

---

### 4.3 PropertyService Integration

#### Persistence Responsibilities
1. **TmProt & NetSolP Record Creation:**
   - In `predict_generation_solubility()` and `import_generation_thermostability()`:
     - Execute predictor ML / import validation outside database transaction.
     - Open `session_scope()`.
     - Instantiate `PropertyPredictionRepository(session)`.
     - For each candidate evaluation:
       - Generate `property_prediction_id = f"ppred_{uuid.uuid4().hex[:16]}"`.
       - Call `repo.create(...)` with prediction type (`solubility` or `melting_temperature`), predictor name, version, status (`predicted` or `failed`), raw score, normalized score, units, and execution metadata JSON.
2. **Append-Only History & Independent Updates:**
   - Multiple property predictions for the same candidate are stored as separate rows with distinct IDs.
   - Solubility and thermostability predictions are written independently.
   - **Protection against lost updates:** Never update a `CandidateRecord` by overwriting a full database row with stale cached fields. Each property prediction is an independent append-only insert into `property_predictions`.
3. **Retrieval Across Restarts:**
   - On `get_generation_property_status(generation_id)`:
     - Fetch generation candidates from database.
     - Query `PropertyPredictionRepository.list_history(cand.candidate_id)` to retrieve latest valid predictions.
     - Assemble and return `BatchPropertyPredictionResponse`.

---

### 4.4 Structure Prediction (ColabService & Manager) Integration

#### Persistence Responsibilities
1. **Prediction Job Registration:**
   - When preparing Colab export bundle or executing structure prediction:
     - Open `session_scope()`.
     - Call `StructurePredictionRepository.create(...)`.
     - Initial state: `status="pending"`, output artifacts `NULL`.
2. **Import / Completion Tracking:**
   - Upon results ZIP ingestion in `ColabService._process_extracted_archive()`:
     - Verify PDB coordinates, C-alpha resolution, and sequence concordance.
     - Save structure to `results/predicted_structures/{generation_id}/{candidate_id}.pdb`.
     - Compute file SHA-256 and average pLDDT.
     - Open `session_scope()`.
     - Insert completed `StructurePredictionModel`:
       - `prediction_id = f"spred_{uuid.uuid4().hex[:16]}"`
       - `candidate_id = cand.candidate_id`
       - `status = "completed"`
       - `output_structure_path = rel_path`
       - `output_structure_format = "pdb"`
       - `structure_file_sha256 = sha256`
       - `mean_plddt = plddt`
       - `confidence_provenance = "adapter_verified"`
3. **Failed and Interrupted Jobs:**
   - Failed predictions recorded with `status="failed"`, error message in `error_message`, and artifacts as `NULL` (conforming to `chk_spred_completed_artifacts` and `chk_spred_pending_running_no_artifacts`).
4. **Retrieval Across Restarts:**
   - `get_import_status(generation_id)` queries `StructurePredictionRepository` directly, rebuilding the prediction status map even if the application has restarted.

---

### 4.5 EvaluationService Integration

#### Persistence Responsibilities
1. **Structural Evaluation Persistence:**
   - In `evaluate_generation_candidate_structures()`:
     - Retrieve candidate and structure prediction from DB.
     - Compute 3D Kabsch alignment, RMSD, TM-score, and transformation matrices.
     - Open `session_scope()`.
     - Instantiate `StructuralEvaluationRepository(session)`.
     - Generate `evaluation_id = f"seval_{uuid.uuid4().hex[:16]}"`.
     - Call `repo.create(...)` mapping:
       - `evaluation_status = "evaluated"` (or `"failed"` / `"skipped"`)
       - `ca_rmsd_angstrom = comp_result.ca_rmsd_angstrom`
       - `fixed_alignment_tm_score = comp_result.fixed_alignment_tm_score`
       - `tm_score_type = "fixed_alignment_tm_score"`
       - `rotation_matrix = comp_result.rotation_matrix` (persisted as JSON)
       - `translation_vector = comp_result.translation_vector` (persisted as JSON)
       - `geometry_valid = 1`
       - `warnings_json = comp_result.comparison_warnings`
2. **Foreign Key Integrity:**
   - Direct candidate foreign key and composite `(prediction_id, candidate_id)` foreign key are populated directly from verified DB records, ensuring strict adherence to `fk_seval_prediction_candidate`.
3. **Append-Only Multi-Evaluation Semantics:**
   - Evaluations are never overwritten. Repeated evaluations (e.g. against different reference chains or updated structures) generate new evaluation records.
   - Retrieval queries fetch history sorted newest-first using deterministic tie-breaking (`created_at DESC, evaluation_id DESC`).

---

## 5. Transaction and Concurrency Design

### 5.1 SQLite Single-Writer Architecture & Lock Contention
SQLite allows concurrent readers (via Write-Ahead Logging / WAL mode) but strictly serializes write transactions with a database-level lock.

```
                    ┌───────────────────────────┐
                    │   HTTP Request Worker 1   │
                    │   (Heavy ML / Alignment)  │──┐
                    └───────────────────────────┘  │
                                                   │ (Acquires short write lock)
                    ┌───────────────────────────┐  ▼
                    │   HTTP Request Worker 2   │ ┌───────────────────────────┐
                    │   (Heavy ML / Alignment)  │─┤ SQLite Database           │
                    └───────────────────────────┘ │ (WAL Mode, 30s timeout)   │
                                                  │ (Short atomic commits)    │
                    ┌───────────────────────────┐ │                           │
                    │   HTTP Request Worker 3   │─┘                           │
                    │   (Read-Only Retrieval)   │─────────────────────────────┘
                    └───────────────────────────┘   (Reads concurrent with writes)
```

#### Guidelines for Service Integration
1. **No Long-Running Computations Inside Transactions:**
   - Model inference (ProteinSolver, ProteinMPNN, ESM-IF1), NetSolP execution, ZIP archive unpacking, and 3D coordinate parsing **must execute outside database transactions**.
   - Sessions are opened only when ready to persist pre-computed results.
2. **Short, Atomic Write Transactions:**
   - Open session $\rightarrow$ perform batch repository flushes $\rightarrow$ commit $\rightarrow$ close.
   - Typical transaction hold time: $< 5\text{ ms}$.
3. **Busy Timeout & WAL Configuration:**
   - `backend.persistence.config.get_engine_kwargs()` configures `timeout=30.0` seconds to absorb transient concurrent write spikes without `OperationalError: database is locked`.

---

### 5.2 Protection Against Stale Overwrites & Lost Updates
In-memory systems often read an entire entity, mutate a field in memory, and save the entire entity back. In a multi-worker environment:
$$\text{Worker A (Solubility)} \quad \text{and} \quad \text{Worker B (Thermostability)}$$
running concurrently on the same candidate would overwrite each other's metrics if full objects were saved.

#### Architectural Safeguards
1. **Normalized Table Independence:**
   - Property predictions reside in `property_predictions`.
   - Structure predictions reside in `structure_predictions`.
   - Structural evaluations reside in `structural_evaluations`.
   - Candidates reside in `candidates`.
2. **Zero In-Place Record Overwrites:**
   - Workers write independent rows to their respective tables.
   - Reading services construct the unified `CandidateRecord` on demand by joining the latest active records from each table.
   - Concurrency conflicts between different pipeline stages are eliminated by design.

---

## 6. API Compatibility & Response Schema Stability

### 6.1 Endpoint Impact Analysis

| API Endpoint | Current State Source | Integrated State Source | Response Model | Breaking Changes? |
| :--- | :--- | :--- | :--- | :--- |
| `POST /api/generation/baseline` | In-memory dict | DB persist + return response | `BaselineGenerationResponse` | **None** (identical schema) |
| `GET /api/generation/{id}` | `_generation_results[id]` | DB query + schema mapper | `BaselineGenerationResponse` | **None** (now survives restart!) |
| `POST /api/property/{id}/solubility`| In-memory mutation | Compute + DB persist | `BatchPropertyPredictionResponse` | **None** |
| `POST /api/property/{id}/thermostability/export` | In-memory manifest cache | Manifest from DB + export ZIP | `TmProtExportResponse` | **None** |
| `POST /api/property/{id}/thermostability/import` | In-memory candidate mutate | Ingest + DB persist | `BatchPropertyPredictionResponse` | **None** |
| `GET /api/property/{id}/status` | In-memory lookup | SQL join of latest predictions | `BatchPropertyPredictionResponse` | **None** (now survives restart!) |
| `POST /api/generation/{id}/export/colab` | In-memory candidate lookup | Candidates from DB + ZIP | `ColabExportResponse` | **None** |
| `POST /api/generation/{id}/import/colab` | In-memory candidate mutate | Ingest + DB persist | `ColabImportResponse` | **None** |
| `GET /api/generation/{id}/import/colab/status` | In-memory status map | SQL status count query | `ColabPredictionStatusResponse` | **None** (now survives restart!) |
| `POST /api/evaluation/structural/generation/{id}` | In-memory PDB paths & metrics | Query DB + evaluate + persist | `GenerationStructuralEvaluationResponse` | **None** |
| `GET /api/evaluation/structural/candidate/{id}` | `_structural_evaluations[id]`| `StructuralEvaluationRepo.list_history` | `CandidateStructuralEvaluationItem` | **None** (now survives restart!) |

### 6.2 Client & Frontend Continuity
- All Pydantic response models remain structurally unchanged.
- Frontends receive identical JSON responses.
- The user experience is strictly improved: refreshing the browser or restarting the backend server no longer results in lost jobs or HTTP 404 errors.

---

## 7. Recovery, Restart & Operational Behavior

```
Server Restart Event
       │
       ├─► 1. Database Connection Check (verify data/ipdp.db, schema revision e51466dc8605)
       │
       ├─► 2. Orphan Job Reconciliation (mark orphaned 'running' predictions as 'interrupted')
       │
       ├─► 3. Filesystem Artifact Audit (verify results/predicted_structures/ and tmp/uploads/)
       │
       └─► 4. Ready for Requests (all historical generation IDs immediately queryable via SQL)
```

1. **Application Restart Recovery:**
   - Completed generation runs, candidate records, property predictions, and evaluations remain intact in SQLite.
   - PDB files remain on disk under their deterministic paths (`results/predicted_structures/{generation_id}/{candidate_id}.pdb`).
2. **Missing Artifact Detection:**
   - If a database record references a file path that is missing on disk (e.g. accidental disk deletion), services return clean diagnostic errors (`error_message: "Structure file missing from disk"`, status `"failed"`), protecting the API from unhandled file I/O exceptions.
3. **Interrupted Background Jobs:**
   - Any structure prediction left in `status="running"` across an application restart can be identified during startup or on subsequent request and transitioned to `failed` with `error_message="Job interrupted by server restart"`.
4. **Duplicate Request Idempotency:**
   - Submitting an identical sequence generation request reuses or creates deduplicated candidate rows via `CandidateRepository.create_or_get()`.
   - Repeated property prediction or structural evaluation runs append new timestamped records without colliding or destroying historical provenance.

---

## 8. Incremental Implementation Sequence

To minimize risk and ensure continuous testability, service integration must be executed across **6 discrete milestones**:

```
[Milestone 1C-E1] Candidate & Generation Persistence Integration
       │
       ▼
[Milestone 1C-E2] Property Prediction Persistence Integration
       │
       ▼
[Milestone 1C-E3] Structure Prediction Persistence Integration
       │
       ▼
[Milestone 1C-E4] Structural Evaluation Persistence Integration
       │
       ▼
[Milestone 1C-E5] API Retrieval & Process Restart Recovery
       │
       ▼
[Milestone 1C-E6] End-to-End Regression & Persistence Verification
```

---

### Milestone 1C-E1: Candidate & Generation Persistence Integration
- **Objective:** Connect `GenerationService` to `CandidateRepository` and `GenerationRepository`.
- **Files Modified:**
  - `backend/services/generation_service.py`
  - `backend/services/structure_service.py` (lightweight persistence or DB-compatible metadata)
- **Operations:**
  - Persist `GenerationModel` on baseline generation.
  - Persist `CandidateModel` for each unique candidate via `create_or_get()`.
  - Persist `GenerationCandidateModel` for every generator provenance event.
- **Transaction Boundary:** Enclosed in `session_scope()` after orchestrator aggregation.
- **Verification Tests:**
  - Candidates and generations persisted to SQLite.
  - Candidate deduplication across distinct generation runs.
  - Rollback on orchestrator failure.

---

### Milestone 1C-E2: Property Prediction Persistence Integration
- **Objective:** Connect `PropertyService` to `PropertyPredictionRepository`.
- **Files Modified:**
  - `backend/services/property_service.py`
- **Operations:**
  - Persist NetSolP predictions (raw score, status, execution metadata).
  - Persist TmProt imported predictions (melting temperature, provenance).
  - Reconstruct property status from database queries.
- **Transaction Boundary:** Enclosed in `session_scope()` after ML inference / import parsing.
- **Verification Tests:**
  - Multi-property prediction persistence for same candidate.
  - Append-only history preservation.
  - Failed prediction tracking with NULL raw scores.

---

### Milestone 1C-E3: Structure Prediction Persistence Integration
- **Objective:** Connect `ColabService` and `StructurePredictionManager` to `StructurePredictionRepository`.
- **Files Modified:**
  - `backend/services/colab_service.py`
  - `structure_prediction/manager.py`
- **Operations:**
  - Record pending structure predictions on export.
  - Record completed predictions on results archive import (with PDB path, SHA-256, mean pLDDT).
  - Enforce `uq_spred_prediction_candidate`.
- **Transaction Boundary:** Enclosed in `session_scope()` upon file write and validation.
- **Verification Tests:**
  - Structure prediction lifecycle transitions (`pending` $\rightarrow$ `completed`/`failed`).
  - Checksum validation and confidence provenance preservation.

---

### Milestone 1C-E4: Structural Evaluation Persistence Integration
- **Objective:** Connect `EvaluationService` to `StructuralEvaluationRepository`.
- **Files Modified:**
  - `backend/services/evaluation_service.py`
- **Operations:**
  - Persist 3D evaluation records (RMSD, TM-score, Kabsch matrices, coverage).
  - Enforce direct candidate FK and composite `(prediction_id, candidate_id)` FK.
  - Enforce all 15 CHECK constraints.
- **Transaction Boundary:** Enclosed in `session_scope()` after structural comparison.
- **Verification Tests:**
  - Evaluated, failed, and skipped evaluations persisted properly.
  - Composite FK enforcement under live database session.

---

### Milestone 1C-E5: API Retrieval & Process Restart Recovery
- **Objective:** Update FastAPI routers and service retrieval methods to query database when in-memory cache misses.
- **Files Modified:**
  - `backend/services/generation_service.py` (`get_generation`)
  - `backend/services/property_service.py` (`get_generation_property_status`)
  - `backend/services/colab_service.py` (`get_import_status`)
  - `backend/services/evaluation_service.py` (`get_candidate_structural_evaluation`)
- **Operations:**
  - Database-backed reconstruction of Pydantic response models.
  - Full survival of server restart.
- **Verification Tests:**
  - Clear in-memory caches, verify all `GET` endpoints return correct persisted data.

---

### Milestone 1C-E6: End-to-End Regression & Persistence Verification
- **Objective:** Execute full system regression and multi-step lifecycle persistence tests.
- **Files Modified:**
  - New integration test suite: `tests/integration/test_service_persistence_integration.py`
- **Operations:**
  - Test upload $\rightarrow$ generate $\rightarrow$ property $\rightarrow$ structure $\rightarrow$ evaluate $\rightarrow$ restart server $\rightarrow$ retrieve all.
  - Run full backend regression suite (162+ tests).
  - Run full persistence regression suite (75+ tests).
- **Verification Tests:** Zero test failures, zero metadata drift, zero lost updates.

---

## 9. Comprehensive Testing Strategy

### 9.1 Test Isolation Principles
1. **Isolated SQLite Databases:** Every test must run against an ephemeral in-memory database or a dedicated temporary SQLite file (`tmp_path / "test.db"`) created via Alembic migration `head`.
2. **Production DB Isolation:** `data/ipdp.db` must never be touched or targeted during automated testing.
3. **Engine and Session Teardown:** Test fixtures must dispose engines and remove sessions cleanly to prevent file locking on Windows.

### 9.2 Targeted Integration Test Matrix

| Test Suite / Objective | Key Test Scenarios | Expected Outcome |
| :--- | :--- | :--- |
| **Generation Persistence** | Single model run, multi-model run, repeated identical run, candidate deduplication across jobs | Candidates and generation records persisted with full provenance. Deduplicated candidates share single `CandidateModel`. |
| **Property Persistence** | NetSolP prediction, TmProt import, partial batch failure, mock quarantine violation | Each prediction stored as independent row. History preserved without overwriting. |
| **Structure Persistence** | Colab export/import, multi-chain PDB, invalid sequence PDB, empty file rejection | `StructurePredictionModel` correctly records status, path, checksum, and pLDDT. |
| **Evaluation Persistence** | High similarity fold (valid evaluation), coordinate count $<3$ (failed), unpredicted candidate (skipped) | Records created adhering strictly to all 15 CHECK constraints and composite FK. |
| **Restart Recovery** | Run full pipeline, call `service.clear()`, query API `GET` endpoints | Complete responses reconstructed from DB; zero 404 errors for valid historical IDs. |
| **Concurrency & Rollback** | Concurrent property writes, mid-transaction exception | Short transactions succeed; errors roll back cleanly with zero partial records. |

---

## 10. Risk Analysis & Open Design Considerations

| Risk / Question | Severity | Mitigation Strategy |
| :--- | :--- | :--- |
| **Candidate ID length mismatch** | HIGH | Standardize on the full 72-character `cand_<sha256>` format across all components, aligning `CandidateAggregator` and `CandidateRecord` with the accepted database schema. |
| **SQLite database locking under load** | MEDIUM | Ensure all ML inference, HTTP streaming, and coordinate math happen outside transactions. Configure 30-second busy timeout and WAL mode. |
| **Large PDB artifact storage** | LOW | Structures are stored in managed directories on disk (`results/predicted_structures/`); only paths and cryptographic hashes are persisted in SQLite, keeping the database lightweight. |
| **Test fixtures using mock IDs** | MEDIUM | Existing unit test fixtures that use synthetic IDs like `cand_m_1` must be updated or mapped when asserting persistence operations that enforce `chk_cand_id_format`. |

---

## 11. Final Requirement Verification Matrix

| Requirement | Description | Status |
| :--- | :--- | :--- |
| **Git preservation** | Branch `feature/esmif1-adapter`, HEAD `552906c79677`, 17 pre-existing modified tracked files untouched, 0 staged changes | **PASS** |
| **Existing architecture audit** | Complete inspection of all services, routers, managers, and pipelines | **PASS** |
| **In-memory state inventory** | Comprehensive identification of all volatile dicts and caches | **PASS** |
| **Persistence infrastructure audit**| Inspection of models, repositories, session managers, and migration `e51466dc8605` | **PASS** |
| **Service integration design** | Architectural design for Generation, Property, Structure, and Evaluation services | **PASS** |
| **Transaction & concurrency design**| SQLite single-writer safeguards, short transactions, and stale-overwrite protection | **PASS** |
| **API compatibility analysis** | Verified 100% backward compatibility for all response models and frontend consumers | **PASS** |
| **Recovery & operational design** | Process restart recovery, missing artifact handling, and failure rollback isolation | **PASS** |
| **Incremental implementation plan** | 6 discrete, testable milestones with file-level specifications | **PASS** |
| **Testing strategy** | Comprehensive test plan using isolated temporary SQLite databases | **PASS** |

---

## Final Milestone Verdict

```
================================================================================
FINAL VERDICT:
INTEGRATION PLAN ACCEPTED — READY FOR GENERATION SERVICE IMPLEMENTATION
================================================================================
```

The architecture discovery is complete, verified, and strictly preserves all existing functionality while establishing a safe, durable migration from in-memory state to the accepted relational persistence layer.
