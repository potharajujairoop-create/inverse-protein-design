# Phase 3C.3 — ESM-IF1 Real Checkpoint Integration and CPU Inference Validation Report

**Project:** Comparative and Discriminator-Guided Inverse Protein Design for Multi-Property Protein Optimization  
**Workspace:** `D:\IPDP-2`  
**Current Branch:** `feature/esmif1-adapter`  
**Base Branch:** `feature/proteinmpnn-adapter`  
**Date:** November 2026  
**Status:** COMPLETED & VERIFIED (134/134 Tests Passing)  

---

## 1. Executive Summary

Phase 3C.3 successfully integrated the official Facebook Research pretrained **ESM-IF1** checkpoint (`esm_if1_gvp4_t16_142M_UR50.pt`) into the modular inverse protein design adapter and validated real CPU sequence generation and scoring on real protein backbone coordinates.

All validation was performed on the NMR target structure of the 20-residue Trp-cage protein (**1L2Y**, Chain A), parsed and validated through the Phase 2 coordinate pipeline. Five biologically diverse, valid candidate sequences were generated via autoregressive sampling, and both native and generated sequences were scored using the official ESM-IF1 scoring function (`esm.inverse_folding.util.score_sequence`).

Key milestones achieved:
- **Official Checkpoint Verified:** 1,700,450,121 bytes (~1.70 GB), SHA-256: `be4ba36edec22a9bfaa4946ff6b2815f1f19d8a3d7e0eada8b796d5a0eae9fd4`.
- **Zero Package Downgrades:** Preserved host Python 3.13.14, PyTorch 2.11.0+cpu, and NumPy 2.2.5 without environment degradation.
- **Dependency Isolation & Shimming:** Solved Windows C++ extension limitations for `torch_scatter` using native PyTorch/PyG scatter, and bridged `biotite 2.0.0` backwards-compatibility via `sitecustomize.py`.
- **PyTorch 2.6+ Compatibility:** Solved `weights_only=True` unpickling restrictions by registering `argparse.Namespace` in safe globals within `ESMIF1ModelLoader`.
- **Fast CPU Latency:** Single-sequence autoregressive generation completed in **0.85 seconds** on CPU (4.25 seconds for 5 sequences).
- **100% Test Pass Rate:** 134 passed, 0 failed across Phase 2, ProteinSolver, ProteinMPNN, and ESM-IF1.

---

## 2. Host Environment & Sizing Specifications

| Parameter | Specification | Verification Method |
| :--- | :--- | :--- |
| **Operating System** | Windows 11 (AMD64) | `platform.system()`, `platform.release()` |
| **Python Runtime** | 3.13.14 (64-bit) | `sys.version` |
| **PyTorch Engine** | 2.11.0+cpu | `torch.__version__` |
| **NumPy** | 2.2.5 | `numpy.__version__` |
| **SciPy** | 1.17.0 | `scipy.__version__` |
| **Biopython** | 1.88 | `Bio.__version__` |
| **fair-esm** | 2.0.0 | Pure Python wheel (`fair_esm-2.0.0-py3-none-any.whl`) |
| **System RAM** | 15.33 GB total; 5.62 GB available before load | `psutil.virtual_memory()` |
| **Process Memory** | 239.4 MB init $\to$ 2,586.5 MB peak unpickle $\to$ ~1.1 GB steady state | `psutil.Process().memory_info().rss` |

---

## 3. Dependency Isolation and Shimming Architecture

To execute the official ESM-IF1 codebase without modifying official source code or forcing C++ compilation on Windows:

1. **Isolated Virtual Environment (`.venv`)**:
   - Built with `python -m venv --system-site-packages .venv`.
   - Inherits verified base dependencies (`torch`, `numpy`, `scipy`, `biopython`, `torch_geometric`) without contaminating host Python packages.
   - Completely excluded from version control via `.gitignore`.
2. **Pure-Python `torch_scatter` Shim**:
   - `esm.inverse_folding.gvp_modules` (line 34) contains `from torch_scatter import scatter_add, scatter`.
   - Inspection revealed `scatter` was unused, and `scatter_add` was only used for node degree normalization on line 452.
   - Built an in-venv pure Python compatibility module at `.venv/Lib/site-packages/torch_scatter/__init__.py` using `torch_geometric.utils.scatter` (backed by native PyTorch `scatter_reduce` / `scatter_add_`).
3. **`biotite` Module-Level Compatibility**:
   - `esm.inverse_folding.util` imports `from biotite.structure import filter_backbone`. In modern `biotite 2.0.0`, `filter_backbone` was renamed to `filter_peptide_backbone`.
   - Configured zero-overhead alias in `.venv/Lib/site-packages/sitecustomize.py`:
     ```python
     if hasattr(biotite.structure, "filter_peptide_backbone"):
         biotite.structure.filter_backbone = biotite.structure.filter_peptide_backbone
     ```
4. **PyTorch 2.6+ Checkpoint Deserialization**:
   - In PyTorch 2.6+, `torch.load` defaults to `weights_only=True`, blocking legacy Fairseq `argparse.Namespace` metadata in ESM-IF1 weights.
   - Added automatic safe global registration in `sequence_generation/esmif1/model_loader.py`:
     ```python
     if hasattr(torch.serialization, "add_safe_globals"):
         torch.serialization.add_safe_globals([argparse.Namespace])
     ```

---

## 4. Checkpoint Provenance and Verification

The official pretrained model was retrieved directly from Meta AI's public CDN:

- **Source URL:** `https://dl.fbaipublicfiles.com/fair-esm/models/esm_if1_gvp4_t16_142M_UR50.pt`
- **Target File:** `sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt`
- **Exact File Size:** 1,700,450,121 bytes (1.58 GiB)
- **SHA-256 Digest:** `be4ba36edec22a9bfaa4946ff6b2815f1f19d8a3d7e0eada8b796d5a0eae9fd4`
- **Git Safety:** Excluded from git commits via existing `.gitignore` rules (`*.pt`, `checkpoints/`).
- **Manifest:** Stored locally in `sequence_generation/esmif1/checkpoints/checkpoint_manifest.json`.

---

## 5. Model Architecture & Instantiation Telemetry

- **Model Class:** `esm.inverse_folding.gvp_transformer.GVPTransformerModel`
- **Total Trainable Parameters:** 141,662,150 (~141.7M)
- **Encoder Architecture:**
  - GVP Geometric Vector Perceptron Graph Encoder: 4 layers
  - GVP Node Dimension: $(s=512, v=64)$
  - GVP Edge Dimension: $(s=32, v=1)$
- **Decoder Architecture:**
  - Standard autoregressive Transformer: 16 layers
  - Embedding Dimension: 512
  - Feed-forward Dimension: 2048
  - Attention Heads: 8
- **Alphabet Vocabulary:** 35 tokens (official ESM alphabet, including `<cls>`, `<eos>`, `<pad>`, `<mask>`, `<unk>`, and 20 canonical amino acids).
- **Model Load Time:** **5.36 seconds** on CPU.
- **Compute Device:** `cpu` (verified strictly allocated without CUDA dependencies).

---

## 6. Real Inference and Scoring Benchmark on 1L2Y

### 6.1 Target Backbone Structure

- **Target PDB:** `sample_data/1L2Y.pdb` (Trp-cage miniprotein, NMR construct 1).
- **Target Chain:** `A` (20 residues).
- **Native Sequence:** `NLYIQWLKDGGPSSGRPPPS`
- **Native Scoring:**
  - `ll_fullseq`: `-1.7349`
  - `ll_withcoord`: `-1.7349`
  - `perplexity`: `5.6685`

### 6.2 Candidate Generation Results ($N=5$, Temperature = 1.0, Seed = 42)

| Index | Candidate ID | Sequence | Len | Primary Score | ll_fullseq | ll_withcoord | Perplexity | Sequence Identity | Validation |
| :---: | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| Native | - | `NLYIQWLKDGGPSSGRPPPS` | 20 | -1.7349 | -1.7349 | -1.7349 | 5.67 | 100.0% | Valid |
| **1** | `cand_be7a645b9cbb` | `MNAVRWNANGGTQAGTPEPA` | 20 | -1.9349 | -1.9349 | -1.9349 | 6.92 | 30.0% | Valid |
| **2** | `cand_cb15fbd9b4c1` | `FDTARWIQKGGGNAGEPPPP` | 20 | -1.5690 | -1.5690 | -1.5690 | 4.80 | 35.0% | Valid |
| **3** | `cand_81419c7b6dda` | `MADRRWYKRGGYNAGERAPA` | 20 | -1.7001 | -1.7001 | -1.7001 | 5.47 | 30.0% | Valid |
| **4** | `cand_ac9a0677e5a8` | `ASKKQWLDRGGQKAGQPAPK` | 20 | -1.5448 | -1.5448 | -1.5448 | 4.69 | 40.0% | Valid |
| **5** | `cand_1622fe3508fc` | `QGNESWAEKGGLLAGAPAPP` | 20 | -1.6112 | -1.6112 | -1.6112 | 5.01 | 30.0% | Valid |

### 6.3 Biological and Structural Analysis of Generated Candidates

1. **Hydrophobic Core Conservation:**
   - Residue 6 (`Trp6` / `W6`), the indispensable central hydrophobic core anchor of the Trp-cage fold, is strictly conserved in all 5 generated variants (`W6` in Candidates 1, 2, 3, 4, 5).
2. **Turn Motif Conservation:**
   - Residues 10-11 (`Gly10-Gly11` / `GG`), which form the structural 3/10 turn linking the $\alpha$-helix to the polyproline-II helix, are strictly conserved across 100% of generated candidates.
3. **Polyproline C-Terminal Tail:**
   - The proline-rich C-terminal capping motif (`PPPS` in native) is populated by canonical proline clusters across all designs (`-PEPA`, `-PPPP`, `-RAPA`, `-PAPK`, `-PAPP`), faithfully preserving the tertiary contact stabilizing the Trp sidechain.
4. **Thermodynamic Statistical Fit:**
   - Candidate 4 (`ASKKQWLDRGGQKAGQPAPK`) achieved an average log-likelihood of **-1.5448** (Perplexity: **4.69**), which represents a higher conditional likelihood under the ESM-IF1 distribution than the native sequence itself (-1.7349, PPL: 5.67).

---

## 7. Performance and Latency Metrics

| Operation | Measurement | Details |
| :--- | :--- | :--- |
| **Model Deserialization & Load** | 5.36 seconds | `ESMIF1ModelLoader.load_model()` with safe globals |
| **Native Sequence Scoring** | 0.305 seconds | `score_sequence_official` on 20 residues |
| **Candidate Generation (5 seqs)** | 4.25 seconds total | Autoregressive sampling (20 tokens $\times$ 5 seqs) |
| **Mean Inference Latency** | **0.85 seconds / sequence** | CPU single-thread execution |
| **Peak Process RAM** | 2,586.5 MB (~2.5 GB) | Peak occurred during model unpickling; well under 5.6 GB limit |

---

## 8. Machine-Readable Validation Artifacts

The complete validation run results were exported in standardized machine-readable formats:
1. `results/esmif1_1l2y_cpu_inference.json`: Complete benchmark JSON with system hardware, model provenance, checkpoint SHA-256, target PDB metadata, native scores, and candidate dictionaries.
2. `results/esmif1_1l2y_cpu_inference.csv`: Tabular candidate records containing sequence, length, scores, perplexity, sequence identity, and validation status.

---

## 9. Test Suite Verification & Project Non-Regression

The complete test suite was executed using pytest across the entire workspace:

```bash
.\.venv\Scripts\python.exe -m pytest tests/
```

### Test Suite Summary:

| Subsystem | Test Module | Test Count | Status |
| :--- | :--- | :---: | :---: |
| **Phase 2** | `tests/input_processing/` | 32 | **32 PASSED** |
| **Phase 3A** | `tests/sequence_generation/proteinsolver/` | 19 | **19 PASSED** |
| **Phase 3B** | `tests/sequence_generation/proteinmpnn/` | 38 | **38 PASSED** |
| **Phase 3C** | `tests/sequence_generation/esmif1/` | 45 | **45 PASSED** |
| **Total** | Entire Workspace | **134** | **134 PASSED (100%)** |

All existing Phase 2 PDB processing modules, ProteinSolver adapter modules, ProteinMPNN adapter modules, and shared schemas remain 100% intact and untouched.

---

## 10. Verification Checklist & Gate Acceptance

- [x] Environment compatibility audited and recorded in `docs/PHASE_3C_3_1_ESMIF1_ENVIRONMENT_COMPATIBILITY.md`.
- [x] Zero package downgrades of host Python (3.13.14), PyTorch (2.11.0+cpu), or NumPy (2.2.5).
- [x] Official pretrained checkpoint `esm_if1_gvp4_t16_142M_UR50.pt` acquired and verified (SHA-256: `be4ba3...`, 1.70 GB).
- [x] Checkpoint and `.venv` safely excluded from Git tracking via `.gitignore`.
- [x] Official model successfully loaded via `ESMIF1ModelLoader` on CPU (141.7M parameters).
- [x] Real sequence generation executed on 1L2Y backbone, producing 5 canonical 20-residue candidates.
- [x] Real official scoring executed on 1L2Y, recording `ll_fullseq`, `ll_withcoord`, and perplexity.
- [x] Standard machine-readable artifacts saved to `results/esmif1_1l2y_cpu_inference.json` and `.csv`.
- [x] Automated test suite expanded with `tests/sequence_generation/esmif1/test_real_inference.py`.
- [x] All 134 regression tests passed with 0 failures.
- [x] Ready for Phase 3C.4 Git Finalization.
