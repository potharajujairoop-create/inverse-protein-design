"""TmProt remote batch export engine for Google Colab GPU execution.

Coordinates export of candidate sequences and provenance metadata into a deterministic
manifest and FASTA package for execution on an isolated remote GPU runtime.
Does not load ESM2, PEFT, or TmProt model weights.

Licensing note:
TmProt licensing remains unresolved pending upstream clarification. IPDP-2 does not vendor
TmProt source code, bundle its checkpoints, or import the TmProt package into its backend.
The out-of-process batch interface provides architectural separation but does not constitute
a legal determination of licensing obligations.
"""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Union
import uuid
import zipfile

from property_prediction.thermostability.exceptions import (
    TmProtBatchExportError,
    TmProtSequenceValidationError,
    TmProtCandidateMappingError,
)
from property_prediction.thermostability.schemas import (
    CURRENT_MANIFEST_SCHEMA_VERSION,
    ESM2_BASE_MODEL_IDENTIFIER,
    ESM2_BASE_MODEL_REVISION,
    LICENSING_STATUS_NOTICE,
    MAX_TMPROT_UNTRUNCATED_RESIDUES,
    MIN_TMPROT_SEQUENCE_LENGTH,
    MAX_TMPROT_UPSTREAM_FILTER,
    TMPROT_ADAPTER_REVISION,
    TMPROT_MODEL_IDENTIFIER,
    TmProtExportCandidateItem,
    TmProtExportManifest,
)

logger = logging.getLogger(__name__)

# Valid canonical amino acids set
CANONICAL_AA_SET: Set[str] = set("ACDEFGHIKLMNPQRSTVWY")

# Verified untruncated limit: ESM2 tokenizer adds <s> and </s>, consuming 2 tokens.
# Under max_length=512, any sequence > 510 residues is truncated by the upstream pipeline.
MAX_EFFECTIVE_UNTRUNCATED_LENGTH: int = MAX_TMPROT_UNTRUNCATED_RESIDUES  # 510 residues
MAX_TMPROT_SEQUENCE_LENGTH: int = MAX_EFFECTIVE_UNTRUNCATED_LENGTH


class TmProtBatchExporter:
    """
    Coordinates batch export of candidate sequences for remote Colab GPU TmProt inference.

    Guarantees:
    - Validates all sequences strictly against canonical amino acids (A, C, D, E, F, G, H, I, K, L, M, N, P, Q, R, S, T, V, W, Y).
    - Prevents accidental sequence truncation: rejects sequences exceeding verified 510-residue untruncated limit.
    - Generates SHA-256 hashes for all candidates to guarantee identity invariants.
    - Preserves candidate-to-generator mappings, target IDs, and generation types.
    - Emits a deterministic manifest.json, candidates.fasta, and byte-for-byte reproducible ZIP bundle.
    - Architectural separation: does not import or instantiate PyTorch, Transformers, PEFT, or TmProt.
    """

    def __init__(self, default_target_id: str = "default_target"):
        self.default_target_id = default_target_id

    def export_batch(
        self,
        candidates: List[Union[Dict[str, Any], Any]],
        job_id: Optional[str] = None,
        export_timestamp: Optional[str] = None,
        output_dir: Optional[Union[Path, str]] = None,
        create_zip: bool = False,
    ) -> Dict[str, Any]:
        """
        Creates an export package containing manifest.json and candidates.fasta.

        Args:
            candidates: List of candidate dicts or objects with candidate_id, sequence,
                        optional target_id, source_models, generation_type, sequence_length.
            job_id: Optional explicit batch/job identifier; auto-generated if omitted.
            export_timestamp: Optional explicit ISO 8601 UTC timestamp for deterministic export.
            output_dir: Optional directory where export artifacts are materialized.
            create_zip: If True, packages export into a byte-for-byte deterministic .zip file.

        Returns:
            Dict containing batch metadata:
            - job_id: unique batch identifier
            - manifest: validated TmProtExportManifest
            - manifest_dict: serialized manifest dictionary
            - fasta_content: FASTA string
            - candidate_count: count of exported candidates
            - manifest_path: Path to manifest.json if output_dir provided
            - fasta_path: Path to candidates.fasta if output_dir provided
            - zip_path: Path to zip bundle if create_zip=True

        Raises:
            TmProtBatchExportError: On empty candidate lists, malformed entries, or invalid lengths.
            TmProtSequenceValidationError: On empty or non-canonical amino acid sequences.
            TmProtCandidateMappingError: On duplicate candidate IDs in the batch.
        """
        if not candidates:
            raise TmProtBatchExportError("Cannot export empty candidate list: at least one candidate sequence is required.")

        clean_job_id = (
            str(job_id).strip()
            if job_id and str(job_id).strip()
            else f"tmprot-batch-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}"
        )

        created_ts = export_timestamp or datetime.now(timezone.utc).isoformat()

        seen_candidate_ids: Set[str] = set()
        validated_items: List[TmProtExportCandidateItem] = []
        fasta_lines: List[str] = []

        for idx, item in enumerate(candidates):
            # Extract candidate fields from dict or object
            if isinstance(item, dict):
                cand_id = str(item.get("candidate_id") or "").strip()
                seq = str(item.get("sequence") or "").strip().upper()
                target_id = str(item.get("target_id") or self.default_target_id).strip()
                source_models = item.get("source_models") or []
                if isinstance(source_models, str):
                    source_models = [source_models]
                gen_type = str(item.get("generation_type") or "baseline").strip()
                declared_len = item.get("sequence_length")
            else:
                cand_id = str(getattr(item, "candidate_id", "") or "").strip()
                seq = str(getattr(item, "sequence", "") or "").strip().upper()
                target_id = str(getattr(item, "target_id", self.default_target_id) or self.default_target_id).strip()
                source_models = getattr(item, "source_models", []) or []
                if isinstance(source_models, str):
                    source_models = [source_models]
                gen_type = str(getattr(item, "generation_type", "baseline") or "baseline").strip()
                declared_len = getattr(item, "sequence_length", None)

            # 1. Validate candidate ID
            if not cand_id:
                raise TmProtBatchExportError(f"Candidate at index {idx} has an empty 'candidate_id'.")
            if cand_id in seen_candidate_ids:
                raise TmProtCandidateMappingError(f"Duplicate candidate_id '{cand_id}' detected in export batch.")
            seen_candidate_ids.add(cand_id)

            # 2. Validate sequence format
            if not seq:
                raise TmProtSequenceValidationError(
                    f"Candidate '{cand_id}' has an empty amino acid sequence."
                )

            invalid_chars = [c for c in seq if c not in CANONICAL_AA_SET]
            if invalid_chars:
                unique_invalid = sorted(list(set(invalid_chars)))
                raise TmProtSequenceValidationError(
                    f"Candidate '{cand_id}' contains non-canonical amino acid characters: {unique_invalid}. "
                    f"Only the 20 standard canonical amino acids are supported."
                )

            # 3. Prevent accidental sequence truncation or length mismatch
            actual_len = len(seq)
            if declared_len is not None and declared_len != actual_len:
                raise TmProtBatchExportError(
                    f"Candidate '{cand_id}' sequence length mismatch: declared {declared_len}, "
                    f"actual sequence has {actual_len} residues. Truncation or corruption detected."
                )

            # Minimum length check (upstream filter threshold)
            if actual_len < MIN_TMPROT_SEQUENCE_LENGTH:
                raise TmProtBatchExportError(
                    f"Candidate '{cand_id}' sequence length ({actual_len}) is below upstream TmProt "
                    f"minimum threshold of {MIN_TMPROT_SEQUENCE_LENGTH} residues."
                )

            # Verified maximum untruncated length check
            # In upstream cli.py, tokenizer(seq, max_length=512, truncation=True) prepends <s> and appends </s>,
            # discarding any residues past index 510. Reject sequences > 510 to prevent silent truncation.
            if actual_len > MAX_EFFECTIVE_UNTRUNCATED_LENGTH:
                raise TmProtBatchExportError(
                    f"Candidate '{cand_id}' sequence length ({actual_len}) exceeds the verified "
                    f"untruncated maximum of {MAX_EFFECTIVE_UNTRUNCATED_LENGTH} residues. "
                    f"ESM2 tokenization (max_length=512 with <s> and </s> special tokens) would silently truncate "
                    f"residues {MAX_EFFECTIVE_UNTRUNCATED_LENGTH + 1}–{actual_len}. "
                    f"Sequence rejected before export to prevent partial sequence evaluation."
                )

            seq_sha256 = hashlib.sha256(seq.encode("utf-8")).hexdigest()

            cand_item = TmProtExportCandidateItem(
                candidate_id=cand_id,
                target_id=target_id,
                sequence=seq,
                sequence_length=actual_len,
                sequence_sha256=seq_sha256,
                source_models=list(source_models),
                generation_type=gen_type,
            )
            validated_items.append(cand_item)

            # Build FASTA entry
            fasta_lines.append(f">{cand_id} target={target_id} len={actual_len} sha256={seq_sha256[:8]}")
            # Format sequence in 80-character lines
            for i in range(0, actual_len, 80):
                fasta_lines.append(seq[i : i + 80])

        fasta_content = "\n".join(fasta_lines) + "\n"

        # Build complete manifest
        manifest = TmProtExportManifest(
            manifest_version=CURRENT_MANIFEST_SCHEMA_VERSION,
            job_id=clean_job_id,
            created_at=created_ts,
            predictor_name=TMPROT_MODEL_IDENTIFIER,
            adapter_revision=TMPROT_ADAPTER_REVISION,
            base_model=ESM2_BASE_MODEL_IDENTIFIER,
            base_model_revision=ESM2_BASE_MODEL_REVISION,
            licensing_status="UNRESOLVED_PENDING_UPSTREAM_CLARIFICATION",
            licensing_statement=LICENSING_STATUS_NOTICE,
            total_candidates=len(validated_items),
            candidates=validated_items,
        )

        manifest_dict = manifest.model_dump()

        result: Dict[str, Any] = {
            "job_id": clean_job_id,
            "manifest": manifest,
            "manifest_dict": manifest_dict,
            "fasta_content": fasta_content,
            "candidate_count": len(validated_items),
            "manifest_path": None,
            "fasta_path": None,
            "zip_path": None,
        }

        # Write to filesystem if output_dir specified
        if output_dir:
            out_path = Path(output_dir)
            out_path.mkdir(parents=True, exist_ok=True)

            manifest_file = out_path / "manifest.json"
            manifest_json_str = json.dumps(manifest_dict, indent=2, sort_keys=True)
            with open(manifest_file, "w", encoding="utf-8") as f:
                f.write(manifest_json_str)
            result["manifest_path"] = str(manifest_file)

            fasta_file = out_path / "candidates.fasta"
            with open(fasta_file, "w", encoding="utf-8") as f:
                f.write(fasta_content)
            result["fasta_path"] = str(fasta_file)

            if create_zip:
                zip_filename = f"{clean_job_id}_tmprot_export.zip"
                zip_path = out_path / zip_filename

                # Use deterministic ZipInfo with fixed timestamp (2026-01-01 00:00:00)
                # and fixed member ordering to guarantee byte-for-byte reproducibility
                fixed_zip_time = (2026, 1, 1, 0, 0, 0)
                with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                    # Entry 1: manifest.json
                    m_bytes = manifest_json_str.encode("utf-8")
                    zi_manifest = zipfile.ZipInfo("manifest.json", fixed_zip_time)
                    zi_manifest.compress_type = zipfile.ZIP_DEFLATED
                    zi_manifest.file_size = len(m_bytes)
                    zf.writestr(zi_manifest, m_bytes)

                    # Entry 2: candidates.fasta
                    f_bytes = fasta_content.encode("utf-8")
                    zi_fasta = zipfile.ZipInfo("candidates.fasta", fixed_zip_time)
                    zi_fasta.compress_type = zipfile.ZIP_DEFLATED
                    zi_fasta.file_size = len(f_bytes)
                    zf.writestr(zi_fasta, f_bytes)

                result["zip_path"] = str(zip_path)

        return result
