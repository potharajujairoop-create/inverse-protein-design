import React, { useState, useEffect } from 'react';
import { useSearchParams, useNavigate, Link } from 'react-router-dom';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import PageContainer from '@/components/layout/PageContainer';
import { Card, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';
import {
  TrendingUp,
  Boxes,
  ArrowRight,
  Flame,
  ListFilter,
  Loader2,
  RefreshCw,
  AlertCircle,
  Database,
} from 'lucide-react';
import { getLatestRanking, createRankingRun } from '@/services/rankingService';
import { getTelemetrySummary, type GenerationTelemetrySummary } from '@/services/apiServices';
import {
  getDefaultProfileId,
  getProfileById,
  isProfileProductionReady,
  getRankingQueryKey,
} from '@/config/rankingProfiles';
import type { ParetoRankingResponse } from '@/types/ranking';
import { RecentGenerationsPicker } from '@/features/candidates';
import {
  StaleRankingBanner,
  RankingControlsCard,
  RankingMetadataCard,
  ParetoScatterPlot,
  ParetoFrontTable,
  IneligibleCandidatesCard,
  ParetoExplanationCard,
} from '@/features/ranking';

export const RankingPage: React.FC = () => {
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const generationId = searchParams.get('generation_id')?.trim() ?? '';
  const urlProfileId = searchParams.get('profile_id')?.trim();
  const initialProfileId =
    urlProfileId && getProfileById(urlProfileId) ? urlProfileId : getDefaultProfileId();

  const [manualGenInput, setManualGenInput] = useState(generationId);
  const [genInputError, setGenInputError] = useState<string | null>(null);

  // Profile selection state (defaults to Profile A or URL param)
  const [selectedProfileId, setSelectedProfileId] = useState<string>(initialProfileId);

  // Configuration options
  const [allowMock, setAllowMock] = useState(false);
  const [requireCompleteProvenance, setRequireCompleteProvenance] = useState(true);

  // Status feedback
  const [executionSuccess, setExecutionSuccess] = useState<string | null>(null);
  const [executionError, setExecutionError] = useState<string | null>(null);

  // Synchronize manual input and profile selection with URL search params
  useEffect(() => {
    setManualGenInput(generationId);
    setGenInputError(null);
    setExecutionSuccess(null);
    setExecutionError(null);
    const profParam = searchParams.get('profile_id')?.trim();
    if (profParam && getProfileById(profParam)) {
      setSelectedProfileId(profParam);
    }
  }, [generationId, searchParams]);

  // Handle manual generation ID submission with inline empty/whitespace validation
  const handleGenerationSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const clean = manualGenInput.trim();
    if (!clean) {
      setGenInputError('Enter a non-empty Generation Run ID (e.g., gen_...) to load Pareto ranking data.');
      return;
    }
    setGenInputError(null);
    const newParams = new URLSearchParams(searchParams);
    newParams.set('generation_id', clean);
    setSearchParams(newParams);
  };

  const handleSelectRecentGeneration = (selectedGenId: string) => {
    const clean = selectedGenId.trim();
    if (!clean) return;
    setGenInputError(null);
    const newParams = new URLSearchParams(searchParams);
    newParams.set('generation_id', clean);
    if (!newParams.get('profile_id') && selectedProfileId) {
      newParams.set('profile_id', selectedProfileId);
    }
    setSearchParams(newParams);
  };

  // Telemetry for recent persisted cohorts (strictly GET - read-only)
  const {
    data: telemetry,
    isLoading: isTelemetryLoading,
    isError: isTelemetryError,
    refetch: refetchTelemetry,
  } = useQuery<GenerationTelemetrySummary>({
    queryKey: ['generation-telemetry-summary'],
    queryFn: getTelemetrySummary,
    staleTime: 60 * 1000,
    retry: 1,
  });

  // 1. Fetch Latest Ranking (Strictly GET - Never POST)
  // Query key is isolated across generation cohort AND selected profile ID
  const {
    data: rankingData,
    isLoading: isLoadingRanking,
    isFetching: isFetchingRanking,
    isError: isRankingError,
    error: rankingError,
    refetch: refetchRanking,
  } = useQuery<ParetoRankingResponse, any>({
    queryKey: getRankingQueryKey(generationId, selectedProfileId),
    queryFn: () => getLatestRanking(generationId, selectedProfileId),
    enabled: Boolean(generationId && selectedProfileId),
    staleTime: 30 * 1000,
    retry: 1,
  });

  // 2. Mutation for Explicit Ranking Execution (POST /api/ranking/cohort)
  const rankingMutation = useMutation<
    ParetoRankingResponse,
    any,
    { profileId: string; allowMock: boolean; requireCompleteProvenance: boolean }
  >({
    mutationFn: async ({ profileId, allowMock, requireCompleteProvenance }) => {
      setExecutionError(null);
      setExecutionSuccess(null);
      if (!isProfileProductionReady(profileId)) {
        throw new Error(`Ranking execution for profile "${profileId}" is disabled (in development).`);
      }
      return await createRankingRun({
        generation_id: generationId,
        profile_id: profileId,
        allow_mock: allowMock,
        require_complete_provenance: requireCompleteProvenance,
      });
    },
    onSuccess: (data) => {
      // Isolate cache update strictly to the response's generation_id and profile_id
      queryClient.setQueryData(getRankingQueryKey(data.generation_id, data.profile_id), data);

      // Only display success banner if active generation and profile in view match the mutation result
      if (data.generation_id === generationId && data.profile_id === selectedProfileId) {
        setExecutionSuccess(
          `Pareto ranking completed successfully: ${data.eligible_candidates_count} eligible candidates partitioned into ${data.total_fronts} non-dominated front(s).`
        );
      }
    },
    onError: (err: any) => {
      const msg = err.response?.data?.detail || err.message || 'Failed to execute Pareto ranking.';
      setExecutionError(typeof msg === 'string' ? msg : JSON.stringify(msg));
    },
  });

  const handleExecuteRanking = (params: {
    profileId: string;
    allowMock: boolean;
    requireCompleteProvenance: boolean;
  }) => {
    if (!isProfileProductionReady(params.profileId)) {
      setExecutionError(`Ranking execution for profile "${params.profileId}" is disabled (in development).`);
      return;
    }
    rankingMutation.mutate(params);
  };

  const handleRerunRanking = () => {
    if (!isProfileProductionReady(selectedProfileId)) return;
    rankingMutation.mutate({
      profileId: selectedProfileId,
      allowMock,
      requireCompleteProvenance,
    });
  };

  const buildRouteWithContext = (basePath: '/candidates' | '/properties' | '/structural') => {
    if (!generationId) return basePath;
    const params = new URLSearchParams();
    params.set('generation_id', generationId);
    if (basePath === '/candidates' && selectedProfileId) {
      params.set('profile_id', selectedProfileId);
    }
    return `${basePath}?${params.toString()}`;
  };

  const navigateWithCohort = (basePath: '/candidates' | '/properties' | '/structural') => {
    navigate(buildRouteWithContext(basePath), {
      state: generationId ? { generationId } : undefined,
    });
  };

  return (
    <PageContainer
      surface="dark"
      title="Multi-Objective Pareto Candidate Ranking"
      description={
        getProfileById(selectedProfileId)?.description ??
        'Multi-objective candidate ranking using Deb’s Fast Non-Dominated Sorting across evaluated sequence cohorts.'
      }
      badge={
        <Badge
          variant="outline"
          className="border-cyan-500/40 bg-cyan-500/10 text-cyan-200 font-mono text-[11px]"
        >
          Deb&apos;s Fast Non-Dominated Sorting
        </Badge>
      }
      actions={
        <div className="flex flex-wrap items-center gap-2">
          {generationId && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => refetchRanking()}
              disabled={isFetchingRanking || rankingMutation.isPending}
              className="gap-1.5 text-xs h-8 border-slate-700 bg-[#0b1426] text-slate-100 hover:bg-slate-800 hover:text-white focus-visible:ring-2 focus-visible:ring-cyan-400"
              title="Refresh ranking snapshot from backend"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${isFetchingRanking ? 'animate-spin motion-reduce:animate-none' : ''}`}
                aria-hidden="true"
              />
              Refresh
            </Button>
          )}

          <Link
            to={buildRouteWithContext('/properties')}
            state={generationId ? { generationId } : undefined}
          >
            <Button
              variant="ghost"
              size="sm"
              className="gap-1.5 text-xs h-8 text-slate-300 hover:bg-slate-800 hover:text-white focus-visible:ring-2 focus-visible:ring-cyan-400"
            >
              <Flame className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
              Property Analysis
            </Button>
          </Link>
        </div>
      }
    >
      {/* Generation Run Context Bar */}
      <Card className="border-slate-800/90 bg-[#0b1426] text-slate-100 shadow-lg">
        <CardContent className="p-4 space-y-2.5">
          <form
            onSubmit={handleGenerationSubmit}
            noValidate
            className="flex flex-col md:flex-row md:items-center md:justify-between gap-3 text-xs"
          >
            <div className="flex flex-col sm:flex-row sm:items-center gap-2 min-w-0 flex-1">
              <div className="flex items-center gap-2 shrink-0">
                <Database className="h-4 w-4 text-cyan-400 shrink-0" aria-hidden="true" />
                <label htmlFor="gen_id_input" className="font-semibold text-slate-200 whitespace-nowrap">
                  Generation Run ID:
                </label>
              </div>
              <div className="flex items-center gap-2 min-w-0 flex-1 sm:max-w-md">
                <input
                  id="gen_id_input"
                  type="text"
                  value={manualGenInput}
                  onChange={(e) => {
                    setManualGenInput(e.target.value);
                    if (genInputError) setGenInputError(null);
                  }}
                  aria-invalid={Boolean(genInputError)}
                  aria-describedby={genInputError ? 'gen_id_input_error' : undefined}
                  placeholder="Enter generation ID (e.g., gen_...)"
                  className="font-mono text-xs px-3 py-1.5 rounded-lg border border-slate-700 bg-[#040914] text-slate-100 placeholder:text-slate-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 min-w-0 flex-1"
                />
                <Button
                  type="submit"
                  size="sm"
                  variant="secondary"
                  className="h-8 px-3.5 text-xs font-semibold shrink-0 bg-cyan-500/20 border border-cyan-500/40 text-cyan-200 hover:bg-cyan-500/30 focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  Load
                </Button>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2 text-[11px] text-slate-400 shrink-0">
              {generationId ? (
                <>
                  <span className="font-mono bg-[#040914] px-2.5 py-0.5 rounded border border-slate-800 text-cyan-200 max-w-full truncate">
                    {generationId}
                  </span>
                  <Badge
                    variant="outline"
                    className="text-[10px] border-emerald-500/40 bg-emerald-500/15 text-emerald-200 whitespace-nowrap"
                  >
                    Active Cohort
                  </Badge>
                </>
              ) : (
                <span className="text-amber-200 bg-amber-950/40 px-2.5 py-0.5 rounded border border-amber-500/40 whitespace-nowrap">
                  No generation loaded
                </span>
              )}
            </div>
          </form>

          {genInputError && (
            <div
              id="gen_id_input_error"
              role="alert"
              className="flex items-center gap-2 text-xs text-rose-200 bg-rose-950/35 border border-rose-500/40 rounded-lg px-3 py-2"
            >
              <AlertCircle className="h-3.5 w-3.5 text-rose-400 shrink-0" aria-hidden="true" />
              <span>{genInputError}</span>
            </div>
          )}
        </CardContent>
      </Card>

      {!generationId ? (
        <div className="space-y-6">
          <Card className="border-slate-800/90 bg-[#0b1426] text-slate-100 shadow-lg text-center py-10 px-6">
            <CardContent className="space-y-3 p-0">
              <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl border border-cyan-500/30 bg-cyan-500/10 text-cyan-300">
                <TrendingUp className="h-6 w-6" aria-hidden="true" />
              </div>
              <h2 className="text-base font-semibold text-white">No Generation Run Selected</h2>
              <p className="text-xs text-slate-300 max-w-lg mx-auto leading-relaxed">
                Select a persisted cohort below or enter a Generation Run ID above to inspect stored Pareto snapshots or execute Deb&apos;s Fast Non-Dominated Sorting across biophysical and structural objectives.
              </p>
              <div className="pt-2 flex flex-wrap justify-center gap-2.5">
                <Link to="/properties">
                  <Button
                    size="sm"
                    variant="outline"
                    className="gap-1.5 text-xs border-slate-700 bg-[#070e1d] text-slate-100 hover:bg-slate-800 focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    <Flame className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                    Go to Property Analysis
                  </Button>
                </Link>
                <Link to="/candidates">
                  <Button
                    size="sm"
                    variant="outline"
                    className="gap-1.5 text-xs border-slate-700 bg-[#070e1d] text-slate-100 hover:bg-slate-800 focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    <ListFilter className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                    Candidate Explorer
                  </Button>
                </Link>
                <Link to="/structural">
                  <Button
                    size="sm"
                    variant="outline"
                    className="gap-1.5 text-xs border-slate-700 bg-[#070e1d] text-slate-100 hover:bg-slate-800 focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    <Boxes className="h-3.5 w-3.5 text-teal-400" aria-hidden="true" />
                    Structural Evaluation
                  </Button>
                </Link>
              </div>
            </CardContent>
          </Card>

          <RecentGenerationsPicker
            recentGenerations={telemetry?.recent_generations ?? []}
            isLoading={isTelemetryLoading}
            isError={isTelemetryError}
            onRetryTelemetry={() => refetchTelemetry()}
            onSelectGeneration={handleSelectRecentGeneration}
          />
        </div>
      ) : (
        <div className="space-y-6">
          {/* Stale Warning Banner (when ranking is stale or unknown for active profile) */}
          {rankingData && rankingData.profile_id === selectedProfileId && (
            <StaleRankingBanner
              isStale={rankingData.is_stale}
              stalenessStatus={rankingData.staleness_status}
              staleReason={rankingData.stale_reason}
              onRerunRanking={handleRerunRanking}
              isRerunning={rankingMutation.isPending}
            />
          )}

          {/* Ranking Execution Controls */}
          <RankingControlsCard
            generationId={generationId}
            totalCandidatesCount={rankingData?.total_input_candidates}
            isLoading={rankingMutation.isPending}
            onExecuteRanking={handleExecuteRanking}
            allowMock={allowMock}
            setAllowMock={setAllowMock}
            requireCompleteProvenance={requireCompleteProvenance}
            setRequireCompleteProvenance={setRequireCompleteProvenance}
            executionError={executionError}
            executionSuccess={executionSuccess}
            selectedProfileId={selectedProfileId}
            onSelectProfile={(profId) => {
              setSelectedProfileId(profId);
              setExecutionSuccess(null);
              setExecutionError(null);
              const newParams = new URLSearchParams(searchParams);
              newParams.set('profile_id', profId);
              setSearchParams(newParams, { replace: true });
            }}
          />

          {/* Loading State for Initial GET */}
          {isLoadingRanking && !rankingData && (
            <Card
              role="status"
              aria-live="polite"
              className="border-slate-800/90 bg-[#0b1426] py-12 text-center shadow-lg"
            >
              <CardContent className="space-y-2.5">
                <Loader2
                  className="h-7 w-7 mx-auto animate-spin motion-reduce:animate-none text-cyan-400"
                  aria-hidden="true"
                />
                <div className="text-xs text-slate-300 font-medium">
                  Retrieving latest Pareto ranking for {getProfileById(selectedProfileId)?.name ?? selectedProfileId}...
                </div>
              </CardContent>
            </Card>
          )}

          {/* Error State for Initial GET */}
          {isRankingError && !rankingData && (
            (rankingError?.response?.status === 404 || rankingError?.status === 404) ? (
              <Alert
                role="status"
                variant="info"
                className="border-cyan-500/35 bg-cyan-950/25 text-cyan-100 shadow-lg"
              >
                <AlertCircle className="h-4 w-4 text-cyan-400 shrink-0 mt-0.5" aria-hidden="true" />
                <div>
                  <AlertTitle className="text-xs font-semibold text-cyan-200">
                    No Existing Ranking Found ({getProfileById(selectedProfileId)?.name ?? selectedProfileId})
                  </AlertTitle>
                  <AlertDescription className="text-xs mt-1 text-cyan-100/90 leading-relaxed">
                    {isProfileProductionReady(selectedProfileId) ? (
                      <>
                        No persisted ranking run was found for cohort <code className="font-mono text-cyan-200">{generationId}</code> under{' '}
                        <strong className="text-white">{getProfileById(selectedProfileId)?.name ?? selectedProfileId}</strong>. Click &quot;Run Pareto Ranking&quot; above to compute non-dominated fronts.
                      </>
                    ) : (
                      <>
                        No historical ranking run was found for cohort <code className="font-mono text-cyan-200">{generationId}</code> under{' '}
                        <strong className="text-white">{getProfileById(selectedProfileId)?.name ?? selectedProfileId}</strong>. Ranking execution for this profile is currently disabled (in development).
                      </>
                    )}
                  </AlertDescription>
                </div>
              </Alert>
            ) : (rankingError?.response?.status === 422 || rankingError?.status === 422) ? (
              <Alert
                role="alert"
                variant="warning"
                className="border-amber-500/40 bg-amber-950/30 text-amber-100 shadow-lg"
              >
                <AlertCircle className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" aria-hidden="true" />
                <div>
                  <AlertTitle className="text-xs font-semibold text-amber-200">
                    Invalid or Unsupported Profile ({selectedProfileId})
                  </AlertTitle>
                  <AlertDescription className="text-xs mt-1 text-amber-100/90">
                    {rankingError?.response?.data?.detail ||
                      rankingError?.message ||
                      `The requested profile "${selectedProfileId}" is unsupported or invalid.`}
                  </AlertDescription>
                </div>
              </Alert>
            ) : (
              <Alert
                role="alert"
                variant="destructive"
                className="border-rose-500/40 bg-rose-950/30 text-rose-100 shadow-lg"
              >
                <AlertCircle className="h-4 w-4 text-rose-400 shrink-0 mt-0.5" aria-hidden="true" />
                <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 w-full">
                  <div>
                    <AlertTitle className="text-xs font-semibold text-rose-200">
                      Failed to Retrieve Ranking
                    </AlertTitle>
                    <AlertDescription className="text-xs mt-1 text-rose-100/90">
                      {rankingError?.response?.data?.detail ||
                        rankingError?.message ||
                        'Server error occurred while fetching ranking data.'}
                    </AlertDescription>
                  </div>
                  <Button
                    onClick={() => refetchRanking()}
                    disabled={isFetchingRanking}
                    variant="outline"
                    size="sm"
                    className="shrink-0 bg-[#070e1d] hover:bg-rose-900/40 text-rose-100 border-rose-500/50 text-xs h-8 gap-1.5 focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    <RefreshCw
                      className={`h-3.5 w-3.5 ${isFetchingRanking ? 'animate-spin motion-reduce:animate-none' : ''}`}
                      aria-hidden="true"
                    />
                    Retry
                  </Button>
                </div>
              </Alert>
            )
          )}

          {/* Ranking Results (when available for the selected profile) */}
          {rankingData && rankingData.profile_id === selectedProfileId && (
            <>
              {rankingData.total_input_candidates === 0 && (
                <Alert
                  role="status"
                  variant="warning"
                  className="border-amber-500/40 bg-amber-950/30 text-amber-100 shadow-lg mb-4"
                >
                  <AlertCircle className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" aria-hidden="true" />
                  <div>
                    <AlertTitle className="text-xs font-semibold text-amber-200">
                      Cohort Contains Zero Candidates
                    </AlertTitle>
                    <AlertDescription className="text-xs text-amber-100/90 mt-0.5 leading-relaxed">
                      This generation cohort contains 0 candidates in the database. No candidate sequences could be evaluated or ranked.
                    </AlertDescription>
                  </div>
                </Alert>
              )}

              {rankingData.total_input_candidates > 0 && rankingData.eligible_candidates_count === 0 && (
                <Alert
                  role="status"
                  variant="warning"
                  className="border-amber-500/40 bg-amber-950/30 text-amber-100 shadow-lg mb-4"
                >
                  <AlertCircle className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" aria-hidden="true" />
                  <div>
                    <AlertTitle className="text-xs font-semibold text-amber-200">
                      All Candidates Ineligible for Pareto Ranking ({getProfileById(selectedProfileId)?.name ?? selectedProfileId})
                    </AlertTitle>
                    <AlertDescription className="text-xs text-amber-100/90 mt-0.5 leading-relaxed">
                      {selectedProfileId === 'profile_b_structural' ? (
                        <>
                          None of the {rankingData.total_input_candidates} candidate(s) in this cohort met complete-case eligibility criteria for{' '}
                          <strong>Structural Quality Dual-Objective</strong> (valid numerical ESMFold mean pLDDT and fixed-alignment TM-like score with sufficient alignment coverage, without unresolvable duplicate conflicts). Missing values are not imputed. Inspect the Ineligible &amp; Quarantined Candidates section below for specific exclusion reasons.
                        </>
                      ) : selectedProfileId === 'profile_c_combined' ? (
                        <>
                          None of the {rankingData.total_input_candidates} candidate(s) in this cohort met complete-case eligibility criteria for{' '}
                          <strong>Combined Biophysical and Structural Quality</strong> (valid numerical NetSolP solubility, TmProt melting temperature, ESMFold mean pLDDT, and fixed-alignment TM-like score across all four dimensions). Missing values are not imputed. Inspect the Ineligible &amp; Quarantined Candidates section below for specific exclusion reasons.
                        </>
                      ) : (
                        <>
                          None of the {rankingData.total_input_candidates} candidate(s) in this cohort met complete-case eligibility criteria for{' '}
                          <strong>Biophysical Dual-Objective</strong> (valid numerical NetSolP solubility and TmProt melting temperature predictions without unresolvable duplicate conflicts). Missing values are not imputed. Inspect the Ineligible &amp; Quarantined Candidates section below for specific exclusion reasons.
                        </>
                      )}
                    </AlertDescription>
                  </div>
                </Alert>
              )}

              {/* Metadata Card */}
              <RankingMetadataCard rankingData={rankingData} />

              {/* Pareto Explanation & Objective Directions */}
              <div className="mb-6">
                <ParetoExplanationCard
                  rankingData={rankingData}
                  selectedProfileId={selectedProfileId}
                  showMetricRoleBreakdown={true}
                  surface="dark"
                />
              </div>

              {/* 2D Pareto Scatter Plot */}
              <ParetoScatterPlot
                candidates={rankingData.candidates}
                profileId={selectedProfileId}
                surface="dark"
              />

              {/* Fronts Tabular View */}
              <ParetoFrontTable
                candidates={rankingData.candidates}
                generationId={generationId}
                profileId={selectedProfileId}
                rankingData={rankingData}
                surface="dark"
              />

              {/* Ineligible / Quarantined Candidates Section */}
              <IneligibleCandidatesCard
                candidates={rankingData.candidates}
                profileId={selectedProfileId}
              />
            </>
          )}

          {/* Contextual Workflow Navigation (Always accessible with cohort loaded, even before ranking exists) */}
          <Card className="border-slate-800/90 bg-[#0b1426] text-slate-100 shadow-lg">
            <CardContent className="p-5 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
              <div>
                <h3 className="text-sm font-semibold text-white flex items-center gap-2">
                  <Boxes className="h-4 w-4 text-cyan-400 shrink-0" aria-hidden="true" />
                  Continue Pipeline Inspection &amp; Evaluation
                  {rankingData && rankingData.profile_id === selectedProfileId && (
                    <Badge
                      variant="outline"
                      className="text-[10px] font-mono border-emerald-500/40 bg-emerald-500/15 text-emerald-200"
                    >
                      {rankingData.eligible_candidates_count} Eligible Candidates
                    </Badge>
                  )}
                </h3>
                <p className="text-xs text-slate-300 mt-1 leading-relaxed max-w-2xl">
                  Review individual sequences in Candidate Explorer, inspect NetSolP/TmProt biophysical predictions in Property Analysis, or run 3D ESMFold &amp; Kabsch superposition alignment (Cα RMSD and Fixed-alignment TM-like score) in Structural Evaluation.
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2.5 shrink-0">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => navigateWithCohort('/candidates')}
                  className="gap-1.5 border-slate-700 bg-[#070e1d] text-slate-100 hover:bg-slate-800 text-xs h-9 px-3.5 focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  <ListFilter className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                  Candidate Explorer
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => navigateWithCohort('/properties')}
                  className="gap-1.5 border-slate-700 bg-[#070e1d] text-slate-100 hover:bg-slate-800 text-xs h-9 px-3.5 focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  <Flame className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                  Property Analysis
                </Button>
                <Button
                  type="button"
                  size="sm"
                  onClick={() => navigateWithCohort('/structural')}
                  className="gap-2 bg-cyan-500 hover:bg-cyan-400 text-slate-950 text-xs h-9 px-4 font-semibold shadow-xs focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  <Boxes className="h-4 w-4" aria-hidden="true" />
                  Structural Evaluation
                  <ArrowRight className="h-4 w-4" aria-hidden="true" />
                </Button>
              </div>
            </CardContent>
          </Card>
        </div>
      )}
    </PageContainer>
  );
};

export default RankingPage;
