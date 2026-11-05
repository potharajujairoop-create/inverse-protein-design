# ESM-IF1 Sequence Generation Adapter

## 1. Overview & Research Citation

This module integrates the **ESM-IF1 (Evolutionary Scale Modeling Inverse Folding)** model developed by Meta AI (Fundamental AI Research - FAIR).

- **Paper**: Hsu, C., Verkuil, R., Liu, J., Lin, Z., Veraszto, B., Rao, R., & Rives, A. (2022). *"Learning inverse folding from millions of predicted structures"*. **Cell Systems**, 13(10), 857–869. DOI: [10.1016/j.cels.2022.09.004](https://doi.org/10.1016/j.cels.2022.09.004)
- **Official Repository**: [https://github.com/facebookresearch/esm](https://github.com/facebookresearch/esm)
- **Pinned Official Release Tag**: `v2.0.0`
- **Immutable Commit SHA**: `0b59d87ebef95948c735b1f7aad463dc6dfa991b` (Tag object: `87d45333963df5923f29fe23a9a15cbcb6c9c71a`)
- **License**: MIT License (Copyright (c) Meta Platforms, Inc. and affiliates)
- **Official Inverse Folding Documentation**: [https://github.com/facebookresearch/esm/blob/main/examples/inverse_folding/README.md](https://github.com/facebookresearch/esm/blob/main/examples/inverse_folding/README.md)

---

## 2. Official Architecture Summary

ESM-IF1 is an autoregressive sequence-to-sequence deep neural network with a hybrid geometric graph and transformer architecture:

1. **Backbone Geometric Featurization (`[L, 3, 3]`)**:
   - Consumes 3 backbone Cartesian coordinates per residue: $N, C_\alpha, C$.
   - Backbone Carbonyl Oxygen ($O$) is **discarded / not used**.
   - Builds local coordinate reference frames at each $C_\alpha$ using backbone bond vectors.
   - Computes torsion dihedral angles ($\phi, \psi, \omega$).
   - Constructs a directed spatial contact graph connecting each residue to its $K=30$ nearest neighbors in 3D Euclidean space.
2. **GVP-GNN Geometric Encoder (4 layers)**:
   - 4 Geometric Vector Perceptron (GVP) convolutional message-passing layers.
   - Operates on scalar ($s \in \mathbb{R}^{1024}$) and vector ($V \in \mathbb{R}^{256 \times 3}$) representations.
   - Preserves $SE(3)$-invariance and rotational equivariance.
3. **Transformer Structural Encoder (8 layers)**:
   - Multi-head self-attention across the full sequence length ($d_{\text{model}} = 512$, 8 attention heads, $d_{\text{ffn}} = 2048$).
   - Propagates global sequence context beyond the spatial 30 nearest neighbors.
4. **Transformer Sequence Decoder (8 layers)**:
   - 8-layer autoregressive causal decoder with cross-attention to structural encoder representations.
   - Decodes amino acid sequence tokens left-to-right from $N$-terminus to $C$-terminus.
   - Hidden width $d_{\text{model}} = 512$, 8 attention heads, feedforward dimension $d_{\text{ffn}} = 2048$.
5. **Total Parameters**: **~142.3 Million parameters**.

---

## 3. Adapter Directory Structure

```text
sequence_generation/esmif1/
├── __init__.py                # Package exports
├── config.py                  # ESMIF1Config Pydantic model
├── exceptions.py              # Custom typed exception hierarchy
├── models.py                  # Internal tensor models, ESMIF1ModelBundle, & ESMIF1InferenceResult
├── input_converter.py         # Transforms ProcessedStructureResult [L, 4, 3] -> [L, 3, 3]
├── model_loader.py            # Lazy official loader, device validation, test double
├── inference.py               # Autoregressive sampling engine matching official API contract
├── scoring.py                 # Conditional log-likelihood & perplexity calculator
├── candidate_converter.py     # Maps outputs to unified CandidateRecord schema
├── adapter.py                 # High-level ESMIF1Adapter facade
└── README.md                  # Comprehensive module documentation
```

---

## 4. Input Coordinate Requirements and Masking Policy

Conditioned on Phase 2 `ProcessedStructureResult`:
- **Coordinate Shape**: `[L, 3, 3]` (where each residue row contains $N$, $C_\alpha$, $C$ Cartesian coordinates in Ångströms).
- **Oxygen Exclusion**: Carbonyl oxygen ($O$) from Phase 2 is dropped.
- **Coordinate Type**: The adapter supplies coordinates as a NumPy array of shape `(L, 3, 3)` (or list-like structure) matching the public `model.sample(coords, ...)` contract.
- **Missing Coordinate Semantics**:
  - Valid coordinates are checked via `coord_mask = np.all(np.isfinite(coords), axis=(-1, -2))`.
  - **Span Masking**: Entirely missing residues (all 3 atoms missing) are mapped to `np.inf` across all 3 atoms when `enable_span_masking=True`. If span masking is disabled, `InputConversionError` is raised.
  - **Partial Atoms Rejection**: If some atoms within a residue are present while others are missing (e.g. $C_\alpha$ present, $N$ missing), `InputConversionError` is raised because partial coordinates cannot define a local coordinate frame.
  - **NaN Rejection**: Floating-point `NaN` values are strictly rejected.
  - **Zero-Filling Prohibition**: Missing coordinates are never replaced with zeros.
- **Masking Mechanism in Official Model**:
  - `CoordBatchConverter` in `esm/inverse_folding/util.py` pads terminal BOS/EOS positions with `np.inf` and batch padding with `np.nan`.
  - `padding_mask = torch.isnan(coords[:, :, 0, 0])` flags padding positions.
  - `coord_mask = torch.isfinite(coords.sum(-2).sum(-1))` identifies residues with finite coordinates.
  - In structural graph featurization (`features.py` / `gvp_transformer.py`), edges involving non-finite coordinates are masked out and excluded from message passing.

---

## 5. Official Model Loader and Alphabet Integration

- **Lazy Official Loader**: Pretrained checkpoint loading is wired to `esm.pretrained.load_model_and_alphabet_local(checkpoint_path)` via lazy import. The adapter can be imported and unit tested without requiring `fair-esm` to be installed.
- **Model Bundle (`ESMIF1ModelBundle`)**: Encapsulates the loaded model and its official `alphabet` returned by the official loader. Supports tuple unpacking (`model, alphabet = bundle`).
- **Official Alphabet vs Canonical Whitelist**:
  - Model tokenization and decoding use the official alphabet returned with the model.
  - Generated output sequences are strictly validated against `CANONICAL_AMINO_ACIDS = tuple("ACDEFGHIKLMNPQRSTVWY")` to ensure biological validity.

---

## 6. Official Sampling & Scoring API Contracts

### Sampling API
- **Official Signature**: `model.sample(coords, partial_seq=None, temperature=1.0, confidence=None)`
- **Input Coordinates**: Shape `[L, 3, 3]`, atom order $N, C_\alpha, C$, NumPy ndarray or list-like.
- **Internal Processing**: `model.sample()` uses `CoordBatchConverter` internally to construct tensors.
- **Protections**: Invocations in `ESMIF1InferenceEngine` are wrapped inside `model.eval()` and `torch.no_grad()`.
- **Device Trace**:
  - **CPU**: Model and batch converter output remain on CPU.
  - **CUDA**: Model moved to CUDA. In official source, if `CoordBatchConverter` is not passed `device=device`, coordinate tensors remain on CPU, causing a device mismatch error. The adapter documents this constraint and prepares for explicit device placement.

### Scoring API
- **Official Signature**: `esm.inverse_folding.util.score_sequence(model, alphabet, coords, seq)`
- **Return Values**: `(ll_fullseq, ll_withcoord)`
  - `ll_fullseq`: Average log-likelihood across all sequence tokens ($L$).
  - `ll_withcoord`: Average log-likelihood across positions with finite coordinates.
- **Perplexity**: `exp(-LL)`
- **Defensive Boundary Policy**:
  - When all residues are masked ($\sum \text{coord\_mask} == 0$), official code executes division by zero, yielding `NaN`.
  - The adapter defends against this by assigning `ll_withcoord = -inf` and falling back to `ll_fullseq` for primary score.

---

## 7. Configuration: `ESMIF1Config`

| Parameter | Type | Default | Description |
|---|---|---|---|
| `model_name` | `str` | `"esm_if1_gvp4_t16_142M_UR50"` | Official model architecture identifier |
| `checkpoint_path` | `Optional[str]` | `None` | Path to official `.pt` checkpoint file |
| `device` | `str` | `"cpu"` | Compute device (`"cpu"` or `"cuda"`) |
| `temperature` | `float` | `1.0` | Softmax temperature for autoregressive sampling |
| `num_sequences` | `int` | `1` | Number of candidate sequences to generate |
| `random_seed` | `Optional[int]` | `42` | Random seed for reproducible generation |
| `enable_span_masking` | `bool` | `False` | Mask missing residues with `np.inf` instead of raising error |
| `score_mode` | `str` | `"withcoord"` | Primary score metric: `"withcoord"` or `"fullseq"` |
| `use_mock` | `bool` | `False` | Deterministic test double flag for testing without 1.7 GB weights |

---

## 8. Compatibility Status Table

| Feature | Official API Verified? | Adapter Implemented? | Test Type | Real Checkpoint Tested? |
|---|:---:|:---:|---|:---:|
| **Model loading** | Yes (`v2.0.0`) | Yes (`ESMIF1ModelLoader`) | Mocked & Unit Tested | No (Deferred to Phase 3C.3) |
| **Alphabet access** | Yes (`v2.0.0`) | Yes (`ESMIF1ModelBundle`) | Unit Tested | No (Deferred to Phase 3C.3) |
| **Sampling contract** | Yes (`v2.0.0`) | Yes (`ESMIF1InferenceEngine`) | Unit Tested & Contract Checked | No (Deferred to Phase 3C.3) |
| **Coordinate masking** | Yes (`v2.0.0`) | Yes (`ESMIF1InputConverter`) | Unit Tested (All cases) | No (Deferred to Phase 3C.3) |
| **Scoring semantics** | Yes (`v2.0.0`) | Yes (`ESMIF1Scoring`) | Unit Tested & Boundary Checked | No (Deferred to Phase 3C.3) |
| **CPU device handling** | Yes (`v2.0.0`) | Yes (`validate_device`) | Unit Tested | No (Deferred to Phase 3C.3) |
| **CUDA device handling** | Yes (`v2.0.0`) | Yes (Strict no-fallback) | Unit Tested (CUDA guard) | No (Deferred to Phase 3C.3) |
