import React, { useState, useRef } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';
import {
  Upload,
  FileArchive,
  AlertCircle,
  AlertTriangle,
  Loader2,
  RefreshCw,
  X,
  ShieldCheck,
  ChevronDown,
  ChevronRight,
  Database,
  Check,
} from 'lucide-react';
import {
  ColabImportResponse,
  ColabImportItemResult,
  ColabPredictionStatusResponse,
} from '@/types/api';
import {
  importColabResults,
  getColabPredictionStatus,
} from '@/services/apiServices';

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

  // 1. Prediction & Ingestion Status Query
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

  // 2. Colab Results ZIP Import Mutation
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
      // Invalidate and refresh status query
      queryClient.invalidateQueries({ queryKey: ['colabPredictionStatus', generationId] });
      if (onImportSuccess) {
        onImportSuccess(data);
      }
    },
  });

  // Validate and handle file selection
  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) {
      return;
    }

    // 1. Enforce ZIP format
    if (!file.name.toLowerCase().endsWith('.zip')) {
      setFileValidationError('Selected file must be a ZIP archive (.zip).');
      setSelectedFile(null);
      if (fileInputRef.current) fileInputRef.current.value = '';
      return;
    }

    // 2. Reject empty files
    if (file.size === 0) {
      setFileValidationError('Selected file is empty (0 bytes). Please select a valid results ZIP.');
      setSelectedFile(null);
      if (fileInputRef.current) fileInputRef.current.value = '';
      return;
    }

    // 3. Enforce 50 MB upload limit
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

  // Compute reliable pending count if operands are valid, finite, non-negative numbers and consistent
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
      // Inconsistent backend data (resolved exceeds total): do not silently clamp to zero
      return null;
    }

    return total - resolved;
  })();

  const isImporting = importMutation.isPending;

  // Filter items for display
  const filteredItems: ColabImportItemResult[] = importResult
    ? importResult.items.filter((item) => {
        if (filterStatus === 'all') return true;
        return item.status === filterStatus;
      })
    : [];

  return (
    <Card className="border-indigo-100 bg-white shadow-xs">
      <CardHeader className="pb-3 border-b border-slate-100">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-lg bg-indigo-50 text-indigo-700 border border-indigo-100">
              <Upload className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <CardTitle className="text-base font-semibold text-slate-900">
                  ESMFold 3D Structure Ingestion & Import (Colab Batch)
                </CardTitle>
                <Badge variant="outline" className="text-[10px] border-indigo-200 text-indigo-700 bg-indigo-50/50">
                  Stage 05 – Step 4H-2B
                </Badge>
              </div>
              <CardDescription className="text-xs text-slate-500 mt-0.5">
                Ingest predicted 3D PDB structures from your Google Colab results ZIP package into SQLite BLOB storage.
              </CardDescription>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => refetchStatus()}
              disabled={isFetchingStatus || !generationId.trim()}
              className="gap-1.5 text-xs text-slate-700 border-slate-300 hover:bg-slate-100 h-8"
            >
              <RefreshCw className={`h-3.5 w-3.5 text-slate-600 ${isFetchingStatus ? 'animate-spin' : ''}`} />
              Refresh Status
            </Button>
          </div>
        </div>
      </CardHeader>

      <CardContent className="pt-4 space-y-4">
        {/* Status Section: Current Generation Structure Prediction Counts */}
        {predictionStatus && (
          <div className="p-3 rounded-lg border border-slate-200 bg-slate-50 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
            <div className="flex items-center gap-2">
              <span className="text-slate-500 font-medium">Batch Import State:</span>
              <Badge
                variant={
                  predictionStatus.status === 'fully_imported'
                    ? 'default'
                    : predictionStatus.status === 'partially_imported'
                    ? 'outline'
                    : 'secondary'
                }
                className="capitalize text-[11px]"
              >
                {predictionStatus.status.replace('_', ' ')}
              </Badge>
            </div>

            <div className="flex flex-wrap items-center gap-4 text-slate-600">
              <div>
                Total Candidates: <strong className="font-mono text-slate-800">{predictionStatus.total_candidates}</strong>
              </div>
              <div>
                Predicted: <strong className="font-mono text-emerald-700">{predictionStatus.structures_predicted}</strong>
              </div>
              <div>
                Failed: <strong className={`font-mono ${predictionStatus.structures_failed > 0 ? 'text-rose-700' : 'text-slate-600'}`}>{predictionStatus.structures_failed}</strong>
              </div>
              {pendingCount !== null && (
                <div>
                  Pending: <strong className="font-mono text-slate-700">{pendingCount}</strong>
                </div>
              )}
            </div>
          </div>
        )}

        {statusError && (
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertTitle>Status Retrieval Warning</AlertTitle>
            <AlertDescription className="text-xs mt-1">
              Could not retrieve structure prediction status: {statusError.message}
            </AlertDescription>
          </Alert>
        )}

        {/* Upload Selection Zone */}
        <div className="space-y-3">
          <input
            type="file"
            ref={fileInputRef}
            onChange={handleFileChange}
            accept=".zip,application/zip"
            className="hidden"
          />

          {!selectedFile ? (
            <div
              onClick={() => fileInputRef.current?.click()}
              className="p-6 rounded-lg border-2 border-dashed border-slate-300 hover:border-indigo-400 bg-slate-50/50 hover:bg-indigo-50/20 transition-colors flex flex-col items-center justify-center text-center cursor-pointer space-y-2"
            >
              <div className="p-2.5 rounded-full bg-indigo-50 text-indigo-600">
                <FileArchive className="h-6 w-6" />
              </div>
              <div>
                <p className="text-xs font-semibold text-slate-800">
                  Select Colab ESMFold Results ZIP Archive
                </p>
                <p className="text-[11px] text-slate-500 mt-0.5">
                  Click or drag and drop your predicted structures ZIP package here (maximum 50 MB).
                </p>
              </div>
            </div>
          ) : (
            <div className="p-3.5 rounded-lg border border-indigo-200 bg-indigo-50/40 flex items-center justify-between gap-3 text-xs">
              <div className="flex items-center gap-2.5 truncate">
                <FileArchive className="h-5 w-5 text-indigo-600 shrink-0" />
                <div className="truncate">
                  <div className="font-medium text-slate-900 truncate" title={selectedFile.name}>
                    {selectedFile.name}
                  </div>
                  <div className="text-[11px] text-slate-500 mt-0.5">
                    File size: {formatFileSize(selectedFile.size)}
                  </div>
                </div>
              </div>

              <div className="flex items-center gap-2 shrink-0">
                <Button
                  onClick={handleImportSubmit}
                  disabled={isImporting || !generationId.trim()}
                  className="gap-1.5 bg-indigo-600 hover:bg-indigo-700 text-white text-xs h-8 px-3"
                >
                  {isImporting ? (
                    <>
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      Importing & Validating...
                    </>
                  ) : (
                    <>
                      <Upload className="h-3.5 w-3.5" />
                      Import Results
                    </>
                  )}
                </Button>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={handleClearSelectedFile}
                  disabled={isImporting}
                  className="h-8 w-8 p-0 text-slate-400 hover:text-slate-700"
                >
                  <X className="h-4 w-4" />
                </Button>
              </div>
            </div>
          )}

          {/* File Validation Error */}
          {fileValidationError && (
            <Alert variant="destructive">
              <AlertTriangle className="h-4 w-4" />
              <AlertTitle>Invalid Archive File</AlertTitle>
              <AlertDescription className="text-xs mt-1">{fileValidationError}</AlertDescription>
            </Alert>
          )}

          {/* Import Mutation Error */}
          {importMutation.isError && (
            <Alert variant="destructive">
              <AlertCircle className="h-4 w-4" />
              <AlertTitle>Structure Ingestion Failed</AlertTitle>
              <AlertDescription className="text-xs mt-1">
                {importMutation.error.message || 'Server rejected the uploaded ZIP archive or failed to extract coordinates.'}
              </AlertDescription>
            </Alert>
          )}
        </div>

        {/* State C: Import Completed - Response Presentation */}
        {importResult && (
          <div className="space-y-4 pt-2 border-t border-slate-100">
            {/* Metadata Summary Banner */}
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3 p-3 rounded-lg bg-slate-50 border border-slate-200 text-xs">
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Batch ID</span>
                <span className="font-mono font-medium text-slate-800 truncate block mt-0.5" title={importResult.batch_id}>
                  {importResult.batch_id}
                </span>
              </div>
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Outcome</span>
                <Badge
                  variant={
                    importResult.status === 'completed'
                      ? 'default'
                      : importResult.status === 'partially_completed'
                      ? 'outline'
                      : 'destructive'
                  }
                  className="capitalize text-[10px] mt-0.5"
                >
                  {importResult.status.replace('_', ' ')}
                </Badge>
              </div>
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Archive Entries</span>
                <span className="font-mono font-medium text-slate-800 block mt-0.5">
                  {importResult.total_candidates_in_archive}
                </span>
              </div>
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Imported</span>
                <span className="font-mono font-semibold text-emerald-700 block mt-0.5">
                  {importResult.imported_count}
                </span>
              </div>
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Failed</span>
                <span className={`font-mono font-semibold block mt-0.5 ${importResult.failed_count > 0 ? 'text-rose-700' : 'text-slate-600'}`}>
                  {importResult.failed_count}
                </span>
              </div>
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Skipped</span>
                <span className="font-mono text-slate-600 block mt-0.5">
                  {importResult.skipped_count}
                </span>
              </div>
            </div>

            {/* Candidate Results Table & Tabs */}
            <div className="border border-slate-200 rounded-lg overflow-hidden">
              <div className="flex border-b border-slate-200 bg-slate-50/70 p-1 gap-1">
                <button
                  type="button"
                  onClick={() => setFilterStatus('all')}
                  className={`py-1.5 px-3 text-xs font-semibold rounded transition-colors ${
                    filterStatus === 'all'
                      ? 'bg-white text-indigo-700 shadow-xs border border-slate-200'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  All Items ({importResult.items.length})
                </button>
                <button
                  type="button"
                  onClick={() => setFilterStatus('imported')}
                  className={`py-1.5 px-3 text-xs font-semibold rounded transition-colors ${
                    filterStatus === 'imported'
                      ? 'bg-white text-emerald-700 shadow-xs border border-slate-200'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  Imported ({importResult.imported_count})
                </button>
                {importResult.failed_count > 0 && (
                  <button
                    type="button"
                    onClick={() => setFilterStatus('failed')}
                    className={`py-1.5 px-3 text-xs font-semibold rounded transition-colors ${
                      filterStatus === 'failed'
                        ? 'bg-white text-rose-700 shadow-xs border border-slate-200'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    Failed ({importResult.failed_count})
                  </button>
                )}
                {importResult.skipped_count > 0 && (
                  <button
                    type="button"
                    onClick={() => setFilterStatus('skipped')}
                    className={`py-1.5 px-3 text-xs font-semibold rounded transition-colors ${
                      filterStatus === 'skipped'
                        ? 'bg-white text-slate-700 shadow-xs border border-slate-200'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    Skipped ({importResult.skipped_count})
                  </button>
                )}
              </div>

              <div className="p-3 space-y-2 max-h-80 overflow-y-auto">
                {filteredItems.length === 0 ? (
                  <p className="text-xs text-slate-500 py-4 text-center">No candidates match the selected filter.</p>
                ) : (
                  filteredItems.map((item) => {
                    const isExpanded = expandedItemId === item.candidate_id;
                    return (
                      <div
                        key={item.candidate_id}
                        className="border border-slate-200 rounded p-2.5 text-xs bg-white hover:bg-slate-50/50 transition-colors"
                      >
                        <div
                          className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 cursor-pointer"
                          onClick={() => toggleExpandItem(item.candidate_id)}
                        >
                          <div className="flex items-center gap-2">
                            {isExpanded ? (
                              <ChevronDown className="h-3.5 w-3.5 text-slate-400" />
                            ) : (
                              <ChevronRight className="h-3.5 w-3.5 text-slate-400" />
                            )}
                            <span className="font-mono font-semibold text-slate-800">
                              {item.candidate_id}
                            </span>
                            <Badge
                              variant={
                                item.status === 'imported'
                                  ? 'default'
                                  : item.status === 'failed'
                                  ? 'destructive'
                                  : 'secondary'
                              }
                              className="text-[10px] capitalize"
                            >
                              {item.status}
                            </Badge>
                            {item.chain_id && (
                              <span className="text-slate-400 text-[11px]">
                                Chain {item.chain_id}
                              </span>
                            )}
                          </div>

                          <div className="flex items-center gap-3 text-[11px]">
                            {item.status === 'imported' ? (
                              item.sequence_concordance ? (
                                <span className="text-emerald-700 flex items-center gap-1 font-medium">
                                  <Check className="h-3 w-3" />
                                  Sequence Concordant
                                </span>
                              ) : (
                                <span className="text-amber-700 font-medium">Sequence Discordant</span>
                              )
                            ) : item.status === 'failed' ? (
                              <span className="text-rose-600 font-medium">
                                {item.error_message?.toLowerCase().includes('sequence mismatch')
                                  ? 'Sequence Discordant'
                                  : item.error_message?.toLowerCase().includes('not found in archive')
                                  ? 'Structure File Missing'
                                  : 'Import Failed'}
                              </span>
                            ) : (
                              <span className="text-slate-500 font-medium capitalize">{item.status}</span>
                            )}

                            {typeof item.mean_plddt === 'number' && Number.isFinite(item.mean_plddt) ? (
                              <Badge variant="outline" className="font-mono text-[10px] text-slate-700 border-slate-300 bg-slate-50">
                                mean pLDDT: {item.mean_plddt.toFixed(1)} / 100
                              </Badge>
                            ) : (
                              <span className="text-slate-400 font-mono text-[11px]">mean pLDDT: —</span>
                            )}
                          </div>
                        </div>

                        {item.status === 'failed' && item.error_message && (
                          <div className="mt-1.5 text-[11px] text-rose-800 bg-rose-50 px-2.5 py-1.5 rounded border border-rose-200">
                            <span className="font-semibold">Reason:</span> {item.error_message}
                          </div>
                        )}

                        {/* Expanded details */}
                        {isExpanded && (
                          <div className="mt-2 pt-2 border-t border-slate-100 space-y-1 text-[11px] text-slate-600">
                            {item.structure_file && (
                              <div>
                                <span className="text-slate-400">Archive File:</span>{' '}
                                <code className="font-mono text-slate-700">{item.structure_file}</code>
                              </div>
                            )}
                            {item.prediction_id && (
                              <div>
                                <span className="text-slate-400">Persisted Record ID:</span>{' '}
                                <code className="font-mono text-slate-700">{item.prediction_id}</code>
                              </div>
                            )}
                            {item.error_message && (
                              <div className="p-2 rounded bg-rose-50 border border-rose-200 text-rose-800 mt-1">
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

            {/* Scientific Guidance & Safeguards Notice */}
            <div className="p-3.5 rounded-lg border border-slate-200 bg-slate-50/70 space-y-2 text-xs">
              <div className="flex items-center gap-1.5 text-indigo-900 font-semibold">
                <Database className="h-4 w-4 text-indigo-600" />
                <span>Structural Ingestion Invariants & Confidence Guidance</span>
              </div>
              <p className="text-[11px] text-slate-600 leading-relaxed">
                Predicted atomic coordinates are ingested into SQLite BLOB storage and disk filesystem caches.
                Mean pLDDT (predicted Local Distance Difference Test) reports the average per-residue model confidence on a 0 to 100 scale.
              </p>
              <div className="flex items-center gap-1.5 text-[11px] text-indigo-800 pt-1 border-t border-slate-200/60">
                <ShieldCheck className="h-3.5 w-3.5 text-indigo-600 shrink-0" />
                <span>
                  <strong>Scientific Safeguard:</strong> pLDDT is a computational confidence estimate, not experimental validation.
                  Ingested coordinates are now ready for rigid-body Kabsch superposition and TM-score calculation in <strong>Step 4H-3</strong>.
                </span>
              </div>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
};

export default ColabImportCard;
