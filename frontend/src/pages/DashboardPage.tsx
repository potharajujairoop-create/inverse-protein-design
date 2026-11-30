import React from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Server,
  Activity,
  FileCode2,
  Cpu,
  ListFilter,
  Flame,
  Boxes,
  ArrowRight,
  CheckCircle2,
  AlertTriangle,
  RefreshCw,
  Sparkles,
} from 'lucide-react';
import { useHealth } from '@/hooks/useHealth';
import PageContainer from '@/components/layout/PageContainer';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';

export const DashboardPage: React.FC = () => {
  const navigate = useNavigate();
  const { data: health, isLoading, isError, error, refetch } = useHealth();

  return (
    <PageContainer
      title="Platform Dashboard"
      description="Computational overview, multi-model inverse protein design pipeline telemetry, and system connectivity."
      badge={<Badge variant="info">Stage 3 Architecture</Badge>}
      actions={
        <Button variant="outline" size="sm" onClick={() => refetch()} className="gap-2">
          <RefreshCw className={`h-3.5 w-3.5 ${isLoading ? 'animate-spin' : ''}`} />
          Refresh Status
        </Button>
      }
    >
      {/* Backend Disconnection Banner */}
      {isError && (
        <Alert variant="destructive">
          <AlertTriangle className="h-4 w-4" />
          <AlertTitle>Backend Service Unreachable</AlertTitle>
          <AlertDescription className="mt-1">
            {error?.message || 'Could not establish connection with FastAPI backend at http://127.0.0.1:8000.'}
            <div className="mt-2 text-[11px] font-mono text-red-800">
              Check that the backend is running via: <code>.venv\Scripts\uvicorn backend.main:app --port 8000</code>
            </div>
          </AlertDescription>
        </Alert>
      )}

      {/* Primary Status & Service Overview Cards */}
      <div className="grid gap-5 md:grid-cols-3">
        {/* API Connectivity */}
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider">FastAPI Service</span>
              <Server className="h-4 w-4 text-slate-400" />
            </div>
            <CardTitle className="text-xl">
              {isLoading ? (
                'Connecting...'
              ) : health && !isError ? (
                <span className="text-emerald-600 flex items-center gap-2">
                  <CheckCircle2 className="h-5 w-5" /> Online
                </span>
              ) : (
                <span className="text-red-600 flex items-center gap-2">
                  <AlertTriangle className="h-5 w-5" /> Offline
                </span>
              )}
            </CardTitle>
            <CardDescription>
              {health ? `${health.service} v${health.version}` : 'Local REST API endpoint'}
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="text-xs text-slate-500 space-y-1 pt-2 border-t border-slate-100">
              <div className="flex justify-between">
                <span>Base URL:</span>
                <code className="text-slate-700 font-mono text-[11px]">
                  {import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'}
                </code>
              </div>
              <div className="flex justify-between">
                <span>Health Endpoint:</span>
                <code className="text-slate-700 font-mono text-[11px]">GET /health</code>
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Model Execution Baseline */}
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider">Baseline Models</span>
              <Cpu className="h-4 w-4 text-blue-600" />
            </div>
            <CardTitle className="text-xl font-bold text-slate-900">3 Verified Generators</CardTitle>
            <CardDescription>Sequential multi-model inverse-folding</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="flex flex-wrap gap-1.5 pt-2 border-t border-slate-100">
              <Badge variant="secondary" className="font-mono text-[11px]">ProteinSolver</Badge>
              <Badge variant="secondary" className="font-mono text-[11px]">ProteinMPNN</Badge>
              <Badge variant="secondary" className="font-mono text-[11px]">ESM-IF1</Badge>
            </div>
          </CardContent>
        </Card>

        {/* Property Predictors */}
        <Card>
          <CardHeader>
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider">Biophysical Profiling</span>
              <Activity className="h-4 w-4 text-cyan-600" />
            </div>
            <CardTitle className="text-xl font-bold text-slate-900">Orthogonal Validation</CardTitle>
            <CardDescription>Solubility, Tm & secondary structure</CardDescription>
          </CardHeader>
          <CardContent>
            <div className="flex flex-wrap gap-1.5 pt-2 border-t border-slate-100">
              <Badge variant="secondary" className="font-mono text-[11px]">NetSolP-Distilled</Badge>
              <Badge variant="secondary" className="font-mono text-[11px]">TmProt (Colab)</Badge>
              <Badge variant="secondary" className="font-mono text-[11px]">S4PRED Ensemble</Badge>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Inverse Protein Design Pipeline Workflow Stages */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base font-semibold">End-to-End Scientific Design Workflow</CardTitle>
          <CardDescription>
            The 5 core computational phases connecting target PDB input to validated, property-ranked candidates.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="grid gap-4 md:grid-cols-5">
            {/* Step 1 */}
            <div className="flex flex-col p-4 rounded-lg bg-slate-50 border border-slate-200">
              <div className="flex items-center justify-between mb-2">
                <span className="text-[11px] font-bold text-slate-400">STAGE 01</span>
                <FileCode2 className="h-4 w-4 text-blue-600" />
              </div>
              <h4 className="text-sm font-semibold text-slate-900">Target Intake</h4>
              <p className="text-xs text-slate-500 mt-1 leading-relaxed">
                PDB upload, chain discovery, backbone continuity check & model compatibility.
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => navigate('/structure')}
                className="mt-4 text-xs justify-between"
              >
                Intake <ArrowRight className="h-3 w-3" />
              </Button>
            </div>

            {/* Step 2 */}
            <div className="flex flex-col p-4 rounded-lg bg-slate-50 border border-slate-200">
              <div className="flex items-center justify-between mb-2">
                <span className="text-[11px] font-bold text-slate-400">STAGE 02</span>
                <Cpu className="h-4 w-4 text-blue-600" />
              </div>
              <h4 className="text-sm font-semibold text-slate-900">Sequence Generation</h4>
              <p className="text-xs text-slate-500 mt-1 leading-relaxed">
                ProteinSolver, ProteinMPNN & ESM-IF1 baseline sequence sampling.
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => navigate('/generation')}
                className="mt-4 text-xs justify-between"
              >
                Generate <ArrowRight className="h-3 w-3" />
              </Button>
            </div>

            {/* Step 3 */}
            <div className="flex flex-col p-4 rounded-lg bg-slate-50 border border-slate-200">
              <div className="flex items-center justify-between mb-2">
                <span className="text-[11px] font-bold text-slate-400">STAGE 03</span>
                <ListFilter className="h-4 w-4 text-cyan-600" />
              </div>
              <h4 className="text-sm font-semibold text-slate-900">Candidate Explorer</h4>
              <p className="text-xs text-slate-500 mt-1 leading-relaxed">
                Deduplication, sequence alignment, Shannon entropy & ProtParam descriptors.
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => navigate('/candidates')}
                className="mt-4 text-xs justify-between"
              >
                Explore <ArrowRight className="h-3 w-3" />
              </Button>
            </div>

            {/* Step 4 */}
            <div className="flex flex-col p-4 rounded-lg bg-slate-50 border border-slate-200">
              <div className="flex items-center justify-between mb-2">
                <span className="text-[11px] font-bold text-slate-400">STAGE 04</span>
                <Flame className="h-4 w-4 text-amber-600" />
              </div>
              <h4 className="text-sm font-semibold text-slate-900">Property Analysis</h4>
              <p className="text-xs text-slate-500 mt-1 leading-relaxed">
                NetSolP aqueous solubility and remote Colab GPU TmProt thermostability.
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => navigate('/properties')}
                className="mt-4 text-xs justify-between"
              >
                Analyze <ArrowRight className="h-3 w-3" />
              </Button>
            </div>

            {/* Step 5 */}
            <div className="flex flex-col p-4 rounded-lg bg-slate-50 border border-slate-200">
              <div className="flex items-center justify-between mb-2">
                <span className="text-[11px] font-bold text-slate-400">STAGE 05</span>
                <Boxes className="h-4 w-4 text-emerald-600" />
              </div>
              <h4 className="text-sm font-semibold text-slate-900">Structural Evaluation</h4>
              <p className="text-xs text-slate-500 mt-1 leading-relaxed">
                ESMFold Colab ingestion, Kabsch superposition, C-alpha RMSD & TM-score.
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => navigate('/structural')}
                className="mt-4 text-xs justify-between"
              >
                Evaluate <ArrowRight className="h-3 w-3" />
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>

      {/* Platform Scientific Architecture Summary */}
      <div className="grid gap-5 md:grid-cols-2">
        <Card>
          <CardHeader>
            <CardTitle className="text-sm font-semibold flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-blue-600" /> Deterministic Data Contracts
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-slate-600 space-y-2">
            <p>
              Candidates are deduplicated by sequence SHA-256 with canonical identifiers (<code>cand_&lt;hash&gt;</code>).
              Model provenance retains sampling temperatures, random seeds, and native model scoring unaltered.
            </p>
            <p>
              Exact evaluated 3D structure coordinates are stored in SQLite database BLOB storage, ensuring reproducible
              Kabsch superposition and TM-score calculations across sessions.
            </p>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-sm font-semibold flex items-center gap-2">
              <Server className="h-4 w-4 text-emerald-600" /> Verified REST Endpoints
            </CardTitle>
          </CardHeader>
          <CardContent className="text-xs text-slate-600 space-y-2">
            <p>
              The application connects directly to 26 verified backend API endpoints across structure parsing,
              multi-model inverse-folding, sequence validation, S4PRED secondary structure, Colab export/import,
              NetSolP solubility, and structural evaluation.
            </p>
            <p>
              No mock predictions or fabricated candidate sequences are generated on the frontend.
            </p>
          </CardContent>
        </Card>
      </div>
    </PageContainer>
  );
};

export default DashboardPage;
