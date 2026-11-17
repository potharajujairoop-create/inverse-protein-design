"""3D Protein structure parser and validation engine supporting PDB and mmCIF formats."""
from __future__ import annotations

import hashlib
import io
import math
import os
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple, Union

import numpy as np
import biotite.structure as struc
import biotite.structure.io.pdb as pdb
import biotite.structure.io.pdbx as pdbx

from structure_evaluation.exceptions import (
    ChainNotFoundError,
    IncompatibleFormatError,
    StructureParsingError,
    StructureValidationError,
)
from structure_evaluation.models import (
    NonStandardResidueRecord,
    SequenceMismatchRecord,
    StructureFileMetadata,
    StructureRecord,
    StructureResidue,
    StructureValidationResult,
)

# Standard canonical amino acid 3-to-1 letter lookup
STANDARD_AA_MAP: Dict[str, str] = {
    "ALA": "A",
    "ARG": "R",
    "ASN": "N",
    "ASP": "D",
    "CYS": "C",
    "GLN": "Q",
    "GLU": "E",
    "GLY": "G",
    "HIS": "H",
    "ILE": "I",
    "LEU": "L",
    "LYS": "K",
    "MET": "M",
    "PHE": "F",
    "PRO": "P",
    "SER": "S",
    "THR": "T",
    "TRP": "W",
    "TYR": "Y",
    "VAL": "V",
}

# Supported non-standard residue mappings (e.g. Selenomethionine to Methionine)
NON_STANDARD_AA_MAP: Dict[str, Tuple[str, str]] = {
    "MSE": ("M", "MET"),  # Selenomethionine -> Methionine
    "SEC": ("U", "SEC"),  # Selenocysteine
    "PYL": ("O", "PYL"),  # Pyrrolysine
    "SEP": ("S", "SER"),  # Phosphoserine
    "TPO": ("T", "THR"),  # Phosphothreonine
    "PTR": ("Y", "TYR"),  # Phosphotyrosine
    "CSO": ("C", "CYS"),  # S-hydroxycysteine
    "CME": ("C", "CYS"),  # S,S-(2-hydroxyethyl)thiocysteine
    "HYP": ("P", "PRO"),  # Hydroxyproline
    "PCA": ("E", "GLU"),  # Pyroglutamic acid / Pyrrolidone carboxylic acid
    "KCX": ("K", "LYS"),  # Lysine NZ-carboxylic acid
}

# Solvent and common non-protein hetero-identifiers
COMMON_NON_PROTEIN: Set[str] = {
    "HOH", "WAT", "H2O", "DOD",
    "NA", "CL", "K", "MG", "CA", "ZN", "MN", "FE", "CU", "NI", "CO",
    "SO4", "PO4", "ACT", "GOL", "EDO", "DMS", "PEG",
    "DA", "DC", "DG", "DT", "DI", "A", "C", "G", "U", "I",
}


# Exact synthetic test double marker written by IPDP-2 mock predictors
PDB_MOCK_MARKER = "REMARK 999 SYNTHETIC TEST FIXTURE"


class StructureParser:
    """
    Parses PDB and mmCIF structure files into validated StructureRecord representations.
    
    Adheres strictly to scientific integrity standards:
    - Never mutates, truncates, pads, or silently renumbers original sequences.
    - Preserves chain IDs, original PDB residue numbering, and insertion codes.
    - Accurately detects present vs missing C-alpha atoms and non-finite coordinates.
    - Evaluates sequence concordance independently without rejecting partial structures.
    - Distinguishes verified confidence provenance from raw B-factors.
    """

    def __init__(self, parser_name: str = "BiotiteStructureParser", parser_version: str = "2.0.0"):
        self.parser_name = parser_name
        self.parser_version = parser_version

    @staticmethod
    def detect_format(file_path_or_content: Union[str, Path]) -> str:
        """
        Detects whether the input is in PDB or mmCIF format based on file extension and headers.
        """
        if isinstance(file_path_or_content, Path) or (isinstance(file_path_or_content, str) and "\n" not in file_path_or_content):
            p = Path(str(file_path_or_content))
            ext = p.suffix.lower()
            if ext in [".pdb", ".ent"]:
                return "pdb"
            elif ext in [".cif", ".mmcif"]:
                return "mmcif"

        # Content inspection
        sample = str(file_path_or_content)[:1000]
        if sample.startswith("data_") or "_entry.id" in sample or "loop_" in sample:
            return "mmcif"
        if "HEADER" in sample or "ATOM  " in sample or "HETATM" in sample:
            return "pdb"

        return "unknown"

    @staticmethod
    def compute_sha256(file_path_or_bytes: Union[str, Path, bytes]) -> Tuple[str, int]:
        """Calculates SHA-256 hash and byte length."""
        hasher = hashlib.sha256()
        if isinstance(file_path_or_bytes, bytes):
            hasher.update(file_path_or_bytes)
            return hasher.hexdigest(), len(file_path_or_bytes)

        p = Path(file_path_or_bytes)
        if not p.is_file():
            raise FileNotFoundError(f"Structure file not found: {p}")

        total_bytes = 0
        with open(p, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
                total_bytes += len(chunk)
        return hasher.hexdigest(), total_bytes

    def parse(
        self,
        file_input: Union[str, Path, bytes],
        structure_id: Optional[str] = None,
        chain_id: Optional[str] = None,
        candidate_sequence: Optional[str] = None,
        confidence_provenance: str = "unverified",
        is_mock: bool = False,
    ) -> StructureRecord:
        """
        Parses a 3D structure from a file path or raw bytes into a StructureRecord.

        Args:
            file_input: Path to structure file or raw bytes content.
            structure_id: Identifier for structure (defaults to file stem or 'struct').
            chain_id: Specific chain to extract (defaults to first protein chain or 'A').
            candidate_sequence: Optional candidate amino acid sequence for concordance verification.
            confidence_provenance: 'adapter_verified', 'user_declared', 'standard_experimental', or 'unverified'.
            is_mock: Quarantine flag indicating synthetic test double.

        Returns:
            StructureRecord with extracted sequence, residues, coordinates, and validation results.
        """
        source_filename = "in_memory_structure"
        source_format = "unknown"

        # Automatic mock-marker detection for synthetic PDB test doubles
        detected_mock = False
        try:
            if isinstance(file_input, (str, Path)) and os.path.exists(str(file_input)):
                with open(str(file_input), "r", encoding="utf-8", errors="ignore") as f:
                    sample = f.read(4000)
                    if PDB_MOCK_MARKER in sample:
                        detected_mock = True
            elif isinstance(file_input, bytes):
                sample_b = file_input[:4000].decode("latin1", errors="ignore")
                if PDB_MOCK_MARKER in sample_b:
                    detected_mock = True
            elif isinstance(file_input, str):
                if PDB_MOCK_MARKER in file_input[:4000]:
                    detected_mock = True
        except Exception:
            pass

        final_is_mock = bool(is_mock or detected_mock)

        if isinstance(file_input, (str, Path)) and os.path.exists(str(file_input)):
            p = Path(file_input)
            source_filename = p.name
            source_format = self.detect_format(p)
            sha256_hash, file_size = self.compute_sha256(p)
            struct_id = structure_id or p.stem
            atom_array = self._read_atom_array_from_file(p, source_format)
        elif isinstance(file_input, bytes):
            source_format = self.detect_format(file_input.decode("latin1", errors="ignore"))
            sha256_hash, file_size = self.compute_sha256(file_input)
            struct_id = structure_id or f"struct_{sha256_hash[:12]}"
            atom_array = self._read_atom_array_from_bytes(file_input, source_format)
        elif isinstance(file_input, str):
            # String could be a non-existent path or raw PDB/CIF string
            raw_bytes = file_input.encode("utf-8")
            source_format = self.detect_format(file_input)
            sha256_hash, file_size = self.compute_sha256(raw_bytes)
            struct_id = structure_id or f"struct_{sha256_hash[:12]}"
            atom_array = self._read_atom_array_from_bytes(raw_bytes, source_format)
        else:
            raise StructureParsingError(f"Unsupported file_input type: {type(file_input)}")

        if atom_array is None or len(atom_array) == 0:
            raise StructureParsingError("Parser returned an empty atom array (no atoms parsed).")

        # Discover all chains present in structure
        raw_chains = sorted(list(set(atom_array.chain_id.tolist())))
        if not raw_chains:
            raise StructureValidationError("Structure file contains no chain identifiers.")

        # Determine target chain
        if chain_id is not None:
            if chain_id not in raw_chains:
                raise ChainNotFoundError(
                    f"Chain '{chain_id}' not found in structure. Available chains: {raw_chains}"
                )
            selected_chain = chain_id
        else:
            # Default: prefer 'A' if present, otherwise first available chain
            selected_chain = "A" if "A" in raw_chains else raw_chains[0]

        # Filter atom array for selected chain
        chain_atoms = atom_array[atom_array.chain_id == selected_chain]
        if len(chain_atoms) == 0:
            raise ChainNotFoundError(f"Selected chain '{selected_chain}' has 0 atoms.")

        # Build residues, extracted sequence, and validation result
        metadata = StructureFileMetadata(
            structure_id=struct_id,
            source_filename=source_filename,
            source_format=source_format if source_format in ["pdb", "cif", "mmcif"] else "unknown",
            source_file_sha256=sha256_hash,
            file_size_bytes=file_size,
            parser_name=self.parser_name,
            parser_version=self.parser_version,
            provenance=confidence_provenance,
            is_mock=final_is_mock,
        )

        return self._build_structure_record(
            metadata=metadata,
            chain_atoms=chain_atoms,
            selected_chain=selected_chain,
            available_chains=raw_chains,
            candidate_sequence=candidate_sequence,
            confidence_provenance=confidence_provenance,
        )

    def _read_atom_array_from_file(self, path: Path, source_format: str) -> struc.AtomArray:
        """Reads Biotite AtomArray from a filesystem path."""
        try:
            if source_format == "pdb":
                pdb_file = pdb.PDBFile.read(str(path))
                return pdb_file.get_structure(model=1, extra_fields=["b_factor", "occupancy"])
            elif source_format in ["mmcif", "cif"]:
                cif_file = pdbx.CIFFile.read(str(path))
                return pdbx.get_structure(
                    cif_file,
                    model=1,
                    extra_fields=["b_factor", "occupancy"],
                    use_author_fields=True,
                )
            else:
                # Try PDB then CIF
                try:
                    pdb_file = pdb.PDBFile.read(str(path))
                    return pdb_file.get_structure(model=1, extra_fields=["b_factor", "occupancy"])
                except Exception:
                    cif_file = pdbx.CIFFile.read(str(path))
                    return pdbx.get_structure(
                        cif_file,
                        model=1,
                        extra_fields=["b_factor", "occupancy"],
                        use_author_fields=True,
                    )
        except Exception as e:
            raise StructureParsingError(f"Failed to parse structure file '{path}': {str(e)}") from e

    def _read_atom_array_from_bytes(self, raw_bytes: bytes, source_format: str) -> struc.AtomArray:
        """Reads Biotite AtomArray from bytes."""
        text_stream = io.StringIO(raw_bytes.decode("latin1", errors="ignore"))
        try:
            if source_format == "pdb":
                pdb_file = pdb.PDBFile.read(text_stream)
                return pdb_file.get_structure(model=1, extra_fields=["b_factor", "occupancy"])
            elif source_format in ["mmcif", "cif"]:
                cif_file = pdbx.CIFFile.read(text_stream)
                return pdbx.get_structure(
                    cif_file,
                    model=1,
                    extra_fields=["b_factor", "occupancy"],
                    use_author_fields=True,
                )
            else:
                try:
                    text_stream.seek(0)
                    pdb_file = pdb.PDBFile.read(text_stream)
                    return pdb_file.get_structure(model=1, extra_fields=["b_factor", "occupancy"])
                except Exception:
                    text_stream.seek(0)
                    cif_file = pdbx.CIFFile.read(text_stream)
                    return pdbx.get_structure(
                        cif_file,
                        model=1,
                        extra_fields=["b_factor", "occupancy"],
                        use_author_fields=True,
                    )
        except Exception as e:
            raise StructureParsingError(f"Failed to parse raw bytes structure: {str(e)}") from e

    def _build_structure_record(
        self,
        metadata: StructureFileMetadata,
        chain_atoms: struc.AtomArray,
        selected_chain: str,
        available_chains: List[str],
        candidate_sequence: Optional[str] = None,
        confidence_provenance: str = "unverified",
    ) -> StructureRecord:
        """Constructs individual StructureResidues and StructureValidationResult."""
        residue_starts = struc.get_residue_starts(chain_atoms)
        num_residues = len(residue_starts)

        residues: List[StructureResidue] = []
        extracted_aa_chars: List[str] = []
        ca_coords_list: List[Optional[List[float]]] = []
        plddt_values: List[Optional[float]] = []

        missing_ca_positions: List[int] = []
        non_standard_records: List[NonStandardResidueRecord] = []
        validation_warnings: List[str] = []
        validation_errors: List[str] = []
        total_duplicate_atoms = 0

        if metadata.is_mock:
            validation_warnings.append(
                "QUARANTINE WARNING: Structure is identified as a synthetic test double (mock). "
                "It is strictly excluded from scientific comparison and ranking."
            )

        seq_idx = 0

        for r_idx in range(num_residues):
            start_atom = residue_starts[r_idx]
            end_atom = residue_starts[r_idx + 1] if r_idx + 1 < num_residues else len(chain_atoms)
            res_atoms = chain_atoms[start_atom:end_atom]

            res_name = str(res_atoms.res_name[0]).strip().upper()
            res_id = int(res_atoms.res_id[0])
            ins_code = str(res_atoms.ins_code[0]).strip() if hasattr(res_atoms, "ins_code") else ""
            if not ins_code:
                ins_code = " "

            # Skip common solvent / ion / ligand residues
            if res_name in COMMON_NON_PROTEIN:
                continue

            # Determine 1-letter code and mapping
            is_non_std = False
            mapped_std = None
            if res_name in STANDARD_AA_MAP:
                one_letter = STANDARD_AA_MAP[res_name]
            elif res_name in NON_STANDARD_AA_MAP:
                one_letter, mapped_std = NON_STANDARD_AA_MAP[res_name]
                is_non_std = True
                non_standard_records.append(
                    NonStandardResidueRecord(
                        position=seq_idx,
                        resseq=res_id,
                        chain_id=selected_chain,
                        three_letter_code=res_name,
                        mapped_one_letter=one_letter,
                        mapped_standard_name=mapped_std,
                        is_mapped=True,
                    )
                )
                validation_warnings.append(
                    f"Non-standard residue '{res_name}' at resseq {res_id} mapped to '{mapped_std}' ({one_letter})."
                )
            else:
                # Unknown amino acid: assign 'X'
                one_letter = "X"
                is_non_std = True
                validation_warnings.append(
                    f"Unrecognized residue '{res_name}' at resseq {res_id} assigned 'X'."
                )

            # Detect C-alpha atom and coordinate completeness
            ca_atom_mask = (res_atoms.atom_name == "CA")
            has_ca = False
            ca_coord: Optional[List[float]] = None
            ca_b_factor: Optional[float] = None
            ca_occupancy: Optional[float] = None

            if np.any(ca_atom_mask):
                ca_indices = np.where(ca_atom_mask)[0]
                # Use first CA atom
                first_ca_idx = ca_indices[0]
                coord = res_atoms.coord[first_ca_idx]

                # Check for non-finite coordinates
                if np.all(np.isfinite(coord)):
                    has_ca = True
                    ca_coord = [float(coord[0]), float(coord[1]), float(coord[2])]
                else:
                    validation_warnings.append(
                        f"Non-finite C-alpha coordinates (NaN/Inf) at resseq {res_id}."
                    )

                if hasattr(res_atoms, "b_factor"):
                    ca_b_factor = float(res_atoms.b_factor[first_ca_idx])
                if hasattr(res_atoms, "occupancy"):
                    ca_occupancy = float(res_atoms.occupancy[first_ca_idx])

            if not has_ca:
                missing_ca_positions.append(seq_idx)
                validation_warnings.append(
                    f"Missing resolved C-alpha atom at resseq {res_id} (seq index {seq_idx})."
                )

            # Check duplicate atoms in residue
            atom_names = res_atoms.atom_name.tolist()
            if len(atom_names) != len(set(atom_names)):
                duplicates = len(atom_names) - len(set(atom_names))
                total_duplicate_atoms += duplicates
                validation_warnings.append(
                    f"Duplicate atom records ({duplicates}) detected in residue '{res_name}' resseq {res_id}."
                )

            # Confidence extraction: strictly format/provenance aware
            # Only interpret B-factors as pLDDT if explicitly verified or declared as predicted pLDDT
            if confidence_provenance in ["adapter_verified", "user_declared"]:
                if ca_b_factor is not None and 0.0 <= ca_b_factor <= 100.0:
                    plddt_values.append(ca_b_factor)
                else:
                    plddt_values.append(None)
            else:
                plddt_values.append(None)

            residue_record = StructureResidue(
                chain_id=selected_chain,
                original_resseq=res_id,
                insertion_code=ins_code,
                three_letter_code=res_name,
                one_letter_code=one_letter,
                original_residue_index=r_idx,
                sequence_index=seq_idx,
                has_ca=has_ca,
                ca_coordinates=ca_coord,
                is_non_standard=is_non_std,
                mapped_standard_name=mapped_std,
                b_factor=ca_b_factor,
                occupancy=ca_occupancy,
            )
            residues.append(residue_record)
            extracted_aa_chars.append(one_letter)
            ca_coords_list.append(ca_coord)
            seq_idx += 1

        extracted_sequence = "".join(extracted_aa_chars)
        total_protein_residues = len(residues)
        resolved_ca_count = total_protein_residues - len(missing_ca_positions)
        coverage = (
            float(resolved_ca_count) / float(total_protein_residues)
            if total_protein_residues > 0 else 0.0
        )

        # Sequence concordance check against candidate input sequence
        sequence_mismatches: List[SequenceMismatchRecord] = []
        concordance: Optional[float] = None

        if candidate_sequence is not None:
            cand_clean = candidate_sequence.strip().upper()
            max_eval_len = max(len(extracted_sequence), len(cand_clean))
            matches = 0

            for i in range(max_eval_len):
                exp_aa = cand_clean[i] if i < len(cand_clean) else "-"
                obs_aa = extracted_sequence[i] if i < len(extracted_sequence) else "-"
                resseq_val = residues[i].original_resseq if i < len(residues) else None

                if exp_aa == obs_aa and exp_aa != "-":
                    matches += 1
                else:
                    sequence_mismatches.append(
                        SequenceMismatchRecord(
                            position=i,
                            expected_aa=exp_aa,
                            structure_aa=obs_aa,
                            resseq=resseq_val,
                            chain_id=selected_chain,
                        )
                    )

            concordance = round(float(matches) / float(max_eval_len), 4) if max_eval_len > 0 else 0.0

            if len(extracted_sequence) != len(cand_clean):
                validation_warnings.append(
                    f"Extracted structure length ({len(extracted_sequence)}) does not match "
                    f"candidate sequence length ({len(cand_clean)})."
                )

        # Overall validity judgment
        is_valid = True
        if total_protein_residues == 0:
            is_valid = False
            validation_errors.append(f"Chain '{selected_chain}' contains zero protein amino-acid residues.")
        elif resolved_ca_count == 0:
            is_valid = False
            validation_errors.append("Zero residues possess resolved C-alpha coordinates.")

        validation_result = StructureValidationResult(
            structure_valid=is_valid,
            extracted_sequence=extracted_sequence,
            total_residue_count=total_protein_residues,
            resolved_ca_count=resolved_ca_count,
            coordinate_coverage=round(coverage, 4),
            missing_ca_positions=missing_ca_positions,
            non_standard_residues=non_standard_records,
            sequence_mismatches=sequence_mismatches,
            sequence_concordance=concordance,
            duplicate_atom_records=total_duplicate_atoms,
            validation_warnings=validation_warnings,
            validation_errors=validation_errors,
        )

        # Compute mean pLDDT if confidence provenance is enabled
        mean_plddt = None
        if confidence_provenance in ["adapter_verified", "user_declared"]:
            valid_plddts = [p for p in plddt_values if p is not None]
            if valid_plddts:
                mean_plddt = round(float(np.mean(valid_plddts)), 2)

        return StructureRecord(
            metadata=metadata,
            selected_chain=selected_chain,
            available_chains=available_chains,
            extracted_sequence=extracted_sequence,
            sequence_length=len(extracted_sequence),
            residues=residues,
            validation_result=validation_result,
            ca_coordinates=[c for c in ca_coords_list if c is not None],
            mean_plddt=mean_plddt,
            plddt_per_residue=plddt_values if mean_plddt is not None else None,
        )
