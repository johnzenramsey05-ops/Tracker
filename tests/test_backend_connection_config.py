"""Tests for Render DATABASE_URL and standard PostgreSQL env configuration."""
# Checks PostgreSQL connection configuration and invalid settings.

import os
import unittest
from unittest.mock import patch

from postgres_stub import *  # noqa: F403

from backend.database.connection import connect_db


class DatabaseConnectionConfigTests(unittest.TestCase):
    def test_database_url_is_used_when_present(self):
        with patch.dict(os.environ, {"DATABASE_URL": "postgresql://example"}, clear=True):
            with patch("backend.database.connection.psycopg.connect") as connect:
                connect_db()

        connect.assert_called_once_with("postgresql://example", connect_timeout=5)

    def test_individual_pg_variables_are_supported(self):
        settings = {
            "PGHOST": "db.example.test",
            "PGPORT": "5433",
            "PGDATABASE": "cybertrak",
            "PGUSER": "app_user",
            "PGPASSWORD": "test-only-password",
            "PGSSLMODE": "require",
        }
        with patch.dict(os.environ, settings, clear=True):
            with patch("backend.database.connection.psycopg.connect") as connect:
                connect_db()

        connect.assert_called_once_with(
            host="db.example.test",
            port=5433,
            dbname="cybertrak",
            user="app_user",
            password="test-only-password",
            connect_timeout=5,
            sslmode="require",
        )

    def test_missing_settings_fail_before_attempting_a_connection(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "PGHOST.*PGDATABASE.*PGUSER.*PGPASSWORD"):
                connect_db()

    def test_invalid_port_is_rejected(self):
        settings = {
            "PGHOST": "db.example.test",
            "PGPORT": "70000",
            "PGDATABASE": "cybertrak",
            "PGUSER": "app_user",
            "PGPASSWORD": "test-only-password",
        }
        with patch.dict(os.environ, settings, clear=True):
            with self.assertRaisesRegex(RuntimeError, "PGPORT must be between"):
                connect_db()


if __name__ == "__main__":
    unittest.main()
