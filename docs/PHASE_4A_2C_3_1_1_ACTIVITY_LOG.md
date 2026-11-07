# Phase 4A.2C.3.1.1 Activity Log: ESM-IF1 Token and Sampling Contract Verification Audit

**Phase:** Phase 4A.2C.3.1.1 (Read-Only Token and Sampling Contract Verification)  
**Date:** 2026-11-07  
**Status:** Completed  
**Repository Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`  

---

## 1. Initial State and Repository Protection

Before commencing read-only inspection, recorded the Git environment:

```powershell
git status --short
git branch --show-current
git rev-parse HEAD
```

- **Branch:** `feature/esmif1-adapter`
- **HEAD:** `da428478be8eba1fa4070e43e169851736ee8b16`
- **State:** Working tree preserved with untracked/uncommitted files unmodified; zero commits or pushes.

---

## 2. Activity Breakdown

### 2.1 Audit A — Alphabet Token Identity & Checkpoint Verification
- Investigated `esm.data.Alphabet.from_architecture('ESM-1b')` vs official checkpoint dictionary `model.decoder.dictionary`.
- Discovered and confirmed that ESM-IF1 model weights bundle has a 35-token custom vocabulary:
  - Token 0: `<null_0>`
  - Token 1: `<pad>`
  - Token 2: `<eos>`
  - Token 3: `<unk>`
  - Tokens 4..23: Canonical amino acids (20)
  - Tokens 24..30: Ambiguous/non-canonical (`X`, `B`, `U`, `Z`, `O`, `.`, `-`)
  - Token 31: `<null_1>`
  - Token 32: `<mask`>
  - Token 33: `<cath>`
  - Token 34: `<af2>`
- Confirmed that `<cath>` (33) and `<unk>` (3) are distinct tokens in the actual model dictionary.
- Verified `model.decoder.embed_tokens.weight.shape` and `output_projection.weight.shape` are both `[35, 512]`.

### 2.2 Audit B — Reference DGIF Sampling Behavior vs Baseline Sampler
- Inspected lines 240–392 of `sample_PPLM` and `sample` in `dgif_audit_repo/esm/inverse_folding/gvp_transformer.py`.
- Verified that reference DGIF and baseline ESM-IF1 apply NO vocabulary masking prior to softmax.
- Verified that temperature scaling is applied before softmax.
- Verified that decoding loop runs for fixed length $L$ without early stopping on `<eos>`.
- Verified that perturbation is skipped at step $i=1$ because `len(incremental_state) == 0`.

### 2.3 Audit C — Sequence-Length Contract
- Confirmed input tensor length is $1 + L$.
- Confirmed step loop $i \in [1, L]$ generates exactly $L$ tokens.
- Confirmed output sequence drops position 0 (`<cath>`) and omits `<eos>`, yielding string of length exactly $L$.

### 2.4 Audit D — Recommended Output Policy
- Defined 5 token categories: input-only conditioning, output-allowed canonical 20, output-forbidden special tokens, ambiguous/non-canonical tokens.
- Formulated recommended vocabulary masking policy to enforce strict biological validity for IPDP-2 while maintaining full DGIF perturbation fidelity.

---

## 3. Deliverables Summary

- `docs/PHASE_4A_2C_3_1_1_TOKEN_SAMPLING_AUDIT.md`: Complete audit document covering Audits A, B, C, and D.
- `docs/PHASE_4A_2C_3_1_1_ACTIVITY_LOG.md`: Execution trail and activity log.

---

## 4. Final Git State Verification

- Checked git status: zero commits made, no modifications to existing tracked code files.
- All restrictions strictly respected. Ready for Phase 4A.2C.3.2.
