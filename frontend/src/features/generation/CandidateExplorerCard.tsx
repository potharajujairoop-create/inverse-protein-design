import React, { useEffect, useMemo, useRef, useState } from 'react';
import { CandidateRecord } from '@/types/api';
import {
  Search,
  Copy,
  Check,
  AlertTriangle,
  Eye,
  X,
  Dna,
  RotateCcw,
  FileCode2,
} from 'lucide-react';

interface CandidateExplorerCardProps {
  candidates: CandidateRecord[];
  targetSequence?: string;
}

type ModelFilter = 'all' | 'proteinsolver' | 'proteinmpnn' | 'esmif1';
type DuplicateFilter = 'all' | 'unique_only' | 'duplicates_only';
type NoveltyFilter = 'all' | 'novel_only' | 'native_matches';

const MODEL_META: Record<string, { label: string; pillClass: string }> = {
  proteinsolver: {
    label: 'ProteinSolver',
    pillClass: 'border-cyan-500/35 bg-cyan-500/15 text-cyan-200',
  },
  proteinmpnn: {
    label: 'ProteinMPNN',
    pillClass: 'border-teal-500/35 bg-teal-500/15 text-teal-200',
  },
  esmif1: {
    label: 'ESM-IF1',
    pillClass: 'border-indigo-400/35 bg-indigo-500/15 text-indigo-200',
  },
};

function getModelBadge(modelName: string): { label: string; pillClass: string } {
  const key = modelName.toLowerCase();
  return (
    MODEL_META[key] ?? {
      label: modelName,
      pillClass: 'border-slate-600/70 bg-slate-800/80 text-slate-200',
    }
  );
}

function formatScoreValue(val: number | null | undefined, digits = 3): string {
  return typeof val === 'number' && Number.isFinite(val) ? val.toFixed(digits) : 'N/A';
}

function formatTimestamp(isoString: string): string {
  const parsed = new Date(isoString);
  if (Number.isNaN(parsed.getTime())) {
    return isoString;
  }
  return parsed.toLocaleString(undefined, {
    year: 'numeric',
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

function formatParameterValue(value: unknown): string {
  if (value === null || value === undefined) return 'null';
  if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') {
    return String(value);
  }
  try {
    return JSON.stringify(value);
  } catch {
    return String(value);
  }
}

export const CandidateExplorerCard: React.FC<CandidateExplorerCardProps> = ({
  candidates,
  targetSequence,
}) => {
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [modelFilter, setModelFilter] = useState<ModelFilter>('all');
  const [duplicateFilter, setDuplicateFilter] = useState<DuplicateFilter>('all');
  const [noveltyFilter, setNoveltyFilter] = useState<NoveltyFilter>('all');

  const [selectedCandidateId, setSelectedCandidateId] = useState<string | null>(null);
  const [copyFeedback, setCopyFeedback] = useState<{
    key: string;
    status: 'copied' | 'error';
  } | null>(null);
  const copyTimerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (copyTimerRef.current !== null) {
        window.clearTimeout(copyTimerRef.current);
      }
    };
  }, []);

  const handleCopy = async (key: string, text: string) => {
    if (copyTimerRef.current !== null) {
      window.clearTimeout(copyTimerRef.current);
    }

    try {
      if (!navigator.clipboard || typeof navigator.clipboard.writeText !== 'function') {
        throw new Error('Clipboard API unavailable');
      }
      await navigator.clipboard.writeText(text);
      setCopyFeedback({ key, status: 'copied' });
    } catch {
      setCopyFeedback({ key, status: 'error' });
    }

    copyTimerRef.current = window.setTimeout(() => {
      setCopyFeedback(null);
      copyTimerRef.current = null;
    }, 2400);
  };

  const buildFasta = (candidate: CandidateRecord) =>
    `>${candidate.candidate_id} | models=${candidate.source_models.join(',')} | len=${candidate.sequence_length}\n${candidate.sequence}`;

  const filteredCandidates = useMemo(() => {
    const query = searchQuery.trim().toLowerCase();

    return candidates.filter((candidate) => {
      if (query) {
        const matchesId = candidate.candidate_id.toLowerCase().includes(query);
        const matchesSeq = candidate.sequence.toLowerCase().includes(query);
        if (!matchesId && !matchesSeq) return false;
      }

      if (modelFilter !== 'all') {
        const hasModel = candidate.source_models.some(
          (model) => model.toLowerCase() === modelFilter
        );
        if (!hasModel) return false;
      }

      if (duplicateFilter === 'unique_only' && candidate.duplicate_status) {
        return false;
      }
      if (duplicateFilter === 'duplicates_only' && !candidate.duplicate_status) {
        return false;
      }

      if (noveltyFilter === 'novel_only' && candidate.identical_to_target) {
        return false;
      }
      if (noveltyFilter === 'native_matches' && !candidate.identical_to_target) {
        return false;
      }

      return true;
    });
  }, [candidates, searchQuery, modelFilter, duplicateFilter, noveltyFilter]);

  const selectedCandidate = useMemo(
    () => candidates.find((c) => c.candidate_id === selectedCandidateId) ?? null,
    [candidates, selectedCandidateId]
  );

  const hasActiveFilters =
    searchQuery.trim() !== '' ||
    modelFilter !== 'all' ||
    duplicateFilter !== 'all' ||
    noveltyFilter !== 'all';

  const resetFilters = () => {
    setSearchQuery('');
    setModelFilter('all');
    setDuplicateFilter('all');
    setNoveltyFilter('all');
  };

  const renderCopyButton = (
    copyKey: string,
    text: string,
    idleLabel: string,
    ariaLabel: string,
    compact = false
  ) => {
    const feedback = copyFeedback?.key === copyKey ? copyFeedback.status : null;

    return (
      <button
        type="button"
        onClick={() => handleCopy(copyKey, text)}
        aria-label={ariaLabel}
        className={`inline-flex items-center gap-1.5 rounded-md border font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#070e1d] ${
          compact ? 'min-h-[32px] px-2.5 py-1 text-[11px]' : 'min-h-[36px] px-3 py-1.5 text-xs'
        } ${
          feedback === 'copied'
            ? 'border-emerald-500/45 bg-emerald-500/15 text-emerald-200'
            : feedback === 'error'
              ? 'border-amber-500/45 bg-amber-500/15 text-amber-200'
              : 'border-slate-700/80 bg-[#0b1426] text-slate-200 hover:border-cyan-500/50 hover:text-cyan-200'
        }`}
      >
        {feedback === 'copied' ? (
          <>
            <Check className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
            <span>Copied</span>
          </>
        ) : feedback === 'error' ? (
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

  return (
    <section
      aria-labelledby="candidate-explorer-title"
      className="overflow-hidden rounded-xl border border-slate-800/90 bg-[#0b1426]/95 shadow-lg shadow-slate-950/35"
    >
      {/* Header & Filters */}
      <div className="border-b border-slate-800/80 bg-[#070e1d]/90 p-5 sm:p-6 space-y-5">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-2.5">
            <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-teal-500/30 bg-teal-500/10 text-teal-300">
              <Dna className="h-4 w-4" aria-hidden="true" />
            </div>
            <div>
              <h2 id="candidate-explorer-title" className="text-base font-semibold text-white">
                3. Generated Candidate Explorer
              </h2>
              <p className="mt-0.5 text-xs text-slate-400">
                Filter deduplicated sequences by originating inverse-folding model, collision status, or novelty and inspect full provenance records.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 self-start sm:self-auto">
            <span className="rounded-full border border-slate-700/80 bg-[#0b1426] px-3 py-1 font-mono text-xs text-cyan-200">
              Showing {filteredCandidates.length} of {candidates.length}
            </span>
            {hasActiveFilters && (
              <button
                type="button"
                onClick={resetFilters}
                className="inline-flex min-h-[32px] items-center gap-1.5 rounded-md border border-slate-700/80 bg-[#0b1426] px-2.5 py-1 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#070e1d]"
              >
                <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Reset</span>
              </button>
            )}
          </div>
        </div>

        {/* Filter Controls */}
        <div className="grid grid-cols-1 gap-3 border-t border-slate-800/80 pt-4 sm:grid-cols-2 lg:grid-cols-4">
          <div>
            <label
              htmlFor="candidate-search"
              className="mb-1.5 block text-xs font-medium text-slate-300"
            >
              Search ID or Sequence
            </label>
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400"
                aria-hidden="true"
              />
              <input
                id="candidate-search"
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Candidate ID or motif (e.g. MKT...)"
                className="w-full rounded-lg border border-slate-700/80 bg-[#040914] py-2 pl-9 pr-3 text-sm text-white placeholder-slate-500 transition-colors focus-visible:border-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/50"
              />
            </div>
          </div>

          <div>
            <label
              htmlFor="candidate-model-filter"
              className="mb-1.5 block text-xs font-medium text-slate-300"
            >
              Originating Model
            </label>
            <select
              id="candidate-model-filter"
              value={modelFilter}
              onChange={(e) => setModelFilter(e.target.value as ModelFilter)}
              className="w-full rounded-lg border border-slate-700/80 bg-[#040914] px-3 py-2 text-sm text-white transition-colors focus-visible:border-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/50"
            >
              <option value="all">All Models</option>
              <option value="proteinsolver">ProteinSolver</option>
              <option value="proteinmpnn">ProteinMPNN</option>
              <option value="esmif1">ESM-IF1</option>
            </select>
          </div>

          <div>
            <label
              htmlFor="candidate-duplicate-filter"
              className="mb-1.5 block text-xs font-medium text-slate-300"
            >
              Deduplication Status
            </label>
            <select
              id="candidate-duplicate-filter"
              value={duplicateFilter}
              onChange={(e) => setDuplicateFilter(e.target.value as DuplicateFilter)}
              className="w-full rounded-lg border border-slate-700/80 bg-[#040914] px-3 py-2 text-sm text-white transition-colors focus-visible:border-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/50"
            >
              <option value="all">All Sequences</option>
              <option value="unique_only">Unique Only (1 occurrence)</option>
              <option value="duplicates_only">Duplicates Only (&gt;1 occurrence)</option>
            </select>
          </div>

          <div>
            <label
              htmlFor="candidate-novelty-filter"
              className="mb-1.5 block text-xs font-medium text-slate-300"
            >
              Novelty vs. Target
            </label>
            <select
              id="candidate-novelty-filter"
              value={noveltyFilter}
              onChange={(e) => setNoveltyFilter(e.target.value as NoveltyFilter)}
              className="w-full rounded-lg border border-slate-700/80 bg-[#040914] px-3 py-2 text-sm text-white transition-colors focus-visible:border-cyan-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400/50"
            >
              <option value="all">All Novelty States</option>
              <option value="novel_only">Novel Sequences Only</option>
              <option value="native_matches">Identical to Target Only</option>
            </select>
          </div>
        </div>
      </div>

      {/* Candidate List / Empty States */}
      <div className="p-5 sm:p-6 space-y-6">
        {candidates.length === 0 ? (
          <div className="rounded-lg border border-slate-800 bg-[#070e1d] p-8 text-center">
            <p className="text-sm font-semibold text-white">No Candidates Available</p>
            <p className="mt-1 text-xs text-slate-400">
              No valid candidate sequences were returned by the executed adapters in this baseline run.
            </p>
          </div>
        ) : filteredCandidates.length === 0 ? (
          <div className="rounded-lg border border-slate-800 bg-[#070e1d] p-8 text-center space-y-3">
            <p className="text-sm font-semibold text-white">No Candidates Match Current Filters</p>
            <p className="text-xs text-slate-400">
              Adjust your search text or filter dropdowns to view candidate records.
            </p>
            <button
              type="button"
              onClick={resetFilters}
              className="inline-flex min-h-[36px] items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-3.5 py-1.5 text-xs font-semibold text-cyan-200 transition-colors hover:bg-cyan-500/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Clear All Filters</span>
            </button>
          </div>
        ) : (
          <>
            {/* Desktop Table */}
            <div className="hidden md:block overflow-x-auto rounded-lg border border-slate-800/90 bg-[#070e1d]">
              <table className="w-full min-w-[780px] border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-slate-800/90 bg-[#040914] text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                    <th scope="col" className="px-4 py-3">
                      Candidate ID
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Sequence Preview
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Source Models
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Native Scores
                    </th>
                    <th scope="col" className="px-4 py-3">
                      Status Flags
                    </th>
                    <th scope="col" className="px-4 py-3 text-right">
                      Actions
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-800/70">
                  {filteredCandidates.map((candidate) => {
                    const isSelected = selectedCandidateId === candidate.candidate_id;
                    const scoreEntries = Object.entries(candidate.model_scores ?? {});

                    return (
                      <tr
                        key={candidate.candidate_id}
                        className={`transition-colors ${
                          isSelected
                            ? 'bg-cyan-950/35'
                            : 'hover:bg-[#0e1a33]/85'
                        }`}
                      >
                        <td className="px-4 py-3.5 align-top">
                          <div className="space-y-1.5">
                            <code
                              className="block max-w-[165px] truncate font-mono text-xs font-semibold text-cyan-200"
                              title={candidate.candidate_id}
                            >
                              {candidate.candidate_id}
                            </code>
                            {renderCopyButton(
                              `id:${candidate.candidate_id}`,
                              candidate.candidate_id,
                              'Copy ID',
                              `Copy candidate ID ${candidate.candidate_id}`,
                              true
                            )}
                          </div>
                        </td>

                        <td className="px-4 py-3.5 align-top">
                          <div className="max-w-[230px] space-y-1.5">
                            <p
                              className="truncate font-mono text-xs text-slate-100"
                              title={candidate.sequence}
                            >
                              {candidate.sequence}
                            </p>
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-mono text-[11px] text-slate-400">
                                {candidate.sequence_length} AA
                              </span>
                              {renderCopyButton(
                                `seq:${candidate.candidate_id}`,
                                candidate.sequence,
                                'Copy Seq',
                                `Copy amino-acid sequence for ${candidate.candidate_id}`,
                                true
                              )}
                            </div>
                          </div>
                        </td>

                        <td className="px-4 py-3.5 align-top">
                          <div className="flex flex-wrap gap-1.5">
                            {candidate.source_models.map((model) => {
                              const badge = getModelBadge(model);
                              return (
                                <span
                                  key={model}
                                  className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${badge.pillClass}`}
                                >
                                  {badge.label}
                                </span>
                              );
                            })}
                          </div>
                        </td>

                        <td className="px-4 py-3.5 align-top">
                          {scoreEntries.length > 0 ? (
                            <div className="space-y-1">
                              {scoreEntries.map(([model, score]) => (
                                <div
                                  key={model}
                                  className="flex items-center justify-between gap-3 font-mono text-[11px]"
                                >
                                  <span className="text-slate-400">
                                    {getModelBadge(model).label}:
                                  </span>
                                  <span className="font-semibold text-white">
                                    {formatScoreValue(score)}
                                  </span>
                                </div>
                              ))}
                            </div>
                          ) : (
                            <span className="text-[11px] text-slate-500">N/A</span>
                          )}
                        </td>

                        <td className="px-4 py-3.5 align-top">
                          <div className="flex flex-wrap gap-1.5">
                            <span
                              className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                                candidate.identical_to_target
                                  ? 'border-amber-500/40 bg-amber-500/15 text-amber-200'
                                  : 'border-emerald-500/35 bg-emerald-500/10 text-emerald-200'
                              }`}
                            >
                              {candidate.identical_to_target ? 'Matches Target' : 'Novel'}
                            </span>
                            <span
                              className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                                candidate.duplicate_status
                                  ? 'border-amber-500/40 bg-amber-500/15 text-amber-200'
                                  : 'border-slate-700 bg-slate-800/80 text-slate-300'
                              }`}
                            >
                              {candidate.duplicate_status
                                ? `Duplicate (${candidate.occurrence_count}×)`
                                : `Unique (${candidate.occurrence_count}×)`}
                            </span>
                          </div>
                        </td>

                        <td className="px-4 py-3.5 text-right align-top">
                          <button
                            type="button"
                            onClick={() =>
                              setSelectedCandidateId(isSelected ? null : candidate.candidate_id)
                            }
                            aria-expanded={isSelected}
                            className={`inline-flex min-h-[34px] items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-semibold transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#070e1d] ${
                              isSelected
                                ? 'border-cyan-400 bg-cyan-500/20 text-cyan-100'
                                : 'border-cyan-500/35 bg-cyan-500/10 text-cyan-200 hover:bg-cyan-500/20'
                            }`}
                          >
                            {isSelected ? (
                              <>
                                <X className="h-3.5 w-3.5" aria-hidden="true" />
                                <span>Close</span>
                              </>
                            ) : (
                              <>
                                <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                                <span>Inspect</span>
                              </>
                            )}
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            {/* Mobile Candidate Card List */}
            <div className="space-y-3 md:hidden">
              {filteredCandidates.map((candidate) => {
                const isSelected = selectedCandidateId === candidate.candidate_id;
                const scoreEntries = Object.entries(candidate.model_scores ?? {});

                return (
                  <article
                    key={candidate.candidate_id}
                    className={`rounded-lg border p-4 space-y-3 ${
                      isSelected
                        ? 'border-cyan-500/60 bg-cyan-950/25'
                        : 'border-slate-800/90 bg-[#070e1d]'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <code
                          className="block truncate font-mono text-xs font-semibold text-cyan-200"
                          title={candidate.candidate_id}
                        >
                          {candidate.candidate_id}
                        </code>
                        <span className="mt-0.5 block font-mono text-[11px] text-slate-400">
                          {candidate.sequence_length} AA · Occurrence {candidate.occurrence_count}×
                        </span>
                      </div>

                      <button
                        type="button"
                        onClick={() =>
                          setSelectedCandidateId(isSelected ? null : candidate.candidate_id)
                        }
                        aria-expanded={isSelected}
                        className="inline-flex min-h-[36px] shrink-0 items-center gap-1.5 rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-3 py-1.5 text-xs font-semibold text-cyan-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
                      >
                        {isSelected ? (
                          <>
                            <X className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Close</span>
                          </>
                        ) : (
                          <>
                            <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                            <span>Inspect</span>
                          </>
                        )}
                      </button>
                    </div>

                    <div className="flex flex-wrap gap-1.5">
                      {candidate.source_models.map((model) => {
                        const badge = getModelBadge(model);
                        return (
                          <span
                            key={model}
                            className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${badge.pillClass}`}
                          >
                            {badge.label}
                          </span>
                        );
                      })}
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                          candidate.identical_to_target
                            ? 'border-amber-500/40 bg-amber-500/15 text-amber-200'
                            : 'border-emerald-500/35 bg-emerald-500/10 text-emerald-200'
                        }`}
                      >
                        {candidate.identical_to_target ? 'Matches Target' : 'Novel'}
                      </span>
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${
                          candidate.duplicate_status
                            ? 'border-amber-500/40 bg-amber-500/15 text-amber-200'
                            : 'border-slate-700 bg-slate-800/80 text-slate-300'
                        }`}
                      >
                        {candidate.duplicate_status ? 'Duplicate' : 'Unique'}
                      </span>
                    </div>

                    <div className="rounded border border-slate-800 bg-[#040914] p-2.5">
                      <p className="truncate font-mono text-xs text-slate-100" title={candidate.sequence}>
                        {candidate.sequence}
                      </p>
                    </div>

                    {scoreEntries.length > 0 && (
                      <div className="flex flex-wrap gap-2">
                        {scoreEntries.map(([model, score]) => (
                          <span
                            key={model}
                            className="rounded border border-slate-800 bg-[#040914] px-2 py-1 font-mono text-[11px] text-slate-200"
                          >
                            {getModelBadge(model).label}: {formatScoreValue(score)}
                          </span>
                        ))}
                      </div>
                    )}

                    <div className="flex flex-wrap gap-2 pt-1">
                      {renderCopyButton(
                        `m-id:${candidate.candidate_id}`,
                        candidate.candidate_id,
                        'Copy ID',
                        `Copy candidate ID ${candidate.candidate_id}`,
                        true
                      )}
                      {renderCopyButton(
                        `m-seq:${candidate.candidate_id}`,
                        candidate.sequence,
                        'Copy Sequence',
                        `Copy amino-acid sequence for ${candidate.candidate_id}`,
                        true
                      )}
                    </div>
                  </article>
                );
              })}
            </div>
          </>
        )}

        {/* Selected Candidate Inspection Panel */}
        {selectedCandidate && (
          <div
            role="region"
            aria-labelledby="candidate-inspection-title"
            className="rounded-xl border border-cyan-500/40 bg-[#070e1d] p-5 sm:p-6 space-y-5 shadow-inner shadow-cyan-950/20"
          >
            <div className="flex flex-col gap-3 border-b border-slate-800/80 pb-4 sm:flex-row sm:items-start sm:justify-between">
              <div className="space-y-1">
                <span className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-cyan-300">
                  <FileCode2 className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>Candidate Provenance & Sequence Record</span>
                </span>
                <h3
                  id="candidate-inspection-title"
                  className="font-mono text-sm font-bold text-white break-all sm:text-base"
                >
                  {selectedCandidate.candidate_id}
                </h3>
              </div>

              <button
                type="button"
                onClick={() => setSelectedCandidateId(null)}
                aria-label="Close candidate inspection panel"
                className="inline-flex min-h-[36px] items-center gap-1.5 self-start rounded-lg border border-slate-700/80 bg-[#0b1426] px-3 py-1.5 text-xs font-medium text-slate-200 transition-colors hover:border-cyan-500/50 hover:text-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
                <span>Close Inspection</span>
              </button>
            </div>

            {/* Summary Metadata Grid */}
            <dl className="grid grid-cols-2 gap-3 text-xs sm:grid-cols-3 lg:grid-cols-6">
              <div className="rounded-lg border border-slate-800/80 bg-[#040914] p-3">
                <dt className="text-[11px] text-slate-400">Length</dt>
                <dd className="mt-1 font-mono font-semibold text-white">
                  {selectedCandidate.sequence_length} AA
                </dd>
              </div>
              <div className="rounded-lg border border-slate-800/80 bg-[#040914] p-3">
                <dt className="text-[11px] text-slate-400">Duplicate Status</dt>
                <dd className="mt-1 font-semibold text-slate-100">
                  {selectedCandidate.duplicate_status ? 'Duplicate' : 'Unique'}
                </dd>
              </div>
              <div className="rounded-lg border border-slate-800/80 bg-[#040914] p-3">
                <dt className="text-[11px] text-slate-400">Occurrences</dt>
                <dd className="mt-1 font-mono font-semibold text-white">
                  {selectedCandidate.occurrence_count}
                </dd>
              </div>
              <div className="rounded-lg border border-slate-800/80 bg-[#040914] p-3">
                <dt className="text-[11px] text-slate-400">Identical to Target</dt>
                <dd
                  className={`mt-1 font-semibold ${
                    selectedCandidate.identical_to_target ? 'text-amber-300' : 'text-emerald-300'
                  }`}
                >
                  {selectedCandidate.identical_to_target ? 'Yes (Native Match)' : 'No (Novel)'}
                </dd>
              </div>
              <div className="rounded-lg border border-slate-800/80 bg-[#040914] p-3">
                <dt className="text-[11px] text-slate-400">Validation</dt>
                <dd className="mt-1 font-mono font-medium text-cyan-200">
                  {selectedCandidate.validation_status}
                </dd>
              </div>
              <div className="rounded-lg border border-slate-800/80 bg-[#040914] p-3">
                <dt className="text-[11px] text-slate-400">Generation Types</dt>
                <dd className="mt-1 font-mono text-slate-200">
                  {selectedCandidate.generation_types.join(', ') || 'baseline'}
                </dd>
              </div>
            </dl>

            {selectedCandidate.validation_error && (
              <div className="rounded-lg border border-amber-500/35 bg-amber-500/10 p-3 text-xs text-amber-200">
                Validation note: {selectedCandidate.validation_error}
              </div>
            )}

            {/* Full Sequence & Copy Actions */}
            <div className="space-y-2.5">
              <div className="flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
                <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                  Full Amino-Acid Sequence
                </h4>
                <div className="flex flex-wrap gap-2">
                  {renderCopyButton(
                    `inspect-id:${selectedCandidate.candidate_id}`,
                    selectedCandidate.candidate_id,
                    'Copy Candidate ID',
                    `Copy candidate ID ${selectedCandidate.candidate_id}`
                  )}
                  {renderCopyButton(
                    `inspect-seq:${selectedCandidate.candidate_id}`,
                    selectedCandidate.sequence,
                    'Copy Sequence',
                    `Copy full sequence for ${selectedCandidate.candidate_id}`
                  )}
                  {renderCopyButton(
                    `inspect-fasta:${selectedCandidate.candidate_id}`,
                    buildFasta(selectedCandidate),
                    'Copy FASTA',
                    `Copy FASTA record for ${selectedCandidate.candidate_id}`
                  )}
                </div>
              </div>

              <pre className="max-h-40 overflow-x-auto whitespace-pre-wrap break-all rounded-lg border border-slate-800 bg-[#040914] p-3.5 font-mono text-xs leading-relaxed text-cyan-100 select-all">
                {selectedCandidate.sequence}
              </pre>

              <p className="text-[11px] text-slate-400">
                {targetSequence
                  ? `Target reference length: ${targetSequence.length} AA. Proceed to Property Analysis (/properties) or Candidate Explorer (/candidates) for downstream biophysical evaluation and Pareto ranking.`
                  : 'Proceed to Property Analysis (/properties) or Candidate Explorer (/candidates) for downstream biophysical evaluation and Pareto ranking.'}
              </p>
            </div>

            {/* Native Model Scores */}
            <div className="space-y-2">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                Aggregated Model Native Scores
              </h4>
              <div className="flex flex-wrap gap-2">
                {Object.entries(selectedCandidate.model_scores ?? {}).length > 0 ? (
                  Object.entries(selectedCandidate.model_scores).map(([model, score]) => {
                    const badge = getModelBadge(model);
                    return (
                      <div
                        key={model}
                        className="inline-flex items-center gap-2 rounded-lg border border-slate-800 bg-[#040914] px-3 py-1.5 text-xs"
                      >
                        <span className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${badge.pillClass}`}>
                          {badge.label}
                        </span>
                        <span className="font-mono font-semibold text-white">
                          {formatScoreValue(score, 4)}
                        </span>
                      </div>
                    );
                  })
                ) : (
                  <span className="text-xs text-slate-400">No native model scores recorded.</span>
                )}
              </div>
            </div>

            {/* Full Provenance Records */}
            <div className="space-y-2.5">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
                Generation Provenance ({selectedCandidate.generation_provenance.length} record
                {selectedCandidate.generation_provenance.length === 1 ? '' : 's'})
              </h4>

              {selectedCandidate.generation_provenance.length === 0 ? (
                <p className="text-xs text-slate-400">No provenance entries recorded.</p>
              ) : (
                <>
                  {/* Desktop Provenance Table */}
                  <div className="hidden sm:block overflow-x-auto rounded-lg border border-slate-800 bg-[#040914]">
                    <table className="w-full min-w-[620px] border-collapse text-left text-xs">
                      <thead>
                        <tr className="border-b border-slate-800 text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                          <th scope="col" className="px-3.5 py-2.5">
                            Model
                          </th>
                          <th scope="col" className="px-3.5 py-2.5">
                            Generation Type
                          </th>
                          <th scope="col" className="px-3.5 py-2.5">
                            Raw Score
                          </th>
                          <th scope="col" className="px-3.5 py-2.5">
                            Generation Parameters
                          </th>
                          <th scope="col" className="px-3.5 py-2.5">
                            Timestamp
                          </th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/70">
                        {selectedCandidate.generation_provenance.map((prov, index) => {
                          const badge = getModelBadge(prov.model_name);
                          const paramEntries = Object.entries(prov.generation_parameters ?? {});
                          return (
                            <tr key={`${prov.model_name}-${prov.timestamp}-${index}`}>
                              <td className="px-3.5 py-2.5 align-top">
                                <span
                                  className={`inline-block rounded-full border px-2 py-0.5 text-[11px] font-medium ${badge.pillClass}`}
                                >
                                  {badge.label}
                                </span>
                              </td>
                              <td className="px-3.5 py-2.5 align-top font-mono text-slate-200">
                                {prov.generation_type}
                              </td>
                              <td className="px-3.5 py-2.5 align-top font-mono font-semibold text-white">
                                {formatScoreValue(prov.raw_score, 4)}
                              </td>
                              <td className="px-3.5 py-2.5 align-top">
                                {paramEntries.length > 0 ? (
                                  <div className="flex flex-wrap gap-1">
                                    {paramEntries.map(([paramKey, paramVal]) => (
                                      <span
                                        key={paramKey}
                                        className="rounded border border-slate-800 bg-[#0b1426] px-1.5 py-0.5 font-mono text-[11px] text-cyan-200"
                                      >
                                        {paramKey}={formatParameterValue(paramVal)}
                                      </span>
                                    ))}
                                  </div>
                                ) : (
                                  <span className="text-slate-500">—</span>
                                )}
                              </td>
                              <td
                                className="px-3.5 py-2.5 align-top font-mono text-[11px] text-slate-300"
                                title={prov.timestamp}
                              >
                                {formatTimestamp(prov.timestamp)}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>

                  {/* Mobile Provenance Cards */}
                  <div className="space-y-2.5 sm:hidden">
                    {selectedCandidate.generation_provenance.map((prov, index) => {
                      const badge = getModelBadge(prov.model_name);
                      const paramEntries = Object.entries(prov.generation_parameters ?? {});
                      return (
                        <div
                          key={`${prov.model_name}-${prov.timestamp}-${index}`}
                          className="rounded-lg border border-slate-800 bg-[#040914] p-3 text-xs space-y-2"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span
                              className={`rounded-full border px-2 py-0.5 text-[11px] font-medium ${badge.pillClass}`}
                            >
                              {badge.label}
                            </span>
                            <span className="font-mono text-[11px] text-slate-300">
                              {prov.generation_type}
                            </span>
                          </div>
                          <div className="flex items-center justify-between text-[11px]">
                            <span className="text-slate-400">Raw Score</span>
                            <span className="font-mono font-semibold text-white">
                              {formatScoreValue(prov.raw_score, 4)}
                            </span>
                          </div>
                          <div>
                            <span className="block text-[11px] text-slate-400">
                              Generation Parameters
                            </span>
                            {paramEntries.length > 0 ? (
                              <div className="mt-1 flex flex-wrap gap-1">
                                {paramEntries.map(([paramKey, paramVal]) => (
                                  <span
                                    key={paramKey}
                                    className="rounded border border-slate-800 bg-[#0b1426] px-1.5 py-0.5 font-mono text-[11px] text-cyan-200"
                                  >
                                    {paramKey}={formatParameterValue(paramVal)}
                                  </span>
                                ))}
                              </div>
                            ) : (
                              <span className="text-slate-500">—</span>
                            )}
                          </div>
                          <div className="text-[11px] text-slate-400">
                            Timestamp:{' '}
                            <span className="font-mono text-slate-300">
                              {formatTimestamp(prov.timestamp)}
                            </span>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </>
              )}
            </div>
          </div>
        )}
      </div>
    </section>
  );
};
