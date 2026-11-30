# Stage 2B – Step 7: Property Prediction Architecture and Data Contracts Specification

**Document Version:** 1.0  
**Status:** Step 7B Foundational Implementation Completed (Predictor Selection Deferred to Steps 7C/7D)  
**Date:** 2026-11-12  

---

## 1. Architectural Overview & Context

In the IPDP-2 inverse protein design platform, generated candidate sequences must undergo multi-faceted characterization:
1. **Sequence-level evaluation:** Alphabet validation, reference alignment, composition shifts, and heuristic biophysical indices (`sequence_validation/evaluator.py`).
2. **Structural evaluation:** ESMFold predicted 3D coordinate import and Kabsch superposition against target backbones computing $C_\alpha$-RMSD and TM-like score (`structure_evaluation/`, `backend/services/evaluation_service.py`).
3. **Property prediction:** Independent evaluation of candidate biophysical propensities—specifically **thermostability** ($T_m$ / stability) and **aqueous solubility** (`property_prediction/`, `backend/schemas/property.py`).

Step 7B establishes the abstract contracts, typed result schemas, and quarantined mock implementations required for downstream predictor integration.

> [!IMPORTANT]
> **Operational Status:** Thermostability and solubility prediction algorithms are **not yet operational**. Concrete models will be selected, verified, and implemented independently in **Step 7C (Thermostability)** and **Step 7D (Solubility)**.

---

## 2. Fundamental Distinction: Post-Generation Prediction vs. DGIF Guidance Discriminators

A critical design requirement in IPDP-2 is the strict separation between internal guidance discriminators and post-generation candidate property evaluators:

| Feature / Dimension | DGIF Guidance Discriminators (`dgif_guided_generation/`) | Post-Generation Property Predictors (`property_prediction/`) |
| :--- | :--- | :--- |
| **Operational Phase** | **During sequence generation** (Stage 3). | **Post-generation** on completed candidate sequences (Stage 7). |
| **Input Domain** | Latent ESM-IF1 representation tensors $[..., 512]$ during autoregressive decoding. | Raw amino-acid sequence strings (e.g. `"NLYIQWLK..."`). |
| **Objective** | Compute steering loss gradients to perturb KV-cache and bias sampling probabilities toward desired property regimes. | Objectively evaluate, score, and rank generated candidate variants across independent biophysical metrics. |
| **Model Coupling** | Tightly coupled to ESM-IF1 internal state and differentiable PyTorch computation graph. | Completely decoupled from generator architectures; evaluates sequences from ProteinSolver, ProteinMPNN, ESM-IF1, or DGIF equally. |
| **Permanent RaSP Exclusion** | RaSP is permanently excluded; DGIF uses custom trained heads (`classifier_head_*.pt`). | RaSP remains permanently excluded; post-generation predictors evaluate whole sequences without requiring point-mutation structures. |

---

## 3. Predictor Interface (`property_prediction/base.py`)

All post-generation property evaluators inherit from `BasePropertyPredictor(ABC)`:

### 3.1 Metadata & Capabilities Contract
- `predictor_name`: Canonical string identifier (e.g., `mock_thermostability_predictor`).
- `predictor_version`: Semantic version string.
- `prediction_type`: Target property enum (`"thermostability"` or `"solubility"`).
- `method_category`: Explicit methodology category (`"computational_ml"` or `"computational_heuristic"`). Under no circumstances may an in silico prediction be labeled `"experimental"`.
- `score_interpretation`: Clear description of score scale, meaning, and interpretation.
- `higher_is_better`: Boolean polarity indicator (e.g., higher Tm = more stable).
- `units`: String unit identifier (e.g., `"°C"`, `"dimensionless"`) or `None`.
- `is_mock`: Boolean flag (default `False`; explicitly `True` for test doubles).

### 3.2 Sequence Validation & Normalization
The base interface provides `validate_sequence(sequence: str) -> str`:
- Enforces strict membership in the 20 canonical amino acid alphabet (`CANONICAL_AMINO_ACIDS = set("ACDEFGHIKLMNPQRSTVWY")`).
- Rejects empty, whitespace-only, or non-string inputs with `InvalidSequenceError`.
- Rejects non-canonical characters (e.g., `B`, `Z`, `X`, `J`, digits, gap characters, stop codons).
- Returns normalized, trimmed, uppercase sequence strings.

### 3.3 Execution Contracts
- `predict_sequence(sequence: str) -> PropertyScoreResult`: Evaluates a single sequence. Gracefully catches validation and computation exceptions, returning a structured `failed` result rather than crashing callers.
- `predict_batch(sequences: List[str]) -> List[PropertyScoreResult]`: Processes candidate sequence collections, preserving input ordering.

---

## 4. Typed Prediction Schemas (`backend/schemas/property.py`)

### 4.1 Individual Prediction Outcome (`PropertyScoreResult`)
- `predictor_name`, `predictor_version`, `prediction_type`: Source provenance.
- `raw_score`: Native scalar score. **Strictly finite** (NaN, +Inf, -Inf are rejected). Must be `None` when `status` is `"failed"` or `"skipped"` (score fabrication is explicitly prohibited).
- `normalized_score`: Optional calibrated score $[0.0 - 1.0]$ if scientifically justified.
- `units`: Units of measurement where applicable.
- `score_interpretation`: Narrative scale explanation.
- `higher_is_better`: Directionality flag.
- `method_category`: Classification of predictive methodology.
- `status`: Execution state (`"predicted"`, `"skipped"`, `"failed"`).
- `error_message` / `skip_reason`: Sanitized diagnostics.
- `is_mock`: Test double identifier.
- `is_computational=True` and `is_experimental=False`: Enforced invariant.
- `predicted_at`: Timezone-aware ISO 8601 UTC timestamp.

### 4.2 Candidate Prediction Container (`CandidatePropertyPredictionResult`)
- Consolidates independent `thermostability` and `solubility` predictions for a single candidate variant.
- Tracks `candidate_id` and timestamp.
- Encapsulates `is_mock`: If either evaluator was a mock, `is_mock` is flagged `True`.
- Provides `to_candidate_metrics()` export for seamless compatibility with `CandidateRecord.property_predictions`.

---

## 5. Partial-Success Semantics

In real-world deployment, individual predictors may fail (e.g., out-of-memory, unsupported sequence features, or missing weights). The pipeline treats property evaluators as independent components:

```
┌────────────────────────────────────────────────────────┐
│               Candidate Evaluation Input               │
└───────────────┬────────────────────────┬───────────────┘
                │                        │
                ▼                        ▼
     ┌──────────────────────┐ ┌──────────────────────┐
     │   Thermostability    │ │      Solubility      │
     │      Predictor       │ │      Predictor       │
     └──────────┬───────────┘ └──────────┬───────────┘
                │                        │
                ▼                        ▼
       [status: predicted]      [status: failed]
                │                        │
                └───────────┬────────────┘
                            │
                            ▼
        ┌───────────────────────────────────────┐
        │  CandidatePropertyPredictionResult    │
        │  overall_status: partially_completed  │
        │  thermostability: raw_score = 62.5 °C │
        │  solubility:      raw_score = None    │
        │                   error = "OOM"       │
        └───────────────────────────────────────┘
```

- **`completed`**: Both thermostability and solubility predictions succeeded (`status == "predicted"`).
- **`partially_completed`**: Exactly one predictor succeeded; the other failed or was skipped. The valid score is preserved and usable for single-criterion filtering.
- **`failed`**: Both predictors failed or were skipped. No property scores are recorded.

---

## 6. Mock Predictor Quarantine (`property_prediction/mock.py`)

Synthetic test doubles are strictly isolated in `property_prediction/mock.py`:
- `MockThermostabilityPredictor`: Generates synthetic Tm values ($45.0 - 75.0$ °C) deterministically from sequence length and content hash.
- `MockSolubilityPredictor`: Generates synthetic solubility propensities ($0.30 - 0.85$) deterministically.
- **Security & Integrity Invariants:**
  1. Every mock result carries `is_mock = True`.
  2. Mock predictors contain `"mock"` in their names and `"test double only"` in their score interpretations.
  3. Mock predictors are strictly prohibited from registration in production routes.
  4. No public API endpoint or query parameter permits callers to switch production evaluations to mock models without developer-level opt-in.

---

## 7. Sequence-Only Evaluation Architecture

Post-generation property prediction intentionally requires **sequence-only inputs**:
1. **Decoupled Workflow:** Candidates can be evaluated immediately following sequence generation without awaiting Colab ESMFold structure imports or structural evaluation.
2. **Scientific Independence:** Machine learning models for sequence solubility and thermostability learn statistical patterns directly from amino-acid compositions, hydrophobicity profiles, and predicted residue contacts. They do not depend on solved 3D structures.
3. **Fail-Fast Candidate Triage:** Poorly soluble candidates can be filtered out prior to expending computation on external 3D structure prediction.

---

## 8. Why Predictor Selection Remains a Separate Step

Actual predictor implementations are intentionally deferred to Steps 7C and 7D:
1. **Algorithmic Selection & Compatibility:** Thermostability and solubility predictors require independent evaluation of CPU inference runtime, memory footprint, model weights, and license compatibility.
2. **Zero Checkpoint Footprint in Step 7B:** Step 7B establishes the framework and test harness with zero external checkpoint downloads.
3. **Rigorous Scientific Isolation:** Implementing predictors one at a time ensures that each algorithm is benchmarked and validated against dedicated test fixtures before integration.

---

## 9. Scientific Limitations and Safety Rules

1. **Computational Predictions are Not Experimental Measurements:** In silico predicted solubility indices and melting temperatures are statistical estimates. They must never be presented as experimental truths.
2. **No Composite Property Score:** Thermostability and solubility scores must remain strictly separate. They must not be scalarized or averaged together. Multi-objective trade-offs are deferred to Stage 8 (Pareto non-dominated sorting).
3. **No RaSP Substitution:** RaSP and RaSP-like point-mutation evaluators remain permanently excluded.
