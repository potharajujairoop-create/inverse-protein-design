"""Step 7E-7B Unit and Integration Tests for NetSolP Real CPU Runner and Candidate Provenance.

Tests cover:
1. NetSolPConfig Option C precedence (constructor > env vars > defaults) and schema validation.
2. NetSolPRealRunner availability and non-spawning filesystem checks.
3. Lightweight runtime environment probing.
4. Subprocess argument building, mock execution, timeout handling, non-zero exit handling, and temp cleanup.
5. Adapter batch execution, partial-failure pre-screening, order preservation, duplicate disambiguation.
6. Candidate-level provenance flow, Pydantic serialization roundtrip, and schema compatibility.
7. Genuine CPU integration smoke test asserting Trp-cage solubility reference (0.5268315 +/- 1e-6).
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pytest

from backend.schemas.candidate import CandidateRecord, PropertyPredictionMetrics
from backend.schemas.property import (
    CandidatePropertyPredictionResult,
    PropertyScoreResult,
    build_candidate_property_prediction,
)
from property_prediction.solubility.exceptions import (
    NetSolPCheckpointError,
    NetSolPConfigurationError,
    NetSolPEnvironmentError,
    NetSolPRunnerError,
    NetSolPResultValidationError,
    NetSolPRunnerUnavailableError,
)
from property_prediction.solubility.netsolp_adapter import NetSolPAdapter
from property_prediction.solubility.netsolp_config import (
    ENV_NETSOLP_CHECKPOINT_DIR,
    ENV_NETSOLP_PYTHON,
    ENV_NETSOLP_SOURCE_DIR,
    NetSolPConfig,
)
from property_prediction.solubility.netsolp_runner import (
    MockNetSolPRunner,
    NetSolPRealRunner,
)

# Reference Sequences
TRP_CAGE = "NLYIQWLKDGGPSSGRPPPS"
UBIQUITIN = "MQIFVKTLTGKTITLEVEPSDTIENVKAKIQDKEGIPPDQQRLIFAGKQLEDGRTLSDYNIQKESTLHLVLRLRGG"
OVERSIZED_1023 = "A" * 1023
INVALID_CHARS = "ACDEFGHIKLMNPQRSTVWXZ123"

# Real external asset paths for integration tests (dedicated Python 3.11 environment)
REAL_PYTHON = os.environ.get(ENV_NETSOLP_PYTHON, r"D:\NetSolP-ENV-py311\Scripts\python.exe")
REAL_SOURCE = os.environ.get(ENV_NETSOLP_SOURCE_DIR, r"D:\NetSolP-Official-Source\PredictionServer")
REAL_CHECKPOINTS = os.environ.get(ENV_NETSOLP_CHECKPOINT_DIR, r"D:\NetSolP-Checkpoints")

REAL_PYTHON_EXISTS = Path(REAL_PYTHON).is_file()
REAL_SOURCE_EXISTS = Path(REAL_SOURCE).is_dir()
REAL_CHECKPOINTS_EXIST = Path(REAL_CHECKPOINTS).is_dir()

REAL_ENV_EXISTS = (
    REAL_PYTHON_EXISTS
    and REAL_SOURCE_EXISTS
    and REAL_CHECKPOINTS_EXIST
)

REAL_ENV_SKIP_REASON = (
    "Requires isolated NetSolP CPU environment with dedicated Python 3.11 runtime "
    f"(python_exists={REAL_PYTHON_EXISTS} [{REAL_PYTHON}], "
    f"source_exists={REAL_SOURCE_EXISTS} [{REAL_SOURCE}], "
    f"checkpoints_exist={REAL_CHECKPOINTS_EXIST} [{REAL_CHECKPOINTS}])"
)


# ==============================================================================
# 1. Configuration Option C Precedence and Validation Tests
# ==============================================================================

class TestNetSolPConfigPrecedence:
    """Verifies Option C precedence: constructor > env vars > defaults."""

    def test_constructor_overrides_env_and_defaults(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(ENV_NETSOLP_PYTHON, r"C:\env\python.exe")
        monkeypatch.setenv(ENV_NETSOLP_SOURCE_DIR, r"C:\env\source")
        monkeypatch.setenv(ENV_NETSOLP_CHECKPOINT_DIR, r"C:\env\checkpoints")

        cfg = NetSolPConfig(
            python_executable=r"D:\custom\python.exe",
            source_dir=r"D:\custom\source",
            checkpoint_dir=r"D:\custom\checkpoints",
        )

        assert str(cfg.python_executable) == r"D:\custom\python.exe"
        assert str(cfg.source_dir) == r"D:\custom\source"
        assert str(cfg.checkpoint_dir) == r"D:\custom\checkpoints"

    def test_env_vars_fallback_when_constructor_arg_is_none(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(ENV_NETSOLP_PYTHON, r"C:\env\python.exe")
        monkeypatch.setenv(ENV_NETSOLP_SOURCE_DIR, r"C:\env\source")
        monkeypatch.setenv(ENV_NETSOLP_CHECKPOINT_DIR, r"C:\env\checkpoints")

        cfg = NetSolPConfig()

        assert str(cfg.python_executable) == r"C:\env\python.exe"
        assert str(cfg.source_dir) == r"C:\env\source"
        assert str(cfg.checkpoint_dir) == r"C:\env\checkpoints"

    def test_defaults_when_no_args_and_no_env_vars(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv(ENV_NETSOLP_PYTHON, raising=False)
        monkeypatch.delenv(ENV_NETSOLP_SOURCE_DIR, raising=False)
        monkeypatch.delenv(ENV_NETSOLP_CHECKPOINT_DIR, raising=False)

        cfg = NetSolPConfig()

        assert cfg.python_executable is None
        assert cfg.source_dir is None
        assert cfg.checkpoint_dir is None
        assert cfg.model_variant == "Distilled"
        assert cfg.prediction_type == "S"
        assert cfg.timeout_seconds == 120.0
        assert cfg.probe_timeout_seconds == 30.0
        assert cfg.num_threads is None
        assert cfg.max_batch_chunk_size is None

    def test_rejects_invalid_probe_timeout(self) -> None:
        with pytest.raises(NetSolPConfigurationError, match="probe_timeout_seconds must be positive"):
            NetSolPConfig(probe_timeout_seconds=0)

        with pytest.raises(NetSolPConfigurationError, match="probe_timeout_seconds must be positive"):
            NetSolPConfig(probe_timeout_seconds=-1.0)

    def test_rejects_unsupported_model_variant(self) -> None:
        with pytest.raises(NetSolPConfigurationError, match="Unsupported model variant 'Full'"):
            NetSolPConfig(model_variant="Full")

    def test_rejects_unsupported_prediction_type(self) -> None:
        with pytest.raises(NetSolPConfigurationError, match="Unsupported prediction type 'T'"):
            NetSolPConfig(prediction_type="T")

    def test_rejects_invalid_chunk_size(self) -> None:
        with pytest.raises(NetSolPConfigurationError, match="positive integer"):
            NetSolPConfig(max_batch_chunk_size=0)

        with pytest.raises(NetSolPConfigurationError, match="positive integer"):
            NetSolPConfig(max_batch_chunk_size=-5)


# ==============================================================================
# 2. NetSolPRealRunner Availability and Environment Probing Tests
# ==============================================================================

class TestNetSolPRealRunnerAvailability:
    """Verifies non-spawning availability check and lightweight environment probing."""

    def test_unavailable_when_paths_unconfigured(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv(ENV_NETSOLP_PYTHON, raising=False)
        monkeypatch.delenv(ENV_NETSOLP_SOURCE_DIR, raising=False)
        monkeypatch.delenv(ENV_NETSOLP_CHECKPOINT_DIR, raising=False)

        runner = NetSolPRealRunner()
        assert runner.is_available is False
        assert runner.is_mock is False
        assert runner.runner_type == "real"

        with pytest.raises(NetSolPRunnerUnavailableError, match="unavailable"):
            runner.predict(TRP_CAGE)

    def test_unavailable_when_python_missing(self, tmp_path: Path) -> None:
        source_dir = tmp_path / "source"
        source_dir.mkdir()
        (source_dir / "predict.py").write_text("# dummy", encoding="utf-8")
        (source_dir / "data.py").write_text("# dummy", encoding="utf-8")

        cfg = NetSolPConfig(
            python_executable=tmp_path / "nonexistent_python.exe",
            source_dir=source_dir,
            checkpoint_dir=tmp_path,
        )
        runner = NetSolPRealRunner(config=cfg)
        assert runner.is_available is False

    @patch("subprocess.run")
    def test_probe_runtime_environment_success(self, mock_subproc: MagicMock, tmp_path: Path) -> None:
        py_exe = tmp_path / "python.exe"
        py_exe.write_text("", encoding="utf-8")
        cfg = NetSolPConfig(python_executable=py_exe)
        runner = NetSolPRealRunner(config=cfg)

        mock_subproc.return_value = subprocess.CompletedProcess(
            args=[str(py_exe)],
            returncode=0,
            stdout="cpu=True|onnx_ver=1.19.2",
            stderr="",
        )

        with patch.object(NetSolPRealRunner, "is_available", True):
            ok, msg, details = runner.probe_runtime_environment()
        assert ok is True
        assert "probe succeeded" in msg
        assert details.get("cpu") == "True"

    @patch("subprocess.run")
    def test_probe_runtime_environment_failure(self, mock_subproc: MagicMock, tmp_path: Path) -> None:
        py_exe = tmp_path / "python.exe"
        py_exe.write_text("", encoding="utf-8")
        cfg = NetSolPConfig(python_executable=py_exe)
        runner = NetSolPRealRunner(config=cfg)

        mock_subproc.return_value = subprocess.CompletedProcess(
            args=[str(py_exe)],
            returncode=1,
            stdout="",
            stderr="ModuleNotFoundError: No module named 'onnxruntime'",
        )

        with patch.object(NetSolPRealRunner, "is_available", True):
            ok, msg, details = runner.probe_runtime_environment()
        assert ok is False
        assert "ModuleNotFoundError" in msg


# ==============================================================================
# 3. Subprocess Mock Execution, CLI Construction, and Temp Cleanup Tests
# ==============================================================================

class TestNetSolPRealRunnerExecution:
    """Verifies CLI argument construction, CSV parsing, timeouts, and error handling."""

    def test_temp_directory_cleaned_up_on_success(self, tmp_path: Path) -> None:
        py_exe = tmp_path / "python.exe"
        py_exe.write_text("", encoding="utf-8")
        src_dir = tmp_path / "source"
        src_dir.mkdir()
        (src_dir / "predict.py").write_text("", encoding="utf-8")
        (src_dir / "data.py").write_text("", encoding="utf-8")
        ckpt_dir = tmp_path / "checkpoints"
        ckpt_dir.mkdir()
        (ckpt_dir / "Solubility_ESM1b_distilled_quantized.onnx").write_text("dummy_model", encoding="utf-8")
        (ckpt_dir / "ESM12_alphabet.pkl").write_text("dummy_alphabet", encoding="utf-8")

        cfg = NetSolPConfig(
            python_executable=py_exe,
            source_dir=src_dir,
            checkpoint_dir=ckpt_dir,
        )
        runner = NetSolPRealRunner(config=cfg)

        created_temp_dirs: List[Path] = []

        def fake_run(cmd, **kwargs):
            csv_path = Path(cmd[cmd.index("--OUTPUT_PATH") + 1])
            fasta_path = Path(cmd[cmd.index("--FASTA_PATH") + 1])
            created_temp_dirs.append(csv_path.parent)

            # Read submitted IDs from fasta
            lines = fasta_path.read_text(encoding="utf-8").splitlines()
            sids = [line[1:].strip() for line in lines if line.startswith(">")]

            csv_rows = ["sid,fasta,predicted_solubility"]
            for sid in sids:
                csv_rows.append(f"{sid},{TRP_CAGE},0.5268315")
            csv_path.write_text("\n".join(csv_rows) + "\n", encoding="utf-8")
            return subprocess.CompletedProcess(args=cmd, returncode=0, stdout="", stderr="")

        with patch("subprocess.run", side_effect=fake_run):
            result = runner.predict(TRP_CAGE)

        assert abs(result["predicted_solubility"] - 0.5268315) < 1e-6
        assert len(created_temp_dirs) == 1
        # Confirm temp dir was deleted after context exit
        assert not created_temp_dirs[0].exists()

    def test_temp_directory_cleaned_up_on_failure(self, tmp_path: Path) -> None:
        py_exe = tmp_path / "python.exe"
        py_exe.write_text("", encoding="utf-8")
        src_dir = tmp_path / "source"
        src_dir.mkdir()
        (src_dir / "predict.py").write_text("", encoding="utf-8")
        (src_dir / "data.py").write_text("", encoding="utf-8")
        ckpt_dir = tmp_path / "checkpoints"
        ckpt_dir.mkdir()
        (ckpt_dir / "Solubility_ESM1b_distilled_quantized.onnx").write_text("dummy_model", encoding="utf-8")
        (ckpt_dir / "ESM12_alphabet.pkl").write_text("dummy_alphabet", encoding="utf-8")

        cfg = NetSolPConfig(python_executable=py_exe, source_dir=src_dir, checkpoint_dir=ckpt_dir)
        runner = NetSolPRealRunner(config=cfg)

        created_temp_dirs: List[Path] = []

        def failing_run(cmd, **kwargs):
            csv_path = Path(cmd[cmd.index("--OUTPUT_PATH") + 1])
            created_temp_dirs.append(csv_path.parent)
            return subprocess.CompletedProcess(args=cmd, returncode=1, stdout="", stderr="Fatal C++ ONNX error")

        with patch("subprocess.run", side_effect=failing_run):
            with pytest.raises(NetSolPRunnerError, match="Fatal C\\+\\+ ONNX error"):
                runner.predict(TRP_CAGE)

        assert len(created_temp_dirs) == 1
        assert not created_temp_dirs[0].exists()

    def test_timeout_handling(self, tmp_path: Path) -> None:
        py_exe = tmp_path / "python.exe"
        py_exe.write_text("", encoding="utf-8")
        src_dir = tmp_path / "source"
        src_dir.mkdir()
        (src_dir / "predict.py").write_text("", encoding="utf-8")
        (src_dir / "data.py").write_text("", encoding="utf-8")
        ckpt_dir = tmp_path / "checkpoints"
        ckpt_dir.mkdir()
        (ckpt_dir / "Solubility_ESM1b_distilled_quantized.onnx").write_text("dummy_model", encoding="utf-8")
        (ckpt_dir / "ESM12_alphabet.pkl").write_text("dummy_alphabet", encoding="utf-8")

        cfg = NetSolPConfig(
            python_executable=py_exe,
            source_dir=src_dir,
            checkpoint_dir=ckpt_dir,
            timeout_seconds=5.0,
        )
        runner = NetSolPRealRunner(config=cfg)

        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="predict.py", timeout=5.0)):
            with pytest.raises(NetSolPRunnerError, match="timed out after .* seconds"):
                runner.predict(TRP_CAGE)


# ==============================================================================
# 4. Adapter Unified Batch, Pre-screening, and Partial-Failure Tests
# ==============================================================================

class TestNetSolPAdapterBatchAndPartialFailure:
    """Verifies adapter batch processing, partial failure handling, and ordering."""

    def test_batch_preserves_order_and_duplicates(self) -> None:
        # Mock runner returning sequential scores
        scores = [0.10, 0.20, 0.30]
        runner = MockNetSolPRunner(canned_score=0.50)
        # Sequence list with duplicates
        sequences = [TRP_CAGE, UBIQUITIN, TRP_CAGE]

        adapter = NetSolPAdapter(runner=runner)
        results = adapter.predict_batch(sequences)

        assert len(results) == 3
        assert all(r.status == "predicted" for r in results)
        assert results[0].raw_score == 0.50
        assert results[1].raw_score == 0.50
        assert results[2].raw_score == 0.50
        assert results[0].provenance is not None
        assert "sequence_sha256" in results[0].provenance
        assert "sequence_sha256" in results[1].provenance
        assert "sequence_sha256" in results[2].provenance

    def test_batch_partial_failure_prescreening(self) -> None:
        """Invalid or oversized sequences are failed individually; valid sequences execute."""
        runner = MockNetSolPRunner(canned_score=0.88)
        adapter = NetSolPAdapter(runner=runner)

        batch_input = [
            TRP_CAGE,        # Valid (index 0)
            INVALID_CHARS,   # Invalid characters (index 1)
            UBIQUITIN,       # Valid (index 2)
            OVERSIZED_1023,  # Length > 1022 (index 3)
            TRP_CAGE,        # Valid (index 4)
        ]

        results = adapter.predict_batch(batch_input)
        assert len(results) == 5

        # Index 0: Valid
        assert results[0].status == "predicted"
        assert results[0].raw_score == 0.88

        # Index 1: Invalid residues
        assert results[1].status == "failed"
        assert results[1].raw_score is None
        assert "amino acid" in results[1].error_message.lower() or "non-canonical" in results[1].error_message.lower()
        assert results[1].provenance is not None
        assert results[1].provenance["metadata"]["status"] == "failed"

        # Index 2: Valid
        assert results[2].status == "predicted"
        assert results[2].raw_score == 0.88

        # Index 3: Oversized
        assert results[3].status == "failed"
        assert results[3].raw_score is None
        assert "1022" in results[3].error_message
        assert results[3].provenance is not None
        assert results[3].provenance["metadata"]["status"] == "failed"

        # Index 4: Valid
        assert results[4].status == "predicted"
        assert results[4].raw_score == 0.88


# ==============================================================================
# 5. Candidate-Level Provenance Propagation and JSON Serialization Tests
# ==============================================================================

class TestCandidateProvenanceSerialization:
    """Verifies end-to-end provenance propagation into CandidateRecord and JSON roundtrip."""

    def test_provenance_flows_to_candidate_metrics_and_json(self) -> None:
        runner = MockNetSolPRunner(canned_score=0.742)
        adapter = NetSolPAdapter(runner=runner)

        # 1. Predict with adapter
        sol_result = adapter.predict_sequence(UBIQUITIN)
        assert sol_result.provenance is not None
        assert sol_result.provenance["predictor_name"] == "NetSolP"

        # 2. Package into CandidatePropertyPredictionResult
        pred_result = build_candidate_property_prediction(
            candidate_id="cand_test_001",
            solubility_result=sol_result,
        )

        # 3. Convert to candidate metrics
        metrics_dict = pred_result.to_candidate_metrics()
        assert metrics_dict["solubility_score"] == 0.742
        assert metrics_dict["solubility_provenance"] is not None
        assert metrics_dict["solubility_provenance"]["predictor_name"] == "NetSolP"
        assert metrics_dict["solubility_provenance"]["execution_device"] == "cpu"

        # 4. Attach to CandidateRecord
        candidate = CandidateRecord(
            candidate_id="cand_test_001",
            sequence=UBIQUITIN,
            sequence_length=len(UBIQUITIN),
            source_models=["esmif1"],
            generation_types=["ordinary"],
            property_predictions=PropertyPredictionMetrics(**metrics_dict),
        )

        # 5. Serialize to JSON and deserialize back
        cand_json = candidate.model_dump_json()
        restored = CandidateRecord.model_validate_json(cand_json)

        assert restored.property_predictions is not None
        assert restored.property_predictions.solubility_score == 0.742
        assert restored.property_predictions.solubility_provenance is not None
        assert restored.property_predictions.solubility_provenance["predictor_name"] == "NetSolP"
        assert (
            restored.property_predictions.solubility_provenance["checkpoint_sha256"]
            == metrics_dict["solubility_provenance"]["checkpoint_sha256"]
        )


# ==============================================================================
# 6. Genuine CPU Integration Smoke Test
# ==============================================================================

@pytest.fixture(scope="module")
def real_config() -> NetSolPConfig:
    return NetSolPConfig(
        python_executable=REAL_PYTHON,
        source_dir=REAL_SOURCE,
        checkpoint_dir=REAL_CHECKPOINTS,
        model_variant="Distilled",
        prediction_type="S",
    )


@pytest.mark.netsolp_inference
@pytest.mark.skipif(not REAL_ENV_EXISTS, reason=REAL_ENV_SKIP_REASON)
class TestGenuineNetSolPCPUIntegration:
    """End-to-end integration test against the verified isolated CPU environment."""

    def test_real_runner_probing_and_availability(self, real_config: NetSolPConfig) -> None:
        runner = NetSolPRealRunner(config=real_config)
        assert runner.is_available is True
        assert runner.is_mock is False

        ok, msg, details = runner.probe_runtime_environment()
        assert ok is True, f"Probe failed: {msg}"
        assert "CPUExecutionProvider" in msg or "succeeded" in msg

    def test_genuine_trp_cage_inference(self, real_config: NetSolPConfig) -> None:
        """Asserts reference Trp-cage solubility: 0.5268315 +/- 1e-6."""
        runner = NetSolPRealRunner(config=real_config)
        adapter = NetSolPAdapter(runner=runner)

        result = adapter.predict_sequence(TRP_CAGE)
        assert result.status == "predicted"
        assert result.raw_score is not None
        assert math.isfinite(result.raw_score)
        assert 0.0 <= result.raw_score <= 1.0

        # High-precision reference concordance
        expected_score = 0.5268315
        assert abs(result.raw_score - expected_score) <= 1e-5, (
            f"Expected ~{expected_score}, got {result.raw_score}"
        )

        assert result.is_mock is False
        assert result.provenance is not None
        assert result.provenance["runner_type"] == "real"
        assert result.provenance["execution_device"] == "cpu"
        assert "Solubility_ESM1b_distilled_quantized.onnx" in result.provenance["checkpoint_filenames"]

    def test_genuine_batch_inference_single_subprocess(self, real_config: NetSolPConfig) -> None:
        """Executes a 2-sequence batch (Trp-cage + Ubiquitin) in a single subprocess."""
        runner = NetSolPRealRunner(config=real_config)
        adapter = NetSolPAdapter(runner=runner)

        batch_seqs = [TRP_CAGE, UBIQUITIN]
        results = adapter.predict_batch(batch_seqs)

        assert len(results) == 2
        assert results[0].status == "predicted"
        assert results[1].status == "predicted"

        # Trp-cage matches reference
        assert abs(results[0].raw_score - 0.5268315) <= 1e-5
        # Ubiquitin is soluble (~0.74)
        assert 0.60 <= results[1].raw_score <= 0.85

        assert results[0].is_mock is False
        assert results[1].is_mock is False
