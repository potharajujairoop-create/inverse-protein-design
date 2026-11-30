import React, { useState, useEffect, useMemo } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery } from '@tanstack/react-query';
import PageContainer from '@/components/layout/PageContainer';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';
import {
  CandidateRecord,
  SequenceEvaluationBatchResult,
  CandidateSequenceEvaluation,
  BatchEvaluationRequest,
  BatchPropertyPredictionResponse,
  BaselineGenerationResponse,
} from '@/types/api';
import { evaluateBatch, getPropertyPredictionStatus, getGeneration } from '@/services/apiServices';
import {
  EvaluationOverviewCard,
  CandidateEvaluationTable,
  CandidateSequenceDetailCard,
} from '@/features/evaluation';
import {
  SolubilityPredictionCard,
  ThermostabilityColabCard,
  PropertyComparisonTable,
} from '@/features/properties';
import {
  Dna,
  CheckCircle2,
  AlertCircle,
  AlertTriangle,
  RotateCcw,
  Sparkles,
  ArrowRight,
  ArrowLeft,
  Sliders,
  CheckSquare,
  Square,
  Activity,
  FlaskConical,
  ShieldAlert,
  Loader2,
  Info,
  RefreshCw,
  TrendingUp,
  Boxes,
  Database,
} from 'lucide-react';

interface CandidatesNavigationState {
  candidates: CandidateRecord[];
  structureId?: string;
  targetSequence?: string;
  generationId?: string;
}

/**
 * Validates an individual candidate record against fields required by ProteoNova workflow.
 */
function isValidCandidateRecord(item: unknown): item is CandidateRecord {
  if (!item || typeof item !== 'object') {
    return false;
  }
  const c = item as Record<string, unknown>;

  if (typeof c.candidate_id !== 'string' || c.candidate_id.trim() === '') {
    return false;
  }
  if (typeof c.sequence !== 'string') {
    return false;
  }
  if (
    typeof c.sequence_length !== 'number' ||
    !Number.isInteger(c.sequence_length) ||
    c.sequence_length < 0
  ) {
    return false;
  }
  if (
    !Array.isArray(c.source_models) ||
    !c.source_models.every((m) => typeof m === 'string')
  ) {
    return false;
  }
  if (typeof c.duplicate_status !== 'boolean') {
    return false;
  }
  if (
    typeof c.occurrence_count !== 'number' ||
    !Number.isInteger(c.occurrence_count) ||
    c.occurrence_count < 0
  ) {
    return false;
  }
  if (typeof c.identical_to_target !== 'boolean') {
    return false;
  }
  if (
    !c.model_scores ||
    typeof c.model_scores !== 'object' ||
    Array.isArray(c.model_scores)
  ) {
    return false;
  }
  const scoreValues = Object.values(c.model_scores as Record<string, unknown>);
  for (const v of scoreValues) {
    if (v !== null && (typeof v !== 'number' || !Number.isFinite(v))) {
      return false;
    }
  }
  if (!Array.isArray(c.generation_provenance)) {
    return false;
  }
  for (const prov of c.generation_provenance) {
    if (!prov || typeof prov !== 'object') {
      return false;
    }
    const p = prov as Record<string, unknown>;
    if (typeof p.model_name !== 'string' || typeof p.generation_type !== 'string') {
      return false;
    }
    if (p.raw_score !== null && (typeof p.raw_score !== 'number' || !Number.isFinite(p.raw_score))) {
      return false;
    }
  }

  return true;
}

/**
 * Defensive runtime validation of location.state passed from /candidates or /generation.
 */
function parseNavigationState(state: unknown): {
  status: 'valid' | 'zero_candidates' | 'missing_state' | 'malformed_array' | 'malformed_candidates';
  data?: CandidatesNavigationState;
  errorMessage?: string;
} {
  if (!state || typeof state !== 'object') {
    return { status: 'missing_state', errorMessage: 'No navigation state received from previous workflow stage.' };
  }

  const s = state as Record<string, unknown>;

  if (!Array.isArray(s.candidates)) {
    return { status: 'malformed_array', errorMessage: 'Navigation state does not contain a valid candidates array.' };
  }

  const generationId =
    typeof s.generationId === 'string' && s.generationId.trim() !== ''
      ? s.generationId.trim()
      : undefined;

  if (s.candidates.length === 0) {
    return {
      status: 'zero_candidates',
      data: {
        candidates: [],
        structureId: typeof s.structureId === 'string' ? s.structureId : undefined,
        targetSequence: typeof s.targetSequence === 'string' ? s.targetSequence : undefined,
        generationId,
      },
    };
  }

  for (let i = 0; i < s.candidates.length; i++) {
    if (!isValidCandidateRecord(s.candidates[i])) {
      return {
        status: 'malformed_candidates',
        errorMessage: `Candidate at index ${i} is missing required fields or has invalid types.`,
      };
    }
  }

  return {
    status: 'valid',
    data: {
      candidates: s.candidates as CandidateRecord[],
      structureId: typeof s.structureId === 'string' ? s.structureId : undefined,
      targetSequence: typeof s.targetSequence === 'string' ? s.targetSequence : undefined,
      generationId,
    },
  };
}

export const PropertiesPage: React.FC = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const genIdParam = searchParams.get('generation_id')?.trim();

  // Validate navigation state
  const parsed = useMemo(() => parseNavigationState(location.state), [location.state]);

  // Synchronize URL search params if generationId arrives via navigation state
  useEffect(() => {
    if (parsed.status === 'valid' && parsed.data?.generationId) {
      if (searchParams.get('generation_id') !== parsed.data.generationId) {
        setSearchParams({ generation_id: parsed.data.generationId }, { replace: true });
      }
    }
  }, [parsed, searchParams, setSearchParams]);

  // TanStack Query to restore generation context from URL param if navigation state is missing
  const {
    data: restoredGen,
    isLoading: isRestoring,
    isError: isRestoreError,
    error: restoreError,
  } = useQuery<BaselineGenerationResponse>({
    queryKey: ['generation', genIdParam],
    queryFn: () => getGeneration(genIdParam!),
    enabled: parsed.status !== 'valid' && Boolean(genIdParam),
    staleTime: 5 * 60 * 1000,
    retry: 1,
  });

  // Unified candidates and generation metadata
  const activeData = useMemo(() => {
    if (parsed.status === 'valid' && parsed.data) {
      return {
        candidates: parsed.data.candidates,
        structureId: parsed.data.structureId,
        targetSequence: parsed.data.targetSequence,
        generationId: parsed.data.generationId,
      };
    }
    if (restoredGen && Array.isArray(restoredGen.candidates) && restoredGen.candidates.length > 0) {
      return {
        candidates: restoredGen.candidates,
        structureId: restoredGen.structure_id,
        targetSequence: restoredGen.target_sequence,
        generationId: restoredGen.generation_id,
      };
    }
    return null;
  }, [parsed, restoredGen]);

  const isZeroCandidates = useMemo(() => {
    if (parsed.status === 'zero_candidates') return true;
    if (restoredGen && Array.isArray(restoredGen.candidates) && restoredGen.candidates.length === 0) return true;
    return false;
  }, [parsed, restoredGen]);

  const [manualIdInput, setManualIdInput] = useState('');

  const handleManualRestoreSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const clean = manualIdInput.trim();
    if (clean) {
      setSearchParams({ generation_id: clean });
    }
  };

  // Tab state: 'evaluation' (Step 4F) or 'properties' (Step 4G)
  const [activeTab, setActiveTab] = useState<'evaluation' | 'properties'>('evaluation');

  // ==========================================================================
  // Section A: Sequence Evaluation & S4PRED State
  // ==========================================================================
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [predictSecondaryStructure, setPredictSecondaryStructure] = useState<boolean>(true);
  const [batchResult, setBatchResult] = useState<SequenceEvaluationBatchResult | null>(null);
  const [selectedCandidate, setSelectedCandidate] = useState<CandidateSequenceEvaluation | null>(null);

  // Initialize selected IDs when candidates arrive
  useEffect(() => {
    if (activeData?.candidates) {
      setSelectedIds(new Set(activeData.candidates.map((c) => c.candidate_id)));
    }
  }, [activeData]);

  const handleToggleCandidate = (id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) {
        next.delete(id);
      } else {
        next.add(id);
      }
      return next;
    });
  };

  const handleSelectAll = () => {
    if (activeData?.candidates) {
      setSelectedIds(new Set(activeData.candidates.map((c) => c.candidate_id)));
    }
  };

  const handleClearSelection = () => {
    setSelectedIds(new Set());
  };

  // TanStack Query mutation for batch evaluation
  const evaluateMutation = useMutation<
    SequenceEvaluationBatchResult,
    Error,
    { candidatesToEvaluate: CandidateRecord[]; predictSS: boolean }
  >({
    mutationFn: async ({ candidatesToEvaluate, predictSS }) => {
      const payload: BatchEvaluationRequest = {
        candidates: candidatesToEvaluate as unknown as Array<string | Record<string, unknown>>,
        reference_sequence: activeData?.targetSequence || null,
        structure_id: activeData?.structureId || null,
        predict_secondary_structure: predictSS,
      };
      return await evaluateBatch(payload);
    },
    onSuccess: (data) => {
      setBatchResult(data);
      if (data.evaluations.length > 0) {
        setSelectedCandidate(data.evaluations[0]);
      }
    },
  });

  const handleRunEvaluation = () => {
    if (!activeData?.candidates) return;
    const candidatesToEvaluate = activeData.candidates.filter((c) => selectedIds.has(c.candidate_id));
    if (candidatesToEvaluate.length === 0) return;

    evaluateMutation.mutate({
      candidatesToEvaluate,
      predictSS: predictSecondaryStructure,
    });
  };

  const handleSelectTableCandidate = (c: CandidateSequenceEvaluation) => {
    setSelectedCandidate(c);
  };

  // ==========================================================================
  // Section B: Biophysical Property Prediction Query & Refresh
  // ==========================================================================
  const generationId = activeData?.generationId;

  const {
    data: propertyStatus,
    isLoading: isLoadingPropertyStatus,
    refetch: refetchPropertyStatus,
    isFetching: isFetchingPropertyStatus,
  } = useQuery({
    queryKey: ['propertyStatus', generationId],
    queryFn: () => getPropertyPredictionStatus(generationId!),
    enabled: !!generationId,
  });

  const [latestPropertyBatch, setLatestPropertyBatch] = useState<BatchPropertyPredictionResponse | null>(null);

  // Sync latestPropertyBatch when propertyStatus arrives
  useEffect(() => {
    if (propertyStatus) {
      setLatestPropertyBatch(propertyStatus);
    }
  }, [propertyStatus]);

  const handlePropertyBatchSuccess = (data: BatchPropertyPredictionResponse) => {
    setLatestPropertyBatch(data);
    refetchPropertyStatus();
  };

  return (
    <PageContainer
      title="Candidate Evaluation & Biophysical Property Prediction"
      description="Evaluate canonical sequence validity, theoretical ProtParam descriptors, S4PRED secondary structure, NetSolP solubility, and TmProt thermostability."
      badge={<Badge variant="outline">Stage 03 – Step 6 &amp; 7</Badge>}
    >
      {/* State: Restoring Generation via URL */}
      {isRestoring && (
        <Card className="border-blue-200 bg-blue-50/30 shadow-sm p-12 text-center">
          <div className="flex flex-col items-center justify-center space-y-3">
            <Loader2 className="h-8 w-8 text-blue-600 animate-spin" />
            <h3 className="text-sm font-semibold text-slate-800">
              Restoring Generation Run <code className="font-mono text-blue-700">{genIdParam}</code>...
            </h3>
            <p className="text-xs text-slate-500 max-w-sm">
              Retrieving candidate collection, target sequence, and structure metadata from the server.
            </p>
          </div>
        </Card>
      )}

      {/* State: Generation Restoration Error */}
      {isRestoreError && !activeData && (
        <div className="space-y-6">
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertTitle>Generation Retrieval Failed</AlertTitle>
            <AlertDescription className="text-xs mt-1 space-y-2">
              <p>
                Could not retrieve generation <code>{genIdParam}</code>: {restoreError?.message || 'Generation not found.'}
              </p>
              <p className="text-[11px] text-red-700">
                Please verify the Generation ID or configure a new baseline sequence generation run.
              </p>
            </AlertDescription>
          </Alert>

          <Card className="border-slate-200 shadow-sm p-8 text-center space-y-4">
            <div className="max-w-md mx-auto space-y-3">
              <h4 className="text-sm font-semibold text-slate-800">Try Another Generation ID</h4>
              <form onSubmit={handleManualRestoreSubmit} className="flex gap-2">
                <input
                  type="text"
                  value={manualIdInput}
                  onChange={(e) => setManualIdInput(e.target.value)}
                  placeholder="e.g. gen_ca128c69481c"
                  className="flex-1 rounded-md border border-slate-300 px-3 py-1.5 font-mono text-xs text-slate-900"
                />
                <Button type="submit" size="sm" className="bg-blue-600 hover:bg-blue-700 text-white text-xs">
                  <Database className="h-3.5 w-3.5 mr-1" />
                  Load
                </Button>
              </form>
              <Button
                variant="outline"
                onClick={() => navigate('/generation')}
                className="gap-2 text-xs h-9 px-4 mt-2"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Return to Sequence Generation
              </Button>
            </div>
          </Card>
        </div>
      )}

      {/* State 1: Missing or Malformed Navigation State without URL ID */}
      {!activeData && !isRestoring && !isRestoreError && !isZeroCandidates && (
        <div className="space-y-6">
          <Card className="border-amber-200 bg-amber-50/40 shadow-sm">
            <CardHeader className="pb-3">
              <div className="flex items-center gap-2 text-amber-800">
                <AlertTriangle className="h-5 w-5 text-amber-600" />
                <CardTitle className="text-base font-semibold">
                  Preprocessed Candidates Required
                </CardTitle>
              </div>
              <CardDescription className="text-xs text-amber-700 mt-1">
                {parsed.errorMessage || 'No candidate sequence collection was received in the navigation context.'}
              </CardDescription>
            </CardHeader>
            <CardContent className="space-y-4">
              <p className="text-xs text-slate-700 leading-relaxed">
                Candidate evaluation requires candidate variants generated through Stage 02 Sequence Generation
                or inspected in the Candidate Explorer. Please run baseline generation, select candidates, or restore an existing generation run.
              </p>
              <div className="flex flex-wrap items-center gap-3 pt-2">
                <Button
                  onClick={() => navigate('/generation')}
                  className="gap-2 bg-blue-600 hover:bg-blue-700 text-white text-xs h-9 px-4"
                >
                  <FlaskConical className="h-4 w-4" />
                  Go to Sequence Generation
                  <ArrowRight className="h-4 w-4" />
                </Button>
                <Button
                  variant="outline"
                  onClick={() => navigate('/candidates')}
                  className="text-xs h-9 px-4 text-slate-700"
                >
                  Go to Candidate Explorer
                </Button>
              </div>
            </CardContent>
          </Card>

          <Card className="border-slate-200 shadow-sm p-6 text-center">
            <div className="max-w-md mx-auto space-y-3">
              <h4 className="text-sm font-semibold text-slate-800 flex items-center justify-center gap-2">
                <Database className="h-4 w-4 text-blue-600" />
                Restore Existing Generation Run
              </h4>
              <p className="text-xs text-slate-500">
                Enter a known Generation ID to directly restore candidate sequences and biophysical evaluation status.
              </p>
              <form onSubmit={handleManualRestoreSubmit} className="flex gap-2">
                <input
                  type="text"
                  value={manualIdInput}
                  onChange={(e) => setManualIdInput(e.target.value)}
                  placeholder="e.g. gen_ca128c69481c"
                  className="flex-1 rounded-md border border-slate-300 px-3 py-1.5 font-mono text-xs text-slate-900"
                />
                <Button type="submit" size="sm" className="bg-blue-600 hover:bg-blue-700 text-white text-xs">
                  <Database className="h-3.5 w-3.5 mr-1" />
                  Load
                </Button>
              </form>
            </div>
          </Card>
        </div>
      )}

      {/* State 2: Zero Candidates */}
      {isZeroCandidates && !activeData && !isRestoring && (
        <Card className="border-slate-200 shadow-sm">
          <CardHeader className="pb-3">
            <div className="flex items-center gap-2 text-slate-800">
              <AlertCircle className="h-5 w-5 text-slate-400" />
              <CardTitle className="text-base font-semibold">
                Candidate Collection Is Empty
              </CardTitle>
            </div>
            <CardDescription className="text-xs text-slate-500 mt-1">
              The received generation context contains zero candidate sequences.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <p className="text-xs text-slate-600 leading-relaxed">
              No candidates are available for sequence evaluation. Please adjust sampling parameters in Sequence Generation.
            </p>
            <Button
              onClick={() => navigate('/generation')}
              className="gap-2 bg-blue-600 hover:bg-blue-700 text-white text-xs h-9 px-4"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Configure Sequence Generation
            </Button>
          </CardContent>
        </Card>
      )}

      {/* State 3: Valid Candidates Loaded */}
      {activeData && (
        <div className="space-y-6">
          {/* Workflow Header & Context Banner */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-4 rounded-lg border border-slate-200 bg-white shadow-xs">
            <div className="flex items-center gap-3">
              <div className="p-2 rounded-lg bg-blue-50 text-blue-700 border border-blue-100">
                <Dna className="h-5 w-5" />
              </div>
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  Candidate Collection Context
                </h3>
                <div className="flex flex-wrap items-center gap-3 text-xs text-slate-500 mt-0.5">
                  <span>
                    Total: <strong className="font-mono text-slate-800">{activeData.candidates.length}</strong> candidates
                  </span>
                  {activeData.generationId && (
                    <span>
                      Generation ID: <strong className="font-mono text-blue-700">{activeData.generationId}</strong>
                    </span>
                  )}
                  {activeData.structureId && (
                    <span>
                      Structure: <strong className="font-mono text-slate-800">{activeData.structureId}</strong>
                    </span>
                  )}
                  {activeData.targetSequence && (
                    <span>
                      Target Backbone: <strong className="font-mono text-slate-800">{activeData.targetSequence.length} AA</strong>
                    </span>
                  )}
                </div>
              </div>
            </div>

            <div className="flex items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                onClick={() =>
                  navigate(
                    activeData.generationId
                      ? `/candidates?generation_id=${encodeURIComponent(activeData.generationId)}`
                      : '/candidates',
                    { state: { ...activeData } }
                  )
                }
                className="gap-1.5 text-xs text-slate-700 border-slate-300 hover:bg-slate-100"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                Back to Explorer
              </Button>
              <Button
                size="sm"
                onClick={() => {
                  navigate(
                    activeData.generationId
                      ? `/structural?generation_id=${encodeURIComponent(activeData.generationId)}`
                      : '/structural',
                    {
                      state: {
                        candidates: activeData.candidates,
                        generationId: activeData.generationId,
                        structureId: activeData.structureId,
                        targetSequence: activeData.targetSequence,
                      },
                    }
                  );
                }}
                disabled={!activeData.generationId || activeData.candidates.length === 0}
                className="gap-1.5 text-xs bg-indigo-600 hover:bg-indigo-700 text-white"
              >
                <Boxes className="h-3.5 w-3.5" />
                Proceed to Structural Evaluation
                <ArrowRight className="h-3.5 w-3.5" />
              </Button>
            </div>
          </div>

          {/* Workflow Section Switcher Tabs */}
          <div className="flex border-b border-slate-200 bg-slate-50/50 rounded-t-lg p-1 gap-1">
            <button
              type="button"
              onClick={() => setActiveTab('evaluation')}
              className={`flex items-center gap-2 py-2 px-4 text-xs font-semibold rounded-md transition-colors ${
                activeTab === 'evaluation'
                  ? 'bg-white text-blue-700 shadow-xs border border-slate-200'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-white/60'
              }`}
            >
              <Dna className="h-4 w-4 text-blue-600" />
              Sequence Evaluation &amp; S4PRED
              {batchResult && (
                <Badge variant="outline" className="text-[10px] ml-1 text-emerald-700 border-emerald-300 bg-emerald-50">
                  Evaluated ({batchResult.evaluations.length})
                </Badge>
              )}
            </button>

            <button
              type="button"
              onClick={() => setActiveTab('properties')}
              className={`flex items-center gap-2 py-2 px-4 text-xs font-semibold rounded-md transition-colors ${
                activeTab === 'properties'
                  ? 'bg-white text-blue-700 shadow-xs border border-slate-200'
                  : 'text-slate-600 hover:text-slate-900 hover:bg-white/60'
              }`}
            >
              <Sparkles className="h-4 w-4 text-amber-500" />
              Biophysical Property Prediction (NetSolP &amp; TmProt)
              {propertyStatus && (
                <Badge variant="outline" className="text-[10px] ml-1 text-cyan-700 border-cyan-300 bg-cyan-50">
                  {propertyStatus.completed_candidates} / {propertyStatus.total_candidates} Complete
                </Badge>
              )}
            </button>
          </div>

          {/* ============================================================== */}
          {/* TAB 1: SEQUENCE EVALUATION & S4PRED (Step 4F)                  */}
          {/* ============================================================== */}
          {activeTab === 'evaluation' && (
            <div className="space-y-6">
              {/* Evaluation Controls & Candidate Selection Card */}
              <Card className="border border-slate-200 shadow-sm">
                <CardHeader className="pb-3 border-b border-slate-100 bg-slate-50/50">
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                    <div>
                      <CardTitle className="text-sm font-semibold text-slate-900 flex items-center gap-2">
                        <Sliders className="h-4 w-4 text-blue-600" />
                        Batch Evaluation Controls &amp; Candidate Selection
                      </CardTitle>
                      <CardDescription className="text-xs text-slate-500 mt-0.5">
                        Select candidate variants to evaluate and configure secondary-structure prediction options.
                      </CardDescription>
                    </div>

                    <div className="flex items-center gap-2">
                      <Badge variant="outline" className="text-xs font-mono">
                        {selectedIds.size} of {activeData.candidates.length} Candidates Selected
                      </Badge>
                    </div>
                  </div>
                </CardHeader>

                <CardContent className="p-4 space-y-4">
                  {/* Selection Actions Toolbar */}
                  <div className="flex flex-wrap items-center justify-between gap-2 pt-1 pb-2 border-b border-slate-100">
                    <div className="flex items-center gap-2">
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={handleSelectAll}
                        className="text-xs h-7 px-2.5 gap-1.5 text-slate-700"
                      >
                        <CheckSquare className="h-3.5 w-3.5" />
                        Select All
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={handleClearSelection}
                        className="text-xs h-7 px-2.5 gap-1.5 text-slate-700"
                      >
                        <Square className="h-3.5 w-3.5" />
                        Clear Selection
                      </Button>
                    </div>

                    {/* S4PRED Toggle */}
                    <label className="flex items-center gap-2 cursor-pointer select-none text-xs text-slate-800">
                      <input
                        type="checkbox"
                        checked={predictSecondaryStructure}
                        onChange={(e) => setPredictSecondaryStructure(e.target.checked)}
                        className="h-4 w-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                      />
                      <span className="font-semibold flex items-center gap-1 text-indigo-900">
                        <Sparkles className="h-3.5 w-3.5 text-indigo-600" />
                        Run S4PRED Secondary Structure Prediction
                      </span>
                    </label>
                  </div>

                  {/* S4PRED Explanation Note */}
                  {predictSecondaryStructure && (
                    <div className="p-3 rounded-lg border border-indigo-100 bg-indigo-50/50 text-[11px] text-indigo-900 leading-relaxed flex items-start gap-2">
                      <Info className="h-4 w-4 text-indigo-500 shrink-0 mt-0.5" />
                      <div>
                        <strong>S4PRED Neural Predictor Enabled:</strong> Evaluates single-sequence 3-state secondary structure
                        propensities (Helix, Strand, Coil) using the local 5-checkpoint AWD-GRU ensemble.
                        Computes per-residue confidence scores (0–9) and compares against native backbone coordinates (P-SEA) when available.
                      </div>
                    </div>
                  )}

                  {/* Candidate Selection Chips Grid */}
                  <div className="space-y-1.5">
                    <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-600 block">
                      Select Candidates ({selectedIds.size} selected):
                    </span>
                    <div className="flex flex-wrap gap-1.5 max-h-36 overflow-y-auto p-2.5 rounded-lg border border-slate-200 bg-slate-50/40">
                      {activeData.candidates.map((cand) => {
                        const isChecked = selectedIds.has(cand.candidate_id);
                        return (
                          <button
                            key={cand.candidate_id}
                            type="button"
                            onClick={() => handleToggleCandidate(cand.candidate_id)}
                            className={`text-xs px-2.5 py-1 rounded-md border font-mono transition-colors flex items-center gap-1.5 ${
                              isChecked
                                ? 'bg-blue-50 text-blue-800 border-blue-300 font-semibold'
                                : 'bg-white text-slate-500 border-slate-200 hover:border-slate-300'
                            }`}
                          >
                            {isChecked ? (
                              <CheckCircle2 className="h-3.5 w-3.5 text-blue-600 shrink-0" />
                            ) : (
                              <div className="h-3.5 w-3.5 rounded-full border border-slate-300 shrink-0" />
                            )}
                            <span>{cand.candidate_id}</span>
                          </button>
                        );
                      })}
                    </div>
                  </div>

                  {/* Error Display */}
                  {evaluateMutation.isError && (
                    <Alert variant="destructive">
                      <AlertCircle className="h-4 w-4" />
                      <AlertTitle>Batch Evaluation Failed</AlertTitle>
                      <AlertDescription>
                        {evaluateMutation.error?.message || 'An unexpected error occurred during batch sequence evaluation.'}
                      </AlertDescription>
                    </Alert>
                  )}

                  {/* Action Button Bar */}
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pt-2">
                    <div className="text-xs text-slate-500">
                      {selectedIds.size === 0 ? (
                        <span className="text-amber-700 font-medium">Please select at least 1 candidate to run evaluation.</span>
                      ) : (
                        <span>Ready to evaluate {selectedIds.size} candidate{selectedIds.size === 1 ? '' : 's'}.</span>
                      )}
                    </div>

                    <Button
                      onClick={handleRunEvaluation}
                      disabled={selectedIds.size === 0 || evaluateMutation.isPending}
                      className="gap-2 bg-blue-600 hover:bg-blue-700 text-white text-xs h-9 px-5 shadow-xs"
                    >
                      {evaluateMutation.isPending ? (
                        <>
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          Evaluating Candidates...
                        </>
                      ) : (
                        <>
                          <Activity className="h-3.5 w-3.5" />
                          Evaluate {selectedIds.size} Candidate{selectedIds.size === 1 ? '' : 's'}
                          <ArrowRight className="h-3.5 w-3.5" />
                        </>
                      )}
                    </Button>
                  </div>
                </CardContent>
              </Card>

              {/* Results Area */}
              {batchResult && (
                <div className="space-y-6">
                  <EvaluationOverviewCard batchResult={batchResult} />

                  <CandidateEvaluationTable
                    evaluations={batchResult.evaluations}
                    selectedCandidateId={selectedCandidate?.candidate_id || null}
                    onSelectCandidate={handleSelectTableCandidate}
                  />

                  {selectedCandidate && (
                    <CandidateSequenceDetailCard candidate={selectedCandidate} />
                  )}
                </div>
              )}

              {/* Scientific Interpretation Safeguards & Limitations Card */}
              <Card className="border border-slate-200 bg-slate-50/60 shadow-xs">
                <CardHeader className="pb-2">
                  <div className="flex items-center gap-2 text-slate-800">
                    <ShieldAlert className="h-4 w-4 text-blue-600" />
                    <CardTitle className="text-xs font-semibold uppercase tracking-wider text-slate-700">
                      Scientific Methodology, Assumptions &amp; Disclosures
                    </CardTitle>
                  </div>
                </CardHeader>
                <CardContent className="text-xs text-slate-600 space-y-2 leading-relaxed">
                  <p>
                    <strong>In Silico Sequence Metrics:</strong> Molecular weight, GRAVY, theoretical isoelectric point (pI), and amino acid composition are computed deterministically via standard ProtParam models. They represent purely theoretical sequence-based properties and <strong>do not reflect wet-lab experimentally measured values</strong>.
                  </p>
                  <p>
                    <strong>Guruprasad Instability Index:</strong> The instability index is an empirical sequence heuristic derived from dipeptide half-life statistical correlations (Guruprasad et al. 1990). A score &lt; 40.0 indicates predicted in vitro stability, but <strong>does not establish thermodynamic folding stability ($\Delta G$) or thermal denaturation resistance ($T_m$)</strong>.
                  </p>
                  <p>
                    <strong>S4PRED Secondary Structure:</strong> Predictions are generated using an AWD-GRU neural network ensemble operating strictly on 1D sequence patterns without MSA or 3D coordinate relaxation. Confidence scores (0–9) represent model softmax certainty, not physical rigidity or folding cooperativity.
                  </p>
                  <p className="text-slate-500 text-[11px] pt-1 border-t border-slate-200">
                    Passing in silico sequence evaluation does not guarantee biological activity, aqueous solubility, non-toxicity, or experimental expression success.
                  </p>
                </CardContent>
              </Card>
            </div>
          )}

          {/* ============================================================== */}
          {/* TAB 2: BIOPHYSICAL PROPERTY PREDICTION (Step 4G)               */}
          {/* ============================================================== */}
          {activeTab === 'properties' && (
            <div className="space-y-6">
              {!generationId ? (
                /* Missing Generation ID Notice */
                <Alert variant="warning" className="border-amber-200 bg-amber-50">
                  <AlertTriangle className="h-4 w-4 text-amber-600" />
                  <AlertTitle className="text-amber-900 font-semibold text-xs">
                    Generation Context Required
                  </AlertTitle>
                  <AlertDescription className="text-amber-800 text-xs mt-1 leading-relaxed">
                    Biophysical property prediction (NetSolP aqueous solubility and TmProt thermostability)
                    requires an active baseline generation ID to lookup candidate variants and durably persist predictions.
                    Please return to the generation workflow and open the property page directly from your generated candidates.
                  </AlertDescription>
                  <div className="mt-3">
                    <Button
                      onClick={() => navigate('/generation')}
                      className="gap-2 bg-blue-600 hover:bg-blue-700 text-white text-xs h-8 px-3"
                    >
                      <RotateCcw className="h-3 w-3" />
                      Go to Sequence Generation
                    </Button>
                  </div>
                </Alert>
              ) : (
                <>
                  {/* Status & Refresh Bar */}
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-3 rounded-lg border border-slate-200 bg-white shadow-xs text-xs">
                    <div className="flex items-center gap-2">
                      <span className="text-slate-500">Target Generation ID:</span>
                      <span className="font-mono font-semibold text-blue-700 bg-blue-50 px-2 py-0.5 rounded border border-blue-200">
                        {generationId}
                      </span>
                    </div>

                    <div className="flex items-center gap-2">
                      {propertyStatus?.timestamp && (
                        <span className="text-slate-400 text-[11px]">
                          Last refreshed: {new Date(propertyStatus.timestamp).toLocaleTimeString()}
                        </span>
                      )}
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => refetchPropertyStatus()}
                        disabled={isFetchingPropertyStatus}
                        className="gap-1.5 text-xs h-8 text-slate-700 border-slate-300 hover:bg-slate-100"
                      >
                        <RefreshCw className={`h-3.5 w-3.5 text-slate-600 ${isFetchingPropertyStatus ? 'animate-spin' : ''}`} />
                        Refresh Property Status
                      </Button>
                    </div>
                  </div>

                  {/* Two-Column Grid: NetSolP and TmProt Colab */}
                  <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                    <SolubilityPredictionCard
                      generationId={generationId}
                      candidatesCount={activeData.candidates.length}
                      latestBatch={latestPropertyBatch}
                      onSuccess={handlePropertyBatchSuccess}
                    />

                    <ThermostabilityColabCard
                      generationId={generationId}
                      candidatesCount={activeData.candidates.length}
                      latestBatch={latestPropertyBatch}
                      onSuccess={handlePropertyBatchSuccess}
                    />
                  </div>

                  {/* Unified Candidate Property Comparison Table */}
                  <PropertyComparisonTable
                    candidates={activeData.candidates}
                    propertyBatch={latestPropertyBatch}
                    isLoading={isLoadingPropertyStatus || isFetchingPropertyStatus}
                  />

                  {/* Stage 04 Pareto Ranking Navigation Card */}
                  <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 p-4 rounded-lg border border-indigo-200 bg-indigo-50/70 shadow-xs">
                    <div>
                      <h4 className="text-sm font-semibold text-indigo-900 flex items-center gap-2">
                        <TrendingUp className="h-4 w-4 text-indigo-600" />
                        Ready for Multi-Objective Pareto Ranking ({activeData.candidates.length} Candidates)
                      </h4>
                      <p className="text-xs text-indigo-700 mt-1 leading-relaxed">
                        Execute non-dominated sorting under Profile A: simultaneously maximize NetSolP solubility and TmProt thermostability (°C) with duplicate sequence coalescence.
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        onClick={() => {
                          navigate(
                            activeData.generationId
                              ? `/ranking?generation_id=${encodeURIComponent(activeData.generationId)}`
                              : '/ranking',
                            {
                              state: {
                                candidates: activeData.candidates,
                                generationId: activeData.generationId,
                                structureId: activeData.structureId,
                                targetSequence: activeData.targetSequence,
                              },
                            }
                          );
                        }}
                        disabled={!activeData.generationId || activeData.candidates.length === 0}
                        className="gap-2 bg-indigo-600 hover:bg-indigo-700 text-white text-xs h-9 px-4 font-medium"
                      >
                        <TrendingUp className="h-4 w-4" />
                        Proceed to Pareto Ranking
                        <ArrowRight className="h-4 w-4" />
                      </Button>
                    </div>
                  </div>

                  {/* Downstream Stage 05 Structural Navigation Card */}
                  <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 p-4 rounded-lg border border-indigo-200 bg-indigo-50/60 shadow-xs">
                    <div>
                      <h4 className="text-sm font-semibold text-indigo-900 flex items-center gap-2">
                        <Boxes className="h-4 w-4 text-indigo-600" />
                        Ready for 3D Structural Evaluation ({activeData.candidates.length} Candidates)
                      </h4>
                      <p className="text-xs text-indigo-700 mt-1 leading-relaxed">
                        Proceed to Stage 05 to export/import ESMFold predicted 3D structures and compute Kabsch superposition, C-alpha RMSD, and TM-score.
                      </p>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      <Button
                        onClick={() => {
                          navigate(
                            activeData.generationId
                              ? `/structural?generation_id=${encodeURIComponent(activeData.generationId)}`
                              : '/structural',
                            {
                              state: {
                                candidates: activeData.candidates,
                                generationId: activeData.generationId,
                                structureId: activeData.structureId,
                                targetSequence: activeData.targetSequence,
                              },
                            }
                          );
                        }}
                        disabled={!activeData.generationId || activeData.candidates.length === 0}
                        className="gap-2 bg-indigo-600 hover:bg-indigo-700 text-white text-xs h-9 px-4 font-medium"
                      >
                        <Boxes className="h-4 w-4" />
                        Proceed to Structural Evaluation
                        <ArrowRight className="h-4 w-4" />
                      </Button>
                    </div>
                  </div>
                </>
              )}
            </div>
          )}
        </div>
      )}
    </PageContainer>
  );
};

export default PropertiesPage;
