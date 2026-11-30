"""Comprehensive unit and contract tests for NetSolP solubility adapter and resolver.

Strictly offline test suite using synthetic fixtures and mock runners.
Verifies upstream contract compliance, sequence length enforcement, boundary checks,
asset resolver integrity, genuine vs mock parsing separation, and downstream provenance concurrency safety.
"""

from __future__ import annotations

import hashlib
import math
import os
import sys
from pathlib import Path
import pytest
from typing import Dict, Any

from backend.schemas.property import PropertyScoreResult
from property_prediction.solubility.netsolp_runner import BaseNetSolPRunner
from property_prediction.solubility import (
    NetSolPAdapter,
    NetSolPResult,
    NetSolPConfig,
    NetSolPRealRunner,
    MockNetSolPRunner,
    NetSolPProvenance,
    resolve_netsolp_checkpoints,
    compute_file_sha256,
    get_default_expected_assets,
    NETSOLP_REQUIRED_ASSETS,
    MAX_SEQUENCE_LENGTH,
    check_python_compatibility,
    enforce_python_compatibility,
    parse_upstream_prediction_output,
    NetSolPError,
    NetSolPConfigurationError,
    NetSolPCheckpointError,
    NetSolPDirectoryEscapeError,
    NetSolPRunnerUnavailableError,
    NetSolPEnvironmentError,
    NetSolPResultValidationError,
    NetSolPSequenceLengthError,
    NetSolPSequenceMismatchError,
)

# Reference test sequences
TRP_CAGE_20 = "NLYIQWLKDGGPSSGRPPPS"
UBIQUITIN_76 = "MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG"
LYSOZYME_129 = "KVFGRCELAAAMKRHGLDNYRGYSLGNWVCAAKFESNFNTQATNRNTDGSTDYGILQINSRWWCNDGRTPGSRNLCNIPCSALLSSDITASVNCAKKIVSDGNGMNAWVAWRNRCKGTDVQAWIRGCRL"
SEQ_1022 = "A" * 1022
SEQ_1023 = "A" * 1023


# ==============================================================================
# 1. Contract Tests (Score Semantics, Range, Types)
# ==============================================================================

def test_contract_valid_score_in_range() -> None:
    """Valid score within [0,1] is accepted and normalized."""
    runner = MockNetSolPRunner(canned_score=0.742)
    adapter = NetSolPAdapter(runner=runner)
    result = adapter.predict_sequence(UBIQUITIN_76)

    assert result.status == "predicted"
    assert result.raw_score == 0.742
    assert result.normalized_score == 0.742
    assert result.units == "dimensionless"
    assert result.higher_is_better is True
    assert result.prediction_type == "solubility"
    assert result.method_category == "computational_ml"


def test_contract_exact_raw_float_preservation() -> None:
    """Float score is preserved with full native precision without rounding."""
    exact_float = 0.7654321987654321
    runner = MockNetSolPRunner(canned_score=exact_float)
    adapter = NetSolPAdapter(runner=runner)
    result = adapter.predict_sequence(UBIQUITIN_76)

    assert result.raw_score == exact_float
    assert str(exact_float) in str(result.raw_score)


def test_contract_zero_score_boundary() -> None:
    """Boundary score of 0.0 is valid."""
    runner = MockNetSolPRunner(canned_score=0.0)
    adapter = NetSolPAdapter(runner=runner)
    result = adapter.predict_sequence(UBIQUITIN_76)

    assert result.status == "predicted"
    assert result.raw_score == 0.0


def test_contract_one_score_boundary() -> None:
    """Boundary score of 1.0 is valid."""
    runner = MockNetSolPRunner(canned_score=1.0)
    adapter = NetSolPAdapter(runner=runner)
    result = adapter.predict_sequence(UBIQUITIN_76)

    assert result.status == "predicted"
    assert result.raw_score == 1.0


def test_contract_negative_score_rejection() -> None:
    """Score < 0.0 is strictly rejected."""
    runner = MockNetSolPRunner(out_of_range_score=-0.0001)
    adapter = NetSolPAdapter(runner=runner)
    result = adapter.predict_sequence(UBIQUITIN_76)

    assert result.status == "failed"
    assert result.raw_score is None
    assert "range" in result.error_message.lower()


def test_contract_greater_than_one_score_rejection() -> None:
    """Score > 1.0 is strictly rejected."""
    runner = MockNetSolPRunner(out_of_range_score=1.0001)
    adapter = NetSolPAdapter(runner=runner)
    result = adapter.predict_sequence(UBIQUITIN_76)

    assert result.status == "failed"
    assert result.raw_score is None
    assert "range" in result.error_message.lower()


def test_contract_nan_rejection() -> None:
    """NaN score is rejected."""
    runner = MockNetSolPRunner(non_finite_score=float("nan"))
    adapter = NetSolPAdapter(runner=runner)
    result = adapter.predict_sequence(UBIQUITIN_76)

    assert result.status == "failed"
    assert result.raw_score is None
    assert "finite" in result.error_message.lower()


def test_contract_infinity_rejection() -> None:
    """Positive and negative infinity scores are rejected."""
    # +Inf
    runner_inf = MockNetSolPRunner(non_finite_score=float("inf"))
    res_inf = NetSolPAdapter(runner=runner_inf).predict_sequence(UBIQUITIN_76)
    assert res_inf.status == "failed"
    assert res_inf.raw_score is None
    assert "finite" in res_inf.error_message.lower()

    # -Inf
    runner_ninf = MockNetSolPRunner(non_finite_score=float("-inf"))
    res_ninf = NetSolPAdapter(runner=runner_ninf).predict_sequence(UBIQUITIN_76)
    assert res_ninf.status == "failed"
    assert res_ninf.raw_score is None
    assert "finite" in res_ninf.error_message.lower()


def test_contract_missing_predicted_solubility_rejection() -> None:
    """Runner output missing 'predicted_solubility' is rejected."""
    runner = MockNetSolPRunner(missing_solubility_field=True)
    adapter = NetSolPAdapter(runner=runner)
    result = adapter.predict_sequence(UBIQUITIN_76)

    assert result.status == "failed"
    assert result.raw_score is None
    assert "missing required 'predicted_solubility'" in result.error_message.lower()


def test_contract_usability_only_output_not_solubility() -> None:
    """Usability-only output is not converted to solubility."""
    runner = MockNetSolPRunner(missing_solubility_field=True, auxiliary_usability=0.68)
    adapter = NetSolPAdapter(runner=runner)
    result = adapter.predict_sequence(UBIQUITIN_76)

    assert result.status == "failed"
    assert result.raw_score is None
    assert "usability cannot be silently converted" in result.error_message.lower()


# ==============================================================================
# 2. Genuine Upstream CSV Parsing vs Mock Alias Tests
# ==============================================================================

def test_genuine_parser_accepts_actual_upstream_fields() -> None:
    """Genuine parser accepts 'predicted_solubility' with 'sid' and 'fasta'."""
    raw = {
        "sid": "seq_1",
        "fasta": UBIQUITIN_76,
        "predicted_solubility": 0.815,
        "predicted_usability": 0.620,
    }
    score, aux_use = parse_upstream_prediction_output(raw, UBIQUITIN_76, allow_mock_aliases=False)
    assert score == 0.815
    assert aux_use == 0.620


def test_genuine_parser_rejects_raw_score_alias() -> None:
    """Genuine parser strictly rejects 'raw_score' alias when allow_mock_aliases=False."""
    raw = {
        "sid": "seq_1",
        "fasta": UBIQUITIN_76,
        "raw_score": 0.815,
    }
    with pytest.raises(NetSolPResultValidationError, match="Generic score alias .* is rejected"):
        parse_upstream_prediction_output(raw, UBIQUITIN_76, allow_mock_aliases=False)


def test_genuine_parser_rejects_solubility_alias() -> None:
    """Genuine parser strictly rejects 'solubility' alias when allow_mock_aliases=False."""
    raw = {
        "sid": "seq_1",
        "fasta": UBIQUITIN_76,
        "solubility": 0.815,
    }
    with pytest.raises(NetSolPResultValidationError, match="Generic score alias .* is rejected"):
        parse_upstream_prediction_output(raw, UBIQUITIN_76, allow_mock_aliases=False)


def test_genuine_parser_rejects_missing_sequence_mapping() -> None:
    """Genuine parser rejects output missing sequence mapping ('fasta' or 'sequence')."""
    raw = {
        "sid": "seq_1",
        "predicted_solubility": 0.815,
    }
    with pytest.raises(NetSolPSequenceMismatchError, match="missing sequence mapping"):
        parse_upstream_prediction_output(raw, UBIQUITIN_76, allow_mock_aliases=False)


def test_genuine_parser_rejects_mismatched_sequence_mapping() -> None:
    """Genuine parser rejects output where returned sequence does not match input sequence."""
    raw = {
        "sid": "seq_1",
        "fasta": "ACDEFGHIKLMNPQRSTVWY",
        "predicted_solubility": 0.815,
    }
    with pytest.raises(NetSolPSequenceMismatchError, match="Sequence identity mismatch"):
        parse_upstream_prediction_output(raw, UBIQUITIN_76, allow_mock_aliases=False)


def test_mock_alias_permitted_only_when_explicitly_flagged() -> None:
    """Mock runner permits 'solubility' or 'raw_score' only when allow_mock_aliases=True."""
    raw_mock = {
        "sid": "seq_1",
        "fasta": UBIQUITIN_76,
        "solubility": 0.777,
    }
    # When allow_mock_aliases=True, mock test doubles succeed
    score, _ = parse_upstream_prediction_output(raw_mock, UBIQUITIN_76, allow_mock_aliases=True)
    assert score == 0.777


def test_genuine_parser_accepts_valid_single_row_list() -> None:
    """Single-row list matching upstream CSV output parses successfully."""
    raw = [
        {
            "sid": "seq_ubiq",
            "fasta": UBIQUITIN_76,
            "predicted_solubility": 0.815,
            "predicted_usability": 0.620,
        }
    ]
    score, aux_use = parse_upstream_prediction_output(raw, UBIQUITIN_76, allow_mock_aliases=False)
    assert score == 0.815
    assert aux_use == 0.620


def test_genuine_parser_rejects_empty_list() -> None:
    """Empty list runner output is strictly rejected."""
    with pytest.raises(NetSolPResultValidationError, match="Runner output is empty"):
        parse_upstream_prediction_output([], UBIQUITIN_76, allow_mock_aliases=False)


def test_genuine_parser_rejects_non_dict_non_list_type() -> None:
    """Unsupported data types (strings, ints, etc.) are strictly rejected."""
    with pytest.raises(NetSolPResultValidationError, match="must be a dict or single-row list of dicts"):
        parse_upstream_prediction_output("not_a_valid_output", UBIQUITIN_76, allow_mock_aliases=False)  # type: ignore


def test_genuine_parser_rejects_missing_sid() -> None:
    """Genuine parser rejects output missing sequence identifier ('sid')."""
    raw = {
        "fasta": UBIQUITIN_76,
        "predicted_solubility": 0.815,
    }
    with pytest.raises(NetSolPSequenceMismatchError, match="missing sequence identifier \\('sid'\\)"):
        parse_upstream_prediction_output(raw, UBIQUITIN_76, allow_mock_aliases=False)


def test_genuine_parser_rejects_empty_sid() -> None:
    """Genuine parser rejects whitespace or empty sequence identifier ('sid')."""
    raw = {
        "sid": "   ",
        "fasta": UBIQUITIN_76,
        "predicted_solubility": 0.815,
    }
    with pytest.raises(NetSolPSequenceMismatchError, match="missing sequence identifier \\('sid'\\)"):
        parse_upstream_prediction_output(raw, UBIQUITIN_76, allow_mock_aliases=False)


def test_genuine_parser_rejects_empty_sequence_field() -> None:
    """Genuine parser rejects empty or whitespace sequence string."""
    raw = {
        "sid": "seq_1",
        "fasta": "   ",
        "predicted_solubility": 0.815,
    }
    with pytest.raises(NetSolPSequenceMismatchError, match="missing sequence mapping"):
        parse_upstream_prediction_output(raw, UBIQUITIN_76, allow_mock_aliases=False)


def test_genuine_parser_rejects_multiple_rows_for_single_sequence() -> None:
    """Multiple output rows for a single submitted sequence are rejected."""
    raw = [
        {
            "sid": "seq_1",
            "fasta": UBIQUITIN_76,
            "predicted_solubility": 0.815,
        },
        {
            "sid": "seq_2",
            "fasta": TRP_CAGE_20,
            "predicted_solubility": 0.650,
        },
    ]
    with pytest.raises(NetSolPResultValidationError, match="Multiple output rows returned for a single submitted sequence"):
        parse_upstream_prediction_output(raw, UBIQUITIN_76, allow_mock_aliases=False)


def test_genuine_parser_rejects_duplicate_sid_across_rows() -> None:
    """Duplicate 'sid' identifiers across multi-row output are strictly rejected."""
    raw = [
        {
            "sid": "duplicate_id",
            "fasta": UBIQUITIN_76,
            "predicted_solubility": 0.815,
        },
        {
            "sid": "duplicate_id",
            "fasta": TRP_CAGE_20,
            "predicted_solubility": 0.650,
        },
    ]
    with pytest.raises(NetSolPResultValidationError, match="Duplicate 'sid' identifiers detected in runner output rows"):
        parse_upstream_prediction_output(raw, UBIQUITIN_76, allow_mock_aliases=False)


def test_genuine_parser_rejects_duplicate_sequence_mappings_across_rows() -> None:
    """Duplicate sequence mappings across multi-row output are strictly rejected."""
    raw = [
        {
            "sid": "seq_1",
            "fasta": UBIQUITIN_76,
            "predicted_solubility": 0.815,
        },
        {
            "sid": "seq_2",
            "fasta": UBIQUITIN_76,
            "predicted_solubility": 0.750,
        },
    ]
    with pytest.raises(NetSolPSequenceMismatchError, match="Duplicate sequence mappings detected in runner output rows"):
        parse_upstream_prediction_output(raw, UBIQUITIN_76, allow_mock_aliases=False)


def test_genuine_parser_rejects_sequence_hash_mismatch() -> None:
    """Explicit sequence_sha256 mismatch against submitted sequence is rejected."""
    raw = {
        "sid": "seq_1",
        "fasta": UBIQUITIN_76,
        "sequence_sha256": "0" * 64,
        "predicted_solubility": 0.815,
    }
    with pytest.raises(NetSolPSequenceMismatchError, match="Sequence hash mismatch"):
        parse_upstream_prediction_output(raw, UBIQUITIN_76, allow_mock_aliases=False)


# ==============================================================================
# 3. Sequence Length and Boundary Tests
# ==============================================================================

def test_sequence_20_residues() -> None:
    """20-aa mini-protein (Trp-cage) is accepted without artificial barrier."""
    runner = MockNetSolPRunner(canned_score=0.79)
    adapter = NetSolPAdapter(runner=runner)
    result = adapter.predict_sequence(TRP_CAGE_20)

    assert result.status == "predicted"
    assert result.raw_score == 0.79


def test_sequence_76_residues() -> None:
    """76-aa standard globular protein (Ubiquitin) is accepted."""
    runner = MockNetSolPRunner(canned_score=0.82)
    adapter = NetSolPAdapter(runner=runner)
    result = adapter.predict_sequence(UBIQUITIN_76)

    assert result.status == "predicted"
    assert result.raw_score == 0.82


def test_sequence_1022_residues_boundary() -> None:
    """Boundary sequence of length exactly 1022 residues is accepted."""
    runner = MockNetSolPRunner(canned_score=0.55)
    adapter = NetSolPAdapter(runner=runner)
    result = adapter.predict_sequence(SEQ_1022)

    assert result.status == "predicted"
    assert result.raw_score == 0.55


def test_sequence_1023_residues_rejected() -> None:
    """Sequence of length 1023 residues exceeds maximum and is rejected without silent truncation."""
    runner = MockNetSolPRunner(canned_score=0.55)
    adapter = NetSolPAdapter(runner=runner)
    result = adapter.predict_sequence(SEQ_1023)

    assert result.status == "failed"
    assert result.raw_score is None
    assert "exceeds netsolp maximum supported length" in result.error_message.lower()
    assert "silent truncation" in result.error_message.lower()


def test_sequence_invalid_characters_rejection() -> None:
    """Non-canonical amino-acid characters are rejected before inference."""
    runner = MockNetSolPRunner(canned_score=0.80)
    adapter = NetSolPAdapter(runner=runner)
    result = adapter.predict_sequence("MQIFVKBTLT")  # 'B' is non-canonical

    assert result.status == "failed"
    assert result.raw_score is None
    assert "non-canonical" in result.error_message.lower()


def test_sequence_empty_rejection() -> None:
    """Empty sequence is rejected."""
    runner = MockNetSolPRunner(canned_score=0.80)
    adapter = NetSolPAdapter(runner=runner)
    result = adapter.predict_sequence("")

    assert result.status == "failed"
    assert result.raw_score is None
    assert "empty" in result.error_message.lower()


def test_sequence_identity_mismatch_detected() -> None:
    """Runner returning a mismatched sequence raises error."""
    runner = MockNetSolPRunner(canned_score=0.80, return_sequence="ACDEFGHIKLMNPQRSTVWY")
    adapter = NetSolPAdapter(runner=runner)
    result = adapter.predict_sequence(UBIQUITIN_76)

    assert result.status == "failed"
    assert result.raw_score is None
    assert "sequence identity mismatch" in result.error_message.lower()


def test_sequence_hash_preservation() -> None:
    """Original sequence SHA-256 hash is preserved in provenance."""
    runner = MockNetSolPRunner(canned_score=0.77)
    adapter = NetSolPAdapter(runner=runner)
    enriched = adapter.predict_with_provenance(UBIQUITIN_76)

    expected_hash = hashlib.sha256(UBIQUITIN_76.encode("utf-8")).hexdigest()
    assert enriched.provenance.sequence_sha256 == expected_hash


# ==============================================================================
# 4. Checkpoint Resolver and Common Alphabet Asset Tests
# ==============================================================================

def test_resolver_missing_model_directory(tmp_path: Path) -> None:
    """Nonexistent model directory raises NetSolPCheckpointError."""
    missing_dir = tmp_path / "does_not_exist"
    with pytest.raises(NetSolPCheckpointError, match="does not exist"):
        resolve_netsolp_checkpoints(missing_dir, model_variant="ESM12")


def test_resolver_esm12_fails_when_alphabet_missing(tmp_path: Path) -> None:
    """ESM12 resolution fails when common ESM12_alphabet.pkl is absent."""
    ckpt_dir = tmp_path / "esm12_no_alphabet"
    ckpt_dir.mkdir()
    for i in range(5):
        (ckpt_dir / f"Solubility_ESM12_{i}_quantized.onnx").write_bytes(b"dummy_weights")

    with pytest.raises(NetSolPCheckpointError, match="missing: \\['ESM12_alphabet.pkl'\\]"):
        resolve_netsolp_checkpoints(ckpt_dir, model_variant="ESM12")


def test_resolver_esm1b_fails_when_alphabet_missing(tmp_path: Path) -> None:
    """ESM1b resolution fails when common ESM12_alphabet.pkl is absent."""
    ckpt_dir = tmp_path / "esm1b_no_alphabet"
    ckpt_dir.mkdir()
    for i in range(5):
        (ckpt_dir / f"Solubility_ESM1b_{i}_quantized.onnx").write_bytes(b"dummy_weights")

    with pytest.raises(NetSolPCheckpointError, match="missing: \\['ESM12_alphabet.pkl'\\]"):
        resolve_netsolp_checkpoints(ckpt_dir, model_variant="ESM1b")


def test_resolver_distilled_fails_when_alphabet_missing(tmp_path: Path) -> None:
    """Distilled resolution fails when common ESM12_alphabet.pkl is absent."""
    ckpt_dir = tmp_path / "distilled_no_alphabet"
    ckpt_dir.mkdir()
    (ckpt_dir / "Solubility_ESM1b_distilled_quantized.onnx").write_bytes(b"dummy_weights")

    with pytest.raises(NetSolPCheckpointError, match="missing: \\['ESM12_alphabet.pkl'\\]"):
        resolve_netsolp_checkpoints(ckpt_dir, model_variant="Distilled")


def test_resolver_all_variants_resolve_successfully(tmp_path: Path) -> None:
    """Each supported variant resolves successfully when all required files are present."""
    for variant in ["ESM12", "ESM1b", "Distilled"]:
        var_dir = tmp_path / f"valid_{variant}"
        var_dir.mkdir()

        required = get_default_expected_assets(variant)
        assert "ESM12_alphabet.pkl" in required  # All must require common alphabet

        expected_hashes = {}
        for asset in required:
            content = f"content_for_{variant}_{asset}".encode("utf-8")
            f = var_dir / asset
            f.write_bytes(content)
            expected_hashes[asset] = hashlib.sha256(content).hexdigest()

        resolved = resolve_netsolp_checkpoints(var_dir, model_variant=variant, compute_hashes=True)
        assert len(resolved["resolved_files"]) == len(required)
        for asset in required:
            assert resolved["file_hashes"][asset] == expected_hashes[asset]


def test_resolver_missing_onnx_file(tmp_path: Path) -> None:
    """Missing ONNX model in ensemble is detected and rejected."""
    ckpt_dir = tmp_path / "esm1b_incomplete"
    ckpt_dir.mkdir()
    (ckpt_dir / "ESM12_alphabet.pkl").write_bytes(b"alphabet")
    for i in range(4):
        (ckpt_dir / f"Solubility_ESM1b_{i}_quantized.onnx").write_bytes(b"dummy_weights")

    with pytest.raises(NetSolPCheckpointError, match="missing: \\['Solubility_ESM1b_4_quantized.onnx'\\]"):
        resolve_netsolp_checkpoints(ckpt_dir, model_variant="ESM1b")


def test_resolver_zero_byte_file_rejection(tmp_path: Path) -> None:
    """Zero-byte empty checkpoint file is rejected."""
    ckpt_dir = tmp_path / "distilled_empty"
    ckpt_dir.mkdir()
    (ckpt_dir / "ESM12_alphabet.pkl").write_bytes(b"alphabet")
    (ckpt_dir / "Solubility_ESM1b_distilled_quantized.onnx").write_bytes(b"")

    with pytest.raises(NetSolPCheckpointError, match="empty \\(0-byte\\)"):
        resolve_netsolp_checkpoints(ckpt_dir, model_variant="Distilled")


def test_resolver_directory_traversal_rejection(tmp_path: Path) -> None:
    """Asset attempting directory traversal outside checkpoint dir is rejected."""
    ckpt_dir = tmp_path / "safe_dir"
    ckpt_dir.mkdir()
    outside_file = tmp_path / "outside.txt"
    outside_file.write_bytes(b"forbidden")

    with pytest.raises(NetSolPDirectoryEscapeError, match="escapes configured model directory"):
        resolve_netsolp_checkpoints(ckpt_dir, expected_assets=["../outside.txt"])


def test_resolver_symlink_escape_rejection(tmp_path: Path) -> None:
    """Symlink pointing outside configured directory is rejected."""
    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    target_file = outside_dir / "target.onnx"
    target_file.write_bytes(b"secret_data")

    ckpt_dir = tmp_path / "jail"
    ckpt_dir.mkdir()
    link_path = ckpt_dir / "escaped_link.onnx"

    try:
        os.symlink(target_file, link_path)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation not permitted or supported on this system.")

    with pytest.raises(NetSolPDirectoryEscapeError, match="escapes configured model directory"):
        resolve_netsolp_checkpoints(ckpt_dir, expected_assets=["escaped_link.onnx"])


def test_resolver_git_path_rejection(tmp_path: Path) -> None:
    """Checkpoint directory inside .git is rejected."""
    git_dir = tmp_path / ".git" / "checkpoints"
    git_dir.mkdir(parents=True)
    (git_dir / "Solubility_ESM1b_distilled_quantized.onnx").write_bytes(b"content")

    with pytest.raises(NetSolPCheckpointError, match="must not be inside .git"):
        resolve_netsolp_checkpoints(git_dir, model_variant="Distilled")


# ==============================================================================
# 5. Provenance Concurrency Safety Tests
# ==============================================================================

def test_provenance_concurrency_isolation() -> None:
    """Consecutive predictions maintain isolated, immutable provenance per result."""
    runner = MockNetSolPRunner(canned_score=0.85)
    adapter = NetSolPAdapter(runner=runner)

    res_1 = adapter.predict_with_provenance(UBIQUITIN_76)
    res_2 = adapter.predict_with_provenance(LYSOZYME_129)
    res_3 = adapter.predict_with_provenance(TRP_CAGE_20)

    hash_ubiq = hashlib.sha256(UBIQUITIN_76.encode("utf-8")).hexdigest()
    hash_lyso = hashlib.sha256(LYSOZYME_129.encode("utf-8")).hexdigest()
    hash_trp = hashlib.sha256(TRP_CAGE_20.encode("utf-8")).hexdigest()

    # Verify each result retained its own independent sequence hash
    assert res_1.provenance.sequence_sha256 == hash_ubiq
    assert res_2.provenance.sequence_sha256 == hash_lyso
    assert res_3.provenance.sequence_sha256 == hash_trp

    # Verify res_1 was not overwritten by res_2 or res_3
    assert res_1.provenance.sequence_sha256 != res_2.provenance.sequence_sha256
    assert res_2.provenance.sequence_sha256 != res_3.provenance.sequence_sha256


def test_provenance_failed_prediction_accessible() -> None:
    """Failed predictions return immutable NetSolPResult with failure metadata."""
    runner = MockNetSolPRunner(canned_score=0.80)
    adapter = NetSolPAdapter(runner=runner)

    enriched_fail = adapter.predict_with_provenance(SEQ_1023)
    assert enriched_fail.score_result.status == "failed"
    assert enriched_fail.provenance is not None
    assert enriched_fail.provenance.metadata["status"] == "failed"


# ==============================================================================
# 6. Runner Boundary and Python Guard Tests
# ==============================================================================

def test_real_runner_unavailable(monkeypatch: pytest.MonkeyPatch) -> None:
    """Real runner is strictly unavailable and never performs fake inference when unconfigured."""
    monkeypatch.delenv("NETSOLP_PYTHON", raising=False)
    monkeypatch.delenv("NETSOLP_PYTHON_EXE", raising=False)
    monkeypatch.delenv("NETSOLP_SOURCE_DIR", raising=False)
    monkeypatch.delenv("NETSOLP_CHECKPOINT_DIR", raising=False)
    real_runner = NetSolPRealRunner()
    assert real_runner.is_available is False
    assert real_runner.runner_type == "real"
    assert real_runner.is_mock is False

    with pytest.raises(NetSolPRunnerUnavailableError, match="unavailable"):
        real_runner.predict(UBIQUITIN_76)


def test_adapter_with_real_runner_fails_safely(monkeypatch: pytest.MonkeyPatch) -> None:
    """Adapter configured with real runner fails safely without claiming inference when unconfigured."""
    monkeypatch.delenv("NETSOLP_PYTHON", raising=False)
    monkeypatch.delenv("NETSOLP_PYTHON_EXE", raising=False)
    monkeypatch.delenv("NETSOLP_SOURCE_DIR", raising=False)
    monkeypatch.delenv("NETSOLP_CHECKPOINT_DIR", raising=False)
    adapter = NetSolPAdapter()  # defaults to NetSolPRealRunner
    assert adapter.runner.is_available is False

    res = adapter.predict_sequence(UBIQUITIN_76)
    assert res.status == "failed"
    assert res.raw_score is None
    assert "unavailable" in res.error_message.lower()


def test_python_313_import_safe_and_invocation_guard() -> None:
    """Importing is safe on Python 3.13; engine invocation rejects Python 3.13."""
    compat, msg = check_python_compatibility((3, 13, 0))
    assert compat is False
    assert "3.13" in msg
    assert "unsupported" in msg.lower()

    with pytest.raises(NetSolPEnvironmentError, match="unsupported"):
        enforce_python_compatibility((3, 13, 0))

    # Recommended version (3.10) passes
    compat_ok, _ = check_python_compatibility((3, 10, 8))
    assert compat_ok is True


# ==============================================================================
# 7. Host vs. Child Inference Runtime Provenance Tests (Stage 5B-2B-1B)
# ==============================================================================

class ProbedStubRunner(BaseNetSolPRunner):
    """Controlled non-inferential stub simulating a real runner with cached probe diagnostics."""

    def __init__(
        self,
        probe_success: bool = True,
        py_version: str = "3.11.13",
        ort_version: str = "1.32.0",
        canned_score: float = 0.5268315,
    ):
        self.probe_success = probe_success
        self.py_version = py_version
        self.ort_version = ort_version
        self.canned_score = canned_score

    @property
    def is_available(self) -> bool:
        return True

    @property
    def runner_type(self) -> str:
        return "real"

    @property
    def is_mock(self) -> bool:
        return False

    def probe_runtime_environment(self, timeout=None):
        if not self.probe_success:
            return False, "Simulated probe failure", {}
        return True, "Simulated probe success", {
            "py": self.py_version,
            "ort": self.ort_version,
            "torch": "2.15.0+cpu",
            "esm": "2.0.0",
            "cpu": "True",
        }

    def predict(self, sequence: str) -> Dict[str, Any]:
        return {
            "sid": "seq_test",
            "fasta": sequence,
            "predicted_solubility": self.canned_score,
            "predicted_usability": 0.812,
        }

    def predict_batch(self, sequences: list[str]) -> list[Dict[str, Any]]:
        return [
            {
                "sid": f"seq_{i}",
                "fasta": s,
                "predicted_solubility": self.canned_score,
                "predicted_usability": 0.812,
            }
            for i, s in enumerate(sequences)
        ]


def test_provenance_dataclass_host_and_inference_distinction() -> None:
    """NetSolPProvenance.create accurately distinguishes host and child inference runtimes."""
    prov = NetSolPProvenance.create(
        sequence=TRP_CAGE_20,
        host_python_version="3.13.14",
        inference_python_version="3.11.13",
        onnxruntime_version="1.32.0",
        runner_type="real",
    )
    assert prov.host_python_version == "3.13.14"
    assert prov.inference_python_version == "3.11.13"
    assert prov.onnxruntime_version == "1.32.0"
    assert prov.python_version == "3.11.13"  # effective inference version
    assert prov.runner_type == "real"

    data = prov.to_dict()
    assert data["host_python_version"] == "3.13.14"
    assert data["inference_python_version"] == "3.11.13"
    assert data["onnxruntime_version"] == "1.32.0"
    assert data["python_version"] == "3.11.13"


def test_provenance_dataclass_backward_compat_and_defaults() -> None:
    """When child runtime is not specified, python_version defaults safely to host version."""
    host_expected = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    prov = NetSolPProvenance.create(sequence=TRP_CAGE_20)
    assert prov.host_python_version == host_expected
    assert prov.inference_python_version is None
    assert prov.onnxruntime_version is None
    assert prov.python_version == host_expected


def test_mock_runner_reports_null_child_runtime() -> None:
    """Mock runner reports null inference_python_version and onnxruntime_version without fabrication."""
    host_expected = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    runner = MockNetSolPRunner(canned_score=0.75)
    adapter = NetSolPAdapter(runner=runner)

    res = adapter.predict_sequence(TRP_CAGE_20)
    assert res.provenance is not None
    prov = res.provenance
    assert prov["runner_type"] == "mock"
    assert prov["inference_python_version"] is None
    assert prov["onnxruntime_version"] is None
    assert prov["host_python_version"] == host_expected
    assert prov["python_version"] == host_expected


def test_real_runner_probed_child_runtime_capture() -> None:
    """Real runner captures verified child python and onnxruntime versions into provenance."""
    host_expected = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    runner = ProbedStubRunner(probe_success=True, py_version="3.11.13", ort_version="1.32.0")
    adapter = NetSolPAdapter(runner=runner)

    res = adapter.predict_sequence(TRP_CAGE_20)
    assert res.provenance is not None
    prov = res.provenance
    assert prov["runner_type"] == "real"
    assert prov["inference_python_version"] == "3.11.13"
    assert prov["onnxruntime_version"] == "1.32.0"
    assert prov["host_python_version"] == host_expected
    assert prov["python_version"] == "3.11.13"


def test_failed_runtime_probe_honesty_no_fabrication() -> None:
    """If runtime probe fails, child runtime fields remain None and are not fabricated."""
    host_expected = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    runner = ProbedStubRunner(probe_success=False)
    adapter = NetSolPAdapter(runner=runner)

    res = adapter.predict_sequence(TRP_CAGE_20)
    assert res.provenance is not None
    prov = res.provenance
    assert prov["inference_python_version"] is None
    assert prov["onnxruntime_version"] is None
    assert prov["host_python_version"] == host_expected
    assert prov["python_version"] == host_expected


def test_ranking_service_ignores_new_runtime_provenance_keys() -> None:
    """Ranking service IRRELEVANT_PROVENANCE_KEYS includes all runtime version fields."""
    from backend.services.ranking_service import IRRELEVANT_PROVENANCE_KEYS

    assert "python_version" in IRRELEVANT_PROVENANCE_KEYS
    assert "host_python_version" in IRRELEVANT_PROVENANCE_KEYS
    assert "inference_python_version" in IRRELEVANT_PROVENANCE_KEYS
    assert "onnxruntime_version" in IRRELEVANT_PROVENANCE_KEYS


def test_candidate_record_schema_serialization_roundtrip_with_new_provenance() -> None:
    """CandidateRecord and PropertyPredictionMetrics roundtrip new provenance fields losslessly."""
    from backend.schemas.candidate import CandidateRecord, PropertyPredictionMetrics, ModelProvenanceRecord

    prov = NetSolPProvenance.create(
        sequence=TRP_CAGE_20,
        host_python_version="3.13.14",
        inference_python_version="3.11.13",
        onnxruntime_version="1.32.0",
        runner_type="real",
    )
    cand = CandidateRecord(
        candidate_id="cand_test_prov_001",
        sequence=TRP_CAGE_20,
        sequence_length=len(TRP_CAGE_20),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        generation_provenance=[
            ModelProvenanceRecord(
                model_name="esmif1",
                generation_type="ordinary",
                raw_score=-1.25,
                generation_parameters={"temperature": 1.0},
                timestamp="2026-11-19T12:00:00Z",
            )
        ],
        property_predictions=PropertyPredictionMetrics(
            solubility_score=0.5268315,
            solubility_predictor="NetSolP:1.0.0",
            solubility_provenance=prov.to_dict(),
            is_mock=False,
        ),
    )

    json_str = cand.model_dump_json()
    restored = CandidateRecord.model_validate_json(json_str)

    assert restored.property_predictions is not None
    restored_prov = restored.property_predictions.solubility_provenance
    assert restored_prov is not None
    assert restored_prov["host_python_version"] == "3.13.14"
    assert restored_prov["inference_python_version"] == "3.11.13"
    assert restored_prov["onnxruntime_version"] == "1.32.0"
    assert restored_prov["python_version"] == "3.11.13"

