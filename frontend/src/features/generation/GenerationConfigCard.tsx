import React, { useState, useEffect, useRef } from 'react';
import { ProcessedStructureResponse } from '@/types/api';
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
  ChevronDown,
  ChevronUp,
} from 'lucide-react';

interface GenerationConfigCardProps {
  structure: ProcessedStructureResponse;
  onSubmit: (params: { num_sequences_per_model: number; temperature: number; seed?: number }) => void;
  isGenerating: boolean;
  error: Error | null;
}

function validateNumSequences(raw: string): { valid: boolean; value?: number; error?: string } {
  const trimmed = raw.trim();
  if (!trimmed) {
    return { valid: false, error: 'Enter an integer from 1 to 100.' };
  }
  if (!/^\d+$/.test(trimmed)) {
    return { valid: false, error: 'Sequences per model must be a whole integer between 1 and 100.' };
  }
  const num = Number(trimmed);
  if (!Number.isInteger(num) || num < 1 || num > 100) {
    return { valid: false, error: 'Sequences per model must be between 1 and 100.' };
  }
  return { valid: true, value: num };
}

function validateTemperature(raw: string): { valid: boolean; value?: number; error?: string } {
  const trimmed = raw.trim();
  if (!trimmed) {
    return { valid: false, error: 'Enter a temperature greater than 0.01 up to 5.0.' };
  }
  const num = Number(trimmed);
  if (!Number.isFinite(num) || num <= 0.01 || num > 5.0) {
    return {
      valid: false,
      error: 'Temperature must be strictly greater than 0.01 and at most 5.0.',
    };
  }
  return { valid: true, value: num };
}

function validateSeed(raw: string): { valid: boolean; value?: number; error?: string } {
  const trimmed = raw.trim();
  if (trimmed === '') {
    return { valid: true, value: undefined };
  }
  if (!/^-?\d+$/.test(trimmed)) {
    return {
      valid: false,
      error: 'Random seed must be a valid signed integer (e.g. 42) or left empty.',
    };
  }
  const num = Number(trimmed);
  if (!Number.isSafeInteger(num)) {
    return {
      valid: false,
      error: 'Random seed is outside the supported safe integer range.',
    };
  }
  return { valid: true, value: num };
}

export const GenerationConfigCard: React.FC<GenerationConfigCardProps> = ({
  structure,
  onSubmit,
  isGenerating,
  error,
}) => {
  const [numSequencesInput, setNumSequencesInput] = useState<string>('1');
  const [numSeqTouched, setNumSeqTouched] = useState<boolean>(false);

  const [temperatureInput, setTemperatureInput] = useState<string>('1.0');
  const [tempTouched, setTempTouched] = useState<boolean>(false);

  const [seedInput, setSeedInput] = useState<string>('');
  const [seedTouched, setSeedTouched] = useState<boolean>(false);

  const [copyStatus, setCopyStatus] = useState<'idle' | 'copied' | 'error'>('idle');
  const [showFullTarget, setShowFullTarget] = useState<boolean>(false);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const scheduleCopyReset = () => {
    if (copyTimerRef.current !== null) {
      window.clearTimeout(copyTimerRef.current);
    }
    copyTimerRef.current = window.setTimeout(() => {
      setCopyStatus('idle');
      copyTimerRef.current = null;
    }, 2200);
  };

  const handleCopyTarget = async () => {
    if (!structure.extracted_sequence) return;
    try {
      if (!navigator.clipboard || typeof navigator.clipboard.writeText !== 'function') {
        throw new Error('Clipboard API unavailable');
      }
      await navigator.clipboard.writeText(structure.extracted_sequence);
      setCopyStatus('copied');
      scheduleCopyReset();
    } catch {
      setCopyStatus('error');
      scheduleCopyReset();
    }
  };

  const numSeqValidation = validateNumSequences(numSequencesInput);
  const tempValidation = validateTemperature(temperatureInput);
  const seedValidation = validateSeed(seedInput);

  const isFormValid =
    numSeqValidation.valid &&
    tempValidation.valid &&
    seedValidation.valid &&
    !isGenerating;

  const handleFormSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setNumSeqTouched(true);
    setTempTouched(true);
    setSeedTouched(true);

    if (
      isGenerating ||
      !numSeqValidation.valid ||
      numSeqValidation.value === undefined ||
      !tempValidation.valid ||
      tempValidation.value === undefined ||
      !seedValidation.valid
    ) {
      return;
    }

    onSubmit({
      num_sequences_per_model: numSeqValidation.value,
      temperature: tempValidation.value,
      seed: seedValidation.value,
    });
  };

  const showNumSeqError = numSeqTouched && !numSeqValidation.valid;
  const showTempError = tempTouched && !tempValidation.valid;
  const showSeedError = (seedTouched || seedInput.trim() !== '') && !seedValidation.valid;

  const modelReadiness = [
    {
      name: 'ProteinSolver',
      compatible: Boolean(structure.proteinsolver_compatible),
    },
    {
      name: 'ProteinMPNN',
      compatible: Boolean(structure.proteinmpnn_compatible),
    },
    {
      name: 'ESM-IF1',
      compatible: Boolean(structure.esmif1_compatible),
    },
  ];

  const previewCandidateCount = numSeqValidation.valid && numSeqValidation.value
    ? numSeqValidation.value * 3
    : null;

  return (
    <section
      aria-labelledby="gen-config-title"
      className="overflow-hidden rounded-xl border border-slate-800/90 bg-[#0b1426]/95 shadow-lg shadow-slate-950/35"
    >
      {/* Header & Target Structure Summary */}
      <div className="border-b border-slate-800/80 bg-[#070e1d]/90 p-5 sm:p-6 space-y-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-2.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-cyan-500/30 bg-cyan-500/10 text-cyan-300">
              <Sliders className="h-4 w-4" aria-hidden="true" />
            </div>
            <div>
              <h2 id="gen-config-title" className="text-base font-semibold text-white">
                1. Baseline Sequence Generation Configuration
              </h2>
              <p className="mt-0.5 text-xs text-slate-400">
                Configure shared sampling parameters for multi-model inverse folding across ProteinSolver, ProteinMPNN, and ESM-IF1.
              </p>
            </div>
          </div>
          <span className="self-start sm:self-auto rounded-md border border-cyan-500/35 bg-cyan-500/15 px-3 py-1 font-mono text-xs font-semibold text-cyan-200">
            Target: Chain {structure.selected_chain}
          </span>
        </div>

        <div className="grid grid-cols-2 gap-3 border-t border-slate-800/80 pt-3.5 text-xs sm:grid-cols-4">
          <div>
            <span className="block text-[11px] text-slate-400">Structure ID</span>
            <span
              className="mt-0.5 block truncate font-mono font-medium text-cyan-200"
              title={structure.structure_id}
            >
              {structure.structure_id}
            </span>
          </div>
          <div>
            <span className="block text-[11px] text-slate-400">Selected Chain</span>
            <span className="mt-0.5 block font-mono font-bold text-white">
              Chain {structure.selected_chain}
            </span>
          </div>
          <div>
            <span className="block text-[11px] text-slate-400">Model Index</span>
            <span className="mt-0.5 block font-mono font-semibold text-white">
              Model {structure.model_id}
            </span>
          </div>
          <div>
            <span className="block text-[11px] text-slate-400">Native Length</span>
            <span className="mt-0.5 block font-mono font-bold text-white">
              {structure.sequence_length} AA
            </span>
          </div>
        </div>

        {/* Model Compatibility Badges */}
        <div className="flex flex-wrap items-center gap-2 pt-1 text-xs">
          <span className="text-[11px] font-medium text-slate-400">Model Readiness:</span>
          {modelReadiness.map((model) => (
            <span
              key={model.name}
              className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                model.compatible
                  ? 'border-emerald-500/35 bg-emerald-500/10 text-emerald-200'
                  : 'border-red-500/40 bg-red-500/15 text-red-200'
              }`}
            >
              {model.compatible ? (
                <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
              ) : (
                <XCircle className="h-3 w-3" aria-hidden="true" />
              )}
              <span>
                {model.name}: {model.compatible ? 'Compatible' : 'Incompatible'}
              </span>
            </span>
          ))}
        </div>
      </div>

      <form onSubmit={handleFormSubmit} noValidate>
        <div className="p-5 sm:p-6 space-y-6">
          {/* B. Target FASTA Sequence Preview */}
          <div className="rounded-lg border border-slate-800/90 bg-[#070e1d]/95 p-4 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="font-mono text-xs font-semibold uppercase tracking-wider text-slate-200">
                Target Backbone Sequence ({structure.sequence_length} AA)
              </span>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => setShowFullTarget((prev) => !prev)}
                  aria-expanded={showFullTarget}
                  className="inline-flex min-h-[34px] items-center gap-1 rounded-md border border-slate-800 bg-[#0b1426] px-2.5 py-1 text-xs text-slate-300 transition-colors hover:border-cyan-500/40 hover:text-cyan-200 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  {showFullTarget ? (
                    <>
                      <ChevronUp className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Collapse Sequence</span>
                    </>
                  ) : (
                    <>
                      <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>Expand Sequence</span>
                    </>
                  )}
                </button>
                <button
                  type="button"
                  onClick={handleCopyTarget}
                  disabled={!structure.extracted_sequence}
                  aria-label="Copy target backbone FASTA sequence to clipboard"
                  className="inline-flex min-h-[34px] items-center gap-1.5 rounded-md border border-slate-700 bg-[#0b1426] px-3 py-1 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 disabled:cursor-not-allowed disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                >
                  {copyStatus === 'copied' ? (
                    <>
                      <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                      <span className="text-emerald-300">Copied</span>
                    </>
                  ) : copyStatus === 'error' ? (
                    <>
                      <AlertTriangle className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                      <span className="text-amber-300">Clipboard blocked</span>
                    </>
                  ) : (
                    <>
                      <Copy className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                      <span>Copy FASTA</span>
                    </>
                  )}
                </button>
              </div>
            </div>

            <div
              tabIndex={0}
              aria-label="Target backbone amino acid sequence"
              className={`rounded-lg border border-slate-800 bg-[#040914] p-3 font-mono text-xs leading-relaxed tracking-wider text-cyan-100 break-all select-all focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                showFullTarget ? 'max-h-60 overflow-y-auto' : 'max-h-20 overflow-y-auto'
              }`}
            >
              {structure.extracted_sequence}
            </div>
            {copyStatus === 'error' && (
              <p role="status" className="text-[11px] text-amber-300">
                Clipboard write permission was denied. Select the sequence block above to copy manually.
              </p>
            )}
          </div>

          {/* C. Tri-Model Orchestration Information Notice */}
          <div className="flex items-start gap-3 rounded-lg border border-cyan-500/25 bg-[#070e1d]/95 p-4 text-xs">
            <Cpu className="mt-0.5 h-4 w-4 shrink-0 text-cyan-400" aria-hidden="true" />
            <div className="space-y-1.5 leading-relaxed">
              <div className="font-semibold text-white">Automated Tri-Model Pipeline</div>
              <p className="text-slate-300">
                The baseline orchestrator executes <strong>1. ProteinSolver</strong> (graph convolutional network),{' '}
                <strong>2. ProteinMPNN</strong> (message-passing neural network), and <strong>3. ESM-IF1</strong>{' '}
                (invariant coordinate transformer) using the shared sampling parameters below.
              </p>
              <p className="font-mono text-[11px] text-cyan-300">
                Baseline generation executes all compatible models sequentially on CPU.
              </p>
              <p className="text-[11px] text-slate-400">
                Outputs are deduplicated by canonical sequence SHA-256 while preserving each generator&apos;s raw native scores and provenance.
              </p>
            </div>
          </div>

          {/* D. Responsive 3-Column Sampling Parameters */}
          <div className="grid grid-cols-1 gap-5 md:grid-cols-3">
            {/* 1. Sequences Per Model */}
            <div className="space-y-1.5">
              <label htmlFor="numSequences" className="block text-xs font-semibold text-slate-200">
                Sequences Per Model <span className="text-red-400">*</span>
              </label>
              <input
                id="numSequences"
                type="number"
                inputMode="numeric"
                min={1}
                max={100}
                step={1}
                value={numSequencesInput}
                onChange={(e) => setNumSequencesInput(e.target.value)}
                onBlur={() => setNumSeqTouched(true)}
                disabled={isGenerating}
                aria-invalid={showNumSeqError}
                aria-describedby="numSequences-help numSequences-err"
                className={`min-h-[38px] w-full rounded-lg border bg-[#070e1d] px-3 py-2 font-mono text-xs text-white placeholder:text-slate-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 disabled:cursor-not-allowed disabled:opacity-55 ${
                  showNumSeqError ? 'border-red-500/70' : 'border-slate-700'
                }`}
              />
              {showNumSeqError ? (
                <p id="numSequences-err" role="alert" className="text-[11px] text-red-300">
                  {numSeqValidation.error}
                </p>
              ) : (
                <p id="numSequences-help" className="text-[11px] leading-relaxed text-slate-400">
                  Integer 1 – 100.
                  {previewCandidateCount !== null
                    ? ` Requests up to ${previewCandidateCount} raw sequences across 3 models before deduplication.`
                    : ''}
                </p>
              )}
            </div>

            {/* 2. Sampling Temperature */}
            <div className="space-y-1.5">
              <label htmlFor="temperature" className="block text-xs font-semibold text-slate-200">
                Sampling Temperature <span className="text-red-400">*</span>
              </label>
              <input
                id="temperature"
                type="number"
                step="0.01"
                value={temperatureInput}
                onChange={(e) => setTemperatureInput(e.target.value)}
                onBlur={() => setTempTouched(true)}
                disabled={isGenerating}
                aria-invalid={showTempError}
                aria-describedby="temperature-help temperature-err"
                className={`min-h-[38px] w-full rounded-lg border bg-[#070e1d] px-3 py-2 font-mono text-xs text-white placeholder:text-slate-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 disabled:cursor-not-allowed disabled:opacity-55 ${
                  showTempError ? 'border-red-500/70' : 'border-slate-700'
                }`}
              />
              {showTempError ? (
                <p id="temperature-err" role="alert" className="text-[11px] text-red-300">
                  {tempValidation.error}
                </p>
              ) : (
                <p id="temperature-help" className="text-[11px] leading-relaxed text-slate-400">
                  Must be greater than 0.01 and no greater than 5.0 for the shared tri-model workflow.
                </p>
              )}
            </div>

            {/* 3. Optional Random Seed */}
            <div className="space-y-1.5">
              <label htmlFor="seedInput" className="block text-xs font-semibold text-slate-200">
                Random Seed <span className="font-normal text-slate-400">(Optional)</span>
              </label>
              <input
                id="seedInput"
                type="text"
                inputMode="numeric"
                placeholder="e.g. 42 (leave blank to omit)"
                value={seedInput}
                onChange={(e) => setSeedInput(e.target.value)}
                onBlur={() => setSeedTouched(true)}
                disabled={isGenerating}
                aria-invalid={showSeedError}
                aria-describedby="seed-help seed-err"
                className={`min-h-[38px] w-full rounded-lg border bg-[#070e1d] px-3 py-2 font-mono text-xs text-white placeholder:text-slate-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 disabled:cursor-not-allowed disabled:opacity-55 ${
                  showSeedError ? 'border-red-500/70' : 'border-slate-700'
                }`}
              />
              {showSeedError ? (
                <p id="seed-err" role="alert" className="text-[11px] text-red-300">
                  {seedValidation.error}
                </p>
              ) : (
                <p id="seed-help" className="text-[11px] leading-relaxed text-slate-400">
                  Optional integer seed for reproducible sampling; leave empty to omit <code className="font-mono text-slate-300">seed</code>.
                </p>
              )}
            </div>
          </div>

          {/* Synchronous Execution Info */}
          <div className="flex items-start gap-3 rounded-lg border border-amber-500/30 bg-amber-950/30 p-3.5 text-xs text-amber-100">
            <Clock className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" aria-hidden="true" />
            <div className="space-y-0.5 leading-relaxed">
              <span className="block font-semibold text-amber-200">
                Synchronous CPU Execution Window
              </span>
              <p className="text-amber-100/90">
                Inference executes synchronously on backend CPU (target length {structure.sequence_length} AA) with a 120-second client request timeout. Avoid refreshing while generation is running.
              </p>
            </div>
          </div>

          {/* Error Banner */}
          {error && (
            <div
              role="alert"
              className="flex items-start gap-3 rounded-lg border border-red-500/40 bg-red-950/40 p-4 text-xs text-red-100"
            >
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" aria-hidden="true" />
              <div className="space-y-1.5">
                <div className="font-semibold text-red-200">Generation Request Failed</div>
                <p className="text-red-100/90">{error.message}</p>
                {error.message.includes('404') && (
                  <p className="text-[11px] text-red-200/80">
                    The preprocessed coordinate cache for structure ID{' '}
                    <code className="font-mono text-red-200">{structure.structure_id}</code> may have expired from backend memory. Return to Structure Intake and re-preprocess the target chain.
                  </p>
                )}
              </div>
            </div>
          )}

          {/* Indeterminate Synchronous Loading Region */}
          {isGenerating && (
            <div
              role="status"
              aria-live="polite"
              className="rounded-lg border border-cyan-500/35 bg-cyan-950/30 p-4 space-y-3"
            >
              <div className="flex items-center gap-3">
                <Loader2
                  className="h-5 w-5 shrink-0 animate-spin text-cyan-300 motion-reduce:animate-none"
                  aria-hidden="true"
                />
                <div>
                  <h3 className="text-xs font-semibold text-cyan-200">
                    Executing Synchronous Tri-Model Generation on CPU...
                  </h3>
                  <p className="mt-0.5 text-[11px] text-slate-300">
                    Requesting {numSeqValidation.value} sequence(s) per compatible model at temperature {tempValidation.value}.
                  </p>
                </div>
              </div>
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-800">
                <div className="h-1.5 w-full animate-pulse rounded-full bg-gradient-to-r from-cyan-500 to-teal-400 motion-reduce:animate-none" />
              </div>
              <p className="text-[11px] text-slate-400">
                Synchronous inference is running; SHA-256 deduplication and candidate provenance summary will populate upon completion.
              </p>
            </div>
          )}
        </div>

        {/* Responsive Card Footer */}
        <div className="flex flex-col gap-3 border-t border-slate-800/80 bg-[#070e1d]/90 p-4 sm:flex-row sm:items-center sm:justify-between sm:px-6">
          <div className="flex items-center gap-2 text-xs text-slate-400">
            <Info className="h-3.5 w-3.5 shrink-0 text-cyan-400" aria-hidden="true" />
            <span>
              Endpoint: <code className="font-mono text-slate-200">POST /api/generation/baseline</code>
            </span>
          </div>

          <button
            type="submit"
            disabled={!isFormValid}
            className="inline-flex w-full sm:w-auto items-center justify-center gap-2 rounded-lg bg-gradient-to-r from-cyan-500 to-teal-500 px-5 py-2.5 text-xs font-semibold text-slate-950 shadow-md shadow-cyan-950/40 transition-all hover:from-cyan-400 hover:to-teal-400 disabled:cursor-not-allowed disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#070e1d] motion-reduce:transition-none"
          >
            {isGenerating ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin motion-reduce:animate-none" aria-hidden="true" />
                <span>Generating Sequences...</span>
              </>
            ) : (
              <>
                <Sparkles className="h-4 w-4" aria-hidden="true" />
                <span>Launch Baseline Generation</span>
              </>
            )}
          </button>
        </div>
      </form>
    </section>
  );
};

export default GenerationConfigCard;
