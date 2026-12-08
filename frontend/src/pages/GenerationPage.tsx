import React, { useState } from 'react';
import { useLocation, Link, useNavigate } from 'react-router-dom';
import { useMutation } from '@tanstack/react-query';
import PageContainer from '@/components/layout/PageContainer';
import {
  ProcessedStructureResponse,
  BaselineGenerationResponse,
  BaselineGenerationRequest,
} from '@/types/api';
import { generateBaseline } from '@/services/apiServices';
import {
  GenerationConfigCard,
  GenerationSummaryCard,
  CandidateExplorerCard,
} from '@/features/generation';
import {
  Cpu,
  ArrowRight,
  ArrowLeft,
  RotateCcw,
  Sparkles,
  Dna,
  CheckCircle2,
  FlaskConical,
  BarChart3,
} from 'lucide-react';

export const GenerationPage: React.FC = () => {
  const location = useLocation();
  const navigate = useNavigate();

  const structure = (location.state as { structure?: ProcessedStructureResponse } | null)?.structure;
  const [generationResult, setGenerationResult] = useState<BaselineGenerationResponse | null>(null);

  const mutation = useMutation({
    mutationFn: (payload: BaselineGenerationRequest) => generateBaseline(payload),
    onSuccess: (data) => {
      setGenerationResult(data);
    },
  });

  const handleGenerate = (params: {
    num_sequences_per_model: number;
    temperature: number;
    seed?: number;
  }) => {
    if (!structure) return;

    const requestPayload: BaselineGenerationRequest = {
      structure_id: structure.structure_id,
      selected_chain_id: structure.selected_chain,
      model_index: structure.model_id,
      num_sequences_per_model: params.num_sequences_per_model,
      temperature: params.temperature,
      seed: params.seed,
    };

    mutation.mutate(requestPayload);
  };

  const handleResetRun = () => {
    mutation.reset();
    setGenerationResult(null);
  };

  const workflowSteps = [
    {
      index: '01',
      title: 'Load Target Structure',
      state: structure ? 'done' : 'current',
      caption: structure
        ? `${structure.structure_id} · Chain ${structure.selected_chain}`
        : 'Select & preprocess PDB/mmCIF',
    },
    {
      index: '02',
      title: 'Configure Tri-Model Sampling',
      state: generationResult ? 'done' : structure ? 'current' : 'pending',
      caption: generationResult
        ? `${generationResult.total_candidates_generated} raw outputs`
        : 'Temperature, count & optional seed',
    },
    {
      index: '03',
      title: 'Inspect Generated Candidates',
      state: generationResult ? 'done' : 'pending',
      caption: generationResult
        ? `${generationResult.unique_candidates_count} unique candidates ready`
        : 'Telemetry, filtering & provenance',
    },
  ] as const;

  return (
    <PageContainer
      surface="dark"
      className="max-w-[1600px] space-y-6"
      title="Sequence Generation"
      description="Execute sequential baseline inverse-folding design across ProteinSolver, ProteinMPNN, and ESM-IF1 with customizable sampling temperatures and optional deterministic seeds."
      badge={
        <span className="inline-flex items-center gap-1.5 rounded-full border border-cyan-500/35 bg-cyan-500/10 px-2.5 py-0.5 text-[11px] font-medium text-cyan-200">
          <Cpu className="h-3 w-3 text-cyan-300" aria-hidden="true" />
          <span>Multi-Model Orchestration</span>
        </span>
      }
      actions={
        <div className="flex flex-wrap items-center gap-2.5">
          {structure && (
            <Link
              to="/structure"
              className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg border border-slate-700/80 bg-[#0b1426] px-3.5 py-2 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#040914]"
            >
              <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Change Target Structure</span>
            </Link>
          )}
          {generationResult && (
            <button
              type="button"
              onClick={handleResetRun}
              className="inline-flex min-h-[38px] items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-3.5 py-2 text-xs font-semibold text-cyan-200 transition-colors hover:bg-cyan-500/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#040914]"
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>New Generation Run</span>
            </button>
          )}
        </div>
      }
    >
      {/* Workflow Progress Stepper */}
      <nav aria-label="Sequence generation workflow progress">
        <ol className="grid grid-cols-1 gap-3 md:grid-cols-3">
          {workflowSteps.map((step) => {
            const isDone = step.state === 'done';
            const isCurrent = step.state === 'current';

            return (
              <li
                key={step.index}
                aria-current={isCurrent ? 'step' : undefined}
                className={`flex items-center gap-3 rounded-xl border px-4 py-3 transition-colors ${
                  isDone
                    ? 'border-emerald-500/35 bg-emerald-950/20'
                    : isCurrent
                      ? 'border-cyan-500/45 bg-[#0b1426] shadow-sm shadow-cyan-950/30'
                      : 'border-slate-800/80 bg-[#070e1d]/80 opacity-75'
                }`}
              >
                <div
                  className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border font-mono text-xs font-bold ${
                    isDone
                      ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300'
                      : isCurrent
                        ? 'border-cyan-500/45 bg-cyan-500/15 text-cyan-200'
                        : 'border-slate-700 bg-slate-800/70 text-slate-400'
                  }`}
                >
                  {isDone ? (
                    <CheckCircle2 className="h-4 w-4 text-emerald-400" aria-hidden="true" />
                  ) : (
                    step.index
                  )}
                </div>
                <div className="min-w-0">
                  <p
                    className={`truncate text-xs font-semibold ${
                      isDone
                        ? 'text-emerald-200'
                        : isCurrent
                          ? 'text-white'
                          : 'text-slate-400'
                    }`}
                  >
                    {step.title}
                  </p>
                  <p className="truncate text-[11px] text-slate-400">{step.caption}</p>
                </div>
              </li>
            );
          })}
        </ol>
      </nav>

      {/* Guardrails: No Structure Loaded */}
      {!structure ? (
        <section
          aria-labelledby="no-structure-heading"
          className="rounded-xl border border-slate-800/90 bg-[#0b1426]/95 px-6 py-12 text-center shadow-lg shadow-slate-950/35 sm:px-10 sm:py-14"
        >
          <div className="mx-auto flex max-w-lg flex-col items-center space-y-4">
            <div className="flex h-14 w-14 items-center justify-center rounded-2xl border border-cyan-500/35 bg-cyan-500/10 text-cyan-300">
              <Dna className="h-7 w-7" aria-hidden="true" />
            </div>
            <h2 id="no-structure-heading" className="text-lg font-bold text-white sm:text-xl">
              No Target Structure Loaded
            </h2>
            <p className="text-sm leading-relaxed text-slate-300">
              Sequence generation requires a parsed backbone structure, selected chain identifier, and model compatibility metadata. Upload and preprocess a target protein in Structure Intake before starting baseline sampling.
            </p>
            <div className="pt-2 flex flex-wrap items-center justify-center gap-3">
              <Link
                to="/structure"
                className="inline-flex min-h-[42px] items-center gap-2 rounded-lg bg-gradient-to-r from-cyan-500 to-teal-500 px-5 py-2.5 text-sm font-semibold text-slate-950 shadow-sm shadow-cyan-950/40 transition-all hover:from-cyan-400 hover:to-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#0b1426]"
              >
                <span>Proceed to Structure Intake</span>
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
              <button
                type="button"
                onClick={() => navigate('/')}
                className="inline-flex min-h-[42px] items-center gap-2 rounded-lg border border-slate-700/80 bg-[#070e1d] px-4 py-2.5 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                <span>Back to Landing</span>
              </button>
            </div>
          </div>
        </section>
      ) : (
        <div className="space-y-6">
          {/* Orchestration Notice */}
          <div
            role="note"
            className="flex flex-col gap-2.5 rounded-xl border border-cyan-500/30 bg-cyan-950/20 px-4 py-3.5 text-xs text-cyan-100 sm:flex-row sm:items-start sm:gap-3"
          >
            <Cpu className="mt-0.5 h-4 w-4 shrink-0 text-cyan-300" aria-hidden="true" />
            <div className="space-y-1">
              <p className="font-semibold text-cyan-200">
                Sequential Tri-Model Baseline Design Pipeline
              </p>
              <p className="leading-relaxed text-slate-300">
                Baseline generation executes ProteinSolver, ProteinMPNN, and ESM-IF1 sequentially against Chain{' '}
                <span className="font-mono font-semibold text-white">{structure.selected_chain}</span>{' '}
                of{' '}
                <span className="font-mono font-semibold text-cyan-200">{structure.structure_id}</span>.{' '}
                Outputs are validated, deduplicated, and preserved with full native scores and parameter provenance.
              </p>
            </div>
          </div>

          {/* 1. Configuration Phase */}
          {!generationResult && (
            <GenerationConfigCard
              structure={structure}
              onSubmit={handleGenerate}
              isGenerating={mutation.isPending}
              error={mutation.error}
            />
          )}

          {/* 2. & 3. Results View */}
          {generationResult && (
            <div className="space-y-6">
              <GenerationSummaryCard data={generationResult} />

              <CandidateExplorerCard
                candidates={generationResult.candidates}
                targetSequence={generationResult.target_sequence}
              />

              {/* Downstream Handoff Navigation */}
              <section
                aria-labelledby="downstream-handoff-title"
                className="flex flex-col gap-4 rounded-xl border border-teal-500/35 bg-gradient-to-r from-[#0b1426] via-[#071526] to-[#081c2b] p-5 sm:flex-row sm:items-center sm:justify-between sm:p-6"
              >
                <div className="flex items-start gap-3">
                  <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border border-teal-400/35 bg-teal-500/15 text-teal-300">
                    <Sparkles className="h-5 w-5" aria-hidden="true" />
                  </div>
                  <div>
                    <h2 id="downstream-handoff-title" className="text-sm font-bold text-white sm:text-base">
                      Ready for Downstream Evaluation & Pareto Ranking
                    </h2>
                    <p className="mt-0.5 text-xs text-slate-300">
                      Carry all{' '}
                      <span className="font-mono font-semibold text-cyan-200">
                        {generationResult.candidates.length}
                      </span>{' '}
                      generated candidates from run{' '}
                      <span className="font-mono text-slate-200">{generationResult.generation_id}</span>{' '}
                      into biophysical property profiling or multi-objective candidate ranking.
                    </p>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-3 shrink-0">
                  <Link
                    to="/properties"
                    state={{
                      candidates: generationResult.candidates,
                      structureId: generationResult.structure_id,
                      targetSequence: generationResult.target_sequence,
                      generationId: generationResult.generation_id,
                    }}
                    className="inline-flex min-h-[40px] items-center gap-2 rounded-lg border border-cyan-500/40 bg-[#0b1426] px-4 py-2 text-xs font-semibold text-cyan-200 transition-colors hover:bg-cyan-500/15 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    <FlaskConical className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Proceed to Property Analysis</span>
                    <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </Link>

                  <Link
                    to="/candidates"
                    state={{
                      candidates: generationResult.candidates,
                      structureId: generationResult.structure_id,
                      targetSequence: generationResult.target_sequence,
                      generationId: generationResult.generation_id,
                    }}
                    className="inline-flex min-h-[40px] items-center gap-2 rounded-lg bg-gradient-to-r from-cyan-500 to-teal-500 px-4 py-2 text-xs font-semibold text-slate-950 shadow-sm shadow-cyan-950/40 transition-all hover:from-cyan-400 hover:to-teal-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    <BarChart3 className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>Explore & Rank Candidates</span>
                    <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                  </Link>
                </div>
              </section>
            </div>
          )}
        </div>
      )}
    </PageContainer>
  );
};

export default GenerationPage;
