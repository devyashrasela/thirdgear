from collections.abc import Iterator
from time import monotonic

from fastapi import Request
from sqlalchemy import create_engine, event, exc
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.errors import AppError

# A connection used this recently is trusted without asking the database first.
PING_AFTER_IDLE_SECONDS = 30


def make_engine(url: str) -> Engine:
    """An engine that checks only idle connections before reusing them.

    Checking on every request costs a full round trip to the database each time.
    """
    engine = create_engine(url, hide_parameters=True)

    @event.listens_for(engine, "checkin")
    def note_idle(_connection, record) -> None:
        record.info["idle_since"] = monotonic()

    @event.listens_for(engine, "checkout")
    def ping_if_idle(connection, record, _proxy) -> None:
        idle_since = record.info.get("idle_since")
        if idle_since is None or monotonic() - idle_since < PING_AFTER_IDLE_SECONDS:
            return
        try:
            engine.dialect.do_ping(connection)
            connection.rollback()
        except Exception:
            # The pool discards this connection and hands out a fresh one.
            raise exc.DisconnectionError() from None

    return engine


def hold_loaded_rows(session: Session) -> None:
    """Keep every row this session loads, so reading it again by ID costs no query.

    For reads only: a write must see what other transactions have committed since.
    """
    held: set[object] = set()

    @event.listens_for(session, "loaded_as_persistent")
    def hold(_session, instance) -> None:
        held.add(instance)


def get_session(request: Request) -> Iterator[Session]:
    session_factory = request.app.state.session_factory
    if session_factory is None:
        raise AppError(503, "SERVICE_UNAVAILABLE", "The database is unavailable.")
    with session_factory() as session:
        if request.method == "GET":
            hold_loaded_rows(session)
        yield session
