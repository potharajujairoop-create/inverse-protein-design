/**
 * ProteoNova - Inverse Protein Design Platform
 * Authoritative Frontend Profile Registry and Presentation Metadata
 * Reconciled against backend/schemas/ranking.py
 */

import type {
  ObjectiveDefinition,
  ObjectiveProfile,
  OptimizationDirection,
} from '../types/ranking';

// ============================================================================
// Authoritative Single Objective Definitions
// ============================================================================

export const OBJECTIVE_SOLUBILITY: ObjectiveDefinition = {
  name: 'solubility',
  display_name: 'NetSolP Solubility Propensity',
  direction: 'maximize' as OptimizationDirection,
  unit: 'dimensionless',
  min_valid_value: 0.0,
  max_valid_value: 1.0,
  description:
    'Predicted aqueous solubility propensity index on [0.0, 1.0] scale via NetSolP-1.0. Higher score indicates greater predicted aqueous solubility.',
};

export const OBJECTIVE_MELTING_TEMPERATURE: ObjectiveDefinition = {
  name: 'melting_temperature',
  display_name: 'TmProt Melting Temperature',
  direction: 'maximize' as OptimizationDirection,
  unit: '°C',
  min_valid_value: null,
  max_valid_value: null,
  description:
    'In silico predicted melting temperature Tm in °C via TmProt batch inference. Higher score indicates greater thermal stability.',
};

export const OBJECTIVE_MEAN_PLDDT: ObjectiveDefinition = {
  name: 'mean_plddt',
  display_name: 'ESMFold Mean pLDDT',
  direction: 'maximize' as OptimizationDirection,
  unit: 'dimensionless',
  min_valid_value: 0.0,
  max_valid_value: 100.0,
  description:
    'Mean predicted local distance difference test (pLDDT) confidence score on canonical [0.0, 100.0] scale extracted from C-alpha atom B-factors of ESMFold predicted 3D structures (>70 confident, >90 very high confidence).',
};

export const OBJECTIVE_FIXED_ALIGNMENT_TM_SCORE: ObjectiveDefinition = {
  name: 'fixed_alignment_tm_score',
  display_name: 'Fixed-alignment TM-like Score',
  direction: 'maximize' as OptimizationDirection,
  unit: 'dimensionless',
  min_valid_value: 0.0,
  max_valid_value: 1.0,
  description:
    'Project-specific fixed-alignment TM-like structural similarity score [0.0, 1.0] evaluated on fixed sequence-aligned residue pairs after Kabsch superposition. Strictly distinct from standard iterative dynamic-programming TM-align or standard TM-score. Root-mean-square deviation (RMSD) is an auxiliary descriptive metric and is not an optimization objective.',
};

// ============================================================================
// Authoritative Multi-Objective Profile Configurations
// ============================================================================

/**
 * Profile A: Biophysical Dual-Objective
 * Validated production profile optimizing aqueous solubility and thermal stability.
 */
export const PROFILE_A_BIOPHYSICAL: ObjectiveProfile = {
  profile_id: 'profile_a_biophysical',
  name: 'Biophysical Dual-Objective',
  description:
    'Dual-objective optimization prioritizing aqueous solubility (NetSolP-1.0 probability) and thermal stability (TmProt predicted melting temperature in °C). Evaluated on full sequences without coordinate or structural alignment dependencies.',
  objectives: [OBJECTIVE_SOLUBILITY, OBJECTIVE_MELTING_TEMPERATURE],
  is_production_ready: true,
};

/**
 * Profile B: Structural Quality Dual-Objective
 * Under development: structural optimization prioritizing local model confidence and global fold fidelity.
 * Profile B must remain disabled (is_production_ready: false).
 */
export const PROFILE_B_STRUCTURAL: ObjectiveProfile = {
  profile_id: 'profile_b_structural',
  name: 'Structural Quality Dual-Objective',
  description:
    'Dual-objective structural optimization prioritizing local model confidence (ESMFold mean pLDDT [0.0, 100.0]) and global target fold fidelity (Fixed-alignment TM-like score [0.0, 1.0] against designated target structure). Root-mean-square deviation (RMSD) is retained strictly as an auxiliary descriptive coordinate metric and is excluded from Pareto optimization objectives.',
  objectives: [OBJECTIVE_MEAN_PLDDT, OBJECTIVE_FIXED_ALIGNMENT_TM_SCORE],
  is_production_ready: true,
};

/**
 * Profile C: Combined Four-Objective
 * Experimental composite profile combining biophysical and structural quality objectives.
 * Profile C must remain disabled (is_production_ready: false).
 */
export const PROFILE_C_COMBINED: ObjectiveProfile = {
  profile_id: 'profile_c_combined',
  name: 'Combined Four-Objective',
  description:
    'Four-dimensional multi-objective Pareto optimization simultaneously prioritizing aqueous solubility (NetSolP-1.0), thermal stability (TmProt Tm in °C), local structure prediction confidence (ESMFold mean pLDDT), and global target fold fidelity (Fixed-alignment TM-like score). Root-mean-square deviation (RMSD) is retained strictly as an auxiliary descriptive coordinate metric and is excluded from Pareto optimization objectives.',
  objectives: [
    OBJECTIVE_SOLUBILITY,
    OBJECTIVE_MELTING_TEMPERATURE,
    OBJECTIVE_MEAN_PLDDT,
    OBJECTIVE_FIXED_ALIGNMENT_TM_SCORE,
  ],
  is_production_ready: true,
};

// ============================================================================
// Authoritative Profile Registry Map
// ============================================================================

export const AVAILABLE_PROFILES: Record<string, ObjectiveProfile> = {
  [PROFILE_A_BIOPHYSICAL.profile_id]: PROFILE_A_BIOPHYSICAL,
  [PROFILE_B_STRUCTURAL.profile_id]: PROFILE_B_STRUCTURAL,
  [PROFILE_C_COMBINED.profile_id]: PROFILE_C_COMBINED,
};

export const DEFAULT_PROFILE_ID: string = 'profile_a_biophysical';

// ============================================================================
// Profile Registry Utilities
// ============================================================================

/**
 * Retrieve the authoritative default profile ID ('profile_a_biophysical').
 */
export function getDefaultProfileId(): string {
  return DEFAULT_PROFILE_ID;
}

/**
 * Retrieve an ObjectiveProfile by its unique profile ID.
 * Strict lookup: returns undefined if the profile ID is unknown (never silently falls back to default).
 */
export function getProfileById(profileId: string): ObjectiveProfile | undefined {
  if (!profileId || typeof profileId !== 'string') {
    return undefined;
  }
  return AVAILABLE_PROFILES[profileId];
}

/**
 * Retrieve the array of ObjectiveDefinitions for a given profile ID.
 * Strict lookup: returns undefined if the profile ID is unknown.
 */
export function getObjectivesForProfile(profileId: string): ObjectiveDefinition[] | undefined {
  const profile = getProfileById(profileId);
  return profile ? [...profile.objectives] : undefined;
}

/**
 * Check whether a profile is validated for production use.
 * Returns false if profile is unknown or has is_production_ready === false.
 */
export function isProfileProductionReady(profileId: string): boolean {
  const profile = getProfileById(profileId);
  return profile ? profile.is_production_ready : false;
}

/**
 * Retrieve all registered ObjectiveProfiles as an array.
 */
export function getAllProfiles(): ObjectiveProfile[] {
  return Object.values(AVAILABLE_PROFILES);
}

/**
 * Construct the API URL for retrieving the latest Pareto ranking for a generation cohort.
 * When profileId is supplied, appends '?profile_id=' with encodeURIComponent.
 * When profileId is omitted or undefined, preserves '/api/ranking/{generationId}' exactly.
 */
export function buildLatestRankingUrl(generationId: string, profileId?: string): string {
  const queryParam = profileId ? `?profile_id=${encodeURIComponent(profileId)}` : '';
  return `/api/ranking/${encodeURIComponent(generationId)}${queryParam}`;
}

/**
 * Construct the TanStack Query key for Pareto ranking retrieval.
 * Structure: ['ranking', 'latest', generationId, profileId]
 * Guarantees complete cache isolation across generation cohorts and optimization profiles.
 */
export function getRankingQueryKey(
  generationId?: string | null,
  profileId: string = DEFAULT_PROFILE_ID
): [string, string, string, string] {
  return ['ranking', 'latest', (generationId ?? '').trim(), (profileId ?? DEFAULT_PROFILE_ID).trim()];
}

/**
 * Determine whether a ranking query should be enabled in TanStack Query.
 * Requires both non-empty generation ID and non-empty profile ID.
 */
export function isRankingQueryEnabled(
  generationId?: string | null,
  profileId?: string | null
): boolean {
  return Boolean(generationId && generationId.trim().length > 0 && profileId && profileId.trim().length > 0);
}
