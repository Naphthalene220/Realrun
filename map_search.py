"""User-initiated worldwide place search with coordinate input."""

from functools import lru_cache
import json
import os
import re
import threading
import time
import unicodedata
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from app_info import APP_VERSION, GITHUB_REPOSITORY
from fixed_location import validate_point


PHOTON_URL = "https://photon.komoot.io/api/"
CAMPUS_HOME = {"label": "浙江大学紫金港校区", "latitude": 30.305078, "longitude": 120.0753432}
_CAMPUS_NAMES = {"紫金港", "紫金港校区", "浙大紫金港", "浙大紫金港校区", "浙江大学紫金港", CAMPUS_HOME["label"],
                 "zjuzjg", "zju紫金港", "zjuzijingang"}
_CITY_POI = re.compile(
    r"^(杭州|宁波|嘉兴|海宁|绍兴|温州|金华|上海|北京|南京|苏州|广州|深圳|成都|武汉|西安|重庆|天津|"
    r"青岛|济南|厦门|福州|大连|长沙|合肥|郑州|南昌|香港|澳门)(?:市)?(?!大学|交通大学|市)([\u3400-\u9fff]{2,})$"
)
MAX_RESULT_BYTES = 128 * 1024
_request_lock = threading.Lock()
_last_request = 0.0
_NUMBER = r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)"
_COORDINATES = re.compile(rf"({_NUMBER})(?:\s*[,，]\s*|\s+)({_NUMBER})")


def search_places(query):
    query = " ".join(query.split())
    if not query or len(query) > 160:
        raise ValueError("请输入 1 到 160 个字符的地点名称或坐标。")
    if match := _COORDINATES.fullmatch(query):
        point = validate_point(*match.groups())
        return [{"label": f"{point['latitude']:.6f}, {point['longitude']:.6f}", **point}]
    if query.casefold().replace(" ", "") in _CAMPUS_NAMES:
        return [dict(CAMPUS_HOME)]

    endpoint = os.environ.get("REALRUN_PHOTON_URL") or PHOTON_URL
    parsed = urlsplit(endpoint)
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("地点搜索服务地址无效。")
    # Photon treats an unbroken city + landmark as a single name, often in a different city.
    if match := _CITY_POI.fullmatch(query):
        query = " ".join(match.groups())
    if match := re.fullmatch(r"(.+?)\s+(?:(?:railway|train)\s+)?station", query, re.IGNORECASE):
        stations = _search_photon(endpoint, match[1], "railway:station")
        if stations:
            return stations
    return _search_photon(endpoint, query)


@lru_cache(maxsize=96)
def _search_photon(endpoint, query, tag=None):
    global _last_request
    params = {"q": query, "limit": 12}
    if tag:
        params["osm_tag"] = tag
    url = endpoint + "?" + urlencode(params)
    request = Request(url, headers={
        "User-Agent": f"RealRun/{APP_VERSION} (+https://github.com/{GITHUB_REPOSITORY})",
        "Accept": "application/json",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    })
    try:
        with _request_lock:
            time.sleep(max(0, 1.1 - (time.monotonic() - _last_request)))
            _last_request = time.monotonic()
            with urlopen(request, timeout=7) as response:
                raw = response.read(MAX_RESULT_BYTES + 1)
        if len(raw) > MAX_RESULT_BYTES:
            raise ValueError("search response too large")
        features = json.loads(raw)["features"]
        if not isinstance(features, list):
            raise ValueError("invalid search results")
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise RuntimeError("地点搜索暂时不可用。可重试，或直接输入纬度和经度。") from error

    results = []
    seen = []
    for feature in features[:12]:
        try:
            longitude, latitude = feature["geometry"]["coordinates"][:2]
            point = validate_point(latitude, longitude)
            properties = feature["properties"]
            if not isinstance(properties, dict):
                continue
            parts = [properties.get(key) for key in ("name", "street", "district", "city", "state", "country")]
            label = " · ".join(dict.fromkeys(part for part in parts if isinstance(part, str) and part))
            if label:
                # Collapse nearby platform nodes while retaining similarly named places elsewhere.
                name = unicodedata.normalize("NFKD", str(properties.get("name") or label).casefold())
                name = "".join(c for c in name if not unicodedata.combining(c))
                radius = .003 if tag else .0005
                if any(name == other and abs(point["latitude"] - lat) < radius and
                       abs(point["longitude"] - lon) < radius for other, lat, lon in seen):
                    continue
                seen.append((name, point["latitude"], point["longitude"]))
                results.append({"label": label[:240], **point})
                if len(results) == 6:
                    break
        except (KeyError, TypeError, ValueError):
            continue
    return results
