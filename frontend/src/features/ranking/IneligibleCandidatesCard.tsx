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
} from 'lucide-react';
import type { RankingCandidateOutput } from '@/types/ranking';
import {
  getDefaultProfileId,
  getObjectivesForProfile,
  getProfileById,
} from '@/config/rankingProfiles';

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
  const [copiedId, setCopiedId] = useState<string | null>(null);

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

  const handleCopy = (text: string, id: string) => {
    navigator.clipboard.writeText(text);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  const toggleExpand = (id: string) => {
    setExpandedId((prev) => (prev === id ? null : id));
  };

  if (ineligibleCandidates.length === 0) {
    return null;
  }

  return (
    <Card className="border-red-200/80 shadow-xs mb-6 overflow-hidden">
      <CardHeader
        className="pb-3 border-b border-red-100 bg-red-50/40 cursor-pointer select-none"
        onClick={() => setIsSectionOpen((prev) => !prev)}
      >
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="p-1.5 rounded-md bg-red-100 text-red-700">
              <ShieldAlert className="h-4 w-4" />
            </div>
            <div>
              <CardTitle className="text-sm font-semibold text-red-950 flex items-center gap-2">
                Ineligible & Quarantined Candidates ({ineligibleCandidates.length})
                <Badge variant="destructive" className="text-[10px] font-mono">
                  EXCLUDED FROM PARETO FRONTS
                </Badge>
              </CardTitle>
              <CardDescription className="text-xs text-red-800/80 mt-0.5">
                {cardDescription}
              </CardDescription>
            </div>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span className="text-[11px] text-red-700 font-medium">
              {isSectionOpen ? 'Collapse Table' : 'Expand Table'}
            </span>
            {isSectionOpen ? (
              <ChevronDown className="h-4 w-4 text-red-700" />
            ) : (
              <ChevronRight className="h-4 w-4 text-red-700" />
            )}
          </div>
        </div>
      </CardHeader>

      {isSectionOpen && (
        <CardContent className="p-0">
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50/75 text-[11px] font-semibold text-slate-600 uppercase tracking-wider">
                  <th className="py-2.5 px-3 w-8"></th>
                  <th className="py-2.5 px-3">Candidate ID</th>
                  <th className="py-2.5 px-3">Exclusion Reason</th>
                  <th className="py-2.5 px-3">Missing Objectives</th>
                  <th className="py-2.5 px-3">Partial Scores</th>
                  <th className="py-2.5 px-3">Mock Status</th>
                  <th className="py-2.5 px-3">Occurrences</th>
                  <th className="py-2.5 px-3">Generators</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {ineligibleCandidates.map((candidate) => {
                  const isExpanded = expandedId === candidate.candidate_id;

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
                      <tr className="hover:bg-red-50/20 transition-colors">
                        <td className="py-2 px-3 text-center">
                          <button
                            type="button"
                            onClick={() => toggleExpand(candidate.candidate_id)}
                            className="text-slate-400 hover:text-slate-700 p-0.5 rounded"
                            title="Toggle details"
                          >
                            {isExpanded ? (
                              <ChevronDown className="h-3.5 w-3.5" />
                            ) : (
                              <ChevronRight className="h-3.5 w-3.5" />
                            )}
                          </button>
                        </td>

                        <td className="py-2 px-3 font-mono font-medium text-slate-900 whitespace-nowrap">
                          <div className="flex items-center gap-1.5">
                            <span title={candidate.candidate_id}>
                              {candidate.candidate_id.length > 22
                                ? `${candidate.candidate_id.slice(0, 10)}...${candidate.candidate_id.slice(-8)}`
                                : candidate.candidate_id}
                            </span>
                            <button
                              type="button"
                              onClick={() => handleCopy(candidate.candidate_id, candidate.candidate_id)}
                              className="text-slate-400 hover:text-slate-600"
                              title="Copy Candidate ID"
                            >
                              {copiedId === candidate.candidate_id ? (
                                <Check className="h-3 w-3 text-emerald-600" />
                              ) : (
                                <Copy className="h-3 w-3" />
                              )}
                            </button>
                          </div>
                        </td>

                        <td className="py-2 px-3 max-w-[280px]">
                          <span
                            className="font-mono text-[11px] text-red-700 bg-red-50 px-2 py-0.5 rounded border border-red-200 truncate block"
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
                                  className="text-[10px] px-1.5 py-0 font-mono"
                                >
                                  {obj}
                                </Badge>
                              ))}
                            </div>
                          ) : (
                            <span className="text-slate-400 text-[11px]">—</span>
                          )}
                        </td>

                        <td className="py-2 px-3 text-slate-600 font-mono text-[11px]">
                          {presentScores.length > 0 ? (
                            <div className="flex flex-wrap gap-1">
                              {presentScores.map((ps) => (
                                <span
                                  key={ps.key}
                                  className="bg-slate-100 px-1.5 py-0.5 rounded border border-slate-200 text-slate-800 whitespace-nowrap"
                                  title={`${ps.label}: ${ps.formatted}`}
                                >
                                  {ps.formatted}
                                </span>
                              ))}
                            </div>
                          ) : (
                            <span className="text-slate-400">None</span>
                          )}
                        </td>

                        <td className="py-2 px-3 whitespace-nowrap">
                          {candidate.is_mock === true ? (
                            <Badge variant="warning" className="text-[10px] gap-1">
                              <FlaskConical className="h-3 w-3" />
                              Mock
                            </Badge>
                          ) : candidate.is_mock === false ? (
                            <span className="text-[11px] text-slate-500">Pipeline</span>
                          ) : (
                            <Badge variant="outline" className="text-[10px] text-slate-500 border-slate-200 font-normal">
                              Unknown
                            </Badge>
                          )}
                        </td>

                        <td className="py-2 px-3 text-slate-600 font-mono whitespace-nowrap">
                          {candidate.occurrence_count}x
                        </td>

                        <td className="py-2 px-3">
                          <div className="flex flex-wrap gap-1">
                            {candidate.source_models.map((model) => (
                              <Badge
                                key={model}
                                variant="outline"
                                className="text-[10px] px-1.5 py-0 border-slate-200 text-slate-600"
                              >
                                {model}
                              </Badge>
                            ))}
                          </div>
                        </td>
                      </tr>

                      {/* Expandable Ineligible Detail Row */}
                      {isExpanded && (
                        <tr className="bg-red-50/30 border-b border-red-100">
                          <td colSpan={8} className="py-3 px-6 space-y-2">
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                              <div>
                                <div className="text-[11px] font-semibold text-slate-700 mb-1 flex items-center gap-1">
                                  <Dna className="h-3.5 w-3.5 text-indigo-600" />
                                  Amino Acid Sequence ({candidate.sequence_length} aa):
                                </div>
                                <pre className="p-2 rounded bg-white border border-slate-200 text-[11px] font-mono text-slate-800 break-all whitespace-pre-wrap select-all max-h-20 overflow-y-auto">
                                  {candidate.sequence}
                                </pre>
                              </div>

                              <div>
                                <div className="text-[11px] font-semibold text-slate-700 mb-1 flex items-center gap-1">
                                  <Layers className="h-3.5 w-3.5 text-red-600" />
                                  Provenance & Exclusion Details:
                                </div>
                                <div className="p-2 rounded bg-white border border-slate-200 text-[11px] text-slate-600 space-y-1">
                                  <div>
                                    <strong>Reason:</strong> {candidate.exclusion_reason ?? 'Excluded by complete-case eligibility criteria.'}
                                  </div>
                                  {candidate.aggregated_candidate_ids.length > 0 && (
                                    <div>
                                      <strong>Collapsed IDs:</strong>{' '}
                                      {candidate.aggregated_candidate_ids.join(', ')}
                                    </div>
                                  )}
                                  <div className="text-[10px] text-slate-400">
                                    Scientific guardrail: missing predictions cannot be imputed or ranked as zero.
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

