# Phase 3D.1 — Unified Inverse-Folding Adapter Architecture and Compatibility Audit

**Project:** Comparative and Discriminator-Guided Inverse Protein Design for Multi-Property Protein Optimization  
**Workspace:** `D:\IPDP-2`  
**Current Branch:** `feature/esmif1-adapter`  
**Expected HEAD Commit:** `da428478be8eba1fa4070e43e169851736ee8b16`  
**Date:** November 2026  
**Status:** ACCEPTED & VERIFIED (AUDIT ONLY — NO IMPLEMENTATION MODIFICATIONS)  

---

## 1. Executive Summary

This document presents a comprehensive, read-only architectural audit of the three completed inverse-folding model adapters in the IPDP platform:

1. **ProteinSolver** (Phase 3A: Graph Convolutional Network, iterative unmasking, C$\alpha$-only contact graph).
2. **ProteinMPNN** (Phase 3B: Message-Passing Neural Network, autoregressive random-order decoding, full backbone N, C$\alpha$, C, O).
3. **ESM-IF1** (Phase 3C: Geometric Vector Perceptron Graph Encoder + 16-layer Transformer Decoder, autoregressive sequence generation, N, C$\alpha$, C).

The primary objective of Phase 3D is to design and implement a **Unified Multi-Model Inverse-Folding Orchestrator** capable of executing single-model or comparative multi-model sequence design runs through a standardized, robust, and extensible interface.

This audit establishes:
- The exact existing public interfaces, input requirements, model loading mechanics, generation algorithms, scoring semantics, and output formats of all three adapters.
- The shared data structures in `backend/schemas/` and `input_processing/`.
- Key differences, incompatibilities, and parameter mismatches between adapters.
- A proposed common abstract adapter interface (`InverseFoldingAdapter`) and unified orchestrator architecture (`orchestration/`).
- A deterministic candidate deduplication, provenance tracking, and error-handling strategy.
- A comprehensive integration test plan.

---

## 2. Repository State Verification

The repository was verified prior to conducting this audit:

```bash
git branch --show-current
# Output: feature/esmif1-adapter

git rev-parse HEAD
# Output: da428478be8eba1fa4070e43e169851736ee8b16

git status --short
# Output: ?? scripts/
```

- **Active Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `da42847` (`feat: integrate pretrained ESM-IF1 adapter`)
- **Working Tree Integrity:** Clean of any tracked modifications. The untracked `scripts/` directory is preserved untouched.

---

## 3. Files Inspected

The following source code, test files, schemas, and documentation were inspected:

### 3.1 ProteinSolver (`sequence_generation/proteinsolver/`)
- `sequence_generation/proteinsolver/adapter.py`: High-level adapter coordinator.
- `sequence_generation/proteinsolver/config.py`: Pydantic configuration dataclass (`ProteinSolverConfig`).
- `sequence_generation/proteinsolver/input_converter.py`: Graph featurization from `ProcessedStructureResult`.
- `sequence_generation/proteinsolver/model_loader.py`: Checkpoint deserialization (`ProteinNet`).
- `sequence_generation/proteinsolver/models.py`: Data models (`ProteinSolverInputGraph`, `ProteinSolverInferenceResult`).
- `sequence_generation/proteinsolver/inference.py`: Iterative unmasking inference engine.
- `sequence_generation/proteinsolver/candidate_converter.py`: Mapping to unified `CandidateRecord`.
- `sequence_generation/proteinsolver/exceptions.py`: Domain-specific exceptions.
- `sequence_generation/proteinsolver/README.md`: Architecture and usage documentation.
- `tests/sequence_generation/proteinsolver/`: Full test suite (19 tests).

### 3.2 ProteinMPNN (`sequence_generation/proteinmpnn/`)
- `sequence_generation/proteinmpnn/adapter.py`: High-level adapter coordinator.
- `sequence_generation/proteinmpnn/config.py`: Pydantic configuration dataclass (`ProteinMPNNConfig`).
- `sequence_generation/proteinmpnn/input_converter.py`: Tensor construction from `ProcessedStructureResult`.
- `sequence_generation/proteinmpnn/model_loader.py`: Checkpoint deserialization (`ProteinMPNN`).
- `sequence_generation/proteinmpnn/model.py`: Official ProteinMPNN neural network architecture.
- `sequence_generation/proteinmpnn/models.py`: Data models (`ProteinMPNNInputTensors`, `ProteinMPNNInferenceResult`).
- `sequence_generation/proteinmpnn/inference.py`: Autoregressive sequence sampling and NLL loss computation.
- `sequence_generation/proteinmpnn/candidate_converter.py`: Mapping to unified `CandidateRecord`.
- `sequence_generation/proteinmpnn/exceptions.py`: Domain-specific exceptions.
- `sequence_generation/proteinmpnn/README.md`: Architecture and usage documentation.
- `tests/sequence_generation/proteinmpnn/`: Full test suite (38 tests).

### 3.3 ESM-IF1 (`sequence_generation/esmif1/`)
- `sequence_generation/esmif1/adapter.py`: High-level adapter coordinator.
- `sequence_generation/esmif1/config.py`: Pydantic configuration dataclass (`ESMIF1Config`).
- `sequence_generation/esmif1/input_converter.py`: Featurization from `ProcessedStructureResult`.
- `sequence_generation/esmif1/model_loader.py`: Lazy official loader integration (`load_model_and_alphabet_local`).
- `sequence_generation/esmif1/models.py`: Data models (`ESMIF1InputTensors`, `ESMIF1InferenceResult`, `ESMIF1ModelBundle`).
- `sequence_generation/esmif1/inference.py`: Autoregressive sequence sampling engine.
- `sequence_generation/esmif1/scoring.py`: Official sequence log-likelihood and perplexity calculator.
- `sequence_generation/esmif1/candidate_converter.py`: Mapping to unified `CandidateRecord`.
- `sequence_generation/esmif1/exceptions.py`: Domain-specific exceptions.
- `sequence_generation/esmif1/README.md`: Architecture and usage documentation.
- `tests/sequence_generation/esmif1/`: Full test suite (45 tests).

### 3.4 Shared Subsystems
- `backend/schemas/candidate.py`: Unified `CandidateRecord` and `ModelProvenanceRecord`.
- `backend/schemas/structure.py`: `BackboneCoordinates`, `ParsedStructurePayload`.
- `backend/schemas/job.py`: `GenerationJobConfig`, `JobCandidatesResponse`, `JobStatusResponse`.
- `input_processing/models.py`: `ProcessedStructureResult`, `ResidueMapping`, `ModelCompatibilityStatus`.
- `input_processing/preprocessing.py`: PDB processing entry point `process_target_pdb`.
- `sequence_generation/common/__init__.py`: Common base package stub.

---

## 4. In-Depth Adapter Architectural Findings

### 4.1 Adapter A: ProteinSolver

#### A. Public Interface
- **Main Class:** `ProteinSolverAdapter` ([`sequence_generation/proteinsolver/adapter.py`](file:///D:/IPDP-2/sequence_generation/proteinsolver/adapter.py))
- **Constructor:** `__init__(config: Optional[ProteinSolverConfig] = None)`
- **Configuration Object:** `ProteinSolverConfig` ([`sequence_generation/proteinsolver/config.py`](file:///D:/IPDP-2/sequence_generation/proteinsolver/config.py))
- **Public Methods:**
  - `model_name` -> `"proteinsolver"`
  - `prepare_input(structure_result: ProcessedStructureResult, fixed_positions: Optional[List[int]] = None) -> ProteinSolverInputGraph`
  - `generate_candidates(structure_result: ProcessedStructureResult, fixed_positions: Optional[List[int]] = None) -> List[CandidateRecord]`
- **Explicit Scoring Method:** None on adapter class (scoring is produced during generation).

#### B. Input Requirements
- **Accepted Input:** `ProcessedStructureResult` from Phase 2.
- **Required Atoms:** C$\alpha$ only (`CA`).
- **Coordinate Array Shape:** `[L, 3]` (where $L$ is sequence length).
- **Coordinate Units:** Angstroms ($\text{\AA}$).
- **Missing Coordinates:** Must have complete C$\alpha$ coordinates. Missing or non-finite C$\alpha$ raises `StructuralIncompatibilityError`.
- **Validation:** Phase 2 validates `proteinsolver_compatible` flag. Adapter validates node count $> 0$ and contact graph connectivity.

#### C. Model Loading
- **Checkpoint Parameter:** `config.checkpoint_path` (optional, fallback to mock if `use_mock=True`).
- **Architecture:** `ProteinNet` (Graph Convolutional Network with 128 hidden units, edge dim 2, vocabulary size 20).
- **Eager vs. Lazy:** Eager upon `ProteinSolverAdapter.__init__()`.
- **Compute Device:** `cpu` or `cuda`. Validates device availability before loading. CPU fully verified.

#### D. Generation Algorithm
- **Decoding Strategy:** Iterative unmasking. All unobserved positions start as `MASK_TOKEN_INDEX` (20). The network evaluates node logits, selects the unmasked position with maximum softmax confidence (or random position if `random_position=True`), samples token via `multinomial` or greedy `map`, and repeats until fully resolved.
- **Temperature Support:** Yes (`config.temperature: float`, range $(0.01, 5.0]$, default 1.0).
- **Candidate Count Parameter:** `config.num_candidates: int` (default 10).
- **Random Seed:** Supported (`config.random_seed: Optional[int]`, default 42).

#### E. Scoring Semantics
- **Raw Metric:** `pseudo_ppl` (pseudo-perplexity) $= \exp(-\text{mean\_log\_prob})$.
- **Direction:** **Lower is better** (minimum theoretical value = 1.0).
- **Auxiliary Metric:** `mean_log_prob` $= \frac{1}{L} \sum \ln(p_i)$ (higher is better, range $(-\infty, 0]$).
- **Storage:** `candidate.model_scores["proteinsolver"] = pseudo_ppl`.

---

### 4.2 Adapter B: ProteinMPNN

#### A. Public Interface
- **Main Class:** `ProteinMPNNAdapter` ([`sequence_generation/proteinmpnn/adapter.py`](file:///D:/IPDP-2/sequence_generation/proteinmpnn/adapter.py))
- **Constructor:** `__init__(config: Optional[ProteinMPNNConfig] = None)`
- **Configuration Object:** `ProteinMPNNConfig` ([`sequence_generation/proteinmpnn/config.py`](file:///D:/IPDP-2/sequence_generation/proteinmpnn/config.py))
- **Public Methods:**
  - `model_name` -> `"proteinmpnn"`
  - `prepare_input(structure_result: ProcessedStructureResult, fixed_positions: Optional[List[int]] = None) -> ProteinMPNNInputTensors`
  - `generate_candidates(structure_result: ProcessedStructureResult, fixed_positions: Optional[List[int]] = None) -> List[CandidateRecord]`
- **Explicit Scoring Method:** None on adapter class (scoring is produced during generation).

#### B. Input Requirements
- **Accepted Input:** `ProcessedStructureResult` from Phase 2.
- **Required Atoms:** Full backbone: Nitrogen (`N`), Alpha Carbon (`CA`), Carbonyl Carbon (`C`), Carbonyl Oxygen (`O`). (Optional `ca_only=True` mode).
- **Coordinate Array Shape:** `[L, 4, 3]`.
- **Coordinate Units:** Angstroms ($\text{\AA}$).
- **Missing Coordinates:** Strict rejection policy (Phase 3B.2.1). Any missing, NaN, or non-finite N, CA, C, or O raises `InputConversionError`.
- **Validation:** Phase 2 validates `proteinmpnn_compatible` flag. Adapter validates coordinate matrix shapes and residue index arrays.

#### C. Model Loading
- **Checkpoint Parameter:** `config.checkpoint_path` (points to `v_48_020.pt`, 6.68 MB).
- **Architecture:** `ProteinMPNN` (3 encoder layers, 3 decoder layers, 128 hidden dim, $k=48$ nearest neighbors).
- **Eager vs. Lazy:** Eager upon `ProteinMPNNAdapter.__init__()`.
- **State Dict Matching:** Strict parameter name and tensor shape matching.
- **Compute Device:** `cpu` or `cuda`. Validates device availability before loading. CPU fully verified.

#### D. Generation Algorithm
- **Decoding Strategy:** Autoregressive decoding along a random decoding order permuted by `randn` (or fixed sequential decoding order). At each step, conditions on graph encoder embeddings and previously decoded amino acid tokens. Decodes token via multinomial sampling or greedy `map`.
- **Temperature Support:** Yes (`config.temperature: float`, range $(0.01, 5.0]$, default 1.0).
- **Candidate Count Parameter:** `config.num_sequences: int` (default 10). *(Note difference in parameter name vs ProteinSolver).*
- **Random Seed:** Supported (`config.random_seed: Optional[int]`, default 42).

#### E. Scoring Semantics
- **Raw Metric:** NLL score (Negative Log-Likelihood loss per designed residue):
  $$\text{Score} = -\frac{1}{|M|} \sum_{i \in M} \ln p(s_i \mid \text{context})$$
- **Direction:** **Lower is better** (typical values for natural folds: $1.2$ to $2.2$).
- **Auxiliary Metric:** `sequence_recovery_rates` (fraction of designed positions matching native sequence, higher is better, $[0.0, 1.0]$).
- **Storage:** `candidate.model_scores["proteinmpnn"] = nll_score`.

---

### 4.3 Adapter C: ESM-IF1

#### A. Public Interface
- **Main Class:** `ESMIF1Adapter` ([`sequence_generation/esmif1/adapter.py`](file:///D:/IPDP-2/sequence_generation/esmif1/adapter.py))
- **Constructor:** `__init__(config: Optional[ESMIF1Config] = None)`
- **Configuration Object:** `ESMIF1Config` ([`sequence_generation/esmif1/config.py`](file:///D:/IPDP-2/sequence_generation/esmif1/config.py))
- **Public Methods:**
  - `model_name` -> `"esmif1"`
  - `prepare_input(structure_result: ProcessedStructureResult) -> ESMIF1InputTensors`
  - `generate_candidates(structure_result: ProcessedStructureResult) -> List[CandidateRecord]`
  - `score_sequence(structure_result: ProcessedStructureResult, sequence: str) -> Tuple[float, float, float]`
- **Explicit Scoring Method:** Exists! Returns `(ll_fullseq, ll_withcoord, perplexity)`.

#### B. Input Requirements
- **Accepted Input:** `ProcessedStructureResult` from Phase 2.
- **Required Atoms:** 3 backbone atoms: Nitrogen (`N`), Alpha Carbon (`CA`), Carbonyl Carbon (`C`). (Carbonyl Oxygen `O` is not used).
- **Coordinate Array Shape:** `[L, 3, 3]`.
- **Coordinate Units:** Angstroms ($\text{\AA}$).
- **Missing Coordinates:**
  - If `enable_span_masking=False` (default): Missing N, CA, or C raises `InputConversionError`.
  - If `enable_span_masking=True`: Masked residues receive `np.inf` coordinates, which GVP-Transformer marks unobserved.
- **Validation:** Phase 2 validates `esmif1_compatible` flag. Adapter validates NumPy array shape `[L, 3, 3]` and sequence length alignment.

#### C. Model Loading
- **Checkpoint Parameter:** `config.checkpoint_path` (points to `esm_if1_gvp4_t16_142M_UR50.pt`, 1.70 GB).
- **Architecture:** `GVPTransformerModel` (4 GVP encoder layers, 16 Transformer decoder layers, 141.7M parameters).
- **Eager vs. Lazy:** Lazy dispatch via `esm.pretrained.load_model_and_alphabet_local(path)` inside `ESMIF1ModelLoader.load_model()`. Handled automatically with PyTorch 2.6+ `torch.serialization.add_safe_globals([argparse.Namespace])`.
- **Compute Device:** `cpu` or `cuda`. Validates device availability before loading. CPU fully verified.

#### D. Generation Algorithm
- **Decoding Strategy:** Autoregressive left-to-right generation via `model.sample(coords, temperature=...)`. Sequences are generated by forward passes through the 16-layer decoder with causal masking.
- **Temperature Support:** Yes (`config.temperature: float`, default 1.0).
- **Candidate Count Parameter:** `config.num_sequences: int` (default 1).
- **Random Seed:** Supported (`config.random_seed: Optional[int]`, default 42).

#### E. Scoring Semantics
- **Metrics Computed:**
  1. `ll_fullseq`: Mean log-likelihood over all $L$ positions (higher is better, $(-\infty, 0]$).
  2. `ll_withcoord`: Mean log-likelihood over structured residues with finite coordinates (higher is better).
  3. `perplexity`: $\exp(-\text{LL})$ (lower is better, $[1.0, \infty)$).
- **Direction:** For primary score (`ll_withcoord`), **Higher is better** (e.g. $-1.54$ is better than $-1.93$).
- **Storage:** `candidate.model_scores["esmif1"] = primary_score` (default: `ll_withcoord`).

---

## 5. Shared Project Components Analysis

### 5.1 Shared Candidate Schema (`backend/schemas/candidate.py`)

The unified `CandidateRecord` model already includes all necessary fields to support comparative multi-model inverse design:

| Field | Type | Description |
| :--- | :--- | :--- |
| `candidate_id` | `str` | Unique deterministic identifier (e.g. `cand_<hash>`). |
| `sequence` | `str` | Canonical 20-letter amino acid sequence string. |
| `sequence_length` | `int` | Exact sequence length matching target backbone $L$. |
| `source_models` | `List[str]` | Models that produced this sequence (e.g. `["proteinmpnn", "esmif1"]`). |
| `generation_types` | `List[str]` | Pathway labels (e.g. `["ordinary"]` or `["dgif_guided"]`). |
| `generation_provenance` | `List[ModelProvenanceRecord]` | Complete historical audit trail of each generation event. |
| `model_scores` | `Dict[str, Optional[float]]` | Dictionary mapping model identifier to its native raw score. |
| `validation_status` | `Literal["valid", "invalid", "pending"]` | Biological and sequence validity status. |
| `duplicate_status` | `bool` | `True` if sampled more than once across runs/models. |
| `occurrence_count` | `int` | Number of times this exact sequence was sampled. |

### 5.2 Shared Job Configuration (`backend/schemas/job.py`)

`GenerationJobConfig` defines:
- `structure_id: str`
- `selected_chain: str`
- `num_candidates_per_ordinary_model: int` (default 10)
- `temperature: float` (default 0.2)
- `dgif_config: DGIFGuidanceParameters`
- `enable_structure_prediction: bool`
- `structure_prediction_top_k: int`

`JobCandidatesResponse` defines:
- `job_id: str`
- `total_generated: int`
- `total_unique: int`
- `candidates: List[CandidateRecord]`

### 5.3 Shared Structure Model (`input_processing/models.py`)

`ProcessedStructureResult` provides:
- Clean continuous Cartesian coordinates: `backbone_coordinates: Dict[str, List[Optional[List[float]]]]` (`N`, `CA`, `C`, `O`).
- Per-model compatibility flags:
  - `proteinsolver_compatible: bool`
  - `proteinmpnn_compatible: bool`
  - `esmif1_compatible: bool`

---

## 6. Comprehensive Adapter Comparison Table

| Feature | ProteinSolver (Phase 3A) | ProteinMPNN (Phase 3B) | ESM-IF1 (Phase 3C) |
| :--- | :--- | :--- | :--- |
| **Model Type** | Graph Convolutional Network (`ProteinNet`) | Message-Passing Neural Network (`ProteinMPNN`) | Geometric Vector Perceptron + Transformer (`GVPTransformerModel`) |
| **Backbone Representation** | C$\alpha$-C$\alpha$ spatial contact graph | Full backbone Cartesian coords + $k$-NN spatial graph | 3-atom backbone Cartesian coords + SO(3) GVP graph |
| **Required Atoms** | C$\alpha$ only | N, C$\alpha$, C, O | N, C$\alpha$, C |
| **Coordinate Array Shape** | `[L, 3]` | `[L, 4, 3]` | `[L, 3, 3]` |
| **Coordinate Units** | Angstroms ($\text{\AA}$) | Angstroms ($\text{\AA}$) | Angstroms ($\text{\AA}$) |
| **Input Converter Class** | `ProteinSolverInputConverter` | `ProteinMPNNInputConverter` | `ESMIF1InputConverter` |
| **Pretrained Checkpoint** | `proteinsolver_state.pt` (~1.5 MB) | `v_48_020.pt` (~6.68 MB) | `esm_if1_gvp4_t16_142M_UR50.pt` (~1.70 GB) |
| **Parameter Count** | ~128,000 (~128K) | 1,280,000 (~1.28M) | 141,662,150 (~141.7M) |
| **Model Loading** | Eager on adapter init | Eager on adapter init | Lazy official dispatch |
| **PyTorch Safe Globals Needed** | No | No | Yes (`argparse.Namespace`) |
| **Generation Strategy** | Iterative unmasking (argmax confidence) | Autoregressive random-order decoding | Autoregressive causal sequence decoding |
| **Sampling Methods** | `multinomial`, `map` | `stochastic`, `map` | Categorical temperature sampling |
| **Candidate Count Parameter** | `num_candidates` (default 10) | `num_sequences` (default 10) | `num_sequences` (default 1) |
| **Temperature Parameter** | `temperature` (default 1.0) | `temperature` (default 1.0) | `temperature` (default 1.0) |
| **Random Seed Support** | Yes (`random_seed: Optional[int]`) | Yes (`random_seed: Optional[int]`) | Yes (`random_seed: Optional[int]`) |
| **Fixed Positions Support** | Yes (`fixed_positions: List[int]`) | Yes (`fixed_positions: List[int]`) | Not exposed on adapter public interface |
| **Native Scoring Metric** | Pseudo-perplexity ($e^{-\text{LL}}$) | Negative Log-Likelihood (NLL) loss | Conditional log-likelihood ($\text{LL}_{\text{coord}}$) & PPL |
| **Score Directionality** | Lower is better | Lower is better | Higher is better (for LL); Lower is better (for PPL) |
| **Explicit Scoring Method** | None on adapter class | None on adapter class | `score_sequence(structure, seq)` |
| **CPU Support** | Yes (verified) | Yes (verified) | Yes (verified) |
| **CUDA Implementation** | Code present; not verified on GPU | Code present; not verified on GPU | Code present; not verified on GPU |
| **Output Object** | `List[CandidateRecord]` | `List[CandidateRecord]` | `List[CandidateRecord]` |

---

## 7. Key Incompatibilities and Challenges

1. **Parameter Naming Discrepancies:**
   - Candidate count: `num_candidates` (ProteinSolver) vs. `num_sequences` (ProteinMPNN and ESM-IF1).
   - Sampling strategy: `value_selection_strategy` (ProteinSolver: `"multinomial"`, `"map"`) vs. `sampling_strategy` (ProteinMPNN: `"stochastic"`, `"map"`).
2. **Fixed-Positions Signature Mismatch:**
   - `ProteinSolverAdapter.generate_candidates(structure, fixed_positions=...)` accepts `fixed_positions`.
   - `ProteinMPNNAdapter.generate_candidates(structure, fixed_positions=...)` accepts `fixed_positions`.
   - `ESMIF1Adapter.generate_candidates(structure)` does **not** accept `fixed_positions`.
3. **Scoring Function Asymmetry:**
   - ESM-IF1 has an explicit `score_sequence(structure, seq)` method.
   - ProteinSolver and ProteinMPNN only compute scores during candidate generation, lacking a public `score_sequence` method on their adapter classes.
4. **Scoring Incommensurability:**
   - Raw scores cannot be directly compared across models (e.g. ProteinMPNN NLL is positive loss $\approx 1.5$; ESM-IF1 score is negative log-likelihood $\approx -1.6$; ProteinSolver score is pseudo-perplexity $\approx 5.5$).
   - Attempting to average or rank raw scores across different model families is scientifically invalid.
5. **Memory and Deserialization Overhead:**
   - ProteinSolver and ProteinMPNN have small footprints (< 10 MB RAM).
   - ESM-IF1 has a massive footprint (~1.7 GB on disk, ~2.5 GB peak load RAM).
   - Eagerly loading all three models into RAM upon system initialization would consume > 3 GB unnecessarily and slow down single-model jobs.

---

## 8. Proposed Unified Adapter Contract

To standardize the three models without breaking existing implementations, Phase 3D should establish an abstract base class (or protocol) under `sequence_generation/common/base_adapter.py`:

```python
"""Abstract base contract for inverse folding model adapters."""
from abc import ABC, abstractmethod
from typing import List, Optional, Dict, Any
from input_processing.models import ProcessedStructureResult
from backend.schemas.candidate import CandidateRecord


class BaseInverseFoldingAdapter(ABC):
    """Abstract interface defining the standardized contract for all inverse-folding adapters."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Returns the canonical model identifier ('proteinsolver', 'proteinmpnn', 'esmif1')."""
        pass

    @abstractmethod
    def is_compatible(self, structure_result: ProcessedStructureResult) -> bool:
        """Queries whether the structure meets this model's structural requirements."""
        pass

    @abstractmethod
    def generate_candidates(
        self,
        structure_result: ProcessedStructureResult,
        num_candidates: int = 10,
        temperature: float = 1.0,
        random_seed: Optional[int] = 42,
        fixed_positions: Optional[List[int]] = None,
        **kwargs: Any,
    ) -> List[CandidateRecord]:
        """
        Generates candidate sequences using unified parameter names.
        Maps num_candidates -> model-specific config (num_candidates or num_sequences).
        """
        pass

    @abstractmethod
    def score_sequence(
        self,
        structure_result: ProcessedStructureResult,
        sequence: str,
    ) -> Dict[str, float]:
        """
        Evaluates sequence compatibility against the target backbone.
        Returns a dictionary of named metrics (e.g. {'ll_withcoord': -1.54, 'perplexity': 4.69}).
        """
        pass
```

### Harmonization Strategy:
1. **Existing Adapters Remain Intact:** Do not rewrite existing adapter internals.
2. **Adapter Wrappers / Facades:** Create lightweight adapter wrappers or update adapter top-level methods to conform to `BaseInverseFoldingAdapter`.
3. **Keyword Mapping:** The wrapper translates unified `num_candidates` to `num_sequences` where appropriate.
4. **Unsupported Parameter Policy:** If an optional parameter like `fixed_positions` is passed to an adapter that does not support it (e.g. ESM-IF1), the adapter raises an informative `UnsupportedParameterError` if `fixed_positions` is non-empty, or gracefully ignores it if `fixed_positions=None`.

---

## 9. Proposed Orchestrator Architecture

### 9.1 Package Structure

Phase 3D will introduce the orchestration package:

```text
orchestration/
    __init__.py
    orchestrator.py            # Main UnifiedInverseFoldingOrchestrator
    registry.py                # Model registry managing adapter discovery and lazy loading
    candidate_aggregator.py    # Deduplication, occurrence counting, and provenance merging
    exceptions.py              # OrchestrationError, IncompatibleStructureError, PartialExecutionError
    config.py                  # OrchestrationRunConfig
```

### 9.2 Key Architectural Subsystems

```mermaid
flowchart TD
    Req[Generation Job Request] --> Orch[UnifiedInverseFoldingOrchestrator]
    PDB[Target Structure 1L2Y.pdb] --> Phase2[Phase 2 Preprocessing]
    Phase2 --> StructRes[ProcessedStructureResult]
    StructRes --> Orch

    Orch --> Reg[AdapterRegistry]
    Reg -->|Lazy Load| PS[ProteinSolverAdapter]
    Reg -->|Lazy Load| PMPNN[ProteinMPNNAdapter]
    Reg -->|Lazy Load| ESM[ESMIF1Adapter]

    PS -->|Candidates| Agg[CandidateAggregator]
    PMPNN -->|Candidates| Agg
    ESM -->|Candidates| Agg

    Agg --> Dedupe[Deduplication & Provenance Merge]
    Dedupe --> FinalOut[JobCandidatesResponse]
```

#### 1. Adapter Registry & Lazy Loading (`orchestration/registry.py`)
- Maintains a registry mapping model identifiers (`"proteinsolver"`, `"proteinmpnn"`, `"esmif1"`) to their respective adapter factories.
- Adapters are instantiated **lazily on demand**. If a job requests only ProteinMPNN, ESM-IF1 weights are never loaded into RAM.

#### 2. Candidate Aggregator & Deduplication (`orchestration/candidate_aggregator.py`)
When multiple models generate sequences:
- All generated sequences are collected into a dictionary keyed by amino acid sequence string.
- **First Encounter:** The candidate is registered with its initial `CandidateRecord`, `source_models=[model_name]`, `occurrence_count=1`, and initial provenance.
- **Subsequent Identical Sequence (Duplicate across models or seeds):**
  - `duplicate_status` is set to `True`.
  - `occurrence_count` is incremented.
  - `source_models` appends the new model name if not already present.
  - `generation_provenance` appends a new `ModelProvenanceRecord` retaining timestamp, raw score, and generation parameters.
  - `model_scores[new_model_name]` records the native score from the new model.
- **Deterministic Candidate ID:** The `candidate_id` is computed deterministically from SHA-256 hash of the amino acid sequence: `cand_<sha256[:12]>`.

#### 3. Error Handling and Partial Failure Policy
- **Model Incompatibility:** If a structure fails compatibility for Model A (e.g. missing oxygen blocks ProteinMPNN, but ProteinSolver passes C$\alpha$), the orchestrator executes Model B and records a warning for Model A.
- **Execution Failure:** If one model encounters a runtime exception during multi-model generation, the orchestrator traps the exception, records an error entry in `JobStatusResponse`, and returns successful candidates from the remaining models rather than aborting the entire job.
- **All Models Fail:** Raises `OrchestrationError` with detailed diagnostics.

---

## 10. Integration Test Plan for Phase 3D

The future Phase 3D implementation must be validated with comprehensive automated tests:

### 10.1 Mock-Based Orchestration Unit Tests (Fast, Offline)
1. **Registry Discovery:** Verify all three models register and instantiate with `use_mock=True`.
2. **Single-Model Dispatch:** Verify running orchestrator for `"proteinsolver"`, `"proteinmpnn"`, and `"esmif1"` independently.
3. **Multi-Model Dispatch:** Run all three models simultaneously on a mock backbone, verifying candidate counts match expected sum ($N_{\text{total}} = N_1 + N_2 + N_3$).
4. **Deduplication Logic:** Inject identical sequences from two mock adapters and verify:
   - `occurrence_count == 2`
   - `duplicate_status == True`
   - `source_models` contains both model names
   - `model_scores` contains separate entries for both models
5. **Partial Failure Isolation:** Simulate an exception in one adapter; verify other adapters complete successfully.
6. **Parameter Forwarding:** Verify temperature and seed are properly passed to adapters.

### 10.2 Real Checkpoint Integration Tests (CPU Benchmark)
1. **End-to-End Multi-Model Run on 1L2Y:**
   - Parse `sample_data/1L2Y.pdb` via Phase 2.
   - Run orchestrator with models `["proteinmpnn", "esmif1"]` on CPU.
   - Verify all candidates have length 20, canonical residues, valid scores, and proper provenance records.
2. **Full Project Regression:**
   - Verify that all 134 existing tests (Phase 2, 3A, 3B, 3C) continue to pass with 0 failures.

---

## 11. Risks and Unresolved Questions

1. **Memory Budget Under Multi-Model Concurrency:**
   - Running ProteinMPNN and ESM-IF1 in the same Python process consumes ~1.8 GB RAM. If both models remain resident simultaneously, process RSS is ~2.8 GB. On the host (5.6 GB available RAM), this is safe for sequential execution, but models should be executed sequentially, not in parallel background threads.
2. **Scoring Normalization Across Models:**
   - Downstream Phase 4 (Pareto multi-objective optimization) requires normalized metrics. Raw NLL from ProteinMPNN and log-likelihood from ESM-IF1 must be converted to uniform percentiles or z-scores before multi-criteria ranking.
3. **DGIF Integration Hook:**
   - In Phase 3E, DGIF will guide sequence sampling using property discriminator gradients. The orchestrator must provide an interception point where latent embeddings or logits can be steered.

---

## 12. Recommended Implementation Sequence for Phase 3D

1. **Phase 3D.1 (Current):** Unified architecture audit (completed and documented).
2. **Phase 3D.2:** Implement `BaseInverseFoldingAdapter` contract and adapter facades in `sequence_generation/common/`.
3. **Phase 3D.3:** Implement `orchestration/` package (`AdapterRegistry`, `CandidateAggregator`, `UnifiedInverseFoldingOrchestrator`).
4. **Phase 3D.4:** Automated integration testing and comparative multi-model benchmark on 1L2Y.
5. **Phase 3D.5:** Phase 3D Git finalization and review.
