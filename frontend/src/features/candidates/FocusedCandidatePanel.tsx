import React from 'react';
import { CandidateRecord } from '@/types/api';
import { Eye, X, Copy, Check, AlertTriangle } from 'lucide-react';
import { useCopyFeedback } from './useCopyFeedback';

interface FocusedCandidatePanelProps {
  candidate: CandidateRecord;
  onClearSelection: () => void;
}

const MODEL_META: Record<string, { label: string; pillClass: string }> = {
  proteinsolver: {
    label: 'ProteinSolver',
    pillClass: 'border-cyan-500/35 bg-cyan-500/15 text-cyan-200',
  },
  proteinmpnn: {
    label: 'ProteinMPNN',
    pillClass: 'border-teal-500/35 bg-teal-500/15 text-teal-200',
  },
  esmif1: {
    label: 'ESM-IF1',
    pillClass: 'border-indigo-400/35 bg-indigo-500/15 text-indigo-200',
  },
};

function getModelBadge(modelName: string) {
  return (
    MODEL_META[modelName.toLowerCase()] ?? {
      label: modelName,
      pillClass: 'border-slate-700 bg-slate-800/80 text-slate-200',
    }
  );
}

function formatScore4(val: number | null | undefined): string {
  return typeof val === 'number' && Number.isFinite(val) ? val.toFixed(4) : 'N/A';
}

export const FocusedCandidatePanel: React.FC<FocusedCandidatePanelProps> = ({
  candidate,
  onClearSelection,
}) => {
  const { copyText, getStatus } = useCopyFeedback();
  const idCopyStatus = getStatus('focused-candidate-id');
  const seqCopyStatus = getStatus('focused-candidate-sequence');

  const scoreEntries = Object.entries(candidate.model_scores ?? {});

  return (
    <section
      aria-labelledby="focused-candidate-heading"
      className="overflow-hidden rounded-xl border border-cyan-500/45 bg-[#0b1426]/95 shadow-lg shadow-cyan-950/25"
    >
      <div className="border-b border-slate-800/80 bg-[#070e1d] p-5 sm:p-6">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
          <div className="flex items-start gap-2.5 min-w-0">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-cyan-500/35 bg-cyan-500/15 text-cyan-300">
              <Eye className="h-4 w-4" aria-hidden="true" />
            </div>
            <div className="min-w-0">
              <span className="block text-[11px] font-semibold uppercase tracking-wider text-cyan-300">
                Focused Candidate Selection
              </span>
              <h2
                id="focused-candidate-heading"
                className="mt-0.5 truncate font-mono text-sm font-bold text-white sm:text-base"
                title={candidate.candidate_id}
              >
                {candidate.candidate_id}
              </h2>
              <p className="mt-0.5 text-xs text-slate-400">
                Highlighted from URL <code className="font-mono text-slate-300">candidate_id</code> parameter ({candidate.sequence_length} AA). Use Inspect inside the table below for full provenance records.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={onClearSelection}
            className="inline-flex min-h-[36px] shrink-0 items-center gap-1.5 self-start rounded-lg border border-slate-700/80 bg-[#0b1426] px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
            <span>Clear Selection</span>
          </button>
        </div>
      </div>

      <div className="p-5 sm:p-6 space-y-5">
        {/* Sequence Block with Separate Copy Actions */}
        <div className="space-y-2.5">
          <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-300">
              Amino-Acid Sequence ({candidate.sequence_length} AA)
            </span>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => copyText('focused-candidate-id', candidate.candidate_id)}
                aria-label={`Copy focused candidate ID ${candidate.candidate_id}`}
                className="inline-flex min-h-[36px] items-center gap-1.5 rounded-md border border-slate-700/80 bg-[#070e1d] px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                {idCopyStatus === 'copied' ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                    <span className="text-emerald-300">Copied</span>
                  </>
                ) : idCopyStatus === 'error' ? (
                  <>
                    <AlertTriangle className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                    <span className="text-amber-300">Clipboard blocked</span>
                  </>
                ) : (
                  <>
                    <Copy className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                    <span>Copy Candidate ID</span>
                  </>
                )}
              </button>

              <button
                type="button"
                onClick={() => copyText('focused-candidate-sequence', candidate.sequence)}
                aria-label={`Copy amino-acid sequence for ${candidate.candidate_id}`}
                className="inline-flex min-h-[36px] items-center gap-1.5 rounded-md border border-cyan-500/40 bg-cyan-500/15 px-3 py-1.5 text-xs font-semibold text-cyan-200 transition-colors hover:bg-cyan-500/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                {seqCopyStatus === 'copied' ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                    <span className="text-emerald-200">Copied</span>
                  </>
                ) : seqCopyStatus === 'error' ? (
                  <>
                    <AlertTriangle className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                    <span className="text-amber-200">Clipboard blocked</span>
                  </>
                ) : (
                  <>
                    <Copy className="h-3.5 w-3.5 text-cyan-300" aria-hidden="true" />
                    <span>Copy Sequence</span>
                  </>
                )}
              </button>
            </div>
          </div>

          <pre className="max-h-40 overflow-y-auto whitespace-pre-wrap break-all rounded-lg border border-slate-800 bg-[#040914] p-3.5 font-mono text-xs leading-relaxed text-cyan-100 select-all">
            {candidate.sequence}
          </pre>
        </div>

        {/* Metadata & Unmerged Native Scores */}
        <dl className="grid grid-cols-1 gap-3 border-t border-slate-800/80 pt-4 text-xs sm:grid-cols-2 lg:grid-cols-4">
          <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3">
            <dt className="text-[11px] text-slate-400">Source Models</dt>
            <dd className="mt-1.5 flex flex-wrap gap-1.5">
              {candidate.source_models.length > 0 ? (
                candidate.source_models.map((model) => {
                  const badge = getModelBadge(model);
                  return (
                    <span
                      key={model}
                      className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${badge.pillClass}`}
                    >
                      {badge.label}
                    </span>
                  );
                })
              ) : (
                <span className="text-slate-400">N/A</span>
              )}
            </dd>
          </div>

          <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3">
            <dt className="text-[11px] text-slate-400">Deduplication Status</dt>
            <dd className="mt-1.5 font-semibold text-white">
              {candidate.duplicate_status
                ? `Duplicate (${candidate.occurrence_count}× merged)`
                : `Unique (${candidate.occurrence_count}×)`}
            </dd>
          </div>

          <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3">
            <dt className="text-[11px] text-slate-400">Target Novelty</dt>
            <dd
              className={`mt-1.5 font-semibold ${
                candidate.identical_to_target ? 'text-amber-300' : 'text-emerald-300'
              }`}
            >
              {candidate.identical_to_target ? 'Identical to Target' : 'Novel Sequence'}
            </dd>
          </div>

          <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3">
            <dt className="text-[11px] text-slate-400">Native Model Scores</dt>
            <dd className="mt-1.5 space-y-1 font-mono text-[11px]">
              {scoreEntries.length > 0 ? (
                scoreEntries.map(([model, val]) => (
                  <div key={model} className="flex items-center justify-between gap-2">
                    <span className="text-slate-400">{getModelBadge(model).label}:</span>
                    <span
                      className="font-semibold text-white"
                      title={typeof val === 'number' ? String(val) : 'Unavailable'}
                    >
                      {formatScore4(val)}
                    </span>
                  </div>
                ))
              ) : (
                <span className="text-slate-400">N/A</span>
              )}
            </dd>
          </div>
        </dl>
      </div>
    </section>
  );
};
