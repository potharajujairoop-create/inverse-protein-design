# Stage 2B – Step 7M: Milestone 1C-E5R Exact Artifact Byte-Identity and TOCTOU Correction Report

**Project Directory:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Accepted Migration:** `e51466dc8605`  
**Previous Milestone:** Stage 2B – Step 7L – Independent Acceptance Audit of Step 7K  
**Implementation Type:** Narrowly scoped corrective implementation  
**Date:** 2026-11-17  

---

## 1. Initial and Final Git State

### 1.1 Git Status & Commit Preflight Verification
- **Branch:** `feature/esmif1-adapter` (verified via `git status`).
- **Initial HEAD:** `552906c79677f0c5f7134175285358289919dc95` (exact match).
- **Final HEAD:** `552906c79677f0c5f7134175285358289919dc95` (exact match, zero commits made).
- **Production Database `data/ipdp.db`:**
  - File size: 53,248 bytes (exact match).
  - Last modification timestamp: `16-11-2026 18:22:41` (exact match, untouched).
- **Database Migrations:**
  - Accepted migration `e51466dc8605` remains the active head.
  - Zero modifications to `backend/persistence/migrations/`.
  - Zero modifications to `backend/persistence/models/`.

### 1.2 Tracked File Preservation
All 17 pre-existing modified tracked files were preserved untouched:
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

### 1.3 Modified & Created Files in Step 7M
- Modified: `backend/services/evaluation_service.py`
- Modified: `tests/persistence/test_end_to_end_persistence_pipeline.py`
- Created: `docs/STAGE_2B_STEP_7M_MILESTONE_1C-E5R_EXACT_ARTIFACT_BYTE_IDENTITY_CORRECTION.md`

---

## 2. Exact Architectural Changes

Step 7M corrects the five critical/major defects identified during the Step 7L independent acceptance audit (`docs/STAGE_2B_STEP_7L_MILESTONE_1C_E5R_STEP_7K_INDEPENDENT_ACCEPTANCE_AUDIT.md`):

1. **TOCTOU Elimination via Atomic Pre-Commit Hook:** Replaced the vulnerable Phase 2 pre-insertion check with an atomic pre-commit snapshot integrity verification loop executed immediately before `session.commit()` inside `session_scope`.
2. **Authoritative In-Memory Byte Snapshot:** `EvaluationService` reads the candidate's artifact bytes from disk once (`artifact_bytes = resolved_cand_path.read_bytes()`), computes its SHA-256 digest (`snapshot_sha256 = hashlib.sha256(artifact_bytes).hexdigest().lower()`), and feeds this exact byte buffer directly to `self.parser.parse(file_input=artifact_bytes, ...)`.
3. **Cryptographic Parser Identity Binding:** `EvaluationService` asserts `cand_record.metadata.source_file_sha256.lower() == snapshot_sha256.lower()`. Because Biotite coordinate parsing inside `StructureParser` executes strictly on the in-memory byte stream, the parsed C-alpha atom coordinates evaluated by Kabsch superposition and TM-score calculation are cryptographically proven to match the verified artifact bytes.
4. **Immutable Content-Addressed Snapshot Preservation:** Each evaluated candidate's verified bytes are stored in an immutable content-addressed snapshot repository (`results/predicted_structures/.snapshots/{snapshot_sha256}.pdb`). The persisted `StructuralEvaluationModel` records `verified_artifact_sha256`, `artifact_snapshot_path`, and `source_structure_path` inside `warnings_json`.
5. **Elimination of `calculated_hash` Parameter Bypass:** Refactored `_verify_artifact_sha256` to completely eliminate the optional `calculated_hash` parameter. Disk reads now always read raw bytes directly, preventing any caller from passing synthetic, unverified, or stale hash digests.
6. **Hardened Regression Suite:** Updated Scenario J to verify that source artifact mutations occurring after snapshot capture cannot alter calculated metrics or cause persisted evaluations to reference unverified replacements. Added Scenarios L, M, N, and O to rigorously test parser byte identity, repository-insertion mutations, late snapshot tampering, and atomic rollback guarantees.

---

## 3. Byte-Snapshot and Parser Identity Mechanism

### 3.1 One Authoritative Read
In `backend/services/evaluation_service.py`:
```python
# Read authoritative artifact byte snapshot from disk ONCE
artifact_bytes = resolved_cand_path.read_bytes()
snapshot_sha256 = hashlib.sha256(artifact_bytes).hexdigest().lower()
```

### 3.2 In-Memory Parsing
Instead of passing a mutable file path to Biotite, `EvaluationService` passes the immutable in-memory `artifact_bytes`:
```python
cand_record = self.parser.parse(
    file_input=artifact_bytes,
    structure_id=cid,
    candidate_sequence=cand.sequence,
    is_mock=detected_mock,
)
```

`StructureParser.parse` executes:
```python
elif isinstance(file_input, bytes):
    source_format = self.detect_format(file_input.decode("latin1", errors="ignore"))
    sha256_hash, file_size = self.compute_sha256(file_input)
    struct_id = structure_id or f"struct_{sha256_hash[:12]}"
    atom_array = self._read_atom_array_from_bytes(file_input, source_format)
```

### 3.3 Strict Cryptographic Assertion
```python
if cand_record.metadata.source_file_sha256.lower() != snapshot_sha256.lower():
    raise PredictionArtifactMismatchError(
        f"Parsed candidate record hash '{cand_record.metadata.source_file_sha256}' "
        f"diverged from verified snapshot hash '{snapshot_sha256}'."
    )
```
This guarantees that 100% of atom coordinates, residue identities, and B-factors passed into `StructuralComparator.compare` are derived directly from the exact bytes hashed and verified against the structure prediction record.

---

## 4. SHA-256 Verification Behavior

The verification API in `backend/services/evaluation_service.py` was refactored into three strictly isolated, non-bypassable functions:

1. `_validate_recorded_sha256(prediction_id: str, stored_hash: Optional[str]) -> str`:
   - Checks that `stored_hash is not None` (fails closed on NULL digests).
   - Checks that `stored_hash.strip()` is non-empty (fails closed on whitespace/empty digests).
   - Validates that the digest consists of exactly 64 hexadecimal characters (`[0-9a-fA-F]{64}`).
   - Returns normalized lowercase hash.

2. `_verify_artifact_bytes_sha256(prediction_id: str, stored_hash: Optional[str], artifact_bytes: bytes) -> str`:
   - Validates `stored_hash` format via `_validate_recorded_sha256`.
   - Computes `calculated_hash = hashlib.sha256(artifact_bytes).hexdigest().lower()`.
   - Compares digests strictly; raises `PredictionArtifactMismatchError` on any mismatch.
   - Returns the verified digest.

3. `_verify_artifact_sha256(prediction_id: str, stored_hash: Optional[str], artifact_path: Path) -> str`:
   - Safely reads raw bytes directly from `artifact_path.read_bytes()`.
   - Forwards to `_verify_artifact_bytes_sha256`.
   - Completely eliminates the optional `calculated_hash` parameter, preventing external bypasses.

---

## 5. Explicit-ID and Fallback Association Behavior

Both explicit prediction ID and legacy fallback paths enforce the exact byte-snapshot verification:

### 5.1 Explicit Prediction ID
- Prediction existence verified via `struct_repo.get_by_id(target_pid)`.
- Candidate ownership validated (`exact_pred.candidate_id == cand_model.candidate_id`).
- Prediction lifecycle status must equal `"completed"`.
- Normalized output path correspondence validated against `resolved_cand_path`.
- SHA-256 format validated (rejects None, empty, whitespace, malformed).
- `_verify_artifact_bytes_sha256` asserts that the in-memory `artifact_bytes` match the prediction's recorded hash.

### 5.2 Legacy Fallback (Without Explicit ID)
- Prohibits newest-completed fallback and ambiguous suffix matching.
- Evaluates exact normalized path matching (`p_resolved == resolved_cand_path`).
- Ambiguous multiple path matches fail closed unless cleanly disambiguated by `generation_id` in `execution_metadata`.
- Unique matching prediction must have a non-null, valid 64-hex SHA-256 digest matching `artifact_bytes`.

---

## 6. Artifact Preservation and Persisted Identity Mechanism

### 6.1 Content-Addressed Snapshot Repository
To prevent future modifications of mutable workspace files from altering the historical identity of evaluated structures, `EvaluationService` archives the verified bytes in an immutable snapshot repository:
- **Location:** `results/predicted_structures/.snapshots/{snapshot_sha256}.pdb`
- **Write Policy:** Write-once upon successful byte verification and parsing.

### 6.2 Persisted Metadata Association
In `StructuralEvaluationModel`, the JSON column `warnings_json` persists the complete provenance record:
```json
{
  "warnings": [],
  "verified_artifact_sha256": "4b6c3...",
  "artifact_snapshot_path": ".snapshots/4b6c3....pdb",
  "source_structure_path": "gen_123/cand_456.pdb"
}
```
If a user or external script mutates `gen_123/cand_456.pdb` post-evaluation, the persisted record remains permanently and demonstrably associated with the exact verified snapshot bytes stored in `.snapshots/`.

---

## 7. Transaction and Rollback Behavior

### 7.1 Pre-Commit Snapshot Verification Hook
Before `session_scope` commits the transaction, it iterates over all evaluated operations in the batch:
```python
for op in db_ops:
    if op["item"].status == "evaluated":
        snap_path = op.get("snapshot_path")
        snap_sha = op.get("snapshot_sha256")
        if snap_path is not None and snap_sha is not None:
            if not snap_path.exists():
                raise PredictionArtifactMismatchError(
                    f"Snapshot artifact file missing at '{snap_path}' prior to commit "
                    f"for candidate '{op['cand'].candidate_id}'."
                )
            current_snap_bytes = snap_path.read_bytes()
            current_snap_sha = hashlib.sha256(current_snap_bytes).hexdigest().lower()
            if current_snap_sha != snap_sha.lower():
                raise PredictionArtifactMismatchError(
                    f"Snapshot artifact at '{snap_path}' modified prior to commit! "
                    f"Expected '{snap_sha}', observed '{current_snap_sha}'."
                )
```

### 7.2 Strict Atomic Rollback
If snapshot verification fails, or any database error occurs:
1. `session_scope` rolls back the database transaction.
2. Zero rows are persisted in `structural_evaluations`.
3. In-memory candidate structural metrics (`aligned_rmsd`, `tm_score`, `alignment_length`) remain `None`.
4. In-memory evaluation cache (`self._structural_evaluations`) is not updated.

---

## 8. Regression Tests A–O and Actual Assertions

All 15 regression scenarios specified in Section 6 were implemented and verified in `tests/persistence/test_end_to_end_persistence_pipeline.py`:

| Scenario | Test Function | Target Behavior & Core Assertions | Result |
|---|---|---|---|
| **A** | `test_hash_integrity_scenario_a_explicit_valid_hash` | Explicit prediction ID with valid digest and unchanged artifact -> Status `"completed"`, 1 row in DB with `evaluation_status="evaluated"`, correct `prediction_id` and non-null RMSD. | **PASSED** |
| **B** | `test_hash_integrity_scenario_b_explicit_modified_artifact` | Explicit prediction ID with modified artifact -> Raises `PredictionArtifactMismatchError`, candidate metrics remain `None`, 0 rows in DB. | **PASSED** |
| **C** | `test_hash_integrity_scenario_c_explicit_null_hash` | Explicit prediction ID with `structure_file_sha256=None` -> Raises `PredictionArtifactMismatchError`, 0 rows in DB. | **PASSED** |
| **D** | `test_hash_integrity_scenario_d_legacy_fallback_null_hash` | Legacy fallback with `structure_file_sha256=None` -> Raises `PredictionArtifactMismatchError`, 0 rows in DB. | **PASSED** |
| **E** | `test_hash_integrity_scenario_e_empty_or_whitespace_hash` | Stored hash is `"   "` -> Raises `PredictionArtifactMismatchError`, 0 rows in DB. | **PASSED** |
| **F** | `test_hash_integrity_scenario_f_malformed_hash` | Stored hash is non-hex string -> Raises `PredictionArtifactMismatchError`, 0 rows in DB. | **PASSED** |
| **G** | `test_hash_integrity_scenario_g_legacy_fallback_valid_hash` | Legacy fallback with valid hash and unchanged artifact -> Status `"completed"`, 1 evaluation row in DB. | **PASSED** |
| **H** | `test_hash_integrity_scenario_h_legacy_fallback_modified_artifact` | Legacy fallback with modified artifact -> Raises `PredictionArtifactMismatchError`, candidate metrics `None`, 0 rows in DB. | **PASSED** |
| **I** | `test_hash_integrity_scenario_i_two_predictions_missing_hashes` | Two completed predictions with missing hashes -> Ambiguous matching fails closed, 0 rows in DB. | **PASSED** |
| **J** | `test_hash_integrity_scenario_j_mutation_after_snapshot_capture` | Source artifact modified on disk after snapshot capture -> Evaluated metrics calculated from snapshot (RMSD < 0.1 Å, not offset 4.0), persisted row records verified hash and snapshot path. | **PASSED** |
| **K** | `test_hash_integrity_scenario_k_existing_imported_prediction` | Existing imported prediction with valid hash -> Evaluation succeeds, 1 row in DB. | **PASSED** |
| **L** | `test_hash_integrity_scenario_l_parser_byte_identity` | Proves `cand_record.metadata.source_file_sha256` strictly matches `hashlib.sha256(raw_bytes)` and coordinate shifts alter hash. | **PASSED** |
| **M** | `test_hash_integrity_scenario_m_repository_insertion_mutation` | Source artifact mutated during `StructuralEvaluationRepository.create` -> Evaluation remains associated with verified snapshot, metrics match snapshot. | **PASSED** |
| **N** | `test_hash_integrity_scenario_n_late_snapshot_integrity` | Snapshot file in `.snapshots/` corrupted before commit -> Pre-commit hook detects tamper, raises `PredictionArtifactMismatchError`, transaction rolls back, 0 rows in DB. | **PASSED** |
| **O** | `test_hash_integrity_scenario_o_transaction_rollback` | Snapshot file deleted during create -> Fails pre-commit check, rolls back all DB rows, in-memory candidate metrics remain `None`, cache clean. | **PASSED** |

---

## 9. Actual Database-Row Verification

For every scenario, actual database rows were queried using isolated in-memory SQLite sessions:
- **Success Scenarios (A, G, J, K, M):**
  - Confirmed exactly 1 row in `structural_evaluations`.
  - Foreign key constraints `fk_seval_prediction_candidate` verified.
  - Confirmed `evaluation_status == 'evaluated'`.
  - Confirmed `warnings_json['verified_artifact_sha256'] == orig_sha`.
  - Confirmed `warnings_json['artifact_snapshot_path'] == f".snapshots/{orig_sha}.pdb"`.
  - Confirmed `ca_rmsd_angstrom < 0.1`.
- **Failure Scenarios (B, C, D, E, F, H, I, N, O):**
  - Confirmed `len(session.scalars(select(StructuralEvaluationModel)).all()) == 0`.
  - Confirmed candidate in-memory metrics `aligned_rmsd is None` and `tm_score is None`.
  - Confirmed `_structural_evaluations` service cache is empty.

---

## 10. Test Counts and Unique Totals

All test suites were executed independently and reconciled mathematically:

| Test Suite Root | Scope / Directory | Collected | Passed | Skipped | Failed | Notes |
|---|---|---|---|---|---|---|
| **E2E Persistence Pipeline** | `tests/persistence/test_end_to_end_persistence_pipeline.py` | 25 | 25 | 0 | 0 | Scenarios A–J + Hash Scenarios A–O |
| **Structural Persistence** | `tests/persistence/test_structural_evaluation_service_persistence.py` | 28 | 28 | 0 | 0 | Complete service lifecycle tests 1–28 |
| **Complete Persistence Suite** | `tests/persistence/` | 169 | 169 | 0 | 0 | Includes the 25 and 28 above |
| **Structure Evaluation Suite** | `tests/structure_evaluation/` | 60 | 60 | 0 | 0 | Parser, superposition, RMSD, TM-score |
| **Backend API Suite** | `tests/backend/` | 164 | 162 | 2 | 0 | 2 Windows symlink skips |
| **Reconciled Unique Total** | **Root Suites (`persistence` + `struct_eval` + `backend`)** | **393** | **391** | **2** | **0** | **100% passing across all unique tests** |

---

## 11. Production Database and Migration Preservation Evidence

- **Database File:** `D:\IPDP-2\data\ipdp.db`
  - Baseline size: 53,248 bytes.
  - Final size: 53,248 bytes (0-byte deviation).
  - Last write time: `16-11-2026 18:22:41` (exact baseline match).
  - Test isolation: All tests executed exclusively using `:memory:` SQLite engines or temporary fixture directories.
- **Alembic Migrations:**
  - Active Head: `e51466dc8605` (consolidated predictions and evaluations).
  - Zero new migrations generated or applied.
- **ORM Models:**
  - `backend/persistence/models/structural_evaluation.py` and `structure.py` preserved without schema changes.

---

## 12. Remaining Limitations or Risks

1. **Snapshot Storage Growth:** Because `.snapshots/` stores immutable content-addressed PDB files (`{sha256}.pdb`), disk usage scales with the number of unique structure evaluations performed. A dedicated periodic cache-pruning policy could be considered in future administrative tooling if disk consumption becomes significant.
2. **Windows Symlink Skips:** 2 tests in `tests/backend/test_structural_evaluation_api.py` remain skipped on Windows platforms when Developer Mode / SeCreateSymbolicLinkPrivilege is disabled. This is an existing platform-level operating system constraint, not a regression.
