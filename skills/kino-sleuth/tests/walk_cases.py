"""Offline checks for nearby photo walks."""
from datetime import datetime, timezone
from pathlib import Path
import sys
from urllib.parse import parse_qs, urlsplit

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import _walk  # noqa: E402


def point(n, **kw):
    return dict(title=f"Film {n}", place="Bridge", lat=51 + n * .001, lon=0, **kw)


def test_budget_includes_origin_leg_and_shared_stop():
    stops = [point(2), point(1), {**point(1), "title": "Another film"}]
    result = _walk.plan((51, 0), stops, 12)
    assert result["total_min"] == 12 and len(result["stops"]) == 1
    stop = result["stops"][0]
    assert stop["arrival_min"] == stop["walk_min"] == 2
    assert stop["also_here"] == [stops[2]] and "leg_m" not in stops[1]
    assert _walk.plan((51, 0), stops, 11)["links"]["google_maps"] == []
    assert _walk.plan((51, 0), [point(0)], 10)["total_min"] == 10


def test_daylight_may_reorder_close_camera_stops(monkeypatch):
    start = datetime.fromisoformat("2026-10-09T10:00+02:00")

    def position(lat, lon, utc):
        assert utc.tzinfo == timezone.utc and utc.hour == 8
        return 3, 15

    monkeypatch.setattr(_walk.sun, "sun_position", position)
    stops = [point(1), point(2, heading=350, sun_rel=10, precision_level="camera")]
    assert _walk.plan((51, 0), stops, 30)["stops"][0]["title"] == "Film 1"
    first = _walk.plan((51, 0), stops, 30, start)["stops"][0]
    assert first["sun_error_deg"] == 3 and first["title"] == "Film 2"
    assert first["arrival_time"] == "2026-10-09T10:03+02:00"
    stops[1]["precision_level"] = "site"
    assert _walk.plan((51, 0), stops, 30, start)["stops"][0]["title"] == "Film 1"
    stops[1]["precision_level"] = "camera"
    monkeypatch.setattr(_walk.sun, "sun_position", lambda *args: (3, -1))
    assert _walk.plan((51, 0), stops, 30, start)["stops"][0]["title"] == "Film 1"
    with pytest.raises(ValueError):
        _walk.plan((51, 0), stops, 30, start.replace(tzinfo=None))


def test_walk_links_preserve_every_stop_and_split_for_mobile():
    links = _walk.plan((51, 0), [point(i) for i in range(6)], 80)["links"]
    first, last = [parse_qs(urlsplit(url).query) for url in links["google_maps"]]
    assert first["travelmode"] == ["walking"] and first["api"] == ["1"]
    assert first["waypoints"][0].split("|") == [f"51.00{i}000,0.000000" for i in (1, 2, 3)]
    assert first["destination"] == last["origin"] == ["51.004000,0.000000"]
    assert last["destination"] == ["51.005000,0.000000"] and "waypoints" not in last
    assert "amap" not in links


def test_amap_walk_links_use_gcj_for_each_leg():
    stops = [dict(title="影片", place="公园", lat=31.23, lon=lon) for lon in (121.471, 121.472)]
    links = _walk.plan((31.23, 121.47), stops, 30)["links"]["amap"]
    first, last = [parse_qs(urlsplit(url).query) for url in links]
    lat, lon = _walk.geo.wgs2gcj(31.23, 121.471)
    assert first["to"] == last["from"] == [f"{lon:.6f},{lat:.6f}"]
    assert last["mode"] == ["walk"]


def test_svg_walk_handles_empty_and_multiple_films():
    import xml.etree.ElementTree as ET

    origin = (51, 0)
    empty = ET.fromstring(_walk.render_svg(origin, _walk.plan(origin, [], 20)))
    assert "No stops" in "".join(empty.itertext())
    a = {**point(0), "place": 'X</text><script>', "title": 'A & B', "year": 2001}
    b = {**point(0), "title": '电影\x01' * 90, "year": 2002}
    route = _walk.plan(origin, [a, b], 30)
    card = _walk.render_svg(origin, route, "zh")
    label = "".join(ET.fromstring(card).itertext())
    assert "<script>" not in card and "A & B (2001)" in label
    assert "… (2002)" in label and "直线" in label and "+0 分" in label


def test_walk_svg_dense_marks_separate_and_show_local_time():
    import xml.etree.ElementTree as ET
    from itertools import combinations
    from math import dist

    origin = (51, 0)
    stops = [point(i / 100) for i in range(10)] + [point(20)]
    route = _walk.plan(origin, stops, 200, datetime.fromisoformat("2026-06-01T14:00+02:00"))
    svg = ET.fromstring(_walk.render_svg(origin, route))
    assert "14:00" in "".join(svg.itertext())
    labels = [(int(c.get("cx")), int(c.get("cy"))) for c in svg.findall("{*}circle")
              if c.get("r") == "17" and int(c.get("cx")) < 324]
    assert len(labels) == len(stops) + 1
    assert min(dist(a, b) for a, b in combinations(labels, 2)) >= 40
