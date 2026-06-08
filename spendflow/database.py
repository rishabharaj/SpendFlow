from __future__ import annotations

from collections.abc import Generator
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from spendflow.config import get_settings


class Base(DeclarativeBase):
    pass


def create_engine_for_url(database_url: str) -> Engine:
    is_sqlite = database_url.startswith("sqlite")
    kwargs: dict[str, Any] = {"future": True}

    if is_sqlite:
        if database_url.startswith("sqlite:///"):
            db_path = database_url.removeprefix("sqlite:///")
            if db_path and db_path != ":memory:":
                Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs["pool_pre_ping"] = True
        kwargs["pool_size"] = 5
        kwargs["max_overflow"] = 10

    eng = create_engine(database_url, **kwargs)

    if is_sqlite:

        @event.listens_for(eng, "connect")
        def _set_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON;")
            if ":memory:" not in database_url:
                cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.close()

    return eng


_settings = get_settings()
engine: Engine = create_engine_for_url(_settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def init_db(target_engine: Engine | None = None) -> None:
    import spendflow.models  # noqa: F401

    eng = target_engine or engine
    Base.metadata.create_all(bind=eng)
    inspector = inspect(eng)
    if inspector.has_table("expenses"):
        existing_cols = {col["name"] for col in inspector.get_columns("expenses")}
        with eng.begin() as conn:
            if "billed_po_number" not in existing_cols:
                conn.execute(text("ALTER TABLE expenses ADD COLUMN billed_po_number VARCHAR(80)"))
            if "billed_po_amount" not in existing_cols:
                conn.execute(
                    text("ALTER TABLE expenses ADD COLUMN billed_po_amount NUMERIC(12, 2) DEFAULT 0")
                )


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
