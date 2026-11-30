# Phase 6D.3.8 — Persistent Structure Prediction Cache and Offline Batch Import

## Executive Summary

Phase 6D.3.8 implements an enterprise-grade persistent structure prediction cache and an offline batch export/import workflow for the IPDP-2 inverse protein design platform.

This infrastructure is engineered specifically for local CPU development environments that rely on mentor-operated, asynchronous Google Colab GPU sessions to compute ESMFold 3D protein structures:
1. **Local Candidate Generation & Batch Export:** Sequence candidates generated locally across multiple target proteins are packaged into structured export bundles (`manifest.json` + `sequences.fasta` + `.zip`).
2. **Mentor Colab Execution:** A mentor executes ESMFold inference on Google Colab and returns a single `.zip` archive containing predicted structures (PDB/mmCIF) and confidence metadata.
3. **Secure Offline Ingestion:** The application validates the archive pre-extraction (Zip Slip, zip bomb, symlink defenses), enforces structural parseability, verifies sequence concordance, applies mock quarantine, and atomically ingests valid structures.
4. **Resilient Local Retrieval:** Subsequent runs retrieve cached 3D structures from SQLite/filesystem storage instantly without requiring GPU availability or network access.

---

## 1. Storage Architecture & Database Schema

The persistent cache adopts a hybrid storage model:
- **Relational Metadata & Provenance:** SQLite database (`<cache_dir>/prediction_cache.db`) with WAL mode enabled.
- **Physical Structure & PAE Files:** Filesystem storage organized under `<cache_dir>/structures/<cache_key>/`.
- **Atomic File Operations:** New structures and sidecars are staged via temporary files and committed using atomic `os.replace`.

### SQLite Schema

```sql
-- 1. Persistent prediction records
CREATE TABLE IF NOT EXISTS predictions (
    cache_key TEXT PRIMARY KEY,
    prediction_id TEXT NOT NULL,
    sequence_sha256 TEXT NOT NULL,
    canonical_sequence TEXT NOT NULL,
    predictor_name TEXT NOT NULL,
    predictor_version TEXT NOT NULL,
    checkpoint_version TEXT NOT NULL,
    prediction_parameters_json TEXT NOT NULL,
    structure_rel_path TEXT NOT NULL,
    structure_format TEXT NOT NULL,
    structure_sha256 TEXT NOT NULL,
    confidence_metadata_json TEXT NOT NULL,
    mean_plddt REAL,
    confidence_provenance TEXT NOT NULL,
    has_pae INTEGER NOT NULL DEFAULT 0,
    pae_rel_path TEXT,
    is_mock INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'completed',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- 2. Many-to-many candidate and target associations
CREATE TABLE IF NOT EXISTS candidate_associations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    target_id TEXT NOT NULL,
    candidate_id TEXT NOT NULL,
    cache_key TEXT NOT NULL REFERENCES predictions(cache_key),
    prediction_id TEXT NOT NULL,
    sequence_sha256 TEXT NOT NULL,
    associated_at TEXT NOT NULL,
    UNIQUE(target_id, candidate_id, cache_key)
);

-- 3. Batch export and import tracking
CREATE TABLE IF NOT EXISTS prediction_batches (
    batch_id TEXT PRIMARY KEY,
    batch_type TEXT NOT NULL,          -- 'export' or 'import'
    target_ids_json TEXT NOT NULL,
    candidate_count INTEGER NOT NULL,
    predictor_name TEXT NOT NULL,
    predictor_version TEXT NOT NULL,
    checkpoint_version TEXT,
    status TEXT NOT NULL,              -- 'exported', 'importing', 'completed', 'partially_completed', 'failed'
    created_at TEXT NOT NULL,
    completed_at TEXT,
    manifest_json TEXT,
    notes TEXT
);

-- 4. Individual item statuses and diagnostics within batches
CREATE TABLE IF NOT EXISTS batch_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id TEXT NOT NULL REFERENCES prediction_batches(batch_id),
    target_id TEXT NOT NULL,
    candidate_id TEXT NOT NULL,
    sequence_sha256 TEXT NOT NULL,
    cache_key TEXT,
    status TEXT NOT NULL,              -- 'pending', 'imported', 'failed', 'skipped_already_cached'
    structure_file_name TEXT,
    error_message TEXT,
    diagnostics_json TEXT,
    attempted_at TEXT NOT NULL
);
```

---

## 2. Deterministic Cache Key Identity

The cache key is computed via SHA-256 over a normalized composite token:

$$\text{CacheKey} = \text{SHA256}(\text{seq}:\langle \text{sha256}\rangle \,\|\, \text{pred}:\langle \text{name}\rangle \,\|\, \text{ver}:\langle \text{version}\rangle \,\|\, \text{ckpt}:\langle \text{checkpoint}\rangle \,\|\, \text{params}:\langle \text{canonical\_json}\rangle)$$

### Unknown Checkpoint Policy
- If `checkpoint_version` is `None`, empty, or `"unknown"`, it hashes strictly as `"checkpoint:unknown"`.
- A specific checkpoint (e.g. `"checkpoint:esmfold_3B_v1"`) will **never** collide with or match an unknown checkpoint.
- Wildcard aliasing is strictly prevented.

### Candidate and Target Independence
Candidate IDs and Target IDs are **deliberately excluded** from the cache key. This enables identical sequences generated for different targets (or under different candidate IDs) to share the same physical 3D prediction, while recording separate target-candidate associations in `candidate_associations`.

---

## 3. Security & Validation Safeguards

### Pre-Extraction ZIP Security (`SecureZipExtractor`)
Before extracting any member from an imported archive:
1. **Zip Slip / Path Traversal Defense:** Members with directory traversal components (`..`) or absolute paths (`/`, `C:`) are rejected.
2. **Duplicate Member Defense:** Archives with duplicate filenames are rejected.
3. **Symbolic Link Defense:** UNIX symlink bits in `ZipInfo.external_attr` are checked and rejected.
4. **Zip Bomb Defense:** Enforces maximum total uncompressed size (200 MB), maximum per-file size (50 MB), and flags suspicious compression ratios ($> 100:1$ for entries $> 1$ KB).
5. **Atomic Isolation:** Archives are unpacked strictly into a temporary directory that is pruned unconditionally upon completion.

### Scientific Concordance & Mock Quarantine
- Every imported structure is parsed using `StructureParser` to verify $\text{C}\alpha$ coordinate resolution ($> 0$).
- Biopython `PairwiseAligner` classifies concordance: internal deletions, insertions, or substitutions trigger candidate rejection.
- Any structure declaring `REMARK 999 SYNTHETIC TEST FIXTURE` or marked `is_mock=True` is strictly rejected from production status unless `allow_mock=True`.

### Partial Batch Success Resilience
- A batch failure in candidate $B$ (e.g. sequence mismatch or corrupt file) does not abort candidate $A$. Valid candidates are committed to persistent cache, invalid candidates are flagged in `batch_items` with their diagnostic error, and the batch status transitions to `'partially_completed'`.

---

## 4. Manifest Format Specifications

### Batch Export Manifest (`manifest.json`)
```json
{
  "api_version": "1.0",
  "batch_id": "batch-export-20261110-213000-a1b2c3",
  "created_at": "2026-11-10T16:00:00Z",
  "predictor_requested": "esmfold",
  "predictor_version": "1.0.0",
  "checkpoint_version": "esmfold_3B_v1",
  "candidate_count": 2,
  "unique_sequence_count": 1,
  "target_ids": ["1L2Y"],
  "candidates": [
    {
      "target_id": "1L2Y",
      "candidate_id": "cand_01",
      "sequence_sha256": "19cebf82a...",
      "sequence_length": 20,
      "parameters": {"output_format": "pdb"},
      "requested_output_format": "pdb",
      "expected_cache_key": "c8f9b2..."
    }
  ],
  "unique_sequences": [
    {
      "sequence_sha256": "19cebf82a...",
      "sequence": "NLYIQWLKDGGPSSGRPPPS",
      "length": 20
    }
  ]
}
```

### Colab Returned Manifest (`manifest.json`)
```json
{
  "batch_id": "batch-export-20261110-213000-a1b2c3",
  "predictor_name": "esmfold",
  "predictor_version": "1.0.0",
  "checkpoint_version": "esmfold_3B_v1",
  "candidates": [
    {
      "candidate_id": "cand_01",
      "target_id": "1L2Y",
      "sequence": "NLYIQWLKDGGPSSGRPPPS",
      "sequence_sha256": "19cebf82a...",
      "structure_file": "cand_01.pdb",
      "parameters": {"output_format": "pdb"},
      "confidence": {
        "plddt_source": "direct_output",
        "mean_plddt": 88.5,
        "confidence_provenance": "adapter_verified"
      }
    }
  ]
}
```

---

## 5. Files Created and Modified

| File | Status | Description |
| :--- | :--- | :--- |
| [`structure_prediction/cache_key.py`](file:///d:/IPDP-2/structure_prediction/cache_key.py) | **Created** | Deterministic parameter normalization and SHA-256 cache key computation. |
| [`structure_prediction/zip_security.py`](file:///d:/IPDP-2/structure_prediction/zip_security.py) | **Created** | Pre-extraction security validator for ZIP path traversal, zip bombs, and symlinks. |
| [`structure_prediction/prediction_cache.py`](file:///d:/IPDP-2/structure_prediction/prediction_cache.py) | **Created** | SQLite database manager, atomic filesystem staging, lookup and verification engine. |
| [`structure_prediction/batch_exporter.py`](file:///d:/IPDP-2/structure_prediction/batch_exporter.py) | **Created** | Colab GPU export engine, manifest generation, and sequence deduplication. |
| [`structure_prediction/batch_importer.py`](file:///d:/IPDP-2/structure_prediction/batch_importer.py) | **Created** | Colab ZIP batch importer with partial batch resilience and diagnostics tracking. |
| [`structure_prediction/demonstration.py`](file:///d:/IPDP-2/structure_prediction/demonstration.py) | **Created** | Reference demonstration workflow combining export, import, cache hit, and RMSD/TM-score. |
| [`structure_prediction/manager.py`](file:///d:/IPDP-2/structure_prediction/manager.py) | **Modified** | Integrated optional persistent cache check in `predict()` prior to adapter execution. |
| [`structure_prediction/__init__.py`](file:///d:/IPDP-2/structure_prediction/__init__.py) | **Modified** | Exported persistent cache, batch exporter, and batch importer symbols. |
| [`tests/structure_prediction/test_prediction_cache.py`](file:///d:/IPDP-2/tests/structure_prediction/test_prediction_cache.py) | **Created** | 20 comprehensive unit and integration tests covering all cache and batch features. |

---

## 6. Demonstration Workflow & Repeated Runs

The demonstration module [`structure_prediction/demonstration.py`](file:///d:/IPDP-2/structure_prediction/demonstration.py) executes using the authentic project fixture [`sample_data/1L2Y.pdb`](file:///d:/IPDP-2/sample_data/1L2Y.pdb):
1. Candidates are registered for target `1L2Y`.
2. Candidates are exported to `colab_export/` with a manifest.
3. The mentor's Colab return archive is ingested into `StructurePredictionCache`.
4. Subsequent lookups retrieve `STRUCTURE_CACHED` without running an adapter or contacting an external service.
5. `StructuralComparator.compare()` evaluates the cached structure against `1L2Y.pdb` (producing $\text{RMSD} = 0.0\text{ \AA}$, $\text{TM-score} = 1.0$).
