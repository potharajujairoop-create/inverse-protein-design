import React, { useState } from 'react';
import { CandidateRecord } from '@/types/api';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import {
  Dna,
  Search,
  Filter,
  Copy,
  Check,
  Eye,
  Layers,
  Sparkles,
  FileText,
  AlertCircle,
} from 'lucide-react';

interface CandidateExplorerCardProps {
  candidates: CandidateRecord[];
  targetSequence?: string;
}

export const CandidateExplorerCard: React.FC<CandidateExplorerCardProps> = ({
  candidates,
  targetSequence,
}) => {
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [modelFilter, setModelFilter] = useState<string>('all');
  const [duplicateFilter, setDuplicateFilter] = useState<string>('all');
  const [noveltyFilter, setNoveltyFilter] = useState<string>('all');
  const [selectedCandidate, setSelectedCandidate] = useState<CandidateRecord | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [copiedFasta, setCopiedFasta] = useState<boolean>(false);

  // Copy sequence text
  const handleCopySequence = (id: string, seq: string, e?: React.MouseEvent) => {
    e?.stopPropagation();
    navigator.clipboard.writeText(seq);
    setCopiedId(id);
    setTimeout(() => setCopiedId(null), 2000);
  };

  // Copy FASTA format
  const handleCopyFasta = (candidate: CandidateRecord) => {
    const header = `>${candidate.candidate_id} | models=${candidate.source_models.join(',')} | len=${candidate.sequence_length}`;
    const fasta = `${header}\n${candidate.sequence}`;
    navigator.clipboard.writeText(fasta);
    setCopiedFasta(true);
    setTimeout(() => setCopiedFasta(false), 2000);
  };

  // Filter candidates
  const filteredCandidates = candidates.filter((c) => {
    // Search query
    if (searchQuery.trim()) {
      const q = searchQuery.trim().toLowerCase();
      const matchesId = c.candidate_id.toLowerCase().includes(q);
      const matchesSeq = c.sequence.toLowerCase().includes(q);
      if (!matchesId && !matchesSeq) return false;
    }

    // Model filter
    if (modelFilter !== 'all') {
      if (!c.source_models.map((m) => m.toLowerCase()).includes(modelFilter.toLowerCase())) {
        return false;
      }
    }

    // Duplicate filter
    if (duplicateFilter === 'unique_only' && c.duplicate_status) return false;
    if (duplicateFilter === 'duplicates_only' && !c.duplicate_status) return false;

    // Novelty filter
    if (noveltyFilter === 'novel_only' && c.identical_to_target) return false;
    if (noveltyFilter === 'native_matches' && !c.identical_to_target) return false;

    return true;
  });

  const getSourceModelBadge = (model: string) => {
    const m = model.toLowerCase();
    if (m === 'proteinsolver') {
      return (
        <Badge key={m} variant="secondary" className="bg-purple-50 text-purple-700 border-purple-200 text-[10px] font-mono">
          ProteinSolver
        </Badge>
      );
    }
    if (m === 'proteinmpnn') {
      return (
        <Badge key={m} variant="secondary" className="bg-blue-50 text-blue-700 border-blue-200 text-[10px] font-mono">
          ProteinMPNN
        </Badge>
      );
    }
    if (m === 'esmif1') {
      return (
        <Badge key={m} variant="secondary" className="bg-emerald-50 text-emerald-700 border-emerald-200 text-[10px] font-mono">
          ESM-IF1
        </Badge>
      );
    }
    return (
      <Badge key={m} variant="secondary" className="text-[10px] font-mono">
        {model}
      </Badge>
    );
  };

  return (
    <Card className="border-slate-200 shadow-sm space-y-5">
      {/* Header */}
      <CardHeader className="border-b border-slate-100 bg-slate-50/50 pb-4">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
          <div className="flex items-center gap-2">
            <Dna className="h-5 w-5 text-blue-600" />
            <div>
              <CardTitle className="text-base font-semibold">
                3. Generated Candidate Sequences ({candidates.length})
              </CardTitle>
              <CardDescription className="text-xs mt-0.5">
                Inspect deduplicated inverse folding candidates, multi-model provenance, and native model scores.
              </CardDescription>
            </div>
          </div>
          <Badge variant="outline" className="self-start sm:self-auto text-xs">
            Showing {filteredCandidates.length} of {candidates.length} candidates
          </Badge>
        </div>

        {/* Filter Toolbar */}
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 mt-4 pt-3 border-t border-slate-200 text-xs">
          {/* 1. Text Search */}
          <div className="relative">
            <Search className="absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-400" />
            <input
              type="text"
              placeholder="Search ID or sequence..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full rounded-md border border-slate-300 bg-white pl-8 pr-3 py-1.5 text-xs text-slate-900 shadow-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
            />
          </div>

          {/* 2. Model Filter */}
          <div className="flex items-center gap-1.5">
            <Filter className="h-3.5 w-3.5 text-slate-400 shrink-0" />
            <select
              value={modelFilter}
              onChange={(e) => setModelFilter(e.target.value)}
              className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 shadow-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
            >
              <option value="all">All Generator Models</option>
              <option value="proteinsolver">ProteinSolver only</option>
              <option value="proteinmpnn">ProteinMPNN only</option>
              <option value="esmif1">ESM-IF1 only</option>
            </select>
          </div>

          {/* 3. Duplicate Filter */}
          <div className="flex items-center gap-1.5">
            <Layers className="h-3.5 w-3.5 text-slate-400 shrink-0" />
            <select
              value={duplicateFilter}
              onChange={(e) => setDuplicateFilter(e.target.value)}
              className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 shadow-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
            >
              <option value="all">All Duplication States</option>
              <option value="unique_only">Unique Sequences Only</option>
              <option value="duplicates_only">Merged Duplicates Only</option>
            </select>
          </div>

          {/* 4. Novelty Filter */}
          <div className="flex items-center gap-1.5">
            <Sparkles className="h-3.5 w-3.5 text-slate-400 shrink-0" />
            <select
              value={noveltyFilter}
              onChange={(e) => setNoveltyFilter(e.target.value)}
              className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 shadow-sm focus:border-blue-500 focus:outline-none focus:ring-1 focus:ring-blue-500"
            >
              <option value="all">All Novelty Statuses</option>
              <option value="novel_only">Novel Sequences Only</option>
              <option value="native_matches">Native Matches Only</option>
            </select>
          </div>
        </div>
      </CardHeader>

      <CardContent className="space-y-4 pt-1">
        {filteredCandidates.length === 0 ? (
          <div className="text-center py-10 rounded-lg border border-dashed border-slate-200 bg-slate-50">
            <AlertCircle className="h-8 w-8 text-slate-400 mx-auto mb-2" />
            <p className="text-xs font-semibold text-slate-700">No candidates match the specified filters</p>
            <p className="text-[11px] text-slate-500 mt-1">
              Try relaxing your search terms or filter criteria.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-slate-200">
            <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
              <thead className="bg-slate-50 font-semibold text-slate-700">
                <tr>
                  <th scope="col" className="px-3.5 py-2.5">Candidate ID</th>
                  <th scope="col" className="px-3.5 py-2.5">Sequence Preview</th>
                  <th scope="col" className="px-3.5 py-2.5">Length</th>
                  <th scope="col" className="px-3.5 py-2.5">Source Models</th>
                  <th scope="col" className="px-3.5 py-2.5">Native Scores</th>
                  <th scope="col" className="px-3.5 py-2.5">Flags</th>
                  <th scope="col" className="px-3.5 py-2.5 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 bg-white">
                {filteredCandidates.map((candidate) => (
                  <tr
                    key={candidate.candidate_id}
                    className={`hover:bg-slate-50/80 transition-colors ${
                      selectedCandidate?.candidate_id === candidate.candidate_id ? 'bg-blue-50/40' : ''
                    }`}
                  >
                    {/* Candidate ID */}
                    <td className="px-3.5 py-2.5 font-mono text-[11px] font-semibold text-slate-900 whitespace-nowrap">
                      <div className="flex items-center gap-1.5">
                        <span title={candidate.candidate_id}>
                          {candidate.candidate_id.length > 14
                            ? `${candidate.candidate_id.substring(0, 12)}…`
                            : candidate.candidate_id}
                        </span>
                        <button
                          type="button"
                          onClick={(e) => handleCopySequence(candidate.candidate_id, candidate.candidate_id, e)}
                          className="text-slate-400 hover:text-slate-600 p-0.5"
                          title="Copy Full ID"
                        >
                          {copiedId === candidate.candidate_id ? (
                            <Check className="h-3 w-3 text-emerald-600" />
                          ) : (
                            <Copy className="h-3 w-3" />
                          )}
                        </button>
                      </div>
                    </td>

                    {/* Sequence Preview */}
                    <td className="px-3.5 py-2.5 max-w-[240px]">
                      <div className="flex items-center gap-1.5">
                        <code className="truncate font-mono text-[11px] text-slate-800 bg-slate-100 px-1.5 py-0.5 rounded">
                          {candidate.sequence}
                        </code>
                        <button
                          type="button"
                          onClick={(e) => handleCopySequence(candidate.candidate_id, candidate.sequence, e)}
                          className="text-slate-400 hover:text-slate-600 p-0.5 shrink-0"
                          title="Copy Sequence"
                        >
                          {copiedId === candidate.candidate_id ? (
                            <Check className="h-3 w-3 text-emerald-600" />
                          ) : (
                            <Copy className="h-3 w-3" />
                          )}
                        </button>
                      </div>
                    </td>

                    {/* Sequence Length */}
                    <td className="px-3.5 py-2.5 text-slate-700 whitespace-nowrap font-medium">
                      {candidate.sequence_length} AA
                    </td>

                    {/* Source Models */}
                    <td className="px-3.5 py-2.5">
                      <div className="flex flex-wrap gap-1">
                        {candidate.source_models.map((m) => getSourceModelBadge(m))}
                      </div>
                    </td>

                    {/* Native Scores */}
                    <td className="px-3.5 py-2.5 text-[11px] font-mono">
                      <div className="space-y-0.5">
                        {Object.entries(candidate.model_scores).map(([k, v]) => (
                          <div key={k} className="text-slate-600 truncate max-w-[160px]">
                            <span className="text-slate-400">{k}:</span>{' '}
                            <span className="font-semibold text-slate-800">
                              {v !== null ? (typeof v === 'number' ? v.toFixed(3) : v) : '—'}
                            </span>
                          </div>
                        ))}
                      </div>
                    </td>

                    {/* Flags */}
                    <td className="px-3.5 py-2.5 whitespace-nowrap">
                      <div className="flex flex-col gap-1">
                        {candidate.identical_to_target ? (
                          <Badge variant="warning" className="text-[10px] w-fit">
                            Native Match
                          </Badge>
                        ) : (
                          <Badge variant="success" className="text-[10px] w-fit">
                            Novel
                          </Badge>
                        )}
                        {candidate.duplicate_status && (
                          <Badge variant="secondary" className="text-[10px] bg-amber-50 text-amber-700 border-amber-200 w-fit">
                            Merged ({candidate.occurrence_count}×)
                          </Badge>
                        )}
                      </div>
                    </td>

                    {/* Actions */}
                    <td className="px-3.5 py-2.5 text-right whitespace-nowrap">
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        onClick={() =>
                          setSelectedCandidate(
                            selectedCandidate?.candidate_id === candidate.candidate_id ? null : candidate
                          )
                        }
                        className="h-7 text-[11px] px-2.5 gap-1 text-slate-600 hover:text-slate-900"
                      >
                        <Eye className="h-3 w-3" />
                        {selectedCandidate?.candidate_id === candidate.candidate_id ? 'Close' : 'Inspect'}
                      </Button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Selected Candidate Detailed Inspection Drawer / Panel */}
        {selectedCandidate && (
          <div className="rounded-lg border-2 border-blue-200 bg-blue-50/30 p-4 space-y-4 shadow-sm animate-in fade-in duration-150">
            <div className="flex items-start justify-between border-b border-blue-100 pb-3">
              <div className="space-y-0.5">
                <span className="text-[11px] font-bold text-blue-700 uppercase tracking-wider">
                  Detailed Candidate Inspection
                </span>
                <h4 className="font-mono text-sm font-bold text-slate-900 flex items-center gap-2">
                  {selectedCandidate.candidate_id}
                </h4>
              </div>
              <div className="flex items-center gap-2">
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={() => handleCopyFasta(selectedCandidate)}
                  className="h-7 text-xs px-2.5 gap-1.5 bg-white text-slate-700"
                >
                  {copiedFasta ? <Check className="h-3.5 w-3.5 text-emerald-600" /> : <FileText className="h-3.5 w-3.5" />}
                  {copiedFasta ? 'Copied FASTA' : 'Copy FASTA'}
                </Button>
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  onClick={() => setSelectedCandidate(null)}
                  className="h-7 text-xs px-2 text-slate-500 hover:text-slate-800"
                >
                  Close
                </Button>
              </div>
            </div>

            {/* Sequence Block */}
            <div className="space-y-1.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-slate-700">Full Amino Acid Sequence ({selectedCandidate.sequence_length} AA)</span>
                <button
                  type="button"
                  onClick={(e) => handleCopySequence(selectedCandidate.candidate_id, selectedCandidate.sequence, e)}
                  className="text-xs text-blue-600 hover:underline flex items-center gap-1"
                >
                  {copiedId === selectedCandidate.candidate_id ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                  Copy Sequence
                </button>
              </div>
              <div className="font-mono text-xs text-slate-900 break-all leading-relaxed select-all bg-white p-3 rounded border border-blue-100 shadow-inner">
                {selectedCandidate.sequence}
              </div>
            </div>

            {/* Target vs Candidate Alignment Hint */}
            {targetSequence && (
              <div className="text-xs text-slate-600 bg-white p-3 rounded border border-slate-200 space-y-1">
                <span className="font-semibold text-slate-800 block text-[11px]">
                  Comparison to Native Backbone:
                </span>
                <p className="text-[11px] leading-relaxed">
                  {selectedCandidate.identical_to_target ? (
                    <span className="text-amber-700 font-medium">
                      Exact match to native target sequence ({targetSequence.length} AA).
                    </span>
                  ) : (
                    <span className="text-slate-700">
                      Sequence is novel compared to native backbone. Detailed residue-level alignment and mutation
                      mapping can be explored in Stage 3 Step 6 (Candidate Evaluation & Physicochemical Profiling).
                    </span>
                  )}
                </p>
              </div>
            )}

            {/* Provenance Table */}
            <div className="space-y-2">
              <span className="text-xs font-semibold text-slate-800 block">
                Multi-Model Generation Provenance ({selectedCandidate.generation_provenance.length} Record{selectedCandidate.generation_provenance.length === 1 ? '' : 's'})
              </span>
              <div className="overflow-x-auto rounded border border-slate-200 bg-white">
                <table className="min-w-full divide-y divide-slate-100 text-left text-xs">
                  <thead className="bg-slate-50 text-[11px] font-semibold text-slate-600">
                    <tr>
                      <th className="px-3 py-1.5">Generator Model</th>
                      <th className="px-3 py-1.5">Generation Type</th>
                      <th className="px-3 py-1.5">Model Score</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 font-mono text-[11px]">
                    {selectedCandidate.generation_provenance.map((prov, idx) => (
                      <tr key={idx}>
                        <td className="px-3 py-1.5 font-bold text-slate-800">{prov.model_name}</td>
                        <td className="px-3 py-1.5 text-slate-600">{prov.generation_type}</td>
                        <td className="px-3 py-1.5 font-semibold text-slate-900">
                          {prov.raw_score !== null ? prov.raw_score.toFixed(4) : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        )}
      </CardContent>
    </Card>
  );
};

export default CandidateExplorerCard;