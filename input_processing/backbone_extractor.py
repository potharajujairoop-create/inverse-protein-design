"""Component 4: Backbone Extractor for extracting N, CA, C, O atomic coordinates."""

from typing import List, Dict, Tuple, Optional, Any
import numpy as np
from Bio.PDB import Chain, Residue, Atom

from input_processing.pdb_parser import is_protein_residue
from input_processing.models import ResidueIdentifier
from input_processing.exceptions import BackboneExtractionError


BACKBONE_ATOMS = ["N", "CA", "C", "O"]


class ExtractedBackboneData:
    """Encapsulates extracted backbone coordinates and missing atom tracking."""

    def __init__(
        self,
        coordinates: np.ndarray,  # Shape [L, 4, 3], order: N, CA, C, O; NaN for missing
        atom_names: List[str],
        residue_identifiers: List[ResidueIdentifier],
        missing_atoms: Dict[int, List[str]],  # seq_idx -> ['O', ...]
    ):
        self.coordinates = coordinates
        self.atom_names = atom_names
        self.residue_identifiers = residue_identifiers
        self.missing_atoms = missing_atoms

    @property
    def length(self) -> int:
        return len(self.residue_identifiers)

    def get_atom_coords(self, atom_name: str) -> np.ndarray:
        """Returns [L, 3] coordinate array for specific backbone atom (N, CA, C, or O)."""
        if atom_name not in self.atom_names:
            raise ValueError(f"Unknown backbone atom: {atom_name}")
        idx = self.atom_names.index(atom_name)
        return self.coordinates[:, idx, :]

    def to_serializable_dict(self) -> Dict[str, List[Optional[List[float]]]]:
        """Converts coordinates to JSON/Pydantic serializable dictionary of lists with None for NaN."""
        result: Dict[str, List[Optional[List[float]]]] = {}
        for a_idx, a_name in enumerate(self.atom_names):
            atom_list: List[Optional[List[float]]] = []
            for r_idx in range(self.length):
                coord = self.coordinates[r_idx, a_idx]
                if np.isnan(coord).any():
                    atom_list.append(None)
                else:
                    atom_list.append([round(float(c), 4) for c in coord])
            result[a_name] = atom_list
        return result


class BackboneExtractor:
    """Extracts backbone coordinates (N, CA, C, O) into structured NumPy arrays."""

    @staticmethod
    def _get_best_atom_coord(residue: Residue.Residue, atom_name: str) -> Optional[np.ndarray]:
        """
        Extracts atomic coordinate, resolving alternate locations by taking
        the highest occupancy or primary alternate location (' ' or 'A').
        Returns 1D numpy array of shape (3,) or None if missing.
        """
        if atom_name not in residue:
            return None

        atom = residue[atom_name]

        # Biopython handles disordered atoms via DisorderedAtom
        if atom.is_disordered():
            # Get selected atom (Biopython defaults to highest occupancy or first)
            selected_atom = atom.selected_child
            if selected_atom is None:
                # Fallback to first available child
                children = list(atom.child_dict.values())
                if children:
                    selected_atom = children[0]
                else:
                    return None
            coord = selected_atom.get_coord()
        else:
            coord = atom.get_coord()

        # Check for non-finite coordinates in the PDB
        if not np.all(np.isfinite(coord)):
            return None

        return np.asarray(coord, dtype=np.float64)

    @staticmethod
    def extract_backbone(chain: Chain.Chain) -> ExtractedBackboneData:
        """
        Extracts N, CA, C, O backbone coordinates for all protein residues in chain.
        
        Args:
            chain: Biopython Chain.
            
        Returns:
            ExtractedBackboneData with coordinates array of shape [L, 4, 3].
            Missing atoms are explicitly filled with np.nan and indexed in missing_atoms.
            
        Raises:
            BackboneExtractionError: If chain has no protein residues.
        """
        protein_residues = [r for r in chain.get_residues() if is_protein_residue(r)]

        if not protein_residues:
            raise BackboneExtractionError(
                f"Chain '{chain.id}' contains no protein residues for backbone extraction.",
                {"chain_id": chain.id}
            )

        num_residues = len(protein_residues)
        coords = np.full((num_residues, 4, 3), fill_value=np.nan, dtype=np.float64)
        missing_atoms: Dict[int, List[str]] = {}
        residue_ids: List[ResidueIdentifier] = []

        for seq_idx, res in enumerate(protein_residues):
            hetero_flag, resseq, icode = res.get_id()
            res_id = ResidueIdentifier(
                chain_id=chain.id,
                resseq=resseq,
                icode=icode,
                resname=res.get_resname().strip().upper(),
                hetero_flag=hetero_flag
            )
            residue_ids.append(res_id)

            res_missing: List[str] = []
            for atom_idx, atom_name in enumerate(BACKBONE_ATOMS):
                atom_coord = BackboneExtractor._get_best_atom_coord(res, atom_name)
                if atom_coord is not None:
                    coords[seq_idx, atom_idx, :] = atom_coord
                else:
                    res_missing.append(atom_name)

            if res_missing:
                missing_atoms[seq_idx] = res_missing

        return ExtractedBackboneData(
            coordinates=coords,
            atom_names=BACKBONE_ATOMS,
            residue_identifiers=residue_ids,
            missing_atoms=missing_atoms
        )
