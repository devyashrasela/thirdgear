"""The connection, read-session and compression settings that keep requests quick."""

from fastapi.testclient import TestClient
from sqlalchemy import String, event, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from app.core.settings import Settings
from app.db import session as db_session
from app.main import create_app


class Base(DeclarativeBase):
    pass


class Row(Base):
    __tablename__ = "rows"
    id: Mapped[str] = mapped_column(String, primary_key=True)


def count_statements(engine) -> list[str]:
    seen: list[str] = []
    event.listen(engine, "before_cursor_execute", lambda *a: seen.append(a[2]))
    return seen


def test_read_session_answers_repeat_lookups_without_a_query(tmp_path):
    engine = db_session.make_engine(f"sqlite:///{tmp_path / 'a.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        db.add(Row(id="1"))
        db.commit()
    seen = count_statements(engine)
    with Session(engine) as db:
        db_session.hold_loaded_rows(db)
        list(db.scalars(select(Row)))
        assert db.get(Row, "1") is not None
        assert db.get(Row, "1") is not None
    assert len(seen) == 1
    engine.dispose()


def test_dead_idle_connection_is_replaced(tmp_path, monkeypatch):
    monkeypatch.setattr(db_session, "PING_AFTER_IDLE_SECONDS", 0)
    engine = db_session.make_engine(f"sqlite:///{tmp_path / 'b.db'}")
    with engine.connect() as connection:
        dead = connection.connection.dbapi_connection
    dead.close()
    with engine.connect() as connection:
        assert connection.execute(text("select 1")).scalar() == 1
        assert connection.connection.dbapi_connection is not dead
    engine.dispose()


def test_recently_used_connection_is_not_pinged(tmp_path):
    engine = db_session.make_engine(f"sqlite:///{tmp_path / 'c.db'}")
    pings = []
    engine.dialect.do_ping = lambda connection: pings.append(connection) or True
    for _ in range(3):
        with engine.connect() as connection:
            connection.execute(text("select 1"))
    assert pings == []
    engine.dispose()


def test_only_large_responses_are_compressed():
    app = create_app(Settings(database_url=None))

    @app.get("/big")
    def big():
        return {"text": "x" * 5000}

    client = TestClient(app)
    compressed = client.get("/big", headers={"Accept-Encoding": "gzip"})
    assert compressed.headers["content-encoding"] == "gzip"
    assert compressed.json() == {"text": "x" * 5000}
    assert "content-encoding" not in client.get("/big", headers={"Accept-Encoding": "identity"}).headers
    assert "content-encoding" not in client.get("/health").headers
