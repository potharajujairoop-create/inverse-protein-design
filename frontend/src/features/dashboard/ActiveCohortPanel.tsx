import React from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  Award,
  Boxes,
  CheckCircle2,
  Clock,
  Cpu,
  FileCode2,
  Flame,
  ListFilter,
  ArrowRight,
  AlertCircle,
} from 'lucide-react';
import type { GenerationTelemetrySummary } from '@/services/apiServices';
import type { BaselineGenerationResponse } from '@/types/api';

interface ActiveCohortPanelProps {
  activeGeneration?: GenerationTelemetrySummary['active_generation'];
  generationDetail?: BaselineGenerationResponse;
  isLoading: boolean;
}

export const ActiveCohortPanel: React.FC<ActiveCohortPanelProps> = ({
  activeGeneration,
  generationDetail,
  isLoading,
}) => {
  if (isLoading && !activeGeneration) {
    return (
      <section className="rounded-xl border border-slate-800/90 bg-[#0b1426]/95 p-6">
        <div className="flex items-center gap-2.5 font-mono text-xs uppercase tracking-wider text-cyan-400">
          <Activity className="h-4 w-4 motion-reduce:animate-none animate-pulse" aria-hidden="true" />
          <span>Loading active cohort telemetry...</span>
        </div>
      </section>
    );
  }

  if (!activeGeneration) {
    return (
      <section className="rounded-xl border border-slate-800/90 bg-[#0b1426]/95 p-6 sm:p-7">
        <div className="flex flex-col gap-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="space-y-2">
            <div className="font-mono text-xs font-semibold uppercase tracking-wider text-cyan-400">
              Active Generation Cohort
            </div>
            <h2 className="text-lg font-semibold text-white">No Persisted Cohorts Yet</h2>
            <p className="max-w-xl text-[13px] leading-relaxed text-slate-300">
              Upload a PDB backbone structure and execute baseline inverse folding to initialize your first traceable candidate cohort.
            </p>
          </div>
          <div className="flex flex-wrap gap-3">
            <Link
              to="/structure"
              className="inline-flex items-center gap-2 rounded-lg bg-gradient-to-r from-cyan-500 to-teal-500 px-4 py-2 text-xs font-semibold text-slate-950 transition-all hover:from-cyan-400 hover:to-teal-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#0b1426]"
            >
              <FileCode2 className="h-4 w-4" aria-hidden="true" />
              <span>Upload PDB Target</span>
            </Link>
            <Link
              to="/generation"
              className="inline-flex items-center gap-2 rounded-lg border border-slate-700 bg-slate-900/70 px-4 py-2 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/40 hover:text-white focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#0b1426]"
            >
              <Cpu className="h-4 w-4 text-cyan-400" aria-hidden="true" />
              <span>Open Generation</span>
            </Link>
          </div>
        </div>
      </section>
    );
  }

  const encodedId = encodeURIComponent(activeGeneration.generation_id);
  const totalCandidates = activeGeneration.total_candidates;
  const predCount = activeGeneration.predicted_structures_count;
  const evalCount = activeGeneration.structural_evaluations_count;

  const computeBarWidth = (count: number, total: number): number => {
    if (total <= 0) return count > 0 ? 100 : 0;
    return Math.min(100, Math.max(0, Math.round((count / total) * 100)));
  };

  const genComplete = activeGeneration.status === 'completed' && totalCandidates > 0;
  const predComplete = totalCandidates > 0 && predCount >= totalCandidates;
  const predPartial = predCount > 0 && !predComplete;
  const evalComplete = totalCandidates > 0 && evalCount >= totalCandidates;
  const evalPartial = evalCount > 0 && !evalComplete;
  const rankComplete = activeGeneration.latest_ranking_status === 'completed';

  const stages = [
    {
      label: '1. Sequence Generation',
      state: genComplete ? 'Completed' : activeGeneration.status,
      done: genComplete,
      partial: false,
      detail: `${totalCandidates} candidates`,
      barWidth: totalCandidates > 0 ? 100 : 0,
    },
    {
      label: '2. Structure Prediction',
      state: predComplete ? 'Completed' : predPartial ? 'Partial' : 'Awaiting ESMFold',
      done: predComplete,
      partial: predPartial,
      detail: `${predCount} / ${totalCandidates}`,
      barWidth: computeBarWidth(predCount, totalCandidates),
    },
    {
      label: '3. Structural Evaluation',
      state: evalComplete ? 'Completed' : evalPartial ? 'Partial' : 'Awaiting evaluation',
      done: evalComplete,
      partial: evalPartial,
      detail: `${evalCount} / ${totalCandidates}`,
      barWidth: computeBarWidth(evalCount, totalCandidates),
    },
    {
      label: '4. Pareto Ranking',
      state: rankComplete
        ? 'Completed'
        : activeGeneration.latest_ranking_status || 'Not ranked',
      done: rankComplete,
      partial: Boolean(activeGeneration.latest_ranking_status && !rankComplete),
      detail: activeGeneration.latest_ranking_profile
        ? `${activeGeneration.eligible_candidates ?? 0} eligible • ${activeGeneration.total_fronts ?? 0} fronts`
        : 'Not yet ranked',
      barWidth: rankComplete ? 100 : 0,
    },
  ];

  return (
    <section
      aria-label="Active generation cohort status"
      className="rounded-xl border border-cyan-500/30 bg-gradient-to-br from-[#0b1426] via-[#0b1426] to-[#081529] p-5 sm:p-6 shadow-xl shadow-slate-950/40"
    >
      {/* Header Row */}
      <div className="flex flex-col gap-4 xl:flex-row xl:items-center xl:justify-between">
        <div className="min-w-0 space-y-2.5">
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="font-mono text-xs font-semibold uppercase tracking-widest text-cyan-400">
              Active Generation Cohort
            </span>
            <code className="rounded-md border border-cyan-500/35 bg-cyan-500/15 px-2.5 py-1 font-mono text-sm font-semibold text-cyan-200">
              {activeGeneration.generation_id}
            </code>
            <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-3 py-0.5 text-xs font-medium capitalize text-emerald-200">
              <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
              {activeGeneration.status}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-x-5 gap-y-1.5 text-[13px] text-slate-300">
            <span>
              Target:{' '}
              <code className="font-mono font-semibold text-white">{activeGeneration.target}</code>
            </span>
            {generationDetail && (
              <span>
                Chain{' '}
                <code className="font-mono font-semibold text-cyan-300">
                  {generationDetail.selected_chain}
                </code>{' '}
                •{' '}
                <span className="font-mono text-slate-200">
                  {generationDetail.target_sequence_length} residues
                </span>
              </span>
            )}
            {activeGeneration.created_at && (
              <span className="inline-flex items-center gap-1.5 text-slate-400">
                <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                {new Date(activeGeneration.created_at).toLocaleString()}
              </span>
            )}
          </div>
        </div>

        {/* Cohort Deep-Link Actions */}
        <div className="flex flex-wrap items-center gap-2.5 shrink-0">
          <Link
            to={`/candidates?generation_id=${encodedId}`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-[#070e1d] px-3.5 py-2 text-xs font-medium text-slate-100 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#0b1426]"
          >
            <ListFilter className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
            <span>Explore</span>
          </Link>
          <Link
            to={`/properties?generation_id=${encodedId}`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-[#070e1d] px-3.5 py-2 text-xs font-medium text-slate-100 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#0b1426]"
          >
            <Flame className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
            <span>Properties</span>
          </Link>
          <Link
            to={`/structural?generation_id=${encodedId}`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-[#070e1d] px-3.5 py-2 text-xs font-medium text-slate-100 transition-colors hover:border-teal-500/50 hover:text-teal-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#0b1426]"
          >
            <Boxes className="h-3.5 w-3.5 text-teal-400" aria-hidden="true" />
            <span>Evaluate 3D</span>
          </Link>
          <Link
            to={`/ranking?generation_id=${encodedId}`}
            className="inline-flex items-center gap-1.5 rounded-lg bg-gradient-to-r from-cyan-500 to-teal-500 px-4 py-2 text-xs font-semibold text-slate-950 shadow-md shadow-cyan-950/40 transition-all hover:from-cyan-400 hover:to-teal-400 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#0b1426]"
          >
            <Award className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Pareto Rank</span>
            <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          </Link>
        </div>
      </div>

      {/* Key Cohort Counters */}
      <div className="mt-6 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-lg border border-slate-800/90 bg-[#070e1d]/95 p-4">
          <div className="font-mono text-[11px] font-medium uppercase tracking-wider text-slate-400">
            Total Candidates
          </div>
          <div className="mt-1.5 text-2xl font-bold text-white tabular-nums">{totalCandidates}</div>
          <div className="mt-1 text-xs text-slate-400">
            {generationDetail
              ? `${generationDetail.unique_candidates_count} unique • ${generationDetail.duplicate_candidates_count} merged`
              : 'Persisted cohort records'}
          </div>
        </div>

        <div className="rounded-lg border border-slate-800/90 bg-[#070e1d]/95 p-4">
          <div className="font-mono text-[11px] font-medium uppercase tracking-wider text-slate-400">
            Predicted PDBs
          </div>
          <div className="mt-1.5 text-2xl font-bold text-white tabular-nums">
            {predCount}{' '}
            <span className="text-sm font-normal text-slate-400">/ {totalCandidates}</span>
          </div>
          <div className="mt-1 text-xs text-slate-400">
            {predCount > totalCandidates
              ? 'Includes multi-run persisted records'
              : 'ESMFold structure count'}
          </div>
        </div>

        <div className="rounded-lg border border-slate-800/90 bg-[#070e1d]/95 p-4">
          <div className="font-mono text-[11px] font-medium uppercase tracking-wider text-slate-400">
            Structural Evals
          </div>
          <div className="mt-1.5 text-2xl font-bold text-white tabular-nums">
            {evalCount}{' '}
            <span className="text-sm font-normal text-slate-400">/ {totalCandidates}</span>
          </div>
          <div className="mt-1 text-xs text-slate-400">
            {evalCount > totalCandidates
              ? 'Includes multi-run evaluation records'
              : 'Compared against target'}
          </div>
        </div>

        <div className="rounded-lg border border-slate-800/90 bg-[#070e1d]/95 p-4">
          <div className="font-mono text-[11px] font-medium uppercase tracking-wider text-slate-400">
            Latest Pareto Ranking
          </div>
          <div className="mt-1.5 truncate font-mono text-base font-semibold text-cyan-300">
            {activeGeneration.latest_ranking_profile || 'Not Ranked'}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            {rankComplete
              ? `${activeGeneration.eligible_candidates ?? 0} eligible (${activeGeneration.total_fronts ?? 0} fronts)`
              : activeGeneration.latest_ranking_status || 'Awaiting Pareto run'}
          </div>
        </div>
      </div>

      {/* Workflow Progression Bar */}
      <div className="mt-6 border-t border-slate-800/80 pt-5">
        <div className="mb-3.5 flex flex-wrap items-center justify-between gap-2">
          <span className="font-mono text-xs font-semibold uppercase tracking-wider text-slate-300">
            Active Cohort Stage Progression
          </span>
          {(predCount > totalCandidates || evalCount > totalCandidates) && (
            <span className="inline-flex items-center gap-1.5 text-xs text-slate-400">
              <AlertCircle className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
              Raw counts preserved across persisted runs; visual track capped at 100%.
            </span>
          )}
        </div>

        <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-4">
          {stages.map((stage) => (
            <div
              key={stage.label}
              className="flex flex-col justify-between rounded-lg border border-slate-800/90 bg-[#060d1b] p-3.5"
            >
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <span className="text-xs font-semibold text-slate-200">{stage.label}</span>
                <span
                  className={`inline-flex items-center gap-1 font-mono text-[11px] ${
                    stage.done
                      ? 'text-emerald-300'
                      : stage.partial
                      ? 'text-amber-300'
                      : 'text-slate-400'
                  }`}
                >
                  {stage.done && <CheckCircle2 className="h-3 w-3" aria-hidden="true" />}
                  {stage.state}
                </span>
              </div>
              <div className="mt-3">
                <div className="h-2 w-full overflow-hidden rounded-full bg-slate-800">
                  <div
                    className={`h-full rounded-full transition-all duration-300 motion-reduce:transition-none ${
                      stage.done
                        ? 'bg-gradient-to-r from-cyan-400 to-emerald-400'
                        : stage.partial
                        ? 'bg-amber-400'
                        : 'bg-slate-700'
                    }`}
                    style={{ width: `${stage.barWidth}%` }}
                  />
                </div>
                <div className="mt-2 font-mono text-xs text-slate-300">{stage.detail}</div>
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
};

export default ActiveCohortPanel;
