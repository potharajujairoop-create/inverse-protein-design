"""StructurePredictionManager for coordinating prediction adapters and managing lifecycles.

Provides a unified, backend-agnostic coordination layer responsible for:
1. Registering prediction adapters and validating compatibility.
2. Discovering available predictor backends and declared capabilities.
3. Validating prediction requests before execution (sequence integrity, hash, constraints).
4. Enforcing strict lifecycle state transitions (pending -> running -> completed/failed/cancelled).
5. Comprehensive result and structural validation (file integrity, parser validation, concordance).
6. Preserving confidence provenance tiers without promotion or arbitrary B-factor inference.
7. Enforcing synthetic mock quarantine safety (rejecting mock by default unless allow_mock=True).
8. Thread-safe in-memory tracking of prediction lifecycles and diagnostics.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from pathlib import Path
import threading
from typing import Any, Dict, List, Optional
import uuid

from Bio.Align import PairwiseAligner
from pydantic import BaseModel, ConfigDict, Field

from structure_evaluation.exceptions import StructureParsingError
from structure_evaluation.structure_parser import StructureParser
from structure_prediction.base_adapter import BaseStructurePredictionAdapter
from structure_prediction.exceptions import (
    AlignmentAmbiguityError,
    DuplicatePredictorError,
    InvalidLifecycleTransitionError,
    InvalidPredictionRequestError,
    MockContaminationError,
    PredictionFailedError,
    PredictionOutputValidationError,
    PredictorUnavailableError,
    SequenceStructureMismatchError,
    StructureFileNotFoundError,
    UnknownPredictorError,
    UnsupportedSequenceError,
)
from structure_prediction.external_import import (
    align_and_classify_concordance,
    create_default_pairwise_aligner,
)
from structure_prediction.models import (
    CANONICAL_AMINO_ACIDS,
    PredictionStatus,
    StructurePredictionRequest,
    StructurePredictionResult,
    StructurePredictorCapabilities,
)


class PredictionRecord(BaseModel):
    """
    Immutable representation of an active or historical prediction lifecycle record.
    
    Tracks exact timestamps, status transitions, diagnostics, and result associations.
    """
    model_config = ConfigDict(frozen=False, extra="forbid")

    prediction_id: str = Field(..., min_length=1, description="Unique prediction identifier")
    candidate_id: str = Field(..., min_length=1, description="Associated candidate identifier")
    predictor_name: str = Field(..., min_length=1, description="Predictor backend name")
    status: PredictionStatus = Field("pending", description="Lifecycle status")
    created_at: datetime = Field(..., description="UTC timestamp of request creation")
    started_at: Optional[datetime] = Field(default=None, description="UTC timestamp of execution start")
    finished_at: Optional[datetime] = Field(default=None, description="UTC timestamp of completion or failure")
    request: StructurePredictionRequest = Field(..., description="Original validated prediction request")
    result: Optional[StructurePredictionResult] = Field(default=None, description="Prediction output result")
    errors: List[str] = Field(default_factory=list, description="Diagnostic error messages")
    warnings: List[str] = Field(default_factory=list, description="Diagnostic warning messages")

    def transition_to(self, new_status: PredictionStatus, reason: Optional[str] = None) -> None:
        """
        Enforces valid lifecycle state machine transitions.

        Allowed transitions:
        - pending -> running
        - running -> completed
        - running -> failed
        - pending -> cancelled

        Raises:
            InvalidLifecycleTransitionError: On illegal state transitions or attempts to mutate terminal states.
        """
        terminal_states = {"completed", "failed", "cancelled"}
        if self.status in terminal_states:
            raise InvalidLifecycleTransitionError(
                f"Cannot transition prediction '{self.prediction_id}' from terminal state "
                f"'{self.status}' to '{new_status}'."
            )

        now = datetime.now(timezone.utc)
        if self.status == "pending":
            if new_status == "running":
                self.status = "running"
                self.started_at = now
            elif new_status == "cancelled":
                self.status = "cancelled"
                self.finished_at = now
                if reason:
                    self.warnings.append(f"Cancelled: {reason}")
            else:
                raise InvalidLifecycleTransitionError(
                    f"Illegal lifecycle transition from 'pending' to '{new_status}'. "
                    "Expected 'running' or 'cancelled'."
                )
        elif self.status == "running":
            if new_status == "completed":
                self.status = "completed"
                self.finished_at = now
            elif new_status == "failed":
                self.status = "failed"
                self.finished_at = now
                if reason:
                    self.errors.append(reason)
            elif new_status == "cancelled":
                raise InvalidLifecycleTransitionError(
                    f"Cannot cancel running prediction '{self.prediction_id}': "
                    "in-flight prediction cancellation is not supported by predictor adapter."
                )
            else:
                raise InvalidLifecycleTransitionError(
                    f"Illegal lifecycle transition from 'running' to '{new_status}'. "
                    "Expected 'completed' or 'failed'."
                )


class StructurePredictionManager:
    """
    Central coordinator for protein 3D structure prediction in IPDP-2.
    
    Provides unified adapter registration, capability discovery, pre-execution request validation,
    lifecycle state machine enforcement, result integrity verification, confidence provenance preservation,
    and synthetic mock quarantine safety.
    """

    def __init__(
        self,
        parser: Optional[StructureParser] = None,
        aligner: Optional[PairwiseAligner] = None,
        register_default_adapters: bool = False,
        cache: Optional[Any] = None,
    ):
        self._parser = parser or StructureParser()
        self._aligner = aligner or create_default_pairwise_aligner()
        self._adapters: Dict[str, BaseStructurePredictionAdapter] = {}
        self._records: Dict[str, PredictionRecord] = {}
        self._cache = cache
        self._lock = threading.RLock()

        if register_default_adapters:
            self._register_defaults()

    def _register_defaults(self) -> None:
        """Helper registering standard built-in adapters."""
        from structure_prediction.external_import import ExternalStructureImportAdapter
        from structure_prediction.mock_predictor import MockStructurePredictor

        self.register_adapter(ExternalStructureImportAdapter(parser=self._parser), allow_replace=True)
        self.register_adapter(MockStructurePredictor(), allow_replace=True)

    @classmethod
    def create_default(cls) -> StructurePredictionManager:
        """Factory creating a manager pre-registered with default standard adapters."""
        return cls(register_default_adapters=True)

    # =========================================================================
    # Task A & G: Adapter Registry & Capabilities
    # =========================================================================

    def register_adapter(
        self,
        adapter: BaseStructurePredictionAdapter,
        allow_replace: bool = False,
    ) -> None:
        """
        Registers a structure prediction adapter backend.

        Args:
            adapter: Concrete instance of BaseStructurePredictionAdapter.
            allow_replace: If True, allows replacing an existing adapter with the same predictor name.

        Raises:
            TypeError: If adapter is not an instance of BaseStructurePredictionAdapter.
            ValueError: If adapter predictor name is empty or invalid.
            DuplicatePredictorError: If adapter is already registered and allow_replace is False.
        """
        if not isinstance(adapter, BaseStructurePredictionAdapter):
            raise TypeError(
                f"Adapter must inherit from BaseStructurePredictionAdapter, got {type(adapter).__name__}."
            )

        name = adapter.get_predictor_name()
        if not name or not name.strip():
            raise ValueError("Adapter predictor name cannot be empty.")

        with self._lock:
            if name in self._adapters and not allow_replace:
                raise DuplicatePredictorError(
                    f"Predictor '{name}' is already registered. Set allow_replace=True to override."
                )

            # Validate capabilities consistency
            capabilities = adapter.get_capabilities()
            if capabilities.predictor_name != name:
                raise ValueError(
                    f"Adapter capability predictor_name '{capabilities.predictor_name}' "
                    f"does not match adapter.get_predictor_name() '{name}'."
                )

            self._adapters[name] = adapter

    def unregister_adapter(self, predictor_name: str) -> bool:
        """
        Unregisters a predictor adapter by name.

        Returns:
            True if removed, False if not found.
        """
        with self._lock:
            return self._adapters.pop(predictor_name, None) is not None

    def list_predictors(self) -> List[str]:
        """Returns sorted list of all registered predictor identifiers."""
        with self._lock:
            return sorted(self._adapters.keys())

    def get_available_predictors(self) -> List[str]:
        """Returns sorted list of registered predictors whose runtime environment is available."""
        with self._lock:
            return sorted(
                name for name, adapter in self._adapters.items()
                if adapter.is_available()
            )

    def get_predictor_capabilities(self, predictor_name: str) -> StructurePredictorCapabilities:
        """
        Retrieves the declared capabilities of a registered predictor.

        Raises:
            UnknownPredictorError: If predictor_name is not registered.
        """
        with self._lock:
            if predictor_name not in self._adapters:
                raise UnknownPredictorError(
                    f"Predictor '{predictor_name}' is not registered. Registered predictors: {self.list_predictors()}"
                )
            return self._adapters[predictor_name].get_capabilities()

    def get_adapter(self, predictor_name: str) -> BaseStructurePredictionAdapter:
        """
        Retrieves the adapter instance for a given predictor name.

        Raises:
            UnknownPredictorError: If predictor_name is not registered.
        """
        with self._lock:
            if predictor_name not in self._adapters:
                raise UnknownPredictorError(
                    f"Predictor '{predictor_name}' is not registered. Registered predictors: {self.list_predictors()}"
                )
            return self._adapters[predictor_name]

    def is_predictor_available(self, predictor_name: str) -> bool:
        """
        Checks whether a registered predictor is currently operational and available.

        Raises:
            UnknownPredictorError: If predictor_name is not registered.
        """
        with self._lock:
            if predictor_name not in self._adapters:
                raise UnknownPredictorError(
                    f"Predictor '{predictor_name}' is not registered. Registered predictors: {self.list_predictors()}"
                )
            return self._adapters[predictor_name].is_available()

    # =========================================================================
    # Task B: Pre-Execution Request Validation
    # =========================================================================

    def validate_request(self, request: StructurePredictionRequest) -> None:
        """
        Performs thorough pre-execution validation on a StructurePredictionRequest.

        Validates:
        - Candidate identifier and sequence characters.
        - Cryptographic SHA-256 hash match against input sequence.
        - Predictor registration and backend availability.
        - Sequence length against backend limits.
        - Hardware/environment prerequisites via adapter.validate_environment().
        - Backend-specific request constraints.

        Raises:
            InvalidPredictionRequestError: If request is malformed or hash does not match sequence.
            UnknownPredictorError: If predictor_name is not registered.
            PredictorUnavailableError: If backend is marked unavailable or environment check fails.
            UnsupportedSequenceError: If sequence length exceeds maximum supported length.
        """
        if not isinstance(request, StructurePredictionRequest):
            raise InvalidPredictionRequestError(
                f"Expected StructurePredictionRequest instance, got {type(request).__name__}."
            )

        # 1. Candidate ID and Sequence
        if not request.candidate_id or not request.candidate_id.strip():
            raise InvalidPredictionRequestError("candidate_id cannot be empty or whitespace-only.")

        seq = request.input_sequence
        if not seq or not seq.strip():
            raise InvalidPredictionRequestError("input_sequence cannot be empty.")
        if any(c.isspace() for c in seq):
            raise InvalidPredictionRequestError("input_sequence cannot contain whitespace or line breaks.")
        invalid_chars = [c for c in seq if c not in CANONICAL_AMINO_ACIDS]
        if invalid_chars:
            raise UnsupportedSequenceError(
                f"Sequence contains non-canonical amino acids: {sorted(set(invalid_chars))}."
            )

        # 2. SHA-256 Hash Verification
        computed_hash = hashlib.sha256(seq.encode("utf-8")).hexdigest()
        if request.sequence_sha256 != computed_hash:
            raise InvalidPredictionRequestError(
                f"sequence_sha256 mismatch: request '{request.sequence_sha256}' != computed '{computed_hash}'."
            )

        # 3. Predictor Registration
        with self._lock:
            if request.predictor_name not in self._adapters:
                raise UnknownPredictorError(
                    f"Requested predictor '{request.predictor_name}' is not registered. "
                    f"Available registered predictors: {self.list_predictors()}"
                )
            adapter = self._adapters[request.predictor_name]

        # 4. Predictor Availability
        if not adapter.is_available():
            raise PredictorUnavailableError(
                f"Predictor backend '{request.predictor_name}' is currently unavailable."
            )

        # 5. Environment Validation
        env_ok, env_diagnostics = adapter.validate_environment()
        if not env_ok:
            raise PredictorUnavailableError(
                f"Predictor '{request.predictor_name}' environment validation failed: {env_diagnostics}"
            )

        # 6. Capabilities Constraints (e.g. Max Sequence Length)
        capabilities = adapter.get_capabilities()
        if capabilities.max_sequence_length is not None:
            if len(seq) > capabilities.max_sequence_length:
                raise UnsupportedSequenceError(
                    f"Sequence length ({len(seq)}) exceeds maximum supported length "
                    f"({capabilities.max_sequence_length}) for predictor '{request.predictor_name}'."
                )

        # 7. Adapter-Specific Request Validation
        adapter.validate_request(request)

    # =========================================================================
    # Task C, D, E, F: Prediction Execution & Result Validation
    # =========================================================================

    def predict(
        self,
        request: StructurePredictionRequest,
        allow_mock: bool = False,
        target_id: Optional[str] = None,
    ) -> StructurePredictionResult:
        """
        Executes structure prediction through the explicitly requested adapter backend.

        Coordinates the full lifecycle:
        1. Pre-execution request validation.
        2. Persistent cache lookup (if cache is configured). Returns immediately on cache hit.
        3. Creation of lifecycle record with status 'pending'.
        4. Transition to 'running' with start timestamp.
        5. Invocation of adapter backend.
        6. Post-execution result validation (output file, structure parser, concordance, mock quarantine).
        7. Cache storage (if cache is configured).
        8. Provenance preservation and transition to 'completed'.

        Args:
            request: Validated StructurePredictionRequest specifying predictor_name and candidate_id.
            allow_mock: Explicit opt-in required to allow predictions produced by synthetic mock fixtures.
            target_id: Optional target identifier to associate candidate with target in cache.

        Returns:
            Validated StructurePredictionResult.

        Raises:
            UnknownPredictorError: If predictor_name is not registered.
            PredictorUnavailableError: If predictor backend is unavailable.
            MockContaminationError: If mock structure output is produced when allow_mock=False.
            PredictionOutputValidationError: If output structure is missing, empty, or unparseable.
            SequenceStructureMismatchError: If output structure sequence does not match candidate sequence.
            PredictionFailedError: If backend execution fails.
        """
        self.validate_request(request)

        with self._lock:
            adapter = self._adapters[request.predictor_name]

        # 1. Check persistent cache if configured
        if self._cache is not None:
            pred_ver = adapter.get_predictor_version() if hasattr(adapter, "get_predictor_version") else "1.0.0"
            ckpt_ver = getattr(adapter, "_checkpoint_version", None) or request.prediction_parameters.get("checkpoint_version")
            lookup_res = self._cache.lookup(
                request=request,
                target_id=target_id,
                predictor_version=pred_ver,
                checkpoint_version=ckpt_ver,
            )
            if lookup_res.status == "STRUCTURE_CACHED" and lookup_res.result is not None:
                cached_res = lookup_res.result
                if cached_res.is_mock and not allow_mock:
                    raise MockContaminationError(
                        f"Scientific prediction rejected due to mock quarantine: cached prediction '{cached_res.prediction_id}' "
                        "is flagged as a synthetic mock fixture. Isolated synthetic execution requires explicit 'allow_mock=True'."
                    )
                # Register in manager records for lifecycle tracking
                now = datetime.now(timezone.utc)
                rec = PredictionRecord(
                    prediction_id=cached_res.prediction_id,
                    candidate_id=request.candidate_id,
                    predictor_name=request.predictor_name,
                    status="completed",
                    created_at=now,
                    started_at=now,
                    finished_at=now,
                    request=request,
                    result=cached_res,
                    warnings=cached_res.warnings,
                )
                with self._lock:
                    self._records[cached_res.prediction_id] = rec
                return cached_res

        # Initialize lifecycle record
        now = datetime.now(timezone.utc)
        record_id = f"pred-{uuid.uuid4().hex[:12]}"
        record = PredictionRecord(
            prediction_id=record_id,
            candidate_id=request.candidate_id,
            predictor_name=request.predictor_name,
            status="pending",
            created_at=now,
            request=request,
        )

        with self._lock:
            self._records[record_id] = record

        # Transition: pending -> running
        record.transition_to("running")

        # Execute backend prediction
        try:
            result = adapter.predict(request)
        except Exception as exc:
            record.transition_to("failed", reason=f"Prediction execution failed: {str(exc)}")
            raise

        # Post-execution structural, concordance, and provenance validation
        try:
            validated_result = self._validate_prediction_output(
                request=request,
                result=result,
                adapter=adapter,
                allow_mock=allow_mock,
            )
        except Exception as val_exc:
            record.transition_to("failed", reason=f"Result validation failed: {str(val_exc)}")
            raise

        # Store in cache if configured
        if self._cache is not None and validated_result.prediction_status == "completed":
            try:
                self._cache.store(
                    result=validated_result,
                    target_id=target_id,
                    prediction_parameters=request.prediction_parameters,
                )
            except Exception as cache_err:
                logger.warning("Failed to store completed prediction in cache: %s", str(cache_err))

        # Store validated result and alias prediction_id if adapter assigned its own
        with self._lock:
            if validated_result.prediction_id != record_id:
                # Alias so queries by either manager record_id or adapter prediction_id succeed
                self._records[validated_result.prediction_id] = record

            record.result = validated_result
            record.warnings.extend(validated_result.warnings)
            record.transition_to("completed")

        return validated_result

    def get_cache(self) -> Optional[Any]:
        """Returns the configured persistent structure prediction cache, if any."""
        return self._cache

    def set_cache(self, cache: Optional[Any]) -> None:
        """Sets or removes the persistent structure prediction cache."""
        with self._lock:
            self._cache = cache

    def _validate_prediction_output(
        self,
        request: StructurePredictionRequest,
        result: StructurePredictionResult,
        adapter: BaseStructurePredictionAdapter,
        allow_mock: bool,
    ) -> StructurePredictionResult:
        """
        Validates output structure file, parser concordance, confidence provenance, and mock quarantine.
        """
        # 1. Result Model Validation
        if not isinstance(result, StructurePredictionResult):
            raise PredictionOutputValidationError(
                f"Adapter returned unexpected result type: {type(result).__name__}."
            )

        # 2. Immutable Identity Invariants
        if result.candidate_id != request.candidate_id:
            raise PredictionOutputValidationError(
                f"Result candidate_id '{result.candidate_id}' does not match request '{request.candidate_id}'."
            )
        if result.input_sequence != request.input_sequence:
            raise PredictionOutputValidationError(
                "Result input_sequence was mutated during prediction execution."
            )
        if result.sequence_sha256 != request.sequence_sha256:
            raise PredictionOutputValidationError(
                "Result sequence_sha256 does not match original request sequence hash."
            )
        if result.predictor_name != adapter.get_predictor_name():
            raise PredictionOutputValidationError(
                f"Result predictor_name '{result.predictor_name}' does not match adapter '{adapter.get_predictor_name()}'."
            )

        # 3. Execution Status
        if result.prediction_status == "failed":
            error_msg = "; ".join(result.errors) if result.errors else "Backend prediction failed."
            raise PredictionFailedError(f"Prediction backend reported failure: {error_msg}")

        # 4. Output File Existence and Format
        if result.output_structure_path is None:
            raise PredictionOutputValidationError("Completed prediction result is missing output_structure_path.")

        struct_path = Path(result.output_structure_path)
        if not struct_path.exists():
            raise StructureFileNotFoundError(f"Output structure file does not exist: {struct_path.resolve()}")
        if not struct_path.is_file():
            raise PredictionOutputValidationError(f"Output structure path is not a file: {struct_path.resolve()}")
        if struct_path.stat().st_size == 0:
            raise PredictionOutputValidationError(f"Output structure file is empty (0 bytes): {struct_path.resolve()}")

        if result.output_structure_format not in ("pdb", "mmcif"):
            raise PredictionOutputValidationError(
                f"Unsupported structure format '{result.output_structure_format}'. Must be 'pdb' or 'mmcif'."
            )

        # 5. Structure Parsing & C-alpha Resolution
        try:
            parsed_record = self._parser.parse(
                file_input=struct_path,
                structure_id=request.candidate_id,
                chain_id=result.selected_chain,
            )
        except StructureParsingError as parse_err:
            raise PredictionOutputValidationError(
                f"Failed to parse output structure file '{struct_path.name}': {str(parse_err)}"
            ) from parse_err

        if parsed_record.validation_result.resolved_ca_count == 0:
            raise PredictionOutputValidationError(
                f"Output structure '{struct_path.name}' contains zero resolved C-alpha coordinates."
            )

        # 6. Mock Quarantine Safety
        capabilities = adapter.get_capabilities()
        is_mock_detected = bool(
            result.is_mock
            or parsed_record.metadata.is_mock
            or capabilities.is_mock
        )

        if is_mock_detected and not allow_mock:
            raise MockContaminationError(
                f"Scientific prediction rejected due to mock quarantine: predictor '{adapter.get_predictor_name()}' "
                "or output structure is flagged as a synthetic mock fixture. "
                "Isolated synthetic execution requires explicit 'allow_mock=True'."
            )

        # If allow_mock=True, ensure the result carries the mock flag and quarantine warning
        final_result = result
        if is_mock_detected and allow_mock:
            quarantine_warning = (
                "QUARANTINE WARNING: Prediction was executed with allow_mock=True on a synthetic mock predictor. "
                "Output structure is strictly excluded from scientific comparison and candidate ranking."
            )
            extra_warnings = list(result.warnings)
            if quarantine_warning not in extra_warnings:
                extra_warnings.append(quarantine_warning)
            final_result = result.model_copy(
                update={"is_mock": True, "warnings": extra_warnings}
            )

        # 7. Sequence Concordance
        observed_seq = parsed_record.extracted_sequence
        concordance = align_and_classify_concordance(
            candidate_sequence=request.input_sequence,
            observed_sequence=observed_seq,
            aligner=self._aligner,
        )

        if not concordance["is_alignment_unique"]:
            raise AlignmentAmbiguityError(
                f"Multiple co-optimal sequence alignments detected ({concordance['co_optimal_count']}). "
                "Residue correspondence between candidate and output structure cannot be deterministically resolved."
            )

        if concordance["sequence_mismatch"]:
            mismatch_reasons = []
            if concordance["substitutions"] > 0:
                mismatch_reasons.append(f"{concordance['substitutions']} amino acid substitution(s)")
            if concordance["internal_deletions"] > 0:
                mismatch_reasons.append(f"{concordance['internal_deletions']} internal deletion(s)")
            if concordance["internal_insertions"] > 0:
                mismatch_reasons.append(f"{concordance['internal_insertions']} internal insertion(s)")
            if concordance["extra_n_term"] > 0 or concordance["extra_c_term"] > 0:
                mismatch_reasons.append("extra flanking residues")

            reason_str = ", ".join(mismatch_reasons) if mismatch_reasons else "discordant alignment"
            raise SequenceStructureMismatchError(
                f"Output structure sequence '{observed_seq}' does not match requested candidate sequence "
                f"'{request.input_sequence}' ({reason_str})."
            )

        # 8. Confidence Provenance Safeguards
        cm = final_result.confidence_metadata
        if cm is not None:
            # Prevent illegal promotion on non-mock structures: unverified provenance cannot claim verified pLDDT from arbitrary B-factors
            if not is_mock_detected and cm.confidence_provenance == "unverified" and cm.confidence_available and cm.plddt_source == "b_factor":
                raise PredictionOutputValidationError(
                    "Confidence provenance violation: B-factors cannot be exposed as verified pLDDT when provenance is 'unverified'."
                )

        return final_result

    # =========================================================================
    # Task C & I: Lifecycle Queries & Cancellation
    # =========================================================================

    def get_prediction_status(self, prediction_id: str) -> PredictionStatus:
        """
        Retrieves the current lifecycle status for a given prediction ID.

        Raises:
            KeyError: If prediction_id is not found.
        """
        with self._lock:
            if prediction_id not in self._records:
                raise KeyError(f"Prediction record '{prediction_id}' not found.")
            return self._records[prediction_id].status

    def get_prediction_result(self, prediction_id: str) -> StructurePredictionResult:
        """
        Retrieves the completed StructurePredictionResult for a given prediction ID.

        Raises:
            KeyError: If prediction_id is not found.
            PredictionFailedError: If prediction is in status 'failed', 'pending', or 'running'.
        """
        with self._lock:
            if prediction_id not in self._records:
                raise KeyError(f"Prediction record '{prediction_id}' not found.")
            record = self._records[prediction_id]

            if record.status == "completed" and record.result is not None:
                return record.result
            if record.status == "failed":
                if record.result is not None:
                    return record.result
                error_details = "; ".join(record.errors) if record.errors else "Unknown failure"
                raise PredictionFailedError(f"Prediction '{prediction_id}' failed: {error_details}")

            raise PredictionFailedError(
                f"Prediction '{prediction_id}' is not completed (current status: '{record.status}')."
            )

    def get_prediction_record(self, prediction_id: str) -> PredictionRecord:
        """
        Retrieves the full lifecycle PredictionRecord for a given prediction ID.

        Raises:
            KeyError: If prediction_id is not found.
        """
        with self._lock:
            if prediction_id not in self._records:
                raise KeyError(f"Prediction record '{prediction_id}' not found.")
            return self._records[prediction_id]

    def list_prediction_records(self) -> List[PredictionRecord]:
        """Returns a deduplicated list of all recorded prediction jobs."""
        with self._lock:
            seen_ids = set()
            records = []
            for rec in self._records.values():
                if rec.prediction_id not in seen_ids:
                    seen_ids.add(rec.prediction_id)
                    records.append(rec)
            return records

    def cancel_prediction(self, prediction_id: str) -> None:
        """
        Attempts to cancel a pending prediction.

        Raises:
            KeyError: If prediction_id is not found.
            InvalidLifecycleTransitionError: If the prediction is running (in-flight cancellation not supported)
                                             or already in a terminal state.
        """
        with self._lock:
            if prediction_id not in self._records:
                raise KeyError(f"Prediction record '{prediction_id}' not found.")
            record = self._records[prediction_id]
            record.transition_to("cancelled", reason="User requested cancellation.")
