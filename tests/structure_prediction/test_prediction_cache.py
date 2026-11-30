"""Comprehensive test suite for persistent structure prediction cache and offline batch import."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Dict, List
import zipfile

import numpy as np
import pytest

from structure_evaluation.exceptions import StructureParsingError
from structure_evaluation.structure_parser import StructureParser
from structure_prediction.batch_exporter import (
    BatchExportError,
    StructurePredictionBatchExporter,
)
from structure_prediction.batch_importer import (
    BatchImportError,
    StructurePredictionBatchImporter,
)
from structure_prediction.cache_key import (
    compute_prediction_cache_key,
    normalize_prediction_parameters,
)
from structure_prediction.demonstration import demonstrate_offline_cache_workflow
from structure_prediction.exceptions import MockContaminationError
from structure_prediction.manager import StructurePredictionManager
from structure_prediction.models import (
    ConfidenceMetadata,
    StructurePredictionRequest,
    StructurePredictionResult,
)
from structure_prediction.prediction_cache import (
    CacheLookupResult,
    StructurePredictionCache,
)
from structure_prediction.zip_security import (
    SecureZipExtractor,
    ZipSecurityViolationError,
)

SAMPLE_SEQ_1 = "MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG"
SAMPLE_SEQ_2 = "NLYIQWLKDGGPSSGRPPPS"  # 1L2Y sequence (20 residues)


AA1_TO_AA3: Dict[str, str] = {
    "A": "ALA", "R": "ARG", "N": "ASN", "D": "ASP", "C": "CYS",
    "Q": "GLN", "E": "GLU", "G": "GLY", "H": "HIS", "I": "ILE",
    "L": "LEU", "K": "LYS", "M": "MET", "F": "PHE", "P": "PRO",
    "S": "SER", "T": "THR", "W": "TRP", "Y": "TYR", "V": "VAL",
}


def create_minimal_pdb_content(sequence: str, is_mock: bool = False) -> str:
    """Generates valid minimal PDB text with backbone atoms matching sequence for testing."""
    lines = []
    if is_mock:
        lines.append("REMARK 999 SYNTHETIC TEST FIXTURE\n")
    else:
        lines.append("HEADER    AUTHENTIC TEST FIXTURE\n")

    atom_idx = 1
    for res_idx, aa in enumerate(sequence, start=1):
        res_3 = AA1_TO_AA3.get(aa, "ALA")
        x, y, z = float(res_idx * 1.5), float(res_idx * 0.8), float(res_idx * 0.2)
        # N
        lines.append(f"ATOM  {atom_idx:5d}  N   {res_3:3s} A{res_idx:4d}    {x:8.3f}{y:8.3f}{z:8.3f}  1.00 85.00           N\n")
        atom_idx += 1
        # CA
        lines.append(f"ATOM  {atom_idx:5d}  CA  {res_3:3s} A{res_idx:4d}    {x+0.5:8.3f}{y:8.3f}{z:8.3f}  1.00 85.00           C\n")
        atom_idx += 1
        # C
        lines.append(f"ATOM  {atom_idx:5d}  C   {res_3:3s} A{res_idx:4d}    {x+1.0:8.3f}{y:8.3f}{z:8.3f}  1.00 85.00           C\n")
        atom_idx += 1
        # O
        lines.append(f"ATOM  {atom_idx:5d}  O   {res_3:3s} A{res_idx:4d}    {x+1.2:8.3f}{y+0.5:8.3f}{z:8.3f}  1.00 85.00           O\n")
        atom_idx += 1

    lines.append("TER\nEND\n")
    return "".join(lines)


# =============================================================================
# 1. Cache Key Computation & Invariants
# =============================================================================

def test_cache_key_deterministic_and_parameter_sensitive():
    """Cache key must be deterministic and sensitive to parameters, version, and checkpoint."""
    sha = hashlib.sha256(SAMPLE_SEQ_1.encode("utf-8")).hexdigest()

    k1 = compute_prediction_cache_key(sha, "esmfold", "1.0.0", "esmfold_3B_v1", {"output_format": "pdb"})
    k2 = compute_prediction_cache_key(sha, "esmfold", "1.0.0", "esmfold_3B_v1", {"output_format": "pdb"})
    assert k1 == k2

    # Different parameter order yields same key (canonical serialization)
    k_reorder = compute_prediction_cache_key(sha, "esmfold", "1.0.0", "esmfold_3B_v1", {"a": 1, "b": 2})
    k_reorder2 = compute_prediction_cache_key(sha, "esmfold", "1.0.0", "esmfold_3B_v1", {"b": 2, "a": 1})
    assert k_reorder == k_reorder2

    # Different parameter value yields different key
    k_diff_param = compute_prediction_cache_key(sha, "esmfold", "1.0.0", "esmfold_3B_v1", {"output_format": "mmcif"})
    assert k1 != k_diff_param

    # Different version yields different key
    k_diff_ver = compute_prediction_cache_key(sha, "esmfold", "2.0.0", "esmfold_3B_v1", {"output_format": "pdb"})
    assert k1 != k_diff_ver

    # Different checkpoint yields different key
    k_diff_ckpt = compute_prediction_cache_key(sha, "esmfold", "1.0.0", "esmfold_650M_v1", {"output_format": "pdb"})
    assert k1 != k_diff_ckpt


def test_cache_key_unknown_checkpoint_policy():
    """Unknown checkpoint must not wildcard or collide with known checkpoint."""
    sha = hashlib.sha256(SAMPLE_SEQ_1.encode("utf-8")).hexdigest()

    k_known = compute_prediction_cache_key(sha, "esmfold", "1.0.0", "esmfold_3B_v1")
    k_none = compute_prediction_cache_key(sha, "esmfold", "1.0.0", None)
    k_unknown = compute_prediction_cache_key(sha, "esmfold", "1.0.0", "unknown")

    assert k_known != k_none
    assert k_none == k_unknown  # None and 'unknown' map to the safe unknown token


# =============================================================================
# 2. Cache Hit, Miss, and Persistence Across Process Restart
# =============================================================================

def test_cache_store_and_lookup_hit(tmp_path):
    """Stored prediction can be retrieved with status STRUCTURE_CACHED."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    pdb_file = tmp_path / "cand_01.pdb"
    pdb_file.write_text(create_minimal_pdb_content(SAMPLE_SEQ_2), encoding="utf-8")
    seq_sha = hashlib.sha256(SAMPLE_SEQ_2.encode("utf-8")).hexdigest()

    pred_res = StructurePredictionResult(
        prediction_id="pred-test-001",
        candidate_id="cand_01",
        input_sequence=SAMPLE_SEQ_2,
        sequence_sha256=seq_sha,
        predictor_name="esmfold",
        predictor_version="1.0.0",
        checkpoint_version="esmfold_3B_v1",
        prediction_timestamp=datetime.now(timezone.utc),
        prediction_status="completed",
        output_structure_path=pdb_file,
        output_structure_format="pdb",
        confidence_metadata=ConfidenceMetadata(
            mean_plddt=91.2,
            confidence_provenance="adapter_verified",
            confidence_available=True,
        ),
        observed_sequence=SAMPLE_SEQ_2,
        structure_file_sha256=hashlib.sha256(pdb_file.read_bytes()).hexdigest(),
    )

    cache_key = cache.store(pred_res, target_id="target_A")

    req = StructurePredictionRequest.create(
        candidate_id="cand_01",
        input_sequence=SAMPLE_SEQ_2,
        predictor_name="esmfold",
    )

    lookup = cache.lookup(req, target_id="target_A", predictor_version="1.0.0", checkpoint_version="esmfold_3B_v1")
    assert lookup.status == "STRUCTURE_CACHED"
    assert lookup.result is not None
    assert lookup.result.prediction_id == "pred-test-001"
    assert lookup.result.confidence_metadata.mean_plddt == 91.2
    assert Path(lookup.result.output_structure_path).exists()


def test_cache_persistence_across_restart(tmp_path):
    """Instantiating a new StructurePredictionCache instance on same folder retrieves stored records."""
    cache_dir = tmp_path / "persistent_cache"
    cache1 = StructurePredictionCache(cache_dir=cache_dir)

    pdb_file = tmp_path / "cand_01.pdb"
    pdb_file.write_text(create_minimal_pdb_content(SAMPLE_SEQ_2), encoding="utf-8")
    seq_sha = hashlib.sha256(SAMPLE_SEQ_2.encode("utf-8")).hexdigest()

    pred_res = StructurePredictionResult(
        prediction_id="pred-persist-123",
        candidate_id="cand_01",
        input_sequence=SAMPLE_SEQ_2,
        sequence_sha256=seq_sha,
        predictor_name="esmfold",
        predictor_version="1.0.0",
        checkpoint_version="esmfold_3B_v1",
        prediction_timestamp=datetime.now(timezone.utc),
        prediction_status="completed",
        output_structure_path=pdb_file,
        output_structure_format="pdb",
        confidence_metadata=ConfidenceMetadata(mean_plddt=87.5),
        observed_sequence=SAMPLE_SEQ_2,
    )
    cache1.store(pred_res, target_id="target_1")

    # Simulate application restart with a new cache instance
    cache2 = StructurePredictionCache(cache_dir=cache_dir)
    req = StructurePredictionRequest.create(
        candidate_id="cand_01",
        input_sequence=SAMPLE_SEQ_2,
        predictor_name="esmfold",
    )

    lookup = cache2.lookup(req, target_id="target_1", predictor_version="1.0.0", checkpoint_version="esmfold_3B_v1")
    assert lookup.status == "STRUCTURE_CACHED"
    assert lookup.result is not None
    assert lookup.result.prediction_id == "pred-persist-123"


def test_duplicate_sequence_across_targets_and_candidate_ids(tmp_path):
    """Same sequence from different targets and candidate IDs reuses the same cached prediction."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    pdb_file = tmp_path / "seq.pdb"
    pdb_file.write_text(create_minimal_pdb_content(SAMPLE_SEQ_2), encoding="utf-8")
    seq_sha = hashlib.sha256(SAMPLE_SEQ_2.encode("utf-8")).hexdigest()

    pred_res = StructurePredictionResult(
        prediction_id="pred-shared-001",
        candidate_id="cand_alpha",
        input_sequence=SAMPLE_SEQ_2,
        sequence_sha256=seq_sha,
        predictor_name="esmfold",
        predictor_version="1.0.0",
        checkpoint_version="esmfold_3B_v1",
        prediction_timestamp=datetime.now(timezone.utc),
        prediction_status="completed",
        output_structure_path=pdb_file,
        output_structure_format="pdb",
        confidence_metadata=ConfidenceMetadata(mean_plddt=85.0),
        observed_sequence=SAMPLE_SEQ_2,
    )
    cache.store(pred_res, target_id="target_A")

    # Query with DIFFERENT candidate ID and DIFFERENT target ID, but same sequence
    req_beta = StructurePredictionRequest.create(
        candidate_id="cand_beta",
        input_sequence=SAMPLE_SEQ_2,
        predictor_name="esmfold",
    )
    lookup = cache.lookup(req_beta, target_id="target_B", predictor_version="1.0.0", checkpoint_version="esmfold_3B_v1")
    assert lookup.status == "STRUCTURE_CACHED"
    assert lookup.result is not None
    assert lookup.result.prediction_id == "pred-shared-001"
    # The returned candidate_id matches the querying request
    assert lookup.result.candidate_id == "cand_beta"


# =============================================================================
# 3. Cache Misses, Corrupted Files & Recovery
# =============================================================================

def test_cache_miss_on_unseen_sequence(tmp_path):
    """Unseen sequence returns PREDICTION_REQUIRED."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    req = StructurePredictionRequest.create(
        candidate_id="unseen_cand",
        input_sequence=SAMPLE_SEQ_1,
        predictor_name="esmfold",
    )
    lookup = cache.lookup(req, target_id="target_X")
    assert lookup.status == "PREDICTION_REQUIRED"


def test_tampered_or_corrupted_structure_file_detected(tmp_path):
    """If structure file on disk is tampered or corrupted, lookup returns STRUCTURE_NOT_CACHED."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    pdb_file = tmp_path / "cand.pdb"
    pdb_file.write_text(create_minimal_pdb_content(SAMPLE_SEQ_2), encoding="utf-8")
    seq_sha = hashlib.sha256(SAMPLE_SEQ_2.encode("utf-8")).hexdigest()

    pred_res = StructurePredictionResult(
        prediction_id="pred-tamper-01",
        candidate_id="cand_tamper",
        input_sequence=SAMPLE_SEQ_2,
        sequence_sha256=seq_sha,
        predictor_name="esmfold",
        predictor_version="1.0.0",
        checkpoint_version="esmfold_3B_v1",
        prediction_timestamp=datetime.now(timezone.utc),
        prediction_status="completed",
        output_structure_path=pdb_file,
        output_structure_format="pdb",
        confidence_metadata=ConfidenceMetadata(mean_plddt=80.0),
        observed_sequence=SAMPLE_SEQ_2,
    )
    cache_key = cache.store(pred_res, target_id="target_A")

    # Manually tamper with the cached file on disk
    cached_pdb = cache.cache_dir / "structures" / cache_key / "pred-tamper-01.pdb"
    assert cached_pdb.exists()
    cached_pdb.write_text("CORRUPTED PDB CONTENT TAMPERED", encoding="utf-8")

    req = StructurePredictionRequest.create(
        candidate_id="cand_tamper",
        input_sequence=SAMPLE_SEQ_2,
        predictor_name="esmfold",
    )
    lookup = cache.lookup(req, target_id="target_A", predictor_version="1.0.0", checkpoint_version="esmfold_3B_v1")
    assert lookup.status == "STRUCTURE_NOT_CACHED"
    assert "checksum mismatch" in lookup.error_message


def test_missing_structure_file_on_disk_detected(tmp_path):
    """If structure file on disk was deleted, lookup returns STRUCTURE_NOT_CACHED."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    pdb_file = tmp_path / "cand.pdb"
    pdb_file.write_text(create_minimal_pdb_content(SAMPLE_SEQ_2), encoding="utf-8")
    seq_sha = hashlib.sha256(SAMPLE_SEQ_2.encode("utf-8")).hexdigest()

    pred_res = StructurePredictionResult(
        prediction_id="pred-delete-01",
        candidate_id="cand_delete",
        input_sequence=SAMPLE_SEQ_2,
        sequence_sha256=seq_sha,
        predictor_name="esmfold",
        predictor_version="1.0.0",
        checkpoint_version="esmfold_3B_v1",
        prediction_timestamp=datetime.now(timezone.utc),
        prediction_status="completed",
        output_structure_path=pdb_file,
        output_structure_format="pdb",
        confidence_metadata=ConfidenceMetadata(mean_plddt=80.0),
        observed_sequence=SAMPLE_SEQ_2,
    )
    cache_key = cache.store(pred_res, target_id="target_A")

    # Delete the cached file
    cached_pdb = cache.cache_dir / "structures" / cache_key / "pred-delete-01.pdb"
    cached_pdb.unlink()

    req = StructurePredictionRequest.create(
        candidate_id="cand_delete",
        input_sequence=SAMPLE_SEQ_2,
        predictor_name="esmfold",
    )
    lookup = cache.lookup(req, target_id="target_A", predictor_version="1.0.0", checkpoint_version="esmfold_3B_v1")
    assert lookup.status == "STRUCTURE_NOT_CACHED"
    assert "deleted or moved" in lookup.error_message


def test_verify_and_repair_cache(tmp_path):
    """verify_and_repair_cache cleans staging temp files and verifies database integrity."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")

    # Create dummy staging tmp files
    (cache.staging_dir / "orphan1.tmp").write_text("orphan data", encoding="utf-8")
    (cache.staging_dir / "orphan2.tmp").write_text("orphan data 2", encoding="utf-8")

    stats = cache.verify_and_repair_cache()
    assert stats["cleaned_staging"] == 2
    assert not list(cache.staging_dir.glob("*.tmp"))


# =============================================================================
# 4. ZIP Security Engine (Zip Slip, Absolute Paths, Bombs)
# =============================================================================

def test_zip_security_rejects_path_traversal(tmp_path):
    """ZIP containing '../' path traversal must be rejected before extraction."""
    extractor = SecureZipExtractor()
    bad_zip = tmp_path / "malicious_slip.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("../../evil.txt", "malicious payload")

    with pytest.raises(ZipSecurityViolationError, match="directory traversal"):
        extractor.validate_archive(bad_zip)


def test_zip_security_rejects_absolute_path(tmp_path):
    """ZIP containing absolute paths must be rejected."""
    extractor = SecureZipExtractor()
    bad_zip = tmp_path / "malicious_abs.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("/etc/passwd", "root:x:0:0")

    with pytest.raises(ZipSecurityViolationError, match="absolute path"):
        extractor.validate_archive(bad_zip)


def test_zip_security_rejects_oversized_file(tmp_path):
    """ZIP containing member exceeding max_file_bytes must be rejected."""
    extractor = SecureZipExtractor(max_file_bytes=1000)
    oversized_zip = tmp_path / "oversized.zip"
    with zipfile.ZipFile(oversized_zip, "w") as zf:
        zf.writestr("large.txt", "A" * 5000)

    with pytest.raises(ZipSecurityViolationError, match="exceeds maximum allowed per-file limit"):
        extractor.validate_archive(oversized_zip)


def test_zip_security_rejects_zip_bomb(tmp_path):
    """ZIP containing extreme compression ratio must be rejected."""
    extractor = SecureZipExtractor(max_compression_ratio=10.0)
    bomb_zip = tmp_path / "bomb.zip"
    with zipfile.ZipFile(bomb_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # Repeating zeroes compress extremely well (> 100:1)
        zf.writestr("bomb.txt", b"\x00" * 100000)

    with pytest.raises(ZipSecurityViolationError, match="suspicious compression ratio"):
        extractor.validate_archive(bomb_zip)


def test_zip_security_rejects_windows_drive_path(tmp_path):
    """ZIP containing Windows drive path (e.g. 'C:/file.txt') must be rejected."""
    extractor = SecureZipExtractor()
    bad_zip = tmp_path / "win_drive.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("C:/file.txt", "payload")

    with pytest.raises(ZipSecurityViolationError, match="illegal absolute path"):
        extractor.validate_archive(bad_zip)


def test_zip_security_rejects_unc_path(tmp_path):
    """ZIP containing UNC path (e.g. '//server/share/file.txt') must be rejected."""
    extractor = SecureZipExtractor()
    bad_zip = tmp_path / "unc_path.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("//server/share/file.txt", "payload")

    with pytest.raises(ZipSecurityViolationError, match="illegal absolute path"):
        extractor.validate_archive(bad_zip)


def test_zip_security_rejects_duplicate_filenames(tmp_path):
    """ZIP containing duplicate member filenames must be rejected."""
    extractor = SecureZipExtractor()
    bad_zip = tmp_path / "dup_names.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("duplicate.txt", "payload 1")
        # Write another entry with identical name
        info = zipfile.ZipInfo("duplicate.txt")
        zf.writestr(info, "payload 2")

    with pytest.raises(ZipSecurityViolationError, match="duplicate member entry"):
        extractor.validate_archive(bad_zip)


def test_zip_security_rejects_symlink_entry(tmp_path):
    """ZIP containing a symbolic link member must be rejected."""
    extractor = SecureZipExtractor()
    bad_zip = tmp_path / "symlink.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        info = zipfile.ZipInfo("link.txt")
        # S_IFLNK (0o120000) in upper 16 bits of external_attr
        info.external_attr = 0o120777 << 16
        zf.writestr(info, "target_path")

    with pytest.raises(ZipSecurityViolationError, match="forbidden symbolic link"):
        extractor.validate_archive(bad_zip)


def test_zip_security_rejects_excessive_total_decompressed_size(tmp_path):
    """ZIP with total uncompressed size exceeding max_total_bytes must be rejected."""
    extractor = SecureZipExtractor(max_file_bytes=1000, max_total_bytes=1500)
    bad_zip = tmp_path / "excess_total.zip"
    with zipfile.ZipFile(bad_zip, "w") as zf:
        zf.writestr("f1.txt", "A" * 800)
        zf.writestr("f2.txt", "B" * 800)

    with pytest.raises(ZipSecurityViolationError, match="Total uncompressed ZIP size exceeds limit"):
        extractor.validate_archive(bad_zip)


# =============================================================================
# 5. Batch Export Engine
# =============================================================================

def test_batch_export_manifest_and_deduplication(tmp_path):
    """Batch export generates valid manifest, deduplicates sequences, and registers in DB."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    exporter = StructurePredictionBatchExporter(cache=cache)

    candidates = [
        {"target_id": "target_1", "candidate_id": "cand_01", "sequence": SAMPLE_SEQ_1},
        {"target_id": "target_1", "candidate_id": "cand_02", "sequence": SAMPLE_SEQ_2},
        # Candidate 03 has identical sequence to Candidate 01 across different target
        {"target_id": "target_2", "candidate_id": "cand_03", "sequence": SAMPLE_SEQ_1},
    ]

    out_dir = tmp_path / "export_output"
    res = exporter.create_batch_export(
        candidates=candidates,
        predictor_name="esmfold",
        predictor_version="1.0.0",
        checkpoint_version="esmfold_3B_v1",
        output_dir=out_dir,
        create_zip=True,
    )

    assert res["candidate_count"] == 3
    assert res["unique_sequence_count"] == 2  # Deduplicated from 3 to 2
    assert Path(res["manifest_path"]).exists()
    assert Path(res["zip_path"]).exists()

    # Verify manifest content
    manifest = json.loads(Path(res["manifest_path"]).read_text(encoding="utf-8"))
    assert manifest["candidate_count"] == 3
    assert manifest["unique_sequence_count"] == 2
    assert len(manifest["unique_sequences"]) == 2
    assert sorted(manifest["target_ids"]) == ["target_1", "target_2"]


def test_batch_export_rejects_invalid_amino_acid(tmp_path):
    """Non-canonical amino acids in export candidate must be rejected."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    exporter = StructurePredictionBatchExporter(cache=cache)

    candidates = [
        {"target_id": "target_1", "candidate_id": "cand_bad", "sequence": "ACDEFGHIKLMNPQRSTVWYZ"},  # 'Z' is invalid
    ]

    with pytest.raises(BatchExportError, match="non-canonical amino acids"):
        exporter.create_batch_export(candidates=candidates)


# =============================================================================
# 6. Batch Import Engine & Partial Success Resilience
# =============================================================================

def test_batch_import_partial_success_resilience(tmp_path):
    """Valid candidate is imported into cache even if another candidate in the same batch fails."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    importer = StructurePredictionBatchImporter(cache=cache)

    # Prepare mentor return ZIP:
    # Cand 1: Valid structure
    # Cand 2: Discordant structure (sequence mismatch)
    batch_dir = tmp_path / "mentor_batch"
    batch_dir.mkdir(parents=True)

    pdb1_content = create_minimal_pdb_content(SAMPLE_SEQ_2)
    (batch_dir / "cand_01.pdb").write_text(pdb1_content, encoding="utf-8")

    # Cand 2 has SAMPLE_SEQ_1 in manifest, but PDB has SAMPLE_SEQ_2 (mismatch)
    (batch_dir / "cand_02.pdb").write_text(pdb1_content, encoding="utf-8")

    manifest_data = {
        "batch_id": "batch-partial-001",
        "predictor_name": "esmfold",
        "predictor_version": "1.0.0",
        "checkpoint_version": "esmfold_3B_v1",
        "candidates": [
            {
                "target_id": "target_1",
                "candidate_id": "cand_01",
                "sequence": SAMPLE_SEQ_2,
                "sequence_sha256": hashlib.sha256(SAMPLE_SEQ_2.encode("utf-8")).hexdigest(),
                "structure_file": "cand_01.pdb",
                "confidence": {"mean_plddt": 88.0},
            },
            {
                "target_id": "target_1",
                "candidate_id": "cand_02",
                "sequence": SAMPLE_SEQ_1,  # 76 residues
                "sequence_sha256": hashlib.sha256(SAMPLE_SEQ_1.encode("utf-8")).hexdigest(),
                "structure_file": "cand_02.pdb",  # 20 residues (will fail concordance)
                "confidence": {"mean_plddt": 88.0},
            },
        ],
    }
    (batch_dir / "manifest.json").write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")

    zip_file = tmp_path / "colab_return.zip"
    with zipfile.ZipFile(zip_file, "w") as zf:
        zf.write(batch_dir / "manifest.json", arcname="manifest.json")
        zf.write(batch_dir / "cand_01.pdb", arcname="cand_01.pdb")
        zf.write(batch_dir / "cand_02.pdb", arcname="cand_02.pdb")

    # Register batch items in DB first
    cache.record_batch_export(
        batch_id="batch-partial-001",
        target_ids=["target_1"],
        candidate_count=2,
        predictor_name="esmfold",
        predictor_version="1.0.0",
        checkpoint_version="esmfold_3B_v1",
        manifest_dict=manifest_data,
        items=[
            {"target_id": "target_1", "candidate_id": "cand_01", "sequence_sha256": hashlib.sha256(SAMPLE_SEQ_2.encode("utf-8")).hexdigest()},
            {"target_id": "target_1", "candidate_id": "cand_02", "sequence_sha256": hashlib.sha256(SAMPLE_SEQ_1.encode("utf-8")).hexdigest()},
        ],
    )

    import_res = importer.import_zip_archive(zip_file)
    assert import_res["status"] == "partially_completed"
    assert import_res["imported_count"] == 1
    assert import_res["failed_count"] == 1

    # Verify Cand 1 is cached and immediately retrievable
    req1 = StructurePredictionRequest.create(
        candidate_id="cand_01",
        input_sequence=SAMPLE_SEQ_2,
        predictor_name="esmfold",
    )
    lookup1 = cache.lookup(req1, target_id="target_1", predictor_version="1.0.0", checkpoint_version="esmfold_3B_v1")
    assert lookup1.status == "STRUCTURE_CACHED"

    # Verify Cand 2 is marked as IMPORT_FAILED with diagnostic error
    req2 = StructurePredictionRequest.create(
        candidate_id="cand_02",
        input_sequence=SAMPLE_SEQ_1,
        predictor_name="esmfold",
    )
    lookup2 = cache.lookup(req2, target_id="target_1", predictor_version="1.0.0", checkpoint_version="esmfold_3B_v1")
    assert lookup2.status == "IMPORT_FAILED"
    assert "mismatch" in lookup2.error_message


def test_batch_import_mock_rejection(tmp_path):
    """Importing mock structures without allow_mock=True must fail item import."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    importer = StructurePredictionBatchImporter(cache=cache)

    batch_dir = tmp_path / "mock_batch"
    batch_dir.mkdir(parents=True)

    # PDB with REMARK 999
    mock_pdb = create_minimal_pdb_content(SAMPLE_SEQ_2, is_mock=True)
    (batch_dir / "mock_cand.pdb").write_text(mock_pdb, encoding="utf-8")

    manifest_data = {
        "batch_id": "batch-mock-001",
        "predictor_name": "esmfold",
        "predictor_version": "1.0.0",
        "candidates": [
            {
                "target_id": "target_1",
                "candidate_id": "mock_cand",
                "sequence": SAMPLE_SEQ_2,
                "structure_file": "mock_cand.pdb",
            }
        ],
    }
    (batch_dir / "manifest.json").write_text(json.dumps(manifest_data), encoding="utf-8")

    zip_file = tmp_path / "mock_return.zip"
    with zipfile.ZipFile(zip_file, "w") as zf:
        zf.write(batch_dir / "manifest.json", arcname="manifest.json")
        zf.write(batch_dir / "mock_cand.pdb", arcname="mock_cand.pdb")

    res = importer.import_zip_archive(zip_file, allow_mock=False)
    assert res["status"] == "failed"
    assert res["failed_count"] == 1
    assert "mock quarantine" in res["items"][0]["error"].lower()


def test_batch_import_invalid_pae_rejected(tmp_path):
    """Importing matrix with NaN or negative values must fail candidate import."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    importer = StructurePredictionBatchImporter(cache=cache)

    batch_dir = tmp_path / "pae_batch"
    batch_dir.mkdir(parents=True)

    pdb_content = create_minimal_pdb_content(SAMPLE_SEQ_2)
    (batch_dir / "cand.pdb").write_text(pdb_content, encoding="utf-8")

    # Invalid PAE matrix (contains NaN)
    l_seq = len(SAMPLE_SEQ_2)
    bad_pae = [[0.0 for _ in range(l_seq)] for _ in range(l_seq)]
    bad_pae[0][1] = float("nan")
    (batch_dir / "cand_pae.json").write_text(json.dumps({"predicted_aligned_error": bad_pae}), encoding="utf-8")

    manifest_data = {
        "batch_id": "batch-pae-001",
        "predictor_name": "esmfold",
        "predictor_version": "1.0.0",
        "candidates": [
            {
                "target_id": "target_1",
                "candidate_id": "cand_pae_bad",
                "sequence": SAMPLE_SEQ_2,
                "structure_file": "cand.pdb",
                "pae_file": "cand_pae.json",
            }
        ],
    }
    (batch_dir / "manifest.json").write_text(json.dumps(manifest_data), encoding="utf-8")

    zip_file = tmp_path / "pae_return.zip"
    with zipfile.ZipFile(zip_file, "w") as zf:
        zf.write(batch_dir / "manifest.json", arcname="manifest.json")
        zf.write(batch_dir / "cand.pdb", arcname="cand.pdb")
        zf.write(batch_dir / "cand_pae.json", arcname="cand_pae.json")

    res = importer.import_zip_archive(zip_file)
    assert res["failed_count"] == 1
    assert "non-finite" in res["items"][0]["error"]


# =============================================================================
# 7. StructurePredictionManager Cache Integration
# =============================================================================

def test_manager_cache_integration_hit_avoids_adapter(tmp_path):
    """When cache hit occurs, StructurePredictionManager returns cached result immediately."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    manager = StructurePredictionManager.create_default()
    manager.set_cache(cache)

    # Pre-populate cache with a prediction
    pdb_file = tmp_path / "mock.pdb"
    pdb_file.write_text(create_minimal_pdb_content(SAMPLE_SEQ_2), encoding="utf-8")
    seq_sha = hashlib.sha256(SAMPLE_SEQ_2.encode("utf-8")).hexdigest()

    cached_pred = StructurePredictionResult(
        prediction_id="pred-cached-999",
        candidate_id="cand_mgr_01",
        input_sequence=SAMPLE_SEQ_2,
        sequence_sha256=seq_sha,
        predictor_name="mock_predictor",
        predictor_version="mock-1.0.0",
        checkpoint_version=None,
        prediction_timestamp=datetime.now(timezone.utc),
        prediction_status="completed",
        output_structure_path=pdb_file,
        output_structure_format="pdb",
        confidence_metadata=ConfidenceMetadata(mean_plddt=95.0),
        observed_sequence=SAMPLE_SEQ_2,
    )
    cache.store(cached_pred, target_id="target_1")

    # Manager predict call
    req = StructurePredictionRequest.create(
        candidate_id="cand_mgr_01",
        input_sequence=SAMPLE_SEQ_2,
        predictor_name="mock_predictor",
    )

    # Execution should succeed via cache hit
    result = manager.predict(req, allow_mock=True, target_id="target_1")
    assert result.prediction_id == "pred-cached-999"
    assert "persistent local structure prediction cache" in result.warnings[0]


# =============================================================================
# 8. Full End-to-End Demonstration Workflow
# =============================================================================

def test_demonstration_workflow_with_1l2y(tmp_path):
    """End-to-end demonstration workflow using authentic sample_data/1L2Y.pdb."""
    target_pdb = Path("sample_data/1L2Y.pdb")
    if not target_pdb.exists():
        pytest.skip("sample_data/1L2Y.pdb target fixture not available.")

    cache_dir = tmp_path / "demo_cache"
    work_dir = tmp_path / "demo_work"

    candidates = [
        {"candidate_id": "cand_1l2y_01", "sequence": SAMPLE_SEQ_2},
        {"candidate_id": "cand_1l2y_02", "sequence": SAMPLE_SEQ_2},
    ]

    demo_summary = demonstrate_offline_cache_workflow(
        cache_dir=cache_dir,
        target_pdb_path=target_pdb,
        candidate_sequences=candidates,
        work_dir=work_dir,
    )

    assert demo_summary["candidates_exported"] == 2
    assert demo_summary["import_status"] == "completed"
    assert demo_summary["imported_count"] == 2
    assert demo_summary["cached_retrievals"] == 2
    assert len(demo_summary["comparisons"]) == 2
    # Because predicted coordinates match target, RMSD should be essentially 0.0
    for comp in demo_summary["comparisons"]:
        assert comp["rmsd"] == pytest.approx(0.0, abs=1e-3)
        assert comp["tm_score"] == pytest.approx(1.0, abs=1e-3)
