"""
tests/ranking/conftest.py

Global test-suite isolation safeguard enforcing strict database isolation
for all ranking tests in IPDP-2.

Prevents:
1. Unconfigured RankingService fallback to production data/ipdp.db via get_session_factory().
2. Explicitly production-bound session factories passed to RankingService or ranking persistence.
3. Accidental writes or mutations to the production SQLite database.
"""

from contextlib import contextmanager
from pathlib import Path
from typing import Any, Generator, Optional
import pytest
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

import backend.services.ranking_service as ranking_service_module
from backend.services.ranking_service import RankingService


PROD_DB_PATH = Path("data/ipdp.db").resolve()


class ProductionDatabaseAccessError(RuntimeError):
    """Raised when ranking tests attempt to access or fall back to the production database."""
    pass


def get_session_factory_url(session_factory: Any) -> str:
    """Extract bind URL from sessionmaker, engine, or session object."""
    if session_factory is None:
        return ""
    if isinstance(session_factory, Engine):
        return str(session_factory.url)
    bind = getattr(session_factory, "kw", {}).get("bind") or getattr(session_factory, "bind", None)
    if bind is not None and hasattr(bind, "url"):
        return str(bind.url)
    return ""


def is_production_db_url(url_str: str) -> bool:
    """Determine if a database URL targets the production SQLite database data/ipdp.db."""
    if not url_str:
        return False
    clean_url = url_str.lower().replace("\\", "/")
    if ":memory:" in clean_url or "%3amemory%3a" in clean_url:
        return False

    if "ipdp.db" in clean_url:
        return True

    path_part = url_str
    for prefix in ["sqlite+pysqlite:///", "sqlite:///", "sqlite+pysqlite://", "sqlite://"]:
        if path_part.lower().startswith(prefix):
            path_part = path_part[len(prefix):]
            break

    try:
        if Path(path_part).resolve() == PROD_DB_PATH:
            return True
    except Exception:
        pass
    return False


@pytest.fixture(autouse=True)
def enforce_ranking_test_database_isolation(monkeypatch):
    """
    Autouse fixture that automatically enforces database isolation across all ranking tests.

    Safeguards:
    1. Intercepts `ranking_service_module.session_scope`:
       - Blocks calls when `session_factory` is None (preventing silent fallback to production DB).
       - Blocks calls when `session_factory` targets `data/ipdp.db`.
       - Allows valid isolated in-memory session factories.
    2. Intercepts `ranking_service_module.get_session_factory`:
       - Unconditionally blocks invocation with ProductionDatabaseAccessError.
    3. Guards `RankingService.__init__` and `RankingService.set_session_factory`:
       - Rejects explicitly production-bound session factories immediately.
    """
    orig_ranking_session_scope = ranking_service_module.session_scope
    orig_ranking_init = RankingService.__init__
    orig_set_session_factory = RankingService.set_session_factory

    @contextmanager
    def guarded_ranking_session_scope(
        session_factory: Optional[sessionmaker[Session]] = None,
    ) -> Generator[Session, None, None]:
        if session_factory is None:
            raise ProductionDatabaseAccessError(
                "PRODUCTION DATABASE ACCESS BLOCKED: RankingService._session_factory is None. "
                "Silent fallback to get_session_factory() and production data/ipdp.db is prohibited "
                "during ranking tests. Tests invoking ranking persistence must explicitly provide "
                "an isolated in-memory session factory."
            )

        url = get_session_factory_url(session_factory)
        if is_production_db_url(url):
            raise ProductionDatabaseAccessError(
                f"PRODUCTION DATABASE ACCESS BLOCKED: RankingService session factory is bound to "
                f"production database '{url}'. Ranking tests must use an in-memory test database."
            )

        with orig_ranking_session_scope(session_factory) as session:
            yield session

    def blocked_get_session_factory() -> sessionmaker[Session]:
        raise ProductionDatabaseAccessError(
            "PRODUCTION DATABASE ACCESS BLOCKED: get_session_factory() fallback in ranking_service "
            "is prohibited during ranking tests. Tests must explicitly provide an isolated "
            "in-memory session factory."
        )

    def guarded_ranking_init(self, *args, **kwargs):
        factory = kwargs.get("session_factory") if "session_factory" in kwargs else (args[0] if args else None)
        if factory is not None:
            url = get_session_factory_url(factory)
            if is_production_db_url(url):
                raise ProductionDatabaseAccessError(
                    f"PRODUCTION DATABASE ACCESS BLOCKED: RankingService cannot be initialized with "
                    f"production database session factory '{url}'. Ranking tests must use an in-memory test database."
                )
        orig_ranking_init(self, *args, **kwargs)

    def guarded_set_session_factory(self, session_factory: Optional[sessionmaker[Session]]) -> None:
        if session_factory is not None:
            url = get_session_factory_url(session_factory)
            if is_production_db_url(url):
                raise ProductionDatabaseAccessError(
                    f"PRODUCTION DATABASE ACCESS BLOCKED: Cannot set production database session factory "
                    f"'{url}' on RankingService. Ranking tests must use an in-memory test database."
                )
        orig_set_session_factory(self, session_factory)

    monkeypatch.setattr(ranking_service_module, "session_scope", guarded_ranking_session_scope)
    monkeypatch.setattr(ranking_service_module, "get_session_factory", blocked_get_session_factory)
    monkeypatch.setattr(RankingService, "__init__", guarded_ranking_init)
    monkeypatch.setattr(RankingService, "set_session_factory", guarded_set_session_factory)

    yield
