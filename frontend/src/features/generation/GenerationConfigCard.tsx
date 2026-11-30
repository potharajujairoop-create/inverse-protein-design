import React, { useState } from 'react';
import { ProcessedStructureResponse } from '@/types/api';
import { Card, CardHeader, CardTitle, CardDescription, CardContent, CardFooter } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';
import {
  Cpu,
  Sliders,
  CheckCircle2,
  XCircle,
  Copy,
  Check,
  AlertTriangle,
  Loader2,
  Info,
  Clock,
  Sparkles,
} from 'lucide-react';

interface GenerationConfigCardProps {
  structure: ProcessedStructureResponse;
  onSubmit: (params: { num_sequences_per_model: number; temperature: number; seed?: number }) => void;
  isGenerating: boolean;
  error: Error | null;
}

export const GenerationConfigCard: React.FC<GenerationConfigCardProps> = ({
  structure,
  onSubmit,
  isGenerating,
  error,
}) => {
  const [numSequences, setNumSequences] = useState<number>(1);
  const [temperature, setTemperature] = useState<number>(1.0);
  const [seedInput, setSeedInput] = useState<string>('');
  const [copiedTarget, setCopiedTarget] = useState<boolean>(false);
  const [showFullTarget, setShowFullTarget] = useState<boolean>(false);

  const handleCopyTarget = () => {
    if (structure.extracted_sequence) {
      navigator.clipboard.writeText(structure.extracted_sequence);
      setCopiedTarget(true);
      setTimeout(() => setCopiedTarget(false), 2000);
    }
  };

  const handleFormSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (isGenerating) return;

    let parsedSeed: number | undefined = undefined;
    if (seedInput.trim() !== '') {
      const parsed = parseInt(seedInput.trim(), 10);
      if (!isNaN(parsed)) {
        parsedSeed = parsed;
      }
    }

    onSubmit({
      num_sequences_per_model: numSequences,
      temperature: temperature,
      seed: parsedSeed,
    });
  };

  const isFormValid =
    numSequences >= 1 &&
    numSequences <= 100 &&
    temperature > 0.0 &&
    temperature <= 5.0 &&
    !isGenerating;

  return (
    <Card className="border-slate-200 shadow-sm">
      <CardHeader className="border-b border-slate-100 bg-slate-50/50 pb-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="flex items-center gap-2">
            <Sliders className="h-5 w-5 text-blue-600" />
            <div>
              <CardTitle className="text-base font-semibold">
                1. Baseline Sequence Generation Configuration
              </CardTitle>
              <CardDescription className="text-xs mt-0.5">
                Configure sampling parameters for multi-model inverse folding across ProteinSolver, ProteinMPNN, and ESM-IF1.
              </CardDescription>
            </div>
          </div>
          <Badge variant="navy" className="self-start sm:self-auto text-xs px-2.5 py-1">
            Target: Chain {structure.selected_chain}
          </Badge>
        </div>

        {/* Structure Context Summary */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mt-4 pt-3 border-t border-slate-200 text-xs">
          <div>
            <span className="text-slate-400 block text-[11px]">Structure ID:</span>
            <span className="font-mono font-medium text-slate-800 truncate block" title={structure.structure_id}>
              {structure.structure_id}
            </span>
          </div>
          <div>
            <span className="text-slate-400 block text-[11px]">Selected Chain:</span>
            <span className="font-mono font-bold text-slate-800">Chain {structure.selected_chain}</span>
          </div>
          <div>
            <span className="text-slate-400 block text-[11px]">Model Index:</span>
            <span className="font-semibold text-slate-800">Model {structure.model_id}</span>
          </div>
          <div>
            <span className="text-slate-400 block text-[11px]">Native Length:</span>
            <span className="font-bold text-slate-800">{structure.sequence_length} AA</span>
          </div>
        </div>

        {/* Model Compatibility Flags */}
        <div className="flex flex-wrap items-center gap-2 pt-3 text-xs">
          <span className="text-slate-500 font-medium text-[11px]">Model Readiness:</span>
          <Badge
            variant={structure.proteinsolver_compatible ? 'success' : 'destructive'}
            className="text-[11px] gap-1"
          >
            {structure.proteinsolver_compatible ? (
              <CheckCircle2 className="h-3 w-3" />
            ) : (
              <XCircle className="h-3 w-3" />
            )}
            ProteinSolver: {structure.proteinsolver_status?.compatible ? 'Ready' : 'Incompatible'}
          </Badge>
          <Badge
            variant={structure.proteinmpnn_compatible ? 'success' : 'destructive'}
            className="text-[11px] gap-1"
          >
            {structure.proteinmpnn_compatible ? (
              <CheckCircle2 className="h-3 w-3" />
            ) : (
              <XCircle className="h-3 w-3" />
            )}
            ProteinMPNN: {structure.proteinmpnn_status?.compatible ? 'Ready' : 'Incompatible'}
          </Badge>
          <Badge
            variant={structure.esmif1_compatible ? 'success' : 'destructive'}
            className="text-[11px] gap-1"
          >
            {structure.esmif1_compatible ? (
              <CheckCircle2 className="h-3 w-3" />
            ) : (
              <XCircle className="h-3 w-3" />
            )}
            ESM-IF1: {structure.esmif1_status?.compatible ? 'Ready' : 'Incompatible'}
          </Badge>
        </div>
      </CardHeader>

      <form onSubmit={handleFormSubmit}>
        <CardContent className="space-y-6 pt-5">
          {/* Target Sequence Accordion / Preview */}
          <div className="rounded-md border border-slate-200 bg-slate-50/70 p-3 space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-700 flex items-center gap-1.5">
                Target Backbone Sequence ({structure.sequence_length} AA)
              </span>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setShowFullTarget(!showFullTarget)}
                  className="h-6 text-[11px] px-2 text-slate-500 hover:text-slate-800"
                >
                  {showFullTarget ? 'Collapse Sequence' : 'Expand Sequence'}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={handleCopyTarget}
                  className="h-6 text-[11px] px-2 gap-1"
                >
                  {copiedTarget ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
                  {copiedTarget ? 'Copied' : 'Copy'}
                </Button>
              </div>
            </div>
            <div
              className={`font-mono text-xs text-slate-800 break-all leading-relaxed select-all bg-white p-2.5 rounded border border-slate-200 ${
                showFullTarget ? 'max-h-60 overflow-y-auto' : 'max-h-16 overflow-hidden'
              }`}
            >
              {structure.extracted_sequence}
            </div>
          </div>

          {/* Tri-Model Automatic Orchestrator Architecture Notice */}
          <Alert variant="info" className="bg-sky-50/70 border-sky-200 text-sky-950">
            <Cpu className="h-4 w-4 text-sky-700 mt-0.5" />
            <AlertTitle className="text-xs font-semibold text-sky-900">
              Automated Tri-Model Pipeline
            </AlertTitle>
            <AlertDescription className="text-xs space-y-1 text-sky-800 leading-relaxed">
              <p>
                The backend orchestrator executes <strong>ProteinSolver</strong> (graph convolution network),{' '}
                <strong>ProteinMPNN</strong> (message passing neural network), and <strong>ESM-IF1</strong>{' '}
                (invariant coordinate transformer) sequentially in a single unified pipeline.
              </p>
              <p className="text-[11px] text-sky-700">
                All three generators execute automatically based on structure compatibility. Raw candidate sequences
                are subsequently deduplicated by SHA-256 sequence hash while preserving multi-model provenance.
              </p>
            </AlertDescription>
          </Alert>

          {/* Parameter Form Grid */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
            {/* 1. Num Sequences Per Model */}
            <div className="space-y-1.5">
              <label htmlFor="numSequences" className="block text-xs font-semibold text-slate-800">
                Sequences Per Model <span className="text-red-500">*</span>
              </label>
              <input
                id="numSequences"
                type="number"
                min={1}
                max={100}
                step={1}
                value={numSequences}
                onChange={(e) => setNumSequences(Math.max(1, Math.min(100, parseInt(e.target.value, 10) || 1)))}
                disabled={isGenerating}
                className="w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 shadow-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 disabled:opacity-50"
              />
              <p className="text-[11px] text-slate-500 leading-tight">
                Range: 1 – 100. Up to {numSequences * 3} raw candidates across 3 generators prior to deduplication.
              </p>
            </div>

            {/* 2. Temperature */}
            <div className="space-y-1.5">
              <label htmlFor="temperature" className="block text-xs font-semibold text-slate-800">
                Sampling Temperature <span className="text-red-500">*</span>
              </label>
              <input
                id="temperature"
                type="number"
                min={0}
                max={5.0}
                step={0.01}
                value={temperature}
                onChange={(e) => {
                  const val = parseFloat(e.target.value);
                  setTemperature(isNaN(val) ? 0 : val);
                }}
                disabled={isGenerating}
                className="w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 shadow-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 disabled:opacity-50"
              />
              <p className="text-[11px] text-slate-500 leading-tight">
                Softmax scaling (&gt; 0.0 – 5.0). Lower (&lt; 1.0) favors consensus; higher (&gt; 1.0) increases diversity.
              </p>
            </div>

            {/* 3. Optional Seed */}
            <div className="space-y-1.5">
              <label htmlFor="seedInput" className="block text-xs font-semibold text-slate-800">
                Random Seed <span className="text-slate-400 font-normal">(Optional)</span>
              </label>
              <input
                id="seedInput"
                type="text"
                placeholder="e.g. 42 (optional deterministic seed)"
                value={seedInput}
                onChange={(e) => setSeedInput(e.target.value.replace(/[^0-9-]/g, ''))}
                disabled={isGenerating}
                className="w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 shadow-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500 disabled:opacity-50"
              />
              <p className="text-[11px] text-slate-500 leading-tight">
                Integer seed for reproducible sampling across stochastic generators.
              </p>
            </div>
          </div>

          {/* Synchronous CPU Execution Notice */}
          <div className="rounded-md border border-amber-200 bg-amber-50/60 p-3 flex gap-2.5 items-start">
            <Clock className="h-4 w-4 text-amber-600 mt-0.5 shrink-0" />
            <div className="text-xs text-amber-800 space-y-0.5">
              <span className="font-semibold block text-amber-900">Synchronous CPU Inference Duration</span>
              <p className="leading-relaxed">
                Sequence generation runs sequentially on the backend CPU. For a target of length {structure.sequence_length} AA,
                execution typically takes <strong>30 to 90 seconds</strong>. The frontend timeout is configured to 120 seconds.
                Please do not refresh or navigate away while inference is active.
              </p>
            </div>
          </div>

          {/* Error Banner */}
          {error && (
            <Alert variant="destructive">
              <AlertTriangle className="h-4 w-4" />
              <AlertTitle>Generation Request Failed</AlertTitle>
              <AlertDescription className="text-xs space-y-1">
                <p>{error.message}</p>
                {error.message.includes('404') && (
                  <p className="text-[11px] text-red-600">
                    The preprocessed coordinate cache for structure ID <code>{structure.structure_id}</code> may have
                    expired from backend memory. Please return to Structure Intake and re-preprocess the structure.
                  </p>
                )}
              </AlertDescription>
            </Alert>
          )}

          {/* Active Generation Indeterminate Loading State */}
          {isGenerating && (
            <div className="rounded-lg border border-blue-200 bg-blue-50/70 p-4 space-y-3">
              <div className="flex items-center gap-3">
                <Loader2 className="h-5 w-5 animate-spin text-blue-600 shrink-0" />
                <div>
                  <h4 className="text-xs font-semibold text-blue-900">
                    Executing Multi-Model Baseline Generation on CPU...
                  </h4>
                  <p className="text-[11px] text-blue-700 mt-0.5">
                    Generating {numSequences} sequence(s) per model across ProteinSolver, ProteinMPNN, and ESM-IF1 (Temperature: {temperature}).
                  </p>
                </div>
              </div>
              <div className="w-full bg-blue-100 rounded-full h-1.5 overflow-hidden">
                <div className="bg-blue-600 h-1.5 rounded-full animate-pulse w-full" />
              </div>
              <p className="text-[11px] text-blue-600 italic">
                Inference in progress. Candidate aggregation and SHA-256 deduplication will execute immediately upon model completion.
              </p>
            </div>
          )}
        </CardContent>

        <CardFooter className="border-t border-slate-100 bg-slate-50/50 px-6 py-3.5 flex items-center justify-between">
          <div className="text-[11px] text-slate-500 flex items-center gap-1.5">
            <Info className="h-3.5 w-3.5 text-slate-400" />
            <span>Endpoint: <code>POST /api/generation/baseline</code></span>
          </div>

          <Button
            type="submit"
            disabled={!isFormValid}
            className="gap-2 bg-blue-600 hover:bg-blue-700 text-white text-xs h-9 px-5 shadow-sm"
          >
            {isGenerating ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Generating Sequences...
              </>
            ) : (
              <>
                <Sparkles className="h-4 w-4" />
                Launch Baseline Generation
              </>
            )}
          </Button>
        </CardFooter>
      </form>
    </Card>
  );
};

export default GenerationConfigCard;