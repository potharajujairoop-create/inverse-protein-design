import React from 'react';
import { Cpu, Boxes, Microscope, Award } from 'lucide-react';
import type { GenerationTelemetrySummary } from '@/services/apiServices';

interface DashboardKpiGridProps {
  telemetry?: GenerationTelemetrySummary;
  isLoading: boolean;
  isError: boolean;
}

export function formatTelemetryCount(value: unknown): string | null {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value.toLocaleString();
  }
  return null;
}

export const DashboardKpiGrid: React.FC<DashboardKpiGridProps> = ({
  telemetry,
  isLoading,
  isError,
}) => {
  const formatMetric = (value: unknown): string => {
    if (isLoading && !telemetry) return 'Loading...';
    if (isError && !telemetry) return '—';
    return formatTelemetryCount(value) ?? '—';
  };

  const formattedTotalCandidates = formatTelemetryCount(telemetry?.total_candidates);

  const cards = [
    {
      label: 'Sequence Generations',
      value: formatMetric(telemetry?.total_generations),
      unit: telemetry ? 'Runs' : undefined,
      subtitle: telemetry
        ? formattedTotalCandidates !== null
          ? `${formattedTotalCandidates} unique candidates persisted`
          : 'Candidate count unavailable'
        : isError
        ? 'Telemetry unavailable'
        : 'Multi-model inverse folding',
      icon: Cpu,
      accentClass: 'border-cyan-500/30 bg-cyan-500/10 text-cyan-300',
      tags: ['ProteinSolver', 'ProteinMPNN', 'ESM-IF1'],
    },
    {
      label: 'Structure Predictions',
      value: formatMetric(telemetry?.total_structure_predictions),
      unit: telemetry ? 'PDBs' : undefined,
      subtitle: telemetry
        ? 'ESMFold predicted backbones imported'
        : isError
        ? 'Telemetry unavailable'
        : 'Remote Colab ESMFold bridge',
      icon: Boxes,
      accentClass: 'border-teal-500/30 bg-teal-500/10 text-teal-300',
      tags: ['ESMFold', 'pLDDT'],
    },
    {
      label: 'Structural Evaluations',
      value: formatMetric(telemetry?.total_structural_evaluations),
      unit: telemetry ? 'Evaluated' : undefined,
      subtitle: telemetry
        ? 'Kabsch superposition & fixed TM-like scores'
        : isError
        ? 'Telemetry unavailable'
        : 'Backbone geometry comparison',
      icon: Microscope,
      accentClass: 'border-sky-500/30 bg-sky-500/10 text-sky-300',
      tags: ['TM-like Score', 'CA-RMSD'],
    },
    {
      label: 'Pareto Ranking Runs',
      value: formatMetric(telemetry?.total_ranking_runs),
      unit: telemetry ? 'Runs' : undefined,
      subtitle: telemetry
        ? 'Profiles A (Biophys), B (Struct), C (Combined)'
        : isError
        ? 'Telemetry unavailable'
        : 'Deb non-dominated sorting',
      icon: Award,
      accentClass: 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300',
      tags: ['Front Partitioning', 'Provenance'],
    },
  ];

  return (
    <section aria-label="Platform telemetry overview">
      <div className="grid grid-cols-1 gap-5 sm:grid-cols-2 xl:grid-cols-4">
        {cards.map((card) => {
          const Icon = card.icon;
          return (
            <div
              key={card.label}
              className="flex h-full flex-col justify-between rounded-xl border border-slate-800/90 bg-[#0b1426]/95 p-5 sm:p-6 shadow-lg shadow-slate-950/35 transition-colors hover:border-cyan-500/45"
            >
              <div>
                <div className="flex items-center justify-between gap-3">
                  <span className="font-mono text-xs font-semibold uppercase tracking-wider text-slate-300">
                    {card.label}
                  </span>
                  <div
                    className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border ${card.accentClass}`}
                  >
                    <Icon className="h-4.5 w-4.5 h-[18px] w-[18px]" aria-hidden="true" />
                  </div>
                </div>

                <div className="mt-4 flex items-baseline gap-2.5">
                  <span className="text-[28px] font-bold leading-none tracking-tight text-white tabular-nums sm:text-[32px]">
                    {card.value}
                  </span>
                  {card.unit && (
                    <span className="font-mono text-[13px] font-medium text-cyan-300">
                      {card.unit}
                    </span>
                  )}
                </div>

                <p className="mt-2.5 text-[13px] leading-relaxed text-slate-400">
                  {card.subtitle}
                </p>
              </div>

              <div className="mt-5 flex flex-wrap gap-2 border-t border-slate-800/80 pt-3.5">
                {card.tags.map((tag) => (
                  <span
                    key={tag}
                    className="rounded-md border border-slate-800 bg-[#070e1d] px-2.5 py-1 font-mono text-[11px] leading-none text-slate-200"
                  >
                    {tag}
                  </span>
                ))}
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
};

export default DashboardKpiGrid;
