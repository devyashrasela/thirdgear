from collections.abc import Iterator

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.errors import AppError


def get_session(request: Request) -> Iterator[Session]:
    session_factory = request.app.state.session_factory
    if session_factory is None:
        raise AppError(503, "SERVICE_UNAVAILABLE", "The database is unavailable.")
    with session_factory() as session:
        yield session
