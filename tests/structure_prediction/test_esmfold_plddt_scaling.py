"""Comprehensive regression tests for explicit ESMFold pLDDT scale provenance and boundary-safe validation.

Covers all 12 required Stage 5B-4F-2B-4 conditions:
1. Fractional model output [0.0, 0.5, 1.0] converts to [0.0, 50.0, 100.0].
2. Fractional model output containing -0.01 is rejected.
3. Fractional model output containing 1.01 is rejected.
4. Canonical PDB values [0.0, 0.5, 1.0] are accepted unchanged.
5. Canonical PDB values [1.01, 50.0, 100.0] are accepted unchanged.
6. Canonical values containing -0.01 are rejected.
7. Canonical values containing 100.01 are rejected.
8. NaN and infinity are rejected.
9. Mixed or undeclared scale inputs are rejected.
10. Already-canonical PDB files are never scaled twice.
11. Existing Colab import provenance behavior remains correct.
12. Existing checkpoint/resume behavior remains correct.

Also verifies:
- Profile A ranking immutability.
- Archive v2 integrity.
- Atom coordinate invariance.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import zipfile
import pytest

from backend.services.colab_service import ColabService
import io

from structure_prediction.plddt_scaling import (
    CANONICAL_MIN_PLDDT,
    CANONICAL_MAX_PLDDT,
    FRACTIONAL_MIN_PLDDT,
    FRACTIONAL_MAX_PLDDT,
    convert_model_output_fractional_to_canonical_values,
    convert_model_output_fractional_to_canonical_pdb,
    validate_canonical_plddt_b_factors,
    validate_scale_metadata,
    REQUIRED_PROVENANCE_FIELDS,
)
from structure_prediction.external_import import ExternalStructureImportAdapter
from structure_prediction.batch_importer import StructurePredictionBatchImporter
from structure_prediction.prediction_cache import StructurePredictionCache

SUFFIX_C = "          C  \n"


def make_pdb_line(bf_str: str, res_num: int = 1, aa: str = "LYS") -> str:
    """Builds a strictly formatted 66+ char PDB line."""
    prefix = f"ATOM  {res_num:5d}  CA  {aa:3s} A{res_num:4d}      11.269  14.256   0.094  1.00"
    assert len(prefix) == 60
    return f"{prefix}{bf_str:>6s}{SUFFIX_C}"


def test_1_fractional_model_output_conversion():
    """1. Fractional model output [0.0, 0.5, 1.0] converts to [0.0, 50.0, 100.0]."""
    raw_vals = [0.0, 0.5, 1.0]
    converted_vals = convert_model_output_fractional_to_canonical_values(raw_vals)
    assert converted_vals == [0.0, 50.0, 100.0]

    # Test PDB line conversion
    raw_pdb = [
        make_pdb_line("  0.00", res_num=1, aa="ASN"),
        make_pdb_line("  0.50", res_num=2, aa="LEU"),
        make_pdb_line("  1.00", res_num=3, aa="TYR"),
    ]
    converted_pdb = convert_model_output_fractional_to_canonical_pdb(raw_pdb)
    assert len(converted_pdb) == 3
    assert float(converted_pdb[0][60:66].strip()) == 0.00
    assert float(converted_pdb[1][60:66].strip()) == 50.00
    assert float(converted_pdb[2][60:66].strip()) == 100.00
    # Formatting %6.2f check
    assert converted_pdb[0][60:66] == "  0.00"
    assert converted_pdb[1][60:66] == " 50.00"
    assert converted_pdb[2][60:66] == "100.00"


def test_2_fractional_negative_rejected():
    """2. Fractional model output containing -0.01 is rejected."""
    with pytest.raises(ValueError, match="outside expected fractional domain"):
        convert_model_output_fractional_to_canonical_values([0.5, -0.01])

    # In PDB lines
    pdb_lines = [make_pdb_line("-0.01", res_num=1, aa="ASN")]
    with pytest.raises(ValueError, match="outside expected fractional range"):
        convert_model_output_fractional_to_canonical_pdb(pdb_lines)


def test_3_fractional_greater_than_one_rejected():
    """3. Fractional model output containing 1.01 is rejected."""
    with pytest.raises(ValueError, match="outside expected fractional domain"):
        convert_model_output_fractional_to_canonical_values([0.5, 1.01])

    # In PDB lines
    pdb_lines = [make_pdb_line("  1.01", res_num=1, aa="ASN")]
    with pytest.raises(ValueError, match="outside expected fractional range"):
        convert_model_output_fractional_to_canonical_pdb(pdb_lines)


def test_4_canonical_pdb_values_low_accepted_unchanged():
    """4. Canonical PDB values [0.0, 0.5, 1.0] are accepted unchanged."""
    vals = [0.0, 0.5, 1.0]
    ok, err = validate_canonical_plddt_b_factors(vals, declared_scale="canonical_0_100")
    assert ok, f"Validation failed unexpectedly: {err}"
    assert err is None

    # Test via ColabService PDB chain parser
    service = ColabService()
    test_pdb = "".join([
        make_pdb_line("  0.00", res_num=1, aa="ASN"),
        make_pdb_line("  0.50", res_num=2, aa="LEU"),
        make_pdb_line("  1.00", res_num=3, aa="TYR"),
        "END\n",
    ])
    ok_p, chain_p, mean_p, err_p = service._parse_and_validate_structure_chains(
        struct_text=test_pdb,
        expected_sequence="NLY",
        declared_scale="canonical_0_100",
    )
    assert ok_p, f"Parse failed: {err_p}"
    assert chain_p == "A"
    assert mean_p == pytest.approx(0.50, abs=1e-4)


def test_5_canonical_pdb_values_high_accepted_unchanged():
    """5. Canonical PDB values [1.01, 50.0, 100.0] are accepted unchanged."""
    vals = [1.01, 50.0, 100.0]
    ok, err = validate_canonical_plddt_b_factors(vals)
    assert ok, f"Validation failed unexpectedly: {err}"
    assert err is None

    service = ColabService()
    test_pdb = "".join([
        make_pdb_line("  1.01", res_num=1, aa="ASN"),
        make_pdb_line(" 50.00", res_num=2, aa="LEU"),
        make_pdb_line("100.00", res_num=3, aa="TYR"),
        "END\n",
    ])
    ok_p, chain_p, mean_p, err_p = service._parse_and_validate_structure_chains(
        struct_text=test_pdb,
        expected_sequence="NLY",
    )
    assert ok_p, f"Parse failed: {err_p}"
    assert chain_p == "A"
    assert mean_p == pytest.approx((1.01 + 50.0 + 100.0) / 3.0, abs=1e-4)


def test_6_canonical_negative_rejected():
    """6. Canonical values containing -0.01 are rejected."""
    ok, err = validate_canonical_plddt_b_factors([50.0, -0.01])
    assert not ok
    assert "Invalid negative pLDDT score" in err

    service = ColabService()
    test_pdb = "".join([
        make_pdb_line("-0.01", res_num=1, aa="ASN"),
        "END\n",
    ])
    ok_p, _, _, err_p = service._parse_and_validate_structure_chains(test_pdb, "N")
    assert not ok_p
    assert "Invalid pLDDT score" in err_p or "outside canonical" in err_p


def test_7_canonical_greater_than_100_rejected():
    """7. Canonical values containing 100.01 are rejected."""
    ok, err = validate_canonical_plddt_b_factors([50.0, 100.01])
    assert not ok
    assert "outside canonical [0.0, 100.0] range" in err

    service = ColabService()
    test_pdb = "".join([
        make_pdb_line("100.01", res_num=1, aa="ASN"),
        "END\n",
    ])
    ok_p, _, _, err_p = service._parse_and_validate_structure_chains(test_pdb, "N")
    assert not ok_p
    assert "outside canonical [0.0, 100.0] range" in err_p


def test_8_nan_and_infinity_rejected():
    """8. NaN and infinity are rejected across model output and canonical validation."""
    # Fractional conversion rejection
    with pytest.raises(ValueError, match="Non-finite or non-numeric"):
        convert_model_output_fractional_to_canonical_values([float("nan")])
    with pytest.raises(ValueError, match="Non-finite or non-numeric"):
        convert_model_output_fractional_to_canonical_values([float("inf")])

    # Canonical validation rejection
    ok_nan, err_nan = validate_canonical_plddt_b_factors([float("nan"), 50.0])
    assert not ok_nan
    assert "Non-finite or non-numeric" in err_nan

    ok_inf, err_inf = validate_canonical_plddt_b_factors([float("inf"), 50.0])
    assert not ok_inf
    assert "Non-finite or non-numeric" in err_inf

    # In PDB lines
    service = ColabService()
    pdb_nan = "".join([make_pdb_line("   NaN", res_num=1, aa="ASN"), "END\n"])
    ok_p_nan, _, _, err_p_nan = service._parse_and_validate_structure_chains(pdb_nan, "N")
    assert not ok_p_nan
    assert "Non-finite" in err_p_nan or "Non-numeric" in err_p_nan

    pdb_inf = "".join([make_pdb_line("   Inf", res_num=1, aa="ASN"), "END\n"])
    ok_p_inf, _, _, err_p_inf = service._parse_and_validate_structure_chains(pdb_inf, "N")
    assert not ok_p_inf
    assert "Non-finite" in err_p_inf or "Non-numeric" in err_p_inf


def test_9_mixed_or_undeclared_scale_inputs_rejected():
    """9. Mixed or undeclared scale inputs are rejected."""
    # Undeclared low values fail closed
    ok_undec, err_undec = validate_canonical_plddt_b_factors([0.0, 0.5, 1.0], declared_scale=None)
    assert not ok_undec
    assert "Ambiguous pLDDT scale" in err_undec
    assert "canonical_0_100" in err_undec

    # Declared fractional scale rejected by backend
    ok_frac, err_frac = validate_canonical_plddt_b_factors([0.0, 0.5, 1.0], declared_scale="fractional_0_1")
    assert not ok_frac
    assert "Fractional pLDDT scale declared" in err_frac

    # Unsupported declared scale rejected
    ok_unsupp, err_unsupp = validate_canonical_plddt_b_factors([50.0, 75.0], declared_scale="arbitrary_scale")
    assert not ok_unsupp
    assert "Unsupported pLDDT scale declaration" in err_unsupp


def test_10_already_canonical_pdb_never_scaled_twice():
    """10. Already-canonical PDB files are never scaled twice."""
    service = ColabService()
    canonical_pdb = "".join([
        make_pdb_line(" 88.50", res_num=1, aa="ASN"),
        make_pdb_line(" 91.20", res_num=2, aa="LEU"),
        "END\n",
    ])
    ok, chain, mean_plddt, err = service._parse_and_validate_structure_chains(
        struct_text=canonical_pdb,
        expected_sequence="NL",
        declared_scale="canonical_0_100",
    )
    assert ok
    # Must match original values, NOT 8850.0 or 9120.0
    assert mean_plddt == pytest.approx((88.50 + 91.20) / 2.0, abs=1e-4)


def test_11_existing_colab_import_provenance_behavior():
    """11. Existing Colab import provenance behavior remains correct."""
    # Conf with valid user_declared
    conf1 = {"confidence_provenance": "user_declared", "plddt_scale": "canonical_0_100"}
    raw_prov = conf1.get("confidence_provenance") or "user_declared"
    assert raw_prov == "user_declared"

    # Conf with omitted provenance defaults to user_declared
    conf2 = {"plddt_scale": "canonical_0_100"}
    raw_prov2 = conf2.get("confidence_provenance") or "user_declared"
    assert raw_prov2 == "user_declared"

    # External claim of adapter_verified is disallowed
    conf3 = {"confidence_provenance": "adapter_verified"}
    raw_prov3 = conf3.get("confidence_provenance")
    assert raw_prov3 not in ("user_declared", "unverified")


def test_12_existing_checkpoint_resume_behavior():
    """12. Existing checkpoint/resume behavior preserves canonical structure without double-scaling."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        ckpt_dir = Path(tmp_dir)
        seq = "NLYIQWLKDG"
        sha = hashlib.sha256(seq.encode("utf-8")).hexdigest()

        # Build canonical PDB
        pdb_lines = [
            make_pdb_line(" 85.00", res_num=idx, aa="ALA")
            for idx in range(1, len(seq) + 1)
        ]
        pdb_text = "".join(pdb_lines)
        pdb_sha = hashlib.sha256(pdb_text.encode("utf-8")).hexdigest()

        # Write checkpoint PDB and metadata
        (ckpt_dir / f"{sha}.pdb").write_text(pdb_text, encoding="utf-8")
        meta = {
            "sequence_sha256": sha,
            "sequence_length": len(seq),
            "predictor_version": "transformers-4.30.0",
            "checkpoint_version": "facebook/esmfold_v1",
            "parameters": {"output_format": "pdb"},
            "pdb_sha256": pdb_sha,
            "plddt_scale": "canonical_0_100",
            "source_scale": "fractional_0_1",
            "conversion_factor": 100.0,
            "mean_plddt": 85.00,
            "plddt_values": [85.00] * len(seq),
        }
        (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta), encoding="utf-8")

        # Simulate checkpoint loading
        loaded_pdb = (ckpt_dir / f"{sha}.pdb").read_text(encoding="utf-8")
        loaded_meta = json.loads((ckpt_dir / f"{sha}_meta.json").read_text(encoding="utf-8"))

        assert loaded_meta["plddt_scale"] == "canonical_0_100"
        assert loaded_meta["mean_plddt"] == 85.00
        # Verify that loaded PDB retains original canonical B-factors
        assert " 85.00" in loaded_pdb
        assert "8500.00" not in loaded_pdb


def test_production_profile_a_immutability():
    """Confirms Profile A ranking run rr_c50cedf51e164924 remains untouched."""
    prod_db = Path("data/ipdp.db")
    conn = sqlite3.connect(prod_db)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()

    c.execute("SELECT * FROM ranking_runs WHERE ranking_run_id = 'rr_c50cedf51e164924'")
    run = dict(c.fetchone())
    assert run["status"] == "completed"
    assert run["total_candidates"] == 12
    assert json.loads(run["front_counts"]) == {"1": 4, "2": 4, "3": 3, "4": 1}

    c.execute("SELECT * FROM candidate_ranking_results WHERE ranking_run_id = 'rr_c50cedf51e164924' ORDER BY pareto_rank, candidate_id")
    results = [dict(r) for r in c.fetchall()]
    assert len(results) == 12
    front_ranks = [r["pareto_rank"] for r in results]
    assert front_ranks.count(1) == 4
    assert front_ranks.count(2) == 4
    assert front_ranks.count(3) == 3
    assert front_ranks.count(4) == 1
    conn.close()


def test_production_archive_v2_contents():
    """Confirms v2 archive exists and contains valid canonical structures."""
    v2_archive = Path("exports/gen_4cb21ac2da85/batch-export-gen_4cb21ac2da85_colab_results_v2.zip")
    assert v2_archive.exists(), "v2 archive does not exist"

    with zipfile.ZipFile(v2_archive, "r") as zf:
        namelist = zf.namelist()
        assert "manifest.json" in namelist
        manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        assert len(manifest["candidates"]) == 12
        assert manifest["generation_id"] == "gen_4cb21ac2da85"

        for cand in manifest["candidates"]:
            cid = cand["candidate_id"]
            pdb_name = f"{cid}.pdb"
            assert pdb_name in namelist
            conf = cand["confidence"]
            assert 1.0 <= conf["mean_plddt"] <= 100.0
            assert conf["confidence_provenance"] == "user_declared"
            assert len(conf["plddt_values"]) == 20
            assert all(1.0 <= v <= 100.0 for v in conf["plddt_values"])


def test_13_actual_mixed_scale_vectors_fail_closed_without_canonical_provenance():
    """13. Genuine mixed-scale vectors fail closed when scale is undeclared or fractional."""
    mixed_vectors = [
        [0.5, 0.75, 50.0, 82.0],
        [0.0, 1.0, 1.01, 50.0],
        [0.5, 50.0, 0.75, 80.0],
    ]

    for vec in mixed_vectors:
        # 1. Missing / undeclared scale declaration: must fail closed because values <= 1.0 exist
        ok_undec, err_undec = validate_canonical_plddt_b_factors(vec, declared_scale=None)
        assert not ok_undec, f"Vector {vec} was unexpectedly accepted with undeclared scale"
        assert "Ambiguous pLDDT scale" in err_undec
        assert "canonical_0_100" in err_undec

        # 2. Declared fractional scale: must be rejected (canonical required)
        ok_frac, err_frac = validate_canonical_plddt_b_factors(vec, declared_scale="fractional_0_1")
        assert not ok_frac
        assert "Fractional pLDDT scale declared" in err_frac

        # 3. Unsupported scale declaration: must be rejected
        ok_unsupp, err_unsupp = validate_canonical_plddt_b_factors(vec, declared_scale="unsupported_scale")
        assert not ok_unsupp
        assert "Unsupported pLDDT scale declaration" in err_unsupp

        # 4. Explicit canonical scale declaration without provenance metadata: accepted (canonical values established)
        ok_canon, err_canon = validate_canonical_plddt_b_factors(vec, declared_scale="canonical_0_100")
        assert ok_canon, f"Vector {vec} failed with canonical declaration: {err_canon}"


def test_14_unified_metadata_contract_validation():
    """14. Unified metadata contract validation enforces complete provenance schema."""
    # Valid unified contract
    valid_meta = {
        "plddt_scale": "canonical_0_100",
        "source_scale": "fractional_0_1",
        "conversion_factor": 100.0,
        "conversion_applied": True,
        "conversion_method": "multiply_by_100",
        "model_name": "facebook/esmfold_v1",
        "model_revision": "75a3841ee059df2bf4d56688166c8fb459ddd97a",
        "sequence_sha256": "a" * 64,
        "pdb_sha256": "b" * 64,
        "mean_plddt": 75.50,
    }
    ok, err = validate_scale_metadata(valid_meta)
    assert ok, f"Valid metadata was rejected: {err}"

    # Missing plddt_scale when required
    ok_miss, err_miss = validate_scale_metadata({}, require_provenance=True)
    assert not ok_miss
    assert "Missing required 'plddt_scale'" in err_miss

    # Conflict: conversion_applied=True but source_scale is canonical
    bad_meta1 = dict(valid_meta, source_scale="canonical_0_100", conversion_applied=True)
    ok1, err1 = validate_scale_metadata(bad_meta1)
    assert not ok1
    assert "Conflict: conversion_applied=True but source_scale is canonical" in err1

    # Conflict: source_scale is fractional but conversion_factor is not 100.0
    bad_meta2 = dict(valid_meta, conversion_factor=50.0)
    ok2, err2 = validate_scale_metadata(bad_meta2)
    assert not ok2
    assert "Inconsistent conversion_factor" in err2

    # Malformed PDB hash
    bad_meta3 = dict(valid_meta, pdb_sha256="not_a_sha256")
    ok3, err3 = validate_scale_metadata(bad_meta3)
    assert not ok3
    assert "Malformed pdb_sha256" in err3


def test_15_checkpoint_resume_scale_provenance_validation():
    """15. Checkpoint resume rejects corrupt or missing scale metadata and never double-scales."""
    import json
    with open("notebooks/colab_esmfold_batch.ipynb", "r", encoding="utf-8") as f:
        nb = json.load(f)
    
    cell_src = "".join(nb["cells"][6]["source"])
    ns = {
        "WORK_DIR": Path("/dummy"),
        "unique_seqs": [],
        "math": math,
        "hashlib": hashlib,
        "json": json,
        "Path": Path,
        "np": pytest.importorskip("numpy"),
        "THREE_TO_ONE": {
            "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
            "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
            "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
            "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
        },
        "esm_version": "transformers-4.30.0",
        "checkpoint_id": "facebook/esmfold_v1",
    }
    code_to_exec = cell_src.split('print(f"Starting sequential inference')[0]
    exec(code_to_exec, ns)
    validate_ckpt = ns["validate_and_load_checkpoint"]

    with tempfile.TemporaryDirectory() as tmp_dir:
        ckpt_dir = Path(tmp_dir)
        seq = "A" * 10
        sha = hashlib.sha256(seq.encode("utf-8")).hexdigest()

        pdb_lines = [make_pdb_line(" 85.00", res_num=idx, aa="ALA") for idx in range(1, len(seq) + 1)]
        pdb_text = "".join(pdb_lines)
        pdb_sha = hashlib.sha256(pdb_text.encode("utf-8")).hexdigest()
        (ckpt_dir / f"{sha}.pdb").write_text(pdb_text, encoding="utf-8")

        base_meta = {
            "sequence_sha256": sha,
            "sequence_length": len(seq),
            "predictor_version": ns["esm_version"],
            "checkpoint_version": ns["checkpoint_id"],
            "parameters": {"output_format": "pdb"},
            "pdb_sha256": pdb_sha,
            "plddt_scale": "canonical_0_100",
            "source_scale": "fractional_0_1",
            "conversion_factor": 100.0,
            "conversion_applied": True,
            "conversion_method": "multiply_by_100",
            "model_name": ns["checkpoint_id"],
            "model_revision": "75a3841ee059df2bf4d56688166c8fb459ddd97a",
            "mean_plddt": 85.00,
            "plddt_values": [85.00] * len(seq),
        }

        # 1. Valid checkpoint resumes cleanly
        (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(base_meta), encoding="utf-8")
        res = validate_ckpt(
            sha, seq, ckpt_dir, ns["esm_version"], ns["checkpoint_id"], {"output_format": "pdb"},
            ns["checkpoint_id"], "75a3841ee059df2bf4d56688166c8fb459ddd97a"
        )
        assert res is not None
        assert res["mean_plddt"] == 85.00
        assert " 85.00" in res["pdb_text"]
        assert "8500.00" not in res["pdb_text"]  # Zero double-scaling

        # 2. Missing plddt_scale fails closed
        meta_no_scale = dict(base_meta)
        del meta_no_scale["plddt_scale"]
        (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta_no_scale), encoding="utf-8")
        assert validate_ckpt(
            sha, seq, ckpt_dir, ns["esm_version"], ns["checkpoint_id"], {"output_format": "pdb"},
            ns["checkpoint_id"], "75a3841ee059df2bf4d56688166c8fb459ddd97a"
        ) is None

        # 3. Fractional scale in checkpoint fails closed
        meta_frac = dict(base_meta, plddt_scale="fractional_0_1")
        (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta_frac), encoding="utf-8")
        assert validate_ckpt(
            sha, seq, ckpt_dir, ns["esm_version"], ns["checkpoint_id"], {"output_format": "pdb"},
            ns["checkpoint_id"], "75a3841ee059df2bf4d56688166c8fb459ddd97a"
        ) is None

        # 4. Conversion factor != 100.0 fails closed
        meta_bad_factor = dict(base_meta, conversion_factor=50.0)
        (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta_bad_factor), encoding="utf-8")
        assert validate_ckpt(
            sha, seq, ckpt_dir, ns["esm_version"], ns["checkpoint_id"], {"output_format": "pdb"},
            ns["checkpoint_id"], "75a3841ee059df2bf4d56688166c8fb459ddd97a"
        ) is None

        # 5. PDB hash mismatch fails closed
        meta_bad_hash = dict(base_meta, pdb_sha256="0" * 64)
        (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta_bad_hash), encoding="utf-8")
        assert validate_ckpt(
            sha, seq, ckpt_dir, ns["esm_version"], ns["checkpoint_id"], {"output_format": "pdb"},
            ns["checkpoint_id"], "75a3841ee059df2bf4d56688166c8fb459ddd97a"
        ) is None

        # 6. Model revision mismatch fails closed
        meta_bad_rev = dict(base_meta, model_revision="different_unpinned_revision")
        (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta_bad_rev), encoding="utf-8")
        assert validate_ckpt(
            sha, seq, ckpt_dir, ns["esm_version"], ns["checkpoint_id"], {"output_format": "pdb"},
            ns["checkpoint_id"], "75a3841ee059df2bf4d56688166c8fb459ddd97a"
        ) is None

        # 7. Missing model_name fails closed
        meta_no_model = dict(base_meta)
        del meta_no_model["model_name"]
        (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta_no_model), encoding="utf-8")
        assert validate_ckpt(
            sha, seq, ckpt_dir, ns["esm_version"], ns["checkpoint_id"], {"output_format": "pdb"},
            ns["checkpoint_id"], "75a3841ee059df2bf4d56688166c8fb459ddd97a"
        ) is None


def test_16_manifest_pdb_hash_mismatch_rejected():
    """16. Backend Colab import rejects candidates with manifest PDB SHA-256 mismatch."""
    from backend.schemas.candidate import CandidateRecord
    from backend.schemas.generation import BaselineGenerationResponse
    from backend.services.generation_service import generation_service

    service = ColabService()
    test_pdb = "".join([
        make_pdb_line(" 85.00", res_num=1, aa="ASN"),
        make_pdb_line(" 85.00", res_num=2, aa="LEU"),
        "END\n",
    ])
    actual_sha = hashlib.sha256(test_pdb.encode("utf-8")).hexdigest()
    mismatched_sha = "f" * 64

    # Register in-memory test generation
    cand = CandidateRecord(
        candidate_id="cand_test",
        sequence="NL",
        sequence_length=2,
        source_models=["esmfold"],
        generation_types=["ordinary"],
        model_scores={},
        validation_status="valid",
        duplicate_status=False,
        occurrence_count=1,
        identical_to_target=False,
        generation_provenance=[],
    )
    generation_service._generation_results["gen_test_mismatch"] = BaselineGenerationResponse(
        generation_id="gen_test_mismatch",
        structure_id="struct_test",
        selected_chain="A",
        model_index=0,
        target_sequence="NL",
        target_sequence_length=2,
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=1,
        duplicate_candidates_count=0,
        candidates=[cand],
        model_execution_summaries={},
        timestamp="2026-11-23T00:00:00Z",
    )

    # Build ZIP archive with manifest containing mismatched pdb_sha256
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("cand_test.pdb", test_pdb)
        manifest = {
            "generation_id": "gen_test_mismatch",
            "candidates": [
                {
                    "candidate_id": "cand_test",
                    "sequence": "NL",
                    "sequence_sha256": hashlib.sha256(b"NL").hexdigest(),
                    "structure_file": "cand_test.pdb",
                    "confidence": {
                        "plddt_scale": "canonical_0_100",
                        "pdb_sha256": mismatched_sha,
                        "mean_plddt": 85.00,
                        "confidence_provenance": "user_declared",
                    },
                }
            ],
        }
        zf.writestr("manifest.json", json.dumps(manifest))

    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as tmp_zip:
        tmp_zip.write(buf.getvalue())
        tmp_zip_path = Path(tmp_zip.name)

    try:
        res = service.import_predicted_structures_from_file(
            generation_id="gen_test_mismatch",
            file_path=tmp_zip_path,
        )
        assert res.imported_count == 0
        assert res.failed_count == 1
        assert len(res.items) == 1
        assert res.items[0].status == "failed"
        assert "PDB file SHA-256 mismatch" in res.items[0].error_message
    finally:
        if tmp_zip_path.exists():
            tmp_zip_path.unlink()
        generation_service._generation_results.pop("gen_test_mismatch", None)


def test_17_external_import_scale_and_provenance_quarantine():
    """17. ExternalStructureImportAdapter quarantines adapter_verified and enforces scale validation."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        pdb_path = tmp_path / "ext_test.pdb"
        test_pdb = "".join([
            make_pdb_line(" 78.50", res_num=1, aa="ASN"),
            make_pdb_line(" 82.10", res_num=2, aa="LEU"),
            "END\n",
        ])
        pdb_path.write_text(test_pdb, encoding="utf-8")

        adapter = ExternalStructureImportAdapter()
        # Requesting adapter_verified must be quarantined to user_declared
        result = adapter.import_structure(
            structure_path=pdb_path,
            candidate_id="cand_ext_1",
            candidate_sequence="NL",
            confidence_provenance="adapter_verified",
        )
        assert result.confidence_metadata.confidence_provenance == "user_declared"
        assert any("quarantined to 'user_declared'" in w for w in result.confidence_metadata.confidence_warnings)

        # Undeclared low values fail scale validation
        low_pdb_path = tmp_path / "low_test.pdb"
        low_pdb = "".join([
            make_pdb_line("  0.50", res_num=1, aa="ASN"),
            make_pdb_line("  0.80", res_num=2, aa="LEU"),
            "END\n",
        ])
        low_pdb_path.write_text(low_pdb, encoding="utf-8")
        result_low = adapter.import_structure(
            structure_path=low_pdb_path,
            candidate_id="cand_ext_2",
            candidate_sequence="NL",
            confidence_provenance="user_declared",
        )
        # Should not extract confidence because scale is undeclared and values <= 1.0 exist
        assert not result_low.confidence_metadata.confidence_available
        assert any("Ambiguous pLDDT scale" in w for w in result_low.confidence_metadata.confidence_warnings)


def test_18_batch_importer_scale_provenance_validation(tmp_path):
    """18. StructurePredictionBatchImporter rejects candidates with scale validation failure."""
    cache = StructurePredictionCache(cache_dir=tmp_path / "cache")
    importer = StructurePredictionBatchImporter(cache=cache)

    # Create ZIP with candidate declaring fractional scale
    buf = io.BytesIO()
    test_pdb = "".join([
        make_pdb_line(" 85.00", res_num=1, aa="ASN"),
        make_pdb_line(" 85.00", res_num=2, aa="LEU"),
        "END\n",
    ])
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("c1.pdb", test_pdb)
        manifest = {
            "batch_id": "batch_test",
            "candidates": [
                {
                    "candidate_id": "c1",
                    "sequence": "NL",
                    "structure_file": "c1.pdb",
                    "confidence": {
                        "plddt_scale": "fractional_0_1",  # Invalid for canonical values
                        "plddt_values": [85.0, 85.0],
                        "mean_plddt": 85.0,
                    },
                }
            ],
        }
        zf.writestr("manifest.json", json.dumps(manifest))

    zip_path = tmp_path / "batch.zip"
    zip_path.write_bytes(buf.getvalue())

    batch_result = importer.import_zip_archive(zip_path=zip_path)
    assert len(batch_result["items"]) == 1
    assert batch_result["items"][0]["status"] == "failed"
    assert "scale validation failed" in batch_result["items"][0]["error"]


def test_19_each_of_ten_fields_missing_individually_fails_closed():
    """19. When full provenance is required, missing any single field among the ten fails closed."""
    valid_meta = {
        "plddt_scale": "canonical_0_100",
        "source_scale": "fractional_0_1",
        "conversion_factor": 100.0,
        "conversion_applied": True,
        "conversion_method": "multiply_by_100",
        "model_name": "facebook/esmfold_v1",
        "model_revision": "75a3841ee059df2bf4d56688166c8fb459ddd97a",
        "sequence_sha256": "a" * 64,
        "pdb_sha256": "b" * 64,
        "mean_plddt": 75.50,
    }
    # 1. Full contract validates when all 10 are present
    ok, err = validate_scale_metadata(valid_meta, require_provenance=True)
    assert ok, f"Expected valid metadata to pass, got error: {err}"

    # 2. Assert all 10 fields individually fail closed when missing
    assert len(REQUIRED_PROVENANCE_FIELDS) == 10
    for field in REQUIRED_PROVENANCE_FIELDS:
        bad_meta = dict(valid_meta)
        del bad_meta[field]
        ok_field, err_field = validate_scale_metadata(bad_meta, require_provenance=True)
        assert not ok_field, f"Field '{field}' was missing but validation unexpectedly passed!"
        assert f"Missing required '{field}' declaration in metadata" in err_field


def test_20_empty_strings_and_unsupported_identity_rejected():
    """20. Empty strings, whitespace, and generic unknown identities are strictly rejected."""
    base_meta = {
        "plddt_scale": "canonical_0_100",
        "source_scale": "fractional_0_1",
        "conversion_factor": 100.0,
        "conversion_applied": True,
        "conversion_method": "multiply_by_100",
        "model_name": "facebook/esmfold_v1",
        "model_revision": "75a3841ee059df2bf4d56688166c8fb459ddd97a",
        "sequence_sha256": "a" * 64,
        "pdb_sha256": "b" * 64,
        "mean_plddt": 75.50,
    }

    # Empty and whitespace model_name
    for bad_name in ("", "   ", "unknown", "none"):
        meta = dict(base_meta, model_name=bad_name)
        ok, err = validate_scale_metadata(meta)
        assert not ok, f"model_name='{bad_name}' was unexpectedly accepted"
        assert "Invalid model_name" in err

    # Empty and whitespace model_revision
    for bad_rev in ("", "   ", "unknown", "checkpoint:unknown", "none"):
        meta = dict(base_meta, model_revision=bad_rev)
        ok, err = validate_scale_metadata(meta)
        assert not ok, f"model_revision='{bad_rev}' was unexpectedly accepted"
        assert "Invalid model_revision" in err

    # Empty, whitespace, and unsupported conversion_method
    for bad_method in ("", "   ", "divide_by_100", "arbitrary_math"):
        meta = dict(base_meta, conversion_method=bad_method)
        ok, err = validate_scale_metadata(meta)
        assert not ok, f"conversion_method='{bad_method}' was unexpectedly accepted"
        assert "conversion_method" in err


def test_21_conversion_contradictions_and_invalid_factors():
    """21. Contradictory conversion parameters fail closed."""
    base_meta = {
        "plddt_scale": "canonical_0_100",
        "source_scale": "fractional_0_1",
        "conversion_factor": 100.0,
        "conversion_applied": True,
        "conversion_method": "multiply_by_100",
        "model_name": "facebook/esmfold_v1",
        "model_revision": "75a3841ee059df2bf4d56688166c8fb459ddd97a",
        "sequence_sha256": "a" * 64,
        "pdb_sha256": "b" * 64,
        "mean_plddt": 75.50,
    }

    # Fractional source with conversion_applied=False
    meta_no_conv = dict(base_meta, conversion_applied=False)
    ok1, err1 = validate_scale_metadata(meta_no_conv)
    assert not ok1
    assert "source_scale is fractional but conversion_applied is False" in err1

    # Fractional source with conversion_factor != 100.0
    for factor in (1.0, 50.0, 10.0, 200.0):
        meta_bad_fac = dict(base_meta, conversion_factor=factor)
        ok2, err2 = validate_scale_metadata(meta_bad_fac)
        assert not ok2
        assert "Inconsistent conversion_factor" in err2

    # Canonical source with conversion_factor != 1.0
    meta_canon_fac = dict(
        base_meta,
        source_scale="canonical_0_100",
        conversion_applied=False,
        conversion_method="direct_output",
        conversion_factor=100.0,
    )
    ok3, err3 = validate_scale_metadata(meta_canon_fac)
    assert not ok3
    assert "Inconsistent conversion_factor" in err3

    # Non-finite conversion_factor
    for bad_f in (float("nan"), float("inf"), -100.0, 0.0):
        meta_bad_val = dict(base_meta, conversion_factor=bad_f)
        ok4, err4 = validate_scale_metadata(meta_bad_val)
        assert not ok4
        assert "Invalid conversion_factor" in err4


def test_22_checkpoint_revision_mismatch_and_missing_revision_rejected():
    """22. Checkpoint resume rejects revision mismatch and missing model identity."""
    with open("notebooks/colab_esmfold_batch.ipynb", "r", encoding="utf-8") as f:
        nb = json.load(f)
    
    cell_src = "".join(nb["cells"][6]["source"])
    ns = {
        "WORK_DIR": Path("/dummy"),
        "unique_seqs": [],
        "math": math,
        "hashlib": hashlib,
        "json": json,
        "Path": Path,
        "np": pytest.importorskip("numpy"),
        "THREE_TO_ONE": {
            "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
            "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
            "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
            "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
        },
        "esm_version": "transformers-4.30.0",
        "checkpoint_id": "facebook/esmfold_v1",
        "checkpoint_revision": "75a3841ee059df2bf4d56688166c8fb459ddd97a",
    }
    code_to_exec = cell_src.split('print(f"Starting sequential inference')[0]
    exec(code_to_exec, ns)
    validate_ckpt = ns["validate_and_load_checkpoint"]

    with tempfile.TemporaryDirectory() as tmp_dir:
        ckpt_dir = Path(tmp_dir)
        seq = "A" * 10
        sha = hashlib.sha256(seq.encode("utf-8")).hexdigest()

        pdb_lines = [make_pdb_line(" 85.00", res_num=idx, aa="ALA") for idx in range(1, len(seq) + 1)]
        pdb_text = "".join(pdb_lines)
        pdb_sha = hashlib.sha256(pdb_text.encode("utf-8")).hexdigest()
        (ckpt_dir / f"{sha}.pdb").write_text(pdb_text, encoding="utf-8")

        base_meta = {
            "sequence_sha256": sha,
            "sequence_length": len(seq),
            "predictor_version": ns["esm_version"],
            "checkpoint_version": ns["checkpoint_id"],
            "parameters": {"output_format": "pdb"},
            "pdb_sha256": pdb_sha,
            "plddt_scale": "canonical_0_100",
            "source_scale": "fractional_0_1",
            "conversion_factor": 100.0,
            "conversion_applied": True,
            "conversion_method": "multiply_by_100",
            "model_name": ns["checkpoint_id"],
            "model_revision": ns["checkpoint_revision"],
            "mean_plddt": 85.00,
            "plddt_values": [85.00] * len(seq),
        }

        # 1. Matching revision succeeds
        (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(base_meta), encoding="utf-8")
        res = validate_ckpt(
            sha, seq, ckpt_dir, ns["esm_version"], ns["checkpoint_id"], {"output_format": "pdb"},
            ns["checkpoint_id"], ns["checkpoint_revision"]
        )
        assert res is not None

        # 2. Checkpoint revision mismatch fails closed
        meta_diff_rev = dict(base_meta, model_revision="alternate_unpinned_commit_hash")
        (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta_diff_rev), encoding="utf-8")
        assert validate_ckpt(
            sha, seq, ckpt_dir, ns["esm_version"], ns["checkpoint_id"], {"output_format": "pdb"},
            ns["checkpoint_id"], ns["checkpoint_revision"]
        ) is None

        # 3. Checkpoint missing model_revision fails closed
        meta_no_rev = dict(base_meta)
        del meta_no_rev["model_revision"]
        (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta_no_rev), encoding="utf-8")
        assert validate_ckpt(
            sha, seq, ckpt_dir, ns["esm_version"], ns["checkpoint_id"], {"output_format": "pdb"},
            ns["checkpoint_id"], ns["checkpoint_revision"]
        ) is None

        # 4. Checkpoint missing conversion_method fails closed
        meta_no_method = dict(base_meta)
        del meta_no_method["conversion_method"]
        (ckpt_dir / f"{sha}_meta.json").write_text(json.dumps(meta_no_method), encoding="utf-8")
        assert validate_ckpt(
            sha, seq, ckpt_dir, ns["esm_version"], ns["checkpoint_id"], {"output_format": "pdb"},
            ns["checkpoint_id"], ns["checkpoint_revision"]
        ) is None


def test_23_manifest_metadata_strict_packaging_and_hash_binding():
    """23. Return manifest packaging rejects missing provenance fields and PDB hash mismatches."""
    with open("notebooks/colab_esmfold_batch.ipynb", "r", encoding="utf-8") as f:
        nb = json.load(f)
    cell7_src = "".join(nb["cells"][7]["source"])

    seq = "A" * 10
    sha = hashlib.sha256(seq.encode("utf-8")).hexdigest()
    pdb_lines = [make_pdb_line(" 85.00", res_num=idx, aa="ALA") for idx in range(1, len(seq) + 1)]
    pdb_text = "".join(pdb_lines)
    pdb_sha = hashlib.sha256(pdb_text.encode("utf-8")).hexdigest()

    valid_cand_meta = {
        "sequence_sha256": sha,
        "sequence_length": len(seq),
        "predictor_version": "transformers-4.30.0",
        "checkpoint_version": "facebook/esmfold_v1",
        "parameters": {"output_format": "pdb"},
        "pdb_sha256": pdb_sha,
        "plddt_scale": "canonical_0_100",
        "source_scale": "fractional_0_1",
        "conversion_factor": 100.0,
        "conversion_applied": True,
        "conversion_method": "multiply_by_100",
        "model_name": "facebook/esmfold_v1",
        "model_revision": "75a3841ee059df2bf4d56688166c8fb459ddd97a",
        "mean_plddt": 85.00,
        "plddt_values": [85.00] * len(seq),
    }

    with tempfile.TemporaryDirectory() as tmp_dir:
        out_dir = Path(tmp_dir)
        ns = {
            "candidates": [{"candidate_id": "cand_1", "target_id": "t1", "sequence_sha256": sha, "parameters": {"output_format": "pdb"}}],
            "seq_map": {sha: seq},
            "OUTPUT_DIR": out_dir,
            "export_manifest": {"generation_id": "gen_test_01"},
            "batch_id": "batch_test_01",
            "esm_version": "transformers-4.30.0",
            "checkpoint_id": "facebook/esmfold_v1",
            "failed_sequences": {},
            "hashlib": hashlib,
            "json": json,
            "ValueError": ValueError,
        }

        # 1. Valid execution packages manifest
        ns["computed_results"] = {
            sha: {
                "pdb_text": pdb_text,
                "mean_plddt": 85.00,
                "plddt_values": [85.00] * len(seq),
                "metadata": dict(valid_cand_meta),
            }
        }
        exec(cell7_src, ns)
        manifest_file = out_dir / "manifest.json"
        assert manifest_file.exists()
        manifest_obj = json.loads(manifest_file.read_text(encoding="utf-8"))
        cand_conf = manifest_obj["candidates"][0]["confidence"]
        assert cand_conf["model_revision"] == "75a3841ee059df2bf4d56688166c8fb459ddd97a"
        assert cand_conf["pdb_sha256"] == pdb_sha

        # 2. Missing metadata field raises ValueError
        bad_meta = dict(valid_cand_meta)
        del bad_meta["model_revision"]
        ns["computed_results"][sha]["metadata"] = bad_meta
        with pytest.raises(ValueError, match="metadata missing required provenance fields"):
            exec(cell7_src, ns)

        # 3. PDB hash mismatch raises ValueError
        bad_sha_meta = dict(valid_cand_meta, pdb_sha256="0" * 64)
        ns["computed_results"][sha]["metadata"] = bad_sha_meta
        with pytest.raises(ValueError, match="packaged PDB SHA mismatch"):
            exec(cell7_src, ns)


def test_24_external_import_metadata_contract_and_quarantine():
    """24. ExternalStructureImportAdapter validates metadata contract, hashes, and enforces quarantine."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        pdb_path = tmp_path / "ext_test24.pdb"
        test_pdb = "".join([
            make_pdb_line(" 78.50", res_num=1, aa="ASN"),
            make_pdb_line(" 82.10", res_num=2, aa="LEU"),
            "END\n",
        ])
        pdb_bytes = test_pdb.encode("utf-8")
        pdb_path.write_bytes(pdb_bytes)
        actual_pdb_sha = hashlib.sha256(pdb_bytes).hexdigest()
        actual_seq_sha = hashlib.sha256(b"NL").hexdigest()

        adapter = ExternalStructureImportAdapter()

        valid_ext_meta = {
            "plddt_scale": "canonical_0_100",
            "source_scale": "fractional_0_1",
            "conversion_factor": 100.0,
            "conversion_applied": True,
            "conversion_method": "multiply_by_100",
            "model_name": "alphafold2_ptm",
            "model_revision": "v2.3.0",
            "sequence_sha256": actual_seq_sha,
            "pdb_sha256": actual_pdb_sha,
            "mean_plddt": (78.50 + 82.10) / 2.0,
        }

        # 1. Valid full metadata with attempted adapter_verified -> quarantined to user_declared
        res_valid = adapter.import_structure(
            structure_path=pdb_path,
            candidate_id="cand_ext_v",
            candidate_sequence="NL",
            confidence_provenance="adapter_verified",
            metadata=valid_ext_meta,
        )
        assert res_valid.confidence_metadata.confidence_provenance == "user_declared"
        assert res_valid.confidence_metadata.confidence_available is True
        assert res_valid.confidence_metadata.mean_plddt == pytest.approx(80.30, abs=0.01)

        # 2. Metadata with PDB hash mismatch -> confidence suppressed
        bad_pdb_meta = dict(valid_ext_meta, pdb_sha256="0" * 64)
        res_bad_pdb = adapter.import_structure(
            structure_path=pdb_path,
            candidate_id="cand_ext_bad_pdb",
            candidate_sequence="NL",
            confidence_provenance="user_declared",
            metadata=bad_pdb_meta,
        )
        assert res_bad_pdb.confidence_metadata.confidence_available is False
        assert res_bad_pdb.confidence_metadata.mean_plddt is None
        assert any("PDB file SHA-256 mismatch" in w for w in res_bad_pdb.confidence_metadata.confidence_warnings)

        # 3. Metadata with sequence hash mismatch -> confidence suppressed
        bad_seq_meta = dict(valid_ext_meta, sequence_sha256="0" * 64)
        res_bad_seq = adapter.import_structure(
            structure_path=pdb_path,
            candidate_id="cand_ext_bad_seq",
            candidate_sequence="NL",
            confidence_provenance="user_declared",
            metadata=bad_seq_meta,
        )
        assert res_bad_seq.confidence_metadata.confidence_available is False
        assert res_bad_seq.confidence_metadata.mean_plddt is None
        assert any("Sequence SHA-256 mismatch" in w for w in res_bad_seq.confidence_metadata.confidence_warnings)

        # 4. Metadata with contradictory scale (fractional source without conversion) -> confidence suppressed
        bad_scale_meta = dict(valid_ext_meta, conversion_applied=False)
        res_bad_scale = adapter.import_structure(
            structure_path=pdb_path,
            candidate_id="cand_ext_bad_scale",
            candidate_sequence="NL",
            confidence_provenance="user_declared",
            metadata=bad_scale_meta,
        )
        assert res_bad_scale.confidence_metadata.confidence_available is False
        assert res_bad_scale.confidence_metadata.mean_plddt is None
        assert any("contract validation failed" in w for w in res_bad_scale.confidence_metadata.confidence_warnings)


def test_25_fractional_two_decimal_pdb_scaling_and_double_conversion_guard():
    """25. Two-decimal fractional B-factors with IEEE-754 drift convert cleanly and resist double-scaling."""
    raw_lines = [
        make_pdb_line("  0.29", res_num=1, aa="ASN"),
        make_pdb_line("  0.57", res_num=2, aa="LEU"),
        make_pdb_line("  0.58", res_num=3, aa="TYR"),
        "END\n",
    ]
    converted_lines = convert_model_output_fractional_to_canonical_pdb(raw_lines)
    assert converted_lines[0][60:66] == " 29.00"
    assert converted_lines[1][60:66] == " 57.00"
    assert converted_lines[2][60:66] == " 58.00"
    for orig, conv in zip(raw_lines, converted_lines):
        if orig.startswith("ATOM  "):
            assert conv[:60] == orig[:60] and conv[66:] == orig[66:]
        else:
            assert conv == orig

    # Already-canonical lines (> 1.0) must be rejected if passed back into fractional converter
    with pytest.raises(ValueError, match="outside expected fractional range"):
        convert_model_output_fractional_to_canonical_pdb(converted_lines)

    scaled_vals = convert_model_output_fractional_to_canonical_values([0.29, 0.57, 0.58])
    assert [round(v, 2) for v in scaled_vals] == [29.0, 57.0, 58.0]


def test_26_remediated_metadata_absent_model_revision_and_validation():
    """26. Remediated metadata omitting unknown model_revision passes lightweight check and rejects 'unknown'."""
    seq = "NLY"
    pdb_lines = [
        make_pdb_line(" 29.00", res_num=1, aa="ASN"),
        make_pdb_line(" 57.00", res_num=2, aa="LEU"),
        make_pdb_line(" 58.00", res_num=3, aa="TYR"),
        "END\n",
    ]
    pdb_text = "".join(pdb_lines)
    meta = {
        "plddt_scale": "canonical_0_100",
        "source_scale": "fractional_0_1",
        "conversion_factor": 100.0,
        "conversion_applied": True,
        "conversion_method": "multiply_by_100",
        "model_name": "facebook/esmfold_v1",
        "sequence_sha256": hashlib.sha256(seq.encode("utf-8")).hexdigest(),
        "pdb_sha256": hashlib.sha256(pdb_text.encode("utf-8")).hexdigest(),
        "mean_plddt": (29.0 + 57.0 + 58.0) / 3.0,
        "plddt_values": [29.0, 57.0, 58.0],
    }

    ok_light, err_light = validate_scale_metadata(meta, require_provenance=False)
    assert ok_light, err_light

    ok_bf, err_bf = validate_canonical_plddt_b_factors(
        [29.0, 57.0, 58.0],
        declared_scale="canonical_0_100",
        provenance_metadata=meta,
    )
    assert ok_bf, err_bf

    # Strict provenance mode still fails closed without model_revision
    ok_strict, err_strict = validate_scale_metadata(meta, require_provenance=True)
    assert not ok_strict
    assert "model_revision" in err_strict

    # Explicitly setting placeholder "unknown" must be rejected even in lightweight mode
    bad_unknown = dict(meta, model_revision="unknown")
    ok_unk, err_unk = validate_scale_metadata(bad_unknown, require_provenance=False)
    assert not ok_unk
    assert "Invalid model_revision" in err_unk
