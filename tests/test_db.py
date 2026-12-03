import json
import os
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import db


class DatabaseHelperTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "data.db"

    def initialize(self):
        db.initialize_database(database_path=self.path)

    def test_get_db_path_prefers_configured_path(self):
        with patch.dict(os.environ, {"DB_PATH": "/tmp/custom-skydive.db"}, clear=False):
            self.assertEqual(db.get_db_path(), "/tmp/custom-skydive.db")

    def test_connect_db_applies_row_factory_and_sqlite_pragmas(self):
        conn = db.connect_db(path=self.path, row_factory=sqlite3.Row, configure_journal=True)
        self.addCleanup(conn.close)
        self.assertIs(conn.row_factory, sqlite3.Row)
        self.assertEqual(conn.execute("PRAGMA busy_timeout").fetchone()[0], 30000)
        self.assertEqual(conn.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        self.assertEqual(conn.execute("PRAGMA journal_mode").fetchone()[0].lower(), "wal")
        self.assertEqual(conn.execute("PRAGMA synchronous").fetchone()[0], 1)

    def test_connect_db_honors_custom_busy_timeout(self):
        conn = db.connect_db(path=self.path, timeout=1)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("PRAGMA busy_timeout").fetchone()[0], 1000)

    def test_fresh_database_matches_metar_seed_and_has_no_question_tables(self):
        self.initialize()
        conn = db.connect_db(path=self.path, row_factory=sqlite3.Row)
        self.addCleanup(conn.close)
        metar_seed = json.loads(db.DEFAULT_METAR_SEED.read_text(encoding="utf-8"))
        for table in ("metar_weather_codes", "metar_abbreviations"):
            self.assertEqual(
                [dict(row) for row in conn.execute(f'SELECT * FROM "{table}" ORDER BY rowid')],
                metar_seed[table],
            )
        tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertFalse(tables & {"questions", "image_source", "source_material"})

    def test_initialization_drops_legacy_question_tables_and_preserves_runtime_data(self):
        conn = sqlite3.connect(self.path)
        conn.executescript("""
            CREATE TABLE source_material (source TEXT PRIMARY KEY);
            CREATE TABLE image_source (image_key TEXT PRIMARY KEY);
            CREATE TABLE questions (
                Key INTEGER PRIMARY KEY,
                image_key TEXT REFERENCES image_source(image_key),
                source TEXT REFERENCES source_material(source)
            );
            INSERT INTO source_material VALUES ('BVR');
            INSERT INTO image_source VALUES ('img');
            INSERT INTO questions VALUES (1, 'img', 'BVR');
            CREATE VIEW v_question_amount_by_topic AS SELECT COUNT(*) FROM questions;
            CREATE TABLE metar (datetime TEXT, airport TEXT, metar TEXT);
            INSERT INTO metar VALUES ('today', 'EHAM', 'saved');
            CREATE VIEW metar_count AS SELECT COUNT(*) AS n FROM metar;
            CREATE TABLE metar_abbreviations (
                METAR_abreviation TEXT PRIMARY KEY, category TEXT NOT NULL,
                NL_definition TEXT NOT NULL, EN_definition TEXT NOT NULL
            );
            INSERT INTO metar_abbreviations VALUES ('TAF', 'custom', 'local', 'local');
        """)
        conn.close()
        self.initialize()
        conn = db.connect_db(path=self.path)
        conn.execute("UPDATE metar_weather_codes SET NL_definition='local' WHERE METAR_abreviation='RA'")
        conn.execute("DELETE FROM metar_weather_codes WHERE METAR_abreviation='SN'")
        conn.commit()
        conn.close()
        self.initialize()

        conn = db.connect_db(path=self.path)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("SELECT * FROM metar").fetchone(), ("today", "EHAM", "saved"))
        names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master")}
        self.assertFalse(names & {"questions", "image_source", "source_material", "v_question_amount_by_topic"})
        self.assertEqual(conn.execute("SELECT n FROM metar_count").fetchone(), (1,))
        self.assertEqual(conn.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertEqual(conn.execute("SELECT category, example FROM metar_abbreviations WHERE METAR_abreviation='TAF'").fetchone(), ("custom", ""))
        self.assertEqual(conn.execute("SELECT NL_definition FROM metar_weather_codes WHERE METAR_abreviation='RA'").fetchone(), ("local",))
        self.assertIsNotNone(conn.execute("SELECT 1 FROM metar_weather_codes WHERE METAR_abreviation='SN'").fetchone())

    def test_invalid_metar_seed_and_failed_initialization_leave_database_unchanged(self):
        metar_seed = json.loads(db.DEFAULT_METAR_SEED.read_text(encoding="utf-8"))
        metar_seed["metar_weather_codes"].append(dict(metar_seed["metar_weather_codes"][0]))
        bad_seed = Path(self.directory.name) / "metar.json"
        bad_seed.write_text(json.dumps(metar_seed), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Duplicate metar_weather_codes"):
            db.initialize_database(database_path=self.path, metar_seed_path=bad_seed)
        self.assertFalse(self.path.exists())

        with patch.object(db, "_initialize_metar_reference", side_effect=sqlite3.OperationalError("test failure")):
            with self.assertRaisesRegex(sqlite3.OperationalError, "test failure"):
                self.initialize()
        conn = db.connect_db(path=self.path)
        self.addCleanup(conn.close)
        self.assertIsNone(conn.execute("SELECT 1 FROM sqlite_master WHERE name='metar_weather_codes'").fetchone())

    def test_concurrent_initializers_serialize(self):
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(self.initialize) for _ in range(2)]
            for future in futures:
                future.result()
        conn = db.connect_db(path=self.path)
        self.addCleanup(conn.close)
        metar_seed = json.loads(db.DEFAULT_METAR_SEED.read_text(encoding="utf-8"))
        self.assertEqual(
            conn.execute("SELECT COUNT(*) FROM metar_weather_codes").fetchone()[0],
            len(metar_seed["metar_weather_codes"]),
        )

if __name__ == "__main__":
    unittest.main()
