# REST API CONTRACTS & SPECIFICATIONS

## 1. API Architecture Overview

The backend exposes a RESTful API built on **FastAPI** with structured JSON payloads, Pydantic validation, explicit HTTP status codes, and comprehensive error handling.

Base URL prefix: `/api/v1`

---

## 2. Endpoints

### 2.1 Target Structure Ingestion

#### `POST /api/v1/structures/upload`
Uploads a target PDB file for inspection and chain extraction.

- **Request**: Multipart form-data with field `file` (`.pdb`).
- **Response** (`200 OK`):
```json
{
  "structure_id": "struct_9f8a1b2c",
  "filename": "target_protein.pdb",
  "available_chains": ["A", "B"],
  "chain_summaries": {
    "A": {
      "sequence_length": 154,
      "num_residues": 154,
      "has_missing_backbone": false
    },
    "B": {
      "sequence_length": 150,
      "num_residues": 148,
      "has_missing_backbone": true
    }
  }
}
```

#### `GET /api/v1/structures/{structure_id}/inspect?chain_id=A`
Performs comprehensive backbone validation on the selected chain.

- **Response** (`200 OK`):
```json
{
  "structure_id": "struct_9f8a1b2c",
  "chain_id": "A",
  "sequence": "MKTVRQERLKSIVRILERSKEPVSGAQLAEELSVSRQVIVQDIAYLRSLGYNIVATPRGYVLAGG",
  "sequence_length": 65,
  "validation_passed": true,
  "missing_residues": [],
  "missing_backbone_atoms": {},
  "warnings": []
}
```

---

### 2.2 Design Job Orchestration

#### `POST /api/v1/jobs`
Initializes a new comparative design job.

- **Request Body**:
```json
{
  "structure_id": "struct_9f8a1b2c",
  "selected_chain": "A",
  "generation_config": {
    "num_candidates_per_ordinary_model": 10,
    "temperature": 0.2,
    "dgif_config": {
      "num_candidates": 10,
      "thermostability_weight": 1.0,
      "solubility_weight": 1.0,
      "step_size": 0.1
    }
  },
  "enable_structure_prediction": false
}
```

- **Response** (`202 Accepted`):
```json
{
  "job_id": "job_e71d3a44",
  "status": "QUEUED",
  "created_at": "2026-11-03T10:45:00Z",
  "estimated_time_seconds": 90
}
```

#### `GET /api/v1/jobs/{job_id}/status`
Polls live job execution status across all pipeline stages.

- **Response** (`200 OK`):
```json
{
  "job_id": "job_e71d3a44",
  "status": "IN_PROGRESS",
  "progress_percentage": 65,
  "stages": {
    "pdb_processing": {"status": "COMPLETED", "duration_seconds": 0.4},
    "ordinary_generation": {
      "status": "COMPLETED",
      "models": {
        "proteinsolver": {"status": "COMPLETED", "candidates_generated": 10},
        "proteinmpnn": {"status": "COMPLETED", "candidates_generated": 10},
        "esmif1": {"status": "COMPLETED", "candidates_generated": 10}
      }
    },
    "dgif_guided_generation": {"status": "IN_PROGRESS", "candidates_generated": 6},
    "sequence_validation": {"status": "PENDING"},
    "property_prediction": {"status": "PENDING"},
    "multi_objective_optimization": {"status": "PENDING"},
    "structure_prediction": {"status": "SKIPPED"},
    "structure_evaluation": {"status": "PENDING"}
  },
  "requires_user_approval": false
}
```

---

### 2.3 Candidate Retrieval & Analytics

#### `GET /api/v1/jobs/{job_id}/candidates`
Retrieves the deduplicated candidate collection with provenance and property scores.

- **Query Parameters**:
  - `pareto_only`: boolean (optional, default `false`)
  - `min_solubility`: float (optional)
  - `min_thermostability`: float (optional)
  - `source_model`: string (optional, e.g. `proteinmpnn`)
- **Response** (`200 OK`):
```json
{
  "job_id": "job_e71d3a44",
  "total_candidates": 35,
  "unique_candidates": 28,
  "candidates": [
    {
      "candidate_id": "cand_a1b2c3d4",
      "sequence": "MKTVRQERLKSIVRILERSKEPVSGAQLAEELSVSRQVIVQDIAYLRSLGYNIVATPRGYVLAGG",
      "sequence_length": 65,
      "source_models": ["proteinmpnn", "esmif1"],
      "generation_types": ["ordinary"],
      "generation_provenance": [
        {
          "model_name": "proteinmpnn",
          "generation_type": "ordinary",
          "raw_score": 0.84,
          "generation_parameters": {"temperature": 0.2},
          "timestamp": "2026-11-03T10:45:12Z"
        },
        {
          "model_name": "esmif1",
          "generation_type": "ordinary",
          "raw_score": -1.21,
          "generation_parameters": {"temperature": 0.2},
          "timestamp": "2026-11-03T10:45:25Z"
        }
      ],
      "model_scores": {
        "proteinmpnn": 0.84,
        "esmif1": -1.21
      },
      "validation_status": "valid",
      "duplicate_status": true,
      "occurrence_count": 2,
      "property_predictions": {
        "thermostability_score": 78.4,
        "thermostability_predictor": "ThermostabilityCNN_v1",
        "solubility_score": 0.82,
        "solubility_predictor": "ProteinSolNet_v1",
        "is_mock": false
      },
      "pareto_status": "pareto_optimal",
      "pareto_rank": 1,
      "structural_metrics": {
        "aligned_rmsd": 1.12,
        "tm_score": 0.91,
        "mean_plddt": 88.5,
        "is_mock": false
      }
    }
  ]
}
```

---

### 2.4 Multi-Objective Pareto Analysis

#### `GET /api/v1/jobs/{job_id}/pareto`
Returns the Pareto frontier coordinates, non-dominated trade-offs, and 2D scatter plot data points.

- **Response** (`200 OK`):
```json
{
  "job_id": "job_e71d3a44",
  "num_pareto_optimal": 7,
  "pareto_front": [
    {
      "candidate_id": "cand_a1b2c3d4",
      "thermostability": 78.4,
      "solubility": 0.82,
      "source_models": ["proteinmpnn", "esmif1"],
      "generation_types": ["ordinary"]
    },
    {
      "candidate_id": "cand_e5f6g7h8",
      "thermostability": 84.1,
      "solubility": 0.74,
      "source_models": ["dgif_guided"],
      "generation_types": ["dgif_guided"]
    }
  ],
  "dominated_candidates_count": 21
}
```

---

### 2.5 Hardware & Resource Management

#### `GET /api/v1/system/hardware`
Queries active GPU hardware, VRAM, and RAM availability.

- **Response** (`200 OK`):
```json
{
  "gpu_available": true,
  "gpu_device_name": "NVIDIA GeForce RTX 3080",
  "gpu_total_memory_gb": 10.0,
  "gpu_free_memory_gb": 8.4,
  "cpu_cores": 16,
  "system_ram_gb": 32.0,
  "system_free_ram_gb": 18.2
}
```

#### `POST /api/v1/system/hardware-approval`
Submits user approval or rejection for expensive computations (e.g., ColabFold or downloading weights $> 100$ MB).

- **Request Body**:
```json
{
  "task_id": "task_af2_prediction",
  "approval_granted": true,
  "execution_mode": "local_gpu"
}
```

- **Response** (`200 OK`):
```json
{
  "task_id": "task_af2_prediction",
  "status": "APPROVED",
  "resumed": true
}
```
