import React from 'react';
import { SequenceEvaluationBatchResult } from '@/types/api';
import {
  Activity,
  CheckCircle2,
  AlertCircle,
  Copy,
  Layers,
  Sparkles,
} from 'lucide-react';

interface EvaluationOverviewCardProps {
  batchResult: SequenceEvaluationBatchResult;
}

function formatNumber(
  val: number | null | undefined,
  digits = 2,
  unit = ''
): string {
  if (val === null || val === undefined || !Number.isFinite(val)) {
    return '—';
  }
  return `${val.toFixed(digits)}${unit ? ` ${unit}` : ''}`;
}

function formatPercentage(val: number | null | undefined, digits = 1): string {
  if (val === null || val === undefined || !Number.isFinite(val)) {
    return '—';
  }
  return `${(val * 100).toFixed(digits)}%`;
}

export const EvaluationOverviewCard: React.FC<EvaluationOverviewCardProps> = ({ batchResult }) => {
  const {
    total_candidates,
    valid_candidates,
    invalid_candidates,
    unique_candidates,
    mean_molecular_weight,
    mean_gravy,
    mean_isoelectric_point,
    mean_instability_index,
    mean_identity_to_reference,
    collection_diversity,
    secondary_structure_summary,
  } = batchResult;

  const ssSummary = secondary_structure_summary as
    | {
        mean_helix_percentage?: number;
        mean_strand_percentage?: number;
        mean_coil_percentage?: number;
        mean_confidence?: number;
        total_evaluated?: number;
      }
    | null
    | undefined;

  return (
    <section
      aria-labelledby="eval-overview-title"
      className="overflow-hidden rounded-xl border border-slate-800/90 bg-[#0b1426]/95 shadow-lg shadow-slate-950/35"
    >
      <div className="border-b border-slate-800/80 bg-[#070e1d]/90 p-5 sm:p-6">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h3 id="eval-overview-title" className="text-base font-semibold text-white">
                Sequence Evaluation Summary
              </h3>
              <code className="rounded border border-slate-700/80 bg-[#040914] px-2 py-0.5 font-mono text-[11px] text-cyan-200">
                {batchResult.batch_id}
              </code>
            </div>
            <p className="mt-1 text-xs text-slate-400">
              In silico sequence descriptors, canonical validation, and collection-level summary metrics (ephemeral session state).
            </p>
          </div>
          <span className="self-start sm:self-auto rounded-full border border-cyan-500/35 bg-cyan-500/10 px-3 py-1 text-[11px] font-semibold text-cyan-200">
            Computational Evaluation
          </span>
        </div>
      </div>

      <div className="p-5 sm:p-6 space-y-6">
        {/* Candidate Count Metrics Strip */}
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3.5">
            <span className="flex items-center gap-1.5 text-[11px] font-medium text-slate-400">
              <Layers className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
              <span>Total Evaluated</span>
            </span>
            <div className="mt-1.5 font-mono text-xl font-bold text-white tabular-nums">
              {total_candidates}
            </div>
          </div>

          <div className="rounded-lg border border-emerald-500/30 bg-emerald-950/20 p-3.5">
            <span className="flex items-center gap-1.5 text-[11px] font-medium text-emerald-300">
              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
              <span>Valid Canonical</span>
            </span>
            <div className="mt-1.5 font-mono text-xl font-bold text-emerald-200 tabular-nums">
              {valid_candidates}
            </div>
          </div>

          <div className="rounded-lg border border-red-500/30 bg-red-950/20 p-3.5">
            <span className="flex items-center gap-1.5 text-[11px] font-medium text-red-300">
              <AlertCircle className="h-3.5 w-3.5 text-red-400" aria-hidden="true" />
              <span>Invalid / Errors</span>
            </span>
            <div className="mt-1.5 font-mono text-xl font-bold text-red-200 tabular-nums">
              {invalid_candidates}
            </div>
          </div>

          <div className="rounded-lg border border-teal-500/30 bg-teal-950/20 p-3.5">
            <span className="flex items-center gap-1.5 text-[11px] font-medium text-teal-300">
              <Copy className="h-3.5 w-3.5 text-teal-400" aria-hidden="true" />
              <span>Unique Sequences</span>
            </span>
            <div className="mt-1.5 font-mono text-xl font-bold text-teal-200 tabular-nums">
              {unique_candidates}
            </div>
          </div>
        </div>

        {/* Physicochemical Aggregate Metrics Grid */}
        <div className="space-y-3">
          <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300">
            <Activity className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
            <span>Aggregate Sequence Descriptors (Biopython ProtParam)</span>
          </h4>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3">
              <span className="block truncate text-[11px] font-medium text-slate-400" title="Mean Molecular Weight">
                Mean MW (Da)
              </span>
              <div className="mt-1 font-mono text-base font-bold text-white tabular-nums">
                {mean_molecular_weight !== null &&
                mean_molecular_weight !== undefined &&
                Number.isFinite(mean_molecular_weight)
                  ? `${mean_molecular_weight.toLocaleString(undefined, {
                      minimumFractionDigits: 1,
                      maximumFractionDigits: 2,
                    })} Da`
                  : '—'}
              </div>
              <span className="mt-0.5 block text-[10px] text-slate-400">Polypeptide + H₂O</span>
            </div>

            <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3">
              <span className="block truncate text-[11px] font-medium text-slate-400" title="Grand Average of Hydropathy">
                Mean GRAVY
              </span>
              <div className="mt-1 font-mono text-base font-bold text-white tabular-nums">
                {formatNumber(mean_gravy, 3)}
              </div>
              <span className="mt-0.5 block text-[10px] text-slate-400">Kyte &amp; Doolittle</span>
            </div>

            <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3">
              <span className="block truncate text-[11px] font-medium text-slate-400" title="Theoretical Isoelectric Point">
                Mean Theor. pI
              </span>
              <div className="mt-1 font-mono text-base font-bold text-white tabular-nums">
                {formatNumber(mean_isoelectric_point, 2)}
              </div>
              <span className="mt-0.5 block text-[10px] text-slate-400">Zero net charge pH</span>
            </div>

            <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3">
              <span className="block truncate text-[11px] font-medium text-slate-400" title="Guruprasad Instability Index">
                Instability Index
              </span>
              <div className="mt-1 font-mono text-base font-bold text-white tabular-nums">
                {formatNumber(mean_instability_index, 2)}
              </div>
              <span className="mt-0.5 block text-[10px] text-slate-400">
                {mean_instability_index !== null &&
                mean_instability_index !== undefined &&
                Number.isFinite(mean_instability_index)
                  ? mean_instability_index < 40
                    ? 'Pred. stable (< 40)'
                    : mean_instability_index > 40
                      ? 'Pred. unstable (> 40)'
                      : 'Threshold (40.0)'
                  : 'Guruprasad heuristic'}
              </span>
            </div>

            <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3">
              <span className="block truncate text-[11px] font-medium text-slate-400" title="Mean Sequence Identity to Target">
                Ref. Identity
              </span>
              <div className="mt-1 font-mono text-base font-bold text-cyan-200 tabular-nums">
                {formatPercentage(mean_identity_to_reference, 1)}
              </div>
              <span className="mt-0.5 block text-[10px] text-slate-400">BLOSUM62 alignment</span>
            </div>

            <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3">
              <span className="block truncate text-[11px] font-medium text-slate-400" title="Collection Sequence Diversity">
                Diversity
              </span>
              <div className="mt-1 font-mono text-base font-bold text-teal-200 tabular-nums">
                {formatNumber(collection_diversity, 4)}
              </div>
              <span className="mt-0.5 block text-[10px] text-slate-400">Pairwise divergence</span>
            </div>
          </div>
        </div>

        {/* Secondary Structure Summary (S4PRED) when available */}
        {ssSummary && ssSummary.total_evaluated && ssSummary.total_evaluated > 0 && (
          <div className="rounded-xl border border-indigo-400/35 bg-indigo-950/25 p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-indigo-200">
                <Sparkles className="h-3.5 w-3.5 text-indigo-300" aria-hidden="true" />
                <span>S4PRED Secondary Structure Ensemble Summary</span>
              </h4>
              <span className="rounded-full border border-indigo-400/35 bg-indigo-500/15 px-2.5 py-0.5 font-mono text-[10px] font-semibold text-indigo-200">
                {ssSummary.total_evaluated} Candidates Evaluated
              </span>
            </div>

            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3">
                <span className="block text-[10px] font-medium text-slate-400">Mean Helix (H)</span>
                <span className="mt-1 block font-mono text-sm font-bold text-purple-300 tabular-nums">
                  {formatNumber(ssSummary.mean_helix_percentage, 1, '%')}
                </span>
              </div>
              <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3">
                <span className="block text-[10px] font-medium text-slate-400">Mean Strand (E)</span>
                <span className="mt-1 block font-mono text-sm font-bold text-amber-300 tabular-nums">
                  {formatNumber(ssSummary.mean_strand_percentage, 1, '%')}
                </span>
              </div>
              <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3">
                <span className="block text-[10px] font-medium text-slate-400">Mean Coil (C)</span>
                <span className="mt-1 block font-mono text-sm font-bold text-slate-200 tabular-nums">
                  {formatNumber(ssSummary.mean_coil_percentage, 1, '%')}
                </span>
              </div>
              <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3">
                <span className="block text-[10px] font-medium text-slate-400">Mean Confidence (0–9)</span>
                <span className="mt-1 block font-mono text-sm font-bold text-indigo-200 tabular-nums">
                  {formatNumber(ssSummary.mean_confidence, 2)}
                </span>
              </div>
            </div>
          </div>
        )}
      </div>
    </section>
  );
};

export default EvaluationOverviewCard;
