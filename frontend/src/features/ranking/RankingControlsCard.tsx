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
import { getDirectionBadgeMeta } from './paretoTransparencyUtils';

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
    <Card className="border-slate-800/90 bg-[#0b1426] text-slate-100 shadow-lg mb-6">
      <CardHeader className="pb-3 border-b border-slate-800 bg-[#070e1d]">
        <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3">
          <div className="flex items-start gap-2.5 min-w-0">
            <div className="p-2 rounded-lg bg-cyan-500/10 border border-cyan-500/30 text-cyan-300 shrink-0 mt-0.5">
              <TrendingUp className="h-5 w-5" aria-hidden="true" />
            </div>
            <div className="min-w-0 flex-1">
              <CardTitle className="text-base font-semibold text-white flex flex-wrap items-center gap-2">
                <span>Multi-Objective Pareto Ranking Controls</span>
                <Badge
                  variant={isReady ? 'navy' : 'outline'}
                  className="text-[10px] font-mono tracking-wide border border-cyan-500/40 bg-cyan-500/15 text-cyan-200 whitespace-nowrap shrink-0"
                >
                  {currentProfile?.name.toUpperCase() ?? effectiveProfileId.toUpperCase()}
                </Badge>
                {typeof totalCandidatesCount === 'number' && (
                  <Badge
                    variant="outline"
                    className="text-[10px] font-mono border-slate-700 bg-slate-900 text-slate-300 whitespace-nowrap shrink-0"
                  >
                    {totalCandidatesCount} Candidates
                  </Badge>
                )}
              </CardTitle>
              <CardDescription className="text-xs text-slate-300 mt-1 leading-relaxed">
                {currentProfile?.description ?? 'Execute Deb’s Fast Non-Dominated Sorting across candidate sequences without composite weighting.'}
              </CardDescription>
            </div>
          </div>
          <div className="flex items-center gap-2 shrink-0">
            <Button
              onClick={handleRun}
              disabled={isLoading || !generationId.trim() || !isReady}
              className={`gap-2 text-xs h-9 px-4 font-semibold shadow-xs focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                isReady
                  ? 'bg-cyan-500 hover:bg-cyan-400 text-slate-950'
                  : 'bg-slate-800 text-slate-400 cursor-not-allowed hover:bg-slate-800'
              }`}
              title={
                !isReady
                  ? 'Ranking execution is not yet production-ready for this profile.'
                  : undefined
              }
            >
              {isLoading ? (
                <>
                  <Loader2 className="h-4 w-4 animate-spin motion-reduce:animate-none" aria-hidden="true" />
                  Computing Pareto Fronts...
                </>
              ) : (
                <>
                  <Play className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
                  Run Pareto Ranking
                </>
              )}
            </Button>
          </div>
        </div>
      </CardHeader>

      <CardContent className="pt-4 space-y-4">
        {/* Profile Selector Section */}
        <div className="space-y-2.5">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-1">
            <div className="text-xs font-semibold text-slate-200 uppercase tracking-wider flex items-center gap-1.5">
              <Layers className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
              Optimization Profile Selection
            </div>
            <span className="text-[11px] text-slate-400">
              Select profile to inspect or compute Deb&apos;s Fast Non-Dominated fronts
            </span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3" role="radiogroup" aria-label="Optimization profile selection">
            {allProfiles.map((prof) => {
              const isSelected = prof.profile_id === effectiveProfileId;
              const profReady = isProfileProductionReady(prof.profile_id);

              return (
                <button
                  key={prof.profile_id}
                  type="button"
                  role="radio"
                  aria-checked={isSelected}
                  onClick={() => onSelectProfile?.(prof.profile_id)}
                  className={`text-left p-3.5 rounded-xl border transition-all flex flex-col justify-between focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                    isSelected
                      ? 'border-cyan-500/70 bg-cyan-500/10 ring-1 ring-cyan-500/50 shadow-md'
                      : 'border-slate-800 bg-[#070e1d] hover:border-slate-700 hover:bg-[#091224]'
                  }`}
                >
                  <div>
                    <div className="flex items-start justify-between gap-2 mb-1.5">
                      <span className="font-semibold text-xs text-white leading-snug">
                        {prof.name}
                      </span>
                      {profReady ? (
                        <Badge
                          variant="success"
                          className="text-[9px] px-1.5 py-0 border border-emerald-500/40 bg-emerald-500/15 text-emerald-200 whitespace-nowrap shrink-0"
                        >
                          Production Ready
                        </Badge>
                      ) : (
                        <Badge
                          variant="outline"
                          className="text-[9px] px-1.5 py-0 text-amber-200 bg-amber-500/15 border-amber-500/40 whitespace-nowrap shrink-0"
                        >
                          In Development
                        </Badge>
                      )}
                    </div>
                    <p className="text-[11px] text-slate-400 line-clamp-2 leading-relaxed">
                      {prof.description}
                    </p>
                  </div>
                  <div className="mt-2.5 pt-2 border-t border-slate-800/80 flex items-center justify-between text-[10px]">
                    <span className="font-mono text-slate-300">
                      {prof.objectives.length} objective{prof.objectives.length !== 1 ? 's' : ''}
                    </span>
                    {isSelected && (
                      <span className="text-cyan-300 font-semibold">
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
          <div
            role="status"
            className="flex items-start gap-2.5 p-3 rounded-lg border border-amber-500/40 bg-amber-950/25 text-amber-100 text-xs"
          >
            <Lock className="h-4 w-4 text-amber-400 shrink-0 mt-0.5" aria-hidden="true" />
            <div>
              <div className="font-semibold text-amber-200">Ranking Execution Disabled (In Development)</div>
              <p className="text-[11px] text-amber-100/85 mt-0.5 leading-relaxed">
                Ranking execution for <strong>{currentProfile?.name ?? effectiveProfileId}</strong> is not yet production-ready. You may inspect previously computed historical ranking snapshots if available, but execution of new ranking runs is disabled.
              </p>
            </div>
          </div>
        )}

        {/* Profile Objective Specification */}
        <div className="rounded-xl border border-slate-800 bg-[#070e1d] p-3.5 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-xs font-semibold text-slate-200 uppercase tracking-wider flex items-center gap-1.5">
              <Info className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
              Active Objective Profile: {currentProfile?.name ?? effectiveProfileId}
            </span>
            <Badge variant="outline" className="text-[10px] text-slate-300 border-slate-700 bg-[#040914] font-mono">
              {currentProfile?.objectives.length ?? 0} Objectives · Deb&apos;s Fast Non-Dominated Sorting
            </Badge>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
            {currentProfile?.objectives.map((obj, idx) => {
              const dirMeta = getDirectionBadgeMeta(obj.direction, 'dark');
              return (
                <div key={obj.name} className="p-3 rounded-lg bg-[#040914] border border-slate-800/90">
                  <div className="flex items-center justify-between gap-2 mb-1">
                    <span className="font-semibold text-white">
                      {idx + 1}. {obj.display_name}
                    </span>
                    <Badge
                      variant="outline"
                      className={`text-[10px] font-mono px-2 py-0 shrink-0 ${dirMeta.badgeClassName}`}
                    >
                      {dirMeta.label}
                    </Badge>
                  </div>
                  <p className="text-[11px] text-slate-400 leading-relaxed">
                    {obj.description}
                    {obj.unit !== 'dimensionless' && (
                      <span className="ml-1 text-slate-300 font-mono">({obj.unit})</span>
                    )}
                  </p>
                </div>
              );
            })}
          </div>
          <p className="text-[11px] text-slate-400 leading-relaxed">
            Dominance sorting runs strictly via <strong className="text-slate-200">Deb&apos;s Fast Non-Dominated Sorting</strong> (not full evolutionary NSGA-II or weighted composite scores): Candidate A dominates Candidate B only when A is at least as good across all active objectives and strictly better in at least one.
          </p>
        </div>

        {/* Configuration Toggles */}
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 pt-1">
          {/* Strict Provenance Toggle */}
          <div className="flex items-start gap-3 p-3 rounded-lg border border-slate-800 bg-[#070e1d] hover:border-slate-700 transition-colors">
            <input
              type="checkbox"
              id="require_complete_provenance"
              checked={requireCompleteProvenance}
              onChange={(e) => setRequireCompleteProvenance(e.target.checked)}
              disabled={isLoading || !isReady}
              className="mt-1 h-4 w-4 rounded border-slate-600 bg-[#040914] text-cyan-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 cursor-pointer disabled:cursor-not-allowed"
            />
            <label htmlFor="require_complete_provenance" className="text-xs cursor-pointer select-none flex-1">
              <div className="font-semibold text-white flex flex-wrap items-center gap-1.5">
                <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                <span>Strict Provenance Policy</span>
                <Badge
                  variant={requireCompleteProvenance ? 'success' : 'outline'}
                  className={`text-[10px] ml-0.5 ${
                    requireCompleteProvenance
                      ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-200'
                      : 'border-slate-700 bg-slate-900 text-slate-300'
                  }`}
                >
                  {requireCompleteProvenance ? 'Strict (Default)' : 'Permissive'}
                </Badge>
              </div>
              <p className="text-slate-400 text-[11px] mt-1 leading-relaxed">
                Requires complete, verified inference metadata (predictor versions, checkpoint hashes). Candidates with missing or fallback pipeline metadata are safely quarantined.
              </p>
            </label>
          </div>

          {/* Allow Mock Toggle */}
          <div className="flex items-start gap-3 p-3 rounded-lg border border-slate-800 bg-[#070e1d] hover:border-slate-700 transition-colors">
            <input
              type="checkbox"
              id="allow_mock"
              checked={allowMock}
              onChange={(e) => setAllowMock(e.target.checked)}
              disabled={isLoading || !isReady}
              className="mt-1 h-4 w-4 rounded border-slate-600 bg-[#040914] text-amber-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 cursor-pointer disabled:cursor-not-allowed"
            />
            <label htmlFor="allow_mock" className="text-xs cursor-pointer select-none flex-1">
              <div className="font-semibold text-white flex flex-wrap items-center gap-1.5">
                <FlaskConical className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                <span>Allow Mock Doubles</span>
                <Badge
                  variant={allowMock ? 'warning' : 'outline'}
                  className={`text-[10px] ml-0.5 ${
                    allowMock
                      ? 'border-amber-500/40 bg-amber-500/15 text-amber-200'
                      : 'border-slate-700 bg-slate-900 text-slate-300'
                  }`}
                >
                  {allowMock ? 'Allowed' : 'Disabled (Default)'}
                </Badge>
              </div>
              <p className="text-slate-400 text-[11px] mt-1 leading-relaxed">
                Permits synthetic mock predictions in development. In production, unverified mock doubles are rejected unless this flag is explicitly enabled.
              </p>
            </label>
          </div>
        </div>

        {/* Feedback Messages */}
        {executionError && (
          <div
            role="alert"
            aria-live="assertive"
            className="flex items-center gap-2 p-3 rounded-lg bg-rose-950/35 border border-rose-500/40 text-rose-100 text-xs"
          >
            <AlertCircle className="h-4 w-4 text-rose-400 shrink-0" aria-hidden="true" />
            <span className="font-medium">{executionError}</span>
          </div>
        )}

        {executionSuccess && (
          <div
            role="status"
            aria-live="polite"
            className="flex items-center gap-2 p-3 rounded-lg bg-emerald-950/35 border border-emerald-500/40 text-emerald-100 text-xs"
          >
            <CheckCircle2 className="h-4 w-4 text-emerald-400 shrink-0" aria-hidden="true" />
            <span className="font-medium">{executionSuccess}</span>
          </div>
        )}
      </CardContent>
    </Card>
  );
};

export default RankingControlsCard;
