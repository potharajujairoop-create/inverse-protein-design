import React, { useState, useEffect } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';
import {
  Compass,
  Play,
  Loader2,
  AlertCircle,
  AlertTriangle,
  RefreshCw,
  ChevronDown,
  ChevronRight,
  ShieldAlert,
  Info,
} from 'lucide-react';
import {
  GenerationStructuralEvaluationResponse,
  CandidateStructuralEvaluationItem,
  ColabPredictionStatusResponse,
} from '@/types/api';
import {
  evaluateGenerationStructure,
  getColabPredictionStatus,
  getGenerationStructuralEvaluation,
} from '@/services/apiServices';

interface StructuralEvaluationCardProps {
  generationId: string;
  candidatesCount: number;
  onEvaluationComplete?: (result: GenerationStructuralEvaluationResponse) => void;
}

export const StructuralEvaluationCard: React.FC<StructuralEvaluationCardProps> = ({
  generationId,
  candidatesCount,
  onEvaluationComplete,
}) => {
  const queryClient = useQueryClient();
  const [evaluationResult, setEvaluationResult] = useState<GenerationStructuralEvaluationResponse | null>(null);
  const [filterStatus, setFilterStatus] = useState<'all' | 'evaluated' | 'skipped' | 'not_evaluated' | 'failed'>('all');
  const [expandedCandidateId, setExpandedCandidateId] = useState<string | null>(null);

  // Reset local mutation state when generationId changes to avoid cross-generation data leakage
  useEffect(() => {
    setEvaluationResult(null);
    setExpandedCandidateId(null);
  }, [generationId]);

  // 1a. Persisted Structural Evaluation Query (Automatic Restoration)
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
    retry: (failureCount, error: any) => {
      if (error?.response?.status === 404) return false;
      return failureCount < 2;
    },
  });

  // Effective evaluation result (mutation result takes precedence over queried data)
  const effectiveEvaluationResult = evaluationResult ?? persistedEvaluation ?? null;

  // Propagate restored results to parent / leaderboard if previously evaluated
  useEffect(() => {
    if (persistedEvaluation && persistedEvaluation.status !== 'not_evaluated' && !evaluationResult) {
      onEvaluationComplete?.(persistedEvaluation);
    }
  }, [persistedEvaluation, evaluationResult, onEvaluationComplete]);

  // 1b. Prediction Readiness Query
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

  // 2. Synchronous Generation Structural Evaluation Mutation
  const evaluationMutation = useMutation<GenerationStructuralEvaluationResponse, Error>({
    mutationFn: async () => {
      if (!generationId || !generationId.trim()) {
        throw new Error('Generation ID is required.');
      }
      // allowMock is strictly false for scientific quarantine
      return await evaluateGenerationStructure(generationId.trim(), false);
    },
    onSuccess: (data) => {
      setEvaluationResult(data);
      onEvaluationComplete?.(data);
      // Synchronize TanStack cache for this generation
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

  // Readiness computation
  const structuresPredicted = predictionStatus?.structures_predicted ?? null;
  const isReadyToEvaluate =
    typeof structuresPredicted === 'number' && Number.isFinite(structuresPredicted) && structuresPredicted > 0;

  const isEvaluating = evaluationMutation.isPending;

  // Has evaluated data to show
  const hasEvaluatedData =
    effectiveEvaluationResult && effectiveEvaluationResult.status !== 'not_evaluated';

  // Filter items for table display
  const items: CandidateStructuralEvaluationItem[] = effectiveEvaluationResult?.items ?? [];
  const notEvaluatedCount = effectiveEvaluationResult?.not_evaluated_candidates ?? (
    items.filter((item) => item.status === 'not_evaluated').length
  );
  const filteredItems = items.filter((item) => {
    if (filterStatus === 'all') return true;
    return item.status === filterStatus;
  });

  // Batch status helper
  const getBatchStatusBadgeVariant = (status: string) => {
    switch (status) {
      case 'completed':
        return 'default';
      case 'partially_completed':
        return 'outline';
      case 'failed':
        return 'destructive';
      case 'no_eligible_candidates':
      default:
        return 'secondary';
    }
  };

  return (
    <Card className="border-indigo-100 bg-white shadow-xs">
      <CardHeader className="pb-3 border-b border-slate-100">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-lg bg-blue-50 text-blue-700 border border-blue-100">
              <Compass className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <CardTitle className="text-base font-semibold text-slate-900">
                  3D Structural Evaluation & Rigid-Body Superposition
                </CardTitle>
                <Badge variant="outline" className="text-[10px] border-blue-200 text-blue-700 bg-blue-50/50">
                  Stage 05 – Step 4H-3B
                </Badge>
              </div>
              <CardDescription className="text-xs text-slate-500 mt-0.5">
                Executes optimal Kabsch C-alpha superposition and calculates rigid-body RMSD (Å) and fixed-alignment TM-score against native backbone.
              </CardDescription>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              onClick={handleExecuteEvaluation}
              disabled={!isReadyToEvaluate || isEvaluating || !generationId.trim()}
              className="gap-2 bg-blue-600 hover:bg-blue-700 text-white text-xs h-9 px-4 font-medium"
            >
              {isEvaluating ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Computing Superposition...
                </>
              ) : (
                <>
                  <Play className="h-3.5 w-3.5" />
                  {hasEvaluatedData ? 'Re-run Structural Evaluation' : 'Execute Structural Evaluation'}
                </>
              )}
            </Button>
          </div>
        </div>
      </CardHeader>

      <CardContent className="pt-4 space-y-4">
        {/* Section A: Prediction Readiness Bar */}
        <div className="p-3.5 rounded-lg border border-slate-200 bg-slate-50 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
          <div className="flex items-center gap-2">
            <span className="text-slate-500 font-medium">Prediction Status:</span>
            {predictionStatus ? (
              <Badge
                variant={
                  predictionStatus.status === 'fully_imported'
                    ? 'default'
                    : predictionStatus.status === 'partially_imported'
                    ? 'outline'
                    : 'secondary'
                }
                className="capitalize text-[11px]"
              >
                {predictionStatus.status.replace('_', ' ')}
              </Badge>
            ) : (
              <span className="text-slate-400">Loading...</span>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-4 text-slate-600">
            <div>
              Total Candidates:{' '}
              <strong className="font-mono text-slate-800">
                {predictionStatus?.total_candidates ?? candidatesCount}
              </strong>
            </div>
            <div>
              Imported Structures:{' '}
              <strong className="font-mono text-emerald-700">
                {predictionStatus?.structures_predicted !== undefined ? predictionStatus.structures_predicted : '—'}
              </strong>
            </div>
            <div>
              Failed Structures:{' '}
              <strong className={`font-mono ${predictionStatus && predictionStatus.structures_failed > 0 ? 'text-rose-700' : 'text-slate-600'}`}>
                {predictionStatus?.structures_failed !== undefined ? predictionStatus.structures_failed : '—'}
              </strong>
            </div>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => refetchStatus()}
              disabled={isFetchingStatus || !generationId.trim()}
              className="h-7 px-2 text-slate-600 hover:text-slate-900 gap-1 text-[11px]"
            >
              <RefreshCw className={`h-3 w-3 ${isFetchingStatus ? 'animate-spin' : ''}`} />
              Refresh
            </Button>
          </div>
        </div>

        {/* Readiness Warning / Guidance */}
        {!isReadyToEvaluate && !statusError && (
          <Alert variant="warning">
            <AlertTriangle className="h-4 w-4" />
            <AlertTitle>ESMFold Structures Required for Evaluation</AlertTitle>
            <AlertDescription className="text-xs mt-1 leading-relaxed">
              No imported 3D structures are currently available for this generation job.
              Please export candidate sequences, execute remote folding in Google Colab, and import your results ZIP package
              in <strong>Step 4H-2B</strong> above before running structural evaluation.
            </AlertDescription>
          </Alert>
        )}

        {/* Status Retrieval Error */}
        {statusError && (
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertTitle>Prediction Status Retrieval Error</AlertTitle>
            <AlertDescription className="text-xs mt-1">
              Could not retrieve structure prediction readiness: {statusError.message}
            </AlertDescription>
          </Alert>
        )}

        {/* Evaluation Mutation Error */}
        {evaluationMutation.isError && (
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertTitle>Structural Evaluation Computation Failed</AlertTitle>
            <AlertDescription className="text-xs mt-1">
              {evaluationMutation.error.message || 'An error occurred during coordinate alignment and superposition.'}
            </AlertDescription>
          </Alert>
        )}

        {/* Persisted Evaluation Retrieval Loading */}
        {isLoadingEvaluation && !effectiveEvaluationResult && (
          <div className="flex items-center gap-2 p-3 text-xs text-slate-500 bg-slate-50 border border-slate-200 rounded-lg">
            <Loader2 className="h-4 w-4 animate-spin text-blue-600 shrink-0" />
            <span>Checking for persisted structural evaluation records...</span>
          </div>
        )}

        {/* Persisted Evaluation Query Error */}
        {evaluationQueryError && (
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertTitle>Structural Evaluation Retrieval Error</AlertTitle>
            <AlertDescription className="text-xs mt-1">
              {evaluationQueryError.message || 'Could not load existing structural evaluations.'}
            </AlertDescription>
          </Alert>
        )}

        {/* Section B: Batch Evaluation Summary */}
        {effectiveEvaluationResult && (
          <div className="space-y-4">
            {/* Metadata Overview Banner */}
            <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-7 gap-3 p-3 rounded-lg bg-slate-50 border border-slate-200 text-xs">
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Batch Status</span>
                <Badge
                  variant={getBatchStatusBadgeVariant(effectiveEvaluationResult.status)}
                  className="capitalize text-[10px] mt-0.5"
                >
                  {effectiveEvaluationResult.status.replace('_', ' ')}
                </Badge>
              </div>
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Target Backbone</span>
                <span className="font-mono font-medium text-slate-800 block mt-0.5" title={effectiveEvaluationResult.target_structure_id}>
                  {effectiveEvaluationResult.target_structure_id} (Chain {effectiveEvaluationResult.selected_chain})
                </span>
              </div>
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Total Candidates</span>
                <span className="font-mono font-medium text-slate-800 block mt-0.5">
                  {effectiveEvaluationResult.total_candidates}
                </span>
              </div>
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Evaluated</span>
                <span className="font-mono font-semibold text-emerald-700 block mt-0.5">
                  {effectiveEvaluationResult.evaluated_candidates}
                </span>
              </div>
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Skipped</span>
                <span className="font-mono text-slate-600 block mt-0.5">
                  {effectiveEvaluationResult.skipped_candidates}
                </span>
              </div>
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Not Evaluated</span>
                <span className="font-mono text-slate-600 block mt-0.5">
                  {effectiveEvaluationResult.not_evaluated_candidates ?? notEvaluatedCount}
                </span>
              </div>
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Failed</span>
                <span className={`font-mono font-semibold block mt-0.5 ${effectiveEvaluationResult.failed_candidates > 0 ? 'text-rose-700' : 'text-slate-600'}`}>
                  {effectiveEvaluationResult.failed_candidates}
                </span>
              </div>
            </div>

            {/* Empty State / Not Evaluated */}
            {effectiveEvaluationResult.status === 'not_evaluated' && (
              <Alert variant="info" className="border-indigo-100 bg-indigo-50/40 text-indigo-900">
                <Info className="h-4 w-4 text-indigo-600" />
                <AlertTitle>No Previous Structural Evaluation Found</AlertTitle>
                <AlertDescription className="text-xs mt-1 leading-relaxed">
                  No 3D structural evaluations have been performed yet for generation{' '}
                  <code className="font-mono font-semibold">{generationId}</code>.
                  {isReadyToEvaluate
                    ? " Imported 3D structures are ready. Click 'Execute Structural Evaluation' above to compute Kabsch rigid superposition against the target backbone."
                    : " Please import predicted structures from Google Colab in Step 4H-2B to enable structural evaluation."}
                </AlertDescription>
              </Alert>
            )}

            {/* Empty State / No Eligible Candidates */}
            {effectiveEvaluationResult.status === 'no_eligible_candidates' && (
              <Alert variant="warning">
                <AlertTriangle className="h-4 w-4" />
                <AlertTitle>No Eligible Candidate Structures</AlertTitle>
                <AlertDescription className="text-xs mt-1">
                  None of the candidates in this generation possess an imported 3D structure eligible for superposition.
                  Please complete the Step 4H-2B Colab import workflow.
                </AlertDescription>
              </Alert>
            )}

            {/* Section C: Candidate Evaluation Table */}
            {effectiveEvaluationResult.status !== 'not_evaluated' && (
              <div className="border border-slate-200 rounded-lg overflow-hidden">
                {/* Filter Tabs */}
                <div className="flex flex-wrap border-b border-slate-200 bg-slate-50/70 p-1 gap-1">
                  <button
                    type="button"
                    onClick={() => setFilterStatus('all')}
                    className={`py-1.5 px-3 text-xs font-semibold rounded transition-colors ${
                      filterStatus === 'all'
                        ? 'bg-white text-blue-700 shadow-xs border border-slate-200'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    All Items ({items.length})
                  </button>
                  <button
                    type="button"
                    onClick={() => setFilterStatus('evaluated')}
                    className={`py-1.5 px-3 text-xs font-semibold rounded transition-colors ${
                      filterStatus === 'evaluated'
                        ? 'bg-white text-emerald-700 shadow-xs border border-slate-200'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    Evaluated ({effectiveEvaluationResult.evaluated_candidates})
                  </button>
                  {effectiveEvaluationResult.skipped_candidates > 0 && (
                    <button
                      type="button"
                      onClick={() => setFilterStatus('skipped')}
                      className={`py-1.5 px-3 text-xs font-semibold rounded transition-colors ${
                        filterStatus === 'skipped'
                          ? 'bg-white text-slate-700 shadow-xs border border-slate-200'
                          : 'text-slate-600 hover:text-slate-900'
                      }`}
                    >
                      Skipped ({effectiveEvaluationResult.skipped_candidates})
                    </button>
                  )}
                  {notEvaluatedCount > 0 && (
                    <button
                      type="button"
                      onClick={() => setFilterStatus('not_evaluated')}
                      className={`py-1.5 px-3 text-xs font-semibold rounded transition-colors ${
                        filterStatus === 'not_evaluated'
                          ? 'bg-white text-slate-700 shadow-xs border border-slate-200'
                          : 'text-slate-600 hover:text-slate-900'
                      }`}
                    >
                      Not Evaluated ({notEvaluatedCount})
                    </button>
                  )}
                  {effectiveEvaluationResult.failed_candidates > 0 && (
                    <button
                      type="button"
                      onClick={() => setFilterStatus('failed')}
                      className={`py-1.5 px-3 text-xs font-semibold rounded transition-colors ${
                        filterStatus === 'failed'
                          ? 'bg-white text-rose-700 shadow-xs border border-slate-200'
                          : 'text-slate-600 hover:text-slate-900'
                      }`}
                    >
                      Failed ({effectiveEvaluationResult.failed_candidates})
                    </button>
                  )}
                </div>

              {/* Table Body */}
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs border-collapse">
                  <thead>
                    <tr className="bg-slate-50/90 text-slate-500 border-b border-slate-200 text-[11px] uppercase tracking-wider font-semibold">
                      <th className="py-2.5 px-3 w-8"></th>
                      <th className="py-2.5 px-3">Candidate</th>
                      <th className="py-2.5 px-3">Status</th>
                      <th className="py-2.5 px-3 text-right">C-alpha RMSD (Å)</th>
                      <th className="py-2.5 px-3 text-right">Fixed TM-Score</th>
                      <th className="py-2.5 px-3 text-right">Alignment Length</th>
                      <th
                        className="py-2.5 px-3 text-right"
                        title="Target-Normalized Sequence Identity: Identical aligned residue pairs / total target sequence length"
                      >
                        Target-Normalized Seq Identity
                      </th>
                      <th className="py-2.5 px-3 text-right">Mean pLDDT</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {filteredItems.length === 0 ? (
                      <tr>
                        <td colSpan={8} className="py-6 text-center text-xs text-slate-400">
                          No candidates match the selected filter.
                        </td>
                      </tr>
                    ) : (
                      filteredItems.map((item) => {
                        const isExpanded = expandedCandidateId === item.candidate_id;
                        return (
                          <React.Fragment key={item.candidate_id}>
                            <tr
                              className={`hover:bg-slate-50/60 cursor-pointer transition-colors ${
                                isExpanded ? 'bg-blue-50/20' : ''
                              }`}
                              onClick={() => toggleExpandCandidate(item.candidate_id)}
                              tabIndex={0}
                              role="button"
                              aria-expanded={isExpanded}
                              onKeyDown={(e) => {
                                if (e.key === 'Enter' || e.key === ' ') {
                                  e.preventDefault();
                                  toggleExpandCandidate(item.candidate_id);
                                }
                              }}
                            >
                              <td className="py-2.5 px-3 text-slate-400">
                                {isExpanded ? (
                                  <ChevronDown className="h-3.5 w-3.5 text-slate-600" />
                                ) : (
                                  <ChevronRight className="h-3.5 w-3.5" />
                                )}
                              </td>
                              <td className="py-2.5 px-3 font-mono font-medium text-slate-900">
                                {item.candidate_id}
                              </td>
                              <td className="py-2.5 px-3">
                                <Badge
                                  variant={
                                    item.status === 'evaluated'
                                      ? 'default'
                                      : item.status === 'failed'
                                      ? 'destructive'
                                      : 'secondary'
                                  }
                                  className="text-[10px] capitalize"
                                >
                                  {item.status}
                                </Badge>
                              </td>
                              <td className="py-2.5 px-3 text-right font-mono text-slate-800">
                                {typeof item.aligned_rmsd === 'number' && Number.isFinite(item.aligned_rmsd)
                                  ? `${item.aligned_rmsd.toFixed(4)} Å`
                                  : '—'}
                              </td>
                              <td className="py-2.5 px-3 text-right font-mono text-slate-800">
                                {typeof item.tm_score === 'number' && Number.isFinite(item.tm_score)
                                  ? item.tm_score.toFixed(4)
                                  : '—'}
                              </td>
                              <td className="py-2.5 px-3 text-right font-mono text-slate-800">
                                {typeof item.alignment_length === 'number' && Number.isFinite(item.alignment_length)
                                  ? `${item.alignment_length} AA`
                                  : '—'}
                              </td>
                              <td
                                className="py-2.5 px-3 text-right font-mono text-slate-800"
                                title="Target-Normalized Sequence Identity: Identical aligned residue pairs / total target sequence length"
                              >
                                {typeof item.sequence_identity === 'number' && Number.isFinite(item.sequence_identity)
                                  ? `${(item.sequence_identity * 100).toFixed(2)}%`
                                  : '—'}
                              </td>
                              <td className="py-2.5 px-3 text-right font-mono text-slate-800">
                                {typeof item.mean_plddt === 'number' && Number.isFinite(item.mean_plddt)
                                  ? `${item.mean_plddt.toFixed(1)} / 100`
                                  : '—'}
                              </td>
                            </tr>

                            {/* Section D: Expandable Detail Row */}
                            {isExpanded && (
                              <tr className="bg-slate-50/50">
                                <td colSpan={8} className="p-3 border-t border-slate-100">
                                  <div className="space-y-2 text-[11px] text-slate-600 max-w-4xl">
                                    <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                                      {item.target_chain_id && (
                                        <div>
                                          <span className="text-slate-400 block">Target Chain:</span>
                                          <span className="font-mono text-slate-800">{item.target_chain_id}</span>
                                        </div>
                                      )}
                                      {item.candidate_chain_id && (
                                        <div>
                                          <span className="text-slate-400 block">Candidate Chain:</span>
                                          <span className="font-mono text-slate-800">{item.candidate_chain_id}</span>
                                        </div>
                                      )}
                                      {item.d0_angstrom !== null && typeof item.d0_angstrom === 'number' && (
                                        <div>
                                          <span className="text-slate-400 block">Scaling Factor (d0):</span>
                                          <span className="font-mono text-slate-800">{item.d0_angstrom.toFixed(3)} Å</span>
                                        </div>
                                      )}
                                      {item.tm_score_type && (
                                        <div>
                                          <span className="text-slate-400 block">Score Type:</span>
                                          <span className="font-mono text-slate-800">{item.tm_score_type}</span>
                                        </div>
                                      )}
                                      {item.prediction_id && (
                                        <div className="min-w-0">
                                          <span className="text-slate-400 block truncate" title="Structure Prediction ID">Structure Prediction ID:</span>
                                          <span
                                            className="font-mono text-slate-800 truncate block cursor-pointer hover:text-indigo-600 transition-colors"
                                            title={`${item.prediction_id} (click to copy)`}
                                            onClick={(e) => {
                                              e.stopPropagation();
                                              navigator.clipboard.writeText(item.prediction_id!);
                                            }}
                                          >
                                            {item.prediction_id}
                                          </span>
                                        </div>
                                      )}
                                      {item.evaluation_id && (
                                        <div className="min-w-0">
                                          <span className="text-slate-400 block truncate" title="Evaluation Record ID">Evaluation Record ID:</span>
                                          <span
                                            className="font-mono text-slate-800 truncate block cursor-pointer hover:text-indigo-600 transition-colors"
                                            title={`${item.evaluation_id} (click to copy)`}
                                            onClick={(e) => {
                                              e.stopPropagation();
                                              navigator.clipboard.writeText(item.evaluation_id!);
                                            }}
                                          >
                                            {item.evaluation_id}
                                          </span>
                                        </div>
                                      )}
                                      {typeof item.target_coordinate_coverage === 'number' && (
                                        <div>
                                          <span className="text-slate-400 block" title="Target chain resolved C-alpha atoms divided by target chain sequence length">
                                            Target Cα Availability:
                                          </span>
                                          <span className="font-mono text-slate-800">{(item.target_coordinate_coverage * 100).toFixed(1)}%</span>
                                        </div>
                                      )}
                                      {typeof item.candidate_coordinate_coverage === 'number' && (
                                        <div>
                                          <span className="text-slate-400 block" title="Candidate resolved C-alpha atoms divided by candidate sequence length">
                                            Candidate Cα Availability:
                                          </span>
                                          <span className="font-mono text-slate-800">{(item.candidate_coordinate_coverage * 100).toFixed(1)}%</span>
                                        </div>
                                      )}
                                      {typeof item.target_alignment_coverage === 'number' && (
                                        <div>
                                          <span className="text-slate-400 block" title="Mutually aligned C-alpha residue pairs divided by target sequence length">
                                            Target Alignment Coverage:
                                          </span>
                                          <span className="font-mono text-slate-800">{(item.target_alignment_coverage * 100).toFixed(1)}%</span>
                                        </div>
                                      )}
                                      {typeof item.candidate_alignment_coverage === 'number' && (
                                        <div>
                                          <span className="text-slate-400 block" title="Mutually aligned C-alpha residue pairs divided by candidate sequence length">
                                            Candidate Alignment Coverage:
                                          </span>
                                          <span className="font-mono text-slate-800">{(item.candidate_alignment_coverage * 100).toFixed(1)}%</span>
                                        </div>
                                      )}
                                      {typeof item.sequence_identity === 'number' && (
                                        <div>
                                          <span
                                            className="text-slate-400 block"
                                            title="Identical aligned residue pairs divided by total target sequence length"
                                          >
                                            Target-Normalized Seq Identity:
                                          </span>
                                          <span className="font-mono text-slate-800">
                                            {(item.sequence_identity * 100).toFixed(1)}%
                                          </span>
                                        </div>
                                      )}
                                      {typeof (item.aligned_pair_identity ?? (
                                        (typeof item.sequence_identity === 'number' && typeof item.target_alignment_coverage === 'number' && item.target_alignment_coverage > 0)
                                          ? Math.round((item.sequence_identity / item.target_alignment_coverage) * 10000) / 10000
                                          : null
                                      )) === 'number' && (
                                        <div>
                                          <span
                                            className="text-slate-400 block"
                                            title="Identical aligned residue pairs divided by valid alignment length"
                                          >
                                            Aligned-Pair Identity:
                                          </span>
                                          <span className="font-mono text-slate-800">
                                            {(((item.aligned_pair_identity ?? (item.sequence_identity! / item.target_alignment_coverage!))) * 100).toFixed(1)}%
                                          </span>
                                        </div>
                                      )}
                                      {item.evaluated_at && (
                                        <div>
                                          <span className="text-slate-400 block">Evaluation Timestamp:</span>
                                          <span className="font-mono text-slate-800">{item.evaluated_at}</span>
                                        </div>
                                      )}
                                    </div>

                                    {/* Skip Reason */}
                                    {item.skip_reason && (
                                      <div className="p-2 rounded bg-amber-50/70 border border-amber-200 text-amber-900 mt-1">
                                        <strong>Skip Justification:</strong> {item.skip_reason}
                                      </div>
                                    )}

                                    {/* Error Message */}
                                    {item.error_message && (
                                      <div className="p-2 rounded bg-rose-50 border border-rose-200 text-rose-900 mt-1">
                                        <strong>Alignment / Superposition Error:</strong> {item.error_message}
                                      </div>
                                    )}

                                    {/* Comparison Warnings */}
                                    {item.comparison_warnings && item.comparison_warnings.length > 0 && (
                                      <div className="p-2 rounded bg-slate-100 border border-slate-200 text-slate-700 mt-1 space-y-1">
                                        <div className="font-semibold text-slate-800 flex items-center gap-1">
                                          <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                                          Methodological Warnings:
                                        </div>
                                        <ul className="list-disc list-inside space-y-0.5 text-slate-600">
                                          {item.comparison_warnings.map((warn, wIdx) => (
                                            <li key={wIdx} className="leading-relaxed">
                                              {warn}
                                            </li>
                                          ))}
                                        </ul>
                                      </div>
                                    )}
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
            </div>
            )}

            {/* Section E: Metric Explanations & Global Scientific Safeguard */}
            <div className="p-3.5 rounded-lg border border-slate-200 bg-slate-50/70 space-y-3 text-xs">
              <div className="font-semibold text-slate-800 flex items-center gap-1.5">
                <Info className="h-4 w-4 text-blue-600" />
                <span>Metric Definitions & Scientific Interpretation</span>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-[11px] text-slate-600">
                <div className="p-2 rounded bg-white border border-slate-200">
                  <div className="font-semibold text-slate-800">C-alpha RMSD (Å)</div>
                  <p className="mt-0.5 text-slate-500 leading-relaxed">
                    Measures the average geometric deviation between corresponding C-alpha atoms after optimal Kabsch rigid-body superposition. Lower values indicate closer coordinate agreement.
                  </p>
                </div>

                <div className="p-2 rounded bg-white border border-slate-200">
                  <div className="font-semibold text-slate-800">Fixed-Alignment TM-like Score</div>
                  <p className="mt-0.5 text-slate-500 leading-relaxed">
                    Calculates a TM-like score across fixed sequence-aligned residue pairs after Kabsch superposition, normalized by target sequence length (L_target). It is NOT standard TM-align (Zhang &amp; Skolnick 2005).
                  </p>
                </div>

                <div className="p-2 rounded bg-white border border-slate-200">
                  <div className="font-semibold text-slate-800">Alignment Length &amp; Sequence Identity</div>
                  <p className="mt-0.5 text-slate-500 leading-relaxed">
                    <strong>Alignment Length:</strong> Mutually resolved C-alpha residue pairs evaluated.
                    <br />
                    <strong>Target-Normalized Seq Identity:</strong> Identical aligned residue pairs divided by total target sequence length (identity_count / L_target).
                    <br />
                    <strong>Aligned-Pair Identity:</strong> Identical aligned residue pairs divided by alignment length (identity_count / alignment_length).
                  </p>
                </div>

                <div className="p-2 rounded bg-white border border-slate-200">
                  <div className="font-semibold text-slate-800">Mean pLDDT (0–100)</div>
                  <p className="mt-0.5 text-slate-500 leading-relaxed">
                    Average predicted Local Distance Difference Test confidence extracted from ESMFold structure output. It is a computational confidence estimate, not experimental validation.
                  </p>
                </div>

                <div className="p-2 rounded bg-white border border-slate-200 md:col-span-2">
                  <div className="font-semibold text-slate-800">Cα Coordinate Availability vs Alignment Coverage</div>
                  <p className="mt-0.5 text-slate-500 leading-relaxed">
                    <strong>Cα Availability:</strong> Proportion of residues in each sequence possessing valid C-alpha 3D coordinates.
                    <span className="mx-1.5 text-slate-300">|</span>
                    <strong>Alignment Coverage:</strong> Mutually aligned coordinate pairs divided by the respective sequence length (aligned pairs / sequence length).
                  </p>
                </div>
              </div>

              <div className="flex items-start gap-2 pt-2 border-t border-slate-200/80 text-[11px] text-slate-700">
                <ShieldAlert className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
                <p className="leading-relaxed">
                  <strong>Global Scientific Disclaimer:</strong> All structural evaluation metrics are computational comparisons between an ESMFold-predicted candidate structure and the supplied target structure. They do not establish experimental structural validity, biological activity, or experimental stability.
                </p>
              </div>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
};

export default StructuralEvaluationCard;
