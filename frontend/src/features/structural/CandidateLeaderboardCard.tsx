import React, { useState, useMemo } from 'react';
import axios from 'axios';
import { useQuery } from '@tanstack/react-query';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';
import {
  CandidateRecord,
  BatchPropertyPredictionResponse,
  CandidatePropertyPredictionResult,
  ColabPredictionStatusResponse,
  GenerationStructuralEvaluationResponse,
  CandidateStructuralEvaluationItem,
} from '@/types/api';
import {
  getPropertyPredictionStatus,
  getColabPredictionStatus,
  getCandidateStructuralEvaluation,
} from '@/services/apiServices';
import { getLatestRanking } from '@/services/rankingService';
import {
  getAllProfiles,
  getProfileById,
  getDefaultProfileId,
  getRankingQueryKey,
} from '@/config/rankingProfiles';
import type { ParetoRankingResponse } from '@/types/ranking';
import {
  ParetoExplanationCard,
  ParetoScatterPlot,
  WhyOptimalModal,
  computeDynamicLeaderboardSummary,
  type WhyOptimalCandidateContext,
} from '@/features/ranking';
import {
  BarChart3,
  Search,
  ArrowUpDown,
  ArrowUp,
  ArrowDown,
  ChevronDown,
  ChevronRight,
  Copy,
  Check,
  Download,
  RefreshCw,
  Loader2,
  Info,
  AlertCircle,
  AlertTriangle,
  Dna,
  Compass,
  Droplets,
  Award,
  Layers,
  Sparkles,
  CheckCircle2,
} from 'lucide-react';

interface CandidateLeaderboardCardProps {
  generationId: string;
  candidates: CandidateRecord[];
  structuralEvaluationResult?: GenerationStructuralEvaluationResponse | null;
}

export interface JoinedCandidateLeaderboardRow {
  candidateId: string;
  candidate: CandidateRecord;
  sourceModels: string[];
  validationStatus: string;
  validationError: string | null;
  duplicateStatus: boolean;
  occurrenceCount: number;
  identicalToTarget: boolean;

  // NetSolP Solubility
  solubilityScore: number | null;
  solubilityStatus: string; // 'predicted' | 'skipped' | 'failed' | 'not_evaluated'
  solubilityProvenance?: Record<string, unknown> | null;

  // TmProt Thermostability
  tmScore: number | null; // melting temp in °C
  tmStatus: string; // 'predicted' | 'skipped' | 'failed' | 'not_evaluated'
  tmProvenance?: Record<string, unknown> | null;

  // ESMFold Colab Status
  colabStructureStatus: string; // 'completed' | 'imported' | 'pending' | 'failed' | 'not_submitted' | 'unavailable'

  // Structural Evaluation
  structuralStatus: string; // 'evaluated' | 'skipped' | 'failed' | 'not_available'
  alignedRmsd: number | null;
  fixedAlignmentTmScore: number | null;
  alignmentLength: number | null;
  sequenceIdentity: number | null; // target-normalized (0.0 - 1.0)
  meanPlddt: number | null; // computational confidence (0.0 - 100.0)
  structuralWarnings: string[];
  structuralSkipReason: string | null;
  structuralErrorMessage: string | null;
  evaluatedAt: string | null;

  // Pareto Ranking Integration
  paretoRank: number | null;
  paretoFront: number | null;
  isNonDominated: boolean;
  rankingStatus: 'ranked' | 'ineligible' | 'unranked';
  ineligibleReason: string | null;
  crowdingDistance?: number | null;
}

type SortField =
  | 'original'
  | 'pareto_rank'
  | 'candidate_id'
  | 'solubility'
  | 'predicted_tm'
  | 'mean_plddt'
  | 'fixed_tm_score'
  | 'rmsd'
  | 'alignment_length'
  | 'sequence_identity'
  | 'occurrences';

type SortDirection = 'asc' | 'desc';

export interface StructuralHydrationResult {
  items: Map<string, CandidateStructuralEvaluationItem>;
  notFoundCount: number;
  retrievalFailureCount: number;
  retrievalErrorSummary: string | null;
}

/**
 * Absolute maximum concurrent GET requests allowed for structural evaluation hydration.
 * Hard limit of 4 prevents SQLite database lock contention and backend resource saturation.
 */
const ABSOLUTE_MAX_CONCURRENCY = 4;

/**
 * Bounded concurrency worker to fetch individual candidate structural evaluations
 * when generation-level evaluation response is not yet in memory.
 *
 * Hard concurrency ceiling:
 * Regardless of the concurrency argument passed by caller (e.g. 1, 4, 8, 100, NaN, negative),
 * concurrent requests are clamped strictly to [1, 4] and bounded by candidate collection size.
 *
 * Strict Error Sanitization:
 * Distinguishes HTTP 404 (cleanly unavailable) from non-404 failures.
 * Non-404 failures use strictly controlled, non-sensitive categories without exposing
 * raw backend response payloads, paths, or exception text.
 */
export async function fetchIndividualStructuralEvaluationsBounded(
  candidateIds: string[],
  concurrency: number = 4
): Promise<StructuralHydrationResult> {
  const items = new Map<string, CandidateStructuralEvaluationItem>();
  let notFoundCount = 0;
  let retrievalFailureCount = 0;
  const failureReasons = new Set<string>();

  if (!candidateIds || candidateIds.length === 0) {
    return {
      items,
      notFoundCount: 0,
      retrievalFailureCount: 0,
      retrievalErrorSummary: null,
    };
  }

  // 1. Enforce absolute concurrency bounds: clamp to [1, 4] and handle invalid/non-finite inputs safely
  const parsedConcurrency =
    typeof concurrency === 'number' && Number.isFinite(concurrency)
      ? Math.floor(concurrency)
      : 4;
  const clampedConcurrency = Math.max(1, Math.min(ABSOLUTE_MAX_CONCURRENCY, parsedConcurrency));
  const actualWorkers = Math.min(clampedConcurrency, candidateIds.length);

  const queue = [...candidateIds];

  const worker = async () => {
    while (queue.length > 0) {
      const id = queue.shift();
      if (!id) break;
      try {
        const item = await getCandidateStructuralEvaluation(id);
        // Case A: Valid HTTP 200 response with non-empty candidate_id
        if (
          item &&
          typeof item === 'object' &&
          typeof item.candidate_id === 'string' &&
          item.candidate_id.trim() !== ''
        ) {
          items.set(item.candidate_id, item);
        } else {
          // Unexpected or malformed response shape
          retrievalFailureCount++;
          failureReasons.add('Malformed evaluation response');
        }
      } catch (err: unknown) {
        // Extract HTTP status code from normalized Error or raw AxiosError
        const status =
          (err as { status?: number })?.status ??
          (axios.isAxiosError(err) ? err.response?.status : undefined) ??
          ((err as { originalError?: { response?: { status?: number } } })?.originalError?.response?.status);

        if (status === 404) {
          // Case B: HTTP 404 - Cleanly unavailable (not evaluated / no persisted record)
          // Do not treat as network/server failure; do not add to failureReasons
          notFoundCount++;
        } else {
          // Case C: Non-404 failures (strictly controlled, sanitized messages only)
          retrievalFailureCount++;
          let controlledReason: string;

          if (typeof status === 'number' && Number.isFinite(status)) {
            if (status >= 400 && status < 500) {
              controlledReason = `Request rejected (HTTP ${status})`;
            } else if (status >= 500 && status < 600) {
              controlledReason = `Server error (HTTP ${status})`;
            } else {
              controlledReason = `Unexpected response status (HTTP ${status})`;
            }
          } else {
            // Check for timeout or connectivity errors without reading arbitrary raw strings
            const isTimeout =
              (axios.isAxiosError(err) && err.code === 'ECONNABORTED') ||
              ((err as { originalError?: { code?: string } })?.originalError?.code === 'ECONNABORTED') ||
              (err instanceof Error && err.message.toLowerCase().includes('timed out'));

            const isNetworkError =
              (axios.isAxiosError(err) && (err.code === 'ERR_NETWORK' || (Boolean(err.request) && !err.response))) ||
              ((err as { originalError?: { request?: unknown; response?: unknown } })?.originalError?.request &&
                !(err as { originalError?: { response?: unknown } })?.originalError?.response) ||
              (err instanceof Error &&
                (err.message.includes('Cannot connect') || err.message.includes('Network Error')));

            if (isTimeout) {
              controlledReason = 'Request timed out';
            } else if (isNetworkError) {
              controlledReason = 'Backend service unreachable';
            } else {
              controlledReason = 'Unexpected retrieval error';
            }
          }

          failureReasons.add(controlledReason);
        }
      }
    }
  };

  const workers = Array.from({ length: actualWorkers }, () => worker());
  await Promise.all(workers);

  const retrievalErrorSummary =
    retrievalFailureCount > 0
      ? Array.from(failureReasons).slice(0, 3).join('; ')
      : null;

  return {
    items,
    notFoundCount,
    retrievalFailureCount,
    retrievalErrorSummary,
  };
}

/**
 * Null-safe numeric comparator placing null/undefined/non-finite values at the bottom
 * regardless of ascending or descending sort direction.
 */
function compareNumeric(
  aVal: number | null | undefined,
  bVal: number | null | undefined,
  direction: SortDirection
): number {
  const aValid = aVal !== null && aVal !== undefined && Number.isFinite(aVal);
  const bValid = bVal !== null && bVal !== undefined && Number.isFinite(bVal);

  if (!aValid && !bValid) return 0;
  if (!aValid) return 1; // missing values always at bottom
  if (!bValid) return -1; // missing values always at bottom

  return direction === 'asc' ? (aVal as number) - (bVal as number) : (bVal as number) - (aVal as number);
}

export const CandidateLeaderboardCard: React.FC<CandidateLeaderboardCardProps> = ({
  generationId,
  candidates,
  structuralEvaluationResult,
}) => {
  // State: Sorting
  const [sortField, setSortField] = useState<SortField>('original');
  const [sortDirection, setSortDirection] = useState<SortDirection>('desc');

  // State: Profile Selection & Pareto Filter
  const [selectedProfileId, setSelectedProfileId] = useState<string>(getDefaultProfileId());
  const [paretoFilter, setParetoFilter] = useState<'all' | 'front_1' | 'ranked' | 'ineligible'>('all');

  // State: Filters
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [generatorFilter, setGeneratorFilter] = useState<string>('all');
  const [validationFilter, setValidationFilter] = useState<string>('all');
  const [structuralFilter, setStructuralFilter] = useState<string>('all');
  const [noveltyFilter, setNoveltyFilter] = useState<string>('all');

  // State: Inspection & UI
  const [expandedCandidateId, setExpandedCandidateId] = useState<string | null>(null);
  const [copiedCandidateId, setCopiedCandidateId] = useState<string | null>(null);
  const [copiedFastaId, setCopiedFastaId] = useState<string | null>(null);
  const [whyOptimalTarget, setWhyOptimalTarget] = useState<WhyOptimalCandidateContext | null>(null);
  const [showScatterPlot, setShowScatterPlot] = useState<boolean>(true);

  // 1. Query: Persisted Property Predictions (NetSolP + TmProt)
  const {
    data: propertyBatch,
    isFetching: isFetchingProperties,
    error: propertyError,
    refetch: refetchProperties,
  } = useQuery<BatchPropertyPredictionResponse, Error>({
    queryKey: ['propertyStatus', generationId],
    queryFn: async () => {
      if (!generationId || !generationId.trim()) {
        throw new Error('Generation ID is required.');
      }
      return await getPropertyPredictionStatus(generationId.trim());
    },
    enabled: Boolean(generationId && generationId.trim()),
    staleTime: 30000,
  });

  // 2. Query: Persisted ESMFold Colab Prediction Status
  const {
    data: predictionStatus,
    isFetching: isFetchingPredictionStatus,
    error: predictionStatusError,
    refetch: refetchPredictionStatus,
  } = useQuery<ColabPredictionStatusResponse, Error>({
    queryKey: ['colabPredictionStatus', generationId],
    queryFn: async () => {
      if (!generationId || !generationId.trim()) {
        throw new Error('Generation ID is required.');
      }
      return await getColabPredictionStatus(generationId.trim());
    },
    enabled: Boolean(generationId && generationId.trim()),
    staleTime: 30000,
  });

  // 3. Query: Bounded individual structural evaluation hydration (used if batch result unavailable)
  const {
    data: hydratedStructuralResult,
    isFetching: isFetchingHydration,
    refetch: refetchHydration,
  } = useQuery<StructuralHydrationResult>({
    queryKey: ['hydratedStructuralEvaluations', generationId, candidates.length],
    queryFn: () => fetchIndividualStructuralEvaluationsBounded(candidates.map((c) => c.candidate_id), 4),
    enabled: Boolean(!structuralEvaluationResult && generationId && candidates.length > 0),
    staleTime: 60000,
  });

  // 4. Query: Latest Pareto Ranking for active profile
  const {
    data: rankingData,
    isFetching: isFetchingRanking,
    refetch: refetchRanking,
  } = useQuery<ParetoRankingResponse, Error>({
    queryKey: getRankingQueryKey(generationId, selectedProfileId),
    queryFn: async () => {
      if (!generationId || !generationId.trim()) {
        throw new Error('Generation ID is required.');
      }
      return await getLatestRanking(generationId.trim(), selectedProfileId);
    },
    enabled: Boolean(generationId && generationId.trim() && selectedProfileId),
    staleTime: 30000,
    retry: false,
  });

  // Structural items map resolution
  const structuralMap = useMemo(() => {
    const map = new Map<string, CandidateStructuralEvaluationItem>();
    if (structuralEvaluationResult?.items && structuralEvaluationResult.items.length > 0) {
      for (const item of structuralEvaluationResult.items) {
        map.set(item.candidate_id, item);
      }
    } else if (hydratedStructuralResult?.items) {
      for (const [k, v] of hydratedStructuralResult.items.entries()) {
        map.set(k, v);
      }
    }
    return map;
  }, [structuralEvaluationResult, hydratedStructuralResult]);

  // Joined Candidate View Model
  const joinedRows: JoinedCandidateLeaderboardRow[] = useMemo(() => {
    const propertyMap = new Map<string, CandidatePropertyPredictionResult>();
    if (propertyBatch?.items) {
      for (const p of propertyBatch.items) {
        propertyMap.set(p.candidate_id, p);
      }
    }

    const candidateColabStatusMap = predictionStatus?.candidates_status || {};

    // Map ranked and ineligible candidates from ranking data
    const rankedCandidateMap = new Map<string, {
      pareto_rank: number;
      pareto_front: number;
      is_non_dominated: boolean;
      crowding_distance?: number | null;
    }>();
    const ineligibleCandidateMap = new Map<string, string>();

    if (rankingData?.candidates) {
      for (const rc of rankingData.candidates) {
        const isEligible = rc.eligibility_status === 'eligible';
        const rank = rc.pareto_rank ?? null;
        const isOpt = rc.pareto_status === 'pareto_optimal' || rank === 1;
        const allIds = [rc.candidate_id, ...(rc.aggregated_candidate_ids || [])];

        for (const cid of allIds) {
          if (isEligible) {
            rankedCandidateMap.set(cid, {
              pareto_rank: rank ?? 1,
              pareto_front: isOpt ? 1 : (rank ?? 2),
              is_non_dominated: isOpt,
            });
          } else {
            ineligibleCandidateMap.set(cid, rc.exclusion_reason || 'Ineligible');
          }
        }
      }
    }

    return candidates.map((cand) => {
      const propResult = propertyMap.get(cand.candidate_id);
      const structResult = structuralMap.get(cand.candidate_id);

      // NetSolP
      const solResult = propResult?.solubility ?? null;
      const solScore =
        solResult && solResult.status === 'predicted' && solResult.raw_score !== null && Number.isFinite(solResult.raw_score)
          ? solResult.raw_score
          : null;
      const solStatus = solResult ? solResult.status : 'not_evaluated';

      // TmProt
      const tmResult = propResult?.thermostability ?? null;
      const tmScore =
        tmResult && tmResult.status === 'predicted' && tmResult.raw_score !== null && Number.isFinite(tmResult.raw_score)
          ? tmResult.raw_score
          : null;
      const tmStatus = tmResult ? tmResult.status : 'not_evaluated';

      // ESMFold structure status from Colab status response
      const colabStatus = candidateColabStatusMap[cand.candidate_id] || cand.structure_prediction_status || 'unavailable';

      // Structural Evaluation metrics
      const structStatus = structResult ? structResult.status : 'not_available';
      const rmsd =
        structResult && structResult.status === 'evaluated' && structResult.aligned_rmsd !== null && Number.isFinite(structResult.aligned_rmsd)
          ? structResult.aligned_rmsd
          : null;
      const tmLike =
        structResult && structResult.status === 'evaluated' && structResult.tm_score !== null && Number.isFinite(structResult.tm_score)
          ? structResult.tm_score
          : null;
      const alnLen =
        structResult && structResult.status === 'evaluated' && structResult.alignment_length !== null
          ? structResult.alignment_length
          : null;
      const seqId =
        structResult && structResult.status === 'evaluated' && structResult.sequence_identity !== null && Number.isFinite(structResult.sequence_identity)
          ? structResult.sequence_identity
          : null;

      // Mean pLDDT: prefer structuralResult, fallback to candidate structural metrics
      let meanPlddt: number | null = null;
      if (structResult?.mean_plddt !== null && structResult?.mean_plddt !== undefined && Number.isFinite(structResult.mean_plddt)) {
        meanPlddt = structResult.mean_plddt;
      } else if (cand.structural_metrics?.mean_plddt !== null && cand.structural_metrics?.mean_plddt !== undefined && Number.isFinite(cand.structural_metrics.mean_plddt)) {
        meanPlddt = cand.structural_metrics.mean_plddt;
      }

      // Pareto ranking resolution
      const rankedInfo = rankedCandidateMap.get(cand.candidate_id);
      const ineligReason = ineligibleCandidateMap.get(cand.candidate_id);
      let rankingStatus: 'ranked' | 'ineligible' | 'unranked' = 'unranked';
      if (rankedInfo) {
        rankingStatus = 'ranked';
      } else if (ineligReason) {
        rankingStatus = 'ineligible';
      }

      return {
        candidateId: cand.candidate_id,
        candidate: cand,
        sourceModels: cand.source_models || [],
        validationStatus: cand.validation_status || 'pending',
        validationError: cand.validation_error || null,
        duplicateStatus: cand.duplicate_status || false,
        occurrenceCount: cand.occurrence_count || 1,
        identicalToTarget: cand.identical_to_target || false,

        solubilityScore: solScore,
        solubilityStatus: solStatus,
        solubilityProvenance: solResult?.provenance ?? null,

        tmScore: tmScore,
        tmStatus: tmStatus,
        tmProvenance: tmResult?.provenance ?? null,

        colabStructureStatus: colabStatus,

        structuralStatus: structStatus,
        alignedRmsd: rmsd,
        fixedAlignmentTmScore: tmLike,
        alignmentLength: alnLen,
        sequenceIdentity: seqId,
        meanPlddt: meanPlddt,
        structuralWarnings: structResult?.comparison_warnings || [],
        structuralSkipReason: structResult?.skip_reason || null,
        structuralErrorMessage: structResult?.error_message || null,
        evaluatedAt: structResult?.evaluated_at || null,

        paretoRank: rankedInfo ? rankedInfo.pareto_rank : null,
        paretoFront: rankedInfo ? rankedInfo.pareto_front : null,
        isNonDominated: rankedInfo ? rankedInfo.is_non_dominated : false,
        rankingStatus,
        ineligibleReason: ineligReason || null,
        crowdingDistance: rankedInfo ? rankedInfo.crowding_distance : null,
      };
    });
  }, [candidates, propertyBatch, predictionStatus, structuralMap, rankingData]);

  // Filtering
  const filteredRows = useMemo(() => {
    return joinedRows.filter((row) => {
      // 1. Text Search: candidateId or sequence
      if (searchQuery.trim()) {
        const q = searchQuery.trim().toLowerCase();
        const matchesId = row.candidateId.toLowerCase().includes(q);
        const matchesSeq = row.candidate.sequence.toLowerCase().includes(q);
        if (!matchesId && !matchesSeq) return false;
      }

      // 2. Generator Filter
      if (generatorFilter !== 'all') {
        if (generatorFilter === 'multi_model') {
          if (row.sourceModels.length <= 1) return false;
        } else {
          const match = row.sourceModels.some((m) => m.toLowerCase().includes(generatorFilter.toLowerCase()));
          if (!match) return false;
        }
      }

      // 3. Validation Filter
      if (validationFilter !== 'all') {
        if (row.validationStatus !== validationFilter) return false;
      }

      // 4. Structural Status Filter
      if (structuralFilter !== 'all') {
        if (row.structuralStatus !== structuralFilter) return false;
      }

      // 5. Novelty Filter
      if (noveltyFilter !== 'all') {
        if (noveltyFilter === 'novel' && row.identicalToTarget) return false;
        if (noveltyFilter === 'identical' && !row.identicalToTarget) return false;
      }

      // 6. Pareto Status Filter
      if (paretoFilter === 'front_1') {
        if (!row.isNonDominated || row.paretoFront !== 1) return false;
      } else if (paretoFilter === 'ranked') {
        if (row.rankingStatus !== 'ranked') return false;
      } else if (paretoFilter === 'ineligible') {
        if (row.rankingStatus !== 'ineligible') return false;
      }

      return true;
    });
  }, [joinedRows, searchQuery, generatorFilter, validationFilter, structuralFilter, noveltyFilter, paretoFilter]);

  // Sorting
  const sortedRows = useMemo(() => {
    if (sortField === 'original') {
      return filteredRows;
    }

    const items = [...filteredRows];
    items.sort((a, b) => {
      switch (sortField) {
        case 'pareto_rank':
          return compareNumeric(a.paretoRank, b.paretoRank, sortDirection);
        case 'candidate_id':
          return sortDirection === 'asc'
            ? a.candidateId.localeCompare(b.candidateId)
            : b.candidateId.localeCompare(a.candidateId);
        case 'solubility':
          return compareNumeric(a.solubilityScore, b.solubilityScore, sortDirection);
        case 'predicted_tm':
          return compareNumeric(a.tmScore, b.tmScore, sortDirection);
        case 'mean_plddt':
          return compareNumeric(a.meanPlddt, b.meanPlddt, sortDirection);
        case 'fixed_tm_score':
          return compareNumeric(a.fixedAlignmentTmScore, b.fixedAlignmentTmScore, sortDirection);
        case 'rmsd':
          return compareNumeric(a.alignedRmsd, b.alignedRmsd, sortDirection);
        case 'alignment_length':
          return compareNumeric(a.alignmentLength, b.alignmentLength, sortDirection);
        case 'sequence_identity':
          return compareNumeric(a.sequenceIdentity, b.sequenceIdentity, sortDirection);
        case 'occurrences':
          return compareNumeric(a.occurrenceCount, b.occurrenceCount, sortDirection);
        default:
          return 0;
      }
    });
    return items;
  }, [filteredRows, sortField, sortDirection]);

  // Dynamic Summary Counts strictly synced to unique filtered candidate IDs
  const dynamicSummary = useMemo(() => {
    return computeDynamicLeaderboardSummary(filteredRows);
  }, [filteredRows]);

  // Active profile objective keys (to highlight which columns participate in Pareto optimization)
  const activeObjectiveKeys = useMemo(() => {
    if (!rankingData) return new Set<string>();
    const prof = getProfileById(rankingData.profile_id || selectedProfileId);
    return new Set((prof?.objectives ?? []).map((o) => o.name));
  }, [rankingData, selectedProfileId]);

  // Filter backend ranking candidates for scatter projection cleanly without modifying front assignments
  const filteredScatterCandidates = useMemo(() => {
    if (!rankingData?.candidates) return [];
    const activeIds = new Set(filteredRows.map((r) => r.candidateId));
    return rankingData.candidates.filter(
      (rc) =>
        activeIds.has(rc.candidate_id) ||
        (rc.aggregated_candidate_ids || []).some((id) => activeIds.has(id))
    );
  }, [rankingData, filteredRows]);

  const openWhyOptimalForRow = (row: JoinedCandidateLeaderboardRow) => {
    setWhyOptimalTarget({
      candidateId: row.candidateId,
      sourceModels: row.sourceModels,
      paretoFront: row.paretoFront ?? row.paretoRank ?? 1,
      paretoRank: row.paretoRank ?? 1,
      validationStatus: row.validationStatus,
      occurrenceCount: row.occurrenceCount,
      rawObjectives: {
        solubility: row.solubilityScore,
        melting_temperature: row.tmScore,
        mean_plddt: row.meanPlddt,
        fixed_alignment_tm_score: row.fixedAlignmentTmScore,
      },
      auxiliaryMetrics: {
        rmsd: row.alignedRmsd,
        alignmentLength: row.alignmentLength,
        sequenceIdentity: row.sequenceIdentity,
      },
    });
  };

  // Sorting Header Click Handler
  const handleSortClick = (field: SortField) => {
    if (sortField === field) {
      if (sortDirection === 'desc') {
        setSortDirection('asc');
      } else {
        // Reset to original candidate order
        setSortField('original');
        setSortDirection('desc');
      }
    } else {
      setSortField(field);
      // Default to ascending for RMSD and Pareto Rank (lower rank is better); descending for TM-score, solubility, Tm, pLDDT
      if (field === 'rmsd' || field === 'pareto_rank') {
        setSortDirection('asc');
      } else {
        setSortDirection('desc');
      }
    }
  };

  // Row Expand Toggle
  const toggleExpandCandidate = (id: string) => {
    setExpandedCandidateId((prev) => (prev === id ? null : id));
  };

  // Copy Sequence
  const handleCopySequence = (row: JoinedCandidateLeaderboardRow, e?: React.MouseEvent) => {
    e?.stopPropagation();
    navigator.clipboard.writeText(row.candidate.sequence);
    setCopiedCandidateId(row.candidateId);
    setTimeout(() => setCopiedCandidateId(null), 2000);
  };

  // Download FASTA
  const handleDownloadFasta = (row: JoinedCandidateLeaderboardRow, e?: React.MouseEvent) => {
    e?.stopPropagation();
    const header = `>${row.candidateId} | length=${row.candidate.sequence_length} | models=${row.sourceModels.join(',')} | occurrences=${row.occurrenceCount}`;
    const fastaContent = `${header}\n${row.candidate.sequence}\n`;
    const blob = new Blob([fastaContent], { type: 'text/plain;charset=utf-8' });
    const objectUrl = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = objectUrl;
    link.download = `${row.candidateId}.fasta`;
    document.body.appendChild(link);
    try {
      link.click();
    } finally {
      document.body.removeChild(link);
      setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
    }
    setCopiedFastaId(row.candidateId);
    setTimeout(() => setCopiedFastaId(null), 2000);
  };

  // Sort Icon Renderer
  const renderSortIndicator = (field: SortField) => {
    if (sortField !== field) {
      return <ArrowUpDown className="h-3 w-3 text-slate-400 group-hover:text-slate-600 ml-1 inline-block" />;
    }
    return sortDirection === 'asc' ? (
      <ArrowUp className="h-3 w-3 text-blue-600 ml-1 inline-block" />
    ) : (
      <ArrowDown className="h-3 w-3 text-blue-600 ml-1 inline-block" />
    );
  };

  // Generator Badge Helper
  const renderGeneratorBadges = (models: string[]) => {
    return (
      <div className="flex flex-wrap gap-1">
        {models.map((m) => {
          const ml = m.toLowerCase();
          if (ml.includes('proteinsolver')) {
            return (
              <Badge key={m} variant="outline" className="border-purple-200 text-purple-700 bg-purple-50 text-[10px] font-mono px-1 py-0">
                PS
              </Badge>
            );
          }
          if (ml.includes('proteinmpnn')) {
            return (
              <Badge key={m} variant="outline" className="border-blue-200 text-blue-700 bg-blue-50 text-[10px] font-mono px-1 py-0">
                MPNN
              </Badge>
            );
          }
          if (ml.includes('esmif1')) {
            return (
              <Badge key={m} variant="outline" className="border-emerald-200 text-emerald-700 bg-emerald-50 text-[10px] font-mono px-1 py-0">
                ESMIF1
              </Badge>
            );
          }
          return (
            <Badge key={m} variant="outline" className="border-slate-200 text-slate-700 bg-slate-50 text-[10px] font-mono px-1 py-0">
              {m}
            </Badge>
          );
        })}
      </div>
    );
  };

  // Structural Status Badge Helper
  const renderStructuralStatusBadge = (status: string) => {
    switch (status) {
      case 'evaluated':
        return (
          <Badge variant="outline" className="border-emerald-200 text-emerald-700 bg-emerald-50 text-[10px] font-medium">
            Evaluated
          </Badge>
        );
      case 'skipped':
        return (
          <Badge variant="outline" className="border-amber-200 text-amber-700 bg-amber-50 text-[10px] font-medium">
            Skipped
          </Badge>
        );
      case 'failed':
        return (
          <Badge variant="outline" className="border-rose-200 text-rose-700 bg-rose-50 text-[10px] font-medium">
            Failed
          </Badge>
        );
      default:
        return (
          <Badge variant="outline" className="border-slate-200 text-slate-500 bg-slate-50 text-[10px] font-medium">
            Not Available
          </Badge>
        );
    }
  };

  return (
    <Card className="border-slate-200 bg-white shadow-xs">
      <CardHeader className="pb-3 border-b border-slate-100">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Badge variant="outline" className="border-purple-300 text-purple-700 bg-purple-50/60 font-mono text-[10px]">
              Workflow 3
            </Badge>
            <CardTitle className="text-sm font-semibold text-slate-900 flex items-center gap-2">
              <BarChart3 className="h-4 w-4 text-purple-600" />
              Candidate Comparison Leaderboard
            </CardTitle>
          </div>
          <div className="flex items-center gap-2">
            <Badge variant="secondary" className="font-mono text-[10px]">
              {sortedRows.length} of {candidates.length} Candidates
            </Badge>
            {(isFetchingProperties || isFetchingPredictionStatus || isFetchingHydration) && (
              <Badge variant="outline" className="border-blue-200 text-blue-700 bg-blue-50/50 text-[10px] flex items-center gap-1 font-mono">
                <Loader2 className="h-3 w-3 animate-spin" />
                Syncing
              </Badge>
            )}
          </div>
        </div>
        <CardDescription className="text-xs text-slate-500 mt-1">
          Multi-metric comparison and ranking across sequence recovery, biophysical properties, and predicted fold topology.
        </CardDescription>

        {/* Global Scientific Disclaimer */}
        <div className="mt-2.5 p-2.5 rounded-md bg-amber-50/60 border border-amber-200/80 text-[11px] text-amber-900 flex items-start gap-2">
          <Info className="h-3.5 w-3.5 text-amber-600 shrink-0 mt-0.5" />
          <p className="leading-relaxed">
            <strong>Computational Disclaimer:</strong> All displayed property predictions and structural comparisons are computational results.
            They are not experimental validation, biological activity measurements, or proof of protein stability.
          </p>
        </div>

        {/* Data Service Status Ribbon */}
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-100 text-xs">
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-[11px] text-slate-500 font-medium">Data Services:</span>
            {/* Properties Status */}
            <div className="flex items-center gap-1">
              <span className="text-[11px] text-slate-600">Properties:</span>
              {isFetchingProperties ? (
                <span className="text-[10px] text-blue-600 flex items-center gap-0.5">
                  <Loader2 className="h-2.5 w-2.5 animate-spin" /> Fetching
                </span>
              ) : propertyBatch ? (
                <Badge variant="outline" className="border-emerald-200 text-emerald-700 bg-emerald-50/60 text-[10px] py-0 px-1.5 font-mono">
                  {propertyBatch.completed_candidates + propertyBatch.partially_completed_candidates}/{propertyBatch.total_candidates} Loaded
                </Badge>
              ) : propertyError ? (
                <Badge variant="outline" className="border-rose-200 text-rose-700 bg-rose-50/60 text-[10px] py-0 px-1.5 font-mono">
                  Unavailable
                </Badge>
              ) : (
                <span className="text-[11px] text-slate-400 font-mono">—</span>
              )}
            </div>

            {/* ESMFold Colab Status */}
            <div className="flex items-center gap-1">
              <span className="text-[11px] text-slate-600">ESMFold Status:</span>
              {isFetchingPredictionStatus ? (
                <span className="text-[10px] text-blue-600 flex items-center gap-0.5">
                  <Loader2 className="h-2.5 w-2.5 animate-spin" /> Fetching
                </span>
              ) : predictionStatus ? (
                <Badge variant="outline" className="border-blue-200 text-blue-700 bg-blue-50/60 text-[10px] py-0 px-1.5 font-mono">
                  {predictionStatus.structures_predicted}/{predictionStatus.total_candidates} Predicted
                </Badge>
              ) : predictionStatusError ? (
                <Badge variant="outline" className="border-rose-200 text-rose-700 bg-rose-50/60 text-[10px] py-0 px-1.5 font-mono">
                  Unavailable
                </Badge>
              ) : (
                <span className="text-[11px] text-slate-400 font-mono">—</span>
              )}
            </div>

            {/* Structural Evaluations Status */}
            <div className="flex items-center gap-1">
              <span className="text-[11px] text-slate-600">Superposition:</span>
              {structuralEvaluationResult ? (
                <Badge variant="outline" className="border-purple-200 text-purple-700 bg-purple-50/60 text-[10px] py-0 px-1.5 font-mono">
                  {structuralEvaluationResult.evaluated_candidates}/{structuralEvaluationResult.total_candidates} Evaluated
                </Badge>
              ) : isFetchingHydration ? (
                <span className="text-[10px] text-blue-600 flex items-center gap-0.5">
                  <Loader2 className="h-2.5 w-2.5 animate-spin" /> Hydrating
                </span>
              ) : hydratedStructuralResult && hydratedStructuralResult.items.size > 0 ? (
                <div className="flex items-center gap-1">
                  <Badge variant="outline" className="border-purple-200 text-purple-700 bg-purple-50/60 text-[10px] py-0 px-1.5 font-mono">
                    {hydratedStructuralResult.items.size} Hydrated
                  </Badge>
                  {hydratedStructuralResult.retrievalFailureCount > 0 && (
                    <Badge variant="outline" className="border-amber-300 text-amber-800 bg-amber-50 text-[10px] py-0 px-1 font-mono">
                      {hydratedStructuralResult.retrievalFailureCount} Failed
                    </Badge>
                  )}
                </div>
              ) : (
                <div className="flex items-center gap-1">
                  <Badge variant="outline" className="border-slate-200 text-slate-500 bg-slate-50/60 text-[10px] py-0 px-1.5 font-mono">
                    Not Run
                  </Badge>
                  {hydratedStructuralResult && hydratedStructuralResult.retrievalFailureCount > 0 && (
                    <Badge variant="outline" className="border-amber-300 text-amber-800 bg-amber-50 text-[10px] py-0 px-1 font-mono">
                      {hydratedStructuralResult.retrievalFailureCount} Failed
                    </Badge>
                  )}
                </div>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => {
                refetchProperties();
                refetchPredictionStatus();
                if (!structuralEvaluationResult) {
                  refetchHydration();
                }
              }}
              disabled={isFetchingProperties || isFetchingPredictionStatus || isFetchingHydration}
              className="h-7 text-[11px] gap-1 px-2 border-slate-200 text-slate-700 hover:bg-slate-50"
            >
              <RefreshCw className={`h-3 w-3 ${isFetchingProperties || isFetchingPredictionStatus || isFetchingHydration ? 'animate-spin' : ''}`} />
              Refresh Data
            </Button>
          </div>
        </div>

        {/* Profile Switcher & Ranking Run Summary Banner */}
        <div className="mt-3 p-3 rounded-lg border border-indigo-100 bg-indigo-50/40 space-y-2.5">
          <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
            <div>
              <div className="text-xs font-semibold text-slate-900 flex items-center gap-2">
                <Award className="h-4 w-4 text-indigo-600" />
                <span>Optimization Profile:</span>
                <span className="font-semibold text-indigo-700">
                  {getProfileById(selectedProfileId)?.name}
                </span>
              </div>
              <p className="text-[11px] text-slate-500 mt-0.5">
                {getProfileById(selectedProfileId)?.description}
              </p>
            </div>

            {/* Profile Selector Tabs */}
            <div className="flex flex-wrap items-center gap-1.5 shrink-0">
              {getAllProfiles().map((prof) => {
                const isSelected = prof.profile_id === selectedProfileId;
                return (
                  <Button
                    key={prof.profile_id}
                    size="sm"
                    variant={isSelected ? 'default' : 'outline'}
                    onClick={() => {
                      setSelectedProfileId(prof.profile_id);
                    }}
                    className={`h-7 text-xs px-2.5 ${
                      isSelected
                        ? 'bg-indigo-600 hover:bg-indigo-700 text-white font-medium'
                        : 'text-slate-700 border-slate-300 hover:bg-white bg-white'
                    }`}
                  >
                    {prof.name.replace(' Dual-Objective', '').replace(' Four-Objective', '')}
                  </Button>
                );
              })}
            </div>
          </div>

          {/* Ranking Snapshot Status */}
          <div className="pt-2 border-t border-indigo-100 flex flex-wrap items-center justify-between gap-2 text-xs">
            <div className="flex flex-wrap items-center gap-3">
              <span className="text-[11px] font-medium text-slate-700 flex items-center gap-1">
                <Layers className="h-3.5 w-3.5 text-indigo-500" />
                Pareto Snapshot:
              </span>
              {isFetchingRanking ? (
                <span className="text-[11px] text-indigo-600 flex items-center gap-1 font-mono">
                  <Loader2 className="h-3 w-3 animate-spin" /> Querying ranking...
                </span>
              ) : rankingData ? (
                <div className="flex flex-wrap items-center gap-2 font-mono text-[11px]">
                  <Badge variant="outline" className="border-indigo-300 text-indigo-800 bg-white shadow-2xs">
                    Run ID: {rankingData.ranking_run_id || 'persisted'}
                  </Badge>
                  <Badge variant="outline" className="border-emerald-300 text-emerald-800 bg-emerald-50">
                    {rankingData.eligible_candidates_count} Eligible
                  </Badge>
                  <Badge variant="outline" className="border-indigo-200 text-indigo-700 bg-white">
                    {rankingData.total_fronts} Front(s)
                  </Badge>
                  {rankingData.ineligible_candidates_count > 0 && (
                    <Badge variant="outline" className="border-slate-300 text-slate-700 bg-white">
                      {rankingData.ineligible_candidates_count} Ineligible
                    </Badge>
                  )}
                  {rankingData.is_stale ? (
                    <Badge variant="outline" className="border-amber-300 text-amber-800 bg-amber-50">
                      Stale
                    </Badge>
                  ) : (
                    <Badge variant="outline" className="border-emerald-300 text-emerald-800 bg-emerald-50">
                      Fresh
                    </Badge>
                  )}
                </div>
              ) : (
                <span className="text-[11px] text-slate-500 italic">
                  No persisted ranking found for this profile.
                </span>
              )}
            </div>

            <div className="flex items-center gap-2">
              <Button
                size="sm"
                variant="ghost"
                onClick={() => refetchRanking()}
                disabled={isFetchingRanking}
                className="h-6 text-[11px] px-2 text-indigo-700 hover:text-indigo-900 hover:bg-indigo-100/60 gap-1"
                title="Refresh Pareto ranking from backend"
              >
                <RefreshCw className={`h-3 w-3 ${isFetchingRanking ? 'animate-spin' : ''}`} />
                Refresh Ranking
              </Button>
            </div>
          </div>
        </div>
      </CardHeader>

      <CardContent className="pt-4 space-y-4">
        {/* Optimal Candidates Dynamic Summary Cards */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
          <div className="min-w-0 p-3 rounded-lg border border-slate-200 bg-white shadow-2xs">
            <div className="text-[11px] font-medium text-slate-500 uppercase tracking-wider">
              Candidates Evaluated
            </div>
            <div className="text-xl font-bold text-slate-900 mt-0.5 font-mono">
              {dynamicSummary.totalUniqueCandidates}
            </div>
            <div className="text-[10px] text-slate-500 mt-0.5">
              Unique in view ({dynamicSummary.rankedEligibleCount} ranked • {candidates.length} total cohort)
            </div>
          </div>

          <div className="p-3 rounded-lg border border-emerald-200 bg-emerald-50/40 shadow-2xs">
            <div className="text-[11px] font-medium text-emerald-800 uppercase tracking-wider flex items-center gap-1">
              <Award className="h-3.5 w-3.5 text-emerald-600" />
              Front 1 (Optimal)
            </div>
            <div className="text-xl font-bold text-emerald-700 mt-0.5 font-mono">
              {dynamicSummary.front1Count}
            </div>
            <div className="text-[10px] text-emerald-700/80 mt-0.5">
              Non-dominated under active profile
            </div>
          </div>

          <div className="p-3 rounded-lg border border-indigo-200 bg-indigo-50/40 shadow-2xs">
            <div className="text-[11px] font-medium text-indigo-800 uppercase tracking-wider flex items-center gap-1">
              <Layers className="h-3.5 w-3.5 text-indigo-600" />
              Pareto Fronts
            </div>
            <div className="text-xl font-bold text-indigo-700 mt-0.5 font-mono">
              {dynamicSummary.distinctFrontsCount}
            </div>
            <div className="text-[10px] text-indigo-700/80 mt-0.5">
              {rankingData ? `Cohort total: ${rankingData.total_fronts} front(s)` : 'Awaiting ranking snapshot'}
            </div>
          </div>

          <div className="p-3 rounded-lg border border-slate-200 bg-white shadow-2xs">
            <div className="text-[11px] font-medium text-slate-500 uppercase tracking-wider flex items-center gap-1">
              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
              Passing Validation
            </div>
            <div className="text-xl font-bold text-slate-900 mt-0.5 font-mono">
              {dynamicSummary.passingValidationCount}
            </div>
            <div className="text-[10px] text-slate-500 mt-0.5">
              Canonical 20-AA sequence checks
            </div>
          </div>
        </div>

        {/* Understanding Pareto Ranking & Optimization Direction Indicators */}
        <ParetoExplanationCard
          rankingData={rankingData}
          selectedProfileId={selectedProfileId}
          showMetricRoleBreakdown={true}
        />

        {/* Pareto Trade-Off Visualization */}
        {rankingData && rankingData.candidates && rankingData.candidates.length > 0 && (
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-700 flex items-center gap-1.5">
                <BarChart3 className="h-3.5 w-3.5 text-indigo-600" />
                Pareto Trade-Off Visualization
              </span>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => setShowScatterPlot((prev) => !prev)}
                className="h-7 text-[11px] px-2.5"
              >
                {showScatterPlot ? 'Hide Scatter Plot' : 'Show Scatter Plot'}
              </Button>
            </div>
            {showScatterPlot && (
              <ParetoScatterPlot
                candidates={filteredScatterCandidates}
                profileId={rankingData.profile_id || selectedProfileId}
              />
            )}
          </div>
        )}

        {/* Partial Structural History Retrieval Warning */}
        {!structuralEvaluationResult && hydratedStructuralResult && hydratedStructuralResult.retrievalFailureCount > 0 && (
          <Alert variant="warning" className="border-amber-200 bg-amber-50/70 text-amber-900">
            <AlertTriangle className="h-4 w-4 text-amber-600" />
            <AlertTitle className="text-xs font-semibold text-amber-900">
              Structural Evaluation History Retrieval Incomplete
            </AlertTitle>
            <AlertDescription className="text-xs text-amber-800 space-y-1 mt-1">
              <p>
                Could not retrieve stored structural evaluation history for{' '}
                <strong>
                  {hydratedStructuralResult.retrievalFailureCount} candidate{hydratedStructuralResult.retrievalFailureCount > 1 ? 's' : ''}
                </strong>{' '}
                due to a server or network failure. These candidates are temporarily marked as unavailable. This is distinct from candidates that have not yet been evaluated.
              </p>
              {hydratedStructuralResult.retrievalErrorSummary && (
                <p className="text-[11px] text-amber-700 font-mono">
                  Reason: {hydratedStructuralResult.retrievalErrorSummary}
                </p>
              )}
            </AlertDescription>
          </Alert>
        )}

        {/* Search & Filters Bar */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-2.5">
          {/* Text Search */}
          <div className="relative">
            <Search className="h-3.5 w-3.5 absolute left-2.5 top-2.5 text-slate-400" />
            <input
              type="text"
              placeholder="Search ID or sequence..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full pl-8 pr-3 py-1.5 text-xs rounded-md border border-slate-200 focus:outline-none focus:ring-1 focus:ring-blue-500 bg-white"
            />
          </div>

          {/* Generator Filter */}
          <div>
            <select
              value={generatorFilter}
              onChange={(e) => setGeneratorFilter(e.target.value)}
              className="w-full px-2.5 py-1.5 text-xs rounded-md border border-slate-200 focus:outline-none focus:ring-1 focus:ring-blue-500 bg-white text-slate-700"
            >
              <option value="all">All Models</option>
              <option value="proteinsolver">ProteinSolver</option>
              <option value="proteinmpnn">ProteinMPNN</option>
              <option value="esmif1">ESM-IF1</option>
              <option value="multi_model">Multi-Model Consensus</option>
            </select>
          </div>

          {/* Pareto Status Filter */}
          <div>
            <select
              value={paretoFilter}
              onChange={(e) => setParetoFilter(e.target.value as any)}
              className="w-full px-2.5 py-1.5 text-xs rounded-md border border-slate-200 focus:outline-none focus:ring-1 focus:ring-indigo-500 bg-white text-slate-700 font-medium"
            >
              <option value="all">All Pareto Ranks</option>
              <option value="front_1">Pareto Optimal (Front 1)</option>
              <option value="ranked">Ranked Candidates</option>
              <option value="ineligible">Ineligible Only</option>
            </select>
          </div>

          {/* Structural Status Filter */}
          <div>
            <select
              value={structuralFilter}
              onChange={(e) => setStructuralFilter(e.target.value)}
              className="w-full px-2.5 py-1.5 text-xs rounded-md border border-slate-200 focus:outline-none focus:ring-1 focus:ring-blue-500 bg-white text-slate-700"
            >
              <option value="all">All Structural States</option>
              <option value="evaluated">Evaluated Only</option>
              <option value="skipped">Skipped Only</option>
              <option value="failed">Failed Only</option>
              <option value="not_available">Not Available</option>
            </select>
          </div>

          {/* Validation Filter */}
          <div>
            <select
              value={validationFilter}
              onChange={(e) => setValidationFilter(e.target.value)}
              className="w-full px-2.5 py-1.5 text-xs rounded-md border border-slate-200 focus:outline-none focus:ring-1 focus:ring-blue-500 bg-white text-slate-700"
            >
              <option value="all">All Validation States</option>
              <option value="valid">Valid Sequence</option>
              <option value="invalid">Invalid Sequence</option>
              <option value="pending">Pending Validation</option>
            </select>
          </div>

          {/* Novelty Filter */}
          <div>
            <select
              value={noveltyFilter}
              onChange={(e) => setNoveltyFilter(e.target.value)}
              className="w-full px-2.5 py-1.5 text-xs rounded-md border border-slate-200 focus:outline-none focus:ring-1 focus:ring-blue-500 bg-white text-slate-700"
            >
              <option value="all">All Variants</option>
              <option value="novel">Different from Target</option>
              <option value="identical">Identical to Target</option>
            </select>
          </div>
        </div>

        {/* Active Sort Banner */}
        <div className="flex flex-wrap items-center justify-between text-[11px] text-slate-500 px-1">
          <div>
            {sortField === 'original' ? (
              <span>Sort: <strong className="text-slate-700">Original Sampling Order</strong></span>
            ) : (
              <span>
                Sorted by: <strong className="text-slate-700 capitalize">{sortField.replace(/_/g, ' ')}</strong> (
                {sortDirection === 'asc' ? 'Ascending' : 'Descending'})
              </span>
            )}
          </div>
          {sortField !== 'original' && (
            <button
              onClick={() => {
                setSortField('original');
                setSortDirection('desc');
              }}
              className="text-blue-600 hover:text-blue-800 underline cursor-pointer"
            >
              Reset to original order
            </button>
          )}
        </div>

        {/* Leaderboard Table Container with Horizontal Scroll */}
        <div className="border border-slate-200 rounded-lg overflow-x-auto bg-white shadow-xs">
          <table className="w-full text-left text-xs border-collapse min-w-[1050px]">
            <thead className="bg-slate-50 text-slate-600 border-b border-slate-200 font-semibold select-none">
              <tr>
                <th className="py-2.5 px-3 w-8"></th>
                <th
                  onClick={() => handleSortClick('candidate_id')}
                  className="py-2.5 px-3 cursor-pointer group hover:bg-slate-100 transition-colors"
                >
                  <div className="flex items-center">
                    <span>Candidate ID</span>
                    {renderSortIndicator('candidate_id')}
                  </div>
                </th>
                <th
                  onClick={() => handleSortClick('pareto_rank')}
                  className="py-2.5 px-3 cursor-pointer group hover:bg-slate-100 transition-colors text-center"
                  title="Pareto non-dominated rank and front assignment under selected profile"
                >
                  <div className="flex items-center justify-center">
                    <span>Pareto Rank</span>
                    {renderSortIndicator('pareto_rank')}
                  </div>
                </th>
                <th className="py-2.5 px-3">Models</th>
                <th className="py-2.5 px-2">Val</th>
                <th className="py-2.5 px-2">Dup</th>
                <th
                  onClick={() => handleSortClick('occurrences')}
                  className="py-2.5 px-2 cursor-pointer group hover:bg-slate-100 transition-colors text-right"
                >
                  <div className="flex items-center justify-end">
                    <span>Occ</span>
                    {renderSortIndicator('occurrences')}
                  </div>
                </th>
                <th
                  onClick={() => handleSortClick('solubility')}
                  className="py-2.5 px-3 cursor-pointer group hover:bg-slate-100 transition-colors text-right"
                  title="NetSolP predicted aqueous solubility propensity in E. coli [0.0 - 1.0]. Higher indicates greater predicted solubility."
                >
                  <div className="flex items-center justify-end gap-1">
                    <span>Solubility [0–1]</span>
                    {activeObjectiveKeys.has('solubility') && (
                      <span className="text-[9px] font-mono text-emerald-700">(↑)</span>
                    )}
                    {renderSortIndicator('solubility')}
                  </div>
                </th>
                <th
                  onClick={() => handleSortClick('predicted_tm')}
                  className="py-2.5 px-3 cursor-pointer group hover:bg-slate-100 transition-colors text-right"
                  title="TmProt predicted protein melting temperature (°C). Higher indicates greater thermal stability."
                >
                  <div className="flex items-center justify-end gap-1">
                    <span>Pred Tm (°C)</span>
                    {activeObjectiveKeys.has('melting_temperature') && (
                      <span className="text-[9px] font-mono text-emerald-700">(↑)</span>
                    )}
                    {renderSortIndicator('predicted_tm')}
                  </div>
                </th>
                <th className="py-2.5 px-2 text-center" title="ESMFold Colab structure import status">
                  <span>3D Pred</span>
                </th>
                <th
                  onClick={() => handleSortClick('mean_plddt')}
                  className="py-2.5 px-3 cursor-pointer group hover:bg-slate-100 transition-colors text-right"
                  title="ESMFold computational local structure confidence (mean pLDDT) [0 - 100]. Higher indicates higher confidence."
                >
                  <div className="flex items-center justify-end gap-1">
                    <span>pLDDT [0–100]</span>
                    {activeObjectiveKeys.has('mean_plddt') && (
                      <span className="text-[9px] font-mono text-emerald-700">(↑)</span>
                    )}
                    {renderSortIndicator('mean_plddt')}
                  </div>
                </th>
                <th
                  onClick={() => handleSortClick('fixed_tm_score')}
                  className="py-2.5 px-3 cursor-pointer group hover:bg-slate-100 transition-colors text-right"
                  title="Fixed-alignment TM-like score [0.0 - 1.0] after Kabsch superposition (distinct from TM-align). Higher indicates closer fold congruence."
                >
                  <div className="flex items-center justify-end gap-1">
                    <span>TM-like [0–1]</span>
                    {activeObjectiveKeys.has('fixed_alignment_tm_score') && (
                      <span className="text-[9px] font-mono text-emerald-700">(↑)</span>
                    )}
                    {renderSortIndicator('fixed_tm_score')}
                  </div>
                </th>
                <th
                  onClick={() => handleSortClick('rmsd')}
                  className="py-2.5 px-3 cursor-pointer group hover:bg-slate-100 transition-colors text-right"
                  title="C-alpha RMSD in Ångströms after optimal Kabsch superposition. Auxiliary informational metric only (not used in Pareto ranking)."
                >
                  <div className="flex items-center justify-end gap-1">
                    <span>RMSD (Å)</span>
                    <span className="text-[9px] font-normal text-slate-400">(Aux)</span>
                    {renderSortIndicator('rmsd')}
                  </div>
                </th>
                <th
                  onClick={() => handleSortClick('alignment_length')}
                  className="py-2.5 px-2 cursor-pointer group hover:bg-slate-100 transition-colors text-right"
                  title="Mutually resolved C-alpha residue pairs evaluated"
                >
                  <div className="flex items-center justify-end">
                    <span>Pairs</span>
                    {renderSortIndicator('alignment_length')}
                  </div>
                </th>
                <th
                  onClick={() => handleSortClick('sequence_identity')}
                  className="py-2.5 px-3 cursor-pointer group hover:bg-slate-100 transition-colors text-right"
                  title="Target-normalized sequence identity (% over target length)"
                >
                  <div className="flex items-center justify-end">
                    <span>Seq Id (%)</span>
                    {renderSortIndicator('sequence_identity')}
                  </div>
                </th>
                <th className="py-2.5 px-3 text-center" title="Explanation for Front 1 Pareto-optimal candidates">
                  <span>Explain</span>
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 text-slate-700">
              {sortedRows.length === 0 ? (
                <tr>
                  <td colSpan={16} className="py-8 px-4 text-center text-slate-500">
                    <AlertCircle className="h-6 w-6 text-slate-400 mx-auto mb-2" />
                    <p className="font-medium text-xs text-slate-700">No candidates match current filters.</p>
                    <p className="text-[11px] text-slate-400 mt-1">Try adjusting the search query or resetting filters.</p>
                  </td>
                </tr>
              ) : (
                sortedRows.map((row) => {
                  const isExpanded = expandedCandidateId === row.candidateId;
                  return (
                    <React.Fragment key={row.candidateId}>
                      <tr
                        onClick={() => toggleExpandCandidate(row.candidateId)}
                        className={`hover:bg-slate-50/80 transition-colors cursor-pointer ${
                          isExpanded ? 'bg-purple-50/30' : ''
                        }`}
                      >
                        {/* Expand Icon */}
                        <td className="py-2 px-3 text-slate-400">
                          {isExpanded ? (
                            <ChevronDown className="h-3.5 w-3.5 text-purple-600" />
                          ) : (
                            <ChevronRight className="h-3.5 w-3.5 text-slate-400" />
                          )}
                        </td>

                        {/* Candidate ID */}
                        <td className="py-2 px-3 font-mono text-[11px] font-semibold text-slate-900 whitespace-nowrap">
                          {row.candidateId}
                        </td>

                        {/* Pareto Rank & Front */}
                        <td className="py-2 px-3 text-center whitespace-nowrap">
                          {row.rankingStatus === 'ranked' ? (
                            row.isNonDominated || row.paretoFront === 1 ? (
                              <Badge className="bg-emerald-600 hover:bg-emerald-700 text-white font-mono text-[10px] px-2 py-0.5 shadow-2xs font-semibold">
                                Rank {row.paretoRank} • Front 1 (Optimal)
                              </Badge>
                            ) : (
                              <Badge variant="outline" className="border-indigo-300 text-indigo-700 bg-indigo-50 font-mono text-[10px] px-1.5 py-0.5 font-medium">
                                Rank {row.paretoRank} • Front {row.paretoFront}
                              </Badge>
                            )
                          ) : row.rankingStatus === 'ineligible' ? (
                            <Badge variant="outline" className="border-amber-300 text-amber-800 bg-amber-50 font-mono text-[10px] px-1.5 py-0.5" title={row.ineligibleReason || 'Ineligible'}>
                              Ineligible
                            </Badge>
                          ) : (
                            <span className="text-slate-400 font-mono text-[11px]">—</span>
                          )}
                        </td>

                        {/* Source Models */}
                        <td className="py-2 px-3 whitespace-nowrap">
                          {renderGeneratorBadges(row.sourceModels)}
                        </td>

                        {/* Validation */}
                        <td className="py-2 px-2 whitespace-nowrap">
                          {row.validationStatus === 'valid' ? (
                            <span className="text-emerald-600 text-[11px] font-medium">Valid</span>
                          ) : row.validationStatus === 'invalid' ? (
                            <span className="text-rose-600 text-[11px] font-medium">Invalid</span>
                          ) : (
                            <span className="text-amber-600 text-[11px] font-medium">Pending</span>
                          )}
                        </td>

                        {/* Duplicate */}
                        <td className="py-2 px-2 whitespace-nowrap text-[11px]">
                          {row.duplicateStatus ? (
                            <span className="text-purple-600 font-medium">Yes</span>
                          ) : (
                            <span className="text-slate-400">No</span>
                          )}
                        </td>

                        {/* Occurrences */}
                        <td className="py-2 px-2 font-mono text-right text-[11px] text-slate-700">
                          {row.occurrenceCount}
                        </td>

                        {/* Solubility (NetSolP) */}
                        <td className="py-2 px-3 font-mono text-right text-[11px]">
                          {row.solubilityScore !== null ? (
                            <span className="text-slate-800 font-medium">{row.solubilityScore.toFixed(3)}</span>
                          ) : row.solubilityStatus === 'failed' ? (
                            <span className="text-rose-600 text-[10px]">Failed</span>
                          ) : row.solubilityStatus === 'skipped' ? (
                            <span className="text-amber-600 text-[10px]">Skipped</span>
                          ) : (
                            <span className="text-slate-300">—</span>
                          )}
                        </td>

                        {/* Predicted Tm (TmProt) */}
                        <td className="py-2 px-3 font-mono text-right text-[11px]">
                          {row.tmScore !== null ? (
                            <span className="text-slate-800 font-medium">{row.tmScore.toFixed(1)} °C</span>
                          ) : row.tmStatus === 'failed' ? (
                            <span className="text-rose-600 text-[10px]">Failed</span>
                          ) : row.tmStatus === 'skipped' ? (
                            <span className="text-amber-600 text-[10px]">Skipped</span>
                          ) : (
                            <span className="text-slate-300">—</span>
                          )}
                        </td>

                        {/* Structure Status */}
                        <td className="py-2 px-2 text-center whitespace-nowrap">
                          {row.colabStructureStatus === 'completed' || row.colabStructureStatus === 'imported' ? (
                            <Badge variant="outline" className="border-emerald-200 text-emerald-700 bg-emerald-50 text-[9px] px-1 py-0 font-medium">
                              Imported
                            </Badge>
                          ) : row.colabStructureStatus === 'pending' ? (
                            <Badge variant="outline" className="border-blue-200 text-blue-700 bg-blue-50 text-[9px] px-1 py-0 font-medium">
                              Pending
                            </Badge>
                          ) : row.colabStructureStatus === 'failed' ? (
                            <Badge variant="outline" className="border-rose-200 text-rose-700 bg-rose-50 text-[9px] px-1 py-0 font-medium">
                              Failed
                            </Badge>
                          ) : (
                            <span className="text-slate-300 text-[10px]">—</span>
                          )}
                        </td>

                        {/* Mean pLDDT */}
                        <td className="py-2 px-3 font-mono text-right text-[11px]">
                          {row.meanPlddt !== null ? (
                            <span className="text-slate-800 font-medium">{row.meanPlddt.toFixed(1)}</span>
                          ) : (
                            <span className="text-slate-300">—</span>
                          )}
                        </td>

                        {/* Fixed-Alignment TM-Score */}
                        <td className="py-2 px-3 font-mono text-right text-[11px]">
                          {row.fixedAlignmentTmScore !== null ? (
                            <span className="text-indigo-700 font-semibold">{row.fixedAlignmentTmScore.toFixed(3)}</span>
                          ) : (
                            <span className="text-slate-300">—</span>
                          )}
                        </td>

                        {/* C-alpha RMSD */}
                        <td className="py-2 px-3 font-mono text-right text-[11px]">
                          {row.alignedRmsd !== null ? (
                            <span className="text-slate-800 font-medium">{row.alignedRmsd.toFixed(2)} Å</span>
                          ) : (
                            <span className="text-slate-300">—</span>
                          )}
                        </td>

                        {/* Alignment Length */}
                        <td className="py-2 px-2 font-mono text-right text-[11px]">
                          {row.alignmentLength !== null ? (
                            <span>{row.alignmentLength}</span>
                          ) : (
                            <span className="text-slate-300">—</span>
                          )}
                        </td>

                        {/* Target-Normalized Sequence Identity */}
                        <td className="py-2 px-3 font-mono text-right text-[11px]">
                          {row.sequenceIdentity !== null ? (
                            <span className="text-slate-800 font-medium">{(row.sequenceIdentity * 100).toFixed(1)}%</span>
                          ) : (
                            <span className="text-slate-300">—</span>
                          )}
                        </td>

                        {/* Why Optimal? Explanation Action */}
                        <td className="py-2 px-3 text-center whitespace-nowrap">
                          {row.rankingStatus === 'ranked' && (row.isNonDominated || row.paretoFront === 1) ? (
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              onClick={(e) => {
                                e.stopPropagation();
                                openWhyOptimalForRow(row);
                              }}
                              className="h-6 px-2 text-[10px] gap-1 border-emerald-300 bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
                              title="Inspect why this candidate is on Pareto Front 1"
                            >
                              <Sparkles className="h-3 w-3" />
                              Why Optimal?
                            </Button>
                          ) : row.rankingStatus === 'ranked' ? (
                            <span className="text-[10px] text-slate-400 font-mono">Front {row.paretoFront}</span>
                          ) : (
                            <span className="text-[10px] text-slate-300">—</span>
                          )}
                        </td>
                      </tr>

                      {/* Expandable Deep-Dive Inspection Panel */}
                      {isExpanded && (
                        <tr className="bg-slate-50/90 border-b border-slate-200">
                          <td colSpan={16} className="p-4 space-y-4">
                            <div className="bg-white rounded-lg border border-slate-200 p-4 shadow-2xs space-y-4">
                              {/* Header & Quick Actions */}
                              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 border-b border-slate-100 pb-3">
                                <div>
                                  <div className="flex items-center gap-2">
                                    <h4 className="font-mono text-xs font-bold text-slate-900">{row.candidateId}</h4>
                                    {renderStructuralStatusBadge(row.structuralStatus)}
                                    {row.identicalToTarget ? (
                                      <Badge variant="outline" className="border-amber-200 text-amber-700 bg-amber-50 text-[10px]">
                                        Identical to Target
                                      </Badge>
                                    ) : (
                                      <Badge variant="outline" className="border-blue-200 text-blue-700 bg-blue-50 text-[10px]">
                                        Novel Variant
                                      </Badge>
                                    )}
                                  </div>
                                  <p className="text-[11px] text-slate-500 mt-0.5">
                                    Length: {row.candidate.sequence_length} AA | Generation: {row.candidate.generation_types?.join(', ') || 'ordinary'} | Occurrence: {row.occurrenceCount}x
                                  </p>
                                </div>

                                <div className="flex items-center gap-2">
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    onClick={(e) => handleCopySequence(row, e)}
                                    className="h-7 text-xs gap-1 border-slate-300 text-slate-700"
                                  >
                                    {copiedCandidateId === row.candidateId ? (
                                      <>
                                        <Check className="h-3 w-3 text-emerald-600" />
                                        Copied
                                      </>
                                    ) : (
                                      <>
                                        <Copy className="h-3 w-3" />
                                        Copy Sequence
                                      </>
                                    )}
                                  </Button>
                                  <Button
                                    variant="outline"
                                    size="sm"
                                    onClick={(e) => handleDownloadFasta(row, e)}
                                    className="h-7 text-xs gap-1 border-slate-300 text-slate-700"
                                  >
                                    {copiedFastaId === row.candidateId ? (
                                      <>
                                        <Check className="h-3 w-3 text-emerald-600" />
                                        Saved
                                      </>
                                    ) : (
                                      <>
                                        <Download className="h-3 w-3" />
                                        Download FASTA
                                      </>
                                    )}
                                  </Button>
                                </div>
                              </div>

                              {/* Pareto Multi-Objective Ranking Status Card */}
                              <div className="p-3 rounded-md bg-indigo-50/50 border border-indigo-200/80 text-xs space-y-1.5">
                                <div className="font-semibold text-slate-800 flex items-center justify-between">
                                  <div className="flex items-center gap-1.5 text-indigo-950">
                                    <Award className="h-4 w-4 text-indigo-600" />
                                    <span>Pareto Optimization Status ({getProfileById(selectedProfileId)?.name})</span>
                                  </div>
                                  <div className="flex items-center gap-2">
                                    {row.rankingStatus === 'ranked' && (row.isNonDominated || row.paretoFront === 1) && (
                                      <Button
                                        type="button"
                                        size="sm"
                                        variant="outline"
                                        onClick={() => openWhyOptimalForRow(row)}
                                        className="h-6 px-2 text-[10px] gap-1 border-emerald-300 bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
                                      >
                                        <Sparkles className="h-3 w-3" />
                                        Why Optimal?
                                      </Button>
                                    )}
                                    {row.rankingStatus === 'ranked' ? (
                                      <Badge className={row.isNonDominated || row.paretoFront === 1 ? 'bg-emerald-600 text-white font-mono text-[10px]' : 'bg-indigo-600 text-white font-mono text-[10px]'}>
                                        {row.isNonDominated || row.paretoFront === 1 ? 'Pareto Optimal (Front 1)' : `Front ${row.paretoFront}`}
                                      </Badge>
                                    ) : row.rankingStatus === 'ineligible' ? (
                                    <Badge variant="outline" className="border-amber-300 text-amber-800 bg-amber-50 font-mono text-[10px]">
                                      Ineligible
                                    </Badge>
                                    ) : (
                                      <Badge variant="outline" className="border-slate-300 text-slate-600 bg-white font-mono text-[10px]">
                                        Unranked
                                      </Badge>
                                    )}
                                  </div>
                                </div>
                                {row.rankingStatus === 'ranked' ? (
                                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1 text-[11px] text-slate-700 font-mono">
                                    <div>Rank: <span className="font-bold text-slate-900">{row.paretoRank}</span></div>
                                    <div>Front: <span className="font-bold text-slate-900">{row.paretoFront}</span></div>
                                    <div>Non-Dominated: <span className="font-bold text-slate-900">{row.isNonDominated || row.paretoFront === 1 ? 'True' : 'False'}</span></div>
                                    <div>Crowding Dist: <span className="font-bold text-slate-900">{row.crowdingDistance !== null && row.crowdingDistance !== undefined ? Number(row.crowdingDistance).toFixed(4) : '—'}</span></div>
                                  </div>
                                ) : row.rankingStatus === 'ineligible' ? (
                                  <div className="text-[11px] text-amber-800 pt-0.5">
                                    <span className="font-semibold">Ineligible Reason:</span> {row.ineligibleReason || 'Missing required biophysical or structural metrics.'}
                                  </div>
                                ) : (
                                  <div className="text-[11px] text-slate-500 italic pt-0.5">
                                    Candidate has not been ranked under active profile {getProfileById(selectedProfileId)?.name}.
                                  </div>
                                )}
                              </div>

                              {/* Sequence Display */}
                              <div>
                                <div className="text-[11px] font-semibold text-slate-600 mb-1 flex items-center justify-between">
                                  <span>Canonical Amino Acid Sequence</span>
                                  <span className="font-mono text-slate-400 font-normal">20 canonical alphabet</span>
                                </div>
                                <div className="p-2.5 rounded bg-slate-950 text-slate-100 font-mono text-[11px] tracking-wider break-all select-all leading-relaxed max-h-28 overflow-y-auto">
                                  {row.candidate.sequence}
                                </div>
                              </div>

                              {/* Two-Column Deep-Dive Metrics Grid */}
                              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-1 text-xs">
                                {/* Left Column: Biophysical Properties & Generators */}
                                <div className="space-y-3">
                                  {/* Property Predictions */}
                                  <div className="p-3 rounded-md bg-slate-50 border border-slate-200">
                                    <div className="font-semibold text-slate-800 mb-2 flex items-center gap-1.5">
                                      <Droplets className="h-3.5 w-3.5 text-blue-600" />
                                      Predicted Biophysical Properties
                                    </div>
                                    <div className="space-y-1.5 text-[11px]">
                                      <div className="flex justify-between">
                                        <span className="text-slate-500">Predicted Aqueous Solubility (E. coli):</span>
                                        <span className="font-mono font-semibold text-slate-800">
                                          {row.solubilityScore !== null ? `${row.solubilityScore.toFixed(3)} / 1.0` : '—'}
                                        </span>
                                      </div>
                                      <div className="flex justify-between">
                                        <span className="text-slate-500">Solubility Status:</span>
                                        <span className="capitalize font-medium text-slate-700">{row.solubilityStatus}</span>
                                      </div>
                                      <div className="flex justify-between">
                                        <span className="text-slate-500">Predicted Melting Temperature (Tm):</span>
                                        <span className="font-mono font-semibold text-slate-800">
                                          {row.tmScore !== null ? `${row.tmScore.toFixed(1)} °C` : '—'}
                                        </span>
                                      </div>
                                      <div className="flex justify-between">
                                        <span className="text-slate-500">Thermostability Status:</span>
                                        <span className="capitalize font-medium text-slate-700">{row.tmStatus}</span>
                                      </div>
                                    </div>
                                  </div>

                                  {/* Generator Native Scores */}
                                  <div className="p-3 rounded-md bg-slate-50 border border-slate-200">
                                    <div className="font-semibold text-slate-800 mb-2 flex items-center gap-1.5">
                                      <Dna className="h-3.5 w-3.5 text-purple-600" />
                                      Native Model Sampling Scores
                                    </div>
                                    <p className="text-[10px] text-slate-400 mb-2">
                                      Scores reflect native model loss / log-likelihood. Scales differ per model architecture and are not directly comparable.
                                    </p>
                                    <div className="space-y-1 text-[11px]">
                                      {Object.entries(row.candidate.model_scores || {}).map(([modelKey, val]) => (
                                        <div key={modelKey} className="flex justify-between font-mono">
                                          <span className="text-slate-600 capitalize">{modelKey}:</span>
                                          <span className="font-semibold text-slate-800">
                                            {val !== null && val !== undefined ? val.toFixed(4) : '—'}
                                          </span>
                                        </div>
                                      ))}
                                    </div>
                                  </div>
                                </div>

                                {/* Right Column: 3D Structural Metrics & Superposition */}
                                <div className="space-y-3">
                                  <div className="p-3 rounded-md bg-slate-50 border border-slate-200">
                                    <div className="font-semibold text-slate-800 mb-2 flex items-center gap-1.5">
                                      <Compass className="h-3.5 w-3.5 text-indigo-600" />
                                      Rigid-Body Superposition Metrics
                                    </div>
                                    <div className="space-y-1.5 text-[11px]">
                                      <div className="flex justify-between">
                                        <span className="text-slate-500">Fixed-Alignment TM-Score:</span>
                                        <span className="font-mono font-bold text-indigo-700">
                                          {row.fixedAlignmentTmScore !== null ? `${row.fixedAlignmentTmScore.toFixed(4)} / 1.0` : '—'}
                                        </span>
                                      </div>
                                      <div className="flex justify-between">
                                        <span className="text-slate-500">Cα RMSD:</span>
                                        <span className="font-mono font-semibold text-slate-800">
                                          {row.alignedRmsd !== null ? `${row.alignedRmsd.toFixed(3)} Å` : '—'}
                                        </span>
                                      </div>
                                      <div className="flex justify-between">
                                        <span className="text-slate-500">Alignment Length:</span>
                                        <span className="font-mono text-slate-800">
                                          {row.alignmentLength !== null ? `${row.alignmentLength} residue pairs` : '—'}
                                        </span>
                                      </div>
                                      <div className="flex justify-between">
                                        <span className="text-slate-500">Target-Normalized Seq Identity:</span>
                                        <span className="font-mono text-slate-800">
                                          {row.sequenceIdentity !== null ? `${(row.sequenceIdentity * 100).toFixed(2)}%` : '—'}
                                        </span>
                                      </div>
                                      <div className="flex justify-between">
                                        <span className="text-slate-500">Mean pLDDT (Confidence):</span>
                                        <span className="font-mono text-slate-800">
                                          {row.meanPlddt !== null ? `${row.meanPlddt.toFixed(1)} / 100` : '—'}
                                        </span>
                                      </div>
                                      {row.evaluatedAt && (
                                        <div className="flex justify-between text-[10px] text-slate-400 pt-1 border-t border-slate-200">
                                          <span>Evaluated At:</span>
                                          <span>{new Date(row.evaluatedAt).toLocaleString()}</span>
                                        </div>
                                      )}
                                    </div>

                                    {/* Warnings / Skip Reason / Error Message */}
                                    {row.structuralSkipReason && (
                                      <div className="mt-2 p-2 rounded bg-amber-50 text-amber-800 text-[10px]">
                                        <strong>Skip Reason:</strong> {row.structuralSkipReason}
                                      </div>
                                    )}
                                    {row.structuralErrorMessage && (
                                      <div className="mt-2 p-2 rounded bg-rose-50 text-rose-800 text-[10px]">
                                        <strong>Error:</strong> {row.structuralErrorMessage}
                                      </div>
                                    )}
                                    {row.structuralWarnings && row.structuralWarnings.length > 0 && (
                                      <div className="mt-2 p-2 rounded bg-slate-100 text-slate-600 text-[10px] space-y-0.5">
                                        <strong>Warnings:</strong>
                                        {row.structuralWarnings.map((w, wIdx) => (
                                          <div key={wIdx}>• {w}</div>
                                        ))}
                                      </div>
                                    )}
                                  </div>

                                  {/* Generation Provenance Details */}
                                  {row.candidate.generation_provenance && row.candidate.generation_provenance.length > 0 && (
                                    <div className="p-3 rounded-md bg-slate-50 border border-slate-200 text-[10px]">
                                      <div className="font-semibold text-slate-700 mb-1">Sampling Provenance</div>
                                      <div className="space-y-1">
                                        {row.candidate.generation_provenance.map((prov, provIdx) => (
                                          <div key={provIdx} className="flex justify-between font-mono text-slate-500">
                                            <span>{prov.model_name} (T={String(prov.generation_parameters?.temperature ?? 'default')}, seed={String(prov.generation_parameters?.seed ?? 'none')})</span>
                                            <span>raw={prov.raw_score !== null ? prov.raw_score.toFixed(4) : '—'}</span>
                                          </div>
                                        ))}
                                      </div>
                                    </div>
                                  )}
                                </div>
                              </div>
                            </div>
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </CardContent>

      <WhyOptimalModal
        open={Boolean(whyOptimalTarget)}
        onOpenChange={(open) => {
          if (!open) setWhyOptimalTarget(null);
        }}
        candidate={whyOptimalTarget}
        rankingData={rankingData}
        selectedProfileId={rankingData?.profile_id || selectedProfileId}
      />
    </Card>
  );
};
