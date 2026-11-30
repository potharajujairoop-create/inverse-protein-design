import React, { useState } from 'react';
import { useLocation, Link, useNavigate } from 'react-router-dom';
import { useMutation } from '@tanstack/react-query';
import PageContainer from '@/components/layout/PageContainer';
import { Card, CardContent } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Alert, AlertTitle, AlertDescription } from '@/components/ui/Alert';
import {
  ProcessedStructureResponse,
  BaselineGenerationResponse,
  BaselineGenerationRequest,
} from '@/types/api';
import { generateBaseline } from '@/services/apiServices';
import {
  GenerationConfigCard,
  GenerationSummaryCard,
  CandidateExplorerCard,
} from '@/features/generation';
import {
  Cpu,
  ArrowRight,
  ArrowLeft,
  RotateCcw,
  Sparkles,
  Layers,
  FlaskConical,
} from 'lucide-react';

export const GenerationPage: React.FC = () => {
  const location = useLocation();
  const navigate = useNavigate();

  // Retrieve preprocessed structure from navigation route state
  const structure = (location.state as { structure?: ProcessedStructureResponse } | null)?.structure;

  // Store completed generation response in memory
  const [generationResult, setGenerationResult] = useState<BaselineGenerationResponse | null>(null);

  // TanStack Query mutation for synchronous baseline generation
  const mutation = useMutation<
    BaselineGenerationResponse,
    Error,
    { num_sequences_per_model: number; temperature: number; seed?: number }
  >({
    mutationFn: async (params) => {
      if (!structure) {
        throw new Error('No preprocessed structure loaded. Please return to Structure Intake.');
      }

      const requestPayload: BaselineGenerationRequest = {
        structure_id: structure.structure_id,
        selected_chain_id: structure.selected_chain,
        model_index: structure.model_id,
        num_sequences_per_model: params.num_sequences_per_model,
        temperature: params.temperature,
        seed: params.seed,
      };

      return await generateBaseline(requestPayload);
    },
    onSuccess: (data) => {
      setGenerationResult(data);
    },
  });

  const handleLaunchGeneration = (params: {
    num_sequences_per_model: number;
    temperature: number;
    seed?: number;
  }) => {
    mutation.mutate(params);
  };

  const handleResetGeneration = () => {
    setGenerationResult(null);
    mutation.reset();
  };

  return (
    <PageContainer
      title="Multi-Model Sequence Generation"
      description="Orchestrate ProteinSolver, ProteinMPNN, and ESM-IF1 baseline generators with customizable sampling temperatures and position constraints."
      badge={<Badge variant="outline">Stage 02</Badge>}
      actions={
        structure && (
          <div className="flex items-center gap-2">
            <Link to="/structure">
              <Button variant="outline" size="sm" className="gap-1.5 text-xs text-slate-600 hover:text-slate-900">
                <ArrowLeft className="h-3.5 w-3.5" />
                Structure Intake
              </Button>
            </Link>
            {generationResult && (
              <Button
                variant="outline"
                size="sm"
                onClick={handleResetGeneration}
                className="gap-1.5 text-xs text-slate-600 hover:text-slate-900"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                New Generation Run
              </Button>
            )}
          </div>
        )
      }
    >
      {/* 1. Empty State if no preprocessed structure is in route state */}
      {!structure ? (
        <div className="space-y-6">
          <Alert variant="warning">
            <Cpu className="h-4 w-4" />
            <AlertTitle>Preprocessed Target Structure Required</AlertTitle>
            <AlertDescription className="text-xs space-y-1">
              <p>
                Baseline sequence generation requires 3D backbone coordinate extraction and model compatibility
                verification from a target PDB structure. No preprocessed structure was found in the current session.
              </p>
            </AlertDescription>
          </Alert>

          <Card className="border-dashed border-2 bg-slate-50/50">
            <CardContent className="flex flex-col items-center justify-center p-12 text-center">
              <div className="flex h-14 w-14 items-center justify-center rounded-full bg-blue-100 text-blue-600 mb-4">
                <FlaskConical className="h-7 w-7" />
              </div>
              <h3 className="text-base font-semibold text-slate-900">No Target Structure Loaded</h3>
              <p className="text-xs text-slate-500 max-w-md mt-1 mb-5 leading-relaxed">
                Please upload a PDB coordinate file, select the target chain, and execute preprocessing to generate
                backbone coordinates before configuring sequence generation.
              </p>
              <Button
                onClick={() => navigate('/structure')}
                className="gap-2 bg-blue-600 hover:bg-blue-700 text-white text-xs h-9 px-4"
              >
                <ArrowLeft className="h-4 w-4" />
                Go to Structure Intake & Preprocessing
              </Button>
            </CardContent>
          </Card>
        </div>
      ) : (
        <div className="space-y-6">
          {/* Scientific Context Callout */}
          <Alert variant="info">
            <Cpu className="h-4 w-4" />
            <AlertTitle>Tri-Model Baseline Inverse Folding</AlertTitle>
            <AlertDescription className="text-xs space-y-1">
              <p>
                Executes all three baseline generators sequentially in a single verified pipeline. Native scoring metrics
                (ProteinMPNN NLL/recovery, ProteinSolver pseudo-perplexity, ESM-IF1 log-likelihoods) are preserved, and
                candidates are automatically deduplicated by sequence SHA-256.
              </p>
            </AlertDescription>
          </Alert>

          {/* 1. Generation Parameters Configuration Form */}
          <GenerationConfigCard
            structure={structure}
            onSubmit={handleLaunchGeneration}
            isGenerating={mutation.isPending}
            error={mutation.error}
          />

          {/* 2. Generation Results & Telemetry */}
          {generationResult && (
            <>
              <GenerationSummaryCard data={generationResult} />

              {/* 3. Candidate Explorer */}
              <CandidateExplorerCard
                candidates={generationResult.candidates}
                targetSequence={generationResult.target_sequence}
              />

              {/* Downstream Workflow Navigation Bar */}
              <div className="flex flex-col sm:flex-row items-start sm:items-center justify-between gap-4 p-4 rounded-lg border border-blue-200 bg-blue-50/60">
                <div>
                  <h4 className="text-sm font-semibold text-blue-900">
                    Baseline Generation Complete ({generationResult.unique_candidates_count} Unique Candidates)
                  </h4>
                  <p className="text-xs text-blue-700 mt-0.5">
                    Candidate sequences are ready for physicochemical property prediction and candidate sequence evaluation.
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <Link
                    to="/properties"
                    state={{
                      candidates: generationResult.candidates,
                      structureId: generationResult.structure_id,
                      targetSequence: generationResult.target_sequence,
                      generationId: generationResult.generation_id,
                    }}
                  >
                    <Button className="gap-2 bg-blue-600 hover:bg-blue-700 text-white text-xs h-9 px-4">
                      <Sparkles className="h-3.5 w-3.5" />
                      Proceed to Property Prediction
                      <ArrowRight className="h-4 w-4" />
                    </Button>
                  </Link>

                  <Link
                    to="/candidates"
                    state={{
                      candidates: generationResult.candidates,
                      structureId: generationResult.structure_id,
                      targetSequence: generationResult.target_sequence,
                      generationId: generationResult.generation_id,
                    }}
                  >
                    <Button variant="outline" className="gap-1.5 text-xs h-9 px-3.5 text-blue-800 border-blue-300 hover:bg-blue-100/60">
                      <Layers className="h-3.5 w-3.5" />
                      Candidate Evaluation
                    </Button>
                  </Link>
                </div>
              </div>
            </>
          )}
        </div>
      )}
    </PageContainer>
  );
};

export default GenerationPage;