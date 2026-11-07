# Phase 4A.4 — DGIF Staging Manifest & Approval Gate

Generated at: 2026-11-07T16:27:30+05:30

## 1. Summary of Scope
- **Target Commit Branch:** `feature/esmif1-adapter`
- **Expected Starting HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`
- **Total Local Changes:** 107 files (3 tracked modified, 104 untracked)
- **Approved for DGIF Commit:** 70 files (~2.77 MB)
- **Excluded / Preserved:** 37 files (~285 KB)
- **Large Checkpoints Excluded:** 3 files (>1.70 GB ignored via `.gitignore`)

---

## 2. Approved Files for Commit (70 Files)

### Category A: DGIF Core Implementation (15 Files | 211.5 KB)
1. `dgif_guided_generation/__init__.py` (Modified tracked file, package root exports)
2. `dgif_guided_generation/config.py` (Pydantic guidance configuration & checkpoint metadata)
3. `dgif_guided_generation/exceptions.py` (DGIF domain exception hierarchy)
4. `dgif_guided_generation/models.py` (Provenance & generation data models)
5. `dgif_guided_generation/objective_contracts.py` (Scientific objective contracts & validation)
6. `dgif_guided_generation/representation_extractor.py` (ESM-IF1 representation & cache extractor)
7. `dgif_guided_generation/guidance_session.py` (Multi-step guidance session orchestrator)
8. `dgif_guided_generation/kv_cache_perturber.py` (Autograd self-attention KV perturbation engine)
9. `dgif_guided_generation/guidance_objective.py` (Dual-property guidance evaluator with KL)
10. `dgif_guided_generation/guided_generator.py` (DGIFGuidedGenerator core autoregressive sampler)
11. `dgif_guided_generation/property_predictors/__init__.py` (Modified tracked file, predictor exports)
12. `dgif_guided_generation/property_predictors/base.py` (BasePropertyDiscriminator contract)
13. `dgif_guided_generation/property_predictors/mock.py` (Test-double mock discriminator with is_mock=True)
14. `dgif_guided_generation/property_predictors/solubility.py` (Real Khurana solubility MLP discriminator)
15. `dgif_guided_generation/property_predictors/thermostability.py` (Real Megascale stability MLP discriminator)

### Category B: DGIF Test Suite (13 Files | 186.3 KB)
16. `tests/dgif_guided_generation/__init__.py`
17. `tests/dgif_guided_generation/test_checkpoint_contracts.py` (File, size, SHA-256 integrity tests)
18. `tests/dgif_guided_generation/test_config.py` (Pydantic validation, bounds, invariants)
19. `tests/dgif_guided_generation/test_guidance_objective.py` (Loss formulations, KL regularization)
20. `tests/dgif_guided_generation/test_guidance_session.py` (Lifecycle, cache protection, execution policy)
21. `tests/dgif_guided_generation/test_guided_generator.py` (Dual-cache generator, canonical masking)
22. `tests/dgif_guided_generation/test_kv_cache_perturber.py` (Autograd KV perturbation, cross-attention invariance)
23. `tests/dgif_guided_generation/test_mock_discriminators.py` (Test double behavior and mock safety flags)
24. `tests/dgif_guided_generation/test_objective_contracts.py` (Mathematical contracts for guidance)
25. `tests/dgif_guided_generation/test_provenance.py` (Audit trail & provenance completeness)
26. `tests/dgif_guided_generation/test_real_checkpoints.py` (Physical checkpoint strict loading & metadata)
27. `tests/dgif_guided_generation/test_real_guided_generation.py` (Real 4-mode inference on 1L2Y, parameter immutability)
28. `tests/dgif_guided_generation/test_representation_extractor.py` (Encoder & decoder hidden extraction)

### Category C: DGIF Audit & Integration Scripts (2 Files | 44.6 KB)
29. `scripts/audit_guided_sampling_influence.py` (Stand-alone audit script capturing per-position logits/probs)
30. `scripts/run_phase_4a_2c_3_2_4_integration.py` (Real checkpoint guided generation runner)

### Category D: DGIF Results & Audit Evidence (3 Files | 1,983.0 KB)
31. `results/dgif_real_integration_results.json` (Phase 4A.2C.3.2.4 multi-mode generation results, 10.5 KB)
32. `results/dgif_guided_sampling_audit.json` (Phase 4A.2C.3.2.4.1 per-position mathematical telemetry, 2.02 MB)
33. `results/dgif_phase_4a_3_verification.json` (Phase 4A.3 independent 4-mode re-verification results, 512 B)

### Category E: DGIF Phase Documentation (36 Files | 336.7 KB)
34. `docs/PHASE_4A_2B_1_ACTIVITY_LOG.md`
35. `docs/PHASE_4A_2B_1_KV_CACHE_SHAPE_AND_AUTOGRAD_AUDIT.md`
36. `docs/PHASE_4A_2B_2_ACTIVITY_LOG.md`
37. `docs/PHASE_4A_2B_2_AUTOGRAD_RECONCILIATION.md`
38. `docs/PHASE_4A_2C_1_ACTIVITY_LOG.md`
39. `docs/PHASE_4A_2C_1_KV_CACHE_PERTURBATION.md`
40. `docs/PHASE_4A_2C_2_1_ACTIVITY_LOG.md`
41. `docs/PHASE_4A_2C_2_1_READ_ONLY_AUDIT.md`
42. `docs/PHASE_4A_2C_2_ACTIVITY_LOG.md`
43. `docs/PHASE_4A_2C_2_GUIDANCE_OBJECTIVE.md`
44. `docs/PHASE_4A_2C_3_1_1_ACTIVITY_LOG.md`
45. `docs/PHASE_4A_2C_3_1_1_TOKEN_SAMPLING_AUDIT.md`
46. `docs/PHASE_4A_2C_3_1_ACTIVITY_LOG.md`
47. `docs/PHASE_4A_2C_3_1_GENERATION_ARCHITECTURE_AUDIT.md`
48. `docs/PHASE_4A_2C_3_2_0_1_ACTIVITY_LOG.md`
49. `docs/PHASE_4A_2C_3_2_0_1_CACHE_SYNCHRONIZATION_AUDIT.md`
50. `docs/PHASE_4A_2C_3_2_0_ACTIVITY_LOG.md`
51. `docs/PHASE_4A_2C_3_2_0_GENERATOR_IMPLEMENTATION_PLAN.md`
52. `docs/PHASE_4A_2C_3_2_1_1_ACTIVITY_LOG.md`
53. `docs/PHASE_4A_2C_3_2_1_1_IMPLEMENTATION_AUDIT.md`
54. `docs/PHASE_4A_2C_3_2_1_2_1_EVIDENCE_RECONCILIATION.md`
55. `docs/PHASE_4A_2C_3_2_1_2_ACTIVITY_LOG.md`
56. `docs/PHASE_4A_2C_3_2_1_2_PARTIAL_SEQUENCE_SAFETY.md`
57. `docs/PHASE_4A_2C_3_2_1_ACTIVITY_LOG.md`
58. `docs/PHASE_4A_2C_3_2_1_GENERATOR_CORE.md`
59. `docs/PHASE_4A_2C_3_2_2_ACTIVITY_LOG.md`
60. `docs/PHASE_4A_2C_3_2_2_CHECKPOINT_INTEGRATION.md`
61. `docs/PHASE_4A_2C_3_2_3_ACTIVITY_LOG.md`
62. `docs/PHASE_4A_2C_3_2_3_REFERENCE_ARCHITECTURE_ALIGNMENT.md`
63. `docs/PHASE_4A_2C_3_2_4_1_ACTIVITY_LOG.md`
64. `docs/PHASE_4A_2C_3_2_4_1_GUIDED_SAMPLING_INFLUENCE_AUDIT.md`
65. `docs/PHASE_4A_2C_3_2_4_ACTIVITY_LOG.md`
66. `docs/PHASE_4A_2C_3_2_4_REAL_DGIF_GENERATION_INTEGRATION.md`
67. `docs/PHASE_4A_3_ACTIVITY_LOG.md`
68. `docs/PHASE_4A_3_DGIF_FINAL_VERIFICATION.md`
69. `docs/PHASE_4A_4_INITIAL_GIT_STATE.md`
70. `docs/PHASE_4A_4_STAGING_MANIFEST.md`

---

## 3. Deliberately Excluded and Preserved Files (37 Files)

These files are pre-existing uncommitted work or belong to separate modules (Phase 3D Orchestration, Sequence Generation Common Adapters, or earlier diagnostic scripts). They will remain untouched in the local workspace:

| Path | Category | Reason for Exclusion |
| :--- | :--- | :--- |
| `sequence_generation/common/__init__.py` | Shared Component | Belongs to Phase 3D adapter wrapper layer; contains imports for ProteinMPNN/ProteinSolver wrappers. |
| `sequence_generation/common/adapter_types.py` | Shared Component | Part of Phase 3D common adapter typing; unrelated to core DGIF. |
| `sequence_generation/common/base_adapter.py` | Shared Component | Part of Phase 3D common adapter interface; unrelated to core DGIF. |
| `sequence_generation/common/capabilities.py` | Shared Component | Part of Phase 3D model capabilities; unrelated to core DGIF. |
| `sequence_generation/common/exceptions.py` | Shared Component | Part of Phase 3D adapter exceptions; unrelated to core DGIF. |
| `sequence_generation/common/wrappers/__init__.py` | Shared Component | Part of Phase 3D adapter wrappers. |
| `sequence_generation/common/wrappers/esmif1_wrapper.py` | Shared Component | Part of Phase 3D adapter wrappers. |
| `sequence_generation/common/wrappers/proteinmpnn_wrapper.py` | Shared Component | Part of Phase 3D adapter wrappers. |
| `sequence_generation/common/wrappers/proteinsolver_wrapper.py` | Shared Component | Part of Phase 3D adapter wrappers. |
| `tests/sequence_generation/common/*` (5 files) | Tests | Tests for Phase 3D common adapter layer. |
| `orchestration/*` (6 files) | Orchestration | Part of Phase 3D multi-model pipeline orchestrator and candidate aggregator. |
| `tests/orchestration/*` (11 files) | Tests | Tests for Phase 3D pipeline orchestrator. |
| `docs/PHASE_3D_*.md` (4 files) | Documentation | Architecture audits and implementation reports for Phase 3D Orchestrator. |
| `scripts/download_esmif1_checkpoint.py` | Scripts | Early ESM-IF1 setup script (pre-DGIF). |
| `scripts/validate_esmif1_cpu_inference.py` | Scripts | Early ESM-IF1 validation script (pre-DGIF). |

---

## 4. Large Checkpoint Binary Exclusions

The following physical neural checkpoint files are strictly excluded from Git staging via `.gitignore`:
1. `sequence_generation/esmif1/checkpoints/esm_if1_gvp4_t16_142M_UR50.pt` (1,700,450,121 B)
2. `dgif_guided_generation/checkpoints/classifier_head_solubility_epoch_last.pt` (1,056,223 B)
3. `dgif_guided_generation/checkpoints/classifier_head_stability_epoch_last.pt` (1,054,175 B)

---

## 5. Explicit Authorization Record

- **Approval Timestamp:** 2026-11-07T18:23:18+05:30
- **User Authorization:** Approved the exact 70-file staging manifest documented above.
- **Mandated Scope:** Stage and commit only the 70 approved files. Preserve all 37 excluded files. Push only to `origin/feature/esmif1-adapter`.
- **Target Commit Message:** `feat: integrate DGIF-guided protein sequence generation`

