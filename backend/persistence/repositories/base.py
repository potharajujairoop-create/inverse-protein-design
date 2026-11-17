"""Base repository abstraction for IPDP-2 persistence layer."""

from sqlalchemy.orm import Session


class BaseRepository:
    """Base repository providing database session access."""

    def __init__(self, session: Session) -> None:
        self._session = session

    @property
    def session(self) -> Session:
        """Active SQLAlchemy session."""
        return self._session
