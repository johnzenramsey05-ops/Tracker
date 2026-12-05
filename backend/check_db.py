"""Check the configured PostgreSQL connection without starting Flask."""

import sys

import psycopg

from backend.database.connection import connect_db


# Runs the database connection check and prints a safe diagnostic result.
def main():
    connection = None
    cursor = None
    try:
        connection = connect_db()
        cursor = connection.cursor()
        cursor.execute("SELECT 1, current_database()")
        result = cursor.fetchone()
        if result is None or result[0] != 1:
            print("Connected, but PostgreSQL did not return the expected check result.", file=sys.stderr)
            return 1

        print("PostgreSQL connection successful.")
        print(f"Selected database: {result[1]}")
        return 0
    except RuntimeError as error:
        print(f"Database configuration problem: {error}", file=sys.stderr)
        return 1
    except psycopg.Error as error:
        print(f"PostgreSQL connection failed: {error.__class__.__name__}", file=sys.stderr)
        return 1
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
