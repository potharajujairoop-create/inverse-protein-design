import React, { useState, useMemo, useEffect } from 'react';
import { useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery } from '@tanstack/react-query';
import PageContainer from '@/components/layout/PageContainer';
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';
import {
  CandidateRecord,
  GenerationStructuralEvaluationResponse,
  BaselineGenerationResponse,
} from '@/types/api';
import { getGeneration } from '@/services/apiServices';
import {
  ColabExportCard,
  ColabImportCard,
  StructuralEvaluationCard,
  CandidateLeaderboardCard,
} from '@/features/structural';
import {
  Boxes,
  Sparkles,
  ArrowLeft,
  ArrowRight,
  Dna,
  Layers,
  FlaskConical,
  AlertCircle,
  AlertTriangle,
  RotateCcw,
  Info,
  Database,
  TrendingUp,
  Compass,
  CheckCircle2,
  Cpu,
  Binary,
  Loader2,
} from 'lucide-react';

export interface StructuralNavigationState {
  candidates: CandidateRecord[];
  generationId?: string;
  structureId?: string;
  targetSequence?: string;
}

type NavigationValidationResult =
  | {
      status: 'valid';
      data: {
        candidates: CandidateRecord[];
        generationId: string;
        structureId?: string;
        targetSequence?: string;
      };
    }
  | {
      status: 'missing_generation_id';
      data: {
        candidates: CandidateRecord[];
        structureId?: string;
        targetSequence?: string;
      };
    }
  | { status: 'zero_candidates' }
  | { status: 'malformed_candidates' }
  | { status: 'missing_state' };

/**
 * Validates an individual candidate record against fields required by ProteoNova workflow.
 */
function isValidCandidateRecord(item: unknown): item is CandidateRecord {
  if (!item || typeof item !== 'object') {
    return false;
  }
  const c = item as Record<string, unknown>;

  if (typeof c.candidate_id !== 'string' || c.candidate_id.trim() === '') {
    return false;
  }
  if (typeof c.sequence !== 'string' || c.sequence.trim() === '') {
    return false;
  }
  if (
    typeof c.sequence_length !== 'number' ||
    !Number.isInteger(c.sequence_length) ||
    c.sequence_length < 0
  ) {
    return false;
  }
  if (
    !Array.isArray(c.source_models) ||
    !c.source_models.every((m) => typeof m === 'string')
  ) {
    return false;
  }
  if (typeof c.duplicate_status !== 'boolean') {
    return false;
  }
  if (
    typeof c.occurrence_count !== 'number' ||
    !Number.isInteger(c.occurrence_count) ||
    c.occurrence_count < 0
  ) {
    return false;
  }
  if (typeof c.identical_to_target !== 'boolean') {
    return false;
  }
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
  if (!Array.isArray(c.generation_provenance)) {
    return false;
  }
  for (const prov of c.generation_provenance) {
    if (!prov || typeof prov !== 'object') {
      return false;
    }
    const p = prov as Record<string, unknown>;
    if (typeof p.model_name !== 'string' || typeof p.generation_type !== 'string') {
      return false;
    }
    if (p.raw_score !== null && (typeof p.raw_score !== 'number' || !Number.isFinite(p.raw_score))) {
      return false;
    }
  }

  return true;
}

/**
 * Defensively parses and validates incoming navigation state from upstream pages.
 */
function parseNavigationState(state: unknown): NavigationValidationResult {
  if (!state || typeof state !== 'object') {
    return { status: 'missing_state' };
  }

  const s = state as Record<string, unknown>;

  if (!('candidates' in s) || !Array.isArray(s.candidates)) {
    return { status: 'missing_state' };
  }

  if (s.candidates.length === 0) {
    return { status: 'zero_candidates' };
  }

  const validCandidates: CandidateRecord[] = [];
  for (const c of s.candidates) {
    if (isValidCandidateRecord(c)) {
      validCandidates.push(c);
    } else {
      return { status: 'malformed_candidates' };
    }
  }

  const generationId =
    typeof s.generationId === 'string' && s.generationId.trim().length > 0
      ? s.generationId.trim()
      : undefined;

  const structureId =
    typeof s.structureId === 'string' && s.structureId.trim().length > 0
      ? s.structureId.trim()
      : undefined;

  const targetSequence =
    typeof s.targetSequence === 'string' && s.targetSequence.trim().length > 0
      ? s.targetSequence.trim()
      : undefined;

  if (!generationId) {
    return {
      status: 'missing_generation_id',
      data: {
        candidates: validCandidates,
        structureId,
        targetSequence,
      },
    };
  }

  return {
    status: 'valid',
    data: {
      candidates: validCandidates,
      generationId,
      structureId,
      targetSequence,
    },
  };
}

/**
 * Strictly validates the returned generation response from GET /api/generation/{generation_id}.
 * Enforces non-empty generation_id, structure_id, target_sequence, non-empty candidates array,
 * that every candidate satisfies isValidCandidateRecord, and that the returned generation_id
 * matches the requested ID.
 */
function validateRestoredGeneration(
  data: unknown,
  requestedId: string
): BaselineGenerationResponse {
  if (!data || typeof data !== 'object') {
    throw new Error('Malformed generation response: expected an object.');
  }

  const res = data as Record<string, unknown>;

  if (typeof res.generation_id !== 'string' || res.generation_id.trim() === '') {
    throw new Error("Generation response is missing a valid 'generation_id'.");
  }

  const cleanRequested = requestedId.trim();
  if (res.generation_id.trim() !== cleanRequested) {
    throw new Error(
      `Returned generation_id '${res.generation_id}' does not match requested '${cleanRequested}'.`
    );
  }

  if (typeof res.structure_id !== 'string' || res.structure_id.trim() === '') {
    throw new Error("Generation response is missing a valid 'structure_id'.");
  }

  if (typeof res.target_sequence !== 'string' || res.target_sequence.trim() === '') {
    throw new Error("Generation response is missing a valid 'target_sequence'.");
  }

  if (!Array.isArray(res.candidates) || res.candidates.length === 0) {
    throw new Error('Generation response contains zero candidate sequences.');
  }

  for (let i = 0; i < res.candidates.length; i++) {
    if (!isValidCandidateRecord(res.candidates[i])) {
      throw new Error(`Candidate record at index ${i} failed validation against CandidateRecord schema.`);
    }
  }

  return data as BaselineGenerationResponse;
}

export const StructuralEvaluationPage: React.FC = () => {
  const location = useLocation();
  const navigate = useNavigate();
  const [searchParams, setSearchParams] = useSearchParams();
  const genIdParam = searchParams.get('generation_id')?.trim();

  // Validate incoming navigation state (Priority 1)
  const parsed = useMemo(() => {
    return parseNavigationState(location.state);
  }, [location.state]);

  // Synchronize URL search params if generationId arrives via navigation state
  useEffect(() => {
    if (parsed.status === 'valid' && parsed.data?.generationId) {
      if (searchParams.get('generation_id') !== parsed.data.generationId) {
        setSearchParams({ generation_id: parsed.data.generationId }, { replace: true });
      }
    }
  }, [parsed, searchParams, setSearchParams]);

  // TanStack Query to restore generation context from URL param if navigation state is missing/invalid (Priority 2)
  const {
    data: restoredGen,
    isLoading: isRestoring,
    isError: isRestoreError,
    error: restoreError,
    refetch: refetchRestoredGen,
  } = useQuery<BaselineGenerationResponse>({
    queryKey: ['generation', genIdParam],
    queryFn: async () => {
      const data = await getGeneration(genIdParam!);
      return validateRestoredGeneration(data, genIdParam!);
    },
    enabled: parsed.status !== 'valid' && Boolean(genIdParam),
    staleTime: 5 * 60 * 1000,
    retry: 1,
  });

  // Unified / effective navigation validation result implementing safe precedence:
  // Priority 1: location.state with valid candidates & generationId
  // Priority 2: Restored from GET /api/generation/{generation_id} via URL search param
  // Priority 3: Fallback to parsed navigation state (missing_state, etc.)
  const effectiveParsed = useMemo<NavigationValidationResult>(() => {
    if (parsed.status === 'valid') {
      return parsed;
    }
    if (restoredGen) {
      try {
        const validated = validateRestoredGeneration(restoredGen, genIdParam || restoredGen.generation_id);
        return {
          status: 'valid',
          data: {
            candidates: validated.candidates,
            generationId: validated.generation_id,
            structureId: validated.structure_id,
            targetSequence: validated.target_sequence,
          },
        };
      } catch {
        return { status: 'malformed_candidates' };
      }
    }
    return parsed;
  }, [parsed, restoredGen, genIdParam]);

  // Retain structural evaluation batch response in page state to share with leaderboard
  const [structuralResult, setStructuralResult] = useState<GenerationStructuralEvaluationResponse | null>(null);

  // Existing Generation Restoration State
  const [restoreId, setRestoreId] = useState<string>('');
  const [restoreSuccess, setRestoreSuccess] = useState<string | null>(null);

  // TanStack Query mutation for restoring existing generation
  const restoreMutation = useMutation<BaselineGenerationResponse, Error, string>({
    mutationFn: async (id: string) => {
      setRestoreSuccess(null);
      const cleanId = id.trim();
      if (!cleanId) {
        throw new Error('Please enter a valid Generation ID.');
      }
      const data = await getGeneration(cleanId);
      return validateRestoredGeneration(data, cleanId);
    },
    onSuccess: (data) => {
      setRestoreSuccess(
        `Successfully retrieved generation ${data.generation_id} with ${data.candidates.length} candidate(s). Navigating to structural evaluation...`
      );
      navigate(`/structural?generation_id=${encodeURIComponent(data.generation_id)}`, {
        replace: true,
        state: {
          candidates: data.candidates,
          generationId: data.generation_id,
          structureId: data.structure_id,
          targetSequence: data.target_sequence,
          restored: true,
        },
      });
    },
  });

  const handleRestoreSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const cleanId = restoreId.trim();
    if (!cleanId) return;
    if (restoreMutation.isPending) return;
    setSearchParams({ generation_id: cleanId });
    restoreMutation.mutate(cleanId);
  };

  const renderRestoreCard = () => (
    <div className="pt-4 mt-2 border-t border-slate-200">
      <div className="rounded-lg border border-slate-200 bg-white p-4 shadow-xs space-y-3">
        <div className="flex items-center gap-2 text-slate-900">
          <Database className="h-4 w-4 text-indigo-600" />
          <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-700">
            Restore Existing Generation Run
          </h4>
        </div>
        <p className="text-xs text-slate-500 leading-relaxed">
          Retrieve a previously generated candidate collection by its Generation ID (e.g.{' '}
          <code
            className="font-mono text-indigo-600 cursor-pointer hover:underline"
            onClick={() => {
              setRestoreId('gen_ca128c69481c');
              if (restoreMutation.isError) restoreMutation.reset();
            }}
            title="Click to insert verified generation ID"
          >
            gen_ca128c69481c
          </code>
          ) to execute 3D structural evaluation without repeating sequence generation or property prediction.
        </p>

        <form onSubmit={handleRestoreSubmit} className="space-y-3">
          <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2">
            <input
              type="text"
              value={restoreId}
              onChange={(e) => {
                setRestoreId(e.target.value);
                if (restoreMutation.isError) restoreMutation.reset();
              }}
              placeholder="e.g. gen_ca128c69481c"
              disabled={restoreMutation.isPending}
              className="flex-1 rounded-md border border-slate-300 bg-white px-3 py-1.5 font-mono text-xs text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none focus:ring-1 focus:ring-indigo-500 disabled:opacity-50"
            />
            <Button
              type="submit"
              disabled={restoreMutation.isPending || restoreId.trim() === ''}
              className="gap-2 bg-indigo-600 hover:bg-indigo-700 text-white text-xs h-8 px-4 shrink-0 font-medium shadow-xs"
            >
              {restoreMutation.isPending ? (
                <>
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  Retrieving Generation...
                </>
              ) : (
                <>
                  <Database className="h-3.5 w-3.5" />
                  Load Generation
                </>
              )}
            </Button>
          </div>

          {restoreMutation.isError && (
            <Alert variant="destructive" className="py-2 text-xs">
              <AlertCircle className="h-4 w-4" />
              <AlertTitle className="text-xs font-semibold">Restoration Error</AlertTitle>
              <AlertDescription className="text-[11px] mt-0.5">
                {restoreMutation.error instanceof Error
                  ? restoreMutation.error.message
                  : 'Failed to retrieve generation. Please verify the ID and ensure the backend is running.'}
              </AlertDescription>
            </Alert>
          )}

          {restoreSuccess && (
            <Alert variant="info" className="border-emerald-200 bg-emerald-50 text-emerald-900 py-2 text-xs">
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              <AlertTitle className="text-xs font-semibold">Retrieval Confirmed</AlertTitle>
              <AlertDescription className="text-[11px] mt-0.5">
                {restoreSuccess}
              </AlertDescription>
            </Alert>
          )}
        </form>
      </div>
    </div>
  );

  return (
    <PageContainer
      title="3D Structural Evaluation & Fold Validation"
      description="Import ESMFold predicted 3D structures, execute optimal Kabsch superposition against target backbone, and evaluate C-alpha RMSD and TM-score."
      badge={<Badge variant="outline">Stage 05</Badge>}
    >
      {/* State: Restoring Generation via URL */}
      {isRestoring && effectiveParsed.status !== 'valid' && (
        <Card className="border-blue-200 bg-blue-50/30 shadow-sm p-12 text-center mb-6">
          <div className="flex flex-col items-center justify-center space-y-3">
            <Loader2 className="h-8 w-8 text-blue-600 animate-spin" />
            <h3 className="text-sm font-semibold text-slate-800">
              Restoring Generation Run <code className="font-mono text-blue-700">{genIdParam}</code>...
            </h3>
            <p className="text-xs text-slate-500 max-w-sm">
              Retrieving candidate collection, target sequence, and structure metadata from the server for 3D structural evaluation.
            </p>
          </div>
        </Card>
      )}

      {/* State: Generation Restoration Error */}
      {isRestoreError && effectiveParsed.status !== 'valid' && (
        <div className="space-y-4 mb-6">
          <Alert variant="destructive" className="py-2.5 text-xs">
            <AlertCircle className="h-4 w-4" />
            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3 w-full">
              <div>
                <AlertTitle className="text-xs font-semibold">Generation Retrieval Failed</AlertTitle>
                <AlertDescription className="text-[11px] mt-0.5">
                  Could not retrieve generation <code>{genIdParam}</code>: {restoreError instanceof Error ? restoreError.message : 'Generation not found.'}
                </AlertDescription>
              </div>
              <Button
                variant="outline"
                size="sm"
                onClick={() => refetchRestoredGen()}
                className="shrink-0 bg-white hover:bg-rose-100 text-rose-900 border-rose-300 text-xs h-8 gap-1.5"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Retry
              </Button>
            </div>
          </Alert>
        </div>
      )}

      {/* State 1: Missing State */}
      {!isRestoring && effectiveParsed.status === 'missing_state' && (
        <Card className="border-amber-200 bg-amber-50/40 shadow-sm">
          <CardHeader className="pb-3">
            <div className="flex items-center gap-2 text-amber-900">
              <AlertCircle className="h-5 w-5 text-amber-600" />
              <CardTitle className="text-base font-semibold">
                No Navigation Context Available
              </CardTitle>
            </div>
            <CardDescription className="text-xs text-amber-700 mt-1">
              No candidate collection or generation ID was provided to the 3D structural evaluation workflow.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <p className="text-xs text-slate-700 leading-relaxed">
              3D structural evaluation requires candidate sequences generated in Stage 02 Sequence Generation
              and an active Generation ID to manage ESMFold Colab prediction batches and store rigid-body superposition
              metrics. Please select or generate candidates to proceed.
            </p>
            <div className="flex flex-wrap items-center gap-3 pt-2">
              <Button
                onClick={() => navigate('/generation')}
                className="gap-2 bg-blue-600 hover:bg-blue-700 text-white text-xs h-9 px-4"
              >
                <FlaskConical className="h-4 w-4" />
                Go to Sequence Generation
                <ArrowRight className="h-4 w-4" />
              </Button>
              <Button
                variant="outline"
                onClick={() => navigate('/ranking')}
                className="gap-1.5 text-xs h-9 px-4 text-slate-700"
              >
                <TrendingUp className="h-4 w-4 text-indigo-600" />
                Go to Pareto Ranking
              </Button>
              <Button
                variant="outline"
                onClick={() => navigate('/candidates')}
                className="text-xs h-9 px-4 text-slate-700"
              >
                Go to Candidate Explorer
              </Button>
            </div>

            {/* Restore Existing Generation Run */}
            {renderRestoreCard()}
          </CardContent>
        </Card>
      )}

      {/* State 2: Zero Candidates */}
      {!isRestoring && effectiveParsed.status === 'zero_candidates' && (
        <Card className="border-slate-200 shadow-sm">
          <CardHeader className="pb-3">
            <div className="flex items-center gap-2 text-slate-800">
              <AlertCircle className="h-5 w-5 text-slate-400" />
              <CardTitle className="text-base font-semibold">
                Candidate Collection Is Empty
              </CardTitle>
            </div>
            <CardDescription className="text-xs text-slate-500 mt-1">
              The received navigation context contains zero candidate sequences.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <p className="text-xs text-slate-600 leading-relaxed">
              No candidates are available for structural folding and superposition. Please adjust sampling parameters in Sequence Generation.
            </p>
            <Button
              onClick={() => navigate('/generation')}
              className="gap-2 bg-blue-600 hover:bg-blue-700 text-white text-xs h-9 px-4"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Configure Sequence Generation
            </Button>
          </CardContent>
        </Card>
      )}

      {/* State 3: Malformed Candidates */}
      {!isRestoring && effectiveParsed.status === 'malformed_candidates' && (
        <Card className="border-rose-200 bg-rose-50/40 shadow-sm">
          <CardHeader className="pb-3">
            <div className="flex items-center gap-2 text-rose-900">
              <AlertTriangle className="h-5 w-5 text-rose-600" />
              <CardTitle className="text-base font-semibold">
                Malformed Candidate Records
              </CardTitle>
            </div>
            <CardDescription className="text-xs text-rose-700 mt-1">
              The received navigation state contains invalid or unparseable candidate records.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <p className="text-xs text-slate-700 leading-relaxed">
              One or more candidate items are missing required fields (candidate_id, sequence).
              Please return to Sequence Generation to regenerate valid candidates.
            </p>
            <Button
              onClick={() => navigate('/generation')}
              className="gap-2 bg-rose-600 hover:bg-rose-700 text-white text-xs h-9 px-4"
            >
              <RotateCcw className="h-3.5 w-3.5" />
              Return to Sequence Generation
            </Button>
          </CardContent>
        </Card>
      )}

      {/* State 4: Missing Generation ID */}
      {!isRestoring && effectiveParsed.status === 'missing_generation_id' && (
        <Card className="border-amber-200 bg-amber-50/40 shadow-sm">
          <CardHeader className="pb-3">
            <div className="flex items-center gap-2 text-amber-900">
              <AlertTriangle className="h-5 w-5 text-amber-600" />
              <CardTitle className="text-base font-semibold">
                Active Generation ID Required for Structural Evaluation
              </CardTitle>
            </div>
            <CardDescription className="text-xs text-amber-700 mt-1">
              Received {effectiveParsed.data.candidates.length} candidates, but no generation ID was provided.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <p className="text-xs text-slate-700 leading-relaxed">
              3D structural evaluation requires an active baseline generation ID to export ESMFold prediction bundles,
              monitor Colab prediction status, import predicted PDB structures, and persist rigid-body Kabsch superposition
              results in SQLite storage.
            </p>
            <div className="flex flex-wrap items-center gap-3 pt-2">
              <Button
                variant="outline"
                onClick={() => navigate('/properties', { state: location.state })}
                className="gap-1.5 text-xs h-9 px-4 text-slate-700 border-slate-300 hover:bg-slate-100"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                Back to Properties
              </Button>
              <Button
                onClick={() => navigate('/generation')}
                className="gap-2 bg-blue-600 hover:bg-blue-700 text-white text-xs h-9 px-4"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                Go to Sequence Generation
              </Button>
            </div>

            {/* Restore Existing Generation Run */}
            {renderRestoreCard()}
          </CardContent>
        </Card>
      )}

      {/* State 5: Valid Candidates and Generation ID Loaded */}
      {effectiveParsed.status === 'valid' && (
        <div className="space-y-6">
          {/* Confirmation Banner for Restored Generation */}
          {((location.state as { restored?: boolean } | null)?.restored ||
            (Boolean(genIdParam) && parsed.status !== 'valid')) && (
            <Alert variant="info" className="border-emerald-200 bg-emerald-50 text-emerald-900">
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              <AlertTitle className="text-xs font-semibold">Existing Generation Restored</AlertTitle>
              <AlertDescription className="text-xs mt-0.5 leading-relaxed">
                Successfully restored generation <code className="font-mono font-semibold">{effectiveParsed.data.generationId}</code> containing{' '}
                <strong>{effectiveParsed.data.candidates.length}</strong> validated candidate(s) for target structure{' '}
                <code className="font-mono">{effectiveParsed.data.structureId || 'Custom'}</code>. Ready for 3D structural evaluation.
              </AlertDescription>
            </Alert>
          )}

          {/* Workflow Header & Context Banner */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 p-4 rounded-lg border border-slate-200 bg-white shadow-xs">
            <div className="flex items-center gap-3">
              <div className="p-2 rounded-lg bg-indigo-50 text-indigo-700 border border-indigo-100">
                <Boxes className="h-5 w-5" />
              </div>
              <div>
                <h3 className="text-sm font-semibold text-slate-900">
                  Candidate Collection Context
                </h3>
                <div className="flex flex-wrap items-center gap-3 text-xs text-slate-500 mt-0.5">
                  <span>
                    Total: <strong className="font-mono text-slate-800">{effectiveParsed.data.candidates.length}</strong> candidates
                  </span>
                  <span>
                    Generation ID: <strong className="font-mono text-indigo-700">{effectiveParsed.data.generationId}</strong>
                  </span>
                  {effectiveParsed.data.structureId && (
                    <span>
                      Structure: <strong className="font-mono text-slate-800">{effectiveParsed.data.structureId}</strong>
                    </span>
                  )}
                  {effectiveParsed.data.targetSequence && (
                    <span>
                      Target Backbone: <strong className="font-mono text-slate-800">{effectiveParsed.data.targetSequence.length} AA</strong>
                    </span>
                  )}
                </div>
              </div>
            </div>

            <div className="flex items-center gap-2">
              <Button
                variant="outline"
                size="sm"
                onClick={() => navigate('/properties', { state: location.state })}
                className="gap-1.5 text-xs text-slate-700 border-slate-300 hover:bg-slate-100"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                Back to Properties
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => navigate('/candidates', { state: location.state })}
                className="gap-1.5 text-xs text-slate-700 border-slate-300 hover:bg-slate-100"
              >
                <Layers className="h-3.5 w-3.5" />
                Back to Explorer
              </Button>
            </div>
          </div>

          {/* Context Overview Grid */}
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <Card className="border-slate-200 shadow-xs">
              <CardContent className="p-4 flex items-center justify-between">
                <div>
                  <div className="text-[11px] font-medium text-slate-500 uppercase tracking-wider">
                    Generation Run
                  </div>
                  <div className="font-mono text-xs font-semibold text-indigo-700 truncate max-w-[150px] mt-1" title={effectiveParsed.data.generationId}>
                    {effectiveParsed.data.generationId}
                  </div>
                  <div className="text-[11px] text-slate-400 mt-0.5">
                    Structure: {effectiveParsed.data.structureId || 'Custom'}
                  </div>
                </div>
                <div className="p-2 rounded-md bg-indigo-50 text-indigo-600">
                  <Database className="h-5 w-5" />
                </div>
              </CardContent>
            </Card>

            <Card className="border-slate-200 shadow-xs">
              <CardContent className="p-4 flex items-center justify-between">
                <div>
                  <div className="text-[11px] font-medium text-slate-500 uppercase tracking-wider">
                    Candidate Variants
                  </div>
                  <div className="text-xl font-bold text-slate-900 mt-1">
                    {effectiveParsed.data.candidates.length}
                  </div>
                  <div className="text-[11px] text-emerald-600 flex items-center gap-1 mt-0.5">
                    <CheckCircle2 className="h-3 w-3" />
                    Ingestion Validated
                  </div>
                </div>
                <div className="p-2 rounded-md bg-blue-50 text-blue-600">
                  <Dna className="h-5 w-5" />
                </div>
              </CardContent>
            </Card>

            <Card className="border-slate-200 shadow-xs">
              <CardContent className="p-4 flex items-center justify-between">
                <div>
                  <div className="text-[11px] font-medium text-slate-500 uppercase tracking-wider">
                    Reference Backbone
                  </div>
                  <div className="text-xl font-bold text-slate-900 mt-1">
                    {effectiveParsed.data.targetSequence ? `${effectiveParsed.data.targetSequence.length} AA` : 'Available in PDB'}
                  </div>
                  <div className="text-[11px] text-slate-400 mt-0.5">
                    Target Coordinate Space
                  </div>
                </div>
                <div className="p-2 rounded-md bg-amber-50 text-amber-600">
                  <Compass className="h-5 w-5" />
                </div>
              </CardContent>
            </Card>

            <Card className="border-slate-200 shadow-xs">
              <CardContent className="p-4 flex items-center justify-between">
                <div>
                  <div className="text-[11px] font-medium text-slate-500 uppercase tracking-wider">
                    Evaluation Pipeline
                  </div>
                  <div className="text-xs font-bold text-slate-800 mt-1">
                    ESMFold + Kabsch
                  </div>
                  <div className="text-[11px] text-indigo-600 flex items-center gap-1 mt-0.5">
                    <Sparkles className="h-3 w-3" />
                    RMSD & TM-Score
                  </div>
                </div>
                <div className="p-2 rounded-md bg-purple-50 text-purple-600">
                  <Cpu className="h-5 w-5" />
                </div>
              </CardContent>
            </Card>
          </div>

          {/* Workflow Sections */}
          <div className="space-y-6">
            {/* Section 1A: ESMFold 3D Prediction Export (Stage 3 Step 4H-2A) */}
            <ColabExportCard
              generationId={effectiveParsed.data.generationId}
              candidatesCount={effectiveParsed.data.candidates.length}
              structureId={effectiveParsed.data.structureId}
              targetSequence={effectiveParsed.data.targetSequence}
            />

            {/* Section 1B: ESMFold 3D Structure Ingestion & Import (Stage 3 Step 4H-2B) */}
            <ColabImportCard
              generationId={effectiveParsed.data.generationId}
            />

            {/* Section 2: 3D Structural Evaluation & Rigid-Body Superposition (Stage 3 Step 4H-3B) */}
            <StructuralEvaluationCard
              generationId={effectiveParsed.data.generationId}
              candidatesCount={effectiveParsed.data.candidates.length}
              onEvaluationComplete={setStructuralResult}
            />

            {/* Section 3: Candidate Comparison Leaderboard (Stage 3 Step 4H-4B) */}
            <CandidateLeaderboardCard
              generationId={effectiveParsed.data.generationId}
              candidates={effectiveParsed.data.candidates}
              structuralEvaluationResult={structuralResult}
            />

            {/* Section 4: Scientific Safeguards & Methodology Notice */}
            <Card className="border-slate-200 bg-slate-50/50 shadow-xs">
              <CardHeader className="pb-2">
                <div className="flex items-center gap-2 text-slate-800">
                  <Info className="h-4 w-4 text-slate-600" />
                  <CardTitle className="text-xs font-semibold uppercase tracking-wider text-slate-700">
                    Scientific Methodology & Architectural Safeguards
                  </CardTitle>
                </div>
              </CardHeader>
              <CardContent className="text-xs text-slate-600 space-y-2">
                <div className="grid grid-cols-1 md:grid-cols-3 gap-3 pt-1">
                  <div className="p-3 rounded-md bg-white border border-slate-200">
                    <div className="font-semibold text-slate-800 mb-1 flex items-center gap-1.5">
                      <Binary className="h-3.5 w-3.5 text-indigo-600" />
                      Fixed-Alignment TM-Score
                    </div>
                    <p className="text-[11px] text-slate-500 leading-relaxed">
                      Evaluated using exact C-alpha coordinate distance mapping normalized by target backbone length (L_target).
                      TM-score &gt; 0.5 indicates preserved global fold topology; TM-score &lt; 0.3 indicates random structural similarity.
                    </p>
                  </div>

                  <div className="p-3 rounded-md bg-white border border-slate-200">
                    <div className="font-semibold text-slate-800 mb-1 flex items-center gap-1.5">
                      <Compass className="h-3.5 w-3.5 text-blue-600" />
                      Kabsch Rigid Superposition
                    </div>
                    <p className="text-[11px] text-slate-500 leading-relaxed">
                      Computes optimal rotation matrix U and translation vector t minimizing root-mean-square deviation (RMSD)
                      of paired C-alpha coordinates in Ångströms, independent of protein size and orientation.
                    </p>
                  </div>

                  <div className="p-3 rounded-md bg-white border border-slate-200">
                    <div className="font-semibold text-slate-800 mb-1 flex items-center gap-1.5">
                      <Database className="h-3.5 w-3.5 text-emerald-600" />
                      Coordinate Persistence
                    </div>
                    <p className="text-[11px] text-slate-500 leading-relaxed">
                      Predicted candidate PDB files are stored on disk in SQLite BLOB records and local directories.
                      No arbitrary filesystem PDB streaming endpoint is exposed to the browser client.
                    </p>
                  </div>
                </div>
              </CardContent>
            </Card>
          </div>
        </div>
      )}
    </PageContainer>
  );
};

export default StructuralEvaluationPage;
