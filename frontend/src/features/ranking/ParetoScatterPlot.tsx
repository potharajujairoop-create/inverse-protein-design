import React, { useState, useMemo } from 'react';
import {
  ResponsiveContainer,
  ScatterChart,
  Scatter,
  XAxis,
  YAxis,
  ZAxis,
  Tooltip,
  Legend,
  CartesianGrid,
  TooltipProps,
} from 'recharts';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { TrendingUp, Layers, AlertCircle } from 'lucide-react';
import type { RankingCandidateOutput } from '@/types/ranking';
import {
  getProfileById,
  getDefaultProfileId,
  OBJECTIVE_SOLUBILITY,
  OBJECTIVE_MELTING_TEMPERATURE,
  OBJECTIVE_MEAN_PLDDT,
  OBJECTIVE_FIXED_ALIGNMENT_TM_SCORE,
} from '@/config/rankingProfiles';
import { formatObjectiveValue } from './ParetoFrontTable';

export interface ParetoScatterPlotProps {
  candidates: RankingCandidateOutput[];
  profileId?: string;
}

export interface ScatterPointData {
  candidateId: string;
  sequence: string;
  sequenceLength: number;
  paretoRank: number;
  xVal: number;
  yVal: number;
  rawObjectives: Record<string, number | null>;
  occurrenceCount: number;
  isDuplicate: boolean;
  sourceModels: string[];
  aggregatedIds: string[];
}

export const FRONT_COLORS: Record<number, string> = {
  1: '#059669', // Emerald
  2: '#2563eb', // Blue
  3: '#d97706', // Amber
  4: '#7c3aed', // Purple
  5: '#db2777', // Pink
};

export function getFrontColor(rank: number): string {
  return FRONT_COLORS[rank] || '#64748b'; // Slate fallback for higher fronts
}

export const FRONT_SHAPES: Record<number, 'circle' | 'triangle' | 'square' | 'diamond' | 'star'> = {
  1: 'circle',
  2: 'triangle',
  3: 'square',
  4: 'diamond',
  5: 'star',
};

export function getFrontShape(rank: number): 'circle' | 'triangle' | 'square' | 'diamond' | 'star' {
  return FRONT_SHAPES[rank] || 'diamond';
}

export const ALL_SELECTABLE_OBJECTIVE_KEYS = [
  'solubility',
  'melting_temperature',
  'mean_plddt',
  'fixed_alignment_tm_score',
] as const;

export type SelectableObjectiveKey = typeof ALL_SELECTABLE_OBJECTIVE_KEYS[number];

/**
 * Resolves the prescribed default X and Y axis objective keys for a given profile ID.
 * Profile A: X = melting_temperature, Y = solubility
 * Profile B: X = fixed_alignment_tm_score, Y = mean_plddt
 * Profile C: X = melting_temperature, Y = solubility (default 2D projection)
 */
export function getDefaultAxesForProfile(profileId: string): { xAxisKey: string; yAxisKey: string } | undefined {
  switch (profileId) {
    case 'profile_a_biophysical':
      return { xAxisKey: 'melting_temperature', yAxisKey: 'solubility' };
    case 'profile_b_structural':
      return { xAxisKey: 'fixed_alignment_tm_score', yAxisKey: 'mean_plddt' };
    case 'profile_c_combined':
      return { xAxisKey: 'melting_temperature', yAxisKey: 'solubility' };
    default:
      return undefined;
  }
}

/**
 * Validates that an axis selection does not choose duplicate objectives.
 */
export function validateAxisSelection(
  xAxisKey: string,
  yAxisKey: string,
  allowedKeys: string[] = ALL_SELECTABLE_OBJECTIVE_KEYS as unknown as string[]
): { isValid: boolean; error?: string } {
  if (xAxisKey === yAxisKey) {
    return { isValid: false, error: 'X-axis and Y-axis must display distinct objectives.' };
  }
  if (!allowedKeys.includes(xAxisKey) || !allowedKeys.includes(yAxisKey)) {
    return { isValid: false, error: 'Selected objective key is not registered in the profile.' };
  }
  return { isValid: true };
}

/**
 * Retrieves the short readable display name for an objective key.
 */
export function getObjectiveShortName(objKey: string): string {
  switch (objKey) {
    case 'solubility':
      return 'NetSolP Solubility';
    case 'melting_temperature':
      return 'TmProt Melting Temp';
    case 'mean_plddt':
      return 'ESMFold Mean pLDDT';
    case 'fixed_alignment_tm_score':
      return 'Fixed-alignment TM-like Score';
    default:
      return objKey;
  }
}

/**
 * Retrieves the descriptive axis label with unit and optimization direction read from objective definitions.
 */
export function getObjectiveAxisLabel(objKey: string, orientation: 'x' | 'y'): string {
  const registeredObjectives = [
    OBJECTIVE_SOLUBILITY,
    OBJECTIVE_MELTING_TEMPERATURE,
    OBJECTIVE_MEAN_PLDDT,
    OBJECTIVE_FIXED_ALIGNMENT_TM_SCORE,
  ];
  const matched = registeredObjectives.find((o) => o.name === objKey);
  const direction = matched?.direction ?? 'maximize';
  const dirWord = direction === 'minimize' ? 'Minimize' : 'Maximize';
  const arrow =
    direction === 'minimize'
      ? orientation === 'x'
        ? `[${dirWord} ←]`
        : `[${dirWord} ↓]`
      : orientation === 'x'
        ? `[${dirWord} →]`
        : `[${dirWord} ↑]`;
  switch (objKey) {
    case 'solubility':
      return `NetSolP Solubility Propensity ${arrow}`;
    case 'melting_temperature':
      return `TmProt Melting Temperature Tm (°C) ${arrow}`;
    case 'mean_plddt':
      return `ESMFold Mean pLDDT (0–100) ${arrow}`;
    case 'fixed_alignment_tm_score':
      return `Fixed-alignment TM-like Score (0–1) ${arrow}`;
    default:
      return `${objKey} ${arrow}`;
  }
}

/**
 * Pure helper to compute numerical axis domains with defensive padding.
 * Enforces [0, 1] for unit-scale metrics, [0, 100] for pLDDT, and data-derived domains for melting temperature.
 * Defensively handles constant-value datasets, empty arrays, and non-finite boundaries.
 */
export function computeScatterAxisDomain(
  values: number[],
  objKey: string
): [number, number] {
  const validVals = values.filter((v) => typeof v === 'number' && Number.isFinite(v));

  if (validVals.length === 0) {
    if (objKey === 'solubility' || objKey === 'fixed_alignment_tm_score') return [0, 1];
    if (objKey === 'mean_plddt') return [0, 100];
    if (objKey === 'melting_temperature') return [30, 90];
    return [0, 1];
  }

  const minVal = Math.min(...validVals);
  const maxVal = Math.max(...validVals);

  // Constant-value handling (prevents collapsed zero-width domain)
  if (minVal === maxVal) {
    switch (objKey) {
      case 'solubility':
      case 'fixed_alignment_tm_score':
        return [0, 1];
      case 'mean_plddt':
        return [0, 100];
      case 'melting_temperature':
      default: {
        const lower = Math.floor(minVal - 2);
        const upper = Math.ceil(maxVal + 2);
        return [lower, upper];
      }
    }
  }

  switch (objKey) {
    case 'solubility':
    case 'fixed_alignment_tm_score': {
      const pad = Math.max(0.02, (maxVal - minVal) * 0.08);
      const lower = Math.max(0, parseFloat((minVal - pad).toFixed(2)));
      const upper = Math.min(1.0, parseFloat((maxVal + pad).toFixed(2)));
      return [lower, upper];
    }
    case 'mean_plddt': {
      const pad = Math.max(1.0, (maxVal - minVal) * 0.08);
      const lower = Math.max(0, parseFloat((minVal - pad).toFixed(1)));
      const upper = Math.min(100.0, parseFloat((maxVal + pad).toFixed(1)));
      return [lower, upper];
    }
    case 'melting_temperature':
    default: {
      const pad = Math.max(2, (maxVal - minVal) * 0.08);
      const lower = Math.floor(minVal - pad);
      const upper = Math.ceil(maxVal + pad);
      return [lower, upper];
    }
  }
}

/**
 * Determines whether a candidate is plottable in 2D space for the selected axes.
 * Strictly requires positive integer Pareto rank and finite numbers for both X and Y.
 * Preserves 0.0 as a valid coordinate.
 */
export function isPlottablePoint(
  c: RankingCandidateOutput,
  xAxisKey: string,
  yAxisKey: string
): boolean {
  if (c.eligibility_status !== 'eligible') return false;
  if (typeof c.pareto_rank !== 'number' || c.pareto_rank <= 0 || !Number.isInteger(c.pareto_rank)) {
    return false;
  }
  const rawX = c.raw_objectives?.[xAxisKey];
  const rawY = c.raw_objectives?.[yAxisKey];
  return (
    typeof rawX === 'number' &&
    Number.isFinite(rawX) &&
    typeof rawY === 'number' &&
    Number.isFinite(rawY)
  );
}

interface CustomTooltipProps extends TooltipProps<number, string> {
  xAxisKey: string;
  yAxisKey: string;
  effectiveProfileId: string;
}

const DynamicScatterTooltip: React.FC<CustomTooltipProps> = ({
  active,
  payload,
  xAxisKey,
  yAxisKey,
  effectiveProfileId,
}) => {
  if (active && payload && payload.length) {
    const data = payload[0].payload as ScatterPointData;
    return (
      <div className="rounded-lg border border-slate-200 bg-white/95 p-3 shadow-md backdrop-blur-xs text-xs max-w-xs space-y-1.5 z-50">
        <div className="flex items-center justify-between border-b border-slate-100 pb-1.5">
          <span className="font-mono font-semibold text-slate-900 truncate max-w-[170px]" title={data.candidateId}>
            {data.candidateId}
          </span>
          <Badge
            variant={data.paretoRank === 1 ? 'success' : 'outline'}
            className="text-[10px] font-mono px-1.5 py-0"
          >
            Front {data.paretoRank}
          </Badge>
        </div>

        <div className="space-y-1 pt-0.5">
          <div className="flex justify-between items-center text-slate-600">
            <span>{getObjectiveShortName(xAxisKey)} (X):</span>
            <span className="font-mono font-semibold text-slate-900">
              {formatObjectiveValue(data.xVal, xAxisKey)}
            </span>
          </div>

          <div className="flex justify-between items-center text-slate-600">
            <span>{getObjectiveShortName(yAxisKey)} (Y):</span>
            <span className="font-mono font-semibold text-slate-900">
              {formatObjectiveValue(data.yVal, yAxisKey)}
            </span>
          </div>

          {/* If Profile C, show the other 2 objectives as context */}
          {effectiveProfileId === 'profile_c_combined' && (
            <div className="pt-1 border-t border-slate-100 text-[10px] text-slate-500 space-y-0.5">
              <span className="text-slate-400 block font-medium">Other 4D Objectives:</span>
              {ALL_SELECTABLE_OBJECTIVE_KEYS.filter((k) => k !== xAxisKey && k !== yAxisKey).map((otherKey) => (
                <div key={otherKey} className="flex justify-between items-center">
                  <span>{getObjectiveShortName(otherKey)}:</span>
                  <span className="font-mono text-slate-700">
                    {formatObjectiveValue(data.rawObjectives?.[otherKey], otherKey)}
                  </span>
                </div>
              ))}
            </div>
          )}

          <div className="flex justify-between items-center text-slate-600 pt-0.5 border-t border-slate-100">
            <span>Sequence Length:</span>
            <span className="font-mono text-slate-700">{data.sequenceLength} aa</span>
          </div>

          {data.isDuplicate && (
            <div className="flex justify-between items-center text-indigo-700 font-medium">
              <span>Sampled Occurrences:</span>
              <span className="font-mono">{data.occurrenceCount}x</span>
            </div>
          )}

          {data.sourceModels.length > 0 && (
            <div className="pt-0.5 text-[10px] text-slate-500">
              <span>Generators: {data.sourceModels.join(', ')}</span>
            </div>
          )}
        </div>
      </div>
    );
  }
  return null;
};

export const ParetoScatterPlot: React.FC<ParetoScatterPlotProps> = ({ candidates, profileId }) => {
  const effectiveProfileId = profileId ?? getDefaultProfileId();
  const profile = getProfileById(effectiveProfileId);
  const defaultAxes = getDefaultAxesForProfile(effectiveProfileId);

  // Profile C dynamic axis state (defaulting to melting_temperature and solubility)
  const [profileCXKey, setProfileCXKey] = useState<string>('melting_temperature');
  const [profileCYKey, setProfileCYKey] = useState<string>('solubility');

  // Active axes resolved safely per profile:
  // For Profile A: strictly melting_temperature (X) & solubility (Y)
  // For Profile B: strictly fixed_alignment_tm_score (X) & mean_plddt (Y)
  // For Profile C: user-selected profileCXKey & profileCYKey (guaranteed distinct)
  const activeXKey = useMemo(() => {
    if (effectiveProfileId === 'profile_c_combined') {
      return profileCXKey;
    }
    return defaultAxes?.xAxisKey ?? 'melting_temperature';
  }, [effectiveProfileId, profileCXKey, defaultAxes]);

  const activeYKey = useMemo(() => {
    if (effectiveProfileId === 'profile_c_combined') {
      return profileCYKey;
    }
    return defaultAxes?.yAxisKey ?? 'solubility';
  }, [effectiveProfileId, profileCYKey, defaultAxes]);

  const handleXAxisChange = (newKey: string) => {
    if (newKey !== activeYKey) {
      setProfileCXKey(newKey);
    }
  };

  const handleYAxisChange = (newKey: string) => {
    if (newKey !== activeXKey) {
      setProfileCYKey(newKey);
    }
  };

  // Filter eligible candidates
  const eligibleCandidates = useMemo(() => {
    return candidates.filter(
      (c) => c.eligibility_status === 'eligible' && typeof c.pareto_rank === 'number' && c.pareto_rank > 0
    );
  }, [candidates]);

  // Filter only eligible candidates with valid finite numerical scores for both active objectives
  const plottablePoints = useMemo(() => {
    return eligibleCandidates
      .filter((c) => isPlottablePoint(c, activeXKey, activeYKey))
      .map((c) => ({
        candidateId: c.candidate_id,
        sequence: c.sequence,
        sequenceLength: c.sequence_length,
        paretoRank: c.pareto_rank!,
        xVal: c.raw_objectives[activeXKey]!,
        yVal: c.raw_objectives[activeYKey]!,
        rawObjectives: c.raw_objectives,
        occurrenceCount: c.occurrence_count,
        isDuplicate: c.is_duplicate,
        sourceModels: c.source_models,
        aggregatedIds: c.aggregated_candidate_ids,
      }));
  }, [eligibleCandidates, activeXKey, activeYKey]);

  // Group by Pareto Front
  const frontGroups = useMemo(() => {
    const groups: Record<number, ScatterPointData[]> = {};
    for (const point of plottablePoints) {
      if (!groups[point.paretoRank]) {
        groups[point.paretoRank] = [];
      }
      groups[point.paretoRank].push(point);
    }
    return Object.entries(groups)
      .map(([rankStr, items]) => ({
        rank: Number(rankStr),
        items,
      }))
      .sort((a, b) => a.rank - b.rank);
  }, [plottablePoints]);

  // Compute dynamic domain bounds with defensive padding
  const xDomain = useMemo(() => {
    return computeScatterAxisDomain(
      plottablePoints.map((p) => p.xVal),
      activeXKey
    );
  }, [plottablePoints, activeXKey]);

  const yDomain = useMemo(() => {
    return computeScatterAxisDomain(
      plottablePoints.map((p) => p.yVal),
      activeYKey
    );
  }, [plottablePoints, activeYKey]);

  if (!profile) {
    return (
      <Card className="border-amber-300 bg-amber-50/90 text-amber-950 shadow-xs mb-6 p-4">
        <div className="flex items-center gap-2 font-semibold text-amber-900 text-sm">
          <AlertCircle className="h-4 w-4 text-amber-600" />
          Invalid Ranking Profile
        </div>
        <p className="text-xs text-amber-800 mt-1">
          The ranking profile "{effectiveProfileId}" is not recognized in the profile registry. Unable to determine scatter plot axes.
        </p>
      </Card>
    );
  }

  const unplottableCount = eligibleCandidates.length - plottablePoints.length;

  if (plottablePoints.length === 0) {
    return (
      <Card className="border-slate-200 shadow-xs mb-6">
        <CardHeader className="pb-3 border-b border-slate-100 bg-slate-50/50">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
            <div>
              <CardTitle className="text-sm font-semibold text-slate-800 flex items-center gap-2">
                <TrendingUp className="h-4 w-4 text-slate-400" />
                Pareto Objective Space Visualization
              </CardTitle>
              <CardDescription className="text-xs text-slate-500 mt-0.5">
                {profile.name} objective trade-off space ({getObjectiveShortName(activeXKey)} vs {getObjectiveShortName(activeYKey)}).
              </CardDescription>
            </div>
            {effectiveProfileId === 'profile_c_combined' && (
              <div className="flex flex-wrap items-center gap-2">
                <div className="flex items-center gap-1.5 text-xs text-slate-600">
                  <span className="font-medium text-slate-500">X-Axis:</span>
                  <select
                    value={activeXKey}
                    onChange={(e) => handleXAxisChange(e.target.value)}
                    className="h-7 px-2 py-0 text-xs font-medium rounded border border-slate-200 bg-white text-slate-800 shadow-xs focus:outline-hidden focus:ring-1 focus:ring-indigo-500"
                  >
                    {ALL_SELECTABLE_OBJECTIVE_KEYS.map((key) => (
                      <option key={key} value={key} disabled={key === activeYKey}>
                        {getObjectiveShortName(key)} {key === activeYKey ? '(in use on Y)' : ''}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="flex items-center gap-1.5 text-xs text-slate-600">
                  <span className="font-medium text-slate-500">Y-Axis:</span>
                  <select
                    value={activeYKey}
                    onChange={(e) => handleYAxisChange(e.target.value)}
                    className="h-7 px-2 py-0 text-xs font-medium rounded border border-slate-200 bg-white text-slate-800 shadow-xs focus:outline-hidden focus:ring-1 focus:ring-indigo-500"
                  >
                    {ALL_SELECTABLE_OBJECTIVE_KEYS.map((key) => (
                      <option key={key} value={key} disabled={key === activeXKey}>
                        {getObjectiveShortName(key)} {key === activeXKey ? '(in use on X)' : ''}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            )}
          </div>
        </CardHeader>
        <CardContent className="py-12 text-center text-slate-400 text-xs">
          <Layers className="h-8 w-8 mx-auto text-slate-300 mb-2" />
          No eligible candidates with complete valid numerical predictions for both selected axes ({getObjectiveShortName(activeXKey)} and {getObjectiveShortName(activeYKey)}) to plot.
        </CardContent>
      </Card>
    );
  }

  return (
    <Card className="border-slate-200 shadow-xs mb-6">
      <CardHeader className="pb-3 border-b border-slate-100 bg-slate-50/50">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <CardTitle className="text-sm font-semibold text-slate-900 flex items-center gap-2">
              <TrendingUp className="h-4 w-4 text-indigo-600" />
              Pareto Objective Space Scatter Plot
            </CardTitle>
            <CardDescription className="text-xs text-slate-500 mt-0.5">
              {profile.name} trade-off space ({getObjectiveShortName(activeXKey)} vs {getObjectiveShortName(activeYKey)}). Top-right region represents optimal trade-offs (both axes maximized).
            </CardDescription>
          </div>

          <div className="flex flex-col sm:flex-row sm:items-center gap-3">
            {/* Axis Selectors for Profile C (Combined Four-Objective) */}
            {effectiveProfileId === 'profile_c_combined' && (
              <div className="flex flex-wrap items-center gap-2 bg-white px-2 py-1 rounded border border-slate-200 shadow-2xs">
                <div className="flex items-center gap-1.5 text-xs text-slate-600">
                  <span className="font-medium text-slate-500 text-[11px]">X:</span>
                  <select
                    value={activeXKey}
                    onChange={(e) => handleXAxisChange(e.target.value)}
                    className="h-6 px-1.5 py-0 text-[11px] font-medium rounded border border-slate-200 bg-white text-slate-800 focus:outline-hidden focus:ring-1 focus:ring-indigo-500"
                    title="Select X-Axis projection objective"
                  >
                    {ALL_SELECTABLE_OBJECTIVE_KEYS.map((key) => (
                      <option key={key} value={key} disabled={key === activeYKey}>
                        {getObjectiveShortName(key)} {key === activeYKey ? '(on Y)' : ''}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="flex items-center gap-1.5 text-xs text-slate-600">
                  <span className="font-medium text-slate-500 text-[11px]">Y:</span>
                  <select
                    value={activeYKey}
                    onChange={(e) => handleYAxisChange(e.target.value)}
                    className="h-6 px-1.5 py-0 text-[11px] font-medium rounded border border-slate-200 bg-white text-slate-800 focus:outline-hidden focus:ring-1 focus:ring-indigo-500"
                    title="Select Y-Axis projection objective"
                  >
                    {ALL_SELECTABLE_OBJECTIVE_KEYS.map((key) => (
                      <option key={key} value={key} disabled={key === activeXKey}>
                        {getObjectiveShortName(key)} {key === activeXKey ? '(on X)' : ''}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
            )}

            {/* Plotted Points Counter Badge */}
            <div className="flex flex-wrap items-center gap-1.5 text-xs">
              <span className="text-[11px] text-slate-500 font-medium">Plotted Points:</span>
              <Badge variant="navy" className="text-[10px] font-mono">
                {plottablePoints.length} of {eligibleCandidates.length} Eligible Candidates
              </Badge>
              {unplottableCount > 0 && (
                <Badge variant="outline" className="text-[10px] text-amber-700 border-amber-300 bg-amber-50 font-mono">
                  {unplottableCount} excluded (missing selected axis metrics)
                </Badge>
              )}
            </div>
          </div>
        </div>
      </CardHeader>

      <CardContent className="pt-4">
        {/* Profile C 2D Projection Notice */}
        {effectiveProfileId === 'profile_c_combined' && (
          <div className="mb-3 p-2.5 rounded-md bg-amber-50/80 border border-amber-200 text-[11px] text-amber-900 leading-relaxed">
            <strong>2D Projection Notice:</strong> This chart displays a two-dimensional projection of a four-objective Pareto space. Candidates on Front 1 are non-dominated across all four objectives, but may appear visually dominated in this two-dimensional projection because trade-offs in the other objectives are not displayed.
          </div>
        )}

        <div className="w-full h-80 sm:h-96">
          <ResponsiveContainer width="100%" height="100%">
            <ScatterChart margin={{ top: 20, right: 30, bottom: 25, left: 20 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
              <XAxis
                type="number"
                dataKey="xVal"
                name={getObjectiveShortName(activeXKey)}
                domain={xDomain}
                tick={{ fontSize: 11, fill: '#64748b' }}
                label={{
                  value: getObjectiveAxisLabel(activeXKey, 'x'),
                  position: 'bottom',
                  offset: 10,
                  fontSize: 11,
                  fill: '#334155',
                  fontWeight: 500,
                }}
              />
              <YAxis
                type="number"
                dataKey="yVal"
                name={getObjectiveShortName(activeYKey)}
                domain={yDomain}
                tick={{ fontSize: 11, fill: '#64748b' }}
                label={{
                  value: getObjectiveAxisLabel(activeYKey, 'y'),
                  angle: -90,
                  position: 'left',
                  offset: 5,
                  fontSize: 11,
                  fill: '#334155',
                  fontWeight: 500,
                }}
              />
              <ZAxis range={[60, 60]} />
              <Tooltip
                content={
                  <DynamicScatterTooltip
                    xAxisKey={activeXKey}
                    yAxisKey={activeYKey}
                    effectiveProfileId={effectiveProfileId}
                  />
                }
                cursor={{ strokeDasharray: '3 3' }}
              />
              <Legend
                verticalAlign="top"
                align="right"
                wrapperStyle={{ paddingBottom: 10, fontSize: 11 }}
              />

              {frontGroups.map(({ rank, items }) => (
                <Scatter
                  key={rank}
                  name={rank === 1 ? 'Front 1 (Pareto Optimal)' : `Front ${rank}`}
                  data={items}
                  fill={getFrontColor(rank)}
                  fillOpacity={0.8}
                  shape={getFrontShape(rank)}
                />
              ))}
            </ScatterChart>
          </ResponsiveContainer>
        </div>

        {/* Informational Guidance */}
        <div className="mt-2 p-2.5 rounded-md bg-slate-50 border border-slate-200/80 flex items-start gap-2 text-[11px] text-slate-600">
          <div className="leading-relaxed">
            <strong>Pareto Front Interpretation:</strong> Front 1 (green circles) represents the non-dominated Pareto frontier:
            no candidate on Front 1 can be improved in one objective without sacrificing another.
            Points represent unique coalesced sequences; duplicate occurrences are aggregated into single coordinates. Semi-transparent circles indicate overlapping candidate coordinates. Values are computational predictions derived via in silico models.
          </div>
        </div>
      </CardContent>
    </Card>
  );
};

export default ParetoScatterPlot;
