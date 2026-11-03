"""Component 1: PDB Parser for loading structures and extracting models/chains."""

import os
from typing import Optional, List, Dict, Tuple
from Bio.PDB import PDBParser, Structure, Model, Chain, Residue
from Bio.PDB.PDBExceptions import PDBConstructionException

from input_processing.exceptions import PDBParsingError


# Standard canonical 20 amino acids (3-letter codes)
STANDARD_AMINO_ACIDS_3 = {
    "ALA", "ARG", "ASN", "ASP", "CYS", "GLN", "GLU", "GLY", "HIS", "ILE",
    "LEU", "LYS", "MET", "PHE", "PRO", "SER", "THR", "TRP", "TYR", "VAL"
}

# Common modified amino acids mapped to standard equivalents
MODIFIED_AMINO_ACIDS_3 = {
    "MSE": "MET",  # Selenomethionine
    "CME": "CYS",  # S,S-(2-hydroxyethyl)thiocysteine
    "CSO": "CYS",  # S-hydroxycysteine
    "CSX": "CYS",  # S-oxycysteine
    "CSD": "CYS",  # 3-sulfinoalanine
    "CSS": "CYS",  # S-mercaptocysteine
    "KCX": "LYS",  # Lysine NZ-carboxylic acid
    "MLY": "LYS",  # N-dimethyl-lysine
    "M3L": "LYS",  # N-trimethyl-lysine
    "PTR": "TYR",  # O-phosphotyrosine
    "SEP": "SER",  # O-phosphoserine
    "TPO": "THR",  # O-phosphothreonine
    "HYP": "PRO",  # 4-hydroxyproline
    "SEC": "CYS",  # Selenocysteine
    "PYL": "LYS",  # Pyrrolysine
}


def is_protein_residue(residue: Residue.Residue) -> bool:
    """
    Determines if a Biopython Residue object represents an amino acid residue.
    Excludes waters (HOH), nucleic acids, ions, and common non-peptidic ligands.
    """
    resname = residue.get_resname().strip().upper()
    hetero_flag, _, _ = residue.get_id()
    
    # Waters are explicitly excluded
    if hetero_flag == "W" or resname in {"HOH", "WAT", "H2O", "DOD"}:
        return False
        
    # Standard amino acids
    if resname in STANDARD_AMINO_ACIDS_3:
        return True
        
    # Supported modified amino acids
    if resname in MODIFIED_AMINO_ACIDS_3:
        return True
        
    # If hetero flag is ' ' and residue has CA, N, and C atoms, treat as protein residue
    if hetero_flag == " " and ("CA" in residue or ("N" in residue and "C" in residue)):
        return True
        
    return False


class ProteinPDBParser:
    """Parser for protein PDB files using Biopython PDBParser with safety checks."""

    def __init__(self, quiet: bool = True):
        self.parser = PDBParser(QUIET=quiet, PERMISSIVE=True)

    def parse_file(self, file_path: str, structure_id: Optional[str] = None) -> Structure.Structure:
        """
        Loads and parses a PDB file into a Biopython Structure object.
        
        Args:
            file_path: Absolute or relative path to the .pdb file.
            structure_id: Optional identifier; defaults to filename stem.
            
        Returns:
            Biopython Structure object.
            
        Raises:
            PDBParsingError: If file does not exist, is empty, or cannot be parsed.
        """
        if not os.path.exists(file_path):
            raise PDBParsingError(f"PDB file does not exist: {file_path}", {"path": file_path})

        if os.path.getsize(file_path) == 0:
            raise PDBParsingError(f"PDB file is empty: {file_path}", {"path": file_path})

        if structure_id is None:
            structure_id = os.path.splitext(os.path.basename(file_path))[0]

        try:
            structure = self.parser.get_structure(structure_id, file_path)
        except PDBConstructionException as e:
            raise PDBParsingError(f"Failed to construct PDB structure: {str(e)}", {"path": file_path})
        except Exception as e:
            raise PDBParsingError(f"Unexpected error parsing PDB file: {str(e)}", {"path": file_path})

        models = list(structure.get_models())
        if not models:
            raise PDBParsingError("PDB structure contains no models", {"structure_id": structure_id})

        return structure

    def get_model(self, structure: Structure.Structure, model_index: int = 0) -> Model.Model:
        """Retrieves a specific model from the structure (defaults to first model)."""
        models = list(structure.get_models())
        if model_index < 0 or model_index >= len(models):
            raise PDBParsingError(
                f"Model index {model_index} out of range. Structure contains {len(models)} model(s).",
                {"available_models": len(models), "requested_index": model_index}
            )
        return models[model_index]

    def get_protein_chains(self, model: Model.Model) -> List[Chain.Chain]:
        """
        Extracts all chains from a model that contain at least one protein residue.
        """
        protein_chains = []
        for chain in model.get_chains():
            has_protein = any(is_protein_residue(res) for res in chain.get_residues())
            if has_protein:
                protein_chains.append(chain)
        return protein_chains
