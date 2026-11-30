import React, { useState, useEffect } from 'react';
import { useQuery, useMutation } from '@tanstack/react-query';
import { getStructureChains, processStructure } from '@/services/apiServices';
import { ProcessedStructureResponse, ChainSummary } from '@/types/api';
import { Card, CardHeader, CardTitle, CardDescription, CardContent, CardFooter } from '@/components/ui/Card';
import { Button } from '@/components/ui/Button';
import { Badge } from '@/components/ui/Badge';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';
import { Layers, Sliders, AlertTriangle, CheckCircle2, AlertCircle, Loader2, ArrowRight } from 'lucide-react';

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

  // Query chain discovery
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

  // Automatically select the first chain once discovered if none is currently selected
  useEffect(() => {
    if (chainData?.chains && chainData.chains.length > 0) {
      const firstChain = chainData.chains[0].chain_id;
      if (!selectedChainId || !chainData.chains.some((c) => c.chain_id === selectedChainId)) {
        setSelectedChainId(firstChain);
      }
    }
  }, [chainData, selectedChainId]);

  // Mutation for preprocessing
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
      setProcessError(`Invalid model index: ${selectedModelIndex}. Structure contains ${modelCount} models (indices 0 to ${modelCount - 1}).`);
      return;
    }

    processMutation.mutate();
  };

  const chains: ChainSummary[] = chainData?.chains || [];
  const selectedChainSummary = chains.find((c) => c.chain_id === selectedChainId);

  return (
    <Card className="border-slate-200 shadow-sm">
      <CardHeader>
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Layers className="h-5 w-5 text-blue-600" />
            <CardTitle className="text-base font-semibold">2. Discovered Chains & Preprocessing Setup</CardTitle>
          </div>
          {isChainsLoading && (
            <Badge variant="secondary" className="gap-1 animate-pulse">
              <Loader2 className="h-3 w-3 animate-spin" />
              Discovering Chains...
            </Badge>
          )}
        </div>
        <CardDescription>
          Select target chain and PDB model index. Preprocessing extracts coordinates, validates continuity, and tests generator compatibility.
        </CardDescription>
      </CardHeader>

      <CardContent className="space-y-4">
        {/* Error fetching chains */}
        {isChainsError && (
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertTitle>Chain Discovery Failed</AlertTitle>
            <AlertDescription>
              {chainsError instanceof Error ? chainsError.message : 'Failed to retrieve chain details from backend.'}
            </AlertDescription>
          </Alert>
        )}

        {/* Empty chains warning */}
        {!isChainsLoading && !isChainsError && chains.length === 0 && (
          <Alert variant="warning">
            <AlertTriangle className="h-4 w-4" />
            <AlertTitle>No Protein Chains Discovered</AlertTitle>
            <AlertDescription>
              The uploaded PDB coordinate file did not yield any recognized protein chains with standard ATOM records.
            </AlertDescription>
          </Alert>
        )}

        {/* Chain Selection Grid */}
        {!isChainsLoading && chains.length > 0 && (
          <div className="space-y-2">
            <label className="text-xs font-semibold uppercase tracking-wider text-slate-500 block">
              Available Protein Chains ({chains.length})
            </label>
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
              {chains.map((chain) => {
                const isSelected = chain.chain_id === selectedChainId;
                return (
                  <div
                    key={chain.chain_id}
                    onClick={() => !disabled && !processMutation.isPending && setSelectedChainId(chain.chain_id)}
                    className={`p-3 rounded-lg border transition-all cursor-pointer ${
                      isSelected
                        ? 'border-blue-600 bg-blue-50/40 shadow-xs ring-1 ring-blue-500'
                        : 'border-slate-200 bg-white hover:border-slate-300 hover:bg-slate-50/60'
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-sm font-bold text-slate-900 bg-slate-100 rounded px-2 py-0.5 border border-slate-200">
                          Chain {chain.chain_id}
                        </span>
                        {chain.has_missing_backbone ? (
                          <Badge variant="warning" className="text-[10px] px-1.5 py-0 gap-0.5">
                            <AlertTriangle className="h-2.5 w-2.5" />
                            Gaps
                          </Badge>
                        ) : (
                          <Badge variant="success" className="text-[10px] px-1.5 py-0 gap-0.5">
                            <CheckCircle2 className="h-2.5 w-2.5" />
                            Continuous
                          </Badge>
                        )}
                      </div>
                      <input
                        type="radio"
                        name="selected-chain"
                        checked={isSelected}
                        onChange={() => setSelectedChainId(chain.chain_id)}
                        disabled={disabled || processMutation.isPending}
                        className="h-4 w-4 text-blue-600 border-slate-300 focus:ring-blue-500"
                      />
                    </div>

                    <div className="mt-2.5 grid grid-cols-2 gap-1 text-[11px] text-slate-600">
                      <div>
                        <span className="text-slate-400">Sequence Len:</span>{' '}
                        <span className="font-semibold text-slate-800">{chain.sequence_length}</span>
                      </div>
                      <div>
                        <span className="text-slate-400">Residues:</span>{' '}
                        <span className="font-semibold text-slate-800">{chain.num_residues}</span>
                      </div>
                      {(chain.first_residue_index !== null || chain.last_residue_index !== null) && (
                        <div className="col-span-2 text-slate-400 text-[10px]">
                          PDB Index Range: {chain.first_residue_index ?? '?'} - {chain.last_residue_index ?? '?'}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* Model Index Selection */}
        {modelCount > 1 && (
          <div className="rounded-md border border-slate-200 bg-slate-50/80 p-3.5 space-y-2">
            <div className="flex items-center gap-2">
              <Sliders className="h-4 w-4 text-slate-600" />
              <label htmlFor="model-select" className="text-xs font-semibold text-slate-800">
                Multi-Model PDB Selection
              </label>
            </div>
            <p className="text-xs text-slate-500 leading-relaxed">
              This structure contains {modelCount} models. Select which model index to extract coordinates from:
            </p>
            <div className="flex items-center gap-3">
              <select
                id="model-select"
                value={selectedModelIndex}
                onChange={(e) => setSelectedModelIndex(Number(e.target.value))}
                disabled={disabled || processMutation.isPending}
                className="block w-48 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 shadow-xs focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
              >
                {Array.from({ length: modelCount }, (_, i) => (
                  <option key={i} value={i}>
                    Model {i} (Index {i})
                  </option>
                ))}
              </select>
              <span className="text-xs text-slate-400 font-mono">0-based index</span>
            </div>
          </div>
        )}

        {/* Preprocess Error Alert */}
        {processError && (
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertTitle>Preprocessing Failed</AlertTitle>
            <AlertDescription>{processError}</AlertDescription>
          </Alert>
        )}
      </CardContent>

      <CardFooter className="flex items-center justify-between border-t border-slate-100 bg-slate-50/50 p-4">
        <div className="text-xs text-slate-500">
          Target:{' '}
          <span className="font-semibold text-slate-800">
            Chain {selectedChainId || 'None'}
          </span>{' '}
          | Model Index: <span className="font-semibold text-slate-800">{selectedModelIndex}</span>
          {selectedChainSummary && (
            <span className="ml-2 text-slate-400">({selectedChainSummary.sequence_length} AA)</span>
          )}
        </div>

        <Button
          type="button"
          onClick={handleProcessSubmit}
          disabled={disabled || !selectedChainId || isChainsLoading || processMutation.isPending}
          className="gap-2 bg-blue-600 hover:bg-blue-700 text-white font-medium text-xs h-9 px-4"
        >
          {processMutation.isPending ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              Preprocessing Backbone...
            </>
          ) : (
            <>
              Execute Preprocessing Pipeline
              <ArrowRight className="h-4 w-4" />
            </>
          )}
        </Button>
      </CardFooter>
    </Card>
  );
};
