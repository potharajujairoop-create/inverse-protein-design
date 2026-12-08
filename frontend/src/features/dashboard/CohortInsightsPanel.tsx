import React, { useMemo } from 'react';
import { Link } from 'react-router-dom';
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  Legend,
} from 'recharts';
import { BarChart3, FlaskConical, ShieldCheck, Layers } from 'lucide-react';
import type { GenerationTelemetrySummary } from '@/services/apiServices';
import type {
  BaselineGenerationResponse,
  BatchPropertyPredictionResponse,
  GenerationStructuralEvaluationResponse,
} from '@/types/api';
import type { ParetoRankingResponse } from '@/types/ranking';

interface CohortInsightsPanelProps {
  activeGeneration?: GenerationTelemetrySummary['active_generation'];
  recentGenerations: GenerationTelemetrySummary['recent_generations'];
  generationDetail?: BaselineGenerationResponse;
  propertyStatus?: BatchPropertyPredictionResponse;
  structuralEval?: GenerationStructuralEvaluationResponse;
  rankingData?: ParetoRankingResponse;
  isDetailLoading: boolean;
}

interface ChartPoint {
  shortLabel: string;
  generationId: string;
  target: string;
  status: string;
  totalCandidates: number;
  predictedStructures: number;
  evaluatedStructures: number;
}

export const CohortInsightsPanel: React.FC<CohortInsightsPanelProps> = ({
  activeGeneration,
  recentGenerations,
  generationDetail,
  propertyStatus,
  structuralEval,
  rankingData,
  isDetailLoading,
}) => {
  const propertySummary = useMemo(() => {
    if (!propertyStatus || !propertyStatus.items?.length) {
      return null;
    }
    const solScores = propertyStatus.items
      .map((item) =>
        item.solubility?.status === 'predicted' &&
        typeof item.solubility.raw_score === 'number' &&
        Number.isFinite(item.solubility.raw_score)
          ? item.solubility.raw_score
          : null
      )
      .filter((v): v is number => v !== null);

    const tmScores = propertyStatus.items
      .map((item) =>
        item.thermostability?.status === 'predicted' &&
        typeof item.thermostability.raw_score === 'number' &&
        Number.isFinite(item.thermostability.raw_score)
          ? item.thermostability.raw_score
          : null
      )
      .filter((v): v is number => v !== null);

    return {
      solCount: solScores.length,
      meanSol: solScores.length
        ? solScores.reduce((a, b) => a + b, 0) / solScores.length
        : null,
      tmCount: tmScores.length,
      meanTm: tmScores.length
        ? tmScores.reduce((a, b) => a + b, 0) / tmScores.length
        : null,
      tmUnit:
        propertyStatus.items.find((i) => i.thermostability?.units)?.thermostability?.units || '°C',
    };
  }, [propertyStatus]);

  const structuralSummary = useMemo(() => {
    if (!structuralEval || structuralEval.status === 'not_evaluated' || !structuralEval.items?.length) {
      return null;
    }
    const evaluated = structuralEval.items.filter((i) => i.status === 'evaluated');
    if (evaluated.length === 0) return null;

    const plddts = evaluated
      .map((i) => i.mean_plddt)
      .filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
    const tms = evaluated
      .map((i) => i.tm_score)
      .filter((v): v is number => typeof v === 'number' && Number.isFinite(v));
    const rmsds = evaluated
      .map((i) => i.aligned_rmsd)
      .filter((v): v is number => typeof v === 'number' && Number.isFinite(v));

    return {
      evaluatedCount: evaluated.length,
      meanPlddt: plddts.length ? plddts.reduce((a, b) => a + b, 0) / plddts.length : null,
      bestTmScore: tms.length ? Math.max(...tms) : null,
      minRmsd: rmsds.length ? Math.min(...rmsds) : null,
    };
  }, [structuralEval]);

  const chartData = useMemo<ChartPoint[]>(() => {
    return [...recentGenerations]
      .slice(0, 8)
      .reverse()
      .map((gen) => {
        const clean = gen.generation_id.replace(/^gen_/, '');
        return {
          shortLabel: clean.length > 7 ? `#${clean.slice(0, 7)}` : gen.generation_id,
          generationId: gen.generation_id,
          target: gen.target,
          status: gen.status,
          totalCandidates: gen.total_candidates,
          predictedStructures: gen.predicted_structures_count,
          evaluatedStructures: gen.structural_evaluations_count,
        };
      });
  }, [recentGenerations]);

  const encodedActiveId = activeGeneration
    ? encodeURIComponent(activeGeneration.generation_id)
    : null;

  const unavailableBadge = (label: string) => (
    <span className="inline-block rounded border border-slate-800 bg-slate-900/90 px-2 py-0.5 font-mono text-[11px] italic text-slate-400">
      {label}
    </span>
  );

  return (
    <section
      aria-label="Cohort scientific insights and pipeline telemetry chart"
      className="grid grid-cols-1 gap-5 lg:grid-cols-12"
    >
      {/* Left: Read-Only Active Cohort Scientific Insights */}
      <div className="lg:col-span-5 flex flex-col justify-between rounded-xl border border-slate-800/90 bg-[#0b1426]/95 p-5 sm:p-6 shadow-lg shadow-slate-950/35">
        <div>
          <div className="flex items-center justify-between gap-2">
            <div>
              <div className="font-mono text-xs font-semibold uppercase tracking-wider text-cyan-400">
                Cohort Read-Only Snapshot
              </div>
              <h3 className="mt-1 text-lg font-semibold text-white">
                Active Cohort Scientific Summary
              </h3>
            </div>
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-teal-500/25 bg-teal-500/10 text-teal-300">
              <FlaskConical className="h-[18px] w-[18px]" aria-hidden="true" />
            </div>
          </div>

          {!activeGeneration ? (
            <p className="mt-4 text-[13px] text-slate-400">
              No active generation cohort available to inspect.
            </p>
          ) : (
            <div className="mt-5 space-y-3.5 text-xs">
              {/* Inverse Folding & Target Summary */}
              <div className="rounded-lg border border-slate-800/90 bg-[#070e1d]/95 p-3.5">
                <div className="flex items-center justify-between font-mono text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                  <span>Generation Provenance</span>
                  <span className="rounded border border-cyan-500/30 bg-cyan-500/10 px-1.5 py-0.5 text-[10px] text-cyan-300">
                    GET
                  </span>
                </div>
                {generationDetail ? (
                  <div className="mt-2.5 space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs text-slate-400">Target Sequence Length</span>
                      <span className="font-mono text-[13px] font-semibold text-white">
                        {generationDetail.target_sequence_length} residues
                      </span>
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs text-slate-400">Novel / Unique</span>
                      <span className="font-mono text-[13px] font-semibold text-cyan-200">
                        {generationDetail.novel_candidates_count} / {generationDetail.unique_candidates_count}
                      </span>
                    </div>
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {Object.entries(generationDetail.model_execution_summaries || {}).map(
                        ([modelName, summary]) => (
                          <span
                            key={modelName}
                            className="rounded border border-slate-800 bg-[#0b1426] px-2.5 py-1 font-mono text-[11px] text-slate-200"
                          >
                            {modelName}: {summary.num_candidates_generated ?? 0}
                          </span>
                        )
                      )}
                    </div>
                  </div>
                ) : (
                  <div className="mt-2">
                    {unavailableBadge(
                      isDetailLoading ? 'Fetching generation records...' : 'Awaiting generation details'
                    )}
                  </div>
                )}
              </div>

              {/* Property Evaluation Snapshot */}
              <div className="rounded-lg border border-slate-800/90 bg-[#070e1d]/95 p-3.5">
                <div className="flex items-center justify-between font-mono text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                  <span>Biophysical Properties (Cohort)</span>
                  {encodedActiveId && (
                    <Link
                      to={`/properties?generation_id=${encodedActiveId}`}
                      className="rounded px-1 text-xs font-sans font-medium normal-case text-cyan-400 hover:text-cyan-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                    >
                      Inspect →
                    </Link>
                  )}
                </div>
                {propertySummary && (propertySummary.solCount > 0 || propertySummary.tmCount > 0) ? (
                  <div className="mt-2.5 space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs text-slate-400">NetSolP Solubility</span>
                      {propertySummary.meanSol !== null ? (
                        <span className="font-mono text-[13px] font-semibold text-white">
                          {propertySummary.meanSol.toFixed(4)} avg ({propertySummary.solCount})
                        </span>
                      ) : (
                        unavailableBadge('Not yet computed')
                      )}
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs text-slate-400">TmProt Melting Temp</span>
                      {propertySummary.meanTm !== null ? (
                        <span className="font-mono text-[13px] font-semibold text-white">
                          {propertySummary.meanTm.toFixed(2)} {propertySummary.tmUnit} avg ({propertySummary.tmCount})
                        </span>
                      ) : (
                        unavailableBadge('Not yet computed')
                      )}
                    </div>
                  </div>
                ) : (
                  <div className="mt-2">
                    {unavailableBadge(
                      isDetailLoading ? 'Checking persisted property runs...' : 'Not yet computed'
                    )}
                  </div>
                )}
              </div>

              {/* 3D Structural Evaluation Snapshot */}
              <div className="rounded-lg border border-slate-800/90 bg-[#070e1d]/95 p-3.5">
                <div className="flex items-center justify-between font-mono text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                  <span>3D Structural Validation (Cohort)</span>
                  {encodedActiveId && (
                    <Link
                      to={`/structural?generation_id=${encodedActiveId}`}
                      className="rounded px-1 text-xs font-sans font-medium normal-case text-teal-400 hover:text-teal-300 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                    >
                      Inspect →
                    </Link>
                  )}
                </div>
                {structuralSummary ? (
                  <div className="mt-2.5 space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs text-slate-400">ESMFold Mean pLDDT</span>
                      <span className="font-mono text-[13px] font-semibold text-white">
                        {structuralSummary.meanPlddt !== null
                          ? `${structuralSummary.meanPlddt.toFixed(2)} pLDDT (${structuralSummary.evaluatedCount} evals)`
                          : 'Not available'}
                      </span>
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs text-slate-400">Best Fixed TM-like / Min CA-RMSD</span>
                      <span className="font-mono text-[13px] font-semibold text-cyan-200">
                        {structuralSummary.bestTmScore !== null
                          ? structuralSummary.bestTmScore.toFixed(4)
                          : '—'}{' '}
                        /{' '}
                        {structuralSummary.minRmsd !== null
                          ? `${structuralSummary.minRmsd.toFixed(2)} Å`
                          : '—'}
                      </span>
                    </div>
                  </div>
                ) : (
                  <div className="mt-2">
                    {unavailableBadge(
                      isDetailLoading ? 'Checking structural evaluations...' : 'Awaiting structural evaluation'
                    )}
                  </div>
                )}
              </div>

              {/* Pareto Snapshot */}
              <div className="rounded-lg border border-slate-800/90 bg-[#070e1d]/95 p-3.5">
                <div className="flex items-center justify-between font-mono text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                  <span>Pareto Decision Status</span>
                  <Layers className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                </div>
                {rankingData ? (
                  <div className="mt-2.5 space-y-1.5">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs text-slate-400">Active Profile</span>
                      <span className="font-mono text-[13px] font-semibold text-cyan-300">
                        {rankingData.profile_name}
                      </span>
                    </div>
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs text-slate-400">Front 1 Optimal / Eligible</span>
                      <span className="font-mono text-[13px] font-semibold text-emerald-300">
                        {rankingData.front_counts?.[1] ?? rankingData.front_counts?.['1'] ?? 0} /{' '}
                        {rankingData.eligible_candidates_count}
                      </span>
                    </div>
                  </div>
                ) : (
                  <div className="mt-2">
                    {unavailableBadge(
                      activeGeneration.latest_ranking_profile
                        ? `${activeGeneration.latest_ranking_profile} (${activeGeneration.latest_ranking_status})`
                        : 'Not yet ranked'
                    )}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>

        <div className="mt-5 flex items-center gap-2 border-t border-slate-800/80 pt-3.5 text-xs text-slate-400">
          <ShieldCheck className="h-4 w-4 shrink-0 text-emerald-400" aria-hidden="true" />
          <span>
            Read-only inspection of persisted cohort records (
            <code className="font-mono text-emerald-300">allow_mock=False</code>).
          </span>
        </div>
      </div>

      {/* Right: Recharts Cohort Comparison Visualization */}
      <div className="lg:col-span-7 flex flex-col justify-between rounded-xl border border-slate-800/90 bg-[#0b1426]/95 p-5 sm:p-6 shadow-lg shadow-slate-950/35">
        <div>
          <div className="flex items-center justify-between gap-2">
            <div>
              <div className="font-mono text-xs font-semibold uppercase tracking-wider text-teal-400">
                Cohort Throughput Comparison
              </div>
              <h3 className="mt-1 text-lg font-semibold text-white">
                Candidates, Predicted PDBs &amp; Structural Evaluations
              </h3>
            </div>
            <div className="hidden sm:flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-cyan-500/25 bg-cyan-500/10 text-cyan-300">
              <BarChart3 className="h-[18px] w-[18px]" aria-hidden="true" />
            </div>
          </div>

          <p className="mt-1.5 text-[13px] text-slate-400">
            Exact raw counts across recent persisted generation cohorts (up to 8 cohorts, unnormalized).
          </p>
        </div>

        {chartData.length === 0 ? (
          <div className="mt-6 flex h-80 items-center justify-center rounded-lg border border-dashed border-slate-800 bg-[#070e1d]/60 text-[13px] text-slate-400">
            No generation cohorts recorded yet.
          </div>
        ) : (
          <div className="mt-5 h-80 w-full sm:h-[360px]">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={chartData}
                margin={{ top: 14, right: 16, left: 0, bottom: 18 }}
                barGap={4}
                barCategoryGap={chartData.length === 1 ? '38%' : '20%'}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" vertical={false} />
                <XAxis
                  dataKey="shortLabel"
                  interval={0}
                  tickMargin={10}
                  tick={{ fill: '#cbd5e1', fontSize: 11, fontFamily: 'JetBrains Mono, monospace' }}
                  axisLine={{ stroke: '#334155' }}
                  tickLine={false}
                />
                <YAxis
                  allowDecimals={false}
                  tickMargin={8}
                  tick={{ fill: '#cbd5e1', fontSize: 12 }}
                  axisLine={{ stroke: '#334155' }}
                  tickLine={false}
                />
                <Tooltip
                  cursor={{ fill: 'rgba(34, 211, 238, 0.07)' }}
                  content={({ active, payload }) => {
                    if (!active || !payload || !payload.length) return null;
                    const point = payload[0].payload as ChartPoint;
                    return (
                      <div className="rounded-lg border border-slate-700 bg-[#050b16]/95 p-3.5 text-xs text-slate-200 shadow-2xl">
                        <div className="font-mono text-[13px] font-semibold text-cyan-300">
                          {point.generationId}
                        </div>
                        <div className="mt-1 font-mono text-xs text-slate-400">
                          Target: <span className="text-slate-200">{point.target}</span>
                        </div>
                        <div className="mt-2.5 space-y-1.5 border-t border-slate-800 pt-2">
                          <div className="flex justify-between gap-6">
                            <span className="text-slate-400">Total Candidates:</span>
                            <span className="font-mono font-semibold text-cyan-300">
                              {point.totalCandidates}
                            </span>
                          </div>
                          <div className="flex justify-between gap-6">
                            <span className="text-slate-400">Predicted PDBs:</span>
                            <span className="font-mono font-semibold text-teal-300">
                              {point.predictedStructures}
                            </span>
                          </div>
                          <div className="flex justify-between gap-6">
                            <span className="text-slate-400">Structural Evals:</span>
                            <span className="font-mono font-semibold text-sky-300">
                              {point.evaluatedStructures}
                            </span>
                          </div>
                        </div>
                      </div>
                    );
                  }}
                />
                <Legend
                  verticalAlign="bottom"
                  iconType="circle"
                  iconSize={8}
                  wrapperStyle={{ fontSize: '12px', color: '#e2e8f0', paddingTop: '14px' }}
                />
                <Bar
                  dataKey="totalCandidates"
                  name="Candidates"
                  fill="#22d3ee"
                  maxBarSize={28}
                  radius={[5, 5, 0, 0]}
                />
                <Bar
                  dataKey="predictedStructures"
                  name="Predicted PDBs"
                  fill="#14b8a6"
                  maxBarSize={28}
                  radius={[5, 5, 0, 0]}
                />
                <Bar
                  dataKey="evaluatedStructures"
                  name="Structural Evals"
                  fill="#38bdf8"
                  maxBarSize={28}
                  radius={[5, 5, 0, 0]}
                />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </div>
    </section>
  );
};

export default CohortInsightsPanel;
