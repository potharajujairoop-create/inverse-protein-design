# PHASE 6D.3.4 — STRUCTURE PREDICTION MANAGER IMPLEMENTATION REPORT

## 1. EXECUTIVE SUMMARY

Phase 6D.3.4 delivers the central `StructurePredictionManager` for the IPDP-2 inverse protein design platform. The manager acts as the backend-agnostic coordination layer responsible for adapter registration, capability discovery, pre-execution request validation, lifecycle state-machine enforcement, structural output validation, scientific mock quarantine, confidence provenance preservation, and error diagnostics.

### Core Architectural Flow
```mermaid
flowchart TD
    Req[User Request: StructurePredictionRequest] --> Mgr[StructurePredictionManager]
    Mgr --> PreVal[Pre-Execution Validation: Sequences, SHA-256, Caps, Environment]
    PreVal --> Reg[Adapter Registry Lookup]
    Reg --> Sel[Selected Adapter: e.g. ExternalImport / Mock]
    Sel --> Exec[Prediction Execution: Output Generation]
    Exec --> OutVal[Structure & Output Validation: StructureParser, Cα Coordinates]
    OutVal --> ConcVal[Sequence Concordance & Alignment Validation]
    ConcVal --> ProvVal[Provenance Validation: Mock Quarantine & Confidence Tiers]
    ProvVal --> Res[Validated StructurePredictionResult]
```

---

## 2. MANAGER ARCHITECTURE & INTERFACE

The implementation lives in [`structure_prediction/manager.py`](file:///d:/IPDP-2/structure_prediction/manager.py).

### 2.1 Public Manager API
- `register_adapter(adapter: BaseStructurePredictionAdapter, allow_replace: bool = False) -> None`:
  Registers an adapter backend. Validates type inheritance and capability consistency. Rejects duplicates unless `allow_replace=True` with `DuplicatePredictorError`.
- `unregister_adapter(predictor_name: str) -> bool`:
  Removes a registered adapter. Returns `True` if found, `False` otherwise.
- `list_predictors() -> List[str]`:
  Returns sorted list of registered predictor identifiers.
- `get_available_predictors() -> List[str]`:
  Returns sorted list of registered predictors currently available in the runtime environment (`is_available() == True`).
- `get_predictor_capabilities(predictor_name: str) -> StructurePredictorCapabilities`:
  Returns the declared capabilities and hardware requirements for a predictor. Raises `UnknownPredictorError` if unregistered.
- `get_adapter(predictor_name: str) -> BaseStructurePredictionAdapter`:
  Retrieves the underlying adapter instance. Raises `UnknownPredictorError` if unregistered.
- `is_predictor_available(predictor_name: str) -> bool`:
  Checks runtime availability. Raises `UnknownPredictorError` if unregistered.
- `validate_request(request: StructurePredictionRequest) -> None`:
  Executes pre-prediction validation against registered backend constraints without mutating or modifying sequences.
- `predict(request: StructurePredictionRequest, allow_mock: bool = False) -> StructurePredictionResult`:
  Coordinates the full prediction lifecycle from request validation to output and provenance validation.
- `get_prediction_status(prediction_id: str) -> PredictionStatus`:
  Retrieves current lifecycle status (`pending`, `running`, `completed`, `failed`, `cancelled`).
- `get_prediction_result(prediction_id: str) -> StructurePredictionResult`:
  Retrieves completed prediction result. Raises `PredictionFailedError` if in non-completed or failed status.
- `get_prediction_record(prediction_id: str) -> PredictionRecord`:
  Retrieves full lifecycle tracking record.
- `list_prediction_records() -> List[PredictionRecord]`:
  Returns all registered prediction records.
- `cancel_prediction(prediction_id: str) -> None`:
  Cancels a `pending` prediction job. Raises `InvalidLifecycleTransitionError` if running or terminal.
- `create_default() -> StructurePredictionManager`:
  Factory method pre-registering default built-in adapters (`ExternalStructureImportAdapter` and `MockStructurePredictor`).

---

## 3. PRE-EXECUTION REQUEST VALIDATION

Before delegating to an adapter, `StructurePredictionManager.validate_request()` enforces:
1. **Candidate ID**: Non-empty, non-whitespace string.
2. **Amino Acid Sequence**: Strict validation against standard canonical amino acids (`CANONICAL_AMINO_ACIDS`). Whitespace, line breaks, and non-canonical characters raise `UnsupportedSequenceError` or `InvalidPredictionRequestError`. No silent truncation, padding, or mutation.
3. **Cryptographic Integrity**: Computed SHA-256 hash must strictly match `request.sequence_sha256`. Mismatches raise `InvalidPredictionRequestError`.
4. **Predictor Selection**: Explicit predictor name required. If unregistered, raises `UnknownPredictorError`. No silent fallback or auto-substitution.
5. **Runtime Availability**: Verifies `adapter.is_available()`. Unconfigured backends raise `PredictorUnavailableError`.
6. **Environment Validation**: Calls `adapter.validate_environment()`. Missing GPU, dependencies, or checkpoints raise `PredictorUnavailableError`.
7. **Sequence Length Constraints**: Checks against `capabilities.max_sequence_length`. Sequences exceeding limits raise `UnsupportedSequenceError`.
8. **Adapter Request Validation**: Calls `adapter.validate_request(request)`.

---

## 4. LIFECYCLE STATE MACHINE

The lifecycle is modeled via [`PredictionRecord`](file:///d:/IPDP-2/structure_prediction/manager.py#L42-L115) tracking:
- `prediction_id`: Unique identifier (e.g. `pred-xxxxxxxxxxxx` and adapter-level alias).
- `candidate_id`: Target candidate identifier.
- `predictor_name`: Target backend.
- `status`: One of `pending`, `running`, `completed`, `failed`, `cancelled`.
- Timestamps: `created_at` (request ingestion), `started_at` (execution start), `finished_at` (terminal transition).
- `errors` and `warnings`: Diagnostic context distinguishing execution failures from validation failures.

### Transition Rules
```
pending ──> running ──> completed
   │           │
   │           └──> failed
   │
   └──> cancelled
```
- In-flight cancellation from `running` to `cancelled` is rejected with `InvalidLifecycleTransitionError` because synchronous adapter backends do not support async thread termination.
- Terminal states (`completed`, `failed`, `cancelled`) are strictly immutable; any attempted transition raises `InvalidLifecycleTransitionError`.

---

## 5. RESULT & OUTPUT VALIDATION

Every prediction output undergoes strict multi-stage validation before being marked `completed`:
1. **Result Model Integrity**: Must be a valid `StructurePredictionResult`.
2. **Identity Preservation**: Output candidate ID, sequence, sequence SHA-256, predictor name, and predictor version must match the request and adapter exactly.
3. **File System Verification**: Output structure file must exist, be a readable file, and have non-zero size. Format must be `pdb` or `mmcif`.
4. **Structural Parser Validation**: Parsed with [`StructureParser`](file:///d:/IPDP-2/structure_evaluation/structure_parser.py). Must contain valid protein residues and at least one resolved C$\alpha$ coordinate.
5. **Mock Quarantine Enforcement**:
   - If output, parsed metadata, or adapter capability has `is_mock=True` and `allow_mock=False`:
     Prediction is marked `failed` and raises [`MockContaminationError`](file:///d:/IPDP-2/structure_prediction/exceptions.py).
   - If `allow_mock=True`: Result is marked `is_mock=True` and an immutable quarantine warning is injected into `warnings`.
6. **Sequence Concordance**:
   - Compared against candidate sequence using [`align_and_classify_concordance()`](file:///d:/IPDP-2/structure_prediction/external_import.py).
   - Amino acid substitutions, internal deletions, internal insertions, or extra flanking residues raise [`SequenceStructureMismatchError`](file:///d:/IPDP-2/structure_prediction/exceptions.py).
   - Co-optimal alignment ambiguities raise [`AlignmentAmbiguityError`](file:///d:/IPDP-2/structure_prediction/exceptions.py).
   - Terminal unmodeled coverage is allowed only if 100% aligned identity is verified.
7. **Failure Differentiation**:
   - Adapter crash / exception: Recorded as `Prediction execution failed: <details>`.
   - Output/parser/concordance mismatch: Recorded as `Result validation failed: <details>`.

---

## 6. CONFIDENCE & PROVENANCE SAFEGUARDS

The manager preserves the scientific confidence provenance model established in Phase 6D.3.3.4:
1. **No Silent Promotion**:
   - `unverified` provenance is never promoted to `user_declared` or `adapter_verified`.
   - `user_declared` provenance is never promoted to `adapter_verified`.
   - Request metadata cannot force an adapter's `unverified` output to become `adapter_verified`.
2. **B-Factor Protection**:
   - Arbitrary PDB B-factors in unverified structures are strictly prevented from being exposed as valid pLDDT.
   - Numeric ranges of 0–100 are not accepted as proof of pLDDT unless explicit provenance is declared.
3. **Mock Synthetic Protection**:
   - Synthetic mock confidence generated by test doubles remains flagged as synthetic mock values (`is_mock=True`).
   - Mock confidence values cannot enter production ranking or candidate evaluation.
4. **Adapter Trust Boundary**:
   - `adapter_verified` denotes a trusted assertion produced by an authenticated prediction adapter runtime, not an autonomous cryptographic verification.
   - User request metadata and adapter output metadata are strictly isolated.
5. **PAE Metadata Integrity**:
   - Preserves `pae_matrix_path`, `pae_indexing_convention` (`candidate_sequence` vs `structure_residue_order`), `pae_mapped_residues`, and `pae_unmapped_indices` without modification, truncation, or row shifting.

---

## 7. PERSISTENCE & CONCURRENCY SCOPE

- **In-Memory Store**: Prediction records and registered adapters are held in memory using thread-safe locking (`threading.RLock`).
- **Lifetime**: Scoped to the process lifetime of the manager instance.
- **External Persistence**: Database storage, background job queues, and cross-process IPC are deferred to future operational pipeline phases.

---

## 8. TEST VERIFICATION & COVERAGE

A dedicated test suite [`tests/structure_prediction/test_manager.py`](file:///d:/IPDP-2/tests/structure_prediction/test_manager.py) containing 26 focused tests was implemented and verified:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/structure_prediction/test_manager.py -v
```

### Verified Test Cases
1. `test_register_and_list_adapters`: Registration and name listing.
2. `test_reject_duplicate_registration_without_allow_replace`: Duplicate rejection and replacement flag.
3. `test_register_rejects_invalid_adapter_type`: Rejection of non-adapter classes.
4. `test_unregister_adapter`: Safe unregistration and return codes.
5. `test_get_predictor_capabilities`: Capability retrieval and unknown predictor error.
6. `test_get_available_predictors_and_availability_toggle`: Runtime availability tracking.
7. `test_validate_request_valid`: Request validation success.
8. `test_validate_request_unknown_predictor`: Rejection of unregistered backends.
9. `test_validate_request_unavailable_predictor`: Rejection of offline backends.
10. `test_validate_request_sequence_length_exceeded`: Max sequence length rejection.
11. `test_validate_request_sequence_hash_mismatch`: SHA-256 hash mismatch detection.
12. `test_lifecycle_record_valid_transitions`: Pending -> running -> completed state transitions.
13. `test_lifecycle_cancellation_from_pending`: Pending cancellation with timestamp.
14. `test_lifecycle_rejects_cancellation_while_running`: Rejection of in-flight cancellation.
15. `test_lifecycle_protects_terminal_states`: Terminal state transition protection.
16. `test_mock_prediction_rejected_in_production_mode`: Default mock rejection (`allow_mock=False`).
17. `test_mock_prediction_succeeds_with_explicit_allow_mock`: Isolated mock execution with quarantine.
18. `test_external_import_prediction_workflow`: Authentic structure import through manager.
19. `test_missing_output_structure_raises`: File not found error handling and lifecycle failure.
20. `test_sequence_structure_mismatch_raises`: Concordance mismatch rejection.
21. `test_unverified_confidence_provenance_not_promoted`: Preservation of unverified tier.
22. `test_query_unknown_prediction_id_raises_keyerror`: Actionable error for unknown prediction IDs.
23. `test_create_default_manager_factory`: Factory method verification.
24. `test_get_prediction_result_states`: Result retrieval across running, failed, and completed states.
25. `test_cancel_prediction_workflow`: Pending cancellation and double-cancellation protection.
26. `test_manager_preserves_pae_metadata_workflow`: PAE matrix and residue mapping preservation.

### Subsystem Test Results
- `tests/structure_prediction/`: **111 passed, 2 warnings in 1.21s**
- `tests/structure_evaluation/`: **60 passed, 3 warnings in 0.71s**
