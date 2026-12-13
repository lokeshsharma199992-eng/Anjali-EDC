from __future__ import annotations
import os, sqlite3
from pathlib import Path
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parent.parent
INSTANCE = ROOT / "instance"
INSTANCE.mkdir(exist_ok=True)
DB_PATH = Path(os.environ.get("IDA_EDC_DB", INSTANCE / "ida_edc.sqlite3"))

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
 withdrawn INTEGER NOT NULL DEFAULT 0, created_by INTEGER REFERENCES users(id),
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

@contextmanager
def connect():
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
    with connect() as con:
        con.executescript(SCHEMA)
