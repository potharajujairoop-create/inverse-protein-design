import React from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  AlertTriangle,
  CheckCircle2,
  RefreshCw,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import { useHealth } from '@/hooks/useHealth';
import {
  getGeneration,
  getGenerationStructuralEvaluation,
  getLatestRanking,
  getPropertyPredictionStatus,
  getTelemetrySummary,
  type GenerationTelemetrySummary,
} from '@/services/apiServices';
import type {
  BaselineGenerationResponse,
  BatchPropertyPredictionResponse,
  GenerationStructuralEvaluationResponse,
} from '@/types/api';
import type { ParetoRankingResponse } from '@/types/ranking';
import type { SystemHealthResponse } from '@/types/health';
import PageContainer from '@/components/layout/PageContainer';
import {
  ActiveCohortPanel,
  CohortInsightsPanel,
  DashboardKpiGrid,
  PipelineStageGrid,
  RecentCohortsTable,
} from '@/features/dashboard';

export interface DashboardHealthPresentation {
  state: 'loading' | 'online' | 'offline';
  label: string;
}

/**
 * Resolves the Dashboard inline health pill state and label without exposing
 * "undefined", "null", or blank version strings when /health omits version.
 */
export function resolveDashboardHealthPresentation(params: {
  health?: Partial<Omit<SystemHealthResponse, 'version' | 'service'>> & {
    version?: string | null;
    service?: string | null;
  } | null;
  isLoading: boolean;
  isError: boolean;
}): DashboardHealthPresentation {
  const { health, isLoading, isError } = params;

  if (isLoading) {
    return {
      state: 'loading',
      label: 'Checking Service...',
    };
  }

  if (health && !isError) {
    const cleanService =
      typeof health.service === 'string' && health.service.trim().length > 0
        ? health.service.trim()
        : 'ProteoNova API';
    const cleanVersion =
      typeof health.version === 'string' && health.version.trim().length > 0
        ? health.version.trim()
        : null;

    return {
      state: 'online',
      label: cleanVersion ? `${cleanService} • v${cleanVersion}` : cleanService,
    };
  }

  return {
    state: 'offline',
    label: 'Service Offline',
  };
}

export const DashboardPage: React.FC = () => {
  const {
    data: health,
    isLoading: healthLoading,
    isError: healthError,
    error: healthErr,
    refetch: refetchHealth,
  } = useHealth();

  const {
    data: telemetry,
    isLoading: telemetryLoading,
    isError: telemetryError,
    refetch: refetchTelemetry,
  } = useQuery<GenerationTelemetrySummary, Error>({
    queryKey: ['platform-telemetry'],
    queryFn: getTelemetrySummary,
    refetchInterval: 15000,
  });

  const activeGeneration = telemetry?.active_generation;
  const activeGenId = activeGeneration?.generation_id;
  const activeRankingProfile = activeGeneration?.latest_ranking_profile;

  const {
    data: activeGenerationDetail,
    isLoading: genDetailLoading,
    refetch: refetchGenDetail,
  } = useQuery<BaselineGenerationResponse, Error>({
    queryKey: ['dashboard-active-generation', activeGenId],
    queryFn: () => getGeneration(activeGenId!),
    enabled: Boolean(activeGenId),
    retry: false,
  });

  const {
    data: propertyStatus,
    isLoading: propLoading,
    refetch: refetchPropStatus,
  } = useQuery<BatchPropertyPredictionResponse, Error>({
    queryKey: ['dashboard-active-property', activeGenId],
    queryFn: () => getPropertyPredictionStatus(activeGenId!),
    enabled: Boolean(activeGenId),
    retry: false,
  });

  const {
    data: structuralEval,
    isLoading: structLoading,
    refetch: refetchStructEval,
  } = useQuery<GenerationStructuralEvaluationResponse, Error>({
    queryKey: ['dashboard-active-structural', activeGenId],
    queryFn: () => getGenerationStructuralEvaluation(activeGenId!),
    enabled: Boolean(activeGenId),
    retry: false,
  });

  const {
    data: rankingData,
    isLoading: rankLoading,
    refetch: refetchRanking,
  } = useQuery<ParetoRankingResponse, Error>({
    queryKey: ['dashboard-active-ranking', activeGenId, activeRankingProfile],
    queryFn: () => getLatestRanking(activeGenId!, activeRankingProfile!),
    enabled: Boolean(activeGenId && activeRankingProfile),
    retry: false,
  });

  const handleRefresh = () => {
    refetchHealth();
    refetchTelemetry();
    if (activeGenId) {
      refetchGenDetail();
      refetchPropStatus();
      refetchStructEval();
      if (activeRankingProfile) {
        refetchRanking();
      }
    }
  };

  const isAnyLoading = healthLoading || telemetryLoading;
  const isDetailLoading = genDetailLoading || propLoading || structLoading || rankLoading;
  const isDisconnected = healthError || telemetryError;
  const healthPresentation = resolveDashboardHealthPresentation({
    health,
    isLoading: healthLoading,
    isError: healthError,
  });

  return (
    <PageContainer
      surface="dark"
      className="max-w-[1600px] space-y-7"
      title="Platform Dashboard"
      description="Computational overview, active cohort progress, structural validation telemetry, and multi-objective Pareto status."
      badge={
        <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan-500/35 bg-cyan-500/10 px-3 py-1 font-mono text-xs font-medium text-cyan-300">
          <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Computational Overview</span>
        </span>
      }
      actions={
        <div className="flex flex-wrap items-center gap-2.5">
          <div
            className={`inline-flex items-center gap-2 rounded-lg border px-3 py-2 font-mono text-xs ${
              healthPresentation.state === 'loading'
                ? 'border-amber-500/35 bg-amber-500/10 text-amber-200'
                : healthPresentation.state === 'online'
                ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-200'
                : 'border-red-500/40 bg-red-500/15 text-red-200'
            }`}
          >
            {healthPresentation.state === 'online' ? (
              <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span>{healthPresentation.label}</span>
          </div>

          <button
            type="button"
            onClick={handleRefresh}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-[#0b1426] px-4 py-2 text-xs font-medium text-slate-100 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#040914]"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-cyan-400 motion-reduce:animate-none ${
                isAnyLoading ? 'animate-spin' : ''
              }`}
              aria-hidden="true"
            />
            <span>Refresh Status</span>
          </button>
        </div>
      }
    >
      {/* Disconnected Error Banner */}
      {isDisconnected && (
        <div
          role="alert"
          className="flex flex-col gap-3 rounded-xl border border-red-500/40 bg-red-950/40 p-4 text-xs text-red-100 sm:flex-row sm:items-center sm:justify-between"
        >
          <div className="flex items-start gap-3">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" aria-hidden="true" />
            <div className="space-y-1">
              <div className="font-semibold text-red-200">Backend Service Unreachable</div>
              <p className="text-red-200/90 leading-relaxed">
                {healthErr?.message ||
                  'Could not retrieve live telemetry from the FastAPI backend service.'}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={handleRefresh}
            className="shrink-0 self-start rounded-lg border border-red-400/40 bg-red-900/50 px-3 py-1.5 text-xs font-medium text-red-100 transition-colors hover:bg-red-800/60 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 sm:self-center"
          >
            Retry Connection
          </button>
        </div>
      )}

      {/* 1. KPI Telemetry Grid */}
      <DashboardKpiGrid
        telemetry={telemetry}
        isLoading={telemetryLoading}
        isError={telemetryError}
      />

      {/* 2. Active Generation Cohort & Stage Progression */}
      <ActiveCohortPanel
        activeGeneration={activeGeneration}
        generationDetail={activeGenerationDetail}
        isLoading={telemetryLoading}
      />

      {/* 3. Active Cohort Insights + Recharts Comparison */}
      <CohortInsightsPanel
        activeGeneration={activeGeneration}
        recentGenerations={telemetry?.recent_generations ?? []}
        generationDetail={activeGenerationDetail}
        propertyStatus={propertyStatus}
        structuralEval={structuralEval}
        rankingData={rankingData}
        isDetailLoading={isDetailLoading}
      />

      {/* 4. Recent Generation Cohorts Execution History */}
      <RecentCohortsTable cohorts={telemetry?.recent_generations ?? []} />

      {/* 5. End-to-End Scientific Design Workflow Cards */}
      <PipelineStageGrid />

      {/* 6. Scientific Provenance & Integrity Summary Strip */}
      <section
        aria-label="Scientific provenance guarantees"
        className="grid grid-cols-1 gap-5 md:grid-cols-2"
      >
        <div className="rounded-xl border border-slate-800/90 bg-[#070e1d]/95 p-5 sm:p-6">
          <div className="flex items-center gap-2.5 text-sm font-semibold text-white">
            <Sparkles className="h-4 w-4 text-cyan-400" aria-hidden="true" />
            <span>Deterministic Candidate Deduplication</span>
          </div>
          <p className="mt-2.5 text-[13px] leading-relaxed text-slate-300">
            Generated sequences are deduplicated by SHA-256 with canonical identifiers (<code className="font-mono text-cyan-300">cand_&lt;hash&gt;</code>), preserving native inverse-folding scores, temperatures, and random seeds verbatim.
          </p>
        </div>

        <div className="rounded-xl border border-slate-800/90 bg-[#070e1d]/95 p-5 sm:p-6">
          <div className="flex items-center gap-2.5 text-sm font-semibold text-white">
            <ShieldCheck className="h-4 w-4 text-emerald-400" aria-hidden="true" />
            <span>Strict Provenance &amp; Mock Quarantine</span>
          </div>
          <p className="mt-2.5 text-[13px] leading-relaxed text-slate-300">
            Structural Kabsch superposition, ESMFold pLDDT scores, NetSolP/TmProt predictions, and Deb non-dominated Pareto sorting enforce strict provenance with computational quarantine (<code className="font-mono text-emerald-300">allow_mock=False</code>).
          </p>
        </div>
      </section>
    </PageContainer>
  );
};

export default DashboardPage;
