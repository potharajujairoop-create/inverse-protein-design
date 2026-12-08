import React from 'react';
import { Link } from 'react-router-dom';
import {
  FileCode2,
  Cpu,
  ListFilter,
  Flame,
  Boxes,
  Award,
  ArrowRight,
} from 'lucide-react';

const PIPELINE_STAGES = [
  {
    step: '01',
    title: 'Structure Intake',
    description: 'PDB upload, chain discovery, and backbone validation.',
    path: '/structure',
    cta: 'Open Intake',
    icon: FileCode2,
  },
  {
    step: '02',
    title: 'Sequence Generation',
    description: 'ProteinSolver, ProteinMPNN & ESM-IF1 inverse folding.',
    path: '/generation',
    cta: 'Generate',
    icon: Cpu,
  },
  {
    step: '03',
    title: 'Candidate Explorer',
    description: 'SHA-256 deduplication, alignment & ProtParam descriptors.',
    path: '/candidates',
    cta: 'Explore',
    icon: ListFilter,
  },
  {
    step: '04',
    title: 'Property Evaluation',
    description: 'NetSolP solubility, S4PRED & Colab GPU TmProt.',
    path: '/properties',
    cta: 'Analyze',
    icon: Flame,
  },
  {
    step: '05',
    title: 'Structural Evaluation',
    description: 'ESMFold ingestion, Kabsch superposition, RMSD & TM-like score.',
    path: '/structural',
    cta: 'Evaluate',
    icon: Boxes,
  },
  {
    step: '06',
    title: 'Pareto Ranking',
    description: 'Multi-objective non-dominated sorting across Profiles A–C.',
    path: '/ranking',
    cta: 'Rank',
    icon: Award,
  },
];

export const PipelineStageGrid: React.FC = () => {
  return (
    <section
      aria-label="Inverse protein design pipeline stages"
      className="rounded-xl border border-slate-800/90 bg-[#0b1426]/95 p-5 sm:p-6 shadow-lg shadow-slate-950/35"
    >
      <div className="space-y-1">
        <div className="font-mono text-xs font-semibold uppercase tracking-wider text-cyan-400">
          Pipeline Modules
        </div>
        <h2 className="text-lg font-semibold text-white">
          End-to-End Scientific Design Workflow
        </h2>
        <p className="text-[13px] text-slate-400">
          Navigate directly into any computational module of the ProteoNova pipeline.
        </p>
      </div>

      <div className="mt-5 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-6">
        {PIPELINE_STAGES.map((stage) => {
          const Icon = stage.icon;
          const isFinal = stage.step === '06';
          return (
            <Link
              key={stage.step}
              to={stage.path}
              className={`group flex h-full flex-col justify-between rounded-xl border p-5 transition-all duration-200 hover:-translate-y-0.5 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#0b1426] motion-reduce:transition-none motion-reduce:hover:translate-y-0 ${
                isFinal
                  ? 'border-cyan-500/40 bg-cyan-500/10 hover:border-cyan-400/75'
                  : 'border-slate-800/90 bg-[#070e1d]/95 hover:border-cyan-500/45'
              }`}
            >
              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className="font-mono text-[11px] font-bold tracking-wider text-teal-400">
                    STAGE {stage.step}
                  </span>
                  <div className="flex h-10 w-10 items-center justify-center rounded-lg border border-slate-800 bg-[#0b1426] text-cyan-300 transition-colors group-hover:border-cyan-500/45">
                    <Icon className="h-5 w-5" aria-hidden="true" />
                  </div>
                </div>
                <h3 className="mt-3.5 text-sm font-semibold text-white transition-colors group-hover:text-cyan-200">
                  {stage.title}
                </h3>
                <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
                  {stage.description}
                </p>
              </div>

              <div className="mt-5 flex items-center justify-between border-t border-slate-800/80 pt-3 text-xs font-medium text-cyan-300">
                <span>{stage.cta}</span>
                <ArrowRight
                  className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5 motion-reduce:transition-none"
                  aria-hidden="true"
                />
              </div>
            </Link>
          );
        })}
      </div>
    </section>
  );
};

export default PipelineStageGrid;
