import React, { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';
import {
  Download,
  Cpu,
  CheckCircle2,
  AlertCircle,
  AlertTriangle,
  Loader2,
  Info,
  ExternalLink,
  ChevronDown,
  ChevronRight,
  ShieldCheck,
  PackageCheck,
} from 'lucide-react';
import { ColabExportResponse } from '@/types/api';
import { exportGenerationForColab, downloadGenerationColabBundle } from '@/services/apiServices';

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
  const [exportData, setExportData] = useState<ColabExportResponse | null>(null);
  const [isDownloading, setIsDownloading] = useState<boolean>(false);
  const [downloadError, setDownloadError] = useState<string | null>(null);
  const [downloadInitiated, setDownloadInitiated] = useState<boolean>(false);
  const [activeTab, setActiveTab] = useState<'exported' | 'excluded'>('exported');
  const [expandedCandidateId, setExpandedCandidateId] = useState<string | null>(null);

  // TanStack Query mutation for exporting candidate bundle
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
      if (onExportSuccess) {
        onExportSuccess(data);
      }
    },
  });

  // Handle Export Click
  const handleExport = () => {
    if (!generationId || !generationId.trim() || exportMutation.isPending || isDownloading) {
      return;
    }
    exportMutation.mutate(generationId.trim());
  };

  // Handle Download Click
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

      // Use filename returned by export response, or fallback to deterministic format
      const filename = exportData?.export_zip_filename || `${generationId.trim()}_colab_export.zip`;
      link.download = filename;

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

      setDownloadInitiated(true);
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
  const isActionDisabled = !generationId.trim() || candidatesCount === 0 || isExporting || isDownloading;

  return (
    <Card className="border-indigo-100 bg-white shadow-xs">
      <CardHeader className="pb-3 border-b border-slate-100">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-lg bg-indigo-50 text-indigo-700 border border-indigo-100">
              <Cpu className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <CardTitle className="text-base font-semibold text-slate-900">
                  ESMFold 3D Structure Prediction Export (Colab Batch)
                </CardTitle>
                <Badge variant="outline" className="text-[10px] border-indigo-200 text-indigo-700 bg-indigo-50/50">
                  Stage 05 – Step 4H-2A
                </Badge>
              </div>
              <CardDescription className="text-xs text-slate-500 mt-0.5">
                Prepare and download validated candidate FASTA sequences and manifest bundle for batch ESMFold execution on Google Colab GPU.
              </CardDescription>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <Button
              onClick={handleExport}
              disabled={isActionDisabled}
              className="gap-2 bg-indigo-600 hover:bg-indigo-700 text-white text-xs h-9 px-4 font-medium"
            >
              {isExporting ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Preparing Bundle...
                </>
              ) : (
                <>
                  <PackageCheck className="h-4 w-4" />
                  {hasExported ? 'Regenerate Export Bundle' : 'Prepare Colab Export Bundle'}
                </>
              )}
            </Button>

            {hasExported && (
              <Button
                onClick={handleDownload}
                disabled={isDownloading || !generationId.trim()}
                variant="outline"
                className="gap-2 border-indigo-200 text-indigo-700 hover:bg-indigo-50 text-xs h-9 px-4 font-medium"
              >
                {isDownloading ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    Downloading ZIP...
                  </>
                ) : (
                  <>
                    <Download className="h-4 w-4" />
                    Download Export ZIP
                  </>
                )}
              </Button>
            )}
          </div>
        </div>
      </CardHeader>

      <CardContent className="pt-4 space-y-4">
        {/* Export Mutation Error */}
        {exportMutation.isError && (
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertTitle>Export Bundle Generation Failed</AlertTitle>
            <AlertDescription className="text-xs mt-1">
              {exportMutation.error instanceof Error
                ? exportMutation.error.message
                : 'An unexpected error occurred while preparing the Colab export bundle.'}
            </AlertDescription>
          </Alert>
        )}

        {/* Download Error */}
        {downloadError && (
          <Alert variant="destructive">
            <AlertTriangle className="h-4 w-4" />
            <AlertTitle>ZIP Download Failed</AlertTitle>
            <AlertDescription className="text-xs mt-1">{downloadError}</AlertDescription>
          </Alert>
        )}

        {/* Download Initiation Notice */}
        {downloadInitiated && (
          <Alert variant="success">
            <CheckCircle2 className="h-4 w-4 text-emerald-600" />
            <AlertTitle>Download initiated. Check your browser's downloads.</AlertTitle>
            <AlertDescription className="text-xs text-emerald-800 mt-1">
              Initiated download for <strong>{exportData?.export_zip_filename || `${generationId.trim()}_colab_export.zip`}</strong>. Upload this archive to your Google Colab ESMFold GPU runner.
            </AlertDescription>
          </Alert>
        )}

        {/* State A: Before Export */}
        {!hasExported && !isExporting && (
          <div className="p-4 rounded-lg border border-dashed border-slate-200 bg-slate-50/50 space-y-3">
            <div className="flex items-start gap-3">
              <Info className="h-5 w-5 text-indigo-600 shrink-0 mt-0.5" />
              <div className="space-y-1">
                <h4 className="text-xs font-semibold text-slate-800">
                  ESMFold Remote Batch Execution Workflow
                </h4>
                <p className="text-xs text-slate-600 leading-relaxed">
                  Export packaging consolidates your candidate variants into a validated ZIP archive containing:
                </p>
                <ul className="text-xs text-slate-500 list-disc list-inside space-y-0.5 pt-1">
                  <li><strong className="font-mono text-slate-700">candidates.fasta</strong>: Multi-sequence FASTA containing all candidate variants.</li>
                  <li><strong className="font-mono text-slate-700">sequences.fasta</strong>: Deduplicated unique sequence fasta for GPU deduplication.</li>
                  <li><strong className="font-mono text-slate-700">manifest.json</strong>: Generation metadata, target chain, and candidate hashes.</li>
                  <li><strong className="font-mono text-slate-700">README.md</strong>: Step-by-step instructions for executing in Google Colab.</li>
                </ul>
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-200/80 text-[11px] text-slate-500">
              <div className="flex items-center gap-3">
                <span>Target Generation: <strong className="font-mono text-slate-700">{generationId}</strong></span>
                {structureId && <span>Target Structure: <strong className="font-mono text-slate-700">{structureId}</strong></span>}
                {targetSequence && <span>Reference Length: <strong className="font-mono text-slate-700">{targetSequence.length} AA</strong></span>}
              </div>
              <span className="font-medium text-indigo-600">
                Ready for bundle compilation ({candidatesCount} candidates)
              </span>
            </div>
          </div>
        )}

        {/* State B: Export Completed - Response Presentation */}
        {hasExported && (
          <div className="space-y-4">
            {/* Metadata Summary Banner */}
            <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3 p-3 rounded-lg bg-slate-50 border border-slate-200 text-xs">
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Batch ID</span>
                <span className="font-mono font-medium text-slate-800 truncate block mt-0.5" title={exportData.batch_id}>
                  {exportData.batch_id}
                </span>
              </div>
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Target Chain</span>
                <span className="font-mono font-medium text-slate-800 block mt-0.5">
                  {exportData.target_structure_id} (Chain {exportData.selected_chain}, Mod {exportData.model_index})
                </span>
              </div>
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Target Length</span>
                <span className="font-mono font-medium text-slate-800 block mt-0.5">
                  {exportData.target_sequence_length} AA
                </span>
              </div>
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Exported / Total</span>
                <span className="font-mono font-semibold text-emerald-700 block mt-0.5">
                  {exportData.exported_candidates_count} / {exportData.total_candidates_in_job}
                </span>
              </div>
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Excluded</span>
                <span className={`font-mono font-semibold block mt-0.5 ${exportData.excluded_candidates_count > 0 ? 'text-amber-700' : 'text-slate-600'}`}>
                  {exportData.excluded_candidates_count}
                </span>
              </div>
              <div>
                <span className="text-[11px] text-slate-400 block uppercase tracking-wider">Bundle Archive</span>
                <span className="font-mono text-slate-700 truncate block mt-0.5" title={exportData.export_zip_filename}>
                  {exportData.export_zip_filename}
                </span>
              </div>
            </div>

            {/* Empty Exported Warning */}
            {exportData.exported_candidates_count === 0 && (
              <Alert variant="warning">
                <AlertTriangle className="h-4 w-4" />
                <AlertTitle>No Eligible Candidates Exported</AlertTitle>
                <AlertDescription className="text-xs mt-1">
                  None of the candidate sequences in this generation satisfied the export validation criteria.
                  Inspect the excluded candidates below for failure justifications.
                </AlertDescription>
              </Alert>
            )}

            {/* Candidate Inspection Tabs */}
            <div className="border border-slate-200 rounded-lg overflow-hidden">
              <div className="flex border-b border-slate-200 bg-slate-50/70 p-1 gap-1">
                <button
                  type="button"
                  onClick={() => setActiveTab('exported')}
                  className={`flex items-center gap-1.5 py-1.5 px-3 text-xs font-semibold rounded transition-colors ${
                    activeTab === 'exported'
                      ? 'bg-white text-indigo-700 shadow-xs border border-slate-200'
                      : 'text-slate-600 hover:text-slate-900'
                  }`}
                >
                  <PackageCheck className="h-3.5 w-3.5" />
                  Exported Candidates ({exportData.exported_candidates.length})
                </button>
                {exportData.excluded_candidates.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setActiveTab('excluded')}
                    className={`flex items-center gap-1.5 py-1.5 px-3 text-xs font-semibold rounded transition-colors ${
                      activeTab === 'excluded'
                        ? 'bg-white text-amber-700 shadow-xs border border-slate-200'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    <AlertTriangle className="h-3.5 w-3.5 text-amber-600" />
                    Excluded Candidates ({exportData.excluded_candidates.length})
                  </button>
                )}
              </div>

              <div className="p-3">
                {/* Tab 1: Exported Candidates */}
                {activeTab === 'exported' && (
                  <div className="space-y-2 max-h-72 overflow-y-auto">
                    {exportData.exported_candidates.length === 0 ? (
                      <p className="text-xs text-slate-500 py-4 text-center">No candidates in export list.</p>
                    ) : (
                      exportData.exported_candidates.map((cand) => {
                        const isExpanded = expandedCandidateId === cand.candidate_id;
                        return (
                          <div
                            key={cand.candidate_id}
                            className="border border-slate-200 rounded p-2 text-xs bg-white hover:bg-slate-50/60 transition-colors"
                          >
                            <div
                              className="flex items-center justify-between cursor-pointer"
                              onClick={() => toggleExpandCandidate(cand.candidate_id)}
                            >
                              <div className="flex items-center gap-2">
                                {isExpanded ? (
                                  <ChevronDown className="h-3.5 w-3.5 text-slate-400" />
                                ) : (
                                  <ChevronRight className="h-3.5 w-3.5 text-slate-400" />
                                )}
                                <span className="font-mono font-semibold text-slate-800">
                                  {cand.candidate_id}
                                </span>
                                <Badge variant="secondary" className="font-mono text-[10px]">
                                  {cand.sequence_length} AA
                                </Badge>
                                {cand.identical_to_target && (
                                  <Badge variant="outline" className="text-[10px] text-amber-700 border-amber-200 bg-amber-50">
                                    Native Target Match
                                  </Badge>
                                )}
                              </div>
                              <div className="flex items-center gap-2 text-slate-400 text-[11px]">
                                <span>Models: {cand.source_models.join(', ') || 'N/A'}</span>
                              </div>
                            </div>

                            {isExpanded && (
                              <div className="mt-2 pt-2 border-t border-slate-100 space-y-1.5 text-[11px]">
                                <div>
                                  <span className="text-slate-400 block">Sequence SHA-256:</span>
                                  <code className="font-mono text-slate-700 bg-slate-50 px-1 py-0.5 rounded text-[10px] break-all">
                                    {cand.sequence_sha256}
                                  </code>
                                </div>
                                <div>
                                  <span className="text-slate-400 block">Amino Acid Sequence:</span>
                                  <code className="font-mono text-indigo-900 bg-indigo-50/40 p-1.5 rounded block text-[10px] break-all leading-relaxed">
                                    {cand.sequence}
                                  </code>
                                </div>
                                {Object.keys(cand.model_scores).length > 0 && (
                                  <div>
                                    <span className="text-slate-400 block">Model Scores:</span>
                                    <div className="flex flex-wrap gap-2 mt-0.5">
                                      {Object.entries(cand.model_scores).map(([model, score]) => (
                                        <span key={model} className="font-mono bg-slate-100 px-1.5 py-0.5 rounded text-[10px] text-slate-700">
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

                {/* Tab 2: Excluded Candidates */}
                {activeTab === 'excluded' && (
                  <div className="space-y-2 max-h-72 overflow-y-auto">
                    {exportData.excluded_candidates.map((exc) => (
                      <div
                        key={exc.candidate_id}
                        className="border border-amber-200 bg-amber-50/40 rounded p-2 text-xs space-y-1"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-mono font-semibold text-slate-800">
                            {exc.candidate_id}
                          </span>
                          <Badge variant="outline" className="text-[10px] border-amber-300 text-amber-800 bg-amber-100/60">
                            Excluded
                          </Badge>
                        </div>
                        <p className="text-[11px] text-amber-900">
                          <strong>Reason:</strong> {exc.reason}
                        </p>
                        {exc.sequence && (
                          <code className="font-mono text-[10px] text-slate-600 truncate block bg-white/70 p-1 rounded border border-amber-200/50">
                            {exc.sequence}
                          </code>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>

            {/* Scientific Workflow Guidance Notice */}
            <div className="p-3.5 rounded-lg border border-indigo-200 bg-indigo-50/50 space-y-2 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-semibold text-indigo-900 flex items-center gap-1.5">
                  <ExternalLink className="h-4 w-4 text-indigo-600" />
                  Next Step: Remote ESMFold Execution in Google Colab
                </span>
                <span className="text-[11px] text-indigo-600 font-mono">
                  Created: {new Date(exportData.created_at).toLocaleTimeString()}
                </span>
              </div>
              <p className="text-slate-600 leading-relaxed text-[11px]">
                1. Click <strong>Download Export ZIP</strong> above to retrieve <code>{exportData.export_zip_filename}</code>.
              </p>
              <p className="text-slate-600 leading-relaxed text-[11px]">
                2. Open the official ProteoNova ESMFold batch notebook in Google Colab, connect a GPU runtime, and run the pipeline cells with this ZIP package.
              </p>
              <p className="text-slate-600 leading-relaxed text-[11px]">
                3. Once Colab completes folding, download the resulting structures ZIP archive and return to this page to import coordinates in <strong>Step 4H-2B</strong>.
              </p>
              <div className="pt-1 border-t border-indigo-200/60 flex items-center gap-2 text-[11px] text-indigo-800">
                <ShieldCheck className="h-3.5 w-3.5 text-indigo-600 shrink-0" />
                <span>
                  <strong>Scientific Safeguard:</strong> Exporting packages sequence inputs only. ESMFold 3D coordinates are NOT yet predicted until you execute the Colab notebook.
                </span>
              </div>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
};

export default ColabExportCard;
