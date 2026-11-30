# Phase 6D.3.3: External Structure Import Adapter

## 1. Executive Summary

Phase 6D.3.3 implements the `ExternalStructureImportAdapter`, integrating externally generated protein structures (from AlphaFold2, ColabFold, ESMFold, OmegaFold, RosettaFold, or experimental depositors) into the IPDP-2 inverse protein design platform. Operating under the unified `BaseStructurePredictionAdapter` contract established in Phase 6D.3.2, this adapter serves as the primary operational pathway for structural evaluation prior to local deep-learning inference.

The implementation strictly adheres to IPDP-2 scientific and architectural guardrails:
- **Zero Hallucinated Metrics**: Arbitrary crystallographic B-factors are never repurposed as pLDDT unless explicit confidence provenance (`adapter_verified` or `user_declared`) is attested.
- **Strict Sequence & Structural Validation**: Employs global sequence alignment with free end gaps to rigorously distinguish partial structural coverage (e.g., disordered terminal truncations) from deleterious sequence substitutions or mismatches.
- **Multi-Chain Disambiguation**: Refuses ambiguous multi-chain selections (`AmbiguousChainError`) unless explicit chain designations are provided.
- **Synthetic Quarantine Enforcement**: Automatically identifies and propagates mock fixtures (`REMARK 999 SYNTHETIC TEST FIXTURE`), prohibiting synthetic doubles from scientific rankings.
- **Exclusion of Disallowed Modules**: RaSP remains permanently excluded.

---

## 2. Architecture & Class Design

### 2.1 Class Hierarchy

```
BaseStructurePredictionAdapter (ABC)
│
├── MockStructurePredictor (Phase 6D.3.2)
└── ExternalStructureImportAdapter (Phase 6D.3.3)
```

### 2.2 Core Responsibilities

1. **File Ingestion & Checksumming**: Accepts local file paths for PDB (`.pdb`, `.ent`) and mmCIF (`.cif`, `.mmcif`) formats, validating format headers and computing SHA-256 digests.
2. **Structural Decomposition**: Wraps `StructureParser` (Phase 6D.1) to extract 3D Cα coordinates, residue sequences, insertion codes (`icode`), and PDB residue sequence numbers (`resseq`).
3. **Chain Resolution**: Enforces single-chain unambiguous mapping, rejecting multi-chain files unless a target `chain_id` is specified.
4. **Sequence Concordance Analysis**: Aligns the candidate sequence with structure-derived sequence using Biopython `PairwiseAligner` (with end gaps free) to differentiate terminal coverage gaps from internal point substitutions.
5. **Confidence & Metadata Mapping**: Maps per-residue pLDDT and sidecar PAE paths if verified, constructing standardized `StructurePredictionResult` models.

---

## 3. Interface & Parameter Contract

### 3.1 Input Parameters

Predictions are executed via `predict(request: StructurePredictionRequest)` or convenience helper `import_structure(...)`. Key parameters in `prediction_parameters`:

| Parameter | Type | Required | Default | Description |
|---|---|---|---|---|
| `structure_path` | `Union[str, Path]` | Yes | — | Absolute or relative path to target PDB/mmCIF file. |
| `chain_id` | `Optional[str]` | No | `None` | Chain identifier. Required if file contains $>1$ protein chain. |
| `confidence_provenance`| `str` | No | `"unverified"` | Provenance level: `"unverified"`, `"adapter_verified"`, `"user_declared"`. |
| `confidence_method` | `Optional[str]` | No | `None` | Method designation (e.g., `"alphafold2_plddt"`, `"colabfold_plddt"`). |
| `pae_matrix_path` | `Optional[Union[str, Path]]` | No | `None` | Path to accompanying PAE matrix JSON or NPY file. |
| `is_mock` | `bool` | No | `False` | Quarantine flag indicating synthetic fixture. |
| `declared_predictor_name`| `Optional[str]`| No | `None` | Upstream generator name (e.g., `"AlphaFold2"`). |
| `declared_checkpoint_version`| `Optional[str]`| No | `None` | Upstream model version tag. |

### 3.2 Output Contract

Returns a `StructurePredictionResult`:
- `prediction_id`: Unique identifier prefixed with `import-pred-<uuid>`.
- `candidate_id`: Exact candidate ID matching request.
- `input_sequence`: Candidate amino acid sequence.
- `output_structure_path`: Resolved absolute filesystem path to imported structure.
- `output_structure_format`: Detected format (`"pdb"` or `"mmcif"`).
- `confidence_metadata`: Standardized `ConfidenceMetadata` (pLDDT values, mean pLDDT, provenance, warnings).
- `pae_matrix_path`: Validated sidecar PAE path (if present).
- `structure_record`: Full `StructureRecord` (from Phase 6D.1).
- `is_mock`: Boolean test-double quarantine flag.
- `runtime_seconds`: Execution wall-clock duration.
- `warnings`: Explanatory messages (partial coverage, unresolved residues, synthetic warnings).

---

## 4. Sequence Concordance & Edge Case Handling

### 4.1 Partial Structural Coverage vs. Sequence Mismatch

Structure prediction models and experimental depositions frequently omit disordered terminal residues or express tags. Simple index-by-index equality checks erroneously flag these as substitutions.

`ExternalStructureImportAdapter` resolves this via modern Biopython pairwise alignment:
- Mode: Global alignment (`open_gap_score=-10.0`, `extend_gap_score=-0.5`).
- Terminal Free Gaps: `end_insertion_score=0.0`, `end_deletion_score=0.0`.

#### Classification Logic:
- **Exact Match**: Extracted structure sequence matches candidate sequence identically (100% identity, zero terminal or internal gaps).
- **Partial Coverage**: Structure represents an un-mutated sub-segment (terminal gaps allowed, zero interior substitutions). Concordance is reported as $\frac{N_{\text{matched}}}{L_{\text{candidate}}}$, and an informational warning is logged.
- **Sequence Mismatch**: Any internal point mutation, substitution, or interior gap immediately raises `PredictionOutputValidationError`, detailing the exact mismatch coordinates and expected vs. observed residues.

### 4.2 Multi-Chain Ambiguity Resolution

If an imported file contains multiple protein chains:
- If `chain_id` is supplied and present: The adapter parses the target chain.
- If `chain_id` is supplied but missing: Raises `ChainNotFoundError`.
- If `chain_id` is omitted and structure has $>1$ chain: Raises `AmbiguousChainError`, listing all discovered chains and prohibiting arbitrary default selection.

### 4.3 Missing Coordinates and Insertion Codes

- **Missing Cα Atoms**: Residues possessing chemical backbone presence but lacking resolved Cα coordinates are recorded in `missing_ca_positions` and flagged in warnings.
- **Insertion Codes**: Structural insertion codes (e.g. `100A`, `100B`) are faithfully preserved in `StructureResidue.insertion_code`.
- **Non-Standard Residues**: Mapped to standard counterparts (e.g. `MSE` $\to$ `MET`) with original records retained.

---

## 5. Confidence & Provenance Guardrails

### 5.1 Crystallographic B-Factors vs. Predicted pLDDT

In experimental crystallographic structures, B-factors quantify isotropic atomic displacement ($B = 8\pi^2 U$), whereas AlphaFold2 and ESMFold repurpose the B-factor column to store predicted Local Distance Difference Test scores ($0 \le \text{pLDDT} \le 100$).

Treating experimental B-factors as pLDDT produces false structural confidence metrics.

**Guardrail Policy**:
1. Default `confidence_provenance` is `"unverified"`. In this mode, B-factors are **never** populated into `ConfidenceMetadata.plddt_values` or `mean_plddt`.
2. B-factors are only accepted as pLDDT if the caller explicitly passes `confidence_provenance="adapter_verified"` or `"user_declared"`.
3. If declared values fall outside $[0.0, 100.0]$, they are rejected.

### 5.2 Synthetic Fixture Quarantine

Structures generated by test harnesses or mock predictors contain `REMARK 999 SYNTHETIC TEST FIXTURE`.
- `ExternalStructureImportAdapter` scans imported file headers for this marker.
- If detected, `is_mock` is forced to `True`, and a persistent quarantine warning is attached.
- Downstream evaluators and rankers are thereby prevented from ranking mock structures against genuine predictions.

---

## 6. Verification and Regression Test Suite

A comprehensive test suite in `tests/structure_prediction/test_external_import.py` verifies all edge cases:

1. `test_import_valid_1l2y_pdb_exact_match`: Successful import of real 1L2Y PDB structure with unverified confidence safety.
2. `test_import_valid_mmcif_format`: Import of loop-annotated mmCIF format with verified pLDDT extraction.
3. `test_import_partial_structural_coverage_is_not_mismatch`: Clean acceptance of terminal unmodeled residues without raising mismatch exceptions.
4. `test_import_sequence_mismatch_raises`: Rejection of single amino acid substitutions (e.g. `A` $\to$ `G`).
5. `test_multiple_chain_ambiguity_raises_when_chain_omitted`: Assertion that multi-chain structures trigger `AmbiguousChainError`.
6. `test_explicit_chain_selection_resolves_multichain`: Proper isolation of requested chain in multi-chain files.
7. `test_insertion_codes_preserved`: Verification of insertion code retention (`icode='A'`).
8. `test_unresolved_ca_residues_flagged_in_warnings`: Flagging of residues with missing Cα coordinates.
9. `test_missing_file_raises_structure_file_not_found`: `StructureFileNotFoundError` on nonexistent file path.
10. `test_invalid_or_empty_structure_file_raises`: Rejection of zero-byte or corrupt files.
11. `test_mock_provenance_preservation`: Detection of REMARK 999 synthetic fixtures and quarantine enforcement.
12. `test_sidecar_pae_matrix_path_verified`: Verification of sidecar PAE matrix paths.

---

## 7. Status & Non-Goals

### Completed in Phase 6D.3.3:
- Implementation of `ExternalStructureImportAdapter`.
- Support for PDB and mmCIF file import.
- Sequence concordance and partial coverage distinction.
- Chain disambiguation and insertion code safety.
- B-factor confidence provenance controls.
- Comprehensive unit and integration test suite (12/12 passing).

### Explicit Non-Goals (Preserved for Subsequent Phases):
- `StructurePredictionManager`: Orchestrating multi-adapter fallback and ranking (Phase 6D.3.4).
- Local neural network prediction adapters (ESMFold, AlphaFold2, ColabFold).
- Remote prediction API integrations.
- Scientific candidate ranking or frontend UI components.
- RaSP integration (permanently excluded).
