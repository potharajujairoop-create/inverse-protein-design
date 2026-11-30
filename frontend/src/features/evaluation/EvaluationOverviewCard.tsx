import React from 'react';
import { SequenceEvaluationBatchResult } from '@/types/api';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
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

  // Format numeric values safely without converting null to zero
  const formatNumber = (
    val: number | null | undefined,
    digits: number = 2,
    unit: string = ''
  ): string => {
    if (val === null || val === undefined || Number.isNaN(val)) {
      return '—';
    }
    return `${val.toFixed(digits)}${unit ? ` ${unit}` : ''}`;
  };

  const formatPercentage = (val: number | null | undefined, digits: number = 1): string => {
    if (val === null || val === undefined || Number.isNaN(val)) {
      return '—';
    }
    return `${(val * 100).toFixed(digits)}%`;
  };

  // Safe cast for secondary structure summary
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
    <Card className="border border-slate-200 shadow-sm">
      <CardHeader className="pb-3 border-b border-slate-100 bg-slate-50/50">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
          <div>
            <div className="flex items-center gap-2">
              <CardTitle className="text-base font-semibold text-slate-900">
                Sequence Evaluation Summary
              </CardTitle>
              <Badge variant="outline" className="text-[11px] font-mono text-slate-600 bg-white">
                {batchResult.batch_id}
              </Badge>
            </div>
            <CardDescription className="text-xs text-slate-500 mt-0.5">
              In silico sequence descriptors, canonical validation, and population-level metrics.
            </CardDescription>
          </div>
          <div className="flex items-center gap-2">
            <Badge variant="secondary" className="text-xs font-medium">
              Computational Evaluation
            </Badge>
          </div>
        </div>
      </CardHeader>

      <CardContent className="p-5 space-y-6">
        {/* Candidate Count Metrics Strip */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
          <div className="p-3 rounded-lg border border-slate-200 bg-slate-50">
            <span className="text-[11px] font-medium text-slate-500 flex items-center gap-1.5">
              <Layers className="h-3.5 w-3.5 text-slate-400" />
              Total Evaluated
            </span>
            <div className="text-xl font-bold text-slate-900 mt-1 font-mono">
              {total_candidates}
            </div>
          </div>

          <div className="p-3 rounded-lg border border-emerald-200 bg-emerald-50/50">
            <span className="text-[11px] font-medium text-emerald-700 flex items-center gap-1.5">
              <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
              Valid Canonical
            </span>
            <div className="text-xl font-bold text-emerald-900 mt-1 font-mono">
              {valid_candidates}
            </div>
          </div>

          <div className="p-3 rounded-lg border border-red-200 bg-red-50/40">
            <span className="text-[11px] font-medium text-red-700 flex items-center gap-1.5">
              <AlertCircle className="h-3.5 w-3.5 text-red-500" />
              Invalid / Errors
            </span>
            <div className="text-xl font-bold text-red-900 mt-1 font-mono">
              {invalid_candidates}
            </div>
          </div>

          <div className="p-3 rounded-lg border border-blue-200 bg-blue-50/40">
            <span className="text-[11px] font-medium text-blue-700 flex items-center gap-1.5">
              <Copy className="h-3.5 w-3.5 text-blue-500" />
              Unique Sequences
            </span>
            <div className="text-xl font-bold text-blue-900 mt-1 font-mono">
              {unique_candidates}
            </div>
          </div>
        </div>

        {/* Physicochemical Aggregate Metrics Grid */}
        <div>
          <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-500 mb-3 flex items-center gap-1.5">
            <Activity className="h-3.5 w-3.5 text-slate-400" />
            Aggregate Sequence Descriptors (Biopython ProtParam)
          </h4>
          <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
            {/* Molecular Weight */}
            <div className="p-3 rounded-lg border border-slate-200 bg-white shadow-xs">
              <span className="text-[11px] font-medium text-slate-500 block truncate" title="Mean Molecular Weight">
                Mean MW (Da)
              </span>
              <div className="text-base font-bold text-slate-800 mt-1 font-mono">
                {mean_molecular_weight !== null && mean_molecular_weight !== undefined
                  ? `${mean_molecular_weight.toLocaleString(undefined, {
                      minimumFractionDigits: 1,
                      maximumFractionDigits: 2,
                    })} Da`
                  : '—'}
              </div>
              <span className="text-[10px] text-slate-400 block mt-0.5">Polypeptide + H₂O</span>
            </div>

            {/* GRAVY */}
            <div className="p-3 rounded-lg border border-slate-200 bg-white shadow-xs">
              <span className="text-[11px] font-medium text-slate-500 block truncate" title="Grand Average of Hydropathy">
                Mean GRAVY
              </span>
              <div className="text-base font-bold text-slate-800 mt-1 font-mono">
                {formatNumber(mean_gravy, 3)}
              </div>
              <span className="text-[10px] text-slate-400 block mt-0.5">Kyte & Doolittle</span>
            </div>

            {/* Isoelectric Point */}
            <div className="p-3 rounded-lg border border-slate-200 bg-white shadow-xs">
              <span className="text-[11px] font-medium text-slate-500 block truncate" title="Theoretical Isoelectric Point">
                Mean Theor. pI
              </span>
              <div className="text-base font-bold text-slate-800 mt-1 font-mono">
                {formatNumber(mean_isoelectric_point, 2)}
              </div>
              <span className="text-[10px] text-slate-400 block mt-0.5">Zero net charge</span>
            </div>

            {/* Instability Index */}
            <div className="p-3 rounded-lg border border-slate-200 bg-white shadow-xs">
              <span className="text-[11px] font-medium text-slate-500 block truncate" title="Guruprasad Instability Index">
                Instability Index
              </span>
              <div className="text-base font-bold text-slate-800 mt-1 font-mono">
                {formatNumber(mean_instability_index, 2)}
              </div>
              <span className="text-[10px] text-slate-400 block mt-0.5">
                {mean_instability_index !== null && mean_instability_index !== undefined
                  ? mean_instability_index < 40
                    ? 'Pred. stable (< 40)'
                    : mean_instability_index > 40
                    ? 'Pred. unstable (> 40)'
                    : 'Threshold (40.0)'
                  : 'Guruprasad heuristic'}
              </span>
            </div>

            {/* Reference Identity */}
            <div className="p-3 rounded-lg border border-slate-200 bg-white shadow-xs">
              <span className="text-[11px] font-medium text-slate-500 block truncate" title="Mean Sequence Identity to Target">
                Ref. Identity
              </span>
              <div className="text-base font-bold text-slate-800 mt-1 font-mono">
                {formatPercentage(mean_identity_to_reference, 1)}
              </div>
              <span className="text-[10px] text-slate-400 block mt-0.5">BLOSUM62 alignment</span>
            </div>

            {/* Collection Diversity */}
            <div className="p-3 rounded-lg border border-slate-200 bg-white shadow-xs">
              <span className="text-[11px] font-medium text-slate-500 block truncate" title="Collection Sequence Diversity">
                Diversity
              </span>
              <div className="text-base font-bold text-slate-800 mt-1 font-mono">
                {formatNumber(collection_diversity, 4)}
              </div>
              <span className="text-[10px] text-slate-400 block mt-0.5">Pairwise divergence</span>
            </div>
          </div>
        </div>

        {/* Secondary Structure Summary (S4PRED) when available */}
        {ssSummary && ssSummary.total_evaluated && ssSummary.total_evaluated > 0 && (
          <div className="p-4 rounded-lg border border-indigo-200 bg-indigo-50/40">
            <div className="flex items-center justify-between mb-3">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-indigo-900 flex items-center gap-1.5">
                <Sparkles className="h-3.5 w-3.5 text-indigo-600" />
                S4PRED Secondary Structure Ensemble Summary
              </h4>
              <Badge variant="outline" className="text-[10px] bg-white border-indigo-200 text-indigo-800">
                {ssSummary.total_evaluated} Candidates Evaluated
              </Badge>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
              <div className="bg-white p-2.5 rounded border border-indigo-100">
                <span className="text-[10px] font-medium text-slate-500 block">Mean Helix (H)</span>
                <span className="text-sm font-bold text-purple-700 font-mono">
                  {formatNumber(ssSummary.mean_helix_percentage, 1, '%')}
                </span>
              </div>
              <div className="bg-white p-2.5 rounded border border-indigo-100">
                <span className="text-[10px] font-medium text-slate-500 block">Mean Strand (E)</span>
                <span className="text-sm font-bold text-amber-700 font-mono">
                  {formatNumber(ssSummary.mean_strand_percentage, 1, '%')}
                </span>
              </div>
              <div className="bg-white p-2.5 rounded border border-indigo-100">
                <span className="text-[10px] font-medium text-slate-500 block">Mean Coil (C)</span>
                <span className="text-sm font-bold text-slate-700 font-mono">
                  {formatNumber(ssSummary.mean_coil_percentage, 1, '%')}
                </span>
              </div>
              <div className="bg-white p-2.5 rounded border border-indigo-100">
                <span className="text-[10px] font-medium text-slate-500 block">Mean Confidence (0–9)</span>
                <span className="text-sm font-bold text-indigo-700 font-mono">
                  {formatNumber(ssSummary.mean_confidence, 2)}
                </span>
              </div>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
};

export default EvaluationOverviewCard;
