import React, { useState, useEffect } from 'react';
import { useQuery, useMutation } from '@tanstack/react-query';
import { getStructureChains, processStructure } from '@/services/apiServices';
import { ProcessedStructureResponse, ChainSummary } from '@/types/api';
import {
  Layers,
  Sliders,
  AlertTriangle,
  CheckCircle2,
  AlertCircle,
  Loader2,
  ArrowRight,
} from 'lucide-react';

interface ChainDiscoveryCardProps {
  structureId: string;
  modelCount: number;
  onProcessed: (response: ProcessedStructureResponse) => void;
  disabled?: boolean;
}

export const ChainDiscoveryCard: React.FC<ChainDiscoveryCardProps> = ({
  structureId,
  modelCount,
  onProcessed,
  disabled = false,
}) => {
  const [selectedChainId, setSelectedChainId] = useState<string>('');
  const [selectedModelIndex, setSelectedModelIndex] = useState<number>(0);
  const [processError, setProcessError] = useState<string | null>(null);

  const {
    data: chainData,
    isLoading: isChainsLoading,
    isError: isChainsError,
    error: chainsError,
  } = useQuery({
    queryKey: ['structure-chains', structureId],
    queryFn: () => getStructureChains(structureId),
    enabled: !!structureId,
    staleTime: 5 * 60 * 1000,
  });

  // Automatically select first discovered chain if none is valid
  useEffect(() => {
    if (chainData?.chains && chainData.chains.length > 0) {
      const firstChain = chainData.chains[0].chain_id;
      if (!selectedChainId || !chainData.chains.some((c) => c.chain_id === selectedChainId)) {
        setSelectedChainId(firstChain);
      }
    }
  }, [chainData, selectedChainId]);

  const processMutation = useMutation({
    mutationFn: () =>
      processStructure(structureId, {
        selected_chain_id: selectedChainId || null,
        model_index: selectedModelIndex,
      }),
    onSuccess: (data) => {
      setProcessError(null);
      onProcessed(data);
    },
    onError: (err: Error) => {
      setProcessError(err.message || 'Structure preprocessing failed.');
    },
  });

  const handleProcessSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setProcessError(null);

    if (!selectedChainId) {
      setProcessError('Please select a target chain before executing preprocessing.');
      return;
    }

    if (selectedModelIndex < 0 || selectedModelIndex >= modelCount) {
      setProcessError(
        `Invalid model index: ${selectedModelIndex}. Structure contains ${modelCount} models (indices 0 to ${
          modelCount - 1
        }).`
      );
      return;
    }

    processMutation.mutate();
  };

  const chains: ChainSummary[] = chainData?.chains || [];
  const selectedChainSummary = chains.find((c) => c.chain_id === selectedChainId);
  const isBusy = disabled || processMutation.isPending;

  return (
    <section
      aria-labelledby="chain-discovery-title"
      className="overflow-hidden rounded-xl border border-slate-800/90 bg-[#0b1426]/95 shadow-lg shadow-slate-950/35"
    >
      <form onSubmit={handleProcessSubmit}>
        <div className="p-5 sm:p-6 space-y-5">
          {/* Card Header */}
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div className="space-y-1">
              <div className="flex items-center gap-2.5">
                <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-teal-500/30 bg-teal-500/10 text-teal-300">
                  <Layers className="h-4 w-4" aria-hidden="true" />
                </div>
                <h2 id="chain-discovery-title" className="text-base font-semibold text-white">
                  2. Discovered Chains &amp; Preprocessing Setup
                </h2>
              </div>
              <p className="text-xs text-slate-400">
                Select target chain and PDB model index. Preprocessing extracts coordinates, validates continuity, and evaluates generator compatibility.
              </p>
            </div>

            {isChainsLoading && (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan-500/30 bg-cyan-500/10 px-3 py-1 text-xs font-medium text-cyan-200">
                <Loader2 className="h-3.5 w-3.5 animate-spin motion-reduce:animate-none" aria-hidden="true" />
                <span>Discovering Chains...</span>
              </span>
            )}
          </div>

          {/* Error fetching chains */}
          {isChainsError && (
            <div
              role="alert"
              className="flex items-start gap-3 rounded-lg border border-red-500/40 bg-red-950/40 p-3.5 text-xs text-red-100"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" aria-hidden="true" />
              <div>
                <div className="font-semibold text-red-200">Chain Discovery Failed</div>
                <div className="mt-0.5 text-red-200/90">
                  {chainsError instanceof Error
                    ? chainsError.message
                    : 'Failed to retrieve chain details from backend.'}
                </div>
              </div>
            </div>
          )}

          {/* Empty chains warning */}
          {!isChainsLoading && !isChainsError && chains.length === 0 && (
            <div
              role="status"
              className="flex items-start gap-3 rounded-lg border border-amber-500/35 bg-amber-950/35 p-3.5 text-xs text-amber-100"
            >
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" aria-hidden="true" />
              <div>
                <div className="font-semibold text-amber-200">No Protein Chains Discovered</div>
                <div className="mt-0.5 text-amber-100/90">
                  The uploaded PDB coordinate file did not yield any recognized protein chains with standard ATOM records.
                </div>
              </div>
            </div>
          )}

          {/* Accessible Chain Radio Group */}
          {!isChainsLoading && chains.length > 0 && (
            <fieldset className="space-y-2.5">
              <legend className="font-mono text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                Available Protein Chains ({chains.length})
              </legend>

              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {chains.map((chain) => {
                  const isSelected = chain.chain_id === selectedChainId;
                  return (
                    <label
                      key={chain.chain_id}
                      className={`group flex flex-col justify-between rounded-lg border p-3.5 transition-all motion-reduce:transition-none has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-cyan-400 has-[:focus-visible]:ring-offset-2 has-[:focus-visible]:ring-offset-[#0b1426] ${
                        isBusy ? 'cursor-not-allowed opacity-65' : 'cursor-pointer'
                      } ${
                        isSelected
                          ? 'border-cyan-500/60 bg-cyan-500/10 shadow-md shadow-cyan-950/30'
                          : 'border-slate-800/90 bg-[#070e1d]/90 hover:border-slate-700 hover:bg-[#091326]'
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-2">
                          <span
                            className={`rounded border px-2 py-0.5 font-mono text-sm font-bold ${
                              isSelected
                                ? 'border-cyan-500/40 bg-cyan-500/20 text-cyan-200'
                                : 'border-slate-700 bg-slate-900 text-slate-100'
                            }`}
                          >
                            Chain {chain.chain_id}
                          </span>
                          {chain.has_missing_backbone ? (
                            <span className="inline-flex items-center gap-1 rounded border border-amber-500/35 bg-amber-500/10 px-2 py-0.5 text-[10px] font-medium text-amber-200">
                              <AlertTriangle className="h-2.5 w-2.5" aria-hidden="true" />
                              Gaps
                            </span>
                          ) : (
                            <span className="inline-flex items-center gap-1 rounded border border-emerald-500/35 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-medium text-emerald-200">
                              <CheckCircle2 className="h-2.5 w-2.5" aria-hidden="true" />
                              Continuous
                            </span>
                          )}
                        </div>

                        <input
                          type="radio"
                          name="selected-chain"
                          value={chain.chain_id}
                          checked={isSelected}
                          onChange={() => setSelectedChainId(chain.chain_id)}
                          disabled={isBusy}
                          aria-label={`Select Chain ${chain.chain_id}, ${chain.sequence_length} residues, ${
                            chain.has_missing_backbone ? 'has backbone gaps' : 'continuous backbone'
                          }`}
                          className="h-4 w-4 accent-cyan-400 focus:outline-none"
                        />
                      </div>

                      <div className="mt-3 grid grid-cols-2 gap-2 text-xs text-slate-300">
                        <div>
                          <span className="text-slate-400">Length: </span>
                          <span className="font-mono font-semibold text-white">
                            {chain.sequence_length} AA
                          </span>
                        </div>
                        <div>
                          <span className="text-slate-400">Residues: </span>
                          <span className="font-mono font-semibold text-white">
                            {chain.num_residues}
                          </span>
                        </div>
                        {(chain.first_residue_index !== null || chain.last_residue_index !== null) && (
                          <div className="col-span-2 font-mono text-[11px] text-slate-400">
                            PDB Range: {chain.first_residue_index ?? '?'} – {chain.last_residue_index ?? '?'}
                          </div>
                        )}
                      </div>
                    </label>
                  );
                })}
              </div>
            </fieldset>
          )}

          {/* Multi-Model Selector */}
          {modelCount > 1 && (
            <div className="rounded-lg border border-slate-800/90 bg-[#070e1d]/95 p-4 space-y-2.5">
              <div className="flex items-center gap-2">
                <Sliders className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                <label htmlFor="model-select" className="text-xs font-semibold text-white">
                  Multi-Model PDB Selection
                </label>
              </div>
              <p className="text-xs leading-relaxed text-slate-400">
                This structure contains {modelCount} models. Select which 0-based model index to extract coordinates from:
              </p>
              <div className="flex flex-wrap items-center gap-3">
                <select
                  id="model-select"
                  value={selectedModelIndex}
                  onChange={(e) => setSelectedModelIndex(Number(e.target.value))}
                  disabled={isBusy}
                  className="w-full sm:w-52 rounded-lg border border-slate-700 bg-[#0b1426] px-3 py-2 text-xs text-slate-100 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#070e1d]"
                >
                  {Array.from({ length: modelCount }, (_, i) => (
                    <option key={i} value={i}>
                      Model {i} (Index {i})
                    </option>
                  ))}
                </select>
                <span className="font-mono text-[11px] text-slate-400">0-based index</span>
              </div>
            </div>
          )}

          {/* Preprocess Error Alert */}
          {processError && (
            <div
              role="alert"
              className="flex items-start gap-3 rounded-lg border border-red-500/40 bg-red-950/40 p-3.5 text-xs text-red-100"
            >
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" aria-hidden="true" />
              <div>
                <div className="font-semibold text-red-200">Preprocessing Failed</div>
                <div className="mt-0.5 text-red-200/90">{processError}</div>
              </div>
            </div>
          )}
        </div>

        {/* Responsive Card Footer */}
        <div className="flex flex-col gap-3 border-t border-slate-800/80 bg-[#070e1d]/90 p-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <div className="text-xs text-slate-300">
            Target:{' '}
            <span className="font-mono font-semibold text-cyan-300">
              Chain {selectedChainId || 'None'}
            </span>{' '}
            <span className="text-slate-600">|</span> Model Index:{' '}
            <span className="font-mono font-semibold text-white">{selectedModelIndex}</span>
            {selectedChainSummary && (
              <span className="ml-2 font-mono text-slate-400">
                ({selectedChainSummary.sequence_length} AA)
              </span>
            )}
          </div>

          <button
            type="submit"
            disabled={isBusy || !selectedChainId || isChainsLoading}
            className="inline-flex w-full sm:w-auto items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-cyan-500 to-teal-500 px-5 py-2.5 text-xs font-semibold text-slate-950 shadow-md shadow-cyan-950/40 transition-all hover:from-cyan-400 hover:to-teal-400 disabled:cursor-not-allowed disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#070e1d] motion-reduce:transition-none"
          >
            {processMutation.isPending ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin motion-reduce:animate-none" aria-hidden="true" />
                <span>Preprocessing Backbone...</span>
              </>
            ) : (
              <>
                <span>Execute Preprocessing Pipeline</span>
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </>
            )}
          </button>
        </div>
      </form>
    </section>
  );
};

export default ChainDiscoveryCard;
