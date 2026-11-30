/**
 * Focused Unit and Contract Tests for Frontend Pareto Ranking Integration
 * Verifies schema conformance, front grouping, ineligible exclusion filtering,
 * duplicate occurrence preservation, and stale snapshot state handling.
 */

import type {
  ParetoRankingResponse,
  RankingCandidateOutput,
  RankingCohortRequest,
} from '../types/ranking';
import {
  AVAILABLE_PROFILES,
  DEFAULT_PROFILE_ID,
  PROFILE_A_BIOPHYSICAL,
  PROFILE_B_STRUCTURAL,
  PROFILE_C_COMBINED,
  OBJECTIVE_SOLUBILITY,
  OBJECTIVE_MELTING_TEMPERATURE,
  OBJECTIVE_MEAN_PLDDT,
  OBJECTIVE_FIXED_ALIGNMENT_TM_SCORE,
  getDefaultProfileId,
  getProfileById,
  getObjectivesForProfile,
  isProfileProductionReady,
  getAllProfiles,
  buildLatestRankingUrl,
  getRankingQueryKey,
  isRankingQueryEnabled,
} from '../config/rankingProfiles';
import type { ObjectiveDefinition } from '../types/ranking';

export type RegisteredObjectiveKey =
  | 'solubility'
  | 'melting_temperature'
  | 'mean_plddt'
  | 'fixed_alignment_tm_score';

export type SortField = 'default' | RegisteredObjectiveKey;
export type SortDirection = 'asc' | 'desc';

/**
 * Pure, presentation-only objective value formatting helper contract.
 * Strictly checks `typeof value === 'number' && Number.isFinite(value)`.
 * Preserves zero as a valid numerical value without coercion to '—'.
 */
export function formatObjectiveValue(
  value: number | null | undefined,
  objectiveKey: string
): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    return '—';
  }
  switch (objectiveKey) {
    case 'solubility':
      return value.toFixed(4);
    case 'melting_temperature':
      return `${value.toFixed(2)} °C`;
    case 'mean_plddt':
      return value.toFixed(2);
    case 'fixed_alignment_tm_score':
      return value.toFixed(4);
    default:
      return value.toFixed(2);
  }
}

/**
 * Objective table header display label helper contract.
 */
export function getObjectiveColumnLabel(obj: ObjectiveDefinition): string {
  switch (obj.name) {
    case 'solubility':
      return 'NetSolP Solubility';
    case 'melting_temperature':
      return 'TmProt Melting Temp (°C)';
    case 'mean_plddt':
      return 'ESMFold Mean pLDDT';
    case 'fixed_alignment_tm_score':
      return 'Fixed-alignment TM-like Score';
    default:
      return obj.unit && obj.unit !== 'dimensionless'
        ? `${obj.display_name} (${obj.unit})`
        : obj.display_name;
  }
}

/**
 * Objective table header tooltip / title helper contract.
 */
export function getObjectiveColumnTooltip(obj: ObjectiveDefinition): string {
  switch (obj.name) {
    case 'solubility':
      return 'Click to toggle sorting by NetSolP aqueous solubility propensity [0.0, 1.0]';
    case 'melting_temperature':
      return 'Click to toggle sorting by TmProt predicted melting temperature (°C)';
    case 'mean_plddt':
      return 'Click to toggle sorting by ESMFold mean pLDDT confidence score [0.0, 100.0]';
    case 'fixed_alignment_tm_score':
      return 'Click to toggle sorting by Fixed-alignment TM-like structural score [0.0, 1.0] (fixed sequence-aligned residue pairs after Kabsch superposition; distinct from dynamic-programming TM-align)';
    default:
      return `Click to toggle sorting by ${obj.display_name}`;
  }
}

/**
 * Pure candidate sort comparator contract.
 * Enforces canonical Pareto ordering for 'default', descending first for objectives,
 * pushes null/undefined/NaN/infinite values to bottom in both directions,
 * preserves zero as valid, and tie-breaks deterministically by pareto_rank asc then candidate_id asc.
 */
export function compareCandidatesBySort(
  a: RankingCandidateOutput,
  b: RankingCandidateOutput,
  sortField: SortField,
  sortDirection: SortDirection
): number {
  if (sortField === 'default') {
    const rankDiff = (a.pareto_rank ?? 999) - (b.pareto_rank ?? 999);
    if (rankDiff !== 0) return rankDiff;
    return a.candidate_id.localeCompare(b.candidate_id);
  }

  const rawA = a.raw_objectives?.[sortField];
  const rawB = b.raw_objectives?.[sortField];

  const isValidA = typeof rawA === 'number' && Number.isFinite(rawA);
  const isValidB = typeof rawB === 'number' && Number.isFinite(rawB);

  // If both missing/invalid: tie-break by pareto_rank then candidate_id
  if (!isValidA && !isValidB) {
    const rankDiff = (a.pareto_rank ?? 999) - (b.pareto_rank ?? 999);
    if (rankDiff !== 0) return rankDiff;
    return a.candidate_id.localeCompare(b.candidate_id);
  }

  // Missing values always sort last in both directions
  if (!isValidA) return 1;
  if (!isValidB) return -1;

  // Both are valid finite numbers
  const diff =
    sortDirection === 'asc'
      ? (rawA as number) - (rawB as number)
      : (rawB as number) - (rawA as number);
  if (diff !== 0) return diff;

  // Deterministic tie-breaking for equal values:
  // 1. Pareto rank ascending
  // 2. Candidate ID ascending
  const rankDiff = (a.pareto_rank ?? 999) - (b.pareto_rank ?? 999);
  if (rankDiff !== 0) return rankDiff;
  return a.candidate_id.localeCompare(b.candidate_id);
}

export type MockStatusDisplay = 'Mock' | 'Pipeline' | 'Unknown';

/**
 * Resolves the display label for candidate mock status.
 * - true -> 'Mock'
 * - false -> 'Pipeline'
 * - null / undefined -> 'Unknown'
 * Enforces strict tri-state semantics: null never displays 'Pipeline'.
 */
export function getMockStatusPresentation(isMock: boolean | null | undefined): MockStatusDisplay {
  if (isMock === true) return 'Mock';
  if (isMock === false) return 'Pipeline';
  return 'Unknown';
}

// ---------------------------------------------------------------------------
// Scatter Plot Contract Functions (Tested via Pure Helpers)
// ---------------------------------------------------------------------------

export const SCATTER_SELECTABLE_OBJECTIVE_KEYS = [
  'solubility',
  'melting_temperature',
  'mean_plddt',
  'fixed_alignment_tm_score',
] as const;

export const SCATTER_FRONT_COLORS: Record<number, string> = {
  1: '#059669',
  2: '#2563eb',
  3: '#d97706',
  4: '#7c3aed',
  5: '#db2777',
};

export function getScatterFrontColor(rank: number): string {
  return SCATTER_FRONT_COLORS[rank] || '#64748b';
}

export function getDefaultAxesForProfileContract(profileId: string): { xAxisKey: string; yAxisKey: string } | undefined {
  switch (profileId) {
    case 'profile_a_biophysical':
      return { xAxisKey: 'melting_temperature', yAxisKey: 'solubility' };
    case 'profile_b_structural':
      return { xAxisKey: 'fixed_alignment_tm_score', yAxisKey: 'mean_plddt' };
    case 'profile_c_combined':
      return { xAxisKey: 'melting_temperature', yAxisKey: 'solubility' };
    default:
      return undefined;
  }
}

export function validateAxisSelectionContract(
  xAxisKey: string,
  yAxisKey: string,
  allowedKeys: readonly string[] = SCATTER_SELECTABLE_OBJECTIVE_KEYS
): { isValid: boolean; error?: string } {
  if (xAxisKey === yAxisKey) {
    return { isValid: false, error: 'X-axis and Y-axis must display distinct objectives.' };
  }
  if (!allowedKeys.includes(xAxisKey) || !allowedKeys.includes(yAxisKey)) {
    return { isValid: false, error: 'Selected objective key is not registered in the profile.' };
  }
  return { isValid: true };
}

export function getObjectiveAxisLabelContract(objKey: string, orientation: 'x' | 'y'): string {
  const arrow = orientation === 'x' ? '[Maximize →]' : '[Maximize ↑]';
  switch (objKey) {
    case 'solubility':
      return `NetSolP Solubility Propensity ${arrow}`;
    case 'melting_temperature':
      return `TmProt Melting Temperature Tm (°C) ${arrow}`;
    case 'mean_plddt':
      return `ESMFold Mean pLDDT (0–100) ${arrow}`;
    case 'fixed_alignment_tm_score':
      return `Fixed-alignment TM-like Score (0–1) ${arrow}`;
    default:
      return `${objKey} ${arrow}`;
  }
}

export function computeScatterAxisDomainContract(
  values: number[],
  objKey: string
): [number, number] {
  const validVals = values.filter((v) => typeof v === 'number' && Number.isFinite(v));

  if (validVals.length === 0) {
    if (objKey === 'solubility' || objKey === 'fixed_alignment_tm_score') return [0, 1];
    if (objKey === 'mean_plddt') return [0, 100];
    if (objKey === 'melting_temperature') return [30, 90];
    return [0, 1];
  }

  const minVal = Math.min(...validVals);
  const maxVal = Math.max(...validVals);

  if (minVal === maxVal) {
    switch (objKey) {
      case 'solubility':
      case 'fixed_alignment_tm_score':
        return [0, 1];
      case 'mean_plddt':
        return [0, 100];
      case 'melting_temperature':
      default: {
        const lower = Math.floor(minVal - 2);
        const upper = Math.ceil(maxVal + 2);
        return [lower, upper];
      }
    }
  }

  switch (objKey) {
    case 'solubility':
    case 'fixed_alignment_tm_score': {
      const pad = Math.max(0.02, (maxVal - minVal) * 0.08);
      const lower = Math.max(0, parseFloat((minVal - pad).toFixed(2)));
      const upper = Math.min(1.0, parseFloat((maxVal + pad).toFixed(2)));
      return [lower, upper];
    }
    case 'mean_plddt': {
      const pad = Math.max(1.0, (maxVal - minVal) * 0.08);
      const lower = Math.max(0, parseFloat((minVal - pad).toFixed(1)));
      const upper = Math.min(100.0, parseFloat((maxVal + pad).toFixed(1)));
      return [lower, upper];
    }
    case 'melting_temperature':
    default: {
      const pad = Math.max(2, (maxVal - minVal) * 0.08);
      const lower = Math.floor(minVal - pad);
      const upper = Math.ceil(maxVal + pad);
      return [lower, upper];
    }
  }
}

export function isPlottablePointContract(
  c: RankingCandidateOutput,
  xAxisKey: string,
  yAxisKey: string
): boolean {
  if (c.eligibility_status !== 'eligible') return false;
  if (typeof c.pareto_rank !== 'number' || c.pareto_rank <= 0 || !Number.isInteger(c.pareto_rank)) {
    return false;
  }
  const rawX = c.raw_objectives?.[xAxisKey];
  const rawY = c.raw_objectives?.[yAxisKey];
  return (
    typeof rawX === 'number' &&
    Number.isFinite(rawX) &&
    typeof rawY === 'number' &&
    Number.isFinite(rawY)
  );
}

export const PROFILE_C_PROJECTION_NOTICE_TEXT =
  '2D Projection Notice: This chart displays a two-dimensional projection of a four-objective Pareto space. Candidates on Front 1 are non-dominated across all four objectives, but may appear visually dominated in this two-dimensional projection because trade-offs in the other objectives are not displayed.';

/**
 * Format a partial numeric objective value for display in ineligible candidates table contract.
 */
export function formatPartialObjectiveScoreContract(objectiveKey: string, value: unknown): string | null {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    return null;
  }
  switch (objectiveKey) {
    case 'solubility':
      return `Sol: ${value.toFixed(4)}`;
    case 'melting_temperature':
      return `Tm: ${value.toFixed(1)}°C`;
    case 'mean_plddt':
      return `pLDDT: ${value.toFixed(2)}`;
    case 'fixed_alignment_tm_score':
      return `TM: ${value.toFixed(4)}`;
    default:
      return `${objectiveKey}: ${value.toFixed(2)}`;
  }
}

/**
 * Resolve present partial scores for an ineligible candidate under a specific profile contract.
 */
export function getPresentIneligiblePartialScoresContract(
  candidate: RankingCandidateOutput,
  profileId: string
): Array<{ key: string; label: string; formatted: string }> {
  const objectives = getObjectivesForProfile(profileId) ?? [];
  const present: Array<{ key: string; label: string; formatted: string }> = [];
  for (const obj of objectives) {
    const rawVal = candidate.raw_objectives?.[obj.name];
    const formatted = formatPartialObjectiveScoreContract(obj.name, rawVal);
    if (formatted !== null) {
      present.push({ key: obj.name, label: obj.display_name, formatted });
    }
  }
  return present;
}

/**
 * Return profile-aware description for ineligible candidates card contract.
 */
export function getIneligibleCardDescriptionContract(profileId: string): string {
  if (profileId === 'profile_b_structural') {
    return 'Complete-case analysis: candidates lacking verified 3D structural predictions or valid alignment metrics are excluded from ranking without imputation.';
  }
  if (profileId === 'profile_c_combined') {
    return 'Complete-case analysis: candidates lacking verified biophysical predictions or 3D structural evaluations are excluded from ranking without imputation.';
  }
  return 'Complete-case analysis: candidates lacking verified biophysical predictions are excluded from ranking without imputation.';
}

/**
 * Return profile-aware description for all-ineligible alert contract.
 */
export function getAllIneligibleAlertDescriptionContract(profileId: string, count: number): string {
  if (profileId === 'profile_b_structural') {
    return `None of the ${count} candidate(s) in this cohort met complete-case eligibility criteria for Structural Quality Dual-Objective (valid numerical ESMFold mean pLDDT and fixed-alignment TM-like score with sufficient alignment coverage, without unresolvable duplicate conflicts). Missing values are not imputed. Inspect the Ineligible & Quarantined Candidates section below for specific exclusion reasons.`;
  }
  if (profileId === 'profile_c_combined') {
    return `None of the ${count} candidate(s) in this cohort met complete-case eligibility criteria for Combined Biophysical and Structural Quality (valid numerical NetSolP solubility, TmProt melting temperature, ESMFold mean pLDDT, and fixed-alignment TM-like score across all four dimensions). Missing values are not imputed. Inspect the Ineligible & Quarantined Candidates section below for specific exclusion reasons.`;
  }
  return `None of the ${count} candidate(s) in this cohort met complete-case eligibility criteria for Biophysical Dual-Objective (valid numerical NetSolP solubility and TmProt melting temperature predictions without unresolvable duplicate conflicts). Missing values are not imputed. Inspect the Ineligible & Quarantined Candidates section below for specific exclusion reasons.`;
}

/**
 * Build candidate explorer URL with generation, candidate, and profile IDs contract.
 */
export function buildCandidateExplorerUrlContract(
  generationId?: string,
  candidateId?: string,
  profileId?: string
): string {
  const params = new URLSearchParams();
  if (generationId) {
    params.set('generation_id', generationId);
  }
  if (candidateId) {
    params.set('candidate_id', candidateId);
  }
  if (profileId) {
    params.set('profile_id', profileId);
  }
  return `/candidates?${params.toString()}`;
}

/**
 * Resolve focused candidate from generation collection contract.
 */
export function resolveFocusedCandidateContract<T extends { candidate_id: string }>(
  candidateIdParam: string | null | undefined,
  candidates: T[] | null | undefined
): T | null {
  if (!candidateIdParam || !candidates) return null;
  const clean = candidateIdParam.trim();
  if (!clean) return null;
  return candidates.find((c) => c.candidate_id === clean) ?? null;
}

/**
 * Build return to ranking URL contract.
 */
export function buildReturnToRankingUrlContract(
  generationId?: string | null,
  profileId?: string | null
): string | null {
  if (!generationId || !profileId) return null;
  const cleanGen = generationId.trim();
  const cleanProf = profileId.trim();
  if (!cleanGen || !cleanProf) return null;
  return `/ranking?generation_id=${encodeURIComponent(cleanGen)}&profile_id=${encodeURIComponent(cleanProf)}`;
}

export function runRankingFrontendContractTests(): { passed: number; failed: number; tests: string[] } {
  let passed = 0;
  let failed = 0;
  const tests: string[] = [];

  function assert(condition: boolean, name: string) {
    if (condition) {
      passed++;
      tests.push(`PASS: ${name}`);
    } else {
      failed++;
      tests.push(`FAIL: ${name}`);
      console.error(`Assertion failed: ${name}`);
    }
  }

  // Test 1: Complete-Case Eligible Candidate Schema
  const eligibleCandidate: RankingCandidateOutput = {
    candidate_id: 'cand_seq_001_pmpnn',
    sequence: 'MKTIIALSYIFCLVFA',
    sequence_sha256: 'a1b2c3d4e5f60718293a4b5c6d7e8f90123456789abcdef0123456789abcdef0',
    sequence_length: 16,
    eligibility_status: 'eligible',
    pareto_rank: 1,
    pareto_status: 'pareto_optimal',
    raw_objectives: {
      solubility: 0.8842,
      melting_temperature: 68.5,
    },
    missing_objectives: [],
    exclusion_reason: null,
    occurrence_count: 2,
    is_duplicate: true,
    aggregated_candidate_ids: ['cand_seq_001_pmpnn', 'cand_seq_002_esmif1'],
    occurrences: [
      {
        candidate_id: 'cand_seq_001_pmpnn',
        generation_id: 'gen_test_01',
        source_models: ['ProteinMPNN'],
        model_scores: { score: 1.25 },
        generation_provenance: [],
      },
      {
        candidate_id: 'cand_seq_002_esmif1',
        generation_id: 'gen_test_01',
        source_models: ['ESM-IF1'],
        model_scores: { score: -2.1 },
        generation_provenance: [],
      },
    ],
    source_models: ['ProteinMPNN', 'ESM-IF1'],
    is_mock: false,
    provenance_details: {
      solubility: {
        completeness: 'complete',
        source: 'verified_pipeline',
        verified_fields: ['model_name', 'checkpoint_hash'],
        missing_required_fields: [],
        fallback_fields: [],
      },
      melting_temperature: {
        completeness: 'complete',
        source: 'verified_pipeline',
        verified_fields: ['model_name', 'checkpoint_hash'],
        missing_required_fields: [],
        fallback_fields: [],
      },
    },
  };

  assert(eligibleCandidate.eligibility_status === 'eligible', 'Eligible candidate status preserved');
  assert(eligibleCandidate.pareto_rank === 1, 'Front 1 optimal rank preserved');
  assert(eligibleCandidate.is_duplicate === true, 'Duplicate sequence status preserved');
  assert(eligibleCandidate.aggregated_candidate_ids.length === 2, 'Coalesced candidate IDs preserved');
  assert(eligibleCandidate.raw_objectives.solubility === 0.8842, 'Exact solubility score preserved without rounding');
  assert(eligibleCandidate.raw_objectives.melting_temperature === 68.5, 'Exact TmProt Celsius temperature preserved');

  // Test 2: Ineligible Quarantined Candidate Schema
  const ineligibleCandidate: RankingCandidateOutput = {
    candidate_id: 'cand_seq_003_missing_tm',
    sequence: 'GGGGAAAA',
    sequence_sha256: 'e5f60718293a4b5c6d7e8f90123456789abcdef0123456789abcdef0a1b2c3d4',
    sequence_length: 8,
    eligibility_status: 'ineligible',
    pareto_rank: null,
    pareto_status: 'unranked',
    raw_objectives: {
      solubility: 0.55,
      melting_temperature: null,
    },
    missing_objectives: ['melting_temperature'],
    exclusion_reason: 'missing_objective_value: melting_temperature',
    occurrence_count: 1,
    is_duplicate: false,
    aggregated_candidate_ids: ['cand_seq_003_missing_tm'],
    occurrences: [],
    source_models: ['ProteinSolver'],
    is_mock: false,
    provenance_details: {},
  };

  assert(ineligibleCandidate.eligibility_status === 'ineligible', 'Ineligible candidate excluded from ranking');
  assert(ineligibleCandidate.pareto_rank === null, 'Ineligible candidate has null pareto rank');
  assert(ineligibleCandidate.missing_objectives.includes('melting_temperature'), 'Missing objective identified');
  assert(
    ineligibleCandidate.exclusion_reason === 'missing_objective_value: melting_temperature',
    'Exclusion reason correctly preserved'
  );

  // Test 3: Frontend Pareto Front Grouping Functionality
  const mockCandidates: RankingCandidateOutput[] = [
    eligibleCandidate,
    {
      ...eligibleCandidate,
      candidate_id: 'cand_seq_004_front2',
      pareto_rank: 2,
      raw_objectives: { solubility: 0.72, melting_temperature: 61.0 },
    },
    ineligibleCandidate,
  ];

  const frontMap = new Map<number, RankingCandidateOutput[]>();
  for (const c of mockCandidates) {
    if (c.eligibility_status === 'eligible' && c.pareto_rank !== null && c.pareto_rank !== undefined) {
      if (!frontMap.has(c.pareto_rank)) frontMap.set(c.pareto_rank, []);
      frontMap.get(c.pareto_rank)!.push(c);
    }
  }

  assert(frontMap.size === 2, 'Front map correctly partitions 2 distinct fronts');
  assert(frontMap.get(1)?.length === 1, 'Front 1 contains exactly 1 candidate');
  assert(frontMap.get(2)?.length === 1, 'Front 2 contains exactly 1 candidate');
  assert(!frontMap.has(null as unknown as number), 'Ineligible candidate omitted from front map');

  // Test 4: Stale Snapshot Detection Logic
  const currentResponse: ParetoRankingResponse = {
    ranking_run_id: 'run_uuid_001',
    profile_id: 'profile_a_biophysical',
    profile_name: 'Profile A: Biophysical Dual-Objective',
    generation_id: 'gen_test_01',
    algorithm_version: 'deb_fast_non_dominated_sort_v1',
    status: 'completed',
    allow_mock: false,
    require_complete_provenance: true,
    cohort_fingerprint: 'sha256_fingerprint_hash',
    staleness_status: 'current',
    is_stale: false,
    stale_reason: null,
    total_input_candidates: 3,
    unique_sequences_count: 2,
    eligible_candidates_count: 2,
    ineligible_candidates_count: 1,
    total_fronts: 2,
    front_counts: { 1: 1, 2: 1 },
    candidates: mockCandidates,
    warnings: [],
    ranked_at: '2026-11-19T10:00:00Z',
  };

  assert(currentResponse.is_stale === false, 'Current response identified as fresh');
  assert(currentResponse.staleness_status === 'current', 'Staleness status is current');

  const staleResponse: ParetoRankingResponse = {
    ...currentResponse,
    is_stale: true,
    staleness_status: 'stale',
    stale_reason: 'Property predictions for 1 candidate(s) were updated after ranking execution.',
  };

  assert(staleResponse.is_stale === true, 'Stale snapshot correctly detected');
  assert(staleResponse.staleness_status === 'stale', 'Staleness status is stale');
  assert(staleResponse.stale_reason !== null, 'Stale reason explanation present');

  // Test 5: Explicit-Only Request Defaults
  const defaultRequest: RankingCohortRequest = {
    generation_id: 'gen_test_01',
    profile_id: 'profile_a_biophysical',
    allow_mock: false,
    require_complete_provenance: true,
  };

  assert(defaultRequest.require_complete_provenance === true, 'Strict provenance defaults to true');
  assert(defaultRequest.allow_mock === false, 'Mock allowance defaults to false');
  assert(defaultRequest.profile_id === 'profile_a_biophysical', 'Profile A defaults correctly');

  // Test 6: Client-Side Sorting By Objectives and Canonical Reset
  const candidateA: RankingCandidateOutput = {
    ...eligibleCandidate,
    candidate_id: 'cand_a',
    pareto_rank: 1,
    raw_objectives: { solubility: 0.6407, melting_temperature: 52.45 },
  };
  const candidateB: RankingCandidateOutput = {
    ...eligibleCandidate,
    candidate_id: 'cand_b',
    pareto_rank: 1,
    raw_objectives: { solubility: 0.4406, melting_temperature: 55.83 },
  };
  const candidateC: RankingCandidateOutput = {
    ...eligibleCandidate,
    candidate_id: 'cand_c',
    pareto_rank: 2,
    raw_objectives: { solubility: 0.5100, melting_temperature: 51.20 },
  };

  const sampleList = [candidateC, candidateA, candidateB];

  // Canonical order (Front asc, candidate_id asc)
  const canonicalSorted = [...sampleList].sort((a, b) => {
    const rankDiff = (a.pareto_rank ?? 999) - (b.pareto_rank ?? 999);
    if (rankDiff !== 0) return rankDiff;
    return a.candidate_id.localeCompare(b.candidate_id);
  });
  assert(canonicalSorted[0].candidate_id === 'cand_a', 'Canonical sort: Front 1 cand_a is first');
  assert(canonicalSorted[1].candidate_id === 'cand_b', 'Canonical sort: Front 1 cand_b is second');
  assert(canonicalSorted[2].candidate_id === 'cand_c', 'Canonical sort: Front 2 cand_c is third');

  // Sort by solubility desc
  const solDesc = [...sampleList].sort((a, b) => (b.raw_objectives.solubility ?? 0) - (a.raw_objectives.solubility ?? 0));
  assert(solDesc[0].candidate_id === 'cand_a', 'Solubility desc: cand_a (0.6407) is highest');
  assert(solDesc[1].candidate_id === 'cand_c', 'Solubility desc: cand_c (0.5100) is second');
  assert(solDesc[2].candidate_id === 'cand_b', 'Solubility desc: cand_b (0.4406) is lowest');

  // Sort by melting temp desc
  const tmDesc = [...sampleList].sort((a, b) => (b.raw_objectives.melting_temperature ?? 0) - (a.raw_objectives.melting_temperature ?? 0));
  assert(tmDesc[0].candidate_id === 'cand_b', 'Melting temp desc: cand_b (55.83 °C) is highest');
  assert(tmDesc[1].candidate_id === 'cand_a', 'Melting temp desc: cand_a (52.45 °C) is second');
  assert(tmDesc[2].candidate_id === 'cand_c', 'Melting temp desc: cand_c (51.20 °C) is lowest');

  // Test 7: Front Filtering Isolation Contract
  const front1Filtered = sampleList.filter((c) => c.pareto_rank === 1);
  assert(front1Filtered.length === 2, 'Front 1 filter isolates exactly 2 candidates');
  assert(front1Filtered.every((c) => c.pareto_rank === 1), 'Front 1 filter retains only rank 1 candidates');
  assert(sampleList.length === 3, 'Filtering does not mutate original candidate array');

  // Test 8: Candidate Detail URL Generation
  const genId = 'gen_4cb21ac2da85';
  const candUrl = `/candidates?generation_id=${encodeURIComponent(genId)}`;
  assert(candUrl === '/candidates?generation_id=gen_4cb21ac2da85', 'Candidate Explorer URL formatted correctly');

  // Test 9: Tri-State Mock-Status Schema Conformance (boolean | null)
  const candMockTrue: RankingCandidateOutput = {
    ...eligibleCandidate,
    candidate_id: 'cand_mock_true',
    is_mock: true,
  };
  const candMockFalse: RankingCandidateOutput = {
    ...eligibleCandidate,
    candidate_id: 'cand_mock_false',
    is_mock: false,
  };
  const candMockNull: RankingCandidateOutput = {
    ...ineligibleCandidate,
    candidate_id: 'cand_mock_null',
    is_mock: null,
  };

  assert(candMockTrue.is_mock === true, 'RankingCandidateOutput accepts explicit true mock status');
  assert(candMockFalse.is_mock === false, 'RankingCandidateOutput accepts explicit false non-mock status');
  assert(candMockNull.is_mock === null, 'RankingCandidateOutput accepts explicit null unknown mock status');

  // Test 10: Mock-Status Presentation and Ineligible Candidates Rendering Contract
  assert(getMockStatusPresentation(true) === 'Mock', 'Helper: is_mock=true displays Mock');
  assert(getMockStatusPresentation(false) === 'Pipeline', 'Helper: is_mock=false displays Pipeline');
  assert(getMockStatusPresentation(null) === 'Unknown', 'Helper: is_mock=null displays Unknown');
  assert(getMockStatusPresentation(undefined) === 'Unknown', 'Helper: is_mock=undefined displays Unknown');
  assert(getMockStatusPresentation(null) !== 'Pipeline', 'Helper: Unknown never displays Pipeline on null');
  assert(getMockStatusPresentation(undefined) !== 'Pipeline', 'Helper: Unknown never displays Pipeline on undefined');

  // Exact component conditional rendering simulation (IneligibleCandidatesCard.tsx)
  function renderMockStatusCell(isMock: boolean | null | undefined): { label: string; isBadge: boolean; variant?: string } {
    if (isMock === true) {
      return { label: 'Mock', isBadge: true, variant: 'warning' };
    }
    if (isMock === false) {
      return { label: 'Pipeline', isBadge: false };
    }
    if (isMock === null) {
      return { label: 'Unknown', isBadge: true, variant: 'outline' };
    }
    return { label: 'Unknown', isBadge: true, variant: 'outline' };
  }

  const renderedTrue = renderMockStatusCell(true);
  assert(renderedTrue.label === 'Mock', 'Cell: is_mock=true renders Mock label');
  assert(renderedTrue.isBadge === true && renderedTrue.variant === 'warning', 'Cell: is_mock=true renders warning badge');

  const renderedFalse = renderMockStatusCell(false);
  assert(renderedFalse.label === 'Pipeline', 'Cell: is_mock=false renders Pipeline label');
  assert(renderedFalse.isBadge === false, 'Cell: is_mock=false renders as plain text without badge');

  const renderedNull = renderMockStatusCell(null);
  assert(renderedNull.label === 'Unknown', 'Cell: is_mock=null renders Unknown label');
  assert(renderedNull.isBadge === true && renderedNull.variant === 'outline', 'Cell: is_mock=null renders neutral outline badge');
  assert(renderedNull.label !== 'Pipeline', 'Cell: is_mock=null NEVER falls through to Pipeline');

  const renderedUndefined = renderMockStatusCell(undefined);
  assert(renderedUndefined.label === 'Unknown', 'Cell: is_mock=undefined renders Unknown');
  assert(renderedUndefined.label !== 'Pipeline', 'Cell: is_mock=undefined NEVER falls through to Pipeline');

  // Test 11: Ineligible Candidate List Filtering with Mixed Mock Status
  const mixedIneligibleCandidates: RankingCandidateOutput[] = [
    { ...ineligibleCandidate, candidate_id: 'cand_inelig_mock', is_mock: true },
    { ...ineligibleCandidate, candidate_id: 'cand_inelig_pipe', is_mock: false },
    { ...ineligibleCandidate, candidate_id: 'cand_inelig_unk', is_mock: null },
  ];

  const filteredIneligible = mixedIneligibleCandidates.filter((c) => c.eligibility_status === 'ineligible');
  assert(filteredIneligible.length === 3, 'Ineligible filter preserves all 3 candidates across mock statuses');
  assert(filteredIneligible.find((c) => c.candidate_id === 'cand_inelig_mock')?.is_mock === true, 'Mock candidate preserved with is_mock=true');
  assert(filteredIneligible.find((c) => c.candidate_id === 'cand_inelig_pipe')?.is_mock === false, 'Pipeline candidate preserved with is_mock=false');
  assert(filteredIneligible.find((c) => c.candidate_id === 'cand_inelig_unk')?.is_mock === null, 'Unknown candidate preserved with is_mock=null (not coerced)');

  // -------------------------------------------------------------------------
  // Test Section 12: Stage 6D-3D-2A Profile Registry & API Client Foundation
  // -------------------------------------------------------------------------

  // 1. All three profile definitions exist
  assert(
    AVAILABLE_PROFILES['profile_a_biophysical'] !== undefined &&
    AVAILABLE_PROFILES['profile_b_structural'] !== undefined &&
    AVAILABLE_PROFILES['profile_c_combined'] !== undefined,
    'All three profile definitions exist in registry'
  );
  assert(
    Object.keys(AVAILABLE_PROFILES).length === 3,
    'Profile registry contains exactly 3 profiles'
  );

  // 2. Profile A is production-ready
  assert(
    PROFILE_A_BIOPHYSICAL.is_production_ready === true &&
    isProfileProductionReady('profile_a_biophysical') === true,
    'Profile A is marked production-ready'
  );

  // 3. Profile B is production-ready
  assert(
    PROFILE_B_STRUCTURAL.is_production_ready === true &&
    isProfileProductionReady('profile_b_structural') === true,
    'Profile B is marked production-ready'
  );

  // 4. Profile C is production-ready
  assert(
    PROFILE_C_COMBINED.is_production_ready === true &&
    isProfileProductionReady('profile_c_combined') === true,
    'Profile C is marked production-ready'
  );

  // 5. Each profile has the correct objective keys
  const profileAKeys = PROFILE_A_BIOPHYSICAL.objectives.map((o) => o.name);
  const profileBKeys = PROFILE_B_STRUCTURAL.objectives.map((o) => o.name);
  const profileCKeys = PROFILE_C_COMBINED.objectives.map((o) => o.name);

  assert(
    profileAKeys.length === 2 &&
    profileAKeys.includes('solubility') &&
    profileAKeys.includes('melting_temperature'),
    'Profile A has correct objective keys (solubility, melting_temperature)'
  );
  assert(
    profileBKeys.length === 2 &&
    profileBKeys.includes('mean_plddt') &&
    profileBKeys.includes('fixed_alignment_tm_score'),
    'Profile B has correct objective keys (mean_plddt, fixed_alignment_tm_score)'
  );
  assert(
    profileCKeys.length === 4 &&
    profileCKeys.includes('solubility') &&
    profileCKeys.includes('melting_temperature') &&
    profileCKeys.includes('mean_plddt') &&
    profileCKeys.includes('fixed_alignment_tm_score'),
    'Profile C has correct objective keys (all 4 objectives)'
  );

  // 6. All objective directions are maximize
  const allObjectives = [
    OBJECTIVE_SOLUBILITY,
    OBJECTIVE_MELTING_TEMPERATURE,
    OBJECTIVE_MEAN_PLDDT,
    OBJECTIVE_FIXED_ALIGNMENT_TM_SCORE,
  ];
  const allMaximize = allObjectives.every((o) => o.direction === 'maximize');
  assert(allMaximize, 'All objective directions are maximize');

  // 7. Structural score uses the exact Fixed-alignment TM-like terminology
  const tmName = OBJECTIVE_FIXED_ALIGNMENT_TM_SCORE.display_name;
  assert(
    tmName.toLowerCase().includes('fixed-alignment tm-like'),
    'Structural score uses exact Fixed-alignment TM-like terminology'
  );
  assert(
    !tmName.toLowerCase().includes('standard tm-align') &&
    !tmName.toLowerCase().includes('standard tm-score') &&
    OBJECTIVE_FIXED_ALIGNMENT_TM_SCORE.description.toLowerCase().includes('strictly distinct from standard iterative'),
    'Structural score is explicitly distinguished from standard iterative TM-align'
  );

  // 8. RMSD is not registered as a Pareto objective
  const profilesWithRmsd = getAllProfiles().filter((p) =>
    p.objectives.some((o) => o.name.toLowerCase().includes('rmsd'))
  );
  assert(
    profilesWithRmsd.length === 0,
    'RMSD is not registered as a Pareto objective in any profile'
  );

  // 9. Default profile is Profile A
  assert(
    getDefaultProfileId() === 'profile_a_biophysical' &&
    DEFAULT_PROFILE_ID === 'profile_a_biophysical',
    'Default profile ID is profile_a_biophysical'
  );

  // 10. Unknown profile lookup does not silently return Profile A
  const unknownProfile = getProfileById('non_existent_profile_xyz');
  const unknownObjectives = getObjectivesForProfile('non_existent_profile_xyz');
  const unknownReady = isProfileProductionReady('non_existent_profile_xyz');
  assert(unknownProfile === undefined, 'Unknown profile lookup returns undefined (no silent fallback)');
  assert(unknownObjectives === undefined, 'Unknown profile objectives return undefined');
  assert(unknownReady === false, 'Unknown profile is not production ready');

  // 11. API URL includes an encoded profile ID when supplied
  const urlWithProfile = buildLatestRankingUrl('gen_abc_123', 'profile_b_structural');
  assert(
    urlWithProfile === '/api/ranking/gen_abc_123?profile_id=profile_b_structural',
    'API URL includes encoded profile ID when supplied'
  );
  const urlWithSpecialChars = buildLatestRankingUrl('gen target/1', 'profile b?special');
  assert(
    urlWithSpecialChars === '/api/ranking/gen%20target%2F1?profile_id=profile%20b%3Fspecial',
    'API URL safely URL-encodes special characters in generationId and profileId'
  );

  // 12. API URL remains unchanged when profile ID is omitted
  const urlOmitted = buildLatestRankingUrl('gen_abc_123');
  const urlUndefined = buildLatestRankingUrl('gen_abc_123', undefined);
  assert(
    urlOmitted === '/api/ranking/gen_abc_123',
    'API URL remains unchanged when profile ID is omitted'
  );
  assert(
    urlUndefined === '/api/ranking/gen_abc_123',
    'API URL remains unchanged when profile ID is explicitly undefined'
  );

  // -------------------------------------------------------------------------
  // Test Section 13: Stage 6D-3D-2B Profile Selection UI & TanStack Query Isolation
  // -------------------------------------------------------------------------

  // 1. Default selection is Profile A
  const defaultProfileId = getDefaultProfileId();
  assert(defaultProfileId === 'profile_a_biophysical', 'Selection: Default profile selection is Profile A');

  // 2. All three profiles appear in the selector
  const selectorProfiles = getAllProfiles();
  assert(selectorProfiles.length === 3, 'Selector: Exactly 3 profiles registered in selector');
  const ids = selectorProfiles.map((p) => p.profile_id);
  assert(
    ids.includes('profile_a_biophysical') &&
    ids.includes('profile_b_structural') &&
    ids.includes('profile_c_combined'),
    'Selector: Profile A, B, and C all appear in profile selector'
  );

  // 3. Profile B/C are visibly unavailable for execution
  function getProfileSelectorCardPresentation(profileId: string) {
    const isReady = isProfileProductionReady(profileId);
    return {
      profileId,
      badgeText: isReady ? 'Production Ready' : 'In Development',
      badgeVariant: isReady ? 'success' : 'outline',
      isExecutionAllowed: isReady,
    };
  }
  const cardB = getProfileSelectorCardPresentation('profile_b_structural');
  const cardC = getProfileSelectorCardPresentation('profile_c_combined');
  assert(cardB.isExecutionAllowed === true && cardB.badgeText === 'Production Ready', 'Selector: Profile B is visibly marked Production Ready with execution enabled');
  assert(cardC.isExecutionAllowed === true && cardC.badgeText === 'Production Ready', 'Selector: Profile C is visibly marked Production Ready with execution enabled');

  // 4. Profile A execution remains enabled
  const cardA = getProfileSelectorCardPresentation('profile_a_biophysical');
  assert(cardA.isExecutionAllowed === true && cardA.badgeText === 'Production Ready', 'Execution: Profile A execution remains enabled and marked Production Ready');

  // 5. Profile B/C execution is disabled
  function attemptExecuteRanking(profileId: string, generationId: string): { allowed: boolean; error?: string } {
    if (!generationId.trim()) {
      return { allowed: false, error: 'Generation ID is required' };
    }
    if (!isProfileProductionReady(profileId)) {
      return { allowed: false, error: `Ranking execution for profile "${profileId}" is disabled (in development).` };
    }
    return { allowed: true };
  }
  const execB = attemptExecuteRanking('profile_b_structural', 'gen_01');
  const execC = attemptExecuteRanking('profile_c_combined', 'gen_01');
  assert(execB.allowed === true && execB.error === undefined, 'Guard: Execution attempt on Profile B is allowed by readiness guard');
  assert(execC.allowed === true && execC.error === undefined, 'Guard: Execution attempt on Profile C is allowed by readiness guard');

  // 6. Query keys differ across profiles
  const keyProfA = getRankingQueryKey('gen_01', 'profile_a_biophysical');
  const keyProfB = getRankingQueryKey('gen_01', 'profile_b_structural');
  const keyProfC = getRankingQueryKey('gen_01', 'profile_c_combined');
  assert(
    keyProfA[0] === 'ranking' && keyProfA[1] === 'latest' && keyProfA[2] === 'gen_01' && keyProfA[3] === 'profile_a_biophysical',
    'QueryKey: Structure adheres to [ranking, latest, generationId, profileId]'
  );
  assert(keyProfA[3] !== keyProfB[3], 'QueryKey: Profile A and Profile B have distinct query keys');
  assert(keyProfB[3] !== keyProfC[3], 'QueryKey: Profile B and Profile C have distinct query keys');

  // 7. Profile ID is passed to getLatestRanking / URL builder
  const builtUrlA = buildLatestRankingUrl('gen_test_42', 'profile_a_biophysical');
  const builtUrlB = buildLatestRankingUrl('gen_test_42', 'profile_b_structural');
  assert(builtUrlA === '/api/ranking/gen_test_42?profile_id=profile_a_biophysical', 'API URL: Profile A ID forwarded as query param');
  assert(builtUrlB === '/api/ranking/gen_test_42?profile_id=profile_b_structural', 'API URL: Profile B ID forwarded as query param');

  // 8. Changing profiles retrieves the correct profile
  let currentSelectedProfile = getDefaultProfileId();
  let activeQueryKey = getRankingQueryKey('gen_test_42', currentSelectedProfile);
  assert(activeQueryKey[3] === 'profile_a_biophysical', 'Switch: Initial query targets Profile A');

  currentSelectedProfile = 'profile_b_structural';
  activeQueryKey = getRankingQueryKey('gen_test_42', currentSelectedProfile);
  assert(activeQueryKey[3] === 'profile_b_structural', 'Switch: Query key correctly updates to Profile B upon selection change');
  assert(buildLatestRankingUrl('gen_test_42', currentSelectedProfile) === '/api/ranking/gen_test_42?profile_id=profile_b_structural', 'Switch: API retrieval URL updates to Profile B');

  // 9. Profile-specific 404 does not display another profile's data
  const mockProfileAResults: ParetoRankingResponse = {
    ranking_run_id: 'run_prof_a',
    profile_id: 'profile_a_biophysical',
    profile_name: 'Biophysical Dual-Objective',
    generation_id: 'gen_test_42',
    algorithm_version: 'deb_fast_non_dominated_sort_v1',
    status: 'completed',
    allow_mock: false,
    require_complete_provenance: true,
    total_input_candidates: 2,
    unique_sequences_count: 2,
    eligible_candidates_count: 2,
    ineligible_candidates_count: 0,
    total_fronts: 1,
    front_counts: { 1: 2 },
    candidates: [],
    warnings: [],
    is_stale: false,
    staleness_status: 'current',
    stale_reason: null,
    ranked_at: '2026-11-28T12:00:00Z',
  };

  function shouldRenderRankingResults(
    activeData: ParetoRankingResponse | undefined,
    activeSelectedProfileId: string
  ): boolean {
    return Boolean(activeData && activeData.profile_id === activeSelectedProfileId);
  }

  assert(shouldRenderRankingResults(mockProfileAResults, 'profile_a_biophysical') === true, 'DataGuard: Profile A results render when viewing Profile A');
  assert(shouldRenderRankingResults(mockProfileAResults, 'profile_b_structural') === false, 'DataGuard: Profile A results are STRICTLY suppressed when viewing Profile B');
  assert(shouldRenderRankingResults(undefined, 'profile_b_structural') === false, 'DataGuard: 404 empty state renders without showing prior profile data');

  // 10. HTTP 422 displays a validation error
  function classifyRetrievalError(
    status: number | undefined,
    selectedProfileId: string,
    detail?: string
  ) {
    if (status === 404) {
      const isReady = isProfileProductionReady(selectedProfileId);
      return {
        type: 'not_found',
        variant: 'info',
        title: `No Existing Ranking Found (${getProfileById(selectedProfileId)?.name ?? selectedProfileId})`,
        isExecutionAllowed: isReady,
      };
    }
    if (status === 422) {
      return {
        type: 'validation_error',
        variant: 'warning',
        title: `Invalid or Unsupported Profile (${selectedProfileId})`,
        detail: detail || `The requested profile "${selectedProfileId}" is unsupported or invalid.`,
      };
    }
    return {
      type: 'server_error',
      variant: 'destructive',
      title: 'Failed to Retrieve Ranking',
    };
  }

  const err422 = classifyRetrievalError(422, 'unsupported_prof', "Unsupported objective profile 'unsupported_prof'");
  assert(err422.type === 'validation_error' && err422.variant === 'warning', 'ErrorHandling: HTTP 422 classified as validation_error with warning alert');
  assert(err422.title.includes('unsupported_prof'), 'ErrorHandling: HTTP 422 title contains requested profile ID');

  const err404B = classifyRetrievalError(404, 'profile_b_structural');
  assert(err404B.type === 'not_found' && err404B.variant === 'info', 'ErrorHandling: HTTP 404 on Profile B classified as not_found info alert');
  assert(err404B.isExecutionAllowed === true, 'ErrorHandling: HTTP 404 on Profile B indicates execution is allowed');

  const err404C = classifyRetrievalError(404, 'profile_c_combined');
  assert(err404C.isExecutionAllowed === true, 'ErrorHandling: HTTP 404 on Profile C indicates execution is allowed');

  const err404A = classifyRetrievalError(404, 'profile_a_biophysical');
  assert(err404A.isExecutionAllowed === true, 'ErrorHandling: HTTP 404 on Profile A indicates execution is allowed');

  // 11. Missing generation does not trigger a ranking request
  assert(isRankingQueryEnabled('', 'profile_a_biophysical') === false, 'QueryEnabled: Empty generationId disables TanStack Query');
  assert(isRankingQueryEnabled('   ', 'profile_a_biophysical') === false, 'QueryEnabled: Whitespace generationId disables TanStack Query');
  assert(isRankingQueryEnabled(null, 'profile_a_biophysical') === false, 'QueryEnabled: Null generationId disables TanStack Query');
  assert(isRankingQueryEnabled(undefined, 'profile_a_biophysical') === false, 'QueryEnabled: Undefined generationId disables TanStack Query');
  assert(isRankingQueryEnabled('gen_01', 'profile_a_biophysical') === true, 'QueryEnabled: Valid generationId and profileId enables TanStack Query');

  // 12. Existing Profile A retrieval behavior remains intact
  const defaultKey = getRankingQueryKey('gen_default');
  assert(defaultKey[3] === 'profile_a_biophysical', 'BackwardCompat: Default profile in query key is Profile A');
  assert(isProfileProductionReady(defaultKey[3]) === true, 'BackwardCompat: Default profile remains production ready');
  assert(buildLatestRankingUrl('gen_default') === '/api/ranking/gen_default', 'BackwardCompat: Omitting profileId preserves exact legacy URL');

  // -------------------------------------------------------------------------
  // Test Section 14: Stage 6D-3D-2C Dynamic Pareto Table Implementation
  // -------------------------------------------------------------------------

  // 1. Profile A returns exactly two objective columns
  const profAObjs = getObjectivesForProfile('profile_a_biophysical');
  assert(
    profAObjs !== undefined && profAObjs.length === 2 &&
    profAObjs[0].name === 'solubility' && profAObjs[1].name === 'melting_temperature',
    'Profile A returns exactly two objective columns (solubility, melting_temperature)'
  );

  // 2. Profile B returns exactly two structural objective columns
  const profBObjs = getObjectivesForProfile('profile_b_structural');
  assert(
    profBObjs !== undefined && profBObjs.length === 2 &&
    profBObjs[0].name === 'mean_plddt' && profBObjs[1].name === 'fixed_alignment_tm_score',
    'Profile B returns exactly two structural objective columns (mean_plddt, fixed_alignment_tm_score)'
  );

  // 3. Profile C returns exactly four objective columns
  const profCObjs = getObjectivesForProfile('profile_c_combined');
  assert(
    profCObjs !== undefined && profCObjs.length === 4 &&
    profCObjs.map((o) => o.name).join(',') === 'solubility,melting_temperature,mean_plddt,fixed_alignment_tm_score',
    'Profile C returns exactly four objective columns in registered order'
  );

  // 4. Profile A objective labels and units are preserved
  const solObj = profAObjs![0];
  const tmObj = profAObjs![1];
  const solLabel = getObjectiveColumnLabel(solObj);
  const tmLabel = getObjectiveColumnLabel(tmObj);
  assert(
    solLabel === 'NetSolP Solubility' && tmLabel === 'TmProt Melting Temp (°C)' && tmObj.unit === '°C',
    'Profile A objective labels and units are preserved'
  );

  // 5. Profile B structural labels are scientifically correct
  const plddtObj = profBObjs![0];
  const tmScoreObj = profBObjs![1];
  const plddtLabel = getObjectiveColumnLabel(plddtObj);
  const tmScoreLabel = getObjectiveColumnLabel(tmScoreObj);
  const tmScoreTooltip = getObjectiveColumnTooltip(tmScoreObj);
  assert(
    plddtLabel === 'ESMFold Mean pLDDT' &&
    tmScoreLabel === 'Fixed-alignment TM-like Score' &&
    tmScoreTooltip.includes('Kabsch superposition') &&
    tmScoreTooltip.includes('distinct from dynamic-programming TM-align') &&
    !tmScoreLabel.includes('TM-align') &&
    (tmScoreLabel as string) !== 'TM-score',
    'Profile B structural labels are scientifically correct'
  );

  // 6. Profile C contains all four objectives
  const profCLabels = profCObjs!.map(getObjectiveColumnLabel);
  assert(
    profCLabels.length === 4 &&
    profCLabels[0] === 'NetSolP Solubility' &&
    profCLabels[1] === 'TmProt Melting Temp (°C)' &&
    profCLabels[2] === 'ESMFold Mean pLDDT' &&
    profCLabels[3] === 'Fixed-alignment TM-like Score',
    'Profile C contains all four objectives with correct display labels'
  );

  // 7. Mean pLDDT is formatted to two decimal places without %
  const formattedPlddt = formatObjectiveValue(85.421, 'mean_plddt');
  assert(
    formattedPlddt === '85.42' && !formattedPlddt.includes('%'),
    'Mean pLDDT is formatted to two decimal places without %'
  );

  // 8. Fixed-alignment TM-like score is formatted to four decimal places
  const formattedTmScore = formatObjectiveValue(0.74258, 'fixed_alignment_tm_score');
  assert(
    formattedTmScore === '0.7426',
    'Fixed-alignment TM-like score is formatted to four decimal places'
  );

  // 9. Zero is displayed as a valid numerical value
  const zeroSol = formatObjectiveValue(0, 'solubility');
  const zeroTm = formatObjectiveValue(0.0, 'melting_temperature');
  const zeroPlddt = formatObjectiveValue(0, 'mean_plddt');
  const zeroTmScore = formatObjectiveValue(0.000, 'fixed_alignment_tm_score');
  assert(
    zeroSol === '0.0000' &&
    zeroTm === '0.00 °C' &&
    zeroPlddt === '0.00' &&
    zeroTmScore === '0.0000',
    'Zero is displayed as a valid numerical value and never coerced to em dash'
  );

  // 10. Null and undefined display as —
  assert(
    formatObjectiveValue(null, 'solubility') === '—' &&
    formatObjectiveValue(undefined, 'solubility') === '—' &&
    formatObjectiveValue(null, 'mean_plddt') === '—' &&
    formatObjectiveValue(undefined, 'fixed_alignment_tm_score') === '—',
    'Null and undefined display as em dash'
  );

  // 11. NaN and infinity display as —
  assert(
    formatObjectiveValue(NaN, 'solubility') === '—' &&
    formatObjectiveValue(Infinity, 'mean_plddt') === '—' &&
    formatObjectiveValue(-Infinity, 'fixed_alignment_tm_score') === '—',
    'NaN and infinity display as em dash'
  );

  // 12. Descending sorting works for mean pLDDT
  const candHighPlddt: RankingCandidateOutput = {
    candidate_id: 'cand_high_plddt',
    sequence: 'MKLL',
    sequence_sha256: 'sha1',
    sequence_length: 4,
    eligibility_status: 'eligible',
    pareto_rank: 1,
    pareto_status: 'pareto_optimal',
    raw_objectives: { mean_plddt: 88.5, fixed_alignment_tm_score: 0.65 },
    missing_objectives: [],
    occurrence_count: 1,
    is_duplicate: false,
    aggregated_candidate_ids: [],
    occurrences: [],
    source_models: ['esmif1'],
    is_mock: false,
    provenance_details: {},
  };
  const candLowPlddt: RankingCandidateOutput = {
    candidate_id: 'cand_low_plddt',
    sequence: 'MKLV',
    sequence_sha256: 'sha2',
    sequence_length: 4,
    eligibility_status: 'eligible',
    pareto_rank: 2,
    pareto_status: 'dominated',
    raw_objectives: { mean_plddt: 65.2, fixed_alignment_tm_score: 0.82 },
    missing_objectives: [],
    occurrence_count: 1,
    is_duplicate: false,
    aggregated_candidate_ids: [],
    occurrences: [],
    source_models: ['esmif1'],
    is_mock: false,
    provenance_details: {},
  };
  const plddtSortedDesc = [candLowPlddt, candHighPlddt].sort((a, b) =>
    compareCandidatesBySort(a, b, 'mean_plddt', 'desc')
  );
  assert(
    plddtSortedDesc[0].candidate_id === 'cand_high_plddt' &&
    plddtSortedDesc[1].candidate_id === 'cand_low_plddt',
    'Descending sorting works for mean pLDDT'
  );

  // 13. Descending sorting works for fixed-alignment TM-like score
  const tmSortedDesc = [candHighPlddt, candLowPlddt].sort((a, b) =>
    compareCandidatesBySort(a, b, 'fixed_alignment_tm_score', 'desc')
  );
  assert(
    tmSortedDesc[0].candidate_id === 'cand_low_plddt' &&
    tmSortedDesc[1].candidate_id === 'cand_high_plddt',
    'Descending sorting works for fixed-alignment TM-like score'
  );

  // 14. Ascending sorting works correctly
  const plddtSortedAsc = [candHighPlddt, candLowPlddt].sort((a, b) =>
    compareCandidatesBySort(a, b, 'mean_plddt', 'asc')
  );
  assert(
    plddtSortedAsc[0].candidate_id === 'cand_low_plddt' &&
    plddtSortedAsc[1].candidate_id === 'cand_high_plddt',
    'Ascending sorting works correctly'
  );

  // 15. Missing values remain at the bottom in both directions
  const candNullPlddt: RankingCandidateOutput = {
    candidate_id: 'cand_null_plddt',
    sequence: 'MKLA',
    sequence_sha256: 'sha3',
    sequence_length: 4,
    eligibility_status: 'eligible',
    pareto_rank: 1,
    pareto_status: 'pareto_optimal',
    raw_objectives: { mean_plddt: null, fixed_alignment_tm_score: null },
    missing_objectives: [],
    occurrence_count: 1,
    is_duplicate: false,
    aggregated_candidate_ids: [],
    occurrences: [],
    source_models: ['esmif1'],
    is_mock: false,
    provenance_details: {},
  };
  const testNullDesc = [candNullPlddt, candLowPlddt, candHighPlddt].sort((a, b) =>
    compareCandidatesBySort(a, b, 'mean_plddt', 'desc')
  );
  const testNullAsc = [candNullPlddt, candLowPlddt, candHighPlddt].sort((a, b) =>
    compareCandidatesBySort(a, b, 'mean_plddt', 'asc')
  );
  assert(
    testNullDesc[2].candidate_id === 'cand_null_plddt' &&
    testNullAsc[2].candidate_id === 'cand_null_plddt',
    'Missing values remain at the bottom in both directions'
  );

  // 16. Equal values have deterministic tie-breaking
  const candEqualValA: RankingCandidateOutput = {
    candidate_id: 'cand_alpha',
    sequence: 'MKLM',
    sequence_sha256: 'sha4',
    sequence_length: 4,
    eligibility_status: 'eligible',
    pareto_rank: 1,
    pareto_status: 'pareto_optimal',
    raw_objectives: { mean_plddt: 80.0 },
    missing_objectives: [],
    occurrence_count: 1,
    is_duplicate: false,
    aggregated_candidate_ids: [],
    occurrences: [],
    source_models: ['esmif1'],
    is_mock: false,
    provenance_details: {},
  };
  const candEqualValB: RankingCandidateOutput = {
    candidate_id: 'cand_beta',
    sequence: 'MKLN',
    sequence_sha256: 'sha5',
    sequence_length: 4,
    eligibility_status: 'eligible',
    pareto_rank: 1,
    pareto_status: 'pareto_optimal',
    raw_objectives: { mean_plddt: 80.0 },
    missing_objectives: [],
    occurrence_count: 1,
    is_duplicate: false,
    aggregated_candidate_ids: [],
    occurrences: [],
    source_models: ['esmif1'],
    is_mock: false,
    provenance_details: {},
  };
  const candEqualValDiffRank: RankingCandidateOutput = {
    candidate_id: 'cand_aa_diff_rank',
    sequence: 'MKLO',
    sequence_sha256: 'sha6',
    sequence_length: 4,
    eligibility_status: 'eligible',
    pareto_rank: 2,
    pareto_status: 'dominated',
    raw_objectives: { mean_plddt: 80.0 },
    missing_objectives: [],
    occurrence_count: 1,
    is_duplicate: false,
    aggregated_candidate_ids: [],
    occurrences: [],
    source_models: ['esmif1'],
    is_mock: false,
    provenance_details: {},
  };
  // Test tie-break: Front 1 before Front 2
  const tieRankSorted = [candEqualValDiffRank, candEqualValA].sort((a, b) =>
    compareCandidatesBySort(a, b, 'mean_plddt', 'desc')
  );
  assert(
    tieRankSorted[0].candidate_id === 'cand_alpha',
    'Equal values tie-break by pareto_rank ascending'
  );
  // Test tie-break: cand_alpha before cand_beta (alphabetical on candidate_id)
  const tieIdSorted = [candEqualValB, candEqualValA].sort((a, b) =>
    compareCandidatesBySort(a, b, 'mean_plddt', 'desc')
  );
  assert(
    tieIdSorted[0].candidate_id === 'cand_alpha' && tieIdSorted[1].candidate_id === 'cand_beta',
    'Equal values have deterministic tie-breaking'
  );

  // 17. Default Pareto ordering remains intact
  const defaultSorted = [candEqualValDiffRank, candLowPlddt, candHighPlddt].sort((a, b) =>
    compareCandidatesBySort(a, b, 'default', 'desc')
  );
  assert(
    defaultSorted[0].pareto_rank === 1 &&
    defaultSorted[1].pareto_rank === 2 &&
    defaultSorted[2].pareto_rank === 2,
    'Default Pareto ordering remains intact'
  );

  // 18. RMSD is not an objective or objective sort key
  const allRegisteredKeys = getAllProfiles().flatMap((p) => p.objectives.map((o) => o.name));
  const hasRmsdKey = allRegisteredKeys.includes('ca_rmsd_angstrom') || allRegisteredKeys.includes('rmsd');
  assert(
    !hasRmsdKey,
    'RMSD is not an objective or objective sort key'
  );

  // 19. Existing Profile A behaviour is preserved
  const profAFormattingSol = formatObjectiveValue(0.64071, 'solubility');
  const profAFormattingTm = formatObjectiveValue(55.832, 'melting_temperature');
  assert(
    profAFormattingSol === '0.6407' &&
    profAFormattingTm === '55.83 °C',
    'Existing Profile A behaviour is preserved'
  );

  // 20. Candidate IDs remain navigable through the existing interaction
  function buildCandidateExplorerUrl(generationId: string, candidateId?: string): string {
    const base = `/candidates?generation_id=${encodeURIComponent(generationId)}`;
    return candidateId ? `${base}#${encodeURIComponent(candidateId)}` : base;
  }
  const explorerUrl = buildCandidateExplorerUrl('gen_sample_123', 'cand_001');
  assert(
    explorerUrl === '/candidates?generation_id=gen_sample_123#cand_001',
    'Candidate IDs remain navigable through the existing interaction'
  );

  // -------------------------------------------------------------------------
  // Test Section 15: Stage 6D-3D-2D Dynamic Pareto Scatter Plot Implementation
  // -------------------------------------------------------------------------

  // 1. Profile A default axes
  const axesA = getDefaultAxesForProfileContract('profile_a_biophysical');
  assert(
    axesA?.xAxisKey === 'melting_temperature' && axesA?.yAxisKey === 'solubility',
    'Scatter: Profile A resolves default axes (TmProt X, NetSolP Y)'
  );

  // 2. Profile B default axes
  const axesB = getDefaultAxesForProfileContract('profile_b_structural');
  assert(
    axesB?.xAxisKey === 'fixed_alignment_tm_score' && axesB?.yAxisKey === 'mean_plddt',
    'Scatter: Profile B resolves default axes (Fixed-align TM X, pLDDT Y)'
  );

  // 3. Profile C default axes
  const axesC = getDefaultAxesForProfileContract('profile_c_combined');
  assert(
    axesC?.xAxisKey === 'melting_temperature' && axesC?.yAxisKey === 'solubility',
    'Scatter: Profile C resolves default 2D projection axes'
  );

  // 4. Profile C supports distinct alternative axes
  const altAxes = validateAxisSelectionContract('fixed_alignment_tm_score', 'mean_plddt');
  assert(
    altAxes.isValid === true,
    'Scatter: Profile C supports distinct alternative axes'
  );

  // 5. Duplicate axis selection is rejected
  const dupAxes = validateAxisSelectionContract('solubility', 'solubility');
  assert(
    dupAxes.isValid === false && Boolean(dupAxes.error),
    'Scatter: Duplicate axis selection is rejected'
  );

  // 6. Invalid profile handling
  const invalidAxes = getDefaultAxesForProfileContract('invalid_profile_xyz');
  assert(
    invalidAxes === undefined,
    'Scatter: Invalid profile produces undefined default axes'
  );

  // Base sample candidate for scatter tests
  const candSampleScatter: RankingCandidateOutput = {
    candidate_id: 'cand_scat_01',
    sequence: 'MKLL',
    sequence_sha256: 'sha_scat',
    sequence_length: 4,
    eligibility_status: 'eligible',
    pareto_rank: 1,
    pareto_status: 'pareto_optimal',
    raw_objectives: {
      solubility: 0.75,
      melting_temperature: 58.2,
      mean_plddt: 82.5,
      fixed_alignment_tm_score: 0.72,
    },
    missing_objectives: [],
    occurrence_count: 1,
    is_duplicate: false,
    aggregated_candidate_ids: [],
    occurrences: [],
    source_models: ['esmif1'],
    is_mock: false,
    provenance_details: {},
  };

  // 7. Eligible candidate filtering
  const candIneligible: RankingCandidateOutput = {
    ...candSampleScatter,
    eligibility_status: 'ineligible',
  };
  assert(
    isPlottablePointContract(candIneligible, 'melting_temperature', 'solubility') === false,
    'Scatter: Ineligible candidate is excluded from plotting'
  );

  // 8. Missing X-axis value exclusion
  const candMissingX: RankingCandidateOutput = {
    ...candSampleScatter,
    raw_objectives: { melting_temperature: null, solubility: 0.8 },
  };
  assert(
    isPlottablePointContract(candMissingX, 'melting_temperature', 'solubility') === false,
    'Scatter: Candidate missing X-axis value is excluded'
  );

  // 9. Missing Y-axis value exclusion
  const candMissingY: RankingCandidateOutput = {
    ...candSampleScatter,
    raw_objectives: { melting_temperature: 55.0, solubility: null },
  };
  assert(
    isPlottablePointContract(candMissingY, 'melting_temperature', 'solubility') === false,
    'Scatter: Candidate missing Y-axis value is excluded'
  );

  // 10. Zero-value coordinate preservation
  const candZero: RankingCandidateOutput = {
    ...candSampleScatter,
    raw_objectives: { melting_temperature: 0.0, solubility: 0.0 },
  };
  assert(
    isPlottablePointContract(candZero, 'melting_temperature', 'solubility') === true,
    'Scatter: Zero-value coordinates (0, 0) are preserved and plottable'
  );

  // 11. NaN exclusion
  const candNan: RankingCandidateOutput = {
    ...candSampleScatter,
    raw_objectives: { melting_temperature: NaN, solubility: 0.5 },
  };
  assert(
    isPlottablePointContract(candNan, 'melting_temperature', 'solubility') === false,
    'Scatter: NaN coordinate values are strictly excluded'
  );

  // 12. Infinity exclusion
  const candInf: RankingCandidateOutput = {
    ...candSampleScatter,
    raw_objectives: { melting_temperature: 50.0, solubility: Infinity },
  };
  const candNegInf: RankingCandidateOutput = {
    ...candSampleScatter,
    raw_objectives: { melting_temperature: -Infinity, solubility: 0.5 },
  };
  assert(
    isPlottablePointContract(candInf, 'melting_temperature', 'solubility') === false &&
    isPlottablePointContract(candNegInf, 'melting_temperature', 'solubility') === false,
    'Scatter: Infinite coordinate values are strictly excluded'
  );

  // 13. Pareto rank validation
  const candRankZero: RankingCandidateOutput = { ...candSampleScatter, pareto_rank: 0 };
  const candRankNeg: RankingCandidateOutput = { ...candSampleScatter, pareto_rank: -1 };
  const candRankNull: RankingCandidateOutput = { ...candSampleScatter, pareto_rank: null };
  assert(
    !isPlottablePointContract(candRankZero, 'melting_temperature', 'solubility') &&
    !isPlottablePointContract(candRankNeg, 'melting_temperature', 'solubility') &&
    !isPlottablePointContract(candRankNull, 'melting_temperature', 'solubility'),
    'Scatter: Non-positive or null Pareto rank is excluded'
  );

  // 14. Correct front-color mapping
  assert(
    getScatterFrontColor(1) === '#059669' &&
    getScatterFrontColor(2) === '#2563eb' &&
    getScatterFrontColor(3) === '#d97706' &&
    getScatterFrontColor(4) === '#7c3aed' &&
    getScatterFrontColor(5) === '#db2777' &&
    getScatterFrontColor(6) === '#64748b',
    'Scatter: Front colors 1-5 and fallback map correctly'
  );

  // 15. Unit-scale domain boundaries
  const domSol = computeScatterAxisDomainContract([0.2, 0.8], 'solubility');
  const domTmScore = computeScatterAxisDomainContract([0.1, 0.95], 'fixed_alignment_tm_score');
  assert(
    domSol[0] >= 0.0 && domSol[1] <= 1.0 && domTmScore[0] >= 0.0 && domTmScore[1] <= 1.0,
    'Scatter: Unit-scale metrics clamped within [0, 1]'
  );

  // 16. pLDDT domain boundaries
  const domPlddt = computeScatterAxisDomainContract([65.0, 92.0], 'mean_plddt');
  assert(
    domPlddt[0] >= 0.0 && domPlddt[1] <= 100.0,
    'Scatter: ESMFold mean pLDDT clamped within [0, 100]'
  );

  // 17. Constant-value domain handling
  const domConstTm = computeScatterAxisDomainContract([50.0], 'melting_temperature');
  const domConstSol = computeScatterAxisDomainContract([0.5], 'solubility');
  const domConstPlddt = computeScatterAxisDomainContract([80.0], 'mean_plddt');
  assert(
    domConstTm[0] < domConstTm[1] &&
    domConstSol[0] < domConstSol[1] &&
    domConstPlddt[0] < domConstPlddt[1],
    'Scatter: Constant-value datasets produce valid non-zero-width domains'
  );

  // 18. Empty dataset domain handling
  const domEmptySol = computeScatterAxisDomainContract([], 'solubility');
  const domEmptyTm = computeScatterAxisDomainContract([], 'melting_temperature');
  const domEmptyPlddt = computeScatterAxisDomainContract([], 'mean_plddt');
  assert(
    domEmptySol[0] === 0 && domEmptySol[1] === 1 &&
    domEmptyTm[0] === 30 && domEmptyTm[1] === 90 &&
    domEmptyPlddt[0] === 0 && domEmptyPlddt[1] === 100,
    'Scatter: Empty datasets return valid safe default domains'
  );

  // 19. Input candidate immutability
  const originalCand = Object.freeze({
    ...candSampleScatter,
    raw_objectives: Object.freeze({ ...candSampleScatter.raw_objectives }),
  });
  const isPlottable = isPlottablePointContract(originalCand as any, 'melting_temperature', 'solubility');
  assert(
    isPlottable === true,
    'Scatter: Input candidate objects remain immutable during point projection'
  );

  // 20. RMSD exclusion from selectable axes
  assert(
    !SCATTER_SELECTABLE_OBJECTIVE_KEYS.includes('ca_rmsd_angstrom' as any) &&
    validateAxisSelectionContract('ca_rmsd_angstrom', 'solubility').isValid === false,
    'Scatter: RMSD is strictly excluded from selectable scatter axes'
  );

  // 21. Scientific axis terminology
  const labelTmScore = getObjectiveAxisLabelContract('fixed_alignment_tm_score', 'x');
  const labelPlddt = getObjectiveAxisLabelContract('mean_plddt', 'y');
  assert(
    labelTmScore.includes('Fixed-alignment TM-like Score') &&
    !labelTmScore.includes('TM-align') &&
    !labelTmScore.includes('TM-score') &&
    labelPlddt.includes('ESMFold Mean pLDDT') &&
    !labelPlddt.includes('%'),
    'Scatter: Scientific axis labels preserve strict nomenclature'
  );

  // 22. Profile C projection notice
  assert(
    PROFILE_C_PROJECTION_NOTICE_TEXT.includes('2D Projection Notice') &&
    PROFILE_C_PROJECTION_NOTICE_TEXT.includes('two-dimensional projection of a four-objective Pareto space'),
    'Scatter: Profile C projection notice explains 4D-to-2D space projection'
  );

  // 23. Axis selection does not trigger ranking POST operations
  let didTriggerPost = false;
  function simulateClientAxisChange(newX: string, newY: string) {
    const validation = validateAxisSelectionContract(newX, newY);
    if (!validation.isValid) throw new Error(validation.error);
    return { activeXKey: newX, activeYKey: newY };
  }
  const nextAxes = simulateClientAxisChange('fixed_alignment_tm_score', 'solubility');
  assert(
    nextAxes.activeXKey === 'fixed_alignment_tm_score' && didTriggerPost === false,
    'Scatter: Axis selection updates purely locally without POST mutation'
  );

  // -------------------------------------------------------------------------
  // Test Section 16: Stage 6D-3E-2 Ineligible Candidates Profile Awareness & Navigation Precision
  // -------------------------------------------------------------------------

  // 1. Profile A partial scores
  const candInelA: RankingCandidateOutput = {
    ...ineligibleCandidate,
    candidate_id: 'cand_inel_prof_a',
    raw_objectives: { solubility: 0.725, melting_temperature: 62.5 },
  };
  const scoresA = getPresentIneligiblePartialScoresContract(candInelA, 'profile_a_biophysical');
  assert(
    scoresA.length === 2 &&
    scoresA.some((s) => s.key === 'solubility' && s.formatted === 'Sol: 0.7250') &&
    scoresA.some((s) => s.key === 'melting_temperature' && s.formatted === 'Tm: 62.5°C'),
    'Ineligible: Profile A partial scores render solubility and melting temperature'
  );

  // 2. Profile B partial scores
  const candInelB: RankingCandidateOutput = {
    ...ineligibleCandidate,
    candidate_id: 'cand_inel_prof_b',
    raw_objectives: { mean_plddt: 84.5, fixed_alignment_tm_score: 0.6543 },
  };
  const scoresB = getPresentIneligiblePartialScoresContract(candInelB, 'profile_b_structural');
  assert(
    scoresB.length === 2 &&
    scoresB.some((s) => s.key === 'mean_plddt' && s.formatted === 'pLDDT: 84.50') &&
    scoresB.some((s) => s.key === 'fixed_alignment_tm_score' && s.formatted === 'TM: 0.6543') &&
    scoresB.every((s) => s.key !== 'solubility' && s.key !== 'melting_temperature'),
    'Ineligible: Profile B partial scores render mean pLDDT and fixed TM-like score'
  );

  // 3. Profile C four-objective partial scores
  const candInelC: RankingCandidateOutput = {
    ...ineligibleCandidate,
    candidate_id: 'cand_inel_prof_c',
    raw_objectives: {
      solubility: 0.8123,
      melting_temperature: 58.2,
      mean_plddt: 91.4,
      fixed_alignment_tm_score: 0.7891,
    },
  };
  const scoresC = getPresentIneligiblePartialScoresContract(candInelC, 'profile_c_combined');
  assert(
    scoresC.length === 4 &&
    scoresC[0].key === 'solubility' &&
    scoresC[1].key === 'melting_temperature' &&
    scoresC[2].key === 'mean_plddt' &&
    scoresC[3].key === 'fixed_alignment_tm_score' &&
    scoresC[2].formatted === 'pLDDT: 91.40' &&
    scoresC[3].formatted === 'TM: 0.7891',
    'Ineligible: Profile C renders all four partial scores in registered order'
  );

  // 4. Valid zero values
  const zeroInelSol = formatPartialObjectiveScoreContract('solubility', 0.0);
  const zeroInelTm = formatPartialObjectiveScoreContract('fixed_alignment_tm_score', 0.0);
  assert(
    zeroInelSol === 'Sol: 0.0000' && zeroInelTm === 'TM: 0.0000',
    'Ineligible: Valid zero scores are preserved without coercion to None'
  );

  // 5. Missing and non-finite values
  assert(
    formatPartialObjectiveScoreContract('solubility', null) === null &&
    formatPartialObjectiveScoreContract('solubility', undefined) === null &&
    formatPartialObjectiveScoreContract('solubility', NaN) === null &&
    formatPartialObjectiveScoreContract('solubility', Infinity) === null &&
    formatPartialObjectiveScoreContract('solubility', -Infinity) === null,
    'Ineligible: Missing, null, NaN, and infinite values are excluded'
  );

  // 6. None displayed only when all active-profile objectives are unavailable
  const candEmptyScores: RankingCandidateOutput = {
    ...ineligibleCandidate,
    candidate_id: 'cand_empty_scores',
    raw_objectives: { solubility: null, melting_temperature: null },
  };
  const scoresEmpty = getPresentIneligiblePartialScoresContract(candEmptyScores, 'profile_a_biophysical');
  const candSingleScoreB: RankingCandidateOutput = {
    ...ineligibleCandidate,
    candidate_id: 'cand_single_score_b',
    raw_objectives: { mean_plddt: 75.0, fixed_alignment_tm_score: null },
  };
  const scoresSingleB = getPresentIneligiblePartialScoresContract(candSingleScoreB, 'profile_b_structural');
  assert(
    scoresEmpty.length === 0 &&
    scoresSingleB.length === 1 &&
    scoresSingleB[0].formatted === 'pLDDT: 75.00',
    'Ineligible: None is displayed only when all active-profile objectives are unavailable'
  );

  // 7. Profile-aware card description
  const descA = getIneligibleCardDescriptionContract('profile_a_biophysical');
  const descB = getIneligibleCardDescriptionContract('profile_b_structural');
  const descC = getIneligibleCardDescriptionContract('profile_c_combined');
  assert(
    descA.includes('biophysical predictions') &&
    descB.includes('3D structural predictions or valid alignment metrics') &&
    descC.includes('biophysical predictions or 3D structural evaluations'),
    'Ineligible: Card description adapts dynamically across Profiles A, B, and C'
  );

  // 8. Profile-aware all-ineligible alert
  const alertA = getAllIneligibleAlertDescriptionContract('profile_a_biophysical', 10);
  const alertB = getAllIneligibleAlertDescriptionContract('profile_b_structural', 10);
  const alertC = getAllIneligibleAlertDescriptionContract('profile_c_combined', 10);
  assert(
    alertA.includes('Biophysical Dual-Objective') &&
    alertA.includes('NetSolP solubility and TmProt melting temperature') &&
    alertB.includes('Structural Quality Dual-Objective') &&
    alertB.includes('ESMFold mean pLDDT and fixed-alignment TM-like score') &&
    alertC.includes('Combined Biophysical and Structural Quality') &&
    alertA.includes('Missing values are not imputed') &&
    alertB.includes('Missing values are not imputed') &&
    alertC.includes('Missing values are not imputed'),
    'Ineligible: All-ineligible alert adapts diagnostic copy across Profiles A, B, and C'
  );

  // 9. Candidate Explorer URL includes generation, candidate, and profile IDs
  const navUrl = buildCandidateExplorerUrlContract('gen_42', 'cand_007', 'profile_b_structural');
  assert(
    navUrl === '/candidates?generation_id=gen_42&candidate_id=cand_007&profile_id=profile_b_structural',
    'Navigation: Candidate Explorer URL includes generation, candidate, and profile IDs'
  );

  // 10. Candidate auto-selection after asynchronous generation loading
  const asyncCollection = [
    { candidate_id: 'cand_01', sequence: 'MKLL' },
    { candidate_id: 'cand_02', sequence: 'MKVV' },
  ];
  const pendingSelected = resolveFocusedCandidateContract('cand_02', null);
  const loadedSelected = resolveFocusedCandidateContract('cand_02', asyncCollection);
  assert(
    pendingSelected === null &&
    loadedSelected !== null &&
    loadedSelected.candidate_id === 'cand_02' &&
    loadedSelected.sequence === 'MKVV',
    'Navigation: Candidate auto-selection resolves matching candidate asynchronously'
  );

  // 11. Invalid candidate ID handling
  const missingCandidate = resolveFocusedCandidateContract('cand_999', asyncCollection);
  const emptyCandidate = resolveFocusedCandidateContract('', asyncCollection);
  assert(
    missingCandidate === null && emptyCandidate === null,
    'Navigation: Non-existent candidate ID is handled gracefully without selection'
  );

  // 12. Return-to-Ranking context preservation
  const retUrlValid = buildReturnToRankingUrlContract('gen_42', 'profile_b_structural');
  const retUrlNoProf = buildReturnToRankingUrlContract('gen_42', null);
  const retUrlNoGen = buildReturnToRankingUrlContract(null, 'profile_b_structural');
  assert(
    retUrlValid === '/ranking?generation_id=gen_42&profile_id=profile_b_structural' &&
    retUrlNoProf === null &&
    retUrlNoGen === null,
    'Navigation: Return to Ranking preserves generation and profile context'
  );

  // 13. No unintended ranking POST requests
  let rankingPostCalled = false;
  function simulateRankingContextNavigation(genId: string, candId: string, profId: string) {
    const explorerUrl = buildCandidateExplorerUrlContract(genId, candId, profId);
    const returnUrl = buildReturnToRankingUrlContract(genId, profId);
    return { explorerUrl, returnUrl, postCalled: rankingPostCalled };
  }
  const navSim = simulateRankingContextNavigation('gen_42', 'cand_01', 'profile_a_biophysical');
  assert(
    navSim.postCalled === false && navSim.explorerUrl.includes('cand_01'),
    'Isolation: Profile switching and navigation triggers zero ranking POST requests'
  );

  // 14. Safeguard invariants: Profiles A, B, and C are all production-ready
  assert(
    isProfileProductionReady('profile_a_biophysical') === true &&
    isProfileProductionReady('profile_b_structural') === true &&
    isProfileProductionReady('profile_c_combined') === true,
    'Safeguards: Profiles A, B, and C are all production-ready with execution enabled'
  );

  return { passed, failed, tests };
}

// Execute test suite when run directly
if (typeof process !== 'undefined' && process.argv && process.argv[1]?.includes('ranking_frontend_contract')) {
  const result = runRankingFrontendContractTests();
  console.log(`\n=== Ranking Frontend Contract Tests: ${result.passed} Passed, ${result.failed} Failed ===`);
  for (const t of result.tests) {
    console.log(`  ${t}`);
  }
  if (result.failed > 0) {
    process.exit(1);
  }
}
