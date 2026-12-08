import React, { useEffect, useMemo, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery } from '@tanstack/react-query';
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  BarChart3,
  Binary,
  Box,
  Boxes,
  CheckCircle2,
  Compass,
  Cpu,
  Database,
  Dna,
  FlaskConical,
  Info,
  Layers,
  Loader2,
  RefreshCw,
  Search,
  Sparkles,
} from 'lucide-react';
import PageContainer from '@/components/layout/PageContainer';
import { RecentGenerationsPicker } from '@/features/candidates';
import {
  CandidateLeaderboardCard,
  ColabExportCard,
  ColabImportCard,
  StructuralEvaluationCard,
} from '@/features/structural';
import { getGeneration, getTelemetrySummary } from '@/services/apiServices';
import { getDefaultProfileId, getProfileById } from '@/config/rankingProfiles';
import type {
  BaselineGenerationResponse,
  CandidateRecord,
  GenerationStructuralEvaluationResponse,
} from '@/types/api';

/**
 * Builds destination URL for structural downstream/peer navigation while preserving
 * generation_id and forwarding valid active ranking profile_id to /ranking.
 */
export function buildStructuralContextUrl(
  basePath: '/properties' | '/candidates' | '/ranking',
  generationId: string | undefined,
  selectedProfileId?: string
): string {
  const params = new URLSearchParams();
  if (generationId && generationId.trim()) {
    params.set('generation_id', generationId.trim());
  }
  if (basePath === '/ranking' && selectedProfileId && getProfileById(selectedProfileId)) {
    params.set('profile_id', selectedProfileId);
  }
  const qs = params.toString();
  return qs ? `${basePath}?${qs}` : basePath;
}

export interface StructuralNavigationState {
  candidates: CandidateRecord[];
  generationId?: string;
  structureId?: string;
  targetSequence?: string;
}

type NavigationValidationResult =
  | {
      status: 'valid';
      data: {
        candidates: CandidateRecord[];
        generationId: string;
        structureId?: string;
        targetSequence?: string;
      };
    }
  | {
      status: 'missing_generation_id';
      data: {
        candidates: CandidateRecord[];
        structureId?: string;
        targetSequence?: string;
      };
    }
  | {
      status: 'zero_candidates';
      data?: {
        generationId?: string;
        structureId?: string;
        targetSequence?: string;
      };
    }
  | { status: 'malformed_candidates' }
  | { status: 'missing_state' };

function isValidCandidateRecord(item: unknown): item is CandidateRecord {
  if (!item || typeof item !== 'object') {
    return false;
  }
  const c = item as Record<string, unknown>;

  if (typeof c.candidate_id !== 'string' || c.candidate_id.trim() === '') {
    return false;
  }
  if (typeof c.sequence !== 'string' || c.sequence.trim() === '') {
    return false;
  }
  if (
    typeof c.sequence_length !== 'number' ||
    !Number.isInteger(c.sequence_length) ||
    c.sequence_length < 0
  ) {
    return false;
  }
  if (!Array.isArray(c.source_models) || !c.source_models.every((m) => typeof m === 'string')) {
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
  if (!c.model_scores || typeof c.model_scores !== 'object' || Array.isArray(c.model_scores)) {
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

function parseNavigationState(state: unknown): NavigationValidationResult {
  if (!state || typeof state !== 'object') {
    return { status: 'missing_state' };
  }

  const s = state as Record<string, unknown>;

  if (!('candidates' in s) || !Array.isArray(s.candidates)) {
    return { status: 'missing_state' };
  }

  const generationId =
    typeof s.generationId === 'string' && s.generationId.trim().length > 0
      ? s.generationId.trim()
      : undefined;
  const structureId =
    typeof s.structureId === 'string' && s.structureId.trim().length > 0
      ? s.structureId.trim()
      : undefined;
  const targetSequence =
    typeof s.targetSequence === 'string' && s.targetSequence.trim().length > 0
      ? s.targetSequence.trim()
      : undefined;

  if (s.candidates.length === 0) {
    return {
      status: 'zero_candidates',
      data: { generationId, structureId, targetSequence },
    };
  }

  const validCandidates: CandidateRecord[] = [];
  for (const c of s.candidates) {
    if (isValidCandidateRecord(c)) {
      validCandidates.push(c);
    } else {
      return { status: 'malformed_candidates' };
    }
  }

  if (!generationId) {
    return {
      status: 'missing_generation_id',
      data: {
        candidates: validCandidates,
        structureId,
        targetSequence,
      },
    };
  }

  return {
    status: 'valid',
    data: {
      candidates: validCandidates,
      generationId,
      structureId,
      targetSequence,
    },
  };
}

function validateRestoredGenerationShape(
  data: unknown,
  requestedId: string
): BaselineGenerationResponse {
  if (!data || typeof data !== 'object') {
    throw new Error('Malformed generation response: expected an object.');
  }

  const res = data as Record<string, unknown>;

  if (typeof res.generation_id !== 'string' || res.generation_id.trim() === '') {
    throw new Error("Generation response is missing a valid 'generation_id'.");
  }

  const cleanRequested = requestedId.trim();
  if (res.generation_id.trim() !== cleanRequested) {
    throw new Error(
      `Returned generation_id '${res.generation_id}' does not match requested '${cleanRequested}'.`
    );
  }

  if (typeof res.structure_id !== 'string' || res.structure_id.trim() === '') {
    throw new Error("Generation response is missing a valid 'structure_id'.");
  }

  if (!Array.isArray(res.candidates)) {
    throw new Error("Generation response is missing a 'candidates' array.");
  }

  for (let i = 0; i < res.candidates.length; i++) {
    if (!isValidCandidateRecord(res.candidates[i])) {
      throw new Error(
        `Candidate record at index ${i} failed validation against CandidateRecord schema.`
      );
    }
  }

  return data as BaselineGenerationResponse;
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

export const StructuralEvaluationPage: React.FC = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const genIdParam = searchParams.get('generation_id')?.trim() || '';
  const profileIdParam = searchParams.get('profile_id')?.trim() || '';

  const [selectedRankingProfileId, setSelectedRankingProfileId] = useState<string>(() =>
    profileIdParam && getProfileById(profileIdParam) ? profileIdParam : getDefaultProfileId()
  );

  useEffect(() => {
    if (profileIdParam && getProfileById(profileIdParam)) {
      setSelectedRankingProfileId(profileIdParam);
    }
  }, [profileIdParam]);

  const parsed = useMemo(() => parseNavigationState(location.state), [location.state]);

  // Synchronize URL search parameter if cohort arrives via router state
  useEffect(() => {
    if (parsed.status === 'valid' && parsed.data.generationId) {
      if (genIdParam !== parsed.data.generationId) {
        setSearchParams({ generation_id: parsed.data.generationId }, { replace: true });
      }
    }
  }, [parsed, genIdParam, setSearchParams]);

  // Restore generation cohort from backend when URL ?generation_id= is provided
  const {
    data: restoredGen,
    isLoading: isRestoringQuery,
    isFetching: isFetchingGeneration,
    isError: isRestoreError,
    error: restoreError,
    refetch: refetchRestoredGen,
  } = useQuery<BaselineGenerationResponse, Error>({
    queryKey: ['generation', genIdParam],
    queryFn: async () => {
      const data = await getGeneration(genIdParam);
      return validateRestoredGenerationShape(data, genIdParam);
    },
    enabled: parsed.status !== 'valid' && Boolean(genIdParam),
    staleTime: 5 * 60 * 1000,
    retry: false,
  });

  // Recent persisted generations via shared telemetry query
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

  // Unified resolution: valid state -> restored backend cohort (handles zero-candidate safely) -> parsed fallback
  const effectiveParsed = useMemo<NavigationValidationResult>(() => {
    if (parsed.status === 'valid') {
      return parsed;
    }
    if (restoredGen) {
      if (!restoredGen.candidates || restoredGen.candidates.length === 0) {
        return {
          status: 'zero_candidates',
          data: {
            generationId: restoredGen.generation_id,
            structureId: restoredGen.structure_id,
            targetSequence: restoredGen.target_sequence || undefined,
          },
        };
      }
      return {
        status: 'valid',
        data: {
          candidates: restoredGen.candidates,
          generationId: restoredGen.generation_id,
          structureId: restoredGen.structure_id,
          targetSequence: restoredGen.target_sequence || undefined,
        },
      };
    }
    return parsed;
  }, [parsed, restoredGen]);

  const [structuralResult, setStructuralResult] =
    useState<GenerationStructuralEvaluationResponse | null>(null);

  // Manual cohort loader state
  const [restoreId, setRestoreId] = useState<string>('');
  const [manualValidationError, setManualValidationError] = useState<string | null>(null);
  const [restoreSuccess, setRestoreSuccess] = useState<string | null>(null);

  const activeGenerationId =
    effectiveParsed.status === 'valid'
      ? effectiveParsed.data.generationId
      : effectiveParsed.status === 'zero_candidates'
      ? effectiveParsed.data?.generationId
      : undefined;

  useEffect(() => {
    setStructuralResult(null);
  }, [activeGenerationId]);

  const restoreMutation = useMutation<BaselineGenerationResponse, Error, string>({
    mutationFn: async (id: string) => {
      setRestoreSuccess(null);
      const cleanId = id.trim();
      if (!cleanId) {
        throw new Error('Enter a valid Generation ID before loading.');
      }
      const data = await getGeneration(cleanId);
      return validateRestoredGenerationShape(data, cleanId);
    },
    onSuccess: (data) => {
      setManualValidationError(null);
      setRestoreSuccess(
        `Retrieved generation ${data.generation_id} (${data.candidates.length} candidate${
          data.candidates.length === 1 ? '' : 's'
        }).`
      );
      const currentPath = location.pathname.startsWith('/structural-evaluation')
        ? '/structural-evaluation'
        : '/structural';
      navigate(`${currentPath}?generation_id=${encodeURIComponent(data.generation_id)}`, {
        replace: true,
        state: {
          candidates: data.candidates,
          generationId: data.generation_id,
          structureId: data.structure_id,
          targetSequence: data.target_sequence,
          restored: true,
        },
      });
    },
  });

  const handleRestoreSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const cleanId = restoreId.trim();
    if (!cleanId) {
      setManualValidationError('Enter a valid Generation ID before loading.');
      return;
    }
    if (restoreMutation.isPending) return;
    setManualValidationError(null);
    setSearchParams({ generation_id: cleanId });
    restoreMutation.mutate(cleanId);
  };

  const handleSelectRecentGeneration = (genId: string) => {
    setManualValidationError(null);
    setRestoreSuccess(null);
    setSearchParams({ generation_id: genId });
  };

  const buildNavigationPayload = () => {
    if (effectiveParsed.status === 'valid') {
      return {
        candidates: effectiveParsed.data.candidates,
        generationId: effectiveParsed.data.generationId,
        structureId: effectiveParsed.data.structureId,
        targetSequence: effectiveParsed.data.targetSequence,
      };
    }
    return location.state;
  };

  const navigateWithContext = (basePath: '/properties' | '/candidates' | '/ranking') => {
    const targetUrl = buildStructuralContextUrl(
      basePath,
      activeGenerationId,
      selectedRankingProfileId
    );
    navigate(targetUrl, { state: buildNavigationPayload() });
  };

  const isRestoring =
    Boolean(genIdParam) &&
    effectiveParsed.status !== 'valid' &&
    effectiveParsed.status !== 'zero_candidates' &&
    (isRestoringQuery || isFetchingGeneration);

  const showRestoreError =
    Boolean(genIdParam) &&
    effectiveParsed.status !== 'valid' &&
    effectiveParsed.status !== 'zero_candidates' &&
    isRestoreError &&
    !isFetchingGeneration;

  const renderManualRestoreSection = () => (
    <div className="space-y-6">
      <form
        onSubmit={handleRestoreSubmit}
        noValidate
        className="rounded-xl border border-slate-800 bg-[#070e1d] p-4 space-y-3"
      >
        <div className="flex items-center gap-2">
          <Database className="h-4 w-4 text-cyan-400" aria-hidden="true" />
          <label
            htmlFor="struct-restore-gen-id"
            className="text-xs font-semibold uppercase tracking-wider text-slate-200"
          >
            Load Existing Generation Cohort
          </label>
        </div>
        <p className="text-xs leading-relaxed text-slate-400">
          Enter a persisted Generation ID to export FASTA bundles, import ESMFold Colab ZIP
          archives, or restore Kabsch superposition metrics.
        </p>

        <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center">
          <div className="relative flex-1">
            <Search
              className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"
              aria-hidden="true"
            />
            <input
              id="struct-restore-gen-id"
              type="text"
              value={restoreId}
              onChange={(e) => {
                setRestoreId(e.target.value);
                if (manualValidationError) setManualValidationError(null);
                if (restoreMutation.isError) restoreMutation.reset();
              }}
              placeholder="Enter generation ID (e.g. gen_xxxxxxxx)"
              disabled={restoreMutation.isPending}
              aria-invalid={Boolean(manualValidationError)}
              aria-describedby={manualValidationError ? 'struct-restore-error' : undefined}
              className="w-full rounded-lg border border-slate-700 bg-[#040914] py-2.5 pl-9 pr-3 font-mono text-xs text-slate-100 placeholder:text-slate-500 focus:border-cyan-400 focus:outline-none focus:ring-2 focus:ring-cyan-400/40 disabled:opacity-50"
            />
          </div>
          <button
            type="submit"
            disabled={restoreMutation.isPending}
            className="inline-flex min-h-[38px] shrink-0 items-center justify-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-600/85 px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-cyan-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 disabled:opacity-50"
          >
            {restoreMutation.isPending ? (
              <>
                <Loader2
                  className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none"
                  aria-hidden="true"
                />
                <span>Loading Cohort...</span>
              </>
            ) : (
              <>
                <Database className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Load Cohort</span>
              </>
            )}
          </button>
        </div>

        {manualValidationError && (
          <p id="struct-restore-error" role="alert" className="text-xs font-medium text-rose-300">
            {manualValidationError}
          </p>
        )}

        {restoreMutation.isError && (
          <div
            role="alert"
            className="flex items-start gap-2 rounded-lg border border-rose-500/40 bg-rose-950/30 p-3 text-xs text-rose-100"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />
            <span>
              {getErrorMessage(
                restoreMutation.error,
                'Failed to retrieve generation cohort from the backend.'
              )}
            </span>
          </div>
        )}

        {restoreSuccess && (
          <div
            role="status"
            aria-live="polite"
            className="flex items-center gap-2 rounded-lg border border-emerald-500/35 bg-emerald-950/25 p-3 text-xs text-emerald-200"
          >
            <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-400" aria-hidden="true" />
            <span>{restoreSuccess}</span>
          </div>
        )}
      </form>

      <RecentGenerationsPicker
        recentGenerations={telemetry?.recent_generations ?? []}
        isLoading={isTelemetryLoading}
        isError={isTelemetryError}
        onRetryTelemetry={() => refetchTelemetry()}
        onSelectGeneration={handleSelectRecentGeneration}
      />
    </div>
  );

  const headerActions =
    effectiveParsed.status === 'valid' ? (
      <div className="flex flex-wrap items-center gap-2">
        <button
          type="button"
          onClick={() => navigateWithContext('/properties')}
          className="inline-flex min-h-[34px] items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900/90 px-3 py-1.5 text-xs font-semibold text-slate-200 transition-colors hover:border-slate-500 hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
        >
          <ArrowLeft className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
          <span>Property Analysis</span>
        </button>

        <button
          type="button"
          onClick={() => navigateWithContext('/candidates')}
          className="inline-flex min-h-[34px] items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900/90 px-3 py-1.5 text-xs font-semibold text-slate-200 transition-colors hover:border-slate-500 hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
        >
          <Layers className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
          <span>Candidate Explorer</span>
        </button>

        <button
          type="button"
          onClick={() => navigateWithContext('/ranking')}
          className="inline-flex min-h-[34px] items-center gap-1.5 rounded-lg border border-teal-400/40 bg-gradient-to-r from-cyan-600 to-teal-600 px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm transition-all hover:from-cyan-500 hover:to-teal-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
        >
          <BarChart3 className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Pareto Ranking</span>
          <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
        </button>
      </div>
    ) : undefined;

  return (
    <PageContainer
      surface="dark"
      className="max-w-[1600px] space-y-6"
      title="Structural Evaluation & Superposition"
      description="Export candidate sequences for external Google Colab ESMFold prediction, import predicted PDB coordinates, and evaluate computational Cα RMSD and fixed-alignment TM-like similarity against a reference backbone."
      badge={
        <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan-500/30 bg-cyan-950/40 px-2.5 py-0.5 text-[11px] font-semibold uppercase tracking-wider text-cyan-300">
          <Box className="h-3 w-3" aria-hidden="true" />
          3D Fold &amp; Superposition Workspace
        </span>
      }
      actions={headerActions}
    >
      {/* Loading / Restoration Spinner */}
      {isRestoring && (
        <section
          role="status"
          aria-live="polite"
          className="rounded-xl border border-slate-800 bg-[#0b1426] p-8 text-center shadow-lg"
        >
          <Loader2
            className="mx-auto mb-3 h-7 w-7 animate-spin text-cyan-400 motion-reduce:animate-none"
            aria-hidden="true"
          />
          <p className="text-sm font-semibold text-white">Restoring generation cohort...</p>
          <p className="mt-1 font-mono text-xs text-slate-400">{genIdParam}</p>
        </section>
      )}

      {/* Restoration Error */}
      {showRestoreError && (
        <div className="space-y-6">
          <section
            role="alert"
            className="rounded-xl border border-rose-500/35 bg-rose-950/20 p-6 shadow-lg"
          >
            <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
              <div className="flex items-start gap-3">
                <AlertCircle className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" aria-hidden="true" />
                <div>
                  <h2 className="text-base font-semibold text-white">
                    Unable to Load Generation Cohort
                  </h2>
                  <p className="mt-1 text-sm text-rose-200/90">
                    {getErrorMessage(
                      restoreError,
                      `Failed to retrieve cohort "${genIdParam}" from the backend.`
                    )}
                  </p>
                  <p className="mt-2 font-mono text-xs text-rose-300/75">
                    Requested ID: {genIdParam}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => refetchRestoredGen()}
                className="inline-flex min-h-[36px] shrink-0 items-center gap-1.5 rounded-lg border border-rose-400/40 bg-rose-500/20 px-3.5 py-2 text-xs font-semibold text-rose-100 hover:bg-rose-500/30 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400"
              >
                <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Retry Cohort Load</span>
              </button>
            </div>
          </section>

          {renderManualRestoreSection()}
        </div>
      )}

      {/* Empty / Missing State */}
      {!isRestoring && !showRestoreError && effectiveParsed.status === 'missing_state' && (
        <div className="space-y-6">
          <section className="rounded-xl border border-slate-800 bg-[#0b1426] p-6 shadow-lg sm:p-8 space-y-5">
            <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
              <div className="max-w-2xl space-y-2">
                <span className="inline-flex items-center gap-1.5 rounded-full border border-slate-700 bg-slate-900 px-3 py-1 text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                  <Compass className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                  Cohort Selection Required
                </span>
                <h2 className="text-xl font-bold text-white">No Generation Cohort Selected</h2>
                <p className="text-sm leading-relaxed text-slate-300">
                  Select a recent generation cohort below, enter a persisted Generation ID, or
                  complete Sequence Generation and Property Analysis first to prepare ESMFold Colab
                  batches and evaluate structural superposition.
                </p>
              </div>

              <div className="flex flex-wrap gap-2.5">
                <Link
                  to="/generation"
                  className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg border border-cyan-500/35 bg-cyan-950/35 px-3.5 py-2 text-xs font-semibold text-cyan-200 hover:bg-cyan-950/60 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  <FlaskConical className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Sequence Generation</span>
                </Link>
                <Link
                  to="/candidates"
                  className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  <span>Candidate Explorer</span>
                </Link>
                <Link
                  to="/ranking"
                  className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  <span>Pareto Ranking</span>
                </Link>
              </div>
            </div>

            {renderManualRestoreSection()}
          </section>
        </div>
      )}

      {/* Zero Candidates State */}
      {!isRestoring && effectiveParsed.status === 'zero_candidates' && (
        <section className="rounded-xl border border-amber-500/35 bg-[#0b1426] p-6 shadow-lg sm:p-8 space-y-4">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
            <div className="flex items-start gap-3">
              <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-400" aria-hidden="true" />
              <div>
                <h2 className="text-lg font-bold text-white">Candidate Collection Is Empty</h2>
                <p className="mt-1 text-sm text-slate-300">
                  {activeGenerationId ? (
                    <>
                      Cohort <code className="font-mono text-cyan-200">{activeGenerationId}</code>{' '}
                      contains 0 candidate sequences. ESMFold export and superposition cannot run
                      without candidates.
                    </>
                  ) : (
                    'The supplied navigation context contains 0 candidate sequences.'
                  )}
                </p>
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => navigateWithContext('/candidates')}
                className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-semibold text-slate-200 hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Candidate Explorer</span>
              </button>
              <Link
                to="/generation"
                className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-600/85 px-3.5 py-2 text-xs font-semibold text-white hover:bg-cyan-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
              >
                <span>Generate Candidates</span>
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </Link>
            </div>
          </div>
        </section>
      )}

      {/* Malformed Candidates State */}
      {!isRestoring && effectiveParsed.status === 'malformed_candidates' && (
        <section
          role="alert"
          className="rounded-xl border border-rose-500/35 bg-rose-950/20 p-6 shadow-lg space-y-4"
        >
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-rose-400" aria-hidden="true" />
            <div>
              <h2 className="text-base font-bold text-white">Malformed Candidate Records</h2>
              <p className="mt-1 text-xs text-rose-200/90">
                Received candidate payloads missing required schema fields (such as candidate_id or
                sequence). Return to Sequence Generation or load another persisted cohort below.
              </p>
            </div>
          </div>
          {renderManualRestoreSection()}
        </section>
      )}

      {/* Missing Generation ID State */}
      {!isRestoring && effectiveParsed.status === 'missing_generation_id' && (
        <section className="rounded-xl border border-amber-500/35 bg-[#0b1426] p-6 shadow-lg space-y-5">
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-amber-400" aria-hidden="true" />
            <div>
              <h2 className="text-base font-bold text-white">
                Active Generation ID Required for Structural Evaluation
              </h2>
              <p className="mt-1 text-xs text-slate-300">
                Received {effectiveParsed.data.candidates.length} candidates, but no Generation ID
                was included. A persisted Generation ID is needed to anchor Colab ZIP manifests and
                Kabsch evaluation records.
              </p>
            </div>
          </div>
          {renderManualRestoreSection()}
        </section>
      )}

      {/* Active Valid Cohort Workspace */}
      {effectiveParsed.status === 'valid' && (
        <div className="space-y-6">
          {/* Restored Notification */}
          {((location.state as { restored?: boolean } | null)?.restored ||
            (Boolean(genIdParam) && parsed.status !== 'valid')) && (
            <div
              role="status"
              aria-live="polite"
              className="flex items-start gap-2.5 rounded-xl border border-emerald-500/35 bg-emerald-950/20 px-4 py-3 text-xs text-emerald-100"
            >
              <CheckCircle2
                className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400"
                aria-hidden="true"
              />
              <span>
                Restored generation cohort{' '}
                <code className="font-mono font-semibold text-white">
                  {effectiveParsed.data.generationId}
                </code>{' '}
                ({effectiveParsed.data.candidates.length} candidate
                {effectiveParsed.data.candidates.length === 1 ? '' : 's'} for target{' '}
                <code className="font-mono text-cyan-200">
                  {effectiveParsed.data.structureId || 'Custom'}
                </code>
                ).
              </span>
            </div>
          )}

          {/* Context Overview Tiles */}
          <section
            aria-label="Structural cohort overview"
            className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4"
          >
            <div className="flex items-center justify-between rounded-xl border border-slate-800 bg-[#0b1426] p-4 shadow-lg">
              <div className="min-w-0">
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Generation Cohort
                </span>
                <p
                  className="mt-1 truncate font-mono text-sm font-semibold text-cyan-300"
                  title={effectiveParsed.data.generationId}
                >
                  {effectiveParsed.data.generationId}
                </p>
                <span className="mt-0.5 block text-[11px] text-slate-400">
                  Target: {effectiveParsed.data.structureId || 'Custom PDB'}
                </span>
              </div>
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-cyan-500/30 bg-cyan-950/40 text-cyan-300">
                <Database className="h-5 w-5" aria-hidden="true" />
              </div>
            </div>

            <div className="flex items-center justify-between rounded-xl border border-slate-800 bg-[#0b1426] p-4 shadow-lg">
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Candidate Sequences
                </span>
                <p className="mt-1 font-mono text-xl font-bold text-white">
                  {effectiveParsed.data.candidates.length}
                </p>
                <span className="mt-0.5 flex items-center gap-1 text-[11px] text-emerald-300">
                  <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                  Cohort Validated
                </span>
              </div>
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-teal-500/30 bg-teal-950/40 text-teal-300">
                <Dna className="h-5 w-5" aria-hidden="true" />
              </div>
            </div>

            <div className="flex items-center justify-between rounded-xl border border-slate-800 bg-[#0b1426] p-4 shadow-lg">
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Reference Backbone
                </span>
                <p className="mt-1 font-mono text-xl font-bold text-white">
                  {effectiveParsed.data.targetSequence
                    ? `${effectiveParsed.data.targetSequence.length} AA`
                    : 'Server PDB'}
                </p>
                <span className="mt-0.5 block text-[11px] text-slate-400">
                  Target Coordinate Space
                </span>
              </div>
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-amber-500/30 bg-amber-950/35 text-amber-300">
                <Compass className="h-5 w-5" aria-hidden="true" />
              </div>
            </div>

            <div className="flex items-center justify-between rounded-xl border border-slate-800 bg-[#0b1426] p-4 shadow-lg">
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Evaluation Stack
                </span>
                <p className="mt-1 text-sm font-bold text-white">ESMFold + Kabsch</p>
                <span className="mt-0.5 flex items-center gap-1 text-[11px] text-cyan-300">
                  <Sparkles className="h-3 w-3" aria-hidden="true" />
                  pLDDT · RMSD · TM-like
                </span>
              </div>
              <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-cyan-500/30 bg-cyan-950/40 text-cyan-300">
                <Cpu className="h-5 w-5" aria-hidden="true" />
              </div>
            </div>
          </section>

          {/* Clear 3-Step Structural Workflow Strip */}
          <nav
            aria-label="Three-step structural evaluation workflow"
            className="grid grid-cols-1 gap-3 rounded-xl border border-slate-800 bg-[#0b1426] p-4 shadow-lg md:grid-cols-3"
          >
            <div className="flex items-start gap-3 rounded-lg border border-slate-800 bg-[#070e1d] p-3">
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-cyan-500/40 bg-cyan-950/50 font-mono text-xs font-bold text-cyan-200">
                1
              </span>
              <div>
                <p className="text-xs font-semibold text-white">Export Candidate Sequences</p>
                <p className="mt-0.5 text-[11px] text-slate-400">
                  Compile FASTA &amp; SHA-256 manifest ZIP for external Google Colab GPU folding.
                </p>
              </div>
            </div>

            <div className="flex items-start gap-3 rounded-lg border border-slate-800 bg-[#070e1d] p-3">
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-teal-500/40 bg-teal-950/50 font-mono text-xs font-bold text-teal-200">
                2
              </span>
              <div>
                <p className="text-xs font-semibold text-white">Import ESMFold Predictions</p>
                <p className="mt-0.5 text-[11px] text-slate-400">
                  Upload Colab PDB results ZIP to verify concordance and extract mean pLDDT [0–100].
                </p>
              </div>
            </div>

            <div className="flex items-start gap-3 rounded-lg border border-slate-800 bg-[#070e1d] p-3">
              <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-emerald-500/40 bg-emerald-950/50 font-mono text-xs font-bold text-emerald-200">
                3
              </span>
              <div>
                <p className="text-xs font-semibold text-white">Evaluate Structural Similarity</p>
                <p className="mt-0.5 text-[11px] text-slate-400">
                  Execute rigid-body Kabsch Cα alignment to obtain RMSD (Å), TM-like score, and
                  coverage.
                </p>
              </div>
            </div>
          </nav>

          {/* Three Main Feature Cards + Leaderboard */}
          <div className="space-y-6">
            <ColabExportCard
              generationId={effectiveParsed.data.generationId}
              candidatesCount={effectiveParsed.data.candidates.length}
              structureId={effectiveParsed.data.structureId}
              targetSequence={effectiveParsed.data.targetSequence}
            />

            <ColabImportCard generationId={effectiveParsed.data.generationId} />

            <StructuralEvaluationCard
              generationId={effectiveParsed.data.generationId}
              candidatesCount={effectiveParsed.data.candidates.length}
              onEvaluationComplete={setStructuralResult}
            />

            <CandidateLeaderboardCard
              generationId={effectiveParsed.data.generationId}
              candidates={effectiveParsed.data.candidates}
              structuralEvaluationResult={structuralResult}
              selectedProfileId={selectedRankingProfileId}
              onSelectProfile={setSelectedRankingProfileId}
            />

            {/* Methodological & Storage Architecture Card */}
            <section
              aria-labelledby="struct-method-heading"
              className="rounded-xl border border-slate-800 bg-[#0b1426] p-5 shadow-lg space-y-4"
            >
              <div className="flex items-center gap-2 text-white">
                <Info className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                <h2
                  id="struct-method-heading"
                  className="text-xs font-semibold uppercase tracking-wider text-slate-200"
                >
                  Scientific Methodology &amp; Storage Boundaries
                </h2>
              </div>

              <div className="grid grid-cols-1 gap-3 text-xs md:grid-cols-3">
                <div className="rounded-lg border border-slate-800 bg-[#070e1d] p-3.5">
                  <div className="mb-1 flex items-center gap-1.5 font-semibold text-cyan-200">
                    <Binary className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                    <span>Fixed-Alignment TM-like Score</span>
                  </div>
                  <p className="text-[11px] leading-relaxed text-slate-300">
                    Evaluates the Zhang–Skolnick formula normalized by target chain length over fixed
                    global sequence-aligned Cα pairs after single Kabsch superposition. It is not
                    standard iterative TM-align.
                  </p>
                </div>

                <div className="rounded-lg border border-slate-800 bg-[#070e1d] p-3.5">
                  <div className="mb-1 flex items-center gap-1.5 font-semibold text-teal-200">
                    <Compass className="h-3.5 w-3.5 text-teal-400" aria-hidden="true" />
                    <span>Kabsch Rigid Superposition</span>
                  </div>
                  <p className="text-[11px] leading-relaxed text-slate-300">
                    Determines proper rotation R (det=+1) and translation t minimizing squared
                    Cα distances in Ångströms. All coordinates and confidence metrics are computational
                    predictions, not experimental proof.
                  </p>
                </div>

                <div className="rounded-lg border border-slate-800 bg-[#070e1d] p-3.5">
                  <div className="mb-1 flex items-center gap-1.5 font-semibold text-emerald-200">
                    <Boxes className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                    <span>Managed PDB &amp; SQLite Storage</span>
                  </div>
                  <p className="text-[11px] leading-relaxed text-slate-300">
                    Imported PDB files persist on managed backend disk storage, while SHA-256 hashes
                    and pLDDT metadata live in SQLite (with evaluation artifact payloads optionally
                    stored as integrity-verified SQLite BLOBs).
                  </p>
                </div>
              </div>
            </section>
          </div>

          {/* Persistent Downstream Workflow Navigation */}
          <nav
            aria-label="Structural evaluation downstream workflow"
            className="flex flex-col gap-3 rounded-xl border border-slate-800 bg-[#0b1426] p-4 shadow-lg sm:flex-row sm:items-center sm:justify-between"
          >
            <p className="text-xs text-slate-300">
              Continue downstream multi-objective Pareto ranking for cohort{' '}
              <span className="font-mono font-semibold text-cyan-300">
                {effectiveParsed.data.generationId}
              </span>
            </p>
            <div className="flex flex-wrap items-center gap-2.5">
              <button
                type="button"
                onClick={() => navigateWithContext('/properties')}
                className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-semibold text-slate-200 transition-colors hover:border-slate-500 hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Property Analysis</span>
              </button>
              <button
                type="button"
                onClick={() => navigateWithContext('/candidates')}
                className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg border border-slate-700 bg-slate-900 px-3.5 py-2 text-xs font-semibold text-slate-200 transition-colors hover:border-slate-500 hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                <Layers className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Candidate Explorer</span>
              </button>
              <button
                type="button"
                onClick={() => navigateWithContext('/ranking')}
                className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg border border-teal-400/40 bg-gradient-to-r from-cyan-600 to-teal-600 px-4 py-2 text-xs font-semibold text-white shadow-sm transition-all hover:from-cyan-500 hover:to-teal-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300"
              >
                <BarChart3 className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Proceed to Pareto Ranking</span>
                <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          </nav>
        </div>
      )}
    </PageContainer>
  );
};

export default StructuralEvaluationPage;
