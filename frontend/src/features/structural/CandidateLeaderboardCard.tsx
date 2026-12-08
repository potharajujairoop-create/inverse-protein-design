import React, { useEffect, useMemo, useRef, useState } from 'react';
import axios from 'axios';
import { useQuery } from '@tanstack/react-query';
import {
  AlertCircle,
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  ArrowUpDown,
  Award,
  BarChart3,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Compass,
  Copy,
  Dna,
  Download,
  Droplets,
  Info,
  Layers,
  Loader2,
  RefreshCw,
  Search,
  Sparkles,
} from 'lucide-react';
import {
  getAllProfiles,
  getDefaultProfileId,
  getProfileById,
  getRankingQueryKey,
} from '@/config/rankingProfiles';
import { useCopyFeedback } from '@/features/candidates';
import {
  ParetoExplanationCard,
  ParetoScatterPlot,
  WhyOptimalModal,
  computeDynamicLeaderboardSummary,
  type WhyOptimalCandidateContext,
} from '@/features/ranking';
import {
  getCandidateStructuralEvaluation,
  getColabPredictionStatus,
  getPropertyPredictionStatus,
} from '@/services/apiServices';
import { getLatestRanking } from '@/services/rankingService';
import type {
  BatchPropertyPredictionResponse,
  CandidatePropertyPredictionResult,
  CandidateRecord,
  CandidateStructuralEvaluationItem,
  ColabPredictionStatusResponse,
  GenerationStructuralEvaluationResponse,
} from '@/types/api';
import type { ParetoRankingResponse } from '@/types/ranking';

interface CandidateLeaderboardCardProps {
  generationId: string;
  candidates: CandidateRecord[];
  structuralEvaluationResult?: GenerationStructuralEvaluationResponse | null;
  selectedProfileId?: string;
  onSelectProfile?: (profileId: string) => void;
}

/**
 * Formats batch property summary telemetry without rendering NaN when required counts are absent.
 */
export function formatPropertyBatchCountSummary(
  completed: unknown,
  partiallyCompleted: unknown,
  total: unknown
): string | null {
  const isValidCount = (v: unknown): v is number =>
    typeof v === 'number' && Number.isFinite(v) && v >= 0;

  if (!isValidCount(completed) || !isValidCount(partiallyCompleted) || !isValidCount(total)) {
    return null;
  }
  return `${completed + partiallyCompleted}/${total} Loaded`;
}

/**
 * Formats ESMFold imported counts safely without rendering NaN or undefined strings.
 */
export function formatImportedCountSummary(predicted: unknown, total: unknown): string | null {
  const isValidCount = (v: unknown): v is number =>
    typeof v === 'number' && Number.isFinite(v) && v >= 0;

  if (!isValidCount(predicted) || !isValidCount(total)) {
    return null;
  }
  return `${predicted}/${total} Imported`;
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
  solubilityStatus: string;
  solubilityProvenance?: Record<string, unknown> | null;

  // TmProt Thermostability
  tmScore: number | null;
  tmStatus: string;
  tmProvenance?: Record<string, unknown> | null;

  // ESMFold Colab Status
  colabStructureStatus: string;

  // Structural Evaluation
  structuralStatus: string;
  alignedRmsd: number | null;
  fixedAlignmentTmScore: number | null;
  alignmentLength: number | null;
  sequenceIdentity: number | null;
  meanPlddt: number | null;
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

const ABSOLUTE_MAX_CONCURRENCY = 4;

/**
 * Bounded concurrency worker to fetch individual candidate structural evaluations
 * when generation-level evaluation response is not yet in memory.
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

  const parsedConcurrency =
    typeof concurrency === 'number' && Number.isFinite(concurrency) ? Math.floor(concurrency) : 4;
  const clampedConcurrency = Math.max(1, Math.min(ABSOLUTE_MAX_CONCURRENCY, parsedConcurrency));
  const actualWorkers = Math.min(clampedConcurrency, candidateIds.length);

  const queue = [...candidateIds];

  const worker = async () => {
    while (queue.length > 0) {
      const id = queue.shift();
      if (!id) break;
      try {
        const item = await getCandidateStructuralEvaluation(id);
        if (
          item &&
          typeof item === 'object' &&
          typeof item.candidate_id === 'string' &&
          item.candidate_id.trim() !== ''
        ) {
          items.set(item.candidate_id, item);
        } else {
          retrievalFailureCount++;
          failureReasons.add('Malformed evaluation response');
        }
      } catch (err: unknown) {
        const status =
          (err as { status?: number })?.status ??
          (axios.isAxiosError(err) ? err.response?.status : undefined) ??
          (err as { originalError?: { response?: { status?: number } } })?.originalError?.response
            ?.status;

        if (status === 404) {
          notFoundCount++;
        } else {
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
            const isTimeout =
              (axios.isAxiosError(err) && err.code === 'ECONNABORTED') ||
              (err as { originalError?: { code?: string } })?.originalError?.code ===
                'ECONNABORTED' ||
              (err instanceof Error && err.message.toLowerCase().includes('timed out'));

            const isNetworkError =
              (axios.isAxiosError(err) &&
                (err.code === 'ERR_NETWORK' || (Boolean(err.request) && !err.response))) ||
              (Boolean((err as { originalError?: { request?: unknown } })?.originalError?.request) &&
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
    retrievalFailureCount > 0 ? Array.from(failureReasons).slice(0, 3).join('; ') : null;

  return {
    items,
    notFoundCount,
    retrievalFailureCount,
    retrievalErrorSummary,
  };
}

function compareNumeric(
  aVal: number | null | undefined,
  bVal: number | null | undefined,
  direction: SortDirection
): number {
  const aValid = aVal !== null && aVal !== undefined && Number.isFinite(aVal);
  const bValid = bVal !== null && bVal !== undefined && Number.isFinite(bVal);

  if (!aValid && !bValid) return 0;
  if (!aValid) return 1;
  if (!bValid) return -1;

  return direction === 'asc'
    ? (aVal as number) - (bVal as number)
    : (bVal as number) - (aVal as number);
}

export const CandidateLeaderboardCard: React.FC<CandidateLeaderboardCardProps> = ({
  generationId,
  candidates,
  structuralEvaluationResult,
  selectedProfileId: controlledProfileId,
  onSelectProfile,
}) => {
  const { copyText, getStatus } = useCopyFeedback();

  const [sortField, setSortField] = useState<SortField>('original');
  const [sortDirection, setSortDirection] = useState<SortDirection>('desc');

  const [internalProfileId, setInternalProfileId] = useState<string>(getDefaultProfileId());
  const selectedProfileId = controlledProfileId ?? internalProfileId;
  const setSelectedProfileId = (nextProfileId: string) => {
    setInternalProfileId(nextProfileId);
    onSelectProfile?.(nextProfileId);
  };
  const [paretoFilter, setParetoFilter] = useState<'all' | 'front_1' | 'ranked' | 'ineligible'>(
    'all'
  );

  const [searchQuery, setSearchQuery] = useState<string>('');
  const [generatorFilter, setGeneratorFilter] = useState<string>('all');
  const [validationFilter, setValidationFilter] = useState<string>('all');
  const [structuralFilter, setStructuralFilter] = useState<string>('all');
  const [noveltyFilter, setNoveltyFilter] = useState<string>('all');

  const [expandedCandidateId, setExpandedCandidateId] = useState<string | null>(null);
  const [savedFastaId, setSavedFastaId] = useState<string | null>(null);
  const [whyOptimalTarget, setWhyOptimalTarget] = useState<WhyOptimalCandidateContext | null>(null);
  const [showScatterPlot, setShowScatterPlot] = useState<boolean>(true);

  const fastaTimerRef = useRef<number | null>(null);
  const revokeTimerRef = useRef<number | null>(null);

  useEffect(() => {
    setExpandedCandidateId(null);
    setWhyOptimalTarget(null);
  }, [generationId]);

  useEffect(() => {
    return () => {
      if (fastaTimerRef.current !== null) window.clearTimeout(fastaTimerRef.current);
      if (revokeTimerRef.current !== null) window.clearTimeout(revokeTimerRef.current);
    };
  }, []);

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

  const {
    data: hydratedStructuralResult,
    isFetching: isFetchingHydration,
    refetch: refetchHydration,
  } = useQuery<StructuralHydrationResult>({
    queryKey: ['hydratedStructuralEvaluations', generationId, candidates.length],
    queryFn: () =>
      fetchIndividualStructuralEvaluationsBounded(
        candidates.map((c) => c.candidate_id),
        4
      ),
    enabled: Boolean(!structuralEvaluationResult && generationId && candidates.length > 0),
    staleTime: 60000,
  });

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

  const joinedRows: JoinedCandidateLeaderboardRow[] = useMemo(() => {
    const propertyMap = new Map<string, CandidatePropertyPredictionResult>();
    if (propertyBatch?.items) {
      for (const p of propertyBatch.items) {
        propertyMap.set(p.candidate_id, p);
      }
    }

    const candidateColabStatusMap = predictionStatus?.candidates_status || {};

    const rankedCandidateMap = new Map<
      string,
      {
        pareto_rank: number;
        pareto_front: number;
        is_non_dominated: boolean;
        crowding_distance?: number | null;
      }
    >();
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

      const solResult = propResult?.solubility ?? null;
      const solScore =
        solResult &&
        solResult.status === 'predicted' &&
        solResult.raw_score !== null &&
        Number.isFinite(solResult.raw_score)
          ? solResult.raw_score
          : null;
      const solStatus = solResult ? solResult.status : 'not_evaluated';

      const tmResult = propResult?.thermostability ?? null;
      const tmScore =
        tmResult &&
        tmResult.status === 'predicted' &&
        tmResult.raw_score !== null &&
        Number.isFinite(tmResult.raw_score)
          ? tmResult.raw_score
          : null;
      const tmStatus = tmResult ? tmResult.status : 'not_evaluated';

      const colabStatus =
        candidateColabStatusMap[cand.candidate_id] ||
        cand.structure_prediction_status ||
        'unavailable';

      const structStatus = structResult ? structResult.status : 'not_available';
      const rmsd =
        structResult &&
        structResult.status === 'evaluated' &&
        structResult.aligned_rmsd !== null &&
        Number.isFinite(structResult.aligned_rmsd)
          ? structResult.aligned_rmsd
          : null;
      const tmLike =
        structResult &&
        structResult.status === 'evaluated' &&
        structResult.tm_score !== null &&
        Number.isFinite(structResult.tm_score)
          ? structResult.tm_score
          : null;
      const alnLen =
        structResult &&
        structResult.status === 'evaluated' &&
        structResult.alignment_length !== null
          ? structResult.alignment_length
          : null;
      const seqId =
        structResult &&
        structResult.status === 'evaluated' &&
        structResult.sequence_identity !== null &&
        Number.isFinite(structResult.sequence_identity)
          ? structResult.sequence_identity
          : null;

      let meanPlddt: number | null = null;
      if (
        structResult?.mean_plddt !== null &&
        structResult?.mean_plddt !== undefined &&
        Number.isFinite(structResult.mean_plddt)
      ) {
        meanPlddt = structResult.mean_plddt;
      } else if (
        cand.structural_metrics?.mean_plddt !== null &&
        cand.structural_metrics?.mean_plddt !== undefined &&
        Number.isFinite(cand.structural_metrics.mean_plddt)
      ) {
        meanPlddt = cand.structural_metrics.mean_plddt;
      }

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

  const filteredRows = useMemo(() => {
    return joinedRows.filter((row) => {
      if (searchQuery.trim()) {
        const q = searchQuery.trim().toLowerCase();
        const matchesId = row.candidateId.toLowerCase().includes(q);
        const matchesSeq = row.candidate.sequence.toLowerCase().includes(q);
        if (!matchesId && !matchesSeq) return false;
      }

      if (generatorFilter !== 'all') {
        if (generatorFilter === 'multi_model') {
          if (row.sourceModels.length <= 1) return false;
        } else {
          const match = row.sourceModels.some((m) =>
            m.toLowerCase().includes(generatorFilter.toLowerCase())
          );
          if (!match) return false;
        }
      }

      if (validationFilter !== 'all' && row.validationStatus !== validationFilter) {
        return false;
      }

      if (structuralFilter !== 'all' && row.structuralStatus !== structuralFilter) {
        return false;
      }

      if (noveltyFilter !== 'all') {
        if (noveltyFilter === 'novel' && row.identicalToTarget) return false;
        if (noveltyFilter === 'identical' && !row.identicalToTarget) return false;
      }

      if (paretoFilter === 'front_1') {
        if (!row.isNonDominated || row.paretoFront !== 1) return false;
      } else if (paretoFilter === 'ranked') {
        if (row.rankingStatus !== 'ranked') return false;
      } else if (paretoFilter === 'ineligible') {
        if (row.rankingStatus !== 'ineligible') return false;
      }

      return true;
    });
  }, [
    joinedRows,
    searchQuery,
    generatorFilter,
    validationFilter,
    structuralFilter,
    noveltyFilter,
    paretoFilter,
  ]);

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

  const dynamicSummary = useMemo(() => {
    return computeDynamicLeaderboardSummary(filteredRows);
  }, [filteredRows]);

  const activeObjectiveKeys = useMemo(() => {
    if (!rankingData) return new Set<string>();
    const prof = getProfileById(rankingData.profile_id || selectedProfileId);
    return new Set((prof?.objectives ?? []).map((o) => o.name));
  }, [rankingData, selectedProfileId]);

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

  const handleSortClick = (field: SortField) => {
    if (sortField === field) {
      if (sortDirection === 'desc') {
        setSortDirection('asc');
      } else {
        setSortField('original');
        setSortDirection('desc');
      }
    } else {
      setSortField(field);
      if (field === 'rmsd' || field === 'pareto_rank') {
        setSortDirection('asc');
      } else {
        setSortDirection('desc');
      }
    }
  };

  const toggleExpandCandidate = (id: string) => {
    setExpandedCandidateId((prev) => (prev === id ? null : id));
  };

  const handleDownloadFasta = (row: JoinedCandidateLeaderboardRow) => {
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
      if (revokeTimerRef.current !== null) window.clearTimeout(revokeTimerRef.current);
      revokeTimerRef.current = window.setTimeout(() => {
        URL.revokeObjectURL(objectUrl);
        revokeTimerRef.current = null;
      }, 1000);
    }
    setSavedFastaId(row.candidateId);
    if (fastaTimerRef.current !== null) window.clearTimeout(fastaTimerRef.current);
    fastaTimerRef.current = window.setTimeout(() => {
      setSavedFastaId(null);
      fastaTimerRef.current = null;
    }, 2000);
  };

  const renderSortIndicator = (field: SortField) => {
    if (sortField !== field) {
      return <ArrowUpDown className="ml-1 inline-block h-3 w-3 text-slate-500" aria-hidden="true" />;
    }
    return sortDirection === 'asc' ? (
      <ArrowUp className="ml-1 inline-block h-3 w-3 text-cyan-400" aria-hidden="true" />
    ) : (
      <ArrowDown className="ml-1 inline-block h-3 w-3 text-cyan-400" aria-hidden="true" />
    );
  };

  const renderGeneratorBadges = (models: string[]) => (
    <div className="flex flex-wrap gap-1">
      {models.map((m) => {
        const ml = m.toLowerCase();
        if (ml.includes('proteinsolver')) {
          return (
            <span
              key={m}
              className="rounded border border-purple-500/35 bg-purple-950/40 px-1.5 py-0.5 font-mono text-[10px] text-purple-200"
            >
              PS
            </span>
          );
        }
        if (ml.includes('proteinmpnn')) {
          return (
            <span
              key={m}
              className="rounded border border-cyan-500/35 bg-cyan-950/40 px-1.5 py-0.5 font-mono text-[10px] text-cyan-200"
            >
              MPNN
            </span>
          );
        }
        if (ml.includes('esmif1')) {
          return (
            <span
              key={m}
              className="rounded border border-teal-500/35 bg-teal-950/40 px-1.5 py-0.5 font-mono text-[10px] text-teal-200"
            >
              ESMIF1
            </span>
          );
        }
        return (
          <span
            key={m}
            className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] text-slate-300"
          >
            {m}
          </span>
        );
      })}
    </div>
  );

  const renderStructuralStatusBadge = (status: string) => {
    switch (status) {
      case 'evaluated':
        return (
          <span className="rounded-full border border-emerald-500/40 bg-emerald-950/40 px-2 py-0.5 text-[10px] font-semibold text-emerald-300">
            Evaluated
          </span>
        );
      case 'skipped':
        return (
          <span className="rounded-full border border-amber-500/40 bg-amber-950/40 px-2 py-0.5 text-[10px] font-semibold text-amber-200">
            Skipped
          </span>
        );
      case 'failed':
        return (
          <span className="rounded-full border border-rose-500/40 bg-rose-950/40 px-2 py-0.5 text-[10px] font-semibold text-rose-300">
            Failed
          </span>
        );
      default:
        return (
          <span className="rounded-full border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] font-semibold text-slate-400">
            Not Available
          </span>
        );
    }
  };

  const renderExpandedDetail = (row: JoinedCandidateLeaderboardRow) => {
    const seqCopyState = getStatus(`lb-seq:${row.candidateId}`);
    return (
      <div className="space-y-4 rounded-xl border border-slate-800 bg-[#070e1d] p-4">
        <div className="flex flex-col gap-3 border-b border-slate-800 pb-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h4 className="font-mono text-xs font-bold text-white">{row.candidateId}</h4>
              {renderStructuralStatusBadge(row.structuralStatus)}
              {row.identicalToTarget ? (
                <span className="rounded-full border border-amber-500/40 bg-amber-950/40 px-2 py-0.5 text-[10px] text-amber-200">
                  Identical to Target
                </span>
              ) : (
                <span className="rounded-full border border-cyan-500/40 bg-cyan-950/40 px-2 py-0.5 text-[10px] text-cyan-200">
                  Novel Variant
                </span>
              )}
            </div>
            <p className="mt-1 text-[11px] text-slate-400">
              Length: {row.candidate.sequence_length} AA · Mode:{' '}
              {row.candidate.generation_types?.join(', ') || 'ordinary'} · Occurrence:{' '}
              {row.occurrenceCount}x
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => copyText(`lb-seq:${row.candidateId}`, row.candidate.sequence)}
              className="inline-flex min-h-[32px] items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1 text-xs font-medium text-slate-200 hover:border-cyan-500/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
            >
              {seqCopyState === 'copied' ? (
                <>
                  <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                  <span className="text-emerald-300">Copied Sequence</span>
                </>
              ) : seqCopyState === 'error' ? (
                <span className="text-rose-300">Clipboard blocked</span>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Copy Sequence</span>
                </>
              )}
            </button>
            <button
              type="button"
              onClick={() => handleDownloadFasta(row)}
              className="inline-flex min-h-[32px] items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1 text-xs font-medium text-slate-200 hover:border-cyan-500/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
            >
              {savedFastaId === row.candidateId ? (
                <>
                  <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                  <span className="text-emerald-300">Saved FASTA</span>
                </>
              ) : (
                <>
                  <Download className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Download FASTA</span>
                </>
              )}
            </button>
          </div>
        </div>

        {/* Authoritative Pareto Status */}
        <div className="space-y-1.5 rounded-lg border border-cyan-500/25 bg-[#040914] p-3 text-xs">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="flex items-center gap-1.5 font-semibold text-white">
              <Award className="h-4 w-4 text-cyan-400" aria-hidden="true" />
              <span>
                Pareto Ranking Service Status ({getProfileById(selectedProfileId)?.name})
              </span>
            </span>
            <div className="flex items-center gap-2">
              {row.rankingStatus === 'ranked' &&
                (row.isNonDominated || row.paretoFront === 1) && (
                  <button
                    type="button"
                    onClick={() => openWhyOptimalForRow(row)}
                    className="inline-flex min-h-[28px] items-center gap-1 rounded border border-emerald-500/40 bg-emerald-950/45 px-2 py-0.5 text-[10px] font-semibold text-emerald-200 hover:bg-emerald-950/75 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    <Sparkles className="h-3 w-3" aria-hidden="true" />
                    <span>Why Optimal?</span>
                  </button>
                )}
              {row.rankingStatus === 'ranked' ? (
                <span
                  className={`rounded-full border px-2 py-0.5 font-mono text-[10px] font-semibold ${
                    row.isNonDominated || row.paretoFront === 1
                      ? 'border-emerald-500/40 bg-emerald-950/50 text-emerald-300'
                      : 'border-cyan-500/40 bg-cyan-950/50 text-cyan-200'
                  }`}
                >
                  {row.isNonDominated || row.paretoFront === 1
                    ? 'Pareto Optimal (Front 1)'
                    : `Front ${row.paretoFront}`}
                </span>
              ) : row.rankingStatus === 'ineligible' ? (
                <span className="rounded-full border border-amber-500/40 bg-amber-950/40 px-2 py-0.5 font-mono text-[10px] text-amber-200">
                  Ineligible
                </span>
              ) : (
                <span className="rounded-full border border-slate-700 bg-slate-900 px-2 py-0.5 font-mono text-[10px] text-slate-300">
                  Unranked
                </span>
              )}
            </div>
          </div>

          {row.rankingStatus === 'ranked' ? (
            <div className="grid grid-cols-2 gap-2 pt-1 font-mono text-[11px] text-slate-300 sm:grid-cols-4">
              <div>
                Rank: <strong className="text-white">{row.paretoRank}</strong>
              </div>
              <div>
                Front: <strong className="text-white">{row.paretoFront}</strong>
              </div>
              <div>
                Non-Dominated:{' '}
                <strong className="text-white">
                  {row.isNonDominated || row.paretoFront === 1 ? 'True' : 'False'}
                </strong>
              </div>
              <div>
                Crowding Dist:{' '}
                <strong className="text-white">
                  {row.crowdingDistance !== null && row.crowdingDistance !== undefined
                    ? Number(row.crowdingDistance).toFixed(4)
                    : '—'}
                </strong>
              </div>
            </div>
          ) : row.rankingStatus === 'ineligible' ? (
            <p className="pt-1 text-[11px] text-amber-200">
              <strong>Ineligible Reason (Ranking Service):</strong>{' '}
              {row.ineligibleReason ||
                'Excluded by ranking service eligibility rules (missing metrics, low alignment coverage, or unverified provenance).'}
            </p>
          ) : (
            <p className="pt-1 text-[11px] text-slate-400">
              No persisted Pareto ranking snapshot found for{' '}
              <strong className="text-slate-200">{getProfileById(selectedProfileId)?.name}</strong>.
              Structural evaluation completion does not automatically grant ranking eligibility—run
              Pareto Ranking to compute eligibility and fronts.
            </p>
          )}
        </div>

        {/* Sequence */}
        <div>
          <div className="mb-1 flex items-center justify-between text-[11px]">
            <span className="font-semibold text-slate-300">Canonical Amino Acid Sequence</span>
            <span className="font-mono text-slate-400">20 canonical alphabet</span>
          </div>
          <pre className="max-h-28 overflow-y-auto whitespace-pre-wrap break-all rounded-lg border border-slate-800 bg-[#040914] p-2.5 font-mono text-[11px] leading-relaxed text-cyan-100 select-all">
            {row.candidate.sequence}
          </pre>
        </div>

        {/* Two-column metrics */}
        <div className="grid grid-cols-1 gap-3 text-xs md:grid-cols-2">
          <div className="space-y-3">
            <div className="rounded-lg border border-slate-800 bg-[#040914] p-3">
              <div className="mb-2 flex items-center gap-1.5 font-semibold text-white">
                <Droplets className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                <span>Predicted Biophysical Properties</span>
              </div>
              <dl className="space-y-1.5 text-[11px]">
                <div className="flex justify-between">
                  <dt className="text-slate-400">NetSolP Solubility [0–1]</dt>
                  <dd className="font-mono font-semibold text-cyan-200">
                    {row.solubilityScore !== null ? row.solubilityScore.toFixed(4) : '—'}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-400">Solubility Status</dt>
                  <dd className="capitalize text-slate-200">{row.solubilityStatus}</dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-400">TmProt Predicted Tm</dt>
                  <dd className="font-mono font-semibold text-amber-200">
                    {row.tmScore !== null ? `${row.tmScore.toFixed(1)} °C` : '—'}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-400">Thermostability Status</dt>
                  <dd className="capitalize text-slate-200">{row.tmStatus}</dd>
                </div>
              </dl>
            </div>

            <div className="rounded-lg border border-slate-800 bg-[#040914] p-3">
              <div className="mb-1 flex items-center gap-1.5 font-semibold text-white">
                <Dna className="h-3.5 w-3.5 text-teal-400" aria-hidden="true" />
                <span>Native Model Sampling Scores</span>
              </div>
              <p className="mb-2 text-[10px] text-slate-400">
                Raw generator log-likelihood / loss values (architectures are not directly
                cross-comparable).
              </p>
              <dl className="space-y-1 text-[11px]">
                {Object.entries(row.candidate.model_scores || {}).map(([modelKey, val]) => (
                  <div key={modelKey} className="flex justify-between font-mono">
                    <dt className="capitalize text-slate-300">{modelKey}</dt>
                    <dd className="font-semibold text-white">
                      {val !== null && val !== undefined ? val.toFixed(4) : '—'}
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
          </div>

          <div className="space-y-3">
            <div className="rounded-lg border border-slate-800 bg-[#040914] p-3">
              <div className="mb-2 flex items-center gap-1.5 font-semibold text-white">
                <Compass className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                <span>Rigid-Body Superposition &amp; Confidence</span>
              </div>
              <dl className="space-y-1.5 text-[11px]">
                <div className="flex justify-between">
                  <dt className="text-slate-400">Fixed-Alignment TM-like Score</dt>
                  <dd className="font-mono font-bold text-cyan-200">
                    {row.fixedAlignmentTmScore !== null
                      ? `${row.fixedAlignmentTmScore.toFixed(4)} / 1.0`
                      : '—'}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-400">Cα RMSD</dt>
                  <dd className="font-mono font-semibold text-white">
                    {row.alignedRmsd !== null ? `${row.alignedRmsd.toFixed(4)} Å` : '—'}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-400">Alignment Length</dt>
                  <dd className="font-mono text-slate-200">
                    {row.alignmentLength !== null ? `${row.alignmentLength} residue pairs` : '—'}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-400">Target-Normalized Seq Identity</dt>
                  <dd className="font-mono text-slate-200">
                    {row.sequenceIdentity !== null
                      ? `${(row.sequenceIdentity * 100).toFixed(2)}%`
                      : '—'}
                  </dd>
                </div>
                <div className="flex justify-between">
                  <dt className="text-slate-400">Mean pLDDT [0–100] (Computational)</dt>
                  <dd className="font-mono text-white">
                    {row.meanPlddt !== null ? `${row.meanPlddt.toFixed(1)} / 100` : '—'}
                  </dd>
                </div>
              </dl>

              {row.evaluatedAt && (
                <div className="mt-2 flex justify-between border-t border-slate-800 pt-1.5 text-[10px] text-slate-400">
                  <span>Evaluated At:</span>
                  <span className="font-mono">{new Date(row.evaluatedAt).toLocaleString()}</span>
                </div>
              )}

              {row.structuralSkipReason && (
                <div className="mt-2 rounded border border-amber-500/35 bg-amber-950/25 p-2 text-[10px] text-amber-200">
                  <strong>Skip Reason:</strong> {row.structuralSkipReason}
                </div>
              )}
              {row.structuralErrorMessage && (
                <div className="mt-2 rounded border border-rose-500/35 bg-rose-950/30 p-2 text-[10px] text-rose-200">
                  <strong>Error:</strong> {row.structuralErrorMessage}
                </div>
              )}
              {row.structuralWarnings && row.structuralWarnings.length > 0 && (
                <div className="mt-2 space-y-0.5 rounded border border-slate-700 bg-[#070e1d] p-2 text-[10px] text-slate-300">
                  <strong className="text-amber-200">Warnings:</strong>
                  {row.structuralWarnings.map((w, idx) => (
                    <div key={idx}>• {w}</div>
                  ))}
                </div>
              )}
            </div>

            {row.candidate.generation_provenance && row.candidate.generation_provenance.length > 0 && (
              <div className="rounded-lg border border-slate-800 bg-[#040914] p-3 text-[10px]">
                <div className="mb-1 font-semibold text-slate-200">Sampling Provenance</div>
                <div className="space-y-1 font-mono text-slate-400">
                  {row.candidate.generation_provenance.map((prov, idx) => (
                    <div key={idx} className="flex justify-between gap-2">
                      <span>
                        {prov.model_name} (T={String(prov.generation_parameters?.temperature ?? 'default')},
                        seed={String(prov.generation_parameters?.seed ?? 'none')})
                      </span>
                      <span className="text-slate-200">
                        raw={prov.raw_score !== null ? prov.raw_score.toFixed(4) : '—'}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      </div>
    );
  };

  return (
    <section
      aria-labelledby="candidate-leaderboard-heading"
      className="rounded-xl border border-slate-800 bg-[#0b1426] shadow-lg overflow-hidden"
    >
      {/* Header */}
      <div className="border-b border-slate-800/90 bg-[#070e1d] px-5 py-4 sm:px-6 space-y-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <BarChart3 className="h-4 w-4 text-cyan-400" aria-hidden="true" />
              <h2 id="candidate-leaderboard-heading" className="text-base font-semibold text-white">
                Candidate Multi-Metric Comparison &amp; Ranking Snapshot
              </h2>
              <span className="rounded-full border border-slate-700 bg-slate-900 px-2.5 py-0.5 font-mono text-[10px] text-cyan-200">
                {sortedRows.length} of {candidates.length} Candidates
              </span>
            </div>
            <p className="mt-1 text-xs text-slate-300">
              Combined view across sequence recovery, NetSolP/TmProt properties, ESMFold mean pLDDT
              [0–100], rigid-body Kabsch metrics, and persisted Pareto ranking snapshots.
            </p>
          </div>

          <div className="flex items-center gap-2">
            {(isFetchingProperties || isFetchingPredictionStatus || isFetchingHydration) && (
              <span
                role="status"
                aria-live="polite"
                className="inline-flex items-center gap-1 rounded-full border border-cyan-500/35 bg-cyan-950/40 px-2.5 py-0.5 font-mono text-[10px] text-cyan-200"
              >
                <Loader2
                  className="h-3 w-3 animate-spin motion-reduce:animate-none"
                  aria-hidden="true"
                />
                Syncing
              </span>
            )}
            <button
              type="button"
              onClick={() => {
                refetchProperties();
                refetchPredictionStatus();
                if (!structuralEvaluationResult) {
                  refetchHydration();
                }
              }}
              disabled={isFetchingProperties || isFetchingPredictionStatus || isFetchingHydration}
              className="inline-flex min-h-[34px] items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1 text-xs font-medium text-slate-200 hover:border-slate-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 disabled:opacity-50"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 text-cyan-400 ${
                  isFetchingProperties || isFetchingPredictionStatus || isFetchingHydration
                    ? 'animate-spin motion-reduce:animate-none'
                    : ''
                }`}
                aria-hidden="true"
              />
              <span>Refresh Data</span>
            </button>
          </div>
        </div>

        {/* Computational Disclaimer */}
        <div className="flex items-start gap-2 rounded-lg border border-amber-500/30 bg-amber-950/20 px-3.5 py-2.5 text-[11px] text-amber-100">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-400" aria-hidden="true" />
          <p className="leading-relaxed">
            <strong className="text-amber-200">Computational Metrics Disclaimer:</strong> All
            biophysical properties, pLDDT [0–100] confidence scores, RMSD, and fixed-alignment TM-like
            scores are in silico estimates—not experimental validation. Structural evaluation
            completion does not guarantee Pareto ranking eligibility (enforced separately by the
            backend ranking service).
          </p>
        </div>

        {/* Service Telemetry Strip */}
        <div className="flex flex-wrap items-center gap-4 border-t border-slate-800 pt-3 text-xs">
          <div className="flex items-center gap-1.5">
            <span className="text-[11px] text-slate-400">Properties:</span>
            {(() => {
              const propSummaryText = propertyBatch
                ? formatPropertyBatchCountSummary(
                    propertyBatch.completed_candidates,
                    propertyBatch.partially_completed_candidates,
                    propertyBatch.total_candidates
                  )
                : null;
              if (propSummaryText) {
                return (
                  <span className="rounded border border-emerald-500/35 bg-emerald-950/35 px-2 py-0.5 font-mono text-[10px] text-emerald-300">
                    {propSummaryText}
                  </span>
                );
              }
              if (propertyBatch || propertyError) {
                return (
                  <span className="rounded border border-rose-500/35 bg-rose-950/35 px-2 py-0.5 font-mono text-[10px] text-rose-300">
                    Unavailable
                  </span>
                );
              }
              return <span className="font-mono text-[11px] text-slate-500">—</span>;
            })()}
          </div>

          <div className="flex items-center gap-1.5">
            <span className="text-[11px] text-slate-400">ESMFold Structures:</span>
            {(() => {
              const importedSummaryText = predictionStatus
                ? formatImportedCountSummary(
                    predictionStatus.structures_predicted,
                    predictionStatus.total_candidates
                  )
                : null;
              if (importedSummaryText) {
                return (
                  <span className="rounded border border-cyan-500/35 bg-cyan-950/35 px-2 py-0.5 font-mono text-[10px] text-cyan-200">
                    {importedSummaryText}
                  </span>
                );
              }
              if (predictionStatus || predictionStatusError) {
                return (
                  <span className="rounded border border-rose-500/35 bg-rose-950/35 px-2 py-0.5 font-mono text-[10px] text-rose-300">
                    Unavailable
                  </span>
                );
              }
              return <span className="font-mono text-[11px] text-slate-500">—</span>;
            })()}
          </div>

          <div className="flex items-center gap-1.5">
            <span className="text-[11px] text-slate-400">Superposition:</span>
            {structuralEvaluationResult ? (
              <span className="rounded border border-teal-500/35 bg-teal-950/35 px-2 py-0.5 font-mono text-[10px] text-teal-200">
                {structuralEvaluationResult.evaluated_candidates}/
                {structuralEvaluationResult.total_candidates} Evaluated
              </span>
            ) : hydratedStructuralResult && hydratedStructuralResult.items.size > 0 ? (
              <span className="rounded border border-teal-500/35 bg-teal-950/35 px-2 py-0.5 font-mono text-[10px] text-teal-200">
                {hydratedStructuralResult.items.size} Hydrated
              </span>
            ) : (
              <span className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 font-mono text-[10px] text-slate-400">
                Not Run
              </span>
            )}
          </div>
        </div>

        {/* Profile Switcher & Ranking Snapshot */}
        <div className="space-y-3 rounded-xl border border-slate-800 bg-[#040914] p-3.5">
          <div className="flex flex-col gap-3 md:flex-row md:items-center md:justify-between">
            <div>
              <div className="flex items-center gap-2 text-xs font-semibold text-white">
                <Award className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                <span>Optimization Profile:</span>
                <span className="text-cyan-300">{getProfileById(selectedProfileId)?.name}</span>
              </div>
              <p className="mt-0.5 text-[11px] text-slate-400">
                {getProfileById(selectedProfileId)?.description}
              </p>
            </div>

            <div
              role="group"
              aria-label="Select Pareto optimization profile"
              className="flex flex-wrap items-center gap-1.5 shrink-0"
            >
              {getAllProfiles().map((prof) => {
                const isSelected = prof.profile_id === selectedProfileId;
                return (
                  <button
                    key={prof.profile_id}
                    type="button"
                    aria-pressed={isSelected}
                    onClick={() => setSelectedProfileId(prof.profile_id)}
                    className={`min-h-[32px] rounded-lg px-3 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                      isSelected
                        ? 'border border-cyan-500/50 bg-cyan-600/85 text-white'
                        : 'border border-slate-700 bg-slate-900 text-slate-300 hover:border-slate-500 hover:text-white'
                    }`}
                  >
                    {prof.name.replace(' Dual-Objective', '').replace(' Four-Objective', '')}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 pt-2.5 text-xs">
            <div className="flex flex-wrap items-center gap-2.5">
              <span className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-300">
                <Layers className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                Pareto Snapshot:
              </span>
              {isFetchingRanking ? (
                <span className="inline-flex items-center gap-1 font-mono text-[11px] text-cyan-300">
                  <Loader2 className="h-3 w-3 animate-spin motion-reduce:animate-none" />
                  Querying ranking...
                </span>
              ) : rankingData ? (
                <div className="flex flex-wrap items-center gap-1.5 font-mono text-[10px]">
                  <span className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-cyan-200">
                    Run: {rankingData.ranking_run_id || 'persisted'}
                  </span>
                  <span className="rounded border border-emerald-500/35 bg-emerald-950/35 px-2 py-0.5 text-emerald-300">
                    {rankingData.eligible_candidates_count} Eligible
                  </span>
                  <span className="rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-slate-200">
                    {rankingData.total_fronts} Front(s)
                  </span>
                  {rankingData.ineligible_candidates_count > 0 && (
                    <span className="rounded border border-amber-500/35 bg-amber-950/35 px-2 py-0.5 text-amber-200">
                      {rankingData.ineligible_candidates_count} Ineligible
                    </span>
                  )}
                  <span
                    className={`rounded border px-2 py-0.5 ${
                      rankingData.is_stale
                        ? 'border-amber-500/35 bg-amber-950/35 text-amber-200'
                        : 'border-emerald-500/35 bg-emerald-950/35 text-emerald-300'
                    }`}
                  >
                    {rankingData.is_stale ? 'Stale' : 'Fresh'}
                  </span>
                </div>
              ) : (
                <span className="text-[11px] italic text-slate-400">
                  No persisted ranking snapshot found for this profile.
                </span>
              )}
            </div>

            <button
              type="button"
              onClick={() => refetchRanking()}
              disabled={isFetchingRanking}
              className="inline-flex min-h-[28px] items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2.5 py-0.5 text-[11px] font-medium text-cyan-200 hover:border-cyan-500/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 disabled:opacity-50"
            >
              <RefreshCw
                className={`h-3 w-3 ${
                  isFetchingRanking ? 'animate-spin motion-reduce:animate-none' : ''
                }`}
                aria-hidden="true"
              />
              <span>Refresh Ranking</span>
            </button>
          </div>
        </div>
      </div>

      <div className="p-5 sm:p-6 space-y-5">
        {/* Summary KPI Grid */}
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-xl border border-slate-800 bg-[#070e1d] p-3.5">
            <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              Candidates Evaluated
            </span>
            <div className="mt-1 font-mono text-xl font-bold text-white">
              {dynamicSummary.totalUniqueCandidates}
            </div>
            <p className="mt-0.5 text-[10px] text-slate-400">
              {dynamicSummary.rankedEligibleCount} ranked · {candidates.length} total cohort
            </p>
          </div>

          <div className="rounded-xl border border-emerald-500/30 bg-emerald-950/20 p-3.5">
            <span className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-emerald-300">
              <Award className="h-3.5 w-3.5" aria-hidden="true" />
              Front 1 (Optimal)
            </span>
            <div className="mt-1 font-mono text-xl font-bold text-emerald-200">
              {dynamicSummary.front1Count}
            </div>
            <p className="mt-0.5 text-[10px] text-emerald-200/80">
              Non-dominated under active profile
            </p>
          </div>

          <div className="rounded-xl border border-cyan-500/30 bg-cyan-950/20 p-3.5">
            <span className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-cyan-300">
              <Layers className="h-3.5 w-3.5" aria-hidden="true" />
              Pareto Fronts
            </span>
            <div className="mt-1 font-mono text-xl font-bold text-cyan-200">
              {dynamicSummary.distinctFrontsCount}
            </div>
            <p className="mt-0.5 text-[10px] text-cyan-200/80">
              {rankingData
                ? `Cohort total: ${rankingData.total_fronts} front(s)`
                : 'Awaiting ranking snapshot'}
            </p>
          </div>

          <div className="rounded-xl border border-slate-800 bg-[#070e1d] p-3.5">
            <span className="flex items-center gap-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              <CheckCircle2 className="h-3.5 w-3.5 text-teal-400" aria-hidden="true" />
              Passing Validation
            </span>
            <div className="mt-1 font-mono text-xl font-bold text-white">
              {dynamicSummary.passingValidationCount}
            </div>
            <p className="mt-0.5 text-[10px] text-slate-400">Canonical 20-AA sequence checks</p>
          </div>
        </div>

        {/* Shared Ranking Sub-Components (Protected module left functionally & visually intact) */}
        <div className="space-y-4 rounded-xl border border-slate-800 bg-[#070e1d] p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="font-semibold text-slate-200">
              Pareto Profile Objective Guide &amp; Trade-Off Projection (Shared Ranking Module)
            </span>
            {rankingData && rankingData.candidates && rankingData.candidates.length > 0 && (
              <button
                type="button"
                onClick={() => setShowScatterPlot((prev) => !prev)}
                className="min-h-[30px] rounded-lg border border-slate-700 bg-slate-900 px-3 py-1 text-[11px] font-medium text-cyan-200 hover:border-cyan-500/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                {showScatterPlot ? 'Hide Scatter Plot' : 'Show Scatter Plot'}
              </button>
            )}
          </div>

          <ParetoExplanationCard
            rankingData={rankingData}
            selectedProfileId={selectedProfileId}
            showMetricRoleBreakdown={true}
            surface="dark"
          />

          {rankingData && rankingData.candidates && rankingData.candidates.length > 0 && showScatterPlot && (
            <ParetoScatterPlot
              candidates={filteredScatterCandidates}
              profileId={rankingData.profile_id || selectedProfileId}
              surface="dark"
            />
          )}
        </div>

        {/* Hydration Partial Failure Alert */}
        {!structuralEvaluationResult &&
          hydratedStructuralResult &&
          hydratedStructuralResult.retrievalFailureCount > 0 && (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-lg border border-amber-500/35 bg-amber-950/25 p-3.5 text-xs text-amber-100"
            >
              <AlertTriangle
                className="mt-0.5 h-4 w-4 shrink-0 text-amber-400"
                aria-hidden="true"
              />
              <div>
                <p className="font-semibold text-amber-200">
                  Structural Evaluation History Retrieval Incomplete
                </p>
                <p className="mt-1 text-amber-100/85">
                  Could not retrieve stored history for{' '}
                  <strong>{hydratedStructuralResult.retrievalFailureCount} candidate(s)</strong>{' '}
                  due to a server/network issue (distinct from un-evaluated candidates).
                </p>
                {hydratedStructuralResult.retrievalErrorSummary && (
                  <p className="mt-1 font-mono text-[11px] text-amber-200">
                    Reason: {hydratedStructuralResult.retrievalErrorSummary}
                  </p>
                )}
              </div>
            </div>
          )}

        {/* Labeled Search & Filter Controls */}
        <div className="grid grid-cols-1 gap-3 rounded-xl border border-slate-800 bg-[#070e1d] p-4 sm:grid-cols-2 lg:grid-cols-6">
          <div>
            <label
              htmlFor="lb-search-input"
              className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-slate-400"
            >
              Search ID or Sequence
            </label>
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400"
                aria-hidden="true"
              />
              <input
                id="lb-search-input"
                type="text"
                placeholder="ID or motif..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#040914] py-2 pl-8 pr-3 text-xs text-white placeholder:text-slate-500 focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-400/40"
              />
            </div>
          </div>

          <div>
            <label
              htmlFor="lb-generator-filter"
              className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-slate-400"
            >
              Generator Model
            </label>
            <select
              id="lb-generator-filter"
              value={generatorFilter}
              onChange={(e) => setGeneratorFilter(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-[#040914] px-2.5 py-2 text-xs text-white focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-400/40"
            >
              <option value="all">All Models</option>
              <option value="proteinsolver">ProteinSolver</option>
              <option value="proteinmpnn">ProteinMPNN</option>
              <option value="esmif1">ESM-IF1</option>
              <option value="multi_model">Multi-Model Consensus</option>
            </select>
          </div>

          <div>
            <label
              htmlFor="lb-pareto-filter"
              className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-slate-400"
            >
              Pareto Rank Filter
            </label>
            <select
              id="lb-pareto-filter"
              value={paretoFilter}
              onChange={(e) =>
                setParetoFilter(e.target.value as 'all' | 'front_1' | 'ranked' | 'ineligible')
              }
              className="w-full rounded-lg border border-slate-700 bg-[#040914] px-2.5 py-2 text-xs text-white focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-400/40"
            >
              <option value="all">All Pareto Ranks</option>
              <option value="front_1">Pareto Optimal (Front 1)</option>
              <option value="ranked">Ranked Candidates</option>
              <option value="ineligible">Ineligible Only</option>
            </select>
          </div>

          <div>
            <label
              htmlFor="lb-structural-filter"
              className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-slate-400"
            >
              Structural Evaluation
            </label>
            <select
              id="lb-structural-filter"
              value={structuralFilter}
              onChange={(e) => setStructuralFilter(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-[#040914] px-2.5 py-2 text-xs text-white focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-400/40"
            >
              <option value="all">All Structural States</option>
              <option value="evaluated">Evaluated Only</option>
              <option value="skipped">Skipped Only</option>
              <option value="failed">Failed Only</option>
              <option value="not_available">Not Available</option>
            </select>
          </div>

          <div>
            <label
              htmlFor="lb-validation-filter"
              className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-slate-400"
            >
              Sequence Validation
            </label>
            <select
              id="lb-validation-filter"
              value={validationFilter}
              onChange={(e) => setValidationFilter(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-[#040914] px-2.5 py-2 text-xs text-white focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-400/40"
            >
              <option value="all">All Validation States</option>
              <option value="valid">Valid Sequence</option>
              <option value="invalid">Invalid Sequence</option>
              <option value="pending">Pending Validation</option>
            </select>
          </div>

          <div>
            <label
              htmlFor="lb-novelty-filter"
              className="mb-1 block text-[10px] font-semibold uppercase tracking-wider text-slate-400"
            >
              Target Novelty
            </label>
            <select
              id="lb-novelty-filter"
              value={noveltyFilter}
              onChange={(e) => setNoveltyFilter(e.target.value)}
              className="w-full rounded-lg border border-slate-700 bg-[#040914] px-2.5 py-2 text-xs text-white focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-400/40"
            >
              <option value="all">All Variants</option>
              <option value="novel">Different from Target</option>
              <option value="identical">Identical to Target</option>
            </select>
          </div>
        </div>

        {/* Sort Order Banner */}
        <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-[11px] text-slate-400">
          <span>
            {sortField === 'original' ? (
              <>
                Sort: <strong className="text-slate-200">Original Sampling Order</strong>
              </>
            ) : (
              <>
                Sorted by:{' '}
                <strong className="capitalize text-cyan-200">{sortField.replace(/_/g, ' ')}</strong>{' '}
                ({sortDirection === 'asc' ? 'Ascending' : 'Descending'})
              </>
            )}
          </span>
          {sortField !== 'original' && (
            <button
              type="button"
              onClick={() => {
                setSortField('original');
                setSortDirection('desc');
              }}
              className="font-medium text-cyan-300 underline hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
            >
              Reset to original order
            </button>
          )}
        </div>

        {/* Desktop Leaderboard Table */}
        <div className="hidden overflow-x-auto rounded-xl border border-slate-800 bg-[#070e1d] md:block">
          <table className="w-full min-w-[1120px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-800 bg-[#040914] text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                <th scope="col" className="px-3 py-2.5">
                  Inspect
                </th>
                <th scope="col" className="px-3 py-2.5">
                  <button
                    type="button"
                    onClick={() => handleSortClick('candidate_id')}
                    className="inline-flex items-center hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    <span>Candidate ID</span>
                    {renderSortIndicator('candidate_id')}
                  </button>
                </th>
                <th scope="col" className="px-3 py-2.5 text-center">
                  <button
                    type="button"
                    onClick={() => handleSortClick('pareto_rank')}
                    className="inline-flex items-center hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    <span>Pareto Rank</span>
                    {renderSortIndicator('pareto_rank')}
                  </button>
                </th>
                <th scope="col" className="px-3 py-2.5">
                  Models
                </th>
                <th scope="col" className="px-2 py-2.5">
                  Val
                </th>
                <th scope="col" className="px-2 py-2.5 text-right">
                  <button
                    type="button"
                    onClick={() => handleSortClick('occurrences')}
                    className="inline-flex items-center hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    <span>Occ</span>
                    {renderSortIndicator('occurrences')}
                  </button>
                </th>
                <th scope="col" className="px-3 py-2.5 text-right">
                  <button
                    type="button"
                    onClick={() => handleSortClick('solubility')}
                    className="inline-flex items-center gap-1 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    <span>Solubility [0–1]</span>
                    {activeObjectiveKeys.has('solubility') && (
                      <span className="text-[9px] text-emerald-400">(↑)</span>
                    )}
                    {renderSortIndicator('solubility')}
                  </button>
                </th>
                <th scope="col" className="px-3 py-2.5 text-right">
                  <button
                    type="button"
                    onClick={() => handleSortClick('predicted_tm')}
                    className="inline-flex items-center gap-1 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    <span>Pred Tm (°C)</span>
                    {activeObjectiveKeys.has('melting_temperature') && (
                      <span className="text-[9px] text-emerald-400">(↑)</span>
                    )}
                    {renderSortIndicator('predicted_tm')}
                  </button>
                </th>
                <th scope="col" className="px-2 py-2.5 text-center">
                  3D Pred
                </th>
                <th scope="col" className="px-3 py-2.5 text-right">
                  <button
                    type="button"
                    onClick={() => handleSortClick('mean_plddt')}
                    className="inline-flex items-center gap-1 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    <span>Mean pLDDT [0–100]</span>
                    {activeObjectiveKeys.has('mean_plddt') && (
                      <span className="text-[9px] text-emerald-400">(↑)</span>
                    )}
                    {renderSortIndicator('mean_plddt')}
                  </button>
                </th>
                <th scope="col" className="px-3 py-2.5 text-right">
                  <button
                    type="button"
                    onClick={() => handleSortClick('fixed_tm_score')}
                    className="inline-flex items-center gap-1 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    <span>TM-like [0–1]</span>
                    {activeObjectiveKeys.has('fixed_alignment_tm_score') && (
                      <span className="text-[9px] text-emerald-400">(↑)</span>
                    )}
                    {renderSortIndicator('fixed_tm_score')}
                  </button>
                </th>
                <th scope="col" className="px-3 py-2.5 text-right">
                  <button
                    type="button"
                    onClick={() => handleSortClick('rmsd')}
                    className="inline-flex items-center gap-1 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    <span>Cα RMSD (Å)</span>
                    {renderSortIndicator('rmsd')}
                  </button>
                </th>
                <th scope="col" className="px-2 py-2.5 text-right">
                  <button
                    type="button"
                    onClick={() => handleSortClick('alignment_length')}
                    className="inline-flex items-center hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    <span>Pairs</span>
                    {renderSortIndicator('alignment_length')}
                  </button>
                </th>
                <th scope="col" className="px-3 py-2.5 text-right">
                  <button
                    type="button"
                    onClick={() => handleSortClick('sequence_identity')}
                    className="inline-flex items-center hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    <span>Seq Id (%)</span>
                    {renderSortIndicator('sequence_identity')}
                  </button>
                </th>
                <th scope="col" className="px-3 py-2.5 text-center">
                  Explain
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/75 text-slate-200">
              {sortedRows.length === 0 ? (
                <tr>
                  <td colSpan={15} className="px-4 py-8 text-center text-slate-400">
                    <AlertCircle className="mx-auto mb-2 h-6 w-6 text-slate-500" aria-hidden="true" />
                    <p className="text-xs font-medium text-white">
                      No candidates match current filters.
                    </p>
                    <p className="mt-1 text-[11px] text-slate-400">
                      Try adjusting the search query or resetting filters.
                    </p>
                  </td>
                </tr>
              ) : (
                sortedRows.map((row) => {
                  const isExpanded = expandedCandidateId === row.candidateId;
                  const detailId = `lb-detail-${row.candidateId}`;
                  return (
                    <React.Fragment key={row.candidateId}>
                      <tr
                        className={`transition-colors ${
                          isExpanded ? 'bg-cyan-950/25' : 'hover:bg-[#0e1a33]/85'
                        }`}
                      >
                        <td className="px-3 py-2.5">
                          <button
                            type="button"
                            onClick={() => toggleExpandCandidate(row.candidateId)}
                            aria-expanded={isExpanded}
                            aria-controls={detailId}
                            aria-label={`${isExpanded ? 'Hide' : 'Inspect'} details for ${
                              row.candidateId
                            }`}
                            className="inline-flex min-h-[30px] items-center gap-1 rounded border border-slate-700 bg-[#0b1426] px-2 py-1 text-[11px] font-medium text-cyan-200 hover:border-cyan-500/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                          >
                            {isExpanded ? (
                              <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                            ) : (
                              <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                            )}
                            <span>{isExpanded ? 'Hide' : 'Details'}</span>
                          </button>
                        </td>

                        <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[11px] font-semibold text-cyan-200">
                          {row.candidateId}
                        </td>

                        <td className="whitespace-nowrap px-3 py-2.5 text-center">
                          {row.rankingStatus === 'ranked' ? (
                            row.isNonDominated || row.paretoFront === 1 ? (
                              <span className="rounded-full border border-emerald-500/40 bg-emerald-950/50 px-2 py-0.5 font-mono text-[10px] font-semibold text-emerald-300">
                                Rank {row.paretoRank} · F1 (Optimal)
                              </span>
                            ) : (
                              <span className="rounded-full border border-cyan-500/35 bg-cyan-950/40 px-2 py-0.5 font-mono text-[10px] text-cyan-200">
                                Rank {row.paretoRank} · F{row.paretoFront}
                              </span>
                            )
                          ) : row.rankingStatus === 'ineligible' ? (
                            <span
                              className="rounded-full border border-amber-500/40 bg-amber-950/40 px-2 py-0.5 font-mono text-[10px] text-amber-200"
                              title={row.ineligibleReason || 'Ineligible'}
                            >
                              Ineligible
                            </span>
                          ) : (
                            <span className="font-mono text-[11px] text-slate-500">—</span>
                          )}
                        </td>

                        <td className="whitespace-nowrap px-3 py-2.5">
                          {renderGeneratorBadges(row.sourceModels)}
                        </td>

                        <td className="whitespace-nowrap px-2 py-2.5 text-[11px]">
                          {row.validationStatus === 'valid' ? (
                            <span className="font-medium text-emerald-300">Valid</span>
                          ) : row.validationStatus === 'invalid' ? (
                            <span className="font-medium text-rose-300">Invalid</span>
                          ) : (
                            <span className="font-medium text-amber-300">Pending</span>
                          )}
                        </td>

                        <td className="px-2 py-2.5 text-right font-mono text-[11px] text-slate-300">
                          {row.occurrenceCount}
                        </td>

                        <td className="px-3 py-2.5 text-right font-mono text-[11px]">
                          {row.solubilityScore !== null ? (
                            <span className="font-semibold text-cyan-200">
                              {row.solubilityScore.toFixed(4)}
                            </span>
                          ) : row.solubilityStatus === 'failed' ? (
                            <span className="text-[10px] text-rose-300">Failed</span>
                          ) : row.solubilityStatus === 'skipped' ? (
                            <span className="text-[10px] text-amber-300">Skipped</span>
                          ) : (
                            <span className="text-slate-600">—</span>
                          )}
                        </td>

                        <td className="px-3 py-2.5 text-right font-mono text-[11px]">
                          {row.tmScore !== null ? (
                            <span className="font-semibold text-amber-200">
                              {row.tmScore.toFixed(1)} °C
                            </span>
                          ) : row.tmStatus === 'failed' ? (
                            <span className="text-[10px] text-rose-300">Failed</span>
                          ) : row.tmStatus === 'skipped' ? (
                            <span className="text-[10px] text-amber-300">Skipped</span>
                          ) : (
                            <span className="text-slate-600">—</span>
                          )}
                        </td>

                        <td className="whitespace-nowrap px-2 py-2.5 text-center">
                          {row.colabStructureStatus === 'completed' ||
                          row.colabStructureStatus === 'imported' ? (
                            <span className="rounded border border-emerald-500/35 bg-emerald-950/35 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300">
                              Imported
                            </span>
                          ) : row.colabStructureStatus === 'pending' ? (
                            <span className="rounded border border-cyan-500/35 bg-cyan-950/35 px-1.5 py-0.5 text-[10px] font-medium text-cyan-200">
                              Pending
                            </span>
                          ) : row.colabStructureStatus === 'failed' ? (
                            <span className="rounded border border-rose-500/35 bg-rose-950/35 px-1.5 py-0.5 text-[10px] font-medium text-rose-300">
                              Failed
                            </span>
                          ) : (
                            <span className="text-[10px] text-slate-600">—</span>
                          )}
                        </td>

                        <td className="px-3 py-2.5 text-right font-mono text-[11px]">
                          {row.meanPlddt !== null ? (
                            <span className="font-semibold text-white">
                              {row.meanPlddt.toFixed(1)}
                            </span>
                          ) : (
                            <span className="text-slate-600">—</span>
                          )}
                        </td>

                        <td className="px-3 py-2.5 text-right font-mono text-[11px]">
                          {row.fixedAlignmentTmScore !== null ? (
                            <span className="font-semibold text-cyan-200">
                              {row.fixedAlignmentTmScore.toFixed(4)}
                            </span>
                          ) : (
                            <span className="text-slate-600">—</span>
                          )}
                        </td>

                        <td className="px-3 py-2.5 text-right font-mono text-[11px]">
                          {row.alignedRmsd !== null ? (
                            <span className="font-medium text-white">
                              {row.alignedRmsd.toFixed(4)} Å
                            </span>
                          ) : (
                            <span className="text-slate-600">—</span>
                          )}
                        </td>

                        <td className="px-2 py-2.5 text-right font-mono text-[11px] text-slate-200">
                          {row.alignmentLength !== null ? (
                            <span>{row.alignmentLength}</span>
                          ) : (
                            <span className="text-slate-600">—</span>
                          )}
                        </td>

                        <td className="px-3 py-2.5 text-right font-mono text-[11px]">
                          {row.sequenceIdentity !== null ? (
                            <span className="font-medium text-teal-200">
                              {(row.sequenceIdentity * 100).toFixed(1)}%
                            </span>
                          ) : (
                            <span className="text-slate-600">—</span>
                          )}
                        </td>

                        <td className="whitespace-nowrap px-3 py-2.5 text-center">
                          {row.rankingStatus === 'ranked' &&
                          (row.isNonDominated || row.paretoFront === 1) ? (
                            <button
                              type="button"
                              onClick={() => openWhyOptimalForRow(row)}
                              className="inline-flex min-h-[28px] items-center gap-1 rounded border border-emerald-500/40 bg-emerald-950/45 px-2 py-0.5 text-[10px] font-semibold text-emerald-200 hover:bg-emerald-950/75 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                            >
                              <Sparkles className="h-3 w-3" aria-hidden="true" />
                              <span>Why Optimal?</span>
                            </button>
                          ) : row.rankingStatus === 'ranked' ? (
                            <span className="font-mono text-[10px] text-slate-400">
                              Front {row.paretoFront}
                            </span>
                          ) : (
                            <span className="text-[10px] text-slate-600">—</span>
                          )}
                        </td>
                      </tr>

                      {isExpanded && (
                        <tr id={detailId} className="bg-[#040914]/90">
                          <td colSpan={15} className="p-4">
                            {renderExpandedDetail(row)}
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

        {/* Mobile Leaderboard Cards */}
        <div className="space-y-3 md:hidden">
          {sortedRows.length === 0 ? (
            <div className="rounded-xl border border-slate-800 bg-[#070e1d] p-6 text-center text-xs text-slate-400">
              No candidates match current filters.
            </div>
          ) : (
            sortedRows.map((row) => {
              const isExpanded = expandedCandidateId === row.candidateId;
              const detailId = `lb-mob-${row.candidateId}`;
              return (
                <div
                  key={row.candidateId}
                  className="space-y-3 rounded-xl border border-slate-800 bg-[#070e1d] p-4 text-xs"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-mono font-semibold text-cyan-200">
                      {row.candidateId}
                    </span>
                    {renderStructuralStatusBadge(row.structuralStatus)}
                  </div>

                  <div className="grid grid-cols-2 gap-2 text-[11px]">
                    <div>
                      <span className="text-slate-400">Mean pLDDT [0–100]:</span>{' '}
                      <span className="font-mono text-white">
                        {row.meanPlddt !== null ? row.meanPlddt.toFixed(1) : '—'}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-400">TM-like:</span>{' '}
                      <span className="font-mono text-cyan-200">
                        {row.fixedAlignmentTmScore !== null
                          ? row.fixedAlignmentTmScore.toFixed(4)
                          : '—'}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-400">Cα RMSD:</span>{' '}
                      <span className="font-mono text-white">
                        {row.alignedRmsd !== null ? `${row.alignedRmsd.toFixed(4)} Å` : '—'}
                      </span>
                    </div>
                    <div>
                      <span className="text-slate-400">Pairs:</span>{' '}
                      <span className="font-mono text-slate-200">
                        {row.alignmentLength ?? '—'}
                      </span>
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => toggleExpandCandidate(row.candidateId)}
                      aria-expanded={isExpanded}
                      aria-controls={detailId}
                      className="inline-flex min-h-[32px] items-center gap-1 rounded border border-slate-700 bg-[#0b1426] px-2.5 py-1 text-[11px] font-medium text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                    >
                      {isExpanded ? (
                        <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                      ) : (
                        <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                      )}
                      <span>{isExpanded ? 'Hide Details' : 'Inspect Details'}</span>
                    </button>

                    {row.rankingStatus === 'ranked' &&
                      (row.isNonDominated || row.paretoFront === 1) && (
                        <button
                          type="button"
                          onClick={() => openWhyOptimalForRow(row)}
                          className="inline-flex min-h-[32px] items-center gap-1 rounded border border-emerald-500/40 bg-emerald-950/45 px-2.5 py-1 text-[11px] font-semibold text-emerald-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                        >
                          <Sparkles className="h-3 w-3" aria-hidden="true" />
                          <span>Why Optimal?</span>
                        </button>
                      )}
                  </div>

                  {isExpanded && <div id={detailId}>{renderExpandedDetail(row)}</div>}
                </div>
              );
            })
          )}
        </div>
      </div>

      <WhyOptimalModal
        open={Boolean(whyOptimalTarget)}
        onOpenChange={(open) => {
          if (!open) setWhyOptimalTarget(null);
        }}
        candidate={whyOptimalTarget}
        rankingData={rankingData}
        selectedProfileId={rankingData?.profile_id || selectedProfileId}
        surface="dark"
      />
    </section>
  );
};

export default CandidateLeaderboardCard;
