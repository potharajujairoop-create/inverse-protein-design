"""Validation and CPU benchmarking script for S4PRED secondary structure predictor.

Executes Phase 6C.2.5 CPU performance and reliability benchmarks:
- Model initialization latency
- Inference runtime across sequence lengths (20, 50, 100, 200 residues)
- Batch inference throughput
- Output sequence length consistency
- Probability normalization (P_C + P_H + P_E == 1.0)
- PSIPRED .horiz confidence computation (0 - 9 integer range)
- P-SEA target backbone comparison on 1L2Y.pdb
- Error handling (empty sequence, non-canonical residues, missing checkpoints)
"""
from __future__ import annotations

import gc
import json
import os
import psutil
import sys
import time
from pathlib import Path

# Ensure IPDP-2 project root is on sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from sequence_generation.s4pred.adapter import S4PREDPredictor
from sequence_generation.s4pred.config import S4PREDConfig
from sequence_generation.s4pred.exceptions import (
    S4PREDCheckpointError,
    S4PREDModelNotLoadedError,
    S4PREDSequenceValidationError,
)
from sequence_generation.s4pred.psea_evaluator import (
    assign_target_psea,
    compare_prediction_to_target,
)


def run_benchmarks() -> dict:
    print("=" * 80)
    print("IPDP-2 Phase 6C.2: S4PRED CPU Performance and Reliability Verification")
    print("=" * 80)

    process = psutil.Process(os.getpid())
    results = {}

    # 1. Error handling before loading
    print("\n--- Test 1: Error handling before model loading ---")
    unloaded_predictor = S4PREDPredictor()
    try:
        unloaded_predictor.predict_sequence("ACDEF")
        raise AssertionError("Should have raised S4PREDModelNotLoadedError")
    except S4PREDModelNotLoadedError as e:
        print(f"PASS: Unloaded predictor correctly raised S4PREDModelNotLoadedError: {e}")
        results["unloaded_error_handling"] = "PASSED"

    # 2. Model initialization and loading benchmark
    print("\n--- Test 2: Model initialization and checkpoint loading benchmark ---")
    mem_before_load = process.memory_info().rss / (1024**2)
    load_start = time.perf_counter()

    predictor = S4PREDPredictor(S4PREDConfig(device="cpu"))
    predictor.load_model()

    load_elapsed_s = time.perf_counter() - load_start
    mem_after_load = process.memory_info().rss / (1024**2)
    load_mem_delta = mem_after_load - mem_before_load

    print(f"Model initialization time: {load_elapsed_s:.3f} s")
    print(f"Process RAM before load: {mem_before_load:.1f} MB, after load: {mem_after_load:.1f} MB (Delta: {load_mem_delta:.1f} MB)")
    print(f"Is loaded: {predictor.is_loaded}")
    assert predictor.is_loaded

    results["initialization"] = {
        "load_time_seconds": round(load_elapsed_s, 3),
        "ram_before_mb": round(mem_before_load, 1),
        "ram_after_mb": round(mem_after_load, 1),
        "ram_delta_mb": round(load_mem_delta, 1),
    }

    # 3. Controlled sequence length benchmarks
    print("\n--- Test 3: Inference latency across sequence lengths ---")
    test_sequences = {
        "len_20 (1L2Y native)": "NLYIQWLKDGGPSSGRPPPS",
        "len_50 (Designed helical)": "EAAAKEAAAKEAAAKEAAAKEAAAKEAAAKEAAAKEAAAKEAAAKEAAAK",
        "len_100 (Designed mixed)": "NLYIQWLKDGGPSSGRPPPS" * 5,
        "len_200 (Long candidate)": "EAAAKEAAAKEAAAKEAAAK" * 10,
    }

    seq_benchmarks = {}
    for name, seq in test_sequences.items():
        # Warmup
        _ = predictor.predict_sequence(seq, candidate_id="warmup")

        # Timed inference (3 runs averaged)
        timings = []
        for run_idx in range(3):
            t0 = time.perf_counter()
            pred = predictor.predict_sequence(seq, candidate_id=f"bench_{name}_{run_idx}")
            timings.append((time.perf_counter() - t0) * 1000.0)

        mean_ms = sum(timings) / len(timings)
        seq_len = len(seq)

        # Validate outputs
        assert len(pred.predicted_states) == seq_len, f"Length mismatch: {len(pred.predicted_states)} vs {seq_len}"
        assert len(pred.residue_predictions) == seq_len
        assert (pred.helix_percentage + pred.strand_percentage + pred.coil_percentage) == pytest_approx(100.0, 0.5)

        # Probability validation across all residues
        for r in pred.residue_predictions:
            p_sum = r.prob_coil + r.prob_helix + r.prob_strand
            assert 0.999 <= p_sum <= 1.001, f"Prob sum out of bounds at res {r.index}: {p_sum}"
            assert 0 <= r.confidence <= 9, f"Confidence out of range: {r.confidence}"

        print(f"Sequence {name} (L={seq_len}): mean latency = {mean_ms:.2f} ms | SSE={pred.predicted_states[:20]}... | Conf={pred.mean_confidence:.1f} | H%={pred.helix_percentage:.1f} C%={pred.coil_percentage:.1f} E%={pred.strand_percentage:.1f}")
        seq_benchmarks[name] = {
            "length": seq_len,
            "mean_latency_ms": round(mean_ms, 2),
            "predicted_sse": pred.predicted_states,
            "helix_pct": pred.helix_percentage,
            "strand_pct": pred.strand_percentage,
            "coil_pct": pred.coil_percentage,
            "mean_confidence": pred.mean_confidence,
        }

    results["sequence_benchmarks"] = seq_benchmarks

    # 4. Batch inference benchmark
    print("\n--- Test 4: Batch inference throughput (5 candidates) ---")
    batch_seqs = [
        {"candidate_id": f"cand_batch_{i}", "sequence": "NLYIQWLKDGGPSSGRPPPS", "source_models": ["proteinmpnn"]}
        for i in range(5)
    ]
    t_batch_start = time.perf_counter()
    batch_result = predictor.predict_batch(batch_seqs)
    batch_elapsed_ms = (time.perf_counter() - t_batch_start) * 1000.0

    print(f"Batch evaluated: {batch_result.total_candidates} candidates in {batch_elapsed_ms:.2f} ms ({batch_elapsed_ms / 5.0:.2f} ms/seq)")
    print(f"Batch success count: {batch_result.successful_predictions}, failures: {batch_result.failed_predictions}")
    print(f"Batch mean confidence: {batch_result.mean_batch_confidence}")
    assert batch_result.successful_predictions == 5
    assert batch_result.failed_predictions == 0

    results["batch_benchmark"] = {
        "candidate_count": batch_result.total_candidates,
        "total_elapsed_ms": round(batch_elapsed_ms, 2),
        "per_sequence_ms": round(batch_elapsed_ms / 5.0, 2),
        "mean_batch_confidence": batch_result.mean_batch_confidence,
    }

    # 5. Target P-SEA structural comparison benchmark on 1L2Y
    print("\n--- Test 5: P-SEA structural comparison on sample_data/1L2Y.pdb ---")
    pdb_path = Path("sample_data/1L2Y.pdb")
    if pdb_path.exists():
        assigned_sse, is_resolved, res_ids = assign_target_psea(pdb_path, chain_id="A")
        cand_seq = "NLYIQWLKDGGPSSGRPPPS"
        cand_pred = predictor.predict_sequence(cand_seq, candidate_id="1L2Y_eval")

        comparison = compare_prediction_to_target(
            predicted_sse=cand_pred.predicted_states,
            target_assigned_sse=assigned_sse,
            is_resolved=is_resolved,
            structure_id="1L2Y",
            chain_id="A",
        )

        print(f"Target P-SEA SSE:     {assigned_sse}")
        print(f"Candidate S4PRED SSE: {cand_pred.predicted_states}")
        print(f"Q3 Target Agreement:  {comparison.q3_target_agreement}%")
        print(f"Comparable residues:  {comparison.comparable_residues}/{len(cand_seq)}")
        print(f"Confusion Matrix:     {comparison.confusion_matrix}")
        print(f"Class F1-scores:      {comparison.class_f1}")

        results["psea_comparison"] = {
            "target_sse": assigned_sse,
            "candidate_sse": cand_pred.predicted_states,
            "q3_target_agreement": comparison.q3_target_agreement,
            "comparable_residues": comparison.comparable_residues,
            "unresolved_residues": comparison.unresolved_residues,
            "confusion_matrix": comparison.confusion_matrix,
            "class_f1": comparison.class_f1,
        }

    # 6. Negative and defensive boundary tests
    print("\n--- Test 6: Defensive boundary and error handling tests ---")
    # Empty sequence
    try:
        predictor.predict_sequence("")
        raise AssertionError("Empty sequence should fail")
    except S4PREDSequenceValidationError as e:
        print(f"PASS: Empty sequence rejected: {e}")

    # Whitespace sequence
    try:
        predictor.predict_sequence("   \n\t  ")
        raise AssertionError("Whitespace sequence should fail")
    except S4PREDSequenceValidationError as e:
        print(f"PASS: Whitespace sequence rejected: {e}")

    # Non-canonical amino acid
    try:
        predictor.predict_sequence("ACDXEF")
        raise AssertionError("Non-canonical residue should fail")
    except S4PREDSequenceValidationError as e:
        print(f"PASS: Non-canonical 'X' rejected: {e}")

    # Corrupted / missing checkpoint directory
    try:
        p_invalid = S4PREDPredictor()
        p_invalid.load_model(checkpoint_dir="nonexistent/directory")
        raise AssertionError("Missing checkpoint directory should fail")
    except S4PREDCheckpointError as e:
        print(f"PASS: Missing checkpoint directory rejected: {e}")

    results["defensive_tests"] = "ALL_PASSED"

    print("\n" + "=" * 80)
    print("ALL S4PRED CPU BENCHMARKS AND VALIDATIONS COMPLETED SUCCESSFULLY")
    print("=" * 80)

    out_file = Path("docs/s4pred_cpu_benchmark_results.json")
    with open(out_file, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)
    print(f"Benchmark results written to: {out_file}")

    return results


def pytest_approx(val, tol):
    class Approx:
        def __eq__(self, other):
            return abs(val - other) <= tol
    return Approx()


if __name__ == "__main__":
    run_benchmarks()
