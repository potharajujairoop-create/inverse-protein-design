"""Batch export engine for Colab GPU structure prediction workflows."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any, Dict, List, Optional
import uuid
import zipfile

from structure_prediction.cache_key import compute_prediction_cache_key
from structure_prediction.models import (
    CANONICAL_AMINO_ACIDS,
    StructurePredictionRequest,
)
from structure_prediction.prediction_cache import StructurePredictionCache


class BatchExportError(Exception):
    """Raised when batch export validation fails."""
    pass


class BatchExportCandidate(StructurePredictionRequest):
    """Candidate representation for batch export, extending StructurePredictionRequest with target_id."""
    target_id: str = "default_target"
    requested_output_format: str = "pdb"


class StructurePredictionBatchExporter:
    """
    Coordinates batch export of candidate sequences for remote Colab GPU prediction.

    Guarantees:
    - Validates all candidate sequences against canonical amino acids.
    - Computes sequence SHA-256 for all candidates.
    - Generates a structured JSON/CSV manifest containing complete provenance metadata.
    - Deduplicates identical sequences in the export payload while preserving all
      target-candidate associations in the manifest.
    - Registers the export batch in the persistent StructurePredictionCache with 'pending' items.
    """

    def __init__(self, cache: StructurePredictionCache):
        self.cache = cache

    def create_batch_export(
        self,
        candidates: List[Dict[str, Any]],
        predictor_name: str = "esmfold",
        predictor_version: str = "1.0.0",
        checkpoint_version: Optional[str] = "esmfold_3B_v1",
        default_parameters: Optional[Dict[str, Any]] = None,
        output_dir: Optional[Path] = None,
        create_zip: bool = True,
    ) -> Dict[str, Any]:
        """
        Creates an export bundle with manifest and FASTA/JSON files for Colab.

        Args:
            candidates: List of dicts, each having:
                - 'target_id': identifier of target protein (str)
                - 'candidate_id': identifier of candidate (str)
                - 'sequence': amino acid sequence (str)
                - 'parameters' (optional): predictor-specific parameters dict
                - 'output_format' (optional): 'pdb' or 'mmcif' (default: 'pdb')
            predictor_name: Target predictor model name (e.g. 'esmfold')
            predictor_version: Model version (e.g. '1.0.0')
            checkpoint_version: Checkpoint identifier (e.g. 'esmfold_3B_v1')
            default_parameters: Common parameters applied if not specified per-candidate
            output_dir: Destination directory for export files
            create_zip: Whether to package export into a .zip bundle

        Returns:
            Dict containing batch metadata: batch_id, candidate_count, unique_sequence_count,
            manifest_path, zip_path (if create_zip=True).
        """
        if not candidates:
            raise BatchExportError("Cannot create batch export from an empty candidate list.")

        batch_id = f"batch-export-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
        now_iso = datetime.now(timezone.utc).isoformat()

        validated_candidates: List[Dict[str, Any]] = []
        unique_sequences: Dict[str, str] = {}  # sha256 -> sequence
        target_ids_set = set()

        # 1. Validate candidates and deduplicate sequences
        for idx, item in enumerate(candidates):
            target_id = str(item.get("target_id") or "default_target").strip()
            candidate_id = str(item.get("candidate_id") or "").strip()
            sequence = str(item.get("sequence") or "").strip().upper()
            output_format = str(item.get("output_format") or "pdb").lower()

            if not candidate_id:
                raise BatchExportError(f"Candidate at index {idx} has an empty 'candidate_id'.")
            if not sequence:
                raise BatchExportError(f"Candidate '{candidate_id}' has an empty amino acid sequence.")

            invalid_chars = [c for c in sequence if c not in CANONICAL_AMINO_ACIDS]
            if invalid_chars:
                raise BatchExportError(
                    f"Candidate '{candidate_id}' sequence contains non-canonical amino acids: {sorted(set(invalid_chars))}"
                )

            seq_sha = hashlib.sha256(sequence.encode("utf-8")).hexdigest()
            params = dict(default_parameters or {})
            if item.get("parameters"):
                params.update(item["parameters"])

            cache_key = compute_prediction_cache_key(
                sequence_sha256=seq_sha,
                predictor_name=predictor_name,
                predictor_version=predictor_version,
                checkpoint_version=checkpoint_version,
                prediction_parameters=params,
            )

            validated_candidates.append({
                "target_id": target_id,
                "candidate_id": candidate_id,
                "sequence": sequence,
                "sequence_sha256": seq_sha,
                "parameters": params,
                "requested_output_format": output_format,
                "cache_key": cache_key,
            })

            unique_sequences[seq_sha] = sequence
            target_ids_set.add(target_id)

        target_ids_list = sorted(target_ids_set)

        # 2. Prepare export manifest
        manifest_data = {
            "api_version": "1.0",
            "batch_id": batch_id,
            "created_at": now_iso,
            "predictor_requested": predictor_name,
            "predictor_version": predictor_version,
            "checkpoint_version": checkpoint_version,
            "candidate_count": len(validated_candidates),
            "unique_sequence_count": len(unique_sequences),
            "target_ids": target_ids_list,
            "candidates": [
                {
                    "target_id": c["target_id"],
                    "candidate_id": c["candidate_id"],
                    "sequence_sha256": c["sequence_sha256"],
                    "sequence_length": len(c["sequence"]),
                    "parameters": c["parameters"],
                    "requested_output_format": c["requested_output_format"],
                    "expected_cache_key": c["cache_key"],
                }
                for c in validated_candidates
            ],
            "unique_sequences": [
                {
                    "sequence_sha256": sha,
                    "sequence": seq,
                    "length": len(seq),
                }
                for sha, seq in unique_sequences.items()
            ],
        }

        # 3. Write files to output directory
        target_dir = Path(output_dir) if output_dir else (self.cache.cache_dir / "exports" / batch_id)
        target_dir.mkdir(parents=True, exist_ok=True)

        manifest_path = target_dir / "manifest.json"
        manifest_path.write_text(json.dumps(manifest_data, indent=2), encoding="utf-8")

        # Write FASTA with unique sequence hashes as IDs (concise for Colab runner)
        fasta_path = target_dir / "sequences.fasta"
        fasta_lines = []
        for sha, seq in unique_sequences.items():
            fasta_lines.append(f">{sha}\n{seq}\n")
        fasta_path.write_text("".join(fasta_lines), encoding="utf-8")

        # 4. Create ZIP bundle if requested
        zip_path: Optional[Path] = None
        if create_zip:
            zip_path = target_dir / f"{batch_id}.zip"
            with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                zf.write(manifest_path, arcname="manifest.json")
                zf.write(fasta_path, arcname="sequences.fasta")

        # 5. Record export in persistent cache database
        batch_items = [
            {
                "target_id": c["target_id"],
                "candidate_id": c["candidate_id"],
                "sequence_sha256": c["sequence_sha256"],
                "cache_key": c["cache_key"],
            }
            for c in validated_candidates
        ]

        self.cache.record_batch_export(
            batch_id=batch_id,
            target_ids=target_ids_list,
            candidate_count=len(validated_candidates),
            predictor_name=predictor_name,
            predictor_version=predictor_version,
            checkpoint_version=checkpoint_version,
            manifest_dict=manifest_data,
            items=batch_items,
        )

        return {
            "batch_id": batch_id,
            "candidate_count": len(validated_candidates),
            "unique_sequence_count": len(unique_sequences),
            "target_ids": target_ids_list,
            "manifest_path": manifest_path,
            "fasta_path": fasta_path,
            "zip_path": zip_path,
        }
