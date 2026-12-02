# CyberTrak backend

Flask serves the HTML frontend and API from one origin. PostgreSQL is the
application database. The Render deployment uses Render PostgreSQL; the schema
is designed for a new, empty database. The previous Turing/MariaDB database is
not modified or migrated.

## Local setup

From the repository root in PowerShell:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend/requirements.txt
Copy-Item backend/.env.example backend/.env
```

For local development, set `DATABASE_URL` in `backend/.env` to a PostgreSQL
connection URL, or fill in `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`,
`PGPASSWORD`, and optional `PGSSLMODE`. Keep `.env` private and out of Git.
Initialize the empty database with `databases/schema.sql` using a PostgreSQL
client, then start Flask from the repository root:

```powershell
python -m flask --app backend.app run --host 127.0.0.1 --port 5000
```

Open `http://127.0.0.1:5000/`. Run `python -m backend.check_db` to check the
configured PostgreSQL connection without printing credentials.

## Render setup

Create a PostgreSQL database in Render and a Web Service for this repository.
Set the Web Service's `DATABASE_URL` to the database's **internal** connection
URL shown on its Render page. Render provides `PORT`; use this start command:

```sh
gunicorn --bind 0.0.0.0:$PORT backend.app:app
```

Set `SESSION_COOKIE_SECURE=true` for HTTPS and provide a long random
`LOGIN_RATE_LIMIT_SECRET`. Do not add SSH credentials or the old Turing
database settings. Initialize the new, empty Render database once by executing
`databases/schema.sql` in a PostgreSQL client connected to that database. Do
not run the old MariaDB migration files against PostgreSQL. Check Render's
current PostgreSQL plan for its expiration and storage limits before relying on
it for persistent production data.

## Health checks

- `GET /api/health` confirms the Flask service is responding.
- `GET /api/health/db` checks the configured PostgreSQL connection.

If `/api/health` works but `/api/health/db` fails, check the Web Service's
`DATABASE_URL` and confirm `databases/schema.sql` was applied to that database.

## API overview

- `POST /api/users/register` creates an account and hashes its password with
  Argon2id. Signup requires a self-reported birth date showing age 13 or older;
  the date is checked and discarded rather than stored.
- Event creation can geocode an address-only venue through Geoapify. Set
  `GEOCODING_API_KEY` in local `backend/.env` or the Render service Environment
  settings. The key stays on the backend; the free plan requires provider
  attribution and has a daily request quota.
- `POST /api/auth/login`, `GET /api/auth/me`, and `POST /api/auth/logout`
  provide session authentication. State-changing authenticated requests need
  the returned `X-CSRF-Token` header.
- `/api/events` supports event creation, listing, invitations, membership,
  messages, polls, and SOS alerts.
- Event location-sharing endpoints let opted-in active members publish and
  view temporary positions. Access is limited to active event members.
- `/api/friends` supports friend requests and responses.
- `/api/notifications` lists and marks the signed-in user's notifications.
- `/api/profile` reads and updates the signed-in user's profile preferences.

The API does not send SOS requests to emergency services, and it does not
currently run a background scheduler or push-notification service.

## Password reset email

Password reset uses the Resend email API. Create a Resend API key and verify the
sender domain with Resend before expecting mail delivery. Set these variables in
the Render Web Service's Environment page:

- `EMAIL_PROVIDER_API_KEY`: the Resend API key (keep it secret).
- `EMAIL_FROM_ADDRESS`: a sender address on the verified domain, for example
  `CyberTrak <no-reply@your-domain.example>`.
- `PUBLIC_APP_URL`: the public HTTPS origin of this Render service, without a
  trailing slash (for example, `https://your-service.onrender.com`).

For the existing Render database, run
`databases/migrations/007_password_reset_tokens.sql` once in pgAdmin's Query
Tool while connected to the app database. Do not rerun the full schema against
an existing database. The reset page issues a one-time link that expires after
30 minutes; after a successful reset, existing sessions are revoked. Without
the email settings and migration, reset requests will not work.

## Schema and environment

`databases/schema.sql` is the complete PostgreSQL schema for a fresh database,
including sessions, login throttling, event invitations, location sharing,
preferences, messages, polls, and SOS. The numbered files in
`databases/migrations/001` through `006` are historical MariaDB migrations;
they are not a PostgreSQL upgrade path. Migration `007` is the PostgreSQL
password-reset migration for an existing PostgreSQL database. For a fresh
Render database, apply the current schema file once.

See `.env.example` for supported database, session, map, notification, and
email configuration placeholders. The frontend uses browser geolocation and
OpenStreetMap tiles, so a map API key is not required for those features.
