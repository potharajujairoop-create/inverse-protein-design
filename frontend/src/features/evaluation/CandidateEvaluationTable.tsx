import React, { useState } from 'react';
import { CandidateSequenceEvaluation } from '@/types/api';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import {
  Search,
  CheckCircle2,
  AlertCircle,
  Eye,
  Info,
} from 'lucide-react';

interface CandidateEvaluationTableProps {
  evaluations: CandidateSequenceEvaluation[];
  selectedCandidateId: string | null;
  onSelectCandidate: (candidate: CandidateSequenceEvaluation) => void;
}

interface S4PredCompactData {
  helix_percentage: number;
  strand_percentage: number;
  coil_percentage: number;
  mean_confidence?: number;
  status?: string;
}

function extractS4PredData(val: unknown): S4PredCompactData | null {
  if (!val || typeof val !== 'object') return null;
  const v = val as Record<string, unknown>;
  if (
    typeof v.helix_percentage === 'number' &&
    typeof v.strand_percentage === 'number' &&
    typeof v.coil_percentage === 'number'
  ) {
    return {
      helix_percentage: v.helix_percentage,
      strand_percentage: v.strand_percentage,
      coil_percentage: v.coil_percentage,
      mean_confidence: typeof v.mean_confidence === 'number' ? v.mean_confidence : undefined,
      status: typeof v.status === 'string' ? v.status : undefined,
    };
  }
  return null;
}

export const CandidateEvaluationTable: React.FC<CandidateEvaluationTableProps> = ({
  evaluations,
  selectedCandidateId,
  onSelectCandidate,
}) => {
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [statusFilter, setStatusFilter] = useState<'all' | 'valid' | 'invalid'>('all');
  const [stabilityFilter, setStabilityFilter] = useState<'all' | 'stable' | 'unstable'>('all');

  // Format helpers
  const formatNumber = (val: number | null | undefined, digits: number = 2): string => {
    if (val === null || val === undefined || Number.isNaN(val)) return '—';
    return val.toFixed(digits);
  };

  const formatPercentage = (val: number | null | undefined, digits: number = 1): string => {
    if (val === null || val === undefined || Number.isNaN(val)) return '—';
    return `${(val * 100).toFixed(digits)}%`;
  };

  // Filter candidates
  const filteredEvaluations = evaluations.filter((item) => {
    // Search query: ID or sequence
    if (searchQuery.trim()) {
      const q = searchQuery.trim().toLowerCase();
      const matchId = item.candidate_id.toLowerCase().includes(q);
      const matchSeq = item.sequence.toLowerCase().includes(q);
      if (!matchId && !matchSeq) return false;
    }

    // Status filter
    if (statusFilter !== 'all' && item.validation_status !== statusFilter) {
      return false;
    }

    // Stability filter (Guruprasad heuristic: < 40 stable, > 40 unstable)
    if (stabilityFilter !== 'all') {
      const idx = item.physicochemical_properties?.instability_index;
      if (idx === null || idx === undefined) return false;
      if (stabilityFilter === 'stable' && idx >= 40.0) return false;
      if (stabilityFilter === 'unstable' && idx <= 40.0) return false;
    }

    return true;
  });

  return (
    <Card className="border border-slate-200 shadow-sm">
      <CardHeader className="pb-3 border-b border-slate-100 bg-slate-50/50">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <CardTitle className="text-base font-semibold text-slate-900">
                Candidate Evaluations Table
              </CardTitle>
              <Badge variant="outline" className="text-xs font-mono">
                {filteredEvaluations.length} of {evaluations.length} Candidates
              </Badge>
            </div>
            <CardDescription className="text-xs text-slate-500 mt-0.5">
              Select a candidate row to inspect detailed BLOSUM62 alignment, composition, and S4PRED residue tracks.
            </CardDescription>
          </div>

          {/* Quick Filters */}
          <div className="flex flex-wrap items-center gap-2">
            {/* Search Box */}
            <div className="relative w-44 sm:w-56">
              <Search className="h-3.5 w-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
              <input
                type="text"
                placeholder="Search candidate ID..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="w-full text-xs pl-8 pr-3 py-1.5 rounded-md border border-slate-300 bg-white placeholder-slate-400 focus:outline-none focus:ring-1 focus:ring-blue-500 focus:border-blue-500"
              />
            </div>

            {/* Status Select */}
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as 'all' | 'valid' | 'invalid')}
              aria-label="Filter by validation status"
              className="text-xs px-2.5 py-1.5 rounded-md border border-slate-300 bg-white text-slate-700 focus:outline-none focus:ring-1 focus:ring-blue-500"
            >
              <option value="all">Status: All</option>
              <option value="valid">Valid only</option>
              <option value="invalid">Invalid only</option>
            </select>

            {/* Stability Select */}
            <select
              value={stabilityFilter}
              onChange={(e) => setStabilityFilter(e.target.value as 'all' | 'stable' | 'unstable')}
              aria-label="Filter by predicted stability"
              className="text-xs px-2.5 py-1.5 rounded-md border border-slate-300 bg-white text-slate-700 focus:outline-none focus:ring-1 focus:ring-blue-500"
            >
              <option value="all">Stability: All</option>
              <option value="stable">Pred. Stable (&lt; 40)</option>
              <option value="unstable">Pred. Unstable (&gt; 40)</option>
            </select>
          </div>
        </div>
      </CardHeader>

      <CardContent className="p-0">
        <div className="overflow-x-auto">
          <table className="w-full divide-y divide-slate-200 text-left text-xs">
            <thead className="bg-slate-50 text-[11px] font-semibold text-slate-600 uppercase tracking-wider">
              <tr>
                <th className="py-2.5 px-3">Candidate ID</th>
                <th className="py-2.5 px-3">Length</th>
                <th className="py-2.5 px-3">Validation</th>
                <th className="py-2.5 px-3" title="Calculated Molecular Weight in Daltons (Biopython ProtParam)">
                  MW (Da)
                </th>
                <th className="py-2.5 px-3" title="Grand Average of Hydropathy (Kyte & Doolittle)">
                  GRAVY
                </th>
                <th className="py-2.5 px-3" title="Theoretical Isoelectric Point">
                  Theor. pI
                </th>
                <th className="py-2.5 px-3" title="Guruprasad Instability Index (< 40 predicted stable, > 40 predicted unstable)">
                  Instab. Index
                </th>
                <th className="py-2.5 px-3" title="Pairwise Sequence Identity to Target Reference">
                  Ref. Identity
                </th>
                <th className="py-2.5 px-3" title="S4PRED Predicted Alpha-Helix Fraction">
                  Helix %
                </th>
                <th className="py-2.5 px-3" title="S4PRED Predicted Beta-Strand Fraction">
                  Strand %
                </th>
                <th className="py-2.5 px-3" title="S4PRED Predicted Coil Fraction">
                  Coil %
                </th>
                <th className="py-2.5 px-3 text-right">Inspect</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 bg-white">
              {filteredEvaluations.length === 0 ? (
                <tr>
                  <td colSpan={12} className="py-8 text-center text-slate-500 text-xs">
                    No candidate records match the active filters.
                  </td>
                </tr>
              ) : (
                filteredEvaluations.map((item) => {
                  const isSelected = selectedCandidateId === item.candidate_id;
                  const physico = item.physicochemical_properties;
                  const ssData = extractS4PredData(item.secondary_structure);
                  const instab = physico?.instability_index;

                  return (
                    <tr
                      key={item.candidate_id}
                      onClick={() => onSelectCandidate(item)}
                      className={`cursor-pointer transition-colors ${
                        isSelected
                          ? 'bg-blue-50/70 hover:bg-blue-50'
                          : 'hover:bg-slate-50/80'
                      }`}
                    >
                      {/* Candidate ID */}
                      <td className="py-2.5 px-3 font-mono font-medium text-slate-900 whitespace-nowrap">
                        <div className="flex items-center gap-1.5">
                          {isSelected && <div className="h-2 w-2 rounded-full bg-blue-600" />}
                          <span className={isSelected ? 'text-blue-700 font-bold' : ''}>
                            {item.candidate_id}
                          </span>
                        </div>
                      </td>

                      {/* Sequence Length */}
                      <td className="py-2.5 px-3 font-mono text-slate-700 whitespace-nowrap">
                        {item.sequence_length} AA
                      </td>

                      {/* Validation Status */}
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        {item.validation_status === 'valid' ? (
                          <Badge variant="success" className="text-[10px] font-medium py-0 px-1.5 gap-1">
                            <CheckCircle2 className="h-3 w-3" />
                            Valid
                          </Badge>
                        ) : (
                          <Badge variant="destructive" className="text-[10px] font-medium py-0 px-1.5 gap-1">
                            <AlertCircle className="h-3 w-3" />
                            Invalid
                          </Badge>
                        )}
                      </td>

                      {/* Molecular Weight */}
                      <td className="py-2.5 px-3 font-mono text-slate-800 whitespace-nowrap">
                        {physico?.molecular_weight_da !== null && physico?.molecular_weight_da !== undefined
                          ? physico.molecular_weight_da.toLocaleString(undefined, {
                              minimumFractionDigits: 1,
                              maximumFractionDigits: 1,
                            })
                          : '—'}
                      </td>

                      {/* GRAVY */}
                      <td className="py-2.5 px-3 font-mono text-slate-800 whitespace-nowrap">
                        {formatNumber(physico?.gravy, 3)}
                      </td>

                      {/* Isoelectric Point */}
                      <td className="py-2.5 px-3 font-mono text-slate-800 whitespace-nowrap">
                        {formatNumber(physico?.isoelectric_point, 2)}
                      </td>

                      {/* Instability Index */}
                      <td className="py-2.5 px-3 whitespace-nowrap">
                        {instab !== null && instab !== undefined ? (
                          <div className="flex items-center gap-1.5 font-mono">
                            <span>{instab.toFixed(2)}</span>
                            {instab < 40.0 ? (
                              <Badge variant="success" className="text-[9px] py-0 px-1 font-sans">
                                Stable
                              </Badge>
                            ) : instab > 40.0 ? (
                              <Badge variant="warning" className="text-[9px] py-0 px-1 font-sans">
                                Unstable
                              </Badge>
                            ) : (
                              <Badge variant="outline" className="text-[9px] py-0 px-1 font-sans">
                                40.0
                              </Badge>
                            )}
                          </div>
                        ) : (
                          <span className="font-mono text-slate-400">—</span>
                        )}
                      </td>

                      {/* Reference Identity */}
                      <td className="py-2.5 px-3 font-mono text-slate-800 whitespace-nowrap">
                        {formatPercentage(item.alignment?.sequence_identity, 1)}
                      </td>

                      {/* S4PRED Helix % */}
                      <td className="py-2.5 px-3 font-mono text-purple-700 whitespace-nowrap">
                        {ssData ? `${ssData.helix_percentage.toFixed(1)}%` : <span className="text-slate-400">—</span>}
                      </td>

                      {/* S4PRED Strand % */}
                      <td className="py-2.5 px-3 font-mono text-amber-700 whitespace-nowrap">
                        {ssData ? `${ssData.strand_percentage.toFixed(1)}%` : <span className="text-slate-400">—</span>}
                      </td>

                      {/* S4PRED Coil % */}
                      <td className="py-2.5 px-3 font-mono text-slate-700 whitespace-nowrap">
                        {ssData ? `${ssData.coil_percentage.toFixed(1)}%` : <span className="text-slate-400">—</span>}
                      </td>

                      {/* Inspect Action */}
                      <td className="py-2.5 px-3 text-right whitespace-nowrap">
                        <Button
                          variant={isSelected ? 'default' : 'ghost'}
                          size="sm"
                          onClick={(e) => {
                            e.stopPropagation();
                            onSelectCandidate(item);
                          }}
                          className={`h-7 px-2 text-xs gap-1 ${
                            isSelected ? 'bg-blue-600 text-white hover:bg-blue-700' : 'text-slate-600'
                          }`}
                        >
                          <Eye className="h-3 w-3" />
                          <span>{isSelected ? 'Viewing' : 'Inspect'}</span>
                        </Button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* Instability Index Methodological Disclosure Footnote */}
        <div className="p-3 border-t border-slate-100 bg-slate-50/50 flex items-start gap-2 text-[11px] text-slate-500">
          <Info className="h-3.5 w-3.5 text-slate-400 shrink-0 mt-0.5" />
          <span>
            <strong>Instability Index – Guruprasad heuristic:</strong> Values &lt; 40.0 suggest predicted in vitro stability based on dipeptide statistical frequencies (Guruprasad et al. 1990). This is a sequence-derived heuristic and does not constitute experimental stability or thermodynamic melting temperature ($T_m$).
          </span>
        </div>
      </CardContent>
    </Card>
  );
};

export default CandidateEvaluationTable;
