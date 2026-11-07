# Phase 4A.2C.3.2.4.1 — Activity Log

## Guided Sampling Influence and Generation Evidence Audit

**Workspace:** `D:\IPDP-2`
**Branch:** `feature/esmif1-adapter`
**HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`
**Audit Type:** Strict Read-Only Technical Audit (Zero production code modifications)
**Target Structure:** `sample_data/1L2Y.pdb` Chain A ($L=20$)

---

### Chronological Activity Record

#### Step 1: Environment & Checkpoint Pre-Audit Verification
- Inspected repository state with `git status --short`.
- Confirmed HEAD at `da428478be8eba1fa4070e43e169851736ee8b16` on `feature/esmif1-adapter`.
- Verified SHA-256 digests and file sizes for all three neural checkpoints:
  - `esm_if1_gvp4_t16_142M_UR50.pt`: `be4ba36edec22a9bfaa4946ff6b2815f1f19d8a3d7e0eada8b796d5a0eae9fd4` (1,700,450,121 bytes)
  - `classifier_head_solubility_epoch_last.pt`: `d84472fc2d046cb523e211812d180a348763df7f13d68ca36c0158043e7fa24f` (1,056,223 bytes)
  - `classifier_head_stability_epoch_last.pt`: `668fa4b040544108b94e664bf955efa4040ac0ed00daf48898d7090f77746a86` (1,054,175 bytes)

#### Step 2: Evidence Gap Audit of Prior Phase Results
- Inspected `results/dgif_real_integration_results.json` generated in Phase 4A.2C.3.2.4.
- Established that the existing results JSON preserved candidate sequences, scalar runtime, model scoring, and summary losses, but did not log intermediate decoding logits, categorical probability distributions, or per-layer KV cache perturbation norms.
- Confirmed strict preservation requirement: `results/dgif_real_integration_results.json` must remain untouched.

#### Step 3: Instrumented Audit Architecture & Script Design
- Authored dedicated, standalone audit script `scripts/audit_guided_sampling_influence.py`.
- Implemented non-invasive per-position telemetry recording:
  - Unperturbed canonical logits ($z_{\text{unpert}} \in \mathbb{R}^{20}$) and guided canonical logits ($z_{\text{guided}} \in \mathbb{R}^{20}$)
  - Softmax probabilities ($p_{\text{unpert}}, p_{\text{guided}} \in [0, 1]^{20}$)
  - Logit shift metrics: $\max |\Delta z|$, $\text{mean} |\Delta z|$, $\|\Delta z\|_2$
  - Probability metrics: Total Variation distance ($TV = \frac{1}{2} \|\Delta p\|_1$), forward KL divergence $D_{\text{KL}}(P_{\text{guided}} \parallel P_{\text{unpert}})$, and reverse KL divergence
  - Relative KV-cache perturbation norms across all 8 decoder layers:
    $$r_K^{(l)} = \frac{\|K_{\text{pert}}^{(l)} - K_{\text{base}}^{(l)}\|_2}{\|K_{\text{base}}^{(l)}\|_2 + 10^{-12}}, \quad r_V^{(l)} = \frac{\|V_{\text{pert}}^{(l)} - V_{\text{base}}^{(l)}\|_2}{\|V_{\text{base}}^{(l)}\|_2 + 10^{-12}}$$
  - Top-1 and top-5 ranking agreement
  - 20-amino-acid breakdown for position 20 across all seeds and modes.

#### Step 4: Execution of Empirical Audit Runs
- Executed `scripts/audit_guided_sampling_influence.py` across:
  - 4 Generation Modes: Unguided baseline, Solubility-guided, Thermostability-guided, Dual-guided.
  - 3 Random Seeds: 42, 43, 44.
  - Total: 12 candidate generation runs ($12 \times 20 = 240$ decoding positions).
- Validated candidate sequences against prior run:
  - 12 / 12 candidate sequences matched `results/dgif_real_integration_results.json` with 100% bitwise identity.
- Captured complete structured audit results in `results/dgif_guided_sampling_audit.json` (2.02 MB).

#### Step 5: Data Analysis & Hypothesis Testing
1. **Seed 44 Position 20 Mutation Investigation**:
   - In baseline, Arginine `R` had $p=0.4433$ and Alanine `A` had $p=0.0668$ (Alanine was sampled).
   - In guided modes, Arginine probability jumped to $53.56\%$ (solubility) and $78.68\%$ (thermostability), while Alanine dropped to $3.84\%$ and $2.98\%$.
   - Proved that the mutation was causally induced by guidance restructuring the categorical distribution.
2. **Seeds 42 & 43 Invariance Investigation**:
   - Confirmed guidance was actively perturbing KV-caches and shifting logits ($|\Delta z|_{\max} \le 1.42$).
   - Confirmed top-1 token flipped at multiple positions (e.g. Seed 42 positions 8, 13, 16).
   - Confirmed multinomial random threshold dynamics explain the identical sequence outputs.
3. **Thermostability Loss Numerics**:
   - Confirmed that $\mathcal{L}_{\text{thermo}} = -\text{pred}(\Delta h)$ with an unbounded linear regression head evaluates out-of-distribution on difference vectors $\Delta h$, acting as unconstrained gradient ascent and driving predictions into positive hundreds (loss into negative hundreds).
   - Confirmed that despite large loss numbers, KV-cache relative perturbation norms remained strictly bounded ($r_K, r_V \le 1.8\%$).

#### Step 6: Test Suite and Integrity Verification
- Executed DGIF test suite: 180 passed in 59.06s.
- Confirmed zero modifications to production Python modules.
- Formally compiled final audit documentation:
  - `docs/PHASE_4A_2C_3_2_4_1_GUIDED_SAMPLING_INFLUENCE_AUDIT.md`
  - `docs/PHASE_4A_2C_3_2_4_1_ACTIVITY_LOG.md`
  - `results/dgif_guided_sampling_audit.json`
