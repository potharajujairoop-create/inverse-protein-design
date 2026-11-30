"""ORM models for multi-objective Pareto ranking runs and candidate-level results."""

from typing import Any, Dict, List, Optional, TYPE_CHECKING
from sqlalchemy import (
    String,
    Text,
    Integer,
    Float,
    Boolean,
    DateTime,
    JSON,
    ForeignKey,
    ForeignKeyConstraint,
    UniqueConstraint,
    CheckConstraint,
    Index,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.persistence.models.base import Base, utc_now

if TYPE_CHECKING:
    from backend.persistence.models.generation import GenerationModel, CandidateModel


class RankingRunModel(Base):
    """
    Represents an immutable execution run of multi-objective candidate ranking.
    
    Captures the objective profile, algorithm version, input snapshot summary,
    Pareto front counts, and operational diagnostics. Supports multiple historical
    ranking runs per generation.
    """

    __tablename__ = "ranking_runs"

    ranking_run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    generation_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("generations.generation_id", ondelete="RESTRICT"),
        nullable=False,
    )
    profile_id: Mapped[str] = mapped_column(String(64), nullable=False)
    profile_name: Mapped[str] = mapped_column(String(128), nullable=False)
    algorithm_version: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="deb_fast_non_dominated_sort_v1",
    )
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="completed",
    )
    total_candidates: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    unique_sequences: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    eligible_candidates: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    ineligible_candidates: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    total_fronts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    front_counts: Mapped[Optional[Dict[str, int]]] = mapped_column(JSON, nullable=True)
    cohort_fingerprint: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    allow_mock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    warnings: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)
    execution_metadata: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[Any] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('completed', 'failed', 'no_eligible_candidates')",
            name="chk_ranking_run_status",
        ),
        CheckConstraint("total_candidates >= 0", name="chk_ranking_run_total_cands"),
        CheckConstraint("unique_sequences >= 0", name="chk_ranking_run_unique_seqs"),
        CheckConstraint("eligible_candidates >= 0", name="chk_ranking_run_eligible_cands"),
        CheckConstraint("ineligible_candidates >= 0", name="chk_ranking_run_ineligible_cands"),
        CheckConstraint("total_fronts >= 0", name="chk_ranking_run_total_fronts"),
        UniqueConstraint("ranking_run_id", "generation_id", name="uq_ranking_runs_run_gen"),
        Index("idx_ranking_runs_gen", "generation_id"),
        Index("idx_ranking_runs_created", "created_at"),
    )

    # Relationship to generation run
    generation: Mapped["GenerationModel"] = relationship()

    # Relationship to candidate-level results
    results: Mapped[List["CandidateRankingResultModel"]] = relationship(
        back_populates="ranking_run",
        cascade="all, delete-orphan",
        passive_deletes=True,
        primaryjoin=(
            "and_("
            "RankingRunModel.ranking_run_id == CandidateRankingResultModel.ranking_run_id, "
            "RankingRunModel.generation_id == CandidateRankingResultModel.generation_id"
            ")"
        ),
    )


class CandidateRankingResultModel(Base):
    """
    Represents the evaluation outcome for an individual candidate sequence in a ranking run.
    
    Persists exact raw objective scores, Pareto rank, eligibility classification,
    duplicate occurrence aggregation, and exclusion diagnostics.
    """

    __tablename__ = "candidate_ranking_results"

    ranking_result_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    ranking_run_id: Mapped[str] = mapped_column(
        String(64),
        ForeignKey("ranking_runs.ranking_run_id", ondelete="CASCADE"),
        nullable=False,
    )
    generation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    candidate_id: Mapped[str] = mapped_column(
        String(72),
        ForeignKey("candidates.candidate_id", ondelete="RESTRICT"),
        nullable=False,
    )
    sequence_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    sequence_length: Mapped[int] = mapped_column(Integer, nullable=False)

    # Pareto and Eligibility Classification
    pareto_rank: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    pareto_status: Mapped[str] = mapped_column(String(32), nullable=False)
    eligibility_status: Mapped[str] = mapped_column(String(32), nullable=False)
    exclusion_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    # Profile A Objective Scores
    solubility_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    melting_temperature_score: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    raw_objectives: Mapped[Optional[Dict[str, Optional[float]]]] = mapped_column(JSON, nullable=True)
    missing_objectives: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)

    # Duplicate Aggregation & Provenance
    occurrence_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_duplicate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    aggregated_candidate_ids: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)
    source_models: Mapped[Optional[List[str]]] = mapped_column(JSON, nullable=True)
    is_mock: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    provenance_snapshot: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)

    created_at: Mapped[Any] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
    )

    __table_args__ = (
        CheckConstraint(
            "pareto_status IN ('pareto_optimal', 'dominated', 'unranked')",
            name="chk_crank_pareto_status",
        ),
        CheckConstraint(
            "eligibility_status IN ('eligible', 'ineligible')",
            name="chk_crank_elig_status",
        ),
        CheckConstraint(
            "(eligibility_status = 'eligible' AND pareto_rank IS NOT NULL) OR (eligibility_status = 'ineligible' AND pareto_rank IS NULL)",
            name="chk_crank_elig_rank_consistency",
        ),
        CheckConstraint("occurrence_count >= 1", name="chk_crank_occurrence_count"),
        ForeignKeyConstraint(
            ["ranking_run_id", "generation_id"],
            ["ranking_runs.ranking_run_id", "ranking_runs.generation_id"],
            name="fk_crank_run_generation",
            ondelete="CASCADE",
        ),
        Index("idx_crank_run", "ranking_run_id"),
        Index("idx_crank_cand", "candidate_id"),
        Index("idx_crank_lookup", "ranking_run_id", "pareto_rank"),
        Index("idx_crank_gen", "generation_id"),
    )

    ranking_run: Mapped["RankingRunModel"] = relationship(
        back_populates="results",
        primaryjoin=(
            "and_("
            "CandidateRankingResultModel.ranking_run_id == RankingRunModel.ranking_run_id, "
            "CandidateRankingResultModel.generation_id == RankingRunModel.generation_id"
            ")"
        ),
    )
    candidate: Mapped["CandidateModel"] = relationship()
