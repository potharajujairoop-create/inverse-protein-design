import React, { useMemo, useState } from 'react';
import { CandidateSequenceEvaluation } from '@/types/api';
import { Search, CheckCircle2, AlertCircle, Eye, Info, RotateCcw } from 'lucide-react';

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

function formatNumber(val: number | null | undefined, digits = 2): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return '—';
  return val.toFixed(digits);
}

function formatPercentage(val: number | null | undefined, digits = 1): string {
  if (val === null || val === undefined || !Number.isFinite(val)) return '—';
  return `${(val * 100).toFixed(digits)}%`;
}

export const CandidateEvaluationTable: React.FC<CandidateEvaluationTableProps> = ({
  evaluations,
  selectedCandidateId,
  onSelectCandidate,
}) => {
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [statusFilter, setStatusFilter] = useState<'all' | 'valid' | 'invalid'>('all');
  const [stabilityFilter, setStabilityFilter] = useState<'all' | 'stable' | 'unstable'>('all');

  const filteredEvaluations = useMemo(() => {
    return evaluations.filter((item) => {
      if (searchQuery.trim()) {
        const q = searchQuery.trim().toLowerCase();
        const matchId = item.candidate_id.toLowerCase().includes(q);
        const matchSeq = item.sequence.toLowerCase().includes(q);
        if (!matchId && !matchSeq) return false;
      }

      if (statusFilter !== 'all' && item.validation_status !== statusFilter) {
        return false;
      }

      if (stabilityFilter !== 'all') {
        const idx = item.physicochemical_properties?.instability_index;
        if (idx === null || idx === undefined || !Number.isFinite(idx)) return false;
        if (stabilityFilter === 'stable' && idx >= 40.0) return false;
        if (stabilityFilter === 'unstable' && idx <= 40.0) return false;
      }

      return true;
    });
  }, [evaluations, searchQuery, statusFilter, stabilityFilter]);

  const hasFilters = searchQuery.trim() !== '' || statusFilter !== 'all' || stabilityFilter !== 'all';

  const resetFilters = () => {
    setSearchQuery('');
    setStatusFilter('all');
    setStabilityFilter('all');
  };

  return (
    <section
      aria-labelledby="eval-table-title"
      className="overflow-hidden rounded-xl border border-slate-800/90 bg-[#0b1426]/95 shadow-lg shadow-slate-950/35"
    >
      {/* Header & Filter Toolbar */}
      <div className="border-b border-slate-800/80 bg-[#070e1d]/90 p-5 sm:p-6 space-y-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h3 id="eval-table-title" className="text-base font-semibold text-white">
                Candidate Evaluations Table
              </h3>
              <span className="rounded-full border border-slate-700/80 bg-[#0b1426] px-2.5 py-0.5 font-mono text-xs text-cyan-200">
                {filteredEvaluations.length} of {evaluations.length}
              </span>
            </div>
            <p className="mt-0.5 text-xs text-slate-400">
              Inspect ProtParam physicochemical metrics, BLOSUM62 alignment, amino-acid composition, and S4PRED secondary structure tracks.
            </p>
          </div>

          {hasFilters && (
            <button
              type="button"
              onClick={resetFilters}
              className="inline-flex min-h-[34px] items-center gap-1.5 self-start sm:self-auto rounded-md border border-slate-700/80 bg-[#0b1426] px-3 py-1 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Reset Filters</span>
            </button>
          )}
        </div>

        <div className="grid grid-cols-1 gap-3 border-t border-slate-800/80 pt-4 sm:grid-cols-3">
          <div>
            <label htmlFor="eval-search-input" className="mb-1.5 block text-xs font-medium text-slate-300">
              Search ID or Sequence
            </label>
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400"
                aria-hidden="true"
              />
              <input
                id="eval-search-input"
                type="text"
                placeholder="Candidate ID or motif..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="min-h-[38px] w-full rounded-lg border border-slate-700/80 bg-[#040914] py-2 pl-9 pr-3 text-xs text-white placeholder-slate-500 focus-visible:border-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/50"
              />
            </div>
          </div>

          <div>
            <label htmlFor="eval-status-filter" className="mb-1.5 block text-xs font-medium text-slate-300">
              Validation Status
            </label>
            <select
              id="eval-status-filter"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value as 'all' | 'valid' | 'invalid')}
              className="min-h-[38px] w-full rounded-lg border border-slate-700/80 bg-[#040914] px-3 py-2 text-xs text-white focus-visible:border-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/50"
            >
              <option value="all">Status: All</option>
              <option value="valid">Valid Canonical Only</option>
              <option value="invalid">Invalid Only</option>
            </select>
          </div>

          <div>
            <label htmlFor="eval-stability-filter" className="mb-1.5 block text-xs font-medium text-slate-300">
              Guruprasad Instability Heuristic
            </label>
            <select
              id="eval-stability-filter"
              value={stabilityFilter}
              onChange={(e) => setStabilityFilter(e.target.value as 'all' | 'stable' | 'unstable')}
              className="min-h-[38px] w-full rounded-lg border border-slate-700/80 bg-[#040914] px-3 py-2 text-xs text-white focus-visible:border-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/50"
            >
              <option value="all">Stability: All</option>
              <option value="stable">Pred. Stable (&lt; 40)</option>
              <option value="unstable">Pred. Unstable (&gt; 40)</option>
            </select>
          </div>
        </div>
      </div>

      {/* Desktop Table */}
      <div className="hidden lg:block overflow-x-auto bg-[#070e1d]">
        <table className="w-full min-w-[960px] border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-slate-800/90 bg-[#040914] text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              <th scope="col" className="px-3 py-3">Candidate ID</th>
              <th scope="col" className="px-3 py-3">Length</th>
              <th scope="col" className="px-3 py-3">Validation</th>
              <th scope="col" className="px-3 py-3" title="Calculated Molecular Weight in Daltons">MW (Da)</th>
              <th scope="col" className="px-3 py-3" title="Grand Average of Hydropathy">GRAVY</th>
              <th scope="col" className="px-3 py-3" title="Theoretical Isoelectric Point">Theor. pI</th>
              <th scope="col" className="px-3 py-3" title="Guruprasad Instability Index">Instab. Index</th>
              <th scope="col" className="px-3 py-3" title="Pairwise Sequence Identity to Reference">Ref. Identity</th>
              <th scope="col" className="px-3 py-3">Helix %</th>
              <th scope="col" className="px-3 py-3">Strand %</th>
              <th scope="col" className="px-3 py-3">Coil %</th>
              <th scope="col" className="px-3 py-3 text-right">Inspect</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70">
            {filteredEvaluations.length === 0 ? (
              <tr>
                <td colSpan={12} className="py-8 text-center text-xs text-slate-400">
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
                    className={`transition-colors ${
                      isSelected ? 'bg-cyan-950/35' : 'hover:bg-[#0e1a33]/85'
                    }`}
                  >
                    <td className="px-3 py-2.5 font-mono font-medium text-cyan-200 whitespace-nowrap">
                      <span title={item.candidate_id}>{item.candidate_id}</span>
                    </td>
                    <td className="px-3 py-2.5 font-mono text-slate-200 whitespace-nowrap">
                      {item.sequence_length} AA
                    </td>
                    <td className="px-3 py-2.5 whitespace-nowrap">
                      {item.validation_status === 'valid' ? (
                        <span className="inline-flex items-center gap-1 rounded-full border border-emerald-500/35 bg-emerald-500/10 px-2 py-0.5 text-[10px] font-medium text-emerald-200">
                          <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
                          <span>Valid</span>
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded-full border border-red-500/40 bg-red-500/15 px-2 py-0.5 text-[10px] font-medium text-red-200">
                          <AlertCircle className="h-3 w-3" aria-hidden="true" />
                          <span>Invalid</span>
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-slate-100 whitespace-nowrap tabular-nums">
                      {physico?.molecular_weight_da !== null &&
                      physico?.molecular_weight_da !== undefined &&
                      Number.isFinite(physico.molecular_weight_da)
                        ? physico.molecular_weight_da.toLocaleString(undefined, {
                            minimumFractionDigits: 1,
                            maximumFractionDigits: 1,
                          })
                        : '—'}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-slate-100 whitespace-nowrap tabular-nums">
                      {formatNumber(physico?.gravy, 3)}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-slate-100 whitespace-nowrap tabular-nums">
                      {formatNumber(physico?.isoelectric_point, 2)}
                    </td>
                    <td className="px-3 py-2.5 whitespace-nowrap">
                      {instab !== null && instab !== undefined && Number.isFinite(instab) ? (
                        <div className="flex items-center gap-1.5 font-mono text-slate-100">
                          <span className="tabular-nums">{instab.toFixed(2)}</span>
                          {instab < 40.0 ? (
                            <span className="rounded border border-emerald-500/35 bg-emerald-500/10 px-1.5 py-0.5 font-sans text-[10px] text-emerald-200">
                              Stable
                            </span>
                          ) : instab > 40.0 ? (
                            <span className="rounded border border-amber-500/40 bg-amber-500/15 px-1.5 py-0.5 font-sans text-[10px] text-amber-200">
                              Unstable
                            </span>
                          ) : (
                            <span className="rounded border border-slate-700 bg-slate-800 px-1.5 py-0.5 font-sans text-[10px] text-slate-300">
                              40.0
                            </span>
                          )}
                        </div>
                      ) : (
                        <span className="font-mono text-slate-500">—</span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-slate-100 whitespace-nowrap tabular-nums">
                      {formatPercentage(item.alignment?.sequence_identity, 1)}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-purple-300 whitespace-nowrap tabular-nums">
                      {ssData ? `${ssData.helix_percentage.toFixed(1)}%` : <span className="text-slate-500">—</span>}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-amber-300 whitespace-nowrap tabular-nums">
                      {ssData ? `${ssData.strand_percentage.toFixed(1)}%` : <span className="text-slate-500">—</span>}
                    </td>
                    <td className="px-3 py-2.5 font-mono text-slate-300 whitespace-nowrap tabular-nums">
                      {ssData ? `${ssData.coil_percentage.toFixed(1)}%` : <span className="text-slate-500">—</span>}
                    </td>
                    <td className="px-3 py-2.5 text-right whitespace-nowrap">
                      <button
                        type="button"
                        onClick={() => onSelectCandidate(item)}
                        aria-pressed={isSelected}
                        aria-label={`Inspect sequence evaluation for ${item.candidate_id}`}
                        className={`inline-flex min-h-[32px] items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                          isSelected
                            ? 'border-cyan-400 bg-cyan-500/20 text-cyan-100'
                            : 'border-cyan-500/35 bg-cyan-500/10 text-cyan-200 hover:bg-cyan-500/20'
                        }`}
                      >
                        <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>{isSelected ? 'Viewing' : 'Inspect'}</span>
                      </button>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Mobile / Tablet Card List */}
      <div className="space-y-3 p-4 lg:hidden">
        {filteredEvaluations.length === 0 ? (
          <div className="rounded-lg border border-slate-800 bg-[#070e1d] p-6 text-center text-xs text-slate-400">
            No candidate records match the active filters.
          </div>
        ) : (
          filteredEvaluations.map((item) => {
            const isSelected = selectedCandidateId === item.candidate_id;
            const physico = item.physicochemical_properties;
            const ssData = extractS4PredData(item.secondary_structure);
            const instab = physico?.instability_index;

            return (
              <article
                key={item.candidate_id}
                className={`rounded-lg border p-4 space-y-3 ${
                  isSelected ? 'border-cyan-500/60 bg-cyan-950/25' : 'border-slate-800/90 bg-[#070e1d]'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <code className="block truncate font-mono text-xs font-semibold text-cyan-200">
                      {item.candidate_id}
                    </code>
                    <span className="mt-0.5 block font-mono text-[11px] text-slate-400">
                      {item.sequence_length} AA · {item.validation_status}
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => onSelectCandidate(item)}
                    aria-pressed={isSelected}
                    className={`inline-flex min-h-[34px] shrink-0 items-center gap-1.5 rounded-lg border px-3 py-1 text-xs font-semibold focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
                      isSelected
                        ? 'border-cyan-400 bg-cyan-500/20 text-cyan-100'
                        : 'border-cyan-500/35 bg-cyan-500/10 text-cyan-200'
                    }`}
                  >
                    <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                    <span>{isSelected ? 'Viewing' : 'Inspect'}</span>
                  </button>
                </div>

                <dl className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
                  <div className="rounded border border-slate-800 bg-[#040914] p-2">
                    <dt className="text-[10px] text-slate-400">MW (Da)</dt>
                    <dd className="font-mono font-semibold text-white">
                      {physico?.molecular_weight_da !== null &&
                      physico?.molecular_weight_da !== undefined &&
                      Number.isFinite(physico.molecular_weight_da)
                        ? physico.molecular_weight_da.toFixed(1)
                        : '—'}
                    </dd>
                  </div>
                  <div className="rounded border border-slate-800 bg-[#040914] p-2">
                    <dt className="text-[10px] text-slate-400">GRAVY / pI</dt>
                    <dd className="font-mono font-semibold text-white">
                      {formatNumber(physico?.gravy, 3)} / {formatNumber(physico?.isoelectric_point, 2)}
                    </dd>
                  </div>
                  <div className="rounded border border-slate-800 bg-[#040914] p-2">
                    <dt className="text-[10px] text-slate-400">Instab. Index</dt>
                    <dd className="font-mono font-semibold text-white">
                      {formatNumber(instab, 2)}
                    </dd>
                  </div>
                  <div className="rounded border border-slate-800 bg-[#040914] p-2">
                    <dt className="text-[10px] text-slate-400">S4PRED (H/E/C)</dt>
                    <dd className="font-mono text-[11px] text-slate-200">
                      {ssData
                        ? `${ssData.helix_percentage.toFixed(0)}/${ssData.strand_percentage.toFixed(0)}/${ssData.coil_percentage.toFixed(0)}%`
                        : '—'}
                    </dd>
                  </div>
                </dl>
              </article>
            );
          })
        )}
      </div>

      {/* Instability Index Methodological Disclosure Footnote */}
      <div className="flex items-start gap-2 border-t border-slate-800/80 bg-[#040914] px-5 py-3 text-[11px] text-slate-400">
        <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-cyan-400" aria-hidden="true" />
        <span>
          <strong className="text-slate-200">Instability Index — Guruprasad heuristic:</strong> Values &lt; 40.0 suggest predicted in vitro stability based on dipeptide statistical frequencies (Guruprasad et al. 1990). This is a sequence-derived heuristic and does not constitute experimental stability or thermodynamic melting temperature (Tm).
        </span>
      </div>
    </section>
  );
};

export default CandidateEvaluationTable;
