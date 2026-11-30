"""Service layer coordinating baseline sequence generation, multi-model execution, candidate aggregation, and persistence."""

import uuid
import logging
from collections import defaultdict
from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple, Any
from fastapi import HTTPException, status
from sqlalchemy.orm import sessionmaker, Session

from orchestration.orchestrator import UnifiedInverseFoldingOrchestrator, CANONICAL_MODELS
from orchestration.candidate_aggregator import CandidateAggregator
from backend.services.structure_service import structure_service
from backend.schemas.generation import (
    BaselineGenerationRequest,
    ModelExecutionSummary,
    BaselineGenerationResponse,
)
from backend.schemas.candidate import CandidateRecord, ModelProvenanceRecord
from backend.persistence.session import session_scope, get_session_factory
from backend.persistence.models.generation import (
    GenerationModel,
    CandidateModel,
    GenerationCandidateModel,
)
from backend.persistence.repositories.candidate_repo import CandidateRepository
from backend.persistence.repositories.generation_repo import GenerationRepository
from backend.persistence.repositories.structure_repo import StructurePredictionRepository
from structure_evaluation.structure_parser import StructureParser
from pathlib import Path

logger = logging.getLogger("backend.generation_service")

# Documented native score types per model
MODEL_SCORE_NAMES: Dict[str, List[str]] = {
    "proteinsolver": ["pseudo_perplexity", "mean_log_prob"],
    "proteinmpnn": ["nll_score", "sequence_recovery"],
    "esmif1": ["ll_fullseq", "ll_withcoord", "perplexity"],
}


def sanitize_model_error(error_type: Optional[str], raw_error: Optional[str] = None) -> Optional[str]:
    """
    Produce a controlled, domain-level error description free of server filesystem paths.

    Args:
        error_type: Exception class name.
        raw_error: Raw exception message (used only for high-level classification).

    Returns:
        Safe public error description.
    """
    if not error_type and not raw_error:
        return None

    err_type_str = str(error_type or "")
    if err_type_str == "ModelCompatibilityError":
        return "Structure backbone is incompatible with model input requirements."
    elif err_type_str == "ModelLoadingError":
        return "Failed to initialize model neural network weights."
    elif err_type_str == "DeviceNotAvailableError":
        return "Requested compute device is not available on host."
    elif err_type_str == "CandidateGenerationError":
        return "Candidate sequence generation failed during sampling."
    elif err_type_str == "UnsupportedParameterError":
        return "One or more requested generation parameters are unsupported by this model."
    elif "OutOfMemory" in err_type_str or "MemoryError" in err_type_str:
        return "Host memory exhausted during model inference."
    else:
        return "Model execution failed during inverse folding."


class GenerationService:
    """Service orchestrating multi-model baseline inverse folding, candidate collection, and durable persistence."""

    def __init__(
        self,
        orchestrator: Optional[UnifiedInverseFoldingOrchestrator] = None,
        aggregator: Optional[CandidateAggregator] = None,
        session_factory: Optional[sessionmaker[Session]] = None,
    ):
        self._orchestrator = orchestrator
        self._aggregator = aggregator or CandidateAggregator()
        self._session_factory = session_factory
        self._generation_results: Dict[str, BaselineGenerationResponse] = {}

    def set_session_factory(self, session_factory: Optional[sessionmaker[Session]]) -> None:
        """Inject or override the database session factory."""
        self._session_factory = session_factory

    def clear(self) -> None:
        """Reset cached generation results (for test isolation)."""
        self._generation_results.clear()

    def get_orchestrator(self) -> UnifiedInverseFoldingOrchestrator:
        """Lazy access or instantiation of the unified orchestrator."""
        if self._orchestrator is None:
            self._orchestrator = UnifiedInverseFoldingOrchestrator(device="cpu")
        return self._orchestrator

    def generate_baseline(self, request: BaselineGenerationRequest) -> BaselineGenerationResponse:
        """
        Execute multi-model sequence generation across ProteinSolver, ProteinMPNN, and ESM-IF1,
        and atomically persist candidate results and provenance records.

        Args:
            request: Validated BaselineGenerationRequest.

        Returns:
            BaselineGenerationResponse with deduplicated candidates and per-model summaries.

        Raises:
            HTTPException: 404 if structure unknown, 400 if not processed or invalid, 500 if all models fail
                           or if database persistence fails.
        """
        # 1. Verify structure registration
        if not structure_service.get_structure(request.structure_id):
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Structure '{request.structure_id}' not found.",
            )

        # 2. Verify structure preprocessing completion
        if request.structure_id not in structure_service._processed_results:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Structure '{request.structure_id}' has not been processed yet. "
                    f"Call POST /api/structure/{request.structure_id}/process first."
                ),
            )

        processed_result = structure_service.get_internal_processed_result(request.structure_id)

        # 3. Verify structural validation status
        if processed_result.validation_status == "FAILED":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Structure '{request.structure_id}' failed structural validation "
                    f"(status: FAILED) and cannot undergo sequence generation. "
                    f"Validation errors: {processed_result.validation_errors}"
                ),
            )

        # 4. Verify model compatibility flags
        any_compatible = (
            processed_result.proteinsolver_compatible
            or processed_result.proteinmpnn_compatible
            or processed_result.esmif1_compatible
        )
        if not any_compatible:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Structure '{request.structure_id}' backbone is incompatible with all baseline inverse-folding models.",
            )

        # 5. Verify chain selection alignment
        if request.selected_chain_id is not None and request.selected_chain_id != processed_result.selected_chain:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Requested chain '{request.selected_chain_id}' does not match "
                    f"preprocessed chain '{processed_result.selected_chain}'."
                ),
            )

        # 6. Verify model index alignment
        if request.model_index != processed_result.model_id:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Requested model_index {request.model_index} does not match "
                    f"preprocessed model_id {processed_result.model_id}."
                ),
            )

        # 7. Execute all three canonical models automatically (OUTSIDE database transaction)
        orchestrator = self.get_orchestrator()
        logger.info(
            "Executing baseline sequence generation for structure '%s', chain '%s' across models: %s",
            request.structure_id,
            processed_result.selected_chain,
            list(CANONICAL_MODELS),
        )

        try:
            orchestration_result = orchestrator.run(
                structure=processed_result,
                selected_models=list(CANONICAL_MODELS),
                num_candidates=request.num_sequences_per_model,
                temperature=request.temperature,
                random_seed=request.seed,
                device="cpu",
                fixed_positions=request.fixed_positions,
            )
        except Exception as exc:
            logger.error("Orchestrator execution fatal crash for %s: %s", request.structure_id, str(exc), exc_info=True)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Unexpected internal error during multi-model sequence orchestration.",
            )

        # 8. Aggregate and deduplicate candidates preserving provenance (OUTSIDE database transaction)
        aggregation_result = self._aggregator.aggregate(orchestration_result)

        # 9. Format per-model execution summaries with sanitized error descriptions
        model_summaries: Dict[str, ModelExecutionSummary] = {}
        for m_name in CANONICAL_MODELS:
            score_names = MODEL_SCORE_NAMES.get(m_name, [])
            if m_name in orchestration_result.model_results:
                m_res = orchestration_result.model_results[m_name]
                if m_res.status == "failed" and m_res.error_message:
                    logger.error(
                        "Model '%s' failed for structure '%s': %s (type: %s)",
                        m_name,
                        request.structure_id,
                        m_res.error_message,
                        m_res.error_type,
                    )
                safe_err_desc = (
                    sanitize_model_error(m_res.error_type, m_res.error_message)
                    if m_res.status == "failed"
                    else None
                )
                model_summaries[m_name] = ModelExecutionSummary(
                    model_name=m_name,
                    status=m_res.status,
                    is_compatible=m_res.is_compatible,
                    num_candidates_generated=m_res.num_candidates_generated,
                    device_used="cpu",
                    execution_time_seconds=round(m_res.execution_time_seconds, 4),
                    error_type=m_res.error_type,
                    error_message=safe_err_desc,
                    native_score_names=score_names,
                )
            else:
                model_summaries[m_name] = ModelExecutionSummary(
                    model_name=m_name,
                    status="failed",
                    is_compatible=False,
                    num_candidates_generated=0,
                    device_used="cpu",
                    execution_time_seconds=0.0,
                    error_type="MissingExecution",
                    error_message="Model was not executed.",
                    native_score_names=score_names,
                )

        num_successful_models = sum(
            1 for r in orchestration_result.model_results.values() if r.status == "success"
        )
        unique_candidates = aggregation_result.unique_candidates

        # 10. Distinguish failure cases
        if num_successful_models == 0:
            error_details = {
                m: r.error_message
                for m, r in orchestration_result.model_results.items()
                if r.status != "success"
            }
            logger.error(
                "All baseline sequence generators failed for structure '%s'. Internal details: %s",
                request.structure_id,
                error_details,
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="All baseline sequence generators failed. No candidates were produced.",
            )

        # 11. Normalize target sequence and mark identical_to_target on candidates
        norm_target_seq = (processed_result.extracted_sequence or "").strip().upper()
        for cand in unique_candidates:
            norm_cand_seq = (cand.sequence or "").strip().upper()
            cand.identical_to_target = (norm_cand_seq == norm_target_seq)

        novel_candidates_count = sum(1 for c in unique_candidates if not c.identical_to_target)

        if len(unique_candidates) == 0:
            overall_status = "no_candidates_produced"
        else:
            overall_status = orchestration_result.overall_status

        # 12. Construct response DTO
        generation_id = f"gen_{uuid.uuid4().hex[:12]}"
        response = BaselineGenerationResponse(
            generation_id=generation_id,
            structure_id=request.structure_id,
            selected_chain=processed_result.selected_chain,
            model_index=processed_result.model_id,
            target_sequence=processed_result.extracted_sequence,
            target_sequence_length=processed_result.sequence_length,
            overall_status=overall_status,
            total_candidates_generated=aggregation_result.total_candidate_occurrences,
            unique_candidates_count=aggregation_result.unique_sequence_count,
            novel_candidates_count=novel_candidates_count,
            duplicate_candidates_count=aggregation_result.duplicate_occurrences,
            candidates=unique_candidates,
            model_execution_summaries=model_summaries,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )

        # 13. Single Atomic Persistence Transaction
        try:
            with session_scope(self._session_factory) as session:
                cand_repo = CandidateRepository(session)
                gen_repo = GenerationRepository(session)

                prompt_source = f"{request.structure_id}:{processed_result.selected_chain}"[:64]
                db_status = "completed" if overall_status in ("success", "partial_success", "no_candidates_produced") else "failed"

                gen_repo.create(
                    generation_id=generation_id,
                    prompt_source=prompt_source,
                    status=db_status,
                    total_candidates=len(unique_candidates),
                )

                attempt_counts: Dict[Tuple[str, str], int] = {}
                for idx, cand in enumerate(unique_candidates):
                    cand_model, _ = cand_repo.create_or_get(cand.sequence)

                    for prov_idx, prov in enumerate(cand.generation_provenance):
                        prov_key = (cand_model.candidate_id, prov.model_name)
                        attempt_num = attempt_counts.get(prov_key, 0) + 1
                        attempt_counts[prov_key] = attempt_num

                        prov_id = f"prov_{uuid.uuid4().hex}"[:64]
                        temp_val = None
                        if "temperature" in prov.generation_parameters:
                            try:
                                temp_val = float(prov.generation_parameters["temperature"])
                            except (ValueError, TypeError):
                                temp_val = None
                        elif request.temperature is not None:
                            temp_val = float(request.temperature)

                        seed_val = None
                        if "seed" in prov.generation_parameters and prov.generation_parameters["seed"] is not None:
                            try:
                                seed_val = int(prov.generation_parameters["seed"])
                            except (ValueError, TypeError):
                                seed_val = None
                        elif request.seed is not None:
                            seed_val = int(request.seed)

                        meta_payload = {
                            "candidate_order": idx,
                            "identical_to_target": cand.identical_to_target,
                            "occurrence_count": cand.occurrence_count,
                            "duplicate_status": cand.duplicate_status,
                            "validation_status": cand.validation_status,
                            "validation_error": cand.validation_error,
                            "model_scores": cand.model_scores,
                            "source_models": cand.source_models,
                            "generation_types": cand.generation_types,
                            "provenance_record": prov.model_dump(),
                            "run_metadata": {
                                "structure_id": request.structure_id,
                                "selected_chain": processed_result.selected_chain,
                                "model_index": processed_result.model_id,
                                "target_sequence": processed_result.extracted_sequence,
                                "target_sequence_length": processed_result.sequence_length,
                                "overall_status": overall_status,
                                "total_candidates_generated": aggregation_result.total_candidate_occurrences,
                                "unique_candidates_count": aggregation_result.unique_sequence_count,
                                "novel_candidates_count": novel_candidates_count,
                                "duplicate_candidates_count": aggregation_result.duplicate_occurrences,
                                "model_execution_summaries": {
                                    k: v.model_dump() for k, v in model_summaries.items()
                                },
                                "timestamp": response.timestamp,
                            },
                        }

                        gen_repo.add_provenance(
                            provenance_id=prov_id,
                            generation_id=generation_id,
                            candidate_id=cand_model.candidate_id,
                            generator_name=prov.model_name,
                            attempt_number=attempt_num,
                            model_name=prov.model_name,
                            model_version="1.0.0",
                            temperature=temp_val,
                            seed=seed_val,
                            score=prov.raw_score,
                            raw_metadata=meta_payload,
                        )
        except Exception as exc:
            logger.error(
                "Failed to persist generation results for '%s' to database: %s",
                generation_id,
                str(exc),
                exc_info=True,
            )
            self._generation_results.pop(generation_id, None)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to persist sequence generation results to durable storage.",
            )

        # Cache only after transaction successfully commits
        self._generation_results[generation_id] = response
        return response

    def get_generation(self, generation_id: str) -> BaselineGenerationResponse:
        """
        Retrieve a previously completed generation run by ID.
        Checks in-memory cache first; falls back to durable database reconstruction.

        Args:
            generation_id: Unique generation identifier.

        Returns:
            BaselineGenerationResponse.

        Raises:
            HTTPException: 404 if not found in memory or database.
        """
        if generation_id in self._generation_results:
            return self._generation_results[generation_id]

        with session_scope(self._session_factory) as session:
            gen_repo = GenerationRepository(session)
            gen_model = gen_repo.get_by_id(generation_id)
            if gen_model is None:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Generation run '{generation_id}' not found.",
                )

            prov_records = gen_repo.get_provenance_records(generation_id)
            reconstructed = self._reconstruct_from_persistence(gen_model, prov_records)

        self._generation_results[generation_id] = reconstructed
        return reconstructed

    def get_telemetry_summary(self) -> Dict[str, Any]:
        """
        Retrieves real database-backed platform telemetry across all generations,
        candidates, prediction statuses, evaluations, and Pareto fronts.
        """
        with session_scope(self._session_factory) as session:
            from sqlalchemy import select, func, desc
            from backend.persistence.models import (
                GenerationModel,
                CandidateModel,
                GenerationCandidateModel,
                StructurePredictionModel,
                StructuralEvaluationModel,
                RankingRunModel,
            )

            total_gens = session.scalar(select(func.count(GenerationModel.generation_id))) or 0
            total_cands = session.scalar(select(func.count(CandidateModel.candidate_id))) or 0
            total_preds = session.scalar(
                select(func.count(StructurePredictionModel.prediction_id)).where(StructurePredictionModel.status == "completed")
            ) or 0
            total_evals = session.scalar(
                select(func.count(StructuralEvaluationModel.evaluation_id)).where(StructuralEvaluationModel.evaluation_status == "evaluated")
            ) or 0
            total_rankings = session.scalar(select(func.count(RankingRunModel.ranking_run_id))) or 0

            # Fetch recent generations
            recent_gen_models = list(
                session.scalars(
                    select(GenerationModel).order_by(desc(GenerationModel.created_at)).limit(10)
                ).all()
            )

            recent_list = []
            for gm in recent_gen_models:
                gid = gm.generation_id
                num_cands = gm.total_candidates or 0

                num_p = session.scalar(
                    select(func.count(StructurePredictionModel.prediction_id))
                    .join(GenerationCandidateModel, StructurePredictionModel.candidate_id == GenerationCandidateModel.candidate_id)
                    .where(GenerationCandidateModel.generation_id == gid, StructurePredictionModel.status == "completed")
                ) or 0

                num_e = session.scalar(
                    select(func.count(StructuralEvaluationModel.evaluation_id))
                    .join(GenerationCandidateModel, StructuralEvaluationModel.candidate_id == GenerationCandidateModel.candidate_id)
                    .where(GenerationCandidateModel.generation_id == gid, StructuralEvaluationModel.evaluation_status == "evaluated")
                ) or 0

                latest_rr = session.scalars(
                    select(RankingRunModel).where(RankingRunModel.generation_id == gid).order_by(desc(RankingRunModel.created_at)).limit(1)
                ).first()

                recent_list.append({
                    "generation_id": gid,
                    "target": gm.prompt_source or "unknown",
                    "status": gm.status,
                    "total_candidates": num_cands,
                    "predicted_structures_count": num_p,
                    "structural_evaluations_count": num_e,
                    "latest_ranking_profile": latest_rr.profile_id if latest_rr else None,
                    "latest_ranking_status": latest_rr.status if latest_rr else None,
                    "total_fronts": latest_rr.total_fronts if latest_rr else 0,
                    "eligible_candidates": latest_rr.eligible_candidates if latest_rr else 0,
                    "created_at": gm.created_at.isoformat() if gm.created_at else None,
                })

            active_gen = recent_list[0] if recent_list else None

            return {
                "total_generations": total_gens,
                "total_candidates": total_cands,
                "total_structure_predictions": total_preds,
                "total_structural_evaluations": total_evals,
                "total_ranking_runs": total_rankings,
                "active_generation": active_gen,
                "recent_generations": recent_list,
            }

    def _reconstruct_from_persistence(
        self,
        gen_model: GenerationModel,
        prov_records: List[GenerationCandidateModel],
    ) -> BaselineGenerationResponse:
        """Reconstruct BaselineGenerationResponse from persisted GenerationModel and provenance records."""
        if not prov_records:
            parts = gen_model.prompt_source.split(":")
            struct_id = parts[0] if parts else "unknown"
            chain_id = parts[1] if len(parts) > 1 else "A"
            return BaselineGenerationResponse(
                generation_id=gen_model.generation_id,
                structure_id=struct_id,
                selected_chain=chain_id,
                model_index=0,
                target_sequence="",
                target_sequence_length=0,
                overall_status="no_candidates_produced" if gen_model.status == "completed" else "failed",
                total_candidates_generated=0,
                unique_candidates_count=0,
                novel_candidates_count=0,
                duplicate_candidates_count=0,
                candidates=[],
                model_execution_summaries={},
                timestamp=gen_model.created_at.isoformat() if gen_model.created_at else datetime.now(timezone.utc).isoformat(),
            )

        first_meta = prov_records[0].raw_metadata or {}
        run_meta = first_meta.get("run_metadata", {})

        grouped_prov: Dict[str, List[GenerationCandidateModel]] = defaultdict(list)
        for p in prov_records:
            grouped_prov[p.candidate_id].append(p)

        candidates_with_order: List[Tuple[int, CandidateRecord]] = []
        for cand_id, p_list in grouped_prov.items():
            first_p = p_list[0]
            p_meta = first_p.raw_metadata or {}
            cand_order = p_meta.get("candidate_order", 0)
            cand_model = first_p.candidate

            prov_records_schema: List[ModelProvenanceRecord] = []
            for p in p_list:
                item_meta = p.raw_metadata or {}
                if "provenance_record" in item_meta:
                    prov_records_schema.append(ModelProvenanceRecord(**item_meta["provenance_record"]))
                else:
                    prov_records_schema.append(
                        ModelProvenanceRecord(
                            model_name=p.model_name,  # type: ignore[arg-type]
                            generation_type="ordinary",
                            raw_score=p.score,
                            generation_parameters={
                                "temperature": p.temperature,
                                "seed": p.seed,
                            },
                            timestamp=p.created_at.isoformat() if p.created_at else datetime.now(timezone.utc).isoformat(),
                        )
                    )

            display_cand_id = f"cand_{cand_model.sequence_sha256[:12]}"

            cand_rec = CandidateRecord(
                candidate_id=display_cand_id,
                sequence=cand_model.sequence_text,
                sequence_length=cand_model.sequence_length,
                source_models=p_meta.get("source_models", sorted(list({p.model_name for p in p_list}))),
                generation_types=p_meta.get("generation_types", ["ordinary"]),
                generation_provenance=prov_records_schema,
                model_scores=p_meta.get("model_scores", {p.model_name: p.score for p in p_list}),
                validation_status=p_meta.get("validation_status", "valid"),
                validation_error=p_meta.get("validation_error"),
                duplicate_status=p_meta.get("duplicate_status", len(p_list) > 1),
                occurrence_count=p_meta.get("occurrence_count", len(p_list)),
                identical_to_target=p_meta.get("identical_to_target", False),
            )

            # Durable prediction recovery for previously persisted or imported predictions
            try:
                with session_scope(self._session_factory) as pred_sess:
                    s_repo = StructurePredictionRepository(pred_sess)
                    history = s_repo.list_history(cand_model.candidate_id, "esmfold")
                    for r in history:
                        if r.status != "completed" or r.predictor_name != "esmfold":
                            continue
                        if r.is_mock:
                            continue
                        r_meta = r.execution_metadata if isinstance(r.execution_metadata, dict) else {}
                        if r_meta.get("generation_id") != gen_model.generation_id:
                            continue
                        if not r.output_structure_path:
                            continue

                        # Verify physical PDB existence, non-emptiness, path containment, and parseable sequence concordance
                        pred_root = Path("results/predicted_structures").resolve()
                        raw_p = Path(r.output_structure_path)
                        full_p = raw_p.resolve() if raw_p.is_absolute() else (pred_root / raw_p).resolve()
                        try:
                            full_p.relative_to(pred_root)
                        except ValueError:
                            continue
                        if not full_p.is_file() or full_p.stat().st_size == 0:
                            continue

                        try:
                            parser = StructureParser()
                            rec = parser.parse(full_p, candidate_sequence=cand_model.sequence_text)
                            if not rec.validation_result.structure_valid or rec.validation_result.sequence_concordance != 1.0:
                                continue
                            if rec.extracted_sequence != cand_model.sequence_text:
                                continue
                        except Exception as parse_err:
                            logger.warning(f"Structure verification failed for {full_p}: {parse_err}")
                            continue

                        cand_rec.structure_prediction_status = "completed"
                        cand_rec.prediction_id = r.prediction_id
                        cand_rec.predicted_structure_path = r.output_structure_path
                        cand_rec.structural_metrics.mean_plddt = r.mean_plddt
                        cand_rec.structural_metrics.is_mock = r.is_mock
                        break
            except Exception as pred_err:
                logger.debug(f"Persistence lookup for prediction of {display_cand_id} failed: {pred_err}")

            candidates_with_order.append((cand_order, cand_rec))

        candidates_with_order.sort(key=lambda x: x[0])
        ordered_candidates = [cand for _, cand in candidates_with_order]

        summaries_dict: Dict[str, ModelExecutionSummary] = {}
        raw_summaries = run_meta.get("model_execution_summaries", {})
        for m_name, s_data in raw_summaries.items():
            summaries_dict[m_name] = ModelExecutionSummary(**s_data)

        return BaselineGenerationResponse(
            generation_id=gen_model.generation_id,
            structure_id=run_meta.get("structure_id", gen_model.prompt_source.split(":")[0]),
            selected_chain=run_meta.get("selected_chain", "A"),
            model_index=run_meta.get("model_index", 0),
            target_sequence=run_meta.get("target_sequence", ""),
            target_sequence_length=run_meta.get("target_sequence_length", 0),
            overall_status=run_meta.get("overall_status", "success"),
            total_candidates_generated=run_meta.get("total_candidates_generated", gen_model.total_candidates),
            unique_candidates_count=run_meta.get("unique_candidates_count", len(ordered_candidates)),
            novel_candidates_count=run_meta.get("novel_candidates_count", sum(1 for c in ordered_candidates if not c.identical_to_target)),
            duplicate_candidates_count=run_meta.get("duplicate_candidates_count", 0),
            candidates=ordered_candidates,
            model_execution_summaries=summaries_dict,
            timestamp=run_meta.get("timestamp", gen_model.created_at.isoformat() if gen_model.created_at else datetime.now(timezone.utc).isoformat()),
        )


# Singleton instance
generation_service = GenerationService()
