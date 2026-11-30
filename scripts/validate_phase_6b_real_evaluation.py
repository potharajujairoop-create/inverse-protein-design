"""Real CPU validation script for Phase 6B: Candidate Sequence Evaluation & Physicochemical Profiling."""
import sys
import logging
from pathlib import Path

# Ensure workspace root is in sys.path
workspace_root = Path(__file__).resolve().parent.parent
if str(workspace_root) not in sys.path:
    sys.path.insert(0, str(workspace_root))

from input_processing.preprocessing import process_target_pdb
from orchestration.orchestrator import UnifiedInverseFoldingOrchestrator
from orchestration.candidate_aggregator import CandidateAggregator
from sequence_validation.evaluator import CandidateSequenceEvaluator

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("validate_phase_6b")


def main():
    logger.info("=== Starting Phase 6B Real Evaluation Verification ===")
    pdb_path = Path("sample_data/1L2Y.pdb")
    if not pdb_path.exists():
        logger.error("Sample PDB %s not found!", pdb_path)
        sys.exit(1)

    # 1. Process target PDB
    logger.info("Step 1: Processing target PDB: %s (Chain A)", pdb_path)
    processed = process_target_pdb(str(pdb_path), selected_chain_id="A")
    ref_seq = processed.extracted_sequence
    ref_len = processed.sequence_length
    residue_mappings = processed.residue_mappings
    logger.info("Extracted reference sequence (%d residues): %s", ref_len, ref_seq)

    # 2. Run real baseline generator inference
    logger.info("Step 2: Generating candidates via UnifiedInverseFoldingOrchestrator (1 candidate per model, CPU)...")
    orchestrator = UnifiedInverseFoldingOrchestrator(device="cpu")
    orch_result = orchestrator.run(
        structure=processed,
        selected_models=["proteinsolver", "proteinmpnn", "esmif1"],
        num_candidates=1,
        temperature=1.0,
        random_seed=42,
    )
    logger.info("Generation completed: status=%s, total_candidates=%d", orch_result.overall_status, orch_result.total_candidates_generated)

    # 3. Aggregate candidates
    logger.info("Step 3: Aggregating candidates via CandidateAggregator...")
    aggregator = CandidateAggregator()
    agg_result = aggregator.aggregate(orch_result)
    logger.info(
        "Aggregation completed: total_occurrences=%d, unique_sequences=%d",
        agg_result.total_candidate_occurrences,
        agg_result.unique_sequence_count,
    )

    # 4. Perform sequence evaluation & physicochemical profiling
    logger.info("Step 4: Evaluating candidates via CandidateSequenceEvaluator...")
    evaluator = CandidateSequenceEvaluator()
    batch_result = evaluator.evaluate_batch(
        candidates=agg_result.unique_candidates,
        reference_sequence=ref_seq,
        structure_id=processed.structure_id,
        selected_chain="A",
        residue_mappings=residue_mappings,
    )

    logger.info("=== Phase 6B Evaluation Results ===")
    logger.info("Batch ID: %s", batch_result.batch_id)
    logger.info("Total Candidates: %d | Valid: %d | Invalid: %d", batch_result.total_candidates, batch_result.valid_candidates, batch_result.invalid_candidates)
    logger.info("Collection Diversity: %.4f", batch_result.collection_diversity or 0.0)
    logger.info("Mean Identity to Reference: %.2f%%", (batch_result.mean_identity_to_reference or 0.0) * 100.0)
    logger.info("Mean Molecular Weight: %.2f Da", batch_result.mean_molecular_weight or 0.0)
    logger.info("Mean GRAVY: %.3f", batch_result.mean_gravy or 0.0)
    logger.info("Mean Isoelectric Point (pI): %.2f", batch_result.mean_isoelectric_point or 0.0)
    logger.info("Mean Instability Index: %.2f", batch_result.mean_instability_index or 0.0)

    # Inspect each candidate in detail
    for i, eval_rec in enumerate(batch_result.evaluations, 1):
        logger.info("--- Candidate %d: ID=%s ---", i, eval_rec.candidate_id)
        logger.info("  Sequence: %s", eval_rec.sequence)
        logger.info("  Source Models: %s", eval_rec.source_models)
        logger.info("  Model Scores: %s", eval_rec.model_scores)
        logger.info("  Validation Status: %s", eval_rec.validation_status)
        if eval_rec.alignment:
            logger.info("  Identity: %.1f%% | Similarity: %.1f%% | Alignment Score: %.1f",
                        eval_rec.alignment.sequence_identity * 100.0,
                        eval_rec.alignment.sequence_similarity * 100.0,
                        eval_rec.alignment.alignment_score)
            logger.info("  Substitutions (%d): %s",
                        eval_rec.alignment.num_substitutions,
                        [s.code for s in eval_rec.alignment.substitutions[:5]])
        if eval_rec.physicochemical_properties:
            p = eval_rec.physicochemical_properties
            logger.info("  Physicochemical: MW=%.2f Da, GRAVY=%.3f, pI=%.2f, Instability=%.2f",
                        p.molecular_weight_da, p.gravy, p.isoelectric_point, p.instability_index)

    # 5. Programmatic assertions
    assert batch_result.total_candidates == agg_result.unique_sequence_count, "Candidate count mismatch"
    assert batch_result.valid_candidates == batch_result.total_candidates, "Unexpected invalid candidate in baseline output"
    assert len(batch_result.position_wise_frequencies) == ref_len, "Position frequency length mismatch"
    assert batch_result.mean_molecular_weight > 1000.0, "Unreasonable molecular weight"

    # Verify score preservation
    for cand in agg_result.unique_candidates:
        matching_eval = next(e for e in batch_result.evaluations if e.candidate_id == cand.candidate_id)
        for model_name, score in cand.model_scores.items():
            assert matching_eval.model_scores[model_name] == score, f"Model score {model_name} mutated!"

    logger.info("=== Phase 6B Real Evaluation Verification PASSED Successfully ===")


if __name__ == "__main__":
    main()
