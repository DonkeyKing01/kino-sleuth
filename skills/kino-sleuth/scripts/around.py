#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow", "numpy", "opencv-python-headless"]
# ///
"""Look beyond the film frame from the panorama matched by reframe.py.

  around.py --pose align.json --setgate setgate.json --out around.json [--sheet around.jpg] [--lang zh]

The JSON plan is offline. Only --sheet requests imagery, from the same panorama ID for every view.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path
from urllib.parse import urlencode

import _vendor


def maps_url(best: dict, view: dict) -> str:
    """Maps URLs use the viewpoint only if the original panorama ID has expired."""
    params = {
        "api": 1, "map_action": "pano", "pano": best["pano_id"],
        "viewpoint": f"{best['lat']:.6f},{best['lon']:.6f}",
        "heading": view["heading"], "pitch": view["pitch"], "fov": min(100, max(10, view["hfov"])),
    }
    return "https://www.google.com/maps/@?" + urlencode(params)


def skipped(reason: str) -> dict:
    return {"status": "skipped", "reason": reason, "views": []}


def plan(pose: dict, gate: dict, lang: str = "en") -> dict:
    """Require explicit access, valid geometry and a true-north bearing before exposing any links."""
    if not isinstance(pose, dict) or pose.get("engine") not in ("gsv", "baidu"):
        return skipped("street_view_required")
    best = pose.get("best")
    if not isinstance(best, dict) or best.get("north_calibrated") is not True:
        return skipped("calibrated_panorama_required")
    # Panorama IDs also become local cache keys in reframe.py.
    pid = best.get("pano_id")
    if not isinstance(pid, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,200}", pid):
        return skipped("invalid_panorama_id")
    if ((pose.get("calibration") or {}).get(pid) or {}).get("usable") is False:
        return skipped("calibrated_panorama_required")
    if not all(type(best.get(k)) in (float, int) and math.isfinite(best[k])
               for k in ("lat", "lon", "heading", "pitch", "hfov")):
        return skipped("incomplete_pose")
    if (abs(best["lat"]) > 90 or abs(best["lon"]) > 180 or abs(best["pitch"]) > 90
            or not 1 <= best["hfov"] <= 120):  # Perspective range supported by reframe.py
        return skipped("invalid_pose")
    normalized = _vendor.normalize_pose(pose)
    if not normalized or normalized["source_kind"] != "street-view":
        return skipped("street_view_required")
    if not _vendor.public_checkin(normalized, gate):
        return skipped("verified_public_pose_required")

    zh = lang == "zh"
    hd, pitch, fov = best["heading"], best["pitch"], best["hfov"]
    views = []
    for key, label, offset, elevation, angle in (
        ("film", "电影方向" if zh else "Film direction", 0, pitch, fov),
        ("left", "左转 90°" if zh else "Left 90°", -90, 0, 90),
        ("right", "右转 90°" if zh else "Right 90°", 90, 0, 90),
        ("behind", "镜头身后" if zh else "Behind the camera", 180, 0, 90),
        ("wide", "超广角" if zh else "Ultra wide", 0, pitch, max(110, fov + 20))):
        view = {"id": key, "label": label, "heading": round((hd + offset) % 360, 2) % 360,
                "pitch": elevation, "hfov": angle}
        if pose["engine"] == "gsv":
            view["url"] = maps_url(best, view)
        views.append(view)
    date = normalized["date"]
    if not date:
        captures = pose.get("captures") or {}
        for cap in [captures.get("current"), *(captures.get("history") or [])]:
            if cap and cap.get("id") == pid and cap.get("date"):
                date = _vendor.fmt_date(cap["date"])
                break
    result = {"status": "ok", "engine": pose["engine"], "pano_id": pid, "date": date or None, "views": views}
    if pose["engine"] == "gsv":
        result["link_note"] = ("地图视角范围为 10° 至 100°。原全景失效时，链接可能打开附近其他日期的街景。"
                               if zh else "Maps limits FOV to 10–100°. Expired IDs may open a nearby capture from another date.")
    return result


def render_sheet(pose: dict, result: dict, path: Path, lang: str, proxy: str | None) -> None:
    """Prepare once, then project all five angles. Keep historic IDs even if tiles are missing."""
    from PIL import Image, ImageDraw

    import reframe

    b = pose["best"]
    pano = {"id": b["pano_id"], "lat": b["lat"], "lon": b["lon"], "date": result["date"]}
    cache = _vendor.cache_dir("gsv")
    # Reuse the high-resolution winning panorama already cached by reframe.py align.
    # Old Google captures can have a tiny black placeholder at a missing zoom.
    hires = (cache / f"{pano['id']}_z4" if result["engine"] == "gsv"
             else cache / "baidu" / f"{pano['id']}_bz5") / "pano.jpg"
    zoom = 4 if hires.is_file() and hires.stat().st_size > 20000 else 3
    source = reframe.make_source(result["engine"], b["lat"], b["lon"], proxy, cache, zoom=zoom)
    kept, dropped = source.prepare([pano], allow_uncalibrated=False)
    if dropped or (not kept and result["engine"] != "gsv"):
        raise RuntimeError("Panorama unavailable or north calibration failed")

    zh = lang == "zh"
    views = {v["id"]: v for v in result["views"]}
    sw, sh = pose.get("still_size") or (16, 9)
    # Both front views share a projection centre and aspect, so the frame corners are exact.
    front_h = round(792 / max(1.0, min(3.0, sw / sh)))
    lower_y = front_h + 176
    canvas = Image.new("RGB", (1680, lower_y + 408), "#10171C")
    draw = ImageDraw.Draw(canvas)
    title, label, small = (_vendor.font(sz) for sz in (44, 27, 21))
    gold, light, muted = "#FFD16D", "#F1F4F4", "#ACC1C8"
    if not result["date"] and pano.get("date"):
        result["date"] = _vendor.fmt_date(pano["date"])
    date = result["date"] or ("日期未知" if zh else "Date unknown")
    provider = "Google Street View" if result["engine"] == "gsv" else ("百度街景" if zh else "Baidu Panoramas")
    draw.text((40, 55), "镜头之外" if zh else "Beyond the frame", font=title, fill=light, anchor="lm")
    draw.text((1640, 55), f"{provider}   /   {date}", font=label, fill=muted, anchor="rm")

    def panel(key: str, x: int, y: int, w: int, h: int) -> None:
        v = views[key]
        angles = v["heading"], v["pitch"], v["hfov"]
        if kept:
            # Supersample local wide views to preserve lettering and thin building edges.
            scale = 2 if zoom == 4 and pano["id"] in source.equis else 1
            bgr = source.view(pano, *angles, w * scale, h * scale)
            image = Image.fromarray(bgr[:, :, ::-1])
            if scale > 1:
                image = image.resize((w, h), Image.LANCZOS)
        else:
            # Historic Google captures may still serve compass-aligned thumbnails.
            image = reframe.gsv.render(pano["id"], *angles, w, h, proxy, cache)
        if image.size != (w, h) or all(lo == hi for lo, hi in image.getextrema()):
            raise RuntimeError("Empty or incomplete panorama view")
        canvas.paste(image, (x, y))
        if key == "wide":
            ratio = math.tan(math.radians(b["hfov"]) / 2) / math.tan(math.radians(v["hfov"]) / 2)
            dx, dy = round(w * (1 - ratio) / 2), round(h * (1 - ratio) / 2)
            draw.rectangle((x + dx, y + dy, x + w - dx - 1, y + h - dy - 1), outline=gold, width=3)
        draw.text((x, y + h + 29), v["label"], font=label, fill=gold if key == "film" else light, anchor="lm")
        detail = f"{v['heading']:g}°    /    {v['hfov']:g}°"
        draw.text((x + w, y + h + 29), detail, font=small, fill=muted, anchor="rm")

    panel("film", 40, 108, 792, front_h)
    panel("wide", 848, 108, 792, front_h)
    for i, key in enumerate(("left", "behind", "right")):
        panel(key, 40 + 540 * i, lower_y, 520, 292)
    draw.line((40, lower_y + 352, 1640, lower_y + 352), fill="#334149", width=1)
    note = ("金框标出电影画面的大致取景范围。五个视角均来自同一幅街景全景。" if zh else
            "Gold outlines the estimated film framing. All five views use the same street panorama.")
    draw.text((40, lower_y + 380), note, font=small, fill=muted, anchor="lm")
    draw.text((1640, lower_y + 380), "方位角 / 水平视场角" if zh else "Bearing / horizontal FOV",
              font=small, fill=muted, anchor="rm")
    path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(path, quality=93)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pose", type=Path, required=True, help="reframe.py align.json")
    parser.add_argument("--setgate", type=Path, required=True, help="setgate.json for the same still")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--sheet", type=Path, help="optional local JPG or PNG, may fetch panorama tiles")
    parser.add_argument("--lang", choices=["en", "zh"], default="en")
    parser.add_argument("--proxy", help=_vendor.PROXY_HELP)
    args = parser.parse_args()
    try:
        pose = json.loads(args.pose.read_text(encoding="utf-8"))
        gate = json.loads(args.setgate.read_text(encoding="utf-8"))
        result = plan(pose, gate, args.lang)
    except (OSError, ValueError, TypeError, AttributeError, OverflowError):
        result = skipped("missing_or_invalid_input")
    if args.sheet and result["status"] == "ok":
        try:
            render_sheet(pose, result, args.sheet, args.lang, args.proxy)
            result["sheet"] = str(args.sheet)
        except Exception as exc:  # Keep the offline plan if the imagery service is unavailable.
            result["sheet_error"] = str(exc)
            print(f"  sheet unavailable: {exc}", file=sys.stderr)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{result.get('reason', result['status'])} -> {args.out}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    main()
