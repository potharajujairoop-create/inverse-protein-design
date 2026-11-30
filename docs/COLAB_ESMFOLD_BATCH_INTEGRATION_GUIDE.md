# Google Colab ESMFold Batch Integration Guide

## 1. Overview & Operational Architecture

IPDP-2 operates as a local CPU-only inverse protein design platform. 3D structure predictions using **ESMFold** are decoupled from local execution and conducted asynchronously on Google Colab GPU instances operated by a mentor.

This guide details the end-to-end procedure for exporting candidates, running batch GPU inference, and ingesting the results back into IPDP-2's persistent SQLite/filesystem cache.

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│                                 Colab Batch Workflow                                   │
│                                                                                        │
│  [Local IPDP-2 (CPU)]                                                                  │
│    │                                                                                   │
│    ├──► 1. Batch Export ──► batch-export-*.zip (manifest.json + sequences.fasta)       │
│    │                             │                                                     │
│    │                             ▼ (Send file to Mentor)                               │
│  [Google Colab (Mentor GPU)] ◄───┘                                                     │
│    │                                                                                   │
│    ├──► 2. Run colab_esmfold_batch.ipynb                                               │
│    │      - Validates manifest & sequence SHA-256 hashes                               │
│    │      - Loads ESMFold once (CUDA single-session)                                   │
│    │      - Sequential inference with CUDA OOM recovery                                │
│    │      - Extracts pLDDT from C-alpha B-factors                                      │
│    │      - Packages return bundle ──► batch-export-*_colab_results.zip                │
│    │                                         │                                         │
│    │                                         ▼ (Send file back to Operator)            │
│  [Local IPDP-2 (CPU)] ◄──────────────────────┘                                         │
│    │                                                                                   │
│    └──► 3. Batch Import (StructurePredictionBatchImporter)                             │
│           - Verifies ZIP safety (Zip Slip, bombs, symlinks)                            │
│           - Validates structure parseability & C-alpha resolution                      │
│           - Validates sequence concordance & mock quarantine                           │
│           - Stores in StructurePredictionCache (SQLite + FS)                           │
│           - Enables instant local retrieval & StructuralComparator scoring             │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Roles, Responsibilities & Security Boundaries

* **Local Operator:**
  * Runs candidate sequence generation locally.
  * Generates export bundle using `StructurePredictionBatchExporter`.
  * Ingests returned ZIP using `StructurePredictionBatchImporter`.
  * **Never** requests, handles, or stores the mentor's Colab or Google account credentials.
* **Mentor (Colab GPU Operator):**
  * Opens `notebooks/colab_esmfold_batch.ipynb` on Google Colab.
  * Connects to a standard GPU runtime (T4, V100, or A100).
  * Uploads the export bundle and executes the sequential inference pipeline.
  * Returns the generated `<batch_id>_colab_results.zip` to the operator.

---

## 3. GPU Sizing and Memory Recommendations

| GPU Model | Total VRAM | Recommended Max Sequence Length | Concurrency |
| :--- | :---: | :---: | :---: |
| **Nvidia T4** (Free Colab tier) | 15–16 GB | Up to ~400 residues | Sequential (1 at a time) |
| **Nvidia V100** (Colab Pro) | 16–32 GB | Up to ~600 residues | Sequential (1 at a time) |
| **Nvidia A100** (Colab Pro+) | 40–80 GB | Up to ~1,000+ residues | Sequential (1 at a time) |

> **OOM Resilience & Checkpoint Resume:** The Colab notebook catches `torch.cuda.OutOfMemoryError` on a per-sequence basis, clears the CUDA cache via `torch.cuda.empty_cache()`, records the failure diagnostic in the manifest, and continues processing the remaining sequences in the batch without losing successful outputs.
>
> Furthermore, each successfully computed sequence is atomically persisted to `checkpoints/<sha256>.pdb` and `checkpoints/<sha256>_meta.json`. If a session disconnects or is restarted, re-running Cell 6 automatically validates existing checkpoints (verifying sequence length concordance, non-empty coordinates, and valid pLDDT ranges) and safely resumes execution without re-inferring completed sequences or dropping candidates from the return manifest.

---

## 4. Archive Layouts & Schemas

### A. Export Archive (`batch-export-*.zip`)
```
batch-export-20261110-180000-sample1.zip
├── manifest.json
└── sequences.fasta
```

#### Manifest Schema (`manifest.json`):
* `api_version`: `"1.0"`
* `batch_id`: Unique batch identifier string
* `created_at`: ISO 8601 UTC timestamp
* `predictor_requested`: Target model name (e.g. `"esmfold"`)
* `predictor_version`: Target model version string
* `checkpoint_version`: Optional checkpoint version
* `candidate_count`: Total candidates in the batch
* `unique_sequence_count`: Unique amino acid sequences (deduplicated)
* `target_ids`: List of target identifiers
* `candidates`: Array of candidate descriptor objects:
  * `target_id`, `candidate_id`, `sequence_sha256`, `sequence_length`, `parameters`, `requested_output_format`, `expected_cache_key`
* `unique_sequences`: Array of unique sequence entries:
  * `sequence_sha256`, `sequence`, `length`

---

### B. Return Archive (`<batch_id>_colab_results.zip`)
```
batch-export-20261110-180000-sample1_colab_results.zip
├── manifest.json
├── cand_01.pdb
├── cand_02.pdb
└── ...
```

#### Return Manifest Schema (`manifest.json`):
* `batch_id`: Matches exported `batch_id`
* `predictor_name`: `"esmfold"`
* `predictor_version`: Probed ESM library version (e.g. `"2.0.0"`)
* `checkpoint_version`: Probed checkpoint identifier (e.g. `"esmfold_v1"`)
* `candidates`: Array of successfully predicted candidate objects:
  * `candidate_id`: String
  * `target_id`: String
  * `sequence`: String (canonical 1-letter code)
  * `sequence_sha256`: String (64 hex lowercase)
  * `structure_file`: Relative path to PDB file (e.g. `"cand_01.pdb"`)
  * `parameters`: Dict (mirrors export parameters)
  * `confidence`: Dict containing:
    * `plddt_source`: `"direct_output"`
    * `mean_plddt`: Float in $[0, 100]$
    * `plddt_values`: Optional list of per-residue floats
    * `confidence_provenance`: `"user_declared"`
    * `confidence_method`: `"esmfold_ca_b_factor"`
    * `warnings`: List of diagnostic strings

---

## 5. Step-by-Step Operator & Mentor Instructions

### Step 1: Exporting Candidates on Local Machine
```python
from pathlib import Path
from structure_prediction.prediction_cache import StructurePredictionCache
from structure_prediction.batch_exporter import StructurePredictionBatchExporter

cache = StructurePredictionCache(cache_dir=Path(".cache/structures"))
exporter = StructurePredictionBatchExporter(cache=cache)

candidates = [
    {
        "target_id": "1L2Y",
        "candidate_id": "cand_01",
        "sequence": "NLYIQWLKDGGPSSGRPPPS",
        "parameters": {"output_format": "pdb"},
    },
    {
        "target_id": "1L2Y",
        "candidate_id": "cand_02",
        "sequence": "NLYIQWLKDGGPSSGRPPPS",  # Deduplicated automatically
        "parameters": {"output_format": "pdb"},
    },
]

export_result = exporter.create_batch_export(
    candidates=candidates,
    predictor_name="esmfold",
    predictor_version="1.0.0",
    checkpoint_version="esmfold_3B_v1",
    output_dir=Path("exports"),
    create_zip=True,
)

print(f"Export created at: {export_result['zip_path']}")
```
*Send the generated `.zip` file to your mentor.*

---

### Step 2: Executing on Google Colab (Mentor)
1. Mentor opens [`notebooks/colab_esmfold_batch.ipynb`](file:///d:/IPDP-2/notebooks/colab_esmfold_batch.ipynb) in Google Colab.
2. Selects **Runtime -> Change runtime type -> GPU (T4 / V100 / A100)**.
3. Runs **Cell 1** to verify active GPU and available VRAM.
4. Runs **Cell 2** to install dependencies (`fair-esm`, `biopython`).
5. Runs **Cell 3** and uploads the `batch-export-*.zip`.
6. Runs **Cell 4** to validate manifest and sequence hashes.
7. Runs **Cell 5** to load the ESMFold model onto CUDA.
8. Runs **Cell 6** to execute sequential GPU inference.
9. Runs **Cell 7 & 8** to build the return manifest and package `<batch_id>_colab_results.zip`.
10. Downloads the results ZIP and returns it to the local operator.

---

### Step 3: Ingesting Results into IPDP-2 (Local Machine)
```python
from pathlib import Path
from structure_prediction.prediction_cache import StructurePredictionCache
from structure_prediction.batch_importer import StructurePredictionBatchImporter

cache = StructurePredictionCache(cache_dir=Path(".cache/structures"))
importer = StructurePredictionBatchImporter(cache=cache, assert_trusted_batch=True)

import_summary = importer.import_zip_archive(
    zip_path=Path("batch-export-20261110-180000-sample1_colab_results.zip")
)

print(f"Batch Status: {import_summary['status']}")
print(f"Imported: {import_summary['imported_count']} / {import_summary['total_candidates']}")
```

---

### Step 4: Subsequent Offline Query & Comparison (Zero GPU Required)
```python
from structure_prediction.models import StructurePredictionRequest
from structure_evaluation.structure_parser import StructureParser
from structure_evaluation.comparison import StructuralComparator

# 1. Lookup in Cache
req = StructurePredictionRequest.create(
    candidate_id="cand_01",
    input_sequence="NLYIQWLKDGGPSSGRPPPS",
    predictor_name="esmfold",
    prediction_parameters={"output_format": "pdb"},
)

lookup = cache.lookup(
    request=req,
    target_id="1L2Y",
    predictor_version="1.0.0",
    checkpoint_version="esmfold_3B_v1",
)

assert lookup.status == "STRUCTURE_CACHED"
pred_result = lookup.result

# 2. Local Structural Comparison against target
parser = StructureParser()
target_rec = parser.parse(Path("sample_data/1L2Y.pdb"), structure_id="1L2Y")
cand_rec = parser.parse(pred_result.output_structure_path, structure_id="cand_01")

comparator = StructuralComparator()
comp_res = comparator.compare(target_record=target_rec, candidate_record=cand_rec)

print(f"C-alpha RMSD: {comp_res.ca_rmsd_angstrom:.3f} Å")
print(f"TM-score:     {comp_res.fixed_alignment_tm_score:.3f}")
```

---

## 6. Scientific Provenance & Safety Rules

1. **Confidence Extraction:**
   In ESMFold, per-residue pLDDT is mapped to the temperature factor (B-factor) column of atom coordinate records in standard PDB format:
   $$\text{B-factor} = \text{pLDDT} \in [0.0, 100.0]$$
   The Colab notebook parses $\text{C}\alpha$ atom B-factors directly and calculates global mean pLDDT:
   $$\overline{\text{pLDDT}} = \frac{1}{L} \sum_{i=1}^{L} \text{pLDDT}_i$$
2. **Provenance Tiering:**
   The return manifest sets `confidence_provenance="user_declared"`. When imported with `assert_trusted_batch=True`, the local operator acknowledges the mentor run as an authenticated private prediction session, preserving it as `adapter_verified` in the persistent cache.
3. **Strict PAE Invariant:**
   Standard `esm.pretrained.esmfold_v1()` outputs pLDDT but does **not** expose Predicted Aligned Error (PAE) matrices. The workflow **never fabricates PAE values**; `pae_file` is omitted from the return bundle.
4. **Mock Quarantine Invariant:**
   Synthetic mock predictions (`REMARK 999`) are strictly rejected during batch import. Authentic Colab runs produce genuine coordinate predictions without synthetic markers.
5. **Checkpoint Concordance & Provenance Invariant:**
   Checkpoints in `checkpoints/<sha256>.pdb` are defensively verified before reuse. The notebook inspects all `ATOM` records to strictly enforce the single-chain `'A'` contract (rejecting any multi-chain or non-chain-A atoms), reconstructs the 1-letter amino acid sequence from $\text{C}\alpha$ atom residue names, strictly verifies exact string equality against `expected_seq`, enforces sequential residue numbering ($1 \dots L$), verifies coordinate finiteness ($x, y, z \in \mathbb{R}$), rejects malformed or truncated records, validates cryptographic PDB SHA-256 matching, and enforces exact predictor and checkpoint version matching against the active session. If any check fails, the checkpoint is rejected and automatically recomputed.
6. **Unknown Model Identity & Mean pLDDT Consistency Invariant:**
   Missing package versions or model checkpoint identities are explicitly designated as unknown (`esm-unknown` or `checkpoint:unknown`). Checkpoints with unknown identities cannot match verified identities or be reused as verified checkpoints. Furthermore, stored `mean_plddt` must match the arithmetic mean of extracted $\text{C}\alpha$ B-factors within a documented tolerance of $\pm 0.01$ (mathematically justified because metadata stores $\overline{\text{pLDDT}}$ rounded to 2 decimal places, bounding rounding error to $|x - \text{round}(x, 2)| \le 0.005 \le 0.01$); any `NaN`, infinite, out-of-bounds, or inconsistent confidence value causes immediate checkpoint rejection.
