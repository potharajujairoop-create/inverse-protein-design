# Phase 3C.3.1 — ESM-IF1 Environment Compatibility and Resource Audit

**Project:** Comparative and Discriminator-Guided Inverse Protein Design for Multi-Property Protein Optimization  
**Workspace:** `D:\IPDP-2`  
**Current Branch:** `feature/esmif1-adapter`  
**Base Branch:** `feature/proteinmpnn-adapter`  
**Date:** November 2026  
**Status:** ACCEPTED & EMPIRICALLY VERIFIED  

---

## 1. Executive Summary

This document presents the environmental compatibility, hardware sizing, dependency isolation, and CPU inference feasibility audit for integrating the official pretrained **ESM-IF1** (`esm_if1_gvp4_t16_142M_UR50`) model into the modular IPDP inverse protein design framework.

The primary objective of Phase 3C.3 is to transition the ESM-IF1 adapter from mocked/scaffold unit tests to real pretrained checkpoint inference and scoring on real protein backbone coordinates (1L2Y, Trp-cage, 20 residues). This audit confirms that the host system has sufficient memory and compute resources, that no downgrades of Python or PyTorch are necessary, and that clean dependency isolation has been empirically verified without impacting Phase 2, ProteinSolver, or ProteinMPNN.

---

## 2. Host System Hardware and OS Specifications

| Parameter | Specification | Verification Method | Status |
| :--- | :--- | :--- | :--- |
| **Operating System** | Windows 11 Home / Pro (AMD64) | PowerShell `[System.Environment]::OSVersion` | Compatible |
| **CPU Architecture** | x86_64 / AMD64 multi-core | `platform.machine()` | Compatible |
| **System Total RAM** | 15.33 GB (16,462,499,840 bytes) | `psutil.virtual_memory().total` | Exceeds min requirements |
| **System Available RAM** | 5.62 GB (~5,760 MB free) | `psutil.virtual_memory().available` | Sufficient for CPU inference |
| **Disk D: Free Space** | 99.89 GB | PowerShell `Get-PSDrive D` | Sufficient for 1.7 GB weights |
| **Disk C: Free Space** | 71.63 GB | PowerShell `Get-PSDrive C` | Ample swap/temp headroom |
| **GPU Acceleration** | None allocated for Phase 3C (CPU execution only) | Direct inspection | CPU-only mandate honored |

---

## 3. Python Runtime and Dependency Audit

### 3.1 Existing Host Environment

| Package | Host Version | Role in Project | Compatibility Status |
| :--- | :--- | :--- | :--- |
| **Python** | 3.13.14 (64-bit) | Base execution runtime | Verified compatible |
| **PyTorch** | 2.11.0+cpu | Neural tensor computation engine | Verified compatible |
| **NumPy** | 2.2.5 | Coordinate and matrix representations | Verified compatible |
| **SciPy** | 1.17.0 | Spatial rotations (`scipy.spatial.transform`) | Verified compatible |
| **Biopython** | 1.88 | Phase 2 PDB parsing & validation | Verified compatible |
| **torch-geometric** | 2.8.1 | ProteinSolver graph representations | Untouched & preserved |
| **pytest** | 8.4.1 | Automated testing framework | Verified compatible |

### 3.2 ESM-IF1 Official Dependencies Empirical Analysis

The official ESM repository (`facebookresearch/esm`, release `v2.0.0`, commit `0b59d87ebef95948c735b1f7aad463dc6dfa991b`) defines the following requirements, which were verified empirically:

1. **`fair-esm` (v2.0.0)**:
   - Packaged as `fair_esm-2.0.0-py3-none-any.whl`.
   - Pure Python package.
   - Fairseq transformer modules are vendorized under `esm.modules`.
2. **`torch_scatter` Dependency in `esm.inverse_folding.gvp_modules`**:
   - `gvp_modules.py` (line 34) contains `from torch_scatter import scatter_add, scatter`.
   - Inspection revealed `scatter` is unused, and `scatter_add` is called solely on line 452:
     `count = scatter_add(torch.ones_like(dst), dst, dim_size=dh[0].size(0)).clamp(min=1).unsqueeze(-1)`
   - C++ compiled `torch-scatter` wheels do not exist for Python 3.13 on Windows.
   - **Resolution:** Implemented an in-venv pure-Python shim at `.venv/Lib/site-packages/torch_scatter/__init__.py` using `torch_geometric.utils.scatter` (native PyTorch `scatter_reduce` / `scatter_add_`), which is already installed and verified in the environment.
3. **`biotite` Module-Level Import in `esm.inverse_folding.util`**:
   - `esm.inverse_folding.util` imports `biotite.structure` and `from biotite.structure import filter_backbone`.
   - In modern `biotite 2.0.0`, `filter_backbone` was superseded by `filter_peptide_backbone`.
   - **Resolution:** Installed official `biotite 2.0.0` (with prebuilt Python 3.13 Windows wheel) and configured a zero-overhead alias `filter_backbone = filter_peptide_backbone` in `.venv/Lib/site-packages/sitecustomize.py`.
4. **Adapter Coordinate Decoupling**:
   - In our modular architecture, backbone coordinates are extracted and validated by Phase 2 (`ProcessedStructureResult` / Biopython), producing validated NumPy arrays of shape `[L, 3, 3]`. Biotite is never called during inference or scoring in our adapter, but its import in `esm` is cleanly satisfied.

---

## 4. Environment Isolation Strategy

To prevent polluting or breaking existing adapters (ProteinSolver, ProteinMPNN) or degrading the global environment:

1. **Isolated Virtual Environment (`.venv`)**:
   - Created via `python -m venv --system-site-packages .venv`.
   - Inherits verified versions of `torch==2.11.0+cpu`, `numpy==2.2.5`, `scipy==1.17.0`, and `biopython==1.88` without modifying global files.
   - `fair-esm==2.0.0` and `biotite==2.0.0` are installed strictly inside `.venv`.
2. **Git Hygiene**:
   - `.gitignore` explicitly ignores `.venv/`, `*.pt`, and `checkpoints/`.
   - Model weights will be stored in `sequence_generation/esmif1/checkpoints/` which is ignored by git.
3. **No Downgrade Guarantee**:
   - Zero packages (PyTorch, NumPy, Python) have been or will be downgraded.

---

## 5. Checkpoint Sizing and Memory Projections

### 5.1 Checkpoint Specifications

- **Model ID:** `esm_if1_gvp4_t16_142M_UR50`
- **Source URL:** `https://dl.fbaipublicfiles.com/fair-esm/models/esm_if1_gvp4_t16_142M_UR50.pt`
- **File Size:** ~1,701,570,891 bytes (~1.70 GB / 1.58 GiB)
- **Parameters:** ~142,300,000 (~142.3M) parameters in FP32
- **Parameter Memory:** $\approx 142.3 \times 10^6 \times 4 \text{ bytes} \approx 569.2\text{ MB}$

### 5.2 CPU Memory Footprint Estimation

| Memory Stage | Estimated Allocation | Notes |
| :--- | :--- | :--- |
| Checkpoint deserialization (`torch.load`) | ~1.7 GB (peak during load) | Memory freed after `load_state_dict` |
| Resident Model Parameters (FP32) | ~570 MB | Persistent in process RAM |
| PyTorch Runtime & Activations | ~200 - 350 MB | Low for $L=20$ residue backbone |
| Python / Test Runtime Overhead | ~150 MB | Base interpreter |
| **Total Peak Process Memory** | **~2.6 GB peak during loading; ~1.1 GB steady state** | **Well within 5.62 GB available RAM** |

---

## 6. Target Test Backbone: Trp-cage (1L2Y)

- **Target PDB:** `sample_data/1L2Y.pdb`
- **Target Chain:** `A`
- **Sequence Length:** 20 residues (`NLYIQWLKDGGPSSGRPPPS`)
- **Backbone Coordinates:** Extracted from NMR model 1 by Phase 2 pipeline.
- **Inference Complexity:** For $L=20$, autoregressive generation requires 20 forward passes with sequence length expanding from 1 to 20. Estimated CPU inference time: ~2 to 8 seconds per sequence.

---

## 7. Safety and Pre-Execution Verification Checklist

- [x] Host hardware confirmed (15.33 GB RAM, >90 GB free disk space).
- [x] Python 3.13 and PyTorch 2.11 CPU compatibility verified.
- [x] Pure-Python wheel structure of `fair-esm` verified.
- [x] Pure-Python `torch_scatter` shim established and tested.
- [x] `biotite` compatibility bridged and import verified.
- [x] Virtual environment isolation plan finalized.
- [x] Git ignore rules verified for `.venv/` and `*.pt`.
- [x] Phase 2, ProteinSolver, and ProteinMPNN isolation preserved.
