"""S4PRED adapter and prediction engine for single-sequence secondary structure prediction."""
from __future__ import annotations

import math
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import torch
import torch.nn as nn

from sequence_generation.s4pred.checkpoint_resolver import (
    EXPECTED_WEIGHT_NAMES,
    get_checkpoint_metadata,
    resolve_s4pred_checkpoint_dir,
    verify_s4pred_checkpoints,
)
from sequence_generation.s4pred.config import S4PREDConfig
from sequence_generation.s4pred.exceptions import (
    S4PREDCheckpointError,
    S4PREDInferenceError,
    S4PREDModelNotLoadedError,
    S4PREDSequenceValidationError,
)
from sequence_generation.s4pred.model import (
    AA_TO_INT,
    INT_TO_CHAR,
    S4PREDEnsemble,
    sequence_to_indices,
)
from sequence_generation.s4pred.models import (
    BatchSecondaryStructurePrediction,
    CandidateSecondaryStructurePrediction,
    ResidueSecondaryStructurePrediction,
    TargetSecondaryStructureComparison,
)


class S4PREDPredictor:
    """
    Production-grade predictor for single-sequence protein secondary structure using S4PRED.
    
    Adheres strictly to the official architecture:
    - Ensemble of 5 bidirectional AWD-GRU models.
    - Normalized geometric aggregation (logarithmic pooling with weight 0.2).
    - PSIPRED .horiz integer confidence computation: floor(10 * max_p).
    - CPU inference with thread controls and deterministic evaluation mode.
    """

    def __init__(self, config: Optional[S4PREDConfig] = None):
        self.config = config or S4PREDConfig()
        self.device = torch.device(self.config.device)
        self.ensemble: Optional[S4PREDEnsemble] = None
        self._is_loaded: bool = False
        self._checkpoint_dir: Optional[Path] = None
        self._checkpoint_metadata: Dict[str, Any] = {}

    @property
    def is_loaded(self) -> bool:
        """Returns True if model weights are loaded and resident in memory."""
        return self._is_loaded and self.ensemble is not None

    def load_model(self, checkpoint_dir: Optional[Union[str, Path]] = None, device: Optional[str] = None) -> None:
        """
        Loads the 5 S4PRED checkpoint weights and initializes the evaluation ensemble.
        
        Args:
            checkpoint_dir: Optional custom checkpoint directory.
            device: Optional compute device ('cpu' or 'cuda').
        """
        if device is not None:
            self.device = torch.device(device)

        if self.config.threads is not None and self.config.threads > 0:
            torch.set_num_threads(self.config.threads)

        resolved_dir = resolve_s4pred_checkpoint_dir(
            str(checkpoint_dir) if checkpoint_dir is not None else self.config.checkpoint_dir
        )
        self._checkpoint_dir = resolved_dir

        # Verify all 5 checkpoints exist and match checksums if manifest present
        verified_files = verify_s4pred_checkpoints(
            resolved_dir,
            verify_checksums=self.config.verify_checksums
        )

        ensemble = S4PREDEnsemble()

        # Load weights into each component model
        models = ensemble.models
        for idx, name in enumerate(EXPECTED_WEIGHT_NAMES):
            file_path = verified_files[name]
            try:
                # Under PyTorch 2.6+, weights_only=False is needed for checkpoints with NumPy/PyTorch objects
                try:
                    state_dict = torch.load(file_path, map_location=self.device, weights_only=True)
                except Exception:
                    state_dict = torch.load(file_path, map_location=self.device, weights_only=False)

                models[idx].load_state_dict(state_dict)
                models[idx].to(self.device)
                models[idx].eval()
                for param in models[idx].parameters():
                    param.requires_grad = False
            except Exception as e:
                raise S4PREDCheckpointError(
                    f"Failed to load S4PRED checkpoint '{name}' from {file_path}: {str(e)}"
                ) from e

        ensemble.to(self.device)
        ensemble.eval()
        for param in ensemble.parameters():
            param.requires_grad = False

        self.ensemble = ensemble
        self._is_loaded = True
        self._checkpoint_metadata = get_checkpoint_metadata(resolved_dir)

    def validate_sequence(self, sequence: str) -> str:
        """
        Validates the sequence strictly according to the IUPAC 20 canonical amino acid alphabet.
        
        Raises:
            S4PREDSequenceValidationError: If sequence is empty, whitespace, or contains invalid characters.
        """
        if not sequence or not isinstance(sequence, str):
            raise S4PREDSequenceValidationError("Input amino acid sequence must be a non-empty string.")

        cleaned = sequence.strip().upper()
        if len(cleaned) == 0:
            raise S4PREDSequenceValidationError("Input amino acid sequence cannot be empty or blank whitespace.")

        if self.config.strict_validation:
            for pos, char in enumerate(cleaned):
                if char not in AA_TO_INT:
                    raise S4PREDSequenceValidationError(
                        f"Non-canonical amino acid '{char}' detected at 0-indexed position {pos}. "
                        f"Strict validation requires one of the 20 canonical amino acids: {sorted(AA_TO_INT.keys())}"
                    )

        return cleaned

    def predict_sequence(
        self,
        sequence: str,
        candidate_id: Optional[str] = None,
        source_models: Optional[List[str]] = None,
        target_comparison: Optional[TargetSecondaryStructureComparison] = None,
    ) -> CandidateSecondaryStructurePrediction:
        """
        Predicts 3-state secondary structure for an individual candidate sequence.
        
        Args:
            sequence: Candidate amino acid sequence.
            candidate_id: Unique candidate identifier (generated if omitted).
            source_models: Optional list of generator models that created this candidate.
            target_comparison: Optional precomputed P-SEA structural comparison against target PDB.
            
        Returns:
            CandidateSecondaryStructurePrediction containing per-residue continuous probabilities,
            discrete predictions, integer confidence digits, and composition fractions.
        """
        if not self.is_loaded:
            raise S4PREDModelNotLoadedError(
                "S4PRED model is not loaded. Call 'load_model()' prior to running inference."
            )

        start_time = time.perf_counter()
        cand_id = candidate_id or f"cand_{uuid.uuid4().hex[:12]}"
        validated_seq = self.validate_sequence(sequence)
        seq_len = len(validated_seq)

        # Convert to token indices
        try:
            indices = sequence_to_indices(validated_seq, strict=self.config.strict_validation)
        except ValueError as val_err:
            raise S4PREDSequenceValidationError(str(val_err)) from val_err

        # Prepare tensor [batch=1, seq_len]
        input_tensor = torch.tensor([indices], dtype=torch.long, device=self.device)

        try:
            with torch.no_grad():
                # Ensemble forward pass computes weighted sum of log-softmax outputs:
                # log P_comb = sum_{m=1..5} 0.2 * log P_m
                log_probs = self.ensemble(input_tensor)  # [1, seq_len, 3]
                if log_probs.dim() == 3 and log_probs.size(0) == 1:
                    log_probs = log_probs.squeeze(0)  # [seq_len, 3]

                # Normalized geometric aggregation:
                # probs = exp(log_probs) / sum(exp(log_probs))
                probs = log_probs.exp()
                norm_probs = probs / probs.sum(dim=-1, keepdim=True)
                argmax_indices = norm_probs.argmax(dim=-1)

                probs_np = norm_probs.cpu().numpy()
                argmax_np = argmax_indices.cpu().numpy()

        except Exception as e:
            raise S4PREDInferenceError(f"S4PRED PyTorch inference failed: {str(e)}") from e

        residue_preds: List[ResidueSecondaryStructurePrediction] = []
        predicted_chars: List[str] = []
        conf_sum = 0

        for i in range(seq_len):
            aa = validated_seq[i]
            p_c = float(probs_np[i, 0])
            p_h = float(probs_np[i, 1])
            p_e = float(probs_np[i, 2])

            # Scientific validation: probabilities must be between 0 and 1, and sum to ~1.0
            prob_sum = p_c + p_h + p_e
            if not (0.999 <= prob_sum <= 1.001) or any(math.isnan(p) or p < 0.0 or p > 1.0 for p in (p_c, p_h, p_e)):
                raise S4PREDInferenceError(
                    f"Probability normalization violated at residue {i} ('{aa}'): sum={prob_sum}, [C={p_c}, H={p_h}, E={p_e}]"
                )

            pred_state = INT_TO_CHAR[int(argmax_np[i])]
            predicted_chars.append(pred_state)

            # Official S4PRED .horiz integer confidence calculation:
            # Conf_i = floor(10 * max(P_C, P_H, P_E)), capped within [0, 9]
            max_p = max(p_c, p_h, p_e)
            conf_digit = min(9, max(0, int(math.floor(max_p * 10.0))))
            conf_sum += conf_digit

            residue_preds.append(
                ResidueSecondaryStructurePrediction(
                    index=i,
                    amino_acid=aa,
                    predicted_state=pred_state,
                    prob_coil=round(p_c, 5),
                    prob_helix=round(p_h, 5),
                    prob_strand=round(p_e, 5),
                    confidence=conf_digit,
                )
            )

        predicted_sse = "".join(predicted_chars)
        helix_count = predicted_chars.count("H")
        strand_count = predicted_chars.count("E")
        coil_count = predicted_chars.count("C")

        elapsed_ms = (time.perf_counter() - start_time) * 1000.0

        return CandidateSecondaryStructurePrediction(
            prediction_id=f"pred_{uuid.uuid4().hex[:12]}",
            candidate_id=cand_id,
            sequence=validated_seq,
            sequence_length=seq_len,
            predicted_states=predicted_sse,
            helix_percentage=round((helix_count / seq_len) * 100.0, 2),
            strand_percentage=round((strand_count / seq_len) * 100.0, 2),
            coil_percentage=round((coil_count / seq_len) * 100.0, 2),
            mean_confidence=round(conf_sum / seq_len, 2),
            residue_predictions=residue_preds,
            target_comparison=target_comparison,
            source_models=source_models or [],
            model_identifier="S4PRED-AWD-GRU-Ensemble",
            checkpoint_metadata=self._checkpoint_metadata,
            status="calculated",
            execution_time_ms=round(elapsed_ms, 2),
        )

    def predict_batch(
        self,
        candidates: List[Union[str, Tuple[str, str], Dict[str, Any]]],
        target_comparison: Optional[TargetSecondaryStructureComparison] = None,
    ) -> BatchSecondaryStructurePrediction:
        """
        Executes secondary structure prediction across a batch of candidates.
        
        Args:
            candidates: List of sequences, (id, sequence) tuples, or CandidateRecord dicts.
            target_comparison: Optional target structure comparison.
        """
        batch_start = time.perf_counter()
        predictions: List[CandidateSecondaryStructurePrediction] = []
        successful = 0
        failed = 0

        for item in candidates:
            cand_id = None
            seq = None
            source_models = []

            if isinstance(item, str):
                seq = item
            elif isinstance(item, (tuple, list)) and len(item) == 2:
                cand_id, seq = item
            elif isinstance(item, dict):
                cand_id = item.get("candidate_id")
                seq = item.get("sequence")
                source_models = item.get("source_models", [])
            elif hasattr(item, "sequence"):
                seq = getattr(item, "sequence")
                cand_id = getattr(item, "candidate_id", None)
                source_models = getattr(item, "source_models", [])
            else:
                failed += 1
                continue

            try:
                pred = self.predict_sequence(
                    sequence=seq,
                    candidate_id=cand_id,
                    source_models=source_models,
                    target_comparison=target_comparison,
                )
                predictions.append(pred)
                successful += 1
            except Exception as e:
                failed += 1
                # Record graceful failure record preserving candidate identifier
                predictions.append(
                    CandidateSecondaryStructurePrediction(
                        prediction_id=f"pred_failed_{uuid.uuid4().hex[:8]}",
                        candidate_id=cand_id or "unknown",
                        sequence=seq or "",
                        sequence_length=len(seq) if seq else 0,
                        predicted_states="",
                        helix_percentage=0.0,
                        strand_percentage=0.0,
                        coil_percentage=0.0,
                        mean_confidence=0.0,
                        residue_predictions=[],
                        source_models=source_models,
                        status="failed",
                        error_message=str(e),
                        execution_time_ms=0.0,
                    )
                )

        total_elapsed_ms = (time.perf_counter() - batch_start) * 1000.0

        mean_h = None
        mean_e = None
        mean_c = None
        mean_conf = None
        if successful > 0:
            valid_preds = [p for p in predictions if p.status == "calculated"]
            mean_h = round(sum(p.helix_percentage for p in valid_preds) / successful, 2)
            mean_e = round(sum(p.strand_percentage for p in valid_preds) / successful, 2)
            mean_c = round(sum(p.coil_percentage for p in valid_preds) / successful, 2)
            mean_conf = round(sum(p.mean_confidence for p in valid_preds) / successful, 2)

        return BatchSecondaryStructurePrediction(
            batch_id=f"batch_{uuid.uuid4().hex[:12]}",
            total_candidates=len(candidates),
            successful_predictions=successful,
            failed_predictions=failed,
            predictions=predictions,
            mean_helix_percentage=mean_h,
            mean_strand_percentage=mean_e,
            mean_coil_percentage=mean_c,
            mean_batch_confidence=mean_conf,
            total_execution_time_ms=round(total_elapsed_ms, 2),
        )
