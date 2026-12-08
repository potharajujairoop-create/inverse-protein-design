import React, { useEffect, useRef, useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import {
  AlertCircle,
  AlertTriangle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Copy,
  Cpu,
  Download,
  ExternalLink,
  Info,
  Loader2,
  PackageCheck,
  ShieldCheck,
} from 'lucide-react';
import { useCopyFeedback } from '@/features/candidates';
import { downloadGenerationColabBundle, exportGenerationForColab } from '@/services/apiServices';
import type { ColabExportResponse } from '@/types/api';

interface ColabExportCardProps {
  generationId: string;
  candidatesCount: number;
  structureId?: string;
  targetSequence?: string;
  onExportSuccess?: (data: ColabExportResponse) => void;
}

export const ColabExportCard: React.FC<ColabExportCardProps> = ({
  generationId,
  candidatesCount,
  structureId,
  targetSequence,
  onExportSuccess,
}) => {
  const { copyText, getStatus } = useCopyFeedback();
  const [exportData, setExportData] = useState<ColabExportResponse | null>(null);
  const [isDownloading, setIsDownloading] = useState<boolean>(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [downloadInitiated, setDownloadInitiated] = useState<boolean>(false);
  const [activeTab, setActiveTab] = useState<'exported' | 'excluded'>('exported');
  const [expandedCandidateId, setExpandedCandidateId] = useState<string | null>(null);

  const downloadRevokeTimerRef = useRef<number | null>(null);

  useEffect(() => {
    setExportData(null);
    setDownloadError(null);
    setDownloadInitiated(false);
    setExpandedCandidateId(null);
  }, [generationId]);

  useEffect(() => {
    return () => {
      if (downloadRevokeTimerRef.current !== null) {
        window.clearTimeout(downloadRevokeTimerRef.current);
      }
    };
  }, []);

  const exportMutation = useMutation({
    mutationFn: async (genId: string) => {
      const trimmed = genId.trim();
      if (!trimmed) {
        throw new Error('Generation ID must not be empty.');
      }
      return await exportGenerationForColab(trimmed);
    },
    onSuccess: (data) => {
      setExportData(data);
      setDownloadError(null);
      setDownloadInitiated(false);
      setActiveTab('exported');
      if (onExportSuccess) {
        onExportSuccess(data);
      }
    },
  });

  const handleExport = () => {
    if (!generationId || !generationId.trim() || exportMutation.isPending || isDownloading) {
      return;
    }
    exportMutation.mutate(generationId.trim());
  };

  const handleDownload = async () => {
    if (!generationId || !generationId.trim() || isDownloading) {
      return;
    }

    setIsDownloading(true);
    setDownloadError(null);
    setDownloadInitiated(false);

    let objectUrl: string | null = null;
    let link: HTMLAnchorElement | null = null;

    try {
      const blob = await downloadGenerationColabBundle(generationId.trim());
      objectUrl = window.URL.createObjectURL(blob);
      link = document.createElement('a');
      link.href = objectUrl;

      const filename =
        exportData?.export_zip_filename || `${generationId.trim()}_colab_export.zip`;
      link.download = filename;

      document.body.appendChild(link);
      link.click();
      document.body.removeChild(link);
      link = null;

      const urlToRevoke = objectUrl;
      objectUrl = null;
      if (downloadRevokeTimerRef.current !== null) {
        window.clearTimeout(downloadRevokeTimerRef.current);
      }
      downloadRevokeTimerRef.current = window.setTimeout(() => {
        window.URL.revokeObjectURL(urlToRevoke);
        downloadRevokeTimerRef.current = null;
      }, 1000);

      setDownloadInitiated(true);
    } catch (err) {
      if (link && link.parentNode) {
        link.parentNode.removeChild(link);
      }
      if (objectUrl) {
        window.URL.revokeObjectURL(objectUrl);
      }
      setDownloadError(
        err instanceof Error
          ? err.message
          : 'Failed to download the ESMFold Colab export ZIP package from the server.'
      );
    } finally {
      setIsDownloading(false);
    }
  };

  const toggleExpandCandidate = (id: string) => {
    setExpandedCandidateId((prev) => (prev === id ? null : id));
  };

  const hasExported = exportData !== null;
  const isExporting = exportMutation.isPending;
  const isActionDisabled =
    !generationId.trim() || candidatesCount === 0 || isExporting || isDownloading;

  return (
    <section
      aria-labelledby="colab-export-heading"
      className="rounded-xl border border-slate-800 bg-[#0b1426] shadow-lg overflow-hidden"
    >
      {/* Card Header */}
      <div className="border-b border-slate-800/90 bg-[#070e1d] px-5 py-4 sm:px-6">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <div className="flex items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-cyan-500/30 bg-cyan-950/50 text-cyan-300">
              <Cpu className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2 id="colab-export-heading" className="text-base font-semibold text-white">
                  1. Export Candidate Sequences for ESMFold (Colab Batch)
                </h2>
                <span className="rounded-full border border-cyan-500/30 bg-cyan-950/40 px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-cyan-300">
                  Step 1 · Sequence Bundle
                </span>
              </div>
              <p className="mt-1 text-xs leading-relaxed text-slate-300">
                Package validated candidate FASTA files and SHA-256 manifest into a ZIP archive for
                external Google Colab GPU folding with <span className="font-mono text-cyan-200">facebook/esmfold_v1</span>.
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 shrink-0">
            <button
              type="button"
              onClick={handleExport}
              disabled={isActionDisabled}
              className="inline-flex min-h-[38px] items-center justify-center gap-2 rounded-lg border border-cyan-500/40 bg-gradient-to-r from-cyan-600 to-teal-600 px-4 py-2 text-xs font-semibold text-white shadow-sm transition-all hover:from-cyan-500 hover:to-teal-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {isExporting ? (
                <>
                  <Loader2
                    className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none"
                    aria-hidden="true"
                  />
                  <span>Preparing Bundle...</span>
                </>
              ) : (
                <>
                  <PackageCheck className="h-4 w-4" aria-hidden="true" />
                  <span>
                    {hasExported ? 'Regenerate Export Bundle' : 'Prepare Colab Export Bundle'}
                  </span>
                </>
              )}
            </button>

            {hasExported && (
              <button
                type="button"
                onClick={handleDownload}
                disabled={isDownloading || !generationId.trim()}
                className="inline-flex min-h-[38px] items-center justify-center gap-2 rounded-lg border border-cyan-500/40 bg-cyan-950/45 px-4 py-2 text-xs font-semibold text-cyan-200 transition-colors hover:bg-cyan-950/75 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {isDownloading ? (
                  <>
                    <Loader2
                      className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none"
                      aria-hidden="true"
                    />
                    <span>Downloading ZIP...</span>
                  </>
                ) : (
                  <>
                    <Download className="h-4 w-4" aria-hidden="true" />
                    <span>Download Export ZIP</span>
                  </>
                )}
              </button>
            )}
          </div>
        </div>
      </div>

      <div className="p-5 sm:p-6 space-y-4">
        {/* Progress Live Region */}
        {isExporting && (
          <div
            role="status"
            aria-live="polite"
            className="flex items-center gap-2.5 rounded-lg border border-cyan-500/30 bg-cyan-950/25 px-4 py-3 text-xs text-cyan-200"
          >
            <Loader2
              className="h-4 w-4 shrink-0 animate-spin text-cyan-400 motion-reduce:animate-none"
              aria-hidden="true"
            />
            <span>
              Validating canonical candidate sequences and compiling Colab export archive for{' '}
              <code className="font-mono font-semibold text-white">{generationId}</code>...
            </span>
          </div>
        )}

        {/* Export Error */}
        {exportMutation.isError && (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-lg border border-rose-500/40 bg-rose-950/30 p-3.5 text-xs text-rose-100"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />
            <div>
              <p className="font-semibold text-rose-200">Export Bundle Generation Failed</p>
              <p className="mt-1 text-rose-200/90">
                {exportMutation.error instanceof Error
                  ? exportMutation.error.message
                  : 'An unexpected error occurred while preparing the Colab export bundle.'}
              </p>
            </div>
          </div>
        )}

        {/* Download Error */}
        {downloadError && (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-lg border border-rose-500/40 bg-rose-950/30 p-3.5 text-xs text-rose-100"
          >
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />
            <div>
              <p className="font-semibold text-rose-200">ZIP Download Failed</p>
              <p className="mt-1 text-rose-200/90">{downloadError}</p>
            </div>
          </div>
        )}

        {/* Download Success Status */}
        {downloadInitiated && (
          <div
            role="status"
            aria-live="polite"
            className="flex items-start gap-2.5 rounded-lg border border-emerald-500/35 bg-emerald-950/25 p-3.5 text-xs text-emerald-100"
          >
            <CheckCircle2
              className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400"
              aria-hidden="true"
            />
            <div>
              <p className="font-semibold text-emerald-200">
                Download initiated. Check your browser downloads.
              </p>
              <p className="mt-1 text-emerald-100/85">
                Archive:{' '}
                <strong className="font-mono text-white">
                  {exportData?.export_zip_filename || `${generationId.trim()}_colab_export.zip`}
                </strong>
                . Upload this ZIP to Google Colab GPU for ESMFold prediction.
              </p>
            </div>
          </div>
        )}

        {/* Pre-Export State */}
        {!hasExported && !isExporting && (
          <div className="rounded-xl border border-dashed border-slate-700/90 bg-[#070e1d] p-4 space-y-3">
            <div className="flex items-start gap-3">
              <Info className="mt-0.5 h-4 w-4 shrink-0 text-cyan-400" aria-hidden="true" />
              <div className="space-y-1.5 text-xs">
                <h3 className="font-semibold text-white">Export Archive Contents</h3>
                <p className="leading-relaxed text-slate-300">
                  Preparing a Colab bundle compiles canonical candidate inputs (zero inference is
                  executed here):
                </p>
                <ul className="grid grid-cols-1 gap-1.5 pt-1 text-[11px] text-slate-300 sm:grid-cols-2">
                  <li className="rounded border border-slate-800 bg-[#040914] px-2.5 py-1.5">
                    <code className="font-mono font-semibold text-cyan-200">candidates.fasta</code>{' '}
                    — All validated candidate variants with IDs.
                  </li>
                  <li className="rounded border border-slate-800 bg-[#040914] px-2.5 py-1.5">
                    <code className="font-mono font-semibold text-cyan-200">sequences.fasta</code>{' '}
                    — Deduplicated unique sequences for GPU efficiency.
                  </li>
                  <li className="rounded border border-slate-800 bg-[#040914] px-2.5 py-1.5">
                    <code className="font-mono font-semibold text-cyan-200">manifest.json</code>{' '}
                    — Generation metadata, chain ID, and SHA-256 hashes.
                  </li>
                  <li className="rounded border border-slate-800 bg-[#040914] px-2.5 py-1.5">
                    <code className="font-mono font-semibold text-cyan-200">README.md</code> &amp;{' '}
                    <code className="font-mono font-semibold text-cyan-200">target_metadata.json</code>{' '}
                    — Colab notebook instructions and target context.
                  </li>
                </ul>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 pt-2.5 text-[11px] text-slate-400">
              <div className="flex flex-wrap items-center gap-3">
                <span>
                  Cohort: <strong className="font-mono text-cyan-200">{generationId}</strong>
                </span>
                {structureId && (
                  <span>
                    Target: <strong className="font-mono text-slate-200">{structureId}</strong>
                  </span>
                )}
                {targetSequence && (
                  <span>
                    Reference Length:{' '}
                    <strong className="font-mono text-slate-200">{targetSequence.length} AA</strong>
                  </span>
                )}
              </div>
              <span className="font-semibold text-teal-300">
                Ready for export ({candidatesCount} candidate{candidatesCount === 1 ? '' : 's'})
              </span>
            </div>
          </div>
        )}

        {/* Exported State */}
        {hasExported && (
          <div className="space-y-4">
            {/* Summary Grid */}
            <div className="grid grid-cols-2 gap-3 rounded-xl border border-slate-800 bg-[#070e1d] p-3.5 text-xs sm:grid-cols-3 lg:grid-cols-6">
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Batch ID
                </span>
                <span
                  className="mt-1 block truncate font-mono font-medium text-white"
                  title={exportData.batch_id}
                >
                  {exportData.batch_id}
                </span>
              </div>
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Target Chain
                </span>
                <span className="mt-1 block font-mono font-medium text-cyan-200">
                  {exportData.target_structure_id} ({exportData.selected_chain}, m
                  {exportData.model_index})
                </span>
              </div>
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Target Length
                </span>
                <span className="mt-1 block font-mono font-medium text-white">
                  {exportData.target_sequence_length} AA
                </span>
              </div>
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Exported / Total
                </span>
                <span className="mt-1 block font-mono font-semibold text-emerald-300">
                  {exportData.exported_candidates_count} / {exportData.total_candidates_in_job}
                </span>
              </div>
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Excluded
                </span>
                <span
                  className={`mt-1 block font-mono font-semibold ${
                    exportData.excluded_candidates_count > 0 ? 'text-amber-300' : 'text-slate-300'
                  }`}
                >
                  {exportData.excluded_candidates_count}
                </span>
              </div>
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Archive Filename
                </span>
                <span
                  className="mt-1 block truncate font-mono text-slate-200"
                  title={exportData.export_zip_filename}
                >
                  {exportData.export_zip_filename}
                </span>
              </div>
            </div>

            {exportData.exported_candidates_count === 0 && (
              <div
                role="alert"
                className="flex items-start gap-2.5 rounded-lg border border-amber-500/35 bg-amber-950/25 p-3.5 text-xs text-amber-100"
              >
                <AlertTriangle
                  className="mt-0.5 h-4 w-4 shrink-0 text-amber-400"
                  aria-hidden="true"
                />
                <div>
                  <p className="font-semibold text-amber-200">No Eligible Candidates Exported</p>
                  <p className="mt-1 text-amber-100/85">
                    None of the candidates in this generation satisfied sequence export validation.
                    Review the Excluded Candidates tab below.
                  </p>
                </div>
              </div>
            )}

            {/* Candidate Inspection Tabs */}
            <div className="overflow-hidden rounded-xl border border-slate-800 bg-[#070e1d]">
              <div
                role="tablist"
                aria-label="Colab export candidate subsets"
                className="flex flex-wrap gap-1.5 border-b border-slate-800 bg-[#040914] p-2"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={activeTab === 'exported'}
                  onClick={() => setActiveTab('exported')}
                  className={`inline-flex min-h-[32px] items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                    activeTab === 'exported'
                      ? 'border border-cyan-500/40 bg-cyan-950/50 text-cyan-200'
                      : 'border border-transparent text-slate-400 hover:bg-slate-900 hover:text-slate-200'
                  }`}
                >
                  <PackageCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Exported ({exportData.exported_candidates.length})</span>
                </button>
                {exportData.excluded_candidates.length > 0 && (
                  <button
                    type="button"
                    role="tab"
                    aria-selected={activeTab === 'excluded'}
                    onClick={() => setActiveTab('excluded')}
                    className={`inline-flex min-h-[32px] items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                      activeTab === 'excluded'
                        ? 'border border-amber-500/40 bg-amber-950/45 text-amber-200'
                        : 'border border-transparent text-slate-400 hover:bg-slate-900 hover:text-slate-200'
                    }`}
                  >
                    <AlertTriangle className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                    <span>Excluded ({exportData.excluded_candidates.length})</span>
                  </button>
                )}
              </div>

              <div className="p-3">
                {activeTab === 'exported' && (
                  <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
                    {exportData.exported_candidates.length === 0 ? (
                      <p className="py-4 text-center text-xs text-slate-400">
                        No candidates in export list.
                      </p>
                    ) : (
                      exportData.exported_candidates.map((cand) => {
                        const isExpanded = expandedCandidateId === cand.candidate_id;
                        const detailId = `colab-exp-cand-${cand.candidate_id}`;
                        const seqStatus = getStatus(`colab-exp-seq:${cand.candidate_id}`);
                        const hashStatus = getStatus(`colab-exp-sha:${cand.candidate_id}`);
                        return (
                          <div
                            key={cand.candidate_id}
                            className="rounded-lg border border-slate-800 bg-[#040914] p-2.5 text-xs"
                          >
                            <div className="flex flex-wrap items-center justify-between gap-2">
                              <button
                                type="button"
                                onClick={() => toggleExpandCandidate(cand.candidate_id)}
                                aria-expanded={isExpanded}
                                aria-controls={detailId}
                                className="inline-flex min-h-[32px] items-center gap-2 rounded px-1.5 py-1 text-left transition-colors hover:bg-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                              >
                                {isExpanded ? (
                                  <ChevronDown
                                    className="h-3.5 w-3.5 text-cyan-400"
                                    aria-hidden="true"
                                  />
                                ) : (
                                  <ChevronRight
                                    className="h-3.5 w-3.5 text-slate-400"
                                    aria-hidden="true"
                                  />
                                )}
                                <span className="font-mono font-semibold text-cyan-200">
                                  {cand.candidate_id}
                                </span>
                                <span className="rounded border border-slate-700 bg-slate-900 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
                                  {cand.sequence_length} AA
                                </span>
                                {cand.identical_to_target && (
                                  <span className="rounded border border-amber-500/40 bg-amber-950/40 px-1.5 py-0.5 text-[10px] text-amber-200">
                                    Native Target Match
                                  </span>
                                )}
                              </button>
                              <span className="font-mono text-[11px] text-slate-400">
                                Models: {cand.source_models.join(', ') || 'N/A'}
                              </span>
                            </div>

                            {isExpanded && (
                              <div
                                id={detailId}
                                className="mt-2.5 space-y-2 border-t border-slate-800 pt-2.5 text-[11px]"
                              >
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <span className="text-slate-400">Sequence SHA-256:</span>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      copyText(`colab-exp-sha:${cand.candidate_id}`, cand.sequence_sha256)
                                    }
                                    className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] text-slate-200 hover:border-cyan-500/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                                  >
                                    {hashStatus === 'copied' ? (
                                      <>
                                        <Check className="h-3 w-3 text-emerald-400" />
                                        Copied Hash
                                      </>
                                    ) : hashStatus === 'error' ? (
                                      <span className="text-rose-300">Clipboard blocked</span>
                                    ) : (
                                      <>
                                        <Copy className="h-3 w-3" />
                                        Copy SHA-256
                                      </>
                                    )}
                                  </button>
                                </div>
                                <code className="block break-all rounded border border-slate-800 bg-[#070e1d] px-2 py-1 font-mono text-[10px] text-slate-200">
                                  {cand.sequence_sha256}
                                </code>

                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <span className="text-slate-400">Amino Acid Sequence:</span>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      copyText(`colab-exp-seq:${cand.candidate_id}`, cand.sequence)
                                    }
                                    className="inline-flex items-center gap-1 rounded border border-slate-700 bg-slate-900 px-2 py-0.5 text-[10px] text-slate-200 hover:border-cyan-500/40 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                                  >
                                    {seqStatus === 'copied' ? (
                                      <>
                                        <Check className="h-3 w-3 text-emerald-400" />
                                        Copied Sequence
                                      </>
                                    ) : seqStatus === 'error' ? (
                                      <span className="text-rose-300">Clipboard blocked</span>
                                    ) : (
                                      <>
                                        <Copy className="h-3 w-3" />
                                        Copy Sequence
                                      </>
                                    )}
                                  </button>
                                </div>
                                <code className="block break-all rounded border border-slate-800 bg-[#070e1d] p-2 font-mono text-[10px] leading-relaxed text-cyan-100">
                                  {cand.sequence}
                                </code>

                                {Object.keys(cand.model_scores).length > 0 && (
                                  <div>
                                    <span className="mb-1 block text-slate-400">
                                      Native Model Scores:
                                    </span>
                                    <div className="flex flex-wrap gap-1.5">
                                      {Object.entries(cand.model_scores).map(([model, score]) => (
                                        <span
                                          key={model}
                                          className="rounded border border-slate-700 bg-[#070e1d] px-2 py-0.5 font-mono text-[10px] text-slate-200"
                                        >
                                          {model}: {score !== null ? Number(score).toFixed(3) : 'null'}
                                        </span>
                                      ))}
                                    </div>
                                  </div>
                                )}
                              </div>
                            )}
                          </div>
                        );
                      })
                    )}
                  </div>
                )}

                {activeTab === 'excluded' && (
                  <div className="max-h-72 space-y-2 overflow-y-auto pr-1">
                    {exportData.excluded_candidates.map((exc) => (
                      <div
                        key={exc.candidate_id}
                        className="space-y-1.5 rounded-lg border border-amber-500/35 bg-amber-950/20 p-3 text-xs"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-mono font-semibold text-white">
                            {exc.candidate_id}
                          </span>
                          <span className="rounded-full border border-amber-500/40 bg-amber-950/50 px-2 py-0.5 text-[10px] font-semibold text-amber-200">
                            Excluded
                          </span>
                        </div>
                        <p className="text-[11px] text-amber-100/90">
                          <strong className="text-amber-200">Reason:</strong> {exc.reason}
                        </p>
                        {exc.sequence && (
                          <code className="block truncate rounded border border-amber-500/20 bg-[#040914] p-1.5 font-mono text-[10px] text-slate-300">
                            {exc.sequence}
                          </code>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>

            {/* Guidance Banner */}
            <div className="rounded-xl border border-cyan-500/25 bg-cyan-950/20 p-4 text-xs space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="flex items-center gap-1.5 font-semibold text-cyan-200">
                  <ExternalLink className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                  Next Step: External Google Colab GPU Folding
                </span>
                <span className="font-mono text-[11px] text-slate-400">
                  Created: {new Date(exportData.created_at).toLocaleTimeString()}
                </span>
              </div>
              <ol className="list-decimal list-inside space-y-1 text-[11px] leading-relaxed text-slate-300">
                <li>
                  Click <strong className="text-white">Download Export ZIP</strong> above to save{' '}
                  <code className="font-mono text-cyan-200">{exportData.export_zip_filename}</code>.
                </li>
                <li>
                  Open <code className="font-mono text-cyan-200">notebooks/colab_esmfold_batch.ipynb</code>{' '}
                  in Google Colab on a CUDA GPU runtime and run batch folding.
                </li>
                <li>
                  Download the output PDB results ZIP from Colab and upload it in{' '}
                  <strong className="text-white">Step 2: Import ESMFold Predictions</strong> below.
                </li>
              </ol>
              <div className="flex items-start gap-2 border-t border-cyan-500/20 pt-2 text-[11px] text-slate-300">
                <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-teal-400" aria-hidden="true" />
                <span>
                  <strong className="text-white">Scientific Safeguard:</strong> Exporting compiles
                  input sequences only. No ESMFold 3D coordinates exist until Colab predictions are
                  imported and validated.
                </span>
              </div>
            </div>
          </div>
        )}
      </div>
    </section>
  );
};

export default ColabExportCard;
