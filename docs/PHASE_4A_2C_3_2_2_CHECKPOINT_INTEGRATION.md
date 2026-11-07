# PHASE 4A.2C.3.2.2 — REAL DGIF DISCRIMINATOR CHECKPOINT INTEGRATION REPORT

**Phase:** Phase 4A.2C.3.2.2 — Real DGIF Discriminator Checkpoint Integration  
**Workspace:** `D:\IPDP-2`  
**Git Branch:** `feature/esmif1-adapter`  
**Base HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`  
**Date:** 2026-11-07  
**Status:** BLOCKED / ARCHITECTURAL MISMATCH STOP CONDITION TRIGGERED  

---

## 1. Executive Summary & Objective

The objective of Phase 4A.2C.3.2.2 was to integrate the actual DGIF property discriminator checkpoints (solubility and thermostability) into the IPDP-2 architecture, verifying their acquisition provenance, cryptographic integrity, state-dictionary architecture, strict loading, and gradient flow.

### Status and Key Findings
1. **Checkpoint Acquisition (Task A): SUCCESSFUL & VERIFIED**
   - Both official checkpoints were located in and acquired from the audited reference repository `https://github.com/aweqardf/ESM-IF1-DG`.
   - Both checkpoints were verified against their audited SHA-256 digests. Local hashes match the expected values with bitwise fidelity.
2. **Architecture and State-Dictionary Audit (Task B): CRITICAL MISMATCH DETECTED**
   - The actual checkpoint weights in `aweqardf/ESM-IF1-DG` were trained using an architecture of:
     - `self.hidden = nn.Linear(512, 512)`
     - `self.relu = nn.ReLU()`
     - `self.mlp = nn.Linear(512, out_features)` (out=2 for solubility, out=1 for thermostability)
     - State-dictionary keys: `['hidden.weight', 'hidden.bias', 'mlp.weight', 'mlp.bias']`
   - In contrast, the pre-existing IPDP-2 predictor classes (`SolubilityDiscriminator`, `ThermostabilityDiscriminator`, and `BasePropertyDiscriminator.load_from_checkpoint`):
     - Expect layer keys: `fc1.weight`, `fc1.bias`, `fc2.weight`, `fc2.bias`
     - Expect hidden dimension: `hidden_dim = 256` (shape `256 x 512`)
     - Implement activation: `nn.GELU()` instead of `nn.ReLU()`
3. **Mandatory Stop Condition Triggered:**
   As specified in the phase instructions:
   > *"If the existing predictor implementation differs from the reference checkpoint architecture, document the mismatch and stop before changing the architecture."*
   > *"Stop immediately if: State-dictionary architecture is incompatible. Strict loading fails."*
   
   Attempting to load either checkpoint using the existing `load_from_checkpoint` raises `DiscriminatorArchitectureMismatchError`. In strict adherence to the stop conditions, architecture modifications have **not** been applied. This report documents the verified provenance, exact state-dictionary audit, architectural divergence, and recommended re-alignment plan for subsequent authorization.

---

## 2. Task A — Checkpoint Source Investigation and Acquisition

Both property discriminator checkpoints were investigated and acquired directly from the upstream reference repository.

### 2.1 Upstream Source Provenance
- **Reference Repository:** `https://github.com/aweqardf/ESM-IF1-DG`
- **Default Branch:** `main`
- **Latest Commit SHA:** `8c360a14d26d45c10c6c0f2a42115b6e17c5f48f`
- **Commit Introducing Checkpoints:** `17a107e46dfb0fc967c4744e90421d97d72f369f` (Date: 2025-07-10T02:11:37Z)
- **Repository Path:** `esm/inverse_folding/discriminator_param/`

### 2.2 Local Storage and Verification Evidence

| Property | Checkpoint Filename | Local Storage Path | File Size (Bytes) | Acquisition Date | Expected SHA-256 | Computed SHA-256 | Verification Status |
|---|---|---|---|---|---|---|---|
| **Solubility** | `classifier_head_solubility_epoch_last.pt` | `dgif_guided_generation/checkpoints/classifier_head_solubility_epoch_last.pt` | 1,056,223 | 2026-11-07 | `d84472fc2d046cb523e211812d180a348763df7f13d68ca36c0158043e7fa24f` | `d84472fc2d046cb523e211812d180a348763df7f13d68ca36c0158043e7fa24f` | **PASS (Exact Match)** |
| **Thermostability** | `classifier_head_stability_epoch_last.pt` | `dgif_guided_generation/checkpoints/classifier_head_stability_epoch_last.pt` | 1,054,175 | 2026-11-07 | `668fa4b040544108b94e664bf955efa4040ac0ed00daf48898d7090f77746a86` | `668fa4b040544108b94e664bf955efa4040ac0ed00daf48898d7090f77746a86` | **PASS (Exact Match)** |

---

## 3. Task B — Architecture and State-Dictionary Audit

Both checkpoints were deserialized under PyTorch `weights_only=True` and audited.

### 3.1 Solubility Checkpoint State Dictionary (`classifier_head_solubility_epoch_last.pt`)
- **Container Type:** `collections.OrderedDict`
- **Keys:** `['hidden.weight', 'hidden.bias', 'mlp.weight', 'mlp.bias']`
- **Tensor Breakdown:**
  - `hidden.weight`: Shape `torch.Size([512, 512])`, dtype `torch.float32`, parameters: 262,144
  - `hidden.bias`: Shape `torch.Size([512])`, dtype `torch.float32`, parameters: 512
  - `mlp.weight`: Shape `torch.Size([2, 512])`, dtype `torch.float32`, parameters: 1,024
  - `mlp.bias`: Shape `torch.Size([2])`, dtype `torch.float32`, parameters: 2
- **Total Parameter Count:** 263,682
- **Input Dimension:** 512
- **Hidden Dimension:** 512
- **Output Dimension:** 2 (binary classification logits)

### 3.2 Thermostability Checkpoint State Dictionary (`classifier_head_stability_epoch_last.pt`)
- **Container Type:** `collections.OrderedDict`
- **Keys:** `['hidden.weight', 'hidden.bias', 'mlp.weight', 'mlp.bias']`
- **Tensor Breakdown:**
  - `hidden.weight`: Shape `torch.Size([512, 512])`, dtype `torch.float32`, parameters: 262,144
  - `hidden.bias`: Shape `torch.Size([512])`, dtype `torch.float32`, parameters: 512
  - `mlp.weight`: Shape `torch.Size([1, 512])`, dtype `torch.float32`, parameters: 512
  - `mlp.bias`: Shape `torch.Size([1])`, dtype `torch.float32`, parameters: 1
- **Total Parameter Count:** 263,169
- **Input Dimension:** 512
- **Hidden Dimension:** 512
- **Output Dimension:** 1 (scalar stability score)

### 3.3 Reference Implementation Audit (`esm/inverse_folding/classification_head.py` in Upstream Repository)
Inspection of the official reference training and inference implementation confirms the exact architecture used to train these checkpoints:
```python
class ClassificationHead(torch.nn.Module):
    def __init__(self, class_size, embed_size):
        super().__init__()
        self.class_size = class_size
        self.embed_size = embed_size
        self.hidden = torch.nn.Linear(embed_size, embed_size)
        self.relu = torch.nn.ReLU()
        self.mlp = torch.nn.Linear(embed_size, class_size)

    def forward(self, hidden_state):
        hidden_state = self.hidden(hidden_state)
        hidden_state = self.relu(hidden_state)
        logits = self.mlp(hidden_state)
        return logits

class RegressionHead(torch.nn.Module):
    def __init__(self, embed_size):
        super().__init__()
        self.embed_size = embed_size
        self.hidden = torch.nn.Linear(embed_size, embed_size)
        self.relu = torch.nn.ReLU()
        self.mlp = torch.nn.Linear(embed_size, 1)

    def forward(self, hidden_state):
        hidden_state = self.hidden(hidden_state)
        hidden_state = self.relu(hidden_state)
        output = self.mlp(hidden_state)
        return output
```

---

## 4. Architectural Comparison & Incompatibility Analysis

### Comparison Matrix

| Architectural Feature | Real Reference Checkpoint | Existing `IPDP-2` Implementation | Compatibility Verdict |
|---|---|---|---|
| **Layer 1 Parameter Names** | `hidden.weight`, `hidden.bias` | `fc1.weight`, `fc1.bias` (or `linear1.*`) | **MISMATCH** |
| **Layer 2 Parameter Names** | `mlp.weight`, `mlp.bias` | `fc2.weight`, `fc2.bias` (or `linear2.*`) | **MISMATCH** |
| **Input Dimension** | 512 | 512 | **COMPATIBLE** |
| **Hidden Layer Dimension** | **512** (Weight shape: `512 x 512`) | **256** (Default `hidden_dim=256`, `fc1` shape: `256 x 512`) | **MISMATCH** |
| **Activation Function** | **`nn.ReLU()`** | **`nn.GELU()`** | **CRITICAL SCIENTIFIC MISMATCH** |
| **Solubility Output Dim** | 2 | 2 | **COMPATIBLE** |
| **Thermostability Output Dim** | 1 | 1 | **COMPATIBLE** |
| **`load_from_checkpoint()` Result** | — | Raises `DiscriminatorArchitectureMismatchError` | **FAILS CLOSED** |

### Detailed Failure Mechanism
When calling:
```python
SolubilityDiscriminator.load_from_checkpoint("dgif_guided_generation/checkpoints/classifier_head_solubility_epoch_last.pt")
```
or
```python
ThermostabilityDiscriminator.load_from_checkpoint("dgif_guided_generation/checkpoints/classifier_head_stability_epoch_last.pt")
```
the loader in `BasePropertyDiscriminator.load_from_checkpoint` checks:
```python
expected_keys = {"fc1.weight", "fc1.bias", "fc2.weight", "fc2.bias"}
alt_keys = {"linear1.weight", "linear1.bias", "linear2.weight", "linear2.bias"}
```
Because the checkpoint contains `hidden.weight`, `hidden.bias`, `mlp.weight`, `mlp.bias`, it raises:
```text
DiscriminatorArchitectureMismatchError: Checkpoint '...' is missing expected discriminator layer weights. Found keys: ['hidden.weight', 'hidden.bias', 'mlp.weight', 'mlp.bias']
```
Furthermore, even if the keys were remapped:
1. `fc1.weight` shape is `(512, 512)`, which violates `BasePropertyDiscriminator`'s default `hidden_dim = 256` check (`fc1_weight.shape != (hidden_dim, input_dim)`).
2. The model instances evaluate `self.act = nn.GELU()`, whereas the weights were trained with `ReLU()`. Using GELU would compute mathematically corrupted predictions and distorted guidance gradients.

---

## 5. Stop Condition Assessment

The instructions for Phase 4A.2C.3.2.2 specify:
> *"Stop immediately if:*
> - *Either checkpoint cannot be obtained from a verifiable source.*
> - *Either SHA256 does not match the audited value.*
> - *State-dictionary architecture is incompatible.*
> - *Strict loading fails.*
> - *Input-gradient propagation fails.*
> - *Predictor or ESM-IF1 parameters accumulate gradients unexpectedly.*
> - *Real-checkpoint inference produces non-finite outputs.*
>
> *If the existing predictor implementation differs from the reference checkpoint architecture, document the mismatch and stop before changing the architecture."*

### Stop Condition Verdict
**STOP CONDITION MET: State-Dictionary Architecture Incompatibility & Strict Loading Failure.**

In accordance with strict pair programming and codebase integrity rules:
- We did **not** use `strict=False` to force-load weights.
- We did **not** mutate `SolubilityDiscriminator` or `ThermostabilityDiscriminator` architecture from `GELU` to `ReLU` or `256` to `512` without explicit authorization.
- We did **not** substitute mock predictors or random weights.
- We have documented the exact findings and stopped execution.

---

## 6. Recommended Re-Alignment Plan (For Next Authorized Phase)

To cleanly align the IPDP-2 predictor architecture with the audited reference checkpoints in Phase 4A.2C.3.2.3:

1. **Update Architecture Classes:**
   - In `dgif_guided_generation/property_predictors/base.py`:
     - Support key schema `{'hidden.weight', 'hidden.bias', 'mlp.weight', 'mlp.bias'}` alongside `fc1`/`fc2`.
     - Update default `hidden_dim` from 256 to 512.
   - In `dgif_guided_generation/property_predictors/solubility.py`:
     - Update `hidden_dim: int = 512`.
     - Update activation to `nn.ReLU()` (or make activation configurable with default `nn.ReLU()`).
     - Map layers to `self.hidden` and `self.mlp` (or alias `fc1`/`fc2`).
   - In `dgif_guided_generation/property_predictors/thermostability.py`:
     - Update `hidden_dim: int = 512`.
     - Update activation to `nn.ReLU()`.
     - Map layers to `self.hidden` and `self.mlp`.
   - In `dgif_guided_generation/config.py`:
     - Update `DiscriminatorCheckpointMetadata.hidden_dim` default from 256 to 512.
2. **Execute Strict Loading Verification:**
   - Verify `SolubilityDiscriminator.load_from_checkpoint` succeeds strictly.
   - Verify `ThermostabilityDiscriminator.load_from_checkpoint` succeeds strictly.
3. **Execute Real-Checkpoint Inference and Gradient Tests:**
   - Run inference tests on `[1, 512]` hidden state.
   - Run gradient propagation tests from guidance loss to ESM-IF1 KV-cache tensors.

---

## 7. Preserved Scientific Limitations

1. **Questionable Solubility Reference Semantics:** The reference implementation trained `ClassificationHead` on 2 raw logits using NLLLoss, but sampled using `BCEWithLogitsLoss` against `[1.0, 1.0]`. This semantics remains biologically questionable and unvalidated.
2. **Thermostability Objective Discrepancy:** The reference `RegressionHead` was trained via MSE on scalar melting temperature data, but the reference guided sampling script evaluates a double-sigmoid BCE loss on representation differences.
3. **Corrected Experimental Objectives:** The corrected CrossEntropy (solubility) and Linear Regression (thermostability) objectives have not been bench-validated on wet-lab experimental expressions.
4. **Thermostability vs. $\Delta\Delta G$:** Native-state $T_m$ and RaSP mutation $\Delta\Delta G$ are fundamentally distinct thermodynamic quantities and must never be combined into a single biological score.

---

## 8. Git State & File Preservation

```powershell
git branch --show-current
# feature/esmif1-adapter

git rev-parse HEAD
# da428478be8eba1fa4070e43e169851736ee8b16
```

### Git Status (`git status --short`)
```text
 M dgif_guided_generation/__init__.py
 M dgif_guided_generation/property_predictors/__init__.py
 M sequence_generation/common/__init__.py
?? dgif_guided_generation/checkpoints/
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
?? docs/PHASE_4A_2C_3_2_2_ACTIVITY_LOG.md
?? docs/PHASE_4A_2C_3_2_2_CHECKPOINT_INTEGRATION.md
?? tests/dgif_guided_generation/
```

### Files Created in this Phase:
- `dgif_guided_generation/checkpoints/classifier_head_solubility_epoch_last.pt` (verified 1,056,223 bytes, SHA-256 match)
- `dgif_guided_generation/checkpoints/classifier_head_stability_epoch_last.pt` (verified 1,054,175 bytes, SHA-256 match)
- `docs/PHASE_4A_2C_3_2_2_CHECKPOINT_INTEGRATION.md`
- `docs/PHASE_4A_2C_3_2_2_ACTIVITY_LOG.md`

All pre-existing untracked and uncommitted files were preserved. No files were committed, pushed, stashed, reset, or cleaned.
