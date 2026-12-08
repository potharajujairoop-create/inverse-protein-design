import React, { useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertCircle,
  AlertTriangle,
  Check,
  ChevronDown,
  ChevronRight,
  Database,
  FileArchive,
  Loader2,
  RefreshCw,
  ShieldCheck,
  Upload,
  X,
} from 'lucide-react';
import { getColabPredictionStatus, importColabResults } from '@/services/apiServices';
import type {
  ColabImportItemResult,
  ColabImportResponse,
  ColabPredictionStatusResponse,
} from '@/types/api';

const MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024; // 50 MB backend limit

interface ColabImportCardProps {
  generationId: string;
  onImportSuccess?: (data: ColabImportResponse) => void;
}

export const ColabImportCard: React.FC<ColabImportCardProps> = ({
  generationId,
  onImportSuccess,
}) => {
  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [fileValidationError, setFileValidationError] = useState<string | null>(null);
  const [importResult, setImportResult] = useState<ColabImportResponse | null>(null);
  const [filterStatus, setFilterStatus] = useState<'all' | 'imported' | 'failed' | 'skipped'>('all');
  const [expandedItemId, setExpandedItemId] = useState<string | null>(null);

  useEffect(() => {
    setSelectedFile(null);
    setFileValidationError(null);
    setImportResult(null);
    setFilterStatus('all');
    setExpandedItemId(null);
  }, [generationId]);

  const {
    data: predictionStatus,
    isFetching: isFetchingStatus,
    error: statusError,
    refetch: refetchStatus,
  } = useQuery<ColabPredictionStatusResponse, Error>({
    queryKey: ['colabPredictionStatus', generationId],
    queryFn: async () => {
      if (!generationId || !generationId.trim()) {
        throw new Error('Generation ID is required.');
      }
      return await getColabPredictionStatus(generationId.trim());
    },
    enabled: Boolean(generationId && generationId.trim()),
    staleTime: 30000,
  });

  const importMutation = useMutation<ColabImportResponse, Error, File>({
    mutationFn: async (file: File) => {
      if (!generationId || !generationId.trim()) {
        throw new Error('Generation ID is required to import results.');
      }
      return await importColabResults(generationId.trim(), file);
    },
    onSuccess: (data) => {
      setImportResult(data);
      setSelectedFile(null);
      setFileValidationError(null);
      if (fileInputRef.current) {
        fileInputRef.current.value = '';
      }
      queryClient.invalidateQueries({ queryKey: ['colabPredictionStatus', generationId] });
      if (onImportSuccess) {
        onImportSuccess(data);
      }
    },
  });

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) {
      return;
    }

    if (!file.name.toLowerCase().endsWith('.zip')) {
      setFileValidationError('Selected file must be a ZIP archive (.zip).');
      setSelectedFile(null);
      if (fileInputRef.current) fileInputRef.current.value = '';
      return;
    }

    if (file.size === 0) {
      setFileValidationError('Selected file is empty (0 bytes). Select a valid results ZIP.');
      setSelectedFile(null);
      if (fileInputRef.current) fileInputRef.current.value = '';
      return;
    }

    if (file.size > MAX_FILE_SIZE_BYTES) {
      const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
      setFileValidationError(
        `Selected file size (${sizeMb} MB) exceeds the maximum allowed limit of 50 MB.`
      );
      setSelectedFile(null);
      if (fileInputRef.current) fileInputRef.current.value = '';
      return;
    }

    setFileValidationError(null);
    setSelectedFile(file);
  };

  const handleClearSelectedFile = () => {
    setSelectedFile(null);
    setFileValidationError(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  };

  const handleImportSubmit = () => {
    if (!selectedFile || importMutation.isPending || !generationId.trim()) {
      return;
    }
    importMutation.mutate(selectedFile);
  };

  const toggleExpandItem = (id: string) => {
    setExpandedItemId((prev) => (prev === id ? null : id));
  };

  const formatFileSize = (bytes: number): string => {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  };

  const pendingCount: number | null = (() => {
    if (!predictionStatus) return null;
    const total = predictionStatus.total_candidates;
    const predicted = predictionStatus.structures_predicted;
    const failed = predictionStatus.structures_failed;

    if (
      typeof total !== 'number' ||
      !Number.isFinite(total) ||
      total < 0 ||
      typeof predicted !== 'number' ||
      !Number.isFinite(predicted) ||
      predicted < 0 ||
      typeof failed !== 'number' ||
      !Number.isFinite(failed) ||
      failed < 0
    ) {
      return null;
    }

    const resolved = predicted + failed;
    if (resolved > total) {
      return null;
    }

    return total - resolved;
  })();

  const isImporting = importMutation.isPending;

  const filteredItems: ColabImportItemResult[] = importResult
    ? importResult.items.filter((item) => {
        if (filterStatus === 'all') return true;
        return item.status === filterStatus;
      })
    : [];

  return (
    <section
      aria-labelledby="colab-import-heading"
      className="rounded-xl border border-slate-800 bg-[#0b1426] shadow-lg overflow-hidden"
    >
      {/* Header */}
      <div className="border-b border-slate-800/90 bg-[#070e1d] px-5 py-4 sm:px-6">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-teal-500/30 bg-teal-950/45 text-teal-300">
              <Upload className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <div className="flex flex-wrap items-center gap-2">
                <h2 id="colab-import-heading" className="text-base font-semibold text-white">
                  2. Import ESMFold Predicted Structures (Colab ZIP)
                </h2>
                <span className="rounded-full border border-teal-500/30 bg-teal-950/40 px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-teal-300">
                  Step 2 · Structure Ingestion
                </span>
              </div>
              <p className="mt-1 text-xs leading-relaxed text-slate-300">
                Upload the external Google Colab results ZIP archive. Predicted PDB files are stored
                on managed backend disk storage while SHA-256 digests and canonical pLDDT [0–100]
                metadata persist in SQLite.
              </p>
            </div>
          </div>

          <button
            type="button"
            onClick={() => refetchStatus()}
            disabled={isFetchingStatus || !generationId.trim()}
            className="inline-flex min-h-[36px] shrink-0 items-center gap-1.5 self-start rounded-lg border border-slate-700 bg-slate-900 px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-slate-500 hover:bg-slate-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 disabled:cursor-not-allowed disabled:opacity-50 sm:self-auto"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 text-cyan-400 ${
                isFetchingStatus ? 'animate-spin motion-reduce:animate-none' : ''
              }`}
              aria-hidden="true"
            />
            <span>Refresh Status</span>
          </button>
        </div>
      </div>

      <div className="p-5 sm:p-6 space-y-4">
        {/* Prediction Status Strip */}
        {predictionStatus && (
          <div
            role="status"
            aria-live="polite"
            className="flex flex-col gap-3 rounded-xl border border-slate-800 bg-[#070e1d] px-4 py-3 text-xs sm:flex-row sm:items-center sm:justify-between"
          >
            <div className="flex items-center gap-2">
              <span className="font-medium text-slate-400">Batch Import State:</span>
              <span
                className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold capitalize ${
                  predictionStatus.status === 'fully_imported'
                    ? 'border-emerald-500/40 bg-emerald-950/40 text-emerald-300'
                    : predictionStatus.status === 'partially_imported'
                    ? 'border-amber-500/40 bg-amber-950/40 text-amber-200'
                    : 'border-slate-700 bg-slate-900 text-slate-300'
                }`}
              >
                {predictionStatus.status.replace('_', ' ')}
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-4 text-slate-300">
              <span>
                Total:{' '}
                <strong className="font-mono text-white">{predictionStatus.total_candidates}</strong>
              </span>
              <span>
                Imported:{' '}
                <strong className="font-mono text-emerald-300">
                  {predictionStatus.structures_predicted}
                </strong>
              </span>
              <span>
                Failed:{' '}
                <strong
                  className={`font-mono ${
                    predictionStatus.structures_failed > 0 ? 'text-rose-300' : 'text-slate-300'
                  }`}
                >
                  {predictionStatus.structures_failed}
                </strong>
              </span>
              {pendingCount !== null && (
                <span>
                  Pending: <strong className="font-mono text-cyan-200">{pendingCount}</strong>
                </span>
              )}
            </div>
          </div>
        )}

        {statusError && (
          <div
            role="alert"
            className="flex items-start gap-2.5 rounded-lg border border-rose-500/40 bg-rose-950/30 p-3.5 text-xs text-rose-100"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />
            <div>
              <p className="font-semibold text-rose-200">Status Retrieval Warning</p>
              <p className="mt-1 text-rose-200/90">
                Could not retrieve structure prediction status: {statusError.message}
              </p>
            </div>
          </div>
        )}

        {/* Accessible Keyboard-Focusable Upload Zone */}
        <div className="space-y-3">
          {!selectedFile ? (
            <label
              htmlFor="colab-pdb-zip-upload"
              className="flex cursor-pointer flex-col items-center justify-center space-y-2 rounded-xl border-2 border-dashed border-slate-700 bg-[#070e1d] p-6 text-center transition-colors hover:border-cyan-500/60 hover:bg-[#091529] focus-within:border-cyan-400 focus-within:ring-2 focus-within:ring-cyan-400 focus-within:ring-offset-2 focus-within:ring-offset-[#0b1426]"
            >
              <input
                id="colab-pdb-zip-upload"
                ref={fileInputRef}
                type="file"
                onChange={handleFileChange}
                accept=".zip,application/zip"
                aria-describedby="colab-zip-upload-hint"
                className="sr-only"
              />
              <div className="flex h-11 w-11 items-center justify-center rounded-full border border-cyan-500/30 bg-cyan-950/45 text-cyan-300">
                <FileArchive className="h-5 w-5" aria-hidden="true" />
              </div>
              <div>
                <span className="block text-xs font-semibold text-white">
                  Select Colab ESMFold Results ZIP Archive
                </span>
                <span id="colab-zip-upload-hint" className="mt-1 block text-[11px] text-slate-400">
                  Press Enter/Space or click to choose a <code className="font-mono text-cyan-200">.zip</code>{' '}
                  archive from Google Colab (maximum 50 MB).
                </span>
              </div>
            </label>
          ) : (
            <div className="flex flex-col gap-3 rounded-xl border border-cyan-500/40 bg-cyan-950/25 p-4 text-xs sm:flex-row sm:items-center sm:justify-between">
              <div className="flex min-w-0 items-center gap-2.5">
                <FileArchive className="h-5 w-5 shrink-0 text-cyan-400" aria-hidden="true" />
                <div className="min-w-0">
                  <div className="truncate font-mono font-semibold text-white" title={selectedFile.name}>
                    {selectedFile.name}
                  </div>
                  <div className="mt-0.5 text-[11px] text-slate-300">
                    File size: {formatFileSize(selectedFile.size)}
                  </div>
                </div>
              </div>

              <div className="flex items-center gap-2 shrink-0">
                <button
                  type="button"
                  onClick={handleImportSubmit}
                  disabled={isImporting || !generationId.trim()}
                  className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg border border-teal-400/40 bg-gradient-to-r from-cyan-600 to-teal-600 px-4 py-1.5 text-xs font-semibold text-white transition-all hover:from-cyan-500 hover:to-teal-500 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-300 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  {isImporting ? (
                    <>
                      <Loader2
                        className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none"
                        aria-hidden="true"
                      />
                      <span>Importing &amp; Validating...</span>
                    </>
                  ) : (
                    <>
                      <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Import Results</span>
                    </>
                  )}
                </button>
                <button
                  type="button"
                  onClick={handleClearSelectedFile}
                  disabled={isImporting}
                  aria-label="Clear selected ZIP archive"
                  className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-slate-700 bg-slate-900 text-slate-300 transition-colors hover:border-slate-500 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 disabled:opacity-50"
                >
                  <X className="h-4 w-4" aria-hidden="true" />
                </button>
              </div>
            </div>
          )}

          {isImporting && (
            <div
              role="status"
              aria-live="polite"
              className="flex items-center gap-2 rounded-lg border border-cyan-500/30 bg-cyan-950/20 px-3.5 py-2.5 text-xs text-cyan-200"
            >
              <Loader2
                className="h-3.5 w-3.5 shrink-0 animate-spin motion-reduce:animate-none"
                aria-hidden="true"
              />
              <span>
                Streaming archive, verifying SHA-256 digests, and validating PDB chains &amp; pLDDT scale...
              </span>
            </div>
          )}

          {fileValidationError && (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-lg border border-rose-500/40 bg-rose-950/30 p-3.5 text-xs text-rose-100"
            >
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />
              <div>
                <p className="font-semibold text-rose-200">Invalid Archive File</p>
                <p className="mt-1 text-rose-200/90">{fileValidationError}</p>
              </div>
            </div>
          )}

          {importMutation.isError && (
            <div
              role="alert"
              className="flex items-start gap-2.5 rounded-lg border border-rose-500/40 bg-rose-950/30 p-3.5 text-xs text-rose-100"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" aria-hidden="true" />
              <div>
                <p className="font-semibold text-rose-200">Structure Ingestion Failed</p>
                <p className="mt-1 text-rose-200/90">
                  {importMutation.error.message ||
                    'Server rejected the uploaded ZIP archive or failed to extract coordinates.'}
                </p>
              </div>
            </div>
          )}
        </div>

        {/* Import Outcomes */}
        {importResult && (
          <div className="space-y-4 border-t border-slate-800 pt-4">
            <div
              role="status"
              aria-live="polite"
              className="grid grid-cols-2 gap-3 rounded-xl border border-slate-800 bg-[#070e1d] p-3.5 text-xs sm:grid-cols-3 lg:grid-cols-6"
            >
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Batch ID
                </span>
                <span
                  className="mt-1 block truncate font-mono font-medium text-white"
                  title={importResult.batch_id}
                >
                  {importResult.batch_id}
                </span>
              </div>
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Outcome
                </span>
                <span
                  className={`mt-1 inline-block rounded-full border px-2 py-0.5 text-[10px] font-semibold capitalize ${
                    importResult.status === 'completed'
                      ? 'border-emerald-500/40 bg-emerald-950/40 text-emerald-300'
                      : importResult.status === 'partially_completed'
                      ? 'border-amber-500/40 bg-amber-950/40 text-amber-200'
                      : 'border-rose-500/40 bg-rose-950/40 text-rose-300'
                  }`}
                >
                  {importResult.status.replace('_', ' ')}
                </span>
              </div>
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Archive Entries
                </span>
                <span className="mt-1 block font-mono font-medium text-white">
                  {importResult.total_candidates_in_archive}
                </span>
              </div>
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Imported
                </span>
                <span className="mt-1 block font-mono font-semibold text-emerald-300">
                  {importResult.imported_count}
                </span>
              </div>
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Failed
                </span>
                <span
                  className={`mt-1 block font-mono font-semibold ${
                    importResult.failed_count > 0 ? 'text-rose-300' : 'text-slate-300'
                  }`}
                >
                  {importResult.failed_count}
                </span>
              </div>
              <div>
                <span className="block text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  Skipped
                </span>
                <span className="mt-1 block font-mono text-slate-300">
                  {importResult.skipped_count}
                </span>
              </div>
            </div>

            {/* Filter & Items */}
            <div className="overflow-hidden rounded-xl border border-slate-800 bg-[#070e1d]">
              <div
                role="group"
                aria-label="Filter imported structure outcomes"
                className="flex flex-wrap gap-1.5 border-b border-slate-800 bg-[#040914] p-2"
              >
                <button
                  type="button"
                  aria-pressed={filterStatus === 'all'}
                  onClick={() => setFilterStatus('all')}
                  className={`min-h-[32px] rounded-lg px-3 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                    filterStatus === 'all'
                      ? 'border border-cyan-500/40 bg-cyan-950/50 text-cyan-200'
                      : 'border border-transparent text-slate-400 hover:bg-slate-900 hover:text-slate-200'
                  }`}
                >
                  All ({importResult.items.length})
                </button>
                <button
                  type="button"
                  aria-pressed={filterStatus === 'imported'}
                  onClick={() => setFilterStatus('imported')}
                  className={`min-h-[32px] rounded-lg px-3 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                    filterStatus === 'imported'
                      ? 'border border-emerald-500/40 bg-emerald-950/45 text-emerald-300'
                      : 'border border-transparent text-slate-400 hover:bg-slate-900 hover:text-slate-200'
                  }`}
                >
                  Imported ({importResult.imported_count})
                </button>
                {importResult.failed_count > 0 && (
                  <button
                    type="button"
                    aria-pressed={filterStatus === 'failed'}
                    onClick={() => setFilterStatus('failed')}
                    className={`min-h-[32px] rounded-lg px-3 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                      filterStatus === 'failed'
                        ? 'border border-rose-500/40 bg-rose-950/45 text-rose-300'
                        : 'border border-transparent text-slate-400 hover:bg-slate-900 hover:text-slate-200'
                    }`}
                  >
                    Failed ({importResult.failed_count})
                  </button>
                )}
                {importResult.skipped_count > 0 && (
                  <button
                    type="button"
                    aria-pressed={filterStatus === 'skipped'}
                    onClick={() => setFilterStatus('skipped')}
                    className={`min-h-[32px] rounded-lg px-3 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                      filterStatus === 'skipped'
                        ? 'border border-amber-500/40 bg-amber-950/45 text-amber-200'
                        : 'border border-transparent text-slate-400 hover:bg-slate-900 hover:text-slate-200'
                    }`}
                  >
                    Skipped ({importResult.skipped_count})
                  </button>
                )}
              </div>

              <div className="max-h-80 space-y-2 overflow-y-auto p-3">
                {filteredItems.length === 0 ? (
                  <p className="py-4 text-center text-xs text-slate-400">
                    No candidates match the selected filter.
                  </p>
                ) : (
                  filteredItems.map((item) => {
                    const isExpanded = expandedItemId === item.candidate_id;
                    const detailId = `colab-imp-item-${item.candidate_id}`;
                    return (
                      <div
                        key={item.candidate_id}
                        className="rounded-lg border border-slate-800 bg-[#040914] p-2.5 text-xs"
                      >
                        <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                          <div className="flex flex-wrap items-center gap-2">
                            <button
                              type="button"
                              onClick={() => toggleExpandItem(item.candidate_id)}
                              aria-expanded={isExpanded}
                              aria-controls={detailId}
                              className="inline-flex min-h-[30px] items-center gap-1.5 rounded px-1.5 py-0.5 font-mono font-semibold text-cyan-200 transition-colors hover:bg-slate-900 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                            >
                              {isExpanded ? (
                                <ChevronDown className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                              ) : (
                                <ChevronRight className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                              )}
                              <span>{item.candidate_id}</span>
                            </button>
                            <span
                              className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold capitalize ${
                                item.status === 'imported'
                                  ? 'border-emerald-500/40 bg-emerald-950/40 text-emerald-300'
                                  : item.status === 'failed'
                                  ? 'border-rose-500/40 bg-rose-950/40 text-rose-300'
                                  : 'border-slate-700 bg-slate-900 text-slate-300'
                              }`}
                            >
                              {item.status}
                            </span>
                            {item.chain_id && (
                              <span className="font-mono text-[11px] text-slate-400">
                                Chain {item.chain_id}
                              </span>
                            )}
                          </div>

                          <div className="flex flex-wrap items-center gap-3 text-[11px]">
                            {item.status === 'imported' ? (
                              item.sequence_concordance ? (
                                <span className="inline-flex items-center gap-1 font-medium text-emerald-300">
                                  <Check className="h-3 w-3" aria-hidden="true" />
                                  Sequence Concordant
                                </span>
                              ) : (
                                <span className="font-medium text-amber-300">
                                  Sequence Discordant
                                </span>
                              )
                            ) : item.status === 'failed' ? (
                              <span className="font-medium text-rose-300">
                                {item.error_message?.toLowerCase().includes('sequence mismatch')
                                  ? 'Sequence Discordant'
                                  : item.error_message?.toLowerCase().includes('not found in archive')
                                  ? 'Structure File Missing'
                                  : 'Import Failed'}
                              </span>
                            ) : (
                              <span className="font-medium capitalize text-slate-400">
                                {item.status}
                              </span>
                            )}

                            {typeof item.mean_plddt === 'number' && Number.isFinite(item.mean_plddt) ? (
                              <span className="rounded border border-cyan-500/30 bg-cyan-950/35 px-2 py-0.5 font-mono text-[10px] text-cyan-200">
                                Mean pLDDT [0–100]: {item.mean_plddt.toFixed(1)}
                              </span>
                            ) : (
                              <span className="font-mono text-[11px] text-slate-500">
                                Mean pLDDT: —
                              </span>
                            )}
                          </div>
                        </div>

                        {item.status === 'failed' && item.error_message && (
                          <div className="mt-2 rounded border border-rose-500/35 bg-rose-950/30 px-2.5 py-1.5 text-[11px] text-rose-200">
                            <strong className="text-rose-100">Reason:</strong> {item.error_message}
                          </div>
                        )}

                        {isExpanded && (
                          <div
                            id={detailId}
                            className="mt-2 space-y-1 border-t border-slate-800 pt-2 text-[11px] text-slate-300"
                          >
                            {item.structure_file && (
                              <div>
                                <span className="text-slate-400">Archive File:</span>{' '}
                                <code className="font-mono text-cyan-200">{item.structure_file}</code>
                              </div>
                            )}
                            {item.prediction_id && (
                              <div>
                                <span className="text-slate-400">Prediction Record ID:</span>{' '}
                                <code className="font-mono text-white">{item.prediction_id}</code>
                              </div>
                            )}
                            {item.error_message && (
                              <div className="mt-1 rounded border border-rose-500/35 bg-rose-950/30 p-2 text-rose-200">
                                <strong>Error:</strong> {item.error_message}
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })
                )}
              </div>
            </div>
          </div>
        )}

        {/* Storage & Scientific Safeguards Disclosure */}
        <div className="rounded-xl border border-slate-800 bg-[#070e1d] p-4 text-xs space-y-2">
          <div className="flex items-center gap-1.5 font-semibold text-white">
            <Database className="h-4 w-4 text-cyan-400" aria-hidden="true" />
            <span>Predicted Structure Storage &amp; Confidence Semantics</span>
          </div>
          <p className="text-[11px] leading-relaxed text-slate-300">
            Imported ESMFold <code className="font-mono text-cyan-200">.pdb</code> coordinate files are
            persisted in backend-managed disk storage under the predicted-structures results
            directory (<code className="font-mono text-slate-200">results/predicted_structures/</code>
            ). File SHA-256 checksums, prediction metadata, and mean pLDDT confidence scores are
            recorded in SQLite (while downstream structural evaluation artifacts may separately use
            integrity-verified SQLite BLOB storage).
          </p>
          <div className="flex items-start gap-2 border-t border-slate-800 pt-2 text-[11px] text-slate-300">
            <ShieldCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-teal-400" aria-hidden="true" />
            <span>
              <strong className="text-white">Scientific Safeguard:</strong> ESMFold prediction runs
              externally in Google Colab (not inside this browser or API server). Mean pLDDT
              [0–100] is a computational prediction-confidence estimate—not an experimental
              B-factor or laboratory fold validation.
            </span>
          </div>
        </div>
      </div>
    </section>
  );
};

export default ColabImportCard;
