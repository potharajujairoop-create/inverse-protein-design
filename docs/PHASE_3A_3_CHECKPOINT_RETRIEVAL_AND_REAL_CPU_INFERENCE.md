# Phase 3A.3 – Official ProteinSolver Checkpoint Retrieval and Real CPU Inference Report

**Date:** November 2026  
**Repository:** `D:\IPDP-2`  
**Branch:** `feature/proteinsolver-adapter`  

---

## 1. Executive Summary

Phase 3A.3 successfully retrieved the official ProteinSolver pretrained model weights and executed real, non-mocked CPU sequence generation conditioned on a validated 3D backbone structure.

Key milestones achieved:
- **Targeted Single-Layer Retrieval**: Rather than downloading the entire 3.19 GB container image, we directly targeted and streamed Layer 13 (`sha256:26990f79b8306e395cfb3efa90f47e8d1b34af985ecbede5ddcd918aa2aac3ee`, 163.28 MB compressed) from the official GitLab Container Registry (`registry.gitlab.com/ostrokach/proteinsolver:v0.1.25`).
- **Selective Weight Extraction**: Extracted exclusively the target checkpoint `protein_train/191f05de/e53-s1952148-d93703104.state` (2,278,071 bytes / 2.17 MB uncompressed) into `checkpoints/proteinsolver/`.
- **Integrity & Checksum Verification**: Calculated SHA-256 (`1e8272f05ec19041394568c949bbdbf012ee72c1595be7157c4bb0324d0b5727`).
- **Architecture & Strict State Matching**: Implemented the official `ProteinNet` 4-layer EdgeConv architecture in `sequence_generation/proteinsolver/proteinnet.py`. State dict loading achieved a 100% strict match with **0 missing keys and 0 unexpected keys**.
- **Real CPU Inference**: Executed end-to-end design conditioned on Trp-cage (`sample_data/1L2Y.pdb`, 20 residues). Produced fully resolved candidate sequences with genuine pseudo-perplexity scores and `is_mock=False` provenance.
- **Test Suite Pass Rate**: Full regression suite passed with **51 / 51 tests passing** (32 Phase 2 tests, 19 ProteinSolver tests).

---

## 2. Checkpoint Source & Retrieval Method

### Source Specifications
- **Registry Host:** `registry.gitlab.com`
- **Repository:** `ostrokach/proteinsolver` (GitLab Project ID: `11305154`, Registry ID: `978603`)
- **Image Tag:** `v0.1.25`
- **Target Container Member:** `home/jovyan/proteinsolver/notebooks/protein_train/191f05de/e53-s1952148-d93703104.state`
- **Layer Digest:** `sha256:26990f79b8306e395cfb3efa90f47e8d1b34af985ecbede5ddcd918aa2aac3ee`
- **Compressed Layer Size:** 171,211,888 bytes (163.28 MB)

### Selective Retrieval Technique
Using an OCI registry token from `https://gitlab.com/jwt/auth`, the adapter streamed Layer 13 via HTTP chunking and parsed the tarball in-memory using `tarfile.open(mode="r|gz")`. It extracted *only* the single `.state` file (and companion `model.py` reference), terminating the network stream immediately thereafter. This avoided downloading the remaining 3+ GB of container layers.

---

## 3. Checkpoint Artifact Verification

| Property | Value |
|---|---|
| **Local File Path** | `checkpoints/proteinsolver/e53-s1952148-d93703104.state` |
| **File Format** | PyTorch serialized `collections.OrderedDict` state dictionary |
| **Uncompressed Size** | 2,278,071 bytes (2.17 MB) |
| **SHA-256 Checksum** | `1e8272f05ec19041394568c949bbdbf012ee72c1595be7157c4bb0324d0b5727` |
| **Total Tensor Keys** | 45 parameter tensors |
| **Parameter Precision** | `torch.float32` |
| **Device Mapping** | Loaded cleanly to CPU (`map_location='cpu'`) |

---

## 4. Architecture & State Dictionary Compatibility

The checkpoint keys map 1:1 to the 4-layer EdgeConv `ProteinNet` specification:
- `embed_x`: `Embedding(21, 128)` + `Linear(128, 128)` + `LayerNorm(128)`
- `embed_adj`: `Linear(2, 128)` + `Linear(128, 128)` + `LayerNorm(128)`
- `graph_conv_0`: `EdgeConvBatch` (MLP: `Linear(384, 256)` -> `Linear(256, 128)`)
- `graph_conv.0`, `graph_conv.1`, `graph_conv.2`: 3x `EdgeConvBatch` (MLP: `Linear(384, 256)` -> `Linear(256, 128)`)
- `linear_out`: `Linear(128, 20)` (canonical 20 amino acid output logits)

```
load_state_dict result: <All keys matched successfully>
Missing keys: []
Unexpected keys: []
```

---

## 5. Real Pretrained CPU Inference Execution

Conditioned on `sample_data/1L2Y.pdb` (Trp-cage, Chain A, 20 residues, `NLYIQWLKDGGPSSGRPPPS`):

### Multinomial Stochastic Sampling (`temperature=1.0`)
- **Candidate 1**: `KRLKNLLPSDIDKGESSVKG`
  - Candidate ID: `cand_9ba8c5ed7b92`
  - Mean Log Probability: `-2.3689`
  - Pseudo-Perplexity Score: `10.6854`
  - Provenance: `is_mock=False`, `model_name="proteinsolver"`
- **Candidate 2**: `INKDEYLNGIFDKANQVTPS`
  - Candidate ID: `cand_45f856150779`
  - Mean Log Probability: `-2.8431`
  - Pseudo-Perplexity Score: `17.1696`
  - Provenance: `is_mock=False`, `model_name="proteinsolver"`

### MAP Greedy Argmax Sampling (`value_selection_strategy="map"`)
- **Candidate**: `KKLKKLLEKKLKKEGIKLLG`
  - Pseudo-Perplexity Score: `5.5406` (higher confidence than stochastic sampling)
  - Provenance: `is_mock=False`, `model_name="proteinsolver"`

### Sequence Hygiene
- Zero unresolved mask tokens (`-`).
- All residues conform to canonical 20-letter amino acid vocabulary.
- Strict schema compliance with `CandidateRecord` and `ModelProvenanceRecord`.

---

## 6. Test Suite Results

```
python -m pytest
======================= 51 passed, 2 warnings in 5.86s ========================
```
- `tests/input_processing/`: **32 passed** (Phase 2 regression tests)
- `tests/sequence_generation/proteinsolver/`: **19 passed** (16 unit tests + 3 real inference tests)
  - `test_real_checkpoint_loading` (PASSED)
  - `test_real_cpu_inference_e2e` (PASSED)
  - `test_real_cpu_inference_map_greedy` (PASSED)

---

## 7. Current Project Status

- Phase 3A (ProteinSolver Adapter) is complete and verified on CPU.
- Git branch `feature/proteinsolver-adapter` is ready for review.
- Neither ProteinMPNN, ESM-IF1, DGIF, nor the orchestrator have been started.
