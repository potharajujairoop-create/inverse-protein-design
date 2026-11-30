"""Main entrypoint for the IPDP-2 FastAPI backend service."""

import os
from pathlib import Path
from contextlib import asynccontextmanager
from typing import Optional
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(dotenv_path=PROJECT_ROOT / ".env")

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import sessionmaker, Session

from backend.persistence.session import get_session_factory
from backend.services.colab_service import colab_service
from backend.services.generation_service import generation_service
from backend.services.evaluation_service import evaluation_service
from backend.services.property_service import property_service
from backend.services.ranking_service import ranking_service

from backend.api.structure import router as structure_router
from backend.api.generation import router as generation_router
from backend.api.evaluation import router as evaluation_router
from backend.api.colab import router as colab_router
from backend.api.property import router as property_router
from backend.api.ranking import router as ranking_router


def configure_services(session_factory: Optional[sessionmaker[Session]] = None) -> None:
    """Explicitly wire persistence session factories into application services."""
    factory = session_factory or get_session_factory()
    colab_service.set_session_factory(factory)
    generation_service.set_session_factory(factory)
    evaluation_service.set_session_factory(factory)
    property_service.set_session_factory(factory)
    ranking_service.set_session_factory(factory)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan context manager configuring services on startup."""
    configure_services()
    yield


app = FastAPI(
    title="IPDP-2: Inverse Protein Design Pipeline API",
    description="Backend API for inverse protein design, multi-model sequence generation, and candidate evaluation.",
    version="1.0.0",
    lifespan=lifespan,
)

# CORS configuration
raw_origins = os.getenv(
    "ALLOWED_ORIGINS",
    "http://localhost:5173,http://127.0.0.1:5173,http://localhost:3000,http://127.0.0.1:3000,http://localhost:4173,http://127.0.0.1:4173",
)
allowed_origins = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1)(:[0-9]+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Register sub-routers
app.include_router(structure_router)
app.include_router(generation_router)
app.include_router(evaluation_router)
app.include_router(colab_router)
app.include_router(property_router)
app.include_router(ranking_router)


@app.get("/health", tags=["System"])
def health_check():
    """Health check endpoint indicating service availability."""
    return {
        "status": "ok",
        "service": "ipdp-2-api",
        "version": "1.0.0",
    }
