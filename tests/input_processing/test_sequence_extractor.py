"""Unit tests for Component 3: Sequence Extractor."""

import pytest
from Bio.PDB import PDBParser

from input_processing.pdb_parser import ProteinPDBParser
from input_processing.chain_selector import ChainSelector
from input_processing.sequence_extractor import SequenceExtractor
from input_processing.exceptions import SequenceExtractionError


ALL_CANONICAL_PDB = """HEADER    CANONICAL 20 TEST                       01-JAN-26   XXXX              
ATOM      1  N   ALA A   1       0.000   0.000   0.000  1.00 20.00           N  
ATOM      2  CA  ALA A   1       1.000   0.000   0.000  1.00 20.00           C  
ATOM      3  C   ALA A   1       2.000   0.000   0.000  1.00 20.00           C  
ATOM      4  O   ALA A   1       2.500   1.000   0.000  1.00 20.00           O  
ATOM      5  N   CYS A   2       3.000   0.000   0.000  1.00 20.00           N  
ATOM      6  CA  CYS A   2       4.000   0.000   0.000  1.00 20.00           C  
ATOM      7  C   CYS A   2       5.000   0.000   0.000  1.00 20.00           C  
ATOM      8  O   CYS A   2       5.500   1.000   0.000  1.00 20.00           O  
ATOM      9  N   ASP A   3       6.000   0.000   0.000  1.00 20.00           N  
ATOM     10  CA  ASP A   3       7.000   0.000   0.000  1.00 20.00           C  
ATOM     11  C   ASP A   3       8.000   0.000   0.000  1.00 20.00           C  
ATOM     12  O   ASP A   3       8.500   1.000   0.000  1.00 20.00           O  
ATOM     13  N   MSE A   4       9.000   0.000   0.000  1.00 20.00           N  
ATOM     14  CA  MSE A   4      10.000   0.000   0.000  1.00 20.00           C  
ATOM     15  C   MSE A   4      11.000   0.000   0.000  1.00 20.00           C  
ATOM     16  O   MSE A   4      11.500   1.000   0.000  1.00 20.00           O  
ATOM     17  N   XYZ A   5      12.000   0.000   0.000  1.00 20.00           N  
ATOM     18  CA  XYZ A   5      13.000   0.000   0.000  1.00 20.00           C  
ATOM     19  C   XYZ A   5      14.000   0.000   0.000  1.00 20.00           C  
ATOM     20  O   XYZ A   5      14.500   1.000   0.000  1.00 20.00           O  
TER      21      XYZ A   5                                                      
END
"""

INSERTION_PDB = """HEADER    INSERTION TEST                          01-JAN-26   XXXX              
ATOM      1  N   GLY A  10       0.000   0.000   0.000  1.00 20.00           N  
ATOM      2  CA  GLY A  10       1.000   0.000   0.000  1.00 20.00           C  
ATOM      3  C   GLY A  10       2.000   0.000   0.000  1.00 20.00           C  
ATOM      4  O   GLY A  10       2.500   1.000   0.000  1.00 20.00           O  
ATOM      5  N   PRO A  10A      3.000   0.000   0.000  1.00 20.00           N  
ATOM      6  CA  PRO A  10A      4.000   0.000   0.000  1.00 20.00           C  
ATOM      7  C   PRO A  10A      5.000   0.000   0.000  1.00 20.00           C  
ATOM      8  O   PRO A  10A      5.500   1.000   0.000  1.00 20.00           O  
TER       9      PRO A  10A                                                     
END
"""


def test_sequence_extraction_with_modified_and_unsupported(tmp_path):
    pdb_file = tmp_path / "seq_test.pdb"
    pdb_file.write_text(ALL_CANONICAL_PDB)
    
    parser = ProteinPDBParser()
    structure = parser.parse_file(str(pdb_file))
    model = parser.get_model(structure, 0)
    chain = ChainSelector.select_chain(model, "A")
    
    extracted = SequenceExtractor.extract_sequence(chain)
    
    # ALA -> A, CYS -> C, ASP -> D, MSE -> M (modified mapped), XYZ -> X (unsupported recorded)
    assert extracted.sequence == "ACDMX"
    assert extracted.length == 5
    assert len(extracted.residue_identifiers) == 5
    
    # Check unsupported record
    assert len(extracted.unsupported_residues) == 1
    seq_idx, res_id = extracted.unsupported_residues[0]
    assert seq_idx == 4
    assert res_id.resname == "XYZ"
    assert res_id.resseq == 5


def test_sequence_extraction_insertion_codes(tmp_path):
    pdb_file = tmp_path / "insertion_test.pdb"
    pdb_file.write_text(INSERTION_PDB)
    
    parser = ProteinPDBParser()
    structure = parser.parse_file(str(pdb_file))
    model = parser.get_model(structure, 0)
    chain = ChainSelector.select_chain(model, "A")
    
    extracted = SequenceExtractor.extract_sequence(chain)
    assert extracted.sequence == "GP"
    assert extracted.residue_identifiers[0].resseq == 10
    assert extracted.residue_identifiers[0].icode == " "
    assert extracted.residue_identifiers[1].resseq == 10
    assert extracted.residue_identifiers[1].icode == "A"
    assert extracted.residue_identifiers[1].formatted_id == "A:PRO:10^A"
