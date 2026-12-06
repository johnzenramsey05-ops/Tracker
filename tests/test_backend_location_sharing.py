"""Focused API tests for per-event location consent and access control."""
# Checks location consent, retention, access control, map data, and geofence alerts.

import sys
import types
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch


from postgres_stub import *  # noqa: F403

from backend.app import create_app, digest_token  # noqa: E402


class MemoryCursor:
    def __init__(self, database):
        self.database = database
        self.one = None
        self.rows = []
        self.selected_notification = None

    def execute(self, query, params=()):
        normalized = " ".join(query.split()).lower()
        self.one = None
        self.rows = []

        if "from user_sessions s join users u" in normalized:
            self.one = (
                digest_token(self.database.csrf_token),
                self.database.user_id,
                "Alex",
                "Jones",
                "alex@example.com",
                "alexjones",
            )
        elif "select em.role, em.location_sharing_enabled, e.status" in normalized:
            if (
                params == (self.database.event_id, self.database.user_id)
                and self.database.member_status == "active"
            ):
                self.one = (
                    self.database.role,
                    self.database.sharing_enabled,
                    self.database.event_status,
                )
        elif "select em.role, e.status" in normalized:
            if self.database.member_status == "active":
                self.one = (self.database.role, self.database.event_status)
        elif normalized.startswith("select e.radius_meters, l.latitude, l.longitude"):
            self.one = (100, 40.0, -105.0)
        elif normalized.startswith("select geofence_outside from eventmembers"):
            self.one = (self.database.geofence_outside,)
        elif normalized.startswith("update eventmembers set geofence_outside"):
            self.database.geofence_outside = bool(params[0])
        elif normalized.startswith("insert into notifications (user_id, event_id, notification_type, message) select"):
            self.database.geofence_notifications += 1
        elif normalized.startswith("select notification_id, event_id, notification_type"):
            self.database.notification_priority_query = (
                "order by case when notification_type = 'event_sos' then 0 else 1 end"
                in normalized
            )
            user_id = params[0]
            unread_only = "and is_read = false" in normalized
            matches = [
                item for item in self.database.notifications
                if item["user_id"] == user_id and (not unread_only or not item["is_read"])
            ]
            matches.sort(
                key=lambda item: (
                    item["type"] == "event_sos",
                    item["created_at"],
                    item["id"],
                ),
                reverse=True,
            )
            self.rows = [
                (item["id"], item["event_id"], item["type"], item["message"], item["is_read"], item["created_at"])
                for item in matches[:params[-1]]
            ]
        elif normalized.startswith("select notification_id from notifications"):
            notification_id, user_id = params
            self.selected_notification = next(
                (item for item in self.database.notifications
                 if item["id"] == notification_id and item["user_id"] == user_id),
                None,
            )
            self.one = (notification_id,) if self.selected_notification else None
        elif normalized.startswith("update notifications set is_read = true"):
            notification_id, user_id = params
            for item in self.database.notifications:
                if item["id"] == notification_id and item["user_id"] == user_id:
                    item["is_read"] = True
        elif normalized.startswith("select creator_id, status from events"):
            if params == (self.database.event_id,):
                self.one = (self.database.creator_id, self.database.event_status)
        elif normalized.startswith("select lu.user_id"):
            if params[1] == self.database.event_id and self.database.sharing_enabled:
                if self.database.current_location is not None:
                    location = self.database.current_location
                    age_seconds = (datetime.now(timezone.utc).replace(tzinfo=None) - location["recordedAt"]).total_seconds()
                    self.rows = [(
                        self.database.user_id,
                        "alexjones",
                        location["latitude"],
                        location["longitude"],
                        location["accuracyMeters"],
                        location["recordedAt"],
                        age_seconds < params[0],
                    )]
        elif normalized.startswith("delete from location_updates"):
            if "recorded_at <" in normalized:
                location = self.database.current_location
                if location is not None and location.get("recordedAt") is not None:
                    age_seconds = (
                        datetime.now(timezone.utc).replace(tzinfo=None) - location["recordedAt"]
                    ).total_seconds()
                    if age_seconds > 300 and (not params or params[0] == self.database.event_id):
                        self.database.current_location = None
                return
            event_id = params[0]
            if "where user_id = %s" in normalized:
                self.database.current_location = None
                return
            if len(params) == 2:
                if event_id == self.database.event_id and params[1] == self.database.user_id:
                    self.database.current_location = None
            elif event_id == self.database.event_id:
                self.database.current_location = None
        elif normalized.startswith("update eventmembers set location_sharing_enabled = false"):
            self.database.sharing_enabled = False
        elif normalized.startswith("update eventmembers set location_sharing_enabled"):
            self.database.sharing_enabled = bool(params[0])
        elif normalized.startswith("delete from user_sessions"):
            pass
        elif normalized.startswith("insert into location_updates"):
            event_id, user_id, latitude, longitude, accuracy = params
            if event_id == self.database.event_id and user_id == self.database.user_id:
                self.database.current_location = {
                    "latitude": float(latitude),
                    "longitude": float(longitude),
                    "accuracyMeters": float(accuracy) if accuracy is not None else None,
                    "recordedAt": datetime.now(timezone.utc).replace(tzinfo=None),
                }
        elif normalized.startswith("update eventmembers set status = 'left'"):
            self.database.member_status = "left"
            self.database.sharing_enabled = False
        elif normalized.startswith("update event_invitations set status = 'revoked'"):
            pass
        elif normalized.startswith("update events set status = 'ended'"):
            self.database.event_status = "ended"
        else:
            raise AssertionError(f"Unexpected SQL in location API test: {query}")

    def fetchone(self):
        return self.one

    def fetchall(self):
        return list(self.rows)

    def close(self):
        pass


class MemoryConnection:
    def __init__(self, database):
        self.database = database

    def cursor(self):
        return MemoryCursor(self.database)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


class MemoryDatabase:
    def __init__(self):
        self.user_id = 1
        self.event_id = 7
        self.creator_id = self.user_id
        self.role = "member"
        self.member_status = "active"
        self.event_status = "active"
        self.sharing_enabled = False
        self.geofence_outside = False
        self.geofence_notifications = 0
        self.current_location = None
        self.notification_priority_query = False
        self.csrf_token = "test-csrf-token"
        self.notifications = [
            {
                "id": 31,
                "user_id": self.user_id,
                "event_id": self.event_id,
                "type": "event_invitation",
                "message": "You were invited to Game night",
                "is_read": False,
                "created_at": datetime(2026, 11, 23, 12, 0),
            },
            {
                "id": 32,
                "user_id": 2,
                "event_id": self.event_id,
                "type": "private",
                "message": "Another user's notification",
                "is_read": False,
                "created_at": datetime(2026, 11, 23, 12, 1),
            },
        ]

    def connect(self):
        return MemoryConnection(self)


class LocationSharingAPITests(unittest.TestCase):
    def setUp(self):
        self.database = MemoryDatabase()
        self.app = create_app().test_client()
        self.app.set_cookie("cybertrak_session", "test-session-token")
        self.csrf_headers = {"X-CSRF-Token": self.database.csrf_token}
        self.connection_patch = patch("backend.app.connect_db", self.database.connect)
        self.connection_patch.start()
        self.addCleanup(self.connection_patch.stop)

    def test_location_sharing_requires_authentication_and_csrf(self):
        self.app.delete_cookie("cybertrak_session")
        response = self.app.put(
            "/api/events/7/location-sharing", json={"enabled": True}
        )
        self.assertEqual(response.status_code, 401)

        self.app.set_cookie("cybertrak_session", "test-session-token")
        response = self.app.put(
            "/api/events/7/location-sharing", json={"enabled": True}
        )
        self.assertEqual(response.status_code, 403)

    def test_logout_stops_location_sharing_and_deletes_temporary_position(self):
        self.database.sharing_enabled = True
        self.database.current_location = {"latitude": 34.2, "longitude": -89.5}
        response = self.app.post("/api/auth/logout", headers=self.csrf_headers)
        self.assertEqual(response.status_code, 204)
        self.assertFalse(self.database.sharing_enabled)
        self.assertIsNone(self.database.current_location)

    def test_member_can_opt_in_update_and_read_latest_location(self):
        response = self.app.put(
            "/api/events/7/location-sharing",
            json={"enabled": True},
            headers=self.csrf_headers,
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(self.database.sharing_enabled)

        response = self.app.put(
            "/api/events/7/location",
            json={"latitude": 40.015, "longitude": -105.27, "accuracyMeters": 8.5},
            headers=self.csrf_headers,
        )
        self.assertEqual(response.status_code, 200)

        response = self.app.get("/api/events/7/locations")
        self.assertEqual(response.status_code, 200)
        location = response.get_json()["locations"][0]
        self.assertEqual(location["userId"], 1)
        self.assertEqual(location["latitude"], 40.015)
        self.assertEqual(location["longitude"], -105.27)
        self.assertEqual(location["accuracyMeters"], 8.5)
        self.assertEqual(location["connectionStatus"], "active")
        self.assertTrue(self.database.geofence_outside)
        self.assertEqual(self.database.geofence_notifications, 1)

    def test_stale_location_is_reported_inactive_while_within_retention_window(self):
        self.database.sharing_enabled = True
        self.database.current_location = {
            "latitude": 40.015,
            "longitude": -105.27,
            "accuracyMeters": 12,
            "recordedAt": datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=90),
        }

        response = self.app.get("/api/events/7/locations")
        self.assertEqual(response.status_code, 200)
        location = response.get_json()["locations"][0]
        self.assertEqual(location["connectionStatus"], "inactive")
        self.assertEqual(location["latitude"], 40.015)

    def test_location_connection_status_changes_at_45_second_threshold(self):
        self.database.sharing_enabled = True
        for age_seconds, expected_status in ((44, "active"), (46, "inactive")):
            with self.subTest(age_seconds=age_seconds):
                self.database.current_location = {
                    "latitude": 40.0,
                    "longitude": -105.0,
                    "accuracyMeters": 5,
                    "recordedAt": datetime.now(timezone.utc).replace(tzinfo=None)
                    - timedelta(seconds=age_seconds),
                }
                response = self.app.get("/api/events/7/locations")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.get_json()["locations"][0]["connectionStatus"],
                    expected_status,
                )

    def test_expired_location_is_deleted_from_database_when_locations_are_read(self):
        self.database.sharing_enabled = True
        self.database.current_location = {
            "latitude": 40.015,
            "longitude": -105.27,
            "accuracyMeters": 12,
            "recordedAt": datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=305),
        }

        response = self.app.get("/api/events/7/locations")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["locations"], [])
        self.assertIsNone(self.database.current_location)

    def test_location_cannot_be_updated_without_opt_in_or_for_another_user(self):
        response = self.app.put(
            "/api/events/7/location",
            json={"latitude": 40, "longitude": -105},
            headers=self.csrf_headers,
        )
        self.assertEqual(response.status_code, 409)

        self.database.sharing_enabled = True
        response = self.app.put(
            "/api/events/7/location",
            json={"userId": 2, "latitude": 40, "longitude": -105},
            headers=self.csrf_headers,
        )
        self.assertEqual(response.status_code, 400)
        self.assertIsNone(self.database.current_location)

    def test_invalid_coordinates_are_rejected(self):
        self.database.sharing_enabled = True
        for payload in (
            {"latitude": 91, "longitude": 0},
            {"latitude": 0, "longitude": 181},
            {"latitude": True, "longitude": 0},
            {"latitude": 0, "longitude": 0, "accuracyMeters": -1},
        ):
            with self.subTest(payload=payload):
                response = self.app.put(
                    "/api/events/7/location",
                    json=payload,
                    headers=self.csrf_headers,
                )
                self.assertEqual(response.status_code, 400)

    def test_geofence_alerts_only_on_clear_exit_and_reentry_resets_state(self):
        self.database.sharing_enabled = True
        headers = self.csrf_headers

        response = self.app.put(
            "/api/events/7/location",
            json={"latitude": 40.001, "longitude": -105, "accuracyMeters": 20},
            headers=headers,
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.database.geofence_outside)
        self.assertEqual(self.database.geofence_notifications, 0)

        outside_fix = {"latitude": 40.002, "longitude": -105, "accuracyMeters": 8}
        for _ in range(2):
            response = self.app.put("/api/events/7/location", json=outside_fix, headers=headers)
            self.assertEqual(response.status_code, 200)
        self.assertTrue(self.database.geofence_outside)
        self.assertEqual(self.database.geofence_notifications, 1)

        response = self.app.put(
            "/api/events/7/location",
            json={"latitude": 40.0001, "longitude": -105, "accuracyMeters": 8},
            headers=headers,
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.database.geofence_outside)

        response = self.app.put("/api/events/7/location", json=outside_fix, headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.database.geofence_notifications, 2)

    def test_inside_boundary_uncertainty_and_missing_accuracy_do_not_false_alert(self):
        self.database.sharing_enabled = True
        headers = self.csrf_headers

        inside = self.app.put(
            "/api/events/7/location",
            json={"latitude": 40.0002, "longitude": -105, "accuracyMeters": 5},
            headers=headers,
        )
        self.assertEqual(inside.status_code, 200)
        self.assertEqual(inside.get_json()["geofence"], "inside")
        self.assertFalse(self.database.geofence_outside)
        self.assertEqual(self.database.geofence_notifications, 0)

        boundary_overlap = self.app.put(
            "/api/events/7/location",
            json={"latitude": 40.0009, "longitude": -105, "accuracyMeters": 5},
            headers=headers,
        )
        self.assertEqual(boundary_overlap.status_code, 200)
        self.assertEqual(boundary_overlap.get_json()["geofence"], "ambiguous")
        self.assertFalse(self.database.geofence_outside)
        self.assertEqual(self.database.geofence_notifications, 0)

        missing_accuracy = self.app.put(
            "/api/events/7/location",
            json={"latitude": 40.002, "longitude": -105},
            headers=headers,
        )
        self.assertEqual(missing_accuracy.status_code, 200)
        self.assertEqual(missing_accuracy.get_json()["geofence"], "unknown_accuracy")
        self.assertFalse(self.database.geofence_outside)
        self.assertEqual(self.database.geofence_notifications, 0)

    def test_opt_out_deletes_current_location(self):
        self.database.sharing_enabled = True
        self.database.current_location = {
            "latitude": 40.0,
            "longitude": -105.0,
            "accuracyMeters": None,
            "recordedAt": datetime.now(timezone.utc).replace(tzinfo=None),
        }
        response = self.app.put(
            "/api/events/7/location-sharing",
            json={"enabled": False},
            headers=self.csrf_headers,
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.database.sharing_enabled)
        self.assertIsNone(self.database.current_location)

    def test_nonmember_cannot_read_or_change_locations(self):
        self.database.member_status = "left"
        self.database.sharing_enabled = True
        self.database.current_location = {"latitude": 40, "longitude": -105}
        for method, path, kwargs in (
            (self.app.get, "/api/events/7/locations", {}),
            (self.app.put, "/api/events/7/location-sharing", {
                "json": {"enabled": False}, "headers": self.csrf_headers
            }),
            (self.app.put, "/api/events/7/location", {
                "json": {"latitude": 0, "longitude": 0}, "headers": self.csrf_headers
            }),
        ):
            with self.subTest(path=path):
                self.assertEqual(method(path, **kwargs).status_code, 404)

    def test_leaving_or_ending_event_clears_location_and_consent(self):
        self.database.role = "member"
        self.database.sharing_enabled = True
        self.database.current_location = {"latitude": 40, "longitude": -105}
        response = self.app.post(
            "/api/events/7/leave", headers=self.csrf_headers
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.database.member_status, "left")
        self.assertFalse(self.database.sharing_enabled)
        self.assertIsNone(self.database.current_location)

        self.database.role = "host"
        self.database.member_status = "active"
        self.database.event_status = "active"
        self.database.creator_id = self.database.user_id
        self.database.sharing_enabled = True
        self.database.current_location = {"latitude": 40, "longitude": -105}
        response = self.app.post(
            "/api/events/7/end", headers=self.csrf_headers
        )
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.database.sharing_enabled)
        self.assertIsNone(self.database.current_location)
        self.assertEqual(self.database.event_status, "ended")

    def test_notifications_are_scoped_to_user_and_can_be_marked_read(self):
        response = self.app.get("/api/notifications?unreadOnly=true&limit=10")
        self.assertEqual(response.status_code, 200)
        items = response.get_json()["notifications"]
        self.assertEqual([item["notificationId"] for item in items], [31])
        self.assertEqual(items[0]["type"], "event_invitation")
        self.assertFalse(items[0]["isRead"])

        response = self.app.put(
            "/api/notifications/31/read", json={}, headers=self.csrf_headers
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(self.database.notifications[0]["is_read"])

        response = self.app.put(
            "/api/notifications/32/read", json={}, headers=self.csrf_headers
        )
        self.assertEqual(response.status_code, 404)

    def test_sos_notifications_are_returned_ahead_of_routine_notifications(self):
        self.database.notifications.append({
            "id": 33,
            "user_id": 1,
            "event_id": 7,
            "type": "event_sos",
            "message": "Alice requested help in your event.",
            "is_read": False,
            "created_at": datetime(2026, 11, 22, 11, 0),
        })

        response = self.app.get("/api/notifications?limit=10")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["notifications"][0]["type"], "event_sos")
        self.assertTrue(self.database.notification_priority_query)

    def test_notification_query_and_mutation_inputs_are_validated(self):
        for query in ("?limit=0", "?limit=101", "?limit=abc", "?unreadOnly=yes"):
            with self.subTest(query=query):
                self.assertEqual(self.app.get("/api/notifications" + query).status_code, 400)
        response = self.app.put(
            "/api/notifications/31/read", json={"isRead": False}, headers=self.csrf_headers
        )
        self.assertEqual(response.status_code, 400)
        response = self.app.put("/api/notifications/31/read", json={})
        self.assertEqual(response.status_code, 403)


if __name__ == "__main__":
    unittest.main()
