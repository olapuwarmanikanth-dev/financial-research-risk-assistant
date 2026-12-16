from __future__ import annotations

import psycopg

from finrisk.config import BACKEND_DIR

MIGRATIONS_DIR = BACKEND_DIR / "sql" / "migrations"


def to_psycopg_url(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


def connect(url: str, *, autocommit: bool = False) -> psycopg.Connection:
    if not url:
        raise RuntimeError("DATABASE_URL is not set (see .env.example)")
    # UTC sessions: stored bar times never depend on the server's local zone.
    return psycopg.connect(to_psycopg_url(url), autocommit=autocommit, options="-c TimeZone=UTC")


def migrate(conn: psycopg.Connection) -> list[str]:
    """Apply sql/migrations/*.sql in name order, once each."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS public.schema_migrations (filename text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())"
    )
    done = {row[0] for row in conn.execute("SELECT filename FROM public.schema_migrations")}
    applied: list[str] = []
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if path.name in done:
            continue
        conn.execute(path.read_text(encoding="utf-8"))
        conn.execute("INSERT INTO public.schema_migrations (filename) VALUES (%s)", (path.name,))
        applied.append(path.name)
    conn.commit()
    return applied


def reset(conn: psycopg.Connection) -> None:
    conn.execute("DROP SCHEMA IF EXISTS research CASCADE")
    conn.execute("DROP TABLE IF EXISTS public.schema_migrations")
    conn.commit()
    migrate(conn)
