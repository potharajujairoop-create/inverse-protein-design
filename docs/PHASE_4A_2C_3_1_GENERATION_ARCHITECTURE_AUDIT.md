# Phase 4A.2C.3.1 — DGIF-Guided Generation Architecture Audit Report

**Workspace:** `D:\IPDP-2`  
**Branch:** `feature/esmif1-adapter`  
**HEAD Commit:** `da428478be8eba1fa4070e43e169851736ee8b16`  
**Mode:** STRICT READ-ONLY ARCHITECTURE AUDIT  

---

## 1. Executive Summary

This audit establishes the exact architectural contract, tensor specifications, token conventions, cache lifecycle, and call sequences required to implement the DGIF-guided autoregressive sequence generation engine (`dgif_guided_generation/guided_generator.py`) in Phase 4A.2C.3.2.

The audit compares:
1. The official Facebook Research ESM-IF1 incremental sampling implementation (`esm/inverse_folding/gvp_transformer.py`).
2. The official DGIF reference implementation (`sample_PPLM` and `perturb_past`).
3. The audited local infrastructure developed across Phases 4A.1 through 4A.2C.2 (`KVCachePerturber`, `DGIFGuidanceObjectiveEvaluator`, `DGIFGuidanceSession`).

---

## 2. Token Vocabulary, Special Tokens, and Canonical Indices

### 2.1 Complete Token Mapping (`esm.data.Alphabet.from_architecture("ESM-1b")`)
The ESM-IF1 alphabet defines 33 vocabulary tokens (IDs 0 to 32):

| Token Category | Token Indices | Tokens | Purpose in Inverse Folding |
| :--- | :---: | :--- | :--- |
| **BOS / Prepend** | `3` | `<cath>` (mapped to `<unk>`) | Mandatory BOS token placed at index 0 of decoder inputs. |
| **Mask Token** | `32` | `<mask`> | Fills un-decoded positions $1 \dots L$ in `sampled_tokens`. |
| **Pad Token** | `1` | `<pad>` | Special token used for batch coordinate alignment. |
| **EOS Token** | `2` | `<eos>` | End-of-sequence delimiter in teacher-forcing sequences. |
| **CLS Token** | `0` | `<cls>` | Sequence classification token (unused in IF1 decoding). |
| **Null Token** | `31` | `<null_1>` | Structural placeholder. |
| **Non-Canonical** | `24..30` | `X`, `B`, `U`, `Z`, `O`, `.`, `-` | Ambiguous/special residues; prohibited in candidate output. |
| **Canonical Amino Acids** | `4..23` | **20 Standard Residues** (see below) | **Strictly valid candidate generation tokens.** |

### 2.2 Canonical Amino Acid Token Set
The 20 canonical amino acids occupy contiguous indices $4$ through $23$:
```text
 4: L (Leu)    5: A (Ala)    6: G (Gly)    7: V (Val)    8: S (Ser)
 9: E (Glu)   10: R (Arg)   11: T (Thr)   12: I (Ile)   13: D (Asp)
14: P (Pro)   15: K (Lys)   16: Q (Gln)   17: N (Asn)   18: F (Phe)
19: Y (Tyr)   20: M (Met)   21: H (His)   22: W (Trp)   23: C (Cys)
```

> [!IMPORTANT]
> **Canonical Token Masking Guarantee:**
> In baseline ESM-IF1 `model.sample()`, sampling is performed across the entire vocabulary using unmasked multinomial sampling. To satisfy the project's biological validity contract (Phase 3C/3D rules requiring exclusively canonical amino acids), the guided generator must mask all non-canonical indices ($0..3$ and $24..32$) by setting their logits to $-\infty$ prior to temperature scaling and softmax normalization:
> $$\text{logits}_{\text{masked}}[v] = \begin{cases} \text{logits}[v] & \text{if } v \in [4, 23] \\ -\infty & \text{otherwise} \end{cases}$$

---

## 3. Decoder Architecture & Autoregressive Mechanics

### 3.1 Initial Tensor Layout
Given backbone coordinates of length $L = \text{len}(\text{coords})$:
1. `CoordBatchConverter` featurizes coordinates:
   - `coords`: $[1, L+2, 3, 3]$ (includes `<cath>` and `<eos>` spatial pads)
   - `padding_mask`: $[1, L+2]$
   - `confidence`: $[1, L+2]$
2. Backbone Encoder executes **once**:
   $$\mathbf{E} = \text{model.encoder}(\text{coords}, \text{padding\_mask}, \text{confidence})$$
   $\mathbf{E}$ is an immutable dictionary holding `encoder_out` $[L+2, 1, 512]$ and padding masks. It remains constant throughout all $L$ decoding steps.
3. Input sequence token buffer `sampled_tokens` is initialized with shape $[1, 1 + L]$:
   - `sampled_tokens[0, 0] = cath_idx` ($3$)
   - `sampled_tokens[0, 1 : 1 + L] = mask_idx` ($32$)

### 3.2 Transformer Decoder Slicing & Incremental Cache
In `esm/inverse_folding/transformer_decoder.py` (lines 220–265):
- At decoding step $i \in [1, L]$, the input token slice is `sampled_tokens[:, :i]`.
- When `incremental_state` is provided:
  - The decoder self-attention layers retrieve cached keys and values for positions $0 \dots i-2$.
  - It computes the key and value for position $i-1$, concatenating it into the cache:
    $$\mathbf{K}_{\text{new}} = \left[\mathbf{K}_{\text{past}}, \, \mathbf{K}_{\text{curr}}\right] \in \mathbb{R}^{1 \times 8 \times i \times 64}$$
  - It outputs features $\mathbf{H} \in \mathbb{R}^{1 \times 1 \times 512}$ corresponding exclusively to the current decoding position $i-1$.
- `output_layer(H)` maps $[1, 1, 512] \to [1, 1, 33]$ (next-token logits for position $i$).

---

## 4. Reference DGIF `sample_PPLM` vs. Local Pipeline

### 4.1 Audited Reference Implementation (`sample_PPLM`)
Inspected from reference repository: `esm/inverse_folding/gvp_transformer.py` lines 283–391:
```python
# Initialization (lines 304-318)
sampled_tokens = torch.full((1, 1 + L), mask_idx, dtype=int)
sampled_tokens[0, 0] = cath_idx
incremental_state = dict()       # Perturbed state
init_incremental_state = dict()  # Unperturbed state

# Autoregressive Loop (lines 345-386)
for i in range(1, L + 1):
    # 1. Unperturbed reference pass
    with torch.no_grad():
        unpert_logits, _ = self.decoder(sampled_tokens[:, :i], encoder_out, incremental_state=init_incremental_state)
    
    # 2. Perturbation (skipped at i=1 because incremental_state is empty)
    if incremental_state is not None and len(incremental_state) != 0:
        pert_incremental_state = perturb_past(..., incremental_state, ...)
    else:
        pert_incremental_state = incremental_state

    # 3. Guided forward pass
    with torch.no_grad():
        logits, _ = self.decoder(sampled_tokens[:, :i], encoder_out, incremental_state=pert_incremental_state)
    
    incremental_state = pert_incremental_state
    logits = logits[0].transpose(0, 1) / temperature
    probs = F.softmax(logits, dim=-1)
    sampled_tokens[:, i] = torch.multinomial(probs, 1).squeeze(-1)
```

### 4.2 Step 1 Special Initialization Finding
> [!IMPORTANT]
> **Step 1 Has No Past Key/Values to Perturb:**
> At step $i = 1$:
> - `incremental_state` is initially empty (`len == 0`).
> - The reference code explicitly branches: `if len(incremental_state) != 0`. At step 1, this condition is **False**.
> - Therefore, **perturbation is bypassed at step 1**.
> - Both reference and guided caches execute the decoder forward on `sampled_tokens[:, :1]` (`[<cath>]`).
> - This populates both caches with key/value representations for position 0 (`<cath>`).
> - Token 1 ($y_1$) is sampled from the unperturbed initial distribution conditioned on `<cath>`.
> - At step $i = 2 \dots L$, `len(incremental_state) != 0` is **True**, and the perturbation engine is invoked.

---

## 5. Dual Decoding State & Cache Lifecycle Architecture

The generator must maintain two logically independent decoding paths:

```mermaid
sequenceDiagram
    autonumber
    participant Gen as DGIFGuidedGenerator
    participant Enc as Backbone Encoder
    participant Ref as Unperturbed Decoder (ref_cache)
    participant Pert as KV Perturber
    participant Guide as Guided Decoder (pert_cache)

    Gen->>Enc: Encode backbone coordinates (once)
    Enc-->>Gen: encoder_out [immutable]

    rect rgb(240, 245, 255)
    Note over Gen,Guide: Step 1 (i = 1): Initialization on <cath>
    Gen->>Ref: Forward [<cath>] with empty ref_cache
    Ref-->>Gen: unpert_logits_1, unpert_hidden_1 (ref_cache cached len=1)
    Gen->>Guide: Forward [<cath>] with empty pert_cache (perturbation bypassed)
    Guide-->>Gen: logits_1 (pert_cache cached len=1)
    Gen->>Gen: Sample token y_1 ~ Softmax(logits_1 / T)
    Gen->>Gen: Append y_1 -> sampled_tokens[0, 1]
    end

    rect rgb(255, 245, 240)
    Note over Gen,Guide: Steps 2 .. L (i = 2 .. L): Guided Iterative Decoding
    Gen->>Ref: Forward [<cath>, y_1..y_{i-1}] with ref_cache
    Ref-->>Gen: unpert_logits_i, unpert_hidden_i (ref_cache advances)
    Gen->>Pert: perturb_iterations(loss_fn, pert_cache, K)
    loop Iteration k = 1 .. K
        Pert->>Guide: Forward with forward_cache (cloned dict)
        Guide-->>Pert: features_k, logits_k
        Pert->>Pert: Evaluate L_total = beta*L_prop + lambda*L_kl
        Pert->>Pert: Compute autograd gradients w.r.t pert_cache self-attn
        Pert->>Pert: Apply normalized out-of-place update
    end
    Pert-->>Gen: updated pert_cache
    Gen->>Guide: Forward [<cath>, y_1..y_{i-1}] with updated pert_cache
    Guide-->>Gen: guided_logits_i, guided_hidden_i (pert_cache advances)
    Gen->>Gen: Mask non-canonical logits (keep IDs 4..23)
    Gen->>Gen: Sample token y_i ~ Softmax(masked_logits / T)
    Gen->>Gen: Append y_i -> sampled_tokens[0, i]
    end

    Gen->>Gen: Validate sequence length L and canonical characters
    Gen-->>Gen: Return DGIFGenerationResult with telemetry
```

### 5.1 Cache Ownership & Separation Rules
1. `ref_cache` and `pert_cache` are two distinct dictionaries instantiated at the start of generation.
2. `ref_cache` is strictly updated by unperturbed decoder forward calls; it is never touched by the perturber.
3. `pert_cache` is updated out-of-place by `KVCachePerturber.perturb_iterations()`.
4. At step $i$, both paths receive the identical prefix `sampled_tokens[:, :i]` and identical sampled token $y_i$.
5. During `create_iterative_loss_fn()`, `forward_cache = {k: dict(v) for k, v in active_cache.items()}` isolates active cache sequence length from incremental decoder mutations.
6. Cross-attention buffers in both caches remain identical and bitwise invariant.

---

## 6. Proposed Architecture for `DGIFGuidedGenerator`

### 6.1 Module Location
`dgif_guided_generation/guided_generator.py`

### 6.2 Data Models
1. `DGIFTokenGenerationTelemetry`:
   - `position: int` (1-based residue index $1 \dots L$)
   - `sampled_token_id: int`
   - `sampled_amino_acid: str`
   - `reference_top_token: str`
   - `reference_top_prob: float`
   - `guided_top_token: str`
   - `guided_top_prob: float`
   - `solubility_loss: Optional[float]`
   - `thermostability_loss: Optional[float]`
   - `kl_divergence: Optional[float]`
   - `total_guidance_loss: Optional[float]`
   - `num_perturbation_iterations: int`
   - `self_attn_grad_norm_avg: Optional[float]`
   - `cross_attn_invariant: bool`
2. `DGIFGenerationResult`:
   - `sequence: str` (length $L$, canonical residues only)
   - `target_structure_id: str`
   - `target_chain: str`
   - `sequence_length: int`
   - `temperature: float`
   - `random_seed: Optional[int]`
   - `property_mode: PropertyMode`
   - `objective_mode: ObjectiveMode`
   - `num_iterations: int`
   - `step_size: float`
   - `is_synthetic_predictors: bool`
   - `solubility_checkpoint_hash: Optional[str]`
   - `thermostability_checkpoint_hash: Optional[str]`
   - `esmif1_checkpoint_identifier: str`
   - `tokens_telemetry: List[DGIFTokenGenerationTelemetry]`
   - `elapsed_seconds: float`

### 6.3 Public Class & API
```python
class DGIFGuidedGenerator:
    def __init__(
        self,
        model_or_bundle: Any,
        contract: DGIFGuidanceObjectiveContract,
        alphabet: Optional[Any] = None,
        solubility_predictor: Optional[BasePropertyDiscriminator] = None,
        thermostability_predictor: Optional[BasePropertyDiscriminator] = None,
        allow_synthetic_predictors: bool = False,
    ):
        ...

    def generate(
        self,
        coords: Union[np.ndarray, torch.Tensor],
        temperature: float = 1.0,
        random_seed: Optional[int] = None,
        confidence: Optional[Union[np.ndarray, torch.Tensor]] = None,
        structure_id: str = "target",
        target_chain: str = "A",
    ) -> DGIFGenerationResult:
        ...
```

---

## 7. Known Incompatibilities & Resolved Questions

| Question / Decision | Audit Finding & Resolution |
| :--- | :--- |
| **How does decoding start?** | `sampled_tokens` shape $[1, 1+L]$. Position 0 initialized to `<cath>` (ID 3). Un-decoded positions initialized to `<mask`> (ID 32). |
| **Is step 1 perturbed?** | **No.** Past self-attention KV cache is empty at step 1 (`len == 0`). Perturbation begins at step $i=2$. |
| **When is reference computed?** | At the beginning of each step $i \in [1, L]$, `ref_cache` is evaluated with `sampled_tokens[:, :i]`. |
| **When is guidance applied?** | **Before** the current token $y_i$ is sampled. The perturbed cache is updated, guided logits are extracted, and token $y_i$ is sampled from the guided distribution. |
| **How is sequence length determined?** | Exactly $L = \text{len}(\text{coords})$ residues are decoded. Positions $1 \dots L$ form the candidate sequence. |
| **How is temperature applied?** | Guided logits for canonical tokens (IDs 4..23) are divided by temperature: $\mathbf{z} / T$. |
| **How are special tokens handled?** | Non-canonical indices ($0..3$ and $24..32$) are masked with $-\infty$, guaranteeing canonical amino acids only. |
| **Missing Checkpoints Handling** | Real discriminator checkpoints are absent. The generator requires `allow_synthetic_predictors=True` for tests/demos and raises `DiscriminatorWeightsMissingError` if real guidance is requested without checkpoints. |

---

## 8. Conclusion

The architecture audit is complete. All tensor shapes, token IDs, decoder slicing conventions, cache lifecycle rules, and reference call orders have been resolved from real source code.

Execution has stopped in compliance with Section 17. Standing by for review and Phase 4A.2C.3.2 authorization.
