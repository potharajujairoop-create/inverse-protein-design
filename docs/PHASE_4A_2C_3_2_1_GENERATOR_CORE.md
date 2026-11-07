# Phase 4A.2C.3.2.1 — DGIF Guided Generator Core Implementation Report

**Phase:** Phase 4A.2C.3.2.1 (DGIF Guided Generator Core Implementation)  
**Date:** 2026-11-07  
**Status:** Completed & Fully Verified  
**Repository Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`  

---

## 1. Executive Summary

Phase 4A.2C.3.2.1 implements the complete, production-grade autoregressive generator core for Discriminator-Guided Inverse Folding (DGIF):
`dgif_guided_generation/guided_generator.py` and its test suite `tests/dgif_guided_generation/test_guided_generator.py`.

The generator integrates the audited Phase 4A foundational components:
- **ESM-IF1 Model & Checkpoint Dictionary**: Verified 35-token vocabulary, `<cath>` (ID 33) prefix conditioning, and GVP encoder.
- **Dual-Cache Autoregressive State**: Separate unperturbed reference cache and guided perturbed cache advancing synchronously.
- **IPDP-2 Canonical Token Policy**: Strict masking of all non-canonical and special token logits to $-\infty$ prior to softmax (restricting outputs to standard 20 amino acids, indices 4..23).
- **Self-Attention KV Perturbation**: Differentiable out-of-place updates with bitwise cross-attention invariance and parameter freezing.
- **Scientific Safety Gating**: Fails closed when real discriminator checkpoints are absent (`DiscriminatorWeightsMissingError`); explicit test-only mock injection with audit marking (`is_mock=True`).

All 25 new generator tests and all 380 total project tests pass with 100% compliance.

---

## 2. Generator Architecture & API

### 2.1 Public Classes and Functions

- `apply_canonical_mask(logits: torch.Tensor, canonical_indices: Optional[List[int]] = None) -> torch.Tensor`:
  Enforces IPDP-2 canonical-only token masking.
- `DGIFGenerationResult(BaseModel)`:
  Structured result container returning sequence, length $L$, status, target metadata, sampling configuration, token policy, per-step telemetry, and audit provenance record.
- `DGIFGuidedGenerator`:
  Primary generator orchestrator.

### 2.2 Generator API Signatures

```python
class DGIFGuidedGenerator:
    def __init__(
        self,
        model_or_bundle: Optional[Any] = None,
        config: Optional[DGIFGuidanceConfig] = None,
        contract: Optional[DGIFGuidanceObjectiveContract] = None,
        solubility_predictor: Optional[BasePropertyDiscriminator] = None,
        thermostability_predictor: Optional[BasePropertyDiscriminator] = None,
        device: Optional[str] = None,
    ): ...

    def validate_coordinates(self, coords: Any) -> torch.Tensor: ...

    def generate(
        self,
        coords: Union[np.ndarray, torch.Tensor, List],
        partial_seq: Optional[str] = None,
        temperature: Optional[float] = None,
        guidance_config: Optional[DGIFGuidanceConfig] = None,
        seed: Optional[int] = None,
        structure_id: Optional[str] = "target_structure",
        target_chain: Optional[str] = "A",
    ) -> DGIFGenerationResult: ...

    def generate_candidates(
        self,
        coords: Union[np.ndarray, torch.Tensor, List],
        num_candidates: int = 1,
        temperature: Optional[float] = None,
        guidance_config: Optional[DGIFGuidanceConfig] = None,
        seed: Optional[int] = None,
        structure_id: Optional[str] = "target_structure",
        target_chain: Optional[str] = "A",
    ) -> List[DGIFGenerationResult]: ...
```

---

## 3. Autoregressive Dual-Cache Synchronization

### 3.1 Cache Initialization
- `ref_incremental_state = {}`: Unperturbed historical reference cache.
- `pert_incremental_state = {}`: Cumulative perturbed cache.
- Buffer `sampled_tokens = torch.full((1, 1 + L), 32)` initialized with `<cath>` (ID 33) at index 0.

### 3.2 Step 1 Execution (Boundary Condition)
- Reference forward pass: processes `<cath>` on `ref_incremental_state` under `torch.no_grad()`.
- Perturbation is skipped (`len(pert_incremental_state) == 0`).
- Guided forward pass: processes `<cath>` on `pert_incremental_state` under `torch.no_grad()`.
- Canonical mask applied; token $y_1$ sampled via multinomial sampling.
- Recorded: `sampled_tokens[0, 1] = y_1`.

### 3.3 Steps 2 through L
1. **Reference Pass**:
   Evaluates prefix `sampled_tokens[:, :i]` on `ref_incremental_state` under `torch.no_grad()`.
   Extracts unperturbed hidden state $h_{\text{unpert}}$ and unperturbed logits.
2. **Perturbation Pass**:
   - Clones self-attention `prev_key` and `prev_value` in `pert_incremental_state` as leaf tensors with `requires_grad_(True)`.
   - Runs `KVCachePerturber.perturb_iterations` for $K$ iterations.
   - Evaluates decoder features under `with torch.enable_grad():` and calculates multi-property guidance loss via `DGIFGuidanceObjectiveEvaluator`.
   - Computes exact gradients w.r.t. target self-attention keys/values.
   - Normalizes gradients and applies out-of-place updates.
   - Verifies cross-attention buffers and model parameters remain bitwise invariant.
   - Detaches updated perturbed cache to release transient graph nodes.
3. **Guided Decoder Pass**:
   Evaluates `sampled_tokens[:, :i]` on detached `pert_incremental_state` under `torch.no_grad()`.
   Calculates guided logits for residue $i$ and concats $y_{i-1}$ into the perturbed cache.
4. **Masking & Sampling**:
   Sets non-canonical logits to $-\infty$.
   Scales logits by temperature: $\mathbf{z} \leftarrow \mathbf{z} / T$.
   Evaluates softmax and samples token $y_i$ using isolated `torch.Generator(seed)`.
   Assigns `sampled_tokens[0, i] = y_i`.
5. **Output Extraction**:
   Slices `sampled_tokens[0, 1:]` into canonical amino-acid string of length $L$.

---

## 4. IPDP-2 Canonical Token Masking Policy

- Allowed IDs: `CANONICAL_TOKEN_INDICES = list(range(4, 24))`
  Residues: `['L', 'A', 'G', 'V', 'S', 'E', 'R', 'T', 'I', 'D', 'P', 'K', 'Q', 'N', 'F', 'Y', 'M', 'H', 'W', 'C']`
- Forbidden IDs:
  - Special tokens: `<null_0>: 0`, `<pad>: 1`, `<eos>: 2`, `<unk>: 3`, `<null_1>: 31`, `<mask: 32`, `<cath>: 33`, `<af2>: 34`.
  - Non-canonical residues: `X: 24`, `B: 25`, `U: 26`, `Z: 27`, `O: 28`, `.: 29`, `-: 30`.
- Behavior:
  All forbidden logits are set to $-\infty$ before softmax.
  Guarantees zero probability of sampling special or ambiguous characters.
  Verified by assertions and automated test suite.

---

## 5. Checkpoint Readiness & Scientific Gating

- **Current Workspace Availability**: Verified discriminator checkpoints (`classifier_head_solubility_epoch_last.pt` and `classifier_head_stability_epoch_last.pt`) are **absent from `D:\IPDP-2`**.
- **Closed-State Enforcement**:
  Any attempt to invoke property guidance (`objective in ["solubility", "thermostability", "both"]`) with `use_mock_discriminators=False` immediately raises:
  `DiscriminatorWeightsMissingError("Real property guidance is BLOCKED: Verified ... discriminator checkpoint is absent. Silent fallback to mock predictors is strictly prohibited.")`
- **Test-Only Double Support**:
  When `use_mock_discriminators=True` is explicitly specified, `MockPropertyDiscriminator` test doubles are used, and `is_mock=True` is recorded in both result and provenance.

---

## 6. Verification and Test Results

### 6.1 Test Summary
- **New Generator Tests** (`tests/dgif_guided_generation/test_guided_generator.py`): **25 passed, 0 failed**.
- **All DGIF Package Tests** (`tests/dgif_guided_generation/`): **157 passed, 0 failed** in 22.80s.
- **Full Project Test Suite** (`tests/`): **380 passed, 0 failed** in 41.10s.

### 6.2 Regression Safety
- Baseline ESM-IF1 adapter, scoring, and candidate generation remain 100% operational and verified.
- ProteinSolver and ProteinMPNN adapters continue to pass all tests.
- Candidate aggregator and orchestrator contracts are preserved.
