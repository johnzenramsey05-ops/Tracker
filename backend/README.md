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

To verify a MariaDB password interactively without saving it into `.env`, use:

```sh
python -m backend.check_db --prompt-password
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
and `DB_PORT` values provided by your course. For compatibility with the
teacher's sample connection script, `SSH_HOST`, `SSH_PORT`, `SSH_USER`, and
`SSH_PASSWORD` are also accepted. If `SSH_TUNNEL_ENABLED` is omitted, setting
`SSH_HOST` automatically enables the tunnel. `DB_REMOTE_HOST` and
`DB_REMOTE_PORT` are accepted as aliases for the tunnel's remote MariaDB host
and port.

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
  a short-lived session cookie. Five failures per account identity or IP in a
  15-minute window trigger a 15-minute cooldown; throttled responses include a
  `Retry-After` header.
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
- `PUT /api/events/<eventId>/location-sharing` - lets an active member opt in
  or stop sharing locations for that event.
- `PUT /api/events/<eventId>/location` - updates the signed-in member's latest
  location while they are opted in.
- `GET /api/events/<eventId>/locations` - returns the latest locations for
  opted-in active members, including `connectionStatus` (`active` or
  `inactive` after 10 seconds without an update); only active event members can
  read them. Last-known positions are retained for up to 60 seconds, then
  deleted during a location read or update.
- `GET /api/notifications?limit=25&unreadOnly=false` - lists the signed-in
  user's newest notifications. `limit` can be 1 through 100.
- `PUT /api/notifications/<notificationId>/read` - marks one of the signed-in
  user's notifications read. Send an empty JSON object and the CSRF header.
- `GET /api/profile` and `PUT /api/profile` - read/update the signed-in user's
  first and last name, appearance preference, and saved notification preference.
- `GET /api/friends`, `POST /api/friends`, and
  `POST /api/friends/<friendshipId>/respond` - list, request, and accept/decline
  friendships. `DELETE /api/friends/<friendshipId>` removes a relationship.
- `GET` and `POST /api/events/<eventId>/messages` - read/send event messages.
- `GET` and `POST /api/events/<eventId>/polls` - list/create event polls;
  `POST /api/events/<eventId>/polls/<pollId>/vote` casts or changes a vote.
- `POST /api/events/<eventId>/sos` - creates an in-app emergency alert for the
  event's other active members. It accepts `{}` and has a one-minute per-member
  cooldown; it does not call emergency services.

Location updates also calculate distance from the event's saved location. When
a member's reported accuracy places them clearly beyond the configured radius,
the backend sends an in-app `geofence_exit` notification to the other active
members. A clear return inside the boundary resets that member's transition
state so a later exit can alert again. Boundary-overlapping or missing accuracy
fixes do not trigger an alert. Events without saved coordinates cannot generate
geofence alerts.
Clients should refresh the locations endpoint at an appropriate interval to
observe a member becoming inactive; the backend reports status during reads and
does not run a push notification or background scheduler for this state.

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
  "location": {
    "name": "Campus center",
    "address": "123 College Ave",
    "latitude": 34.3668,
    "longitude": -89.5192
  }
}
```

`location` is optional. The Home form lets the host click the venue on the map
or enter coordinates. When supplied, the API creates the saved venue row and
attaches it to the event in the same transaction. The form converts event start
time and duration into the UTC `endsAt` value.

For location sharing, first opt in for an active event:

```json
{"enabled": true}
```

Send that to `PUT /api/events/<eventId>/location-sharing`. Then send the
signed-in user's current position to `PUT /api/events/<eventId>/location`:

```json
{"latitude": 40.015, "longitude": -105.27, "accuracyMeters": 8.5}
```

The API uses the authenticated account as the location owner and records the
update time itself. `GET /api/events/<eventId>/locations` returns only the
latest positions for members who are still active and opted in. Send
`{"enabled": false}` to stop sharing; this immediately deletes that user's
current location row. Positions older than 60 seconds are removed during
location reads and writes; there is no background database scheduler for a
completely idle application. Leaving or ending the event also clears location
rows and revokes sharing consent.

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
for login sessions, `databases/migrations/002_event_invitations.sql` for event
invitations, `databases/migrations/003_event_location_sharing.sql` before
location sharing, `databases/migrations/004_event_geofence_state.sql` before
geofence alerts, and `databases/migrations/005_backend_features.sql` for
preferences, messaging, polls, and SOS cooldown storage. Apply
`databases/migrations/006_login_attempt_limits.sql` to enable login throttling.
Migration 005 uses
`CREATE TABLE IF NOT EXISTS` for compatibility with tables already in schema.
Set `LOGIN_RATE_LIMIT_SECRET` in `backend/.env` to a long random value; if it is
omitted, the backend derives its HMAC key from `DB_PASSWORD`. The database
stores keyed hashes rather than raw usernames or IP addresses for rate limits.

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
- Location requests accept latitude, longitude, and optional accuracy in
  meters. The API timestamps updates itself and replaces the member's previous
  row, so it does not keep a location trail. Send `X-CSRF-Token` on both PUT
  requests. Disabling sharing immediately deletes that member's current row.
- SOS creates an in-app notification for active members of that event only.
  Contacting emergency services remains an explicit separate action.

## Backend work still needed

Currently implemented: database connectivity checks, account registration,
login, revocable sessions, session checks on the home and profile pages, event
creation/listing/invitations/responses/leaving/ending, per-event location
consent/update/read endpoints with membership checks and temporary row cleanup,
geofence alerts and stale-location status, notification listing/read, profile
preferences, friend requests, event messages/polls, and in-app event SOS alerts.
The following are not implemented yet:

- Account recovery. Login throttling is implemented, but password reset still
  needs a real email provider and one-time reset-token flow.
- Event editing and additional event administration. Hosts can cancel an
  event, which removes active membership, sharing consent, temporary locations,
  and pending invitations; editing event details and managing individual
  members are not implemented.
- Push notification delivery. The frontend refreshes active event data every
  10 seconds; inactive status and geofence alerts are in-app only.
- A MariaDB-backed route integration suite. The optional integration check
  currently validates a live connection and required tables/columns.
- Production deployment protections such as enforced HTTPS, secret management,
  API-wide rate limiting, and operational monitoring. Secure cookies can be
  enabled with `SESSION_COOKIE_SECURE=true`, but the app does not enforce HTTPS
  or provide production server configuration. The Flask development server is
  not suitable for deployment.

This development server is for local development only. Do not expose it to the
public internet as a production server.

Run the backend route tests with:

```sh
python -m unittest discover --start-directory tests --pattern "test_backend_*.py" --verbose
```

The route tests use an in-memory database mock. To run the read-only MariaDB
connection/schema check, ensure the SSH tunnel is available and `backend/.env`
is configured, then opt in from PowerShell:

```powershell
$env:RUN_DB_INTEGRATION = "1"
python -m unittest discover --start-directory tests --pattern "test_backend_database_integration.py" --verbose
Remove-Item Env:\RUN_DB_INTEGRATION
```
