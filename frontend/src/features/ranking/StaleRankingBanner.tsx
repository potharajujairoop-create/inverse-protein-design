import React from 'react';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';
import { Button } from '@/components/ui/Button';
import { AlertTriangle, HelpCircle, RefreshCw } from 'lucide-react';
import type { StalenessStatus } from '@/types/ranking';

interface StaleRankingBannerProps {
  isStale: boolean;
  stalenessStatus: StalenessStatus;
  staleReason?: string | null;
  onRerunRanking?: () => void;
  isRerunning?: boolean;
}

export const StaleRankingBanner: React.FC<StaleRankingBannerProps> = ({
  isStale,
  stalenessStatus,
  staleReason,
  onRerunRanking,
  isRerunning = false,
}) => {
  if (isStale || stalenessStatus === 'stale') {
    return (
      <Alert
        role="status"
        aria-live="polite"
        variant="warning"
        className="border-amber-500/40 bg-amber-950/30 text-amber-100 shadow-lg mb-4"
      >
        <AlertTriangle className="h-5 w-5 text-amber-400 mt-0.5 shrink-0" aria-hidden="true" />
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 w-full">
          <div>
            <AlertTitle className="text-sm font-semibold text-amber-200 flex items-center gap-2">
              Stale Ranking Results Detected
            </AlertTitle>
            <AlertDescription className="text-xs text-amber-100/90 mt-1 leading-relaxed">
              {staleReason ?? (
                'Underlying candidate cohort or property predictions have changed since this ranking was computed. Displayed Pareto fronts represent an earlier snapshot.'
              )}
            </AlertDescription>
          </div>
          {onRerunRanking && (
            <Button
              onClick={onRerunRanking}
              disabled={isRerunning}
              size="sm"
              variant="outline"
              className="shrink-0 bg-[#070e1d] hover:bg-amber-900/40 text-amber-100 border-amber-500/50 text-xs font-medium h-8 gap-1.5 focus-visible:ring-2 focus-visible:ring-amber-400"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${isRerunning ? 'animate-spin motion-reduce:animate-none' : ''}`}
                aria-hidden="true"
              />
              Re-run Pareto Ranking
            </Button>
          )}
        </div>
      </Alert>
    );
  }

  if (stalenessStatus === 'unknown') {
    return (
      <Alert
        role="status"
        aria-live="polite"
        variant="info"
        className="border-cyan-500/40 bg-cyan-950/25 text-cyan-100 shadow-lg mb-4"
      >
        <HelpCircle className="h-5 w-5 text-cyan-400 mt-0.5 shrink-0" aria-hidden="true" />
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 flex-1 w-full">
          <div>
            <AlertTitle className="text-sm font-semibold text-cyan-200 flex items-center gap-2">
              Historical Ranking Snapshot (Fingerprint Status Unknown)
            </AlertTitle>
            <AlertDescription className="text-xs text-cyan-100/85 mt-1 leading-relaxed">
              {staleReason ?? (
                'This historical ranking snapshot was executed before cohort fingerprinting was introduced. Its Pareto fronts are preserved as historical record, but cohort membership modifications cannot be automatically verified.'
              )}
            </AlertDescription>
          </div>
          {onRerunRanking && (
            <Button
              onClick={onRerunRanking}
              disabled={isRerunning}
              size="sm"
              variant="outline"
              className="shrink-0 bg-[#070e1d] hover:bg-cyan-900/40 text-cyan-100 border-cyan-500/50 text-xs font-medium h-8 gap-1.5 focus-visible:ring-2 focus-visible:ring-cyan-400"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${isRerunning ? 'animate-spin motion-reduce:animate-none' : ''}`}
                aria-hidden="true"
              />
              Re-run Pareto Ranking
            </Button>
          )}
        </div>
      </Alert>
    );
  }

  return null;
};

export default StaleRankingBanner;
