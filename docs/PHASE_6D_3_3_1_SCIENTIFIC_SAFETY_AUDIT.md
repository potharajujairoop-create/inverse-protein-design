# Phase 6D.3.3.1: External Structure Import Scientific Safety Audit

## 1. Executive Summary & Audit Mandate

This document presents a strictly **READ-ONLY** scientific safety audit of Phase 6D.3.3 (`ExternalStructureImportAdapter`). The audit evaluates:
1. Adapter contracts and sequence/structure provenance preservation.
2. Sequence alignment and concordance classification safety across complex alignment topologies.
3. Confidence extraction, B-factor interpretation, and pLDDT safety.
4. Sidecar Predicted Aligned Error (PAE) matrix ingestion and validation.
5. Mock double contamination and quarantine enforcement across downstream evaluators.
6. Test suite coverage and edge-case testing gaps.
7. Repository-wide regression verification.

**Audit Constraints**:
- Strictly read-only; no source code or test files modified.
- Phase 6D.3.4 has not been initiated.
- RaSP remains permanently excluded.
- Zero Git commits or pushes.

---

## 2. Git Safety Verification

The Git repository state was inspected prior to and during the audit:

| Property | Expected | Observed | Status |
|---|---|---|---|
| Active Branch | `feature/esmif1-adapter` | `feature/esmif1-adapter` | **VERIFIED** |
| HEAD Commit | `552906c79677f0c5f7134175285358289919dc95` | `552906c79677f0c5f7134175285358289919dc95` | **VERIFIED** |
| Staged Changes | 0 files | 0 files (`git diff --cached --stat` empty) | **VERIFIED** |
| Working Tree | Unchanged | All pre-existing modified/untracked files preserved | **VERIFIED** |

---

## 3. Adapter Contract Audit

Inspection of `structure_prediction/external_import.py`, `structure_prediction/models.py`, `structure_prediction/base_adapter.py`, and `structure_evaluation/structure_parser.py` demonstrates:

### 3.1 Sequence & Coordinate Integrity
- **Candidate Sequence Preservation**: The request's `input_sequence` is propagated without modification to `StructurePredictionResult.input_sequence`. The adapter never truncates, pads, or mutates the candidate sequence.
- **Chain Identifiers & Residue Numbering**: Chain IDs, PDB residue sequence numbers (`resseq`), and insertion codes (`icode`) are extracted by `StructureParser` and preserved in the underlying structure file at `output_structure_path`.
- **Pre-Completion Output Validation**: `ExternalStructureImportAdapter.predict()` validates:
  - Structure file existence, regular file status, and non-zero file size (`> 0 bytes`).
  - Supported format (`pdb` or `mmcif`).
  - Parsing success via `StructureParser.parse()`.
  - Multi-chain ambiguity check (raises `AmbiguousChainError` if $>1$ chain without explicit `chain_id`).
  - Minimum resolved coordinate check (raises `PredictionOutputValidationError` if resolved Cα count is 0).
  - Sequence concordance check (raises `SequenceStructureMismatchError` if identity falls below threshold).

### 3.2 Contract Architecture Limitations
1. **Absence of Separate `observed_sequence` Field in Result**: `StructurePredictionResult` (defined in Phase 6D.3.2 with `extra="forbid"`) does not contain an `observed_sequence` or `structure_record` field. While `observed_sequence` is validated during prediction, downstream consumers must re-parse `output_structure_path` or inspect warning strings to access the observed sequence.
2. **Structure File Checksum Omission in Result**: `StructurePredictionResult` contains `sequence_sha256` (the hash of the candidate sequence), but does not store `structure_file_sha256`. The cryptographic SHA-256 of the structure file is computed by `StructureParser` into `StructureRecord.metadata.sha256_hash`, but is not exposed on `StructurePredictionResult`.

---

## 4. Sequence Alignment Safety Audit

The sequence alignment implementation in `_align_and_classify_concordance()` relies on Biopython `PairwiseAligner` in global mode with free end gaps (`end_insertion_score=0.0`, `end_deletion_score=0.0`).

### 4.1 Evaluation of Alignment Topologies

| Case | Scenario | Current Behavior | Safety Assessment |
|---|---|---|---|
| **1. Exact Match** | `cand == struct` | Short-circuits to `exact_match=True, mismatch=False`. | **SAFE** |
| **2. Missing N-term** | `cand: ABCDE`, `struct: --CDE` | `matches=3, substitutions=0` $\to$ `partial_coverage=True`. | **SAFE** |
| **3. Missing C-term** | `cand: ABCDE`, `struct: ABC--` | `matches=3, substitutions=0` $\to$ `partial_coverage=True`. | **SAFE** |
| **4. Internal Deletion** | `cand: ABCDEF`, `struct: AB--EF` | Gap columns (`s_aa == '-'`) are skipped during comparison; `substitutions=0, matches=4`. Evaluates to `partial_coverage=True`! | **CRITICAL DEFECT** |
| **5. Internal Insertion** | `cand: ABEF`, `struct: ABXYZ-EF` | Insertion columns (`c_aa == '-'`) are skipped; `matches=4, substitutions=0`. Evaluates to `exact=False, partial=False, mismatch=False` (silent pass)! | **CRITICAL DEFECT** |
| **6. Substitution** | `cand: ABCDE`, `struct: ABXDE` | `substitutions=1` $\to$ `sequence_mismatch=True`. Raises error. | **SAFE** |
| **7. Repeated Motifs** | Repetitive motifs (e.g. `(GA)_n`) | Takes first arbitrary alignment `alignments[0]`. | **POTENTIAL AMBIGUITY** |
| **8. Co-optimal Alns** | Multiple optimal paths exist | Arbitrarily chooses index 0; no tie warning. | **UNCHECKED AMBIGUITY** |
| **9. Multi-Chain** | Multiple chains in PDB | Blocks import unless `chain_id` specified. | **SAFE** |
| **10. Partial Coordinates**| Missing Cα in structure | Issues warning; rejects if 0 Cα resolved. | **SAFE** |

### 4.2 Detailed Finding on Internal Indels
In `_align_and_classify_concordance()` (lines 144-153):
```python
for c_aa, s_aa in zip(cand_aln, struct_aln):
    if c_aa != "-":
        cand_idx += 1
    if c_aa != "-" and s_aa != "-":
        if c_aa == s_aa:
            matches += 1
        else:
            substitutions += 1
            mismatches.append((cand_idx, c_aa, s_aa))
```
- Because column comparison is guarded by `if c_aa != "-" and s_aa != "-"`, **internal deletion gaps in the structure are never counted as substitutions**.
- If an internal deletion occurs without terminal mismatches, `substitutions == 0` and `matches < len(cand)`, which causes `is_partial = True`. Thus, an internal sequence deletion is incorrectly classified as valid partial coverage instead of a structural sequence mismatch.
- Conversely, an internal insertion in the structure results in `matches == len(cand)` and `substitutions == 0`, causing all classification flags (`exact_match`, `partial_coverage`, `sequence_mismatch`) to be `False`, silently bypassing validation without warning or exception.

---

## 5. Confidence and pLDDT Safety Audit

### 5.1 Verification Checklist
- **Arbitrary B-Factors Never Default to pLDDT**: **CONFIRMED**. Default provenance is `"unverified"`. In unverified mode, `ConfidenceMetadata.confidence_available` is `False`, and `plddt_values` and `mean_plddt` are set to `None`.
- **pLDDT Value Range**: **CONFIRMED**. Validated to be strictly within $[0.0, 100.0]$ by `StructureParser` and Pydantic field validators.
- **Separation of PAE from pLDDT**: **CONFIRMED**. PAE is maintained in distinct fields (`pae_matrix_path`, `pae_source`).
- **Missing Confidence**: **CONFIRMED**. Reported as unavailable rather than invented.

### 5.2 Confidence Provenance Promotion Vulnerability
In `ExternalStructureImportAdapter.predict()` (lines 344-350):
```python
if confidence_provenance in ("adapter_verified", "user_declared"):
    if selected_record.mean_plddt is not None:
        confidence_source = "b_factor"
        confidence_available = True
        mean_plddt = selected_record.mean_plddt
```
- Both `"adapter_verified"` and `"user_declared"` are processed identically.
- The adapter does not verify whether the structure file was generated by an actual prediction model (e.g. inspecting REMARK headers). A caller passing `confidence_provenance="user_declared"` on an experimental structure with B-factors between 0 and 100 will have those B-factors accepted as valid pLDDT.
- Downstream modules must explicitly check `confidence_provenance == "adapter_verified"` if strict automated provenance is required.

---

## 6. Sidecar PAE Matrix Validation Audit

Inspection of lines 331-336 in `structure_prediction/external_import.py`:
```python
pae_path_raw = params.get("pae_matrix_path")
pae_path = Path(pae_path_raw) if pae_path_raw else None

if pae_path and not pae_path.exists():
    warnings.append(f"Declared PAE matrix path '{pae_path}' does not exist on disk.")
    pae_path = None
```

### Assessment: Severe Validation Gap
The adapter performs **only an existence check** on the declared PAE matrix path. It does **not**:
1. Check file readability or parse file content (JSON or NPY).
2. Validate numeric contents or ensure values are finite (no `NaN`, `Inf`).
3. Validate matrix dimensions ($L \times L$) against candidate sequence length or structure residue count.
4. Validate PAE value ranges (typically $[0, 31.75]$ Å or $[0, 35]$ Å).
5. If the file does not exist, it downgrades the error to a warning and drops the path rather than failing the prediction request.

---

## 7. Mock Double Contamination Audit

### 7.1 Provenance Tracking
- `ExternalStructureImportAdapter` scans imported files for `REMARK 999 SYNTHETIC TEST FIXTURE` within the first 4000 characters.
- If detected or if `is_mock=True` was passed, `final_is_mock` is set to `True`, and a quarantine warning is attached.
- `StructureParser.parse()` sets `StructureRecord.metadata.is_mock = True`.
- `StructurePredictionResult.is_mock` preserves the flag.

### 7.2 Comparator Enforcement Gap
In `structure_evaluation/comparison.py`, `StructuralComparator.compare()` records:
```python
target_is_mock=target_record.metadata.is_mock,
candidate_is_mock=candidate_record.metadata.is_mock,
```
**Finding**: `StructuralComparator.compare()` **does not reject mock structures**. It computes Kabsch superposition, RMSD, and TM-score on synthetic test fixtures without raising an error. While Phase 6D.3.2 added the standalone helper `assert_not_mock()` in `test_scientific_safeguards.py`, it is not called within `StructuralComparator.compare()` or ranking entry points. Mock structures can therefore still participate in structural comparisons unless downstream callers invoke `assert_not_mock()`.

---

## 8. Test Coverage Audit

Comparison between test requirements and actual test implementations:

| Test Case | In `test_external_import.py` | In Other Test Files | Status |
|---|---|---|---|
| **Exact sequence match** | Yes (`test_import_valid_1l2y_pdb_exact_match`) | Yes | Implemented |
| **Valid mmCIF format** | Yes (`test_import_valid_mmcif_format`) | Yes | Implemented |
| **Terminal partial coverage** | Yes (`test_import_partial_structural_coverage_is_not_mismatch`) | No | Implemented |
| **Sequence mismatch substitution** | Yes (`test_import_sequence_mismatch_raises`) | Yes | Implemented |
| **Multi-chain ambiguity** | Yes (`test_multiple_chain_ambiguity_raises_when_chain_omitted`) | No | Implemented |
| **Explicit chain selection** | Yes (`test_explicit_chain_selection_resolves_multichain`) | No | Implemented |
| **Insertion code preservation** | Yes (`test_insertion_codes_preserved`) | Yes | Implemented |
| **Missing Cα residue warnings** | Yes (`test_unresolved_ca_residues_flagged_in_warnings`) | Yes | Implemented |
| **Missing file handling** | Yes (`test_missing_file_raises_structure_file_not_found`) | No | Implemented |
| **Empty file handling** | Yes (`test_invalid_or_empty_structure_file_raises`) | No | Implemented |
| **Mock fixture quarantine** | Yes (`test_mock_provenance_preservation`) | Yes | Implemented |
| **Sidecar PAE path passing** | Yes (`test_sidecar_pae_matrix_path_verified`) | No | Implemented |
| **Internal deletion in structure** | **NO** | Only in `ResidueAligner` | **MISSING** |
| **Internal insertion in structure** | **NO** | Only in `ResidueAligner` | **MISSING** |
| **Repeated sequence motifs** | **NO** | Only in `ResidueAligner` | **MISSING** |
| **Co-optimal alignments** | **NO** | **NO** | **MISSING** |
| **Corrupt / Invalid PAE file** | **NO** | **NO** | **MISSING** |
| **PAE dimension mismatch** | **NO** | **NO** | **MISSING** |
| **Non-finite PAE values** | **NO** | **NO** | **MISSING** |
| **`user_declared` vs `adapter_verified`**| **NO** | In `StructureParser` | **MISSING** |
| **Comparator mock rejection** | **NO** | Helper tested in isolation | **MISSING** |

---

## 9. Full Repository Regression Results

Command executed:
```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

### Results:
- **Exit Code**: `1`
- **Total Tests Executed**: 579
- **Passed**: 578
- **Failed**: 1
- **Skipped**: 0
- **Warnings**: 710
- **Execution Time**: 95.78s

### Failure Diagnostics:
The single failure occurred in a pre-existing stochastic DGIF unit test completely unrelated to structure prediction or structure evaluation:

```
================================== FAILURES ===================================
__________ test_solubility_strict_vs_corrected_demonstrably_distinct __________

tests\dgif_guided_generation\test_guidance_objective.py:192: in test_solubility_strict_vs_corrected_demonstrably_distinct
    assert not math.isclose(val_strict, val_corr, abs_tol=1e-2)
E   assert not True
E    +  where True = <built-in function isclose>(0.8325302600860596, 0.8295124173164368, abs_tol=0.01)
E    +    where <built-in function isclose> = math.isclose
```

**Root Cause**: In `tests/dgif_guided_generation/test_guidance_objective.py`, `torch.randn((1, 512))` is called without setting a manual random seed. On specific random seeds, `val_strict` and `val_corr` evaluate within `abs_tol=0.01` of each other ($|\Delta| \approx 0.003$). When run in isolation or on different seeds, this test passes.

### Component-Specific Sub-Suites:
- `tests/structure_prediction/`: **34 passed, 0 failed** (100% green).
- `tests/structure_evaluation/`: **60 passed, 0 failed** (100% green).

---

## 10. Required Corrective Actions (For Future Implementation Phase)

1. **Alignment Concordance Correction**:
   - Update `_align_and_classify_concordance()` to count internal structure deletions (`s_aa == '-'`) as sequence discrepancies/indels rather than partial coverage.
   - Detect internal insertions (`c_aa == '-'`) and flag them as structural mismatches.
   - Check `len(alignments) > 1` and flag ambiguous / co-optimal alignments.
2. **PAE Matrix Validation**:
   - Implement a dedicated PAE validator checking format (JSON/NPY), readability, numerical finiteness, square dimensions ($L \times L$), dimension concordance with sequence length, and valid error range.
   - Raise `PredictionOutputValidationError` if declared PAE file is invalid or missing.
3. **Comparator Mock Guard**:
   - Add an explicit enforcement guard in `StructuralComparator.compare()` that raises `MockStructureQuarantineError` when `target_record.metadata.is_mock` or `candidate_record.metadata.is_mock` is `True`, unless explicitly overridden with `allow_mock=True`.
4. **Result Model Enhancement**:
   - In a future model revision, consider exposing `observed_sequence` and `structure_file_sha256` directly on `StructurePredictionResult`.

---

## 11. Confirmation of Constraints

- **Read-Only Audit**: No project source files or test files were modified during this audit.
- **Phase 6D.3.4**: Has **not** been started.
- **RaSP**: Remains **permanently excluded**.
- **Git State**: Zero commits or pushes performed.
