"""Configuration tests for direct and teacher-style SSH connections."""

import os
import sys
import types
import unittest
from unittest.mock import patch

# These configuration helpers do not connect to a database. Keep the test
# runnable with backend/test-requirements.txt, which omits production drivers.
try:
    import mariadb  # noqa: F401
except ImportError:
    mariadb_stub = types.ModuleType("mariadb")
    mariadb_stub.Error = type("MariaDBError", (Exception,), {})
    mariadb_stub.IntegrityError = type("MariaDBIntegrityError", (mariadb_stub.Error,), {})
    mariadb_stub.connect = lambda **_kwargs: None
    sys.modules["mariadb"] = mariadb_stub

try:
    import sshtunnel  # noqa: F401
except ImportError:
    sshtunnel_stub = types.ModuleType("sshtunnel")
    sshtunnel_stub.SSHTunnelForwarder = object
    sys.modules["sshtunnel"] = sshtunnel_stub

from backend.database.connection import _as_port, _configured_value, _ssh_tunnel_enabled


class DatabaseConnectionConfigTests(unittest.TestCase):
    def test_legacy_ssh_host_enables_tunnel_when_flag_is_absent(self):
        with patch.dict(os.environ, {"SSH_HOST": "turing.example.edu"}, clear=True):
            self.assertTrue(_ssh_tunnel_enabled())

    def test_explicit_false_keeps_direct_connection_mode(self):
        with patch.dict(
            os.environ,
            {"SSH_TUNNEL_ENABLED": "false", "SSH_HOST": "turing.example.edu"},
            clear=True,
        ):
            self.assertFalse(_ssh_tunnel_enabled())

    def test_teacher_style_names_are_read_as_aliases(self):
        with patch.dict(
            os.environ,
            {"SSH_HOST": "turing.example.edu", "SSH_USER": "student"},
            clear=True,
        ):
            self.assertEqual(_configured_value("SSH_TUNNEL_HOST", "SSH_HOST"), "turing.example.edu")
            self.assertEqual(_configured_value("SSH_TUNNEL_USER", "SSH_USER"), "student")

    def test_teacher_style_ssh_port_is_accepted(self):
        with patch.dict(os.environ, {"SSH_PORT": "2222"}, clear=True):
            self.assertEqual(_as_port("SSH_TUNNEL_PORT", 22, alias="SSH_PORT"), 2222)


if __name__ == "__main__":
    unittest.main()
