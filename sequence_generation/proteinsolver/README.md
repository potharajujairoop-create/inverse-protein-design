# ProteinSolver Generation Adapter

## 1. Overview & Research Citation

This module integrates the pretrained **ProteinSolver** model developed by Alexey Strokach, David Becerra, Carles Corbi-Verge, Alan Perez-Riba, and Philip M. Kim.

- **Paper**: Strokach et al. (2020), *"Fast and Flexible Protein Design Using Deep Graph Neural Networks"*, **Cell Systems**, 11(1), 1–10. DOI: [10.1016/j.cels.2020.05.007](https://doi.org/10.1016/j.cels.2020.05.007)
- **Official GitHub Repository**: [https://github.com/ostrokach/proteinsolver](https://github.com/ostrokach/proteinsolver)
- **Official Container Registry**: `registry.gitlab.com/ostrokach/proteinsolver:v0.1.25`
- **Legacy Weights Server**: `http://models.proteinsolver.org/v0.1/` (Cloudflare HTTP 522 origin timeout)

---

## 2. Official Pretrained Checkpoint Specifications

The official model weights were packaged within the official GitLab container image `registry.gitlab.com/ostrokach/proteinsolver:v0.1.25` under Layer 13:

| Specification | Detail |
|---|---|
| **Checkpoint Filename** | `e53-s1952148-d93703104.state` |
| **Model ID** | `191f05de` |
| **Format** | PyTorch serialized `collections.OrderedDict` state dictionary |
| **Uncompressed Size** | `2,278,071 bytes` (~2.17 MB) |
| **SHA-256 Checksum** | `1e8272f05ec19041394568c949bbdbf012ee72c1595be7157c4bb0324d0b5727` |
| **Local Storage Path** | `checkpoints/proteinsolver/e53-s1952148-d93703104.state` (git-ignored) |
| **Layer Digest** | `sha256:26990f79b8306e395cfb3efa90f47e8d1b34af985ecbede5ddcd918aa2aac3ee` (163.28 MB compressed) |

---

## 3. Environment & Dependencies

The module runs on CPU with modern PyTorch and PyTorch Geometric without requiring legacy Python 3.7/3.8 environments:

- **Python**: `>= 3.10` (tested on Python 3.13.14)
- **PyTorch**: `>= 2.0.0` (tested on `2.11.0+cpu`)
- **PyTorch Geometric**: `>= 2.8.0` (`torch-geometric==2.8.1`)
- **Auxiliary Packages**: `xxhash>=4.0.0`, `numpy>=2.0.0`, `scipy>=1.15.0`, `pydantic>=2.0.0`, `biopython>=1.80`

---

## 4. Input Representation & Contact Graph Formulation

ProteinSolver frames inverse protein design as a **Constraint Satisfaction Problem (CSP)** over graph structures:
1. **Nodes ($\mathcal{V}$)**: Each amino acid position is a graph node ($i = 0, \dots, L-1$).
2. **Node Features**: Initialized to the special `MASK` token index ($20$, denoted `'-'`) for de novo design, or the native amino acid index ($0\text{--}19$) for fixed residues.
3. **Edges ($\mathcal{E}$)**: Established between pairs of residues $(i, j)$ whose $C_\alpha - C_\alpha$ Euclidean distance is within spatial cutoff $d_{\text{cutoff}} = 12.0$ Å.
4. **2-Channel Edge Attributes**:
   - Column 0: Normalized Cartesian distance = $(d_{ij} - 6.0) / 12.0$
   - Column 1: Normalized sequence separation = $(j - i) / 68.1319$
5. **No Self-Loops**: Diagonal self-edges $(i, i)$ are stripped.

---

## 5. Architecture: `ProteinNet`

Implemented in `sequence_generation/proteinsolver/proteinnet.py` to match the official 4-layer EdgeConv architecture:
- `embed_x`: `nn.Embedding(21, 128)` -> `ReLU` -> `Linear(128, 128)` -> `LayerNorm(128)`
- `embed_adj`: `Linear(2, 128)` -> `ReLU` -> `Linear(128, 128)` -> `LayerNorm(128)`
- `graph_conv_0`: `EdgeConvBatch` (MLP: `Linear(384, 256)` -> `Linear(256, 128)`) with `scatter(..., reduce='add')`
- `graph_conv`: 3 cloned `EdgeConvBatch` blocks with residual connections and `LayerNorm`
- `linear_out`: `Linear(128, 20)` output projection

All 45 parameter tensors in `e53-s1952148-d93703104.state` match with zero missing or unexpected keys.

---

## 6. CPU Inference Instructions & Usage

### 6.1 Real Pretrained Inference with Sample PDB

```python
from input_processing.preprocessing import process_target_pdb
from sequence_generation.proteinsolver import ProteinSolverAdapter, ProteinSolverConfig

# 1. Parse and validate structure (Phase 2)
# sample_data/1L2Y.pdb is a 20-residue Trp-cage benchmark structure
structure_result = process_target_pdb("sample_data/1L2Y.pdb", selected_chain_id="A")

# 2. Configure adapter for real CPU execution
config = ProteinSolverConfig(
    checkpoint_path="checkpoints/proteinsolver/e53-s1952148-d93703104.state",
    device="cpu",
    use_mock=False,
    num_candidates=5,
    temperature=1.0,
    value_selection_strategy="multinomial",
    random_seed=42
)
adapter = ProteinSolverAdapter(config)

# 3. Generate candidate sequences
candidates = adapter.generate_candidates(structure_result)

for cand in candidates:
    print(f"Candidate ID: {cand.candidate_id}")
    print(f"Sequence:     {cand.sequence}")
    print(f"Length:       {cand.sequence_length}")
    print(f"Pseudo-PPL:   {cand.model_scores['proteinsolver']}")
    prov = cand.generation_provenance[0]
    print(f"Mean log prob: {prov.generation_parameters['mean_log_prob']}")
    print(f"Is mock:      {prov.generation_parameters['is_mock']}")
```

### 6.2 Deterministic MAP Greedy Sampling

For the most confident sequence:
```python
config = ProteinSolverConfig(
    checkpoint_path="checkpoints/proteinsolver/e53-s1952148-d93703104.state",
    use_mock=False,
    num_candidates=1,
    value_selection_strategy="map"
)
adapter = ProteinSolverAdapter(config)
candidates = adapter.generate_candidates(structure_result)
```

### 6.3 Fast Mock Mode (Offline Testing)

To run unit tests or rapid pipeline mocks without checkpoints:
```python
config = ProteinSolverConfig(use_mock=True, num_candidates=3)
adapter = ProteinSolverAdapter(config)
candidates = adapter.generate_candidates(structure_result)
```

---

## 7. Candidate Generation Parameters

| Parameter | Type | Default | Description |
|---|---|---|---|
| `checkpoint_path` | `str` | `None` | Path to `e53-s1952148-d93703104.state` |
| `device` | `str` | `"cpu"` | Compute device (`"cpu"` or `"cuda"`) |
| `use_mock` | `bool` | `False` | Deterministic mock generator flag |
| `num_candidates` | `int` | `10` | Number of candidate sequences to sample |
| `temperature` | `float` | `1.0` | Softmax sampling temperature (higher = more diversity) |
| `value_selection_strategy`| `str` | `"multinomial"` | Sampling mode: `"multinomial"` (stochastic) or `"map"` (greedy argmax) |
| `cutoff_distance` | `float` | `12.0` | $C_\alpha - C_\alpha$ contact threshold in Angstroms |
| `random_position` | `bool` | `False` | If True, choose next unmasking position randomly; if False, choose by max confidence |
| `random_seed` | `int` | `42` | Random seed for reproducibility |

---

## 8. Score Interpretation

The adapter calculates candidate scores matching official ProteinSolver conventions:
1. **Mean Log Probability (`mean_log_prob`)**:
   $$\text{mean\_log\_prob} = \frac{1}{L} \sum_{i=1}^L \ln(P(s_i \mid \text{graph}, s_{<i}))$$
   Values are negative; values closer to $0$ indicate higher model confidence.
2. **Pseudo-Perplexity (`raw_score`)**:
   $$\text{pseudo\_perplexity} = \exp(-\text{mean\_log\_prob})$$
   A lower pseudo-perplexity corresponds to higher prediction certainty (ideal range: ~3.0 – 15.0 for compact folds).

---

## 9. Known Limitations

1. **Distance-Only Geometric Conditioning**: ProteinSolver conditions exclusively on $C_\alpha$ pair distances. It lacks backbone dihedral angles ($\phi, \psi, \omega$) and invariant local coordinate frames used by ProteinMPNN and ESM-IF1.
2. **Sequential Unmasking Latency on CPU**: Iterative generation requires $L$ full forward passes per candidate. For long proteins ($L > 200$), CPU inference will take several tens of seconds.
3. **Single-Chain Processing**: The pretrained network is trained on monomeric CATH domains. Multi-chain complex interfaces require per-chain decomposition or intra-chain contact subgraphs.
