"""Comprehensive integration tests for Google Colab ESMFold batch export and import API (Stage 2B Step 4).

Tests verify:
- Successful export bundle packaging (candidates.fasta, sequences.fasta, manifest.json, target_metadata.json, README.md).
- Exclusion of invalid candidates from export.
- Empty candidate sets error handling.
- Manifest and FASTA sequence consistency and SHA-256 integrity.
- Zip Slip and path traversal protection during import.
- Unknown candidate IDs and generation ID mismatch rejection.
- Missing, empty, and malformed PDB handling.
- Sequence concordance verification and multi-chain resolution.
- Partial and complete import failure handling.
- Preservation of candidate provenance, model scores, and target-identical flags.
- Safe API error messages without local path leakage.
- Automated tests run entirely on CPU without downloading models or requiring GPU.
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker

from backend.persistence.models.base import Base
from backend.persistence.session import configure_sqlite_engine, session_scope
from backend.persistence.repositories.candidate_repo import CandidateRepository

from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import zipfile

import pytest
from fastapi.testclient import TestClient

from backend.main import app
from backend.schemas.candidate import CandidateRecord, ModelProvenanceRecord
from backend.schemas.generation import BaselineGenerationResponse, ModelExecutionSummary
from backend.schemas.structure import ProcessedStructureResponse
from backend.services.colab_service import colab_service
from backend.services.generation_service import generation_service
from backend.services.structure_service import structure_service
from input_processing.models import ProcessedStructureResult, ModelCompatibilityStatus

SEQ_TARGET = "NLYIQWLKDGGPSSGRPPPS"  # Authentic 20-residue sequence
SEQ_NOVEL_1 = "ALYIQWLKDGGPSSGRPPPA"
SEQ_NOVEL_2 = "ELYIQWLKDGGPSSGRPPPE"

THREE_TO_ONE = {
    "ALA": "A", "ARG": "R", "ASN": "N", "ASP": "D", "CYS": "C",
    "GLN": "Q", "GLU": "E", "GLY": "G", "HIS": "H", "ILE": "I",
    "LEU": "L", "LYS": "K", "MET": "M", "PHE": "F", "PRO": "P",
    "SER": "S", "THR": "T", "TRP": "W", "TYR": "Y", "VAL": "V",
}
ONE_TO_THREE = {v: k for k, v in THREE_TO_ONE.items()}


@pytest.fixture(autouse=True)
def reset_registries():
    """Ensure isolated registries and database for every Colab API test."""
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    configure_sqlite_engine(engine)
    Base.metadata.create_all(bind=engine)

    session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    structure_service.clear()
    generation_service.clear()
    colab_service.clear()

    generation_service.set_session_factory(session_factory)
    colab_service.set_session_factory(session_factory)

    yield

    structure_service.clear()
    generation_service.clear()
    colab_service.clear()

    generation_service.set_session_factory(None)
    colab_service.set_session_factory(None)

    Base.metadata.drop_all(bind=engine)
    engine.dispose()

@pytest.fixture
def client():
    """FastAPI TestClient fixture."""
    return TestClient(app)


def _seed_test_generation_job(
    generation_id: str = "gen_test_colab_001",
    include_invalid_candidate: bool = False,
    empty_candidates: bool = False,
) -> BaselineGenerationResponse:
    """Helper populating a verified generation job in generation_service and structure_service."""
    struct_id = "struct_1l2y_test"

    # Register processed structure
    mock_processed = ProcessedStructureResult(
        input_filename="1L2Y.pdb",
        structure_id=struct_id,
        model_id=0,
        available_chains=["A"],
        selected_chain="A",
        extracted_sequence=SEQ_TARGET,
        sequence_length=len(SEQ_TARGET),
        backbone_coordinates={},
        residue_mappings=[],
        missing_atoms={},
        missing_residues=[],
        chain_breaks=[],
        validation_errors=[],
        validation_warnings=[],
        informational_messages=[],
        validation_status="PASSED",
        proteinsolver_compatible=True,
        proteinsolver_status=ModelCompatibilityStatus(compatible=True),
        proteinmpnn_compatible=True,
        proteinmpnn_status=ModelCompatibilityStatus(compatible=True),
        esmif1_compatible=True,
        esmif1_status=ModelCompatibilityStatus(compatible=True),
    )
    structure_service._structures[struct_id] = "sample_data/1L2Y.pdb"
    structure_service._processed_results[struct_id] = mock_processed

    if empty_candidates:
        candidates = []
    else:
        # Candidate 1: Native-identical
        cand1 = CandidateRecord(
            candidate_id="cand_native_001",
            sequence=SEQ_TARGET,
            sequence_length=len(SEQ_TARGET),
            source_models=["proteinsolver", "proteinmpnn"],
            generation_types=["ordinary"],
            model_scores={"proteinsolver": 1.15, "proteinmpnn": 1.25},
            validation_status="valid",
            duplicate_status=True,
            occurrence_count=2,
            identical_to_target=True,
            generation_provenance=[
                ModelProvenanceRecord(
                    model_name="proteinsolver",
                    generation_type="ordinary",
                    raw_score=1.15,
                    generation_parameters={"mean_log_prob": -0.14},
                    timestamp="2026-11-12T00:00:00Z",
                ),
                ModelProvenanceRecord(
                    model_name="proteinmpnn",
                    generation_type="ordinary",
                    raw_score=1.25,
                    generation_parameters={"sequence_recovery_rate": 0.85},
                    timestamp="2026-11-12T00:00:01Z",
                ),
            ],
        )
        # Candidate 2: Novel candidate
        cand2 = CandidateRecord(
            candidate_id="cand_novel_002",
            sequence=SEQ_NOVEL_1,
            sequence_length=len(SEQ_NOVEL_1),
            source_models=["esmif1"],
            generation_types=["ordinary"],
            model_scores={"esmif1": -1.45},
            validation_status="valid",
            duplicate_status=False,
            occurrence_count=1,
            identical_to_target=False,
            generation_provenance=[
                ModelProvenanceRecord(
                    model_name="esmif1",
                    generation_type="ordinary",
                    raw_score=-1.45,
                    generation_parameters={"perplexity": 4.25, "ll_withcoord": -1.45},
                    timestamp="2026-11-12T00:00:02Z",
                ),
            ],
        )
        candidates = [cand1, cand2]

        if include_invalid_candidate:
            cand_inv = CandidateRecord(
                candidate_id="cand_invalid_003",
                sequence="NLYIQWLKDGGPSSGRPPPB",  # 'B' is non-canonical
                sequence_length=20,
                source_models=["proteinsolver"],
                generation_types=["ordinary"],
                model_scores={"proteinsolver": 9.99},
                validation_status="invalid",
                validation_error="Candidate sequence contains non-canonical residue symbol(s): ['B'].",
                duplicate_status=False,
                occurrence_count=1,
                identical_to_target=False,
            )
            candidates.append(cand_inv)

    gen_response = BaselineGenerationResponse(
        generation_id=generation_id,
        structure_id=struct_id,
        selected_chain="A",
        model_index=0,
        target_sequence=SEQ_TARGET,
        target_sequence_length=len(SEQ_TARGET),
        overall_status="success" if candidates else "no_candidates_produced",
        total_candidates_generated=len(candidates),
        unique_candidates_count=len(candidates),
        novel_candidates_count=sum(1 for c in candidates if not c.identical_to_target and c.validation_status == "valid"),
        duplicate_candidates_count=1 if candidates else 0,
        candidates=candidates,
        model_execution_summaries={},
        timestamp=datetime.now(timezone.utc).isoformat(),
    )

    if generation_service._session_factory is not None:
        with session_scope(generation_service._session_factory) as session:
            candidate_repo = CandidateRepository(session)

            for candidate in candidates:
                if candidate.validation_status == "valid":
                    candidate_repo.create_or_get(candidate.sequence)

    generation_service._generation_results[generation_id] = gen_response
    return gen_response


def _build_simulated_pdb(
    sequence: str,
    chain_id: str = "A",
    mean_plddt: float = 85.0,
    non_finite_coords: bool = False,
    is_mock: bool = False,
) -> str:
    """Constructs a valid PDB ATOM stream mirroring ESMFold outputs."""
    lines = []
    if is_mock:
        lines.append("REMARK 999 SYNTHETIC TEST FIXTURE\n")
    else:
        lines.append("HEADER    ESMFOLD PREDICTED STRUCTURE\n")

    atom_idx = 1
    for res_idx, aa in enumerate(sequence, start=1):
        res_3 = ONE_TO_THREE.get(aa, "ALA")
        x = float(res_idx * 1.5)
        y = float(res_idx * 0.8)
        z = float(res_idx * 0.2)
        plddt = min(100.0, max(0.0, mean_plddt + (res_idx % 3) - 1.0))

        if non_finite_coords and res_idx == 2:
            x_str = "     nan"
        else:
            x_str = f"{x:8.3f}"

        lines.append(
            f"ATOM  {atom_idx:5d}  CA  {res_3:3s} {chain_id}{res_idx:4d}    {x_str}{y:8.3f}{z:8.3f}  1.00{plddt:6.2f}           C\n"
        )
        atom_idx += 1

    lines.append("TER\nEND\n")
    return "".join(lines)


def _build_colab_results_zip_bytes(
    batch_id: str,
    generation_id: str,
    candidates: list[dict],
    corrupt_pdb: bool = False,
    empty_pdb: bool = False,
    path_traversal: bool = False,
    omit_manifest: bool = False,
) -> bytes:
    """Builds an in-memory ZIP bundle representing mentor Colab returns."""
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        manifest_candidates = []

        for c in candidates:
            cid = c["candidate_id"]
            seq = c["sequence"]
            chain_id = c.get("chain_id", "A")
            struct_file = c.get("structure_file", f"{cid}.pdb")
            mean_plddt = c.get("mean_plddt", 85.0)

            if empty_pdb:
                pdb_content = ""
            elif corrupt_pdb:
                pdb_content = "NOT_A_VALID_PDB_FILE_HEADER\nGARBAGE_ATOM_LINE\n"
            else:
                pdb_content = c.get("pdb_content") or _build_simulated_pdb(
                    sequence=seq,
                    chain_id=chain_id,
                    mean_plddt=mean_plddt,
                    non_finite_coords=c.get("non_finite_coords", False),
                    is_mock=c.get("is_mock", False),
                )

            zf.writestr(struct_file, pdb_content)

            manifest_candidates.append({
                "candidate_id": cid,
                "target_id": "struct_1l2y_test",
                "sequence": seq,
                "sequence_sha256": hashlib.sha256(seq.encode("utf-8")).hexdigest(),
                "structure_file": struct_file,
                "confidence": {
                    "plddt_source": "direct_output",
                    "mean_plddt": mean_plddt,
                },
            })

        if not omit_manifest:
            manifest_payload = {
                "batch_id": batch_id,
                "generation_id": generation_id,
                "predictor_name": "esmfold",
                "predictor_version": "esm-2.0.0",
                "checkpoint_version": "esmfold_v1",
                "candidates": manifest_candidates,
            }
            zf.writestr("manifest.json", json.dumps(manifest_payload, indent=2))

        if path_traversal:
            zf.writestr("../../etc/traversal.txt", "MALICIOUS PAYLOAD")

    return bio.getvalue()


# ==============================================================================
# Step 2: Export Workflow Tests
# ==============================================================================


def test_colab_export_successful(client):
    """Verifies successful candidate export package creation and manifest consistency."""
    gen_id = "gen_export_success_001"
    _seed_test_generation_job(generation_id=gen_id, include_invalid_candidate=False)

    response = client.post(f"/api/generation/{gen_id}/export/colab")
    assert response.status_code == 200
    data = response.json()

    assert data["generation_id"] == gen_id
    assert data["batch_id"] == f"batch-export-{gen_id}"
    assert data["target_structure_id"] == "struct_1l2y_test"
    assert data["selected_chain"] == "A"
    assert data["model_index"] == 0
    assert data["total_candidates_in_job"] == 2
    assert data["exported_candidates_count"] == 2
    assert data["excluded_candidates_count"] == 0
    assert data["export_zip_filename"] == f"{gen_id}_colab_export.zip"
    assert data["download_url"] == f"/api/generation/{gen_id}/export/colab/download"

    # Verify download file
    download_res = client.get(data["download_url"])
    assert download_res.status_code == 200
    assert download_res.headers["content-type"] == "application/zip"

    # Inspect zip contents in memory
    zf = zipfile.ZipFile(io.BytesIO(download_res.content))
    names = zf.namelist()
    assert "candidates.fasta" in names
    assert "sequences.fasta" in names
    assert "manifest.json" in names
    assert "target_metadata.json" in names
    assert "README.md" in names

    # Verify candidates.fasta
    fasta_text = zf.read("candidates.fasta").decode("utf-8")
    assert ">cand_native_001" in fasta_text
    assert ">cand_novel_002" in fasta_text
    assert SEQ_TARGET in fasta_text
    assert SEQ_NOVEL_1 in fasta_text

    # Verify manifest.json
    manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
    assert manifest["generation_id"] == gen_id
    assert manifest["exported_candidates_count"] == 2
    cands_meta = manifest["candidates"]
    assert len(cands_meta) == 2

    # Preserved provenance and model-specific scores without averaging
    native_meta = next(c for c in cands_meta if c["candidate_id"] == "cand_native_001")
    assert native_meta["identical_to_target"] is True
    assert native_meta["model_scores"]["proteinsolver"] == 1.15
    assert native_meta["model_scores"]["proteinmpnn"] == 1.25
    assert "unified_score" not in native_meta["model_scores"]
    assert len(native_meta["generation_provenance"]) == 2

    # Verify target_metadata.json
    target_meta = json.loads(zf.read("target_metadata.json").decode("utf-8"))
    assert target_meta["structure_id"] == "struct_1l2y_test"
    assert target_meta["validation_status"] == "PASSED"
    assert target_meta["proteinsolver_compatible"] is True


def test_colab_export_excludes_invalid_candidates(client):
    """Verifies that invalid candidates are excluded from export and logged in excluded_candidates."""
    gen_id = "gen_export_with_invalid_002"
    _seed_test_generation_job(generation_id=gen_id, include_invalid_candidate=True)

    response = client.post(f"/api/generation/{gen_id}/export/colab")
    assert response.status_code == 200
    data = response.json()

    assert data["total_candidates_in_job"] == 3
    assert data["exported_candidates_count"] == 2
    assert data["excluded_candidates_count"] == 1

    # Check excluded candidate explanation
    excluded = data["excluded_candidates"]
    assert len(excluded) == 1
    assert excluded[0]["candidate_id"] == "cand_invalid_003"
    assert "non-canonical" in excluded[0]["reason"].lower() or "validation" in excluded[0]["reason"].lower()


def test_colab_export_empty_candidates_returns_400(client):
    """Verifies that attempting to export an empty candidate collection returns HTTP 400."""
    gen_id = "gen_export_empty_003"
    _seed_test_generation_job(generation_id=gen_id, empty_candidates=True)

    response = client.post(f"/api/generation/{gen_id}/export/colab")
    assert response.status_code == 400
    assert "zero candidates" in response.json()["detail"].lower()


def test_colab_export_unknown_generation_id_returns_404(client):
    """Verifies that exporting an unknown generation run returns HTTP 404."""
    response = client.post("/api/generation/gen_nonexistent_999/export/colab")
    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


# ==============================================================================
# Step 4: Import Workflow & Security Tests
# ==============================================================================


def test_colab_import_successful_all_candidates(client):
    """Verifies successful import of predicted structures, concordance, and candidate record updates."""
    gen_id = "gen_import_success_001"
    _seed_test_generation_job(generation_id=gen_id)

    candidates_to_import = [
        {"candidate_id": "cand_native_001", "sequence": SEQ_TARGET, "chain_id": "A", "mean_plddt": 88.5},
        {"candidate_id": "cand_novel_002", "sequence": SEQ_NOVEL_1, "chain_id": "A", "mean_plddt": 91.2},
    ]
    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=candidates_to_import,
    )

    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("colab_results.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()

    assert data["generation_id"] == gen_id
    assert data["status"] == "completed"
    assert data["imported_count"] == 2
    assert data["failed_count"] == 0

    # Verify per-candidate outcomes
    item1 = next(it for it in data["items"] if it["candidate_id"] == "cand_native_001")
    assert item1["status"] == "imported"
    assert item1["sequence_concordance"] is True
    assert pytest.approx(item1["mean_plddt"], abs=0.2) == 88.5
    assert item1["chain_id"] == "A"

    item2 = next(it for it in data["items"] if it["candidate_id"] == "cand_novel_002")
    assert item2["status"] == "imported"
    assert item2["sequence_concordance"] is True
    assert pytest.approx(item2["mean_plddt"], abs=0.2) == 91.2

    # Verify candidate record in generation service was updated with prediction metrics
    updated_gen = generation_service.get_generation(gen_id)
    cand1_rec = next(c for c in updated_gen.candidates if c.candidate_id == "cand_native_001")
    assert cand1_rec.structure_prediction_status == "completed"
    assert pytest.approx(cand1_rec.structural_metrics.mean_plddt, abs=0.2) == 88.5
    assert cand1_rec.predicted_structure_path is not None
    # Provenance and scores remain intact
    assert cand1_rec.model_scores["proteinsolver"] == 1.15
    assert len(cand1_rec.generation_provenance) == 2


def test_colab_import_multi_chain_discovery_selects_matching_chain(client):
    """Verifies that multi-chain PDBs are inspected without assuming chain A, selecting matching chain."""
    gen_id = "gen_import_multichain_002"
    _seed_test_generation_job(generation_id=gen_id)

    # Build PDB where chain A is dummy ('AAAA...') and chain B matches SEQ_NOVEL_1
    dummy_seq = "A" * len(SEQ_NOVEL_1)
    pdb_chain_a = _build_simulated_pdb(sequence=dummy_seq, chain_id="A", mean_plddt=50.0)
    pdb_chain_b = _build_simulated_pdb(sequence=SEQ_NOVEL_1, chain_id="B", mean_plddt=87.4)
    # Combine chains
    combined_pdb = pdb_chain_a.replace("TER\nEND\n", "TER\n") + pdb_chain_b

    candidates_to_import = [
        {
            "candidate_id": "cand_novel_002",
            "sequence": SEQ_NOVEL_1,
            "pdb_content": combined_pdb,
            "mean_plddt": 87.4,
        }
    ]
    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=candidates_to_import,
    )

    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("results_multichain.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()

    assert data["imported_count"] == 1
    item = data["items"][0]
    assert item["candidate_id"] == "cand_novel_002"
    assert item["status"] == "imported"
    assert item["chain_id"] == "B"  # Correctly discovered and selected chain B!
    assert item["sequence_concordance"] is True


def test_colab_import_zip_slip_path_traversal_rejected(client):
    """Verifies that an archive containing directory traversal paths ('../') is blocked."""
    gen_id = "gen_import_zipslip_003"
    _seed_test_generation_job(generation_id=gen_id)

    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=[{"candidate_id": "cand_native_001", "sequence": SEQ_TARGET}],
        path_traversal=True,
    )

    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("malicious.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 400
    detail = response.json()["detail"].lower()
    assert "security" in detail or "traversal" in detail


def test_colab_import_unknown_candidate_id_marked_failed(client):
    """Verifies that candidate IDs not part of the generation job are rejected without aborting batch."""
    gen_id = "gen_import_unknown_cand_004"
    _seed_test_generation_job(generation_id=gen_id)

    candidates_to_import = [
        {"candidate_id": "cand_native_001", "sequence": SEQ_TARGET},
        {"candidate_id": "cand_unknown_foreign_999", "sequence": SEQ_NOVEL_2},
    ]
    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=candidates_to_import,
    )

    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("results_partial.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()

    assert data["status"] == "partially_completed"
    assert data["imported_count"] == 1
    assert data["failed_count"] == 1

    failed_item = next(it for it in data["items"] if it["candidate_id"] == "cand_unknown_foreign_999")
    assert failed_item["status"] == "failed"
    assert "unknown" in failed_item["error_message"].lower()


def test_colab_import_generation_id_mismatch_returns_400(client):
    """Verifies that manifest generation_id mismatch raises HTTP 400."""
    gen_id = "gen_import_mismatch_005"
    _seed_test_generation_job(generation_id=gen_id)

    zip_bytes = _build_colab_results_zip_bytes(
        batch_id="batch-export-gen_DIFFERENT_999",
        generation_id="gen_DIFFERENT_999",
        candidates=[{"candidate_id": "cand_native_001", "sequence": SEQ_TARGET}],
    )

    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("mismatched.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 400
    assert "mismatch" in response.json()["detail"].lower()


def test_colab_import_missing_pdb_file_marked_failed(client):
    """Verifies that missing PDB files in archive are recorded as candidate failures."""
    gen_id = "gen_import_missing_pdb_006"
    _seed_test_generation_job(generation_id=gen_id)

    # Manifest claims cand_native_001, but structure file points to nonexistent file
    candidates_to_import = [
        {
            "candidate_id": "cand_native_001",
            "sequence": SEQ_TARGET,
            "structure_file": "missing_file.pdb",
        }
    ]
    # Build ZIP without writing missing_file.pdb
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as zf:
        manifest_payload = {
            "batch_id": f"batch-export-{gen_id}",
            "generation_id": gen_id,
            "candidates": [
                {
                    "candidate_id": "cand_native_001",
                    "sequence": SEQ_TARGET,
                    "sequence_sha256": hashlib.sha256(SEQ_TARGET.encode("utf-8")).hexdigest(),
                    "structure_file": "missing_file.pdb",
                }
            ],
        }
        zf.writestr("manifest.json", json.dumps(manifest_payload))

    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("missing_pdb.zip", bio.getvalue(), "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()

    assert data["status"] == "failed"
    assert data["imported_count"] == 0
    assert data["failed_count"] == 1
    assert "not found" in data["items"][0]["error_message"].lower()


def test_colab_import_empty_pdb_file_marked_failed(client):
    """Verifies that 0-byte PDB files in archive are recorded as candidate failures."""
    gen_id = "gen_import_empty_pdb_007"
    _seed_test_generation_job(generation_id=gen_id)

    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=[{"candidate_id": "cand_native_001", "sequence": SEQ_TARGET}],
        empty_pdb=True,
    )

    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("empty_pdb.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()

    assert data["status"] == "failed"
    assert data["failed_count"] == 1
    assert "empty" in data["items"][0]["error_message"].lower()


def test_colab_import_corrupt_pdb_marked_failed(client):
    """Verifies that corrupt or unparseable PDB files are recorded as candidate failures."""
    gen_id = "gen_import_corrupt_pdb_008"
    _seed_test_generation_job(generation_id=gen_id)

    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=[{"candidate_id": "cand_native_001", "sequence": SEQ_TARGET}],
        corrupt_pdb=True,
    )

    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("corrupt_pdb.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()

    assert data["status"] == "failed"
    assert data["failed_count"] == 1
    assert "c-alpha" in data["items"][0]["error_message"].lower() or "malformed" in data["items"][0]["error_message"].lower()


def test_colab_import_sequence_mismatch_marked_failed(client):
    """Verifies that predicted structures with mutated or mismatched sequences are rejected."""
    gen_id = "gen_import_seq_mismatch_009"
    _seed_test_generation_job(generation_id=gen_id)

    # Provide PDB with SEQ_NOVEL_1 when candidate expects SEQ_TARGET
    mismatched_pdb = _build_simulated_pdb(sequence=SEQ_NOVEL_1, chain_id="A")
    candidates_to_import = [
        {
            "candidate_id": "cand_native_001",
            "sequence": SEQ_TARGET,
            "pdb_content": mismatched_pdb,
        }
    ]
    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=candidates_to_import,
    )

    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("mismatched_seq.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()

    assert data["status"] == "failed"
    assert data["failed_count"] == 1
    assert "sequence mismatch" in data["items"][0]["error_message"].lower()


def test_colab_import_mock_quarantine_policy(client):
    """Verifies that mock structures with REMARK 999 are rejected when allow_mock=False."""
    gen_id = "gen_import_mock_quarantine_010"
    _seed_test_generation_job(generation_id=gen_id)

    candidates_to_import = [
        {
            "candidate_id": "cand_native_001",
            "sequence": SEQ_TARGET,
            "is_mock": True,
        }
    ]
    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=candidates_to_import,
    )

    colab_service.allow_mock = False
    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("mock_structure.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()

    assert data["status"] == "failed"
    assert data["failed_count"] == 1
    assert "mock" in data["items"][0]["error_message"].lower()


def test_colab_prediction_status_endpoint(client):
    """Verifies GET /api/generation/{generation_id}/import/colab/status reflects candidate states."""
    gen_id = "gen_status_check_011"
    _seed_test_generation_job(generation_id=gen_id)

    # Initial state: not imported
    res1 = client.get(f"/api/generation/{gen_id}/import/colab/status")
    assert res1.status_code == 200
    data1 = res1.json()
    assert data1["generation_id"] == gen_id
    assert data1["total_candidates"] == 2
    assert data1["structures_predicted"] == 0
    assert data1["status"] == "not_imported"

    # Import 1 candidate successfully
    candidates_to_import = [
        {"candidate_id": "cand_native_001", "sequence": SEQ_TARGET, "mean_plddt": 88.0},
    ]
    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=candidates_to_import,
    )
    client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("results.zip", zip_bytes, "application/zip")},
    )

    # Re-check status: partially imported
    res2 = client.get(f"/api/generation/{gen_id}/import/colab/status")
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["structures_predicted"] == 1
    assert data2["status"] == "partially_imported"
    assert data2["candidates_status"]["cand_native_001"] == "completed"


def test_reimport_missing_or_corrupt_pdb_preserves_previously_completed_status(client):
    """Verifies that a subsequent failed/incomplete import does NOT overwrite previously completed status."""
    gen_id = "gen_protect_001"
    _seed_test_generation_job(generation_id=gen_id)

    # 1. Initial successful import of cand_native_001 and cand_novel_002
    candidates_valid = [
        {"candidate_id": "cand_native_001", "sequence": SEQ_TARGET, "mean_plddt": 88.0},
        {"candidate_id": "cand_novel_002", "sequence": SEQ_NOVEL_1, "mean_plddt": 86.0},
    ]
    zip1 = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=candidates_valid,
    )
    res1 = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("results1.zip", zip1, "application/zip")},
    )
    assert res1.status_code == 200
    data1 = res1.json()
    assert data1["status"] == "completed"
    assert data1["imported_count"] == 2

    # Check candidate 1 state on generation service
    gen = generation_service.get_generation(gen_id)
    cand1 = next(c for c in gen.candidates if c.candidate_id == "cand_native_001")
    assert cand1.structure_prediction_status == "completed"
    assert cand1.predicted_structure_path is not None
    assert cand1.structural_metrics.mean_plddt is not None
    saved_path = cand1.predicted_structure_path
    saved_plddt = cand1.structural_metrics.mean_plddt

    # 2. Subsequent import where cand_native_001 is missing its structure file
    # and cand_novel_002 has a corrupt PDB
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as zf:
        manifest = {
            "generation_id": gen_id,
            "batch_id": f"batch-export-{gen_id}",
            "candidates": [
                {
                    "candidate_id": "cand_native_001",
                    "sequence": SEQ_TARGET,
                    "sequence_sha256": hashlib.sha256(SEQ_TARGET.encode("utf-8")).hexdigest(),
                    "structure_file": "missing_native.pdb",  # not in ZIP
                },
                {
                    "candidate_id": "cand_novel_002",
                    "sequence": SEQ_NOVEL_1,
                    "sequence_sha256": hashlib.sha256(SEQ_NOVEL_1.encode("utf-8")).hexdigest(),
                    "structure_file": "corrupt_novel.pdb",
                },
            ],
        }
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("corrupt_novel.pdb", "INVALID_GARBAGE_HEADER\n")
    zip2 = bio.getvalue()

    res2 = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("results2.zip", zip2, "application/zip")},
    )
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["status"] == "failed"
    assert data2["failed_count"] == 2

    # CRITICAL: Candidate 1 and Candidate 2 must NOT have regressed to "failed"
    gen_after = generation_service.get_generation(gen_id)
    cand1_after = next(c for c in gen_after.candidates if c.candidate_id == "cand_native_001")
    cand2_after = next(c for c in gen_after.candidates if c.candidate_id == "cand_novel_002")

    assert cand1_after.structure_prediction_status == "completed"
    assert cand1_after.predicted_structure_path == saved_path
    assert cand1_after.structural_metrics.mean_plddt == saved_plddt

    assert cand2_after.structure_prediction_status == "completed"
    assert cand2_after.predicted_structure_path is not None


def test_reimport_partial_with_new_candidate_succeeds_and_preserves_existing(client):
    """Verifies that re-importing a batch with new valid candidates succeeds while preserving previous ones."""
    gen_id = "gen_partial_002"
    _seed_test_generation_job(generation_id=gen_id)

    # 1. First import: only cand_native_001
    zip1 = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=[{"candidate_id": "cand_native_001", "sequence": SEQ_TARGET, "mean_plddt": 90.0}],
    )
    res1 = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("run1.zip", zip1, "application/zip")},
    )
    assert res1.status_code == 200
    assert res1.json()["imported_count"] == 1

    # 2. Second import: cand_novel_002 is valid, cand_native_001 is missing its structure file
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as zf:
        manifest = {
            "generation_id": gen_id,
            "batch_id": f"batch-export-{gen_id}",
            "candidates": [
                {
                    "candidate_id": "cand_native_001",
                    "sequence": SEQ_TARGET,
                    "sequence_sha256": hashlib.sha256(SEQ_TARGET.encode("utf-8")).hexdigest(),
                    "structure_file": "missing.pdb",
                },
                {
                    "candidate_id": "cand_novel_002",
                    "sequence": SEQ_NOVEL_1,
                    "sequence_sha256": hashlib.sha256(SEQ_NOVEL_1.encode("utf-8")).hexdigest(),
                    "structure_file": "cand_novel_002.pdb",
                },
            ],
        }
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("cand_novel_002.pdb", _build_simulated_pdb(SEQ_NOVEL_1, mean_plddt=85.0))
    zip2 = bio.getvalue()

    res2 = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("run2.zip", zip2, "application/zip")},
    )
    assert res2.status_code == 200
    data2 = res2.json()
    assert data2["status"] == "partially_completed"
    assert data2["imported_count"] == 1
    assert data2["failed_count"] == 1

    # Both candidates must now be completed
    status_resp = client.get(f"/api/generation/{gen_id}/import/colab/status")
    assert status_resp.status_code == 200
    status_data = status_resp.json()
    assert status_data["status"] == "fully_imported"
    assert status_data["structures_predicted"] == 2
    assert status_data["structures_failed"] == 0


def test_import_idempotent_repeated_success(client):
    """Verifies that repeating a successful import is idempotent and does not corrupt state."""
    gen_id = "gen_idempotent_003"
    _seed_test_generation_job(generation_id=gen_id)

    candidates_valid = [
        {"candidate_id": "cand_native_001", "sequence": SEQ_TARGET, "mean_plddt": 88.0},
        {"candidate_id": "cand_novel_002", "sequence": SEQ_NOVEL_1, "mean_plddt": 86.0},
    ]
    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=candidates_valid,
    )

    # First import
    res1 = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("run1.zip", zip_bytes, "application/zip")},
    )
    assert res1.status_code == 200
    assert res1.json()["status"] == "completed"

    # Second import (same payload)
    res2 = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("run2.zip", zip_bytes, "application/zip")},
    )
    assert res2.status_code == 200
    assert res2.json()["status"] == "completed"
    assert res2.json()["imported_count"] == 2


def test_import_oversized_upload_returns_413(client, monkeypatch):
    """Verifies that uploading an archive larger than the upload limit triggers HTTP 413."""
    gen_id = "gen_oversized_004"
    _seed_test_generation_job(generation_id=gen_id)

    # Set artificially low upload limit (200 bytes)
    monkeypatch.setattr(colab_service, "max_upload_size", 200)

    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=[{"candidate_id": "cand_native_001", "sequence": SEQ_TARGET}],
    )
    assert len(zip_bytes) > 200

    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("oversized.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 413
    assert "exceeds maximum allowed size" in response.json()["detail"]


def test_import_ambiguous_identical_chains_rejected(client):
    """Verifies that homodimers / multi-chain PDBs with duplicate matching chains are rejected as ambiguous."""
    gen_id = "gen_ambiguous_005"
    _seed_test_generation_job(generation_id=gen_id)

    # Build PDB with chain A AND chain B containing SEQ_TARGET
    pdb_chain_a = _build_simulated_pdb(SEQ_TARGET, chain_id="A", mean_plddt=88.0)
    pdb_chain_b = _build_simulated_pdb(SEQ_TARGET, chain_id="B", mean_plddt=88.0)
    # Combine without intermediate END
    homodimer_pdb = (
        pdb_chain_a.replace("END\n", "")
        + pdb_chain_b
    )

    candidates = [
        {
            "candidate_id": "cand_native_001",
            "sequence": SEQ_TARGET,
            "pdb_content": homodimer_pdb,
        }
    ]
    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=candidates,
    )

    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("ambiguous.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "failed"
    assert data["failed_count"] == 1
    item = data["items"][0]
    assert item["status"] == "failed"
    assert "Ambiguous chain match: multiple chains ['A', 'B']" in item["error_message"]

    # Candidate must not be completed
    gen = generation_service.get_generation(gen_id)
    cand = next(c for c in gen.candidates if c.candidate_id == "cand_native_001")
    assert cand.structure_prediction_status == "failed"


def test_import_altloc_duplicate_ca_atoms_handled_without_sequence_duplication(client):
    """Verifies that alternate location indicators (altLocs) do not duplicate residues in sequence reconstruction."""
    gen_id = "gen_altloc_006"
    _seed_test_generation_job(generation_id=gen_id)

    # Build PDB where residue 1 has altLoc A and altLoc B
    res1_3 = ONE_TO_THREE.get(SEQ_TARGET[0], "ASN")
    altloc_pdb_lines = [
        "HEADER    ESMFOLD PREDICTED STRUCTURE WITH ALTLOC\n",
        f"ATOM      1  CA A{res1_3:3s} A   1       1.500   0.800   0.200  0.50 88.00           C\n",
        f"ATOM      2  CA B{res1_3:3s} A   1       1.550   0.820   0.210  0.50 88.00           C\n",
    ]
    atom_idx = 3
    for res_idx, aa in enumerate(SEQ_TARGET[1:], start=2):
        res_3 = ONE_TO_THREE.get(aa, "ALA")
        x = float(res_idx * 1.5)
        y = float(res_idx * 0.8)
        z = float(res_idx * 0.2)
        altloc_pdb_lines.append(
            f"ATOM  {atom_idx:5d}  CA  {res_3:3s} A{res_idx:4d}    {x:8.3f}{y:8.3f}{z:8.3f}  1.00 88.00           C\n"
        )
        atom_idx += 1
    altloc_pdb_lines.append("TER\nEND\n")
    altloc_pdb = "".join(altloc_pdb_lines)

    candidates = [
        {
            "candidate_id": "cand_native_001",
            "sequence": SEQ_TARGET,
            "pdb_content": altloc_pdb,
        }
    ]
    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=candidates,
    )

    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("altloc.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "completed"
    assert data["imported_count"] == 1
    item = data["items"][0]
    assert item["status"] == "imported"
    assert item["sequence_concordance"] is True

    # Candidate must be marked completed
    gen = generation_service.get_generation(gen_id)
    cand = next(c for c in gen.candidates if c.candidate_id == "cand_native_001")
    assert cand.structure_prediction_status == "completed"


def test_import_manifest_sequence_tampering_rejected(client):
    """Verifies that manifest sequence differing from the generation record is rejected."""
    gen_id = "gen_tamper_seq_007"
    _seed_test_generation_job(generation_id=gen_id)

    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as zf:
        manifest = {
            "generation_id": gen_id,
            "batch_id": f"batch-export-{gen_id}",
            "candidates": [
                {
                    "candidate_id": "cand_native_001",
                    "sequence": "AAAAAAAAAAAAAAAAAAAA",  # Tampered sequence
                    "sequence_sha256": hashlib.sha256("AAAAAAAAAAAAAAAAAAAA".encode("utf-8")).hexdigest(),
                    "structure_file": "cand_native_001.pdb",
                }
            ],
        }
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("cand_native_001.pdb", _build_simulated_pdb(SEQ_TARGET))
    zip_bytes = bio.getvalue()

    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("tampered.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "failed"
    item = data["items"][0]
    assert item["status"] == "failed"
    assert "Manifest sequence tampering detected" in item["error_message"]


def test_import_manifest_hash_tampering_rejected(client):
    """Verifies that manifest sequence SHA-256 mismatch against generation record is rejected."""
    gen_id = "gen_tamper_hash_008"
    _seed_test_generation_job(generation_id=gen_id)

    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as zf:
        manifest = {
            "generation_id": gen_id,
            "batch_id": f"batch-export-{gen_id}",
            "candidates": [
                {
                    "candidate_id": "cand_native_001",
                    "sequence": SEQ_TARGET,
                    "sequence_sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",  # Tampered hash
                    "structure_file": "cand_native_001.pdb",
                }
            ],
        }
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("cand_native_001.pdb", _build_simulated_pdb(SEQ_TARGET))
    zip_bytes = bio.getvalue()

    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("tampered_hash.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "failed"
    item = data["items"][0]
    assert item["status"] == "failed"
    assert "Manifest sequence SHA-256 mismatch" in item["error_message"]


# ==============================================================================
# Step 4D: Hardened Edge-Case and Security Regression Tests
# ==============================================================================

def test_reimport_corrupted_existing_prediction_not_preserved(client):
    """Verifies that an existing prediction corrupted on disk is NOT protected from failure on re-import."""
    gen_id = "gen_corrupt_disk_020"
    _seed_test_generation_job(generation_id=gen_id)

    # 1. Initial valid import
    zip1 = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=[{"candidate_id": "cand_native_001", "sequence": SEQ_TARGET, "mean_plddt": 88.0}],
    )
    res1 = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("run1.zip", zip1, "application/zip")},
    )
    assert res1.status_code == 200
    gen1 = generation_service.get_generation(gen_id)
    cand1 = next(c for c in gen1.candidates if c.candidate_id == "cand_native_001")
    assert cand1.structure_prediction_status == "completed"

    # 2. Corrupt the file on disk
    dest_file = colab_service.predicted_structures_dir / gen_id / "cand_native_001.pdb"
    assert dest_file.exists()
    dest_file.write_text("CORRUPTED_GARBAGE_ATOM_LINE\n")

    # 3. Subsequent import fails (missing PDB file in new archive)
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as zf:
        manifest = {
            "generation_id": gen_id,
            "candidates": [
                {
                    "candidate_id": "cand_native_001",
                    "sequence": SEQ_TARGET,
                    "sequence_sha256": hashlib.sha256(SEQ_TARGET.encode("utf-8")).hexdigest(),
                    "structure_file": "missing.pdb",
                }
            ],
        }
        zf.writestr("manifest.json", json.dumps(manifest))
    res2 = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("run2.zip", bio.getvalue(), "application/zip")},
    )
    assert res2.status_code == 200
    assert res2.json()["status"] == "failed"

    # Candidate must transition to 'failed' because the on-disk prediction was corrupted
    gen2 = generation_service.get_generation(gen_id)
    cand2 = next(c for c in gen2.candidates if c.candidate_id == "cand_native_001")
    assert cand2.structure_prediction_status == "failed"


def test_reimport_incorrect_sequence_existing_prediction_not_preserved(client):
    """Verifies that an on-disk PDB with an incorrect sequence is NOT protected from failure on re-import."""
    gen_id = "gen_mismatch_disk_021"
    _seed_test_generation_job(generation_id=gen_id)

    # Initial valid import
    zip1 = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=[{"candidate_id": "cand_native_001", "sequence": SEQ_TARGET}],
    )
    client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("run1.zip", zip1, "application/zip")},
    )

    # Overwrite the disk PDB with a different sequence
    dest_file = colab_service.predicted_structures_dir / gen_id / "cand_native_001.pdb"
    dest_file.write_text(_build_simulated_pdb(SEQ_NOVEL_1))

    # Re-import fails
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as zf:
        manifest = {
            "generation_id": gen_id,
            "candidates": [
                {
                    "candidate_id": "cand_native_001",
                    "sequence": SEQ_TARGET,
                    "sequence_sha256": hashlib.sha256(SEQ_TARGET.encode("utf-8")).hexdigest(),
                    "structure_file": "missing.pdb",
                }
            ],
        }
        zf.writestr("manifest.json", json.dumps(manifest))
    res2 = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("run2.zip", bio.getvalue(), "application/zip")},
    )
    assert res2.status_code == 200
    gen2 = generation_service.get_generation(gen_id)
    cand2 = next(c for c in gen2.candidates if c.candidate_id == "cand_native_001")
    assert cand2.structure_prediction_status == "failed"


def test_reimport_missing_or_empty_existing_prediction_not_preserved(client):
    """Verifies that an on-disk PDB that is deleted or emptied is NOT protected on failed re-import."""
    gen_id = "gen_empty_disk_022"
    _seed_test_generation_job(generation_id=gen_id)

    zip1 = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=[{"candidate_id": "cand_native_001", "sequence": SEQ_TARGET}],
    )
    client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("run1.zip", zip1, "application/zip")},
    )

    # Truncate disk file to 0 bytes
    dest_file = colab_service.predicted_structures_dir / gen_id / "cand_native_001.pdb"
    dest_file.write_bytes(b"")

    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as zf:
        manifest = {
            "generation_id": gen_id,
            "candidates": [
                {
                    "candidate_id": "cand_native_001",
                    "sequence": SEQ_TARGET,
                    "sequence_sha256": hashlib.sha256(SEQ_TARGET.encode("utf-8")).hexdigest(),
                    "structure_file": "missing.pdb",
                }
            ],
        }
        zf.writestr("manifest.json", json.dumps(manifest))
    client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("run2.zip", bio.getvalue(), "application/zip")},
    )
    gen2 = generation_service.get_generation(gen_id)
    cand2 = next(c for c in gen2.candidates if c.candidate_id == "cand_native_001")
    assert cand2.structure_prediction_status == "failed"


def test_import_manifest_missing_generation_id_rejected_400(client):
    """Verifies that manifest missing mandatory 'generation_id' is rejected with HTTP 400 without falling back to batch_id."""
    gen_id = "gen_no_id_023"
    _seed_test_generation_job(generation_id=gen_id)

    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as zf:
        # manifest has batch_id but NO generation_id
        manifest = {
            "batch_id": f"batch-export-{gen_id}",
            "candidates": [
                {
                    "candidate_id": "cand_native_001",
                    "sequence": SEQ_TARGET,
                    "sequence_sha256": hashlib.sha256(SEQ_TARGET.encode("utf-8")).hexdigest(),
                    "structure_file": "cand_native_001.pdb",
                }
            ],
        }
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("cand_native_001.pdb", _build_simulated_pdb(SEQ_TARGET))

    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("no_gen_id.zip", bio.getvalue(), "application/zip")},
    )
    assert response.status_code == 400
    assert "missing mandatory 'generation_id'" in response.json()["detail"]


def test_import_manifest_mismatched_generation_id_rejected_400(client):
    """Verifies that manifest with mismatched generation_id raises HTTP 400."""
    gen_id = "gen_mismatch_id_024"
    _seed_test_generation_job(generation_id=gen_id)

    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as zf:
        manifest = {
            "generation_id": "completely_different_gen_id",
            "candidates": [
                {
                    "candidate_id": "cand_native_001",
                    "sequence": SEQ_TARGET,
                    "sequence_sha256": hashlib.sha256(SEQ_TARGET.encode("utf-8")).hexdigest(),
                    "structure_file": "cand_native_001.pdb",
                }
            ],
        }
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("cand_native_001.pdb", _build_simulated_pdb(SEQ_TARGET))

    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("mismatch.zip", bio.getvalue(), "application/zip")},
    )
    assert response.status_code == 400
    assert "does not match" in response.json()["detail"]


def test_import_manifest_missing_sequence_rejected(client):
    """Verifies that candidate entry missing mandatory 'sequence' field fails."""
    gen_id = "gen_no_seq_025"
    _seed_test_generation_job(generation_id=gen_id)

    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as zf:
        manifest = {
            "generation_id": gen_id,
            "candidates": [
                {
                    "candidate_id": "cand_native_001",
                    # sequence omitted
                    "sequence_sha256": hashlib.sha256(SEQ_TARGET.encode("utf-8")).hexdigest(),
                    "structure_file": "cand_native_001.pdb",
                }
            ],
        }
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("cand_native_001.pdb", _build_simulated_pdb(SEQ_TARGET))

    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("no_seq.zip", bio.getvalue(), "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "failed"
    assert "missing mandatory 'sequence'" in data["items"][0]["error_message"]


def test_import_manifest_missing_hash_rejected(client):
    """Verifies that candidate entry missing mandatory 'sequence_sha256' field fails."""
    gen_id = "gen_no_hash_026"
    _seed_test_generation_job(generation_id=gen_id)

    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w") as zf:
        manifest = {
            "generation_id": gen_id,
            "candidates": [
                {
                    "candidate_id": "cand_native_001",
                    "sequence": SEQ_TARGET,
                    # sequence_sha256 omitted
                    "structure_file": "cand_native_001.pdb",
                }
            ],
        }
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("cand_native_001.pdb", _build_simulated_pdb(SEQ_TARGET))

    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("no_hash.zip", bio.getvalue(), "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "failed"
    assert "missing mandatory 'sequence_sha256'" in data["items"][0]["error_message"]


def test_import_pdb_multiple_models_rejected(client):
    """Verifies that PDB containing multiple MODEL/ENDMDL records is rejected as ambiguous."""
    gen_id = "gen_multi_model_027"
    _seed_test_generation_job(generation_id=gen_id)

    model1 = f"MODEL        1\n{_build_simulated_pdb(SEQ_TARGET)}ENDMDL\n"
    model2 = f"MODEL        2\n{_build_simulated_pdb(SEQ_TARGET)}ENDMDL\n"
    multi_model_pdb = model1 + model2

    candidates = [
        {
            "candidate_id": "cand_native_001",
            "sequence": SEQ_TARGET,
            "pdb_content": multi_model_pdb,
        }
    ]
    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=candidates,
    )
    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("multi_model.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "failed"
    assert "Ambiguous multi-model PDB structure" in data["items"][0]["error_message"]


def test_import_pdb_single_model_accepted(client):
    """Verifies that PDB with an explicit single MODEL 1 ... ENDMDL is accepted."""
    gen_id = "gen_single_model_028"
    _seed_test_generation_job(generation_id=gen_id)

    single_model_pdb = f"MODEL        1\n{_build_simulated_pdb(SEQ_TARGET)}ENDMDL\n"
    candidates = [
        {
            "candidate_id": "cand_native_001",
            "sequence": SEQ_TARGET,
            "pdb_content": single_model_pdb,
        }
    ]
    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=candidates,
    )
    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("single_model.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "completed"
    assert data["imported_count"] == 1


def test_import_pdb_conflicting_residue_identities_rejected(client):
    """Verifies that conflicting residue names for the same position are rejected as ambiguous."""
    gen_id = "gen_conflict_res_029"
    _seed_test_generation_job(generation_id=gen_id)

    # Line 1: ALA at pos 1, Line 2: GLY at pos 1
    pdb_lines = [
        "HEADER    CONFLICTING RESIDUE NAMES\n",
        "ATOM      1  CA  ALA A   1       1.500   0.800   0.200  1.00 88.00           C\n",
        "ATOM      2  CA  GLY A   1       1.500   0.800   0.200  1.00 88.00           C\n",
    ]
    for res_idx, aa in enumerate(SEQ_TARGET[1:], start=2):
        res_3 = ONE_TO_THREE.get(aa, "ALA")
        x = float(res_idx * 1.5)
        y = float(res_idx * 0.8)
        z = float(res_idx * 0.2)
        pdb_lines.append(
            f"ATOM  {res_idx + 1:5d}  CA  {res_3:3s} A{res_idx:4d}    {x:8.3f}{y:8.3f}{z:8.3f}  1.00 88.00           C\n"
        )
    pdb_lines.append("TER\nEND\n")

    candidates = [
        {
            "candidate_id": "cand_native_001",
            "sequence": SEQ_TARGET,
            "pdb_content": "".join(pdb_lines),
        }
    ]
    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=candidates,
    )
    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("conflict.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "failed"
    assert "Conflicting residue identities" in data["items"][0]["error_message"]


def test_import_pdb_altloc_selection_highest_occupancy(client):
    """Verifies that the alternate conformer with the highest occupancy is selected."""
    gen_id = "gen_altloc_occ_030"
    _seed_test_generation_job(generation_id=gen_id)

    res1_3 = ONE_TO_THREE.get(SEQ_TARGET[0], "ASN")
    # Conformer A has occupancy 0.30, pLDDT 70.00
    # Conformer B has occupancy 0.70, pLDDT 95.00
    pdb_lines = [
        "HEADER    ALTLOC OCCUPANCY SELECTION\n",
        f"ATOM      1  CA A{res1_3:3s} A   1       1.500   0.800   0.200  0.30 70.00           C\n",
        f"ATOM      2  CA B{res1_3:3s} A   1       1.550   0.820   0.210  0.70 95.00           C\n",
    ]
    for res_idx, aa in enumerate(SEQ_TARGET[1:], start=2):
        res_3 = ONE_TO_THREE.get(aa, "ALA")
        x = float(res_idx * 1.5)
        y = float(res_idx * 0.8)
        z = float(res_idx * 0.2)
        pdb_lines.append(
            f"ATOM  {res_idx + 1:5d}  CA  {res_3:3s} A{res_idx:4d}    {x:8.3f}{y:8.3f}{z:8.3f}  1.00 95.00           C\n"
        )
    pdb_lines.append("TER\nEND\n")

    candidates = [
        {
            "candidate_id": "cand_native_001",
            "sequence": SEQ_TARGET,
            "pdb_content": "".join(pdb_lines),
        }
    ]
    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=candidates,
    )
    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("altloc_occ.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "completed"
    # Because B (95.0) was chosen for residue 1 (and all others are 95.0), mean_plddt is exactly 95.0
    assert data["items"][0]["mean_plddt"] == 95.0


def test_import_pdb_altloc_equal_occupancy_deterministic_tie_breaker(client):
    """Verifies that equal occupancy tie is broken alphabetically by altLoc."""
    gen_id = "gen_altloc_tie_031"
    _seed_test_generation_job(generation_id=gen_id)

    res1_3 = ONE_TO_THREE.get(SEQ_TARGET[0], "ASN")
    # Conformer A has occupancy 0.50, pLDDT 80.00
    # Conformer B has occupancy 0.50, pLDDT 90.00
    # Conformer A must win tie-breaker alphabetically ('A' < 'B')
    pdb_lines = [
        "HEADER    ALTLOC TIE BREAKER\n",
        f"ATOM      1  CA A{res1_3:3s} A   1       1.500   0.800   0.200  0.50 80.00           C\n",
        f"ATOM      2  CA B{res1_3:3s} A   1       1.550   0.820   0.210  0.50 90.00           C\n",
    ]
    for res_idx, aa in enumerate(SEQ_TARGET[1:], start=2):
        res_3 = ONE_TO_THREE.get(aa, "ALA")
        x = float(res_idx * 1.5)
        y = float(res_idx * 0.8)
        z = float(res_idx * 0.2)
        pdb_lines.append(
            f"ATOM  {res_idx + 1:5d}  CA  {res_3:3s} A{res_idx:4d}    {x:8.3f}{y:8.3f}{z:8.3f}  1.00 80.00           C\n"
        )
    pdb_lines.append("TER\nEND\n")

    candidates = [
        {
            "candidate_id": "cand_native_001",
            "sequence": SEQ_TARGET,
            "pdb_content": "".join(pdb_lines),
        }
    ]
    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=candidates,
    )
    response = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("altloc_tie.zip", zip_bytes, "application/zip")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "completed"
    # Conformer A (80.00) selected -> overall mean is 80.0
    assert data["items"][0]["mean_plddt"] == 80.0


def test_colab_import_temp_dir_cleanup_on_success(client):
    """Verifies that temporary directory is purged after successful import."""
    import tempfile
    gen_id = "gen_cleanup_success_032"
    _seed_test_generation_job(generation_id=gen_id)

    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=[{"candidate_id": "cand_native_001", "sequence": SEQ_TARGET}],
    )
    client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("cleanup.zip", zip_bytes, "application/zip")},
    )

    temp_root = Path(tempfile.gettempdir())
    leftovers = list(temp_root.glob("ipdp2_colab_import_*"))
    assert len(leftovers) == 0


def test_colab_import_temp_dir_cleanup_on_failure(client, monkeypatch):
    """Verifies that temporary directory is purged after failed upload / HTTP 413."""
    import tempfile
    gen_id = "gen_cleanup_fail_033"
    _seed_test_generation_job(generation_id=gen_id)

    monkeypatch.setattr(colab_service, "max_upload_size", 100)
    zip_bytes = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=[{"candidate_id": "cand_native_001", "sequence": SEQ_TARGET}],
    )

    client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("cleanup_fail.zip", zip_bytes, "application/zip")},
    )

    temp_root = Path(tempfile.gettempdir())
    leftovers = list(temp_root.glob("ipdp2_colab_import_*"))
    assert len(leftovers) == 0


# =============================================================================
# Stage 2B Step 4F: Strict MODEL / ENDMDL Boundary Tests
# =============================================================================

def test_pdb_boundary_ordinary_pdb_without_model_accepted():
    """1. Ordinary PDB without MODEL/ENDMDL is accepted subject to structural validation."""
    pdb_text = _build_simulated_pdb(SEQ_TARGET, chain_id="A", mean_plddt=88.5)
    assert "MODEL" not in pdb_text
    assert "ENDMDL" not in pdb_text
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is True
    assert chain == "A"
    assert err is None
    assert abs(plddt - 88.5) < 1.0


def test_pdb_boundary_one_valid_model_endmdl_pair_accepted():
    """2. One valid MODEL/ENDMDL pair is accepted."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A", mean_plddt=90.0)
    pdb_lines = [
        "HEADER    TEST SINGLE MODEL\n",
        "MODEL        1\n",
        atom_stream,
        "ENDMDL\n",
        "END\n",
    ]
    pdb_text = "".join(pdb_lines)
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is True
    assert chain == "A"
    assert err is None
    assert abs(plddt - 90.0) < 1.0


def test_pdb_boundary_atom_before_model_rejected():
    """3. ATOM before MODEL is rejected and atoms are not combined."""
    res1_3 = ONE_TO_THREE.get(SEQ_TARGET[0], "ASN")
    stray_atom = f"ATOM      1  CA  {res1_3:3s} A   1       1.500   0.800   0.200  1.00 85.00           C\n"
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    pdb_text = stray_atom + "MODEL        1\n" + atom_stream + "ENDMDL\n"
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "precedes explicit MODEL record" in err


def test_pdb_boundary_model_without_endmdl_rejected():
    """4. Explicit MODEL block without ENDMDL before EOF is rejected."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    pdb_text = "MODEL        1\n" + atom_stream
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "was not terminated by an ENDMDL record" in err


def test_pdb_boundary_endmdl_without_model_rejected():
    """5. ENDMDL without an open MODEL is rejected."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    # Case 5a: ENDMDL before any MODEL
    pdb_text_a = "ENDMDL\n" + atom_stream
    ok_a, _, _, err_a = colab_service._parse_and_validate_structure_chains(pdb_text_a, SEQ_TARGET)
    assert ok_a is False
    assert "without preceding MODEL record" in err_a

    # Case 5b: Duplicate ENDMDL after model is already closed
    pdb_text_b = "MODEL        1\n" + atom_stream + "ENDMDL\nENDMDL\n"
    ok_b, _, _, err_b = colab_service._parse_and_validate_structure_chains(pdb_text_b, SEQ_TARGET)
    assert ok_b is False
    assert "when no MODEL block is currently open" in err_b


def test_pdb_boundary_atom_after_endmdl_rejected():
    """6. ATOM after ENDMDL is rejected and not silently ignored."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    res1_3 = ONE_TO_THREE.get(SEQ_TARGET[0], "ASN")
    trailing_atom = f"ATOM    999  CA  {res1_3:3s} A   1       1.500   0.800   0.200  1.00 85.00           C\n"
    pdb_text = "MODEL        1\n" + atom_stream + "ENDMDL\n" + trailing_atom
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "after explicit MODEL was closed" in err


def test_pdb_boundary_nested_model_rejected():
    """7. Nested MODEL record inside an open model block is rejected."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    pdb_text = "MODEL        1\n" + atom_stream + "MODEL        2\nENDMDL\n"
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "nested MODEL record encountered" in err


def test_pdb_boundary_two_model_blocks_rejected():
    """8. Files containing multiple MODEL blocks are rejected as ambiguous multi-model."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    pdb_text = "MODEL        1\n" + atom_stream + "ENDMDL\nMODEL        2\n" + atom_stream + "ENDMDL\n"
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "repeated MODEL record encountered" in err or "multi-model" in err


def test_pdb_boundary_explicit_model_no_atoms_rejected():
    """9. Explicit MODEL with zero ATOM records is rejected."""
    pdb_text = "MODEL        1\nREMARK Empty model\nENDMDL\n"
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "contains zero ATOM records" in err


def test_pdb_boundary_existing_esmfold_pdb_fixture_accepted():
    """10. Existing valid simulated ESMFold PDB fixture is accepted."""
    pdb_text = _build_simulated_pdb(SEQ_TARGET, chain_id="A", mean_plddt=87.5)
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is True
    assert chain == "A"
    assert err is None
    assert plddt > 80.0


def test_pdb_boundary_failed_malformed_reimport_preserves_valid_prediction(client):
    """12. Failed malformed re-import (e.g. ATOM before MODEL) does not overwrite existing valid prediction."""
    gen_id = "gen_boundary_reimport_protect_034"
    _seed_test_generation_job(generation_id=gen_id)

    # Step 1: Initial successful import with valid PDB
    valid_pdb = _build_simulated_pdb(SEQ_TARGET, chain_id="A", mean_plddt=92.0)
    zip_bytes_1 = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=[{"candidate_id": "cand_native_001", "sequence": SEQ_TARGET, "pdb_content": valid_pdb}],
    )
    resp1 = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("initial_valid.zip", zip_bytes_1, "application/zip")},
    )
    assert resp1.status_code == 200
    assert resp1.json()["status"] == "completed"

    gen_record = generation_service.get_generation(gen_id)
    cand_rec = next(c for c in gen_record.candidates if c.candidate_id == "cand_native_001")
    assert cand_rec.structure_prediction_status == "completed"
    assert cand_rec.predicted_structure_path is not None
    orig_path = cand_rec.predicted_structure_path
    orig_file = (colab_service.predicted_structures_dir / orig_path).resolve()
    orig_mtime = orig_file.stat().st_mtime_ns
    orig_plddt = cand_rec.structural_metrics.mean_plddt

    # Step 2: Second import with malformed model boundary (ATOM before MODEL)
    res1_3 = ONE_TO_THREE.get(SEQ_TARGET[0], "ASN")
    stray_atom = f"ATOM      1  CA  {res1_3:3s} A   1       1.500   0.800   0.200  1.00 85.00           C\n"
    malformed_pdb = stray_atom + "MODEL        1\n" + valid_pdb + "ENDMDL\n"

    zip_bytes_2 = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=[{"candidate_id": "cand_native_001", "sequence": SEQ_TARGET, "pdb_content": malformed_pdb}],
    )
    resp2 = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("malformed_boundary.zip", zip_bytes_2, "application/zip")},
    )
    assert resp2.status_code == 200
    data2 = resp2.json()
    assert data2["status"] == "failed"
    assert data2["failed_count"] == 1
    assert "precedes explicit MODEL" in data2["items"][0]["error_message"]

    # Step 3: Verify candidate remains completed, path intact, content untouched, metrics preserved
    gen_record_after = generation_service.get_generation(gen_id)
    cand_after = next(c for c in gen_record_after.candidates if c.candidate_id == "cand_native_001")
    assert cand_after.structure_prediction_status == "completed"
    assert cand_after.predicted_structure_path == orig_path
    assert (colab_service.predicted_structures_dir / orig_path).resolve().stat().st_mtime_ns == orig_mtime
    assert cand_after.structural_metrics.mean_plddt == orig_plddt


# =============================================================================
# Stage 2B Step 4J: Strict Fixed-Column MODEL and ENDMDL Record Syntax Tests
# =============================================================================

def test_pdb_syntax_valid_model_serial_one_accepted():
    """1. Valid standard fixed-column 'MODEL        1' record (cols 1-14) is accepted."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A", mean_plddt=89.0)
    pdb_text = "MODEL        1\n" + atom_stream + "ENDMDL\n"
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is True
    assert chain == "A"
    assert err is None
    assert abs(plddt - 89.0) < 1.0


def test_pdb_syntax_model_serial_too_early_rejected():
    """2. 'MODEL 1' is rejected because the serial is placed too early before column 11."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    pdb_text = "MODEL 1\n" + atom_stream + "ENDMDL\n"
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "model serial '1' placed too early; serial must be in columns 11-14" in err


def test_pdb_syntax_model_cols_7_to_10_not_blank_rejected():
    """3. 'MODEL   1     ' is rejected because columns 7-10 are not blank spaces."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    pdb_text = "MODEL   1     \n" + atom_stream + "ENDMDL\n"
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "columns 7-10 must be blank spaces" in err


def test_pdb_syntax_model_serial_in_wrong_column_rejected():
    """4. Serial placed in another incorrect column (e.g. column 15) is rejected."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    pdb_text = "MODEL              1\n" + atom_stream + "ENDMDL\n"
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "columns 11-14 missing model serial number" in err


def test_pdb_syntax_bare_model_rejected():
    """5. Bare MODEL record without serial number is rejected."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    pdb_text = "MODEL\n" + atom_stream + "ENDMDL\n"
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "missing model serial number (bare MODEL record)" in err


def test_pdb_syntax_missing_model_serial_rejected():
    """6. MODEL record with spaces only ('MODEL      ') is rejected."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    pdb_text = "MODEL      \n" + atom_stream + "ENDMDL\n"
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "missing model serial number" in err


def test_pdb_syntax_model_non_numeric_serial_in_cols_11_to_14_rejected():
    """7. MODEL record with non-numeric serial in columns 11-14 ('MODEL     nons') is rejected."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    pdb_text = "MODEL     nons\n" + atom_stream + "ENDMDL\n"
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "columns 11-14 model serial 'nons' is non-numeric" in err


def test_pdb_syntax_unexpected_model_serial_rejected():
    """8. Unexpected model serial numbers (2, 0, -1) are rejected under single-structure policy."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    # Case 8a: Serial 2
    pdb_text_2 = "MODEL        2\n" + atom_stream + "ENDMDL\n"
    ok2, _, _, err2 = colab_service._parse_and_validate_structure_chains(pdb_text_2, SEQ_TARGET)
    assert ok2 is False
    assert "expected model serial 1 for single-structure import, but got 2" in err2

    # Case 8b: Serial 0
    pdb_text_0 = "MODEL        0\n" + atom_stream + "ENDMDL\n"
    ok0, _, _, err0 = colab_service._parse_and_validate_structure_chains(pdb_text_0, SEQ_TARGET)
    assert ok0 is False
    assert "expected model serial 1 for single-structure import, but got 0" in err0

    # Case 8c: Serial -1
    pdb_text_neg = "MODEL       -1\n" + atom_stream + "ENDMDL\n"
    ok_neg, _, _, err_neg = colab_service._parse_and_validate_structure_chains(pdb_text_neg, SEQ_TARGET)
    assert ok_neg is False
    assert "expected model serial 1 for single-structure import, but got -1" in err_neg


def test_pdb_syntax_tab_separated_model_rejected():
    """9. Tab-separated malformed MODEL record ('MODEL\\t1') is rejected."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    pdb_text = "MODEL\t1\n" + atom_stream + "ENDMDL\n"
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "tabs are not permitted in PDB record format" in err


def test_pdb_syntax_trailing_content_after_col_14_rejected():
    """10. Non-whitespace trailing content after column 14 ('MODEL        1 extra') is rejected."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    pdb_text = "MODEL        1 extra\n" + atom_stream + "ENDMDL\n"
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "unexpected trailing characters 'extra' after column 14" in err


def test_pdb_syntax_malformed_endmdl_record_name_rejected():
    """11. Malformed ENDMDL record name with trailing characters (e.g. 'ENDMDL_EXTRA') is rejected."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    pdb_text = "MODEL        1\n" + atom_stream + "ENDMDL_EXTRA\n"
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "unexpected trailing characters '_EXTRA' in record name field" in err


def test_pdb_syntax_models_and_modeling_not_mistaken_for_model_records():
    """12. Lines beginning with 'MODELS' or 'MODELING' are not mistaken for MODEL records."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A", mean_plddt=88.0)
    # Case 12a: In header/remarks before explicit MODEL 1
    pdb_text_a = (
        "HEADER    COMPUTATIONAL BIOLOGY\n"
        "MODELS    ENSEMBLE COMPUTED BY ESMFOLD\n"
        "MODELING  FRAMEWORK VERSION 2.0\n"
        "MODEL        1\n"
        + atom_stream
        + "ENDMDL\n"
    )
    ok_a, chain_a, plddt_a, err_a = colab_service._parse_and_validate_structure_chains(pdb_text_a, SEQ_TARGET)
    assert ok_a is True
    assert chain_a == "A"
    assert err_a is None

    # Case 12b: In ordinary PDB without MODEL/ENDMDL
    pdb_text_b = (
        "HEADER    ORDINARY STRUCTURE\n"
        "MODELS    ALL CONFIRM HOMOLOGY\n"
        + atom_stream
    )
    ok_b, chain_b, plddt_b, err_b = colab_service._parse_and_validate_structure_chains(pdb_text_b, SEQ_TARGET)
    assert ok_b is True
    assert chain_b == "A"
    assert err_b is None


def test_pdb_syntax_malformed_reimport_preserves_valid_prediction(client):
    """13. Failed malformed syntax re-import ('MODEL 1') preserves existing valid prediction."""
    gen_id = "gen_syntax_reimport_protect_035"
    _seed_test_generation_job(generation_id=gen_id)

    # Step 1: Initial successful import with valid PDB
    valid_pdb = _build_simulated_pdb(SEQ_TARGET, chain_id="A", mean_plddt=94.0)
    zip_bytes_1 = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=[{"candidate_id": "cand_native_001", "sequence": SEQ_TARGET, "pdb_content": valid_pdb}],
    )
    resp1 = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("initial_valid.zip", zip_bytes_1, "application/zip")},
    )
    assert resp1.status_code == 200
    assert resp1.json()["status"] == "completed"

    gen_record = generation_service.get_generation(gen_id)
    cand_rec = next(c for c in gen_record.candidates if c.candidate_id == "cand_native_001")
    assert cand_rec.structure_prediction_status == "completed"
    orig_path = cand_rec.predicted_structure_path
    orig_file = (colab_service.predicted_structures_dir / orig_path).resolve()
    orig_mtime = orig_file.stat().st_mtime_ns
    orig_plddt = cand_rec.structural_metrics.mean_plddt

    # Step 2: Second import with malformed MODEL syntax ('MODEL 1', serial placed too early)
    malformed_pdb = "MODEL 1\n" + valid_pdb + "ENDMDL\n"
    zip_bytes_2 = _build_colab_results_zip_bytes(
        batch_id=f"batch-export-{gen_id}",
        generation_id=gen_id,
        candidates=[{"candidate_id": "cand_native_001", "sequence": SEQ_TARGET, "pdb_content": malformed_pdb}],
    )
    resp2 = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("syntax_fail.zip", zip_bytes_2, "application/zip")},
    )
    assert resp2.status_code == 200
    data2 = resp2.json()
    assert data2["status"] == "failed"
    assert data2["failed_count"] == 1
    assert "model serial '1' placed too early" in data2["items"][0]["error_message"]

    # Step 3: Verify candidate remains completed, path intact, content untouched, metrics preserved
    gen_record_after = generation_service.get_generation(gen_id)
    cand_after = next(c for c in gen_record_after.candidates if c.candidate_id == "cand_native_001")
    assert cand_after.structure_prediction_status == "completed"
    assert cand_after.predicted_structure_path == orig_path
    assert (colab_service.predicted_structures_dir / orig_path).resolve().stat().st_mtime_ns == orig_mtime
    assert cand_after.structural_metrics.mean_plddt == orig_plddt


# =============================================================================
# Stage 2B Step 4K: MODEL Serial Exact Right-Alignment and Format Tests
# =============================================================================

def test_pdb_syntax_exact_right_aligned_serial_accepted():
    """1. Exactly right-aligned serial field '   1' is accepted."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A", mean_plddt=91.0)
    pdb_text = "MODEL        1\n" + atom_stream + "ENDMDL\n"
    assert pdb_text[10:14] == "   1"
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is True
    assert chain == "A"
    assert err is None


def test_pdb_syntax_left_aligned_serial_rejected():
    """2. Left-aligned serial field '1   ' in columns 11-14 is rejected."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    pdb_text = "MODEL     1   \n" + atom_stream + "ENDMDL\n"
    assert pdb_text[10:14] == "1   "
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "columns 11-14 model serial '1   ' is left-aligned; expected right-aligned '   1'" in err


def test_pdb_syntax_misaligned_serial_rejected():
    """3. Misaligned serial field '  1 ' in columns 11-14 is rejected."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    pdb_text = "MODEL       1 \n" + atom_stream + "ENDMDL\n"
    assert pdb_text[10:14] == "  1 "
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "columns 11-14 model serial '  1 ' is incorrectly positioned; expected right-aligned '   1'" in err


def test_pdb_syntax_signed_serial_rejected():
    """4. Signed serial field '+1  ' in columns 11-14 is rejected."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    pdb_text = "MODEL     +1  \n" + atom_stream + "ENDMDL\n"
    assert pdb_text[10:14] == "+1  "
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "columns 11-14 model serial '+1  ' is signed" in err


def test_pdb_syntax_zero_padded_serial_rejected():
    """5. Zero-padded serial field '001 ' in columns 11-14 is rejected."""
    atom_stream = _build_simulated_pdb(SEQ_TARGET, chain_id="A")
    pdb_text = "MODEL     001 \n" + atom_stream + "ENDMDL\n"
    assert pdb_text[10:14] == "001 "
    ok, chain, plddt, err = colab_service._parse_and_validate_structure_chains(pdb_text, SEQ_TARGET)
    assert ok is False
    assert err is not None
    assert "columns 11-14 model serial '001 ' is an invalid zero-padded representation" in err


# =============================================================================
# Stage 7B: ZIP Archive Duplicate-Basename Ambiguity Hardening Tests
# =============================================================================

def _make_manifest_dict(generation_id: str, entries: list[dict]) -> dict:
    return {
        "batch_id": f"batch-export-{generation_id}",
        "generation_id": generation_id,
        "predictor_name": "esmfold",
        "predictor_version": "esm-2.0.0",
        "checkpoint_version": "esmfold_v1",
        "candidates": entries,
    }


def _make_manifest_entry(
    candidate_id: str,
    sequence: str,
    structure_file: str,
    mean_plddt: float = 85.0,
) -> dict:
    return {
        "candidate_id": candidate_id,
        "target_id": "struct_1l2y_test",
        "sequence": sequence,
        "sequence_sha256": hashlib.sha256(sequence.encode("utf-8")).hexdigest(),
        "structure_file": structure_file,
        "confidence": {
            "plddt_source": "direct_output",
            "mean_plddt": mean_plddt,
        },
    }


def _isolate_colab_dirs(monkeypatch, tmp_path: Path) -> Path:
    pred_dir = tmp_path / "predicted_structures"
    exports_dir = tmp_path / "exports"
    pred_dir.mkdir(parents=True, exist_ok=True)
    exports_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(colab_service, "predicted_structures_dir", pred_dir)
    monkeypatch.setattr(colab_service, "exports_dir", exports_dir)
    return pred_dir


def test_zip_manifest_missing_behavior_preserved(client, monkeypatch, tmp_path):
    """Manifest absence continues to return HTTP 400 with missing-manifest message."""
    _isolate_colab_dirs(monkeypatch, tmp_path)
    gen_id = "gen_ambig_no_manifest"
    _seed_test_generation_job(generation_id=gen_id)

    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("cand_native_001.pdb", _build_simulated_pdb(SEQ_TARGET))

    res = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("no_manifest.zip", bio.getvalue(), "application/zip")},
    )
    assert res.status_code == 400
    assert "missing mandatory 'manifest.json'" in res.json()["detail"]


def test_zip_manifest_single_nested_accepted(client, monkeypatch, tmp_path):
    """Exactly one nested manifest.json in a subdirectory is accepted."""
    _isolate_colab_dirs(monkeypatch, tmp_path)
    gen_id = "gen_ambig_one_nested_manifest"
    _seed_test_generation_job(generation_id=gen_id)

    manifest = _make_manifest_dict(
        gen_id,
        [_make_manifest_entry("cand_native_001", SEQ_TARGET, "cand_native_001.pdb", mean_plddt=86.0)],
    )
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("bundle_dir/manifest.json", json.dumps(manifest))
        zf.writestr("bundle_dir/cand_native_001.pdb", _build_simulated_pdb(SEQ_TARGET, mean_plddt=86.0))

    res = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("single_nested_manifest.zip", bio.getvalue(), "application/zip")},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["imported_count"] == 1
    assert data["status"] == "completed"


def test_zip_manifest_multiple_nested_rejected_400_and_cleaned_up(client, monkeypatch, tmp_path):
    """Multiple nested manifests without root manifest.json are rejected with HTTP 400 and temp dir cleaned."""
    import tempfile

    pred_dir = _isolate_colab_dirs(monkeypatch, tmp_path)
    gen_id = "gen_ambig_multi_manifest"
    _seed_test_generation_job(generation_id=gen_id)

    m1 = _make_manifest_dict(gen_id, [_make_manifest_entry("cand_native_001", SEQ_TARGET, "cand_native_001.pdb")])
    m2 = _make_manifest_dict(gen_id, [_make_manifest_entry("cand_native_001", SEQ_TARGET, "cand_native_001.pdb")])

    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("run_a/manifest.json", json.dumps(m1))
        zf.writestr("run_a/cand_native_001.pdb", _build_simulated_pdb(SEQ_TARGET))
        zf.writestr("run_b/manifest.json", json.dumps(m2))

    res = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("multi_manifest.zip", bio.getvalue(), "application/zip")},
    )
    assert res.status_code == 400
    detail = res.json()["detail"]
    assert "Ambiguous archive member 'manifest.json'" in detail
    assert "unambiguous" in detail.lower()
    assert "ipdp2_colab_import_" not in detail
    assert not (pred_dir / gen_id).exists()
    assert list(Path(tempfile.gettempdir()).glob("ipdp2_colab_import_*")) == []


def test_zip_manifest_root_exact_path_precedes_nested_duplicate(client, monkeypatch, tmp_path):
    """Root manifest.json takes precedence over an unrelated nested manifest.json."""
    _isolate_colab_dirs(monkeypatch, tmp_path)
    gen_id = "gen_ambig_root_manifest"
    _seed_test_generation_job(generation_id=gen_id)

    root_manifest = _make_manifest_dict(
        gen_id,
        [_make_manifest_entry("cand_native_001", SEQ_TARGET, "cand_native_001.pdb", mean_plddt=89.0)],
    )
    nested_manifest = _make_manifest_dict(
        "wrong_generation_id",
        [_make_manifest_entry("cand_native_001", SEQ_TARGET, "cand_native_001.pdb", mean_plddt=50.0)],
    )

    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(root_manifest))
        zf.writestr("cand_native_001.pdb", _build_simulated_pdb(SEQ_TARGET, mean_plddt=89.0))
        zf.writestr("extra/manifest.json", json.dumps(nested_manifest))

    res = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("root_precedence.zip", bio.getvalue(), "application/zip")},
    )
    assert res.status_code == 200
    assert res.json()["imported_count"] == 1
    assert res.json()["items"][0]["mean_plddt"] == pytest.approx(89.0, abs=0.5)


def test_zip_structure_unique_recursive_fallback_accepted(client, monkeypatch, tmp_path):
    """Unique recursive basename match succeeds when relative path is absent."""
    _isolate_colab_dirs(monkeypatch, tmp_path)
    gen_id = "gen_ambig_unique_struct_fallback"
    _seed_test_generation_job(generation_id=gen_id)

    manifest = _make_manifest_dict(
        gen_id,
        [_make_manifest_entry("cand_native_001", SEQ_TARGET, "cand_native_001.pdb", mean_plddt=84.0)],
    )
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("deep/nested/cand_native_001.pdb", _build_simulated_pdb(SEQ_TARGET, mean_plddt=84.0))

    res = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("unique_fallback.zip", bio.getvalue(), "application/zip")},
    )
    assert res.status_code == 200
    assert res.json()["imported_count"] == 1


def test_zip_structure_multiple_basename_matches_rejected_400_no_partial_persist(client, monkeypatch, tmp_path):
    """Duplicate candidate PDB basenames during recursive fallback reject with HTTP 400 and clean up."""
    import tempfile

    pred_dir = _isolate_colab_dirs(monkeypatch, tmp_path)
    gen_id = "gen_ambig_multi_struct"
    _seed_test_generation_job(generation_id=gen_id)

    # First candidate has an exact valid file; second candidate has ambiguous fallback basenames
    manifest = _make_manifest_dict(
        gen_id,
        [
            _make_manifest_entry("cand_native_001", SEQ_TARGET, "exact_native.pdb", mean_plddt=88.0),
            _make_manifest_entry("cand_novel_002", SEQ_NOVEL_1, "dup_cand.pdb", mean_plddt=79.0),
        ],
    )
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("exact_native.pdb", _build_simulated_pdb(SEQ_TARGET, mean_plddt=88.0))
        zf.writestr("dir_a/dup_cand.pdb", _build_simulated_pdb(SEQ_NOVEL_1, mean_plddt=79.0))
        zf.writestr("dir_b/dup_cand.pdb", _build_simulated_pdb(SEQ_NOVEL_1, mean_plddt=61.0))

    res = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("dup_basename.zip", bio.getvalue(), "application/zip")},
    )
    assert res.status_code == 400
    detail = res.json()["detail"]
    assert "Ambiguous archive member 'dup_cand.pdb'" in detail
    assert "unambiguous" in detail.lower()
    assert "ipdp2_colab_import_" not in detail
    assert str(tmp_path) not in detail
    # Ensure no partial PDB artifacts were written for cand_native_001
    assert not (pred_dir / gen_id).exists()
    # Ensure no prediction records were imported into DB/status
    status_res = client.get(f"/api/generation/{gen_id}/import/colab/status")
    assert status_res.status_code == 200
    assert status_res.json()["structures_predicted"] == 0
    assert status_res.json()["status"] == "not_imported"
    assert list(Path(tempfile.gettempdir()).glob("ipdp2_colab_import_*")) == []


def test_zip_structure_multiple_alt_canonical_matches_rejected_400(client, monkeypatch, tmp_path):
    """Multiple recursive matches for canonical_cid[:17].pdb are rejected with HTTP 400."""
    import tempfile

    pred_dir = _isolate_colab_dirs(monkeypatch, tmp_path)
    gen_id = "gen_ambig_multi_alt"
    gen_resp = _seed_test_generation_job(generation_id=gen_id)

    cand_hash = hashlib.sha256(SEQ_TARGET.encode("utf-8")).hexdigest()
    canonical_cid = f"cand_{cand_hash}"
    gen_resp.candidates[0].candidate_id = canonical_cid
    alt_fname = f"{canonical_cid[:17]}.pdb"

    manifest = _make_manifest_dict(
        gen_id,
        [_make_manifest_entry(canonical_cid, SEQ_TARGET, "nonexistent_ref.pdb", mean_plddt=85.0)],
    )
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr(f"alt_1/{alt_fname}", _build_simulated_pdb(SEQ_TARGET, mean_plddt=85.0))
        zf.writestr(f"alt_2/{alt_fname}", _build_simulated_pdb(SEQ_TARGET, mean_plddt=72.0))

    res = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("dup_alt.zip", bio.getvalue(), "application/zip")},
    )
    assert res.status_code == 400
    detail = res.json()["detail"]
    assert f"Ambiguous archive member '{alt_fname}'" in detail
    assert "unambiguous" in detail.lower()
    assert not (pred_dir / gen_id).exists()
    assert list(Path(tempfile.gettempdir()).glob("ipdp2_colab_import_*")) == []


def test_zip_structure_unique_alt_canonical_match_accepted(client, monkeypatch, tmp_path):
    """Unique recursive match for canonical_cid[:17].pdb succeeds when structure_file ref differs."""
    _isolate_colab_dirs(monkeypatch, tmp_path)
    gen_id = "gen_ambig_unique_alt"
    gen_resp = _seed_test_generation_job(generation_id=gen_id)

    cand_hash = hashlib.sha256(SEQ_TARGET.encode("utf-8")).hexdigest()
    canonical_cid = f"cand_{cand_hash}"
    gen_resp.candidates[0].candidate_id = canonical_cid
    alt_fname = f"{canonical_cid[:17]}.pdb"

    manifest = _make_manifest_dict(
        gen_id,
        [_make_manifest_entry(canonical_cid, SEQ_TARGET, "nonexistent_ref.pdb", mean_plddt=87.0)],
    )
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr(f"colab_out/{alt_fname}", _build_simulated_pdb(SEQ_TARGET, mean_plddt=87.0))

    res = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("unique_alt.zip", bio.getvalue(), "application/zip")},
    )
    assert res.status_code == 200
    assert res.json()["imported_count"] == 1


def test_zip_structure_nested_manifest_base_dir_overrides_duplicate_basename(client, monkeypatch, tmp_path):
    """Exact path relative to a nested manifest.json directory precedes duplicate basenames elsewhere."""
    _isolate_colab_dirs(monkeypatch, tmp_path)
    gen_id = "gen_ambig_nested_base_dir"
    _seed_test_generation_job(generation_id=gen_id)

    manifest = _make_manifest_dict(
        gen_id,
        [_make_manifest_entry("cand_native_001", SEQ_TARGET, "cand_native_001.pdb", mean_plddt=93.0)],
    )
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("bundle/manifest.json", json.dumps(manifest))
        zf.writestr("bundle/cand_native_001.pdb", _build_simulated_pdb(SEQ_TARGET, mean_plddt=93.0))
        zf.writestr("stale_copy/cand_native_001.pdb", _build_simulated_pdb(SEQ_NOVEL_1, mean_plddt=41.0))

    res = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("nested_base_precedence.zip", bio.getvalue(), "application/zip")},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["imported_count"] == 1
    assert data["items"][0]["mean_plddt"] == pytest.approx(93.0, abs=0.5)


def test_zip_structure_exact_relative_path_overrides_duplicate_basename(client, monkeypatch, tmp_path):
    """Exact relative structure_file path resolves deterministically even when another folder has the same basename."""
    _isolate_colab_dirs(monkeypatch, tmp_path)
    gen_id = "gen_ambig_exact_rel_path"
    _seed_test_generation_job(generation_id=gen_id)

    manifest = _make_manifest_dict(
        gen_id,
        [_make_manifest_entry("cand_native_001", SEQ_TARGET, "selected/model.pdb", mean_plddt=91.0)],
    )
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("selected/model.pdb", _build_simulated_pdb(SEQ_TARGET, mean_plddt=91.0))
        zf.writestr("unrelated/model.pdb", _build_simulated_pdb(SEQ_NOVEL_1, mean_plddt=42.0))

    res = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("exact_rel_path.zip", bio.getvalue(), "application/zip")},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["imported_count"] == 1
    assert data["items"][0]["mean_plddt"] == pytest.approx(91.0, abs=0.5)


def test_zip_structure_missing_file_behavior_unchanged(client, monkeypatch, tmp_path):
    """Zero matches for structure_file preserves existing failed item behavior (HTTP 200, failed_count=1)."""
    _isolate_colab_dirs(monkeypatch, tmp_path)
    gen_id = "gen_ambig_zero_matches"
    _seed_test_generation_job(generation_id=gen_id)

    manifest = _make_manifest_dict(
        gen_id,
        [_make_manifest_entry("cand_native_001", SEQ_TARGET, "missing_only.pdb")],
    )
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr("other_candidate.pdb", _build_simulated_pdb(SEQ_NOVEL_1))

    res = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("zero_matches.zip", bio.getvalue(), "application/zip")},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "failed"
    assert data["failed_count"] == 1
    assert "not found in archive" in data["items"][0]["error_message"]


def test_colab_full_precision_plddt_persistence_67_residues(client, monkeypatch, tmp_path):
    """Stage 8C: 67-residue non-terminating C-alpha mean pLDDT persists at full float64 precision across all layers."""
    from backend.persistence.models.structure import StructurePredictionModel

    _isolate_colab_dirs(monkeypatch, tmp_path)
    seq_67 = ("ACDEFGHIKLMNPQRSTVWY" * 4)[:67]
    seq_sha = hashlib.sha256(seq_67.encode("utf-8")).hexdigest()
    cid_67 = f"cand_{seq_sha}"
    gen_id = "gen_stage8c_67aa"

    # Populate 67-aa generation in isolated service + DB
    _seed_test_generation_job(generation_id=gen_id, empty_candidates=True)
    cand_rec = CandidateRecord(
        candidate_id=cid_67,
        sequence=seq_67,
        sequence_length=67,
        source_models=["esmif1"],
        generation_types=["ordinary"],
        model_scores={"esmif1": -1.2},
        validation_status="valid",
        duplicate_status=False,
        occurrence_count=1,
        identical_to_target=False,
        generation_provenance=[],
    )
    gen_resp = generation_service._generation_results[gen_id]
    gen_resp.candidates = [cand_rec]
    gen_resp.total_candidates_generated = 1
    gen_resp.unique_candidates_count = 1
    gen_resp.novel_candidates_count = 1
    with session_scope(colab_service._session_factory) as session:
        CandidateRepository(session).create_or_get(seq_67)

    # 66 residues at 42.0 + 1 residue at 37.0 -> mean = 41.92537313432836 (diff from 41.93 = 0.0046268...)
    plddts = [42.0] * 66 + [37.0]
    expected_exact = sum(plddts) / len(plddts)
    assert abs(expected_exact - round(expected_exact, 2)) > 0.004

    pdb_lines = ["HEADER    ESMFOLD PREDICTED STRUCTURE\n"]
    for res_idx, (aa, bf) in enumerate(zip(seq_67, plddts), start=1):
        res_3 = ONE_TO_THREE[aa]
        pdb_lines.append(
            f"ATOM  {res_idx:5d}  CA  {res_3:3s} A{res_idx:4d}    {res_idx * 1.5:8.3f}{res_idx * 0.8:8.3f}{res_idx * 0.2:8.3f}  1.00{bf:6.2f}           C\n"
        )
    pdb_lines.extend(["TER\n", "END\n"])
    pdb_text = "".join(pdb_lines)
    pdb_sha = hashlib.sha256(pdb_text.encode("utf-8")).hexdigest()

    manifest = {
        "generation_id": gen_id,
        "batch_id": f"batch-export-{gen_id}",
        "predictor_name": "esmfold",
        "predictor_version": "transformers-5.13.1",
        "checkpoint_version": "facebook/esmfold_v1",
        "candidates": [
            {
                "candidate_id": cid_67[:17],
                "target_id": "struct_1l2y_test",
                "sequence": seq_67,
                "sequence_sha256": seq_sha,
                "structure_file": f"{cid_67[:17]}.pdb",
                "parameters": {"output_format": "pdb"},
                "confidence": {
                    "plddt_source": "direct_output",
                    "plddt_scale": "canonical_0_100",
                    "source_scale": "fractional_0_1",
                    "conversion_factor": 100.0,
                    "conversion_applied": True,
                    "conversion_method": "multiply_by_100",
                    "model_name": "facebook/esmfold_v1",
                    "sequence_sha256": seq_sha,
                    "pdb_sha256": pdb_sha,
                    "mean_plddt": expected_exact,
                    "plddt_values": plddts,
                    "confidence_provenance": "user_declared",
                    "confidence_method": "esmfold_ca_b_factor",
                },
            }
        ],
    }
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("manifest.json", json.dumps(manifest))
        zf.writestr(f"{cid_67[:17]}.pdb", pdb_text)

    res = client.post(
        f"/api/generation/{gen_id}/import/colab",
        files={"file": ("67aa_canonical.zip", bio.getvalue(), "application/zip")},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["imported_count"] == 1
    # API item result preserves exact float64 mean
    assert data["items"][0]["mean_plddt"] == pytest.approx(expected_exact, abs=1e-12)
    assert data["items"][0]["mean_plddt"] != round(expected_exact, 2)
    # In-memory candidate structural metrics preserves exact float64 mean
    assert cand_rec.structural_metrics.mean_plddt == pytest.approx(expected_exact, abs=1e-12)
    # Persisted PDB bytes remain unmodified (coordinates & B-factors preserved)
    stored_pdb = (colab_service.predicted_structures_dir / gen_id / f"{cid_67}.pdb").read_bytes()
    assert hashlib.sha256(stored_pdb).hexdigest() == pdb_sha

    # Database record preserves exact float64 mean
    with session_scope(colab_service._session_factory) as session:
        sp = session.query(StructurePredictionModel).filter_by(candidate_id=cid_67).one()
        assert sp.mean_plddt == pytest.approx(expected_exact, abs=1e-12)
        assert sp.mean_plddt != round(expected_exact, 2)

    # Reconstructed status preserves exact float64 mean
    cand_rec.structural_metrics.mean_plddt = None
    cand_rec.structure_prediction_status = "not_submitted"
    status_res = colab_service.get_import_status(gen_id)
    assert status_res.status == "fully_imported"
    assert status_res.structures_predicted == 1
    assert generation_service.get_generation(gen_id).candidates[0].structural_metrics.mean_plddt == pytest.approx(expected_exact, abs=1e-12)
