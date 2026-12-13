"""
Deterministic Structural Provenance Verification Service (Stage 5B-4F-5A-3).

Centralized service responsible for verifying structural prediction provenance,
artifact integrity, and inference execution authenticity for multi-objective
Pareto ranking (Profiles B and C).

Rigidly distinguishes artifact integrity from inference execution authenticity:
- Level 1: adapter_verified (Local verified in-process execution with runtime telemetry)
- Level 2: batch_integrity_verified (Externally imported batch with cryptographic manifest & PDB integrity)
- Level 3: attested_execution (External execution verified via cryptographic hardware/software attestation)
- Level 4: unverified (Missing, contradictory, invalid, or ambiguous evidence - strictly disqualified)
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import uuid
import zipfile
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional, Set, Tuple

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.persistence.models.generation import (
    CandidateModel,
    GenerationCandidateModel,
    GenerationModel,
)
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.models.structural_provenance import (
    StructuralBatchArchiveModel,
    StructuralCandidateVerificationModel,
    StructuralBatchArchiveHistoryModel,
)


class ArchiveDigestMismatchError(Exception):
    """Raised when an external batch archive hash differs from the previously anchored reference digest."""
    pass


class ConcurrentReanchorConflictError(Exception):
    """Raised when an optimistic concurrency control conflict occurs during archive re-anchoring."""
    pass


class ReanchorSessionNotCleanError(Exception):
    """Raised when reanchor_archive is called on a session with pending uncommitted ORM changes."""
    pass


class StructuralEvidenceLevel(str, Enum):
    """Authoritative structural evidence tiers for multi-objective ranking eligibility."""
    ADAPTER_VERIFIED = "adapter_verified"
    BATCH_INTEGRITY_VERIFIED = "batch_integrity_verified"
    ATTESTED_EXECUTION = "attested_execution"
    UNVERIFIED = "unverified"


class ProvenanceExclusionCode(str, Enum):
    """Machine-readable diagnostic codes for provenance verification failures."""
    MISSING_CANDIDATE = "MISSING_CANDIDATE"
    CANDIDATE_NOT_IN_GENERATION = "CANDIDATE_NOT_IN_GENERATION"
    AMBIGUOUS_CANDIDATE_PREFIX = "AMBIGUOUS_CANDIDATE_PREFIX"
    MISSING_STRUCTURE_PREDICTION = "MISSING_STRUCTURE_PREDICTION"
    AMBIGUOUS_STRUCTURE_PREDICTIONS = "AMBIGUOUS_STRUCTURE_PREDICTIONS"
    MISSING_STRUCTURAL_EVALUATION = "MISSING_STRUCTURAL_EVALUATION"
    AMBIGUOUS_STRUCTURAL_EVALUATIONS = "AMBIGUOUS_STRUCTURAL_EVALUATIONS"
    GENERATION_MISMATCH = "GENERATION_MISMATCH"
    TARGET_MISMATCH = "TARGET_MISMATCH"
    MOCK_EVIDENCE_REJECTED = "MOCK_EVIDENCE_REJECTED"
    ARTIFACT_FILE_NOT_FOUND = "ARTIFACT_FILE_NOT_FOUND"
    ARTIFACT_HASH_MISMATCH = "ARTIFACT_HASH_MISMATCH"
    EVALUATION_HASH_MISMATCH = "EVALUATION_HASH_MISMATCH"
    SEQUENCE_MISMATCH = "SEQUENCE_MISMATCH"
    PLDDT_OUT_OF_BOUNDS = "PLDDT_OUT_OF_BOUNDS"
    PLDDT_RECOMPUTATION_MISMATCH = "PLDDT_RECOMPUTATION_MISMATCH"
    INVALID_GEOMETRY = "INVALID_GEOMETRY"
    MISSING_RUNTIME_TELEMETRY = "MISSING_RUNTIME_TELEMETRY"
    INVALID_MODEL_IDENTITY = "INVALID_MODEL_IDENTITY"
    MISSING_BATCH_ARCHIVE = "MISSING_BATCH_ARCHIVE"
    AMBIGUOUS_BATCH_ARCHIVE = "AMBIGUOUS_BATCH_ARCHIVE"
    CORRUPT_BATCH_ARCHIVE = "CORRUPT_BATCH_ARCHIVE"
    ARCHIVE_DIGEST_MISMATCH = "ARCHIVE_DIGEST_MISMATCH"
    MISSING_BATCH_MANIFEST = "MISSING_BATCH_MANIFEST"
    BATCH_MANIFEST_MISMATCH = "BATCH_MANIFEST_MISMATCH"
    UNVERIFIABLE_ATTESTATION = "UNVERIFIABLE_ATTESTATION"
    UNVERIFIED_EVIDENCE = "UNVERIFIED_EVIDENCE"


class AttestationEvidence(BaseModel):
    """Evidence interface for verifiable cryptographic execution attestations."""
    model_config = ConfigDict(frozen=True)

    attestation_type: str = Field(..., description="Type of attestation (e.g. 'hardware_enclave_quote', 'signed_provenance_receipt')")
    issuer: str = Field(..., description="Identity, public key, or authority that signed the receipt")
    signature: str = Field(..., description="Cryptographic signature string")
    payload: Dict[str, Any] = Field(default_factory=dict, description="Signed execution telemetry payload")
    certificate_chain: Optional[List[str]] = Field(None, description="Optional certificate chain verifying the issuer")


class StructuralProvenanceVerificationResult(BaseModel):
    """Comprehensive, deterministic structural provenance verification outcome for a candidate."""
    model_config = ConfigDict(frozen=True)

    evidence_level: StructuralEvidenceLevel = Field(..., description="Classified evidence tier")
    is_verified: bool = Field(..., description="True if evidence qualifies for verified structural ranking")
    is_eligible_for_profile_b: bool = Field(..., description="True if candidate satisfies structural provenance for Profile B")
    is_eligible_for_profile_c: bool = Field(..., description="True if candidate satisfies structural provenance for Profile C")
    verification_timestamp: str = Field(..., description="ISO 8601 UTC timestamp of verification execution")
    candidate_id: str = Field(..., description="Submitted candidate ID")
    canonical_candidate_id: Optional[str] = Field(None, description="Resolved 69-character canonical candidate ID")
    generation_id: str = Field(..., description="Target generation run ID")
    prediction_id: Optional[str] = Field(None, description="Resolved structure prediction record ID")
    structural_evaluation_id: Optional[str] = Field(None, description="Resolved structural evaluation record ID")
    target_structure_id: Optional[str] = Field(None, description="Target structure identifier")
    target_chain: Optional[str] = Field(None, description="Target chain identifier")
    candidate_artifact_sha256: Optional[str] = Field(None, description="Cryptographic SHA-256 of candidate PDB artifact")
    target_artifact_sha256: Optional[str] = Field(None, description="Cryptographic SHA-256 of target PDB structure")
    batch_archive_path: Optional[str] = Field(None, description="Path of resolved outer batch export ZIP archive")
    batch_archive_sha256: Optional[str] = Field(None, description="Cryptographic SHA-256 of outer batch ZIP archive container file")
    is_execution_authenticated: bool = Field(False, description="True ONLY if inference execution authenticity was independently/cryptographically attested")
    execution_authenticity_notes: Optional[str] = Field(None, description="Explicit statement regarding execution authenticity verification status")
    verified_checks: List[str] = Field(default_factory=list, description="List of checks that passed successfully")
    failed_checks: List[str] = Field(default_factory=list, description="List of failed verification checks")
    warnings: List[str] = Field(default_factory=list, description="Non-fatal operational or scientific warnings")
    machine_readable_exclusion_codes: List[str] = Field(default_factory=list, description="Machine-readable diagnostic failure codes")
    evidence_summary: str = Field(..., description="Human-readable synthesis of verification basis and caveats")
    reconciliation_id: Optional[str] = Field(None, description="ID of verified append-only evaluation reconciliation ledger row, if resolved via reconciliation")
    reconciled_from_evaluation_ids: Optional[List[str]] = Field(None, description="Sorted list of duplicate evaluation IDs reconciled into structural_evaluation_id")
    reconciliation_classification: Optional[str] = Field(None, description="Reconciliation proof classification (EXACT_EQUIVALENCE_PROVEN or LEGACY_REPRODUCED_EQUIVALENT)")


THREE_TO_ONE = {
    "ALA": "A", "CYS": "C", "ASP": "D", "GLU": "E", "PHE": "F",
    "GLY": "G", "HIS": "H", "ILE": "I", "LYS": "K", "LEU": "L",
    "MET": "M", "ASN": "N", "PRO": "P", "GLN": "Q", "ARG": "R",
    "SER": "S", "THR": "T", "VAL": "V", "TRP": "W", "TYR": "Y",
    "MSE": "M",
}


def parse_pdb_ca_atoms(pdb_content: str) -> Tuple[str, List[float]]:
    """
    Parses C-alpha atoms from a PDB file.

    Extracts:
    1. 1-letter amino acid sequence from residue names in columns 18-20.
    2. pLDDT confidence scores from B-factor column (columns 61-66).

    Returns:
        (sequence_string, b_factors_list)
    """
    seq_chars: List[str] = []
    b_factors: List[float] = []

    for line in pdb_content.splitlines():
        if line.startswith("ATOM") and line[12:16].strip() == "CA":
            res_name = line[17:20].strip()
            one_letter = THREE_TO_ONE.get(res_name, "X")
            seq_chars.append(one_letter)

            try:
                b_val = float(line[60:66].strip())
                b_factors.append(b_val)
            except (ValueError, IndexError):
                b_factors.append(float("nan"))

    return "".join(seq_chars), b_factors


def has_unambiguous_sequential_ca_pdb(pdb_content: str, expected_length: int) -> bool:
    """
    Verifies whether a PDB contains an unambiguous single-chain, single-conformation,
    insertion-free C-alpha trace numbered sequentially 1..expected_length.

    Used to guard residue-by-residue pLDDT array comparison against unsafe positional
    assumptions on multi-chain, altLoc, insertion-code, or gapped numbering structures.
    """
    if expected_length <= 0:
        return False

    chains: Set[str] = set()
    res_nums: List[int] = []
    for line in pdb_content.splitlines():
        if line.startswith("ATOM") and len(line) >= 27 and line[12:16].strip() == "CA":
            if len(line.rstrip("\r\n")) < 66:
                return False
            # Require blank alternate location indicator (col 17) and blank insertion code (col 27)
            if line[16] != " " or line[26] != " ":
                return False
            chains.add(line[21])
            try:
                res_nums.append(int(line[22:26].strip()))
            except ValueError:
                return False

    return len(chains) == 1 and res_nums == list(range(1, expected_length + 1))


def _within_plddt_tolerance(value_a: float, value_b: float, tolerance: float) -> bool:
    """
    Inclusive floating-point tolerance check: |a - b| <= tolerance.

    Applies a minimal IEEE-754 binary subtraction cancellation margin (1e-12 * scale)
    when tolerance > 0 so exact decimal boundaries (e.g. |70.01 - 70.0| == 0.01)
    are not falsely rejected by float64 representation jitter.
    """
    if not (math.isfinite(value_a) and math.isfinite(value_b) and math.isfinite(tolerance)) or tolerance < 0.0:
        return False
    diff = abs(value_a - value_b)
    eps = (1e-12 * max(1.0, abs(value_a), abs(value_b))) if tolerance > 0.0 else 0.0
    return diff <= tolerance + eps


class StructuralProvenanceVerifier:
    """
    Dedicated, deterministic structural provenance verification service.
    
    Verifies:
    1. Candidate generation membership and canonical prefix uniqueness.
    2. Prediction and evaluation record linkage (rejecting arbitrary timestamp sorting).
    3. Candidate PDB artifact presence and cryptographic SHA-256 byte identity.
    4. C-alpha sequence identity against candidate sequence text.
    5. C-alpha pLDDT B-factor canonical bounds [0.0, 100.0] and recomputation consistency.
    6. Structural evaluation Kabsch rotation matrix propriety (det(R) = +1) and artifact SHA match.
    7. Distinction between local in-process adapter telemetry and external batch imports.
    8. Batch manifest validation for external imports.
    """

    def __init__(
        self,
        predicted_structures_dir: str = "results/predicted_structures",
        target_structures_dir: str = "tmp/uploads",
        exports_dir: str = "exports",
    ):
        self.predicted_structures_dir = predicted_structures_dir
        self.target_structures_dir = target_structures_dir
        self.exports_dir = exports_dir

    @staticmethod
    def _parse_json_dict(val: Any) -> Dict[str, Any]:
        """Safely parses JSON string or dict into a dictionary."""
        if val is None:
            return {}
        if isinstance(val, dict):
            return val
        if isinstance(val, str):
            try:
                parsed = json.loads(val)
                return parsed if isinstance(parsed, dict) else {}
            except Exception:
                return {}
        return {}

    def resolve_target_artifact_sha256(self, target_structure_id: Optional[str]) -> Optional[str]:
        """Computes SHA-256 of the target structure PDB file on disk via the shared resolver."""
        from backend.services.structural_reconciliation_service import resolve_target_artifact_path_and_sha256

        _, sha_hex = resolve_target_artifact_path_and_sha256(
            target_structure_id,
            target_structures_dir=self.target_structures_dir,
        )
        return sha_hex

    def verify_attestation(self, attestation: Optional[AttestationEvidence]) -> Tuple[bool, Optional[str]]:
        """
        Verifies cryptographic execution attestation if present.

        Scientific Boundary:
        Without verifiable cryptographic material matching a trusted root,
        attestation is never granted and cannot be simulated.
        """
        if attestation is None:
            return False, "No cryptographic attestation provided"
        # In this stage, no external attestation authority is configured; do not fabricate signatures.
        return False, "Unverifiable attestation: No trusted root of trust configured for external runner"

    def verify_candidate(
        self,
        session: Session,
        generation_id: str,
        candidate_id: str,
        target_structure_id: Optional[str] = None,
        target_chain_id: Optional[str] = None,
        candidate_sequence: Optional[str] = None,
        plddt_tolerance: float = 0.01,
    ) -> StructuralProvenanceVerificationResult:
        """
        Performs complete, deterministic provenance verification for an individual candidate.

        Args:
            session: Active SQLAlchemy session.
            generation_id: Originating generation identifier.
            candidate_id: Candidate identifier (canonical 69-character ID or prefix).
            target_structure_id: Optional expected target structure ID.
            target_chain_id: Optional expected target chain ID.
            candidate_sequence: Optional explicit amino acid sequence for concordance check.
            plddt_tolerance: Inclusive numerical tolerance for recomputed mean and residue-level
                pLDDT comparisons. Defaults to 0.01 to accommodate legacy/external two-decimal
                rounded records (where |x - round(x, 2)| <= 0.005 plus IEEE-754 ULP margin)
                alongside full-precision records, while rejecting discrepancies > 0.01.

        Returns:
            StructuralProvenanceVerificationResult with evidence tier, verified status, and failure codes.
        """
        now_utc = datetime.now(timezone.utc).isoformat()
        clean_gen = (generation_id or "").strip()
        clean_cid = (candidate_id or "").strip()

        verified_checks: List[str] = []
        failed_checks: List[str] = []
        warnings: List[str] = []
        exclusion_codes: List[str] = []

        # ---------------------------------------------------------------------
        # 1. Candidate Membership and Unambiguous Prefix Resolution
        # ---------------------------------------------------------------------
        cand_stmt = (
            select(GenerationCandidateModel.candidate_id)
            .where(
                GenerationCandidateModel.generation_id == clean_gen,
                (GenerationCandidateModel.candidate_id == clean_cid)
                | (GenerationCandidateModel.candidate_id.startswith(clean_cid)),
            )
            .distinct()
        )
        matched_cids = list(session.scalars(cand_stmt).all())

        if not matched_cids:
            failed_checks.append("CANDIDATE_NOT_IN_GENERATION")
            exclusion_codes.append(ProvenanceExclusionCode.CANDIDATE_NOT_IN_GENERATION.value)
            return StructuralProvenanceVerificationResult(
                evidence_level=StructuralEvidenceLevel.UNVERIFIED,
                is_verified=False,
                is_eligible_for_profile_b=False,
                is_eligible_for_profile_c=False,
                verification_timestamp=now_utc,
                candidate_id=clean_cid,
                canonical_candidate_id=None,
                generation_id=clean_gen,
                failed_checks=failed_checks,
                machine_readable_exclusion_codes=exclusion_codes,
                evidence_summary=f"Candidate '{clean_cid}' is not a member of generation '{clean_gen}'.",
            )

        if len(matched_cids) > 1:
            failed_checks.append("AMBIGUOUS_CANDIDATE_PREFIX")
            exclusion_codes.append(ProvenanceExclusionCode.AMBIGUOUS_CANDIDATE_PREFIX.value)
            return StructuralProvenanceVerificationResult(
                evidence_level=StructuralEvidenceLevel.UNVERIFIED,
                is_verified=False,
                is_eligible_for_profile_b=False,
                is_eligible_for_profile_c=False,
                verification_timestamp=now_utc,
                candidate_id=clean_cid,
                canonical_candidate_id=None,
                generation_id=clean_gen,
                failed_checks=failed_checks,
                machine_readable_exclusion_codes=exclusion_codes,
                evidence_summary=(
                    f"Candidate prefix '{clean_cid}' matches multiple candidates in generation '{clean_gen}': "
                    f"{sorted(matched_cids)}. Canonical candidate ID required."
                ),
            )

        canonical_cid = matched_cids[0]
        verified_checks.append("CANDIDATE_MEMBERSHIP_RESOLVED")

        # Resolve candidate sequence text and sequence SHA
        cand_model = session.scalars(
            select(CandidateModel).where(CandidateModel.candidate_id == canonical_cid)
        ).first()

        expected_seq = candidate_sequence or (cand_model.sequence_text if cand_model else None)
        expected_seq_sha = cand_model.sequence_sha256 if cand_model else None

        # ---------------------------------------------------------------------
        # 2. Structure Prediction Resolution (No Timestamp Sorting)
        # ---------------------------------------------------------------------
        pred_stmt = select(StructurePredictionModel).where(
            (StructurePredictionModel.candidate_id == canonical_cid)
            | (StructurePredictionModel.candidate_id == clean_cid)
        )
        all_preds = list(session.scalars(pred_stmt).all())

        # Scoping: separate predictions for this generation from other generations
        gen_preds: List[StructurePredictionModel] = []
        for p in all_preds:
            p_meta = self._parse_json_dict(p.execution_metadata)
            if p_meta.get("generation_id") == clean_gen:
                gen_preds.append(p)

        completed_preds = [p for p in gen_preds if p.status == "completed"]

        if not completed_preds:
            failed_checks.append("MISSING_STRUCTURE_PREDICTION")
            exclusion_codes.append(ProvenanceExclusionCode.MISSING_STRUCTURE_PREDICTION.value)
            return StructuralProvenanceVerificationResult(
                evidence_level=StructuralEvidenceLevel.UNVERIFIED,
                is_verified=False,
                is_eligible_for_profile_b=False,
                is_eligible_for_profile_c=False,
                verification_timestamp=now_utc,
                candidate_id=clean_cid,
                canonical_candidate_id=canonical_cid,
                generation_id=clean_gen,
                failed_checks=failed_checks,
                machine_readable_exclusion_codes=exclusion_codes,
                evidence_summary=f"No completed structure prediction found for candidate '{canonical_cid}' in generation '{clean_gen}'.",
            )

        if len(completed_preds) > 1:
            # Explicit rule: Do not use timestamps or newest-record selection to resolve ambiguous records
            failed_checks.append("AMBIGUOUS_STRUCTURE_PREDICTIONS")
            exclusion_codes.append(ProvenanceExclusionCode.AMBIGUOUS_STRUCTURE_PREDICTIONS.value)
            pred_ids = [p.prediction_id for p in completed_preds]
            return StructuralProvenanceVerificationResult(
                evidence_level=StructuralEvidenceLevel.UNVERIFIED,
                is_verified=False,
                is_eligible_for_profile_b=False,
                is_eligible_for_profile_c=False,
                verification_timestamp=now_utc,
                candidate_id=clean_cid,
                canonical_candidate_id=canonical_cid,
                generation_id=clean_gen,
                failed_checks=failed_checks,
                machine_readable_exclusion_codes=exclusion_codes,
                evidence_summary=(
                    f"Ambiguous completed structure predictions for candidate '{canonical_cid}' in generation '{clean_gen}': "
                    f"found {len(completed_preds)} records ({pred_ids}). Timestamp-based selection is prohibited."
                ),
            )

        selected_pred = completed_preds[0]
        verified_checks.append("STRUCTURE_PREDICTION_RESOLVED")

        # Mock quarantine check on prediction
        is_pred_mock = bool(selected_pred.is_mock) or (selected_pred.predictor_name or "").strip().lower() in ("mock", "mock_predictor", "mock_esmfold")
        if is_pred_mock:
            failed_checks.append("MOCK_EVIDENCE_REJECTED")
            exclusion_codes.append(ProvenanceExclusionCode.MOCK_EVIDENCE_REJECTED.value)

        # ---------------------------------------------------------------------
        # 3. Structural Evaluation Resolution (No Timestamp Sorting)
        # ---------------------------------------------------------------------
        eval_stmt = select(StructuralEvaluationModel).where(
            (StructuralEvaluationModel.candidate_id == canonical_cid)
            | (StructuralEvaluationModel.candidate_id == clean_cid),
            StructuralEvaluationModel.prediction_id == selected_pred.prediction_id,
        )
        all_evals = list(session.scalars(eval_stmt).all())

        # Target filtering
        if target_structure_id is not None:
            target_evals = [e for e in all_evals if e.target_structure_id == target_structure_id]
        else:
            target_evals = all_evals

        if target_chain_id is not None:
            target_evals = [e for e in target_evals if e.target_chain_id == target_chain_id]

        completed_evals = [e for e in target_evals if e.evaluation_status == "evaluated"]
        reconciliation_outcome = None

        if not completed_evals:
            failed_checks.append("MISSING_STRUCTURAL_EVALUATION")
            exclusion_codes.append(ProvenanceExclusionCode.MISSING_STRUCTURAL_EVALUATION.value)
            selected_eval = None
        elif len(completed_evals) > 1:
            distinct_tids = {e.target_structure_id for e in completed_evals}
            distinct_chains = {e.target_chain_id for e in completed_evals}
            selected_eval = None
            if len(distinct_tids) == 1 and len(distinct_chains) == 1:
                eff_tid = target_structure_id or completed_evals[0].target_structure_id
                eff_chain = target_chain_id or completed_evals[0].target_chain_id
                eff_target_sha = self.resolve_target_artifact_sha256(eff_tid)
                from backend.services.structural_reconciliation_service import structural_reconciliation_service

                rec_res = structural_reconciliation_service.resolve_reconciled_evaluation(
                    session=session,
                    generation_id=clean_gen,
                    candidate_id=canonical_cid,
                    prediction_id=selected_pred.prediction_id,
                    target_structure_id=eff_tid,
                    target_chain_id=eff_chain,
                    evaluated_records=completed_evals,
                    prediction_record=selected_pred,
                    target_artifact_sha256=eff_target_sha,
                    target_structures_dir=self.target_structures_dir,
                )
                if rec_res.reconciled and rec_res.selected_evaluation_id:
                    matched_canonical = [
                        e for e in completed_evals if e.evaluation_id == rec_res.selected_evaluation_id
                    ]
                    if len(matched_canonical) == 1:
                        selected_eval = matched_canonical[0]
                        reconciliation_outcome = rec_res
                        verified_checks.append("STRUCTURAL_EVALUATION_RECONCILED")
                        verified_checks.append("STRUCTURAL_EVALUATION_RESOLVED")

            if selected_eval is None:
                failed_checks.append("AMBIGUOUS_STRUCTURAL_EVALUATIONS")
                exclusion_codes.append(ProvenanceExclusionCode.AMBIGUOUS_STRUCTURAL_EVALUATIONS.value)
        else:
            selected_eval = completed_evals[0]
            verified_checks.append("STRUCTURAL_EVALUATION_RESOLVED")

        if selected_eval is not None:
            # Evaluation mock check
            if selected_eval.is_mock:
                failed_checks.append("MOCK_EVIDENCE_REJECTED")
                exclusion_codes.append(ProvenanceExclusionCode.MOCK_EVIDENCE_REJECTED.value)

            # Geometry check (Kabsch rotation matrix det(R) = +1)
            if not selected_eval.geometry_valid:
                failed_checks.append("INVALID_GEOMETRY")
                exclusion_codes.append(ProvenanceExclusionCode.INVALID_GEOMETRY.value)
            else:
                verified_checks.append("GEOMETRY_VALID")

            # Hash linkage: evaluation.artifact_sha256 must match prediction.structure_file_sha256
            if selected_eval.artifact_sha256 != selected_pred.structure_file_sha256:
                failed_checks.append("EVALUATION_HASH_MISMATCH")
                exclusion_codes.append(ProvenanceExclusionCode.EVALUATION_HASH_MISMATCH.value)
            else:
                verified_checks.append("EVALUATION_ARTIFACT_HASH_MATCH")

        # ---------------------------------------------------------------------
        # 4. Candidate PDB Artifact on Disk & Coordinate Verification
        # ---------------------------------------------------------------------
        candidate_artifact_sha256: Optional[str] = None
        target_artifact_sha256 = self.resolve_target_artifact_sha256(
            target_structure_id or (selected_eval.target_structure_id if selected_eval else None)
        )

        candidate_pdb_bytes: Optional[bytes] = None
        pdb_path_checked = None

        candidate_pdb_candidates = [
            os.path.join(self.predicted_structures_dir, selected_pred.output_structure_path) if selected_pred.output_structure_path else None,
            selected_pred.output_structure_path,
            os.path.join(self.predicted_structures_dir, clean_gen, f"{canonical_cid}.pdb"),
            os.path.join(self.predicted_structures_dir, clean_gen, f"{canonical_cid[:17]}.pdb"),
        ]

        for p_cand in candidate_pdb_candidates:
            if p_cand and os.path.exists(p_cand):
                pdb_path_checked = p_cand
                try:
                    with open(p_cand, "rb") as f:
                        candidate_pdb_bytes = f.read()
                    break
                except Exception:
                    pass

        if candidate_pdb_bytes is None:
            failed_checks.append("ARTIFACT_FILE_NOT_FOUND")
            exclusion_codes.append(ProvenanceExclusionCode.ARTIFACT_FILE_NOT_FOUND.value)
        else:
            candidate_artifact_sha256 = hashlib.sha256(candidate_pdb_bytes).hexdigest()

            # Hash match against database prediction record
            if candidate_artifact_sha256 != selected_pred.structure_file_sha256:
                failed_checks.append("ARTIFACT_HASH_MISMATCH")
                exclusion_codes.append(ProvenanceExclusionCode.ARTIFACT_HASH_MISMATCH.value)
            else:
                verified_checks.append("CANDIDATE_PDB_HASH_MATCH")

            # Parse C-alpha sequence and B-factors from PDB
            pdb_str = candidate_pdb_bytes.decode("utf-8", errors="ignore")
            parsed_seq, b_factors = parse_pdb_ca_atoms(pdb_str)

            if not b_factors:
                failed_checks.append("NO_CALPHA_COORDINATES")
                exclusion_codes.append(ProvenanceExclusionCode.INVALID_GEOMETRY.value)
            else:
                # Sequence match against expected candidate sequence
                if expected_seq and parsed_seq != expected_seq:
                    failed_checks.append("SEQUENCE_MISMATCH")
                    exclusion_codes.append(ProvenanceExclusionCode.SEQUENCE_MISMATCH.value)
                elif expected_seq:
                    verified_checks.append("PDB_SEQUENCE_MATCH")

                # pLDDT range verification: Canonical [0.0, 100.0]
                has_out_of_bounds = any(
                    b < 0.0 or b > 100.0 or b != b for b in b_factors
                )
                if has_out_of_bounds:
                    failed_checks.append("PLDDT_OUT_OF_BOUNDS")
                    exclusion_codes.append(ProvenanceExclusionCode.PLDDT_OUT_OF_BOUNDS.value)
                else:
                    verified_checks.append("PLDDT_CANONICAL_DOMAIN_VALID")

                # Mean pLDDT recomputation comparison (inclusive: difference <= plddt_tolerance)
                # Accommodates legacy/external 2-decimal rounded DB means (|x - round(x, 2)| <= 0.005)
                # as well as newly persisted full-precision float64 means.
                recomputed_mean = sum(b_factors) / len(b_factors)
                db_mean = selected_pred.mean_plddt

                if db_mean is not None:
                    if not _within_plddt_tolerance(recomputed_mean, float(db_mean), plddt_tolerance):
                        failed_checks.append("PLDDT_RECOMPUTATION_MISMATCH")
                        exclusion_codes.append(ProvenanceExclusionCode.PLDDT_RECOMPUTATION_MISMATCH.value)
                    else:
                        verified_checks.append("RECOMPUTED_MEAN_PLDDT_MATCH")

        # ---------------------------------------------------------------------
        # 5. Evidence Classification (Four Strict Levels)
        # ---------------------------------------------------------------------
        pred_meta = self._parse_json_dict(selected_pred.execution_metadata)
        prov_declared = selected_pred.confidence_provenance

        # Default classification: UNVERIFIED
        evidence_level = StructuralEvidenceLevel.UNVERIFIED
        is_verified = False
        batch_archive_path: Optional[str] = None
        batch_archive_sha256: Optional[str] = None
        is_execution_authenticated: bool = False
        execution_authenticity_notes: Optional[str] = None
        summary = ""

        # Precondition for ANY verified level: Core artifact & evaluation checks must pass
        core_artifact_passed = (
            "CANDIDATE_MEMBERSHIP_RESOLVED" in verified_checks
            and "STRUCTURE_PREDICTION_RESOLVED" in verified_checks
            and "STRUCTURAL_EVALUATION_RESOLVED" in verified_checks
            and "GEOMETRY_VALID" in verified_checks
            and "EVALUATION_ARTIFACT_HASH_MATCH" in verified_checks
            and "CANDIDATE_PDB_HASH_MATCH" in verified_checks
            and "PDB_SEQUENCE_MATCH" in verified_checks
            and "PLDDT_CANONICAL_DOMAIN_VALID" in verified_checks
            and "RECOMPUTED_MEAN_PLDDT_MATCH" in verified_checks
            and "MOCK_EVIDENCE_REJECTED" not in failed_checks
        )

        if not core_artifact_passed:
            evidence_level = StructuralEvidenceLevel.UNVERIFIED
            is_verified = False
            is_execution_authenticated = False
            execution_authenticity_notes = "Artifact verification failed: core coordinate, sequence, or structural checks failed."
            summary = (
                f"Candidate '{canonical_cid}' structural evidence is unverified: "
                f"failed checks [{', '.join(failed_checks)}]."
            )
        else:
            # 5A. Check Level 1: adapter_verified
            # Requires: local runner execution, runtime telemetry (pid, device), valid checkpoint, NOT user_declared
            has_adapter_provenance = prov_declared in ("adapter_output", "direct_runner")
            telemetry = pred_meta.get("runtime_telemetry") or {}
            has_telemetry = bool(telemetry.get("pid") or telemetry.get("process_id")) and bool(telemetry.get("device"))
            has_valid_model = bool(selected_pred.checkpoint_version) and bool(selected_pred.predictor_name) and not is_pred_mock

            if has_adapter_provenance:
                if not has_telemetry:
                    failed_checks.append("MISSING_RUNTIME_TELEMETRY")
                    exclusion_codes.append(ProvenanceExclusionCode.MISSING_RUNTIME_TELEMETRY.value)
                if not has_valid_model or selected_pred.checkpoint_version not in ("esmfold_v1", "esm2_t36_3B_UR50D"):
                    failed_checks.append("INVALID_MODEL_IDENTITY")
                    exclusion_codes.append(ProvenanceExclusionCode.INVALID_MODEL_IDENTITY.value)

                if has_telemetry and has_valid_model and selected_pred.checkpoint_version in ("esmfold_v1", "esm2_t36_3B_UR50D"):
                    evidence_level = StructuralEvidenceLevel.ADAPTER_VERIFIED
                    is_verified = True
                    is_execution_authenticated = False
                    execution_authenticity_notes = (
                        "Process telemetry reflects caller-supplied metadata and is NOT independently authenticated via OS kernel or cryptographic signature."
                    )
                    verified_checks.append("ADAPTER_METADATA_CONFORMANCE_VERIFIED")
                    verified_checks.append("RUNTIME_TELEMETRY_VERIFIED")
                    summary = (
                        f"Candidate '{canonical_cid}' verified under Level 1 (adapter_verified): "
                        f"declared local adapter execution metadata conforms to schema (pid={telemetry.get('pid') or telemetry.get('process_id')}, "
                        f"device={telemetry.get('device')}), model identity, and bitwise SHA-256 match. "
                        "Scientific boundary: Process telemetry reflects caller-supplied metadata and is NOT independently authenticated via OS kernel or cryptographic signature."
                    )

            # 5B. Check Level 3: attested_execution
            # Requires: verifiable cryptographic attestation
            if not is_verified and "attestation" in pred_meta:
                att_data = pred_meta["attestation"]
                try:
                    att_obj = AttestationEvidence(**att_data) if isinstance(att_data, dict) else None
                except Exception:
                    att_obj = None

                is_attested, att_err = self.verify_attestation(att_obj)
                if is_attested:
                    evidence_level = StructuralEvidenceLevel.ATTESTED_EXECUTION
                    is_verified = True
                    is_execution_authenticated = True
                    execution_authenticity_notes = f"External execution cryptographically attested by {att_obj.issuer}."
                    verified_checks.append("CRYPTOGRAPHIC_ATTESTATION_VERIFIED")
                    summary = (
                        f"Candidate '{canonical_cid}' verified under Level 3 (attested_execution): "
                        f"external execution cryptographically attested by {att_obj.issuer}."
                    )
                else:
                    warnings.append(f"External attestation could not be cryptographically validated: {att_err}")

            # 5C. Check Level 2: batch_integrity_verified
            # For externally generated batches: verify against canonical batch export archive & manifest
            if not is_verified:
                batch_id = pred_meta.get("batch_id")
                # Canonical archive path strictly bound to requested generation_id
                gen_exports_dir = os.path.join(self.exports_dir, clean_gen)
                canonical_zip_path = None
                canonical_archive_name = f"batch-export-{clean_gen}_colab_results.zip"

                # Check if a persistent reference anchor exists for this generation in the database
                try:
                    anchor_lookup_stmt = select(StructuralBatchArchiveModel).where(
                        StructuralBatchArchiveModel.generation_id == clean_gen,
                        StructuralBatchArchiveModel.verification_status == "verified",
                    ).order_by(StructuralBatchArchiveModel.created_at.desc())
                    persisted_anchor = session.scalars(anchor_lookup_stmt).first()
                    if persisted_anchor and os.path.exists(persisted_anchor.canonical_archive_path):
                        canonical_zip_path = persisted_anchor.canonical_archive_path
                        canonical_archive_name = os.path.basename(canonical_zip_path)
                except Exception:
                    persisted_anchor = None

                if not canonical_zip_path and os.path.exists(gen_exports_dir):
                    candidate_names = [
                        f"batch-export-{clean_gen}_colab_results.zip",
                        f"batch-export-{clean_gen}_colab_results_v2.zip",
                    ]
                    for cname in candidate_names:
                        cpath = os.path.join(gen_exports_dir, cname)
                        if os.path.exists(cpath):
                            canonical_zip_path = cpath
                            canonical_archive_name = cname
                            break

                archive_bytes = None
                if not os.path.exists(gen_exports_dir):
                    failed_checks.append("MISSING_BATCH_ARCHIVE")
                    exclusion_codes.append(ProvenanceExclusionCode.MISSING_BATCH_ARCHIVE.value)
                elif not canonical_zip_path or not os.path.exists(canonical_zip_path):
                    # Inspect directory to distinguish missing canonical archive from ambiguous/misnamed files
                    other_zips = [f for f in os.listdir(gen_exports_dir) if f.endswith(".zip")]
                    if len(other_zips) > 0:
                        failed_checks.append("AMBIGUOUS_BATCH_ARCHIVE")
                        exclusion_codes.append(ProvenanceExclusionCode.AMBIGUOUS_BATCH_ARCHIVE.value)
                        warnings.append(
                            f"Generation '{clean_gen}' exports directory contains zip files ({other_zips}), "
                            f"but missing canonical archive ('batch-export-{clean_gen}_colab_results.zip' or '_v2.zip')."
                        )
                    else:
                        failed_checks.append("MISSING_BATCH_ARCHIVE")
                        exclusion_codes.append(ProvenanceExclusionCode.MISSING_BATCH_ARCHIVE.value)
                else:
                    # Canonical archive resolved: read raw bytes and compute outer container SHA-256
                    batch_archive_path = canonical_zip_path
                    try:
                        with open(canonical_zip_path, "rb") as af:
                            archive_bytes = af.read()
                        batch_archive_sha256 = hashlib.sha256(archive_bytes).hexdigest()
                    except Exception as e:
                        failed_checks.append("CORRUPT_BATCH_ARCHIVE")
                        exclusion_codes.append(ProvenanceExclusionCode.CORRUPT_BATCH_ARCHIVE.value)
                        warnings.append(f"Failed to read batch archive '{canonical_zip_path}': {e}")
                        archive_bytes = None

                    # Check if a persistent reference anchor exists for this archive (if table exists)
                    if archive_bytes is not None:
                        try:
                            anchor_stmt = select(StructuralBatchArchiveModel).where(
                                StructuralBatchArchiveModel.generation_id == clean_gen,
                                StructuralBatchArchiveModel.canonical_archive_path == canonical_zip_path,
                            )
                            existing_anchor = session.scalars(anchor_stmt).first()
                            if existing_anchor is not None:
                                if existing_anchor.archive_sha256.lower() != batch_archive_sha256.lower():
                                    failed_checks.append("ARCHIVE_DIGEST_MISMATCH")
                                    exclusion_codes.append(ProvenanceExclusionCode.ARCHIVE_DIGEST_MISMATCH.value)
                                    warnings.append(
                                        f"Archive digest mismatch: computed '{batch_archive_sha256}' differs from "
                                        f"persisted reference anchor '{existing_anchor.archive_sha256}'. Archive replacement detected."
                                    )
                                    archive_bytes = None
                                else:
                                    verified_checks.append("BATCH_ARCHIVE_ANCHOR_DIGEST_MATCH")
                        except Exception:
                            # Table may not exist yet in unmigrated or legacy databases
                            pass

                if archive_bytes is not None:
                    try:
                        import io
                        # Use exact in-memory bytes for all subsequent ZIP member parsing
                        with zipfile.ZipFile(io.BytesIO(archive_bytes), "r") as z:
                            corrupt_file = z.testzip()
                            if corrupt_file is not None:
                                failed_checks.append("CORRUPT_BATCH_ARCHIVE")
                                exclusion_codes.append(ProvenanceExclusionCode.CORRUPT_BATCH_ARCHIVE.value)
                            elif "manifest.json" not in z.namelist():
                                failed_checks.append("MISSING_BATCH_MANIFEST")
                                exclusion_codes.append(ProvenanceExclusionCode.MISSING_BATCH_MANIFEST.value)
                            else:
                                with z.open("manifest.json") as mf:
                                    batch_manifest = json.load(mf)

                                # Match candidate in manifest
                                manifest_cands = batch_manifest.get("candidates", [])
                                m_match = None
                                short_cid = canonical_cid[:17]

                                for mc in manifest_cands:
                                    if mc.get("candidate_id") in (canonical_cid, short_cid) or mc.get("sequence_sha256") == expected_seq_sha:
                                        m_match = mc
                                        break

                                if m_match is None:
                                    failed_checks.append("BATCH_MANIFEST_MISMATCH")
                                    exclusion_codes.append(ProvenanceExclusionCode.BATCH_MANIFEST_MISMATCH.value)
                                else:
                                    # Verify sequence and per-residue pLDDT in manifest
                                    m_seq = m_match.get("sequence")
                                    m_sha = m_match.get("sequence_sha256")
                                    conf = m_match.get("confidence", {})
                                    m_plddts = conf.get("plddt_values", [])

                                    seq_ok = (m_sha == expected_seq_sha and (m_seq == expected_seq if expected_seq else True))
                                    plddt_cnt_ok = isinstance(m_plddts, list) and len(m_plddts) == (len(expected_seq) if expected_seq else len(b_factors))
                                    plddt_bnds_ok = (
                                        all(
                                            isinstance(v, (int, float))
                                            and not isinstance(v, bool)
                                            and math.isfinite(float(v))
                                            and 0.0 <= float(v) <= 100.0
                                            for v in m_plddts
                                        )
                                        if (plddt_cnt_ok and m_plddts)
                                        else False
                                    )
                                    m_mean = sum(float(v) for v in m_plddts) / len(m_plddts) if plddt_bnds_ok else float("nan")
                                    # Inclusive mean check consistent with PDB recomputation check
                                    mean_ok = (
                                        _within_plddt_tolerance(m_mean, float(selected_pred.mean_plddt), plddt_tolerance)
                                        if selected_pred.mean_plddt is not None and plddt_bnds_ok
                                        else False
                                    )

                                    # Verify candidate PDB in zip
                                    struct_filename = m_match.get("structure_file", f"{short_cid}.pdb")
                                    zip_hash_ok = False
                                    if struct_filename in z.namelist():
                                        zip_pdb_bytes = z.read(struct_filename)
                                        zip_hash = hashlib.sha256(zip_pdb_bytes).hexdigest()
                                        zip_hash_ok = (zip_hash == selected_pred.structure_file_sha256)

                                    # Guarded residue-level pLDDT correspondence check:
                                    # Only perform positional zip comparison when the candidate PDB has explicitly
                                    # established single-chain, blank-altLoc, blank-iCode, sequential 1..N C-alpha
                                    # correspondence with no missing residues.
                                    residue_plddt_ok = True
                                    residue_plddt_verified = False
                                    if seq_ok and plddt_cnt_ok and plddt_bnds_ok and zip_hash_ok and len(b_factors) == len(m_plddts):
                                        if has_unambiguous_sequential_ca_pdb(pdb_str, len(m_plddts)):
                                            residue_plddt_ok = all(
                                                _within_plddt_tolerance(float(mv), float(bv), plddt_tolerance)
                                                for mv, bv in zip(m_plddts, b_factors)
                                            )
                                            residue_plddt_verified = residue_plddt_ok
                                        else:
                                            warnings.append(
                                                "Manifest residue-level pLDDT comparison skipped: PDB does not satisfy "
                                                "unambiguous single-chain sequential 1..N C-alpha correspondence."
                                            )

                                    if seq_ok and plddt_cnt_ok and plddt_bnds_ok and mean_ok and zip_hash_ok and residue_plddt_ok:
                                        verified_checks.append("BATCH_ARCHIVE_CONTAINER_HASH_VERIFIED")
                                        verified_checks.append("BATCH_MANIFEST_VERIFIED")
                                        verified_checks.append("BATCH_ARCHIVE_PDB_HASH_MATCH")
                                        if residue_plddt_verified:
                                            verified_checks.append("BATCH_MANIFEST_RESIDUE_PLDDT_MATCH")
                                        evidence_level = StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED
                                        is_verified = True
                                        is_execution_authenticated = False
                                        execution_authenticity_notes = (
                                            "Outer batch archive and member artifact integrity verified. "
                                            "Execution authenticity is NOT independently authenticated (unattested external inference)."
                                        )
                                        summary = (
                                            f"Candidate '{canonical_cid}' verified under Level 2 (batch_integrity_verified): "
                                            f"externally imported batch '{batch_id}' verified against container archive "
                                            f"'{canonical_zip_path}' (SHA-256: {batch_archive_sha256}), archive manifest, "
                                            f"and coordinate SHA-256 byte identity. "
                                            "Scientific boundary: Cryptographic file integrity identifies the exact container and member bytes observed "
                                            "during verification (container SHA-256 verified); it does not independently prevent filesystem replacement, "
                                            "nor does it prove that the claimed inference model executed."
                                        )
                                    else:
                                        failed_checks.append("BATCH_MANIFEST_MISMATCH")
                                        exclusion_codes.append(ProvenanceExclusionCode.BATCH_MANIFEST_MISMATCH.value)
                    except zipfile.BadZipFile:
                        failed_checks.append("CORRUPT_BATCH_ARCHIVE")
                        exclusion_codes.append(ProvenanceExclusionCode.CORRUPT_BATCH_ARCHIVE.value)
                    except Exception as ze:
                        warnings.append(f"Failed to inspect batch archive '{canonical_zip_path}': {ze}")
                        failed_checks.append("CORRUPT_BATCH_ARCHIVE")
                        exclusion_codes.append(ProvenanceExclusionCode.CORRUPT_BATCH_ARCHIVE.value)

            # If still not verified, assign unverified
            if not is_verified:
                evidence_level = StructuralEvidenceLevel.UNVERIFIED
                is_verified = False
                is_execution_authenticated = False
                execution_authenticity_notes = "Structural evidence is unverified; execution authenticity is not established."
                failed_checks.append("UNVERIFIED_EVIDENCE")
                exclusion_codes.append(ProvenanceExclusionCode.UNVERIFIED_EVIDENCE.value)
                summary = (
                    f"Candidate '{canonical_cid}' structural evidence is unverified: "
                    f"failed verification checks [{', '.join(failed_checks)}]."
                )

        # Profiles B and C eligibility is strictly contingent upon verified evidence
        is_profile_eligible = is_verified and evidence_level in (
            StructuralEvidenceLevel.ADAPTER_VERIFIED,
            StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED,
            StructuralEvidenceLevel.ATTESTED_EXECUTION,
        )

        return StructuralProvenanceVerificationResult(
            evidence_level=evidence_level,
            is_verified=is_verified,
            is_eligible_for_profile_b=is_profile_eligible,
            is_eligible_for_profile_c=is_profile_eligible,
            verification_timestamp=now_utc,
            candidate_id=clean_cid,
            canonical_candidate_id=canonical_cid,
            generation_id=clean_gen,
            prediction_id=selected_pred.prediction_id if selected_pred else None,
            structural_evaluation_id=selected_eval.evaluation_id if selected_eval else None,
            target_structure_id=target_structure_id or (selected_eval.target_structure_id if selected_eval else None),
            target_chain=target_chain_id or (selected_eval.target_chain_id if selected_eval else None),
            candidate_artifact_sha256=candidate_artifact_sha256,
            target_artifact_sha256=target_artifact_sha256,
            batch_archive_path=batch_archive_path,
            batch_archive_sha256=batch_archive_sha256,
            is_execution_authenticated=is_execution_authenticated,
            execution_authenticity_notes=execution_authenticity_notes,
            verified_checks=verified_checks,
            failed_checks=failed_checks,
            warnings=warnings,
            machine_readable_exclusion_codes=exclusion_codes,
            evidence_summary=summary,
            reconciliation_id=reconciliation_outcome.reconciliation_id if reconciliation_outcome else None,
            reconciled_from_evaluation_ids=list(reconciliation_outcome.reconciled_evaluation_ids) if reconciliation_outcome else None,
            reconciliation_classification=reconciliation_outcome.classification if reconciliation_outcome else None,
        )

    def verify_generation(
        self,
        session: Session,
        generation_id: str,
        target_structure_id: Optional[str] = None,
        target_chain_id: Optional[str] = None,
    ) -> Dict[str, StructuralProvenanceVerificationResult]:
        """
        Batch-verifies structural provenance for all candidates in a generation.

        Returns:
            Dict mapping candidate_id to StructuralProvenanceVerificationResult.
        """
        clean_gen = (generation_id or "").strip()
        cand_stmt = (
            select(GenerationCandidateModel.candidate_id)
            .where(GenerationCandidateModel.generation_id == clean_gen)
            .distinct()
        )
        cids = list(session.scalars(cand_stmt).all())

        results: Dict[str, StructuralProvenanceVerificationResult] = {}
        for cid in cids:
            res = self.verify_candidate(
                session=session,
                generation_id=clean_gen,
                candidate_id=cid,
                target_structure_id=target_structure_id,
                target_chain_id=target_chain_id,
            )
            results[cid] = res

        return results

    def persist_archive_record(
        self,
        session: Session,
        generation_id: str,
        canonical_archive_path: str,
        archive_sha256: str,
        archive_size_bytes: Optional[int] = None,
        manifest_sha256: Optional[str] = None,
        candidate_count: int = 0,
        verifier_version: str = "1.0.0",
        schema_version: str = "1.0.0",
    ) -> StructuralBatchArchiveModel:
        """
        Durable reference anchoring of an outer batch archive container in the database.
        
        If an archive record already exists for the generation and canonical path:
        - If computed SHA-256 matches the stored reference, returns the existing record.
        - If computed SHA-256 differs, strictly rejects with ArchiveDigestMismatchError (no silent overwriting).
        """
        clean_gen = (generation_id or "").strip()
        clean_path = (canonical_archive_path or "").strip()
        clean_sha = (archive_sha256 or "").strip()

        if len(clean_sha) != 64 or any(c not in "0123456789abcdef" for c in clean_sha):
            raise ValueError(f"Invalid archive_sha256 format: must be 64 lowercase hexadecimal characters, got '{archive_sha256}'")

        if manifest_sha256 is not None:
            clean_msha = manifest_sha256.strip()
            if len(clean_msha) != 64 or any(c not in "0123456789abcdef" for c in clean_msha):
                raise ValueError(f"Invalid manifest_sha256 format: must be 64 lowercase hexadecimal characters, got '{manifest_sha256}'")
        else:
            clean_msha = None

        anchor_stmt = select(StructuralBatchArchiveModel).where(
            StructuralBatchArchiveModel.generation_id == clean_gen,
            StructuralBatchArchiveModel.canonical_archive_path == clean_path,
        )
        existing = session.scalars(anchor_stmt).first()

        if existing is not None:
            if existing.archive_sha256.lower() != clean_sha:
                raise ArchiveDigestMismatchError(
                    f"ARCHIVE_DIGEST_MISMATCH: Computed archive digest '{clean_sha}' does not match "
                    f"previously anchored reference digest '{existing.archive_sha256}' for '{clean_path}'. "
                    f"Archive replacement or tampering detected. Silent overwriting is prevented."
                )
            return existing

        now_utc = datetime.now(timezone.utc)
        archive_model = StructuralBatchArchiveModel(
            archive_id=f"sba_{uuid.uuid4().hex[:16]}",
            generation_id=clean_gen,
            canonical_archive_path=clean_path,
            archive_sha256=clean_sha,
            archive_size_bytes=archive_size_bytes,
            verifier_version=verifier_version,
            schema_version=schema_version,
            verification_status="verified",
            manifest_sha256=clean_msha,
            candidate_count=candidate_count,
            verified_at=now_utc,
            created_at=now_utc,
        )
        session.add(archive_model)
        session.flush()
        return archive_model

    def persist_candidate_verification(
        self,
        session: Session,
        archive_model: StructuralBatchArchiveModel,
        result: StructuralProvenanceVerificationResult,
    ) -> StructuralCandidateVerificationModel:
        """
        Durable persistence of candidate-level structural provenance verification evidence.
        
        Enforces candidate, generation, prediction, evaluation, and target consistency.
        Only completed results are persisted.
        """
        if not result.canonical_candidate_id:
            raise ValueError("Cannot persist candidate verification: canonical_candidate_id is missing")
        if not result.prediction_id:
            raise ValueError(f"Cannot persist candidate verification for '{result.candidate_id}': prediction_id is missing")
        if not result.structural_evaluation_id:
            raise ValueError(f"Cannot persist candidate verification for '{result.candidate_id}': structural_evaluation_id is missing")
        if not result.candidate_artifact_sha256:
            raise ValueError(f"Cannot persist candidate verification for '{result.candidate_id}': candidate_artifact_sha256 is missing")

        clean_seq_sha = (result.canonical_candidate_id[5:] if result.canonical_candidate_id.startswith("cand_") else result.canonical_candidate_id).lower()
        if len(clean_seq_sha) != 64 or any(c not in "0123456789abcdef" for c in clean_seq_sha):
            raise ValueError(f"Invalid sequence SHA256 derived from '{result.canonical_candidate_id}'")

        clean_pdb_sha = result.candidate_artifact_sha256.lower()
        if len(clean_pdb_sha) != 64 or any(c not in "0123456789abcdef" for c in clean_pdb_sha):
            raise ValueError(f"Invalid candidate_pdb_sha256 format: '{result.candidate_artifact_sha256}'")

        # Consistency checks against database records
        pred = session.get(StructurePredictionModel, result.prediction_id)
        if pred is None:
            raise ValueError(f"Referenced StructurePredictionModel '{result.prediction_id}' not found")
        if pred.candidate_id != result.canonical_candidate_id and pred.candidate_id != result.candidate_id:
            raise ValueError(f"Prediction candidate mismatch: prediction '{result.prediction_id}' belongs to '{pred.candidate_id}', not '{result.candidate_id}'")

        seval = session.get(StructuralEvaluationModel, result.structural_evaluation_id)
        if seval is None:
            raise ValueError(f"Referenced StructuralEvaluationModel '{result.structural_evaluation_id}' not found")
        if seval.candidate_id != result.canonical_candidate_id and seval.candidate_id != result.candidate_id:
            raise ValueError(f"Evaluation candidate mismatch: evaluation '{result.structural_evaluation_id}' belongs to '{seval.candidate_id}', not '{result.candidate_id}'")
        if seval.prediction_id != result.prediction_id:
            raise ValueError(f"Evaluation prediction linkage mismatch: evaluation links to '{seval.prediction_id}', not '{result.prediction_id}'")

        # Check existing verification
        existing_stmt = select(StructuralCandidateVerificationModel).where(
            StructuralCandidateVerificationModel.archive_id == archive_model.archive_id,
            StructuralCandidateVerificationModel.candidate_id == result.canonical_candidate_id,
        )
        existing_cv = session.scalars(existing_stmt).first()
        if existing_cv is not None:
            return existing_cv

        now_utc = datetime.now(timezone.utc)
        cv_model = StructuralCandidateVerificationModel(
            verification_id=f"scv_{uuid.uuid4().hex[:16]}",
            archive_id=archive_model.archive_id,
            generation_id=result.generation_id,
            candidate_id=result.canonical_candidate_id,
            sequence_sha256=clean_seq_sha,
            prediction_id=result.prediction_id,
            structural_evaluation_id=result.structural_evaluation_id,
            target_structure_id=result.target_structure_id or seval.target_structure_id,
            target_chain_id=result.target_chain or seval.target_chain_id,
            candidate_pdb_sha256=clean_pdb_sha,
            manifest_member_sha256=clean_pdb_sha,
            evidence_level=result.evidence_level.value,
            is_verified=result.is_verified,
            is_execution_authenticated=result.is_execution_authenticated,
            execution_authenticity_notes=result.execution_authenticity_notes,
            verification_status="verified" if result.is_verified else "failed",
            verified_checks=result.verified_checks,
            failed_checks=result.failed_checks,
            machine_readable_exclusion_codes=result.machine_readable_exclusion_codes,
            verified_at=now_utc,
            created_at=now_utc,
        )
        session.add(cv_model)
        session.flush()
        return cv_model

    def verify_and_persist_generation(
        self,
        session: Session,
        generation_id: str,
        target_structure_id: Optional[str] = None,
        target_chain_id: Optional[str] = None,
    ) -> Tuple[StructuralBatchArchiveModel, List[StructuralCandidateVerificationModel]]:
        """
        Executes structural provenance verification for an entire generation and atomically
        persists the outer archive anchor and candidate verification records within a transaction.
        
        If an archive digest mismatch is detected against an existing reference anchor, or if any
        candidate verification fails validation, the entire transaction is rolled back.
        """
        clean_gen = (generation_id or "").strip()
        results = self.verify_generation(
            session=session,
            generation_id=clean_gen,
            target_structure_id=target_structure_id,
            target_chain_id=target_chain_id,
        )

        if not results:
            raise ValueError(f"No candidates found to verify in generation '{clean_gen}'")

        # Resolve outer archive from verified results
        first_res = next(iter(results.values()))
        archive_path = first_res.batch_archive_path
        archive_sha = first_res.batch_archive_sha256

        if not archive_path or not archive_sha:
            raise ValueError(f"Cannot persist provenance: generation '{clean_gen}' has no resolved outer batch archive")

        archive_size = os.path.getsize(archive_path) if os.path.exists(archive_path) else None

        # Check if any candidate encountered archive digest mismatch
        for cid, res in results.items():
            if ProvenanceExclusionCode.ARCHIVE_DIGEST_MISMATCH.value in res.machine_readable_exclusion_codes:
                raise ArchiveDigestMismatchError(
                    f"ARCHIVE_DIGEST_MISMATCH: Candidate '{cid}' detected archive digest mismatch against database anchor."
                )

        # Atomic transaction boundary
        with session.begin_nested():
            archive_model = self.persist_archive_record(
                session=session,
                generation_id=clean_gen,
                canonical_archive_path=archive_path,
                archive_sha256=archive_sha,
                archive_size_bytes=archive_size,
                candidate_count=len(results),
            )

            cv_records: List[StructuralCandidateVerificationModel] = []
            for cid, res in results.items():
                if res.is_verified:
                    cv = self.persist_candidate_verification(
                        session=session,
                        archive_model=archive_model,
                        result=res,
                    )
                    cv_records.append(cv)

        return archive_model, cv_records

    def reanchor_archive(
        self,
        session: Session,
        generation_id: str,
        canonical_archive_path: str,
        new_archive_sha256: str,
        reason: str,
        operator_id: str,
        expected_current_sha256: str,
        audit_metadata: Optional[Dict[str, Any]] = None,
    ) -> StructuralBatchArchiveModel:
        """
        Deliberate administrative re-anchoring of an outer batch archive using
        Optimistic Concurrency Control (OCC).
        
        Requires explicit caller specification of `expected_current_sha256` matching
        the current active archive anchor digest. Validates digest match in Python and
        executes an atomic conditional UPDATE:
            UPDATE structural_batch_archives
            SET archive_sha256 = :new_digest, verified_at = :now
            WHERE archive_id = :id AND archive_sha256 = :expected_digest
        
        If rowcount != 1, raises ConcurrentReanchorConflictError and rolls back the
        inserted audit history record within an isolated savepoint.
        
        Persists an immutable historical audit record to `structural_batch_archive_history`
        before updating the active reference anchor. Both operations occur atomically
        within a nested transaction. Protected by database triggers against updates/deletions.
        Requires explicit reason, operator identity, and expected_current_sha256.
        Never performed automatically.
        Synchronizes ORM identity map via session.refresh() to prevent stale overwrites.
        """
        clean_gen = (generation_id or "").strip()
        clean_path = (canonical_archive_path or "").strip()
        clean_sha = (new_archive_sha256 or "").strip()
        clean_reason = (reason or "").strip()
        clean_op = (operator_id or "").strip()
        clean_expected = (expected_current_sha256 or "").strip()

        if not clean_reason:
            raise ValueError("Re-anchoring requires an explicit, non-empty audit reason")
        if not clean_op:
            raise ValueError("Re-anchoring requires an explicit operator identifier")
        if not clean_expected:
            raise ValueError("Re-anchoring requires an explicit expected_current_sha256")
        if len(clean_expected) != 64 or any(c not in "0123456789abcdef" for c in clean_expected):
            raise ValueError(f"Invalid expected_current_sha256 format: must be 64 lowercase hexadecimal characters, got '{expected_current_sha256}'")
        if len(clean_sha) != 64 or any(c not in "0123456789abcdef" for c in clean_sha):
            raise ValueError(f"Invalid new_archive_sha256 format: must be 64 lowercase hexadecimal characters, got '{new_archive_sha256}'")
        if clean_sha == clean_expected:
            raise ValueError("New archive digest must differ from current digest")

        # ---------------------------------------------------------------------
        # Clean-session precondition: prevent pre-savepoint autoflush of unrelated work
        # ---------------------------------------------------------------------
        if session is None:
            raise ValueError("Re-anchoring requires an active database session")
        if session.new or session.dirty or session.deleted:
            dirty_counts = []
            if session.new:
                dirty_counts.append(f"{len(session.new)} new")
            if session.dirty:
                dirty_counts.append(f"{len(session.dirty)} dirty")
            if session.deleted:
                dirty_counts.append(f"{len(session.deleted)} deleted")
            counts_desc = ", ".join(dirty_counts)
            raise ReanchorSessionNotCleanError(
                f"REANCHOR_SESSION_NOT_CLEAN: Cannot re-anchor archive '{clean_path}': "
                f"SQLAlchemy session contains pending uncommitted changes ({counts_desc}). "
                "Archive re-anchoring requires an isolated, clean session to prevent pre-savepoint autoflush "
                "of unrelated work into the database. Please use a dedicated session or explicitly commit/rollback "
                "unrelated pending work before re-anchoring."
            )

        anchor_stmt = select(StructuralBatchArchiveModel).where(
            StructuralBatchArchiveModel.generation_id == clean_gen,
            StructuralBatchArchiveModel.canonical_archive_path == clean_path,
        )
        existing = session.scalars(anchor_stmt).first()
        if existing is None:
            raise ValueError(f"No existing archive anchor found to reanchor for generation '{clean_gen}' and path '{clean_path}'")

        if existing.archive_sha256 != clean_expected:
            raise ConcurrentReanchorConflictError(
                f"CONCURRENT_REANCHOR_CONFLICT: Expected current archive digest '{clean_expected}' does not match "
                f"current database digest '{existing.archive_sha256}' for archive '{existing.archive_id}'."
            )

        if clean_sha == existing.archive_sha256:
            raise ValueError("New archive digest must differ from current digest")

        now_utc = datetime.now(timezone.utc)

        # Atomically record audit history and conditionally update reference anchor under OCC
        with session.begin_nested():
            history_record = StructuralBatchArchiveHistoryModel(
                history_id=f"sbah_{uuid.uuid4().hex[:16]}",
                archive_id=existing.archive_id,
                generation_id=existing.generation_id,
                previous_archive_sha256=clean_expected,
                new_archive_sha256=clean_sha,
                operator_id=clean_op,
                audit_reason=clean_reason,
                audit_metadata=audit_metadata,
                reanchored_at=now_utc,
            )
            session.add(history_record)
            session.flush()

            update_stmt = (
                update(StructuralBatchArchiveModel)
                .where(
                    StructuralBatchArchiveModel.archive_id == existing.archive_id,
                    StructuralBatchArchiveModel.archive_sha256 == clean_expected,
                )
                .values(
                    archive_sha256=clean_sha,
                    verified_at=now_utc,
                )
            )
            result = session.execute(update_stmt)
            if result.rowcount != 1:
                raise ConcurrentReanchorConflictError(
                    f"CONCURRENT_REANCHOR_CONFLICT: Atomic conditional update affected {result.rowcount} rows (expected 1). "
                    f"Archive '{existing.archive_id}' current digest in database no longer matches expected '{clean_expected}'."
                )

            session.refresh(existing)

        return existing


# Global singleton instance
structural_provenance_verifier = StructuralProvenanceVerifier()
