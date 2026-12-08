"""CyberTrak API. Run from the repository root with: flask --app backend.app run"""

import hashlib
import hmac
import html
import ipaddress
import json
import logging
import math
import os
import secrets
from datetime import datetime, time, timedelta, timezone
from functools import wraps
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

import psycopg
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from flask import Flask, abort, g, jsonify, make_response, request, send_from_directory

from backend.database.connection import connect_db
from backend.validation import is_valid_email, validate_password, validate_registration

# Keep request parsing bounded, and tune location freshness separately from database retention.
MAX_REQUEST_BYTES = 16 * 1024
LOCATION_INACTIVE_AFTER_SECONDS = 45
LOCATION_RETENTION_SECONDS = 300
PASSWORD_RESET_TOKEN_MINUTES = 30
LOGIN_FAILURE_LIMIT = 5
LOGIN_IP_FAILURE_LIMIT = 50
LOGIN_RATE_WINDOW_MINUTES = 15
LOGIN_LOCKOUT_MINUTES = 15
SESSION_COOKIE = "cybertrak_session"
CSRF_COOKIE = "cybertrak_csrf"
FRONTEND_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_FILES = frozenset({
    "2FactorAuthentication.html",
    "AboutUs.html",
    "ChangePassword.html",
    "CreateAccount.html",
    "CreateEvent.html",
    "DisplayName.html",
    "ForgotPassword.html",
    "Friends.html",
    "HelpSupport.html",
    "HomePage.html",
    "JavaScript.js",
    "LocationPermissions.html",
    "LoginPage.html",
    "ManageConsent.html",
    "ManageEvents.html",
    "ManagePersonalData.html",
    "ParentalConsent.html",
    "PrivacyPolicy.html",
    "Profile.html",
    "ResetPassword.html",
    "TermsConditions.html",
    "style.css",
    "style1.css",
    "validation.js",
})


# Used to reject ambiguous JSON bodies that repeat a property name.
class DuplicateJSONKey(ValueError):
    pass


# Rejects JSON objects that repeat a key, avoiding ambiguous request values.
def reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateJSONKey("Duplicate JSON key")
        result[key] = value
    return result


# Reads a bounded JSON request body and verifies it is an object.
def read_json_object():
    """Parse a JSON object and reject duplicate keys and non-object bodies."""
    if request.mimetype != "application/json":
        return None, (jsonify({"error": "Content-Type must be application/json."}), 415)
    try:
        data = json.loads(
            request.get_data(cache=False),
            object_pairs_hook=reject_duplicate_keys,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, DuplicateJSONKey):
        return None, (jsonify({"error": "Request body must be valid JSON without duplicate keys."}), 400)
    if not isinstance(data, dict):
        return None, (jsonify({"error": "Request body must be a JSON object."}), 400)
    return data, None


# Hashes a secret token before it is stored or compared in the database.
def digest_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


# Represents provider/configuration failures during an address lookup.
class GeocodingError(RuntimeError):
    """Raised when Geoapify is unavailable or isn't configured."""


# Represents a valid geocoding request for which no matching venue was found.
class AddressNotFoundError(ValueError):
    """Raised when Geoapify returns no match for a venue address."""


# Looks up coordinates for a venue address using the configured geocoding provider.
def geocode_address(address):
    """Look up one venue address through Geoapify without exposing its key."""
    api_key = os.getenv("GEOCODING_API_KEY", "").strip()
    if not api_key or api_key.startswith("replace_with_"):
        raise GeocodingError("Address lookup is not configured.")

    query = urlencode({"text": address, "format": "json", "limit": 1, "apiKey": api_key})
    req = Request(
        f"https://api.geoapify.com/v1/geocode/search?{query}",
        headers={"User-Agent": "CyberTrak/1.0 venue geocoding"},
    )
    try:
        with urlopen(req, timeout=8) as response:
            result_payload = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise GeocodingError("Address lookup is temporarily unavailable.") from error

    results = result_payload.get("results") if isinstance(result_payload, dict) else None
    if not isinstance(results, list) or not results:
        raise AddressNotFoundError("We couldn't find that address. Add more detail or select the venue on the map.")
    match = results[0]
    latitude = match.get("lat") if isinstance(match, dict) else None
    longitude = match.get("lon") if isinstance(match, dict) else None
    if (
        isinstance(latitude, bool) or not isinstance(latitude, (int, float)) or not -90 <= latitude <= 90
        or isinstance(longitude, bool) or not isinstance(longitude, (int, float)) or not -180 <= longitude <= 180
    ):
        raise GeocodingError("Address lookup returned an invalid location.")
    return {"latitude": latitude, "longitude": longitude}


# Builds a stable, scope-specific key for authentication throttling.
def login_rate_limit_key(scope, value):
    """Hash a login identity/IP bucket without storing its original value."""
    secret = os.getenv("LOGIN_RATE_LIMIT_SECRET", "").strip()
    if not secret or secret.startswith("replace_with_"):
        secret = os.getenv("PGPASSWORD") or os.getenv("DATABASE_URL") or "local-development"
    message = f"{scope}:{value}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


# Extracts and validates the requesting client IP address.
def get_client_ip():
    """Return Render's forwarded visitor IP, falling back to the peer IP."""
    candidate = request.headers.get("CF-Connecting-IP", "").strip()
    if not candidate:
        # Render recommends X-Forwarded-For to identify the original visitor.
        candidate = request.headers.get("X-Forwarded-For", "").split(",", 1)[0].strip()
    if not candidate:
        candidate = request.remote_addr or "unknown"
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return request.remote_addr or "unknown"


# Sends the one-time password-reset link through Resend.
def send_password_reset_email(recipient, reset_url):
    """Send a reset link through the Resend email API without logging secrets."""
    api_key = os.getenv("EMAIL_PROVIDER_API_KEY", "").strip()
    from_address = os.getenv("EMAIL_FROM_ADDRESS", "").strip()
    if not api_key or api_key.startswith("replace_with_") or not from_address:
        raise RuntimeError("Password reset email is not configured")

    safe_url = html.escape(reset_url, quote=True)
    payload = {
        "from": from_address,
        "to": [recipient],
        "subject": "Reset your CyberTrak password",
        "text": (
            "We received a request to reset your CyberTrak password. "
            f"Use this one-time link within {PASSWORD_RESET_TOKEN_MINUTES} minutes: {reset_url}\n\n"
            "If you did not request this, you can ignore this email."
        ),
        "html": (
            "<p>We received a request to reset your CyberTrak password.</p>"
            f'<p><a href="{safe_url}">Reset your password</a>. '
            f"This one-time link expires in {PASSWORD_RESET_TOKEN_MINUTES} minutes.</p>"
            "<p>If you did not request this, you can ignore this email.</p>"
        ),
    }
    req = Request(
        "https://api.resend.com/emails",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(req, timeout=10) as response:
            if response.status not in (200, 201):
                raise RuntimeError("Email provider rejected the reset email")
    except (HTTPError, URLError, TimeoutError) as error:
        raise RuntimeError("Email provider could not send the reset email") from error


# Calculates straight-line distance between two geographic coordinates.
def distance_meters(latitude_a, longitude_a, latitude_b, longitude_b):
    """Return great-circle distance between two GPS coordinates in meters."""
    earth_radius_meters = 6_371_000
    lat_a, lat_b = math.radians(latitude_a), math.radians(latitude_b)
    delta_lat = math.radians(latitude_b - latitude_a)
    delta_lon = math.radians(longitude_b - longitude_a)
    haversine = (
        math.sin(delta_lat / 2) ** 2
        + math.cos(lat_a) * math.cos(lat_b) * math.sin(delta_lon / 2) ** 2
    )
    haversine = min(1.0, max(0.0, haversine))
    return earth_radius_meters * 2 * math.atan2(math.sqrt(haversine), math.sqrt(1 - haversine))


# Creates the Flask app, configures security, and registers API routes.
def create_app():
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = MAX_REQUEST_BYTES
    app.config["SESSION_COOKIE_SECURE"] = os.getenv("SESSION_COOKIE_SECURE", "false").lower() == "true"
    try:
        session_ttl_hours = int(os.getenv("SESSION_TTL_HOURS", "12"))
    except ValueError as error:
        raise RuntimeError("SESSION_TTL_HOURS must be an integer") from error
    if not 1 <= session_ttl_hours <= 168:
        raise RuntimeError("SESSION_TTL_HOURS must be between 1 and 168")
    app.logger.setLevel(logging.INFO)
    password_hasher = PasswordHasher()

    # Protects a route by requiring a valid session cookie.
    def authenticated(view):
        # Loads the session owner and enforces CSRF validation on write requests.
        @wraps(view)
        def wrapped(*args, **kwargs):
            raw_token = request.cookies.get(SESSION_COOKIE, "")
            if not raw_token:
                return jsonify({"error": "Authentication required."}), 401

            connection = None
            cursor = None
            try:
                connection = connect_db()
                cursor = connection.cursor()
                cursor.execute(
                    "SELECT s.csrf_token_hash, u.user_id, u.fname, u.lname, u.email, u.username "
                    "FROM user_sessions s JOIN users u ON u.user_id = s.user_id "
                    "WHERE s.session_token_hash = %s AND s.expires_at > (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')",
                    (digest_token(raw_token),),
                )
                row = cursor.fetchone()
                if row is None:
                    return jsonify({"error": "Authentication required."}), 401
                g.current_user = {
                    "userId": row[1],
                    "firstName": row[2],
                    "lastName": row[3],
                    "email": row[4],
                    "username": row[5],
                }
                g.session_token_hash = digest_token(raw_token)
                g.csrf_token_hash = row[0]
            except (psycopg.Error, RuntimeError, ValueError):
                app.logger.exception("Session authentication failed")
                return jsonify({"error": "Authentication service is unavailable."}), 503
            finally:
                if cursor is not None:
                    cursor.close()
                if connection is not None:
                    connection.close()

            return view(*args, **kwargs)
        return wrapped

    # Checks the CSRF token supplied with a state-changing request.
    def csrf_valid():
        supplied = request.headers.get("X-CSRF-Token", "")
        return bool(supplied) and hmac.compare_digest(
            digest_token(supplied), g.csrf_token_hash
        )

    # Returns notifications belonging to the current user.
    @app.get("/api/notifications")
    @authenticated
    def list_notifications():
        """List only the signed-in user's newest notifications."""
        raw_limit = request.args.get("limit", "25")
        unread_only = request.args.get("unreadOnly", "false")
        if not raw_limit.isdigit() or not 1 <= int(raw_limit) <= 100:
            return jsonify({"error": "limit must be an integer from 1 to 100."}), 400
        if unread_only not in {"true", "false"}:
            return jsonify({"error": "unreadOnly must be true or false."}), 400

        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            query = (
                "SELECT notification_id, event_id, notification_type, message, is_read, created_at "
                "FROM notifications WHERE user_id = %s"
            )
            params = [g.current_user["userId"]]
            if unread_only == "true":
                query += " AND is_read = FALSE"
            query += (
                " ORDER BY CASE WHEN notification_type = 'event_sos' THEN 0 ELSE 1 END, "
                "created_at DESC, notification_id DESC LIMIT %s"
            )
            params.append(int(raw_limit))
            cursor.execute(query, tuple(params))
            notifications = [
                {
                    "notificationId": row[0],
                    "eventId": row[1],
                    "type": row[2],
                    "message": row[3],
                    "isRead": bool(row[4]),
                    "createdAt": row[5].isoformat(sep=" ") if hasattr(row[5], "isoformat") else str(row[5]),
                }
                for row in cursor.fetchall()
            ]
            return jsonify({"notifications": notifications}), 200
        except (psycopg.Error, RuntimeError, ValueError):
            app.logger.exception("Notification listing failed")
            return jsonify({"error": "Notifications are temporarily unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Marks one of the current user's notifications as read.
    @app.put("/api/notifications/<int:notification_id>/read")
    @authenticated
    def mark_notification_read(notification_id):
        if not csrf_valid():
            return jsonify({"error": "Valid CSRF token required."}), 403
        data, error_response = read_json_object()
        if error_response:
            return error_response
        if data:
            return jsonify({"error": "Request body must be an empty JSON object."}), 400

        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            cursor.execute(
                "SELECT notification_id FROM notifications WHERE notification_id = %s AND user_id = %s",
                (notification_id, g.current_user["userId"]),
            )
            if cursor.fetchone() is None:
                return jsonify({"error": "Notification was not found."}), 404
            cursor.execute(
                "UPDATE notifications SET is_read = TRUE WHERE notification_id = %s AND user_id = %s",
                (notification_id, g.current_user["userId"]),
            )
            connection.commit()
            return jsonify({"status": "read", "notificationId": notification_id}), 200
        except psycopg.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Marking notification read failed")
            return jsonify({"error": "Notification could not be updated."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Checks that a user is an active member of an event.
    def active_event_membership(cursor, event_id, user_id, lock=False):
        lock_clause = " FOR UPDATE" if lock else ""
        cursor.execute(
            "SELECT em.role, em.location_sharing_enabled, e.status "
            "FROM eventmembers em JOIN events e ON e.event_id = em.event_id "
            "WHERE em.event_id = %s AND em.user_id = %s AND em.status = 'active'" + lock_clause,
            (event_id, user_id),
        )
        return cursor.fetchone()

    # Sets the secure session and CSRF cookies on an HTTP response.
    def set_auth_cookies(response, session_token, csrf_token, max_age):
        secure = app.config["SESSION_COOKIE_SECURE"]
        response.set_cookie(
            SESSION_COOKIE,
            session_token,
            max_age=max_age,
            httponly=True,
            secure=secure,
            samesite="Strict",
            path="/api",
        )
        response.set_cookie(
            CSRF_COOKIE,
            csrf_token,
            max_age=max_age,
            httponly=False,
            secure=secure,
            samesite="Strict",
            path="/api",
        )
        return response

    # Serves the main frontend page from the project directory.
    @app.get("/")
    def frontend_home():
        return send_from_directory(FRONTEND_ROOT, "LoginPage.html")

    # Serves a frontend asset while restricting file lookup to the frontend directory.
    @app.get("/<path:filename>")
    def frontend_file(filename):
        if filename not in FRONTEND_FILES:
            abort(404)
        return send_from_directory(FRONTEND_ROOT, filename)

    # Reports whether the Flask service is responding.
    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok"}), 200

    # Checks database connectivity without exposing credentials or query details.
    @app.get("/api/health/db")
    def database_health():
        connection = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            try:
                cursor.execute("SELECT 1")
                cursor.fetchone()
            finally:
                cursor.close()
            return jsonify({"status": "ok", "database": "connected"}), 200
        except (psycopg.Error, RuntimeError, ValueError):
            # Keep credentials and server details out of the HTTP response.
            app.logger.exception("PostgreSQL health check failed")
            return jsonify({"status": "error", "database": "unavailable"}), 503
        finally:
            if connection is not None:
                connection.close()

    # Returns a controlled error when a request exceeds the configured size limit.
    @app.errorhandler(413)
    def request_too_large(_error):
        return jsonify({"error": "Request body is too large."}), 413

    # Validates and creates an account, storing only a password hash.
    @app.post("/api/users/register")
    def register_user():
        data, error_response = read_json_object()
        if error_response:
            return error_response

        errors, values = validate_registration(data)
        if errors:
            return jsonify({"errors": errors}), 400

        password_hash = password_hasher.hash(values.pop("password"))
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            cursor.execute(
                "INSERT INTO users (fname, lname, email, username, password_hash) "
                "VALUES (%s, %s, %s, %s, %s) RETURNING user_id",
                (
                    values["fname"],
                    values["lname"],
                    values["email"],
                    values["username"],
                    password_hash,
                ),
            )
            user_id = cursor.fetchone()[0]
            connection.commit()
            return jsonify({"userId": user_id, "username": values["username"]}), 201
        except psycopg.IntegrityError as error:
            if connection is not None:
                connection.rollback()
            if getattr(error, "sqlstate", None) == "23505":
                return jsonify({"error": "Email or username is already registered."}), 409
            app.logger.exception("PostgreSQL rejected a registration insert")
            return jsonify({"error": "Registration could not be completed."}), 500
        except (psycopg.Error, RuntimeError, ValueError):
            if connection is not None:
                connection.rollback()
            app.logger.exception("PostgreSQL registration failed")
            return jsonify({"error": "Registration service is unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Checks credentials, enforces rate limits, and creates an authenticated session.
    @app.post("/api/auth/login")
    def login():
        data, error_response = read_json_object()
        if error_response:
            return error_response
        if set(data) != {"usernameOrEmail", "password"}:
            return jsonify({"error": "Provide usernameOrEmail and password."}), 400

        identity = data.get("usernameOrEmail")
        password = data.get("password")
        if (
            not isinstance(identity, str)
            or not identity.strip()
            or len(identity) > 254
            or not isinstance(password, str)
            or not password
            or len(password) > 128
        ):
            return jsonify({"error": "Invalid username/email or password."}), 401

        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            normalized_identity = identity.strip().casefold()
            rate_keys = (
                login_rate_limit_key("identity", normalized_identity),
                login_rate_limit_key("ip", get_client_ip()),
            )
            rate_limits = (LOGIN_FAILURE_LIMIT, LOGIN_IP_FAILURE_LIMIT)
            cursor.execute(
                "DELETE FROM login_attempt_limits WHERE updated_at < "
                "(CURRENT_TIMESTAMP AT TIME ZONE 'UTC') - INTERVAL '1 day'"
            )
            cursor.execute(
                "SELECT bucket_key, locked_until FROM login_attempt_limits "
                "WHERE bucket_key IN (%s, %s)",
                rate_keys,
            )
            now = datetime.now(timezone.utc).replace(tzinfo=None)
            locked_until = [row[1] for row in cursor.fetchall() if row[1] and row[1] > now]
            if locked_until:
                retry_after = max(1, math.ceil((min(locked_until) - now).total_seconds()))
                response = jsonify({"error": "Too many sign-in attempts. Try again later."})
                response.headers["Retry-After"] = str(retry_after)
                return response, 429

            cursor.execute(
                "SELECT user_id, fname, lname, email, username, password_hash "
                "FROM users WHERE username = %s OR email = %s LIMIT 1",
                (identity.strip(), identity.strip()),
            )
            user = cursor.fetchone()
            try:
                valid_password = user is not None and password_hasher.verify(user[5], password)
            except (VerifyMismatchError, VerificationError, InvalidHashError):
                valid_password = False
            if not valid_password:
                for bucket_key, attempt_limit in zip(rate_keys, rate_limits):
                    cursor.execute(
                        "INSERT INTO login_attempt_limits "
                        "(bucket_key, failed_attempts, window_started_at, locked_until) "
                        "VALUES (%s, 1, (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), NULL) "
                        "ON CONFLICT (bucket_key) DO UPDATE SET "
                        "locked_until = CASE "
                        f"WHEN login_attempt_limits.window_started_at <= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC') - INTERVAL '{LOGIN_RATE_WINDOW_MINUTES} minutes' THEN NULL "
                        "WHEN login_attempt_limits.failed_attempts + 1 >= %s "
                        f"THEN (CURRENT_TIMESTAMP AT TIME ZONE 'UTC') + INTERVAL '{LOGIN_LOCKOUT_MINUTES} minutes' "
                        "ELSE login_attempt_limits.locked_until END, "
                        "failed_attempts = CASE "
                        f"WHEN login_attempt_limits.window_started_at <= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC') - INTERVAL '{LOGIN_RATE_WINDOW_MINUTES} minutes' THEN 1 "
                        "ELSE login_attempt_limits.failed_attempts + 1 END, "
                        "window_started_at = CASE "
                        f"WHEN login_attempt_limits.window_started_at <= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC') - INTERVAL '{LOGIN_RATE_WINDOW_MINUTES} minutes' "
                        "THEN (CURRENT_TIMESTAMP AT TIME ZONE 'UTC') ELSE login_attempt_limits.window_started_at END, "
                        "updated_at = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')",
                        (bucket_key, attempt_limit),
                    )
                cursor.execute(
                    "SELECT locked_until FROM login_attempt_limits "
                    "WHERE bucket_key IN (%s, %s)",
                    rate_keys,
                )
                locked_until = [row[0] for row in cursor.fetchall() if row[0] and row[0] > now]
                connection.commit()
                if locked_until:
                    retry_after = max(1, math.ceil((min(locked_until) - now).total_seconds()))
                    response = jsonify({"error": "Too many sign-in attempts. Try again later."})
                    response.headers["Retry-After"] = str(retry_after)
                    return response, 429
                return jsonify({"error": "Invalid username/email or password."}), 401

            session_token = secrets.token_urlsafe(32)
            csrf_token = secrets.token_urlsafe(32)
            expires_at = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=session_ttl_hours)
            cursor.execute("DELETE FROM user_sessions WHERE expires_at <= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')")
            cursor.execute(
                "DELETE FROM login_attempt_limits WHERE bucket_key = %s",
                (rate_keys[0],),
            )
            cursor.execute(
                "INSERT INTO user_sessions (user_id, session_token_hash, csrf_token_hash, expires_at) "
                "VALUES (%s, %s, %s, %s)",
                (user[0], digest_token(session_token), digest_token(csrf_token), expires_at),
            )
            connection.commit()
            response = make_response(jsonify({
                "user": {
                    "userId": user[0],
                    "firstName": user[1],
                    "lastName": user[2],
                    "email": user[3],
                    "username": user[4],
                },
                "csrfToken": csrf_token,
                "expiresIn": session_ttl_hours * 3600,
            }), 200)
            return set_auth_cookies(response, session_token, csrf_token, session_ttl_hours * 3600)
        except (psycopg.Error, RuntimeError, ValueError):
            if connection is not None:
                connection.rollback()
            app.logger.exception("Login failed")
            return jsonify({"error": "Authentication service is unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Creates a one-time reset token and sends it by email when configured.
    @app.post("/api/auth/password-reset")
    def request_password_reset():
        data, error_response = read_json_object()
        if error_response:
            return error_response
        if set(data) != {"email"} or not is_valid_email(data.get("email")):
            return jsonify({"error": "Enter a valid email address."}), 400

        api_key = os.getenv("EMAIL_PROVIDER_API_KEY", "").strip()
        from_address = os.getenv("EMAIL_FROM_ADDRESS", "").strip()
        public_app_url = os.getenv("PUBLIC_APP_URL", "").strip().rstrip("/")
        parsed_app_url = urlsplit(public_app_url)
        if (
            not api_key or api_key.startswith("replace_with_") or not from_address
            or parsed_app_url.scheme not in {"https", "http"} or not parsed_app_url.netloc
            or (parsed_app_url.scheme != "https" and parsed_app_url.hostname not in {"localhost", "127.0.0.1"})
        ):
            return jsonify({"error": "Password reset email is not configured yet."}), 503

        generic_message = "If an account exists for that email, a reset link will be sent."
        connection = None
        cursor = None
        token_hash = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            cursor.execute("SELECT user_id FROM users WHERE email = %s", (data["email"].lower(),))
            user = cursor.fetchone()
            if user is None:
                return jsonify({"message": generic_message}), 202

            cursor.execute("DELETE FROM password_reset_tokens WHERE expires_at <= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')")
            cursor.execute(
                "SELECT 1 FROM password_reset_tokens WHERE user_id = %s AND used_at IS NULL "
                "AND created_at > (CURRENT_TIMESTAMP AT TIME ZONE 'UTC') - INTERVAL '1 minute' LIMIT 1",
                (user[0],),
            )
            if cursor.fetchone() is not None:
                connection.commit()
                return jsonify({"message": generic_message}), 202

            reset_token = secrets.token_urlsafe(32)
            token_hash = digest_token(reset_token)
            cursor.execute(
                "DELETE FROM password_reset_tokens WHERE user_id = %s AND used_at IS NULL",
                (user[0],),
            )
            cursor.execute(
                "INSERT INTO password_reset_tokens (user_id, token_hash, expires_at) "
                "VALUES (%s, %s, (CURRENT_TIMESTAMP AT TIME ZONE 'UTC') + INTERVAL '30 minutes')",
                (user[0], token_hash),
            )
            connection.commit()

            reset_url = f"{public_app_url}/ResetPassword.html?{urlencode({'token': reset_token})}"
            try:
                send_password_reset_email(data["email"].lower(), reset_url)
            except (RuntimeError, HTTPError, URLError, TimeoutError):
                cursor.execute("DELETE FROM password_reset_tokens WHERE token_hash = %s", (token_hash,))
                connection.commit()
                app.logger.exception("Password reset email delivery failed")
            return jsonify({"message": generic_message}), 202
        except (psycopg.Error, RuntimeError, ValueError):
            if connection is not None:
                connection.rollback()
            app.logger.exception("Password reset request failed")
            return jsonify({"error": "Password reset is temporarily unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Validates a reset token, updates the password, and revokes existing sessions.
    @app.post("/api/auth/password-reset/confirm")
    def confirm_password_reset():
        data, error_response = read_json_object()
        if error_response:
            return error_response
        if set(data) != {"token", "password"}:
            return jsonify({"error": "Provide the reset token and a new password."}), 400
        token = data.get("token")
        password = data.get("password")
        if not isinstance(token, str) or not token or len(token) > 200:
            return jsonify({"error": "This password reset link is invalid or expired."}), 400

        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            cursor.execute(
                "SELECT prt.reset_token_id, u.user_id, u.fname, u.lname "
                "FROM password_reset_tokens prt JOIN users u ON u.user_id = prt.user_id "
                "WHERE prt.token_hash = %s AND prt.used_at IS NULL "
                "AND prt.expires_at > (CURRENT_TIMESTAMP AT TIME ZONE 'UTC') FOR UPDATE OF prt",
                (digest_token(token),),
            )
            reset_row = cursor.fetchone()
            if reset_row is None:
                return jsonify({"error": "This password reset link is invalid or expired."}), 400

            errors = validate_password(password, reset_row[2], reset_row[3])
            if errors:
                return jsonify({"errors": errors}), 400

            new_password_hash = password_hasher.hash(password)
            cursor.execute("UPDATE users SET password_hash = %s WHERE user_id = %s", (new_password_hash, reset_row[1]))
            cursor.execute(
                "UPDATE password_reset_tokens SET used_at = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC') "
                "WHERE reset_token_id = %s",
                (reset_row[0],),
            )
            cursor.execute("DELETE FROM user_sessions WHERE user_id = %s", (reset_row[1],))
            cursor.execute(
                "DELETE FROM password_reset_tokens WHERE user_id = %s AND reset_token_id <> %s",
                (reset_row[1], reset_row[0]),
            )
            connection.commit()
            return jsonify({"message": "Password updated. You can now sign in."}), 200
        except (psycopg.Error, RuntimeError, ValueError):
            if connection is not None:
                connection.rollback()
            app.logger.exception("Password reset confirmation failed")
            return jsonify({"error": "Password reset is temporarily unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Returns the identity and CSRF token associated with the current session.
    @app.get("/api/auth/me")
    @authenticated
    def current_user():
        return jsonify({"user": g.current_user, "csrfToken": request.cookies.get(CSRF_COOKIE, "")}), 200

    # Revokes the current session and clears authentication cookies.
    @app.post("/api/auth/logout")
    @authenticated
    def logout():
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            cursor.execute(
                "UPDATE eventmembers SET location_sharing_enabled = FALSE, "
                "location_sharing_started_at = NULL, geofence_outside = FALSE "
                "WHERE user_id = %s AND location_sharing_enabled = TRUE",
                (g.current_user["userId"],),
            )
            cursor.execute(
                "DELETE FROM location_updates WHERE user_id = %s",
                (g.current_user["userId"],),
            )
            cursor.execute(
                "DELETE FROM user_sessions WHERE session_token_hash = %s",
                (g.session_token_hash,),
            )
            connection.commit()
        except (psycopg.Error, RuntimeError, ValueError):
            if connection is not None:
                connection.rollback()
            app.logger.exception("Logout failed")
            return jsonify({"error": "Authentication service is unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

        response = make_response("", 204)
        response.delete_cookie(SESSION_COOKIE, path="/api", secure=app.config["SESSION_COOKIE_SECURE"], httponly=True, samesite="Strict")
        response.delete_cookie(CSRF_COOKIE, path="/api", secure=app.config["SESSION_COOKIE_SECURE"], httponly=False, samesite="Strict")
        return response

    # Converts database date/time values to API-friendly text.
    def serialize_event_time(value, separator=None):
        if value is None:
            return None
        # PostgreSQL returns SQL TIME values as datetime.time.
        if isinstance(value, timedelta):
            return str(value)
        if hasattr(value, "isoformat"):
            if separator is not None:
                try:
                    return value.isoformat(sep=separator)
                except TypeError:
                    return value.isoformat()
            return value.isoformat()
        return str(value)

    # Maps an event database row to the response shape used by the frontend.
    def event_payload(row):
        return {
            "eventId": row[0],
            "creatorId": row[1],
            "locationId": row[2],
            "eventName": row[3],
            "description": row[4],
            "eventDate": serialize_event_time(row[5]),
            "eventTime": serialize_event_time(row[6]),
            "endsAt": serialize_event_time(row[7], separator=" "),
            "radiusMeters": row[8],
            "status": row[9],
            "createdAt": serialize_event_time(row[10], separator=" "),
            "role": row[11] if len(row) > 11 else None,
            "locationSharingEnabled": bool(row[12]) if len(row) > 12 else False,
            "venueLatitude": row[13] if len(row) > 13 else None,
            "venueLongitude": row[14] if len(row) > 14 else None,
        }

    # Validates an address and returns coordinates from the geocoding service.
    @app.post("/api/geocode")
    @authenticated
    def geocode_venue_address():
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        data, error_response = read_json_object()
        if error_response:
            return error_response
        address = data.get("address")
        if set(data) != {"address"} or not isinstance(address, str) or not address.strip() or len(address.strip()) > 150:
            return jsonify({"error": "Enter an address with 1 to 150 characters."}), 400
        try:
            return jsonify(geocode_address(address.strip())), 200
        except AddressNotFoundError as error:
            return jsonify({"error": str(error)}), 400
        except GeocodingError as error:
            return jsonify({"error": str(error)}), 503

    # Creates an event and its host membership in one database transaction.
    @app.post("/api/events")
    @authenticated
    def create_event():
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        data, error_response = read_json_object()
        if error_response:
            return error_response

        allowed = {"eventName", "description", "eventDate", "eventTime", "endsAt", "radiusMeters", "locationId", "location"}
        required = {"eventName", "eventDate", "eventTime"}
        if not required.issubset(data) or not set(data).issubset(allowed):
            return jsonify({"error": "Provide eventName, eventDate, and eventTime; optional fields are description, endsAt, radiusMeters, locationId, and location."}), 400

        name = data["eventName"]
        description = data.get("description")
        event_date = data["eventDate"]
        event_time = data["eventTime"]
        ends_at = data.get("endsAt")
        radius = data.get("radiusMeters", 100)
        location_id = data.get("locationId")
        venue = data.get("location")
        errors = []

        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
            errors.append("Event name is required and must be 100 characters or fewer.")
        if description is not None and (not isinstance(description, str) or len(description) > 255):
            errors.append("Description must be 255 characters or fewer.")
        try:
            parsed_date = datetime.strptime(event_date, "%Y-%m-%d").date() if isinstance(event_date, str) else None
            if parsed_date is not None and parsed_date.isoformat() != event_date:
                parsed_date = None
        except ValueError:
            parsed_date = None
        if parsed_date is None:
            errors.append("eventDate must use YYYY-MM-DD format.")
        try:
            parsed_time = time.fromisoformat(event_time) if isinstance(event_time, str) else None
            if parsed_time is not None and parsed_time.tzinfo is not None:
                parsed_time = None
        except ValueError:
            parsed_time = None
        if parsed_time is None:
            errors.append("eventTime must be a local time such as 18:30 or 18:30:00.")

        parsed_ends_at = None
        if ends_at is not None:
            try:
                if not isinstance(ends_at, str):
                    raise ValueError
                parsed_ends_at = datetime.fromisoformat(ends_at.replace("Z", "+00:00"))
                if parsed_ends_at.tzinfo is None:
                    parsed_ends_at = parsed_ends_at.replace(tzinfo=timezone.utc)
                parsed_ends_at = parsed_ends_at.astimezone(timezone.utc).replace(tzinfo=None)
            except ValueError:
                errors.append("endsAt must be an ISO 8601 date-time.")
        if isinstance(radius, bool) or not isinstance(radius, int) or not 1 <= radius <= 100000:
            errors.append("radiusMeters must be an integer from 1 to 100000.")
        if location_id is not None and (
            isinstance(location_id, bool) or not isinstance(location_id, int) or location_id < 1
        ):
            errors.append("locationId must be a positive integer or null.")
        if location_id is not None and venue is not None:
            errors.append("Provide either locationId or location, not both.")
        if venue is not None:
            if (
                not isinstance(venue, dict)
                or "name" not in venue
                or not set(venue).issubset({"name", "address", "latitude", "longitude"})
            ):
                errors.append("location must include a name and either an address or latitude/longitude coordinates.")
            else:
                venue_name = venue.get("name")
                venue_address = venue.get("address")
                venue_latitude = venue.get("latitude")
                venue_longitude = venue.get("longitude")
                has_latitude = "latitude" in venue
                has_longitude = "longitude" in venue
                if not isinstance(venue_name, str) or not venue_name.strip() or len(venue_name.strip()) > 100:
                    errors.append("Location name is required and must be 100 characters or fewer.")
                if venue_address is not None and (
                    not isinstance(venue_address, str) or len(venue_address) > 150
                ):
                    errors.append("Location address must be 150 characters or fewer.")
                if has_latitude != has_longitude:
                    errors.append("Provide both latitude and longitude, or leave both blank to look up the address.")
                if has_latitude and (
                    isinstance(venue_latitude, bool)
                    or not isinstance(venue_latitude, (int, float))
                    or not -90 <= venue_latitude <= 90
                ):
                    errors.append("Location latitude must be a number from -90 to 90.")
                if has_longitude and (
                    isinstance(venue_longitude, bool)
                    or not isinstance(venue_longitude, (int, float))
                    or not -180 <= venue_longitude <= 180
                ):
                    errors.append("Location longitude must be a number from -180 to 180.")
                if not has_latitude and not (isinstance(venue_address, str) and venue_address.strip()):
                    errors.append("Enter an address or select the venue on the map to set its coordinates.")
        if errors:
            return jsonify({"errors": errors}), 400

        if venue is not None and "latitude" not in venue:
            try:
                venue.update(geocode_address(venue["address"].strip()))
            except AddressNotFoundError as error:
                return jsonify({"error": str(error)}), 400
            except GeocodingError as error:
                return jsonify({"error": str(error)}), 503

        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            if venue is not None:
                cursor.execute(
                    "INSERT INTO locations (location_name, address, latitude, longitude) "
                    "VALUES (%s, %s, %s, %s) RETURNING location_id",
                    (
                        venue["name"].strip(),
                        (venue.get("address") or "").strip() or None,
                        venue["latitude"],
                        venue["longitude"],
                    ),
                )
                location_id = cursor.fetchone()[0]
            elif location_id is not None:
                cursor.execute("SELECT location_id FROM locations WHERE location_id = %s", (location_id,))
                if cursor.fetchone() is None:
                    return jsonify({"error": "Location was not found."}), 404
            cursor.execute(
                "INSERT INTO events (creator_id, location_id, event_name, description, event_date, event_time, ends_at, radius_meters) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING event_id",
                (
                    g.current_user["userId"],
                    location_id,
                    name.strip(),
                    description.strip() if isinstance(description, str) else None,
                    parsed_date,
                    parsed_time,
                    parsed_ends_at,
                    radius,
                ),
            )
            event_id = cursor.fetchone()[0]
            cursor.execute(
                "INSERT INTO eventmembers (event_id, user_id, role, status) VALUES (%s, %s, 'host', 'active')",
                (event_id, g.current_user["userId"]),
            )
            connection.commit()
            return jsonify({"eventId": event_id, "status": "active"}), 201
        except psycopg.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Event creation failed")
            return jsonify({"error": "Event could not be created."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Lists events available to the authenticated user.
    @app.get("/api/events")
    @authenticated
    def list_events():
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            cursor.execute(
                "SELECT e.event_id, e.creator_id, e.location_id, e.event_name, e.description, "
                "e.event_date, e.event_time, e.ends_at, e.radius_meters, e.status, e.created_at, "
                "em.role, em.location_sharing_enabled, l.latitude, l.longitude "
                "FROM events e JOIN eventmembers em ON em.event_id = e.event_id "
                "LEFT JOIN locations l ON l.location_id = e.location_id "
                "WHERE em.user_id = %s AND em.status = 'active' AND e.status = 'active' "
                "ORDER BY e.event_date, e.event_time",
                (g.current_user["userId"],),
            )
            return jsonify({"events": [event_payload(row) for row in cursor.fetchall()]}), 200
        except (psycopg.Error, RuntimeError, ValueError):
            app.logger.exception("Event listing failed")
            return jsonify({"error": "Events are temporarily unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Returns event details after checking the user's membership.
    @app.get("/api/events/<int:event_id>")
    @authenticated
    def get_event(event_id):
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            cursor.execute(
                "SELECT e.event_id, e.creator_id, e.location_id, e.event_name, e.description, "
                "e.event_date, e.event_time, e.ends_at, e.radius_meters, e.status, e.created_at, "
                "em.role, em.location_sharing_enabled, l.latitude, l.longitude "
                "FROM events e JOIN eventmembers em ON em.event_id = e.event_id "
                "LEFT JOIN locations l ON l.location_id = e.location_id "
                "WHERE e.event_id = %s AND em.user_id = %s AND em.status = 'active'",
                (event_id, g.current_user["userId"]),
            )
            row = cursor.fetchone()
            if row is None:
                return jsonify({"error": "Event was not found."}), 404
            return jsonify({"event": event_payload(row)}), 200
        except (psycopg.Error, RuntimeError, ValueError):
            app.logger.exception("Event lookup failed")
            return jsonify({"error": "Event is temporarily unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Records whether the user opted into location sharing for an event.
    @app.put("/api/events/<int:event_id>/location-sharing")
    @authenticated
    def set_location_sharing(event_id):
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        data, error_response = read_json_object()
        if error_response:
            return error_response
        if set(data) != {"enabled"} or type(data.get("enabled")) is not bool:
            return jsonify({"error": "enabled must be a boolean."}), 400

        enabled = data["enabled"]
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            membership = active_event_membership(
                cursor, event_id, g.current_user["userId"], lock=True
            )
            if membership is None:
                return jsonify({"error": "Active event membership was not found."}), 404
            if membership[2] != "active":
                return jsonify({"error": "This event is no longer active."}), 409

            cursor.execute(
                    "UPDATE eventmembers SET location_sharing_enabled = %s, "
                    "location_sharing_started_at = CASE WHEN %s THEN COALESCE(location_sharing_started_at, (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')) ELSE NULL END, "
                    "geofence_outside = CASE WHEN %s THEN geofence_outside ELSE FALSE END "
                "WHERE event_id = %s AND user_id = %s AND status = 'active'",
                (enabled, enabled, enabled, event_id, g.current_user["userId"]),
            )
            if not enabled:
                cursor.execute(
                    "DELETE FROM location_updates WHERE event_id = %s AND user_id = %s",
                    (event_id, g.current_user["userId"]),
                )
            connection.commit()
            return jsonify({"eventId": event_id, "sharingEnabled": enabled}), 200
        except (psycopg.Error, RuntimeError, ValueError):
            if connection is not None:
                connection.rollback()
            app.logger.exception("Location sharing preference update failed")
            return jsonify({"error": "Location sharing could not be updated."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Validates and stores a temporary location update for an opted-in member.
    @app.put("/api/events/<int:event_id>/location")
    @authenticated
    def update_event_location(event_id):
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        data, error_response = read_json_object()
        if error_response:
            return error_response
        allowed = {"latitude", "longitude", "accuracyMeters"}
        if not {"latitude", "longitude"}.issubset(data) or not set(data).issubset(allowed):
            return jsonify({"error": "Provide latitude and longitude, with optional accuracyMeters."}), 400

        latitude = data["latitude"]
        longitude = data["longitude"]
        accuracy = data.get("accuracyMeters")
        if (
            isinstance(latitude, bool)
            or not isinstance(latitude, (int, float))
            or not -90 <= latitude <= 90
        ):
            return jsonify({"error": "latitude must be a number from -90 to 90."}), 400
        if (
            isinstance(longitude, bool)
            or not isinstance(longitude, (int, float))
            or not -180 <= longitude <= 180
        ):
            return jsonify({"error": "longitude must be a number from -180 to 180."}), 400
        if accuracy is not None and (
            isinstance(accuracy, bool)
            or not isinstance(accuracy, (int, float))
            or not 0 <= accuracy <= 99999.99
        ):
            return jsonify({"error": "accuracyMeters must be a number from 0 to 99999.99."}), 400

        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            membership = active_event_membership(
                cursor, event_id, g.current_user["userId"], lock=True
            )
            if membership is None:
                return jsonify({"error": "Active event membership was not found."}), 404
            if membership[2] != "active":
                return jsonify({"error": "This event is no longer active."}), 409
            if not membership[1]:
                return jsonify({"error": "Opt in to location sharing before sending a location."}), 409

            cursor.execute(
                "SELECT e.radius_meters, l.latitude, l.longitude "
                "FROM events e LEFT JOIN locations l ON l.location_id = e.location_id "
                "WHERE e.event_id = %s AND e.status = 'active'",
                (event_id,),
            )
            event_location = cursor.fetchone()
            cursor.execute(
                "SELECT geofence_outside FROM eventmembers "
                "WHERE event_id = %s AND user_id = %s FOR UPDATE",
                (event_id, g.current_user["userId"]),
            )
            state_row = cursor.fetchone()
            was_outside = bool(state_row[0]) if state_row else False

            cursor.execute(
                "INSERT INTO location_updates "
                "(event_id, user_id, latitude, longitude, accuracy_meters, recorded_at) "
                "VALUES (%s, %s, %s, %s, %s, (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')) "
                "ON CONFLICT (event_id, user_id) DO UPDATE SET latitude = EXCLUDED.latitude, "
                "longitude = EXCLUDED.longitude, accuracy_meters = EXCLUDED.accuracy_meters, "
                "recorded_at = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')",
                (
                    event_id,
                    g.current_user["userId"],
                    latitude,
                    longitude,
                    accuracy,
                ),
            )
            # Every active location update also sweeps expired temporary fixes.
            cursor.execute(
                "DELETE FROM location_updates WHERE recorded_at < "
                "(CURRENT_TIMESTAMP AT TIME ZONE 'UTC') - (%s * INTERVAL '1 second')",
                (LOCATION_RETENTION_SECONDS,),
            )
            # Only alert when GPS accuracy makes the boundary classification clear.
            # Ambiguous fixes do not change state, preventing boundary jitter spam.
            if (
                event_location is not None
                and event_location[1] is not None
                and event_location[2] is not None
                and accuracy is not None
            ):
                distance = distance_meters(
                    float(latitude), float(longitude),
                    float(event_location[1]), float(event_location[2]),
                )
                definitely_outside = distance - float(accuracy) > event_location[0]
                definitely_inside = distance + float(accuracy) < event_location[0]
                geofence_status = (
                    "outside" if definitely_outside
                    else "inside" if definitely_inside
                    else "ambiguous"
                )
                if definitely_outside != was_outside and (definitely_outside or definitely_inside):
                    cursor.execute(
                        "UPDATE eventmembers SET geofence_outside = %s "
                        "WHERE event_id = %s AND user_id = %s AND status = 'active'",
                        (definitely_outside, event_id, g.current_user["userId"]),
                    )
                    if definitely_outside:
                        cursor.execute(
                            "INSERT INTO notifications (user_id, event_id, notification_type, message) "
                            "SELECT user_id, %s, 'geofence_exit', %s FROM eventmembers "
                            "WHERE event_id = %s AND status = 'active' AND user_id <> %s",
                            (
                                event_id,
                                f"An event member moved outside the {event_location[0]} meter event boundary.",
                                event_id,
                                g.current_user["userId"],
                            ),
                        )
            connection.commit()
            response_payload = {"eventId": event_id, "status": "updated"}
            if event_location is None or event_location[1] is None or event_location[2] is None:
                response_payload["geofence"] = "unavailable"
            elif accuracy is None:
                response_payload["geofence"] = "unknown_accuracy"
            else:
                response_payload["geofence"] = geofence_status
            return jsonify(response_payload), 200
        except (psycopg.Error, RuntimeError, ValueError):
            if connection is not None:
                connection.rollback()
            app.logger.exception("Event location update failed")
            return jsonify({"error": "Location could not be updated."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Returns recent, permitted location updates for event members.
    @app.get("/api/events/<int:event_id>/locations")
    @authenticated
    def list_event_locations(event_id):
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            membership = active_event_membership(
                cursor, event_id, g.current_user["userId"]
            )
            if membership is None:
                return jsonify({"error": "Active event membership was not found."}), 404
            if membership[2] != "active":
                return jsonify({"error": "This event is no longer active."}), 409

            # Remove old coordinates once they are no longer shown as last-known.
            cursor.execute(
                "DELETE FROM location_updates WHERE event_id = %s AND recorded_at < "
                "(CURRENT_TIMESTAMP AT TIME ZONE 'UTC') - (%s * INTERVAL '1 second')",
                (event_id, LOCATION_RETENTION_SECONDS),
            )

            cursor.execute(
                "SELECT lu.user_id, u.username, lu.latitude, lu.longitude, "
                "lu.accuracy_meters, lu.recorded_at, "
                "lu.recorded_at > (CURRENT_TIMESTAMP AT TIME ZONE 'UTC') - (%s * INTERVAL '1 second') "
                "FROM location_updates lu "
                "JOIN eventmembers em ON em.event_id = lu.event_id AND em.user_id = lu.user_id "
                "JOIN users u ON u.user_id = lu.user_id "
                "JOIN events e ON e.event_id = lu.event_id "
                "WHERE lu.event_id = %s AND em.status = 'active' "
                "AND em.location_sharing_enabled = TRUE AND e.status = 'active' "
                "AND lu.recorded_at >= (CURRENT_TIMESTAMP AT TIME ZONE 'UTC') - (%s * INTERVAL '1 second') "
                "ORDER BY u.username",
                (LOCATION_INACTIVE_AFTER_SECONDS, event_id, LOCATION_RETENTION_SECONDS),
            )
            locations = [
                {
                    "userId": row[0],
                    "username": row[1],
                    "latitude": float(row[2]),
                    "longitude": float(row[3]),
                    "accuracyMeters": float(row[4]) if row[4] is not None else None,
                    "recordedAt": row[5].isoformat(sep=" ") if row[5] else None,
                    "connectionStatus": "active" if row[6] else "inactive",
                }
                for row in cursor.fetchall()
            ]
            return jsonify({"eventId": event_id, "locations": locations}), 200
        except (psycopg.Error, RuntimeError, ValueError):
            app.logger.exception("Event location listing failed")
            return jsonify({"error": "Locations are temporarily unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Creates an invitation for an eligible user to join an event.
    @app.post("/api/events/<int:event_id>/invitations")
    @authenticated
    def invite_to_event(event_id):
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        data, error_response = read_json_object()
        if error_response:
            return error_response
        if set(data) != {"usernameOrEmail"} or not isinstance(data.get("usernameOrEmail"), str):
            return jsonify({"error": "Provide usernameOrEmail."}), 400
        identity = data["usernameOrEmail"].strip()
        if not identity or len(identity) > 254:
            return jsonify({"error": "Provide a valid username or email."}), 400

        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            cursor.execute("SELECT creator_id, status, event_name FROM events WHERE event_id = %s", (event_id,))
            event = cursor.fetchone()
            if event is None:
                return jsonify({"error": "Event was not found."}), 404
            if event[0] != g.current_user["userId"]:
                return jsonify({"error": "Only the event host can invite members."}), 403
            if event[1] != "active":
                return jsonify({"error": "This event is no longer active."}), 409

            cursor.execute(
                "SELECT user_id FROM users WHERE username = %s OR email = %s LIMIT 1",
                (identity, identity),
            )
            invitee = cursor.fetchone()
            if invitee is None:
                return jsonify({"error": "No account matches that username or email."}), 404
            invitee_id = invitee[0]
            if invitee_id == g.current_user["userId"]:
                return jsonify({"error": "You are already the host of this event."}), 409

            cursor.execute(
                "SELECT status FROM eventmembers WHERE event_id = %s AND user_id = %s",
                (event_id, invitee_id),
            )
            member = cursor.fetchone()
            if member is not None and member[0] == "active":
                return jsonify({"error": "That user is already an active event member."}), 409
            cursor.execute(
                "SELECT invitation_id, status FROM event_invitations WHERE event_id = %s AND invited_user_id = %s",
                (event_id, invitee_id),
            )
            existing = cursor.fetchone()
            if existing is not None and existing[1] == "pending":
                return jsonify({"error": "That user already has a pending invitation."}), 409
            cursor.execute(
                "INSERT INTO event_invitations (event_id, invited_user_id, invited_by, status) "
                "VALUES (%s, %s, %s, 'pending') ON CONFLICT (event_id, invited_user_id) DO UPDATE SET "
                "invited_by = EXCLUDED.invited_by, status = 'pending', created_at = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), responded_at = NULL",
                (event_id, invitee_id, g.current_user["userId"]),
            )
            cursor.execute(
                "INSERT INTO notifications (user_id, event_id, notification_type, message) "
                "VALUES (%s, %s, 'event_invitation', %s)",
                (invitee_id, event_id, f"You were invited to {event[2]}"[:255]),
            )
            connection.commit()
            return jsonify({"status": "pending"}), 201
        except psycopg.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Event invitation failed")
            return jsonify({"error": "Invitation could not be sent."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Returns pending event invitations addressed to the current user.
    @app.get("/api/event-invitations")
    @authenticated
    def list_event_invitations():
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            cursor.execute(
                "SELECT i.invitation_id, e.event_id, e.event_name, e.event_date, e.event_time, "
                "u.username, i.created_at FROM event_invitations i "
                "JOIN events e ON e.event_id = i.event_id "
                "JOIN users u ON u.user_id = i.invited_by "
                "WHERE i.invited_user_id = %s AND i.status = 'pending' AND e.status = 'active' "
                "ORDER BY i.created_at DESC",
                (g.current_user["userId"],),
            )
            invitations = [
                {
                    "invitationId": row[0],
                    "eventId": row[1],
                    "eventName": row[2],
                    # Use the same serializer as the event list endpoint.
                    "eventDate": serialize_event_time(row[3]),
                    "eventTime": serialize_event_time(row[4]),
                    "invitedBy": row[5],
                    "createdAt": serialize_event_time(row[6], separator=" "),
                }
                for row in cursor.fetchall()
            ]
            return jsonify({"invitations": invitations}), 200
        except (psycopg.Error, RuntimeError, ValueError):
            app.logger.exception("Invitation listing failed")
            return jsonify({"error": "Invitations are temporarily unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Accepts or declines an invitation and updates event membership.
    @app.post("/api/event-invitations/<int:invitation_id>/respond")
    @authenticated
    def respond_to_invitation(invitation_id):
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        data, error_response = read_json_object()
        if error_response:
            return error_response
        decision = data.get("decision")
        if (
            set(data) != {"decision"}
            or not isinstance(decision, str)
            or decision not in {"accept", "decline"}
        ):
            return jsonify({"error": "decision must be accept or decline."}), 400

        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            cursor.execute(
                "SELECT i.event_id, e.status FROM event_invitations i "
                "JOIN events e ON e.event_id = i.event_id "
                "WHERE i.invitation_id = %s AND i.invited_user_id = %s AND i.status = 'pending'",
                (invitation_id, g.current_user["userId"]),
            )
            invitation = cursor.fetchone()
            if invitation is None:
                return jsonify({"error": "Pending invitation was not found."}), 404
            event_id, event_status = invitation
            if event_status != "active":
                cursor.execute(
                    "UPDATE event_invitations SET status = 'revoked', responded_at = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC') WHERE invitation_id = %s",
                    (invitation_id,),
                )
                connection.commit()
                return jsonify({"error": "This event is no longer active."}), 409
            if data["decision"] == "decline":
                cursor.execute(
                    "UPDATE event_invitations SET status = 'declined', responded_at = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC') WHERE invitation_id = %s",
                    (invitation_id,),
                )
                connection.commit()
                return jsonify({"status": "declined"}), 200

            cursor.execute(
                "INSERT INTO eventmembers (event_id, user_id, role, status) "
                "VALUES (%s, %s, 'member', 'active') ON CONFLICT (event_id, user_id) DO UPDATE SET "
                "role = CASE WHEN eventmembers.status = 'active' THEN eventmembers.role ELSE 'member' END, status = 'active', "
                "joined_at = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), left_at = NULL, "
                "location_sharing_enabled = FALSE, location_sharing_started_at = NULL, "
                "geofence_outside = FALSE",
                (event_id, g.current_user["userId"]),
            )
            cursor.execute(
                "UPDATE event_invitations SET status = 'accepted', responded_at = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC') WHERE invitation_id = %s",
                (invitation_id,),
            )
            connection.commit()
            return jsonify({"status": "accepted", "eventId": event_id}), 200
        except psycopg.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Invitation response failed")
            return jsonify({"error": "Invitation response could not be saved."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Removes the current user from an event and clears related sharing state.
    @app.post("/api/events/<int:event_id>/leave")
    @authenticated
    def leave_event(event_id):
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            cursor.execute(
                "SELECT em.role, e.status FROM eventmembers em "
                "JOIN events e ON e.event_id = em.event_id "
                "WHERE em.event_id = %s AND em.user_id = %s AND em.status = 'active'",
                (event_id, g.current_user["userId"]),
            )
            membership = cursor.fetchone()
            if membership is None:
                return jsonify({"error": "Active event membership was not found."}), 404
            if membership[0] == "host":
                return jsonify({"error": "The host must end the event instead of leaving it."}), 409
            if membership[1] != "active":
                return jsonify({"error": "This event is no longer active."}), 409
            cursor.execute(
                "UPDATE eventmembers SET status = 'left', left_at = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), "
                "location_sharing_enabled = FALSE, location_sharing_started_at = NULL, "
                "geofence_outside = FALSE "
                "WHERE event_id = %s AND user_id = %s",
                (event_id, g.current_user["userId"]),
            )
            cursor.execute(
                "DELETE FROM location_updates WHERE event_id = %s AND user_id = %s",
                (event_id, g.current_user["userId"]),
            )
            connection.commit()
            return jsonify({"status": "left", "eventId": event_id}), 200
        except psycopg.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Leaving event failed")
            return jsonify({"error": "Could not leave the event."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Ends an event and cleans up its active membership and location data.
    @app.post("/api/events/<int:event_id>/end")
    @authenticated
    def end_event(event_id):
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            cursor.execute("SELECT creator_id, status FROM events WHERE event_id = %s", (event_id,))
            event = cursor.fetchone()
            if event is None:
                return jsonify({"error": "Event was not found."}), 404
            if event[0] != g.current_user["userId"]:
                return jsonify({"error": "Only the event host can end it."}), 403
            if event[1] != "active":
                return jsonify({"error": "This event is already closed."}), 409
            cursor.execute(
                "UPDATE eventmembers SET status = 'left', left_at = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), "
                "location_sharing_enabled = FALSE, location_sharing_started_at = NULL, "
                "geofence_outside = FALSE "
                "WHERE event_id = %s AND status = 'active'",
                (event_id,),
            )
            cursor.execute("DELETE FROM location_updates WHERE event_id = %s", (event_id,))
            cursor.execute(
                "UPDATE event_invitations SET status = 'revoked', responded_at = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC') "
                "WHERE event_id = %s AND status = 'pending'",
                (event_id,),
            )
            cursor.execute("UPDATE events SET status = 'ended' WHERE event_id = %s", (event_id,))
            connection.commit()
            return jsonify({"status": "ended", "eventId": event_id}), 200
        except psycopg.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Ending event failed")
            return jsonify({"error": "Could not end the event."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Allows an event host to delete the event and dependent records.
    @app.delete("/api/events/<int:event_id>")
    @authenticated
    def delete_event(event_id):
        """Soft-delete a party: hide it, close membership, and clear live locations."""
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            cursor.execute(
                "SELECT creator_id, status FROM events WHERE event_id = %s FOR UPDATE",
                (event_id,),
            )
            event = cursor.fetchone()
            if event is None:
                return jsonify({"error": "Party was not found."}), 404
            if event[0] != g.current_user["userId"]:
                return jsonify({"error": "Only the party host can delete it."}), 403
            if event[1] != "active":
                return jsonify({"error": "This party is already closed."}), 409

            cursor.execute(
                "UPDATE eventmembers SET status = 'left', left_at = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'), "
                "location_sharing_enabled = FALSE, location_sharing_started_at = NULL, "
                "geofence_outside = FALSE WHERE event_id = %s AND status = 'active'",
                (event_id,),
            )
            cursor.execute("DELETE FROM location_updates WHERE event_id = %s", (event_id,))
            cursor.execute(
                "UPDATE event_invitations SET status = 'revoked', responded_at = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC') "
                "WHERE event_id = %s AND status = 'pending'",
                (event_id,),
            )
            cursor.execute(
                "DELETE FROM notifications WHERE event_id = %s AND notification_type = 'event_invitation'",
                (event_id,),
            )
            cursor.execute("UPDATE events SET status = 'cancelled' WHERE event_id = %s", (event_id,))
            connection.commit()
            return jsonify({"status": "cancelled", "eventId": event_id}), 200
        except psycopg.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Deleting party failed")
            return jsonify({"error": "Could not delete the party."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Returns the current user's profile and preferences.
    @app.get("/api/profile")
    @authenticated
    def get_profile():
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            cursor.execute(
                "SELECT u.fname, u.lname, u.email, u.username, u.phase, "
                "COALESCE(p.push_notifications_enabled, TRUE), COALESCE(p.appearance, 'system') "
                "FROM users u LEFT JOIN user_preferences p ON p.user_id = u.user_id "
                "WHERE u.user_id = %s",
                (g.current_user["userId"],),
            )
            row = cursor.fetchone()
            if row is None:
                return jsonify({"error": "Profile was not found."}), 404
            return jsonify({
                "profile": {
                    "firstName": row[0], "lastName": row[1], "email": row[2],
                    "username": row[3], "phase": row[4],
                    "pushNotificationsEnabled": bool(row[5]), "appearance": row[6],
                }
            }), 200
        except (psycopg.Error, RuntimeError, ValueError):
            app.logger.exception("Profile retrieval failed")
            return jsonify({"error": "Profile is temporarily unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Validates and updates allowed profile fields and preferences.
    @app.put("/api/profile")
    @authenticated
    def update_profile():
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        data, error_response = read_json_object()
        if error_response:
            return error_response
        allowed = {"firstName", "lastName", "pushNotificationsEnabled", "appearance"}
        if not data or not set(data).issubset(allowed):
            return jsonify({"error": "Provide one or more supported profile fields."}), 400
        errors = []
        for field in ("firstName", "lastName"):
            if field in data and (
                not isinstance(data[field], str) or not data[field].strip() or len(data[field].strip()) > 50
            ):
                errors.append(f"{field} must contain 1 to 50 characters.")
        if "pushNotificationsEnabled" in data and not isinstance(data["pushNotificationsEnabled"], bool):
            errors.append("pushNotificationsEnabled must be a boolean.")
        if "appearance" in data and (
            not isinstance(data["appearance"], str)
            or data["appearance"] not in {"system", "automatic", "light", "dark"}
        ):
            errors.append("appearance must be system, automatic, light, or dark.")
        if errors:
            return jsonify({"errors": errors}), 400

        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            fields = [(field, "fname" if field == "firstName" else "lname")
                      for field in ("firstName", "lastName") if field in data]
            if fields:
                assignments = ", ".join(f"{column} = %s" for _, column in fields)
                values = [data[field].strip() for field, _ in fields]
                cursor.execute(
                    f"UPDATE users SET {assignments} WHERE user_id = %s",
                    (*values, g.current_user["userId"]),
                )
            preference_fields = [key for key in ("pushNotificationsEnabled", "appearance") if key in data]
            if preference_fields:
                cursor.execute(
                    "SELECT push_notifications_enabled, appearance FROM user_preferences WHERE user_id = %s",
                    (g.current_user["userId"],),
                )
                old = cursor.fetchone()
                push_enabled = data.get("pushNotificationsEnabled", bool(old[0]) if old else True)
                appearance = data.get("appearance", old[1] if old else "system")
                cursor.execute(
                    "INSERT INTO user_preferences (user_id, push_notifications_enabled, appearance) "
                    "VALUES (%s, %s, %s) ON CONFLICT (user_id) DO UPDATE SET "
                    "push_notifications_enabled = EXCLUDED.push_notifications_enabled, "
                    "appearance = EXCLUDED.appearance, updated_at = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')",
                    (g.current_user["userId"], push_enabled, appearance),
                )
            connection.commit()
            return jsonify({"status": "updated"}), 200
        except psycopg.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Profile update failed")
            return jsonify({"error": "Profile could not be updated."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Lists accepted friendships and pending friend requests for the user.
    @app.get("/api/friends")
    @authenticated
    def list_friends():
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            user_id = g.current_user["userId"]
            cursor.execute(
                "SELECT f.friendship_id, u.user_id, u.username, f.status, "
                "CASE WHEN f.user_id = %s THEN 'outgoing' ELSE 'incoming' END "
                "FROM friends f JOIN users u ON u.user_id = CASE WHEN f.user_id = %s THEN f.friend_id ELSE f.user_id END "
                "WHERE (f.user_id = %s OR f.friend_id = %s) AND f.status IN ('pending', 'accepted') "
                "ORDER BY f.created_at DESC",
                (user_id, user_id, user_id, user_id),
            )
            rows = cursor.fetchall()
            return jsonify({"friends": [
                {"friendshipId": row[0], "userId": row[1], "username": row[2],
                 "status": row[3], "direction": row[4]}
                for row in rows
            ]}), 200
        except (psycopg.Error, RuntimeError, ValueError):
            app.logger.exception("Friend listing failed")
            return jsonify({"error": "Friends are temporarily unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Creates a friendship request while preventing invalid or duplicate requests.
    @app.post("/api/friends")
    @authenticated
    def request_friendship():
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        data, error_response = read_json_object()
        if error_response:
            return error_response
        identity = data.get("identity")
        if set(data) != {"identity"} or not isinstance(identity, str) or not identity.strip() or len(identity.strip()) > 254:
            return jsonify({"error": "Provide a username or email as identity."}), 400
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            cursor.execute(
                "SELECT user_id FROM users WHERE username = %s OR email = %s LIMIT 1",
                (identity.strip(), identity.strip()),
            )
            target = cursor.fetchone()
            if target is None:
                return jsonify({"error": "No account matches that username or email."}), 404
            sender_id, friend_id = g.current_user["userId"], target[0]
            if sender_id == friend_id:
                return jsonify({"error": "You cannot send a friend request to yourself."}), 409
            cursor.execute(
                "SELECT friendship_id, user_id, status FROM friends WHERE "
                "(user_id = %s AND friend_id = %s) OR (user_id = %s AND friend_id = %s) FOR UPDATE",
                (sender_id, friend_id, friend_id, sender_id),
            )
            existing = cursor.fetchone()
            if existing is not None:
                if existing[2] == "pending" and existing[1] == friend_id:
                    return jsonify({"status": "incoming_pending", "friendshipId": existing[0]}), 200
                return jsonify({"error": "A friendship or request already exists."}), 409
            cursor.execute(
                "INSERT INTO friends (user_id, friend_id, status) VALUES (%s, %s, 'pending') RETURNING friendship_id",
                (sender_id, friend_id),
            )
            friendship_id = cursor.fetchone()[0]
            connection.commit()
            return jsonify({"status": "pending", "friendshipId": friendship_id}), 201
        except psycopg.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Friend request failed")
            return jsonify({"error": "Friend request could not be sent."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Accepts or declines an incoming friendship request.
    @app.post("/api/friends/<int:friendship_id>/respond")
    @authenticated
    def respond_to_friendship(friendship_id):
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        data, error_response = read_json_object()
        if error_response:
            return error_response
        if set(data) != {"decision"} or not isinstance(data.get("decision"), str) or data["decision"] not in {"accept", "decline"}:
            return jsonify({"error": "decision must be accept or decline."}), 400
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            cursor.execute(
                "SELECT friendship_id FROM friends WHERE friendship_id = %s AND friend_id = %s AND status = 'pending' FOR UPDATE",
                (friendship_id, g.current_user["userId"]),
            )
            if cursor.fetchone() is None:
                return jsonify({"error": "Incoming friend request was not found."}), 404
            if data["decision"] == "accept":
                cursor.execute("UPDATE friends SET status = 'accepted' WHERE friendship_id = %s", (friendship_id,))
            else:
                cursor.execute("DELETE FROM friends WHERE friendship_id = %s", (friendship_id,))
            connection.commit()
            return jsonify({"status": "accepted" if data["decision"] == "accept" else "declined"}), 200
        except psycopg.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Friend request response failed")
            return jsonify({"error": "Friend request could not be updated."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Removes a friendship relationship owned by the current user.
    @app.delete("/api/friends/<int:friendship_id>")
    @authenticated
    def remove_friendship(friendship_id):
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            cursor.execute(
                "DELETE FROM friends WHERE friendship_id = %s AND (user_id = %s OR friend_id = %s)",
                (friendship_id, g.current_user["userId"], g.current_user["userId"]),
            )
            if cursor.rowcount == 0:
                return jsonify({"error": "Friendship was not found."}), 404
            connection.commit()
            return jsonify({"status": "removed"}), 200
        except psycopg.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Friend removal failed")
            return jsonify({"error": "Friendship could not be removed."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Returns messages for an event when the user is an active member.
    @app.get("/api/events/<int:event_id>/messages")
    @authenticated
    def list_messages(event_id):
        raw_limit = request.args.get("limit", "50")
        if not raw_limit.isdigit() or not 1 <= int(raw_limit) <= 100:
            return jsonify({"error": "limit must be an integer from 1 to 100."}), 400
        before_id = request.args.get("beforeId")
        if before_id is not None and (not before_id.isdigit() or int(before_id) < 1):
            return jsonify({"error": "beforeId must be a positive integer."}), 400
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            membership = active_event_membership(cursor, event_id, g.current_user["userId"])
            if membership is None:
                return jsonify({"error": "Active event membership was not found."}), 404
            if membership[2] != "active":
                return jsonify({"error": "This event is no longer active."}), 409
            query = (
                "SELECT m.message_id, u.username, m.message_text, m.created_at "
                "FROM messages m JOIN users u ON u.user_id = m.sender_id "
                "WHERE m.event_id = %s"
            )
            params = [event_id]
            if before_id is not None:
                query += " AND m.message_id < %s"
                params.append(int(before_id))
            query += " ORDER BY m.message_id DESC LIMIT %s"
            params.append(int(raw_limit))
            cursor.execute(query, tuple(params))
            messages = [
                {"messageId": row[0], "sender": row[1], "text": row[2],
                 "createdAt": row[3].isoformat(sep=" ") if row[3] else None}
                for row in cursor.fetchall()
            ]
            return jsonify({"messages": messages}), 200
        except (psycopg.Error, RuntimeError, ValueError):
            app.logger.exception("Message listing failed")
            return jsonify({"error": "Messages are temporarily unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Creates an event message after validating the sender's membership and text.
    @app.post("/api/events/<int:event_id>/messages")
    @authenticated
    def create_message(event_id):
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        data, error_response = read_json_object()
        if error_response:
            return error_response
        message_text = data.get("text")
        if set(data) != {"text"} or not isinstance(message_text, str) or not message_text.strip() or len(message_text.strip()) > 2000:
            return jsonify({"error": "text must contain 1 to 2000 characters."}), 400
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            membership = active_event_membership(cursor, event_id, g.current_user["userId"], lock=True)
            if membership is None:
                return jsonify({"error": "Active event membership was not found."}), 404
            if membership[2] != "active":
                return jsonify({"error": "This event is no longer active."}), 409
            cursor.execute(
                "INSERT INTO messages (event_id, sender_id, message_text) VALUES (%s, %s, %s) RETURNING message_id",
                (event_id, g.current_user["userId"], message_text.strip()),
            )
            message_id = cursor.fetchone()[0]
            connection.commit()
            return jsonify({"messageId": message_id, "status": "sent"}), 201
        except psycopg.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Message creation failed")
            return jsonify({"error": "Message could not be sent."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Returns polls and vote totals for an event.
    @app.get("/api/events/<int:event_id>/polls")
    @authenticated
    def list_polls(event_id):
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            membership = active_event_membership(cursor, event_id, g.current_user["userId"])
            if membership is None:
                return jsonify({"error": "Active event membership was not found."}), 404
            if membership[2] != "active":
                return jsonify({"error": "This event is no longer active."}), 409
            cursor.execute(
                "SELECT poll_id, created_by, question, created_at, closes_at, "
                "(closes_at IS NULL OR closes_at > (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')) "
                "FROM polls WHERE event_id = %s ORDER BY poll_id DESC LIMIT 100",
                (event_id,),
            )
            polls = []
            for poll in cursor.fetchall():
                cursor.execute(
                    "SELECT o.option_id, o.option_text, COUNT(v.user_id), "
                    "SUM(CASE WHEN v.user_id = %s THEN 1 ELSE 0 END) "
                    "FROM poll_options o LEFT JOIN poll_votes v "
                    "ON v.poll_id = o.poll_id AND v.option_id = o.option_id "
                    "WHERE o.poll_id = %s GROUP BY o.option_id, o.option_text ORDER BY o.option_id",
                    (g.current_user["userId"], poll[0]),
                )
                options = cursor.fetchall()
                my_vote = next((option[0] for option in options if option[3]), None)
                polls.append({
                    "pollId": poll[0], "createdBy": poll[1], "question": poll[2],
                    "createdAt": poll[3].isoformat(sep=" ") if poll[3] else None,
                    "closesAt": poll[4].isoformat(sep=" ") if poll[4] else None,
                    "isOpen": bool(poll[5]), "myVoteOptionId": my_vote,
                    "options": [{"optionId": option[0], "text": option[1], "votes": option[2]} for option in options],
                })
            return jsonify({"polls": polls}), 200
        except (psycopg.Error, RuntimeError, ValueError):
            app.logger.exception("Poll listing failed")
            return jsonify({"error": "Polls are temporarily unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Creates an event poll with its validated answer options.
    @app.post("/api/events/<int:event_id>/polls")
    @authenticated
    def create_poll(event_id):
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        data, error_response = read_json_object()
        if error_response:
            return error_response
        question, options = data.get("question"), data.get("options")
        if set(data) - {"question", "options", "closesAt"} or not isinstance(question, str) or not question.strip() or len(question.strip()) > 500:
            return jsonify({"error": "Provide a question of 1 to 500 characters and 2 to 10 options."}), 400
        if not isinstance(options, list) or not 2 <= len(options) <= 10 or any(
            not isinstance(option, str) or not option.strip() or len(option.strip()) > 255 for option in options
        ):
            return jsonify({"error": "Polls require 2 to 10 nonempty options of 255 characters or fewer."}), 400
        if len({option.strip().casefold() for option in options}) != len(options):
            return jsonify({"error": "Poll options must be unique."}), 400
        closes_at = data.get("closesAt")
        if closes_at is not None:
            try:
                if not isinstance(closes_at, str):
                    raise ValueError
                parsed_close = datetime.fromisoformat(closes_at.replace("Z", "+00:00"))
                if parsed_close.tzinfo is None:
                    parsed_close = parsed_close.replace(tzinfo=timezone.utc)
                closes_at = parsed_close.astimezone(timezone.utc).replace(tzinfo=None)
                if closes_at <= datetime.now(timezone.utc).replace(tzinfo=None):
                    raise ValueError
            except ValueError:
                return jsonify({"error": "closesAt must be a future ISO 8601 date-time."}), 400
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            membership = active_event_membership(cursor, event_id, g.current_user["userId"], lock=True)
            if membership is None:
                return jsonify({"error": "Active event membership was not found."}), 404
            if membership[2] != "active":
                return jsonify({"error": "This event is no longer active."}), 409
            cursor.execute(
                "INSERT INTO polls (event_id, created_by, question, closes_at) VALUES (%s, %s, %s, %s) RETURNING poll_id",
                (event_id, g.current_user["userId"], question.strip(), closes_at),
            )
            poll_id = cursor.fetchone()[0]
            for option in options:
                cursor.execute("INSERT INTO poll_options (poll_id, option_text) VALUES (%s, %s)", (poll_id, option.strip()))
            connection.commit()
            return jsonify({"pollId": poll_id, "status": "created"}), 201
        except psycopg.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Poll creation failed")
            return jsonify({"error": "Poll could not be created."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Records the current member's vote while enforcing the poll rules.
    @app.post("/api/events/<int:event_id>/polls/<int:poll_id>/vote")
    @authenticated
    def vote_in_poll(event_id, poll_id):
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        data, error_response = read_json_object()
        if error_response:
            return error_response
        option_id = data.get("optionId")
        if set(data) != {"optionId"} or isinstance(option_id, bool) or not isinstance(option_id, int) or option_id < 1:
            return jsonify({"error": "optionId must be a positive integer."}), 400
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            membership = active_event_membership(cursor, event_id, g.current_user["userId"], lock=True)
            if membership is None:
                return jsonify({"error": "Active event membership was not found."}), 404
            if membership[2] != "active":
                return jsonify({"error": "This event is no longer active."}), 409
            cursor.execute(
                "SELECT closes_at, (closes_at IS NULL OR closes_at > (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')) "
                "FROM polls WHERE poll_id = %s AND event_id = %s FOR UPDATE",
                (poll_id, event_id),
            )
            poll = cursor.fetchone()
            if poll is None:
                return jsonify({"error": "Poll was not found."}), 404
            if not poll[1]:
                return jsonify({"error": "This poll is closed."}), 409
            cursor.execute("SELECT option_id FROM poll_options WHERE poll_id = %s AND option_id = %s", (poll_id, option_id))
            if cursor.fetchone() is None:
                return jsonify({"error": "That option does not belong to this poll."}), 400
            cursor.execute(
                "INSERT INTO poll_votes (poll_id, option_id, user_id) VALUES (%s, %s, %s) "
                "ON CONFLICT (poll_id, user_id) DO UPDATE SET "
                "option_id = EXCLUDED.option_id, voted_at = (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')",
                (poll_id, option_id, g.current_user["userId"]),
            )
            connection.commit()
            return jsonify({"status": "voted", "optionId": option_id}), 200
        except psycopg.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Poll vote failed")
            return jsonify({"error": "Vote could not be saved."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    # Creates an SOS alert and notifies active members of the event.
    @app.post("/api/events/<int:event_id>/sos")
    @authenticated
    def send_event_sos(event_id):
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        data, error_response = read_json_object()
        if error_response:
            return error_response
        if data:
            return jsonify({"error": "SOS requests do not accept extra data."}), 400
        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            membership = active_event_membership(cursor, event_id, g.current_user["userId"], lock=True)
            if membership is None:
                return jsonify({"error": "Active event membership was not found."}), 404
            if membership[2] != "active":
                return jsonify({"error": "This event is no longer active."}), 409
            cursor.execute(
                "SELECT sos_alert_id FROM sos_alerts WHERE event_id = %s AND sender_id = %s "
                "AND created_at > (CURRENT_TIMESTAMP AT TIME ZONE 'UTC') - INTERVAL '60 seconds' LIMIT 1 FOR UPDATE",
                (event_id, g.current_user["userId"]),
            )
            if cursor.fetchone() is not None:
                return jsonify({"error": "An SOS was already sent recently. Try again in a minute."}), 429
            cursor.execute(
                "INSERT INTO sos_alerts (event_id, sender_id, created_at) VALUES (%s, %s, (CURRENT_TIMESTAMP AT TIME ZONE 'UTC'))",
                (event_id, g.current_user["userId"]),
            )
            cursor.execute(
                "INSERT INTO notifications (user_id, event_id, notification_type, message) "
                "SELECT em.user_id, %s, 'event_sos', %s "
                "FROM eventmembers em WHERE em.event_id = %s AND em.status = 'active' AND em.user_id <> %s",
                (
                    event_id,
                    f"{g.current_user['username']} requested help in your event."[:255],
                    event_id,
                    g.current_user["userId"],
                ),
            )
            recipient_count = cursor.rowcount
            connection.commit()
            return jsonify({"status": "sent", "recipientCount": recipient_count}), 201
        except psycopg.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Event SOS failed")
            return jsonify({"error": "SOS alert could not be sent."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    return app


app = create_app()
