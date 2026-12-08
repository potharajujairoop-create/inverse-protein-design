import React from 'react';
import { useMutation } from '@tanstack/react-query';
import {
  Droplets,
  Loader2,
  AlertCircle,
  Cpu,
  Info,
  Clock,
  Sparkles,
} from 'lucide-react';
import { BatchPropertyPredictionResponse } from '@/types/api';
import { predictSolubility } from '@/services/apiServices';
import {
  PropertyStatusBadge,
  MockStatusBadge,
  formatIsoTimestamp,
} from './PropertyBadgeHelpers';

interface SolubilityPredictionCardProps {
  generationId: string;
  candidatesCount: number;
  latestBatch: BatchPropertyPredictionResponse | null;
  onSuccess: (data: BatchPropertyPredictionResponse) => void;
}

export const SolubilityPredictionCard: React.FC<SolubilityPredictionCardProps> = ({
  generationId,
  candidatesCount,
  latestBatch,
  onSuccess,
}) => {
  const mutation = useMutation({
    mutationFn: (genId: string) => predictSolubility(genId),
    onSuccess: (data) => {
      onSuccess(data);
    },
  });

  const handleRunPrediction = () => {
    mutation.mutate(generationId);
  };

  const activeBatch = mutation.data || latestBatch;
  const solubilityItems = activeBatch?.items.filter((item) => item.solubility !== null) || [];

  return (
    <section
      aria-labelledby="netsolp-card-title"
      className="flex flex-col overflow-hidden rounded-xl border border-slate-800/90 bg-[#0b1426]/95 shadow-lg shadow-slate-950/35"
    >
      {/* Header */}
      <div className="border-b border-slate-800/80 bg-[#070e1d]/90 p-5 space-y-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-2.5">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-cyan-500/35 bg-cyan-500/15 text-cyan-300">
              <Droplets className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h3 id="netsolp-card-title" className="text-base font-semibold text-white">
                  Aqueous Solubility Prediction
                </h3>
                <span className="rounded-full border border-cyan-500/35 bg-cyan-500/10 px-2.5 py-0.5 font-mono text-[10px] font-semibold text-cyan-200">
                  NetSolP Distilled
                </span>
              </div>
              <p className="mt-0.5 text-xs text-slate-400">
                Computational E. coli soluble expression propensity ([0.0, 1.0], dimensionless; higher is better).
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={handleRunPrediction}
            disabled={mutation.isPending || !generationId || candidatesCount === 0}
            className="inline-flex min-h-[38px] shrink-0 items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-cyan-500 to-teal-500 px-4 py-2 text-xs font-semibold text-slate-950 shadow-sm shadow-cyan-950/40 transition-all hover:from-cyan-400 hover:to-teal-400 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
          >
            {mutation.isPending ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none" aria-hidden="true" />
                <span>Running NetSolP...</span>
              </>
            ) : (
              <>
                <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Run NetSolP Prediction</span>
              </>
            )}
          </button>
        </div>
      </div>

      {/* Body */}
      <div className="flex-1 p-5 space-y-4">
        {mutation.isPending && (
          <div
            role="status"
            aria-live="polite"
            className="flex items-center gap-3 rounded-lg border border-cyan-500/35 bg-cyan-950/25 p-3.5 text-xs text-cyan-100"
          >
            <Loader2 className="h-4 w-4 shrink-0 animate-spin text-cyan-300 motion-reduce:animate-none" aria-hidden="true" />
            <span>
              Executing NetSolP Distilled CPU inference across {candidatesCount} candidate sequence(s)...
            </span>
          </div>
        )}

        {mutation.isError && (
          <div
            role="alert"
            className="flex items-start gap-3 rounded-lg border border-red-500/40 bg-red-950/35 p-3.5 text-xs text-red-100"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" aria-hidden="true" />
            <div>
              <p className="font-semibold text-red-200">NetSolP Execution Failed</p>
              <p className="mt-0.5 text-red-100/90">
                {mutation.error instanceof Error
                  ? mutation.error.message
                  : 'An unexpected error occurred during solubility prediction.'}
              </p>
            </div>
          </div>
        )}

        {/* Scientific & Execution Metadata */}
        <dl className="grid grid-cols-2 gap-3 rounded-lg border border-slate-800/80 bg-[#070e1d] p-3.5 text-xs sm:grid-cols-4">
          <div>
            <dt className="text-[11px] text-slate-400">Predictor &amp; Engine</dt>
            <dd className="mt-0.5 flex items-center gap-1 font-medium text-white">
              <Cpu className="h-3 w-3 text-cyan-400" aria-hidden="true" />
              <span>NetSolP Distilled (Local CPU)</span>
            </dd>
          </div>
          <div>
            <dt className="text-[11px] text-slate-400">Input Policy</dt>
            <dd className="mt-0.5 font-mono text-slate-200">Full canonical AA (1–1022)</dd>
          </div>
          <div>
            <dt className="text-[11px] text-slate-400">Scale &amp; Units</dt>
            <dd className="mt-0.5 font-mono text-cyan-200">[0.0, 1.0] dimensionless</dd>
          </div>
          <div>
            <dt className="text-[11px] text-slate-400">Optimization Goal</dt>
            <dd className="mt-0.5 font-medium text-emerald-300">Higher is better</dd>
          </div>
        </dl>

        {/* Batch Result Summary */}
        {activeBatch && (
          <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="text-xs font-semibold text-white">Solubility Cohort Status:</span>
                <PropertyStatusBadge status={activeBatch.status} />
              </div>
              <span className="inline-flex items-center gap-1.5 text-[11px] text-slate-400">
                <Clock className="h-3 w-3 text-slate-500" aria-hidden="true" />
                <span>{formatIsoTimestamp(activeBatch.timestamp)}</span>
              </span>
            </div>

            <div className="grid grid-cols-2 gap-2 border-t border-slate-800/80 pt-3 text-center sm:grid-cols-4">
              <div className="rounded border border-slate-800 bg-[#040914] p-2">
                <span className="block text-[10px] uppercase tracking-wider text-slate-400">Total</span>
                <span className="font-mono text-sm font-bold text-white tabular-nums">
                  {activeBatch.total_candidates}
                </span>
              </div>
              <div className="rounded border border-emerald-500/25 bg-emerald-950/20 p-2">
                <span className="block text-[10px] uppercase tracking-wider text-emerald-300">Completed</span>
                <span className="font-mono text-sm font-bold text-emerald-200 tabular-nums">
                  {activeBatch.completed_candidates}
                </span>
              </div>
              <div className="rounded border border-amber-500/25 bg-amber-950/20 p-2">
                <span className="block text-[10px] uppercase tracking-wider text-amber-300">Partial</span>
                <span className="font-mono text-sm font-bold text-amber-200 tabular-nums">
                  {activeBatch.partially_completed_candidates}
                </span>
              </div>
              <div className="rounded border border-red-500/25 bg-red-950/20 p-2">
                <span className="block text-[10px] uppercase tracking-wider text-red-300">Failed</span>
                <span className="font-mono text-sm font-bold text-red-200 tabular-nums">
                  {activeBatch.failed_candidates}
                </span>
              </div>
            </div>
          </div>
        )}

        {/* Per-Candidate NetSolP List */}
        {solubilityItems.length > 0 && (
          <div className="space-y-2">
            <span className="block text-xs font-semibold text-slate-200">
              Candidate NetSolP Results ({solubilityItems.length})
            </span>
            <div className="max-h-56 divide-y divide-slate-800/80 overflow-y-auto rounded-lg border border-slate-800 bg-[#040914] px-3 py-1">
              {solubilityItems.map((item) => {
                const sol = item.solubility;
                if (!sol) return null;

                const metaObj =
                  sol.provenance &&
                  typeof sol.provenance === 'object' &&
                  'metadata' in sol.provenance &&
                  sol.provenance.metadata &&
                  typeof sol.provenance.metadata === 'object'
                    ? (sol.provenance.metadata as Record<string, unknown>)
                    : null;
                const auxUsability = metaObj?.auxiliary_usability;

                return (
                  <div key={item.candidate_id} className="py-2.5 text-xs space-y-1">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2 min-w-0">
                        <code className="truncate font-mono text-[11px] font-semibold text-cyan-200" title={item.candidate_id}>
                          {item.candidate_id}
                        </code>
                        <PropertyStatusBadge status={sol.status} />
                        <MockStatusBadge isMock={sol.is_mock} />
                      </div>

                      <div className="flex items-center gap-3 shrink-0">
                        {typeof auxUsability === 'number' && Number.isFinite(auxUsability) && (
                          <span className="font-mono text-[11px] text-slate-400" title="NetSolP auxiliary usability head">
                            Usability: {auxUsability.toFixed(4)}
                          </span>
                        )}
                        <span
                          className="font-mono text-xs font-bold text-white tabular-nums"
                          title={
                            sol.status === 'predicted' && sol.raw_score !== null
                              ? String(sol.raw_score)
                              : 'Unavailable'
                          }
                        >
                          {sol.status === 'predicted' && sol.raw_score !== null && Number.isFinite(sol.raw_score)
                            ? sol.raw_score.toFixed(4)
                            : 'N/A'}
                        </span>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-slate-400">
                      <span>
                        {sol.predictor_name} v{sol.predictor_version}
                      </span>
                      <span>{formatIsoTimestamp(sol.predicted_at)}</span>
                    </div>

                    {sol.error_message && (
                      <p className="rounded border border-red-500/35 bg-red-950/35 px-2 py-1 text-[11px] text-red-200">
                        {sol.error_message}
                      </p>
                    )}
                    {sol.skip_reason && (
                      <p className="rounded border border-amber-500/35 bg-amber-950/30 px-2 py-1 text-[11px] text-amber-200">
                        {sol.skip_reason}
                      </p>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* Scientific Safeguard Note */}
        <div className="flex items-start gap-2.5 rounded-lg border border-cyan-500/25 bg-cyan-950/20 p-3 text-[11px] text-slate-300">
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-cyan-400" aria-hidden="true" />
          <p className="leading-relaxed">
            <strong className="text-cyan-200">Scientific Interpretation:</strong> NetSolP outputs a computational estimate of E. coli aqueous solubility propensity on a continuous [0.0, 1.0] dimensionless scale (not an experimental solubility assay). No universal biological threshold (such as 0.5 or 0.7) is enforced.
          </p>
        </div>
      </div>
    </section>
  );
};
