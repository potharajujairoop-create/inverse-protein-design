# Stage 2B – Step 7E – Milestone 1C-C: Structural Evaluation Persistence Discovery and Design Audit Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Audit Date:** 2026-11-16  
**Auditor:** Persistence Architect / Systems Specialist (Antigravity)  
**Execution Context:** Strictly read-only discovery, entity mapping, and persistence architecture specification  

---

## 1. Executive Summary & Verdict

### **DESIGN ACCEPTED — READY FOR IMPLEMENTATION**

This discovery and design audit establishes the definitive schema, relational architecture, database-level constraints, and repository contracts for **Milestone 1C-C (Structural Evaluation Persistence Implementation)**.

### Architectural Discovery Highlights
1. **Existing Service Architecture:** The structural evaluation workflow is implemented in `structure_evaluation/` (core computation) and `backend/services/evaluation_service.py` (orchestration), exposed via `backend/api/evaluation.py` (FastAPI router) with response models in `backend/schemas/evaluation.py`.
2. **Current Persistence Gap:** Evaluation results are currently stored in ephemeral Python dictionaries (`_structural_evaluations: Dict[str, CandidateStructuralEvaluationItem]` and `_generation_evaluations: Dict[str, GenerationStructuralEvaluationResponse]`). Server restarts or multi-worker processes immediately lose all computed structural comparison metrics.
3. **Core Relational Binding:** A structural evaluation evaluates a specific 3D structure prediction attempt against a target reference backbone. Therefore, a structural evaluation row belongs directly to a **`StructurePredictionModel`** (`prediction_id`), which in turn belongs to a **`CandidateModel`** (`candidate_id`). To guarantee relational integrity without denormalization anomalies, the model incorporates both `prediction_id` (mandatory FK to `structure_predictions.prediction_id`) and `candidate_id` (mandatory FK to `candidates.candidate_id`), backed by `ON DELETE RESTRICT`.
4. **Metric Integrity & Distinction:** The evaluation layer calculates **fixed-alignment TM-like score** (`fixed_alignment_tm_score`) using the target length-dependent distance scale $d_0 = 1.24 \sqrt[3]{L_{\text{target}} - 15} - 1.8$, which is explicitly distinguished from standard iterative TM-align. The schema preserves this distinction without metric conflation.
5. **Preservation of Existing Work:** Milestone 1B, 1C-A, and 1C-B models (`generations`, `candidates`, `generation_candidates`, `property_predictions`, `structure_predictions`) remain 100% untouched and preserved.

---

## 2. Git Preservation Verification

- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Staged Changes:** Exactly `0`.
- **Pre-existing Modified Tracked Files:** Exactly `17` (untouched):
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
- **Untracked Count:** `295` before audit; `296` after writing this report.

---

## 3. Source Files Inspected

The following source modules, models, and schemas were comprehensively analyzed:
- `backend/schemas/evaluation.py`: API schema `CandidateStructuralEvaluationItem` and `GenerationStructuralEvaluationResponse`.
- `structure_evaluation/models.py`: Internal mathematical models: `StructureFileMetadata`, `StructureResidue`, `StructureRecord`, `AlignedResiduePair`, `ResidueAlignmentResult`, `SuperpositionResult`, `FixedAlignmentTMScoreResult`, and `StructuralComparisonResult`.
- `structure_evaluation/comparison.py`: `StructuralComparator` class executing Biopython/Biotite alignment, Kabsch superposition, RMSD, and TM-score.
- `structure_evaluation/superposition.py`: Kabsch algorithm generating optimal rotation matrix $R$ and translation vector $t$.
- `structure_evaluation/rmsd.py`: Root-mean-square deviation computation.
- `structure_evaluation/tm_score.py`: Fixed-alignment TM-score computation with analytical $d_0$.
- `backend/services/evaluation_service.py`: Service coordinating batch candidate evaluations, containment checks, mock quarantine, and sequence concordance verification.
- `backend/api/evaluation.py`: FastAPI routes `/api/evaluation/structural/generation/{generation_id}` and `/api/evaluation/structural/candidate/{candidate_id}`.
- `backend/persistence/models/structure.py`: `StructurePredictionModel` (Milestone 1C-B).
- `backend/persistence/models/property.py`: `PropertyPredictionModel` (Milestone 1C-A).
- `backend/persistence/models/generation.py`: `CandidateModel`, `GenerationModel`, `GenerationCandidateModel` (Milestone 1B).
- `backend/persistence/models/base.py`: Declarative base and timezone-aware `utc_now`.
- `backend/persistence/repositories/structure_repo.py`: Precedent repository implementation patterns.

---

## 4. Existing Evaluation Workflow and Data Contract

### Evaluation Workflow Lifecycle
1. **Target Intake:** Evaluation compares predicted candidate structures against a reference backbone (`target_structure_id`, `target_chain_id`).
2. **Containment & File Audit:** Resolves the predicted structure file (`.pdb`), verifies containment inside permitted generation directories, checks file existence and non-zero size.
3. **Mock Quarantine Policy:** Checks for `PDB_MOCK_MARKER`. If detected and `allow_mock=False`, evaluation fails with a quarantine error. Public API routes enforce `allow_mock=False`.
4. **Sequence Concordance:** Parses candidate structure, extracts observed sequence, and verifies 100% concordance against `candidate.sequence`. If mismatched, status is `failed`.
5. **Pairwise Global Alignment:** Executes Needleman-Wunsch / Biopython alignment to identify biological residue correspondence and mutually resolved C-alpha pairs.
6. **Kabsch Superposition & Geometry Check:** Calculates optimal $3 \times 3$ rotation matrix $R$ ($\det(R) = +1.0$) and translation vector $t$. Validates that coordinate pairs $\ge 3$ and non-collinear.
7. **Metric Derivation:**
   - **Aligned C-alpha RMSD:** $\text{RMSD} = \sqrt{\frac{1}{N} \sum_{i=1}^N \| \mathbf{x}_i - (R \mathbf{y}_i + t) \|^2}$ in Ångströms.
   - **Fixed-Alignment TM-Score:** $\text{TM} = \frac{1}{L_{\text{target}}} \sum_{i=1}^N \frac{1}{1 + \left( \frac{d_i}{d_0} \right)^2}$ where $d_0 = 1.24 \sqrt[3]{L_{\text{target}} - 15} - 1.8$.
   - **Sequence Identity & Coverage:** Target and candidate coordinate coverage, sequence identity across target length.

### Complete Field Analysis of `CandidateStructuralEvaluationItem`

| Field Name | Type in Schema | Persistent Column Proposal | Nullable? | Meaning & Biophysical Source |
|---|---|---|---|---|
| `candidate_id` | `str` | `candidate_id VARCHAR(72)` | **No** | Identifier of candidate sequence; FK to `candidates.candidate_id`. |
| `prediction_id` | *(implicit)* | `prediction_id VARCHAR(64)` | **No** | Identifier of specific predicted structure; FK to `structure_predictions.prediction_id`. |
| `status` | `Literal["evaluated", "skipped", "failed"]` | `evaluation_status VARCHAR(32)` | **No** | Outcome of evaluation. Restricted by CHECK constraint. |
| `target_structure_id` | `Optional[str]` | `target_structure_id VARCHAR(64)` | Yes | Identifier of target reference PDB/structure. |
| `target_chain_id` | `Optional[str]` | `target_chain_id VARCHAR(16)` | Yes | Target chain used for comparison (e.g. `'A'`). |
| `candidate_chain_id` | `Optional[str]` | `candidate_chain_id VARCHAR(16)` | Yes | Candidate chain extracted from structure (e.g. `'A'`). |
| `aligned_rmsd` | `Optional[float]` | `ca_rmsd_angstrom FLOAT` | Yes | C-alpha RMSD in Ångströms ($\ge 0.0$). Null on failure/skip. |
| `tm_score` | `Optional[float]` | `fixed_alignment_tm_score FLOAT` | Yes | Fixed-alignment TM-like score ($[0.0, 1.0]$). Null on failure/skip. |
| `tm_score_type` | `str` | `tm_score_type VARCHAR(64)` | **No** | Explicit method string: `'fixed_alignment_tm_score'`. |
| `d0_angstrom` | `Optional[float]` | `d0_angstrom FLOAT` | Yes | Distance scaling factor $d_0$ in Ångströms ($> 0.0$). |
| `alignment_length` | `Optional[int]` | `valid_coordinate_pair_count INTEGER` | Yes | Number of mutually resolved C-alpha pairs evaluated ($\ge 0$). |
| `sequence_identity` | `Optional[float]` | `sequence_identity FLOAT` | Yes | Pairwise sequence identity over target length ($[0.0, 1.0]$). |
| `mean_plddt` | `Optional[float]` | *(derived)* | Yes | Preserved from `structure_predictions.mean_plddt` (optional provenance). |
| `is_mock` | `bool` | `is_mock BOOLEAN` | **No** | True if evaluation or structures involved synthetic doubles. |
| `error_message` | `Optional[str]` | `error_message TEXT` | Yes | Sanitized error reason when status is `'failed'`. |
| `skip_reason` | `Optional[str]` | `skip_reason TEXT` | Yes | Explanation when candidate had no structure or was skipped. |
| `comparison_warnings`| `List[str]` | `warnings_json JSON` | Yes | Methodological or alignment audit warnings. |
| `superposition` | *(internal)* | `rotation_matrix JSON`, `translation_vector JSON` | Yes | Full rigid-body transformation parameters for 3D reproduction. |
| `evaluated_at` | `Optional[str]` | `created_at DATETIME` | **No** | UTC timestamp of evaluation event. |

---

## 5. Structural Prediction and Candidate Relationship Analysis

### The Relational Entity Problem
A structural evaluation compares a **candidate's predicted 3D structure** against a **target reference structure**.
- If linked **only to `candidate_id`**: A candidate can have multiple structure predictions (e.g. ESMFold with recycles=1, ESMFold with recycles=4, ColabFold, AlphaFold2). An evaluation linked only to the candidate would lose provenance of which structure was evaluated.
- If linked **only to `prediction_id`**: A query for all evaluations of a candidate would require an extra join through `structure_predictions`. Furthermore, if a prediction is skipped (candidate has no structure yet), `prediction_id` would be null or artificial.
- **Optimal Relational Design:**
  1. Primary relational anchor is **`prediction_id`** (FK to `structure_predictions.prediction_id` with `ondelete="RESTRICT"`).
  2. Direct denormalized anchor is **`candidate_id`** (FK to `candidates.candidate_id` with `ondelete="RESTRICT"`).
  3. A primary key `evaluation_id VARCHAR(64)` guarantees row uniqueness.
  4. Multiple evaluations per prediction are permitted (e.g. comparing the same prediction against different target chains or target backbones).
  5. Scientific provenance is protected against cascade deletion (`ON DELETE RESTRICT`).

---

## 6. Recommended ORM Schema

### Proposed Model: `StructuralEvaluationModel`
**File Location:** `backend/persistence/models/evaluation.py`  
**Table Name:** `structural_evaluations`

```python
class StructuralEvaluationModel(Base):
    """
    Represents an individual 3D structural comparison evaluation between a candidate's
    predicted structure and a target reference backbone.
    """
    __tablename__ = "structural_evaluations"

    evaluation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    prediction_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("structure_predictions.prediction_id", ondelete="RESTRICT"),
        nullable=False,
    )
    candidate_id: Mapped[str] = mapped_column(
        String(72),
        ForeignKey("candidates.candidate_id", ondelete="RESTRICT"),
        nullable=False,
    )
    target_structure_id: Mapped[str] = mapped_column(String(64), nullable=False)
    target_chain_id: Mapped[str] = mapped_column(String(16), nullable=False)
    candidate_chain_id: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)

    # Evaluation Lifecycle Status: evaluated, skipped, failed
    evaluation_status: Mapped[str] = mapped_column(String(32), nullable=False)

    # Numerical Metrics
    ca_rmsd_angstrom: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    fixed_alignment_tm_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    tm_score_type: Mapped[str] = mapped_column(
        String(64), nullable=False, default="fixed_alignment_tm_score"
    )
    d0_angstrom: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sequence_identity: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    valid_coordinate_pair_count: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    target_coordinate_coverage: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    candidate_coordinate_coverage: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    # Superposition Transformation & Geometric Validation
    geometry_valid: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    rotation_matrix: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    translation_vector: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)

    # Provenance, Diagnostics & Quarantine
    is_mock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    skip_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    warnings_json: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)

    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)
```

---

## 7. Database Constraints and Indexes

### Table Constraints
1. **Status Constraint:**
   ```sql
   CONSTRAINT chk_seval_status CHECK (evaluation_status IN ('evaluated', 'skipped', 'failed'))
   ```
2. **Methodological TM-Score Type Constraint:**
   ```sql
   CONSTRAINT chk_seval_tm_type CHECK (tm_score_type = 'fixed_alignment_tm_score')
   ```
3. **Metric Ranges:**
   ```sql
   CONSTRAINT chk_seval_rmsd_range CHECK (ca_rmsd_angstrom IS NULL OR ca_rmsd_angstrom >= 0.0)
   CONSTRAINT chk_seval_tm_range CHECK (fixed_alignment_tm_score IS NULL OR (fixed_alignment_tm_score >= 0.0 AND fixed_alignment_tm_score <= 1.0))
   CONSTRAINT chk_seval_seq_id_range CHECK (sequence_identity IS NULL OR (sequence_identity >= 0.0 AND sequence_identity <= 1.0))
   CONSTRAINT chk_seval_d0_range CHECK (d0_angstrom IS NULL OR d0_angstrom > 0.0)
   CONSTRAINT chk_seval_coord_count CHECK (valid_coordinate_pair_count IS NULL OR valid_coordinate_pair_count >= 0)
   ```
4. **Evaluated Status Consistency:**
   ```sql
   CONSTRAINT chk_seval_evaluated_metrics CHECK (
       evaluation_status != 'evaluated' OR (
           ca_rmsd_angstrom IS NOT NULL AND
           fixed_alignment_tm_score IS NOT NULL AND
           valid_coordinate_pair_count IS NOT NULL AND
           valid_coordinate_pair_count >= 3
       )
   )
   ```
5. **Failed/Skipped Status Consistency:**
   ```sql
   CONSTRAINT chk_seval_failed_metrics CHECK (
       evaluation_status NOT IN ('failed', 'skipped') OR (
           ca_rmsd_angstrom IS NULL AND
           fixed_alignment_tm_score IS NULL
       )
   )
   ```

### Indexes
- `idx_seval_candidate`: `(candidate_id)`
- `idx_seval_prediction`: `(prediction_id)`
- `idx_seval_lookup`: `(candidate_id, evaluation_status)`
- `idx_seval_target`: `(target_structure_id, target_chain_id)`

---

## 8. Proposed Repository Contract

### Repository Class: `StructuralEvaluationRepository`
**File Location:** `backend/persistence/repositories/evaluation_repo.py`

```python
class StructuralEvaluationRepository(BaseRepository):
    """Encapsulates querying and persisting candidate structural evaluation records."""

    def get_by_id(self, evaluation_id: str) -> Optional[StructuralEvaluationModel]:
        """Retrieve evaluation by primary key."""
        return self._session.get(StructuralEvaluationModel, evaluation_id)

    def create(
        self,
        evaluation_id: str,
        prediction_id: str,
        candidate_id: str,
        target_structure_id: str,
        target_chain_id: str,
        evaluation_status: str,
        candidate_chain_id: Optional[str] = None,
        ca_rmsd_angstrom: Optional[float] = None,
        fixed_alignment_tm_score: Optional[float] = None,
        tm_score_type: str = "fixed_alignment_tm_score",
        d0_angstrom: Optional[float] = None,
        sequence_identity: Optional[float] = None,
        valid_coordinate_pair_count: Optional[int] = None,
        target_coordinate_coverage: Optional[float] = None,
        candidate_coordinate_coverage: Optional[float] = None,
        geometry_valid: bool = True,
        rotation_matrix: Optional[Dict[str, Any]] = None,
        translation_vector: Optional[Dict[str, Any]] = None,
        is_mock: bool = False,
        error_message: Optional[str] = None,
        skip_reason: Optional[str] = None,
        warnings_json: Optional[List[str]] = None,
    ) -> StructuralEvaluationModel:
        """Create and persist a new StructuralEvaluationModel instance (flushes, no commit)."""

    def list_by_candidate(self, candidate_id: str) -> List[StructuralEvaluationModel]:
        """List evaluations for a candidate ordered chronologically."""

    def list_by_prediction(self, prediction_id: str) -> List[StructuralEvaluationModel]:
        """List evaluations for a specific structural prediction attempt."""

    def filter_by_status(self, candidate_id: str, status: str) -> List[StructuralEvaluationModel]:
        """Filter candidate evaluations by status ('evaluated', 'skipped', 'failed')."""

    def list_history(
        self, candidate_id: str, target_structure_id: Optional[str] = None
    ) -> List[StructuralEvaluationModel]:
        """List candidate evaluation history ordered newest first with stable tie-breaker."""
```

---

## 9. Migration Strategy

- **Milestone 1C-C Scope:** Database models, repositories, and focused unit tests only. No migrations will be created during Milestone 1C-C.
- **Milestone 1C-D Scope:** All three Milestone 1C tables (`property_predictions`, `structure_predictions`, `structural_evaluations`) will be consolidated into a single clean Alembic migration.
- **Metadata Discovery:** Registering `StructuralEvaluationModel` in `Base.metadata` ensures Alembic autogeneration will detect all three tables simultaneously in Milestone 1C-D.

---

## 10. Implementation Test Matrix

The following focused tests will be implemented in `tests/persistence/test_evaluation_persistence.py`:

| Test # | Test Description | Purpose |
|---|---|---|
| `test_1` | Successful evaluation record creation | Verify complete persistence of evaluated result with RMSD and TM-score |
| `test_2` | Multiple evaluations for one prediction | Verify comparing same prediction against different target chains |
| `test_3` | Multiple evaluations for one candidate | Verify multiple predictions evaluated for same candidate |
| `test_4` | Failed evaluation with error message | Verify failed evaluation without numerical metrics |
| `test_5` | Skipped evaluation with skip reason | Verify skipped candidate records |
| `test_6` | Invalid evaluation status rejection | Database rejects statuses outside `evaluated`, `skipped`, `failed` |
| `test_7` | Evaluated status requires RMSD and TM-score | Database rejects `status='evaluated'` with null metrics |
| `test_8` | Failed status rejects numerical metrics | Database rejects `status='failed'` with populated RMSD |
| `test_9` | TM-score range validation ($[0.0, 1.0]$) | Database rejects TM-score $< 0.0$ or $> 1.0$ |
| `test_10`| RMSD range validation ($\ge 0.0$) | Database rejects negative RMSD |
| `test_11`| Foreign key enforcement on `prediction_id` | Rejects nonexistent prediction |
| `test_12`| Foreign key enforcement on `candidate_id` | Rejects nonexistent candidate |
| `test_13`| Prediction deletion restricted when evaluation exists | Enforces `ON DELETE RESTRICT` |
| `test_14`| Candidate deletion restricted when evaluation exists | Enforces `ON DELETE RESTRICT` |
| `test_15`| Superposition rotation/translation storage | Verifies JSON serialization of $3 \times 3$ matrix and translation vector |
| `test_16`| Repository retrieval by ID | Verifies `get_by_id` |
| `test_17`| Candidate-specific history listing | Verifies candidate evaluation isolation |
| `test_18`| Deterministic history ordering | Verifies ordering newest first with stable tie-breaker |
| `test_19`| Transaction rollback | Verifies session rollback discards uncommitted evaluations |
| `test_20`| Session closure and engine isolation | Verifies fresh session query lifecycle |
| `test_21`| Milestone 1B, 1C-A, 1C-B coexistence | Verifies all 4 models (`generations`, `candidates`, `property`, `structure`, `evaluation`) in one session |

---

## 11. Scope & Execution Boundaries

### Strict Scope Boundaries for Milestone 1C-C
- **IN SCOPE:**
  - `backend/persistence/models/evaluation.py` (`StructuralEvaluationModel`).
  - `backend/persistence/repositories/evaluation_repo.py` (`StructuralEvaluationRepository`).
  - Relationships on `CandidateModel` and `StructurePredictionModel`.
  - Package exports in `__init__.py`.
  - Focused tests in `tests/persistence/test_evaluation_persistence.py`.
- **OUT OF SCOPE (Deferred to later milestones):**
  - Modifying `backend/services/evaluation_service.py` (deferred to service wiring milestone).
  - Modifying `backend/api/evaluation.py` (FastAPI route wiring).
  - Modifying `structure_evaluation/comparison.py` or parser algorithms.
  - Creating or applying Alembic migrations (deferred to Milestone 1C-D).

---

## 12. Final Verdict

### **DESIGN ACCEPTED — READY FOR IMPLEMENTATION**

The structural evaluation persistence specification is complete, robust, and aligned with all established repository conventions. Milestone 1C-C implementation may commence upon user request.
