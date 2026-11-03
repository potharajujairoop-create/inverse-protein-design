# ProteinSolver Generation Adapter

## 1. Overview & Research Citation

This module integrates the pretrained **ProteinSolver** model developed by Alexey Strokach, David Becerra, Carles Corbi-Verge, Alan Perez-Riba, and Philip M. Kim.

- **Paper**: Strokach et al. (2020), *"Fast and Flexible Protein Design Using Deep Graph Neural Networks"*, **Cell Systems**, 11(1), 1–10. DOI: [10.1016/j.cels.2020.05.007](https://doi.org/10.1016/j.cels.2020.05.007)
- **Official GitHub Repository**: [https://github.com/ostrokach/proteinsolver](https://github.com/ostrokach/proteinsolver)
- **Official Weights Server**: `http://models.proteinsolver.org/v0.1/`

---

## 2. Input Representation & Contact Graph Formulation

ProteinSolver treats inverse protein design as a **Constraint Satisfaction Problem (CSP)** over graph structures:
1. **Nodes ($\mathcal{V}$)**: Each amino acid position is a graph node ($i = 0, \dots, L-1$).
2. **Node Features**: Initialized to the special `MASK` token index ($20$) for de novo design, or the native amino acid index ($0\text{--}19$) for fixed residues.
3. **Edges ($\mathcal{E}$)**: Established between any pair of residues $(i, j)$ whose $C_\alpha - C_\alpha$ Euclidean distance is within a spatial cutoff threshold (default $d_{\text{cutoff}} = 12.0$ Å).
4. **Edge Features**: Euclidean distance matrix values between connected $C_\alpha$ pairs, typically embedded via Radial Basis Functions (RBF) or edge distance bins.

Unlike coordinate-frame models (ProteinMPNN or ESM-IF1), ProteinSolver operates exclusively on **distance contact graphs** and does not require full atomic backbone frames.

---

## 3. Sequence Generation & Sampling Mechanics

In the original ProteinSolver framework, sequence generation proceeds as a Constraint Satisfaction solver:
- **Iterative Unmasking (Native CSP Strategy)**: All positions are initially masked. At each step, the GNN evaluates marginal probabilities $P(s_i \mid \text{graph})$. The position with highest confidence is sampled (via temperature-controlled Softmax) and unmasked. The process repeats iteratively until all positions are filled.
- **Parallel Sampling (Single Forward Pass)**: Simultaneously samples all masked positions in a single step. Faster, but exhibits lower sequence recovery compared to iterative unmasking.
- **Mock Generation**: When running with `use_mock=True`, the adapter deterministically generates candidate sequences matching target length and amino acid statistics without requiring checkpoint downloads.

---

## 4. Hardware, Environment & Checkpoint Requirements

| Requirement | Specification |
| :--- | :--- |
| **Python Compatibility** | Python 3.9 – 3.13 |
| **Primary Dependencies** | `torch`, `torch_geometric` (or native GNN layers), `numpy`, `scipy` |
| **Pretrained Checkpoint** | `protein_design_model.pt` (~80 MB state dict) hosted at `http://models.proteinsolver.org/v0.1/` |
| **Disk Space Needed** | ~150 MB (checkpoint + dependencies) |
| **RAM Requirements** | 4 – 8 GB system memory |
| **GPU / Acceleration** | Optional. CPU inference takes ~2–10 seconds for proteins of length $L \le 200$. GPU takes $<1$ second. |

> [!IMPORTANT]
> **Approval Restriction**: No model weights are downloaded without prior user approval. Development and unit testing run completely offline using `use_mock=True`.

---

## 5. Usage Example

```python
from sequence_generation.proteinsolver import ProteinSolverAdapter, ProteinSolverConfig
from input_processing.preprocessing import process_target_pdb

# 1. Process target structure (Phase 2)
structure_result = process_target_pdb("sample_data/my_protein.pdb", selected_chain_id="A")

# 2. Configure adapter (mock mode for safe testing)
config = ProteinSolverConfig(use_mock=True, num_candidates=5, temperature=0.2)
adapter = ProteinSolverAdapter(config)

# 3. Generate candidate sequences
candidates = adapter.generate_candidates(structure_result)

for cand in candidates:
    print(f"Candidate: {cand.candidate_id} | Length: {cand.sequence_length}")
    print(f"Sequence: {cand.sequence}")
    print(f"Score: {cand.model_scores['proteinsolver']}")
```
