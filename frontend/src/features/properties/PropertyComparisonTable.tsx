import React, { useState, useMemo } from 'react';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import {
  CandidateRecord,
  BatchPropertyPredictionResponse,
  CandidatePropertyPredictionResult,
  PropertyScoreResult,
} from '@/types/api';
import {
  ChevronDown,
  ChevronRight,
  Copy,
  Check,
  Search,
  Info,
  Droplets,
  Thermometer,
} from 'lucide-react';

interface PropertyComparisonTableProps {
  candidates: CandidateRecord[];
  propertyBatch: BatchPropertyPredictionResponse | null;
  isLoading?: boolean;
}

interface MergedCandidatePropertyRow {
  candidateId: string;
  sequence: string;
  sequenceLength: number;
  sourceModels: string[];
  solubilityScore: number | null;
  solubilityStatus: string;
  solubilityResult: PropertyScoreResult | null;
  thermostabilityScore: number | null;
  thermostabilityStatus: string;
  thermostabilityResult: PropertyScoreResult | null;
  overallStatus: string;
  rawCandidateResult: CandidatePropertyPredictionResult | null;
}

export const PropertyComparisonTable: React.FC<PropertyComparisonTableProps> = ({
  candidates,
  propertyBatch,
  isLoading = false,
}) => {
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  // Exact hash join of CandidateRecord[] with BatchPropertyPredictionResponse.items by candidate_id
  const mergedRows: MergedCandidatePropertyRow[] = useMemo(() => {
    const propertyMap = new Map<string, CandidatePropertyPredictionResult>();
    if (propertyBatch?.items) {
      for (const item of propertyBatch.items) {
        propertyMap.set(item.candidate_id, item);
      }
    }

    return candidates.map((cand) => {
      const propResult = propertyMap.get(cand.candidate_id);

      const solResult = propResult?.solubility ?? null;
      const tmResult = propResult?.thermostability ?? null;

      const solScore =
        solResult && solResult.status === 'predicted' && solResult.raw_score !== null
          ? solResult.raw_score
          : null;

      const tmScore =
        tmResult && tmResult.status === 'predicted' && tmResult.raw_score !== null
          ? tmResult.raw_score
          : null;

      const solStatus = solResult ? solResult.status : 'not_evaluated';
      const tmStatus = tmResult ? tmResult.status : 'not_evaluated';
      const overall = propResult ? propResult.overall_status : 'not_evaluated';

      return {
        candidateId: cand.candidate_id,
        sequence: cand.sequence,
        sequenceLength: cand.sequence_length,
        sourceModels: cand.source_models || [],
        solubilityScore: solScore,
        solubilityStatus: solStatus,
        solubilityResult: solResult,
        thermostabilityScore: tmScore,
        thermostabilityStatus: tmStatus,
        thermostabilityResult: tmResult,
        overallStatus: overall,
        rawCandidateResult: propResult ?? null,
      };
    });
  }, [candidates, propertyBatch]);

  // Filter and search
  const filteredRows = useMemo(() => {
    return mergedRows.filter((row) => {
      const matchesSearch =
        searchQuery === '' ||
        row.candidateId.toLowerCase().includes(searchQuery.toLowerCase()) ||
        row.sourceModels.some((m) => m.toLowerCase().includes(searchQuery.toLowerCase()));

      const matchesStatus =
        statusFilter === 'all' ||
        (statusFilter === 'completed' && row.overallStatus === 'completed') ||
        (statusFilter === 'partially_completed' && row.overallStatus === 'partially_completed') ||
        (statusFilter === 'failed' && row.overallStatus === 'failed') ||
        (statusFilter === 'not_evaluated' && row.overallStatus === 'not_evaluated');

      return matchesSearch && matchesStatus;
    });
  }, [mergedRows, searchQuery, statusFilter]);

  const handleCopyId = (id: string, e: React.MouseEvent) => {
    e.stopPropagation();
    navigator.clipboard.writeText(id);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  const toggleExpand = (id: string) => {
    setExpandedId((prev) => (prev === id ? null : id));
  };

  const getStatusBadge = (status: string) => {
    switch (status) {
      case 'completed':
        return <Badge variant="success">Completed</Badge>;
      case 'partially_completed':
        return <Badge variant="warning">Partial</Badge>;
      case 'failed':
        return <Badge variant="destructive">Failed</Badge>;
      case 'predicted':
        return <Badge variant="success">Predicted</Badge>;
      case 'skipped':
        return <Badge variant="warning">Skipped</Badge>;
      case 'not_evaluated':
      default:
        return (
          <Badge variant="outline" className="text-slate-400 border-slate-200">
            Not evaluated
          </Badge>
        );
    }
  };

  return (
    <Card className="border border-slate-200 shadow-sm bg-white">
      <CardHeader className="pb-3 border-b border-slate-100">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div>
            <CardTitle className="text-base font-semibold text-slate-900 flex items-center gap-2">
              Candidate Property Comparison
              <Badge variant="secondary" className="font-mono text-xs">
                {candidates.length} candidates
              </Badge>
            </CardTitle>
            <CardDescription className="text-xs text-slate-500">
              Comparative analysis of predicted aqueous solubility (NetSolP) and melting temperature (TmProt)
            </CardDescription>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {/* Search Input */}
            <div className="relative">
              <Search className="h-3.5 w-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" />
              <input
                type="text"
                placeholder="Search candidates..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="text-xs pl-8 pr-3 py-1.5 rounded-md border border-slate-200 bg-white focus:outline-none focus:ring-1 focus:ring-blue-500 w-48"
              />
            </div>

            {/* Status Filter */}
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="text-xs px-2.5 py-1.5 rounded-md border border-slate-200 bg-white text-slate-700 focus:outline-none focus:ring-1 focus:ring-blue-500"
            >
              <option value="all">All Statuses</option>
              <option value="completed">Completed (Both)</option>
              <option value="partially_completed">Partially Completed</option>
              <option value="failed">Failed</option>
              <option value="not_evaluated">Not Evaluated</option>
            </select>
          </div>
        </div>
      </CardHeader>

      <CardContent className="pt-0 p-0">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50/75 text-slate-600 font-semibold">
                <th className="py-2.5 px-3 w-8"></th>
                <th className="py-2.5 px-3">Candidate ID</th>
                <th className="py-2.5 px-3">Length</th>
                <th className="py-2.5 px-3">Generator Models</th>
                <th className="py-2.5 px-3">
                  <div className="flex items-center gap-1">
                    <Droplets className="h-3.5 w-3.5 text-cyan-600" />
                    NetSolP Solubility
                  </div>
                </th>
                <th className="py-2.5 px-3">Solubility Status</th>
                <th className="py-2.5 px-3">
                  <div className="flex items-center gap-1">
                    <Thermometer className="h-3.5 w-3.5 text-orange-600" />
                    TmProt Melting Temp
                  </div>
                </th>
                <th className="py-2.5 px-3">Tm Status</th>
                <th className="py-2.5 px-3">Overall Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filteredRows.length === 0 ? (
                <tr>
                  <td colSpan={9} className="text-center py-8 text-slate-400">
                    {isLoading ? 'Loading property predictions...' : 'No candidate records match the current filter.'}
                  </td>
                </tr>
              ) : (
                filteredRows.map((row) => {
                  const isExpanded = expandedId === row.candidateId;

                  return (
                    <React.Fragment key={row.candidateId}>
                      <tr
                        onClick={() => toggleExpand(row.candidateId)}
                        className={`hover:bg-slate-50/80 cursor-pointer transition-colors ${
                          isExpanded ? 'bg-blue-50/30' : ''
                        }`}
                      >
                        <td className="py-2 px-3 text-slate-400 text-center">
                          {isExpanded ? (
                            <ChevronDown className="h-4 w-4 text-slate-600" />
                          ) : (
                            <ChevronRight className="h-4 w-4" />
                          )}
                        </td>

                        <td className="py-2 px-3 font-mono font-medium text-slate-900">
                          <div className="flex items-center gap-1.5">
                            <span title={row.candidateId}>
                              {row.candidateId.length > 16
                                ? `${row.candidateId.slice(0, 16)}...`
                                : row.candidateId}
                            </span>
                            <button
                              onClick={(e) => handleCopyId(row.candidateId, e)}
                              className="text-slate-400 hover:text-slate-600 p-0.5 rounded"
                              title="Copy Candidate ID"
                            >
                              {copiedId === row.candidateId ? (
                                <Check className="h-3 w-3 text-emerald-600" />
                              ) : (
                                <Copy className="h-3 w-3" />
                              )}
                            </button>
                          </div>
                        </td>

                        <td className="py-2 px-3 text-slate-600 font-mono">
                          {row.sequenceLength} aa
                        </td>

                        <td className="py-2 px-3">
                          <div className="flex flex-wrap gap-1">
                            {row.sourceModels.map((m) => (
                              <Badge key={m} variant="secondary" className="text-[10px] px-1 py-0 font-mono">
                                {m}
                              </Badge>
                            ))}
                          </div>
                        </td>

                        {/* NetSolP Score */}
                        <td className="py-2 px-3 font-mono font-semibold text-cyan-800">
                          {row.solubilityScore !== null ? row.solubilityScore.toFixed(4) : '—'}
                        </td>

                        {/* Solubility Status */}
                        <td className="py-2 px-3">
                          {getStatusBadge(row.solubilityStatus)}
                        </td>

                        {/* TmProt Score */}
                        <td className="py-2 px-3 font-mono font-semibold text-orange-800">
                          {row.thermostabilityScore !== null ? `${row.thermostabilityScore.toFixed(1)} °C` : '—'}
                        </td>

                        {/* Thermostability Status */}
                        <td className="py-2 px-3">
                          {getStatusBadge(row.thermostabilityStatus)}
                        </td>

                        {/* Overall Status */}
                        <td className="py-2 px-3">
                          {getStatusBadge(row.overallStatus)}
                        </td>
                      </tr>

                      {/* Expandable Detail Panel */}
                      {isExpanded && (
                        <tr className="bg-slate-50/60 border-b border-slate-200">
                          <td colSpan={9} className="p-4 space-y-3">
                            <div className="p-3 bg-white rounded-lg border border-slate-200 space-y-3 shadow-xs">
                              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2">
                                <div>
                                  <span className="text-[11px] text-slate-400 uppercase font-semibold tracking-wider block">
                                    Full Canonical Identifier
                                  </span>
                                  <span className="font-mono text-xs text-slate-800 select-all font-medium">
                                    {row.candidateId}
                                  </span>
                                </div>
                                <div className="text-[11px] text-slate-500">
                                  Evaluated:{' '}
                                  <span className="font-medium text-slate-700">
                                    {row.rawCandidateResult?.evaluated_at
                                      ? new Date(row.rawCandidateResult.evaluated_at).toLocaleString()
                                      : 'Not evaluated'}
                                  </span>
                                </div>
                              </div>

                              {/* Sequence Display */}
                              <div>
                                <span className="text-[11px] text-slate-400 uppercase font-semibold tracking-wider block mb-1">
                                  Candidate Sequence ({row.sequenceLength} residues)
                                </span>
                                <div className="p-2 rounded bg-slate-50 border border-slate-200/80 font-mono text-[11px] text-slate-800 break-all select-all">
                                  {row.sequence}
                                </div>
                              </div>

                              {/* Predictor Details Grid */}
                              <div className="grid grid-cols-1 md:grid-cols-2 gap-3 pt-1">
                                {/* NetSolP Details */}
                                <div className="p-3 rounded-md bg-cyan-50/30 border border-cyan-100 space-y-2">
                                  <div className="flex items-center justify-between">
                                    <span className="font-semibold text-cyan-900 flex items-center gap-1.5 text-xs">
                                      <Droplets className="h-3.5 w-3.5 text-cyan-600" />
                                      NetSolP Solubility Details
                                    </span>
                                    {getStatusBadge(row.solubilityStatus)}
                                  </div>

                                  {row.solubilityResult ? (
                                    <div className="text-[11px] space-y-1 text-slate-600">
                                      <div className="flex justify-between">
                                        <span className="text-slate-400">Predictor:</span>
                                        <span className="font-medium">
                                          {row.solubilityResult.predictor_name} v{row.solubilityResult.predictor_version}
                                        </span>
                                      </div>
                                      <div className="flex justify-between">
                                        <span className="text-slate-400">Raw Score:</span>
                                        <span className="font-mono font-semibold text-cyan-800">
                                          {row.solubilityResult.raw_score !== null
                                            ? row.solubilityResult.raw_score.toFixed(4)
                                            : 'None'}
                                        </span>
                                      </div>
                                      <div className="flex justify-between">
                                        <span className="text-slate-400">Units:</span>
                                        <span>{row.solubilityResult.units || 'dimensionless'}</span>
                                      </div>
                                      <div className="flex justify-between">
                                        <span className="text-slate-400">Method:</span>
                                        <span className="font-mono">{row.solubilityResult.method_category}</span>
                                      </div>
                                      <p className="text-[10px] text-slate-500 pt-1 border-t border-cyan-100/60 leading-relaxed">
                                        {row.solubilityResult.score_interpretation}
                                      </p>
                                      {row.solubilityResult.error_message && (
                                        <div className="text-red-700 font-medium text-[10px] bg-red-50 p-1.5 rounded border border-red-200">
                                          Error: {row.solubilityResult.error_message}
                                        </div>
                                      )}
                                    </div>
                                  ) : (
                                    <p className="text-[11px] text-slate-400 italic">
                                      Solubility has not been predicted for this candidate.
                                    </p>
                                  )}
                                </div>

                                {/* TmProt Details */}
                                <div className="p-3 rounded-md bg-orange-50/30 border border-orange-100 space-y-2">
                                  <div className="flex items-center justify-between">
                                    <span className="font-semibold text-orange-900 flex items-center gap-1.5 text-xs">
                                      <Thermometer className="h-3.5 w-3.5 text-orange-600" />
                                      TmProt Thermostability Details
                                    </span>
                                    {getStatusBadge(row.thermostabilityStatus)}
                                  </div>

                                  {row.thermostabilityResult ? (
                                    <div className="text-[11px] space-y-1 text-slate-600">
                                      <div className="flex justify-between">
                                        <span className="text-slate-400">Predictor:</span>
                                        <span className="font-medium">
                                          {row.thermostabilityResult.predictor_name} ({row.thermostabilityResult.predictor_version})
                                        </span>
                                      </div>
                                      <div className="flex justify-between">
                                        <span className="text-slate-400">Predicted Tm:</span>
                                        <span className="font-mono font-semibold text-orange-800">
                                          {row.thermostabilityResult.raw_score !== null
                                            ? `${row.thermostabilityResult.raw_score.toFixed(1)} °C`
                                            : 'None'}
                                        </span>
                                      </div>
                                      <div className="flex justify-between">
                                        <span className="text-slate-400">Units:</span>
                                        <span>{row.thermostabilityResult.units || '°C'}</span>
                                      </div>
                                      <div className="flex justify-between">
                                        <span className="text-slate-400">Method:</span>
                                        <span className="font-mono">{row.thermostabilityResult.method_category}</span>
                                      </div>
                                      <p className="text-[10px] text-slate-500 pt-1 border-t border-orange-100/60 leading-relaxed">
                                        {row.thermostabilityResult.score_interpretation}
                                      </p>
                                      {row.thermostabilityResult.error_message && (
                                        <div className="text-red-700 font-medium text-[10px] bg-red-50 p-1.5 rounded border border-red-200">
                                          Error: {row.thermostabilityResult.error_message}
                                        </div>
                                      )}
                                      {row.thermostabilityResult.skip_reason && (
                                        <div className="text-amber-700 font-medium text-[10px] bg-amber-50 p-1.5 rounded border border-amber-200">
                                          Skip Reason: {row.thermostabilityResult.skip_reason}
                                        </div>
                                      )}
                                    </div>
                                  ) : (
                                    <p className="text-[11px] text-slate-400 italic">
                                      Thermostability has not been imported for this candidate.
                                    </p>
                                  )}
                                </div>
                              </div>
                            </div>
                          </td>
                        </tr>
                      )}
                    </React.Fragment>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* Scientific Distinctness Disclaimer Footer */}
        <div className="p-3 bg-slate-50 border-t border-slate-200 text-[11px] text-slate-600 space-y-1">
          <div className="flex items-center gap-1.5 font-semibold text-slate-700">
            <Info className="h-3.5 w-3.5 text-blue-600" />
            Biophysical Property Evaluation Guidance:
          </div>
          <p className="leading-relaxed">
            ProteoNova strictly maintains independent metrics without score blending:
            <strong> Instability Index</strong> reflects sequence-composition heuristics;
            <strong> Aqueous Solubility (NetSolP)</strong> predicts soluble expression propensity in <em>E. coli</em> [0.0, 1.0];
            <strong> Thermostability (TmProt)</strong> estimates melting temperature ($T_m$ in &deg;C); and
            <strong> Secondary Structure (S4PRED)</strong> predicts 3-state conformational tendencies.
            High computational scores do not guarantee experimental biochemical folding or activity.
          </p>
        </div>
      </CardContent>
    </Card>
  );
};
