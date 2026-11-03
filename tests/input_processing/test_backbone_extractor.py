"""Unit tests for Component 4: Backbone Extractor."""

import numpy as np
import pytest

from input_processing.pdb_parser import ProteinPDBParser
from input_processing.chain_selector import ChainSelector
from input_processing.backbone_extractor import BackboneExtractor


COMPLETE_BACKBONE_PDB = """HEADER    COMPLETE BACKBONE                       01-JAN-26   XXXX              
ATOM      1  N   ALA A   1       1.000   2.000   3.000  1.00 20.00           N  
ATOM      2  CA  ALA A   1       4.000   5.000   6.000  1.00 20.00           C  
ATOM      3  C   ALA A   1       7.000   8.000   9.000  1.00 20.00           C  
ATOM      4  O   ALA A   1      10.000  11.000  12.000  1.00 20.00           O  
ATOM      5  N   GLY A   2      13.000  14.000  15.000  1.00 20.00           N  
ATOM      6  CA  GLY A   2      16.000  17.000  18.000  1.00 20.00           C  
ATOM      7  C   GLY A   2      19.000  20.000  21.000  1.00 20.00           C  
ATOM      8  O   GLY A   2      22.000  23.000  24.000  1.00 20.00           O  
TER       9      GLY A   2                                                      
END
"""

MISSING_ATOMS_PDB = """HEADER    MISSING ATOMS PDB                       01-JAN-26   XXXX              
ATOM      1  N   ALA A   1       1.000   2.000   3.000  1.00 20.00           N  
ATOM      2  C   ALA A   1       7.000   8.000   9.000  1.00 20.00           C  
ATOM      3  O   ALA A   1      10.000  11.000  12.000  1.00 20.00           O  
ATOM      4  N   GLY A   2      13.000  14.000  15.000  1.00 20.00           N  
ATOM      5  CA  GLY A   2      16.000  17.000  18.000  1.00 20.00           C  
ATOM      6  C   GLY A   2      19.000  20.000  21.000  1.00 20.00           C  
TER       7      GLY A   2                                                      
END
"""


def test_complete_backbone_extraction(tmp_path):
    pdb_file = tmp_path / "complete.pdb"
    pdb_file.write_text(COMPLETE_BACKBONE_PDB)
    
    parser = ProteinPDBParser()
    structure = parser.parse_file(str(pdb_file))
    model = parser.get_model(structure, 0)
    chain = ChainSelector.select_chain(model, "A")
    
    backbone = BackboneExtractor.extract_backbone(chain)
    
    assert backbone.length == 2
    assert backbone.coordinates.shape == (2, 4, 3)
    assert not np.isnan(backbone.coordinates).any()
    assert len(backbone.missing_atoms) == 0
    
    # Check specific atom coordinates
    np.testing.assert_allclose(backbone.coordinates[0, 0, :], [1.0, 2.0, 3.0])  # ALA N
    np.testing.assert_allclose(backbone.coordinates[0, 1, :], [4.0, 5.0, 6.0])  # ALA CA
    np.testing.assert_allclose(backbone.coordinates[0, 2, :], [7.0, 8.0, 9.0])  # ALA C
    np.testing.assert_allclose(backbone.coordinates[0, 3, :], [10.0, 11.0, 12.0]) # ALA O


def test_missing_atoms_recorded_as_nan(tmp_path):
    pdb_file = tmp_path / "missing.pdb"
    pdb_file.write_text(MISSING_ATOMS_PDB)
    
    parser = ProteinPDBParser()
    structure = parser.parse_file(str(pdb_file))
    model = parser.get_model(structure, 0)
    chain = ChainSelector.select_chain(model, "A")
    
    backbone = BackboneExtractor.extract_backbone(chain)
    
    assert backbone.length == 2
    # Residue 0 (ALA) is missing CA (index 1)
    assert np.isnan(backbone.coordinates[0, 1, :]).all()
    # Ensure it wasn't replaced with zeros!
    assert not np.allclose(backbone.coordinates[0, 1, :], [0.0, 0.0, 0.0])
    assert 0 in backbone.missing_atoms
    assert "CA" in backbone.missing_atoms[0]
    
    # Residue 1 (GLY) is missing O (index 3)
    assert np.isnan(backbone.coordinates[1, 3, :]).all()
    assert 1 in backbone.missing_atoms
    assert "O" in backbone.missing_atoms[1]


def test_serialization_dict(tmp_path):
    pdb_file = tmp_path / "missing.pdb"
    pdb_file.write_text(MISSING_ATOMS_PDB)
    
    parser = ProteinPDBParser()
    structure = parser.parse_file(str(pdb_file))
    model = parser.get_model(structure, 0)
    chain = ChainSelector.select_chain(model, "A")
    
    backbone = BackboneExtractor.extract_backbone(chain)
    ser_dict = backbone.to_serializable_dict()
    
    assert "N" in ser_dict and "CA" in ser_dict and "C" in ser_dict and "O" in ser_dict
    assert len(ser_dict["CA"]) == 2
    assert ser_dict["CA"][0] is None  # Missing CA in residue 0
    assert ser_dict["CA"][1] == [16.0, 17.0, 18.0]
    assert ser_dict["O"][1] is None   # Missing O in residue 1
