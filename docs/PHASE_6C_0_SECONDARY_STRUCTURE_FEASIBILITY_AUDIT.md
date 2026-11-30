# Phase 6C.0: Secondary Structure Prediction Feasibility and Architecture Audit

**Project:** IPDP-2 — Integrated AI-Based Inverse Protein Design Pipeline  
**Workspace:** `D:\IPDP-2`  
**Current Branch:** `feature/esmif1-adapter`  
**Current HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Status:** **Audit Complete — Research, Feasibility & Architecture Specification Finalized**

---

## 1. Executive Summary

This phase performs an exhaustive, read-only scientific and engineering feasibility audit for integrating secondary structure evaluation into IPDP-2. The audit investigated:
1. **Repository Architecture:** Examined where candidates, evaluations, and PDB coordinate mappings reside, establishing that secondary structure results can link cleanly via `candidate_id` without touching candidate generation.
2. **Methodological Distinction (Prediction vs. Assignment):**
   - **Sequence-Based Predictors (e.g. PSIPRED):** In silico models predicting 3-state ($H, E, C$) secondary structure probabilities solely from an amino acid sequence string.
   - **Structure-Based Assignment (e.g. DSSP, P-SEA):** Deterministic geometric algorithms assigning secondary structure from existing 3D atomic coordinates ($N, CA, C, O$). DSSP is **not** a sequence predictor.
3. **Hardware Constraints:** On the development workstation (Windows 11, AMD Ryzen 6-core/12-thread CPU, 15.33 GB RAM, no NVIDIA GPU), local PSIPRED with PSI-BLAST is infeasible due to requiring > 30 GB UniRef databases and 5–15 minutes per sequence.
4. **Architectural Gating of Existing Weights:** Verified that existing `esm_if1_gvp4_t16_142M_UR50.pt` weights **cannot** perform sequence-based secondary structure prediction because ESM-IF1 is an inverse-folding GVP-GNN that strictly requires 3D backbone coordinates as input.
5. **Native Offline Capability:** Discovered that `biotite.structure.annotate_sse` (P-SEA algorithm) is already installed in `.venv` (Biotite 2.0.0), enabling instantaneous 3-state secondary structure assignment for the reference PDB backbone and future predicted folds in milliseconds with zero external binaries.
6. **Recommended Dual Architecture:**
   - **Sequence-Based Prediction (for candidate sequences):** Asynchronous UCL PSIPRED REST API adapter with a lightweight local statistical/heuristic fallback.
   - **Structure-Based Assignment (for reference PDB & predicted folds):** Native Biotite P-SEA provider with an optional `mkdssp` binary wrapper.

---

## 2. Existing Architecture Inspection

The current repository architecture was audited to verify integration touchpoints:

### 2.1 Where Candidate Sequences are Stored
- **During Orchestration:** In [`orchestration/models.py::ModelExecutionResult.candidates`](file:///d:/IPDP-2/orchestration/models.py#L44), stored as a list of [`CandidateRecord`](file:///d:/IPDP-2/backend/schemas/candidate.py#L70) objects.
- **After Deduplication:** In [`orchestration/aggregation_models.py::CandidateAggregationResult.unique_candidates`](file:///d:/IPDP-2/orchestration/aggregation_models.py#L88), ordered deterministically by first occurrence.
- **Identification:** Each candidate possesses a unique, deterministic 12-hex SHA-256 identifier `candidate_id` (`cand_{sha256(seq)[:12]}`).

### 2.2 Where Evaluation Results are Stored
- **Phase 6B Sequence Evaluation:** Stored in [`sequence_validation/models.py::CandidateSequenceEvaluation`](file:///d:/IPDP-2/sequence_validation/models.py#L123) and aggregated in [`SequenceEvaluationBatchResult`](file:///d:/IPDP-2/sequence_validation/models.py#L198).
- **Backend Memory Store:** In [`backend/api/evaluation.py`](file:///d:/IPDP-2/backend/api/evaluation.py#L16), indexed in process memory by `evaluation_id` and `batch_id`.
- **Decoupling Contract:** Candidate evaluation objects exist independently of `CandidateRecord`, holding a reference via `candidate_id`. This prevents mutating generation provenance.

### 2.3 How Reference and Candidate Sequences are Mapped
- Pairwise alignment is handled by [`sequence_validation/evaluator.py::CandidateSequenceEvaluator.align_to_reference`](file:///d:/IPDP-2/sequence_validation/evaluator.py#L199) using Biopython `PairwiseAligner` with BLOSUM62.
- The alignment records `substitutions`, `insertions`, `deletions`, `sequence_identity`, and `sequence_similarity`.

### 2.4 How PDB Residue Numbering and Insertion Codes are Represented
- The input processing pipeline ([`input_processing/preprocessing.py`](file:///d:/IPDP-2/input_processing/preprocessing.py)) outputs [`ProcessedStructureResult`](file:///d:/IPDP-2/input_processing/models.py#L50).
- Residue mappings are stored as a list of [`ResidueMapping`](file:///d:/IPDP-2/input_processing/models.py#L22):
  - `sequence_index`: 0-indexed position $[0, L-1]$.
  - `pdb_resseq`: Original PDB residue sequence number (can be negative or discontinuous).
  - `pdb_icode`: Original PDB insertion code (`" "` or single character).
  - `amino_acid_1` & `amino_acid_3`: 1-letter and 3-letter residue codes.
- [`ResidueMapper`](file:///d:/IPDP-2/input_processing/residue_mapper.py) provides bidirectional $\mathcal{O}(1)$ lookup between sequence index and PDB `(resseq, icode)`.

### 2.5 Non-Invasive Module Integration
- A new secondary structure evaluation module integrates downstream of `CandidateAggregator` and parallel to `CandidateSequenceEvaluator`.
- It takes candidate sequence strings or `CandidateRecord` objects as read-only inputs.
- Baseline generators (ProteinSolver, ProteinMPNN, ESM-IF1), DGIF controller, and PDB input processing require **zero modifications**.

### 2.6 Candidate ID Linkage
- Secondary structure evaluation results will include:
  - `candidate_id: str`
  - `structure_id: Optional[str]`
  - `selected_chain: Optional[str]`
- This guarantees unambiguous 1-to-1 linkage across all pipeline reporting views.

### 2.7 API Structure Compatibility
- The FastAPI router architecture in `backend/api/` allows mounting a dedicated router (e.g. `backend/api/secondary_structure.py`) or extending `/api/evaluation` without breaking existing routes or schemas.

---

## 3. Investigation of Prediction & Assignment Methods

### 3.1 Method A: PSIPRED (Sequence-Based Prediction)
- **Scientific Foundation:** Two-stage feed-forward neural network operating on position-specific scoring matrices (PSSM) generated by PSI-BLAST (Jones, JMB 1999).
- **Three-State Output:**
  - `H`: $\alpha$-helix (includes $3_{10}$ and $\pi$ helix in 3-state reduction).
  - `E`: Extended $\beta$-strand.
  - `C`: Coil / loop / irregular.
- **Per-Residue Confidence:** Integer scale 0–9 representing probability thresholds ($0 = \text{low confidence}, 9 = \text{high confidence}$).
- **Profile Requirement (The Critical Bottleneck):**
  - PSIPRED achieves its reported ~82–84% Q3 accuracy **only** when provided with a PSSM generated by running 3 iterations of PSI-BLAST against a massive sequence database (UniRef90).
  - A "single-sequence" fallback mode exists, but its Q3 accuracy drops steeply to ~65–70%.
- **External Binaries & Databases:**
  - Requires compiled C executables `psipred` and `psipass2`.
  - Requires NCBI BLAST+ (`psiblast`).
  - Requires UniRef90 BLAST database formatted locally (**> 30 GB to 60 GB disk space**).
- **Runtime on Host CPU:**
  - Running 3 iterations of `psiblast` on a 20–100 residue protein against UniRef90 on 6 CPU cores takes **5 to 15 minutes per candidate sequence**.
  - For a standard batch of 10 designed candidates, local PSIPRED would take **50 to 150 minutes**.
- **Installation Complexity on Windows 11:** Extremely high. No precompiled native Windows 64-bit binaries exist for PSIPRED 4.0; requires WSL2 or MSYS2 GCC compilation.
- **Licensing:** Free for academic non-commercial use (UCL); commercial use requires explicit licensing.
- **Remote REST Alternative:** UCL Bioinformatics Group provides a public REST API (`https://bioinf.cs.ucl.ac.uk/psipred/api/`). It accepts raw FASTA, executes PSI-BLAST on the UCL cluster, and returns 3-state predictions and confidence scores. Subject to network availability and cluster queue times (typically 2–5 minutes per job).

### 3.2 Method B: DSSP (Structure-Based Assignment)
- **Scientific Clarification:**
  > [!IMPORTANT]
  > **DSSP DOES NOT PREDICT secondary structure from amino acid sequences.**
  > DSSP is a deterministic structural assignment algorithm that calculates backbone hydrogen-bonding energies ($N-H \cdots O=C$) from known 3D atomic coordinates.
- **Required Input:** 3D coordinates ($N, CA, C, O$) in PDB or mmCIF format.
- **External Executable:** `mkdssp` binary (from `dssp` package).
  - Inspected on host: `shutil.which('mkdssp') = None` (not installed).
- **Output Format:** 8-state assignment:
  - `H` ($\alpha$-helix), `B` (isolated $\beta$-bridge), `E` (extended strand), `G` ($3_{10}$-helix), `I` ($\pi$-helix), `T` (H-bonded turn), `S` (bend), ` ` (coil).
- **3-State Reduction:**
  - Helix: $H \in \{H, G, I\}$
  - Strand: $E \in \{E, B\}$
  - Coil: $C \in \{T, S, \text{' '}\}$
- **Role in IPDP-2:**
  - Phase 6C: Assigns the ground-truth secondary structure of the **target reference PDB backbone**.
  - Phase 6D: Assigns the secondary structure of **predicted 3D models** (ESMFold/AlphaFold2) for structural comparison against the native target.
- **Native Pure-Python Alternative (P-SEA in Biotite):**
  - Host inspection confirmed that `biotite.structure.annotate_sse` is **already installed and functional in `.venv`** (Biotite 2.0.0).
  - It implements the P-SEA algorithm (Labesse et al. 1997), which assigns 3-state secondary structure (`HELIX`, `STRAND`, `COIL`) from $C_\alpha$ distances and dihedral angles in pure NumPy.
  - Runtime: **< 2 milliseconds** on CPU for `1L2Y.pdb`. Zero external binary dependencies.

### 3.3 Method C: Protein Language-Model-Based Prediction
- **Can Existing ESM-IF1 Weights Support Secondary Structure Prediction?**
  - **NO. Architecturally impossible.**
  - `esm_if1_gvp4_t16_142M_UR50` is an **inverse-folding coordinate model**. Its encoder consumes 3D backbone coordinate graphs transformed into Geometric Vector Perceptron (GVP) features. Its decoder outputs amino acid sequence tokens.
  - ESM-IF1 has no sequence-only encoder. It cannot accept an amino acid sequence string without 3D coordinates.
- **Existing Repository Weights Status:**
  - Audited `checkpoints/`, `sequence_generation/`, and `dgif_guided_generation/`.
  - Confirmed: **Zero secondary structure prediction weights** exist in the repository.
  - The two DGIF classifier checkpoints (`classifier_head_solubility_epoch_last.pt` and `classifier_head_stability_epoch_last.pt`) are 1D scalar regression heads predicting solubility propensity and thermostability from ESM-IF1 representations.
- **Pretrained PLM Alternatives (e.g. ESM-2 + Linear Probe):**
  - ESM-2 (`esm2_t6_8M_UR50D`, ~30 MB weights) takes sequence strings and computes contextual per-residue embeddings.
  - With a trained linear classification head ($320 \to 3$), it predicts 3-state secondary structure with ~80–82% Q3 accuracy purely from sequence in ~50 ms on CPU without PSI-BLAST or sequence profiles.
  - However, model weight downloads are strictly prohibited in this phase.
- **Lightweight Sequence-Only Statistical Alternative (GOR IV):**
  - The GOR IV algorithm (Garnier, Osguthorpe, Robson 1996) computes 3-state ($H, E, C$) secondary structure propensities directly from amino acid sequence using information theory and directional pair frequencies.
  - Requires **zero external binaries, zero database downloads, and zero heavy weights**.
  - Runtime: **< 1 millisecond** per sequence on CPU.
  - Serves as an ideal local, offline, zero-dependency baseline predictor.

---

## 4. Hardware and Software Feasibility Matrix

### 4.1 Host Hardware Environment
- **CPU:** AMD Ryzen (6 physical cores, 12 logical threads, AMD64).
- **RAM:** 15.33 GB total, ~5.2 GB available.
- **GPU:** None (`torch.cuda.is_available() = False`, PyTorch CPU build `2.11.0+cpu`).
- **OS:** Windows 11 Home (10.0.26300).
- **Storage:** D: 98.2 GB free, C: 70.1 GB free.

### 4.2 Method Feasibility Classification

| Method | Role | Requirements | Local Workstation Feasibility | Classification |
| :--- | :--- | :--- | :--- | :--- |
| **Biotite P-SEA (`annotate_sse`)** | Reference PDB Assignment | PDB $C_\alpha$ coordinates; Biotite 2.0 (already installed) | **100% Feasible** (< 2 ms, < 10 MB RAM, pure Python) | **Feasible Locally (Immediate)** |
| **Local GOR IV / Statistical Heuristic** | Candidate Sequence Prediction | Pure Python sequence calculations; no external files | **100% Feasible** (< 1 ms, < 5 MB RAM, zero dependencies) | **Feasible Locally (Immediate)** |
| **UCL PSIPRED REST API** | Candidate Sequence Prediction | HTTP client (`urllib`/`requests`), internet access | **Feasible** (2–5 mins per batch, 0 MB local RAM, offloads BLAST to UCL HPC) | **Feasible via External Service** |
| **Local PSIPRED 4.0 + PSI-BLAST** | Candidate Sequence Prediction | C binaries, BLAST+, > 30 GB UniRef90 DB | **Infeasible** (5–15 mins/seq CPU runtime, massive disk footprint, Windows build friction) | **Not Suitable for Workstation** |
| **Native `mkdssp` Binary** | Structure Assignment | Compiled `mkdssp` binary on Windows PATH | **Infeasible locally** (`mkdssp` not found on PATH; requires external installation) | **Optional Future Plugin** |
| **ESM-IF1 for Secondary Structure** | Sequence Prediction | N/A (requires 3D backbone coords) | **Scientifically Incompatible** (inverse-folding architecture cannot predict from sequence) | **Not Suitable** |
| **ESM-2 + 3-State Probe** | Candidate Sequence Prediction | ~30 MB checkpoint, PyTorch CPU | **Feasible with weights**, but checkpoint download is prohibited in Phase 6C.0 | **Deferred to Future Phase** |

---

## 5. Scientific Role in IPDP-2

### 5.1 Structural Composition Descriptors
In inverse protein design, the primary goal is designing amino acid sequences that fold into a specified target 3D structure. Secondary structure analysis serves two critical evaluation roles:

1. **Target Structural Ground Truth (Structure Assignment):**
   - Derived from the native target PDB backbone.
   - Identifies the native helical, strand, and coil segments.
2. **Design Sequence Propensity (Sequence Prediction):**
   - Predicted directly from each candidate's designed amino acid sequence.
   - Evaluates whether the designed sequence inherently encodes secondary structure elements consistent with the target fold.

### 5.2 Mathematical Formulation
For any evaluated sequence of valid length $L$:

$$P_H = \frac{N_H}{L} \times 100$$

$$P_E = \frac{N_E}{L} \times 100$$

$$P_C = \frac{N_C}{L} \times 100$$

Where:
- $N_H$: Number of residues assigned/predicted as Helix ($H$).
- $N_E$: Number of residues assigned/predicted as Extended Sheet/Strand ($E$).
- $N_C$: Number of residues assigned/predicted as Coil/Loop ($C$).
- $L = N_H + N_E + N_C$: Total number of evaluated residues.
- $P_H + P_E + P_C = 100.0\%$.

### 5.3 Target Agreement / Retention Metric
When comparing a candidate's predicted secondary structure $S_{\text{cand}} = c_1 c_2 \dots c_L$ against the target reference assigned secondary structure $S_{\text{target}} = t_1 t_2 \dots t_L$:

$$Q_3^{\text{target}} = \frac{1}{L} \sum_{i=1}^L \mathbb{I}(c_i == t_i) \times 100$$

This measures the percentage of positions where the candidate's intrinsic secondary structure propensity matches the target structure's actual fold.

### 5.4 Scientific Invariant: Descriptor Classification
> [!WARNING]
> Predicted secondary structure metrics ($P_H, P_E, P_C, Q_3^{\text{target}}$) are **in silico structural composition descriptors**.
> They do **not** represent:
> - Experimental proof of secondary structure (which requires Far-UV Circular Dichroism or NMR).
> - Proof of global thermodynamic stability ($\Delta G_{\text{folding}}$).
> - Proof of aqueous solubility or biological activity.
> Sequence predictions and structure assignments must be kept strictly separated in data models.

---

## 6. Alignment and Coordinate Mapping

Because baseline inverse-folding generators (ProteinSolver, ProteinMPNN, ESM-IF1) produce candidate sequences matching the exact target backbone length ($L_{\text{cand}} = L_{\text{ref}}$), residue coordinates map directly:

### 6.1 Coordinate Hierarchy
For each residue position $i \in [0, L-1]$:
1. `cand_index = i`: 0-indexed position in candidate sequence.
2. `ref_index = i`: 0-indexed position in target reference sequence.
3. `pdb_resseq`: Original integer residue sequence number from `ResidueMapper.get_by_sequence_index(i)`.
4. `pdb_icode`: Original PDB insertion code (e.g. `" "` or `"A"`).
5. `chain_id`: Target chain ID (e.g. `"A"`).

### 6.2 Missing and Unresolved Residues
- If a residue in the target PDB file has missing backbone atoms or was omitted from the ATOM records (e.g. disordered loop):
  - In `ResidueMapping`, `has_complete_backbone = False` and `missing_atoms` records missing atoms.
  - For structural assignment (P-SEA/DSSP), unresolvable positions receive state `C` (Coil) or `None` with `is_resolved = False`.
  - For sequence prediction, the candidate residue is evaluated from sequence, but its target comparison at that position is flagged as `target_unresolved = True`.
- Sequence indices are **never assumed equal to PDB residue numbers**.

---

## 7. Proposed Modular Architecture

The proposed architecture organizes secondary structure prediction and assignment under a clean, decoupled package:

### 7.1 Directory Layout Proposal
```
structure_evaluation/
├── __init__.py
├── secondary_structure/
│   ├── __init__.py
│   ├── base.py                   # Abstract BaseSecondaryStructurePredictor / Assigner
│   ├── models.py                 # Pydantic v2 data models
│   ├── exceptions.py             # Domain-specific exceptions
│   ├── factory.py                # PredictorFactory / provider dispatch
│   ├── providers/
│   │   ├── __init__.py
│   │   ├── biotite_psea.py       # Native P-SEA assignment from 3D PDB backbone
│   │   ├── gor_heuristic.py      # Offline sequence-based GOR IV / statistical predictor
│   │   ├── psipred_rest.py       # Asynchronous UCL PSIPRED REST API adapter
│   │   └── dssp_binary.py        # Optional external mkdssp binary adapter
│   └── evaluator.py              # SecondaryStructureEvaluator (orchestrates batch & comparison)
```

### 7.2 Proposed Data Schemas

```python
class SecondaryStructureState(str, Enum):
    HELIX = "H"
    STRAND = "E"
    COIL = "C"

class ResidueSecondaryStructure(BaseModel):
    cand_index: int
    ref_index: Optional[int] = None
    pdb_resseq: Optional[int] = None
    pdb_icode: Optional[str] = " "
    chain_id: Optional[str] = None
    amino_acid: str
    predicted_state: SecondaryStructureState
    confidence: Optional[float] = Field(None, ge=0.0, le=1.0)
    target_assigned_state: Optional[SecondaryStructureState] = None
    matches_target: Optional[bool] = None

class SecondaryStructureEvaluation(BaseModel):
    evaluation_id: str
    candidate_id: str
    sequence: str
    sequence_length: int
    provider_name: str
    provider_type: Literal["sequence_prediction", "structure_assignment"]
    predicted_sse_string: str  # e.g. "CCCHHHHHHHHCCCCCCCCC"
    helix_percentage: float     # P_H
    strand_percentage: float    # P_E
    coil_percentage: float      # P_C
    target_q3_agreement: Optional[float] = None  # Q_3 relative to target
    mean_confidence: Optional[float] = None
    residue_annotations: List[ResidueSecondaryStructure]
    status: Literal["calculated", "failed", "unavailable"]
    error_message: Optional[str] = None
    calculation_metadata: Dict[str, Any]
    created_at: str

class TargetSecondaryStructureAssignment(BaseModel):
    structure_id: str
    chain_id: str
    assignment_method: str  # e.g. "Biotite P-SEA (Labesse et al. 1997)"
    assigned_sse_string: str
    helix_percentage: float
    strand_percentage: float
    coil_percentage: float
    residue_states: List[ResidueSecondaryStructure]
```

### 7.3 API Integration Proposal
Mount under FastAPI:
- `POST /api/evaluation/secondary-structure/sequence`: Evaluate candidate sequence.
- `POST /api/evaluation/secondary-structure/batch`: Evaluate batch against target structure.
- `GET /api/evaluation/secondary-structure/target/{structure_id}/{chain_id}`: Retrieve native PDB assignment.

---

## 8. Validation Strategy

A comprehensive test suite should be designed covering:

1. **Input Validation:**
   - Valid standard 20-canonical sequences.
   - Sequences containing non-canonical or ambiguous symbols (`X, B, Z, J`).
   - Empty sequence strings (returning `status="failed"`, `None` values, zero crashes).
2. **Output Sanity Checks:**
   - `len(predicted_sse_string) == len(sequence)`.
   - `len(residue_annotations) == len(sequence)`.
   - $P_H + P_E + P_C = 100.0 \pm 0.01\%$.
   - Confidence scores strictly bounded in $[0.0, 1.0]$.
   - Only valid enum states (`H`, `E`, `C`) present.
3. **PDB Coordinate Integration:**
   - Mapping with consecutive, non-consecutive, and insertion-coded residue numbers.
   - Target agreement $Q_3^{\text{target}}$ calculation against assigned target PDB.
4. **Resilience & Fault Isolation:**
   - Provider unavailable handling (e.g. UCL REST API timeout or missing internet connection gracefully falls back to local predictor).
   - In-flight failure of one candidate sequence does not abort the batch.
   - Original candidate records, generator scores, and provenance remain strictly immutable.

---

## 9. Predictor Comparison and Final Recommendation

### 9.1 Comparison Matrix

| Method | Role | Input | GPU Req? | CPU Runtime | Checkpoint / Profile Requirements | 3-State Output | Main Limitation |
| :--- | :--- | :--- | :---: | :---: | :--- | :---: | :--- |
| **Biotite P-SEA** | Structure Assignment | 3D PDB Coordinates | No | < 2 ms | None (Biotite installed) | H, E, C | Requires 3D coordinates (cannot run on raw sequence). |
| **Local GOR IV / Heuristic** | Sequence Prediction | Sequence string | No | < 1 ms | None (Pure Python) | H, E, C | Moderate Q3 accuracy (~65%), lower than profile-based models. |
| **UCL PSIPRED REST API** | Sequence Prediction | Sequence string | No (remote) | 2–5 min/job | None locally (UCL HPC runs BLAST) | H, E, C + Conf (0–9) | Requires active internet connection; remote queue latency. |
| **Local PSIPRED 4.0** | Sequence Prediction | Sequence string | No | 5–15 min/seq | > 30 GB UniRef90 DB, BLAST+, C binaries | H, E, C + Conf (0–9) | Prohibitive local CPU runtime and database storage. |
| **Native `mkdssp`** | Structure Assignment | 3D PDB Coordinates | No | < 50 ms | External `mkdssp` binary on PATH | 8-state $\to$ 3-state | Binary not installed on host workstation. |
| **ESM-IF1** | Sequence Prediction | Sequence string | No | N/A | Existing checkpoint | None | **Architecturally incompatible** (inverse-folding coordinate model). |

### 9.2 Recommendation for IPDP-2

1. **Primary Target Secondary Structure Assignment (Phase 6C):**
   - **Recommended:** **Biotite P-SEA (`annotate_sse`)**.
   - **Justification:** Biotite 2.0 is already resident in `.venv`. It calculates reference backbone secondary structure elements directly from $C_\alpha$ coordinates in milliseconds, requires zero external binaries, zero downloads, and works cross-platform on Windows 11.
2. **Primary Candidate Sequence Secondary Structure Prediction:**
   - **Recommended:** **Dual Provider Architecture**:
     - **Default Offline Provider:** A pure-Python sequence-based statistical predictor (GOR IV algorithm). It guarantees 100% offline functionality, zero dependencies, and instant execution.
     - **Enhanced Online Provider (Optional):** An asynchronous UCL PSIPRED REST API adapter. When network access is available, users can request high-accuracy PSI-BLAST-backed predictions with 0–9 confidence scores.
3. **Phase 6D Alignment:**
   - When predicted 3D folds are generated in Phase 6D (via ESMFold/ColabFold), Biotite P-SEA will evaluate the predicted structures, enabling direct structure-to-structure secondary structure consistency comparison.

---

## 10. Licensing and Dependency Considerations

1. **Biotite:** BSD 3-Clause License (permissive open-source, commercial/academic friendly, already installed in `.venv`).
2. **Biopython:** Biopython License Agreement / BSD-like (permissive, already installed).
3. **PSIPRED (Local):** Academic non-commercial license; commercial use requires licensing from UCL Business.
4. **UCL PSIPRED Web Service:** Free for academic use; subject to fair usage and server availability.
5. **No New Dependencies Required:** All immediate recommended components (Biotite P-SEA and Python GOR IV) execute entirely within the existing virtual environment without installing new pip packages.

---

## 11. Git Status and Repository State

- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95` (synced with `origin/feature/esmif1-adapter`)
- **Staged Files:** **0 files staged** (`git diff --cached` is completely empty).
- **Commits / Pushes:** **0 commits, 0 pushes executed**.
- **Working Tree:** All existing modified and untracked files are preserved.

---

## 12. Stopping Condition

The Phase 6C.0 feasibility and architecture audit is complete.
- **No production files were modified.**
- **No test files were modified.**
- **No dependencies or checkpoints were installed or downloaded.**
- **No predictor implementation was started.**
- **Execution has stopped to await user review and explicit approval.**
