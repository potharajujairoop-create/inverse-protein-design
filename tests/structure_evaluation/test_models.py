"""Unit tests for structure evaluation Pydantic data models."""
import pytest
from pydantic import ValidationError

from structure_evaluation.models import (
    NonStandardResidueRecord,
    SequenceMismatchRecord,
    StructureFileMetadata,
    StructureRecord,
    StructureResidue,
    StructureValidationResult,
)


def test_structure_file_metadata_valid():
    """Verifies construction of StructureFileMetadata with valid inputs."""
    meta = StructureFileMetadata(
        structure_id="1L2Y",
        source_filename="1L2Y.pdb",
        source_format="pdb",
        source_file_sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        file_size_bytes=1024,
        provenance="adapter_verified",
        is_mock=False,
    )
    assert meta.structure_id == "1L2Y"
    assert meta.source_format == "pdb"
    assert meta.provenance == "adapter_verified"
    assert meta.is_mock is False
    assert meta.parser_name == "BiotiteStructureParser"


def test_structure_file_metadata_invalid_format_raises():
    """Verifies rejection of unsupported file format literal."""
    with pytest.raises(ValidationError):
        StructureFileMetadata(
            structure_id="test",
            source_filename="test.xyz",
            source_format="unsupported_format",  # type: ignore
            source_file_sha256="0" * 64,
            file_size_bytes=10,
        )


def test_structure_file_metadata_negative_size_raises():
    """Verifies that negative file size triggers validation error."""
    with pytest.raises(ValidationError):
        StructureFileMetadata(
            structure_id="test",
            source_filename="test.pdb",
            source_format="pdb",
            source_file_sha256="0" * 64,
            file_size_bytes=-5,
        )


def test_structure_file_metadata_invalid_sha256_raises():
    """Verifies that non-64-character or non-hex SHA-256 strings are rejected."""
    # Too short
    with pytest.raises(ValidationError):
        StructureFileMetadata(
            structure_id="test",
            source_filename="test.pdb",
            source_format="pdb",
            source_file_sha256="abc",
            file_size_bytes=10,
        )

    # Invalid characters (not hex)
    with pytest.raises(ValidationError):
        StructureFileMetadata(
            structure_id="test",
            source_filename="test.pdb",
            source_format="pdb",
            source_file_sha256="z" * 64,
            file_size_bytes=10,
        )


def test_structure_residue_valid():
    """Verifies construction of StructureResidue with valid coordinates."""
    res = StructureResidue(
        chain_id="A",
        original_resseq=14,
        insertion_code=" ",
        three_letter_code="ALA",
        one_letter_code="A",
        original_residue_index=0,
        sequence_index=0,
        has_ca=True,
        ca_coordinates=[1.23, 4.56, 7.89],
        b_factor=85.5,
        occupancy=1.0,
    )
    assert res.chain_id == "A"
    assert res.original_resseq == 14
    assert res.has_ca is True
    assert res.ca_coordinates == [1.23, 4.56, 7.89]
    assert res.is_non_standard is False


def test_structure_residue_missing_ca():
    """Verifies residue with missing CA coordinates."""
    res = StructureResidue(
        chain_id="A",
        original_resseq=2,
        insertion_code=" ",
        three_letter_code="GLY",
        one_letter_code="G",
        original_residue_index=1,
        sequence_index=1,
        has_ca=False,
        ca_coordinates=None,
    )
    assert res.has_ca is False
    assert res.ca_coordinates is None


def test_structure_residue_invalid_ca_dimensions_raises():
    """Verifies that CA coordinates with fewer or more than 3 elements raise ValidationError."""
    with pytest.raises(ValidationError):
        StructureResidue(
            chain_id="A",
            original_resseq=1,
            insertion_code=" ",
            three_letter_code="ALA",
            one_letter_code="A",
            original_residue_index=0,
            sequence_index=0,
            has_ca=True,
            ca_coordinates=[1.0, 2.0],  # 2 elements instead of 3
        )


def test_structure_residue_ca_consistency_validation():
    """Verifies that has_ca=True requires ca_coordinates and has_ca=False forbids ca_coordinates."""
    # has_ca=True but no coordinates
    with pytest.raises(ValidationError):
        StructureResidue(
            chain_id="A",
            original_resseq=1,
            insertion_code=" ",
            three_letter_code="ALA",
            one_letter_code="A",
            original_residue_index=0,
            sequence_index=0,
            has_ca=True,
            ca_coordinates=None,
        )

    # has_ca=False but coordinates provided
    with pytest.raises(ValidationError):
        StructureResidue(
            chain_id="A",
            original_resseq=1,
            insertion_code=" ",
            three_letter_code="ALA",
            one_letter_code="A",
            original_residue_index=0,
            sequence_index=0,
            has_ca=False,
            ca_coordinates=[1.0, 2.0, 3.0],
        )


def test_model_immutability():
    """Verifies that frozen=True blocks in-place mutation on all structure models."""
    meta = StructureFileMetadata(
        structure_id="test_immut",
        source_filename="test.pdb",
        source_format="pdb",
        source_file_sha256="0" * 64,
        file_size_bytes=100,
        provenance="unverified",
    )
    with pytest.raises(ValidationError):
        meta.structure_id = "mutated"  # type: ignore

    res = StructureResidue(
        chain_id="A",
        original_resseq=1,
        insertion_code=" ",
        three_letter_code="ALA",
        one_letter_code="A",
        original_residue_index=0,
        sequence_index=0,
        has_ca=True,
        ca_coordinates=[0.0, 0.0, 0.0],
    )
    with pytest.raises(ValidationError):
        res.has_ca = False  # type: ignore


def test_structure_validation_result_valid():
    """Verifies StructureValidationResult construction and coverage calculation."""
    val = StructureValidationResult(
        structure_valid=True,
        extracted_sequence="ACDEF",
        total_residue_count=5,
        resolved_ca_count=5,
        coordinate_coverage=1.0,
        missing_ca_positions=[],
        duplicate_atom_records=0,
    )
    assert val.structure_valid is True
    assert val.coordinate_coverage == 1.0
    assert val.total_residue_count == 5
    assert len(val.missing_ca_positions) == 0


def test_non_standard_and_mismatch_records():
    """Verifies NonStandardResidueRecord and SequenceMismatchRecord schemas."""
    non_std = NonStandardResidueRecord(
        position=3,
        resseq=4,
        chain_id="A",
        three_letter_code="MSE",
        mapped_one_letter="M",
        mapped_standard_name="MET",
        is_mapped=True,
    )
    assert non_std.mapped_one_letter == "M"

    mismatch = SequenceMismatchRecord(
        position=2,
        expected_aa="A",
        structure_aa="G",
        resseq=3,
        chain_id="A",
    )
    assert mismatch.expected_aa == "A"
    assert mismatch.structure_aa == "G"


def test_structure_record_serialization_roundtrip():
    """Verifies full StructureRecord serialization and deserialization."""
    meta = StructureFileMetadata(
        structure_id="rec_test",
        source_filename="test.pdb",
        source_format="pdb",
        source_file_sha256="e" * 64,
        file_size_bytes=500,
        provenance="adapter_verified",
        is_mock=False,
    )
    res = StructureResidue(
        chain_id="A",
        original_resseq=1,
        insertion_code=" ",
        three_letter_code="MET",
        one_letter_code="M",
        original_residue_index=0,
        sequence_index=0,
        has_ca=True,
        ca_coordinates=[0.0, 0.0, 0.0],
    )
    val = StructureValidationResult(
        structure_valid=True,
        extracted_sequence="M",
        total_residue_count=1,
        resolved_ca_count=1,
        coordinate_coverage=1.0,
        missing_ca_positions=[],
    )
    record = StructureRecord(
        metadata=meta,
        selected_chain="A",
        available_chains=["A"],
        extracted_sequence="M",
        sequence_length=1,
        residues=[res],
        validation_result=val,
        ca_coordinates=[[0.0, 0.0, 0.0]],
        mean_plddt=92.5,
        plddt_per_residue=[92.5],
    )

    dumped = record.model_dump()
    json_str = record.model_dump_json()
    reloaded = StructureRecord.model_validate(dumped)

    assert reloaded.metadata.structure_id == "rec_test"
    assert reloaded.extracted_sequence == "M"
    assert reloaded.mean_plddt == 92.5
    assert len(reloaded.residues) == 1
    assert "rec_test" in json_str
