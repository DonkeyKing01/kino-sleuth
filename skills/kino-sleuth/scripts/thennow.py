#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow", "numpy", "opencv-python-headless"]
# ///
"""Then and now: compare a movie still against historical and current street-view captures at the solved pose,
or against a modern ground-level reference photo when street view does not cover the spot.

Street-view mode (requires a solved align.json with >= 15 inliers):
  thennow.py STILL --pose align.json [--film-year 1994] --out thennow.json [--zoom 3] [--width 1280]

Reference-photo mode (for pedestrian areas, steps, gardens, or sites without street view):
  thennow.py STILL --now-photo today.jpg [--still-json still.json] [--now-date 2026-05]
             [--now-source "Wikimedia Commons"] [--film-year 1953] --out thennow.json

Writes thennow.json, thennow.png (lossless comparison sheet), now_view.jpg, and (when available) then_view.jpg
and change_map.jpg.

"then" is the capture closest to the filming year, not the filming year itself: street view rarely
reaches back that far. Capture dates and gaps are always printed on the sheet and saved in the JSON.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _vendor  # noqa: E402
import baidu_pano  # noqa: E402  (vendored)
import geo  # noqa: E402  (vendored)
import gsv  # noqa: E402  (vendored)
import reframe  # noqa: E402


def year_of(date: str | None) -> int | None:
    try:
        return int(str(date)[:4])
    except (TypeError, ValueError):
        return None


def _dedupe_captures(caps: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out: list[dict] = []
    for c in caps:
        cid = c.get("id")
        if not cid or cid in seen:
            continue
        seen.add(cid)
        out.append(c)
    return out


def pick_captures(pose: dict, film_year: int | None, radius: float, proxy: str | None) -> dict:
    """Current capture plus the historical capture closest to the filming year (guaranteed distinct from now)."""
    b = pose["best"]
    here = (b["lat"], b["lon"])
    captures: list[dict] = []
    note = ""
    address = pose.get("search", {}).get("address", "")

    if pose.get("engine") == "baidu":
        inf = None
        try:
            inf = baidu_pano.info(b["pano_id"], proxy)
        except Exception as e:  # noqa: BLE001
            stored = pose.get("captures") or {}
            if stored.get("current") or stored.get("history"):
                cur = stored.get("current")
                if cur:
                    captures.append({"id": cur["id"], "wgs": cur["wgs"], "date": _vendor.fmt_date(cur.get("date")),
                                     "kind": "current", "dist_m": round(geo.distance(here, tuple(cur["wgs"])), 1)})
                for h in stored.get("history", []):
                    captures.append({"id": h["id"], "wgs": h["wgs"], "date": _vendor.fmt_date(h.get("date")),
                                     "kind": "history", "dist_m": round(geo.distance(here, tuple(h["wgs"])), 1)})
                note = f"Baidu panorama info failed ({str(e)[:80]}); captures come from the solve"
            else:
                return {"error": f"Baidu panorama info failed: {e}"}
        if inf:
            captures.append({"id": inf["id"], "wgs": inf["wgs"], "date": _vendor.fmt_date(inf.get("date")),
                             "kind": "current", "dist_m": round(geo.distance(here, tuple(inf["wgs"])), 1)})
            for tid in (inf.get("timeline") or [])[:12]:
                if not tid or tid == inf["id"]:
                    continue
                try:
                    t = baidu_pano.info(tid, proxy)
                except Exception:  # noqa: BLE001
                    continue
                captures.append({"id": t["id"], "wgs": t["wgs"], "date": _vendor.fmt_date(t.get("date")),
                                 "kind": "history", "dist_m": round(geo.distance(here, tuple(t["wgs"])), 1)})
    else:
        res = None
        try:
            res = gsv.near(b["lat"], b["lon"], radius, proxy)
        except gsv.ServiceError as e:
            stored = pose.get("captures") or {}
            if stored.get("history") or stored.get("current"):
                cur = stored.get("current") or {}
                if cur and cur.get("id"):
                    captures.append({"id": cur["id"], "wgs": cur["wgs"], "date": _vendor.fmt_date(cur.get("date")),
                                     "kind": "current", "dist_m": round(geo.distance(here, tuple(cur["wgs"])), 1)})
                for h in stored.get("history", []):
                    if h.get("id"):
                        captures.append({"id": h["id"], "wgs": h["wgs"], "date": _vendor.fmt_date(h.get("date")),
                                         "kind": "history", "dist_m": round(geo.distance(here, tuple(h["wgs"])), 1)})
                note = f"the metadata endpoint failed ({str(e)[:80]}); the captures come from the solve"
            else:
                captures.append({"id": b["pano_id"], "wgs": [b["lat"], b["lon"]],
                                 "date": _vendor.fmt_date(b.get("date")) or None,
                                 "kind": "current", "dist_m": 0.0})
                note = ("the metadata endpoint failed and the solve recorded no captures: this sheet shows the "
                        "panorama the pose was solved on, and no other capture could be listed")
        if res is None and not captures:
            return {"error": f"no panorama within {radius:.0f} m of the solved position"}
        if isinstance(res, dict):
            captures.append({"id": res["id"], "wgs": res["wgs"], "date": _vendor.fmt_date(res.get("date")),
                             "kind": "current", "dist_m": round(geo.distance(here, tuple(res["wgs"])), 1)})
            for h in res.get("history", []):
                captures.append({"id": h["id"], "wgs": h["wgs"], "date": _vendor.fmt_date(h.get("date")),
                                 "kind": "history", "dist_m": round(geo.distance(here, tuple(h["wgs"])), 1)})
            address = res.get("address") or address

    captures = _dedupe_captures(captures)
    if not captures:
        return {"error": "no captures available for this pose"}
    dates = sorted({c["date"] for c in captures if c.get("date")})
    # Pick the latest dated capture (or current) as "now".
    dated = [c for c in captures if c.get("date")]
    now = max(dated, key=lambda c: c["date"]) if dated else captures[0]
    others = [c for c in captures if c["id"] != now["id"]]
    then = None
    if others:
        if film_year:
            then = min(others, key=lambda c: (abs((year_of(c.get("date")) or 9999) - film_year),
                                              (year_of(c.get("date")) or 0) > film_year))
        else:
            then = min(others, key=lambda c: c.get("date") or "9999")
    return {"captures": captures, "now": now, "then": then, "dates": dates, "address": address, "note": note}


def capture_view(cap: dict, engine: str, proxy: str | None, cache: Path, zoom: int):
    """Prepare a standalone panorama source for one capture so equirectangular tiles and north offsets are ready."""
    source = reframe.make_source(engine, cap["wgs"][0], cap["wgs"][1], proxy, cache, zoom)
    pano = {"id": cap["id"], "lat": cap["wgs"][0], "lon": cap["wgs"][1], "date": cap.get("date") or ""}
    kept, _ = source.prepare([pano], allow_uncalibrated=True)
    if not kept:
        raise RuntimeError(f"failed to prepare panorama {cap['id']} ({cap.get('date') or '?'})")
    cal = (getattr(source, "cals", {}) or {}).get(cap["id"], {})
    north_ok = bool(cal.get("usable", engine != "gsv"))
    return source, kept[0], cal, north_ok


def h_of(still: reframe.Still, width: int) -> int:
    return int(round(width * still.size[1] / still.size[0]))


def realign(still: reframe.Still, source, pano: dict, cap: dict, pose: dict, workers: int, width: int,
            window: float, north_ok: bool) -> dict:
    """Re-solve heading, pitch and field of view for one capture inside a window around the solved pose.

    When the capture's compass north is calibrated (current captures, Baidu captures, or Google historical
    captures whose reference-render calibration agreed), the search stays within ±window degrees of the
    solved heading and runs a fast 8-heading full-turn check for best_any_heading. When north is unknown
    (an uncalibrated historical Google capture), a 360° tangent sweep finds the view directly.
    """
    b = pose["best"]
    score_w = min(640, width)

    def sweep(headings, pitches, fovs):
        return reframe.search(still, source, [pano], [float(x) for x in headings], [float(x) for x in fovs],
                              [float(x) for x in pitches], workers, score_w)

    if north_ok:
        coarse = sweep(np.arange(b["heading"] - window, b["heading"] + window + 0.1, 4.0),
                       np.arange(b["pitch"] - 6, b["pitch"] + 6.1, 3.0),
                       [b["hfov"] * k for k in (0.85, 1.0, 1.15)])
        best = reframe._h_step(still, source, coarse[0], score_w)
        win = reframe.polish(still, source, best, workers, score_w)
        any_rows, _ = reframe.tangent_coarse(still, source, [pano], [i * 45.0 for i in range(8)],
                                             [round(b["pitch"], 1)], workers, score_w, tangent_fov=90.0, tangent_w=800)
        anywhere = any_rows[0] if (any_rows and any_rows[0]["inliers"] > win["inliers"]) else win
    else:
        any_rows, _ = reframe.tangent_coarse(still, source, [pano], [i * 45.0 for i in range(8)],
                                             [round(b["pitch"], 1)], workers, score_w, tangent_fov=90.0, tangent_w=960)
        if not any_rows:
            raise RuntimeError(f"tangent search produced no views for {cap['id']}")
        refined = reframe.refine(still, source, any_rows, workers, score_w, keep=1)
        win = reframe.polish(still, source, refined[0], workers, score_w)
        anywhere = win

    off_deg = abs(((anywhere["heading"] - win["heading"] + 180.0) % 360.0) - 180.0)
    win_any = {"heading": round(anywhere["heading"], 1), "inliers": anywhere["inliers"],
               "off_by_deg": round(off_deg, 1)}
    view = source.high_res_view(pano, win["heading"], win["pitch"], win["hfov"], width, h_of(still, width))
    return {"id": cap["id"], "date": cap.get("date"), "lat": cap["wgs"][0], "lon": cap["wgs"][1],
            "dist_from_pose_m": cap.get("dist_m"), "heading": round(win["heading"], 1),
            "pitch": round(win["pitch"], 1), "hfov": round(win["hfov"], 1), "inliers": win["inliers"],
            "matches": win["matches"], "spread": round(win["spread"], 3), "zoom": round(win["zoom"], 3),
            "roll": round(win["roll"], 1), "best_any_heading": win_any, "north_calibrated": north_ok,
            "view": view}


def pair_inliers(a: np.ndarray, b: np.ndarray, sift_backend: str = "auto") -> tuple[int, np.ndarray | None]:
    """RootSIFT + RANSAC between two views of the same place; returns validated inliers and homography a->b."""
    s = cv2.SIFT_create(nfeatures=3000)
    ga, gb = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY), cv2.cvtColor(b, cv2.COLOR_BGR2GRAY)
    ka, da = s.detectAndCompute(ga, None)
    kb, db = s.detectAndCompute(gb, None)
    da, db = reframe._rootsift(da), reframe._rootsift(db)
    if da is None or db is None or len(ka) < 8 or len(kb) < 8:
        return 0, None
    good = reframe._ratio_pairs(da, db, cv2.BFMatcher(cv2.NORM_L2), reframe._use_blas(sift_backend))
    if len(good) < 8:
        return 0, None
    src = np.float32([ka[i].pt for i, _ in good])
    dst = np.float32([kb[j].pt for _, j in good])
    H, inl = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
    if H is None or inl is None:
        return 0, None
    mask = inl.ravel().astype(bool)
    n = int(mask.sum())
    if n < 4:
        return n, None
    orient = float(np.linalg.det(H)) * (src[mask] @ H[2, :2] + H[2, 2])
    if not np.all(np.isfinite(orient) & (orient > 0)):
        return 0, None
    return n, H


def change_map(then: np.ndarray, now: np.ndarray, H: np.ndarray | None) -> tuple[np.ndarray, float]:
    """Where the structure differs between the two captures: a heat overlay on the newer view.

    Out-of-bounds pixels produced by perspective warping are eroded and excluded so warp borders
    never trigger false red stripes.
    """
    h, w = now.shape[:2]
    if H is not None:
        warped = cv2.warpPerspective(then, H, (w, h))
        ones = np.full(then.shape[:2], 255, dtype=np.uint8)
        valid = cv2.warpPerspective(ones, H, (w, h)) > 200
    else:
        warped = then
        # A saturated channel sum has the same > 5 test without two uint64 images.
        channel_sum = np.ones((1, 3), dtype=np.float32)
        valid = (cv2.transform(now, channel_sum) > 5) & (cv2.transform(then, channel_sum) > 5)
    # Erode valid mask to suppress Sobel/blur bleeding from the warp boundary.
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (19, 19))
    valid = cv2.erode(valid.view(np.uint8), k) > 0

    def edges(img):
        g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
        g = cv2.GaussianBlur(g, (0, 0), 1.2)
        return np.hypot(cv2.Sobel(g, cv2.CV_32F, 1, 0), cv2.Sobel(g, cv2.CV_32F, 0, 1))

    if not valid.any():
        return now.copy(), 0.0
    d = edges(warped)
    d -= edges(now)
    np.abs(d, out=d)
    d[~valid] = 0.0
    d = cv2.GaussianBlur(d, (0, 0), 6)
    d[~valid] = 0.0
    # Boolean indexing already returns a private copy for percentile partitioning.
    scale = float(np.percentile(d[valid], 98, overwrite_input=True))
    d /= scale + 1e-6
    d -= 0.45
    d /= 0.4
    mask = np.clip(d, 0, 1, out=d)
    heat = cv2.applyColorMap((mask * 255).astype(np.uint8), cv2.COLORMAP_JET)
    out = cv2.addWeighted(now, 0.55, heat, 0.45, 0)
    cv2.copyTo(now, (mask < 0.15).view(np.uint8), out)
    # Invalid pixels were zeroed after blurring; none can exceed the threshold.
    frac = float(np.count_nonzero(mask > 0.5) / np.count_nonzero(valid))
    return out, frac


def label(im: Image.Image, text: str, f) -> Image.Image:
    """Attach a dedicated 30px top caption bar, truncating text cleanly so it never overflows into adjacent panels."""
    bar_h = 30
    w, h = im.size
    out = Image.new("RGB", (w, h + bar_h), "black")
    out.paste(im, (0, bar_h))
    d = ImageDraw.Draw(out)
    max_w = w - 12
    t = text
    while t and d.textlength(t, font=f) > max_w:
        t = t[:-2] + "…" if len(t) > 2 else ""
    d.text((6, 4), t, fill="yellow", font=f)
    return out


def _rgb(a: np.ndarray) -> Image.Image:
    return Image.fromarray(cv2.cvtColor(a, cv2.COLOR_BGR2RGB))


def _dino_pair_align(still_path: Path, target_bgr: np.ndarray,
                     skip: list[tuple[float, float, float, float]], proxy: str | None) -> dict | None:
    dino_script = Path(__file__).resolve().parent / "_dino.py"
    if not dino_script.exists():
        return None
    with _vendor.temp_dir(prefix="kino_tndino_") as tmp:
        tdir = Path(tmp)
        tp = tdir / "target.jpg"
        out_p = tdir / "pair.json"
        _vendor.imwrite_unicode(str(tp), target_bgr, [cv2.IMWRITE_JPEG_QUALITY, 92])
        cmd = [_vendor.uv_bin(), "run", str(dino_script), "align-pair",
               "--still", str(still_path), "--target", str(tp), "--out", str(out_p)]
        for x0, y0, x1, y1 in skip:
            cmd += ["--skip", f"{x0},{y0},{x1},{y1}"]
        if proxy:
            cmd += ["--proxy", proxy]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=_vendor.utf8_env(), timeout=120)
            if r.returncode != 0 or not out_p.exists():
                return None
            return json.loads(out_p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None


def run_photo_mode(args) -> None:
    """Compare a movie still against a modern reference photo when street view does not cover the spot."""
    skip: list[tuple[float, float, float, float]] = []
    if args.still_json and args.still_json.exists():
        sj = json.loads(args.still_json.read_text(encoding="utf-8"))
        skip = [tuple(b) for b in sj.get("skip_boxes_frac", [])]
    still = reframe.Still(args.still, skip, max_side=960, sift_backend=args.sift_backend)
    now_bgr = _vendor.imread_unicode(str(args.now_photo))
    if now_bgr is None:
        raise SystemExit(f"cannot read --now-photo {args.now_photo}")

    aspect = still.size[0] / still.size[1]
    w = args.width
    h = int(round(w / aspect))
    still_im = cv2.resize(still.bgr, (w, h), interpolation=cv2.INTER_AREA)

    # Fit now_bgr into a matching working width for scoring, then warp into still's exact pixel grid if aligned.
    nw = min(1280, now_bgr.shape[1])
    nh = int(round(now_bgr.shape[0] * (nw / now_bgr.shape[1])))
    now_work = cv2.resize(now_bgr, (nw, nh), interpolation=cv2.INTER_AREA)
    inl, mt, sp, zm, rl, H_s2n = still.score_with_H(now_work)
    align_method = "sift"
    dino_pair = None
    aligned = bool(H_s2n is not None and inl >= 10)
    src_wh = still.size
    if not aligned and not args.no_dino:
        dp = _dino_pair_align(args.still, now_work, skip, args.proxy)
        if dp and dp.get("H") is not None and dp.get("glob_sim", 0) >= 0.55 and dp.get("inliers", 0) >= 14 and dp.get("mean_inlier_sim", 0) >= 0.62:
            dino_pair = dp
            H_s2n = np.array(dp["H"], dtype=np.float64)
            src_wh = (still.bgr.shape[1], still.bgr.shape[0])
            sp, zm, rl = dp["spread"], dp["zoom"], dp["roll"]
            align_method = "dino"
            aligned = True

    heat = None
    frac = None
    vantage_diff = False
    if aligned:
        # Reject extreme parallax / tilt from warping into a skewed triangle; keep honest side-by-side instead.
        if abs(rl) > 18.0:
            aligned = False
            vantage_diff = True
        else:
            S_still = np.diag([src_wh[0] / float(w), src_wh[1] / float(h), 1.0])
            H_out2now = H_s2n @ S_still
            try:
                H_now2out = np.linalg.inv(H_out2now)
                now_view = cv2.warpPerspective(now_work, H_now2out, (w, h), flags=cv2.INTER_LINEAR)
                ones = np.full(now_work.shape[:2], 255, dtype=np.uint8)
                coverage = float((cv2.warpPerspective(ones, H_now2out, (w, h)) > 200).mean())
                if coverage < 0.70:
                    aligned = False
                    vantage_diff = True
                else:
                    heat, frac = change_map(still_im, now_view, None)
            except np.linalg.LinAlgError:
                aligned = False
    if not aligned:
        # Letterbox/fit without warping so the side-by-side comparison stays truthful.
        pil_now = _rgb(now_bgr)
        pil_now.thumbnail((w, h), Image.LANCZOS)
        canvas = Image.new("RGB", (w, h), (18, 18, 18))
        canvas.paste(pil_now, ((w - pil_now.size[0]) // 2, (h - pil_now.size[1]) // 2))
        now_view = cv2.cvtColor(np.asarray(canvas), cv2.COLOR_RGB2BGR)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    now_view_path = args.out.with_name("now_view.jpg")
    _vendor.imwrite_unicode(str(now_view_path), now_view, [cv2.IMWRITE_JPEG_QUALITY, 92])
    files = {"now_view": str(now_view_path), "sheet": str(args.out.with_name("thennow.png"))}
    if heat is not None:
        cm_path = args.out.with_name("change_map.jpg")
        _vendor.imwrite_unicode(str(cm_path), heat, [cv2.IMWRITE_JPEG_QUALITY, 90])
        files["change_map"] = str(cm_path)

    verdict = ("aligned reference photo" if (aligned and (inl >= 15 or (align_method == "dino" and (dino_pair or {}).get("inliers", 0) >= 18))) else
               "weak geometric alignment (different camera position or heavy change)" if aligned else
               "same landmark, different camera vantage (shown unwarped)" if vantage_diff else
               "unaligned reference photo (side-by-side only)")
    now_date = _vendor.fmt_date(args.now_date) or "date unknown"
    now_source = args.now_source or str(args.now_photo.name)
    m = {"still_vs_now_inliers": inl, "still_vs_now_matches": mt, "aligned": aligned,
         "align_method": align_method if aligned else "none", "dino_pair": dino_pair,
         "change_map_reliable": aligned}
    if frac is not None:
        m["changed_area_fraction"] = round(frac, 3)
    if args.film_year and year_of(args.now_date):
        m["years_film_to_now"] = year_of(args.now_date) - args.film_year

    out = {
        "mode": "reference-photo",
        "still": str(args.still),
        "now_photo": str(args.now_photo),
        "film_year": args.film_year,
        "engine": "reference-photo",
        "captures": {
            "now": {"date": now_date, "source": now_source, "inliers": inl, "matches": mt,
                    "spread": round(sp, 3), "zoom": round(zm, 3), "roll": round(rl, 1),
                    "verdict": verdict},
        },
        "metrics": m,
        "files": files,
        "reading": {
            "mode": "reference-photo compares the still directly against a modern photograph when street view does not cover the spot",
            "aligned": "homography warping is applied only when RootSIFT finds >= 10 geometrically consistent inliers",
        },
    }
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    f = _vendor.font(max(16, w // 45))
    p_still = label(_rgb(still_im), "still (cleaned frame)", f)
    m_tag = f"dino {dino_pair['inliers']}p sim {dino_pair['glob_sim']:.2f}" if dino_pair else f"inliers {inl}"
    p_now = label(_rgb(now_view), f"now ({now_date}, {now_source[:28]})  {m_tag}  [{verdict}]", f)
    if aligned and heat is not None:
        p_blend = label(Image.blend(_rgb(still_im), _rgb(now_view), 0.5), "50/50 blend (aligned)", f)
        p_heat = label(_rgb(heat), f"change map: {m['changed_area_fraction'] * 100:.0f}% of edges differ", f)
        ph = h + 30
        S = Image.new("RGB", (2 * w, 2 * ph), "black")
        S.paste(p_still, (0, 0))
        S.paste(p_now, (w, 0))
        S.paste(p_blend, (0, ph))
        S.paste(p_heat, (w, ph))
    else:
        S = Image.new("RGB", (2 * w, h + 30), "black")
        S.paste(p_still, (0, 0))
        S.paste(p_now, (w, 0))
    S.save(args.out.with_name("thennow.png"), format="PNG", optimize=args.compact_png)
    print(f"mode reference-photo; now={args.now_photo} ({now_date}, {now_source})")
    print(f"  inliers {inl}/{mt}  aligned={aligned}  [{verdict}]")
    print(f"-> {args.out}  {args.out.with_name('thennow.png')}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("still", type=Path)
    ap.add_argument("--pose", type=Path, help="align.json from reframe.py (street-view mode)")
    ap.add_argument("--now-photo", type=Path, help="modern ground-level photo (reference-photo mode when no street view)")
    ap.add_argument("--now-date", help="capture date of --now-photo, e.g. 2026-05")
    ap.add_argument("--now-source", help="source credit for --now-photo, e.g. 'user photo' or 'Wikimedia Commons'")
    ap.add_argument("--still-json", type=Path, help="still.json from still.py (supplies skip boxes in --now-photo mode)")
    ap.add_argument("--film-year", type=int, help="year the film was shot; picks the closest capture")
    ap.add_argument("--radius", type=float, default=25, help="metres around the solved position to look for captures")
    ap.add_argument("--zoom", type=int, default=3)
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--workers", type=int, default=8)
    reframe.add_sift_backend(ap)
    ap.add_argument("--compact-png", action="store_true", help="spend more time compressing the lossless PNG sheet")
    ap.add_argument("--no-dino", action="store_true", help="disable DINOv2 fallback when SIFT fails to align")
    ap.add_argument("--proxy", default=None, help=_vendor.PROXY_HELP)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    if args.now_photo:
        run_photo_mode(args)
        return
    if not args.pose:
        ap.error("provide --pose align.json (street-view mode) or --now-photo IMAGE (reference-photo mode)")

    pose = json.loads(args.pose.read_text(encoding="utf-8"))
    if pose.get("source_kind") == "site" or "best" not in pose:
        raise SystemExit(f"{args.pose} does not hold a street-view panorama pose (e.g. site-level pin or 3D resection): "
                         "use --now-photo IMAGE --now-date YYYY-MM --now-source '<credit>' for reference-photo comparison.")
    if pose["best"]["inliers"] < 15 and not pose["best"].get("semantic_locked"):
        raise SystemExit(f"the pose in {args.pose} is not confident ({pose['best']['inliers']} inliers, floor 15): "
                         "a then/now comparison at a pose nobody trusts would be a picture of the wrong place. "
                         "Reconsider the spot, widen the search, run setgate.py, or pass --now-photo for a pedestrian spot.")
    skip = [tuple(b) for b in pose.get("skip_boxes_frac", [])]
    still = reframe.Still(args.still, skip, max_side=960, sift_backend=args.sift_backend)
    cache = _vendor.cache_dir("gsv")
    engine = pose.get("engine", "gsv")
    picks = pick_captures(pose, args.film_year, args.radius, args.proxy)
    out: dict = {"mode": "street-view", "still": str(args.still), "film_year": args.film_year,
                 "pose": pose["best"], "engine": engine,
                 "available_dates": picks.get("dates", []), "address": picks.get("address", ""),
                 "note": picks.get("note", "")}
    if "error" in picks:
        out["error"] = picks["error"]
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        raise SystemExit(picks["error"])

    jobs = [("now", picks["now"], 20.0)]
    if picks["then"] and picks["then"]["id"] != picks["now"]["id"]:
        jobs.append(("then", picks["then"], 16.0))

    results = {}
    for k, cap, window in jobs:
        try:
            source, pano, _, north_ok = capture_view(cap, engine, args.proxy, cache, args.zoom)
            results[k] = realign(still, source, pano, cap, pose, args.workers, args.width, window, north_ok)
        except Exception as e:  # noqa: BLE001
            out.setdefault("errors", {})[k] = str(e)
            print(f"  {k} capture failed: {e}", file=sys.stderr)
    if "now" not in results:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        out["error"] = f"the current capture could not be rendered: {out.get('errors')}"
        args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        raise SystemExit(out["error"])

    aspect = still.size[0] / still.size[1]
    h = int(round(args.width / aspect))
    still_im = cv2.resize(still.bgr, (args.width, h), interpolation=cv2.INTER_AREA)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    out["captures"] = {}
    files = {"sheet": str(args.out.with_name("thennow.png"))}
    for k, r in results.items():
        out["captures"][k] = {kk: r.get(kk) for kk in ("id", "date", "lat", "lon", "dist_from_pose_m",
                                                       "heading", "pitch", "hfov", "inliers", "matches", "spread",
                                                       "zoom", "roll", "best_any_heading", "north_calibrated")}
        c = out["captures"][k]
        c["verdict"] = ("same view" if c["inliers"] >= 15 else
                        "weak match: the capture differs from the still" if c["inliers"] >= 6 else
                        "does not show the still's view at this pose")
        vp = args.out.with_name(f"{k}_view.jpg")
        _vendor.imwrite_unicode(str(vp), r["view"], [cv2.IMWRITE_JPEG_QUALITY, 92])
        files[f"{k}_view"] = str(vp)

    m: dict = {"still_vs_now_inliers": results["now"]["inliers"]}
    heat = None
    if "then" in results:
        m["still_vs_then_inliers"] = results["then"]["inliers"]
        n, H = pair_inliers(results["then"]["view"], results["now"]["view"], args.sift_backend)
        m["then_vs_now_inliers"] = n
        cm_method = "sift" if (n >= 15 and H is not None) else "none"
        if cm_method == "none" and not args.no_dino:
            with _vendor.temp_dir(prefix="kino_tpair_") as td:
                tp_then = Path(td) / "then.jpg"
                _vendor.imwrite_unicode(str(tp_then), results["then"]["view"], [cv2.IMWRITE_JPEG_QUALITY, 92])
                dp = _dino_pair_align(tp_then, results["now"]["view"], [], args.proxy)
                if dp and dp.get("H") is not None and dp.get("glob_sim", 0) >= 0.60 and dp.get("inliers", 0) >= 18 and dp.get("mean_inlier_sim", 0) >= 0.65:
                    H = np.array(dp["H"], dtype=np.float64)
                    m["then_vs_now_dino_inliers"] = dp["inliers"]
                    m["then_vs_now_dino_sim"] = dp["glob_sim"]
                    cm_method = "dino"
        m["change_map_reliable"] = cm_method != "none"
        m["change_map_method"] = cm_method
        if m["change_map_reliable"]:
            heat, frac = change_map(results["then"]["view"], results["now"]["view"], H)
            m["changed_area_fraction"] = round(frac, 3)
            cm = args.out.with_name("change_map.jpg")
            _vendor.imwrite_unicode(str(cm), heat, [cv2.IMWRITE_JPEG_QUALITY, 90])
            files["change_map"] = str(cm)
        else:
            m["changed_area_fraction"] = None
            m["changed_area_fraction_note"] = ("the two captures could not be aligned to each other, "
                                               "so no change heatmap is drawn")
            gray_now = cv2.cvtColor(results["now"]["view"], cv2.COLOR_BGR2GRAY)
            heat = cv2.cvtColor((gray_now * 0.45).astype(np.uint8), cv2.COLOR_GRAY2BGR)
        fy = args.film_year
        if fy:
            ty, ny = year_of(results["then"]["date"]), year_of(results["now"]["date"])
            if ty:
                m["years_film_to_then"] = ty - fy
            if ny:
                m["years_film_to_now"] = ny - fy
    elif args.film_year and year_of(results["now"]["date"]):
        m["years_film_to_now"] = year_of(results["now"]["date"]) - args.film_year

    out["metrics"] = m
    out["files"] = files
    out["reading"] = {
        "then": "the street-view capture closest to the filming year, not the filming year itself",
        "changed_area_fraction": "share of the frame whose edges differ between the two captures after alignment; "
                                 "season, vehicles and people count too, so read it with the sheet",
        "inliers": "RootSIFT + RANSAC inliers; the still can be decades and a colour grade away from a capture, so a "
                   "single-digit count is normal and not a refutation",
    }
    args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")

    f = _vendor.font(max(16, args.width // 45))
    panels = [label(_rgb(still_im), "still (cleaned frame)", f)]
    if "then" in results:
        t = results["then"]
        gap = f" ({m['years_film_to_then']:+d}y)" if "years_film_to_then" in m else ""
        note = f"then: capture {t['date'] or '?'}{gap}  h{t['heading']:.0f} fov{t['hfov']:.0f}  inliers {t['inliers']}"
        if not t.get("north_calibrated", True):
            note += " [uncalibrated north]"
        if t["inliers"] < 15:
            note += "  (" + out["captures"]["then"]["verdict"] + ")"
        panels.append(label(_rgb(t["view"]), note, f))
    ngap = f" ({m['years_film_to_now']:+d}y)" if "years_film_to_now" in m else ""
    panels.append(label(_rgb(results["now"]["view"]),
                        f"now: capture {results['now']['date'] or '?'}{ngap}  "
                        f"h{results['now']['heading']:.0f} fov{results['now']['hfov']:.0f}  "
                        f"inliers {results['now']['inliers']}", f))
    row2 = []
    if "then" in results:
        row2.append(label(Image.blend(_rgb(still_im), _rgb(results["then"]["view"]), 0.5), "still over then", f))
    row2.append(label(Image.blend(_rgb(still_im), _rgb(results["now"]["view"]), 0.5), "still over now", f))
    if heat is not None:
        note = (f"change map on now: {m['changed_area_fraction'] * 100:.0f}% of the frame differs"
                if m.get("change_map_reliable") else "change map: not reliable (the two captures do not align)")
        row2.append(label(_rgb(heat), note, f))
    cols = max(len(panels), len(row2))
    ph = h + 30
    S = Image.new("RGB", (cols * args.width, 2 * ph), "black")
    for i, p in enumerate(panels):
        S.paste(p, (i * args.width, 0))
    for i, p in enumerate(row2):
        S.paste(p, (i * args.width, ph))
    S.save(args.out.with_name("thennow.png"), format="PNG", optimize=args.compact_png)

    print(f"engine {engine}; captures available: {', '.join(out['available_dates']) or 'unknown'}")
    if out.get("note"):
        print(f"  note: {out['note']}")
    for k, c in out["captures"].items():
        print(f"  {k}: {c['date']}  h{c['heading']} p{c['pitch']} fov{c['hfov']}  inliers {c['inliers']}  "
              f"{c['dist_from_pose_m']} m from the solved position  [{c['verdict']}]  ({c['id']})")
        if c["inliers"] < 15 and c.get("best_any_heading"):
            print(f"      best match anywhere in that capture: heading {c['best_any_heading']['heading']} "
                  f"({c['best_any_heading']['off_by_deg']} deg away) with {c['best_any_heading']['inliers']} inliers")
    print(f"  metrics: {m}")
    print(f"-> {args.out}  {args.out.with_name('thennow.png')}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    main()
