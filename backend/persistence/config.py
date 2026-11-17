"""Persistence configuration for IPDP-2."""

import os
from pathlib import Path
from typing import Any, Dict

# Resolve project root deterministically: backend/persistence/config.py -> backend -> persistence -> IPDP-2
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_DB_FILE = DEFAULT_DATA_DIR / "ipdp.db"


def get_project_root() -> Path:
    """Return absolute path to the project root directory."""
    return PROJECT_ROOT


def get_database_url(env_var_name: str = "IPDP_DATABASE_URL") -> str:
    """
    Get configured database URL.
    
    If the environment variable is not set, defaults to a file-based SQLite database
    in the project root's `data/` directory. Relative SQLite paths are resolved against
    the project root so behavior is independent of the current working directory.
    """
    raw_url = os.getenv(env_var_name)
    if not raw_url:
        # Default file-based database in project root
        DEFAULT_DATA_DIR.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{DEFAULT_DB_FILE.as_posix()}"

    # If it's a relative SQLite URL (e.g. sqlite:///data/test.db or sqlite:///./test.db)
    # resolve it relative to PROJECT_ROOT
    if raw_url.startswith("sqlite:///") and not raw_url.startswith("sqlite:///:memory:"):
        path_part = raw_url[len("sqlite:///"):]
        p = Path(path_part)
        if not p.is_absolute():
            resolved_path = (PROJECT_ROOT / p).resolve()
            resolved_path.parent.mkdir(parents=True, exist_ok=True)
            return f"sqlite:///{resolved_path.as_posix()}"

    return raw_url


def get_engine_kwargs(database_url: str) -> Dict[str, Any]:
    """Return engine creation keyword arguments appropriate for the target dialect."""
    kwargs: Dict[str, Any] = {}
    if database_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    return kwargs
