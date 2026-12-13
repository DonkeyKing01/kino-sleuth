"""Plan an open-ended photo walk over already verified, public filming locations."""
from __future__ import annotations

import math
import unicodedata
from datetime import datetime, timedelta, timezone
from html import escape
from urllib.parse import urlencode

import _vendor
import geo
import sun


def _links(points: list[tuple[float, float]]) -> dict[str, list[str]]:
    links = {"google_maps": []}
    # Google Maps mobile browsers support at most three intermediate waypoints.
    coords = [f"{lat:.6f},{lon:.6f}" for lat, lon in points]
    for i in range(0, len(coords) - 1, 4):
        part = coords[i:i + 5]
        params = {"api": "1", "travelmode": "walking", "origin": part[0], "destination": part[-1]}
        if len(part) > 2:
            params["waypoints"] = "|".join(part[1:-1])
        links["google_maps"].append("https://www.google.com/maps/dir/?" + urlencode(params))
    if len(points) > 1 and all(_vendor.is_mainland_china(*p) for p in points):
        gcj = [f"{lon:.6f},{lat:.6f}" for lat, lon in (geo.wgs2gcj(*p) for p in points)]
        links["amap"] = [f"https://uri.amap.com/navigation?from={a}&to={b}&mode=walk"
                         for a, b in zip(gcj, gcj[1:])]
    return links


def _light(point: tuple[float, float], scenes: list[dict], arrival: datetime) -> dict:
    az, el = sun.sun_position(*point, arrival.astimezone(timezone.utc))
    info = {"arrival_time": arrival.isoformat(timespec="minutes"),
            "sun_azimuth": round(az, 1), "sun_elevation": round(el, 1)}
    if el > 0:
        errors = [(abs((az - s["heading"] - s["sun_rel"] + 180) % 360 - 180), s["title"])
                  for s in scenes if s.get("precision_level") == "camera"
                  and s.get("heading") is not None and s.get("sun_rel") is not None]
        if errors:
            delta, title = min(errors)
            info.update(sun_error_deg=round(delta, 1), sun_target_film=title)
    return info


def plan(origin: tuple[float, float], stops: list[dict], minutes: int,
         start: datetime | None = None, dwell: int = 10) -> dict:
    """Greedy walk. A daylight match within 10° can justify up to two extra walking minutes."""
    if minutes <= 0 or dwell < 0:
        raise ValueError("minutes must be positive and dwell must be nonnegative")
    if start is not None and start.utcoffset() is None:
        raise ValueError("start must include a time zone")

    remaining: dict[tuple[float, float], list[dict]] = {}
    for s in stops:
        point = (round(s["lat"], 6), round(s["lon"], 6))
        remaining.setdefault(point, []).append(s)
    points = [(round(origin[0], 6), round(origin[1], 6))]
    visits = []
    elapsed = 0
    while remaining:
        options = []
        for point, scenes in remaining.items():
            meters = geo.distance(points[-1], point)
            walk = math.ceil(meters / 75)
            arrival = elapsed + walk
            if arrival + dwell > minutes:
                continue
            light = {}
            if start is not None:
                utc = start.astimezone(timezone.utc) + timedelta(minutes=arrival)
                light = _light(point, scenes, utc.astimezone(start.tzinfo))
            bonus = 2 if light.get("sun_error_deg", 180) <= 10 else 0
            rank = (meters > 0, walk - bonus, -bonus, meters)
            visit = {**scenes[0], "also_here": scenes[1:], "leg_m": round(meters),
                     "walk_min": walk, "arrival_min": arrival, **light}
            options.append((rank, point, visit))
        if not options:
            break
        _, point, visit = min(options, key=lambda item: item[0])
        del remaining[point]
        visits.append(visit)
        elapsed = visit["arrival_min"] + dwell
        if point != points[-1]:
            points.append(point)

    return {"stops": visits, "total_min": elapsed, "budget_min": minutes, "dwell_min": dwell,
            "total_distance_m": sum(s["leg_m"] for s in visits), "links": _links(points),
            "note": "One-way straight-line estimate at 75 m/min including stops. Check pedestrian "
                    "access, detours and actual walking times on a map."}


def _caption(value: str, ems: int) -> str:
    """Keep a single line legible with either CJK or Latin system fonts."""
    width = 0.0
    text = " ".join(str(value).split())
    for i, c in enumerate(text):
        width += (1 if unicodedata.east_asian_width(c) in "WF" or c in "MW@" else
                  .75 if c.isupper() else .35 if c in " fijlt:.,()'" else .54)
        if width > ems:
            return text[:max(0, i - 1)].rstrip() + "…"
    return text


def render_svg(origin: tuple[float, float], route: dict, lang: str = "en") -> str:
    """Draw a self-contained north-up schematic with the walking order and film credits."""
    zh = lang == "zh"
    stops = route["stops"]
    navy, ink, gold, paper, gray = "#101C29", "#162637", "#FFD16D", "#FCFAF5", "#526479"
    rows = [88 + 25 * len(s.get("also_here", [])) for s in stops]
    body = max(240, sum(rows))
    h = body + 120
    title = "电影取景地漫步" if zh else "Filming location walk"
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="820" height="{h}" viewBox="0 0 820 {h}" '
           'font-family="Helvetica Neue,Arial,PingFang SC,Microsoft YaHei,sans-serif" role="img">',
           f'<title>{title}</title>',
           '<defs><pattern id="grid" width="32" height="32" patternUnits="userSpaceOnUse">'
           '<path d="M32 0H0V32" fill="none" stroke="#33475A" stroke-width="1.5"/></pattern></defs>',
           f'<rect width="820" height="{h}" fill="{navy}" rx="16"/>',
           f'<rect y="68" width="324" height="{body}" fill="url(#grid)"/>',
           f'<rect x="324" y="68" width="496" height="{body}" fill="{paper}"/>']

    def text(x, y, content, size, color=ink, bold=False, anchor="start"):
        safe = escape("".join(c for c in str(content) if c.isprintable()))
        svg.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{700 if bold else 400}" '
                   f'fill="{color}" text-anchor="{anchor}">{safe}</text>')

    def badge(x, y, value, fill, color):
        svg.append(f'<circle cx="{x}" cy="{y}" r="17" fill="{fill}" stroke="{navy}" stroke-width="2"/>')
        text(x, y + 6, value, 18 if len(str(value)) < 3 else 13, color, True, "middle")

    text(25, 44, title, 27, paper, True)
    n, minutes, meters = len(stops), route["total_min"], route["total_distance_m"]
    stats = (f"{n} 站   ·   {meters:,} 米   ·   约 {minutes} 分钟" if zh else
             f"{n} stop{'s' if n != 1 else ''}   ·   {meters:,} m   ·   ~{minutes} min")
    text(794, 43, stats, 21, gold, True, "end")
    text(28, 90, "N", 15, paper, True, "middle")
    svg.append(f'<path d="M28 94l-8 17 8-4 8 4Z" fill="{paper}"/>')

    # Local equirectangular projection, anchored at the walk origin. Unwrap the date line.
    lat, lon = (round(v, 6) for v in origin)
    factor = math.cos(math.radians(lat))
    pts = [(0, 0)] + [(((round(s["lon"], 6) - lon + 180) % 360 - 180) * factor, lat - round(s["lat"], 6))
                      for s in stops]
    xs, ys = zip(*pts)
    scale = min(252 / max(1e-6, max(xs) - min(xs)), (body - 120) / max(1e-6, max(ys) - min(ys)))
    xy = [(round(162 + (x - (min(xs) + max(xs)) / 2) * scale),
           round(68 + body / 2 + (y - (min(ys) + max(ys)) / 2) * scale)) for x, y in pts]
    path = " ".join(f"{x},{y}" for x, y in xy)
    svg.append(f'<polyline points="{path}" stroke="{gold}" stroke-width="4" stroke-linejoin="round" fill="none"/>')

    # Keep the projected dots fixed. Move only the labels, with leader lines for tight clusters.
    labels = []
    slots = [(i, j) for j in range(120, h - 96, 42) for i in range(36, 290, 42) if i > 42 or j > 150]
    for x, y in xy:
        pos = (x, y)
        if any(math.dist(pos, p) < 40 for p in labels):
            u, v = min(slots, key=lambda p: math.dist(p, pos))
            svg.append(f'<path d="M{x} {y}L{u} {v}" stroke="{paper}" stroke-width="1.5" stroke-dasharray="4 3"/>'
                       f'<circle cx="{x}" cy="{y}" r="4" fill="{paper}"/>')
            pos = (u, v)
        labels.append(pos)
        slots = [p for p in slots if math.dist(pos, p) >= 40]
    for i, (x, y) in enumerate(labels):
        badge(x, y, i or "S", gold if i else paper, navy)
    text(22, h - 69, "S   起点" if zh else "S   Start", 15, paper, True)

    y = 68 + (body - sum(rows)) // 2
    if not stops:
        text(352, y + 7, "暂无符合条件的站点" if zh else "No stops within this itinerary.", 20, gray)
    for i, (s, height) in enumerate(zip(stops, rows), 1):
        if i > 1:
            svg.append(f'<path d="M348 {y}H796" stroke="#DBE1E1"/>')
        badge(365, y + 35, i, navy, gold)
        text(396, y + 38, _caption(s["place"], 16), 19, ink, True)
        when = s.get("arrival_time")
        eta = when[11:16] if when else f"+{s['arrival_min']} " + ("分" if zh else "min")
        text(796, y + 38, eta, 17, gray, True, "end")
        for k, scene in enumerate([s, *s.get("also_here", [])]):
            year = f' ({scene["year"]})' if scene.get("year") else ""
            text(396, y + 64 + k * 25, _caption(scene["title"], 18) + year, 17, gray)
        y += height
    dwell = route["dwell_min"]
    note = (f"单程按直线距离估算，每站停留 {dwell} 分钟。实际步行路线请查看地图。" if zh else
            f"One-way straight-line estimate with {dwell} min per stop. Check walking directions on the map.")
    text(24, h - 20, note, 16, "#D0DFE6")
    return "\n".join([*svg, "</svg>"]) + "\n"
