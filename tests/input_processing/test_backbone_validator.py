"""Unit tests for Component 5: Backbone Validator."""

import numpy as np
import pytest

from input_processing.models import ResidueIdentifier
from input_processing.sequence_extractor import ExtractedSequenceData
from input_processing.backbone_extractor import ExtractedBackboneData
from input_processing.backbone_validator import BackboneValidator


def _build_synthetic_data(
    seq: str,
    coords: np.ndarray,
    resseqs: list,
    missing_atoms: dict = None,
    unsupported: list = None
):
    res_ids = [
        ResidueIdentifier(chain_id="A", resseq=resseqs[i], icode=" ", resname="ALA", hetero_flag=" ")
        for i in range(len(seq))
    ]
    seq_data = ExtractedSequenceData(
        sequence=seq,
        residue_identifiers=res_ids,
        unsupported_residues=unsupported or []
    )
    backbone_data = ExtractedBackboneData(
        coordinates=coords,
        atom_names=["N", "CA", "C", "O"],
        residue_identifiers=res_ids,
        missing_atoms=missing_atoms or {}
    )
    return seq_data, backbone_data


def test_valid_continuous_backbone():
    # 2 residues with continuous peptide bond: C-N is 1.33 A
    coords = np.zeros((2, 4, 3))
    # Res 0: N, CA, C, O
    coords[0, 0] = [0.0, 0.0, 0.0]
    coords[0, 1] = [1.4, 0.0, 0.0]
    coords[0, 2] = [2.4, 0.0, 0.0]
    coords[0, 3] = [2.4, 1.2, 0.0]
    # Res 1: N at 3.7 (dist to C is 1.3 A)
    coords[1, 0] = [3.73, 0.0, 0.0]
    coords[1, 1] = [5.1, 0.0, 0.0]
    coords[1, 2] = [6.1, 0.0, 0.0]
    coords[1, 3] = [6.1, 1.2, 0.0]

    seq_data, backbone_data = _build_synthetic_data("AA", coords, [1, 2])
    report = BackboneValidator.validate(seq_data, backbone_data)

    assert report.is_valid_overall
    assert len(report.critical_errors) == 0
    assert len(report.chain_breaks) == 0
    assert report.proteinsolver_status.compatible
    assert report.proteinmpnn_status.compatible
    assert report.esmif1_status.compatible


def test_missing_ca_blocks_models():
    coords = np.zeros((2, 4, 3))
    # Res 0 is missing CA (set to NaN)
    coords[0, 0] = [0.0, 0.0, 0.0]
    coords[0, 1] = [np.nan, np.nan, np.nan]
    coords[0, 2] = [2.4, 0.0, 0.0]
    coords[0, 3] = [2.4, 1.2, 0.0]

    coords[1, 0] = [3.7, 0.0, 0.0]
    coords[1, 1] = [5.1, 0.0, 0.0]
    coords[1, 2] = [6.1, 0.0, 0.0]
    coords[1, 3] = [6.1, 1.2, 0.0]

    seq_data, backbone_data = _build_synthetic_data("AA", coords, [1, 2], missing_atoms={0: ["CA"]})
    report = BackboneValidator.validate(seq_data, backbone_data)

    assert not report.is_valid_overall
    assert any(m.code == "MISSING_CA_ATOM" for m in report.critical_errors)
    assert not report.proteinsolver_status.compatible
    assert not report.proteinmpnn_status.compatible
    assert not report.esmif1_status.compatible


def test_missing_o_allows_models_as_warning():
    coords = np.zeros((2, 4, 3))
    # Res 0: full backbone
    coords[0, 0] = [0.0, 0.0, 0.0]
    coords[0, 1] = [1.4, 0.0, 0.0]
    coords[0, 2] = [2.4, 0.0, 0.0]
    coords[0, 3] = [2.4, 1.2, 0.0]
    # Res 1: N, CA, C present, O is missing
    coords[1, 0] = [3.7, 0.0, 0.0]
    coords[1, 1] = [5.1, 0.0, 0.0]
    coords[1, 2] = [6.1, 0.0, 0.0]
    coords[1, 3] = [np.nan, np.nan, np.nan]

    seq_data, backbone_data = _build_synthetic_data("AA", coords, [1, 2], missing_atoms={1: ["O"]})
    report = BackboneValidator.validate(seq_data, backbone_data)

    # Missing O is a warning, not a critical error
    assert report.is_valid_overall
    assert any(m.code == "MISSING_O_ATOM" for m in report.warnings)
    # ProteinSolver only needs CA; ESM-IF1 only needs N, CA, C
    assert report.proteinsolver_status.compatible
    assert report.esmif1_status.compatible


def test_chain_break_detected():
    coords = np.zeros((2, 4, 3))
    # Res 0: C is at x=2.0
    coords[0, 0] = [0.0, 0.0, 0.0]
    coords[0, 1] = [1.0, 0.0, 0.0]
    coords[0, 2] = [2.0, 0.0, 0.0]
    coords[0, 3] = [2.0, 1.0, 0.0]
    # Res 1: N is far away at x=15.0 (distance is 13.0 A >> 2.5 A threshold)
    coords[1, 0] = [15.0, 0.0, 0.0]
    coords[1, 1] = [16.0, 0.0, 0.0]
    coords[1, 2] = [17.0, 0.0, 0.0]
    coords[1, 3] = [17.0, 1.0, 0.0]

    seq_data, backbone_data = _build_synthetic_data("AA", coords, [1, 2])
    report = BackboneValidator.validate(seq_data, backbone_data)

    assert len(report.chain_breaks) == 1
    assert report.chain_breaks[0] == 0
    assert any(m.code == "CHAIN_DISCONTINUITY_PEPTIDE" for m in report.warnings)


def test_numbering_gap_detected():
    coords = np.zeros((2, 4, 3))
    coords[0, 0] = [0.0, 0.0, 0.0]
    coords[0, 1] = [1.4, 0.0, 0.0]
    coords[0, 2] = [2.4, 0.0, 0.0]
    coords[0, 3] = [2.4, 1.2, 0.0]
    coords[1, 0] = [3.7, 0.0, 0.0]
    coords[1, 1] = [5.1, 0.0, 0.0]
    coords[1, 2] = [6.1, 0.0, 0.0]
    coords[1, 3] = [6.1, 1.2, 0.0]

    # Resseq jumps from 10 to 15 (gap of 4 residues)
    seq_data, backbone_data = _build_synthetic_data("AA", coords, [10, 15])
    report = BackboneValidator.validate(seq_data, backbone_data)

    assert len(report.missing_residue_gaps) == 1
    assert report.missing_residue_gaps[0] == (10, 4)
    assert any(m.code == "RESIDUE_NUMBERING_GAP" for m in report.warnings)
