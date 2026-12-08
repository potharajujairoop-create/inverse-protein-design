import React from 'react';
import { GenerationTelemetrySummary } from '@/services/apiServices';
import {
  History,
  ArrowRight,
  AlertTriangle,
  RefreshCw,
  Clock,
  Layers,
} from 'lucide-react';

interface RecentGenerationsPickerProps {
  recentGenerations: GenerationTelemetrySummary['recent_generations'];
  isLoading: boolean;
  isError: boolean;
  onRetryTelemetry: () => void;
  onSelectGeneration: (generationId: string) => void;
}

function formatCreatedAt(createdAt?: string): string {
  if (!createdAt) return 'Timestamp unavailable';
  const parsed = new Date(createdAt);
  if (Number.isNaN(parsed.getTime())) {
    return createdAt;
  }
  return parsed.toLocaleString(undefined, {
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function getRunStatusStyle(status: string): string {
  const norm = status.toLowerCase();
  if (norm === 'completed' || norm === 'success') {
    return 'border-emerald-500/35 bg-emerald-500/10 text-emerald-200';
  }
  if (norm === 'partial_success') {
    return 'border-amber-500/40 bg-amber-500/15 text-amber-200';
  }
  if (norm === 'failed') {
    return 'border-red-500/40 bg-red-500/15 text-red-200';
  }
  return 'border-slate-700 bg-slate-800/80 text-slate-300';
}

export const RecentGenerationsPicker: React.FC<RecentGenerationsPickerProps> = ({
  recentGenerations,
  isLoading,
  isError,
  onRetryTelemetry,
  onSelectGeneration,
}) => {
  return (
    <section
      aria-labelledby="recent-generations-title"
      className="rounded-xl border border-slate-800/90 bg-[#070e1d] p-5 space-y-4 text-left"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <History className="h-4 w-4 text-cyan-400" aria-hidden="true" />
          <h3 id="recent-generations-title" className="text-xs font-semibold uppercase tracking-wider text-slate-200">
            Recent Persisted Generations
          </h3>
        </div>
        <span className="font-mono text-[11px] text-slate-400">
          GET /api/generation/telemetry/summary
        </span>
      </div>

      {isLoading && (
        <div
          role="status"
          aria-live="polite"
          className="space-y-2.5 rounded-lg border border-slate-800 bg-[#040914] p-4"
        >
          <p className="text-xs text-slate-300">Loading recent persisted generation runs...</p>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
            <div className="h-16 rounded-lg border border-slate-800/80 bg-slate-900/50 animate-pulse motion-reduce:animate-none" />
            <div className="h-16 rounded-lg border border-slate-800/80 bg-slate-900/50 animate-pulse motion-reduce:animate-none" />
          </div>
        </div>
      )}

      {!isLoading && isError && (
        <div
          role="status"
          className="flex flex-col gap-3 rounded-lg border border-amber-500/35 bg-amber-950/30 p-4 text-xs text-amber-100 sm:flex-row sm:items-center sm:justify-between"
        >
          <div className="flex items-start gap-2.5">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" aria-hidden="true" />
            <div>
              <p className="font-semibold text-amber-200">Recent Telemetry Unavailable</p>
              <p className="mt-0.5 text-[11px] text-amber-100/90">
                Could not retrieve recent generation runs. You can still load any persisted run manually by entering its Generation ID.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onRetryTelemetry}
            className="inline-flex min-h-[34px] shrink-0 items-center gap-1.5 self-start rounded-md border border-amber-500/40 bg-[#0b1426] px-3 py-1 text-[11px] font-medium text-amber-200 transition-colors hover:bg-amber-500/15 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
          >
            <RefreshCw className="h-3 w-3" aria-hidden="true" />
            <span>Retry</span>
          </button>
        </div>
      )}

      {!isLoading && !isError && recentGenerations.length === 0 && (
        <div className="rounded-lg border border-slate-800 bg-[#040914] p-4 text-xs text-slate-400">
          No persisted generation runs were returned by platform telemetry. Run Sequence Generation or enter an explicit Generation ID manually.
        </div>
      )}

      {!isLoading && !isError && recentGenerations.length > 0 && (
        <ul className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
          {recentGenerations.map((run) => (
            <li key={run.generation_id}>
              <button
                type="button"
                onClick={() => onSelectGeneration(run.generation_id)}
                className="group flex w-full items-center justify-between gap-3 rounded-lg border border-slate-800/90 bg-[#040914] p-3.5 text-left transition-colors hover:border-cyan-500/50 hover:bg-[#091529] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#070e1d]"
              >
                <div className="min-w-0 space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="truncate font-mono text-xs font-semibold text-cyan-200 group-hover:text-cyan-100">
                      {run.generation_id}
                    </span>
                    <span
                      className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase ${getRunStatusStyle(
                        run.status
                      )}`}
                    >
                      {run.status}
                    </span>
                  </div>

                  <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-400">
                    <span className="truncate font-mono text-slate-300" title={run.target}>
                      Target: {run.target || 'Unknown'}
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <Layers className="h-3 w-3 text-teal-400" aria-hidden="true" />
                      <span>
                        {run.total_candidates} candidate{run.total_candidates === 1 ? '' : 's'}
                      </span>
                    </span>
                    {run.created_at && (
                      <span className="inline-flex items-center gap-1">
                        <Clock className="h-3 w-3 text-slate-500" aria-hidden="true" />
                        <span>{formatCreatedAt(run.created_at)}</span>
                      </span>
                    )}
                  </div>
                </div>

                <ArrowRight
                  className="h-4 w-4 shrink-0 text-slate-500 transition-transform group-hover:translate-x-0.5 group-hover:text-cyan-300 motion-reduce:transform-none"
                  aria-hidden="true"
                />
              </button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
};
