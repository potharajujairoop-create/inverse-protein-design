import React, { useState, useEffect, useRef } from 'react';
import { ProcessedStructureResponse } from '@/types/api';
import { BackboneTracePreview } from '@/features/structure/BackboneTracePreview';
import {
  Dna,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  Copy,
  Check,
  Cpu,
  Info,
  Search,
  Activity,
} from 'lucide-react';

interface ProcessedStructureCardProps {
  data: ProcessedStructureResponse;
}

export const ProcessedStructureCard: React.FC<ProcessedStructureCardProps> = ({ data }) => {
  const [copyStatus, setCopyStatus] = useState<'idle' | 'copied' | 'error'>('idle');
  const [residueFilter, setResidueFilter] = useState<string>('');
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

  const handleCopySequence = async () => {
    if (!data.extracted_sequence) return;
    try {
      if (!navigator.clipboard || typeof navigator.clipboard.writeText !== 'function') {
        throw new Error('Clipboard API unavailable');
      }
      await navigator.clipboard.writeText(data.extracted_sequence);
      setCopyStatus('copied');
      scheduleCopyReset();
    } catch {
      setCopyStatus('error');
      scheduleCopyReset();
    }
  };

  // Preserve exact residue filtering semantics
  const filteredResidues = data.residue_mappings.filter((r) => {
    if (!residueFilter.trim()) return true;
    const q = residueFilter.trim().toLowerCase();
    return (
      r.sequence_index.toString().includes(q) ||
      r.pdb_resseq.toString().includes(q) ||
      r.amino_acid_1.toLowerCase().includes(q) ||
      r.amino_acid_3.toLowerCase().includes(q) ||
      (r.missing_atoms && r.missing_atoms.some((a) => a.toLowerCase().includes(q)))
    );
  });

  const modelCards = [
    {
      name: 'ProteinSolver',
      compatible: data.proteinsolver_compatible,
      issues: data.proteinsolver_status.issues,
      description: 'Graph convolutional network modeling pairwise Cα distance graphs.',
    },
    {
      name: 'ProteinMPNN',
      compatible: data.proteinmpnn_compatible,
      issues: data.proteinmpnn_status.issues,
      description: 'Message-passing neural network evaluating N, CA, C, O backbone geometries.',
    },
    {
      name: 'ESM-IF1',
      compatible: data.esmif1_compatible,
      issues: data.esmif1_status.issues,
      description: 'Geometric invariant transformer requiring continuous resolved backbone coordinates.',
    },
  ];

  return (
    <section
      aria-labelledby="processed-card-title"
      className="overflow-hidden rounded-xl border border-slate-800/90 bg-[#0b1426]/95 shadow-lg shadow-slate-950/35"
    >
      {/* Header & Structural Metadata Bar */}
      <div className="border-b border-slate-800/80 bg-[#070e1d]/90 p-5 sm:p-6 space-y-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-2.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-cyan-500/30 bg-cyan-500/10 text-cyan-300">
              <Dna className="h-4 w-4" aria-hidden="true" />
            </div>
            <div>
              <h2 id="processed-card-title" className="text-base font-semibold text-white">
                3. Preprocessing Verification &amp; Model Compatibility
              </h2>
              <p className="mt-0.5 text-xs text-slate-400">
                Validated backbone coordinates, residue continuity, and inverse-folding generator readiness.
              </p>
            </div>
          </div>

          <div className="shrink-0">
            {data.validation_status === 'PASSED' ? (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-500/35 bg-emerald-500/15 px-3 py-1 text-xs font-semibold text-emerald-200">
                <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                Validation: PASSED
              </span>
            ) : data.validation_status === 'WARNINGS' ? (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-500/35 bg-amber-500/15 px-3 py-1 text-xs font-semibold text-amber-200">
                <AlertTriangle className="h-3.5 w-3.5" aria-hidden="true" />
                Validation: WARNINGS
              </span>
            ) : (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-red-500/40 bg-red-500/15 px-3 py-1 text-xs font-semibold text-red-200">
                <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                Validation: FAILED
              </span>
            )}
          </div>
        </div>

        <div className="grid grid-cols-2 gap-3 border-t border-slate-800/80 pt-3.5 text-xs sm:grid-cols-4">
          <div>
            <span className="block text-[11px] text-slate-400">Input File</span>
            <span
              className="mt-0.5 block truncate font-medium text-white"
              title={data.input_filename}
            >
              {data.input_filename}
            </span>
          </div>
          <div>
            <span className="block text-[11px] text-slate-400">Selected Chain</span>
            <span className="mt-0.5 block font-mono font-bold text-cyan-300">
              Chain {data.selected_chain}
            </span>
          </div>
          <div>
            <span className="block text-[11px] text-slate-400">Model Index</span>
            <span className="mt-0.5 block font-mono font-semibold text-white">
              Index {data.model_id}
            </span>
          </div>
          <div>
            <span className="block text-[11px] text-slate-400">Sequence Length</span>
            <span className="mt-0.5 block font-mono font-bold text-white">
              {data.sequence_length} AA
            </span>
          </div>
        </div>
      </div>

      <div className="p-5 sm:p-6 space-y-6">
        {/* Validation Messages Block */}
        {(data.validation_errors.length > 0 ||
          data.validation_warnings.length > 0 ||
          data.informational_messages.length > 0) && (
          <div className="space-y-3">
            {data.validation_errors.length > 0 && (
              <div
                role="alert"
                className="flex items-start gap-3 rounded-lg border border-red-500/40 bg-red-950/40 p-4 text-xs text-red-100"
              >
                <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" aria-hidden="true" />
                <div>
                  <div className="font-semibold text-red-200">
                    Critical Validation Errors ({data.validation_errors.length})
                  </div>
                  <ul className="mt-1.5 list-disc space-y-1 pl-4 text-red-100/90">
                    {data.validation_errors.map((err, i) => (
                      <li key={i}>{err}</li>
                    ))}
                  </ul>
                </div>
              </div>
            )}

            {data.validation_warnings.length > 0 && (
              <div
                role="status"
                className="flex items-start gap-3 rounded-lg border border-amber-500/35 bg-amber-950/35 p-4 text-xs text-amber-100"
              >
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" aria-hidden="true" />
                <div>
                  <div className="font-semibold text-amber-200">
                    Validation Warnings ({data.validation_warnings.length})
                  </div>
                  <ul className="mt-1.5 list-disc space-y-1 pl-4 text-amber-100/90">
                    {data.validation_warnings.map((warn, i) => (
                      <li key={i}>{warn}</li>
                    ))}
                  </ul>
                </div>
              </div>
            )}

            {data.informational_messages.length > 0 && (
              <div className="flex items-start gap-3 rounded-lg border border-cyan-500/30 bg-cyan-950/25 p-4 text-xs text-cyan-100">
                <Info className="mt-0.5 h-4 w-4 shrink-0 text-cyan-400" aria-hidden="true" />
                <div>
                  <div className="font-semibold text-cyan-200">Processing Notes</div>
                  <ul className="mt-1.5 list-disc space-y-0.5 pl-4 text-slate-300">
                    {data.informational_messages.map((info, i) => (
                      <li key={i}>{info}</li>
                    ))}
                  </ul>
                </div>
              </div>
            )}
          </div>
        )}

        {/* Extracted FASTA Sequence Section */}
        <div className="space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-xs font-semibold uppercase tracking-wider text-slate-200">
                Extracted Canonical Amino Acid Sequence
              </span>
              <span className="rounded border border-cyan-500/30 bg-cyan-500/10 px-2 py-0.5 font-mono text-[11px] text-cyan-200">
                {data.sequence_length} Residues
              </span>
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={handleCopySequence}
                disabled={!data.extracted_sequence}
                aria-label="Copy extracted canonical FASTA amino acid sequence to clipboard"
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-700 bg-[#070e1d] px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 disabled:cursor-not-allowed disabled:opacity-50 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#0b1426]"
              >
                {copyStatus === 'copied' ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
                    <span className="text-emerald-300">Copied!</span>
                  </>
                ) : copyStatus === 'error' ? (
                  <>
                    <AlertTriangle className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                    <span className="text-amber-300">Clipboard blocked</span>
                  </>
                ) : (
                  <>
                    <Copy className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                    <span>Copy FASTA Sequence</span>
                  </>
                )}
              </button>
            </div>
          </div>

          <div
            tabIndex={0}
            aria-label="Extracted canonical amino acid sequence"
            className="rounded-lg border border-slate-800 bg-[#040914] p-4 font-mono text-xs leading-relaxed tracking-wider text-cyan-100 break-all select-all focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
          >
            {data.extracted_sequence}
          </div>
          {copyStatus === 'error' && (
            <p role="status" className="text-[11px] text-amber-300">
              Clipboard access unavailable in this browser context. Select the sequence block above to copy manually.
            </p>
          )}
        </div>

        {/* Real 2D C-alpha Coordinate Projection */}
        <BackboneTracePreview
          caCoordinates={data.backbone_coordinates?.CA}
          selectedChain={data.selected_chain}
        />

        {/* Inverse-Folding Model Compatibility Grid */}
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-mono text-xs font-semibold uppercase tracking-wider text-slate-200">
              Inverse-Folding Generator Compatibility
            </span>
            <span className="text-[11px] text-slate-400">
              Backend structural compatibility evaluation
            </span>
          </div>

          <div className="grid grid-cols-1 gap-3.5 md:grid-cols-3">
            {modelCards.map((model) => (
              <div
                key={model.name}
                className="flex flex-col justify-between rounded-lg border border-slate-800/90 bg-[#070e1d]/95 p-4 space-y-2.5"
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <Cpu className="h-4 w-4 text-cyan-400" aria-hidden="true" />
                      <span className="text-xs font-bold text-white">{model.name}</span>
                    </div>
                    {model.compatible ? (
                      <span className="inline-flex items-center gap-1 rounded border border-emerald-500/35 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-semibold text-emerald-200">
                        <CheckCircle2 className="h-2.5 w-2.5" aria-hidden="true" />
                        Compatible
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 rounded border border-red-500/40 bg-red-500/15 px-2 py-0.5 text-[10px] font-semibold text-red-200">
                        <XCircle className="h-2.5 w-2.5" aria-hidden="true" />
                        Incompatible
                      </span>
                    )}
                  </div>
                  <p className="mt-2 text-[11px] leading-relaxed text-slate-400">
                    {model.description}
                  </p>
                </div>

                {model.issues.length > 0 && (
                  <div className="border-t border-slate-800 pt-2 text-[11px] text-red-300 space-y-0.5">
                    {model.issues.map((issue, idx) => (
                      <div key={idx}>• {issue}</div>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>

        {/* Structural Continuity & Gaps Summary */}
        <div className="rounded-lg border border-slate-800/90 bg-[#070e1d]/95 p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="inline-flex items-center gap-2 text-xs font-semibold text-white">
              <Activity className="h-4 w-4 text-teal-400" aria-hidden="true" />
              Structural Continuity &amp; Backbone Integrity Summary
            </span>
            <span className="font-mono text-[11px] text-slate-400">
              Chain Breaks: {data.chain_breaks.length} | Missing Atoms:{' '}
              {Object.keys(data.missing_atoms).length}
            </span>
          </div>

          <div className="grid grid-cols-1 gap-3 text-xs sm:grid-cols-3">
            <div className="rounded-lg border border-slate-800 bg-[#050b16] p-3">
              <span className="block text-[11px] text-slate-400">Chain Breaks (Physical Gaps)</span>
              {data.chain_breaks.length > 0 ? (
                <span className="mt-1 block font-semibold text-amber-300">
                  {data.chain_breaks.length} break(s) at index [{data.chain_breaks.join(', ')}]
                </span>
              ) : (
                <span className="mt-1 block font-medium text-emerald-300">
                  None (Continuous Backbone)
                </span>
              )}
            </div>

            <div className="rounded-lg border border-slate-800 bg-[#050b16] p-3">
              <span className="block text-[11px] text-slate-400">Missing Residues (Gaps)</span>
              {data.missing_residues.length > 0 ? (
                <span className="mt-1 block font-semibold text-amber-300">
                  {data.missing_residues.length} gap(s) at index [{data.missing_residues.join(', ')}]
                </span>
              ) : (
                <span className="mt-1 block font-medium text-emerald-300">
                  None (No Sequence Gaps)
                </span>
              )}
            </div>

            <div className="rounded-lg border border-slate-800 bg-[#050b16] p-3">
              <span className="block text-[11px] text-slate-400">Missing Backbone Atoms</span>
              {Object.keys(data.missing_atoms).length > 0 ? (
                <span className="mt-1 block font-semibold text-amber-300">
                  {Object.keys(data.missing_atoms).length} residue(s) affected
                </span>
              ) : (
                <span className="mt-1 block font-medium text-emerald-300">
                  None (Complete N-CA-C-O)
                </span>
              )}
            </div>
          </div>
        </div>

        {/* Detailed Searchable Residue Mapping Table */}
        <div className="space-y-3">
          <div className="flex flex-col gap-2.5 sm:flex-row sm:items-center sm:justify-between">
            <div>
              <span className="block font-mono text-xs font-semibold uppercase tracking-wider text-slate-200">
                Residue Index &amp; Atomic Coordinate Mapping ({data.residue_mappings.length} Residues)
              </span>
              <span className="text-[11px] text-slate-400">
                PDB sequence numbering, insertion codes, and atomic completeness per residue position.
              </span>
            </div>

            <div className="relative w-full sm:w-64">
              <Search
                className="pointer-events-none absolute left-3 top-2.5 h-3.5 w-3.5 text-slate-400"
                aria-hidden="true"
              />
              <input
                type="text"
                aria-label="Filter residue index and atomic coordinate mapping"
                placeholder="Filter by index, residue, code..."
                value={residueFilter}
                onChange={(e) => setResidueFilter(e.target.value)}
                className="w-full rounded-lg border border-slate-700 bg-[#070e1d] py-1.5 pl-9 pr-3 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              />
            </div>
          </div>

          <div className="overflow-hidden rounded-lg border border-slate-800/90 bg-[#050b16]">
            <div className="max-h-80 overflow-x-auto overflow-y-auto">
              <table className="w-full min-w-[680px] text-left text-xs">
                <thead className="sticky top-0 z-10 border-b border-slate-800 bg-[#070e1d] font-mono text-[11px] text-slate-300 select-none">
                  <tr>
                    <th className="py-2.5 px-3">Seq Index</th>
                    <th className="py-2.5 px-3">PDB ResSeq</th>
                    <th className="py-2.5 px-3">iCode</th>
                    <th className="py-2.5 px-3">1-Letter</th>
                    <th className="py-2.5 px-3">3-Letter</th>
                    <th className="py-2.5 px-3">Standard</th>
                    <th className="py-2.5 px-3">Backbone</th>
                    <th className="py-2.5 px-3">Missing Atoms</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70 font-mono text-[11px]">
                  {filteredResidues.length > 0 ? (
                    filteredResidues.map((res) => (
                      <tr
                        key={res.sequence_index}
                        className="transition-colors hover:bg-slate-900/60"
                      >
                        <td className="py-2 px-3 font-bold text-slate-400">{res.sequence_index}</td>
                        <td className="py-2 px-3 font-bold text-slate-100">{res.pdb_resseq}</td>
                        <td className="py-2 px-3 text-slate-400">
                          {res.pdb_icode.trim() ? res.pdb_icode : '—'}
                        </td>
                        <td className="py-2 px-3 font-bold text-cyan-300">{res.amino_acid_1}</td>
                        <td className="py-2 px-3 text-slate-200">{res.amino_acid_3}</td>
                        <td className="py-2 px-3 font-sans">
                          {res.is_standard ? (
                            <span className="text-[11px] text-emerald-300">Yes</span>
                          ) : (
                            <span className="rounded border border-red-500/40 bg-red-500/15 px-1.5 py-0.5 text-[10px] text-red-200">
                              Non-std
                            </span>
                          )}
                        </td>
                        <td className="py-2 px-3 font-sans">
                          {res.has_complete_backbone ? (
                            <span className="text-[11px] text-emerald-300">Complete</span>
                          ) : (
                            <span className="rounded border border-amber-500/35 bg-amber-500/10 px-1.5 py-0.5 text-[10px] text-amber-200">
                              Missing
                            </span>
                          )}
                        </td>
                        <td className="py-2 px-3">
                          {res.missing_atoms && res.missing_atoms.length > 0 ? (
                            <div className="flex flex-wrap gap-1">
                              {res.missing_atoms.map((atom) => (
                                <span
                                  key={atom}
                                  className="rounded border border-red-500/40 bg-red-500/15 px-1.5 py-0.5 font-mono text-[10px] text-red-200"
                                >
                                  {atom}
                                </span>
                              ))}
                            </div>
                          ) : (
                            <span className="text-slate-600">—</span>
                          )}
                        </td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td
                        colSpan={8}
                        className="py-8 text-center font-sans text-xs text-slate-400"
                      >
                        No residue records match the filter criteria.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
};

export default ProcessedStructureCard;
