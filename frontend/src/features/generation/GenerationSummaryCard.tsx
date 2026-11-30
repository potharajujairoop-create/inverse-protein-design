import React, { useState } from 'react';
import { BaselineGenerationResponse, ModelExecutionSummary } from '@/types/api';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import {
  Activity,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  Copy,
  Check,
  Cpu,
  Clock,
  Layers,
  Sparkles,
  FileCheck,
} from 'lucide-react';

interface GenerationSummaryCardProps {
  data: BaselineGenerationResponse;
}

export const GenerationSummaryCard: React.FC<GenerationSummaryCardProps> = ({ data }) => {
  const [copiedId, setCopiedId] = useState<boolean>(false);

  const handleCopyGenerationId = () => {
    navigator.clipboard.writeText(data.generation_id);
    setCopiedId(true);
    setTimeout(() => setCopiedId(false), 2000);
  };

  const getOverallStatusBadge = (status: BaselineGenerationResponse['overall_status']) => {
    switch (status) {
      case 'success':
        return (
          <Badge variant="success" className="gap-1.5 px-3 py-1 text-xs">
            <CheckCircle2 className="h-3.5 w-3.5" />
            Status: SUCCESS
          </Badge>
        );
      case 'partial_success':
        return (
          <Badge variant="warning" className="gap-1.5 px-3 py-1 text-xs">
            <AlertTriangle className="h-3.5 w-3.5" />
            Status: PARTIAL SUCCESS
          </Badge>
        );
      case 'no_candidates_produced':
        return (
          <Badge variant="secondary" className="gap-1.5 px-3 py-1 text-xs text-slate-700">
            <AlertTriangle className="h-3.5 w-3.5" />
            Status: NO CANDIDATES PRODUCED
          </Badge>
        );
      case 'failed':
      default:
        return (
          <Badge variant="destructive" className="gap-1.5 px-3 py-1 text-xs">
            <XCircle className="h-3.5 w-3.5" />
            Status: FAILED
          </Badge>
        );
    }
  };

  const getModelDisplayName = (modelKey: string): string => {
    switch (modelKey.toLowerCase()) {
      case 'proteinsolver':
        return 'ProteinSolver (Graph NN)';
      case 'proteinmpnn':
        return 'ProteinMPNN (Message Passing)';
      case 'esmif1':
        return 'ESM-IF1 (Inverse Folding Transformer)';
      default:
        return modelKey;
    }
  };

  const getModelStatusBadge = (summary: ModelExecutionSummary) => {
    switch (summary.status) {
      case 'success':
        return (
          <Badge variant="success" className="text-[11px] gap-1">
            <CheckCircle2 className="h-3 w-3" />
            Success
          </Badge>
        );
      case 'incompatible':
        return (
          <Badge variant="warning" className="text-[11px] gap-1">
            <AlertTriangle className="h-3 w-3" />
            Incompatible
          </Badge>
        );
      case 'failed':
      default:
        return (
          <Badge variant="destructive" className="text-[11px] gap-1">
            <XCircle className="h-3 w-3" />
            Failed
          </Badge>
        );
    }
  };

  const formattedTimestamp = new Date(data.timestamp).toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });

  return (
    <Card className="border-slate-200 shadow-sm space-y-6">
      {/* Header */}
      <CardHeader className="border-b border-slate-100 bg-slate-50/50 pb-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="flex items-center gap-2">
            <Activity className="h-5 w-5 text-blue-600" />
            <div>
              <CardTitle className="text-base font-semibold">
                2. Generation Telemetry & Execution Summary
              </CardTitle>
              <CardDescription className="text-xs mt-0.5">
                Multi-model baseline results, deduplicated candidate counts, and generator device telemetry.
              </CardDescription>
            </div>
          </div>
          <div>{getOverallStatusBadge(data.overall_status)}</div>
        </div>

        {/* Run Metadata Bar */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mt-4 pt-3 border-t border-slate-200 text-xs">
          <div>
            <span className="text-slate-400 block text-[11px]">Generation Run ID:</span>
            <div className="flex items-center gap-1.5 mt-0.5">
              <span className="font-mono font-medium text-slate-800 truncate" title={data.generation_id}>
                {data.generation_id}
              </span>
              <button
                type="button"
                onClick={handleCopyGenerationId}
                className="text-slate-400 hover:text-slate-700 p-0.5"
                title="Copy Generation ID"
              >
                {copiedId ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
              </button>
            </div>
          </div>
          <div>
            <span className="text-slate-400 block text-[11px]">Target Structure:</span>
            <span className="font-mono font-medium text-slate-800 truncate block">
              {data.structure_id} (Chain {data.selected_chain})
            </span>
          </div>
          <div>
            <span className="text-slate-400 block text-[11px]">Native Sequence Length:</span>
            <span className="font-semibold text-slate-800">{data.target_sequence_length} AA</span>
          </div>
          <div>
            <span className="text-slate-400 block text-[11px]">Execution Timestamp:</span>
            <span className="font-medium text-slate-800">{formattedTimestamp}</span>
          </div>
        </div>
      </CardHeader>

      <CardContent className="space-y-6 pt-2">
        {/* Candidate Count Aggregate Metric Tiles */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-4">
          {/* 1. Total Raw Generated */}
          <div className="rounded-lg border border-slate-200 bg-white p-3.5 shadow-sm space-y-1">
            <span className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider flex items-center gap-1.5">
              <Layers className="h-3.5 w-3.5 text-slate-400" />
              Raw Generated
            </span>
            <div className="text-2xl font-bold text-slate-900">{data.total_candidates_generated}</div>
            <p className="text-[11px] text-slate-400">Total raw candidate instances</p>
          </div>

          {/* 2. Unique Candidates */}
          <div className="rounded-lg border border-emerald-200 bg-emerald-50/50 p-3.5 shadow-sm space-y-1">
            <span className="text-[11px] font-semibold text-emerald-700 uppercase tracking-wider flex items-center gap-1.5">
              <Sparkles className="h-3.5 w-3.5 text-emerald-600" />
              Unique Candidates
            </span>
            <div className="text-2xl font-bold text-emerald-900">{data.unique_candidates_count}</div>
            <p className="text-[11px] text-emerald-600">Deduplicated by SHA-256</p>
          </div>

          {/* 3. Novel Sequences */}
          <div className="rounded-lg border border-blue-200 bg-blue-50/50 p-3.5 shadow-sm space-y-1">
            <span className="text-[11px] font-semibold text-blue-700 uppercase tracking-wider flex items-center gap-1.5">
              <FileCheck className="h-3.5 w-3.5 text-blue-600" />
              Novel Sequences
            </span>
            <div className="text-2xl font-bold text-blue-900">{data.novel_candidates_count}</div>
            <p className="text-[11px] text-blue-600">Differ from target backbone</p>
          </div>

          {/* 4. Duplicates Merged */}
          <div className="rounded-lg border border-amber-200 bg-amber-50/50 p-3.5 shadow-sm space-y-1">
            <span className="text-[11px] font-semibold text-amber-700 uppercase tracking-wider flex items-center gap-1.5">
              <Layers className="h-3.5 w-3.5 text-amber-600" />
              Duplicates Merged
            </span>
            <div className="text-2xl font-bold text-amber-900">{data.duplicate_candidates_count}</div>
            <p className="text-[11px] text-amber-600">Cross-model convergence</p>
          </div>
        </div>

        {/* Model Execution Breakdown Section */}
        <div className="space-y-3">
          <h4 className="text-xs font-semibold text-slate-800 uppercase tracking-wider flex items-center gap-1.5">
            <Cpu className="h-3.5 w-3.5 text-slate-500" />
            Generator Telemetry & Native Scoring Breakdown
          </h4>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            {Object.entries(data.model_execution_summaries).map(([modelKey, summary]) => (
              <div
                key={modelKey}
                className={`rounded-lg border p-4 space-y-3 shadow-sm transition-colors ${
                  summary.status === 'success'
                    ? 'border-slate-200 bg-white'
                    : summary.status === 'incompatible'
                    ? 'border-amber-200 bg-amber-50/40'
                    : 'border-red-200 bg-red-50/40'
                }`}
              >
                {/* Header */}
                <div className="flex items-start justify-between gap-2 border-b border-slate-100 pb-2.5">
                  <div>
                    <h5 className="text-xs font-bold text-slate-900">{getModelDisplayName(modelKey)}</h5>
                    <span className="font-mono text-[10px] text-slate-400 block">{summary.model_name}</span>
                  </div>
                  <div>{getModelStatusBadge(summary)}</div>
                </div>

                {/* Metrics */}
                <div className="grid grid-cols-2 gap-2 text-xs">
                  <div>
                    <span className="text-slate-400 block text-[10px]">Candidates:</span>
                    <span className="font-bold text-slate-800">{summary.num_candidates_generated}</span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px]">Execution Time:</span>
                    <span className="font-semibold text-slate-800 flex items-center gap-1">
                      <Clock className="h-3 w-3 text-slate-400" />
                      {summary.execution_time_seconds.toFixed(2)}s
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px]">Device:</span>
                    <span className="font-mono font-medium text-slate-700 uppercase text-[11px]">
                      {summary.device_used}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px]">Compatibility:</span>
                    <span className="font-medium text-slate-700">
                      {summary.is_compatible ? 'Compatible' : 'Incompatible'}
                    </span>
                  </div>
                </div>

                {/* Native Scores */}
                {summary.native_score_names.length > 0 && (
                  <div className="pt-2 border-t border-slate-100 text-[11px]">
                    <span className="text-slate-400 block text-[10px] mb-1">Native Scoring Metric:</span>
                    <div className="flex flex-wrap gap-1">
                      {summary.native_score_names.map((scoreName) => (
                        <code
                          key={scoreName}
                          className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-700 font-mono"
                        >
                          {scoreName}
                        </code>
                      ))}
                    </div>
                  </div>
                )}

                {/* Error Banner */}
                {summary.error_message && (
                  <div className="rounded bg-red-100/70 p-2 text-xs text-red-700 space-y-0.5 border border-red-200">
                    <span className="font-semibold block text-[11px]">
                      {summary.error_type || 'Execution Error'}:
                    </span>
                    <p className="text-[11px] leading-tight break-words">{summary.error_message}</p>
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      </CardContent>
    </Card>
  );
};

export default GenerationSummaryCard;