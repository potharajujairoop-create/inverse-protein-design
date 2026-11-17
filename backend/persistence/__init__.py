"""Persistence foundation package for IPDP-2."""

from backend.persistence.config import get_database_url, get_project_root
from backend.persistence.session import (
    create_database_engine,
    create_session_factory,
    session_scope,
    get_db,
    get_engine,
    dispose_engine,
)
from backend.persistence.models.property import PropertyPredictionModel
from backend.persistence.models.structure import StructurePredictionModel
from backend.persistence.models.structural_evaluation import StructuralEvaluationModel
from backend.persistence.repositories.candidate_repo import CandidateSequenceCollisionError
from backend.persistence.repositories.property_repo import PropertyPredictionRepository
from backend.persistence.repositories.structure_repo import StructurePredictionRepository
from backend.persistence.repositories.structural_evaluation_repository import (
    StructuralEvaluationRepository,
)

__all__ = [
    "get_database_url",
    "get_project_root",
    "create_database_engine",
    "create_session_factory",
    "session_scope",
    "get_db",
    "get_engine",
    "dispose_engine",
    "CandidateSequenceCollisionError",
    "PropertyPredictionModel",
    "StructurePredictionModel",
    "StructuralEvaluationModel",
    "PropertyPredictionRepository",
    "StructurePredictionRepository",
    "StructuralEvaluationRepository",
]
