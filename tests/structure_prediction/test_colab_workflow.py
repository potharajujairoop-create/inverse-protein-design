"""Automated integration tests for Google Colab ESMFold batch export and import workflows.

These tests simulate the end-to-end exchange between IPDP-2's local CPU environment
and the mentor's Colab GPU session using authentic coordinate fixtures, verifying
exact manifest schema compatibility, sequence deduplication, partial batch recovery,
and defensive scientific validation.

Note:
These tests run entirely locally on CPU without downloading model weights or contacting
remote GPU runtimes, strictly simulating the notebook's packaging logic.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import copy
import json
from pathlib import Path
import zipfile

import numpy as np
import pytest

from structure_evaluation.comparison import StructuralComparator
from structure_evaluation.structure_parser import StructureParser
from structure_prediction.batch_exporter import (
    BatchExportError,
    StructurePredictionBatchExporter,
)
from structure_prediction.batch_importer import (
    BatchImportError,
    StructurePredictionBatchImporter,
)
from structure_prediction.cache_key import compute_prediction_cache_key
from structure_prediction.models import (
    ConfidenceMetadata,
    StructurePredictionRequest,
    StructurePredictionResult,
)
from structure_prediction.prediction_cache import StructurePredictionCache

SEQ_1L2Y = "NLYIQWLKDGGPSSGRPPPS"  # Authentic 20-residue sequence from sample_data/1L2Y.pdb
SEQ_TEST_2 = "MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG"

AA1_TO_AA3 = {
    "A": "ALA", "R": "ARG", "N": "ASN", "D": "ASP", "C": "CYS",
    "Q": "GLN", "E": "GLU", "G": "GLY", "H": "HIS", "I": "ILE",
    "L": "LEU", "K": "LYS", "M": "MET", "F": "PHE", "P": "PRO",
    "S": "SER", "T": "THR", "W": "TRP", "Y": "TYR", "V": "VAL",
}


def build_simulated_esmfold_pdb(sequence: str, mean_plddt: float = 88.5) -> str:
    """
    Constructs a PDB format string mirroring ESMFold's actual output:
    pLDDT populated in the temperature factor (B-factor) column of atom records.
    """
    lines = ["HEADER    ESMFOLD SIMULATED GPU PREDICTION\n"]
    atom_idx = 1
    for res_idx, aa in enumerate(sequence, start=1):
        res_3 = AA1_TO_AA3.get(aa, "ALA")
        x, y, z = float(res_idx * 1.5), float(res_idx * 0.8), float(res_idx * 0.2)
        plddt_val = min(100.0, max(0.0, mean_plddt + (res_idx % 5) - 2.0))

        # N
        lines.append(f"ATOM  {atom_idx:5d}  N   {res_3:3s} A{res_idx:4d}    {x:8.3f}{y:8.3f}{z:8.3f}  1.00{plddt_val:6.2f}           N\n")
        atom_idx += 1
        # CA
        lines.append(f"ATOM  {atom_idx:5d}  CA  {res_3:3s} A{res_idx:4d}    {x+0.5:8.3f}{y:8.3f}{z:8.3f}  1.00{plddt_val:6.2f}           C\n")
        atom_idx += 1
        # C
        lines.append(f"ATOM  {atom_idx:5d}  C   {res_3:3s} A{res_idx:4d}    {x+1.0:8.3f}{y:8.3f}{z:8.3f}  1.00{plddt_val:6.2f}           C\n")
        atom_idx += 1
        # O
        lines.append(f"ATOM  {atom_idx:5d}  O   {res_3:3s} A{res_idx:4d}    {x+1.2:8.3f}{y+0.5:8.3f}{z:8.3f}  1.00{plddt_val:6.2f}           O\n")
        atom_idx += 1

    lines.append("TER\nEND\n")
    return "".join(lines)


def package_simulated_colab_return_zip(
    zip_path: Path,
    batch_id: str,
    candidates: list[dict],
    predictor_version: str = "esm-2.0.0",
    checkpoint_version: str = "esmfold_v1",
) -> None:
    """Helper creating a valid Colab results ZIP exactly as produced by colab_esmfold_batch.ipynb."""
    manifest_candidates = []
    structure_files = {}

    for cand in candidates:
        cid = cand["candidate_id"]
        tid = cand.get("target_id", "default_target")
        seq = cand["sequence"]
        sha = hashlib.sha256(seq.encode("utf-8")).hexdigest()
        filename = f"{cid}.pdb"

        pdb_content = cand.get("pdb_content") or build_simulated_esmfold_pdb(seq)
        structure_files[filename] = pdb_content

        manifest_candidates.append({
            "candidate_id": cid,
            "target_id": tid,
            "sequence": seq,
            "sequence_sha256": sha,
            "structure_file": filename,
            "parameters": cand.get("parameters", {"output_format": "pdb"}),
            "confidence": {
                "plddt_source": "direct_output",
                "plddt_scale": "canonical_0_100",
                "source_scale": "fractional_0_1",
                "conversion_factor": 100.0,
                "conversion_applied": True,
                "conversion_method": "multiply_by_100",
                "model_name": checkpoint_version,
                "model_revision": "75a3841ee059df2bf4d56688166c8fb459ddd97a",
                "sequence_sha256": sha,
                "pdb_sha256": hashlib.sha256(pdb_content.encode("utf-8")).hexdigest(),
                "mean_plddt": cand.get("mean_plddt", 88.5),
                "confidence_provenance": "user_declared",
                "confidence_method": "esmfold_ca_b_factor",
                "warnings": ["Simulated Colab test session"],
            },
        })

    manifest_data = {
        "batch_id": batch_id,
        "predictor_name": "esmfold",
        "predictor_version": predictor_version,
        "checkpoint_version": checkpoint_version,
        "candidates": manifest_candidates,
    }

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest_data, indent=2))
        for fname, content in structure_files.items():
            zf.writestr(fname, content)


# =============================================================================
# 1. Normal Successful Colab Batch Round-Trip
# =============================================================================

def test_colab_workflow_normal_successful_round_trip(tmp_path):
    """Verifies that an export bundle processed by Colab logic is successfully imported."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    exporter = StructurePredictionBatchExporter(cache=cache)
    importer = StructurePredictionBatchImporter(cache=cache, assert_trusted_batch=True)

    candidates = [
        {"target_id": "target_1", "candidate_id": "cand_01", "sequence": SEQ_1L2Y, "parameters": {"output_format": "pdb"}},
        {"target_id": "target_1", "candidate_id": "cand_02", "sequence": SEQ_TEST_2, "parameters": {"output_format": "pdb"}},
    ]

    export_res = exporter.create_batch_export(
        candidates=candidates,
        predictor_name="esmfold",
        predictor_version="1.0.0",
        checkpoint_version="esmfold_3B_v1",
        output_dir=tmp_path / "exports",
        create_zip=True,
    )
    batch_id = export_res["batch_id"]

    # Simulate Colab return bundle
    return_zip = tmp_path / f"{batch_id}_colab_results.zip"
    package_simulated_colab_return_zip(
        zip_path=return_zip,
        batch_id=batch_id,
        candidates=candidates,
        predictor_version="esm-2.0.0",
        checkpoint_version="esmfold_v1",
    )

    import_summary = importer.import_zip_archive(return_zip)
    assert import_summary["status"] == "completed"
    assert import_summary["imported_count"] == 2
    assert import_summary["failed_count"] == 0

    # Verify lookups from cache
    req = StructurePredictionRequest.create(
        candidate_id="cand_01",
        input_sequence=SEQ_1L2Y,
        predictor_name="esmfold",
        prediction_parameters={"output_format": "pdb"},
    )
    lookup = cache.lookup(
        request=req,
        target_id="target_1",
        predictor_version="esm-2.0.0",
        checkpoint_version="esmfold_v1",
    )
    assert lookup.status == "STRUCTURE_CACHED"
    assert lookup.result is not None
    assert lookup.result.confidence_metadata.mean_plddt == 88.5
    assert lookup.result.confidence_metadata.confidence_provenance == "adapter_verified"


# =============================================================================
# 2. Sequence Deduplication & Cross-Target Associations
# =============================================================================

def test_colab_workflow_duplicate_sequences_across_targets(tmp_path):
    """Same sequence used for different candidates and targets shares structure without collision."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    exporter = StructurePredictionBatchExporter(cache=cache)
    importer = StructurePredictionBatchImporter(cache=cache)

    candidates = [
        {"target_id": "target_A", "candidate_id": "cand_alpha", "sequence": SEQ_1L2Y, "parameters": {"output_format": "pdb"}},
        {"target_id": "target_B", "candidate_id": "cand_beta", "sequence": SEQ_1L2Y, "parameters": {"output_format": "pdb"}},
    ]

    export_res = exporter.create_batch_export(
        candidates=candidates,
        predictor_name="esmfold",
        output_dir=tmp_path / "exports",
    )
    # 2 candidates exported, but only 1 unique sequence
    assert export_res["candidate_count"] == 2
    assert export_res["unique_sequence_count"] == 1

    return_zip = tmp_path / f"{export_res['batch_id']}_colab_results.zip"
    package_simulated_colab_return_zip(
        zip_path=return_zip,
        batch_id=export_res["batch_id"],
        candidates=candidates,
    )

    import_summary = importer.import_zip_archive(return_zip)
    assert import_summary["imported_count"] == 2

    # Verify both candidates can be independently looked up
    for cid, tid in [("cand_alpha", "target_A"), ("cand_beta", "target_B")]:
        req = StructurePredictionRequest.create(
            candidate_id=cid,
            input_sequence=SEQ_1L2Y,
            predictor_name="esmfold",
            prediction_parameters={"output_format": "pdb"},
        )
        lookup = cache.lookup(req, target_id=tid, predictor_version="esm-2.0.0", checkpoint_version="esmfold_v1")
        assert lookup.status == "STRUCTURE_CACHED"
        assert lookup.result.candidate_id == cid


# =============================================================================
# 3. Individual Prediction Failure & Partial Batch Recovery
# =============================================================================

def test_colab_workflow_partial_batch_recovery_and_failure_recording(tmp_path):
    """A batch with one failed candidate persists the successful one and records failure diagnostics."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    importer = StructurePredictionBatchImporter(cache=cache)
    batch_id = "batch-partial-colab-001"

    # Register batch export
    cache.record_batch_export(
        batch_id=batch_id,
        target_ids=["target_1"],
        candidate_count=2,
        predictor_name="esmfold",
        predictor_version="1.0.0",
        checkpoint_version="esmfold_3B_v1",
        manifest_dict={},
        items=[
            {"target_id": "target_1", "candidate_id": "cand_good", "sequence_sha256": hashlib.sha256(SEQ_1L2Y.encode("utf-8")).hexdigest()},
            {"target_id": "target_1", "candidate_id": "cand_bad", "sequence_sha256": hashlib.sha256(SEQ_TEST_2.encode("utf-8")).hexdigest()},
        ],
    )

    return_zip = tmp_path / "partial_results.zip"
    candidates = [
        # cand_good is valid
        {"candidate_id": "cand_good", "target_id": "target_1", "sequence": SEQ_1L2Y},
        # cand_bad has corrupted PDB text (unparseable)
        {"candidate_id": "cand_bad", "target_id": "target_1", "sequence": SEQ_TEST_2, "pdb_content": "INVALID CORRUPT DATA"},
    ]
    package_simulated_colab_return_zip(zip_path=return_zip, batch_id=batch_id, candidates=candidates)

    import_summary = importer.import_zip_archive(return_zip)
    assert import_summary["status"] == "partially_completed"
    assert import_summary["imported_count"] == 1
    assert import_summary["failed_count"] == 1

    # Good candidate is cached
    req_good = StructurePredictionRequest.create(candidate_id="cand_good", input_sequence=SEQ_1L2Y, predictor_name="esmfold", prediction_parameters={"output_format": "pdb"})
    assert cache.lookup(req_good, target_id="target_1", predictor_version="esm-2.0.0", checkpoint_version="esmfold_v1").status == "STRUCTURE_CACHED"

    # Bad candidate reports IMPORT_FAILED with parsing error details
    req_bad = StructurePredictionRequest.create(candidate_id="cand_bad", input_sequence=SEQ_TEST_2, predictor_name="esmfold", prediction_parameters={"output_format": "pdb"})
    bad_lookup = cache.lookup(req_bad, target_id="target_1", predictor_version="esm-2.0.0", checkpoint_version="esmfold_v1")
    assert bad_lookup.status == "IMPORT_FAILED"
    assert "parsing failed" in bad_lookup.error_message.lower()


# =============================================================================
# 4. Sequence Hash Mismatch & Concordance Rejection
# =============================================================================

def test_colab_workflow_sequence_hash_mismatch_rejected(tmp_path):
    """If returned manifest declares a sequence hash that does not match the sequence text, it is rejected."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    importer = StructurePredictionBatchImporter(cache=cache)
    batch_id = "batch-mismatch-001"

    return_zip = tmp_path / "mismatch_return.zip"
    with zipfile.ZipFile(return_zip, "w") as zf:
        manifest = {
            "batch_id": batch_id,
            "predictor_name": "esmfold",
            "predictor_version": "esm-2.0.0",
            "candidates": [
                {
                    "candidate_id": "cand_tampered",
                    "target_id": "target_1",
                    "sequence": SEQ_1L2Y,
                    "sequence_sha256": "0" * 64,  # Fraudulent hash
                    "structure_file": "cand_tampered.pdb",
                }
            ],
        }
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("cand_tampered.pdb", build_simulated_esmfold_pdb(SEQ_1L2Y))

    res = importer.import_zip_archive(return_zip)
    assert res["status"] == "failed"
    assert res["failed_count"] == 1
    assert "sha-256 mismatch" in res["items"][0]["error"].lower()


# =============================================================================
# 5. Missing Structure File Rejection
# =============================================================================

def test_colab_workflow_missing_structure_file_rejected(tmp_path):
    """If manifest references a structure file missing from the ZIP, candidate fails."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    importer = StructurePredictionBatchImporter(cache=cache)

    return_zip = tmp_path / "missing_file_return.zip"
    with zipfile.ZipFile(return_zip, "w") as zf:
        manifest = {
            "batch_id": "batch-missing-001",
            "predictor_name": "esmfold",
            "candidates": [
                {
                    "candidate_id": "cand_missing",
                    "target_id": "target_1",
                    "sequence": SEQ_1L2Y,
                    "structure_file": "non_existent.pdb",
                }
            ],
        }
        zf.writestr("manifest.json", json.dumps(manifest))

    res = importer.import_zip_archive(return_zip)
    assert res["failed_count"] == 1
    assert "not found in archive" in res["items"][0]["error"].lower()


# =============================================================================
# 6. Confidence Provenance Preservation (Trusted vs Unverified)
# =============================================================================

def test_colab_workflow_unverified_provenance_when_not_assert_trusted(tmp_path):
    """When imported with assert_trusted_batch=False, confidence_provenance is forced to unverified."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    importer = StructurePredictionBatchImporter(cache=cache, assert_trusted_batch=False)
    batch_id = "batch-untrusted-001"

    return_zip = tmp_path / "untrusted_return.zip"
    package_simulated_colab_return_zip(
        zip_path=return_zip,
        batch_id=batch_id,
        candidates=[{"candidate_id": "cand_untrusted", "target_id": "target_1", "sequence": SEQ_1L2Y}],
    )

    importer.import_zip_archive(return_zip)

    req = StructurePredictionRequest.create(
        candidate_id="cand_untrusted",
        input_sequence=SEQ_1L2Y,
        predictor_name="esmfold",
        prediction_parameters={"output_format": "pdb"},
    )
    lookup = cache.lookup(req, target_id="target_1", predictor_version="esm-2.0.0", checkpoint_version="esmfold_v1")
    assert lookup.status == "STRUCTURE_CACHED"
    assert lookup.result.confidence_metadata.confidence_provenance == "unverified"


# =============================================================================
# 7. Restart Persistence & Zero-GPU Structural Comparison
# =============================================================================

def test_colab_workflow_restart_persistence_and_structural_comparison(tmp_path):
    """Imported Colab predictions survive application restart and can be compared with StructuralComparator."""
    cache_dir = tmp_path / "persistent_colab_cache"
    cache = StructurePredictionCache(cache_dir=cache_dir)
    importer = StructurePredictionBatchImporter(cache=cache, assert_trusted_batch=True)
    batch_id = "batch-persist-001"

    # Use authentic 1L2Y sequence and structure
    target_pdb = Path("sample_data/1L2Y.pdb")
    if not target_pdb.exists():
        pytest.skip("sample_data/1L2Y.pdb not available.")

    target_content = target_pdb.read_text(encoding="utf-8")
    return_zip = tmp_path / "1l2y_colab_results.zip"
    package_simulated_colab_return_zip(
        zip_path=return_zip,
        batch_id=batch_id,
        candidates=[{
            "candidate_id": "cand_1l2y",
            "target_id": "1L2Y",
            "sequence": SEQ_1L2Y,
            "pdb_content": target_content,
        }],
    )

    importer.import_zip_archive(return_zip)

    # Simulate restart by creating a completely new cache instance on same path
    restarted_cache = StructurePredictionCache(cache_dir=cache_dir)
    req = StructurePredictionRequest.create(
        candidate_id="cand_1l2y",
        input_sequence=SEQ_1L2Y,
        predictor_name="esmfold",
        prediction_parameters={"output_format": "pdb"},
    )
    lookup = restarted_cache.lookup(req, target_id="1L2Y", predictor_version="esm-2.0.0", checkpoint_version="esmfold_v1")
    assert lookup.status == "STRUCTURE_CACHED"

    # Perform structural comparison locally (CPU only)
    parser = StructureParser()
    target_rec = parser.parse(target_pdb, structure_id="1L2Y")
    cand_rec = parser.parse(lookup.result.output_structure_path, structure_id="cand_1l2y")

    comparator = StructuralComparator()
    comp_res = comparator.compare(target_record=target_rec, candidate_record=cand_rec)

    assert comp_res.ca_rmsd_angstrom == pytest.approx(0.0, abs=1e-3)
    assert comp_res.fixed_alignment_tm_score == pytest.approx(1.0, abs=1e-3)


# =============================================================================
# 8. Hardened Checkpoint Resume & Recovery Verification
# =============================================================================

def _load_notebook_cell_functions() -> dict:
    """
    Dynamically loads and compiles the validation helper functions directly
    from notebooks/colab_esmfold_batch.ipynb Cell 6.
    Ensures all automated tests execute the literal notebook implementation.
    """
    nb_path = Path("notebooks/colab_esmfold_batch.ipynb")
    nb = json.loads(nb_path.read_text(encoding="utf-8"))
    cell_6_src = "".join(nb["cells"][6]["source"])
    ns = {
        "WORK_DIR": Path("/dummy"),
        "unique_seqs": [],
        "math": __import__("math"),
        "hashlib": __import__("hashlib"),
        "json": __import__("json"),
        "np": __import__("numpy"),
        "Path": Path,
    }
    code_to_exec = cell_6_src.split('print(f"Starting sequential inference')[0]
    exec(code_to_exec, ns)
    return {
        "validate_and_load_checkpoint": ns["validate_and_load_checkpoint"],
        "parse_and_validate_pdb_ca": ns["parse_and_validate_pdb_ca"],
        "THREE_TO_ONE": ns["THREE_TO_ONE"],
    }


def _create_valid_checkpoint(
    ckpt_dir: Path,
    sequence: str,
    predictor_version: str = "esm-2.0.0",
    checkpoint_version: str = "esmfold_v1",
    parameters: dict = None,
    mean_plddt: float = 90.0,
) -> tuple[str, str, dict]:
    """Helper creating a cryptographically and structurally valid checkpoint."""
    sha = hashlib.sha256(sequence.encode("utf-8")).hexdigest()
    pdb_text = build_simulated_esmfold_pdb(sequence, mean_plddt=mean_plddt)
    pdb_sha = hashlib.sha256(pdb_text.encode("utf-8")).hexdigest()
    if parameters is None:
        parameters = {"output_format": "pdb"}
    
    # Extract CA B-factors to populate plddt_values
    ca_plddts = []
    for line in pdb_text.splitlines():
        if line.startswith("ATOM") and len(line) >= 66 and line[12:16].strip() == "CA":
            ca_plddts.append(float(line[60:66].strip()))
            
    meta = {
        "sequence_sha256": sha,
        "sequence_length": len(sequence),
        "predictor_version": predictor_version,
        "checkpoint_version": checkpoint_version,
        "parameters": parameters,
        "pdb_sha256": pdb_sha,
        "plddt_scale": "canonical_0_100",
        "source_scale": "fractional_0_1",
        "conversion_factor": 100.0,
        "conversion_applied": True,
        "conversion_method": "multiply_by_100",
        "model_name": checkpoint_version,
        "model_revision": "75a3841ee059df2bf4d56688166c8fb459ddd97a",
        "mean_plddt": round(float(np.mean(ca_plddts)), 2),
        "plddt_values": [round(v, 2) for v in ca_plddts],
    }
    (ckpt_dir / f"{sha}.pdb").write_text(pdb_text, encoding="utf-8")
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return sha, pdb_text, meta


# 1. Duplicate C-alpha atoms
def test_colab_workflow_checkpoint_duplicate_ca_atoms_rejected(tmp_path):
    """PDB containing duplicate C-alpha atoms for the same residue is rejected."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    lines = pdb_text.splitlines(keepends=True)
    # Insert duplicate CA record for residue 1
    dup_line = "ATOM      3  CA  ASN A   1       2.050   0.850   0.250  1.00 87.50           C\n"
    lines.insert(2, dup_line)
    tampered_pdb = "".join(lines)
    (ckpt_dir / f"{sha}.pdb").write_text(tampered_pdb, encoding="utf-8")
    meta["pdb_sha256"] = hashlib.sha256(tampered_pdb.encode("utf-8")).hexdigest()
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")

    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None


# 2. Multiple chains
def test_colab_workflow_checkpoint_multiple_chains_rejected(tmp_path):
    """PDB containing atoms with a chain other than 'A' is rejected under the ESMFold contract."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    # Tamper chain identifier from 'A' to 'B'
    tampered_pdb = pdb_text.replace("ASN A   1", "ASN B   1")
    (ckpt_dir / f"{sha}.pdb").write_text(tampered_pdb, encoding="utf-8")
    meta["pdb_sha256"] = hashlib.sha256(tampered_pdb.encode("utf-8")).hexdigest()
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")

    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None


# 3. Insertion-code ambiguity
def test_colab_workflow_checkpoint_insertion_code_rejected(tmp_path):
    """PDB containing a non-blank insertion code is rejected."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    # Col 27 is insertion code. Change from ' ' to 'A'
    tampered_pdb = pdb_text.replace("ASN A   1 ", "ASN A   1A")
    (ckpt_dir / f"{sha}.pdb").write_text(tampered_pdb, encoding="utf-8")
    meta["pdb_sha256"] = hashlib.sha256(tampered_pdb.encode("utf-8")).hexdigest()
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")

    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None


# 4. Alternate-location ambiguity
def test_colab_workflow_checkpoint_alternate_location_rejected(tmp_path):
    """PDB containing a non-blank alternate location indicator is rejected."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    # Col 17 is alternate location indicator. Change '  CA  ' to '  CA B'
    tampered_pdb = pdb_text.replace("  CA  ASN", "  CAB ASN")
    (ckpt_dir / f"{sha}.pdb").write_text(tampered_pdb, encoding="utf-8")
    meta["pdb_sha256"] = hashlib.sha256(tampered_pdb.encode("utf-8")).hexdigest()
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")

    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None


# 5. Missing C-alpha records
def test_colab_workflow_checkpoint_missing_ca_records_rejected(tmp_path):
    """PDB with no C-alpha atoms is rejected."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    # Remove all CA records
    no_ca_lines = [l for l in pdb_text.splitlines(keepends=True) if " CA " not in l]
    tampered_pdb = "".join(no_ca_lines)
    (ckpt_dir / f"{sha}.pdb").write_text(tampered_pdb, encoding="utf-8")
    meta["pdb_sha256"] = hashlib.sha256(tampered_pdb.encode("utf-8")).hexdigest()
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")

    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None


# 6. Malformed C-alpha records
def test_colab_workflow_checkpoint_malformed_ca_record_rejected(tmp_path):
    """PDB with truncated or malformed C-alpha records is rejected."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    # Truncate a CA line so len < 66
    lines = pdb_text.splitlines(keepends=True)
    lines[1] = "ATOM      2  CA  ASN A   1\n"
    tampered_pdb = "".join(lines)
    (ckpt_dir / f"{sha}.pdb").write_text(tampered_pdb, encoding="utf-8")
    meta["pdb_sha256"] = hashlib.sha256(tampered_pdb.encode("utf-8")).hexdigest()
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")

    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None


# 7. Correct standard ESMFold-format PDB
def test_colab_workflow_checkpoint_standard_esmfold_format_valid(tmp_path):
    """Standard ESMFold PDB with single-chain A, sequential numbering, and finite coordinates is accepted."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    res = val_fn(
        sha=sha,
        expected_seq=SEQ_1L2Y,
        checkpoint_dir=ckpt_dir,
        expected_predictor_version="esm-2.0.0",
        expected_checkpoint_version="esmfold_v1",
        expected_parameters={"output_format": "pdb"},
    )
    assert res is not None
    assert res["pdb_text"] == pdb_text
    assert len(res["plddt_values"]) == len(SEQ_1L2Y)
    assert res["mean_plddt"] > 0.0


# 8. Equal-length amino acid substitution
def test_colab_workflow_checkpoint_equal_length_substitution_rejected(tmp_path):
    """Equal length sequence substitution (poly-Ala vs 1L2Y) fails sequence concordance."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    poly_ala_20 = "A" * len(SEQ_1L2Y)
    sha_ala, _, _ = _create_valid_checkpoint(ckpt_dir, poly_ala_20)

    res = val_fn(
        sha=sha_ala,
        expected_seq=SEQ_1L2Y,
        checkpoint_dir=ckpt_dir,
        expected_predictor_version="esm-2.0.0",
        expected_checkpoint_version="esmfold_v1",
    )
    assert res is None


# 9. Mean pLDDT metadata mismatch
def test_colab_workflow_checkpoint_mean_plddt_metadata_mismatch_rejected(tmp_path):
    """Metadata mean_plddt inconsistent with arithmetic mean of CA B-factors is rejected."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    # Tamper stored mean_plddt to be 50.0 while actual mean is ~88.5
    meta["mean_plddt"] = 50.0
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")

    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None


# 10. Non-finite mean pLDDT
def test_colab_workflow_checkpoint_non_finite_mean_plddt_rejected(tmp_path):
    """Metadata mean_plddt containing NaN, Infinity, or string is rejected."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    for bad_mean in ["NaN", float("nan"), float("inf"), -1.0, 150.0]:
        sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
        meta["mean_plddt"] = bad_mean
        (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")

        res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
        assert res is None


# 11. Missing predictor version
def test_colab_workflow_checkpoint_missing_predictor_version_rejected(tmp_path):
    """Checkpoint with missing or None predictor_version is rejected."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    meta["predictor_version"] = None
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")

    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None


# 12. Missing checkpoint identity
def test_colab_workflow_checkpoint_missing_checkpoint_identity_rejected(tmp_path):
    """Checkpoint with missing or None checkpoint_version is rejected."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    meta["checkpoint_version"] = None
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")

    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None


# 13. Unknown identity attempting to reuse a verified checkpoint
def test_colab_workflow_checkpoint_unknown_identity_rejected(tmp_path):
    """An unknown session or unknown checkpoint identity cannot match or be reused as verified."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    # Case A: Checkpoint was saved under unknown identity
    sha, _, _ = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y, checkpoint_version="checkpoint:unknown")
    res_a = val_fn(
        sha=sha,
        expected_seq=SEQ_1L2Y,
        checkpoint_dir=ckpt_dir,
        expected_predictor_version="esm-2.0.0",
        expected_checkpoint_version="esmfold_v1",
    )
    assert res_a is None

    # Case B: Active session has unknown identity attempting to reuse verified checkpoint
    sha_b, _, _ = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y, checkpoint_version="esmfold_v1")
    res_b = val_fn(
        sha=sha_b,
        expected_seq=SEQ_1L2Y,
        checkpoint_dir=ckpt_dir,
        expected_predictor_version="esm-2.0.0",
        expected_checkpoint_version="checkpoint:unknown",
    )
    assert res_b is None


# 14. Unknown three-letter residue
def test_colab_workflow_checkpoint_unknown_three_letter_residue_rejected(tmp_path):
    """If PDB has non-canonical or unknown 3-letter residue, it is rejected."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    tampered_pdb = pdb_text.replace("ASN A   1", "UNK A   1")
    tampered_sha = hashlib.sha256(tampered_pdb.encode("utf-8")).hexdigest()
    (ckpt_dir / f"{sha}.pdb").write_text(tampered_pdb, encoding="utf-8")
    meta["pdb_sha256"] = tampered_sha
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")

    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None


# 15. Incorrect residue ordering
def test_colab_workflow_checkpoint_incorrect_residue_ordering_rejected(tmp_path):
    """If residue numbering is non-sequential or out of order, it is rejected."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    tampered_pdb = pdb_text.replace(" A   2 ", " A   5 ")
    tampered_sha = hashlib.sha256(tampered_pdb.encode("utf-8")).hexdigest()
    (ckpt_dir / f"{sha}.pdb").write_text(tampered_pdb, encoding="utf-8")
    meta["pdb_sha256"] = tampered_sha
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")

    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None


# 16. Non-finite coordinates (NaN, Inf)
def test_colab_workflow_checkpoint_non_finite_coordinates_rejected(tmp_path):
    """If coordinates contain NaN or Infinity, it is rejected."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    for bad_coord in ["     NaN", "     Inf", "    -Inf"]:
        sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
        tampered_pdb = pdb_text.replace("   2.000   0.800   0.200", f"{bad_coord}   0.800   0.200")
        tampered_sha = hashlib.sha256(tampered_pdb.encode("utf-8")).hexdigest()
        (ckpt_dir / f"{sha}.pdb").write_text(tampered_pdb, encoding="utf-8")
        meta["pdb_sha256"] = tampered_sha
        (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")

        res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
        assert res is None


# 17. Corrupted PDB SHA-256
def test_colab_workflow_checkpoint_corrupted_pdb_sha_rejected(tmp_path):
    """If PDB file content has been altered and no longer matches metadata pdb_sha256, it is rejected."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    (ckpt_dir / f"{sha}.pdb").write_text(pdb_text + "\nREMARK Tampered\n", encoding="utf-8")

    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None


# 18. Corrupted metadata
def test_colab_workflow_checkpoint_corrupted_metadata_rejected(tmp_path):
    """Corrupted JSON or mismatched sequence SHA in metadata is rejected."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)

    # 1. Invalid JSON syntax
    (ckpt_dir / f"{sha}_meta.json").write_text("{ corrupt json ", encoding="utf-8")
    assert val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1") is None

    # 2. Sequence SHA mismatch in metadata
    meta["sequence_sha256"] = "0" * 64
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    assert val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1") is None


# 19. Predictor version mismatch
def test_colab_workflow_checkpoint_predictor_version_mismatch_rejected(tmp_path):
    """If checkpoint predictor version does not match active session, it is rejected."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, _, _ = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y, predictor_version="esm-1.0.0")

    res = val_fn(
        sha=sha,
        expected_seq=SEQ_1L2Y,
        checkpoint_dir=ckpt_dir,
        expected_predictor_version="esm-2.0.0",
        expected_checkpoint_version="esmfold_v1",
    )
    assert res is None


# 20. Inference parameter mismatch
def test_colab_workflow_checkpoint_parameters_mismatch_rejected(tmp_path):
    """If parameters differ from request (e.g. output_format), checkpoint is rejected."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, _, _ = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y, parameters={"output_format": "pdb"})

    res = val_fn(
        sha=sha,
        expected_seq=SEQ_1L2Y,
        checkpoint_dir=ckpt_dir,
        expected_predictor_version="esm-2.0.0",
        expected_checkpoint_version="esmfold_v1",
        expected_parameters={"output_format": "cif"},
    )
    assert res is None


# 21. Missing PDB or metadata
def test_colab_workflow_checkpoint_missing_files_rejected(tmp_path):
    """Missing PDB or missing metadata triggers safe None return."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, _, _ = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    (ckpt_dir / f"{sha}.pdb").unlink()
    assert val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1") is None

    _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    (ckpt_dir / f"{sha}_meta.json").unlink()
    assert val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1") is None


# 22. Interrupted checkpoint persistence
def test_colab_workflow_checkpoint_interrupted_write_rejected(tmp_path):
    """Temporary files from an interrupted write are never mistaken for completed checkpoints."""
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha = hashlib.sha256(SEQ_1L2Y.encode("utf-8")).hexdigest()
    (ckpt_dir / f"{sha}.pdb.tmp").write_text("ATOM  ...", encoding="utf-8")
    (ckpt_dir / f"{sha}_meta.json.tmp").write_text("{}", encoding="utf-8")

    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None


# 23. Complete Candidate Preservation After Resume & Import
def test_colab_workflow_checkpoint_resume_preserves_all_candidates_in_return_manifest(tmp_path):
    """
    Simulates a multi-candidate batch where one sequence is resumed from verified checkpoint
    and another is freshly computed. Asserts that all candidates are preserved in return bundle
    without candidate loss and imported cleanly into the cache.
    """
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    importer = StructurePredictionBatchImporter(cache=cache, assert_trusted_batch=True)
    batch_id = "batch-resume-001"

    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]

    # Sequence 1 (resumed from verified checkpoint)
    seq1 = SEQ_1L2Y
    sha1, pdb1, _ = _create_valid_checkpoint(ckpt_dir, seq1)

    # Sequence 2 (freshly computed)
    seq2 = SEQ_TEST_2
    sha2 = hashlib.sha256(seq2.encode("utf-8")).hexdigest()
    pdb2 = build_simulated_esmfold_pdb(seq2, mean_plddt=92.0)

    # Candidates: cand_resumed (seq1), cand_fresh (seq2), cand_resumed_dup (seq1 cross-target)
    candidates = [
        {"candidate_id": "cand_resumed", "target_id": "target_1", "sequence_sha256": sha1, "sequence": seq1},
        {"candidate_id": "cand_fresh", "target_id": "target_1", "sequence_sha256": sha2, "sequence": seq2},
        {"candidate_id": "cand_resumed_dup", "target_id": "target_2", "sequence_sha256": sha1, "sequence": seq1},
    ]

    computed_results = {}
    unique_seqs = {sha1: seq1, sha2: seq2}

    for sha, seq in unique_seqs.items():
        cached = val_fn(
            sha=sha,
            expected_seq=seq,
            checkpoint_dir=ckpt_dir,
            expected_predictor_version="esm-2.0.0",
            expected_checkpoint_version="esmfold_v1",
            expected_parameters={"output_format": "pdb"},
        )
        if cached is not None:
            computed_results[sha] = cached
        else:
            # Fresh simulated inference
            ca_plddts = []
            for line in pdb2.splitlines():
                if line.startswith("ATOM") and len(line) >= 66 and line[12:16].strip() == "CA":
                    ca_plddts.append(float(line[60:66].strip()))
            computed_results[sha] = {
                "pdb_text": pdb2,
                "mean_plddt": float(np.mean(ca_plddts)),
                "plddt_values": ca_plddts,
            }

    out_dir = tmp_path / "output"
    out_dir.mkdir()
    return_candidates = []
    for cand in candidates:
        cid = cand["candidate_id"]
        sha = cand["sequence_sha256"]
        assert sha in computed_results  # Critical: all sequences survived
        res = computed_results[sha]
        pdb_file = f"{cid}.pdb"
        (out_dir / pdb_file).write_text(res["pdb_text"], encoding="utf-8")
        return_candidates.append({
            "candidate_id": cid,
            "target_id": cand["target_id"],
            "sequence": cand["sequence"],
            "sequence_sha256": sha,
            "structure_file": pdb_file,
            "parameters": {"output_format": "pdb"},
            "confidence": {
                "plddt_source": "direct_output",
                "plddt_scale": "canonical_0_100",
                "source_scale": "fractional_0_1",
                "conversion_factor": 100.0,
                "conversion_applied": True,
                "conversion_method": "multiply_by_100",
                "model_name": "esmfold_v1",
                "model_revision": "75a3841ee059df2bf4d56688166c8fb459ddd97a",
                "sequence_sha256": sha,
                "pdb_sha256": hashlib.sha256(res["pdb_text"].encode("utf-8")).hexdigest(),
                "mean_plddt": res["mean_plddt"],
                "confidence_provenance": "user_declared",
                "confidence_method": "esmfold_ca_b_factor",
            },
        })

    assert len(return_candidates) == 3

    return_zip = tmp_path / f"{batch_id}_colab_results.zip"
    with zipfile.ZipFile(return_zip, "w") as zf:
        manifest = {
            "batch_id": batch_id,
            "predictor_name": "esmfold",
            "predictor_version": "esm-2.0.0",
            "checkpoint_version": "esmfold_v1",
            "candidates": return_candidates,
        }
        zf.writestr("manifest.json", json.dumps(manifest))
        for cand in return_candidates:
            zf.write(out_dir / cand["structure_file"], arcname=cand["structure_file"])

    summary = importer.import_zip_archive(return_zip)
    assert summary["status"] == "completed"
    assert summary["imported_count"] == 3
    assert summary["failed_count"] == 0


# =========================================================================
# Phase 6D.3.9.7: Final PDB Contract & Confidence Validation Tests
# =========================================================================

def test_colab_workflow_checkpoint_genuine_multi_chain_rejected(tmp_path):
    """
    Genuine multi-chain PDB containing valid Chain A CA records followed by
    valid Chain B CA records is strictly rejected by the parser and checkpoint loader.
    """
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    parse_fn = fns["parse_and_validate_pdb_ca"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    
    # Append valid Chain B C-alpha records after Chain A
    chain_b_ca = (
        "ATOM     21  CA  ALA B   1       1.000   2.000   3.000  1.00 85.00           C\n"
        "ATOM     22  CA  GLY B   2       2.000   3.000   4.000  1.00 86.00           C\n"
    )
    tampered_pdb = pdb_text + chain_b_ca
    
    # 1. Direct parser verification
    with pytest.raises(ValueError, match="Unexpected chain identifier 'B'"):
        parse_fn(tampered_pdb.splitlines(keepends=True), SEQ_1L2Y)
        
    # 2. Checkpoint validator verification
    (ckpt_dir / f"{sha}.pdb").write_text(tampered_pdb, encoding="utf-8")
    meta["pdb_sha256"] = hashlib.sha256(tampered_pdb.encode("utf-8")).hexdigest()
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")

    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None


def test_colab_workflow_checkpoint_chain_b_non_ca_atom_rejected(tmp_path):
    """
    PDB containing valid Chain A CA records and a non-CA ATOM record belonging to
    Chain B (e.g. nitrogen atom) is strictly rejected, confirming that non-CA records
    on secondary chains cannot bypass parser validation.
    """
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    parse_fn = fns["parse_and_validate_pdb_ca"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    
    # Append a non-CA ATOM record with chain 'B'
    chain_b_non_ca = "ATOM     21  N   ALA B   1       1.000   2.000   3.000  1.00 85.00           N\n"
    tampered_pdb = pdb_text + chain_b_non_ca
    
    # 1. Direct parser verification
    with pytest.raises(ValueError, match="Unexpected chain identifier 'B'"):
        parse_fn(tampered_pdb.splitlines(keepends=True), SEQ_1L2Y)
        
    # 2. Checkpoint validator verification
    (ckpt_dir / f"{sha}.pdb").write_text(tampered_pdb, encoding="utf-8")
    meta["pdb_sha256"] = hashlib.sha256(tampered_pdb.encode("utf-8")).hexdigest()
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")

    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None


def test_colab_workflow_checkpoint_mean_plddt_tolerance_boundaries(tmp_path):
    """
    Evaluates the strict 0.01 tolerance bound for mean_plddt and per-residue plddts:
    - Deviations <= 0.01 (inclusive, e.g. 0.005, 0.010) are accepted as valid rounding artifacts.
    - Deviations > 0.01 (e.g. 0.015, 0.020) are strictly rejected.
    - Non-finite values (NaN, +inf, -inf) are strictly rejected.
    - Per-residue plddt deviation > 0.01 is strictly rejected.
    """
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, pdb_text, base_meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    true_mean = base_meta["mean_plddt"]  # e.g. 88.50

    # 1. Deviation = 0.005 (within 0.01) -> ACCEPTED
    meta = copy.deepcopy(base_meta)
    meta["mean_plddt"] = round(true_mean + 0.005, 3)
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is not None

    # 2. Deviation = 0.010 (boundary, <= 0.01) -> ACCEPTED
    meta = copy.deepcopy(base_meta)
    meta["mean_plddt"] = round(true_mean + 0.010, 2)
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is not None

    # 3. Deviation = 0.015 (> 0.01) -> REJECTED
    meta = copy.deepcopy(base_meta)
    meta["mean_plddt"] = round(true_mean + 0.015, 3)
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None

    # 4. Deviation = 0.020 (> 0.01) -> REJECTED
    meta = copy.deepcopy(base_meta)
    meta["mean_plddt"] = round(true_mean + 0.020, 2)
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None

    # 5. Non-finite: NaN -> REJECTED
    meta = copy.deepcopy(base_meta)
    meta["mean_plddt"] = float("nan")
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None

    # 6. Non-finite: Infinity -> REJECTED
    meta = copy.deepcopy(base_meta)
    meta["mean_plddt"] = float("inf")
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None

    # 7. Per-residue plddts within tolerance (0.01) -> ACCEPTED
    meta = copy.deepcopy(base_meta)
    meta["plddt_values"][0] = round(meta["plddt_values"][0] + 0.01, 2)
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is not None

    # 8. Per-residue plddts outside tolerance (0.02) -> REJECTED
    meta = copy.deepcopy(base_meta)
    meta["plddt_values"][0] = round(meta["plddt_values"][0] + 0.02, 2)
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    res = val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1")
    assert res is None


def test_colab_workflow_checkpoint_truncated_atom_record_rejected(tmp_path):
    """
    PDB records starting with ATOM that are truncated (len < 54 for general ATOM,
    or len < 66 for CA atom) are strictly rejected with explicit ValueError.
    """
    fns = _load_notebook_cell_functions()
    val_fn = fns["validate_and_load_checkpoint"]
    parse_fn = fns["parse_and_validate_pdb_ca"]
    ckpt_dir = tmp_path / "checkpoints"
    ckpt_dir.mkdir()

    sha, pdb_text, meta = _create_valid_checkpoint(ckpt_dir, SEQ_1L2Y)
    
    # Case A: Truncated general ATOM record (len < 54, e.g. 25 chars)
    short_atom_pdb = pdb_text + "ATOM      1  N   ALA A   1\n"
    with pytest.raises(ValueError, match="Malformed/truncated ATOM record"):
        parse_fn(short_atom_pdb.splitlines(keepends=True), SEQ_1L2Y)
    
    (ckpt_dir / f"{sha}.pdb").write_text(short_atom_pdb, encoding="utf-8")
    meta["pdb_sha256"] = hashlib.sha256(short_atom_pdb.encode("utf-8")).hexdigest()
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    assert val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1") is None

    # Case B: Truncated CA atom record (54 <= len < 66, coords present but missing B-factor)
    lines = pdb_text.splitlines(keepends=True)
    ca_idx = next(i for i, l in enumerate(lines) if l.startswith("ATOM") and len(l) >= 16 and l[12:16].strip() == "CA")
    lines[ca_idx] = lines[ca_idx][:54] + "\n"
    truncated_ca_pdb = "".join(lines)
    with pytest.raises(ValueError, match="Malformed/truncated C-alpha ATOM record"):
        parse_fn(truncated_ca_pdb.splitlines(keepends=True), SEQ_1L2Y)

    (ckpt_dir / f"{sha}.pdb").write_text(truncated_ca_pdb, encoding="utf-8")
    meta["pdb_sha256"] = hashlib.sha256(truncated_ca_pdb.encode("utf-8")).hexdigest()
    (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    assert val_fn(sha=sha, expected_seq=SEQ_1L2Y, checkpoint_dir=ckpt_dir, expected_predictor_version="esm-2.0.0", expected_checkpoint_version="esmfold_v1") is None
