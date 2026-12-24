import ast
import json
import math


class FixedRoute(list):
    """WGS84 reference points, optionally carrying per-lap variation limits."""

    lateral_metres = 0.0
    altitude_metres = 0.0


def parse_route(content):
    tmp = ast.literal_eval("[{}]".format(content))
    for i in tmp:
        i["lat"] = float(i["lat"])
        i["lng"] = float(i["lng"])
    return tmp


def load_route(path):
    content = path.read_text(encoding="utf-8")
    if path.suffix.lower() != ".geojson":
        return parse_route(content)

    feature = json.loads(content)
    geometry = feature["geometry"]
    if geometry["type"] != "LineString":
        raise ValueError("路线需要使用 GeoJSON LineString。")
    points = FixedRoute()
    for coordinate in geometry["coordinates"]:
        if len(coordinate) not in (2, 3):
            raise ValueError("GeoJSON 坐标需要经度、纬度和可选的海拔。")
        longitude, latitude = coordinate[:2]
        lat, lng = float(latitude), float(longitude)
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            raise ValueError("路线坐标超出有效范围。")
        points.append({"lat": lat, "lng": lng})
        if len(coordinate) == 3:
            altitude = float(coordinate[2])
            if not math.isfinite(altitude):
                raise ValueError("无效海拔")
            points[-1]["altitude"] = altitude
    if len({"altitude" in point for point in points}) > 1:
        raise ValueError("请为全部坐标提供海拔，或全部省略。")
    if len(points) < 2:
        raise ValueError("路线至少需要两个坐标点。")
    variation = (feature.get("properties") or {}).get("lapVariation", {})
    if not isinstance(variation, dict):
        raise ValueError("lapVariation 必须是对象。")
    points.lateral_metres = float(variation.get("lateralMetres", 0))
    points.altitude_metres = float(variation.get("altitudeMetres", 0))
    if not all(math.isfinite(x) and x >= 0 for x in (points.lateral_metres, points.altitude_metres)):
        raise ValueError("每圈偏移上限必须是非负有限值。")
    if points.altitude_metres and "altitude" not in points[0]:
        raise ValueError("海拔偏移需要三维路线。")
    return points
