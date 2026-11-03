# Phase 2: Input Processing and Structural Backbone Validation

## 1. Overview & Module Responsibilities

The `input_processing` module is an independent, CPU-only structural biology preprocessing subsystem for the Comparative and Discriminator-Guided Inverse Protein Design platform.

Its primary responsibilities are:
1. **PDB Ingestion**: Parsing target protein structures using Biopython's permissive parser while filtering non-protein records (waters, ligands, counter-ions).
2. **Chain Inspection & Selection**: Enumerating protein chains, resolving multi-chain inputs, and extracting the target chain.
3. **Sequence & Code Extraction**: Converting 3-letter amino acid residues to canonical 1-letter codes, mapping supported modified residues (e.g., MSE $\rightarrow$ M, CME $\rightarrow$ C), preserving insertion codes and numbering, and tracking unsupported or unknown residues.
4. **Continuous Backbone Extraction**: Extracting Cartesian coordinates for $N, C_\alpha, C, O$ backbone atoms into NumPy arrays `[L, 4, 3]`, explicitly tracking missing atoms with `NaN` rather than replacing them with zeros.
5. **Backbone Integrity Validation**: Checking coordinate finiteness, detecting residue numbering gaps, identifying physical peptide bond breaks ($C-N > 2.5$ Å or $C_\alpha-C_\alpha > 4.5$ Å), and producing separate compatibility evaluations for **ProteinSolver**, **ProteinMPNN**, and **ESM-IF1**.
6. **Residue Index Mapping**: Maintaining a bidirectional mapping between 0-indexed sequence positions, original PDB residue sequence numbers (`resseq`), insertion codes (`icode`), and backbone completeness.
7. **Standardized Serialization**: Outputting a structured, Pydantic-compliant `ProcessedStructureResult` consumed downstream by the sequence generation models.

---

## 2. Component Architecture

```
input_processing/
├── __init__.py               # Public package exports
├── models.py                 # Pydantic schemas (ResidueIdentifier, ResidueMapping, ProcessedStructureResult)
├── exceptions.py             # Structured hierarchy of domain exceptions
├── pdb_parser.py             # Component 1: PDB file parsing and protein residue detection
├── chain_selector.py         # Component 2: Chain discovery and explicit selection
├── sequence_extractor.py     # Component 3: 1-letter translation, modified residue mapping
├── backbone_extractor.py     # Component 4: N, CA, C, O coordinate extraction and missing atom tracking
├── backbone_validator.py     # Component 5: Structural checks, peptide bond distances, model compatibility
├── residue_mapper.py         # Component 6: Bidirectional index and residue metadata mapper
└── preprocessing.py          # Component 7: Pipeline coordinator orchestrating components
```

---

## 3. Public API & Usage

### Primary Entrypoint

```python
from input_processing.preprocessing import process_target_pdb

result = process_target_pdb(
    pdb_file_path="sample_data/target.pdb",
    selected_chain_id="A",   # Optional if single chain exists
    model_index=0
)

# Inspect validation and compatibility
print(f"Validation Status: {result.validation_status}")  # 'PASSED', 'WARNINGS', or 'FAILED'
print(f"Sequence Length: {result.sequence_length}")
print(f"Extracted Sequence: {result.extracted_sequence}")
print(f"ProteinSolver Compatible: {result.proteinsolver_compatible}")
print(f"ProteinMPNN Compatible: {result.proteinmpnn_compatible}")
print(f"ESM-IF1 Compatible: {result.esmif1_compatible}")
```

---

## 4. Model-Specific Compatibility Rules

| Model | Minimal Requirements | Breaking Conditions (Incompatible) |
| :--- | :--- | :--- |
| **ProteinSolver** | $C_\alpha$ coordinates for all residues to construct distance contact graph ($< 12$ Å). | Any missing $C_\alpha$ atom; non-finite ($NaN$, $\pm\infty$) coordinates. |
| **ProteinMPNN** | $N, C_\alpha, C$ coordinates to construct local reference frames and dihedral angles. | Missing $N, C_\alpha,$ or $C$ at any position; non-finite coordinates. *(Missing $O$ produces warnings).* |
| **ESM-IF1** | Continuous $N, C_\alpha, C$ coordinates to construct invariant rigid bodies in $SE(3)$. | Missing $N, C_\alpha,$ or $C$ at any position; non-finite coordinates. |

---

## 5. Test Suite & Verification

The test suite contains 32 automated unit and integration tests covering:
- Valid single-chain and multi-chain PDBs.
- Missing $C_\alpha$, $N$, $C$, and $O$ atoms.
- Residue numbering gaps and physical chain discontinuities.
- Non-existent files, empty files, and invalid chain selections.
- Alternate atom locations and insertion codes.
- Non-finite coordinates and bidirectional residue mapping lookups.

### Running Individual Tests
```bash
python -m pytest tests/input_processing/test_pdb_parser.py -v
python -m pytest tests/input_processing/test_chain_selector.py -v
python -m pytest tests/input_processing/test_sequence_extractor.py -v
python -m pytest tests/input_processing/test_backbone_extractor.py -v
python -m pytest tests/input_processing/test_backbone_validator.py -v
python -m pytest tests/input_processing/test_residue_mapper.py -v
python -m pytest tests/input_processing/test_preprocessing.py -v
```

### Running Complete Phase 2 Suite
```bash
python -m pytest tests/input_processing -v
```

---

## 6. Git Branch & Version Control

- **Branch Name**: `feature/pdb-processing`
- **Scope**: Changes strictly isolated to `input_processing/`, `tests/input_processing/`, and `docs/PHASE_2_INPUT_PROCESSING.md`.
