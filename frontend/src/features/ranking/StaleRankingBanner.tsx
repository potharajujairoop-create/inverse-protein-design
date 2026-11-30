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
      <Alert variant="warning" className="border-amber-300 bg-amber-50/90 text-amber-950 shadow-xs mb-4">
        <AlertTriangle className="h-5 w-5 text-amber-600 mt-0.5" />
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <AlertTitle className="text-sm font-semibold text-amber-900 flex items-center gap-2">
              Stale Ranking Results Detected
            </AlertTitle>
            <AlertDescription className="text-xs text-amber-800 mt-1 leading-relaxed">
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
              className="shrink-0 bg-white hover:bg-amber-100 text-amber-900 border-amber-300 text-xs font-medium h-8 gap-1.5"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isRerunning ? 'animate-spin' : ''}`} />
              Re-run Pareto Ranking
            </Button>
          )}
        </div>
      </Alert>
    );
  }

  if (stalenessStatus === 'unknown') {
    return (
      <Alert variant="info" className="border-sky-200 bg-sky-50/80 text-sky-950 shadow-xs mb-4">
        <HelpCircle className="h-5 w-5 text-sky-600 mt-0.5" />
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 flex-1">
          <div>
            <AlertTitle className="text-sm font-semibold text-sky-900 flex items-center gap-2">
              Historical Ranking Snapshot (Fingerprint Status Unknown)
            </AlertTitle>
            <AlertDescription className="text-xs text-sky-800 mt-1 leading-relaxed">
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
              className="shrink-0 bg-white hover:bg-sky-100 text-sky-900 border-sky-300 text-xs font-medium h-8 gap-1.5"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${isRerunning ? 'animate-spin' : ''}`} />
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
