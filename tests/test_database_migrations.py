"""Tests for the additive, version-tracked migration runner."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

BACKEND = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND))
import database as database_module  # noqa: E402


class FakeCursor:
    def __init__(self):
        self.versions = set()
        self.statements = []
        self.rows = []

    def execute(self, query, params=None):
        self.statements.append((query, params))
        if query.strip() == "SELECT version FROM schema_migrations":
            self.rows = [(version,) for version in self.versions]
        elif query.lstrip().startswith("INSERT INTO schema_migrations"):
            self.versions.add(params[0])

    def fetchall(self):
        return self.rows


class DatabaseMigrationTests(unittest.TestCase):
    def test_records_and_skips_an_already_applied_migration(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            migration_dir = Path(temporary_directory)
            (migration_dir / "001_sample.sql").write_text(
                "CREATE TABLE sample_table (id INTEGER PRIMARY KEY);",
                encoding="utf-8",
            )
            cursor = FakeCursor()
            with patch.object(database_module, "MIGRATIONS_DIR", migration_dir):
                database_module.apply_schema_migrations(cursor)
                database_module.apply_schema_migrations(cursor)

        schema_creates = [
            query for query, _params in cursor.statements
            if query.startswith("CREATE TABLE sample_table")
        ]
        self.assertEqual(len(schema_creates), 1)
        self.assertEqual(cursor.versions, {"001"})

    def test_rejects_migration_files_without_a_version_prefix(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            migration_dir = Path(temporary_directory)
            (migration_dir / "unversioned.sql").write_text(
                "SELECT 1;",
                encoding="utf-8",
            )
            with patch.object(database_module, "MIGRATIONS_DIR", migration_dir):
                with self.assertRaisesRegex(RuntimeError, "Invalid database migration filename"):
                    database_module.apply_schema_migrations(FakeCursor())


if __name__ == "__main__":
    unittest.main()
