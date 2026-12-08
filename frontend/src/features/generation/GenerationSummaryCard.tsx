import React, { useEffect, useRef, useState } from 'react';
import {
  BaselineGenerationResponse,
  ModelExecutionSummary,
  OverallGenerationStatus,
} from '@/types/api';
import {
  Activity,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  Clock,
  Cpu,
  Copy,
  Check,
  Layers,
  Sparkles,
  Fingerprint,
} from 'lucide-react';

interface GenerationSummaryCardProps {
  data: BaselineGenerationResponse;
}

const OVERALL_STATUS_META: Record<
  OverallGenerationStatus,
  { label: string; badgeClass: string; Icon: React.ComponentType<{ className?: string }> }
> = {
  success: {
    label: 'Completed',
    badgeClass: 'border-emerald-500/40 bg-emerald-500/15 text-emerald-200',
    Icon: CheckCircle2,
  },
  partial_success: {
    label: 'Partial Success',
    badgeClass: 'border-amber-500/45 bg-amber-500/15 text-amber-200',
    Icon: AlertTriangle,
  },
  no_candidates_produced: {
    label: 'No Candidates Produced',
    badgeClass: 'border-slate-600/70 bg-slate-800/80 text-slate-200',
    Icon: AlertTriangle,
  },
  failed: {
    label: 'Execution Failed',
    badgeClass: 'border-red-500/45 bg-red-500/15 text-red-200',
    Icon: XCircle,
  },
};

const MODEL_DISPLAY_NAMES: Record<string, string> = {
  proteinsolver: 'ProteinSolver',
  proteinmpnn: 'ProteinMPNN',
  esmif1: 'ESM-IF1',
};

function formatModelName(name: string): string {
  return MODEL_DISPLAY_NAMES[name.toLowerCase()] ?? name;
}

function formatTimestamp(isoString: string): string {
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) {
    return isoString;
  }
  return parsed.toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

function getModelStatusStyle(status: ModelExecutionSummary['status']): {
  label: string;
  badgeClass: string;
  Icon: React.ComponentType<{ className?: string }>;
} {
  if (status === 'success') {
    return {
      label: 'Success',
      badgeClass: 'border-emerald-500/40 bg-emerald-500/15 text-emerald-200',
      Icon: CheckCircle2,
    };
  }
  if (status === 'incompatible') {
    return {
      label: 'Incompatible',
      badgeClass: 'border-amber-500/45 bg-amber-500/15 text-amber-200',
      Icon: AlertTriangle,
    };
  }
  return {
    label: 'Failed',
    badgeClass: 'border-red-500/45 bg-red-500/15 text-red-200',
    Icon: XCircle,
  };
}

export const GenerationSummaryCard: React.FC<GenerationSummaryCardProps> = ({ data }) => {
  const [copyStatus, setCopyStatus] = useState<'idle' | 'copied' | 'error'>('idle');
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const handleCopyGenerationId = async () => {
    if (copyTimerRef.current !== null) {
      window.clearTimeout(copyTimerRef.current);
    }

    try {
      if (!navigator.clipboard || typeof navigator.clipboard.writeText !== 'function') {
        throw new Error('Clipboard API unavailable');
      }
      await navigator.clipboard.writeText(data.generation_id);
      setCopyStatus('copied');
    } catch {
      setCopyStatus('error');
    }

    copyTimerRef.current = window.setTimeout(() => {
      setCopyStatus('idle');
      copyTimerRef.current = null;
    }, 2400);
  };

  const overallMeta = OVERALL_STATUS_META[data.overall_status] ?? {
    label: data.overall_status,
    badgeClass: 'border-slate-600/70 bg-slate-800/80 text-slate-200',
    Icon: Activity,
  };
  const OverallIcon = overallMeta.Icon;
  const modelEntries = Object.entries(data.model_execution_summaries ?? {});

  return (
    <section
      aria-labelledby="gen-summary-title"
      className="overflow-hidden rounded-xl border border-slate-800/90 bg-[#0b1426]/95 shadow-lg shadow-slate-950/35"
    >
      {/* Header & Run Metadata */}
      <div className="border-b border-slate-800/80 bg-[#070e1d]/90 p-5 sm:p-6 space-y-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-2.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-cyan-500/30 bg-cyan-500/10 text-cyan-300">
              <Activity className="h-4 w-4" aria-hidden="true" />
            </div>
            <div>
              <h2 id="gen-summary-title" className="text-base font-semibold text-white">
                2. Generation Execution Summary
              </h2>
              <p className="mt-0.5 text-xs text-slate-400">
                Sequential multi-model baseline run telemetry, candidate deduplication counts, and adapter diagnostics.
              </p>
            </div>
          </div>

          <span
            className={`inline-flex items-center gap-1.5 self-start sm:self-auto rounded-full border px-3 py-1 text-xs font-semibold ${overallMeta.badgeClass}`}
          >
            <OverallIcon className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{overallMeta.label}</span>
          </span>
        </div>

        {/* Metadata Strip */}
        <div className="grid grid-cols-1 gap-3 border-t border-slate-800/80 pt-3.5 text-xs sm:grid-cols-2 lg:grid-cols-5">
          <div className="lg:col-span-2">
            <span className="block text-[11px] text-slate-400">Generation Run ID</span>
            <div className="mt-1 flex flex-wrap items-center gap-2">
              <code
                className="max-w-full truncate rounded border border-slate-800 bg-[#040914] px-2 py-1 font-mono text-[11px] text-cyan-200"
                title={data.generation_id}
              >
                {data.generation_id}
              </code>
              <button
                type="button"
                onClick={handleCopyGenerationId}
                aria-label="Copy generation ID"
                className="inline-flex min-h-[32px] items-center gap-1.5 rounded-md border border-slate-700/80 bg-[#0b1426] px-2.5 py-1 text-[11px] font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#070e1d]"
              >
                {copyStatus === 'copied' ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                    <span className="text-emerald-300">Copied</span>
                  </>
                ) : copyStatus === 'error' ? (
                  <>
                    <AlertTriangle className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                    <span className="text-amber-300">Clipboard blocked</span>
                  </>
                ) : (
                  <>
                    <Copy className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                    <span>Copy ID</span>
                  </>
                )}
              </button>
            </div>
          </div>

          <div>
            <span className="block text-[11px] text-slate-400">Structure & Chain</span>
            <span
              className="mt-1 block truncate font-mono font-medium text-slate-100"
              title={`${data.structure_id} (Chain ${data.selected_chain}, Model ${data.model_index})`}
            >
              {data.structure_id} · Chain {data.selected_chain}
            </span>
          </div>

          <div>
            <span className="block text-[11px] text-slate-400">Target Length</span>
            <span className="mt-1 block font-mono font-semibold text-white">
              {data.target_sequence_length} AA · Model {data.model_index}
            </span>
          </div>

          <div>
            <span className="block text-[11px] text-slate-400">Completed At</span>
            <span className="mt-1 flex items-center gap-1.5 text-slate-200">
              <Clock className="h-3.5 w-3.5 shrink-0 text-cyan-400" aria-hidden="true" />
              <span className="truncate" title={data.timestamp}>
                {formatTimestamp(data.timestamp)}
              </span>
            </span>
          </div>
        </div>
      </div>

      {/* Body */}
      <div className="p-5 sm:p-6 space-y-6">
        {/* Aggregate Counters */}
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-4">
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span>Total Generated</span>
              <Layers className="h-4 w-4 text-cyan-400" aria-hidden="true" />
            </div>
            <p className="mt-2 font-mono text-2xl font-bold text-white tabular-nums">
              {data.total_candidates_generated}
            </p>
            <p className="mt-1 text-[11px] text-slate-400">
              Raw outputs across executed models
            </p>
          </div>

          <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-4">
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span>Unique Candidates</span>
              <Fingerprint className="h-4 w-4 text-teal-400" aria-hidden="true" />
            </div>
            <p className="mt-2 font-mono text-2xl font-bold text-cyan-200 tabular-nums">
              {data.unique_candidates_count}
            </p>
            <p className="mt-1 text-[11px] text-slate-400">
              Deduplicated canonical sequences
            </p>
          </div>

          <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-4">
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span>Novel vs. Target</span>
              <Sparkles className="h-4 w-4 text-emerald-400" aria-hidden="true" />
            </div>
            <p className="mt-2 font-mono text-2xl font-bold text-emerald-300 tabular-nums">
              {data.novel_candidates_count}
            </p>
            <p className="mt-1 text-[11px] text-slate-400">
              Distinct from native chain sequence
            </p>
          </div>

          <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-4">
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span>Duplicate Collisions</span>
              <Copy className="h-4 w-4 text-amber-400" aria-hidden="true" />
            </div>
            <p className="mt-2 font-mono text-2xl font-bold text-amber-200 tabular-nums">
              {data.duplicate_candidates_count}
            </p>
            <p className="mt-1 text-[11px] text-slate-400">
              Repeated within or across models
            </p>
          </div>
        </div>

        {/* Per-Model Execution Telemetry */}
        <div className="space-y-3">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">
              Per-Model Execution Telemetry
            </h3>
            <span className="text-xs text-slate-400">
              {modelEntries.length} model adapter{modelEntries.length === 1 ? '' : 's'} reported
            </span>
          </div>

          {modelEntries.length === 0 ? (
            <div className="rounded-lg border border-slate-800 bg-[#070e1d] p-4 text-xs text-slate-400">
              No per-model execution telemetry was returned for this run.
            </div>
          ) : (
            <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
              {modelEntries.map(([modelKey, summary]) => {
                const statusMeta = getModelStatusStyle(summary.status);
                const StatusIcon = statusMeta.Icon;

                return (
                  <div
                    key={modelKey}
                    className="flex flex-col justify-between rounded-lg border border-slate-800/90 bg-[#070e1d] p-4 space-y-3.5"
                  >
                    <div className="space-y-3">
                      <div className="flex items-start justify-between gap-2">
                        <div>
                          <span className="text-sm font-semibold text-white">
                            {formatModelName(summary.model_name || modelKey)}
                          </span>
                          <span className="mt-0.5 block font-mono text-[11px] text-slate-400">
                            {summary.model_name || modelKey}
                          </span>
                        </div>
                        <span
                          className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${statusMeta.badgeClass}`}
                        >
                          <StatusIcon className="h-3 w-3" aria-hidden="true" />
                          <span>{statusMeta.label}</span>
                        </span>
                      </div>

                      <dl className="grid grid-cols-2 gap-x-3 gap-y-2 border-t border-slate-800/80 pt-3 text-xs">
                        <div>
                          <dt className="text-[11px] text-slate-400">Candidates</dt>
                          <dd className="mt-0.5 font-mono font-semibold text-white">
                            {summary.num_candidates_generated}
                          </dd>
                        </div>
                        <div>
                          <dt className="text-[11px] text-slate-400">Execution Time</dt>
                          <dd className="mt-0.5 font-mono font-medium text-cyan-200">
                            {summary.execution_time_seconds.toFixed(2)} s
                          </dd>
                        </div>
                        <div>
                          <dt className="text-[11px] text-slate-400">Device</dt>
                          <dd className="mt-0.5 inline-flex items-center gap-1 font-mono text-slate-200">
                            <Cpu className="h-3 w-3 text-slate-400" aria-hidden="true" />
                            <span>{summary.device_used || 'cpu'}</span>
                          </dd>
                        </div>
                        <div>
                          <dt className="text-[11px] text-slate-400">Compatibility</dt>
                          <dd
                            className={`mt-0.5 font-medium ${
                              summary.is_compatible ? 'text-emerald-300' : 'text-amber-300'
                            }`}
                          >
                            {summary.is_compatible ? 'Compatible' : 'Incompatible'}
                          </dd>
                        </div>
                      </dl>

                      <div>
                        <span className="block text-[11px] text-slate-400">
                          Native Score Metrics
                        </span>
                        {summary.native_score_names && summary.native_score_names.length > 0 ? (
                          <div className="mt-1.5 flex flex-wrap gap-1.5">
                            {summary.native_score_names.map((metric) => (
                              <span
                                key={metric}
                                className="rounded border border-cyan-500/25 bg-cyan-500/10 px-2 py-0.5 font-mono text-[11px] text-cyan-200"
                              >
                                {metric}
                              </span>
                            ))}
                          </div>
                        ) : (
                          <span className="mt-1 block text-[11px] text-slate-500">
                            No native score fields reported
                          </span>
                        )}
                      </div>
                    </div>

                    {(summary.error_type || summary.error_message) && (
                      <div
                        role="note"
                        className="rounded-md border border-red-500/35 bg-red-950/35 p-3 text-xs text-red-200 space-y-1"
                      >
                        {summary.error_type && (
                          <p className="font-mono text-[11px] font-semibold text-red-300">
                            {summary.error_type}
                          </p>
                        )}
                        {summary.error_message && (
                          <p className="text-[11px] leading-relaxed text-red-100/90 break-words">
                            {summary.error_message}
                          </p>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </section>
  );
};
