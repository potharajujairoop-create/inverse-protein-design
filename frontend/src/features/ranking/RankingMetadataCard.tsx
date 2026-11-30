import React, { useState } from 'react';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import {
  Layers,
  Calendar,
  Binary,
  CheckCircle2,
  AlertTriangle,
  HelpCircle,
  Copy,
  Check,
  ShieldCheck,
  FlaskConical,
  Hash,
} from 'lucide-react';
import type { ParetoRankingResponse } from '@/types/ranking';

interface RankingMetadataCardProps {
  rankingData: ParetoRankingResponse;
}

export const RankingMetadataCard: React.FC<RankingMetadataCardProps> = ({ rankingData }) => {
  const [copiedFingerprint, setCopiedFingerprint] = useState(false);
  const [copiedRunId, setCopiedRunId] = useState(false);

  const handleCopy = (text: string, type: 'fingerprint' | 'runId') => {
    navigator.clipboard.writeText(text);
    if (type === 'fingerprint') {
      setCopiedFingerprint(true);
      setTimeout(() => setCopiedFingerprint(false), 2000);
    } else {
      setCopiedRunId(true);
      setTimeout(() => setCopiedRunId(false), 2000);
    }
  };

  const formattedDate = rankingData.ranked_at
    ? new Date(rankingData.ranked_at).toLocaleString(undefined, {
        year: 'numeric',
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
        second: '2-digit',
        timeZoneName: 'short',
      })
    : 'Unknown';

  return (
    <Card className="border-slate-200 shadow-xs mb-6">
      <CardHeader className="pb-3 border-b border-slate-100 bg-slate-50/50">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-indigo-600" />
            <CardTitle className="text-sm font-semibold text-slate-900">
              Ranking Execution Snapshot Metadata
            </CardTitle>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {rankingData.is_stale || rankingData.staleness_status === 'stale' ? (
              <Badge variant="warning" className="gap-1 text-[11px]">
                <AlertTriangle className="h-3 w-3" />
                Snapshot Stale
              </Badge>
            ) : rankingData.staleness_status === 'unknown' ? (
              <Badge variant="info" className="gap-1 text-[11px]">
                <HelpCircle className="h-3 w-3" />
                Status Unknown
              </Badge>
            ) : (
              <Badge variant="success" className="gap-1 text-[11px]">
                <CheckCircle2 className="h-3 w-3" />
                Snapshot Current
              </Badge>
            )}

            <Badge variant={rankingData.require_complete_provenance ? 'success' : 'outline'} className="text-[11px]">
              <ShieldCheck className="h-3 w-3 mr-1" />
              {rankingData.require_complete_provenance ? 'Strict Provenance' : 'Permissive'}
            </Badge>

            {rankingData.allow_mock && (
              <Badge variant="warning" className="text-[11px]">
                <FlaskConical className="h-3 w-3 mr-1" />
                Mock Doubles Allowed
              </Badge>
            )}
          </div>
        </div>
      </CardHeader>

      <CardContent className="pt-4 space-y-4">
        {/* Metric Summary Grid */}
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
          <div className="p-3 rounded-lg border border-slate-200 bg-white">
            <div className="text-[11px] font-medium text-slate-500 uppercase tracking-wider">Total Inputs</div>
            <div className="text-lg font-bold text-slate-900 mt-0.5">{rankingData.total_input_candidates}</div>
            <div className="text-[10px] text-slate-400 mt-0.5">Submitted occurrences</div>
          </div>

          <div className="p-3 rounded-lg border border-slate-200 bg-white">
            <div className="text-[11px] font-medium text-slate-500 uppercase tracking-wider">Unique Sequences</div>
            <div className="text-lg font-bold text-slate-900 mt-0.5">{rankingData.unique_sequences_count}</div>
            <div className="text-[10px] text-slate-400 mt-0.5">After coalescence</div>
          </div>

          <div className="p-3 rounded-lg border border-emerald-200 bg-emerald-50/40">
            <div className="text-[11px] font-medium text-emerald-800 uppercase tracking-wider">Eligible</div>
            <div className="text-lg font-bold text-emerald-700 mt-0.5">{rankingData.eligible_candidates_count}</div>
            <div className="text-[10px] text-emerald-600 mt-0.5">Complete cases</div>
          </div>

          <div className="p-3 rounded-lg border border-red-200 bg-red-50/40">
            <div className="text-[11px] font-medium text-red-800 uppercase tracking-wider">Ineligible</div>
            <div className="text-lg font-bold text-red-700 mt-0.5">{rankingData.ineligible_candidates_count}</div>
            <div className="text-[10px] text-red-600 mt-0.5">Quarantined / Missing</div>
          </div>

          <div className="p-3 rounded-lg border border-indigo-200 bg-indigo-50/40">
            <div className="text-[11px] font-medium text-indigo-800 uppercase tracking-wider">Pareto Fronts</div>
            <div className="text-lg font-bold text-indigo-700 mt-0.5">{rankingData.total_fronts}</div>
            <div className="text-[10px] text-indigo-600 mt-0.5">Non-dominated tiers</div>
          </div>

          <div className="p-3 rounded-lg border border-slate-200 bg-white">
            <div className="text-[11px] font-medium text-slate-500 uppercase tracking-wider">Front 1 Size</div>
            <div className="text-lg font-bold text-slate-900 mt-0.5">
              {rankingData.front_counts['1'] ?? rankingData.front_counts[1] ?? 0}
            </div>
            <div className="text-[10px] text-slate-400 mt-0.5">Pareto optimal</div>
          </div>
        </div>

        {/* Front Distribution Badges */}
        {rankingData.total_fronts > 0 && Object.keys(rankingData.front_counts).length > 0 && (
          <div className="flex flex-wrap items-center gap-2 p-2.5 rounded-md bg-slate-50 border border-slate-200 text-xs">
            <span className="font-semibold text-slate-700 flex items-center gap-1.5 mr-1">
              <Binary className="h-3.5 w-3.5 text-indigo-600" />
              Front Distribution:
            </span>
            {Object.entries(rankingData.front_counts)
              .sort(([a], [b]) => Number(a) - Number(b))
              .map(([frontNum, count]) => {
                const f = Number(frontNum);
                let badgeClass = 'bg-slate-100 text-slate-800 border-slate-200';
                if (f === 1) badgeClass = 'bg-emerald-100 text-emerald-800 border-emerald-300 font-semibold';
                else if (f === 2) badgeClass = 'bg-blue-100 text-blue-800 border-blue-300';
                else if (f === 3) badgeClass = 'bg-amber-100 text-amber-800 border-amber-300';
                else if (f >= 4) badgeClass = 'bg-purple-100 text-purple-800 border-purple-300';

                return (
                  <span
                    key={frontNum}
                    className={`inline-flex items-center gap-1 px-2 py-0.5 rounded border text-[11px] ${badgeClass}`}
                  >
                    Front {frontNum}: <strong className="font-mono">{count}</strong>
                  </span>
                );
              })}
          </div>
        )}

        {/* Execution Details & Identifiers */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs pt-1 border-t border-slate-100">
          <div>
            <span className="text-slate-400 text-[11px] block">Ranking Run ID:</span>
            <div className="flex items-center gap-1 mt-0.5 font-mono text-[11px] text-slate-700">
              <span className="truncate max-w-[180px]" title={rankingData.ranking_run_id ?? 'Unpersisted'}>
                {rankingData.ranking_run_id ?? 'Unpersisted'}
              </span>
              {rankingData.ranking_run_id && (
                <button
                  type="button"
                  onClick={() => handleCopy(rankingData.ranking_run_id!, 'runId')}
                  className="text-slate-400 hover:text-slate-600 p-0.5"
                  title="Copy Ranking Run ID"
                >
                  {copiedRunId ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
                </button>
              )}
            </div>
          </div>

          <div>
            <span className="text-slate-400 text-[11px] block">Generation ID:</span>
            <span className="font-mono text-[11px] text-slate-700 block truncate mt-0.5" title={rankingData.generation_id ?? 'None'}>
              {rankingData.generation_id ?? 'None'}
            </span>
          </div>

          <div>
            <span className="text-slate-400 text-[11px] block">Algorithm Engine:</span>
            <span className="font-mono text-[11px] text-slate-700 block mt-0.5">
              {rankingData.algorithm_version}
            </span>
          </div>

          <div>
            <span className="text-slate-400 text-[11px] block">Execution Timestamp (UTC):</span>
            <span className="text-[11px] text-slate-700 block mt-0.5 flex items-center gap-1">
              <Calendar className="h-3 w-3 text-slate-400" />
              {formattedDate}
            </span>
          </div>
        </div>

        {/* Cohort Cryptographic Fingerprint */}
        {rankingData.cohort_fingerprint && (
          <div className="pt-2 border-t border-slate-100 flex items-center justify-between text-[11px] text-slate-500">
            <div className="flex items-center gap-1.5 font-mono">
              <Hash className="h-3.5 w-3.5 text-slate-400" />
              <span>SHA-256 Cohort Fingerprint:</span>
              <span className="text-slate-700 font-medium select-all" title={rankingData.cohort_fingerprint}>
                {rankingData.cohort_fingerprint.slice(0, 16)}...{rankingData.cohort_fingerprint.slice(-16)}
              </span>
            </div>
            <button
              type="button"
              onClick={() => handleCopy(rankingData.cohort_fingerprint!, 'fingerprint')}
              className="text-slate-400 hover:text-slate-700 flex items-center gap-1 text-[11px]"
            >
              {copiedFingerprint ? (
                <>
                  <Check className="h-3 w-3 text-emerald-600" />
                  <span className="text-emerald-600 font-medium">Copied</span>
                </>
              ) : (
                <>
                  <Copy className="h-3 w-3" />
                  <span>Copy Full Hash</span>
                </>
              )}
            </button>
          </div>
        )}
      </CardContent>
    </Card>
  );
};

export default RankingMetadataCard;
