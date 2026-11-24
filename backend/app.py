"""CyberTrak API. Run from the repository root with: flask --app backend.app run"""

import hashlib
import hmac
import json
import logging
import os
import secrets
from datetime import datetime, time, timedelta, timezone
from functools import wraps
from pathlib import Path

import mariadb
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from flask import Flask, abort, g, jsonify, make_response, request, send_from_directory

from backend.database.connection import connect_db
from backend.validation import validate_registration

MAX_REQUEST_BYTES = 16 * 1024
SESSION_COOKIE = "cybertrak_session"
CSRF_COOKIE = "cybertrak_csrf"
FRONTEND_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_FILES = frozenset({
    "2FactorAuthentication.html",
    "AboutUs.html",
    "ChangePassword.html",
    "CreateAccount.html",
    "DisplayName.html",
    "ForgotPassword.html",
    "HelpSupport.html",
    "HomePage.html",
    "JavaScript.js",
    "LocationPermissions.html",
    "LoginPage.html",
    "ManageConsent.html",
    "ManagePersonalData.html",
    "PrivacyPolicy.html",
    "Profile.html",
    "TermsConditions.html",
    "style.css",
    "style1.css",
    "validation.js",
})


class DuplicateJSONKey(ValueError):
    pass


def reject_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise DuplicateJSONKey("Duplicate JSON key")
        result[key] = value
    return result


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


def digest_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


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

    def authenticated(view):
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
                    "WHERE s.session_token_hash = ? AND s.expires_at > UTC_TIMESTAMP()",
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
            except (mariadb.Error, RuntimeError, ValueError):
                app.logger.exception("Session authentication failed")
                return jsonify({"error": "Authentication service is unavailable."}), 503
            finally:
                if cursor is not None:
                    cursor.close()
                if connection is not None:
                    connection.close()

            return view(*args, **kwargs)
        return wrapped

    def csrf_valid():
        supplied = request.headers.get("X-CSRF-Token", "")
        return bool(supplied) and hmac.compare_digest(
            digest_token(supplied), g.csrf_token_hash
        )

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

    @app.get("/")
    def frontend_home():
        return send_from_directory(FRONTEND_ROOT, "LoginPage.html")

    @app.get("/<path:filename>")
    def frontend_file(filename):
        if filename not in FRONTEND_FILES:
            abort(404)
        return send_from_directory(FRONTEND_ROOT, filename)

    @app.get("/api/health")
    def health():
        return jsonify({"status": "ok"}), 200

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
        except (mariadb.Error, RuntimeError, ValueError):
            # Keep credentials and server details out of the HTTP response.
            app.logger.exception("MariaDB health check failed")
            return jsonify({"status": "error", "database": "unavailable"}), 503
        finally:
            if connection is not None:
                connection.close()

    @app.errorhandler(413)
    def request_too_large(_error):
        return jsonify({"error": "Request body is too large."}), 413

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
                "VALUES (?, ?, ?, ?, ?)",
                (
                    values["fname"],
                    values["lname"],
                    values["email"],
                    values["username"],
                    password_hash,
                ),
            )
            user_id = cursor.lastrowid
            connection.commit()
            return jsonify({"userId": user_id, "username": values["username"]}), 201
        except mariadb.IntegrityError as error:
            if connection is not None:
                connection.rollback()
            if getattr(error, "errno", None) == 1062:
                return jsonify({"error": "Email or username is already registered."}), 409
            app.logger.exception("MariaDB rejected a registration insert")
            return jsonify({"error": "Registration could not be completed."}), 500
        except (mariadb.Error, RuntimeError, ValueError):
            if connection is not None:
                connection.rollback()
            app.logger.exception("MariaDB registration failed")
            return jsonify({"error": "Registration service is unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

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
            cursor.execute(
                "SELECT user_id, fname, lname, email, username, password_hash "
                "FROM users WHERE username = ? OR email = ? LIMIT 1",
                (identity.strip(), identity.strip()),
            )
            user = cursor.fetchone()
            try:
                valid_password = user is not None and password_hasher.verify(user[5], password)
            except (VerifyMismatchError, VerificationError, InvalidHashError):
                valid_password = False
            if not valid_password:
                return jsonify({"error": "Invalid username/email or password."}), 401

            session_token = secrets.token_urlsafe(32)
            csrf_token = secrets.token_urlsafe(32)
            expires_at = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=session_ttl_hours)
            cursor.execute("DELETE FROM user_sessions WHERE expires_at <= UTC_TIMESTAMP()")
            cursor.execute(
                "INSERT INTO user_sessions (user_id, session_token_hash, csrf_token_hash, expires_at) "
                "VALUES (?, ?, ?, ?)",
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
        except (mariadb.Error, RuntimeError, ValueError):
            if connection is not None:
                connection.rollback()
            app.logger.exception("Login failed")
            return jsonify({"error": "Authentication service is unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    @app.get("/api/auth/me")
    @authenticated
    def current_user():
        return jsonify({"user": g.current_user, "csrfToken": request.cookies.get(CSRF_COOKIE, "")}), 200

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
                "DELETE FROM user_sessions WHERE session_token_hash = ?",
                (g.session_token_hash,),
            )
            connection.commit()
        except (mariadb.Error, RuntimeError, ValueError):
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

    def event_payload(row):
        return {
            "eventId": row[0],
            "creatorId": row[1],
            "locationId": row[2],
            "eventName": row[3],
            "description": row[4],
            "eventDate": row[5].isoformat() if row[5] else None,
            "eventTime": row[6].isoformat() if row[6] else None,
            "endsAt": row[7].isoformat(sep=" ") if row[7] else None,
            "radiusMeters": row[8],
            "status": row[9],
            "createdAt": row[10].isoformat(sep=" ") if row[10] else None,
            "role": row[11] if len(row) > 11 else None,
        }

    @app.post("/api/events")
    @authenticated
    def create_event():
        if not csrf_valid():
            return jsonify({"error": "Invalid CSRF token."}), 403
        data, error_response = read_json_object()
        if error_response:
            return error_response

        allowed = {"eventName", "description", "eventDate", "eventTime", "endsAt", "radiusMeters", "locationId"}
        required = {"eventName", "eventDate", "eventTime"}
        if not required.issubset(data) or not set(data).issubset(allowed):
            return jsonify({"error": "Provide eventName, eventDate, and eventTime; optional fields are description, endsAt, radiusMeters, and locationId."}), 400

        name = data["eventName"]
        description = data.get("description")
        event_date = data["eventDate"]
        event_time = data["eventTime"]
        ends_at = data.get("endsAt")
        radius = data.get("radiusMeters", 100)
        location_id = data.get("locationId")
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
        if errors:
            return jsonify({"errors": errors}), 400

        connection = None
        cursor = None
        try:
            connection = connect_db()
            cursor = connection.cursor()
            if location_id is not None:
                cursor.execute("SELECT location_id FROM locations WHERE location_id = ?", (location_id,))
                if cursor.fetchone() is None:
                    return jsonify({"error": "Location was not found."}), 404
            cursor.execute(
                "INSERT INTO events (creator_id, location_id, event_name, description, event_date, event_time, ends_at, radius_meters) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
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
            event_id = cursor.lastrowid
            cursor.execute(
                "INSERT INTO eventmembers (event_id, user_id, role, status) VALUES (?, ?, 'host', 'active')",
                (event_id, g.current_user["userId"]),
            )
            connection.commit()
            return jsonify({"eventId": event_id, "status": "active"}), 201
        except mariadb.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Event creation failed")
            return jsonify({"error": "Event could not be created."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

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
                "e.event_date, e.event_time, e.ends_at, e.radius_meters, e.status, e.created_at, em.role "
                "FROM events e JOIN eventmembers em ON em.event_id = e.event_id "
                "WHERE em.user_id = ? AND em.status = 'active' AND e.status = 'active' "
                "ORDER BY e.event_date, e.event_time",
                (g.current_user["userId"],),
            )
            return jsonify({"events": [event_payload(row) for row in cursor.fetchall()]}), 200
        except (mariadb.Error, RuntimeError, ValueError):
            app.logger.exception("Event listing failed")
            return jsonify({"error": "Events are temporarily unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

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
                "e.event_date, e.event_time, e.ends_at, e.radius_meters, e.status, e.created_at, em.role "
                "FROM events e JOIN eventmembers em ON em.event_id = e.event_id "
                "WHERE e.event_id = ? AND em.user_id = ? AND em.status = 'active'",
                (event_id, g.current_user["userId"]),
            )
            row = cursor.fetchone()
            if row is None:
                return jsonify({"error": "Event was not found."}), 404
            return jsonify({"event": event_payload(row)}), 200
        except (mariadb.Error, RuntimeError, ValueError):
            app.logger.exception("Event lookup failed")
            return jsonify({"error": "Event is temporarily unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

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
            cursor.execute("SELECT creator_id, status, event_name FROM events WHERE event_id = ?", (event_id,))
            event = cursor.fetchone()
            if event is None:
                return jsonify({"error": "Event was not found."}), 404
            if event[0] != g.current_user["userId"]:
                return jsonify({"error": "Only the event host can invite members."}), 403
            if event[1] != "active":
                return jsonify({"error": "This event is no longer active."}), 409

            cursor.execute(
                "SELECT user_id FROM users WHERE username = ? OR email = ? LIMIT 1",
                (identity, identity),
            )
            invitee = cursor.fetchone()
            if invitee is None:
                return jsonify({"error": "No account matches that username or email."}), 404
            invitee_id = invitee[0]
            if invitee_id == g.current_user["userId"]:
                return jsonify({"error": "You are already the host of this event."}), 409

            cursor.execute(
                "SELECT status FROM eventmembers WHERE event_id = ? AND user_id = ?",
                (event_id, invitee_id),
            )
            member = cursor.fetchone()
            if member is not None and member[0] == "active":
                return jsonify({"error": "That user is already an active event member."}), 409
            cursor.execute(
                "SELECT invitation_id, status FROM event_invitations WHERE event_id = ? AND invited_user_id = ?",
                (event_id, invitee_id),
            )
            existing = cursor.fetchone()
            if existing is not None and existing[1] == "pending":
                return jsonify({"error": "That user already has a pending invitation."}), 409
            cursor.execute(
                "INSERT INTO event_invitations (event_id, invited_user_id, invited_by, status) "
                "VALUES (?, ?, ?, 'pending') ON DUPLICATE KEY UPDATE "
                "invited_by = VALUES(invited_by), status = 'pending', created_at = UTC_TIMESTAMP(), responded_at = NULL",
                (event_id, invitee_id, g.current_user["userId"]),
            )
            cursor.execute(
                "INSERT INTO notifications (user_id, event_id, notification_type, message) "
                "VALUES (?, ?, 'event_invitation', ?)",
                (invitee_id, event_id, f"You were invited to {event[2]}"[:255]),
            )
            connection.commit()
            return jsonify({"status": "pending"}), 201
        except mariadb.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Event invitation failed")
            return jsonify({"error": "Invitation could not be sent."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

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
                "WHERE i.invited_user_id = ? AND i.status = 'pending' AND e.status = 'active' "
                "ORDER BY i.created_at DESC",
                (g.current_user["userId"],),
            )
            invitations = [
                {
                    "invitationId": row[0],
                    "eventId": row[1],
                    "eventName": row[2],
                    "eventDate": row[3].isoformat(),
                    "eventTime": row[4].isoformat(),
                    "invitedBy": row[5],
                    "createdAt": row[6].isoformat(sep=" "),
                }
                for row in cursor.fetchall()
            ]
            return jsonify({"invitations": invitations}), 200
        except (mariadb.Error, RuntimeError, ValueError):
            app.logger.exception("Invitation listing failed")
            return jsonify({"error": "Invitations are temporarily unavailable."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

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
                "WHERE i.invitation_id = ? AND i.invited_user_id = ? AND i.status = 'pending'",
                (invitation_id, g.current_user["userId"]),
            )
            invitation = cursor.fetchone()
            if invitation is None:
                return jsonify({"error": "Pending invitation was not found."}), 404
            event_id, event_status = invitation
            if event_status != "active":
                cursor.execute(
                    "UPDATE event_invitations SET status = 'revoked', responded_at = UTC_TIMESTAMP() WHERE invitation_id = ?",
                    (invitation_id,),
                )
                connection.commit()
                return jsonify({"error": "This event is no longer active."}), 409
            if data["decision"] == "decline":
                cursor.execute(
                    "UPDATE event_invitations SET status = 'declined', responded_at = UTC_TIMESTAMP() WHERE invitation_id = ?",
                    (invitation_id,),
                )
                connection.commit()
                return jsonify({"status": "declined"}), 200

            cursor.execute(
                "INSERT INTO eventmembers (event_id, user_id, role, status) "
                "VALUES (?, ?, 'member', 'active') ON DUPLICATE KEY UPDATE "
                "role = IF(status = 'active', role, 'member'), status = 'active', joined_at = UTC_TIMESTAMP(), left_at = NULL",
                (event_id, g.current_user["userId"]),
            )
            cursor.execute(
                "UPDATE event_invitations SET status = 'accepted', responded_at = UTC_TIMESTAMP() WHERE invitation_id = ?",
                (invitation_id,),
            )
            connection.commit()
            return jsonify({"status": "accepted", "eventId": event_id}), 200
        except mariadb.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Invitation response failed")
            return jsonify({"error": "Invitation response could not be saved."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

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
                "WHERE em.event_id = ? AND em.user_id = ? AND em.status = 'active'",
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
                "DELETE FROM location_updates WHERE event_id = ? AND user_id = ?",
                (event_id, g.current_user["userId"]),
            )
            cursor.execute(
                "UPDATE eventmembers SET status = 'left', left_at = UTC_TIMESTAMP() "
                "WHERE event_id = ? AND user_id = ?",
                (event_id, g.current_user["userId"]),
            )
            connection.commit()
            return jsonify({"status": "left", "eventId": event_id}), 200
        except mariadb.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Leaving event failed")
            return jsonify({"error": "Could not leave the event."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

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
            cursor.execute("SELECT creator_id, status FROM events WHERE event_id = ?", (event_id,))
            event = cursor.fetchone()
            if event is None:
                return jsonify({"error": "Event was not found."}), 404
            if event[0] != g.current_user["userId"]:
                return jsonify({"error": "Only the event host can end it."}), 403
            if event[1] != "active":
                return jsonify({"error": "This event is already closed."}), 409
            cursor.execute("DELETE FROM location_updates WHERE event_id = ?", (event_id,))
            cursor.execute(
                "UPDATE eventmembers SET status = 'left', left_at = UTC_TIMESTAMP() "
                "WHERE event_id = ? AND status = 'active'",
                (event_id,),
            )
            cursor.execute(
                "UPDATE event_invitations SET status = 'revoked', responded_at = UTC_TIMESTAMP() "
                "WHERE event_id = ? AND status = 'pending'",
                (event_id,),
            )
            cursor.execute("UPDATE events SET status = 'ended' WHERE event_id = ?", (event_id,))
            connection.commit()
            return jsonify({"status": "ended", "eventId": event_id}), 200
        except mariadb.Error:
            if connection is not None:
                connection.rollback()
            app.logger.exception("Ending event failed")
            return jsonify({"error": "Could not end the event."}), 503
        finally:
            if cursor is not None:
                cursor.close()
            if connection is not None:
                connection.close()

    return app


app = create_app()
