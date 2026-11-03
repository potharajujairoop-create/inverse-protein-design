# PROJECT PLAN: Comparative and Discriminator-Guided Inverse Protein Design

## 1. Executive Summary & Scientific Purpose

The goal of this project is to develop a scientific software platform that performs **comparative inverse protein design** and evaluates candidate amino acid sequences designed for a user-provided target 3D protein structure.

Inverse protein design (or inverse folding) seeks to find novel amino acid sequences that fold into a predetermined backbone geometry. In therapeutic protein engineering, enzyme design, and biotechnology, solving the inverse folding problem alone is not enough: engineered proteins must also exhibit favorable biophysical developability profiles, specifically **high thermostability** (resistance to thermal denaturation) and **high aqueous solubility** (prevention of aggregation and inclusion body formation).

This project addresses these challenges through two core innovations:
1. **Systematic Multi-Model Benchmarking**: Running three independent inverse folding architectures—**ProteinSolver** (distance-graph GNN), **ProteinMPNN** (backbone-invariant MPNN), and **ESM-IF1** (autoregressive geometric Transformer)—in parallel under identical structural constraints.
2. **Discriminator-Guided Inverse Folding (DGIF)**: Integrating the cutting-edge guidance algorithm established by Zheng et al. (*Advanced Science*, 2026). DGIF dynamically modulates the autoregressive hidden states of the inverse-folding generative model *during* sequence generation via gradient feedback from auxiliary single-property discriminators.

---

## 2. Core Workflow & Pipeline Stages

The computational pipeline follows a strict, auditable multi-stage sequence:

```mermaid
flowchart TD
    A["Target PDB Upload"] --> B["PDB Parsing & Backbone Validation (input_processing)"]
    B --> C1["Path A: Ordinary Inverse Folding"]
    B --> C2["Path B: DGIF-Guided Generation"]
    
    subgraph Path_A ["Path A: Ordinary Inverse Folding (Independent & Parallel)"]
        A1["ProteinSolver Adapter\n(Contact Graph)"]
        A2["ProteinMPNN Adapter\n(Backbone Coordinates)"]
        A3["ESM-IF1 Adapter\n(Geometric Frames)"]
    end
    
    subgraph Path_B ["Path B: DGIF-Guided Generation (Zheng et al., 2026)"]
        B1["Base IF Adapter\n(ESM-IF1 Autoregressive Decoder)"]
        B2["Auxiliary Discriminator\n(Thermostability + Solubility Predictors)"]
        B3["Latent Gradient Steering\n(Decoder History State Adjustment)"]
        B1 <--> B2
        B2 --> B3
        B3 --> B4["Guided Sampling & Logit Modulation"]
    end
    
    C1 --> A1 & A2 & A3
    C2 --> Path_B
    
    A1 & A2 & A3 --> D["Candidate Merging & Sequence Validation (sequence_validation)"]
    B4 --> D
    
    D --> E["Post-Generation Property Evaluation (property_prediction)"]
    E --> F["Multi-Objective Pareto Analysis (multi_objective_optimization)"]
    F --> G["Structural Prediction of Pareto Candidates (structure_prediction)"]
    G --> H["Structural Compatibility Evaluation (structure_evaluation)"]
    H --> I["Comparative Analysis Dashboard & Final Report (reporting / frontend)"]
```

---

## 3. Detailed Stage Breakdown

### Stage 1: PDB Upload & Input Processing
- **Input**: User-provided `.pdb` file and designated chain identifier (e.g., `Chain A`).
- **Processing**:
  - Verification of PDB format and structural hierarchy.
  - Coordinate extraction for backbone atoms ($N$, $C_\alpha$, $C$, $O$).
  - Detection of missing residues, non-standard amino acids, chain breaks, and insertion codes.
  - Structural consistency check (peptide bond lengths $C_\alpha - C \approx 1.52$ Å, $C - N \approx 1.33$ Å).
- **Outputs**: Standardized internal structure payload (`ParsedStructurePayload`), containing coordinates, residue indices, original sequence, and validation flags.

### Stage 2: Pathway A — Ordinary Inverse Folding Generation
- Runs all three models independently and automatically for every job:
  - **ProteinSolver**: Builds residue distance/contact graphs (typically $C_\alpha - C_\alpha$ distance threshold $< 12$ Å), formats graph node/edge features, runs trained Graph Convolutional Network inference to sample sequences.
  - **ProteinMPNN**: Extracts rigid backbone geometries and directional unit vectors, constructs $k$-nearest neighbor graphs, generates autoregressive or unmasked sequences with configurable sampling temperature.
  - **ESM-IF1**: Constructs coordinate reference frames, utilizes invariant coordinate transformer encoder and autoregressive decoder to compute sequence conditional likelihoods and generate candidate sequences.
- **Output**: Model-specific raw candidate sequences tagged with model provenance and native logits/scores.

### Stage 3: Pathway B — DGIF-Guided Generation
- **Theoretical Basis**: Implements Zheng et al. (2026), "Discriminator-Guided Inverse Folding for Multi-Property Protein Design".
- **Base Inverse-Folding Model**: Autoregressive decoder of ESM-IF1.
- **Discriminators**: Pretrained surrogate predictors for thermostability and solubility.
- **Guidance Mechanism**:
  1. At decoding step $t$, given backbone coordinates and prefix sequence $s_{<t}$, the base decoder computes hidden state $h_t$.
  2. Auxiliary discriminators evaluate property gradients $\nabla_{h_t} \mathcal{M}_{thermo}(h_t)$ and $\nabla_{h_t} \mathcal{M}_{sol}(h_t)$.
  3. Guidance controller calculates composite perturbation $\Delta h_t = \sum_k \lambda_k \nabla_{h_t} \mathcal{M}_k(h_t)$.
  4. Hidden state is updated: $\tilde{h}_t = h_t + \Delta h_t$.
  5. Vocabulary logits are computed from $\tilde{h}_t$, and the next amino acid $s_t$ is sampled.
- **Output**: DGIF-guided candidate sequences with step-wise guidance logs.

### Stage 4: Candidate Merging, Sequence Validation & Provenance Preservation
- **Validation**: Strict verification against the 20 standard canonical amino acids (`ACDEFGHIKLMNPQRSTVWY`).
- **Deduplication**: Identical sequences generated across different models or across ordinary vs. guided runs are merged into a single unique candidate record.
- **Provenance Preservation**: The record retains full multi-source provenance:
  - List of generating models (e.g., `["proteinmpnn", "esmif1"]`).
  - Generation types (e.g., `["ordinary"]` or `["ordinary", "dgif_guided"]`).
  - Model-specific raw scores and generation hyperparameters per generation event.

### Stage 5: Post-Generation Property Profiling
- Evaluates **all** merged candidates under a uniform, standardized evaluation suite:
  - **Thermostability**: Apparent melting temperature ($T_m$) or unfolding free energy ($\Delta\Delta G$).
  - **Solubility**: General protein solubility index (e.g., Protein-Sol, SolArt, or ESM-based solubility surrogate).
- Independent from DGIF internal discriminators to prevent evaluation bias.

### Stage 6: Multi-Objective Pareto Analysis
- Normalizes property scores using z-score or min-max normalization depending on directionality.
- Computes non-dominated sorting across objectives (Thermostability $\max$, Solubility $\max$).
- Identifies the Pareto frontier and assigns Pareto ranks to candidate variants.
- Generates interactive 2D trade-off scatter plots and selection filters.

### Stage 7: Structure Prediction for Top Candidates
- Submits selected Pareto-optimal candidates and representative benchmark variants to structure prediction (AlphaFold2/ColabFold or ESMFold).
- Retrieves predicted 3D coordinates (`.pdb`) and confidence metrics (per-residue pLDDT, predicted alignment error PAE).

### Stage 8: Structural Evaluation & Compatibility Assessment
- Performs structural superimposition of predicted candidate backbones onto the original target PDB backbone.
- Calculates:
  - Root Mean Square Deviation (**RMSD**) over aligned $C_\alpha$ atoms.
  - Template Modeling score (**TM-score**).
  - Global pLDDT average.
- Stores structural evaluation metrics directly in the shared candidate record.

### Stage 9: Comparative Dashboard & Reporting
- Renders an interactive web interface displaying:
  - Target structure information & validation metrics.
  - Generation summary (ordinary vs. guided; model-wise candidate yields and sequence diversity).
  - Multi-property scatter plots with Pareto frontier highlights.
  - Aligned 3D structure viewer comparing target vs. predicted candidate folds.
  - Downloadable JSON and CSV scientific design reports.

---

## 4. Scientific Integrity & Disclaimers

1. **No Experimental Guarantees**: All computed metrics (RMSD, TM-score, $T_m$ predictions, solubility indices) are in silico estimates and must not be represented as wet-lab proof of expression, folding, stability, or enzymatic activity.
2. **Model Diversity**: Inverse-folding models are kept strictly decoupled. No shared assumptions are made regarding coordinate frames, graph cutoffs, or vocabulary encodings.
3. **Genuine Guidance vs. Post-Filtering**: DGIF explicitly intervenes during the decoding trajectory; post-hoc property filtering is never substituted for true guidance.
