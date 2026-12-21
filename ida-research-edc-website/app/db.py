from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path
from threading import Lock
from contextlib import contextmanager
from typing import Any

if os.getenv("VERCEL_ENV") and os.getenv("IDA_EDC_SERVERLESS") != "1":
    raise RuntimeError("Use the configured Vercel entrypoint.")

ROOT = Path(__file__).resolve().parent.parent
INSTANCE = Path(os.environ.get("IDA_EDC_DATA_DIR", ROOT / "instance")).expanduser()
INSTANCE.mkdir(parents=True, exist_ok=True)
DB_PATH = Path(os.environ.get("IDA_EDC_DB", INSTANCE / "ida_edc.sqlite3")).expanduser()
DB_PATH.parent.mkdir(parents=True, exist_ok=True)
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
if os.getenv("IDA_EDC_SERVERLESS") == "1" and not DATABASE_URL:
    raise RuntimeError("Serverless operation requires PostgreSQL.")

SCHEMA = r"""
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE,
 full_name TEXT NOT NULL, role TEXT NOT NULL, password_hash TEXT NOT NULL,
 active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
 id INTEGER PRIMARY KEY AUTOINCREMENT, token_hash TEXT NOT NULL UNIQUE,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 csrf TEXT NOT NULL, expires_at TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS participants (
 id INTEGER PRIMARY KEY AUTOINCREMENT, study_id TEXT NOT NULL UNIQUE,
 age INTEGER NOT NULL, trimester TEXT NOT NULL,
 screening_status TEXT NOT NULL DEFAULT 'Pending', consent_status TEXT NOT NULL DEFAULT 'Pending',
 hospital_code_enc TEXT, demographics_json TEXT NOT NULL DEFAULT '{}',
 obstetric_json TEXT NOT NULL DEFAULT '{}', clinical_json TEXT NOT NULL DEFAULT '{}',
 withdrawn INTEGER NOT NULL DEFAULT 0, archived INTEGER NOT NULL DEFAULT 0, created_by INTEGER REFERENCES users(id),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS visits (
 id INTEGER PRIMARY KEY AUTOINCREMENT, participant_id INTEGER NOT NULL REFERENCES participants(id),
 visit_name TEXT NOT NULL, visit_date TEXT NOT NULL, gestational_weeks REAL,
 weight_kg REAL, height_cm REAL, hb REAL, ferritin REAL, iron_formulation TEXT,
 elemental_iron_mg REAL, frequency TEXT, medication_start_date TEXT, tibc REAL, concomitant_meds TEXT NOT NULL DEFAULT '',
 notes TEXT NOT NULL DEFAULT '', created_by INTEGER REFERENCES users(id), created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS symptom_entries (
 id INTEGER PRIMARY KEY AUTOINCREMENT, participant_id INTEGER NOT NULL REFERENCES participants(id),
 entry_date TEXT NOT NULL, symptom TEXT NOT NULL, severity INTEGER NOT NULL CHECK(severity BETWEEN 0 AND 3),
 onset TEXT NOT NULL DEFAULT '', frequency TEXT NOT NULL DEFAULT '', duration TEXT NOT NULL DEFAULT '',
 relation_to_dose TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
 created_by INTEGER REFERENCES users(id), created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS assessments (
 id INTEGER PRIMARY KEY AUTOINCREMENT, participant_id INTEGER NOT NULL REFERENCES participants(id),
 assessment_type TEXT NOT NULL, assessment_date TEXT NOT NULL, responses_json TEXT NOT NULL,
 total_score REAL, category TEXT, notes TEXT NOT NULL DEFAULT '',
 created_by INTEGER REFERENCES users(id), created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS drps (
 id INTEGER PRIMARY KEY AUTOINCREMENT, participant_id INTEGER NOT NULL REFERENCES participants(id),
 assessment_date TEXT NOT NULL, problem_code TEXT NOT NULL, cause_code TEXT NOT NULL,
 intervention_code TEXT NOT NULL, acceptance_code TEXT NOT NULL, status_code TEXT NOT NULL,
 notes TEXT NOT NULL DEFAULT '', created_by INTEGER REFERENCES users(id), created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS participant_documents (
 id INTEGER PRIMARY KEY AUTOINCREMENT, participant_id INTEGER NOT NULL REFERENCES participants(id),
 document_type TEXT NOT NULL, original_name TEXT NOT NULL, stored_name TEXT NOT NULL,
 content_type TEXT NOT NULL, size_bytes INTEGER NOT NULL, created_by INTEGER REFERENCES users(id), created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS data_queries (
 id INTEGER PRIMARY KEY AUTOINCREMENT, participant_id INTEGER REFERENCES participants(id),
 query_text TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'Open', response TEXT NOT NULL DEFAULT '',
 created_by INTEGER REFERENCES users(id), assigned_to INTEGER REFERENCES users(id),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_log (
 id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER REFERENCES users(id),
 action TEXT NOT NULL, entity TEXT NOT NULL, entity_id TEXT NOT NULL DEFAULT '',
 details_json TEXT NOT NULL DEFAULT '{}', ip_address TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS app_settings (
 key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_participants_study_id ON participants(study_id);
CREATE INDEX IF NOT EXISTS idx_visits_participant ON visits(participant_id);
CREATE INDEX IF NOT EXISTS idx_symptoms_participant_date ON symptom_entries(participant_id, entry_date);
CREATE INDEX IF NOT EXISTS idx_assessments_participant_type ON assessments(participant_id, assessment_type);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at DESC);
"""

_ID_TABLES = {
    "users", "sessions", "participants", "visits", "symptom_entries",
    "assessments", "drps", "participant_documents", "data_queries", "audit_log",
}


def _postgres_schema() -> list[str]:
    sql = SCHEMA.replace("PRAGMA foreign_keys=ON;", "")
    sql = sql.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY")
    # Use matching BIGINT types for foreign keys and numeric integer fields.
    sql = re.sub(r"\bINTEGER\b", "BIGINT", sql)
    return [part.strip() for part in sql.split(";") if part.strip()]


class _PgCursor:
    def __init__(self, cursor: Any, lastrowid: int | None = None):
        self._cursor = cursor
        self.lastrowid = lastrowid

    @property
    def rowcount(self):
        return self._cursor.rowcount

    def fetchone(self):
        return self._cursor.fetchone()

    def fetchall(self):
        return self._cursor.fetchall()


class _PgConnection:
    def __init__(self, raw: Any):
        self.raw = raw

    @staticmethod
    def _adapt_sql(sql: str) -> str:
        sql = sql.strip()
        # SQLite's INSERT OR REPLACE is used only for app_settings in this app.
        if re.match(r"INSERT\s+OR\s+REPLACE\s+INTO\s+app_settings\b", sql, re.I):
            sql = re.sub(r"INSERT\s+OR\s+REPLACE\s+INTO", "INSERT INTO", sql, count=1, flags=re.I)
            sql += " ON CONFLICT (key) DO UPDATE SET value=EXCLUDED.value, updated_at=EXCLUDED.updated_at"
        sql = sql.replace("?", "%s")
        return sql

    def execute(self, sql: str, params=()):
        statement = self._adapt_sql(sql)
        table_match = re.match(r"INSERT\s+INTO\s+([a-z_]+)", statement, re.I)
        wants_id = bool(table_match and table_match.group(1).lower() in _ID_TABLES and " RETURNING " not in statement.upper())
        if wants_id:
            statement += " RETURNING id"
        cur = self.raw.cursor()
        cur.execute(statement, tuple(params or ()))
        lastrowid = None
        if wants_id:
            returned = cur.fetchone()
            if returned:
                lastrowid = returned["id"]
        return _PgCursor(cur, lastrowid)

    def executescript(self, script: str):
        for statement in [part.strip() for part in script.split(";") if part.strip()]:
            self.execute(statement)


class DatabaseUnavailable(Exception):
    """A transient database connectivity or pool-capacity failure."""


_pg_pool = None
_pg_pool_lock = Lock()


def _postgres_pool():
    global _pg_pool
    with _pg_pool_lock:
        if _pg_pool is None:
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool

            # Keep a small number of reusable connections to the existing Supabase
            # endpoint. Use checkout checks so stale sockets are replaced.
            pool = ConnectionPool(
                conninfo=DATABASE_URL,
                kwargs={"row_factory": dict_row, "connect_timeout": 5,
                        "sslmode": "require", "prepare_threshold": None},
                min_size=0 if os.getenv("IDA_EDC_SERVERLESS") == "1" else 1,
                max_size=4, timeout=8, max_waiting=24,
                max_idle=120, max_lifetime=1800,
                check=ConnectionPool.check_connection,
                open=False,
            )
            pool.open()
            _pg_pool = pool
        return _pg_pool


def warm_db():
    if DATABASE_URL:
        # The startup migration needs a usable connection before serving traffic.
        _postgres_pool().wait(timeout=20)


def close_db():
    global _pg_pool
    with _pg_pool_lock:
        if _pg_pool is not None:
            _pg_pool.close()
            _pg_pool = None


@contextmanager
def connect():
    if DATABASE_URL:
        from psycopg import OperationalError, InterfaceError
        from psycopg_pool import PoolTimeout, TooManyRequests, PoolClosed

        try:
            # The context commits on success, rolls back on exceptions and returns
            # (or discards) the connection. Never retry a write automatically.
            with _postgres_pool().connection() as raw:
                yield _PgConnection(raw)
        except (OperationalError, InterfaceError, PoolTimeout, TooManyRequests, PoolClosed) as exc:
            raise DatabaseUnavailable("Database temporarily unavailable") from exc
    else:
        con = sqlite3.connect(DB_PATH, timeout=30)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys=ON")
        con.execute("PRAGMA journal_mode=WAL")
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()


def init_db():
    if DATABASE_URL:
        with connect() as con:
            for statement in _postgres_schema():
                con.execute(statement)
            con.execute("ALTER TABLE participants ADD COLUMN IF NOT EXISTS archived BIGINT NOT NULL DEFAULT 0")
    else:
        with connect() as con:
            con.executescript(SCHEMA)
            columns = {row["name"] for row in con.execute("PRAGMA table_info(participants)").fetchall()}
            if "archived" not in columns:
                con.execute("ALTER TABLE participants ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")
