import io
import json
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from map_search import _search_photon, search_places


class PlaceSearchTests(unittest.TestCase):
    def setUp(self):
        _search_photon.cache_clear()
        self.addCleanup(_search_photon.cache_clear)

    def test_decimal_coordinates_need_no_online_search(self):
        with patch("map_search.urlopen") as provider:
            result = search_places("-33.87，151.21")
        self.assertEqual(result[0]["latitude"], -33.87)
        self.assertEqual(result[0]["longitude"], 151.21)
        provider.assert_not_called()

    def test_home_is_available_offline_in_common_spellings(self):
        with patch("map_search.urlopen") as provider:
            for query in ("紫金港", "浙大紫金港", "浙江大学紫金港校区", "ZJU ZJG"):
                self.assertEqual(search_places(query), [{"label": "浙江大学紫金港校区",
                    "latitude": 30.305078, "longitude": 120.0753432}])
        provider.assert_not_called()

    def test_chinese_city_and_landmark_are_separate_search_tokens(self):
        with patch("map_search.urlopen", return_value=io.BytesIO(b'{"features":[]}')) as provider, patch("map_search.time.sleep"):
            search_places("杭州西湖")
        params = parse_qs(urlsplit(provider.call_args.args[0].full_url).query)
        self.assertEqual(params["q"], ["杭州 西湖"])

    def test_station_requests_use_railway_filter_and_discard_duplicate_platforms(self):
        features = [{"geometry": {"coordinates": [139.7667, 35.68125 + shift]},
                     "properties": {"name": name, "city": "Tokyo", "country": "Japan"}}
                    for name, shift in [("Tōkyō", 0), ("Tokyo", .0002), ("Tokyo Teleport", -.03)]]
        data = io.BytesIO(json.dumps({"features": features}).encode())
        with patch("map_search.urlopen", return_value=data) as provider, patch("map_search.time.sleep"):
            results = search_places("Tokyo Station")
        params = parse_qs(urlsplit(provider.call_args.args[0].full_url).query)
        self.assertEqual(params["q"], ["Tokyo"])
        self.assertEqual(params["osm_tag"], ["railway:station"])
        self.assertEqual(len(results), 2)
        self.assertTrue(results[0]["label"].startswith("Tōkyō"))

    def test_worldwide_results_use_longitude_latitude_order_and_are_cached(self):
        data = {"features": [
            {"geometry": {"coordinates": [139.76, 35.68]}, "properties": {"name": "Tokyo", "country": "Japan"}},
            {"geometry": {"coordinates": [609, 35.68]}, "properties": {"name": "Invalid"}},
        ]}
        with patch("map_search.urlopen", return_value=io.BytesIO(json.dumps(data).encode())) as provider, \
             patch("map_search.time.sleep"):
            first = search_places("东京 日本")
            second = search_places(" 东京   日本 ")
        self.assertEqual(first, [{"label": "Tokyo · Japan", "longitude": 139.76, "latitude": 35.68}])
        self.assertEqual(second, first)
        provider.assert_called_once()
        request = provider.call_args.args[0]
        self.assertEqual(parse_qs(urlsplit(request.full_url).query)["q"], ["东京 日本"])
