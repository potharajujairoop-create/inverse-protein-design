# Stage 2B – Step 3: Baseline Sequence-Generation API Documentation

## 1. Overview
The Baseline Sequence-Generation API connects the Structure Intake and Preprocessing API (`/api/structure`) to the unified inverse-folding generation pipeline. It enables automated, multi-model candidate sequence design using three canonical deep learning architectures:

1. **ProteinSolver** (Graph Neural Network)
2. **ProteinMPNN** (Message Passing Neural Network)
3. **ESM-IF1** (Invariant Geometric Transformer)

Every generation request executes all three models sequentially on the preprocessed structure chain without requiring model selection from the client.

---

## 2. API Endpoints

### 2.1. Trigger Baseline Generation
- **Route:** `POST /api/generation/baseline`
- **Status Code:** `200 OK` (or `400 Bad Request`, `404 Not Found`, `500 Internal Server Error`)
- **Summary:** Executes ProteinSolver, ProteinMPNN, and ESM-IF1, aggregates generated candidates, and performs exact-sequence deduplication while preserving model provenance.

#### Request Schema (`BaselineGenerationRequest`)
```json
{
  "structure_id": "struct_a1b2c3d4e5f6",
  "selected_chain_id": "A",
  "model_index": 0,
  "num_sequences_per_model": 1,
  "temperature": 1.0,
  "seed": 42,
  "fixed_positions": null
}
```

| Field | Type | Required | Default | Description |
| :--- | :--- | :--- | :--- | :--- |
| `structure_id` | `string` | Yes | — | Unique identifier of uploaded and preprocessed structure |
| `selected_chain_id` | `string` | No | `null` | Chain to design sequences for (defaults to preprocessed chain) |
| `model_index` | `integer` | No | `0` | Target structure model index (must match preprocessed model) |
| `num_sequences_per_model` | `integer` | No | `1` | Sequences generated per model ($1 \le N \le 100$) |
| `temperature` | `float` | No | `1.0` | Sampling temperature for probability distribution ($0.01 \le T \le 5.0$) |
| `seed` | `integer` | No | `null` | Random seed for deterministic reproducibility |
| `fixed_positions` | `list[int]` | No | `null` | 0-indexed positions constrained to native amino acids |

#### Response Schema (`BaselineGenerationResponse`)
```json
{
  "generation_id": "gen_f8c12a4b3d90",
  "structure_id": "struct_a1b2c3d4e5f6",
  "selected_chain": "A",
  "model_index": 0,
  "target_sequence": "NLYIQWLKDGGPSSGRPPPS",
  "target_sequence_length": 20,
  "overall_status": "success",
  "total_candidates_generated": 3,
  "unique_candidates_count": 2,
  "duplicate_candidates_count": 1,
  "candidates": [
    {
      "candidate_id": "cand_a19f2c3d4e5b",
      "sequence": "NLYIQWLKDGGPSSGRPPPS",
      "sequence_length": 20,
      "source_models": ["proteinsolver", "proteinmpnn"],
      "generation_types": ["ordinary"],
      "duplicate_status": true,
      "occurrence_count": 2,
      "model_scores": {
        "proteinsolver": 1.42,
        "proteinmpnn": 0.88
      },
      "generation_provenance": [
        {
          "model_name": "proteinsolver",
          "generation_type": "ordinary",
          "raw_score": 1.42,
          "generation_parameters": {
            "temperature": 1.0,
            "seed": 42,
            "structure_id": "struct_a1b2c3d4e5f6"
          },
          "timestamp": "2026-11-11T23:00:00.000000Z"
        },
        {
          "model_name": "proteinmpnn",
          "generation_type": "ordinary",
          "raw_score": 0.88,
          "generation_parameters": {
            "temperature": 1.0,
            "seed": 42,
            "structure_id": "struct_a1b2c3d4e5f6"
          },
          "timestamp": "2026-11-11T23:00:01.000000Z"
        }
      ],
      "validation_status": "valid",
      "validation_error": null
    }
  ],
  "model_execution_summaries": {
    "proteinsolver": {
      "model_name": "proteinsolver",
      "status": "success",
      "is_compatible": true,
      "num_candidates_generated": 1,
      "device_used": "cpu",
      "execution_time_seconds": 0.4215,
      "error_type": null,
      "error_message": null,
      "native_score_names": ["pseudo_perplexity", "mean_log_prob"]
    },
    "proteinmpnn": {
      "model_name": "proteinmpnn",
      "status": "success",
      "is_compatible": true,
      "num_candidates_generated": 1,
      "device_used": "cpu",
      "execution_time_seconds": 0.1582,
      "error_type": null,
      "error_message": null,
      "native_score_names": ["nll_score", "sequence_recovery"]
    },
    "esmif1": {
      "model_name": "esmif1",
      "status": "success",
      "is_compatible": true,
      "num_candidates_generated": 1,
      "device_used": "cpu",
      "execution_time_seconds": 1.8491,
      "error_type": null,
      "error_message": null,
      "native_score_names": ["ll_fullseq", "ll_withcoord", "perplexity"]
    }
  },
  "timestamp": "2026-11-11T23:00:02.123456Z"
}
```

---

### 2.2. Retrieve Generation Run
- **Route:** `GET /api/generation/{generation_id}`
- **Status Code:** `200 OK` (or `404 Not Found`)
- **Summary:** Retrieves previously generated candidates and execution telemetry using the run ID.

---

## 3. Architecture & Execution Flow

```mermaid
flowchart TD
    Client["API Client / Frontend"] -->|POST /api/generation/baseline| GenRouter["backend/api/generation.py"]
    GenRouter --> GenService["backend/services/generation_service.py"]
    GenService -->|get_internal_processed_result| StructService["backend/services/structure_service.py"]
    StructService -->|ProcessedStructureResult| GenService
    GenService -->|Sequential CPU Execution| Orchestrator["UnifiedInverseFoldingOrchestrator"]
    
    subgraph MultiModelExecution ["Sequential Model Pipeline"]
        Orchestrator --> PS["1. ProteinSolver (GNN)"]
        PS --> MPNN["2. ProteinMPNN (MPNN)"]
        MPNN --> ESM["3. ESM-IF1 (Geometric Transformer)"]
    end
    
    MultiModelExecution -->|OrchestrationResult| Aggregator["CandidateAggregator"]
    Aggregator -->|Deduplicate & Merge Provenance| GenService
    GenService -->|Cache Result & Return 200 OK| GenRouter
    GenRouter --> Client
```

---

## 4. Key Scientific and Architectural Principles

### 4.1. Automatic Three-Generator Invocation
There is no model selector. All generation calls dispatch ProteinSolver, ProteinMPNN, and ESM-IF1 in sequence. Sequential execution avoids host RAM spikes and keeps peak memory bounded on CPU-only hosts.

### 4.2. Exact Deduplication and Provenance Preservation
When two or more generators sample identical amino-acid sequences:
- A single canonical `CandidateRecord` is retained.
- `duplicate_status` is marked `True`.
- `occurrence_count` increments.
- `source_models` lists all participating models (e.g. `["proteinsolver", "proteinmpnn"]`).
- `generation_provenance` retains an unmutated `ModelProvenanceRecord` for every generation event, capturing timestamps, parameters, and individual model scores.

### 4.3. Native Score Preservation
Scores from different inverse-folding algorithms have fundamentally different probabilistic formulations and must **never** be averaged or blended into an artificial unified score:
- **ProteinSolver:** Native pseudo-perplexity ($\sim 1.0 - 5.0$) where lower values denote higher graph-likelihood.
- **ProteinMPNN:** Negative Log-Likelihood (NLL) per residue where lower values denote higher conditional probability.
- **ESM-IF1:** Sequence Log-Likelihood (`ll_fullseq`) where higher (less negative) values denote better structural compatibility.
The API preserves raw scores under `model_scores[model_name]`.

### 4.4. Fault Isolation & Partial Success
- If **one generator fails** (e.g., due to coordinate incompatibility or memory exhaustion) while others succeed:
  - The API returns HTTP 200 with `overall_status="partial_success"`.
  - Candidates from surviving generators are returned.
  - The failed generator's summary records `status="failed"` and its error description.
- If **all generators fail**:
  - The API returns HTTP 500 with a detailed error message citing the failed generators.
  - No empty or fabricated "success" response is returned.

### 4.5. Hardware & Device Reporting
All baseline wrappers report the actual device used during computation (`device_used="cpu"`). Silent fallback from CUDA to CPU is strictly prohibited by adapter contracts.

---

## 5. Current Limitations
1. **In-Memory Storage:** Generation runs and candidate records are cached in Python dictionaries (`self._generation_results`). State does not persist across backend restarts and is not shared across multi-process workers without a persistent database.
2. **Synchronous Execution:** Long-running sampling jobs (e.g., $N > 20$ sequences on CPU for large proteins $> 300$ residues) will hold HTTP connections until completion. Future phases will introduce background worker queues.
3. **Baseline Only:** DGIF guidance and structure prediction remain separate downstream stages.
