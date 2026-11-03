"""Component 6: Residue Mapper for bidirectional tracking between PDB and sequence coordinates."""

from typing import List, Dict, Tuple, Optional
from input_processing.models import ResidueMapping, ResidueIdentifier
from input_processing.sequence_extractor import ExtractedSequenceData
from input_processing.backbone_extractor import ExtractedBackboneData


class ResidueMapper:
    """Constructs and maintains index mappings between PDB records and sequence positions."""

    def __init__(self, mappings: List[ResidueMapping]):
        self._mappings = mappings
        self._by_seq_idx: Dict[int, ResidueMapping] = {m.sequence_index: m for m in mappings}
        self._by_pdb_key: Dict[Tuple[int, str], ResidueMapping] = {
            (m.pdb_resseq, m.pdb_icode): m for m in mappings
        }

    @property
    def mappings(self) -> List[ResidueMapping]:
        """Returns the full ordered list of residue mappings."""
        return self._mappings

    def __len__(self) -> int:
        return len(self._mappings)

    def get_by_sequence_index(self, index: int) -> Optional[ResidueMapping]:
        """Looks up residue mapping by 0-indexed sequence position."""
        return self._by_seq_idx.get(index)

    def get_by_pdb_resseq(self, resseq: int, icode: str = " ") -> Optional[ResidueMapping]:
        """Looks up residue mapping by original PDB residue sequence number and insertion code."""
        return self._by_pdb_key.get((resseq, icode))

    @classmethod
    def create_mapping(
        cls,
        sequence_data: ExtractedSequenceData,
        backbone_data: ExtractedBackboneData
    ) -> "ResidueMapper":
        """
        Builds complete ResidueMapping collection by aligning sequence data and backbone data.
        
        Args:
            sequence_data: Extracted sequence and residue identifiers.
            backbone_data: Extracted backbone coordinates and missing atom dict.
            
        Returns:
            ResidueMapper instance.
        """
        mappings: List[ResidueMapping] = []
        L = sequence_data.length

        for idx in range(L):
            res_id = sequence_data.residue_identifiers[idx]
            aa1 = sequence_data.sequence[idx]
            missing_atoms = backbone_data.missing_atoms.get(idx, [])
            has_complete_bb = (len(missing_atoms) == 0)

            mapping = ResidueMapping(
                sequence_index=idx,
                pdb_resseq=res_id.resseq,
                pdb_icode=res_id.icode,
                amino_acid_1=aa1,
                amino_acid_3=res_id.resname,
                is_standard=(aa1 != "X"),
                has_complete_backbone=has_complete_bb,
                missing_atoms=missing_atoms
            )
            mappings.append(mapping)

        return cls(mappings)
