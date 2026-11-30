"""Tests for candidate evaluation data models and serialization (Feature F)."""
import pytest
from datetime import datetime, timezone
from sequence_validation.models import (
    CandidateSequenceEvaluation,
    SequenceEvaluationBatchResult,
    PhysicochemicalMetrics,
    AlignmentResult,
    SubstitutionDetail,
)


def test_candidate_sequence_evaluation_serialization():
    """Verifies complete serialization and roundtrip deserialization of CandidateSequenceEvaluation."""
    sub = SubstitutionDetail(
        ref_index=0,
        cand_index=0,
        ref_aa="A",
        cand_aa="G",
        pdb_resseq=10,
        pdb_icode=" ",
        chain_id="A",
        is_conservative=False,
        blosum62_score=0.0,
        code="A10G",
    )
    aln = AlignmentResult(
        alignment_method="Biopython PairwiseAligner (BLOSUM62)",
        alignment_score=15.0,
        sequence_identity=0.8,
        sequence_similarity=0.8,
        alignment_coverage=1.0,
        num_matches=4,
        num_substitutions=1,
        substitutions=[sub],
    )
    phys = PhysicochemicalMetrics(
        molecular_weight_da=1234.56,
        gravy=-0.45,
        isoelectric_point=6.5,
        instability_index=35.2,
        status="calculated",
    )

    record = CandidateSequenceEvaluation(
        evaluation_id="eval_001",
        candidate_id="cand_001",
        sequence="GCDEF",
        sequence_length=5,
        validation_status="valid",
        validation_errors=[],
        reference_sequence_id="ref_001",
        reference_sequence="ACDEF",
        alignment=aln,
        amino_acid_counts={"G": 1, "C": 1, "D": 1, "E": 1, "F": 1},
        amino_acid_percentages={"G": 20.0, "C": 20.0, "D": 20.0, "E": 20.0, "F": 20.0},
        physicochemical_properties=phys,
        source_models=["proteinmpnn"],
        model_scores={"proteinmpnn": -1.25},
        created_at=datetime.now(timezone.utc).isoformat(),
    )

    dumped = record.model_dump()
    assert dumped["candidate_id"] == "cand_001"
    assert dumped["alignment"]["substitutions"][0]["code"] == "A10G"

    # Deserialization
    reconstructed = CandidateSequenceEvaluation.model_validate(dumped)
    assert reconstructed.candidate_id == record.candidate_id
    assert reconstructed.physicochemical_properties.molecular_weight_da == 1234.56
    assert reconstructed.alignment.num_substitutions == 1


def test_missing_data_semantics_never_substituted_with_zero():
    """Verifies that missing evaluation values are represented as None, never 0.0."""
    eval_empty = CandidateSequenceEvaluation(
        evaluation_id="eval_inv",
        candidate_id="cand_inv",
        sequence="",
        sequence_length=0,
        validation_status="invalid",
        validation_errors=["Sequence is empty"],
    )

    assert eval_empty.alignment is None
    assert eval_empty.physicochemical_properties is None
    assert eval_empty.reference_sequence is None
