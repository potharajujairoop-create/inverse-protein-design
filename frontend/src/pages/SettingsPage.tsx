import React from 'react';
import PageContainer from '@/components/layout/PageContainer';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Server, ShieldCheck, RefreshCw } from 'lucide-react';
import { useHealth } from '@/hooks/useHealth';
import type { SystemHealthResponse } from '@/types/health';

export interface SettingsHealthPresentation {
  state: 'checking' | 'online' | 'offline';
  label: string;
}

/**
 * Computes unambiguous health presentation state without ever displaying "vundefined"
 * or leaving failed requests stuck in a "Checking..." state.
 */
export function resolveSettingsHealthStatus(params: {
  health?: SystemHealthResponse;
  isLoading: boolean;
  isError: boolean;
}): SettingsHealthPresentation {
  const { health, isLoading, isError } = params;
  if (isLoading && !health && !isError) {
    return { state: 'checking', label: 'Checking...' };
  }
  if (health && !isError) {
    const cleanVersion =
      typeof health.version === 'string' && health.version.trim().length > 0
        ? health.version.trim()
        : null;
    return {
      state: 'online',
      label: cleanVersion ? `API Online (v${cleanVersion})` : 'API Online',
    };
  }
  return { state: 'offline', label: 'API Offline' };
}

export const SettingsPage: React.FC = () => {
  const { data: health, isLoading, isFetching, isError, refetch } = useHealth();
  const healthStatus = resolveSettingsHealthStatus({ health, isLoading, isError });

  const statusBadgeClass =
    healthStatus.state === 'online'
      ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-200'
      : healthStatus.state === 'checking'
      ? 'border-amber-500/40 bg-amber-500/15 text-amber-200'
      : 'border-rose-500/40 bg-rose-500/15 text-rose-200';

  return (
    <PageContainer
      surface="dark"
      className="max-w-[1600px] space-y-6"
      title="Platform Settings & Diagnostics"
      description="Inspect environment variables, API endpoints, timeout configurations, and compute device telemetry."
      badge={
        <Badge
          variant="outline"
          className="border-cyan-500/40 bg-cyan-500/10 text-cyan-200 font-mono text-[11px]"
        >
          Configuration
        </Badge>
      }
    >
      <div className="grid gap-6 md:grid-cols-2">
        {/* Runtime Environment */}
        <Card className="border-slate-800/90 bg-[#0b1426] text-slate-100 shadow-lg">
          <CardHeader className="border-b border-slate-800 bg-[#070e1d]">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <div className="flex items-center gap-2">
                  <Server className="h-4 w-4 text-cyan-400 shrink-0" aria-hidden="true" />
                  <CardTitle className="text-sm font-semibold text-white">
                    Backend Runtime Environment
                  </CardTitle>
                </div>
                <CardDescription className="text-xs text-slate-400 mt-1">
                  FastAPI application connection settings
                </CardDescription>
              </div>
              <Button
                type="button"
                variant="outline"
                size="sm"
                onClick={() => refetch()}
                disabled={isFetching}
                className="h-8 gap-1.5 border-slate-700 bg-[#040914] px-2.5 text-xs text-slate-200 hover:border-cyan-500/45 hover:bg-slate-900 hover:text-white focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                <RefreshCw
                  className={`h-3.5 w-3.5 text-cyan-300 ${
                    isFetching ? 'animate-spin motion-reduce:animate-none' : ''
                  }`}
                  aria-hidden="true"
                />
                <span>Check</span>
              </Button>
            </div>
          </CardHeader>
          <CardContent className="pt-4 space-y-1 text-xs">
            <div className="flex flex-col gap-1 py-2.5 border-b border-slate-800/80 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
              <span className="text-slate-400 shrink-0">API Base URL:</span>
              <code className="font-mono text-cyan-200 break-all sm:text-right">
                {import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'}
              </code>
            </div>
            <div className="flex flex-col gap-1 py-2.5 border-b border-slate-800/80 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
              <span className="text-slate-400 shrink-0">HTTP Client Timeout:</span>
              <span className="font-mono text-slate-100 sm:text-right">120,000 ms (120s)</span>
            </div>
            <div className="flex flex-col gap-1 py-2.5 border-b border-slate-800/80 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
              <span className="text-slate-400 shrink-0">CORS Allowed Origins:</span>
              <span className="font-mono text-slate-100 break-all sm:text-right">
                http://localhost:5173, http://localhost:3000
              </span>
            </div>
            <div className="flex flex-col gap-1.5 pt-2.5 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
              <span className="text-slate-400 shrink-0">Service Status:</span>
              <div role="status" aria-live="polite" className="flex items-center gap-2 sm:justify-end">
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 font-mono text-[11px] font-medium ${statusBadgeClass}`}
                >
                  <span
                    className={`h-2 w-2 rounded-full shrink-0 ${
                      healthStatus.state === 'online'
                        ? 'bg-emerald-400'
                        : healthStatus.state === 'checking'
                        ? 'bg-amber-400 animate-pulse motion-reduce:animate-none'
                        : 'bg-rose-400'
                    }`}
                    aria-hidden="true"
                  />
                  <span>{healthStatus.label}</span>
                </span>
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Security & Validation */}
        <Card className="border-slate-800/90 bg-[#0b1426] text-slate-100 shadow-lg">
          <CardHeader className="border-b border-slate-800 bg-[#070e1d]">
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-emerald-400 shrink-0" aria-hidden="true" />
              <CardTitle className="text-sm font-semibold text-white">
                Scientific Validation &amp; Limits
              </CardTitle>
            </div>
            <CardDescription className="text-xs text-slate-400 mt-1">
              Hard limits and fail-closed security guarantees
            </CardDescription>
          </CardHeader>
          <CardContent className="pt-4 space-y-1 text-xs">
            <div className="flex flex-col gap-1 py-2.5 border-b border-slate-800/80 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
              <span className="text-slate-400 shrink-0">PDB Upload Limit:</span>
              <span className="font-mono text-slate-100 sm:text-right">
                10 MB (Streaming Chunk: 1 MB)
              </span>
            </div>
            <div className="flex flex-col gap-1 py-2.5 border-b border-slate-800/80 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
              <span className="text-slate-400 shrink-0">Colab / Results ZIP Limit:</span>
              <span className="font-mono text-slate-100 sm:text-right">
                50 MB (Zip-Slip Traversal Protected)
              </span>
            </div>
            <div className="flex flex-col gap-1 py-2.5 border-b border-slate-800/80 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
              <span className="text-slate-400 shrink-0">Scientific Mock Quarantine:</span>
              <span className="font-mono text-emerald-300 sm:text-right">
                Enforced (allow_mock=False)
              </span>
            </div>
            <div className="flex flex-col gap-1 pt-2.5 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
              <span className="text-slate-400 shrink-0">Candidate Keying:</span>
              <span className="font-mono text-cyan-200 break-all sm:text-right">
                SHA-256 (Canonical cand_&lt;hash&gt;)
              </span>
            </div>
          </CardContent>
        </Card>
      </div>
    </PageContainer>
  );
};

export default SettingsPage;
