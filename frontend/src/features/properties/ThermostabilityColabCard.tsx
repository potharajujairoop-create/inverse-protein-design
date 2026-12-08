import React, { useEffect, useRef, useState } from 'react';
import { useMutation } from '@tanstack/react-query';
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
  Info,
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
import {
  PropertyStatusBadge,
  MockStatusBadge,
  formatIsoTimestamp,
} from './PropertyBadgeHelpers';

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
  const [downloadSuccessMsg, setDownloadSuccessMsg] = useState<string | null>(null);

  const fileInputRef = useRef<HTMLInputElement>(null);
  const revokeTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (revokeTimerRef.current !== null) {
        window.clearTimeout(revokeTimerRef.current);
      }
    };
  }, []);

  const exportMutation = useMutation({
    mutationFn: (genId: string) => exportThermostabilityForColab(genId),
    onSuccess: (data) => {
      setExportData(data);
      setDownloadError(null);
      setDownloadSuccessMsg(null);
    },
  });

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

  const handleExport = () => {
    exportMutation.mutate(generationId);
  };

  const handleDownload = async () => {
    if (!generationId) return;
    setIsDownloading(true);
    setDownloadError(null);
    setDownloadSuccessMsg(null);

    let objectUrl: string | null = null;
    let link: HTMLAnchorElement | null = null;

    try {
      const blob = await downloadThermostabilityBundle(generationId);
      const filename = exportData?.export_zip_filename || `${generationId}_tmprot_export.zip`;
      objectUrl = window.URL.createObjectURL(blob);
      link = document.createElement('a');
      link.href = objectUrl;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      link = null;

      const urlToRevoke = objectUrl;
      objectUrl = null;
      revokeTimerRef.current = window.setTimeout(() => {
        window.URL.revokeObjectURL(urlToRevoke);
        revokeTimerRef.current = null;
      }, 1000);
      setDownloadSuccessMsg(`Downloaded ${filename}`);
    } catch (err) {
      if (link && link.parentNode) {
        link.parentNode.removeChild(link);
      }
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

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      setSelectedFile(e.target.files[0]);
    }
  };

  const handleImport = () => {
    if (!selectedFile || !generationId) return;
    importMutation.mutate({ genId: generationId, file: selectedFile });
  };

  const activeBatch = importMutation.data || latestBatch;
  const tmprotItems = activeBatch?.items.filter((item) => item.thermostability !== null) || [];

  return (
    <section
      aria-labelledby="tmprot-card-title"
      className="flex flex-col overflow-hidden rounded-xl border border-slate-800/90 bg-[#0b1426]/95 shadow-lg shadow-slate-950/35"
    >
      {/* Header */}
      <div className="border-b border-slate-800/80 bg-[#070e1d]/90 p-5 space-y-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-2.5">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-amber-500/35 bg-amber-500/15 text-amber-300">
              <Thermometer className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h3 id="tmprot-card-title" className="text-base font-semibold text-white">
                  Thermostability Prediction
                </h3>
                <span className="rounded-full border border-amber-500/35 bg-amber-500/10 px-2.5 py-0.5 font-mono text-[10px] font-semibold text-amber-200">
                  loschmidt/TmProt
                </span>
              </div>
              <p className="mt-0.5 text-xs text-slate-400">
                Computational melting temperature Tm (°C; higher is better) via external Google Colab GPU batch workflow. Not experimental.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={handleExport}
            disabled={exportMutation.isPending || !generationId || candidatesCount === 0}
            className="inline-flex min-h-[38px] shrink-0 items-center justify-center gap-2 rounded-lg border border-amber-500/45 bg-amber-500/15 px-4 py-2 text-xs font-semibold text-amber-200 transition-colors hover:bg-amber-500/25 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
          >
            {exportMutation.isPending ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none" aria-hidden="true" />
                <span>Preparing Bundle...</span>
              </>
            ) : (
              <>
                <FileArchive className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Prepare TmProt Colab Bundle</span>
              </>
            )}
          </button>
        </div>
      </div>

      {/* Body */}
      <div className="flex-1 p-5 space-y-4">
        {/* Scientific Specs Strip */}
        <dl className="grid grid-cols-2 gap-3 rounded-lg border border-slate-800/80 bg-[#070e1d] p-3.5 text-xs sm:grid-cols-4">
          <div>
            <dt className="text-[11px] text-slate-400">Base Architecture</dt>
            <dd className="mt-0.5 font-medium text-white">TmProt + ESM2-650M</dd>
          </div>
          <div>
            <dt className="text-[11px] text-slate-400">Runtime</dt>
            <dd className="mt-0.5 font-mono text-amber-200">External Colab GPU</dd>
          </div>
          <div>
            <dt className="text-[11px] text-slate-400">Sequence Range</dt>
            <dd className="mt-0.5 font-mono text-slate-200">20–510 canonical AA</dd>
          </div>
          <div>
            <dt className="text-[11px] text-slate-400">Output &amp; Units</dt>
            <dd className="mt-0.5 font-medium text-emerald-300">Tm (°C), higher better</dd>
          </div>
        </dl>

        {/* Export / Download / Import Alerts */}
        {exportMutation.isError && (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-lg border border-red-500/40 bg-red-950/35 p-3.5 text-xs text-red-100"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" aria-hidden="true" />
            <div>
              <p className="font-semibold text-red-200">TmProt Export Failed</p>
              <p className="mt-0.5 text-red-100/90">
                {exportMutation.error instanceof Error
                  ? exportMutation.error.message
                  : 'Failed to prepare TmProt export package.'}
              </p>
            </div>
          </div>
        )}

        {downloadError && (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-lg border border-red-500/40 bg-red-950/35 p-3.5 text-xs text-red-100"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" aria-hidden="true" />
            <div>
              <p className="font-semibold text-red-200">Download Failed</p>
              <p className="mt-0.5 text-red-100/90">{downloadError}</p>
            </div>
          </div>
        )}

        {importMutation.isError && (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-lg border border-red-500/40 bg-red-950/35 p-3.5 text-xs text-red-100"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" aria-hidden="true" />
            <div>
              <p className="font-semibold text-red-200">TmProt Import Validation Failed</p>
              <p className="mt-0.5 text-red-100/90">
                {importMutation.error instanceof Error
                  ? importMutation.error.message
                  : 'Failed to import and reconcile TmProt results.'}
              </p>
            </div>
          </div>
        )}

        {/* 3-Step Google Colab GPU Execution Lifecycle */}
        <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-4 space-y-3">
          <span className="block text-xs font-semibold text-white">
            Google Colab GPU Execution Lifecycle
          </span>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-3 text-xs">
            {/* Step 1 */}
            <div className="rounded-lg border border-slate-800 bg-[#040914] p-3.5 space-y-2.5">
              <div className="flex items-center gap-2 font-semibold text-white">
                <span className="flex h-5 w-5 items-center justify-center rounded-full border border-amber-500/40 bg-amber-500/15 font-mono text-[11px] font-bold text-amber-200">
                  1
                </span>
                <span>Export &amp; Download</span>
              </div>
              <p className="text-[11px] leading-relaxed text-slate-400">
                Package candidate FASTA and SHA-256 manifest ZIP bundle.
              </p>
              {exportData ? (
                <div className="space-y-2 border-t border-slate-800 pt-2">
                  <span
                    className="block truncate font-mono text-[10px] text-cyan-200"
                    title={exportData.export_zip_filename}
                  >
                    {exportData.export_zip_filename}
                  </span>
                  <span className="block text-[10px] text-slate-400">
                    Exported: <strong className="text-white">{exportData.candidate_count}</strong> candidates
                  </span>
                  <button
                    type="button"
                    onClick={handleDownload}
                    disabled={isDownloading}
                    className="inline-flex min-h-[34px] w-full items-center justify-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 text-xs font-semibold text-amber-200 transition-colors hover:bg-amber-500/25 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    {isDownloading ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none" aria-hidden="true" />
                    ) : (
                      <Download className="h-3.5 w-3.5" aria-hidden="true" />
                    )}
                    <span>Download Colab Bundle</span>
                  </button>
                  {downloadSuccessMsg && (
                    <p role="status" className="text-[10px] text-emerald-300">
                      {downloadSuccessMsg}
                    </p>
                  )}
                </div>
              ) : (
                <p className="pt-1 text-[11px] italic text-slate-500">
                  Click &quot;Prepare TmProt Colab Bundle&quot; above to initiate.
                </p>
              )}
            </div>

            {/* Step 2 */}
            <div className="rounded-lg border border-slate-800 bg-[#040914] p-3.5 space-y-2">
              <div className="flex items-center gap-2 font-semibold text-white">
                <span className="flex h-5 w-5 items-center justify-center rounded-full border border-cyan-500/40 bg-cyan-500/15 font-mono text-[11px] font-bold text-cyan-200">
                  2
                </span>
                <span>Run in Google Colab</span>
              </div>
              <p className="text-[11px] leading-relaxed text-slate-400">
                Execute GPU inference using the repository notebook:
              </p>
              <div className="flex items-center gap-1.5 rounded border border-slate-800 bg-[#0b1426] p-2 font-mono text-[10px] text-cyan-200">
                <FileCode className="h-3.5 w-3.5 shrink-0 text-cyan-400" aria-hidden="true" />
                <span className="truncate" title="notebooks/tmprot_batch_inference.ipynb">
                  notebooks/tmprot_batch_inference.ipynb
                </span>
              </div>
              <ol className="list-decimal list-inside space-y-0.5 pt-1 text-[10px] text-slate-400">
                <li>Upload the exported ZIP bundle.</li>
                <li>Run ESM2-650M + TmProt on Colab GPU.</li>
                <li>Download the return archive (.zip or .json).</li>
              </ol>
            </div>

            {/* Step 3 */}
            <div className="rounded-lg border border-slate-800 bg-[#040914] p-3.5 space-y-2.5">
              <div className="flex items-center gap-2 font-semibold text-white">
                <span className="flex h-5 w-5 items-center justify-center rounded-full border border-emerald-500/40 bg-emerald-500/15 font-mono text-[11px] font-bold text-emerald-200">
                  3
                </span>
                <span>Import Predictions</span>
              </div>
              <p className="text-[11px] text-slate-400">
                Upload the returned archive (.zip or .json) to reconcile and persist Tm (°C) scores:
              </p>
              <label
                htmlFor="tmprot-file-upload"
                className="flex min-h-[38px] cursor-pointer items-center justify-center gap-1.5 rounded-lg border border-dashed border-slate-700 bg-[#0b1426] px-3 py-2 text-[11px] text-slate-300 transition-colors hover:border-cyan-500/50 hover:text-white focus-within:ring-2 focus-within:ring-cyan-400"
              >
                <input
                  id="tmprot-file-upload"
                  ref={fileInputRef}
                  type="file"
                  accept=".zip,.json"
                  onChange={handleFileChange}
                  className="sr-only"
                />
                <Upload className="h-3.5 w-3.5 shrink-0 text-cyan-400" aria-hidden="true" />
                {selectedFile ? (
                  <span className="max-w-[160px] truncate font-medium text-cyan-200" title={selectedFile.name}>
                    {selectedFile.name}
                  </span>
                ) : (
                  <span>Select Results (.zip, .json)</span>
                )}
              </label>
              <button
                type="button"
                onClick={handleImport}
                disabled={!selectedFile || importMutation.isPending}
                className="inline-flex min-h-[36px] w-full items-center justify-center gap-1.5 rounded-lg bg-gradient-to-r from-emerald-500 to-teal-500 px-3 py-1.5 text-xs font-semibold text-slate-950 transition-all hover:from-emerald-400 hover:to-teal-400 disabled:cursor-not-allowed disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                {importMutation.isPending ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none" aria-hidden="true" />
                    <span>Validating &amp; Ingesting...</span>
                  </>
                ) : (
                  <>
                    <PackageCheck className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Import Colab Results</span>
                  </>
                )}
              </button>
            </div>
          </div>
        </div>

        {/* Length Restriction Disclosure */}
        <div className="flex items-start gap-2 rounded-lg border border-slate-800 bg-[#070e1d] px-3.5 py-2.5 text-[11px] text-slate-300">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-cyan-400" aria-hidden="true" />
          <span>
            <strong className="text-white">Length Policy (20–510 AA):</strong> To prevent ESM2 max_length=512 truncation, the exporter rejects the entire batch if any candidate sequence is shorter than 20 or longer than 510 canonical residues.
          </span>
        </div>

        {/* Thermostability Import Summary & Item List */}
        {activeBatch && tmprotItems.length > 0 && (
          <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="text-xs font-semibold text-white">Thermostability Cohort Status:</span>
                <PropertyStatusBadge status={activeBatch.status} />
              </div>
              <span className="inline-flex items-center gap-1.5 text-[11px] text-slate-400">
                <Clock className="h-3 w-3 text-slate-500" aria-hidden="true" />
                <span>{formatIsoTimestamp(activeBatch.timestamp)}</span>
              </span>
            </div>

            <div className="max-h-56 divide-y divide-slate-800/80 overflow-y-auto rounded-lg border border-slate-800 bg-[#040914] px-3 py-1">
              {tmprotItems.map((item) => {
                const tm = item.thermostability;
                if (!tm) return null;

                return (
                  <div key={item.candidate_id} className="py-2.5 text-xs space-y-1">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-2 min-w-0">
                        <code className="truncate font-mono text-[11px] font-semibold text-cyan-200" title={item.candidate_id}>
                          {item.candidate_id}
                        </code>
                        <PropertyStatusBadge status={tm.status} />
                        <MockStatusBadge isMock={tm.is_mock} />
                      </div>

                      <span
                        className="font-mono text-xs font-bold text-amber-200 tabular-nums shrink-0"
                        title={
                          tm.status === 'predicted' && tm.raw_score !== null
                            ? `${tm.raw_score} °C`
                            : 'Unavailable'
                        }
                      >
                        {tm.status === 'predicted' && tm.raw_score !== null && Number.isFinite(tm.raw_score)
                          ? `${tm.raw_score.toFixed(1)} °C`
                          : 'N/A'}
                      </span>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-2 text-[10px] text-slate-400">
                      <span>
                        {tm.predictor_name} ({tm.predictor_version})
                      </span>
                      <span>{formatIsoTimestamp(tm.predicted_at)}</span>
                    </div>

                    {tm.error_message && (
                      <p className="rounded border border-red-500/35 bg-red-950/35 px-2 py-1 text-[11px] text-red-200">
                        {tm.error_message}
                      </p>
                    )}
                    {tm.skip_reason && (
                      <p className="rounded border border-amber-500/35 bg-amber-950/30 px-2 py-1 text-[11px] text-amber-200">
                        {tm.skip_reason}
                      </p>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* Benchmark Disclaimer */}
        <div className="flex items-start gap-2.5 rounded-lg border border-amber-500/35 bg-amber-950/25 p-3.5 text-[11px] text-amber-100">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" aria-hidden="true" />
          <div className="space-y-1">
            <strong className="block font-semibold text-amber-200">
              Scientific Disclaimer &amp; Generalization Warning
            </strong>
            <p className="leading-relaxed text-amber-100/90">
              TmProt provides a computational estimate of protein melting temperature Tm (°C), not an experimental measurement. Independent benchmark evaluations report substantial generalization error (approximately 14–15 °C RMSE on documented non-proteomics enzyme benchmarks). Environmental factors such as pH, salt concentration, and ligands are not modeled.
            </p>
          </div>
        </div>
      </div>
    </section>
  );
};
