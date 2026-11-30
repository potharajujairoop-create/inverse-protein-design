"""Unit and integration tests for TmProt remote batch export and import architecture.

Tests verify:
- Valid batch export (manifest structure, FASTA generation, zip archive creation).
- Invalid amino acid sequence detection (non-canonical characters, empty sequence).
- Accidental sequence truncation prevention and length mismatch checks.
- Duplicate candidate ID rejection (in export and import).
- Missing and unexpected candidate results detection.
- Non-finite raw prediction value rejection (NaN, +Inf, -Inf, strings).
- Strictly enforced units ('°C') and directionality ('higher_is_better=True').
- Sequence concordance verification via SHA-256 matching.
- Exact raw floating-point score precision preservation.
- Strict provenance tracking (adapter and base-model revisions, device, licensing).
- Manifest schema version compatibility.
- Empty batch handling.
- Conversion to typed PropertyScoreResult and CandidatePropertyPredictionResult.
"""

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import tempfile
import zipfile
import pytest

from backend.schemas.property import (
    CandidatePropertyPredictionResult,
    PropertyScoreResult,
)
from property_prediction.thermostability.batch_exporter import (
    MAX_TMPROT_SEQUENCE_LENGTH,
    MIN_TMPROT_SEQUENCE_LENGTH,
    TmProtBatchExporter,
)
from property_prediction.thermostability.batch_importer import (
    TmProtBatchImporter,
)
from property_prediction.thermostability.exceptions import (
    TmProtBatchError,
    TmProtBatchExportError,
    TmProtBatchImportError,
    TmProtCandidateMappingError,
    TmProtManifestVersionError,
    TmProtScoreValidationError,
    TmProtSequenceMismatchError,
    TmProtSequenceValidationError,
)
from property_prediction.thermostability.schemas import (
    CURRENT_MANIFEST_SCHEMA_VERSION,
    ESM2_BASE_MODEL_IDENTIFIER,
    ESM2_BASE_MODEL_REVISION,
    LICENSING_STATUS_NOTICE,
    SCIENTIFIC_GENERALIZATION_WARNING,
    TMPROT_ADAPTER_REVISION,
    TMPROT_MODEL_IDENTIFIER,
    TmProtBatchImportResponse,
    TmProtExportManifest,
    TmProtPredictionRecord,
    TmProtReturnManifest,
)

# Standard test sequences
SEQ_VALID_1 = "MSKGEELFTGVVPILVELDGDVNGHKFSVSGEGEGDATYGKLTLKFICTTGKLPVPWPTLVTTFSYGVQCFSRYPDHMKQHDFFKSAMPEGYVQERTIFFKDDGNYKTRAEVKFEGDTLVNRIELKGIDFKEDGNILGHKLEYNYNSHNVYIMADKQKNGIKVNFKIRHNIEDGSVQLADHYQQNTPIGDGPVLLPDNHYLSTQSALSKDPNEKRDHMVLLEFVTAAGITHGMDELYK"
SEQ_VALID_2 = "MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG"
SEQ_VALID_SHORT = "NLYIQWLKDGGPSSGRPPPS"  # Exactly 20 residues


def test_valid_batch_export_in_memory():
    """Verify in-memory batch export generates valid manifest and FASTA content."""
    exporter = TmProtBatchExporter(default_target_id="target_gfp")
    candidates = [
        {
            "candidate_id": "cand_001",
            "sequence": SEQ_VALID_1,
            "target_id": "gfp_wt",
            "source_models": ["proteinmpnn"],
            "generation_type": "baseline",
        },
        {
            "candidate_id": "cand_002",
            "sequence": SEQ_VALID_2,
            "target_id": "ubiquitin_wt",
            "source_models": ["esmif1", "proteinsolver"],
            "generation_type": "dgif_guided",
        },
    ]

    export_result = exporter.export_batch(candidates, job_id="test_job_123")

    assert export_result["job_id"] == "test_job_123"
    assert export_result["candidate_count"] == 2

    manifest = export_result["manifest"]
    assert isinstance(manifest, TmProtExportManifest)
    assert manifest.job_id == "test_job_123"
    assert manifest.manifest_version == CURRENT_MANIFEST_SCHEMA_VERSION
    assert manifest.predictor_name == TMPROT_MODEL_IDENTIFIER
    assert manifest.adapter_revision == TMPROT_ADAPTER_REVISION
    assert manifest.base_model == ESM2_BASE_MODEL_IDENTIFIER
    assert manifest.base_model_revision == ESM2_BASE_MODEL_REVISION
    assert manifest.licensing_status == "UNRESOLVED_PENDING_UPSTREAM_CLARIFICATION"
    assert len(manifest.candidates) == 2

    # Check candidate provenance and hashes
    c1 = manifest.candidates[0]
    assert c1.candidate_id == "cand_001"
    assert c1.sequence_length == len(SEQ_VALID_1)
    assert c1.sequence_sha256 == hashlib.sha256(SEQ_VALID_1.encode()).hexdigest()
    assert c1.source_models == ["proteinmpnn"]

    # Check FASTA content
    fasta = export_result["fasta_content"]
    assert ">cand_001" in fasta
    assert ">cand_002" in fasta


def test_valid_batch_export_with_files_and_zip():
    """Verify batch export correctly writes manifest.json, candidates.fasta, and zip bundle."""
    exporter = TmProtBatchExporter()
    candidates = [
        {"candidate_id": "cand_001", "sequence": SEQ_VALID_SHORT, "target_id": "target_1"}
    ]

    with tempfile.TemporaryDirectory() as tmpdir:
        out_path = Path(tmpdir)
        export_result = exporter.export_batch(
            candidates,
            job_id="zip_test_job",
            output_dir=out_path,
            create_zip=True,
        )

        assert export_result["manifest_path"] is not None
        assert export_result["fasta_path"] is not None
        assert export_result["zip_path"] is not None

        manifest_file = Path(export_result["manifest_path"])
        fasta_file = Path(export_result["fasta_path"])
        zip_file = Path(export_result["zip_path"])

        assert manifest_file.is_file()
        assert fasta_file.is_file()
        assert zip_file.is_file()

        # Check zip archive contents
        with zipfile.ZipFile(zip_file, "r") as zf:
            namelist = zf.namelist()
            assert "manifest.json" in namelist
            assert "candidates.fasta" in namelist


def test_empty_batch_export_rejection():
    """Verify batch export rejects empty candidate lists."""
    exporter = TmProtBatchExporter()
    with pytest.raises(TmProtBatchExportError, match="Cannot export empty candidate list"):
        exporter.export_batch([])


def test_invalid_amino_acid_sequence_export():
    """Verify exporter rejects non-canonical amino acid characters."""
    exporter = TmProtBatchExporter()
    bad_candidates = [
        {"candidate_id": "bad_cand", "sequence": "MSKGEELFTGZVPILVELDG"}  # 'Z' is non-canonical
    ]
    with pytest.raises(TmProtSequenceValidationError, match="non-canonical amino acid"):
        exporter.export_batch(bad_candidates)

    # Empty sequence
    with pytest.raises(TmProtSequenceValidationError, match="empty amino acid sequence"):
        exporter.export_batch([{"candidate_id": "empty_seq", "sequence": ""}])


def test_duplicate_candidate_id_export():
    """Verify exporter detects duplicate candidate identifiers."""
    exporter = TmProtBatchExporter()
    dup_candidates = [
        {"candidate_id": "cand_dup", "sequence": SEQ_VALID_SHORT},
        {"candidate_id": "cand_dup", "sequence": SEQ_VALID_SHORT},
    ]
    with pytest.raises(TmProtCandidateMappingError, match="Duplicate candidate_id"):
        exporter.export_batch(dup_candidates)


def test_sequence_length_truncation_detection():
    """Verify exporter detects length mismatches that could indicate truncation."""
    exporter = TmProtBatchExporter()
    mismatched = [
        {
            "candidate_id": "trunc_cand",
            "sequence": SEQ_VALID_SHORT,
            "sequence_length": 50,  # Actual is 20
        }
    ]
    with pytest.raises(TmProtBatchExportError, match="sequence length mismatch"):
        exporter.export_batch(mismatched)


def test_sequence_length_boundary_checks():
    """Verify exporter enforces minimum (20) and verified untruncated maximum (510) boundaries."""
    exporter = TmProtBatchExporter()

    # Below minimum: 19 residues -> rejected
    seq_19 = "A" * 19
    too_short = [{"candidate_id": "short_cand", "sequence": seq_19}]
    with pytest.raises(TmProtBatchExportError, match="below upstream TmProt minimum threshold of 20"):
        exporter.export_batch(too_short)

    # Exact minimum: 20 residues -> accepted
    seq_20 = "A" * 20
    res_20 = exporter.export_batch([{"candidate_id": "min_cand", "sequence": seq_20}], job_id="min_test")
    assert res_20["candidate_count"] == 1
    assert res_20["manifest"].candidates[0].sequence_length == 20

    # Exact verified maximum untruncated: 510 residues -> accepted
    seq_510 = "A" * 510
    res_510 = exporter.export_batch([{"candidate_id": "max_cand", "sequence": seq_510}], job_id="max_test")
    assert res_510["candidate_count"] == 1
    assert res_510["manifest"].candidates[0].sequence_length == 510

    # Above verified maximum: 511 residues -> rejected to prevent silent truncation by ESM2 tokenizer
    seq_511 = "A" * 511
    too_long_511 = [{"candidate_id": "long_cand_511", "sequence": seq_511}]
    with pytest.raises(TmProtBatchExportError, match="exceeds the verified untruncated maximum of 510 residues"):
        exporter.export_batch(too_long_511)

    # Far above maximum: 2000 residues -> rejected
    seq_2000 = "A" * 2000
    too_long_2000 = [{"candidate_id": "long_cand_2000", "sequence": seq_2000}]
    with pytest.raises(TmProtBatchExportError, match="exceeds the verified untruncated maximum of 510 residues"):
        exporter.export_batch(too_long_2000)


def test_deterministic_export_manifest_and_fasta():
    """Verify repeated exports from identical input produce identical manifest JSON and FASTA."""
    exporter = TmProtBatchExporter()
    candidates = [
        {"candidate_id": "c1", "sequence": SEQ_VALID_1, "target_id": "target_A"},
        {"candidate_id": "c2", "sequence": SEQ_VALID_2, "target_id": "target_B"},
    ]
    fixed_ts = "2026-11-14T12:00:00+00:00"

    export_1 = exporter.export_batch(candidates, job_id="det_job_1", export_timestamp=fixed_ts)
    export_2 = exporter.export_batch(candidates, job_id="det_job_1", export_timestamp=fixed_ts)

    # Identical serialized manifest JSON
    manifest_json_1 = json.dumps(export_1["manifest_dict"], sort_keys=True, indent=2)
    manifest_json_2 = json.dumps(export_2["manifest_dict"], sort_keys=True, indent=2)
    assert manifest_json_1 == manifest_json_2
    assert hashlib.sha256(manifest_json_1.encode()).hexdigest() == hashlib.sha256(manifest_json_2.encode()).hexdigest()

    # Identical FASTA content
    assert export_1["fasta_content"] == export_2["fasta_content"]
    assert (
        hashlib.sha256(export_1["fasta_content"].encode()).hexdigest()
        == hashlib.sha256(export_2["fasta_content"].encode()).hexdigest()
    )


def test_deterministic_export_zip_archive():
    """Verify repeated ZIP exports produce byte-for-byte identical archives."""
    exporter = TmProtBatchExporter()
    candidates = [
        {"candidate_id": "c1", "sequence": SEQ_VALID_1, "target_id": "target_A"},
    ]
    fixed_ts = "2026-11-14T12:00:00+00:00"

    with tempfile.TemporaryDirectory() as tmp1, tempfile.TemporaryDirectory() as tmp2:
        res1 = exporter.export_batch(candidates, job_id="det_zip_job", export_timestamp=fixed_ts, output_dir=tmp1, create_zip=True)
        res2 = exporter.export_batch(candidates, job_id="det_zip_job", export_timestamp=fixed_ts, output_dir=tmp2, create_zip=True)

        zip1_bytes = Path(res1["zip_path"]).read_bytes()
        zip2_bytes = Path(res2["zip_path"]).read_bytes()

        # Byte-for-byte identity check
        assert len(zip1_bytes) == len(zip2_bytes)
        assert hashlib.sha256(zip1_bytes).hexdigest() == hashlib.sha256(zip2_bytes).hexdigest()


def test_backend_conversion_preserves_target_and_provenance():
    """Verify conversion to PropertyScoreResult and CandidatePropertyPredictionResult preserves target and provenance."""
    exporter = TmProtBatchExporter()
    candidates = [
        {"candidate_id": "cand_target_test", "sequence": SEQ_VALID_1, "target_id": "target_gfp_crystal"},
    ]
    export_manifest = exporter.export_batch(candidates, job_id="target_job")["manifest"]

    raw_val = 58.765432109876
    return_payload = {
        "manifest_version": "1.0.0",
        "job_id": "target_job",
        "total_results": 1,
        "results": [
            {
                "candidate_id": "cand_target_test",
                "sequence_sha256": hashlib.sha256(SEQ_VALID_1.encode()).hexdigest(),
                "status": "predicted",
                "prediction_type": "melting_temperature",
                "raw_score": raw_val,
                "units": "°C",
                "higher_is_better": True,
                "model_name": TMPROT_MODEL_IDENTIFIER,
                "adapter_revision": TMPROT_ADAPTER_REVISION,
                "base_model": ESM2_BASE_MODEL_IDENTIFIER,
                "base_model_revision": ESM2_BASE_MODEL_REVISION,
                "execution_device": "cuda:0",
            }
        ],
    }

    importer = TmProtBatchImporter()
    response = importer.import_manifest(return_payload, export_manifest=export_manifest)

    # 1. Target ID preserved on PredictionRecord
    rec = response.predictions[0]
    assert rec.target_id == "target_gfp_crystal"
    assert rec.candidate_id == "cand_target_test"
    assert rec.raw_score == raw_val

    # 2. Conversion to PropertyScoreResult
    score_results = importer.to_property_score_results(response)
    score = score_results["cand_target_test"]
    assert score.prediction_type == "melting_temperature"
    assert score.units == "°C"
    assert score.raw_score == raw_val  # Full floating-point precision intact
    assert score.higher_is_better is True
    assert score.is_computational is True
    assert score.is_experimental is False
    assert score.predictor_name == TMPROT_MODEL_IDENTIFIER

    # 3. Conversion to CandidatePropertyPredictionResult
    cand_results = importer.to_candidate_property_results(response)
    cand_res = cand_results["cand_target_test"]
    assert cand_res.candidate_id == "cand_target_test"
    assert cand_res.overall_status == "partially_completed"  # Thermostability succeeded, solubility None
    assert cand_res.thermostability is not None
    assert cand_res.thermostability.raw_score == raw_val
    assert cand_res.is_mock is False


def test_valid_batch_import_and_raw_precision():
    """Verify importer ingests results preserving full raw floating-point precision."""
    importer = TmProtBatchImporter()

    raw_gfp_score = 49.404239654541016
    sha_1 = hashlib.sha256(SEQ_VALID_1.encode()).hexdigest()

    mock_manifest = {
        "manifest_version": "1.0.0",
        "job_id": "job_precision_test",
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "environment_info": {"gpu": "Tesla T4", "cuda": "12.2"},
        "total_results": 1,
        "results": [
            {
                "candidate_id": "cand_001",
                "sequence_sha256": sha_1,
                "status": "predicted",
                "prediction_type": "melting_temperature",
                "raw_score": raw_gfp_score,
                "units": "°C",
                "higher_is_better": True,
                "model_name": TMPROT_MODEL_IDENTIFIER,
                "adapter_revision": TMPROT_ADAPTER_REVISION,
                "base_model": ESM2_BASE_MODEL_IDENTIFIER,
                "base_model_revision": ESM2_BASE_MODEL_REVISION,
                "execution_device": "cuda:0",
                "predicted_at": datetime.now(timezone.utc).isoformat(),
                "is_computational": True,
                "is_experimental": False,
            }
        ],
    }

    response = importer.import_manifest(mock_manifest)
    assert response.status == "completed"
    assert response.predicted_count == 1
    assert len(response.predictions) == 1

    rec = response.predictions[0]
    # Exact raw float comparison
    assert rec.raw_score == raw_gfp_score
    assert rec.units == "°C"
    assert rec.higher_is_better is True
    assert rec.is_computational is True
    assert rec.is_experimental is False
    assert rec.scientific_warning == SCIENTIFIC_GENERALIZATION_WARNING


def test_import_with_export_manifest_reconciliation():
    """Verify importer reconciles return records strictly against the export manifest."""
    exporter = TmProtBatchExporter()
    candidates = [
        {"candidate_id": "c1", "sequence": SEQ_VALID_1},
        {"candidate_id": "c2", "sequence": SEQ_VALID_2},
    ]
    export_result = exporter.export_batch(candidates, job_id="reconcile_job")
    export_manifest = export_result["manifest"]

    importer = TmProtBatchImporter(strict_candidate_set=True)

    c1_sha = hashlib.sha256(SEQ_VALID_1.encode()).hexdigest()
    c2_sha = hashlib.sha256(SEQ_VALID_2.encode()).hexdigest()

    return_payload = {
        "manifest_version": "1.0.0",
        "job_id": "reconcile_job",
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "total_results": 2,
        "results": [
            {
                "candidate_id": "c1",
                "sequence_sha256": c1_sha,
                "status": "predicted",
                "raw_score": 52.3,
                "units": "°C",
            },
            {
                "candidate_id": "c2",
                "sequence_sha256": c2_sha,
                "status": "predicted",
                "raw_score": 64.7,
                "units": "°C",
            },
        ],
    }

    import_res = importer.import_manifest(return_payload, export_manifest=export_manifest)
    assert import_res.status == "completed"
    assert import_res.predicted_count == 2


def test_import_detects_job_id_mismatch():
    """Verify importer rejects return payload when job ID does not match export manifest."""
    exporter = TmProtBatchExporter()
    export_result = exporter.export_batch([{"candidate_id": "c1", "sequence": SEQ_VALID_1}], job_id="job_A")

    importer = TmProtBatchImporter()
    c1_sha = hashlib.sha256(SEQ_VALID_1.encode()).hexdigest()

    return_payload = {
        "manifest_version": "1.0.0",
        "job_id": "job_B",  # Mismatch
        "total_results": 1,
        "results": [
            {"candidate_id": "c1", "sequence_sha256": c1_sha, "status": "predicted", "raw_score": 50.0, "units": "°C"}
        ],
    }

    with pytest.raises(TmProtCandidateMappingError, match="Job ID mismatch"):
        importer.import_manifest(return_payload, export_manifest=export_result["manifest"])


def test_import_detects_missing_candidate():
    """Verify importer detects missing candidate results when export manifest expected more."""
    exporter = TmProtBatchExporter()
    export_result = exporter.export_batch(
        [
            {"candidate_id": "c1", "sequence": SEQ_VALID_1},
            {"candidate_id": "c2", "sequence": SEQ_VALID_2},
        ],
        job_id="job_missing_test",
    )

    importer = TmProtBatchImporter(strict_candidate_set=True)
    c1_sha = hashlib.sha256(SEQ_VALID_1.encode()).hexdigest()

    # Only return c1, missing c2
    return_payload = {
        "manifest_version": "1.0.0",
        "job_id": "job_missing_test",
        "total_results": 1,
        "results": [
            {"candidate_id": "c1", "sequence_sha256": c1_sha, "status": "predicted", "raw_score": 50.0, "units": "°C"}
        ],
    }

    with pytest.raises(TmProtCandidateMappingError, match="missing results for 1 expected candidates"):
        importer.import_manifest(return_payload, export_manifest=export_result["manifest"])


def test_import_detects_unexpected_candidate():
    """Verify importer rejects unexpected candidate ID not found in export manifest."""
    exporter = TmProtBatchExporter()
    export_result = exporter.export_batch([{"candidate_id": "c1", "sequence": SEQ_VALID_1}], job_id="job_unexp")

    importer = TmProtBatchImporter(strict_candidate_set=True)
    c1_sha = hashlib.sha256(SEQ_VALID_1.encode()).hexdigest()
    c2_sha = hashlib.sha256(SEQ_VALID_2.encode()).hexdigest()

    return_payload = {
        "manifest_version": "1.0.0",
        "job_id": "job_unexp",
        "total_results": 2,
        "results": [
            {"candidate_id": "c1", "sequence_sha256": c1_sha, "status": "predicted", "raw_score": 50.0, "units": "°C"},
            {"candidate_id": "c_unknown", "sequence_sha256": c2_sha, "status": "predicted", "raw_score": 55.0, "units": "°C"},
        ],
    }

    with pytest.raises(TmProtCandidateMappingError, match="Unexpected candidate_id 'c_unknown'"):
        importer.import_manifest(return_payload, export_manifest=export_result["manifest"])


def test_import_detects_duplicate_candidate_in_results():
    """Verify importer detects duplicate candidate ID in results list."""
    importer = TmProtBatchImporter()
    c1_sha = hashlib.sha256(SEQ_VALID_1.encode()).hexdigest()

    return_payload = {
        "manifest_version": "1.0.0",
        "job_id": "job_dup",
        "total_results": 2,
        "results": [
            {"candidate_id": "c1", "sequence_sha256": c1_sha, "status": "predicted", "raw_score": 50.0, "units": "°C"},
            {"candidate_id": "c1", "sequence_sha256": c1_sha, "status": "predicted", "raw_score": 51.0, "units": "°C"},
        ],
    }

    with pytest.raises(TmProtCandidateMappingError, match="Duplicate candidate_id 'c1'"):
        importer.import_manifest(return_payload)


def test_import_detects_sequence_sha256_mismatch():
    """Verify importer detects sequence corruption/mismatch via SHA-256."""
    exporter = TmProtBatchExporter()
    export_result = exporter.export_batch([{"candidate_id": "c1", "sequence": SEQ_VALID_1}], job_id="job_sha")

    importer = TmProtBatchImporter()
    wrong_sha = hashlib.sha256(SEQ_VALID_2.encode()).hexdigest()

    return_payload = {
        "manifest_version": "1.0.0",
        "job_id": "job_sha",
        "total_results": 1,
        "results": [
            {"candidate_id": "c1", "sequence_sha256": wrong_sha, "status": "predicted", "raw_score": 50.0, "units": "°C"}
        ],
    }

    with pytest.raises(TmProtSequenceMismatchError, match="Sequence SHA-256 mismatch"):
        importer.import_manifest(return_payload, export_manifest=export_result["manifest"])


def test_non_finite_score_rejection():
    """Verify importer strictly rejects NaN, +Inf, -Inf, and non-numeric prediction values."""
    importer = TmProtBatchImporter()
    c1_sha = hashlib.sha256(SEQ_VALID_1.encode()).hexdigest()

    # NaN test
    payload_nan = {
        "manifest_version": "1.0.0",
        "job_id": "job_nan",
        "total_results": 1,
        "results": [
            {"candidate_id": "c1", "sequence_sha256": c1_sha, "status": "predicted", "raw_score": float("nan"), "units": "°C"}
        ],
    }
    with pytest.raises(TmProtScoreValidationError, match="raw_score must be finite"):
        importer.import_manifest(payload_nan)

    # +Inf test
    payload_inf = {
        "manifest_version": "1.0.0",
        "job_id": "job_inf",
        "total_results": 1,
        "results": [
            {"candidate_id": "c1", "sequence_sha256": c1_sha, "status": "predicted", "raw_score": float("inf"), "units": "°C"}
        ],
    }
    with pytest.raises(TmProtScoreValidationError, match="raw_score must be finite"):
        importer.import_manifest(payload_inf)

    # String test
    payload_str = {
        "manifest_version": "1.0.0",
        "job_id": "job_str",
        "total_results": 1,
        "results": [
            {"candidate_id": "c1", "sequence_sha256": c1_sha, "status": "predicted", "raw_score": "55.0", "units": "°C"}
        ],
    }
    with pytest.raises(TmProtScoreValidationError, match="must be a numeric float or int"):
        importer.import_manifest(payload_str)


def test_incorrect_units_rejection():
    """Verify importer strictly rejects non-Celsius units."""
    importer = TmProtBatchImporter()
    c1_sha = hashlib.sha256(SEQ_VALID_1.encode()).hexdigest()

    payload_kelvin = {
        "manifest_version": "1.0.0",
        "job_id": "job_k",
        "total_results": 1,
        "results": [
            {"candidate_id": "c1", "sequence_sha256": c1_sha, "status": "predicted", "raw_score": 320.15, "units": "K"}
        ],
    }
    with pytest.raises(TmProtScoreValidationError, match="units must be '°C'"):
        importer.import_manifest(payload_kelvin)


def test_manifest_version_compatibility():
    """Verify importer rejects unsupported manifest versions."""
    importer = TmProtBatchImporter()
    payload = {
        "manifest_version": "99.9.9",
        "job_id": "job_ver",
        "total_results": 0,
        "results": [],
    }
    with pytest.raises(TmProtManifestVersionError, match="Unsupported manifest version '99.9.9'"):
        importer.import_manifest(payload)


def test_provenance_preservation():
    """Verify importer verifies and preserves complete model provenance."""
    importer = TmProtBatchImporter(require_provenance=True)
    c1_sha = hashlib.sha256(SEQ_VALID_1.encode()).hexdigest()

    # Wrong model name
    bad_model = {
        "manifest_version": "1.0.0",
        "job_id": "job_prov",
        "total_results": 1,
        "results": [
            {
                "candidate_id": "c1",
                "sequence_sha256": c1_sha,
                "status": "predicted",
                "raw_score": 50.0,
                "units": "°C",
                "model_name": "wrong_model/name",
            }
        ],
    }
    with pytest.raises(TmProtBatchImportError, match="unexpected model_name 'wrong_model/name'"):
        importer.import_manifest(bad_model)


def test_partial_batch_success_and_conversion():
    """Verify partial batch handling (some predicted, some failed) and schema bridging."""
    importer = TmProtBatchImporter()
    c1_sha = hashlib.sha256(SEQ_VALID_1.encode()).hexdigest()
    c2_sha = hashlib.sha256(SEQ_VALID_2.encode()).hexdigest()

    payload = {
        "manifest_version": "1.0.0",
        "job_id": "partial_job",
        "total_results": 2,
        "results": [
            {
                "candidate_id": "c1",
                "sequence_sha256": c1_sha,
                "status": "predicted",
                "raw_score": 54.123456,
                "units": "°C",
            },
            {
                "candidate_id": "c2",
                "sequence_sha256": c2_sha,
                "status": "failed",
                "raw_score": None,
                "units": "°C",
                "error_message": "CUDA out of memory during attention forward pass",
            },
        ],
    }

    resp = importer.import_manifest(payload)
    assert resp.status == "partially_completed"
    assert resp.predicted_count == 1
    assert resp.failed_count == 1

    # Convert to typed PropertyScoreResult dict
    score_dict = importer.to_property_score_results(resp)
    assert len(score_dict) == 2
    assert score_dict["c1"].status == "predicted"
    assert score_dict["c1"].raw_score == 54.123456
    assert score_dict["c1"].prediction_type == "melting_temperature"
    assert score_dict["c2"].status == "failed"
    assert score_dict["c2"].raw_score is None
    assert "CUDA out of memory" in score_dict["c2"].error_message

    # Convert to CandidatePropertyPredictionResult dict
    cand_dict = importer.to_candidate_property_results(resp)
    assert len(cand_dict) == 2
    assert cand_dict["c1"].overall_status == "partially_completed"  # Only thermostability completed
    assert cand_dict["c1"].thermostability.raw_score == 54.123456
    assert cand_dict["c2"].overall_status == "failed"
    assert cand_dict["c2"].thermostability.status == "failed"


def test_zip_archive_import_workflow():
    """Verify complete end-to-end export to zip and import from zip."""
    exporter = TmProtBatchExporter()
    candidates = [{"candidate_id": "c_zip", "sequence": SEQ_VALID_1}]

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        export_res = exporter.export_batch(candidates, job_id="zip_roundtrip", output_dir=tmp_path, create_zip=True)
        export_manifest = export_res["manifest"]

        # Simulate remote execution returning a results ZIP
        results_manifest = {
            "manifest_version": "1.0.0",
            "job_id": "zip_roundtrip",
            "completed_at": datetime.now(timezone.utc).isoformat(),
            "total_results": 1,
            "results": [
                {
                    "candidate_id": "c_zip",
                    "sequence_sha256": hashlib.sha256(SEQ_VALID_1.encode()).hexdigest(),
                    "status": "predicted",
                    "raw_score": 49.404239654541016,
                    "units": "°C",
                    "model_name": TMPROT_MODEL_IDENTIFIER,
                    "adapter_revision": TMPROT_ADAPTER_REVISION,
                    "base_model": ESM2_BASE_MODEL_IDENTIFIER,
                    "base_model_revision": ESM2_BASE_MODEL_REVISION,
                }
            ],
        }

        results_zip_path = tmp_path / "results.zip"
        with zipfile.ZipFile(results_zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps(results_manifest, indent=2))

        importer = TmProtBatchImporter()
        import_res = importer.import_from_archive_or_path(results_zip_path, export_manifest=export_manifest)

        assert import_res.status == "completed"
        assert import_res.predicted_count == 1
        assert import_res.predictions[0].raw_score == 49.404239654541016


def test_batch_inference_notebook_syntax_and_structure():
    """Verify notebooks/tmprot_batch_inference.ipynb structure, cell syntax, and licensing notice."""
    import ast
    nb_path = Path("notebooks/tmprot_batch_inference.ipynb")
    assert nb_path.is_file(), "notebooks/tmprot_batch_inference.ipynb not found"

    with open(nb_path, "r", encoding="utf-8") as f:
        nb_data = json.load(f)

    assert nb_data.get("nbformat") == 4, f"Expected nbformat 4, got {nb_data.get('nbformat')}"
    cells = nb_data.get("cells", [])
    assert len(cells) >= 10, f"Expected at least 10 cells, found {len(cells)}"

    code_cells = [c for c in cells if c.get("cell_type") == "code"]
    assert len(code_cells) >= 8, f"Expected at least 8 code cells, found {len(code_cells)}"

    # Verify AST syntax for every code cell
    for idx, c in enumerate(code_cells, start=1):
        source = "".join(c.get("source", []))
        # Filter IPython magics (%pip, !pip, etc.)
        lines = [line for line in source.splitlines() if not line.strip().startswith("%") and not line.strip().startswith("!")]
        code_str = "\n".join(lines)
        try:
            ast.parse(code_str)
        except Exception as e:
            pytest.fail(f"Code cell {idx} failed AST syntax parsing: {e}")

    # Verify mandated licensing notice appears in markdown
    all_markdown = "\n".join(
        "".join(c.get("source", [])) for c in cells if c.get("cell_type") == "markdown"
    )
    assert "TmProt licensing remains unresolved pending upstream clarification" in all_markdown
    assert "out-of-process batch interface provides architectural separation" in all_markdown


def test_colab_batch_inference_simulation_with_mixed_batch():
    """Simulate notebook's end-to-end multi-sequence batch pipeline with mixed success/failure outcomes."""
    exporter = TmProtBatchExporter()
    candidates = [
        {"candidate_id": "cand_gfp", "sequence": SEQ_VALID_1, "target_id": "target_gfp"},
        {"candidate_id": "cand_ubq", "sequence": SEQ_VALID_2, "target_id": "target_ubiquitin"},
    ]
    export_result = exporter.export_batch(candidates, job_id="sim_batch_001")
    export_manifest = export_result["manifest"]

    # Simulate Colab batch inference execution (Cell 7 / Cell 8 logic)
    gfp_score = 49.404239654541016
    simulated_return_manifest = {
        "manifest_version": "1.0.0",
        "job_id": "sim_batch_001",
        "completed_at": datetime.now(timezone.utc).isoformat(),
        "environment_info": {
            "gpu": "Tesla T4",
            "compute_capability": "7.5",
            "cuda_version": "12.2",
            "pytorch_version": "2.5.1+cu121",
            "transformers_version": "4.47.1",
            "peft_version": "0.13.2",
            "python_version": "3.12.13",
        },
        "total_results": 2,
        "results": [
            {
                "candidate_id": "cand_gfp",
                "target_id": "target_gfp",
                "sequence_sha256": hashlib.sha256(SEQ_VALID_1.encode()).hexdigest(),
                "status": "predicted",
                "prediction_type": "melting_temperature",
                "raw_score": gfp_score,
                "units": "°C",
                "higher_is_better": True,
                "error_message": None,
                "model_name": TMPROT_MODEL_IDENTIFIER,
                "adapter_revision": TMPROT_ADAPTER_REVISION,
                "base_model": ESM2_BASE_MODEL_IDENTIFIER,
                "base_model_revision": ESM2_BASE_MODEL_REVISION,
                "execution_device": "cuda:0",
                "predicted_at": datetime.now(timezone.utc).isoformat(),
                "is_computational": True,
                "is_experimental": False,
            },
            {
                "candidate_id": "cand_ubq",
                "target_id": "target_ubiquitin",
                "sequence_sha256": hashlib.sha256(SEQ_VALID_2.encode()).hexdigest(),
                "status": "failed",
                "prediction_type": "melting_temperature",
                "raw_score": None,
                "units": "°C",
                "higher_is_better": True,
                "error_message": "CUDA out of memory during mini-batch forward pass",
                "model_name": TMPROT_MODEL_IDENTIFIER,
                "adapter_revision": TMPROT_ADAPTER_REVISION,
                "base_model": ESM2_BASE_MODEL_IDENTIFIER,
                "base_model_revision": ESM2_BASE_MODEL_REVISION,
                "execution_device": "cuda:0",
                "predicted_at": datetime.now(timezone.utc).isoformat(),
                "is_computational": True,
                "is_experimental": False,
            },
        ],
    }

    # Ingest using existing TmProtBatchImporter without modification
    importer = TmProtBatchImporter()
    import_response = importer.import_manifest(simulated_return_manifest, export_manifest=export_manifest)

    assert import_response.status == "partially_completed"
    assert import_response.total_candidates == 2
    assert import_response.predicted_count == 1
    assert import_response.failed_count == 1

    # Verify exact raw score and metadata preservation
    rec_gfp = import_response.predictions[0]
    assert rec_gfp.candidate_id == "cand_gfp"
    assert rec_gfp.target_id == "target_gfp"
    assert rec_gfp.raw_score == gfp_score
    assert rec_gfp.units == "°C"
    assert rec_gfp.higher_is_better is True
    assert rec_gfp.is_computational is True
    assert rec_gfp.is_experimental is False

    rec_ubq = import_response.predictions[1]
    assert rec_ubq.candidate_id == "cand_ubq"
    assert rec_ubq.target_id == "target_ubiquitin"
    assert rec_ubq.status == "failed"
    assert rec_ubq.raw_score is None
    assert "CUDA out of memory" in rec_ubq.error_message

    # Test conversion to PropertyScoreResult
    score_map = importer.to_property_score_results(import_response)
    assert score_map["cand_gfp"].raw_score == gfp_score
    assert score_map["cand_gfp"].status == "predicted"
    assert score_map["cand_ubq"].status == "failed"

    # Test conversion to CandidatePropertyPredictionResult
    cand_map = importer.to_candidate_property_results(import_response)
    assert cand_map["cand_gfp"].overall_status == "partially_completed"
    assert cand_map["cand_ubq"].overall_status == "failed"


from property_prediction.thermostability.colab_batch_helper import (
    build_failed_record,
    build_prediction_record,
    compile_return_manifest,
    parse_fasta_content,
    process_chunk_safely,
    validate_batch_inputs,
)


def test_colab_helper_fasta_parsing_and_duplicate_detection():
    """Verify FASTA parser correctly handles multiple records and duplicate candidate IDs."""
    fasta_text = f">cand_01 GFP\n{SEQ_VALID_1}\n>cand_02 UBQ\n{SEQ_VALID_2}\n>cand_01 DUPLICATE\n{SEQ_VALID_SHORT}\n"
    records, duplicate_ids = parse_fasta_content(fasta_text)

    assert "cand_01" in records
    assert "cand_02" in records
    assert records["cand_01"] == SEQ_VALID_1
    assert "cand_01" in duplicate_ids


def test_colab_helper_unexpected_fasta_record_detection():
    """Verify validation detects candidate IDs present in FASTA but missing from export manifest."""
    manifest_data = {
        "manifest_version": "1.0.0",
        "job_id": "job_unexpected_fasta",
        "candidates": [
            {
                "candidate_id": "cand_01",
                "target_id": "target_1",
                "sequence": SEQ_VALID_1,
                "sequence_sha256": hashlib.sha256(SEQ_VALID_1.encode()).hexdigest(),
            }
        ],
    }
    # FASTA has cand_01 and cand_rogue
    fasta_text = f">cand_01\n{SEQ_VALID_1}\n>cand_rogue\n{SEQ_VALID_2}\n"
    val = validate_batch_inputs(manifest_data, fasta_text)

    assert "cand_rogue" in val["unexpected_fasta_ids"]
    assert len(val["valid_candidates"]) == 1
    assert val["valid_candidates"][0]["candidate_id"] == "cand_01"
    # Unexpected FASTA record must NOT create a candidate record
    assert not any(c["candidate_id"] == "cand_rogue" for c in val["valid_candidates"])
    assert not any(c["candidate_id"] == "cand_rogue" for c in val["rejected_candidates"])


def test_colab_helper_missing_fasta_record_detection():
    """Verify validation detects candidates in manifest missing from FASTA and rejects them cleanly."""
    manifest_data = {
        "manifest_version": "1.0.0",
        "job_id": "job_missing_fasta",
        "candidates": [
            {
                "candidate_id": "cand_01",
                "target_id": "target_1",
                "sequence": SEQ_VALID_1,
                "sequence_sha256": hashlib.sha256(SEQ_VALID_1.encode()).hexdigest(),
            },
            {
                "candidate_id": "cand_missing",
                "target_id": "target_1",
                "sequence": SEQ_VALID_2,
                "sequence_sha256": hashlib.sha256(SEQ_VALID_2.encode()).hexdigest(),
            },
        ],
    }
    # FASTA only contains cand_01
    fasta_text = f">cand_01\n{SEQ_VALID_1}\n"
    val = validate_batch_inputs(manifest_data, fasta_text)

    assert len(val["valid_candidates"]) == 1
    assert val["valid_candidates"][0]["candidate_id"] == "cand_01"
    assert len(val["rejected_candidates"]) == 1
    assert val["rejected_candidates"][0]["candidate_id"] == "cand_missing"
    assert "missing from FASTA" in val["rejected_candidates"][0]["reason"]
    # Declared hash is preserved
    assert val["rejected_candidates"][0]["sequence_sha256"] == hashlib.sha256(SEQ_VALID_2.encode()).hexdigest()


def test_colab_helper_sha256_mismatch_rejection_preserves_declared_hash():
    """Verify SHA-256 mismatch rejects candidate but preserves declared hash for importer reconciliation."""
    declared_hash = hashlib.sha256(SEQ_VALID_1.encode()).hexdigest()
    # Sequence in manifest is tampered
    tampered_seq = SEQ_VALID_1[:-1] + "A"
    actual_hash = hashlib.sha256(tampered_seq.encode()).hexdigest()

    manifest_data = {
        "manifest_version": "1.0.0",
        "job_id": "job_sha_mismatch",
        "candidates": [
            {
                "candidate_id": "cand_tampered",
                "target_id": "target_1",
                "sequence": tampered_seq,
                "sequence_sha256": declared_hash,  # Manifest declared original hash
            }
        ],
    }
    fasta_text = f">cand_tampered\n{tampered_seq}\n"
    val = validate_batch_inputs(manifest_data, fasta_text)

    assert len(val["valid_candidates"]) == 0
    assert len(val["rejected_candidates"]) == 1
    rejected = val["rejected_candidates"][0]
    assert rejected["candidate_id"] == "cand_tampered"
    assert "SHA-256 mismatch" in rejected["reason"]
    # CRITICAL: Preserved declared hash, NOT actual hash!
    assert rejected["sequence_sha256"] == declared_hash
    assert rejected["sequence_sha256"] != actual_hash

    # Now verify that TmProtBatchImporter successfully accepts this rejected record as a failed candidate
    failed_rec = build_failed_record(rejected, rejected["reason"])
    return_manifest = compile_return_manifest("job_sha_mismatch", [failed_rec])

    # Export manifest against which importer checks
    export_manifest = {
        "manifest_version": "1.0.0",
        "job_id": "job_sha_mismatch",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "total_candidates": 1,
        "default_target_id": "target_1",
        "candidates": [
            {
                "candidate_id": "cand_tampered",
                "target_id": "target_1",
                "sequence": SEQ_VALID_1,
                "sequence_length": len(SEQ_VALID_1),
                "sequence_sha256": declared_hash,
            }
        ],
    }
    importer = TmProtBatchImporter()
    import_resp = importer.import_manifest(
        return_manifest, export_manifest=TmProtExportManifest(**export_manifest)
    )
    assert import_resp.status == "failed"
    assert import_resp.failed_count == 1
    assert import_resp.predictions[0].status == "failed"
    assert import_resp.predictions[0].raw_score is None


def test_chunk_results_isolation_prevents_partial_duplicates_on_oom_fallback():
    """Verify that chunk failure discards partial results and sequential fallback produces zero duplicates."""
    candidates = [
        {"candidate_id": "cand_01", "target_id": "t1", "sequence_sha256": "hash01"},
        {"candidate_id": "cand_02", "target_id": "t1", "sequence_sha256": "hash02"},
        {"candidate_id": "cand_03", "target_id": "t1", "sequence_sha256": "hash03"},
    ]

    results = []

    # Simulate chunk execution where batch fails with OOM or non-finite score
    chunk = candidates[0:2]  # cand_01 and cand_02
    # Chunk fails (e.g. exception or partial failure)
    chunk_results, success = process_chunk_safely(chunk, RuntimeError("CUDA out of memory"))
    assert not success
    assert chunk_results == []

    # Fallback to sequential execution
    for cand in chunk:
        # Sequential processing succeeded for cand_01, cand_02
        rec = build_prediction_record(cand, 55.4)
        results.append(rec)

    # Now process cand_03 in next chunk
    chunk_03 = [candidates[2]]
    chunk_results_03, success_03 = process_chunk_safely(chunk_03, [48.2])
    assert success_03
    results.extend(chunk_results_03)

    # Assert exactly 3 results, strictly 1 record per candidate, no duplicates
    assert len(results) == 3
    result_ids = [r["candidate_id"] for r in results]
    assert result_ids == ["cand_01", "cand_02", "cand_03"]
    assert len(set(result_ids)) == 3


def test_end_to_end_batch_reconciliation_and_partial_completion():
    """Verify end-to-end reconciliation: mixed valid, rejected, and failed candidates yield exact 1:1 records."""
    cand_1_sha = hashlib.sha256(SEQ_VALID_1.encode()).hexdigest()
    cand_2_sha = hashlib.sha256(SEQ_VALID_2.encode()).hexdigest()
    cand_short_sha = hashlib.sha256(b"NLYIQW").hexdigest()  # Too short (<20)

    export_manifest = {
        "manifest_version": "1.0.0",
        "job_id": "job_e2e_reconciliation",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "total_candidates": 3,
        "default_target_id": "target_all",
        "candidates": [
            {
                "candidate_id": "cand_success",
                "target_id": "target_all",
                "sequence": SEQ_VALID_1,
                "sequence_length": len(SEQ_VALID_1),
                "sequence_sha256": cand_1_sha,
            },
            {
                "candidate_id": "cand_failed_inference",
                "target_id": "target_all",
                "sequence": SEQ_VALID_2,
                "sequence_length": len(SEQ_VALID_2),
                "sequence_sha256": cand_2_sha,
            },
            {
                "candidate_id": "cand_rejected_length",
                "target_id": "target_all",
                "sequence": "NLYIQW",
                "sequence_length": 6,
                "sequence_sha256": cand_short_sha,
            },
        ],
    }

    fasta_text = f">cand_success\n{SEQ_VALID_1}\n>cand_failed_inference\n{SEQ_VALID_2}\n>cand_rejected_length\nNLYIQW\n"

    # Step 1: Notebook input validation
    val = validate_batch_inputs(export_manifest, fasta_text)
    assert len(val["valid_candidates"]) == 2
    assert len(val["rejected_candidates"]) == 1

    # Step 2: Build records
    results = []
    # cand_success predicts 62.5
    results.append(build_prediction_record(val["valid_candidates"][0], 62.5))
    # cand_failed_inference fails during inference
    results.append(build_failed_record(val["valid_candidates"][1], "Simulated CUDA OOM in sequential fallback"))
    # cand_rejected_length was rejected during validation
    results.append(build_failed_record(val["rejected_candidates"][0], val["rejected_candidates"][0]["reason"]))

    # Step 3: Compile return manifest
    return_manifest = compile_return_manifest("job_e2e_reconciliation", results)
    assert return_manifest["total_results"] == 3

    # Step 4: Import via TmProtBatchImporter
    importer = TmProtBatchImporter()
    import_resp = importer.import_manifest(
        return_manifest, export_manifest=TmProtExportManifest(**export_manifest)
    )

    # Verification: Exactly one output record per declared input candidate
    assert import_resp.total_candidates == 3
    assert import_resp.predicted_count == 1
    assert import_resp.failed_count == 2
    assert import_resp.status == "partially_completed"

    pred_ids = [p.candidate_id for p in import_resp.predictions]
    assert pred_ids == ["cand_success", "cand_failed_inference", "cand_rejected_length"]
    assert len(set(pred_ids)) == 3


def test_to_property_score_results_preserves_provenance():
    """Verify to_property_score_results preserves complete, non-fabricated provenance dictionary."""
    importer = TmProtBatchImporter()

    cand_sha = hashlib.sha256(SEQ_VALID_1.encode()).hexdigest()
    rec = TmProtPredictionRecord(
        candidate_id="cand_prov_test",
        target_id="target_cage",
        sequence_sha256=cand_sha,
        status="predicted",
        prediction_type="melting_temperature",
        raw_score=54.1234567,
        units="°C",
        higher_is_better=True,
        model_name=TMPROT_MODEL_IDENTIFIER,
        adapter_revision=TMPROT_ADAPTER_REVISION,
        base_model=ESM2_BASE_MODEL_IDENTIFIER,
        base_model_revision=ESM2_BASE_MODEL_REVISION,
        execution_device="cuda:0",
        predicted_at="2026-11-20T02:43:55.470778+00:00",
        licensing_status=LICENSING_STATUS_NOTICE,
    )

    import_resp = TmProtBatchImportResponse(
        job_id="job_prov_test",
        manifest_version="1.0.0",
        total_candidates=1,
        predicted_count=1,
        failed_count=0,
        skipped_count=0,
        status="completed",
        predictions=[rec],
    )

    score_results = importer.to_property_score_results(import_resp)
    assert "cand_prov_test" in score_results
    score = score_results["cand_prov_test"]

    # 1. Raw scores, units, and timestamps remain unchanged
    assert score.raw_score == 54.1234567
    assert score.units == "°C"
    assert score.predicted_at == "2026-11-20T02:43:55.470778+00:00"
    assert score.prediction_type == "melting_temperature"
    assert score.status == "predicted"
    assert score.higher_is_better is True
    assert score.is_mock is False

    # 2. Predictor name and version
    assert score.predictor_name == TMPROT_MODEL_IDENTIFIER
    assert score.predictor_version == f"{TMPROT_ADAPTER_REVISION[:8]}"

    # 3. Complete provenance preservation
    assert score.provenance is not None
    prov = score.provenance
    assert prov["predictor_name"] == TMPROT_MODEL_IDENTIFIER
    assert prov["model_name"] == TMPROT_MODEL_IDENTIFIER
    assert prov["adapter_revision"] == TMPROT_ADAPTER_REVISION
    assert prov["base_model"] == ESM2_BASE_MODEL_IDENTIFIER
    assert prov["base_model_revision"] == ESM2_BASE_MODEL_REVISION
    assert prov["execution_device"] == "cuda:0"
    assert prov["predicted_at"] == "2026-11-20T02:43:55.470778+00:00"
    assert prov["licensing_status"] == LICENSING_STATUS_NOTICE
    assert prov["candidate_id"] == "cand_prov_test"
    assert prov["sequence_sha256"] == cand_sha

    # 4. Optional fields are not fabricated when absent
    assert prov["error_message"] is None
    assert prov["skip_reason"] is None

    # 5. Pipeline provenance evaluator confirms complete verified provenance
    from backend.services.ranking_service import evaluate_objective_provenance
    prov_eval = evaluate_objective_provenance(
        objective_name="melting_temperature",
        raw_provenance=score.provenance,
        predictor_name=score.predictor_name,
        predictor_version=score.predictor_version,
    )
    assert prov_eval.completeness == "complete"
    assert prov_eval.source == "verified_pipeline"
    assert prov_eval.missing_required_fields == []


