# Stage 2B – Step 7E – Milestone 1C: Remaining Persistence Architecture and Schema Discovery Audit

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Audit Date:** 2026-11-16  
**Audit Nature:** Strictly Read-Only Architecture and Schema Discovery Audit  

---

## 1. Executive Summary

Milestone 1B successfully established the foundational persistence architecture for the Inverse Protein Design Platform (IPDP-2), implementing:
- SQLAlchemy 2.0+ engine configuration with WAL mode, foreign keys, and a 30.0-second busy timeout.
- Clean context-managed session lifecycle (`session_scope()`) with explicit transaction boundaries and rollback safety.
- Initial Alembic migration infrastructure (`alembic.ini`, batch mode `render_as_batch=True`, initial revision `5b6a8b1d5927`).
- Relational schema and flush-only repositories for sequence generations (`generations`), deduplicated candidates (`candidates`), and multi-model generation provenance (`generation_candidates`).
- Cryptographic SHA-256 sequence integrity, candidate ID format checks (`cand_{sha256}`), and fail-closed sequence equality checks on candidate lookup.
- A conventional repository return contract: `CandidateRepository.create_or_get(sequence_text) -> Tuple[CandidateModel, bool]`.

The current milestone discovery audit evaluates the remaining durable persistence requirements of IPDP-2:
1. **Protein Structural Predictions:** Storing in silico 3D coordinate prediction jobs (ESMFold, ColabFold, local/mock predictors), confidence metrics (mean pLDDT, per-residue pLDDT, PAE matrices), and links to generated coordinate artifacts (PDB/mmCIF).
2. **Structural Evaluation Results:** Persisting rigid-body structural superposition metrics (aligned C-alpha RMSD, the platform's fixed-alignment TM-like score, sequence identity, coordinate coverage) comparing predicted candidate structures against target reference structures.
3. **Protein Property Predictions:** Persisting candidate-level biophysical property estimates (thermostability via TmProt in °C, solubility via NetSolP in [0.0, 1.0]), execution provenance, prediction status, and model metadata.
4. **Historical Provenance & Retention:** Ensuring that multiple prediction attempts, multi-model evaluations, alternative reference targets, and model version upgrades are recorded as immutable history without silent overwriting.

This audit establishes the concrete relational schema, foreign key relationships, constraint architecture, artifact storage strategy, and migration sequence required to implement Milestone 1C safely and incrementally.

---

## 2. Audit of Existing Persistence Foundation

### 2.1 Engine, Session, and Database Configuration
Located in `backend/persistence/config.py` and `backend/persistence/session.py`:
- **Database Engine:** SQLite database accessed via SQLAlchemy 2.0+ engine.
- **Default Database Path:** Resolved relative to project root: `PROJECT_ROOT / "data" / "ipdp.db"`, overrideable via `IPDP_DATABASE_URL` environment variable.
- **Connection PRAGMAs:** Configured on engine connection pool checkout via event listeners:
  - `PRAGMA foreign_keys = ON;` (mandatory foreign key constraint enforcement).
  - `PRAGMA journal_mode = WAL;` (Write-Ahead Logging for non-blocking concurrent readers).
  - `PRAGMA busy_timeout = 30000;` (30.0-second queue timeout preventing immediate lock contention errors).
- **Session Management:** `session_scope()` context manager provides atomic transaction boundaries. It commits on clean exit, rolls back on exception, and automatically closes the session.
- **Repository Pattern:** `BaseRepository`, `CandidateRepository`, and `GenerationRepository` enforce **flush-only** semantics (`self._session.flush()`). Repositories never commit transactions prematurely; transaction commitment is strictly owned by the caller.

### 2.2 Accepted Table Definitions (Milestone 1B)

#### 1. Table `generations`
Represents multi-model sequence generation batch runs:
- `generation_id` (`VARCHAR(64)`, PK, NOT NULL)
- `prompt_source` (`VARCHAR(64)`, NOT NULL) — target backbone structure or sequence prompt
- `status` (`VARCHAR(32)`, NOT NULL) — check constraint `chk_gen_status` enforces `IN ('pending', 'running', 'completed', 'failed')`
- `total_candidates` (`INTEGER`, NOT NULL) — check constraint `chk_gen_total` enforces `>= 0`
- `created_at` (`DATETIME`, NOT NULL)
- `updated_at` (`DATETIME`, NOT NULL)

#### 2. Table `candidates`
Represents deduplicated, immutable protein sequence entities:
- `candidate_id` (`VARCHAR(72)`, PK, NOT NULL) — format: `cand_{sha256}`
- `sequence_sha256` (`VARCHAR(64)`, UNIQUE, NOT NULL) — lowercase hex digest
- `sequence_text` (`TEXT`, NOT NULL) — canonical 20-amino-acid sequence
- `sequence_length` (`INTEGER`, NOT NULL)
- `created_at` (`DATETIME`, NOT NULL)
- **Check Constraints:**
  - `chk_cand_id_format`: `candidate_id = ('cand_' || sequence_sha256)`
  - `chk_cand_sha256_format`: `length(sequence_sha256) = 64 AND NOT (sequence_sha256 GLOB '*[^0-9a-f]*')`
  - `chk_cand_seq_len`: `sequence_length > 0 AND sequence_length = length(sequence_text)`
- **Index:** `idx_candidates_length` on `(sequence_length)`

#### 3. Table `generation_candidates`
Represents the provenance of an individual candidate generation event:
- `provenance_id` (`VARCHAR(64)`, PK, NOT NULL)
- `generation_id` (`VARCHAR(64)`, FK $\to$ `generations.generation_id ON DELETE CASCADE`, NOT NULL)
- `candidate_id` (`VARCHAR(72)`, FK $\to$ `candidates.candidate_id ON DELETE CASCADE`, NOT NULL)
- `generator_name` (`VARCHAR(64)`, NOT NULL) — e.g., `'proteinmpnn'`, `'esmif1'`, `'proteinsolver'`
- `attempt_number` (`INTEGER`, NOT NULL) — check constraint `chk_gen_cand_attempt` enforces `>= 1`
- `model_name` (`VARCHAR(64)`, NOT NULL)
- `model_version` (`VARCHAR(32)`, NOT NULL)
- `temperature` (`FLOAT`, nullable) — check constraint `chk_gen_cand_temp` enforces `IS NULL OR temperature >= 0.0`
- `seed` (`BIGINT`, nullable)
- `score` (`FLOAT`, nullable)
- `raw_metadata` (`JSON`, nullable)
- `created_at` (`DATETIME`, NOT NULL)
- **Unique Constraint:** `uq_generation_candidate_provenance` on `(generation_id, candidate_id, generator_name, attempt_number)`
- **Index:** `idx_gen_cand_lookup` on `(candidate_id, generation_id)`

### 2.3 Migration State
- **Alembic Configuration:** `alembic.ini` points to `backend/persistence/migrations` with `path_separator = os`.
- **Environment:** `backend/persistence/migrations/env.py` binds dynamically to `get_database_url()` and enables `render_as_batch=True` on `context.configure()` for safe SQLite table restructuring.
- **Initial Revision:** `5b6a8b1d5927` (`initial_sqlite_schema.py`) encapsulates all three initial tables. Schema parity between ORM metadata and migration was verified as 100% identical.

---

## 3. Structural Prediction Persistence Discovery

### 3.1 Existing Implementation Architecture
Structure prediction in IPDP-2 is implemented across several components:
- `structure_prediction/models.py`: Defines core data contracts (`StructurePredictionRequest`, `StructurePredictionResult`, `ConfidenceMetadata`, `PAEResidueMappingEntry`).
- `structure_prediction/manager.py`: `StructurePredictionManager` orchestrates prediction workflows, manages adapters, performs cache lookups, and coordinates batch imports.
- `structure_prediction/remote_adapter.py`: `RemoteStructurePredictionAdapter` handles external and Colab GPU prediction execution.
- `structure_prediction/prediction_cache.py`: An existing standalone SQLite cache engine (`StructurePredictionCache`) that previously operated out-of-band in a separate file (`prediction_cache.db`).
- `backend/services/structure_service.py` & `backend/services/colab_service.py`: Coordinates uploaded structures, chain selections, and batch bundle downloads.

### 3.2 Key Findings
1. **Prediction Submission & Candidate Identity:**
   - Predictions are requested via `StructurePredictionRequest` using `candidate_id`, `input_sequence`, and `sequence_sha256`.
   - The sequence is strictly validated against the 20 canonical amino acids without padding, truncation, or silent mutation.
2. **Multiple Predictions Per Candidate:**
   - A single candidate sequence can be folded by multiple predictors (e.g., ESMFold vs ColabFold/AlphaFold2).
   - A single candidate can be folded multiple times using different prediction parameters (e.g. number of recycles, relaxation enabled/disabled, random seeds).
   - Therefore, a candidate MUST have a one-to-many relationship with structural predictions: `Candidate (1) → (N) Structure Predictions`. Accidental unique constraints on `candidate_id` alone must be strictly avoided.
3. **Execution Status & Diagnostics:**
   - Status transitions follow `PredictionStatus`: `pending`, `running`, `completed`, `failed`, `cancelled`.
   - Completed predictions require an output structure file path (`.pdb` or `.mmcif`) and format specification.
   - Failed predictions require error messages and warnings to be recorded.
4. **Confidence Representation:**
   - **pLDDT:** Global mean pLDDT (float in $[0.0, 100.0]$), per-residue pLDDT array, and pLDDT source (`b_factor`, `separate_file`, `direct_output`).
   - **PAE:** Optional Predicted Aligned Error matrix path, indexing convention (`candidate_sequence` vs `structure_residue_order`), and biological mapping metadata (`PAEResidueMappingEntry`).
   - **Provenance Tier:** `ConfidenceProvenance`: `adapter_verified`, `user_declared`, or `unverified`.
5. **Physical Coordinate Storage:**
   - Generated structures are stored on the filesystem as PDB or mmCIF files (e.g., `results/predicted_structures/<candidate_id>.pdb` or cache directory `structures/<cache_key>/`).
   - The database must store the relative path to the structure file, the file format, and the cryptographic `structure_file_sha256` hash to detect tampering or accidental file deletion.

### 3.3 Proposed Minimal Record for `structure_predictions`
A persistent `structure_predictions` table must capture:
- `prediction_id`: Unique identifier (UUID or deterministic `pred_{hash}`).
- `candidate_id`: Foreign key referencing `candidates.candidate_id`.
- `predictor_name`: Canonical predictor string (e.g. `'esmfold'`, `'colabfold'`).
- `predictor_version`: Software version string.
- `checkpoint_version`: Pinned weights/checkpoint identifier.
- `status`: Execution status (`pending`, `running`, `completed`, `failed`, `cancelled`).
- `prediction_parameters`: Serialized JSON object recording inference options (recycles, relaxation, seed).
- `output_structure_path`: Relative filesystem path to generated PDB/mmCIF file.
- `output_structure_format`: `'pdb'` or `'mmcif'`.
- `structure_file_sha256`: 64-character lowercase hexadecimal hash of the structure file.
- `mean_plddt`: Global mean pLDDT score ($0.0 \le \text{pLDDT} \le 100.0$).
- `confidence_provenance`: Verification tier (`adapter_verified`, `user_declared`, `unverified`).
- `has_pae`: Boolean flag indicating PAE matrix availability.
- `pae_matrix_path`: Optional relative path to PAE matrix file.
- `is_mock`: Boolean quarantine flag indicating whether a synthetic test double was used.
- `error_message`: Failure explanation if status is `failed`.
- `warnings_json`: Serialized JSON array of diagnostic warnings.
- `created_at` & `completed_at`: UTC timestamps.

---

## 4. Structural Evaluation Persistence Discovery

### 4.1 Existing Implementation Architecture
Structural evaluation is implemented in `structure_evaluation/`:
- `structure_evaluation/models.py`: Defines evaluation models (`StructuralComparisonResult`, `SuperpositionResult`, `FixedAlignmentTMScoreResult`, `ResidueAlignmentResult`).
- `structure_evaluation/comparison.py`: `StructuralComparator` performs pairwise sequence alignment, Kabsch coordinate superposition, and metric computation.
- `structure_evaluation/superposition.py`: Performs SVD-based Kabsch rigid-body optimal rotation and translation.
- `structure_evaluation/tm_score.py`: Computes the target-length normalized fixed-alignment TM-like score.
- `backend/services/evaluation_service.py`: Coordinates batch evaluation of predicted candidate structures against target structures for a generation.

### 4.2 Key Findings and Metric Definitions
1. **Aligned C-alpha RMSD (`ca_rmsd_angstrom`):**
   - Root Mean Square Deviation of aligned C-alpha atomic coordinates in Ångströms after optimal rigid-body Kabsch superposition.
   - Non-negative finite float ($\text{RMSD} \ge 0.0$).
2. **Fixed-Alignment TM-like Score (`fixed_alignment_tm_score`):**
   - **CRITICAL METHODOLOGICAL DISTINCTION:** The implemented metric is a **fixed-alignment TM-like score**, calculated across the static pairwise sequence alignment using the standard TM distance scale:
     $$d_0(L_{target}) = 1.24 \sqrt[3]{L_{target} - 15} - 1.8$$
     $$\text{Score} = \frac{1}{L_{target}} \sum_{i=1}^{N_{pairs}} \frac{1}{1 + \left(\frac{d_i}{d_0}\right)^2}$$
   - **It is NOT standard TM-score or TM-align.** TM-align uses dynamic programming with heuristic residue pair iteration to maximize the score independently of sequence alignment. In contrast, IPDP-2 evaluates structural fidelity strictly based on the biological residue correspondence established by sequence alignment.
   - Values are strictly bounded in $[0.0, 1.0]$.
3. **Reference vs Predicted Structure Relationship:**
   - Evaluation requires two structures: a **reference structure** (the target backbone/prompt, e.g. `'1L2Y_A'`) and a **predicted structure** (the 3D model generated for a candidate).
   - A single predicted structure can be evaluated against multiple different reference structures (e.g. wild-type, alternative conformational states, homologous templates).
   - Therefore, the relationship is: `Structure Prediction (1) → (N) Structural Evaluations`.
4. **Historical Evaluation Preservation:**
   - If evaluation algorithms, parameters, or reference structures are updated, previous evaluation records must remain intact.
   - Historical records must not be overwritten in place; each evaluation represents an immutable scientific observation.

### 4.3 Proposed Minimal Record for `structural_evaluations`
A persistent `structural_evaluations` table must capture:
- `evaluation_id`: Unique identifier (UUID or deterministic `eval_{hash}`).
- `prediction_id`: Foreign key referencing `structure_predictions.prediction_id`.
- `target_structure_id`: Identifier of the reference/target structure.
- `target_chain_id`: Reference chain identifier (e.g. `'A'`).
- `candidate_chain_id`: Candidate structure chain identifier (e.g. `'A'`).
- `evaluation_status`: Status (`'completed'`, `'failed'`, `'skipped'`).
- `ca_rmsd_angstrom`: Aligned C-alpha RMSD in Ångströms ($\ge 0.0$). Nullable on failure.
- `fixed_alignment_tm_score`: Fixed-alignment TM-like score ($0.0 \le \text{score} \le 1.0$). Nullable on failure.
- `d0_angstrom`: Distance scale factor $d_0$ in Ångströms ($> 0.0$).
- `sequence_identity`: Pairwise sequence identity fraction ($0.0 \le \text{identity} \le 1.0$).
- `valid_coordinate_pair_count`: Number of evaluated C-alpha atom pairs ($\ge 0$).
- `target_coordinate_coverage`: Fraction of target residues with resolved 3D coordinates ($0.0 \le \text{coverage} \le 1.0$).
- `candidate_coordinate_coverage`: Fraction of candidate residues with resolved 3D coordinates ($0.0 \le \text{coverage} \le 1.0$).
- `superposition_geometry_valid`: Boolean indicating whether cross-covariance was non-degenerate.
- `is_mock`: Quarantine flag indicating if target or candidate was a mock.
- `error_message`: Failure explanation if status is `'failed'`.
- `warnings_json`: Serialized JSON array of comparison warnings.
- `rotation_translation_json`: Optional JSON storing optimal $3\times3$ rotation matrix and translation vector.
- `created_at`: UTC timestamp of evaluation.

---

## 5. Property Prediction Persistence Discovery

### 5.1 Thermostability (TmProt) Discovery
- **Implementation:** `property_prediction/thermostability/` (`batch_exporter.py`, `batch_importer.py`, `schemas.py`).
- **Model Identity:** Pinned upstream model `loschmidt/TmProt` (adapter revision `02d4c12b39ffae8a6cde64a401210390ea9cb23f`) on base model `facebook/esm2_t33_650M_UR50D` (revision `08e4846e537177426273712802403f7ba8261b6c`).
- **Predicted Quantity:** Predicted melting temperature ($T_m$) in degrees Celsius (°C).
- **Measurement Units:** Strictly `'°C'`.
- **Scientific Caveat:** In silico computational estimate. Upstream benchmark evaluations demonstrate significant generalization error ($\text{RMSE} \approx 14\text{--}15^\circ\text{C}$, near-zero or negative $R^2$) on non-proteomics non-homologous enzyme benchmarks. Predictions must never be represented as experimentally measured assay data.
- **Sequence Constraints:** Upstream tokenization uses max length 512. Accounting for ESM2 `<s>` and `</s>` delimiter tokens, sequences longer than 510 residues undergo silent truncation upstream unless rejected. IPDP-2 enforces an effective untruncated limit of 510 residues.

### 5.2 Solubility (NetSolP) Discovery
- **Implementation:** `property_prediction/solubility/` (`netsolp_adapter.py`, `netsolp_runner.py`, `provenance.py`).
- **Model Identity:** NetSolP-1.0 (`tvinet/NetSolP-1.0@PredictionServer`).
- **Output Fields:**
  - `predicted_solubility`: Primary scalar probability score in $[0.0, 1.0]$.
  - `predicted_usability`: Optional auxiliary score in $[0.0, 1.0]$ representing protein expression/usability.
- **Scientific Caveat:** NetSolP predicts binary solubility propensity in an E. coli expression context. It is **not** a universal thermodynamic solubility measurement (such as equilibrium solubility in mg/mL or free energy of solvation).
- **Model Variants:** Supported variants include `ESM1b` (default), `ESM12`, and `Distilled`, each with distinct neural network checkpoints and checkpoint SHA-256 hashes.
- **Inference Modes:** Real Python runner execution vs quarantined mock test runner.

### 5.3 Multiple Predictions & Re-Evaluation Support
- **Multiplicity:** A candidate sequence can be evaluated multiple times for thermostability (e.g. testing different model revisions or batch runs) and multiple times for solubility (e.g. comparing `ESM1b` against `ESM12` or `Distilled`).
- **Independence:** Thermostability and solubility evaluations are fully decoupled; failure or delay in one predictor does not block the other.
- **History Preservation:** Re-running a property prediction must append a new prediction record rather than overwriting existing records, preserving model version comparison history.

### 5.4 Proposed Minimal Record for `property_predictions`
A persistent `property_predictions` table must capture:
- `property_prediction_id`: Unique identifier (UUID or deterministic `ppred_{hash}`).
- `candidate_id`: Foreign key referencing `candidates.candidate_id`.
- `prediction_type`: Target property category (`'thermostability'` or `'solubility'`).
- `predictor_name`: Canonical predictor identifier (e.g. `'TmProt'`, `'NetSolP'`).
- `predictor_version`: Semantic version or pinned release tag.
- `model_variant`: Variant identifier (e.g. `'ESM1b'`, `'ESM12'`, `'Distilled'`, `'esm2_t33'`).
- `checkpoint_version`: Pinned checkpoint identifier or commit SHA.
- `status`: Execution status (`'predicted'`, `'failed'`, `'skipped'`).
- `raw_score`: Primary scalar prediction value. Finite float:
  - For solubility: $0.0 \le \text{raw\_score} \le 1.0$.
  - For thermostability: predicted $T_m$ in °C (finite float).
- `normalized_score`: Optional calibrated score ($0.0 \le \text{normalized\_score} \le 1.0$).
- `auxiliary_score`: Optional secondary score (e.g. NetSolP `predicted_usability` in $[0.0, 1.0]$).
- `units`: Measurement units (`'°C'` for TmProt, `'dimensionless'` for NetSolP, nullable).
- `higher_is_better`: Boolean indicating optimization polarity (`True` for both $T_m$ and solubility).
- `method_category`: `'computational_ml'` or `'computational_heuristic'`.
- `is_mock`: Boolean quarantine flag indicating if generated by a test double.
- `is_computational`: Strictly `TRUE`.
- `is_experimental`: Strictly `FALSE`.
- `error_message`: Sanitized error description if failed.
- `execution_metadata`: Serialized JSON object recording device, python version, checkpoint hashes.
- `created_at`: UTC timestamp.

---

## 6. Proposed Entity Relationship Architecture

### 6.1 Architectural Principles
1. **Preserve Accepted Candidate Identity:** The existing `candidates` table (`candidate_id = 'cand_' || sequence_sha256`) remains the single authoritative root for sequence identity. No second sequence registry is introduced.
2. **Direct Candidate Linkage for Properties & Structure:** Both `property_predictions` and `structure_predictions` reference `candidates.candidate_id` directly, because biophysical property prediction and 3D folding operate on amino acid sequences, regardless of which generation batch or inverse-folding model generated them.
3. **Structural Evaluations Link to Structure Predictions:** `structural_evaluations` references `structure_predictions.prediction_id` directly, because 3D evaluation metrics (C-alpha RMSD, fixed-alignment TM-like score) are mathematical comparisons of the predicted 3D coordinates produced by that specific prediction job against a target reference PDB.

### 6.2 Proposed Relationship Model (Mermaid ER Diagram)

```mermaid
erDiagram
    generations ||--o{ generation_candidates : "contains"
    candidates ||--o{ generation_candidates : "generated_in"
    candidates ||--o{ property_predictions : "evaluated_for"
    candidates ||--o{ structure_predictions : "folded_into"
    structure_predictions ||--o{ structural_evaluations : "evaluated_by"

    generations {
        varchar(64) generation_id PK
        varchar(64) prompt_source
        varchar(32) status
        integer total_candidates
        datetime created_at
        datetime updated_at
    }

    candidates {
        varchar(72) candidate_id PK
        varchar(64) sequence_sha256 UK
        text sequence_text
        integer sequence_length
        datetime created_at
    }

    generation_candidates {
        varchar(64) provenance_id PK
        varchar(64) generation_id FK
        varchar(72) candidate_id FK
        varchar(64) generator_name
        integer attempt_number
        varchar(64) model_name
        varchar(32) model_version
        float temperature
        bigint seed
        float score
        json raw_metadata
        datetime created_at
    }

    property_predictions {
        varchar(64) property_prediction_id PK
        varchar(72) candidate_id FK
        varchar(32) prediction_type
        varchar(64) predictor_name
        varchar(32) predictor_version
        varchar(64) model_variant
        varchar(64) checkpoint_version
        varchar(32) status
        float raw_score
        float normalized_score
        float auxiliary_score
        varchar(32) units
        boolean higher_is_better
        varchar(32) method_category
        boolean is_mock
        boolean is_computational
        boolean is_experimental
        text error_message
        json execution_metadata
        datetime created_at
    }

    structure_predictions {
        varchar(64) prediction_id PK
        varchar(72) candidate_id FK
        varchar(64) predictor_name
        varchar(32) predictor_version
        varchar(64) checkpoint_version
        varchar(32) status
        json prediction_parameters
        text output_structure_path
        varchar(16) output_structure_format
        varchar(64) structure_file_sha256
        float mean_plddt
        varchar(32) confidence_provenance
        boolean has_pae
        text pae_matrix_path
        boolean is_mock
        text error_message
        json warnings_json
        datetime created_at
        datetime completed_at
    }

    structural_evaluations {
        varchar(64) evaluation_id PK
        varchar(64) prediction_id FK
        varchar(64) target_structure_id
        varchar(16) target_chain_id
        varchar(16) candidate_chain_id
        varchar(32) evaluation_status
        float ca_rmsd_angstrom
        float fixed_alignment_tm_score
        float d0_angstrom
        float sequence_identity
        integer valid_coordinate_pair_count
        float target_coordinate_coverage
        float candidate_coordinate_coverage
        boolean superposition_geometry_valid
        boolean is_mock
        text error_message
        json warnings_json
        json rotation_translation_json
        datetime created_at
    }
```

---

## 7. Proposed Database Schema

### 7.1 Table: `property_predictions`

#### Purpose
Persists individual candidate biophysical property prediction records (thermostability via TmProt, solubility via NetSolP), preserving model parameters, versions, and failure diagnostics.

#### Proposed DDL
```sql
CREATE TABLE property_predictions (
    property_prediction_id VARCHAR(64) NOT NULL,
    candidate_id VARCHAR(72) NOT NULL,
    prediction_type VARCHAR(32) NOT NULL,
    predictor_name VARCHAR(64) NOT NULL,
    predictor_version VARCHAR(32) NOT NULL,
    model_variant VARCHAR(64),
    checkpoint_version VARCHAR(64),
    status VARCHAR(32) NOT NULL,
    raw_score FLOAT,
    normalized_score FLOAT,
    auxiliary_score FLOAT,
    units VARCHAR(32),
    higher_is_better BOOLEAN NOT NULL DEFAULT 1,
    method_category VARCHAR(32) NOT NULL DEFAULT 'computational_ml',
    is_mock BOOLEAN NOT NULL DEFAULT 0,
    is_computational BOOLEAN NOT NULL DEFAULT 1,
    is_experimental BOOLEAN NOT NULL DEFAULT 0,
    error_message TEXT,
    execution_metadata JSON,
    created_at DATETIME NOT NULL,
    PRIMARY KEY (property_prediction_id),
    FOREIGN KEY (candidate_id) REFERENCES candidates (candidate_id) ON DELETE RESTRICT,
    CONSTRAINT chk_ppred_status CHECK (status IN ('predicted', 'skipped', 'failed')),
    CONSTRAINT chk_ppred_type CHECK (prediction_type IN ('thermostability', 'solubility', 'melting_temperature')),
    CONSTRAINT chk_ppred_category CHECK (method_category IN ('computational_ml', 'computational_heuristic')),
    CONSTRAINT chk_ppred_computational CHECK (is_computational = 1 AND is_experimental = 0),
    CONSTRAINT chk_ppred_raw_score_status CHECK (
        (status = 'predicted' AND raw_score IS NOT NULL) OR
        (status IN ('failed', 'skipped') AND raw_score IS NULL)
    ),
    CONSTRAINT chk_ppred_solubility_range CHECK (
        prediction_type != 'solubility' OR status != 'predicted' OR (raw_score >= 0.0 AND raw_score <= 1.0)
    ),
    CONSTRAINT chk_ppred_usability_range CHECK (
        auxiliary_score IS NULL OR (auxiliary_score >= 0.0 AND auxiliary_score <= 1.0)
    )
);

CREATE INDEX idx_ppred_candidate ON property_predictions (candidate_id);
CREATE INDEX idx_ppred_lookup ON property_predictions (candidate_id, prediction_type, predictor_name);
```

---

### 7.2 Table: `structure_predictions`

#### Purpose
Persists 3D protein structure prediction jobs and confidence assessments (mean pLDDT, PAE), linking candidate sequences to generated coordinate files.

#### Proposed DDL
```sql
CREATE TABLE structure_predictions (
    prediction_id VARCHAR(64) NOT NULL,
    candidate_id VARCHAR(72) NOT NULL,
    predictor_name VARCHAR(64) NOT NULL,
    predictor_version VARCHAR(32) NOT NULL,
    checkpoint_version VARCHAR(64),
    status VARCHAR(32) NOT NULL,
    prediction_parameters JSON,
    output_structure_path TEXT,
    output_structure_format VARCHAR(16),
    structure_file_sha256 VARCHAR(64),
    mean_plddt FLOAT,
    confidence_provenance VARCHAR(32) NOT NULL DEFAULT 'unverified',
    has_pae BOOLEAN NOT NULL DEFAULT 0,
    pae_matrix_path TEXT,
    is_mock BOOLEAN NOT NULL DEFAULT 0,
    error_message TEXT,
    warnings_json JSON,
    created_at DATETIME NOT NULL,
    completed_at DATETIME,
    PRIMARY KEY (prediction_id),
    FOREIGN KEY (candidate_id) REFERENCES candidates (candidate_id) ON DELETE RESTRICT,
    CONSTRAINT chk_spred_status CHECK (status IN ('pending', 'running', 'completed', 'failed', 'cancelled')),
    CONSTRAINT chk_spred_provenance CHECK (confidence_provenance IN ('adapter_verified', 'user_declared', 'unverified')),
    CONSTRAINT chk_spred_format CHECK (output_structure_format IS NULL OR output_structure_format IN ('pdb', 'mmcif')),
    CONSTRAINT chk_spred_plddt_range CHECK (mean_plddt IS NULL OR (mean_plddt >= 0.0 AND mean_plddt <= 100.0)),
    CONSTRAINT chk_spred_completed_outputs CHECK (
        status != 'completed' OR (
            output_structure_path IS NOT NULL AND 
            output_structure_format IS NOT NULL AND
            completed_at IS NOT NULL
        )
    ),
    CONSTRAINT chk_spred_sha256_format CHECK (
        structure_file_sha256 IS NULL OR (
            length(structure_file_sha256) = 64 AND NOT (structure_file_sha256 GLOB '*[^0-9a-f]*')
        )
    )
);

CREATE INDEX idx_spred_candidate ON structure_predictions (candidate_id);
CREATE INDEX idx_spred_lookup ON structure_predictions (candidate_id, predictor_name, status);
```

---

### 7.3 Table: `structural_evaluations`

#### Purpose
Persists pairwise structural superposition and comparison results between a predicted candidate structure and a reference target structure.

#### Proposed DDL
```sql
CREATE TABLE structural_evaluations (
    evaluation_id VARCHAR(64) NOT NULL,
    prediction_id VARCHAR(64) NOT NULL,
    target_structure_id VARCHAR(64) NOT NULL,
    target_chain_id VARCHAR(16) NOT NULL,
    candidate_chain_id VARCHAR(16) NOT NULL,
    evaluation_status VARCHAR(32) NOT NULL,
    ca_rmsd_angstrom FLOAT,
    fixed_alignment_tm_score FLOAT,
    d0_angstrom FLOAT,
    sequence_identity FLOAT,
    valid_coordinate_pair_count INTEGER,
    target_coordinate_coverage FLOAT,
    candidate_coordinate_coverage FLOAT,
    superposition_geometry_valid BOOLEAN NOT NULL DEFAULT 1,
    is_mock BOOLEAN NOT NULL DEFAULT 0,
    error_message TEXT,
    warnings_json JSON,
    rotation_translation_json JSON,
    created_at DATETIME NOT NULL,
    PRIMARY KEY (evaluation_id),
    FOREIGN KEY (prediction_id) REFERENCES structure_predictions (prediction_id) ON DELETE RESTRICT,
    CONSTRAINT chk_seval_status CHECK (evaluation_status IN ('completed', 'failed', 'skipped')),
    CONSTRAINT chk_seval_rmsd_positive CHECK (ca_rmsd_angstrom IS NULL OR ca_rmsd_angstrom >= 0.0),
    CONSTRAINT chk_seval_tm_range CHECK (
        fixed_alignment_tm_score IS NULL OR (fixed_alignment_tm_score >= 0.0 AND fixed_alignment_tm_score <= 1.0)
    ),
    CONSTRAINT chk_seval_identity_range CHECK (
        sequence_identity IS NULL OR (sequence_identity >= 0.0 AND sequence_identity <= 1.0)
    ),
    CONSTRAINT chk_seval_coverage_target CHECK (
        target_coordinate_coverage IS NULL OR (target_coordinate_coverage >= 0.0 AND target_coordinate_coverage <= 1.0)
    ),
    CONSTRAINT chk_seval_coverage_candidate CHECK (
        candidate_coordinate_coverage IS NULL OR (candidate_coordinate_coverage >= 0.0 AND candidate_coordinate_coverage <= 1.0)
    ),
    CONSTRAINT chk_seval_d0_positive CHECK (d0_angstrom IS NULL OR d0_angstrom > 0.0),
    CONSTRAINT chk_seval_completed_metrics CHECK (
        evaluation_status != 'completed' OR (
            ca_rmsd_angstrom IS NOT NULL AND 
            fixed_alignment_tm_score IS NOT NULL AND 
            sequence_identity IS NOT NULL
        )
    )
);

CREATE INDEX idx_seval_prediction ON structural_evaluations (prediction_id);
CREATE INDEX idx_seval_target ON structural_evaluations (target_structure_id);
```

---

## 8. Artifact Storage Findings & Recommendations

### 8.1 Current Artifact Locations and Conventions
Inspection of current services and export/import helpers reveals:
1. **Uploaded Structures:** Saved by `StructureService` to `tmp/uploads/<uuid>_<filename>.pdb` (configurable via `PROTEONOVA_UPLOAD_DIR`).
2. **Predicted Structures:** Saved by `EvaluationService` to `results/predicted_structures/<candidate_id>.pdb` or `structure_prediction/prediction_cache.py` to `<cache_dir>/structures/<cache_key>/<candidate_id>.pdb`.
3. **Colab / Remote Batch Bundles:** Exported by `TmProtBatchExporter` to `exports/thermostability/<job_id>_export.zip`.
4. **PAE Sidecar Matrices:** Stored as JSON files alongside PDB structures or referenced by path.

### 8.2 Observations and Critical Risks
1. **Absolute vs Relative Paths:** Several legacy services store absolute paths on the local filesystem (`D:\IPDP-2\...`). If the repository directory moves or runs in a container, absolute paths break.
2. **Missing Files:** File deletion or corruption outside the database causes silent failures during evaluation.
3. **Naming Collisions:** Storing files strictly by `<candidate_id>.pdb` creates a collision if the same candidate is predicted by two different backends (e.g. ESMFold vs ColabFold).

### 8.3 Recommended Artifact-Reference Strategy
1. **Relative Path Storage:** Store all file paths in the database relative to `PROJECT_ROOT` (e.g., `data/artifacts/structures/pred_123.pdb`).
2. **Prediction-Scoped Filenames:** Name coordinate files by `prediction_id` (e.g. `<prediction_id>.pdb` or `<prediction_id>.cif`), completely eliminating collisions when multiple predictions exist for one candidate.
3. **Cryptographic Checksum Verification:** Store `structure_file_sha256` in the database. When retrieving a structure for evaluation, verify `hashlib.sha256(file_bytes) == stored_sha256` to guarantee file integrity.
4. **Centralized Artifact Directory:** Consolidate artifact storage under `data/artifacts/` (`structures/`, `pae/`, `batches/`), managed alongside `data/ipdp.db`.

---

## 9. Data Retention and Provenance Recommendations

### 9.1 Evaluation of Milestone 1B Cascade Deletion
- In Milestone 1B, `generation_candidates` was declared with `FOREIGN KEY (generation_id) REFERENCES generations (generation_id) ON DELETE CASCADE`.
- While appropriate for transient developer testing, physical cascading deletion is **problematic for scientific audit trails**:
  - If a user deletes a generation batch run, deleting its provenance records removes the historical fact that Model X generated Candidate Y on date Z.
  - Furthermore, if candidate records were ever deleted, all associated property predictions and structural predictions would be erased.

### 9.2 Recommended Scientific Retention Policy for Milestone 1C and Production
1. **Append-Only Immutability for Evaluation & Prediction:**
   - Both `property_predictions` and `structure_predictions` must configure `ON DELETE RESTRICT` on their foreign keys to `candidates`.
   - A candidate cannot be deleted from the database if property predictions, structure predictions, or structural evaluations reference it.
2. **Append-Only for Structural Evaluations:**
   - `structural_evaluations` must configure `ON DELETE RESTRICT` on its foreign key to `structure_predictions`.
   - A structure prediction cannot be deleted if evaluations have been computed against it.
3. **Soft-Deletion (Archival) for User-Facing Entities:**
   - For user-facing entities (`generations`), add an `is_archived BOOLEAN NOT NULL DEFAULT 0` and `archived_at DATETIME` column rather than issuing physical SQL `DELETE`.
   - Archiving a generation hides it from the default UI without corrupting relational provenance or destroying associated predictions.

---

## 10. Migration and Implementation Plan

To ensure incremental safety, rigorous testability, and zero disruption to the existing FastAPI services, Milestone 1C should be executed in four sub-milestones:

### Milestone 1C-A: Property Prediction Persistence
- **Scope:** Implement `PropertyPredictionModel` (`backend/persistence/models/property.py`), `PropertyPredictionRepository` (`backend/persistence/repositories/property_repo.py`), and test suite `tests/persistence/test_property_persistence.py`.
- **Focus:** Test single and batch insertions, status transitions, solubility/thermostability check constraints, and multiple predictions per candidate.

### Milestone 1C-B: Structural Prediction Persistence
- **Scope:** Implement `StructurePredictionModel` (`backend/persistence/models/structure.py`), `StructurePredictionRepository` (`backend/persistence/repositories/structure_repo.py`), and test suite `tests/persistence/test_structure_persistence.py`.
- **Focus:** Test PDB relative path handling, SHA-256 verification, pLDDT ranges, PAE flags, and candidate linkage.

### Milestone 1C-C: Structural Evaluation Persistence
- **Scope:** Implement `StructuralEvaluationModel` (`backend/persistence/models/evaluation.py`), `StructuralEvaluationRepository` (`backend/persistence/repositories/evaluation_repo.py`), and test suite `tests/persistence/test_evaluation_persistence.py`.
- **Focus:** Test RMSD and fixed-alignment TM-like score bounds, multiple evaluations per prediction, and reference target tracking.

### Milestone 1C-D: Alembic Schema Migration & Cross-Entity Parity
- **Scope:** Generate and verify Alembic migration script `xxxx_milestone_1c_remaining_persistence.py`.
- **Focus:** Verify SQLite batch table creation, reversible upgrade/downgrade/upgrade lifecycle, check constraint enforcement across all 6 tables, and cross-domain regression.

### Deferred to Milestone 1D (FastAPI Integration)
- Modifying `backend/services/property_service.py`, `backend/services/structure_service.py`, and `backend/services/evaluation_service.py` to replace in-memory dictionaries with repository database calls.
- Adding database session dependencies (`Depends(get_db)`) to FastAPI route handlers in `backend/api/`.

---

## 11. Required Acceptance Test Matrix (Milestone 1C)

The following test matrix must be implemented and executed to validate Milestone 1C implementation:

| Test Identifier | Category | Target Component | Verification Objective |
|---|---|---|---|
| `TEST-1C-01` | Constraints | `PropertyPredictionModel` | Check constraint rejects `raw_score` outside $[0.0, 1.0]$ when `prediction_type = 'solubility'`. |
| `TEST-1C-02` | Constraints | `PropertyPredictionModel` | Check constraint enforces `raw_score IS NOT NULL` when `status = 'predicted'`, and `raw_score IS NULL` when `status IN ('failed', 'skipped')`. |
| `TEST-1C-03` | Multiplicity | `PropertyPredictionRepository` | Successfully persist multiple property predictions (e.g. TmProt and NetSolP) for a single candidate. |
| `TEST-1C-04` | Multiplicity | `PropertyPredictionRepository` | Successfully persist multiple versions/checkpoints of the same property predictor for a single candidate without overwriting. |
| `TEST-1C-05` | Constraints | `StructurePredictionModel` | Check constraint rejects `mean_plddt` $< 0.0$ or $> 100.0$. |
| `TEST-1C-06` | Constraints | `StructurePredictionModel` | Check constraint rejects `status = 'completed'` when `output_structure_path` or `completed_at` is NULL. |
| `TEST-1C-07` | Constraints | `StructurePredictionModel` | Check constraint enforces 64-character lowercase hex format for `structure_file_sha256`. |
| `TEST-1C-08` | Multiplicity | `StructurePredictionRepository` | Successfully persist multiple structure predictions (e.g. ESMFold and ColabFold) for a single candidate. |
| `TEST-1C-09` | Constraints | `StructuralEvaluationModel` | Check constraint rejects `fixed_alignment_tm_score` outside $[0.0, 1.0]$. |
| `TEST-1C-10` | Constraints | `StructuralEvaluationModel` | Check constraint rejects negative `ca_rmsd_angstrom` ($< 0.0$). |
| `TEST-1C-11` | Multiplicity | `StructuralEvaluationRepository` | Successfully persist multiple evaluations against different target structures for the same prediction. |
| `TEST-1C-12` | Integrity | Relational Schema | Foreign key enforcement: Attempting to insert a property prediction or structure prediction with a non-existent `candidate_id` raises `IntegrityError`. |
| `TEST-1C-13` | Integrity | Relational Schema | Foreign key restriction: Attempting to delete a `CandidateModel` that has linked predictions or evaluations is blocked by `ON DELETE RESTRICT`. |
| `TEST-1C-14` | Transactions | `session_scope()` | Exception inside transaction rolls back all partial insertions across property, structure, and evaluation repositories. |
| `TEST-1C-15` | Migration | Alembic | Full lifecycle: `upgrade head` $\to$ `downgrade 5b6a8b1d5927` $\to$ `re-upgrade head` executes cleanly on SQLite. |
| `TEST-1C-16` | Parity | Migration & Models | SQLite schema introspection confirms 100% column, type, constraint, and index parity between ORM metadata and Alembic migration. |

---

## 12. Risks and Unresolved Decisions

1. **Standalone Cache Retirement:**
   - `structure_prediction/prediction_cache.py` currently maintains its own SQLite database (`prediction_cache.db`).
   - *Decision required in Milestone 1C:* When `structure_predictions` is migrated into `backend/persistence/`, `StructurePredictionCache` should be refactored to use the central SQLAlchemy repository and session factory rather than managing an out-of-band SQLite database.
2. **Artifact Lifecycle & Disk Storage Limits:**
   - Repeated structure predictions can accumulate gigabytes of PDB and PAE files.
   - *Risk:* Without retention pruning, local storage may exhaust.
   - *Mitigation:* In Milestone 1C, record file paths and hashes; defer background cleanup/lease policies to subsequent infrastructure steps.
3. **SQLite Write Serialization:**
   - SQLite serializes write transactions at the database file level. While WAL mode enables non-blocking concurrent reads, high-frequency concurrent writes from parallel workers can cause lock contention.
   - *Mitigation:* The 30.0-second busy timeout and repository flush-only architecture prevent crashes under moderate contention. Production multi-node scaling would eventually migrate engine configuration to PostgreSQL.

---

## 13. Exact Git Preservation Evidence

Repository state captured directly from `D:\IPDP-2\`:
- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Staged Changes:** `0`
- **Tracked Modified Files:** Exactly `17` pre-existing modified tracked files preserved untouched:
  1. `ARCHITECTURE.md`
  2. `README.md`
  3. `backend/schemas/__init__.py`
  4. `backend/schemas/candidate.py`
  5. `backend/schemas/structure.py`
  6. `backend/services/__init__.py`
  7. `property_prediction/__init__.py`
  8. `property_prediction/solubility/__init__.py`
  9. `property_prediction/thermostability/__init__.py`
  10. `sequence_generation/common/__init__.py`
  11. `sequence_generation/esmif1/adapter.py`
  12. `sequence_generation/proteinmpnn/adapter.py`
  13. `sequence_generation/proteinsolver/adapter.py`
  14. `sequence_validation/__init__.py`
  15. `stability_analysis/__init__.py`
  16. `structure_evaluation/__init__.py`
  17. `structure_prediction/__init__.py`
- **Untracked Count (`-uall`):** `284` (includes this single report file).
- **Prohibited Operations:** Zero files staged, committed, pushed, reset, cleaned, checked out, or deleted.

---

## 14. Final Readiness Verdict

> **VERDICT: READY FOR MILESTONE 1C IMPLEMENTATION**
>
> 1. The existing persistence foundation (Milestone 1B) is stable, sound, and fully verified.
> 2. The data requirements for structure predictions, structural evaluations, and property predictions are completely mapped to concrete domain models.
> 3. The proposed relational schema (`property_predictions`, `structure_predictions`, `structural_evaluations`) integrates seamlessly with `candidates.candidate_id` while preserving historical multiplicity and immutable provenance.
> 4. Milestone 1C is clear, bounded, and ready for incremental implementation starting with Milestone 1C-A.
