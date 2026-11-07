# Phase 4A.2C.3.1.1 — ESM-IF1 Token and Sampling Contract Verification Audit

**Phase:** Phase 4A.2C.3.1.1 (Read-Only Token and Sampling Contract Verification)  
**Date:** 2026-11-07  
**Status:** Completed  
**Repository Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`  

---

## 1. Executive Summary

This read-only audit provides a rigorous, empirical verification of the token dictionary and sampling contracts governing the official ESM-IF1 model (`esm_if1_gvp4_t16_142M_UR50`) and the reference DGIF (`sample_PPLM`) implementation.

### Key Conclusions:
1. **Alphabet Token Discrepancy Resolved**:
   - The generic ESM-1b alphabet (`esm.data.Alphabet.from_architecture('ESM-1b')`) has length 33, lacks `<cath>` and `<af2>`, and defaults unknown strings to `<unk>` (index 3).
   - In contrast, the **actual ESM-IF1 model bundle** (`model.decoder.dictionary`, also returned as `alphabet` by `load_model_and_alphabet_local`) has **35 tokens** (`vocab_size = 35`).
   - Token index 0 is `<null_0>`, token index 3 is `<unk>`, token index 33 is `<cath>`, and token index 34 is `<af2>`.
   - **`<cath>` and `<unk>` are NOT the same token**: `<cath>` is index 33 (`tok_to_idx['<cath>'] == 33`), while `<unk>` is index 3 (`tok_to_idx['<unk>'] == 3`).
   - `model.decoder.embed_tokens.weight.shape` and `model.decoder.output_projection.weight.shape` are both `[35, 512]`.
2. **Sampling Contract in Reference DGIF**:
   - Neither the ESM-IF1 baseline `sample` nor the DGIF reference `sample_PPLM` applies any vocabulary masking prior to sampling.
   - Non-canonical residues (`X, B, U, Z, O, ., -`, indices 24–30) and special tokens (`<null_0>, <pad>, <eos>, <unk>, <mask`, <cath>, <af2>`) are mathematically included in the softmax distribution.
   - Decoding is strictly fixed-length: loop runs for $i \in [1, L]$ where $L$ is the backbone coordinate length. `<eos>` is never checked or sampled for early termination.
   - At step $i = 1$, `len(incremental_state) == 0`, meaning perturbation is completely skipped at step 1 in reference DGIF.
3. **Recommended Output Policy**:
   - A clear distinction is established between the reference DGIF unconstrained multinomial sampling and our project's biological requirement for canonical 20-amino-acid sequences.
   - A vocabulary mask must be provided to set non-canonical and special tokens to $-\infty$ prior to softmax.

---

## 2. Audit A — Alphabet Token Identity & Verification

### 2.1 Empirical Execution on Official ESM-IF1 Checkpoint

The following verification was executed directly on `sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt`:

```python
import esm
import torch

model, alphabet = esm.pretrained.load_model_and_alphabet_local(
    "sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt"
)
dec_dict = model.decoder.dictionary
```

### 2.2 Verified Properties of Model Dictionary (`model.decoder.dictionary`)

- `alphabet is model.decoder.dictionary`: `True`
- Total vocabulary size (`len(dec_dict.all_toks)`): **35**
- `embed_tokens` weight shape: `torch.Size([35, 512])`
- `output_projection` weight shape: `torch.Size([35, 512])`
- `prepend_toks`: `['<null_0>', '<pad>', '<eos>', '<unk>']`
- `append_toks`: `['<mask`>', '<cath>', '<af2>']`
- `cls_idx`: `3` (falls back to `unk_idx` because `<cls>` is not present in dictionary)
- `padding_idx`: `1`
- `eos_idx`: `2`
- `unk_idx`: `3`
- `mask_idx`: `32`
- Exact identity of token index 3: `'<unk>'`
- Exact identity of token index 33: `'<cath>'`
- Exact identity of token index 34: `'<af2>'`

### 2.3 Full Vocabulary Table

| Index | Token | Category |
|---|---|---|
| **0** | `<null_0>` | Special / Control |
| **1** | `<pad>` | Special / Control |
| **2** | `<eos>` | Special / Control |
| **3** | `<unk>` | Special / Unknown |
| **4** | `L` | Canonical Amino Acid |
| **5** | `A` | Canonical Amino Acid |
| **6** | `G` | Canonical Amino Acid |
| **7** | `V` | Canonical Amino Acid |
| **8** | `S` | Canonical Amino Acid |
| **9** | `E` | Canonical Amino Acid |
| **10** | `R` | Canonical Amino Acid |
| **11** | `T` | Canonical Amino Acid |
| **12** | `I` | Canonical Amino Acid |
| **13** | `D` | Canonical Amino Acid |
| **14** | `P` | Canonical Amino Acid |
| **15** | `K` | Canonical Amino Acid |
| **16** | `Q` | Canonical Amino Acid |
| **17** | `N` | Canonical Amino Acid |
| **18** | `F` | Canonical Amino Acid |
| **19** | `Y` | Canonical Amino Acid |
| **20** | `M` | Canonical Amino Acid |
| **21** | `H` | Canonical Amino Acid |
| **22** | `W` | Canonical Amino Acid |
| **23** | `C` | Canonical Amino Acid |
| **24** | `X` | Ambiguous / Non-canonical |
| **25** | `B` | Ambiguous / Non-canonical |
| **26** | `U` | Non-canonical (Sec) |
| **27** | `Z` | Ambiguous / Non-canonical |
| **28** | `O` | Non-canonical (Pyl) |
| **29** | `.` | Non-canonical / Gap |
| **30** | `-` | Non-canonical / Gap |
| **31** | `<null_1>` | Special / Unused |
| **32** | `<mask`> | Special / Mask |
| **33** | `<cath>` | Conditioning Prefix Token |
| **34** | `<af2>` | Conditioning Prefix Token |

### 2.4 Resolution of the `<cath>` vs `<unk>` Question

- **Question**: Are `<cath>` and `<unk>` actually the same token in the installed implementation?
- **Answer**: **NO. They are distinct tokens with separate indices and embeddings.**
  - `dec_dict.get_idx('<cath>') == 33`
  - `dec_dict.get_idx('<unk>') == 3`
  - `dec_dict.get_tok(33) == '<cath>'`
  - `dec_dict.get_tok(3) == '<unk>'`
  - `is_cath_equal_to_unk = (dec_dict.get_idx('<cath>') == dec_dict.get_idx('<unk>')) -> False`
- **Root Cause of Prior Ambiguity**:
  - In `fair-esm`, calling `esm.data.Alphabet.from_architecture('ESM-1b')` initializes a generic 33-token alphabet where `<cath>` is unknown; calling `get_idx('<cath>')` on that generic alphabet returned `unk_idx` (3).
  - However, the actual pretrained ESM-IF1 weights bundle (`esm_if1_gvp4_t16_142M_UR50.pt`) contains the custom 35-token alphabet with `<cath>` (33) and `<af2>` (34) explicitly defined in `append_toks` and embedded in the model weights `[35, 512]`.

---

## 3. Audit B — Reference DGIF Sampling Behavior vs Baseline Sampler

Inspected files:
- Fair-esm baseline: `esm.inverse_folding.gvp_transformer.GVPTransformerModel.sample`
- Reference DGIF: `sample_PPLM` in `dgif_audit_repo/esm/inverse_folding/gvp_transformer.py`

### 3.1 Comparison Matrix

| Property | ESM-IF1 Baseline (`sample`) | Reference DGIF (`sample_PPLM`) | Finding & Implication |
|---|---|---|---|
| **Vocabulary masking** | None | None | All 35 tokens have unmasked logits |
| **Non-canonical handling (24–30)** | Evaluated in softmax | Evaluated in softmax | Could be sampled if non-zero logit |
| **Special tokens (0–3, 31–34) in output** | Evaluated in softmax | Evaluated in softmax | Could mathematically be sampled |
| **Decoding termination** | Fixed-length loop ($1 \le i \le L$) | Fixed-length loop ($1 \le i \le L$) | Fixed length; `<eos>` does not terminate |
| **Temperature scaling** | `logits /= temperature` before softmax | `logits /= temperature` before softmax | Identical pre-softmax scaling |
| **Sampling algorithm** | `torch.multinomial(probs, 1)` | `torch.multinomial(probs, 1)` | Identical stochastic sampling |
| **Step 1 perturbation** | N/A | **Skipped** (`len(incremental_state) == 0`) | Step 1 distribution is purely unperturbed |
| **Prefix token** | Position 0 set to `<cath>` (33) | Position 0 set to `<cath>` (33) | Output sequence slices `[0, 1:]` |

### 3.2 Exact Sampling Formulation in Reference DGIF

```python
# Decoding step i (lines 378-383 in reference sample_PPLM)
incremental_state = pert_incremental_state
logits = logits[0].transpose(0, 1)
logits /= temperature
probs = F.softmax(logits, dim=-1)
if sampled_tokens[0, i] == mask_idx:
    sampled_tokens[:, i] = torch.multinomial(probs, 1).squeeze(-1)
```

Observations:
1. `logits[0].transpose(0, 1)` yields tensor of shape `[1, 35]`.
2. Temperature scaling is applied directly to logits.
3. Softmax is evaluated over all 35 vocabulary entries.
4. `torch.multinomial` samples an index in $[0, 34]$.
5. Step $i = 1$ is unperturbed because `incremental_state` is empty before the first step.

---

## 4. Audit C — Sequence-Length Contract

### 4.1 Tensor Dimensions and Indexing
1. **Decoder Input Tensor**:
   - `sampled_tokens` is allocated with shape `(1, 1 + L)` initialized to `mask_idx` (32).
   - Index 0 is populated with `self.decoder.dictionary.get_idx('<cath>')` (index 33).
   - At autoregressive step $i$ ($1 \le i \le L$), `sampled_tokens[:, :i]` is passed to `self.decoder`.
   - At step $i = 1$, the input slice has length 1 (`[<cath>]`).
   - At step $i = L$, the input slice has length $L$ (`[<cath>, y_1, y_2, ..., y_{L-1}]`).
2. **Number of Generated Tokens**:
   - The loop runs for $i = 1, \dots, L$. Exactly $L$ residue tokens are generated and assigned to `sampled_tokens[:, i]`.
3. **Conditioning Prefix Exclusion**:
   - Returned sequence tokens are obtained by `sampled_seq = sampled_tokens[0, 1:]`.
   - Token at index 0 (`<cath>`) is strictly excluded.
4. **EOS Token Exclusion**:
   - `<eos>` is never appended to the sequence.
5. **Exact Output Sequence Length**:
   - Output string is `''.join([self.decoder.dictionary.get_tok(a) for a in sampled_seq])`.
   - String length is **strictly equal to $L$** (matching coordinate backbone length).
6. **Canonical Residue Guarantee**:
   - In unmasked reference DGIF code, there is **no mathematical guarantee** against non-canonical tokens or special tokens.

---

## 5. Audit D — Recommended Output Policy

### 5.1 Token Classification for Guided Generation

| Token Category | Tokens & Indices | Allowed in Generation? | Proposed Treatment |
|---|---|---|---|
| **Canonical Amino Acids** | `L, A, G, V, S, E, R, T, I, D, P, K, Q, N, F, Y, M, H, W, C` (indices 4..23) | **YES** | Keep unmasked |
| **Input-Only Conditioning** | `<cath>` (33), `<af2>` (34) | **NO** | Mask logit to $-\infty$ |
| **Mask Token** | `<mask`> (32) | **NO** | Mask logit to $-\infty$ |
| **Special Control Tokens** | `<null_0>` (0), `<pad>` (1), `<eos>` (2), `<unk>` (3), `<null_1>` (31) | **NO** | Mask logit to $-\infty$ |
| **Ambiguous / Non-Canonical** | `X` (24), `B` (25), `U` (26), `Z` (27), `O` (28), `.` (29), `-` (30) | **NO** (biological constraint) | Mask logit to $-\infty$ |

### 5.2 Project Contract vs Original DGIF Behavior

- **Original DGIF Reference Implementation**:
  - Allowed unconstrained multinomial sampling across all 35 vocabulary indices.
  - Relied on pretrained model logits being low for invalid tokens.
- **Inverse Protein Design System (Phase 3 & Phase 4 Contract)**:
  - Phase 3 adapters (`ProteinSolver`, `ProteinMPNN`, `ESM-IF1`) and downstream evaluation require strictly canonical 20-letter amino acid sequences (`CANONICAL_AMINO_ACIDS`).
  - To prevent unexpected generation failures, `dgif_guided_generation` should support a configurable vocabulary mask (enabled by default) that sets non-canonical and special tokens to $-\infty$ before softmax.
  - This ensures 100% biological validity while preserving full fidelity to the DGIF perturbation mechanics.
