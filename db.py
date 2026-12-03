"""Shared SQLite connections and initialization of METAR reference data."""

import json
import os
import re
import sqlite3
import time
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent
DEFAULT_LOCAL_DB = BASE_DIR / "data.db"
PRODUCTION_DB = Path("/data/data.db")
DEFAULT_METAR_SEED = BASE_DIR / "seed" / "metar_reference.json"

WEATHER_FIELDS = ("METAR_abreviation", "NL_definition", "EN_definition")
ABBREVIATION_FIELDS = (
    "METAR_abreviation", "category", "NL_definition", "EN_definition", "example",
)


def get_db_path():
    """Resolve a stable SQLite database path for local and container use."""
    configured_path = os.getenv("DB_PATH")
    if configured_path:
        if configured_path.startswith("/") and os.name == "nt":
            return configured_path
        db_path = Path(configured_path)
    elif PRODUCTION_DB.exists() or PRODUCTION_DB.parent.exists():
        db_path = PRODUCTION_DB
    else:
        db_path = DEFAULT_LOCAL_DB

    db_path.parent.mkdir(parents=True, exist_ok=True)
    return str(db_path)


def connect_db(path=None, row_factory=None, configure_journal=False, timeout=30):
    """Open a configured SQLite connection with consistent busy handling."""
    conn = sqlite3.connect(path or get_db_path(), timeout=timeout)
    try:
        if row_factory is not None:
            conn.row_factory = row_factory
        conn.execute(f"PRAGMA busy_timeout={int(timeout * 1000)}")
        conn.execute("PRAGMA foreign_keys=ON")
        if configure_journal:
            deadline = time.monotonic() + 30
            while True:
                try:
                    conn.execute("PRAGMA journal_mode=WAL")
                    break
                except sqlite3.OperationalError as exc:
                    code = getattr(exc, "sqlite_errorcode", None)
                    if code not in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED) or time.monotonic() >= deadline:
                        raise
                    time.sleep(0.05)
        conn.execute("PRAGMA synchronous=NORMAL")
    except Exception:
        conn.close()
        raise
    return conn


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON field: {key}")
        result[key] = value
    return result


def load_seed_json(path):
    """Read a seed JSON file, rejecting duplicate object keys."""
    with Path(path).open(encoding="utf-8") as seed:
        return json.load(seed, object_pairs_hook=_unique_object)


def validate_record(record, fields, label, required=(), integers=()):
    if not isinstance(record, dict) or set(record) != set(fields):
        raise ValueError(f"{label} must contain exactly: {', '.join(fields)}")
    for field in fields:
        value = record[field]
        if field in required and (value is None or value == ""):
            raise ValueError(f"{label}.{field} is required")
        if field in integers:
            if value is not None and type(value) is not int:
                raise ValueError(f"{label}.{field} must be an integer or null")
        elif value is not None and not isinstance(value, str):
            raise ValueError(f"{label}.{field} must be a string or null")


def _validate_metar_seed(metar_seed):
    if not isinstance(metar_seed, dict) or set(metar_seed) != {
        "metar_weather_codes", "metar_abbreviations"
    }:
        raise ValueError("METAR seed must contain weather codes and abbreviations")
    for name, fields in (
        ("metar_weather_codes", WEATHER_FIELDS),
        ("metar_abbreviations", ABBREVIATION_FIELDS),
    ):
        records = metar_seed[name]
        if not isinstance(records, list):
            raise ValueError(f"{name} must be a list")
        keys = set()
        for record in records:
            required = fields[:-1] if name == "metar_abbreviations" else fields
            validate_record(record, fields, name, required=required)
            if name == "metar_abbreviations" and record["example"] is None:
                raise ValueError("metar_abbreviations.example must not be null")
            key = record["METAR_abreviation"]
            if key in keys:
                raise ValueError(f"Duplicate {name} key: {key}")
            keys.add(key)


def _quote_identifier(identifier):
    return '"{}"'.format(identifier.replace('"', '""'))


def _insert_records(conn, table, fields, records, ignore=False):
    columns = ", ".join(_quote_identifier(field) for field in fields)
    placeholders = ", ".join("?" for _ in fields)
    action = "INSERT OR IGNORE" if ignore else "INSERT"
    conn.executemany(
        f"{action} INTO {_quote_identifier(table)} ({columns}) VALUES ({placeholders})",
        ([record[field] for field in fields] for record in records),
    )


def _initialize_metar_reference(conn, seed):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS metar_weather_codes (
            METAR_abreviation TEXT PRIMARY KEY, NL_definition TEXT NOT NULL,
            EN_definition TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS metar_abbreviations (
            METAR_abreviation TEXT PRIMARY KEY, category TEXT NOT NULL,
            NL_definition TEXT NOT NULL, EN_definition TEXT NOT NULL,
            example TEXT NOT NULL DEFAULT ''
        )
    """)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(metar_abbreviations)")}
    if "example" not in columns:
        conn.execute("ALTER TABLE metar_abbreviations ADD COLUMN example TEXT NOT NULL DEFAULT ''")
    _insert_records(conn, "metar_weather_codes", WEATHER_FIELDS, seed["metar_weather_codes"], ignore=True)
    _insert_records(conn, "metar_abbreviations", ABBREVIATION_FIELDS, seed["metar_abbreviations"], ignore=True)


# Question data used to live in these tables; it is now read from
# seed/questions.json at startup (see question_repository.py).
LEGACY_QUESTION_TABLES = ("questions", "image_source", "source_material")


def _drop_legacy_question_tables(conn):
    """Remove question tables (and views on them) left by older versions."""
    pattern = re.compile(
        r"\b(?:{})\b".format("|".join(LEGACY_QUESTION_TABLES)), re.IGNORECASE
    )
    views = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type = 'view'"
    ).fetchall()
    for name, sql in views:
        if sql and pattern.search(sql):
            conn.execute(f"DROP VIEW IF EXISTS {_quote_identifier(name)}")
    # Drop the referencing table first so foreign keys never block a drop.
    for table in LEGACY_QUESTION_TABLES:
        conn.execute(f"DROP TABLE IF EXISTS {_quote_identifier(table)}")
    # sqlite_sequence is internal and cannot be dropped; clear the old AUTOINCREMENT row.
    if conn.execute(
        "SELECT 1 FROM sqlite_master WHERE name = 'sqlite_sequence'"
    ).fetchone():
        conn.execute(
            "DELETE FROM sqlite_sequence WHERE name IN (?, ?, ?)", LEGACY_QUESTION_TABLES
        )


def initialize_database(database_path=None, metar_seed_path=None):
    """Create the database, remove legacy question tables, and add missing
    METAR reference data, all in one transaction."""
    metar_seed = load_seed_json(metar_seed_path or DEFAULT_METAR_SEED)
    _validate_metar_seed(metar_seed)
    conn = connect_db(path=database_path, configure_journal=True)
    try:
        conn.execute("BEGIN IMMEDIATE")
        _drop_legacy_question_tables(conn)
        _initialize_metar_reference(conn, metar_seed)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


if __name__ == "__main__":
    initialize_database()
