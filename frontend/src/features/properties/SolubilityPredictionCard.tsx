import React from 'react';
import { useMutation } from '@tanstack/react-query';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';
import {
  Droplets,
  Loader2,
  AlertCircle,
  Cpu,
  Info,
  Clock,
  Sparkles,
} from 'lucide-react';
import { BatchPropertyPredictionResponse } from '@/types/api';
import { predictSolubility } from '@/services/apiServices';

interface SolubilityPredictionCardProps {
  generationId: string;
  candidatesCount: number;
  latestBatch: BatchPropertyPredictionResponse | null;
  onSuccess: (data: BatchPropertyPredictionResponse) => void;
}

export const SolubilityPredictionCard: React.FC<SolubilityPredictionCardProps> = ({
  generationId,
  candidatesCount,
  latestBatch,
  onSuccess,
}) => {
  const mutation = useMutation({
    mutationFn: (genId: string) => predictSolubility(genId),
    onSuccess: (data) => {
      onSuccess(data);
    },
  });

  const handleRunPrediction = () => {
    mutation.mutate(generationId);
  };

  const getStatusBadge = (status: string) => {
    switch (status) {
      case 'completed':
        return <Badge variant="success">Completed</Badge>;
      case 'partially_completed':
        return <Badge variant="warning">Partially Completed</Badge>;
      case 'failed':
        return <Badge variant="destructive">Failed</Badge>;
      case 'no_eligible_candidates':
        return <Badge variant="secondary">No Eligible Candidates</Badge>;
      default:
        return <Badge variant="outline">{status}</Badge>;
    }
  };

  // Derive active summary from latestBatch or mutation data
  const activeBatch = mutation.data || latestBatch;

  // Extract solubility items if present
  const solubilityItems = activeBatch?.items.filter((item) => item.solubility !== null) || [];

  return (
    <Card className="border border-slate-200 shadow-sm bg-white">
      <CardHeader className="pb-3 border-b border-slate-100">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-lg bg-cyan-100 flex items-center justify-center text-cyan-700">
              <Droplets className="h-5 w-5" />
            </div>
            <div>
              <CardTitle className="text-base font-semibold text-slate-900 flex items-center gap-2">
                Aqueous Solubility Prediction
                <Badge variant="outline" className="text-[10px] font-mono text-cyan-700 border-cyan-200 bg-cyan-50">
                  NetSolP 1.0.0
                </Badge>
              </CardTitle>
              <CardDescription className="text-xs text-slate-500">
                In silico continuous aqueous solubility propensity in <em>E. coli</em> [0.0, 1.0]
              </CardDescription>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Button
              onClick={handleRunPrediction}
              disabled={mutation.isPending || !generationId || candidatesCount === 0}
              className="gap-2 bg-cyan-600 hover:bg-cyan-700 text-white text-xs h-9 px-4 font-medium"
            >
              {mutation.isPending ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Running NetSolP...
                </>
              ) : (
                <>
                  <Sparkles className="h-3.5 w-3.5" />
                  Run NetSolP Prediction
                </>
              )}
            </Button>
          </div>
        </div>
      </CardHeader>

      <CardContent className="pt-4 space-y-4">
        {/* Execution Error Alert */}
        {mutation.isError && (
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertTitle className="text-xs font-semibold">NetSolP Execution Failed</AlertTitle>
            <AlertDescription className="text-xs mt-1">
              {mutation.error instanceof Error
                ? mutation.error.message
                : 'An unexpected error occurred during solubility prediction.'}
            </AlertDescription>
          </Alert>
        )}

        {/* Predictor Overview Metadata */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 p-3 rounded-lg bg-slate-50 border border-slate-200/80 text-xs">
          <div>
            <span className="text-slate-400 block text-[11px]">Execution Engine</span>
            <span className="font-medium text-slate-700 flex items-center gap-1 mt-0.5">
              <Cpu className="h-3 w-3 text-slate-500" />
              NetSolP Distilled (CPU)
            </span>
          </div>
          <div>
            <span className="text-slate-400 block text-[11px]">Method Category</span>
            <span className="font-mono text-slate-700 font-medium mt-0.5 block">computational_ml</span>
          </div>
          <div>
            <span className="text-slate-400 block text-[11px]">Score Scale</span>
            <span className="font-medium text-slate-700 mt-0.5 block">[0.0, 1.0] Continuous</span>
          </div>
          <div>
            <span className="text-slate-400 block text-[11px]">Residue Limit</span>
            <span className="font-medium text-slate-700 mt-0.5 block">&le; 1022 residues</span>
          </div>
        </div>

        {/* Latest Batch Execution Status Banner */}
        {activeBatch && (
          <div className="p-3.5 rounded-lg border border-slate-200 bg-white shadow-xs space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="text-xs font-semibold text-slate-800">Batch Result:</span>
                {getStatusBadge(activeBatch.status)}
              </div>
              <div className="flex items-center gap-1.5 text-[11px] text-slate-500">
                <Clock className="h-3 w-3" />
                {activeBatch.timestamp ? new Date(activeBatch.timestamp).toLocaleTimeString() : 'Recent'}
              </div>
            </div>

            <div className="grid grid-cols-4 gap-2 text-center pt-1 border-t border-slate-100">
              <div className="p-2 rounded bg-slate-50">
                <span className="text-[10px] text-slate-500 block uppercase tracking-wider">Total</span>
                <span className="text-sm font-semibold text-slate-800">{activeBatch.total_candidates}</span>
              </div>
              <div className="p-2 rounded bg-emerald-50">
                <span className="text-[10px] text-emerald-600 block uppercase tracking-wider">Completed</span>
                <span className="text-sm font-semibold text-emerald-700">{activeBatch.completed_candidates}</span>
              </div>
              <div className="p-2 rounded bg-amber-50">
                <span className="text-[10px] text-amber-600 block uppercase tracking-wider">Partial</span>
                <span className="text-sm font-semibold text-amber-700">{activeBatch.partially_completed_candidates}</span>
              </div>
              <div className="p-2 rounded bg-red-50">
                <span className="text-[10px] text-red-600 block uppercase tracking-wider">Failed</span>
                <span className="text-sm font-semibold text-red-700">{activeBatch.failed_candidates}</span>
              </div>
            </div>
          </div>
        )}

        {/* Individual Solubility Predictions Summary List */}
        {solubilityItems.length > 0 && (
          <div className="space-y-1.5">
            <span className="text-xs font-semibold text-slate-700 block">
              Recent Solubility Predictions ({solubilityItems.length})
            </span>
            <div className="max-h-48 overflow-y-auto space-y-1.5 pr-1 divide-y divide-slate-100">
              {solubilityItems.map((item) => {
                const sol = item.solubility;
                if (!sol) return null;
                const auxUsability =
                  sol.provenance && typeof sol.provenance === 'object' && 'metadata' in sol.provenance
                    ? (sol.provenance.metadata as Record<string, unknown>)?.auxiliary_usability
                    : null;

                return (
                  <div key={item.candidate_id} className="pt-1.5 flex items-center justify-between text-xs">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[11px] text-slate-700 font-medium">
                        {item.candidate_id.length > 18 ? `${item.candidate_id.slice(0, 18)}...` : item.candidate_id}
                      </span>
                      {sol.status === 'predicted' ? (
                        <Badge variant="outline" className="text-[10px] border-emerald-300 text-emerald-700 bg-emerald-50/50">
                          predicted
                        </Badge>
                      ) : sol.status === 'skipped' ? (
                        <Badge variant="outline" className="text-[10px] border-amber-300 text-amber-700 bg-amber-50/50">
                          skipped
                        </Badge>
                      ) : (
                        <Badge variant="outline" className="text-[10px] border-red-300 text-red-700 bg-red-50/50">
                          failed
                        </Badge>
                      )}
                    </div>

                    <div className="flex items-center gap-3">
                      {typeof auxUsability === 'number' && Number.isFinite(auxUsability) && (
                        <span className="text-[11px] text-slate-400" title="Auxiliary usability score">
                          Usability: {(auxUsability * 100).toFixed(1)}%
                        </span>
                      )}
                      <span className="font-mono font-semibold text-cyan-800">
                        {sol.raw_score !== null && Number.isFinite(sol.raw_score)
                          ? sol.raw_score.toFixed(4)
                          : '—'}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* Scientific Interpretation Safeguard Notice */}
        <div className="p-2.5 rounded-md bg-cyan-50/60 border border-cyan-100 text-[11px] text-cyan-900 flex items-start gap-2">
          <Info className="h-4 w-4 text-cyan-600 shrink-0 mt-0.5" />
          <p className="leading-relaxed">
            <strong>Scientific Note:</strong> NetSolP predicts relative aqueous solubility propensity in <em>E. coli</em> overexpression on a continuous [0.0, 1.0] scale. No universal biological cutoffs (such as 0.5 or 0.7) are hardcoded. Scores represent in silico computational estimates and do not guarantee wet-lab soluble expression or folded yield.
          </p>
        </div>
      </CardContent>
    </Card>
  );
};
