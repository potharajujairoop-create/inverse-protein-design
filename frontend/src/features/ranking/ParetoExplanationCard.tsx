import React, { useState } from 'react';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import {
  Info,
  HelpCircle,
  ChevronDown,
  ChevronUp,
  Target,
  AlertCircle,
  CheckCircle2,
  Layers,
} from 'lucide-react';
import type { ParetoRankingResponse } from '@/types/ranking';
import {
  resolveProfileObjectivesConfig,
  getDirectionBadgeMeta,
} from './paretoTransparencyUtils';

export interface ParetoExplanationCardProps {
  rankingData: ParetoRankingResponse | null | undefined;
  selectedProfileId: string;
  showMetricRoleBreakdown?: boolean;
}

export const ParetoExplanationCard: React.FC<ParetoExplanationCardProps> = ({
  rankingData,
  selectedProfileId,
  showMetricRoleBreakdown = true,
}) => {
  const [showMoreDetails, setShowMoreDetails] = useState(false);

  const objectiveConfig = resolveProfileObjectivesConfig(rankingData, selectedProfileId);

  return (
    <Card className="border-slate-200 shadow-xs bg-white">
      <CardHeader className="pb-2.5 border-b border-slate-100 bg-slate-50/60">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <HelpCircle className="h-4 w-4 text-indigo-600 shrink-0" />
            <CardTitle className="text-sm font-semibold text-slate-900">
              Understanding Pareto Ranking
            </CardTitle>
            {objectiveConfig.isAvailable && objectiveConfig.profile && (
              <Badge variant="outline" className="text-[10px] border-indigo-200 text-indigo-700 bg-indigo-50/70">
                {objectiveConfig.profile.name}
              </Badge>
            )}
          </div>

          <button
            type="button"
            onClick={() => setShowMoreDetails((prev) => !prev)}
            className="inline-flex items-center gap-1 text-[11px] font-medium text-indigo-700 hover:text-indigo-900 self-start sm:self-auto"
          >
            <Info className="h-3.5 w-3.5" />
            <span>{showMoreDetails ? 'Hide additional details' : 'How non-dominance works'}</span>
            {showMoreDetails ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
          </button>
        </div>
      </CardHeader>

      <CardContent className="pt-3.5 space-y-3.5">
        {/* Four Core Pareto Concepts Grid */}
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-2.5 text-xs">
          <div className="p-2.5 rounded-md border border-slate-200/90 bg-slate-50/60 space-y-1">
            <div className="font-semibold text-slate-900 flex items-center gap-1.5">
              <Layers className="h-3.5 w-3.5 text-indigo-600 shrink-0" />
              Pareto Optimization
            </div>
            <p className="text-[11px] text-slate-600 leading-relaxed">
              Candidates are compared across multiple configured optimization objectives rather than being selected using a single metric.
            </p>
          </div>

          <div className="p-2.5 rounded-md border border-emerald-200 bg-emerald-50/40 space-y-1">
            <div className="font-semibold text-emerald-950 flex items-center gap-1.5">
              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600 shrink-0" />
              Front 1 – Pareto Optimal
            </div>
            <p className="text-[11px] text-emerald-900/90 leading-relaxed">
              Candidates that are not dominated by any other eligible candidate under the configured objectives.
            </p>
          </div>

          <div className="p-2.5 rounded-md border border-indigo-200/80 bg-indigo-50/30 space-y-1">
            <div className="font-semibold text-indigo-950">Front 2, Front 3, etc.</div>
            <p className="text-[11px] text-slate-600 leading-relaxed">
              Valid candidates belonging to progressively dominated Pareto fronts behind earlier fronts, not invalid sequences.
            </p>
          </div>

          <div className="p-2.5 rounded-md border border-slate-200/90 bg-slate-50/60 space-y-1">
            <div className="font-semibold text-slate-900">Multiple Optimal Candidates</div>
            <p className="text-[11px] text-slate-600 leading-relaxed">
              Multiple candidates can belong to Front 1 because they offer distinct trade-offs across competing objectives.
            </p>
          </div>
        </div>

        {/* Expandable Additional Methodological Explanation */}
        {showMoreDetails && (
          <div className="p-3 rounded-md border border-indigo-200 bg-indigo-50/40 text-[11px] text-slate-700 space-y-1.5 leading-relaxed">
            <p>
              <strong>Domination Criterion:</strong> Candidate A dominates Candidate B only if A is at least as good as B in every configured optimization objective and strictly better in at least one objective.
            </p>
            <p>
              <strong>Important Interpretation:</strong> Belonging to Front 1 indicates a non-dominated trade-off under the active profile—it does not imply a single candidate achieves the highest individual value on every metric simultaneously. Backend sorting uses Deb&apos;s fast non-dominated sorting
              {objectiveConfig.backendAlgorithmVersion ? (
                <> (<code className="font-mono text-indigo-800">{objectiveConfig.backendAlgorithmVersion}</code>)</>
              ) : null}.
            </p>
          </div>
        )}

        {/* Active Optimization Objectives & Direction Indicators */}
        <div className="rounded-md border border-slate-200 bg-slate-50/40 p-3 space-y-2">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-1.5">
            <div className="text-xs font-semibold text-slate-800 flex items-center gap-1.5">
              <Target className="h-3.5 w-3.5 text-indigo-600" />
              Active Optimization Objectives &amp; Directions
            </div>
            {objectiveConfig.isAvailable && (
              <span className="text-[10px] text-slate-500">
                {objectiveConfig.objectives.length} active objective{objectiveConfig.objectives.length === 1 ? '' : 's'}
              </span>
            )}
          </div>

          {objectiveConfig.isAvailable ? (
            <>
              <div className="overflow-x-auto">
                <table className="w-full text-left text-[11px] border-collapse bg-white rounded border border-slate-200">
                  <thead>
                    <tr className="border-b border-slate-200 bg-slate-50 text-slate-600 uppercase tracking-wider text-[10px]">
                      <th className="py-1.5 px-3 font-semibold">Objective</th>
                      <th className="py-1.5 px-3 font-semibold">Unit / Scale</th>
                      <th className="py-1.5 px-3 font-semibold">Optimization Direction</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {objectiveConfig.objectives.map((obj) => {
                      const dir = getDirectionBadgeMeta(obj.direction);
                      const scaleText =
                        obj.min_valid_value !== null &&
                        obj.min_valid_value !== undefined &&
                        obj.max_valid_value !== null &&
                        obj.max_valid_value !== undefined
                          ? `[${obj.min_valid_value}, ${obj.max_valid_value}] (${obj.unit})`
                          : obj.unit;
                      return (
                        <tr key={obj.name} title={obj.description}>
                          <td className="py-1.5 px-3 font-medium text-slate-800">{obj.display_name}</td>
                          <td className="py-1.5 px-3 font-mono text-slate-600">{scaleText}</td>
                          <td className="py-1.5 px-3">
                            <Badge variant="outline" className={`font-mono text-[10px] px-2 py-0 ${dir.badgeClassName}`}>
                              {dir.textWithSymbol}
                            </Badge>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <p className="text-[10px] text-slate-500 leading-snug">
                {objectiveConfig.reconciledNotice}
              </p>
            </>
          ) : (
            <div className="flex items-start gap-2 p-2.5 rounded border border-amber-200 bg-amber-50/70 text-[11px] text-amber-900">
              <AlertCircle className="h-3.5 w-3.5 text-amber-600 shrink-0 mt-0.5" />
              <span>{objectiveConfig.unavailableReason}</span>
            </div>
          )}

          {/* Metric Role Distinction Strip */}
          {showMetricRoleBreakdown && (
            <div className="pt-1.5 border-t border-slate-200/80 grid grid-cols-1 lg:grid-cols-3 gap-2 text-[10px] text-slate-600">
              <div>
                <strong className="text-slate-700">Validation Only:</strong> Sequence canonical validation status (<code className="font-mono">Val</code>).
              </div>
              <div>
                <strong className="text-slate-700">Filtering &amp; Provenance:</strong> Source models, duplicate coalescence (<code className="font-mono">Dup</code>/<code className="font-mono">Occ</code>), novelty, 3D import status.
              </div>
              <div>
                <strong className="text-slate-700">Informational Metrics (Not Ranked):</strong> Cα RMSD (Å), Alignment Pairs, Sequence Identity (%), and native model scores.
              </div>
            </div>
          )}
        </div>
      </CardContent>
    </Card>
  );
};

export default ParetoExplanationCard;
