"""End-to-end integration tests for ProteinSolverAdapter."""

import pytest
from input_processing.preprocessing import process_target_pdb
from sequence_generation.proteinsolver.adapter import ProteinSolverAdapter
from sequence_generation.proteinsolver.config import ProteinSolverConfig
from sequence_generation.proteinsolver.exceptions import InputConversionError


SAMPLE_PDB_CONTENT = """HEADER    ADAPTER TEST                            01-JAN-26   XXXX              
ATOM      1  N   MET A   1       0.000   0.000   0.000  1.00 20.00           N  
ATOM      2  CA  MET A   1       1.400   0.000   0.000  1.00 20.00           C  
ATOM      3  C   MET A   1       2.400   0.000   0.000  1.00 20.00           C  
ATOM      4  O   MET A   1       2.400   1.200   0.000  1.00 20.00           O  
ATOM      5  N   ALA A   2       3.730   0.000   0.000  1.00 20.00           N  
ATOM      6  CA  ALA A   2       5.100   0.000   0.000  1.00 20.00           C  
ATOM      7  C   ALA A   2       6.100   0.000   0.000  1.00 20.00           C  
ATOM      8  O   ALA A   2       6.100   1.200   0.000  1.00 20.00           O  
ATOM      9  N   GLY A   3       7.430   0.000   0.000  1.00 20.00           N  
ATOM     10  CA  GLY A   3       8.800   0.000   0.000  1.00 20.00           C  
ATOM     11  C   GLY A   3       9.800   0.000   0.000  1.00 20.00           C  
ATOM     12  O   GLY A   3       9.800   1.200   0.000  1.00 20.00           O  
TER      13      GLY A   3                                                      
END
"""

INCOMPATIBLE_PDB_CONTENT = """HEADER    INCOMPATIBLE TEST                       01-JAN-26   XXXX              
ATOM      1  N   MET A   1       0.000   0.000   0.000  1.00 20.00           N  
ATOM      2  C   MET A   1       2.400   0.000   0.000  1.00 20.00           C  
ATOM      3  O   MET A   1       2.400   1.200   0.000  1.00 20.00           O  
TER       4      MET A   1                                                      
END
"""


def test_adapter_generate_candidates_e2e(tmp_path):
    pdb_file = tmp_path / "valid.pdb"
    pdb_file.write_text(SAMPLE_PDB_CONTENT)

    # 1. Process structure with Phase 2
    structure_result = process_target_pdb(str(pdb_file), selected_chain_id="A")
    assert structure_result.proteinsolver_compatible is True
    assert structure_result.sequence_length == 3

    # 2. Run ProteinSolver adapter in safe mock mode
    config = ProteinSolverConfig(use_mock=True, num_candidates=5, temperature=0.3, random_seed=42)
    adapter = ProteinSolverAdapter(config)

    assert adapter.model_name == "proteinsolver"

    candidates = adapter.generate_candidates(structure_result)

    assert len(candidates) == 5
    for cand in candidates:
        assert cand.sequence_length == 3
        assert len(cand.sequence) == 3
        assert cand.source_models == ["proteinsolver"]
        assert cand.generation_types == ["ordinary"]
        assert cand.model_scores["proteinsolver"] is not None
        assert cand.generation_provenance[0].model_name == "proteinsolver"


def test_adapter_incompatible_structure_raises(tmp_path):
    pdb_file = tmp_path / "incompatible.pdb"
    pdb_file.write_text(INCOMPATIBLE_PDB_CONTENT)

    structure_result = process_target_pdb(str(pdb_file))
    assert structure_result.proteinsolver_compatible is False

    config = ProteinSolverConfig(use_mock=True)
    adapter = ProteinSolverAdapter(config)

    with pytest.raises(InputConversionError, match="incompatible with ProteinSolver"):
        adapter.generate_candidates(structure_result)
