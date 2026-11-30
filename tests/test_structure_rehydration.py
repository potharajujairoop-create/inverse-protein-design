"""Unit and integration tests for safe target structure disk rehydration."""

import os
import shutil
import pytest
from pathlib import Path

from backend.services.structure_service import StructureService, StructureMetadata
from backend.services.evaluation_service import EvaluationService
from backend.services.generation_service import GenerationService
from backend.schemas.generation import BaselineGenerationResponse


@pytest.fixture
def temp_service(tmp_path):
    """Provide a StructureService isolated to an empty temporary upload directory."""
    service = StructureService(upload_dir=str(tmp_path))
    yield service
    service.clear()


def test_in_memory_structure_returned_directly(temp_service):
    """Registered in-memory structure metadata is returned immediately without disk access."""
    meta = StructureMetadata(
        structure_id="struct_test0001",
        original_filename="test.pdb",
        file_path="/dummy/path/test.pdb",
        upload_timestamp="2026-11-18T00:00:00Z",
        available_chains=["A"],
        model_count=1,
        total_residues=10,
    )
    temp_service._structures["struct_test0001"] = meta

    retrieved = temp_service.get_structure("struct_test0001")
    assert retrieved is meta
    assert retrieved.structure_id == "struct_test0001"


def test_lazy_rehydration_from_disk(temp_service, tmp_path):
    """Missing in-memory structure is lazy-rehydrated from an existing PDB file on disk."""
    sample_pdb = Path("sample_data/1L2Y.pdb")
    assert sample_pdb.exists()

    target_id = "struct_abc123def456"
    dest_pdb = tmp_path / f"{target_id}.pdb"
    shutil.copyfile(sample_pdb, dest_pdb)

    # In-memory dictionary starts empty
    assert target_id not in temp_service._structures

    rehydrated = temp_service.get_structure(target_id)
    assert rehydrated is not None
    assert rehydrated.structure_id == target_id
    assert rehydrated.original_filename is None
    assert rehydrated.upload_timestamp is None
    assert rehydrated.rehydrated_from_disk is True
    assert rehydrated.disk_storage_filename == f"{target_id}.pdb"
    assert rehydrated.disk_modified_timestamp is not None
    assert rehydrated.model_count == 38
    assert "A" in rehydrated.available_chains
    assert rehydrated.total_residues == 20
    assert Path(rehydrated.file_path).resolve() == dest_pdb.resolve()

    # In-memory cache is now populated
    assert target_id in temp_service._structures
    assert temp_service._structures[target_id] is rehydrated


def test_repeated_lookups_return_cached_instance(temp_service, tmp_path):
    """Subsequent lookups return the cached in-memory instance without re-parsing."""
    sample_pdb = Path("sample_data/1L2Y.pdb")
    dest_pdb = tmp_path / "struct_cached01.pdb"
    shutil.copyfile(sample_pdb, dest_pdb)

    first = temp_service.get_structure("struct_cached01")
    second = temp_service.get_structure("struct_cached01")
    assert first is not None
    assert first is second


def test_missing_disk_file_returns_none(temp_service):
    """When the structure is neither in memory nor on disk, get_structure returns None."""
    assert temp_service.get_structure("struct_nonexistent") is None
    assert "struct_nonexistent" not in temp_service._structures


def test_corrupt_or_malformed_pdb_returns_none(temp_service, tmp_path):
    """Corrupt or invalid PDB file fails parsing safely, returns None, and is not registered."""
    corrupt_pdb = tmp_path / "struct_corrupt01.pdb"
    corrupt_pdb.write_text("NOT A VALID PDB FILE CONTENT\nHEADER INVALID", encoding="utf-8")

    assert temp_service.get_structure("struct_corrupt01") is None
    assert "struct_corrupt01" not in temp_service._structures


def test_empty_pdb_returns_none(temp_service, tmp_path):
    """Empty PDB file returns None and is not registered."""
    empty_pdb = tmp_path / "struct_empty01.pdb"
    empty_pdb.write_text("", encoding="utf-8")

    assert temp_service.get_structure("struct_empty01") is None
    assert "struct_empty01" not in temp_service._structures


def test_path_traversal_rejection(temp_service, tmp_path):
    """Path traversal attempts are rejected and return None without accessing disk."""
    traversal_inputs = [
        "../secret",
        "..\\secret",
        "struct/traversal",
        "struct\\traversal",
        "struct:1",
        "struct\0bad",
        "../../etc/passwd",
        "",
        "   ",
        "struct invalid name",
    ]
    for bad_id in traversal_inputs:
        assert temp_service.get_structure(bad_id) is None


def test_project_specific_target_structure_rehydration():
    """Verify live rehydration of project structure struct_77df052e21d7 from tmp/uploads/."""
    from backend.services.structure_service import structure_service

    target_id = "struct_77df052e21d7"
    target_path = Path("tmp/uploads") / f"{target_id}.pdb"
    assert target_path.exists(), f"Expected live target PDB {target_path} does not exist"

    # Simulate fresh backend restart: clear in-memory cache
    structure_service._structures.pop(target_id, None)
    assert target_id not in structure_service._structures

    meta = structure_service.get_structure(target_id)
    assert meta is not None, f"Failed to rehydrate {target_id}"
    assert meta.structure_id == target_id
    assert meta.original_filename is None
    assert meta.upload_timestamp is None
    assert meta.rehydrated_from_disk is True
    assert meta.disk_storage_filename == f"{target_id}.pdb"
    assert meta.disk_modified_timestamp is not None
    assert meta.model_count == 38
    assert "A" in meta.available_chains
    assert meta.total_residues == 20
    assert Path(meta.file_path).resolve() == target_path.resolve()

    # Structure chains inspection also works via rehydration
    chain_resp = structure_service.get_structure_chains(target_id)
    assert chain_resp.structure_id == target_id
    assert "A" in chain_resp.available_chains
    assert len(chain_resp.chains) >= 1
    assert chain_resp.chains[0].chain_id == "A"
    assert chain_resp.chains[0].num_residues == 20


def test_evaluation_service_resolves_rehydrated_target(tmp_path):
    """Evaluation service correctly resolves target structure via get_structure without live DB dependency."""
    sample_pdb = Path("sample_data/1L2Y.pdb")
    assert sample_pdb.exists()

    target_id = "struct_isolated_eval_test"
    dest_pdb = tmp_path / f"{target_id}.pdb"
    shutil.copyfile(sample_pdb, dest_pdb)

    isolated_structure_service = StructureService(upload_dir=str(tmp_path))
    isolated_generation_service = GenerationService()

    mock_gen_resp = BaselineGenerationResponse(
        generation_id="gen_isolated_test_001",
        structure_id=target_id,
        selected_chain="A",
        model_index=0,
        target_sequence="NLYIQWLKDGGPSSGRPPPS",
        target_sequence_length=20,
        overall_status="success",
        total_candidates_generated=1,
        unique_candidates_count=1,
        novel_candidates_count=1,
        duplicate_candidates_count=0,
        candidates=[],
        model_execution_summaries={},
        timestamp="2026-11-18T00:00:00Z",
    )
    isolated_generation_service._generation_results["gen_isolated_test_001"] = mock_gen_resp

    eval_service = EvaluationService(
        structure_service_instance=isolated_structure_service,
        generation_service_instance=isolated_generation_service,
    )

    # In evaluation_service, step 4 calls self._structure_service.get_structure(gen_resp.structure_id)
    gen_resp = eval_service._generation_service.get_generation("gen_isolated_test_001")
    target_meta = eval_service._structure_service.get_structure(gen_resp.structure_id)

    assert target_meta is not None
    assert target_meta.structure_id == target_id
    assert target_meta.model_count == 38
    assert "A" in target_meta.available_chains
    assert target_meta.total_residues == 20
    assert target_meta.rehydrated_from_disk is True
    assert Path(target_meta.file_path).resolve() == dest_pdb.resolve()
    assert target_id in isolated_structure_service._structures
