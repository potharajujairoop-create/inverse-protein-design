import React from 'react';
import { Link } from 'react-router-dom';
import { Database, CheckCircle2, AlertCircle } from 'lucide-react';
import type { GenerationTelemetrySummary } from '@/services/apiServices';

interface RecentCohortsTableProps {
  cohorts: GenerationTelemetrySummary['recent_generations'];
}

const formatCreatedAt = (iso?: string): string => {
  if (!iso) return '—';
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return '—';
  return dt.toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
};

export const RecentCohortsTable: React.FC<RecentCohortsTableProps> = ({ cohorts }) => {
  if (!cohorts || cohorts.length === 0) {
    return (
      <section className="rounded-xl border border-slate-800/90 bg-[#0b1426]/95 p-6">
        <div className="flex items-center gap-2.5 text-lg font-semibold text-white">
          <Database className="h-4.5 w-4.5 text-cyan-400" aria-hidden="true" />
          <span>Persisted Generation Cohorts</span>
        </div>
        <p className="mt-2 text-[13px] text-slate-400">
          No persisted generation cohorts found in the SQLite store.
        </p>
      </section>
    );
  }

  return (
    <section
      aria-label="Persisted generation cohorts execution history"
      className="rounded-xl border border-slate-800/90 bg-[#0b1426]/95 p-5 sm:p-6 shadow-lg shadow-slate-950/35"
    >
      <div className="flex flex-col gap-1.5 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <div className="flex items-center gap-2.5">
            <Database className="h-4.5 w-4.5 text-cyan-400" aria-hidden="true" />
            <h2 className="text-lg font-semibold text-white">
              Persisted Generation Cohorts
            </h2>
          </div>
          <p className="mt-1 text-[13px] text-slate-400">
            Recent execution history across inverse sequence design, ESMFold predictions, structural evaluations, and Pareto rankings.
          </p>
        </div>
        <span className="font-mono text-xs text-slate-300">
          Showing {cohorts.length} {cohorts.length === 1 ? 'cohort' : 'cohorts'}
        </span>
      </div>

      {/* Responsive Mobile Card Layout (< md) */}
      <div className="mt-5 grid grid-cols-1 gap-3.5 md:hidden">
        {cohorts.map((gen) => {
          const encodedId = encodeURIComponent(gen.generation_id);
          return (
            <div
              key={gen.generation_id}
              className="rounded-lg border border-slate-800/90 bg-[#070e1d] p-4 space-y-3 text-xs"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="font-mono text-[13px] font-semibold text-cyan-300 truncate">
                    {gen.generation_id}
                  </div>
                  <div className="mt-0.5 font-mono text-xs text-slate-400 truncate">
                    Target: {gen.target}
                  </div>
                </div>
                <span className="inline-flex shrink-0 items-center gap-1 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-0.5 text-[11px] font-medium capitalize text-emerald-200">
                  <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                  {gen.status}
                </span>
              </div>

              <div className="grid grid-cols-3 gap-2 border-y border-slate-800/80 py-2.5 text-center font-mono text-xs">
                <div>
                  <div className="text-[11px] text-slate-400">Candidates</div>
                  <div className="mt-0.5 font-semibold text-white">{gen.total_candidates}</div>
                </div>
                <div>
                  <div className="text-[11px] text-slate-400">PDBs</div>
                  <div className="mt-0.5 font-semibold text-teal-300">
                    {gen.predicted_structures_count} / {gen.total_candidates}
                  </div>
                </div>
                <div>
                  <div className="text-[11px] text-slate-400">Eval 3D</div>
                  <div className="mt-0.5 font-semibold text-sky-300">
                    {gen.structural_evaluations_count} / {gen.total_candidates}
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
                <span>
                  Ranking:{' '}
                  {gen.latest_ranking_profile ? (
                    <span className="font-mono text-cyan-200">
                      {gen.latest_ranking_profile.replace('profile_', '')} ({gen.total_fronts ?? 0} fronts)
                    </span>
                  ) : (
                    'Not ranked'
                  )}
                </span>
                <span className="font-mono text-[11px]">{formatCreatedAt(gen.created_at)}</span>
              </div>

              <div className="grid grid-cols-2 gap-2 pt-1">
                <Link
                  to={`/candidates?generation_id=${encodedId}`}
                  className="inline-flex items-center justify-center rounded-md border border-slate-700 bg-[#0b1426] px-3 py-2 text-xs font-medium text-slate-200 hover:border-cyan-500/40 hover:text-cyan-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  Explore
                </Link>
                <Link
                  to={`/properties?generation_id=${encodedId}`}
                  className="inline-flex items-center justify-center rounded-md border border-slate-700 bg-[#0b1426] px-3 py-2 text-xs font-medium text-slate-200 hover:border-cyan-500/40 hover:text-cyan-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  Properties
                </Link>
                <Link
                  to={`/structural?generation_id=${encodedId}`}
                  className="inline-flex items-center justify-center rounded-md border border-slate-700 bg-[#0b1426] px-3 py-2 text-xs font-medium text-slate-200 hover:border-teal-500/40 hover:text-teal-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  Evaluate
                </Link>
                <Link
                  to={`/ranking?generation_id=${encodedId}`}
                  className="inline-flex items-center justify-center rounded-md border border-cyan-500/40 bg-cyan-500/20 px-3 py-2 text-xs font-semibold text-cyan-200 hover:bg-cyan-500/30 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  Rank
                </Link>
              </div>
            </div>
          );
        })}
      </div>

      {/* Desktop & Tablet Horizontally Scrollable Table (>= md) */}
      <div className="mt-5 hidden overflow-x-auto rounded-lg border border-slate-800/80 md:block">
        <table className="w-full min-w-[860px] text-left text-xs">
          <thead>
            <tr className="border-b border-slate-800 bg-[#070e1d] font-mono text-[11px] uppercase tracking-wider text-slate-300">
              <th className="py-3 px-4 font-semibold">Generation ID</th>
              <th className="py-3 px-4 font-semibold">Target</th>
              <th className="py-3 px-4 font-semibold">Status</th>
              <th className="py-3 px-4 text-center font-semibold">Candidates</th>
              <th className="py-3 px-4 text-center font-semibold">Predicted PDBs</th>
              <th className="py-3 px-4 text-center font-semibold">Evaluated 3D</th>
              <th className="py-3 px-4 font-semibold">Latest Ranking</th>
              <th className="py-3 px-4 font-semibold">Created</th>
              <th className="py-3 px-4 text-right font-semibold">Cohort Actions</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/75 bg-[#0b1426]/60">
            {cohorts.map((gen) => {
              const encodedId = encodeURIComponent(gen.generation_id);
              const isCompleted = gen.status === 'completed';
              return (
                <tr
                  key={gen.generation_id}
                  className="transition-colors hover:bg-slate-900/65"
                >
                  <td className="py-3.5 px-4 font-mono text-[13px] font-semibold text-cyan-200 whitespace-nowrap">
                    {gen.generation_id}
                  </td>
                  <td className="py-3.5 px-4 font-mono text-xs text-slate-300 whitespace-nowrap">
                    {gen.target}
                  </td>
                  <td className="py-3.5 px-4 whitespace-nowrap">
                    <span
                      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium capitalize ${
                        isCompleted
                          ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-200'
                          : 'border-amber-500/35 bg-amber-500/10 text-amber-200'
                      }`}
                    >
                      {isCompleted ? (
                        <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                      ) : (
                        <AlertCircle className="h-3 w-3" aria-hidden="true" />
                      )}
                      {gen.status}
                    </span>
                  </td>
                  <td className="py-3.5 px-4 text-center font-mono text-[13px] font-semibold text-white tabular-nums">
                    {gen.total_candidates}
                  </td>
                  <td className="py-3.5 px-4 text-center whitespace-nowrap">
                    <span
                      className={`inline-block rounded-md border px-2.5 py-0.5 font-mono text-[11px] ${
                        gen.predicted_structures_count > 0
                          ? 'border-teal-500/35 bg-teal-500/10 text-teal-200'
                          : 'border-slate-800 bg-[#070e1d] text-slate-400'
                      }`}
                    >
                      {gen.predicted_structures_count} / {gen.total_candidates}
                    </span>
                  </td>
                  <td className="py-3.5 px-4 text-center whitespace-nowrap">
                    <span
                      className={`inline-block rounded-md border px-2.5 py-0.5 font-mono text-[11px] ${
                        gen.structural_evaluations_count > 0
                          ? 'border-sky-500/35 bg-sky-500/10 text-sky-200'
                          : 'border-slate-800 bg-[#070e1d] text-slate-400'
                      }`}
                    >
                      {gen.structural_evaluations_count} / {gen.total_candidates}
                    </span>
                  </td>
                  <td className="py-3.5 px-4 whitespace-nowrap">
                    {gen.latest_ranking_profile ? (
                      <div className="flex items-center gap-2">
                        <span className="rounded border border-cyan-500/35 bg-cyan-500/10 px-2 py-0.5 font-mono text-[11px] text-cyan-200">
                          {gen.latest_ranking_profile.replace('profile_', '')}
                        </span>
                        <span className="text-xs text-slate-300">
                          {gen.latest_ranking_status === 'completed'
                            ? `${gen.total_fronts ?? 0} fronts`
                            : gen.latest_ranking_status || ''}
                        </span>
                      </div>
                    ) : (
                      <span className="text-xs italic text-slate-400">Not ranked</span>
                    )}
                  </td>
                  <td className="py-3.5 px-4 font-mono text-xs text-slate-400 whitespace-nowrap">
                    {formatCreatedAt(gen.created_at)}
                  </td>
                  <td className="py-3.5 px-4 text-right whitespace-nowrap">
                    <div className="inline-flex items-center gap-1.5">
                      <Link
                        to={`/candidates?generation_id=${encodedId}`}
                        className="rounded-md border border-slate-700 bg-[#070e1d] px-2.5 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/45 hover:text-cyan-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                      >
                        Explore
                      </Link>
                      <Link
                        to={`/properties?generation_id=${encodedId}`}
                        className="rounded-md border border-slate-700 bg-[#070e1d] px-2.5 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/45 hover:text-cyan-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                      >
                        Properties
                      </Link>
                      <Link
                        to={`/structural?generation_id=${encodedId}`}
                        className="rounded-md border border-slate-700 bg-[#070e1d] px-2.5 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-teal-500/45 hover:text-teal-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                      >
                        Evaluate
                      </Link>
                      <Link
                        to={`/ranking?generation_id=${encodedId}`}
                        className="rounded-md border border-cyan-500/40 bg-cyan-500/15 px-2.5 py-1.5 text-xs font-semibold text-cyan-200 transition-colors hover:bg-cyan-500/25 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                      >
                        Rank
                      </Link>
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
};

export default RecentCohortsTable;
