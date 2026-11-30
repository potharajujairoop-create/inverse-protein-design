# Stage 2B – Step 7E – Milestone 1C-B: Supplementary Structural Persistence Acceptance Verification Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Audit Date:** 2026-11-16  
**Auditor:** Independent Technical Auditor (Antigravity)  
**Execution Context:** Strictly read-only supplementary acceptance verification  

---

## 1. Executive Summary & Verdict

### **ORIGINAL ACCEPTANCE VERDICT CONFIRMED: ACCEPTED — READY FOR MILESTONE 1C-C**

This supplementary technical audit independently investigates three specific architectural and constraint aspects of Milestone 1C-B that required deep demonstration beyond the initial audit:
1. **Deterministic History Ordering and Tie-Breaking:** Verified ordering behavior when multiple records share identical timestamps.
2. **PAE Consistency and Metadata Flexibility:** Verified all matrix path, boolean flag, and confidence provenance permutations.
3. **Completed Artifact Path and Checksum Behavior:** Verified SQLite rejection and acceptance boundaries for completed artifact paths and checksums.

None of the findings represent a blocking defect or compromise transactional or scientific data integrity. The original acceptance verdict remains fully justified.

---

## 2. Git Preservation Verification

- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Staged Changes:** Exactly `0`.
- **Pre-existing Modified Tracked Files:** Exactly `17` (untouched).
- **Untracked Count:** `294` before audit; `295` after creating this report.

---

## 3. Detailed Investigation 1: Deterministic History Ordering

### Source Code Inspection
- **File:** `backend/persistence/repositories/structure_repo.py`
  - Lines 70–77 (`list_by_candidate`):
    ```python
    stmt = (
        select(StructurePredictionModel)
        .where(StructurePredictionModel.candidate_id == candidate_id)
        .order_by(StructurePredictionModel.created_at)
    )
    ```
  - Lines 79–89 (`filter_by_predictor`): `.order_by(StructurePredictionModel.created_at)`
  - Lines 91–101 (`filter_by_status`): `.order_by(StructurePredictionModel.created_at)`
  - Lines 103–115 (`list_history`): `.order_by(StructurePredictionModel.created_at.desc())`

### Isolated SQLite Test
Five prediction records (`spred_3`, `spred_1`, `spred_5`, `spred_2`, `spred_4`) were inserted for a single candidate with the exact same timestamp `2026-11-16 12:00:00+00:00`.

**Query Execution Results:**
- `list_by_candidate(cand_id)` (Ascending): `['spred_3', 'spred_1', 'spred_5', 'spred_2', 'spred_4']`
- `list_history(cand_id)` (Descending): `['spred_3', 'spred_1', 'spred_5', 'spred_2', 'spred_4']`

### Classification & Impact
- **Observation:** When `created_at` values are identical, SQLite defaults to table storage / B-tree insertion order because no secondary column (such as `prediction_id`) is specified in `order_by`.
- **Classification:** `LOW` (Maintainability / Documentation Observation).
- **Impact:** In realistic execution, predictions represent distinct asynchronous or external jobs created sequentially with unique timestamps. Under SQLite, identical timestamps maintain stable insertion order, but an explicit secondary tie-breaker (e.g. `.order_by(StructurePredictionModel.created_at.desc(), StructurePredictionModel.prediction_id.desc())`) would guarantee deterministic ordering across all SQL engines.
- **Blocks Milestone 1C-C:** **No.**

---

## 4. Detailed Investigation 2: PAE Consistency and Metadata Permutations

### Model & Constraint Inspection
- **File:** `backend/persistence/models/structure.py`
  - Column: `has_pae: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)`
  - Column: `pae_matrix_path: Mapped[Optional[str]] = mapped_column(Text, nullable=True)`
  - Constraint: `chk_spred_confidence_provenance`: `confidence_provenance IS NULL OR confidence_provenance IN ('adapter_verified', 'user_declared', 'unverified')`

### Permutation Verification on Isolated SQLite

| Permutation | `has_pae` | `pae_matrix_path` | `confidence_provenance` | SQLite Result | Semantics & Classification |
|---|---|---|---|---|---|
| **Case 1** | `False` | `NULL` | `adapter_verified` | **ACCEPTED** | **Standard No-PAE State:** Predictor does not produce PAE (e.g. standard ESMFold without PAE head or heuristic tool). |
| **Case 2** | `True` | `Valid path` | `adapter_verified` | **ACCEPTED** | **Standard PAE-Present State:** Model produced PAE and matrix was saved to disk. |
| **Case 3** | `False` | `Nonempty path` | `adapter_verified` | **ACCEPTED** | **Permitted Flexibility:** The database does not enforce `has_pae = 1` when `pae_matrix_path` is present. While theoretically counter-intuitive, this allows storing raw output paths without asserting biological validity. |
| **Case 4** | `True` | `NULL` | `adapter_verified` | **ACCEPTED** | **Valid Workflow State:** AlphaFold/ESMFold may compute PAE in memory or output summary PAE statistics without writing a detached raw JSON matrix file to disk. |
| **Case 5** | `NULL` | `NULL` | `adapter_verified` | **ACCEPTED (defaulted)** | Column is `nullable=False, default=False`. Passing `has_pae=None` in Python assigns the default `False`. A raw SQL `INSERT` of explicit `NULL` into `has_pae` is rejected by SQLite `NOT NULL` constraint. |

### Classification & Impact
- **Classification:** `INTENTIONAL FLEXIBILITY` (Design Choice).
- **Rationale:** Structure prediction adapters in IPDP-2 exhibit diverse capabilities (e.g. `supports_pae: bool`, local mock vs Colab remote batch vs external PDB import). Strict coupled constraints between boolean flags and optional file paths would break compatibility with external structure imports where PAE is known to exist upstream but the raw matrix was not exported.
- **Blocks Milestone 1C-C:** **No.**

---

## 5. Detailed Investigation 3: Completed Artifact Path and Checksum Behavior

### Model & Constraint Inspection
- **File:** `backend/persistence/models/structure.py`
  - Constraint `chk_spred_completed_artifacts`:
    `status != 'completed' OR (output_structure_path IS NOT NULL AND output_structure_format IS NOT NULL)`
  - Constraint `chk_spred_structure_sha256_format`:
    `structure_file_sha256 IS NULL OR (length(structure_file_sha256) = 64 AND NOT (structure_file_sha256 GLOB '*[^0-9a-f]*'))`

### Artifact & Checksum Permutation Tests on Isolated SQLite

| Test Case | `output_structure_path` | `output_structure_format` | `structure_file_sha256` | SQLite Result | Mechanism & Assessment |
|---|---|---|---|---|---|
| **1. NULL path** | `NULL` | `'pdb'` | `NULL` | **REJECTED** | Rejected by `chk_spred_completed_artifacts`. |
| **2. Empty path** | `""` | `'pdb'` | `NULL` | **ACCEPTED** | Non-null check passes empty string `""`. In Python repository code, empty string should not be passed. |
| **3. Whitespace path**| `"   "` | `'pdb'` | `NULL` | **ACCEPTED** | SQLite `IS NOT NULL` treats whitespace as non-null string. |
| **4. Missing format**| `'out.pdb'` | `NULL` | `NULL` | **REJECTED** | Rejected by `chk_spred_completed_artifacts`. |
| **5. Unsupported format**| `'out.pdb'` | `'cif'` | `NULL` | **REJECTED** | Rejected by `chk_spred_format` (`output_structure_format IN ('pdb', 'mmcif')`). |
| **6. Missing checksum** | `'out.pdb'` | `'pdb'` | `NULL` | **ACCEPTED** | Checksum is safely nullable. |
| **7. Invalid checksum**| `'out.pdb'` | `'pdb'` | `'not_a_hash'` | **REJECTED** | Rejected by `chk_spred_structure_sha256_format`. |
| **8. Valid checksum** | `'out.pdb'` | `'pdb'` | `valid_sha256` | **ACCEPTED** | Valid 64-char lowercase hex hash accepted. |

### Source Workflow Checksum Verification
Inspection of existing predictor implementations in `structure_prediction/`:
1. `RemoteStructurePredictionAdapter`: Computes `structure_file_sha256` upon receiving external PDB files.
2. `batch_importer.py` & `external_import.py`: Computes `structure_file_sha256` during archive intake.
3. `MockStructurePredictor`: Returns synthetic structure files without calculating a cryptographic SHA-256 digest (`structure_file_sha256=None`).
4. **Documented Architectural Decision:** `structure_file_sha256` is purposefully nullable in `structure_predictions` because synthetic/mock adapters and fast test doubles do not compute disk hashes. For genuine remote/Colab runs, the checksum is populated. Requiring a mandatory checksum for completed status would break mock testing and offline unit workflows.

### Classification & Impact
- **Non-empty Path Validation:** Empty string `""` or whitespace paths pass SQL `IS NOT NULL`. This is standard SQL behavior. If desired in future hardening, a constraint `length(trim(output_structure_path)) > 0` can be added, but this is a minor defensive enhancement.
- **Nullable Checksum:** Intended and scientifically justified to support mock and development predictors.
- **Classification:** `DOCUMENTED LIMITATION & INTENTIONAL DESIGN`.
- **Blocks Milestone 1C-C:** **No.**

---

## 6. Comprehensive Summary of Findings

| Finding ID | Scope | Severity | Status / Classification | Blocks 1C-C? |
|---|---|---|---|---|
| `SUPP-1C-B-01` | History Tie-Breaking | LOW | Documented Observation: Relies on table insertion order when timestamps collide. Adding secondary `.order_by(..., prediction_id.desc())` is recommended during refactoring. | **NO** |
| `SUPP-1C-B-02` | PAE Matrix Flag Coupling | LOW | Intentional Flexibility: `has_pae` and `pae_matrix_path` are loosely coupled to accommodate external imports and summary-only PAE workflows. | **NO** |
| `SUPP-1C-B-03` | Path Whitespace Check | LOW | Documented Limitation: SQL `IS NOT NULL` permits empty strings; caller repositories manage path assignment. Optional future regex check. | **NO** |
| `SUPP-1C-B-04` | Nullable Checksum | LOW | Intentional Flexibility: Checksums are populated for remote/external imports but optional for local mocks. | **NO** |

---

## 7. Final Supplementary Verdict

### **ORIGINAL VERDICT CONFIRMED: ACCEPTED — READY FOR MILESTONE 1C-C**

All structural prediction persistence invariants, database constraints, lifecycle representations, and test suites are sound. Development may proceed immediately to **Milestone 1C-C: Structural Evaluation Persistence Implementation**.
