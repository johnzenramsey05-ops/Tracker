"""Mock-database API coverage for the event and social backend features."""

import sys
import types
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

try:
    import mariadb  # noqa: F401
except ImportError:
    mariadb_stub = sys.modules.get("mariadb") or types.ModuleType("mariadb")
    mariadb_stub.Error = getattr(mariadb_stub, "Error", type("MariaDBError", (Exception,), {}))
    mariadb_stub.IntegrityError = getattr(mariadb_stub, "IntegrityError", type("MariaDBIntegrityError", (mariadb_stub.Error,), {}))
    mariadb_stub.connect = getattr(mariadb_stub, "connect", lambda **_kwargs: None)
    sys.modules["mariadb"] = mariadb_stub
try:
    import sshtunnel  # noqa: F401
except ImportError:
    sshtunnel_stub = sys.modules.get("sshtunnel") or types.ModuleType("sshtunnel")
    sshtunnel_stub.SSHTunnelForwarder = getattr(sshtunnel_stub, "SSHTunnelForwarder", object)
    sys.modules["sshtunnel"] = sshtunnel_stub

from backend.app import create_app, digest_token  # noqa: E402


class FeatureCursor:
    def __init__(self, db):
        self.db = db
        self.one = None
        self.rows = []
        self.lastrowid = None
        self.rowcount = 0

    def execute(self, query, params=()):
        sql = " ".join(query.split()).lower()
        self.one, self.rows, self.rowcount = None, [], 0
        if "from user_sessions s join users u" in sql:
            self.one = (digest_token(self.db.csrf), self.db.user_id, "A", "User", "a@example.com", "alice")
        elif sql.startswith("select em.role, em.location_sharing_enabled, e.status"):
            self.one = ("member", False, self.db.event_status) if self.db.member_active else None
        elif sql.startswith("select user_id from users where username"):
            self.one = (2,) if params == ("bob", "bob") else None
        elif sql.startswith("select friendship_id, user_id, status from friends"):
            self.one = None
        elif sql.startswith("insert into friends"):
            self.lastrowid = 50
            self.db.friendships.append((50, params[0], params[1], "pending"))
        elif sql.startswith("select friendship_id from friends where friendship_id"):
            self.one = (params[0],) if self.db.incoming_request and params[0] == 8 and params[1] == 1 else None
        elif sql.startswith("update friends set status = 'accepted'"):
            self.db.incoming_accepted = True
        elif sql.startswith("insert into messages"):
            self.lastrowid = len(self.db.messages) + 1
            self.db.messages.append((self.lastrowid, "alice", params[2], datetime.now(timezone.utc).replace(tzinfo=None)))
        elif sql.startswith("select m.message_id, u.username, m.message_text"):
            self.rows = list(reversed(self.db.messages[-params[-1]:]))
        elif sql.startswith("insert into polls"):
            self.lastrowid = 20
            self.db.polls[20] = {"event_id": params[0], "question": params[2], "closes_at": params[3], "options": []}
        elif sql.startswith("insert into poll_options"):
            self.db.polls[params[0]]["options"].append((len(self.db.polls[params[0]]["options"]) + 1, params[1]))
        elif sql.startswith("select closes_at,"):
            poll = self.db.polls.get(params[0])
            self.one = (poll["closes_at"], True) if poll and poll["event_id"] == params[1] else None
        elif sql.startswith("select option_id from poll_options"):
            poll = self.db.polls.get(params[0])
            self.one = (params[1],) if poll and any(opt[0] == params[1] for opt in poll["options"]) else None
        elif sql.startswith("insert into poll_votes"):
            self.db.votes[(params[0], params[2])] = params[1]
        elif sql.startswith("select poll_id, created_by, question, created_at, closes_at"):
            self.rows = [(pid, 1, poll["question"], datetime.now(timezone.utc).replace(tzinfo=None), poll["closes_at"], True)
                         for pid, poll in self.db.polls.items() if poll["event_id"] == params[0]]
        elif sql.startswith("select o.option_id, o.option_text, count(v.user_id)"):
            user_id, poll_id = params
            poll = self.db.polls[poll_id]
            self.rows = [(oid, label, sum(1 for (p, _u), choice in self.db.votes.items() if p == poll_id and choice == oid), int(self.db.votes.get((poll_id, user_id)) == oid)) for oid, label in poll["options"]]
        elif sql.startswith("select sos_alert_id from sos_alerts"):
            self.one = (1,) if self.db.sos_sent else None
        elif sql.startswith("insert into sos_alerts"):
            self.db.sos_sent = True
        elif sql.startswith("insert into notifications (user_id, event_id, notification_type, message) select em.user_id"):
            self.rowcount = 2
        elif sql.startswith("select u.fname, u.lname, u.email"):
            self.one = ("A", "User", "a@example.com", "alice", None, True, "system")
        elif sql.startswith("delete from friends where friendship_id"):
            self.rowcount = 1
        else:
            raise AssertionError(f"Unexpected SQL in feature API test: {query}")

    def fetchone(self):
        return self.one

    def fetchall(self):
        return list(self.rows)

    def close(self):
        pass


class FeatureConnection:
    def __init__(self, db):
        self.db = db

    def cursor(self):
        return FeatureCursor(self.db)

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


class FeatureDatabase:
    def __init__(self):
        self.user_id, self.event_id, self.event_status = 1, 7, "active"
        self.csrf = "feature-test-csrf"
        self.member_active = True
        self.friendships = []
        self.incoming_request = True
        self.incoming_accepted = False
        self.messages = []
        self.polls = {}
        self.votes = {}
        self.sos_sent = False

    def connect(self):
        return FeatureConnection(self)


class MajorFeatureAPITests(unittest.TestCase):
    def setUp(self):
        self.db = FeatureDatabase()
        self.client = create_app().test_client()
        self.client.set_cookie("cybertrak_session", "feature-session")
        self.csrf_headers = {"X-CSRF-Token": self.db.csrf}
        self.db_patch = patch("backend.app.connect_db", self.db.connect)
        self.db_patch.start()
        self.addCleanup(self.db_patch.stop)

    def test_profile_route_requires_csrf_and_rejects_unsupported_fields(self):
        response = self.client.get("/api/profile")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["profile"]["username"], "alice")
        response = self.client.put("/api/profile", json={"email": "attacker@example.com"}, headers=self.csrf_headers)
        self.assertEqual(response.status_code, 400)
        response = self.client.put("/api/profile", json={"appearance": ["dark"]}, headers=self.csrf_headers)
        self.assertEqual(response.status_code, 400)
        response = self.client.put("/api/profile", json={"appearance": "dark"})
        self.assertEqual(response.status_code, 403)

    def test_friend_request_and_incoming_acceptance(self):
        response = self.client.post("/api/friends", json={"identity": "bob"}, headers=self.csrf_headers)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["status"], "pending")
        response = self.client.post("/api/friends/8/respond", json={"decision": "accept"}, headers=self.csrf_headers)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(self.db.incoming_accepted)
        response = self.client.post("/api/friends/8/respond", json={"decision": []}, headers=self.csrf_headers)
        self.assertEqual(response.status_code, 400)

    def test_event_messages_require_active_membership_and_are_listed(self):
        response = self.client.post("/api/events/7/messages", json={"text": "Meet at the north gate"}, headers=self.csrf_headers)
        self.assertEqual(response.status_code, 201)
        response = self.client.get("/api/events/7/messages")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["messages"][0]["text"], "Meet at the north gate")
        self.db.member_active = False
        self.assertEqual(self.client.get("/api/events/7/messages").status_code, 404)

    def test_poll_creation_voting_and_single_vote_per_member(self):
        response = self.client.post(
            "/api/events/7/polls",
            json={"question": "Meet when?", "options": ["6 PM", "7 PM"]},
            headers=self.csrf_headers,
        )
        self.assertEqual(response.status_code, 201)
        response = self.client.post(
            "/api/events/7/polls/20/vote", json={"optionId": 2}, headers=self.csrf_headers
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.db.votes[(20, 1)], 2)
        response = self.client.get("/api/events/7/polls")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["polls"][0]["myVoteOptionId"], 2)
        invalid = self.client.post(
            "/api/events/7/polls", json={"question": "Pick", "options": ["A", "a"]}, headers=self.csrf_headers
        )
        self.assertEqual(invalid.status_code, 400)

    def test_sos_notifies_event_members_and_applies_cooldown(self):
        response = self.client.post("/api/events/7/sos", json={}, headers=self.csrf_headers)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.get_json()["recipientCount"], 2)
        response = self.client.post("/api/events/7/sos", json={}, headers=self.csrf_headers)
        self.assertEqual(response.status_code, 429)


if __name__ == "__main__":
    unittest.main()
