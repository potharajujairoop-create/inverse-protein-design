import React from 'react';
import * as Dialog from '@radix-ui/react-dialog';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import {
  X,
  Award,
  CheckCircle2,
  Info,
  Copy,
  Check,
  Target,
  Scale,
  AlertCircle,
} from 'lucide-react';
import type { ParetoRankingResponse } from '@/types/ranking';
import { useCopyFeedback } from '@/features/candidates/useCopyFeedback';
import { formatObjectiveValue } from './ParetoFrontTable';
import {
  resolveProfileObjectivesConfig,
  getDirectionBadgeMeta,
  computeCohortObjectiveSummary,
} from './paretoTransparencyUtils';

export interface WhyOptimalCandidateContext {
  candidateId: string;
  sourceModels: string[];
  paretoFront: number;
  paretoRank: number;
  validationStatus: string;
  occurrenceCount?: number;
  rawObjectives: Record<string, number | null>;
  auxiliaryMetrics?: {
    rmsd?: number | null;
    alignmentLength?: number | null;
    sequenceIdentity?: number | null;
  };
}

export interface WhyOptimalModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  candidate: WhyOptimalCandidateContext | null;
  rankingData: ParetoRankingResponse | null | undefined;
  selectedProfileId: string;
  surface?: 'light' | 'dark';
}

export const WhyOptimalModal: React.FC<WhyOptimalModalProps> = ({
  open,
  onOpenChange,
  candidate,
  rankingData,
  selectedProfileId,
  surface = 'light',
}) => {
  const { copyText, getStatus } = useCopyFeedback(2000);

  if (!candidate) return null;

  const isDark = surface === 'dark';
  const copyStatus = getStatus(candidate.candidateId);

  const objectiveConfig = resolveProfileObjectivesConfig(rankingData, selectedProfileId);
  const eligibleCandidates = (rankingData?.candidates || []).filter(
    (c) => c.eligibility_status === 'eligible'
  );
  const hasBackendDominanceConfirmation = Boolean(
    rankingData &&
      rankingData.algorithm_version &&
      candidate.paretoFront === 1 &&
      rankingData.candidates?.some(
        (rc) =>
          (rc.candidate_id === candidate.candidateId ||
            rc.aggregated_candidate_ids?.includes(candidate.candidateId)) &&
          rc.eligibility_status === 'eligible' &&
          (rc.pareto_status === 'pareto_optimal' || rc.pareto_rank === 1)
      )
  );

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay
          className={
            isDark
              ? 'fixed inset-0 z-50 bg-slate-950/75 backdrop-blur-[2px]'
              : 'fixed inset-0 z-50 bg-slate-950/50 backdrop-blur-[1px]'
          }
        />
        <Dialog.Content
          className={
            isDark
              ? 'fixed left-1/2 top-1/2 z-50 w-[94vw] max-w-2xl max-h-[88vh] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-xl border border-slate-700/90 bg-[#0b1426] text-slate-100 shadow-2xl focus:outline-none'
              : 'fixed left-1/2 top-1/2 z-50 w-[94vw] max-w-2xl max-h-[88vh] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-xl border border-slate-200 bg-white shadow-2xl focus:outline-none'
          }
        >
          {/* Header */}
          <div
            className={
              isDark
                ? 'sticky top-0 z-10 flex items-center justify-between border-b border-slate-800 bg-[#070e1d]/95 px-5 py-3.5 backdrop-blur-xs'
                : 'sticky top-0 z-10 flex items-center justify-between border-b border-slate-200 bg-slate-50/95 px-5 py-3.5 backdrop-blur-xs'
            }
          >
            <div className="flex items-center gap-2.5">
              <div
                className={
                  isDark
                    ? 'flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-500/15 text-emerald-300 border border-emerald-500/35'
                    : 'flex h-8 w-8 items-center justify-center rounded-lg bg-emerald-100 text-emerald-700 border border-emerald-200'
                }
              >
                <Award className="h-4 w-4" aria-hidden="true" />
              </div>
              <div>
                <Dialog.Title className={isDark ? 'text-sm font-bold text-white' : 'text-sm font-bold text-slate-900'}>
                  Why Optimal? — Front 1 Candidate Explanation
                </Dialog.Title>
                <Dialog.Description className={isDark ? 'text-[11px] text-slate-400' : 'text-[11px] text-slate-500'}>
                  {objectiveConfig.profile?.name ?? selectedProfileId}
                </Dialog.Description>
              </div>
            </div>
            <Dialog.Close asChild>
              <button
                type="button"
                className={
                  isDark
                    ? 'rounded-md p-1.5 text-slate-400 hover:bg-slate-800 hover:text-slate-100 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400'
                    : 'rounded-md p-1.5 text-slate-400 hover:bg-slate-200/70 hover:text-slate-700 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500'
                }
                aria-label="Close modal"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </Dialog.Close>
          </div>

          <div className="p-5 space-y-4 text-xs">
            {/* A. Candidate Information */}
            <section
              className={
                isDark
                  ? 'rounded-lg border border-slate-800 bg-[#070e1d] p-3.5 space-y-2.5'
                  : 'rounded-lg border border-slate-200 bg-slate-50/60 p-3.5 space-y-2.5'
              }
            >
              <div
                className={
                  isDark
                    ? 'text-[11px] font-semibold uppercase tracking-wider text-slate-300'
                    : 'text-[11px] font-semibold uppercase tracking-wider text-slate-500'
                }
              >
                A. Candidate Information
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                <div
                  className={
                    isDark
                      ? 'bg-[#040914] rounded-lg border border-slate-800 p-2.5'
                      : 'bg-white rounded border border-slate-200 p-2.5'
                  }
                >
                  <span className={isDark ? 'text-[10px] text-slate-400 block' : 'text-[10px] text-slate-400 block'}>
                    Candidate ID
                  </span>
                  <div className="flex items-center justify-between gap-1.5 mt-0.5">
                    <code className={isDark ? 'font-mono font-semibold text-white break-all' : 'font-mono font-semibold text-slate-900 break-all'}>
                      {candidate.candidateId}
                    </code>
                    <button
                      type="button"
                      onClick={() => copyText(candidate.candidateId, candidate.candidateId)}
                      aria-label="Copy candidate ID"
                      className={
                        isDark
                          ? 'inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] text-slate-300 hover:bg-slate-800 hover:text-cyan-200 shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400'
                          : 'inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] text-slate-500 hover:text-slate-700 shrink-0 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-indigo-500'
                      }
                      title="Copy Candidate ID"
                    >
                      {copyStatus === 'copied' ? (
                        <>
                          <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                          <span>Copied</span>
                        </>
                      ) : copyStatus === 'error' ? (
                        <>
                          <AlertCircle className="h-3.5 w-3.5 text-rose-400" aria-hidden="true" />
                          <span className="text-rose-400">Copy failed</span>
                        </>
                      ) : (
                        <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                      )}
                    </button>
                  </div>
                </div>

                <div
                  className={
                    isDark
                      ? 'bg-[#040914] rounded-lg border border-slate-800 p-2.5'
                      : 'bg-white rounded border border-slate-200 p-2.5'
                  }
                >
                  <span className="text-[10px] text-slate-400 block">Generation Method(s)</span>
                  <div className="flex flex-wrap gap-1 mt-1">
                    {candidate.sourceModels.length > 0 ? (
                      candidate.sourceModels.map((m) => (
                        <Badge
                          key={m}
                          variant="outline"
                          className={
                            isDark
                              ? 'text-[10px] px-1.5 py-0 border-cyan-500/40 text-cyan-200 bg-cyan-500/10 font-mono'
                              : 'text-[10px] px-1.5 py-0 border-indigo-200 text-indigo-800 bg-indigo-50/50 font-mono'
                          }
                        >
                          {m}
                        </Badge>
                      ))
                    ) : (
                      <span className="text-slate-400">—</span>
                    )}
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
                <div
                  className={
                    isDark
                      ? 'bg-[#040914] rounded-lg border border-emerald-500/35 p-2'
                      : 'bg-white rounded border border-emerald-200 p-2'
                  }
                >
                  <span className="text-[10px] text-slate-400 block">Pareto Front</span>
                  <span className={isDark ? 'font-mono font-bold text-emerald-300' : 'font-mono font-bold text-emerald-700'}>
                    Front {candidate.paretoFront}
                  </span>
                </div>
                <div
                  className={
                    isDark
                      ? 'bg-[#040914] rounded-lg border border-slate-800 p-2'
                      : 'bg-white rounded border border-slate-200 p-2'
                  }
                >
                  <span className="text-[10px] text-slate-400 block">Pareto Rank</span>
                  <span className={isDark ? 'font-mono font-bold text-white' : 'font-mono font-bold text-slate-900'}>
                    Rank {candidate.paretoRank}
                  </span>
                </div>
                <div
                  className={
                    isDark
                      ? 'bg-[#040914] rounded-lg border border-slate-800 p-2'
                      : 'bg-white rounded border border-slate-200 p-2'
                  }
                >
                  <span className="text-[10px] text-slate-400 block">Validation Status</span>
                  <span className={isDark ? 'font-semibold text-slate-100 capitalize' : 'font-semibold text-slate-800 capitalize'}>
                    {candidate.validationStatus}
                  </span>
                </div>
              </div>
            </section>

            {/* B. Optimization Objectives */}
            <section className="space-y-2">
              <div
                className={
                  isDark
                    ? 'text-[11px] font-semibold uppercase tracking-wider text-slate-300 flex items-center gap-1.5'
                    : 'text-[11px] font-semibold uppercase tracking-wider text-slate-500 flex items-center gap-1.5'
                }
              >
                <Target className={isDark ? 'h-3.5 w-3.5 text-cyan-400' : 'h-3.5 w-3.5 text-indigo-600'} aria-hidden="true" />
                B. Configured Optimization Objectives
              </div>

              {objectiveConfig.isAvailable ? (
                <div
                  className={
                    isDark
                      ? 'overflow-x-auto rounded-lg border border-slate-800'
                      : 'overflow-x-auto rounded-lg border border-slate-200'
                  }
                >
                  <table
                    className={
                      isDark
                        ? 'w-full text-left text-xs border-collapse bg-[#040914]'
                        : 'w-full text-left text-xs border-collapse bg-white'
                    }
                  >
                    <thead>
                      <tr
                        className={
                          isDark
                            ? 'border-b border-slate-800 bg-slate-900/70 text-[10px] uppercase tracking-wider text-slate-300'
                            : 'border-b border-slate-200 bg-slate-50 text-[10px] uppercase tracking-wider text-slate-600'
                        }
                      >
                        <th className="py-2 px-3 font-semibold">Objective</th>
                        <th className="py-2 px-3 font-semibold text-right">Candidate Value</th>
                        <th className="py-2 px-3 font-semibold text-right">Direction</th>
                      </tr>
                    </thead>
                    <tbody className={isDark ? 'divide-y divide-slate-800/70' : 'divide-y divide-slate-100'}>
                      {objectiveConfig.objectives.map((obj) => {
                        const rawVal = candidate.rawObjectives?.[obj.name];
                        const dirMeta = getDirectionBadgeMeta(obj.direction, surface);
                        return (
                          <tr key={obj.name}>
                            <td className={isDark ? 'py-2 px-3 font-medium text-slate-100' : 'py-2 px-3 font-medium text-slate-800'}>
                              {obj.display_name}
                            </td>
                            <td className={isDark ? 'py-2 px-3 text-right font-mono font-semibold text-white' : 'py-2 px-3 text-right font-mono font-semibold text-slate-900'}>
                              {formatObjectiveValue(rawVal, obj.name)}
                            </td>
                            <td className="py-2 px-3 text-right">
                              <Badge variant="outline" className={`font-mono text-[10px] px-2 py-0 ${dirMeta.badgeClassName}`}>
                                {dirMeta.textWithSymbol}
                              </Badge>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div
                  className={
                    isDark
                      ? 'flex items-start gap-2 p-2.5 rounded-lg border border-amber-500/35 bg-amber-950/25 text-[11px] text-amber-100'
                      : 'flex items-start gap-2 p-2.5 rounded border border-amber-200 bg-amber-50 text-[11px] text-amber-900'
                  }
                >
                  <AlertCircle className={isDark ? 'h-3.5 w-3.5 text-amber-400 shrink-0 mt-0.5' : 'h-3.5 w-3.5 text-amber-600 shrink-0 mt-0.5'} aria-hidden="true" />
                  <span>{objectiveConfig.unavailableReason}</span>
                </div>
              )}

              {candidate.auxiliaryMetrics &&
                (candidate.auxiliaryMetrics.rmsd !== undefined ||
                  candidate.auxiliaryMetrics.sequenceIdentity !== undefined ||
                  candidate.auxiliaryMetrics.alignmentLength !== undefined) && (
                  <div
                    className={
                      isDark
                        ? 'p-2.5 rounded-lg bg-[#070e1d] border border-slate-800 text-[11px] text-slate-300 flex flex-wrap gap-x-4 gap-y-1'
                        : 'p-2.5 rounded-md bg-slate-50 border border-slate-200 text-[11px] text-slate-600 flex flex-wrap gap-x-4 gap-y-1'
                    }
                  >
                    <span className={isDark ? 'font-semibold text-slate-100' : 'font-semibold text-slate-700'}>
                      Informational Metrics (Excluded from Ranking):
                    </span>
                    {typeof candidate.auxiliaryMetrics.rmsd === 'number' && Number.isFinite(candidate.auxiliaryMetrics.rmsd) && (
                      <span className="font-mono">Cα RMSD: {candidate.auxiliaryMetrics.rmsd.toFixed(3)} Å</span>
                    )}
                    {typeof candidate.auxiliaryMetrics.alignmentLength === 'number' && (
                      <span className="font-mono">Pairs: {candidate.auxiliaryMetrics.alignmentLength} AA</span>
                    )}
                    {typeof candidate.auxiliaryMetrics.sequenceIdentity === 'number' &&
                      Number.isFinite(candidate.auxiliaryMetrics.sequenceIdentity) && (
                        <span className="font-mono">
                          Seq Identity: {(candidate.auxiliaryMetrics.sequenceIdentity * 100).toFixed(1)}%
                        </span>
                      )}
                  </div>
                )}
            </section>

            {/* C. Pareto Explanation */}
            <section
              className={
                isDark
                  ? 'rounded-lg border border-emerald-500/35 bg-emerald-950/25 p-3.5 space-y-1.5'
                  : 'rounded-lg border border-emerald-200 bg-emerald-50/40 p-3.5 space-y-1.5'
              }
            >
              <div
                className={
                  isDark
                    ? 'text-[11px] font-semibold uppercase tracking-wider text-emerald-200 flex items-center gap-1.5'
                    : 'text-[11px] font-semibold uppercase tracking-wider text-emerald-900 flex items-center gap-1.5'
                }
              >
                <CheckCircle2 className={isDark ? 'h-3.5 w-3.5 text-emerald-400' : 'h-3.5 w-3.5 text-emerald-600'} aria-hidden="true" />
                C. Pareto Explanation
              </div>
              {hasBackendDominanceConfirmation ? (
                <>
                  <p className={isDark ? 'text-xs text-emerald-100 leading-relaxed font-medium' : 'text-xs text-emerald-950 leading-relaxed font-medium'}>
                    This candidate belongs to Front 1 because no other eligible candidate dominates it across all configured optimization objectives. Identical objective vectors do not dominate one another.
                  </p>
                  <p className={isDark ? 'text-[11px] text-emerald-200/85 leading-relaxed' : 'text-[11px] text-emerald-800/90 leading-relaxed'}>
                    Dominance sorting was computed by the backend ranking engine (<code className="font-mono">{rankingData?.algorithm_version}</code>, Deb&apos;s Fast Non-Dominated Sorting) across {rankingData?.eligible_candidates_count} eligible candidate(s). A pairwise domination matrix is not exposed separately by the backend API.
                  </p>
                </>
              ) : (
                <p className={isDark ? 'text-xs text-emerald-100 leading-relaxed' : 'text-xs text-emerald-950 leading-relaxed'}>
                  Front 1 designates non-dominated candidates under multi-objective optimization. Detailed backend dominance verification metadata is unavailable in the current view context.
                </p>
              )}
            </section>

            {/* D. Trade-off Profile (Observed Cohort Standing) */}
            {objectiveConfig.isAvailable && eligibleCandidates.length > 0 && (
              <section
                className={
                  isDark
                    ? 'rounded-lg border border-slate-800 bg-[#070e1d] p-3.5 space-y-2'
                    : 'rounded-lg border border-slate-200 bg-white p-3.5 space-y-2'
                }
              >
                <div
                  className={
                    isDark
                      ? 'text-[11px] font-semibold uppercase tracking-wider text-slate-300 flex items-center gap-1.5'
                      : 'text-[11px] font-semibold uppercase tracking-wider text-slate-500 flex items-center gap-1.5'
                  }
                >
                  <Scale className={isDark ? 'h-3.5 w-3.5 text-cyan-400' : 'h-3.5 w-3.5 text-indigo-600'} aria-hidden="true" />
                  D. Objective Trade-off Summary (Observed Cohort Standing)
                </div>
                <div className="space-y-1.5">
                  {objectiveConfig.objectives.map((obj) => {
                    const summary = computeCohortObjectiveSummary(
                      eligibleCandidates,
                      obj.name,
                      candidate.rawObjectives?.[obj.name],
                      obj.direction
                    );
                    if (!summary) {
                      return (
                        <div key={obj.name} className={isDark ? 'text-[11px] text-slate-400' : 'text-[11px] text-slate-500'}>
                          <strong>{obj.display_name}:</strong> Metric value unavailable for cohort comparison.
                        </div>
                      );
                    }
                    return (
                      <div
                        key={obj.name}
                        className={
                          isDark
                            ? 'flex flex-col sm:flex-row sm:items-center justify-between gap-1 text-[11px] p-2 rounded bg-[#040914] border border-slate-800'
                            : 'flex flex-col sm:flex-row sm:items-center justify-between gap-1 text-[11px] p-2 rounded bg-slate-50 border border-slate-100'
                        }
                      >
                        <span className={isDark ? 'font-medium text-slate-100' : 'font-medium text-slate-800'}>
                          {obj.display_name}
                        </span>
                        <span className={isDark ? 'font-mono text-slate-300' : 'font-mono text-slate-700'}>
                          #{summary.rankInMetric} of {summary.totalCompared} eligible{' '}
                          {summary.isCohortBest
                            ? '(highest observed in cohort)'
                            : `(cohort range: ${formatObjectiveValue(summary.minVal, obj.name)} – ${formatObjectiveValue(summary.maxVal, obj.name)})`}
                        </span>
                      </div>
                    );
                  })}
                </div>
              </section>
            )}

            {/* E. Important Distinction */}
            <section
              className={
                isDark
                  ? 'rounded-lg border border-amber-500/35 bg-amber-950/25 p-3 flex items-start gap-2 text-[11px] text-amber-100'
                  : 'rounded-lg border border-amber-200 bg-amber-50/70 p-3 flex items-start gap-2 text-[11px] text-amber-950'
              }
            >
              <Info
                className={isDark ? 'h-4 w-4 text-amber-400 shrink-0 mt-0.5' : 'h-4 w-4 text-amber-600 shrink-0 mt-0.5'}
                aria-hidden="true"
              />
              <div className="leading-relaxed">
                <strong>Important Distinction:</strong> Pareto optimal does not necessarily mean globally best in every individual metric. It indicates a non-dominated solution under the configured optimization objectives.
              </div>
            </section>
          </div>

          <div
            className={
              isDark
                ? 'border-t border-slate-800 bg-[#070e1d] px-5 py-3 flex justify-end'
                : 'border-t border-slate-200 bg-slate-50 px-5 py-3 flex justify-end'
            }
          >
            <Dialog.Close asChild>
              <Button
                size="sm"
                variant="outline"
                className={
                  isDark
                    ? 'text-xs h-8 border-slate-700 bg-slate-900 text-slate-100 hover:bg-slate-800 focus-visible:ring-2 focus-visible:ring-cyan-400'
                    : 'text-xs h-8'
                }
              >
                Close
              </Button>
            </Dialog.Close>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
};

export default WhyOptimalModal;
