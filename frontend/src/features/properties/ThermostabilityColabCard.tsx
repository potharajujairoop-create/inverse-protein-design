import React, { useState, useRef } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';
import {
  Thermometer,
  Download,
  Upload,
  Loader2,
  AlertTriangle,
  AlertCircle,
  FileArchive,
  Clock,
  PackageCheck,
  FileCode,
} from 'lucide-react';
import {
  BatchPropertyPredictionResponse,
  TmProtExportResponse,
} from '@/types/api';
import {
  exportThermostabilityForColab,
  downloadThermostabilityBundle,
  importThermostabilityResults,
} from '@/services/apiServices';

interface ThermostabilityColabCardProps {
  generationId: string;
  candidatesCount: number;
  latestBatch: BatchPropertyPredictionResponse | null;
  onSuccess: (data: BatchPropertyPredictionResponse) => void;
}

export const ThermostabilityColabCard: React.FC<ThermostabilityColabCardProps> = ({
  generationId,
  candidatesCount,
  latestBatch,
  onSuccess,
}) => {
  const [exportData, setExportData] = useState<TmProtExportResponse | null>(null);
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [isDownloading, setIsDownloading] = useState<boolean>(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // 1. Export Mutation
  const exportMutation = useMutation({
    mutationFn: (genId: string) => exportThermostabilityForColab(genId),
    onSuccess: (data) => {
      setExportData(data);
      setDownloadError(null);
    },
  });

  // 2. Import Mutation
  const importMutation = useMutation({
    mutationFn: async ({ genId, file }: { genId: string; file: File }) => {
      const formData = new FormData();
      formData.append('file', file);
      return importThermostabilityResults(genId, formData);
    },
    onSuccess: (data) => {
      onSuccess(data);
      setSelectedFile(null);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
    },
  });

  // Trigger Export
  const handleExport = () => {
    exportMutation.mutate(generationId);
  };

  // Trigger Download
  const handleDownload = async () => {
    if (!generationId) return;
    setIsDownloading(true);
    setDownloadError(null);

    let objectUrl: string | null = null;
    let link: HTMLAnchorElement | null = null;

    try {
      const blob = await downloadThermostabilityBundle(generationId);
      objectUrl = window.URL.createObjectURL(blob);
      link = document.createElement('a');
      link.href = objectUrl;
      link.download = exportData?.export_zip_filename || `${generationId}_tmprot_export.zip`;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      link = null;

      // Defer URL revocation to allow browser time to initiate download stream
      const urlToRevoke = objectUrl;
      objectUrl = null; // Transferred to cleanup timer
      window.setTimeout(() => {
        window.URL.revokeObjectURL(urlToRevoke);
      }, 1000);
    } catch (err) {
      // Clean up anchor element if still attached to DOM
      if (link && link.parentNode) {
        link.parentNode.removeChild(link);
      }
      // Ensure immediate object URL cleanup if an exception occurs
      if (objectUrl) {
        window.URL.revokeObjectURL(objectUrl);
      }
      setDownloadError(
        err instanceof Error ? err.message : 'Failed to download the TmProt export ZIP archive.'
      );
    } finally {
      setIsDownloading(false);
    }
  };

  // File selection
  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      const file = e.target.files[0];
      setSelectedFile(file);
    }
  };

  // Trigger Import
  const handleImport = () => {
    if (!selectedFile || !generationId) return;
    importMutation.mutate({ genId: generationId, file: selectedFile });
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

  const activeBatch = importMutation.data || latestBatch;
  const tmprotItems = activeBatch?.items.filter((item) => item.thermostability !== null) || [];

  return (
    <Card className="border border-slate-200 shadow-sm bg-white">
      <CardHeader className="pb-3 border-b border-slate-100">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="h-9 w-9 rounded-lg bg-orange-100 flex items-center justify-center text-orange-700">
              <Thermometer className="h-5 w-5" />
            </div>
            <div>
              <CardTitle className="text-base font-semibold text-slate-900 flex items-center gap-2">
                Thermostability Prediction (TmProt Colab)
                <Badge variant="outline" className="text-[10px] font-mono text-orange-700 border-orange-200 bg-orange-50">
                  loschmidt/TmProt
                </Badge>
              </CardTitle>
              <CardDescription className="text-xs text-slate-500">
                In silico melting temperature ($T_m$ in &deg;C) via remote GPU batch workflow
              </CardDescription>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Button
              onClick={handleExport}
              disabled={exportMutation.isPending || !generationId || candidatesCount === 0}
              className="gap-2 bg-orange-600 hover:bg-orange-700 text-white text-xs h-9 px-4 font-medium"
            >
              {exportMutation.isPending ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Preparing Bundle...
                </>
              ) : (
                <>
                  <FileArchive className="h-3.5 w-3.5" />
                  Prepare TmProt Colab Bundle
                </>
              )}
            </Button>
          </div>
        </div>
      </CardHeader>

      <CardContent className="pt-4 space-y-4">
        {/* Error Alerts */}
        {exportMutation.isError && (
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertTitle className="text-xs font-semibold">TmProt Export Failed</AlertTitle>
            <AlertDescription className="text-xs mt-1">
              {exportMutation.error instanceof Error
                ? exportMutation.error.message
                : 'Failed to prepare TmProt export package.'}
            </AlertDescription>
          </Alert>
        )}

        {downloadError && (
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertTitle className="text-xs font-semibold">Download Failed</AlertTitle>
            <AlertDescription className="text-xs mt-1">{downloadError}</AlertDescription>
          </Alert>
        )}

        {importMutation.isError && (
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertTitle className="text-xs font-semibold">TmProt Import Failed</AlertTitle>
            <AlertDescription className="text-xs mt-1">
              {importMutation.error instanceof Error
                ? importMutation.error.message
                : 'Failed to import and reconcile TmProt results.'}
            </AlertDescription>
          </Alert>
        )}

        {/* Workflow Steps Card */}
        <div className="p-3.5 rounded-lg border border-slate-200 bg-slate-50/70 space-y-3">
          <span className="text-xs font-semibold text-slate-800 block">
            Google Colab GPU Execution Lifecycle
          </span>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3 text-xs">
            {/* Step 1: Export & Download */}
            <div className="p-3 rounded-md bg-white border border-slate-200 space-y-2">
              <div className="flex items-center gap-1.5 font-semibold text-slate-800">
                <span className="h-5 w-5 rounded-full bg-orange-100 text-orange-800 flex items-center justify-center text-[11px] font-bold">
                  1
                </span>
                Prepare & Download
              </div>
              <p className="text-[11px] text-slate-500">
                Generate deterministic ZIP bundle containing candidate sequences and manifest.
              </p>
              {exportData ? (
                <div className="space-y-2 pt-1 border-t border-slate-100">
                  <div className="text-[11px] text-slate-600">
                    <span className="block font-medium text-slate-700">Package Ready:</span>
                    <span className="font-mono text-[10px] text-slate-500 block truncate">
                      {exportData.export_zip_filename}
                    </span>
                    <span className="text-[10px] text-slate-500">
                      Candidates: <strong>{exportData.candidate_count}</strong>
                    </span>
                  </div>
                  <Button
                    onClick={handleDownload}
                    disabled={isDownloading}
                    size="sm"
                    variant="outline"
                    className="w-full gap-1.5 text-xs h-8 border-orange-300 text-orange-700 hover:bg-orange-50"
                  >
                    {isDownloading ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : (
                      <Download className="h-3 w-3" />
                    )}
                    Download Colab Bundle
                  </Button>
                </div>
              ) : (
                <p className="text-[11px] text-slate-400 italic pt-1">
                  Click "Prepare TmProt Colab Bundle" above to initiate.
                </p>
              )}
            </div>

            {/* Step 2: Colab Execution Instructions */}
            <div className="p-3 rounded-md bg-white border border-slate-200 space-y-2">
              <div className="flex items-center gap-1.5 font-semibold text-slate-800">
                <span className="h-5 w-5 rounded-full bg-blue-100 text-blue-800 flex items-center justify-center text-[11px] font-bold">
                  2
                </span>
                Run in Google Colab
              </div>
              <p className="text-[11px] text-slate-500 leading-relaxed">
                Open the project notebook in Google Colab (GPU runtime):
              </p>
              <div className="p-2 rounded bg-slate-50 border border-slate-100 font-mono text-[10px] text-slate-700 flex items-center gap-1.5">
                <FileCode className="h-3.5 w-3.5 text-slate-500 shrink-0" />
                <span className="truncate">notebooks/tmprot_batch_inference.ipynb</span>
              </div>
              <ol className="list-decimal list-inside text-[10px] text-slate-600 space-y-0.5 pt-1">
                <li>Upload the downloaded ZIP bundle.</li>
                <li>Execute GPU inference with ESM2-650M.</li>
                <li>Download the return results archive (.zip or .json).</li>
              </ol>
            </div>

            {/* Step 3: Ingest Predictions */}
            <div className="p-3 rounded-md bg-white border border-slate-200 space-y-2">
              <div className="flex items-center gap-1.5 font-semibold text-slate-800">
                <span className="h-5 w-5 rounded-full bg-emerald-100 text-emerald-800 flex items-center justify-center text-[11px] font-bold">
                  3
                </span>
                Import Predictions
              </div>
              <p className="text-[11px] text-slate-500">
                Upload the return archive (.zip or .json) from Colab to reconcile and persist $T_m$ scores:
              </p>
              <input
                type="file"
                ref={fileInputRef}
                accept=".zip,.json"
                onChange={handleFileChange}
                className="hidden"
                id="tmprot-file-upload"
              />
              <label
                htmlFor="tmprot-file-upload"
                className="flex items-center justify-center gap-1.5 px-3 py-2 border border-dashed border-slate-300 rounded cursor-pointer hover:bg-slate-50 text-[11px] text-slate-600"
              >
                <Upload className="h-3 w-3 text-slate-400" />
                {selectedFile ? (
                  <span className="truncate max-w-[150px] font-medium text-slate-800">
                    {selectedFile.name}
                  </span>
                ) : (
                  'Select Results (.zip, .json)'
                )}
              </label>
              <Button
                onClick={handleImport}
                disabled={!selectedFile || importMutation.isPending}
                size="sm"
                className="w-full gap-1.5 text-xs h-8 bg-emerald-600 hover:bg-emerald-700 text-white font-medium"
              >
                {importMutation.isPending ? (
                  <>
                    <Loader2 className="h-3 w-3 animate-spin" />
                    Validating & Ingesting...
                  </>
                ) : (
                  <>
                    <PackageCheck className="h-3 w-3" />
                    Import Colab Results
                  </>
                )}
              </Button>
            </div>
          </div>
        </div>

        {/* Latest Batch Execution Status Banner */}
        {activeBatch && tmprotItems.length > 0 && (
          <div className="p-3.5 rounded-lg border border-slate-200 bg-white shadow-xs space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="text-xs font-semibold text-slate-800">Thermostability Import Status:</span>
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

        {/* Individual TmProt Predictions Summary List */}
        {tmprotItems.length > 0 && (
          <div className="space-y-1.5">
            <span className="text-xs font-semibold text-slate-700 block">
              Recent Thermostability Predictions ({tmprotItems.length})
            </span>
            <div className="max-h-48 overflow-y-auto space-y-1.5 pr-1 divide-y divide-slate-100">
              {tmprotItems.map((item) => {
                const tm = item.thermostability;
                if (!tm) return null;

                return (
                  <div key={item.candidate_id} className="pt-1.5 flex items-center justify-between text-xs">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[11px] text-slate-700 font-medium">
                        {item.candidate_id.length > 18 ? `${item.candidate_id.slice(0, 18)}...` : item.candidate_id}
                      </span>
                      {tm.status === 'predicted' ? (
                        <Badge variant="outline" className="text-[10px] border-emerald-300 text-emerald-700 bg-emerald-50/50">
                          predicted
                        </Badge>
                      ) : tm.status === 'skipped' ? (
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
                      <span className="font-mono font-semibold text-orange-800">
                        {tm.raw_score !== null && Number.isFinite(tm.raw_score)
                          ? `${tm.raw_score.toFixed(1)} °C`
                          : '—'}
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* Mandatory Scientific Warning Banner */}
        <div className="p-3 rounded-md bg-amber-50/70 border border-amber-200 text-[11px] text-amber-900 flex items-start gap-2.5">
          <AlertTriangle className="h-4 w-4 text-amber-600 shrink-0 mt-0.5" />
          <div className="space-y-1">
            <strong className="block text-amber-950 font-semibold">Scientific Disclaimer & Generalization Warning:</strong>
            <p className="leading-relaxed">
              TmProt provides a computational estimate of protein melting temperature, not an experimental measurement. Independent benchmark evaluations show substantial generalization error (approximately 14–15 &deg;C RMSE on the documented external datasets). Environmental conditions such as pH, salt concentration, and ligands are not modeled. Experimental validation is required.
            </p>
          </div>
        </div>
      </CardContent>
    </Card>
  );
};
