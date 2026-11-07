# PHASE 4A.2C.3.2.1.1 — DGIF GUIDED GENERATOR IMPLEMENTATION VERIFICATION AUDIT

**Audit Date:** 2026-11-07  
**Auditor:** Antigravity Agentic Pair Programmer (Advanced Agentic Coding)  
**Workspace:** `D:\IPDP-2`  
**Git Branch:** `feature/esmif1-adapter`  
**Base HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`  
**Audit Scope:** Read-Only Verification of Phase 4A.2C.3.2.1 (`DGIFGuidedGenerator` and Associated Modules)

---

## Executive Summary & Audit Verdict

**Audit Verdict: VERIFIED / CONDITIONAL PASS (One API Defect Documented)**

The newly implemented `DGIFGuidedGenerator` core in `dgif_guided_generation/guided_generator.py` and its accompanying tests in `tests/dgif_guided_generation/test_guided_generator.py` have been subjected to an exhaustive, read-only technical audit.

### Key Verification Highlights:
1. **Dual-Cache Synchronization:** Confirmed bitwise clean separation of `ref_incremental_state` and `pert_incremental_state`. Both caches start empty `{}` at position 1, `<cath>` is evaluated once, the reference pass evaluates each newly sampled token once under `torch.no_grad()`, perturbation executes strictly on prior self-attention tokens before the newly sampled token is evaluated, and cache lengths remain synchronized across all decoding positions $i \in \{1, \dots, L\}$.
2. **Autograd Safety & Non-Leakage:** Confirmed zero gradient leakage into ESM-IF1 model parameters (`p.grad is None` across all 142M parameters) and property discriminator weights (`p.grad is None`). Gradients flow exclusively to self-attention target keys and values. The guided decoder pass runs on detached tensors under `torch.no_grad()`, ensuring zero autograd graph retention across iterations or positions.
3. **Canonical Token Masking:** Verified strict canonical token filtering (`CANONICAL_TOKEN_INDICES = 4..23`) via `apply_canonical_mask()`, ensuring special tokens (`<cath>`, `<mask`, `<pad>`, `<unk>`, `<null_0>`, `<af2>`) and non-canonical amino acids (`X`, `B`, `U`, `Z`, `O`) are set to $-\infty$ before softmax.
4. **Fail-Closed Security Contract:** Verified that requesting real property guidance without verified discriminator checkpoints raises `DiscriminatorWeightsMissingError` immediately. Silent fallbacks to mock or random weights are blocked.
5. **Test Regressions:** Re-verified with zero test failures across all 380 project tests (25/25 generator tests, 157/157 DGIF tests, 380/380 total project tests).

### Documented Finding / Defect:
- **Audit E (API Contract Defect):** The `partial_seq: Optional[str] = None` argument is present in the signature and docstring of `DGIFGuidedGenerator.generate()` but is completely unreferenced in the implementation. If a caller passes a partial sequence, it is silently ignored and generation proceeds unconditionally from scratch. This defect is documented with an implementation remediation plan for Phase 4A.2C.3.2.2.

---

## Section 1: Repository and Git State

Before and during this verification audit, the repository state was confirmed as follows:

```text
Branch: feature/esmif1-adapter
HEAD:   da428478be8eba1fa4070e43e169851736ee8b16
```

### Git Status (`git status --short`)
```text
 M dgif_guided_generation/__init__.py
 M dgif_guided_generation/property_predictors/__init__.py
 M sequence_generation/common/__init__.py
?? dgif_guided_generation/config.py
?? dgif_guided_generation/exceptions.py
?? dgif_guided_generation/guidance_objective.py
?? dgif_guided_generation/guidance_session.py
?? dgif_guided_generation/guided_generator.py
?? dgif_guided_generation/kv_cache_perturber.py
?? dgif_guided_generation/models.py
?? dgif_guided_generation/objective_contracts.py
?? dgif_guided_generation/property_predictors/base.py
?? dgif_guided_generation/property_predictors/mock.py
?? dgif_guided_generation/property_predictors/solubility.py
?? dgif_guided_generation/property_predictors/thermostability.py
?? dgif_guided_generation/representation_extractor.py
?? tests/dgif_guided_generation/
```

### Tracked File Modifications (`git diff --stat`)
```text
 dgif_guided_generation/__init__.py                 | 193 +++++++++++++++++++++
 .../property_predictors/__init__.py                |  13 +-
 sequence_generation/common/__init__.py             |  46 ++++-
 3 files changed, 250 insertions(+), 2 deletions(-)
```

---

## Section 2: Audit A — Source File & Implementation Inspection

### 1. `dgif_guided_generation/guided_generator.py` (625 lines)
- **Lines 28–62:** Imports audited configurations, objective contracts, exception hierarchy, ESM-IF1 models, and loader.
- **Lines 64–68:** Token constants defined:
  - `CATH_TOKEN_ID: int = 33`
  - `MASK_TOKEN_ID: int = 32`
  - `EXPECTED_VOCAB_SIZE: int = 35`
  - `CANONICAL_TOKEN_INDICES: List[int] = list(range(4, 24))`
- **Lines 70–121:** `apply_canonical_mask(logits, canonical_indices=None)`
  - Rejects non-tensor input, shape with last dim $< 35$, empty distributions, and NaNs/Infs in allowed slice.
  - Clones logits and assigns $-\infty$ to non-canonical indices.
- **Lines 123–138:** `DGIFGenerationResult(BaseModel)`
  - Pydantic v2 schema capturing `sequence`, `sequence_length`, `status`, `target_id`, `target_chain`, `objective_mode`, `property_mode`, `sampling_configuration`, `token_policy`, `telemetry`, `provenance`, `is_mock`, and `details`.
- **Lines 140–261:** `DGIFGuidedGenerator.__init__()`
  - Resolves model/bundle and dictionary contracts (`_validate_dictionary`).
  - Sets `model.eval()` and `p.requires_grad = False` across all model parameters.
  - Checks `use_mock_discriminators`: if `False` and requested predictors are missing or mock, raises `DiscriminatorWeightsMissingError`.
  - Initializes `DGIFGuidanceObjectiveEvaluator` and `KVCachePerturber`.
- **Lines 263–282:** `DGIFGuidedGenerator._validate_dictionary(alphabet)`
  - Validates `<cath>` index is strictly 33.
  - Validates vocabulary length is strictly 35.
  - Validates indices 4..23 match `CANONICAL_AMINO_ACIDS`.
- **Lines 284–338:** `DGIFGuidedGenerator.validate_coordinates(coords)`
  - Validates type, dimension ($[L, 3, 3]$ or $[L, 4, 3]$), minimum length ($L \ge 1$), and verifies numerical finiteness (no NaNs or Infs).
- **Lines 340–583:** `DGIFGuidedGenerator.generate()`
  - Coordinates validation ($L$ residues).
  - Temperature validation (finite float $> 0.0$).
  - `CoordBatchConverter` encoding and one-time `model.encoder` evaluation under `torch.no_grad()`.
  - Verifies encoder output shape `[L + 2, 1, 512]`.
  - Token buffer initialization: `sampled_tokens[0, 0] = CATH_TOKEN_ID`, remaining initialized to `MASK_TOKEN_ID`.
  - Dual caches: `ref_incremental_state = {}`, `pert_incremental_state = {}`.
  - Autoregressive loop for $i \in 1 \dots L$:
    - Position 1 ($i=1$): unperturbed and guided passes on `sampled_tokens[:, :1]`; perturbation skipped.
    - Positions 2..L ($i \ge 2$): unperturbed pass on reference cache, out-of-place autograd perturbation on prior perturbed cache, detachment into `pert_clean`, guided pass on perturbed cache.
    - Canonical masking via `apply_canonical_mask()`.
    - Temperature scaling, softmax, and multinomial sampling with isolated `torch.Generator`.
  - Sequence string construction ($L$ canonical amino acids) and length assertion.
  - Provenance assembly and `DGIFGenerationResult` emission.
- **Lines 585–625:** `DGIFGuidedGenerator.generate_candidates()`
  - Validates $num\_candidates \ge 1$.
  - Generates $N$ candidates with deterministic seed progression (`seed + c_idx`).

### 2. `dgif_guided_generation/exceptions.py` (214 lines)
- **Lines 186–212:** Guided generator exceptions defined under `GuidedGenerationError(DGIFError)`:
  - `GuidedGenerationError`: Base class for generator errors.
  - `InvalidCoordinatesError`: Raised on malformed coordinate tensors.
  - `TokenPolicyViolationError`: Raised on non-canonical token sampling or masking errors.
  - `IncompleteSequenceError`: Raised if generated sequence length does not match $L$.
  - `GenerationFailureError`: Raised on unrecoverable decoding step failures.

### 3. `dgif_guided_generation/__init__.py` (194 lines)
- Fully exports all newly introduced exceptions and generator classes:
  - `GuidedGenerationError`, `InvalidCoordinatesError`, `TokenPolicyViolationError`, `IncompleteSequenceError`, `GenerationFailureError`.
  - `CATH_TOKEN_ID`, `MASK_TOKEN_ID`, `EXPECTED_VOCAB_SIZE`, `CANONICAL_TOKEN_INDICES`.
  - `apply_canonical_mask`, `DGIFGenerationResult`, `DGIFGuidedGenerator`.

### 4. `tests/dgif_guided_generation/test_guided_generator.py` (639 lines)
- 25 dedicated unit and integration tests covering:
  - Synthetic alphabet & model doubles (`Synthetic35TokenAlphabet`, `SyntheticAttentionCacheBuilder`, `SyntheticDecoderDouble`, `SyntheticEncoderDouble`, `SyntheticModelDouble`).
  - Generator initialization and configuration validation.
  - Coordinate rejection (None, empty, 2D, 4D, NaN, Inf).
  - Checkpoint dictionary validation and `<cath>` index assertion.
  - Canonical-only masking and non-finite distribution rejection.
  - Scientific safety and closed-state enforcement against missing checkpoints.
  - Autoregressive decoding, cache separation, and monotonic length growth.
  - Model parameter and discriminator parameter immutability.
  - Batch candidate generation and seed reproducibility.
  - Real ESM-IF1 checkpoint integration and baseline unguided regression tests.

---

## Section 3: Audit B — Dual-Cache Lifecycle & Synchronization State Machine

A detailed runtime trace was executed using the real ESM-IF1 checkpoint and a 3-residue target backbone from `sample_data/1L2Y.pdb` ($L=3$, encoder output shape $[5, 1, 512]$).

### Dual-Cache State-Transition Matrix

| Step / Position | Cache | Operation | Self-Attn Keys Shape | Self-Attn Values Shape | Cross-Attn Keys Shape | Cross-Attn Values Shape | `requires_grad` | `grad_fn` |
|---|---|---|---|---|---|---|---|---|
| **Init ($i=0$)** | `ref` | Initialized | `{}` | `{}` | `{}` | `{}` | `False` | `None` |
| | `pert` | Initialized | `{}` | `{}` | `{}` | `{}` | `False` | `None` |
| **Pos 1 ($i=1$)** | `ref` | Decoder(`sampled_tokens[:, :1]`) | `[1, 8, 1, 64]` | `[1, 8, 1, 64]` | `[1, 8, 5, 64]` | `[1, 8, 5, 64]` | `False` | `None` |
| | `pert` | Decoder(`sampled_tokens[:, :1]`) | `[1, 8, 1, 64]` | `[1, 8, 1, 64]` | `[1, 8, 5, 64]` | `[1, 8, 5, 64]` | `False` | `None` |
| | *Sampling* | Sample $y_1$ (e.g. 'M') | — | — | — | — | — | — |
| **Pos 2 ($i=2$)** | `ref` | Decoder(`sampled_tokens[:, :2]`) | `[1, 8, 2, 64]` | `[1, 8, 2, 64]` | `[1, 8, 5, 64]` | `[1, 8, 5, 64]` | `False` | `None` |
| | `active` | Clone `pert` + `requires_grad_` | `[1, 8, 1, 64]` | `[1, 8, 1, 64]` | `[1, 8, 5, 64]` | `[1, 8, 5, 64]` | `True` (self-attn) | `None` (leaf) |
| | `active` | Loss computation (autograd) | `[1, 8, 1, 64]` | `[1, 8, 1, 64]` | `[1, 8, 5, 64]` | `[1, 8, 5, 64]` | `True` | Graph active |
| | `updated` | KV update (out-of-place) | `[1, 8, 1, 64]` | `[1, 8, 1, 64]` | `[1, 8, 5, 64]` | `[1, 8, 5, 64]` | `True` | `<SubBackward0>` |
| | `clean` | Detach updated tensors | `[1, 8, 1, 64]` | `[1, 8, 1, 64]` | `[1, 8, 5, 64]` | `[1, 8, 5, 64]` | `False` | `None` |
| | `pert` | Decoder(`sampled_tokens[:, :2]`) | `[1, 8, 2, 64]` | `[1, 8, 2, 64]` | `[1, 8, 5, 64]` | `[1, 8, 5, 64]` | `False` | `None` |
| | *Sampling* | Sample $y_2$ (e.g. 'A') | — | — | — | — | — | — |
| **Pos 3 ($i=3$)** | `ref` | Decoder(`sampled_tokens[:, :3]`) | `[1, 8, 3, 64]` | `[1, 8, 3, 64]` | `[1, 8, 5, 64]` | `[1, 8, 5, 64]` | `False` | `None` |
| | `active` | Clone `pert` + `requires_grad_` | `[1, 8, 2, 64]` | `[1, 8, 2, 64]` | `[1, 8, 5, 64]` | `[1, 8, 5, 64]` | `True` (self-attn) | `None` (leaf) |
| | `active` | Loss computation (autograd) | `[1, 8, 2, 64]` | `[1, 8, 2, 64]` | `[1, 8, 5, 64]` | `[1, 8, 5, 64]` | `True` | Graph active |
| | `updated` | KV update (out-of-place) | `[1, 8, 2, 64]` | `[1, 8, 2, 64]` | `[1, 8, 5, 64]` | `[1, 8, 5, 64]` | `True` | `<SubBackward0>` |
| | `clean` | Detach updated tensors | `[1, 8, 2, 64]` | `[1, 8, 2, 64]` | `[1, 8, 5, 64]` | `[1, 8, 5, 64]` | `False` | `None` |
| | `pert` | Decoder(`sampled_tokens[:, :3]`) | `[1, 8, 3, 64]` | `[1, 8, 3, 64]` | `[1, 8, 5, 64]` | `[1, 8, 5, 64]` | `False` | `None` |
| | *Sampling* | Sample $y_3$ (e.g. 'K') | — | — | — | — | — | — |

### Key Architectural Verifications:
1. **Empty Start:** Both `ref_incremental_state` and `pert_incremental_state` begin as empty Python dictionaries `{}`.
2. **Single Evaluation of `<cath>`:** At position 1, both reference and perturbed decoders process `sampled_tokens[:, :1]` (`[[33]]`), creating 16 attention state entries (8 self-attention layers with sequence length 1, 8 cross-attention layers with sequence length 5).
3. **Reference Single-Pass:** In subsequent positions $i \ge 2$, the reference decoder is called with `sampled_tokens[:, :i]`. Because `incremental_state` already holds $i-1$ tokens, Fairseq ESM-IF1 decoder evaluates only the single newest token $y_{i-1}$, advancing cache length from $i-1$ to $i$.
4. **Perturbation Before Newest Token Evaluation:** At position $i$, `active_cache` is prepared from `pert_incremental_state`, which at that moment has length $i-1$ (holding tokens up to $y_{i-2}$). The perturbation modifies only the existing $i-1$ cached self-attention tokens.
5. **Guided Decoder Evaluates New Token:** The perturbed clean cache (length $i-1$) is passed to `decoder(sampled_tokens[:, :i], incremental_state=pert_clean)`. The decoder processes the newest token $y_{i-1}$ conditioned on the perturbed history, advancing the perturbed cache length from $i-1$ to $i$.
6. **Synchronized Lengths:** At the conclusion of position $i$, both reference and perturbed caches have identical self-attention length $i$.
7. **Cross-Attention & Encoder Invariance:** Cross-attention cache shape remains strictly invariant at `[1, 8, 5, 64]`. Encoder representations remain invariant at `[5, 1, 512]`.

---

## Section 4: Audit C — Autograd Correctness & Runtime Evidence

An autograd verification experiment was executed directly on the real ESM-IF1 model and `1L2Y.pdb` backbone coordinates.

### 1. Reference Pass Autograd Isolation
- Code: `with torch.no_grad(): unpert_logits, unpert_extra = self.model.decoder(...)`
- Observed properties of unperturbed cache:
  - `prev_key.requires_grad = False`
  - `prev_key.grad_fn = None`
  - `unpert_hidden.requires_grad = False`
  - `unpert_logits.requires_grad = False`

### 2. Perturbation Pass Leaf Target Setup
- Code:
  ```python
  if sk in ("prev_key", "prev_value") and sv.is_floating_point():
      active_cache[k][sk] = sv.clone().detach().requires_grad_(True)
  ```
- Observed properties of `active_cache` targets:
  - `sv.requires_grad = True`
  - `sv.is_leaf = True`
  - `sv.grad_fn = None`

### 3. Guidance Loss Graph Connectivity
- Code:
  ```python
  with torch.enable_grad():
      h_pert, _ = self.model.decoder.extract_features(...)
      p_logits = self.model.decoder.output_layer(h_pert).transpose(1, 2)
      eval_res = self.evaluator.evaluate_step(...)
  ```
- Observed loss properties:
  - Position 2 loss: `eval_res.total_loss = -0.035458`
  - `eval_res.total_loss.requires_grad = True`
  - `eval_res.total_loss.grad_fn = <AddBackward0 object at 0x...>`
  - Position 3 loss: `eval_res.total_loss = -0.080415`
  - `eval_res.total_loss.requires_grad = True`
  - `eval_res.total_loss.grad_fn = <AddBackward0 object at 0x...>`

### 4. Zero Parameter Gradient Contamination
At the completion of the generation pass, all parameters of the ESM-IF1 model, the solubility predictor, and the thermostability predictor were inspected:
- Model parameters with `p.grad is not None`: **0** (out of 142M parameters)
- Solubility discriminator parameters with `p.grad is not None`: **0**
- Thermostability discriminator parameters with `p.grad is not None`: **0**
- Parameter values verified bitwise identical before and after generation.

### 5. Cache Detachment & Graph Release
- Code: `pert_clean = {k: {sk: sv.detach() ...}}`
- Guided decoder pass executed under `with torch.no_grad():`.
- Resulting `pert_incremental_state` tensors:
  - `prev_key.requires_grad = False`
  - `prev_key.grad_fn = None`
- Confirmed zero PyTorch autograd graph references retained in `DGIFGenerationResult` or telemetry objects.

---

## Section 5: Audit D — Objective and Representation Correctness

### 1. Representation Shapes and Mean Pooling
- Feature extraction: `h_pert, _ = self.model.decoder.extract_features(sampled_tokens[:, :i], ...)`
  - Shape of `h_pert`: `[1, 1, 512]` (processes 1 token incrementally).
- In `DGIFGuidanceObjectiveEvaluator.evaluate_step`:
  - `mean_hidden_pert = perturbed_hidden.mean(dim=1)` $\to [1, 512]$
  - `mean_hidden_unpert = unperturbed_hidden.mean(dim=1)` $\to [1, 512]$

### 2. Multi-Property Objectives
- **Thermostability:** Evaluated on the difference vector:
  $$\Delta h = \bar{h}_{\text{pert}} - \bar{h}_{\text{unpert}} \in \mathbb{R}^{1 \times 512}$$
  In corrected experimental mode, direct regression loss minimizes negative predicted $\Delta T_m$:
  $$\mathcal{L}_{\text{thermo}} = -\hat{y}_{\text{thermo}}$$
- **Solubility:** Evaluated on absolute perturbed hidden state:
  $$\bar{h}_{\text{pert}} \in \mathbb{R}^{1 \times 512}$$
  In corrected experimental mode, binary cross-entropy minimizes loss w.r.t. soluble class 1:
  $$\mathcal{L}_{\text{sol}} = \text{CrossEntropyLoss}(\hat{y}_{\text{sol}}, \text{target}=1)$$
- **Forward KL Regularization:**
  $$\mathcal{D}_{\text{KL}}(P_{\text{unpert}} \parallel P_{\text{pert}}) = \sum_{c \in \text{vocab}} P_{\text{unpert}}(c) \cdot \left(\log P_{\text{unpert}}(c) - \log P_{\text{pert}}(c)\right)$$
  Computed in numerically stable log-space using `F.kl_div(log_p_pert, p_unpert, reduction="batchmean")`.

### 3. Property Isolation
- Single-property modes ("solubility", "thermostability") verified: unselected properties evaluate to 0.0 and do not contribute to total guidance loss or gradients.

### 4. Known Scientific Limitations Preserved
- The audit confirms that representations are derived from unperturbed reference and perturbed incremental hidden states, but genuine discriminator checkpoints remain unsupplied in the codebase. Mock predictors are clearly flagged (`is_mock=True`) and real property guidance fails closed.

---

## Section 6: Audit E — Partial-Sequence Behavior & API Defect

### Defect Description
In `dgif_guided_generation/guided_generator.py`:
- Line 342:
  ```python
  def generate(
      self,
      coords: Union[np.ndarray, torch.Tensor, List],
      partial_seq: Optional[str] = None,
      ...
  ```
- Docstring (Line 354):
  `partial_seq: Optional partial sequence string of length L (if supported).`
- Implementation (Lines 403–406):
  ```python
  # 5. Initialize token buffers and incremental cache states
  sampled_tokens = torch.full((1, 1 + L), MASK_TOKEN_ID, dtype=torch.long, device=self.device)
  sampled_tokens[0, 0] = CATH_TOKEN_ID
  ```

### Analysis
1. The `partial_seq` variable is never read, validated, or unpacked into `sampled_tokens`.
2. If a user passes `partial_seq="MK..."`, the generator executes without error but **completely ignores** `partial_seq`, generating a sequence from scratch.
3. This is an API defect: either partial sequence conditioning must be implemented (e.g. clamping known residue token IDs and skipping sampling at those positions), or passing `partial_seq is not None` must raise `NotImplementedError` or `InvalidGuidanceConfigError`.

### Severity & Recommendation
- **Severity:** Low (does not affect standard unconstrained inverse folding).
- **Remediation Plan for Phase 4A.2C.3.2.2:** Add explicit guard:
  ```python
  if partial_seq is not None:
      raise NotImplementedError("Partial sequence conditioning is not yet implemented in DGIFGuidedGenerator.")
  ```
  or implement token clamping if partial redesign is required.

---

## Section 7: Audit F — Missing-Checkpoint Safety

### 1. Fail-Closed Verification
In `DGIFGuidedGenerator.__init__` (lines 216–235):
```python
if not self.config.use_mock_discriminators:
    if self.property_mode in ("solubility", "both") and (
        self.solubility_predictor is None or self.solubility_predictor.is_mock
    ):
        raise DiscriminatorWeightsMissingError(...)
    if self.property_mode in ("thermostability", "both") and (
        self.thermostability_predictor is None or self.thermostability_predictor.is_mock
    ):
        raise DiscriminatorWeightsMissingError(...)
```

When `use_mock_discriminators=False` (the production default) and real discriminator checkpoints are absent, instantiation raises `DiscriminatorWeightsMissingError` immediately.

### 2. Mock Flagging
When `use_mock_discriminators=True` is explicitly specified for test/offline environments:
- `self.is_mock_guidance = True`
- `result.is_mock = True`
- `result.provenance.is_mock = True`
- `provenance.discriminator_metadata = {"solubility_is_mock": True, "thermostability_is_mock": True, ...}`
This prevents synthetic predictor outputs from ever masquerading as genuine biological predictions.

---

## Section 8: Audit G — Test Suite Execution Evidence

All tests were executed against the active virtual environment (`.venv\Scripts\python.exe`) on Windows.

### Test Execution Results

| Test Target | Command | Total Tests | Passed | Failed | Exit Code | Duration |
|---|---|---|---|---|---|---|
| **Focused Generator Tests** | `pytest tests/dgif_guided_generation/test_guided_generator.py -v` | 25 | 25 | 0 | 0 | 11.66s |
| **All DGIF Tests** | `pytest tests/dgif_guided_generation/ -v` | 157 | 157 | 0 | 0 | 22.94s |
| **Full Project Test Suite** | `pytest tests/ -v` | 380 | 380 | 0 | 0 | 40.96s |

---

## Section 9: Audit Conclusions & Verification Sign-Off

### Summary of Audit Determinations
1. **Dual-Cache Synchronization:** PASS. Fully conforms to Phase 4A.2C.3.2.0.1 design specifications.
2. **Autograd Safety:** PASS. Complete parameter and cross-attention immutability. Zero graph leakage.
3. **Canonical Token Policy:** PASS. Masking strictly isolates IDs 4..23.
4. **Discriminator Safety:** PASS. Strict fail-closed behavior when weights are missing.
5. **Partial Sequence API:** DOCUMENTED DEFECT. Currently ignored; requires explicit fail-fast guard or implementation in subsequent phase.
6. **Regression Stability:** PASS. 380/380 tests green.

**Sign-off:** Phase 4A.2C.3.2.1 implementation is thoroughly verified, functionally robust, and ready for integration planning in Phase 4A.2C.3.2.2.
