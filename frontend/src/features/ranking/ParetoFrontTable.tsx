import React, { useState, useMemo } from 'react';
import { Link } from 'react-router-dom';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import {
  ListOrdered,
  ChevronDown,
  ChevronRight,
  Copy,
  Check,
  Dna,
  Layers,
  ShieldCheck,
  ArrowUpDown,
  ArrowUp,
  ArrowDown,
  ExternalLink,
  Info,
  RotateCcw,
  AlertCircle,
  Sparkles,
} from 'lucide-react';
import type { RankingCandidateOutput, ObjectiveDefinition, ParetoRankingResponse } from '@/types/ranking';
import {
  getObjectivesForProfile,
  getDefaultProfileId,
  getProfileById,
} from '@/config/rankingProfiles';
import WhyOptimalModal, { type WhyOptimalCandidateContext } from './WhyOptimalModal';
import { getDirectionBadgeMeta } from './paretoTransparencyUtils';
import { useCopyFeedback } from '@/features/candidates/useCopyFeedback';

export interface ParetoFrontTableProps {
  candidates: RankingCandidateOutput[];
  generationId?: string;
  profileId?: string;
  rankingData?: ParetoRankingResponse | null;
  surface?: 'light' | 'dark';
}

export type RegisteredObjectiveKey =
  | 'solubility'
  | 'melting_temperature'
  | 'mean_plddt'
  | 'fixed_alignment_tm_score';

export type SortField = 'default' | RegisteredObjectiveKey;
export type SortDirection = 'asc' | 'desc';

/**
 * Pure, presentation-only objective value formatting helper.
 * Strictly checks `typeof value === 'number' && Number.isFinite(value)`.
 * Preserves zero as a valid numerical value without coercion to '—'.
 */
export function formatObjectiveValue(
  value: number | null | undefined,
  objectiveKey: string
): string {
  if (typeof value !== 'number' || !Number.isFinite(value)) {
    return '—';
  }
  switch (objectiveKey) {
    case 'solubility':
      return value.toFixed(4);
    case 'melting_temperature':
      return `${value.toFixed(2)} °C`;
    case 'mean_plddt':
      return value.toFixed(2);
    case 'fixed_alignment_tm_score':
      return value.toFixed(4);
    default:
      return value.toFixed(2);
  }
}

/**
 * Objective table header display label helper.
 */
export function getObjectiveColumnLabel(obj: ObjectiveDefinition): string {
  switch (obj.name) {
    case 'solubility':
      return 'NetSolP Solubility';
    case 'melting_temperature':
      return 'TmProt Melting Temp (°C)';
    case 'mean_plddt':
      return 'ESMFold Mean pLDDT';
    case 'fixed_alignment_tm_score':
      return 'Fixed-alignment TM-like Score';
    default:
      return obj.unit && obj.unit !== 'dimensionless'
        ? `${obj.display_name} (${obj.unit})`
        : obj.display_name;
  }
}

/**
 * Objective table header tooltip / title helper.
 */
export function getObjectiveColumnTooltip(obj: ObjectiveDefinition): string {
  switch (obj.name) {
    case 'solubility':
      return 'Click to toggle sorting by NetSolP aqueous solubility propensity [0.0, 1.0]';
    case 'melting_temperature':
      return 'Click to toggle sorting by TmProt predicted melting temperature (°C)';
    case 'mean_plddt':
      return 'Click to toggle sorting by ESMFold mean pLDDT confidence score [0.0, 100.0]';
    case 'fixed_alignment_tm_score':
      return 'Click to toggle sorting by Fixed-alignment TM-like structural score [0.0, 1.0] (fixed sequence-aligned residue pairs after Kabsch superposition; distinct from dynamic-programming TM-align)';
    default:
      return `Click to toggle sorting by ${obj.display_name}`;
  }
}

/**
 * Pure candidate sort comparator.
 * Enforces canonical Pareto ordering for 'default', descending first for objectives,
 * pushes null/undefined/NaN/infinite values to bottom in both directions,
 * preserves zero as valid, and tie-breaks deterministically by pareto_rank asc then candidate_id asc.
 */
export function compareCandidatesBySort(
  a: RankingCandidateOutput,
  b: RankingCandidateOutput,
  sortField: SortField,
  sortDirection: SortDirection
): number {
  if (sortField === 'default') {
    const rankDiff = (a.pareto_rank ?? 999) - (b.pareto_rank ?? 999);
    if (rankDiff !== 0) return rankDiff;
    return a.candidate_id.localeCompare(b.candidate_id);
  }

  const rawA = a.raw_objectives?.[sortField];
  const rawB = b.raw_objectives?.[sortField];

  const isValidA = typeof rawA === 'number' && Number.isFinite(rawA);
  const isValidB = typeof rawB === 'number' && Number.isFinite(rawB);

  // If both missing/invalid: tie-break by pareto_rank then candidate_id
  if (!isValidA && !isValidB) {
    const rankDiff = (a.pareto_rank ?? 999) - (b.pareto_rank ?? 999);
    if (rankDiff !== 0) return rankDiff;
    return a.candidate_id.localeCompare(b.candidate_id);
  }

  // Missing values always sort last in both directions
  if (!isValidA) return 1;
  if (!isValidB) return -1;

  // Both are valid finite numbers
  const diff =
    sortDirection === 'asc'
      ? (rawA as number) - (rawB as number)
      : (rawB as number) - (rawA as number);
  if (diff !== 0) return diff;

  // Deterministic tie-breaking for equal values:
  // 1. Pareto rank ascending
  // 2. Candidate ID ascending
  const rankDiff = (a.pareto_rank ?? 999) - (b.pareto_rank ?? 999);
  if (rankDiff !== 0) return rankDiff;
  return a.candidate_id.localeCompare(b.candidate_id);
}

export const ParetoFrontTable: React.FC<ParetoFrontTableProps> = ({
  candidates,
  generationId,
  profileId,
  rankingData,
  surface = 'dark',
}) => {
  const [selectedFront, setSelectedFront] = useState<number | 'all'>('all');
  const [expandedCandidates, setExpandedCandidates] = useState<Set<string>>(new Set());
  const { copyText, getStatus } = useCopyFeedback(2000);
  const [whyOptimalTarget, setWhyOptimalTarget] = useState<WhyOptimalCandidateContext | null>(null);
  const isDark = surface === 'dark';

  // Sorting state
  const [sortField, setSortField] = useState<SortField>('default');
  const [sortDirection, setSortDirection] = useState<SortDirection>('desc');

  // Resolve profile metadata from authoritative registry
  const effectiveProfileId = profileId ?? getDefaultProfileId();
  const profile = getProfileById(effectiveProfileId);
  const objectives = useMemo(() => {
    return getObjectivesForProfile(effectiveProfileId) ?? [];
  }, [effectiveProfileId]);

  /**
   * Helper to build fully qualified, URL-encoded navigation URL for Candidate Explorer,
   * preserving generation_id, candidate_id, and active profile_id.
   */
  const buildCandidateExplorerUrl = (candidateId: string) => {
    const params = new URLSearchParams();
    if (generationId) {
      params.set('generation_id', generationId);
    }
    params.set('candidate_id', candidateId);
    if (effectiveProfileId) {
      params.set('profile_id', effectiveProfileId);
    }
    return `/candidates?${params.toString()}`;
  };

  const eligibleCandidates = useMemo(() => {
    return candidates.filter(
      (c) => c.eligibility_status === 'eligible' && c.pareto_rank !== null && c.pareto_rank !== undefined
    );
  }, [candidates]);

  // Group by front
  const frontMap = useMemo(() => {
    const map = new Map<number, RankingCandidateOutput[]>();
    for (const c of eligibleCandidates) {
      const r = c.pareto_rank!;
      if (!map.has(r)) map.set(r, []);
      map.get(r)!.push(c);
    }
    return map;
  }, [eligibleCandidates]);

  const availableFronts = useMemo(() => {
    return Array.from(frontMap.keys()).sort((a, b) => a - b);
  }, [frontMap]);

  // Front-filtered subset (does NOT modify or recalculate ranking values)
  const filteredCandidates = useMemo(() => {
    if (selectedFront === 'all') {
      return eligibleCandidates;
    }
    return frontMap.get(selectedFront) || [];
  }, [selectedFront, eligibleCandidates, frontMap]);

  // Client-side sorting for display using compareCandidatesBySort
  const displayedCandidates = useMemo(() => {
    return [...filteredCandidates].sort((a, b) =>
      compareCandidatesBySort(a, b, sortField, sortDirection)
    );
  }, [filteredCandidates, sortField, sortDirection]);

  const handleSort = (field: RegisteredObjectiveKey) => {
    if (sortField === field) {
      if (sortDirection === 'desc') {
        setSortDirection('asc');
      } else {
        setSortField('default');
        setSortDirection('desc');
      }
    } else {
      setSortField(field);
      setSortDirection('desc');
    }
  };

  const resetSort = () => {
    setSortField('default');
    setSortDirection('desc');
  };

  const toggleExpand = (id: string) => {
    setExpandedCandidates((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const handleCopy = (text: string, id: string) => {
    void copyText(id, text);
  };

  if (!profile) {
    return (
      <Card className="border-amber-500/40 bg-amber-950/25 text-amber-100 shadow-lg mb-6 p-4">
        <div className="flex items-center gap-2 font-semibold text-amber-200 text-sm">
          <AlertCircle className="h-4 w-4 text-amber-400" aria-hidden="true" />
          Invalid Ranking Profile
        </div>
        <p className="text-xs text-amber-100/85 mt-1">
          The ranking profile "{effectiveProfileId}" is not recognized in the profile registry. Unable to determine table columns.
        </p>
      </Card>
    );
  }

  if (eligibleCandidates.length === 0) {
    return null;
  }

  return (
    <Card className="border-slate-800/90 bg-[#0b1426] text-slate-100 shadow-lg mb-6">
      <CardHeader className="pb-3 border-b border-slate-800 bg-[#070e1d]">
        <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-3">
          <div>
            <CardTitle className="text-sm font-semibold text-white flex items-center gap-2">
              <ListOrdered className="h-4 w-4 text-cyan-400" aria-hidden="true" />
              Pareto Ranked Candidates
            </CardTitle>
            <CardDescription className="text-xs text-slate-400 mt-0.5">
              Deterministic canonical ordering: Front 1 (non-dominated), Front 2, etc. {profile.name} objectives: {objectives.map((o) => o.display_name).join(', ')}.
            </CardDescription>
          </div>

          {/* Front Filter Tabs & Sort Controls */}
          <div className="flex flex-wrap items-center gap-1.5 text-xs">
            <span className="text-[11px] text-slate-400 mr-1">Filter Front:</span>
            <Button
              size="sm"
              variant="outline"
              onClick={() => setSelectedFront('all')}
              className={`h-7 px-2.5 text-xs focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                selectedFront === 'all'
                  ? 'border-cyan-500/50 bg-cyan-500/15 text-cyan-200 hover:bg-cyan-500/20'
                  : 'border-slate-700 bg-[#040914] text-slate-300 hover:bg-slate-800 hover:text-white'
              }`}
            >
              All ({eligibleCandidates.length})
            </Button>
            {availableFronts.map((f) => {
              const isActive = selectedFront === f;
              return (
                <Button
                  key={f}
                  size="sm"
                  variant="outline"
                  onClick={() => setSelectedFront(f)}
                  className={`h-7 px-2 text-xs font-mono focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                    isActive
                      ? f === 1
                        ? 'border-emerald-500/60 bg-emerald-500/20 text-emerald-200 hover:bg-emerald-500/25'
                        : 'border-cyan-500/60 bg-cyan-500/15 text-cyan-200 hover:bg-cyan-500/20'
                      : 'border-slate-700 bg-[#040914] text-slate-300 hover:bg-slate-800 hover:text-white'
                  }`}
                >
                  Front {f} ({frontMap.get(f)?.length || 0})
                </Button>
              );
            })}

            {sortField !== 'default' && (
              <Button
                size="sm"
                variant="ghost"
                onClick={resetSort}
                className="h-7 px-2 text-xs text-slate-300 hover:text-white hover:bg-slate-800 gap-1 ml-1 focus-visible:ring-2 focus-visible:ring-cyan-400"
                title="Reset to canonical Pareto front order"
              >
                <RotateCcw className="h-3 w-3" aria-hidden="true" />
                Reset Sort
              </Button>
            )}
          </div>
        </div>
      </CardHeader>

      <CardContent className="p-0">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-slate-800 bg-[#070e1d]/90 text-[10px] font-semibold text-slate-300 uppercase tracking-wider">
                <th className="py-2.5 px-2 w-8"><span className="sr-only">Expand row</span></th>
                <th className="py-2.5 px-2.5 whitespace-nowrap">Front</th>
                <th className="py-2.5 px-2.5 whitespace-nowrap">Candidate ID</th>
                <th className="py-2.5 px-2 whitespace-nowrap">Len</th>
                {/* Dynamic Profile Objective Column Headers */}
                {objectives.map((obj) => {
                  const objKey = obj.name as RegisteredObjectiveKey;
                  const isSorted = sortField === objKey;
                  const dirMeta = getDirectionBadgeMeta(obj.direction, surface);
                  return (
                    <th key={obj.name} className="py-2.5 px-2.5 text-right">
                      <button
                        type="button"
                        onClick={() => handleSort(objKey)}
                        className="inline-flex items-center justify-end gap-1 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 rounded px-1 py-0.5 font-semibold ml-auto text-right leading-tight"
                        title={getObjectiveColumnTooltip(obj)}
                      >
                        <span>{getObjectiveColumnLabel(obj)}</span>
                        <span
                          className={`text-[9px] font-mono normal-case shrink-0 ${
                            obj.direction === 'minimize' ? 'text-amber-300' : 'text-emerald-300'
                          }`}
                        >
                          ({dirMeta.symbol})
                        </span>
                        {isSorted ? (
                          sortDirection === 'desc' ? (
                            <ArrowDown className="h-3 w-3 text-cyan-300 shrink-0" aria-hidden="true" />
                          ) : (
                            <ArrowUp className="h-3 w-3 text-cyan-300 shrink-0" aria-hidden="true" />
                          )
                        ) : (
                          <ArrowUpDown className="h-3 w-3 text-slate-500 shrink-0" aria-hidden="true" />
                        )}
                      </button>
                    </th>
                  );
                })}
                <th className="py-2.5 px-2.5 whitespace-nowrap">Occ</th>
                <th className="py-2.5 px-2.5 whitespace-nowrap">Generators</th>
                <th className="py-2.5 px-2.5 whitespace-nowrap">Detail / Explain</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/80">
              {displayedCandidates.map((candidate) => {
                const isExpanded = expandedCandidates.has(candidate.candidate_id);
                const isOptimal = candidate.pareto_rank === 1;
                const idCopyStatus = getStatus(candidate.candidate_id);
                const seqCopyStatus = getStatus(`seq-${candidate.candidate_id}`);

                return (
                  <React.Fragment key={candidate.candidate_id}>
                    <tr
                      className={`hover:bg-slate-800/40 transition-colors ${
                        isOptimal ? 'bg-emerald-950/15' : ''
                      }`}
                    >
                      <td className="py-2 px-2 text-center">
                        <button
                          type="button"
                          aria-expanded={isExpanded}
                          aria-label={`Toggle details for ${candidate.candidate_id}`}
                          onClick={() => toggleExpand(candidate.candidate_id)}
                          className="text-slate-400 hover:text-cyan-200 p-1 rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                          title="Toggle sequence and occurrence details"
                        >
                          {isExpanded ? (
                            <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                          ) : (
                            <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                          )}
                        </button>
                      </td>

                      <td className="py-2 px-2.5 whitespace-nowrap">
                        <Badge
                          variant={isOptimal ? 'success' : 'outline'}
                          className={`font-mono text-[10px] ${
                            isOptimal
                              ? 'bg-emerald-500/20 text-emerald-200 border-emerald-500/45 font-bold'
                              : 'border-slate-700 bg-slate-900 text-slate-200'
                          }`}
                        >
                          {isOptimal ? 'Front 1 (Optimal)' : `Front ${candidate.pareto_rank}`}
                        </Badge>
                      </td>

                      <td className="py-2 px-2.5 font-mono font-medium text-slate-100 whitespace-nowrap">
                        <div className="flex items-center gap-1.5">
                          {generationId ? (
                            <Link
                              to={buildCandidateExplorerUrl(candidate.candidate_id)}
                              className="text-cyan-300 hover:text-cyan-200 hover:underline rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                              title={`View in Candidate Explorer: ${candidate.candidate_id}`}
                            >
                              {candidate.candidate_id.length > 22
                                ? `${candidate.candidate_id.slice(0, 10)}...${candidate.candidate_id.slice(-8)}`
                                : candidate.candidate_id}
                            </Link>
                          ) : (
                            <span title={candidate.candidate_id}>
                              {candidate.candidate_id.length > 22
                                ? `${candidate.candidate_id.slice(0, 10)}...${candidate.candidate_id.slice(-8)}`
                                : candidate.candidate_id}
                            </span>
                          )}
                          <button
                            type="button"
                            onClick={() => handleCopy(candidate.candidate_id, candidate.candidate_id)}
                            aria-label={`Copy candidate ID ${candidate.candidate_id}`}
                            className="inline-flex items-center gap-1 rounded p-0.5 text-slate-400 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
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

                      <td className="py-2 px-2 text-slate-300 font-mono whitespace-nowrap">
                        {candidate.sequence_length} aa
                      </td>

                      {/* Dynamic Profile Objective Data Cells */}
                      {objectives.map((obj) => {
                        const rawVal = candidate.raw_objectives?.[obj.name];
                        const formatted = formatObjectiveValue(rawVal, obj.name);
                        return (
                          <td
                            key={obj.name}
                            className="py-2 px-2.5 text-right font-mono font-semibold text-white whitespace-nowrap"
                          >
                            {formatted}
                          </td>
                        );
                      })}

                      <td className="py-2 px-2.5 whitespace-nowrap">
                        {candidate.is_duplicate ? (
                          <Badge
                            variant="info"
                            className="text-[10px] font-mono border border-cyan-500/40 bg-cyan-500/15 text-cyan-200"
                          >
                            {candidate.occurrence_count}x Duplicate
                          </Badge>
                        ) : (
                          <span className="text-[11px] text-slate-400 font-mono">1x</span>
                        )}
                      </td>

                      <td className="py-2 px-2.5">
                        <div className="flex flex-wrap gap-1">
                          {candidate.source_models.map((model) => (
                            <Badge
                              key={model}
                              variant="outline"
                              className="text-[10px] px-1.5 py-0 border-slate-700 bg-[#040914] text-slate-200 whitespace-nowrap"
                            >
                              {model}
                            </Badge>
                          ))}
                        </div>
                      </td>

                      <td className="py-2 px-2.5 whitespace-nowrap">
                        <div className="flex items-center gap-2">
                          {isOptimal && (
                            <Button
                              type="button"
                              size="sm"
                              variant="outline"
                              onClick={() =>
                                setWhyOptimalTarget({
                                  candidateId: candidate.candidate_id,
                                  sourceModels: candidate.source_models,
                                  paretoFront: 1,
                                  paretoRank: candidate.pareto_rank ?? 1,
                                  validationStatus:
                                    candidate.eligibility_status === 'eligible'
                                      ? 'Eligible (Verified)'
                                      : candidate.eligibility_status,
                                  occurrenceCount: candidate.occurrence_count,
                                  rawObjectives: candidate.raw_objectives,
                                })
                              }
                              className="h-6 px-2 text-[10px] gap-1 border-emerald-500/45 bg-emerald-500/15 text-emerald-200 hover:bg-emerald-500/25 focus-visible:ring-2 focus-visible:ring-cyan-400"
                            >
                              <Sparkles className="h-3 w-3" aria-hidden="true" />
                              Why Optimal?
                            </Button>
                          )}
                          {generationId ? (
                            <Link
                              to={buildCandidateExplorerUrl(candidate.candidate_id)}
                              className="inline-flex items-center gap-1 text-[11px] text-cyan-300 hover:text-cyan-200 font-medium rounded px-1 py-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                              title={`View ${candidate.candidate_id} in Candidate Explorer`}
                            >
                              Explorer
                              <ExternalLink className="h-3 w-3" aria-hidden="true" />
                            </Link>
                          ) : (
                            <div className="flex items-center gap-1">
                              <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                              <span className="text-[11px] text-emerald-300 font-medium">Verified</span>
                            </div>
                          )}
                        </div>
                      </td>
                    </tr>

                    {/* Expandable Sequence and Detail Row */}
                    {isExpanded && (
                      <tr className="bg-[#070e1d] border-b border-slate-800">
                        <td colSpan={7 + objectives.length} className="py-3.5 px-5 space-y-3">
                          <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
                            {/* Sequence Box */}
                            <div>
                              <div className="flex items-center justify-between mb-1.5 text-[11px] font-semibold text-slate-200">
                                <span className="flex items-center gap-1.5">
                                  <Dna className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                                  Amino Acid Sequence ({candidate.sequence_length} residues):
                                </span>
                                <button
                                  type="button"
                                  onClick={() => handleCopy(candidate.sequence, `seq-${candidate.candidate_id}`)}
                                  className="text-cyan-300 hover:text-cyan-200 flex items-center gap-1 text-[11px] rounded px-1.5 py-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                                >
                                  {seqCopyStatus === 'copied' ? (
                                    <>
                                      <Check className="h-3 w-3 text-emerald-400" aria-hidden="true" />
                                      <span className="text-emerald-300">Copied</span>
                                    </>
                                  ) : seqCopyStatus === 'error' ? (
                                    <>
                                      <AlertCircle className="h-3 w-3 text-rose-400" aria-hidden="true" />
                                      <span className="text-rose-300">Copy failed</span>
                                    </>
                                  ) : (
                                    <>
                                      <Copy className="h-3 w-3" aria-hidden="true" />
                                      <span>Copy Sequence</span>
                                    </>
                                  )}
                                </button>
                              </div>
                              <pre className="p-2.5 rounded-lg bg-[#040914] border border-slate-800 text-[11px] font-mono text-slate-100 break-all whitespace-pre-wrap select-all max-h-24 overflow-y-auto">
                                {candidate.sequence}
                              </pre>
                              <div className="text-[10px] text-slate-400 mt-1 font-mono break-all">
                                SHA-256: {candidate.sequence_sha256}
                              </div>
                            </div>

                            {/* Property & Provenance Details */}
                            <div className="space-y-2">
                              <div className="text-[11px] font-semibold text-slate-200 mb-1 flex items-center justify-between">
                                <span className="flex items-center gap-1.5">
                                  <Layers className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                                  Objective &amp; Provenance Attributes:
                                </span>
                                {generationId && (
                                  <Link
                                    to={buildCandidateExplorerUrl(candidate.candidate_id)}
                                    className="inline-flex items-center gap-1 text-[11px] text-cyan-300 hover:text-cyan-200 rounded px-1 py-0.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                                    title={`View candidate ${candidate.candidate_id} in Candidate Explorer`}
                                  >
                                    View in Explorer
                                    <ExternalLink className="h-3 w-3" aria-hidden="true" />
                                  </Link>
                                )}
                              </div>

                              <div className="p-3 rounded-lg bg-[#040914] border border-slate-800 text-[11px] space-y-2">
                                <div className={`grid grid-cols-1 ${objectives.length > 1 ? 'sm:grid-cols-2' : ''} gap-2.5 pb-2 border-b border-slate-800`}>
                                  {objectives.map((obj) => {
                                    const rawVal = candidate.raw_objectives?.[obj.name];
                                    const formatted = formatObjectiveValue(rawVal, obj.name);
                                    const dirWord = obj.direction === 'minimize' ? 'Minimize' : 'Maximize';
                                    return (
                                      <div key={obj.name}>
                                        <span className="text-slate-400 block text-[10px]">{obj.display_name}:</span>
                                        <span className="font-mono font-semibold text-white">
                                          {formatted}
                                        </span>
                                        <span className="text-[9px] text-slate-400 block">
                                          {obj.name === 'solubility' && `NetSolP v1.0 (${dirWord})`}
                                          {obj.name === 'melting_temperature' && `TmProt ESM-1b (${dirWord})`}
                                          {obj.name === 'mean_plddt' && `ESMFold C-alpha B-factors (${dirWord})`}
                                          {obj.name === 'fixed_alignment_tm_score' && `Kabsch Superposition (${dirWord})`}
                                        </span>
                                      </div>
                                    );
                                  })}
                                </div>

                                <div className="pt-0.5">
                                  <span className="text-slate-400 block text-[10px]">Pareto Front Assignment:</span>
                                  <span className="font-medium text-slate-100">
                                    {isOptimal
                                      ? 'Front 1 — Non-dominated Pareto optimal trade-off'
                                      : `Front ${candidate.pareto_rank} — Dominated by superior fronts`}
                                  </span>
                                </div>

                                {candidate.aggregated_candidate_ids.length > 0 && (
                                  <div className="pt-1.5 border-t border-slate-800">
                                    <span className="text-[10px] text-slate-400 block mb-1">
                                      Aggregated Occurrences ({candidate.occurrence_count}):
                                    </span>
                                    <div className="flex flex-wrap gap-1">
                                      {candidate.aggregated_candidate_ids.map((aggId) => (
                                        <code
                                          key={aggId}
                                          className="px-1.5 py-0.5 rounded bg-slate-900 border border-slate-800 text-slate-200 font-mono text-[10px]"
                                        >
                                          {aggId}
                                        </code>
                                      ))}
                                    </div>
                                  </div>
                                )}

                                {/* Auxiliary structural provenance (when exposed by response metadata for structural profiles) */}
                                {(effectiveProfileId === 'profile_b_structural' || effectiveProfileId === 'profile_c_combined') && (
                                  <div className="pt-1.5 border-t border-slate-800 text-[10px] text-slate-400 space-y-0.5">
                                    <div>
                                      <span className="text-slate-400">Structural Evaluation Basis: </span>
                                      <span className="text-slate-200">Full-length sequence alignment ({candidate.sequence_length} aa). Superposition evaluated via Kabsch algorithm.</span>
                                    </div>
                                    {(() => {
                                      const structMeta =
                                        candidate.provenance_details?.fixed_alignment_tm_score?.raw_metadata ||
                                        candidate.provenance_details?.mean_plddt?.raw_metadata;
                                      const rmsd =
                                        typeof structMeta?.ca_rmsd_angstrom === 'number' && Number.isFinite(structMeta.ca_rmsd_angstrom)
                                          ? structMeta.ca_rmsd_angstrom
                                          : null;
                                      if (rmsd !== null) {
                                        return (
                                          <div>
                                            <span className="text-slate-400">Auxiliary Coordinate Metric (C-alpha RMSD): </span>
                                            <span className="font-mono text-cyan-200">{rmsd.toFixed(3)} Å</span>
                                            <span className="text-slate-400 italic"> (descriptive metric only, not a Pareto objective)</span>
                                          </div>
                                        );
                                      }
                                      return null;
                                    })()}
                                  </div>
                                )}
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

        {/* Dynamic Profile Objective Explanation Card */}
        <div className="p-3.5 bg-[#070e1d] border-t border-slate-800 text-xs text-slate-300 space-y-1.5">
          <div className="font-semibold text-white flex items-center gap-1.5 text-xs">
            <Info className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
            {profile.name} Multi-Objective Ranking Definition &amp; Scientific Principles:
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5 text-[11px] text-slate-300 leading-relaxed">
            <div className="space-y-1">
              {effectiveProfileId === 'profile_a_biophysical' && (
                <>
                  <div>
                    <strong className="text-slate-100">1. NetSolP Aqueous Solubility:</strong> Maximized (range [0.0, 1.0]). Represents computational propensity for soluble expression in <em>E. coli</em>.
                  </div>
                  <div>
                    <strong className="text-slate-100">2. TmProt Melting Temperature:</strong> Maximized in °C. Represents predicted thermal denaturation midpoint temperature.
                  </div>
                </>
              )}
              {effectiveProfileId === 'profile_b_structural' && (
                <>
                  <div>
                    <strong className="text-slate-100">1. ESMFold Mean pLDDT:</strong> Maximized (range [0.0, 100.0]). Mean predicted local distance difference test confidence score extracted from C-alpha atom B-factors (&gt;70 confident, &gt;90 very high confidence).
                  </div>
                  <div>
                    <strong className="text-slate-100">2. Fixed-alignment TM-like Score:</strong> Maximized (range [0.0, 1.0]). Evaluated over fixed sequence-aligned residue pairs after Kabsch superposition against target structure. Strictly distinct from iterative dynamic-programming TM-align.
                  </div>
                </>
              )}
              {effectiveProfileId === 'profile_c_combined' && (
                <>
                  <div>
                    <strong className="text-slate-100">1. NetSolP Solubility:</strong> Maximized [0.0, 1.0] propensity for soluble expression.
                  </div>
                  <div>
                    <strong className="text-slate-100">2. TmProt Melting Temp:</strong> Maximized predicted denaturation midpoint in °C.
                  </div>
                  <div>
                    <strong className="text-slate-100">3. ESMFold Mean pLDDT:</strong> Maximized [0.0, 100.0] structural prediction confidence.
                  </div>
                  <div>
                    <strong className="text-slate-100">4. Fixed-alignment TM-like Score:</strong> Maximized [0.0, 1.0] structural fidelity against target.
                  </div>
                </>
              )}
              {effectiveProfileId !== 'profile_a_biophysical' &&
                effectiveProfileId !== 'profile_b_structural' &&
                effectiveProfileId !== 'profile_c_combined' &&
                objectives.map((obj, i) => (
                  <div key={obj.name}>
                    <strong className="text-slate-100">{i + 1}. {obj.display_name}:</strong> {obj.description}
                  </div>
                ))}
            </div>
            <div className="space-y-1">
              <div>
                <strong className="text-slate-100">Deb&apos;s Fast Non-Dominated Sorting:</strong> Identifies candidates with optimal trade-offs without composite weighting or crowding distance. Front 1 contains candidates not dominated by any other eligible candidate.
              </div>
              <div className="text-slate-400 italic">
                <strong className="text-slate-200 not-italic">Scientific Note:</strong> Values are genuine computational predictions, not wet-lab experimental validation.{' '}
                {effectiveProfileId === 'profile_a_biophysical' &&
                  'Profile A evaluates strictly biophysical predictions without structural RMSD/TM-score.'}
                {effectiveProfileId === 'profile_b_structural' &&
                  'Profile B evaluates structural quality predictions across ESMFold confidence and fixed-alignment TM-like fold fidelity.'}
                {effectiveProfileId === 'profile_c_combined' &&
                  'Profile C evaluates combined biophysical and structural quality predictions simultaneously across four dimensions.'}{' '}
                {profile.is_production_ready
                  ? 'Execution is enabled (production-ready profile).'
                  : 'Execution is disabled because this profile is not marked production-ready.'}
              </div>
            </div>
          </div>
        </div>
      </CardContent>

      <WhyOptimalModal
        open={Boolean(whyOptimalTarget)}
        onOpenChange={(open) => {
          if (!open) setWhyOptimalTarget(null);
        }}
        candidate={whyOptimalTarget}
        rankingData={rankingData}
        selectedProfileId={effectiveProfileId}
        surface={isDark ? 'dark' : 'light'}
      />
    </Card>
  );
};

export default ParetoFrontTable;
