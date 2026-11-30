# Stage 2B – Step 4: Google Colab ESMFold Export/Import Integration

## 1. Overview & Operational Architecture

Proteonova (IPDP-2) runs locally on standard CPU hardware to intake structures, run multi-model baseline sequence generation (ProteinSolver, ProteinMPNN, ESM-IF1), and evaluate physicochemical properties. Downstream 3D structure prediction using **ESMFold** requires substantial GPU memory (~15+ GB VRAM).

To keep the platform accessible without requiring expensive local workstation GPUs or compromising local stability, 3D structure prediction is decoupled into an asynchronous, authenticated export/import bridge connecting local Proteonova jobs to Google Colab GPU instances.

```
┌────────────────────────────────────────────────────────────────────────────────────────────────────────┐
│                                Proteonova <-> Google Colab GPU Pipeline                                │
│                                                                                                        │
│  [Local Proteonova (CPU)]                                                                              │
│    │                                                                                                   │
│    ├──► 1. POST /api/generation/{generation_id}/export/colab                                           │
│    │      - Validates baseline generation completion and candidate validation status                   │
│    │      - Preserves candidate IDs (cand_<sha12>), native model scores, and full provenance           │
│    │      - Generates export bundle: {generation_id}_colab_export.zip                                  │
│    │        ├── candidates.fasta (candidate IDs + sequences)                                           │
│    │        ├── sequences.fasta (deduplicated SHA-256 hashes + sequences)                              │
│    │        ├── manifest.json (generation metadata, provenance, candidate list)                        │
│    │        ├── target_metadata.json (native target backbone coordinates & validation info)             │
│    │        └── README.md (execution instructions)                                                     │
│    │                                                                                                   │
│    ▼ (User uploads bundle to Google Colab)                                                             │
│  [Google Colab (GPU Session: T4 / V100 / A100)]                                                         │
│    │                                                                                                   │
│    ├──► 2. Execute notebooks/colab_esmfold_batch.ipynb                                                 │
│    │      - Inspects GPU hardware and verifies CUDA availability                                       │
│    │      - Performs pre-extraction safety checks on uploaded archive                                  │
│    │      - Validates sequence SHA-256 hashes against manifest                                         │
│    │      - Loads ESMFold (esmfold_v1) once onto GPU memory                                            │
│    │      - Infers structures sequentially with CUDA Out-Of-Memory (OOM) recovery                      │
│    │      - Extracts per-residue pLDDT confidence metrics from CA B-factors                            │
│    │      - Packages results ZIP: {batch_id}_colab_results.zip                                         │
│    │                                                                                                   │
│    ▼ (User downloads results ZIP and imports to Proteonova)                                            │
│  [Local Proteonova (CPU)]                                                                              │
│    │                                                                                                   │
│    └──► 3. POST /api/generation/{generation_id}/import/colab                                           │
│           - Inspects ZIP with SecureZipExtractor (Zip Slip, bombs, absolute paths, symlinks)          │
│           - Confirms generation ID and matches candidate IDs against original generation job           │
│           - Inspects all chains in predicted PDBs without assuming single-chain 'A'                    │
│           - Validates CA coordinate presence, finiteness, non-emptiness, and sequence concordance      │
│           - Enforces scientific mock quarantine policy (rejects mock unless allow_mock=True)           │
│           - Stores structures safely in results/predicted_structures/{generation_id}/                  │
│           - Updates candidate records with mean_plddt and predicted_structure_path                     │
│           - Never overwrites the original target PDB structure                                         │
└────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 2. API Endpoints and Schemas

### Endpoints Implemented

| Method | Path | Summary | Success Status | Request / Parameters | Response Schema |
| :--- | :--- | :--- | :---: | :--- | :--- |
| `POST` | `/api/generation/{generation_id}/export/colab` | Generate export bundle | `200 OK` | `generation_id` (path) | [`ColabExportResponse`](file:///d:/IPDP-2/backend/schemas/colab.py) |
| `GET` | `/api/generation/{generation_id}/export/colab/download` | Download export ZIP archive | `200 OK` | `generation_id` (path) | `FileResponse` (`application/zip`) |
| `POST` | `/api/generation/{generation_id}/import/colab` | Ingest Colab results archive | `200 OK` | `generation_id` (path), `file` (multipart ZIP) | [`ColabImportResponse`](file:///d:/IPDP-2/backend/schemas/colab.py) |
| `GET` | `/api/generation/{generation_id}/import/colab/status` | Retrieve prediction status | `200 OK` | `generation_id` (path) | [`ColabPredictionStatusResponse`](file:///d:/IPDP-2/backend/schemas/colab.py) |

### Request & Response Schemas

#### Export Response (`ColabExportResponse`)
```json
{
  "generation_id": "gen_20261112_001",
  "batch_id": "batch-export-gen_20261112_001",
  "target_structure_id": "1l2y_a_model0",
  "selected_chain": "A",
  "model_index": 0,
  "target_sequence_length": 20,
  "total_candidates_in_job": 3,
  "exported_candidates_count": 2,
  "excluded_candidates_count": 1,
  "export_zip_filename": "gen_20261112_001_colab_export.zip",
  "download_url": "/api/generation/gen_20261112_001/export/colab/download",
  "exported_candidates": [
    {
      "candidate_id": "cand_native_001",
      "sequence": "NLYIQWLKDGGPSSGRPPPS",
      "sequence_sha256": "4a7d...3f1c",
      "sequence_length": 20,
      "identical_to_target": true,
      "source_models": ["proteinsolver", "proteinmpnn"],
      "model_scores": {
        "proteinsolver": 1.15,
        "proteinmpnn": 1.25
      }
    }
  ],
  "excluded_candidates": [
    {
      "candidate_id": "cand_invalid_003",
      "sequence": "NLYIQWLKDGGPSSGRPPPB",
      "reason": "Candidate sequence contains non-canonical residue symbols: ['B']."
    }
  ],
  "created_at": "2026-11-12T05:30:00Z"
}
```

#### Import Response (`ColabImportResponse`)
```json
{
  "generation_id": "gen_20261112_001",
  "batch_id": "batch-export-gen_20261112_001",
  "status": "completed",
  "total_candidates_in_archive": 2,
  "imported_count": 2,
  "failed_count": 0,
  "skipped_count": 0,
  "items": [
    {
      "candidate_id": "cand_native_001",
      "status": "imported",
      "chain_id": "A",
      "sequence_concordance": true,
      "mean_plddt": 88.5,
      "structure_file": "cand_native_001.pdb",
      "predicted_structure_path": "results/predicted_structures/gen_20261112_001/cand_native_001.pdb",
      "error_message": null
    }
  ],
  "timestamp": "2026-11-12T05:40:00Z"
}
```

---

## 3. ZIP Bundle Specifications

### Export Bundle Layout (`{generation_id}_colab_export.zip`)
```
gen_20261112_001_colab_export.zip
├── candidates.fasta        # FASTA file with candidate IDs as headers
├── sequences.fasta         # FASTA file with SHA-256 hashes as headers (for deduplicated GPU runs)
├── manifest.json           # Comprehensive JSON manifest tracking candidates & provenance
├── target_metadata.json    # Target structure validation & compatibility metadata
└── README.md               # Google Colab execution walkthrough
```

### Return Results Archive Layout (`{batch_id}_colab_results.zip`)
```
batch-export-gen_20261112_001_colab_results.zip
├── manifest.json           # Return manifest with per-candidate execution status & pLDDT
├── cand_native_001.pdb     # Predicted 3D structure for Candidate 1
├── cand_novel_002.pdb      # Predicted 3D structure for Candidate 2
└── ...
```

---

## 4. Google Colab Execution Instructions

1. **Open Colab:** Launch [Google Colab](https://colab.research.google.com/) and load `notebooks/colab_esmfold_batch.ipynb`.
2. **GPU Hardware:** Navigate to `Runtime` -> `Change runtime type` and select a GPU accelerator (Nvidia T4, V100, or A100).
3. **Verify Environment (Cell 1):** Execute Cell 1. If no GPU is attached, the notebook displays a prominent warning and halts.
4. **Install Dependencies (Cell 2):** Installs `fair-esm` and `biopython`.
5. **Upload Bundle (Cell 3):** Run Cell 3 and upload `{generation_id}_colab_export.zip`. The notebook defensively extracts files, rejecting any archive with path traversal (`../`) or absolute paths.
6. **Input Validation (Cell 4):** Parses `manifest.json`, validates all sequence SHA-256 hashes, and checks for canonical 20-amino-acid characters.
7. **Load ESMFold (Cell 5):** Loads `esmfold_v1` once into GPU memory.
8. **Sequential Inference (Cell 6):** Iterates over unique sequence hashes, atomic checkpoint persistence to `checkpoints/<sha>.pdb`, and CUDA OOM recovery.
9. **Build Return Bundle (Cell 7 & 8):** Assembles `{candidate_id}.pdb` files and `manifest.json`, creating `{batch_id}_colab_results.zip`, and triggers automatic browser download.
10. **Import to Proteonova:** In Proteonova, upload the ZIP archive via `POST /api/generation/{generation_id}/import/colab`.

---

## 5. GPU Requirements & Memory Scaling

| Hardware | VRAM | Max Sequence Length | Concurrency | OOM Behavior |
| :--- | :---: | :---: | :---: | :--- |
| **Nvidia T4 (Colab Free)** | 15–16 GB | ~400 residues | Sequential (1 at a time) | Clears CUDA cache (`torch.cuda.empty_cache()`), records candidate failure, continues next |
| **Nvidia V100 (Colab Pro)** | 16–32 GB | ~600 residues | Sequential (1 at a time) | Checkpoint resume recovers completed candidates |
| **Nvidia A100 (Colab Pro+)** | 40–80 GB | ~1,000+ residues | Sequential (1 at a time) | Full throughput across large batches |

---

## 6. Defensive Safety & Failure Handling

1. **Path Traversal & Archive Security:** Handled by [`SecureZipExtractor`](file:///d:/IPDP-2/structure_prediction/zip_security.py). Any ZIP member containing `..`, absolute Windows drive letters (`C:\`), UNC paths (`\\server\share`), root slashes (`/`), duplicate filenames, or symlink attributes is rejected before extraction. Member counts (>1,000), single-file sizes (>50 MB), and total uncompressed archive limits (>200 MB) are strictly enforced.
2. **Mandatory Generation Identity in Manifest:** The import archive's `manifest.json` must contain a non-empty `generation_id` string matching the target generation job exactly. There is no fallback to `batch_id` or inference of generation identity. Missing, malformed, or mismatched generation IDs are rejected with HTTP 400.
3. **Mandatory Sequence & SHA-256 Manifest Verification:** For every candidate in the manifest, both `sequence` and `sequence_sha256` are strictly mandatory. Sequences are checked for canonical 20-amino-acid validity and compared against the original generation candidate record. SHA-256 hashes are recomputed and verified against the authentic candidate record.
4. **Multiple-Model PDB Policy:** The parser inspects `MODEL` and `ENDMDL` boundaries. Predictions with multiple `MODEL` blocks are rejected as ambiguous multi-model PDBs. Colab ESMFold structure import strictly requires single-model PDBs.
5. **Deterministic Alternate-Location (altLoc) Selection:**
   - Detects and rejects conflicting residue identities (e.g. `ALA` vs `GLY`) at the same sequence position within a chain.
   - For valid alternate conformers of the same residue:
     1. Blank or shared alternate-location records (`altLoc in ('', ' ')`) are preferred.
     2. If all records have explicit altLoc indicators, the conformer with the highest occupancy is selected.
     3. If occupancies are equal, ties are broken deterministically by alphabetical order of `altLoc` (e.g. conformer 'A' before 'B').
   - Never duplicates a residue because of multiple conformers.
6. **Validation of Previously Completed Predictions:** When a re-import attempt fails for a candidate that was previously marked `completed`, the system validates the existing on-disk PDB (existence, readability, non-emptiness, coordinate finiteness, single model, and exact sequence match against the original candidate). Only genuinely intact and valid existing predictions are protected from regression. Corrupted, empty, or sequence-mismatched on-disk files are not protected.
7. **Application-Level Upload Limit & Production Ingress Recommendation:** Uploads are streamed in bounded 64 KB chunks up to a configurable maximum size (`PROTEONOVA_MAX_COLAB_UPLOAD_SIZE`, default 50 MB), raising HTTP 413 (`HTTP_413_CONTENT_TOO_LARGE`) upon exceeding the limit, with all temporary workspaces purged in `finally:`. In production deployment, reverse proxies (e.g. Nginx `client_max_body_size 50m;`) should independently enforce this limit at the perimeter to prevent unbounded multipart request spooling.
8. **Multi-Chain Discovery & Ambiguity Rejection:** The importer does **not** assume chain A. It inspects all chains in the predicted PDB. If multiple chains match the candidate sequence exactly (e.g., identical homodimers), the structure is rejected as ambiguous with explicit diagnostics.
9. **Sequence Concordance:** Candidate sequence is derived strictly from C-alpha coordinate records (`ATOM ... CA`) and compared with 100% exact equality against the original candidate sequence. Numbering gaps and missing coordinates are rejected without silent truncation. `SEQRES` is never used to manufacture missing coordinates.
10. **Scientific Mock Quarantine:** Any PDB containing `REMARK 999 SYNTHETIC TEST FIXTURE` or marked as mock is rejected unless `allow_mock=True` is explicitly configured.
11. **Target Structure Immutability:** Original target PDB files are strictly read-only. Predicted structures are stored in isolated paths under `results/predicted_structures/{generation_id}/`.
12. **Information Leakage Prevention:** Server exceptions, internal drive letters, and checkpoint paths are sanitized before reaching HTTP responses.

---

## 7. Exact Distinction Between Mocked Tests and Actual GPU Predictions

- **Automated Test Suite (`tests/backend/test_colab_api.py`):**
  - Uses simulated PDB coordinate fixtures with realistic C-alpha atom records and B-factors.
  - Executes completely offline on CPU in seconds without contacting Google Colab, without downloading the 3B-parameter ESMFold checkpoint (~15 GB), and without requiring PyTorch CUDA support.
  - Explicitly designated as test doubles.
- **Production Google Colab Workflow (`notebooks/colab_esmfold_batch.ipynb`):**
  - Executes authentic neural network inference using `esm.pretrained.esmfold_v1()` on actual Nvidia GPUs.
  - Never fabricates coordinates, never uses mock predictors, and never claims successful prediction unless ESMFold produces real structural output.
- **Operational Verification Note:**
  - Actual ESMFold GPU inference has not yet been executed in this integration phase; all local repository verifications are conducted using CPU-safe test doubles and deterministic fixtures.

---

## 8. Known Limitations

1. **Asynchronous Manual Handoff:** The export and import workflow currently relies on manual file transfer (uploading export ZIP to Colab, downloading results ZIP to local machine). Direct webhook/cloud bucket integration can be added in future stages.
2. **Single-Chain Folding:** ESMFold batch prediction in the Colab notebook is structured for monomeric candidate sequence prediction. Multimeric complexes require specialized multimer predictors.
