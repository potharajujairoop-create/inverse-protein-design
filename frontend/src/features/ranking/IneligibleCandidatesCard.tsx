import React, { useState, useMemo } from 'react';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import {
  ChevronDown,
  ChevronRight,
  Copy,
  Check,
  Dna,
  ShieldAlert,
  FlaskConical,
  Layers,
  AlertCircle,
} from 'lucide-react';
import type { RankingCandidateOutput } from '@/types/ranking';
import {
  getDefaultProfileId,
  getObjectivesForProfile,
  getProfileById,
} from '@/config/rankingProfiles';
import { useCopyFeedback } from '@/features/candidates/useCopyFeedback';

interface IneligibleCandidatesCardProps {
  candidates: RankingCandidateOutput[];
  profileId?: string;
}

/**
 * Format a partial numeric objective value for display in ineligible candidates table.
 * Preserves zero as a valid numerical value; returns empty string for missing or non-finite inputs.
 */
export function formatPartialObjectiveScore(objectiveKey: string, value: unknown): string | null {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    return null;
  }
  switch (objectiveKey) {
    case 'solubility':
      return `Sol: ${value.toFixed(4)}`;
    case 'melting_temperature':
      return `Tm: ${value.toFixed(1)}°C`;
    case 'mean_plddt':
      return `pLDDT: ${value.toFixed(2)}`;
    case 'fixed_alignment_tm_score':
      return `TM: ${value.toFixed(4)}`;
    default:
      return `${objectiveKey}: ${value.toFixed(2)}`;
  }
}

export const IneligibleCandidatesCard: React.FC<IneligibleCandidatesCardProps> = ({
  candidates,
  profileId,
}) => {
  const [isSectionOpen, setIsSectionOpen] = useState(false);
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const { copyText, getStatus } = useCopyFeedback(2000);

  const effectiveProfileId = useMemo(() => {
    return profileId && getProfileById(profileId) ? profileId : getDefaultProfileId();
  }, [profileId]);

  const activeObjectives = useMemo(() => {
    return getObjectivesForProfile(effectiveProfileId) ?? [];
  }, [effectiveProfileId]);

  const cardDescription = useMemo(() => {
    if (effectiveProfileId === 'profile_b_structural') {
      return 'Complete-case analysis: candidates lacking verified 3D structural predictions or valid alignment metrics are excluded from ranking without imputation.';
    }
    if (effectiveProfileId === 'profile_c_combined') {
      return 'Complete-case analysis: candidates lacking verified biophysical predictions or 3D structural evaluations are excluded from ranking without imputation.';
    }
    return 'Complete-case analysis: candidates lacking verified biophysical predictions are excluded from ranking without imputation.';
  }, [effectiveProfileId]);

  const ineligibleCandidates = useMemo(() => {
    return candidates.filter((c) => c.eligibility_status === 'ineligible');
  }, [candidates]);

  const toggleExpand = (id: string) => {
    setExpandedId((prev) => (prev === id ? null : id));
  };

  if (ineligibleCandidates.length === 0) {
    return null;
  }

  return (
    <Card className="border-rose-500/35 bg-[#0b1426] text-slate-100 shadow-lg mb-6 overflow-hidden">
      <CardHeader className="p-0 border-b border-rose-500/25 bg-rose-950/20">
        <button
          type="button"
          aria-expanded={isSectionOpen}
          aria-controls="ineligible-candidates-panel"
          onClick={() => setIsSectionOpen((prev) => !prev)}
          className="w-full text-left px-6 py-4 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 hover:bg-rose-950/35 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-cyan-400"
        >
          <div className="flex items-start gap-2.5 min-w-0">
            <div className="p-1.5 rounded-lg bg-rose-500/15 border border-rose-500/35 text-rose-300 shrink-0 mt-0.5">
              <ShieldAlert className="h-4 w-4" aria-hidden="true" />
            </div>
            <div className="min-w-0">
              <CardTitle className="text-sm font-semibold text-rose-100 flex flex-wrap items-center gap-2">
                <span>Ineligible &amp; Quarantined Candidates ({ineligibleCandidates.length})</span>
                <Badge
                  variant="destructive"
                  className="text-[10px] font-mono border border-rose-500/40 bg-rose-500/20 text-rose-200 whitespace-nowrap shrink-0"
                >
                  EXCLUDED FROM PARETO FRONTS
                </Badge>
              </CardTitle>
              <CardDescription className="text-xs text-rose-200/80 mt-0.5 leading-relaxed">
                {cardDescription}
              </CardDescription>
            </div>
          </div>
          <div className="flex items-center gap-2 text-xs shrink-0 self-start sm:self-center">
            <span className="text-[11px] text-rose-200 font-medium">
              {isSectionOpen ? 'Collapse Table' : 'Expand Table'}
            </span>
            {isSectionOpen ? (
              <ChevronDown className="h-4 w-4 text-rose-300" aria-hidden="true" />
            ) : (
              <ChevronRight className="h-4 w-4 text-rose-300" aria-hidden="true" />
            )}
          </div>
        </button>
      </CardHeader>

      {isSectionOpen && (
        <CardContent id="ineligible-candidates-panel" className="p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-800 bg-[#070e1d] text-[10px] font-semibold text-slate-300 uppercase tracking-wider">
                  <th className="py-2.5 px-2.5 w-8"><span className="sr-only">Expand row</span></th>
                  <th className="py-2.5 px-3 whitespace-nowrap">Candidate ID</th>
                  <th className="py-2.5 px-3 whitespace-nowrap">Exclusion Reason</th>
                  <th className="py-2.5 px-3 whitespace-nowrap">Missing Objectives</th>
                  <th className="py-2.5 px-3 whitespace-nowrap">Partial Scores</th>
                  <th className="py-2.5 px-3 whitespace-nowrap">Mock Status</th>
                  <th className="py-2.5 px-3 whitespace-nowrap">Occurrences</th>
                  <th className="py-2.5 px-3 whitespace-nowrap">Generators</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/80">
                {ineligibleCandidates.map((candidate) => {
                  const isExpanded = expandedId === candidate.candidate_id;
                  const idCopyStatus = getStatus(candidate.candidate_id);

                  // Extract all present numerical partial scores for the active profile
                  const presentScores: Array<{ key: string; label: string; formatted: string }> = [];
                  for (const obj of activeObjectives) {
                    const rawVal = candidate.raw_objectives?.[obj.name];
                    const formatted = formatPartialObjectiveScore(obj.name, rawVal);
                    if (formatted !== null) {
                      presentScores.push({ key: obj.name, label: obj.display_name, formatted });
                    }
                  }

                  return (
                    <React.Fragment key={candidate.candidate_id}>
                      <tr className="hover:bg-rose-950/20 transition-colors">
                        <td className="py-2 px-2.5 text-center">
                          <button
                            type="button"
                            aria-expanded={isExpanded}
                            aria-label={`Toggle exclusion details for ${candidate.candidate_id}`}
                            onClick={() => toggleExpand(candidate.candidate_id)}
                            className="text-slate-400 hover:text-rose-200 p-1 rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                            title="Toggle details"
                          >
                            {isExpanded ? (
                              <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                            ) : (
                              <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                            )}
                          </button>
                        </td>

                        <td className="py-2 px-3 font-mono font-medium text-white whitespace-nowrap">
                          <div className="flex items-center gap-1.5">
                            <span title={candidate.candidate_id}>
                              {candidate.candidate_id.length > 22
                                ? `${candidate.candidate_id.slice(0, 10)}...${candidate.candidate_id.slice(-8)}`
                                : candidate.candidate_id}
                            </span>
                            <button
                              type="button"
                              onClick={() => copyText(candidate.candidate_id, candidate.candidate_id)}
                              aria-label={`Copy candidate ID ${candidate.candidate_id}`}
                              className="text-slate-400 hover:text-cyan-200 rounded p-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                              title="Copy Candidate ID"
                            >
                              {idCopyStatus === 'copied' ? (
                                <Check className="h-3 w-3 text-emerald-400" aria-hidden="true" />
                              ) : idCopyStatus === 'error' ? (
                                <AlertCircle className="h-3 w-3 text-rose-400" aria-hidden="true" />
                              ) : (
                                <Copy className="h-3 w-3" aria-hidden="true" />
                              )}
                            </button>
                          </div>
                        </td>

                        <td className="py-2 px-3 max-w-[280px]">
                          <span
                            className="font-mono text-[11px] text-rose-200 bg-rose-950/40 px-2 py-0.5 rounded border border-rose-500/35 truncate block"
                            title={candidate.exclusion_reason ?? 'Unspecified'}
                          >
                            {candidate.exclusion_reason ?? 'Ineligible'}
                          </span>
                        </td>

                        <td className="py-2 px-3">
                          {candidate.missing_objectives.length > 0 ? (
                            <div className="flex flex-wrap gap-1">
                              {candidate.missing_objectives.map((obj) => (
                                <Badge
                                  key={obj}
                                  variant="destructive"
                                  className="text-[10px] px-1.5 py-0 font-mono border border-rose-500/40 bg-rose-500/20 text-rose-200"
                                >
                                  {obj}
                                </Badge>
                              ))}
                            </div>
                          ) : (
                            <span className="text-slate-500 text-[11px]">—</span>
                          )}
                        </td>

                        <td className="py-2 px-3 text-slate-200 font-mono text-[11px]">
                          {presentScores.length > 0 ? (
                            <div className="flex flex-wrap gap-1">
                              {presentScores.map((ps) => (
                                <span
                                  key={ps.key}
                                  className="bg-[#040914] px-1.5 py-0.5 rounded border border-slate-800 text-slate-200 whitespace-nowrap"
                                  title={`${ps.label}: ${ps.formatted}`}
                                >
                                  {ps.formatted}
                                </span>
                              ))}
                            </div>
                          ) : (
                            <span className="text-slate-500">None</span>
                          )}
                        </td>

                        <td className="py-2 px-3 whitespace-nowrap">
                          {candidate.is_mock === true ? (
                            <Badge
                              variant="warning"
                              className="text-[10px] gap-1 border border-amber-500/40 bg-amber-500/15 text-amber-200"
                            >
                              <FlaskConical className="h-3 w-3" aria-hidden="true" />
                              Mock
                            </Badge>
                          ) : candidate.is_mock === false ? (
                            <span className="text-[11px] text-slate-300">Pipeline</span>
                          ) : (
                            <Badge variant="outline" className="text-[10px] text-slate-300 border-slate-700 bg-slate-900 font-normal">
                              Unknown
                            </Badge>
                          )}
                        </td>

                        <td className="py-2 px-3 text-slate-300 font-mono whitespace-nowrap">
                          {candidate.occurrence_count}x
                        </td>

                        <td className="py-2 px-3">
                          <div className="flex flex-wrap gap-1">
                            {candidate.source_models.map((model) => (
                              <Badge
                                key={model}
                                variant="outline"
                                className="text-[10px] px-1.5 py-0 border-slate-700 bg-[#040914] text-slate-200"
                              >
                                {model}
                              </Badge>
                            ))}
                          </div>
                        </td>
                      </tr>

                      {/* Expandable Ineligible Detail Row */}
                      {isExpanded && (
                        <tr className="bg-[#070e1d] border-b border-rose-500/20">
                          <td colSpan={8} className="py-3.5 px-5 space-y-2">
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                              <div>
                                <div className="text-[11px] font-semibold text-slate-200 mb-1.5 flex items-center gap-1.5">
                                  <Dna className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                                  Amino Acid Sequence ({candidate.sequence_length} aa):
                                </div>
                                <pre className="p-2.5 rounded-lg bg-[#040914] border border-slate-800 text-[11px] font-mono text-slate-100 break-all whitespace-pre-wrap select-all max-h-20 overflow-y-auto">
                                  {candidate.sequence}
                                </pre>
                              </div>

                              <div>
                                <div className="text-[11px] font-semibold text-slate-200 mb-1.5 flex items-center gap-1.5">
                                  <Layers className="h-3.5 w-3.5 text-rose-400" aria-hidden="true" />
                                  Provenance &amp; Exclusion Details:
                                </div>
                                <div className="p-2.5 rounded-lg bg-[#040914] border border-slate-800 text-[11px] text-slate-300 space-y-1">
                                  <div>
                                    <strong className="text-slate-100">Reason:</strong>{' '}
                                    {candidate.exclusion_reason ?? 'Excluded by complete-case eligibility criteria.'}
                                  </div>
                                  {candidate.aggregated_candidate_ids.length > 0 && (
                                    <div>
                                      <strong className="text-slate-100">Collapsed IDs:</strong>{' '}
                                      {candidate.aggregated_candidate_ids.join(', ')}
                                    </div>
                                  )}
                                  <div className="text-[10px] text-slate-400">
                                    Scientific guardrail: missing or unverified predictions cannot be imputed or ranked as zero.
                                  </div>
                                </div>
                              </div>
                            </div>
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  );
                })}
              </tbody>
            </table>
          </div>
        </CardContent>
      )}
    </Card>
  );
};

export default IneligibleCandidatesCard;

