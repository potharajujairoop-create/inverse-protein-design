"""End-to-end integration tests for Component 7: Preprocessing Coordinator."""

import pytest
from input_processing.preprocessing import process_target_pdb
from input_processing.exceptions import PDBParsingError, ChainSelectionError


VALID_SINGLE_CHAIN_PDB = """HEADER    VALID SINGLE CHAIN                      01-JAN-26   XXXX              
ATOM      1  N   MET A   1       0.000   0.000   0.000  1.00 20.00           N  
ATOM      2  CA  MET A   1       1.400   0.000   0.000  1.00 20.00           C  
ATOM      3  C   MET A   1       2.400   0.000   0.000  1.00 20.00           C  
ATOM      4  O   MET A   1       2.400   1.200   0.000  1.00 20.00           O  
ATOM      5  N   ALA A   2       3.730   0.000   0.000  1.00 20.00           N  
ATOM      6  CA  ALA A   2       5.100   0.000   0.000  1.00 20.00           C  
ATOM      7  C   ALA A   2       6.100   0.000   0.000  1.00 20.00           C  
ATOM      8  O   ALA A   2       6.100   1.200   0.000  1.00 20.00           O  
TER       9      ALA A   2                                                      
END
"""

MULTI_CHAIN_PDB = """HEADER    MULTI CHAIN                             01-JAN-26   XXXX              
ATOM      1  N   MET A   1       0.000   0.000   0.000  1.00 20.00           N  
ATOM      2  CA  MET A   1       1.400   0.000   0.000  1.00 20.00           C  
ATOM      3  C   MET A   1       2.400   0.000   0.000  1.00 20.00           C  
ATOM      4  O   MET A   1       2.400   1.200   0.000  1.00 20.00           O  
TER       5      MET A   1                                                      
ATOM      6  N   GLY B   1      10.000   0.000   0.000  1.00 20.00           N  
ATOM      7  CA  GLY B   1      11.400   0.000   0.000  1.00 20.00           C  
ATOM      8  C   GLY B   1      12.400   0.000   0.000  1.00 20.00           C  
ATOM      9  O   GLY B   1      12.400   1.200   0.000  1.00 20.00           O  
TER      10      GLY B   1                                                      
END
"""

MISSING_CA_PDB = """HEADER    MISSING CA                              01-JAN-26   XXXX              
ATOM      1  N   MET A   1       0.000   0.000   0.000  1.00 20.00           N  
ATOM      2  C   MET A   1       2.400   0.000   0.000  1.00 20.00           C  
ATOM      3  O   MET A   1       2.400   1.200   0.000  1.00 20.00           O  
TER       4      MET A   1                                                      
END
"""

MISSING_N_PDB = """HEADER    MISSING N                               01-JAN-26   XXXX              
ATOM      1  CA  MET A   1       1.400   0.000   0.000  1.00 20.00           C  
ATOM      2  C   MET A   1       2.400   0.000   0.000  1.00 20.00           C  
ATOM      3  O   MET A   1       2.400   1.200   0.000  1.00 20.00           O  
TER       4      MET A   1                                                      
END
"""

MISSING_C_PDB = """HEADER    MISSING C                               01-JAN-26   XXXX              
ATOM      1  N   MET A   1       0.000   0.000   0.000  1.00 20.00           N  
ATOM      2  CA  MET A   1       1.400   0.000   0.000  1.00 20.00           C  
ATOM      3  O   MET A   1       2.400   1.200   0.000  1.00 20.00           O  
TER       4      MET A   1                                                      
END
"""

MISSING_O_PDB = """HEADER    MISSING O                               01-JAN-26   XXXX              
ATOM      1  N   MET A   1       0.000   0.000   0.000  1.00 20.00           N  
ATOM      2  CA  MET A   1       1.400   0.000   0.000  1.00 20.00           C  
ATOM      3  C   MET A   1       2.400   0.000   0.000  1.00 20.00           C  
TER       4      MET A   1                                                      
END
"""

CHAIN_BREAK_AND_GAP_PDB = """HEADER    CHAIN BREAK AND GAP                     01-JAN-26   XXXX              
ATOM      1  N   MET A   1       0.000   0.000   0.000  1.00 20.00           N  
ATOM      2  CA  MET A   1       1.400   0.000   0.000  1.00 20.00           C  
ATOM      3  C   MET A   1       2.400   0.000   0.000  1.00 20.00           C  
ATOM      4  O   MET A   1       2.400   1.200   0.000  1.00 20.00           O  
ATOM      5  N   ALA A  10      20.000   0.000   0.000  1.00 20.00           N  
ATOM      6  CA  ALA A  10      21.400   0.000   0.000  1.00 20.00           C  
ATOM      7  C   ALA A  10      22.400   0.000   0.000  1.00 20.00           C  
ATOM      8  O   ALA A  10      22.400   1.200   0.000  1.00 20.00           O  
TER       9      ALA A  10                                                      
END
"""

INSERTION_AND_MODIFIED_PDB = """HEADER    INSERTION AND MODIFIED                  01-JAN-26   XXXX              
ATOM      1  N   MSE A   1       0.000   0.000   0.000  1.00 20.00           N  
ATOM      2  CA  MSE A   1       1.400   0.000   0.000  1.00 20.00           C  
ATOM      3  C   MSE A   1       2.400   0.000   0.000  1.00 20.00           C  
ATOM      4  O   MSE A   1       2.400   1.200   0.000  1.00 20.00           O  
ATOM      5  N   PRO A   1A      3.730   0.000   0.000  1.00 20.00           N  
ATOM      6  CA  PRO A   1A      5.100   0.000   0.000  1.00 20.00           C  
ATOM      7  C   PRO A   1A      6.100   0.000   0.000  1.00 20.00           C  
ATOM      8  O   PRO A   1A      6.100   1.200   0.000  1.00 20.00           O  
TER       9      PRO A   1A                                                     
END
"""


def test_e2e_valid_single_chain(tmp_path):
    pdb = tmp_path / "single.pdb"
    pdb.write_text(VALID_SINGLE_CHAIN_PDB)
    
    result = process_target_pdb(str(pdb))
    assert result.validation_status == "PASSED"
    assert result.selected_chain == "A"
    assert result.extracted_sequence == "MA"
    assert result.sequence_length == 2
    assert result.proteinsolver_compatible
    assert result.proteinmpnn_compatible
    assert result.esmif1_compatible
    assert len(result.validation_errors) == 0


def test_e2e_multi_chain_selection(tmp_path):
    pdb = tmp_path / "multi.pdb"
    pdb.write_text(MULTI_CHAIN_PDB)
    
    # Auto-selection without chain specified raises ChainSelectionError for multi-chain
    with pytest.raises(ChainSelectionError):
        process_target_pdb(str(pdb))
        
    # Explicit selection of chain B
    result = process_target_pdb(str(pdb), selected_chain_id="B")
    assert result.selected_chain == "B"
    assert result.extracted_sequence == "G"
    assert result.sequence_length == 1


def test_e2e_missing_ca_atom(tmp_path):
    pdb = tmp_path / "missing_ca.pdb"
    pdb.write_text(MISSING_CA_PDB)
    
    result = process_target_pdb(str(pdb))
    assert result.validation_status == "FAILED"
    assert not result.proteinsolver_compatible
    assert not result.proteinmpnn_compatible
    assert not result.esmif1_compatible
    assert any("MISSING_CA_ATOM" in err for err in result.validation_errors)


def test_e2e_missing_n_atom(tmp_path):
    pdb = tmp_path / "missing_n.pdb"
    pdb.write_text(MISSING_N_PDB)
    
    result = process_target_pdb(str(pdb))
    assert result.validation_status == "FAILED"
    assert not result.proteinmpnn_compatible
    assert not result.esmif1_compatible
    assert any("MISSING_BACKBONE_CORE" in err for err in result.validation_errors)


def test_e2e_missing_c_atom(tmp_path):
    pdb = tmp_path / "missing_c.pdb"
    pdb.write_text(MISSING_C_PDB)
    
    result = process_target_pdb(str(pdb))
    assert result.validation_status == "FAILED"
    assert not result.proteinmpnn_compatible
    assert not result.esmif1_compatible
    assert any("MISSING_BACKBONE_CORE" in err for err in result.validation_errors)


def test_e2e_missing_o_atom(tmp_path):
    pdb = tmp_path / "missing_o.pdb"
    pdb.write_text(MISSING_O_PDB)
    
    result = process_target_pdb(str(pdb))
    # Missing O produces warnings, not fatal failure
    assert result.validation_status == "WARNINGS"
    assert result.proteinsolver_compatible
    assert result.esmif1_compatible
    assert any("MISSING_O_ATOM" in w for w in result.validation_warnings)


def test_e2e_chain_break_and_gap(tmp_path):
    pdb = tmp_path / "break_gap.pdb"
    pdb.write_text(CHAIN_BREAK_AND_GAP_PDB)
    
    result = process_target_pdb(str(pdb))
    assert result.validation_status == "WARNINGS"
    assert len(result.chain_breaks) == 1
    assert len(result.missing_residues) == 1
    assert result.missing_residues[0] == 1  # Gap after resseq 1


def test_e2e_insertion_and_modified_residue(tmp_path):
    pdb = tmp_path / "mod_ins.pdb"
    pdb.write_text(INSERTION_AND_MODIFIED_PDB)
    
    result = process_target_pdb(str(pdb))
    # MSE is mapped to M; PRO at 1A has insertion code 'A'
    assert result.extracted_sequence == "MP"
    assert result.residue_mappings[0].amino_acid_1 == "M"
    assert result.residue_mappings[0].amino_acid_3 == "MSE"
    assert result.residue_mappings[1].pdb_icode == "A"


def test_e2e_invalid_pdb_path():
    with pytest.raises(PDBParsingError):
        process_target_pdb("non_existent_file_xyz.pdb")
