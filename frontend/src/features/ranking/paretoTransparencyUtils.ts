import type {
  ObjectiveDefinition,
  ObjectiveProfile,
  OptimizationDirection,
  ParetoRankingResponse,
  RankingCandidateOutput,
} from '../../types/ranking';
import { getProfileById } from '../../config/rankingProfiles';

export interface ResolvedObjectiveConfig {
  isAvailable: boolean;
  profile?: ObjectiveProfile;
  objectives: ObjectiveDefinition[];
  backendAlgorithmVersion?: string;
  unavailableReason?: string;
  reconciledNotice?: string;
}

export interface DirectionBadgeMeta {
  label: string;
  symbol: string;
  textWithSymbol: string;
  badgeClassName: string;
}

export interface CohortObjectiveMetricSummary {
  objectiveKey: string;
  totalCompared: number;
  rankInMetric: number;
  minVal: number;
  maxVal: number;
  isCohortBest: boolean;
}

export interface DynamicSummaryInputRow {
  candidateId: string;
  validationStatus?: string | null;
  rankingStatus?: 'ranked' | 'ineligible' | 'unranked';
  paretoFront?: number | null;
  paretoRank?: number | null;
  isNonDominated?: boolean;
}

export interface DynamicLeaderboardSummary {
  totalUniqueCandidates: number;
  front1Count: number;
  distinctFrontsCount: number;
  passingValidationCount: number;
  rankedEligibleCount: number;
}

/**
 * Resolves active optimization objectives and directions strictly from a backend-confirmed
 * ranking snapshot and its reconciled profile definition. Never fabricates objectives or
 * infers optimization directions when configuration is unavailable or unrecognized.
 */
export function resolveProfileObjectivesConfig(
  rankingData: ParetoRankingResponse | null | undefined,
  requestedProfileId?: string | null
): ResolvedObjectiveConfig {
  if (!rankingData) {
    return {
      isAvailable: false,
      objectives: [],
      unavailableReason:
        'Optimization objective configuration is unavailable because no persisted ranking run was returned for this cohort and profile.',
    };
  }

  const profileIdToResolve = rankingData.profile_id || requestedProfileId || '';
  const profile = profileIdToResolve ? getProfileById(profileIdToResolve) : undefined;

  if (!profile || !Array.isArray(profile.objectives) || profile.objectives.length === 0) {
    return {
      isAvailable: false,
      objectives: [],
      backendAlgorithmVersion: rankingData.algorithm_version,
      unavailableReason:
        `Optimization objective configuration is unavailable: profile "${profileIdToResolve || 'unknown'}" is not present in the reconciled profile registry.`,
    };
  }

  return {
    isAvailable: true,
    profile,
    objectives: [...profile.objectives],
    backendAlgorithmVersion: rankingData.algorithm_version,
    reconciledNotice:
      'Active objectives and optimization directions are resolved from the frontend-backend reconciled profile registry matching backend profile_id.',
  };
}

/**
 * Maps an OptimizationDirection strictly to display symbol and styling metadata.
 * Supports optional surface ('light' default to preserve existing consumers/tests, or 'dark').
 */
export function getDirectionBadgeMeta(
  direction: OptimizationDirection,
  surface: 'light' | 'dark' = 'light'
): DirectionBadgeMeta {
  if (direction === 'minimize') {
    return {
      label: 'Minimize',
      symbol: '↓',
      textWithSymbol: '↓ Minimize',
      badgeClassName:
        surface === 'dark'
          ? 'border-amber-500/40 bg-amber-500/15 text-amber-200'
          : 'border-amber-300 bg-amber-50 text-amber-800',
    };
  }
  return {
    label: 'Maximize',
    symbol: '↑',
    textWithSymbol: '↑ Maximize',
    badgeClassName:
      surface === 'dark'
        ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-200'
        : 'border-emerald-300 bg-emerald-50 text-emerald-800',
  };
}

/**
 * Computes purely descriptive cohort standing for one objective value against eligible
 * cohort candidates returned by the backend. Does not perform Pareto dominance checks.
 */
export function computeCohortObjectiveSummary(
  eligibleCandidates: RankingCandidateOutput[],
  objectiveKey: string,
  candidateValue: number | null | undefined,
  direction: OptimizationDirection
): CohortObjectiveMetricSummary | null {
  if (typeof candidateValue !== 'number' || !Number.isFinite(candidateValue)) {
    return null;
  }

  const validValues = eligibleCandidates
    .filter((c) => c.eligibility_status === 'eligible')
    .map((c) => c.raw_objectives?.[objectiveKey])
    .filter((v): v is number => typeof v === 'number' && Number.isFinite(v));

  if (validValues.length === 0) {
    return null;
  }

  const minVal = Math.min(...validValues);
  const maxVal = Math.max(...validValues);
  const strictlyBetterCount = validValues.filter((v) =>
    direction === 'minimize' ? v < candidateValue : v > candidateValue
  ).length;
  const rankInMetric = strictlyBetterCount + 1;

  return {
    objectiveKey,
    totalCompared: validValues.length,
    rankInMetric,
    minVal,
    maxVal,
    isCohortBest: rankInMetric === 1,
  };
}

/**
 * Dynamically computes unique-candidate summary counts from currently displayed rows.
 * Deduplicates strictly by candidateId so duplicate rows never inflate counts.
 */
export function computeDynamicLeaderboardSummary(
  rows: DynamicSummaryInputRow[]
): DynamicLeaderboardSummary {
  const seen = new Map<string, DynamicSummaryInputRow>();
  for (const row of rows) {
    if (!seen.has(row.candidateId)) {
      seen.set(row.candidateId, row);
    }
  }

  const uniqueRows = Array.from(seen.values());
  const distinctFronts = new Set<number>();
  let front1Count = 0;
  let passingValidationCount = 0;
  let rankedEligibleCount = 0;

  for (const row of uniqueRows) {
    if (row.validationStatus === 'valid') {
      passingValidationCount += 1;
    }
    if (row.rankingStatus === 'ranked') {
      rankedEligibleCount += 1;
      const front = row.paretoFront ?? row.paretoRank ?? null;
      if (typeof front === 'number' && Number.isFinite(front) && front > 0) {
        distinctFronts.add(front);
        if (front === 1 || row.isNonDominated) {
          front1Count += 1;
        }
      }
    }
  }

  return {
    totalUniqueCandidates: uniqueRows.length,
    front1Count,
    distinctFrontsCount: distinctFronts.size,
    passingValidationCount,
    rankedEligibleCount,
  };
}
