# Stage 2B – Step 7E – Milestone 1C-D-1: Read-Only Alembic Migration Discovery Audit Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`  
**Audit Date:** 2026-11-16  
**Auditor:** Database & Persistence Systems Specialist (Antigravity)  
**Execution Mode:** Strictly read-only audit (zero migrations generated, modified, or executed)  
**Status:** **READY FOR 1C-D-2 IMPLEMENTATION**  

---

## 1. Executive Summary & Verdict

### **FINAL VERDICT: READY FOR 1C-D-2 IMPLEMENTATION**

A comprehensive, strictly read-only technical audit of the Alembic migration infrastructure, active database state, and the six accepted persistence models (`candidates`, `generations`, `generation_candidates`, `property_predictions`, `structure_predictions`, `structural_evaluations`) was conducted.

### Key Audit Findings
1. **Alembic Infrastructure Configuration:**
   - `alembic.ini` and `backend/persistence/migrations/env.py` are properly configured with project-root path resolution via `get_project_root()`.
   - `env.py` enables `render_as_batch=True` in both online and offline migration contexts, satisfying SQLite's architectural requirement for batch table recreation.
   - All six models are registered in `Base.metadata` via `backend/persistence/models/__init__.py`.
2. **Current Migration History & Database State:**
   - Exactly one existing migration file exists: `backend/persistence/migrations/versions/5b6a8b1d5927_initial_sqlite_schema.py` (Revision `5b6a8b1d5927`), creating the Milestone 1B tables (`candidates`, `generations`, `generation_candidates`).
   - The project database file `data/ipdp.db` exists (size 53,248 bytes). It contains `alembic_version` stamped at `'5b6a8b1d5927'`, and tables `candidates`, `generations`, and `generation_candidates`. All 3 tables currently hold **0 rows** (empty database).
3. **Metadata Completeness & Autogenerate Diff:**
   - Autogenerate metadata comparison detects exactly **13 schema differences** against `data/ipdp.db`, corresponding precisely to the 3 newly introduced tables across Milestones 1C-A, 1C-B, and 1C-C and their 10 associated indexes.
   - Zero unexpected schema drift or destructive changes exist.
4. **Migration Hazard Assessment:**
   - Alembic autogenerate by default **does not** extract table-level `CheckConstraint`s and composite `ForeignKeyConstraint`s with `json_valid()` syntax without manual authoring.
   - A sequential migration chaining from revision `5b6a8b1d5927` (`down_revision = '5b6a8b1d5927'`) creating `property_predictions`, `structure_predictions`, and `structural_evaluations` in exact topological dependency order is the safest, standard, and non-destructive path forward.
5. **Git Preservation:**
   - Branch `feature/esmif1-adapter` and HEAD `552906c79677f0c5f7134175285358289919dc95` are unchanged.
   - All 17 pre-existing modified tracked files remain intact. Exactly 0 staged changes exist.

---

## 2. Git Preservation Audit

### Baseline Verification
- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Staged Changes:** Exactly `0`.
- **Pre-existing Modified Tracked Files:** Exactly `17` (untouched, verified via `git diff --stat`):
  - `ARCHITECTURE.md`
  - `README.md`
  - `backend/schemas/__init__.py`
  - `backend/schemas/candidate.py`
  - `backend/schemas/structure.py`
  - `backend/services/__init__.py`
  - `property_prediction/__init__.py`
  - `property_prediction/solubility/__init__.py`
  - `property_prediction/thermostability/__init__.py`
  - `sequence_generation/common/__init__.py`
  - `sequence_generation/esmif1/adapter.py`
  - `sequence_generation/proteinmpnn/adapter.py`
  - `sequence_generation/proteinsolver/adapter.py`
  - `sequence_validation/__init__.py`
  - `stability_analysis/__init__.py`
  - `structure_evaluation/__init__.py`
  - `structure_prediction/__init__.py`
- **Untracked Count (`git status --porcelain -uall`):** 305 files (preserving all existing files and adding this discovery report).

---

## 3. Alembic Configuration Audit

### 3.1 Configuration File Inspection (`alembic.ini`)
- `script_location = backend/persistence/migrations`
- `file_template = %%(rev)s_%%(slug)s`
- `prepend_sys_path = .`
- `timezone = UTC`
- `sqlalchemy.url = sqlite:///data/ipdp.db` (used only as fallback; dynamically resolved in `env.py`).

### 3.2 Migration Environment Inspection (`backend/persistence/migrations/env.py`)
- **System Path Resolution:** Lines 9–11 resolve `PROJECT_ROOT` to the absolute directory path of `D:\IPDP-2` and prepend it to `sys.path`.
- **Model Metadata Binding:** Line 24 binds `target_metadata = Base.metadata`.
- **URL Resolution (`get_url()`):** Prioritizes `IPDP_DATABASE_URL` environment variable $\to$ custom `alembic.ini` URL $\to$ `backend.persistence.config.get_database_url()`.
- **Batch Mode Support:** Both `run_migrations_offline()` (line 46) and `run_migrations_online()` (line 68) configure `render_as_batch=True`.
- **Connection Isolation:** In online mode, `poolclass=pool.NullPool` is used, preventing connection pooling leaks during migration runs.

### 3.3 Engine & Foreign Key Configuration Parity
- In runtime application usage, `backend/persistence/session.py` invokes `configure_sqlite_engine(engine)`, which registers `PRAGMA foreign_keys = ON;` and `PRAGMA journal_mode = WAL;` on `connect` events.
- In Alembic migrations with SQLite batch mode (`batch_alter_table`), SQLite table recreation requires turning foreign keys off during table copy/drop/rename and turning them back on after completion. Alembic's built-in `render_as_batch=True` handles this contract automatically.

---

## 4. Complete Six-Model Persistence Inventory

All six ORM models registered in `Base.metadata` were inspected via SQLAlchemy runtime reflection:

### 1. `CandidateModel` (`candidates`)
- **Primary Key:** `candidate_id` (`VARCHAR(72)`).
- **Columns:**
  - `candidate_id`: `VARCHAR(72)`, NOT NULL.
  - `sequence_sha256`: `VARCHAR(64)`, NOT NULL, UNIQUE.
  - `sequence_text`: `TEXT`, NOT NULL.
  - `sequence_length`: `INTEGER`, NOT NULL.
  - `created_at`: `DATETIME`, NOT NULL.
- **Constraints:**
  - `chk_cand_id_format`: `candidate_id = ('cand_' || sequence_sha256)`
  - `chk_cand_sha256_format`: `length(sequence_sha256) = 64 AND NOT (sequence_sha256 GLOB '*[^0-9a-f]*')`
  - `chk_cand_seq_len`: `sequence_length > 0 AND sequence_length = length(sequence_text)`
- **Indexes:**
  - `idx_candidates_length` on `(sequence_length)`

### 2. `GenerationModel` (`generations`)
- **Primary Key:** `generation_id` (`VARCHAR(64)`).
- **Columns:**
  - `generation_id`: `VARCHAR(64)`, NOT NULL.
  - `prompt_source`: `VARCHAR(64)`, NOT NULL.
  - `status`: `VARCHAR(32)`, NOT NULL, default `'pending'`.
  - `total_candidates`: `INTEGER`, NOT NULL, default `0`.
  - `created_at`: `DATETIME`, NOT NULL.
  - `updated_at`: `DATETIME`, NOT NULL.
- **Constraints:**
  - `chk_gen_status`: `status IN ('pending', 'running', 'completed', 'failed')`
  - `chk_gen_total`: `total_candidates >= 0`
- **Indexes:** None.

### 3. `GenerationCandidateModel` (`generation_candidates`)
- **Primary Key:** `provenance_id` (`VARCHAR(64)`).
- **Columns:**
  - `provenance_id`: `VARCHAR(64)`, NOT NULL.
  - `generation_id`: `VARCHAR(64)`, NOT NULL, FK $\to$ `generations.generation_id` (`ON DELETE CASCADE`).
  - `candidate_id`: `VARCHAR(72)`, NOT NULL, FK $\to$ `candidates.candidate_id` (`ON DELETE CASCADE`).
  - `generator_name`: `VARCHAR(64)`, NOT NULL.
  - `attempt_number`: `INTEGER`, NOT NULL, default `1`.
  - `model_name`: `VARCHAR(64)`, NOT NULL.
  - `model_version`: `VARCHAR(32)`, NOT NULL.
  - `temperature`: `FLOAT`, nullable.
  - `seed`: `BIGINT`, nullable.
  - `score`: `FLOAT`, nullable.
  - `raw_metadata`: `JSON`, nullable.
  - `created_at`: `DATETIME`, NOT NULL.
- **Constraints:**
  - Unique: `uq_generation_candidate_provenance` on `(generation_id, candidate_id, generator_name, attempt_number)`
  - `chk_gen_cand_attempt`: `attempt_number >= 1`
  - `chk_gen_cand_temp`: `temperature IS NULL OR temperature >= 0.0`
- **Indexes:**
  - `idx_gen_cand_lookup` on `(candidate_id, generation_id)`

### 4. `PropertyPredictionModel` (`property_predictions`) — Milestone 1C-A
- **Primary Key:** `property_prediction_id` (`VARCHAR(64)`).
- **Columns:**
  - `property_prediction_id`: `VARCHAR(64)`, NOT NULL.
  - `candidate_id`: `VARCHAR(72)`, NOT NULL, FK $\to$ `candidates.candidate_id` (`ON DELETE RESTRICT`).
  - `prediction_type`: `VARCHAR(32)`, NOT NULL (`'thermostability'`, `'solubility'`, `'melting_temperature'`).
  - `predictor_name`: `VARCHAR(64)`, NOT NULL.
  - `predictor_version`: `VARCHAR(32)`, NOT NULL.
  - `model_variant`: `VARCHAR(64)`, nullable.
  - `checkpoint_version`: `VARCHAR(64)`, nullable.
  - `status`: `VARCHAR(32)`, NOT NULL (`'predicted'`, `'skipped'`, `'failed'`).
  - `raw_score`: `FLOAT`, nullable.
  - `normalized_score`: `FLOAT`, nullable.
  - `auxiliary_score`: `FLOAT`, nullable.
  - `units`: `VARCHAR(32)`, nullable.
  - `higher_is_better`: `BOOLEAN`, NOT NULL, default `True`.
  - `method_category`: `VARCHAR(32)`, NOT NULL, default `'computational_ml'`.
  - `score_interpretation`: `TEXT`, nullable.
  - `is_mock`: `BOOLEAN`, NOT NULL, default `False`.
  - `error_message`: `TEXT`, nullable.
  - `execution_metadata`: `JSON`, nullable.
  - `created_at`: `DATETIME`, NOT NULL.
  - `completed_at`: `DATETIME`, nullable.
- **Constraints:**
  - `chk_ppred_type`: `prediction_type IN ('thermostability', 'solubility', 'melting_temperature')`
  - `chk_ppred_status`: `status IN ('predicted', 'skipped', 'failed')`
  - `chk_ppred_category`: `method_category IN ('computational_ml', 'computational_heuristic')`
  - `chk_ppred_raw_score_status`: `(status = 'predicted' AND raw_score IS NOT NULL) OR (status IN ('failed', 'skipped') AND raw_score IS NULL)`
  - `chk_ppred_norm_range`: `normalized_score IS NULL OR (normalized_score >= 0.0 AND normalized_score <= 1.0)`
  - `chk_ppred_usability_range`: `auxiliary_score IS NULL OR (auxiliary_score >= 0.0 AND auxiliary_score <= 1.0)`
  - `chk_ppred_solubility_range`: `prediction_type != 'solubility' OR (raw_score IS NULL OR (raw_score >= 0.0 AND raw_score <= 1.0))`
  - `chk_ppred_tm_range`: `prediction_type != 'melting_temperature' OR (raw_score IS NULL OR (raw_score >= -50.0 AND raw_score <= 150.0))`
- **Indexes:**
  - `idx_ppred_candidate` on `(candidate_id)`
  - `idx_ppred_type` on `(candidate_id, prediction_type)`
  - `idx_ppred_lookup` on `(candidate_id, predictor_name, status)`

### 5. `StructurePredictionModel` (`structure_predictions`) — Milestone 1C-B
- **Primary Key:** `prediction_id` (`VARCHAR(64)`).
- **Columns:**
  - `prediction_id`: `VARCHAR(64)`, NOT NULL.
  - `candidate_id`: `VARCHAR(72)`, NOT NULL, FK $\to$ `candidates.candidate_id` (`ON DELETE RESTRICT`).
  - `predictor_name`: `VARCHAR(64)`, NOT NULL.
  - `predictor_version`: `VARCHAR(32)`, NOT NULL.
  - `checkpoint_version`: `VARCHAR(64)`, nullable.
  - `prediction_parameters`: `JSON`, nullable.
  - `status`: `VARCHAR(32)`, NOT NULL (`'pending'`, `'running'`, `'completed'`, `'failed'`, `'cancelled'`).
  - `output_structure_path`: `TEXT`, nullable.
  - `output_structure_format`: `VARCHAR(16)`, nullable (`'pdb'`, `'mmcif'`).
  - `structure_file_sha256`: `VARCHAR(64)`, nullable.
  - `mean_plddt`: `FLOAT`, nullable.
  - `confidence_provenance`: `VARCHAR(32)`, nullable.
  - `has_pae`: `BOOLEAN`, NOT NULL, default `False`.
  - `pae_matrix_path`: `TEXT`, nullable.
  - `is_mock`: `BOOLEAN`, NOT NULL, default `False`.
  - `error_message`: `TEXT`, nullable.
  - `execution_metadata`: `JSON`, nullable.
  - `created_at`: `DATETIME`, NOT NULL.
  - `started_at`: `DATETIME`, nullable.
  - `completed_at`: `DATETIME`, nullable.
- **Constraints:**
  - Unique: `uq_spred_prediction_candidate` on `(prediction_id, candidate_id)`
  - `chk_spred_status`: `status IN ('pending', 'running', 'completed', 'failed', 'cancelled')`
  - `chk_spred_format`: `output_structure_format IS NULL OR output_structure_format IN ('pdb', 'mmcif')`
  - `chk_spred_confidence_provenance`: `confidence_provenance IS NULL OR confidence_provenance IN ('adapter_verified', 'user_declared', 'unverified')`
  - `chk_spred_plddt_range`: `mean_plddt IS NULL OR (mean_plddt >= 0.0 AND mean_plddt <= 100.0)`
  - `chk_spred_structure_sha256_format`: `structure_file_sha256 IS NULL OR (length(structure_file_sha256) = 64 AND NOT (structure_file_sha256 GLOB '*[^0-9a-f]*'))`
  - `chk_spred_completed_artifacts`: `status != 'completed' OR (output_structure_path IS NOT NULL AND output_structure_format IS NOT NULL)`
  - `chk_spred_pending_running_no_artifacts`: `status NOT IN ('pending', 'running') OR (output_structure_path IS NULL AND structure_file_sha256 IS NULL)`
- **Indexes:**
  - `idx_spred_candidate` on `(candidate_id)`
  - `idx_spred_predictor` on `(candidate_id, predictor_name)`
  - `idx_spred_lookup` on `(candidate_id, status)`

### 6. `StructuralEvaluationModel` (`structural_evaluations`) — Milestone 1C-C
- **Primary Key:** `evaluation_id` (`VARCHAR(64)`).
- **Columns:**
  - `evaluation_id`: `VARCHAR(64)`, NOT NULL.
  - `prediction_id`: `VARCHAR(64)`, NOT NULL.
  - `candidate_id`: `VARCHAR(72)`, NOT NULL.
  - `target_structure_id`: `VARCHAR(64)`, NOT NULL.
  - `target_chain_id`: `VARCHAR(16)`, NOT NULL.
  - `candidate_chain_id`: `VARCHAR(16)`, nullable.
  - `evaluation_status`: `VARCHAR(32)`, NOT NULL (`'evaluated'`, `'skipped'`, `'failed'`).
  - `ca_rmsd_angstrom`: `FLOAT`, nullable.
  - `fixed_alignment_tm_score`: `FLOAT`, nullable.
  - `tm_score_type`: `VARCHAR(64)`, NOT NULL, default `'fixed_alignment_tm_score'`.
  - `d0_angstrom`: `FLOAT`, nullable.
  - `sequence_identity`: `FLOAT`, nullable.
  - `valid_coordinate_pair_count`: `INTEGER`, nullable.
  - `target_coordinate_coverage`: `FLOAT`, nullable.
  - `candidate_coordinate_coverage`: `FLOAT`, nullable.
  - `geometry_valid`: `BOOLEAN`, nullable.
  - `rotation_matrix`: `JSON(none_as_null=True)`, nullable.
  - `translation_vector`: `JSON(none_as_null=True)`, nullable.
  - `is_mock`: `BOOLEAN`, NOT NULL, default `False`.
  - `error_message`: `TEXT`, nullable.
  - `skip_reason`: `TEXT`, nullable.
  - `warnings_json`: `JSON(none_as_null=True)`, nullable.
  - `created_at`: `DATETIME`, NOT NULL.
- **Foreign Keys:**
  - Direct: `candidate_id -> candidates.candidate_id (ON DELETE RESTRICT)`
  - Composite: `(prediction_id, candidate_id) -> structure_predictions(prediction_id, candidate_id) (ON DELETE RESTRICT)`
- **Constraints:**
  - `chk_seval_status`: `evaluation_status IN ('evaluated', 'skipped', 'failed')`
  - `chk_seval_tm_type`: `tm_score_type = 'fixed_alignment_tm_score'`
  - `chk_seval_rmsd_range`: `ca_rmsd_angstrom IS NULL OR ca_rmsd_angstrom >= 0.0`
  - `chk_seval_tm_range`: `fixed_alignment_tm_score IS NULL OR (fixed_alignment_tm_score >= 0.0 AND fixed_alignment_tm_score <= 1.0)`
  - `chk_seval_seq_id_range`: `sequence_identity IS NULL OR (sequence_identity >= 0.0 AND sequence_identity <= 1.0)`
  - `chk_seval_target_cov`: `target_coordinate_coverage IS NULL OR (target_coordinate_coverage >= 0.0 AND target_coordinate_coverage <= 1.0)`
  - `chk_seval_cand_cov`: `candidate_coordinate_coverage IS NULL OR (candidate_coordinate_coverage >= 0.0 AND candidate_coordinate_coverage <= 1.0)`
  - `chk_seval_d0_range`: `d0_angstrom IS NULL OR d0_angstrom > 0.0`
  - `chk_seval_coord_count`: `valid_coordinate_pair_count IS NULL OR valid_coordinate_pair_count >= 0`
  - `chk_seval_geom_bool`: `geometry_valid IS NULL OR geometry_valid IN (0, 1)`
  - `chk_seval_rot_json`: `rotation_matrix IS NULL OR json_valid(rotation_matrix)`
  - `chk_seval_trans_json`: `translation_vector IS NULL OR json_valid(translation_vector)`
  - `chk_seval_warn_json`: `warnings_json IS NULL OR json_valid(warnings_json)`
  - `chk_seval_evaluated_metrics`: `evaluation_status != 'evaluated' OR (ca_rmsd_angstrom IS NOT NULL AND fixed_alignment_tm_score IS NOT NULL AND valid_coordinate_pair_count IS NOT NULL AND valid_coordinate_pair_count >= 3 AND geometry_valid IS NOT NULL AND geometry_valid = 1 AND rotation_matrix IS NOT NULL AND translation_vector IS NOT NULL)`
  - `chk_seval_failed_metrics`: `evaluation_status NOT IN ('failed', 'skipped') OR (ca_rmsd_angstrom IS NULL AND fixed_alignment_tm_score IS NULL AND rotation_matrix IS NULL AND translation_vector IS NULL)`
- **Indexes:**
  - `idx_seval_candidate` on `(candidate_id)`
  - `idx_seval_prediction` on `(prediction_id)`
  - `idx_seval_lookup` on `(candidate_id, evaluation_status)`
  - `idx_seval_target` on `(target_structure_id, target_chain_id)`

---

## 5. Metadata Completeness and Alembic Autogenerate Discovery

Running `compare_metadata` against `data/ipdp.db` enumerated exactly **13 differences**:

| # | Operation | Target Entity | Milestone Origin | Autogenerate Fidelity Warning |
|---|---|---|---|---|
| 1 | `add_table` | `property_predictions` | Milestone 1C-A | Autogenerate catches columns/PK/FK. Check constraints must be explicitly preserved in migration code. |
| 2 | `add_index` | `idx_ppred_candidate` | Milestone 1C-A | Standard index. Caught cleanly. |
| 3 | `add_index` | `idx_ppred_lookup` | Milestone 1C-A | Composite index. Caught cleanly. |
| 4 | `add_index` | `idx_ppred_type` | Milestone 1C-A | Composite index. Caught cleanly. |
| 5 | `add_table` | `structure_predictions` | Milestone 1C-B | Must include `uq_spred_prediction_candidate` unique constraint before `structural_evaluations` can reference it. |
| 6 | `add_index` | `idx_spred_candidate` | Milestone 1C-B | Standard index. Caught cleanly. |
| 7 | `add_index` | `idx_spred_lookup` | Milestone 1C-B | Composite index. Caught cleanly. |
| 8 | `add_index` | `idx_spred_predictor` | Milestone 1C-B | Composite index. Caught cleanly. |
| 9 | `add_table` | `structural_evaluations` | Milestone 1C-C | Must include composite FK `(prediction_id, candidate_id)` and all 15 CHECK constraints. |
| 10 | `add_index` | `idx_seval_candidate` | Milestone 1C-C | Standard index. Caught cleanly. |
| 11 | `add_index` | `idx_seval_lookup` | Milestone 1C-C | Composite index. Caught cleanly. |
| 12 | `add_index` | `idx_seval_prediction` | Milestone 1C-C | Standard index. Caught cleanly. |
| 13 | `add_index` | `idx_seval_target` | Milestone 1C-C | Composite index. Caught cleanly. |

---

## 6. Project Database Safety (`data/ipdp.db`)

Direct read-only inspection of `data/ipdp.db`:
- **File Exists:** `True`
- **File Size:** `53,248` bytes
- **Existing Tables:** `['alembic_version', 'candidates', 'generations', 'generation_candidates']`
- **Current Version:** `'5b6a8b1d5927'`
- **Row Counts:**
  - `alembic_version`: 1 row (`5b6a8b1d5927`)
  - `candidates`: 0 rows
  - `generations`: 0 rows
  - `generation_candidates`: 0 rows
- **Schema Impact:** The database contains only the Milestone 1B base tables and currently holds zero application data. Applying a subsequent migration will create the new tables cleanly without requiring any destructive data migration or data backfill.

---

## 7. Migration Design Recommendations (Milestone 1C-D-2 Proposal)

### 7.1 Single Consolidated Migration vs Ordered Migration Chain
- **Option A: Replace/Overwrite 5b6a8b1d5927 with a single consolidated initial migration:**
  - *Risk:* Would break the existing Alembic migration history if applied to any database already stamped at `5b6a8b1d5927`, requiring manual `--erase` or dropping `alembic_version`.
- **Option B: Add a single forward migration chaining from `5b6a8b1d5927`:**
  - Revision ID: new revision (e.g. `c7b8e1f02a34_consolidated_predictions_and_evaluations.py`).
  - `down_revision = '5b6a8b1d5927'`.
  - Creates `property_predictions`, `structure_predictions`, and `structural_evaluations` in exact dependency order.
  - **Recommendation: Adopt Option B.** It preserves the linear migration history, cleanly upgrades existing databases stamped at `5b6a8b1d5927`, and maintains clean downgrade paths.

### 7.2 Topological Dependency & Creation Order
1. **`property_predictions`:** References `candidates.candidate_id` (`ON DELETE RESTRICT`). Independent of other prediction tables.
2. **`structure_predictions`:** References `candidates.candidate_id` (`ON DELETE RESTRICT`). Must define `UniqueConstraint("prediction_id", "candidate_id", name="uq_spred_prediction_candidate")`.
3. **`structural_evaluations`:** References `candidates.candidate_id` AND composite `structure_predictions(prediction_id, candidate_id)`. Must be created after `structure_predictions`.

### 7.3 Downgrade Ordering (Reverse Topological)
1. Drop `structural_evaluations` (and its 4 indexes).
2. Drop `structure_predictions` (and its 3 indexes).
3. Drop `property_predictions` (and its 3 indexes).

### 7.4 Explicit Constraint Hand-Crafting in Migration
Alembic autogenerate will omit SQLite-specific CHECK expressions like `json_valid()` and composite foreign keys if run naively. The migration in 1C-D-2 must explicitly declare:
- All `sa.CheckConstraint(...)` blocks as written in `Base.metadata`.
- Composite `sa.ForeignKeyConstraint(['prediction_id', 'candidate_id'], ['structure_predictions.prediction_id', 'structure_predictions.candidate_id'], ondelete='RESTRICT', name='fk_seval_prediction_candidate')`.
- Composite `sa.UniqueConstraint('prediction_id', 'candidate_id', name='uq_spred_prediction_candidate')`.

---

## 8. Test Readiness for Milestone 1C-D-2

The existing test `tests/persistence/test_alembic_migrations.py` currently tests `upgrade(head) -> downgrade(base) -> upgrade(head)` on an isolated temporary SQLite database, verifying `candidates`, `generations`, and `generation_candidates`.

For Milestone 1C-D-2, the migration test suite should be extended to verify:
1. Full table presence across all 6 tables after `upgrade("head")`.
2. Verification of composite foreign-key enforcement against the freshly migrated database.
3. Verification of all CHECK constraints (status, ranges, `json_valid`) on the migrated schema.
4. Clean downgrade from head to `5b6a8b1d5927` (drops the 3 new tables while preserving the base 3 tables).
5. Clean downgrade from `5b6a8b1d5927` to `base` (drops all 6 tables).
6. Clean re-upgrade from `base` to `head`.

---

## 9. Final Conclusion & Verdict

### **FINAL VERDICT: READY FOR 1C-D-2 IMPLEMENTATION**

The discovery audit confirms that the Alembic environment, model metadata, database state, and dependency graphs are completely mapped, validated, and ready for the authoring and execution of the consolidated Alembic migration in Milestone 1C-D-2. No discovery gaps remain.
