"""Data models for candidate protein sequence validation, alignment, composition, and biophysical descriptors."""
from datetime import datetime, timezone
from typing import List, Dict, Optional, Any, Literal
from pydantic import BaseModel, Field


class SubstitutionDetail(BaseModel):
    """Detailed record of a single amino acid substitution between reference and candidate."""
    ref_index: int = Field(..., description="0-indexed position in the reference sequence")
    cand_index: int = Field(..., description="0-indexed position in the candidate sequence")
    ref_aa: str = Field(..., description="Single-letter code of reference amino acid")
    cand_aa: str = Field(..., description="Single-letter code of candidate amino acid")
    pdb_resseq: Optional[int] = Field(None, description="Original PDB residue sequence number if mapped")
    pdb_icode: Optional[str] = Field(" ", description="PDB insertion code if mapped")
    chain_id: Optional[str] = Field(None, description="PDB chain identifier if mapped")
    is_conservative: bool = Field(False, description="True if BLOSUM62 substitution score is positive (> 0)")
    blosum62_score: Optional[float] = Field(None, description="Pairwise BLOSUM62 substitution score")
    code: str = Field(..., description="Standard notation, e.g. 'A14G' (PDB numbering) or 'A[0]G' (sequence index)")


class InsertionDetail(BaseModel):
    """Detailed record of an insertion event in candidate relative to reference."""
    cand_index: int = Field(..., description="0-indexed position in candidate sequence")
    cand_aa: str = Field(..., description="Inserted amino acid code")
    aligned_ref_index: Optional[int] = Field(None, description="Nearest reference index prior to insertion")


class DeletionDetail(BaseModel):
    """Detailed record of a deletion event in candidate relative to reference."""
    ref_index: int = Field(..., description="0-indexed position in reference sequence deleted in candidate")
    ref_aa: str = Field(..., description="Deleted amino acid code in reference")
    pdb_resseq: Optional[int] = Field(None, description="Original PDB residue sequence number if mapped")
    pdb_icode: Optional[str] = Field(" ", description="PDB insertion code if mapped")
    chain_id: Optional[str] = Field(None, description="PDB chain identifier if mapped")


class AlignmentResult(BaseModel):
    """Pairwise sequence alignment metrics against the target reference sequence."""
    alignment_method: str = Field(
        "Biopython PairwiseAligner (BLOSUM62)",
        description="Algorithm and substitution matrix used for alignment"
    )
    alignment_score: Optional[float] = Field(
        None,
        description="Global pairwise alignment score"
    )
    sequence_identity: Optional[float] = Field(
        None,
        description="Fraction of identical residue matches over reference sequence length [0.0 - 1.0]"
    )
    sequence_similarity: Optional[float] = Field(
        None,
        description="Fraction of positive scoring pairs (matches + conservative substitutions) over reference length [0.0 - 1.0]"
    )
    alignment_coverage: Optional[float] = Field(
        None,
        description="Fraction of reference sequence covered by aligned non-gap residues [0.0 - 1.0]"
    )
    num_matches: int = Field(0, description="Count of identical residue positions")
    num_substitutions: int = Field(0, description="Count of substituted residue positions")
    num_insertions: int = Field(0, description="Count of inserted residue positions in candidate")
    num_deletions: int = Field(0, description="Count of deleted residue positions in candidate")
    substitutions: List[SubstitutionDetail] = Field(
        default_factory=list,
        description="Exhaustive list of all substituted positions with coordinate mapping"
    )
    insertions: List[InsertionDetail] = Field(
        default_factory=list,
        description="List of insertions in candidate"
    )
    deletions: List[DeletionDetail] = Field(
        default_factory=list,
        description="List of deletions in candidate"
    )
    formatted_alignment: Optional[str] = Field(
        None,
        description="Visual ASCII alignment representation"
    )


class PhysicochemicalMetrics(BaseModel):
    """
    Theoretical sequence-derived physicochemical descriptors computed via Biopython ProtParam.
    
    NOTE: These are in silico sequence descriptors, not experimental measurements of
    solubility, folding, or thermodynamic stability.
    """
    molecular_weight_da: Optional[float] = Field(
        None,
        description="Calculated molecular weight in Daltons (Da) including terminal H2O"
    )
    gravy: Optional[float] = Field(
        None,
        description="Grand Average of Hydropathy (Kyte & Doolittle scale, dimensionless)"
    )
    isoelectric_point: Optional[float] = Field(
        None,
        description="Theoretical isoelectric point (pI, pH scale at which net charge is zero)"
    )
    instability_index: Optional[float] = Field(
        None,
        description="Guruprasad et al. instability index (< 40 predicted stable, > 40 predicted unstable)"
    )
    status: Literal["calculated", "failed", "unsupported"] = Field(
        "calculated",
        description="Status of biophysical metric calculations"
    )
    error_message: Optional[str] = Field(
        None,
        description="Error explanation if calculation failed or was unsupported"
    )


class CandidateSequenceEvaluation(BaseModel):
    """
    Comprehensive structured evaluation record for an individual candidate sequence.
    
    Preserves candidate identifier, generation provenance, and model scores, while
    recording validation outcomes, alignment to reference, amino acid composition,
    and physicochemical descriptors.
    """
    evaluation_id: str = Field(
        ...,
        description="Unique deterministic evaluation record identifier"
    )
    candidate_id: str = Field(
        ...,
        description="Identifier of evaluated candidate variant"
    )
    sequence: str = Field(
        ...,
        description="Raw or normalized amino acid sequence"
    )
    sequence_length: int = Field(
        ...,
        description="Total character length of candidate sequence"
    )
    validation_status: Literal["valid", "invalid"] = Field(
        ...,
        description="Validation status against the 20 canonical amino acid alphabet"
    )
    validation_errors: List[str] = Field(
        default_factory=list,
        description="Detailed list of validation issues found (empty if valid)"
    )
    reference_sequence_id: Optional[str] = Field(
        None,
        description="Identifier of reference sequence if supplied (e.g. structure_id or chain_id)"
    )
    reference_sequence: Optional[str] = Field(
        None,
        description="Reference sequence used for alignment and mutation mapping"
    )
    alignment: Optional[AlignmentResult] = Field(
        None,
        description="Alignment metrics and mutation mapping if reference sequence was provided"
    )
    amino_acid_counts: Dict[str, int] = Field(
        default_factory=dict,
        description="Frequency count for each of the 20 canonical amino acids"
    )
    amino_acid_percentages: Dict[str, float] = Field(
        default_factory=dict,
        description="Percentage (0.0 - 100.0) of each canonical amino acid relative to valid length"
    )
    physicochemical_properties: Optional[PhysicochemicalMetrics] = Field(
        None,
        description="Calculated ProtParam physicochemical properties"
    )
    secondary_structure: Optional[Any] = Field(
        None,
        description="S4PRED single-sequence secondary structure prediction and continuous class probabilities"
    )
    source_models: List[str] = Field(
        default_factory=list,
        description="Preserved list of generating models (e.g. ['proteinmpnn'])"
    )
    model_scores: Dict[str, Optional[float]] = Field(
        default_factory=dict,
        description="Preserved raw model-specific native scores (unaltered)"
    )
    metric_status: Dict[str, str] = Field(
        default_factory=dict,
        description="Status map for individual metrics (e.g. {'molecular_weight': 'calculated'})"
    )
    calculation_metadata: Dict[str, Any] = Field(
        default_factory=dict,
        description="Supplementary execution telemetry and algorithm configurations"
    )
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="ISO 8601 creation timestamp"
    )


class CollectionPositionFrequency(BaseModel):
    """Positional residue distribution across a collection of candidate sequences."""
    position: int = Field(..., description="0-indexed sequence position")
    pdb_resseq: Optional[int] = Field(None, description="Mapped PDB residue number")
    pdb_icode: Optional[str] = Field(" ", description="Mapped PDB insertion code")
    chain_id: Optional[str] = Field(None, description="Mapped PDB chain ID")
    reference_aa: Optional[str] = Field(None, description="Reference amino acid at this position")
    counts: Dict[str, int] = Field(default_factory=dict, description="Residue occurrence counts at this position")
    frequencies: Dict[str, float] = Field(default_factory=dict, description="Residue proportions at this position [0.0 - 1.0]")
    consensus_aa: str = Field(..., description="Most frequent amino acid at this position")
    shannon_entropy: float = Field(0.0, description="Positional Shannon entropy in bits [0.0 - log2(20)]")


class SequenceEvaluationBatchResult(BaseModel):
    """Consolidated evaluation payload for a batch of candidate sequences."""
    batch_id: str = Field(..., description="Unique batch evaluation identifier")
    structure_id: Optional[str] = Field(None, description="Target protein structure identifier")
    selected_chain: Optional[str] = Field(None, description="Target chain ID")
    reference_sequence: Optional[str] = Field(None, description="Target reference sequence")
    reference_sequence_length: Optional[int] = Field(None, description="Reference sequence length")
    total_candidates: int = Field(0, description="Total candidates received in batch")
    valid_candidates: int = Field(0, description="Candidates passing canonical validation")
    invalid_candidates: int = Field(0, description="Candidates failing validation")
    unique_candidates: int = Field(0, description="Number of unique sequence variants in batch")
    evaluations: List[CandidateSequenceEvaluation] = Field(
        default_factory=list,
        description="Ordered list of individual sequence evaluations"
    )
    position_wise_frequencies: List[CollectionPositionFrequency] = Field(
        default_factory=list,
        description="Residue frequency distribution at each position across valid candidates"
    )
    collection_diversity: Optional[float] = Field(
        None,
        description="Mean pairwise sequence divergence (1.0 - mean pairwise identity) across unique candidates"
    )
    mean_identity_to_reference: Optional[float] = Field(
        None,
        description="Average sequence identity to reference across valid candidates"
    )
    mean_molecular_weight: Optional[float] = Field(
        None,
        description="Average molecular weight in Da across valid candidates"
    )
    mean_gravy: Optional[float] = Field(
        None,
        description="Average GRAVY hydropathy index across valid candidates"
    )
    mean_isoelectric_point: Optional[float] = Field(
        None,
        description="Average isoelectric point across valid candidates"
    )
    mean_instability_index: Optional[float] = Field(
        None,
        description="Average instability index across valid candidates"
    )
    secondary_structure_summary: Optional[Dict[str, Any]] = Field(
        None,
        description="Collection-level secondary structure content and batch prediction statistics"
    )
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat(),
        description="ISO 8601 creation timestamp"
    )
