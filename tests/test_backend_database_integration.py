"""Read-only smoke test for configured PostgreSQL and applied CyberTrak schema."""
# Checks the live database connection and required schema when integration testing is enabled.

import os
import unittest

RUN_DB_INTEGRATION = os.getenv("RUN_DB_INTEGRATION") == "1"


@unittest.skipUnless(RUN_DB_INTEGRATION, "set RUN_DB_INTEGRATION=1 to test PostgreSQL")
class PostgreSQLSchemaIntegrationTests(unittest.TestCase):
    def test_database_connection_and_required_schema(self):
        from backend.database.connection import connect_db

        connection = connect_db()
        cursor = None
        try:
            cursor = connection.cursor()
            cursor.execute(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema()"
            )
            columns_by_table = {}
            for table, column in cursor.fetchall():
                columns_by_table.setdefault(table.lower(), set()).add(column.lower())

            required_tables = {
                "users", "user_sessions", "password_reset_tokens", "login_attempt_limits",
                "user_preferences", "locations", "events",
                "event_invitations", "friends", "eventmembers", "location_updates",
                "notifications", "messages", "polls", "poll_options", "poll_votes", "sos_alerts",
            }
            missing_tables = required_tables - set(columns_by_table)
            self.assertFalse(missing_tables, f"Missing tables: {sorted(missing_tables)}")
            self.assertTrue(
                {"location_sharing_enabled", "location_sharing_started_at", "geofence_outside"}
                <= columns_by_table["eventmembers"],
                "Apply databases/schema.sql to the new PostgreSQL database.",
            )
        finally:
            if cursor is not None:
                cursor.close()
            connection.close()


if __name__ == "__main__":
    unittest.main()
