"""Reusable CPU-testable helper functions for TmProt Colab batch validation, inference, and packaging.

Extracted logic shared between IPDP-2 batch verification and Colab batch execution:
- FASTA parsing with duplicate and header reconciliation.
- Manifest and FASTA concordance, canonical alphabet, length limits, and SHA-256 verification.
- Rejection handling preserving declared hashes for importer reconciliation.
- Chunk result construction with duplicate prevention.
- Return manifest compilation.
"""

from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from property_prediction.thermostability.schemas import (
    CURRENT_MANIFEST_SCHEMA_VERSION,
    ESM2_BASE_MODEL_IDENTIFIER,
    ESM2_BASE_MODEL_REVISION,
    LICENSING_STATUS_NOTICE,
    MAX_TMPROT_UNTRUNCATED_RESIDUES,
    MIN_TMPROT_SEQUENCE_LENGTH,
    SCIENTIFIC_GENERALIZATION_WARNING,
    TMPROT_ADAPTER_REVISION,
    TMPROT_MODEL_IDENTIFIER,
)

CANONICAL_AA_SET: Set[str] = set("ACDEFGHIKLMNPQRSTVWY")


def parse_fasta_content(fasta_text: str) -> Tuple[Dict[str, str], List[str]]:
    """
    Parses FASTA format text into candidate sequence records.

    Returns:
        Tuple of (records_dict, duplicate_ids_list)
        where records_dict maps candidate_id -> sequence.
    """
    records: Dict[str, str] = {}
    duplicate_ids: List[str] = []
    current_id: Optional[str] = None
    seq_chunks: List[str] = []

    for line in fasta_text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.startswith(">"):
            if current_id:
                full_seq = "".join(seq_chunks).upper()
                if current_id in records:
                    duplicate_ids.append(current_id)
                else:
                    records[current_id] = full_seq
            header = line[1:].strip().split()[0]
            current_id = header
            seq_chunks = []
        else:
            seq_chunks.append(line)

    if current_id:
        full_seq = "".join(seq_chunks).upper()
        if current_id in records:
            duplicate_ids.append(current_id)
        else:
            records[current_id] = full_seq

    return records, duplicate_ids


def validate_batch_inputs(
    manifest_data: Dict[str, Any],
    fasta_text: str,
) -> Dict[str, Any]:
    """
    Validates manifest and FASTA inputs for a TmProt batch run.

    Reconciles:
    - Manifest schema version == '1.0.0'.
    - Duplicate manifest candidate IDs.
    - Duplicate FASTA candidate IDs.
    - Missing FASTA entries (in manifest but not FASTA).
    - Unexpected FASTA entries (in FASTA but not manifest).
    - Sequence identity and length boundaries [20, 510].
    - Sequence SHA-256 matching. On mismatch, preserves original declared SHA-256.

    Returns:
        Dict containing:
        - 'job_id': str
        - 'valid_candidates': List[Dict]
        - 'rejected_candidates': List[Dict]
        - 'unexpected_fasta_ids': List[str]
        - 'duplicate_fasta_ids': List[str]
    """
    schema_ver = manifest_data.get("manifest_version")
    if schema_ver != CURRENT_MANIFEST_SCHEMA_VERSION:
        raise ValueError(f"Unsupported manifest_version '{schema_ver}'. Expected '{CURRENT_MANIFEST_SCHEMA_VERSION}'.")

    job_id = str(manifest_data.get("job_id") or "").strip()
    if not job_id:
        raise ValueError("Manifest missing required 'job_id' field.")

    fasta_records, duplicate_fasta_ids = parse_fasta_content(fasta_text)

    manifest_candidates = manifest_data.get("candidates") or []
    manifest_ids = set()
    manifest_duplicates = set()

    for item in manifest_candidates:
        cid = str(item.get("candidate_id") or "").strip()
        if cid in manifest_ids:
            manifest_duplicates.add(cid)
        manifest_ids.add(cid)

    fasta_ids = set(fasta_records.keys())
    unexpected_fasta_ids = sorted(list(fasta_ids - manifest_ids))

    valid_candidates: List[Dict[str, Any]] = []
    rejected_candidates: List[Dict[str, Any]] = []
    seen_ids: Set[str] = set()

    for item in manifest_candidates:
        cid = str(item.get("candidate_id") or "").strip()
        seq = str(item.get("sequence") or "").strip().upper()
        target_id = str(item.get("target_id") or "default_target").strip()
        declared_sha = str(item.get("sequence_sha256") or "").strip().lower()

        # 1. Duplicate in manifest
        if cid in seen_ids:
            rejected_candidates.append({
                "candidate_id": cid,
                "target_id": target_id,
                "sequence_sha256": declared_sha,
                "reason": f"Duplicate candidate_id '{cid}' in manifest.",
            })
            continue
        seen_ids.add(cid)

        # 2. Duplicate in FASTA
        if cid in duplicate_fasta_ids:
            rejected_candidates.append({
                "candidate_id": cid,
                "target_id": target_id,
                "sequence_sha256": declared_sha,
                "reason": f"Duplicate record for candidate '{cid}' found in FASTA file.",
            })
            continue

        # 3. Missing in FASTA
        if cid not in fasta_records:
            rejected_candidates.append({
                "candidate_id": cid,
                "target_id": target_id,
                "sequence_sha256": declared_sha,
                "reason": f"Candidate '{cid}' declared in manifest but missing from FASTA file.",
            })
            continue

        fasta_seq = fasta_records[cid]

        # 4. Sequence string mismatch between manifest and FASTA
        if fasta_seq != seq:
            rejected_candidates.append({
                "candidate_id": cid,
                "target_id": target_id,
                "sequence_sha256": declared_sha,  # Preserve declared hash for importer reconciliation
                "reason": f"Sequence string mismatch between manifest and FASTA for candidate '{cid}'.",
            })
            continue

        # 5. SHA-256 verification (preserve declared_sha on rejection!)
        actual_sha = hashlib.sha256(seq.encode("utf-8")).hexdigest().lower()
        if actual_sha != declared_sha:
            rejected_candidates.append({
                "candidate_id": cid,
                "target_id": target_id,
                "sequence_sha256": declared_sha,  # Strict safeguard: retain declared hash for importer matching
                "reason": f"SHA-256 mismatch for candidate '{cid}': declared {declared_sha}, actual FASTA sequence produced {actual_sha}.",
            })
            continue

        # 6. Canonical alphabet check
        non_canonical = set(seq) - CANONICAL_AA_SET
        if non_canonical:
            rejected_candidates.append({
                "candidate_id": cid,
                "target_id": target_id,
                "sequence_sha256": declared_sha,
                "reason": f"Candidate '{cid}' contains non-canonical amino acids: {sorted(list(non_canonical))}.",
            })
            continue

        # 7. Length boundary checks [20, 510]
        seq_len = len(seq)
        if seq_len < MIN_TMPROT_SEQUENCE_LENGTH:
            rejected_candidates.append({
                "candidate_id": cid,
                "target_id": target_id,
                "sequence_sha256": declared_sha,
                "reason": f"Candidate '{cid}' length ({seq_len}) is below minimum threshold of {MIN_TMPROT_SEQUENCE_LENGTH} residues.",
            })
            continue

        if seq_len > MAX_TMPROT_UNTRUNCATED_RESIDUES:
            rejected_candidates.append({
                "candidate_id": cid,
                "target_id": target_id,
                "sequence_sha256": declared_sha,
                "reason": (
                    f"Candidate '{cid}' length ({seq_len}) exceeds untruncated limit of "
                    f"{MAX_TMPROT_UNTRUNCATED_RESIDUES} residues (rejected to prevent partial evaluation)."
                ),
            })
            continue

        valid_candidates.append({
            "candidate_id": cid,
            "target_id": target_id,
            "sequence": seq,
            "sequence_sha256": declared_sha,
            "sequence_length": seq_len,
        })

    return {
        "job_id": job_id,
        "valid_candidates": valid_candidates,
        "rejected_candidates": rejected_candidates,
        "unexpected_fasta_ids": unexpected_fasta_ids,
        "duplicate_fasta_ids": duplicate_fasta_ids,
    }


def build_prediction_record(
    item: Dict[str, Any],
    raw_score: float,
    device_str: str = "cuda:0",
    predicted_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Constructs a successful prediction record preserving exact unrounded float score."""
    if not isinstance(raw_score, (int, float)) or not math.isfinite(raw_score):
        raise ValueError(f"raw_score must be a finite float or int, got {raw_score}")

    ts = predicted_at or datetime.now(timezone.utc).isoformat()

    return {
        "candidate_id": item["candidate_id"],
        "target_id": item.get("target_id"),
        "sequence_sha256": item["sequence_sha256"],
        "status": "predicted",
        "prediction_type": "melting_temperature",
        "raw_score": float(raw_score),
        "units": "°C",
        "higher_is_better": True,
        "error_message": None,
        "skip_reason": None,
        "model_name": TMPROT_MODEL_IDENTIFIER,
        "adapter_revision": TMPROT_ADAPTER_REVISION,
        "base_model": ESM2_BASE_MODEL_IDENTIFIER,
        "base_model_revision": ESM2_BASE_MODEL_REVISION,
        "execution_device": device_str,
        "predicted_at": ts,
        "is_computational": True,
        "is_experimental": False,
        "score_interpretation": "Predicted protein melting temperature (Tm) in degrees Celsius (°C). Higher values indicate greater thermal stability.",
        "scientific_warning": SCIENTIFIC_GENERALIZATION_WARNING,
        "licensing_status": "UNRESOLVED_PENDING_UPSTREAM_CLARIFICATION",
    }


def build_failed_record(
    item: Dict[str, Any],
    error_message: str,
    device_str: str = "cuda:0",
    predicted_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Constructs a failed prediction record without a raw score."""
    ts = predicted_at or datetime.now(timezone.utc).isoformat()

    return {
        "candidate_id": item["candidate_id"],
        "target_id": item.get("target_id"),
        "sequence_sha256": item["sequence_sha256"],
        "status": "failed",
        "prediction_type": "melting_temperature",
        "raw_score": None,
        "units": "°C",
        "higher_is_better": True,
        "error_message": str(error_message),
        "skip_reason": None,
        "model_name": TMPROT_MODEL_IDENTIFIER,
        "adapter_revision": TMPROT_ADAPTER_REVISION,
        "base_model": ESM2_BASE_MODEL_IDENTIFIER,
        "base_model_revision": ESM2_BASE_MODEL_REVISION,
        "execution_device": device_str,
        "predicted_at": ts,
        "is_computational": True,
        "is_experimental": False,
        "score_interpretation": "Predicted protein melting temperature (Tm) in degrees Celsius (°C). Higher values indicate greater thermal stability.",
        "scientific_warning": SCIENTIFIC_GENERALIZATION_WARNING,
        "licensing_status": "UNRESOLVED_PENDING_UPSTREAM_CLARIFICATION",
    }


def process_chunk_safely(
    chunk: List[Dict[str, Any]],
    scores_or_exception: Any,
    device_str: str = "cuda:0",
) -> Tuple[List[Dict[str, Any]], bool]:
    """
    Processes mini-batch predictions into an isolated temporary chunk list.

    Guarantees:
    - If any score is invalid or an exception occurs, temporary results are discarded.
    - Prevents partial-batch results from being appended to global results before chunk completion.

    Returns:
        Tuple of (chunk_records_list, is_success_bool)
    """
    if isinstance(scores_or_exception, Exception):
        return [], False

    raw_scores = scores_or_exception
    if len(raw_scores) != len(chunk):
        return [], False

    temp_chunk_results = []
    for item, score in zip(chunk, raw_scores):
        if not isinstance(score, (int, float)) or not math.isfinite(score):
            # Invalidate whole chunk on any non-finite score
            return [], False
        rec = build_prediction_record(item, score, device_str=device_str)
        temp_chunk_results.append(rec)

    return temp_chunk_results, True


def compile_return_manifest(
    job_id: str,
    results: List[Dict[str, Any]],
    environment_info: Optional[Dict[str, Any]] = None,
    completed_at: Optional[str] = None,
) -> Dict[str, Any]:
    """Compiles complete return manifest matching TmProtReturnManifest schema."""
    ts = completed_at or datetime.now(timezone.utc).isoformat()
    return {
        "manifest_version": CURRENT_MANIFEST_SCHEMA_VERSION,
        "job_id": job_id,
        "completed_at": ts,
        "environment_info": environment_info or {},
        "total_results": len(results),
        "results": results,
    }
