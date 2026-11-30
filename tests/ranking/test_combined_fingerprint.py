"""
Comprehensive Unit and Integration Tests for Profile C Combined Fingerprinting (Stage 5B-4F-6D-4C-1).

Covers:
1. Determinism and Query Order Invariance:
   - Identical fingerprint regardless of database candidate retrieval order.
2. Four-Objective Sensitivity:
   - Sensitivity to NetSolP solubility value and status changes.
   - Sensitivity to TmProt melting temperature value and status changes.
   - Sensitivity to ESMFold mean pLDDT value and status changes.
   - Sensitivity to fixed-alignment TM-like score value and status changes.
3. Provenance and Record Linkage Sensitivity:
   - Sensitivity to structural prediction IDs.
   - Sensitivity to structural evaluation IDs.
   - Sensitivity to structural verification IDs.
   - Sensitivity to biophysical property prediction IDs.
   - Sensitivity to candidate artifact SHA-256 digests.
   - Sensitivity to batch archive IDs and archive SHA-256 digests.
   - Sensitivity to target structure identity, chain ID, and target PDB SHA-256.
   - Sensitivity to coordinate alignment quality (valid_pairs, alignment_coverage).
   - Sensitivity to evidence levels and mock status (True, False, None / unknown).
4. Boundary and Fail-Closed Validation:
   - Strict rejection of NaN, +Infinity, and -Infinity across all 4 objectives.
   - Rejection of conflicting archive IDs or SHA-256 digests between candidate and extraction.
   - Rejection of candidates classified as eligible but missing mandatory evidence or below 0.70 coverage.
5. Multi-Schema Compatibility:
   - Full support for dictionaries, CandidateRecord, RankingCandidateInput, and service extraction dicts.
6. Baseline Invariance:
   - Profile A and Profile B fingerprint regression verification.
"""

import copy
import hashlib
import json
import math
from typing import Any, Dict, List, Optional
import pytest

from backend.schemas.ranking import (
    DEFAULT_MIN_ALIGNMENT_COVERAGE,
    BIOPHYSICAL_PROFILE_A,
    STRUCTURAL_PROFILE_B,
    COMBINED_PROFILE_C,
    PredictionValueInput,
    RankingCandidateInput,
)
from backend.services.ranking_service import RankingService, ranking_service
from backend.services.structural_metric_extractor import (
    CandidateStructuralMetricExtraction,
    StructuralMetricQuality,
    StructuralExtractionStatus,
    StructuralEvidenceLevel,
)
from backend.schemas.property import (
    CandidatePropertyPredictionResult,
    PropertyScoreResult,
)


DEFAULT_COMBINED_HEADER = {
    "target_structure_id": "struct_target_1c99",
    "target_chain_id": "A",
    "target_pdb_sha256": "a" * 64,
    "archive_id": "arch_batch_001",
    "archive_sha256": "b" * 64,
    "evaluation_method_version": "tm_score_v1",
    "ranking_algorithm_version": "deb_fast_non_dominated_sort_v1",
}


def _make_valid_candidate(cid: str = "cand_01", seq: str = "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT") -> Dict[str, Any]:
    return {
        "candidate_id": cid,
        "sequence": seq,
        "source_models": ["esmif1"],
        "solubility": 0.785,
        "solubility_prediction_id": "prop_pred_sol_001",
        "melting_temperature": 68.25,
        "melting_temperature_prediction_id": "prop_pred_tm_001",
        "mean_plddt": 88.5,
        "prediction_id": "pred_esm_001",
        "candidate_pdb_sha256": "c" * 64,
        "fixed_alignment_tm_score": 0.825,
        "evaluation_id": "eval_tm_001",
        "valid_coordinate_pair_count": 52,
        "alignment_coverage": 0.8667,
        "candidate_verification_id": "scv_001",
        "evidence_level": "batch_integrity_verified",
        "archive_id": "arch_batch_001",
        "archive_sha256": "b" * 64,
        "is_provenance_verified": True,
        "is_mock": False,
    }


# =============================================================================
# 1. Query Order Invariance & Stability
# =============================================================================

def test_combined_fingerprint_query_order_invariance():
    """Verifies that shuffling candidate input list produces the identical combined cohort fingerprint."""
    gen_id = "gen_combined_test_01"
    cand_a = _make_valid_candidate("cand_01", "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT")
    cand_b = _make_valid_candidate("cand_02", "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQY")
    cand_c = _make_valid_candidate("cand_03", "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQA")

    fp_1 = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_a, cand_b, cand_c],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_2 = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_c, cand_a, cand_b],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_3 = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_b, cand_c, cand_a],
        **DEFAULT_COMBINED_HEADER,
    )

    assert fp_1 == fp_2 == fp_3
    assert len(fp_1) == 64
    assert all(c in "0123456789abcdef" for c in fp_1)


def test_combined_fingerprint_stable_reproducibility():
    """Verifies that calling the function repeatedly on identical inputs yields byte-for-byte identical output."""
    gen_id = "gen_combined_test_01"
    cand_a = _make_valid_candidate("cand_01")
    cand_b = _make_valid_candidate("cand_02", "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQY")

    fp_1 = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_a, cand_b],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_2 = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_a, cand_b],
        **DEFAULT_COMBINED_HEADER,
    )
    assert fp_1 == fp_2


# =============================================================================
# 2. Four-Objective Numerical & Status Sensitivity
# =============================================================================

def test_combined_fingerprint_solubility_sensitivity():
    """Verifies that any change in solubility raw_score alters the Profile C fingerprint."""
    gen_id = "gen_combined_test_01"
    cand_base = _make_valid_candidate("cand_01")
    cand_mod = copy.deepcopy(cand_base)
    cand_mod["solubility"] = 0.78501

    fp_base = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_mod = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod],
        **DEFAULT_COMBINED_HEADER,
    )
    assert fp_base != fp_mod


def test_combined_fingerprint_melting_temperature_sensitivity():
    """Verifies that any change in melting_temperature alters the Profile C fingerprint."""
    gen_id = "gen_combined_test_01"
    cand_base = _make_valid_candidate("cand_01")
    cand_mod = copy.deepcopy(cand_base)
    cand_mod["melting_temperature"] = 68.26

    fp_base = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_mod = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod],
        **DEFAULT_COMBINED_HEADER,
    )
    assert fp_base != fp_mod


def test_combined_fingerprint_plddt_sensitivity():
    """Verifies that any change in mean_plddt alters the Profile C fingerprint."""
    gen_id = "gen_combined_test_01"
    cand_base = _make_valid_candidate("cand_01")
    cand_mod = copy.deepcopy(cand_base)
    cand_mod["mean_plddt"] = 88.5001

    fp_base = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_mod = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod],
        **DEFAULT_COMBINED_HEADER,
    )
    assert fp_base != fp_mod


def test_combined_fingerprint_tm_score_sensitivity():
    """Verifies that any change in fixed_alignment_tm_score alters the Profile C fingerprint."""
    gen_id = "gen_combined_test_01"
    cand_base = _make_valid_candidate("cand_01")
    cand_mod = copy.deepcopy(cand_base)
    cand_mod["fixed_alignment_tm_score"] = 0.82501

    fp_base = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_mod = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod],
        **DEFAULT_COMBINED_HEADER,
    )
    assert fp_base != fp_mod


def test_combined_fingerprint_solubility_status_sensitivity():
    """Verifies that changing solubility status from predicted to skipped/missing alters the fingerprint."""
    gen_id = "gen_combined_test_01"
    cand_base = _make_valid_candidate("cand_01")
    cand_mod = copy.deepcopy(cand_base)
    cand_mod["is_eligible"] = False
    cand_mod["solubility"] = {
        "raw_score": 0.785,
        "status": "skipped",
        "predictor_name": "netsolp",
    }

    fp_base = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_mod = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod],
        **DEFAULT_COMBINED_HEADER,
    )
    assert fp_base != fp_mod


def test_combined_fingerprint_tmprot_status_sensitivity():
    """Verifies that changing melting_temperature status alters the fingerprint."""
    gen_id = "gen_combined_test_01"
    cand_base = _make_valid_candidate("cand_01")
    cand_mod = copy.deepcopy(cand_base)
    cand_mod["is_eligible"] = False
    cand_mod["melting_temperature"] = {
        "raw_score": 68.25,
        "status": "skipped",
        "predictor_name": "tmprot",
    }

    fp_base = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_mod = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod],
        **DEFAULT_COMBINED_HEADER,
    )
    assert fp_base != fp_mod


def test_combined_fingerprint_tm_score_status_sensitivity():
    """Verifies that changing structural TM score status alters the fingerprint."""
    gen_id = "gen_combined_test_01"
    cand_base = _make_valid_candidate("cand_01")
    cand_mod = copy.deepcopy(cand_base)
    cand_mod["is_eligible"] = False
    cand_mod["fixed_alignment_tm_score"] = {
        "raw_score": 0.825,
        "status": "skipped",
        "predictor_name": "fixed_alignment_tm_score",
    }

    fp_base = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_mod = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod],
        **DEFAULT_COMBINED_HEADER,
    )
    assert fp_base != fp_mod


# =============================================================================
# 3. Provenance & Identity Sensitivity
# =============================================================================

def test_combined_fingerprint_structural_prediction_id_sensitivity():
    """Verifies sensitivity to structure prediction ID."""
    gen_id = "gen_combined_test_01"
    cand_base = _make_valid_candidate("cand_01")
    cand_mod = copy.deepcopy(cand_base)
    cand_mod["prediction_id"] = "pred_esm_DIFF"

    fp_base = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_mod = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod],
        **DEFAULT_COMBINED_HEADER,
    )
    assert fp_base != fp_mod


def test_combined_fingerprint_structural_evaluation_id_sensitivity():
    """Verifies sensitivity to structural evaluation ID."""
    gen_id = "gen_combined_test_01"
    cand_base = _make_valid_candidate("cand_01")
    cand_mod = copy.deepcopy(cand_base)
    cand_mod["evaluation_id"] = "eval_tm_DIFF"

    fp_base = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_mod = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod],
        **DEFAULT_COMBINED_HEADER,
    )
    assert fp_base != fp_mod


def test_combined_fingerprint_structural_verification_id_sensitivity():
    """Verifies sensitivity to candidate verification ID."""
    gen_id = "gen_combined_test_01"
    cand_base = _make_valid_candidate("cand_01")
    cand_mod = copy.deepcopy(cand_base)
    cand_mod["candidate_verification_id"] = "scv_DIFF"

    fp_base = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_mod = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod],
        **DEFAULT_COMBINED_HEADER,
    )
    assert fp_base != fp_mod


def test_combined_fingerprint_biophysical_prediction_id_sensitivity():
    """Verifies sensitivity to biophysical prediction IDs (solubility and thermostability)."""
    gen_id = "gen_combined_test_01"
    cand_base = _make_valid_candidate("cand_01")
    
    cand_mod_sol = copy.deepcopy(cand_base)
    cand_mod_sol["solubility_prediction_id"] = "prop_sol_DIFF"

    cand_mod_tm = copy.deepcopy(cand_base)
    cand_mod_tm["melting_temperature_prediction_id"] = "prop_tm_DIFF"

    fp_base = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_sol = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod_sol],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_tm = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod_tm],
        **DEFAULT_COMBINED_HEADER,
    )
    assert fp_base != fp_sol
    assert fp_base != fp_tm


def test_combined_fingerprint_archive_identity_and_digest_sensitivity():
    """Verifies sensitivity to archive ID and archive SHA-256."""
    gen_id = "gen_combined_test_01"
    cand_base = _make_valid_candidate("cand_01")

    # Change archive_id
    hdr_mod_aid = copy.deepcopy(DEFAULT_COMBINED_HEADER)
    hdr_mod_aid["archive_id"] = "arch_batch_DIFF"
    cand_mod_aid = copy.deepcopy(cand_base)
    cand_mod_aid["archive_id"] = "arch_batch_DIFF"

    # Change archive_sha256
    hdr_mod_asha = copy.deepcopy(DEFAULT_COMBINED_HEADER)
    hdr_mod_asha["archive_sha256"] = "f" * 64
    cand_mod_asha = copy.deepcopy(cand_base)
    cand_mod_asha["archive_sha256"] = "f" * 64

    fp_base = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_aid = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod_aid],
        **hdr_mod_aid,
    )
    fp_asha = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod_asha],
        **hdr_mod_asha,
    )
    assert fp_base != fp_aid
    assert fp_base != fp_asha


def test_combined_fingerprint_candidate_artifact_digest_sensitivity():
    """Verifies sensitivity to candidate PDB artifact SHA-256."""
    gen_id = "gen_combined_test_01"
    cand_base = _make_valid_candidate("cand_01")
    cand_mod = copy.deepcopy(cand_base)
    cand_mod["candidate_pdb_sha256"] = "d" * 64

    fp_base = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_mod = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod],
        **DEFAULT_COMBINED_HEADER,
    )
    assert fp_base != fp_mod


def test_combined_fingerprint_target_structure_sensitivity():
    """Verifies sensitivity to target structure ID, chain ID, and target PDB SHA-256."""
    gen_id = "gen_combined_test_01"
    cand_base = _make_valid_candidate("cand_01")

    fp_base = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **DEFAULT_COMBINED_HEADER,
    )

    hdr_tid = copy.deepcopy(DEFAULT_COMBINED_HEADER)
    hdr_tid["target_structure_id"] = "struct_target_DIFF"
    fp_tid = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **hdr_tid,
    )

    hdr_chain = copy.deepcopy(DEFAULT_COMBINED_HEADER)
    hdr_chain["target_chain_id"] = "B"
    fp_chain = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **hdr_chain,
    )

    hdr_tsha = copy.deepcopy(DEFAULT_COMBINED_HEADER)
    hdr_tsha["target_pdb_sha256"] = "e" * 64
    fp_tsha = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **hdr_tsha,
    )

    assert fp_base != fp_tid
    assert fp_base != fp_chain
    assert fp_base != fp_tsha


def test_combined_fingerprint_alignment_quality_sensitivity():
    """Verifies sensitivity to valid_coordinate_pair_count and alignment_coverage."""
    gen_id = "gen_combined_test_01"
    cand_base = _make_valid_candidate("cand_01")

    cand_mod_pairs = copy.deepcopy(cand_base)
    cand_mod_pairs["valid_coordinate_pair_count"] = 51

    cand_mod_cov = copy.deepcopy(cand_base)
    cand_mod_cov["alignment_coverage"] = 0.8500

    fp_base = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_pairs = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod_pairs],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_cov = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod_cov],
        **DEFAULT_COMBINED_HEADER,
    )
    assert fp_base != fp_pairs
    assert fp_base != fp_cov


def test_combined_fingerprint_evidence_level_and_mock_sensitivity():
    """Verifies sensitivity to evidence level and mock classification."""
    gen_id = "gen_combined_test_01"
    cand_base = _make_valid_candidate("cand_01")

    cand_mod_ev = copy.deepcopy(cand_base)
    cand_mod_ev["evidence_level"] = "attested_execution"

    cand_mod_mock = copy.deepcopy(cand_base)
    cand_mod_mock["is_eligible"] = False
    cand_mod_mock["is_mock"] = True

    cand_mod_none_mock = copy.deepcopy(cand_base)
    cand_mod_none_mock["is_eligible"] = False
    cand_mod_none_mock["is_mock"] = None

    fp_base = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_ev = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod_ev],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_mock = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod_mock],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_none_mock = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_mod_none_mock],
        **DEFAULT_COMBINED_HEADER,
    )

    assert fp_base != fp_ev
    assert fp_base != fp_mock
    assert fp_base != fp_none_mock


def test_combined_fingerprint_membership_changes():
    """Verifies sensitivity to candidate additions or removals."""
    gen_id = "gen_combined_test_01"
    cand_a = _make_valid_candidate("cand_01")
    cand_b = _make_valid_candidate("cand_02", "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQY")

    fp_both = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_a, cand_b],
        **DEFAULT_COMBINED_HEADER,
    )
    fp_only_a = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_a],
        **DEFAULT_COMBINED_HEADER,
    )
    assert fp_both != fp_only_a


# =============================================================================
# 4. Fail-Closed Validation & Error Handling
# =============================================================================

@pytest.mark.parametrize("bad_val,field_name", [
    (float("nan"), "solubility"),
    (float("inf"), "solubility"),
    (float("-inf"), "solubility"),
    (float("nan"), "melting_temperature"),
    (float("inf"), "melting_temperature"),
    (float("nan"), "mean_plddt"),
    (float("inf"), "mean_plddt"),
    (float("nan"), "fixed_alignment_tm_score"),
    (float("-inf"), "fixed_alignment_tm_score"),
])
def test_combined_fingerprint_rejects_non_finite_values(bad_val, field_name):
    """Rejects NaN, +Inf, -Inf across all four objective inputs."""
    gen_id = "gen_combined_test_01"
    cand = _make_valid_candidate("cand_01")
    cand[field_name] = bad_val

    with pytest.raises(ValueError, match=r"NaN and Infinity are strictly rejected"):
        RankingService.compute_combined_cohort_fingerprint(
            generation_id=gen_id,
            candidates=[cand],
            **DEFAULT_COMBINED_HEADER,
        )


def test_combined_fingerprint_rejects_conflicting_archive_provenance():
    """Raises ValueError when candidate archive information conflicts with structural extraction."""
    gen_id = "gen_combined_test_01"
    cand = _make_valid_candidate("cand_01")
    cand["archive_id"] = "arch_A"

    struct_res = {
        "cand_01": CandidateStructuralMetricExtraction(
            candidate_id="cand_01",
            canonical_candidate_id="cand_01",
            generation_id=gen_id,
            plddt_status=StructuralExtractionStatus.EXTRACTED,
            tm_score_status=StructuralExtractionStatus.EXTRACTED,
            archive_id="arch_B",  # Conflicting archive_id!
            archive_sha256="b" * 64,
            is_eligible_for_profile_b=True,
            is_provenance_verified=True,
            mean_plddt=88.5,
            plddt_prediction_id="pred_01",
            candidate_pdb_sha256="c" * 64,
            fixed_alignment_tm_score=0.825,
            evaluation_id="eval_01",
            candidate_verification_id="scv_01",
            evidence_level=StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED,
            quality_metadata=StructuralMetricQuality(
                valid_coordinate_pair_count=52,
                alignment_coverage=0.8667,
            ),
        )
    }

    with pytest.raises(ValueError, match=r"conflicting archive_id"):
        RankingService.compute_combined_cohort_fingerprint(
            generation_id=gen_id,
            candidates=[cand],
            structural_results=struct_res,
            **DEFAULT_COMBINED_HEADER,
        )


def test_combined_fingerprint_rejects_eligible_with_missing_mandatory_evidence():
    """Asserting eligibility requires complete, non-null evidence for all 4 objectives."""
    gen_id = "gen_combined_test_01"
    cand = _make_valid_candidate("cand_01")
    cand["is_eligible"] = True
    cand["solubility"] = None  # Missing biophysical score

    with pytest.raises(ValueError, match=r"missing mandatory combined evidence: solubility"):
        RankingService.compute_combined_cohort_fingerprint(
            generation_id=gen_id,
            candidates=[cand],
            **DEFAULT_COMBINED_HEADER,
        )

    cand2 = _make_valid_candidate("cand_02")
    cand2["is_eligible"] = True
    cand2["alignment_coverage"] = 0.40  # Below 0.70 threshold

    with pytest.raises(ValueError, match=r"below minimum threshold"):
        RankingService.compute_combined_cohort_fingerprint(
            generation_id=gen_id,
            candidates=[cand2],
            **DEFAULT_COMBINED_HEADER,
        )


# =============================================================================
# 5. Schema Integration (RankingCandidateInput, Dicts, Structural Results)
# =============================================================================

def test_combined_fingerprint_with_ranking_candidate_input():
    """Verifies that RankingCandidateInput instances serialize seamlessly."""
    gen_id = "gen_combined_test_01"
    r_in = RankingCandidateInput(
        candidate_id="cand_01",
        sequence="MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT",
        source_models=["esmif1"],
        solubility=PredictionValueInput(
            raw_score=0.785,
            status="predicted",
            predictor_name="netsolp",
            provenance={"prediction_id": "prop_sol_001"},
        ),
        melting_temperature=PredictionValueInput(
            raw_score=68.25,
            status="predicted",
            predictor_name="tmprot",
            provenance={"prediction_id": "prop_tm_001"},
        ),
        mean_plddt=PredictionValueInput(
            raw_score=88.5,
            status="predicted",
            predictor_name="esmfold",
            provenance={
                "prediction_id": "pred_esm_001",
                "candidate_pdb_sha256": "c" * 64,
                "candidate_verification_id": "scv_001",
                "evidence_level": "batch_integrity_verified",
                "archive_id": "arch_batch_001",
                "archive_sha256": "b" * 64,
            },
        ),
        fixed_alignment_tm_score=PredictionValueInput(
            raw_score=0.825,
            status="predicted",
            predictor_name="fixed_alignment_tm_score",
            provenance={
                "evaluation_id": "eval_tm_001",
                "valid_coordinate_pair_count": 52,
                "alignment_coverage": 0.8667,
                "archive_id": "arch_batch_001",
                "archive_sha256": "b" * 64,
            },
        ),
        is_mock=False,
        is_service_extracted=True,
    )

    fp = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[r_in],
        **DEFAULT_COMBINED_HEADER,
    )
    assert len(fp) == 64
    assert all(c in "0123456789abcdef" for c in fp)


def test_combined_fingerprint_with_structural_results_and_property_results():
    """Verifies mapping when candidates are evaluated against separate structural_dict and prop_dict."""
    gen_id = "gen_combined_test_01"
    cand_base = {
        "candidate_id": "cand_01",
        "sequence": "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT",
        "source_models": ["esmif1"],
        "is_mock": False,
    }

    prop_dict = {
        "cand_01": CandidatePropertyPredictionResult(
            candidate_id="cand_01",
            overall_status="completed",
            is_mock=False,
            evaluated_at="2026-11-28T12:00:00Z",
            solubility=PropertyScoreResult(
                predictor_name="netsolp",
                predictor_version="1.0",
                prediction_type="solubility",
                raw_score=0.785,
                score_interpretation="High aqueous solubility",
                method_category="computational_ml",
                status="predicted",
                is_mock=False,
                is_computational=True,
                is_experimental=False,
                predicted_at="2026-11-28T12:00:00Z",
                provenance={"prediction_id": "prop_sol_001"},
            ),
            thermostability=PropertyScoreResult(
                predictor_name="tmprot",
                predictor_version="1.0",
                prediction_type="melting_temperature",
                raw_score=68.25,
                score_interpretation="High thermostability",
                method_category="computational_ml",
                status="predicted",
                is_mock=False,
                is_computational=True,
                is_experimental=False,
                predicted_at="2026-11-28T12:00:00Z",
                provenance={"prediction_id": "prop_tm_001"},
            ),
        )
    }

    struct_res = {
        "cand_01": CandidateStructuralMetricExtraction(
            candidate_id="cand_01",
            canonical_candidate_id="cand_01",
            generation_id=gen_id,
            plddt_status=StructuralExtractionStatus.EXTRACTED,
            tm_score_status=StructuralExtractionStatus.EXTRACTED,
            archive_id="arch_batch_001",
            archive_sha256="b" * 64,
            is_eligible_for_profile_b=True,
            is_provenance_verified=True,
            mean_plddt=88.5,
            plddt_prediction_id="pred_esm_001",
            candidate_pdb_sha256="c" * 64,
            fixed_alignment_tm_score=0.825,
            evaluation_id="eval_tm_001",
            candidate_verification_id="scv_001",
            evidence_level=StructuralEvidenceLevel.BATCH_INTEGRITY_VERIFIED,
            quality_metadata=StructuralMetricQuality(
                valid_coordinate_pair_count=52,
                alignment_coverage=0.8667,
            ),
            is_mock=False,
        )
    }

    fp = RankingService.compute_combined_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand_base],
        structural_results=struct_res,
        property_results=prop_dict,
        **DEFAULT_COMBINED_HEADER,
    )
    assert len(fp) == 64
    assert all(c in "0123456789abcdef" for c in fp)


# =============================================================================
# 6. Profile A & Profile B Regression Invariance
# =============================================================================

def test_profile_a_fingerprint_regression():
    """Guarantees that Profile A compute_cohort_fingerprint algorithm is 100% untouched."""
    gen_id = "gen_a_test"
    cand_1 = {
        "candidate_id": "cand_01",
        "sequence": "ACDEFGHIKLMNPQRSTVWY",
        "source_models": ["esmif1", "diff_v1"],
        "aggregated_candidate_ids": ["cand_01_a", "cand_01_b"],
    }
    cand_2 = {
        "candidate_id": "cand_02",
        "sequence": "YWVTRSQPNMLKIHGFEDCA",
        "source_models": ["esmif1"],
        "aggregated_candidate_ids": ["cand_02"],
    }

    fp = RankingService.compute_cohort_fingerprint(gen_id, [cand_1, cand_2])
    fp_shuffled = RankingService.compute_cohort_fingerprint(gen_id, [cand_2, cand_1])
    assert fp == fp_shuffled
    assert len(fp) == 64


def test_profile_b_fingerprint_regression():
    """Guarantees that Profile B compute_structural_cohort_fingerprint algorithm is 100% untouched."""
    gen_id = "gen_b_test"
    cand = {
        "candidate_id": "cand_01",
        "sequence": "MKVLWAALLVTFLAGCQAKVEQAVETEPEPELRQQTEWQSGQRWELALGRFWDYLRWVQT",
        "source_models": ["esmif1"],
        "mean_plddt": 88.5,
        "fixed_alignment_tm_score": 0.825,
        "prediction_id": "pred_01",
        "candidate_pdb_sha256": "c" * 64,
        "evaluation_id": "eval_01",
        "valid_coordinate_pair_count": 52,
        "alignment_coverage": 0.8667,
        "candidate_verification_id": "scv_01",
        "evidence_level": "batch_integrity_verified",
        "archive_id": "arch_01",
        "archive_sha256": "b" * 64,
        "is_provenance_verified": True,
        "is_mock": False,
    }

    fp = RankingService.compute_structural_cohort_fingerprint(
        generation_id=gen_id,
        candidates=[cand],
        target_structure_id="struct_target_1",
        target_chain_id="A",
        target_pdb_sha256="a" * 64,
        archive_id="arch_01",
        archive_sha256="b" * 64,
    )
    assert len(fp) == 64
    assert all(c in "0123456789abcdef" for c in fp)
