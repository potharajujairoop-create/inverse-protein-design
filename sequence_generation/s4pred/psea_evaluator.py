"""Target PDB backbone secondary structure assignment using Biotite P-SEA and comparative evaluation."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple, Union

import biotite.structure as struc
import biotite.structure.io.pdb as pdb

from sequence_generation.s4pred.models import TargetSecondaryStructureComparison

PSEA_TO_STANDARD = {
    0: "C",  # PSeaElement.COIL
    1: "H",  # PSeaElement.HELIX
    2: "E",  # PSeaElement.STRAND
}


def assign_target_psea(
    pdb_input: Union[str, Path, struc.AtomArray],
    chain_id: str = "A"
) -> Tuple[str, List[bool], List[int]]:
    """
    Assigns ground-truth secondary structure states from target 3D backbone coordinates using Biotite P-SEA.
    
    Args:
        pdb_input: Filepath to PDB file or existing Biotite AtomArray.
        chain_id: Target chain identifier (default: 'A').
        
    Returns:
        Tuple of:
        - assigned_sse: String of secondary structure states ('C', 'H', 'E' or 'X' for unresolved)
        - is_resolved: List of booleans indicating whether backbone coordinates were resolved
        - res_ids: List of residue IDs
    """
    if isinstance(pdb_input, (str, Path)):
        p_path = Path(pdb_input)
        if not p_path.exists():
            raise FileNotFoundError(f"Target PDB file not found: {p_path}")
        pdb_file = pdb.PDBFile.read(str(p_path))
        atom_array = pdb_file.get_structure(model=1)
    elif isinstance(pdb_input, struc.AtomArray):
        atom_array = pdb_input
    else:
        raise TypeError(f"Unsupported PDB input type: {type(pdb_input)}")

    # Filter for target chain
    chain_atoms = atom_array[atom_array.chain_id == chain_id]
    if len(chain_atoms) == 0:
        raise ValueError(f"No atoms found for chain '{chain_id}' in target structure.")

    # Annotate secondary structure using P-SEA
    psea_elements = struc.annotate_sse(chain_atoms)

    # Get unique residue numbers
    residue_starts = struc.get_residue_starts(chain_atoms)
    res_ids = chain_atoms.res_id[residue_starts].tolist()

    assigned_chars = []
    is_resolved = []

    for elem in psea_elements:
        elem_int = int(elem)
        if elem_int in PSEA_TO_STANDARD:
            assigned_chars.append(PSEA_TO_STANDARD[elem_int])
            is_resolved.append(True)
        else:
            # -1 is PSeaElement.NONE (missing CA or non-peptide)
            assigned_chars.append("C")
            is_resolved.append(False)

    return "".join(assigned_chars), is_resolved, res_ids


def compare_prediction_to_target(
    predicted_sse: str,
    target_assigned_sse: str,
    is_resolved: Optional[List[bool]] = None,
    structure_id: Optional[str] = None,
    chain_id: Optional[str] = None,
) -> TargetSecondaryStructureComparison:
    """
    Computes Q3 agreement, 3x3 confusion matrix, and per-class precision/recall/F1 metrics
    comparing S4PRED sequence predictions against target PDB structural assignment.
    
    Args:
        predicted_sse: S4PRED predicted 3-state string (e.g. 'CCCHHHHHHHHCCCC').
        target_assigned_sse: P-SEA assigned 3-state string for reference backbone.
        is_resolved: Optional boolean list indicating resolved target residues.
        structure_id: Optional target structure ID.
        chain_id: Optional target chain ID.
        
    Returns:
        TargetSecondaryStructureComparison instance.
    """
    L_pred = len(predicted_sse)
    L_target = len(target_assigned_sse)
    eval_len = min(L_pred, L_target)

    if is_resolved is None:
        resolved_mask = [True] * eval_len
    else:
        resolved_mask = is_resolved[:eval_len]

    # Initialize 3x3 confusion matrix: rows = target, cols = predicted
    states = ["C", "H", "E"]
    confusion_matrix: Dict[str, Dict[str, int]] = {
        t_state: {p_state: 0 for p_state in states}
        for t_state in states
    }

    correct_matches = 0
    comparable_count = 0
    unresolved_count = (L_target - sum(1 for r in resolved_mask if r))

    for i in range(eval_len):
        if not resolved_mask[i]:
            continue

        t_state = target_assigned_sse[i]
        p_state = predicted_sse[i]

        if t_state not in states or p_state not in states:
            continue

        comparable_count += 1
        confusion_matrix[t_state][p_state] += 1

        if p_state == t_state:
            correct_matches += 1

    # Q3 target agreement calculation: Q3 = (matches / L_resolved) * 100
    q3_agreement = (
        round((correct_matches / comparable_count) * 100.0, 2)
        if comparable_count > 0 else None
    )

    # Per-class metrics
    class_precision: Dict[str, float] = {}
    class_recall: Dict[str, float] = {}
    class_f1: Dict[str, float] = {}

    for s in states:
        tp = confusion_matrix[s][s]
        # Column sum = predicted count for state s (TP + FP)
        col_sum = sum(confusion_matrix[t][s] for t in states)
        # Row sum = true target count for state s (TP + FN)
        row_sum = sum(confusion_matrix[s][p] for p in states)

        prec = (tp / col_sum) if col_sum > 0 else 0.0
        rec = (tp / row_sum) if row_sum > 0 else 0.0
        f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0

        class_precision[s] = round(prec, 4)
        class_recall[s] = round(rec, 4)
        class_f1[s] = round(f1, 4)

    return TargetSecondaryStructureComparison(
        structure_id=structure_id,
        chain_id=chain_id,
        assignment_method="Biotite P-SEA (Labesse et al. 1997)",
        target_assigned_sse=target_assigned_sse,
        q3_target_agreement=q3_agreement,
        comparable_residues=comparable_count,
        unresolved_residues=unresolved_count,
        confusion_matrix=confusion_matrix,
        class_precision=class_precision,
        class_recall=class_recall,
        class_f1=class_f1,
    )
