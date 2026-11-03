"""Component 2: Chain Selector for identifying and selecting protein chains."""

from typing import List, Optional
from Bio.PDB import Model, Chain

from input_processing.pdb_parser import is_protein_residue
from input_processing.exceptions import ChainSelectionError


class ChainSelector:
    """Provides chain inspection and selection logic for a protein model."""

    @staticmethod
    def get_available_chains(model: Model.Model) -> List[str]:
        """
        Returns a sorted list of chain IDs from the model that contain protein residues.
        """
        chains = []
        for chain in model.get_chains():
            has_protein = any(is_protein_residue(res) for res in chain.get_residues())
            if has_protein:
                chains.append(chain.id)
        return sorted(chains)

    @staticmethod
    def select_chain(model: Model.Model, requested_chain_id: Optional[str] = None) -> Chain.Chain:
        """
        Selects and returns a specific chain from the model.
        
        Args:
            model: Biopython Model.
            requested_chain_id: Desired chain ID. If None and exactly one protein chain exists,
                                it will be automatically selected.
                                
        Returns:
            Biopython Chain object.
            
        Raises:
            ChainSelectionError: If no protein chains exist, if multiple exist but none was specified,
                                 or if the requested chain does not exist / has no protein residues.
        """
        available_chains = ChainSelector.get_available_chains(model)

        if not available_chains:
            raise ChainSelectionError(
                "No protein-containing chains found in the structure.",
                {"available_chains": []}
            )

        if requested_chain_id is None:
            if len(available_chains) == 1:
                requested_chain_id = available_chains[0]
            else:
                raise ChainSelectionError(
                    f"Structure contains multiple protein chains ({', '.join(available_chains)}). "
                    "Please specify a chain ID.",
                    {"available_chains": available_chains}
                )

        # Normalize casing / whitespace if single char
        clean_id = requested_chain_id.strip()

        if clean_id not in model:
            raise ChainSelectionError(
                f"Requested chain '{clean_id}' does not exist in model. Available chains: {available_chains}",
                {"requested_chain": clean_id, "available_chains": available_chains}
            )

        chain = model[clean_id]
        protein_residues = [r for r in chain.get_residues() if is_protein_residue(r)]

        if not protein_residues:
            raise ChainSelectionError(
                f"Chain '{clean_id}' contains no valid protein residues.",
                {"requested_chain": clean_id, "available_chains": available_chains}
            )

        return chain
