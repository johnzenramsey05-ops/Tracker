# CyberTrak Python backend

This is a separate Python API for the HTML frontend. The Milestone 0 `app.py`
in the workspace parent is a class exercise and is not connected to the
CyberTrak MariaDB database.

## Setup

From the project root on Turing, create a virtual environment and install the
dependencies. Copy `backend/.env.example` to `backend/.env`, then replace its
placeholders with the database host, database name, MariaDB username, and
password supplied by your course. The `.env` file is ignored by Git; never
commit it. Existing shell environment variables take precedence over `.env`.

On Linux/Turing, from this directory:

```sh
python3 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
# Edit backend/.env with nano or another text editor before starting Flask.
flask --app backend.app run --host 127.0.0.1 --port 5000
```

To check the MariaDB settings before starting Flask, run this from the same
project directory with the virtual environment active:

```sh
python -m backend.check_db
```

It reads `backend/.env` through the shared connection module, runs a small
`SELECT 1`, and reports whether the configured database is reachable. It does
not print the database password.

## Connecting from your computer through SSH

The backend can create and keep the SSH tunnel open itself using the Python
`sshtunnel` package. You do not need to install or run the separate `ssh`
command. Install the requirements, then set the tunnel values in your private
`backend/.env`:

```env
SSH_TUNNEL_ENABLED=true
SSH_TUNNEL_HOST=your_turing_ssh_host
SSH_TUNNEL_PORT=22
SSH_TUNNEL_USER=your_turing_username
SSH_TUNNEL_PASSWORD=your_turing_ssh_password
SSH_TUNNEL_LOCAL_PORT=3307
SSH_TUNNEL_DB_HOST=127.0.0.1
SSH_TUNNEL_DB_PORT=3306
```

`SSH_TUNNEL_PASSWORD` is your Turing SSH password. It is separate from
`DB_PASSWORD`, which remains your MariaDB password. The database name and user
remain in `DB_NAME` and `DB_USER`. If you use an SSH key, leave
`SSH_TUNNEL_PASSWORD` empty and set `SSH_TUNNEL_KEY_FILE` to its local path;
for an encrypted key, set `SSH_TUNNEL_KEY_PASSWORD` too. Keep `.env` and private
keys out of Git.

`SSH_TUNNEL_DB_HOST` is the MariaDB address as seen from Turing (often
`127.0.0.1`). When the tunnel is enabled, `DB_HOST` and `DB_PORT` are ignored.
The Python process opens the tunnel when it first connects to MariaDB and
closes it when the process exits. To check connectivity, run
`python -m backend.check_db` from the project root. When the backend runs
on Turing itself, set `SSH_TUNNEL_ENABLED=false` and use the direct `DB_HOST`
and `DB_PORT` values provided by your course.

Flask serves the frontend and API from the same origin. Open
`http://127.0.0.1:5000/` instead of opening an HTML file directly or starting a
separate frontend server. The root page opens the login screen; the links load
the other HTML pages from the same Flask server.

The API starts with:

- `GET /api/health` - confirms the Flask API is running.
- `GET /api/health/db` - checks the MariaDB connection using `SELECT 1`.
- `POST /api/users/register` - validates an account, hashes its password with
  Argon2id, and inserts the account into the `users` table.
- `POST /api/auth/login` - accepts a username or email and password, then sets
  a short-lived session cookie.
- `GET /api/auth/me` - returns the signed-in account and CSRF token.
- `POST /api/auth/logout` - revokes the current session; requires the CSRF token
  in the `X-CSRF-Token` request header.
- `POST /api/events` - creates an event; the creating user becomes its host.
- `GET /api/events` and `GET /api/events/<eventId>` - list or read events where
  the signed-in user is an active member.
- `POST /api/events/<eventId>/invitations` - host invites an existing user by
  username or email.
- `GET /api/event-invitations` - lists the signed-in user's pending invitations.
- `POST /api/event-invitations/<invitationId>/respond` - accepts or declines an
  invitation.
- `POST /api/events/<eventId>/leave` - lets an active non-host member leave.
- `POST /api/events/<eventId>/end` - lets the host end an event and removes its
  temporary location updates.

Event write requests require the authenticated session cookie and matching
`X-CSRF-Token` header. Event creation accepts JSON like:

```json
{
  "eventName": "Study Group",
  "description": "Meet at the library",
  "eventDate": "2026-12-03",
  "eventTime": "18:30",
  "endsAt": "2026-12-04T01:00:00Z",
  "radiusMeters": 100,
  "locationId": null
}
```

Event times use the location's local time; `endsAt`, when provided, is stored
as UTC. A location must already exist in `locations` before its ID can be
attached. Invited users must have an account; only the host can invite or end
an event.

Registration expects JSON containing exactly these fields:

```json
{
  "firstName": "Alex",
  "lastName": "Jones",
  "email": "alex.jones@example.com",
  "username": "alexjones",
  "password": "SafeExample9!"
}
```

Apply `databases/schema.sql` to the MariaDB database before calling the
registration endpoint. It returns `201` for a new account, `400` for invalid
input, `409` if the email or username is already in use, and `503` if the
database is unavailable. Email validation checks syntax; it does not prove the
mailbox exists.

The API requires a 3-to-50-character username using letters, numbers, dots,
hyphens, or underscores. Passwords must be 12 to 128 characters, include a
capital letter, number, and non-whitespace symbol, contain no whitespace, and
not include the first or last name.

The Create Account form posts to the registration endpoint and displays
validation, duplicate-account, and connection errors. The login page calls the
login endpoint, and the home and profile pages check for an active session
before showing their contents. Registration does not automatically sign the
new account in; the user must log in afterward.

The session cookie is HttpOnly, SameSite=Strict, and lasts for 12 hours by
default. Set `SESSION_TTL_HOURS` to a value from 1 to 168. Set
`SESSION_COOKIE_SECURE=true` when the API is served over HTTPS. The CSRF token
is returned by login and `/api/auth/me`; send it as `X-CSRF-Token` on
state-changing authenticated requests. Serve the frontend and API from the
same site for cookie authentication; opening the HTML directly as a `file:`
URL will not establish the intended browser session.

Apply `databases/schema.sql` to a new database. For an existing database that
already has the base tables, apply `databases/migrations/001_user_sessions.sql`
for login sessions and `databases/migrations/002_event_invitations.sql` for
event invitations before using those endpoints.

The database health endpoint returns a generic error to clients if the
connection fails; credential and server details stay in the server log.

## Location key and permissions

`MAPS_API_KEY` is an optional placeholder for a future server-side maps or
geocoding provider. The current frontend gets GPS through the browser's
Geolocation API and displays OpenStreetMap tiles; neither currently uses this
key. Do not put a real provider secret in frontend JavaScript. If a selected
provider needs a browser-visible key, restrict it in that provider's console
to the required APIs and allowed origins.

The browser asks the user for device location permission. That permission
alone must not start sharing a location with other event members. The app
should explain when sharing starts and stops and obtain a clear opt-in for each
event. Backend access checks still need to enforce these rules on every
request:

- A signed-in user can read or update only their own account and preferences.
- Only an event host can edit or end that event; active event members can view
  event details and the current locations shared for that event.
- Users may join only through the event's allowed invitation/join flow. A user
  who left, was removed, or is not a member cannot read event locations,
  messages, polls, or member lists.
- Members can write their own location only while opted in and actively in the
  event. Leaving or ending the event must stop updates and delete temporary
  location rows. Do not accept a user ID from the request as proof of identity.
- SOS should reach only the configured event recipients. Contacting emergency
  services needs a separately designed, explicit user action and reliable
  destination; it is not implemented by this backend.

## Backend work still needed

Currently implemented: database connectivity checks, account registration,
login, revocable sessions, session checks on the home and profile pages, and
event creation, listing, invitations, invite responses, leaving, and ending.
The following are not implemented yet:

- Account recovery and login rate limiting.
- Event editing/cancellation and additional event administration.
- Profile/preferences and friend management APIs.
- Per-event location consent and location update APIs. The current lifecycle
  endpoints delete temporary location rows when a member leaves or the host
  ends the event, but users cannot yet start or stop sharing through an API.
- Distance calculations, boundary handling, inactive-device detection, and
  timely alert delivery.
- Notification retrieval/mark-read, event messages, polls/voting, and SOS
  delivery. The current SOS button still only opens the phone dialer.
- Backend authorization and integration tests for the database-backed routes.
- Production deployment protections such as HTTPS, secret management, rate
  limiting, and operational monitoring. The Flask development server is not
  suitable for deployment.

This development server is for local development only. Do not expose it to the
public internet as a production server.
