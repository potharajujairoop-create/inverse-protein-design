# Stage 2B – Step 7D-1: TmProt Remote Batch Integration Architecture and Implementation

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Implementation Date:** 2026-11-14  

---

## 1. Executive Summary and Architecture Overview

Step 7C-10 determined that TmProt is **scientifically and computationally validated** (direct continuous regression of protein melting temperature $T_m$ in °C), but **not ready for in-process local backend integration** due to:
1. **Hardware Constraints:** The workstation is Windows 11 CPU-only (`torch 2.11.0+cpu`), lacking CUDA and GPU VRAM required to execute ESM2-650M inference reasonably.
2. **Licensing Copyleft Incompatibility:** Upstream repository contains a root `LICENSE` of GNU General Public License v3.0 (GPL-3.0) conflicting with `setup.py` LGPLv3 declarations. Direct in-process importing (`import tmprot`) into the IPDP-2 backend would create severe copyleft infection risks for the proprietary IPDP-2 codebase.

To resolve both blockers, Step 7D-1 implements an **isolated remote batch export/import architecture** modeled directly on the established ESMFold Colab batch pattern (`structure_prediction/batch_exporter.py` and `structure_prediction/batch_importer.py`).

### Data Flow Architecture
```
+-------------------------------------------------------------------------------+
|                     LOCAL ENVIRONMENT (Windows 11 / CPU)                     |
|                                                                               |
|  +--------------------+                                                       |
|  | Candidate Records  |                                                       |
|  +---------+----------+                                                       |
|            |                                                                  |
|            v                                                                  |
|  +-------------------------+                                                  |
|  |  TmProtBatchExporter    |                                                  |
|  | - Canonical AA check    |                                                  |
|  | - Truncation safeguard  |                                                  |
|  | - SHA-256 calculation   |                                                  |
|  +---------+---------------+                                                  |
|            |                                                                  |
|            v (Deterministic Export Package)                                   |
|     [ manifest.json + candidates.fasta (or .zip) ]                            |
+------------|------------------------------------------------------------------+
             |                               ^
             | Secure Export Transfer        | Secure Return Transfer
             v (Manual or API upload)        | (JSON / ZIP)
+------------|-------------------------------|----------------------------------+
|            v                               |                                  |
|   +---------------------------------------------+                             |
|   |          GOOGLE COLAB GPU RUNTIME           |                             |
|   |  - notebooks/tmprot_runtime_validation.ipynb|                             |
|   |  - Tesla T4 GPU / CUDA 12.2                 |                             |
|   |  - Ingests candidates.fasta & manifest.json |                             |
|   |  - Computes raw scalar Tm predictions (°C)  |                             |
|   |  - Emits return results manifest.json       |                             |
|   +---------------------------------------------+                             |
|                                                                               |
|                   REMOTE ISOLATED EXECUTION BOUNDARY                          |
+-------------------------------------------------------------------------------+
             |
             v
+-------------------------------------------------------------------------------+
|                     LOCAL ENVIRONMENT (Windows 11 / CPU)                     |
|                                                                               |
|            v                                                                  |
|  +-------------------------+                                                  |
|  |  TmProtBatchImporter    |                                                  |
|  | - Version & Job check   |                                                  |
|  | - SHA-256 concordance   |                                                  |
|  | - Finite score check    |                                                  |
|  | - Full float precision  |                                                  |
|  | - Units (°C) validation |                                                  |
|  | - Provenance audit      |                                                  |
|  +---------+---------------+                                                  |
|            |                                                                  |
|            v                                                                  |
|  +-------------------------------------------------------------+             |
|  | Typed IPDP-2 Records:                                       |             |
|  | - PropertyScoreResult (melting_temperature, °C, raw_score)  |             |
|  | - CandidatePropertyPredictionResult (overall_status)        |             |
|  +-------------------------------------------------------------+             |
+-------------------------------------------------------------------------------+
```

---

## 2. Architectural Inspection & Component Reuse Analysis

### A. Reusable Existing Infrastructure
1. **Canonical Amino Acid Definitions:** Reused `CANONICAL_AMINO_ACIDS` validation logic (`ACDEFGHIKLMNPQRSTVWY`).
2. **Deterministic Cryptographic Hashing:** Employed SHA-256 sequence hashing for unforgeable sequence-to-result tracking.
3. **Core Data Contracts:** Reused and bridged with `backend.schemas.property.PropertyScoreResult` and `CandidatePropertyPredictionResult`.
4. **Secure Archive Handling:** Modeled archive traversal security on `structure_prediction/zip_security.py` to prevent Zip Slip and zip bomb attacks.

### B. Independent Components Implemented
1. **`property_prediction/thermostability/schemas.py`**:
   - `TmProtExportCandidateItem`: Typed candidate export spec with SHA-256 and generator provenance.
   - `TmProtExportManifest`: Complete export manifest with pinned model revisions and licensing notices.
   - `TmProtPredictionRecord`: Single-sequence prediction outcome enforcing finite float, °C units, and provenance.
   - `TmProtReturnManifest`: Complete remote execution return payload.
   - `TmProtBatchImportResponse`: Aggregate import summary for downstream services.
2. **`property_prediction/thermostability/batch_exporter.py`**:
   - `TmProtBatchExporter`: Produces deterministic JSON/FASTA export packages without loading ESM2 or PEFT.
3. **`property_prediction/thermostability/batch_importer.py`**:
   - `TmProtBatchImporter`: Ingests and validates remote results, enforcing exact float precision and sequence matching.
4. **`property_prediction/thermostability/exceptions.py`**:
   - Comprehensive domain exceptions: `TmProtSequenceValidationError`, `TmProtCandidateMappingError`, `TmProtScoreValidationError`, `TmProtSequenceMismatchError`, `TmProtManifestVersionError`, etc.

---

## 3. Data Manifest Specifications

### A. Export Manifest Schema (`manifest.json`)
```json
{
  "manifest_version": "1.0.0",
  "job_id": "tmprot-batch-20261114-123456-abc123",
  "created_at": "2026-11-14T12:34:56.789012+00:00",
  "predictor_name": "loschmidt/TmProt",
  "adapter_revision": "02d4c12b39ffae8a6cde64a401210390ea9cb23f",
  "base_model": "facebook/esm2_t33_650M_UR50D",
  "base_model_revision": "08e4846e537177426273712802403f7ba8261b6c",
  "licensing_status": "UNRESOLVED_PENDING_UPSTREAM_CLARIFICATION",
  "licensing_statement": "Licensing status is UNRESOLVED pending Masaryk University clarification (root GPL-3.0 vs setup.py LGPLv3). Execution is strictly isolated across an out-of-process batch manifest boundary to prevent copyleft linking.",
  "total_candidates": 1,
  "candidates": [
    {
      "candidate_id": "cand_001",
      "target_id": "gfp_target",
      "sequence": "MSKGEELFTGV...",
      "sequence_length": 238,
      "sequence_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
      "source_models": ["proteinmpnn"],
      "generation_type": "baseline"
    }
  ]
}
```

### B. Return Manifest Schema (`manifest.json` in Results Archive)
```json
{
  "manifest_version": "1.0.0",
  "job_id": "tmprot-batch-20261114-123456-abc123",
  "completed_at": "2026-11-14T12:45:00.000000+00:00",
  "environment_info": {
    "gpu": "Tesla T4",
    "cuda": "12.2",
    "torch": "2.5.1+cu121",
    "python": "3.12.13"
  },
  "total_results": 1,
  "results": [
    {
      "candidate_id": "cand_001",
      "sequence_sha256": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
      "status": "predicted",
      "prediction_type": "melting_temperature",
      "raw_score": 49.404239654541016,
      "units": "°C",
      "higher_is_better": true,
      "error_message": null,
      "skip_reason": null,
      "model_name": "loschmidt/TmProt",
      "adapter_revision": "02d4c12b39ffae8a6cde64a401210390ea9cb23f",
      "base_model": "facebook/esm2_t33_650M_UR50D",
      "base_model_revision": "08e4846e537177426273712802403f7ba8261b6c",
      "execution_device": "cuda:0",
      "predicted_at": "2026-11-14T12:45:01.123456+00:00",
      "is_computational": true,
      "is_experimental": false,
      "score_interpretation": "Predicted protein melting temperature (Tm) in degrees Celsius (°C). Higher values indicate greater thermal stability.",
      "scientific_warning": "In silico estimate of protein melting temperature (Tm in °C). Upstream benchmark evaluations show significant generalization error (RMSE 14-15 °C, near-zero or negative R2) on independent non-proteomics enzyme datasets (FireProt, BRENDA, HLD). Environmental factors such as pH, salt concentration, and ligands are not modeled.",
      "licensing_status": "UNRESOLVED_PENDING_UPSTREAM_CLARIFICATION"
    }
  ]
}
```

---

## 4. Key Implementation Safeguards

1. **Accidental Sequence Truncation Prevention:**
   - Exporter validates `len(sequence) == declared_length`.
   - Effective untruncated limit: ESM2 tokenizer adds `<s>` (index 0) and `</s>` (index 2), consuming 2 special token slots. Under upstream inference `max_length=512`, the verified untruncated capacity is exactly 510 residues ($512 - 2 = 510$). While upstream dataset filtering allowed sequences up to 2000 residues, any sequence exceeding 510 residues is silently truncated by the model. To prevent silent truncation in IPDP-2, sequences $> 510$ residues are rejected before export. Sequences below 20 residues are also rejected per upstream minimum constraints.
2. **Numeric Precision and Floating-Point Integrity:**
   - Raw floating-point predictions (e.g. `49.404239654541016`) are ingested directly into `raw_score: Optional[float]` without premature rounding or truncation.
   - Non-finite numbers (`NaN`, `+Inf`, `-Inf`) and non-numeric strings are strictly rejected with typed `TmProtScoreValidationError`.
3. **Candidate Mapping Reconciler:**
   - Every returned candidate ID must match an exported candidate ID.
   - Duplicate candidate IDs in export or return payloads are rejected.
   - Missing candidates are detected and reported.
   - Sequence SHA-256 hashes must match between export and return, preventing mutation or reordering bugs.
4. **License Boundary & Copyleft Isolation:**
   - TmProt licensing remains unresolved pending upstream clarification. IPDP-2 does not vendor TmProt source code, bundle its checkpoints, or import the TmProt package into its backend. The out-of-process batch interface provides architectural separation but does not constitute a legal determination of licensing obligations.

---

## 5. Test Suite Verification

An independent test suite was implemented in `tests/property_prediction/test_tmprot_batch.py` covering 20 scenarios.

### Execution Results:
```bash
python -m pytest tests/property_prediction/
```
Output:
```
============================= test session starts =============================
platform win32 -- Python 3.13.14, pytest-9.2.0, pluggy-1.6.0
rootdir: D:\IPDP-2
plugins: anyio-4.9.0
collected 51 items

tests\property_prediction\test_base.py ...........                       [ 21%]
tests\property_prediction\test_mock.py ........                          [ 37%]
tests\property_prediction\test_schemas.py ............                   [ 60%]
tests\property_prediction\test_tmprot_batch.py ....................      [100%]

============================= 51 passed in 0.58s ==============================
```

All 51 property prediction tests (31 pre-existing + 20 new batch integration tests) passed with zero errors or warnings.

---

## 6. Git Repository Preservation Verification

All repository safety constraints were respected:
- No working-tree resets, stashes, or cleans.
- No staging or commits.
- Branch remains `feature/esmif1-adapter`.
- Commit HEAD remains `552906c79677f0c5f7134175285358289919dc95`.
- Pre-existing untracked files preserved.

---

## 7. Remaining Blockers and Explicit Limitations

1. **Licensing Status:**
   - TmProt licensing remains unresolved pending upstream clarification. IPDP-2 does not vendor TmProt source code, bundle its checkpoints, or import the TmProt package into its backend. The out-of-process batch interface provides architectural separation but does not constitute a legal determination of licensing obligations.
2. **Generalization Performance Caveat:**
   - TmProt exhibits high error (RMSE 14–15 °C, negative $R^2$) on non-proteomics independent benchmarks.
   - Predictions must always be presented to users with the embedded scientific warning and never interpreted as physical experimental assay measurements.
3. **Colab Execution Scope:**
   - The current validation notebook (`notebooks/tmprot_runtime_validation.ipynb`) performs single-sequence environment and runtime preflight validation. Remote multi-candidate batch execution from manifest files remains to be implemented in a dedicated batch notebook.
4. **Out-of-Scope Items:**
   - Solubility prediction, DGIF-guided generation, Pareto optimization, and downstream structural evaluation were not modified and remain for subsequent phases.
