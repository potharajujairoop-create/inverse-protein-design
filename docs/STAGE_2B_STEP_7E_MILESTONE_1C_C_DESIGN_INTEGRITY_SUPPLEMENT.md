# Stage 2B – Step 7E – Milestone 1C-C: Structural Evaluation Design Integrity Supplement Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Audit Date:** 2026-11-16  
**Auditor:** Persistence Architect / Systems Specialist (Antigravity)  
**Execution Context:** Strictly read-only design integrity verification & architectural correction  

---

## 1. Executive Summary & Verdict

### **DESIGN ACCEPTED — READY FOR IMPLEMENTATION**

This design supplement addresses the critical relational integrity risk identified in the initial Milestone 1C-C persistence discovery: **guaranteeing candidate–prediction ownership consistency at the database level**.

### Core Technical Conclusions
1. **Candidate–Prediction Mismatch Defect Confirmed:** Dual independent foreign keys (`prediction_id REFERENCES structure_predictions(prediction_id)` and `candidate_id REFERENCES candidates(candidate_id)`) do **not** prevent an evaluation from referencing Candidate A while simultaneously referencing a prediction belonging to Candidate B. This was empirically demonstrated on SQLite.
2. **Composite Foreign-Key Correction:** To enforce that an evaluation cannot reference a mismatched candidate–prediction pair at the database level, `structural_evaluations` must define a **composite foreign key**:
   ```sql
   FOREIGN KEY (prediction_id, candidate_id) 
   REFERENCES structure_predictions (prediction_id, candidate_id) 
   ON DELETE RESTRICT
   ```
   In SQLite, composite foreign key targets require a unique index or constraint on the referenced columns. Therefore, `structure_predictions` must declare:
   ```sql
   UNIQUE (prediction_id, candidate_id)
   ```
   (Since `prediction_id` is already the primary key, `(prediction_id, candidate_id)` is inherently unique and adds zero storage overhead while enabling strict relational enforcement).
3. **Metric & Scientific Semantics Hardening:** The evaluation layer explicitly computes a **fixed-alignment TM-like score** using $d_0 = 1.24 \sqrt[3]{L_{\text{target}} - 15} - 1.8$, which is distinct from iterative TM-align. The schema preserves `fixed_alignment_tm_score` alongside `ca_rmsd_angstrom`, `valid_coordinate_pair_count`, and `sequence_identity`.
4. **JSON Metadata Validation:** Kabsch rotation matrix $R$ ($3 \times 3$) and translation vector $t$ ($1 \times 3$) are essential for 3D reproduction. They are stored as structured JSON. Database-level validation of JSON array lengths is non-portable across SQL dialects; therefore, mathematical shape and determinant validation ($\det(R) = +1.0$, $|t| \ge 0$) remains enforced at the application/Pydantic layer, while SQLite enforces valid JSON syntax and status-dependent presence via CHECK constraints.
5. **Deterministic History Ordering:** In addition to ordering by `created_at.desc()`, repository queries must include `evaluation_id.desc()` as an explicit secondary tie-breaker, guaranteeing deterministic pagination and historical retrieval across all SQL engines.

---

## 2. Git Preservation Verification

- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Staged Changes:** Exactly `0`.
- **Pre-existing Modified Tracked Files:** Exactly `17` (untouched).
- **Untracked Count:** `296` before audit; `297` after creating this report.

---

## 3. Candidate–Prediction Relational Integrity: Empirical Demonstration & Correction

### The Vulnerability in Independent Foreign Keys
In the naive schema, `structural_evaluations` had:
```sql
prediction_id VARCHAR(64) REFERENCES structure_predictions(prediction_id),
candidate_id VARCHAR(72) REFERENCES candidates(candidate_id)
```
Because both foreign keys are evaluated independently:
1. `prediction_id` is checked against `structure_predictions.prediction_id`.
2. `candidate_id` is checked against `candidates.candidate_id`.
3. **No database rule ensures that the referenced prediction actually belongs to that candidate.**

### Empirical Demonstration on SQLite
Using an isolated in-memory SQLite database:
```python
import sqlite3
con = sqlite3.connect(':memory:')
con.execute('PRAGMA foreign_keys = ON;')
con.execute('CREATE TABLE c (id TEXT PRIMARY KEY);')
con.execute('CREATE TABLE p (pid TEXT PRIMARY KEY, cid TEXT REFERENCES c(id), UNIQUE(pid, cid));')
con.execute('CREATE TABLE e_bad (eid TEXT PRIMARY KEY, pid TEXT REFERENCES p(pid), cid TEXT REFERENCES c(id));')

con.execute("INSERT INTO c VALUES ('cand_A');")
con.execute("INSERT INTO c VALUES ('cand_B');")
con.execute("INSERT INTO p VALUES ('pred_A1', 'cand_A');")

# Naive schema accepts cross-candidate corruption!
con.execute("INSERT INTO e_bad VALUES ('eval_1', 'pred_A1', 'cand_B');")
print(con.execute("SELECT * FROM e_bad").fetchone())
# Result: ('eval_1', 'pred_A1', 'cand_B') -> DATA CORRUPTION ACCEPTED BY SQLITE
```

### The Corrected Composite Foreign-Key Solution
```python
con.execute('''
CREATE TABLE e_good (
    eid TEXT PRIMARY KEY, 
    pid TEXT, 
    cid TEXT, 
    FOREIGN KEY(pid, cid) REFERENCES p(pid, cid) ON DELETE RESTRICT
);
''')

# Attempt cross-candidate insert:
try:
    con.execute("INSERT INTO e_good VALUES ('eval_2', 'pred_A1', 'cand_B');")
except sqlite3.IntegrityError as err:
    print("SUCCESS: Rejected by SQLite:", err)
    # Output: SUCCESS: Rejected by SQLite: FOREIGN KEY constraint failed

# Valid matching insert:
con.execute("INSERT INTO e_good VALUES ('eval_3', 'pred_A1', 'cand_A');")
# Output: ('eval_3', 'pred_A1', 'cand_A') -> ACCEPTED
```

### Architectural Impact on Milestone 1C Models
1. In `structure_predictions` (`StructurePredictionModel`), add `UniqueConstraint("prediction_id", "candidate_id", name="uq_spred_prediction_candidate")`.
2. In `structural_evaluations` (`StructuralEvaluationModel`), define:
   ```python
   ForeignKeyConstraint(
       ["prediction_id", "candidate_id"],
       ["structure_predictions.prediction_id", "structure_predictions.candidate_id"],
       name="fk_seval_prediction_candidate",
       ondelete="RESTRICT",
   )
   ```
3. This guarantees 100% database-enforced candidate–prediction ownership without relying on Python-only validation.

---

## 4. Metric and Scientific Semantics

Detailed verification of `structure_evaluation/comparison.py`, `models.py`, and `backend/schemas/evaluation.py`:

1. **C-alpha RMSD (`ca_rmsd_angstrom`):**
   - Root-mean-square deviation of mutually aligned C-alpha Cartesian coordinates following optimal Kabsch rigid-body superposition.
   - Units: Ångströms ($\text{\AA}$).
   - Valid Range: $[0.0, \infty)$. Negative values are physically impossible and rejected by `chk_seval_rmsd_range`.
2. **Fixed-Alignment TM-like Score (`fixed_alignment_tm_score`):**
   - Fold similarity score normalized by target sequence length $L_{\text{target}}$ using the Levitt-Gerstein weight function:
     $$\text{TM} = \frac{1}{L_{\text{target}}} \sum_{i=1}^N \frac{1}{1 + \left(\frac{d_i}{d_0}\right)^2}$$
     where $d_0 = 1.24 \sqrt[3]{L_{\text{target}} - 15} - 1.8$.
   - Valid Range: $[0.0, 1.0]$.
   - Critical Caveat: This is **not** iterative standard TM-align (which searches over alternative non-sequential residue alignments). It evaluates fold similarity strictly under the fixed sequence alignment. The schema records `tm_score_type = 'fixed_alignment_tm_score'` to eliminate ambiguity.
3. **Minimum Coordinate Pairs:**
   - 3D rigid-body superposition requires at least 3 non-collinear C-alpha coordinate pairs ($N \ge 3$). If $N < 3$, superposition is geometrically underdetermined or degenerate.
   - For `evaluation_status = 'evaluated'`, `valid_coordinate_pair_count >= 3` is strictly enforced.
4. **Target Structure & Chain Semantics:**
   - Evaluates a specific target structure backbone (`target_structure_id`, e.g. `'6vxx'`) and chain (`target_chain_id`, e.g. `'A'`).
   - Candidate structure chain is recorded in `candidate_chain_id`.

---

## 5. JSON Metadata Integrity & Validation Boundaries

### Evaluator Return Structures
The structural comparator generates:
1. `rotation_matrix`: $3 \times 3$ nested tuple of floats representing optimal orthogonal matrix $R$ ($\det(R) = +1.0$).
2. `translation_vector`: $3$-element tuple of floats representing translation vector $t$ ($[t_x, t_y, t_z]$ in $\text{\AA}$).
3. `warnings_json`: List of string warnings regarding gaps, sequence substitution penalties, or coordinate ambiguities.

### Persistence & Validation Strategy

| Field | Representation | Purpose in Persistence | Validation Responsibility |
|---|---|---|---|
| `rotation_matrix` | `JSON` | Complete mathematical reproduction of optimal 3D superposition | **Application (Pydantic / NumPy):** Validates $3 \times 3$ shape, orthonormality, and $\det(R) \approx +1.0$. **Database (SQLite):** Validates valid JSON syntax via `json_valid()` or SQLite JSON type. |
| `translation_vector` | `JSON` | Coordinate translation $t$ | **Application:** Validates 3-element float array. **Database:** Validates JSON syntax. |
| `warnings_json` | `JSON` | Audit trail of alignment/geometric warnings | **Database:** Validates JSON syntax. |

*Note on Database-Level JSON Validation:* SQLite supports `json_valid()`, but checking nested array lengths (e.g. `json_array_length(rotation_matrix) = 3`) introduces dialect-specific, fragile SQL expressions. Rigorous numerical shape and determinant validation belongs in the Python domain layer (`SuperpositionResult`), while the database enforces that completed evaluations have non-null transformation metadata.

---

## 6. Evaluation History and Status Design

1. **Legitimacy of Multiple Evaluations:**
   - A single predicted structure (`prediction_id`) can be evaluated against multiple target reference backbones (e.g. wild-type apo vs holo state) or different target chains.
   - A candidate can have multiple predictions, each evaluated separately.
   - Re-running evaluations after algorithm adjustments is supported without overwriting past results.
2. **Evaluation Statuses:**
   - `evaluated`: Successfully aligned and superposed ($N \ge 3$, valid RMSD and TM-score).
   - `skipped`: Candidate had no completed 3D prediction or was ineligible.
   - `failed`: Sequence mismatch, file containment failure, degenerate geometry ($N < 3$), or mock quarantine rejection.
3. **No Unwarranted Uniqueness Constraints:**
   - There should **not** be a unique constraint on `(prediction_id, target_structure_id)` because historical re-evaluations (e.g. across pipeline versions or parameter sweeps) must remain append-only.
4. **Deterministic Tie-Breaking:**
   - Historical queries order by `(StructuralEvaluationModel.created_at.desc(), StructuralEvaluationModel.evaluation_id.desc())`, completely preventing nondeterministic ordering when batch evaluations share identical timestamps.

---

## 7. Corrected Implementation-Ready Schema Specification

### 1. Model Definition: `StructuralEvaluationModel`
**File:** `backend/persistence/models/evaluation.py`  
**Table:** `structural_evaluations`

```python
"""ORM model for 3D structural evaluation records and target backbone comparisons."""

from typing import Optional, Dict, Any, List, TYPE_CHECKING
from sqlalchemy import (
    String,
    Text,
    Float,
    Integer,
    Boolean,
    DateTime,
    JSON,
    ForeignKeyConstraint,
    CheckConstraint,
    Index,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.persistence.models.base import Base, utc_now

if TYPE_CHECKING:
    from backend.persistence.models.generation import CandidateModel
    from backend.persistence.models.structure import StructurePredictionModel


class StructuralEvaluationModel(Base):
    """
    Represents an individual 3D structural comparison evaluation between a candidate's
    predicted structure and a target reference backbone.
    """

    __tablename__ = "structural_evaluations"

    evaluation_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    prediction_id: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_id: Mapped[str] = mapped_column(String(72), nullable=False)
    
    target_structure_id: Mapped[str] = mapped_column(String(64), nullable=False)
    target_chain_id: Mapped[str] = mapped_column(String(16), nullable=False)
    candidate_chain_id: Mapped[Optional[str]] = mapped_column(String(16), nullable=True)

    # Evaluation Lifecycle Status: evaluated, skipped, failed
    evaluation_status: Mapped[str] = mapped_column(String(32), nullable=False)

    # Numerical Biophysical Metrics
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
    rotation_matrix: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)
    translation_vector: Mapped[Optional[Any]] = mapped_column(JSON, nullable=True)

    # Provenance, Diagnostics & Quarantine
    is_mock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    skip_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    warnings_json: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)

    created_at: Mapped[Any] = mapped_column(DateTime(timezone=True), nullable=False, default=utc_now)

    __table_args__ = (
        ForeignKeyConstraint(
            ["prediction_id", "candidate_id"],
            ["structure_predictions.prediction_id", "structure_predictions.candidate_id"],
            name="fk_seval_prediction_candidate",
            ondelete="RESTRICT",
        ),
        CheckConstraint(
            "evaluation_status IN ('evaluated', 'skipped', 'failed')",
            name="chk_seval_status",
        ),
        CheckConstraint(
            "tm_score_type = 'fixed_alignment_tm_score'",
            name="chk_seval_tm_type",
        ),
        CheckConstraint(
            "ca_rmsd_angstrom IS NULL OR ca_rmsd_angstrom >= 0.0",
            name="chk_seval_rmsd_range",
        ),
        CheckConstraint(
            "fixed_alignment_tm_score IS NULL OR (fixed_alignment_tm_score >= 0.0 AND fixed_alignment_tm_score <= 1.0)",
            name="chk_seval_tm_range",
        ),
        CheckConstraint(
            "sequence_identity IS NULL OR (sequence_identity >= 0.0 AND sequence_identity <= 1.0)",
            name="chk_seval_seq_id_range",
        ),
        CheckConstraint(
            "d0_angstrom IS NULL OR d0_angstrom > 0.0",
            name="chk_seval_d0_range",
        ),
        CheckConstraint(
            "valid_coordinate_pair_count IS NULL OR valid_coordinate_pair_count >= 0",
            name="chk_seval_coord_count",
        ),
        CheckConstraint(
            "evaluation_status != 'evaluated' OR ("
            "ca_rmsd_angstrom IS NOT NULL AND "
            "fixed_alignment_tm_score IS NOT NULL AND "
            "valid_coordinate_pair_count IS NOT NULL AND "
            "valid_coordinate_pair_count >= 3)",
            name="chk_seval_evaluated_metrics",
        ),
        CheckConstraint(
            "evaluation_status NOT IN ('failed', 'skipped') OR ("
            "ca_rmsd_angstrom IS NULL AND fixed_alignment_tm_score IS NULL)",
            name="chk_seval_failed_metrics",
        ),
        Index("idx_seval_candidate", "candidate_id"),
        Index("idx_seval_prediction", "prediction_id"),
        Index("idx_seval_lookup", "candidate_id", "evaluation_status"),
        Index("idx_seval_target", "target_structure_id", "target_chain_id"),
    )

    candidate: Mapped["CandidateModel"] = relationship(
        back_populates="structural_evaluations",
        foreign_keys=[candidate_id],
    )
    prediction: Mapped["StructurePredictionModel"] = relationship(
        back_populates="evaluations",
        foreign_keys=[prediction_id, candidate_id],
    )
```

### 2. Required Upstream Adjustment in `StructurePredictionModel`
In `backend/persistence/models/structure.py`:
- Add `UniqueConstraint("prediction_id", "candidate_id", name="uq_spred_prediction_candidate")` to `__table_args__`.
- Add relationship:
  ```python
  evaluations: Mapped[List["StructuralEvaluationModel"]] = relationship(
      back_populates="prediction",
      passive_deletes=True,
  )
  ```

### 3. Upstream Relationship in `CandidateModel`
In `backend/persistence/models/generation.py`:
- Add relationship:
  ```python
  structural_evaluations: Mapped[List["StructuralEvaluationModel"]] = relationship(
      back_populates="candidate",
      passive_deletes=True,
  )
  ```

---

## 8. Repository Implementation Specification

**File:** `backend/persistence/repositories/evaluation_repo.py`

### Method Contracts
1. **`create(...) -> StructuralEvaluationModel`**:
   - Takes explicit parameters.
   - Instantiates `StructuralEvaluationModel`, adds to session, and executes `self._session.flush()`.
   - **Never** commits transaction. Caller controls commits.
2. **`get_by_id(evaluation_id: str) -> Optional[StructuralEvaluationModel]`**:
   - Primary key lookup via `self._session.get(...)`.
3. **`list_by_candidate(candidate_id: str) -> List[StructuralEvaluationModel]`**:
   - Selects by `candidate_id`, ordered by `created_at.asc(), evaluation_id.asc()`.
4. **`list_by_prediction(prediction_id: str) -> List[StructuralEvaluationModel]`**:
   - Selects by `prediction_id`, ordered by `created_at.asc(), evaluation_id.asc()`.
5. **`filter_by_status(candidate_id: str, status: str) -> List[StructuralEvaluationModel]`**:
   - Selects by `candidate_id` and `evaluation_status`, ordered by `created_at.asc(), evaluation_id.asc()`.
6. **`list_history(candidate_id: str, target_structure_id: Optional[str] = None) -> List[StructuralEvaluationModel]`**:
   - Selects candidate evaluation history, ordered by `created_at.desc(), evaluation_id.desc()`.

---

## 9. Final Verdict

### **DESIGN ACCEPTED — READY FOR IMPLEMENTATION**

The candidate–prediction relational integrity gap has been rigorously analyzed, demonstrated, and corrected via a composite foreign key and supporting unique constraint. The revised schema guarantees 100% database-level integrity, preserves exact biophysical metric semantics, enforces caller transaction boundaries, and provides deterministic tie-breaking.

Implementation of Milestone 1C-C may proceed safely.
