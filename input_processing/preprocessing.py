"""Component 7: Preprocessing Coordinator orchestrating the input processing pipeline."""

import os
from typing import Optional, List
from Bio.PDB import Structure, Model, Chain

from input_processing.exceptions import InputProcessingError, PDBParsingError
from input_processing.models import ProcessedStructureResult
from input_processing.pdb_parser import ProteinPDBParser
from input_processing.chain_selector import ChainSelector
from input_processing.sequence_extractor import SequenceExtractor
from input_processing.backbone_extractor import BackboneExtractor
from input_processing.backbone_validator import BackboneValidator
from input_processing.residue_mapper import ResidueMapper


def process_target_pdb(
    pdb_file_path: str,
    selected_chain_id: Optional[str] = None,
    model_index: int = 0
) -> ProcessedStructureResult:
    """
    Coordinates the full PDB processing, extraction, and validation pipeline.
    
    Workflow:
        1. PDB File Parsing (ProteinPDBParser)
        2. Model and Chain Selection (ChainSelector)
        3. Sequence Extraction & Code Mapping (SequenceExtractor)
        4. Backbone Coordinate Extraction (BackboneExtractor)
        5. Backbone Integrity & Model Compatibility Validation (BackboneValidator)
        6. Residue Mapping Alignment (ResidueMapper)
        7. Construction of Standardized ProcessedStructureResult
        
    Args:
        pdb_file_path: Path to target PDB structure.
        selected_chain_id: Specific chain ID (e.g. 'A'). If None and only one chain
                           exists, it will be automatically selected.
        model_index: Model index to process (defaults to 0).
        
    Returns:
        ProcessedStructureResult containing validated coordinates, mappings,
        validation messages, and model-specific compatibility flags.
        
    Raises:
        InputProcessingError (or subclasses): If any stage encounters fatal errors.
    """
    # 1. PDB Parsing
    parser = ProteinPDBParser(quiet=True)
    structure: Structure.Structure = parser.parse_file(pdb_file_path)
    model: Model.Model = parser.get_model(structure, model_index)

    # 2. Chain Selection
    available_chains: List[str] = ChainSelector.get_available_chains(model)
    chain: Chain.Chain = ChainSelector.select_chain(model, selected_chain_id)
    actual_chain_id = chain.id

    # 3. Sequence Extraction
    sequence_data = SequenceExtractor.extract_sequence(chain)

    # 4. Backbone Extraction
    backbone_data = BackboneExtractor.extract_backbone(chain)

    # 5. Backbone Validation & Model Compatibility
    validation_report = BackboneValidator.validate(sequence_data, backbone_data)

    # 6. Residue Mapping
    residue_mapper = ResidueMapper.create_mapping(sequence_data, backbone_data)

    # 7. Overall status determination
    if not validation_report.is_valid_overall:
        overall_status = "FAILED"
    elif validation_report.warnings:
        overall_status = "WARNINGS"
    else:
        overall_status = "PASSED"

    # Format messages for output
    errors_list = [f"[{m.code}] {m.message}" for m in validation_report.critical_errors]
    warnings_list = [f"[{m.code}] {m.message}" for m in validation_report.warnings]
    info_list = [f"[{m.code}] {m.message}" for m in validation_report.info_messages]

    # Convert coordinates to serializable dictionary of lists with None for missing
    serializable_coords = backbone_data.to_serializable_dict()

    # Structure identifier
    structure_id = structure.id or os.path.splitext(os.path.basename(pdb_file_path))[0]

    return ProcessedStructureResult(
        input_filename=os.path.abspath(pdb_file_path),
        structure_id=structure_id,
        model_id=model_index,
        available_chains=available_chains,
        selected_chain=actual_chain_id,
        extracted_sequence=sequence_data.sequence,
        sequence_length=sequence_data.length,
        backbone_coordinates=serializable_coords,
        residue_mappings=residue_mapper.mappings,
        missing_atoms=backbone_data.missing_atoms,
        missing_residues=[gap[0] for gap in validation_report.missing_residue_gaps],
        chain_breaks=validation_report.chain_breaks,
        validation_errors=errors_list,
        validation_warnings=warnings_list,
        informational_messages=info_list,
        validation_status=overall_status,
        proteinsolver_compatible=validation_report.proteinsolver_status.compatible,
        proteinsolver_status=validation_report.proteinsolver_status,
        proteinmpnn_compatible=validation_report.proteinmpnn_status.compatible,
        proteinmpnn_status=validation_report.proteinmpnn_status,
        esmif1_compatible=validation_report.esmif1_status.compatible,
        esmif1_status=validation_report.esmif1_status,
    )
