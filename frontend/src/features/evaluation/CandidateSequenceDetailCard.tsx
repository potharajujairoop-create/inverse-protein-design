import React, { useState } from 'react';
import {
  CandidateSequenceEvaluation,
  CandidateSecondaryStructurePrediction,
} from '@/types/api';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';
import {
  Copy,
  Check,
  Dna,
  CheckCircle2,
  AlertCircle,
  Sparkles,
  GitCompare,
  Info,
} from 'lucide-react';

interface CandidateSequenceDetailCardProps {
  candidate: CandidateSequenceEvaluation;
}

// Type guard for S4PRED secondary structure prediction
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

// Canonical amino acid classification for composition visualization
const AA_CLASSES: { name: string; aas: string[]; color: string }[] = [
  { name: 'Hydrophobic', aas: ['A', 'V', 'I', 'L', 'M', 'F', 'Y', 'W'], color: 'bg-emerald-50 text-emerald-800 border-emerald-200' },
  { name: 'Polar Uncharged', aas: ['S', 'T', 'N', 'Q'], color: 'bg-sky-50 text-sky-800 border-sky-200' },
  { name: 'Basic (+)', aas: ['K', 'R', 'H'], color: 'bg-indigo-50 text-indigo-800 border-indigo-200' },
  { name: 'Acidic (-)', aas: ['D', 'E'], color: 'bg-red-50 text-red-800 border-red-200' },
  { name: 'Special (Pro, Gly, Cys)', aas: ['P', 'G', 'C'], color: 'bg-amber-50 text-amber-800 border-amber-200' },
];

export const CandidateSequenceDetailCard: React.FC<CandidateSequenceDetailCardProps> = ({
  candidate,
}) => {
  const [copiedSeq, setCopiedSeq] = useState<boolean>(false);
  const [copiedFasta, setCopiedFasta] = useState<boolean>(false);
  const [activeTab, setActiveTab] = useState<'overview' | 'composition' | 'alignment' | 's4pred'>('overview');

  const handleCopySequence = () => {
    navigator.clipboard.writeText(candidate.sequence);
    setCopiedSeq(true);
    setTimeout(() => setCopiedSeq(false), 2000);
  };

  const handleCopyFasta = () => {
    const header = `>${candidate.candidate_id} | len=${candidate.sequence_length} | valid=${candidate.validation_status}`;
    const fasta = `${header}\n${candidate.sequence}`;
    navigator.clipboard.writeText(fasta);
    setCopiedFasta(true);
    setTimeout(() => setCopiedFasta(false), 2000);
  };

  const s4pred = isCandidateSecondaryStructurePrediction(candidate.secondary_structure)
    ? candidate.secondary_structure
    : null;

  const physico = candidate.physicochemical_properties;

  return (
    <Card className="border border-slate-200 shadow-sm">
      <CardHeader className="pb-3 border-b border-slate-100 bg-slate-50/50">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <span className="p-1.5 rounded-md bg-blue-100 text-blue-700">
                <Dna className="h-4 w-4" />
              </span>
              <CardTitle className="text-base font-semibold text-slate-900 font-mono">
                {candidate.candidate_id}
              </CardTitle>
              {candidate.validation_status === 'valid' ? (
                <Badge variant="success" className="text-xs gap-1 font-medium">
                  <CheckCircle2 className="h-3 w-3" />
                  Canonical Valid
                </Badge>
              ) : (
                <Badge variant="destructive" className="text-xs gap-1 font-medium">
                  <AlertCircle className="h-3 w-3" />
                  Validation Failed
                </Badge>
              )}
            </div>
            <CardDescription className="text-xs text-slate-500 mt-1">
              Length: <span className="font-mono text-slate-700 font-semibold">{candidate.sequence_length} AA</span>
              {candidate.source_models && candidate.source_models.length > 0 && (
                <> | Generator: <span className="font-mono text-slate-700">{candidate.source_models.join(', ')}</span></>
              )}
            </CardDescription>
          </div>

          <div className="flex items-center gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={handleCopySequence}
              className="text-xs h-8 gap-1.5 text-slate-700 border-slate-300 hover:bg-slate-100"
            >
              {copiedSeq ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
              {copiedSeq ? 'Copied Sequence' : 'Copy Sequence'}
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={handleCopyFasta}
              className="text-xs h-8 gap-1.5 text-slate-700 border-slate-300 hover:bg-slate-100"
            >
              {copiedFasta ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <Copy className="h-3.5 w-3.5" />}
              {copiedFasta ? 'Copied FASTA' : 'Copy FASTA'}
            </Button>
          </div>
        </div>

        {/* Navigation Tabs */}
        <div className="flex items-center gap-1 border-b border-slate-200 pt-3 -mb-3">
          <button
            onClick={() => setActiveTab('overview')}
            className={`px-3 py-1.5 text-xs font-medium border-b-2 transition-colors ${
              activeTab === 'overview'
                ? 'border-blue-600 text-blue-700'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            Sequence & Descriptors
          </button>
          <button
            onClick={() => setActiveTab('composition')}
            className={`px-3 py-1.5 text-xs font-medium border-b-2 transition-colors ${
              activeTab === 'composition'
                ? 'border-blue-600 text-blue-700'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            Residue Composition
          </button>
          <button
            onClick={() => setActiveTab('alignment')}
            className={`px-3 py-1.5 text-xs font-medium border-b-2 transition-colors ${
              activeTab === 'alignment'
                ? 'border-blue-600 text-blue-700'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            Pairwise Alignment
          </button>
          <button
            onClick={() => setActiveTab('s4pred')}
            className={`px-3 py-1.5 text-xs font-medium border-b-2 transition-colors flex items-center gap-1 ${
              activeTab === 's4pred'
                ? 'border-blue-600 text-blue-700'
                : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            <Sparkles className="h-3 w-3 text-indigo-500" />
            S4PRED Secondary Structure
          </button>
        </div>
      </CardHeader>

      <CardContent className="p-5 space-y-5">
        {/* Validation Errors Alert if any */}
        {candidate.validation_errors && candidate.validation_errors.length > 0 && (
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertTitle>Sequence Validation Issues</AlertTitle>
            <AlertDescription>
              <ul className="list-disc list-inside space-y-0.5 mt-1">
                {candidate.validation_errors.map((err, idx) => (
                  <li key={idx} className="font-mono text-xs">{err}</li>
                ))}
              </ul>
            </AlertDescription>
          </Alert>
        )}

        {/* TAB 1: OVERVIEW */}
        {activeTab === 'overview' && (
          <div className="space-y-5">
            {/* Full Sequence Display Box */}
            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-xs text-slate-500">
                <span className="font-semibold uppercase tracking-wider text-[11px] text-slate-600">
                  Amino Acid Sequence ({candidate.sequence_length} Residues)
                </span>
                <span className="font-mono text-[11px]">Select text or use copy button</span>
              </div>
              <div className="p-3.5 rounded-lg bg-slate-900 text-cyan-300 font-mono text-xs break-all leading-relaxed select-all border border-slate-800 shadow-inner">
                {candidate.sequence}
              </div>
            </div>

            {/* Physicochemical Metrics Grid */}
            <div className="space-y-2">
              <span className="font-semibold uppercase tracking-wider text-[11px] text-slate-600 block">
                Theoretical Physicochemical Descriptors (ProtParam)
              </span>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                <div className="p-3 rounded-lg border border-slate-200 bg-slate-50/50">
                  <span className="text-[11px] font-medium text-slate-500 block">Molecular Weight</span>
                  <div className="text-base font-bold text-slate-900 mt-1 font-mono">
                    {physico?.molecular_weight_da !== null && physico?.molecular_weight_da !== undefined
                      ? `${physico.molecular_weight_da.toLocaleString(undefined, { minimumFractionDigits: 1, maximumFractionDigits: 2 })} Da`
                      : '—'}
                  </div>
                  <span className="text-[10px] text-slate-400 block mt-0.5">Includes terminal H₂O</span>
                </div>

                <div className="p-3 rounded-lg border border-slate-200 bg-slate-50/50">
                  <span className="text-[11px] font-medium text-slate-500 block">GRAVY Index</span>
                  <div className="text-base font-bold text-slate-900 mt-1 font-mono">
                    {physico?.gravy !== null && physico?.gravy !== undefined
                      ? physico.gravy.toFixed(3)
                      : '—'}
                  </div>
                  <span className="text-[10px] text-slate-400 block mt-0.5">
                    {physico?.gravy !== null && physico?.gravy !== undefined
                      ? physico.gravy < 0 ? 'Hydrophilic propensity' : 'Hydrophobic propensity'
                      : 'Kyte & Doolittle'}
                  </span>
                </div>

                <div className="p-3 rounded-lg border border-slate-200 bg-slate-50/50">
                  <span className="text-[11px] font-medium text-slate-500 block">Theoretical pI</span>
                  <div className="text-base font-bold text-slate-900 mt-1 font-mono">
                    {physico?.isoelectric_point !== null && physico?.isoelectric_point !== undefined
                      ? physico.isoelectric_point.toFixed(2)
                      : '—'}
                  </div>
                  <span className="text-[10px] text-slate-400 block mt-0.5">Net neutral charge pH</span>
                </div>

                <div className="p-3 rounded-lg border border-slate-200 bg-slate-50/50">
                  <span className="text-[11px] font-medium text-slate-500 block">Instability Index</span>
                  <div className="text-base font-bold text-slate-900 mt-1 font-mono">
                    {physico?.instability_index !== null && physico?.instability_index !== undefined
                      ? physico.instability_index.toFixed(2)
                      : '—'}
                  </div>
                  <span className="text-[10px] text-slate-500 block mt-0.5">
                    {physico?.instability_index !== null && physico?.instability_index !== undefined ? (
                      physico.instability_index < 40.0 ? (
                        <span className="text-emerald-700 font-medium">Predicted Stable (&lt; 40)</span>
                      ) : physico.instability_index > 40.0 ? (
                        <span className="text-amber-700 font-medium">Predicted Unstable (&gt; 40)</span>
                      ) : (
                        <span className="text-slate-600">Threshold (40.0)</span>
                      )
                    ) : (
                      'Guruprasad heuristic'
                    )}
                  </span>
                </div>
              </div>
            </div>

            {/* Preserved Generator Scores */}
            {candidate.model_scores && Object.keys(candidate.model_scores).length > 0 && (
              <div className="space-y-2">
                <span className="font-semibold uppercase tracking-wider text-[11px] text-slate-600 block">
                  Native Model Inference Scores
                </span>
                <div className="flex flex-wrap gap-2">
                  {Object.entries(candidate.model_scores).map(([model, score]) => (
                    <div key={model} className="p-2.5 rounded border border-slate-200 bg-white font-mono text-xs flex items-center gap-2">
                      <span className="font-semibold text-slate-700">{model}:</span>
                      <span className="font-bold text-blue-700">
                        {score !== null && score !== undefined ? score.toFixed(4) : '—'}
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
          <div className="space-y-5">
            <div>
              <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-600 mb-1">
                Canonical Amino Acid Composition
              </h4>
              <p className="text-xs text-slate-500">
                Absolute residue counts and percentages relative to sequence length ({candidate.sequence_length} AA).
              </p>
            </div>

            {/* Classified Composition Groups */}
            <div className="space-y-4">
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
                  <div key={cls.name} className={`p-3.5 rounded-lg border ${cls.color} space-y-2`}>
                    <div className="flex items-center justify-between text-xs">
                      <span className="font-bold">{cls.name}</span>
                      <span className="font-mono text-slate-700 font-semibold">
                        {totalInClass} AA ({pctInClass.toFixed(1)}%)
                      </span>
                    </div>
                    <div className="grid grid-cols-4 sm:grid-cols-8 gap-2">
                      {cls.aas.map((aa) => {
                        const count = candidate.amino_acid_counts[aa] || 0;
                        const pct = candidate.amino_acid_percentages[aa] || 0.0;
                        return (
                          <div key={aa} className="p-1.5 rounded bg-white border border-slate-200/80 text-center shadow-2xs">
                            <span className="font-mono font-bold text-slate-800 text-xs block">{aa}</span>
                            <span className="font-mono text-[11px] text-slate-600 block">{count}</span>
                            <span className="font-mono text-[10px] text-slate-400 block">{pct.toFixed(1)}%</span>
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
          <div className="space-y-4">
            {candidate.alignment ? (
              <div className="space-y-4">
                {/* Alignment Metrics Banner */}
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                  <div className="p-2.5 rounded border border-slate-200 bg-slate-50">
                    <span className="text-[11px] text-slate-500 block">Sequence Identity</span>
                    <span className="text-base font-bold text-slate-900 font-mono">
                      {candidate.alignment.sequence_identity !== null
                        ? `${(candidate.alignment.sequence_identity * 100).toFixed(1)}%`
                        : '—'}
                    </span>
                  </div>
                  <div className="p-2.5 rounded border border-slate-200 bg-slate-50">
                    <span className="text-[11px] text-slate-500 block">Sequence Similarity</span>
                    <span className="text-base font-bold text-slate-900 font-mono">
                      {candidate.alignment.sequence_similarity !== null
                        ? `${(candidate.alignment.sequence_similarity * 100).toFixed(1)}%`
                        : '—'}
                    </span>
                  </div>
                  <div className="p-2.5 rounded border border-slate-200 bg-slate-50">
                    <span className="text-[11px] text-slate-500 block">Alignment Score</span>
                    <span className="text-base font-bold text-slate-900 font-mono">
                      {candidate.alignment.alignment_score !== null
                        ? candidate.alignment.alignment_score.toFixed(1)
                        : '—'}
                    </span>
                  </div>
                  <div className="p-2.5 rounded border border-slate-200 bg-slate-50">
                    <span className="text-[11px] text-slate-500 block">Coverage</span>
                    <span className="text-base font-bold text-slate-900 font-mono">
                      {candidate.alignment.alignment_coverage !== null
                        ? `${(candidate.alignment.alignment_coverage * 100).toFixed(1)}%`
                        : '—'}
                    </span>
                  </div>
                </div>

                {/* Mutation Counts */}
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <Badge variant="outline" className="font-mono">
                    Matches: {candidate.alignment.num_matches}
                  </Badge>
                  <Badge variant="outline" className="font-mono">
                    Substitutions: {candidate.alignment.num_substitutions}
                  </Badge>
                  <Badge variant="outline" className="font-mono">
                    Insertions: {candidate.alignment.num_insertions}
                  </Badge>
                  <Badge variant="outline" className="font-mono">
                    Deletions: {candidate.alignment.num_deletions}
                  </Badge>
                </div>

                {/* Visual Formatted Alignment */}
                {candidate.alignment.formatted_alignment && (
                  <div className="space-y-1.5">
                    <span className="font-semibold uppercase tracking-wider text-[11px] text-slate-600 block">
                      Pairwise Global Alignment (BLOSUM62)
                    </span>
                    <pre className="p-4 rounded-lg bg-slate-900 text-emerald-400 font-mono text-xs overflow-x-auto leading-relaxed border border-slate-800 shadow-inner">
                      {candidate.alignment.formatted_alignment}
                    </pre>
                  </div>
                )}

                {/* Substitutions Detail List */}
                {candidate.alignment.substitutions && candidate.alignment.substitutions.length > 0 && (
                  <div className="space-y-2">
                    <span className="font-semibold uppercase tracking-wider text-[11px] text-slate-600 block">
                      Mapped Residue Substitutions ({candidate.alignment.substitutions.length})
                    </span>
                    <div className="flex flex-wrap gap-1.5 max-h-40 overflow-y-auto p-2.5 rounded border border-slate-200 bg-slate-50/50">
                      {candidate.alignment.substitutions.map((sub, idx) => (
                        <span
                          key={idx}
                          className={`font-mono text-[11px] px-2 py-0.5 rounded border ${
                            sub.is_conservative
                              ? 'bg-sky-50 text-sky-800 border-sky-200'
                              : 'bg-amber-50 text-amber-800 border-amber-200'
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
              <div className="p-8 text-center border-dashed border-2 border-slate-200 rounded-lg">
                <GitCompare className="h-8 w-8 text-slate-400 mx-auto mb-2" />
                <h4 className="text-sm font-semibold text-slate-700">Pairwise Alignment Unavailable</h4>
                <p className="text-xs text-slate-500 max-w-sm mx-auto mt-1">
                  No target reference sequence was supplied for this evaluation run. Run batch evaluation with a reference sequence to enable BLOSUM62 alignment and mutation mapping.
                </p>
              </div>
            )}
          </div>
        )}

        {/* TAB 4: S4PRED */}
        {activeTab === 's4pred' && (
          <div className="space-y-5">
            {s4pred ? (
              s4pred.status === 'calculated' ? (
                <div className="space-y-5">
                  {/* S4PRED Composition Chips */}
                  <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
                    <div className="p-3 rounded-lg border border-purple-200 bg-purple-50/50">
                      <span className="text-[11px] font-medium text-purple-700 block">Predicted Helix (H)</span>
                      <span className="text-lg font-bold text-purple-900 font-mono">
                        {s4pred.helix_percentage.toFixed(1)}%
                      </span>
                    </div>

                    <div className="p-3 rounded-lg border border-amber-200 bg-amber-50/50">
                      <span className="text-[11px] font-medium text-amber-700 block">Predicted Strand (E)</span>
                      <span className="text-lg font-bold text-amber-900 font-mono">
                        {s4pred.strand_percentage.toFixed(1)}%
                      </span>
                    </div>

                    <div className="p-3 rounded-lg border border-slate-200 bg-slate-50">
                      <span className="text-[11px] font-medium text-slate-600 block">Predicted Coil (C)</span>
                      <span className="text-lg font-bold text-slate-900 font-mono">
                        {s4pred.coil_percentage.toFixed(1)}%
                      </span>
                    </div>

                    <div className="p-3 rounded-lg border border-indigo-200 bg-indigo-50/50">
                      <span className="text-[11px] font-medium text-indigo-700 block">Mean Confidence</span>
                      <span className="text-lg font-bold text-indigo-900 font-mono">
                        {s4pred.mean_confidence.toFixed(2)} / 9
                      </span>
                    </div>
                  </div>

                  {/* Residue Prediction Sequence Track */}
                  <div className="space-y-2">
                    <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-1 text-xs">
                      <span className="font-semibold uppercase tracking-wider text-[11px] text-slate-700">
                        Per-Residue Secondary Structure &amp; Confidence Track
                      </span>
                      <div className="flex items-center gap-3 text-[11px]">
                        <span className="flex items-center gap-1">
                          <span className="h-2.5 w-2.5 rounded-sm bg-purple-500 inline-block" /> H (Helix)
                        </span>
                        <span className="flex items-center gap-1">
                          <span className="h-2.5 w-2.5 rounded-sm bg-amber-500 inline-block" /> E (Strand)
                        </span>
                        <span className="flex items-center gap-1">
                          <span className="h-2.5 w-2.5 rounded-sm bg-slate-400 inline-block" /> C (Coil)
                        </span>
                        <span className="text-slate-400">Digit: Conf (0–9)</span>
                      </div>
                    </div>

                    {/* Horizontal scrollable residue tiles */}
                    <div className="p-3 rounded-lg border border-slate-200 bg-slate-50/50 overflow-x-auto">
                      <div className="flex gap-1 min-w-max pb-1">
                        {s4pred.residue_predictions.map((res, idx) => {
                          const stateColor =
                            res.predicted_state === 'H'
                              ? 'bg-purple-100 text-purple-900 border-purple-300'
                              : res.predicted_state === 'E'
                              ? 'bg-amber-100 text-amber-900 border-amber-300'
                              : 'bg-slate-200 text-slate-900 border-slate-300';

                          return (
                            <div
                              key={idx}
                              title={`Pos ${res.index + 1}: ${res.amino_acid} -> ${res.predicted_state} (Conf ${res.confidence}/9) | P(H)=${res.prob_helix.toFixed(2)}, P(E)=${res.prob_strand.toFixed(2)}, P(C)=${res.prob_coil.toFixed(2)}`}
                              className="flex flex-col items-center text-center cursor-help select-none"
                            >
                              <span className="font-mono text-[10px] text-slate-500">{res.amino_acid}</span>
                              <span className={`w-5 h-5 rounded flex items-center justify-center font-mono font-bold text-[10px] border my-0.5 ${stateColor}`}>
                                {res.predicted_state}
                              </span>
                              <span className="font-mono text-[9px] text-slate-400">{res.confidence}</span>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  </div>

                  {/* P-SEA Target Structure Comparison if available */}
                  {s4pred.target_comparison ? (
                    <div className="p-4 rounded-lg border border-blue-200 bg-blue-50/40 space-y-3">
                      <div className="flex items-center justify-between">
                        <h4 className="text-xs font-semibold uppercase tracking-wider text-blue-900 flex items-center gap-1.5">
                          <Sparkles className="h-3.5 w-3.5 text-blue-600" />
                          P-SEA Target Backbone Structural Agreement
                        </h4>
                        <Badge variant="outline" className="bg-white text-blue-800 border-blue-300 font-mono text-xs">
                          Q3 Agreement: {s4pred.target_comparison.q3_target_agreement !== null ? `${s4pred.target_comparison.q3_target_agreement.toFixed(1)}%` : '—'}
                        </Badge>
                      </div>

                      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
                        <div className="p-2 rounded bg-white border border-blue-100">
                          <span className="text-[10px] text-slate-500 block">Method</span>
                          <span className="font-mono font-medium text-slate-800">{s4pred.target_comparison.assignment_method}</span>
                        </div>
                        <div className="p-2 rounded bg-white border border-blue-100">
                          <span className="text-[10px] text-slate-500 block">Comparable Residues</span>
                          <span className="font-mono font-bold text-slate-800">{s4pred.target_comparison.comparable_residues}</span>
                        </div>
                        <div className="p-2 rounded bg-white border border-blue-100">
                          <span className="text-[10px] text-slate-500 block">Unresolved Residues</span>
                          <span className="font-mono font-medium text-slate-800">{s4pred.target_comparison.unresolved_residues}</span>
                        </div>
                      </div>

                      {/* 3x3 Confusion Matrix */}
                      {s4pred.target_comparison.confusion_matrix && (
                        <div className="space-y-1.5">
                          <span className="text-[11px] font-semibold text-slate-700 block">
                            Confusion Matrix (Target Assigned vs. Predicted)
                          </span>
                          <div className="overflow-x-auto rounded border border-blue-200 bg-white">
                            <table className="w-full text-xs font-mono text-center">
                              <thead className="bg-slate-50 text-[10px] text-slate-500">
                                <tr>
                                  <th className="p-1.5 text-left">Target \ Pred</th>
                                  <th className="p-1.5 text-purple-700">Helix (H)</th>
                                  <th className="p-1.5 text-amber-700">Strand (E)</th>
                                  <th className="p-1.5 text-slate-700">Coil (C)</th>
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-slate-100 text-[11px]">
                                {['H', 'E', 'C'].map((tgt) => (
                                  <tr key={tgt}>
                                    <td className="p-1.5 font-bold text-left bg-slate-50/50">{tgt}</td>
                                    {['H', 'E', 'C'].map((prd) => (
                                      <td key={prd} className="p-1.5">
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
                    <div className="p-3 rounded-lg border border-slate-200 bg-slate-50/50 text-xs text-slate-500 flex items-start gap-2">
                      <Info className="h-4 w-4 text-slate-400 shrink-0 mt-0.5" />
                      <span>
                        Target PDB structural comparison (P-SEA) is not available. To evaluate structural agreement against a reference backbone, supply the target structure coordinates during evaluation.
                      </span>
                    </div>
                  )}
                </div>
              ) : (
                <Alert variant="warning">
                  <AlertCircle className="h-4 w-4" />
                  <AlertTitle>S4PRED Prediction Failed</AlertTitle>
                  <AlertDescription>
                    {s4pred.error_message || 'S4PRED secondary structure prediction could not be computed for this candidate.'}
                  </AlertDescription>
                </Alert>
              )
            ) : (
              <div className="p-8 text-center border-dashed border-2 border-slate-200 rounded-lg">
                <Sparkles className="h-8 w-8 text-indigo-400 mx-auto mb-2" />
                <h4 className="text-sm font-semibold text-slate-700">S4PRED Prediction Not Requested</h4>
                <p className="text-xs text-slate-500 max-w-sm mx-auto mt-1">
                  Secondary structure prediction was not included in this evaluation run. Check &quot;Run S4PRED Secondary Structure Prediction&quot; in the batch controls above to generate 3-state predictions and confidence tracks.
                </p>
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
};

export default CandidateSequenceDetailCard;
