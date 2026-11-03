# Phase 3B.1 – ProteinMPNN Compatibility and Architecture Audit Report

**Date:** November 2026
**Repository:** `D:\IPDP-2`
**Branch:** `feature/proteinmpnn-adapter`
**Official Repository:** [https://github.com/dauparas/ProteinMPNN](https://github.com/dauparas/ProteinMPNN)

---

## 1. Executive Summary

This report delivers the comprehensive architectural and compatibility audit of the official pretrained **ProteinMPNN** model (Dauparas et al., *Science* 2022) for integration into the comparative inverse protein design platform.

Key findings:
- **Zero Heavy Dependencies**: ProteinMPNN relies solely on pure PyTorch and NumPy. No C++ extensions, CUDA-specific bindings, or third-party graph frameworks (`torch-geometric`) are required.
- **Native CPU Support**: All core operations (coordinate featurization, multi-head neighbor aggregation, and autoregressive causal decoding) run natively on CPU devices (`torch.device("cpu")`).
- **Complete Input Alignment**: The Phase 2 `ProcessedStructureResult` schema extracts all 4 backbone atoms ($N, C_\alpha, C, O$), residue numbering, chain IDs, and gap flags needed for ProteinMPNN featurization without requiring any modifications to Phase 2.
- **Rich Checkpoint Ecosystem**: The official repository bundles multiple pretrained models directly in Git, including standard full-backbone models (`vanilla_model_weights`), $C_\alpha$-only models (`ca_model_weights`), and soluble-specialized models (`soluble_model_weights`).

---

## 2. Official Architecture Breakdown

ProteinMPNN is an invariant deep graph neural network using an **Encoder-Decoder** architecture conditioned on continuous 3D backbone coordinate frames.

```
Input Backbone Coordinates X: [B, L, 4, 3] (N, CA, C, O)
                       │
                       ▼
            ProteinFeatures (Featurization)
   ┌───────────────────┴───────────────────┐
   ▼                                       ▼
Pairwise RBF Distances (25 pairs)     Sinusoidal Positional Encodings
   └───────────────────┬───────────────────┘
                       ▼
           Initial Edge Features E: [B, L, K=48, 128]
                       │
        ┌──────────────┴──────────────┐
        ▼                             ▼
  Encoder (3 layers)            Decoder (3 layers)
  - Directed k-NN Graph (K=48)   - Autoregressive Causal Decoding
  - Node & Edge Message Passing  - Sequence Embeddings W_s(S)
  - PositionWiseFeedForward      - Random / Custom Decoding Order
        │                             │
        └──────────────┬──────────────┘
                       ▼
          Output Projection W_out: [B, L, 21]
                       │
                       ▼
         Sampled Sequence / Conditional Logits
```

### 2.1 Featurization Layer (`ProteinFeatures`)
- **Backbone Coordinates**: Operates on $X \in \mathbb{R}^{B \times L \times 4 \times 3}$, indexing:
  - $X[:, :, 0, :]$ = Nitrogen ($N$)
  - $X[:, :, 1, :]$ = Carbon-alpha ($C_\alpha$)
  - $X[:, :, 2, :]$ = Carbonyl carbon ($C$)
  - $X[:, :, 3, :]$ = Carbonyl oxygen ($O$)
- **Virtual $C_\beta$ Reconstruction**: Implemented analytically via backbone cross-product:
  $$b = C_\alpha - N, \quad c = C - C_\alpha, \quad a = b \times c$$
  $$C_\beta = -0.58273431 a + 0.56802827 b - 0.54067466 c + C_\alpha$$
- **Distance RBF Features**: Computes 25 pairwise distance sets between all combinations of $\{N, C_\alpha, C, O, C_\beta\}$ using 16 Gaussian RBF kernels spaced between 2.0 Å and 22.0 Å ($25 \times 16 = 400$ dimensions).
- **Positional & Chain Embeddings**: 16 sinusoidal features encoding residue separation $(j - i)$ and a binary indicator for intra-chain vs. inter-chain interactions ($400 + 16 = 416$ dimensions).
- **Edge Embedding**: Linear projection $416 \to 128$ followed by `LayerNorm(128)`.

### 2.2 Encoder (`EncLayer`)
- **Structure**: 3 stacked layers.
- **Message Formation**: Concatenates source node $h_i$, target node $h_j$, and edge $E_{ij}$ ($128 \times 3 = 384$ channels).
- **Processing**: 2-layer MLP ($384 \to 256 \to 128$) with GELU activations and LayerNorm.
- **Aggregation**: `mean` aggregation across the $K=48$ nearest structural neighbors.
- **Node Update**: `PositionWiseFeedForward` MLP ($128 \to 256 \to 128$) with residual connections.

### 2.3 Decoder (`DecLayer`)
- **Structure**: 3 stacked autoregressive layers.
- **Autoregressive Conditioning**: Conditioned on previous sequence tokens $S_{<t}$ in the assigned decoding order via learned embedding $W_s \in \mathbb{R}^{21 \times 128}$.
- **Causal Masking**: Ensures positions only attend to sequence tokens decoded strictly before them in the decoding order, preventing information leakage while utilizing full bidirectional structural context from the encoder.

### 2.4 Decoding Order & Sampling
- **Randomized Decoding Order**: Determined by random noise tensor `randn` $\in \mathbb{R}^{B \times L}$:
  $$\text{decoding\_order} = \text{argsort}(\text{randn}, \text{dim}=-1)$$
- **Sampling Mechanics**: At each unmasked position $t$:
  $$P(s_t \mid X, s_{<t}) = \text{Softmax}\left(\frac{\text{logits}_t}{\text{temperature}}\right)$$
  Supports stochastic multinomial sampling (`torch.multinomial`) or greedy argmax (`map`).
- **Alphabet**: 21 characters: `ACDEFGHIKLMNPQRSTVWYX` (20 canonical amino acids + `X` as mask/unknown token at index 20). Tokens for generation are strictly restricted to indices $0\text{--}19$.

---

## 3. Official Source Code Mapping

| Functionality | Official File | Responsible Class / Function |
|---|---|---|
| Main Model Architecture | `protein_mpnn_utils.py` | `class ProteinMPNN(nn.Module)` (lines 1019–1383) |
| Backbone Coordinate Featurization | `protein_mpnn_utils.py` | `class ProteinFeatures(nn.Module)` (lines 920–1018) |
| Cα-Only Featurization | `protein_mpnn_utils.py` | `class CA_ProteinFeatures(nn.Module)` (lines 739–919) |
| Positional Embeddings | `protein_mpnn_utils.py` | `class PositionalEncodings(nn.Module)` (lines 724–738) |
| Encoder Message Passing | `protein_mpnn_utils.py` | `class EncLayer(nn.Module)` (lines 623–670) |
| Decoder Message Passing | `protein_mpnn_utils.py` | `class DecLayer(nn.Module)` (lines 671–712) |
| Autoregressive Sampling Loop | `protein_mpnn_utils.py` | `ProteinMPNN.sample()` (lines 1104–1190) |
| Tied Homooligomer Sampling | `protein_mpnn_utils.py` | `ProteinMPNN.tied_sample()` (lines 1191–1291) |
| Conditional Log-Likelihood | `protein_mpnn_utils.py` | `ProteinMPNN.conditional_probs()` (lines 1292–1351) |
| Negative Log-Likelihood Scoring | `protein_mpnn_utils.py` | `def _scores(S, log_probs, mask)` (lines 39–48) |
| Sequence String Decoding | `protein_mpnn_utils.py` | `def _S_to_seq(S, mask)` (lines 49–53) |
| PDB Coordinate Parser | `protein_mpnn_utils.py` | `def parse_PDB(path_to_pdb)` (lines 139–190) |
| Tensor Batch Featurizer | `protein_mpnn_utils.py` | `def tied_featurize(...)` (lines 191–439) |
| Top-level Execution Orchestrator| `protein_mpnn_run.py` | `run(...)` (lines 1–469) |

---

## 4. Pretrained Checkpoint Specifications

The official repository bundles 11 pretrained checkpoint files across three specialized weight families:

### 4.1 Vanilla Model Weights (`vanilla_model_weights/`)
- **Architecture**: Full backbone ($N, C_\alpha, C, O$), `hidden_dim=128`, `num_layers=3`, `k_neighbors=48`.
- **Checkpoints**:
  - `v_48_002.pt` (6.68 MB) – 0.02 Å training backbone noise.
  - `v_48_010.pt` (6.68 MB) – 0.10 Å training backbone noise.
  - `v_48_020.pt` (6.68 MB) – **0.20 Å training backbone noise (Official Recommended Default)**.
  - `v_48_030.pt` (6.68 MB) – 0.30 Å training backbone noise (robust for lower-resolution models).
- **Intended Use**: General de novo sequence design on well-resolved crystallographic and cryo-EM backbones.

### 4.2 Soluble Model Weights (`soluble_model_weights/`)
- **Architecture**: Full backbone ($N, C_\alpha, C, O$), `hidden_dim=128`, `num_layers=3`, `k_neighbors=48`.
- **Checkpoints**:
  - `v_48_002.pt` (6.68 MB)
  - `v_48_010.pt` (6.68 MB)
  - `v_48_020.pt` (6.68 MB) – **Recommended for Soluble Protein Design**
  - `v_48_030.pt` (6.68 MB)
- **Intended Use**: Trained exclusively on soluble proteins (excluding transmembrane proteins listed in `excluded_PDBs.csv`). Directly aligns with our research goal for protein solubility optimization.

### 4.3 Cα-Only Model Weights (`ca_model_weights/`)
- **Architecture**: Carbon-alpha only ($C_\alpha$), `hidden_dim=128`, `num_layers=3`, `k_neighbors=48`, `ca_only=True`.
- **Checkpoints**: `v_48_002.pt`, `v_48_010.pt`, `v_48_020.pt` (6.62 MB each).
- **Intended Use**: Inverse folding when carbonyl oxygen or peptide nitrogen coordinates are missing or unrefined.

---

## 5. Input Compatibility Analysis (Phase 2 to ProteinMPNN)

Phase 2 generates `ProcessedStructureResult`. Here is the exact compatibility mapping:

| ProteinMPNN Required Input | Tensor Shape & Type | Phase 2 Source Field | Conversion Logic |
|---|---|---|---|
| Backbone Coordinates `X` | `[1, L, 4, 3]`, `float32` | `backbone_coordinates` (`N`, `CA`, `C`, `O`) | Stack coordinates into 4-atom dimension `[N, CA, C, O]`. Replace `None` / `NaN` with `0.0`. |
| Valid Coordinate Mask `mask` | `[1, L]`, `float32` | `backbone_coordinates` | `1.0` if all atoms $(N, C_\alpha, C, O)$ are finite; `0.0` if any atom is missing or non-finite. |
| Native Sequence `S` | `[1, L]`, `int64` | `extracted_sequence` | Map characters to alphabetical indices via `'ACDEFGHIKLMNPQRSTVWYX'`. |
| Design Chain Mask `chain_M` | `[1, L]`, `float32` | `selected_chain` & `fixed_positions` | `1.0` for positions to redesign; `0.0` for positions fixed to native identity. |
| Residue Indexing `residue_idx` | `[1, L]`, `int64` | `residue_mappings.pdb_resseq` | Preserves PDB residue numbering. Adds $+100$ offset across chain breaks to signal physical discontinuity. |
| Chain Encoding `chain_encoding_all`| `[1, L]`, `int64` | `selected_chain` | Integer chain index (`1, 2, ...`). In single-chain mode: all ones. |

### Does Phase 2 Require Modifications?
**No.** Phase 2 already extracts all 4 required backbone atoms, validates missing atoms, flags chain breaks, and maps residue numbering. No modifications to `input_processing/` are needed.

---

## 6. Dependency and Hardware Audit

### Current Environment Status
- **Operating System:** Windows 11
- **Python Version:** 3.13.14
- **PyTorch Version:** 2.11.0+cpu
- **NumPy Version:** 2.2.5
- **Biopython Version:** 1.88

### Audit Evaluation
- **Additional Dependencies Required:** **NONE.** ProteinMPNN relies strictly on standard PyTorch and NumPy.
- **Python 3.13 Compatibility:** Fully compatible; uses standard tensor slicing, `torch.einsum`, and standard `nn.Module` classes.
- **PyTorch 2.11 Compatibility:** Fully compatible; no deprecated APIs in the core neural network layers.
- **CPU Execution Support:** Native. No CUDA calls are hardcoded in the model architecture; passing `device = torch.device('cpu')` executes cleanly.
- **Linux-Specific Code:** None in the core neural network or featurization. (Shell scripts in `helper_scripts/` are optional conveniences; our adapter will implement pure Python converters).

---

## 7. Proposed Adapter Architecture

The adapter will be implemented under `sequence_generation/proteinmpnn/` maintaining identical modular structure and interface contracts as ProteinSolver:

```
sequence_generation/proteinmpnn/
├── __init__.py                # Package exports
├── config.py                  # ProteinMPNNConfig Pydantic model
├── models.py                  # Internal tensor models & inference result schema
├── model.py                   # Official ProteinMPNN, ProteinFeatures, EncLayer, DecLayer
├── model_loader.py            # Checkpoint loader & parameter verifier
├── input_converter.py         # Converts ProcessedStructureResult -> ProteinMPNN tensors
├── inference.py               # Autoregressive sampling engine & NLL scoring
├── candidate_converter.py     # Maps outputs to unified CandidateRecord schema
├── adapter.py                 # High-level ProteinMPNNAdapter facade
├── exceptions.py              # Custom typed exceptions
└── README.md                  # Comprehensive documentation
```

### Component Roles
1. `config.py`: Exposes `model_name` (`"v_48_020"`), `model_type` (`"vanilla"`, `"soluble"`, `"ca_only"`), `temperature`, `num_candidates`, `random_seed`, and `use_mock`.
2. `models.py`: Defines `ProteinMPNNInputTensors` and `ProteinMPNNInferenceResult`.
3. `model.py`: Embeds the official neural network classes (`ProteinMPNN`, `ProteinFeatures`, `EncLayer`, `DecLayer`) directly in the adapter, eliminating external submodule path hacks.
4. `input_converter.py`: Builds `X`, `S`, `mask`, `chain_M`, `residue_idx`, and `chain_encoding_all` tensors from Phase 2 outputs.
5. `model_loader.py`: Resolves and loads the checkpoint onto CPU with strict state-dict verification.
6. `inference.py`: Executes `model.sample()` with temperature scaling and calculates per-residue NLL loss (`_scores`).
7. `candidate_converter.py`: Constructs standardized `CandidateRecord` instances recording full provenance (`is_mock=False`, model name, score).
8. `adapter.py`: Orchestrates end-to-end execution implementing `prepare_input` and `generate_candidates`.

---

## 8. Testing Strategy

1. **Input Conversion Unit Tests** (`test_input_converter.py`):
   - Coordinate extraction into $[1, L, 4, 3]$.
   - Correct masking of missing atoms and chain breaks.
   - PDB residue number mapping into `residue_idx`.
   - Fixed position masking (`chain_M`).
2. **Model Loading Tests** (`test_model_loader.py`):
   - Instantiation of `ProteinMPNN` in `eval()` mode on CPU.
   - Strict checkpoint loading with zero missing or unexpected keys.
   - Missing checkpoint exception handling.
3. **Inference & Sampling Tests** (`test_inference.py`):
   - Deterministic mock sampling when `use_mock=True`.
   - Temperature scaling behavior.
   - Argument validation for non-empty tensors.
4. **Candidate Conversion Tests** (`test_candidate_converter.py`):
   - Valid 20-letter amino acid sequence conversion.
   - Provenance metadata recording (`is_mock`, `model_name="proteinmpnn"`, NLL score).
5. **Real Pretrained Integration Tests** (`test_real_inference.py`):
   - Conditioned on `sample_data/1L2Y.pdb` (Trp-cage, 20 residues).
   - Generates candidate sequences using `v_48_020.pt` on CPU.
   - Verifies sequence recovery and NLL score validity.

---

## 9. Potential Technical Risks & Mitigation

| Potential Risk | Severity | Mitigation Strategy |
|---|---|---|
| Missing carbonyl oxygen ($O$) in input structures | Medium | If $O$ is missing, mark residue in `mask` or fall back to the $C_\alpha$-only model (`ca_model_weights`). |
| Multi-chain complex interface indexing | Low | Ensure `chain_labels` correctly indexes distinct chains and `residue_idx` includes $+100$ gap across boundaries. |
| Excessive memory on large structures | Low | ProteinMPNN uses $K=48$ sparse neighbor graphs rather than dense $L \times L$ adjacency, scaling linearly $O(L \cdot K)$ with protein length. |

---

## 10. Recommended Implementation Plan

1. **Phase 3B.1 (Current)**: Architecture audit, source inspection, and compatibility report (Completed).
2. **Phase 3B.2**: Implement core adapter components (`config.py`, `models.py`, `model.py`, `input_converter.py`, `model_loader.py`, `inference.py`, `candidate_converter.py`, `adapter.py`) with full mock testing (zero external downloads).
3. **Phase 3B.3**: Retrieve official checkpoint (`v_48_020.pt`), verify checksum, and execute real CPU inference against `sample_data/1L2Y.pdb`.
4. **Phase 3B.4**: Final regression testing (Phase 2 + ProteinSolver + ProteinMPNN) and Git commit/push.
