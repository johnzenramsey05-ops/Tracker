"""Provide lightweight PostgreSQL exception stubs when tests lack psycopg."""
# Supplies a minimal PostgreSQL test double for isolated backend tests.

import sys
import types


try:
    import psycopg  # noqa: F401
except ImportError:
    psycopg_stub = types.ModuleType("psycopg")
    psycopg_stub.Error = type("PostgresError", (Exception,), {})
    psycopg_stub.IntegrityError = type("PostgresIntegrityError", (psycopg_stub.Error,), {})
    psycopg_stub.connect = lambda *_args, **_kwargs: None
    sys.modules["psycopg"] = psycopg_stub
