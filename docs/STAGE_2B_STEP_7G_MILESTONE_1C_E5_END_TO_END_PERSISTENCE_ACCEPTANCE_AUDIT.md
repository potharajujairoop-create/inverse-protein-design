# Stage 2B – Step 7G – Milestone 1C-E5: Independent End-to-End Persistence Integration Acceptance Audit

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Accepted Migration:** `e51466dc8605` (Consolidated Predictions and Evaluations)  
**Production DB:** `data/ipdp.db` (Alembic revision `5b6a8b1d5927`, size 53,248 bytes, read-only preserved)  
**Audit Type:** Strictly Read-Only, Independent End-to-End Persistence Integration Acceptance Audit  
**Scope:** Stage 2B Milestones 1C-E1 through 1C-E4  
**Date:** 2026-11-17  

---

## 1. Executive Summary

This independent technical audit was conducted to evaluate the end-to-end integration of the accepted SQLite persistence layer across all four core application services:
1. **Milestone 1C-E1:** Candidate & Baseline Generation Persistence (`GenerationService`)
2. **Milestone 1C-E2:** Property Prediction Persistence (`PropertyService` – TmProt & NetSolP)
3. **Milestone 1C-E3:** Structure Prediction Persistence (`ColabService` – ESMFold batch export/import)
4. **Milestone 1C-E4:** Structural Evaluation Persistence (`EvaluationService` – RMSD, TM-score, Kabsch alignment)

The audit examined candidate identity propagation, relational foreign key constraints, composite associations, transaction boundaries, failure isolation, detached ORM entity usability, service recreation recovery, migration integrity, and test execution.

### Key Audit Conclusions:
- **Canonical Candidate Identity:** Successfully unified across all four layers. The canonical 69-character ID (`cand_` + 64 hex characters of sequence SHA-256) is deterministically generated, stored as the foreign key in all child tables, and enforced against ambiguous prefixes and sequence collisions.
- **Fail-Closed Safety:** Unregistered candidate lookups fail closed with `CandidateNotFoundError` in `ColabService` and `EvaluationService`. No fallback candidate records are created.
- **Transaction Boundaries:** Long-running model inference, Colab zip packing/unpacking, and Kabsch superposition run outside database transactions. Database writes occur inside scoped transactions with clean rollback on failure and post-commit in-memory cache synchronization.
- **CRITICAL DEFECT IDENTIFIED – Exact Structure Prediction Association:** In `EvaluationService` (`backend/services/evaluation_service.py`, lines 669–683), the prediction resolution mechanism relies on path string matching with an unsafe fallback to `completed_preds[0]` (the newest prediction). Furthermore, when `cand.predicted_structure_path` is passed as a bare filename (e.g., `cand_1.pdb`), suffix matching (`p_path_clean.endswith(cand_path_clean)`) matches a newer prediction in a different generation folder over the older prediction whose file was actually evaluated. For failed/skipped evaluations (lines 684–686), the newest prediction `preds[0]` is assigned unconditionally without any artifact correspondence check. Additionally, no hash verification (`structure_file_sha256`) is performed against the evaluated PDB file.

Because structural evaluations can be associated with a different structure prediction when multiple predictions exist for a candidate, the audit criteria mandate a classification of **REJECTED** pending corrective implementation.

---

## 2. Final Verdict

```text
REJECTED — CORRECTIVE IMPLEMENTATION REQUIRED
```

### Justification for Verdict:
Under Section 15 of the Milestone 1C-E5 audit specification:
> *"REJECTED: Use this when a critical defect is discovered, including: ... Evaluation associated with a different structure prediction."*
> *"If the implementation can associate an evaluation with a different prediction when multiple predictions exist, classify it as a critical integration defect."*

While Milestones 1C-E1, 1C-E2, and 1C-E3 exhibit solid persistence and identity integrity, Milestone 1C-E4's prediction association logic in `EvaluationService` fails to guarantee exact association with the specific prediction whose structure artifact was loaded and evaluated when multiple completed predictions exist.

---

## 3. Initial Branch, HEAD, and Git Status

### Preflight Repository State
The preflight inspection confirmed the exact expected branch and HEAD:

- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Staged Changes:** `0` (`git diff --cached --stat` returned empty)
- **Tracked Modified Files:** Exactly 17 files, preserved unchanged from earlier phases:
  - `ARCHITECTURE.md`
  - `README.md`
  - `backend/schemas/__init__.py`
  - `backend/schemas/candidate.py`
  - `backend/schemas/structure.py`
  - `backend/services/__init__.py`
  - `property_prediction/__init__.py`
  - `property_prediction/solubility/__init__.py`
  - `property_prediction/thermostability/__init__.py`
  - `sequence_generation/common/__init__.py`
  - `sequence_generation/esmif1/adapter.py`
  - `sequence_generation/proteinmpnn/adapter.py`
  - `sequence_generation/proteinsolver/adapter.py`
  - `sequence_validation/__init__.py`
  - `stability_analysis/__init__.py`
  - `structure_evaluation/__init__.py`
  - `structure_prediction/__init__.py`
- **Untracked Service & Persistence Files:**
  - `backend/persistence/` (models, repositories, migrations, engine)
  - `backend/services/generation_service.py`
  - `backend/services/property_service.py`
  - `backend/services/colab_service.py`
  - `backend/services/evaluation_service.py`
  - `backend/services/structure_service.py`
  - `tests/persistence/`

---

## 4. Previous Milestone Reports Reviewed

The audit reviewed the full implementation and acceptance audit records across Milestones 1C-E1 through 1C-E4:

1. **1C-E1 Generation Persistence:**
   - Implementation: `docs/STAGE_2B_STEP_7E_MILESTONE_1C_E1_GENERATION_PERSISTENCE_IMPLEMENTATION.md`
   - Acceptance: `docs/STAGE_2B_STEP_7E_MILESTONE_1C_E1_INDEPENDENT_ACCEPTANCE_AUDIT.md` (Accepted)
2. **1C-E2 Property Prediction Persistence:**
   - Implementation: `docs/STAGE_2B_STEP_7E_MILESTONE_1C_E2_PROPERTY_PERSISTENCE_IMPLEMENTATION.md`
   - Acceptance: `docs/STAGE_2B_STEP_7E_MILESTONE_1C_E2_INDEPENDENT_ACCEPTANCE_AUDIT.md` (Accepted)
3. **1C-E3 Structure Prediction Persistence:**
   - Implementation: `docs/STAGE_2B_STEP_7E_MILESTONE_1C_E3_STRUCTURE_PREDICTION_PERSISTENCE_IMPLEMENTATION.md`
   - Acceptance: `docs/STAGE_2B_STEP_7E_MILESTONE_1C_E3_STRUCTURE_PREDICTION_PERSISTENCE_INDEPENDENT_AUDIT.md` (Accepted)
4. **1C-E4 Structural Evaluation Persistence:**
   - Implementation: `docs/STAGE_2B_STEP_7E_MILESTONE_1C_E4_STRUCTURAL_EVALUATION_PERSISTENCE_IMPLEMENTATION.md`
   - Acceptance: `docs/STAGE_2B_STEP_7F_MILESTONE_1C_E4_STRUCTURAL_EVALUATION_PERSISTENCE_ACCEPTANCE_AUDIT.md` (Accepted at milestone level, but flagged for end-to-end multi-prediction analysis in E5)

---

## 5. Source Files Inspected

### Models (`backend/persistence/models/`)
- `base.py`: Declarative base, naming conventions, UTC timestamp helpers.
- `generation.py`: `CandidateModel`, `GenerationModel`, `GenerationCandidateModel`.
- `property.py`: `PropertyPredictionModel`.
- `structure.py`: `StructurePredictionModel`.
- `structural_evaluation.py`: `StructuralEvaluationModel`.

### Repositories (`backend/persistence/repositories/`)
- `base.py`: `BaseRepository` with `Session` lifecycle management.
- `candidate_repo.py`: `CandidateRepository` (primary key lookups, prefix lookups, SHA-256 lookups, collision detection).
- `generation_repo.py`: `GenerationRepository` (run metadata, membership, history).
- `property_repo.py`: `PropertyPredictionRepository` (predictions, candidate history, metric filtering).
- `structure_repo.py`: `StructurePredictionRepository` (lifecycle updates, candidate history ordered newest-first).
- `structural_evaluation_repository.py`: `StructuralEvaluationRepository` (evaluation records, candidate history).

### Services (`backend/services/`)
- `generation_service.py`: Generation orchestration and persistence.
- `property_service.py`: Property prediction execution, batch import, and persistence.
- `colab_service.py`: Colab batch export, import, structure intake, and persistence.
- `evaluation_service.py`: 3D structural comparison, Kabsch alignment, and evaluation persistence.

### Schemas (`backend/schemas/`)
- `candidate.py`: `CandidateRecord`, `StructuralEvaluationMetrics`, `PropertyPredictionMetrics`.
- `generation.py`: `BaselineGenerationRequest`, `BaselineGenerationResponse`.
- `property.py`: `PropertyBatchExportResponse`, `PropertyBatchImportResponse`.
- `colab.py`: `ColabExportResponse`, `ColabImportResponse`.
- `evaluation.py`: `StructuralEvaluationResponse`, `CandidateStructuralEvaluationItem`.

---

## 6. End-to-End Candidate Identity Trace

A fundamental requirement of Stage 2B persistence is that candidate identity remains consistent, immutable, and verifiable across all four persistence stages.

### Candidate Identity Definition
- **Public Candidate ID:** 17 characters (`cand_` + 12 hex characters, e.g., `cand_3c9140fc38f7`). Used in API responses, frontend views, and export archive manifests for backward compatibility and human readability.
- **Canonical Candidate ID:** 69 characters (`cand_` + 64 hex characters of SHA-256 of normalized uppercase amino acid sequence, e.g., `cand_3c9140fc38f7bd4b0b5e1b12959f307aad436800f42405a36177792cfaf3a3bf`).
- **Sequence Normalization:** Enforced uniformly via `orchestration.candidate_aggregator.normalize_and_validate_sequence(sequence_text)`. Strips whitespace, converts to uppercase, and rejects any character outside the 20 standard IUPAC amino acids (`ACDEFGHIKLMNPQRSTVWY`).

### Trace Through All Four Pipeline Stages

```text
[Stage 1: Generation]
  CandidateRecord created with public ID: 'cand_3c9140fc38f7'
  Sequence: 'ACDEFGHIKLMNPQRSTVWY'
  -> CandidateRepository.create_or_get(sequence)
  -> DB 'candidates.candidate_id': 'cand_3c9140fc38f7bd4b0b5e1b12959f307aad436800f42405a36177792cfaf3a3bf' (69 chars)
  -> DB 'generation_candidates.candidate_id': 'cand_3c9140fc38f7bd4b0b5e1b12959f307aad436800f42405a36177792cfaf3a3bf'
       |
       v
[Stage 2: Property Prediction]
  Candidate passed with public ID: 'cand_3c9140fc38f7'
  -> PropertyService._resolve_candidate_model()
  -> Resolves 17-char prefix against CandidateRepository.get_by_id()
  -> Validates sequence concordance (raises CandidateSequenceCollisionError if mismatch)
  -> DB 'property_predictions.candidate_id': 'cand_3c9140fc38f7bd4b0b5e1b12959f307aad436800f42405a36177792cfaf3a3bf'
       |
       v
[Stage 3: Structure Prediction]
  Colab export/import manifest specifies candidate ID: 'cand_3c9140fc38f7'
  -> ColabService._resolve_candidate_model()
  -> Resolves via CandidateRepository.get_by_id() (fails closed with CandidateNotFoundError if absent)
  -> Validates sequence concordance
  -> DB 'structure_predictions.candidate_id': 'cand_3c9140fc38f7bd4b0b5e1b12959f307aad436800f42405a36177792cfaf3a3bf'
  -> Prediction record assigned: 'spred_...' (64 chars)
       |
       v
[Stage 4: Structural Evaluation]
  Generation candidate evaluated with ID: 'cand_3c9140fc38f7'
  -> EvaluationService._resolve_candidate_model()
  -> Resolves via CandidateRepository.get_by_id() (fails closed with CandidateNotFoundError if absent)
  -> Validates sequence concordance
  -> DB 'structural_evaluations.candidate_id': 'cand_3c9140fc38f7bd4b0b5e1b12959f307aad436800f42405a36177792cfaf3a3bf'
  -> DB 'structural_evaluations.prediction_id': 'spred_...'
```

### Identity Integrity Verification:
- **Foreign Key Consistency:** All four child tables (`generation_candidates`, `property_predictions`, `structure_predictions`, `structural_evaluations`) reference `candidates.candidate_id` strictly using the 69-character canonical ID.
- **Prefix Collision Safeguard:** If multiple candidate records match a truncated prefix, `CandidateRepository.get_by_truncated_id()` raises `CandidateSequenceCollisionError`.
- **Fail-Closed Verification:** `ColabService` and `EvaluationService` refuse to create ad-hoc candidates. If a candidate ID cannot be found in the database, execution fails immediately with `CandidateNotFoundError`.

---

## 7. Generation Persistence Integration Audit – E1

### Implementation Verification (`backend/services/generation_service.py`)
- Candidate insertion and generation metadata persistence are executed within `session_scope()`.
- Baseline generator inference (ProteinMPNN, ESM-IF1, ProteinSolver) executes outside the database transaction.
- Duplicate candidates generated within the same run are consolidated via `CandidateAggregator`, maintaining stable canonical identities.
- History retrieval via `get_generation_result()` losslessly reconstructs `BaselineGenerationResponse` from persisted records.

### Test Verification (`tests/persistence/test_generation_persistence.py`)
- 13 passed in 0.74s.
- Verifies: canonical candidate creation, public ID resolution, generation run persistence, candidate membership links, rollback on database failure, service recreation recovery.

---

## 8. Property Prediction Persistence Integration Audit – E2

### Implementation Verification (`backend/services/property_service.py`)
- Supports persistence for both TmProt (thermostability) and NetSolP (solubility).
- Model provenance and execution metadata are stored in `property_predictions.provenance_json`.
- In-memory candidate records (`cand.property_predictions`) are updated strictly after the database transaction commits.
- Deterministic history retrieval returns predictions ordered newest-first (`created_at.desc()`).

### Test Verification (`tests/persistence/test_property_service_persistence.py` & `test_property_persistence.py`)
- `test_property_service_persistence.py`: 10 passed in 0.57s.
- `test_property_persistence.py`: 14 passed in 0.24s.
- Verifies: canonical ID resolution, rollback on failure, history ordering, multi-predictor persistence, service recreation recovery.

---

## 9. Structure Prediction Persistence Integration Audit – E3

### Implementation Verification (`backend/services/colab_service.py`)
- Colab zip export creates pending prediction records in `structure_predictions` (`status="pending"`).
- Colab import processes PDB structures, verifies sequence concordance, verifies file hash, and updates record to `status="completed"`.
- Output PDB paths, file formats (`"pdb"`), and `structure_file_sha256` are persisted.
- Unregistered candidates fail closed (`CandidateNotFoundError`), preventing rogue structure ingestion.
- Repeated imports for the same candidate append new prediction records, preserving complete audit history.

### Test Verification (`tests/persistence/test_structure_service_persistence.py` & `test_structure_persistence.py`)
- `test_structure_service_persistence.py`: 18 passed in 1.33s.
- `test_structure_persistence.py`: 21 passed in 0.34s.
- Verifies: export-to-import lifecycle, pending-to-completed transitions, SHA-256 calculation, deterministic newest-first history, detached ORM entity usability.

---

## 10. Structural Evaluation Persistence Audit – E4

### Implementation Verification (`backend/services/evaluation_service.py`)
- Evaluates 3D coordinates against the target structure using Biopython/Biotite parsers and Kabsch superposition.
- Computes C-alpha RMSD, fixed-alignment TM-score, $d_0$, coordinate coverage, rotation matrix ($3 \times 3$), and translation vector ($3 \times 1$).
- Heavy structural comparison runs outside the database transaction.
- Evaluated records are stored in `structural_evaluations` table with composite foreign key `(prediction_id, candidate_id) -> structure_predictions(prediction_id, candidate_id)`.
- Failed or skipped evaluations store null geometric metrics, satisfying check constraints.

### Test Verification (`tests/persistence/test_structural_evaluation_service_persistence.py` & `test_structural_evaluation_persistence.py`)
- `test_structural_evaluation_service_persistence.py`: 28 passed in 1.90s.
- `test_structural_evaluation_persistence.py`: 17 passed in 0.30s.
- Verifies: candidate resolution, metric check constraints, rollback isolation, history deterministic ordering, service recreation recovery.

---

## 11. Exact Prediction-to-Artifact Association Analysis

Section 8.1 of the audit specification requires rigorous investigation of how `EvaluationService` associates an evaluated structure artifact with a persisted `StructurePredictionModel` record.

### Code Investigation: `backend/services/evaluation_service.py` (lines 661–689)
```python
preds = struct_repo.list_history(cand_model.candidate_id)

if eval_item.status == "evaluated":
    completed_preds = [p for p in preds if p.status == "completed"]
    if not completed_preds:
        raise StructurePredictionNotFoundError(
            f"Candidate '{cand_ref.candidate_id}' has no completed structure prediction in persistence."
        )
    matched_pred = None
    if cand_ref.predicted_structure_path:
        cand_path_clean = str(cand_ref.predicted_structure_path).replace("\\", "/")
        for p in completed_preds:
            p_path_clean = str(p.output_structure_path or "").replace("\\", "/")
            if p_path_clean and (
                p_path_clean == cand_path_clean
                or p_path_clean.endswith(cand_path_clean)
                or cand_path_clean.endswith(p_path_clean)
            ):
                matched_pred = p
                break
    if matched_pred is None:
        matched_pred = completed_preds[0]
    pred_id = matched_pred.prediction_id
elif eval_item.status in ("failed", "skipped"):
    if preds:
        pred_id = preds[0].prediction_id
    else:
        continue
```

### Analysis of Association Defects:

#### Defect A: Ambiguous Suffix Matching on Bare Filenames
When `cand_ref.predicted_structure_path` is passed as a bare filename (e.g. `cand_1.pdb`), the condition:
`p_path_clean.endswith(cand_path_clean)`
evaluates to `True` for any prediction record ending in `cand_1.pdb`.
Because `completed_preds` is ordered newest-first (`list_history`), the loop matches the **newest** prediction record (e.g., from `results/predicted_structures/gen_run2/cand_1.pdb`), even when the evaluation was evaluating the file from an earlier generation (e.g., `results/predicted_structures/gen_run1/cand_1.pdb`).
**Result:** The evaluation record is persisted with `prediction_id` pointing to `gen_run2`, while the coordinates evaluated came from `gen_run1`.

#### Defect B: Unsafe Fallback to Newest Completed Prediction
If `cand_ref.predicted_structure_path` does not match `p.output_structure_path` (e.g., if relative paths differ, absolute paths are used, or the path was changed/relocated), `matched_pred` remains `None`.
Line 681–682 then executes:
`matched_pred = completed_preds[0]`
This silently attaches the evaluation to the newest completed prediction in the database, with zero guarantee that this prediction produced the evaluated artifact.

#### Defect C: Unconditional Newest Prediction Assignment on Failed/Skipped Evaluations
In lines 684–686:
`pred_id = preds[0].prediction_id`
For any failed or skipped candidate evaluation, `preds[0]` is assigned unconditionally. If a candidate had an earlier completed prediction and a later failed prediction attempt, an evaluation skipping due to a missing PDB will be attached to `preds[0]` regardless of relevance.

#### Defect D: Absence of Artifact Content Hash Verification
While `StructurePredictionModel` stores `structure_file_sha256`, `EvaluationService` never calculates the SHA-256 hash of the evaluated PDB file or compares it with `p.structure_file_sha256`. If a structure file on disk is overwritten or if two predictions point to the same path, `EvaluationService` cannot determine whether the bytes evaluated match the prediction record.

#### Defect E: Lack of Direct Prediction Linkage in Upstream Schemas
`CandidateRecord` (`backend/schemas/candidate.py`) and `BaselineGenerationResponse` (`backend/schemas/generation.py`) contain `predicted_structure_path: Optional[str]`, but **do not contain `prediction_id: Optional[str]`**. Because `prediction_id` is never passed downstream from `ColabService` to `GenerationResponse` or `EvaluationService`, `EvaluationService` is forced to guess or infer `prediction_id` via heuristic path comparisons.

### Test Coverage Gap:
In `tests/persistence/test_structural_evaluation_service_persistence.py`:
- `test_setup` creates exactly 1 structure prediction per candidate.
- `test_6_evaluation_and_prediction_belong_to_same_candidate` only verifies that `pred.candidate_id == r.candidate_id`.
- **Zero tests** in the entire codebase test structural evaluation when a candidate has multiple completed predictions in the database.

**Conclusion:** The exact prediction-to-artifact association requirement is:
`NOT VERIFIED – EXACT PREDICTION-TO-ARTIFACT ASSOCIATION NOT PROVEN`
and constitutes a **critical integration defect**.

---

## 12. Database Relationship and Migration Findings

### ORM Relationships and Constraints
- Foreign keys are enforced in test environments using SQLite `PRAGMA foreign_keys = ON`.
- Composite foreign key `fk_seval_prediction_candidate` strictly enforces:
  `(prediction_id, candidate_id) REFERENCES structure_predictions(prediction_id, candidate_id)`
  This guarantees that an evaluation cannot reference a prediction belonging to a different candidate.
- However, composite foreign keys enforce candidate scoping, not exact artifact provenance.

### Check Constraints Verified:
- `structural_evaluations`:
  - `evaluation_status IN ('evaluated', 'failed', 'skipped')`
  - Evaluated records require: `ca_rmsd_angstrom >= 0`, `fixed_alignment_tm_score BETWEEN 0 AND 1`, `d0_angstrom > 0`, `valid_coordinate_pair_count >= 3`, `geometry_valid = 1`.
  - Failed/skipped records require: `ca_rmsd_angstrom IS NULL`, `fixed_alignment_tm_score IS NULL`.
  - JSON checks: `rotation_matrix` is $3 \times 3$, `translation_vector` has 3 elements.

---

## 13. Transaction and Rollback Findings

### Boundaries and Atomicity
1. **Generation (E1):** Model inference is performed outside `session_scope()`. Candidate and generation records are committed together. On failure, transaction rolls back cleanly.
2. **Property Prediction (E2):** Property predictor runs (TmProt/NetSolP) execute outside `session_scope()`. Predictions commit in batches. In-memory candidate records update strictly post-commit.
3. **Structure Prediction (E3):** Colab zip extraction and PDB parsing execute outside `session_scope()`. Database updates commit inside `session_scope()`. In-memory candidates update strictly post-commit.
4. **Structural Evaluation (E4):** PDB coordinate parsing and Kabsch alignment execute outside `session_scope()`. Persistence writes commit inside `session_scope()`. In-memory candidates update strictly post-commit.

### Failure Isolation:
Tested via monkeypatching repository methods in `test_16_persistence_failure_causes_transaction_rollback`. If database persistence raises an exception, all SQL operations roll back, and in-memory candidates remain completely unmutated.

---

## 14. Service Recreation and History Findings

### State Recovery Across Service Recreations:
- When `GenerationService`, `PropertyService`, `ColabService`, or `EvaluationService` instances are discarded and recreated with a new database session factory:
  - Generation results are reconstructed losslessly.
  - Property predictions are retrieved with predictor names and scores.
  - Structure predictions are retrieved with pLDDT and output paths.
  - Structural evaluations are retrieved with RMSD, TM-score, and geometry flags.
- History queries use `session.expunge_all()` ensuring returned entities remain usable across detached sessions.
- History ordering is deterministic (`created_at.desc(), evaluation_id.desc()`).

---

## 15. Test Commands and Actual Results

All tests were executed using the project virtual environment `.venv\Scripts\python.exe` against independent in-memory SQLite instances with foreign keys enabled.

### Test Execution Summary (Zero Double Counting)

| Suite / Test File | Exact Command | Exit Code | Passed | Failed | Skipped | Warnings | Execution Time |
|---|---|---|---|---|---|---|---|
| **E1: Generation Persistence** | `.venv\Scripts\python.exe -m pytest tests/persistence/test_generation_persistence.py -q` | 0 | 13 | 0 | 0 | 0 | 0.74s |
| **E2: Property Persistence (Model/Repo)** | `.venv\Scripts\python.exe -m pytest tests/persistence/test_property_persistence.py -q` | 0 | 14 | 0 | 0 | 0 | 0.24s |
| **E2: Property Persistence (Service)** | `.venv\Scripts\python.exe -m pytest tests/persistence/test_property_service_persistence.py -q` | 0 | 10 | 0 | 0 | 0 | 0.57s |
| **E3: Structure Persistence (Model/Repo)** | `.venv\Scripts\python.exe -m pytest tests/persistence/test_structure_persistence.py -q` | 0 | 21 | 0 | 0 | 0 | 0.34s |
| **E3: Structure Persistence (Service)** | `.venv\Scripts\python.exe -m pytest tests/persistence/test_structure_service_persistence.py -q` | 0 | 18 | 0 | 0 | 0 | 1.33s |
| **E4: Structural Evaluation (Model/Repo)** | `.venv\Scripts\python.exe -m pytest tests/persistence/test_structural_evaluation_persistence.py -q` | 0 | 17 | 0 | 0 | 0 | 0.30s |
| **E4: Structural Evaluation (Service)** | `.venv\Scripts\python.exe -m pytest tests/persistence/test_structural_evaluation_service_persistence.py -q` | 0 | 28 | 0 | 0 | 0 | 1.90s |
| **Persistence Infrastructure: Migrations** | `.venv\Scripts\python.exe -m pytest tests/persistence/test_alembic_migrations.py -q` | 0 | 1 | 0 | 0 | 0 | 0.53s |
| **Persistence Infrastructure: Engine/Session** | `.venv\Scripts\python.exe -m pytest tests/persistence/test_engine_and_session.py -q` | 0 | 5 | 0 | 0 | 0 | 0.09s |
| **Persistence Infrastructure: Constraints** | `.venv\Scripts\python.exe -m pytest tests/persistence/test_models_and_constraints.py -q` | 0 | 10 | 0 | 0 | 1 | 0.16s |
| **Persistence Infrastructure: Repositories** | `.venv\Scripts\python.exe -m pytest tests/persistence/test_repositories.py -q` | 0 | 7 | 0 | 0 | 0 | 0.14s |
| **Core Structure Evaluation** | `.venv\Scripts\python.exe -m pytest tests/structure_evaluation/ -q` | 0 | 60 | 0 | 0 | 3 | 0.80s |
| **Backend API Compatibility** | `.venv\Scripts\python.exe -m pytest tests/backend/ -q` | 0 | 162 | 0 | 2 | 1 | 11.16s |
| **Property Service Workflow** | `.venv\Scripts\python.exe -m pytest tests/property_prediction/test_property_service.py -q` | 0 | 15 | 0 | 0 | 0 | 3.20s |
| **Colab Workflow** | `.venv\Scripts\python.exe -m pytest tests/structure_prediction/test_colab_workflow.py -q` | 0 | 34 | 0 | 0 | 0 | 1.95s |
| **TOTAL (Unique Test Executions)** | — | **0** | **415** | **0** | **2** | **5** | **23.29s** |

*Note on Skipped Tests:* Exactly 2 tests skipped in `tests/backend/test_structural_evaluation_api.py` due to Windows OS unprivileged symlink creation restrictions (`SeCreateSymbolicLinkPrivilege`).

---

## 16. Verified, Partially Verified, and Unverified Scenarios

| Scenario | Required Verification | Status | Evidence / Analysis |
|---|---|---|---|
| **Generation to property prediction** | Same canonical candidate identity | **Verified** | Verified by tests (`test_generation_persistence.py`, `test_property_service_persistence.py`) and source code. Both use `cand_{sha256}` derived via identical sequence normalization. |
| **Property prediction to structure prediction** | Correct candidate association | **Verified** | Verified by tests (`test_property_service_persistence.py`, `test_structure_service_persistence.py`). Foreign keys point to `candidates.candidate_id`. |
| **Structure prediction to evaluation** | Exact prediction-to-artifact association | **NOT VERIFIED / DEFECT** | `EvaluationService` matches by path string suffix with fallback to newest prediction. Can attach wrong `prediction_id` when multiple predictions exist. No SHA-256 hash check. |
| **Multiple predictions** | Correct history and exact artifact selection | **Partially Verified** | History retrieval ordered newest-first is verified for `ColabService` and `StructurePredictionRepository`. Exact artifact selection in `EvaluationService` is **Failed / Defect**. |
| **Failed prediction** | No misleading successful downstream association | **Verified** | Verified by tests: failed predictions persist `status="failed"`. Candidates with non-completed predictions are skipped during evaluation. |
| **Failed evaluation** | No partial successful evaluation record | **Verified** | Verified by test `test_9_missing_metrics_remain_missing_on_skipped_failed`: metrics remain null on failed/skipped records. |
| **Candidate mismatch** | Operation fails safely | **Verified** | Verified by tests: raises `CandidateNotFoundError` or `CandidateSequenceCollisionError`. Zero fallback candidates created. |
| **Sequence mismatch** | Operation fails safely | **Verified** | Verified by tests: sequence divergence against stored candidate raises `CandidateSequenceCollisionError`. |
| **Service recreation** | Results retrieved from database | **Verified** | Verified across all four services by dedicated service recreation tests (`test_13`, `test_10`, `test_24`). |
| **Transaction rollback** | No partial persistence | **Verified** | Verified by rollback tests across all four services. Partial database writes are cleanly rolled back. |
| **Cache consistency** | Cache reflects committed database state | **Verified** | Verified by tests: in-memory state mutations occur strictly after `session_scope()` commits. |
| **API retrieval** | Correct persisted records returned | **Verified** | Verified by API tests (`test_generation_api.py`, `test_property_api.py`, `test_structural_evaluation_api.py`). |

---

## 17. Critical, Major, and Minor Findings

### Critical Finding (Verdict Trigger)
- **CRITICAL-01: Inexact Structure Prediction Association in EvaluationService (`backend/services/evaluation_service.py`, lines 669–689):**
  1. *Ambiguous suffix matching:* `p_path_clean.endswith(cand_path_clean)` matches the newest prediction when `cand.predicted_structure_path` is a bare filename (e.g. `cand_1.pdb`), associating the evaluation with a different prediction from another generation folder.
  2. *Unsafe newest fallback:* When path strings do not match, the code silently falls back to `matched_pred = completed_preds[0]`, attaching the evaluation to the newest prediction without verifying that it produced the evaluated artifact.
  3. *Unconditional assignment on failed/skipped evaluations:* Lines 684–686 assign `preds[0].prediction_id` unconditionally to failed and skipped evaluation records.
  4. *Missing file hash verification:* No SHA-256 verification is performed against `structure_predictions.structure_file_sha256`.
  5. *Schema gap:* `CandidateRecord` and `BaselineGenerationResponse` lack a `prediction_id` field, preventing upstream services from passing the exact prediction ID to `EvaluationService`.

### Major Findings
- **MAJOR-01: Absence of Unified End-to-End Test:**
  No single automated test imports and exercises all four services (`GenerationService` -> `PropertyService` -> `ColabService` -> `EvaluationService`) in a continuous pipeline on a single database session.
- **MAJOR-02: Overwrite of Predicted Structure Path in ColabService (`backend/services/colab_service.py`, lines 1022–1027):**
  `ColabService.get_generation_structure_status()` overwrites `c.predicted_structure_path` with `latest.output_structure_path`. If candidate C is subsequently re-predicted in a later generation `gen_2`, querying `gen_1` will overwrite `cand.predicted_structure_path` with `gen_2`'s path. Subsequent evaluations of `gen_1` then fail directory containment check (`is_relative_to(gen_prediction_dir)`).

### Minor Findings
- **MINOR-01: Production DB Unmigrated:** `data/ipdp.db` is at Alembic revision `5b6a8b1d5927` rather than `e51466dc8605`. This is expected before final production migration rollout, but must be managed when deployment occurs.
- **MINOR-02: Platform Symlink Skips:** 2 tests in `test_structural_evaluation_api.py` are skipped on Windows without developer symlink privileges.
- **MINOR-03: SAWarning in Duplicate Key Test:** `test_models_and_constraints.py` produces an expected SQLAlchemy warning when intentionally asserting primary key conflicts.

---

## 18. Production Database Safety Findings

The production database `data/ipdp.db` was inspected strictly read-only:
- **File Path:** `D:\IPDP-2\data\ipdp.db`
- **File Size:** `53,248 bytes` (completely unchanged throughout the audit)
- **Alembic Revision:** `5b6a8b1d5927`
- **Tables Present:** `alembic_version`, `candidates`, `generations`, `generation_candidates`
- **Row Counts:**
  - `candidates`: 0
  - `generations`: 0
  - `generation_candidates`: 0
- **Integrity Confirmation:** Zero write operations, migrations, or DDL statements were executed against `data/ipdp.db`.

---

## 19. Repository Preservation Confirmation

Post-audit Git verification confirms:
- **Branch:** `feature/esmif1-adapter` (unchanged)
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95` (unchanged)
- **Staged Changes:** 0 (`git diff --cached --stat` empty)
- **Tracked Modified Files:** Exactly the 17 pre-existing modified files (unchanged)
- **Created Files:** Exactly one audit report: `docs/STAGE_2B_STEP_7G_MILESTONE_1C_E5_END_TO_END_PERSISTENCE_ACCEPTANCE_AUDIT.md`
- **No application code, existing tests, migrations, or database files were modified or deleted.**

---

## 20. Recommended Next Milestone

Because Milestone 1C-E5 is **REJECTED** due to CRITICAL-01:

1. **Recommended Corrective Milestone:**
   - **Stage 2B – Step 7H – Milestone 1C-E5-FIX: Exact Structure Prediction Association & Pipeline Closure**
2. **Specific Corrective Tasks Required:**
   - Update `CandidateRecord` and `CandidateStructuralEvaluationItem` to include `prediction_id: Optional[str]`.
   - Update `ColabService` to assign the exact `prediction_id` to `target_candidate.prediction_id` upon structure import.
   - Update `EvaluationService` to:
     - Require and use `cand_ref.prediction_id` directly when present.
     - Verify evaluated PDB file SHA-256 against `pred.structure_file_sha256`.
     - Remove the unsafe `matched_pred = completed_preds[0]` fallback; raise `StructurePredictionNotFoundError` or `PredictionArtifactMismatchError` if exact match fails.
     - For failed/skipped evaluations, only associate with a prediction if candidate prediction was attempted for that specific generation run.
   - Author a comprehensive end-to-end integration test (`tests/persistence/test_end_to_end_persistence_pipeline.py`) that chains `GenerationService` -> `PropertyService` -> `ColabService` -> `EvaluationService` and explicitly tests candidate multi-prediction disambiguation.
