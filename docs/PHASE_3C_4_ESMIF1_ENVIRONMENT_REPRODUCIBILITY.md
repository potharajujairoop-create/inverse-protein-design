# Phase 3C.4 — ESM-IF1 Environment Reproducibility and Dependency Specification

**Project:** Comparative and Discriminator-Guided Inverse Protein Design for Multi-Property Protein Optimization  
**Workspace:** `D:\IPDP-2`  
**Current Branch:** `feature/esmif1-adapter`  
**Base Branch:** `feature/proteinmpnn-adapter`  
**Date:** November 2026  
**Status:** COMPLETED & VERIFIED  

---

## 1. Overview and Scope

This document specifies the exact environment configuration, dependency architecture, and execution shims required to run the official Facebook Research **ESM-IF1** inverse folding model on CPU under Windows 11.

Because ESM-IF1 relies on legacy Fairseq conventions and references C++ extension packages (`torch-scatter`) that lack prebuilt Windows binaries for Python 3.13 / PyTorch 2.11, an isolated overlay virtual environment with zero-overhead shimming was established. This specification provides full reproducibility instructions for developers or evaluators replicating this environment.

---

## 2. System and Runtime Versions

| Component | Version | Source / Role |
| :--- | :--- | :--- |
| **Operating System** | Windows 11 Home / Pro (AMD64) | Host OS |
| **Python** | 3.13.14 (64-bit) | Base language runtime |
| **PyTorch Engine** | 2.11.0+cpu | Host package (inherited via `--system-site-packages`) |
| **NumPy** | 2.2.5 | Host package (inherited via `--system-site-packages`) |
| **SciPy** | 1.17.0 | Host package (inherited via `--system-site-packages`) |
| **Biopython** | 1.88 | Host package (inherited via `--system-site-packages`) |
| **torch-geometric** | 2.8.1 | Host package (inherited via `--system-site-packages`) |
| **pydantic** | 2.12.5 | Host package (inherited via `--system-site-packages`) |
| **pytest** | 9.2.0 | Host package (inherited via `--system-site-packages`) |
| **fair-esm** | 2.0.0 | In-venv pure-Python wheel (`fair_esm-2.0.0-py3-none-any.whl`) |
| **biotite** | 2.0.0 | In-venv Windows wheel (`biotite-2.0.0-cp313-cp313-win_amd64.whl`) |
| **biotraj** | 1.2.2 | In-venv wheel (dependency of biotite) |
| **msgpack** | 1.2.4 | In-venv wheel (dependency of biotite) |

---

## 3. Virtual Environment Architecture (`--system-site-packages`)

### 3.1 Hybrid Overlay Design

The execution environment is created using:
```bash
python -m venv --system-site-packages .venv
```

**Implications:**
1. The `.venv` environment is **not** a completely isolated or hermetic silo. It explicitly overlays and inherits the heavy numerical packages (`torch`, `numpy`, `scipy`, `biopython`, `torch-geometric`) already installed in the host Python environment.
2. This approach avoids duplicate multi-gigabyte PyTorch installations and prevents binary ABI version mismatches between project modules.
3. Packages installed specifically inside `.venv` (`fair-esm`, `biotite`, and local shims) reside exclusively in `.venv/Lib/site-packages/` and do not modify or pollute the host system.
4. `.venv/` is strictly ignored by version control (`.gitignore:31:.venv`).

---

## 4. Pure-Python `torch_scatter` Compatibility Shim

### 4.1 Problem Analysis
In `esm.inverse_folding.gvp_modules` (line 34):
```python
from torch_scatter import scatter_add, scatter
```
Building `torch-scatter` from source on Windows with Python 3.13 requires Microsoft Visual C++ Build Tools and PyTorch C++ extension compilation, which fails on systems without local C++ toolchains.

Inspection of the entire ESM codebase revealed:
- `scatter` is imported but **never called**.
- `scatter_add` is called exclusively on line 452 of `gvp_modules.py` to normalize node feature sums by node degree:
  ```python
  count = scatter_add(torch.ones_like(dst), dst, dim_size=dh[0].size(0)).clamp(min=1).unsqueeze(-1)
  ```

### 4.2 Implementation
A lightweight pure-Python shim was deployed at `.venv/Lib/site-packages/torch_scatter/__init__.py`:
```python
"""Pure-Python / PyG compatibility shim for torch_scatter on platforms without prebuilt C++ extensions."""
from typing import Optional
import torch

try:
    import torch_geometric.utils as pyg_utils

    def scatter_sum(src: torch.Tensor, index: torch.Tensor, dim: int = -1,
                    out: Optional[torch.Tensor] = None,
                    dim_size: Optional[int] = None) -> torch.Tensor:
        return pyg_utils.scatter(src, index, dim=dim, dim_size=dim_size, reduce="sum")

    def scatter(src: torch.Tensor, index: torch.Tensor, dim: int = -1,
                out: Optional[torch.Tensor] = None,
                dim_size: Optional[int] = None,
                reduce: str = "sum") -> torch.Tensor:
        return pyg_utils.scatter(src, index, dim=dim, dim_size=dim_size, reduce=reduce)

    scatter_add = scatter_sum

except ImportError:
    def scatter_sum(src: torch.Tensor, index: torch.Tensor, dim: int = -1,
                    out: Optional[torch.Tensor] = None,
                    dim_size: Optional[int] = None) -> torch.Tensor:
        dim = dim % src.dim()
        if dim_size is None:
            dim_size = int(index.max().item()) + 1 if index.numel() > 0 else 0
        if out is None:
            shape = list(src.shape)
            shape[dim] = dim_size
            out = torch.zeros(shape, dtype=src.dtype, device=src.device)
        return out.scatter_add_(dim, index, src)

    def scatter(src: torch.Tensor, index: torch.Tensor, dim: int = -1,
                out: Optional[torch.Tensor] = None,
                dim_size: Optional[int] = None,
                reduce: str = "sum") -> torch.Tensor:
        if reduce in ("sum", "add"):
            return scatter_sum(src, index, dim=dim, out=out, dim_size=dim_size)
        raise NotImplementedError(f"Reduction {reduce} not implemented in fallback shim")

    scatter_add = scatter_sum

__all__ = ["scatter", "scatter_add", "scatter_sum"]
```

This delegates directly to `torch_geometric.utils.scatter` (backed by native PyTorch `scatter_reduce` / `scatter_add_`), satisfying 100% of ESM-IF1's operations with zero C++ compilation.

---

## 5. Biotite Compatibility Bridge

### 5.1 Problem Analysis
`esm.inverse_folding.util` (line 12) imports:
```python
from biotite.structure import filter_backbone
```
In `biotite 2.0.0` (which provides prebuilt Windows wheels for Python 3.13), `filter_backbone` was renamed to `filter_peptide_backbone`. Older `biotite < 1.0` releases require manual C/Cython compilation and fail on Windows.

### 5.2 Implementation
A non-invasive Python startup hook was deployed at `.venv/Lib/site-packages/sitecustomize.py`:
```python
try:
    import biotite.structure
    if not hasattr(biotite.structure, "filter_backbone"):
        if hasattr(biotite.structure, "filter_peptide_backbone"):
            biotite.structure.filter_backbone = biotite.structure.filter_peptide_backbone
except Exception:
    pass
```

Because Python automatically loads `sitecustomize.py` upon interpreter startup, `from biotite.structure import filter_backbone` succeeds with zero overhead and without modifying ESM source code.

---

## 6. PyTorch 2.6+ Checkpoint Deserialization Policy

In PyTorch 2.6+, `torch.load` defaults to `weights_only=True`. The official ESM-IF1 checkpoint stores model hyperparameter metadata using `argparse.Namespace`, causing PyTorch's default unpickler to raise an `UnpicklingError`.

In [`sequence_generation/esmif1/model_loader.py`](file:///D:/IPDP-2/sequence_generation/esmif1/model_loader.py), this is cleanly handled prior to invoking the official loader:
```python
import argparse
if hasattr(torch.serialization, "add_safe_globals"):
    torch.serialization.add_safe_globals([argparse.Namespace])
```
This preserves strict safe-unpickling standards while allowing the official Facebook Research checkpoint to load smoothly on PyTorch 2.6+.

---

## 7. Step-by-Step Environment Replication Guide

To recreate this environment from scratch on a new machine:

```powershell
# 1. Create overlay virtual environment
python -m venv --system-site-packages .venv

# 2. Install pure-Python fair-esm and prebuilt biotite
.\.venv\Scripts\python.exe -m pip install fair-esm==2.0.0 biotite==2.0.0

# 3. Create torch_scatter compatibility shim
New-Item -ItemType Directory -Force -Path .venv\Lib\site-packages\torch_scatter
# Place the pure-Python __init__.py shown in Section 4.2 into .venv\Lib\site-packages\torch_scatter\__init__.py

# 4. Create sitecustomize.py for biotite bridge
# Place the snippet shown in Section 5.2 into .venv\Lib\site-packages\sitecustomize.py

# 5. Verify environment imports
.\.venv\Scripts\python.exe -c "import esm; import esm.inverse_folding; from esm.pretrained import load_model_and_alphabet_local; print('ESM-IF1 ready!')"
```

---

## 8. Known Windows-Specific Limitations

1. **Path Separator Conventions:**
   - Always wrap Windows filesystem paths in `Path` or use raw strings (`r"..."`) to avoid backslash escaping issues.
2. **CPU Multiprocessing:**
   - Under Windows, PyTorch DataLoader multiprocessing uses `spawn` instead of `fork`. For Phase 3C CPU inference on miniproteins ($L=20$), batch size 1 single-thread inference is fastest (0.85s/seq) and avoids inter-process serialization overhead.
3. **No GPU Acceleration in Phase 3C:**
   - CPU-only execution was verified. CUDA execution is reserved for subsequent remote GPU mentor workloads if allocated.
