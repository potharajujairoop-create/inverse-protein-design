import React, { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertCircle,
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronRight,
  Compass,
  Copy,
  Info,
  Loader2,
  Play,
  RefreshCw,
  ShieldAlert,
} from 'lucide-react';
import { useCopyFeedback } from '@/features/candidates';
import {
  evaluateGenerationStructure,
  getColabPredictionStatus,
  getGenerationStructuralEvaluation,
} from '@/services/apiServices';
import type {
  CandidateStructuralEvaluationItem,
  ColabPredictionStatusResponse,
  GenerationStructuralEvaluationResponse,
} from '@/types/api';

interface StructuralEvaluationCardProps {
  generationId: string;
  candidatesCount: number;
  onEvaluationComplete?: (result: GenerationStructuralEvaluationResponse) => void;
}

function getBatchBadgeClass(status: string): string {
  switch (status) {
    case 'completed':
      return 'border-emerald-500/40 bg-emerald-950/40 text-emerald-300';
    case 'partially_completed':
      return 'border-amber-500/40 bg-amber-950/40 text-amber-200';
    case 'failed':
      return 'border-rose-500/40 bg-rose-950/40 text-rose-300';
    default:
      return 'border-slate-700 bg-slate-900 text-slate-300';
  }
}

function getItemBadgeClass(status: string): string {
  switch (status) {
    case 'evaluated':
      return 'border-emerald-500/40 bg-emerald-950/40 text-emerald-300';
    case 'failed':
      return 'border-rose-500/40 bg-rose-950/40 text-rose-300';
    case 'skipped':
      return 'border-amber-500/40 bg-amber-950/40 text-amber-200';
    default:
      return 'border-slate-700 bg-slate-900 text-slate-300';
  }
}

export const StructuralEvaluationCard: React.FC<StructuralEvaluationCardProps> = ({
  generationId,
  candidatesCount,
  onEvaluationComplete,
}) => {
  const queryClient = useQueryClient();
  const { copyText, getStatus } = useCopyFeedback();

  const [evaluationResult, setEvaluationResult] =
    useState<GenerationStructuralEvaluationResponse | null>(null);
  const [filterStatus, setFilterStatus] = useState<
    'all' | 'evaluated' | 'skipped' | 'not_evaluated' | 'failed'
  >('all');
  const [expandedCandidateId, setExpandedCandidateId] = useState<string | null>(null);

  useEffect(() => {
    setEvaluationResult(null);
    setExpandedCandidateId(null);
    setFilterStatus('all');
  }, [generationId]);

  const {
    data: persistedEvaluation,
    isLoading: isLoadingEvaluation,
    error: evaluationQueryError,
  } = useQuery<GenerationStructuralEvaluationResponse, Error>({
    queryKey: ['generationStructuralEvaluation', generationId],
    queryFn: async () => {
      if (!generationId || !generationId.trim()) {
        throw new Error('Generation ID is required.');
      }
      return await getGenerationStructuralEvaluation(generationId.trim());
    },
    enabled: Boolean(generationId && generationId.trim()),
    staleTime: 30000,
    retry: (failureCount, error: unknown) => {
      const status = (error as { response?: { status?: number } })?.response?.status;
      if (status === 404) return false;
      return failureCount < 2;
    },
  });

  const effectiveEvaluationResult = evaluationResult ?? persistedEvaluation ?? null;

  useEffect(() => {
    if (
      persistedEvaluation &&
      persistedEvaluation.status !== 'not_evaluated' &&
      !evaluationResult
    ) {
      onEvaluationComplete?.(persistedEvaluation);
    }
  }, [persistedEvaluation, evaluationResult, onEvaluationComplete]);

  const {
    data: predictionStatus,
    isFetching: isFetchingStatus,
    error: statusError,
    refetch: refetchStatus,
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

  const evaluationMutation = useMutation<GenerationStructuralEvaluationResponse, Error>({
    mutationFn: async () => {
      if (!generationId || !generationId.trim()) {
        throw new Error('Generation ID is required.');
      }
      return await evaluateGenerationStructure(generationId.trim(), false);
    },
    onSuccess: (data) => {
      setEvaluationResult(data);
      onEvaluationComplete?.(data);
      queryClient.setQueryData(['generationStructuralEvaluation', generationId.trim()], data);
    },
  });

  const handleExecuteEvaluation = () => {
    if (!generationId.trim() || evaluationMutation.isPending) {
      return;
    }
    evaluationMutation.mutate();
  };

  const toggleExpandCandidate = (id: string) => {
    setExpandedCandidateId((prev) => (prev === id ? null : id));
  };

  const structuresPredicted = predictionStatus?.structures_predicted ?? null;
  const isReadyToEvaluate =
    typeof structuresPredicted === 'number' &&
    Number.isFinite(structuresPredicted) &&
    structuresPredicted > 0;

  const isEvaluating = evaluationMutation.isPending;
  const hasEvaluatedData =
    effectiveEvaluationResult && effectiveEvaluationResult.status !== 'not_evaluated';

  const items: CandidateStructuralEvaluationItem[] = effectiveEvaluationResult?.items ?? [];
  const notEvaluatedCount =
    effectiveEvaluationResult?.not_evaluated_candidates ??
    items.filter((item) => item.status === 'not_evaluated').length;

  const filteredItems = items.filter((item) => {
    if (filterStatus === 'all') return true;
    return item.status === filterStatus;
  });

  const renderCoverageMetric = (val?: number | null) =>
    typeof val === 'number' && Number.isFinite(val) ? `${(val * 100).toFixed(1)}%` : '—';

  const renderAlignedPairIdentity = (item: CandidateStructuralEvaluationItem) => {
    const derived =
      item.aligned_pair_identity ??
      (typeof item.sequence_identity === 'number' &&
      typeof item.target_alignment_coverage === 'number' &&
      item.target_alignment_coverage > 0
        ? Math.round((item.sequence_identity / item.target_alignment_coverage) * 10000) / 10000
        : null);
    return typeof derived === 'number' && Number.isFinite(derived)
      ? `${(derived * 100).toFixed(1)}%`
      : null;
  };

  const renderDetailPanel = (item: CandidateStructuralEvaluationItem) => {
    const predCopyStatus = item.prediction_id ? getStatus(`seval-pred:${item.candidate_id}`) : undefined;
    const evalCopyStatus = item.evaluation_id ? getStatus(`seval-eval:${item.candidate_id}`) : undefined;
    const alignedIdentity = renderAlignedPairIdentity(item);

    return (
      <div className="space-y-3 text-[11px] text-slate-300">
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-4">
          {item.target_chain_id && (
            <div>
              <span className="block text-slate-400">Target Chain</span>
              <span className="font-mono font-semibold text-white">{item.target_chain_id}</span>
            </div>
          )}
          {item.candidate_chain_id && (
            <div>
              <span className="block text-slate-400">Candidate Chain</span>
              <span className="font-mono font-semibold text-white">{item.candidate_chain_id}</span>
            </div>
          )}
          {item.d0_angstrom !== null && typeof item.d0_angstrom === 'number' && (
            <div>
              <span className="block text-slate-400">Scaling Factor (d0)</span>
              <span className="font-mono text-cyan-200">{item.d0_angstrom.toFixed(3)} Å</span>
            </div>
          )}
          {item.tm_score_type && (
            <div>
              <span className="block text-slate-400">Score Algorithm</span>
              <span className="font-mono text-slate-200">{item.tm_score_type}</span>
            </div>
          )}
          <div>
            <span className="block text-slate-400">Target Alignment Coverage</span>
            <span className="font-mono text-teal-200">
              {renderCoverageMetric(item.target_alignment_coverage)}
            </span>
          </div>
          <div>
            <span className="block text-slate-400">Candidate Alignment Coverage</span>
            <span className="font-mono text-teal-200">
              {renderCoverageMetric(item.candidate_alignment_coverage)}
            </span>
          </div>
          <div>
            <span className="block text-slate-400">Target Cα Availability</span>
            <span className="font-mono text-slate-200">
              {renderCoverageMetric(item.target_coordinate_coverage)}
            </span>
          </div>
          <div>
            <span className="block text-slate-400">Candidate Cα Availability</span>
            <span className="font-mono text-slate-200">
              {renderCoverageMetric(item.candidate_coordinate_coverage)}
            </span>
          </div>
          {alignedIdentity && (
            <div>
              <span className="block text-slate-400">Aligned-Pair Identity</span>
              <span className="font-mono text-slate-200">{alignedIdentity}</span>
            </div>
          )}
          {item.evaluated_at && (
            <div>
              <span className="block text-slate-400">Evaluated At</span>
              <span className="font-mono text-slate-300">{item.evaluated_at}</span>
            </div>
          )}
          {item.prediction_id && (
            <div className="min-w-0">
              <span className="block truncate text-slate-400">Prediction ID</span>
              <div className="mt-0.5 flex items-center gap-1.5">
                <code className="truncate font-mono text-slate-200">{item.prediction_id}</code>
                <button
                  type="button"
                  onClick={() => copyText(`seval-pred:${item.candidate_id}`, item.prediction_id!)}
                  aria-label={`Copy prediction ID for ${item.candidate_id}`}
                  className="inline-flex shrink-0 items-center gap-1 rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[10px] text-slate-200 hover:border-cyan-500/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  {predCopyStatus === 'copied' ? (
                    <Check className="h-3 w-3 text-emerald-400" />
                  ) : predCopyStatus === 'error' ? (
                    <span className="text-rose-300">Err</span>
                  ) : (
                    <Copy className="h-3 w-3" />
                  )}
                </button>
              </div>
            </div>
          )}
          {item.evaluation_id && (
            <div className="min-w-0">
              <span className="block truncate text-slate-400">Evaluation ID</span>
              <div className="mt-0.5 flex items-center gap-1.5">
                <code className="truncate font-mono text-slate-200">{item.evaluation_id}</code>
                <button
                  type="button"
                  onClick={() => copyText(`seval-eval:${item.candidate_id}`, item.evaluation_id!)}
                  aria-label={`Copy evaluation ID for ${item.candidate_id}`}
                  className="inline-flex shrink-0 items-center gap-1 rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[10px] text-slate-200 hover:border-cyan-500/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  {evalCopyStatus === 'copied' ? (
                    <Check className="h-3 w-3 text-emerald-400" />
                  ) : evalCopyStatus === 'error' ? (
                    <span className="text-rose-300">Err</span>
                  ) : (
                    <Copy className="h-3 w-3" />
                  )}
                </button>
              </div>
            </div>
          )}
        </div>

        {item.skip_reason && (
          <div className="rounded-lg border border-amber-500/35 bg-amber-950/25 p-2.5 text-amber-200">
            <strong>Skip Reason:</strong> {item.skip_reason}
          </div>
        )}

        {item.error_message && (
          <div className="rounded-lg border border-rose-500/35 bg-rose-950/30 p-2.5 text-rose-200">
            <strong>Superposition Error:</strong> {item.error_message}
          </div>
        )}

        {item.comparison_warnings && item.comparison_warnings.length > 0 && (
          <div className="space-y-1 rounded-lg border border-slate-700/80 bg-[#070e1d] p-2.5">
            <div className="flex items-center gap-1.5 font-semibold text-amber-200">
              <AlertTriangle className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
              <span>Methodological Notes</span>
            </div>
            <ul className="list-disc list-inside space-y-0.5 text-slate-300">
              {item.comparison_warnings.map((warn, idx) => (
                <li key={idx}>{warn}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
    );
  };

  return (
    <section
      aria-labelledby="struct-eval-heading"
      className="rounded-xl border border-slate-800 bg-[#0b1426] shadow-lg overflow-hidden"
    >
      {/* Header */}
      <div className="border-b border-slate-800/90 bg-[#070e1d] px-5 py-4 sm:px-6">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-cyan-500/30 bg-cyan-950/50 text-cyan-300">
              <Compass className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2 id="struct-eval-heading" className="text-base font-semibold text-white">
                  3. Evaluate Structural Similarity (Kabsch Superposition)
                </h2>
                <span className="rounded-full border border-cyan-500/30 bg-cyan-950/40 px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-cyan-300">
                  Step 3 · Rigid Alignment
                </span>
              </div>
              <p className="mt-1 text-xs leading-relaxed text-slate-300">
                Compute optimal Kabsch Cα rigid-body superposition on imported predicted structures
                against the target backbone to extract Cα RMSD (Å), fixed-alignment TM-like score,
                and alignment coverages.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={handleExecuteEvaluation}
            disabled={!isReadyToEvaluate || isEvaluating || !generationId.trim()}
            className="inline-flex min-h-[38px] shrink-0 items-center justify-center gap-2 rounded-lg border border-cyan-500/40 bg-gradient-to-r from-cyan-600 to-teal-600 px-4 py-2 text-xs font-semibold text-white shadow-sm transition-all hover:from-cyan-500 hover:to-teal-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isEvaluating ? (
              <>
                <Loader2
                  className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none"
                  aria-hidden="true"
                />
                <span>Computing Superposition...</span>
              </>
            ) : (
              <>
                <Play className="h-3.5 w-3.5" aria-hidden="true" />
                <span>
                  {hasEvaluatedData ? 'Re-run Structural Evaluation' : 'Execute Structural Evaluation'}
                </span>
              </>
            )}
          </button>
        </div>
      </div>

      <div className="p-5 sm:p-6 space-y-4">
        {/* Prediction Readiness Bar */}
        <div className="flex flex-col gap-3 rounded-xl border border-slate-800 bg-[#070e1d] px-4 py-3 text-xs sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-center gap-2">
            <span className="font-medium text-slate-400">Prediction Readiness:</span>
            {predictionStatus ? (
              <span
                className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold capitalize ${
                  predictionStatus.status === 'fully_imported'
                    ? 'border-emerald-500/40 bg-emerald-950/40 text-emerald-300'
                    : predictionStatus.status === 'partially_imported'
                    ? 'border-amber-500/40 bg-amber-950/40 text-amber-200'
                    : 'border-slate-700 bg-slate-900 text-slate-300'
                }`}
              >
                {predictionStatus.status.replace('_', ' ')}
              </span>
            ) : (
              <span className="text-slate-400">Checking prediction status...</span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-4 text-slate-300">
            <span>
              Total:{' '}
              <strong className="font-mono text-white">
                {predictionStatus?.total_candidates ?? candidatesCount}
              </strong>
            </span>
            <span>
              Imported:{' '}
              <strong className="font-mono text-emerald-300">
                {predictionStatus?.structures_predicted !== undefined
                  ? predictionStatus.structures_predicted
                  : '—'}
              </strong>
            </span>
            <span>
              Failed:{' '}
              <strong
                className={`font-mono ${
                  predictionStatus && predictionStatus.structures_failed > 0
                    ? 'text-rose-300'
                    : 'text-slate-300'
                }`}
              >
                {predictionStatus?.structures_failed !== undefined
                  ? predictionStatus.structures_failed
                  : '—'}
              </strong>
            </span>
            <button
              type="button"
              onClick={() => refetchStatus()}
              disabled={isFetchingStatus || !generationId.trim()}
              className="inline-flex min-h-[30px] items-center gap-1 rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-slate-200 hover:border-slate-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 disabled:opacity-50"
            >
              <RefreshCw
                className={`h-3 w-3 text-cyan-400 ${
                  isFetchingStatus ? 'animate-spin motion-reduce:animate-none' : ''
                }`}
                aria-hidden="true"
              />
              <span>Refresh</span>
            </button>
          </div>
        </div>

        {/* Readiness Warning */}
        {!isReadyToEvaluate && !statusError && (
          <div
            role="status"
            className="flex items-start gap-2.5 rounded-lg border border-amber-500/35 bg-amber-950/20 p-3.5 text-xs text-amber-100"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" aria-hidden="true" />
            <div>
              <p className="font-semibold text-amber-200">
                Imported ESMFold Structures Required
              </p>
              <p className="mt-1 text-amber-100/85">
                No completed ESMFold structures are imported for this cohort yet. Complete Step 1
                (Export) and Step 2 (Import Colab ZIP) above before running Kabsch superposition.
              </p>
            </div>
          </div>
        )}

        {statusError && (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-lg border border-rose-500/40 bg-rose-950/30 p-3.5 text-xs text-rose-100"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />
            <div>
              <p className="font-semibold text-rose-200">Prediction Status Retrieval Error</p>
              <p className="mt-1 text-rose-200/90">
                Could not retrieve structure readiness: {statusError.message}
              </p>
            </div>
          </div>
        )}

        {evaluationMutation.isError && (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-lg border border-rose-500/40 bg-rose-950/30 p-3.5 text-xs text-rose-100"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />
            <div>
              <p className="font-semibold text-rose-200">Structural Evaluation Failed</p>
              <p className="mt-1 text-rose-200/90">
                {evaluationMutation.error.message ||
                  'An error occurred during coordinate alignment and superposition.'}
              </p>
            </div>
          </div>
        )}

        {(isLoadingEvaluation || isEvaluating) && (
          <div
            role="status"
            aria-live="polite"
            className="flex items-center gap-2.5 rounded-lg border border-cyan-500/30 bg-cyan-950/20 px-4 py-3 text-xs text-cyan-200"
          >
            <Loader2
              className="h-4 w-4 shrink-0 animate-spin text-cyan-400 motion-reduce:animate-none"
              aria-hidden="true"
            />
            <span>
              {isEvaluating
                ? 'Running global sequence alignment, Kabsch SVD superposition, and RMSD / TM-like calculation...'
                : 'Checking for persisted structural evaluation records...'}
            </span>
          </div>
        )}

        {evaluationQueryError && (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-lg border border-rose-500/40 bg-rose-950/30 p-3.5 text-xs text-rose-100"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />
            <div>
              <p className="font-semibold text-rose-200">Structural Evaluation Retrieval Error</p>
              <p className="mt-1 text-rose-200/90">
                {evaluationQueryError.message || 'Could not load existing structural evaluations.'}
              </p>
            </div>
          </div>
        )}

        {/* Evaluation Results */}
        {effectiveEvaluationResult && (
          <div className="space-y-4">
            {/* Summary Strip */}
            <div className="grid grid-cols-2 gap-3 rounded-xl border border-slate-800 bg-[#070e1d] p-3.5 text-xs sm:grid-cols-4 lg:grid-cols-7">
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Batch Status
                </span>
                <span
                  className={`mt-1 inline-block rounded-full border px-2 py-0.5 text-[10px] font-semibold capitalize ${getBatchBadgeClass(
                    effectiveEvaluationResult.status
                  )}`}
                >
                  {effectiveEvaluationResult.status.replace('_', ' ')}
                </span>
              </div>
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Target Backbone
                </span>
                <span
                  className="mt-1 block font-mono font-medium text-cyan-200"
                  title={effectiveEvaluationResult.target_structure_id}
                >
                  {effectiveEvaluationResult.target_structure_id} (Chain{' '}
                  {effectiveEvaluationResult.selected_chain})
                </span>
              </div>
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Total
                </span>
                <span className="mt-1 block font-mono font-medium text-white">
                  {effectiveEvaluationResult.total_candidates}
                </span>
              </div>
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Evaluated
                </span>
                <span className="mt-1 block font-mono font-semibold text-emerald-300">
                  {effectiveEvaluationResult.evaluated_candidates}
                </span>
              </div>
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Skipped
                </span>
                <span className="mt-1 block font-mono text-amber-200">
                  {effectiveEvaluationResult.skipped_candidates}
                </span>
              </div>
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Not Evaluated
                </span>
                <span className="mt-1 block font-mono text-slate-300">
                  {effectiveEvaluationResult.not_evaluated_candidates ?? notEvaluatedCount}
                </span>
              </div>
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Failed
                </span>
                <span
                  className={`mt-1 block font-mono font-semibold ${
                    effectiveEvaluationResult.failed_candidates > 0
                      ? 'text-rose-300'
                      : 'text-slate-300'
                  }`}
                >
                  {effectiveEvaluationResult.failed_candidates}
                </span>
              </div>
            </div>

            {effectiveEvaluationResult.status === 'not_evaluated' && (
              <div className="flex items-start gap-2.5 rounded-lg border border-cyan-500/25 bg-cyan-950/20 p-3.5 text-xs text-slate-200">
                <Info className="mt-0.5 h-4 w-4 shrink-0 text-cyan-400" aria-hidden="true" />
                <div>
                  <p className="font-semibold text-white">No Previous Structural Evaluation Found</p>
                  <p className="mt-1 text-slate-300">
                    Cohort <code className="font-mono text-cyan-200">{generationId}</code> has no
                    persisted superposition metrics yet.
                    {isReadyToEvaluate
                      ? ' Click Execute Structural Evaluation above to align imported structures.'
                      : ' Import predicted ESMFold structures first in Step 2.'}
                  </p>
                </div>
              </div>
            )}

            {effectiveEvaluationResult.status === 'no_eligible_candidates' && (
              <div
                role="alert"
                className="flex items-start gap-2.5 rounded-lg border border-amber-500/35 bg-amber-950/25 p-3.5 text-xs text-amber-100"
              >
                <AlertTriangle
                  className="mt-0.5 h-4 w-4 shrink-0 text-amber-400"
                  aria-hidden="true"
                />
                <div>
                  <p className="font-semibold text-amber-200">No Eligible Candidate Structures</p>
                  <p className="mt-1 text-amber-100/85">
                    None of the candidates in this cohort possess an imported 3D structure eligible
                    for superposition.
                  </p>
                </div>
              </div>
            )}

            {effectiveEvaluationResult.status !== 'not_evaluated' && (
              <div className="overflow-hidden rounded-xl border border-slate-800 bg-[#070e1d]">
                {/* Filter Bar */}
                <div
                  role="group"
                  aria-label="Filter structural evaluation items"
                  className="flex flex-wrap gap-1.5 border-b border-slate-800 bg-[#040914] p-2"
                >
                  <button
                    type="button"
                    aria-pressed={filterStatus === 'all'}
                    onClick={() => setFilterStatus('all')}
                    className={`min-h-[32px] rounded-lg px-3 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                      filterStatus === 'all'
                        ? 'border border-cyan-500/40 bg-cyan-950/50 text-cyan-200'
                        : 'border border-transparent text-slate-400 hover:bg-slate-900 hover:text-slate-200'
                    }`}
                  >
                    All ({items.length})
                  </button>
                  <button
                    type="button"
                    aria-pressed={filterStatus === 'evaluated'}
                    onClick={() => setFilterStatus('evaluated')}
                    className={`min-h-[32px] rounded-lg px-3 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                      filterStatus === 'evaluated'
                        ? 'border border-emerald-500/40 bg-emerald-950/45 text-emerald-300'
                        : 'border border-transparent text-slate-400 hover:bg-slate-900 hover:text-slate-200'
                    }`}
                  >
                    Evaluated ({effectiveEvaluationResult.evaluated_candidates})
                  </button>
                  {effectiveEvaluationResult.skipped_candidates > 0 && (
                    <button
                      type="button"
                      aria-pressed={filterStatus === 'skipped'}
                      onClick={() => setFilterStatus('skipped')}
                      className={`min-h-[32px] rounded-lg px-3 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                        filterStatus === 'skipped'
                          ? 'border border-amber-500/40 bg-amber-950/45 text-amber-200'
                          : 'border border-transparent text-slate-400 hover:bg-slate-900 hover:text-slate-200'
                      }`}
                    >
                      Skipped ({effectiveEvaluationResult.skipped_candidates})
                    </button>
                  )}
                  {notEvaluatedCount > 0 && (
                    <button
                      type="button"
                      aria-pressed={filterStatus === 'not_evaluated'}
                      onClick={() => setFilterStatus('not_evaluated')}
                      className={`min-h-[32px] rounded-lg px-3 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                        filterStatus === 'not_evaluated'
                          ? 'border border-slate-600 bg-slate-800 text-slate-200'
                          : 'border border-transparent text-slate-400 hover:bg-slate-900 hover:text-slate-200'
                      }`}
                    >
                      Not Evaluated ({notEvaluatedCount})
                    </button>
                  )}
                  {effectiveEvaluationResult.failed_candidates > 0 && (
                    <button
                      type="button"
                      aria-pressed={filterStatus === 'failed'}
                      onClick={() => setFilterStatus('failed')}
                      className={`min-h-[32px] rounded-lg px-3 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                        filterStatus === 'failed'
                          ? 'border border-rose-500/40 bg-rose-950/45 text-rose-300'
                          : 'border border-transparent text-slate-400 hover:bg-slate-900 hover:text-slate-200'
                      }`}
                    >
                      Failed ({effectiveEvaluationResult.failed_candidates})
                    </button>
                  )}
                </div>

                {/* Desktop Table */}
                <div className="hidden overflow-x-auto md:block">
                  <table className="w-full border-collapse text-left text-xs">
                    <thead>
                      <tr className="border-b border-slate-800 bg-[#040914] text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                        <th className="px-3 py-2.5">Details</th>
                        <th className="px-3 py-2.5">Candidate</th>
                        <th className="px-3 py-2.5">Status</th>
                        <th className="px-3 py-2.5 text-right">Cα RMSD (Å)</th>
                        <th className="px-3 py-2.5 text-right">Fixed TM-like</th>
                        <th className="px-3 py-2.5 text-right">Pairs (Length)</th>
                        <th className="px-3 py-2.5 text-right">Target Cov.</th>
                        <th className="px-3 py-2.5 text-right">Cand. Cov.</th>
                        <th className="px-3 py-2.5 text-right">Mean pLDDT [0–100]</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/70">
                      {filteredItems.length === 0 ? (
                        <tr>
                          <td colSpan={9} className="py-6 text-center text-xs text-slate-400">
                            No candidates match the selected filter.
                          </td>
                        </tr>
                      ) : (
                        filteredItems.map((item) => {
                          const isExpanded = expandedCandidateId === item.candidate_id;
                          const detailId = `seval-detail-${item.candidate_id}`;
                          return (
                            <React.Fragment key={item.candidate_id}>
                              <tr
                                className={`transition-colors ${
                                  isExpanded ? 'bg-cyan-950/25' : 'hover:bg-[#0e1a33]/80'
                                }`}
                              >
                                <td className="px-3 py-2.5">
                                  <button
                                    type="button"
                                    onClick={() => toggleExpandCandidate(item.candidate_id)}
                                    aria-expanded={isExpanded}
                                    aria-controls={detailId}
                                    aria-label={`${
                                      isExpanded ? 'Collapse' : 'Expand'
                                    } alignment diagnostics for ${item.candidate_id}`}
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
                                <td className="px-3 py-2.5 font-mono font-semibold text-cyan-200">
                                  {item.candidate_id}
                                </td>
                                <td className="px-3 py-2.5">
                                  <span
                                    className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold capitalize ${getItemBadgeClass(
                                      item.status
                                    )}`}
                                  >
                                    {item.status.replace('_', ' ')}
                                  </span>
                                </td>
                                <td className="px-3 py-2.5 text-right font-mono text-white">
                                  {typeof item.aligned_rmsd === 'number' &&
                                  Number.isFinite(item.aligned_rmsd)
                                    ? `${item.aligned_rmsd.toFixed(4)} Å`
                                    : '—'}
                                </td>
                                <td className="px-3 py-2.5 text-right font-mono font-semibold text-cyan-200">
                                  {typeof item.tm_score === 'number' &&
                                  Number.isFinite(item.tm_score)
                                    ? item.tm_score.toFixed(4)
                                    : '—'}
                                </td>
                                <td className="px-3 py-2.5 text-right font-mono text-slate-200">
                                  {typeof item.alignment_length === 'number' &&
                                  Number.isFinite(item.alignment_length)
                                    ? `${item.alignment_length} pairs`
                                    : '—'}
                                </td>
                                <td className="px-3 py-2.5 text-right font-mono text-teal-200">
                                  {renderCoverageMetric(item.target_alignment_coverage)}
                                </td>
                                <td className="px-3 py-2.5 text-right font-mono text-teal-200">
                                  {renderCoverageMetric(item.candidate_alignment_coverage)}
                                </td>
                                <td className="px-3 py-2.5 text-right font-mono text-white">
                                  {typeof item.mean_plddt === 'number' &&
                                  Number.isFinite(item.mean_plddt)
                                    ? `${item.mean_plddt.toFixed(1)} / 100`
                                    : '—'}
                                </td>
                              </tr>
                              {isExpanded && (
                                <tr id={detailId} className="bg-[#040914]/90">
                                  <td colSpan={9} className="p-4">
                                    {renderDetailPanel(item)}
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

                {/* Mobile Cards */}
                <div className="divide-y divide-slate-800 md:hidden">
                  {filteredItems.length === 0 ? (
                    <p className="py-6 text-center text-xs text-slate-400">
                      No candidates match the selected filter.
                    </p>
                  ) : (
                    filteredItems.map((item) => {
                      const isExpanded = expandedCandidateId === item.candidate_id;
                      const detailId = `seval-mob-${item.candidate_id}`;
                      return (
                        <div key={item.candidate_id} className="p-3.5 space-y-2.5 text-xs">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-mono font-semibold text-cyan-200">
                              {item.candidate_id}
                            </span>
                            <span
                              className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold capitalize ${getItemBadgeClass(
                                item.status
                              )}`}
                            >
                              {item.status.replace('_', ' ')}
                            </span>
                          </div>
                          <div className="grid grid-cols-2 gap-2 text-[11px]">
                            <div>
                              <span className="text-slate-400">Cα RMSD:</span>{' '}
                              <span className="font-mono text-white">
                                {typeof item.aligned_rmsd === 'number'
                                  ? `${item.aligned_rmsd.toFixed(4)} Å`
                                  : '—'}
                              </span>
                            </div>
                            <div>
                              <span className="text-slate-400">TM-like:</span>{' '}
                              <span className="font-mono text-cyan-200">
                                {typeof item.tm_score === 'number'
                                  ? item.tm_score.toFixed(4)
                                  : '—'}
                              </span>
                            </div>
                            <div>
                              <span className="text-slate-400">pLDDT [0–100]:</span>{' '}
                              <span className="font-mono text-white">
                                {typeof item.mean_plddt === 'number'
                                  ? `${item.mean_plddt.toFixed(1)}`
                                  : '—'}
                              </span>
                            </div>
                            <div>
                              <span className="text-slate-400">Pairs:</span>{' '}
                              <span className="font-mono text-slate-200">
                                {item.alignment_length ?? '—'}
                              </span>
                            </div>
                          </div>
                          <button
                            type="button"
                            onClick={() => toggleExpandCandidate(item.candidate_id)}
                            aria-expanded={isExpanded}
                            aria-controls={detailId}
                            className="inline-flex min-h-[32px] items-center gap-1 rounded border border-slate-700 bg-[#0b1426] px-2.5 py-1 text-[11px] font-medium text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                          >
                            {isExpanded ? (
                              <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                            ) : (
                              <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                            )}
                            <span>{isExpanded ? 'Hide Diagnostics' : 'Inspect Diagnostics'}</span>
                          </button>
                          {isExpanded && (
                            <div id={detailId} className="border-t border-slate-800 pt-2.5">
                              {renderDetailPanel(item)}
                            </div>
                          )}
                        </div>
                      );
                    })
                  )}
                </div>
              </div>
            )}

            {/* Scientific Metric Definitions */}
            <div className="rounded-xl border border-slate-800 bg-[#070e1d] p-4 text-xs space-y-3">
              <div className="flex items-center gap-1.5 font-semibold text-white">
                <Info className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                <span>Metric Definitions &amp; Methodological Boundaries</span>
              </div>
              <div className="grid grid-cols-1 gap-3 text-[11px] text-slate-300 md:grid-cols-2">
                <div className="rounded-lg border border-slate-800 bg-[#040914] p-3">
                  <div className="font-semibold text-cyan-200">Cα RMSD (Å)</div>
                  <p className="mt-1 leading-relaxed text-slate-300">
                    Root-mean-square deviation across mutually resolved Cα pairs after single
                    optimal Kabsch superposition (precision: 4 decimal places). Lower indicates closer
                    backbone geometry; excluded from Pareto optimization objectives.
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-[#040914] p-3">
                  <div className="font-semibold text-cyan-200">Fixed-Alignment TM-like Score</div>
                  <p className="mt-1 leading-relaxed text-slate-300">
                    Computes the Zhang–Skolnick formula over fixed global sequence alignment pairs
                    normalized by target chain length (4 decimals). It is NOT iterative structural
                    TM-align, so generic TM-align literature cutoffs should not be treated as
                    biological thresholds.
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-[#040914] p-3">
                  <div className="font-semibold text-teal-200">Mean pLDDT [0–100]</div>
                  <p className="mt-1 leading-relaxed text-slate-300">
                    Average per-residue ESMFold prediction confidence (1 decimal). It is a
                    computational neural confidence score—not an experimental crystallographic
                    B-factor.
                  </p>
                </div>
                <div className="rounded-lg border border-slate-800 bg-[#040914] p-3">
                  <div className="font-semibold text-teal-200">
                    Target &amp; Candidate Alignment Coverage (%)
                  </div>
                  <p className="mt-1 leading-relaxed text-slate-300">
                    Aligned valid Cα pairs divided by target chain length and candidate sequence
                    length respectively. Note: Pareto ranking Profile B/C eligibility separately
                    enforces coverage and cryptographic provenance checks.
                  </p>
                </div>
              </div>
              <div className="flex items-start gap-2 border-t border-slate-800 pt-2.5 text-[11px] text-slate-300">
                <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" aria-hidden="true" />
                <span>
                  <strong className="text-white">Global Scientific Disclaimer:</strong> All displayed
                  metrics compare predicted 3D coordinates against the supplied target coordinates.
                  They are computational indicators, not experimental proof of folding, binding, or
                  activity.
                </span>
              </div>
            </div>
          </div>
        )}
      </div>
    </section>
  );
};

export default StructuralEvaluationCard;
