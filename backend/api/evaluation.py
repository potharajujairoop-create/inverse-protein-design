"""FastAPI router for candidate sequence evaluation, reference comparison, and physicochemical profiling."""
import logging
from typing import List, Dict, Optional, Any, Union
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field

logger = logging.getLogger("backend.api.evaluation")

from sequence_validation.evaluator import CandidateSequenceEvaluator
from sequence_validation.models import (
    CandidateSequenceEvaluation,
    SequenceEvaluationBatchResult,
    CollectionPositionFrequency,
)
from backend.schemas.evaluation import (
    CandidateStructuralEvaluationItem,
    GenerationStructuralEvaluationResponse,
)
from backend.services.evaluation_service import evaluation_service

router = APIRouter(prefix="/api/evaluation", tags=["Candidate Sequence Evaluation"])

# In-memory storage for evaluations and batches (lightweight, zero-DB dependency)
_EVALUATION_STORE: Dict[str, CandidateSequenceEvaluation] = {}
_BATCH_STORE: Dict[str, SequenceEvaluationBatchResult] = {}

_evaluator = CandidateSequenceEvaluator()


class SingleSequenceEvaluationRequest(BaseModel):
    """Request payload for evaluating an individual candidate sequence."""
    sequence: str = Field(..., description="Raw or normalized amino acid sequence")
    candidate_id: Optional[str] = Field(None, description="Optional candidate identifier")
    reference_sequence: Optional[str] = Field(None, description="Optional reference sequence for alignment")
    reference_sequence_id: Optional[str] = Field(None, description="Optional reference structure or sequence ID")
    chain_id: Optional[str] = Field(None, description="Optional chain ID")
    predict_secondary_structure: bool = Field(False, description="If True, includes S4PRED secondary structure prediction")


class BatchEvaluationRequest(BaseModel):
    """Request payload for evaluating a collection of candidate sequences or CandidateRecords."""
    candidates: List[Union[str, Dict[str, Any]]] = Field(
        ...,
        description="List of amino acid sequences or CandidateRecord dict representations"
    )
    reference_sequence: Optional[str] = Field(None, description="Target reference sequence")
    structure_id: Optional[str] = Field(None, description="Target structure identifier")
    selected_chain: Optional[str] = Field(None, description="Target chain ID")
    predict_secondary_structure: bool = Field(False, description="If True, includes S4PRED secondary structure prediction")


class SingleSecondaryStructureRequest(BaseModel):
    """Request payload for dedicated S4PRED secondary structure prediction on a single sequence."""
    sequence: str = Field(..., description="Candidate amino acid sequence")
    candidate_id: Optional[str] = Field(None, description="Optional candidate variant identifier")
    source_models: List[str] = Field(default_factory=list, description="Generating baseline models")
    target_pdb_path: Optional[str] = Field(None, description="Optional path to target reference PDB for P-SEA comparison")
    chain_id: str = Field("A", description="Target chain ID for P-SEA comparison")


class BatchSecondaryStructureRequest(BaseModel):
    """Request payload for dedicated S4PRED secondary structure prediction on a batch of candidates."""
    candidates: List[Union[str, Dict[str, Any]]] = Field(
        ...,
        description="List of sequences, (id, sequence) pairs, or CandidateRecord dicts"
    )
    target_pdb_path: Optional[str] = Field(None, description="Optional path to target reference PDB for P-SEA comparison")
    chain_id: str = Field("A", description="Target chain ID for P-SEA comparison")


class CompositionStatisticsRequest(BaseModel):
    """Request payload for positional residue composition and diversity calculation."""
    sequences: List[str] = Field(..., description="List of candidate sequences to analyze")
    reference_sequence: Optional[str] = Field(None, description="Optional target reference sequence")


@router.post(
    "/sequence",
    response_model=CandidateSequenceEvaluation,
    summary="Evaluate an individual candidate sequence"
)
def evaluate_single_sequence(req: SingleSequenceEvaluationRequest) -> CandidateSequenceEvaluation:
    """Performs sequence validation, reference alignment, composition, and biophysical descriptor calculation."""
    try:
        evaluation = _evaluator.evaluate_candidate(
            candidate=req.sequence,
            reference_sequence=req.reference_sequence,
            reference_sequence_id=req.reference_sequence_id,
            chain_id=req.chain_id,
            candidate_id=req.candidate_id,
            predict_secondary_structure=req.predict_secondary_structure,
        )
        _EVALUATION_STORE[evaluation.evaluation_id] = evaluation
        return evaluation
    except Exception as err:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Candidate sequence evaluation failed: {str(err)}"
        )


@router.post(
    "/batch",
    response_model=SequenceEvaluationBatchResult,
    summary="Evaluate a collection of candidate sequences or records"
)
def evaluate_candidate_batch(req: BatchEvaluationRequest) -> SequenceEvaluationBatchResult:
    """Evaluates a batch of candidates, computing individual evaluations, position frequencies, and population diversity."""
    try:
        batch_result = _evaluator.evaluate_batch(
            candidates=req.candidates,
            reference_sequence=req.reference_sequence,
            structure_id=req.structure_id,
            selected_chain=req.selected_chain,
            predict_secondary_structure=req.predict_secondary_structure,
        )
        _BATCH_STORE[batch_result.batch_id] = batch_result
        for eval_rec in batch_result.evaluations:
            _EVALUATION_STORE[eval_rec.evaluation_id] = eval_rec
        return batch_result
    except Exception as err:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Batch evaluation failed: {str(err)}"
        )


@router.post(
    "/composition",
    summary="Retrieve collection-wide composition statistics and positional frequencies"
)
def calculate_composition_statistics(req: CompositionStatisticsRequest) -> Dict[str, Any]:
    """Computes positional residue distributions, Shannon entropy, and candidate sequence diversity."""
    batch_res = _evaluator.evaluate_batch(
        candidates=req.sequences,
        reference_sequence=req.reference_sequence,
    )
    return {
        "total_candidates": batch_res.total_candidates,
        "valid_candidates": batch_res.valid_candidates,
        "unique_candidates": batch_res.unique_candidates,
        "collection_diversity": batch_res.collection_diversity,
        "position_wise_frequencies": [f.model_dump() for f in batch_res.position_wise_frequencies],
    }


@router.get(
    "/runs/{batch_id}",
    response_model=SequenceEvaluationBatchResult,
    summary="Retrieve evaluation results for a generation run"
)
def get_evaluation_batch(batch_id: str) -> SequenceEvaluationBatchResult:
    """Retrieves a previously computed evaluation batch result by its batch_id."""
    batch = _BATCH_STORE.get(batch_id)
    if not batch:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Evaluation batch '{batch_id}' not found."
        )
    return batch


@router.get(
    "/evaluations/{evaluation_id}",
    response_model=CandidateSequenceEvaluation,
    summary="Retrieve an individual candidate evaluation"
)
def get_candidate_evaluation(evaluation_id: str) -> CandidateSequenceEvaluation:
    """Retrieves an individual candidate evaluation record by its evaluation_id."""
    evaluation = _EVALUATION_STORE.get(evaluation_id)
    if not evaluation:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Candidate evaluation '{evaluation_id}' not found."
        )
    return evaluation


# =============================================================================
# S4PRED Secondary Structure Prediction Endpoints
# =============================================================================

_s4pred_instance: Optional[Any] = None

def _get_s4pred() -> Any:
    global _s4pred_instance
    if _s4pred_instance is None:
        from sequence_generation.s4pred import S4PREDPredictor
        pred = S4PREDPredictor()
        pred.load_model()
        _s4pred_instance = pred
    return _s4pred_instance


@router.post(
    "/secondary-structure/sequence",
    summary="Predict secondary structure for an individual sequence using S4PRED"
)
def predict_sequence_secondary_structure(req: SingleSecondaryStructureRequest) -> Dict[str, Any]:
    """
    Executes S4PRED single-sequence 3-state secondary structure prediction.
    Optionally evaluates P-SEA Q3 agreement if target_pdb_path is provided.
    """
    try:
        predictor = _get_s4pred()
        target_comparison = None
        if req.target_pdb_path:
            from sequence_generation.s4pred import assign_target_psea, compare_prediction_to_target
            assigned_sse, is_resolved, _ = assign_target_psea(req.target_pdb_path, chain_id=req.chain_id)
            # Temporary prediction to compare against target
            temp_pred = predictor.predict_sequence(
                sequence=req.sequence,
                candidate_id=req.candidate_id,
                source_models=req.source_models,
            )
            target_comparison = compare_prediction_to_target(
                predicted_sse=temp_pred.predicted_states,
                target_assigned_sse=assigned_sse,
                is_resolved=is_resolved,
                chain_id=req.chain_id,
            )

        prediction = predictor.predict_sequence(
            sequence=req.sequence,
            candidate_id=req.candidate_id,
            source_models=req.source_models,
            target_comparison=target_comparison,
        )
        return prediction.model_dump()
    except Exception as err:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"S4PRED secondary structure prediction failed: {str(err)}"
        )


@router.post(
    "/secondary-structure/batch",
    summary="Predict secondary structure for a batch of candidate sequences using S4PRED"
)
def predict_batch_secondary_structure(req: BatchSecondaryStructureRequest) -> Dict[str, Any]:
    """
    Executes S4PRED secondary structure prediction across a collection of candidates.
    Optionally evaluates P-SEA Q3 agreement if target_pdb_path is provided.
    """
    try:
        predictor = _get_s4pred()
        target_comparison = None
        if req.target_pdb_path:
            from sequence_generation.s4pred import assign_target_psea, compare_prediction_to_target
            assigned_sse, is_resolved, _ = assign_target_psea(req.target_pdb_path, chain_id=req.chain_id)
            # Run first candidate to derive structural comparison baseline
            first_seq = req.candidates[0] if req.candidates else ""
            if isinstance(first_seq, dict):
                first_seq = first_seq.get("sequence", "")
            if first_seq:
                temp_pred = predictor.predict_sequence(sequence=first_seq)
                target_comparison = compare_prediction_to_target(
                    predicted_sse=temp_pred.predicted_states,
                    target_assigned_sse=assigned_sse,
                    is_resolved=is_resolved,
                    chain_id=req.chain_id,
                )

        batch_result = predictor.predict_batch(
            candidates=req.candidates,
            target_comparison=target_comparison,
        )
        return batch_result.model_dump()
    except Exception as err:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"S4PRED batch secondary structure prediction failed: {str(err)}"
        )


@router.get(
    "/secondary-structure/status",
    summary="Retrieve S4PRED model availability, device, and checkpoint status"
)
def get_s4pred_status() -> Dict[str, Any]:
    """Reports S4PRED initialization status, compute device, and checkpoint presence."""
    try:
        predictor = _get_s4pred()
        return {
            "model_name": "S4PRED-AWD-GRU-Ensemble",
            "is_loaded": predictor.is_loaded,
            "device": str(predictor.device),
            "checkpoint_metadata": predictor._checkpoint_metadata,
        }
    except Exception as err:
        return {
            "model_name": "S4PRED-AWD-GRU-Ensemble",
            "is_loaded": False,
            "error": str(err),
        }


# =============================================================================
# Candidate 3D Structural Evaluation Endpoints
# =============================================================================

@router.post(
    "/structural/generation/{generation_id}",
    response_model=GenerationStructuralEvaluationResponse,
    summary="Evaluate all eligible predicted candidate structures in a generation",
)
def evaluate_generation_structures(
    generation_id: str,
    allow_mock: Optional[bool] = None,
) -> GenerationStructuralEvaluationResponse:
    """
    Evaluates imported ESMFold predicted 3D structures against the original target backbone.

    Scientific Mock Quarantine:
    Public API callers cannot bypass scientific mock quarantine. Mock evaluation is
    strictly disabled (allow_mock=False) regardless of query parameters supplied.
    """
    if allow_mock:
        logger.warning(
            "Public API caller attempted to supply allow_mock=True for generation '%s'. "
            "Mock quarantine bypass is forbidden via the public API.",
            generation_id,
        )
    return evaluation_service.evaluate_generation_candidate_structures(
        generation_id=generation_id,
        allow_mock=False,
    )


@router.get(
    "/structural/generation/{generation_id}",
    response_model=GenerationStructuralEvaluationResponse,
    summary="Retrieve structural evaluation results for all candidates in a generation run",
)
def get_generation_structural_evaluation(
    generation_id: str,
) -> GenerationStructuralEvaluationResponse:
    """
    Retrieves the persisted structural evaluation results for all candidates in a generation job.
    Does not rerun structural comparison during retrieval.
    """
    return evaluation_service.get_generation_structural_evaluation(generation_id=generation_id)


@router.get(
    "/structural/candidate/{candidate_id}",
    response_model=CandidateStructuralEvaluationItem,
    summary="Retrieve stored structural evaluation for an individual candidate",
)
def get_candidate_structural_evaluation(
    candidate_id: str,
) -> CandidateStructuralEvaluationItem:
    """
    Retrieves the previously computed structural evaluation metrics for an individual candidate.
    Does not rerun structural comparison during retrieval.
    """
    return evaluation_service.get_candidate_structural_evaluation(candidate_id=candidate_id)

