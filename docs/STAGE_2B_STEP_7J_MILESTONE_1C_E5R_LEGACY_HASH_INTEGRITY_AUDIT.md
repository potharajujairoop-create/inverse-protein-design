# Stage 2B – Step 7J – Milestone 1C-E5R: Legacy Artifact Hash Integrity Acceptance Audit Report

**Audit Type:** Strictly Read-Only Technical Acceptance Audit  
**Audited Concern:** Artifact integrity verification bypass for predictions with missing (`NULL`) SHA-256 hashes  
**Project Directory:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Audited HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Accepted Migration:** `e51466dc8605`  
**Audit Date:** 2026-11-17  
**Audit Verdict:** **REJECTED — CORRECTIVE IMPLEMENTATION REQUIRED**

---

## 1. Executive Summary

In Milestone 1C-E5R and its independent audit (Step 7I), the implementation successfully established exact prediction-to-candidate association via explicit `prediction_id` propagation, eliminated the unsafe newest-completed fallback (`matched_pred = completed_preds[0]`), and implemented SHA-256 hash comparison against `StructurePredictionModel.structure_file_sha256`.

However, the audit in Step 7I noted a residual policy behavior:
```python
if exact_pred.structure_file_sha256 and artifact_sha256:
    if exact_pred.structure_file_sha256 != artifact_sha256:
        raise PredictionArtifactMismatchError(...)
```

Because `StructurePredictionModel.structure_file_sha256` is nullable in the database schema (`nullable=True`), if a prediction record has `structure_file_sha256 IS NULL` (a legacy record or unhashed record), the truthiness condition evaluates to `False`. The service silently bypasses SHA-256 verification, proceeds with structural superposition and TM-score calculations, and permanently inserts a structural evaluation row into `structural_evaluations`.

This targeted audit investigated whether an evaluation can be persisted when the exact identity and integrity of the evaluated artifact cannot be established.

### Audit Verdict: **REJECTED — CORRECTIVE IMPLEMENTATION REQUIRED**

**Primary Audit Finding:**  
The exact-artifact integrity requirement is **violated** for legacy predictions with missing hashes:
1. In both the explicit-ID pathway (Case C) and the legacy fallback pathway (Case D), `EvaluationService` permits structural evaluations to proceed and persist database rows when `structure_file_sha256` is `NULL`.
2. When `structure_file_sha256` is `NULL`, the system has zero cryptographic guarantee that the file currently residing on disk is the artifact that was originally predicted. If the file on disk is replaced, tampered with, or swapped with an arbitrary structure of identical sequence, the evaluation succeeds and records metrics against the prediction ID (Case G2).
3. Backwards compatibility was implemented permissively rather than safely: missing hashes are silently treated as successful integrity verification.
4. While newly imported predictions through `ColabService` always compute and store SHA-256 hashes, the persistence layer does not enforce this at the database constraint level or at the evaluation ingestion level.

A corrective implementation is strictly required to enforce fail-closed integrity verification.

---

## 2. Verified Branch and HEAD

Git working tree verification:
- **Repository Path:** `D:\IPDP-2\`
- **Branch:** `feature/esmif1-adapter`
- **Current HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Expected HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Concordance:** Exact match. Zero commits, merges, or branch alterations were made.

---

## 3. Database Nullability and Migration Findings

### 3.1 Migration `e51466dc8605`
Inspection of `backend/persistence/migrations/versions/e51466dc8605_consolidated_predictions_and_evaluations.py`:
- **Column Definition (Line 101):**
  ```python
  sa.Column("structure_file_sha256", sa.String(length=64), nullable=True),
  ```
  `structure_file_sha256` is explicitly nullable.
- **Format Check Constraint (Line 140):**
  ```python
  "structure_file_sha256 IS NULL OR (length(structure_file_sha256) = 64 AND NOT (structure_file_sha256 GLOB '*[^0-9a-f]*'))"
  ```
  Enforces that if non-null, the hash must be exactly 64 lowercase hexadecimal characters.
- **Completed Artifact Check Constraint (Line 144):**
  ```python
  "status != 'completed' OR (output_structure_path IS NOT NULL AND output_structure_format IS NOT NULL)"
  ```
  **Critical Gap:** The database check constraint for completed structure predictions enforces `output_structure_path IS NOT NULL` and `output_structure_format IS NOT NULL`, but **omits** `structure_file_sha256 IS NOT NULL`.
- **Pending/Running Constraint (Line 148):**
  ```python
  "status NOT IN ('pending', 'running') OR (output_structure_path IS NULL AND structure_file_sha256 IS NULL)"
  ```
  Enforces that pending/running predictions cannot hold artifact paths or hashes.

### 3.2 SQLAlchemy Model `StructurePredictionModel`
Inspection of `backend/persistence/models/structure.py`:
- **Line 53:** `structure_file_sha256: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)`
- **Lines 88–95:** Mirrors migration `e51466dc8605` constraints.

### 3.3 Repository Contract `StructurePredictionRepository`
Inspection of `backend/persistence/repositories/structure_repo.py`:
- **`create` (Lines 19–40):** `structure_file_sha256: Optional[str] = None`. Allows inserting completed records with `structure_file_sha256=None`.
- **`update_completed` (Lines 71–84):** `structure_file_sha256: str`. Parameter is typed as required string without default, ensuring `ColabService` callers provide a hash.

### 3.4 Production Database `data/ipdp.db`
- File size: 53,248 bytes.
- Last write time: `16-11-2026 18:22:41`.
- Pristine and untouched.

---

## 4. Hash Creation and Verification Pathways

### 4.1 Ingestion / Import Pathway (`ColabService.import_colab_structures`)
In `backend/services/colab_service.py`:
- **Line 827:** `file_sha256 = hashlib.sha256(struct_bytes).hexdigest()`
- **Line 847:** `"structure_file_sha256": file_sha256`
- **Lines 892 & 913:** Passed directly to repository `update_completed` or `create`.
- **Verification:** Every prediction imported through `ColabService` computes a genuine SHA-256 hash directly from the uploaded structure bytes and stores it in the database.

### 4.2 Structural Evaluation Verification Pathway (`EvaluationService`)
In `backend/services/evaluation_service.py`:
- **Line 695:** The runtime artifact on disk is read and hashed:
  ```python
  if cand_artifact_path.is_file():
      artifact_sha256 = hashlib.sha256(cand_artifact_path.read_bytes()).hexdigest()
  ```
- **Line 729 (Explicit Prediction ID Path A):**
  ```python
  if exact_pred.structure_file_sha256 and artifact_sha256:
      if exact_pred.structure_file_sha256 != artifact_sha256:
          raise PredictionArtifactMismatchError(...)
  matched_pred = exact_pred
  ```
- **Line 760 (Legacy / Heuristic Path B):**
  ```python
  if candidate_pred.structure_file_sha256 and artifact_sha256:
      if candidate_pred.structure_file_sha256 != artifact_sha256:
          raise PredictionArtifactMismatchError(...)
  matched_pred = candidate_pred
  ```

---

## 5. Explicit-ID Behavior for Missing Hashes (Case C)

When a candidate record carries an explicit `prediction_id`:
1. `EvaluationService` retrieves the prediction record from the database: `exact_pred = struct_repo.get_by_id(target_pid)`.
2. It validates candidate ownership (`exact_pred.candidate_id == cand_model.candidate_id`).
3. It validates completed status (`exact_pred.status == "completed"`).
4. It validates path correspondence (`p_resolved == cand_artifact_path`).
5. **The Hash Check:** It evaluates `if exact_pred.structure_file_sha256 and artifact_sha256:`.
6. When `exact_pred.structure_file_sha256` is `None`:
   - The condition is `False`.
   - The mismatch check is skipped entirely.
   - `matched_pred` is set to `exact_pred`.
   - Structural evaluation completes and is persisted in `structural_evaluations` with `prediction_id = exact_pred.prediction_id`.

**Finding:** An explicit `prediction_id` referencing a prediction record with a `NULL` hash successfully executes and persists an evaluation without verifying artifact integrity.

---

## 6. Legacy Fallback Behavior for Missing Hashes (Case D)

When `cand_ref.prediction_id` is absent:
1. `EvaluationService` filters candidate predictions: `completed_preds = [p for p in preds if p.status == "completed"]`.
2. It matches normalized artifact paths: `p_resolved == cand_artifact_path`.
3. If exactly one prediction matches the path (`len(path_matches) == 1`):
   - It evaluates `if candidate_pred.structure_file_sha256 and artifact_sha256:`.
   - If `candidate_pred.structure_file_sha256` is `None`, the check is bypassed.
   - `matched_pred = candidate_pred`.
   - Evaluation proceeds and persists a database row.

**Finding:** The fallback pathway also allows unverified evaluations to persist when a single path match has a `NULL` hash.

---

## 7. Results of Behavioral Verification Cases A–G

All cases were executed against isolated in-memory SQLite databases with foreign-key enforcement enabled (`PRAGMA foreign_keys=ON`).

| Case | Scenario Tested | Outcome Observed | Persisted DB Rows | Cryptographic Guarantee |
|---|---|---|---|---|
| **A** | Valid stored SHA-256; unchanged artifact | Evaluated successfully (`status="completed"`) | 1 row (`prediction_id="pred_a"`, `rmsd=0.0`) | **Verified.** Exact hash match established. |
| **B** | Valid stored SHA-256; modified artifact | Rejected with `PredictionArtifactMismatchError` (HTTP 500) | 0 rows (Transaction rolled back) | **Verified.** Modification detected and rejected. |
| **C** | Missing stored SHA-256; explicit prediction ID | Evaluated successfully (`status="completed"`) | 1 row (`prediction_id="pred_c"`) | **FAILED.** Hash check bypassed; unverified artifact persisted. |
| **D** | Missing stored SHA-256; legacy fallback | Evaluated successfully (`status="completed"`) | 1 row (`prediction_id="pred_d"`) | **FAILED.** Hash check bypassed; unverified artifact persisted. |
| **E** | Empty string `""` or malformed hash | Rejected by SQLite `chk_spred_structure_sha256_format` (`IntegrityError`) | 0 rows | **Verified.** Malformed/empty strings rejected at DB level. |
| **F** | Two path matches, both missing hashes | Rejected with `StructurePredictionMismatchError` ("Multiple predictions match...") | 0 rows (Transaction rolled back) | **Verified.** Ambiguity fails closed. |
| **G1** | Valid hash stored; artifact modified between parse and persistence | Rejected with `PredictionArtifactMismatchError` | 0 rows (Transaction rolled back) | **Verified.** Persistence hash check detects discrepancy. |
| **G2** | Missing hash stored; artifact modified between parse and persistence | Evaluated successfully with original coordinates | 1 row (`prediction_id="pred_g2"`) | **FAILED.** System is blind to artifact substitution. |

---

## 8. Analysis of Actual Persisted Database State

In Cases C, D, and G2:
- A new row was inserted into `structural_evaluations` with:
  - `evaluation_status = "evaluated"`
  - `prediction_id = <pred_id>`
  - `candidate_id = <cand_id>`
  - Computed metrics: `ca_rmsd_angstrom`, `fixed_alignment_tm_score`, `rotation_matrix`, `translation_vector`.
- In the database, the foreign key constraint `fk_seval_prediction` (`FOREIGN KEY (prediction_id, candidate_id) REFERENCES structure_predictions(prediction_id, candidate_id)`) was satisfied because the prediction record existed and belonged to the candidate.
- However, the `structure_predictions` row had `structure_file_sha256 = NULL`.
- Therefore, anyone querying the database cannot verify whether the structural metrics recorded in `structural_evaluations` correspond to the artifact that was actually predicted, or to an altered file on disk.

---

## 9. Defect Severity Classification

### Defect: Permissive Evaluation of Unhashed Structure Predictions
- **Classification:** **CRITICAL DEFECT (Integrity Verification Bypass)**
- **Source File:** `backend/services/evaluation_service.py` (lines 729–735, 760–765)
- **Database File:** `backend/persistence/models/structure.py` (line 92), `e51466dc8605` (line 144)
- **Justification:**
  The core scientific requirement of Stage 2B Step 7 is exact candidate and prediction identity. Structural evaluations produce metrics (RMSD, TM-score) that guide protein engineering decisions. Permitting evaluations to proceed and persist against predictions whose artifact identity cannot be cryptographically established allows unverified or corrupted artifacts to be certified in the database.
  Under the audit guidelines: *"A critical integrity bypass must not be classified as a minor documentation issue."*

---

## 10. Technically Defensible Corrective Mechanisms (Non-Implemented Recommendations)

To resolve this defect without compromising data integrity, one of the following approaches should be implemented in a subsequent corrective milestone:

### Approach 1: Strict Fail-Closed Service Enforcement (Recommended)
In `backend/services/evaluation_service.py`:
Require `exact_pred.structure_file_sha256` to be present and non-empty for any completed prediction undergoing evaluation:
```python
if not exact_pred.structure_file_sha256:
    raise PredictionArtifactMismatchError(
        f"Structure prediction '{exact_pred.prediction_id}' has no recorded SHA-256 hash. "
        f"Artifact integrity cannot be verified; evaluation rejected."
    )
if exact_pred.structure_file_sha256.lower() != artifact_sha256.lower():
    raise PredictionArtifactMismatchError(...)
```
And in Path B:
```python
if not candidate_pred.structure_file_sha256:
    raise PredictionArtifactMismatchError(
        f"Structure prediction '{candidate_pred.prediction_id}' has no recorded SHA-256 hash. "
        f"Artifact integrity cannot be verified; evaluation rejected."
    )
```
- **Advantage:** Enforces strict fail-closed behavior immediately. Zero unverified evaluations can ever be persisted.
- **Impact on Accepted Baseline:** All predictions imported through `ColabService` already carry non-null SHA-256 hashes and will continue to pass seamlessly. Only unhashed legacy records or manually corrupted records will be rejected.

### Approach 2: Database Check Constraint Hardening
Update the database schema constraint `chk_spred_completed_artifacts` to require `structure_file_sha256 IS NOT NULL`:
```sql
CheckConstraint(
    "status != 'completed' OR (output_structure_path IS NOT NULL AND output_structure_format IS NOT NULL AND structure_file_sha256 IS NOT NULL)",
    name="chk_spred_completed_artifacts"
)
```
- **Advantage:** Enforces non-null hashes at the storage engine level.
- **Requirement:** Would require an Alembic migration to update the table constraint.

### Approach 3: Offline Administrative Backfill Script
For any historical or development database that contains completed predictions with `structure_file_sha256 IS NULL`:
Provide a standalone, read-and-verify CLI utility that:
1. Inspects each completed prediction with `structure_file_sha256 IS NULL`.
2. Locates the artifact on disk, verifies that its sequence matches the candidate sequence, and computes its SHA-256.
3. Updates `structure_file_sha256` in the database with an administrative audit log.
4. Marks predictions as `failed` if the artifact is missing or corrupted.

---

## 11. Final Acceptance Decision

Because `EvaluationService` currently allows structural evaluations to proceed and persist database rows when `structure_file_sha256` is `NULL`, bypassing cryptographic artifact verification (proven empirically in Cases C, D, and G2), the implementation fails the exact-artifact integrity requirement.

**FINAL AUDIT VERDICT: REJECTED — CORRECTIVE IMPLEMENTATION REQUIRED**

A narrowly scoped corrective implementation is required to enforce fail-closed hash verification in `EvaluationService`.
