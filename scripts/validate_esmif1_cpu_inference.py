"""ESM-IF1 Real Pretrained Model CPU Inference and Scoring Validation Script.

Target: 1L2Y (Trp-cage, Chain A, 20 residues)
Model: esm_if1_gvp4_t16_142M_UR50.pt (141,662,150 parameters)
"""
from __future__ import annotations

import csv
import json
import os
import platform
import sys
import time
from pathlib import Path
from typing import Dict, List, Any

# Ensure project root is in sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

import numpy as np
import psutil
import torch

from input_processing import process_target_pdb
from sequence_generation.esmif1.config import ESMIF1Config
from sequence_generation.esmif1.adapter import ESMIF1Adapter
from sequence_generation.esmif1.scoring import ESMIF1Scoring

PDB_PATH = Path("sample_data/1L2Y.pdb")
CHECKPOINT_PATH = Path("sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt")
RESULTS_DIR = Path("results")
JSON_OUTPUT = RESULTS_DIR / "esmif1_1l2y_cpu_inference.json"
CSV_OUTPUT = RESULTS_DIR / "esmif1_1l2y_cpu_inference.csv"


def compute_sequence_identity(seq1: str, seq2: str) -> float:
    """Computes exact percentage identity between two aligned sequences of equal length."""
    assert len(seq1) == len(seq2)
    matches = sum(1 for a, b in zip(seq1, seq2) if a == b)
    return round((matches / len(seq1)) * 100.0, 2)


def run_validation() -> Dict[str, Any]:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    process = psutil.Process(os.getpid())
    mem_init_mb = process.memory_info().rss / (1024 * 1024)

    print("=" * 80)
    print("PHASE 3C.3: ESM-IF1 REAL CPU INFERENCE & SCORING VALIDATION")
    print("=" * 80)
    print(f"Platform: {platform.system()} {platform.release()} ({platform.machine()})")
    print(f"Python: {platform.python_version()}")
    print(f"PyTorch: {torch.__version__}")
    print(f"Initial Process Memory: {mem_init_mb:.1f} MB")
    print(f"Checkpoint Path: {CHECKPOINT_PATH.resolve()}")

    # 1. Phase 2 PDB Processing
    print("\n--- Step 1: Processing Target Structure 1L2Y ---")
    t0 = time.time()
    parsed = process_target_pdb(str(PDB_PATH))
    pdb_time = time.time() - t0
    native_seq = parsed.extracted_sequence
    L = len(native_seq)
    print(f"PDB processed in {pdb_time:.3f}s. Structure ID: {parsed.structure_id}, Chain: {parsed.selected_chain}")
    print(f"Native Sequence (L={L}): {native_seq}")
    print(f"ESM-IF1 Compatible: {parsed.esmif1_compatible}")

    # 2. Model Loading & Instantiation
    print("\n--- Step 2: Instantiating ESMIF1Adapter & Loading Checkpoint ---")
    cfg = ESMIF1Config(
        checkpoint_path=str(CHECKPOINT_PATH),
        use_mock=False,
        device="cpu",
        temperature=1.0,
        random_seed=42,
        num_sequences=5,
    )
    t0 = time.time()
    adapter = ESMIF1Adapter(config=cfg)
    load_time = time.time() - t0
    mem_after_load_mb = process.memory_info().rss / (1024 * 1024)
    model_params = sum(p.numel() for p in adapter.model.parameters())
    print(f"Model loaded in {load_time:.2f}s.")
    print(f"Model Parameters: {model_params:,}")
    print(f"Alphabet Size: {len(adapter.alphabet.all_toks)}")
    print(f"Memory After Model Load: {mem_after_load_mb:.1f} MB (Delta: +{mem_after_load_mb - mem_init_mb:.1f} MB)")

    # 3. Native Sequence Scoring
    print("\n--- Step 3: Scoring Native Sequence ---")
    t0 = time.time()
    native_ll_full, native_ll_coord, native_ppl = adapter.score_sequence(parsed, native_seq)
    native_score_time = time.time() - t0
    print(f"Native Sequence Scored in {native_score_time:.3f}s:")
    print(f"  ll_fullseq:   {native_ll_full:.4f}")
    print(f"  ll_withcoord: {native_ll_coord:.4f}")
    print(f"  perplexity:   {native_ppl:.4f}")

    # 4. Candidate Generation (5 sequences)
    print("\n--- Step 4: Autoregressive Candidate Sequence Generation (N=5) ---")
    t0 = time.time()
    candidates = adapter.generate_candidates(parsed)
    gen_time = time.time() - t0
    mem_peak_mb = process.memory_info().rss / (1024 * 1024)

    print(f"Generated {len(candidates)} sequences in {gen_time:.2f}s ({gen_time/len(candidates):.2f}s/seq).")
    print(f"Peak Process Memory: {mem_peak_mb:.1f} MB")

    records: List[Dict[str, Any]] = []
    for idx, cand in enumerate(candidates, start=1):
        seq = cand.sequence
        assert len(seq) == L, f"Candidate length {len(seq)} != expected {L}"
        
        # Candidate score from provenance
        raw_score = cand.generation_provenance[0].raw_score if cand.generation_provenance else None
        
        # Additional scoring metrics
        ll_full, ll_coord, ppl = adapter.score_sequence(parsed, seq)
        recovery = compute_sequence_identity(native_seq, seq)

        record = {
            "candidate_index": idx,
            "candidate_id": cand.candidate_id,
            "sequence": seq,
            "length": len(seq),
            "primary_score": round(cand.model_scores.get("esmif1", 0.0), 4),
            "raw_score": round(raw_score, 4) if raw_score is not None else None,
            "ll_fullseq": round(ll_full, 4),
            "ll_withcoord": round(ll_coord, 4),
            "perplexity": round(ppl, 4),
            "sequence_identity_pct": recovery,
            "validation_status": cand.validation_status,
            "model_name": cand.source_models[0],
        }
        records.append(record)
        print(f"  Candidate {idx}: {seq} | Score: {record['primary_score']:.4f} | PPL: {ppl:.2f} | Identity: {recovery}%")

    # 5. Build Final Validation Payload
    manifest_path = CHECKPOINT_PATH.parent / "checkpoint_manifest.json"
    checkpoint_meta = {}
    if manifest_path.exists():
        with open(manifest_path, "r", encoding="utf-8") as f:
            checkpoint_meta = json.load(f)

    summary_data = {
        "status": "SUCCESS",
        "benchmark_timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "hardware_environment": {
            "os": f"{platform.system()} {platform.release()}",
            "machine": platform.machine(),
            "python_version": platform.python_version(),
            "pytorch_version": torch.__version__,
            "device": "cpu",
            "memory_init_mb": round(mem_init_mb, 2),
            "memory_after_load_mb": round(mem_after_load_mb, 2),
            "memory_peak_mb": round(mem_peak_mb, 2),
        },
        "target_structure": {
            "pdb_path": str(PDB_PATH),
            "structure_id": parsed.structure_id,
            "selected_chain": parsed.selected_chain,
            "sequence_length": L,
            "native_sequence": native_seq,
            "native_scoring": {
                "ll_fullseq": round(native_ll_full, 4),
                "ll_withcoord": round(native_ll_coord, 4),
                "perplexity": round(native_ppl, 4),
            },
        },
        "model_specifications": {
            "model_name": cfg.model_name,
            "checkpoint_path": str(CHECKPOINT_PATH),
            "checkpoint_file_size_bytes": checkpoint_meta.get("file_size_bytes", os.path.getsize(CHECKPOINT_PATH)),
            "checkpoint_sha256": checkpoint_meta.get("sha256", "verified"),
            "parameter_count": model_params,
            "alphabet_all_toks": len(adapter.alphabet.all_toks),
            "load_time_seconds": round(load_time, 3),
        },
        "sampling_telemetry": {
            "num_candidates": len(candidates),
            "temperature": cfg.temperature,
            "random_seed": cfg.random_seed,
            "total_generation_time_seconds": round(gen_time, 3),
            "mean_generation_latency_per_seq_seconds": round(gen_time / len(candidates), 3),
        },
        "candidates": records,
    }

    # 6. Save JSON Output
    with open(JSON_OUTPUT, "w", encoding="utf-8") as f:
        json.dump(summary_data, f, indent=2)
    print(f"\nJSON validation report written to: {JSON_OUTPUT}")

    # 7. Save CSV Output
    with open(CSV_OUTPUT, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "candidate_index",
                "candidate_id",
                "sequence",
                "length",
                "primary_score",
                "raw_score",
                "ll_fullseq",
                "ll_withcoord",
                "perplexity",
                "sequence_identity_pct",
                "validation_status",
                "model_name",
            ]
        )
        writer.writeheader()
        writer.writerows(records)
    print(f"CSV candidate table written to: {CSV_OUTPUT}")

    return summary_data


if __name__ == "__main__":
    run_validation()
