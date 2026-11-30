/**
 * ProteoNova - Inverse Protein Design Platform
 * Authoritative TypeScript API Contracts
 * Strictly reconciled against backend/api/* and backend/schemas/*
 */

// ============================================================================
// System & Health
// ============================================================================

export interface HealthCheckResponse {
  status: string;
  service: string;
  version: string;
}

// ============================================================================
// Structure Intake & Preprocessing (/api/structure)
// ============================================================================

export interface StructureUploadResponse {
  structure_id: string;
  filename: string;
  available_chains: string[];
  model_count: number;
  total_residues: number;
  message: string;
}

export interface ChainSummary {
  chain_id: string;
  sequence_length: number;
  num_residues: number;
  has_missing_backbone: boolean;
  first_residue_index: number | null;
  last_residue_index: number | null;
}

export interface ChainDiscoveryResponse {
  structure_id: string;
  available_chains: string[];
  chains: ChainSummary[];
}

export interface StructureProcessRequest {
  selected_chain_id?: string | null;
  model_index?: number;
}

export interface ResidueMapping {
  sequence_index: number;
  pdb_resseq: number;
  pdb_icode: string;
  amino_acid_1: string;
  amino_acid_3: string;
  is_standard: boolean;
  has_complete_backbone: boolean;
  missing_atoms: string[];
}

export interface ModelCompatibilityStatus {
  compatible: boolean;
  issues: string[];
}

export type ValidationStatus = 'PASSED' | 'WARNINGS' | 'FAILED';

export interface ProcessedStructureResponse {
  input_filename: string;
  structure_id: string;
  model_id: number;
  available_chains: string[];
  selected_chain: string;
  extracted_sequence: string;
  sequence_length: number;
  backbone_coordinates: Record<string, Array<number[] | null>>;
  residue_mappings: ResidueMapping[];
  missing_atoms: Record<number, string[]>;
  missing_residues: number[];
  chain_breaks: number[];
  validation_errors: string[];
  validation_warnings: string[];
  informational_messages: string[];
  validation_status: ValidationStatus;
  proteinsolver_compatible: boolean;
  proteinsolver_status: ModelCompatibilityStatus;
  proteinmpnn_compatible: boolean;
  proteinmpnn_status: ModelCompatibilityStatus;
  esmif1_compatible: boolean;
  esmif1_status: ModelCompatibilityStatus;
}

// ============================================================================
// Multi-Model Baseline Generation (/api/generation)
// ============================================================================

export interface BaselineGenerationRequest {
  structure_id: string;
  selected_chain_id?: string | null;
  model_index?: number;
  num_sequences_per_model?: number;
  temperature?: number;
  seed?: number | null;
  fixed_positions?: number[] | null;
}

export type ModelExecutionStatus = 'success' | 'failed' | 'incompatible';

export interface ModelExecutionSummary {
  model_name: string;
  status: ModelExecutionStatus;
  is_compatible: boolean;
  num_candidates_generated: number;
  device_used: string;
  execution_time_seconds: number;
  error_type: string | null;
  error_message: string | null;
  native_score_names: string[];
}

export type ModelName = 'proteinsolver' | 'proteinmpnn' | 'esmif1' | 'dgif_guided';
export type GenerationType = 'ordinary' | 'dgif_guided';

export interface ModelProvenanceRecord {
  model_name: ModelName;
  generation_type: GenerationType;
  raw_score: number | null;
  generation_parameters: Record<string, unknown>;
  timestamp: string;
}

export interface PropertyPredictionMetrics {
  thermostability_score: number | null;
  thermostability_predictor: string | null;
  solubility_score: number | null;
  solubility_predictor: string | null;
  solubility_provenance: Record<string, unknown> | null;
  thermostability_provenance: Record<string, unknown> | null;
  is_mock: boolean;
}

export interface StructuralEvaluationMetrics {
  aligned_rmsd: number | null;
  tm_score: number | null;
  mean_plddt: number | null;
  alignment_length: number | null;
  is_mock: boolean;
}

export type CandidateValidationStatus = 'valid' | 'invalid' | 'pending';
export type ParetoStatus = 'pareto_optimal' | 'dominated' | 'unranked';
export type StructurePredictionStatus = 'not_submitted' | 'pending' | 'completed' | 'failed' | 'skipped';

export interface CandidateRecord {
  candidate_id: string;
  sequence: string;
  sequence_length: number;
  source_models: string[];
  generation_types: string[];
  generation_provenance: ModelProvenanceRecord[];
  model_scores: Record<string, number | null>;
  validation_status: CandidateValidationStatus;
  validation_error: string | null;
  duplicate_status: boolean;
  occurrence_count: number;
  identical_to_target: boolean;
  property_predictions: PropertyPredictionMetrics;
  pareto_status: ParetoStatus;
  pareto_rank: number | null;
  normalized_scores: Record<string, number>;
  structure_prediction_status: StructurePredictionStatus;
  predicted_structure_path: string | null;
  prediction_id: string | null;
  structural_metrics: StructuralEvaluationMetrics;
}

export type OverallGenerationStatus = 'success' | 'partial_success' | 'failed' | 'no_candidates_produced';

export interface BaselineGenerationResponse {
  generation_id: string;
  structure_id: string;
  selected_chain: string;
  model_index: number;
  target_sequence: string;
  target_sequence_length: number;
  overall_status: OverallGenerationStatus;
  total_candidates_generated: number;
  unique_candidates_count: number;
  novel_candidates_count: number;
  duplicate_candidates_count: number;
  candidates: CandidateRecord[];
  model_execution_summaries: Record<string, ModelExecutionSummary>;
  timestamp: string;
}

// ============================================================================
// Sequence Evaluation & Validation (/api/evaluation)
// ============================================================================

export interface SingleSequenceEvaluationRequest {
  sequence: string;
  candidate_id?: string | null;
  reference_sequence?: string | null;
  reference_sequence_id?: string | null;
  chain_id?: string | null;
  predict_secondary_structure?: boolean;
}

export interface BatchEvaluationRequest {
  candidates: Array<string | Record<string, unknown>>;
  reference_sequence?: string | null;
  structure_id?: string | null;
  selected_chain?: string | null;
  predict_secondary_structure?: boolean;
}

export interface CompositionStatisticsRequest {
  sequences: string[];
  reference_sequence?: string | null;
}

export interface SubstitutionDetail {
  ref_index: number;
  cand_index: number;
  ref_aa: string;
  cand_aa: string;
  pdb_resseq: number | null;
  pdb_icode: string | null;
  chain_id: string | null;
  is_conservative: boolean;
  blosum62_score: number | null;
  code: string;
}

export interface InsertionDetail {
  cand_index: number;
  cand_aa: string;
  aligned_ref_index: number | null;
}

export interface DeletionDetail {
  ref_index: number;
  ref_aa: string;
  pdb_resseq: number | null;
  pdb_icode: string | null;
  chain_id: string | null;
}

export interface AlignmentResult {
  alignment_method: string;
  alignment_score: number | null;
  sequence_identity: number | null;
  sequence_similarity: number | null;
  alignment_coverage: number | null;
  num_matches: number;
  num_substitutions: number;
  num_insertions: number;
  num_deletions: number;
  substitutions: SubstitutionDetail[];
  insertions: InsertionDetail[];
  deletions: DeletionDetail[];
  formatted_alignment: string | null;
}

export type PhysicochemicalStatus = 'calculated' | 'failed' | 'unsupported';

export interface PhysicochemicalMetrics {
  molecular_weight_da: number | null;
  gravy: number | null;
  isoelectric_point: number | null;
  instability_index: number | null;
  status: PhysicochemicalStatus;
  error_message: string | null;
}

export type CandidateValidationOutcome = 'valid' | 'invalid';

export interface CandidateSequenceEvaluation {
  evaluation_id: string;
  candidate_id: string;
  sequence: string;
  sequence_length: number;
  validation_status: CandidateValidationOutcome;
  validation_errors: string[];
  reference_sequence_id: string | null;
  reference_sequence: string | null;
  alignment: AlignmentResult | null;
  amino_acid_counts: Record<string, number>;
  amino_acid_percentages: Record<string, number>;
  physicochemical_properties: PhysicochemicalMetrics | null;
  secondary_structure: unknown | null;
  source_models: string[];
  model_scores: Record<string, number | null>;
  metric_status: Record<string, string>;
  calculation_metadata: Record<string, unknown>;
  created_at: string;
}

export interface CollectionPositionFrequency {
  position: number;
  pdb_resseq: number | null;
  pdb_icode: string | null;
  chain_id: string | null;
  reference_aa: string | null;
  counts: Record<string, number>;
  frequencies: Record<string, number>;
  consensus_aa: string;
  shannon_entropy: number;
}

export interface SequenceEvaluationBatchResult {
  batch_id: string;
  structure_id: string | null;
  selected_chain: string | null;
  reference_sequence: string | null;
  reference_sequence_length: number | null;
  total_candidates: number;
  valid_candidates: number;
  invalid_candidates: number;
  unique_candidates: number;
  evaluations: CandidateSequenceEvaluation[];
  position_wise_frequencies: CollectionPositionFrequency[];
  collection_diversity: number | null;
  mean_identity_to_reference: number | null;
  mean_molecular_weight: number | null;
  mean_gravy: number | null;
  mean_isoelectric_point: number | null;
  mean_instability_index: number | null;
  secondary_structure_summary: Record<string, unknown> | null;
  created_at: string;
}

export interface CompositionStatisticsResponse {
  total_candidates: number;
  valid_candidates: number;
  unique_candidates: number;
  collection_diversity: number | null;
  position_wise_frequencies: CollectionPositionFrequency[];
}

// ============================================================================
// S4PRED Secondary Structure (/api/evaluation/secondary-structure)
// ============================================================================

export interface SingleSecondaryStructureRequest {
  sequence: string;
  candidate_id?: string | null;
  source_models?: string[];
  target_pdb_path?: string | null;
  chain_id?: string;
}

export interface BatchSecondaryStructureRequest {
  candidates: Array<string | Record<string, unknown>>;
  target_pdb_path?: string | null;
  chain_id?: string;
}

export type SecondaryStructureState = 'C' | 'H' | 'E';

export interface ResidueSecondaryStructurePrediction {
  index: number;
  amino_acid: string;
  predicted_state: SecondaryStructureState;
  prob_coil: number;
  prob_helix: number;
  prob_strand: number;
  confidence: number;
  target_assigned_state: SecondaryStructureState | null;
  is_target_resolved: boolean;
  matches_target: boolean | null;
}

export interface TargetSecondaryStructureComparison {
  structure_id: string | null;
  chain_id: string | null;
  assignment_method: string;
  target_assigned_sse: string;
  q3_target_agreement: number | null;
  comparable_residues: number;
  unresolved_residues: number;
  confusion_matrix: Record<string, Record<string, number>>;
  class_precision: Record<string, number>;
  class_recall: Record<string, number>;
  class_f1: Record<string, number>;
}

export interface CandidateSecondaryStructurePrediction {
  prediction_id: string;
  candidate_id: string;
  sequence: string;
  sequence_length: number;
  predicted_states: string;
  helix_percentage: number;
  strand_percentage: number;
  coil_percentage: number;
  mean_confidence: number;
  residue_predictions: ResidueSecondaryStructurePrediction[];
  target_comparison: TargetSecondaryStructureComparison | null;
  source_models: string[];
  model_identifier: string;
  checkpoint_metadata: Record<string, unknown>;
  status: 'calculated' | 'failed' | 'unavailable';
  error_message: string | null;
  execution_time_ms: number;
  created_at: string;
}

export interface BatchSecondaryStructurePrediction {
  batch_id: string;
  total_candidates: number;
  successful_predictions: number;
  failed_predictions: number;
  predictions: CandidateSecondaryStructurePrediction[];
  mean_helix_percentage: number | null;
  mean_strand_percentage: number | null;
  mean_coil_percentage: number | null;
  mean_batch_confidence: number | null;
  mean_q3_target_agreement: number | null;
  total_execution_time_ms: number;
  created_at: string;
}

export interface S4PredStatusResponse {
  model_name: string;
  is_loaded: boolean;
  device?: string;
  checkpoint_metadata?: Record<string, unknown>;
  error?: string;
}

// ============================================================================
// Property Predictions (/api/property)
// ============================================================================

export type PredictionType = 'thermostability' | 'solubility' | 'melting_temperature';
export type MethodCategory = 'computational_ml' | 'computational_heuristic';
export type PropertyScoreStatus = 'predicted' | 'skipped' | 'failed';

export interface PropertyScoreResult {
  predictor_name: string;
  predictor_version: string;
  prediction_type: PredictionType;
  raw_score: number | null;
  normalized_score: number | null;
  units: string | null;
  score_interpretation: string;
  higher_is_better: boolean | null;
  method_category: MethodCategory;
  status: PropertyScoreStatus;
  error_message: string | null;
  skip_reason: string | null;
  is_mock: boolean;
  is_computational: boolean;
  is_experimental: false;
  predicted_at: string;
  provenance: Record<string, unknown> | null;
}

export type CandidatePropertyOverallStatus = 'completed' | 'partially_completed' | 'failed';

export interface CandidatePropertyPredictionResult {
  candidate_id: string;
  overall_status: CandidatePropertyOverallStatus;
  thermostability: PropertyScoreResult | null;
  solubility: PropertyScoreResult | null;
  is_mock: boolean;
  evaluated_at: string;
}

export type BatchPropertyStatus = 'completed' | 'partially_completed' | 'failed' | 'no_eligible_candidates';

export interface BatchPropertyPredictionResponse {
  batch_id: string | null;
  generation_id: string | null;
  status: BatchPropertyStatus;
  total_candidates: number;
  completed_candidates: number;
  partially_completed_candidates: number;
  failed_candidates: number;
  items: CandidatePropertyPredictionResult[];
  timestamp: string;
}

export interface TmProtExportResponse {
  generation_id: string;
  job_id: string;
  candidate_count: number;
  export_zip_filename: string;
  download_url: string;
  manifest: Record<string, unknown>;
  created_at: string;
}

// ============================================================================
// Google Colab ESMFold Bridge (/api/generation/{generation_id}/*)
// ============================================================================

export interface ColabExportCandidateInfo {
  candidate_id: string;
  sequence: string;
  sequence_sha256: string;
  sequence_length: number;
  identical_to_target: boolean;
  source_models: string[];
  model_scores: Record<string, number | null>;
}

export interface ColabExcludedCandidateInfo {
  candidate_id: string;
  sequence: string | null;
  reason: string;
}

export interface ColabExportResponse {
  generation_id: string;
  batch_id: string;
  target_structure_id: string;
  selected_chain: string;
  model_index: number;
  target_sequence_length: number;
  total_candidates_in_job: number;
  exported_candidates_count: number;
  excluded_candidates_count: number;
  export_zip_filename: string;
  download_url: string;
  exported_candidates: ColabExportCandidateInfo[];
  excluded_candidates: ColabExcludedCandidateInfo[];
  created_at: string;
}

export type ColabImportItemStatus = 'imported' | 'failed' | 'skipped';

export interface ColabImportItemResult {
  candidate_id: string;
  status: ColabImportItemStatus;
  chain_id: string | null;
  sequence_concordance: boolean;
  mean_plddt: number | null;
  structure_file: string | null;
  predicted_structure_path: string | null;
  prediction_id: string | null;
  error_message: string | null;
}

export type ColabImportBatchStatus = 'completed' | 'partially_completed' | 'failed';

export interface ColabImportResponse {
  generation_id: string;
  batch_id: string;
  status: ColabImportBatchStatus;
  total_candidates_in_archive: number;
  imported_count: number;
  failed_count: number;
  skipped_count: number;
  items: ColabImportItemResult[];
  timestamp: string;
}

export type ColabAggregateStatus = 'not_imported' | 'partially_imported' | 'fully_imported';

export interface ColabPredictionStatusResponse {
  generation_id: string;
  total_candidates: number;
  structures_predicted: number;
  structures_failed: number;
  status: ColabAggregateStatus;
  candidates_status: Record<string, string>;
}

// ============================================================================
// Candidate 3D Structural Evaluation (/api/evaluation/structural/*)
// ============================================================================

export type StructuralItemStatus = 'evaluated' | 'skipped' | 'failed' | 'not_evaluated';

export interface CandidateStructuralEvaluationItem {
  candidate_id: string;
  evaluation_id?: string | null;
  status: StructuralItemStatus;
  aligned_rmsd: number | null;
  tm_score: number | null;
  tm_score_type: string;
  d0_angstrom: number | null;
  alignment_length: number | null;
  sequence_identity: number | null;
  aligned_pair_identity?: number | null;
  target_structure_id: string | null;
  target_chain_id: string | null;
  candidate_chain_id: string | null;
  prediction_id: string | null;
  mean_plddt: number | null;
  target_coordinate_coverage?: number | null;
  candidate_coordinate_coverage?: number | null;
  target_alignment_coverage?: number | null;
  candidate_alignment_coverage?: number | null;
  is_mock: boolean | null;
  error_message: string | null;
  skip_reason: string | null;
  comparison_warnings: string[];
  evaluated_at: string | null;
}

export type StructuralBatchStatus = 'completed' | 'partially_completed' | 'failed' | 'no_eligible_candidates' | 'not_evaluated';

export interface GenerationStructuralEvaluationResponse {
  generation_id: string;
  target_structure_id: string;
  selected_chain: string;
  status: StructuralBatchStatus;
  total_candidates: number;
  evaluated_candidates: number;
  skipped_candidates: number;
  failed_candidates: number;
  not_evaluated_candidates?: number;
  items: CandidateStructuralEvaluationItem[];
  timestamp: string;
}

// ============================================================================
// Multi-Objective Pareto Candidate Ranking (/api/ranking/*)
// ============================================================================

export * from './ranking';

