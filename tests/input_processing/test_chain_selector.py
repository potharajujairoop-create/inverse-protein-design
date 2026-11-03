"""Unit tests for Component 2: Chain Selector."""

import pytest
from Bio.PDB import PDBParser

from input_processing.pdb_parser import ProteinPDBParser
from input_processing.chain_selector import ChainSelector
from input_processing.exceptions import ChainSelectionError


MULTI_CHAIN_PDB_CONTENT = """HEADER    MULTI CHAIN TEST                        01-JAN-26   XXXX              
ATOM      1  N   ALA A   1      10.000  10.000  10.000  1.00 20.00           N  
ATOM      2  CA  ALA A   1      11.000  10.000  10.000  1.00 20.00           C  
ATOM      3  C   ALA A   1      12.000  10.000  11.000  1.00 20.00           C  
ATOM      4  O   ALA A   1      12.500   9.000  11.500  1.00 20.00           O  
TER       5      ALA A   1                                                      
ATOM      6  N   GLY B   1      20.000  20.000  20.000  1.00 20.00           N  
ATOM      7  CA  GLY B   1      21.000  20.000  20.000  1.00 20.00           C  
ATOM      8  C   GLY B   1      22.000  20.000  21.000  1.00 20.00           C  
ATOM      9  O   GLY B   1      22.500  19.000  21.500  1.00 20.00           O  
TER      10      GLY B   1                                                      
HETATM   11  O   HOH W   1      30.000  30.000  30.000  1.00 30.00           O  
END
"""

SINGLE_CHAIN_PDB_CONTENT = """HEADER    SINGLE CHAIN TEST                       01-JAN-26   XXXX              
ATOM      1  N   MET A   1      10.000  10.000  10.000  1.00 20.00           N  
ATOM      2  CA  MET A   1      11.000  10.000  10.000  1.00 20.00           C  
ATOM      3  C   MET A   1      12.000  10.000  11.000  1.00 20.00           C  
ATOM      4  O   MET A   1      12.500   9.000  11.500  1.00 20.00           O  
TER       5      MET A   1                                                      
END
"""

WATER_ONLY_PDB_CONTENT = """HEADER    WATER ONLY TEST                         01-JAN-26   XXXX              
HETATM    1  O   HOH W   1      30.000  30.000  30.000  1.00 30.00           O  
END
"""


def test_get_available_chains_multi(tmp_path):
    pdb_file = tmp_path / "multi.pdb"
    pdb_file.write_text(MULTI_CHAIN_PDB_CONTENT)
    
    parser = ProteinPDBParser()
    structure = parser.parse_file(str(pdb_file))
    model = parser.get_model(structure, 0)
    
    chains = ChainSelector.get_available_chains(model)
    assert chains == ["A", "B"]
    # Chain 'W' is excluded because it only has water


def test_select_chain_auto_single(tmp_path):
    pdb_file = tmp_path / "single.pdb"
    pdb_file.write_text(SINGLE_CHAIN_PDB_CONTENT)
    
    parser = ProteinPDBParser()
    structure = parser.parse_file(str(pdb_file))
    model = parser.get_model(structure, 0)
    
    # Auto-select without specifying requested_chain_id
    chain = ChainSelector.select_chain(model)
    assert chain.id == "A"


def test_select_chain_multi_requires_id(tmp_path):
    pdb_file = tmp_path / "multi.pdb"
    pdb_file.write_text(MULTI_CHAIN_PDB_CONTENT)
    
    parser = ProteinPDBParser()
    structure = parser.parse_file(str(pdb_file))
    model = parser.get_model(structure, 0)
    
    with pytest.raises(ChainSelectionError, match="multiple protein chains"):
        ChainSelector.select_chain(model)


def test_select_chain_explicit_choice(tmp_path):
    pdb_file = tmp_path / "multi.pdb"
    pdb_file.write_text(MULTI_CHAIN_PDB_CONTENT)
    
    parser = ProteinPDBParser()
    structure = parser.parse_file(str(pdb_file))
    model = parser.get_model(structure, 0)
    
    chain_b = ChainSelector.select_chain(model, "B")
    assert chain_b.id == "B"


def test_select_chain_invalid_id(tmp_path):
    pdb_file = tmp_path / "multi.pdb"
    pdb_file.write_text(MULTI_CHAIN_PDB_CONTENT)
    
    parser = ProteinPDBParser()
    structure = parser.parse_file(str(pdb_file))
    model = parser.get_model(structure, 0)
    
    with pytest.raises(ChainSelectionError, match="does not exist in model"):
        ChainSelector.select_chain(model, "Z")


def test_select_chain_water_only_raises(tmp_path):
    pdb_file = tmp_path / "water.pdb"
    pdb_file.write_text(WATER_ONLY_PDB_CONTENT)
    
    parser = ProteinPDBParser()
    structure = parser.parse_file(str(pdb_file))
    model = parser.get_model(structure, 0)
    
    with pytest.raises(ChainSelectionError, match="No protein-containing chains"):
        ChainSelector.select_chain(model)
