"""Two-account regression tests for event invitations, access, and deletion."""
# Checks event creation, invitations, membership, geocoding, and deletion behavior.

import sys
import types
import unittest
from datetime import date, datetime, timedelta
from unittest.mock import patch

from postgres_stub import *  # noqa: F403

from backend.app import create_app, digest_token  # noqa: E402


class LifecycleCursor:
    def __init__(self, database):
        self.database = database
        self.one = None
        self.rows = []
        self.lastrowid = 0

    def execute(self, query, params=()):
        sql = " ".join(query.split()).lower()
        self.database.executed_statements.append((query, params))
        self.one, self.rows = None, []
        self.lastrowid = 0

        if "from user_sessions s join users u" in sql:
            user_id = self.database.sessions.get(params[0])
            if user_id is not None:
                self.one = (
                    digest_token(self.database.csrf[user_id]), user_id,
                    "Test", f"Member {user_id}", f"user{user_id}@example.test", f"user{user_id}",
                )
        elif sql.startswith("select creator_id, status, event_name from events"):
            if params == (self.database.event_id,):
                self.one = (self.database.creator_id, self.database.event_status, self.database.event_name)
        elif sql.startswith("insert into locations"):
            self.database.created_location = params
            self.one = (88,)
        elif sql.startswith("insert into events"):
            self.database.created_event = params
            self.one = (8,)
        elif sql.startswith("insert into eventmembers"):
            self.database.created_members.append(params)
            role = "host" if "'host'" in sql else "member"
            self.database.members[params[1]] = (role, "active", False)
        elif sql.startswith("select creator_id, status from events"):
            if params == (self.database.event_id,):
                self.one = (self.database.creator_id, self.database.event_status)
        elif sql.startswith("select user_id from users where username = %s or email = %s"):
            if params == ("invitee", "invitee"):
                self.one = (2,)
        elif sql.startswith("select status from eventmembers"):
            membership = self.database.members.get(params[1])
            if membership:
                self.one = (membership[1],)
        elif sql.startswith("select invitation_id, status from event_invitations"):
            invitation = self.database.invitation
            if invitation and (params[0], params[1]) == (invitation["event_id"], invitation["invited_user_id"]):
                self.one = (invitation["id"], invitation["status"])
        elif sql.startswith("insert into event_invitations"):
            self.database.invitation = {
                "id": 45, "event_id": params[0], "invited_user_id": params[1],
                "invited_by": params[2], "status": "pending",
            }
        elif sql.startswith("insert into notifications (user_id, event_id, notification_type, message)"):
            self.database.notifications.append({
                "user_id": params[0], "event_id": params[1], "type": "event_invitation"
            })
        elif sql.startswith("select i.invitation_id, e.event_id, e.event_name"):
            invitation = self.database.invitation
            if (
                invitation
                and invitation["invited_user_id"] == params[0]
                and invitation["status"] == "pending"
                and self.database.event_status == "active"
            ):
                self.rows = [(
                    invitation["id"], self.database.event_id, self.database.event_name,
                    date(2026, 12, 3), timedelta(hours=18), f"user{invitation['invited_by']}",
                    datetime(2026, 11, 25, 18, 0),
                )]
        elif sql.startswith("select i.event_id, e.status from event_invitations"):
            invitation = self.database.invitation
            if (
                invitation and invitation["id"] == params[0]
                and invitation["invited_user_id"] == params[1]
                and invitation["status"] == "pending"
            ):
                self.one = (invitation["event_id"], self.database.event_status)
        elif sql.startswith("update event_invitations set status = 'accepted'"):
            if self.database.invitation and self.database.invitation["id"] == params[0]:
                self.database.invitation["status"] = "accepted"
        elif sql.startswith("select e.event_id, e.creator_id, e.location_id, e.event_name"):
            user_id = params[0]
            membership = self.database.members.get(user_id)
            if membership and membership[1] == "active" and self.database.event_status == "active":
                self.rows = [(
                    self.database.event_id, self.database.creator_id, None, self.database.event_name,
                    "Two-account test party", date(2026, 12, 3), timedelta(hours=18), None,
                    350, "active", datetime(2026, 11, 25, 17, 0), membership[0], membership[2],
                    34.3668, -89.5192,
                )]
        elif sql.startswith("select em.role, em.location_sharing_enabled, e.status"):
            membership = self.database.members.get(params[1])
            if membership and membership[1] == "active":
                self.one = (membership[0], membership[2], self.database.event_status)
        elif sql.startswith("update event_invitations set status = 'revoked'"):
            if self.database.invitation and self.database.invitation["status"] == "pending":
                self.database.invitation["status"] = "revoked"
        elif sql.startswith("select creator_id, status from events where event_id = %s for update"):
            self.one = (self.database.creator_id, self.database.event_status)
        elif sql.startswith("update eventmembers set status = 'left'"):
            self.database.members = {
                user_id: (role, "left", False)
                for user_id, (role, _status, _sharing) in self.database.members.items()
            }
        elif sql.startswith("delete from location_updates"):
            self.database.locations_cleared = True
        elif sql.startswith("delete from notifications where event_id"):
            self.database.notifications = [
                item for item in self.database.notifications
                if not (item["event_id"] == params[0] and item["type"] == "event_invitation")
            ]
        elif sql.startswith("update events set status = 'cancelled'"):
            self.database.event_status = "cancelled"
        else:
            raise AssertionError(f"Unexpected SQL in lifecycle test: {query}")

    def fetchone(self):
        return self.one

    def fetchall(self):
        return list(self.rows)

    def close(self):
        pass


class LifecycleConnection:
    def __init__(self, database):
        self.database = database

    def cursor(self):
        return LifecycleCursor(self.database)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


class LifecycleDatabase:
    def __init__(self):
        self.event_id = 7
        self.creator_id = 1
        self.event_name = "Two-account test party"
        self.event_status = "active"
        self.members = {1: ("host", "active", False)}
        self.invitation = None
        self.notifications = []
        self.locations_cleared = False
        self.created_location = None
        self.created_event = None
        self.created_members = []
        self.executed_statements = []
        self.csrf = {1: "host-csrf", 2: "invitee-csrf", 3: "outsider-csrf"}
        self.sessions = {
            digest_token("host-session"): 1,
            digest_token("invitee-session"): 2,
            digest_token("outsider-session"): 3,
        }

    def connect(self):
        return LifecycleConnection(self)


class EventLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.database = LifecycleDatabase()
        self.database_patch = patch("backend.app.connect_db", self.database.connect)
        self.database_patch.start()
        self.addCleanup(self.database_patch.stop)

    def client_for(self, user_id):
        client = create_app().test_client()
        names = {1: "host-session", 2: "invitee-session", 3: "outsider-session"}
        client.set_cookie("cybertrak_session", names[user_id])
        return client

    def csrf_for(self, user_id):
        return {"X-CSRF-Token": self.database.csrf[user_id]}

    def test_venue_geocoding_requires_authentication_and_valid_csrf(self):
        unauthenticated = create_app().test_client().post(
            "/api/geocode", json={"address": "Oxford, MS"}, headers=self.csrf_for(1)
        )
        self.assertEqual(unauthenticated.status_code, 401)

        client = self.client_for(1)
        invalid_csrf = client.post("/api/geocode", json={"address": "Oxford, MS"})
        self.assertEqual(invalid_csrf.status_code, 403)

    def test_venue_geocoding_returns_provider_coordinates(self):
        with patch("backend.app.geocode_address", return_value={"latitude": 34.3, "longitude": -89.5}) as lookup:
            response = self.client_for(1).post(
                "/api/geocode", json={"address": "Oxford, MS"}, headers=self.csrf_for(1)
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"latitude": 34.3, "longitude": -89.5})
        lookup.assert_called_once_with("Oxford, MS")

    def test_invitation_is_visible_and_accepted_by_the_invited_account(self):
        host = self.client_for(1)
        invitee = self.client_for(2)

        sent = host.post(
            "/api/events/7/invitations",
            json={"usernameOrEmail": "invitee"},
            headers=self.csrf_for(1),
        )
        self.assertEqual(sent.status_code, 201)
        self.assertEqual(host.get("/api/event-invitations").get_json()["invitations"], [])

        pending = invitee.get("/api/event-invitations")
        self.assertEqual(pending.status_code, 200)
        invitation = pending.get_json()["invitations"][0]
        self.assertEqual(invitation["eventTime"], "18:00:00")
        self.assertEqual(invitation["eventDate"], "2026-12-03")

        accepted = invitee.post(
            f"/api/event-invitations/{invitation['invitationId']}/respond",
            json={"decision": "accept"},
            headers=self.csrf_for(2),
        )
        self.assertEqual(accepted.status_code, 200)
        self.assertEqual(invitee.get("/api/events").get_json()["events"][0]["eventId"], 7)

        outsider = self.client_for(3)
        self.assertEqual(outsider.get("/api/events").get_json()["events"], [])
        self.assertEqual(outsider.get("/api/events/7/locations").status_code, 404)

    def test_event_list_returns_venue_coordinates_with_saved_radius(self):
        response = self.client_for(1).get("/api/events")

        self.assertEqual(response.status_code, 200)
        event = response.get_json()["events"][0]
        self.assertEqual(event["radiusMeters"], 350)
        self.assertEqual(event["venueLatitude"], 34.3668)
        self.assertEqual(event["venueLongitude"], -89.5192)

    def test_only_host_can_delete_party_and_deletion_cleans_up_for_members(self):
        self.database.members[2] = ("member", "active", True)
        self.database.invitation = {
            "id": 45, "event_id": 7, "invited_user_id": 2, "invited_by": 1, "status": "pending"
        }
        self.database.notifications = [{"event_id": 7, "type": "event_invitation"}]

        invitee = self.client_for(2)
        denied = invitee.delete("/api/events/7", headers=self.csrf_for(2))
        self.assertEqual(denied.status_code, 403)
        self.assertEqual(self.database.event_status, "active")

        host = self.client_for(1)
        deleted = host.delete("/api/events/7", headers=self.csrf_for(1))
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.database.event_status, "cancelled")
        self.assertTrue(self.database.locations_cleared)
        self.assertTrue(all(member[1] == "left" for member in self.database.members.values()))
        self.assertEqual(self.database.invitation["status"], "revoked")
        self.assertEqual(self.database.notifications, [])
        self.assertEqual(invitee.get("/api/events").get_json()["events"], [])

    def test_party_delete_requires_csrf(self):
        response = self.client_for(1).delete("/api/events/7")
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.database.event_status, "active")

    def test_event_creation_saves_venue_radius_and_utc_end_time(self):
        response = self.client_for(1).post(
            "/api/events",
            json={
                "eventName": "Map test",
                "eventDate": "2026-12-03",
                "eventTime": "18:00",
                "endsAt": "2026-12-04T00:00:00Z",
                "radiusMeters": 350,
                "location": {
                    "name": "Campus center",
                    "address": "123 College Ave",
                    "latitude": 34.3668,
                    "longitude": -89.5192,
                },
            },
            headers=self.csrf_for(1),
        )

        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.database.created_location, (
            "Campus center", "123 College Ave", 34.3668, -89.5192
        ))
        self.assertEqual(self.database.created_event[1], 88)
        self.assertEqual(self.database.created_event[6].isoformat(), "2026-12-04T00:00:00")
        self.assertEqual(self.database.created_event[7], 350)
        self.assertEqual(self.database.created_members, [(8, 1)])

    def test_event_creation_binds_sql_like_names_as_data(self):
        event_name = "Meetup'); DROP TABLE users; --"
        response = self.client_for(1).post(
            "/api/events",
            json={
                "eventName": event_name,
                "eventDate": "2026-12-03",
                "eventTime": "18:00",
            },
            headers=self.csrf_for(1),
        )

        self.assertEqual(response.status_code, 201)
        event_insert = next(
            (query, params)
            for query, params in self.database.executed_statements
            if query.lstrip().lower().startswith("insert into events")
        )
        query, parameters = event_insert
        self.assertIn("%s", query)
        self.assertIn(event_name, parameters)
        self.assertNotIn(event_name, query)
        self.assertEqual(self.database.created_event[2], event_name)

    def test_event_creation_geocodes_address_when_coordinates_are_not_provided(self):
        with patch("backend.app.geocode_address", return_value={
            "latitude": 34.3668,
            "longitude": -89.5192,
        }) as geocode:
            response = self.client_for(1).post(
                "/api/events",
                json={
                    "eventName": "Address venue test",
                    "eventDate": "2026-12-03",
                    "eventTime": "18:00",
                    "radiusMeters": 250,
                    "location": {
                        "name": "Campus center",
                        "address": "University, Oxford, MS",
                    },
                },
                headers=self.csrf_for(1),
            )

        self.assertEqual(response.status_code, 201)
        geocode.assert_called_once_with("University, Oxford, MS")
        self.assertEqual(self.database.created_location, (
            "Campus center", "University, Oxford, MS", 34.3668, -89.5192
        ))

    def test_event_creation_rejects_partial_or_invalid_venue(self):
        response = self.client_for(1).post(
            "/api/events",
            json={
                "eventName": "Map test",
                "eventDate": "2026-12-03",
                "eventTime": "18:00",
                "location": {"name": "Campus center", "latitude": 91, "longitude": -89},
            },
            headers=self.csrf_for(1),
        )
        self.assertEqual(response.status_code, 400)
        self.assertIsNone(self.database.created_location)


if __name__ == "__main__":
    unittest.main()
