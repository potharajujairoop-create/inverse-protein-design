import React from 'react';
import PageContainer from '@/components/layout/PageContainer';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Server, ShieldCheck } from 'lucide-react';
import { useHealth } from '@/hooks/useHealth';

export const SettingsPage: React.FC = () => {
  const { data: health } = useHealth();

  return (
    <PageContainer
      title="Platform Settings & Diagnostics"
      description="Inspect environment variables, API endpoints, timeout configurations, and compute device telemetry."
      badge={<Badge variant="outline">Configuration</Badge>}
    >
      <div className="grid gap-6 md:grid-cols-2">
        {/* Runtime Environment */}
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <Server className="h-4 w-4 text-blue-600" />
              <CardTitle className="text-sm font-semibold">Backend Runtime Environment</CardTitle>
            </div>
            <CardDescription>FastAPI application connection settings</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div className="flex justify-between py-1.5 border-b border-slate-100">
              <span className="text-slate-500">API Base URL:</span>
              <code className="font-mono text-slate-800">
                {import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'}
              </code>
            </div>
            <div className="flex justify-between py-1.5 border-b border-slate-100">
              <span className="text-slate-500">HTTP Client Timeout:</span>
              <span className="font-mono text-slate-800">120,000 ms (120s)</span>
            </div>
            <div className="flex justify-between py-1.5 border-b border-slate-100">
              <span className="text-slate-500">CORS Allowed Origins:</span>
              <span className="font-mono text-slate-800">http://localhost:5173, http://localhost:3000</span>
            </div>
            <div className="flex justify-between py-1.5">
              <span className="text-slate-500">Service Status:</span>
              <span className="font-semibold text-emerald-600">{health ? 'Active & Responsive' : 'Checking...'}</span>
            </div>
          </CardContent>
        </Card>

        {/* Security & Validation */}
        <Card>
          <CardHeader>
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 text-emerald-600" />
              <CardTitle className="text-sm font-semibold">Scientific Validation & Limits</CardTitle>
            </div>
            <CardDescription>Hard limits and fail-closed security guarantees</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3 text-xs">
            <div className="flex justify-between py-1.5 border-b border-slate-100">
              <span className="text-slate-500">PDB Upload Limit:</span>
              <span className="font-mono text-slate-800">10 MB (Streaming Chunk: 1 MB)</span>
            </div>
            <div className="flex justify-between py-1.5 border-b border-slate-100">
              <span className="text-slate-500">Colab / Results ZIP Limit:</span>
              <span className="font-mono text-slate-800">50 MB (Zip-Slip Traversal Protected)</span>
            </div>
            <div className="flex justify-between py-1.5 border-b border-slate-100">
              <span className="text-slate-500">Scientific Mock Quarantine:</span>
              <span className="font-mono text-emerald-700">Enforced (allow_mock=False)</span>
            </div>
            <div className="flex justify-between py-1.5">
              <span className="text-slate-500">Candidate Keying:</span>
              <span className="font-mono text-slate-800">SHA-256 (Canonical cand_&lt;hash&gt;)</span>
            </div>
          </CardContent>
        </Card>
      </div>
    </PageContainer>
  );
};

export default SettingsPage;
