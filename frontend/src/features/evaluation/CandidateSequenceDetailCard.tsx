import React, { useState } from 'react';
import {
  CandidateSequenceEvaluation,
  CandidateSecondaryStructurePrediction,
} from '@/types/api';
import { useCopyFeedback } from '@/features/candidates';
import {
  Copy,
  Check,
  Dna,
  CheckCircle2,
  AlertCircle,
  Sparkles,
  GitCompare,
  Info,
  AlertTriangle,
} from 'lucide-react';

interface CandidateSequenceDetailCardProps {
  candidate: CandidateSequenceEvaluation;
}

function isCandidateSecondaryStructurePrediction(
  val: unknown
): val is CandidateSecondaryStructurePrediction {
  if (!val || typeof val !== 'object') return false;
  const v = val as Record<string, unknown>;
  return (
    typeof v.predicted_states === 'string' &&
    typeof v.helix_percentage === 'number' &&
    typeof v.strand_percentage === 'number' &&
    typeof v.coil_percentage === 'number'
  );
}

const AA_CLASSES: { name: string; aas: string[]; cardClass: string; titleClass: string }[] = [
  {
    name: 'Hydrophobic',
    aas: ['A', 'V', 'I', 'L', 'M', 'F', 'Y', 'W'],
    cardClass: 'border-emerald-500/30 bg-emerald-950/20',
    titleClass: 'text-emerald-300',
  },
  {
    name: 'Polar Uncharged',
    aas: ['S', 'T', 'N', 'Q'],
    cardClass: 'border-cyan-500/30 bg-cyan-950/20',
    titleClass: 'text-cyan-300',
  },
  {
    name: 'Basic (+)',
    aas: ['K', 'R', 'H'],
    cardClass: 'border-indigo-400/30 bg-indigo-950/20',
    titleClass: 'text-indigo-300',
  },
  {
    name: 'Acidic (-)',
    aas: ['D', 'E'],
    cardClass: 'border-red-500/30 bg-red-950/20',
    titleClass: 'text-red-300',
  },
  {
    name: 'Special (Pro, Gly, Cys)',
    aas: ['P', 'G', 'C'],
    cardClass: 'border-amber-500/30 bg-amber-950/20',
    titleClass: 'text-amber-300',
  },
];

const SUB_TABS = [
  { id: 'overview', label: 'Sequence & Descriptors' },
  { id: 'composition', label: 'Residue Composition' },
  { id: 'alignment', label: 'Pairwise Alignment' },
  { id: 's4pred', label: 'S4PRED Secondary Structure' },
] as const;

type DetailTabId = (typeof SUB_TABS)[number]['id'];

export const CandidateSequenceDetailCard: React.FC<CandidateSequenceDetailCardProps> = ({
  candidate,
}) => {
  const [activeTab, setActiveTab] = useState<DetailTabId>('overview');
  const { copyText, getStatus } = useCopyFeedback();

  const seqCopyStatus = getStatus(`eval-seq:${candidate.candidate_id}`);
  const fastaCopyStatus = getStatus(`eval-fasta:${candidate.candidate_id}`);

  const buildFasta = () =>
    `>${candidate.candidate_id} | len=${candidate.sequence_length} | valid=${candidate.validation_status}\n${candidate.sequence}`;

  const s4pred = isCandidateSecondaryStructurePrediction(candidate.secondary_structure)
    ? candidate.secondary_structure
    : null;
  const physico = candidate.physicochemical_properties;

  const handleTabKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>, idx: number) => {
    let nextIdx = idx;
    if (e.key === 'ArrowRight') nextIdx = (idx + 1) % SUB_TABS.length;
    else if (e.key === 'ArrowLeft') nextIdx = (idx - 1 + SUB_TABS.length) % SUB_TABS.length;
    else if (e.key === 'Home') nextIdx = 0;
    else if (e.key === 'End') nextIdx = SUB_TABS.length - 1;
    else return;

    e.preventDefault();
    const nextTab = SUB_TABS[nextIdx];
    setActiveTab(nextTab.id);
    document.getElementById(`eval-detail-tab-${nextTab.id}`)?.focus();
  };

  return (
    <section
      aria-labelledby="eval-detail-title"
      className="overflow-hidden rounded-xl border border-slate-800/90 bg-[#0b1426]/95 shadow-lg shadow-slate-950/35"
    >
      {/* Header */}
      <div className="border-b border-slate-800/80 bg-[#070e1d]/90 p-5 sm:px-6 sm:pt-5 sm:pb-0 space-y-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <span className="flex h-8 w-8 items-center justify-center rounded-lg border border-cyan-500/30 bg-cyan-500/10 text-cyan-300">
                <Dna className="h-4 w-4" aria-hidden="true" />
              </span>
              <h3 id="eval-detail-title" className="font-mono text-base font-bold text-white break-all">
                {candidate.candidate_id}
              </h3>
              {candidate.validation_status === 'valid' ? (
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-0.5 text-xs font-medium text-emerald-200">
                  <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                  <span>Canonical Valid</span>
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full border border-red-500/40 bg-red-500/15 px-2.5 py-0.5 text-xs font-medium text-red-200">
                  <AlertCircle className="h-3 w-3" aria-hidden="true" />
                  <span>Validation Failed</span>
                </span>
              )}
            </div>
            <p className="mt-1 text-xs text-slate-400">
              Length: <span className="font-mono font-semibold text-white">{candidate.sequence_length} AA</span>
              {candidate.source_models && candidate.source_models.length > 0 && (
                <>
                  {' · '}Generator:{' '}
                  <span className="font-mono text-cyan-200">{candidate.source_models.join(', ')}</span>
                </>
              )}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => copyText(`eval-seq:${candidate.candidate_id}`, candidate.sequence)}
              aria-label={`Copy sequence for ${candidate.candidate_id}`}
              className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg border border-slate-700/80 bg-[#0b1426] px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
            >
              {seqCopyStatus === 'copied' ? (
                <>
                  <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                  <span className="text-emerald-300">Copied Sequence</span>
                </>
              ) : seqCopyStatus === 'error' ? (
                <>
                  <AlertTriangle className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                  <span className="text-amber-300">Clipboard blocked</span>
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                  <span>Copy Sequence</span>
                </>
              )}
            </button>

            <button
              type="button"
              onClick={() => copyText(`eval-fasta:${candidate.candidate_id}`, buildFasta())}
              aria-label={`Copy FASTA record for ${candidate.candidate_id}`}
              className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg border border-slate-700/80 bg-[#0b1426] px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
            >
              {fastaCopyStatus === 'copied' ? (
                <>
                  <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                  <span className="text-emerald-300">Copied FASTA</span>
                </>
              ) : fastaCopyStatus === 'error' ? (
                <>
                  <AlertTriangle className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                  <span className="text-amber-300">Clipboard blocked</span>
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                  <span>Copy FASTA</span>
                </>
              )}
            </button>
          </div>
        </div>

        {/* Sub-Tabs */}
        <div
          role="tablist"
          aria-label="Candidate evaluation detail views"
          className="flex flex-wrap items-center gap-1 pt-1"
        >
          {SUB_TABS.map((tab, idx) => {
            const isSelected = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                id={`eval-detail-tab-${tab.id}`}
                type="button"
                role="tab"
                aria-selected={isSelected}
                aria-controls={`eval-detail-panel-${tab.id}`}
                tabIndex={isSelected ? 0 : -1}
                onClick={() => setActiveTab(tab.id)}
                onKeyDown={(e) => handleTabKeyDown(e, idx)}
                className={`inline-flex min-h-[36px] items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                  isSelected
                    ? 'border-cyan-400 text-cyan-200'
                    : 'border-transparent text-slate-400 hover:text-slate-200'
                }`}
              >
                {tab.id === 's4pred' && <Sparkles className="h-3 w-3 text-indigo-300" aria-hidden="true" />}
                <span>{tab.label}</span>
              </button>
            );
          })}
        </div>
      </div>

      <div className="p-5 sm:p-6 space-y-5">
        {candidate.validation_errors && candidate.validation_errors.length > 0 && (
          <div
            role="alert"
            className="flex items-start gap-3 rounded-lg border border-red-500/40 bg-red-950/35 p-4 text-xs text-red-100"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" aria-hidden="true" />
            <div>
              <h4 className="font-semibold text-red-200">Sequence Validation Issues</h4>
              <ul className="mt-1 list-disc list-inside space-y-0.5 font-mono text-xs text-red-100/90">
                {candidate.validation_errors.map((err, idx) => (
                  <li key={idx}>{err}</li>
                ))}
              </ul>
            </div>
          </div>
        )}

        {/* TAB 1: OVERVIEW */}
        {activeTab === 'overview' && (
          <div
            role="tabpanel"
            id="eval-detail-panel-overview"
            aria-labelledby="eval-detail-tab-overview"
            className="space-y-5"
          >
            <div className="space-y-1.5">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-400">
                <span className="font-semibold uppercase tracking-wider text-[11px] text-slate-300">
                  Amino Acid Sequence ({candidate.sequence_length} Residues)
                </span>
                <span className="font-mono text-[11px]">Select block or copy above</span>
              </div>
              <pre className="rounded-lg border border-slate-800 bg-[#040914] p-3.5 font-mono text-xs leading-relaxed text-cyan-100 whitespace-pre-wrap break-all select-all">
                {candidate.sequence}
              </pre>
            </div>

            <div className="space-y-2.5">
              <span className="block text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                Theoretical Physicochemical Descriptors (ProtParam)
              </span>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3.5">
                  <span className="block text-[11px] font-medium text-slate-400">Molecular Weight</span>
                  <div className="mt-1 font-mono text-base font-bold text-white tabular-nums">
                    {physico?.molecular_weight_da !== null &&
                    physico?.molecular_weight_da !== undefined &&
                    Number.isFinite(physico.molecular_weight_da)
                      ? `${physico.molecular_weight_da.toLocaleString(undefined, {
                          minimumFractionDigits: 1,
                          maximumFractionDigits: 2,
                        })} Da`
                      : '—'}
                  </div>
                  <span className="mt-0.5 block text-[10px] text-slate-400">Includes terminal H₂O</span>
                </div>

                <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3.5">
                  <span className="block text-[11px] font-medium text-slate-400">GRAVY Index</span>
                  <div className="mt-1 font-mono text-base font-bold text-white tabular-nums">
                    {physico?.gravy !== null && physico?.gravy !== undefined && Number.isFinite(physico.gravy)
                      ? physico.gravy.toFixed(3)
                      : '—'}
                  </div>
                  <span className="mt-0.5 block text-[10px] text-slate-400">
                    {physico?.gravy !== null && physico?.gravy !== undefined && Number.isFinite(physico.gravy)
                      ? physico.gravy < 0
                        ? 'Hydrophilic propensity'
                        : 'Hydrophobic propensity'
                      : 'Kyte & Doolittle'}
                  </span>
                </div>

                <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3.5">
                  <span className="block text-[11px] font-medium text-slate-400">Theoretical pI</span>
                  <div className="mt-1 font-mono text-base font-bold text-white tabular-nums">
                    {physico?.isoelectric_point !== null &&
                    physico?.isoelectric_point !== undefined &&
                    Number.isFinite(physico.isoelectric_point)
                      ? physico.isoelectric_point.toFixed(2)
                      : '—'}
                  </div>
                  <span className="mt-0.5 block text-[10px] text-slate-400">Net neutral charge pH</span>
                </div>

                <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3.5">
                  <span className="block text-[11px] font-medium text-slate-400">Instability Index</span>
                  <div className="mt-1 font-mono text-base font-bold text-white tabular-nums">
                    {physico?.instability_index !== null &&
                    physico?.instability_index !== undefined &&
                    Number.isFinite(physico.instability_index)
                      ? physico.instability_index.toFixed(2)
                      : '—'}
                  </div>
                  <span className="mt-0.5 block text-[10px] text-slate-400">
                    {physico?.instability_index !== null &&
                    physico?.instability_index !== undefined &&
                    Number.isFinite(physico.instability_index) ? (
                      physico.instability_index < 40.0 ? (
                        <span className="font-medium text-emerald-300">Predicted Stable (&lt; 40)</span>
                      ) : physico.instability_index > 40.0 ? (
                        <span className="font-medium text-amber-300">Predicted Unstable (&gt; 40)</span>
                      ) : (
                        <span className="text-slate-300">Threshold (40.0)</span>
                      )
                    ) : (
                      'Guruprasad heuristic'
                    )}
                  </span>
                </div>
              </div>
            </div>

            {candidate.model_scores && Object.keys(candidate.model_scores).length > 0 && (
              <div className="space-y-2">
                <span className="block text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                  Native Model Inference Scores
                </span>
                <div className="flex flex-wrap gap-2">
                  {Object.entries(candidate.model_scores).map(([model, score]) => (
                    <div
                      key={model}
                      className="flex items-center gap-2 rounded-lg border border-slate-800 bg-[#070e1d] px-3 py-2 font-mono text-xs"
                    >
                      <span className="font-semibold text-slate-300">{model}:</span>
                      <span className="font-bold text-cyan-200">
                        {score !== null && score !== undefined && Number.isFinite(score)
                          ? score.toFixed(4)
                          : '—'}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        )}

        {/* TAB 2: COMPOSITION */}
        {activeTab === 'composition' && (
          <div
            role="tabpanel"
            id="eval-detail-panel-composition"
            aria-labelledby="eval-detail-tab-composition"
            className="space-y-5"
          >
            <div>
              <h4 className="mb-1 text-xs font-semibold uppercase tracking-wider text-slate-200">
                Canonical Amino Acid Composition
              </h4>
              <p className="text-xs text-slate-400">
                Absolute residue counts and percentages relative to sequence length ({candidate.sequence_length} AA).
              </p>
            </div>

            <div className="space-y-3.5">
              {AA_CLASSES.map((cls) => {
                const totalInClass = cls.aas.reduce(
                  (sum, aa) => sum + (candidate.amino_acid_counts[aa] || 0),
                  0
                );
                const pctInClass = cls.aas.reduce(
                  (sum, aa) => sum + (candidate.amino_acid_percentages[aa] || 0),
                  0
                );

                return (
                  <div key={cls.name} className={`rounded-lg border p-3.5 space-y-2.5 ${cls.cardClass}`}>
                    <div className="flex items-center justify-between text-xs">
                      <span className={`font-bold ${cls.titleClass}`}>{cls.name}</span>
                      <span className="font-mono font-semibold text-slate-200">
                        {totalInClass} AA ({pctInClass.toFixed(1)}%)
                      </span>
                    </div>
                    <div className="grid grid-cols-4 gap-2 sm:grid-cols-8">
                      {cls.aas.map((aa) => {
                        const count = candidate.amino_acid_counts[aa] || 0;
                        const pct = candidate.amino_acid_percentages[aa] || 0.0;
                        return (
                          <div
                            key={aa}
                            className="rounded border border-slate-800/90 bg-[#040914] p-1.5 text-center"
                          >
                            <span className="block font-mono text-xs font-bold text-white">{aa}</span>
                            <span className="block font-mono text-[11px] text-cyan-200">{count}</span>
                            <span className="block font-mono text-[10px] text-slate-400">{pct.toFixed(1)}%</span>
                          </div>
                        );
                      })}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        )}

        {/* TAB 3: ALIGNMENT */}
        {activeTab === 'alignment' && (
          <div
            role="tabpanel"
            id="eval-detail-panel-alignment"
            aria-labelledby="eval-detail-tab-alignment"
            className="space-y-4"
          >
            {candidate.alignment ? (
              <div className="space-y-4">
                <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                  <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3">
                    <span className="block text-[11px] text-slate-400">Sequence Identity</span>
                    <span className="font-mono text-base font-bold text-cyan-200">
                      {candidate.alignment.sequence_identity !== null
                        ? `${(candidate.alignment.sequence_identity * 100).toFixed(1)}%`
                        : '—'}
                    </span>
                  </div>
                  <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3">
                    <span className="block text-[11px] text-slate-400">Sequence Similarity</span>
                    <span className="font-mono text-base font-bold text-white">
                      {candidate.alignment.sequence_similarity !== null
                        ? `${(candidate.alignment.sequence_similarity * 100).toFixed(1)}%`
                        : '—'}
                    </span>
                  </div>
                  <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3">
                    <span className="block text-[11px] text-slate-400">Alignment Score</span>
                    <span className="font-mono text-base font-bold text-white">
                      {candidate.alignment.alignment_score !== null
                        ? candidate.alignment.alignment_score.toFixed(1)
                        : '—'}
                    </span>
                  </div>
                  <div className="rounded-lg border border-slate-800/80 bg-[#070e1d] p-3">
                    <span className="block text-[11px] text-slate-400">Coverage</span>
                    <span className="font-mono text-base font-bold text-white">
                      {candidate.alignment.alignment_coverage !== null
                        ? `${(candidate.alignment.alignment_coverage * 100).toFixed(1)}%`
                        : '—'}
                    </span>
                  </div>
                </div>

                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <span className="rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2.5 py-0.5 font-mono text-emerald-200">
                    Matches: {candidate.alignment.num_matches}
                  </span>
                  <span className="rounded-full border border-amber-500/35 bg-amber-500/10 px-2.5 py-0.5 font-mono text-amber-200">
                    Substitutions: {candidate.alignment.num_substitutions}
                  </span>
                  <span className="rounded-full border border-slate-700 bg-slate-800/80 px-2.5 py-0.5 font-mono text-slate-200">
                    Insertions: {candidate.alignment.num_insertions}
                  </span>
                  <span className="rounded-full border border-slate-700 bg-slate-800/80 px-2.5 py-0.5 font-mono text-slate-200">
                    Deletions: {candidate.alignment.num_deletions}
                  </span>
                </div>

                {candidate.alignment.formatted_alignment && (
                  <div className="space-y-1.5">
                    <span className="block text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                      Pairwise Global Alignment (BLOSUM62)
                    </span>
                    <pre className="overflow-x-auto rounded-lg border border-slate-800 bg-[#040914] p-4 font-mono text-xs leading-relaxed text-emerald-300">
                      {candidate.alignment.formatted_alignment}
                    </pre>
                  </div>
                )}

                {candidate.alignment.substitutions && candidate.alignment.substitutions.length > 0 && (
                  <div className="space-y-2">
                    <span className="block text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                      Mapped Residue Substitutions ({candidate.alignment.substitutions.length})
                    </span>
                    <div className="flex max-h-40 flex-wrap gap-1.5 overflow-y-auto rounded-lg border border-slate-800 bg-[#040914] p-3">
                      {candidate.alignment.substitutions.map((sub, idx) => (
                        <span
                          key={idx}
                          className={`rounded border px-2 py-0.5 font-mono text-[11px] ${
                            sub.is_conservative
                              ? 'border-cyan-500/35 bg-cyan-500/15 text-cyan-200'
                              : 'border-amber-500/35 bg-amber-500/15 text-amber-200'
                          }`}
                          title={`Ref pos ${sub.ref_index} (${sub.ref_aa}) -> Cand pos ${sub.cand_index} (${sub.cand_aa}) | BLOSUM62: ${sub.blosum62_score}`}
                        >
                          {sub.code}
                        </span>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ) : (
              <div className="rounded-xl border border-dashed border-slate-700/80 bg-[#070e1d] p-8 text-center">
                <GitCompare className="mx-auto mb-2 h-8 w-8 text-slate-500" aria-hidden="true" />
                <h4 className="text-sm font-semibold text-white">Pairwise Alignment Unavailable</h4>
                <p className="mx-auto mt-1 max-w-sm text-xs text-slate-400">
                  No target reference sequence was supplied for this evaluation run. Supply a target reference sequence to compute BLOSUM62 alignment and mutation mapping.
                </p>
              </div>
            )}
          </div>
        )}

        {/* TAB 4: S4PRED */}
        {activeTab === 's4pred' && (
          <div
            role="tabpanel"
            id="eval-detail-panel-s4pred"
            aria-labelledby="eval-detail-tab-s4pred"
            className="space-y-5"
          >
            {s4pred ? (
              s4pred.status === 'calculated' ? (
                <div className="space-y-5">
                  <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                    <div className="rounded-lg border border-purple-500/30 bg-purple-950/20 p-3">
                      <span className="block text-[11px] font-medium text-purple-300">Predicted Helix (H)</span>
                      <span className="font-mono text-lg font-bold text-purple-200 tabular-nums">
                        {s4pred.helix_percentage.toFixed(1)}%
                      </span>
                    </div>

                    <div className="rounded-lg border border-amber-500/30 bg-amber-950/20 p-3">
                      <span className="block text-[11px] font-medium text-amber-300">Predicted Strand (E)</span>
                      <span className="font-mono text-lg font-bold text-amber-200 tabular-nums">
                        {s4pred.strand_percentage.toFixed(1)}%
                      </span>
                    </div>

                    <div className="rounded-lg border border-slate-700/80 bg-[#070e1d] p-3">
                      <span className="block text-[11px] font-medium text-slate-400">Predicted Coil (C)</span>
                      <span className="font-mono text-lg font-bold text-white tabular-nums">
                        {s4pred.coil_percentage.toFixed(1)}%
                      </span>
                    </div>

                    <div className="rounded-lg border border-indigo-400/35 bg-indigo-950/25 p-3">
                      <span className="block text-[11px] font-medium text-indigo-300">Mean Confidence</span>
                      <span className="font-mono text-lg font-bold text-indigo-200 tabular-nums">
                        {s4pred.mean_confidence.toFixed(2)} / 9
                      </span>
                    </div>
                  </div>

                  {/* Residue Prediction Sequence Track */}
                  <div className="space-y-2">
                    <div className="flex flex-col gap-1 text-xs sm:flex-row sm:items-center sm:justify-between">
                      <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-300">
                        Per-Residue Secondary Structure &amp; Confidence Track
                      </span>
                      <div className="flex flex-wrap items-center gap-3 text-[11px] text-slate-300">
                        <span className="flex items-center gap-1">
                          <span className="inline-block h-2.5 w-2.5 rounded-sm bg-purple-400" /> H (Helix)
                        </span>
                        <span className="flex items-center gap-1">
                          <span className="inline-block h-2.5 w-2.5 rounded-sm bg-amber-400" /> E (Strand)
                        </span>
                        <span className="flex items-center gap-1">
                          <span className="inline-block h-2.5 w-2.5 rounded-sm bg-slate-500" /> C (Coil)
                        </span>
                        <span className="text-slate-400">Digit: Conf (0–9)</span>
                      </div>
                    </div>

                    <div className="overflow-x-auto rounded-lg border border-slate-800 bg-[#040914] p-3">
                      <div className="flex min-w-max gap-1 pb-1">
                        {s4pred.residue_predictions.map((res, idx) => {
                          const stateColor =
                            res.predicted_state === 'H'
                              ? 'border-purple-500/45 bg-purple-500/20 text-purple-200'
                              : res.predicted_state === 'E'
                                ? 'border-amber-500/45 bg-amber-500/20 text-amber-200'
                                : 'border-slate-700 bg-slate-800 text-slate-200';

                          return (
                            <div
                              key={idx}
                              title={`Pos ${res.index + 1}: ${res.amino_acid} -> ${res.predicted_state} (Conf ${res.confidence}/9) | P(H)=${res.prob_helix.toFixed(2)}, P(E)=${res.prob_strand.toFixed(2)}, P(C)=${res.prob_coil.toFixed(2)}`}
                              className="flex cursor-help select-none flex-col items-center text-center"
                            >
                              <span className="font-mono text-[10px] text-slate-400">{res.amino_acid}</span>
                              <span
                                className={`my-0.5 flex h-5 w-5 items-center justify-center rounded border font-mono text-[10px] font-bold ${stateColor}`}
                              >
                                {res.predicted_state}
                              </span>
                              <span className="font-mono text-[9px] text-slate-400">{res.confidence}</span>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  </div>

                  {/* P-SEA Target Comparison */}
                  {s4pred.target_comparison ? (
                    <div className="space-y-3 rounded-xl border border-cyan-500/35 bg-cyan-950/20 p-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h4 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-cyan-200">
                          <Sparkles className="h-3.5 w-3.5 text-cyan-300" aria-hidden="true" />
                          <span>P-SEA Target Backbone Structural Agreement</span>
                        </h4>
                        <span className="rounded-full border border-cyan-500/40 bg-cyan-500/15 px-2.5 py-0.5 font-mono text-xs font-semibold text-cyan-100">
                          Q3 Agreement:{' '}
                          {s4pred.target_comparison.q3_target_agreement !== null
                            ? `${s4pred.target_comparison.q3_target_agreement.toFixed(1)}%`
                            : '—'}
                        </span>
                      </div>

                      <div className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-3">
                        <div className="rounded border border-slate-800 bg-[#040914] p-2.5">
                          <span className="block text-[10px] text-slate-400">Method</span>
                          <span className="font-mono font-medium text-white">
                            {s4pred.target_comparison.assignment_method}
                          </span>
                        </div>
                        <div className="rounded border border-slate-800 bg-[#040914] p-2.5">
                          <span className="block text-[10px] text-slate-400">Comparable Residues</span>
                          <span className="font-mono font-bold text-white">
                            {s4pred.target_comparison.comparable_residues}
                          </span>
                        </div>
                        <div className="rounded border border-slate-800 bg-[#040914] p-2.5">
                          <span className="block text-[10px] text-slate-400">Unresolved Residues</span>
                          <span className="font-mono font-medium text-white">
                            {s4pred.target_comparison.unresolved_residues}
                          </span>
                        </div>
                      </div>

                      {s4pred.target_comparison.confusion_matrix && (
                        <div className="space-y-1.5">
                          <span className="block text-[11px] font-semibold text-slate-300">
                            Confusion Matrix (Target Assigned vs. Predicted)
                          </span>
                          <div className="overflow-x-auto rounded-lg border border-slate-800 bg-[#040914]">
                            <table className="w-full text-center font-mono text-xs">
                              <thead className="border-b border-slate-800 text-[10px] text-slate-400">
                                <tr>
                                  <th scope="col" className="p-2 text-left">Target \ Pred</th>
                                  <th scope="col" className="p-2 text-purple-300">Helix (H)</th>
                                  <th scope="col" className="p-2 text-amber-300">Strand (E)</th>
                                  <th scope="col" className="p-2 text-slate-300">Coil (C)</th>
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-slate-800/70 text-[11px] text-slate-200">
                                {['H', 'E', 'C'].map((tgt) => (
                                  <tr key={tgt}>
                                    <td className="p-2 text-left font-bold text-white">{tgt}</td>
                                    {['H', 'E', 'C'].map((prd) => (
                                      <td key={prd} className="p-2">
                                        {s4pred.target_comparison?.confusion_matrix?.[tgt]?.[prd] ?? 0}
                                      </td>
                                    ))}
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="flex items-start gap-2 rounded-lg border border-slate-800 bg-[#070e1d] p-3 text-xs text-slate-400">
                      <Info className="mt-0.5 h-4 w-4 shrink-0 text-cyan-400" aria-hidden="true" />
                      <span>
                        Target PDB structural comparison (P-SEA) is unavailable unless target structure coordinates are supplied during evaluation.
                      </span>
                    </div>
                  )}
                </div>
              ) : (
                <div
                  role="alert"
                  className="flex items-start gap-3 rounded-lg border border-amber-500/35 bg-amber-950/30 p-4 text-xs text-amber-100"
                >
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" aria-hidden="true" />
                  <div>
                    <h4 className="font-semibold text-amber-200">S4PRED Prediction Failed</h4>
                    <p className="mt-0.5 text-amber-100/90">
                      {s4pred.error_message ||
                        'S4PRED secondary structure prediction could not be computed for this candidate.'}
                    </p>
                  </div>
                </div>
              )
            ) : (
              <div className="rounded-xl border border-dashed border-slate-700/80 bg-[#070e1d] p-8 text-center">
                <Sparkles className="mx-auto mb-2 h-8 w-8 text-indigo-400" aria-hidden="true" />
                <h4 className="text-sm font-semibold text-white">S4PRED Prediction Not Requested</h4>
                <p className="mx-auto mt-1 max-w-sm text-xs text-slate-400">
                  Secondary structure prediction was not included in this evaluation run. Enable &quot;Run S4PRED Secondary Structure Prediction&quot; in the batch controls above.
                </p>
              </div>
            )}
          </div>
        )}
      </div>
    </section>
  );
};

export default CandidateSequenceDetailCard;
