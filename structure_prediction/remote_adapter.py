"""Remote structure prediction adapter and client infrastructure.

Provides a robust, fault-tolerant adapter for submitting structure prediction requests
to an authenticated, private remote prediction service (such as a dedicated GPU microservice).

Key responsibilities:
1. Versioned HTTP service contract serialization and deserialization.
2. Network safety: configurable connect/read timeouts, exponential backoff, bounded retries.
3. Idempotent request submission using stable idempotency keys.
4. Response payload validation: identity invariants, sequence hash verification, contract checks.
5. PDB/mmCIF output materialization, structural parsing, and sequence concordance validation.
6. Confidence provenance preservation and PAE biological residue mapping.
7. Mock quarantine preservation (synthetic test fixtures cannot enter production comparison).
8. Strict privacy preservation: no logging of full amino acid sequences.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import time
from typing import Any, Dict, List, Optional, Tuple, Union
import urllib.parse
import uuid

import httpx
import numpy as np

from structure_evaluation.exceptions import StructureParsingError
from structure_evaluation.structure_parser import StructureParser
from structure_prediction.base_adapter import BaseStructurePredictionAdapter
from structure_prediction.exceptions import (
    APIContractViolationError,
    AlignmentAmbiguityError,
    InvalidPredictionRequestError,
    MockContaminationError,
    PAEValidationError,
    PredictionFailedError,
    PredictionOutputValidationError,
    PredictorUnavailableError,
    RemoteAuthenticationError,
    RemoteConnectionError,
    RemoteRateLimitError,
    RemoteResponseValidationError,
    RemoteServiceError,
    RemoteTimeoutError,
    SequenceStructureMismatchError,
    UnsupportedSequenceError,
)
from structure_prediction.external_import import (
    align_and_classify_concordance,
    create_default_pairwise_aligner,
)
from structure_prediction.models import (
    ConfidenceMetadata,
    ConfidenceProvenance,
    ConfidenceSource,
    PAEIndexingConvention,
    PAEResidueMappingEntry,
    StructureFormat,
    StructurePredictionRequest,
    StructurePredictionResult,
    StructurePredictorCapabilities,
)
from structure_prediction.pae_mapping import map_pae_to_residues

logger = logging.getLogger(__name__)

SUPPORTED_API_VERSIONS = {"1.0", "v1"}
MAX_DEFAULT_RESPONSE_BYTES = 50 * 1024 * 1024  # 50 MB
RETRYABLE_STATUS_CODES = {429, 502, 503, 504}


class RemoteStructurePredictionAdapter(BaseStructurePredictionAdapter):
    """
    Adapter communicating with an external or private GPU structure prediction service.

    Adheres strictly to the IPDP-2 adapter architecture and confidence provenance tiers.
    """

    def __init__(
        self,
        endpoint_url: str,
        predictor_name: str = "remote_esmfold",
        predictor_version: str = "1.0.0",
        checkpoint_version: Optional[str] = "esmfold_3B_v1",
        api_key: Optional[str] = None,
        trusted_service_id: Optional[str] = None,
        api_version: str = "1.0",
        connect_timeout_seconds: float = 10.0,
        read_timeout_seconds: float = 120.0,
        max_retries: int = 3,
        backoff_factor: float = 0.5,
        max_backoff_seconds: float = 10.0,
        verify_ssl: bool = True,
        max_response_bytes: int = MAX_DEFAULT_RESPONSE_BYTES,
        output_dir: Optional[Union[Path, str]] = None,
        supports_pae: bool = True,
        supports_plddt: bool = True,
        max_sequence_length: Optional[int] = 1000,
        assert_trusted_provenance: bool = False,
        transport: Optional[httpx.BaseTransport] = None,
        poll_interval_seconds: float = 0.5,
        poll_timeout_seconds: float = 300.0,
        custom_headers: Optional[Dict[str, str]] = None,
    ):
        """
        Initializes the remote structure prediction adapter.

        Args:
            endpoint_url: Base URL or prediction submission endpoint.
            predictor_name: Identifier for the predictor backend.
            predictor_version: Version string of the remote predictor service.
            checkpoint_version: Model checkpoint identifier (e.g. 'esmfold_3B_v1').
            api_key: Optional Bearer authentication token.
            trusted_service_id: Explicit identifier of the trusted private microservice.
                Required if assert_trusted_provenance=True.
            api_version: Declared HTTP API contract version.
            connect_timeout_seconds: Timeout for establishing HTTP/HTTPS connection.
            read_timeout_seconds: Timeout for reading HTTP response from service.
            max_retries: Maximum attempts for retryable errors (timeouts, 502/503/504/429).
            backoff_factor: Multiplier for exponential backoff between retries.
            max_backoff_seconds: Upper bound for backoff sleep.
            verify_ssl: Whether to verify TLS/SSL certificates.
            max_response_bytes: Maximum allowed response payload size in bytes.
            output_dir: Local directory where generated structures and PAE files are written.
            supports_pae: Whether the remote backend provides PAE matrices.
            supports_plddt: Whether the remote backend provides per-residue pLDDT.
            max_sequence_length: Upper limit on supported sequence length.
            assert_trusted_provenance: If True, caller explicitly asserts this endpoint is an
                authenticated private service whose declared confidence is trusted as 'adapter_verified'.
                Requires trusted_service_id or api_key.
                If False (default), all returned confidence is strictly labeled 'unverified'.
            transport: Custom httpx.BaseTransport (used for testing or mock wire harnesses).
            poll_interval_seconds: Sleep interval between polling status checks for async jobs.
            poll_timeout_seconds: Maximum time to wait for an asynchronous job to finish.
            custom_headers: Additional headers included in all HTTP requests.
        """
        if not endpoint_url or not endpoint_url.strip():
            raise ValueError("endpoint_url cannot be empty or whitespace-only.")

        parsed_url = urllib.parse.urlparse(endpoint_url.strip())
        if parsed_url.scheme not in ("http", "https"):
            raise ValueError(
                f"Invalid URL scheme '{parsed_url.scheme}' in endpoint_url '{endpoint_url}'. "
                "Must be 'http' or 'https'."
            )

        if api_version not in SUPPORTED_API_VERSIONS:
            raise ValueError(
                f"Unsupported api_version '{api_version}'. Supported versions: {sorted(SUPPORTED_API_VERSIONS)}"
            )

        if assert_trusted_provenance:
            clean_svc_id = trusted_service_id.strip() if trusted_service_id else None
            clean_api_key = api_key.strip() if api_key else None
            if not clean_svc_id and not clean_api_key:
                raise ValueError(
                    "assert_trusted_provenance=True requires an explicit trusted_service_id or api_key "
                    "identifying the trusted private service. Arbitrary or unconfigured endpoints "
                    "cannot obtain trusted status."
                )

        self._endpoint_url = endpoint_url.strip()
        self._predictor_name = predictor_name.strip()
        self._predictor_version = predictor_version.strip()
        self._checkpoint_version = checkpoint_version
        self._api_key = api_key
        self._trusted_service_id = trusted_service_id.strip() if trusted_service_id else None
        self._api_version = api_version
        self._connect_timeout_seconds = max(0.1, float(connect_timeout_seconds))
        self._read_timeout_seconds = max(0.1, float(read_timeout_seconds))
        self._max_retries = max(0, int(max_retries))
        self._backoff_factor = max(0.0, float(backoff_factor))
        self._max_backoff_seconds = max(0.1, float(max_backoff_seconds))
        self._verify_ssl = bool(verify_ssl)
        self._max_response_bytes = max(1024, int(max_response_bytes))
        self._output_dir = Path(output_dir) if output_dir else None
        self._supports_pae = bool(supports_pae)
        self._supports_plddt = bool(supports_plddt)
        self._max_sequence_length = max_sequence_length
        self._assert_trusted_provenance = bool(assert_trusted_provenance)
        self._transport = transport
        self._poll_interval_seconds = max(0.05, float(poll_interval_seconds))
        self._poll_timeout_seconds = max(1.0, float(poll_timeout_seconds))
        self._custom_headers = dict(custom_headers) if custom_headers else {}
        self._is_enabled = True

    # =========================================================================
    # Base Adapter Interface Implementation
    # =========================================================================

    def get_predictor_name(self) -> str:
        return self._predictor_name

    def get_predictor_version(self) -> str:
        return self._predictor_version

    def get_capabilities(self) -> StructurePredictorCapabilities:
        hw_reqs: Dict[str, Any] = {
            "network_required": True,
            "remote_endpoint": self._endpoint_url,
            "trusted_provenance": self._assert_trusted_provenance,
        }
        if self._trusted_service_id:
            hw_reqs["trusted_service_id"] = self._trusted_service_id

        return StructurePredictorCapabilities(
            predictor_name=self.get_predictor_name(),
            predictor_version=self.get_predictor_version(),
            supports_plddt=self._supports_plddt,
            supports_pae=self._supports_pae,
            is_local=False,
            requires_gpu=False,  # Remote service offloads GPU requirements
            max_sequence_length=self._max_sequence_length,
            accepted_input_formats=["raw_sequence"],
            accepted_output_formats=["pdb", "mmcif"],
            hardware_requirements=hw_reqs,
            is_mock=False,
        )

    def is_available(self) -> bool:
        return self._is_enabled and bool(self._endpoint_url)

    def set_enabled(self, enabled: bool) -> None:
        """Allows toggling adapter availability dynamically."""
        self._is_enabled = bool(enabled)

    def validate_environment(self) -> Tuple[bool, List[str]]:
        diagnostics: List[str] = []
        if not self._endpoint_url:
            diagnostics.append("Remote endpoint URL is empty.")
            return False, diagnostics

        diagnostics.append(f"Remote service endpoint configured: {self._endpoint_url}")
        diagnostics.append(f"API version: {self._api_version}")
        diagnostics.append(f"Assert trusted provenance: {self._assert_trusted_provenance}")
        return True, diagnostics

    # =========================================================================
    # Request Execution & Lifecycle
    # =========================================================================

    def predict(self, request: StructurePredictionRequest) -> StructurePredictionResult:
        """
        Submits prediction request to the remote service, handles retries/polling,
        validates output, and returns an immutable StructurePredictionResult.
        """
        self.validate_request(request)

        # Resolve output directory
        target_dir = self._resolve_output_directory(request)
        target_dir.mkdir(parents=True, exist_ok=True)

        # 1. Serialize request payload
        request_id = f"req-{uuid.uuid4().hex[:12]}"
        payload = self._serialize_request_payload(request, request_id)
        headers = self._build_request_headers(request, request_id)

        # Log request privacy-safely (never log full sequence!)
        logger.info(
            "Submitting remote prediction request: candidate_id='%s', seq_len=%d, sha256_prefix='%s', req_id='%s'",
            request.candidate_id,
            len(request.input_sequence),
            request.sequence_sha256[:12],
            request_id,
        )

        # 2. Execute HTTP POST with network safety and bounded retries
        response_data = self._execute_post_with_retries(payload, headers)

        # 3. Handle asynchronous job polling if status is pending/running
        status = response_data.get("status")
        if status in ("pending", "running"):
            prediction_id = response_data.get("prediction_id") or response_data.get("job_id")
            if not prediction_id:
                raise APIContractViolationError(
                    f"Remote service returned status '{status}' without 'prediction_id' or 'job_id'."
                )
            response_data = self._poll_async_job(prediction_id, headers)

        # 4. Deserialize and validate response
        result = self._process_prediction_response(
            request=request,
            response_data=response_data,
            output_dir=target_dir,
        )

        return result

    # =========================================================================
    # Network Transport & Serialization
    # =========================================================================

    def _resolve_output_directory(self, request: StructurePredictionRequest) -> Path:
        out_param = request.prediction_parameters.get("output_dir")
        if out_param:
            return Path(out_param)
        if self._output_dir:
            return self._output_dir
        return Path("./tmp/remote_structures")

    def _serialize_request_payload(
        self,
        request: StructurePredictionRequest,
        request_id: str,
    ) -> Dict[str, Any]:
        """Builds versioned JSON request payload."""
        requested_formats = request.prediction_parameters.get("requested_output_formats", ["pdb"])
        return {
            "api_version": self._api_version,
            "request_id": request_id,
            "candidate_id": request.candidate_id,
            "input_sequence": request.input_sequence,
            "sequence_sha256": request.sequence_sha256,
            "predictor_name": self.get_predictor_name(),
            "requested_output_formats": requested_formats,
            "prediction_parameters": request.prediction_parameters,
            "include_pae": self._supports_pae,
            "include_plddt": self._supports_plddt,
            "metadata": request.metadata,
        }

    def _build_request_headers(
        self,
        request: StructurePredictionRequest,
        request_id: str,
    ) -> Dict[str, str]:
        """Constructs headers including idempotency key and authentication."""
        idempotency_key = f"{request.candidate_id}_{request.sequence_sha256[:16]}_{request_id}"
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-API-Version": self._api_version,
            "X-Request-ID": request_id,
            "X-Idempotency-Key": idempotency_key,
        }
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"

        # Merge custom headers
        headers.update(self._custom_headers)
        return headers

    def _get_http_client(self) -> httpx.Client:
        """Creates configured httpx.Client with specified timeouts and transport."""
        timeout = httpx.Timeout(
            connect=self._connect_timeout_seconds,
            read=self._read_timeout_seconds,
            write=10.0,
            pool=5.0,
        )
        return httpx.Client(
            timeout=timeout,
            verify=self._verify_ssl,
            transport=self._transport,
        )

    def _execute_post_with_retries(
        self,
        payload: Dict[str, Any],
        headers: Dict[str, str],
    ) -> Dict[str, Any]:
        """
        Executes HTTP POST request with bounded exponential backoff on retryable errors.
        Streams the response body incrementally to enforce size limits without buffering.
        """
        url = self._endpoint_url
        last_exception: Optional[Exception] = None

        with self._get_http_client() as client:
            for attempt in range(self._max_retries + 1):
                try:
                    with client.stream("POST", url, json=payload, headers=headers) as response:
                        return self._read_response_payload(response)
                except (
                    httpx.ConnectError,
                    httpx.ConnectTimeout,
                    httpx.ReadTimeout,
                    httpx.NetworkError,
                ) as exc:
                    last_exception = exc
                    if attempt < self._max_retries:
                        sleep_time = min(self._max_backoff_seconds, self._backoff_factor * (2 ** attempt))
                        logger.warning(
                            "Transient network error on POST %s (attempt %d/%d): %s. Retrying in %.2fs",
                            url, attempt + 1, self._max_retries + 1, str(exc), sleep_time
                        )
                        time.sleep(sleep_time)
                        continue
                    # Retries exhausted
                    if isinstance(exc, (httpx.ConnectTimeout, httpx.ReadTimeout)):
                        raise RemoteTimeoutError(
                            f"Remote prediction request timed out after {self._max_retries + 1} attempts: {str(exc)}"
                        ) from exc
                    raise RemoteConnectionError(
                        f"Failed to connect to remote prediction service at '{url}': {str(exc)}"
                    ) from exc
                except RemoteRateLimitError as rate_exc:
                    last_exception = rate_exc
                    if attempt < self._max_retries:
                        sleep_time = min(self._max_backoff_seconds, self._backoff_factor * (2 ** attempt))
                        logger.warning(
                            "Rate limited (429) on POST %s (attempt %d/%d). Retrying in %.2fs",
                            url, attempt + 1, self._max_retries + 1, sleep_time
                        )
                        time.sleep(sleep_time)
                        continue
                    raise
                except RemoteServiceError as srv_exc:
                    last_exception = srv_exc
                    # Check if retryable server error (502, 503, 504)
                    if hasattr(srv_exc, "status_code") and srv_exc.status_code in {502, 503, 504}:
                        if attempt < self._max_retries:
                            sleep_time = min(self._max_backoff_seconds, self._backoff_factor * (2 ** attempt))
                            logger.warning(
                                "Server error (%d) on POST %s (attempt %d/%d). Retrying in %.2fs",
                                srv_exc.status_code, url, attempt + 1, self._max_retries + 1, sleep_time
                            )
                            time.sleep(sleep_time)
                            continue
                    raise

        if last_exception:
            raise last_exception
        raise RemoteConnectionError("Unexpected termination of request loop.")

    def _read_response_payload(self, response: httpx.Response) -> Dict[str, Any]:
        """
        Incrementally reads and validates response body with chunked transfer size limits.

        Enforces max_response_bytes incrementally during streaming, closing the response
        immediately if size limit is exceeded to prevent unbounded memory allocation.
        """
        # 1. Early Content-Length check if present
        content_len_header = response.headers.get("Content-Length")
        if content_len_header:
            try:
                content_len = int(content_len_header)
                if content_len > self._max_response_bytes:
                    response.close()
                    raise RemoteResponseValidationError(
                        f"Response Content-Length ({content_len} bytes) exceeds configured limit ({self._max_response_bytes} bytes)."
                    )
            except ValueError:
                pass

        # 2. Incremental chunked reading with size guard
        chunks: List[bytes] = []
        total_bytes = 0
        chunk_size = 64 * 1024  # 64 KB chunks
        try:
            for chunk in response.iter_bytes(chunk_size=chunk_size):
                total_bytes += len(chunk)
                if total_bytes > self._max_response_bytes:
                    response.close()
                    raise RemoteResponseValidationError(
                        f"Remote response exceeded maximum allowed size of {self._max_response_bytes} bytes "
                        f"(read {total_bytes} bytes before aborting)."
                    )
                chunks.append(chunk)
        finally:
            response.close()

        body_bytes = b"".join(chunks)

        # 3. HTTP status error mapping
        status_code = response.status_code
        body_text_preview = body_bytes[:300].decode("utf-8", errors="replace")

        if status_code in (401, 403):
            raise RemoteAuthenticationError(
                f"Remote service authentication failed (HTTP {status_code}): {body_text_preview}"
            )
        if status_code == 429:
            err = RemoteRateLimitError(f"Remote service rate limit exceeded (HTTP 429): {body_text_preview}")
            err.status_code = 429
            raise err
        if status_code == 400:
            raise InvalidPredictionRequestError(
                f"Remote service rejected request as invalid (HTTP 400): {body_text_preview}"
            )
        if status_code == 404:
            raise RemoteServiceError(
                f"Remote endpoint not found (HTTP 404): {body_text_preview}"
            )
        if status_code in (500, 502, 503, 504):
            err = RemoteServiceError(
                f"Remote prediction service returned server error (HTTP {status_code}): {body_text_preview}"
            )
            err.status_code = status_code
            raise err
        if status_code not in (200, 201, 202):
            raise RemoteServiceError(
                f"Unexpected HTTP status {status_code} from prediction service: {body_text_preview}"
            )

        # 4. Content-Type verification
        content_type = response.headers.get("Content-Type", "")
        if "application/json" not in content_type:
            raise APIContractViolationError(
                f"Remote service returned unexpected Content-Type '{content_type}'. Expected 'application/json'."
            )

        # 5. JSON parsing
        try:
            data = json.loads(body_bytes.decode("utf-8"))
        except Exception as exc:
            raise APIContractViolationError(
                f"Failed to parse remote service response as JSON: {str(exc)}"
            ) from exc

        if not isinstance(data, dict):
            raise APIContractViolationError(
                f"Expected JSON object in remote response, got {type(data).__name__}."
            )

        return data

    def _poll_async_job(
        self,
        prediction_id: str,
        headers: Dict[str, str],
    ) -> Dict[str, Any]:
        """Polls async prediction endpoint until completion or timeout."""
        poll_url = f"{self._endpoint_url.rstrip('/')}/{prediction_id}"
        start_time = time.monotonic()

        with self._get_http_client() as client:
            while (time.monotonic() - start_time) < self._poll_timeout_seconds:
                try:
                    with client.stream("GET", poll_url, headers=headers) as response:
                        data = self._read_response_payload(response)
                    status = data.get("status")

                    if status == "completed":
                        return data
                    if status == "failed":
                        errors = data.get("errors", ["Remote job marked failed without diagnostics"])
                        raise PredictionFailedError(f"Remote async prediction failed: {errors}")

                    time.sleep(self._poll_interval_seconds)
                except (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout) as poll_exc:
                    logger.warning("Transient error polling async job '%s': %s", prediction_id, str(poll_exc))
                    time.sleep(self._poll_interval_seconds)

        raise RemoteTimeoutError(
            f"Asynchronous prediction job '{prediction_id}' exceeded polling timeout ({self._poll_timeout_seconds}s)."
        )

    # =========================================================================
    # Response Deserialization, Validation & Provenance
    # =========================================================================

    def _process_prediction_response(
        self,
        request: StructurePredictionRequest,
        response_data: Dict[str, Any],
        output_dir: Path,
    ) -> StructurePredictionResult:
        """
        Validates API contract, candidate identity, sequence hash, materializes structure
        file to disk, validates parser concordance, and constructs StructurePredictionResult.
        """
        # 1. API Contract & Identity Invariants
        api_ver = response_data.get("api_version")
        if api_ver not in SUPPORTED_API_VERSIONS:
            raise APIContractViolationError(
                f"Remote service returned unsupported api_version '{api_ver}'. Supported: {sorted(SUPPORTED_API_VERSIONS)}"
            )

        cand_id = response_data.get("candidate_id")
        if cand_id != request.candidate_id:
            raise RemoteResponseValidationError(
                f"candidate_id mismatch: request was '{request.candidate_id}', response contains '{cand_id}'."
            )

        resp_hash = response_data.get("sequence_sha256")
        if resp_hash != request.sequence_sha256:
            raise RemoteResponseValidationError(
                f"sequence_sha256 mismatch: request was '{request.sequence_sha256}', response contains '{resp_hash}'."
            )

        predictor_name = response_data.get("predictor_name") or self.get_predictor_name()
        if predictor_name != self.get_predictor_name():
            raise RemoteResponseValidationError(
                f"predictor_name mismatch: expected '{self.get_predictor_name()}', got '{predictor_name}'."
            )

        status = response_data.get("status")
        if status != "completed":
            errors = response_data.get("errors", [f"Prediction status is '{status}'."])
            raise PredictionFailedError(f"Remote prediction execution failed: {errors}")

        # 2. Structure Payload Validation
        structure_content = response_data.get("structure_content")
        if not structure_content or not isinstance(structure_content, str) or not structure_content.strip():
            raise PredictionOutputValidationError("Remote response is missing 'structure_content' string.")

        structure_format = response_data.get("structure_format", "pdb").lower()
        if structure_format not in ("pdb", "mmcif"):
            raise PredictionOutputValidationError(
                f"Unsupported structure_format '{structure_format}'. Only 'pdb' and 'mmcif' are supported."
            )

        # 3. Mock Quarantine Detection
        is_mock_flag = bool(response_data.get("is_mock", False))
        has_mock_remark = "REMARK 999 SYNTHETIC TEST FIXTURE" in structure_content
        is_mock = is_mock_flag or has_mock_remark

        prediction_id = response_data.get("prediction_id") or f"remote-pred-{uuid.uuid4().hex[:12]}"

        # 4. Materialize structure file to disk
        ext = "pdb" if structure_format == "pdb" else "cif"
        out_file_path = output_dir / f"{request.candidate_id}_{prediction_id}.{ext}"
        try:
            out_file_path.write_text(structure_content, encoding="utf-8")
        except Exception as write_err:
            raise PredictionOutputValidationError(
                f"Failed to write structure file to disk at '{out_file_path}': {str(write_err)}"
            ) from write_err

        file_sha256 = hashlib.sha256(out_file_path.read_bytes()).hexdigest()

        # 5. Parse structure with StructureParser
        try:
            parser = StructureParser()
            parsed_record = parser.parse(
                file_input=out_file_path,
                structure_id=request.candidate_id,
                is_mock=is_mock,
            )
        except StructureParsingError as parse_err:
            raise PredictionOutputValidationError(
                f"Generated structure file '{out_file_path.name}' failed structural parsing: {str(parse_err)}"
            ) from parse_err

        if parsed_record.metadata.is_mock:
            is_mock = True

        observed_seq = parsed_record.extracted_sequence
        if not observed_seq:
            raise PredictionOutputValidationError(
                f"Parsed structure '{out_file_path.name}' contains no resolved amino acid residues."
            )

        # 6. Sequence Concordance Verification
        aligner = create_default_pairwise_aligner()
        concordance = align_and_classify_concordance(
            candidate_sequence=request.input_sequence,
            observed_sequence=observed_seq,
            aligner=aligner,
        )

        if concordance.get("sequence_mismatch", False):
            mismatches = concordance.get("mismatches", [])
            sub_count = concordance.get("substitutions", 0)
            del_count = concordance.get("internal_deletions", 0)
            ins_count = concordance.get("internal_insertions", 0)
            raise SequenceStructureMismatchError(
                f"Remote predicted structure sequence does not match candidate '{request.candidate_id}'. "
                f"Substitutions: {sub_count}, Internal Deletions: {del_count}, "
                f"Internal Insertions: {ins_count}, Mismatch details: {mismatches[:5]}"
            )

        # 7. Confidence & PAE Metadata Extraction
        conf_data = response_data.get("confidence_metadata", {})
        confidence_meta, warnings = self._build_confidence_metadata(
            conf_data=conf_data,
            request=request,
            parsed_record=parsed_record,
            concordance=concordance,
            output_dir=output_dir,
            prediction_id=prediction_id,
            is_mock=is_mock,
        )

        # 8. Checkpoint version preservation
        checkpoint_ver = (
            response_data.get("checkpoint_version")
            or self._checkpoint_version
        )

        residue_mapping_info = {
            "mapping": concordance.get("residue_mapping", {}),
            "is_alignment_unique": concordance.get("is_alignment_unique", True),
            "co_optimal_count": concordance.get("co_optimal_count", 1),
        }

        now = datetime.now(timezone.utc)
        result = StructurePredictionResult(
            prediction_id=prediction_id,
            candidate_id=request.candidate_id,
            input_sequence=request.input_sequence,
            sequence_sha256=request.sequence_sha256,
            predictor_name=self.get_predictor_name(),
            predictor_version=self.get_predictor_version(),
            checkpoint_version=checkpoint_ver,
            prediction_timestamp=now,
            prediction_status="completed",
            output_structure_path=out_file_path,
            output_structure_format=structure_format,
            confidence_metadata=confidence_meta,
            warnings=warnings,
            errors=[],
            is_mock=is_mock,
            observed_sequence=observed_seq,
            structure_file_sha256=file_sha256,
            selected_chain=parsed_record.selected_chain,
            concordance_classification=concordance,
            partial_coverage_info={
                "partial_coverage": concordance.get("partial_coverage", False),
                "missing_n_term": concordance.get("missing_n_term", 0),
                "missing_c_term": concordance.get("missing_c_term", 0),
            },
            residue_mapping_provenance=residue_mapping_info,
        )

        return result

    def _build_confidence_metadata(
        self,
        conf_data: Dict[str, Any],
        request: StructurePredictionRequest,
        parsed_record: Any,
        concordance: Dict[str, Any],
        output_dir: Path,
        prediction_id: str,
        is_mock: bool,
    ) -> Tuple[ConfidenceMetadata, List[str]]:
        """Constructs and validates ConfidenceMetadata and PAE residue mapping."""
        warnings: List[str] = []

        # 1. pLDDT values
        plddt_vals = conf_data.get("plddt_values")
        mean_plddt = conf_data.get("mean_plddt")
        plddt_source: ConfidenceSource = conf_data.get("plddt_source", "none")

        if plddt_vals is not None:
            if not isinstance(plddt_vals, list) or not all(isinstance(x, (int, float)) for x in plddt_vals):
                raise RemoteResponseValidationError("confidence_metadata 'plddt_values' must be a list of numbers.")
            plddt_vals = [float(x) for x in plddt_vals]
            if len(plddt_vals) != len(request.input_sequence):
                warnings.append(
                    f"plddt_values length ({len(plddt_vals)}) differs from sequence length ({len(request.input_sequence)})."
                )
            if mean_plddt is None and plddt_vals:
                mean_plddt = float(np.mean(plddt_vals))
            plddt_source = "direct_output"

        # 2. Provenance Tier Assignment
        # Scientific Trust Boundary:
        # - When is_mock=True: strictly forced to 'unverified' with quarantine warnings.
        # - When assert_trusted_provenance=True: caller explicitly configured this private trusted service;
        #   if response declares 'adapter_verified', it is preserved as 'adapter_verified'.
        # - When assert_trusted_provenance=False: the remote service is UNTRUSTED.
        #   All remote claims (including self-declared 'adapter_verified' or 'user_declared')
        #   are strictly ignored and forced to 'unverified'.
        conf_warnings = list(conf_data.get("warnings", []))
        if is_mock:
            mock_warn = "Synthetic test fixture: confidence values are mock/synthetic and unverified."
            warnings.append(mock_warn)
            conf_warnings.append(mock_warn)

        if not self._assert_trusted_provenance:
            confidence_provenance: ConfidenceProvenance = "unverified"
            raw_prov = conf_data.get("confidence_provenance")
            if raw_prov in ("adapter_verified", "user_declared"):
                untrusted_warn = (
                    f"Untrusted remote endpoint: remote service claim of '{raw_prov}' "
                    "was downgraded to 'unverified'."
                )
                warnings.append(untrusted_warn)
                conf_warnings.append(untrusted_warn)
        elif is_mock:
            confidence_provenance = "unverified"
        else:
            declared_prov = conf_data.get("confidence_provenance", "adapter_verified")
            if declared_prov == "adapter_verified":
                confidence_provenance = "adapter_verified"
            else:
                confidence_provenance = "unverified"

        # 3. PAE Matrix handling
        pae_raw = conf_data.get("pae_matrix")
        pae_matrix_path: Optional[Path] = None
        pae_indexing: Optional[PAEIndexingConvention] = conf_data.get(
            "pae_indexing_convention", "candidate_sequence"
        )
        mapped_residues: Optional[List[PAEResidueMappingEntry]] = None
        is_complete_mapping: Optional[bool] = None
        unmapped_indices: List[int] = []

        if pae_raw is not None:
            if pae_indexing not in ("candidate_sequence", "structure_residue_order"):
                raise PAEValidationError(
                    f"Invalid PAE indexing convention '{pae_indexing}'. "
                    "Must be 'candidate_sequence' or 'structure_residue_order'."
                )

            try:
                pae_arr = np.asarray(pae_raw, dtype=float)
            except Exception as e:
                raise PAEValidationError(f"Remote PAE matrix contains non-numeric values: {str(e)}") from e

            # Non-empty and square matrix check
            if pae_arr.ndim != 2 or pae_arr.shape[0] != pae_arr.shape[1] or pae_arr.shape[0] == 0:
                raise PAEValidationError(
                    f"Remote PAE matrix must be a non-empty square matrix (L x L), observed shape {pae_arr.shape}."
                )

            # Finite check (reject NaN, +Inf, -Inf)
            if not np.all(np.isfinite(pae_arr)):
                raise PAEValidationError(
                    "Remote PAE matrix contains non-finite values (NaN, +Inf, or -Inf)."
                )

            # Non-negative check
            if np.any(pae_arr < 0.0):
                raise PAEValidationError(
                    "Remote PAE matrix contains negative distance error values."
                )

            # Indexing convention dimension check
            if pae_indexing == "candidate_sequence":
                expected_len = len(request.input_sequence)
                if pae_arr.shape[0] != expected_len:
                    raise PAEValidationError(
                        f"PAE matrix dimension ({pae_arr.shape[0]}x{pae_arr.shape[1]}) does not match "
                        f"declared convention 'candidate_sequence' (expected {expected_len}x{expected_len}). "
                        "Silent truncation, padding, or reshaping is prohibited."
                    )
            elif pae_indexing == "structure_residue_order":
                expected_len = len(parsed_record.residues)
                if pae_arr.shape[0] != expected_len:
                    raise PAEValidationError(
                        f"PAE matrix dimension ({pae_arr.shape[0]}x{pae_arr.shape[1]}) does not match "
                        f"declared convention 'structure_residue_order' (expected {expected_len}x{expected_len}). "
                        "Silent truncation, padding, or reshaping is prohibited."
                    )

            # Save PAE matrix to sidecar JSON file
            pae_file_path = output_dir / f"{request.candidate_id}_{prediction_id}_pae.json"
            try:
                pae_payload = {
                    "predicted_aligned_error": pae_arr.tolist(),
                    "pae_indexing_convention": pae_indexing,
                    "candidate_id": request.candidate_id,
                    "prediction_id": prediction_id,
                }
                pae_file_path.write_text(json.dumps(pae_payload, indent=2), encoding="utf-8")
                pae_matrix_path = pae_file_path
            except Exception as pae_err:
                warnings.append(f"Failed to persist PAE sidecar file: {str(pae_err)}")

            # Biological residue mapping
            res_mapping = concordance.get("residue_mapping", {})
            is_unique = concordance.get("is_alignment_unique", True)
            try:
                mapped_residues, is_complete_mapping, unmapped_indices = map_pae_to_residues(
                    raw_pae=pae_arr,
                    indexing_convention=pae_indexing,
                    candidate_sequence=request.input_sequence,
                    structure_record=parsed_record,
                    residue_mapping=res_mapping,
                    is_alignment_unique=is_unique,
                )
            except (AlignmentAmbiguityError, PAEValidationError) as map_err:
                raise PAEValidationError(
                    f"Remote PAE residue mapping failed: {str(map_err)}"
                ) from map_err

        confidence_meta = ConfidenceMetadata(
            plddt_values=plddt_vals,
            plddt_source=plddt_source,
            mean_plddt=mean_plddt,
            pae_matrix_path=pae_matrix_path,
            pae_source=conf_data.get("pae_source", "remote_service"),
            confidence_method=conf_data.get("confidence_method", "esmfold_trunk"),
            confidence_available=bool(plddt_vals is not None or pae_raw is not None),
            confidence_provenance=confidence_provenance,
            pae_indexing_convention=pae_indexing if pae_raw is not None else None,
            pae_mapped_residues=mapped_residues,
            pae_is_complete_mapping=is_complete_mapping,
            pae_unmapped_indices=unmapped_indices,
            confidence_warnings=conf_warnings,
        )

        return confidence_meta, warnings
