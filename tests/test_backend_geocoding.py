"""Tests for the backend Geoapify address lookup."""
# Checks address lookup behavior and API-key handling.

import json
import os
import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

from postgres_stub import *  # noqa: F403

from backend.app import AddressNotFoundError, GeocodingError, geocode_address


class GeoapifyGeocodingTests(unittest.TestCase):
    def test_forward_geocode_returns_coordinates_and_keeps_key_backend_side(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps({
            "results": [{"lat": 34.3668, "lon": -89.5192, "formatted": "Oxford, MS"}]
        }).encode("utf-8")

        with (
            patch.dict(os.environ, {"GEOCODING_API_KEY": "test-geoapify-key"}),
            patch("backend.app.urlopen", return_value=response) as urlopen_mock,
        ):
            coordinates = geocode_address("University, Oxford, MS")

        self.assertEqual(coordinates, {"latitude": 34.3668, "longitude": -89.5192})
        outbound_request = urlopen_mock.call_args.args[0]
        query = parse_qs(urlsplit(outbound_request.full_url).query)
        self.assertEqual(query["text"], ["University, Oxford, MS"])
        self.assertEqual(query["apiKey"], ["test-geoapify-key"])
        self.assertEqual(query["format"], ["json"])
        self.assertEqual(query["limit"], ["1"])
        self.assertEqual(urlopen_mock.call_args.kwargs["timeout"], 8)

    def test_missing_api_key_fails_without_network_request(self):
        with (
            patch.dict(os.environ, {"GEOCODING_API_KEY": "replace_with_geoapify_api_key"}),
            patch("backend.app.urlopen") as urlopen_mock,
        ):
            with self.assertRaises(GeocodingError):
                geocode_address("University, Oxford, MS")

        urlopen_mock.assert_not_called()

    def test_no_results_is_reported_as_an_address_not_found(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"results": []}'
        with (
            patch.dict(os.environ, {"GEOCODING_API_KEY": "test-geoapify-key"}),
            patch("backend.app.urlopen", return_value=response),
        ):
            with self.assertRaises(AddressNotFoundError):
                geocode_address("not a real place")


if __name__ == "__main__":
    unittest.main()
