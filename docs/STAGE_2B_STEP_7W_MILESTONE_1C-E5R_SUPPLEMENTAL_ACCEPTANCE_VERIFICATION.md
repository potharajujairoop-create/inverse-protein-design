# Stage 2B – Step 7W: Supplemental Read-Only Acceptance Verification Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Milestone:** 1C-E5R – Durable Exact Artifact Identity  
**Implementation Under Audit:** Step 7U-R  
**Previous Audit:** Step 7V  
**Audit Type:** Strictly Read-Only Supplemental Acceptance Verification  
**Audit Timestamp:** 2026-11-17T08:02:00+05:30  

---

## 1. Final Verdict

# `AUDIT INCOMPLETE — ADDITIONAL EVIDENCE REQUIRED`

### Verdict Justification
Pursuant to the mandatory verdict rules defined in Section 8 of the audit instructions:
- *"Use `SUPPLEMENTAL VERIFICATION PASSED` only if all required cases were actually executed and passed."*
- *"If symlink tests could not be executed, use `AUDIT INCOMPLETE — ADDITIONAL EVIDENCE REQUIRED`."*
- *"Do not claim a skipped test passed based on code inspection."*

On this Windows host, no POSIX-compatible environment is available (WSL reported `has no installed distributions`, and `bash` is not present). Furthermore, native Windows file symbolic link creation failed with `OSError: [WinError 1314] A required privilege is not held by the client`. 

While all non-symlink verification suites (explicit prediction-ID resolution, unique fallback resolution, ambiguous same-path rejection, Step 7T Experiments C1 and C2, and directory junction containment) were **executed, reproduced, and passed completely**, the five specific file-level symlink cases could not be executed on this machine without altering system privileges or installing third-party software (which is strictly forbidden by preservation rules). Consequently, the formal verdict is **`AUDIT INCOMPLETE — ADDITIONAL EVIDENCE REQUIRED`** pending execution of the file-symlink test matrix in a POSIX/Linux environment.

---

## 2. Initial Preservation Snapshot

Recorded prior to any test execution on 2026-11-17T07:56:47+05:30:

```
=== BRANCH ===
feature/esmif1-adapter

=== HEAD ===
552906c79677f0c5f7134175285358289919dc95

=== STATUS SHORT ===
 M ARCHITECTURE.md
 M README.md
 M backend/schemas/__init__.py
 M backend/schemas/candidate.py
 M backend/schemas/structure.py
 M backend/services/__init__.py
 M property_prediction/__init__.py
 M property_prediction/solubility/__init__.py
 M property_prediction/thermostability/__init__.py
 M sequence_generation/common/__init__.py
 M sequence_generation/esmif1/adapter.py
 M sequence_generation/proteinmpnn/adapter.py
 M sequence_generation/proteinsolver/adapter.py
 M sequence_validation/__init__.py
 M stability_analysis/__init__.py
 M structure_evaluation/__init__.py
 M structure_prediction/__init__.py
?? alembic.ini
?? backend/api/colab.py
?? backend/api/evaluation.py
?? backend/api/generation.py
?? backend/api/property.py
?? backend/api/structure.py
?? backend/main.py
?? backend/persistence/
?? backend/schemas/colab.py
?? backend/schemas/evaluation.py
?? backend/schemas/generation.py
?? backend/schemas/property.py
?? backend/services/colab_service.py
?? backend/services/evaluation_service.py
?? backend/services/generation_service.py
?? backend/services/property_service.py
?? backend/services/structure_service.py
?? data/
?? docs/ [all 77 prior documentation markdown files]
?? requirements.txt
?? scripts/ [all validation scripts]
?? tests/ [all test directories]

=== DIFF CACHED STAT ===
(empty - 0 staged changes)

=== MIGRATION HASHES ===
Algorithm : SHA256
Hash      : B182845AB495D83B340681EC7924E989EA3BA42F899909DCA7F7AECD49EC3006
Path      : D:\IPDP-2\backend\persistence\migrations\versions\e51466dc8605_consolidated_predictions_and_evaluations.py

Algorithm : SHA256
Hash      : 675FEDF1AE9871168A0BF62F7B38AE1BB6668D195B91FFC8B04303BE0F346A15
Path      : D:\IPDP-2\backend\persistence\migrations\versions\f7a281c901e4_add_structural_evaluation_artifact_payload.py

=== PROD DB METADATA ===
FullName               Length LastWriteTime      
--------               ------ -------------      
D:\IPDP-2\data\ipdp.db  53248 16-11-2026 18:22:41
```

---

## 3. Final Preservation Snapshot

Recorded upon audit completion on 2026-11-17T08:01:52+05:30:

```
=== BRANCH ===
feature/esmif1-adapter (Identical)

=== HEAD ===
552906c79677f0c5f7134175285358289919dc95 (Identical)

=== DIFF CACHED STAT ===
(empty - 0 staged changes)

=== DIFF STAT ===
17 files changed, 693 insertions(+), 12 deletions(-) (Identical to initial baseline)

=== MIGRATION HASHES ===
e51466dc8605: B182845AB495D83B340681EC7924E989EA3BA42F899909DCA7F7AECD49EC3006 (Identical)
f7a281c901e4: 675FEDF1AE9871168A0BF62F7B38AE1BB6668D195B91FFC8B04303BE0F346A15 (Identical)

=== PROD DB METADATA ===
FullName               Length LastWriteTime      
--------               ------ -------------      
D:\IPDP-2\data\ipdp.db  53248 16-11-2026 18:22:41 (Untouched)
```

No tracked or untracked project files were modified. The production database was never opened or connected to.

---

## 4. Execution Environment and Symlink Verification

### 4.1 Environment Check
- Command: `wsl --list --verbose`
- Result: `Windows Subsystem for Linux has no installed distributions.` (Exit code 1)
- Command: `bash --version`
- Result: Not found (Exit code 1)
- Command: `python -c "os.symlink(...)"`
- Result: `OSError: [WinError 1314] A required privilege is not held by the client`
- **Audit Compliance:** In accordance with Section 4.1, file-level symlink tests are reported as **NOT EXECUTED**.

### 4.2 Symlink Test Matrix & Directory Junction Verification

| Case | Scenario Description | Path / Link Type | Execution Status | Actual Result / Defense Mechanism |
| :---: | :--- | :--- | :--- | :--- |
| **1** | Symlink inside Gen A pointing outside prediction root | File Symlink | **NOT EXECUTED** | Skipped due to Windows `WinError 1314` privilege restriction. |
| **2** | Symlink inside Gen A pointing to file in Gen B | File Symlink | **NOT EXECUTED** | Skipped due to Windows `WinError 1314` privilege restriction. |
| **3** | Symlink chain whose final target is outside Gen A | File Symlink | **NOT EXECUTED** | Skipped due to Windows `WinError 1314` privilege restriction. |
| **4** | Symlink to valid file inside Gen A | File Symlink | **NOT EXECUTED** | Skipped due to Windows `WinError 1314` privilege restriction. |
| **5** | Normal non-symlink path inside Gen A (Control) | Regular File | **EXECUTED / PASSED** | Evaluated successfully; 1 evaluation row committed. |
| **Aux** | NTFS Directory Junction inside Gen A pointing to external directory | Directory Junction (`mklink /J`) | **EXECUTED / PASSED** | Candidate `predicted_structure_path = "gen_junc_a/sub_junc/cand_escape.pdb"`. `resolved_cand_path.is_relative_to(gen_prediction_dir)` evaluated to `False`. **Rejected by Level B Path Containment**; evaluation was aborted prior to metric computation; 0 evaluated rows and 0 artifact payloads committed. |

---

## 5. Explicit Prediction-ID Resolution Test Results (Section 5.1)

All 7 explicit prediction-ID resolution scenarios were executed in an isolated environment against temporary databases:

| Scenario | Candidate ID | Explicit Prediction ID | Tested Condition | Expected Result | Actual Result | Committed Rows | Status |
| :---: | :--- | :--- | :--- | :--- | :--- | :---: | :---: |
| **5.1.1** | Canonical (`cand_5a52...`) | `spred_511` | Correct prediction ID, candidate, generation, metadata, and artifact | Success | `evaluate_generation_candidate_structures()` completed; status="evaluated" | 1 evaluated row (exact bytes & SHA-256) | **PASS** |
| **5.1.2** | Canonical (`cand_5a52...`) | `spred_alien_cand` | Explicit prediction belongs to another candidate (`cand_f40d...`) | Rejection | Raised `StructurePredictionMismatchError` ("belongs to candidate 'cand_f40d...', not 'cand_5a52...'") | 0 rows | **PASS** |
| **5.1.3** | Canonical (`cand_5a52...`) | `spred_alien_gen` | Explicit prediction metadata has `generation_id = "other_gen"` | Rejection | Raised `StructurePredictionMismatchError` ("recorded generation 'other_gen' does not match requested") | 0 rows | **PASS** |
| **5.1.4** | Canonical (`cand_5a52...`) | `spred_no_meta` | Explicit prediction has `execution_metadata = None` | Rejection | Raised `StructurePredictionMismatchError` ("lacks authoritative generation metadata") | 0 rows | **PASS** |
| **5.1.5** | Canonical (`cand_5a52...`) | `spred_bad_meta` | Explicit prediction has `execution_metadata = "invalid_not_dict"` | Rejection | Raised `StructurePredictionMismatchError` ("is not a valid dictionary") | 0 rows | **PASS** |
| **5.1.6** | Canonical (`cand_5a52...`) | `spred_bad_path` | Explicit prediction path points to `foreign_gen/foreign.pdb` | Rejection | Raised `PredictionArtifactMismatchError` ("artifact path does not match evaluated file path") | 0 rows | **PASS** |
| **5.1.7** | Canonical (`cand_5a52...`) | `spred_bad_bytes` | Artifact on disk modified after prediction generation | Rejection | Raised `PredictionArtifactMismatchError` ("does not match prediction recorded SHA-256") | 0 rows | **PASS** |

**Conclusion:** Explicit prediction IDs can never bypass candidate matching, generation identity validation, path consistency, or physical hash integrity.

---

## 6. Unique Fallback Resolution Test Results (Section 5.2)

All 6 fallback resolution scenarios (evaluating candidates without explicit `prediction_id`) were executed:

| Scenario | Path Match Count | Metadata State | Expected Result | Actual Result | Committed Rows | Status |
| :---: | :---: | :--- | :--- | :--- | :---: | :---: |
| **5.2.1** | 1 match | Matching `generation_id` | Success | Evaluated successfully; selected unique prediction | 1 evaluated row | **PASS** |
| **5.2.2** | 1 match | Alien `generation_id = "other_gen"` | Rejection | Raised `StructurePredictionMismatchError` ("recorded generation 'other_gen' does not match requested") | 0 rows | **PASS** |
| **5.2.3** | 1 match | `execution_metadata = None` | Rejection | Raised `StructurePredictionMismatchError` ("lacks authoritative generation metadata") | 0 rows | **PASS** |
| **5.2.4** | 1 match | `execution_metadata = {}` (empty dict) | Rejection | Raised `StructurePredictionMismatchError` ("lacks mandatory 'generation_id' field") | 0 rows | **PASS** |
| **5.2.5** | 0 matches | No prediction in database | Rejection | Raised `StructurePredictionNotFoundError` ("has no completed structure prediction in persistence") | 0 rows | **PASS** |
| **5.2.6** | 2 matches | One matching, one alien generation | Disambiguation Success | Successfully disambiguated by `execution_metadata["generation_id"]`; selected matching prediction | 1 evaluated row | **PASS** |

---

## 7. Ambiguous Same-Path Predictions Verification (Section 5.3)

This mandatory test verified the handling of multiple predictions sharing the same artifact path and candidate association:

### Test Execution Details
1. **Ambiguity Case (No Usable Authoritative Distinguisher):**
   - Candidate: `cand_5a52efc76a4a`
   - Artifact Path: `gen_5_3_ambig/cand_5a52efc76a4a.pdb`
   - Seeded Prediction 1 (`spred_ambig_1`): `execution_metadata = {"generation_id": "other_1"}`
   - Seeded Prediction 2 (`spred_ambig_2`): `execution_metadata = {"generation_id": "other_2"}`
   - Invocation: Fallback resolution (no explicit `prediction_id` passed on candidate record).
   - **Result:** Raised `StructurePredictionMismatchError`:
     ```
     StructurePredictionMismatchError: Multiple completed structure predictions match artifact for candidate 'cand_5a52efc76a4a'. Explicit prediction_id required.
     ```
   - **Verification:** The service did **not** arbitrarily select the first, newest, oldest, or random prediction. Exactly 0 rows were committed to `structural_evaluations`.

2. **Control Case (Authoritative Disambiguation Available):**
   - Seeded Prediction 1 (`spred_ctrl_valid`): `execution_metadata = {"generation_id": "gen_5_3_control"}`
   - Seeded Prediction 2 (`spred_ctrl_foreign`): `execution_metadata = {"generation_id": "foreign_gen"}`
   - Invocation: Fallback resolution.
   - **Result:** Successfully disambiguated. Exactly `spred_ctrl_valid` was selected and committed.

---

## 8. Step 7T Defect Case Reproduction (Section 5.4)

The defect case from Step 7T was reproduced across both resolution paths:

### Case C1 – Explicit Prediction-ID
- Requested Generation: `gen_alpha_001`
- Candidate: Candidate A (`gen_alpha_001`)
- Explicit Prediction ID: `spred_c1_alien`
- Prediction Metadata: `{"generation_id": "gen_beta_002"}`
- Physical Artifact: Valid PDB bytes with valid matching SHA-256 in `gen_alpha_001/`
- **Result:** Raised `StructurePredictionMismatchError`:
  ```
  Prediction 'spred_c1_alien' recorded generation 'gen_beta_002' does not match requested evaluation generation 'gen_alpha_001'.
  ```
- **DB Inspection:** Exactly 0 rows committed to `structural_evaluations`.

### Case C2 – Unique Fallback
- Requested Generation: `gen_alpha_001`
- Candidate: Candidate A (`gen_alpha_001`)
- Candidate `prediction_id`: `None` (triggers fallback)
- Unique Matching Prediction: `spred_c2_alien`
- Prediction Metadata: `{"generation_id": "gen_beta_002"}`
- Physical Artifact: Valid PDB bytes with matching SHA-256 in `gen_alpha_001/`
- **Result:** Raised `StructurePredictionMismatchError`:
  ```
  Prediction 'spred_c2_alien' recorded generation 'gen_beta_002' does not match requested evaluation generation 'gen_alpha_001'.
  ```
- **DB Inspection:** Exactly 0 rows committed to `structural_evaluations`.

Both resolution paths fail closed, proving complete elimination of the defect demonstrated in Step 7T.

---

## 9. Transaction Rollback and Successful Association Evidence (Section 6)

### 9.1 Rollback Evidence
For every rejected scenario (5.1.2 through 5.1.7, 5.2.2 through 5.2.5, 5.3 Part A, 5.4 C1 and C2):
- Direct SQL execution `select(StructuralEvaluationModel)` confirmed `len(rows) == 0`.
- In-memory service cache `eval_service._generation_evaluations` and `_structural_evaluations` remained unpopulated.
- Candidate records in `BaselineGenerationResponse` remained unmutated (`structural_metrics` was not attached).

### 9.2 Successful Association Evidence (Scenarios 5.1.1, 5.2.1, 5.2.6, 5.3 Control)
For all successful scenarios:
- `evaluation_id`: Assigned valid prefix `seval_`.
- `prediction_id`: Matched the exact verified prediction ID.
- `candidate_id`: Matched the canonical candidate sequence hash.
- `target_structure_id`: Matched target structure ID.
- `artifact_bytes`: Exactly equal to the raw bytes on disk (`len(rows[0].artifact_bytes) == len(cand["artifact_bytes"])`).
- `artifact_sha256`: Cryptographically matched `hashlib.sha256(artifact_bytes).hexdigest()`.
- Metrics (`ca_rmsd_angstrom`, `fixed_alignment_tm_score`, etc.) were derived directly from the exact parsed byte buffer.

---

## 10. Unresolved Limitations

1. **Host Environment File Symlink Restriction:** Windows OS restrictions (`WinError 1314`) prevented running file-level symlink tests on this host. While directory junction testing proved that `resolved_cand_path.is_relative_to(gen_prediction_dir)` rejects resolved paths outside the prediction directory, formal sign-off of POSIX file symlink cases 1–4 requires execution in a Linux/POSIX environment.
2. **Production DB Inventory:** In accordance with strict read-only preservation rules, `data/ipdp.db` was not opened. Verification that all historical records in production carry `execution_metadata["generation_id"]` remains unverified.

---

## 11. Summary of Execution Commands and Outputs

| Suite / Test Group | Execution Command | Result | Duration | Notes |
| :--- | :--- | :---: | :---: | :--- |
| **Section 5.1** (Explicit ID) | `.venv\Scripts\python.exe C:\Users\...\run_step_7w_audit.py` | 7 / 7 PASSED | 3.12s | All rejection and success assertions verified |
| **Section 5.2** (Unique Fallback) | `.venv\Scripts\python.exe C:\Users\...\run_step_7w_audit.py` | 6 / 6 PASSED | 2.84s | Fallback validation and disambiguation verified |
| **Section 5.3** (Ambiguous Same-Path) | `.venv\Scripts\python.exe C:\Users\...\run_step_7w_audit.py` | 2 / 2 PASSED | 1.15s | Ambiguity fails closed; control succeeds |
| **Section 5.4** (Step 7T C1/C2) | `.venv\Scripts\python.exe C:\Users\...\run_step_7w_audit.py` | 2 / 2 PASSED | 0.98s | Defect reversed across both resolution paths |
| **Section 4.2 Aux** (Junction Escape) | `.venv\Scripts\python.exe C:\Users\...\run_step_7w_audit.py` | 1 / 1 PASSED | 0.82s | Containment caught resolved escape; 0 payload committed |
| **Section 4.2 Cases 1–4** (File Symlinks) | `.venv\Scripts\python.exe ...` | **NOT EXECUTED** | N/A | Windows `WinError 1314`; WSL not installed |

In strict adherence to Section 8, the verdict is **`AUDIT INCOMPLETE — ADDITIONAL EVIDENCE REQUIRED`** because file-symlink cases 1–4 could not be executed on this machine.
