# Stage 2B – Step 7E-7C-2: PropertyService Implementation Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Timestamp:** 2026-11-15T19:51:00Z  
**Status:** IMPLEMENTATION COMPLETE & VERIFIED  

---

## 1. Executive Summary

In Stage 2B Step 7E-7C-2, the service-layer coordination engine `PropertyService` was implemented and verified. `PropertyService` connects the existing TmProt (thermostability / melting temperature $T_m$) and NetSolP (solubility in *E. coli*) property prediction adapters to generated candidate sequences held in `GenerationService`.

The service maintains strict candidate identity preservation, generator provenance preservation (`source_models`, `model_scores`, `generation_provenance`), independent biophysical property tracking, failure isolation, duplicate sequence disambiguation, and scientific mock quarantine.

Zero API routes were added, `backend/main.py` was not modified, and no genuine real inference or package installation was performed during this milestone.

---

## 2. Files Created and Modified

1. **Created:**
   - `backend/services/property_service.py` (Implementation of `PropertyService` and `property_service` singleton)
   - `tests/property_prediction/test_property_service.py` (Focused 15-test suite verifying all 14 required integration scenarios + mock quarantine)
   - `docs/STAGE_2B_STEP_7E_7C_2_PROPERTY_SERVICE_IMPLEMENTATION.md` (This report)

2. **Modified:**
   - `backend/services/__init__.py` (Exported `PropertyService` and `property_service`)

---

## 3. Exact Service Methods Implemented

### `backend.services.property_service.PropertyService`

```python
class PropertyService:
    def __init__(
        self,
        netsolp_adapter: Optional[NetSolPAdapter] = None,
        tmprot_exporter: Optional[TmProtBatchExporter] = None,
        tmprot_importer: Optional[TmProtBatchImporter] = None,
        generation_service_instance: Optional[GenerationService] = None,
    ): ...
```

#### A. NetSolP Solubility Prediction
- **Method:** `predict_generation_solubility(generation_id: str, allow_mock: bool = False) -> BatchPropertyPredictionResponse`
- **Execution Flow:**
  1. Validates `generation_id` against traversal characters.
  2. Retrieves `gen_resp = self._generation_service.get_generation(clean_gen_id)`.
  3. Enforces mock quarantine: if `netsolp_adapter.is_mock` and `not allow_mock`, raises `HTTPException(400)`.
  4. Collects sequences from `gen_resp.candidates` preserving 1-to-1 ordering.
  5. Calls `self.netsolp_adapter.predict_batch(sequences)` in a single subprocess batch.
  6. Updates exclusively the solubility fields in `candidate.property_predictions`:
     - `solubility_score`: float or `None` if failed
     - `solubility_predictor`: `"NetSolP:1.0.0"`
     - `solubility_provenance`: structured provenance dict (checkpoint hashes, device, parameters)
     - `is_mock`: `True` if mock runner used
  7. Reconstructs existing thermostability results if present to determine `overall_status` (`completed`, `partially_completed`, `failed`).
  8. Emits `BatchPropertyPredictionResponse` and caches results.

#### B. TmProt Batch Export
- **Method:** `export_generation_thermostability(generation_id: str, output_dir: Optional[Union[Path, str]] = None, create_zip: bool = False) -> Dict[str, Any]`
- **Execution Flow:**
  1. Retrieves candidates from `generation_service.get_generation(generation_id)`.
  2. Sets `self.tmprot_exporter.default_target_id = gen_resp.structure_id`.
  3. Calls `self.tmprot_exporter.export_batch()` producing deterministic `manifest.json`, `candidates.fasta`, and optional ZIP bundle.
  4. Caches export manifest `_export_manifests[generation_id]` for subsequent return validation.
  5. Returns export dictionary containing file paths, manifest, and candidate counts.

#### C. TmProt Result Import
- **Method:** `import_generation_thermostability(generation_id: str, source: Union[Path, str, Dict[str, Any]], export_manifest: Optional[...] = None, allow_mock: bool = False) -> BatchPropertyPredictionResponse`
- **Execution Flow:**
  1. Resolves reference export manifest (provided or cached from export step).
  2. Calls `self.tmprot_importer.import_from_archive_or_path(source, export_manifest)`.
  3. Reconciles candidate IDs and sequence SHA-256 hashes against original export manifest.
  4. Enforces mock quarantine if mock results are detected.
  5. Updates exclusively the thermostability fields in `candidate.property_predictions`:
     - `thermostability_score`: float ($T_m$ in °C) or `None` if failed
     - `thermostability_predictor`: `"loschmidt/TmProt:<revision>"`
     - `thermostability_provenance`: structured provenance dict
  6. Preserves existing solubility predictions and generator provenance.
  7. Reconstructs consolidated `CandidatePropertyPredictionResult` for each candidate and returns `BatchPropertyPredictionResponse`.

#### D. Property Prediction Status
- **Method:** `get_generation_property_status(generation_id: str) -> BatchPropertyPredictionResponse`
- **Execution Flow:**
  1. Retrieves `gen_resp = self._generation_service.get_generation(generation_id)`.
  2. Reconstructs `CandidatePropertyPredictionResult` from cached state or `candidate.property_predictions`.
  3. Computes summary counts (`completed_candidates`, `partially_completed_candidates`, `failed_candidates`).
  4. Emits `BatchPropertyPredictionResponse` preserving independent biophysical property metrics without composite score blending.

---

## 4. Test Verification & Results

### Focused Test Suite (`test_property_service.py`)
Executed via `.venv\Scripts\python.exe -m pytest tests/property_prediction/test_property_service.py -v`:

```
tests/property_prediction/test_property_service.py::test_1_netsolp_prediction_single_candidate PASSED
tests/property_prediction/test_property_service.py::test_2_netsolp_prediction_multiple_candidates PASSED
tests/property_prediction/test_property_service.py::test_3_duplicate_sequence_disambiguation PASSED
tests/property_prediction/test_property_service.py::test_4_one_netsolp_failure_among_successful PASSED
tests/property_prediction/test_property_service.py::test_5_tmprot_batch_export PASSED
tests/property_prediction/test_property_service.py::test_6_tmprot_result_import_and_candidate_mapping PASSED
tests/property_prediction/test_property_service.py::test_7_invalid_tmprot_sequence_hash_rejection PASSED
tests/property_prediction/test_property_service.py::test_8_tmprot_update_preserves_existing_solubility PASSED
tests/property_prediction/test_property_service.py::test_9_netsolp_update_preserves_existing_thermostability PASSED
tests/property_prediction/test_property_service.py::test_10_both_predictors_succeed_independently PASSED
tests/property_prediction/test_property_service.py::test_11_both_predictors_fail_independently PASSED
tests/property_prediction/test_property_service.py::test_12_generator_provenance_immutability PASSED
tests/property_prediction/test_property_service.py::test_13_prediction_provenance_serialization_and_retrieval PASSED
tests/property_prediction/test_property_service.py::test_14_repeated_prediction_preserves_unrelated_fields PASSED
tests/property_prediction/test_property_service.py::test_mock_quarantine_enforcement PASSED

============================= 15 passed in 2.97s ==============================
```

### Full Property Prediction Regression Test Suite
Executed via `.venv\Scripts\python.exe -m pytest tests/property_prediction/ -v`:
- Total tests: 145
- **Passed:** 144
- **Skipped:** 1 (`test_symlink_checkpoint_escape_rejected_safely` due to Windows non-admin symlink privilege policy)
- **Failed:** 0
- Execution duration: 15.93s

### Backend API Test Suite
Executed via `.venv\Scripts\python.exe -m pytest tests/backend/ -v`:
- Total tests: 133
- **Passed:** 131
- **Skipped:** 2 (Windows non-admin symlink containment tests)
- **Failed:** 0
- Execution duration: 13.84s

---

## 5. Candidate Identity & Provenance Verification

1. **Candidate Identity & Sequences:**
   - Candidate IDs and canonical sequences remain unaltered across all prediction cycles.
2. **Generator Provenance Immutability:**
   - Deep equality assertions in `test_12_generator_provenance_immutability` confirm that `source_models`, `model_scores`, and `generation_provenance` are byte-for-byte identical before and after property prediction.
3. **Property Provenance Independence:**
   - NetSolP provenance writes to `candidate.property_predictions.solubility_provenance`.
   - TmProt provenance writes to `candidate.property_predictions.thermostability_provenance`.
   - Running or re-running one predictor never clears or overwrites the other predictor's provenance or scores.
4. **Duplicate Sequence Disambiguation:**
   - Distinct candidates sharing identical sequences (e.g. from different baseline models) are indexed by `candidate_id` in sequence order, preserving individual candidate associations without cross-talk.
5. **No Score Fabrication on Failure:**
   - Failed predictions strictly maintain `raw_score = None` with error messages recorded in provenance, preventing numerical hallucinations.
6. **No Composite Score Blending:**
   - Thermostability ($T_m$ in °C) and solubility (dimensionless $[0.0, 1.0]$) remain completely unscalarized.

---

## 6. Git Status and Preservation Verification

- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Modified Tracked Files:** 17 (Identical to preflight, with `backend/services/__init__.py` updated to export `PropertyService`)
- **Staged Files:** 0
- **Scope Compliance:** Zero API routes implemented, `backend/main.py` untouched, zero git commits or pushes.

---

## 7. Next Steps

With `PropertyService` fully implemented and verified at the service layer, the application is ready for Stage 2B Step 7E-7C-3: FastAPI endpoint integration (`backend/api/property.py`), router registration in `backend/main.py`, and endpoint integration testing.
