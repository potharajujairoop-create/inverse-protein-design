import React from 'react';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import {
  TrendingUp,
  ShieldCheck,
  FlaskConical,
  Play,
  Loader2,
  Info,
  CheckCircle2,
  AlertCircle,
  Layers,
  Lock,
} from 'lucide-react';
import {
  getAllProfiles,
  getProfileById,
  isProfileProductionReady,
  DEFAULT_PROFILE_ID,
} from '@/config/rankingProfiles';

interface RankingControlsCardProps {
  generationId: string;
  totalCandidatesCount?: number;
  isLoading: boolean;
  onExecuteRanking: (params: {
    profileId: string;
    allowMock: boolean;
    requireCompleteProvenance: boolean;
  }) => void;
  allowMock: boolean;
  setAllowMock: (val: boolean) => void;
  requireCompleteProvenance: boolean;
  setRequireCompleteProvenance: (val: boolean) => void;
  executionError?: string | null;
  executionSuccess?: string | null;
  selectedProfileId?: string;
  onSelectProfile?: (profileId: string) => void;
}

export const RankingControlsCard: React.FC<RankingControlsCardProps> = ({
  generationId,
  totalCandidatesCount,
  isLoading,
  onExecuteRanking,
  allowMock,
  setAllowMock,
  requireCompleteProvenance,
  setRequireCompleteProvenance,
  executionError,
  executionSuccess,
  selectedProfileId,
  onSelectProfile,
}) => {
  const effectiveProfileId = selectedProfileId || DEFAULT_PROFILE_ID;
  const currentProfile = getProfileById(effectiveProfileId);
  const isReady = isProfileProductionReady(effectiveProfileId);
  const allProfiles = getAllProfiles();

  const handleRun = () => {
    if (!isReady) return;
    onExecuteRanking({
      profileId: effectiveProfileId,
      allowMock,
      requireCompleteProvenance,
    });
  };

  return (
    <Card className="border-slate-200 shadow-xs mb-6">
      <CardHeader className="pb-3 border-b border-slate-100 bg-slate-50/50">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-md bg-indigo-50 border border-indigo-200 text-indigo-700">
              <TrendingUp className="h-5 w-5" />
            </div>
            <div>
              <CardTitle className="text-base font-semibold text-slate-900 flex items-center gap-2">
                Multi-Objective Pareto Ranking Controls
                <Badge variant={isReady ? 'navy' : 'outline'} className="text-[10px] font-mono tracking-wide">
                  {currentProfile?.name.toUpperCase() ?? effectiveProfileId.toUpperCase()}
                </Badge>
                {typeof totalCandidatesCount === 'number' && (
                  <Badge variant="outline" className="text-[10px] font-mono">
                    {totalCandidatesCount} Candidates
                  </Badge>
                )}
              </CardTitle>
              <CardDescription className="text-xs text-slate-500 mt-0.5">
                {currentProfile?.description ?? 'Execute non-dominated sorting across candidate sequences.'}
              </CardDescription>
            </div>
          </div>
          <div className="flex items-center gap-2">
            <Button
              onClick={handleRun}
              disabled={isLoading || !generationId.trim() || !isReady}
              className={`gap-2 text-xs h-9 px-4 font-medium shadow-xs ${
                isReady
                  ? 'bg-indigo-600 hover:bg-indigo-700 text-white'
                  : 'bg-slate-200 text-slate-500 cursor-not-allowed hover:bg-slate-200'
              }`}
              title={
                !isReady
                  ? 'Ranking execution is not yet production-ready for this profile.'
                  : undefined
              }
            >
              {isLoading ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Computing Pareto Fronts...
                </>
              ) : (
                <>
                  <Play className="h-3.5 w-3.5 fill-current" />
                  Run Pareto Ranking
                </>
              )}
            </Button>
          </div>
        </div>
      </CardHeader>

      <CardContent className="pt-4 space-y-4">
        {/* Profile Selector Section */}
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <label className="text-xs font-semibold text-slate-800 uppercase tracking-wider flex items-center gap-1.5">
              <Layers className="h-3.5 w-3.5 text-indigo-600" />
              Optimization Profile Selection
            </label>
            <span className="text-[11px] text-slate-500">
              Select profile to inspect or compute Pareto non-dominated fronts
            </span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
            {allProfiles.map((prof) => {
              const isSelected = prof.profile_id === effectiveProfileId;
              const profReady = isProfileProductionReady(prof.profile_id);

              return (
                <button
                  key={prof.profile_id}
                  type="button"
                  onClick={() => onSelectProfile?.(prof.profile_id)}
                  className={`text-left p-3 rounded-lg border transition-all flex flex-col justify-between ${
                    isSelected
                      ? 'border-indigo-600 bg-indigo-50/40 ring-1 ring-indigo-600 shadow-2xs'
                      : 'border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50/50'
                  }`}
                >
                  <div>
                    <div className="flex items-center justify-between gap-1 mb-1">
                      <span className="font-semibold text-xs text-slate-900">
                        {prof.name}
                      </span>
                      {profReady ? (
                        <Badge variant="success" className="text-[9px] px-1.5 py-0">
                          Production Ready
                        </Badge>
                      ) : (
                        <Badge variant="outline" className="text-[9px] px-1.5 py-0 text-amber-700 bg-amber-50 border-amber-200">
                          In Development
                        </Badge>
                      )}
                    </div>
                    <p className="text-[11px] text-slate-500 line-clamp-2 leading-relaxed">
                      {prof.description}
                    </p>
                  </div>
                  <div className="mt-2.5 pt-2 border-t border-slate-100 flex items-center justify-between text-[10px] text-slate-600">
                    <span className="font-mono text-slate-700">
                      {prof.objectives.length} objective{prof.objectives.length !== 1 ? 's' : ''}
                    </span>
                    {isSelected && (
                      <span className="text-indigo-600 font-medium">
                        Active Profile
                      </span>
                    )}
                  </div>
                </button>
              );
            })}
          </div>
        </div>

        {/* Execution Disabled Notice (when profile is not production ready) */}
        {!isReady && (
          <div className="flex items-start gap-2.5 p-3 rounded-lg border border-amber-200 bg-amber-50/70 text-amber-900 text-xs">
            <Lock className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
            <div>
              <div className="font-semibold">Ranking Execution Disabled (In Development)</div>
              <p className="text-[11px] text-amber-800 mt-0.5 leading-relaxed">
                Ranking execution for <strong>{currentProfile?.name ?? effectiveProfileId}</strong> is not yet production-ready. You may inspect previously computed historical ranking snapshots if available, but execution of new ranking runs is disabled.
              </p>
            </div>
          </div>
        )}

        {/* Profile Objective Specification */}
        <div className="rounded-lg border border-slate-200 bg-slate-50/40 p-3.5">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold text-slate-800 uppercase tracking-wider flex items-center gap-1.5">
              <Info className="h-3.5 w-3.5 text-indigo-600" />
              Active Objective Profile: {currentProfile?.name ?? effectiveProfileId}
            </span>
            <Badge variant="outline" className="text-[10px] text-slate-600 border-slate-300">
              {currentProfile?.objectives.length ?? 0} Objectives
            </Badge>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
            {currentProfile?.objectives.map((obj, idx) => (
              <div key={obj.name} className="p-2.5 rounded-md bg-white border border-slate-200/80 shadow-2xs">
                <div className="flex items-center justify-between mb-1">
                  <span className="font-semibold text-slate-900">
                    {idx + 1}. {obj.display_name}
                  </span>
                  <Badge variant="success" className="text-[10px]">
                    Maximize
                  </Badge>
                </div>
                <p className="text-[11px] text-slate-500">
                  {obj.description}
                  {obj.unit !== 'dimensionless' && (
                    <span className="ml-1 text-slate-600 font-mono">({obj.unit})</span>
                  )}
                </p>
              </div>
            ))}
          </div>
        </div>

        {/* Configuration Toggles */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
          {/* Strict Provenance Toggle */}
          <div className="flex items-start gap-3 p-3 rounded-lg border border-slate-200 bg-white hover:bg-slate-50/50 transition-colors">
            <input
              type="checkbox"
              id="require_complete_provenance"
              checked={requireCompleteProvenance}
              onChange={(e) => setRequireCompleteProvenance(e.target.checked)}
              disabled={isLoading || !isReady}
              className="mt-1 h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer disabled:cursor-not-allowed"
            />
            <label htmlFor="require_complete_provenance" className="text-xs cursor-pointer select-none">
              <div className="font-semibold text-slate-900 flex items-center gap-1.5">
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-600" />
                Strict Provenance Policy
                <Badge variant={requireCompleteProvenance ? 'success' : 'outline'} className="text-[10px] ml-1">
                  {requireCompleteProvenance ? 'Strict (Default)' : 'Permissive'}
                </Badge>
              </div>
              <p className="text-slate-500 text-[11px] mt-0.5 leading-relaxed">
                Requires complete, verified inference metadata (predictor versions, checkpoint hashes). Candidates with missing or fallback pipeline metadata are safely quarantined.
              </p>
            </label>
          </div>

          {/* Allow Mock Toggle */}
          <div className="flex items-start gap-3 p-3 rounded-lg border border-slate-200 bg-white hover:bg-slate-50/50 transition-colors">
            <input
              type="checkbox"
              id="allow_mock"
              checked={allowMock}
              onChange={(e) => setAllowMock(e.target.checked)}
              disabled={isLoading || !isReady}
              className="mt-1 h-4 w-4 rounded border-slate-300 text-amber-600 focus:ring-amber-500 cursor-pointer disabled:cursor-not-allowed"
            />
            <label htmlFor="allow_mock" className="text-xs cursor-pointer select-none">
              <div className="font-semibold text-slate-900 flex items-center gap-1.5">
                <FlaskConical className="h-3.5 w-3.5 text-amber-600" />
                Allow Mock Doubles
                <Badge variant={allowMock ? 'warning' : 'outline'} className="text-[10px] ml-1">
                  {allowMock ? 'Allowed' : 'Disabled (Default)'}
                </Badge>
              </div>
              <p className="text-slate-500 text-[11px] mt-0.5 leading-relaxed">
                Permits synthetic mock predictions in development. In production, unverified mock doubles are rejected unless this flag is explicitly enabled.
              </p>
            </label>
          </div>
        </div>

        {/* Feedback Messages */}
        {executionError && (
          <div className="flex items-center gap-2 p-3 rounded-md bg-red-50 border border-red-200 text-red-800 text-xs">
            <AlertCircle className="h-4 w-4 text-red-600 shrink-0" />
            <span className="font-medium">{executionError}</span>
          </div>
        )}

        {executionSuccess && (
          <div className="flex items-center gap-2 p-3 rounded-md bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs">
            <CheckCircle2 className="h-4 w-4 text-emerald-600 shrink-0" />
            <span className="font-medium">{executionSuccess}</span>
          </div>
        )}
      </CardContent>
    </Card>
  );
};

export default RankingControlsCard;
