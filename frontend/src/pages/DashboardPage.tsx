import React from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  Server,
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
  Award,
  Database,
} from 'lucide-react';
import { useHealth } from '@/hooks/useHealth';
import { getTelemetrySummary, GenerationTelemetrySummary } from '@/services/apiServices';
import PageContainer from '@/components/layout/PageContainer';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';

export const DashboardPage: React.FC = () => {
  const navigate = useNavigate();
  const { data: health, isLoading: healthLoading, isError: healthError, error: healthErr, refetch: refetchHealth } = useHealth();

  const {
    data: telemetry,
    isLoading: telemetryLoading,
    isError: telemetryError,
    refetch: refetchTelemetry,
  } = useQuery<GenerationTelemetrySummary, Error>({
    queryKey: ['platform-telemetry'],
    queryFn: getTelemetrySummary,
    refetchInterval: 15000,
  });

  const handleRefresh = () => {
    refetchHealth();
    refetchTelemetry();
  };

  const isAnyLoading = healthLoading || telemetryLoading;
  const isDisconnected = healthError || telemetryError;

  return (
    <PageContainer
      title="Platform Dashboard"
      description="Computational overview, multi-model inverse protein design pipeline telemetry, and system connectivity."
      badge={<Badge variant="info">Stage 5 Architecture</Badge>}
      actions={
        <Button variant="outline" size="sm" onClick={handleRefresh} className="gap-2">
          <RefreshCw className={`h-3.5 w-3.5 ${isAnyLoading ? 'animate-spin' : ''}`} />
          Refresh Status
        </Button>
      }
    >
      {/* Backend Disconnection Banner */}
      {isDisconnected && (
        <Alert variant="destructive">
          <AlertTriangle className="h-4 w-4" />
          <AlertTitle>Backend Service Unreachable</AlertTitle>
          <AlertDescription className="mt-1">
            {healthErr?.message || 'Could not establish connection with FastAPI backend at http://127.0.0.1:8000.'}
            <div className="mt-2 text-[11px] font-mono text-red-800">
              Check that the backend is running via: <code>.venv\Scripts\uvicorn backend.main:app --host 127.0.0.1 --port 8000</code>
            </div>
          </AlertDescription>
        </Alert>
      )}

      {/* Primary Status & Real Telemetry Overview Cards */}
      <div className="grid gap-5 md:grid-cols-4">
        {/* Card 1: API Connectivity */}
        <Card>
          <CardHeader className="pb-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider">FastAPI Service</span>
              <Server className="h-4 w-4 text-slate-400" />
            </div>
            <CardTitle className="text-xl">
              {healthLoading ? (
                'Connecting...'
              ) : health && !healthError ? (
                <span className="text-emerald-600 flex items-center gap-1.5">
                  <CheckCircle2 className="h-5 w-5" /> Online
                </span>
              ) : (
                <span className="text-red-600 flex items-center gap-1.5">
                  <AlertTriangle className="h-5 w-5" /> Offline
                </span>
              )}
            </CardTitle>
            <CardDescription className="text-xs truncate">
              {health ? `${health.service} v${health.version}` : 'Local REST API endpoint'}
            </CardDescription>
          </CardHeader>
          <CardContent className="pt-0">
            <div className="text-[11px] text-slate-500 space-y-1 pt-2 border-t border-slate-100">
              <div className="flex justify-between">
                <span>Base URL:</span>
                <code className="text-slate-700 font-mono text-[10px]">
                  {import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'}
                </code>
              </div>
              <div className="flex justify-between">
                <span>Health:</span>
                <code className="text-slate-700 font-mono text-[10px]">GET /health</code>
              </div>
            </div>
          </CardContent>
        </Card>

        {/* Card 2: Generation Telemetry */}
        <Card>
          <CardHeader className="pb-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider">Generations & Candidates</span>
              <Cpu className="h-4 w-4 text-blue-600" />
            </div>
            <CardTitle className="text-xl font-bold text-slate-900">
              {telemetry ? `${telemetry.total_generations} Runs` : '...'}
            </CardTitle>
            <CardDescription className="text-xs">
              {telemetry ? `${telemetry.total_candidates} unique candidates generated` : 'Database-backed candidate store'}
            </CardDescription>
          </CardHeader>
          <CardContent className="pt-0">
            <div className="flex flex-wrap gap-1 pt-2 border-t border-slate-100">
              <Badge variant="secondary" className="font-mono text-[10px]">ProteinSolver</Badge>
              <Badge variant="secondary" className="font-mono text-[10px]">ProteinMPNN</Badge>
              <Badge variant="secondary" className="font-mono text-[10px]">ESM-IF1</Badge>
            </div>
          </CardContent>
        </Card>

        {/* Card 3: 3D Structures & Evaluation */}
        <Card>
          <CardHeader className="pb-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider">Structures & Evals</span>
              <Boxes className="h-4 w-4 text-emerald-600" />
            </div>
            <CardTitle className="text-xl font-bold text-slate-900">
              {telemetry ? `${telemetry.total_structure_predictions} PDBs` : '...'}
            </CardTitle>
            <CardDescription className="text-xs">
              {telemetry ? `${telemetry.total_structural_evaluations} structural evaluations completed` : 'Kabsch superposition & TM-score'}
            </CardDescription>
          </CardHeader>
          <CardContent className="pt-0">
            <div className="flex flex-wrap gap-1 pt-2 border-t border-slate-100">
              <Badge variant="secondary" className="font-mono text-[10px]">ESMFold Offline</Badge>
              <Badge variant="secondary" className="font-mono text-[10px]">TM-Score</Badge>
              <Badge variant="secondary" className="font-mono text-[10px]">CA-RMSD</Badge>
            </div>
          </CardContent>
        </Card>

        {/* Card 4: Multi-Objective Ranking */}
        <Card>
          <CardHeader className="pb-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-500 uppercase tracking-wider">Pareto Optimization</span>
              <Award className="h-4 w-4 text-amber-600" />
            </div>
            <CardTitle className="text-xl font-bold text-slate-900">
              {telemetry ? `${telemetry.total_ranking_runs} Runs` : '...'}
            </CardTitle>
            <CardDescription className="text-xs">
              Profiles A (Biophys), B (Struct), C (Combined)
            </CardDescription>
          </CardHeader>
          <CardContent className="pt-0">
            <div className="flex flex-wrap gap-1 pt-2 border-t border-slate-100">
              <Badge variant="secondary" className="font-mono text-[10px]">Non-Dominated Fronts</Badge>
              <Badge variant="secondary" className="font-mono text-[10px]">Full Provenance</Badge>
            </div>
          </CardContent>
        </Card>
      </div>

      {/* Active Generation Cohort Highlights */}
      {telemetry?.active_generation && (
        <Card className="border-blue-200 bg-gradient-to-r from-blue-50/40 to-slate-50">
          <CardHeader className="pb-3">
            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
              <div>
                <div className="flex items-center gap-2">
                  <span className="text-xs font-bold text-blue-600 uppercase tracking-wider">Active Generation Cohort</span>
                  <Badge variant="outline" className="font-mono text-xs">
                    {telemetry.active_generation.generation_id}
                  </Badge>
                  <Badge variant="secondary" className="text-xs capitalize">
                    {telemetry.active_generation.status}
                  </Badge>
                </div>
                <CardDescription className="text-xs mt-1">
                  Target Backbone: <span className="font-mono font-semibold text-slate-700">{telemetry.active_generation.target}</span>
                  {telemetry.active_generation.created_at && ` • Initiated: ${new Date(telemetry.active_generation.created_at).toLocaleString()}`}
                </CardDescription>
              </div>
              <div className="flex items-center gap-2">
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => navigate('/structural')}
                  className="text-xs gap-1.5"
                >
                  <Boxes className="h-3.5 w-3.5 text-emerald-600" />
                  Structural Eval
                </Button>
                <Button
                  size="sm"
                  variant="default"
                  onClick={() => navigate('/ranking')}
                  className="text-xs gap-1.5 bg-blue-600 hover:bg-blue-700 text-white"
                >
                  <Award className="h-3.5 w-3.5" />
                  Pareto Ranking
                </Button>
              </div>
            </div>
          </CardHeader>
          <CardContent>
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-4 pt-3 border-t border-blue-100 text-xs">
              <div className="bg-white p-2.5 rounded border border-slate-200">
                <div className="text-slate-500 text-[11px]">Total Candidates</div>
                <div className="text-lg font-bold text-slate-800">{telemetry.active_generation.total_candidates}</div>
              </div>
              <div className="bg-white p-2.5 rounded border border-slate-200">
                <div className="text-slate-500 text-[11px]">Predicted PDBs</div>
                <div className="text-lg font-bold text-slate-800">
                  {telemetry.active_generation.predicted_structures_count} / {telemetry.active_generation.total_candidates}
                </div>
              </div>
              <div className="bg-white p-2.5 rounded border border-slate-200">
                <div className="text-slate-500 text-[11px]">Evaluated Structures</div>
                <div className="text-lg font-bold text-slate-800">
                  {telemetry.active_generation.structural_evaluations_count} / {telemetry.active_generation.total_candidates}
                </div>
              </div>
              <div className="bg-white p-2.5 rounded border border-slate-200">
                <div className="text-slate-500 text-[11px]">Latest Pareto Ranking</div>
                <div className="text-sm font-semibold text-slate-800 truncate">
                  {telemetry.active_generation.latest_ranking_profile ? (
                    <span className="text-blue-600">{telemetry.active_generation.latest_ranking_profile}</span>
                  ) : (
                    <span className="text-slate-400">Not Ranked</span>
                  )}
                </div>
                <div className="text-[10px] text-slate-500">
                  {telemetry.active_generation.latest_ranking_status === 'completed'
                    ? `${telemetry.active_generation.eligible_candidates || 0} eligible (${telemetry.active_generation.total_fronts || 0} fronts)`
                    : telemetry.active_generation.latest_ranking_status || 'Awaiting evaluation'}
                </div>
              </div>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Recent Cohorts Telemetry Table */}
      {telemetry && telemetry.recent_generations.length > 0 && (
        <Card>
          <CardHeader className="pb-3">
            <CardTitle className="text-base font-semibold flex items-center gap-2">
              <Database className="h-4 w-4 text-slate-600" /> Persisted Generation Cohorts
            </CardTitle>
            <CardDescription className="text-xs">
              Live status across sequence generation, ESMFold 3D structure predictions, structural metrics, and Pareto optimization.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-200 bg-slate-50 text-slate-600">
                    <th className="py-2 px-3 font-semibold">Generation ID</th>
                    <th className="py-2 px-3 font-semibold">Target Structure</th>
                    <th className="py-2 px-3 font-semibold text-center">Candidates</th>
                    <th className="py-2 px-3 font-semibold text-center">Predicted PDBs</th>
                    <th className="py-2 px-3 font-semibold text-center">Evaluated</th>
                    <th className="py-2 px-3 font-semibold">Latest Ranking</th>
                    <th className="py-2 px-3 font-semibold text-right">Actions</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {telemetry.recent_generations.map((gen) => (
                    <tr key={gen.generation_id} className="hover:bg-slate-50/80 transition-colors">
                      <td className="py-2 px-3 font-mono font-medium text-slate-800">
                        {gen.generation_id}
                      </td>
                      <td className="py-2 px-3 font-mono text-slate-600">
                        {gen.target}
                      </td>
                      <td className="py-2 px-3 text-center font-semibold text-slate-700">
                        {gen.total_candidates}
                      </td>
                      <td className="py-2 px-3 text-center">
                        <Badge
                          variant={gen.predicted_structures_count > 0 ? 'success' : 'secondary'}
                          className="text-[10px]"
                        >
                          {gen.predicted_structures_count} / {gen.total_candidates}
                        </Badge>
                      </td>
                      <td className="py-2 px-3 text-center">
                        <Badge
                          variant={gen.structural_evaluations_count > 0 ? 'success' : 'secondary'}
                          className="text-[10px]"
                        >
                          {gen.structural_evaluations_count} / {gen.total_candidates}
                        </Badge>
                      </td>
                      <td className="py-2 px-3">
                        {gen.latest_ranking_profile ? (
                          <div className="flex items-center gap-1.5">
                            <Badge variant="info" className="text-[10px]">
                              {gen.latest_ranking_profile.replace('profile_', '')}
                            </Badge>
                            <span className="text-[10px] text-slate-500">
                              ({gen.total_fronts} fronts)
                            </span>
                          </div>
                        ) : (
                          <span className="text-slate-400 text-[11px]">—</span>
                        )}
                      </td>
                      <td className="py-2 px-3 text-right">
                        <div className="flex items-center justify-end gap-1.5">
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => navigate('/ranking')}
                            className="h-7 px-2 text-[11px]"
                          >
                            Rank
                          </Button>
                          <Button
                            variant="outline"
                            size="sm"
                            onClick={() => navigate('/structural')}
                            className="h-7 px-2 text-[11px]"
                          >
                            Eval
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </CardContent>
        </Card>
      )}

      {/* Inverse Protein Design Pipeline Workflow Stages */}
      <Card>
        <CardHeader>
          <CardTitle className="text-base font-semibold">End-to-End Scientific Design Workflow</CardTitle>
          <CardDescription>
            The 6 core computational phases connecting target PDB input to multi-objective Pareto-ranked candidate proteins.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <div className="grid gap-3 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-6">
            {/* Step 1 */}
            <div className="flex flex-col p-3 rounded-lg bg-slate-50 border border-slate-200">
              <div className="flex items-center justify-between mb-2">
                <span className="text-[10px] font-bold text-slate-400">STAGE 01</span>
                <FileCode2 className="h-4 w-4 text-blue-600" />
              </div>
              <h4 className="text-xs font-semibold text-slate-900">Target Intake</h4>
              <p className="text-[11px] text-slate-500 mt-1 leading-relaxed">
                PDB intake, chain discovery, backbone validation & model compatibility.
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => navigate('/structure')}
                className="mt-3 text-xs justify-between"
              >
                Intake <ArrowRight className="h-3 w-3" />
              </Button>
            </div>

            {/* Step 2 */}
            <div className="flex flex-col p-3 rounded-lg bg-slate-50 border border-slate-200">
              <div className="flex items-center justify-between mb-2">
                <span className="text-[10px] font-bold text-slate-400">STAGE 02</span>
                <Cpu className="h-4 w-4 text-blue-600" />
              </div>
              <h4 className="text-xs font-semibold text-slate-900">Generation</h4>
              <p className="text-[11px] text-slate-500 mt-1 leading-relaxed">
                ProteinSolver, ProteinMPNN & ESM-IF1 inverse sequence design.
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => navigate('/generation')}
                className="mt-3 text-xs justify-between"
              >
                Generate <ArrowRight className="h-3 w-3" />
              </Button>
            </div>

            {/* Step 3 */}
            <div className="flex flex-col p-3 rounded-lg bg-slate-50 border border-slate-200">
              <div className="flex items-center justify-between mb-2">
                <span className="text-[10px] font-bold text-slate-400">STAGE 03</span>
                <ListFilter className="h-4 w-4 text-cyan-600" />
              </div>
              <h4 className="text-xs font-semibold text-slate-900">Explorer</h4>
              <p className="text-[11px] text-slate-500 mt-1 leading-relaxed">
                Deduplication, sequence alignment, Shannon entropy & ProtParam descriptors.
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => navigate('/candidates')}
                className="mt-3 text-xs justify-between"
              >
                Explore <ArrowRight className="h-3 w-3" />
              </Button>
            </div>

            {/* Step 4 */}
            <div className="flex flex-col p-3 rounded-lg bg-slate-50 border border-slate-200">
              <div className="flex items-center justify-between mb-2">
                <span className="text-[10px] font-bold text-slate-400">STAGE 04</span>
                <Flame className="h-4 w-4 text-amber-600" />
              </div>
              <h4 className="text-xs font-semibold text-slate-900">Properties</h4>
              <p className="text-[11px] text-slate-500 mt-1 leading-relaxed">
                NetSolP aqueous solubility and remote Colab GPU TmProt thermostability.
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => navigate('/properties')}
                className="mt-3 text-xs justify-between"
              >
                Analyze <ArrowRight className="h-3 w-3" />
              </Button>
            </div>

            {/* Step 5 */}
            <div className="flex flex-col p-3 rounded-lg bg-slate-50 border border-slate-200">
              <div className="flex items-center justify-between mb-2">
                <span className="text-[10px] font-bold text-slate-400">STAGE 05</span>
                <Boxes className="h-4 w-4 text-emerald-600" />
              </div>
              <h4 className="text-xs font-semibold text-slate-900">3D Evaluation</h4>
              <p className="text-[11px] text-slate-500 mt-1 leading-relaxed">
                ESMFold Colab ingestion, Kabsch superposition, CA-RMSD & TM-score.
              </p>
              <Button
                variant="outline"
                size="sm"
                onClick={() => navigate('/structural')}
                className="mt-3 text-xs justify-between"
              >
                Evaluate <ArrowRight className="h-3 w-3" />
              </Button>
            </div>

            {/* Step 6: Pareto Optimization */}
            <div className="flex flex-col p-3 rounded-lg bg-blue-50/60 border border-blue-200">
              <div className="flex items-center justify-between mb-2">
                <span className="text-[10px] font-bold text-blue-600">STAGE 06</span>
                <Award className="h-4 w-4 text-blue-600" />
              </div>
              <h4 className="text-xs font-semibold text-slate-900">Pareto Ranking</h4>
              <p className="text-[11px] text-slate-500 mt-1 leading-relaxed">
                Multi-objective non-dominated sorting across Profiles A, B, and C.
              </p>
              <Button
                variant="default"
                size="sm"
                onClick={() => navigate('/ranking')}
                className="mt-3 text-xs justify-between bg-blue-600 hover:bg-blue-700 text-white"
              >
                Rank <ArrowRight className="h-3 w-3" />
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
              The application connects directly to 27 verified backend API endpoints across structure parsing,
              multi-model inverse-folding, sequence validation, S4PRED secondary structure, Colab export/import,
              NetSolP solubility, structural evaluation, and Pareto multi-objective ranking.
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
