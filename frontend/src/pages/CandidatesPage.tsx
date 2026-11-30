import React, { useState, useEffect, useMemo } from 'react';
import { useLocation, Link, useNavigate, useSearchParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import PageContainer from '@/components/layout/PageContainer';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';
import { CandidateRecord, BaselineGenerationResponse } from '@/types/api';
import { CandidateExplorerCard } from '@/features/candidates';
import { getGeneration } from '@/services/apiServices';
import {
  ListFilter,
  ArrowRight,
  ArrowLeft,
  Copy,
  Check,
  Sparkles,
  FlaskConical,
  AlertTriangle,
  RotateCcw,
  Dna,
  Database,
  Loader2,
  AlertCircle,
  TrendingUp,
  Eye,
} from 'lucide-react';

interface CandidatesNavigationState {
  candidates: CandidateRecord[];
  structureId: string;
  targetSequence: string;
  generationId?: string;
}

/**
 * Validates an individual candidate record against fields required by CandidateExplorerCard.
 * Verifies non-empty candidate_id, sequence, non-negative sequence_length, string array source_models,
 * duplicate_status, non-negative occurrence_count, identical_to_target, finite/null model_scores,
 * and valid generation_provenance entries with string model_name/generation_type and finite/null raw_score.
 */
function isValidCandidateRecord(item: unknown): item is CandidateRecord {
  if (!item || typeof item !== 'object') {
    return false;
  }

  const c = item as Record<string, unknown>;

  // candidate_id: non-empty string
  if (typeof c.candidate_id !== 'string' || c.candidate_id.trim() === '') {
    return false;
  }

  // sequence: string
  if (typeof c.sequence !== 'string') {
    return false;
  }

  // sequence_length: non-negative integer
  if (
    typeof c.sequence_length !== 'number' ||
    !Number.isInteger(c.sequence_length) ||
    c.sequence_length < 0
  ) {
    return false;
  }

  // source_models: array of strings
  if (
    !Array.isArray(c.source_models) ||
    !c.source_models.every((m) => typeof m === 'string')
  ) {
    return false;
  }

  // duplicate_status: boolean
  if (typeof c.duplicate_status !== 'boolean') {
    return false;
  }

  // occurrence_count: non-negative integer
  if (
    typeof c.occurrence_count !== 'number' ||
    !Number.isInteger(c.occurrence_count) ||
    c.occurrence_count < 0
  ) {
    return false;
  }

  // identical_to_target: boolean
  if (typeof c.identical_to_target !== 'boolean') {
    return false;
  }

  // model_scores: non-null object whose values are either finite numbers or null
  if (
    !c.model_scores ||
    typeof c.model_scores !== 'object' ||
    Array.isArray(c.model_scores)
  ) {
    return false;
  }
  const scoreValues = Object.values(c.model_scores as Record<string, unknown>);
  for (const v of scoreValues) {
    if (v !== null && (typeof v !== 'number' || !Number.isFinite(v))) {
      return false;
    }
  }

  // generation_provenance: array of non-null objects with model_name, generation_type, raw_score
  if (!Array.isArray(c.generation_provenance)) {
    return false;
  }
  for (const prov of c.generation_provenance) {
    if (!prov || typeof prov !== 'object') {
      return false;
    }
    const p = prov as Record<string, unknown>;
    if (typeof p.model_name !== 'string') {
      return false;
    }
    if (typeof p.generation_type !== 'string') {
      return false;
    }
    if (p.raw_score !== null && (typeof p.raw_score !== 'number' || !Number.isFinite(p.raw_score))) {
      return false;
    }
  }

  return true;
}

/**
 * Runtime validation of untrusted location.state input.
 * Ensures state is an object, structureId and targetSequence are valid strings,
 * and candidates is an array of fully validated CandidateRecord objects.
 */
function parseNavigationState(state: unknown): {
  status: 'valid' | 'zero_candidates' | 'invalid';
  data?: CandidatesNavigationState;
} {
  if (!state || typeof state !== 'object') {
    return { status: 'invalid' };
  }

  const s = state as Record<string, unknown>;

  if (
    typeof s.structureId !== 'string' ||
    s.structureId.trim() === '' ||
    typeof s.targetSequence !== 'string' ||
    !Array.isArray(s.candidates)
  ) {
    return { status: 'invalid' };
  }

  // Validate candidate elements have all required fields used by explorer
  for (const item of s.candidates) {
    if (!isValidCandidateRecord(item)) {
      return { status: 'invalid' };
    }
  }

  const generationId =
    typeof s.generationId === 'string' && s.generationId.trim() !== ''
      ? s.generationId.trim()
      : undefined;

  if (s.candidates.length === 0) {
    return {
      status: 'zero_candidates',
      data: {
        candidates: [],
        structureId: s.structureId.trim(),
        targetSequence: s.targetSequence,
        generationId,
      },
    };
  }

  return {
    status: 'valid',
    data: {
      candidates: s.candidates as CandidateRecord[],
      structureId: s.structureId.trim(),
      targetSequence: s.targetSequence,
      generationId,
    },
  };
}

export const CandidatesPage: React.FC = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const [copiedTarget, setCopiedTarget] = useState<boolean>(false);
  const [showFullTarget, setShowFullTarget] = useState<boolean>(false);
  const [manualIdInput, setManualIdInput] = useState<string>('');

  const parsed = parseNavigationState(location.state);
  const genIdParam = searchParams.get('generation_id')?.trim();
  const candidateIdParam = searchParams.get('candidate_id')?.trim();
  const profileIdParam = searchParams.get('profile_id')?.trim();

  // Synchronize URL if navigation state provided a generationId but URL does not have it
  useEffect(() => {
    if (parsed.status === 'valid' && parsed.data?.generationId) {
      if (searchParams.get('generation_id') !== parsed.data.generationId) {
        const next = new URLSearchParams(searchParams);
        next.set('generation_id', parsed.data.generationId);
        setSearchParams(next, { replace: true });
      }
    }
  }, [parsed, searchParams, setSearchParams]);

  // Query generation by ID if state is missing/invalid but genIdParam is present
  const {
    data: restoredGen,
    isLoading: isRestoring,
    isError: isRestoreError,
    error: restoreError,
  } = useQuery<BaselineGenerationResponse, Error>({
    queryKey: ['generation', genIdParam],
    queryFn: () => getGeneration(genIdParam!),
    enabled: Boolean(parsed.status !== 'valid' && genIdParam),
    staleTime: 5 * 60 * 1000,
    retry: false,
  });

  // Effective candidate data: navigation state or restored from API
  const activeData: CandidatesNavigationState | null = useMemo(() => {
    if (parsed.status === 'valid' && parsed.data) {
      return parsed.data;
    }
    if (restoredGen && Array.isArray(restoredGen.candidates) && restoredGen.candidates.length > 0) {
      return {
        candidates: restoredGen.candidates,
        structureId: restoredGen.structure_id,
        targetSequence: restoredGen.target_sequence,
        generationId: restoredGen.generation_id,
      };
    }
    return null;
  }, [parsed, restoredGen]);

  const isZeroCandidates = useMemo(() => {
    if (parsed.status === 'zero_candidates') return true;
    if (restoredGen && Array.isArray(restoredGen.candidates) && restoredGen.candidates.length === 0) return true;
    return false;
  }, [parsed, restoredGen]);

  // Focused candidate if candidateIdParam exists in loaded candidate collection
  const focusedCandidate = useMemo<CandidateRecord | null>(() => {
    if (!candidateIdParam || !activeData?.candidates) return null;
    return activeData.candidates.find((c) => c.candidate_id === candidateIdParam) ?? null;
  }, [candidateIdParam, activeData]);

  // Return to ranking URL if generationId and profileIdParam exist
  const returnToRankingUrl = useMemo<string | null>(() => {
    const activeGenId = activeData?.generationId || genIdParam;
    if (!activeGenId || !profileIdParam) return null;
    return `/ranking?generation_id=${encodeURIComponent(activeGenId)}&profile_id=${encodeURIComponent(profileIdParam)}`;
  }, [activeData?.generationId, genIdParam, profileIdParam]);

  const handleCopyTarget = (seq: string) => {
    navigator.clipboard.writeText(seq);
    setCopiedTarget(true);
    setTimeout(() => setCopiedTarget(false), 2000);
  };

  const handleManualRestoreSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const clean = manualIdInput.trim();
    if (clean) {
      setSearchParams({ generation_id: clean });
    }
  };

  return (
    <PageContainer
      title="Candidate Sequence Explorer"
      description="Inspect deduplicated candidate collections, model provenance, sequence alignments against target, and S4PRED secondary structure."
      badge={<Badge variant="outline">Stage 03</Badge>}
      actions={
        activeData ? (
          <div className="flex items-center gap-2">
            {returnToRankingUrl && (
              <Link to={returnToRankingUrl}>
                <Button
                  variant="outline"
                  size="sm"
                  className="gap-1.5 text-xs text-indigo-700 border-indigo-300 hover:bg-indigo-50 font-medium"
                  title="Return to multi-objective Pareto ranking"
                >
                  <TrendingUp className="h-3.5 w-3.5 text-indigo-600" />
                  Return to Ranking
                </Button>
              </Link>
            )}
            <Link to="/generation">
              <Button variant="outline" size="sm" className="gap-1.5 text-xs text-slate-600 hover:text-slate-900">
                <ArrowLeft className="h-3.5 w-3.5" />
                Sequence Generation
              </Button>
            </Link>
            <Link
              to={activeData.generationId ? `/properties?generation_id=${encodeURIComponent(activeData.generationId)}` : '/properties'}
              state={{
                candidates: activeData.candidates,
                structureId: activeData.structureId,
                targetSequence: activeData.targetSequence,
                generationId: activeData.generationId,
              }}
            >
              <Button size="sm" className="gap-1.5 text-xs bg-blue-600 hover:bg-blue-700 text-white font-medium shadow-sm">
                <Sparkles className="h-3.5 w-3.5" />
                Evaluate Sequences & Properties
                <ArrowRight className="h-3.5 w-3.5" />
              </Button>
            </Link>
          </div>
        ) : undefined
      }
    >
      {/* Loading State during API Restoration */}
      {isRestoring && (
        <Card className="border-slate-200 shadow-sm p-12 text-center">
          <Loader2 className="h-8 w-8 animate-spin text-blue-600 mx-auto mb-3" />
          <h3 className="text-base font-semibold text-slate-900">Restoring Generation {genIdParam}...</h3>
          <p className="text-xs text-slate-500 mt-1">Retrieving candidate sequences from storage.</p>
        </Card>
      )}

      {/* Error State if Restoration Fails */}
      {isRestoreError && (
        <div className="space-y-6">
          <Alert variant="destructive">
            <AlertCircle className="h-4 w-4" />
            <AlertTitle>Generation Retrieval Failed</AlertTitle>
            <AlertDescription className="text-xs mt-1 space-y-2">
              <p>
                Could not retrieve generation <code>{genIdParam}</code>: {restoreError?.message || 'Generation not found.'}
              </p>
              <p className="text-[11px] text-red-700">
                Please verify the Generation ID or configure a new baseline sequence generation run.
              </p>
            </AlertDescription>
          </Alert>

          <Card className="border-slate-200 shadow-sm p-8 text-center space-y-4">
            <div className="max-w-md mx-auto space-y-3">
              <h4 className="text-sm font-semibold text-slate-800">Try Another Generation ID</h4>
              <form onSubmit={handleManualRestoreSubmit} className="flex gap-2">
                <input
                  type="text"
                  value={manualIdInput}
                  onChange={(e) => setManualIdInput(e.target.value)}
                  placeholder="e.g. gen_ca128c69481c"
                  className="flex-1 rounded-md border border-slate-300 px-3 py-1.5 font-mono text-xs text-slate-900"
                />
                <Button type="submit" size="sm" className="bg-blue-600 hover:bg-blue-700 text-white text-xs">
                  <Database className="h-3.5 w-3.5 mr-1" />
                  Load
                </Button>
              </form>
              <Button
                variant="outline"
                onClick={() => navigate('/generation')}
                className="gap-2 text-xs h-9 px-4 mt-2"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Return to Sequence Generation
              </Button>
            </div>
          </Card>
        </div>
      )}

      {/* Missing or Malformed State without URL generation ID */}
      {!activeData && !isRestoring && !isRestoreError && !isZeroCandidates && (
        <div className="space-y-6">
          <Alert variant="warning">
            <AlertTriangle className="h-4 w-4" />
            <AlertTitle>Preprocessed Candidates Required</AlertTitle>
            <AlertDescription className="text-xs space-y-1">
              <p>
                The Candidate Explorer requires a collection of candidate sequences produced from a preprocessed
                backbone structure. No valid candidate generation result was found in the current page session.
              </p>
            </AlertDescription>
          </Alert>

          <Card className="border-dashed border-2 bg-slate-50/50">
            <CardContent className="flex flex-col items-center justify-center p-12 text-center">
              <div className="flex h-14 w-14 items-center justify-center rounded-full bg-blue-100 text-blue-600 mb-4">
                <FlaskConical className="h-7 w-7" />
              </div>
              <h3 className="text-base font-semibold text-slate-900">No Candidate Collection Loaded</h3>
              <p className="text-xs text-slate-500 max-w-md mt-1 mb-5 leading-relaxed">
                Please generate candidate sequences from a target structure backbone or load an existing Generation ID.
              </p>
              <div className="flex flex-wrap gap-2.5 justify-center mb-6">
                <Button
                  onClick={() => navigate('/generation')}
                  className="gap-2 bg-blue-600 hover:bg-blue-700 text-white text-xs h-9 px-4"
                >
                  <ArrowLeft className="h-4 w-4" />
                  Go to Sequence Generation
                </Button>
                <Button
                  variant="outline"
                  onClick={() => navigate('/structure')}
                  className="text-xs h-9 px-4 text-slate-700"
                >
                  Go to Structure Intake
                </Button>
              </div>

              {/* Restore Existing Generation Run Form */}
              <div className="pt-4 border-t border-slate-200 text-left w-full max-w-md">
                <div className="flex items-center gap-2 text-slate-800 mb-2">
                  <Database className="h-4 w-4 text-indigo-600" />
                  <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-700">
                    Restore Existing Generation Run
                  </h4>
                </div>
                <p className="text-xs text-slate-500 mb-3">
                  Load candidates from an existing generation by ID (e.g.{' '}
                  <code
                    className="font-mono text-indigo-600 cursor-pointer hover:underline"
                    onClick={() => setManualIdInput('gen_ca128c69481c')}
                    title="Click to insert verified generation ID"
                  >
                    gen_ca128c69481c
                  </code>
                  ).
                </p>
                <form onSubmit={handleManualRestoreSubmit} className="flex gap-2">
                  <input
                    type="text"
                    value={manualIdInput}
                    onChange={(e) => setManualIdInput(e.target.value)}
                    placeholder="e.g. gen_ca128c69481c"
                    className="flex-1 rounded-md border border-slate-300 px-3 py-1.5 font-mono text-xs text-slate-900"
                  />
                  <Button
                    type="submit"
                    size="sm"
                    disabled={!manualIdInput.trim()}
                    className="bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-medium"
                  >
                    <Database className="h-3.5 w-3.5 mr-1" />
                    Load Generation
                  </Button>
                </form>
              </div>
            </CardContent>
          </Card>
        </div>
      )}

      {/* Zero Candidates State */}
      {isZeroCandidates && (
        <div className="space-y-6">
          <Alert variant="warning">
            <AlertTriangle className="h-4 w-4" />
            <AlertTitle>Generation Output Contains Zero Candidates</AlertTitle>
            <AlertDescription className="text-xs space-y-1">
              <p>
                The multi-model generation pipeline completed for target structure{' '}
                <code>{activeData?.structureId || restoredGen?.structure_id}</code>, but produced zero candidate sequences (overall status:{' '}
                <code>no_candidates_produced</code>).
              </p>
              <p className="text-[11px] text-slate-500 pt-0.5">
                This outcome can occur if the target backbone coordinates were incompatible with all three generators
                or if sampling constraints resulted in zero candidate yield.
              </p>
            </AlertDescription>
          </Alert>

          <Card className="border-slate-200 shadow-sm">
            <CardHeader className="border-b border-slate-100 bg-slate-50/50 pb-4">
              <CardTitle className="text-sm font-semibold">Generation Target Context</CardTitle>
              <CardDescription className="text-xs">
                Run target structure: <code className="font-mono">{activeData?.structureId || restoredGen?.structure_id}</code>
              </CardDescription>
            </CardHeader>
            <CardContent className="p-8 text-center space-y-4">
              <p className="text-xs text-slate-600 max-w-md mx-auto leading-relaxed">
                No candidates are available for inspection. Please adjust the sampling parameters (e.g. increase
                temperature or verify coordinate continuity) and relaunch sequence generation.
              </p>
              <Button
                onClick={() => navigate('/generation')}
                className="gap-2 bg-blue-600 hover:bg-blue-700 text-white text-xs h-9 px-4 mx-auto"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Return to Sequence Generation
              </Button>
            </CardContent>
          </Card>
        </div>
      )}

      {/* Valid Generation Context with Candidates */}
      {activeData && (
        <div className="space-y-6">
          {/* Target Structure Context Header Card */}
          <Card className="border-slate-200 shadow-sm">
            <CardHeader className="border-b border-slate-100 bg-slate-50/50 pb-4">
              <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                <div className="flex items-center gap-2">
                  <Dna className="h-5 w-5 text-blue-600" />
                  <div>
                    <CardTitle className="text-base font-semibold">Target Structure Context</CardTitle>
                    <CardDescription className="text-xs mt-0.5">
                      Target backbone coordinates and candidate collection summary.
                    </CardDescription>
                  </div>
                </div>
                <Badge variant="navy" className="self-start sm:self-auto text-xs px-2.5 py-1">
                  Collection: {activeData.candidates.length} Candidate{activeData.candidates.length === 1 ? '' : 's'}
                </Badge>
              </div>

              {/* Metadata Bar */}
              <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 mt-4 pt-3 border-t border-slate-200 text-xs">
                <div>
                  <span className="text-slate-400 block text-[11px]">Target Structure ID:</span>
                  <span className="font-mono font-medium text-slate-800 truncate block" title={activeData.structureId}>
                    {activeData.structureId}
                  </span>
                </div>
                <div>
                  <span className="text-slate-400 block text-[11px]">Target Sequence Length:</span>
                  <span className="font-bold text-slate-800">{activeData.targetSequence.length} AA</span>
                </div>
                <div>
                  <span className="text-slate-400 block text-[11px]">Received Candidates:</span>
                  <span className="font-bold text-blue-700">{activeData.candidates.length} sequences</span>
                </div>
              </div>
            </CardHeader>

            <CardContent className="pt-4 pb-4 space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-semibold text-slate-700">
                  Native Backbone Sequence ({activeData.targetSequence.length} AA)
                </span>
                <div className="flex items-center gap-2">
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    onClick={() => setShowFullTarget(!showFullTarget)}
                    className="h-6 text-[11px] px-2 text-slate-500 hover:text-slate-800"
                  >
                    {showFullTarget ? 'Collapse Sequence' : 'Expand Sequence'}
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={() => handleCopyTarget(activeData.targetSequence)}
                    className="h-6 text-[11px] px-2 gap-1"
                  >
                    {copiedTarget ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
                    {copiedTarget ? 'Copied' : 'Copy'}
                  </Button>
                </div>
              </div>
              <div
                className={`font-mono text-xs text-slate-800 break-all leading-relaxed select-all bg-slate-50 p-2.5 rounded border border-slate-200 ${
                  showFullTarget ? 'max-h-60 overflow-y-auto' : 'max-h-16 overflow-hidden'
                }`}
              >
                {activeData.targetSequence}
              </div>
            </CardContent>
          </Card>

          {/* Scientific Provenance Callout */}
          <Alert variant="info">
            <ListFilter className="h-4 w-4" />
            <AlertTitle>Candidate Sequence Provenance & Native Model Scores</AlertTitle>
            <AlertDescription className="text-xs space-y-1">
              <p>
                Candidates are deduplicated by sequence SHA-256 while retaining multi-generator provenance records.
                Model scores (ProteinSolver pseudo-perplexity, ProteinMPNN NLL/recovery, ESM-IF1 log-likelihoods) represent
                native computational scores.
              </p>
            </AlertDescription>
          </Alert>

          {/* Focused Candidate Selection Card (auto-selected from URL candidate_id) */}
          {focusedCandidate && (
            <Card className="border-indigo-300 bg-indigo-50/40 shadow-xs">
              <CardHeader className="border-b border-indigo-100 bg-indigo-50/70 pb-3">
                <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
                  <div className="flex items-center gap-2">
                    <div className="p-1.5 rounded-md bg-indigo-100 text-indigo-700">
                      <Eye className="h-4 w-4" />
                    </div>
                    <div>
                      <div className="flex items-center gap-2">
                        <span className="text-[11px] font-bold text-indigo-700 uppercase tracking-wider">
                          Focused Candidate Selection
                        </span>
                        <Badge variant="navy" className="text-[10px] font-mono">
                          {focusedCandidate.candidate_id}
                        </Badge>
                      </div>
                      <CardDescription className="text-xs text-indigo-900/80 mt-0.5">
                        Candidate focused from ranking navigation ({focusedCandidate.sequence_length} AA, {focusedCandidate.source_models.join(', ')}).
                      </CardDescription>
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      onClick={() => {
                        const next = new URLSearchParams(searchParams);
                        next.delete('candidate_id');
                        setSearchParams(next, { replace: true });
                      }}
                      className="h-7 text-xs px-2.5 text-slate-500 hover:text-slate-800"
                    >
                      Clear Selection
                    </Button>
                  </div>
                </div>
              </CardHeader>
              <CardContent className="p-4 space-y-3">
                <div className="space-y-1">
                  <div className="flex items-center justify-between text-xs font-semibold text-slate-700">
                    <span>Full Sequence ({focusedCandidate.sequence_length} AA):</span>
                    <button
                      type="button"
                      onClick={() => handleCopyTarget(focusedCandidate.sequence)}
                      className="text-xs text-indigo-600 hover:underline flex items-center gap-1"
                    >
                      {copiedTarget ? <Check className="h-3 w-3 text-emerald-600" /> : <Copy className="h-3 w-3" />}
                      Copy Sequence
                    </button>
                  </div>
                  <div className="font-mono text-xs text-slate-900 break-all leading-relaxed select-all bg-white p-3 rounded border border-indigo-100 shadow-inner">
                    {focusedCandidate.sequence}
                  </div>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-2 border-t border-indigo-100 text-xs">
                  <div>
                    <span className="text-slate-400 block text-[10px]">Source Models:</span>
                    <span className="font-medium text-slate-800">{focusedCandidate.source_models.join(', ')}</span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px]">Duplication Status:</span>
                    <span className="font-medium text-slate-800">
                      {focusedCandidate.duplicate_status ? `Merged (${focusedCandidate.occurrence_count}×)` : 'Unique'}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px]">Target Novelty:</span>
                    <span className="font-medium text-slate-800">
                      {focusedCandidate.identical_to_target ? 'Native Match' : 'Novel Sequence'}
                    </span>
                  </div>
                  <div>
                    <span className="text-slate-400 block text-[10px]">Native Scores:</span>
                    <span className="font-mono text-[11px] text-slate-800">
                      {Object.entries(focusedCandidate.model_scores)
                        .filter(([_, v]) => v !== null)
                        .map(([k, v]) => `${k}: ${v?.toFixed(2)}`)
                        .join(' | ') || 'None'}
                    </span>
                  </div>
                </div>
              </CardContent>
            </Card>
          )}

          {/* Invalid or not-found candidate alert */}
          {candidateIdParam && activeData && !focusedCandidate && !isRestoring && (
            <Alert variant="warning">
              <AlertCircle className="h-4 w-4" />
              <AlertTitle>Candidate Not Found</AlertTitle>
              <AlertDescription className="text-xs mt-0.5">
                Candidate <code>{candidateIdParam}</code> was not found in generation cohort <code>{activeData.generationId}</code>. Inspecting complete collection below.
              </AlertDescription>
            </Alert>
          )}

          {/* Reused CandidateExplorerCard Component */}
          <CandidateExplorerCard
            candidates={activeData.candidates}
            targetSequence={activeData.targetSequence}
          />

          {/* Downstream Workflow Navigation Bar */}
          <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 p-4 rounded-lg border border-blue-200 bg-blue-50/60">
            <div>
              <h4 className="text-sm font-semibold text-blue-900">
                Candidate Exploration Ready ({activeData.candidates.length} Unique Candidates)
              </h4>
              <p className="text-xs text-blue-700 mt-0.5">
                Proceed to Stage 04 to evaluate sequence properties (ProtParam), secondary structure (S4PRED), solubility (NetSolP), and thermostability (TmProt).
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {returnToRankingUrl && (
                <Link to={returnToRankingUrl}>
                  <Button variant="outline" className="gap-1.5 text-xs h-9 px-3.5 text-indigo-700 border-indigo-300 hover:bg-indigo-50 font-medium">
                    <TrendingUp className="h-3.5 w-3.5 text-indigo-600" />
                    Return to Ranking
                  </Button>
                </Link>
              )}

              <Link
                to={activeData.generationId ? `/properties?generation_id=${encodeURIComponent(activeData.generationId)}` : '/properties'}
                state={{
                  candidates: activeData.candidates,
                  structureId: activeData.structureId,
                  targetSequence: activeData.targetSequence,
                  generationId: activeData.generationId,
                }}
              >
                <Button className="gap-2 bg-blue-600 hover:bg-blue-700 text-white text-xs h-9 px-4">
                  <Sparkles className="h-3.5 w-3.5" />
                  Proceed to Evaluation & Properties
                  <ArrowRight className="h-4 w-4" />
                </Button>
              </Link>

              <Link to="/generation">
                <Button variant="outline" className="gap-1.5 text-xs h-9 px-3.5 text-slate-700 border-slate-300 hover:bg-slate-100">
                  <RotateCcw className="h-3.5 w-3.5" />
                  New Generation Run
                </Button>
              </Link>
            </div>
          </div>
        </div>
      )}
    </PageContainer>
  );
};

export default CandidatesPage;