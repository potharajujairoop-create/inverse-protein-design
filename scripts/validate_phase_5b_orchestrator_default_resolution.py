"""Phase 5B: Verification of Unified Inverse-Folding Orchestrator Default Checkpoint Resolution.

Target: sample_data/1L2Y.pdb (Chain A, 20 residues)
Execution: Default orchestrator instantiation (no explicit checkpoint paths passed)
Models: ProteinSolver, ProteinMPNN, ESM-IF1
"""
import os
import sys
import time
from pathlib import Path

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from input_processing.preprocessing import process_target_pdb
from orchestration.orchestrator import UnifiedInverseFoldingOrchestrator
from orchestration.candidate_aggregator import CandidateAggregator


def main():
    print("=" * 80)
    print("PHASE 5B: ORCHESTRATOR DEFAULT CHECKPOINT RESOLUTION VALIDATION")
    print("=" * 80)

    pdb_path = PROJECT_ROOT / "sample_data" / "1L2Y.pdb"
    assert pdb_path.exists(), f"Benchmark PDB not found at {pdb_path}"

    # 1. Process target structure
    print("\n--- Step 1: Processing Target Structure 1L2Y (Chain A) ---")
    t0 = time.time()
    parsed_struct = process_target_pdb(str(pdb_path), selected_chain_id="A")
    t_pdb = time.time() - t0
    print(f"PDB Parsed in {t_pdb:.3f}s. Structure ID: {parsed_struct.structure_id}, Length: {parsed_struct.sequence_length}")
    print(f"Native sequence: {parsed_struct.extracted_sequence}")
    print(f"Compatibility: PS={parsed_struct.proteinsolver_compatible}, MPNN={parsed_struct.proteinmpnn_compatible}, ESM={parsed_struct.esmif1_compatible}")

    # 2. Instantiate default orchestrator (ZERO explicit configs or paths)
    print("\n--- Step 2: Instantiating Default Orchestrator (device='cpu') ---")
    orchestrator = UnifiedInverseFoldingOrchestrator(device="cpu")
    print("Orchestrator instantiated successfully.")

    # Verify checkpoint paths before run
    for m in ("proteinsolver", "proteinmpnn", "esmif1"):
        adapter = orchestrator.get_adapter(m)
        resolved_path = getattr(adapter.config, "checkpoint_path", None)
        print(f"  Model '{m}' resolved checkpoint: {resolved_path}")
        assert resolved_path is not None and os.path.exists(resolved_path), f"Checkpoint missing for {m}: {resolved_path}"

    # 3. Execute multi-model inverse folding
    print("\n--- Step 3: Executing Multi-Model Inverse Folding (2 candidates/model) ---")
    t0 = time.time()
    result = orchestrator.run(
        structure=parsed_struct,
        selected_models=["proteinsolver", "proteinmpnn", "esmif1"],
        num_candidates=2,
        temperature=1.0,
        random_seed=42,
    )
    t_run = time.time() - t0
    print(f"Orchestration completed in {t_run:.2f}s.")
    print(f"Overall Status: {result.overall_status}")
    print(f"Total Candidates Generated: {result.total_candidates_generated}")

    assert result.overall_status == "success", f"Expected 'success', got '{result.overall_status}'"
    assert result.total_candidates_generated == 6, f"Expected 6 candidates, got {result.total_candidates_generated}"

    all_raw_candidates = []
    for model_name, m_res in result.model_results.items():
        print(f"\n  [{model_name.upper()}] Status: {m_res.status}, Generated: {m_res.num_candidates_generated}, Time: {m_res.execution_time_seconds:.2f}s")
        assert m_res.status == "success", f"Model {model_name} failed: {m_res.error_message}"
        assert len(m_res.candidates) == 2
        for idx, cand in enumerate(m_res.candidates, start=1):
            print(f"    Candidate #{idx}: {cand.sequence} | Scores: {cand.model_scores}")
            assert len(cand.sequence) == parsed_struct.sequence_length
            all_raw_candidates.append(cand)

    # 4. Ingest into CandidateAggregator
    print("\n--- Step 4: Aggregation and Exact Deduplication ---")
    aggregator = CandidateAggregator()
    agg_result = aggregator.aggregate(result)
    print(f"Aggregated Unique Candidates: {len(agg_result.unique_candidates)}")
    print(f"Total Occurrences: {agg_result.total_candidate_occurrences}")
    print(f"Unique Sequence Count: {agg_result.unique_sequence_count}")
    print(f"Duplicate Occurrences: {agg_result.duplicate_occurrences}")
    print(f"Models Contributing: {agg_result.statistics.models_contributing}")

    for idx, cand in enumerate(agg_result.unique_candidates, start=1):
        print(f"  Candidate #{idx} [{cand.candidate_id}]: {cand.sequence} | Sources: {cand.source_models} | Scores: {cand.model_scores}")

    print("\n" + "=" * 80)
    print("PHASE 5B VALIDATION SUCCESSFUL: All three baseline models auto-resolved checkpoints and executed correctly.")
    print("=" * 80)


if __name__ == "__main__":
    main()
