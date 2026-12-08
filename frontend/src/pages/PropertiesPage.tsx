import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  Activity,
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  BarChart3,
  Box,
  Check,
  CheckSquare,
  ChevronRight,
  Copy,
  Cpu,
  Dna,
  FlaskConical,
  Info,
  Loader2,
  Play,
  RefreshCw,
  Search,
  Sparkles,
  Square,
} from 'lucide-react';
import PageContainer from '@/components/layout/PageContainer';
import {
  RecentGenerationsPicker,
  useCopyFeedback,
} from '@/features/candidates';
import {
  CandidateEvaluationTable,
  CandidateSequenceDetailCard,
  EvaluationOverviewCard,
} from '@/features/evaluation';
import {
  PropertyComparisonTable,
  SolubilityPredictionCard,
  ThermostabilityColabCard,
} from '@/features/properties';
import {
  evaluateBatch,
  getGeneration,
  getPropertyPredictionStatus,
  getTelemetrySummary,
} from '@/services/apiServices';
import type {
  BaselineGenerationResponse,
  BatchPropertyPredictionResponse,
  CandidateRecord,
  SequenceEvaluationBatchResult,
} from '@/types/api';

interface CandidatesNavigationState {
  candidates?: CandidateRecord[];
  generationId?: string;
  structureId?: string;
  targetSequence?: string;
}

type ActiveTab = 'evaluation' | 'properties';

function isValidCandidateRecord(item: unknown): item is CandidateRecord {
  if (!item || typeof item !== 'object') return false;
  const obj = item as Record<string, unknown>;
  return (
    typeof obj.candidate_id === 'string' &&
    typeof obj.sequence === 'string' &&
    obj.sequence.trim().length > 0 &&
    typeof obj.sequence_length === 'number' &&
    typeof obj.score === 'number'
  );
}

function parseNavigationState(rawState: unknown): CandidatesNavigationState | null {
  if (!rawState || typeof rawState !== 'object') return null;
  const stateObj = rawState as Record<string, unknown>;

  let validCandidates: CandidateRecord[] | undefined;
  if (Array.isArray(stateObj.candidates)) {
    const filtered = stateObj.candidates.filter(isValidCandidateRecord);
    if (filtered.length > 0) {
      validCandidates = filtered;
    }
  }

  const generationId =
    typeof stateObj.generationId === 'string' && stateObj.generationId.trim()
      ? stateObj.generationId.trim()
      : undefined;
  const structureId =
    typeof stateObj.structureId === 'string' && stateObj.structureId.trim()
      ? stateObj.structureId.trim()
      : undefined;
  const targetSequence =
    typeof stateObj.targetSequence === 'string' && stateObj.targetSequence.trim()
      ? stateObj.targetSequence.trim()
      : undefined;

  if (!validCandidates && !generationId) return null;

  return {
    candidates: validCandidates,
    generationId,
    structureId,
    targetSequence,
  };
}

function normalizeGenerationData(gen: BaselineGenerationResponse): CandidatesNavigationState {
  return {
    generationId: gen.generation_id,
    structureId: gen.structure_id,
    targetSequence: gen.target_sequence,
    candidates: gen.candidates,
  };
}

function getErrorMessage(err: unknown, fallback: string): string {
  if (err && typeof err === 'object') {
    const axiosErr = err as { response?: { data?: { detail?: unknown } }; message?: string };
    const detail = axiosErr.response?.data?.detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
    if (typeof axiosErr.message === 'string' && axiosErr.message.trim()) return axiosErr.message;
  }
  return fallback;
}

export default function PropertiesPage() {
  const location = useLocation();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const { copyText, getStatus } = useCopyFeedback();

  const urlGenId = searchParams.get('generation_id')?.trim() || null;
  const parsedNavState = useMemo(() => parseNavigationState(location.state), [location.state]);

  const effectiveGenId = urlGenId || parsedNavState?.generationId || null;

  // Sync URL search param if arriving with state but no ?generation_id=
  useEffect(() => {
    if (!urlGenId && parsedNavState?.generationId) {
      setSearchParams({ generation_id: parsedNavState.generationId }, { replace: true });
    }
  }, [urlGenId, parsedNavState?.generationId, setSearchParams]);

  // Restore generation cohort from backend when URL or nav generation ID exists
  const {
    data: restoredGeneration,
    isLoading: isRestoringQuery,
    isFetching: isFetchingGeneration,
    isError: isRestoreError,
    error: restoreError,
    refetch: refetchGeneration,
  } = useQuery<BaselineGenerationResponse, Error>({
    queryKey: ['generation', effectiveGenId],
    queryFn: () => getGeneration(effectiveGenId!),
    enabled: Boolean(effectiveGenId),
    retry: false,
  });

  // Fetch recent generations for quick selection on empty/error entry
  const {
    data: telemetry,
    isLoading: isTelemetryLoadingQuery,
    isFetching: isTelemetryFetching,
    isError: isTelemetryError,
    refetch: refetchTelemetry,
  } = useQuery({
    queryKey: ['platform-telemetry'],
    queryFn: getTelemetrySummary,
    retry: 1,
  });

  const isTelemetryLoading =
    isTelemetryLoadingQuery || (isTelemetryError && isTelemetryFetching);

  // Merge restored backend generation with valid router state fallback (only if same ID or no URL override)
  const activeData = useMemo<CandidatesNavigationState | null>(() => {
    if (restoredGeneration) {
      return normalizeGenerationData(restoredGeneration);
    }
    if (
      parsedNavState?.candidates &&
      (!effectiveGenId || parsedNavState.generationId === effectiveGenId)
    ) {
      return parsedNavState;
    }
    return null;
  }, [restoredGeneration, parsedNavState, effectiveGenId]);

  const activeGenerationId = activeData?.generationId || effectiveGenId || null;

  // Query persisted biophysical prediction status (Tab 2)
  const {
    data: propertyStatusData,
    isLoading: isLoadingPropertyStatus,
    isFetching: isFetchingPropertyStatus,
    isError: isPropertyStatusError,
    error: propertyStatusError,
    refetch: refetchPropertyStatus,
  } = useQuery<BatchPropertyPredictionResponse, Error>({
    queryKey: ['propertyStatus', activeGenerationId],
    queryFn: () => getPropertyPredictionStatus(activeGenerationId!),
    enabled: Boolean(activeGenerationId && activeData && (activeData.candidates?.length ?? 0) > 0),
    retry: 1,
  });

  // Tab & Manual Input state
  const [activeTab, setActiveTab] = useState<ActiveTab>('evaluation');
  const [manualGenIdInput, setManualGenIdInput] = useState('');
  const [manualValidationError, setManualValidationError] = useState<string | null>(null);

  const evalTabRef = useRef<HTMLButtonElement | null>(null);
  const propTabRef = useRef<HTMLButtonElement | null>(null);

  // Tab 1: Sequence Evaluation & S4PRED state (transient per session)
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [predictSS, setPredictSS] = useState(true);
  const [batchResult, setBatchResult] = useState<SequenceEvaluationBatchResult | null>(null);
  const [selectedCandidateId, setSelectedCandidateId] = useState<string | null>(null);
  const [localPropertyBatch, setLocalPropertyBatch] =
    useState<BatchPropertyPredictionResponse | null>(null);

  // Reset transient Tab 1 & local Tab 2 state when switching generation cohorts
  useEffect(() => {
    setBatchResult(null);
    setSelectedCandidateId(null);
    setLocalPropertyBatch(null);
    if (activeData?.candidates && activeData.candidates.length > 0) {
      const initialIds = activeData.candidates.slice(0, 10).map((c) => c.candidate_id);
      setSelectedIds(new Set(initialIds));
    } else {
      setSelectedIds(new Set());
    }
  }, [activeGenerationId, activeData?.candidates]);

  const latestPropertyBatch = localPropertyBatch || propertyStatusData || null;

  const evaluateMutation = useMutation({
    mutationFn: () => {
      const allCandidates = activeData?.candidates || [];
      const chosen = allCandidates.filter((c) => selectedIds.has(c.candidate_id));
      return evaluateBatch({
        candidates: chosen as unknown as Array<string | Record<string, unknown>>,
        reference_sequence: activeData?.targetSequence || null,
        structure_id: activeData?.structureId || null,
        predict_secondary_structure: predictSS,
      });
    },
    onSuccess: (data) => {
      setBatchResult(data);
      setSelectedCandidateId(data.evaluations[0]?.candidate_id || null);
    },
  });

  const selectedCandidate = useMemo(() => {
    if (!batchResult || !selectedCandidateId) return null;
    return batchResult.evaluations.find((e) => e.candidate_id === selectedCandidateId) ?? null;
  }, [batchResult, selectedCandidateId]);

  const handleSelectAll = () => {
    const allIds = (activeData?.candidates || []).map((c) => c.candidate_id);
    setSelectedIds(new Set(allIds));
  };

  const handleClearSelection = () => {
    setSelectedIds(new Set());
  };

  const handleToggleCandidate = (candidateId: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(candidateId)) {
        next.delete(candidateId);
      } else {
        next.add(candidateId);
      }
      return next;
    });
  };

  const handlePropertyBatchSuccess = (batch: BatchPropertyPredictionResponse) => {
    setLocalPropertyBatch(batch);
    if (activeGenerationId) {
      queryClient.setQueryData(['propertyStatus', activeGenerationId], batch);
    }
  };

  const handleManualSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const cleaned = manualGenIdInput.trim();
    if (!cleaned) {
      setManualValidationError('Enter a valid generation cohort ID before loading.');
      return;
    }
    setManualValidationError(null);
    setSearchParams({ generation_id: cleaned });
  };

  const handleSelectRecentGeneration = (genId: string) => {
    setManualValidationError(null);
    setSearchParams({ generation_id: genId });
  };

  const handleTabKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>) => {
    if (e.key === 'ArrowRight' || e.key === 'ArrowLeft' || e.key === 'Home' || e.key === 'End') {
      e.preventDefault();
      if (e.key === 'Home') {
        setActiveTab('evaluation');
        evalTabRef.current?.focus();
      } else if (e.key === 'End') {
        setActiveTab('properties');
        propTabRef.current?.focus();
      } else {
        const nextTab: ActiveTab = activeTab === 'evaluation' ? 'properties' : 'evaluation';
        setActiveTab(nextTab);
        if (nextTab === 'evaluation') {
          evalTabRef.current?.focus();
        } else {
          propTabRef.current?.focus();
        }
      }
    }
  };

  const buildNavigationPayload = () => ({
    candidates: activeData?.candidates || [],
    generationId: activeGenerationId || undefined,
    structureId: activeData?.structureId,
    targetSequence: activeData?.targetSequence,
  });

  const navigateWithCohort = (basePath: '/candidates' | '/ranking' | '/structural') => {
    const targetUrl = activeGenerationId
      ? `${basePath}?generation_id=${encodeURIComponent(activeGenerationId)}`
      : basePath;
    navigate(targetUrl, { state: buildNavigationPayload() });
  };

  const isRestoring = Boolean(effectiveGenId) && !activeData && (isRestoringQuery || isFetchingGeneration);
  const showRestoreError = Boolean(effectiveGenId) && !activeData && isRestoreError && !isFetchingGeneration;
  const isZeroCandidates = Boolean(activeData && (!activeData.candidates || activeData.candidates.length === 0));

  const targetCopyStatus = getStatus('context-target-seq');

  const headerActions = activeData ? (
    <div className="flex flex-wrap items-center gap-2">
      <button
        type="button"
        onClick={() => navigateWithCohort('/candidates')}
        className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900/90 px-3 py-2 text-xs font-semibold text-slate-200 transition-colors hover:border-slate-500 hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
      >
        <ArrowLeft className="h-3.5 w-3.5 text-slate-400" />
        Back to Candidate Explorer
      </button>

      <button
        type="button"
        onClick={() => navigateWithCohort('/structural')}
        className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/35 bg-cyan-950/35 px-3 py-2 text-xs font-semibold text-cyan-200 transition-colors hover:border-cyan-400/50 hover:bg-cyan-950/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
      >
        <Box className="h-3.5 w-3.5 text-cyan-300" />
        Structural Evaluation
      </button>

      <button
        type="button"
        onClick={() => navigateWithCohort('/ranking')}
        className="inline-flex items-center gap-1.5 rounded-lg border border-teal-400/40 bg-gradient-to-r from-cyan-600/80 to-teal-600/80 px-3.5 py-2 text-xs font-semibold text-white shadow-sm transition-all hover:from-cyan-500 hover:to-teal-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
      >
        <BarChart3 className="h-3.5 w-3.5" />
        Pareto Ranking
        <ArrowRight className="h-3.5 w-3.5" />
      </button>
    </div>
  ) : undefined;

  return (
    <PageContainer
      surface="dark"
      className="max-w-[1600px] space-y-6"
      title="Property Analysis"
      description="Evaluate designed sequences using physicochemical descriptors, S4PRED secondary-structure profiling, NetSolP solubility propensity, and TmProt thermostability predictions."
      badge={
        <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan-500/30 bg-cyan-950/40 px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-wider text-cyan-300">
          <FlaskConical className="h-3 w-3" />
          Sequence &amp; Biophysical Workspace
        </span>
      }
      actions={headerActions}
    >
      {/* 1. LOADING STATE */}
      {isRestoring && (
        <section
          role="status"
          aria-live="polite"
          className="rounded-xl border border-slate-800 bg-[#0b1426] p-8 text-center shadow-lg"
        >
          <Loader2 className="mx-auto mb-3 h-7 w-7 animate-spin text-cyan-400 motion-reduce:animate-none" />
          <p className="text-sm font-semibold text-white">Restoring generation cohort...</p>
          <p className="mt-1 font-mono text-xs text-slate-400">{effectiveGenId}</p>
        </section>
      )}

      {/* 2. RESTORATION ERROR STATE */}
      {showRestoreError && (
        <div className="space-y-6">
          <section
            role="alert"
            className="rounded-xl border border-rose-500/35 bg-rose-950/20 p-6 shadow-lg"
          >
            <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
              <div className="flex items-start gap-3">
                <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" />
                <div>
                  <h2 className="text-base font-semibold text-white">
                    Unable to Load Generation Cohort
                  </h2>
                  <p className="mt-1 text-sm text-rose-200/90">
                    {getErrorMessage(
                      restoreError,
                      `Failed to load generation cohort "${effectiveGenId}" from the backend.`
                    )}
                  </p>
                  <p className="mt-2 font-mono text-xs text-rose-300/75">
                    Requested ID: {effectiveGenId}
                  </p>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => refetchGeneration()}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-rose-400/40 bg-rose-500/20 px-3.5 py-2 text-xs font-semibold text-rose-100 transition-colors hover:bg-rose-500/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Retry Cohort Load
                </button>
                <Link
                  to="/candidates"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-semibold text-slate-200 transition-colors hover:border-slate-500 hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  Open Candidate Explorer
                </Link>
              </div>
            </div>
          </section>

          <RecentGenerationsPicker
            recentGenerations={telemetry?.recent_generations ?? []}
            isLoading={isTelemetryLoading}
            isError={isTelemetryError}
            onRetryTelemetry={() => refetchTelemetry()}
            onSelectGeneration={handleSelectRecentGeneration}
          />
        </div>
      )}

      {/* 3. NO GENERATION SELECTED STATE */}
      {!effectiveGenId && !activeData && (
        <div className="space-y-6">
          <section className="rounded-xl border border-slate-800 bg-[#0b1426] p-6 shadow-lg sm:p-8">
            <div className="flex flex-col gap-6 lg:flex-row lg:items-start lg:justify-between">
              <div className="max-w-2xl space-y-2">
                <div className="inline-flex items-center gap-2 rounded-full border border-slate-700 bg-slate-900/90 px-3 py-1 text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                  <Dna className="h-3.5 w-3.5 text-cyan-400" />
                  Cohort Selection Required
                </div>
                <h2 className="text-xl font-bold text-white">No Generation Selected</h2>
                <p className="text-sm leading-relaxed text-slate-300">
                  Select a recent generation cohort below, enter an existing generation identifier,
                  or launch candidate exploration first to inspect sequence descriptors, NetSolP
                  solubility, and TmProt thermostability.
                </p>
              </div>

              <div className="flex flex-wrap gap-2.5">
                <Link
                  to="/generation"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/35 bg-cyan-950/35 px-3.5 py-2 text-xs font-semibold text-cyan-200 transition-colors hover:border-cyan-400/50 hover:bg-cyan-950/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  <Sparkles className="h-3.5 w-3.5 text-cyan-300" />
                  Sequence Generation
                </Link>
                <Link
                  to="/candidates"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-semibold text-slate-200 transition-colors hover:border-slate-500 hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  Candidate Explorer
                  <ChevronRight className="h-3.5 w-3.5" />
                </Link>
              </div>
            </div>

            <form
              onSubmit={handleManualSubmit}
              noValidate
              className="mt-6 rounded-xl border border-slate-800 bg-[#070e1d] p-4"
            >
              <label
                htmlFor="manual-gen-id-input"
                className="block text-xs font-semibold uppercase tracking-wider text-slate-300"
              >
                Load Cohort by Generation ID
              </label>
              <div className="mt-2 flex flex-col gap-2.5 sm:flex-row sm:items-center">
                <div className="relative flex-1">
                  <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                  <input
                    id="manual-gen-id-input"
                    type="text"
                    value={manualGenIdInput}
                    onChange={(e) => {
                      setManualGenIdInput(e.target.value);
                      if (manualValidationError) setManualValidationError(null);
                    }}
                    placeholder="Enter generation ID (e.g. gen_xxxxxxxx)"
                    aria-invalid={Boolean(manualValidationError)}
                    aria-describedby={manualValidationError ? 'manual-gen-id-error' : undefined}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 py-2.5 pl-9 pr-3 font-mono text-xs text-slate-100 placeholder:text-slate-500 focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-400/40"
                  />
                </div>
                <button
                  type="submit"
                  className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-600/85 px-4 py-2.5 text-xs font-semibold text-white transition-colors hover:bg-cyan-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
                >
                  Load Cohort
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
              {manualValidationError && (
                <p
                  id="manual-gen-id-error"
                  role="alert"
                  className="mt-2 text-xs font-medium text-rose-300"
                >
                  {manualValidationError}
                </p>
              )}
            </form>
          </section>

          <RecentGenerationsPicker
            recentGenerations={telemetry?.recent_generations ?? []}
            isLoading={isTelemetryLoading}
            isError={isTelemetryError}
            onRetryTelemetry={() => refetchTelemetry()}
            onSelectGeneration={handleSelectRecentGeneration}
          />
        </div>
      )}

      {/* 4. ZERO-CANDIDATE SAFE DISPLAY */}
      {isZeroCandidates && (
        <section className="rounded-xl border border-amber-500/30 bg-[#0b1426] p-6 shadow-lg sm:p-8">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
            <div className="flex items-start gap-3">
              <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-amber-400" />
              <div>
                <h2 className="text-lg font-bold text-white">Candidate Collection Is Empty</h2>
                <p className="mt-1 text-sm text-slate-300">
                  Generation cohort{' '}
                  <span className="font-mono text-cyan-300">{activeGenerationId}</span> contains 0
                  candidate sequences, so physicochemical descriptors and biophysical property
                  predictions cannot run on this cohort.
                </p>
                {activeData?.structureId && (
                  <p className="mt-2 font-mono text-xs text-slate-400">
                    Structure ID: {activeData.structureId}
                  </p>
                )}
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => navigateWithCohort('/candidates')}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-semibold text-slate-200 transition-colors hover:border-slate-500 hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                Back to Candidate Explorer
              </button>
              <Link
                to="/generation"
                className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-600/80 px-3.5 py-2 text-xs font-semibold text-white transition-colors hover:bg-cyan-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
              >
                Generate Candidates
                <ArrowRight className="h-3.5 w-3.5" />
              </Link>
            </div>
          </div>
        </section>
      )}

      {/* 5. ACTIVE COHORT WORKSPACE */}
      {activeData && !isZeroCandidates && activeData.candidates && (
        <div className="space-y-6">
          {/* Cohort Context Strip */}
          <section
            aria-label="Generation Cohort Context"
            className="rounded-xl border border-slate-800 bg-[#0b1426] p-4 shadow-lg sm:p-5"
          >
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
              <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] px-3.5 py-2.5">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Generation Cohort
                </span>
                <p className="mt-1 truncate font-mono text-sm font-semibold text-cyan-300">
                  {activeGenerationId || 'Ad-hoc session'}
                </p>
              </div>

              <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] px-3.5 py-2.5">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Structure Target
                </span>
                <p className="mt-1 truncate font-mono text-sm font-semibold text-white">
                  {activeData.structureId || 'Not specified'}
                </p>
              </div>

              <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] px-3.5 py-2.5">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  Cohort Size
                </span>
                <p className="mt-1 font-mono text-sm font-semibold text-white">
                  {activeData.candidates.length} candidate
                  {activeData.candidates.length === 1 ? '' : 's'}
                </p>
              </div>

              <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] px-3.5 py-2.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                    Reference Sequence
                  </span>
                  {activeData.targetSequence && (
                    <button
                      type="button"
                      onClick={() => copyText('context-target-seq', activeData.targetSequence!)}
                      className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 text-[10px] font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                    >
                      {targetCopyStatus === 'copied' ? (
                        <>
                          <Check className="h-3 w-3 text-emerald-400" />
                          Copied
                        </>
                      ) : targetCopyStatus === 'error' ? (
                        <span className="text-rose-300">Clipboard blocked</span>
                      ) : (
                        <>
                          <Copy className="h-3 w-3" />
                          Copy
                        </>
                      )}
                    </button>
                  )}
                </div>
                <p className="mt-1 truncate font-mono text-xs text-slate-300">
                  {activeData.targetSequence
                    ? `${activeData.targetSequence.length} AA (${activeData.targetSequence.slice(0, 18)}...)`
                    : 'Unavailable'}
                </p>
              </div>
            </div>
          </section>

          {/* Two-Workflow Accessible Tab Bar */}
          <div className="border-b border-slate-800">
            <div
              role="tablist"
              aria-label="Property analysis workflows"
              className="flex flex-wrap gap-2"
            >
              <button
                ref={evalTabRef}
                id="tab-evaluation"
                role="tab"
                type="button"
                aria-selected={activeTab === 'evaluation'}
                aria-controls="panel-evaluation"
                tabIndex={activeTab === 'evaluation' ? 0 : -1}
                onClick={() => setActiveTab('evaluation')}
                onKeyDown={handleTabKeyDown}
                className={`inline-flex items-center gap-2 rounded-t-xl border-x border-t px-4 py-3 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 sm:text-sm ${
                  activeTab === 'evaluation'
                    ? 'border-slate-700 bg-[#0b1426] text-cyan-300 shadow-sm'
                    : 'border-transparent bg-transparent text-slate-400 hover:bg-slate-900/50 hover:text-slate-200'
                }`}
              >
                <Dna className="h-4 w-4" />
                Sequence Evaluation &amp; S4PRED
              </button>

              <button
                ref={propTabRef}
                id="tab-properties"
                role="tab"
                type="button"
                aria-selected={activeTab === 'properties'}
                aria-controls="panel-properties"
                tabIndex={activeTab === 'properties' ? 0 : -1}
                onClick={() => setActiveTab('properties')}
                onKeyDown={handleTabKeyDown}
                className={`inline-flex items-center gap-2 rounded-t-xl border-x border-t px-4 py-3 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 sm:text-sm ${
                  activeTab === 'properties'
                    ? 'border-slate-700 bg-[#0b1426] text-teal-300 shadow-sm'
                    : 'border-transparent bg-transparent text-slate-400 hover:bg-slate-900/50 hover:text-slate-200'
                }`}
              >
                <Activity className="h-4 w-4" />
                Biophysical Properties (NetSolP &amp; TmProt)
              </button>
            </div>
          </div>

          {/* TAB 1: SEQUENCE EVALUATION & S4PRED */}
          {activeTab === 'evaluation' && (
            <div
              id="panel-evaluation"
              role="tabpanel"
              aria-labelledby="tab-evaluation"
              className="space-y-6"
            >
              {/* Transient Session Disclosure */}
              <div className="flex items-start gap-2.5 rounded-xl border border-slate-800 bg-[#070e1d] px-4 py-3 text-xs text-slate-300">
                <Info className="mt-0.5 h-4 w-4 shrink-0 text-cyan-400" />
                <p>
                  <strong className="font-semibold text-white">Session-only computation:</strong>{' '}
                  Biopython ProtParam descriptors and S4PRED secondary-structure tracks are computed
                  on demand and retained only in the active session state (unlike NetSolP and
                  TmProt results, which persist in the database).
                </p>
              </div>

              {/* Candidate Selector & Evaluation Controls */}
              <section className="rounded-xl border border-slate-800 bg-[#0b1426] p-5 shadow-lg sm:p-6">
                <div className="flex flex-col gap-4 border-b border-slate-800 pb-4 lg:flex-row lg:items-center lg:justify-between">
                  <div>
                    <h2 className="text-base font-semibold text-white">
                      Batch Sequence Evaluation Controls
                    </h2>
                    <p className="mt-1 text-xs text-slate-300">
                      Select candidates from this cohort to compute molecular weight, theoretical
                      pI, GRAVY, instability index (Guruprasad), aromaticity, and optional S4PRED
                      3-state secondary structure (H / E / C).
                    </p>
                  </div>

                  <div className="flex flex-wrap items-center gap-2.5">
                    <button
                      type="button"
                      onClick={handleSelectAll}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-slate-500 hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                    >
                      <CheckSquare className="h-3.5 w-3.5 text-cyan-400" />
                      Select All ({activeData.candidates.length})
                    </button>
                    <button
                      type="button"
                      onClick={handleClearSelection}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-slate-500 hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                    >
                      <Square className="h-3.5 w-3.5 text-slate-400" />
                      Clear
                    </button>
                  </div>
                </div>

                {/* Selectable Candidate Chips */}
                <div
                  role="group"
                  aria-label="Select candidates for batch evaluation"
                  className="mt-4 grid grid-cols-1 gap-2 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4 xl:grid-cols-5"
                >
                  {activeData.candidates.map((cand) => {
                    const isChecked = selectedIds.has(cand.candidate_id);
                    return (
                      <label
                        key={cand.candidate_id}
                        className={`flex cursor-pointer items-center justify-between gap-2 rounded-lg border px-3 py-2 text-xs transition-colors focus-within:ring-2 focus-within:ring-cyan-400 ${
                          isChecked
                            ? 'border-cyan-500/45 bg-cyan-950/35 text-white'
                            : 'border-slate-800 bg-[#070e1d] text-slate-300 hover:border-slate-700'
                        }`}
                      >
                        <span className="flex min-w-0 items-center gap-2">
                          <input
                            type="checkbox"
                            checked={isChecked}
                            onChange={() => handleToggleCandidate(cand.candidate_id)}
                            className="h-4 w-4 rounded border-slate-600 bg-slate-900 text-cyan-500 focus:ring-cyan-400"
                          />
                          <span className="truncate font-mono font-medium">
                            {cand.candidate_id}
                          </span>
                        </span>
                        <span className="shrink-0 font-mono text-[11px] text-slate-400">
                          {cand.sequence_length} AA
                        </span>
                      </label>
                    );
                  })}
                </div>

                {/* S4PRED Toggle & Run Button */}
                <div className="mt-5 flex flex-col gap-3 border-t border-slate-800 pt-4 sm:flex-row sm:items-center sm:justify-between">
                  <label className="inline-flex cursor-pointer items-center gap-2.5 text-xs text-slate-200">
                    <input
                      type="checkbox"
                      checked={predictSS}
                      onChange={(e) => setPredictSS(e.target.checked)}
                      className="h-4 w-4 rounded border-slate-600 bg-slate-900 text-cyan-500 focus:ring-cyan-400"
                    />
                    <span className="flex items-center gap-1.5 font-medium">
                      <Cpu className="h-3.5 w-3.5 text-cyan-400" />
                      Run S4PRED Secondary Structure Prediction (H / E / C)
                    </span>
                  </label>

                  <button
                    type="button"
                    disabled={selectedIds.size === 0 || evaluateMutation.isPending}
                    onClick={() => evaluateMutation.mutate()}
                    className="inline-flex items-center justify-center gap-2 rounded-lg border border-cyan-500/40 bg-gradient-to-r from-cyan-600 to-teal-600 px-5 py-2.5 text-xs font-semibold text-white shadow-sm transition-all hover:from-cyan-500 hover:to-teal-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 disabled:cursor-not-allowed disabled:opacity-50"
                  >
                    {evaluateMutation.isPending ? (
                      <>
                        <Loader2 className="h-4 w-4 animate-spin motion-reduce:animate-none" />
                        Evaluating {selectedIds.size} Sequence{selectedIds.size === 1 ? '' : 's'}...
                      </>
                    ) : (
                      <>
                        <Play className="h-4 w-4" />
                        Evaluate Selected ({selectedIds.size})
                      </>
                    )}
                  </button>
                </div>

                {evaluateMutation.isError && (
                  <div
                    role="alert"
                    className="mt-4 flex items-start gap-2.5 rounded-lg border border-rose-500/35 bg-rose-950/30 p-3 text-xs text-rose-200"
                  >
                    <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                    <span>
                      {getErrorMessage(
                        evaluateMutation.error,
                        'Sequence batch evaluation failed. Verify backend availability and try again.'
                      )}
                    </span>
                  </div>
                )}
              </section>

              {/* Batch Evaluation Results */}
              {batchResult && (
                <div className="space-y-6">
                  <EvaluationOverviewCard batchResult={batchResult} />

                  <div className="space-y-6">
                    <CandidateEvaluationTable
                      evaluations={batchResult.evaluations}
                      selectedCandidateId={selectedCandidateId}
                      onSelectCandidate={(cand) => setSelectedCandidateId(cand.candidate_id)}
                    />
                    {selectedCandidate ? (
                      <CandidateSequenceDetailCard candidate={selectedCandidate} />
                    ) : (
                      <div className="rounded-xl border border-slate-800 bg-[#0b1426] p-8 text-center shadow-lg">
                        <Dna className="mx-auto mb-3 h-7 w-7 text-slate-500" />
                        <p className="text-sm font-semibold text-white">
                          No Candidate Selected
                        </p>
                        <p className="mt-1 text-xs text-slate-400">
                          Select an evaluated sequence from the table to inspect amino-acid
                          composition, reference alignment, and S4PRED secondary structure.
                        </p>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* TAB 2: BIOPHYSICAL PROPERTIES (NETSOLP & TMPROT) */}
          {activeTab === 'properties' && (
            <div
              id="panel-properties"
              role="tabpanel"
              aria-labelledby="tab-properties"
              className="space-y-6"
            >
              {/* Persisted Status Error Alert (if query failed) */}
              {isPropertyStatusError && (
                <div
                  role="alert"
                  className="flex flex-col gap-3 rounded-xl border border-rose-500/35 bg-rose-950/25 p-4 text-xs text-rose-200 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="flex items-start gap-2.5">
                    <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
                    <div>
                      <p className="font-semibold text-white">
                        Unable to retrieve persisted property predictions
                      </p>
                      <p className="mt-0.5 text-rose-200/85">
                        {getErrorMessage(
                          propertyStatusError,
                          'Could not query saved NetSolP/TmProt status for this generation cohort.'
                        )}
                      </p>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => refetchPropertyStatus()}
                    className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-rose-400/40 bg-rose-500/20 px-3 py-1.5 text-xs font-semibold text-rose-100 transition-colors hover:bg-rose-500/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400"
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
                    Retry Status Load
                  </button>
                </div>
              )}

              {/* Scientific Grounding & Thermodynamic Note (Plain Unicode, No Raw LaTeX) */}
              <div className="rounded-xl border border-slate-800 bg-[#070e1d] px-4 py-3 text-xs text-slate-300">
                <div className="flex items-start gap-2.5">
                  <Info className="mt-0.5 h-4 w-4 shrink-0 text-teal-400" />
                  <div className="space-y-1">
                    <p>
                      <strong className="font-semibold text-white">
                        Complementary biophysical objectives:
                      </strong>{' '}
                      NetSolP evaluates cellular solubility and usability propensity (CPU runtime,
                      1–1022 AA), whereas TmProt predicts melting temperature Tm (via GPU/Colab,
                      20–510 AA).
                    </p>
                    <p className="text-slate-400">
                      Thermodynamic folding stability (ΔG) and folding kinetics are not directly
                      computed on this screen; refer to TmProt RMSE disclaimers (~14–15 °C benchmark
                      spread) before making experimental decisions.
                    </p>
                  </div>
                </div>
              </div>

              {/* Dual Prediction Workflow Cards */}
              <div className="grid grid-cols-1 gap-6 xl:grid-cols-2">
                <SolubilityPredictionCard
                  generationId={activeGenerationId || ''}
                  candidatesCount={activeData.candidates.length}
                  latestBatch={latestPropertyBatch}
                  onSuccess={handlePropertyBatchSuccess}
                />
                <ThermostabilityColabCard
                  generationId={activeGenerationId || ''}
                  candidatesCount={activeData.candidates.length}
                  latestBatch={latestPropertyBatch}
                  onSuccess={handlePropertyBatchSuccess}
                />
              </div>

              {/* Candidate Property Comparison Table */}
              <PropertyComparisonTable
                candidates={activeData.candidates}
                propertyBatch={latestPropertyBatch}
                targetSequence={activeData.targetSequence}
                isLoading={isLoadingPropertyStatus || isFetchingPropertyStatus}
              />
            </div>
          )}

          {/* Persistent Downstream Navigation Bar (Visible Across Both Tabs) */}
          <nav
            aria-label="Property analysis workflow navigation"
            className="flex flex-col gap-3 rounded-xl border border-slate-800 bg-[#0b1426] p-4 shadow-lg sm:flex-row sm:items-center sm:justify-between"
          >
            <p className="text-xs text-slate-300">
              Continue downstream evaluation for cohort{' '}
              <span className="font-mono font-semibold text-cyan-300">{activeGenerationId}</span>
            </p>
            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                onClick={() => navigateWithCohort('/candidates')}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-semibold text-slate-200 transition-colors hover:border-slate-500 hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                Back to Candidate Explorer
              </button>
              <button
                type="button"
                onClick={() => navigateWithCohort('/structural')}
                className="inline-flex items-center gap-1.5 rounded-lg border border-cyan-500/35 bg-cyan-950/35 px-3.5 py-2 text-xs font-semibold text-cyan-200 transition-colors hover:border-cyan-400/50 hover:bg-cyan-950/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                <Box className="h-3.5 w-3.5 text-cyan-300" />
                Structural Evaluation
              </button>
              <button
                type="button"
                onClick={() => navigateWithCohort('/ranking')}
                className="inline-flex items-center gap-1.5 rounded-lg border border-teal-400/40 bg-gradient-to-r from-cyan-600 to-teal-600 px-4 py-2 text-xs font-semibold text-white shadow-sm transition-all hover:from-cyan-500 hover:to-teal-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
              >
                <BarChart3 className="h-3.5 w-3.5" />
                Proceed to Pareto Ranking
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </nav>
        </div>
      )}
    </PageContainer>
  );
}
