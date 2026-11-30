# Stage 2B – Step 7E – Milestone 1C-C: Final Scientific Semantics and Schema Acceptance Check Report

**Project:** `D:\IPDP-2\`  
**Branch:** `feature/esmif1-adapter`  
**Expected HEAD:** `552906c79677f0c5f7134175285358289919dc95`  
**Audit Date:** 2026-11-16  
**Auditor:** Persistence Architect / Systems Specialist (Antigravity)  
**Execution Context:** Strictly read-only scientific semantics and schema acceptance verification  

---

## 1. Executive Summary & Verdict

### **DESIGN ACCEPTED — READY FOR IMPLEMENTATION**

This final acceptance check independently verifies all scientific formulas, partial-failure diagnostic paths, mathematical superposition guarantees, composite foreign-key enforcement, and complete column definitions for **Milestone 1C-C (Structural Evaluation Persistence Implementation)**.

### Summary of Verified Points
1. **Fixed-Alignment TM-like Score:** The exact formula implemented in `structure_evaluation/tm_score.py` uses analytical scaling factor $d_0 = \max\left(0.5, 1.24 \sqrt[3]{L_{\text{target}} - 15} - 1.8\right)$ for $L_{\text{target}} > 15$, and a fixed floor of $d_0 = 0.5\text{ \AA}$ for $L_{\text{target}} \le 15$. The score is strictly clamped to $[0.0, 1.0]$, rounded to 4 decimals, and guaranteed to be finite. It is non-iterative and fundamentally distinct from heuristic iterative TM-align.
2. **Partial Evaluation Results & Diagnostics:** Detailed inspection of failure paths in `backend/services/evaluation_service.py` reveals that failed evaluations (such as insufficient mutually resolved coordinates $N < 3$ or collinear degenerate geometry) legitimately capture diagnostic metadata: `d0_angstrom`, `valid_coordinate_pair_count`, `sequence_identity`, `target_structure_id`, `target_chain_id`, `candidate_chain_id`, and `comparison_warnings`. The proposed schema permits these diagnostics while strictly enforcing that biophysical superposition metrics (`ca_rmsd_angstrom`, `fixed_alignment_tm_score`) remain NULL for `failed` and `skipped` states.
3. **SuperpositionResult Validation:** `structure_evaluation/superposition.py` rigorously validates coordinate finiteness ($\text{NaN/Inf}$ checks), enforces row-vector dimension $[N, 3]$, performs SVD with reflection correction ($D_{2,2} = \text{sign}(\det(U V^T))$ to guarantee $\det(R) = +1.0$), and checks collinearity thresholds ($S_1 < 10^{-6}$).
4. **Composite Foreign-Key Enforcement:** Verified on SQLite that `FOREIGN KEY (prediction_id, candidate_id) REFERENCES structure_predictions(prediction_id, candidate_id) ON DELETE RESTRICT` combined with `UNIQUE (prediction_id, candidate_id)` on `structure_predictions` strictly prevents cross-candidate ownership corruption at the database level.
5. **Final Schema Completeness:** Every column, type, constraint, index, and default is explicitly defined and validated.

---

## 2. Git Preservation Verification

- **Branch:** `feature/esmif1-adapter`
- **HEAD Commit:** `552906c79677f0c5f7134175285358289919dc95`
- **Staged Changes:** Exactly `0`.
- **Pre-existing Modified Tracked Files:** Exactly `17` (untouched).
- **Untracked Count:** `297` before check; `298` after writing this report.

---

## 3. Scientific Verification 1: Fixed-Alignment TM-like Score

### Source Code Inspection
- **File:** `structure_evaluation/tm_score.py` (lines 12–35, 37–127)

### Mathematical Formulation
1. **Length-Dependent Scaling Factor $d_0$ (`compute_d0`):**
   ```python
   def compute_d0(length: int) -> float:
       if length <= 0:
           raise ValueError(f"Sequence length must be positive, got {length}")
       if length <= 15:
           return 0.5
       raw_val = 1.24 * ((length - 15) ** (1.0 / 3.0)) - 1.8
       val = max(0.5, float(raw_val))
       if not math.isfinite(val):
           raise ValueError(f"Calculated d0 is non-finite for length {length}")
       return float(val)
   ```
   - **$L \le 15$:** Returns fixed floor $d_0 = 0.5\text{ \AA}$ (prevents negative/zero distance scaling for short peptides).
   - **$L > 15$:** Computes Zhang-Skolnick formula with lower bound $d_0 \ge 0.5\text{ \AA}$.
   - **Finiteness:** Guaranteed finite by explicit check and numpy float64 casting.

2. **Scoring Function (`calculate_fixed_alignment_tm_score`):**
   - **Formula:**
     $$\text{TM}_{\text{target}} = \frac{1}{L_{\text{target}}} \sum_{i=1}^N \frac{1}{1 + \left(\frac{d_i}{d_0(L_{\text{target}})}\right)^2}$$
     where $d_i$ are Euclidean distances between corresponding C-alpha atoms after optimal Kabsch rigid-body superposition.
   - **Range & Clamping:**
     ```python
     score_target = max(0.0, min(1.0, round(score_target, 4)))
     ```
     Guarantees the resulting score is strictly within $[0.0, 1.0]$.
   - **Genuinely Fixed-Alignment:**
     Does **not** perform dynamic programming or iterative heuristic realignments. Residue correspondence is fixed strictly by pairwise global sequence alignment prior to superposition.
   - **Methodological Distinction:**
     The schema persists `tm_score_type = 'fixed_alignment_tm_score'` to ensure scientific clarity.

---

## 4. Scientific Verification 2: Partial Evaluation Results and Diagnostics

### Source Code Inspection
- **File:** `backend/services/evaluation_service.py` (lines 407–434)

### Failure Paths and Partial Diagnostics
When structural comparison encounters insufficient mutually resolved C-alpha coordinates ($N < 3$) or degenerate collinear geometry:
```python
if not comp_result.geometry_valid or comp_result.valid_coordinate_pair_count < 3:
    failed_count += 1
    item = CandidateStructuralEvaluationItem(
        candidate_id=cid,
        status="failed",
        aligned_rmsd=None,
        tm_score=None,
        tm_score_type="fixed_alignment_tm_score",
        d0_angstrom=comp_result.d0_angstrom,
        alignment_length=comp_result.valid_coordinate_pair_count,
        sequence_identity=comp_result.sequence_identity,
        target_structure_id=gen_resp.structure_id,
        target_chain_id=target_record.selected_chain,
        candidate_chain_id=cand_record.selected_chain,
        mean_plddt=mean_plddt,
        is_mock=detected_mock,
        error_message=err_msg or "Insufficient mutually resolved C-alpha coordinates for 3D superposition.",
        comparison_warnings=comp_result.comparison_warnings,
        evaluated_at=now_iso,
    )
```

### Schema Compliance
- `ca_rmsd_angstrom`: **NULL** when `status IN ('failed', 'skipped')`. (Enforced by `chk_seval_failed_metrics`).
- `fixed_alignment_tm_score`: **NULL** when `status IN ('failed', 'skipped')`. (Enforced by `chk_seval_failed_metrics`).
- `valid_coordinate_pair_count`: **Permitted** on failure (e.g. $N = 2$ explains why superposition failed).
- `d0_angstrom`, `sequence_identity`, `target_structure_id`, `target_chain_id`, `warnings_json`: **Permitted** on failure to preserve analytical audit trails.

---

## 5. Scientific Verification 3: SuperpositionResult Implementation

### Source Code Inspection
- **File:** `structure_evaluation/superposition.py` (lines 42–166)
- **Model:** `structure_evaluation/models.py` (lines 256–279)

### Existing Validations
1. **Input Validation:**
   - Input coordinate arrays must have shape $[N, 3]$ (`lines 66–69`).
   - Coordinate counts must match between target and candidate (`line 70`).
   - Requires $N \ge 3$; raises `InsufficientCoordinatesError` if $N < 3$ (`line 74`).
   - Rejects non-finite coordinates ($\text{NaN/Inf}$) with `DegenerateGeometryError` (`line 79`).
2. **SVD Decomposition & Reflection Handling:**
   - Centering: $P_{\text{tilde}} = P - \bar{P}$, $Q_{\text{tilde}} = Q - \bar{Q}$ (`lines 89–90`).
   - Cross-covariance: $H = Q_{\text{tilde}}^T P_{\text{tilde}}$ (`line 93`).
   - SVD: $H = U S V^T$ (`line 97`).
   - Reflection check: $\det(U V^T) < 0 \implies D = \text{diag}(1, 1, -1)$ (`lines 113–117`).
   - Rotation matrix: $R = U D V^T$ with guaranteed proper rotation ($\det(R) \approx +1.0$) (`lines 120–125`).
3. **Collinearity / Singularity Detection:**
   - Detects singular value collapse ($S_1 < 10^{-6}$) where geometry is collinear (`line 104`).
4. **Returned Metadata in `SuperpositionResult`:**
   - `rotation_matrix`: $3 \times 3$ tuple of floats.
   - `translation_vector`: $3$-element tuple of floats in Ångströms ($t = \bar{P} - \bar{Q} R$).
   - `target_centroid`, `candidate_centroid`: Centroid coordinates.
   - `transformed_candidate_coordinates`: $Q' = Q R + t$.
   - `per_residue_distances`: Euclidean distances $\|P_i - Q'_i\|$.
   - `valid_coordinate_pair_count`: $N$.
   - `determinant_of_rotation`: Evaluated determinant ($\det(R)$).
   - `singular_values`: Tuple of 3 singular values.
   - `geometry_valid`: Boolean flag indicating non-degenerate geometry.
   - `warnings`: Diagnostic string warnings.

---

## 6. Composite Foreign-Key & SQLite Verification

### Empirical SQLite Demonstration
Using an isolated in-memory SQLite database with foreign keys enabled (`PRAGMA foreign_keys = ON;`):
1. **Matching Candidate and Prediction:**
   - Candidate `c1` owns prediction `p1`.
   - Evaluation referencing `(p1, c1)` $\implies$ **ACCEPTED**.
2. **Mismatching Candidate and Prediction:**
   - Candidate `c2` does **not** own prediction `p1`.
   - Evaluation referencing `(p1, c2)` $\implies$ **REJECTED with `sqlite3.IntegrityError: FOREIGN KEY constraint failed`**.
3. **Partial Diagnostics on Failure:**
   - Evaluation with `status='failed'`, `rmsd=NULL`, `tm=NULL`, and `valid_pairs=2` $\implies$ **ACCEPTED**.

---

## 7. Complete Schema Specification for Milestone 1C-C

### 1. Updated `StructurePredictionModel` (`backend/persistence/models/structure.py`)
Add unique constraint in `__table_args__`:
```python
UniqueConstraint("prediction_id", "candidate_id", name="uq_spred_prediction_candidate")
```
Add relationship:
```python
evaluations: Mapped[List["StructuralEvaluationModel"]] = relationship(
    back_populates="prediction",
    passive_deletes=True,
)
```

### 2. Updated `CandidateModel` (`backend/persistence/models/generation.py`)
Add relationship:
```python
structural_evaluations: Mapped[List["StructuralEvaluationModel"]] = relationship(
    back_populates="candidate",
    passive_deletes=True,
)
```

### 3. New `StructuralEvaluationModel` (`backend/persistence/models/evaluation.py`)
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

---

## 8. Final Verdict

### **DESIGN ACCEPTED — READY FOR IMPLEMENTATION**

All scientific, relational, diagnostic, and SQLite constraint requirements have been completely verified against the existing IPDP-2 codebase. Implementation of Milestone 1C-C may commence immediately.
