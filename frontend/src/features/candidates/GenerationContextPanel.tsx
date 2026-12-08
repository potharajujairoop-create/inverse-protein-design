import React, { useState } from 'react';
import { OverallGenerationStatus } from '@/types/api';
import {
  Dna,
  Copy,
  Check,
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  CheckCircle2,
  XCircle,
  Activity,
} from 'lucide-react';
import { useCopyFeedback } from './useCopyFeedback';

interface GenerationContextPanelProps {
  structureId: string;
  targetSequence: string;
  candidatesCount: number;
  generationId?: string;
  selectedChain?: string;
  overallStatus?: OverallGenerationStatus;
}

const OVERALL_STATUS_DISPLAY: Record<
  OverallGenerationStatus,
  { label: string; className: string; Icon: React.ComponentType<{ className?: string }> }
> = {
  success: {
    label: 'Success',
    className: 'border-emerald-500/40 bg-emerald-500/15 text-emerald-200',
    Icon: CheckCircle2,
  },
  partial_success: {
    label: 'Partial Success',
    className: 'border-amber-500/45 bg-amber-500/15 text-amber-200',
    Icon: AlertTriangle,
  },
  no_candidates_produced: {
    label: 'No Candidates Produced',
    className: 'border-slate-600/70 bg-slate-800/80 text-slate-200',
    Icon: AlertTriangle,
  },
  failed: {
    label: 'Failed',
    className: 'border-red-500/45 bg-red-500/15 text-red-200',
    Icon: XCircle,
  },
};

export const GenerationContextPanel: React.FC<GenerationContextPanelProps> = ({
  structureId,
  targetSequence,
  candidatesCount,
  generationId,
  selectedChain,
  overallStatus,
}) => {
  const [showFullTarget, setShowFullTarget] = useState<boolean>(false);
  const { copyText, getStatus } = useCopyFeedback();

  const targetCopyStatus = getStatus('target-sequence');
  const genIdCopyStatus = getStatus('context-generation-id');

  const hasTargetSeq = targetSequence.trim().length > 0;
  const statusMeta = overallStatus ? OVERALL_STATUS_DISPLAY[overallStatus] : null;
  const StatusIcon = statusMeta?.Icon ?? Activity;

  return (
    <section
      aria-labelledby="gen-context-heading"
      className="overflow-hidden rounded-xl border border-slate-800/90 bg-[#0b1426]/95 shadow-lg shadow-slate-950/35"
    >
      <div className="border-b border-slate-800/80 bg-[#070e1d]/90 p-5 sm:p-6 space-y-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-2.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-cyan-500/30 bg-cyan-500/10 text-cyan-300">
              <Dna className="h-4 w-4" aria-hidden="true" />
            </div>
            <div>
              <h2 id="gen-context-heading" className="text-base font-semibold text-white">
                Generation & Target Structure Context
              </h2>
              <p className="mt-0.5 text-xs text-slate-400">
                Cohort metadata and target chain sequence passed into candidate exploration.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2 self-start sm:self-auto">
            {statusMeta && (
              <span
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-semibold ${statusMeta.className}`}
              >
                <StatusIcon className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{statusMeta.label}</span>
              </span>
            )}
            <span className="rounded-full border border-cyan-500/35 bg-cyan-500/15 px-3 py-1 font-mono text-xs font-semibold text-cyan-200">
              {candidatesCount} Unique Candidate{candidatesCount === 1 ? '' : 's'}
            </span>
          </div>
        </div>

        {/* Metadata Strip */}
        <dl className="grid grid-cols-1 gap-3 border-t border-slate-800/80 pt-4 text-xs sm:grid-cols-2 lg:grid-cols-5">
          <div className="lg:col-span-2">
            <dt className="text-[11px] text-slate-400">Generation ID</dt>
            <dd className="mt-1 flex flex-wrap items-center gap-2">
              {generationId ? (
                <>
                  <code
                    className="max-w-full truncate rounded border border-slate-800 bg-[#040914] px-2 py-1 font-mono text-[11px] text-cyan-200"
                    title={generationId}
                  >
                    {generationId}
                  </code>
                  <button
                    type="button"
                    onClick={() => copyText('context-generation-id', generationId)}
                    aria-label="Copy generation ID"
                    className="inline-flex min-h-[32px] items-center gap-1.5 rounded-md border border-slate-700/80 bg-[#0b1426] px-2.5 py-1 text-[11px] font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    {genIdCopyStatus === 'copied' ? (
                      <>
                        <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                        <span className="text-emerald-300">Copied</span>
                      </>
                    ) : genIdCopyStatus === 'error' ? (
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
                </>
              ) : (
                <span className="font-mono text-slate-400">N/A (Session state)</span>
              )}
            </dd>
          </div>

          <div>
            <dt className="text-[11px] text-slate-400">Target Structure ID</dt>
            <dd
              className="mt-1 truncate font-mono font-medium text-white"
              title={structureId || 'N/A'}
            >
              {structureId || 'N/A'}
            </dd>
          </div>

          <div>
            <dt className="text-[11px] text-slate-400">Selected Chain</dt>
            <dd className="mt-1 font-mono font-semibold text-white">
              {selectedChain ? `Chain ${selectedChain}` : 'N/A'}
            </dd>
          </div>

          <div>
            <dt className="text-[11px] text-slate-400">Target Length</dt>
            <dd className="mt-1 font-mono font-semibold text-cyan-200">
              {hasTargetSeq ? `${targetSequence.length} AA` : 'N/A'}
            </dd>
          </div>
        </dl>
      </div>

      {/* Collapsible Native Target Sequence Viewer */}
      <div className="p-5 sm:p-6">
        {hasTargetSeq ? (
          <div className="rounded-lg border border-slate-800/90 bg-[#070e1d] p-4 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-mono text-xs font-semibold uppercase tracking-wider text-slate-200">
                Native Backbone Sequence ({targetSequence.length} AA)
              </span>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => setShowFullTarget((prev) => !prev)}
                  aria-expanded={showFullTarget}
                  className="inline-flex min-h-[34px] items-center gap-1 rounded-md border border-slate-700/80 bg-[#0b1426] px-2.5 py-1 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/40 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  {showFullTarget ? (
                    <>
                      <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Collapse Sequence</span>
                    </>
                  ) : (
                    <>
                      <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Expand Sequence</span>
                    </>
                  )}
                </button>

                <button
                  type="button"
                  onClick={() => copyText('target-sequence', targetSequence)}
                  aria-label="Copy native backbone amino acid sequence"
                  className="inline-flex min-h-[34px] items-center gap-1.5 rounded-md border border-slate-700/80 bg-[#0b1426] px-3 py-1 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  {targetCopyStatus === 'copied' ? (
                    <>
                      <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                      <span className="text-emerald-300">Copied</span>
                    </>
                  ) : targetCopyStatus === 'error' ? (
                    <>
                      <AlertTriangle className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                      <span className="text-amber-300">Clipboard blocked</span>
                    </>
                  ) : (
                    <>
                      <Copy className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                      <span>Copy Target Sequence</span>
                    </>
                  )}
                </button>
              </div>
            </div>

            <div
              tabIndex={0}
              aria-label="Native target amino acid sequence"
              className={`rounded-lg border border-slate-800 bg-[#040914] p-3 font-mono text-xs leading-relaxed tracking-wider text-cyan-100 break-all select-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                showFullTarget ? 'max-h-60 overflow-y-auto' : 'max-h-20 overflow-y-auto'
              }`}
            >
              {targetSequence}
            </div>
            {targetCopyStatus === 'error' && (
              <p role="status" className="text-[11px] text-amber-300">
                Clipboard write permission was denied. Select the sequence block above to copy manually.
              </p>
            )}
          </div>
        ) : (
          <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] px-4 py-3 text-xs text-slate-400">
            Native target sequence is unavailable in the current session context.
          </div>
        )}
      </div>
    </section>
  );
};
