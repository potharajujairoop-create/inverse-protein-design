# SYSTEM ARCHITECTURE & TECHNICAL SPECIFICATIONS

## 1. Architectural Overview

The application follows a decoupled, modular service-oriented architecture designed to handle heterogeneous computational biology models, disparate deep learning dependencies, and resource-intensive inference workloads.

```mermaid
graph TB
    subgraph UI ["Frontend Client (React + Vite)"]
        UploadView["Structure Upload & Chain Selector"]
        JobMonitor["Real-Time Execution Tracker"]
        ParetoView["Pareto Analysis & Trade-Off Plot"]
        ReportView["Comparative Scientific Report"]
    end

    subgraph API ["Backend API & Orchestration (FastAPI)"]
        Router["REST Endpoints (/api/v1)"]
        JobManager["Async Job Orchestrator & Task Queue"]
        StateManager["Run State & Candidate Repository"]
    end

    subgraph CoreServices ["Independent Processing Modules"]
        PDBModule["input_processing\nPDB Parser & Backbone Validator"]
        OrdModule["sequence_generation\nPath A: Multi-Model Inverse Folding"]
        DGIFModule["dgif_guided_generation\nPath B: Discriminator-Guided Engine"]
        ValModule["sequence_validation\nSanitization, Deduplication & Provenance"]
        PropModule["property_prediction\nPost-Generation Evaluators"]
        MOOModule["multi_objective_optimization\nPareto Non-Dominated Sorting"]
        StructPredModule["structure_prediction\nAF2 / ESMFold Pipeline"]
        StructEvalModule["structure_evaluation\nSuperimposition, RMSD & TM-Score"]
    end

    UI <--> API
    API --> CoreServices
```

---

## 2. Seven-Stage Pipeline Architecture

The IPDP-2 end-to-end workflow is structured into seven distinct, decoupled stages:

1. **Stage 1 — PDB Input and Processing:** Validates uploaded structure, selects chains, extracts canonical sequence, tracks residue mappings, and extracts backbone coordinates ($N, C_\alpha, C, O$).
2. **Stage 2 — Baseline Protein Sequence Generation:** Executes ordinary inverse-folding models (ProteinSolver, ProteinMPNN, ESM-IF1) via a common adapter interface and unified orchestrator.
3. **Stage 3 — DGIF-Guided Protein Sequence Generation:** Executes discriminator-guided autoregressive decoding with ESM-IF1, steering latent states via frozen solubility and thermostability discriminators.
4. **Stage 4 — Candidate Collection and Validation:** Aggregates generation candidates from all pathways, performs sequence sanitization, length checking, exact-string deduplication, and consolidates multi-source provenance.
5. **Stage 5 — Sequence-Level Evaluation:** Evaluates candidate sequences using valid model-specific native scores and sequence-level properties, strictly distinguishing computational predictions from experimental values.
6. **Stage 6 — Structure Prediction and Structural Evaluation:** Folds candidate sequences via dedicated structure prediction models (e.g. ESMFold/AlphaFold2) and calculates structural alignment metrics (RMSD, TM-score, confidence metrics).
7. **Stage 7 — Candidate Ranking, Visualization and Results:** Computes Pareto-optimal candidate frontiers, renders interactive web visualizations, and compiles downloadable scientific reports.

> [!NOTE]
> **Exclusion of Mutation-Level Modeling (RaSP):**
> RaSP (*Rapid Stability Prediction*) is permanently excluded from IPDP-2. The pipeline focuses on automated whole-sequence inverse folding and structural evaluation from backbone inputs. Mutation-level perturbation modeling requiring manual mutation inputs or all-atom hydrogen placement is not part of the active or planned system architecture.

---

## 3. Pathway Specifications

### Pathway A: Ordinary Inverse Folding (Independent & Parallel)

Pathway A executes three benchmark inverse-folding architectures simultaneously and independently. No assumptions about shared internal representations are made.

```mermaid
flowchart LR
    PDB["Target Backbone Coordinates (N, CA, C, O)"] --> PS_Prep["ProteinSolver Preprocessor\n- C-alpha distance matrix\n- Graph construction (<12A)\n- Node/Edge tensor formatting"]
    PDB --> MPNN_Prep["ProteinMPNN Preprocessor\n- Invariant backbone geometry\n- Relative orientation unit vectors\n- k-NN spatial graph"]
    PDB --> ESM_Prep["ESM-IF1 Preprocessor\n- Rigid coordinate frames (SE(3))\n- Dihedral backbone angles\n- Coordinate tensor normalization"]

    PS_Prep --> PS_Infer["ProteinSolver GNN Inference\n(Graph Convolutional Network)"]
    MPNN_Prep --> MPNN_Infer["ProteinMPNN Autoregressive Inference\n(Message Passing Neural Network)"]
    ESM_Prep --> ESM_Infer["ESM-IF1 Invariant Transformer\n(Geometric Autoregressive Decoder)"]

    PS_Infer --> OutA["Pathway A Candidate Pool\n(With model provenance & raw scores)"]
    MPNN_Infer --> OutA
    ESM_Infer --> OutA
```

#### Preprocessing & Representation Differences:
1. **ProteinSolver**:
   - **Representation**: Unordered graph $\mathcal{G} = (\mathcal{V}, \mathcal{E})$ where nodes represent residues and edges represent spatial proximity.
   - **Distance Metric**: Euclidean distances between $C_\alpha$ atoms below a predefined threshold (e.g., $12.0$ Å).
   - **Model Mechanics**: Graph Convolutional Networks (GCN) that predict missing/masked amino acid node labels based on edge distance features.
2. **ProteinMPNN**:
   - **Representation**: Directed geometric graph connecting each residue to its $k$-nearest neighbors (default $k=48$).
   - **Features**: Backbone dihedral angles ($\phi, \psi, \omega$), relative positional offsets, and local coordinate frames formed by $N, C_\alpha, C$.
   - **Model Mechanics**: Encoder-decoder message-passing network with autoregressive sequence generation over random or left-to-right decoding orders.
3. **ESM-IF1**:
   - **Representation**: Invariant coordinate frames representing rigid-body transformations in $SE(3)$ using backbone atom coordinates ($N, C_\alpha, C$).
   - **Features**: Coordinate-invariant geometric representations invariant to global rotations and translations.
   - **Model Mechanics**: Autoregressive GVP (Geometric Vector Perceptron) Transformer predicting sequence conditional probabilities $P(s_t \mid s_{<t}, \mathbf{X})$.

---

### Pathway B: Discriminator-Guided Inverse Folding (DGIF)

Based on the research paper **"Discriminator-Guided Inverse Folding for Multi-Property Protein Design" (Zheng et al., *Advanced Science*, 2026)**.

```mermaid
sequenceDiagram
    autonumber
    participant Dec as ESM-IF1 Autoregressive Decoder
    participant Disc as Auxiliary Discriminator (Thermo + Sol)
    participant Ctrl as Guidance Controller
    participant Sampler as Sequence Sampler

    Note over Dec,Sampler: Step t of autoregressive generation (residue t of L)
    Dec->>Dec: Compute unperturbed hidden state h_t from backbone X & prefix s_<t
    Dec->>Disc: Pass hidden state h_t (or projected representation)
    Disc->>Disc: Compute property predictions: y_thermo, y_sol
    Disc->>Ctrl: Compute gradients: ∇_{h_t} L_thermo, ∇_{h_t} L_sol
    Ctrl->>Ctrl: Scalarize gradient: Δh_t = λ_thermo * ∇ L_thermo + λ_sol * ∇ L_sol
    Ctrl->>Dec: Apply perturbation: h̃_t = h_t + Δh_t
    Dec->>Sampler: Compute logits z_t = W_out * h̃_t
    Sampler->>Sampler: Sample token s_t ~ Softmax(z_t / T)
    Sampler->>Dec: Append s_t to prefix s_<t+1 for next step
```

#### Fundamental Difference: DGIF Guidance vs. Post-Generation Filtering

| Dimension | Post-Generation Filtering / Ranking | DGIF Discriminator-Guided Generation |
| :--- | :--- | :--- |
| **Intervention Point** | After sequence decoding is 100% complete. | **During** autoregressive decoding at every token step $t$. |
| **Generative Trajectory** | Explores only standard inverse-folding distribution $P(s \mid \mathbf{X})$. | Actively perturbs decoder trajectory into rare, high-property regions of sequence space. |
| **Sampling Efficiency** | Inefficient: requires generating thousands of sequences to find rare double-positive variants. | Highly efficient: steers step-wise sampling directly toward multi-property optimal regions. |
| **Mathematical Nature** | Passive filtering: $s \sim P(s \mid \mathbf{X})$, reject if $\mathcal{M}(s) < \theta$. | Active gradient steering: $s_t \sim P(s_t \mid s_{<t}, \mathbf{X}, \nabla_h \sum \lambda_k \mathcal{M}_k)$. |
| **Training Data Requirement**| Often requires multi-annotated datasets if fine-tuning. | **Requires only independent single-property datasets** for individual discriminators. |

#### Scientific Specifications of the DGIF Module:
1. **Base Model**: Pretrained ESM-IF1 autoregressive decoder.
2. **Discriminators**:
   - **Thermostability Predictor**: Differentiable surrogate evaluating thermal stability indicators from decoder representations.
   - **Solubility Predictor**: Differentiable surrogate predicting sequence/structural solubility propensity.
3. **Gradient Guidance**: Backpropagates property gradients to dynamically adjust intermediate hidden states $h_t$ prior to linear projection into vocabulary space.
4. **Multi-Objective Formulation**:
   $$\Delta h_t = \sum_{k \in \{\text{thermo}, \text{sol}\}} \alpha_k \cdot \nabla_{h_t} \mathcal{F}_k(h_t)$$
   where $\alpha_k$ is the guidance strength weight for property $k$.

---

## 4. Shared Candidate Dataflow & Provenance Preservation

When sequences emerge from Pathway A (ordinary models) and Pathway B (DGIF), they undergo strict deduplication and merging.

```mermaid
flowchart TD
    Raw_PS["ProteinSolver: Seq A, Seq B"] --> Merge
    Raw_MPNN["ProteinMPNN: Seq A, Seq C"] --> Merge
    Raw_ESM["ESM-IF1: Seq D"] --> Merge
    Raw_DGIF["DGIF: Seq B, Seq E"] --> Merge

    subgraph MergeModule ["sequence_validation Module"]
        Merge["Deduplication Engine (MD5 / Exact String)"]
        Sanitize["Alphabet & Length Validation (20 standard AA)"]
        ProvStore["Multi-Source Provenance Consolidator"]
    end

    Merge --> Sanitize
    Sanitize --> ProvStore

    ProvStore --> SingleCandA["Candidate 'Seq A':\nsource_models: ['proteinsolver', 'proteinmpnn']\ngeneration_types: ['ordinary']\nprovenance: [{model: 'proteinsolver', score: -1.4}, {model: 'proteinmpnn', score: 0.82}]"]
    ProvStore --> SingleCandB["Candidate 'Seq B':\nsource_models: ['proteinsolver', 'dgif_guided']\ngeneration_types: ['ordinary', 'dgif_guided']\nprovenance: [{model: 'proteinsolver', score: -1.8}, {model: 'dgif_guided', guidance_params: {...}}]"]
```

---

## 5. Hardware Resource Management & Dependency Isolation

### Dependency Isolation Matrix
Due to deep learning framework version incompatibilities (e.g., PyTorch Geometric for ProteinSolver, ESM / Fairseq dependencies for ESM-IF1, and specialized CUDA versions for structure prediction), execution must be strictly isolated:

```
[System Host / Orchestration Engine]
  ├── Env 1: Base Application (FastAPI, Biopython, Pydantic, Scipy, Numpy)
  ├── Env 2: ProteinSolver (PyTorch 1.12+, PyTorch Geometric, NetworkX)
  ├── Env 3: ProteinMPNN (PyTorch, lightweight CUDA/CPU runner)
  ├── Env 4: ESM-IF1 & DGIF (PyTorch, PyTorch Geometric, ESM, BioPDB)
  └── Env 5: Structure Prediction (ColabFold / AlphaFold2 / ESMFold)
```

### Hardware Requirements & Execution Profiles

| Component | Minimum RAM | Recommended GPU | VRAM Req. | CPU Fallback Feasibility | Typical Latency |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Input Processing** | 4 GB | None (CPU only) | None | Full native support | $< 1$ second |
| **ProteinSolver** | 8 GB | NVIDIA (>= 4 GB) | 4 GB | Feasible (slower) | ~10–30s per 100 AA |
| **ProteinMPNN** | 8 GB | NVIDIA (>= 4 GB) | 4 GB | Highly feasible | ~2–5s per 100 AA |
| **ESM-IF1** | 16 GB | NVIDIA (>= 8 GB) | 8 GB | Feasible (moderately slow)| ~15–45s per 100 AA |
| **DGIF Guidance** | 16 GB | NVIDIA (>= 8 GB) | 8 GB | Feasible (gradient step adds ~2x) | ~30–90s per 100 AA |
| **Post-Gen Properties** | 8 GB | None or 4 GB | 2 GB | Full native support | ~1–5s |
| **ColabFold / AF2** | 32 GB | NVIDIA (>= 16 GB)| 16 GB | Infeasible (extreme latency) | ~2–10 min per model |
| **ESMFold (Alternative)**| 16 GB | NVIDIA (>= 12 GB)| 12 GB | Poor feasibility | ~10–30s per model |

> [!IMPORTANT]
> **GPU Approval Guardrail**: The backend enforces a hardware check before model initialization. If a model execution requires downloading checkpoints $> 100$ MB or executing GPU-bound operations, the orchestrator sets task status to `PENDING_HARDWARE_APPROVAL` and requests explicit user sign-off.
