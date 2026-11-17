"""Demonstration workflow for persistent structure prediction cache and offline batch import.

Provides a reference implementation demonstrating:
1. Local candidate sequence registration.
2. Batch GPU export generation (manifest + fasta + ZIP for Colab).
3. Offline batch import and validation of returned predictions.
4. Subsequent instant local retrieval from persistent SQLite/filesystem cache.
5. Structural comparison against reference target without requiring GPU access.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional
import zipfile

from structure_evaluation.comparison import StructuralComparator
from structure_evaluation.structure_parser import StructureParser
from structure_prediction.batch_exporter import StructurePredictionBatchExporter
from structure_prediction.batch_importer import StructurePredictionBatchImporter
from structure_prediction.manager import StructurePredictionManager
from structure_prediction.models import StructurePredictionRequest
from structure_prediction.prediction_cache import StructurePredictionCache


def demonstrate_offline_cache_workflow(
    cache_dir: Path,
    target_pdb_path: Path,
    candidate_sequences: List[Dict[str, str]],
    work_dir: Path,
    predictor_name: str = "esmfold",
    predictor_version: str = "1.0.0",
    checkpoint_version: str = "esmfold_3B_v1",
) -> Dict[str, Any]:
    """
    Executes a complete demonstration of the offline Colab batch workflow:

    Step 1: Parse reference target structure.
    Step 2: Initialize persistent StructurePredictionCache and StructurePredictionManager.
    Step 3: Export candidate sequences for mentor Colab session.
    Step 4: Simulate Colab batch result packaging.
    Step 5: Import and validate Colab batch ZIP archive into persistent cache.
    Step 6: Execute second run: verify cache hits without GPU/network access.
    Step 7: Perform local structural comparison using StructuralComparator.

    Returns:
        Summary dict containing export info, import info, cache hit details, and RMSD/TM-scores.
    """
    work_dir.mkdir(parents=True, exist_ok=True)
    cache = StructurePredictionCache(cache_dir=cache_dir)
    parser = StructureParser()
    comparator = StructuralComparator()

    # Step 1: Parse Target Structure
    target_record = parser.parse(target_pdb_path, structure_id=target_pdb_path.stem)

    # Step 2: Initialize Manager with Cache
    manager = StructurePredictionManager(parser=parser, cache=cache)

    # Step 3: Batch Export for Colab
    exporter = StructurePredictionBatchExporter(cache=cache)
    export_candidates = [
        {
            "target_id": target_record.metadata.structure_id,
            "candidate_id": cand["candidate_id"],
            "sequence": cand["sequence"],
            "parameters": {"output_format": "pdb"},
        }
        for cand in candidate_sequences
    ]

    export_result = exporter.create_batch_export(
        candidates=export_candidates,
        predictor_name=predictor_name,
        predictor_version=predictor_version,
        checkpoint_version=checkpoint_version,
        output_dir=work_dir / "colab_export",
        create_zip=True,
    )

    # Step 4: Simulate Mentor Colab Run ZIP Packaging
    colab_return_dir = work_dir / "colab_results"
    colab_return_dir.mkdir(parents=True, exist_ok=True)

    simulated_manifest = {
        "batch_id": export_result["batch_id"],
        "predictor_name": predictor_name,
        "predictor_version": predictor_version,
        "checkpoint_version": checkpoint_version,
        "candidates": [],
    }

    # For demonstration, use the authentic target structure coordinates as prediction baseline
    target_content = target_pdb_path.read_text(encoding="utf-8")

    for cand in candidate_sequences:
        cid = cand["candidate_id"]
        pdb_name = f"{cid}.pdb"
        pdb_path = colab_return_dir / pdb_name
        pdb_path.write_text(target_content, encoding="utf-8")

        simulated_manifest["candidates"].append({
            "candidate_id": cid,
            "target_id": target_record.metadata.structure_id,
            "sequence": cand["sequence"],
            "parameters": {"output_format": "pdb"},
            "structure_file": pdb_name,
            "confidence": {
                "plddt_source": "direct_output",
                "mean_plddt": 88.5,
                "confidence_provenance": "adapter_verified",
            },
        })

    (colab_return_dir / "manifest.json").write_text(json.dumps(simulated_manifest, indent=2), encoding="utf-8")

    # Pack into colab_bundle.zip
    colab_zip = work_dir / f"{export_result['batch_id']}_returned.zip"
    with zipfile.ZipFile(colab_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.write(colab_return_dir / "manifest.json", arcname="manifest.json")
        for cand in candidate_sequences:
            cid = cand["candidate_id"]
            zf.write(colab_return_dir / f"{cid}.pdb", arcname=f"{cid}.pdb")

    # Step 5: Import Batch Archive into Cache
    importer = StructurePredictionBatchImporter(cache=cache, parser=parser)
    import_result = importer.import_zip_archive(zip_path=colab_zip)

    # Step 6: Subsequent Runs — Retrieve from Persistent Cache (No GPU required)
    retrieved_predictions = []
    comparisons = []

    for cand in candidate_sequences:
        cid = cand["candidate_id"]
        req = StructurePredictionRequest.create(
            candidate_id=cid,
            input_sequence=cand["sequence"],
            predictor_name=predictor_name,
            prediction_parameters={"output_format": "pdb"},
        )

        lookup = cache.lookup(
            request=req,
            target_id=target_record.metadata.structure_id,
            predictor_version=predictor_version,
            checkpoint_version=checkpoint_version,
        )

        if lookup.status == "STRUCTURE_CACHED" and lookup.result is not None:
            retrieved_predictions.append(lookup.result)

            # Step 7: Local Structural Comparison
            cand_parsed = parser.parse(lookup.result.output_structure_path, structure_id=cid)
            comp_res = comparator.compare(target_record=target_record, candidate_record=cand_parsed)
            comparisons.append({
                "candidate_id": cid,
                "rmsd": comp_res.ca_rmsd_angstrom,
                "tm_score": comp_res.fixed_alignment_tm_score,
                "aligned_length": comp_res.mapped_residue_pair_count,
            })

    return {
        "export_batch_id": export_result["batch_id"],
        "candidates_exported": export_result["candidate_count"],
        "import_status": import_result["status"],
        "imported_count": import_result["imported_count"],
        "cached_retrievals": len(retrieved_predictions),
        "comparisons": comparisons,
    }
