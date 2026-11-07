# Phase 4A.2C.3.2.0 — DGIF Guided Generator Implementation Plan

**Phase:** Phase 4A.2C.3.2.0 (Read-Only Planning Audit)  
**Date:** 2026-11-07  
**Status:** Completed  
**Repository Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`  

---

## 1. Executive Summary & Design Mission

This planning audit designs an implementation-ready architecture for the complete DGIF-guided sequence generator:
`dgif_guided_generation/guided_generator.py` and its top-level class `DGIFGuidedGenerator`.

The generator integrates the audited Phase 4A foundational components:
1. **ESM-IF1 Model & Checkpoint Dictionary**: Official `esm_if1_gvp4_t16_142M_UR50` with its verified 35-token vocabulary, conditioning prefix `<cath>` (token ID 33), and GVP encoder.
2. **Representation Extractor**: `ESMIF1RepresentationExtractor` from Phase 4A.1.
3. **Guidance Session & Lifecycle**: `DGIFGuidanceSession` from Phase 4A.2B.
4. **KV-Cache Perturbation Engine**: `KVCachePerturber` from Phase 4A.2C.1.
5. **Guidance Objective Evaluator**: `DGIFGuidanceObjectiveEvaluator` from Phase 4A.2C.2.
6. **Token Output Policy**: IPDP-2 strict canonical amino acid masking (IDs 4–23) verified in Phase 4A.2C.3.1.1.

This document specifies the exact autoregressive decoding loop, cache lifecycle, autograd graph isolation, property discriminator readiness, error handling, provenance metadata, and a comprehensive test plan for future subphases.

---

## 2. Task A — Repository State Verification

### 2.1 Git Verification
- **Current Branch**: `feature/esmif1-adapter`
- **Current HEAD**: `da428478be8eba1fa4070e43e169851736ee8b16`
- **Working Tree State**:
  ```text
  M dgif_guided_generation/__init__.py
  M dgif_guided_generation/property_predictors/__init__.py
  M sequence_generation/common/__init__.py
  ?? dgif_guided_generation/config.py
  ?? dgif_guided_generation/exceptions.py
  ?? dgif_guided_generation/guidance_objective.py
  ?? dgif_guided_generation/guidance_session.py
  ?? dgif_guided_generation/kv_cache_perturber.py
  ?? dgif_guided_generation/models.py
  ?? dgif_guided_generation/objective_contracts.py
  ?? dgif_guided_generation/property_predictors/base.py
  ?? dgif_guided_generation/property_predictors/mock.py
  ?? dgif_guided_generation/property_predictors/solubility.py
  ?? dgif_guided_generation/property_predictors/thermostability.py
  ?? dgif_guided_generation/representation_extractor.py
  ?? docs/PHASE_*
  ?? orchestration/
  ?? scripts/
  ?? sequence_generation/common/
  ?? tests/dgif_guided_generation/
  ?? tests/orchestration/
  ?? tests/sequence_generation/common/
  ```
- **Preservation Check**: No files were modified, committed, or pushed. All untracked and modified files from prior phases remain intact.

### 2.2 Component Existence Check
All expected prerequisite components for Phase 4A.2C exist:
- `dgif_guided_generation/config.py` (Complete Pydantic configuration models)
- `dgif_guided_generation/objective_contracts.py` (Audited dual-mode objective contracts)
- `dgif_guided_generation/representation_extractor.py` (Non-destructive feature extraction)
- `dgif_guided_generation/guidance_session.py` (Controlled session lifecycle and cache inspection)
- `dgif_guided_generation/kv_cache_perturber.py` (Audited iterative KV-cache perturbation engine)
- `dgif_guided_generation/guidance_objective.py` (Multi-property guidance objective evaluator)
- `dgif_guided_generation/property_predictors/` (Base and concrete discriminator interfaces)
- `tests/dgif_guided_generation/` (10 existing test suites with 100% pass rate)

---

## 3. Task B — Existing Component Audit

| Component | Public Classes & Functions | Input Types & Shapes | Output Types & Shapes | Cache Ownership & Lifecycle | Gradient Requirements | Reusable As-Is? | Known Limitations & Notes |
|---|---|---|---|---|---|---|---|
| **`representation_extractor.py`** | `ESMIF1RepresentationExtractor`, `EncoderRepresentation`, `DecoderHiddenRepresentation` | `coords: [L, 3, 3]`, `tokens: [1, T]` | `EncoderRepresentation` (`[T_src, 1, 512]`), `DecoderHiddenRepresentation` (`[1, 1, 512]`) | Does not own cache; creates metadata | Read-only; optionally enables grad | **YES** | Decoder extraction does not advance incremental cache; designed for isolated inspection |
| **`guidance_session.py`** | `DGIFGuidanceSession`, `KVCacheCompatibilityReport` | Coordinates, config, extractor | Session object, lifecycle states | `session_owned` or `caller_owned` | `torch.enable_grad()` for backprop | **YES** | Closes and clears internal active cache on `close()`; preserves model weights |
| **`kv_cache_perturber.py`** | `KVCachePerturber`, `KVCachePerturbationReport` | `session: DGIFGuidanceSession`, `cache: dict`, `loss_fn: Callable` | Perturbed cache `dict`, `KVCachePerturbationReport` | Operates on active incremental state out-of-place | Autograd enabled; requires leaf variables (`requires_grad_(True)`) | **YES** | Perturbs only self-attention layers (`0, 2, 4, 6, 8, 10, 12, 14`); cross-attention invariant |
| **`guidance_objective.py`** | `DGIFGuidanceObjectiveEvaluator`, `GuidanceObjectiveResult` | `perturbed_rep: [1, 512]`, `unperturbed_rep: [1, 512]`, iteration index | `GuidanceObjectiveResult` (differentiable scalar loss, telemetry) | Stateless evaluator | Backpropagates to perturbed representations | **YES** | Strict SHA256 validation; enforces numerical validity; requires real checkpoints |
| **`objective_contracts.py`** | `DGIFGuidanceObjectiveContract`, `SolubilityObjectiveContract`, `ThermostabilityObjectiveContract` | Pydantic fields | Typed contract instances | Metadata only | None (configuration) | **YES** | Formalizes `strict_reference` vs `corrected_experimental` |
| **`config.py`** | `DGIFGuidanceConfig`, `DiscriminatorCheckpointMetadata` | Pydantic fields | Configuration instances | Metadata only | None | **YES** | Validates hyperparameters (`step_size`, `num_iterations`, `gamma`, `epsilon`) |
| **`property_predictors/`** | `BasePropertyDiscriminator`, `SolubilityDiscriminator`, `ThermostabilityDiscriminator`, `MockSolubilityDiscriminator`, `MockThermostabilityDiscriminator` | `x: [B, 512]` | `[B, 2]` (solubility) or `[B, 1]` / `[B, 2]` (thermo) | Stateless neural networks | Eval mode; weights frozen (`requires_grad=False`); inputs retain grad | **YES** | Real checkpoints are currently missing from the workspace (see Task E) |
| **`sequence_generation/esmif1/`** | `ESMIF1Adapter`, `ESMIF1ModelLoader`, `ESMIF1Config`, `ESMIF1ModelBundle` | Structure coords, config | Model bundle, generated sequences, scores | Manages PyTorch model instance | Inference mode for baseline; autograd for DGIF | **YES** | Baseline generator uses full `model.sample()` without guidance |
| **`orchestration/`** | `UnifiedOrchestrator`, `CandidateAggregator`, `AggregationResult` | `ProcessedStructureResult`, adapter list | Candidate records, deduplicated rankings | Pipeline orchestration | N/A | **YES** | Consumes standardized `CandidateRecord` instances |

---

## 4. Task C — Generator Execution Sequence Design

### 4.1 Architecture Specification
- **Module**: `dgif_guided_generation/guided_generator.py`
- **Class**: `DGIFGuidedGenerator`
- **Public Methods**:
  - `generate(coords: Union[np.ndarray, torch.Tensor, List], partial_seq: Optional[str] = None, temperature: float = 1.0, guidance_config: Optional[DGIFGuidanceConfig] = None, seed: Optional[int] = None) -> DGIFGenerationResult`
  - `generate_batch(coords: ..., num_candidates: int = 1, ...) -> List[DGIFGenerationResult]`

### 4.2 Detailed 15-Step Autoregressive Execution Sequence

```mermaid
flowchart TD
    Step1["1. Load ESM-IF1 Model & Checkpoint Dict (35 tokens)"] --> Step2["2. Validate Coordinates (L >= 1, finite, 3D CA/N/C)"]
    Step2 --> Step3["3. Forward Encoder (Once with torch.no_grad())"]
    Step3 --> Step4["4. Init Prefix sampled_tokens[0, 0] = <cath> (ID 33)"]
    Step4 --> Step5["5. Init Caches: ref_cache = {}, pert_cache = {}"]
    Step5 --> Step6{"6. For step i = 1 to L"}
    
    subgraph StepLoop["Autoregressive Step i"]
        Step7["Step 7: Evaluate Unperturbed Decoder on ref_cache -> unpert_rep, unpert_logits"]
        Step8{"Is i == 1 or pert_cache empty?"}
        Step8 -- Yes --> Step9A["Skip Perturbation (Pure ESM-IF1 distribution)"]
        Step8 -- No --> Step9B["Execute KVCachePerturber (K iterations, Loss recomputed at each k)"]
        Step9A --> Step10["Step 10: Forward Perturbed Decoder on pert_cache -> guided_logits"]
        Step9B --> Step10
        Step10 --> Step11["Step 11: Apply IPDP-2 Canonical Mask (Allow 4..23, set others to -inf)"]
        Step11 --> Step12["Step 12: Scale Logits by Temperature (logits /= T)"]
        Step12 --> Step13["Step 13: Softmax & Sample Token y_i (Multinomial / Greedy)"]
        Step13 --> Step14["Step 14: Assign sampled_tokens[0, i] = y_i, advance both caches"]
    end
    
    Step6 --> Step7
    Step14 --> Step15{"Is i == L?"}
    Step15 -- No --> Step6
    Step15 -- Yes --> Step16["Step 15: Slices sampled_tokens[0, 1:] -> String of Length L"]
```

### 4.3 Precise Step-by-Step Contract

#### Step 1: Model & Vocabulary Initialization
- Load `ESMIF1ModelBundle` containing the official 35-token vocabulary.
- Confirm `model.decoder.dictionary.get_idx('<cath>') == 33`.
- Set model to `eval()` mode.

#### Step 2: Coordinate & Backbone Validation
- Input coordinates shape: `[L, 3, 3]` (N, CA, C atoms) or `[L, 4, 3]` (including CB).
- Validate $L \ge 1$, finite floating-point values, and verify coordinate structure using `CoordBatchConverter`.

#### Step 3: Encoder Forward Pass
- Convert backbone coordinates into batch tensors `batch_coords`, `confidence`, `padding_mask`.
- Execute encoder pass under `torch.no_grad()`:
  $$\text{encoder\_out} = \text{model.encoder}(\text{batch\_coords}, \text{padding\_mask}, \text{confidence})$$
- Encoder output has shape `[L + 2, 1, 512]` and remains strictly immutable throughout decoding.

#### Step 4: Token Buffer Initialization
- Allocate tensor `sampled_tokens = torch.full((1, 1 + L), mask_idx, dtype=torch.long, device=device)` where `mask_idx = 32`.
- Set position 0 to the conditioning prefix:
  $$\text{sampled\_tokens}[0, 0] = \text{decoder.dictionary.get\_idx}('<cath>') = 33$$
- If `partial_seq` is provided, pre-populate known residues at indices `1 + j`.

#### Step 5: Incremental State Initialization
- Instantiate two independent incremental cache dictionaries:
  - `ref_incremental_state = {}`: Reference unperturbed cache.
  - `pert_incremental_state = {}`: Perturbed cache.
- Cache ownership is held by the generator (`caller_owned`).

#### Step 6: Step-by-Step Autoregressive Loop
- Iterate residue index $i$ from $1$ to $L$.

#### Step 7: Reference Forward Pass
- Execute unperturbed decoder pass with `torch.no_grad()`:
  $$\text{unpert\_logits}, \text{unpert\_extra} = \text{model.decoder}(\text{sampled\_tokens}[:, :i], \text{encoder\_out}, \text{incremental\_state}=\text{ref\_incremental\_state})$$
- Extract unperturbed hidden representation $h_{\text{unpert}} \in \mathbb{R}^{1 \times 512}$ (extracted from `inner_states[-1][:, -1, :]` or representation extractor).
- `unpert_logits` has shape `[1, 1, 35]`.

#### Step 8 & 9: KV-Cache Perturbation Engine
- Check cache emptiness:
  - **At step $i = 1$**: `len(pert_incremental_state) == 0`. Perturbation is **skipped** (exactly matching reference DGIF `sample_PPLM` lines 354–370). The distribution at position 1 is identical to unperturbed ESM-IF1.
  - **At step $i \ge 2$**:
    - Wrap the current `pert_incremental_state` using `KVCachePerturber`.
    - At each perturbation iteration $k \in \{1, \dots, K\}$:
      1. Detach and enable autograd on self-attention keys and values: $K_{\text{self}}^{(l)}, V_{\text{self}}^{(l)}$.
      2. Forward decoder to compute perturbed representation $h_{\text{pert}}^{(k)}$.
      3. Evaluate guidance objective via `DGIFGuidanceObjectiveEvaluator.evaluate(...)`:
         $$\mathcal{L}_{\text{total}}^{(k)} = \beta_{\text{sol}}\mathcal{L}_{\text{sol}}^{(k)} + \beta_{\text{thermo}}\mathcal{L}_{\text{thermo}}^{(k)} + \lambda_{\text{kl}}\mathcal{D}_{\text{KL}}(P_{\text{pert}}^{(k)} \parallel P_{\text{unpert}})$$
      4. Compute exact gradients: $\nabla_{K_{\text{self}}^{(l)}} \mathcal{L}_{\text{total}}^{(k)}, \nabla_{V_{\text{self}}^{(l)}} \mathcal{L}_{\text{total}}^{(k)}$.
      5. Normalize gradients according to contract (`strict_reference` or `corrected_experimental`).
      6. Update cache tensors:
         $$K_{\text{self}}^{(l)} \leftarrow K_{\text{self}}^{(l)} - \alpha \cdot \widetilde{\nabla}_{K^{(l)}} \mathcal{L}$$
         $$V_{\text{self}}^{(l)} \leftarrow V_{\text{self}}^{(l)} - \alpha \cdot \widetilde{\nabla}_{V^{(l)}} \mathcal{L}$$
      7. Verify cross-attention cache and model parameters remain bitwise invariant.

#### Step 10: Guided Forward Pass
- Execute forward pass through decoder with the perturbed cache `pert_incremental_state` (under `torch.no_grad()`):
  $$\text{guided\_logits}, \_ = \text{model.decoder}(\text{sampled\_tokens}[:, :i], \text{encoder\_out}, \text{incremental\_state}=\text{pert\_incremental\_state})$$
- Transpose guided logits to shape `[1, 35]`:
  $$\mathbf{z} = \text{guided\_logits}[0].\text{transpose}(0, 1)$$

#### Step 11: IPDP-2 Canonical Vocabulary Masking
- Construct a vocabulary mask $M \in \{0, -\infty\}^{35}$:
  $$M_j = \begin{cases} 0 & \text{if } j \in [4, 23] \text{ (canonical amino acids)} \\ -\infty & \text{otherwise (indices 0..3, 24..34)} \end{cases}$$
- Apply mask:
  $$\mathbf{z}_{\text{masked}} = \mathbf{z} + M$$

#### Step 12: Temperature Scaling
- Scale masked logits:
  $$\mathbf{z}_{\text{scaled}} = \frac{\mathbf{z}_{\text{masked}}}{T}$$
  where $T > 0$ is the generation temperature.

#### Step 13: Probability Distribution & Sampling
- Compute softmax probabilities:
  $$\mathbf{p} = \text{softmax}(\mathbf{z}_{\text{scaled}}, \text{dim}=-1)$$
  (Note: $\sum_{j=4}^{23} p_j = 1.0$; $p_j = 0$ for all non-canonical/special tokens).
- Sample token $y_i$:
  - If `sampling_strategy == "multinomial"`: $y_i = \text{torch.multinomial}(\mathbf{p}, 1).\text{squeeze}(-1)$
  - If `sampling_strategy == "greedy"`: $y_i = \text{torch.argmax}(\mathbf{p}, \text{dim}=-1)$

#### Step 14: Sequence Buffer Update & Cache Synchronization
- Record sampled token:
  $$\text{sampled\_tokens}[0, i] = y_i$$
- Note on incremental cache state: Both `ref_incremental_state` and `pert_incremental_state` advance forward by 1 token position at step $i$, incorporating $y_i$ into the history for subsequent positions $i+1 \dots L$.

#### Step 15: Output Extraction & Verification
- Slices generated sequence tokens:
  $$\text{sampled\_seq} = \text{sampled\_tokens}[0, 1:]$$
- Map tokens to characters:
  $$S = \sum_{a \in \text{sampled\_seq}} \text{decoder.dictionary.get\_tok}(a)$$
- Verify:
  - $\text{len}(S) == L$.
  - All characters in $S$ belong strictly to `CANONICAL_AMINO_ACIDS`.
  - Prefix `<cath>` and `<eos>` are omitted from $S$.

---

## 5. Task D — Token Policy Integration

### 5.1 The 35-Token Official Dictionary
As empirically audited in Phase 4A.2C.3.1.1, the official ESM-IF1 dictionary consists of 35 tokens:
- **Indices 0..3**: Special tokens (`<null_0>: 0`, `<pad>: 1`, `<eos>: 2`, `<unk>: 3`)
- **Indices 4..23**: 20 canonical amino acids (`L, A, G, V, S, E, R, T, I, D, P, K, Q, N, F, Y, M, H, W, C`)
- **Indices 24..30**: Ambiguous/non-canonical residues (`X: 24`, `B: 25`, `U: 26`, `Z: 27`, `O: 28`, `.: 29`, `-: 30`)
- **Index 31**: `<null_1>`
- **Index 32**: `<mask`>
- **Index 33**: `<cath>` (conditioning prefix token)
- **Index 34**: `<af2>` (AlphaFold2 prefix token)

### 5.2 IPDP-2 Canonical-Only Policy Specification
- In IPDP-2, biological inverse design requires valid canonical amino acid sequences.
- A boolean tensor mask `canonical_mask` of shape `[35]` is defined where:
  - `canonical_mask[4:24] = True`
  - `canonical_mask[:4] = False`
  - `canonical_mask[24:] = False`
- When applying the mask:
  ```python
  masked_logits = logits.clone()
  masked_logits[~canonical_mask] = -float("inf")
  ```
- **Validation**:
  - The generator will include an assertion that no token outside $[4, 23]$ can ever have non-zero probability.
  - If unmasked reference DGIF behavior is explicitly requested (`allow_noncanonical=True`), a clear warning and provenance flag `strict_canonical_masking=False` will be recorded.

---

## 6. Task E — Property Predictor and Checkpoint Readiness

### 6.1 Checkpoint Audit Findings
The audited DGIF discriminator checkpoints are:
1. **Solubility Checkpoint**:
   - File: `classifier_head_solubility_epoch_last.pt`
   - Expected SHA256: `d84472fc2d046cb523e211812d180a348763df7f13d68ca36c0158043e7fa24f`
2. **Thermostability Checkpoint**:
   - File: `classifier_head_stability_epoch_last.pt`
   - Expected SHA256: `668fa4b040544108b94e664bf955efa4040ac0ed00daf48898d7090f77746a86`

### 6.2 Availability Status in Project Workspace
- An exhaustive scan of the project workspace `D:\IPDP-2` reveals that **neither checkpoint file is present** in the project directory.
- (Both files exist in external temp backup `AppData\Local\Temp\dgif_audit_repo\esm\inverse_folding\discriminator_param\` with matching hashes, but they have NOT been installed in `D:\IPDP-2`).

### 6.3 Safe Blocked State Specification
To uphold scientific integrity and prevent silent fallback:
1. **No Silent Mock Substitution**: Under no circumstances will mock discriminators be substituted for scientific execution. If real checkpoints are requested and missing, the generator must raise `DiscriminatorWeightsMissingError`.
2. **Safe Blocked State**:
   - When real checkpoints are missing from disk, `DGIFGuidedGenerator` enters a strict `BLOCKED` state for property guidance.
   - Any attempt to call `generate()` with `property_mode in ["thermostability", "solubility", "both"]` will immediately fail with a descriptive error:
     `"DGIF property guidance is blocked: Required discriminator checkpoint '...' not found at '...'. Install verified checkpoints or run in baseline unguided mode."`
3. **Independent Baseline ESM-IF1 Generator**:
   - Baseline unguided ESM-IF1 generation does NOT depend on discriminator checkpoints and remains 100% operational through `ESMIF1Adapter` and `ESMIF1InferenceEngine`.

---

## 7. Task F — Generation Modes & Scientific Distinctions

The generator must support three guidance modes:
1. **Thermostability-Guided Generation**:
   - Active discriminator: `ThermostabilityDiscriminator`.
   - Objective: Minimizes `BCEWithLogitsLoss(pred, 1.0)` (`strict_reference`) or direct regression loss (`corrected_experimental`).
   - $\beta_{\text{thermo}} > 0, \beta_{\text{sol}} = 0$.
2. **Solubility-Guided Generation**:
   - Active discriminator: `SolubilityDiscriminator`.
   - Objective: Minimizes `BCEWithLogitsLoss(logits, [1.0, 1.0])` (`strict_reference`) or two-class CrossEntropy (`corrected_experimental`).
   - $\beta_{\text{sol}} > 0, \beta_{\text{thermo}} = 0$.
3. **Dual-Property-Guided Generation**:
   - Both discriminators active.
   - $\beta_{\text{sol}} > 0, \beta_{\text{thermo}} > 0$.
   - Evaluates both property losses simultaneously plus KL divergence.

### Scientific Distinctions & Boundaries:
- **Thermostability vs RaSP**: The DGIF stability discriminator predicts global structural stability/melting temperature proxies ($T_m$). It is NOT equivalent to RaSP or Rosetta point-mutation free-energy difference ($\Delta\Delta G$).
- **Solubility vs Folding Stability**: Solubility reflects surface hydrophilicity and aggregation resistance, independent of thermodynamic folding stability ($\Delta G_{\text{folding}}$). Highly stable proteins can be insoluble, and vice versa.
- **ESM-IF1 Native Likelihood**: The native log-likelihood $\log P(S \mid X)$ measures backbone structural compatibility under the inverse folding prior; it is NOT a biophysical property prediction.
- **Score Incomparability**: Guidance losses cannot be merged into an ad-hoc scalar "fitness score". Each property metric must be logged separately in candidate provenance.

---

## 8. Task G — Error Handling & Provenance Architecture

### 8.1 Robust Error Handling Hierarchy

```mermaid
flowchart TD
    ErrorCheck{"Error Condition"}
    ErrorCheck -->|Missing Checkpoint| E1["Raise DiscriminatorWeightsMissingError"]
    ErrorCheck -->|Hash Mismatch| E2["Raise DiscriminatorCorruptedWeightsError"]
    ErrorCheck -->|Invalid Coords| E3["Raise InvalidCoordinatesError"]
    ErrorCheck -->|Non-Finite Loss| E4["Raise NonFiniteLossError (Abort or Fallback to Unperturbed)"]
    ErrorCheck -->|NaN / Inf Gradient| E5["Raise NonFiniteGradientError (Skip Step / Abort)"]
    ErrorCheck -->|Cross-Attention Mutated| E6["Raise CrossAttentionMutationError"]
    ErrorCheck -->|Empty Canonical Distribution| E7["Raise GenerationFailureError"]
```

### 8.2 Candidate Provenance Record
Every generated candidate will produce an immutable `DGIFCandidateProvenance` containing:
- `target_pdb`: PDB ID and chain.
- `sequence_length`: Length $L$.
- `esmif1_checkpoint`: Checkpoint digest / path.
- `dgif_contract_mode`: `"strict_reference"` or `"corrected_experimental"`.
- `property_mode`: `"thermostability"`, `"solubility"`, or `"both"`.
- `discriminator_checkpoints`: Checkpoint filenames and SHA-256 hashes.
- `guidance_hyperparameters`: `step_size`, `num_iterations`, `gamma`, `epsilon`, `kl_scale`, `temperature`.
- `sampling_strategy`: `"multinomial"` or `"greedy"`.
- `canonical_only`: True.
- `generation_seed`: Random seed.
- `per_step_telemetry`: Detailed iteration telemetry for each position $i \in [1, L]$.
- `is_mock`: Explicit boolean indicating whether mock discriminators were utilized.

---

## 9. Task H — Test Plan for Future Subphases

The future test suite `tests/dgif_guided_generation/test_guided_generator.py` will cover:

### 9.1 Unit Tests (Offline / Mock-enabled)
1. **`test_cath_initialization`**: Verify position 0 is initialized to token ID 33 (`<cath>`).
2. **`test_checkpoint_dictionary_integrity`**: Verify all 35 token mappings.
3. **`test_canonical_only_masking`**: Verify tokens $< 4$ and $> 23$ have probability 0.
4. **`test_first_decoding_step_unperturbed`**: Verify perturbation is skipped at step 1.
5. **`test_fixed_length_contract`**: Verify generated sequence has length exactly $L$.
6. **`test_cache_separation`**: Verify reference cache is untouched by perturbation.
7. **`test_self_attention_isolation`**: Verify only self-attention caches are modified.
8. **`test_cross_attention_invariance`**: Verify cross-attention tensors are identical before and after.
9. **`test_per_iteration_loss_recomputation`**: Verify loss is recalculated at each of the $K$ iterations.
10. **`test_no_stale_gradients`**: Verify gradients are cleared between autoregressive positions.
11. **`test_model_parameters_invariant`**: Verify zero weight updates on ESM-IF1.
12. **`test_predictor_parameters_invariant`**: Verify zero weight updates on discriminators.
13. **`test_single_property_isolation_thermo`**: Verify only thermo loss is evaluated.
14. **`test_single_property_isolation_solu`**: Verify only solu loss is evaluated.
15. **`test_dual_property_objective`**: Verify both losses are combined with KL regularizer.
16. **`test_missing_checkpoint_rejection`**: Verify `DiscriminatorWeightsMissingError` on missing checkpoint.
17. **`test_corrupted_hash_rejection`**: Verify `DiscriminatorCorruptedWeightsError` on mismatched digest.
18. **`test_non_finite_loss_handling`**: Verify `NonFiniteLossError` handling.
19. **`test_reproducibility_with_seed`**: Verify identical seed produces identical sequence.
20. **`test_provenance_completeness`**: Verify all required metadata fields are captured.

### 9.2 Integration & Regression Tests
- **`test_baseline_esmif1_regression`**: Verify baseline unguided generation behaves identically before and after generator integration.
- **`test_real_checkpoint_execution`** (Conditional on checkpoint presence): End-to-end execution on `1L2Y.pdb` with verified SHA256 discriminators.

---

## 10. Recommended Implementation Subphases

To ensure controlled and verifiable progress, implementation should follow these subphases:
- **Phase 4A.2C.3.2.1 — DGIF Guided Generator Core Architecture**:
  - Implement `dgif_guided_generation/guided_generator.py` with mock-compatible test doubles and strict canonical masking.
  - Implement unit test suite verifying steps 1–15, autograd isolation, and cache separation.
- **Phase 4A.2C.3.2.2 — Checkpoint Verification & Blocked State Enactment**:
  - Implement strict checkpoint loading, SHA-256 verification, and safe blocked state for missing weights.
- **Phase 4A.2C.3.2.3 — Common Adapter & Orchestrator Integration**:
  - Wrap `DGIFGuidedGenerator` in `dgif_guided_generation/adapter.py` conforming to `BaseInverseFoldingAdapter`.
  - Integrate with `UnifiedOrchestrator` and `CandidateAggregator`.
