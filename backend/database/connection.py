"""PostgreSQL connection setup for local development and Render."""

import os
from pathlib import Path

import psycopg
from dotenv import load_dotenv


ENV_FILE = Path(__file__).resolve().parents[1] / ".env"
load_dotenv(ENV_FILE, override=False)


# Opens PostgreSQL using DATABASE_URL or the individual PG environment variables.
def connect_db():
    """Connect using Render's DATABASE_URL or standard PG* environment vars."""
    database_url = os.getenv("DATABASE_URL", "").strip()
    if database_url:
        return psycopg.connect(database_url, connect_timeout=5)

    required = {
        "PGHOST": os.getenv("PGHOST"),
        "PGDATABASE": os.getenv("PGDATABASE"),
        "PGUSER": os.getenv("PGUSER"),
        "PGPASSWORD": os.getenv("PGPASSWORD"),
    }
    missing = [name for name, value in required.items() if not value]
    if missing:
        raise RuntimeError("Missing PostgreSQL configuration: " + ", ".join(missing))

    try:
        port = int(os.getenv("PGPORT", "5432"))
    except ValueError as error:
        raise RuntimeError("PGPORT must be an integer") from error
    if not 1 <= port <= 65535:
        raise RuntimeError("PGPORT must be between 1 and 65535")

    return psycopg.connect(
        host=required["PGHOST"],
        port=port,
        dbname=required["PGDATABASE"],
        user=required["PGUSER"],
        password=required["PGPASSWORD"],
        connect_timeout=5,
        sslmode=os.getenv("PGSSLMODE", "prefer"),
    )
