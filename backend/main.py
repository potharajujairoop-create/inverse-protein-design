"""Main entrypoint for the IPDP-2 FastAPI backend service."""

import os
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.api.structure import router as structure_router
from backend.api.generation import router as generation_router
from backend.api.evaluation import router as evaluation_router
from backend.api.colab import router as colab_router
from backend.api.property import router as property_router

app = FastAPI(
    title="IPDP-2: Inverse Protein Design Pipeline API",
    description="Backend API for inverse protein design, multi-model sequence generation, and candidate evaluation.",
    version="1.0.0",
)

# CORS configuration
raw_origins = os.getenv("ALLOWED_ORIGINS", "http://localhost:5173,http://localhost:3000")
allowed_origins = [origin.strip() for origin in raw_origins.split(",") if origin.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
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


@app.get("/health", tags=["System"])
def health_check():
    """Health check endpoint indicating service availability."""
    return {
        "status": "ok",
        "service": "ipdp-2-api",
        "version": "1.0.0",
    }
