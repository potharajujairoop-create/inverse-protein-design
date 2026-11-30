"""Service layer coordinating candidate property predictions (solubility and thermostability) and durable persistence.

Connects the verified NetSolP and TmProt property predictors to generated protein candidates.
Guarantees:
- Candidate identity and sequence preservation with canonical database candidate ID resolution.
- Candidate generator provenance preservation (source_models, model_scores, generation_provenance).
- Independent biophysical property evaluation, durable SQLite persistence, and provenance tracking.
- Partial failure isolation (failures on one candidate or predictor do not affect others).
- Sequence duplicate disambiguation by candidate_id.
- Strict mock isolation (public production calls reject mock doubles unless explicitly permitted).
- Zero arbitrary score blending (thermostability in °C and solubility in [0.0, 1.0] remain separate).
- Atomic persistence with transactional rollback and cache coherence.
"""

from __future__ import annotations

import logging
import uuid
import hashlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

from fastapi import HTTPException, status
from sqlalchemy.orm import sessionmaker, Session

from backend.schemas.candidate import (
    CandidateRecord,
    PropertyPredictionMetrics,
)
from backend.schemas.property import (
    BatchPropertyPredictionResponse,
    BatchPredictionStatus,
    CandidatePropertyPredictionResult,
    PropertyScoreResult,
    build_candidate_property_prediction,
)
from backend.services.generation_service import (
    GenerationService,
    generation_service as default_generation_service,
)
from backend.persistence.session import session_scope
from backend.persistence.models.generation import CandidateModel
from backend.persistence.models.property import PropertyPredictionModel
from backend.persistence.repositories.candidate_repo import (
    CandidateRepository,
    CandidateSequenceCollisionError,
)
from backend.persistence.repositories.property_repo import PropertyPredictionRepository
from property_prediction.solubility.netsolp_adapter import NetSolPAdapter
from property_prediction.thermostability.batch_exporter import TmProtBatchExporter
from property_prediction.thermostability.batch_importer import TmProtBatchImporter
from property_prediction.thermostability.exceptions import (
    TmProtBatchImportError,
    TmProtCandidateMappingError,
    TmProtSequenceMismatchError,
    TmProtScoreValidationError,
)
from property_prediction.thermostability.schemas import (
    TmProtExportManifest,
    TmProtBatchImportResponse,
)

logger = logging.getLogger("backend.services.property_service")

# Default maximum upload size for remote property prediction imports (50 MB)
DEFAULT_MAX_PROPERTY_UPLOAD_SIZE: int = 50 * 1024 * 1024


def _parse_iso_timestamp(ts: Optional[str]) -> Optional[datetime]:
    """Parse ISO 8601 string to timezone-aware UTC datetime."""
    if not ts:
        return None
    try:
        clean_ts = ts.strip()
        if clean_ts.endswith("Z"):
            clean_ts = clean_ts[:-1] + "+00:00"
        dt = datetime.fromisoformat(clean_ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


def _resolve_candidate_model(
    cand_repo: CandidateRepository,
    session: Session,
    cand: CandidateRecord,
) -> CandidateModel:
    """
    Resolves or inserts the canonical CandidateModel corresponding to a CandidateRecord.
    
    Guarantees:
    - Resolves public 17-char or canonical 69-char IDs safely.
    - Verifies sequence consistency; raises CandidateSequenceCollisionError on mismatch.
    - Propagates CandidateSequenceCollisionError on ambiguous prefix collisions.
    - Returns a CandidateModel whose candidate_id is strictly the 69-character canonical ID.
    """
    clean_seq = (cand.sequence or "").strip().upper()
    seq_sha = hashlib.sha256(clean_seq.encode("utf-8")).hexdigest()
    canonical_id = f"cand_{seq_sha}"

    # Try resolving by candidate_id first
    cand_model = cand_repo.get_by_id(cand.candidate_id)
    if cand_model is not None:
        if cand_model.sequence_text != clean_seq:
            raise CandidateSequenceCollisionError(
                candidate_id=cand.candidate_id,
                existing_sequence=cand_model.sequence_text,
                incoming_sequence=clean_seq,
            )
        return cand_model

    # If not found by candidate_id, try by canonical ID
    cand_model = cand_repo.get_by_id(canonical_id)
    if cand_model is not None:
        if cand_model.sequence_text != clean_seq:
            raise CandidateSequenceCollisionError(
                candidate_id=canonical_id,
                existing_sequence=cand_model.sequence_text,
                incoming_sequence=clean_seq,
            )
        return cand_model

    # Insert new candidate model
    cand_model = CandidateModel(
        candidate_id=canonical_id,
        sequence_sha256=seq_sha,
        sequence_text=clean_seq,
        sequence_length=len(clean_seq),
    )
    session.add(cand_model)
    session.flush()
    return cand_model


class PropertyService:
    """Service coordinating candidate-level biophysical property prediction, tracking, and durable persistence."""

    def __init__(
        self,
        netsolp_adapter: Optional[NetSolPAdapter] = None,
        tmprot_exporter: Optional[TmProtBatchExporter] = None,
        tmprot_importer: Optional[TmProtBatchImporter] = None,
        generation_service_instance: Optional[GenerationService] = None,
        max_upload_size: Optional[int] = None,
        session_factory: Optional[sessionmaker[Session]] = None,
    ):
        self._netsolp_adapter = netsolp_adapter
        self._tmprot_exporter = tmprot_exporter
        self._tmprot_importer = tmprot_importer
        self._generation_service = generation_service_instance or default_generation_service
        self._max_upload_size = max_upload_size
        self._session_factory = session_factory
        self._export_manifests: Dict[str, TmProtExportManifest] = {}
        self._export_bundles: Dict[str, Path] = {}
        self._cached_candidate_results: Dict[Tuple[str, str], CandidatePropertyPredictionResult] = {}
        self._batch_results: Dict[str, BatchPropertyPredictionResponse] = {}

    def set_session_factory(self, session_factory: Optional[sessionmaker[Session]]) -> None:
        """Inject or override the database session factory."""
        self._session_factory = session_factory

    def clear(self) -> None:
        """Reset internal caches (for test isolation)."""
        self._export_manifests.clear()
        self._export_bundles.clear()
        self._cached_candidate_results.clear()
        self._batch_results.clear()
        self._max_upload_size = None

    @property
    def max_upload_size(self) -> int:
        """Effective maximum upload size in bytes (env var or configured)."""
        import os
        env_val = os.getenv("IPDP_MAX_PROPERTY_UPLOAD_SIZE_BYTES") or os.getenv("PROPERTY_MAX_UPLOAD_SIZE_BYTES")
        if env_val:
            try:
                val = int(env_val.strip())
                if val > 0:
                    return val
            except ValueError:
                pass
        if self._max_upload_size is not None:
            return self._max_upload_size
        return DEFAULT_MAX_PROPERTY_UPLOAD_SIZE

    @max_upload_size.setter
    def max_upload_size(self, val: Optional[int]) -> None:
        self._max_upload_size = val

    @property
    def netsolp_adapter(self) -> NetSolPAdapter:
        """Lazy-initialized NetSolP adapter instance."""
        if self._netsolp_adapter is None:
            self._netsolp_adapter = NetSolPAdapter()
        return self._netsolp_adapter

    @property
    def tmprot_exporter(self) -> TmProtBatchExporter:
        """Lazy-initialized TmProt batch exporter instance."""
        if self._tmprot_exporter is None:
            self._tmprot_exporter = TmProtBatchExporter()
        return self._tmprot_exporter

    @property
    def tmprot_importer(self) -> TmProtBatchImporter:
        """Lazy-initialized TmProt batch importer instance."""
        if self._tmprot_importer is None:
            self._tmprot_importer = TmProtBatchImporter()
        return self._tmprot_importer

    @staticmethod
    def _validate_generation_id(generation_id: str) -> str:
        """Validates that generation_id is a safe, non-empty single identifier."""
        if not generation_id or not isinstance(generation_id, str) or not generation_id.strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Generation ID must be a non-empty string.",
            )
        cleaned = generation_id.strip()
        if (
            ".." in cleaned
            or "/" in cleaned
            or "\\" in cleaned
            or ":" in cleaned
            or cleaned in {".", ".."}
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid generation ID '{generation_id}': contains unsafe path traversal characters.",
            )
        return cleaned

    @staticmethod
    def _score_result_from_model(model: PropertyPredictionModel) -> PropertyScoreResult:
        """Converts a persisted PropertyPredictionModel entity into a typed PropertyScoreResult schema."""
        raw_dt = model.completed_at or model.created_at
        if raw_dt is not None:
            if raw_dt.tzinfo is None:
                raw_dt = raw_dt.replace(tzinfo=timezone.utc)
            iso_time = raw_dt.isoformat()
        else:
            iso_time = datetime.now(timezone.utc).isoformat()
        default_interp = (
            "Predicted protein melting temperature (Tm) in °C."
            if model.prediction_type in ("thermostability", "melting_temperature")
            else "Predicted aqueous solubility propensity in E. coli [0.0, 1.0]."
        )
        pred_type = "melting_temperature" if model.prediction_type == "thermostability" else model.prediction_type
        return PropertyScoreResult(
            predictor_name=model.predictor_name,
            predictor_version=model.predictor_version,
            prediction_type=pred_type,  # type: ignore[arg-type]
            raw_score=model.raw_score,
            normalized_score=model.normalized_score,
            units=model.units,
            score_interpretation=model.score_interpretation or default_interp,
            higher_is_better=model.higher_is_better,
            method_category=model.method_category,  # type: ignore[arg-type]
            status=model.status,  # type: ignore[arg-type]
            error_message=model.error_message,
            skip_reason=None,
            is_mock=model.is_mock,
            is_computational=True,
            is_experimental=False,
            predicted_at=iso_time,
            provenance=model.execution_metadata or {},
        )

    def _reconstruct_thermostability_result(self, cand: CandidateRecord) -> Optional[PropertyScoreResult]:
        """Reconstructs a PropertyScoreResult from candidate metrics if thermostability was evaluated."""
        metrics = cand.property_predictions
        if not metrics.thermostability_predictor:
            return None

        parts = metrics.thermostability_predictor.split(":", 1)
        pred_name = parts[0]
        pred_ver = parts[1] if len(parts) > 1 else "1.0.0"
        prov = metrics.thermostability_provenance or {}
        now_iso = datetime.now(timezone.utc).isoformat()
        predicted_at = prov.get("predicted_at", now_iso)

        if metrics.thermostability_score is not None:
            return PropertyScoreResult(
                predictor_name=pred_name,
                predictor_version=pred_ver,
                prediction_type="melting_temperature",
                raw_score=metrics.thermostability_score,
                normalized_score=None,
                units="°C",
                score_interpretation=prov.get("score_interpretation") or "Predicted protein melting temperature (Tm) in °C.",
                higher_is_better=True,
                method_category="computational_ml",
                status="predicted",
                error_message=None,
                skip_reason=None,
                is_mock=metrics.is_mock,
                is_computational=True,
                is_experimental=False,
                predicted_at=predicted_at,
                provenance=prov,
            )
        else:
            return PropertyScoreResult(
                predictor_name=pred_name,
                predictor_version=pred_ver,
                prediction_type="melting_temperature",
                raw_score=None,
                normalized_score=None,
                units="°C",
                score_interpretation=prov.get("score_interpretation") or "Predicted protein melting temperature (Tm) in °C.",
                higher_is_better=True,
                method_category="computational_ml",
                status="failed",
                error_message=prov.get("error_message") or "Thermostability prediction failed.",
                skip_reason=None,
                is_mock=metrics.is_mock,
                is_computational=True,
                is_experimental=False,
                predicted_at=predicted_at,
                provenance=prov,
            )

    def _reconstruct_solubility_result(self, cand: CandidateRecord) -> Optional[PropertyScoreResult]:
        """Reconstructs a PropertyScoreResult from candidate metrics if solubility was evaluated."""
        metrics = cand.property_predictions
        if not metrics.solubility_predictor:
            return None

        parts = metrics.solubility_predictor.split(":", 1)
        pred_name = parts[0]
        pred_ver = parts[1] if len(parts) > 1 else "1.0.0"
        prov = metrics.solubility_provenance or {}
        now_iso = datetime.now(timezone.utc).isoformat()
        predicted_at = prov.get("predicted_at", now_iso)

        if metrics.solubility_score is not None:
            return PropertyScoreResult(
                predictor_name=pred_name,
                predictor_version=pred_ver,
                prediction_type="solubility",
                raw_score=metrics.solubility_score,
                normalized_score=metrics.solubility_score,
                units="dimensionless",
                score_interpretation=prov.get("score_interpretation") or "Predicted aqueous solubility propensity in E. coli [0.0, 1.0].",
                higher_is_better=True,
                method_category="computational_ml",
                status="predicted",
                error_message=None,
                skip_reason=None,
                is_mock=metrics.is_mock,
                is_computational=True,
                is_experimental=False,
                predicted_at=predicted_at,
                provenance=prov,
            )
        else:
            return PropertyScoreResult(
                predictor_name=pred_name,
                predictor_version=pred_ver,
                prediction_type="solubility",
                raw_score=None,
                normalized_score=None,
                units="dimensionless",
                score_interpretation=prov.get("score_interpretation") or "Predicted aqueous solubility propensity in E. coli [0.0, 1.0].",
                higher_is_better=True,
                method_category="computational_ml",
                status="failed",
                error_message=prov.get("error_message") or "Solubility prediction failed.",
                skip_reason=None,
                is_mock=metrics.is_mock,
                is_computational=True,
                is_experimental=False,
                predicted_at=predicted_at,
                provenance=prov,
            )

    def predict_generation_solubility(
        self,
        generation_id: str,
        allow_mock: bool = False,
    ) -> BatchPropertyPredictionResponse:
        """
        Executes NetSolP solubility prediction across all candidates in a generation job,
        and atomically persists the prediction records to SQLite.

        Args:
            generation_id: Unique generation identifier.
            allow_mock: Explicit opt-in required to allow mock predictor doubles.

        Returns:
            BatchPropertyPredictionResponse with per-candidate prediction results.

        Raises:
            HTTPException: 400 if generation_id is invalid or mock policy is violated.
                           404 if generation is not found.
                           500 if persistence fails.
        """
        clean_gen_id = self._validate_generation_id(generation_id)
        gen_resp = self._generation_service.get_generation(clean_gen_id)

        # Enforce mock quarantine
        if self.netsolp_adapter.is_mock and not allow_mock:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Mock solubility predictor is not permitted without explicit allow_mock=True.",
            )

        # Enforce real runner availability when not in mock mode
        if not self.netsolp_adapter.is_mock and not self.netsolp_adapter.runner.is_available:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="NetSolP predictor runtime environment is unavailable on server.",
            )

        candidates = gen_resp.candidates
        now_iso = datetime.now(timezone.utc).isoformat()

        if not candidates:
            return BatchPropertyPredictionResponse(
                batch_id=f"batch_sol_{uuid.uuid4().hex[:12]}",
                generation_id=clean_gen_id,
                status="no_eligible_candidates",
                total_candidates=0,
                completed_candidates=0,
                partially_completed_candidates=0,
                failed_candidates=0,
                items=[],
                timestamp=now_iso,
            )

        # Collect sequences preserving order and duplicate candidate mappings
        sequences = [c.sequence for c in candidates]

        # 1. Model inference executes OUTSIDE database transaction
        score_results = self.netsolp_adapter.predict_batch(sequences)

        # 2. Atomic database persistence of solubility predictions
        try:
            with session_scope(self._session_factory) as session:
                cand_repo = CandidateRepository(session)
                prop_repo = PropertyPredictionRepository(session)

                for cand, res in zip(candidates, score_results):
                    # Canonical candidate resolution
                    cand_model = _resolve_candidate_model(cand_repo, session, cand)

                    # Extract auxiliary usability score safely within [0.0, 1.0]
                    aux_score = None
                    if res.provenance:
                        meta_dict = res.provenance.get("metadata", {}) if isinstance(res.provenance.get("metadata"), dict) else {}
                        for source_dict in (meta_dict, res.provenance):
                            for k in ("auxiliary_usability", "predicted_usability"):
                                if k in source_dict:
                                    try:
                                        v = float(source_dict[k])
                                        if 0.0 <= v <= 1.0:
                                            aux_score = v
                                            break
                                    except (ValueError, TypeError):
                                        pass
                            if aux_score is not None:
                                break

                    completed_time = _parse_iso_timestamp(res.predicted_at) or datetime.now(timezone.utc)
                    pred_id = f"ppred_sol_{uuid.uuid4().hex}"[:64]
                    db_status = "predicted" if res.status == "predicted" else "failed"
                    db_raw_score = res.raw_score if db_status == "predicted" else None

                    prop_repo.create(
                        property_prediction_id=pred_id,
                        candidate_id=cand_model.candidate_id,
                        prediction_type="solubility",
                        predictor_name=res.predictor_name,
                        predictor_version=res.predictor_version,
                        status=db_status,
                        model_variant=res.provenance.get("model_variant") if res.provenance else None,
                        checkpoint_version=res.provenance.get("checkpoint_version") if res.provenance else None,
                        raw_score=db_raw_score,
                        normalized_score=res.normalized_score if db_status == "predicted" else None,
                        auxiliary_score=aux_score,
                        units=res.units or "dimensionless",
                        higher_is_better=True,
                        method_category="computational_ml",
                        score_interpretation=res.score_interpretation,
                        is_mock=res.is_mock,
                        error_message=res.error_message if db_status == "failed" else None,
                        execution_metadata=res.provenance,
                        completed_at=completed_time,
                    )
        except Exception as exc:
            logger.error("Failed to persist solubility predictions for generation '%s': %s", clean_gen_id, str(exc), exc_info=True)
            if isinstance(exc, (HTTPException, CandidateSequenceCollisionError)):
                raise
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to persist solubility predictions to durable storage.",
            )

        # 3. Cache update occurs ONLY AFTER successful transaction commit
        items: List[CandidatePropertyPredictionResult] = []

        for cand, res in zip(candidates, score_results):
            # Update ONLY solubility-related metrics on CandidateRecord
            cand.property_predictions.solubility_score = (
                res.raw_score if res.status == "predicted" else None
            )
            cand.property_predictions.solubility_predictor = (
                f"{res.predictor_name}:{res.predictor_version}"
            )
            cand.property_predictions.solubility_provenance = res.provenance or {
                "predictor_name": res.predictor_name,
                "predictor_version": res.predictor_version,
                "status": res.status,
                "error_message": res.error_message,
                "predicted_at": res.predicted_at,
            }
            if res.is_mock:
                cand.property_predictions.is_mock = True

            # Preserve existing thermostability result if already evaluated
            t_res = self._reconstruct_thermostability_result(cand)

            # Build unified candidate property result
            cand_result = build_candidate_property_prediction(
                candidate_id=cand.candidate_id,
                thermostability_result=t_res,
                solubility_result=res,
                evaluated_at=now_iso,
            )
            items.append(cand_result)
            self._cached_candidate_results[(clean_gen_id, cand.candidate_id)] = cand_result

        completed_count = sum(1 for item in items if item.overall_status == "completed")
        partially_count = sum(1 for item in items if item.overall_status == "partially_completed")
        failed_count = sum(1 for item in items if item.overall_status == "failed")

        if completed_count == len(items):
            batch_status: BatchPredictionStatus = "completed"
        elif completed_count > 0 or partially_count > 0:
            batch_status = "partially_completed"
        else:
            batch_status = "failed"

        response = BatchPropertyPredictionResponse(
            batch_id=f"batch_sol_{uuid.uuid4().hex[:12]}",
            generation_id=clean_gen_id,
            status=batch_status,
            total_candidates=len(items),
            completed_candidates=completed_count,
            partially_completed_candidates=partially_count,
            failed_candidates=failed_count,
            items=items,
            timestamp=now_iso,
        )
        self._batch_results[response.batch_id] = response
        return response

    def export_generation_thermostability(
        self,
        generation_id: str,
        output_dir: Optional[Union[Path, str]] = None,
        create_zip: bool = False,
    ) -> Dict[str, Any]:
        """
        Exports candidate sequences into TmProt manifest and FASTA package for remote Colab execution.

        Args:
            generation_id: Unique generation identifier.
            output_dir: Optional directory to write artifacts to.
            create_zip: If True, packages artifacts into a zip bundle.

        Returns:
            Dictionary containing export metadata, manifest, and artifact paths.

        Raises:
            HTTPException: 400 if generation_id is invalid or generation has no candidates.
                           404 if generation is not found.
        """
        clean_gen_id = self._validate_generation_id(generation_id)
        gen_resp = self._generation_service.get_generation(clean_gen_id)

        if not gen_resp.candidates:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Generation '{clean_gen_id}' has no candidate sequences to export.",
            )

        # Set default target ID to match generation target structure
        self.tmprot_exporter.default_target_id = gen_resp.structure_id

        target_output_dir = Path(output_dir) if output_dir else (Path("exports") / clean_gen_id)
        if create_zip or output_dir:
            target_output_dir.mkdir(parents=True, exist_ok=True)

        export_result = self.tmprot_exporter.export_batch(
            candidates=gen_resp.candidates,
            job_id=clean_gen_id,
            output_dir=target_output_dir if (create_zip or output_dir) else None,
            create_zip=create_zip,
        )

        # Cache reference export manifest and zip bundle
        self._export_manifests[clean_gen_id] = export_result["manifest"]
        if export_result.get("zip_path"):
            self._export_bundles[clean_gen_id] = Path(export_result["zip_path"])

        return export_result

    def get_export_zip_path(self, generation_id: str) -> Path:
        """Retrieves path to previously built TmProt export ZIP bundle."""
        clean_gen_id = self._validate_generation_id(generation_id)
        if clean_gen_id in self._export_bundles:
            path = self._export_bundles[clean_gen_id]
            if path.is_file():
                return path

        candidate_dir = Path("exports") / clean_gen_id
        if candidate_dir.is_dir():
            for zip_file in candidate_dir.glob("*.zip"):
                if "tmprot" in zip_file.name.lower():
                    self._export_bundles[clean_gen_id] = zip_file
                    return zip_file

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"TmProt export ZIP bundle for generation '{clean_gen_id}' not found. Call POST export first.",
        )

    def import_generation_thermostability(
        self,
        generation_id: str,
        source: Union[Path, str, Dict[str, Any]],
        export_manifest: Optional[Union[TmProtExportManifest, Dict[str, Any], Path, str]] = None,
        allow_mock: bool = False,
    ) -> BatchPropertyPredictionResponse:
        """
        Imports remote TmProt prediction results returned from Colab GPU sessions,
        and atomically persists the prediction records to SQLite.

        Args:
            generation_id: Unique generation identifier.
            source: Path to return ZIP archive, results JSON, or manifest dictionary.
            export_manifest: Optional explicit reference export manifest; uses cached manifest if omitted.
            allow_mock: Explicit opt-in required to allow mock predictor doubles.

        Returns:
            BatchPropertyPredictionResponse with updated per-candidate predictions.

        Raises:
            HTTPException: 400 on manifest validation failure, sequence mismatch, or mock quarantine violation.
                           404 if generation is not found.
                           500 if persistence fails.
        """
        clean_gen_id = self._validate_generation_id(generation_id)
        gen_resp = self._generation_service.get_generation(clean_gen_id)

        # Resolve reference manifest
        ref_manifest: Optional[Union[TmProtExportManifest, Dict[str, Any], Path, str]] = export_manifest
        if ref_manifest is None:
            if clean_gen_id in self._export_manifests:
                ref_manifest = self._export_manifests[clean_gen_id]
            else:
                # Reconstruct reference manifest deterministically from current candidate collection
                self.tmprot_exporter.default_target_id = gen_resp.structure_id
                exp_res = self.tmprot_exporter.export_batch(
                    candidates=gen_resp.candidates,
                    job_id=clean_gen_id,
                )
                ref_manifest = exp_res["manifest"]
                self._export_manifests[clean_gen_id] = ref_manifest

        # 1. Ingest and validate remote return payload (OUTSIDE database transaction)
        try:
            import_resp = self.tmprot_importer.import_from_archive_or_path(
                source=source,
                export_manifest=ref_manifest,
            )
        except (
            TmProtBatchImportError,
            TmProtCandidateMappingError,
            TmProtSequenceMismatchError,
            TmProtScoreValidationError,
        ) as err:
            logger.error("TmProt import reconciliation failed for '%s': %s", clean_gen_id, str(err))
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"TmProt results import validation failed: {str(err)}",
            )

        # Convert imported prediction records to PropertyScoreResult objects keyed by candidate_id
        score_results = self.tmprot_importer.to_property_score_results(import_resp)

        # Check mock quarantine
        is_mock_import = any(t.is_mock for t in score_results.values()) or getattr(self.tmprot_importer, "is_mock", False)
        if not allow_mock and is_mock_import:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Mock thermostability prediction is not permitted without explicit allow_mock=True.",
            )

        # 2. Atomic database persistence of imported thermostability predictions
        try:
            with session_scope(self._session_factory) as session:
                cand_repo = CandidateRepository(session)
                prop_repo = PropertyPredictionRepository(session)

                for cand in gen_resp.candidates:
                    cid = cand.candidate_id
                    if cid not in score_results:
                        continue
                    t_raw = score_results[cid]

                    # Canonical candidate resolution
                    cand_model = _resolve_candidate_model(cand_repo, session, cand)

                    completed_time = _parse_iso_timestamp(t_raw.predicted_at) or datetime.now(timezone.utc)
                    pred_id = f"ppred_tm_{uuid.uuid4().hex}"[:64]
                    db_status = "predicted" if t_raw.status == "predicted" else "failed"
                    db_raw_score = t_raw.raw_score if db_status == "predicted" else None

                    prop_repo.create(
                        property_prediction_id=pred_id,
                        candidate_id=cand_model.candidate_id,
                        prediction_type="thermostability",
                        predictor_name=t_raw.predictor_name,
                        predictor_version=t_raw.predictor_version,
                        status=db_status,
                        model_variant=t_raw.provenance.get("model_variant") if t_raw.provenance else None,
                        checkpoint_version=t_raw.provenance.get("adapter_revision") or t_raw.provenance.get("checkpoint_version") if t_raw.provenance else None,
                        raw_score=db_raw_score,
                        normalized_score=t_raw.normalized_score if db_status == "predicted" else None,
                        auxiliary_score=None,
                        units=t_raw.units or "°C",
                        higher_is_better=True,
                        method_category="computational_ml",
                        score_interpretation=t_raw.score_interpretation,
                        is_mock=t_raw.is_mock,
                        error_message=t_raw.error_message if db_status == "failed" else None,
                        execution_metadata=t_raw.provenance,
                        completed_at=completed_time,
                    )
        except Exception as exc:
            logger.error("Failed to persist thermostability predictions for generation '%s': %s", clean_gen_id, str(exc), exc_info=True)
            if isinstance(exc, (HTTPException, CandidateSequenceCollisionError)):
                raise
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to persist thermostability predictions to durable storage.",
            )

        # 3. Cache update occurs ONLY AFTER successful transaction commit
        now_iso = datetime.now(timezone.utc).isoformat()
        items: List[CandidatePropertyPredictionResult] = []

        for cand in gen_resp.candidates:
            cid = cand.candidate_id
            if cid in score_results:
                t_raw = score_results[cid]
                cand.property_predictions.thermostability_score = (
                    t_raw.raw_score if t_raw.status == "predicted" else None
                )
                cand.property_predictions.thermostability_predictor = (
                    f"{t_raw.predictor_name}:{t_raw.predictor_version}"
                )
                cand.property_predictions.thermostability_provenance = t_raw.provenance or {
                    "model_name": t_raw.predictor_name,
                    "adapter_revision": t_raw.predictor_version,
                    "status": t_raw.status,
                    "error_message": t_raw.error_message,
                    "predicted_at": t_raw.predicted_at,
                }
                if t_raw.is_mock:
                    cand.property_predictions.is_mock = True
                t_res = self._reconstruct_thermostability_result(cand)
            else:
                t_res = self._reconstruct_thermostability_result(cand)

            # Preserve existing solubility predictions and provenance
            s_res = self._reconstruct_solubility_result(cand)

            # Build unified candidate property result
            cand_result = build_candidate_property_prediction(
                candidate_id=cand.candidate_id,
                thermostability_result=t_res,
                solubility_result=s_res,
                evaluated_at=now_iso,
            )
            items.append(cand_result)
            self._cached_candidate_results[(clean_gen_id, cand.candidate_id)] = cand_result

        completed_count = sum(1 for item in items if item.overall_status == "completed")
        partially_count = sum(1 for item in items if item.overall_status == "partially_completed")
        failed_count = sum(1 for item in items if item.overall_status == "failed")

        if completed_count == len(items):
            batch_status: BatchPredictionStatus = "completed"
        elif completed_count > 0 or partially_count > 0:
            batch_status = "partially_completed"
        else:
            batch_status = "failed"

        response = BatchPropertyPredictionResponse(
            batch_id=f"batch_tm_{uuid.uuid4().hex[:12]}",
            generation_id=clean_gen_id,
            status=batch_status,
            total_candidates=len(items),
            completed_candidates=completed_count,
            partially_completed_candidates=partially_count,
            failed_candidates=failed_count,
            items=items,
            timestamp=now_iso,
        )
        self._batch_results[response.batch_id] = response
        return response

    def get_generation_property_status(
        self,
        generation_id: str,
    ) -> BatchPropertyPredictionResponse:
        """
        Retrieves the consolidated property prediction status across all candidates in a generation.
        Checks in-memory cache first; falls back to durable SQLite database reconstruction.

        Args:
            generation_id: Unique generation identifier.

        Returns:
            BatchPropertyPredictionResponse with current thermostability and solubility statuses.

        Raises:
            HTTPException: 400 if generation_id is invalid; 404 if generation is not found.
        """
        clean_gen_id = self._validate_generation_id(generation_id)
        gen_resp = self._generation_service.get_generation(clean_gen_id)

        candidates = gen_resp.candidates
        now_iso = datetime.now(timezone.utc).isoformat()

        if not candidates:
            return BatchPropertyPredictionResponse(
                batch_id=f"batch_status_{uuid.uuid4().hex[:12]}",
                generation_id=clean_gen_id,
                status="no_eligible_candidates",
                total_candidates=0,
                completed_candidates=0,
                partially_completed_candidates=0,
                failed_candidates=0,
                items=[],
                timestamp=now_iso,
            )

        items: List[CandidatePropertyPredictionResult] = []

        for cand in candidates:
            # Check cached result first
            cached_res = self._cached_candidate_results.get((clean_gen_id, cand.candidate_id))
            if cached_res is not None:
                items.append(cached_res)
            else:
                # Query database for candidate's durable prediction history
                t_res = None
                s_res = None
                try:
                    with session_scope(self._session_factory) as session:
                        cand_repo = CandidateRepository(session)
                        cand_model = cand_repo.get_by_id(cand.candidate_id)
                        if cand_model is not None:
                            prop_repo = PropertyPredictionRepository(session)
                            history = prop_repo.list_history(cand_model.candidate_id)
                            for p in history:
                                if p.prediction_type in ("thermostability", "melting_temperature") and t_res is None:
                                    t_res = self._score_result_from_model(p)
                                elif p.prediction_type == "solubility" and s_res is None:
                                    s_res = self._score_result_from_model(p)
                except Exception as exc:
                    logger.warning("Could not retrieve property history from database for candidate '%s': %s", cand.candidate_id, str(exc))

                if t_res is None:
                    t_res = self._reconstruct_thermostability_result(cand)
                if s_res is None:
                    s_res = self._reconstruct_solubility_result(cand)

                cand_result = build_candidate_property_prediction(
                    candidate_id=cand.candidate_id,
                    thermostability_result=t_res,
                    solubility_result=s_res,
                    evaluated_at=now_iso,
                )
                items.append(cand_result)
                self._cached_candidate_results[(clean_gen_id, cand.candidate_id)] = cand_result

        completed_count = sum(1 for item in items if item.overall_status == "completed")
        partially_count = sum(1 for item in items if item.overall_status == "partially_completed")
        failed_count = sum(1 for item in items if item.overall_status == "failed")

        if completed_count == len(items):
            batch_status: BatchPredictionStatus = "completed"
        elif completed_count > 0 or partially_count > 0:
            batch_status = "partially_completed"
        else:
            batch_status = "failed"

        return BatchPropertyPredictionResponse(
            batch_id=f"batch_status_{uuid.uuid4().hex[:12]}",
            generation_id=clean_gen_id,
            status=batch_status,
            total_candidates=len(items),
            completed_candidates=completed_count,
            partially_completed_candidates=partially_count,
            failed_candidates=failed_count,
            items=items,
            timestamp=now_iso,
        )

    def get_candidate_prediction_history(
        self,
        candidate_id: str,
        prediction_type: Optional[str] = None,
    ) -> List[PropertyPredictionModel]:
        """
        Retrieves durable historical prediction records for a candidate from the database.

        Args:
            candidate_id: Public (17-char) or canonical (69-char) candidate ID.
            prediction_type: Optional filter ('thermostability' or 'solubility').

        Returns:
            List of PropertyPredictionModel rows ordered newest first.
        """
        with session_scope(self._session_factory) as session:
            cand_repo = CandidateRepository(session)
            cand_model = cand_repo.get_by_id(candidate_id)
            if cand_model is None:
                return []
            prop_repo = PropertyPredictionRepository(session)
            models = prop_repo.list_history(cand_model.candidate_id, prediction_type)
            session.expunge_all()
            return models


# Singleton instance
property_service = PropertyService()
