# Phase 4A.2C.3.2.3 — DGIF Property Discriminator Reference Architecture Alignment

**Project:** Comparative and Discriminator-Guided Inverse Protein Design for Multi-Property Protein Optimization  
**Workspace:** `D:\IPDP-2`  
**Current Branch:** `feature/esmif1-adapter`  
**Base HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`  
**Date:** November 2026  
**Status:** COMPLETED & VERIFIED (All 174 DGIF tests / 392 project tests passing)

---

## 1. Executive Summary & Objective

Phase 4A.2C.3.2.2 established the cryptographic acquisition and provenance auditing of the official discriminator checkpoint weights from the upstream reference repository `https://github.com/aweqardf/ESM-IF1-DG` (commit `8c360a14d26d45c10c6c0f2a42115b6e17c5f48f`). During Phase 4A.2C.3.2.2, a strict architectural mismatch was identified: the IPDP-2 discriminator implementations previously assumed generic 2-layer MLPs with parameters `fc1`, `fc2`, activation `GELU`, and default hidden dimension 256. Conversely, the official reference checkpoints contain:
- Parameter names: `hidden.weight`, `hidden.bias`, `mlp.weight`, `mlp.bias`
- Layer dimensions: $512 \to 512 \to 2$ (solubility) and $512 \to 512 \to 1$ (thermostability)
- Activation: `nn.ReLU`

Under Phase 4A.2C.3.2.3, the discriminator classes (`SolubilityDiscriminator`, `ThermostabilityDiscriminator`, `BasePropertyDiscriminator`) and configuration defaults were re-aligned to match the official upstream reference architecture identically. The real pretrained checkpoints load strictly with PyTorch's native `strict=True` with **zero dictionary key renaming**. All discriminator parameters are frozen (`requires_grad = False`), and input autograd propagation is verified.

---

## 2. Upstream Reference Architecture Mapping

### 2.1 Upstream Source Code (`esm/inverse_folding/classification_head.py`)

In the upstream reference repository `aweqardf/ESM-IF1-DG`, the heads are defined as follows:

```python
# Solubility Classification Head
class ClassificationHead(nn.Module):
    def __init__(self, num_classes=2):
        super().__init__()
        self.hidden = nn.Linear(512, 512)
        self.relu = nn.ReLU()
        self.mlp = nn.Linear(512, num_classes)

    def forward(self, x):
        x = self.hidden(x)
        x = self.relu(x)
        x = self.mlp(x)
        return x

# Thermostability Regression Head
class RegressionHead(nn.Module):
    def __init__(self):
        super().__init__()
        self.hidden = nn.Linear(512, 512)
        self.relu = nn.ReLU()
        self.mlp = nn.Linear(512, 1)

    def forward(self, x):
        x = self.hidden(x)
        x = self.relu(x)
        x = self.mlp(x)
        return x
```

### 2.2 Re-aligned Architecture in IPDP-2

| Module | Attribute | Layer Type | Shape | Activation | Output Dim |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **SolubilityDiscriminator** | `self.hidden` | `nn.Linear` | $[512, 512]$ | `nn.ReLU()` | 512 |
| | `self.mlp` | `nn.Linear` | $[2, 512]$ | Identity (logits) | 2 |
| **ThermostabilityDiscriminator** | `self.hidden` | `nn.Linear` | $[512, 512]$ | `nn.ReLU()` | 512 |
| | `self.mlp` | `nn.Linear` | $[1, 512]$ | Identity (scalar) | 1 |

Both classes retain backward-compatible property accessors (`self.fc1 -> self.hidden`, `self.fc2 -> self.mlp`) to preserve seamless introspection in `guidance_session.py` while ensuring primary submodule registration matches the checkpoint state dictionary identically.

---

## 3. Strict Checkpoint Loading & Safety Contracts

In `dgif_guided_generation/property_predictors/base.py`:
1. **Zero Key Renaming:** Checkpoint dictionaries are verified to contain `{'hidden.weight', 'hidden.bias', 'mlp.weight', 'mlp.bias'}`. No rewriting of state dictionary keys occurs.
2. **Strict Deserialization:** `model.load_state_dict(state_dict, strict=True)` is called directly.
3. **Cryptographic Validation:** Checkpoint SHA-256 and byte sizes are verified against audited metadata before loading.
4. **Parameter Freezing:** All parameters are frozen immediately upon loading:
   ```python
   model.eval()
   for param in model.parameters():
       param.requires_grad = False
   ```
5. **Numerical Safeguards:** Forward passes strictly reject mismatched tensor dimensions ($x.shape[-1] \ne 512$) and non-finite inputs ($\text{NaN}$ or $\pm\infty$) with `ValueError`.

---

## 4. Input-Gradient Propagation (Autograd Flow)

DGIF guidance requires updating ESM-IF1 decoder representations ($h_t \in \mathbb{R}^{B \times 512}$) and KV caches via discriminator gradients:
$$\nabla_{h_t} \mathcal{L}_{\text{prop}}(h_t)$$
Because discriminator parameters have `requires_grad = False`:
1. Parameters do not accumulate gradients (`param.grad is None`), preventing memory leaks and avoiding unintended weight corruption.
2. When input tensor $h_t$ is supplied with `requires_grad = True`, PyTorch autograd builds the computational graph through `hidden`, `ReLU`, and `mlp`.
3. `loss.backward()` propagates non-zero, finite gradients to $h_t$ ($\nabla_{h_t} \mathcal{L} \in \mathbb{R}^{B \times 512}$).

---

## 5. Checkpoint Provenance & Verification Evidence

| Property | Checkpoint File | Size (Bytes) | SHA-256 Hash | State Dict Keys | Output Dim | Tests |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Solubility** | `classifier_head_solubility_epoch_last.pt` | 1,056,223 | `d84472fc2d046cb523e211812d180a348763df7f13d68ca36c0158043e7fa24f` | `hidden.weight`, `hidden.bias`, `mlp.weight`, `mlp.bias` | 2 (logits) | Verified |
| **Thermostability** | `classifier_head_stability_epoch_last.pt` | 1,054,175 | `668fa4b040544108b94e664bf955efa4040ac0ed00daf48898d7090f77746a86` | `hidden.weight`, `hidden.bias`, `mlp.weight`, `mlp.bias` | 1 (scalar) | Verified |

### Verification Test Summary
- `tests/dgif_guided_generation/test_real_checkpoints.py`: 11 passed
- `tests/dgif_guided_generation/test_checkpoint_contracts.py`: 8 passed
- Total DGIF test suite: **174 passed** (163 prior + 11 new)
- Entire project unit test suite: **392 passed** (5 deselected, 0 failed)

---

## 6. Next Steps & Boundary Preservation

Phase 4A.2C.3.2.3 successfully aligns the discriminator architectures and verifies strict checkpoint loading. In accordance with safety rules:
- No model training was performed.
- Checkpoint files remain strictly unmodified.
- Full real end-to-end guided sequence generation using real property discriminators is reserved for the subsequent pipeline integration phase.
