# Phase 6D.3.3.3: Scientific Safety Correction Verification Audit

## 1. Executive Summary & Audit Mandate

This document presents the strictly **READ-ONLY** scientific safety verification audit of Phase 6D.3.3.2. The audit examines the concrete implementation of:
1. Mock structure rejection enforcement at the scientific comparison boundary.
2. Confidence provenance classification, caller assertions, and pLDDT safety.
3. Sidecar Predicted Aligned Error (PAE) matrix ingestion, dimension checks, and residue indexing assumptions.
4. Pairwise sequence alignment recalibration, gap penalty mathematics, and co-optimal alignment ambiguity handling.
5. Verification of actual test suite implementations against stated claims.
6. Repository-wide regression status.

**Mandate Constraints**:
- Strictly read-only; no source code or test files modified.
- Phase 6D.3.4 has not been started.
- RaSP remains permanently excluded.
- Zero Git commits or pushes.

---

## 2. Git State Verification

| Property | Expected | Observed | Status |
|---|---|---|---|
| Active Branch | `feature/esmif1-adapter` | `feature/esmif1-adapter` | **VERIFIED** |
| Current HEAD Commit | `552906c79677f0c5f7134175285358289919dc95` | `552906c79677f0c5f7134175285358289919dc95` | **VERIFIED** |
| Staged Changes | 0 files | 0 files (`git diff --cached --stat` empty) | **VERIFIED** |
| Working Tree | Unchanged | All pre-existing modified/untracked files preserved | **VERIFIED** |

---

## 3. Mock Rejection Enforcement Audit

### 3.1 Enforcement Mechanism in `StructuralComparator`
In [`structure_evaluation/comparison.py`](file:///d:/IPDP-2/structure_evaluation/comparison.py#L60-L72):
```python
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
- **Default State**: `allow_mock: bool = False` is enforced by default on `StructuralComparator.compare()`.
- **Exception Raised**: `MockContaminationError` (subclass of both `StructureEvaluationError` and `StructurePredictionError`).
- **Target & Candidate**: If either or both structures have `metadata.is_mock == True`, the comparison halts immediately before sequence alignment, coordinate filtering, Kabsch superposition, RMSD, or TM-score computation.

### 3.2 Provenance Survival
- `MockStructurePredictor` sets `is_mock=True` on `StructurePredictionResult` and writes `REMARK 999 SYNTHETIC TEST FIXTURE` into the PDB header.
- `ExternalStructureImportAdapter` scans imported files for `REMARK 999` and propagates `is_mock=True` into both the returned `StructurePredictionResult` and the parsed `StructureRecord.metadata.is_mock`.
- `StructuralComparisonResult` retains `target_is_mock` and `candidate_is_mock`.

### 3.3 Evading Detection Vulnerability: `StructureParser` Direct Call Gap
**Finding**: If a synthetic PDB file containing `REMARK 999 SYNTHETIC TEST FIXTURE` is parsed directly via `StructureParser().parse(pdb_file)` without passing `is_mock=True`:
- `StructureParser.parse()` defaults to `is_mock: bool = False` (line 143 of `structure_evaluation/structure_parser.py`).
- Unlike `ExternalStructureImportAdapter`, `StructureParser` does **not** inspect PDB headers for `REMARK 999`.
- Consequently, `StructureRecord.metadata.is_mock` remains `False`, allowing a mock file parsed directly by `StructureParser` to bypass `StructuralComparator.compare()` without triggering `MockContaminationError`.
- **Recommendation**: In a future refactoring, `StructureParser.parse()` should directly inspect PDB headers for `REMARK 999 SYNTHETIC TEST FIXTURE` and force `is_mock=True`.

### 3.4 Protection of `allow_mock` Parameter
- Currently, there are no production callers of `StructuralComparator.compare()` (candidate evaluation in Phase 6B evaluated sequences and S4PRED secondary structure, while structural ranking in Phase 6D.4 is not yet implemented).
- `allow_mock` is a standard function parameter. While it defaults to `False`, there is no framework-level safeguard (such as checking an environment variable or requiring a test-only context) preventing a future production caller from passing `allow_mock=True`.

---

## 4. Confidence Provenance Audit

Inspection of confidence extraction in [`structure_prediction/external_import.py`](file:///d:/IPDP-2/structure_prediction/external_import.py#L697-L732):

### 4.1 Provenance Assignment & Caller Assertion
- **Caller-Supplied Provenance**: In `ExternalStructureImportAdapter.import_structure()`, `confidence_provenance` is an argument supplied by the caller (default: `"unverified"`).
- **Distinction Between Tiers**:
  - `"unverified"`: B-factors are strictly omitted (`confidence_available=False`, `mean_plddt=None`, `plddt_values=None`).
  - `"user_declared"`: B-factors in $[0.0, 100.0]$ are extracted, but the metadata is explicitly tagged as `"user_declared"`, and a permanent warning is added: `"Confidence extracted based strictly on unverified user declaration of B-factor pLDDT."` It is never promoted to `"adapter_verified"`.
  - `"adapter_verified"`: B-factors in $[0.0, 100.0]$ are extracted and tagged as `"adapter_verified"`.
- **Verification Limitation**: The adapter does **not** cryptographically or algorithmically verify that an imported PDB actually came from AlphaFold or ESMFold. If a caller supplies an experimental X-ray structure with B-factors between 0 and 100 and passes `confidence_provenance="adapter_verified"`, the adapter will accept and record it as verified.
- **Mock Confidence**: `MockStructurePredictor` explicitly sets `confidence_provenance="unverified"` and attaches an unremovable quarantine warning.

---

## 5. PAE Residue Indexing Audit

Inspection of `validate_pae_matrix_file()` in [`structure_prediction/external_import.py`](file:///d:/IPDP-2/structure_prediction/external_import.py#L38-L150):

### 5.1 Validation Coverage
- **Formats**: Successfully parses JSON (AlphaFold DB / ColabFold dictionary formats, nested lists) and NPY binary files.
- **Integrity**: Enforces non-zero file size, finite elements (strictly rejects `NaN`, `+Inf`, `-Inf`), non-negative error values ($\ge 0.0$ Å), and square matrix shape ($N_{\text{rows}} == N_{\text{cols}}$).
- **Asymmetry**: Correctly allows asymmetric matrices ($PAE(x, y) \ne PAE(y, x)$), adhering to the biological definition of AlphaFold predicted aligned error.

### 5.2 Residue Indexing Limitation
In `ExternalStructureImportAdapter.predict()` (line 688):
```python
validate_pae_matrix_file(
    pae_path=pae_file,
    expected_lengths=[len(request.input_sequence), selected_record.sequence_length],
)
```
**Finding**: Dimension matching alone ($L \in \{L_{\text{candidate}}, L_{\text{structure}}\}$) does **not** verify residue correspondence:
1. **Terminal Truncation**: If candidate length is 100, but structure covers residues 21–100 ($L=80$), a $80 \times 80$ matrix is accepted. However, row 0 in that matrix corresponds to structure residue 21, not candidate residue 0.
2. **Missing Cα Atoms**: If a structure has 100 residues but residue 50 lacks Cα coordinates, the sequence length is still 100, and a $100 \times 100$ matrix is accepted, but residue 50 cannot be evaluated structurally.
3. **Insertion Codes**: Structures containing insertion codes (e.g. `100A`, `100B`) have sequence length equal to residue count, but PDB `resseq` numbers do not match matrix indices $0 \dots L-1$.
4. **Summary**: The PAE matrix is stored as an unindexed $L \times L$ array. Downstream structural analysis must not assume that matrix index $i$ corresponds 1:1 to candidate residue index $i$ without consulting `concordance["residue_mapping"]`.

---

## 6. Alignment Scientific Validation Audit

Inspection of `_align_and_classify_concordance()` in [`structure_prediction/external_import.py`](file:///d:/IPDP-2/structure_prediction/external_import.py#L225-L450):

### 6.1 Scientific Justification of Alignment Parameters
The aligner was recalibrated to:
- `mode = "global"`
- `match_score = 2.0`
- `mismatch_score = -2.5`
- `open_gap_score = -2.0`
- `extend_gap_score = -0.5`
- `end_insertion_score = 0.0`
- `end_deletion_score = 0.0`

**Scientific Rationale**:
- **Free End Gaps**: Protein structures deposited experimentally or predicted by deep learning frequently truncate flexible, disordered N- or C-termini. Free end gaps allow these unmodeled termini to be recognized without penalizing sequence identity.
- **Internal Gap vs. Substitution Balance**: With gap open penalty $-2.0$ and mismatch penalty $-2.5$, an internal indel costs less than misaligning non-homologous residues. In Phase 6D.3.3, with gap open $-10.0$ and mismatch $0.0$, the aligner mathematically preferred opening a free end gap and accepting multiple substitutions, effectively disguising internal deletions as point mutations. The recalibrated scoring correctly places internal gaps.

### 6.2 Concordance Classification Verification
- **Exact Match**: `matches == len(cand)`, zero indels, zero substitutions, zero flanks.
- **Partial Coverage**: Strictly verified when `missing_n_term > 0` or `missing_c_term > 0`, with `internal_deletions == 0`, `internal_insertions == 0`, `extra_flanks == 0`, and `substitutions == 0`.
- **Internal Indels**: Strictly categorized as mismatches; unconditionally raise `SequenceStructureMismatchError`.
- **Co-Optimal Enumeration Limit**: `itertools.islice(alignments_iter, 101)` samples up to 101 alignments. For highly repetitive sequences with $>101$ co-optimal alignments, the search caps at 101 to prevent memory exhaustion. If conflicting residue mappings exist among the sampled alignments, `AlignmentAmbiguityError` is raised.

---

## 7. Test Evidence Audit

Comparison between test claims and actual test implementations across test files:

| Test Target | Test Function | Verified In Code | Notes |
|---|---|---|---|
| **Mock comparison rejected by default** | `test_mock_comparison_rejected_by_default` | **YES** | Verified in `test_safety_corrections.py` |
| **Mock target rejected** | `test_mock_target_rejected` | **YES** | Verified in `test_safety_corrections.py` |
| **`allow_mock=True` opt-in** | `test_mock_isolated_test_opt_in_allows_comparison` | **YES** | Verified in `test_safety_corrections.py` |
| **Genuine comparison succeeds** | `test_genuine_structures_remain_comparable` | **YES** | Verified in `test_safety_corrections.py` |
| **Mock import header detection** | `test_mock_provenance_survives_external_import` | **YES** | Tests `ExternalStructureImportAdapter` |
| **Direct `StructureParser` mock header test** | — | **NO** | Gap: `StructureParser` lacks header inspection |
| **Production `allow_mock` bypass test** | — | **NO** | No production API caller exists yet |
| **Caller `adapter_verified` preservation** | `test_confidence_adapter_verified_provenance_preserved` | **YES** | Tests caller declaration passing |
| **Caller verification rejection test** | — | **NO** | Adapter does not verify upstream predictor |
| **Valid JSON & NPY PAE validation** | `test_pae_valid_json`, `test_pae_valid_npy` | **YES** | Verified in `test_safety_corrections.py` |
| **PAE corrupt, non-numeric, NaN, negative** | 7 dedicated tests | **YES** | Verified in `test_safety_corrections.py` |
| **PAE dimension mismatch rejection** | `test_pae_dimension_mismatch_rejected` | **YES** | Verified in `test_safety_corrections.py` |
| **PAE per-residue mapping test** | — | **NO** | PAE validator does not map residues |
| **Internal deletion rejection** | `test_alignment_internal_deletion_rejected` | **YES** | Verified in `test_safety_corrections.py` |
| **Internal insertion rejection** | `test_alignment_internal_insertion_rejected` | **YES** | Verified in `test_safety_corrections.py` |
| **Co-optimal ambiguity rejection** | `test_alignment_cooptimal_ambiguity_raises` | **YES** | Verified in `test_safety_corrections.py` |
| **Result provenance fields** | `test_result_provenance_preservation` | **YES** | Verified in `test_safety_corrections.py` |

---

## 8. Regression Verification

Command executed:
```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

### Execution Summary:
- **Exit Code**: `0` (Success)
- **Passed**: `608`
- **Failed**: `0`
- **Skipped**: `0`
- **Warnings**: `710`
- **Wall Time**: `87.46s`

### Sub-Suite Status:
- `tests/structure_prediction/`: **63 passed, 0 failed** (100% green).
- `tests/structure_evaluation/`: **60 passed, 0 failed** (100% green).
- Full repository test suite: **608 passed, 0 failed** (100% green).

---

## 9. Identified Blockers & Future Recommendations

1. **`StructureParser` Mock Header Detection**:
   `StructureParser.parse()` should be updated in a future phase to inspect the first 4000 characters of PDB files for `REMARK 999 SYNTHETIC TEST FIXTURE` and set `is_mock=True` by default, eliminating the direct-parse evasion path.
2. **PAE Residue Index Mapping**:
   When downstream structural ranking consumes PAE matrices (Phase 6D.4), it must look up residue correspondence using `StructurePredictionResult.concordance_classification["residue_mapping"]` rather than assuming index $i$ corresponds directly to candidate position $i$.
3. **Upstream Predictor Verification**:
   If strict automated provenance verification is desired for `adapter_verified`, the adapter should inspect file headers for generator-specific signatures (e.g. `REMARK` lines written by AlphaFold, ESMFold, or ColabFold).

---

## 10. Confirmation of Mandate Constraints

- **Strictly Read-Only**: No source files or tests were modified during this audit.
- **Phase 6D.3.4**: Has **not** been started.
- **RaSP**: Remains **permanently excluded**.
- **Git State**: Zero commits or pushes performed; all pre-existing changes preserved.
