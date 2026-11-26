"""Check the configured MariaDB connection without starting Flask."""

import getpass
import os
import sys

import mariadb

from backend.database.connection import connect_db


def main():
    if "--prompt-password" in sys.argv[1:]:
        os.environ["DB_PASSWORD"] = getpass.getpass("MariaDB password (input hidden): ")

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
        if code == 1045:
            print(
                "MariaDB rejected the supplied database login (error 1045). "
                "The password was entered directly for this check; verify the "
                "database account's authentication method and host grants.",
                file=sys.stderr,
            )
        else:
            detail = f" (error {code})" if code is not None else ""
            print(
                f"MariaDB connection failed{detail}. Check the database host, "
                "port, tunnel, and account configuration.",
                file=sys.stderr,
            )
        return 1
    finally:
        if cursor is not None:
            cursor.close()
        if connection is not None:
            connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
