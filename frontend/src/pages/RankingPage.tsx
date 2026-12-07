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
import {
  getDefaultProfileId,
  getProfileById,
  isProfileProductionReady,
  getRankingQueryKey,
} from '@/config/rankingProfiles';
import type { ParetoRankingResponse } from '@/types/ranking';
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
    setExecutionSuccess(null);
    setExecutionError(null);
    const profParam = searchParams.get('profile_id')?.trim();
    if (profParam && getProfileById(profParam)) {
      setSelectedProfileId(profParam);
    }
  }, [generationId, searchParams]);

  // Handle generation change submit
  const handleGenerationSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const clean = manualGenInput.trim();
    if (clean) {
      const newParams = new URLSearchParams(searchParams);
      newParams.set('generation_id', clean);
      setSearchParams(newParams);
    }
  };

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

  return (
    <PageContainer
      title="Multi-Objective Pareto Candidate Ranking"
      description={getProfileById(selectedProfileId)?.description ?? 'Multi-objective candidate ranking and non-dominated Pareto front partitioning.'}
      actions={
        <div className="flex items-center gap-2">
          {generationId && (
            <Button
              variant="outline"
              size="sm"
              onClick={() => refetchRanking()}
              disabled={isFetchingRanking || rankingMutation.isPending}
              className="gap-1.5 text-xs h-8"
              title="Refresh ranking snapshot from backend"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isFetchingRanking ? 'animate-spin' : ''}`} />
              Refresh
            </Button>
          )}

          <Link
            to={generationId ? `/properties?generation_id=${encodeURIComponent(generationId)}` : '/properties'}
          >
            <Button variant="ghost" size="sm" className="gap-1.5 text-xs h-8 text-slate-600">
              <Flame className="h-3.5 w-3.5" />
              Properties
            </Button>
          </Link>
        </div>
      }
    >
      {/* Generation Run Context Bar */}
      <Card className="border-slate-200 shadow-xs mb-6 bg-slate-50/50">
        <CardContent className="p-4">
          <form
            onSubmit={handleGenerationSubmit}
            className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 text-xs"
          >
            <div className="flex items-center gap-2">
              <Database className="h-4 w-4 text-indigo-600 shrink-0" />
              <label htmlFor="gen_id_input" className="font-semibold text-slate-700 whitespace-nowrap">
                Generation Run ID:
              </label>
              <input
                id="gen_id_input"
                type="text"
                value={manualGenInput}
                onChange={(e) => setManualGenInput(e.target.value)}
                placeholder="Enter generation ID (e.g., gen_...)"
                className="font-mono text-xs px-2.5 py-1.5 rounded border border-slate-300 bg-white text-slate-900 focus:outline-hidden focus:ring-1 focus:ring-indigo-500 w-64 sm:w-80"
              />
              <Button type="submit" size="sm" variant="secondary" className="h-8 text-xs font-medium">
                Load
              </Button>
            </div>

            <div className="flex items-center gap-2 text-[11px] text-slate-500">
              {generationId ? (
                <>
                  <span className="font-mono bg-white px-2 py-0.5 rounded border border-slate-200 text-slate-800">
                    {generationId}
                  </span>
                  <Badge variant="outline" className="text-[10px]">
                    Active Cohort
                  </Badge>
                </>
              ) : (
                <span className="text-amber-700 bg-amber-50 px-2 py-0.5 rounded border border-amber-200">
                  No generation loaded
                </span>
              )}
            </div>
          </form>
        </CardContent>
      </Card>

      {!generationId ? (
        <Card className="border-slate-200 shadow-xs text-center py-12">
          <CardContent className="space-y-3">
            <TrendingUp className="h-10 w-10 mx-auto text-slate-300" />
            <h3 className="text-sm font-semibold text-slate-800">No Generation Run Selected</h3>
            <p className="text-xs text-slate-500 max-w-md mx-auto leading-relaxed">
              Select or provide a Generation Run ID to retrieve or execute multi-objective Pareto ranking across candidate sequences.
            </p>
            <div className="pt-2 flex justify-center gap-2">
              <Link to="/properties">
                <Button size="sm" variant="outline" className="gap-1.5 text-xs">
                  <Flame className="h-3.5 w-3.5 text-amber-600" />
                  Go to Property Analysis
                </Button>
              </Link>
              <Link to="/candidates">
                <Button size="sm" variant="outline" className="gap-1.5 text-xs">
                  <ListFilter className="h-3.5 w-3.5 text-indigo-600" />
                  Candidate Explorer
                </Button>
              </Link>
            </div>
          </CardContent>
        </Card>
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
            <Card className="border-slate-200 py-12 text-center shadow-xs">
              <CardContent className="space-y-2">
                <Loader2 className="h-7 w-7 mx-auto animate-spin text-indigo-600" />
                <div className="text-xs text-slate-600 font-medium">
                  Retrieving latest Pareto ranking for {getProfileById(selectedProfileId)?.name ?? selectedProfileId}...
                </div>
              </CardContent>
            </Card>
          )}

          {/* Error State for Initial GET */}
          {isRankingError && !rankingData && (
            (rankingError?.response?.status === 404 || rankingError?.status === 404) ? (
              <Alert variant="info" className="border-slate-200 bg-slate-50 text-slate-800 shadow-xs">
                <AlertCircle className="h-4 w-4 text-slate-500" />
                <AlertTitle className="text-xs font-semibold">
                  No Existing Ranking Found ({getProfileById(selectedProfileId)?.name ?? selectedProfileId})
                </AlertTitle>
                <AlertDescription className="text-xs mt-1">
                  {isProfileProductionReady(selectedProfileId) ? (
                    <>
                      No persisted ranking run was found for cohort <code>{generationId}</code> under{' '}
                      <strong>{getProfileById(selectedProfileId)?.name ?? selectedProfileId}</strong>. Click &quot;Run Pareto Ranking&quot; above to compute non-dominated fronts.
                    </>
                  ) : (
                    <>
                      No historical ranking run was found for cohort <code>{generationId}</code> under{' '}
                      <strong>{getProfileById(selectedProfileId)?.name ?? selectedProfileId}</strong>. Ranking execution for this profile is currently disabled (in development).
                    </>
                  )}
                </AlertDescription>
              </Alert>
            ) : (rankingError?.response?.status === 422 || rankingError?.status === 422) ? (
              <Alert variant="warning" className="border-amber-300 bg-amber-50 text-amber-950 shadow-xs">
                <AlertCircle className="h-4 w-4 text-amber-600 mt-0.5" />
                <div>
                  <AlertTitle className="text-xs font-semibold text-amber-900">
                    Invalid or Unsupported Profile ({selectedProfileId})
                  </AlertTitle>
                  <AlertDescription className="text-xs mt-1 text-amber-800">
                    {rankingError?.response?.data?.detail || rankingError?.message || `The requested profile "${selectedProfileId}" is unsupported or invalid.`}
                  </AlertDescription>
                </div>
              </Alert>
            ) : (
              <Alert variant="destructive" className="border-rose-300 bg-rose-50 text-rose-950 shadow-xs">
                <AlertCircle className="h-4 w-4 text-rose-600 mt-0.5" />
                <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 w-full">
                  <div>
                    <AlertTitle className="text-xs font-semibold text-rose-900">Failed to Retrieve Ranking</AlertTitle>
                    <AlertDescription className="text-xs mt-1 text-rose-800">
                      {rankingError?.response?.data?.detail || rankingError?.message || 'Server error occurred while fetching ranking data.'}
                    </AlertDescription>
                  </div>
                  <Button
                    onClick={() => refetchRanking()}
                    variant="outline"
                    size="sm"
                    className="shrink-0 bg-white hover:bg-rose-100 text-rose-900 border-rose-300 text-xs h-8 gap-1.5"
                  >
                    <RefreshCw className="h-3.5 w-3.5" />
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
                <Alert variant="warning" className="border-amber-300 bg-amber-50/90 text-amber-950 shadow-xs mb-4">
                  <AlertCircle className="h-4 w-4 text-amber-600 mt-0.5" />
                  <div>
                    <AlertTitle className="text-xs font-semibold text-amber-900">Cohort Contains Zero Candidates</AlertTitle>
                    <AlertDescription className="text-xs text-amber-800 mt-0.5 leading-relaxed">
                      This generation cohort contains 0 candidates in the database. No candidate sequences could be evaluated or ranked.
                    </AlertDescription>
                  </div>
                </Alert>
              )}

              {rankingData.total_input_candidates > 0 && rankingData.eligible_candidates_count === 0 && (
                <Alert variant="warning" className="border-amber-300 bg-amber-50/90 text-amber-950 shadow-xs mb-4">
                  <AlertCircle className="h-4 w-4 text-amber-600 mt-0.5" />
                  <div>
                    <AlertTitle className="text-xs font-semibold text-amber-900">
                      All Candidates Ineligible for Pareto Ranking ({getProfileById(selectedProfileId)?.name ?? selectedProfileId})
                    </AlertTitle>
                    <AlertDescription className="text-xs text-amber-800 mt-0.5 leading-relaxed">
                      {selectedProfileId === 'profile_b_structural' ? (
                        <>
                          None of the {rankingData.total_input_candidates} candidate(s) in this cohort met complete-case eligibility criteria for{' '}
                          <strong>Structural Quality Dual-Objective</strong> (valid numerical ESMFold mean pLDDT and fixed-alignment TM-like score with sufficient alignment coverage, without unresolvable duplicate conflicts). Missing values are not imputed. Inspect the Ineligible & Quarantined Candidates section below for specific exclusion reasons.
                        </>
                      ) : selectedProfileId === 'profile_c_combined' ? (
                        <>
                          None of the {rankingData.total_input_candidates} candidate(s) in this cohort met complete-case eligibility criteria for{' '}
                          <strong>Combined Biophysical and Structural Quality</strong> (valid numerical NetSolP solubility, TmProt melting temperature, ESMFold mean pLDDT, and fixed-alignment TM-like score across all four dimensions). Missing values are not imputed. Inspect the Ineligible & Quarantined Candidates section below for specific exclusion reasons.
                        </>
                      ) : (
                        <>
                          None of the {rankingData.total_input_candidates} candidate(s) in this cohort met complete-case eligibility criteria for{' '}
                          <strong>Biophysical Dual-Objective</strong> (valid numerical NetSolP solubility and TmProt melting temperature predictions without unresolvable duplicate conflicts). Missing values are not imputed. Inspect the Ineligible & Quarantined Candidates section below for specific exclusion reasons.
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
                />
              </div>

              {/* 2D Pareto Scatter Plot */}
              <ParetoScatterPlot
                candidates={rankingData.candidates}
                profileId={selectedProfileId}
              />

              {/* Fronts Tabular View */}
              <ParetoFrontTable
                candidates={rankingData.candidates}
                generationId={generationId}
                profileId={selectedProfileId}
                rankingData={rankingData}
              />

              {/* Ineligible / Quarantined Candidates Section */}
              <IneligibleCandidatesCard
                candidates={rankingData.candidates}
                profileId={selectedProfileId}
              />

              {/* Downstream Stage 05 Structural Evaluation Navigation */}
              <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 p-4 rounded-lg border border-indigo-200 bg-indigo-50/60 shadow-xs">
                <div>
                  <h4 className="text-sm font-semibold text-indigo-900 flex items-center gap-2">
                    <Boxes className="h-4 w-4 text-indigo-600" />
                    Ready for 3D Structural Evaluation ({rankingData.eligible_candidates_count} Pareto Eligible Candidates)
                  </h4>
                  <p className="text-xs text-indigo-700 mt-1 leading-relaxed">
                    Proceed to Stage 05 to evaluate 3D structural fidelity: export/import ESMFold coordinate models and compute Kabsch superposition, C-alpha RMSD, and fixed-alignment TM-score.
                  </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                  <Button
                    onClick={() => {
                      navigate(`/structural?generation_id=${encodeURIComponent(generationId)}`, {
                        state: { generationId },
                      });
                    }}
                    className="gap-2 bg-indigo-600 hover:bg-indigo-700 text-white text-xs h-9 px-4 font-medium shadow-xs"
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
    </PageContainer>
  );
};

export default RankingPage;
