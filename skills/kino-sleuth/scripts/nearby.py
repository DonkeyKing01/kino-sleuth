#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Start at a landmark or a verified public check-in. Keep discovery separate from navigation.

  nearby.py search --at 22.2816,114.159 --director "Wong Kar-wai" --minutes 60 --map walk.svg --out nearby.json
  nearby.py search --pose align.json --setgate setgate.json --radius 3 --out nearby.json
  nearby.py save --pose site.json --setgate setgate.json --film film.json --place "Station" --source "..." --library trip/
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from datetime import datetime
from pathlib import Path

import _vendor
import _walk
import film
import geo

STARTERS = _vendor.SKILL_DIR / "data" / "public-scenes.json"
MAX_RESULTS = 500  # film.films_at caps the initial WDQS search at this many pairs.


def read(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"expected a JSON object in {path}")
    return data


def write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def public_pose(path: Path, gate_path: Path | None) -> dict:
    if not gate_path:
        raise ValueError("--pose requires --setgate from the same case")
    gate = read(gate_path)
    raw = read(path)
    pose = _vendor.normalize_pose(raw)
    if not _vendor.public_checkin(pose, gate):
        raise ValueError("choose a verified public origin or meeting point")
    if pose["source_kind"] == "street-view" and raw["best"].get("north_calibrated") is not True:
        pose["heading"] = None
    return pose


def save(args: argparse.Namespace) -> None:
    pose = public_pose(args.pose, args.setgate)
    best = read(args.film).get("best") or {}
    if not best.get("title") or not args.place.strip() or not args.source.strip():
        raise ValueError("supply an identified film, a public place and evidence for this scene")
    facts = best.get("wikidata") or {}

    def names(field: str) -> list[str]:
        return list(dict.fromkeys(p[k] for p in facts.get(field, []) for k in ("name", "name_en") if p.get(k)))

    if args.sun_rel is not None and (pose["precision_level"] != "camera" or pose["heading"] is None
                                     or not math.isfinite(args.sun_rel)):
        raise ValueError("--sun-rel needs a camera bearing and a finite angle")
    row = {k: pose[k] for k in ("lat", "lon", "heading", "precision_level", "spread_m")}
    row.update(film_qid=best.get("qid"), title=best["title"], year=best.get("year"), place=args.place.strip(),
               directors=names("directors"), actors=names("cast"), verified=True, access="public",
               source=args.source.strip(), sun_rel=args.sun_rel)
    # One small record per film and viewpoint. Re-saving updates notes without accumulating duplicates.
    key = (row["film_qid"] or (row["title"], row["year"]), row["lat"], row["lon"], row["heading"])
    name = hashlib.sha256(json.dumps(key).encode()).hexdigest()[:20] + ".kino.json"
    write(args.library / name, row)
    print(f"Saved {args.library / name}")


def catalogue(library: Path | None) -> list[dict]:
    rows = json.loads(STARTERS.read_text(encoding="utf-8"))
    if library:
        if not library.is_dir():
            raise ValueError(f"missing library directory: {library}")
        rows.extend(read(p) for p in sorted(library.glob("*.kino.json")))
    return rows


def verified_nearby(rows: list[dict], origin: tuple[float, float], args: argparse.Namespace) -> list[dict]:
    public = [r for r in rows if r.get("verified") is True and r.get("access") == "public"
              and r.get("source") and r.get("precision_level") in ("site", "camera")]
    # Credits belong to the film. A precise local solve may have been saved while Wikidata was offline.
    credits = {}
    for row in public:
        if qid := row.get("film_qid"):
            names = credits.setdefault(qid, {"directors": {}, "actors": {}})
            for key in names:
                names[key].update(dict.fromkeys(row.get(key) or []))

    found = {}
    for row in public:
        if qid := row.get("film_qid"):
            row = {**row, **{key: list(names) for key, names in credits[qid].items()}}
        year = row.get("year")
        if args.year_from is not None and (year is None or year < args.year_from):
            continue
        if args.year_to is not None and (year is None or year > args.year_to):
            continue
        if any(term and not any(term.strip().casefold() in n.casefold() for n in row.get(key, []))
               for term, key in ((args.director, "directors"), (args.actor, "actors"))):
            continue
        point = _vendor.parse_latlon(f"{row['lat']},{row['lon']}")
        dist = geo.distance(origin, point)
        if dist > 1000 * args.radius:
            continue
        if args.exclude_film and args.exclude_film == row.get("film_qid"):
            continue
        key = (row.get("film_qid") or (row["title"], year), point, row.get("heading"))
        item = dict(row, distance_m=round(dist, 1))
        for field in ("title", "place"):
            item[field] = row.get(f"{field}_{args.lang}") or row[field]
        found[key] = item
    # A local camera solve can refine a sample venue. Avoid charging dwell time twice.
    cameras = [r for r in found.values() if r["precision_level"] == "camera" and r.get("film_qid")]
    for key, site in list(found.items()):
        if site["precision_level"] != "site":
            continue
        for camera in cameras:
            if (site.get("film_qid") == camera["film_qid"] and geo.distance(
                    (camera["lat"], camera["lon"]), (site["lat"], site["lon"])) < 25):
                if args.lang == "zh" and site.get("title_zh"):
                    camera["title"] = site["title_zh"]
                del found[key]
                break
    return sorted(found.values(), key=lambda r: r["distance_m"])


def search(args: argparse.Namespace) -> dict:
    if not (math.isfinite(args.radius) and args.radius > 0 and 1 <= args.limit <= MAX_RESULTS):
        raise ValueError("use a positive radius in km and a limit of 1–500")
    if not args.offline and not (math.isfinite(args.budget) and args.budget > 0):
        raise ValueError("--budget must be a positive finite number of seconds")
    if args.year_from is not None and args.year_to is not None and args.year_from > args.year_to:
        raise ValueError("year-from must be <= year-to")
    if args.pose:
        pose = public_pose(args.pose, args.setgate)
        origin = (pose["lat"], pose["lon"])
    else:
        origin = _vendor.parse_latlon(args.at)
    if args.map == args.out:
        raise ValueError("choose separate paths for --map and --out")
    if args.map and args.map.suffix.lower() != ".svg":
        raise ValueError("--map takes an SVG path")
    if args.minutes is None and (args.map or args.start):
        raise ValueError("--map and --start require --minutes")
    local = verified_nearby(catalogue(args.library), origin, args)
    out = {"at": origin, "radius_km": args.radius, "verified": local[:args.limit],
           "candidates": [], "wikidata_status": "offline"}
    if args.minutes is not None:
        start = datetime.fromisoformat(args.start.replace("Z", "+00:00")) if args.start else None
        route = _walk.plan(origin, out["verified"], args.minutes, start, args.dwell)
        out["route"] = route
        if args.map and route["stops"]:
            args.map.parent.mkdir(parents=True, exist_ok=True)
            args.map.write_text(_walk.render_svg(origin, route, args.lang), encoding="utf-8")
            out["map"] = str(args.map)
    if not args.offline:
        remote = film.films_at(*origin, args.radius, director=args.director, actor=args.actor,
                               year_from=args.year_from, year_to=args.year_to, limit=MAX_RESULTS,
                               budget=args.budget, proxy=args.proxy)
        out.update(wikidata_status=remote["status"], note=remote["note"])
        for lead in remote["candidates"]:
            if args.exclude_film and lead["film_qid"] == args.exclude_film:
                continue
            if any(lead["film_qid"] == r.get("film_qid") and geo.distance(
                    (lead["lat"], lead["lon"]), (r["lat"], r["lon"])) < 50 for r in local):
                continue
            out["candidates"].append(lead)
            if len(out["candidates"]) >= args.limit:
                break
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cmd = ap.add_subparsers(dest="command", required=True)
    s = cmd.add_parser("search", help="find public scenes and distinct filming leads")
    origin = s.add_mutually_exclusive_group(required=True)
    origin.add_argument("--at", help="WGS84 lat,lon of a public landmark")
    origin.add_argument("--pose", type=Path, help="verified align, resection or site JSON")
    s.add_argument("--setgate", type=Path)
    s.add_argument("--library", type=Path, help="folder of previously saved *.kino.json records")
    s.add_argument("--radius", type=float, default=1.5, help="kilometres, default 1.5")
    s.add_argument("--limit", type=int, default=20, help="max rows per list after exclusions and deduplication (1–500)")
    s.add_argument("--director")
    s.add_argument("--actor")
    s.add_argument("--exclude-film", help="omit this Wikidata film QID when looking for other films")
    s.add_argument("--year-from", type=int)
    s.add_argument("--year-to", type=int)
    s.add_argument("--offline", action="store_true", help="use only the bundled sample and any --library")
    s.add_argument("--budget", type=float, default=20, help="Wikidata time budget, seconds")
    s.add_argument("--proxy", help=_vendor.PROXY_HELP)
    s.add_argument("--minutes", type=int, help="plan a one-way walk of this many minutes")
    s.add_argument("--dwell", type=int, default=10, help="minutes per stop")
    s.add_argument("--start", help="local ISO date and time with UTC offset for sunlight, e.g. 2026-12-13T15:00+08:00")
    s.add_argument("--lang", choices=("en", "zh"), default="en")
    s.add_argument("--map", type=Path, help="SVG overview of the planned stops")
    s.add_argument("--out", type=Path, required=True)
    a = cmd.add_parser("save", help="store a checked public scene locally, without images")
    for key in ("film", "pose", "setgate", "library"):
        a.add_argument("--" + key, type=Path, required=True)
    a.add_argument("--place", required=True)
    a.add_argument("--source", required=True, help="scene-specific evidence, e.g. a production source URL")
    a.add_argument("--sun-rel", type=float, help="observed sunlight bearing relative to camera in degrees")
    args = ap.parse_args(_vendor.neg_coords(sys.argv[1:]))
    try:
        if args.command == "save":
            save(args)
            return
        out = search(args)
        write(args.out, out)
        print(f"Wikidata: {out['wikidata_status']} | {len(out['verified'])} verified | {len(out['candidates'])} leads")
        for kind in ("verified", "candidates"):
            for row in out[kind]:
                print(f"{kind:<10} {row['distance_m']:>7.0f} m  {row['title']}  {row['place']}")
        if "route" in out:
            route = out["route"]
            print(f"{len(route['stops'])} stops, ~{route['total_min']} min. {route['note']}")
        print(f"-> {args.out}")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
