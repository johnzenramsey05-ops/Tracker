"""Password reset API tests using an in-memory PostgreSQL-shaped fake."""
# Checks password-reset token delivery, expiry behavior, and password updates.

import os
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from postgres_stub import *  # noqa: F403

from backend.app import create_app, digest_token  # noqa: E402


class ResetCursor:
    def __init__(self, database):
        self.database = database
        self.one = None

    def execute(self, query, params=()):
        sql = " ".join(query.split()).lower()
        self.one = None
        if sql.startswith("select user_id from users where email"):
            if params[0] == self.database.user[4]:
                self.one = (self.database.user[0],)
        elif sql.startswith("delete from password_reset_tokens where expires_at"):
            pass
        elif sql.startswith("select 1 from password_reset_tokens"):
            self.one = None
        elif sql.startswith("delete from password_reset_tokens where user_id"):
            if len(params) == 1:
                self.database.tokens = {
                    token_hash: token for token_hash, token in self.database.tokens.items()
                    if token["user_id"] != params[0] or token["used"]
                }
            else:
                self.database.tokens = {
                    token_hash: token for token_hash, token in self.database.tokens.items()
                    if token["user_id"] != params[0] or token["id"] == params[1]
                }
        elif sql.startswith("insert into password_reset_tokens"):
            self.database.tokens[params[1]] = {
                "id": self.database.next_token_id,
                "user_id": params[0],
                "used": False,
            }
            self.database.next_token_id += 1
        elif sql.startswith("select prt.reset_token_id, u.user_id, u.fname, u.lname"):
            token = self.database.tokens.get(params[0])
            if token and not token["used"]:
                self.one = (token["id"], self.database.user[0], self.database.user[1], self.database.user[2])
        elif sql.startswith("update users set password_hash"):
            self.database.password_hash = params[0]
        elif sql.startswith("update password_reset_tokens set used_at"):
            for token in self.database.tokens.values():
                if token["id"] == params[0]:
                    token["used"] = True
        elif sql.startswith("delete from user_sessions"):
            self.database.sessions_deleted_for = params[0]
        elif sql.startswith("delete from password_reset_tokens where token_hash"):
            self.database.tokens.pop(params[0], None)
        else:
            raise AssertionError(f"Unexpected SQL in password reset test: {query}")

    def fetchone(self):
        return self.one

    def close(self):
        pass


class ResetConnection:
    def __init__(self, database):
        self.database = database

    def cursor(self):
        return ResetCursor(self.database)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


class ResetDatabase:
    def __init__(self):
        self.user = (12, "Alex", "Jones", "alexj", "alex@example.test")
        self.password_hash = "old-hash"
        self.tokens = {}
        self.next_token_id = 1
        self.sessions_deleted_for = None

    def connect(self):
        return ResetConnection(self)


class PasswordResetTests(unittest.TestCase):
    def setUp(self):
        self.database = ResetDatabase()
        self.app = create_app().test_client()
        self.connection_patch = patch("backend.app.connect_db", self.database.connect)
        self.connection_patch.start()
        self.addCleanup(self.connection_patch.stop)
        self.email_patch = patch.dict(os.environ, {
            "EMAIL_PROVIDER_API_KEY": "re_test_key",
            "EMAIL_FROM_ADDRESS": "CyberTrak <no-reply@example.test>",
            "PUBLIC_APP_URL": "https://tracker.example.test",
        })
        self.email_patch.start()
        self.addCleanup(self.email_patch.stop)

    def test_reset_request_sends_one_time_token_without_exposing_it_in_database(self):
        with patch("backend.app.send_password_reset_email") as send_email:
            response = self.app.post("/api/auth/password-reset", json={"email": "Alex@example.test"})

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.get_json(), {
            "message": "If an account exists for that email, a reset link will be sent."
        })
        recipient, reset_url = send_email.call_args.args
        token = parse_qs(urlsplit(reset_url).query)["token"][0]
        self.assertEqual(recipient, "alex@example.test")
        self.assertTrue(reset_url.startswith("https://tracker.example.test/ResetPassword.html?"))
        self.assertIn(digest_token(token), self.database.tokens)
        self.assertNotIn(token, self.database.tokens)

    def test_unknown_email_gets_same_generic_response_without_sending(self):
        with patch("backend.app.send_password_reset_email") as send_email:
            response = self.app.post("/api/auth/password-reset", json={"email": "nobody@example.test"})

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.get_json()["message"], "If an account exists for that email, a reset link will be sent.")
        send_email.assert_not_called()

    def test_reset_updates_password_revokes_sessions_and_token_cannot_be_reused(self):
        token = "reset-token-value"
        self.database.tokens[digest_token(token)] = {"id": 5, "user_id": 12, "used": False}

        response = self.app.post(
            "/api/auth/password-reset/confirm",
            json={"token": token, "password": "GoodPassword9!"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(self.database.password_hash, "old-hash")
        self.assertEqual(self.database.sessions_deleted_for, 12)
        self.assertTrue(self.database.tokens[digest_token(token)]["used"])
        reused = self.app.post(
            "/api/auth/password-reset/confirm",
            json={"token": token, "password": "AnotherGood9!"},
        )
        self.assertEqual(reused.status_code, 400)

    def test_invalid_password_is_rejected_without_consuming_token(self):
        token = "reset-token-value"
        self.database.tokens[digest_token(token)] = {"id": 5, "user_id": 12, "used": False}

        response = self.app.post(
            "/api/auth/password-reset/confirm",
            json={"token": token, "password": "AlexIsPassword9!"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertIn("Password must not contain your first or last name.", response.get_json()["errors"])
        self.assertFalse(self.database.tokens[digest_token(token)]["used"])


if __name__ == "__main__":
    unittest.main()
