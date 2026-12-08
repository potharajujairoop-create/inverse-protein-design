import React, { useState, useEffect, useMemo } from 'react';
import { useLocation, Link, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import PageContainer from '@/components/layout/PageContainer';
import { CandidateRecord, BaselineGenerationResponse } from '@/types/api';
import {
  CandidateExplorerCard,
  GenerationContextPanel,
  RecentGenerationsPicker,
  FocusedCandidatePanel,
} from '@/features/candidates';
import {
  getGeneration,
  getTelemetrySummary,
  type GenerationTelemetrySummary,
} from '@/services/apiServices';
import {
  ListFilter,
  ArrowRight,
  ArrowLeft,
  Sparkles,
  FlaskConical,
  AlertTriangle,
  RotateCcw,
  Database,
  Loader2,
  AlertCircle,
  TrendingUp,
  Info,
  RefreshCw,
} from 'lucide-react';

interface CandidatesNavigationState {
  candidates: CandidateRecord[];
  structureId: string;
  targetSequence: string;
  generationId?: string;
}

/**
 * Validates an individual candidate record against fields required by CandidateExplorerCard.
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
  for (const v of Object.values(c.model_scores as Record<string, unknown>)) {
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
 * Runtime validation of untrusted location.state input.
 */
function parseNavigationState(state: unknown): {
  status: 'valid' | 'zero_candidates' | 'invalid';
  data?: CandidatesNavigationState;
} {
  if (!state || typeof state !== 'object') {
    return { status: 'invalid' };
  }

  const s = state as Record<string, unknown>;

  if (
    typeof s.structureId !== 'string' ||
    s.structureId.trim() === '' ||
    typeof s.targetSequence !== 'string' ||
    !Array.isArray(s.candidates)
  ) {
    return { status: 'invalid' };
  }

  for (const item of s.candidates) {
    if (!isValidCandidateRecord(item)) {
      return { status: 'invalid' };
    }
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
        structureId: s.structureId.trim(),
        targetSequence: s.targetSequence,
        generationId,
      },
    };
  }

  return {
    status: 'valid',
    data: {
      candidates: s.candidates as CandidateRecord[],
      structureId: s.structureId.trim(),
      targetSequence: s.targetSequence,
      generationId,
    },
  };
}

function validateGenerationIdInput(raw: string): string | null {
  const trimmed = raw.trim();
  if (!trimmed) {
    return 'Enter a persisted Generation ID to load candidates.';
  }
  if (/\s/.test(trimmed)) {
    return 'Generation ID must not contain whitespace characters.';
  }
  return null;
}

interface ManualRestorationFormProps {
  inputId: string;
  labelText: string;
  value: string;
  validationError: string | null;
  submitLabel: string;
  onChange: (value: string) => void;
  onSubmit: (e: React.FormEvent) => void;
}

const ManualRestorationForm: React.FC<ManualRestorationFormProps> = ({
  inputId,
  labelText,
  value,
  validationError,
  submitLabel,
  onChange,
  onSubmit,
}) => (
  <form onSubmit={onSubmit} noValidate className="space-y-2.5 text-left">
    <label htmlFor={inputId} className="block text-xs font-semibold text-slate-200">
      {labelText}
    </label>
    <div className="flex flex-col gap-2 sm:flex-row">
      <input
        id={inputId}
        type="text"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder="Enter generation ID (e.g. gen_...)"
        aria-invalid={Boolean(validationError)}
        aria-describedby={`${inputId}-help${validationError ? ` ${inputId}-error` : ''}`}
        className={`min-h-[38px] flex-1 rounded-lg border bg-[#040914] px-3 py-2 font-mono text-xs text-white placeholder-slate-500 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
          validationError ? 'border-red-500/70' : 'border-slate-700/80'
        }`}
      />
      <button
        type="submit"
        className="inline-flex min-h-[38px] shrink-0 items-center justify-center gap-1.5 rounded-lg bg-gradient-to-r from-cyan-500 to-teal-500 px-4 py-2 text-xs font-semibold text-slate-950 shadow-sm shadow-cyan-950/40 transition-all hover:from-cyan-400 hover:to-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#0b1426]"
      >
        <Database className="h-3.5 w-3.5" aria-hidden="true" />
        <span>{submitLabel}</span>
      </button>
    </div>
    {validationError ? (
      <p id={`${inputId}-error`} role="alert" className="text-[11px] text-red-300">
        {validationError}
      </p>
    ) : (
      <p id={`${inputId}-help`} className="text-[11px] text-slate-400">
        Restores candidate records and provenance directly from durable storage via GET /api/generation/&#123;generation_id&#125;.
      </p>
    )}
  </form>
);

export const CandidatesPage: React.FC = () => {
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const [manualIdInput, setManualIdInput] = useState<string>('');
  const [manualIdError, setManualIdError] = useState<string | null>(null);

  const parsed = useMemo(() => parseNavigationState(location.state), [location.state]);
  const genIdParam = searchParams.get('generation_id')?.trim();
  const candidateIdParam = searchParams.get('candidate_id')?.trim();
  const profileIdParam = searchParams.get('profile_id')?.trim();

  // Synchronize URL if navigation state provided a generationId but URL does not have it
  useEffect(() => {
    if (parsed.status === 'valid' && parsed.data?.generationId) {
      if (searchParams.get('generation_id') !== parsed.data.generationId) {
        const next = new URLSearchParams(searchParams);
        next.set('generation_id', parsed.data.generationId);
        setSearchParams(next, { replace: true });
      }
    }
  }, [parsed, searchParams, setSearchParams]);

  // Query generation by ID if navigation state is missing/invalid but genIdParam is present
  const {
    data: restoredGen,
    isLoading: isRestoringQuery,
    isFetching: isFetchingGeneration,
    isError: isRestoreError,
    error: restoreError,
    refetch: refetchGeneration,
  } = useQuery<BaselineGenerationResponse, Error>({
    queryKey: ['generation', genIdParam],
    queryFn: () => getGeneration(genIdParam!),
    enabled: Boolean(parsed.status !== 'valid' && genIdParam),
    staleTime: 5 * 60 * 1000,
    retry: false,
  });

  const isRestoring = isRestoringQuery || (isRestoreError && isFetchingGeneration);
  const showRestoreError = isRestoreError && !isFetchingGeneration;

  // Effective candidate data: navigation state or restored from API
  const activeData: CandidatesNavigationState | null = useMemo(() => {
    if (parsed.status === 'valid' && parsed.data) {
      return parsed.data;
    }
    if (restoredGen && Array.isArray(restoredGen.candidates) && restoredGen.candidates.length > 0) {
      return {
        candidates: restoredGen.candidates,
        structureId: restoredGen.structure_id,
        targetSequence: restoredGen.target_sequence ?? '',
        generationId: restoredGen.generation_id,
      };
    }
    return null;
  }, [parsed, restoredGen]);

  const isZeroCandidates = useMemo(() => {
    if (parsed.status === 'zero_candidates') return true;
    if (restoredGen && Array.isArray(restoredGen.candidates) && restoredGen.candidates.length === 0) {
      return true;
    }
    return false;
  }, [parsed, restoredGen]);

  const showNoSelectionState = Boolean(
    !activeData && !isRestoring && !showRestoreError && !isZeroCandidates
  );

  // Fetch recent generation telemetry only when no cohort is currently loaded
  const {
    data: telemetry,
    isLoading: isTelemetryQueryLoading,
    isFetching: isTelemetryFetching,
    isError: isTelemetryError,
    refetch: refetchTelemetry,
  } = useQuery<GenerationTelemetrySummary, Error>({
    queryKey: ['platform-telemetry'],
    queryFn: getTelemetrySummary,
    enabled: showNoSelectionState,
    staleTime: 60 * 1000,
    retry: false,
  });

  const isTelemetryLoading = isTelemetryQueryLoading || (isTelemetryError && isTelemetryFetching);

  // Focused candidate if candidateIdParam exists in loaded candidate collection
  const focusedCandidate = useMemo<CandidateRecord | null>(() => {
    if (!candidateIdParam || !activeData?.candidates) return null;
    return activeData.candidates.find((c) => c.candidate_id === candidateIdParam) ?? null;
  }, [candidateIdParam, activeData]);

  // Return to ranking URL if generationId and profileIdParam exist
  const returnToRankingUrl = useMemo<string | null>(() => {
    const activeGenId = activeData?.generationId || genIdParam;
    if (!activeGenId || !profileIdParam) return null;
    return `/ranking?generation_id=${encodeURIComponent(activeGenId)}&profile_id=${encodeURIComponent(profileIdParam)}`;
  }, [activeData?.generationId, genIdParam, profileIdParam]);

  const rankingShortcutUrl = useMemo<string | null>(() => {
    if (returnToRankingUrl || !activeData?.generationId) return null;
    return `/ranking?generation_id=${encodeURIComponent(activeData.generationId)}`;
  }, [returnToRankingUrl, activeData?.generationId]);

  const handleManualInputChange = (nextVal: string) => {
    setManualIdInput(nextVal);
    if (manualIdError) {
      setManualIdError(null);
    }
  };

  const handleManualRestoreSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const validationMsg = validateGenerationIdInput(manualIdInput);
    if (validationMsg) {
      setManualIdError(validationMsg);
      return;
    }
    setManualIdError(null);
    setSearchParams({ generation_id: manualIdInput.trim() });
  };

  const handleSelectRecentGeneration = (selectedId: string) => {
    const clean = selectedId.trim();
    if (!clean) return;
    setManualIdError(null);
    setManualIdInput(clean);
    setSearchParams({ generation_id: clean });
  };

  const matchedRestoredGen =
    restoredGen && (!activeData?.generationId || restoredGen.generation_id === activeData.generationId)
      ? restoredGen
      : undefined;

  return (
    <PageContainer
      surface="dark"
      className="max-w-[1600px] space-y-6"
      title="Candidate Sequence Explorer"
      description="Inspect deduplicated candidate sequences, model provenance, native scores, and prepare candidate cohorts for downstream evaluation."
      badge={
        <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan-500/35 bg-cyan-500/10 px-2.5 py-0.5 text-[11px] font-medium text-cyan-200">
          <ListFilter className="h-3 w-3 text-cyan-300" aria-hidden="true" />
          <span>Cohort Explorer</span>
        </span>
      }
      actions={
        activeData ? (
          <div className="flex flex-wrap items-center gap-2 md:max-w-[440px] lg:max-w-none md:justify-end">
            {returnToRankingUrl && (
              <Link
                to={returnToRankingUrl}
                title="Return to multi-objective Pareto ranking"
                className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg border border-indigo-400/40 bg-indigo-500/15 px-3 py-2 text-xs font-semibold text-indigo-200 transition-colors hover:bg-indigo-500/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                <TrendingUp className="h-3.5 w-3.5 text-indigo-300" aria-hidden="true" />
                <span>Return to Ranking</span>
              </Link>
            )}

            {rankingShortcutUrl && (
              <Link
                to={rankingShortcutUrl}
                className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg border border-slate-700/80 bg-[#0b1426] px-3 py-2 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                <TrendingUp className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                <span>Pareto Ranking</span>
              </Link>
            )}

            <Link
              to="/generation"
              className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg border border-slate-700/80 bg-[#0b1426] px-3 py-2 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
            >
              <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Sequence Generation</span>
            </Link>

            <Link
              to={
                activeData.generationId
                  ? `/properties?generation_id=${encodeURIComponent(activeData.generationId)}`
                  : '/properties'
              }
              state={{
                candidates: activeData.candidates,
                structureId: activeData.structureId,
                targetSequence: activeData.targetSequence,
                generationId: activeData.generationId,
              }}
              className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg bg-gradient-to-r from-cyan-500 to-teal-500 px-4 py-2 text-xs font-semibold text-slate-950 shadow-sm shadow-cyan-950/40 transition-all hover:from-cyan-400 hover:to-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#040914]"
            >
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Evaluate Sequences & Properties</span>
              <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          </div>
        ) : undefined
      }
    >
      {/* 1. Loading State during API Restoration */}
      {isRestoring && (
        <section
          role="status"
          aria-live="polite"
          className="rounded-xl border border-slate-800/90 bg-[#0b1426]/95 p-10 text-center shadow-lg shadow-slate-950/35 sm:p-12"
        >
          <div className="mx-auto flex max-w-md flex-col items-center space-y-3">
            <div className="flex h-12 w-12 items-center justify-center rounded-full border border-cyan-500/35 bg-cyan-500/10 text-cyan-300">
              <Loader2 className="h-6 w-6 animate-spin motion-reduce:animate-none" aria-hidden="true" />
            </div>
            <h2 className="text-base font-semibold text-white">
              Restoring Generation <code className="font-mono text-cyan-200">{genIdParam}</code>...
            </h2>
            <p className="text-xs text-slate-400">
              Retrieving deduplicated candidate sequences, native scores, and provenance records from storage.
            </p>
          </div>
        </section>
      )}

      {/* 2. Error State if API Restoration Fails */}
      {showRestoreError && (
        <div className="space-y-6">
          <div
            role="alert"
            className="flex flex-col gap-4 rounded-xl border border-red-500/40 bg-red-950/35 p-5 text-xs text-red-100 sm:flex-row sm:items-start sm:justify-between"
          >
            <div className="flex items-start gap-3">
              <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-red-400" aria-hidden="true" />
              <div className="space-y-1.5">
                <h2 className="text-sm font-semibold text-red-200">
                  Generation Retrieval Failed
                </h2>
                <p className="leading-relaxed text-red-100/90">
                  Could not retrieve generation{' '}
                  <code className="rounded bg-red-950/80 px-1.5 py-0.5 font-mono text-red-200">
                    {genIdParam}
                  </code>
                  : {restoreError?.message || 'Generation not found.'}
                </p>
                <p className="text-[11px] text-red-200/80">
                  Verify that the persisted Generation ID exists (HTTP 404 indicates no saved cohort matched this identifier) or launch a new sequence generation run.
                </p>
              </div>
            </div>

            <button
              type="button"
              onClick={() => refetchGeneration()}
              className="inline-flex min-h-[36px] shrink-0 items-center gap-1.5 self-start rounded-lg border border-red-400/40 bg-[#0b1426] px-3 py-1.5 text-xs font-medium text-red-200 transition-colors hover:bg-red-950/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Retry Lookup</span>
            </button>
          </div>

          <section
            aria-labelledby="retry-restore-heading"
            className="rounded-xl border border-slate-800/90 bg-[#0b1426]/95 p-6 shadow-lg shadow-slate-950/35 sm:p-8"
          >
            <div className="mx-auto max-w-xl space-y-5">
              <div>
                <h3 id="retry-restore-heading" className="text-sm font-semibold text-white">
                  Try Another Generation ID
                </h3>
                <p className="mt-1 text-xs text-slate-400">
                  Enter an existing generation run identifier or return to Sequence Generation.
                </p>
              </div>

              <ManualRestorationForm
                inputId="manual-gen-id-error"
                labelText="Generation ID"
                value={manualIdInput}
                validationError={manualIdError}
                submitLabel="Load Generation"
                onChange={handleManualInputChange}
                onSubmit={handleManualRestoreSubmit}
              />

              <div className="flex flex-wrap items-center gap-3 border-t border-slate-800/80 pt-4">
                <Link
                  to="/generation"
                  className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg border border-slate-700/80 bg-[#070e1d] px-4 py-2 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Return to Sequence Generation</span>
                </Link>
              </div>
            </div>
          </section>
        </div>
      )}

      {/* 3. No Generation Selected / Direct Entry State */}
      {showNoSelectionState && (
        <section
          aria-labelledby="no-generation-selected-heading"
          className="rounded-xl border border-slate-800/90 bg-[#0b1426]/95 p-6 shadow-lg shadow-slate-950/35 sm:p-8 space-y-6"
        >
          <div className="mx-auto flex max-w-3xl flex-col items-center text-center space-y-3">
            <div className="flex h-14 w-14 items-center justify-center rounded-2xl border border-cyan-500/35 bg-cyan-500/10 text-cyan-300">
              <FlaskConical className="h-7 w-7" aria-hidden="true" />
            </div>
            <h2 id="no-generation-selected-heading" className="text-lg font-bold text-white sm:text-xl">
              No Generation Selected
            </h2>
            <p className="max-w-xl text-xs leading-relaxed text-slate-300 sm:text-sm">
              Restore an existing generation cohort by entering its Generation ID, selecting a recent persisted run below, or running baseline inverse-folding design in Sequence Generation.
            </p>
            <div className="flex flex-wrap items-center justify-center gap-3 pt-1">
              <Link
                to="/generation"
                className="inline-flex min-h-[40px] items-center gap-2 rounded-lg bg-gradient-to-r from-cyan-500 to-teal-500 px-4 py-2 text-xs font-semibold text-slate-950 shadow-sm shadow-cyan-950/40 transition-all hover:from-cyan-400 hover:to-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#0b1426]"
              >
                <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Go to Sequence Generation</span>
              </Link>
              <Link
                to="/structure"
                className="inline-flex min-h-[40px] items-center gap-2 rounded-lg border border-slate-700/80 bg-[#070e1d] px-4 py-2 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                <span>Go to Structure Intake</span>
              </Link>
            </div>
          </div>

          <div className="mx-auto max-w-3xl space-y-5 border-t border-slate-800/80 pt-6">
            <div className="rounded-xl border border-slate-800/90 bg-[#070e1d] p-5">
              <ManualRestorationForm
                inputId="manual-gen-id-empty"
                labelText="Restore Persisted Generation by ID"
                value={manualIdInput}
                validationError={manualIdError}
                submitLabel="Load Generation"
                onChange={handleManualInputChange}
                onSubmit={handleManualRestoreSubmit}
              />
            </div>

            <RecentGenerationsPicker
              recentGenerations={telemetry?.recent_generations ?? []}
              isLoading={isTelemetryLoading}
              isError={isTelemetryError}
              onRetryTelemetry={() => refetchTelemetry()}
              onSelectGeneration={handleSelectRecentGeneration}
            />
          </div>
        </section>
      )}

      {/* 4. Zero Candidates State (no_candidates_produced) */}
      {isZeroCandidates && (
        <div className="space-y-6">
          <div
            role="status"
            className="flex items-start gap-3 rounded-xl border border-amber-500/40 bg-amber-950/30 p-5 text-xs text-amber-100"
          >
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-400" aria-hidden="true" />
            <div className="space-y-1.5">
              <h2 className="text-sm font-semibold text-amber-200">
                Generation Output Contains Zero Candidates
              </h2>
              <p className="leading-relaxed text-amber-100/90">
                The multi-model baseline generation run completed for target structure{' '}
                <code className="rounded bg-amber-950/70 px-1.5 py-0.5 font-mono text-amber-200">
                  {parsed.data?.structureId || restoredGen?.structure_id || 'Unavailable'}
                </code>
                , but produced zero valid candidate sequences (overall status:{' '}
                <code className="font-mono text-amber-200">
                  {restoredGen?.overall_status || 'no_candidates_produced'}
                </code>
                ).
              </p>
              <p className="text-[11px] text-amber-200/80">
                This can occur when all compatible model adapters fail or reject outputs, or when input backbone coordinates are incompatible.
              </p>
            </div>
          </div>

          <section
            aria-labelledby="zero-candidates-context-heading"
            className="rounded-xl border border-slate-800/90 bg-[#0b1426]/95 p-6 shadow-lg shadow-slate-950/35 space-y-5"
          >
            <div className="border-b border-slate-800/80 pb-4">
              <h3 id="zero-candidates-context-heading" className="text-sm font-semibold text-white">
                Generation Run Metadata
              </h3>
              <dl className="mt-3 grid grid-cols-1 gap-3 text-xs sm:grid-cols-3">
                <div>
                  <dt className="text-[11px] text-slate-400">Generation ID</dt>
                  <dd className="mt-1 font-mono text-cyan-200">
                    {parsed.data?.generationId || restoredGen?.generation_id || 'N/A'}
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] text-slate-400">Target Structure ID</dt>
                  <dd className="mt-1 font-mono text-white">
                    {parsed.data?.structureId || restoredGen?.structure_id || 'N/A'}
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] text-slate-400">Target Sequence</dt>
                  <dd className="mt-1 font-mono text-slate-300">
                    {(parsed.data?.targetSequence || restoredGen?.target_sequence || '').trim()
                      ? `${(parsed.data?.targetSequence || restoredGen?.target_sequence || '').length} AA`
                      : 'Unavailable in persisted snapshot'}
                  </dd>
                </div>
              </dl>
            </div>

            <div className="flex flex-col items-center gap-4 py-2 text-center">
              <p className="max-w-md text-xs leading-relaxed text-slate-300">
                No candidate sequences are available for inspection or downstream property profiling. Return to Structure Intake or Sequence Generation to configure a new baseline run.
              </p>
              <Link
                to="/generation"
                className="inline-flex min-h-[40px] items-center gap-2 rounded-lg bg-gradient-to-r from-cyan-500 to-teal-500 px-5 py-2 text-xs font-semibold text-slate-950 shadow-sm shadow-cyan-950/40 transition-all hover:from-cyan-400 hover:to-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Return to Sequence Generation</span>
              </Link>
            </div>
          </section>
        </div>
      )}

      {/* 5. Valid Generation Cohort with Candidates */}
      {activeData && (
        <div className="space-y-6">
          <GenerationContextPanel
            structureId={activeData.structureId}
            targetSequence={activeData.targetSequence}
            candidatesCount={activeData.candidates.length}
            generationId={activeData.generationId}
            selectedChain={matchedRestoredGen?.selected_chain}
            overallStatus={matchedRestoredGen?.overall_status}
          />

          {/* Scientific Provenance & Native Score Semantics Notice */}
          <div
            role="note"
            className="flex items-start gap-3 rounded-xl border border-cyan-500/25 bg-[#070e1d] px-4 py-3.5 text-xs text-slate-300"
          >
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-cyan-400" aria-hidden="true" />
            <div className="space-y-1">
              <p className="font-semibold text-white">
                Candidate Deduplication & Unmerged Native Model Scores
              </p>
              <p className="leading-relaxed text-slate-300">
                Identical sequences are merged by SHA-256 while preserving full per-generator provenance. Native model metrics remain strictly separate across incompatible scales: ProteinSolver (<code className="font-mono text-cyan-200">pseudo_perplexity</code>, <code className="font-mono text-cyan-200">mean_log_prob</code>), ProteinMPNN (<code className="font-mono text-teal-200">nll_score</code>, <code className="font-mono text-teal-200">sequence_recovery</code>), and ESM-IF1 (<code className="font-mono text-indigo-200">ll_fullseq</code>, <code className="font-mono text-indigo-200">ll_withcoord</code>, <code className="font-mono text-indigo-200">perplexity</code>).
              </p>
            </div>
          </div>

          {/* Focused Candidate Panel (?candidate_id=...) */}
          {focusedCandidate && (
            <FocusedCandidatePanel
              candidate={focusedCandidate}
              onClearSelection={() => {
                const next = new URLSearchParams(searchParams);
                next.delete('candidate_id');
                setSearchParams(next, { replace: true });
              }}
            />
          )}

          {/* Invalid or Not-Found Candidate Alert */}
          {candidateIdParam && activeData && !focusedCandidate && !isRestoring && (
            <div
              role="alert"
              className="flex items-start gap-3 rounded-xl border border-amber-500/40 bg-amber-950/30 px-4 py-3.5 text-xs text-amber-100"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" aria-hidden="true" />
              <div className="space-y-0.5">
                <p className="font-semibold text-amber-200">Candidate Not Found</p>
                <p className="text-amber-100/90">
                  Candidate <code className="font-mono text-amber-200">{candidateIdParam}</code> was not found in generation cohort{' '}
                  <code className="font-mono text-amber-200">{activeData.generationId || 'current session'}</code>. Displaying the full candidate collection below.
                </p>
              </div>
            </div>
          )}

          {/* Reused Stage 2D-4 CandidateExplorerCard (untouched shared component) */}
          <CandidateExplorerCard
            candidates={activeData.candidates}
            targetSequence={activeData.targetSequence}
          />

          {/* Downstream Workflow Handoff Bar */}
          <section
            aria-labelledby="candidates-downstream-heading"
            className="flex flex-col gap-4 rounded-xl border border-teal-500/35 bg-gradient-to-r from-[#0b1426] via-[#071526] to-[#081c2b] p-5 lg:flex-row lg:items-center lg:justify-between sm:p-6"
          >
            <div className="min-w-0">
              <h2 id="candidates-downstream-heading" className="text-sm font-bold text-white sm:text-base">
                Candidate Exploration Ready ({activeData.candidates.length} Unique Candidate
                {activeData.candidates.length === 1 ? '' : 's'})
              </h2>
              <p className="mt-0.5 text-xs text-slate-300">
                Carry this cohort into biophysical property prediction (NetSolP solubility, TmProt thermostability) or review multi-objective Pareto rankings.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2.5 lg:justify-end">
              {returnToRankingUrl && (
                <Link
                  to={returnToRankingUrl}
                  className="inline-flex min-h-[40px] items-center gap-1.5 rounded-lg border border-indigo-400/40 bg-indigo-500/15 px-3.5 py-2 text-xs font-semibold text-indigo-200 transition-colors hover:bg-indigo-500/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  <TrendingUp className="h-3.5 w-3.5 text-indigo-300" aria-hidden="true" />
                  <span>Return to Ranking</span>
                </Link>
              )}

              {rankingShortcutUrl && (
                <Link
                  to={rankingShortcutUrl}
                  className="inline-flex min-h-[40px] items-center gap-1.5 rounded-lg border border-slate-700/80 bg-[#0b1426] px-3.5 py-2 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  <TrendingUp className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                  <span>Pareto Ranking</span>
                </Link>
              )}

              <Link
                to={
                  activeData.generationId
                    ? `/properties?generation_id=${encodeURIComponent(activeData.generationId)}`
                    : '/properties'
                }
                state={{
                  candidates: activeData.candidates,
                  structureId: activeData.structureId,
                  targetSequence: activeData.targetSequence,
                  generationId: activeData.generationId,
                }}
                className="inline-flex min-h-[40px] items-center gap-2 rounded-lg bg-gradient-to-r from-cyan-500 to-teal-500 px-4 py-2 text-xs font-semibold text-slate-950 shadow-sm shadow-cyan-950/40 transition-all hover:from-cyan-400 hover:to-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Proceed to Evaluation & Properties</span>
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>

              <Link
                to="/generation"
                className="inline-flex min-h-[40px] items-center gap-1.5 rounded-lg border border-slate-700/80 bg-[#0b1426] px-3.5 py-2 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                <span>New Generation Run</span>
              </Link>
            </div>
          </section>
        </div>
      )}
    </PageContainer>
  );
};

export default CandidatesPage;
