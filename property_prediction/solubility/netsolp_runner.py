"""Runner interface and implementations for NetSolP solubility prediction."""

from __future__ import annotations

from abc import ABC, abstractmethod
import csv
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
from typing import Any, Dict, List, Optional, Tuple, Union
import uuid

from property_prediction.solubility.checkpoint_resolver import (
    resolve_netsolp_checkpoints,
)
from property_prediction.solubility.exceptions import (
    NetSolPRunnerError,
    NetSolPRunnerUnavailableError,
    NetSolPResultValidationError,
    NetSolPSequenceMismatchError,
)
from property_prediction.solubility.netsolp_config import (
    DEFAULT_PROBE_TIMEOUT_SECONDS,
    NetSolPConfig,
    enforce_python_compatibility,
)


class BaseNetSolPRunner(ABC):
    """Abstract execution boundary separating adapter from external NetSolP runtime."""

    @abstractmethod
    def predict(self, sequence: str) -> Dict[str, Any]:
        """Executes inference on a single validated amino-acid sequence.

        Returns:
            Dict containing upstream output fields matching PredictionServer/predict.py:
            - 'sid': str (sequence identifier)
            - 'fasta': str (sequence string)
            - 'predicted_solubility': float
            - 'predicted_usability': Optional[float]

        Raises:
            NetSolPRunnerError: On execution failure.
        """
        pass

    @abstractmethod
    def predict_batch(self, sequences: List[str]) -> List[Dict[str, Any]]:
        """Executes inference on a batch of validated amino-acid sequences.

        Returns:
            List of row dicts, matching input sequence order 1-to-1.

        Raises:
            NetSolPRunnerError: On execution failure.
        """
        pass

    @property
    @abstractmethod
    def is_available(self) -> bool:
        """True if the runner and its external dependencies are available."""
        pass

    @property
    @abstractmethod
    def runner_type(self) -> str:
        """Identifies runner type ('mock' or 'real')."""
        pass

    @property
    def is_mock(self) -> bool:
        """True if this runner is a mock test double."""
        return self.runner_type == "mock"


class NetSolPRealRunner(BaseNetSolPRunner):
    """Real NetSolP Distilled CPU runner invoking official predict.py via subprocess.

    Executes entirely out-of-process in the isolated Python environment on CPU.
    Preserves strict dependency isolation of the primary project environment.
    """

    def __init__(self, config: Optional[NetSolPConfig] = None):
        self.config = config or NetSolPConfig()
        self._cached_runtime_probe: Optional[Tuple[bool, str, Dict[str, str]]] = None

    @property
    def runner_type(self) -> str:
        return "real"

    @property
    def is_available(self) -> bool:
        """Checks filesystem availability of external Python executable, source, and checkpoints.

        Performs fast, non-spawning filesystem checks only.
        """
        if not self.config.python_executable or not self.config.source_dir or not self.config.checkpoint_dir:
            return False

        python_path = Path(self.config.python_executable)
        if not python_path.is_file():
            return False

        source_dir = Path(self.config.source_dir)
        predict_script = source_dir / "predict.py"
        data_script = source_dir / "data.py"
        if not predict_script.is_file() or not data_script.is_file():
            return False

        try:
            resolved = resolve_netsolp_checkpoints(
                checkpoint_dir=self.config.checkpoint_dir,
                model_variant=self.config.model_variant,
                compute_hashes=False,
            )
            if not resolved or "resolved_files" not in resolved:
                return False
        except Exception:
            return False

        return True

    def probe_runtime_environment(
        self, timeout: Optional[float] = None
    ) -> Tuple[bool, str, Dict[str, str]]:
        """Lightweight diagnostic probe verifying isolated interpreter and ONNX CPU provider.

        Does not initialize an ONNX inference session or load model weights.
        Caches the probe result for subsequent calls.
        """
        if self._cached_runtime_probe is not None:
            return self._cached_runtime_probe

        if not self.is_available:
            self._cached_runtime_probe = (
                False,
                "Filesystem prerequisites not met (executable, source, or checkpoints missing).",
                {},
            )
            return self._cached_runtime_probe

        python_exe = str(self.config.python_executable)
        probe_code = (
            "import onnxruntime as ort, torch, esm, sys, platform; "
            "providers = ort.get_available_providers(); "
            "has_cpu = 'CPUExecutionProvider' in providers; "
            "print(f'py={sys.version.split()[0]}|ort={ort.__version__}|torch={torch.__version__}|"
            "esm={getattr(esm, \"__version__\", \"installed\")}|cpu={has_cpu}')"
        )

        timeout_val = (
            timeout
            if timeout is not None
            else getattr(self.config, "probe_timeout_seconds", DEFAULT_PROBE_TIMEOUT_SECONDS)
        )

        try:
            proc = subprocess.run(
                [python_exe, "-c", probe_code],
                capture_output=True,
                text=True,
                timeout=timeout_val,
                shell=False,
            )
            if proc.returncode != 0:
                self._cached_runtime_probe = (
                    False,
                    f"Runtime probe failed with exit code {proc.returncode}: {proc.stderr.strip()}",
                    {},
                )
                return self._cached_runtime_probe

            output = proc.stdout.strip()
            parts = dict(item.split("=", 1) for item in output.split("|") if "=" in item)
            has_cpu = parts.get("cpu") == "True"

            if not has_cpu:
                self._cached_runtime_probe = (
                    False,
                    "CPUExecutionProvider is not available in isolated onnxruntime.",
                    parts,
                )
                return self._cached_runtime_probe

            self._cached_runtime_probe = (True, "Runtime environment probe succeeded.", parts)
            return self._cached_runtime_probe

        except Exception as e:
            self._cached_runtime_probe = (False, f"Runtime probe exception: {str(e)}", {})
            return self._cached_runtime_probe

    def predict(self, sequence: str) -> Dict[str, Any]:
        """Executes inference on a single validated sequence."""
        batch_results = self.predict_batch([sequence])
        if not batch_results:
            raise NetSolPRunnerError("Runner returned empty result for single sequence.")
        return batch_results[0]

    def predict_batch(self, sequences: List[str]) -> List[Dict[str, Any]]:
        """Executes official predict.py on a batch of sequences in a single subprocess."""
        if not isinstance(sequences, list):
            raise NetSolPRunnerError(f"sequences must be a list of strings, got {type(sequences).__name__}.")

        if len(sequences) == 0:
            return []

        if not self.is_available:
            raise NetSolPRunnerUnavailableError(
                "NetSolP real inference runner is unavailable. "
                "Configured isolated Python executable, official source directory, or model checkpoints "
                "could not be resolved. Ensure external assets are provisioned and environment variables "
                "(NETSOLP_PYTHON, NETSOLP_SOURCE_DIR, NETSOLP_CHECKPOINT_DIR) are configured."
            )

        # Optional chunking if configured
        chunk_size = self.config.max_batch_chunk_size
        if chunk_size is not None and len(sequences) > chunk_size:
            all_results: List[Dict[str, Any]] = []
            for i in range(0, len(sequences), chunk_size):
                chunk = sequences[i : i + chunk_size]
                chunk_results = self._execute_subprocess_batch(chunk, index_offset=i)
                all_results.extend(chunk_results)
            return all_results

        return self._execute_subprocess_batch(sequences, index_offset=0)

    def _execute_subprocess_batch(
        self, sequences: List[str], index_offset: int = 0
    ) -> List[Dict[str, Any]]:
        """Executes a single predict.py subprocess in an isolated temporary directory."""
        python_exe = str(self.config.python_executable)
        source_dir = Path(self.config.source_dir).resolve()
        predict_script = source_dir / "predict.py"
        checkpoint_dir = Path(self.config.checkpoint_dir).resolve()

        # Generate unique FASTA identifiers mapped to input indices
        # Even duplicate sequences receive distinct IDs: seq_{global_idx:06d}_{uuid}
        record_id_to_idx: Dict[str, int] = {}
        idx_to_record_id: Dict[int, str] = {}
        for local_idx, seq in enumerate(sequences):
            global_idx = index_offset + local_idx
            rec_id = f"seq_{global_idx:06d}_{uuid.uuid4().hex[:8]}"
            record_id_to_idx[rec_id] = local_idx
            idx_to_record_id[local_idx] = rec_id

        # Use an isolated temporary directory outside the repository
        temp_dir = tempfile.TemporaryDirectory(prefix="netsolp_run_")
        try:
            temp_path = Path(temp_dir.name).resolve()
            fasta_path = temp_path / "input.fasta"
            csv_path = temp_path / "output.csv"

            # Write input FASTA
            with open(fasta_path, "w", encoding="utf-8") as f:
                for local_idx, seq in enumerate(sequences):
                    rec_id = idx_to_record_id[local_idx]
                    f.write(f">{rec_id}\n{seq}\n")

            # Construct subprocess argument list (shell=False)
            cmd = [
                python_exe,
                str(predict_script),
                "--FASTA_PATH",
                str(fasta_path),
                "--OUTPUT_PATH",
                str(csv_path),
                "--MODELS_PATH",
                str(checkpoint_dir),
                "--MODEL_TYPE",
                self.config.model_variant,
                "--PREDICTION_TYPE",
                self.config.prediction_type,
            ]
            if self.config.num_threads is not None:
                cmd.extend(["--NUM_THREADS", str(self.config.num_threads)])

            # Dynamic timeout scaling
            timeout = self.config.timeout_seconds + (1.5 * len(sequences))

            try:
                proc = subprocess.run(
                    cmd,
                    cwd=str(source_dir),
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    shell=False,
                )
            except subprocess.TimeoutExpired as te:
                raise NetSolPRunnerError(
                    f"NetSolP prediction subprocess timed out after {timeout:.1f} seconds "
                    f"for batch of {len(sequences)} sequences."
                ) from te
            except Exception as e:
                raise NetSolPRunnerError(f"Failed to invoke NetSolP subprocess: {str(e)}") from e

            if proc.returncode != 0:
                stderr_clean = proc.stderr.strip() if proc.stderr else proc.stdout.strip()
                raise NetSolPRunnerError(
                    f"NetSolP subprocess exited with non-zero code {proc.returncode}. Stderr: {stderr_clean}"
                )

            if not csv_path.exists() or csv_path.stat().st_size == 0:
                raise NetSolPRunnerError(
                    "NetSolP subprocess completed with exit code 0 but generated no output CSV file."
                )

            # Parse and validate output CSV
            results_by_idx: Dict[int, Dict[str, Any]] = {}
            with open(csv_path, "r", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                rows = list(reader)

            if len(rows) != len(sequences):
                raise NetSolPResultValidationError(
                    f"NetSolP output row count mismatch: submitted {len(sequences)} sequences, "
                    f"but upstream output CSV contains {len(rows)} rows."
                )

            seen_sids: set[str] = set()
            for row in rows:
                sid = row.get("sid")
                if not sid:
                    raise NetSolPResultValidationError("Upstream CSV row is missing 'sid' column.")

                if sid in seen_sids:
                    raise NetSolPResultValidationError(f"Duplicate 'sid' detected in upstream CSV output: '{sid}'.")
                seen_sids.add(sid)

                if sid not in record_id_to_idx:
                    raise NetSolPResultValidationError(
                        f"Unexpected 'sid' in upstream CSV: '{sid}' does not match any submitted sequence identifier."
                    )

                local_idx = record_id_to_idx[sid]
                expected_seq = sequences[local_idx]
                returned_seq = row.get("fasta") or row.get("sequence")

                if returned_seq != expected_seq:
                    raise NetSolPSequenceMismatchError(
                        f"Returned sequence in row '{sid}' does not match submitted sequence."
                    )

                # Parse numeric fields from CSV string representations
                parsed_row: Dict[str, Any] = dict(row)
                if "predicted_solubility" in parsed_row:
                    try:
                        parsed_row["predicted_solubility"] = float(parsed_row["predicted_solubility"])
                    except (ValueError, TypeError):
                        pass
                if "predicted_usability" in parsed_row:
                    try:
                        parsed_row["predicted_usability"] = float(parsed_row["predicted_usability"])
                    except (ValueError, TypeError):
                        pass

                results_by_idx[local_idx] = parsed_row

            # Order results matching original input sequence order 1-to-1
            ordered_results: List[Dict[str, Any]] = []
            for local_idx in range(len(sequences)):
                if local_idx not in results_by_idx:
                    raise NetSolPResultValidationError(
                        f"Missing prediction row for submitted sequence index {local_idx}."
                    )
                ordered_results.append(results_by_idx[local_idx])

            return ordered_results

        finally:
            # Guaranteed cleanup of temporary directory outside repository
            try:
                temp_dir.cleanup()
            except Exception:
                pass


class MockNetSolPRunner(BaseNetSolPRunner):
    """Mock NetSolP runner for unit testing and offline pipeline validation.

    Provides deterministic outputs conforming to the upstream PredictionServer/predict.py output contract.
    """

    def __init__(
        self,
        canned_score: Optional[float] = 0.75,
        should_fail: bool = False,
        failure_message: str = "Simulated mock runner failure",
        auxiliary_usability: Optional[float] = None,
        non_finite_score: Optional[float] = None,
        out_of_range_score: Optional[float] = None,
        missing_solubility_field: bool = False,
        return_sequence: Optional[str] = None,
        return_sid: Optional[str] = "seq_001",
        alias_score_key: Optional[str] = None,
        omit_sequence_mapping: bool = False,
    ):
        self.canned_score = canned_score
        self.should_fail = should_fail
        self.failure_message = failure_message
        self.auxiliary_usability = auxiliary_usability
        self.non_finite_score = non_finite_score
        self.out_of_range_score = out_of_range_score
        self.missing_solubility_field = missing_solubility_field
        self.return_sequence = return_sequence
        self.return_sid = return_sid
        self.alias_score_key = alias_score_key
        self.omit_sequence_mapping = omit_sequence_mapping

    @property
    def is_available(self) -> bool:
        return True

    @property
    def runner_type(self) -> str:
        return "mock"

    def predict(self, sequence: str) -> Dict[str, Any]:
        if self.should_fail:
            raise NetSolPRunnerError(self.failure_message)

        seq_to_return = self.return_sequence if self.return_sequence is not None else sequence
        seq_hash = hashlib.sha256(seq_to_return.encode("utf-8")).hexdigest()

        result: Dict[str, Any] = {}

        # Upstream CSV fields: sid, fasta (and sequence hash)
        if not self.omit_sequence_mapping:
            result["sid"] = self.return_sid or "seq_001"
            result["fasta"] = seq_to_return
            result["sequence"] = seq_to_return
            result["sequence_sha256"] = seq_hash

        if self.auxiliary_usability is not None:
            result["predicted_usability"] = self.auxiliary_usability

        # Score handling
        if self.missing_solubility_field:
            return result

        score_val = self.canned_score
        if self.non_finite_score is not None:
            score_val = self.non_finite_score
        elif self.out_of_range_score is not None:
            score_val = self.out_of_range_score

        if self.alias_score_key:
            result[self.alias_score_key] = score_val
        else:
            result["predicted_solubility"] = score_val

        return result

    def predict_batch(self, sequences: List[str]) -> List[Dict[str, Any]]:
        """Mock implementation of predict_batch evaluating sequences in order."""
        if not isinstance(sequences, list):
            raise NetSolPRunnerError(f"sequences must be a list of strings, got {type(sequences).__name__}.")

        results: List[Dict[str, Any]] = []
        for idx, seq in enumerate(sequences):
            # Generate distinct default sids per index if return_sid is not overridden
            orig_sid = self.return_sid
            if self.return_sid == "seq_001":
                self.return_sid = f"seq_{idx:03d}"
            try:
                res = self.predict(seq)
                results.append(res)
            finally:
                self.return_sid = orig_sid

        return results
