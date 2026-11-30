# PHASE 6D.3.3.4 — MOCK PROVENANCE AND PAE RESIDUE MAPPING SAFEGUARDS REPORT

## EXECUTIVE SUMMARY

Phase 6D.3.3.4 establishes rigorous scientific safeguards around synthetic mock structure detection, comparison quarantine enforcement, explicit Predicted Aligned Error (PAE) indexing contracts, biological residue-level PAE mapping, and confidence provenance preservation within the IPDP-2 inverse protein design platform.

This phase directly remediates the scientific safety gaps and audit risks identified in `docs/PHASE_6D_3_3_3_FINAL_VERIFICATION_AUDIT.md`:
1. **Mock Detection Evasion Fix**: Direct `StructureParser.parse()` calls now inspect file headers and raw text streams for `REMARK 999 SYNTHETIC TEST FIXTURE`. If detected, `is_mock=True` is assigned automatically, preventing mock structures from masquerading as authentic experimental or predicted data even if the caller omits `is_mock=True`.
2. **Comparator Mock Quarantine**: `StructuralComparator.compare()` strictly rejects synthetic test doubles by default (`allow_mock=False`), raising `MockContaminationError`. When isolated synthetic testing explicitly specifies `allow_mock=True`, comparison proceeds but records an immutable `QUARANTINE WARNING` in `comparison_warnings`.
3. **Explicit PAE Indexing Contract**: The system mandates explicit declaration of `pae_indexing_convention` (`"candidate_sequence"` or `"structure_residue_order"`). Implicit heuristic inference based solely on matrix dimensions is rejected with `PAEValidationError`. Undeclared conventions validate raw matrix syntax and finiteness but reject biological mapping.
4. **Safe Biological Residue Mapping**: Implemented `map_pae_to_residues()` producing validated `PAEResidueMappingEntry` records. Resolves 1-to-1 mappings, preserves original candidate positions across partial terminal coverage, identifies internal unmodeled loops and unresolved Cα positions explicitly without index shifting or zero-filling, preserves insertion codes (`100` vs `100A`), and rejects ambiguous co-optimal alignments with `AlignmentAmbiguityError`.
5. **Confidence Provenance Integrity**: Strictly maintains the three-tier taxonomy (`unverified`, `user_declared`, `adapter_verified`). Clarifies and documents that `adapter_verified` reflects a caller assertion of trusted pipeline origin rather than cryptographic verification.

---

## 1. REMEDIATED AUDIT GAPS & ROOT CAUSE ANALYSIS

| Finding from Phase 6D.3.3.3 | Root Cause | Phase 6D.3.3.4 Resolution |
| :--- | :--- | :--- |
| **Mock Header Parsing Evasion** | `StructureParser` only set `is_mock=True` if passed as an explicit function argument (`is_mock=True`). Direct parsing of mock PDBs without caller cooperation resulted in `is_mock=False`. | Added automatic pre-parsing header scan for `REMARK 999 SYNTHETIC TEST FIXTURE` across paths, strings, and byte buffers in `StructureParser.parse()`. Sets `metadata.is_mock=True` and records quarantine validation warnings. |
| **Silent Coordinate Assumption in PAE** | Downstream consumers lacked explicit mapping between PAE rows/columns and biological amino acid coordinates, risking silent row-shift errors on partial structures or insertion codes. | Implemented `map_pae_to_residues()` and explicit `PAEIndexingConvention` enum (`"candidate_sequence"` vs `"structure_residue_order"`). Dimension mismatches raise `PAEValidationError`. Alignment ambiguities raise `AlignmentAmbiguityError`. |
| **Comparator Quarantine Warning** | `allow_mock=True` permitted comparisons between mock structures without adding a persistent quarantine notice to the result object. | Added mandatory quarantine warning to `comparison_warnings` whenever `allow_mock=True` is utilized. |
| **Adapter Verification Ambiguity** | `adapter_verified` could be misconstrued as an autonomous cryptographic verification of AlphaFold2/ESMFold weights. | Documented contract clearly: `adapter_verified` denotes caller-asserted trusted pipeline execution; raw experimental PDBs default to `unverified`. |

---

## 2. DETAILED IMPLEMENTATION SPECIFICATION

### 2.1 Automatic Mock Marker Detection (`StructureParser`)

In `structure_evaluation/structure_parser.py`:
- Defined constant: `PDB_MOCK_MARKER = "REMARK 999 SYNTHETIC TEST FIXTURE"`
- Pre-parse inspection inspects the first 4,000 characters of file inputs, byte streams, and raw strings.
- If `PDB_MOCK_MARKER` is discovered:
  - `detected_mock` is flagged `True`.
  - `final_is_mock = bool(is_mock or detected_mock)`
  - Adds quarantine notice to `StructureValidationResult.validation_warnings`:
    `"QUARANTINE WARNING: Structure is identified as a synthetic test double (mock). It is strictly excluded from scientific comparison and ranking."`
  - Injects `is_mock=True` into `StructureFileMetadata`.

### 2.2 StructuralComparator Quarantine Enforcement

In `structure_evaluation/comparison.py`:
- Default behavior: `allow_mock: bool = False`.
- Raises `MockContaminationError` if either `target_record.metadata.is_mock` or `candidate_record.metadata.is_mock` is `True`.
- When `allow_mock=True`:
  - Comparison executes without error.
  - Appends to `comp_warnings`:
    `"QUARANTINE WARNING: Comparison was performed with allow_mock=True on synthetic mock structure(s). This result is strictly quarantined from production scientific ranking."`

### 2.3 Explicit PAE Indexing Contract

In `structure_prediction/models.py`:
```python
PAEIndexingConvention = Literal["candidate_sequence", "structure_residue_order"]

class PAEResidueMappingEntry(BaseModel):
    pae_index: int
    candidate_position: Optional[int]
    candidate_aa: Optional[str]
    structure_order_index: Optional[int]
    structure_aa: Optional[str]
    chain_id: Optional[str]
    resseq: Optional[int]
    insertion_code: Optional[str]
    is_mapped: bool
    is_ca_resolved: bool
    mapping_note: Optional[str]
```

In `structure_prediction/external_import.py`:
- `params.get("pae_indexing_convention")` must be `"candidate_sequence"` or `"structure_residue_order"`.
- If omitted:
  - Raw matrix is validated for shape and finite float values.
  - Biological residue mapping is rejected (`pae_mapped_residues = None`, `pae_is_complete_mapping = False`).
  - Warning recorded:
    `"PAE indexing convention was not declared. Raw matrix validated for format and finiteness, but biological residue mapping was rejected to prevent unsafe coordinate assumptions."`

### 2.4 Biological Residue Mapping Algorithm (`pae_mapping.py`)

Function: `map_pae_to_residues(raw_pae, indexing_convention, candidate_sequence, structure_record, residue_mapping, is_alignment_unique)`
- **Alignment Uniqueness**: Validates `is_alignment_unique`. If `False`, immediately raises `AlignmentAmbiguityError`.
- **Dimension Check**: Validates `raw_pae.shape == (L, L)`. Verifies `L == len(candidate_sequence)` for `"candidate_sequence"` or `L == len(structure_record.residues)` for `"structure_residue_order"`. Mismatches raise `PAEValidationError`.
- **Candidate Sequence Indexing**:
  - Row $i$ corresponds directly to candidate sequence residue $i$ (`candidate_position = i`).
  - Look up structure residue index via `residue_mapping[i]`.
  - If present in structure and C$\alpha$ is resolved: maps chain ID, PDB resseq, insertion code, structure order index, and `is_ca_resolved=True`.
  - If unmodeled in structure or missing C$\alpha$: sets `is_mapped=False` (or `is_ca_resolved=False`), notes status, and appends $i$ to `unmapped_indices`. Index $i$ is NEVER shifted or omitted from the matrix row mapping.
- **Structure Residue Order Indexing**:
  - Row $i$ corresponds to `structure_record.residues[i]`.
  - Look up reverse mapping to candidate position.
  - If unmapped to candidate or missing C$\alpha$, flags $i$ in `unmapped_indices`.
- **Completeness**: `is_complete = (len(unmapped_indices) == 0)`.
- **Immutability**: Input numpy matrix is treated as read-only; no values are mutated, zero-filled, or fabricated.

---

## 3. VERIFICATION & TEST RESULTS

### 3.1 Dedicated Test Suite (`tests/structure_prediction/test_mock_and_pae_safeguards.py`)

A comprehensive test suite of 22 automated test cases was implemented and verified:
1. `test_structure_parser_detects_mock_marker_directly`: PASSED
2. `test_structure_parser_flags_non_mock_as_false`: PASSED
3. `test_mock_predictor_output_parsed_directly_is_mock`: PASSED
4. `test_external_import_propagates_mock_provenance`: PASSED
5. `test_comparator_rejects_mock_candidate_by_default`: PASSED
6. `test_comparator_rejects_mock_target_by_default`: PASSED
7. `test_comparator_allows_mock_with_quarantine_warning`: PASSED
8. `test_comparator_succeeds_on_real_structures_without_quarantine_warning`: PASSED
9. `test_pae_mapping_candidate_sequence_indexing_exact_1to1`: PASSED
10. `test_pae_mapping_structure_residue_order_indexing`: PASSED
11. `test_pae_mapping_partial_terminal_coverage`: PASSED
12. `test_pae_mapping_internal_missing_ca`: PASSED
13. `test_pae_mapping_insertion_codes_preserved`: PASSED
14. `test_pae_mapping_rejects_ambiguous_alignment`: PASSED
15. `test_pae_mapping_dimension_mismatch_raises`: PASSED
16. `test_pae_mapping_invalid_convention_raises`: PASSED
17. `test_pae_raw_matrix_immutability`: PASSED
18. `test_external_import_candidate_sequence_pae`: PASSED
19. `test_external_import_undeclared_pae_convention_leaves_mapping_rejected`: PASSED
20. `test_confidence_provenance_unverified_omits_bfactors`: PASSED
21. `test_confidence_provenance_user_declared_includes_warning`: PASSED
22. `test_confidence_provenance_adapter_verified_preserves_values`: PASSED

### 3.2 Subsystem Regression Suite
- `tests/structure_prediction/` + `tests/structure_evaluation/`:
  **145 passed**, 5 biotite format warnings in 1.84s.

---

## 4. ARCHITECTURAL BOUNDARIES AND DEFERRED WORK

1. **Phase 6D.3.4 (StructurePredictionManager)**: Not started. Remained strictly outside the scope of Phase 6D.3.3.4 pending explicit user authorization.
2. **RaSP Exclusion**: RaSP remains permanently excluded from all repository code, dependencies, and documentation.
3. **External Model Weights**: No model checkpoints (e.g. AlphaFold2, ESMFold, ColabFold) downloaded.
4. **Git Safety**: Zero git commits or pushes performed. Working directory changes preserved on branch `feature/esmif1-adapter`.
