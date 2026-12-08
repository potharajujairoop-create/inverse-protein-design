import React from 'react';
import { Card, CardHeader, CardTitle, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import {
  Layers,
  Calendar,
  Binary,
  CheckCircle2,
  AlertTriangle,
  AlertCircle,
  HelpCircle,
  Copy,
  Check,
  ShieldCheck,
  FlaskConical,
  Hash,
} from 'lucide-react';
import type { ParetoRankingResponse } from '@/types/ranking';
import { useCopyFeedback } from '@/features/candidates/useCopyFeedback';

interface RankingMetadataCardProps {
  rankingData: ParetoRankingResponse;
}

export const RankingMetadataCard: React.FC<RankingMetadataCardProps> = ({ rankingData }) => {
  const { copyText, getStatus } = useCopyFeedback(2000);
  const runIdCopyStatus = getStatus('runId');
  const fingerprintCopyStatus = getStatus('fingerprint');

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
    <Card className="border-slate-800/90 bg-[#0b1426] text-slate-100 shadow-lg mb-6">
      <CardHeader className="pb-3 border-b border-slate-800 bg-[#070e1d]">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="flex items-center gap-2">
            <Layers className="h-4 w-4 text-cyan-400 shrink-0" aria-hidden="true" />
            <CardTitle className="text-sm font-semibold text-white">
              Ranking Execution Snapshot Metadata
            </CardTitle>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {rankingData.is_stale || rankingData.staleness_status === 'stale' ? (
              <Badge
                variant="warning"
                className="gap-1 text-[11px] border border-amber-500/40 bg-amber-500/15 text-amber-200"
              >
                <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                Snapshot Stale
              </Badge>
            ) : rankingData.staleness_status === 'unknown' ? (
              <Badge
                variant="info"
                className="gap-1 text-[11px] border border-cyan-500/40 bg-cyan-500/15 text-cyan-200"
              >
                <HelpCircle className="h-3 w-3" aria-hidden="true" />
                Status Unknown
              </Badge>
            ) : (
              <Badge
                variant="success"
                className="gap-1 text-[11px] border border-emerald-500/40 bg-emerald-500/15 text-emerald-200"
              >
                <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                Snapshot Current
              </Badge>
            )}

            <Badge
              variant={rankingData.require_complete_provenance ? 'success' : 'outline'}
              className={`text-[11px] ${
                rankingData.require_complete_provenance
                  ? 'border border-emerald-500/40 bg-emerald-500/15 text-emerald-200'
                  : 'border-slate-700 bg-slate-900 text-slate-300'
              }`}
            >
              <ShieldCheck className="h-3 w-3 mr-1" aria-hidden="true" />
              {rankingData.require_complete_provenance ? 'Strict Provenance' : 'Permissive'}
            </Badge>

            {rankingData.allow_mock && (
              <Badge
                variant="warning"
                className="text-[11px] border border-amber-500/40 bg-amber-500/15 text-amber-200"
              >
                <FlaskConical className="h-3 w-3 mr-1" aria-hidden="true" />
                Mock Doubles Allowed
              </Badge>
            )}
          </div>
        </div>
      </CardHeader>

      <CardContent className="pt-4 space-y-4">
        {/* Metric Summary Grid */}
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
          <div className="p-3 rounded-lg border border-slate-800 bg-[#040914]">
            <div className="text-[11px] font-medium text-slate-400 uppercase tracking-wider">Total Inputs</div>
            <div className="text-lg font-bold text-white mt-0.5 font-mono">{rankingData.total_input_candidates}</div>
            <div className="text-[10px] text-slate-400 mt-0.5">Submitted occurrences</div>
          </div>

          <div className="p-3 rounded-lg border border-slate-800 bg-[#040914]">
            <div className="text-[11px] font-medium text-slate-400 uppercase tracking-wider">Unique Sequences</div>
            <div className="text-lg font-bold text-white mt-0.5 font-mono">{rankingData.unique_sequences_count}</div>
            <div className="text-[10px] text-slate-400 mt-0.5">After coalescence</div>
          </div>

          <div className="p-3 rounded-lg border border-emerald-500/35 bg-emerald-950/25">
            <div className="text-[11px] font-medium text-emerald-200 uppercase tracking-wider">Eligible</div>
            <div className="text-lg font-bold text-emerald-300 mt-0.5 font-mono">{rankingData.eligible_candidates_count}</div>
            <div className="text-[10px] text-emerald-300/80 mt-0.5">Complete cases</div>
          </div>

          <div className="p-3 rounded-lg border border-rose-500/35 bg-rose-950/25">
            <div className="text-[11px] font-medium text-rose-200 uppercase tracking-wider">Ineligible</div>
            <div className="text-lg font-bold text-rose-300 mt-0.5 font-mono">{rankingData.ineligible_candidates_count}</div>
            <div className="text-[10px] text-rose-300/80 mt-0.5">Quarantined / Missing</div>
          </div>

          <div className="p-3 rounded-lg border border-cyan-500/35 bg-cyan-950/25">
            <div className="text-[11px] font-medium text-cyan-200 uppercase tracking-wider">Pareto Fronts</div>
            <div className="text-lg font-bold text-cyan-300 mt-0.5 font-mono">{rankingData.total_fronts}</div>
            <div className="text-[10px] text-cyan-300/80 mt-0.5">Non-dominated tiers</div>
          </div>

          <div className="p-3 rounded-lg border border-slate-800 bg-[#040914]">
            <div className="text-[11px] font-medium text-slate-400 uppercase tracking-wider">Front 1 Size</div>
            <div className="text-lg font-bold text-emerald-300 mt-0.5 font-mono">
              {rankingData.front_counts['1'] ?? rankingData.front_counts[1] ?? 0}
            </div>
            <div className="text-[10px] text-slate-400 mt-0.5">Pareto optimal</div>
          </div>
        </div>

        {/* Front Distribution Badges */}
        {rankingData.total_fronts > 0 && Object.keys(rankingData.front_counts).length > 0 && (
          <div className="flex flex-wrap items-center gap-2 p-2.5 rounded-lg bg-[#070e1d] border border-slate-800 text-xs">
            <span className="font-semibold text-slate-200 flex items-center gap-1.5 mr-1">
              <Binary className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
              Front Distribution:
            </span>
            {Object.entries(rankingData.front_counts)
              .sort(([a], [b]) => Number(a) - Number(b))
              .map(([frontNum, count]) => {
                const f = Number(frontNum);
                let badgeClass = 'bg-slate-900 text-slate-200 border-slate-700';
                if (f === 1) badgeClass = 'bg-emerald-500/15 text-emerald-200 border-emerald-500/40 font-semibold';
                else if (f === 2) badgeClass = 'bg-sky-500/15 text-sky-200 border-sky-500/40';
                else if (f === 3) badgeClass = 'bg-amber-500/15 text-amber-200 border-amber-500/40';
                else if (f >= 4) badgeClass = 'bg-violet-500/15 text-violet-200 border-violet-500/40';

                return (
                  <span
                    key={frontNum}
                    className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-md border text-[11px] ${badgeClass}`}
                  >
                    Front {frontNum}: <strong className="font-mono">{count}</strong>
                  </span>
                );
              })}
          </div>
        )}

        {/* Execution Details & Identifiers */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs pt-2 border-t border-slate-800">
          <div>
            <span className="text-slate-400 text-[11px] block">Ranking Run ID:</span>
            <div className="flex items-center gap-1.5 mt-0.5 font-mono text-[11px] text-slate-100">
              <span className="truncate max-w-[180px]" title={rankingData.ranking_run_id ?? 'Unpersisted'}>
                {rankingData.ranking_run_id ?? 'Unpersisted'}
              </span>
              {rankingData.ranking_run_id && (
                <button
                  type="button"
                  onClick={() => copyText('runId', rankingData.ranking_run_id!)}
                  aria-label="Copy Ranking Run ID"
                  className="inline-flex items-center gap-1 rounded px-1 py-0.5 text-slate-400 hover:bg-slate-800 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                  title="Copy Ranking Run ID"
                >
                  {runIdCopyStatus === 'copied' ? (
                    <>
                      <Check className="h-3 w-3 text-emerald-400" aria-hidden="true" />
                      <span className="text-[10px] text-emerald-300">Copied</span>
                    </>
                  ) : runIdCopyStatus === 'error' ? (
                    <>
                      <AlertCircle className="h-3 w-3 text-rose-400" aria-hidden="true" />
                      <span className="text-[10px] text-rose-300">Failed</span>
                    </>
                  ) : (
                    <Copy className="h-3 w-3" aria-hidden="true" />
                  )}
                </button>
              )}
            </div>
          </div>

          <div>
            <span className="text-slate-400 text-[11px] block">Generation ID:</span>
            <span className="font-mono text-[11px] text-slate-100 block truncate mt-0.5" title={rankingData.generation_id ?? 'None'}>
              {rankingData.generation_id ?? 'None'}
            </span>
          </div>

          <div>
            <span className="text-slate-400 text-[11px] block">Algorithm Engine:</span>
            <span className="font-mono text-[11px] text-cyan-200 block mt-0.5 break-all">
              {rankingData.algorithm_version}
            </span>
          </div>

          <div>
            <span className="text-slate-400 text-[11px] block">Execution Timestamp:</span>
            <span className="text-[11px] text-slate-200 mt-0.5 flex items-center gap-1">
              <Calendar className="h-3 w-3 text-slate-400 shrink-0" aria-hidden="true" />
              {formattedDate}
            </span>
          </div>
        </div>

        {/* Cohort Cryptographic Fingerprint */}
        {rankingData.cohort_fingerprint && (
          <div className="pt-2.5 border-t border-slate-800 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
            <div className="flex flex-wrap items-center gap-1.5 font-mono min-w-0">
              <Hash className="h-3.5 w-3.5 text-cyan-400 shrink-0" aria-hidden="true" />
              <span>SHA-256 Cohort Fingerprint:</span>
              <span className="text-slate-200 font-medium select-all" title={rankingData.cohort_fingerprint}>
                {rankingData.cohort_fingerprint.slice(0, 16)}...{rankingData.cohort_fingerprint.slice(-16)}
              </span>
            </div>
            <button
              type="button"
              onClick={() => copyText('fingerprint', rankingData.cohort_fingerprint!)}
              aria-label="Copy SHA-256 Cohort Fingerprint"
              className="rounded px-2 py-1 text-slate-300 hover:bg-slate-800 hover:text-cyan-200 flex items-center gap-1 text-[11px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
            >
              {fingerprintCopyStatus === 'copied' ? (
                <>
                  <Check className="h-3 w-3 text-emerald-400" aria-hidden="true" />
                  <span className="text-emerald-300 font-medium">Copied</span>
                </>
              ) : fingerprintCopyStatus === 'error' ? (
                <>
                  <AlertCircle className="h-3 w-3 text-rose-400" aria-hidden="true" />
                  <span className="text-rose-300 font-medium">Copy failed</span>
                </>
              ) : (
                <>
                  <Copy className="h-3 w-3" aria-hidden="true" />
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
