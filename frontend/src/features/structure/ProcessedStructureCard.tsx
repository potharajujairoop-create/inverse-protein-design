import React, { useState } from 'react';
import { ProcessedStructureResponse } from '@/types/api';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';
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
  const [copied, setCopied] = useState<boolean>(false);
  const [residueFilter, setResidueFilter] = useState<string>('');

  const handleCopySequence = () => {
    if (data.extracted_sequence) {
      navigator.clipboard.writeText(data.extracted_sequence);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    }
  };

  // Filter residue mappings by sequence index or amino acid code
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

  return (
    <Card className="border-slate-200 shadow-sm space-y-6">
      {/* Header */}
      <CardHeader className="border-b border-slate-100 bg-slate-50/50 pb-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="flex items-center gap-2">
            <Dna className="h-5 w-5 text-blue-600" />
            <div>
              <CardTitle className="text-base font-semibold">3. Preprocessing Verification & Model Compatibility</CardTitle>
              <CardDescription className="text-xs mt-0.5">
                Validated backbone coordinates, residue continuity, and inverse-folding generator readiness.
              </CardDescription>
            </div>
          </div>

          {/* Validation Status Badge */}
          <div>
            {data.validation_status === 'PASSED' ? (
              <Badge variant="success" className="gap-1.5 px-3 py-1 text-xs">
                <CheckCircle2 className="h-3.5 w-3.5" />
                Validation: PASSED
              </Badge>
            ) : data.validation_status === 'WARNINGS' ? (
              <Badge variant="warning" className="gap-1.5 px-3 py-1 text-xs">
                <AlertTriangle className="h-3.5 w-3.5" />
                Validation: WARNINGS
              </Badge>
            ) : (
              <Badge variant="destructive" className="gap-1.5 px-3 py-1 text-xs">
                <XCircle className="h-3.5 w-3.5" />
                Validation: FAILED
              </Badge>
            )}
          </div>
        </div>

        {/* Structural Metadata Bar */}
        <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 mt-4 pt-3 border-t border-slate-200 text-xs">
          <div>
            <span className="text-slate-400 block text-[11px]">Input File:</span>
            <span className="font-medium text-slate-800 truncate block" title={data.input_filename}>
              {data.input_filename}
            </span>
          </div>
          <div>
            <span className="text-slate-400 block text-[11px]">Selected Chain:</span>
            <span className="font-bold text-slate-800 font-mono">Chain {data.selected_chain}</span>
          </div>
          <div>
            <span className="text-slate-400 block text-[11px]">Model Index:</span>
            <span className="font-semibold text-slate-800">Index {data.model_id}</span>
          </div>
          <div>
            <span className="text-slate-400 block text-[11px]">Sequence Length:</span>
            <span className="font-bold text-slate-800">{data.sequence_length} AA</span>
          </div>
        </div>
      </CardHeader>

      <CardContent className="space-y-6 pt-2">
        {/* Validation Messages Block */}
        {(data.validation_errors.length > 0 ||
          data.validation_warnings.length > 0 ||
          data.informational_messages.length > 0) && (
          <div className="space-y-3">
            {data.validation_errors.length > 0 && (
              <Alert variant="destructive">
                <XCircle className="h-4 w-4" />
                <AlertTitle>Critical Validation Errors ({data.validation_errors.length})</AlertTitle>
                <AlertDescription>
                  <ul className="list-disc pl-4 space-y-1 mt-1 text-xs">
                    {data.validation_errors.map((err, i) => (
                      <li key={i}>{err}</li>
                    ))}
                  </ul>
                </AlertDescription>
              </Alert>
            )}

            {data.validation_warnings.length > 0 && (
              <Alert variant="warning">
                <AlertTriangle className="h-4 w-4" />
                <AlertTitle>Validation Warnings ({data.validation_warnings.length})</AlertTitle>
                <AlertDescription>
                  <ul className="list-disc pl-4 space-y-1 mt-1 text-xs">
                    {data.validation_warnings.map((warn, i) => (
                      <li key={i}>{warn}</li>
                    ))}
                  </ul>
                </AlertDescription>
              </Alert>
            )}

            {data.informational_messages.length > 0 && (
              <Alert variant="info">
                <Info className="h-4 w-4" />
                <AlertTitle>Processing Notes</AlertTitle>
                <AlertDescription>
                  <ul className="list-disc pl-4 space-y-0.5 mt-1 text-xs">
                    {data.informational_messages.map((info, i) => (
                      <li key={i}>{info}</li>
                    ))}
                  </ul>
                </AlertDescription>
              </Alert>
            )}
          </div>
        )}

        {/* Extracted Sequence Section */}
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2">
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-700">
                Extracted Canonical Amino Acid Sequence
              </span>
              <Badge variant="outline" className="font-mono text-[11px] px-2 py-0">
                {data.sequence_length} Residues
              </Badge>
            </div>
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={handleCopySequence}
              className="gap-1.5 text-xs h-7 px-2.5 text-slate-600 hover:text-slate-900"
            >
              {copied ? (
                <>
                  <Check className="h-3 w-3 text-emerald-600" />
                  <span className="text-emerald-700 font-medium">Copied!</span>
                </>
              ) : (
                <>
                  <Copy className="h-3 w-3" />
                  <span>Copy FASTA Sequence</span>
                </>
              )}
            </Button>
          </div>

          <div className="p-3.5 bg-slate-900 text-slate-100 rounded-lg border border-slate-800 font-mono text-xs leading-relaxed break-all select-all tracking-wider">
            {data.extracted_sequence}
          </div>
        </div>

        {/* Model Compatibility Grid */}
        <div className="space-y-2.5">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-slate-700">
              Inverse-Folding Generator Compatibility
            </span>
            <span className="text-[11px] text-slate-400">Backend structural compatibility evaluation</span>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            {/* ProteinSolver */}
            <div className="p-3.5 rounded-lg border border-slate-200 bg-white shadow-2xs space-y-2">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5">
                  <Cpu className="h-4 w-4 text-blue-600" />
                  <span className="text-xs font-bold text-slate-900">ProteinSolver</span>
                </div>
                {data.proteinsolver_compatible ? (
                  <Badge variant="success" className="text-[10px] px-1.5 py-0">Compatible</Badge>
                ) : (
                  <Badge variant="destructive" className="text-[10px] px-1.5 py-0">Incompatible</Badge>
                )}
              </div>
              <p className="text-[11px] text-slate-500 leading-tight">
                Graph convolutional network modeling pairwise C-alpha distance graphs.
              </p>
              {data.proteinsolver_status.issues.length > 0 && (
                <div className="pt-1 border-t border-slate-100 text-[10px] text-red-600 space-y-0.5">
                  {data.proteinsolver_status.issues.map((issue, idx) => (
                    <div key={idx}>• {issue}</div>
                  ))}
                </div>
              )}
            </div>

            {/* ProteinMPNN */}
            <div className="p-3.5 rounded-lg border border-slate-200 bg-white shadow-2xs space-y-2">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5">
                  <Cpu className="h-4 w-4 text-blue-600" />
                  <span className="text-xs font-bold text-slate-900">ProteinMPNN</span>
                </div>
                {data.proteinmpnn_compatible ? (
                  <Badge variant="success" className="text-[10px] px-1.5 py-0">Compatible</Badge>
                ) : (
                  <Badge variant="destructive" className="text-[10px] px-1.5 py-0">Incompatible</Badge>
                )}
              </div>
              <p className="text-[11px] text-slate-500 leading-tight">
                Message-passing neural network evaluating N, CA, C, O backbone geometries.
              </p>
              {data.proteinmpnn_status.issues.length > 0 && (
                <div className="pt-1 border-t border-slate-100 text-[10px] text-red-600 space-y-0.5">
                  {data.proteinmpnn_status.issues.map((issue, idx) => (
                    <div key={idx}>• {issue}</div>
                  ))}
                </div>
              )}
            </div>

            {/* ESM-IF1 */}
            <div className="p-3.5 rounded-lg border border-slate-200 bg-white shadow-2xs space-y-2">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-1.5">
                  <Cpu className="h-4 w-4 text-blue-600" />
                  <span className="text-xs font-bold text-slate-900">ESM-IF1</span>
                </div>
                {data.esmif1_compatible ? (
                  <Badge variant="success" className="text-[10px] px-1.5 py-0">Compatible</Badge>
                ) : (
                  <Badge variant="destructive" className="text-[10px] px-1.5 py-0">Incompatible</Badge>
                )}
              </div>
              <p className="text-[11px] text-slate-500 leading-tight">
                Geometric invariant transformer requiring continuous resolved backbone coordinates.
              </p>
              {data.esmif1_status.issues.length > 0 && (
                <div className="pt-1 border-t border-slate-100 text-[10px] text-red-600 space-y-0.5">
                  {data.esmif1_status.issues.map((issue, idx) => (
                    <div key={idx}>• {issue}</div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </div>

        {/* Structural Continuity & Gaps Summary */}
        <div className="rounded-lg border border-slate-200 bg-slate-50/60 p-3.5 space-y-2">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-800 flex items-center gap-1.5">
              <Activity className="h-4 w-4 text-slate-600" />
              Structural Continuity & Backbone Integrity Summary
            </span>
            <span className="text-[11px] text-slate-500 font-mono">
              Chain Breaks: {data.chain_breaks.length} | Missing Atoms:{' '}
              {Object.keys(data.missing_atoms).length}
            </span>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
            <div className="p-2.5 rounded bg-white border border-slate-200">
              <span className="text-slate-400 block text-[11px]">Chain Breaks (Physical Gaps):</span>
              {data.chain_breaks.length > 0 ? (
                <span className="font-semibold text-amber-700">
                  {data.chain_breaks.length} break(s) at index [{data.chain_breaks.join(', ')}]
                </span>
              ) : (
                <span className="font-medium text-emerald-700">None (Continuous Backbone)</span>
              )}
            </div>

            <div className="p-2.5 rounded bg-white border border-slate-200">
              <span className="text-slate-400 block text-[11px]">Missing Residues (Gaps):</span>
              {data.missing_residues.length > 0 ? (
                <span className="font-semibold text-amber-700">
                  {data.missing_residues.length} gap(s) at index [{data.missing_residues.join(', ')}]
                </span>
              ) : (
                <span className="font-medium text-emerald-700">None (No Sequence Gaps)</span>
              )}
            </div>

            <div className="p-2.5 rounded bg-white border border-slate-200">
              <span className="text-slate-400 block text-[11px]">Missing Backbone Atoms:</span>
              {Object.keys(data.missing_atoms).length > 0 ? (
                <span className="font-semibold text-amber-700">
                  {Object.keys(data.missing_atoms).length} residue(s) affected
                </span>
              ) : (
                <span className="font-medium text-emerald-700">None (Complete N-CA-C-O)</span>
              )}
            </div>
          </div>
        </div>

        {/* Detailed Residue Mapping Table */}
        <div className="space-y-3">
          <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
            <div>
              <span className="text-xs font-semibold uppercase tracking-wider text-slate-700 block">
                Residue Index & Atomic Coordinate Mapping ({data.residue_mappings.length} Residues)
              </span>
              <span className="text-[11px] text-slate-500">
                PDB sequence numbering, insertion codes, and atomic completeness per residue position.
              </span>
            </div>

            {/* Filter Input */}
            <div className="relative w-full sm:w-64">
              <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-400" />
              <input
                type="text"
                placeholder="Filter by index, residue, code..."
                value={residueFilter}
                onChange={(e) => setResidueFilter(e.target.value)}
                className="w-full pl-8 pr-3 py-1 text-xs border border-slate-300 rounded-md bg-white shadow-2xs focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
              />
            </div>
          </div>

          <div className="border border-slate-200 rounded-lg overflow-hidden bg-white">
            <div className="max-h-72 overflow-y-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-100 text-slate-600 font-semibold sticky top-0 border-b border-slate-200 select-none">
                  <tr>
                    <th className="py-2 px-3">Seq Index</th>
                    <th className="py-2 px-3">PDB ResSeq</th>
                    <th className="py-2 px-3">iCode</th>
                    <th className="py-2 px-3">1-Letter</th>
                    <th className="py-2 px-3">3-Letter</th>
                    <th className="py-2 px-3">Standard</th>
                    <th className="py-2 px-3">Backbone</th>
                    <th className="py-2 px-3">Missing Atoms</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 font-mono text-[11px]">
                  {filteredResidues.length > 0 ? (
                    filteredResidues.map((res) => (
                      <tr key={res.sequence_index} className="hover:bg-slate-50/80 transition-colors">
                        <td className="py-1.5 px-3 text-slate-500 font-bold">{res.sequence_index}</td>
                        <td className="py-1.5 px-3 text-slate-800 font-bold">{res.pdb_resseq}</td>
                        <td className="py-1.5 px-3 text-slate-400">
                          {res.pdb_icode.trim() ? res.pdb_icode : '—'}
                        </td>
                        <td className="py-1.5 px-3 font-bold text-blue-700">{res.amino_acid_1}</td>
                        <td className="py-1.5 px-3 text-slate-700">{res.amino_acid_3}</td>
                        <td className="py-1.5 px-3">
                          {res.is_standard ? (
                            <span className="text-emerald-700 font-sans text-[10px]">Yes</span>
                          ) : (
                            <Badge variant="destructive" className="text-[10px] px-1 py-0 font-sans">
                              Non-std
                            </Badge>
                          )}
                        </td>
                        <td className="py-1.5 px-3">
                          {res.has_complete_backbone ? (
                            <span className="text-emerald-700 font-sans text-[10px]">Complete</span>
                          ) : (
                            <Badge variant="warning" className="text-[10px] px-1 py-0 font-sans">
                              Missing
                            </Badge>
                          )}
                        </td>
                        <td className="py-1.5 px-3">
                          {res.missing_atoms && res.missing_atoms.length > 0 ? (
                            <div className="flex gap-1 flex-wrap">
                              {res.missing_atoms.map((atom) => (
                                <Badge
                                  key={atom}
                                  variant="destructive"
                                  className="text-[10px] px-1 py-0 font-mono"
                                >
                                  {atom}
                                </Badge>
                              ))}
                            </div>
                          ) : (
                            <span className="text-slate-300">—</span>
                          )}
                        </td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td colSpan={8} className="py-6 text-center text-slate-400 font-sans text-xs">
                        No residue records match the filter criteria.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </CardContent>
    </Card>
  );
};
