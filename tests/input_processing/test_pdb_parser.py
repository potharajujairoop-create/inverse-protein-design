"""Unit tests for Component 1: PDB Parser."""

import os
import tempfile
import pytest
from Bio.PDB import PDBParser

from input_processing.pdb_parser import ProteinPDBParser, is_protein_residue
from input_processing.exceptions import PDBParsingError


# Small synthetic PDB fixture with 2 residues, waters, and alternate locations
MINIMAL_PDB_CONTENT = """HEADER    TEST PROTEIN                            01-JAN-26   XXXX              
ATOM      1  N   ALA A   1      11.104  13.207  10.000  1.00 20.00           N  
ATOM      2  CA  ALA A   1      12.000  14.000  10.000  1.00 20.00           C  
ATOM      3  C   ALA A   1      13.000  14.000  11.000  1.00 20.00           C  
ATOM      4  O   ALA A   1      13.500  13.000  11.500  1.00 20.00           O  
ATOM      5  N  AGLY A   2      13.500  15.200  11.200  0.60 20.00           N  
ATOM      6  N  BGLY A   2      13.600  15.300  11.100  0.40 20.00           N  
ATOM      7  CA  GLY A   2      14.500  15.500  12.000  1.00 20.00           C  
ATOM      8  C   GLY A   2      15.500  15.500  11.000  1.00 20.00           C  
ATOM      9  O   GLY A   2      16.000  14.500  10.500  1.00 20.00           O  
HETATM   10  O   HOH A 101      20.000  20.000  20.000  1.00 30.00           O  
TER      11      GLY A   2                                                      
END
"""

INSERTION_CODE_PDB_CONTENT = """HEADER    INSERTION TEST                          01-JAN-26   XXXX              
ATOM      1  N   ALA A  50      10.000  10.000  10.000  1.00 20.00           N  
ATOM      2  CA  ALA A  50      11.000  10.000  10.000  1.00 20.00           C  
ATOM      3  C   ALA A  50      12.000  10.000  11.000  1.00 20.00           C  
ATOM      4  O   ALA A  50      12.500   9.000  11.500  1.00 20.00           O  
ATOM      5  N   PRO A  50A     12.800  11.200  11.200  1.00 20.00           N  
ATOM      6  CA  PRO A  50A     13.500  11.500  12.000  1.00 20.00           C  
ATOM      7  C   PRO A  50A     14.500  11.500  11.000  1.00 20.00           C  
ATOM      8  O   PRO A  50A     15.000  10.500  10.500  1.00 20.00           O  
ATOM      9  N   VAL A  51      15.000  12.500  11.000  1.00 20.00           N  
ATOM     10  CA  VAL A  51      16.000  12.500  12.000  1.00 20.00           C  
ATOM     11  C   VAL A  51      17.000  12.500  11.000  1.00 20.00           C  
ATOM     12  O   VAL A  51      17.500  11.500  10.500  1.00 20.00           O  
TER      13      VAL A  51                                                      
END
"""


def test_pdb_parser_success(tmp_path):
    pdb_file = tmp_path / "test.pdb"
    pdb_file.write_text(MINIMAL_PDB_CONTENT)
    
    parser = ProteinPDBParser()
    structure = parser.parse_file(str(pdb_file))
    
    assert structure is not None
    assert structure.id == "test"
    model = parser.get_model(structure, 0)
    assert model is not None
    chains = parser.get_protein_chains(model)
    assert len(chains) == 1
    assert chains[0].id == "A"


def test_pdb_parser_nonexistent_file():
    parser = ProteinPDBParser()
    with pytest.raises(PDBParsingError, match="does not exist"):
        parser.parse_file("nonexistent_file_path_12345.pdb")


def test_pdb_parser_empty_file(tmp_path):
    empty_file = tmp_path / "empty.pdb"
    empty_file.write_text("")
    
    parser = ProteinPDBParser()
    with pytest.raises(PDBParsingError, match="is empty"):
        parser.parse_file(str(empty_file))


def test_pdb_parser_model_out_of_range(tmp_path):
    pdb_file = tmp_path / "test.pdb"
    pdb_file.write_text(MINIMAL_PDB_CONTENT)
    
    parser = ProteinPDBParser()
    structure = parser.parse_file(str(pdb_file))
    
    with pytest.raises(PDBParsingError, match="out of range"):
        parser.get_model(structure, 99)


def test_is_protein_residue_filters_water(tmp_path):
    pdb_file = tmp_path / "test.pdb"
    pdb_file.write_text(MINIMAL_PDB_CONTENT)
    
    parser = ProteinPDBParser()
    structure = parser.parse_file(str(pdb_file))
    model = parser.get_model(structure, 0)
    chain_a = model["A"]
    
    residues = list(chain_a.get_residues())
    # ALA (resseq 1), GLY (resseq 2), HOH (resseq 101)
    protein_residues = [r for r in residues if is_protein_residue(r)]
    assert len(protein_residues) == 2
    assert protein_residues[0].get_resname() == "ALA"
    assert protein_residues[1].get_resname() == "GLY"


def test_insertion_code_residues_identified(tmp_path):
    pdb_file = tmp_path / "insertion.pdb"
    pdb_file.write_text(INSERTION_CODE_PDB_CONTENT)
    
    parser = ProteinPDBParser()
    structure = parser.parse_file(str(pdb_file))
    model = parser.get_model(structure, 0)
    chain = parser.get_protein_chains(model)[0]
    
    protein_residues = [r for r in chain.get_residues() if is_protein_residue(r)]
    assert len(protein_residues) == 3
    icodes = [r.get_id()[2] for r in protein_residues]
    assert icodes == [" ", "A", " "]
