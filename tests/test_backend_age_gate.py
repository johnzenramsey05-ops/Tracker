"""Age-screen tests for the account-registration API."""
# Checks age validation and that underage registrations are rejected.

import unittest
from datetime import date
from unittest.mock import MagicMock, patch

from postgres_stub import *  # noqa: F403

from argon2 import PasswordHasher  # noqa: E402

from backend.app import create_app
from backend.validation import is_at_least_13, validate_registration


class AgeGateTests(unittest.TestCase):
    def setUp(self):
        self.client = create_app().test_client()

    def test_age_boundary_and_invalid_dates(self):
        today = date(2026, 12, 2)
        self.assertTrue(is_at_least_13("2013-12-02", today))
        self.assertFalse(is_at_least_13("2013-12-03", today))
        self.assertFalse(is_at_least_13("2027-01-01", today))
        self.assertFalse(is_at_least_13("2013-02-30", today))
        self.assertFalse(is_at_least_13("not-a-date", today))

    def test_registration_validation_does_not_keep_birth_date(self):
        errors, values = validate_registration({
            "firstName": "Alex",
            "lastName": "Jones",
            "birthDate": "2000-01-01",
            "email": "alex@example.com",
            "username": "alexj",
            "password": "SafeExample9!",
        })
        self.assertEqual(errors, [])
        self.assertNotIn("birthDate", values)
        self.assertNotIn("birth_date", values)

    def test_under_13_registration_is_rejected_before_database_access(self):
        under_13 = date.today().replace(year=date.today().year - 12).isoformat()
        payload = {
            "firstName": "Alex",
            "lastName": "Jones",
            "birthDate": under_13,
            "email": "alex@example.com",
            "username": "alexj",
            "password": "SafeExample9!",
        }
        with patch("backend.app.connect_db") as connect_db:
            response = self.client.post("/api/users/register", json=payload)

        self.assertEqual(response.status_code, 400)
        self.assertIn("at least 13", " ".join(response.get_json()["errors"]))
        connect_db.assert_not_called()

    def test_registration_stores_argon2_hash_and_discards_birth_date(self):
        cursor = MagicMock()
        cursor.fetchone.return_value = (42,)
        connection = MagicMock()
        connection.cursor.return_value = cursor
        password = "SafeExample9!"
        payload = {
            "firstName": "Alex",
            "lastName": "Jones",
            "birthDate": "2000-01-01",
            "email": "alex@example.com",
            "username": "alexj",
            "password": password,
        }

        with patch("backend.app.connect_db", return_value=connection):
            response = self.client.post("/api/users/register", json=payload)

        self.assertEqual(response.status_code, 201)
        query, parameters = cursor.execute.call_args.args
        password_hash = parameters[4]
        self.assertIn("VALUES (%s, %s, %s, %s, %s)", query)
        self.assertNotEqual(password_hash, password)
        self.assertTrue(password_hash.startswith("$argon2id$"))
        self.assertTrue(PasswordHasher().verify(password_hash, password))
        self.assertNotIn("2000-01-01", query)
        self.assertNotIn("2000-01-01", parameters)
        self.assertNotIn("passwordHash", response.get_json())
        connection.commit.assert_called_once()


if __name__ == "__main__":
    unittest.main()
