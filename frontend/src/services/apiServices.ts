/**
 * ProteoNova - Inverse Protein Design Platform
 * Authoritative Typed API Client Services
 * Fully reconciled against 26 operational FastAPI backend endpoints
 */

import apiClient from '@/lib/apiClient';
import type {
  HealthCheckResponse,
  StructureUploadResponse,
  ChainDiscoveryResponse,
  StructureProcessRequest,
  ProcessedStructureResponse,
  BaselineGenerationRequest,
  BaselineGenerationResponse,
  SingleSequenceEvaluationRequest,
  BatchEvaluationRequest,
  CompositionStatisticsRequest,
  CompositionStatisticsResponse,
  CandidateSequenceEvaluation,
  SequenceEvaluationBatchResult,
  SingleSecondaryStructureRequest,
  BatchSecondaryStructureRequest,
  CandidateSecondaryStructurePrediction,
  BatchSecondaryStructurePrediction,
  S4PredStatusResponse,
  GenerationStructuralEvaluationResponse,
  CandidateStructuralEvaluationItem,
  ColabExportResponse,
  ColabImportResponse,
  ColabPredictionStatusResponse,
  BatchPropertyPredictionResponse,
  TmProtExportResponse,
} from '@/types/api';

// ============================================================================
// 1. Structure Intake & Preprocessing Services (/api/structure)
// ============================================================================

/**
 * Upload and parse a target PDB protein structure file.
 * Route: POST /api/structure/upload
 * Payload: multipart/form-data with field name 'file'
 */
export async function uploadStructure(file: File): Promise<StructureUploadResponse> {
  const formData = new FormData();
  formData.append('file', file);

  const response = await apiClient.post<StructureUploadResponse>(
    '/api/structure/upload',
    formData
  );
  return response.data;
}

/**
 * Discover available chains and structural metrics in an uploaded structure.
 * Route: GET /api/structure/{structure_id}/chains
 */
export async function getStructureChains(structureId: string): Promise<ChainDiscoveryResponse> {
  const response = await apiClient.get<ChainDiscoveryResponse>(
    `/api/structure/${encodeURIComponent(structureId)}/chains`
  );
  return response.data;
}

/**
 * Execute full input preprocessing pipeline on a selected chain.
 * Route: POST /api/structure/{structure_id}/process
 * Body: StructureProcessRequest (optional, defaults to empty body)
 */
export async function processStructure(
  structureId: string,
  request?: StructureProcessRequest
): Promise<ProcessedStructureResponse> {
  const response = await apiClient.post<ProcessedStructureResponse>(
    `/api/structure/${encodeURIComponent(structureId)}/process`,
    request || {}
  );
  return response.data;
}

/**
 * Retrieve cached preprocessed structure payload for an uploaded structure.
 * Route: GET /api/structure/{structure_id}/processed
 */
export async function getProcessedStructure(structureId: string): Promise<ProcessedStructureResponse> {
  const response = await apiClient.get<ProcessedStructureResponse>(
    `/api/structure/${encodeURIComponent(structureId)}/processed`
  );
  return response.data;
}

// ============================================================================
// 2. Baseline Sequence Generation Services (/api/generation)
// ============================================================================

/**
 * Execute multi-model baseline sequence generation (ProteinSolver, ProteinMPNN, ESM-IF1).
 * Route: POST /api/generation/baseline
 */
export async function generateBaseline(
  request: BaselineGenerationRequest
): Promise<BaselineGenerationResponse> {
  const response = await apiClient.post<BaselineGenerationResponse>(
    '/api/generation/baseline',
    request
  );
  return response.data;
}

export interface GenerationTelemetrySummary {
  total_generations: number;
  total_candidates: number;
  total_structure_predictions: number;
  total_structural_evaluations: number;
  total_ranking_runs: number;
  active_generation?: {
    generation_id: string;
    target: string;
    status: string;
    total_candidates: number;
    predicted_structures_count: number;
    structural_evaluations_count: number;
    latest_ranking_profile?: string;
    latest_ranking_status?: string;
    total_fronts?: number;
    eligible_candidates?: number;
    created_at?: string;
  };
  recent_generations: Array<{
    generation_id: string;
    target: string;
    status: string;
    total_candidates: number;
    predicted_structures_count: number;
    structural_evaluations_count: number;
    latest_ranking_profile?: string;
    latest_ranking_status?: string;
    total_fronts?: number;
    eligible_candidates?: number;
    created_at?: string;
  }>;
}

/**
 * Retrieve platform-wide telemetry summary.
 * Route: GET /api/generation/telemetry/summary
 */
export async function getTelemetrySummary(): Promise<GenerationTelemetrySummary> {
  const response = await apiClient.get<GenerationTelemetrySummary>(
    '/api/generation/telemetry/summary'
  );
  return response.data;
}

/**
 * Retrieve previously generated candidate collection by generation ID.
 * Route: GET /api/generation/{generation_id}
 */
export async function getGeneration(generationId: string): Promise<BaselineGenerationResponse> {
  const response = await apiClient.get<BaselineGenerationResponse>(
    `/api/generation/${encodeURIComponent(generationId)}`
  );
  return response.data;
}

// ============================================================================
// 3. Sequence Evaluation & Validation Services (/api/evaluation)
// ============================================================================

/**
 * Evaluate an individual candidate sequence against reference and compute biophysical properties.
 * Route: POST /api/evaluation/sequence
 */
export async function evaluateSequence(
  request: SingleSequenceEvaluationRequest
): Promise<CandidateSequenceEvaluation> {
  const response = await apiClient.post<CandidateSequenceEvaluation>(
    '/api/evaluation/sequence',
    request
  );
  return response.data;
}

/**
 * Evaluate a collection of candidate sequences or records.
 * Route: POST /api/evaluation/batch
 */
export async function evaluateBatch(
  request: BatchEvaluationRequest
): Promise<SequenceEvaluationBatchResult> {
  const response = await apiClient.post<SequenceEvaluationBatchResult>(
    '/api/evaluation/batch',
    request
  );
  return response.data;
}

/**
 * Retrieve collection-wide composition statistics and positional frequencies.
 * Route: POST /api/evaluation/composition
 */
export async function getCompositionStatistics(
  request: CompositionStatisticsRequest
): Promise<CompositionStatisticsResponse> {
  const response = await apiClient.post<CompositionStatisticsResponse>(
    '/api/evaluation/composition',
    request
  );
  return response.data;
}

/**
 * Retrieve evaluation results for a generation run by batch ID.
 * Route: GET /api/evaluation/runs/{batch_id}
 */
export async function getEvaluationRun(batchId: string): Promise<SequenceEvaluationBatchResult> {
  const response = await apiClient.get<SequenceEvaluationBatchResult>(
    `/api/evaluation/runs/${encodeURIComponent(batchId)}`
  );
  return response.data;
}

/**
 * Retrieve an individual candidate evaluation record by evaluation ID.
 * Route: GET /api/evaluation/evaluations/{evaluation_id}
 */
export async function getSequenceEvaluation(
  evaluationId: string
): Promise<CandidateSequenceEvaluation> {
  const response = await apiClient.get<CandidateSequenceEvaluation>(
    `/api/evaluation/evaluations/${encodeURIComponent(evaluationId)}`
  );
  return response.data;
}

// ============================================================================
// 4. Secondary Structure Prediction Services (/api/evaluation/secondary-structure)
// ============================================================================

/**
 * Predict 3-state secondary structure for an individual sequence using S4PRED.
 * Route: POST /api/evaluation/secondary-structure/sequence
 */
export async function predictSecondaryStructure(
  request: SingleSecondaryStructureRequest
): Promise<CandidateSecondaryStructurePrediction> {
  const response = await apiClient.post<CandidateSecondaryStructurePrediction>(
    '/api/evaluation/secondary-structure/sequence',
    request
  );
  return response.data;
}

/**
 * Predict 3-state secondary structure for a batch of candidates using S4PRED.
 * Route: POST /api/evaluation/secondary-structure/batch
 */
export async function predictSecondaryStructureBatch(
  request: BatchSecondaryStructureRequest
): Promise<BatchSecondaryStructurePrediction> {
  const response = await apiClient.post<BatchSecondaryStructurePrediction>(
    '/api/evaluation/secondary-structure/batch',
    request
  );
  return response.data;
}

/**
 * Retrieve S4PRED model availability, device, and checkpoint status.
 * Route: GET /api/evaluation/secondary-structure/status
 */
export async function getSecondaryStructureStatus(): Promise<S4PredStatusResponse> {
  const response = await apiClient.get<S4PredStatusResponse>(
    '/api/evaluation/secondary-structure/status'
  );
  return response.data;
}

// ============================================================================
// 5. Candidate 3D Structural Evaluation Services (/api/evaluation/structural)
// ============================================================================

/**
 * Evaluate all eligible predicted candidate structures in a generation against target backbone.
 * Route: POST /api/evaluation/structural/generation/{generation_id}
 */
export async function evaluateGenerationStructure(
  generationId: string,
  allowMock: boolean = false
): Promise<GenerationStructuralEvaluationResponse> {
  const response = await apiClient.post<GenerationStructuralEvaluationResponse>(
    `/api/evaluation/structural/generation/${encodeURIComponent(generationId)}`,
    null,
    {
      params: { allow_mock: allowMock },
    }
  );
  return response.data;
}

/**
 * Retrieve persisted structural evaluation results for all candidates in a generation run.
 * Route: GET /api/evaluation/structural/generation/{generation_id}
 */
export async function getGenerationStructuralEvaluation(
  generationId: string
): Promise<GenerationStructuralEvaluationResponse> {
  const response = await apiClient.get<GenerationStructuralEvaluationResponse>(
    `/api/evaluation/structural/generation/${encodeURIComponent(generationId)}`
  );
  return response.data;
}

/**
 * Retrieve stored structural evaluation metrics for an individual candidate.
 * Route: GET /api/evaluation/structural/candidate/{candidate_id}
 */
export async function getCandidateStructuralEvaluation(
  candidateId: string
): Promise<CandidateStructuralEvaluationItem> {
  const response = await apiClient.get<CandidateStructuralEvaluationItem>(
    `/api/evaluation/structural/candidate/${encodeURIComponent(candidateId)}`
  );
  return response.data;
}

// ============================================================================
// 6. Google Colab ESMFold Bridge Services (/api/generation/{generation_id}/*)
// ============================================================================

/**
 * Export candidate sequences and manifest bundle for Google Colab ESMFold prediction.
 * Route: POST /api/generation/{generation_id}/export/colab
 */
export async function exportGenerationForColab(
  generationId: string
): Promise<ColabExportResponse> {
  const response = await apiClient.post<ColabExportResponse>(
    `/api/generation/${encodeURIComponent(generationId)}/export/colab`
  );
  return response.data;
}

/**
 * Download exported ZIP archive prepared for Google Colab ESMFold prediction.
 * Route: GET /api/generation/{generation_id}/export/colab/download
 * Returns binary Blob without automatically triggering side-effect downloads.
 */
export async function downloadGenerationColabBundle(generationId: string): Promise<Blob> {
  const response = await apiClient.get<Blob>(
    `/api/generation/${encodeURIComponent(generationId)}/export/colab/download`,
    {
      responseType: 'blob',
    }
  );
  return response.data;
}

/**
 * Import ESMFold predicted 3D structures from Google Colab results archive.
 * Route: POST /api/generation/{generation_id}/import/colab
 * Payload: multipart/form-data with field name 'file'
 */
export async function importColabResults(
  generationId: string,
  file: File
): Promise<ColabImportResponse> {
  const formData = new FormData();
  formData.append('file', file);

  const response = await apiClient.post<ColabImportResponse>(
    `/api/generation/${encodeURIComponent(generationId)}/import/colab`,
    formData
  );
  return response.data;
}

/**
 * Retrieve candidate structure prediction and import status for a generation job.
 * Route: GET /api/generation/{generation_id}/import/colab/status
 */
export async function getColabPredictionStatus(
  generationId: string
): Promise<ColabPredictionStatusResponse> {
  const response = await apiClient.get<ColabPredictionStatusResponse>(
    `/api/generation/${encodeURIComponent(generationId)}/import/colab/status`
  );
  return response.data;
}

// ============================================================================
// 7. Property Prediction Services (/api/property/{generation_id}/*)
// ============================================================================

/**
 * Execute NetSolP aqueous solubility prediction on all candidate sequences in a generation run.
 * Route: POST /api/property/{generation_id}/solubility
 */
export async function predictSolubility(
  generationId: string
): Promise<BatchPropertyPredictionResponse> {
  const response = await apiClient.post<BatchPropertyPredictionResponse>(
    `/api/property/${encodeURIComponent(generationId)}/solubility`
  );
  return response.data;
}

/**
 * Export candidate sequences and manifest for remote TmProt thermostability prediction in Colab.
 * Route: POST /api/property/{generation_id}/thermostability/export
 */
export async function exportThermostabilityForColab(
  generationId: string
): Promise<TmProtExportResponse> {
  const response = await apiClient.post<TmProtExportResponse>(
    `/api/property/${encodeURIComponent(generationId)}/thermostability/export`
  );
  return response.data;
}

/**
 * Download TmProt batch export ZIP bundle containing candidates.fasta and manifest.json.
 * Route: GET /api/property/{generation_id}/thermostability/export/download
 * Returns binary Blob without automatically triggering side-effect downloads.
 */
export async function downloadThermostabilityBundle(generationId: string): Promise<Blob> {
  const response = await apiClient.get<Blob>(
    `/api/property/${encodeURIComponent(generationId)}/thermostability/export/download`,
    {
      responseType: 'blob',
    }
  );
  return response.data;
}

/**
 * Import remote TmProt thermostability predictions from ZIP archive or JSON payload.
 * Route: POST /api/property/{generation_id}/thermostability/import
 * Accepts either multipart/form-data (FormData) or application/json (Record<string, unknown>).
 */
export async function importThermostabilityResults(
  generationId: string,
  input: FormData | Record<string, unknown>
): Promise<BatchPropertyPredictionResponse> {
  const response = await apiClient.post<BatchPropertyPredictionResponse>(
    `/api/property/${encodeURIComponent(generationId)}/thermostability/import`,
    input
  );
  return response.data;
}

/**
 * Retrieve consolidated property evaluation status (solubility and thermostability) for a generation.
 * Route: GET /api/property/{generation_id}/status
 */
export async function getPropertyPredictionStatus(
  generationId: string
): Promise<BatchPropertyPredictionResponse> {
  const response = await apiClient.get<BatchPropertyPredictionResponse>(
    `/api/property/${encodeURIComponent(generationId)}/status`
  );
  return response.data;
}

// ============================================================================
// 8. System & Health Check Service (/health)
// ============================================================================

/**
 * Query service availability and version information.
 * Route: GET /health
 */
export async function getHealth(): Promise<HealthCheckResponse> {
  const response = await apiClient.get<HealthCheckResponse>('/health');
  return response.data;
}

// ============================================================================
// 9. Multi-Objective Candidate Pareto Ranking Services (/api/ranking/*)
// ============================================================================

export * from './rankingService';

