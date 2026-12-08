import React, { useMemo, useState } from 'react';
import {
  CandidateRecord,
  BatchPropertyPredictionResponse,
  CandidatePropertyPredictionResult,
  PropertyScoreResult,
} from '@/types/api';
import { useCopyFeedback } from '@/features/candidates';
import {
  ChevronDown,
  ChevronRight,
  Copy,
  Check,
  Search,
  Info,
  Droplets,
  Thermometer,
  AlertTriangle,
  RotateCcw,
} from 'lucide-react';
import {
  PropertyStatusBadge,
  MockStatusBadge,
  formatIsoTimestamp,
  extractSafeProvenanceEntries,
} from './PropertyBadgeHelpers';

interface PropertyComparisonTableProps {
  candidates: CandidateRecord[];
  propertyBatch: BatchPropertyPredictionResponse | null;
  targetSequence?: string;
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
  anyMock: boolean;
  rawCandidateResult: CandidatePropertyPredictionResult | null;
}

export const PropertyComparisonTable: React.FC<PropertyComparisonTableProps> = ({
  candidates,
  propertyBatch,
  targetSequence,
  isLoading = false,
}) => {
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const { copyText, getStatus } = useCopyFeedback();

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
        solResult && solResult.status === 'predicted' && solResult.raw_score !== null && Number.isFinite(solResult.raw_score)
          ? solResult.raw_score
          : null;

      const tmScore =
        tmResult && tmResult.status === 'predicted' && tmResult.raw_score !== null && Number.isFinite(tmResult.raw_score)
          ? tmResult.raw_score
          : null;

      const solStatus = solResult ? solResult.status : 'not_evaluated';
      const tmStatus = tmResult ? tmResult.status : 'not_evaluated';
      const overall = propResult ? propResult.overall_status : 'not_evaluated';
      const anyMock = Boolean(propResult?.is_mock || solResult?.is_mock || tmResult?.is_mock);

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
        anyMock,
        rawCandidateResult: propResult ?? null,
      };
    });
  }, [candidates, propertyBatch]);

  const filteredRows = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return mergedRows.filter((row) => {
      const matchesSearch =
        q === '' ||
        row.candidateId.toLowerCase().includes(q) ||
        row.sequence.toLowerCase().includes(q) ||
        row.sourceModels.some((m) => m.toLowerCase().includes(q));

      const matchesStatus =
        statusFilter === 'all' ||
        (statusFilter === 'completed' && row.overallStatus === 'completed') ||
        (statusFilter === 'partially_completed' && row.overallStatus === 'partially_completed') ||
        (statusFilter === 'failed' && row.overallStatus === 'failed') ||
        (statusFilter === 'not_evaluated' && row.overallStatus === 'not_evaluated');

      return matchesSearch && matchesStatus;
    });
  }, [mergedRows, searchQuery, statusFilter]);

  const hasFilters = searchQuery.trim() !== '' || statusFilter !== 'all';

  const resetFilters = () => {
    setSearchQuery('');
    setStatusFilter('all');
  };

  const toggleExpand = (id: string) => {
    setExpandedId((prev) => (prev === id ? null : id));
  };

  const renderCopyBtn = (key: string, text: string, idleLabel: string, ariaLabel: string, compact = false) => {
    const st = getStatus(key);
    return (
      <button
        type="button"
        onClick={() => copyText(key, text)}
        aria-label={ariaLabel}
        className={`inline-flex items-center gap-1.5 rounded-md border font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${
          compact ? 'min-h-[32px] px-2.5 py-1 text-[11px]' : 'min-h-[34px] px-3 py-1 text-xs'
        } ${
          st === 'copied'
            ? 'border-emerald-500/45 bg-emerald-500/15 text-emerald-200'
            : st === 'error'
              ? 'border-amber-500/45 bg-amber-500/15 text-amber-200'
              : 'border-slate-700/80 bg-[#0b1426] text-slate-200 hover:border-cyan-500/50 hover:text-cyan-200'
        }`}
      >
        {st === 'copied' ? (
          <>
            <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
            <span>Copied</span>
          </>
        ) : st === 'error' ? (
          <>
            <AlertTriangle className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
            <span>Clipboard blocked</span>
          </>
        ) : (
          <>
            <Copy className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
            <span>{idleLabel}</span>
          </>
        )}
      </button>
    );
  };

  const renderExpandedDetails = (row: MergedCandidatePropertyRow) => {
    const solEntries = extractSafeProvenanceEntries(row.solubilityResult?.provenance);
    const tmEntries = extractSafeProvenanceEntries(row.thermostabilityResult?.provenance);

    return (
      <div className="rounded-xl border border-cyan-500/35 bg-[#070e1d] p-4 sm:p-5 space-y-4">
        <div className="flex flex-col gap-3 border-b border-slate-800/80 pb-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="space-y-1 min-w-0">
            <span className="block text-[10px] font-semibold uppercase tracking-wider text-cyan-300">
              Full Canonical Identifier &amp; Evaluation Timestamp
            </span>
            <div className="flex flex-wrap items-center gap-2">
              <code className="break-all font-mono text-xs font-bold text-white select-all">
                {row.candidateId}
              </code>
              {row.anyMock && <MockStatusBadge isMock />}
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {renderCopyBtn(
              `prop-detail-id:${row.candidateId}`,
              row.candidateId,
              'Copy ID',
              `Copy candidate ID ${row.candidateId}`,
              true
            )}
            {renderCopyBtn(
              `prop-detail-seq:${row.candidateId}`,
              row.sequence,
              'Copy Sequence',
              `Copy amino-acid sequence for ${row.candidateId}`,
              true
            )}
          </div>
        </div>

        <div className="text-[11px] text-slate-400">
          Evaluated:{' '}
          <span className="font-mono text-slate-200">
            {row.rawCandidateResult?.evaluated_at
              ? formatIsoTimestamp(row.rawCandidateResult.evaluated_at)
              : 'Not evaluated'}
          </span>
        </div>

        {/* Sequence */}
        <div className="space-y-1">
          <span className="block text-[11px] font-semibold uppercase tracking-wider text-slate-300">
            Candidate Sequence ({row.sequenceLength} residues)
          </span>
          <pre className="max-h-32 overflow-y-auto whitespace-pre-wrap break-all rounded-lg border border-slate-800 bg-[#040914] p-3 font-mono text-[11px] leading-relaxed text-cyan-100 select-all">
            {row.sequence}
          </pre>
        </div>

        {/* Two-column Predictor Provenance & Outcomes */}
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {/* NetSolP Details */}
          <div className="rounded-lg border border-cyan-500/25 bg-[#040914] p-3.5 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="flex items-center gap-1.5 text-xs font-semibold text-cyan-200">
                <Droplets className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
                <span>NetSolP Solubility Details</span>
              </span>
              <div className="flex items-center gap-1.5">
                <PropertyStatusBadge status={row.solubilityStatus} />
                {row.solubilityResult && <MockStatusBadge isMock={row.solubilityResult.is_mock} />}
              </div>
            </div>

            {row.solubilityResult ? (
              <dl className="space-y-1.5 text-[11px]">
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-400">Predictor</dt>
                  <dd className="font-mono text-slate-100">
                    {row.solubilityResult.predictor_name} v{row.solubilityResult.predictor_version}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-400">Prediction Type</dt>
                  <dd className="font-mono text-slate-200">{row.solubilityResult.prediction_type}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-400">Raw Score</dt>
                  <dd
                    className="font-mono font-bold text-cyan-200"
                    title={row.solubilityResult.raw_score !== null ? String(row.solubilityResult.raw_score) : 'Unavailable'}
                  >
                    {row.solubilityResult.raw_score !== null && Number.isFinite(row.solubilityResult.raw_score)
                      ? row.solubilityResult.raw_score.toFixed(4)
                      : 'N/A'}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-400">Units &amp; Classification</dt>
                  <dd className="text-slate-200">
                    {row.solubilityResult.units || 'dimensionless'} ·{' '}
                    {row.solubilityResult.is_experimental ? 'Experimental' : 'In silico (non-experimental)'}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-400">Predicted At</dt>
                  <dd className="font-mono text-slate-300">
                    {formatIsoTimestamp(row.solubilityResult.predicted_at)}
                  </dd>
                </div>
                {solEntries.map((entry) => (
                  <div key={entry.label} className="flex justify-between gap-2">
                    <dt className="capitalize text-slate-400">{entry.label}</dt>
                    <dd className="truncate font-mono text-slate-200" title={entry.value}>
                      {entry.value}
                    </dd>
                  </div>
                ))}
                <p className="border-t border-slate-800 pt-1.5 text-[10px] leading-relaxed text-slate-400">
                  {row.solubilityResult.score_interpretation}
                </p>
                {row.solubilityResult.error_message && (
                  <div className="rounded border border-red-500/35 bg-red-950/35 p-2 text-[11px] text-red-200">
                    Error: {row.solubilityResult.error_message}
                  </div>
                )}
                {row.solubilityResult.skip_reason && (
                  <div className="rounded border border-amber-500/35 bg-amber-950/30 p-2 text-[11px] text-amber-200">
                    Skip Reason: {row.solubilityResult.skip_reason}
                  </div>
                )}
              </dl>
            ) : (
              <p className="text-[11px] italic text-slate-500">
                Solubility has not been evaluated for this candidate.
              </p>
            )}
          </div>

          {/* TmProt Details */}
          <div className="rounded-lg border border-amber-500/25 bg-[#040914] p-3.5 space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="flex items-center gap-1.5 text-xs font-semibold text-amber-200">
                <Thermometer className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
                <span>TmProt Thermostability Details</span>
              </span>
              <div className="flex items-center gap-1.5">
                <PropertyStatusBadge status={row.thermostabilityStatus} />
                {row.thermostabilityResult && (
                  <MockStatusBadge isMock={row.thermostabilityResult.is_mock} />
                )}
              </div>
            </div>

            {row.thermostabilityResult ? (
              <dl className="space-y-1.5 text-[11px]">
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-400">Predictor</dt>
                  <dd className="font-mono text-slate-100">
                    {row.thermostabilityResult.predictor_name} ({row.thermostabilityResult.predictor_version})
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-400">Prediction Type</dt>
                  <dd className="font-mono text-slate-200">{row.thermostabilityResult.prediction_type}</dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-400">Predicted Tm</dt>
                  <dd
                    className="font-mono font-bold text-amber-200"
                    title={
                      row.thermostabilityResult.raw_score !== null
                        ? `${row.thermostabilityResult.raw_score} °C`
                        : 'Unavailable'
                    }
                  >
                    {row.thermostabilityResult.raw_score !== null &&
                    Number.isFinite(row.thermostabilityResult.raw_score)
                      ? `${row.thermostabilityResult.raw_score.toFixed(1)} °C`
                      : 'N/A'}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-400">Units &amp; Classification</dt>
                  <dd className="text-slate-200">
                    {row.thermostabilityResult.units || '°C'} ·{' '}
                    {row.thermostabilityResult.is_experimental ? 'Experimental' : 'In silico (non-experimental)'}
                  </dd>
                </div>
                <div className="flex justify-between gap-2">
                  <dt className="text-slate-400">Predicted At</dt>
                  <dd className="font-mono text-slate-300">
                    {formatIsoTimestamp(row.thermostabilityResult.predicted_at)}
                  </dd>
                </div>
                {tmEntries.map((entry) => (
                  <div key={entry.label} className="flex justify-between gap-2">
                    <dt className="capitalize text-slate-400">{entry.label}</dt>
                    <dd className="truncate font-mono text-slate-200" title={entry.value}>
                      {entry.value}
                    </dd>
                  </div>
                ))}
                <p className="border-t border-slate-800 pt-1.5 text-[10px] leading-relaxed text-slate-400">
                  {row.thermostabilityResult.score_interpretation}
                </p>
                {row.thermostabilityResult.error_message && (
                  <div className="rounded border border-red-500/35 bg-red-950/35 p-2 text-[11px] text-red-200">
                    Error: {row.thermostabilityResult.error_message}
                  </div>
                )}
                {row.thermostabilityResult.skip_reason && (
                  <div className="rounded border border-amber-500/35 bg-amber-950/30 p-2 text-[11px] text-amber-200">
                    Skip Reason: {row.thermostabilityResult.skip_reason}
                  </div>
                )}
              </dl>
            ) : (
              <p className="text-[11px] italic text-slate-500">
                Thermostability has not been imported for this candidate.
              </p>
            )}
          </div>
        </div>
      </div>
    );
  };

  return (
    <section
      aria-labelledby="prop-comparison-title"
      className="overflow-hidden rounded-xl border border-slate-800/90 bg-[#0b1426]/95 shadow-lg shadow-slate-950/35"
    >
      {/* Header & Toolbar */}
      <div className="border-b border-slate-800/80 bg-[#070e1d]/90 p-5 sm:p-6 space-y-4">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h3 id="prop-comparison-title" className="text-base font-semibold text-white">
                Candidate Property Comparison
              </h3>
              <span className="rounded-full border border-slate-700/80 bg-[#0b1426] px-2.5 py-0.5 font-mono text-xs text-cyan-200">
                {filteredRows.length} of {candidates.length}
              </span>
            </div>
            <p className="mt-0.5 text-xs text-slate-400">
              Side-by-side aqueous solubility (NetSolP) and melting temperature (TmProt) outcomes preserving full underlying scores.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {targetSequence &&
              renderCopyBtn(
                'prop-table-target-seq',
                targetSequence,
                'Copy Target Sequence',
                'Copy target reference sequence',
                true
              )}
            {hasFilters && (
              <button
                type="button"
                onClick={resetFilters}
                className="inline-flex min-h-[32px] items-center gap-1.5 rounded-md border border-slate-700/80 bg-[#0b1426] px-2.5 py-1 text-[11px] font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                <RotateCcw className="h-3 w-3" aria-hidden="true" />
                <span>Reset</span>
              </button>
            )}
          </div>
        </div>

        {/* Labeled Search & Status Filter */}
        <div className="grid grid-cols-1 gap-3 border-t border-slate-800/80 pt-4 sm:grid-cols-2">
          <div>
            <label htmlFor="prop-search-input" className="mb-1.5 block text-xs font-medium text-slate-300">
              Search Candidate ID, Model, or Sequence
            </label>
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400"
                aria-hidden="true"
              />
              <input
                id="prop-search-input"
                type="text"
                placeholder="Candidate ID, generator, or motif..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="min-h-[38px] w-full rounded-lg border border-slate-700/80 bg-[#040914] py-2 pl-9 pr-3 text-xs text-white placeholder-slate-500 focus-visible:border-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/50"
              />
            </div>
          </div>

          <div>
            <label htmlFor="prop-status-filter" className="mb-1.5 block text-xs font-medium text-slate-300">
              Evaluation Status Filter
            </label>
            <select
              id="prop-status-filter"
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="min-h-[38px] w-full rounded-lg border border-slate-700/80 bg-[#040914] px-3 py-2 text-xs text-white focus-visible:border-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/50"
            >
              <option value="all">All Statuses</option>
              <option value="completed">Completed (Both Predictors)</option>
              <option value="partially_completed">Partially Completed (One Predictor)</option>
              <option value="failed">Failed</option>
              <option value="not_evaluated">Not Evaluated</option>
            </select>
          </div>
        </div>

        {/* Profile A Eligibility Safeguard Notice */}
        <div className="flex items-start gap-2.5 rounded-lg border border-cyan-500/25 bg-[#040914] px-3.5 py-2.5 text-[11px] text-slate-300">
          <Info className="mt-0.5 h-3.5 w-3.5 shrink-0 text-cyan-400" aria-hidden="true" />
          <span>
            <strong className="text-cyan-200">Ranking eligibility is determined during Pareto Ranking.</strong>{' '}
            Profile A requires both valid solubility and melting-temperature predictions along with canonical sequence checks, domain bounds, duplicate reconciliation, freshness, and verified provenance.
          </span>
        </div>
      </div>

      {/* Desktop Table */}
      <div className="hidden md:block overflow-x-auto bg-[#070e1d]">
        <table className="w-full min-w-[840px] border-collapse text-left text-xs">
          <thead>
            <tr className="border-b border-slate-800/90 bg-[#040914] text-[11px] font-semibold uppercase tracking-wider text-slate-400">
              <th scope="col" className="px-3 py-3">Details</th>
              <th scope="col" className="px-3 py-3">Candidate ID</th>
              <th scope="col" className="px-3 py-3">Length</th>
              <th scope="col" className="px-3 py-3">Models</th>
              <th scope="col" className="px-3 py-3">
                <span className="inline-flex items-center gap-1 text-cyan-300">
                  <Droplets className="h-3.5 w-3.5" aria-hidden="true" />
                  NetSolP Solubility
                </span>
              </th>
              <th scope="col" className="px-3 py-3">Solubility Status</th>
              <th scope="col" className="px-3 py-3">
                <span className="inline-flex items-center gap-1 text-amber-300">
                  <Thermometer className="h-3.5 w-3.5" aria-hidden="true" />
                  TmProt Tm (°C)
                </span>
              </th>
              <th scope="col" className="px-3 py-3">Tm Status</th>
              <th scope="col" className="px-3 py-3">Cohort Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-800/70">
            {filteredRows.length === 0 ? (
              <tr>
                <td colSpan={9} className="py-8 text-center text-xs text-slate-400">
                  {isLoading
                    ? 'Loading property predictions...'
                    : 'No candidate records match the current filter.'}
                </td>
              </tr>
            ) : (
              filteredRows.map((row) => {
                const isExpanded = expandedId === row.candidateId;
                const detailRegionId = `prop-detail-${row.candidateId}`;

                return (
                  <React.Fragment key={row.candidateId}>
                    <tr
                      className={`transition-colors ${
                        isExpanded ? 'bg-cyan-950/30' : 'hover:bg-[#0e1a33]/85'
                      }`}
                    >
                      <td className="px-3 py-3">
                        <button
                          type="button"
                          onClick={() => toggleExpand(row.candidateId)}
                          aria-expanded={isExpanded}
                          aria-controls={detailRegionId}
                          aria-label={`${isExpanded ? 'Collapse' : 'Expand'} property details for ${row.candidateId}`}
                          className="inline-flex min-h-[32px] items-center gap-1 rounded-md border border-slate-700/80 bg-[#0b1426] px-2.5 py-1 text-[11px] font-medium text-cyan-200 transition-colors hover:border-cyan-500/50 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                        >
                          {isExpanded ? (
                            <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                          ) : (
                            <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                          )}
                          <span>{isExpanded ? 'Hide' : 'Details'}</span>
                        </button>
                      </td>

                      <td className="px-3 py-3">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <code className="font-mono text-xs font-semibold text-cyan-200" title={row.candidateId}>
                            {row.candidateId}
                          </code>
                          {renderCopyBtn(
                            `prop-row-id:${row.candidateId}`,
                            row.candidateId,
                            'Copy',
                            `Copy candidate ID ${row.candidateId}`,
                            true
                          )}
                          {row.anyMock && <MockStatusBadge isMock />}
                        </div>
                      </td>

                      <td className="px-3 py-3 font-mono text-slate-200 whitespace-nowrap">
                        {row.sequenceLength} AA
                      </td>

                      <td className="px-3 py-3">
                        <div className="flex flex-wrap gap-1">
                          {row.sourceModels.map((m) => (
                            <span
                              key={m}
                              className="rounded border border-slate-700 bg-[#0b1426] px-1.5 py-0.5 font-mono text-[10px] text-slate-300"
                            >
                              {m}
                            </span>
                          ))}
                        </div>
                      </td>

                      <td
                        className="px-3 py-3 font-mono font-bold text-cyan-200 tabular-nums whitespace-nowrap"
                        title={row.solubilityScore !== null ? String(row.solubilityScore) : 'Unavailable'}
                      >
                        {row.solubilityScore !== null ? row.solubilityScore.toFixed(4) : 'N/A'}
                      </td>

                      <td className="px-3 py-3">
                        <PropertyStatusBadge status={row.solubilityStatus} />
                      </td>

                      <td
                        className="px-3 py-3 font-mono font-bold text-amber-200 tabular-nums whitespace-nowrap"
                        title={row.thermostabilityScore !== null ? `${row.thermostabilityScore} °C` : 'Unavailable'}
                      >
                        {row.thermostabilityScore !== null
                          ? `${row.thermostabilityScore.toFixed(1)} °C`
                          : 'N/A'}
                      </td>

                      <td className="px-3 py-3">
                        <PropertyStatusBadge status={row.thermostabilityStatus} />
                      </td>

                      <td className="px-3 py-3">
                        <PropertyStatusBadge status={row.overallStatus} />
                      </td>
                    </tr>

                    {isExpanded && (
                      <tr id={detailRegionId} className="bg-[#040914]/70">
                        <td colSpan={9} className="p-4">
                          {renderExpandedDetails(row)}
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

      {/* Mobile Card List */}
      <div className="space-y-3 p-4 md:hidden">
        {filteredRows.length === 0 ? (
          <div className="rounded-lg border border-slate-800 bg-[#070e1d] p-6 text-center text-xs text-slate-400">
            {isLoading
              ? 'Loading property predictions...'
              : 'No candidate records match the current filter.'}
          </div>
        ) : (
          filteredRows.map((row) => {
            const isExpanded = expandedId === row.candidateId;
            const detailRegionId = `prop-mobile-detail-${row.candidateId}`;

            return (
              <article
                key={row.candidateId}
                className="rounded-lg border border-slate-800/90 bg-[#070e1d] p-4 space-y-3"
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0 space-y-1">
                    <code className="block truncate font-mono text-xs font-semibold text-cyan-200">
                      {row.candidateId}
                    </code>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-mono text-[11px] text-slate-400">{row.sequenceLength} AA</span>
                      <PropertyStatusBadge status={row.overallStatus} />
                      {row.anyMock && <MockStatusBadge isMock />}
                    </div>
                  </div>

                  <button
                    type="button"
                    onClick={() => toggleExpand(row.candidateId)}
                    aria-expanded={isExpanded}
                    aria-controls={detailRegionId}
                    className="inline-flex min-h-[34px] shrink-0 items-center gap-1 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-3 py-1 text-xs font-semibold text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                  >
                    {isExpanded ? (
                      <ChevronDown className="h-3.5 w-3.5" aria-hidden="true" />
                    ) : (
                      <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                    )}
                    <span>{isExpanded ? 'Hide' : 'Details'}</span>
                  </button>
                </div>

                <dl className="grid grid-cols-2 gap-2.5 text-xs">
                  <div className="rounded border border-slate-800 bg-[#040914] p-2.5 space-y-1">
                    <dt className="text-[10px] text-slate-400">NetSolP Solubility</dt>
                    <dd className="font-mono font-bold text-cyan-200">
                      {row.solubilityScore !== null ? row.solubilityScore.toFixed(4) : 'N/A'}
                    </dd>
                    <PropertyStatusBadge status={row.solubilityStatus} />
                  </div>
                  <div className="rounded border border-slate-800 bg-[#040914] p-2.5 space-y-1">
                    <dt className="text-[10px] text-slate-400">TmProt Tm (°C)</dt>
                    <dd className="font-mono font-bold text-amber-200">
                      {row.thermostabilityScore !== null
                        ? `${row.thermostabilityScore.toFixed(1)} °C`
                        : 'N/A'}
                    </dd>
                    <PropertyStatusBadge status={row.thermostabilityStatus} />
                  </div>
                </dl>

                {isExpanded && <div id={detailRegionId}>{renderExpandedDetails(row)}</div>}
              </article>
            );
          })
        )}
      </div>

      {/* Scientific Distinctness Disclaimer Footer */}
      <div className="border-t border-slate-800/80 bg-[#040914] px-5 py-3.5 text-[11px] text-slate-400 space-y-1">
        <div className="flex items-center gap-1.5 font-semibold text-slate-200">
          <Info className="h-3.5 w-3.5 text-cyan-400" aria-hidden="true" />
          <span>Biophysical Property Evaluation Guidance</span>
        </div>
        <p className="leading-relaxed">
          ProteoNova keeps independent metrics strictly unmerged without cross-predictor blending:
          <strong className="text-slate-200"> Instability Index</strong> reflects sequence heuristics;
          <strong className="text-cyan-200"> NetSolP</strong> estimates E. coli aqueous solubility propensity [0.0, 1.0];
          <strong className="text-amber-200"> TmProt</strong> estimates melting temperature Tm (°C); and
          <strong className="text-slate-200"> S4PRED</strong> predicts 3-state secondary structure. None of these computational scores replace wet-lab characterization.
        </p>
      </div>
    </section>
  );
};
