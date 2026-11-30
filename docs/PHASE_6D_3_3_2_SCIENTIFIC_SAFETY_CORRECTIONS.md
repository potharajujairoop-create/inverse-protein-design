# Phase 6D.3.3.2: External Import Scientific Safety Corrections Report

## 1. Executive Summary & Audit Context

Phase 6D.3.3.2 implements targeted corrections for the scientific and engineering defects identified during the Phase 6D.3.3.1 audit of the `ExternalStructureImportAdapter`.

All corrective actions strictly preserve existing functionality, maintain backward compatibility, and uphold the project's scientific guardrails:
1. **Rigorously Corrected Sequence Alignment Classification**: Corrected alignment scoring parameters and classification logic so that only true terminal unmodeled coverage qualifies as partial coverage. Internal deletions and internal insertions are strictly flagged as structural sequence mismatches, and co-optimal alignment ambiguity is detected and guarded.
2. **Backward-Compatible Result Provenance**: Augmented `StructurePredictionResult` with explicit fields for observed sequence, structure-file SHA256 digest, selected chain, detailed concordance classification, partial coverage diagnostics, and residue mapping provenance.
3. **Rigorous Sidecar PAE Validation**: Implemented `validate_pae_matrix_file()` supporting JSON and NPY formats, validating format, numeric types, finiteness, non-negativity, square shape ($L \times L$), and sequence length correspondence.
4. **Distinct Confidence Provenance**: Enforced distinct operational handling for `adapter_verified`, `user_declared`, and `unverified` confidence tiers.
5. **Mock Contamination Enforcement at Comparator Boundary**: Updated `StructuralComparator.compare()` to reject synthetic mock targets and candidates by default using `MockContaminationError`, requiring an explicit test-only opt-in (`allow_mock=True`).

**Scope & Safety Confirmation**:
- Phase 6D.3.4 has not been started.
- RaSP remains permanently excluded.
- Zero Git commits or pushes performed.

---

## 2. Git State Verification

| Property | Value | Status |
|---|---|---|
| Active Branch | `feature/esmif1-adapter` | **VERIFIED** |
| Current HEAD Commit | `552906c79677f0c5f7134175285358289919dc95` | **VERIFIED** |
| Staged Changes | 0 files (`git diff --cached --stat` empty) | **VERIFIED** |
| Working Tree Status | Clean audit/implementation workspace; all pre-existing files preserved | **VERIFIED** |

---

## 3. Sequence Alignment Classification Corrections

### 3.1 Defect Analysis in Prior Alignment Scoring
In Phase 6D.3.3, `PairwiseAligner` utilized default scores (`match_score=1.0`, `mismatch_score=0.0`) with `open_gap_score=-10.0` and free end gaps (`end_insertion_score=0.0`, `end_deletion_score=0.0`). Because opening an internal gap incurred a massive penalty of $-10.0$, the aligner mathematically preferred opening a terminal gap (cost 0.0) and creating an amino acid mismatch (cost 0.0). Consequently:
- Internal deletions were pushed to the termini and misclassified as terminal unmodeled gaps or substitutions.
- Gap columns were excluded from mismatch counting (`if c_aa != "-" and s_aa != "-"`), causing internal deletions to evaluate as `is_partial = True`.

### 3.2 Corrected Alignment Scoring & Boundary Analysis
The aligner was recalibrated with mathematically coherent parameters:
```python
self._aligner = PairwiseAligner()
self._aligner.mode = "global"
self._aligner.match_score = 2.0
self._aligner.mismatch_score = -2.5
self._aligner.open_gap_score = -2.0
self._aligner.extend_gap_score = -0.5
self._aligner.end_insertion_score = 0.0
self._aligner.end_deletion_score = 0.0
```
Under this formulation:
- End gaps remain free ($0.0$), correctly permitting unmodeled flexible termini.
- An internal gap ($open=-2.0$) is preferred over an invalid substitution ($-2.5$), ensuring true indels are placed internally rather than shifted into artificial mismatches.

### 3.3 Strict 6-Way Concordance Classification
The structure sequence span is bounded by `min_s_col` and `max_s_col`:
- **Missing N-terminal Coverage**: Candidate residues before `min_s_col`.
- **Missing C-terminal Coverage**: Candidate residues after `max_s_col`.
- **Internal Deletion**: Gap in structure (`s == '-'`) within `[min_s_col, max_s_col]` where candidate has a residue.
- **Internal Insertion**: Residue in structure (`s != '-'`) within candidate span `[min_c_col, max_c_col]` where candidate has a gap.
- **Extra Flanking Residues**: Residues in structure outside candidate span (purification tags, linkers).
- **Substitutions**: Aligned columns where both residues are present but `c_aa != s_aa`.

#### Classification Rules:
- `is_exact`: True only when `matches == len(cand)`, `len(struct) == len(cand)`, and zero indels/flanks/substitutions exist.
- `is_partial`: True **strictly** when zero internal indels, zero extra flanks, and zero substitutions exist, with `missing_n_term > 0 or missing_c_term > 0`.
- `is_mismatch`: True if any substitutions, internal deletions, internal insertions, or extra flanks exist.
- **Enforcement**: Internal indels and extra flanking residues unconditionally raise `SequenceStructureMismatchError`.

### 3.4 Co-Optimal Alignment & Ambiguous Residue Mapping Guard
- All co-optimal alignments matching the primary score (`math.isclose`) are sampled.
- Residue mappings (`cand_idx -> struct_idx`) are compared across all co-optimal variants.
- If conflicting mappings exist, `is_alignment_unique` is set to `False`, and `ExternalStructureImportAdapter.predict()` raises `AlignmentAmbiguityError`, prohibiting arbitrary alignment selection.

---

## 4. Prediction Result Provenance Enhancements

In [`structure_prediction/models.py`](file:///d:/IPDP-2/structure_prediction/models.py), `StructurePredictionResult` was augmented with optional, backward-compatible provenance fields:

```python
class StructurePredictionResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    # Pre-existing fields preserved...
    prediction_id: str
    candidate_id: str
    input_sequence: str
    sequence_sha256: str
    predictor_name: str
    predictor_version: str
    checkpoint_version: Optional[str]
    prediction_timestamp: datetime
    prediction_status: PredictionStatus
    output_structure_path: Optional[Path]
    output_structure_format: Optional[StructureFormat]
    confidence_metadata: ConfidenceMetadata
    warnings: List[str]
    errors: List[str]
    is_mock: bool

    # New backward-compatible provenance fields (default=None):
    observed_sequence: Optional[str] = Field(default=None, description="Observed sequence extracted from structure")
    structure_file_sha256: Optional[str] = Field(default=None, description="Cryptographic SHA-256 hash of structure file")
    selected_chain: Optional[str] = Field(default=None, description="Chain ID selected for structure")
    concordance_classification: Optional[Dict[str, Any]] = Field(default=None, description="Detailed alignment concordance classification")
    partial_coverage_info: Optional[Dict[str, Any]] = Field(default=None, description="Terminal unmodeled coverage details")
    residue_mapping_provenance: Optional[Dict[str, Any]] = Field(default=None, description="Residue index mapping between candidate and structure")
```

### Guarantees:
- `extra="forbid"` is preserved; Pydantic validation rigor is maintained.
- All pre-existing test fixtures and callers remain fully compatible.
- Consumers obtain direct access to observed sequence and structure SHA-256 without re-parsing files.

---

## 5. Sidecar PAE Matrix Validation

Implemented in `validate_pae_matrix_file(pae_path, expected_lengths)`:

### 5.1 Validation Criteria
1. **File Existence & Format**: Verifies existence and checks `.json` or `.npy` extension. Non-existent files raise `StructureFileNotFoundError`; unsupported extensions or 0-byte files raise `PAEValidationError`.
2. **JSON Structure Support**:
   - AlphaFold2 / ColabFold dictionary: `{"predicted_aligned_error": [...]}` or `{"pae": [...]}`
   - Array of dicts: `[{"predicted_aligned_error": [...]}]`
   - Raw 2D nested list: `[[0.0, 1.2], [1.1, 0.0]]`
3. **NPY Array Support**: Direct binary array loading with `allow_pickle=False`.
4. **Numeric Integrity**: Checks that all elements are convertible to float and finite (`not np.all(np.isfinite(arr))` raises `PAEValidationError`).
5. **Non-Negativity**: Asserts all values are $\ge 0.0$ Å.
6. **Square Matrix Shape**: Asserts $N_{\text{rows}} == N_{\text{cols}}$. Non-square shapes raise `PAEValidationError`.
7. **Dimension Correspondence**: Asserts $N_{\text{rows}}$ matches candidate sequence length or structure residue count.
8. **Asymmetry Preservation**: Matrix symmetry is **not** enforced, preserving the fundamental asymmetric definition of AlphaFold Predicted Aligned Error ($PAE(x, y) \ne PAE(y, x)$).

---

## 6. Confidence Provenance Preservation

`ExternalStructureImportAdapter` maintains strict operational boundaries across confidence tiers:
- **`unverified`**: Default tier. Arbitrary crystallographic B-factors are never extracted as pLDDT (`confidence_available=False`, `mean_plddt=None`, `plddt_values=None`).
- **`user_declared`**: B-factors in $[0.0, 100.0]$ are extracted, but the provenance is permanently tagged as `"user_declared"` with an explicit audit warning logged in `confidence_warnings`.
- **`adapter_verified`**: B-factors are accepted with verified provenance tag.
- **Safety Guarantee**: User declarations are never promoted to `adapter_verified`.

---

## 7. Mock Contamination Enforcement at Comparator Boundary

In [`structure_evaluation/comparison.py`](file:///d:/IPDP-2/structure_evaluation/comparison.py), `StructuralComparator.compare()` now includes an active mock quarantine guard:

```python
def compare(
    self,
    target_record: StructureRecord,
    candidate_record: StructureRecord,
    allow_mock: bool = False,
) -> StructuralComparisonResult:
    # 0. Scientific Mock Quarantine Guard
    if not allow_mock and (target_record.metadata.is_mock or candidate_record.metadata.is_mock):
        culprits = []
        if target_record.metadata.is_mock:
            culprits.append(f"target structure '{target_record.metadata.structure_id}'")
        if candidate_record.metadata.is_mock:
            culprits.append(f"candidate structure '{candidate_record.metadata.structure_id}'")
        raise MockContaminationError(
            f"Scientific structural comparison rejected due to mock quarantine: {', '.join(culprits)} "
            "is flagged as a synthetic test double (mock). Isolated synthetic comparisons require explicit 'allow_mock=True'."
        )
```

### Safety Properties:
- Synthetic mock doubles cannot be compared against targets in production pipelines.
- Unit tests requiring isolated mock comparisons must explicitly pass `allow_mock=True`.
- `MockContaminationError` inherits from both `StructureEvaluationError` and `StructurePredictionError`.
- RMSD, Kabsch superposition, and TM-score mathematical formulas remain untouched.

---

## 8. Dedicated Test Suite Results

A dedicated test suite was implemented in [`tests/structure_prediction/test_safety_corrections.py`](file:///d:/IPDP-2/tests/structure_prediction/test_safety_corrections.py) containing 29 focused tests:

| Test Category | Test Name | Result |
|---|---|---|
| **Alignment** | `test_alignment_exact_match` | **PASSED** |
| **Alignment** | `test_alignment_missing_n_terminal_coverage` | **PASSED** |
| **Alignment** | `test_alignment_missing_c_terminal_coverage` | **PASSED** |
| **Alignment** | `test_alignment_internal_deletion_rejected` | **PASSED** |
| **Alignment** | `test_alignment_internal_insertion_rejected` | **PASSED** |
| **Alignment** | `test_alignment_substitution_rejected` | **PASSED** |
| **Alignment** | `test_alignment_repeated_motifs_handling` | **PASSED** |
| **Alignment** | `test_alignment_cooptimal_ambiguity_raises` | **PASSED** |
| **Alignment** | `test_alignment_multiple_chains_requires_explicit_id` | **PASSED** |
| **PAE Validation** | `test_pae_valid_json` | **PASSED** |
| **PAE Validation** | `test_pae_valid_npy` | **PASSED** |
| **PAE Validation** | `test_pae_corrupt_file` | **PASSED** |
| **PAE Validation** | `test_pae_invalid_format` | **PASSED** |
| **PAE Validation** | `test_pae_non_numeric_matrix` | **PASSED** |
| **PAE Validation** | `test_pae_nan_and_infinity_rejected` | **PASSED** |
| **PAE Validation** | `test_pae_negative_values_rejected` | **PASSED** |
| **PAE Validation** | `test_pae_non_square_rejected` | **PASSED** |
| **PAE Validation** | `test_pae_dimension_mismatch_rejected` | **PASSED** |
| **PAE Validation** | `test_pae_missing_file_raises_structure_file_not_found` | **PASSED** |
| **Confidence** | `test_confidence_unverified_provenance_rejects_b_factors` | **PASSED** |
| **Confidence** | `test_confidence_user_declared_provenance_preserved` | **PASSED** |
| **Confidence** | `test_confidence_adapter_verified_provenance_preserved` | **PASSED** |
| **Confidence** | `test_confidence_plddt_range_validation` | **PASSED** |
| **Mock Safety** | `test_mock_comparison_rejected_by_default` | **PASSED** |
| **Mock Safety** | `test_mock_target_rejected` | **PASSED** |
| **Mock Safety** | `test_mock_isolated_test_opt_in_allows_comparison` | **PASSED** |
| **Mock Safety** | `test_genuine_structures_remain_comparable` | **PASSED** |
| **Mock Safety** | `test_mock_provenance_survives_external_import` | **PASSED** |
| **Provenance** | `test_result_provenance_preservation` | **PASSED** |

---

## 9. Full Repository Regression Results

Command executed:
```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

### Summary:
- **Exit Code**: `0` (Successful)
- **Total Tests**: `608 passed`
- **Failures**: `0 failed`
- **Skipped**: `0`
- **Warnings**: `710 warnings`
- **Execution Time**: `85.95s`

### Sub-Suite Breakdown:
- `tests/structure_prediction/`: **63 passed, 0 failed** (100% green).
- `tests/structure_evaluation/`: **60 passed, 0 failed** (100% green).
- Pre-existing stochastic DGIF test (`test_solubility_strict_vs_corrected_demonstrably_distinct`): **Passed**.

---

## 10. Constraints & Boundaries Preserved

- **Phase 6D.3.4** (`StructurePredictionManager`), local neural networks (AlphaFold2, ESMFold, OmegaFold), remote prediction APIs, and candidate ranking remain unstarted.
- **RaSP** remains permanently excluded from the IPDP-2 repository.
- **Git Tree**: Clean and uncommitted; all modified and untracked files preserved.
