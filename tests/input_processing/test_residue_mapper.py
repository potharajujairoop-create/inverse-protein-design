"""Unit tests for Component 6: Residue Mapper."""

import numpy as np
import pytest

from input_processing.models import ResidueIdentifier
from input_processing.sequence_extractor import ExtractedSequenceData
from input_processing.backbone_extractor import ExtractedBackboneData
from input_processing.residue_mapper import ResidueMapper


def test_residue_mapper_creation_and_lookups():
    res_ids = [
        ResidueIdentifier(chain_id="A", resseq=10, icode=" ", resname="ALA", hetero_flag=" "),
        ResidueIdentifier(chain_id="A", resseq=10, icode="A", resname="PRO", hetero_flag=" "),
        ResidueIdentifier(chain_id="A", resseq=11, icode=" ", resname="GLY", hetero_flag=" "),
    ]
    seq_data = ExtractedSequenceData(
        sequence="APG",
        residue_identifiers=res_ids,
        unsupported_residues=[]
    )
    coords = np.zeros((3, 4, 3))
    backbone_data = ExtractedBackboneData(
        coordinates=coords,
        atom_names=["N", "CA", "C", "O"],
        residue_identifiers=res_ids,
        missing_atoms={1: ["O"]}  # Residue 1 (PRO 10A) is missing O
    )

    mapper = ResidueMapper.create_mapping(seq_data, backbone_data)
    assert len(mapper) == 3

    # Lookup by sequence index
    m0 = mapper.get_by_sequence_index(0)
    assert m0 is not None
    assert m0.amino_acid_1 == "A"
    assert m0.pdb_resseq == 10
    assert m0.pdb_icode == " "
    assert m0.has_complete_backbone is True

    # Lookup by sequence index for residue with missing atom
    m1 = mapper.get_by_sequence_index(1)
    assert m1 is not None
    assert m1.amino_acid_1 == "P"
    assert m1.pdb_resseq == 10
    assert m1.pdb_icode == "A"
    assert m1.has_complete_backbone is False
    assert m1.missing_atoms == ["O"]

    # Lookup by PDB resseq and icode
    m_pdb = mapper.get_by_pdb_resseq(10, icode="A")
    assert m_pdb is not None
    assert m_pdb.sequence_index == 1
    assert m_pdb.amino_acid_1 == "P"

    # Non-existent lookups return None
    assert mapper.get_by_sequence_index(99) is None
    assert mapper.get_by_pdb_resseq(999) is None
