# Stage 2B – Step 6: Candidate Structural Evaluation Integration

## 1. Overview and Architecture

Stage 2B Step 6 completes the scientific integration of structural evaluation into the IPDP-2 backend. Every generation candidate possessing a verified, imported 3D structure prediction (e.g. from the Google Colab ESMFold batch export/import pipeline) can now be rigorously evaluated against the preprocessed target backbone.

The implementation strictly reuses the existing scientific comparison engine in `structure_evaluation/` without modifying core algorithms, inventing surrogate approximations, or fabricating metrics.

```
                           +---------------------------+
                           | Target Structure (Disk)   |
                           +-------------+-------------+
                                         |
                                         v
+--------------------------+    +-----------------------+
| Candidate PDB Prediction | -> | StructureParser       | -> StructureRecord (Target & Candidate)
+--------------------------+    +-----------+-----------+
                                            |
                                            v
                                +-----------------------+
                                | ResidueAligner        | (Needleman-Wunsch + BLOSUM62)
                                +-----------+-----------+
                                            |
                                            v
                                +-----------------------+
                                | KabschSuperposition   | (SVD with reflection correction)
                                +-----------+-----------+
                                            |
                                            v
                                +-----------------------+
                                | RMSD & TM-Score Engine|
                                +-----------+-----------+
                                            |
                                            v
                                +-----------------------------------+
                                | EvaluationService & FastAPI Router|
                                +-----------------------------------+
```

---

## 2. API Endpoints

### 2.1. Batch Generation Structural Evaluation

- **Method:** `POST`
- **Path:** `/api/evaluation/structural/generation/{generation_id}`
- **Query Parameters:** `allow_mock: bool = False` (Hardened in Step 6B: Public API calls unconditionally enforce `allow_mock=False`. Caller attempts to supply `allow_mock=true` are quarantined and ignored with an audit log to prevent scientific data contamination. Internal Python service callers can still explicitly pass `allow_mock=True` for test harnesses.)
- **Description:** Evaluates all eligible candidate predictions in a generation against the target structure. Skips unpredicted candidates and isolates per-candidate failures without crashing the batch.

#### Example Request:
```http
POST /api/evaluation/structural/generation/gen_a84f10bc9312 HTTP/1.1
Host: localhost:8000
Content-Type: application/json
```

#### Example Response (200 OK):
```json
{
  "generation_id": "gen_a84f10bc9312",
  "target_structure_id": "struct_1l2y_target",
  "selected_chain": "A",
  "status": "completed",
  "total_candidates": 2,
  "evaluated_candidates": 2,
  "skipped_candidates": 0,
  "failed_candidates": 0,
  "items": [
    {
      "candidate_id": "cand_native_001",
      "status": "evaluated",
      "aligned_rmsd": 0.3541,
      "tm_score": 0.9812,
      "tm_score_type": "fixed_alignment_tm_score",
      "d0_angstrom": 0.5,
      "alignment_length": 20,
      "sequence_identity": 1.0,
      "target_structure_id": "struct_1l2y_target",
      "target_chain_id": "A",
      "candidate_chain_id": "A",
      "mean_plddt": 92.5,
      "is_mock": false,
      "error_message": null,
      "skip_reason": null,
      "comparison_warnings": [
        "fixed_alignment_tm_score evaluates the Zhang-Skolnick formula on fixed sequence-aligned residue pairs after Kabsch superposition. It is not equivalent to standard iterative TM-align."
      ],
      "evaluated_at": "2026-11-12T15:20:00Z"
    }
  ],
  "timestamp": "2026-11-12T15:20:01Z"
}
```

---

### 2.2. Single Candidate Evaluation Retrieval

- **Method:** `GET`
- **Path:** `/api/evaluation/structural/candidate/{candidate_id}`
- **Description:** Retrieves the cached structural evaluation results for an individual candidate. Does not rerun structural comparison.

#### Example Request:
```http
GET /api/evaluation/structural/candidate/cand_native_001 HTTP/1.1
Host: localhost:8000
```

#### Example Response (200 OK):
```json
{
  "candidate_id": "cand_native_001",
  "status": "evaluated",
  "aligned_rmsd": 0.3541,
  "tm_score": 0.9812,
  "tm_score_type": "fixed_alignment_tm_score",
  "d0_angstrom": 0.5,
  "alignment_length": 20,
  "sequence_identity": 1.0,
  "target_structure_id": "struct_1l2y_target",
  "target_chain_id": "A",
  "candidate_chain_id": "A",
  "mean_plddt": 92.5,
  "is_mock": false,
  "error_message": null,
  "skip_reason": null,
  "comparison_warnings": [
    "fixed_alignment_tm_score evaluates the Zhang-Skolnick formula on fixed sequence-aligned residue pairs after Kabsch superposition. It is not equivalent to standard iterative TM-align."
  ],
  "evaluated_at": "2026-11-12T15:20:00Z"
}
```

#### Error Response (404 Not Found):
```json
{
  "detail": "Structural evaluation for candidate 'unknown_cand' not found."
}
```

---

## 3. Metric Definitions & Scientific Rigor

| Metric | Symbol / Field | Method / Formulation | Range | Interpretation |
| :--- | :--- | :--- | :--- | :--- |
| **Aligned C-alpha RMSD** | `aligned_rmsd` | $\sqrt{\frac{1}{N} \sum_{i=1}^N d_i^2}$ after Kabsch superposition | $[0, \infty)$ Å | Measures local spatial divergence of superposed C-alpha atoms. |
| **Fixed-Alignment TM-Score** | `tm_score` | $\frac{1}{L_{\text{target}}} \sum_{i=1}^N \frac{1}{1 + (d_i / d_0)^2}$ | $[0.0, 1.0]$ | Global topological fold similarity normalized by target length. |
| **TM Scale Factor** | `d0_angstrom` | $\max(0.5, 1.24 (L_{\text{target}} - 15)^{1/3} - 1.8)$ | $(0, \infty)$ Å | Length-dependent scaling factor (Zhang-Skolnick). |
| **Alignment Length** | `alignment_length` | Count of mutually resolved C-alpha pairs | $[0, L_{\text{target}}]$ | Number of evaluated coordinate pairs. |
| **Sequence Identity** | `sequence_identity` | Identical aligned columns / $L_{\text{target}}$ | $[0.0, 1.0]$ | Primary sequence concordance between candidate and target. |
| **Confidence pLDDT** | `mean_plddt` | Preserved from ESMFold prediction import | $[0.0, 100.0]$ | Global average per-residue prediction confidence. |

### Essential Scientific Safeguards:
1. **Residue Alignment:** Established via Needleman-Wunsch global sequence alignment using `BLOSUM62` and affine penalties (`open=-10.0`, `extend=-0.5`). Preserves PDB residue numbers, insertion codes, and chain IDs.
2. **Kabsch Superposition:** Computed via Singular Value Decomposition (SVD) with reflection correction ($det(R) = +1$). Operates on array copies without modifying memory coordinates or writing files.
3. **No Zero Substitution:** Missing residues or unplaced C-alpha atoms are detected and excluded from the superposed coordinate set; they are never treated as $(0, 0, 0)$ coordinates.
4. **No Metric Fabrication:** If fewer than 3 coordinate pairs are mutually resolved, superposition is geometrically degenerate; `aligned_rmsd` and `tm_score` are returned as `None`, never fabricated as `0.0`.
5. **Methodological Transparency:** TM-score is explicitly designated as `fixed_alignment_tm_score` with documentation warnings clarifying that it is not standard iterative TM-align.

---

## 4. Canonical Prediction Path Convention & Two-Level Path Containment

### 4.1. Canonical Prediction Path Convention (Step 6D)
- **Canonical Prediction Root:** Configured via `predicted_structures_dir` (defaults to `results/predicted_structures`).
- **Canonical Stored Path:** Candidate records store paths strictly relative to the prediction root in the form:
  `{generation_id}/{candidate_id}.pdb`
- **Resolution Boundary:** The evaluation service resolves candidate paths against the configured prediction root (`canonical_pred_root / cand_path`), not `Path.cwd()`, and never by duplicate-prepending directory segments.
- **Legacy Compatibility:** Stored legacy prefixes matching `results/predicted_structures/` are explicitly and safely stripped to resolve against `canonical_pred_root`. Bare filenames lacking a generation directory component are rejected.

### 4.2. Generation-Directory Containment (Level A)
1. **Validation of `generation_id`:** Must be a safe, single path component free of directory traversal (`..`), path separators (`/`, `\`), drive letters (`:`), or dot tokens (`.`, `..`). Violations immediately raise `400 Bad Request`.
2. **Prediction Root Descendant Check:** The resolved generation directory must be a strict descendant of `canonical_pred_root.resolve()` and cannot equal the prediction root itself.
3. **Directory Symlink Rejection:** Symlinks resolving outside the canonical prediction root are strictly rejected with `400 Bad Request`.

### 4.3. Candidate-File Containment (Level B)
- **Descent Enforcement:** Candidate PDB files must reside strictly inside the validated generation directory (`is_relative_to(gen_prediction_dir)`).
- **Attack Prevention:** Parent directory traversal (`..`), absolute path escapes, cross-generation path injection, and symlinks pointing outside the generation directory are blocked and failed per candidate.
- **File Validity:** Directory paths and non-regular files are rejected before inspection.
- **Order of Operations:** Containment is checked strictly before reading file contents.

---

## 5. Failure and Skip Behaviors

The evaluation pipeline handles edge cases without aborting the batch:

- **Skipped Candidates (`status="skipped"`):** Candidates where `structure_prediction_status != "completed"` or `predicted_structure_path` is null.
- **Path Containment Violation (`status="failed"`):** The candidate predicted structure path attempts to escape the designated generation prediction directory (`results/predicted_structures/{generation_id}/`) via parent directory traversal (`..`), absolute paths, cross-generation references, or symlink escapes.
- **Directory / Non-Regular File Failure (`status="failed"`):** The candidate path references a directory or non-regular file.
- **Missing File Failure (`status="failed"`):** The declared PDB path does not exist on disk inside the canonical directory.
- **Empty / Corrupt PDB Failure (`status="failed"`):** File has 0 bytes or lacks parseable C-alpha ATOM records.
- **Mismatched Sequence Failure (`status="failed"`):** The sequence extracted from the predicted PDB does not match the candidate's sequence.
- **Quarantine Rejection (`status="failed"`):** Structures containing synthetic test double markers (`REMARK 999 SYNTHETIC TEST FIXTURE`) are rejected unless `allow_mock=True` is explicitly specified at the service level (disabled for public API calls).
- **Degenerate Geometry Failure (`status="failed"`):** Fewer than 3 mutually resolved C-alpha pairs.

---

## 6. Candidate Metadata Preservation

The evaluation service strictly preserves:
- `candidate_id` and `sequence`.
- `generation_provenance` (all model generation records and sampling parameters).
- `model_scores` (native scores from ProteinSolver, ProteinMPNN, ESM-IF1).
- `predicted_structure_path` and `mean_plddt` from prediction import.
- Structural metrics are written to `candidate.structural_metrics` and the dedicated evaluation store without overwriting any upstream provenance.

---

## 7. Verification and Regression Testing

### 1. Focused Structural Evaluation Tests (31 passed, 2 skipped in 3.61s):
```powershell
d:\IPDP-2\.venv\Scripts\python.exe -m pytest tests/backend/test_structural_evaluation_api.py -v
```

### 2. All Backend API Tests (131 passed, 2 skipped in 9.61s):
```powershell
d:\IPDP-2\.venv\Scripts\python.exe -m pytest tests/backend/ -v
```

### 3. Existing Structure Evaluation Tests (60 passed in 0.76s):
```powershell
d:\IPDP-2\.venv\Scripts\python.exe -m pytest tests/structure_evaluation/ -v
```

### 4. Full Repository Test Suite (890 passed, 2 skipped):
```powershell
d:\IPDP-2\.venv\Scripts\python.exe -m pytest tests/
```

---

## 8. Scope Boundaries (Out of Scope for Step 6)

The following areas remain strictly outside Step 6:
- Property prediction models (thermostability, solubility).
- DGIF guided generation integration into the web UI.
- Multi-objective Pareto optimization and ranking.
- Frontend UI development.
