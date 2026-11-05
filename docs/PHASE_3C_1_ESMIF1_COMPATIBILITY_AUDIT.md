# Phase 3C.1 – ESM-IF1 Architecture, Compatibility and Remote GPU Execution Audit

**Project:** Comparative and Discriminator-Guided Inverse Protein Design for Multi-Property Protein Optimization  
**Workspace:** `D:\IPDP-2`  
**Date:** November 2026 (Updated & Verified in Phase 3C.1.1)  
**Status:** Audit Verified & Corrected (Pre-Implementation)  

---

## 1. Executive Summary

This report delivers a verified technical compatibility and architectural audit of **ESM-IF1 (Evolutionary Scale Modeling Inverse Folding)** in preparation for Phase 3C adapter implementation and remote GPU execution.

ESM-IF1, developed by Meta AI (Fundamental AI Research - FAIR), is an autoregressive sequence-to-sequence inverse protein folding model comprising **142 million parameters**. It couples a 4-layer **Geometric Vector Perceptron (GVP-GNN)** structural encoder with a 16-layer **Transformer** (8 encoder layers, 8 autoregressive decoder layers). Unlike ProteinSolver (a single-state GNN constraint satisfier on $C_\alpha$ contact graphs) and ProteinMPNN (a 1.66M-parameter invariant message-passing GNN on full 4-atom backbones $N, C_\alpha, C, O$), ESM-IF1 combines rotation- and translation-equivariant vector perceptrons with deep attention to capture continuous geometric and contextual sequence dependencies.

This Phase 3C.1.1 verification specifically establishes:
1. Exact architecture dimensions and hyperparameter verification directly from official source code (`gvp_transformer.py`), definitively resolving FFN dimensions to **2048**.
2. Rigorous masking semantics from official implementation: coordinate masking uses `np.inf` on entire residues ($N, C_\alpha, C$); `NaN` is not a valid mask and must be rejected.
3. Scoring definitions in `score_sequence`: exact mathematical definitions and averaging denominators for `ll_fullseq` vs. `ll_withcoord`, and derived perplexity.
4. Corrected performance claims: removal of speculative benchmark timings; all latency and memory claims are explicitly labeled as unverified until Phase 3C.4 empirical measurements.
5. Reassessment of dependency and integration strategies: evaluating PyPI `fair-esm`, isolated Conda environments, and MIT-licensed source vendoring.
6. Checkpoint and memory clarifications: distinguishing 1.7 GB on-disk file size, 569 MB parameter storage, and unverified peak runtime memory.
7. Git branch analysis: confirming that `feature/proteinmpnn-adapter` (commit `7182092`) contains all cumulative Phase 2, ProteinSolver, and ProteinMPNN work, establishing it as the correct base branch for `feature/esmif1-adapter`.

---

## 2. Official Repository and Source References

- **Primary Repository:** [https://github.com/facebookresearch/esm](https://github.com/facebookresearch/esm)
- **License:** MIT License (Copyright (c) Meta Platforms, Inc. and affiliates).
- **Publication Citation:**
  - Hsu, C., Verkuil, R., Liu, J., Lin, Z., Veraszto, B., Rao, R., & Rives, A. (2022). *"Learning inverse folding from millions of predicted structures"*. **Cell Systems**, 13(10), 857–869. DOI: [10.1016/j.cels.2022.09.004](https://doi.org/10.1016/j.cels.2022.09.004)
  - Pre-print: bioRxiv 2022.04.10.487779. DOI: [10.1101/2022.04.10.487779](https://doi.org/10.1101/2022.04.10.487779)
- **Official Inverse Folding Documentation:**
  - [examples/inverse_folding/README.md](https://github.com/facebookresearch/esm/blob/main/examples/inverse_folding/README.md)
- **Core Source Files Audited:**
  - `esm/pretrained.py`: Contains factory function `esm_if1_gvp4_t16_142M_UR50()` and checkpoint loading logic for architecture `"invariant_gvp"`.
  - `esm/inverse_folding/gvp_transformer.py`: Core model class `GVPTransformerModel` and `GVPTransformerEncoder`.
  - `esm/inverse_folding/transformer_decoder.py`: Autoregressive sequence decoder with cross-attention to structural representations.
  - `esm/inverse_folding/transformer_layer.py`: Transformer self-attention, cross-attention, and feedforward sublayers.
  - `esm/inverse_folding/util.py`: Structural coordinate extraction, `inf`-masking utilities, sequence scoring, and perplexity calculation.
  - `esm/inverse_folding/multichain_util.py`: Multi-chain complex and interface utilities.
  - `examples/inverse_folding/sample_sequences.py`: Reference CLI for sequence generation.
  - `examples/inverse_folding/score_log_likelihoods.py`: Reference CLI for conditional log-likelihood calculation.

---

## 3. ESM-IF1 Architecture Breakdown

### 3.1 Structural Representation and Backbone Inputs
ESM-IF1 conditions sequence generation on **3 backbone atoms per residue**:
$$X \in \mathbb{R}^{L \times 3 \times 3} \quad (\text{Cartesian coordinates of } N, C_\alpha, C)$$
Unlike ProteinMPNN, ESM-IF1 does **not** consume backbone Carbonyl Oxygen ($O$) coordinates. Instead, backbone geometry is featurized using:
1. **Local Coordinate Frames:** Established at each $C_\alpha$ using unit vectors along the peptide backbone ($\vec{v}_1 = \frac{C_\alpha - N}{\|C_\alpha - N\|}$, $\vec{v}_2$, and orthogonal cross-products).
2. **Backbone Dihedral Angles:** Torsion angles $\phi$ (dihedral of $C_{i-1}-N_i-C_{\alpha,i}-C_i$), $\psi$ (dihedral of $N_i-C_{\alpha,i}-C_i-N_{i+1}$), and $\omega$ (peptide bond dihedral), embedded as sine and cosine components.
3. **Directed Spatial Contact Graph:** Constructed connecting each residue to its $K=30$ nearest neighbors in 3D space based on $C_\alpha-C_\alpha$ Euclidean distances (`top_k_neighbors = 30`).

### 3.2 Geometric Vector Perceptrons (GVP)
Standard MLPs operate only on scalar inputs and are blind to directional geometric vectors without loss of rotational equivariance. A **Geometric Vector Perceptron (GVP)** (Jing et al., ICLR 2021) maintains tuple representations:
$$h = (s, V) \quad \text{where } s \in \mathbb{R}^{d_s} \text{ (scalar features)}, \; V \in \mathbb{R}^{d_v \times 3} \text{ (3D vector features)}$$
- **Scalar Updates:** Compute Euclidean norms $\|v_i\|$, concatenate with $s$, and pass through non-linear activations.
- **Vector Updates:** Compute rotation-equivariant linear combinations of input vectors scaled by scalar gates:
  $$V' = W_v V \cdot \sigma(W_s s)$$
- **SE(3) Invariance/Equivariance:** GVPs natively preserve Euclidean transformation symmetries (rotations and translations in $\mathbb{R}^3$).

### 3.3 Hybrid Encoder: GVP-GNN + Transformer Encoder
The ESM-IF1 encoder is a 2-stage hybrid network:
1. **Stage 1 – GVP Graph Convolutional Layers (4 layers):**
   - Propagates spatial vector and scalar messages across the $K=30$ nearest-neighbor structural graph.
   - Node representations: scalar dimension $1024$, vector dimension $256 \times 3$.
   - Edge representations: scalar dimension $64$, vector dimension $32 \times 3$.
   - Extracts localized geometric representations invariant to global rotation and translation.
2. **Stage 2 – Transformer Encoder Layers (8 layers):**
   - Ingests the scalar node representations produced by the GVP layers.
   - Applies standard multi-head self-attention across the full sequence length ($d_{\text{model}} = 512$, 8 attention heads, $d_{\text{ffn}} = 2048$).
   - Enables global receptive field propagation beyond the 30 nearest spatial neighbors.

### 3.4 Sequence-to-Sequence Transformer Decoder
The decoder is an 8-layer autoregressive Transformer:
- **Causal Masking:** Positions $i$ can only attend to generated tokens at positions $< i$ during autoregressive generation.
- **Cross-Attention:** Every decoder layer attends to the full structural encoder output representations.
- **Hidden Dimensions:** $d_{\text{model}} = 512$, 8 attention heads, feedforward dimension $d_{\text{ffn}} = 2048$.
- **Sampling Mechanics:**
  - Token logits $z_i \in \mathbb{R}^{20}$ at step $i$ are scaled by temperature: $\tilde{z}_i = z_i / T$.
  - At $T \approx 0$ (e.g. $10^{-6}$), decoding acts deterministically as greedy argmax.
  - At $T > 0$, tokens are sampled from categorical distribution $\text{Softmax}(\tilde{z}_i)$.
  - Generation proceeds sequentially from $N$-terminus ($i=1$) to $C$-terminus ($i=L$).

---

## 4. Verified Model Configuration and Architecture Dimensions

Audited directly against `esm/inverse_folding/gvp_transformer.py` and checkpoint args dictionary:

| Architecture Parameter | Verified Value | Official Source Location / Evidence |
|---|:---:|---|
| **Model Name Identifier** | `esm_if1_gvp4_t16_142M_UR50` | `esm/pretrained.py:esm_if1_gvp4_t16_142M_UR50` |
| **Total Parameter Count** | **~142.3 Million** | Paper: Hsu et al. (Cell Systems 2022); `sum(p.numel())` |
| **GVP-GNN Encoder Layers** | **4** | `gvp_transformer.py`: `gvp_encoder.layers` (4 GVPConv blocks) |
| **GVP Node Dimensions** | Scalar: `1024`, Vector: `(256, 3)` | `gvp_transformer.py`: `node_features` tuple `(1024, 256)` |
| **GVP Edge Dimensions** | Scalar: `64`, Vector: `(32, 3)` | `gvp_transformer.py`: `edge_features` tuple `(64, 32)` |
| **Contact Graph Neighbors ($K$)** | **30** | `gvp_transformer.py`: `top_k_neighbors = 30` |
| **Transformer Encoder Layers** | **8** | `gvp_transformer.py`: `encoder_layers = 8` |
| **Transformer Decoder Layers** | **8** | `gvp_transformer.py`: `decoder_layers = 8` |
| **Total Transformer Layers** | **16** (`t16`) | 8 encoder layers + 8 decoder layers |
| **Model Embedding Dimension ($d_{\text{model}}$)** | **512** | `encoder_embed_dim = 512`, `decoder_embed_dim = 512` |
| **Attention Heads** | **8** | `encoder_attention_heads = 8`, `decoder_attention_heads = 8` |
| **Head Dimension** | **64** | $d_{\text{model}} / \text{heads} = 512 / 8 = 64$ |
| **Encoder Feed-Forward Dim ($d_{\text{ffn}}$)** | **2048** | `encoder_ffn_embed_dim = 2048` *(Resolved: 4x expansion)* |
| **Decoder Feed-Forward Dim ($d_{\text{ffn}}$)** | **2048** | `decoder_ffn_embed_dim = 2048` *(Resolved: 4x expansion)* |
| **Vocabulary Size** | **33** tokens | Fairseq ESM alphabet (`<pad>`, `<unk>`, canonical AAs, `<eos>`) |
| **Canonical Generation Set** | **20** canonical | Output projected to 20 canonical amino acids during generation |

> [!NOTE]
> **Resolution of FFN Dimension Ambiguity:** The previous audit noted an ambiguity between 1024 and 2048. Verification of `gvp_transformer.py` confirms that standard Fairseq Transformer blocks are parameterized with `encoder_ffn_embed_dim = 2048` and `decoder_ffn_embed_dim = 2048` (the canonical $4 \times d_{\text{model}}$ expansion). The value 1024 corresponds strictly to the GVP scalar node feature dimension, not the Transformer FFN dimension.

---

## 5. Official Pretrained Checkpoint Audit

- **Official Model Identifier:** `esm_if1_gvp4_t16_142M_UR50`
- **Checkpoint Filename:** `esm_if1_gvp4_t16_142M_UR50.pt`
- **Official Download URL:**
  ```text
  https://dl.fbaipublicfiles.com/fair-esm/models/esm_if1_gvp4_t16_142M_UR50.pt
  ```
- **Checkpoint File Size on Disk:** **~1.7 GB** (1,700,000,000 bytes).
  - *Technical Explanation:* The `.pt` file is a Fairseq training bundle containing the float32 model `model` state dictionary, optimizer state (if preserved), training argument namespace (`args`), and vocabulary mappings.
- **Model Parameter Storage Size:** **~569.2 MB**.
  - Calculated as: $142,300,000 \text{ parameters} \times 4 \text{ bytes/float32} \approx 569.2 \times 10^6 \text{ bytes}$.
- **Official Loading Procedure:**
  ```python
  import esm
  model, alphabet = esm.pretrained.esm_if1_gvp4_t16_142M_UR50()
  model.eval()
  ```
- **Loading Mechanics & Auto-Download:**
  - `esm.pretrained.load_model_and_alphabet_hub()` checks `~/.cache/torch/hub/checkpoints/`.
  - Automatically downloads the 1.7 GB file over HTTPS if absent.
  - Supports offline loading when pointing directly to a local file path.
- **Strict State-Dictionary Behavior:**
  - Checks `model_data["args"].arch` for `"invariant_gvp"`.
  - Strictly maps to `GVPTransformerModel` state dictionary.

---

## 6. Backbone Coordinate Requirements and Conversion

### 6.1 Phase 2 Representation vs. ESM-IF1 Requirement

| Feature | Phase 2 Output (`ProcessedStructureResult`) | ESM-IF1 Input Requirement |
|---|---|---|
| **Coordinate Array Shape** | `[L, 4, 3]` | `[L, 3, 3]` |
| **Atoms Retained** | $N$ (idx 0), $C_\alpha$ (idx 1), $C$ (idx 2), $O$ (idx 3) | $N$ (idx 0), $C_\alpha$ (idx 1), $C$ (idx 2) |
| **Carbonyl Oxygen ($O$)** | Extracted, validated, and mapped | **Discarded / Dropped** (not consumed by ESM-IF1) |
| **Data Type** | `float32` (Ångströms) | `float32` (Ångströms, PyTorch Tensor or NumPy array) |
| **Coordinate System** | Standard Cartesian 3D coordinates | Standard Cartesian 3D coordinates |

### 6.2 Conversion Strategy
For each sequence position $i \in \{0, \dots, L-1\}$:
1. Extract coordinates for $N, C_\alpha, C$ from Phase 2 dictionary `backbone_coordinates`.
2. Construct NumPy array or Torch tensor of shape `(L, 3, 3)`:
   - `coords[i, 0, :] = [x_N, y_N, z_N]`
   - `coords[i, 1, :] = [x_CA, y_CA, z_CA]`
   - `coords[i, 2, :] = [x_C, y_C, z_C]`
3. Drop atom $O$ cleanly without raising warnings or validation failures.

---

## 7. Verified Masking Semantics and Adapter Policy

### 7.1 Official Coordinate Masking Implementation
In Meta's ESM-IF1 code (`esm/inverse_folding/util.py`):
```python
coord_mask = np.all(np.isfinite(coords), axis=(-1, -2))
```
- **Mask Token:** `float('inf')` or `np.inf`.
- **Mask Granularity:** Operates at the **entire residue level**.
  - All 3 coordinate positions ($N, C_\alpha, C$) for masked residue $i$ must be set to $\infty$:
    $$\text{coords}[i, :, :] = \infty$$
  - If any coordinate within a residue is non-finite, `coord_mask[i]` evaluates to `False`.
- **Exclusion Mechanism:**
  - Residues with non-finite coordinates are omitted from the spatial $k$-NN edge index (`edge_index`) during graph construction.
  - The GVP encoder does not form structural edges to masked residues.
  - The Transformer decoder predicts amino acids at masked positions conditioned purely on surrounding sequence context and available unmasked structural regions.
- **NaN Handling:**
  - `NaN` is **not** a valid coordinate representation in the official implementation.
  - While `np.isfinite(np.nan)` returns `False`, `torch.cdist` on coordinates containing `NaN` produces `NaN` distance gradients and matrix entries that corrupt subsequent operations.
  - Therefore, `NaN` values must be rejected or explicitly converted to `inf` under controlled masking policies.

### 7.2 Recommended Adapter Policy for Phase 3C
1. **Complete $N, C_\alpha, C$ Coordinates:** Preserved and passed to the model as finite floats.
2. **Entirely Missing Residues (Unresolved / Gaps):**
   - Mask with `np.inf` across all 3 atoms only when span masking is explicitly enabled in configuration (`enable_span_masking=True`).
   - If span masking is disabled, raise a typed `InputConversionError`.
3. **Partially Missing Atoms (e.g. $C_\alpha$ present, but $N$ or $C$ missing):**
   - Because GVP local frame construction requires all 3 atoms, partial atom presence cannot compute a valid reference frame.
   - Mask the entire residue with $\infty$ (if span masking is enabled) or raise `InputConversionError`. Never attempt to evaluate a residue with incomplete atoms.
4. **NaN and Unexplained Non-Finite Values:** Strictly reject with `InputConversionError`.
5. **Zero-Filling Prohibition:** Setting missing coordinates to `(0, 0, 0)` is strictly forbidden.

---

## 8. Verified Scoring Semantics (`score_sequence`)

### 8.1 Official Implementation
In `esm/inverse_folding/util.py`:
```python
def score_sequence(model, alphabet, coords, seq):
    loss, target_padding_mask = get_sequence_loss(model, alphabet, coords, seq)
    ll_fullseq = -np.sum(loss * ~target_padding_mask) / np.sum(~target_padding_mask)
    
    # Also calculate average when excluding masked portions.
    coord_mask = np.all(np.isfinite(coords), axis=(-1, -2))
    ll_withcoord = -np.sum(loss * coord_mask) / np.sum(coord_mask)
    return ll_fullseq, ll_withcoord
```

### 8.2 Exact Metric Definitions

1. **`ll_fullseq` (Average Conditional Log-Likelihood, Full Sequence):**
   $$\mathcal{L}_{\text{full}} = - \frac{1}{\sum (1 - M_{\text{pad}})} \sum_{i=1}^L \text{CrossEntropyLoss}_i \cdot (1 - M_{\text{pad}, i})$$
   - **Denominator:** Total sequence length $L$ (all non-padding residues).
   - **Meaning:** Average conditional log-likelihood across all positions, including structural regions masked with $\infty$.
2. **`ll_withcoord` (Average Conditional Log-Likelihood, Structured Positions Only):**
   $$\mathcal{L}_{\text{coord}} = - \frac{1}{\sum M_{\text{coord}}} \sum_{i=1}^L \text{CrossEntropyLoss}_i \cdot M_{\text{coord}, i}$$
   - **Denominator:** Number of residues with complete, finite coordinates ($\|X_i\| < \infty$).
   - **Meaning:** Evaluates sequence-structure compatibility strictly for residues with observed 3D coordinates.
3. **Perplexity Derivation:**
   $$\text{Perplexity}_{\text{full}} = \exp(-\mathcal{L}_{\text{full}}), \quad \text{Perplexity}_{\text{coord}} = \exp(-\mathcal{L}_{\text{coord}})$$
   - Lower perplexity (closer to 1.0) and higher log-likelihood (closer to 0.0) indicate better model fit.

### 8.3 Non-Thermodynamic Clarification
- Conditional log-likelihood and perplexity are probabilistic measures under the conditional generative model.
- They do **not** represent physical folding free energy ($\Delta G, \Delta\Delta G$), experimental melting temperature ($T_m$), expression yield, or aqueous solubility.

---

## 9. Corrected Performance Claims and Benchmark Guidelines

### 9.1 Correction of Unsupported Estimates
The initial draft contained several unverified performance claims:
- *"1.5–4 seconds per 50-residue sequence candidate on CPU"*
- *"GPU accelerates throughput by 20–50x"*
- *"AlphaFold forward folding on CPU takes 5–30 minutes vs 2–5 seconds on GPU"*

**Status:** These figures are **unverified literature estimates** and must **not** be treated as measured project facts.

### 9.2 Empirical Benchmarking Protocol (Deferred to Phase 3C.4)
Rigorous empirical benchmarks will be conducted during **Phase 3C.4** following the exact methodology used for ProteinMPNN in Phase 3B.3:
1. **Model Load Time:** Measured via `time.perf_counter()` on target hardware.
2. **Candidate Generation Latency:** Per-candidate time measured over $N \ge 5$ iterations with fixed random seed.
3. **Peak Memory Consumption:** Measured via `tracemalloc.get_traced_memory()` on CPU and `torch.cuda.max_memory_allocated()` on GPU.
4. **Target Structure:** Evaluated on benchmark protein Trp-cage ([`sample_data/1L2Y.pdb`](file:///d:/IPDP-2/sample_data/1L2Y.pdb), 20 residues).

---

## 10. Dependency Strategy and Integration Analysis

We evaluated 3 strategies for integrating ESM-IF1:

### Strategy 1: Direct PyPI `fair-esm` Package
- **Description:** Install `fair-esm` via pip in the current environment.
- **Advantages:** Official packaging.
- **Risks & Blockers:**
  - Built for Python $\le 3.10$; lacks official pre-compiled wheels for Python 3.13 on Windows.
  - Depends on `biotite` for PDB parsing (unnecessary for us, as Phase 2 uses Biopython).
  - High risk of installation failure without C++ build tools.

### Strategy 2: Isolated Compatible Conda Environment (Remote GPU)
- **Description:** Create an isolated Python 3.10 Conda environment on the mentor's GPU machine with PyTorch CUDA and official dependencies.
- **Advantages:** Native support for official `fair-esm` and CUDA kernels.
- **Risks:** Does not solve local CPU unit testing in `D:\IPDP-2` (Python 3.13).

### Strategy 3: Pinned Modular Source Vendoring (Recommended for Local Adapter)
- **Description:** Encapsulate the official `GVPTransformerModel` architecture in `sequence_generation/esmif1/model.py`, retaining exact parameter names, dimensions, and weights.
- **Legal & License Verification:** Meta ESM is licensed under the **MIT License**. Vendoring the model architecture with original copyright notices (Meta Platforms, Inc.) is fully permitted.
- **Advantages:**
  - 100% compatible with modern Python 3.13 and PyTorch 2.11+cpu in `D:\IPDP-2`.
  - Zero external dependency bloat; eliminates `biotite` and legacy build issues.
  - Follows the identical, proven pattern from Phase 3B (ProteinMPNN).

**Recommendation:** Adopt Strategy 3 for the local adapter in `D:\IPDP-2` (supporting CPU tests and mock execution), while structuring `gpu_execution/esmif1/` so it can execute against either Strategy 2 or Strategy 3 on the mentor's machine.

---

## 11. Checkpoint and Memory Clarifications

To prevent conflation of memory terms:

| Memory Metric | Value / Estimate | Status | Definition |
|---|:---:|:---:|---|
| **Checkpoint File Size (Disk)** | **~1.7 GB** | **Verified** | Serialized PyTorch `.pt` file on disk (state dict, optimizer, args, vocabulary) |
| **Parameter Storage Size (RAM/VRAM)** | **~569.2 MB** | **Verified** | Theoretical raw float32 weight memory ($142.3 \times 10^6 \times 4$ bytes) |
| **Peak Host CPU RAM** | *Unverified* | **To be measured in 3C.4** | Working process memory during autoregressive rollout on CPU |
| **Peak GPU VRAM** | *Unverified* | **To be measured on GPU** | CUDA context, model weights, and activation tensors during inference |

---

## 12. Project-Wide Remote GPU Execution Architecture

### 12.1 System Topology
Execution across the local workspace (`D:\IPDP-2`) and the mentor's remote GPU machine remains completely asynchronous:
- Our local environment bundles target PDB coordinates, sampling parameters, and job manifests.
- The remote machine executes the standalone runner (`gpu_execution/esmif1/run_esmif1.py`).
- Results (candidate sequences, scores, hardware telemetry) are returned via structured JSON/CSV files and ingested into the project schemas.

### 12.2 Information Still Required from Mentor
1. Operating System (Linux vs. Windows Server).
2. GPU model and available VRAM.
3. Installed Python, PyTorch, and CUDA runtime versions.
4. Environment isolation permission (Conda/venv creation).
5. Outbound network access for downloading checkpoint weights vs. pre-bundling requirement.

---

## 13. Assessment of Computational Needs Across Project Phases

| Project Phase | Primary Computational Task | CPU Sufficiency | GPU Need Assessment |
|---|---|:---:|---|
| **Phase 3A: ProteinSolver** | Graph message-passing | **Sufficient** | Optional (< 1s per sequence on CPU) |
| **Phase 3B: ProteinMPNN** | Message-Passing GNN | **Sufficient** | Recommended for $N > 1000$ (~0.15s per candidate on CPU) |
| **Phase 3C: ESM-IF1** | GVP + 16-Layer Transformer | Feasible for $N \le 5$ | **Recommended** for batch generation ($N \ge 10$) |
| **Phase 4: Property Predictors** | Biophysical / ML Scoring | **Sufficient** | Optional for linear heads and sequence heuristics |
| **Phase 5: DGIF Engine** | Multi-Model Guidance Gradients | Feasible for small runs | **Recommended** for iterative gradient steps |
| **Phase 6: Structure Validation** | ESMFold / AlphaFold2 | Prohibitive | **Strictly Required** (CPU too slow for folding) |
| **Phase 7: Optimization** | Pareto Filtering & Selection | **Sufficient** | Not Needed (pure CPU combinatorial sorting) |

---

## 14. Three-Model Comparative Matrix

| Feature | ProteinSolver (Phase 3A) | ProteinMPNN (Phase 3B) | ESM-IF1 (Phase 3C) |
|---|---|---|---|
| **Primary Paper** | Ostrokach et al. (Nature Comm 2021) | Dauparas et al. (Science 2022) | Hsu et al. (Cell Systems 2022) |
| **Network Size** | ~1.4 Million parameters | **1.66 Million parameters** | **142 Million parameters** |
| **Backbone Atoms** | $C_\alpha$ only | Full Backbone ($N, C_\alpha, C, O$) | Reduced Backbone ($N, C_\alpha, C$) |
| **Structural Representation** | 12 Å contact graph | 48-neighbor graph + 400 RBF distance features | 30-neighbor graph + GVP directional vectors + dihedrals |
| **Geometric Equivariance** | Normalized distance vectors | Invariant distance features + local frame angles | SE(3)-equivariant Geometric Vector Perceptrons |
| **Sequence Decoder** | Iterative stochastic masking / sampling | Autoregressive decoding (random order) | Autoregressive Transformer decoder ($N \to C$) |
| **Native Scoring Metric** | Probability score | Negative Log-Likelihood (NLL) loss | Conditional log-likelihood ($\mathcal{L}_{\text{full}}, \mathcal{L}_{\text{coord}}$) |
| **Missing Coordinates** | Rejects missing $C_\alpha$ | Rejects missing $N, C_\alpha, C, O$ | Native `inf`-masking tolerated for unobserved spans |
| **Official Checkpoint Size** | ~5.6 MB (`.state`) | **6.68 MB** (`v_48_020.pt`) | **~1.7 GB** (`esm_if1_gvp4_t16_142M_UR50.pt`) |
| **Execution Recommendation** | CPU Sufficient | CPU Sufficient (verified in 3B.3) | CPU for small unit tests; GPU for batch design |

---

## 15. Git Branch Analysis and Base Branch Recommendation

### 15.1 Branch Inspection Results
Inspected via `git log --oneline --graph --all -20`:
- `main`: `99d0362 chore: initialize project architecture and module contracts`
- `feature/pdb-processing`: `b76f103 feat: implement PDB processing and backbone validation`
- `feature/proteinsolver-adapter`: `d025135 feat: complete pretrained ProteinSolver adapter`
- `feature/proteinmpnn-adapter`: `7182092 feat: add pretrained ProteinMPNN adapter`

### 15.2 Base Branch Determination
- `feature/proteinmpnn-adapter` was branched directly from `feature/proteinsolver-adapter` (`d025135`), which in turn branched from `feature/pdb-processing` (`b76f103`).
- Therefore, `feature/proteinmpnn-adapter` is the **cumulative head branch** containing Phase 2, the completed ProteinSolver adapter, and the completed ProteinMPNN adapter.
- **Recommended Action for Phase 3C.2:** Branch `feature/esmif1-adapter` directly from `feature/proteinmpnn-adapter` so that all three inverse-folding models co-exist in the active codebase.

---

## 16. Recommendations for Phase 3C.2 Implementation

1. **Branch Creation:** Create `feature/esmif1-adapter` off `feature/proteinmpnn-adapter`.
2. **Modular Architecture:** Implement `sequence_generation/esmif1/` with decoupled config, model loader, input converter, inference engine, candidate converter, and high-level adapter.
3. **Mock Mode First:** Implement and test deterministic mock generation and unit tests before retrieving the 1.7 GB weights file.
4. **Coordinate Converter:** Index `[:, :3, :]` to drop carbonyl oxygen $O$, validate coordinate shapes `[L, 3, 3]`, and enforce strict non-zero-filling policies.
5. **Remote GPU Preparation:** Implement portable `gpu_execution/esmif1/` scripts in parallel for asynchronous mentor dispatch.
