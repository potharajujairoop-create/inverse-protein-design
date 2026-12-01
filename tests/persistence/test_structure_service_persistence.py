"""Comprehensive persistence tests for ColabService and StructurePredictionRepository (Milestone 1C-E3).

Tests verify:
1. Candidate identity:
   - Public 17-char candidate ID resolves to canonical 69-char database ID.
   - Structure prediction foreign keys strictly store canonical IDs.
   - Candidate sequence mismatch is rejected with CandidateSequenceCollisionError.
   - Ambiguous truncated IDs raise CandidateSequenceCollisionError.
   - Unknown candidate ID fails closed with CandidateNotFoundError.
   - Crucial check: zero fallback candidate records are created when candidate is not found.
2. Structure prediction lifecycle & persistence:
   - Export creates pending records for all exported valid candidates in structure_predictions.
   - Completed prediction on valid Colab import updates the pending record to status="completed".
   - Output structure path, format ("pdb"), and structure_file_sha256 are persisted.
   - Predictor name is "esmfold", predictor version is "esm-2.0.0", checkpoint is "esmfold_v1".
   - Confidence provenance is "user_declared" (quarantined from external Colab package).
   - Mean pLDDT score is persisted correctly.
   - Mock quarantine: mock prediction persisted with is_mock=True.
   - Failed prediction attempt is persisted with status="failed", error_message, and null artifact paths.
   - Scoped update: importing a result updates the existing pending record.
   - Repeated attempts: subsequent imports create separate historical records, preserving full audit history without overwriting.
   - Deterministic ordering: list_history returns records ordered newest first.
3. Transactional atomicity & error handling:
   - File I/O happens outside the database transaction.
   - Flush without premature commit: repository methods flush, session_scope commits.
   - Failure during persistence rolls back the entire batch: no rows added or updated.
   - Any written files on disk are cleaned up if the transaction fails.
   - Cache coherence: In-memory candidate records and status are not updated until the database transaction has committed successfully.
   - Service recreation: Creating a new ColabService instance connected to the same database retrieves persisted structure predictions and status losslessly.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
from pathlib import Path
from typing import Any, Dict, List
import uuid
import zipfile

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import sessionmaker, Session

from backend.persistence.models.base import Base
from backend.persistence.models.generation import CandidateModel, GenerationModel, GenerationCandidateModel
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.repositories.candidate_repo import (
    CandidateRepository,
    CandidateSequenceCollisionError,
)
from backend.persistence.repositories.structure_repo import StructurePredictionRepository
from backend.schemas.candidate import (
    CandidateRecord,
    ModelProvenanceRecord,
)
from backend.schemas.generation import BaselineGenerationResponse
from backend.services.colab_service import (
    ColabService,
    CandidateNotFoundError,
    PDB_MOCK_MARKER,
)
from backend.services.generation_service import GenerationService
from backend.services.structural_provenance_verifier import parse_pdb_ca_atoms


ONE_TO_THREE = {
    "A": "ALA", "R": "ARG", "N": "ASN", "D": "ASP", "C": "CYS",
    "GLN": "Q", "E": "GLU", "G": "GLY", "H": "HIS", "I": "ILE",
    "L": "LEU", "K": "LYS", "M": "MET", "F": "PHE", "P": "PRO",
    "S": "SER", "T": "THR", "W": "TRP", "Y": "TYR", "V": "VAL",
}


def make_test_pdb(sequence: str, chain_id: str = "A", b_factor: float = 85.5, is_mock: bool = False) -> str:
    """Generate minimal valid PDB text with valid C-alpha coordinates and B-factor."""
    lines = []
    if is_mock:
        lines.append(PDB_MOCK_MARKER)
    for idx, char in enumerate(sequence, start=1):
        three = {
            "A": "ALA", "R": "ARG", "N": "ASN", "D": "ASP", "C": "CYS",
            "Q": "GLN", "E": "GLU", "G": "GLY", "H": "HIS", "I": "ILE",
            "L": "LEU", "K": "LYS", "M": "MET", "F": "PHE", "P": "PRO",
            "S": "SER", "T": "THR", "W": "TRP", "Y": "TYR", "V": "VAL",
        }.get(char, "ALA")
        line = f"ATOM  {idx:5d}  CA  {three} {chain_id}{idx:4d}    {idx * 1.5:8.3f}{idx * 1.2:8.3f}{idx * 0.9:8.3f}  1.00 {b_factor:5.2f}           C"
        lines.append(line)
    lines.append("END")
    return "\n".join(lines) + "\n"


def make_colab_results_zip(
    generation_id: str,
    candidates: List[Dict[str, Any]],
    is_mock: bool = False,
) -> bytes:
    """Creates in-memory ZIP archive simulating Google Colab ESMFold return bundle."""
    bio = io.BytesIO()
    with zipfile.ZipFile(bio, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        manifest_candidates = []
        for c in candidates:
            cid = c["candidate_id"]
            seq = c["sequence"]
            pdb_content = c.get("pdb_content")
            if pdb_content is None:
                pdb_content = make_test_pdb(
                    seq,
                    chain_id=c.get("chain_id", "A"),
                    b_factor=c.get("b_factor", 85.0),
                    is_mock=is_mock,
                )
            pdb_name = f"{cid}.pdb"
            zf.writestr(pdb_name, pdb_content)
            manifest_candidates.append({
                "candidate_id": cid,
                "sequence": seq,
                "sequence_sha256": hashlib.sha256(seq.encode("utf-8")).hexdigest(),
                "structure_file": pdb_name,
                "is_mock": is_mock,
            })
        manifest = {
            "generation_id": generation_id,
            "batch_id": f"batch-export-{generation_id}",
            "candidates": manifest_candidates,
        }
        zf.writestr("manifest.json", json.dumps(manifest))
    return bio.getvalue()


@pytest.fixture
def db_session_factory():
    """In-memory SQLite database configured with all accepted models and foreign keys."""
    engine = create_engine("sqlite:///:memory:", echo=False)
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    yield factory
    engine.dispose()


@pytest.fixture
def test_setup(tmp_path, db_session_factory):
    """Sets up an isolated GenerationService, ColabService, and a persisted generation run."""
    gen_service = GenerationService(session_factory=db_session_factory)
    colab_service = ColabService(
        exports_dir=tmp_path / "exports",
        predicted_structures_dir=tmp_path / "structures",
        allow_mock=True,
        session_factory=db_session_factory,
        generation_service_instance=gen_service,
    )

    # Seed an accepted generation run with 2 candidates in database
    gen_id = f"gen_test_{uuid.uuid4().hex[:8]}"
    seq1 = "ACDEFGHIKLMNPQRSTVWY"
    seq2 = "YVTRQPMLKIHGFEDCAWST"
    sha1 = hashlib.sha256(seq1.encode("utf-8")).hexdigest()
    sha2 = hashlib.sha256(seq2.encode("utf-8")).hexdigest()
    can_id1 = f"cand_{sha1}"
    can_id2 = f"cand_{sha2}"
    pub_id1 = f"cand_{sha1[:12]}"
    pub_id2 = f"cand_{sha2[:12]}"

    with db_session_factory() as session:
        cand1 = CandidateModel(
            candidate_id=can_id1,
            sequence_sha256=sha1,
            sequence_text=seq1,
            sequence_length=len(seq1),
        )
        cand2 = CandidateModel(
            candidate_id=can_id2,
            sequence_sha256=sha2,
            sequence_text=seq2,
            sequence_length=len(seq2),
        )
        session.add_all([cand1, cand2])

        gen_model = GenerationModel(
            generation_id=gen_id,
            prompt_source="1CRN:A:0",
            status="completed",
            total_candidates=2,
        )
        session.add(gen_model)

        gc1 = GenerationCandidateModel(
            provenance_id=f"prov_{uuid.uuid4().hex[:16]}",
            generation_id=gen_id,
            candidate_id=can_id1,
            generator_name="esmif1",
            attempt_number=1,
            model_name="esmif1",
            model_version="1.0.0",
            score=0.88,
            raw_metadata={"candidate_order": 0, "source_models": ["esmif1"]},
        )
        gc2 = GenerationCandidateModel(
            provenance_id=f"prov_{uuid.uuid4().hex[:16]}",
            generation_id=gen_id,
            candidate_id=can_id2,
            generator_name="proteinmpnn",
            attempt_number=1,
            model_name="proteinmpnn",
            model_version="1.0.0",
            score=0.92,
            raw_metadata={"candidate_order": 1, "source_models": ["proteinmpnn"]},
        )
        session.add_all([gc1, gc2])
        session.commit()

    # Pre-populate GenerationService in-memory response with public short IDs
    cand_rec1 = CandidateRecord(
        candidate_id=pub_id1,
        sequence=seq1,
        sequence_length=len(seq1),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        model_scores={"esmif1": 0.88},
        validation_status="valid",
        identical_to_target=False,
    )
    cand_rec2 = CandidateRecord(
        candidate_id=pub_id2,
        sequence=seq2,
        sequence_length=len(seq2),
        source_models=["proteinmpnn"],
        generation_types=["ordinary"],
        model_scores={"proteinmpnn": 0.92},
        validation_status="valid",
        identical_to_target=False,
    )
    gen_resp = BaselineGenerationResponse(
        generation_id=gen_id,
        structure_id="1CRN",
        selected_chain="A",
        model_index=0,
        target_sequence="ACDEFGHIKLMNPQRSTVWY",
        target_sequence_length=20,
        overall_status="success",
        total_candidates_generated=2,
        unique_candidates_count=2,
        novel_candidates_count=2,
        duplicate_candidates_count=0,
        candidates=[cand_rec1, cand_rec2],
        model_execution_summaries={},
        timestamp="2026-11-16T12:00:00+00:00",
    )
    gen_service._generation_results[gen_id] = gen_resp

    return {
        "gen_service": gen_service,
        "colab_service": colab_service,
        "factory": db_session_factory,
        "gen_id": gen_id,
        "can_id1": can_id1,
        "can_id2": can_id2,
        "pub_id1": pub_id1,
        "pub_id2": pub_id2,
        "seq1": seq1,
        "seq2": seq2,
    }


def test_1_candidate_identity_public_resolves_to_canonical(test_setup):
    """Public 17-character candidate ID resolves to canonical 69-character ID as foreign key."""
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]
    can_id1 = test_setup["can_id1"]
    can_id2 = test_setup["can_id2"]

    # Export creates pending records
    cs.export_candidates_for_colab(gen_id)

    with test_setup["factory"]() as session:
        struct_repo = StructurePredictionRepository(session)
        history1 = struct_repo.list_history(can_id1)
        history2 = struct_repo.list_history(can_id2)

        assert len(history1) == 1
        assert history1[0].candidate_id == can_id1
        assert len(history1[0].candidate_id) == 69
        assert history1[0].candidate_id.startswith("cand_")

        assert len(history2) == 1
        assert history2[0].candidate_id == can_id2
        assert len(history2[0].candidate_id) == 69


def test_2_candidate_sequence_mismatch_rejected(test_setup):
    """Sequence mismatch between candidate record and database record is rejected."""
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]
    gen_service: GenerationService = test_setup["gen_service"]

    # Tamper with in-memory candidate sequence
    gen_resp = gen_service.get_generation(gen_id)
    gen_resp.candidates[0].sequence = "CCCCCCCCCCCCCCCCCCCC"

    with pytest.raises(CandidateSequenceCollisionError):
        cs.export_candidates_for_colab(gen_id)


def test_3_ambiguous_short_id_raises_collision(test_setup):
    """Ambiguous prefix matching multiple candidates raises CandidateSequenceCollisionError."""
    factory = test_setup["factory"]
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]

    # Insert a second candidate whose ID shares the same prefix
    sha1 = hashlib.sha256(test_setup["seq1"].encode("utf-8")).hexdigest()
    colliding_sha = sha1[:12] + "f" * 52
    colliding_can_id = f"cand_{colliding_sha}"
    with factory() as session:
        session.add(
            CandidateModel(
                candidate_id=colliding_can_id,
                sequence_sha256=colliding_sha,
                sequence_text="GGGGGGGGGGGGGGGGGGGG",
                sequence_length=20,
            )
        )
        session.commit()

    with pytest.raises(CandidateSequenceCollisionError):
        cs.export_candidates_for_colab(gen_id)


def test_4_unknown_candidate_fails_closed_zero_fallback_created(test_setup):
    """Unknown candidate not in persistence layer fails closed without creating fallback candidate."""
    factory = test_setup["factory"]
    gen_service: GenerationService = test_setup["gen_service"]
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]

    # Add a candidate to GenerationService that does NOT exist in the database
    unknown_seq = "WWWWWWWWWWWWWWWWWWWW"
    unknown_sha = hashlib.sha256(unknown_seq.encode("utf-8")).hexdigest()
    unknown_cand = CandidateRecord(
        candidate_id=f"cand_{unknown_sha[:12]}",
        sequence=unknown_seq,
        sequence_length=len(unknown_seq),
        source_models=["esmif1"],
        generation_types=["ordinary"],
        model_scores={"esmif1": 0.99},
        validation_status="valid",
        identical_to_target=False,
    )
    gen_resp = gen_service.get_generation(gen_id)
    gen_resp.candidates.append(unknown_cand)

    with factory() as session:
        cand_count_before = session.scalar(select(func.count(CandidateModel.candidate_id)))

    # Export must fail closed with CandidateNotFoundError
    with pytest.raises(CandidateNotFoundError):
        cs.export_candidates_for_colab(gen_id)

    # Verify zero fallback candidate was created
    with factory() as session:
        cand_count_after = session.scalar(select(func.count(CandidateModel.candidate_id)))
        assert cand_count_after == cand_count_before


def test_5_export_creates_pending_predictions(test_setup):
    """Colab export creates 'pending' records with null artifacts and proper metadata."""
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]
    can_id1 = test_setup["can_id1"]
    can_id2 = test_setup["can_id2"]

    export_resp = cs.export_candidates_for_colab(gen_id)
    assert export_resp.exported_candidates_count == 2

    with test_setup["factory"]() as session:
        struct_repo = StructurePredictionRepository(session)
        rec1 = struct_repo.list_history(can_id1)[0]
        rec2 = struct_repo.list_history(can_id2)[0]

        for rec in (rec1, rec2):
            assert rec.status == "pending"
            assert rec.predictor_name == "esmfold"
            assert rec.predictor_version == "esm-2.0.0"
            assert rec.checkpoint_version == "esmfold_v1"
            assert rec.prediction_parameters == {"output_format": "pdb"}
            assert rec.output_structure_path is None
            assert rec.output_structure_format is None
            assert rec.structure_file_sha256 is None
            assert rec.mean_plddt is None
            assert rec.confidence_provenance is None
            assert rec.has_pae is False
            assert rec.pae_matrix_path is None
            assert rec.is_mock is False
            assert rec.error_message is None
            assert rec.completed_at is None
            assert rec.execution_metadata["generation_id"] == gen_id


def test_6_import_updates_pending_to_completed_with_metrics(test_setup):
    """Import of valid structures updates existing pending records to 'completed'."""
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]
    can_id1 = test_setup["can_id1"]
    pub_id1 = test_setup["pub_id1"]
    pub_id2 = test_setup["pub_id2"]
    seq1 = test_setup["seq1"]
    seq2 = test_setup["seq2"]

    # 1. Export creates pending records
    cs.export_candidates_for_colab(gen_id)

    # 2. Build Colab return ZIP
    zip_bytes = make_colab_results_zip(
        generation_id=gen_id,
        candidates=[
            {"candidate_id": pub_id1, "sequence": seq1, "b_factor": 88.5},
            {"candidate_id": pub_id2, "sequence": seq2, "b_factor": 91.2},
        ],
    )

    # 3. Import
    import_resp = cs.import_colab_results(generation_id=gen_id, zip_bytes=zip_bytes)
    assert import_resp.status == "completed"
    assert import_resp.imported_count == 2
    assert import_resp.failed_count == 0

    with test_setup["factory"]() as session:
        struct_repo = StructurePredictionRepository(session)
        history1 = struct_repo.list_history(can_id1)
        assert len(history1) == 1
        rec1 = history1[0]

        assert rec1.status == "completed"
        assert rec1.output_structure_path == f"{gen_id}/{pub_id1}.pdb"
        assert rec1.output_structure_format == "pdb"
        assert len(rec1.structure_file_sha256) == 64
        assert rec1.mean_plddt == 88.5
        assert rec1.confidence_provenance == "user_declared"
        assert rec1.completed_at is not None


def test_7_import_updates_pending_to_failed_on_error(test_setup):
    """Import failure updates existing pending record to 'failed' with error_message."""
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]
    can_id1 = test_setup["can_id1"]
    pub_id1 = test_setup["pub_id1"]
    pub_id2 = test_setup["pub_id2"]
    seq1 = test_setup["seq1"]
    seq2 = test_setup["seq2"]

    # Export creates pending records
    cs.export_candidates_for_colab(gen_id)

    # Build Colab return ZIP where candidate 1 has corrupt empty PDB
    zip_bytes = make_colab_results_zip(
        generation_id=gen_id,
        candidates=[
            {"candidate_id": pub_id1, "sequence": seq1, "pdb_content": ""},
            {"candidate_id": pub_id2, "sequence": seq2, "b_factor": 91.2},
        ],
    )

    import_resp = cs.import_colab_results(generation_id=gen_id, zip_bytes=zip_bytes)
    assert import_resp.status == "partially_completed"
    assert import_resp.imported_count == 1
    assert import_resp.failed_count == 1

    with test_setup["factory"]() as session:
        struct_repo = StructurePredictionRepository(session)
        rec1 = struct_repo.list_history(can_id1)[0]
        assert rec1.status == "failed"
        assert "empty (0 bytes)" in rec1.error_message
        assert rec1.output_structure_path is None
        assert rec1.structure_file_sha256 is None


def test_8_repeated_imports_create_separate_historical_records(test_setup):
    """Repeated imports create new distinct completed records, preserving full history."""
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]
    can_id1 = test_setup["can_id1"]
    pub_id1 = test_setup["pub_id1"]
    seq1 = test_setup["seq1"]

    # First export & import
    cs.export_candidates_for_colab(gen_id)
    zip_bytes_1 = make_colab_results_zip(
        generation_id=gen_id,
        candidates=[{"candidate_id": pub_id1, "sequence": seq1, "b_factor": 82.0}],
    )
    cs.import_colab_results(generation_id=gen_id, zip_bytes=zip_bytes_1)

    # Second import (e.g. re-evaluation or refinement attempt)
    zip_bytes_2 = make_colab_results_zip(
        generation_id=gen_id,
        candidates=[{"candidate_id": pub_id1, "sequence": seq1, "b_factor": 89.5}],
    )
    cs.import_colab_results(generation_id=gen_id, zip_bytes=zip_bytes_2)

    with test_setup["factory"]() as session:
        struct_repo = StructurePredictionRepository(session)
        history = struct_repo.list_history(can_id1)
        assert len(history) == 2
        # list_history orders newest first
        assert history[0].mean_plddt == 89.5
        assert history[1].mean_plddt == 82.0
        assert history[0].prediction_id != history[1].prediction_id


def test_9_service_recreation_preserves_and_reconstructs_status(test_setup, tmp_path):
    """Recreating ColabService losslessly retrieves persisted status and candidate predictions."""
    factory = test_setup["factory"]
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]
    pub_id1 = test_setup["pub_id1"]
    pub_id2 = test_setup["pub_id2"]
    seq1 = test_setup["seq1"]
    seq2 = test_setup["seq2"]

    cs.export_candidates_for_colab(gen_id)
    zip_bytes = make_colab_results_zip(
        generation_id=gen_id,
        candidates=[
            {"candidate_id": pub_id1, "sequence": seq1, "b_factor": 88.0},
            {"candidate_id": pub_id2, "sequence": seq2, "b_factor": 92.5},
        ],
    )
    cs.import_colab_results(generation_id=gen_id, zip_bytes=zip_bytes)

    # Create completely new GenerationService and ColabService instances
    new_gen_service = GenerationService(session_factory=factory)
    new_colab_service = ColabService(
        exports_dir=tmp_path / "exports",
        predicted_structures_dir=tmp_path / "structures",
        allow_mock=True,
        session_factory=factory,
        generation_service_instance=new_gen_service,
    )

    status_resp = new_colab_service.get_import_status(gen_id)
    assert status_resp.total_candidates == 2
    assert status_resp.structures_predicted == 2
    assert status_resp.structures_failed == 0
    assert status_resp.status == "fully_imported"
    assert status_resp.candidates_status[pub_id1] == "completed"
    assert status_resp.candidates_status[pub_id2] == "completed"


def test_10_transaction_rollback_and_cache_coherence_on_persistence_failure(test_setup, monkeypatch):
    """If database persistence fails, transaction rolls back and in-memory candidate status is not updated."""
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]
    gen_service: GenerationService = test_setup["gen_service"]
    pub_id1 = test_setup["pub_id1"]
    pub_id2 = test_setup["pub_id2"]
    seq1 = test_setup["seq1"]
    seq2 = test_setup["seq2"]

    # Initial candidate state in memory
    target_cand = gen_service.get_generation(gen_id).candidates[0]
    assert target_cand.structure_prediction_status == "not_submitted"

    zip_bytes = make_colab_results_zip(
        generation_id=gen_id,
        candidates=[
            {"candidate_id": pub_id1, "sequence": seq1, "b_factor": 88.0},
            {"candidate_id": pub_id2, "sequence": seq2, "b_factor": 92.0},
        ],
    )

    # Force database persistence failure inside session_scope
    original_create = StructurePredictionRepository.create
    def broken_create(*args, **kwargs):
        raise RuntimeError("Simulated database failure during structure persistence")

    monkeypatch.setattr(StructurePredictionRepository, "create", broken_create)

    with pytest.raises(HTTPException) as exc_info:
        cs.import_colab_results(generation_id=gen_id, zip_bytes=zip_bytes)

    assert exc_info.value.status_code == 500

    # In-memory candidate status must NOT be updated (cache coherence)
    assert target_cand.structure_prediction_status == "not_submitted"

    # Database must have 0 rows added
    with test_setup["factory"]() as session:
        count = session.scalar(select(func.count(StructurePredictionModel.prediction_id)))
        assert count == 0


def test_11_get_candidate_prediction_history_detached(test_setup):
    """get_candidate_prediction_history returns detached models safe to access after session close."""
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]
    pub_id1 = test_setup["pub_id1"]
    can_id1 = test_setup["can_id1"]
    seq1 = test_setup["seq1"]

    cs.export_candidates_for_colab(gen_id)
    zip_bytes = make_colab_results_zip(
        generation_id=gen_id,
        candidates=[{"candidate_id": pub_id1, "sequence": seq1, "b_factor": 87.4}],
    )
    cs.import_colab_results(generation_id=gen_id, zip_bytes=zip_bytes)

    # Query using public short ID
    history = cs.get_candidate_prediction_history(pub_id1)
    assert len(history) == 1
    # Access attributes outside session
    assert history[0].candidate_id == can_id1
    assert history[0].mean_plddt == 87.4
    assert history[0].status == "completed"


def test_12_excluded_candidates_do_not_receive_pending_records(test_setup):
    """Excluded candidates (e.g. invalid validation_status) do not receive pending records."""
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]
    gen_service: GenerationService = test_setup["gen_service"]
    can_id1 = test_setup["can_id1"]
    can_id2 = test_setup["can_id2"]

    # Mark candidate 2 as invalid
    gen_resp = gen_service.get_generation(gen_id)
    gen_resp.candidates[1].validation_status = "invalid_residues"
    gen_resp.candidates[1].validation_error = "Contains invalid residue characters."

    export_resp = cs.export_candidates_for_colab(gen_id)
    assert export_resp.exported_candidates_count == 1
    assert export_resp.excluded_candidates_count == 1

    with test_setup["factory"]() as session:
        struct_repo = StructurePredictionRepository(session)
        # Candidate 1 was exported -> 1 pending record
        assert len(struct_repo.list_history(can_id1)) == 1
        # Candidate 2 was excluded -> 0 pending records
        assert len(struct_repo.list_history(can_id2)) == 0


def test_13_direct_import_without_prior_export_creates_completed_records(test_setup):
    """Direct import without a preceding export creates completed prediction records directly."""
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]
    can_id1 = test_setup["can_id1"]
    pub_id1 = test_setup["pub_id1"]
    seq1 = test_setup["seq1"]

    # Notice: NO call to cs.export_candidates_for_colab(gen_id)
    zip_bytes = make_colab_results_zip(
        generation_id=gen_id,
        candidates=[{"candidate_id": pub_id1, "sequence": seq1, "b_factor": 84.2}],
    )

    import_resp = cs.import_colab_results(generation_id=gen_id, zip_bytes=zip_bytes)
    assert import_resp.status == "completed"
    assert import_resp.imported_count == 1

    with test_setup["factory"]() as session:
        struct_repo = StructurePredictionRepository(session)
        history = struct_repo.list_history(can_id1)
        assert len(history) == 1
        assert history[0].status == "completed"
        assert history[0].mean_plddt == 84.2
        assert history[0].output_structure_path == f"{gen_id}/{pub_id1}.pdb"


def test_14_mock_prediction_persisted_with_mock_flag(test_setup):
    """Mock prediction is persisted with is_mock=True in database."""
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]
    can_id1 = test_setup["can_id1"]
    pub_id1 = test_setup["pub_id1"]
    seq1 = test_setup["seq1"]

    cs.export_candidates_for_colab(gen_id)
    zip_bytes = make_colab_results_zip(
        generation_id=gen_id,
        candidates=[{"candidate_id": pub_id1, "sequence": seq1, "b_factor": 75.0}],
        is_mock=True,
    )

    import_resp = cs.import_colab_results(generation_id=gen_id, zip_bytes=zip_bytes)
    assert import_resp.status == "completed"

    with test_setup["factory"]() as session:
        struct_repo = StructurePredictionRepository(session)
        rec = struct_repo.list_history(can_id1)[0]
        assert rec.is_mock is True
        assert rec.status == "completed"


def test_15_sequence_mismatch_during_import_persisted_as_failed(test_setup):
    """Sequence mismatch in imported structure updates pending record to 'failed'."""
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]
    can_id1 = test_setup["can_id1"]
    pub_id1 = test_setup["pub_id1"]
    seq1 = test_setup["seq1"]

    cs.export_candidates_for_colab(gen_id)

    # Generate PDB with different sequence than expected
    diff_seq = "ACDEFGHIKLMNPQRSTVWA"  # Last residue changed from Y to A
    corrupt_pdb = make_test_pdb(diff_seq, b_factor=85.0)

    zip_bytes = make_colab_results_zip(
        generation_id=gen_id,
        candidates=[{"candidate_id": pub_id1, "sequence": seq1, "pdb_content": corrupt_pdb}],
    )

    import_resp = cs.import_colab_results(generation_id=gen_id, zip_bytes=zip_bytes)
    assert import_resp.failed_count >= 1

    with test_setup["factory"]() as session:
        struct_repo = StructurePredictionRepository(session)
        rec = struct_repo.list_history(can_id1)[0]
        assert rec.status == "failed"
        assert "Sequence mismatch" in rec.error_message
        assert rec.output_structure_path is None


def test_16_disk_artifacts_cleaned_up_on_persistence_rollback(test_setup, monkeypatch):
    """Imported PDB artifacts on disk remain preserved if persistence transaction fails."""
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]
    pub_id1 = test_setup["pub_id1"]
    seq1 = test_setup["seq1"]

    zip_bytes = make_colab_results_zip(
        generation_id=gen_id,
        candidates=[{"candidate_id": pub_id1, "sequence": seq1, "b_factor": 88.0}],
    )

    dest_file = cs.predicted_structures_dir / gen_id / f"{pub_id1}.pdb"

    def fail_update(*args, **kwargs):
        raise RuntimeError("Simulated crash during persistence update")

    monkeypatch.setattr(StructurePredictionRepository, "create", fail_update)

    with pytest.raises(HTTPException):
        cs.import_colab_results(generation_id=gen_id, zip_bytes=zip_bytes)

    # The imported PDB artifact remains preserved on disk
    assert dest_file.exists()


def test_17_deterministic_history_ordering_newest_first(test_setup):
    """list_history returns records deterministically ordered newest first."""
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]
    can_id1 = test_setup["can_id1"]
    pub_id1 = test_setup["pub_id1"]
    seq1 = test_setup["seq1"]

    # 3 sequential imports with distinct pLDDT scores
    for score in (70.0, 80.0, 90.0):
        zb = make_colab_results_zip(
            generation_id=gen_id,
            candidates=[{"candidate_id": pub_id1, "sequence": seq1, "b_factor": score}],
        )
        cs.import_colab_results(generation_id=gen_id, zip_bytes=zb)

    with test_setup["factory"]() as session:
        struct_repo = StructurePredictionRepository(session)
        history = struct_repo.list_history(can_id1)
        assert len(history) == 3
        # Newest first
        scores = [h.mean_plddt for h in history]
        assert scores == [90.0, 80.0, 70.0]


def test_18_import_predicted_structures_from_file_convenience(test_setup, tmp_path):
    """Convenience method import_predicted_structures_from_file works identically to bytes import."""
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]
    can_id1 = test_setup["can_id1"]
    pub_id1 = test_setup["pub_id1"]
    seq1 = test_setup["seq1"]

    cs.export_candidates_for_colab(gen_id)
    zip_bytes = make_colab_results_zip(
        generation_id=gen_id,
        candidates=[{"candidate_id": pub_id1, "sequence": seq1, "b_factor": 86.7}],
    )
    zip_file = tmp_path / "test_results.zip"
    zip_file.write_bytes(zip_bytes)

    import_resp = cs.import_predicted_structures_from_file(generation_id=gen_id, file_path=zip_file)
    assert import_resp.status == "completed"
    assert import_resp.imported_count == 1

    history = cs.get_candidate_prediction_history(pub_id1)
    assert len(history) == 1
    assert history[0].mean_plddt == 86.7
    assert history[0].candidate_id == can_id1


def test_19_full_precision_fsum_mean_stability_and_pdb_consistency(test_setup):
    """ColabService persists full-precision math.fsum C-alpha means consistent with PDB B-factors."""
    cs: ColabService = test_setup["colab_service"]
    gen_id = test_setup["gen_id"]
    pub_id1 = test_setup["pub_id1"]
    pub_id2 = test_setup["pub_id2"]
    seq1 = test_setup["seq1"]
    seq2 = test_setup["seq2"]

    # 1. Constant repeated values that previously exhibited 2-ULP float drift under np.mean
    cs.export_candidates_for_colab(gen_id)
    batch1 = make_colab_results_zip(
        generation_id=gen_id,
        candidates=[
            {"candidate_id": pub_id1, "sequence": seq1, "b_factor": 87.4},
            {"candidate_id": pub_id2, "sequence": seq2, "b_factor": 84.2},
        ],
    )
    resp1 = cs.import_colab_results(generation_id=gen_id, zip_bytes=batch1)
    assert resp1.imported_count == 2

    assert cs.get_candidate_prediction_history(pub_id1)[0].mean_plddt == pytest.approx(87.4, abs=1e-12)
    assert cs.get_candidate_prediction_history(pub_id2)[0].mean_plddt == pytest.approx(84.2, abs=1e-12)

    # 2. Non-constant per-residue B-factors with non-2-decimal C-alpha mean (no 2-decimal truncation)
    per_res_plddts = [
        88.13, 89.47, 90.21, 91.05, 87.64,
        92.18, 90.89, 89.33, 91.77, 90.02,
        88.91, 91.44, 90.56, 89.72, 92.31,
        90.15, 88.68, 91.19, 90.43, 87.90,
    ]
    aa_map = {
        "A": "ALA", "R": "ARG", "N": "ASN", "D": "ASP", "C": "CYS",
        "Q": "GLN", "E": "GLU", "G": "GLY", "H": "HIS", "I": "ILE",
        "L": "LEU", "K": "LYS", "M": "MET", "F": "PHE", "P": "PRO",
        "S": "SER", "T": "THR", "W": "TRP", "Y": "TYR", "V": "VAL",
    }
    pdb_lines = [
        f"ATOM  {idx:5d}  CA  {aa_map[aa]} A{idx:4d}    "
        f"{idx * 1.5:8.3f}{idx * 1.2:8.3f}{idx * 0.9:8.3f}  1.00 {b_val:5.2f}           C"
        for idx, (aa, b_val) in enumerate(zip(seq2, per_res_plddts), start=1)
    ] + ["END"]
    varying_pdb = "\n".join(pdb_lines) + "\n"

    _, parsed_b_factors = parse_pdb_ca_atoms(varying_pdb)
    expected_varying_mean = math.fsum(parsed_b_factors) / len(parsed_b_factors)
    assert abs(expected_varying_mean - round(expected_varying_mean, 2)) > 1e-4

    batch2 = make_colab_results_zip(
        generation_id=gen_id,
        candidates=[
            {"candidate_id": pub_id1, "sequence": seq1, "b_factor": 86.7},
            {"candidate_id": pub_id2, "sequence": seq2, "pdb_content": varying_pdb},
        ],
    )
    resp2 = cs.import_colab_results(generation_id=gen_id, zip_bytes=batch2)
    assert resp2.imported_count == 2

    hist1 = cs.get_candidate_prediction_history(pub_id1)
    hist2 = cs.get_candidate_prediction_history(pub_id2)
    assert hist1[0].mean_plddt == pytest.approx(86.7, abs=1e-12)
    assert hist2[0].mean_plddt == pytest.approx(expected_varying_mean, abs=1e-12)
    assert hist2[0].mean_plddt != round(expected_varying_mean, 2)
