#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["tzdata"]
# ///
"""When does the light at this spot match the still?

  lightmatch.py --pose align.json|pose.json|site.json [--sun-rel 35] [--elev 15:45] [--tz Europe/Rome] --out light.json
  lightmatch.py --at LAT,LON [--heading 120] [--sun-rel 35] [--elev 15:45] [--tz Europe/Rome] --out light.json

--sun-rel is where the sun stood relative to the camera's heading, in degrees clockwise (the sun to the
right of the frame centre is positive). Read it off the still: the bearing of the shadows or which wall
is lit. --elev is the sun's height, from the shadow length or how high the sun sits in the frame.

Without --sun-rel the script still prints the day's sun path at the spot (sunrise, sunset, morning and
evening golden hours) and the direction shadows fall for this heading, which is enough to plan a visit.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _vendor  # noqa: E402
import sun  # noqa: E402  (vendored)


COMMON_TZ_OFFSETS = {
    "asia/shanghai": 8, "asia/hong_kong": 8, "asia/taipei": 8, "asia/macau": 8, "asia/singapore": 8,
    "asia/tokyo": 9, "asia/seoul": 9, "asia/bangkok": 7, "europe/london": 0, "europe/paris": 1,
    "europe/rome": 1, "europe/vienna": 1, "europe/berlin": 1, "america/new_york": -5,
    "america/chicago": -6, "america/denver": -7, "america/los_angeles": -8, "australia/sydney": 10,
}


def tz_for(lon: float, given: str | None) -> tuple[timezone | ZoneInfo, str]:
    if given:
        s = given.strip()
        m = re.fullmatch(r"(?:UTC|GMT)?([+-])(\d{1,2})(?::?(\d{2}))?", s, re.I)
        if m:
            sign = 1 if m.group(1) == "+" else -1
            hrs, mins = int(m.group(2)), int(m.group(3) or 0)
            return timezone(timedelta(hours=sign * hrs, minutes=sign * mins)), f"UTC{sign * hrs:+03d}:{mins:02d}"
        try:
            return ZoneInfo(s), s
        except ZoneInfoNotFoundError:
            off = COMMON_TZ_OFFSETS.get(s.lower(), round(lon / 15.0))
            print(f"  warning: tzdata unavailable for {s!r}; falling back to fixed UTC{off:+d} (run via 'uv run' or install tzdata)",
                  file=sys.stderr)
            return timezone(timedelta(hours=off)), f"{s} (fixed UTC{off:+d} fallback; install tzdata for exact DST)"
    off = round(lon / 15.0)
    return timezone(timedelta(hours=off)), f"UTC{off:+d} (estimated from longitude; pass --tz to be exact)"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pose", type=Path, help="align.json, pose.json, or site.json (supplies --at and optional --heading)")
    ap.add_argument("--at", help="lat,lon (overrides --pose)")
    ap.add_argument("--heading", type=float, help="camera heading in degrees (overrides --pose)")
    ap.add_argument("--sun-rel", type=float, help="sun bearing relative to the heading, degrees clockwise")
    ap.add_argument("--elev", default="5:60", help="sun elevation range in degrees, lo:hi")
    ap.add_argument("--az-tol", type=float, default=10.0, help="degrees of azimuth tolerance")
    ap.add_argument("--year", type=int, default=datetime.now().year)
    ap.add_argument("--step-days", type=int, default=3)
    ap.add_argument("--step-min", type=int, default=10)
    ap.add_argument("--tz")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(_vendor.neg_coords(sys.argv[1:]))
    if args.step_days <= 0 or args.step_min <= 0:
        ap.error("--step-days and --step-min must both be positive")

    lat = lon = heading = None
    if args.pose:
        np_pose = _vendor.normalize_pose(json.loads(args.pose.read_text(encoding="utf-8")))
        if np_pose:
            lat, lon, heading = np_pose["lat"], np_pose["lon"], np_pose["heading"]
    if args.at:
        lat, lon = _vendor.parse_latlon(args.at)
    if args.heading is not None:
        heading = args.heading
    if lat is None or lon is None:
        ap.error("provide --pose align.json|pose.json|site.json, or --at LAT,LON")
    if args.sun_rel is not None and heading is None:
        ap.error("--sun-rel requires --heading (or a pose with a heading)")

    tz, tz_name = tz_for(lon, args.tz)
    lo, hi = (float(x) for x in args.elev.split(":"))
    target = (heading + args.sun_rel) % 360.0 if (args.sun_rel is not None and heading is not None) else None
    days = []
    day = datetime(args.year, 1, 1, tzinfo=tz)
    while day.year == args.year:
        rows = []
        t = day.replace(hour=0, minute=0)
        while t.date() == day.date():
            az, el = sun.sun_position(lat, lon, t.astimezone(timezone.utc))
            rows.append((t, az, el))
            t += timedelta(minutes=args.step_min)
        up = [r for r in rows if r[2] > 0]
        morning_gold = [r[0].strftime("%H:%M") for r in up if r[0].hour < 12 and r[2] <= 6]
        evening_gold = next((r[0].strftime("%H:%M") for r in up if r[0].hour >= 12 and r[2] <= 6), None)
        entry = {"date": day.date().isoformat(),
                 "sunrise": up[0][0].strftime("%H:%M") if up else None,
                 "sunset": up[-1][0].strftime("%H:%M") if up else None,
                 "golden_morning_end": morning_gold[-1] if morning_gold else None,
                 "golden_evening": evening_gold}
        if target is not None:
            hits = [r for r in up if abs(((r[1] - target + 180) % 360) - 180) <= args.az_tol and lo <= r[2] <= hi]
            if hits:
                mid = hits[len(hits) // 2]
                entry["match"] = {"from": hits[0][0].strftime("%H:%M"), "to": hits[-1][0].strftime("%H:%M"),
                                  "sun_az": round(mid[1], 1), "sun_elev": round(mid[2], 1),
                                  "shadow_points_to": round((mid[1] + 180) % 360, 1)}
        days.append(entry)
        day += timedelta(days=args.step_days)

    out = {"at": [round(lat, 6), round(lon, 6)], "heading": (round(heading, 1) if heading is not None else None), "sun_rel": args.sun_rel,
           "elev_range": [lo, hi], "tz": tz_name, "year": args.year, "days": days}
    matches = [d for d in days if "match" in d]
    out["matching_days"] = len(matches)
    if target is not None:
        by_month: dict[str, list] = {}
        for d in matches:
            by_month.setdefault(d["date"][:7], []).append(d)
        out["by_month"] = {m: {"days": len(v), "window": f"{v[0]['match']['from']}–{v[0]['match']['to']}",
                               "example": v[len(v) // 2]["date"]} for m, v in sorted(by_month.items())}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{args.year} at {lat:.5f},{lon:.5f}  tz {tz_name}")
    if target is not None:
        print(f"sun at bearing {target:.0f}° (heading {heading:.0f}° + {args.sun_rel:+.0f}°), elevation {lo:.0f}–{hi:.0f}°")
        print(f"  {len(matches)} of {len(days)} sampled days match")
        for m, v in (out.get("by_month") or {}).items():
            print(f"  {m}: {v['days']} days, around {v['window']} (e.g. {v['example']})")
        if not matches:
            print("  no day in this year puts the sun there within the tolerances; widen --az-tol or --elev, "
                  "or the still's light came from a different latitude/season")
    else:
        for d in days[:4]:
            print(f"  {d['date']}: sunrise {d['sunrise']} (golden to {d['golden_morning_end']}), "
                  f"sunset {d['sunset']} (golden from {d['golden_evening']})")
    print(f"-> {args.out}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    main()
