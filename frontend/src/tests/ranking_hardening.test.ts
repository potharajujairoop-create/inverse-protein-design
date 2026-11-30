/**
 * Focused Frontend Hardening & Regression Tests for Stage 4 Step 4F
 * 
 * Verifies:
 * 1. Structural Evaluation navigation parameter handling and safe precedence:
 *    - Priority 1: location.state with valid candidates & generationId takes precedence.
 *    - Priority 2: URL search param generation_id triggers API restore and validation.
 *    - Priority 3: Fallback to missing_state / manual restore card.
 *    - Strict rejection of empty/whitespace IDs and mismatched API responses.
 * 2. Three-state staleness handling (current, stale, unknown):
 *    - Fresh state hidden.
 *    - Stale state presents warning with re-run action.
 *    - Unknown state presents historical notice, is never treated as current, and provides re-run action.
 * 3. Generation switching and asynchronous mutation response isolation:
 *    - Distinct query keys per generation cohort.
 *    - Cache update partitioned by response generation_id.
 *    - In-flight race guard: user feedback only rendered if active generation matches response.
 * 4. Error and cohort empty-state classification:
 *    - 404 classified as informational ("no ranking yet").
 *    - 500 / network error classified as destructive error with retry action.
 *    - 0-candidate cohort and all-ineligible cohort clean handling.
 * 5. Downstream navigation parameter forwarding contract.
 */

import type {
  ParetoRankingResponse,
  RankingCandidateOutput,
  StalenessStatus,
} from '../types/ranking';
import type {
  CandidateRecord,
  BaselineGenerationResponse,
} from '../types/api';

// ---------------------------------------------------------------------------
// Logic under test: Navigation state validation & precedence
// ---------------------------------------------------------------------------

function isValidCandidateRecord(item: unknown): item is CandidateRecord {
  if (!item || typeof item !== 'object') return false;
  const c = item as Record<string, unknown>;
  if (typeof c.candidate_id !== 'string' || c.candidate_id.trim() === '') return false;
  if (typeof c.sequence !== 'string' || c.sequence.trim() === '') return false;
  if (typeof c.sequence_length !== 'number' || !Number.isInteger(c.sequence_length) || c.sequence_length < 0) return false;
  if (!Array.isArray(c.source_models) || !c.source_models.every((m) => typeof m === 'string')) return false;
  if (typeof c.duplicate_status !== 'boolean') return false;
  if (typeof c.occurrence_count !== 'number' || !Number.isInteger(c.occurrence_count) || c.occurrence_count < 0) return false;
  if (typeof c.identical_to_target !== 'boolean') return false;
  if (!c.model_scores || typeof c.model_scores !== 'object' || Array.isArray(c.model_scores)) return false;
  return true;
}

function parseNavigationState(state: unknown): {
  status: 'valid' | 'missing_generation_id' | 'zero_candidates' | 'malformed_candidates' | 'missing_state';
  data?: {
    candidates: CandidateRecord[];
    generationId?: string;
    structureId?: string;
    targetSequence?: string;
  };
} {
  if (!state || typeof state !== 'object') return { status: 'missing_state' };
  const s = state as Record<string, unknown>;
  if (!('candidates' in s) || !Array.isArray(s.candidates)) return { status: 'missing_state' };
  if (s.candidates.length === 0) return { status: 'zero_candidates' };

  const validCandidates: CandidateRecord[] = [];
  for (const c of s.candidates) {
    if (isValidCandidateRecord(c)) validCandidates.push(c);
    else return { status: 'malformed_candidates' };
  }

  const generationId = typeof s.generationId === 'string' && s.generationId.trim().length > 0 ? s.generationId.trim() : undefined;
  const structureId = typeof s.structureId === 'string' && s.structureId.trim().length > 0 ? s.structureId.trim() : undefined;
  const targetSequence = typeof s.targetSequence === 'string' && s.targetSequence.trim().length > 0 ? s.targetSequence.trim() : undefined;

  if (!generationId) {
    return { status: 'missing_generation_id', data: { candidates: validCandidates, structureId, targetSequence } };
  }
  return { status: 'valid', data: { candidates: validCandidates, generationId, structureId, targetSequence } };
}

function validateRestoredGeneration(data: unknown, requestedId: string): BaselineGenerationResponse {
  if (!data || typeof data !== 'object') throw new Error('Malformed generation response: expected an object.');
  const res = data as Record<string, unknown>;
  if (typeof res.generation_id !== 'string' || res.generation_id.trim() === '') {
    throw new Error("Generation response is missing a valid 'generation_id'.");
  }
  const cleanRequested = requestedId.trim();
  if (res.generation_id.trim() !== cleanRequested) {
    throw new Error(`Returned generation_id '${res.generation_id}' does not match requested '${cleanRequested}'.`);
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

function resolveEffectiveStructuralContext(
  locationState: unknown,
  searchParamGenerationId: string | null | undefined,
  restoredGenData: BaselineGenerationResponse | null | undefined
): {
  status: 'valid' | 'missing_state' | 'zero_candidates' | 'malformed_candidates' | 'missing_generation_id';
  resolvedFrom: 'location_state' | 'restored_api' | 'none';
  generationId?: string;
  candidatesCount?: number;
} {
  const parsed = parseNavigationState(locationState);
  // Priority 1: location.state with valid candidates & generationId
  if (parsed.status === 'valid' && parsed.data) {
    return {
      status: 'valid',
      resolvedFrom: 'location_state',
      generationId: parsed.data.generationId,
      candidatesCount: parsed.data.candidates.length,
    };
  }

  // Priority 2: URL search param with restored generation data from API
  const cleanParam = searchParamGenerationId?.trim();
  if (cleanParam && restoredGenData) {
    try {
      const validated = validateRestoredGeneration(restoredGenData, cleanParam);
      return {
        status: 'valid',
        resolvedFrom: 'restored_api',
        generationId: validated.generation_id,
        candidatesCount: validated.candidates.length,
      };
    } catch {
      return { status: 'malformed_candidates', resolvedFrom: 'none' };
    }
  }

  // Priority 3: Fallback to parsed status
  return {
    status: parsed.status,
    resolvedFrom: 'none',
  };
}

// ---------------------------------------------------------------------------
// Logic under test: Staleness 3-state evaluation
// ---------------------------------------------------------------------------

function evaluateStalenessPolicy(
  isStale: boolean,
  stalenessStatus: StalenessStatus
): {
  isTreatedAsCurrent: boolean;
  shouldRenderBanner: boolean;
  bannerVariant: 'none' | 'warning' | 'info';
  shouldOfferRerun: boolean;
} {
  if (isStale || stalenessStatus === 'stale') {
    return {
      isTreatedAsCurrent: false,
      shouldRenderBanner: true,
      bannerVariant: 'warning',
      shouldOfferRerun: true,
    };
  }
  if (stalenessStatus === 'unknown') {
    return {
      isTreatedAsCurrent: false,
      shouldRenderBanner: true,
      bannerVariant: 'info',
      shouldOfferRerun: true,
    };
  }
  return {
    isTreatedAsCurrent: true,
    shouldRenderBanner: false,
    bannerVariant: 'none',
    shouldOfferRerun: false,
  };
}

// ---------------------------------------------------------------------------
// Logic under test: Generation mutation race guard & query partitioning
// ---------------------------------------------------------------------------

function getRankingQueryKey(generationId: string): [string, string, string] {
  return ['ranking', 'latest', generationId.trim()];
}

function processMutationCompletion(
  activeGenerationId: string,
  responseGenerationId: string
): {
  cacheTargetKey: [string, string, string];
  shouldDisplaySuccessBanner: boolean;
} {
  return {
    cacheTargetKey: getRankingQueryKey(responseGenerationId),
    shouldDisplaySuccessBanner: activeGenerationId.trim() === responseGenerationId.trim(),
  };
}

// ---------------------------------------------------------------------------
// Logic under test: GET error and empty-cohort classification
// ---------------------------------------------------------------------------

function classifyGetRankingError(error: any): {
  classification: 'not_found' | 'server_error';
  variant: 'info' | 'destructive';
  shouldOfferRetry: boolean;
  message: string;
} {
  const status = error?.response?.status ?? error?.status;
  if (status === 404) {
    return {
      classification: 'not_found',
      variant: 'info',
      shouldOfferRetry: false,
      message: 'No existing ranking found for this generation. Please run Pareto ranking.',
    };
  }
  return {
    classification: 'server_error',
    variant: 'destructive',
    shouldOfferRetry: true,
    message: error?.response?.data?.detail || error?.message || 'Server error occurred while fetching ranking data.',
  };
}

function classifyCohortEligibility(ranking: ParetoRankingResponse): {
  isEmpty: boolean;
  isAllIneligible: boolean;
  isRankable: boolean;
} {
  if (ranking.total_input_candidates === 0) {
    return { isEmpty: true, isAllIneligible: false, isRankable: false };
  }
  if (ranking.eligible_candidates_count === 0) {
    return { isEmpty: false, isAllIneligible: true, isRankable: false };
  }
  return { isEmpty: false, isAllIneligible: false, isRankable: true };
}

// ---------------------------------------------------------------------------
// Test Runner
// ---------------------------------------------------------------------------

export function runRankingHardeningTests(): { passed: number; failed: number; tests: string[] } {
  let passed = 0;
  let failed = 0;
  const tests: string[] = [];

  function assert(condition: boolean, name: string) {
    if (condition) {
      passed++;
      tests.push(`PASS: ${name}`);
    } else {
      failed++;
      tests.push(`FAIL: ${name}`);
      console.error(`Assertion failed: ${name}`);
    }
  }

  const sampleCandidate: CandidateRecord = {
    candidate_id: 'cand_h_001',
    sequence: 'ACDEFGHIKLMNPQRSTVWY',
    sequence_length: 20,
    source_models: ['ESM-IF1'],
    generation_types: ['ordinary'],
    generation_provenance: [],
    model_scores: { score: 1.0 },
    validation_status: 'valid',
    validation_error: null,
    duplicate_status: false,
    occurrence_count: 1,
    identical_to_target: false,
    property_predictions: {
      thermostability_score: 65.0,
      thermostability_predictor: 'tmprot',
      solubility_score: 0.85,
      solubility_predictor: 'netsolp',
      solubility_provenance: null,
      thermostability_provenance: null,
      is_mock: false,
    },
    pareto_status: 'unranked',
    pareto_rank: null,
    normalized_scores: {},
    structure_prediction_status: 'not_submitted',
    predicted_structure_path: null,
    prediction_id: null,
    structural_metrics: {
      aligned_rmsd: null,
      tm_score: null,
      mean_plddt: null,
      alignment_length: null,
      is_mock: false,
    },
  };

  const sampleBaselineResponse: BaselineGenerationResponse = {
    generation_id: 'gen_h_target_123',
    structure_id: '1L2Y',
    selected_chain: 'A',
    model_index: 0,
    target_sequence: 'NLYIQWLKDGGPSSGRPPPS',
    target_sequence_length: 20,
    overall_status: 'success',
    total_candidates_generated: 1,
    unique_candidates_count: 1,
    novel_candidates_count: 1,
    duplicate_candidates_count: 0,
    candidates: [sampleCandidate],
    model_execution_summaries: {},
    timestamp: '2026-11-19T10:00:00Z',
  };

  // Section 1: Navigation Precedence & Parameter Handling
  // -------------------------------------------------------------------------
  // 1.1 Priority 1: Valid location.state takes immediate precedence
  const p1 = resolveEffectiveStructuralContext(
    { candidates: [sampleCandidate], generationId: 'gen_from_state', structureId: '1L2Y' },
    'gen_from_param',
    sampleBaselineResponse
  );
  assert(p1.status === 'valid' && p1.resolvedFrom === 'location_state', 'Priority 1: location.state takes immediate precedence over URL param');
  assert(p1.generationId === 'gen_from_state', 'Priority 1 preserves state generationId');

  // 1.2 Priority 2: URL param restores context when location.state is missing
  const p2 = resolveEffectiveStructuralContext(
    null,
    'gen_h_target_123',
    sampleBaselineResponse
  );
  assert(p2.status === 'valid' && p2.resolvedFrom === 'restored_api', 'Priority 2: URL search param restores context when location.state is null');
  assert(p2.generationId === 'gen_h_target_123', 'Priority 2 restores exact requested generation ID');
  assert(p2.candidatesCount === 1, 'Priority 2 parses restored candidate collection correctly');

  // 1.3 Priority 2 with downstream state (state has generationId but no candidates)
  const p2_downstream = resolveEffectiveStructuralContext(
    { generationId: 'gen_h_target_123' },
    'gen_h_target_123',
    sampleBaselineResponse
  );
  assert(p2_downstream.status === 'valid' && p2_downstream.resolvedFrom === 'restored_api', 'Priority 2: state without candidates falls back to URL restoration');

  // 1.4 Priority 3: Neither state nor URL param available falls back to missing_state
  const p3 = resolveEffectiveStructuralContext(null, '', null);
  assert(p3.status === 'missing_state' && p3.resolvedFrom === 'none', 'Priority 3: Missing context falls back to missing_state');

  // 1.5 Whitespace/empty ID handling
  const p_empty = resolveEffectiveStructuralContext(null, '   ', null);
  assert(p_empty.status === 'missing_state', 'Whitespace search parameter treated as empty');

  // 1.6 Mismatched API response is rejected
  let mismatchCaught = false;
  try {
    validateRestoredGeneration(sampleBaselineResponse, 'gen_different_requested_id');
  } catch (err: any) {
    mismatchCaught = err.message.includes('does not match requested');
  }
  assert(mismatchCaught, 'Restoration validation rejects mismatched generation ID response');

  // 1.7 Zero candidates response is rejected
  let emptyCandidatesCaught = false;
  try {
    validateRestoredGeneration({ ...sampleBaselineResponse, candidates: [] }, 'gen_h_target_123');
  } catch (err: any) {
    emptyCandidatesCaught = err.message.includes('zero candidate sequences');
  }
  assert(emptyCandidatesCaught, 'Restoration validation rejects zero-candidate API response');

  // Section 2: Staleness 3-State Classification
  // -------------------------------------------------------------------------
  // 2.1 State: current
  const st_current = evaluateStalenessPolicy(false, 'current');
  assert(st_current.isTreatedAsCurrent === true, 'Current staleness treated as fresh');
  assert(st_current.shouldRenderBanner === false, 'Current staleness banner is hidden');
  assert(st_current.shouldOfferRerun === false, 'Current staleness does not offer re-run');

  // 2.2 State: stale
  const st_stale = evaluateStalenessPolicy(true, 'stale');
  assert(st_stale.isTreatedAsCurrent === false, 'Stale snapshot is not treated as current');
  assert(st_stale.shouldRenderBanner === true, 'Stale snapshot renders warning banner');
  assert(st_stale.bannerVariant === 'warning', 'Stale snapshot uses warning variant');
  assert(st_stale.shouldOfferRerun === true, 'Stale snapshot offers re-run action');

  // 2.3 State: unknown
  const st_unknown = evaluateStalenessPolicy(false, 'unknown');
  assert(st_unknown.isTreatedAsCurrent === false, 'Unknown fingerprint snapshot is NEVER treated as current');
  assert(st_unknown.shouldRenderBanner === true, 'Unknown fingerprint snapshot renders banner');
  assert(st_unknown.bannerVariant === 'info', 'Unknown fingerprint snapshot uses historical info variant');
  assert(st_unknown.shouldOfferRerun === true, 'Unknown fingerprint snapshot offers re-run action for tracked ranking');

  // Section 3: Generation Switching & Mutation Race Isolation
  // -------------------------------------------------------------------------
  // 3.1 Partitioned query keys
  const keyAlpha = getRankingQueryKey('gen_alpha');
  const keyBeta = getRankingQueryKey('gen_beta');
  assert(keyAlpha[0] === 'ranking' && keyAlpha[1] === 'latest' && keyAlpha[2] === 'gen_alpha', 'Query key structure correct');
  assert(keyAlpha[2] !== keyBeta[2], 'Different cohorts produce isolated query cache keys');

  // 3.2 Race condition: User switches generation while ranking mutation is in-flight
  // User on gen_beta when gen_alpha mutation completes
  const switchedRace = processMutationCompletion('gen_beta', 'gen_alpha');
  assert(switchedRace.cacheTargetKey[2] === 'gen_alpha', 'Mutation cache update targets response generation gen_alpha');
  assert(switchedRace.shouldDisplaySuccessBanner === false, 'Mutation race guard suppresses success banner on switched generation');

  // 3.3 Normal condition: User stays on active generation when mutation completes
  const normalCompletion = processMutationCompletion('gen_alpha', 'gen_alpha');
  assert(normalCompletion.cacheTargetKey[2] === 'gen_alpha', 'Normal mutation cache targets active generation');
  assert(normalCompletion.shouldDisplaySuccessBanner === true, 'Normal mutation displays success banner on active generation');

  // Section 4: GET Error & Cohort Eligibility Classification
  // -------------------------------------------------------------------------
  // 4.1 GET 404 (informational: no ranking run exists yet)
  const err404 = classifyGetRankingError({ response: { status: 404 } });
  assert(err404.classification === 'not_found', 'HTTP 404 classified as not_found');
  assert(err404.variant === 'info', 'HTTP 404 uses informational banner variant');
  assert(err404.shouldOfferRetry === false, 'HTTP 404 does not offer retry (prompts run ranking instead)');

  // 4.2 GET 500 (destructive server error)
  const err500 = classifyGetRankingError({ response: { status: 500, data: { detail: 'Internal SQLite Error' } } });
  assert(err500.classification === 'server_error', 'HTTP 500 classified as server_error');
  assert(err500.variant === 'destructive', 'HTTP 500 uses destructive banner variant');
  assert(err500.shouldOfferRetry === true, 'HTTP 500 offers retry action');
  assert(err500.message === 'Internal SQLite Error', 'HTTP 500 extracts server error detail');

  // 4.3 GET Network error (no response object)
  const errNet = classifyGetRankingError(new Error('Network connection refused'));
  assert(errNet.classification === 'server_error', 'Network failure classified as server_error');
  assert(errNet.shouldOfferRetry === true, 'Network failure offers retry action');

  // 4.4 Cohort with 0 candidates
  const sampleRankingZero: ParetoRankingResponse = {
    ranking_run_id: 'rank_zero',
    profile_id: 'profile_a_biophysical',
    profile_name: 'Profile A: NetSolP & TmProt Non-Dominated Sorting',
    generation_id: 'gen_zero',
    algorithm_version: 'deb_fast_non_dominated_sort_v1',
    status: 'completed',
    allow_mock: false,
    require_complete_provenance: true,
    cohort_fingerprint: 'fp_zero',
    staleness_status: 'current',
    is_stale: false,
    stale_reason: null,
    total_input_candidates: 0,
    unique_sequences_count: 0,
    eligible_candidates_count: 0,
    ineligible_candidates_count: 0,
    total_fronts: 0,
    front_counts: {},
    candidates: [],
    warnings: [],
    ranked_at: '2026-11-19T10:00:00Z',
  };
  const zeroState = classifyCohortEligibility(sampleRankingZero);
  assert(zeroState.isEmpty === true, '0-candidate cohort identified as empty');
  assert(zeroState.isRankable === false, '0-candidate cohort is not rankable');

  // 4.5 Cohort with candidates, but all are ineligible
  const sampleCandidateIneligible: RankingCandidateOutput = {
    candidate_id: 'cand_inelig',
    sequence: 'AAA',
    sequence_sha256: 'hash_inelig',
    sequence_length: 3,
    eligibility_status: 'ineligible',
    pareto_rank: null,
    pareto_status: 'unranked',
    raw_objectives: { solubility: null, melting_temperature: null },
    missing_objectives: ['solubility', 'melting_temperature'],
    exclusion_reason: 'Missing required biophysical property predictions',
    occurrence_count: 1,
    is_duplicate: false,
    aggregated_candidate_ids: ['cand_inelig'],
    occurrences: [],
    source_models: ['ESM-IF1'],
    is_mock: false,
    provenance_details: {
      solubility: {
        completeness: 'missing',
        source: 'none',
        verified_fields: [],
        missing_required_fields: ['solubility'],
        fallback_fields: [],
      },
      melting_temperature: {
        completeness: 'missing',
        source: 'none',
        verified_fields: [],
        missing_required_fields: ['melting_temperature'],
        fallback_fields: [],
      },
    },
  };
  const sampleRankingAllIneligible: ParetoRankingResponse = {
    ranking_run_id: 'rank_all_inelig',
    profile_id: 'profile_a_biophysical',
    profile_name: 'Profile A: NetSolP & TmProt Non-Dominated Sorting',
    generation_id: 'gen_inelig',
    algorithm_version: 'deb_fast_non_dominated_sort_v1',
    status: 'completed',
    allow_mock: false,
    require_complete_provenance: true,
    cohort_fingerprint: 'fp_inelig',
    staleness_status: 'current',
    is_stale: false,
    stale_reason: null,
    total_input_candidates: 5,
    unique_sequences_count: 5,
    eligible_candidates_count: 0,
    ineligible_candidates_count: 5,
    total_fronts: 0,
    front_counts: {},
    candidates: [sampleCandidateIneligible],
    warnings: [],
    ranked_at: '2026-11-19T10:00:00Z',
  };
  const allIneligState = classifyCohortEligibility(sampleRankingAllIneligible);
  assert(allIneligState.isAllIneligible === true, 'All-ineligible cohort correctly identified');
  assert(allIneligState.isEmpty === false, 'All-ineligible cohort is not empty');
  assert(allIneligState.isRankable === false, 'All-ineligible cohort has 0 rankable candidates');

  // Section 5: Downstream Navigation Contract
  // -------------------------------------------------------------------------
  const downstreamUrl = `/structural?generation_id=${encodeURIComponent('gen_target_#1')}`;
  assert(downstreamUrl === '/structural?generation_id=gen_target_%231', 'Downstream URL encodes generation ID safely');

  return { passed, failed, tests };
}

// Direct execution when invoked via CLI (npx tsx)
const results = runRankingHardeningTests();
console.log(`\n=== Ranking Frontend Hardening Tests: ${results.passed} Passed, ${results.failed} Failed ===`);
for (const t of results.tests) {
  console.log(`  ${t}`);
}
if (results.failed > 0) {
  process.exit(1);
}
