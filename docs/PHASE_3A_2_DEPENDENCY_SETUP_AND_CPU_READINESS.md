# Phase 3A.2 – ProteinSolver Dependency Setup and CPU Readiness Report

**Date:** November 2026  
**Repository:** `D:\IPDP-2`  
**Branch:** `feature/proteinsolver-adapter`  

---

## 1. Executive Summary

Phase 3A.2 authorized a focused, minimal dependency installation and CPU runtime validation for the ProteinSolver adapter. 

Key results:
- Inspected the environment and identified Python 3.13.14, PyTorch 2.11.0+cpu, and pre-existing core numerical libraries.
- Installed `torch-geometric==2.8.1` and `xxhash==4.0.2` without altering or upgrading the existing PyTorch installation.
- Verified all core PyTorch Geometric graph data abstractions (`torch_geometric.data.Data`, `torch_geometric.utils.remove_self_loops`).
- Confirmed zero regression across all test suites:
  - **16 / 16 ProteinSolver tests passed**
  - **32 / 32 Phase 2 PDB processing tests passed**
  - **48 / 48 full project tests passed**
- Conducted a non-downloading inspection of official checkpoint distribution sources, identifying the GitLab Container Registry layers (`registry.gitlab.com/ostrokach/proteinsolver:v0.1.25`) containing model `191f05de` (`protein_train/191f05de/e53-s1952148-d93703104.state`) while observing that the legacy HTTP host `models.proteinsolver.org` currently returns an HTTP 522 Cloudflare error.
- Adhered strictly to all user constraints: zero weights downloaded, no GPU setup attempted, no modifications to external modules, and no commits pushed.

---

## 2. Environment Inspection Baseline

Before package changes, the environment state was audited:

- **Operating System:** Windows 11 (`10.0.26300-SP0`)
- **Python Version:** 3.13.14 (tags/v3.13.14:fd17997, Dec 12 2025)
- **PyTorch Version:** 2.11.0+cpu
- **CUDA Availability:** `torch.cuda.is_available() == False` (CPU-only execution verified)
- **Pre-existing Numerical Packages:**
  - `numpy`: 2.2.5
  - `scipy`: 1.17.0
  - `networkx`: 3.6.1
  - `biopython`: 1.88
  - `pydantic`: 2.12.5
  - `pytest`: 9.2.0

---

## 3. Dependency Compatibility & Installation

### Compatibility Evaluation
PyTorch 2.11.0+cpu on Python 3.13 (Windows x86_64) requires a pure Python/PyTorch wheel of PyTorch Geometric that does not require compilation of C++ extensions like `torch-scatter` or `torch-sparse` for standard graph building and basic `MessagePassing` execution.

`torch-geometric==2.8.1` satisfies these requirements cleanly:
- Relies on pure-Python / PyTorch-native indexing operations.
- Requires `xxhash` for graph hashing and caching.
- Compatible with NumPy >= 1.20 and Python >= 3.9.

### Dependency Table

| Package | Pre-Audit Version | Installed Version | Action | Status |
|---|---|---|---|---|
| **Python** | 3.13.14 | 3.13.14 | None (retained) | Compatible |
| **PyTorch** | 2.11.0+cpu | 2.11.0+cpu | None (retained) | Compatible |
| **PyTorch Geometric** | *Not installed* | 2.8.1 | Installed (`torch-geometric`) | Operational |
| **xxhash** | *Not installed* | 4.0.2 | Installed (PyG dependency) | Operational |
| **NumPy** | 2.2.5 | 2.2.5 | None (retained) | Compatible |
| **SciPy** | 1.17.0 | 1.17.0 | None (retained) | Compatible |
| **NetworkX** | 3.6.1 | 3.6.1 | None (retained) | Compatible |
| **Biopython** | 1.88 | 1.88 | None (retained) | Compatible |
| **Pydantic** | 2.12.5 | 2.12.5 | None (retained) | Compatible |

---

## 4. Import & Runtime Verification

Direct import and runtime execution check:
```python
import torch
import torch_geometric
from torch_geometric.data import Data
from torch_geometric.utils import remove_self_loops

# Verify PyTorch & PyG link
edge_index = torch.tensor([[0, 1, 1], [1, 0, 1]], dtype=torch.long)
x = torch.randn(2, 16)
data = Data(x=x, edge_index=edge_index)
edge_index_clean, _ = remove_self_loops(data.edge_index)
assert edge_index_clean.shape[1] == 2
```
Execution succeeded with exit code 0.

---

## 5. Test Suite Verification

### 5.1 ProteinSolver Module Tests
```
python -m pytest tests/sequence_generation/proteinsolver -v
============================= 16 passed in 2.24s ==============================
```
- `test_adapter.py`: 2 passed (adapter contract, multi-candidate generation).
- `test_candidate_converter.py`: 2 passed (schema validation, metadata attachment).
- `test_inference.py`: 3 passed (logits generator, masked state progression, mock edge weights).
- `test_input_converter.py`: 5 passed (graph construction, 2-channel normalized edge attrs, token alignment).
- `test_model_loader.py`: 4 passed (architecture init, state dict loading, missing file exceptions).

### 5.2 Phase 2 Regression Tests
```
python -m pytest tests/input_processing -v
============================= 32 passed in 0.69s ==============================
```
- `test_backbone_extractor.py`: 3 passed
- `test_backbone_validator.py`: 5 passed
- `test_chain_selector.py`: 6 passed
- `test_pdb_parser.py`: 6 passed
- `test_preprocessing.py`: 9 passed
- `test_residue_mapper.py`: 1 passed
- `test_sequence_extractor.py`: 2 passed

### 5.3 Complete Project Suite
```
python -m pytest
============================= 48 passed in 2.61s ==============================
```
100% test pass rate across all 48 unit and integration tests.

---

## 6. Pretrained Checkpoint Availability Audit (Zero-Download)

To determine how real pretrained weights can be acquired for Phase 3A.3 without downloading unapproved files, we inspected official sources:

1. **Legacy Web Server (`http://models.proteinsolver.org/v0.1/`)**:
   - Status: HTTP 522 Cloudflare error (origin web server timeout).
   - Conclusion: Cannot be relied upon as an active direct mirror.

2. **Official GitLab Container Registry (`registry.gitlab.com/ostrokach/proteinsolver`)**:
   - Status: Verified active.
   - Tag: `v0.1.25` (`registry.gitlab.com/ostrokach/proteinsolver:v0.1.25`).
   - Project ID: `11305154`, Registry Repository ID: `978603`.
   - Inspection of Dockerfile: The build process ran `wget -q -r -nH --cut-dirs 1 --reject "index.html*" "http://models.proteinsolver.org/v0.1/"` during image construction.
   - Manifest Analysis: 17 layers, total compressed size 3,194 MB.
   - Model Layer: Layer 13 (`sha256:26990f79b8306dc90d34199c03b1236814b7e80d4677ee5fa15ad70a25690184`, 163.28 MB compressed) packages the repository files and downloaded model states.
   - Model Path inside layer: `protein_train/191f05de/e53-s1952148-d93703104.state` (Model ID `191f05de`).

3. **Architecture and Weight Profile**:
   - Architecture: `ProteinNet` (4 EdgeConv blocks, `hidden_size=128`, `adj_input_size=2`, `x_input_size=21`).
   - Expected uncompressed checkpoint size: ~100-150 MB.

---

## 7. Status and Next Steps

- **Readiness:** The CPU execution environment for ProteinSolver is fully prepared and functional.
- **Git Branch:** `feature/proteinsolver-adapter`
- **Pending Actions:**
  - Await user review of this report.
  - No weights downloaded.
  - No git commits or pushes executed.
  - Phase 3B will not commence until authorized.
