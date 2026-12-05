"""Database access shared by all modules (Shared-Data style).

All modules store their data in one database through SQLAlchemy. Each module
defines its own models on top of the common ``Base`` class and owns its tables.
"""

from collections.abc import Iterator
from datetime import datetime, timezone

from fastapi import Request
from sqlalchemy import DateTime, create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.types import TypeDecorator


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class UTCDateTime(TypeDecorator):
    """A timestamp that is always returned as timezone-aware UTC.

    SQLite does not store time zones, so values read back would otherwise be naive.
    """

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None and value.tzinfo is not None:
            value = value.astimezone(timezone.utc).replace(tzinfo=None)
        return value

    def process_result_value(self, value, dialect):
        if value is not None and value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value


class Base(DeclarativeBase):
    """Common base class of all database models (Generalization style).

    Every table gets an integer primary key and creation / update timestamps.
    """

    type_annotation_map = {datetime: UTCDateTime}

    id: Mapped[int] = mapped_column(primary_key=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


_FOLD = str.maketrans("çğıİöşüÇĞIÖŞÜâîû", "cgiiosucgiosuaiu")


def fold(value: str | None) -> str | None:
    """Text for searching and sorting: lower case, Turkish letters as their ASCII base letter.

    SQLite's ``lower()`` only knows ASCII, so "ÇELİK" would not match "çelik" and "Ç" would
    sort after "Z". With ``fold`` "celik", "Çelik" and "ÇELİK" are the same.
    """
    return value.translate(_FOLD).lower() if value is not None else None


def create_db_engine(database_url: str, **kwargs) -> Engine:
    if database_url.startswith("sqlite"):
        kwargs.setdefault("connect_args", {"check_same_thread": False})
    engine = create_engine(database_url, **kwargs)

    if database_url.startswith("sqlite"):
        # SQLite does not enforce foreign keys unless asked to.
        @event.listens_for(engine, "connect")
        def _enable_foreign_keys(dbapi_connection, _record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
            # Available in queries as func.fold(...)
            dbapi_connection.create_function("fold", 1, fold, deterministic=True)

    return engine


class Database:
    """Holds the engine and the session factory of the application."""

    def __init__(self, engine: Engine):
        self.engine = engine
        self.session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def create_tables(self) -> None:
        # Importing the models registers their tables on Base.metadata.
        import app.models  # noqa: F401

        Base.metadata.create_all(self.engine)

    def session(self) -> Iterator[Session]:
        db = self.session_factory()
        try:
            yield db
        finally:
            db.close()


def get_db(request: Request) -> Iterator[Session]:
    """FastAPI dependency: one database session per request, always closed."""
    yield from request.app.state.database.session()
