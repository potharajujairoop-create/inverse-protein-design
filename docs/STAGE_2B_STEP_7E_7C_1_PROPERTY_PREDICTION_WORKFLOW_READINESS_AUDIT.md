# Stage 2B – Step 7E-7C-1: Property Prediction Workflow Integration Readiness Audit

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Audit Timestamp:** 2026-11-15T19:37:00Z  
**Audit Status:** STRICTLY READ-ONLY ARCHITECTURAL & INTEGRATION AUDIT  
**Audit Outcome:** `READY WITH SPECIFIED PREREQUISITES`

---

## Executive Summary

This audit evaluates the architectural readiness for integrating the completed biophysical property predictors—**TmProt** (protein thermostability / melting temperature $T_m$) and **NetSolP** (aqueous solubility propensity in *E. coli*)—into the inverse protein design pipeline application layer.

Both predictor adapters have been independently verified in prior milestones:
- **NetSolP Distilled Real CPU Runner** (Milestones 7E-7B through 7E-7B-4): Verified CPU inference out-of-process via official upstream CLI `predict.py`, single-subprocess batching, sequence pre-screening, per-result provenance, and candidate-level provenance serialization.
- **TmProt Batch Exporter & Importer** (Milestones 7D-1 through 7D-1-3): Verified deterministic candidate FASTA/manifest export, Colab GPU batch execution helper, strict hash-verified return manifest ingestion, sequence concordance checks, finite score validation, and mock quarantine.

The purpose of this audit is to map the exact end-to-end execution path, examine data contracts, verify mock and provenance isolation, identify missing service and API components, formulate a comprehensive test matrix, and determine whether the system is ready for the Step 7E-7C integration milestone.

---

## 1. Preservation Preflight

A preflight inspection of the git repository was conducted prior to inspecting files:
- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Working Tree State:**
  - 17 modified tracked files
  - 0 staged files
  - 208 untracked files
  - Total porcelain entries: 225
- **Execution Mode:** Strictly read-only; zero files modified, zero packages installed, zero network requests, zero Git commits or pushes.

---

## 2. End-to-End Architecture & Call Path Trace

The execution path was traced across the entire lifecycle from candidate generation through candidate metrics update:

```
[Target Structure Upload / PDB]
            │
            ▼
[POST /api/generation/baseline] ───► GenerationService.generate_baseline()
                                                │
                                                ├─► UnifiedInverseFoldingOrchestrator.run()
                                                ├─► CandidateAggregator.aggregate()
                                                ▼
                             [BaselineGenerationResponse]
                             (Holds Candidates with default empty PropertyPredictionMetrics)
                             Cached in GenerationService._generation_results[generation_id]
                                                │
       ┌────────────────────────────────────────┴────────────────────────────────────────┐
       ▼                                                                                 ▼
[NetSolP Solubility Prediction]                                            [TmProt Thermostability Prediction]
Synchronous Out-of-Process CPU Execution                                  Asynchronous / Colab Batch GPU Workflow
       │                                                                                 │
       ▼                                                                                 ▼
NetSolPAdapter.predict_batch()                                             TmProtBatchExporter.export_batch()
       │                                                                                 │
       ▼                                                                                 ▼
NetSolPRealRunner (isolated python)                                       Remote Colab GPU Run (manifest + fasta)
       │                                                                                 │
       ▼                                                                                 ▼
PropertyScoreResult (solubility)                                           TmProtBatchImporter.import_from_archive()
       │                                                                                 │
       └────────────────────────────────────────┬────────────────────────────────────────┘
                                                │
                                                ▼
                         [Property Prediction Aggregator]
                  build_candidate_property_prediction(candidate_id, ...)
                                                │
                                                ▼
                             [CandidatePropertyPredictionResult]
                                overall_status: completed / partially_completed / failed
                                thermostability: PropertyScoreResult (or None)
                                solubility: PropertyScoreResult (or None)
                                is_mock: bool
                                                │
                                                ▼
                         CandidatePropertyPredictionResult.to_candidate_metrics()
                                                │
                                                ▼
                         CandidateRecord.property_predictions
                         (PropertyPredictionMetrics updated in-place)
                                                │
                                                ▼
                         [API Serialization & Retrieval]
                         - BatchPropertyPredictionResponse
                         - BaselineGenerationResponse (via GET /api/generation/{generation_id})
```

### Detailed Trace by Component:

1. **Candidate Generation:**
   - **Endpoint:** `POST /api/generation/baseline` in `backend/api/generation.py`
   - **Service Method:** `GenerationService.generate_baseline(request: BaselineGenerationRequest) -> BaselineGenerationResponse` in `backend/services/generation_service.py`
   - **Orchestration:** `UnifiedInverseFoldingOrchestrator.run(...)` runs ProteinSolver, ProteinMPNN, and ESM-IF1.
   - **Aggregation:** `CandidateAggregator.aggregate(orchestration_result)` in `orchestration/candidate_aggregator.py` deduplicates identical sequences and merges model provenance.
   - **Candidate Construction:** Emits `unique_candidates: List[CandidateRecord]`, each initialized with default empty `property_predictions: PropertyPredictionMetrics()`.

2. **Candidate Storage and Retrieval:**
   - **Storage Location:** In-memory registry `GenerationService._generation_results: Dict[str, BaselineGenerationResponse]`.
   - **Keying:** Keyed by unique `generation_id` (`f"gen_{uuid.uuid4().hex[:12]}"`).
   - **Retrieval:** `GenerationService.get_generation(generation_id: str)` and `GET /api/generation/{generation_id}`.
   - **Limitation:** In-memory storage conforms to the project's zero-DB stateless design (matching `structure_service._structures` and `colab_service._import_results`).

3. **Property Prediction Service (Integration Gap Identified):**
   - **Current State:** There is currently **no dedicated `PropertyService`** in `backend/services/`.
   - **Existing Evaluation Service:** `backend/services/evaluation_service.py` is dedicated exclusively to 3D structural evaluation (`evaluate_generation_candidate_structures`).
   - **Required Addition:** A dedicated service (`backend/services/property_service.py`) must be introduced to orchestrate NetSolP, TmProt export/import, result aggregation, and candidate updates.

4. **TmProt Adapter Invocation:**
   - **Files:** `property_prediction/thermostability/batch_exporter.py` and `batch_importer.py`.
   - **Export Method:** `TmProtBatchExporter.export_batch(candidates, job_id, ...)` generates deterministic `manifest.json`, `candidates.fasta`, and optional ZIP bundle.
   - **Execution Model:** Real inference runs on remote GPU (Google Colab) using `notebooks/tmprot_batch_inference.ipynb` and `colab_batch_helper.py`.
   - **Import Method:** `TmProtBatchImporter.import_from_archive_or_path(source, export_manifest) -> TmProtBatchImportResponse`.
   - **Conversion:** `TmProtBatchImporter.to_property_score_results(import_resp)` maps to `Dict[str, PropertyScoreResult]`.

5. **NetSolP Adapter Invocation:**
   - **File:** `property_prediction/solubility/netsolp_adapter.py`.
   - **Class:** `NetSolPAdapter(BasePropertyPredictor)`.
   - **Method:** `NetSolPAdapter.predict_batch(sequences: List[str]) -> List[PropertyScoreResult]`.
   - **Runner:** `NetSolPRealRunner` in `property_prediction/solubility/netsolp_runner.py` executes out-of-process in isolated interpreter `D:\NetSolP-CPU-ENV\Scripts\python.exe`.
   - **Prescreening:** Sequences with invalid residues or length $> 1022$ are partitioned out before subprocess invocation, preventing pipeline abortion.

6. **Property Result Aggregation:**
   - **Contract:** `backend/schemas/property.py` defines `CandidatePropertyPredictionResult` and factory `build_candidate_property_prediction(...)`.
   - **Status Logic:**
     - Both succeed (`status == "predicted"`) $\implies$ `overall_status = "completed"`
     - One succeeds $\implies$ `overall_status = "partially_completed"`
     - Neither succeeds $\implies$ `overall_status = "failed"`
   - **Mock Propagation:** `is_mock = True` if either predictor has `is_mock=True`.

7. **Candidate Metrics Update:**
   - **Method:** `CandidatePropertyPredictionResult.to_candidate_metrics() -> Dict[str, Any]` exports fields matching `PropertyPredictionMetrics`.
   - **Candidate Mutator:** Targets candidate in `generation_service._generation_results[generation_id].candidates` and updates `candidate.property_predictions`:
     - `thermostability_score`
     - `thermostability_predictor`
     - `thermostability_provenance`
     - `solubility_score`
     - `solubility_predictor`
     - `solubility_provenance`
     - `is_mock`
   - **Provenance Invariant:** Candidate `generation_provenance` and `model_scores` remain strictly untouched.

8. **API Response Serialization:**
   - **Contract:** `BatchPropertyPredictionResponse` in `backend/schemas/property.py` (fields: `batch_id`, `generation_id`, `status`, `total_candidates`, `completed_candidates`, `partially_completed_candidates`, `failed_candidates`, `items: List[CandidatePropertyPredictionResult]`, `timestamp`).
   - Candidate updates are immediately serialized when fetching generation via `GET /api/generation/{generation_id}`.

---

## 3. TmProt Integration Readiness

| Inspection Criteria | Assessment | Evidence / Reference |
| :--- | :--- | :--- |
| **Batch Exporter Availability** | Fully Verified | `TmProtBatchExporter` in `property_prediction/thermostability/batch_exporter.py` handles candidate export, sequence validation, length check ($\le 510$), SHA-256 generation, and deterministic ZIP packaging. |
| **Batch Importer Availability** | Fully Verified | `TmProtBatchImporter` in `property_prediction/thermostability/batch_importer.py` validates manifests, checks SHA-256 hashes against original sequence, rejects NaN/Inf, and enforces units (`°C`). |
| **Sequence Mapping & Disambiguation** | Fully Verified | Candidate ID and SHA-256 matching guarantee exact return mapping; unexpected or duplicate IDs trigger rejections. |
| **Provenance Preservation** | Fully Verified | Returns pinned revisions: adapter `02d4c12b`, base ESM2 `08e4846e`, scientific generalization warning, and licensing notice. |
| **Mock vs Real Separation** | Strictly Quarantined | Local mock predictor `MockThermostabilityPredictor` (`property_prediction/mock.py`) sets `is_mock=True` and is strictly quarantined. Real inference uses remote Colab batch execution. |
| **Required Colab / Offline Files** | Fully Available | Notebook `notebooks/tmprot_batch_inference.ipynb`, runtime helper `colab_batch_helper.py`, verified Colab run in `exports/tmprot_batch_real_001/`. |
| **Effective Sequence Length Limits** | Strictly Enforced | Sequences $> 510$ residues are rejected before export to prevent silent upstream ESM2 tokenizer truncation (`MAX_TMPROT_UNTRUNCATED_RESIDUES = 510`). |

---

## 4. NetSolP Integration Readiness

| Inspection Criteria | Assessment | Evidence / Reference |
| :--- | :--- | :--- |
| **Adapter Instantiation** | Ready | `NetSolPAdapter(config=..., runner=...)` in `property_prediction/solubility/netsolp_adapter.py`. Defaults to `NetSolPConfig()` and `NetSolPRealRunner`. |
| **Configuration Precedence** | Ready | Constructor argument $\to$ Environment variable (`NETSOLP_PYTHON`, `NETSOLP_SOURCE_DIR`, `NETSOLP_CHECKPOINT_DIR`) $\to$ Fail-safe `is_available=False`. |
| **Batch Prediction Method** | Ready | `NetSolPAdapter.predict_batch(sequences: List[str]) -> List[PropertyScoreResult]` executes a single out-of-process subprocess for all valid sequences. |
| **Provenance Flow** | Ready | `PropertyScoreResult.provenance` contains structured dict (`predictor_name`, `model_variant`, `device`, `checkpoint_filenames`, `checkpoint_sha256`, `metadata`). Flowed into candidate metrics via `to_candidate_metrics()`. |
| **Partial Failure Isolation** | Ready | Sequences $> 1022$ residues or containing non-canonical residues fail gracefully in-adapter without crashing the runner or aborting valid sequences in the batch. |
| **Availability Checking** | Ready | `NetSolPRealRunner.is_available` verifies filesystem assets without spawning processes; `probe_runtime_environment()` conducts lightweight interpreter verification. |

---

## 5. Combined Property Aggregation & Scoring Policy

### 1. Independent Status Preservation
`CandidatePropertyPredictionResult` strictly keeps independent evaluations:
- `thermostability: Optional[PropertyScoreResult]`
- `solubility: Optional[PropertyScoreResult]`
- Neither predictor overwrites or masks the status or error message of the other.

### 2. Handling Failed / Missing Predictions
- A failed prediction produces `status = "failed"`, `raw_score = None`, and `error_message = <sanitized_error>`.
- The Pydantic model validator `validate_status_score_consistency` strictly rejects any failed or skipped result that contains a numerical score. Score fabrication is mathematically impossible under this schema.

### 3. Generator Provenance Preservation
- Generator provenance (`source_models`, `generation_types`, `generation_provenance`, `model_scores`) is stored in separate fields on `CandidateRecord`.
- Property prediction exclusively writes to `CandidateRecord.property_predictions`.

### 4. Mock Quarantine Enforcement
- If either predictor is a mock double (`is_mock=True`), `CandidatePropertyPredictionResult.is_mock` is forced to `True`.
- This propagates to `CandidateRecord.property_predictions.is_mock = True`.
- Public APIs must not allow users to bypass mock quarantine for genuine evaluations.

### 5. Rejection of Arbitrary Score Blending (Strict Scientific Rule)
- Thermostability is measured in **degrees Celsius ($T_m$ in °C)**, representing melting temperature.
- Solubility is measured as a **dimensionless probability index ($[0.0, 1.0]$)**, representing soluble expression in *E. coli*.
- **No blended or composite scalar score exists.** The architecture strictly forbids calculating weighted sums or ad-hoc averages (e.g. $0.5 \times T_m + 0.5 \times \text{Sol}$).
- Multi-objective trade-offs are strictly deferred to Stage 2B Step 8 non-dominated Pareto ranking.

---

## 6. Integration Gaps & Implementation Roadmap

### A. Existing Components (Reusable As-Is)
1. `property_prediction/base.py`: `BasePropertyPredictor`, `InvalidSequenceError`, `PropertyPredictionError`.
2. `property_prediction/mock.py`: `MockThermostabilityPredictor`, `MockSolubilityPredictor`.
3. `property_prediction/solubility/`: `NetSolPAdapter`, `NetSolPRealRunner`, `NetSolPConfig`, `resolve_netsolp_checkpoints`, `NetSolPProvenance`.
4. `property_prediction/thermostability/`: `TmProtBatchExporter`, `TmProtBatchImporter`, `colab_batch_helper.py`, `schemas.py`.
5. `backend/schemas/property.py`: `PropertyScoreResult`, `CandidatePropertyPredictionResult`, `BatchPropertyPredictionResponse`, `build_candidate_property_prediction`.
6. `backend/schemas/candidate.py`: `CandidateRecord`, `PropertyPredictionMetrics`.

### B. Missing Service Layer (`PropertyService`)
A dedicated service file `backend/services/property_service.py` must be implemented to provide:
1. `evaluate_generation_solubility(generation_id: str, allow_mock: bool = False) -> BatchPropertyPredictionResponse`:
   - Retrieves candidates from `generation_service.get_generation(generation_id)`.
   - Runs `NetSolPAdapter.predict_batch()`.
   - Aggregates results into `CandidatePropertyPredictionResult`.
   - Updates `candidate.property_predictions` in-memory.
2. `export_generation_thermostability(generation_id: str, output_dir: Optional[Path] = None) -> Dict[str, Any]`:
   - Extracts candidates and calls `TmProtBatchExporter.export_batch()`.
3. `import_generation_thermostability(generation_id: str, results_archive: Union[Path, UploadFile]) -> BatchPropertyPredictionResponse`:
   - Ingests results via `TmProtBatchImporter.import_from_archive_or_path()`.
   - Matches candidate IDs, updates `candidate.property_predictions`.
4. `evaluate_generation_properties_mock(generation_id: str) -> BatchPropertyPredictionResponse`:
   - Evaluates both solubility and thermostability using mock predictors (strictly for test suites and offline mock demonstrations).

### C. Missing API Router (`backend/api/property.py`)
A dedicated FastAPI router mounted under `/api/generation` or `/api/property`:
- `POST /api/generation/{generation_id}/properties/solubility`: Triggers NetSolP prediction on all candidates in a generation run.
- `POST /api/generation/{generation_id}/properties/thermostability/export`: Prepares and downloads TmProt export ZIP.
- `POST /api/generation/{generation_id}/properties/thermostability/import`: Uploads and imports TmProt results ZIP.
- `GET /api/generation/{generation_id}/properties`: Retrieves summary of current property predictions across candidates.
- `POST /api/property/predict`: Ad-hoc property evaluation for raw sequences (optional utility).

### D. Missing Router Registration
In `backend/main.py`:
- Import `from backend.api.property import router as property_router`.
- Register `app.include_router(property_router)`.

### E. Backward Compatibility Assessment
- **Risk Level: Zero.**
- `CandidateRecord.property_predictions` already defaults to an empty `PropertyPredictionMetrics` instance with all optional fields. Existing tests and endpoints that do not call property prediction will remain 100% compatible.

---

## 7. Comprehensive Test Case Plan

The following test suites must be developed in `tests/property_prediction/` and `tests/backend/`:

| Test Suite / Area | Test Scenarios | Verification Target |
| :--- | :--- | :--- |
| **1. Property Service Unit Tests** | Single candidate NetSolP evaluation | Valid score, provenance attached, candidate metrics updated. |
| | Batch candidate NetSolP evaluation | Single subprocess executed, ordering preserved, metrics updated. |
| | Single candidate Mock TmProt evaluation | Synthetic Tm attached, `is_mock=True` propagated. |
| | Combined NetSolP + TmProt evaluation | `overall_status == "completed"`, both scores and provenances present. |
| | Partial failure (NetSolP OK, TmProt Fail) | `overall_status == "partially_completed"`, NetSolP score present, TmProt `None` with error message. |
| | Partial failure (NetSolP Fail, TmProt OK) | `overall_status == "partially_completed"`, TmProt score present, NetSolP `None` with error message. |
| | Total failure (Both Fail) | `overall_status == "failed"`, zero scores, error messages present. |
| | Over-length handling ($> 510$ aa, $> 1022$ aa) | Specific length error messages, no unhandled exceptions. |
| | Non-canonical amino acid handling | Rejected at sequence pre-screening, other batch candidates unaffected. |
| | Duplicate sequence handling | Distinct candidates with identical sequences both receive identical scores under their respective `candidate_id`s. |
| | Generator provenance immutability | `source_models`, `model_scores`, `generation_provenance` strictly unmodified. |
| | Mock quarantine enforcement | `is_mock=False` on genuine runs; mock rejected if `allow_mock=False`. |
| **2. API Endpoint Integration Tests** | `POST /api/generation/{id}/properties/solubility` | 200 OK with `BatchPropertyPredictionResponse`; 404 for missing generation. |
| | `POST /api/generation/{id}/properties/thermostability/export` | 200 OK with export manifest / download link. |
| | `POST /api/generation/{id}/properties/thermostability/import` | 200 OK with import summary; candidate records updated. |
| | `GET /api/generation/{id}/properties` | 200 OK with aggregated property status across candidates. |
| | `GET /api/generation/{id}` post-evaluation | Returned candidates include populated `property_predictions`. |

---

## 8. Preservation Postflight Verification

Following the completion of this audit:
- **Modified Tracked Files:** 17 (Identical to preflight; zero changes made during audit)
- **Staged Files:** 0
- **Untracked Files:** 209 (Exactly 1 new file created: this audit document `docs/STAGE_2B_STEP_7E_7C_1_PROPERTY_PREDICTION_WORKFLOW_READINESS_AUDIT.md`)
- **System Integrity:** All existing tests and environments remain intact.

---

## 9. Final Verdict

### `READY WITH SPECIFIED PREREQUISITES`

The underlying mathematical and machine learning adapters (`NetSolPAdapter`, `NetSolPRealRunner`, `TmProtBatchExporter`, `TmProtBatchImporter`) and data contracts (`CandidatePropertyPredictionResult`, `PropertyScoreResult`, `PropertyPredictionMetrics`, `CandidateRecord`) are fully tested and functional.

Before implementation of the final property-prediction workflow in Step 7E-7C, the following prerequisites are specified:
1. **Service Architecture:** Author `backend/services/property_service.py` implementing `PropertyService` with explicit separation between NetSolP CPU execution and TmProt Colab batch export/import.
2. **API Specification:** Author `backend/api/property.py` and register it in `backend/main.py`.
3. **Mock Isolation Guard:** Ensure API routes strictly enforce `allow_mock=False` by default, mirroring `evaluation_service.py` standards.
4. **Test Suite:** Implement comprehensive unit and mock-based integration tests covering all 12 scenarios in Section 7.

**STOP: Audit complete. Do not proceed to implementation or modify files.**
