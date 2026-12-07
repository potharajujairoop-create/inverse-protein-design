import type {
  ParetoRankingResponse,
  RankingCandidateOutput,
} from '../types/ranking';
import {
  resolveProfileObjectivesConfig,
  getDirectionBadgeMeta,
  computeCohortObjectiveSummary,
  computeDynamicLeaderboardSummary,
} from '../features/ranking/paretoTransparencyUtils';

function assert(cond: boolean, msg: string) {
  if (!cond) {
    throw new Error(`ASSERTION FAILED: ${msg}`);
  }
}

function makeCandidate(
  id: string,
  front: number,
  rawObjectives: Record<string, number | null>,
  eligible: boolean = true
): RankingCandidateOutput {
  return {
    candidate_id: id,
    sequence: 'MLEGKVKWFNSEKGFG',
    sequence_sha256: `sha_${id}`,
    sequence_length: 16,
    eligibility_status: eligible ? 'eligible' : 'ineligible',
    pareto_rank: eligible ? front : null,
    pareto_status: eligible ? (front === 1 ? 'pareto_optimal' : 'dominated') : 'unranked',
    raw_objectives: rawObjectives,
    missing_objectives: [],
    exclusion_reason: eligible ? null : 'Missing score',
    occurrence_count: 1,
    is_duplicate: false,
    aggregated_candidate_ids: [id],
    occurrences: [],
    source_models: ['esmif1'],
    is_mock: false,
    provenance_details: {},
  };
}

function makeRankingResponse(profileId: string, candidates: RankingCandidateOutput[]): ParetoRankingResponse {
  return {
    ranking_run_id: 'rr_test_01',
    profile_id: profileId,
    profile_name: profileId,
    generation_id: 'gen_test',
    algorithm_version: 'deb_fast_non_dominated_sort_v1',
    status: 'completed',
    allow_mock: false,
    require_complete_provenance: true,
    staleness_status: 'current',
    is_stale: false,
    total_input_candidates: candidates.length,
    unique_sequences_count: candidates.length,
    eligible_candidates_count: candidates.filter((c) => c.eligibility_status === 'eligible').length,
    ineligible_candidates_count: candidates.filter((c) => c.eligibility_status !== 'eligible').length,
    total_fronts: 2,
    front_counts: { 1: 2, 2: 1 },
    candidates,
    warnings: [],
    ranked_at: '2026-12-06T00:00:00Z',
  };
}

function runTests() {
  let passed = 0;

  // 1. Missing rankingData returns unavailable without fabricating objectives
  const unavailMissing = resolveProfileObjectivesConfig(null, 'profile_a_biophysical');
  assert(!unavailMissing.isAvailable && unavailMissing.objectives.length === 0, 'Null rankingData must return unavailable');
  passed += 1;

  // 2. Unknown profile_id returns unavailable without fallback guessing
  const unavailUnknown = resolveProfileObjectivesConfig(makeRankingResponse('profile_xyz_custom', []));
  assert(!unavailUnknown.isAvailable && unavailUnknown.objectives.length === 0, 'Unknown profile must return unavailable');
  passed += 1;

  // 3. Profile A, B, C return exact configured objectives & directions
  const profA = resolveProfileObjectivesConfig(makeRankingResponse('profile_a_biophysical', []));
  assert(profA.isAvailable && profA.objectives.length === 2, 'Profile A has 2 objectives');
  assert(
    profA.objectives[0].name === 'solubility' &&
      profA.objectives[0].direction === 'maximize' &&
      profA.objectives[1].name === 'melting_temperature' &&
      profA.objectives[1].direction === 'maximize',
    'Profile A matches NetSolP solubility + TmProt melting_temperature (maximize)'
  );
  passed += 1;

  const profB = resolveProfileObjectivesConfig(makeRankingResponse('profile_b_structural', []));
  assert(profB.isAvailable && profB.objectives.length === 2, 'Profile B has 2 objectives');
  assert(
    profB.objectives[0].name === 'mean_plddt' && profB.objectives[1].name === 'fixed_alignment_tm_score',
    'Profile B matches mean_plddt + fixed_alignment_tm_score'
  );
  passed += 1;

  const profC = resolveProfileObjectivesConfig(makeRankingResponse('profile_c_combined', []));
  assert(profC.isAvailable && profC.objectives.length === 4, 'Profile C has all 4 objectives');
  passed += 1;

  // 4. Direction badge metadata supports both maximize and minimize
  const maxMeta = getDirectionBadgeMeta('maximize');
  const minMeta = getDirectionBadgeMeta('minimize');
  assert(maxMeta.textWithSymbol === '↑ Maximize' && minMeta.textWithSymbol === '↓ Minimize', 'Direction symbols match');
  passed += 1;

  // 5. Dynamic leaderboard summary deduplicates IDs and updates with filtered subset
  const summaryFull = computeDynamicLeaderboardSummary([
    { candidateId: 'cand_1', validationStatus: 'valid', rankingStatus: 'ranked', paretoFront: 1, isNonDominated: true },
    { candidateId: 'cand_1', validationStatus: 'valid', rankingStatus: 'ranked', paretoFront: 1, isNonDominated: true }, // duplicate ID
    { candidateId: 'cand_2', validationStatus: 'valid', rankingStatus: 'ranked', paretoFront: 1, isNonDominated: true },
    { candidateId: 'cand_3', validationStatus: 'valid', rankingStatus: 'ranked', paretoFront: 2, isNonDominated: false },
    { candidateId: 'cand_4', validationStatus: 'invalid', rankingStatus: 'ineligible', paretoFront: null, isNonDominated: false },
  ]);
  assert(summaryFull.totalUniqueCandidates === 4, 'Duplicate candidateId must only be counted once');
  assert(summaryFull.front1Count === 2, 'Front 1 count must be 2');
  assert(summaryFull.distinctFrontsCount === 2, 'Distinct fronts count must be 2');
  assert(summaryFull.passingValidationCount === 3, 'Passing validation count must be 3');
  assert(summaryFull.rankedEligibleCount === 3, 'Ranked eligible count must be 3');
  passed += 1;

  // 6. Descriptive cohort standing comparison
  const cohort = [
    makeCandidate('c1', 1, { solubility: 0.97, melting_temperature: 50.0 }),
    makeCandidate('c2', 1, { solubility: 0.71, melting_temperature: 61.4 }),
    makeCandidate('c3', 2, { solubility: 0.65, melting_temperature: 48.0 }),
    makeCandidate('c4', 1, { solubility: 0.99, melting_temperature: 99.0 }, false), // ineligible ignored
  ];
  const s1Sol = computeCohortObjectiveSummary(cohort, 'solubility', 0.97, 'maximize');
  const s1Tm = computeCohortObjectiveSummary(cohort, 'melting_temperature', 50.0, 'maximize');
  assert(s1Sol !== null && s1Sol.totalCompared === 3 && s1Sol.rankInMetric === 1 && s1Sol.isCohortBest, 'c1 is #1 of 3 in solubility');
  assert(s1Tm !== null && s1Tm.totalCompared === 3 && s1Tm.rankInMetric === 2 && !s1Tm.isCohortBest, 'c1 is #2 of 3 in Tm');
  passed += 1;

  console.log(`\n=== Pareto Transparency Tests: ${passed} Passed, 0 Failed ===`);
}

runTests();
