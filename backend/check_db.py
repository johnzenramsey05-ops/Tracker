"""Check the configured MariaDB connection without starting Flask."""

import sys

import mariadb

from backend.database.connection import connect_db


def main():
    connection = None
    cursor = None
    try:
        connection = connect_db()
        cursor = connection.cursor()
        cursor.execute("SELECT 1, DATABASE()")
        result = cursor.fetchone()
        if result is None or result[0] != 1:
            print("Connected, but MariaDB did not return the expected check result.", file=sys.stderr)
            return 1

        print("MariaDB connection successful.")
        print(f"Selected database: {result[1]}")
        return 0
    except RuntimeError as error:
        print(f"Database configuration problem: {error}", file=sys.stderr)
        return 1
    except mariadb.Error as error:
        code = getattr(error, "errno", None)
        if code is None:
            print(f"MariaDB connection failed: {error}", file=sys.stderr)
        else:
            print(f"MariaDB connection failed (error {code}): {error}", file=sys.stderr)
        return 1
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
