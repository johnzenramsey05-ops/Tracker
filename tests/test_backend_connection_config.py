"""Configuration tests for direct and teacher-style SSH connections."""

import os
import unittest
from unittest.mock import patch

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
