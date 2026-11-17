"""IPDP-2 Structure Prediction Framework.

Common interface and models for 3D structure prediction backends and importers.
"""
from __future__ import annotations

from structure_prediction.base_adapter import BaseStructurePredictionAdapter
from structure_prediction.exceptions import (
    APIContractViolationError,
    AlignmentAmbiguityError,
    AmbiguousChainError,
    DuplicatePredictorError,
    InvalidLifecycleTransitionError,
    InvalidPredictionRequestError,
    MockContaminationError,
    ModelLoadingError,
    PAEValidationError,
    PredictionFailedError,
    PredictionOutOfMemoryError,
    PredictionOutputValidationError,
    PredictionTimeoutError,
    PredictorUnavailableError,
    RemoteAuthenticationError,
    RemoteConnectionError,
    RemoteRateLimitError,
    RemoteResponseValidationError,
    RemoteServiceError,
    RemoteTimeoutError,
    SequenceStructureMismatchError,
    StructureFileNotFoundError,
    StructurePredictionError,
    UnknownPredictorError,
    UnsupportedSequenceError,
)
from structure_prediction.external_import import (
    ExternalStructureImportAdapter,
    align_and_classify_concordance,
    create_default_pairwise_aligner,
    validate_pae_matrix_file,
)
from structure_prediction.manager import (
    PredictionRecord,
    StructurePredictionManager,
)
from structure_prediction.mock_predictor import (
    MockStructurePredictor,
    assert_not_mock,
)
from structure_prediction.remote_adapter import (
    RemoteStructurePredictionAdapter,
)
from structure_prediction.batch_exporter import (
    BatchExportCandidate,
    BatchExportError,
    StructurePredictionBatchExporter,
)
from structure_prediction.batch_importer import (
    BatchImportError,
    BatchImportItemResult,
    StructurePredictionBatchImporter,
)
from structure_prediction.cache_key import (
    compute_prediction_cache_key,
    normalize_prediction_parameters,
)
from structure_prediction.prediction_cache import (
    CacheLookupResult,
    CacheLookupStatus,
    StructurePredictionCache,
)
from structure_prediction.zip_security import (
    SecureZipExtractor,
    ZipSecurityViolationError,
)
from structure_prediction.models import (
    ConfidenceMetadata,
    ConfidenceProvenance,
    ConfidenceSource,
    PAEIndexingConvention,
    PAEResidueMappingEntry,
    PredictionStatus,
    StructureFormat,
    StructurePredictionRequest,
    StructurePredictionResult,
    StructurePredictorCapabilities,
)
from structure_prediction.pae_mapping import map_pae_to_residues

__all__ = [
    # Manager & Lifecycle
    "StructurePredictionManager",
    "PredictionRecord",
    # Persistent Cache & Offline Batch
    "StructurePredictionCache",
    "CacheLookupResult",
    "CacheLookupStatus",
    "compute_prediction_cache_key",
    "normalize_prediction_parameters",
    "StructurePredictionBatchExporter",
    "BatchExportCandidate",
    "BatchExportError",
    "StructurePredictionBatchImporter",
    "BatchImportItemResult",
    "BatchImportError",
    "SecureZipExtractor",
    "ZipSecurityViolationError",
    # Base Adapter & Implementations
    "BaseStructurePredictionAdapter",
    "ExternalStructureImportAdapter",
    "RemoteStructurePredictionAdapter",
    "validate_pae_matrix_file",
    "align_and_classify_concordance",
    "create_default_pairwise_aligner",
    "map_pae_to_residues",
    "MockStructurePredictor",
    "assert_not_mock",
    # Models
    "StructurePredictionRequest",
    "StructurePredictionResult",
    "ConfidenceMetadata",
    "StructurePredictorCapabilities",
    "PredictionStatus",
    "StructureFormat",
    "ConfidenceSource",
    "ConfidenceProvenance",
    "PAEIndexingConvention",
    "PAEResidueMappingEntry",
    # Exceptions
    "StructurePredictionError",
    "UnsupportedSequenceError",
    "InvalidPredictionRequestError",
    "PredictorUnavailableError",
    "ModelLoadingError",
    "PredictionTimeoutError",
    "PredictionOutOfMemoryError",
    "PredictionFailedError",
    "PredictionOutputValidationError",
    "SequenceStructureMismatchError",
    "AmbiguousChainError",
    "StructureFileNotFoundError",
    "MockContaminationError",
    "PAEValidationError",
    "AlignmentAmbiguityError",
    "UnknownPredictorError",
    "DuplicatePredictorError",
    "InvalidLifecycleTransitionError",
    "RemoteServiceError",
    "RemoteConnectionError",
    "RemoteTimeoutError",
    "RemoteAuthenticationError",
    "RemoteRateLimitError",
    "RemoteResponseValidationError",
    "APIContractViolationError",
]
