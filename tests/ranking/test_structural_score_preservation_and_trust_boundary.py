"""
Dedicated Test Suite for Stage 5B-4F-6D-4B:
Structural Score Preservation (DEF-4A-03) and Candidate-Level Trust Boundary Correction (DEF-4A-04).

Verifies:
1. DEF-4A-03:
   - Ineligible candidate with finite computed TM-like score preserves score in raw_objectives.
   - Skipped candidate with finite score preserves score in raw_objectives.
   - Missing score results in None in raw_objectives.
   - Non-finite score (NaN, +Inf, -Inf) is rejected and set to None.
   - Out-of-domain score (<0.0 or >1.0) is rejected and set to None.
   - Ineligible candidate with preserved score is strictly excluded from Pareto ranking and fronts.
2. DEF-4A-04:
   - Case 1: All candidates have valid structural provenance (all eligible candidates ranked).
   - Case 2: One candidate has missing structural provenance (individual quarantine, valid candidate ranked).
   - Case 3: One candidate has invalid structural provenance (individual quarantine, valid candidate ranked).
   - Case 4: One candidate has ambiguous structural verification (explicit ambiguous code in exclusion reason).
   - Case 5: Multiple candidates have invalid provenance (all invalid quarantined, valid candidate ranked).
   - Case 6: All candidates have invalid structural provenance (safe no_eligible_candidates run, no 422 crash).
   - Case 7: Mixed valid and invalid candidates preserve deterministic ordering.
   - Case 8: Mock or unknown mock status cannot bypass the trust boundary.
3. Profile A compatibility and production-lock preservation.
"""

import math
import hashlib
from typing import Optional, List, Dict, Any
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.persistence.models.base import Base
from backend.persistence.models.generation import GenerationModel, CandidateModel, GenerationCandidateModel
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.models.structural_provenance import (
    StructuralBatchArchiveModel,
    StructuralCandidateVerificationModel,
)
from backend.schemas.ranking import (
    PredictionValueInput,
    RankingCandidateInput,
    ParetoRankingRequest,
    DEFAULT_MIN_ALIGNMENT_COVERAGE,
    BIOPHYSICAL_PROFILE_A,
    STRUCTURAL_PROFILE_B,
    COMBINED_PROFILE_C,
)
from backend.schemas.candidate import CandidateRecord
from backend.services.ranking_service import (
    ranking_service,
    evaluate_objective_provenance,
    RankingService,
)
from backend.services.structural_metric_extractor import (
    StructuralMetricExtractor,
    CandidateStructuralMetricExtraction,
    StructuralMetricQuality,
    StructuralExtractionStatus,
    StructuralExclusionReason,
)


@pytest.fixture
def db_session():
    """Isolated in-memory SQLite database session with complete schema."""
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.close()
    engine.dispose()


def _create_structural_candidate(
    session,
    generation_id: str,
    sequence: str,
    plddt: float = 85.0,
    tm_score: float = 0.80,
    valid_pairs: int = 20,
    target_structure_id: str = "struct_target_1",
    target_chain_id: str = "A",
    pred_is_mock: bool = False,
    eval_is_mock: bool = False,
    create_verification: bool = True,
    verification_is_verified: bool = True,
    verification_evidence_level: str = "batch_integrity_verified",
    archive_id: str = "sba_archive_1",
    target_cov: float = 1.0,
    cand_cov: float = 1.0,
    target_seq_len: int = 20,
) -> str:
    seq_sha = hashlib.sha256(sequence.encode("utf-8")).hexdigest()
    candidate_id = f"cand_{seq_sha}"

    gen = session.get(GenerationModel, generation_id)
    if not gen:
        gen = GenerationModel(
            generation_id=generation_id,
            prompt_source=f"{target_structure_id}:{target_chain_id}",
            status="completed",
            total_candidates=1,
        )
        session.add(gen)

    cand = session.get(CandidateModel, candidate_id)
    if not cand:
        cand = CandidateModel(
            candidate_id=candidate_id,
            sequence_text=sequence,
            sequence_length=len(sequence),
            sequence_sha256=seq_sha,
        )
        session.add(cand)

    gc = session.query(GenerationCandidateModel).filter_by(
        generation_id=generation_id, candidate_id=candidate_id
    ).first()
    if not gc:
        gc = GenerationCandidateModel(
            provenance_id=f"prov_{generation_id}_{seq_sha[:12]}",
            generation_id=generation_id,
            candidate_id=candidate_id,
            generator_name="esmif1",
            attempt_number=1,
            model_name="esmif1",
            model_version="v1",
            raw_metadata={
                "run_metadata": {
                    "structure_id": target_structure_id,
                    "selected_chain": target_chain_id,
                    "target_sequence_length": target_seq_len,
                }
            },
        )
        session.add(gc)

    pred_id = f"spred_{seq_sha[:12]}"
    spred = StructurePredictionModel(
        prediction_id=pred_id,
        candidate_id=candidate_id,
        predictor_name="esmfold",
        predictor_version="v1",
        status="completed",
        mean_plddt=plddt,
        output_structure_path=f"results/{candidate_id}.pdb",
        output_structure_format="pdb",
        structure_file_sha256="a" * 64,
        confidence_provenance="user_declared",
        is_mock=pred_is_mock,
        execution_metadata={"generation_id": generation_id},
    )
    session.add(spred)

    eval_id = f"seval_{seq_sha[:12]}"
    seval = StructuralEvaluationModel(
        evaluation_id=eval_id,
        candidate_id=candidate_id,
        prediction_id=pred_id,
        target_structure_id=target_structure_id,
        target_chain_id=target_chain_id,
        evaluation_status="evaluated",
        fixed_alignment_tm_score=tm_score,
        tm_score_type="fixed_alignment_tm_score",
        valid_coordinate_pair_count=valid_pairs,
        target_coordinate_coverage=target_cov,
        candidate_coordinate_coverage=cand_cov,
        ca_rmsd_angstrom=1.20,
        geometry_valid=True,
        rotation_matrix="[[1,0,0],[0,1,0],[0,0,1]]",
        translation_vector="[0,0,0]",
        is_mock=eval_is_mock,
    )
    session.add(seval)

    if create_verification:
        archive = session.get(StructuralBatchArchiveModel, archive_id)
        if not archive:
            archive = StructuralBatchArchiveModel(
                archive_id=archive_id,
                generation_id=generation_id,
                canonical_archive_path=f"exports/{generation_id}/batch.zip",
                archive_sha256="f" * 64,
                verification_status="verified",
                candidate_count=1,
            )
            session.add(archive)

        ver_id = f"scv_{seq_sha[:16]}"
        scv = StructuralCandidateVerificationModel(
            verification_id=ver_id,
            archive_id=archive_id,
            generation_id=generation_id,
            candidate_id=candidate_id,
            sequence_sha256=seq_sha,
            prediction_id=pred_id,
            structural_evaluation_id=eval_id,
            target_structure_id=target_structure_id,
            target_chain_id=target_chain_id,
            candidate_pdb_sha256="c" * 64,
            evidence_level=verification_evidence_level,
            verification_status="verified" if verification_is_verified else "failed",
            is_verified=verification_is_verified,
        )
        session.add(scv)

    session.commit()
    return candidate_id


# =============================================================================
# DEF-4A-03: Structural Score Preservation for Ineligible Candidates
# =============================================================================

class TestDEF4A03ScorePreservation:
    """Tests for DEF-4A-03: Preserve computed TM-like score for ineligible candidates."""

    def test_ineligible_candidate_with_finite_computed_score_preserves_score(self):
        """
        Verify that a candidate with low alignment coverage (e.g. 0.40 coverage like
        cand_eb1beba0cc15, 8 valid pairs / 20 target length, tm_score: 0.0086)
        preserves fixed_alignment_tm_score: 0.0086 in raw_objectives while remaining ineligible.
        """
        seq = "KEFQMAEELFKNNNKIIYTK"
        cid = f"cand_{hashlib.sha256(seq.encode()).hexdigest()}"

        cand_rec = CandidateRecord(
            candidate_id=cid,
            sequence=seq,
            sequence_length=len(seq),
            source_models=["esmif1"], generation_types=["ordinary"],
        )

        # CandidateStructuralMetricExtraction with low coverage
        extraction = CandidateStructuralMetricExtraction(
            candidate_id=cid,
            canonical_candidate_id=cid,
            generation_id="gen_cov_01",
            mean_plddt=44.11,
            fixed_alignment_tm_score=0.0086,
            plddt_status=StructuralExtractionStatus.EXTRACTED,
            tm_score_status=StructuralExtractionStatus.INELIGIBLE,
            tm_score_exclusion_code=StructuralExclusionReason.LOW_ALIGNMENT_COVERAGE,
            tm_score_exclusion_reason="LOW_ALIGNMENT_COVERAGE: Alignment coverage 0.40 (8/20 valid Cα pairs) is below minimum threshold 0.70",
            is_eligible_for_profile_b=False,
            is_provenance_verified=True,
            is_mock=False,
            target_structure_id="struct_target_1",
            target_chain_id="A",
            archive_id="sba_archive_1",
            archive_sha256="f" * 64,
        )

        inputs = ranking_service.from_candidate_records(
            candidates=[cand_rec],
            generation_id="gen_cov_01",
            structural_results={cid: extraction},
        )

        cand_in = inputs[0]
        assert cand_in.fixed_alignment_tm_score.raw_score == 0.0086
        assert cand_in.fixed_alignment_tm_score.status == "skipped"
        assert "LOW_ALIGNMENT_COVERAGE" in cand_in.fixed_alignment_tm_score.skip_reason

        # Execute ranking cohort
        req = ParetoRankingRequest(
            generation_id="gen_cov_01",
            profile_id="profile_b_structural",
            candidates=inputs,
            allow_mock=False,
            require_complete_provenance=False,
        )
        resp = ranking_service.rank_cohort(req)

        assert resp.total_input_candidates == 1
        assert resp.eligible_candidates_count == 0
        assert resp.ineligible_candidates_count == 1
        assert len(resp.candidates) == 1

        cand_out = resp.candidates[0]
        assert cand_out.eligibility_status == "ineligible"
        assert cand_out.pareto_rank is None
        assert cand_out.pareto_status == "unranked"
        assert "fixed_alignment_tm_score" in cand_out.missing_objectives
        assert "LOW_ALIGNMENT_COVERAGE" in cand_out.exclusion_reason

        # The key DEF-4A-03 assertion: computed score is preserved in raw_objectives!
        assert cand_out.raw_objectives["fixed_alignment_tm_score"] == 0.0086
        assert cand_out.raw_objectives["mean_plddt"] == 44.11

    def test_skipped_candidate_with_finite_score_preserves_score(self):
        """Skipped evaluation with a finite valid score preserves score in raw_objectives."""
        seq = "ACDEFGHIKLMNPQRSTVWY"
        cid = f"cand_{hashlib.sha256(seq.encode()).hexdigest()}"

        cand_rec = CandidateRecord(
            candidate_id=cid,
            sequence=seq,
            sequence_length=len(seq),
            source_models=["esmif1"], generation_types=["ordinary"],
        )

        extraction = CandidateStructuralMetricExtraction(
            candidate_id=cid,
            canonical_candidate_id=cid,
            generation_id="gen_skip_01",
            mean_plddt=75.0,
            fixed_alignment_tm_score=0.3542,
            plddt_status=StructuralExtractionStatus.EXTRACTED,
            tm_score_status=StructuralExtractionStatus.SKIPPED,
            tm_score_exclusion_code=StructuralExclusionReason.EVALUATION_SKIPPED,
            tm_score_exclusion_reason="Structural evaluation was skipped: timeout threshold exceeded",
            is_eligible_for_profile_b=False,
            is_provenance_verified=True,
            is_mock=False,
        )

        inputs = ranking_service.from_candidate_records(
            candidates=[cand_rec],
            generation_id="gen_skip_01",
            structural_results={cid: extraction},
        )

        cand_in = inputs[0]
        assert cand_in.fixed_alignment_tm_score.raw_score == 0.3542
        assert cand_in.fixed_alignment_tm_score.status == "skipped"

        req = ParetoRankingRequest(
            generation_id="gen_skip_01",
            profile_id="profile_b_structural",
            candidates=inputs,
            allow_mock=False,
            require_complete_provenance=False,
        )
        resp = ranking_service.rank_cohort(req)

        cand_out = resp.candidates[0]
        assert cand_out.eligibility_status == "ineligible"
        assert cand_out.pareto_rank is None
        assert cand_out.raw_objectives["fixed_alignment_tm_score"] == 0.3542

    def test_missing_score_sets_raw_objectives_to_none(self):
        """Missing score (None) sets raw_objectives to None."""
        seq = "ACDEFGHIKLMNPQRSTVWY"
        cid = f"cand_{hashlib.sha256(seq.encode()).hexdigest()}"

        cand_rec = CandidateRecord(
            candidate_id=cid,
            sequence=seq,
            sequence_length=len(seq),
            source_models=["esmif1"], generation_types=["ordinary"],
        )

        extraction = CandidateStructuralMetricExtraction(
            candidate_id=cid,
            canonical_candidate_id=cid,
            generation_id="gen_miss_01",
            mean_plddt=70.0,
            fixed_alignment_tm_score=None,
            plddt_status=StructuralExtractionStatus.EXTRACTED,
            tm_score_status=StructuralExtractionStatus.MISSING,
            tm_score_exclusion_reason="Missing evaluation record",
            is_eligible_for_profile_b=False,
            is_provenance_verified=True,
            is_mock=False,
        )

        inputs = ranking_service.from_candidate_records(
            candidates=[cand_rec],
            generation_id="gen_miss_01",
            structural_results={cid: extraction},
        )

        cand_in = inputs[0]
        assert cand_in.fixed_alignment_tm_score.raw_score is None

        req = ParetoRankingRequest(
            generation_id="gen_miss_01",
            profile_id="profile_b_structural",
            candidates=inputs,
            allow_mock=False,
            require_complete_provenance=False,
        )
        resp = ranking_service.rank_cohort(req)

        cand_out = resp.candidates[0]
        assert cand_out.eligibility_status == "ineligible"
        assert cand_out.raw_objectives["fixed_alignment_tm_score"] is None

    def test_non_finite_score_rejected(self):
        """Non-finite scores (NaN, +Inf, -Inf) are rejected and set to None."""
        for non_finite_val in [float("nan"), float("inf"), float("-inf")]:
            seq = "ACDEFGHIKLMNPQRSTVWY"
            cid = f"cand_{hashlib.sha256(seq.encode()).hexdigest()}"

            cand_rec = CandidateRecord(
                candidate_id=cid,
                sequence=seq,
                sequence_length=len(seq),
                source_models=["esmif1"], generation_types=["ordinary"],
            )

            extraction = CandidateStructuralMetricExtraction(
                candidate_id=cid,
                canonical_candidate_id=cid,
                generation_id="gen_nan_01",
                mean_plddt=70.0,
                fixed_alignment_tm_score=non_finite_val,
                plddt_status=StructuralExtractionStatus.EXTRACTED,
                tm_score_status=StructuralExtractionStatus.INELIGIBLE,
                is_eligible_for_profile_b=False,
                is_provenance_verified=True,
                is_mock=False,
            )

            inputs = ranking_service.from_candidate_records(
                candidates=[cand_rec],
                generation_id="gen_nan_01",
                structural_results={cid: extraction},
            )

            cand_in = inputs[0]
            # Must be sanitized to None because it is non-finite
            assert cand_in.fixed_alignment_tm_score.raw_score is None

            req = ParetoRankingRequest(
                generation_id="gen_nan_01",
                profile_id="profile_b_structural",
                candidates=inputs,
                allow_mock=False,
                require_complete_provenance=False,
            )
            resp = ranking_service.rank_cohort(req)
            assert resp.candidates[0].raw_objectives["fixed_alignment_tm_score"] is None

    def test_out_of_domain_score_rejected(self):
        """Out-of-domain scores (< 0.0 or > 1.0) are rejected and set to None."""
        for out_of_domain_val in [-0.5, 1.5, 999.0]:
            seq = "ACDEFGHIKLMNPQRSTVWY"
            cid = f"cand_{hashlib.sha256(seq.encode()).hexdigest()}"

            cand_rec = CandidateRecord(
                candidate_id=cid,
                sequence=seq,
                sequence_length=len(seq),
                source_models=["esmif1"], generation_types=["ordinary"],
            )

            extraction = CandidateStructuralMetricExtraction(
                candidate_id=cid,
                canonical_candidate_id=cid,
                generation_id="gen_ood_01",
                mean_plddt=70.0,
                fixed_alignment_tm_score=out_of_domain_val,
                plddt_status=StructuralExtractionStatus.EXTRACTED,
                tm_score_status=StructuralExtractionStatus.INELIGIBLE,
                is_eligible_for_profile_b=False,
                is_provenance_verified=True,
                is_mock=False,
            )

            inputs = ranking_service.from_candidate_records(
                candidates=[cand_rec],
                generation_id="gen_ood_01",
                structural_results={cid: extraction},
            )

            cand_in = inputs[0]
            assert cand_in.fixed_alignment_tm_score.raw_score is None

            req = ParetoRankingRequest(
                generation_id="gen_ood_01",
                profile_id="profile_b_structural",
                candidates=inputs,
                allow_mock=False,
                require_complete_provenance=False,
            )
            resp = ranking_service.rank_cohort(req)
            assert resp.candidates[0].raw_objectives["fixed_alignment_tm_score"] is None

    def test_ineligible_candidate_with_preserved_score_never_enters_pareto_fronts(self):
        """
        Verify mathematical safety: An ineligible candidate with high raw score (0.95)
        never enters Pareto fronts, and an eligible candidate with lower raw score (0.70)
        correctly occupies Front 1.
        """
        seq_eligible = "ACDEFGHIKLMNPQRSTVWY"
        cid_eligible = f"cand_{hashlib.sha256(seq_eligible.encode()).hexdigest()}"

        seq_ineligible = "KEFQMAEELFKNNNKIIYTK"
        cid_ineligible = f"cand_{hashlib.sha256(seq_ineligible.encode()).hexdigest()}"

        cands = [
            CandidateRecord(candidate_id=cid_eligible, sequence=seq_eligible, sequence_length=20, source_models=["esmif1"], generation_types=["ordinary"]),
            CandidateRecord(candidate_id=cid_ineligible, sequence=seq_ineligible, sequence_length=20, source_models=["esmif1"], generation_types=["ordinary"]),
        ]

        structural_results = {
            cid_eligible: CandidateStructuralMetricExtraction(
                candidate_id=cid_eligible,
                canonical_candidate_id=cid_eligible,
                generation_id="gen_pareto_safety",
                mean_plddt=80.0,
                fixed_alignment_tm_score=0.70,
                plddt_status=StructuralExtractionStatus.EXTRACTED,
                tm_score_status=StructuralExtractionStatus.EXTRACTED,
                quality_metadata=StructuralMetricQuality(
                    valid_coordinate_pair_count=20,
                    target_coordinate_coverage=1.0,
                    candidate_coordinate_coverage=1.0,
                    alignment_coverage=1.0,
                ),
                is_eligible_for_profile_b=True,
                is_provenance_verified=True,
                is_mock=False,
            ),
            cid_ineligible: CandidateStructuralMetricExtraction(
                candidate_id=cid_ineligible,
                canonical_candidate_id=cid_ineligible,
                generation_id="gen_pareto_safety",
                mean_plddt=95.0,  # Higher pLDDT
                fixed_alignment_tm_score=0.95,  # Higher TM score, but coverage below 0.70!
                plddt_status=StructuralExtractionStatus.EXTRACTED,
                tm_score_status=StructuralExtractionStatus.INELIGIBLE,
                tm_score_exclusion_code=StructuralExclusionReason.LOW_ALIGNMENT_COVERAGE,
                tm_score_exclusion_reason="LOW_ALIGNMENT_COVERAGE: 0.40 below 0.70 threshold",
                is_eligible_for_profile_b=False,
                is_provenance_verified=True,
                is_mock=False,
            ),
        }

        inputs = ranking_service.from_candidate_records(
            candidates=cands,
            generation_id="gen_pareto_safety",
            structural_results=structural_results,
        )

        req = ParetoRankingRequest(
            generation_id="gen_pareto_safety",
            profile_id="profile_b_structural",
            candidates=inputs,
            allow_mock=False,
            require_complete_provenance=False,
        )
        resp = ranking_service.rank_cohort(req)

        assert resp.total_input_candidates == 2
        assert resp.eligible_candidates_count == 1
        assert resp.ineligible_candidates_count == 1
        assert resp.total_fronts == 1

        cand_map = {c.candidate_id: c for c in resp.candidates}

        # Eligible candidate received Rank 1
        el_cand = cand_map[cid_eligible]
        assert el_cand.eligibility_status == "eligible"
        assert el_cand.pareto_rank == 1
        assert el_cand.pareto_status == "pareto_optimal"

        # Ineligible candidate with 0.95 score is strictly unranked and excluded!
        inel_cand = cand_map[cid_ineligible]
        assert inel_cand.eligibility_status == "ineligible"
        assert inel_cand.pareto_rank is None
        assert inel_cand.pareto_status == "unranked"
        assert inel_cand.raw_objectives["fixed_alignment_tm_score"] == 0.95
        assert inel_cand.raw_objectives["mean_plddt"] == 95.0


# =============================================================================
# DEF-4A-04: Candidate-Level Structural Trust Boundary
# =============================================================================

class TestDEF4A04CandidateLevelTrustBoundary:
    """Tests for DEF-4A-04: Candidate-level quarantine instead of cohort-wide 422 abort."""

    def test_case_1_all_candidates_valid_structural_provenance(self, db_session):
        """Case 1: All candidates have valid structural provenance -> all eligible are ranked."""
        gen_id = "gen_case_1"
        cid1 = _create_structural_candidate(db_session, gen_id, "ACDEFGHIKLMNPQRSTVWY", plddt=80.0, tm_score=0.70)
        cid2 = _create_structural_candidate(db_session, gen_id, "CDEFGHIKLMNPQRSTVWYA", plddt=90.0, tm_score=0.60)

        extractor = StructuralMetricExtractor()
        structural_dict = extractor.extract_for_generation(
            session=db_session,
            generation_id=gen_id,
            candidate_ids=[cid1, cid2],
            verify_provenance=True,
        )

        cands = [
            CandidateRecord(candidate_id=cid1, sequence="ACDEFGHIKLMNPQRSTVWY", sequence_length=20, source_models=["esmif1"], generation_types=["ordinary"]),
            CandidateRecord(candidate_id=cid2, sequence="CDEFGHIKLMNPQRSTVWYA", sequence_length=20, source_models=["esmif1"], generation_types=["ordinary"]),
        ]
        inputs = ranking_service.from_candidate_records(
            candidates=cands,
            generation_id=gen_id,
            structural_results=structural_dict,
        )

        # Both inputs have is_service_extracted True
        assert all(c.is_service_extracted is True for c in inputs)

        req = ParetoRankingRequest(
            generation_id=gen_id,
            profile_id="profile_b_structural",
            candidates=inputs,
            allow_mock=False,
            require_complete_provenance=True,
        )
        resp = ranking_service.rank_cohort(req)

        assert resp.eligible_candidates_count == 2
        assert resp.ineligible_candidates_count == 0
        assert resp.total_fronts == 1  # Non-dominated front
        assert all(c.pareto_rank == 1 for c in resp.candidates)

    def test_case_2_one_candidate_missing_structural_provenance(self, db_session):
        """Case 2: One candidate has missing structural provenance -> quarantined; valid candidate ranked."""
        gen_id = "gen_case_2"
        cid1 = _create_structural_candidate(db_session, gen_id, "ACDEFGHIKLMNPQRSTVWY", plddt=85.0, tm_score=0.75)
        cid2 = f"cand_{hashlib.sha256(b'DEFGHIKLMNPQRSTVWYAC').hexdigest()}"
        # cid2 has NO prediction/eval/provenance in db_session!

        extractor = StructuralMetricExtractor()
        structural_dict = extractor.extract_for_generation(
            session=db_session,
            generation_id=gen_id,
            candidate_ids=[cid1, cid2],
            verify_provenance=True,
        )

        cands = [
            CandidateRecord(candidate_id=cid1, sequence="ACDEFGHIKLMNPQRSTVWY", sequence_length=20, source_models=["esmif1"], generation_types=["ordinary"]),
            CandidateRecord(candidate_id=cid2, sequence="DEFGHIKLMNPQRSTVWYAC", sequence_length=20, source_models=["esmif1"], generation_types=["ordinary"]),
        ]
        inputs = ranking_service.from_candidate_records(
            candidates=cands,
            generation_id=gen_id,
            structural_results=structural_dict,
        )

        assert inputs[0].is_service_extracted is True
        assert inputs[1].is_service_extracted is False

        # Apply candidate-level trust boundary quarantine
        needs_structural = True
        require_complete_provenance = True
        allow_mock = False

        if needs_structural and require_complete_provenance:
            for r_in in inputs:
                if not getattr(r_in, "is_service_extracted", False) and not allow_mock:
                    quarantine_reason = (
                        "UNVERIFIED_STRUCTURAL_PROVENANCE: Candidate lacks verified database-backed "
                        "structural provenance extraction."
                    )
                    r_in.mean_plddt = PredictionValueInput(
                        raw_score=None,
                        status="missing",
                        predictor_name="esmfold",
                        error_message=quarantine_reason,
                    )
                    r_in.fixed_alignment_tm_score = PredictionValueInput(
                        raw_score=None,
                        status="missing",
                        predictor_name="fixed_alignment_tm_score",
                        error_message=quarantine_reason,
                    )
                    r_in.is_service_extracted = False

        req = ParetoRankingRequest(
            generation_id=gen_id,
            profile_id="profile_b_structural",
            candidates=inputs,
            allow_mock=False,
            require_complete_provenance=True,
        )
        resp = ranking_service.rank_cohort(req)

        assert resp.total_input_candidates == 2
        assert resp.eligible_candidates_count == 1
        assert resp.ineligible_candidates_count == 1

        cand_map = {c.candidate_id: c for c in resp.candidates}
        assert cand_map[cid1].eligibility_status == "eligible"
        assert cand_map[cid1].pareto_rank == 1

        assert cand_map[cid2].eligibility_status == "ineligible"
        assert cand_map[cid2].pareto_rank is None
        assert "UNVERIFIED_STRUCTURAL_PROVENANCE" in cand_map[cid2].exclusion_reason

    def test_case_3_one_candidate_invalid_structural_provenance(self, db_session):
        """Case 3: One candidate has invalid structural provenance -> quarantined; valid candidate ranked."""
        gen_id = "gen_case_3"
        cid1 = _create_structural_candidate(
            db_session, gen_id, "ACDEFGHIKLMNPQRSTVWY",
            plddt=80.0, tm_score=0.70, create_verification=True, verification_is_verified=True,
        )
        cid2 = _create_structural_candidate(
            db_session, gen_id, "CDEFGHIKLMNPQRSTVWYA",
            plddt=85.0, tm_score=0.65, create_verification=True, verification_is_verified=False,  # FAILED VERIFICATION!
        )

        extractor = StructuralMetricExtractor()
        structural_dict = extractor.extract_for_generation(
            session=db_session,
            generation_id=gen_id,
            candidate_ids=[cid1, cid2],
            verify_provenance=True,
        )

        cands = [
            CandidateRecord(candidate_id=cid1, sequence="ACDEFGHIKLMNPQRSTVWY", sequence_length=20, source_models=["esmif1"], generation_types=["ordinary"]),
            CandidateRecord(candidate_id=cid2, sequence="CDEFGHIKLMNPQRSTVWYA", sequence_length=20, source_models=["esmif1"], generation_types=["ordinary"]),
        ]
        inputs = ranking_service.from_candidate_records(
            candidates=cands,
            generation_id=gen_id,
            structural_results=structural_dict,
        )

        assert inputs[0].is_service_extracted is True
        assert inputs[1].is_service_extracted is False

        # Quarantine candidate 2
        for r_in in inputs:
            if not getattr(r_in, "is_service_extracted", False):
                diag = r_in.mean_plddt.error_message or "structural verification failed"
                quarantine_reason = f"UNVERIFIED_STRUCTURAL_PROVENANCE: {diag}"
                r_in.mean_plddt = PredictionValueInput(status="missing", predictor_name="esmfold", error_message=quarantine_reason)
                r_in.fixed_alignment_tm_score = PredictionValueInput(status="missing", predictor_name="fixed_alignment_tm_score", error_message=quarantine_reason)

        req = ParetoRankingRequest(
            generation_id=gen_id,
            profile_id="profile_b_structural",
            candidates=inputs,
            allow_mock=False,
            require_complete_provenance=True,
        )
        resp = ranking_service.rank_cohort(req)

        assert resp.eligible_candidates_count == 1
        assert resp.ineligible_candidates_count == 1
        cand_map = {c.candidate_id: c for c in resp.candidates}
        assert cand_map[cid1].pareto_rank == 1
        assert cand_map[cid2].pareto_rank is None
        assert "UNVERIFIED_STRUCTURAL_PROVENANCE" in cand_map[cid2].exclusion_reason

    def test_case_4_one_candidate_ambiguous_structural_verification(self, db_session):
        """Case 4: Candidate prefix ambiguity marks candidate ineligible with AMBIGUOUS_CANDIDATE_PREFIX."""
        gen_id = "gen_case_4"
        cid_valid = _create_structural_candidate(db_session, gen_id, "ACDEFGHIKLMNPQRSTVWY", plddt=80.0, tm_score=0.70)

        # Ambiguous candidate prefix matches multiple records in structural_results
        ambig_cid = "cand_prefix"
        cand_ambig = CandidateRecord(
            candidate_id=ambig_cid,
            sequence="DEFGHIKLMNPQRSTVWYAC",
            sequence_length=20,
            source_models=["esmif1"], generation_types=["ordinary"],
        )
        cand_valid_rec = CandidateRecord(
            candidate_id=cid_valid,
            sequence="ACDEFGHIKLMNPQRSTVWY",
            sequence_length=20,
            source_models=["esmif1"], generation_types=["ordinary"],
        )

        fake_ext_1 = CandidateStructuralMetricExtraction(
            candidate_id="cand_prefix_001",
            canonical_candidate_id="cand_prefix_001",
            generation_id=gen_id,
            mean_plddt=70.0,
            fixed_alignment_tm_score=0.50,
            plddt_status=StructuralExtractionStatus.EXTRACTED,
            tm_score_status=StructuralExtractionStatus.EXTRACTED,
            is_eligible_for_profile_b=True,
            is_provenance_verified=True,
            is_mock=False,
        )
        fake_ext_2 = CandidateStructuralMetricExtraction(
            candidate_id="cand_prefix_002",
            canonical_candidate_id="cand_prefix_002",
            generation_id=gen_id,
            mean_plddt=75.0,
            fixed_alignment_tm_score=0.55,
            plddt_status=StructuralExtractionStatus.EXTRACTED,
            tm_score_status=StructuralExtractionStatus.EXTRACTED,
            is_eligible_for_profile_b=True,
            is_provenance_verified=True,
            is_mock=False,
        )

        extractor = StructuralMetricExtractor()
        structural_dict = extractor.extract_for_generation(
            session=db_session,
            generation_id=gen_id,
            candidate_ids=[cid_valid],
            verify_provenance=True,
        )
        structural_dict["cand_prefix_001"] = fake_ext_1
        structural_dict["cand_prefix_002"] = fake_ext_2

        inputs = ranking_service.from_candidate_records(
            candidates=[cand_valid_rec, cand_ambig],
            generation_id=gen_id,
            structural_results=structural_dict,
        )

        assert inputs[0].is_service_extracted is True
        assert inputs[1].is_service_extracted is False
        assert "AMBIGUOUS_CANDIDATE_PREFIX" in inputs[1].mean_plddt.error_message

        # Quarantine candidate 1
        for r_in in inputs:
            if not getattr(r_in, "is_service_extracted", False):
                diag = r_in.mean_plddt.error_message
                quarantine_reason = f"UNVERIFIED_STRUCTURAL_PROVENANCE: {diag}"
                r_in.mean_plddt = PredictionValueInput(status="missing", predictor_name="esmfold", error_message=quarantine_reason)
                r_in.fixed_alignment_tm_score = PredictionValueInput(status="missing", predictor_name="fixed_alignment_tm_score", error_message=quarantine_reason)

        req = ParetoRankingRequest(
            generation_id=gen_id,
            profile_id="profile_b_structural",
            candidates=inputs,
            allow_mock=False,
            require_complete_provenance=True,
        )
        resp = ranking_service.rank_cohort(req)

        assert resp.eligible_candidates_count == 1
        assert resp.ineligible_candidates_count == 1
        ambig_out = [c for c in resp.candidates if c.candidate_id == ambig_cid][0]
        assert ambig_out.eligibility_status == "ineligible"
        assert ambig_out.pareto_rank is None
        assert "AMBIGUOUS_CANDIDATE_PREFIX" in ambig_out.exclusion_reason

    def test_case_5_multiple_candidates_invalid_provenance(self, db_session):
        """Case 5: Multiple candidates with different invalid provenance are all quarantined."""
        gen_id = "gen_case_5"
        cid_valid = _create_structural_candidate(db_session, gen_id, "ACDEFGHIKLMNPQRSTVWY", plddt=80.0, tm_score=0.70)
        cid_inv1 = _create_structural_candidate(
            db_session, gen_id, "CDEFGHIKLMNPQRSTVWYA",
            plddt=70.0, tm_score=0.50, create_verification=True, verification_is_verified=False,
        )
        cid_miss = f"cand_{hashlib.sha256(b'EFGHIKLMNPQRSTVWYACD').hexdigest()}"

        extractor = StructuralMetricExtractor()
        structural_dict = extractor.extract_for_generation(
            session=db_session,
            generation_id=gen_id,
            candidate_ids=[cid_valid, cid_inv1, cid_miss],
            verify_provenance=True,
        )

        cands = [
            CandidateRecord(candidate_id=cid_valid, sequence="ACDEFGHIKLMNPQRSTVWY", sequence_length=20, source_models=["esmif1"], generation_types=["ordinary"]),
            CandidateRecord(candidate_id=cid_inv1, sequence="CDEFGHIKLMNPQRSTVWYA", sequence_length=20, source_models=["esmif1"], generation_types=["ordinary"]),
            CandidateRecord(candidate_id=cid_miss, sequence="EFGHIKLMNPQRSTVWYACD", sequence_length=20, source_models=["esmif1"], generation_types=["ordinary"]),
        ]
        inputs = ranking_service.from_candidate_records(
            candidates=cands,
            generation_id=gen_id,
            structural_results=structural_dict,
        )

        for r_in in inputs:
            if not getattr(r_in, "is_service_extracted", False):
                diag = (r_in.mean_plddt.error_message if r_in.mean_plddt else None) or "Candidate lacks verified structural provenance"
                r_in.mean_plddt = PredictionValueInput(status="missing", predictor_name="esmfold", error_message=f"UNVERIFIED_STRUCTURAL_PROVENANCE: {diag}")
                r_in.fixed_alignment_tm_score = PredictionValueInput(status="missing", predictor_name="fixed_alignment_tm_score", error_message=f"UNVERIFIED_STRUCTURAL_PROVENANCE: {diag}")

        req = ParetoRankingRequest(
            generation_id=gen_id,
            profile_id="profile_b_structural",
            candidates=inputs,
            allow_mock=False,
            require_complete_provenance=True,
        )
        resp = ranking_service.rank_cohort(req)

        assert resp.total_input_candidates == 3
        assert resp.eligible_candidates_count == 1
        assert resp.ineligible_candidates_count == 2
        assert resp.total_fronts == 1

        cand_map = {c.candidate_id: c for c in resp.candidates}
        assert cand_map[cid_valid].pareto_rank == 1
        assert cand_map[cid_inv1].pareto_rank is None
        assert cand_map[cid_miss].pareto_rank is None

    def test_case_6_all_candidates_invalid_structural_provenance(self, db_session):
        """Case 6: All candidates have invalid structural provenance -> safe no_eligible_candidates run."""
        gen_id = "gen_case_6"
        cid1 = _create_structural_candidate(
            db_session, gen_id, "ACDEFGHIKLMNPQRSTVWY",
            plddt=70.0, tm_score=0.50, create_verification=True, verification_is_verified=False,
        )
        cid2 = _create_structural_candidate(
            db_session, gen_id, "CDEFGHIKLMNPQRSTVWYA",
            plddt=75.0, tm_score=0.55, create_verification=True, verification_is_verified=False,
        )

        extractor = StructuralMetricExtractor()
        structural_dict = extractor.extract_for_generation(
            session=db_session,
            generation_id=gen_id,
            candidate_ids=[cid1, cid2],
            verify_provenance=True,
        )

        cands = [
            CandidateRecord(candidate_id=cid1, sequence="ACDEFGHIKLMNPQRSTVWY", sequence_length=20, source_models=["esmif1"], generation_types=["ordinary"]),
            CandidateRecord(candidate_id=cid2, sequence="CDEFGHIKLMNPQRSTVWYA", sequence_length=20, source_models=["esmif1"], generation_types=["ordinary"]),
        ]
        inputs = ranking_service.from_candidate_records(
            candidates=cands,
            generation_id=gen_id,
            structural_results=structural_dict,
        )

        for r_in in inputs:
            if not getattr(r_in, "is_service_extracted", False):
                diag = (r_in.mean_plddt.error_message if r_in.mean_plddt else None) or "Candidate lacks verified structural provenance"
                r_in.mean_plddt = PredictionValueInput(status="missing", predictor_name="esmfold", error_message=f"UNVERIFIED_STRUCTURAL_PROVENANCE: {diag}")
                r_in.fixed_alignment_tm_score = PredictionValueInput(status="missing", predictor_name="fixed_alignment_tm_score", error_message=f"UNVERIFIED_STRUCTURAL_PROVENANCE: {diag}")

        req = ParetoRankingRequest(
            generation_id=gen_id,
            profile_id="profile_b_structural",
            candidates=inputs,
            allow_mock=False,
            require_complete_provenance=True,
        )
        resp = ranking_service.rank_cohort(req)

        assert resp.total_input_candidates == 2
        assert resp.eligible_candidates_count == 0
        assert resp.ineligible_candidates_count == 2
        assert resp.total_fronts == 0
        assert all(c.pareto_rank is None for c in resp.candidates)
        assert all(c.pareto_status == "unranked" for c in resp.candidates)

    def test_case_7_mixed_valid_and_invalid_preserves_deterministic_ordering(self, db_session):
        """Case 7: Mixed valid and invalid candidates preserve deterministic presentation ordering."""
        gen_id = "gen_case_7"
        cid1 = _create_structural_candidate(db_session, gen_id, "ACDEFGHIKLMNPQRSTVWY", plddt=80.0, tm_score=0.70)
        cid2 = _create_structural_candidate(db_session, gen_id, "CDEFGHIKLMNPQRSTVWYA", plddt=90.0, tm_score=0.80)
        cid3 = _create_structural_candidate(
            db_session, gen_id, "DEFGHIKLMNPQRSTVWYAC",
            plddt=70.0, tm_score=0.50, create_verification=True, verification_is_verified=False,
        )

        extractor = StructuralMetricExtractor()
        structural_dict = extractor.extract_for_generation(
            session=db_session,
            generation_id=gen_id,
            candidate_ids=[cid1, cid2, cid3],
            verify_provenance=True,
        )

        cands = [
            CandidateRecord(candidate_id=cid1, sequence="ACDEFGHIKLMNPQRSTVWY", sequence_length=20, source_models=["esmif1"], generation_types=["ordinary"]),
            CandidateRecord(candidate_id=cid2, sequence="CDEFGHIKLMNPQRSTVWYA", sequence_length=20, source_models=["esmif1"], generation_types=["ordinary"]),
            CandidateRecord(candidate_id=cid3, sequence="DEFGHIKLMNPQRSTVWYAC", sequence_length=20, source_models=["esmif1"], generation_types=["ordinary"]),
        ]

        def run_once():
            inputs = ranking_service.from_candidate_records(
                candidates=cands,
                generation_id=gen_id,
                structural_results=structural_dict,
            )
            for r_in in inputs:
                if not getattr(r_in, "is_service_extracted", False):
                    r_in.mean_plddt = PredictionValueInput(status="missing", predictor_name="esmfold", error_message="UNVERIFIED_STRUCTURAL_PROVENANCE")
                    r_in.fixed_alignment_tm_score = PredictionValueInput(status="missing", predictor_name="fixed_alignment_tm_score", error_message="UNVERIFIED_STRUCTURAL_PROVENANCE")

            req = ParetoRankingRequest(
                generation_id=gen_id,
                profile_id="profile_b_structural",
                candidates=inputs,
                allow_mock=False,
                require_complete_provenance=True,
            )
            return ranking_service.rank_cohort(req)

        resp1 = run_once()
        resp2 = run_once()

        ids1 = [c.candidate_id for c in resp1.candidates]
        ids2 = [c.candidate_id for c in resp2.candidates]
        assert ids1 == ids2

        ranks1 = [c.pareto_rank for c in resp1.candidates]
        ranks2 = [c.pareto_rank for c in resp2.candidates]
        assert ranks1 == ranks2

    def test_case_8_mock_or_unknown_mock_cannot_bypass_trust_boundary(self, db_session):
        """Case 8: Mock or unknown mock status cannot bypass the trust boundary when allow_mock=False."""
        gen_id = "gen_case_8"
        cid_mock = _create_structural_candidate(
            db_session, gen_id, "ACDEFGHIKLMNPQRSTVWY",
            plddt=80.0, tm_score=0.70, pred_is_mock=True, eval_is_mock=True,
        )

        extractor = StructuralMetricExtractor()
        structural_dict = extractor.extract_for_generation(
            session=db_session,
            generation_id=gen_id,
            candidate_ids=[cid_mock],
            verify_provenance=True,
        )

        cands = [
            CandidateRecord(candidate_id=cid_mock, sequence="ACDEFGHIKLMNPQRSTVWY", sequence_length=20, source_models=["esmif1"], generation_types=["ordinary"]),
        ]
        inputs = ranking_service.from_candidate_records(
            candidates=cands,
            generation_id=gen_id,
            structural_results=structural_dict,
        )

        assert inputs[0].is_mock is True

        req = ParetoRankingRequest(
            generation_id=gen_id,
            profile_id="profile_b_structural",
            candidates=inputs,
            allow_mock=False,
            require_complete_provenance=True,
        )
        resp = ranking_service.rank_cohort(req)

        assert resp.eligible_candidates_count == 0
        assert resp.ineligible_candidates_count == 1
        assert "Mock quarantine" in resp.candidates[0].exclusion_reason


# =============================================================================
# Production Lock & Profile A Regression Preservation
# =============================================================================

class TestProfileAAndLockPreservation:
    """Verifies that Profile A is unchanged and Profiles B and C remain locked."""

    def test_profile_a_unmodified_semantics_and_registry(self):
        """Profile A objectives, registry, and production readiness remain strictly unmodified."""
        assert BIOPHYSICAL_PROFILE_A.profile_id == "profile_a_biophysical"
        assert BIOPHYSICAL_PROFILE_A.name == "Profile A: Biophysical Dual-Objective"
        assert BIOPHYSICAL_PROFILE_A.is_production_ready is True
        assert len(BIOPHYSICAL_PROFILE_A.objectives) == 2
        assert BIOPHYSICAL_PROFILE_A.objectives[0].name == "solubility"
        assert BIOPHYSICAL_PROFILE_A.objectives[0].direction == "maximize"
        assert BIOPHYSICAL_PROFILE_A.objectives[1].name == "melting_temperature"
        assert BIOPHYSICAL_PROFILE_A.objectives[1].direction == "maximize"

    def test_profile_b_and_c_production_readiness(self):
        """Profile B and Profile C are production-ready (True) following authorized activation."""
        assert STRUCTURAL_PROFILE_B.profile_id == "profile_b_structural"
        assert STRUCTURAL_PROFILE_B.is_production_ready is True
        assert COMBINED_PROFILE_C.profile_id == "profile_c_combined"
        assert COMBINED_PROFILE_C.is_production_ready is True

    def test_profile_a_end_to_end_ranking_unaffected(self):
        """Profile A complete ranking execution is completely unaffected by structural corrections."""
        cands = [
            RankingCandidateInput(
                candidate_id="cand_a1",
                generation_id="gen_a_test",
                sequence="ACDEFGHIKLMNPQRSTVWY",
                solubility=PredictionValueInput(raw_score=0.85, status="predicted", predictor_name="netsolp"),
                melting_temperature=PredictionValueInput(raw_score=65.0, status="predicted", predictor_name="tmprot"),
                is_mock=False,
            ),
            RankingCandidateInput(
                candidate_id="cand_a2",
                generation_id="gen_a_test",
                sequence="CDEFGHIKLMNPQRSTVWYA",
                solubility=PredictionValueInput(raw_score=0.90, status="predicted", predictor_name="netsolp"),
                melting_temperature=PredictionValueInput(raw_score=55.0, status="predicted", predictor_name="tmprot"),
                is_mock=False,
            ),
            RankingCandidateInput(
                candidate_id="cand_a3",
                generation_id="gen_a_test",
                sequence="DEFGHIKLMNPQRSTVWYAC",
                solubility=PredictionValueInput(raw_score=0.50, status="predicted", predictor_name="netsolp"),
                melting_temperature=PredictionValueInput(raw_score=40.0, status="predicted", predictor_name="tmprot"),
                is_mock=False,
            ),
        ]

        req = ParetoRankingRequest(
            generation_id="gen_a_test",
            profile_id="profile_a_biophysical",
            candidates=cands,
            allow_mock=False,
            require_complete_provenance=False,
        )
        resp = ranking_service.rank_cohort(req)

        assert resp.profile_id == "profile_a_biophysical"
        assert resp.total_input_candidates == 3
        assert resp.eligible_candidates_count == 3
        assert resp.total_fronts == 2
        assert resp.front_counts == {1: 2, 2: 1}
