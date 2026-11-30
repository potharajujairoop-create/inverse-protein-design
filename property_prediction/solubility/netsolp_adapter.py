"""NetSolP adapter implementing BasePropertyPredictor for protein solubility prediction."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import math
import sys
from typing import Any, Dict, List, Optional, Tuple, Union

from backend.schemas.property import (
    PropertyScoreResult,
    PredictionType,
    MethodCategory,
)
from property_prediction.base import BasePropertyPredictor, InvalidSequenceError
from property_prediction.solubility.checkpoint_resolver import (
    resolve_netsolp_checkpoints,
)
from property_prediction.solubility.exceptions import (
    NetSolPResultValidationError,
    NetSolPRunnerUnavailableError,
    NetSolPEnvironmentError,
    NetSolPSequenceLengthError,
    NetSolPSequenceMismatchError,
    NetSolPError,
)
from property_prediction.solubility.netsolp_config import (
    NetSolPConfig,
    MAX_SEQUENCE_LENGTH,
)
from property_prediction.solubility.netsolp_runner import (
    BaseNetSolPRunner,
    NetSolPRealRunner,
)
from property_prediction.solubility.provenance import NetSolPProvenance


@dataclass(frozen=True)
class NetSolPResult:
    """Immutable, thread-safe result combining standard PropertyScoreResult and NetSolPProvenance.

    Provides downstream callers with authoritative per-prediction provenance, asset hashes,
    and optional auxiliary usability scores without modifying the shared BasePropertyPredictor contract.
    """

    score_result: PropertyScoreResult
    provenance: NetSolPProvenance
    auxiliary_usability: Optional[float] = None


def parse_upstream_prediction_output(
    raw_result: Union[Dict[str, Any], List[Dict[str, Any]]],
    submitted_sequence: str,
    allow_mock_aliases: bool = False,
) -> Tuple[float, Optional[float]]:
    """Parses and validates prediction output against the upstream NetSolP CSV contract.

    Verified upstream contract (PredictionServer/predict.py):
    - Columns: 'sid', 'fasta', 'predicted_solubility', 'predicted_usability' (optional)

    Rejection behavior:
    1. Duplicate 'sid' identifiers across multi-row output.
    2. Duplicate sequence mappings across multi-row output.
    3. Multiple output rows for a single submitted sequence.
    4. Missing sequence identifiers ('sid') on genuine outputs.
    5. Missing sequence values ('fasta' or 'sequence').
    6. Returned sequence identity mismatch against submitted sequence.
    7. Generic score aliases ('solubility', 'raw_score') on genuine outputs.

    Args:
        raw_result: Output dictionary or list of row dictionaries produced by runner.
        submitted_sequence: Canonical sequence string that was sent to the runner.
        allow_mock_aliases: If True, permits generic score keys ('solubility', 'raw_score')
                            for mock test doubles only.

    Returns:
        Tuple of (solubility_score: float, auxiliary_usability: Optional[float]).

    Raises:
        NetSolPResultValidationError: If required fields are missing, non-finite, out-of-range,
                                      duplicate/multiple rows occur, or generic aliases are passed.
        NetSolPSequenceMismatchError: If returned sequence mapping is missing or mismatches input.
    """
    row_dict: Dict[str, Any]

    # Handle multi-row list output
    if isinstance(raw_result, list):
        if len(raw_result) == 0:
            raise NetSolPResultValidationError("Runner output is empty; no prediction rows found.")

        if len(raw_result) > 1:
            # Check for duplicate sids
            sids = [r.get("sid") for r in raw_result if isinstance(r, dict) and r.get("sid")]
            if len(sids) != len(set(sids)):
                raise NetSolPResultValidationError("Duplicate 'sid' identifiers detected in runner output rows.")

            # Check for duplicate sequence mappings
            seqs = [r.get("fasta") or r.get("sequence") for r in raw_result if isinstance(r, dict)]
            if len(seqs) != len(set(seqs)):
                raise NetSolPSequenceMismatchError("Duplicate sequence mappings detected in runner output rows.")

            # Multiple rows for a single sequence
            raise NetSolPResultValidationError("Multiple output rows returned for a single submitted sequence.")

        row_dict = raw_result[0]
    elif isinstance(raw_result, dict):
        row_dict = raw_result
    else:
        raise NetSolPResultValidationError(
            f"Runner output must be a dict or single-row list of dicts, got {type(raw_result).__name__}."
        )

    # Step 1: Sequence identifier verification ('sid')
    if not allow_mock_aliases:
        sid = row_dict.get("sid")
        if sid is None or (isinstance(sid, str) and not sid.strip()):
            raise NetSolPSequenceMismatchError("Runner output missing sequence identifier ('sid').")

    # Step 2: Sequence value mapping verification ('fasta' / 'sequence')
    returned_seq = row_dict.get("fasta")
    if returned_seq is None:
        returned_seq = row_dict.get("sequence")

    if returned_seq is None or (isinstance(returned_seq, str) and not returned_seq.strip()):
        raise NetSolPSequenceMismatchError(
            "Runner output missing sequence mapping ('fasta' or 'sequence' field)."
        )

    if returned_seq != submitted_sequence:
        raise NetSolPSequenceMismatchError(
            f"Sequence identity mismatch: submitted sequence ({len(submitted_sequence)} aa) "
            f"does not match runner returned sequence ({len(returned_seq)} aa)."
        )

    input_sha256 = hashlib.sha256(submitted_sequence.encode("utf-8")).hexdigest()
    if "sequence_sha256" in row_dict and row_dict["sequence_sha256"] != input_sha256:
        raise NetSolPSequenceMismatchError(
            f"Sequence hash mismatch: submitted hash {input_sha256} "
            f"does not match runner returned hash {row_dict['sequence_sha256']}."
        )

    # Step 3: Extract solubility score
    raw_score = row_dict.get("predicted_solubility")

    if raw_score is None:
        if allow_mock_aliases:
            raw_score = row_dict.get("solubility")
            if raw_score is None:
                raw_score = row_dict.get("raw_score")

        if raw_score is None:
            if "solubility" in row_dict or "raw_score" in row_dict:
                raise NetSolPResultValidationError(
                    "Generic score alias ('solubility' / 'raw_score') is rejected; "
                    "genuine NetSolP output strictly requires 'predicted_solubility'."
                )
            if "predicted_usability" in row_dict or "usability" in row_dict:
                raise NetSolPResultValidationError(
                    "Runner returned usability score but is missing 'predicted_solubility'. "
                    "Usability cannot be silently converted to solubility."
                )
            raise NetSolPResultValidationError(
                "Runner result missing required 'predicted_solubility' field."
            )

    if isinstance(raw_score, str):
        try:
            raw_score = float(raw_score)
        except ValueError:
            raise NetSolPResultValidationError(
                f"Prediction score string '{raw_score}' could not be parsed as float."
            )
    elif not isinstance(raw_score, (int, float)):
        raise NetSolPResultValidationError(
            f"Prediction score must be numeric float/int, got {type(raw_score).__name__}."
        )

    raw_score = float(raw_score)

    if math.isnan(raw_score) or math.isinf(raw_score):
        raise NetSolPResultValidationError(
            f"Prediction score must be finite; got {raw_score}."
        )

    if raw_score < 0.0 or raw_score > 1.0:
        raise NetSolPResultValidationError(
            f"NetSolP solubility score must be in range [0.0, 1.0]; got {raw_score}."
        )

    # Step 4: Extract auxiliary usability score if present
    auxiliary_usability = row_dict.get("predicted_usability")
    if auxiliary_usability is None and allow_mock_aliases:
        auxiliary_usability = row_dict.get("usability")

    if auxiliary_usability is not None:
        if isinstance(auxiliary_usability, (int, float)) and not (math.isnan(auxiliary_usability) or math.isinf(auxiliary_usability)):
            auxiliary_usability = float(auxiliary_usability)
        else:
            auxiliary_usability = None

    return raw_score, auxiliary_usability


class NetSolPAdapter(BasePropertyPredictor):
    """Adapter for NetSolP protein solubility prediction in E. coli.

    Implements the BasePropertyPredictor abstract contract.
    Stateless and concurrency-safe: does not maintain mutable per-prediction state.
    Provides per-result provenance attached to PropertyScoreResult and enriched NetSolPResult.
    """

    def __init__(
        self,
        config: Optional[NetSolPConfig] = None,
        runner: Optional[BaseNetSolPRunner] = None,
    ):
        if config is not None:
            self.config = config
        elif runner is not None and getattr(runner, "config", None) is not None:
            self.config = runner.config
        else:
            self.config = NetSolPConfig()

        self._runner = runner or NetSolPRealRunner(config=self.config)
        self._cached_checkpoint_info: Optional[Tuple[List[str], Dict[str, str]]] = None
        self._cached_runtime_diagnostics: Optional[Tuple[Optional[str], Optional[str]]] = None

    @property
    def predictor_name(self) -> str:
        return "NetSolP"

    @property
    def predictor_version(self) -> str:
        return "1.0.0"

    @property
    def prediction_type(self) -> PredictionType:
        return "solubility"

    @property
    def method_category(self) -> MethodCategory:
        return "computational_ml"

    @property
    def score_interpretation(self) -> str:
        return (
            "Predicted aqueous solubility propensity in E. coli "
            "(continuous score [0.0, 1.0]; higher indicates greater soluble expression propensity; "
            "computational estimate, not experimental solubility)."
        )

    @property
    def higher_is_better(self) -> Optional[bool]:
        return True

    @property
    def units(self) -> Optional[str]:
        return "dimensionless"

    @property
    def is_mock(self) -> bool:
        return self._runner.is_mock

    @property
    def runner(self) -> BaseNetSolPRunner:
        return self._runner

    def _get_checkpoint_info(self) -> Tuple[List[str], Dict[str, str]]:
        """Resolves checkpoint asset filenames and SHA-256 hashes once."""
        if self._cached_checkpoint_info is not None:
            return self._cached_checkpoint_info

        if not self.config.checkpoint_dir:
            return [], {}

        try:
            resolved = resolve_netsolp_checkpoints(
                checkpoint_dir=self.config.checkpoint_dir,
                model_variant=self.config.model_variant,
                compute_hashes=True,
            )
            filenames = list(resolved.get("resolved_files", {}).keys())
            hashes = resolved.get("file_hashes", {})
            self._cached_checkpoint_info = (filenames, hashes)
            return self._cached_checkpoint_info
        except Exception:
            return [], {}

    def _get_child_runtime_diagnostics(self) -> Tuple[Optional[str], Optional[str]]:
        """Retrieves verified child Python and ONNX Runtime versions if available."""
        if self._cached_runtime_diagnostics is not None:
            return self._cached_runtime_diagnostics

        if self._runner.is_mock:
            self._cached_runtime_diagnostics = (None, None)
            return self._cached_runtime_diagnostics

        if hasattr(self._runner, "probe_runtime_environment"):
            try:
                ok, _msg, details = self._runner.probe_runtime_environment()
                if ok and isinstance(details, dict):
                    inf_py = details.get("py")
                    ort_ver = details.get("ort")
                    self._cached_runtime_diagnostics = (
                        inf_py if inf_py else None,
                        ort_ver if ort_ver else None,
                    )
                    return self._cached_runtime_diagnostics
            except Exception:
                pass

        self._cached_runtime_diagnostics = (None, None)
        return self._cached_runtime_diagnostics

    def _build_provenance_dict(
        self, sequence: str, extra_metadata: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Constructs an immutable per-result provenance dictionary."""
        filenames, hashes = self._get_checkpoint_info()
        inf_py, ort_ver = self._get_child_runtime_diagnostics()
        host_py = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"

        prov = NetSolPProvenance.create(
            sequence=sequence,
            predictor_name=self.predictor_name,
            predictor_version=self.predictor_version,
            model_variant=self.config.model_variant,
            checkpoint_filenames=filenames,
            checkpoint_sha256=hashes,
            execution_device=self.config.device,
            host_python_version=host_py,
            inference_python_version=inf_py,
            onnxruntime_version=ort_ver,
            runner_version="1.0.0",
            runner_type=self._runner.runner_type,
            upstream_revision="tvinet/NetSolP-1.0@PredictionServer",
            extra_metadata=extra_metadata or {},
        )
        return prov.to_dict()

    def _predict_single(self, sequence: str) -> PropertyScoreResult:
        """Internal evaluation of a pre-validated canonical amino-acid sequence."""
        now_iso = datetime.now(timezone.utc).isoformat()

        # Sequence length policy: reject sequences > 1022 to prevent silent upstream truncation
        if len(sequence) > self.config.max_sequence_length:
            raise NetSolPSequenceLengthError(
                f"Sequence length {len(sequence)} exceeds NetSolP maximum supported length "
                f"of {self.config.max_sequence_length} residues. Sequences longer than "
                f"{self.config.max_sequence_length} cannot be evaluated without silent truncation, "
                "which is strictly prohibited in IPDP-2."
            )

        # Execute runner
        try:
            raw_result = self._runner.predict(sequence)
        except (NetSolPRunnerUnavailableError, NetSolPEnvironmentError):
            raise
        except Exception as e:
            raise NetSolPError(f"Runner execution failed: {str(e)}") from e

        # Parse and validate output using verified upstream contract
        raw_score, aux_usability = parse_upstream_prediction_output(
            raw_result=raw_result,
            submitted_sequence=sequence,
            allow_mock_aliases=self._runner.is_mock,
        )

        prov_dict = self._build_provenance_dict(
            sequence,
            extra_metadata={"auxiliary_usability": aux_usability} if aux_usability is not None else {},
        )

        return PropertyScoreResult(
            predictor_name=self.predictor_name,
            predictor_version=self.predictor_version,
            prediction_type=self.prediction_type,
            raw_score=raw_score,
            normalized_score=raw_score,  # [0.0, 1.0] already normalized
            units=self.units,
            score_interpretation=self.score_interpretation,
            higher_is_better=self.higher_is_better,
            method_category=self.method_category,
            status="predicted",
            error_message=None,
            skip_reason=None,
            is_mock=self.is_mock,
            is_computational=True,
            is_experimental=False,
            predicted_at=now_iso,
            provenance=prov_dict,
        )

    def predict_batch(self, sequences: List[str]) -> List[PropertyScoreResult]:
        """Evaluates a batch of candidate sequences in a single unified runner call.

        Preserves 1-to-1 input ordering and implements verified partial-failure semantics:
        invalid or oversized sequences receive status='failed' without failing valid ones.
        """
        if not isinstance(sequences, list):
            raise ValueError(f"sequences must be a list of strings, got {type(sequences).__name__}.")

        if len(sequences) == 0:
            return []

        now_iso = datetime.now(timezone.utc).isoformat()
        results: List[Optional[PropertyScoreResult]] = [None] * len(sequences)
        valid_indices: List[int] = []
        valid_sequences: List[str] = []

        # Step 1: Pre-screen sequences individually
        for idx, seq in enumerate(sequences):
            # Check sequence validation (canonical residues)
            try:
                validated_seq = self.validate_sequence(seq)
            except InvalidSequenceError as val_err:
                clean_s = seq.strip() if isinstance(seq, str) else ""
                prov_dict = self._build_provenance_dict(
                    clean_s, extra_metadata={"status": "failed", "error": str(val_err)}
                )
                results[idx] = PropertyScoreResult(
                    predictor_name=self.predictor_name,
                    predictor_version=self.predictor_version,
                    prediction_type=self.prediction_type,
                    raw_score=None,
                    normalized_score=None,
                    units=self.units,
                    score_interpretation=self.score_interpretation,
                    higher_is_better=self.higher_is_better,
                    method_category=self.method_category,
                    status="failed",
                    error_message=str(val_err),
                    is_mock=self.is_mock,
                    is_computational=True,
                    is_experimental=False,
                    predicted_at=now_iso,
                    provenance=prov_dict,
                )
                continue

            # Check sequence length policy
            if len(validated_seq) > self.config.max_sequence_length:
                err_msg = (
                    f"Sequence length {len(validated_seq)} exceeds NetSolP maximum supported length "
                    f"of {self.config.max_sequence_length} residues."
                )
                prov_dict = self._build_provenance_dict(
                    validated_seq, extra_metadata={"status": "failed", "error": err_msg}
                )
                results[idx] = PropertyScoreResult(
                    predictor_name=self.predictor_name,
                    predictor_version=self.predictor_version,
                    prediction_type=self.prediction_type,
                    raw_score=None,
                    normalized_score=None,
                    units=self.units,
                    score_interpretation=self.score_interpretation,
                    higher_is_better=self.higher_is_better,
                    method_category=self.method_category,
                    status="failed",
                    error_message=err_msg,
                    is_mock=self.is_mock,
                    is_computational=True,
                    is_experimental=False,
                    predicted_at=now_iso,
                    provenance=prov_dict,
                )
                continue

            valid_indices.append(idx)
            valid_sequences.append(validated_seq)

        # Step 2: If no sequences are valid, return results immediately
        if not valid_sequences:
            return [res for res in results if res is not None]

        # Step 3: Run valid sequences in unified batch runner
        try:
            raw_batch_results = self._runner.predict_batch(valid_sequences)
            if len(raw_batch_results) != len(valid_sequences):
                raise NetSolPResultValidationError(
                    f"Runner returned {len(raw_batch_results)} rows, expected {len(valid_sequences)}."
                )

            for i, (orig_idx, validated_seq) in enumerate(zip(valid_indices, valid_sequences)):
                raw_row = raw_batch_results[i]
                raw_score, aux_usability = parse_upstream_prediction_output(
                    raw_result=raw_row,
                    submitted_sequence=validated_seq,
                    allow_mock_aliases=self._runner.is_mock,
                )
                prov_dict = self._build_provenance_dict(
                    validated_seq,
                    extra_metadata={"auxiliary_usability": aux_usability} if aux_usability is not None else {},
                )
                results[orig_idx] = PropertyScoreResult(
                    predictor_name=self.predictor_name,
                    predictor_version=self.predictor_version,
                    prediction_type=self.prediction_type,
                    raw_score=raw_score,
                    normalized_score=raw_score,
                    units=self.units,
                    score_interpretation=self.score_interpretation,
                    higher_is_better=self.higher_is_better,
                    method_category=self.method_category,
                    status="predicted",
                    error_message=None,
                    skip_reason=None,
                    is_mock=self.is_mock,
                    is_computational=True,
                    is_experimental=False,
                    predicted_at=now_iso,
                    provenance=prov_dict,
                )

        except Exception as e:
            # Runner-level failure marks all remaining valid sequences as failed
            for orig_idx, validated_seq in zip(valid_indices, valid_sequences):
                if results[orig_idx] is None:
                    prov_dict = self._build_provenance_dict(
                        validated_seq,
                        extra_metadata={"status": "failed", "error": str(e)},
                    )
                    results[orig_idx] = PropertyScoreResult(
                        predictor_name=self.predictor_name,
                        predictor_version=self.predictor_version,
                        prediction_type=self.prediction_type,
                        raw_score=None,
                        normalized_score=None,
                        units=self.units,
                        score_interpretation=self.score_interpretation,
                        higher_is_better=self.higher_is_better,
                        method_category=self.method_category,
                        status="failed",
                        error_message=f"Prediction computation failed: {str(e)}",
                        is_mock=self.is_mock,
                        is_computational=True,
                        is_experimental=False,
                        predicted_at=now_iso,
                        provenance=prov_dict,
                    )

        return [res for res in results if res is not None]

    def predict_with_provenance(self, sequence: str) -> NetSolPResult:
        """Evaluates sequence and returns enriched, thread-safe NetSolPResult."""
        score_res = self.predict_sequence(sequence)
        clean_seq = sequence.strip() if isinstance(sequence, str) else ""

        filenames, hashes = self._get_checkpoint_info()
        inf_py, ort_ver = self._get_child_runtime_diagnostics()
        host_py = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"

        extra_meta = dict(score_res.provenance or {})
        if score_res.status == "failed":
            extra_meta.setdefault("status", "failed")
            if score_res.error_message:
                extra_meta.setdefault("error", score_res.error_message)

        prov = NetSolPProvenance.create(
            sequence=clean_seq,
            predictor_name=self.predictor_name,
            predictor_version=self.predictor_version,
            model_variant=self.config.model_variant,
            checkpoint_filenames=filenames,
            checkpoint_sha256=hashes,
            execution_device=self.config.device,
            host_python_version=host_py,
            inference_python_version=inf_py,
            onnxruntime_version=ort_ver,
            runner_version="1.0.0",
            runner_type=self._runner.runner_type,
            upstream_revision="tvinet/NetSolP-1.0@PredictionServer",
            extra_metadata=extra_meta,
        )
        aux_usability = (
            score_res.provenance.get("metadata", {}).get("auxiliary_usability")
            if score_res.provenance
            else None
        )
        return NetSolPResult(
            score_result=score_res,
            provenance=prov,
            auxiliary_usability=aux_usability,
        )

    def predict_batch_with_provenance(self, sequences: List[str]) -> List[NetSolPResult]:
        """Evaluates a batch of sequences and returns a list of enriched NetSolPResults."""
        score_results = self.predict_batch(sequences)
        filenames, hashes = self._get_checkpoint_info()
        inf_py, ort_ver = self._get_child_runtime_diagnostics()
        host_py = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"

        enriched: List[NetSolPResult] = []
        for seq, score_res in zip(sequences, score_results):
            clean_s = seq.strip() if isinstance(seq, str) else ""
            extra_meta = dict(score_res.provenance or {})
            if score_res.status == "failed":
                extra_meta.setdefault("status", "failed")
                if score_res.error_message:
                    extra_meta.setdefault("error", score_res.error_message)

            prov = NetSolPProvenance.create(
                sequence=clean_s,
                predictor_name=self.predictor_name,
                predictor_version=self.predictor_version,
                model_variant=self.config.model_variant,
                checkpoint_filenames=filenames,
                checkpoint_sha256=hashes,
                execution_device=self.config.device,
                host_python_version=host_py,
                inference_python_version=inf_py,
                onnxruntime_version=ort_ver,
                runner_version="1.0.0",
                runner_type=self._runner.runner_type,
                upstream_revision="tvinet/NetSolP-1.0@PredictionServer",
                extra_metadata=extra_meta,
            )
            aux_usability = (
                score_res.provenance.get("metadata", {}).get("auxiliary_usability")
                if score_res.provenance
                else None
            )
            enriched.append(
                NetSolPResult(
                    score_result=score_res,
                    provenance=prov,
                    auxiliary_usability=aux_usability,
                )
            )
        return enriched
