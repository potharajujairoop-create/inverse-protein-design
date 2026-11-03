# ProteinMPNN Generation Adapter

## 1. Overview & Research Citation

This module integrates the pretrained **ProteinMPNN** model developed by Justas Dauparas, Ivan Anishchenko, Nathaniel Bennett, Hua Bai, Robert J. Ragotte, Lukas F. Milles, et al.

- **Paper**: Dauparas et al. (2022), *"Robust deep learning–based protein sequence design using ProteinMPNN"*, **Science**, 378(6615), 49–56. DOI: [10.1126/science.add2187](https://doi.org/10.1126/science.add2187)
- **Official GitHub Repository**: [https://github.com/dauparas/ProteinMPNN](https://github.com/dauparas/ProteinMPNN)
- **License**: MIT License (Copyright 2022 Justas Dauparas)

---

## 2. Official Architecture Breakdown

ProteinMPNN is an invariant deep graph neural network with an **Encoder-Decoder** architecture conditioned on continuous 3D backbone coordinate frames:

1. **Backbone Geometric Featurization (`ProteinFeatures`)**:
   - Operates on coordinates $X \in \mathbb{R}^{B \times L \times 4 \times 3}$ ($N, C_\alpha, C, O$).
   - Mathematically constructs virtual $C_\beta$ via backbone vector cross-products.
   - Computes 25 pairwise distance sets across all atom pairs in $\{N, C_\alpha, C, O, C_\beta\}$ using 16 Gaussian Radial Basis Function (RBF) kernels spaced between 2.0 Å and 22.0 Å ($25 \times 16 = 400$ dimensions).
   - Encodes relative residue sequence separation $(j - i)$ and chain boundary indicators into 16 sinusoidal positional encodings.
   - Projects combined $416$-dimensional edge features through `Linear(416, 128)` and `LayerNorm(128)`.
2. **Encoder (`EncLayer`)**:
   - 3 message-passing layers over a directed $K=48$ nearest-neighbor contact graph.
   - Concatenates source node, target node, and edge features ($128 \times 3 = 384$ channels) into a 2-layer MLP with GELU activations and LayerNorm.
   - Aggregates messages via `mean` reduction, followed by a `PositionWiseFeedForward` MLP ($128 \to 256 \to 128$) with residual connections.
3. **Decoder (`DecLayer`)**:
   - 3 autoregressive message-passing layers.
   - Conditions on sequence tokens preceding the current position in the assigned decoding order via learned embedding $W_s \in \mathbb{R}^{21 \times 128}$.
   - Applies causal masking to prevent information leakage while leveraging full structural context from the encoder.
4. **Decoding Order & Sampling Mechanics**:
   - A random noise tensor `randn` $\in \mathbb{R}^{B \times L}$ establishes the causal decoding order (`torch.argsort(randn, dim=-1)`).
   - Logits are scaled by temperature: $\text{logits} / \text{temperature}$.
   - Supports stochastic multinomial sampling (`torch.multinomial`) or greedy argmax (`map`).
   - Alphabet: 21 characters (`ACDEFGHIKLMNPQRSTVWYX`), with generation strictly restricted to the 20 canonical amino acids.
5. **Scoring Method**:
   - Negative Log-Likelihood (NLL) per residue:
     $$\text{score} = \frac{\sum \text{NLLLoss}(\text{log\_probs}, S) \cdot \text{mask}}{\sum \text{mask}}$$
   - Sequence recovery rate against the native sequence.

---

## 3. Adapter Design

```
sequence_generation/proteinmpnn/
├── __init__.py                # Package interface exports
├── config.py                  # ProteinMPNNConfig Pydantic model
├── models.py                  # Internal tensor models & ProteinMPNNInferenceResult
├── model.py                   # Official ProteinMPNN, ProteinFeatures, Enc/DecLayer
├── model_loader.py            # Checkpoint loader & parameter integrity verifier
├── input_converter.py         # Transforms ProcessedStructureResult -> ProteinMPNN tensors
├── inference.py               # Sampling engine & NLL scoring
├── candidate_converter.py     # Maps outputs to unified CandidateRecord schema
├── adapter.py                 # High-level ProteinMPNNAdapter facade
├── exceptions.py              # Custom typed exception hierarchy
└── README.md                  # Comprehensive documentation (this document)
```

---

## 4. Input Tensor Format

Conditioned on Phase 2 `ProcessedStructureResult`:
- **`X`** ($[1, L, 4, 3]$, `float32`): $N, C_\alpha, C, O$ Cartesian coordinates in Ångströms.
- **`mask`** ($[1, L]$, `float32`): 1.0 for valid residues with finite coordinates, 0.0 for missing atoms.
- **`S`** ($[1, L]$, `int64`): Native sequence mapped to alphabetical indices via `ACDEFGHIKLMNPQRSTVWYX`.
- **`chain_M`** ($[1, L]$, `float32`): 1.0 for positions to redesign, 0.0 for fixed positions.
- **`residue_idx`** ($[1, L]$, `int64`): PDB residue sequence numbers preserving numbering gaps and adding $+100$ offset across chain breaks.
- **`chain_encoding_all`** ($[1, L]$, `int64`): Integer chain identifiers (1-indexed).

---

## 5. Configuration: `ProteinMPNNConfig`

| Parameter | Type | Default | Description |
|---|---|---|---|
| `checkpoint_path` | `str` | `None` | Path to official `.pt` checkpoint file |
| `model_name` | `str` | `"v_48_020"` | Model identifier (`"v_48_020"`, `"v_48_002"`, `"v_48_010"`, `"v_48_030"`) |
| `device` | `str` | `"cpu"` | Compute device (`"cpu"` or `"cuda"`) |
| `temperature` | `float` | `1.0` | Softmax temperature for autoregressive sampling |
| `sampling_strategy` | `str` | `"stochastic"` | Sampling mode: `"stochastic"` (multinomial) or `"map"` (greedy argmax) |
| `num_sequences` | `int` | `10` | Number of candidate sequences to sample |
| `random_seed` | `int` | `42` | Random seed for reproducible decoding order |
| `use_mock` | `bool` | `False` | Deterministic mock generator flag for testing without checkpoints |
| `hidden_dim` | `int` | `128` | Model hidden dimension |
| `k_neighbors` | `int` | `48` | Number of nearest neighbors in contact graph |
| `ca_only` | `bool` | `False` | Set True for Cα-only models |

---

## 6. Usage Instructions

### 6.1 Fast Mock Mode (Offline Development & Testing)

```python
from input_processing.preprocessing import process_target_pdb
from sequence_generation.proteinmpnn import ProteinMPNNAdapter, ProteinMPNNConfig

# 1. Parse and validate structure (Phase 2)
structure_result = process_target_pdb("sample_data/1L2Y.pdb", selected_chain_id="A")

# 2. Configure adapter for mock execution
config = ProteinMPNNConfig(use_mock=True, num_sequences=3, temperature=0.1)
adapter = ProteinMPNNAdapter(config)

# 3. Generate candidate sequences
candidates = adapter.generate_candidates(structure_result)

for cand in candidates:
    print(f"Candidate ID: {cand.candidate_id}")
    print(f"Sequence:     {cand.sequence}")
    print(f"Length:       {cand.sequence_length}")
    print(f"NLL Score:    {cand.model_scores['proteinmpnn']}")
    print(f"Is Mock:      {cand.generation_provenance[0].generation_parameters['is_mock']}")
```

### 6.2 Pretrained Execution (Phase 3B.3 Real CPU Inference)

#### Official Checkpoint Details
- **Filename**: `v_48_020.pt` (Vanilla full-backbone model, $K=48$ neighbors, noise level 0.20 Å)
- **Official Source**: `https://raw.githubusercontent.com/dauparas/ProteinMPNN/main/vanilla_model_weights/v_48_020.pt`
- **Destination Path**: `sequence_generation/proteinmpnn/checkpoints/v_48_020.pt`
- **File Size**: 6,681,301 bytes (~6.37 MB)
- **SHA-256 Checksum**: `c9cb4a671d79604111231f8dbfc7c590e06f1197453b7a6854ac6661a642f5bd`
- **Git Ignore**: Directory `sequence_generation/proteinmpnn/checkpoints/` and `*.pt` files are strictly excluded from version control via `.gitignore`.

#### Python Execution Example

```python
from input_processing.preprocessing import process_target_pdb
from sequence_generation.proteinmpnn import ProteinMPNNAdapter, ProteinMPNNConfig

# 1. Parse and validate structure (Phase 2)
structure_result = process_target_pdb("sample_data/1L2Y.pdb", selected_chain_id="A")

# 2. Configure adapter for real pretrained CPU execution
config = ProteinMPNNConfig(
    checkpoint_path="sequence_generation/proteinmpnn/checkpoints/v_48_020.pt",
    device="cpu",
    use_mock=False,
    num_sequences=5,
    temperature=0.1,
    sampling_strategy="stochastic",
    random_seed=42,
)

# 3. Instantiate adapter and generate candidate sequences
adapter = ProteinMPNNAdapter(config)
candidates = adapter.generate_candidates(structure_result)

for cand in candidates:
    prov = cand.generation_provenance[0]
    print(f"Candidate ID: {cand.candidate_id}")
    print(f"Sequence:     {cand.sequence}")
    print(f"Length:       {cand.sequence_length}")
    print(f"NLL Score:    {prov.raw_score:.4f}")
    print(f"Is Mock:      {prov.generation_parameters['is_mock']}")
```

#### Real CPU Performance Benchmarks (Trp-cage 1L2Y, 20 AA)
- **Model Load Time**: ~1.00 s (deserializing 118 tensors, 1,660,485 parameters into CPU memory)
- **Generation Time (5 candidates)**: ~0.75 - 0.80 s
- **Per-Candidate Latency**: ~0.15 - 0.16 s / candidate
- **Peak Process Memory**: ~12.71 MB trace allocation

---

## 7. Score Interpretation

1. **Negative Log-Likelihood (NLL) Loss (`raw_score`)**:
   - Represents the cross-entropy loss between the generated amino acid distribution and the sampled tokens conditioned on the backbone.
   - Values typically range from ~0.8 to ~2.5 for well-behaved natural folds.
   - **Lower scores indicate higher sequence compatibility with the 3D backbone.**
   - *Scientific Note*: NLL loss measures structural compatibility; it is not a direct assay of experimental thermostability, expression, or solubility.
2. **Sequence Recovery Rate**:
   - Fraction of designed residues matching the native protein sequence.

---

## 8. Known Limitations

1. **Full Backbone Atom Requirement**: Vanilla ProteinMPNN requires $N, C_\alpha, C, O$. Incomplete structures must use the `ca_only=True` model variant.
2. **Monomeric Focus**: The initial release processes single-chain structures. Multi-chain complex interface design requires specifying multiple chain masks.
