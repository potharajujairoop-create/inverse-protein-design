/**
 * ProteoNova - Inverse Protein Design Platform
 * Authoritative TypeScript Contracts for Pareto Candidate Ranking
 * Reconciled against backend/schemas/ranking.py and backend/api/ranking.py
 */

export type OptimizationDirection = 'maximize' | 'minimize';

export type PredictionStatusType = 'predicted' | 'pending' | 'failed' | 'skipped' | 'missing';

export type EligibilityStatus = 'eligible' | 'ineligible';

export type ParetoStatus = 'pareto_optimal' | 'dominated' | 'unranked';

export type ProvenanceCompleteness = 'complete' | 'incomplete' | 'missing';

export type ProvenanceSource = 'verified_pipeline' | 'fallback_pipeline_default' | 'unverified' | 'none';

export type StalenessStatus = 'current' | 'stale' | 'unknown';

export interface ObjectiveProvenanceDetails {
  completeness: ProvenanceCompleteness;
  source: ProvenanceSource;
  verified_fields: string[];
  missing_required_fields: string[];
  fallback_fields: string[];
  raw_metadata?: Record<string, unknown> | null;
}

export interface ObjectiveDefinition {
  name: string;
  display_name: string;
  direction: OptimizationDirection;
  unit: string;
  min_valid_value?: number | null;
  max_valid_value?: number | null;
  description: string;
}

export interface ObjectiveProfile {
  profile_id: string;
  name: string;
  description: string;
  objectives: ObjectiveDefinition[];
  is_production_ready: boolean;
}

export interface CandidateOccurrenceProvenance {
  candidate_id: string;
  generation_id?: string | null;
  source_models: string[];
  model_scores: Record<string, number | null>;
  generation_provenance: Array<Record<string, unknown>>;
}

export interface RankingCandidateOutput {
  candidate_id: string;
  sequence: string;
  sequence_sha256: string;
  sequence_length: number;
  eligibility_status: EligibilityStatus;
  pareto_rank?: number | null;
  pareto_status: ParetoStatus;
  raw_objectives: Record<string, number | null>;
  missing_objectives: string[];
  exclusion_reason?: string | null;
  occurrence_count: number;
  is_duplicate: boolean;
  aggregated_candidate_ids: string[];
  occurrences: CandidateOccurrenceProvenance[];
  source_models: string[];
  is_mock: boolean | null;
  provenance_details: Record<string, ObjectiveProvenanceDetails>;
}

export interface RankingCohortRequest {
  generation_id: string;
  profile_id?: string;
  allow_mock?: boolean;
  require_complete_provenance?: boolean;
}

export interface ParetoRankingResponse {
  ranking_run_id?: string | null;
  profile_id: string;
  profile_name: string;
  generation_id?: string | null;
  algorithm_version: string;
  status: string;
  allow_mock: boolean;
  require_complete_provenance: boolean;
  cohort_fingerprint?: string | null;
  staleness_status: StalenessStatus;
  is_stale: boolean;
  stale_reason?: string | null;
  total_input_candidates: number;
  unique_sequences_count: number;
  eligible_candidates_count: number;
  ineligible_candidates_count: number;
  total_fronts: number;
  front_counts: Record<string | number, number>;
  candidates: RankingCandidateOutput[];
  warnings: string[];
  ranked_at: string;
}
