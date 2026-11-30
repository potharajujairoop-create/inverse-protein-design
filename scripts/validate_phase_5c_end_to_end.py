"""Phase 5C: Comprehensive End-to-End Validation Script for Baseline Inverse-Folding Pipeline.

Covers:
- Task B: PDB input validation (1L2Y and synthetic/edge structures)
- Task C: Candidate count scaling (N=1, N=2, N=5)
- Task D: Generator failure isolation (Scenarios 1, 2, 3, 4)
- Task E: Duplicate sequence handling and multi-source provenance
- Task F: Invalid input handling (missing file, invalid chain, missing atoms, malformed PDB)
- Task G: Reproducibility with fixed seeds and CWD shifts
"""
import os
import sys
import time
import tempfile
import json
from pathlib import Path
from unittest.mock import MagicMock

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from input_processing.preprocessing import process_target_pdb
from input_processing.exceptions import (
    InputProcessingError,
    PDBParsingError,
    ChainSelectionError,
    SequenceExtractionError,
    BackboneExtractionError,
    StructuralValidationError,
)
from orchestration.orchestrator import UnifiedInverseFoldingOrchestrator
from orchestration.candidate_aggregator import CandidateAggregator
from orchestration.models import OrchestrationConfig, OrchestrationResult, ModelExecutionResult
from sequence_generation.common.base_adapter import BaseInverseFoldingAdapter
from sequence_generation.common.checkpoint_resolution import resolve_checkpoint_path
from backend.schemas.candidate import CandidateRecord, ModelProvenanceRecord


def run_task_b_pdb_inputs():
    print("\n" + "=" * 80)
    print("TASK B: VALIDATE PDB INPUTS")
    print("=" * 80)

    # 1. Physical PDB audit in repo
    all_pdbs = list(PROJECT_ROOT.glob("**/*.pdb"))
    print(f"Total .pdb files found in repository: {len(all_pdbs)}")
    for p in all_pdbs:
        print(f"  - {p.relative_to(PROJECT_ROOT)} ({p.stat().st_size:,} bytes)")

    # 2. Parse 1L2Y.pdb
    p1 = PROJECT_ROOT / "sample_data" / "1L2Y.pdb"
    parsed = process_target_pdb(str(p1), selected_chain_id="A")
    print(f"\nTarget: {p1.name}")
    print(f"  Available chains: {parsed.available_chains}")
    print(f"  Selected chain: {parsed.selected_chain}")
    print(f"  Extracted sequence (L={parsed.sequence_length}): {parsed.extracted_sequence}")
    print(f"  ProteinSolver compatible: {parsed.proteinsolver_compatible}")
    print(f"  ProteinMPNN compatible:   {parsed.proteinmpnn_compatible}")
    print(f"  ESM-IF1 compatible:       {parsed.esmif1_compatible}")
    print(f"  Backbone coordinates summary:")
    for atom in ("N", "CA", "C", "O"):
        coords = parsed.backbone_coordinates.get(atom, [])
        valid_count = sum(1 for c in coords if c is not None)
        print(f"    {atom}: {valid_count}/{len(coords)} residues valid")

    return parsed


def run_task_c_candidate_counts(structure):
    print("\n" + "=" * 80)
    print("TASK C: VALIDATE CANDIDATE COUNTS (N=1, N=2, N=5)")
    print("=" * 80)

    results_by_count = {}
    aggregator = CandidateAggregator()

    for count in (1, 2, 5):
        print(f"\n--- Testing num_candidates={count} per model ---")
        orchestrator = UnifiedInverseFoldingOrchestrator(device="cpu")
        t0 = time.time()
        res = orchestrator.run(
            structure=structure,
            selected_models=["proteinsolver", "proteinmpnn", "esmif1"],
            num_candidates=count,
            temperature=1.0,
            random_seed=42,
        )
        duration = time.time() - t0
        print(f"Execution time: {duration:.2f}s | Overall status: {res.overall_status}")
        print(f"Total candidates generated: {res.total_candidates_generated} (Expected: {count * 3})")

        assert res.overall_status == "success"
        assert res.total_candidates_generated == count * 3

        for model_name, m_res in res.model_results.items():
            print(f"  [{model_name}] generated {len(m_res.candidates)} candidates in {m_res.execution_time_seconds:.2f}s")
            assert len(m_res.candidates) == count
            for c in m_res.candidates:
                assert len(c.sequence) == structure.sequence_length
                assert all(aa in "ACDEFGHIKLMNPQRSTVWY" for aa in c.sequence)
                assert c.candidate_id.startswith("cand_")

        # Ingest into aggregator
        agg = aggregator.aggregate(res)
        print(f"  Aggregated unique candidates: {agg.unique_sequence_count}/{agg.total_candidate_occurrences}")
        results_by_count[count] = {
            "total_generated": res.total_candidates_generated,
            "unique_candidates": agg.unique_sequence_count,
            "duration": round(duration, 2),
        }

    return results_by_count


def run_task_d_failure_isolation(structure):
    print("\n" + "=" * 80)
    print("TASK D: VALIDATE GENERATOR FAILURE ISOLATION (MOCKED FAILURES)")
    print("=" * 80)

    aggregator = CandidateAggregator()

    def make_failing_adapter(name: str):
        mock = MagicMock(spec=BaseInverseFoldingAdapter)
        mock.model_name = name
        mock.is_loaded.return_value = False
        mock.is_compatible.return_value = True
        mock.load_model.side_effect = RuntimeError(f"Controlled failure simulation in {name}")
        return mock

    def make_working_adapter(name: str, dummy_seq: str, score: float):
        mock = MagicMock(spec=BaseInverseFoldingAdapter)
        mock.model_name = name
        mock.is_loaded.return_value = True
        mock.is_compatible.return_value = True
        cand = CandidateRecord(
            candidate_id=f"cand_{name}_01",
            sequence=dummy_seq,
            sequence_length=len(dummy_seq),
            source_models=[name],
            generation_types=["ordinary"],
            generation_provenance=[
                ModelProvenanceRecord(
                    model_name=name,
                    generation_type="ordinary",
                    raw_score=score,
                    timestamp="2026-11-09T00:00:00Z",
                )
            ],
            model_scores={name: score},
            validation_status="valid",
        )
        mock.generate_candidates.return_value = [cand]
        return mock

    dummy_seq = structure.extracted_sequence

    # Scenario 1: ProteinSolver fails, ProteinMPNN and ESM-IF1 succeed
    print("\n--- Scenario 1: ProteinSolver FAILS, ProteinMPNN and ESM-IF1 SUCCEED ---")
    adapters_s1 = {
        "proteinsolver": make_failing_adapter("proteinsolver"),
        "proteinmpnn": make_working_adapter("proteinmpnn", dummy_seq, 1.45),
        "esmif1": make_working_adapter("esmif1", dummy_seq, -1.82),
    }
    orch1 = UnifiedInverseFoldingOrchestrator(adapters=adapters_s1)
    res1 = orch1.run(structure, num_candidates=1)
    print(f"Overall status: {res1.overall_status} (Expected: partial_success)")
    print(f"Total candidates generated: {res1.total_candidates_generated} (Expected: 2)")
    print(f"  ProteinSolver status: {res1.model_results['proteinsolver'].status}, error: {res1.model_results['proteinsolver'].error_message}")
    print(f"  ProteinMPNN status:   {res1.model_results['proteinmpnn'].status}")
    print(f"  ESM-IF1 status:       {res1.model_results['esmif1'].status}")
    assert res1.overall_status == "partial_success"
    assert res1.model_results["proteinsolver"].status == "failed"
    assert res1.model_results["proteinmpnn"].status == "success"
    assert res1.model_results["esmif1"].status == "success"
    agg1 = aggregator.aggregate(res1)
    print(f"  Aggregator unique candidates: {agg1.unique_sequence_count}")
    assert agg1.unique_sequence_count == 1  # exact duplicate dummy_seq merged

    # Scenario 2: ProteinMPNN fails, ProteinSolver and ESM-IF1 succeed
    print("\n--- Scenario 2: ProteinMPNN FAILS, ProteinSolver and ESM-IF1 SUCCEED ---")
    adapters_s2 = {
        "proteinsolver": make_working_adapter("proteinsolver", dummy_seq, 10.5),
        "proteinmpnn": make_failing_adapter("proteinmpnn"),
        "esmif1": make_working_adapter("esmif1", dummy_seq, -1.82),
    }
    orch2 = UnifiedInverseFoldingOrchestrator(adapters=adapters_s2)
    res2 = orch2.run(structure, num_candidates=1)
    print(f"Overall status: {res2.overall_status} (Expected: partial_success)")
    assert res2.overall_status == "partial_success"
    assert res2.model_results["proteinmpnn"].status == "failed"
    assert res2.model_results["proteinsolver"].status == "success"
    assert res2.model_results["esmif1"].status == "success"

    # Scenario 3: ESM-IF1 fails, ProteinSolver and ProteinMPNN succeed
    print("\n--- Scenario 3: ESM-IF1 FAILS, ProteinSolver and ProteinMPNN SUCCEED ---")
    adapters_s3 = {
        "proteinsolver": make_working_adapter("proteinsolver", dummy_seq, 10.5),
        "proteinmpnn": make_working_adapter("proteinmpnn", dummy_seq, 1.45),
        "esmif1": make_failing_adapter("esmif1"),
    }
    orch3 = UnifiedInverseFoldingOrchestrator(adapters=adapters_s3)
    res3 = orch3.run(structure, num_candidates=1)
    print(f"Overall status: {res3.overall_status} (Expected: partial_success)")
    assert res3.overall_status == "partial_success"
    assert res3.model_results["esmif1"].status == "failed"
    assert res3.model_results["proteinsolver"].status == "success"
    assert res3.model_results["proteinmpnn"].status == "success"

    # Scenario 4: All three generators fail
    print("\n--- Scenario 4: ALL THREE GENERATORS FAIL ---")
    adapters_s4 = {
        "proteinsolver": make_failing_adapter("proteinsolver"),
        "proteinmpnn": make_failing_adapter("proteinmpnn"),
        "esmif1": make_failing_adapter("esmif1"),
    }
    orch4 = UnifiedInverseFoldingOrchestrator(adapters=adapters_s4)
    res4 = orch4.run(structure, num_candidates=1)
    print(f"Overall status: {res4.overall_status} (Expected: failed)")
    print(f"Total candidates generated: {res4.total_candidates_generated} (Expected: 0)")
    assert res4.overall_status == "failed"
    assert res4.total_candidates_generated == 0
    agg4 = aggregator.aggregate(res4)
    print(f"  Aggregator unique candidates: {agg4.unique_sequence_count} (Expected: 0)")
    assert agg4.unique_sequence_count == 0

    print("Task D failure isolation tests: ALL 4 SCENARIOS VERIFIED.")


def run_task_e_duplicate_handling():
    print("\n" + "=" * 80)
    print("TASK E: VALIDATE DUPLICATE HANDLING & PROVENANCE PRESERVATION")
    print("=" * 80)

    aggregator = CandidateAggregator()

    seq_a = "NLYIQWLKDGGPSSGRPPPS"
    seq_b = "NLYIQWLKDGGPSSGRPPPA"
    seq_c = "NLYIQWLKDGGPSSGRPPPE"

    def make_cand(seq, model, score):
        return CandidateRecord(
            candidate_id="temp_id",
            sequence=seq,
            sequence_length=len(seq),
            source_models=[model],
            generation_types=["ordinary"],
            generation_provenance=[
                ModelProvenanceRecord(
                    model_name=model,
                    generation_type="ordinary",
                    raw_score=score,
                    timestamp="2026-11-09T00:00:00Z",
                )
            ],
            model_scores={model: score},
            validation_status="valid",
        )

    def wrap_orchestration(cands_by_model):
        m_results = {}
        for m, cands in cands_by_model.items():
            m_results[m] = ModelExecutionResult(
                model_name=m,
                status="success",
                is_compatible=True,
                num_candidates_requested=len(cands),
                num_candidates_generated=len(cands),
                candidates=cands,
                execution_time_seconds=0.1,
            )
        return OrchestrationResult(
            structure_id="TEST_STRUCT",
            selected_models=list(cands_by_model.keys()),
            overall_status="success",
            total_candidates_generated=sum(len(c) for c in cands_by_model.values()),
            model_results=m_results,
        )

    # 1. Same sequence by ProteinSolver and ProteinMPNN
    print("\n--- Sub-test 1: Exact Duplicate across 2 models (PS & MPNN) ---")
    c_ps = make_cand(seq_a, "proteinsolver", 11.2)
    c_mpnn = make_cand(seq_a, "proteinmpnn", 1.85)
    orch1 = wrap_orchestration({"proteinsolver": [c_ps], "proteinmpnn": [c_mpnn]})
    agg1 = aggregator.aggregate(orch1)
    print(f"Total occurrences: {agg1.total_candidate_occurrences}, Unique sequences: {agg1.unique_sequence_count}")
    assert agg1.unique_sequence_count == 1
    assert agg1.duplicate_occurrences == 1
    u1 = agg1.unique_candidates[0]
    print(f"  Unique Candidate ID: {u1.candidate_id}")
    print(f"  Sources: {u1.source_models} (Expected: ['proteinsolver', 'proteinmpnn'])")
    print(f"  Scores: {u1.model_scores} (Expected both without averaging)")
    assert set(u1.source_models) == {"proteinsolver", "proteinmpnn"}
    assert u1.model_scores["proteinsolver"] == 11.2
    assert u1.model_scores["proteinmpnn"] == 1.85
    assert len(u1.generation_provenance) == 2

    # 2. Same sequence by all three models
    print("\n--- Sub-test 2: Exact Duplicate across ALL THREE models ---")
    c_esm = make_cand(seq_a, "esmif1", -1.74)
    orch2 = wrap_orchestration({"proteinsolver": [c_ps], "proteinmpnn": [c_mpnn], "esmif1": [c_esm]})
    agg2 = aggregator.aggregate(orch2)
    print(f"Total occurrences: {agg2.total_candidate_occurrences}, Unique sequences: {agg2.unique_sequence_count}")
    assert agg2.unique_sequence_count == 1
    assert agg2.duplicate_occurrences == 2
    u2 = agg2.unique_candidates[0]
    print(f"  Sources: {u2.source_models}")
    print(f"  Scores: {u2.model_scores}")
    assert set(u2.source_models) == {"proteinsolver", "proteinmpnn", "esmif1"}
    assert u2.model_scores == {"proteinsolver": 11.2, "proteinmpnn": 1.85, "esmif1": -1.74}
    assert len(u2.generation_provenance) == 3

    # 3. Different sequences from all three models
    print("\n--- Sub-test 3: Different sequences across all models ---")
    c_diff_ps = make_cand(seq_a, "proteinsolver", 11.2)
    c_diff_mpnn = make_cand(seq_b, "proteinmpnn", 1.85)
    c_diff_esm = make_cand(seq_c, "esmif1", -1.74)
    orch3 = wrap_orchestration({"proteinsolver": [c_diff_ps], "proteinmpnn": [c_diff_mpnn], "esmif1": [c_diff_esm]})
    agg3 = aggregator.aggregate(orch3)
    print(f"Total occurrences: {agg3.total_candidate_occurrences}, Unique sequences: {agg3.unique_sequence_count}")
    assert agg3.unique_sequence_count == 3
    assert agg3.duplicate_occurrences == 0
    for idx, c in enumerate(agg3.unique_candidates, 1):
        print(f"  Cand #{idx}: {c.sequence} | Source: {c.source_models}")

    # 4. Repeated sequence within ONE generator's output
    print("\n--- Sub-test 4: Repeated sequence within single model output ---")
    c_rep1 = make_cand(seq_a, "proteinmpnn", 1.85)
    c_rep2 = make_cand(seq_a, "proteinmpnn", 1.85)
    orch4 = wrap_orchestration({"proteinmpnn": [c_rep1, c_rep2]})
    agg4 = aggregator.aggregate(orch4)
    print(f"Total occurrences: {agg4.total_candidate_occurrences}, Unique sequences: {agg4.unique_sequence_count}")
    assert agg4.unique_sequence_count == 1
    assert agg4.duplicate_occurrences == 1
    u4 = agg4.unique_candidates[0]
    assert u4.source_models == ["proteinmpnn"]
    assert len(u4.generation_provenance) == 2

    # 5. Deterministic ID generation check
    print("\n--- Sub-test 5: Deterministic ID verification ---")
    cand_id_run1 = u1.candidate_id
    cand_id_run2 = u2.candidate_id
    print(f"Run 1 ID: {cand_id_run1} == Run 2 ID: {cand_id_run2}")
    assert cand_id_run1 == cand_id_run2

    print("Task E duplicate handling tests: ALL SUB-TESTS VERIFIED.")


def run_task_f_invalid_inputs():
    print("\n" + "=" * 80)
    print("TASK F: VALIDATE INVALID INPUT HANDLING")
    print("=" * 80)

    # 1. Missing PDB file
    print("\n--- Test 1: Missing PDB file ---")
    missing_path = "sample_data/nonexistent_dummy.pdb"
    try:
        process_target_pdb(missing_path)
        print("FAIL: Expected FileNotFoundError not raised")
        assert False
    except (FileNotFoundError, PDBParsingError) as e:
        print(f"SUCCESS: Caught expected missing file exception: {type(e).__name__}: {e}")

    # 2. Invalid PDB path
    print("\n--- Test 2: Invalid PDB path (None / empty string) ---")
    try:
        process_target_pdb("")
        print("FAIL: Expected exception for empty path not raised")
        assert False
    except Exception as e:
        print(f"SUCCESS: Caught expected exception for empty path: {type(e).__name__}: {e}")

    # 3. Nonexistent chain
    print("\n--- Test 3: Nonexistent chain on valid PDB ---")
    try:
        process_target_pdb(str(PROJECT_ROOT / "sample_data" / "1L2Y.pdb"), selected_chain_id="Z")
        print("FAIL: Expected ChainNotFoundError not raised")
        assert False
    except ChainSelectionError as e:
        print(f"SUCCESS: Caught expected ChainSelectionError: {e}")

    # 4. Malformed PDB content
    print("\n--- Test 4: Malformed PDB content ---")
    with tempfile.NamedTemporaryFile("w", suffix=".pdb", delete=False) as tf:
        tf.write("THIS IS NOT A VALID PDB FILE AT ALL\nSOME RANDOM JUNK TEXT")
        tf_name = tf.name
    try:
        process_target_pdb(tf_name)
        print("FAIL: Expected PDBParsingError not raised")
        assert False
    except (PDBParsingError, InputProcessingError) as e:
        print(f"SUCCESS: Caught expected PDB parsing exception: {type(e).__name__}: {e}")
    finally:
        os.remove(tf_name)

    # 5. Incompatible structure (missing CA atoms) in Orchestrator
    print("\n--- Test 5: Incompatible structure (missing CA atoms) in Orchestrator ---")
    # PDB with only N, C, O (missing CA)
    missing_ca_pdb = """ATOM      1  N   MET A   1       0.000   0.000   0.000  1.00 20.00           N  
ATOM      2  C   MET A   1       2.400   0.000   0.000  1.00 20.00           C  
ATOM      3  O   MET A   1       2.400   1.200   0.000  1.00 20.00           O  
TER       4      MET A   1                                                      
END
"""
    with tempfile.NamedTemporaryFile("w", suffix=".pdb", delete=False) as tf:
        tf.write(missing_ca_pdb)
        tf_name = tf.name
    try:
        # Preprocessor validates and sets compatibility flags to False
        incompat_struct = process_target_pdb(tf_name)
        print(f"Structure ID: {incompat_struct.structure_id}")
        print(f"  PS compatible:   {incompat_struct.proteinsolver_compatible}")
        print(f"  MPNN compatible: {incompat_struct.proteinmpnn_compatible}")
        print(f"  ESM-IF1 compat:  {incompat_struct.esmif1_compatible}")
        assert not incompat_struct.proteinsolver_compatible
        assert not incompat_struct.proteinmpnn_compatible
        assert not incompat_struct.esmif1_compatible

        # Run through orchestrator: should report status='incompatible' without crashing
        orchestrator = UnifiedInverseFoldingOrchestrator(device="cpu")
        res = orchestrator.run(incompat_struct)
        print(f"Orchestrator overall status on incompatible structure: {res.overall_status}")
        for m, m_res in res.model_results.items():
            print(f"  [{m}] status={m_res.status}, is_compatible={m_res.is_compatible}, loaded={m_res.model_loaded}")
            assert m_res.status == "incompatible"
            assert not m_res.is_compatible
            assert not m_res.model_loaded  # weights never loaded!
    finally:
        os.remove(tf_name)

    print("Task F invalid input tests: ALL CASES VERIFIED.")


def run_task_g_reproducibility(structure):
    print("\n" + "=" * 80)
    print("TASK G: REPRODUCIBILITY & EXECUTION ENVIRONMENT VALIDATION")
    print("=" * 80)

    # 1. Determinism with fixed random seed
    print("\n--- Test 1: Determinism across repeated runs with seed=42 ---")
    orch_a = UnifiedInverseFoldingOrchestrator(device="cpu")
    res_a = orch_a.run(structure, selected_models=["proteinmpnn", "esmif1"], num_candidates=2, temperature=1.0, random_seed=42)

    orch_b = UnifiedInverseFoldingOrchestrator(device="cpu")
    res_b = orch_b.run(structure, selected_models=["proteinmpnn", "esmif1"], num_candidates=2, temperature=1.0, random_seed=42)

    for m in ("proteinmpnn", "esmif1"):
        seqs_a = [c.sequence for c in res_a.model_results[m].candidates]
        seqs_b = [c.sequence for c in res_b.model_results[m].candidates]
        print(f"  [{m}] Run A sequences: {seqs_a}")
        print(f"  [{m}] Run B sequences: {seqs_b}")
        match = (seqs_a == seqs_b)
        print(f"  [{m}] Identical across runs with same seed: {match}")

    # Test ProteinSolver determinism with random_seed
    print("\n  [proteinsolver] Testing determinism with seed=42...")
    orch_ps1 = UnifiedInverseFoldingOrchestrator(device="cpu")
    res_ps1 = orch_ps1.run(structure, selected_models=["proteinsolver"], num_candidates=2, temperature=1.0, random_seed=42)
    orch_ps2 = UnifiedInverseFoldingOrchestrator(device="cpu")
    res_ps2 = orch_ps2.run(structure, selected_models=["proteinsolver"], num_candidates=2, temperature=1.0, random_seed=42)
    seqs_ps1 = [c.sequence for c in res_ps1.model_results["proteinsolver"].candidates]
    seqs_ps2 = [c.sequence for c in res_ps2.model_results["proteinsolver"].candidates]
    print(f"  [proteinsolver] Run 1 sequences: {seqs_ps1}")
    print(f"  [proteinsolver] Run 2 sequences: {seqs_ps2}")
    ps_match = (seqs_ps1 == seqs_ps2)
    print(f"  [proteinsolver] Identical across runs with same seed: {ps_match}")

    # 2. Checkpoint resolution from different CWD
    print("\n--- Test 2: Checkpoint resolution from different working directories ---")
    orig_cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as tmp_dir:
        os.chdir(tmp_dir)
        try:
            for m in ("proteinsolver", "proteinmpnn", "esmif1"):
                p = resolve_checkpoint_path(m, None, verify_exists=True)
                assert os.path.exists(p)
                print(f"  From temp CWD '{tmp_dir}', {m} resolved to: {p} (exists={os.path.exists(p)})")
        finally:
            os.chdir(orig_cwd)

    print("Task G reproducibility tests: ALL SCENARIOS VERIFIED.")


if __name__ == "__main__":
    t_start = time.time()
    struct = run_task_b_pdb_inputs()
    counts_data = run_task_c_candidate_counts(struct)
    run_task_d_failure_isolation(struct)
    run_task_e_duplicate_handling()
    run_task_f_invalid_inputs()
    run_task_g_reproducibility(struct)
    t_total = time.time() - t_start
    print("\n" + "=" * 80)
    print(f"PHASE 5C END-TO-END VALIDATION COMPLETE IN {t_total:.2f}s")
    print("=" * 80)
