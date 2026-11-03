"""Component 3: Sequence Extractor for converting PDB chain residues to amino acid sequences."""

from typing import List, Dict, Tuple, Optional
from Bio.PDB import Chain, Residue

from input_processing.pdb_parser import (
    is_protein_residue,
    STANDARD_AMINO_ACIDS_3,
    MODIFIED_AMINO_ACIDS_3,
)
from input_processing.models import ResidueIdentifier
from input_processing.exceptions import SequenceExtractionError


# Mapping from 3-letter canonical amino acid codes to 1-letter codes
THREE_TO_ONE: Dict[str, str] = {
    "ALA": "A", "CYS": "C", "ASP": "D", "GLU": "E", "PHE": "F",
    "GLY": "G", "HIS": "H", "ILE": "I", "LYS": "K", "LEU": "L",
    "MET": "M", "ASN": "N", "PRO": "P", "GLN": "Q", "ARG": "R",
    "SER": "S", "THR": "T", "VAL": "V", "TRP": "W", "TYR": "Y"
}


class ExtractedSequenceData:
    """Encapsulates sequence extraction results with metadata."""
    def __init__(
        self,
        sequence: str,
        residue_identifiers: List[ResidueIdentifier],
        unsupported_residues: List[Tuple[int, ResidueIdentifier]],
    ):
        self.sequence = sequence
        self.residue_identifiers = residue_identifiers
        self.unsupported_residues = unsupported_residues  # [(seq_idx, identifier)]

    @property
    def length(self) -> int:
        return len(self.sequence)


class SequenceExtractor:
    """Extracts amino acid sequences from PDB Chain objects with explicit residue mappings."""

    @staticmethod
    def extract_sequence(chain: Chain.Chain) -> ExtractedSequenceData:
        """
        Extracts sequence from protein residues in a chain.
        
        Args:
            chain: Biopython Chain.
            
        Returns:
            ExtractedSequenceData containing the 1-letter sequence string,
            ordered list of ResidueIdentifiers, and list of unsupported residues.
            
        Raises:
            SequenceExtractionError: If chain has no extractable residues.
        """
        sequence_chars: List[str] = []
        residue_ids: List[ResidueIdentifier] = []
        unsupported: List[Tuple[int, ResidueIdentifier]] = []

        # Iterate through residues, filtering non-protein records (waters, ligands)
        for res in chain.get_residues():
            if not is_protein_residue(res):
                continue

            resname = res.get_resname().strip().upper()
            hetero_flag, resseq, icode = res.get_id()
            res_id = ResidueIdentifier(
                chain_id=chain.id,
                resseq=resseq,
                icode=icode,
                resname=resname,
                hetero_flag=hetero_flag
            )

            # 1. Standard canonical amino acid
            if resname in THREE_TO_ONE:
                one_letter = THREE_TO_ONE[resname]
            # 2. Supported modified amino acid
            elif resname in MODIFIED_AMINO_ACIDS_3:
                std_3 = MODIFIED_AMINO_ACIDS_3[resname]
                one_letter = THREE_TO_ONE[std_3]
            # 3. Unknown or unsupported residue
            else:
                one_letter = "X"
                unsupported.append((len(sequence_chars), res_id))

            sequence_chars.append(one_letter)
            residue_ids.append(res_id)

        if not sequence_chars:
            raise SequenceExtractionError(
                f"No extractable amino acid sequence in chain '{chain.id}'.",
                {"chain_id": chain.id}
            )

        full_sequence = "".join(sequence_chars)
        return ExtractedSequenceData(
            sequence=full_sequence,
            residue_identifiers=residue_ids,
            unsupported_residues=unsupported
        )
