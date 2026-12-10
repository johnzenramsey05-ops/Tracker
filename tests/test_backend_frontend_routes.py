"""Tests for frontend pages served by the Flask app."""

import unittest

from backend.app import create_app


class FrontendRouteTests(unittest.TestCase):
    def setUp(self):
        self.client = create_app().test_client()

    def test_manage_events_page_is_served(self):
        response = self.client.get("/ManageEvents.html")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"<title>Manage Events | CyberTrak</title>", response.data)


if __name__ == "__main__":
    unittest.main()
