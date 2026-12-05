"""Login throttling tests using a lightweight in-memory database fake."""
# Checks identity and IP-based login throttling.

import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from postgres_stub import *  # noqa: F403

from argon2 import PasswordHasher  # noqa: E402

from backend.app import create_app, login_rate_limit_key  # noqa: E402


class LoginLimitCursor:
    def __init__(self, database):
        self.database = database
        self.one = None
        self.rows = []

    def execute(self, query, params=()):
        sql = " ".join(query.split()).lower()
        self.one, self.rows = None, []
        if sql.startswith("select bucket_key, locked_until from login_attempt_limits"):
            self.rows = [
                (key, self.database.attempts[key]["locked_until"])
                for key in params if key in self.database.attempts
            ]
        elif sql.startswith("select locked_until from login_attempt_limits"):
            self.rows = [
                (self.database.attempts[key]["locked_until"],)
                for key in params if key in self.database.attempts
            ]
        elif sql.startswith("select user_id, fname, lname, email, username, password_hash from users"):
            identity = params[0].casefold()
            if identity in {"alice", "alice@example.test"}:
                self.one = self.database.user
        elif sql.startswith("insert into login_attempt_limits"):
            key = params[0]
            attempt_limit = params[1]
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            bucket = self.database.attempts.get(key)
            if bucket is None or bucket["window_started_at"] <= now - timedelta(minutes=15):
                self.database.attempts[key] = {
                    "failed_attempts": 1,
                    "window_started_at": now,
                    "locked_until": None,
                }
            else:
                bucket["failed_attempts"] += 1
                if bucket["failed_attempts"] >= attempt_limit:
                    bucket["locked_until"] = now + timedelta(minutes=15)
        elif sql.startswith("delete from login_attempt_limits"):
            for key in params:
                self.database.attempts.pop(key, None)
        elif sql.startswith("delete from user_sessions"):
            pass
        elif sql.startswith("insert into user_sessions"):
            self.database.sessions_created += 1
        else:
            raise AssertionError(f"Unexpected SQL in login rate-limit test: {query}")

    def fetchone(self):
        return self.one

    def fetchall(self):
        return list(self.rows)

    def close(self):
        pass


class LoginLimitConnection:
    def __init__(self, database):
        self.database = database

    def cursor(self):
        return LoginLimitCursor(self.database)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


class LoginLimitDatabase:
    def __init__(self):
        password_hash = PasswordHasher().hash("CorrectHorse9!")
        self.user = (1, "Alex", "Jones", "alice@example.test", "alice", password_hash)
        self.attempts = {}
        self.sessions_created = 0

    def connect(self):
        return LoginLimitConnection(self)


class LoginRateLimitTests(unittest.TestCase):
    def setUp(self):
        self.database = LoginLimitDatabase()
        self.app = create_app().test_client()
        self.database_patch = patch("backend.app.connect_db", self.database.connect)
        self.database_patch.start()
        self.addCleanup(self.database_patch.stop)

    def login(self, identity="alice", password="bad-password", headers=None):
        return self.app.post(
            "/api/auth/login",
            json={"usernameOrEmail": identity, "password": password},
            headers=headers,
        )

    def test_fifth_failed_login_locks_identity_and_returns_retry_after(self):
        for _ in range(4):
            self.assertEqual(self.login().status_code, 401)

        limited = self.login()
        self.assertEqual(limited.status_code, 429)
        self.assertGreater(int(limited.headers["Retry-After"]), 0)
        self.assertEqual(self.login().status_code, 429)

    def test_ip_limit_applies_across_different_unknown_identities(self):
        for index in range(49):
            self.assertEqual(self.login(f"unknown{index}").status_code, 401)
        self.assertEqual(self.login("unknown49").status_code, 429)

        blocked_valid_user = self.login("alice", "CorrectHorse9!")
        self.assertEqual(blocked_valid_user.status_code, 429)
        self.assertEqual(self.database.sessions_created, 0)

    def test_render_forwarded_client_ip_is_used_for_ip_bucket(self):
        response = self.login(
            "unknown",
            headers={"CF-Connecting-IP": "203.0.113.42", "X-Forwarded-For": "198.51.100.7"},
        )
        self.assertEqual(response.status_code, 401)
        client_ip_key = login_rate_limit_key("ip", "203.0.113.42")
        forwarded_ip_key = login_rate_limit_key("ip", "198.51.100.7")
        self.assertIn(client_ip_key, self.database.attempts)
        self.assertNotIn(forwarded_ip_key, self.database.attempts)

    def test_successful_login_clears_identity_and_ip_counters(self):
        self.assertEqual(self.login().status_code, 401)
        self.assertEqual(self.login().status_code, 401)

        response = self.login("ALICE", "CorrectHorse9!")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["expiresIn"], 12 * 60 * 60)
        cookies = response.headers.getlist("Set-Cookie")
        session_cookie = next(cookie for cookie in cookies if cookie.startswith("cybertrak_session="))
        csrf_cookie = next(cookie for cookie in cookies if cookie.startswith("cybertrak_csrf="))
        self.assertIn("HttpOnly", session_cookie)
        self.assertIn("SameSite=Strict", session_cookie)
        self.assertIn("Path=/api", session_cookie)
        self.assertNotIn("HttpOnly", csrf_cookie)
        self.assertIn("SameSite=Strict", csrf_cookie)
        identity_key = login_rate_limit_key("identity", "alice")
        ip_key = login_rate_limit_key("ip", "127.0.0.1")
        self.assertNotIn(identity_key, self.database.attempts)
        self.assertEqual(self.database.attempts[ip_key]["failed_attempts"], 2)
        self.assertEqual(self.database.sessions_created, 1)

    def test_rate_limit_keys_are_stable_but_separated_by_scope(self):
        self.assertEqual(login_rate_limit_key("identity", "alice"), login_rate_limit_key("identity", "alice"))
        self.assertNotEqual(login_rate_limit_key("identity", "alice"), login_rate_limit_key("ip", "alice"))


if __name__ == "__main__":
    unittest.main()
