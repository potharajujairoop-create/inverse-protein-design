/**
 * ProteoNova - Inverse Protein Design Platform
 * Authoritative Typed API Client Services for Multi-Objective Pareto Candidate Ranking
 * Reconciled against backend/api/ranking.py
 */

import apiClient from '@/lib/apiClient';
import type {
  RankingCohortRequest,
  ParetoRankingResponse,
} from '@/types/ranking';
import { buildLatestRankingUrl } from '@/config/rankingProfiles';

/**
 * Execute Profile A multi-objective Pareto ranking across candidates in a generation run and persist results.
 * Route: POST /api/ranking/cohort
 * Body: RankingCohortRequest
 */
export async function createRankingRun(
  request: RankingCohortRequest
): Promise<ParetoRankingResponse> {
  const response = await apiClient.post<ParetoRankingResponse>(
    '/api/ranking/cohort',
    {
      generation_id: request.generation_id,
      profile_id: request.profile_id ?? 'profile_a_biophysical',
      allow_mock: request.allow_mock ?? false,
      require_complete_provenance: request.require_complete_provenance ?? true,
    }
  );
  return response.data;
}

/**
 * Retrieve the latest immutable Pareto ranking run for a generation run cohort.
 * Route: GET /api/ranking/{generation_id}
 * Strictly read-only; evaluates cohort staleness without mutation.
 * Optional profileId parameter filters by exact profile without cross-profile leakage.
 */
export async function getLatestRanking(
  generationId: string,
  profileId?: string
): Promise<ParetoRankingResponse> {
  const url = buildLatestRankingUrl(generationId, profileId);
  const response = await apiClient.get<ParetoRankingResponse>(url);
  return response.data;
}

/**
 * Retrieve a specific immutable historical Pareto ranking execution run by its unique ID.
 * Route: GET /api/ranking/runs/{ranking_run_id}
 */
export async function getRankingRun(
  rankingRunId: string
): Promise<ParetoRankingResponse> {
  const response = await apiClient.get<ParetoRankingResponse>(
    `/api/ranking/runs/${encodeURIComponent(rankingRunId)}`
  );
  return response.data;
}

export { buildLatestRankingUrl };
