#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///
"""Tier-3 confirmed filming-site resolver and pinner (no API key, no account).

Used when a film's real-world filming venue is confirmed by production records, official addresses,
or field documentation, yet pixel-level camera alignment (reframe.py / pose.py) cannot lock — for
example because the scenery was rebuilt decades ago, street view cannot drive onto a railway platform
or interior, or the still is a tight character shot against the sea or foliage.

  site.py resolve "大里車站 宜蘭" [--country tw] [--city 宜蘭] [--limit 8] [--budget 20] [--out candidates.json]
  site.py pin --at 24.96678,121.92252 --name "大里车站临海月台" \
      --address "台湾宜兰县头城镇滨海路六段 326 号" --radius 60 \
      [--heading 115 | --look-toward 24.9660,121.9260] \
      --source "OSM 坐标 + 台铁实址 + 影迷实地考证" \
      --reason "1989 年木栅栏已改建为砌墙，且月台无街景车覆盖" \
      --out site.json

Every coordinate still comes from a verifiable command (OSM Nominatim, optional mainland 360 Maps,
or satellite-checked OSM/Wikidata coordinates), and --look-toward computes approximate bearing via
geo.bearing() instead of hand-guessing.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _vendor  # noqa: E402
import geo  # noqa: E402  (vendored)
import poi  # noqa: E402  (vendored)

NOMINATIM = "https://nominatim.openstreetmap.org/search"


STATION_SUFFIX_RE = re.compile(r"(?:火)?(?:車|车)站|駅")


def _nominatim_queries(query: str, city: str | None) -> list[str]:
    """Expand CJK station suffixes (車站/车站/駅) because OSM often tags Taiwan/CJK stations without the suffix."""
    base = f"{query} {city}".strip() if city else query.strip()
    out = [base]
    if STATION_SUFFIX_RE.search(query):
        alt = re.sub(r"\s+", " ", STATION_SUFFIX_RE.sub(" station ", query)).strip()
        alt_full = f"{alt} {city}".strip() if city else alt
        if alt_full and alt_full not in out:
            out.append(alt_full)
        stripped = re.sub(r"\s+", " ", STATION_SUFFIX_RE.sub(" ", query)).strip()
        rail_full = f"{stripped} railway station {city or ''}".strip()
        if rail_full and rail_full not in out:
            out.append(rail_full)
    return out


NOMINATIM_SAR_BBOX = {
    # OSM Nominatim indexes Hong Kong & Macau under country_code=cn; restrict via bounded viewbox + address filter.
    "hk": (22.14, 113.82, 22.56, 114.45),
    "mo": (22.10, 113.52, 22.22, 113.60),
}
NOMINATIM_SAR_TOKENS = {
    "hk": ("香港", "hong kong"),
    "mo": ("澳門", "澳门", "macau", "macao"),
}


_last_nom = 0.0


def _nominatim_params(q_text: str, country: str | None, bbox: str | None, limit: int) -> dict[str, str | int]:
    params: dict[str, str | int] = {
        "q": q_text,
        "format": "jsonv2",
        "addressdetails": 1,
        "limit": max(1, min(20, limit)),
        "accept-language": "zh-HK,zh-TW,zh-CN,zh,en",
    }
    cc = (country or "").strip().lower()
    if cc in NOMINATIM_SAR_BBOX:
        params["countrycodes"] = "cn"
        if not bbox:
            s, w, n, e = NOMINATIM_SAR_BBOX[cc]
            params["viewbox"] = f"{w},{n},{e},{s}"
            params["bounded"] = 1
    elif cc:
        params["countrycodes"] = cc
    if bbox:
        s, w, n, e = (float(x.strip()) for x in bbox.split(","))
        params["viewbox"] = f"{w},{n},{e},{s}"
        params["bounded"] = 1
    return params


def _resolve_json(url: str, proxy: str | None, timeout: int, deadline: float | None):
    """Keep curl, urllib fallback and retry delays inside the same source deadline."""
    if deadline is not None and deadline - time.monotonic() < 0.01:
        raise TimeoutError("site lookup budget spent")
    return _vendor.http_json(url, proxy=proxy, timeout=timeout, headers={"User-Agent": _vendor.WIKI_UA},
                             retries=1 if deadline is None else 0, deadline=deadline)


def search_nominatim(query: str, city: str | None = None, country: str | None = None,
                     bbox: str | None = None, limit: int = 8, proxy: str | None = None,
                     *, deadline: float | None = None) -> list[dict]:
    """Query OSM Nominatim globally without Han-script China hijacking; preserves local + English names."""
    global _last_nom
    out: list[dict] = []
    seen_osm: set[tuple] = set()
    cc_low = (country or "").strip().lower()
    q_list = _nominatim_queries(query, city)
    # For HK/Macau, also prepare a region-qualified fallback in case Shenzhen items fill the top limit on bare queries
    sar_fallback: list[str] = []
    if cc_low in NOMINATIM_SAR_TOKENS:
        sar_word = "香港" if cc_low == "hk" else "澳門"
        for q_t in q_list:
            if not any(tok in q_t.lower() for tok in NOMINATIM_SAR_TOKENS[cc_low]):
                sar_fallback.append(f"{q_t} {sar_word}")

    def _run_batch(batch: list[str]) -> None:
        nonlocal out
        global _last_nom
        for q_text in batch:
            gap = 1.1 - (time.monotonic() - _last_nom)
            if deadline is not None and time.monotonic() + max(0, gap) >= deadline:
                return
            if gap > 0:
                time.sleep(gap)
            _last_nom = time.monotonic()
            params = _nominatim_params(q_text, country, bbox, limit)
            url = f"{NOMINATIM}?{urllib.parse.urlencode(params)}"
            try:
                data = _resolve_json(url, proxy, 30, deadline)
            except Exception:  # noqa: BLE001
                continue
            if not isinstance(data, list):
                continue
            for p in data:
                if p.get("lat") is None or p.get("lon") is None:
                    continue
                key = (p.get("osm_type"), p.get("osm_id"))
                if key in seen_osm and key != (None, None):
                    continue
                disp = p.get("display_name", "")
                if cc_low in NOMINATIM_SAR_TOKENS:
                    dl = disp.lower()
                    if not any(tok in dl for tok in NOMINATIM_SAR_TOKENS[cc_low]):
                        continue
                seen_osm.add(key)
                lat, lon = round(float(p["lat"]), 6), round(float(p["lon"]), 6)
                name = p.get("name") or disp.split(",")[0].strip()
                out.append({
                    "src": "osm",
                    "name": name,
                    "address": disp,
                    "type": f"{p.get('category', '')}/{p.get('type', '')}".strip("/"),
                    "osm_type": p.get("osm_type"),
                    "osm_id": p.get("osm_id"),
                    "wgs": [lat, lon],
                })

    _run_batch(q_list)
    if not out and sar_fallback:
        _run_batch(sar_fallback)
    return out


COUNTRY_HINTS = {
    "tw": ("台灣", "Taiwan"), "hk": ("香港", "Hong Kong"), "mo": ("澳門", "Macau"),
    "jp": ("日本", "Japan"), "cn": ("中国", "China"), "kr": ("韩国", "South Korea"),
    "us": ("美国", "United States"), "gb": ("英国", "United Kingdom"), "uk": ("英国", "United Kingdom"),
    "fr": ("法国", "France"), "it": ("意大利", "Italy"), "de": ("德国", "Germany"),
}


def _wd_p625_coords(qids: list[str], proxy: str | None = None, *, deadline: float | None = None) -> dict[str, list[float]]:
    """Batch-fetch P625 coordinates from Wikidata for Wikipedia pages that omit prop=coordinates."""
    clean = [q for q in dict.fromkeys(qids) if q]
    if not clean:
        return {}
    url = f"https://www.wikidata.org/w/api.php?action=wbgetentities&ids={'|'.join(clean[:20])}&props=claims&format=json"
    try:
        data = _resolve_json(url, proxy, 20, deadline)
    except Exception:  # noqa: BLE001
        return {}
    out: dict[str, list[float]] = {}
    for q, ent in (data.get("entities") or {}).items():
        for c in (ent.get("claims") or {}).get("P625") or []:
            dv = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
            if isinstance(dv, dict) and dv.get("latitude") is not None and dv.get("longitude") is not None:
                out[q] = [round(float(dv["latitude"]), 6), round(float(dv["longitude"]), 6)]
                break
    return out


def search_wiki_coords(query: str, limit: int = 5, proxy: str | None = None, country: str | None = None,
                       *, deadline: float | None = None, exact_title: str | None = None) -> list[dict]:
    """Companion geocoordinate lookup via Wikipedia + Wikidata P625 (excels at CJK stations & landmarks)."""
    has_cjk = any("\u4e00" <= ch <= "\u9fff" for ch in query)
    langs = ("zh", "en") if has_cjk else ("en", "zh")
    cc = (country or "").strip().lower()
    core_tokens = [t.lower() for t in re.split(r"\s+", STATION_SUFFIX_RE.sub("", query)) if len(t) >= 2]
    out: list[dict] = []
    lookups = [(lang, False) for lang in langs]
    if deadline is not None and has_cjk and cc in NOMINATIM_SAR_BBOX:
        lookups.insert(0, ("zh", True))  # exact title before broad search in Hong Kong/Macau
    for lang, direct in lookups:
        cutoff = deadline
        if direct:
            now = time.monotonic()
            cutoff = now + (deadline - now) / 2  # reserve time for a search if the title is ambiguous
        hint = COUNTRY_HINTS.get(cc, ("", ""))[0 if lang == "zh" else 1]
        q_str = f"{query.strip()} {hint}".strip() if (hint and hint not in query) else query.strip()
        params = {
            "action": "query", "generator": "search", "gsrsearch": q_str, "redirects": 1,
            "gsrlimit": max(1, min(8, limit + 3)), "prop": "coordinates|pageprops|description",
            "ppprop": "wikibase_item", "format": "json",
        }
        if direct:
            params = {"action": "query", "titles": (exact_title or query).strip(), "redirects": 1,
                      "prop": params["prop"], "ppprop": "wikibase_item", "format": "json"}
        url = f"https://{lang}.wikipedia.org/w/api.php?{urllib.parse.urlencode(params)}"
        try:
            data = _resolve_json(url, proxy, 20, cutoff)
        except Exception:  # noqa: BLE001
            continue
        pages = sorted(((data.get("query") or {}).get("pages") or {}).values(), key=lambda x: x.get("index", 999))
        missing_qids = [
            (pg.get("pageprops") or {}).get("wikibase_item", "")
            for pg in pages if not pg.get("coordinates") and (pg.get("pageprops") or {}).get("wikibase_item")
        ]
        wd_coords = _wd_p625_coords(missing_qids, proxy=proxy, deadline=cutoff) if missing_qids else {}
        lang_hits: list[dict] = []
        for pg in pages:
            title = pg.get("title", "")
            coords = pg.get("coordinates") or []
            if coords:
                wgs = [round(float(coords[0]["lat"]), 6), round(float(coords[0]["lon"]), 6)]
            else:
                qid = (pg.get("pageprops") or {}).get("wikibase_item", "")
                if qid not in wd_coords:
                    continue
                wgs = wd_coords[qid]
            if deadline is not None and cc in NOMINATIM_SAR_BBOX:
                south, west, north, east = NOMINATIM_SAR_BBOX[cc]
                if not (south <= wgs[0] <= north and west <= wgs[1] <= east):
                    continue
            title_match = direct or not core_tokens or any(tok in title.lower() for tok in core_tokens)
            lang_hits.append({
                "src": f"wiki-{lang}",
                "name": title,
                "address": pg.get("description") or f"https://{lang}.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}",
                "type": "wikipedia/geo",
                "wgs": wgs,
                "_title_match": title_match,
            })
        # Put direct title matches ahead of generic background pages (e.g. city articles)
        lang_hits.sort(key=lambda r: (0 if r["_title_match"] else 1))
        out.extend(lang_hits)
        if any(r["_title_match"] for r in lang_hits):
            break
    for r in out:
        r.pop("_title_match", None)
    return out[:max(1, limit)]


def _so_rows(args: argparse.Namespace, deadline: float | None) -> list[dict]:
    if deadline is None:
        return poi.search_so(args.query, args.city, args.limit, proxy=args.proxy)[0]
    # The vendored client has a fixed 25s timeout. Use its endpoint with the remaining budget.
    params = {"keyword": args.query, "batch": 1, "number": args.limit, "ext": 1, "sid": 1000}
    if args.city:
        params["cityname"] = args.city
    url = "https://restapi.map.so.com/newapi?" + urllib.parse.urlencode(params)
    data = _vendor.http_json(url, proxy=args.proxy, timeout=25, retries=0, deadline=deadline)
    return [{**p, "type": p.get("cat_new_name") or p.get("type", ""),
             "wgs": [round(v, 6) for v in geo.gcj2wgs(float(p["y"]), float(p["x"]))]}
            for p in data.get("poi") or [] if p.get("x") and p.get("y")]


def cmd_resolve(args: argparse.Namespace) -> None:
    rows: list[dict] = []
    budget = getattr(args, "budget", None)
    use_so = args.include_so or (args.country or "").strip().lower() == "cn"
    deadline = osm_end = wiki_end = None
    if budget is not None:
        if not math.isfinite(budget) or budget <= 0:
            raise SystemExit("--budget must be a positive finite number of seconds")
        start = time.monotonic()
        deadline = start + budget
        # Share the budget across enabled sources. Unused time carries to the next source.
        wiki_end = start + budget * (2 / 3 if use_so else 1)
        osm_end = start + budget / (1 + int(not args.bbox) + int(use_so))
    try:
        rows.extend(search_nominatim(args.query, args.city, args.country, args.bbox, args.limit, args.proxy,
                                     deadline=osm_end))
    except Exception as e:  # noqa: BLE001
        print(f"  OSM Nominatim error: {e}", file=sys.stderr)
    if not args.bbox:
        try:
            rows.extend(search_wiki_coords(f"{args.query} {args.city or ''}".strip(), limit=min(5, args.limit),
                                           proxy=args.proxy, country=args.country, deadline=wiki_end, exact_title=args.query))
        except Exception as e:  # noqa: BLE001
            print(f"  Wikipedia geo error: {e}", file=sys.stderr)

    # Only query mainland 360 Maps when explicitly requested (country=cn or --include-so),
    # preventing Han-character queries in Taiwan/Hong Kong/Macau/Japan from being hijacked.
    if use_so and (deadline is None or time.monotonic() < deadline):
        try:
            for r in _so_rows(args, deadline):
                rows.append({
                    "src": "so",
                    "name": r.get("name", ""),
                    "address": " ".join(x for x in (r.get("city"), r.get("area"), r.get("address")) if x),
                    "type": r.get("type", ""),
                    "wgs": r["wgs"],
                })
        except Exception as e:  # noqa: BLE001
            print(f"  360 Maps error: {e}", file=sys.stderr)

    uniq: list[dict] = []
    for r in rows:
        if any(geo.distance(r["wgs"], u["wgs"]) < 120 and (r["name"] in u["name"] or u["name"] in r["name"]) for u in uniq):
            continue
        uniq.append(r)

    print(f"{len(uniq)} site candidate(s) (WGS84) for {args.query!r}:")
    pts: dict[str, list[float]] = {}
    for i, r in enumerate(uniq, 1):
        label = f"{i:02d} {r['name']}".strip()
        pts[label] = r["wgs"]
        print(f"  {label}  {r['wgs'][0]:.6f},{r['wgs'][1]:.6f}  [{r['src']}] {r['type']}  {r['address'][:90]}")

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(pts, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"-> {args.out} (tiles.py / board.py points format)")
    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps({"query": args.query, "candidates": uniq}, ensure_ascii=False, indent=1),
                                 encoding="utf-8")
        print(f"-> {args.json_out}")
    if not uniq:
        if deadline is not None and deadline - time.monotonic() < 0.01:
            raise SystemExit("no site candidates before the lookup budget expired. Try a larger --budget.")
        raise SystemExit("no site candidates found; try a broader spelling, omit --bbox, or query vendor/geo-sleuth/scripts/osm.py")


def cmd_pin(args: argparse.Namespace) -> None:
    lat, lon = _vendor.parse_latlon(args.at)
    if args.radius <= 0:
        raise SystemExit("--radius must be positive (in metres)")
    heading = None
    look_toward = None
    if args.look_toward:
        tlat, tlon = _vendor.parse_latlon(args.look_toward)
        if geo.distance((lat, lon), (tlat, tlon)) < 1.0:
            raise SystemExit("--look-toward is identical to --at; pick a point further along the line of sight")
        heading = round(geo.bearing((lat, lon), (tlat, tlon)) % 360.0, 1)
        look_toward = [round(tlat, 6), round(tlon, 6)]
    elif args.heading is not None:
        heading = round(args.heading % 360.0, 1)

    out = {
        "source_kind": "site",
        "precision_level": "site",
        "verified": True,
        "place_name": args.name.strip(),
        "address": (args.address or "").strip(),
        "lat": round(lat, 6),
        "lon": round(lon, 6),
        "radius_m": round(float(args.radius), 1),
        "heading": heading,
        "heading_approx": heading is not None,
        "hfov": round(float(args.hfov), 1),
        "look_toward": look_toward,
        "evidence_source": (args.source or "").strip(),
        "why_site_only": (args.reason or "").strip(),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    hd_str = f"  approx heading {heading:.0f}°" + (f" (toward {look_toward[0]},{look_toward[1]})" if look_toward else "") if heading is not None else "  heading: on-site"
    print(f"site pin: {out['place_name'] or '(unnamed)'}  {out['lat']:.6f}, {out['lon']:.6f}  ±{out['radius_m']:.0f} m{hd_str}")
    if out["address"]:
        print(f"  address: {out['address']}")
    if out["evidence_source"]:
        print(f"  source:  {out['evidence_source']}")
    if out["why_site_only"]:
        print(f"  note:    {out['why_site_only']}")
    print(f"-> {args.out}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    r = sub.add_parser("resolve", help="geocode a confirmed filming venue via OSM Nominatim (+ optional mainland 360 Maps)")
    r.add_argument("query", help="venue name or address, e.g. '大里車站 宜蘭'")
    r.add_argument("--city", help="optional city/county qualifier")
    r.add_argument("--country", help="ISO 3166-1 alpha-2 country code (e.g. tw, hk, jp, us, cn)")
    r.add_argument("--bbox", help="optional s,w,n,e bounding box to restrict Nominatim")
    r.add_argument("--include-so", action="store_true", help="also query mainland 360 Maps (auto-enabled for --country cn)")
    r.add_argument("--limit", type=int, default=8)
    r.add_argument("--budget", type=float, help="total seconds shared across geocoding providers")
    r.add_argument("--proxy", default=None, help=_vendor.PROXY_HELP)
    r.add_argument("--out", type=Path, help="write {name: [lat, lon]} JSON for tiles.py / board.py")
    r.add_argument("--json-out", type=Path, help="write full candidate metadata JSON")

    p = sub.add_parser("pin", help="record a verified site-level filming location (Tier 3) as site.json")
    p.add_argument("--at", required=True, help="verified venue WGS84 lat,lon (from resolve, osm.py, Wikidata, or satellite check)")
    p.add_argument("--name", required=True, help="short venue name, e.g. '大里车站临海月台'")
    p.add_argument("--address", default="", help="official or postal address if known")
    p.add_argument("--radius", type=float, default=60.0, help="site-level uncertainty radius in metres (e.g. 50 for a platform, 150 for a park)")
    p.add_argument("--heading", type=float, default=None, help="optional approximate viewing bearing in degrees (0=N, 90=E)")
    p.add_argument("--look-toward", default=None, help="optional lat,lon along the scene's sightline; computes approximate heading via geo.bearing()")
    p.add_argument("--hfov", type=float, default=65.0, help="approximate horizontal field of view for optional direction arc (default 65)")
    p.add_argument("--source", required=True, help="concise provenance of the site coordinates (e.g. 'OSM 坐标 + 台铁实址 + 维基考证')")
    p.add_argument("--reason", default="", help="why pixel-level pose could not lock (e.g. '木栅栏已于 2003 年前改建，且月台无街景覆盖')")
    p.add_argument("--out", type=Path, required=True)

    args = ap.parse_args(_vendor.neg_coords(sys.argv[1:]))
    if args.cmd == "resolve":
        cmd_resolve(args)
    else:
        cmd_pin(args)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    main()
