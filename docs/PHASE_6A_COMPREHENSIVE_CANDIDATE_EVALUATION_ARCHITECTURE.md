# Phase 6A — Comprehensive Candidate Evaluation Pipeline: Architecture and Feasibility Planning

**Project:** IPDP-2 — Inverse Protein Design Pipeline  
**Workspace:** `D:\IPDP-2`  
**Current Branch:** `feature/esmif1-adapter`  
**Repository HEAD:** `552906c79677f0c5f7134175285358289919dc95` (`feat: integrate DGIF-guided protein sequence generation`)  
**Specification Document:** Master Candidate Evaluation Architecture & Feasibility Report  
**Date:** 2026-11-09  

---

## 1. Executive Summary & Purpose

Phase 6A provides the architectural blueprint, scientific validation boundaries, and technical feasibility roadmap for the downstream **Candidate Evaluation Subsystem** of IPDP-2.

The preceding phases (Phases 1 through 5C) established a robust, verified inverse-folding sequence-generation pipeline integrating three baseline models (**ProteinSolver**, **ProteinMPNN**, **ESM-IF1**) and **Discriminator-Guided Inverse Folding (DGIF)** under a unified orchestrator with candidate aggregation and provenance preservation.

The primary objective of Phase 6A is to design a modular, scalable, and scientifically responsible post-generation evaluation engine that evaluates candidate sequences across sequence quality, physicochemical properties, secondary structure, predicted 3D conformation, structural alignment, and experimental data integration.

> [!IMPORTANT]
> **Operational Status:** This document is an **architecture planning and feasibility assessment only**. In accordance with Safety Rules, no production modules have been implemented, no existing generator files modified, and no external weights downloaded during this phase.

> [!CAUTION]
> **Permanent RaSP Exclusion:** RaSP (Rapid Stability Prediction) is permanently excluded from IPDP-2. No mutation-specific $\Delta\Delta G$ calculations, RaSP adapters, RaSP checkpoints, or RaSP-dependent preprocessing routines are planned or permitted.

---

## 2. Actual Hardware & Environment Baseline Audit

An audit of the development workstation was conducted using system queries (`psutil`, `platform`, `torch`, `shutil`):

| Hardware / Environment Parameter | Audited System Value | Practical Feasibility Impact |
| :--- | :--- | :--- |
| **Operating System** | Windows 11 Home (10.0.26300, AMD64) | POSIX-only binaries (e.g. legacy C/shell scripts) require cross-compilation or Docker |
| **Host CPU Architecture** | AMD64 Family 23 Model 104, AuthenticAMD | Multi-core x86_64 CPU |
| **Physical CPU Cores** | 6 physical cores | Suitable for parallel sequence analyses and lightweight alignments |
| **Logical CPU Threads** | 12 logical threads | Can parallelize CPU-bound evaluations (e.g., ProtParam, TM-score) |
| **Total System RAM** | 15.33 GB (~16.0 GB physical) | **Severe constraint:** Models requiring $> 16\text{ GB}$ (e.g. ESMFold 3B) will crash |
| **Available Free RAM** | ~5.28 GB available | Sufficient for lightweight scoring; insufficient for local AlphaFold2 or ESMFold |
| **Dedicated GPU / CUDA** | **None** (`torch.cuda.is_available() = False`) | Deep neural folding (ESMFold/AF2) and long MD cannot run locally at scale |
| **PyTorch Version** | `2.11.0+cpu` (CPU-only build) | PyTorch inference is strictly restricted to host CPU |
| **Disk D: (Workspace Volume)** | Total: 100.00 GB \| Free: **98.21 GB** | Ample disk space for checkpoints, predicted PDBs, and report outputs |
| **Disk C: (System Volume)** | Total: 275.19 GB \| Free: **70.18 GB** | Sufficient system headroom |
| **Active Python Environment** | Python 3.13.14 (`D:\IPDP-2\.venv`) | Modern Python; requires compatibility checking for legacy scientific packages |
| **Biopython Status** | `1.88` (Verified installed and functional) | Ready for sequence metrics, PDB parsing, and Kabsch RMSD superimposition |
| **TensorFlow Status** | `2.20.0` (Verified installed) | Available if needed for specialized neural evaluators |

---

## 3. Existing Repository Architecture & Candidate Data Model Audit

### 3.1 Existing Upstream Pipeline Components
The evaluation pipeline connects directly to the validated artifacts produced by Stages 1–3:
1. **PDB Preprocessing (`input_processing/`):**
   - [`ProcessedStructureResult`](file:///d:/IPDP-2/input_processing/models.py#L50-L94): Provides target sequence length $L$, wild-type amino acid sequence, atom coordinate tensors for $N, C_\alpha, C, O$, residue identifiers, and bidirectional residue mappings ([`ResidueMapping`](file:///d:/IPDP-2/input_processing/models.py#L25-L48)) connecting 0-indexed positions to original PDB numbering (`resseq` and `icode`).
2. **Unified Inverse-Folding Orchestrator (`orchestration/orchestrator.py`):**
   - Dispatches jobs across ProteinSolver, ProteinMPNN, and ESM-IF1, collecting individual [`ModelExecutionResult`](file:///d:/IPDP-2/orchestration/models.py#L9-L65) payloads and `OrchestrationResult`.
3. **Candidate Aggregator (`orchestration/candidate_aggregator.py`):**
   - Applies exact-string deduplication and provenance merging, producing [`CandidateAggregationResult`](file:///d:/IPDP-2/orchestration/aggregation_models.py#L77-L130).

### 3.2 Existing Candidate Record Data Model
Inspected in [`backend/schemas/candidate.py`](file:///d:/IPDP-2/backend/schemas/candidate.py#L70-L153):
- `candidate_id`: Deterministic unique identifier (`cand_<sha256[:12]>`).
- `sequence`: Canonical 20-amino-acid string of length $L$.
- `sequence_length`: Integer sequence length matching target chain.
- `source_models`: List of originating models (e.g. `['proteinmpnn', 'esmif1']`).
- `generation_provenance`: List of [`ModelProvenanceRecord`](file:///d:/IPDP-2/backend/schemas/candidate.py#L7-L20) with timestamps and hyperparameters.
- `model_scores`: Mapping of model name to native raw score (e.g. `{'proteinmpnn': 1.65, 'esmif1': -1.93}`).
- `validation_status`: `'valid' | 'invalid' | 'pending'`.
- `occurrence_count`: Total occurrences sampled across runs/generators.
- `property_predictions`: Scaffolded [`PropertyPredictionMetrics`](file:///d:/IPDP-2/backend/schemas/candidate.py#L22-L44).
- `structural_metrics`: Scaffolded [`StructuralEvaluationMetrics`](file:///d:/IPDP-2/backend/schemas/candidate.py#L46-L68).

---

## 4. Stage-by-Stage Candidate Evaluation Architecture

```
[CandidateAggregationResult / CandidateRecord]
                      │
                      ├──> STAGE 1: CandidateSequenceEvaluator
                      │      ├── Sequence Sanitation & Length Checks
                      │      ├── Reference Sequence Alignment & Mutation Mapping
                      │      ├── Amino Acid Composition & Position Frequency
                      │      ├── Native Model Score Retention (No Averaging)
                      │      └── Physicochemical Descriptors (Bio.SeqUtils.ProtParam)
                      │
                      ├──> STAGE 2: SecondaryStructureEvaluator
                      │      ├── Target Secondary Structure Extraction (DSSP / Bio.PDB)
                      │      └── Candidate Prediction (PSIPRED adapter or fallback)
                      │
                      ├──> STAGE 3: StructurePredictionService
                      │      ├── Candidate 3D Fold Prediction (ESMFold / ColabFold)
                      │      └── Confidence Extraction (pLDDT, pTM, PAE)
                      │
                      ├──> STAGE 4: StructuralComparisonEvaluator
                      │      ├── Backbone C-alpha Superimposition (Kabsch SVD)
                      │      ├── Length-Independent TM-score
                      │      └── Alignment Coverage & Structural RMSD
                      │
                      ├──> STAGE 5: StructuralModelQualityEvaluator (Optional)
                      │      ├── MODELLER: molpdf, DOPE, normalized DOPE, GA341
                      │      └── Rosetta: FastRelax, ref2015 REU Scoring
                      │
                      ├──> STAGE 6: MolecularDynamicsEvaluator (Optional Advanced)
                      │      └── GROMACS / AMBER: Trajectory RMSD, RMSF, Rg
                      │
                      ├──> STAGE 7: ExperimentalCDRecordManager
                      │      └── Upload & Ingestion of Laboratory Far-UV CD Spectra
                      │
                      ├──> STAGE 8: CandidateEvaluationDataModel
                      │      └── Persistent, Structured Evaluation Record
                      │
                      └──> STAGE 9: CandidateComparison & Ranking
                             ├── Independent Metric Sorting
                             └── Multi-Objective Pareto Frontier Analysis
```

---

## 5. Stage 1 — Candidate Sequence Validation & Analysis

### 5.1 Subsystem Design: `CandidateSequenceEvaluator`
The `CandidateSequenceEvaluator` performs in-depth sequence inspection without requiring 3D coordinate generation.

#### A. Sequence Validation & Hygiene
- **Length Assertion:** Verify `len(candidate.sequence) == target_structure.sequence_length`.
- **Alphabet Verification:** Strictly enforce the standard 20 IUPAC amino acids (`ACDEFGHIKLMNPQRSTVWY`). Any sequence containing non-canonical (`X`, `B`, `Z`, `J`, `U`, `O`), lower-case, or whitespace characters is marked `validation_status="invalid"`.
- **Empty / Null Handling:** Rejects empty strings or non-string sequence types with structured validation errors.

#### B. Reference Sequence Comparison & Mutation Mapping
The evaluator compares the candidate sequence against the target reference sequence extracted from the PDB:
- **Sequence Identity:**
  $$\text{Identity} = \frac{\sum_{i=1}^L \mathbb{I}(s_i^{\text{cand}} = s_i^{\text{ref}})}{L} \times 100\%$$
- **Sequence Similarity:** Calculated using the BLOSUM62 substitution matrix:
  $$\text{Similarity} = \frac{\sum_{i=1}^L \mathbb{I}(\text{BLOSUM62}(s_i^{\text{cand}}, s_i^{\text{ref}}) > 0)}{L} \times 100\%$$
- **Mutation Enumeration:**
  Identifies every substituted position. Crucially, each substitution is mapped to **both**:
  1. The 0-indexed sequence position ($0 \le i < L$).
  2. The canonical PDB residue number (`resseq`) and insertion code (`icode`) from [`ResidueMapping`](file:///d:/IPDP-2/input_processing/models.py#L25-L48).
  *Example Output:* `[{ "sequence_index": 4, "pdb_resseq": 5, "wt": "Q", "mut": "M", "notation": "Q5M" }]`.

#### C. Amino Acid Composition & Diversity Analytics
- **Per-Candidate Composition:** Frequencies of each of the 20 amino acids.
- **Population-Level Frequency:** Positional frequency matrix across all generated candidates ($20 \times L$), highlighting conserved vs variable design positions.
- **Ensemble Diversity:** Mean pairwise Hamming distance across generated candidates.

#### D. Generator-Specific Score Preservation
Native scores are preserved directly from generation provenance:
- **ProteinSolver:** Pseudo-perplexity ($\ge 1.0$, lower represents higher network confidence).
- **ProteinMPNN:** Negative log-likelihood (NLL) sample loss (lower represents higher conditional probability).
- **ESM-IF1:** Sequence log-likelihood ($< 0.0$, higher represents higher probability) and perplexity.
- **DGIF:** Discriminator predicted logits / classification probabilities.
- *Strict Scientific Invariant:* Raw scores from distinct architectures **must never be averaged or normalized into a universal scalar fitness value**. They represent mathematically distinct probabilistic objectives.

#### E. Physicochemical Descriptors via Biopython
Evaluated using `Bio.SeqUtils.ProtParam.ProteinAnalysis` (verified operational):
1. **Molecular Weight ($M_w$, Da):** Sum of standard residue masses minus $(L-1) \times 18.015\text{ Da}$ for peptide condensation.
2. **GRAVY (Grand Average of Hydropathy):**
   $$\text{GRAVY} = \frac{1}{L} \sum_{i=1}^L H(s_i)$$
   Where $H(s_i)$ is the Kyte-Doolittle hydropathy value ($-4.5$ for Arg to $+4.5$ for Ile). Negative values indicate hydrophilic/globular propensity; positive values indicate hydrophobic/transmembrane propensity.
3. **Isoelectric Point ($\text{pI}$):** The pH at which the net charge is zero, solved iteratively using Bjellqvist pKa sets.
4. **Instability Index ($II$):** Calculated according to Guruprasad et al. (1990) based on 400 dipeptide instability weightings. $II < 40$ predicts in vitro stability; $II > 40$ predicts instability.
5. **Aromaticity:** Molar fraction of aromatic residues (Phe, Trp, Tyr).
6. **Molar Extinction Coefficient ($\epsilon_{280}$, $\text{M}^{-1}\text{cm}^{-1}$):** Calculated for reduced and cystine-bonded states based on Trp and Tyr absorption at 280 nm.

---

## 6. Stage 2 — Secondary Structure Prediction

### 6.1 Subsystem Design: `SecondaryStructureEvaluator`
Evaluates secondary structure composition ($\alpha$-helix [H], $\beta$-sheet [E], random coil [C]) and compares candidate profiles against the native backbone.

### 6.2 PSIPRED Feasibility & Integration Analysis
- **Scientific Foundation:** PSIPRED (Jones, J. Mol. Biol. 1999; Buchan et al., Bioinformatics 2013) is a two-stage feed-forward neural network.
- **Execution Modes:**
  1. *Full PSI-BLAST Mode:* Requires querying NCBI NR / UniRef90 sequence databases (> 100 GB) over multiple iterations to produce a PSSM.  
     *Feasibility on Local Host:* **Infeasible.** Downloading and querying a 100 GB database on a 16 GB laptop CPU takes several minutes to hours per query and exceeds host storage constraints.
  2. *Single-Sequence Mode (`psipred_single`):* Evaluates secondary structure directly from sequence without PSI-BLAST PSSM. Q3 accuracy drops from ~82% to ~70%. Requires compiled C binaries (`psipred`, `psipass2`).
  3. *Remote UCL REST API:* Submits sequence to the official UCL Bioinformatics server (`http://bioinf.cs.ucl.ac.uk/psipred/api/`), polling asynchronously for `.ss2` results.  
     *Feasibility:* **Feasible as an optional network adapter**, but subject to remote rate limits and network dependency.

### 6.3 Native Backbone Secondary Structure Extraction (Ground Truth)
- Rather than predicting secondary structure for the target backbone, the native fold's secondary structure should be extracted directly from coordinates using **DSSP** (Kabsch & Sander, 1983) via `Bio.PDB.DSSP` or pure Python dihedral angle ($\phi, \psi$) Ramachandran classification.
- **Metrics Calculated:**
  - Percentage of $\alpha$-helix ($\%H$), $\beta$-sheet ($\%E$), and coil ($\%C$).
  - Q3 agreement between candidate predicted secondary structure and target native secondary structure:
    $$Q_3 = \frac{\sum_{i=1}^L \mathbb{I}(\text{SS}_i^{\text{cand}} = \text{SS}_i^{\text{target}})}{L} \times 100\%$$

### 6.4 Failure Isolation & Fallback Policy
If PSIPRED (or remote API) is unavailable, the pipeline:
1. Calculates secondary structure propensity fractions from `ProteinAnalysis.secondary_structure_fraction()` (helix, turn, sheet propensities).
2. Explicitly records `psipred_status="unavailable"` and `psipred_error="External PSIPRED service not configured"`.
3. Never fabricates predictions or substitutes zero.

---

## 7. Stage 3 — Candidate 3D Structure Prediction

### 7.1 Objective & Scientific Mandate
Inverse folding generates sequences intended to adopt a target 3D backbone. In silico structure prediction folds the candidate sequence *de novo* to verify whether the design independently adopts the target topology.

### 7.2 Comparative Model Assessment

| Parameter | ESMFold (`esmfold_v1`) | AlphaFold2 (Full) | ColabFold (MMseqs2) | Lightweight Homology / Template |
| :--- | :--- | :--- | :--- | :--- |
| **Model Type** | Single-sequence ESM-2 Language Model + Folding Trunk | MSA-based Evoformer + Structure Module | Cloud MMseqs2 MSA + AF2 Trunk | Target backbone template coordinate grafting |
| **Checkpoint Size** | **~15 GB** | **~4.5 GB** | Varies (~4.5 GB) | None (Uses target PDB) |
| **MSA Requirement** | **None** (Zero MSA, single sequence) | Requires BFD / UniRef (> 2.5 TB database) | Fast remote MMseqs2 API | Sequence alignment to template |
| **Minimum Hardware** | 16 GB VRAM (GPU) or 32+ GB RAM (CPU) | 16+ GB VRAM + High-end Linux workstation | Cloud GPU (Colab T4/A100) | Local CPU (< 1 GB RAM) |
| **Runtime (L=50)** | GPU: ~2s \| CPU: ~5–15 min | GPU: ~1 min \| CPU: Hours | GPU: ~30s | CPU: < 1s |
| **Local Machine Fit** | **FAILED on Host CPU** (15 GB weights exceed available 5.3 GB RAM) | **FAILED on Host** (No MSA DB, no Linux) | **FEASIBLE via Remote API / Colab Sidecar** | **FEASIBLE Locally** |
| **Confidence Outputs** | per-residue pLDDT, pTM | per-residue pLDDT, pTM, PAE | per-residue pLDDT, pTM, PAE | Coordinate deviation, clashes |

### 7.3 Critical Scientific Metric Definitions
1. **pLDDT (predicted Local Distance Difference Test, $0 - 100$):**
   - Estimates confidence in local $C_\alpha$ backbone packing.
   - $> 90$: High accuracy (sidechains usually reliable).
   - $70 - 90$: Good backbone confidence.
   - $50 - 70$: Low confidence; caution warranted.
   - $< 50$: Unstructured or disordered prediction.
2. **pTM (predicted TM-score, $0.0 - 1.0$):**
   - Global fold prediction confidence.
3. **PAE (Predicted Aligned Error, Å):**
   - Estimated distance error between residue pairs $i$ and $j$.
4. *Non-Equivalence Invariant:* High pLDDT confirms that the model is confident in its predicted conformation. **It does not prove that the predicted structure matches the target backbone, nor does it prove experimental stability.**

### 7.4 Recommended Architecture Strategy
- **Primary Production Strategy:** **Asynchronous Remote Worker / Colab Sidecar** running ColabFold or ESMFold on GPU instances, communicating via a REST API.
- **Local Fallback:** If remote compute is offline, mark `structure_prediction_status="skipped"` and proceed with sequence-level evaluation.

---

## 8. Stage 4 — Structural Alignment & Comparison

### 8.1 Subsystem Design: `StructuralAlignmentEvaluator`
Compares the predicted 3D structure of the candidate against the original target backbone.

### 8.2 Geometric Comparison Methodology
1. **Pairwise Residue Mapping:**
   Match $C_\alpha$ coordinates between candidate model and target backbone using the sequence alignment correspondence.
2. **Optimal Rigid-Body Superimposition (Kabsch SVD Algorithm):**
   Centroid translation followed by singular value decomposition of the covariance matrix $\mathbf{R} = \mathbf{V} \mathbf{U}^T$ minimizes $C_\alpha - C_\alpha$ Euclidean distances.
3. **Aligned Root Mean Square Deviation (RMSD, Å):**
   $$\text{RMSD} = \sqrt{\frac{1}{N_{\text{aligned}}} \sum_{i=1}^{N_{\text{aligned}}} \|\mathbf{x}_i^{\text{cand, rotated}} - \mathbf{y}_i^{\text{target}}\|^2}$$
   *Rule:* Never calculate RMSD without prior optimal superimposition.
4. **Length-Independent TM-score (Zhang & Skolnick, 2005):**
   $$\text{TM-score} = \frac{1}{L_{\text{target}}} \sum_{i=1}^{N_{\text{aligned}}} \frac{1}{1 + \left(\frac{d_i}{d_0(L_{\text{target}})}\right)^2}, \quad d_0(L) = 1.24 \sqrt[3]{L - 15} - 1.8$$
   - $\text{TM-score} < 0.20$: Random structural similarity.
   - $0.20 \le \text{TM-score} < 0.50$: Same general topology not indicated.
   - $\text{TM-score} \ge 0.50$: Statistically significant evidence that both proteins share the same global fold.
5. **Structural Coverage:**
   $$\text{Coverage} = \frac{N_{\text{aligned}}}{L_{\text{target}}} \times 100\%$$

---

## 9. Stage 5 — Structural Model Quality Assessment (MODELLER & Rosetta)

### 9.1 MODELLER Integration Analysis
- **Software:** MODELLER (Sali & Blundell, 1993; Webb & Sali, 2016).
- **Licensing:** Requires academic license key (`KEY_MODELLER`).
- **Workflow:** Takes target PDB as template, candidate sequence, and PIR alignment to generate an all-atom homology model with stereochemically refined sidechains.
- **Available Metrics:**
  1. `molpdf` (Molecular PDF): Total restraint violation energy.
  2. `DOPE` (Discrete Optimized Protein Energy): Statistical distance-dependent atomic potential.
  3. `Normalized DOPE` ($Z$-score): Scores $< -1.0$ indicate high structural quality.
  4. `GA341`: 0.0 to 1.0 fold reliability assessment ($> 0.6$ indicates correct fold).
- **Feasibility:** **Optional Phase 6F Extension.** Feasible on CPU once user supplies license key.

### 9.2 Rosetta Scoring Analysis
- **Software:** PyRosetta / Rosetta3 suite.
- **Licensing:** Requires free academic license from Rosetta Commons.
- **Workflow:** Applies `FastRelax` protocol with `ref2015` energy function to evaluate candidate packing, hydrogen bonding, and Lennard-Jones van der Waals contacts.
- **Output:** Total energy score in Rosetta Energy Units (REU), split into component terms (`fa_atr`, `fa_rep`, `fa_sol`, `hbond_sr_bb`).
- **Feasibility:** **Advanced Research Feature.** PyRosetta wheel size (> 2 GB) and high CPU relaxation runtime (~5–10 min/candidate) preclude mandatory bundling.

---

## 10. Stage 6 — Optional Molecular Dynamics (MD)

### 10.1 Objective & Scientific Guardrails
Evaluates dynamic structural resilience, thermal fluctuations, and unfolding behavior in explicit aqueous solvent over time.

### 10.2 Strokach et al. (Cell Systems 2020) Paper MD Protocol
In the original ProteinSolver paper:
- **Engine:** OpenMM / AMBER.
- **Force Field:** AMBER14SB with explicit TIP3P water.
- **Simulation Duration:** **100 ns** for top de novo designs.
- **Condition:** 300 K, 1 bar, 2-fs timestep.
- **Criterion:** Trajectory $C_\alpha$ RMSD remaining $< 2.5\text{ \AA}$ throughout the 100 ns run confirmed fold stability.

### 10.3 Proposed IPDP-2 Configurable MD Protocol
- Rather than mandating 100 ns on every candidate, IPDP-2 will support:
  1. *Screening Protocol:* 5–10 ns production run for top-ranked Pareto candidates.
  2. *Deep Validation:* 50–100 ns for shortlisted designs.
- **Trajectory Metrics:**
  - Trajectory RMSD vs time (plateau analysis).
  - Per-residue Root Mean Square Fluctuation (RMSF).
  - Radius of Gyration ($R_g$) over time.
  - Native hydrogen bond persistence.
- **Hardware Requirement:** Explicit-solvent MD strictly requires a CUDA-capable GPU or cloud compute. On host CPU, 100 ns requires ~48–96 hours per candidate. Classified as **Advanced Research Feature**.

---

## 11. Stage 7 — Experimental CD Data Recording

### 11.1 Subsystem Design: `ExperimentalCDRecordManager`
Provides laboratory researchers with an explicit interface to upload, store, and visualize real experimental **Circular Dichroism (CD) Spectroscopy** data.

> [!CAUTION]
> **No Computational Fabrication:** The pipeline will **never** synthesize fake CD spectra from sequences or predicted PDBs. Experimental CD data must originate strictly from physical laboratory spectrophotometer uploads.

### 11.2 Experimental CD Schema
```python
class ExperimentalCDRecord(BaseModel):
    record_id: str = Field(..., description="Unique record UUID")
    candidate_id: str = Field(..., description="Target candidate identifier")
    measurement_date: str = Field(..., description="ISO 8601 date of assay")
    instrument: str = Field(..., description="Spectrophotometer make/model (e.g. Jasco J-815, Chirascan)")
    wavelength_nm: List[float] = Field(..., description="Wavelength array (e.g. 190 to 260 nm)")
    mean_residue_ellipticity: List[float] = Field(
        ...,
        description="MRE in deg*cm^2/dmol or raw ellipticity [mdeg]"
    )
    units: Literal["mre", "mdeg", "delta_epsilon"] = "mre"
    protein_concentration_uM: Optional[float] = None
    cuvette_pathlength_mm: Optional[float] = 1.0
    temperature_celsius: Optional[float] = 20.0
    buffer_composition: Optional[str] = "20 mM Sodium Phosphate, pH 7.4"
    deconvoluted_alpha_helix_percent: Optional[float] = None
    deconvoluted_beta_sheet_percent: Optional[float] = None
    deconvoluted_coil_percent: Optional[float] = None
    deconvolution_method: Optional[str] = None
    raw_data_filename: Optional[str] = None
```

---

## 12. Stage 8 — Unified Candidate Evaluation Data Model

The unified data model links to the existing `CandidateRecord` without corrupting upstream provenance:

```python
class CandidateEvaluationRecord(BaseModel):
    """Consolidated post-generation evaluation record for a candidate sequence."""
    candidate_id: str
    target_structure_id: str
    sequence: str
    sequence_length: int
    source_models: List[str]
    generation_provenance: List[ModelProvenanceRecord]
    native_model_scores: Dict[str, Optional[float]]
    
    # 1. Sequence-Level Evaluation
    sequence_validation: SequenceValidationMetrics
    sequence_comparison: SequenceComparisonMetrics  # Identity, mutation mapping
    composition_metrics: AminoAcidCompositionMetrics
    physicochemical_properties: PhysicochemicalMetrics  # MW, GRAVY, pI, II
    
    # 2. Secondary Structure
    secondary_structure: SecondaryStructureMetrics  # SS fractions, Q3
    
    # 3. 3D Structure Prediction
    structure_prediction: StructurePredictionMetrics  # pLDDT, pTM, predicted PDB path
    
    # 4. Structural Comparison
    structural_comparison: StructuralComparisonMetrics  # RMSD, TM-score, coverage
    
    # 5. Model Quality Assessment (Optional)
    modeller_metrics: Optional[ModellerQualityMetrics] = None
    rosetta_metrics: Optional[RosettaQualityMetrics] = None
    
    # 6. Molecular Dynamics (Optional)
    md_simulation: Optional[MDSimulationMetrics] = None
    
    # 7. Experimental Validation (Optional)
    experimental_cd: Optional[ExperimentalCDRecord] = None
    
    # Status & Telemetry
    overall_evaluation_status: Literal["completed", "partial", "failed"]
    tool_versions: Dict[str, str]
    evaluation_timestamps: Dict[str, str]
    error_log: List[Dict[str, Any]] = []
```

---

## 13. Stage 9 — Candidate Comparison & Multi-Objective Ranking

### 13.1 Independent Column Sorting
Users can inspect and sort candidates along distinct scientific axes:
- Sort by Structural Similarity ($\uparrow \text{TM-score}$, $\downarrow \text{RMSD}$).
- Sort by Confidence ($\uparrow \text{pLDDT}$, $\uparrow \text{pTM}$).
- Sort by Sequence Conservation ($\uparrow \text{Identity}$).
- Sort by Physicochemical Stability ($\downarrow \text{Instability Index}$).

### 13.2 Pareto Multi-Objective Frontier Analysis
Rather than computing an unscientific weighted sum, the system applies **non-dominated Pareto sorting** (Deb et al., 2002):
- **Objective 1:** Maximize TM-score ($\text{TM} \in [0, 1]$).
- **Objective 2:** Maximize structure prediction confidence (mean pLDDT).
- **Objective 3:** Maximize native model likelihood.
- **Objective 4:** Minimize Instability Index.
- **Pareto Rank Assignment:** Front 1 contains all candidates where no other candidate is simultaneously better across all chosen objectives.

---

## 14. Stage 10 — Frontend Research Dashboard & Visualizations

### 14.1 Technology Stack & Architecture
- **Framework:** React + TypeScript with Vite bundler (in `frontend/`).
- **Molecular 3D Structure Viewer:** **Mol\*** (`molstar`) WebGL viewer supporting side-by-side display and structural superimposition of target PDB and candidate model, with per-residue pLDDT color ramps (blue $\ge 90$, cyan $70-90$, yellow $50-70$, orange $< 50$).
- **Scientific Plotting:** **Plotly.js** for:
  - 2D/3D Pareto frontier scatter plots.
  - Ramachandran plots ($\phi, \psi$).
  - Per-residue pLDDT line charts.
  - Far-UV CD spectra curves (wavelength vs MRE).
- **Sequence Alignment Viewer:** Interactive sequence alignment component highlighting mutations with residue identity color coding.

### 14.2 Export Architecture
1. **CSV:** Tabular export containing candidate IDs, sequences, scores, RMSD, TM-score, and physicochemical descriptors.
2. **FASTA:** Multi-FASTA file formatted with candidate IDs and key metrics in header lines.
3. **PDB / mmCIF:** Zip archive of predicted 3D coordinate files.
4. **JSON:** Complete evaluation records matching `CandidateEvaluationRecord`.
5. **PDF:** Printable summary report with target metadata, Pareto plots, and top candidate cards.

---

## 15. Stage 11 — Backend Architecture (FastAPI)

### 15.1 Proposed Service Decomposition (in `backend/services/`)
- `sequence_validation_service.py`: Alphabet, length, and sanity checks.
- `sequence_metrics_service.py`: Identity, mutation mapping, and ProtParam calculations.
- `secondary_structure_service.py`: DSSP extraction and secondary structure evaluation.
- `structure_prediction_service.py`: ESMFold / ColabFold dispatch and result caching.
- `structural_alignment_service.py`: Kabsch RMSD and TM-score calculation.
- `quality_assessment_service.py`: Optional MODELLER / Rosetta scoring.
- `molecular_dynamics_service.py`: Optional MD workflow submission.
- `experimental_cd_service.py`: CD spectrum upload, validation, and storage.
- `candidate_ranking_service.py`: Pareto non-dominated sorting and filtering.
- `evaluation_orchestrator.py`: Pipeline coordinator executing enabled stages sequentially.

### 15.2 Proposed API Endpoints (FastAPI)
- `POST /api/v1/evaluation/evaluate`: Initiates evaluation on an existing candidate set.
- `GET /api/v1/evaluation/{job_id}/status`: Polls status across evaluation stages.
- `GET /api/v1/evaluation/{job_id}/candidates`: Retrieves evaluated candidate collection.
- `GET /api/v1/evaluation/candidate/{candidate_id}`: Retrieves complete record for one candidate.
- `GET /api/v1/evaluation/candidate/{candidate_id}/structure`: Downloads predicted PDB.
- `POST /api/v1/evaluation/candidate/{candidate_id}/cd`: Uploads laboratory CD spectrum.
- `GET /api/v1/evaluation/{job_id}/export/{format}`: Exports CSV, FASTA, JSON, or PDF.

---

## 16. ProteinSolver Research Paper Method Reconciliation (Task L)

**Reference:** Strokach et al., *"Fast and Flexible Protein Design Using Deep Graph Neural Networks"*, **Cell Systems**, 11(1), 1–10 (2020). DOI: `10.1016/j.cels.2020.05.007`.

### 16.1 Local Repository Audit
A recursive workspace search confirmed that the physical PDF text of Strokach et al. (2020) is **not present** in the repository. Its DOI and official citations are documented in [`sequence_generation/proteinsolver/README.md`](file:///d:/IPDP-2/sequence_generation/proteinsolver/README.md).

### 16.2 Method-by-Method Reconciliation

| Paper Evaluation Method | What Strokach et al. Actually Did | Software / Tools Used | Output Metric Reported | IPDP-2 Status & Proposed Deviation |
| :--- | :--- | :--- | :--- | :--- |
| **A. Sequence Recovery** | Evaluated sequence identity between generated sequences and natural targets | Python / custom scripts | Percentage sequence identity | **Directly Reproduced** in Stage 1 `CandidateSequenceEvaluator` |
| **B. Native Model Log-Likelihood** | Evaluated average residue log-probability of target structures under model | PyTorch (`ProteinNet`) | Pseudo-perplexity & log-prob | **Directly Reproduced** in Stage 1 (preserved natively) |
| **C. Rosetta Scoring** | Scored designs using Rosetta macromolecular modeling suite | Rosetta (`score_jd2`, `FastRelax`) | Rosetta Energy Units (REU) | **Adapted as Optional Stage 5** (requires external license) |
| **D. Molecular Dynamics** | 100-ns explicit-solvent simulations on serum albumin designs | OpenMM / AMBER (AMBER14SB) | Trajectory $C_\alpha$ RMSD (< 2.5 Å plateau) | **Adapted as Optional Stage 6** (shorter 5–10 ns screening on CPU/GPU) |
| **E. Circular Dichroism** | In vitro far-UV CD spectroscopy on synthesized designs | Physical spectrophotometer | MRE vs wavelength (200–250 nm), $\alpha$-helical minima | **Adapted as Stage 7 Upload Interface** (physical data upload only) |
| **F. Modern 3D Fold Prediction (ESMFold/AF2)** | *Not in 2020 paper* (predates AlphaFold2 and ESMFold) | N/A (Method did not exist in 2020) | N/A | **Additional Method Introduced by IPDP-2** in Stage 3 |
| **G. Length-Independent TM-score** | Used primarily for general benchmark comparison | TM-align | TM-score ($0.0 - 1.0$) | **Additional Method Introduced by IPDP-2** in Stage 4 |

---

## 17. Feasibility Classification of Proposed Features

Every candidate evaluation feature is classified into one of four feasibility tiers based on actual hardware and dependency availability:

```
[FEASIBILITY TIERS]
├── Tier A: Core Features (Feasible immediately with existing dependencies)
├── Tier B: Optional Features (Feasible with standard lightweight libraries/APIs)
├── Tier C: Advanced Research Features (Computationally heavy; requires GPU/cluster)
└── Tier D: Blocked / Prohibited Features (Permanently excluded or missing prerequisites)
```

### Classification Breakdown:

| Feature | Category | Contributed Metric | Required Inputs | Required Tools | Hardware / Dependency Availability |
| :--- | :---: | :--- | :--- | :--- | :---: |
| **Sequence Validation & Hygiene** | **Core (A)** | Validity flag, length check | Candidate sequence | Built-in Python string tools | **Available Immediately** |
| **Mutation Mapping & Identity** | **Core (A)** | Substitutions, % Identity, PDB numbering | Candidate + Target sequence + ResidueMapping | Built-in Python / Biopython | **Available Immediately** |
| **Amino Acid Composition** | **Core (A)** | AA frequencies, ensemble diversity | Candidate sequences | `Bio.SeqUtils.ProtParam` | **Available Immediately** |
| **Physicochemical Properties** | **Core (A)** | MW, GRAVY, pI, Instability Index | Candidate sequence | `Bio.SeqUtils.ProtParam` | **Available Immediately** |
| **Kabsch C-alpha Superimposition & RMSD** | **Core (A)** | Aligned RMSD (Å) | Candidate PDB + Target PDB | `Bio.PDB.Superimposer` | **Available Immediately** |
| **Length-Independent TM-score** | **Core (A)** | TM-score ($0.0 - 1.0$), Coverage | Superimposed coordinates | Pure Python/NumPy implementation | **Available Immediately** |
| **Native PDB Secondary Structure Extraction** | **Core (A)** | %H, %E, %C of target | Target PDB | `Bio.PDB` dihedral angles / DSSP | **Available Immediately** |
| **Export Engine (CSV, FASTA, JSON)** | **Core (A)** | Downloadable records | `CandidateEvaluationRecord` | Python standard library | **Available Immediately** |
| **Experimental CD Upload & Visualizer** | **Optional (B)** | Experimental curve overlay | User CSV spectrum file | Pydantic + Plotly | **Available Immediately** |
| **Pareto Multi-Objective Ranking** | **Optional (B)** | Non-dominated fronts | Candidate evaluation records | Pure Python Pareto sorter | **Available Immediately** |
| **Secondary Structure Prediction (PSIPRED)** | **Optional (B)** | Predicted %H, %E, %C, Q3 | Candidate sequence | Remote UCL REST API | Requires internet connection |
| **3D Fold Prediction (ESMFold/AF2)** | **Advanced (C)** | Predicted 3D PDB, pLDDT, pTM | Candidate sequence | Remote Colab/HuggingFace API or GPU | Infeasible locally on 16GB CPU; requires remote GPU |
| **MODELLER Structure Refinement** | **Advanced (C)** | molpdf, DOPE, GA341 | Target PDB + Sequence | MODELLER (needs license key) | Requires external license key |
| **Rosetta Energy Scoring (REU)** | **Advanced (C)** | Total REU, component energies | Predicted PDB | PyRosetta (needs license key) | Requires external license key |
| **Molecular Dynamics Simulation** | **Advanced (C)** | Trajectory RMSD, RMSF, Rg | Solvated PDB | GROMACS / AMBER / OpenMM | Strictly requires CUDA GPU |
| **RaSP Mutation Stability Prediction** | **Prohibited (D)** | $\Delta\Delta G$ mutation stability | N/A | RaSP | **PERMANENTLY EXCLUDED** |

---

## 18. Scientific Invariants & Failure-Isolation Principles

1. **Non-Averaging of Model Likelihoods:** The pseudo-perplexity of ProteinSolver, negative log-likelihood of ProteinMPNN, and log-likelihood of ESM-IF1 must remain in separate model-specific fields.
2. **Computational vs Experimental Separation:** Computational predictions must never be presented as physical experimental measurements.
3. **Explicit Missing-Data Handling:** If an optional tool (e.g. structure prediction, PSIPRED, MODELLER) fails or is skipped, its metrics are stored as `None` with `status="unavailable"`. Missing values are **never substituted with zero**.
4. **Resilient Decoupling:** A failure in structure prediction does not invalidate sequence validation, mutation mapping, or physicochemical evaluation.

---

## 19. Staged Implementation Roadmap (Phase 6B through 6I)

```
[Phase 6A: Architecture Planning] (CURRENT — COMPLETE)
       │
       ▼
[Phase 6B: Core Sequence Evaluation & Physicochemical Profiling]
       │  - CandidateSequenceEvaluator (Validation, Identity, Mutation Mapping)
       │  - PhysicochemicalMetrics (MW, GRAVY, pI, Instability Index via ProtParam)
       │  - Integration into CandidateRecord schema
       │
       ▼
[Phase 6C: Structural Comparison Engine & Target SS Extraction]
       │  - Bio.PDB.Superimposer Kabsch RMSD calculation
       │  - Length-independent TM-score calculation
       │  - Target PDB secondary structure extraction (DSSP/dihedral angles)
       │
       ▼
[Phase 6D: 3D Structure Prediction Adapter Interface]
       │  - StructurePredictionAdapter abstract contract
       │  - Asynchronous remote API adapter (ESMFold / ColabFold)
       │  - Local template-based fallback adapter for CPU testing
       │
       ▼
[Phase 6E: Candidate Ranking & Pareto Multi-Objective Optimization]
       │  - Non-dominated sorting algorithm across independent axes
       │  - Pareto front assignment (Front 1, 2, ...)
       │
       ▼
[Phase 6F: Experimental CD Ingestion & Data Management]
       │  - ExperimentalCDRecord schema, upload endpoint, and parsing
       │
       ▼
[Phase 6G: Advanced Quality Assessment & MD (Optional Research Modules)]
       │  - Optional MODELLER adapter (with user license gating)
       │  - Optional Rosetta / OpenMM MD adapters
       │
       ▼
[Phase 6H: FastAPI Backend Evaluation Services & Endpoints]
       │  - Evaluation orchestrator, background tasks, and REST routes
       │
       ▼
[Phase 6I: Frontend Research Dashboard & Export Engine]
          - React/Vite dashboard, Mol* 3D viewer, Plotly charts, CSV/JSON/PDF exports
```

---

## 20. Final Feasibility Decision & Recommendations

### Summary Decisions:
1. **Realistically Implementable First (Phase 6B):** Sequence validation, mutation mapping, reference identity, amino acid composition, and physicochemical properties (MW, GRAVY, pI, Instability Index via `Bio.SeqUtils.ProtParam`). These require zero new packages, run in milliseconds on CPU, and are 100% reliable.
2. **Requires Remote Compute:** 3D structure prediction (ESMFold / AlphaFold2) cannot execute reliably on the local 16 GB CPU workstation without triggering OOM crashes. It should be architected with an asynchronous remote worker adapter.
3. **Requires External Licenses:** MODELLER and Rosetta are viable only as optional plug-ins when user-supplied license keys are present.
4. **Requires CUDA GPU:** Explicit-solvent Molecular Dynamics (100 ns) is strictly infeasible on the local CPU and must remain an advanced optional extension.
5. **Immediate Next Step:**  
   **Recommend proceeding to Phase 6B: Candidate Sequence Evaluation & Physicochemical Profiling.**
