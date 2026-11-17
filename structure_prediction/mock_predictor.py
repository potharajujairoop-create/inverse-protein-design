"""Mock structure predictor for automated unit and integration testing."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple
import uuid

from structure_prediction.base_adapter import BaseStructurePredictionAdapter
from structure_prediction.exceptions import (
    MockContaminationError,
    PredictionFailedError,
    UnsupportedSequenceError,
)
from structure_prediction.models import (
    ConfidenceMetadata,
    StructurePredictionRequest,
    StructurePredictionResult,
    StructurePredictorCapabilities,
)

# Standard 1-letter to 3-letter amino acid mapping
AA1_TO_AA3: Dict[str, str] = {
    "A": "ALA", "R": "ARG", "N": "ASN", "D": "ASP", "C": "CYS",
    "Q": "GLN", "E": "GLU", "G": "GLY", "H": "HIS", "I": "ILE",
    "L": "LEU", "K": "LYS", "M": "MET", "F": "PHE", "P": "PRO",
    "S": "SER", "T": "THR", "W": "TRP", "Y": "TYR", "V": "VAL",
}


def assert_not_mock(result: StructurePredictionResult) -> None:
    """
    Scientific safeguard ensuring mock structures never enter candidate ranking
    or production evaluation.
    
    Raises:
        MockContaminationError: If result.is_mock is True.
    """
    if result.is_mock:
        raise MockContaminationError(
            f"Mock prediction result '{result.prediction_id}' (candidate: '{result.candidate_id}') "
            "is tagged as a synthetic test fixture and is strictly excluded from scientific ranking, "
            "candidate evaluation, and production workflows."
        )


class MockStructurePredictor(BaseStructurePredictionAdapter):
    """
    Deterministic mock predictor strictly intended for automated unit and integration tests.
    
    GUARANTEES:
    1. Sets is_mock=True on all outputs and capabilities.
    2. Embedded REMARK 999 headers explicitly label structure files as synthetic.
    3. Output coordinates are strictly deterministic for a given sequence and seed.
    4. Never permits mock outputs into scientific ranking (enforced via assert_not_mock).
    """

    def __init__(
        self,
        predictor_version: str = "mock-1.0.0",
        is_operational: bool = True,
        default_output_dir: Optional[Path] = None,
        deterministic_seed: int = 42,
    ):
        self._version = predictor_version
        self._operational = is_operational
        self._output_dir = default_output_dir
        self._seed = deterministic_seed

    def get_predictor_name(self) -> str:
        return "mock_predictor"

    def get_predictor_version(self) -> str:
        return self._version

    def get_capabilities(self) -> StructurePredictorCapabilities:
        return StructurePredictorCapabilities(
            predictor_name=self.get_predictor_name(),
            predictor_version=self._version,
            supports_plddt=True,
            supports_pae=False,
            is_local=True,
            requires_gpu=False,
            max_sequence_length=2000,
            accepted_input_formats=["raw_sequence"],
            accepted_output_formats=["pdb"],
            hardware_requirements={"cpu_cores": 1, "ram_gb": 0.1},
            is_mock=True,
        )

    def is_available(self) -> bool:
        return self._operational

    def set_availability(self, available: bool) -> None:
        """Allows test fixtures to toggle availability."""
        self._operational = available

    def validate_environment(self) -> Tuple[bool, List[str]]:
        if not self._operational:
            return False, ["Mock predictor intentionally configured as unavailable for testing."]
        return True, ["Mock environment operational (CPU test harness)."]

    def _generate_synthetic_pdb_lines(self, sequence: str, seed: int) -> Tuple[List[str], List[float]]:
        """
        Generates standard 80-column fixed-format PDB ATOM lines for an idealized
        alpha-helical backbone with deterministic pseudo-pLDDT values in the B-factor column.
        """
        lines: List[str] = [
            "REMARK 999 ================================================================\n",
            "REMARK 999 SYNTHETIC TEST FIXTURE - MOCK STRUCTURE\n",
            "REMARK 999 THIS IS NOT A REAL PREDICTION. NEVER USE IN SCIENTIFIC RANKING.\n",
            "REMARK 999 ================================================================\n",
        ]

        plddt_values: List[float] = []
        atom_idx = 1
        r_helix = 2.3  # Radius in Angstroms
        pitch = 1.5    # Axial rise per residue in Angstroms
        d_theta = 1.74533  # ~100 degrees in radians

        for res_idx, aa in enumerate(sequence, start=1):
            res_name = AA1_TO_AA3.get(aa, "UNK")
            theta = res_idx * d_theta
            z = res_idx * pitch

            # Deterministic mock pLDDT between 75.0 and 95.0
            hash_input = f"{seed}_{res_idx}_{aa}".encode("utf-8")
            int_hash = int(hashlib.sha256(hash_input).hexdigest()[:8], 16)
            res_plddt = 75.0 + (int_hash % 2000) / 100.0
            plddt_values.append(round(res_plddt, 2))

            # N atom
            x_n = (r_helix - 0.5) * math.cos(theta - 0.2)
            y_n = (r_helix - 0.5) * math.sin(theta - 0.2)
            z_n = z - 0.5
            lines.append(
                f"ATOM  {atom_idx:5d}  N   {res_name:3s} A{res_idx:4d}    "
                f"{x_n:8.3f}{y_n:8.3f}{z_n:8.3f}  1.00{res_plddt:6.2f}           N\n"
            )
            atom_idx += 1

            # CA atom
            x_ca = r_helix * math.cos(theta)
            y_ca = r_helix * math.sin(theta)
            z_ca = z
            lines.append(
                f"ATOM  {atom_idx:5d}  CA  {res_name:3s} A{res_idx:4d}    "
                f"{x_ca:8.3f}{y_ca:8.3f}{z_ca:8.3f}  1.00{res_plddt:6.2f}           C\n"
            )
            atom_idx += 1

            # C atom
            x_c = (r_helix + 0.5) * math.cos(theta + 0.2)
            y_c = (r_helix + 0.5) * math.sin(theta + 0.2)
            z_c = z + 0.5
            lines.append(
                f"ATOM  {atom_idx:5d}  C   {res_name:3s} A{res_idx:4d}    "
                f"{x_c:8.3f}{y_c:8.3f}{z_c:8.3f}  1.00{res_plddt:6.2f}           C\n"
            )
            atom_idx += 1

            # O atom
            x_o = (r_helix + 1.2) * math.cos(theta + 0.3)
            y_o = (r_helix + 1.2) * math.sin(theta + 0.3)
            z_o = z + 0.6
            lines.append(
                f"ATOM  {atom_idx:5d}  O   {res_name:3s} A{res_idx:4d}    "
                f"{x_o:8.3f}{y_o:8.3f}{z_o:8.3f}  1.00{res_plddt:6.2f}           O\n"
            )
            atom_idx += 1

        lines.append("TER\nEND\n")
        return lines, plddt_values

    def predict(self, request: StructurePredictionRequest) -> StructurePredictionResult:
        """
        Generates deterministic synthetic structure for the requested candidate.
        """
        self.validate_request(request)

        prediction_id = f"mock-pred-{uuid.uuid4().hex[:12]}"
        now = datetime.now(timezone.utc)

        # Determine target directory
        out_dir_param = request.prediction_parameters.get("output_dir")
        if out_dir_param:
            out_dir = Path(out_dir_param)
        elif self._output_dir:
            out_dir = self._output_dir
        else:
            out_dir = Path("./tmp/mock_structures")

        out_dir.mkdir(parents=True, exist_ok=True)
        pdb_file = out_dir / f"{request.candidate_id}_{prediction_id}.pdb"

        seed = request.prediction_parameters.get("seed", self._seed)

        try:
            lines, plddt_values = self._generate_synthetic_pdb_lines(request.input_sequence, seed=seed)
            pdb_file.write_text("".join(lines), encoding="utf-8")
        except Exception as err:
            return StructurePredictionResult(
                prediction_id=prediction_id,
                candidate_id=request.candidate_id,
                input_sequence=request.input_sequence,
                sequence_sha256=request.sequence_sha256,
                predictor_name=self.get_predictor_name(),
                predictor_version=self.get_predictor_version(),
                checkpoint_version=None,
                prediction_timestamp=now,
                prediction_status="failed",
                output_structure_path=None,
                output_structure_format=None,
                confidence_metadata=ConfidenceMetadata(
                    confidence_available=False,
                    confidence_warnings=["Mock generation failed before completion."],
                ),
                warnings=["Mock prediction failed during synthetic file generation."],
                errors=[str(err)],
                is_mock=True,
            )

        mean_plddt = sum(plddt_values) / len(plddt_values) if plddt_values else None

        confidence = ConfidenceMetadata(
            plddt_values=plddt_values,
            plddt_source="b_factor",
            mean_plddt=round(mean_plddt, 2) if mean_plddt is not None else None,
            pae_matrix_path=None,
            pae_source=None,
            confidence_method="synthetic_mock_formula",
            confidence_available=True,
            confidence_provenance="unverified",
            confidence_warnings=[
                "Synthetic mock confidence values generated for testing only. Not scientifically valid."
            ],
        )

        return StructurePredictionResult(
            prediction_id=prediction_id,
            candidate_id=request.candidate_id,
            input_sequence=request.input_sequence,
            sequence_sha256=request.sequence_sha256,
            predictor_name=self.get_predictor_name(),
            predictor_version=self.get_predictor_version(),
            checkpoint_version=None,
            prediction_timestamp=now,
            prediction_status="completed",
            output_structure_path=pdb_file,
            output_structure_format="pdb",
            confidence_metadata=confidence,
            warnings=["SYNTHETIC TEST FIXTURE: Output generated by MockStructurePredictor."],
            errors=[],
            is_mock=True,
        )
