"""Database engine management (PostgreSQL with automatic SQLite fallback) and schema inspector."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from sqlalchemy import Engine, create_engine, inspect, text
from sqlalchemy.orm import Session, sessionmaker

from mcp_server.config import Settings, get_settings
from mcp_server.models import Base

logger = logging.getLogger(__name__)


def build_engine(
    database_url: Optional[str] = None,
    settings: Optional[Settings] = None,
) -> Engine:
    """Create a SQLAlchemy engine for PostgreSQL with automatic fallback to local SQLite."""
    cfg = settings or get_settings()
    target_url = (database_url if database_url is not None else cfg.database_url).strip()

    if target_url and not target_url.startswith("sqlite"):
        try:
            pg_engine = create_engine(target_url, pool_pre_ping=True)
            with pg_engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return pg_engine
        except Exception as exc:
            logger.warning(
                "Configured database unreachable (%s). Falling back to local SQLite (%s).",
                exc,
                cfg.sqlite_fallback_path,
            )

    if target_url.startswith("sqlite"):
        sqlite_url = target_url
    else:
        db_file = Path(cfg.sqlite_fallback_path).resolve()
        sqlite_url = f"sqlite:///{db_file.as_posix()}"

    return create_engine(sqlite_url, connect_args={"check_same_thread": False})


def init_db(engine: Engine) -> None:
    """Create all ORM tables if they do not exist."""
    Base.metadata.create_all(bind=engine)


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Return a bound SQLAlchemy session factory."""
    return sessionmaker(bind=engine, expire_on_commit=False)


def describe_database_schema(engine: Engine) -> str:
    """Introspect live database tables, columns, types, and foreign keys as clean text."""
    inspector = inspect(engine)
    table_names = sorted(inspector.get_table_names())
    if not table_names:
        return "No tables found in database."

    lines = [
        f"Database Dialect: {engine.dialect.name}",
        f"Tables ({len(table_names)}):",
        "",
    ]

    for table in table_names:
        lines.append(f"TABLE {table}:")
        pk_cols = set(inspector.get_pk_constraint(table).get("constrained_columns") or [])
        fks = {
            fk["constrained_columns"][0]: f"{fk['referred_table']}.{fk['referred_columns'][0]}"
            for fk in inspector.get_foreign_keys(table)
            if fk.get("constrained_columns") and fk.get("referred_columns")
        }
        for col in inspector.get_columns(table):
            name = col["name"]
            col_type = str(col["type"])
            flags = []
            if name in pk_cols:
                flags.append("PK")
            if name in fks:
                flags.append(f"FK -> {fks[name]}")
            if not col.get("nullable", True):
                flags.append("NOT NULL")
            flag_str = f" [{', '.join(flags)}]" if flags else ""
            lines.append(f"  - {name}: {col_type}{flag_str}")
        lines.append("")

    return "\n".join(lines).strip()
