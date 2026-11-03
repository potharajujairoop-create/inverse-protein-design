# DEVELOPMENT ROADMAP & MILESTONES

## 1. Phased Development Roadmap

The project is structured into 10 decoupled, testable development phases. Each phase requires successful contract fulfillment, automated unit tests, and validation before moving forward.

```
Phase 1: Architecture, Contracts & Foundations (CURRENT)
   ↓
Phase 2: Input Processing & Structural Backbone Validation
   ↓
Phase 3: Pathway A — Ordinary Multi-Model Inverse Folding
   ↓
Phase 4: Sequence Validation, Deduplication & Provenance Management
   ↓
Phase 5: Pathway B — Discriminator-Guided Inverse Folding (DGIF)
   ↓
Phase 6: Post-Generation Property Profiling & Multi-Objective Pareto Analysis
   ↓
Phase 7: Structure Prediction & Superimposition Evaluation
   ↓
Phase 8: Backend API & End-to-End Workflow Orchestration
   ↓
Phase 9: Interactive Frontend Dashboard (React + Vite)
   ↓
Phase 10: Comprehensive Benchmarking, Integration Tests & Final Reporting
```

---

## 2. Detailed Phase Specifications

### Phase 1: Architecture, Contracts & Foundations (Current Task)
- [x] Inspect workspace and initialize independent directory structure.
- [x] Create core documentation: `PROJECT_PLAN.md`, `ARCHITECTURE.md`, `MODULE_CONTRACTS.md`, `API_CONTRACTS.md`, `DEVELOPMENT_ROADMAP.md`.
- [x] Establish shared candidate schema supporting dual generation pathways and multi-model provenance.
- [x] Clarify scientific distinction between DGIF latent guidance and post-hoc ranking.
- [x] Define mock data contracts and hardware guardrails.
- **Deliverable**: Complete architectural blueprint approved by user.

---

### Phase 2: Input Processing & Structural Backbone Validation
- **Module**: `input_processing/`
- **Responsibilities**:
  - Biopython-based PDB parser extracting chains, residues, and backbone atoms ($N, C_\alpha, C, O$).
  - Chain selection interface and sequence length computation.
  - Structural validator detecting missing residues, chain gaps, and non-physical bond geometries ($C-N$, $C_\alpha-C$).
  - Generation of standardized `ParsedStructurePayload`.
- **Testing**: Unit tests with complete PDBs, multi-chain PDBs, and corrupted/incomplete backbone files.

---

### Phase 3: Pathway A — Ordinary Multi-Model Inverse Folding
- **Module**: `sequence_generation/`
- **Submodules**:
  - `sequence_generation/common/`: Abstract base class `IInverseFoldingModel`.
  - `sequence_generation/proteinsolver/`: ProteinSolver contact-graph builder ($C_\alpha - C_\alpha < 12$ Å) and GNN inference adapter.
  - `sequence_generation/proteinmpnn/`: ProteinMPNN $k$-NN coordinate frame extractor and autoregressive sampling adapter.
  - `sequence_generation/esmif1/`: ESM-IF1 invariant coordinate representation and Transformer inference adapter.
- **Hardware Approval Gate**: Checkpoint downloads and GPU memory checks executed with user confirmation.
- **Testing**: Model-specific representation tests; generation output format tests.

---

### Phase 4: Sequence Validation, Deduplication & Provenance Management
- **Module**: `sequence_validation/`
- **Responsibilities**:
  - Verification of 20 canonical amino acid alphabet (`ACDEFGHIKLMNPQRSTVWY`).
  - Sequence length conformance to target chain.
  - Invariant sequence hashing and exact matching deduplication.
  - Multi-provenance record preservation (retaining all generating model identities, generation types, and native scores).
- **Testing**: Unit tests for duplicate injection, multi-model collisions, and alphabet hygiene.

---

### Phase 5: Pathway B — Discriminator-Guided Inverse Folding (DGIF)
- **Module**: `dgif_guided_generation/`
- **Responsibilities**:
  - Implementation of Zheng et al. (2026) guidance algorithms.
  - Differentiable surrogate property predictors:
    - `property_predictors/thermostability`: Predictor for thermal stability signals.
    - `property_predictors/solubility`: Predictor for aqueous solubility propensity.
  - `guidance/controller.py`: Computes composite latent perturbation $\Delta h_t = \lambda_{th} \nabla_h \mathcal{L}_{th} + \lambda_{sol} \nabla_h \mathcal{L}_{sol}$.
  - `generation/guided_decoder.py`: ESM-IF1 autoregressive decoder with hidden-state modulation during inference.
- **Testing**: Verify that guidance shifts sequence distribution towards higher predicted properties compared to unguided ESM-IF1 baseline.

---

### Phase 6: Post-Generation Property Profiling & Multi-Objective Pareto Analysis
- **Modules**: `property_prediction/` and `multi_objective_optimization/`
- **Responsibilities**:
  - Independent post-generation property scoring for all merged candidates.
  - Normalization of property scales and directionalities.
  - Pareto frontier discovery via fast non-dominated sorting.
  - Calculation of hypervolume and candidate rank ordering.
- **Testing**: Mathematical Pareto tests, edge case rankings, and conflicting objective trade-offs.

---

### Phase 7: Structure Prediction & Superimposition Evaluation
- **Modules**: `structure_prediction/` and `structure_evaluation/`
- **Responsibilities**:
  - Integration with structure prediction engine (AlphaFold2/ColabFold or ESMFold).
  - Structural alignment of predicted candidate backbones against target PDB.
  - Calculation of aligned $C_\alpha$ RMSD, TM-score, and pLDDT confidence scores.
- **Hardware Approval Gate**: User approval required before launching structure prediction runs.
- **Testing**: Superimposition sanity checks (identical structures yield RMSD $\approx 0.0$ and TM-score $\approx 1.0$).

---

### Phase 8: Backend API & End-to-End Orchestration
- **Module**: `backend/`
- **Responsibilities**:
  - FastAPI endpoint implementation matching `API_CONTRACTS.md`.
  - Asynchronous pipeline runner and job state manager.
  - Persistent run caching (JSON/SQLite).
  - Hardware status and user approval endpoints.
- **Testing**: Integration tests covering full REST API lifecycle from PDB upload to candidate retrieval.

---

### Phase 9: Interactive Frontend Dashboard
- **Module**: `frontend/`
- **Responsibilities**:
  - React + Vite modern web application.
  - Target structure viewer (Mol* or 3Dmol.js).
  - Pipeline progress visualizer.
  - Interactive 2D Pareto trade-off scatter plot.
  - Comparative candidate table with filtering, search, and CSV/JSON export.
- **Testing**: Frontend component tests, end-to-end user workflow tests.

---

### Phase 10: Comprehensive Benchmarking, Integration Tests & Reporting
- **Module**: `reporting/` & `tests/`
- **Responsibilities**:
  - Automated comparative benchmarking suite.
  - Model comparison: sequence recovery rate, sequence diversity, property distributions, and structural compatibility.
  - Generation of comprehensive PDF/HTML/Markdown design reports.
- **Deliverable**: Final verified platform with reproducible benchmarks on test proteins.

---

## 3. Mock Data Strategy & Verification Protocol

To enable agile development of the frontend and API layers before downloading gigabyte-scale model checkpoints:

| Pipeline Stage | Mock Data Allowed During Dev? | Real Execution Requirement |
| :--- | :--- | :--- |
| **PDB Parsing** | ❌ No (Biopython runs fast on CPU) | Actual PDB parsing from day 1 |
| **Ordinary IF Models** | ✅ Yes (Mock generator produces valid random sequences) | Actual model checkpoints once approved |
| **DGIF Guided IF** | ✅ Yes (Mock generator simulates guided shifts) | Real ESM-IF1 + discriminator gradients |
| **Sequence Validation**| ❌ No (Exact regex/string matching) | Real validation from day 1 |
| **Property Predictors**| ✅ Yes (Heuristic mock scoring) | Pretrained predictor models |
| **Pareto Sorting** | ❌ No (Pure mathematical algorithm) | Real Pareto calculation from day 1 |
| **Structure Prediction**| ✅ Yes (Returns perturbed target coordinates) | Real AlphaFold2 / ESMFold |
| **Structure Alignment**| ❌ No (Kabsch algorithm runs on CPU) | Real alignment calculation from day 1 |

> [!CAUTION]
> Mock data is strictly tagged with `is_mock: true` in candidate records and API responses. The UI prominently displays a warning badge whenever mock metrics are in use.
