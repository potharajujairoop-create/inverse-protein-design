# PHASE 6D.2 — STRUCTURAL ALIGNMENT, RESIDUE MAPPING, KABSCH SUPERPOSITION AND Cα RMSD IMPLEMENTATION REPORT

## 1. Executive Summary

Phase 6D.2 implements sequence-based structural residue alignment, dual-side biological identifier preservation, coordinate availability filtering, optimal rigid-body Kabsch superposition with reflection correction, Cα RMSD computation, and fixed-alignment TM-like score calculation normalized by target length $L_{\text{target}}$.

All implementation components adhere strictly to the established IPDP-2 architectural standards, Pydantic v2 immutability, zero external API requirements, and CPU execution constraints.

---

## 2. Pre-Implementation Safety and Git State

- **Branch**: `feature/esmif1-adapter`
- **HEAD Commit**: `552906c79677f0c5f7134175285358289919dc95`
- **Pre-existing Working Tree State**: Fully preserved. 0 files staged. No commits or pushes made.
- **Dependency Invariant**: 0 new packages installed. Utilizes existing installed versions of `biotite` (2.0.0), `biopython` (1.88), `numpy` (2.2.5), and `pydantic` (2.12.5).
- **Exclusion Invariant**: RaSP remains permanently excluded.

---

## 3. Mathematical and Algorithmic Specifications

### 3.1 Sequence-Based Structural Residue Alignment
Residue alignment between target and candidate sequences is performed using Biopython's `Bio.Align.PairwiseAligner` with standard NCBI protein alignment parameters:
- **Matrix**: BLOSUM62
- **Gap Open Penalty**: $-10.0$
- **Gap Extension Penalty**: $-0.5$
- **Mode**: Global (`aligner.mode = "global"`)
- **Co-optimal Alignment Handling**: Detects multiple co-optimal alignments. Selects the first deterministically while recording `is_alignment_unique = False`, `cooptimal_alignment_count`, and informative diagnostic warnings.
- **Identifier Preservation**: Each aligned position produces an `AlignedResiduePair` recording target and candidate sequence indices, PDB residue numbers (`resseq`), insertion codes (`icode`), chain IDs, 1-letter amino acid codes, and Cα coordinate resolution status.

### 3.2 Coordinate Filtering and Filtering Semantics
Superposition and structural distance calculations operate strictly on mutually resolved, finite Cα coordinates:
- Filter criteria: `pair.target_has_ca and pair.candidate_has_ca and pair.target_sequence_index is not None and pair.candidate_sequence_index is not None`.
- Pairs with gaps or missing Cα atoms are excluded from superposition and assigned explicit `exclusion_reason` tags (`"target_gap"`, `"candidate_gap"`, `"missing_target_ca"`, `"missing_candidate_ca"`, `"non_finite_coordinates"`).
- Minimum requirement: At least 3 mutually resolved Cα pairs with non-collinear geometry are required to compute rigid-body superposition.

### 3.3 Optimal Rigid-Body Superposition (Kabsch Algorithm)
Given mobile coordinates $Q \in \mathbb{R}^{N \times 3}$ (candidate) and reference coordinates $P \in \mathbb{R}^{N \times 3}$ (target):
1. **Centering**:
   $$\bar{P} = \frac{1}{N}\sum_{i=1}^N P_i, \quad \bar{Q} = \frac{1}{N}\sum_{i=1}^N Q_i$$
   $$\tilde{P} = P - \bar{P}, \quad \tilde{Q} = Q - \bar{Q}$$
2. **Covariance Matrix**:
   $$H = \tilde{Q}^T \tilde{P} \in \mathbb{R}^{3 \times 3}$$
3. **Singular Value Decomposition**:
   $$H = U \Sigma V^T$$
4. **Reflection Detection and Correction**:
   $$d = \operatorname{sign}(\det(U V^T)) = \operatorname{det}(V U^T)$$
   $$D = \operatorname{diag}(1, 1, d)$$
   $$R = U D V^T$$
   This guarantees $\det(R) = +1.0$, preventing improper rotations (reflections) that invert stereochemistry.
5. **Translation Vector** (Row-vector convention $Q' = Q \cdot R + t$):
   $$t = \bar{P} - \bar{Q} R$$
6. **Degeneracy & Collinearity Protection**: Evaluates singular values $\Sigma$ and covariance condition; catches collinear or degenerate geometries where rotational degrees of freedom are ill-defined.

### 3.4 Cα RMSD (Ångströms)
$$RMSD = \sqrt{\frac{1}{N} \sum_{i=1}^N \| P_i - Q'_i \|^2} = \sqrt{\frac{1}{N} \sum_{i=1}^N \sum_{j=1}^3 (P_{i,j} - Q'_{i,j})^2}$$

### 3.5 Fixed-Alignment TM-like Score (`fixed_alignment_tm_score`)
Calculated over the fixed sequence-derived alignment:
$$d_0(L) = \begin{cases} 0.5\text{ Å}, & L \le 15 \\ 1.24 \sqrt[3]{L - 15} - 1.8, & L > 15 \end{cases}$$
$$\text{fixed\_alignment\_tm\_score} = \frac{1}{L_{\text{target}}} \sum_{i=1}^{N_{\text{valid}}} \frac{1}{1 + \left(\frac{d_i}{d_0(L_{\text{target}})}\right)^2}$$
- **Normalization Length**: Standardized to $L_{\text{target}}$ (target sequence length) to ensure partial alignments and missing coordinates are properly penalized rather than falsely yielding inflated scores.
- **Candidate-Length Normalization**: Also reported as `fixed_alignment_tm_score_candidate_length` for structural symmetry analysis.
- **Methodological Distinction**: Explicitly designated as `fixed_alignment_tm_score` (NOT standard heuristic TM-align) with documented disclaimer warnings.

---

## 4. Source Files Created and Modified

1. `structure_evaluation/exceptions.py`
   - Added `AlignmentError`, `SuperpositionError`, `InsufficientCoordinatesError`, `DegenerateGeometryError`.
2. `structure_evaluation/models.py`
   - Added frozen Pydantic models: `AlignedResiduePair`, `ResidueAlignmentResult`, `SuperpositionResult`, `FixedAlignmentTMScoreResult`, `StructuralComparisonResult`.
3. `structure_evaluation/residue_alignment.py`
   - Biopython `PairwiseAligner` alignment engine, co-optimal alignment detection, and identifier tracking.
4. `structure_evaluation/superposition.py`
   - Numerical Kabsch superposition, reflection correction, row-vector transformation, collinearity checks.
5. `structure_evaluation/rmsd.py`
   - Cα RMSD engine with finite coordinate validation.
6. `structure_evaluation/tm_score.py`
   - Length-dependent scale factor $d_0(L)$ and fixed-alignment TM-score calculation.
7. `structure_evaluation/comparison.py`
   - Orchestration facade `StructuralComparator` unifying parsing, alignment, filtering, superposition, RMSD, and TM-score.
8. `structure_evaluation/__init__.py`
   - Public API exports for all models, exceptions, and engines.
9. `tests/structure_evaluation/test_superposition.py` (8 unit tests)
10. `tests/structure_evaluation/test_rmsd.py` (4 unit tests)
11. `tests/structure_evaluation/test_tm_score.py` (6 unit tests)
12. `tests/structure_evaluation/test_residue_alignment.py` (6 unit tests)
13. `tests/structure_evaluation/test_structural_comparison.py` (4 unit tests)

---

## 5. Verification and Test Results

### 5.1 Structure Evaluation Suite (`tests/structure_evaluation/`)
- Total tests: **58**
- Passed: **58**
- Failed: **0**
- Test breakdown:
  - `test_models.py`: 12 passed
  - `test_structure_parser.py`: 18 passed
  - `test_superposition.py`: 8 passed
  - `test_rmsd.py`: 4 passed
  - `test_tm_score.py`: 6 passed
  - `test_residue_alignment.py`: 6 passed
  - `test_structural_comparison.py`: 4 passed

### 5.2 Full Workspace Regression Suite
- Total tests collected: **543**
- Passed: **543**
- Failed: **0**
- Pre-existing Phase 6B/6C and orchestrator tests (485 tests): 100% green without regression.
