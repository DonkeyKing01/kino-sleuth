#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow", "numpy", "opencv-python-headless"]
# ///
"""Find where the camera stood for a still: position, heading, pitch and field of view.

  reframe.py align STILL --at LAT,LON --radius 60 [--headings 0:360:12 | --heading 120 --spread 40]
                      [--fov 30,50,75] [--panos 12] [--engine auto|gsv|baidu] [--film-year YYYY] --out align.json
  reframe.py render --pose align.json --out view.jpg [--zoom 4] [--pano-id ID] [--hfov 40]

The still is aligned against the street-view panoramas around a candidate spot. Both Google Street View
and Baidu panoramas (mainland China) are fetched once as equirectangular tile panoramas, calibrated to
true north, and re-projected locally, so search and refinement cost no extra network requests.

Coarse search projects overlapping wide-angle tangent views per panorama, matches them with RootSIFT +
RANSAC (with chirality and aspect sanity checks), and recovers closed-form (heading, pitch, hfov)
proposals directly from each valid homography before running local coarse-to-fine refinement. Passing
--film-year lets the solver also check historical captures closest to the filming year when the latest
capture is weak.

What the result means: the position is the street-view car's position, which is the nearest
observable proxy for the film camera. The real camera stood within a few metres of it (sidewalk,
median, plaza) unless the score says otherwise. A low inlier count is not proof the place is wrong
(decades of change, grading, a different lens); it is a reason to look at the sheet.
"""
from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _vendor  # noqa: E402
import baidu_pano  # noqa: E402  (vendored)
import geo  # noqa: E402  (vendored)
import gsv  # noqa: E402  (vendored)

TILE = ("https://streetviewpixels-pa.googleapis.com/v1/tile?cb_client=maps_sv.tactile"
        "&panoid={id}&x={x}&y={y}&zoom={z}")
BAIDU_TILE = "https://mapsv0.bdimg.com/?qt=pdata&sid={id}&pos={r}_{c}&z={z}"
BAIDU_SDATA = "https://mapsv0.bdimg.com/?qt=sdata&sid={id}"
TILE_PX = 512


# ---------------------------------------------------------------- panoramas (Google)

def _trim_gsv_padding(pano: np.ndarray) -> np.ndarray | None:
    """Trim black right/bottom tile padding from older Google Street View camera generations (e.g. 3328x1664, 6656x3328).

    Returns None when the requested zoom level is all-black (absent for older cameras).
    """
    gray = cv2.cvtColor(pano, cv2.COLOR_BGR2GRAY)
    H, W = gray.shape
    # Reuse row totals for the global test. Exact integer thresholds avoid
    # three full-image floating-point reductions, including on 8K panoramas.
    rows = cv2.reduce(gray, 1, cv2.REDUCE_SUM, dtype=cv2.CV_32S).ravel()
    if rows.sum(dtype=np.int64) < 2 * H * W:
        return None
    cols = cv2.reduce(gray, 0, cv2.REDUCE_SUM, dtype=cv2.CV_32S).ravel()
    row_nz = np.flatnonzero(rows > 3 * W)
    col_nz = np.flatnonzero(cols > 3 * H)
    if len(row_nz) < 64 or len(col_nz) < 128:
        return None
    h_valid = int(row_nz[-1]) + 1
    w_valid = int(col_nz[-1]) + 1
    h_trim = min(H, ((h_valid + 15) // 16) * 16)
    if H - h_trim >= 64:
        w_trim = min(W, 2 * h_trim)
        return pano[:h_trim, :w_trim]
    if W - w_valid >= 64:
        w_trim = min(W, ((w_valid + 15) // 16) * 16)
        h_trim = min(H, w_trim // 2)
        return pano[:h_trim, :w_trim]
    return pano


def fetch_equirect(pid: str, zoom: int, proxy: str | None, cache: Path) -> np.ndarray:
    """Assemble a Google panorama from its tiles, trimming legacy padding and stepping down if a zoom is empty."""
    for z in range(zoom, 1, -1):
        d = cache / f"{pid}_z{z}"
        out = d / "pano.jpg"
        if out.exists():
            img = _vendor.imread_unicode(str(out))
            # The empty-zoom marker written below is much smaller than a pano.
            # Only trust the exact black thumbnail, not an arbitrary short file.
            if img is not None and img.shape[:2] == (64, 128) and not img.any():
                continue
            if img is not None and out.stat().st_size > 15000:
                trimmed = _trim_gsv_padding(img)
                if trimmed is not None:
                    if trimmed.shape != img.shape:
                        _vendor.imwrite_unicode(str(out), trimmed, [cv2.IMWRITE_JPEG_QUALITY, 92])
                    return trimmed
                continue
        d.mkdir(parents=True, exist_ok=True)
        cols, rows = 2 ** z, 2 ** (z - 1)

        def one(xy, _z=z, _d=d):
            x, y = xy
            p = _d / f"{x}_{y}.jpg"
            if not (p.exists() and p.stat().st_size > 500):
                for _ in range(2):
                    _vendor.http_file(TILE.format(id=pid, x=x, y=y, z=_z), p, proxy, timeout=30)
                    if p.exists() and p.stat().st_size > 500:
                        break
            return p

        with ThreadPoolExecutor(8) as ex:
            paths = list(ex.map(one, [(x, y) for y in range(rows) for x in range(cols)]))
        pano = np.zeros((rows * TILE_PX, cols * TILE_PX, 3), np.uint8)
        for i, p in enumerate(paths):
            t = _vendor.imread_unicode(str(p))
            if t is None or t.shape[:2] != (TILE_PX, TILE_PX):
                raise RuntimeError(f"panorama {pid}: tile {i} missing or malformed")
            r, c = divmod(i, cols)
            pano[r * TILE_PX:(r + 1) * TILE_PX, c * TILE_PX:(c + 1) * TILE_PX] = t
        trimmed = _trim_gsv_padding(pano)
        if trimmed is not None:
            _vendor.imwrite_unicode(str(out), trimmed, [cv2.IMWRITE_JPEG_QUALITY, 92])
            return trimmed
        # Mark empty zoom level so we do not re-fetch its all-black tiles on subsequent calls.
        _vendor.imwrite_unicode(str(out), np.zeros((64, 128, 3), np.uint8), [cv2.IMWRITE_JPEG_QUALITY, 50])
    raise RuntimeError(f"panorama {pid}: tiles returned empty at zoom {zoom}..2")


def _ref_offset(pid: str, yaw: float, eq: np.ndarray, proxy: str | None, cache: Path) -> tuple[float, int, int]:
    """True north in the tile panorama's own degrees, from one reference render at a known compass heading.

    Uses 8 wide tangent views + closed-form homography recovery (~40x faster than sweeping every 5 deg).
    """
    ref = cache / f"{pid}_cal_yaw{int(yaw)}.jpg"
    if not (ref.exists() and ref.stat().st_size > 2000):
        gsv.render(pid, yaw, 0, 90, 512, 384, proxy, cache).save(ref)
    s = Still(ref, [], max_side=512)
    coarse = []
    for hd in range(0, 360, 45):
        inl, _, _, _, _, H = s.score_with_H(project(eq, hd, 0, 90, 512, 384), nfeatures=2000)
        est = recover_pose_from_H(H, s.size, hd, 0.0, 90.0, 512, 384) if (H is not None and inl >= 12) else None
        coarse.append((inl, float(hd), est))
    coarse.sort(key=lambda x: -x[0])
    best, hd, est = coarse[0]
    if est is not None:
        eh = est[0] % 360.0
        inl_ref = s.score(project(eq, eh, 0, 90, 512, 384), nfeatures=2000)[0]
        if inl_ref >= best:
            best, hd = inl_ref, eh
    else:
        # Fine local scan around best 45° sector if H recovery was unavailable.
        fine = sorted(((s.score(project(eq, (hd + d) % 360.0, 0, 90, 512, 384), nfeatures=2000)[0], (hd + d) % 360.0)
                       for d in range(-20, 21, 5)), reverse=True)
        if fine and fine[0][0] > best:
            best, hd = fine[0]
    far = next((sc for sc, h, _ in coarse if abs(((h - hd + 180) % 360) - 180) > 40), 0)
    return (hd - yaw) % 360.0, best, far


def calibrate_offset(pid: str, lat: float, lon: float, eq: np.ndarray, proxy: str | None, cache: Path) -> dict:
    """How far a Google tile panorama's own zero is from true north, plus cached metadata when available."""
    f4 = cache / f"{pid}_offset_v5.json"
    if f4.exists():
        try:
            return json.loads(f4.read_text(encoding="utf-8"))
        except ValueError:
            f4.unlink(missing_ok=True)
    f3 = cache / f"{pid}_offset_v4.json"
    if f3.exists():
        try:
            old = json.loads(f3.read_text(encoding="utf-8"))
            if old.get("usable"):
                return old
        except ValueError:
            f3.unlink(missing_ok=True)
    out: dict = {}
    meta_error = None
    for attempt in range(2):
        try:
            res = gsv.near(lat, lon, 8, proxy)
            if res and res["id"] == pid and res.get("pano_heading") is not None:
                out = {
                    "offset": (-float(res["pano_heading"])) % 360.0,
                    "pano_heading": res["pano_heading"],
                    "usable": True,
                    "method": "capture heading from the panorama metadata",
                    "date": res.get("date") or "",
                    "address": res.get("address") or "",
                    "dates_seen": res.get("dates_seen") or [],
                    "history": [{"id": h["id"], "wgs": h["wgs"], "date": h.get("date")}
                                for h in res.get("history", [])],
                }
            break
        except Exception as e:  # noqa: BLE001
            meta_error = str(e)[:120]
            if attempt == 0:
                time.sleep(2.0)
    if "offset" not in out:
        try:
            o0, i0, f0 = _ref_offset(pid, 0, eq, proxy, cache)
            o90, i90, f90 = _ref_offset(pid, 90, eq, proxy, cache)
            agree = abs(((o0 - o90 + 180) % 360) - 180)
            confident = agree <= 5 and min(i0, i90) >= 200 and max(f0, f90) <= 0.4 * min(i0, i90)
            out = {"offset": round(o0, 1), "inliers": [i0, i90], "best_far_inliers": [f0, f90],
                   "reference_offsets": [round(o0, 1), round(o90, 1)], "agree_deg": round(agree, 1),
                   "usable": confident,
                   "method": "reference renders at yaw 0 and 90" + ("" if confident else " (ambiguous: not usable)")}
        except Exception as e:  # noqa: BLE001
            out = {"offset": 0, "inliers": 0, "usable": False, "method": f"failed: {e}"}
    if meta_error:
        out["metadata_error"] = meta_error
    retryable = out.get("method", "").startswith("failed") or (meta_error is not None and not out.get("usable"))
    if not retryable:
        f4.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    return out


def north_equirect(pid: str, lat: float, lon: float, zoom: int, proxy: str | None, cache: Path) -> tuple[np.ndarray, dict]:
    """The Google panorama rolled so that its centre column is true north; plus the calibration record."""
    raw = fetch_equirect(pid, zoom, proxy, cache)
    cal = calibrate_offset(pid, lat, lon, raw, proxy, cache)
    W = raw.shape[1]
    shift = -int(round(cal["offset"] / 360.0 * W)) % W
    return (np.roll(raw, shift, axis=1) if shift else raw), cal


# ---------------------------------------------------------------- panoramas (Baidu)

def fetch_baidu_sdata(pid: str, proxy: str | None, cache: Path) -> dict:
    """Fetch and cache raw Baidu panorama sdata (MoveDir, Heading, NorthDir, Date, ImgLayer, TimeLine)."""
    cache.mkdir(parents=True, exist_ok=True)
    f = cache / f"{pid}_sdata.json"
    if f.exists():
        try:
            return json.loads(f.read_text(encoding="utf-8"))
        except ValueError:
            f.unlink(missing_ok=True)
    raw = _vendor.fetch_bytes_safe(BAIDU_SDATA.format(id=pid), proxy, timeout=20)
    c = json.loads(raw.decode("utf-8", "replace"))["content"][0]
    f.write_text(json.dumps(c, ensure_ascii=False), encoding="utf-8")
    return c


def fetch_baidu_equirect(pid: str, zoom: int, sdata: dict, proxy: str | None, cache: Path) -> np.ndarray:
    """Assemble a Baidu equirectangular panorama from qt=pdata tiles.

    Baidu pdata zoom mapping: z=3 -> 2x4 (2048x1024), z=4 -> 4x8 (4096x2048, matches Google zoom 3),
    z=5 -> 8x16 (8192x4096, matches Google zoom 4). ImgLayer lists ImgLevel 1..4 corresponding to z 2..5.
    """
    layers = sdata.get("ImgLayer") or []
    max_level = max((int(l.get("ImgLevel", 0)) for l in layers if isinstance(l, dict)), default=3)
    z = max(3, min(zoom + 1, max_level + 1))
    d = cache / f"{pid}_bz{z}"
    out = d / "pano.jpg"
    if out.exists() and out.stat().st_size > 20000:
        img = _vendor.imread_unicode(str(out))
        if img is not None:
            return img
    d.mkdir(parents=True, exist_ok=True)
    rows, cols = 2 ** (z - 2), 2 ** (z - 1)

    def one(rc):
        r, c = rc
        p = d / f"{r}_{c}.jpg"
        if not (p.exists() and p.stat().st_size > 500):
            for _ in range(2):
                try:
                    data = _vendor.fetch_bytes_safe(BAIDU_TILE.format(id=pid, r=r, c=c, z=z), proxy, timeout=20)
                    if len(data) > 500:
                        p.write_bytes(data)
                        break
                except Exception:  # noqa: BLE001
                    time.sleep(0.4)
        return r, c, p

    with ThreadPoolExecutor(4) as ex:
        res = list(ex.map(one, [(r, c) for r in range(rows) for c in range(cols)]))
    pano = np.zeros((rows * TILE_PX, cols * TILE_PX, 3), np.uint8)
    for r, c, p in res:
        t = _vendor.imread_unicode(str(p))
        if t is None or t.shape[:2] != (TILE_PX, TILE_PX):
            raise RuntimeError(f"baidu panorama {pid}: tile {r}_{c} (z={z}) missing or malformed")
        pano[r * TILE_PX:(r + 1) * TILE_PX, c * TILE_PX:(c + 1) * TILE_PX] = t
    _vendor.imwrite_unicode(str(out), pano, [cv2.IMWRITE_JPEG_QUALITY, 92])
    return pano


def baidu_north_equirect(pid: str, zoom: int, proxy: str | None, cache: Path) -> tuple[np.ndarray, dict, dict]:
    """Baidu panorama rolled so centre column is true north; returns (equi, cal, sdata)."""
    sdata = fetch_baidu_sdata(pid, proxy, cache)
    raw = fetch_baidu_equirect(pid, zoom, sdata, proxy, cache)
    nd = sdata.get("NorthDir")
    md = sdata.get("MoveDir") if sdata.get("MoveDir") is not None else sdata.get("Heading")
    pitch_off = float(sdata.get("Pitch") or 0.0)
    if nd is not None:
        offset = (float(nd) + 180.0) % 360.0
        cal = {"offset": round(offset, 2), "pitch_offset": round(pitch_off, 2),
               "north_dir": float(nd), "move_dir": md,
               "usable": True, "method": "NorthDir from Baidu sdata"}
    elif md is not None:
        offset = (90.0 - float(md)) % 360.0
        cal = {"offset": round(offset, 2), "pitch_offset": round(pitch_off, 2),
               "move_dir": float(md),
               "usable": True, "method": "MoveDir from Baidu sdata"}
    else:
        cal = {"offset": 0.0, "pitch_offset": round(pitch_off, 2),
               "usable": False, "method": "missing NorthDir/MoveDir in Baidu sdata"}
    W = raw.shape[1]
    shift = -int(round(cal["offset"] / 360.0 * W)) % W
    return (np.roll(raw, shift, axis=1) if shift else raw), cal, sdata


# ---------------------------------------------------------------- projection & closed-form pose recovery

def project(equi: np.ndarray, heading: float, pitch: float, hfov: float, w: int, h: int) -> np.ndarray:
    """Perspective view out of an equirectangular panorama.

    heading: compass bearing of the view centre, clockwise from north; pitch: positive looks up;
    hfov: horizontal field of view in degrees. The panorama's centre column is north and its centre
    row is the horizon.
    """
    H, W = equi.shape[:2]
    f = (w / 2.0) / math.tan(math.radians(hfov) / 2.0)
    u = np.arange(w, dtype=np.float32) - (w - 1) / 2.0
    v = np.arange(h, dtype=np.float32) - (h - 1) / 2.0
    # Pitch depends on rows only. Broadcast against the columns at the yaw step.
    x, y = (u / f)[None, :], (-v / f)[:, None]
    cp, sp = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
    y2 = y * cp + sp
    z2 = -y * sp + cp
    ch, sh = math.cos(math.radians(heading)), math.sin(math.radians(heading))
    east = x * ch + z2 * sh
    north = -x * sh + z2 * ch
    lon = np.arctan2(east, north)
    lat = np.arctan2(y2, np.hypot(east, north))
    map_x = (lon / (2 * math.pi) + 0.5) * W - 0.5
    map_y = (0.5 - lat / math.pi) * H - 0.5
    return cv2.remap(equi, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)


def pixel_to_ray(u: float, v: float, heading: float, pitch: float, hfov: float, w: int, h: int) -> np.ndarray:
    """Inverse of project(): tangent-view pixel (u, v) -> unit 3D world ray (east, north, up)."""
    f = (w / 2.0) / math.tan(math.radians(hfov) / 2.0)
    x = (u - (w - 1) / 2.0) / f
    y = -((v - (h - 1) / 2.0) / f)
    z = 1.0
    cp, sp = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
    y2 = y * cp + z * sp
    z2 = -y * sp + z * cp
    ch, sh = math.cos(math.radians(heading)), math.sin(math.radians(heading))
    east = x * ch + z2 * sh
    north = -x * sh + z2 * ch
    vec = np.array([east, north, y2], dtype=np.float64)
    return vec / max(float(np.linalg.norm(vec)), 1e-12)


def recover_pose_from_H(H: np.ndarray, still_size: tuple[int, int],
                        view_heading: float, view_pitch: float, view_hfov: float,
                        view_w: int, view_h: int) -> tuple[float, float, float] | None:
    """Recover (heading, pitch, hfov) directly from a homography mapping still -> tangent view.

    Because both images share a panorama projection centre, any valid homography gives the still's
    optical axis and field of view in closed form, even under roll (Dutch angle).
    """
    ws, hs = still_size
    probes = np.float32([
        [ws * 0.50, hs * 0.50],
        [ws * 0.25, hs * 0.50],
        [ws * 0.75, hs * 0.50],
        [ws * 0.50, hs * 0.25],
        [ws * 0.50, hs * 0.75],
    ])
    denom = probes @ H[2, :2] + H[2, 2]
    if not np.all(np.isfinite(denom) & (denom > 1e-4)):
        return None
    mapped = cv2.perspectiveTransform(probes.reshape(-1, 1, 2), H).reshape(-1, 2)
    uc, vc = float(mapped[0, 0]), float(mapped[0, 1])
    if not (-0.9 * view_w <= uc <= 1.9 * view_w and -0.9 * view_h <= vc <= 1.9 * view_h):
        return None
    rays = [pixel_to_ray(float(u), float(v), view_heading, view_pitch, view_hfov, view_w, view_h)
            for u, v in mapped]
    rc, rL, rR, rT, rB = rays
    heading = math.degrees(math.atan2(rc[0], rc[1])) % 360.0
    pitch = math.degrees(math.atan2(rc[2], math.hypot(rc[0], rc[1])))
    if not (-65.0 <= pitch <= 70.0):
        return None

    def ang(a: np.ndarray, b: np.ndarray) -> float:
        return math.acos(max(-1.0, min(1.0, float(np.dot(a, b)))))

    aL, aR = ang(rc, rL), ang(rc, rR)
    aT, aB = ang(rc, rT), ang(rc, rB)
    if max(aL, aR, aT, aB) >= math.radians(75.0) or min(aL, aR, aT, aB) <= math.radians(1.0):
        return None
    # L/R sit at ±0.25*ws -> tan(a) = 0.5 * tan(hfov/2); sum of both halves = tan(hfov/2)
    t_h = math.tan(aL) + math.tan(aR)
    aspect = ws / float(hs)
    t_v = aspect * (math.tan(aT) + math.tan(aB))
    if t_h <= 0 or t_v <= 0 or max(t_h / t_v, t_v / t_h) > 1.8:
        return None
    hfov = math.degrees(2.0 * math.atan(0.5 * (t_h + t_v)))
    if not (10.0 <= hfov <= 120.0):
        return None
    return heading, max(-55.0, min(65.0, pitch)), max(12.0, min(115.0, hfov))


# ---------------------------------------------------------------- engines

class GsvSource:
    """Google Street View: one equirectangular fetch per panorama, local re-projection."""
    name = "gsv"
    label = "Google Street View"

    def __init__(self, proxy: str | None, cache: Path, zoom: int):
        self.proxy, self.cache, self.zoom = proxy, cache, zoom
        self.equis: dict[str, np.ndarray] = {}
        self.cals: dict[str, dict] = {}

    def panos(self, lat: float, lon: float, radius: float, per: int, spacing: float) -> list[dict]:
        picked = gsv.panos_around(lat, lon, 0.0, radius, per, spacing, self.proxy, self.cache)
        return [{"id": pid, "lat": la, "lon": lo, "date": "", "dist_m": round(d, 1)} for pid, la, lo, d in picked]

    def prepare(self, panos: list[dict], allow_uncalibrated: bool) -> tuple[list[dict], list[str]]:
        def get(p):
            try:
                eq, cal = north_equirect(p["id"], p["lat"], p["lon"], self.zoom, self.proxy, self.cache)
                return p["id"], eq, cal
            except Exception as e:  # noqa: BLE001
                print(f"  panorama {p['id']} failed: {e}", file=sys.stderr)
                return p["id"], None, None

        with ThreadPoolExecutor(4) as ex:
            for pid, eq, cal in ex.map(get, panos):
                if eq is not None:
                    self.equis[pid] = eq
                    self.cals[pid] = cal
        for p in panos:
            cal = self.cals.get(p["id"]) or {}
            if cal.get("date") and not p.get("date"):
                p["date"] = cal["date"]
        dropped = [pid for pid, c in self.cals.items()
                   if not c.get("usable", c.get("method", "").startswith("capture heading")) and not allow_uncalibrated]
        for pid in dropped:
            self.equis.pop(pid, None)
        kept = [p for p in panos if p["id"] in self.equis]
        return kept, dropped

    def dates(self, panos: list[dict]) -> dict:
        if not panos:
            return {}
        # Reuse metadata already fetched during calibration when available.
        for p in panos:
            cal = self.cals.get(p["id"]) or {}
            if cal.get("dates_seen") or cal.get("history"):
                return {
                    "dates_seen": cal.get("dates_seen", []),
                    "address": cal.get("address", ""),
                    "current": {"id": p["id"], "wgs": [p["lat"], p["lon"]], "date": cal.get("date")},
                    "history": cal.get("history", []),
                }
        try:
            res = gsv.near(panos[0]["lat"], panos[0]["lon"], 60, self.proxy)
        except gsv.ServiceError:
            return {}
        if not res:
            return {}
        for p in panos:
            if p["id"] == res["id"]:
                p["date"] = res.get("date") or ""
        return {"dates_seen": res.get("dates_seen", []), "address": res.get("address", ""),
                "current": {"id": res["id"], "wgs": res["wgs"], "date": res.get("date")},
                "history": [{"id": h["id"], "wgs": h["wgs"], "date": h.get("date")} for h in res.get("history", [])]}

    def date_of(self, pano: dict) -> dict:
        cal = self.cals.get(pano["id"]) or {}
        if cal.get("date"):
            return {"id": pano["id"], "wgs": [pano["lat"], pano["lon"]], "date": cal["date"],
                    "dates_seen": cal.get("dates_seen", []), "history": cal.get("history", []),
                    "address": cal.get("address", "")}
        try:
            res = gsv.near(pano["lat"], pano["lon"], 8, self.proxy)
        except gsv.ServiceError as e:
            return {"error": f"metadata lookup failed: {str(e)[:120]}"}
        if not res:
            return {"error": "the metadata endpoint found no panorama at the solved position"}
        if res["id"] != pano["id"]:
            return {"error": f"the metadata endpoint answered with {res['id']}, not {pano['id']}"}
        return res

    def view(self, pano: dict, heading: float, pitch: float, hfov: float, w: int, h: int) -> np.ndarray:
        return project(self.equis[pano["id"]], heading, pitch, hfov, w, h)

    def view_skip(self, pano: dict | None = None) -> tuple | None:
        return None

    def high_res_view(self, pano: dict, heading: float, pitch: float, hfov: float, w: int, h: int) -> np.ndarray:
        eq, _ = north_equirect(pano["id"], pano["lat"], pano["lon"], max(self.zoom, 4), self.proxy, self.cache)
        return project(eq, heading, pitch, hfov, w, h)


class BaiduSource:
    """Baidu panoramas (mainland China): local equirectangular tiles (qt=pdata) calibrated by NorthDir/MoveDir."""
    name = "baidu"
    label = "百度街景"

    def __init__(self, proxy: str | None, cache: Path, zoom: int):
        self.proxy, self.cache, self.zoom = proxy, cache / "baidu", zoom
        self.cache.mkdir(parents=True, exist_ok=True)
        self.equis: dict[str, np.ndarray] = {}
        self.cals: dict[str, dict] = {}
        self.sdatas: dict[str, dict] = {}
        self.fallback_ids: set[str] = set()

    def panos(self, lat: float, lon: float, radius: float, per: int, spacing: float,
              include_tunnels: bool = False) -> list[dict]:
        step = max(15.0, min(30.0, radius / 3.0))
        found = baidu_pano.scan(lat, lon, radius, step, workers=12, proxy=self.proxy)
        rows = sorted(found.values(), key=lambda v: geo.distance((lat, lon), tuple(v["wgs"])))
        surface = [v for v in rows if "隧道" not in (v.get("road") or "")]
        # Prefer surface roads unless --include-tunnels is set or only tunnel panoramas exist nearby.
        pool = rows if (include_tunnels or not surface) else surface
        kept: list[dict] = []
        for v in pool:
            dist = geo.distance((lat, lon), tuple(v["wgs"]))
            if dist > radius * 1.35:
                continue
            if all(geo.distance(tuple(v["wgs"]), (k["lat"], k["lon"])) >= spacing for k in kept):
                kept.append({"id": v["id"], "lat": v["wgs"][0], "lon": v["wgs"][1], "date": "",
                             "road": v.get("road", ""), "dist_m": round(dist, 1)})
            if len(kept) >= per:
                break
        return kept

    def prepare(self, panos: list[dict], allow_uncalibrated: bool) -> tuple[list[dict], list[str]]:
        def get(p):
            pid = p["id"]
            try:
                eq, cal, sdata = baidu_north_equirect(pid, self.zoom, self.proxy, self.cache)
                return pid, eq, cal, sdata, False
            except Exception as e:  # noqa: BLE001
                print(f"  baidu tiles failed for {pid} ({e}); falling back to pr3d render", file=sys.stderr)
                try:
                    sdata = fetch_baidu_sdata(pid, self.proxy, self.cache)
                except Exception:  # noqa: BLE001
                    sdata = {}
                return pid, None, {"offset": 0.0, "usable": True, "method": "pr3d fallback"}, sdata, True

        with ThreadPoolExecutor(2) as ex:
            for pid, eq, cal, sdata, fb in ex.map(get, panos):
                self.cals[pid] = cal
                self.sdatas[pid] = sdata
                if eq is not None:
                    self.equis[pid] = eq
                elif fb:
                    self.fallback_ids.add(pid)
        for p in panos:
            sd = self.sdatas.get(p["id"]) or {}
            p["date"] = _vendor.fmt_date(sd.get("Date"))
            p["move_dir"] = sd.get("MoveDir")
            p["road"] = p.get("road") or sd.get("Rname") or ""
            tl = []
            for t in sd.get("TimeLine") or []:
                if isinstance(t, dict) and t.get("ID"):
                    tl.append({"id": t["ID"], "date": _vendor.fmt_date(t.get("TimeLine") or t.get("Year")),
                               "is_current": bool(t.get("IsCurrent"))})
            p["timeline"] = tl
        dropped = [pid for pid, c in self.cals.items()
                   if not c.get("usable", True) and not allow_uncalibrated]
        for pid in dropped:
            self.equis.pop(pid, None)
            self.fallback_ids.discard(pid)
        kept = [p for p in panos if p["id"] in self.equis or p["id"] in self.fallback_ids]
        return kept, dropped

    def dates(self, panos: list[dict]) -> dict:
        dates: set[str] = set()
        roads = sorted({p.get("road", "") for p in panos if p.get("road")})
        history = []
        current = None
        if panos:
            p0 = panos[0]
            current = {"id": p0["id"], "wgs": [p0["lat"], p0["lon"]], "date": p0.get("date")}
            for t in p0.get("timeline") or []:
                if t.get("date"):
                    dates.add(t["date"])
                if t["id"] != p0["id"]:
                    history.append({"id": t["id"], "wgs": [p0["lat"], p0["lon"]], "date": t.get("date")})
        for p in panos:
            if p.get("date"):
                dates.add(p["date"])
        return {"dates_seen": sorted(dates), "address": " / ".join(roads[:3]),
                "current": current, "history": history}

    def view(self, pano: dict, heading: float, pitch: float, hfov: float, w: int, h: int) -> np.ndarray:
        pid = pano["id"]
        if pid in self.equis:
            poff = float((self.cals.get(pid) or {}).get("pitch_offset", 0.0))
            return project(self.equis[pid], heading, pitch + poff, hfov, w, h)
        vfov = vfov_of(hfov, w / float(h))
        im = baidu_pano.render(pid, heading, pitch, vfov, min(w, 1024), h, self.cache, self.proxy)
        return np.asarray(im.convert("RGB"))[:, :, ::-1].copy()

    def view_skip(self, pano: dict | None = None) -> tuple | None:
        if pano and pano["id"] in self.equis:
            return None
        if pano is None and self.equis and not self.fallback_ids:
            return None
        return baidu_pano.LOGO_BOX

    def high_res_view(self, pano: dict, heading: float, pitch: float, hfov: float, w: int, h: int) -> np.ndarray:
        pid = pano["id"]
        if pid not in self.fallback_ids:
            try:
                eq, cal, _ = baidu_north_equirect(pid, max(self.zoom, 4), self.proxy, self.cache)
                poff = float(cal.get("pitch_offset", 0.0))
                return project(eq, heading, pitch + poff, hfov, w, h)
            except Exception:  # noqa: BLE001
                pass
        return self.view(pano, heading, pitch, hfov, w, h)


def make_source(engine: str, lat: float, lon: float, proxy: str | None, cache: Path, zoom: int):
    """auto: Baidu inside mainland China (Google has no coverage there), Google elsewhere."""
    if engine == "auto":
        engine = "baidu" if _vendor.is_mainland_china(lat, lon) else "gsv"
    if engine == "baidu":
        return BaiduSource(proxy, cache, zoom)
    return GsvSource(proxy, cache, zoom)


# ---------------------------------------------------------------- scoring (RootSIFT, thread-safe)

def _rootsift(des: np.ndarray | None) -> np.ndarray | None:
    """L1-normalised square-root SIFT (Hellinger kernel): stronger invariance across colour grades and decades."""
    if des is None or len(des) == 0:
        return None
    d = des.astype(np.float32, copy=False)
    d = d / (d.sum(axis=1, keepdims=True) + 1e-7)
    return np.sqrt(d)


def add_sift_backend(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--sift-backend", choices=("auto", "opencv", "blas"), default="auto",
                        help="RootSIFT distance engine: auto uses BLAS with Apple Accelerate, OpenCV elsewhere")


def _use_blas(backend: str) -> bool:
    if backend != "auto":
        return backend == "blas"
    # Other BLAS builds may spawn a thread pool per search worker. Keep their
    # existing OpenCV path unless explicitly requested. Older NumPy has no dicts mode.
    if sys.platform != "darwin":
        return False
    try:
        config = np.show_config(mode="dicts")
    except (TypeError, AttributeError):
        return False
    return (config or {}).get("Build Dependencies", {}).get("blas", {}).get("name") == "accelerate"


def _ratio_pairs(query: np.ndarray, train: np.ndarray, matcher, use_blas: bool) -> list[tuple[int, int]]:
    """Exact two-neighbour RootSIFT ratio test, in query order for reproducible RANSAC."""
    ratio = 0.78

    def opencv(rows):
        return [(a.queryIdx, a.trainIdx) for a, b in matcher.knnMatch(rows, train, k=2)
                if a.distance < ratio * b.distance]

    if len(train) < 2 or not len(query):
        return []
    if not use_blas:
        return opencv(query)

    # ||q - t||² = ||q||² + ||t||² - 2 q·t. Only materialise a 128-row
    # tile (~2 MiB for 4000 train features), never the full pairwise matrix.
    q2 = np.einsum("ij,ij->i", query, query)
    t2 = np.einsum("ij,ij->i", train, train)
    nearest = np.empty(len(query), dtype=np.intp)
    gap = np.empty(len(query), dtype=np.float32)
    for start in range(0, len(query), 128):
        block = slice(start, start + 128)
        distances = query[block] @ train.T
        distances *= -2.0
        distances += t2
        rows = np.arange(len(distances))
        idx = distances.argmin(axis=1)
        nearest[block] = idx
        first = distances[rows, idx] + q2[block]
        distances[rows, idx] = np.inf
        second = distances.min(axis=1) + q2[block]
        gap[block] = first - ratio ** 2 * second

    # Unit-length, 128-component float32 descriptors: recheck close calls
    # (including coincident descriptors) with the original L2 implementation.
    accepted = gap < 0
    boundary = np.flatnonzero(np.abs(gap) <= 1e-4)
    if len(boundary):
        accepted[boundary] = False
        for i, j in opencv(query[boundary]):
            accepted[boundary[i]] = True
            nearest[boundary[i]] = j
    hits = np.flatnonzero(accepted)
    return list(zip(hits.tolist(), nearest[hits].tolist()))


class Still:
    """The still prepared once: CLAHE grey, RootSIFT keypoints outside the skip boxes."""

    def __init__(self, path: Path, skip: list[tuple[float, float, float, float]], max_side: int = 960,
                 focus: list[tuple[float, float, float, float]] | None = None, sift_backend: str = "auto"):
        self.use_blas = _use_blas(sift_backend)
        img = _vendor.imread_unicode(str(path))
        if img is None:
            raise SystemExit(f"cannot read {path}")
        self.bgr = img
        h, w = img.shape[:2]
        s = min(1.0, max_side / max(h, w))
        self.size = (int(round(w * s)), int(round(h * s)))
        small = cv2.resize(img, self.size, interpolation=cv2.INTER_AREA) if s < 1 else img
        grey = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
        grey = clahe.apply(grey)
        # Keep full-frame coordinates (self.size) intact so recover_pose_from_H solves the true optical centre & FOV.
        mask = np.zeros(grey.shape, np.uint8) if focus else np.full(grey.shape, 255, np.uint8)
        for x0, y0, x1, y1 in (focus or []):
            mask[int(y0 * grey.shape[0]):int(y1 * grey.shape[0]),
                 int(x0 * grey.shape[1]):int(x1 * grey.shape[1])] = 255
        for x0, y0, x1, y1 in skip:
            mask[int(y0 * grey.shape[0]):int(y1 * grey.shape[0]),
                 int(x0 * grey.shape[1]):int(x1 * grey.shape[1])] = 0
        sift = cv2.SIFT_create(nfeatures=4000)
        self.kp, raw_des = sift.detectAndCompute(grey, mask)
        self.des = _rootsift(raw_des)
        self.grey = grey
        self._tls = threading.local()

    def _thread_tools(self, nfeatures: int = 4000):
        t = self._tls
        if not hasattr(t, "clahe"):
            t.clahe = cv2.createCLAHE(clipLimit=3.0, tileGridSize=(8, 8))
            t.sifts = {}
            t.matcher = cv2.BFMatcher(cv2.NORM_L2)
        if nfeatures not in t.sifts:
            t.sifts[nfeatures] = cv2.SIFT_create(nfeatures=nfeatures)
        return t.clahe, t.sifts[nfeatures], t.matcher

    def score_with_H(self, view: np.ndarray,
                     view_skip: tuple | None = None,
                     nfeatures: int = 4000) -> tuple[int, int, float, float, float, np.ndarray | None]:
        """(inliers, ratio-test matches, spread, zoom, roll, H) between the still and a projected view."""
        clahe, sift, matcher = self._thread_tools(nfeatures)
        g = cv2.cvtColor(view, cv2.COLOR_BGR2GRAY)
        g = clahe.apply(g)
        mask = None
        if view_skip:
            mask = np.full(g.shape, 255, np.uint8)
            mask[int(view_skip[1] * g.shape[0]):int(view_skip[3] * g.shape[0]),
                 int(view_skip[0] * g.shape[1]):int(view_skip[2] * g.shape[1])] = 0
        kp, raw_des = sift.detectAndCompute(g, mask)
        des = _rootsift(raw_des)
        if des is None or self.des is None or len(kp) < 8 or len(self.kp) < 8:
            return 0, 0, 0.0, 0.0, 0.0, None
        good = _ratio_pairs(self.des, des, matcher, self.use_blas)
        if len(good) < 8:
            return 0, len(good), 0.0, 0.0, 0.0, None
        src = np.float32([self.kp[i].pt for i, _ in good])
        dst = np.float32([kp[j].pt for _, j in good])
        H, inl = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
        if H is None or inl is None:
            return 0, len(good), 0.0, 0.0, 0.0, None
        mask_in = inl.ravel().astype(bool)
        n = int(mask_in.sum())
        if n < 4:
            return n, len(good), 0.0, 0.0, 0.0, None

        # Chirality / orientation check: reject reflections and horizon-crossing foldovers.
        pts_src = src[mask_in]
        pts_dst = dst[mask_in]
        denom = pts_src @ H[2, :2] + H[2, 2]
        detH = float(np.linalg.det(H))
        orient = detH * denom
        if not np.all(np.isfinite(orient) & (orient > 0)):
            return 0, len(good), 0.0, 0.0, 0.0, None
        distinct = len({(round(float(x)), round(float(y))) for x, y in pts_dst})
        if distinct < max(4, n / 2):
            return 0, len(good), 0.0, 0.0, 0.0, None

        h, w = self.grey.shape
        box = (pts_src[:, 0].max() - pts_src[:, 0].min()) * (pts_src[:, 1].max() - pts_src[:, 1].min())
        spread = float(min(1.0, box / float(w * h)))
        probe = np.float32([[w / 2, h / 2], [w / 2 + 10, h / 2], [w / 2, h / 2 + 10]]).reshape(-1, 1, 2)
        q = cv2.perspectiveTransform(probe, H).reshape(-1, 2)
        vx, vy = q[1] - q[0], q[2] - q[0]
        nx, ny = float(np.linalg.norm(vx) / 10.0), float(np.linalg.norm(vy) / 10.0)
        if nx < 1e-4 or ny < 1e-4 or max(nx / ny, ny / nx) > 2.2:
            return 0, len(good), 0.0, 0.0, 0.0, None
        s = math.sqrt(nx * ny)
        zoom = float(s / (view.shape[1] / float(w)))
        roll = float(math.degrees(math.atan2(vx[1], vx[0])))
        return n, len(good), spread, zoom, roll, H

    def score(self, view: np.ndarray, view_skip: tuple | None = None,
              nfeatures: int = 4000) -> tuple[int, int, float, float, float]:
        n, mt, sp, zm, rl, _ = self.score_with_H(view, view_skip, nfeatures=nfeatures)
        return n, mt, sp, zm, rl


def effective(inliers: int, spread: float, zoom: float = 1.0, roll: float = 0.0) -> float:
    """Inliers discounted when they cover a small part of the frame, magnify the frame, or tilt it."""
    f_spread = 0.3 + 0.7 * min(1.0, spread / 0.25)
    f_zoom = 1.0 / (1.0 + 3.0 * abs(math.log(max(zoom, 1e-3)))) if zoom > 0 else 0.0
    f_roll = 1.0 if abs(roll) <= 15 else 1.0 / (1.0 + (abs(roll) - 15.0) / 15.0)
    return inliers * f_spread * f_zoom * f_roll


def equiv_focal_mm(hfov: float) -> float:
    """35 mm equivalent focal length for a horizontal field of view (36 mm frame width)."""
    return 18.0 / math.tan(math.radians(hfov) / 2.0)


def vfov_of(hfov: float, aspect: float) -> float:
    return math.degrees(2 * math.atan(math.tan(math.radians(hfov) / 2.0) / aspect))


# ---------------------------------------------------------------- search

def parse_headings(args) -> list[float]:
    if args.headings:
        parts = [float(x) for x in args.headings.split(":")]
        lo, hi = parts[0], parts[1]
        step = parts[2] if len(parts) > 2 else 12.0
        n = max(1, int(round((hi - lo) / step)))
        raw = [lo + i * step for i in range(n + 1)]
    elif args.heading is not None:
        s = args.spread if args.spread is not None else 30.0
        step = args.heading_step or 6.0
        n = max(1, int(round(2 * s / step)))
        raw = [args.heading - s + i * step for i in range(n + 1)]
    else:
        raw = [i * 12.0 for i in range(30)]
    seen, out = set(), []
    for h in raw:
        k = round(h % 360.0, 3)
        if k not in seen:
            seen.add(k)
            out.append(h)
    return out


def _tangent_headings(args, step: float = 45.0) -> list[float]:
    """Minimal heading set covering the requested arc with wide overlapping tangent views."""
    if args.headings:
        parts = [float(x) for x in args.headings.split(":")]
        lo, hi = parts[0], parts[1]
        span = abs(hi - lo)
        if span >= 330:
            raw = [i * step for i in range(int(round(360.0 / step)))]
        else:
            n = max(1, int(math.ceil(span / step)))
            s = span / n if n > 0 else step
            raw = [lo + i * s for i in range(n + 1)]
    elif args.heading is not None:
        sp = args.spread if args.spread is not None else 30.0
        if sp >= 165:
            raw = [i * step for i in range(int(round(360.0 / step)))]
        elif sp <= step * 0.6:
            raw = [args.heading]
        else:
            n = max(1, int(math.ceil(2.0 * sp / step)))
            s = (2.0 * sp) / n
            raw = [args.heading - sp + i * s for i in range(n + 1)]
    else:
        raw = [i * step for i in range(int(round(360.0 / step)))]
    seen, out = set(), []
    for h in raw:
        k = round(h % 360.0, 2)
        if k not in seen:
            seen.add(k)
            out.append(h % 360.0)
    return out


def _tangent_pitches(pitches: list[float]) -> list[float]:
    """Choose minimal pitch ring(s) so a 4:3 wide tangent view (~73° vfov) covers every requested pitch."""
    lo, hi = min(pitches), max(pitches)
    mid = 0.5 * (lo + hi)
    if hi - lo <= 35.0:
        return [round(mid, 1)]
    out, cur = [], lo + 15.0
    while cur < hi:
        out.append(round(cur, 1))
        cur += 35.0
    return out or [round(mid, 1)]


def _skip_for(source, pano: dict) -> tuple | None:
    try:
        return source.view_skip(pano)
    except TypeError:
        return source.view_skip()


def _run_pool(fn, jobs, workers: int) -> list:
    if workers <= 1 or len(jobs) <= 1:
        return [fn(j) for j in jobs]
    prev = cv2.getNumThreads()
    cv2.setNumThreads(1)
    try:
        with ThreadPoolExecutor(workers) as ex:
            return list(ex.map(fn, jobs))
    finally:
        cv2.setNumThreads(prev)


def search(still: Still, source, panos: list[dict], headings: list[float],
           fovs: list[float], pitches: list[float], workers: int, width: int,
           nfeatures: int = 4000) -> list[dict]:
    """Score every (panorama, heading, pitch, fov) combination; returns rows sorted by effective score."""
    jobs = [(p, hd, pt, fv) for p in panos for hd in headings for pt in pitches for fv in fovs]
    return sorted(_score_jobs(still, source, jobs, workers, width, nfeatures), key=_score_order)


def _score_order(row: dict) -> tuple:
    return -row["effective"], -row["inliers"], -row["matches"]


def _score_jobs(still: Still, source, jobs: list[tuple], workers: int, width: int,
                nfeatures: int = 4000) -> list[dict]:
    """Evaluate a batch in input order so callers can retain their own tie breaks."""
    w = width
    h = int(round(w * still.size[1] / still.size[0]))

    def one(job):
        p, hd, pt, fv = job
        view = source.view(p, hd, pt, fv, w, h)
        inl, mt, sp, zm, rl = still.score(view, _skip_for(source, p), nfeatures=nfeatures)
        return {"pano": p, "heading": hd % 360.0, "pitch": pt, "hfov": fv, "inliers": inl, "matches": mt,
                "spread": round(sp, 3), "zoom": round(zm, 3), "roll": round(rl, 1),
                "effective": round(effective(inl, sp, zm, rl), 1)}

    return _run_pool(one, jobs, workers)


def tangent_coarse(still: Still, source, panos: list[dict], headings: list[float], pitches: list[float],
                   workers: int, view_width: int, tangent_fov: float = 90.0,
                   tangent_w: int = 960) -> tuple[list[dict], list[int]]:
    """Fast coarse pass: score wide tangent views and recover closed-form (heading, pitch, hfov) via H."""
    tangent_h = int(round(tangent_w * 0.75))  # 4:3 tangent view gives generous vertical FOV (~74° at hfov=90°)
    jobs = [(p, hd, pt) for p in panos for hd in headings for pt in pitches]

    def one(job):
        p, hd, pt = job
        view = source.view(p, hd, pt, tangent_fov, tangent_w, tangent_h)
        inl, mt, sp, zm, rl, H = still.score_with_H(view, _skip_for(source, p), nfeatures=3000)
        est = (recover_pose_from_H(H, still.size, hd, pt, tangent_fov, tangent_w, tangent_h)
               if H is not None and inl >= 6 else None)
        return p, hd, pt, inl, mt, sp, zm, rl, est

    raw = _run_pool(one, jobs, workers)

    raw_inliers = [r[3] for r in raw]
    # Collect recovered pose proposals (deduplicated per panorama) + fallback best tangent view per pano.
    proposals: list[tuple[dict, float, float, float]] = []
    seen_prop: set[tuple[str, int, int, int]] = set()
    best_by_pano: dict[str, tuple] = {}
    for item in raw:
        p, hd, pt, inl, mt, sp, zm, rl, est = item
        pid = p["id"]
        if pid not in best_by_pano or inl > best_by_pano[pid][3]:
            best_by_pano[pid] = item
        if est is not None:
            eh, ep, ef = est
            key = (pid, int(round(eh / 6.0)), int(round(ep / 6.0)), int(round(ef / 8.0)))
            if key not in seen_prop:
                seen_prop.add(key)
                proposals.append((p, eh, ep, ef))
    for pid, item in best_by_pano.items():
        p, hd, pt, inl, _, _, _, _, est = item
        if est is None:
            proposals.append((p, hd, pt, 50.0))

    w = view_width
    h = int(round(w * still.size[1] / still.size[0]))

    def eval_prop(job):
        p, hd, pt, fv = job
        view = source.view(p, hd, pt, fv, w, h)
        inl, mt, sp, zm, rl = still.score(view, _skip_for(source, p), nfeatures=3000)
        return {"pano": p, "heading": hd % 360.0, "pitch": round(pt, 1), "hfov": round(fv, 1),
                "inliers": inl, "matches": mt, "spread": round(sp, 3), "zoom": round(zm, 3),
                "roll": round(rl, 1), "effective": round(effective(inl, sp, zm, rl), 1)}

    rows = _run_pool(eval_prop, proposals, workers)
    rows.sort(key=lambda r: (-r["effective"], -r["inliers"], -r["matches"]))
    return rows, raw_inliers


def _h_step(still: Still, source, seed: dict, width: int) -> dict:
    """One closed-form homography update on a single panorama."""
    w = width
    h = int(round(w * still.size[1] / still.size[0]))
    cur = seed
    for _ in range(2):
        v = source.view(cur["pano"], cur["heading"], cur["pitch"], cur["hfov"], w, h)
        inl, mt, sp, zm, rl, H = still.score_with_H(v, _skip_for(source, cur["pano"]), nfeatures=4000)
        cur_full = {"pano": cur["pano"], "heading": cur["heading"] % 360.0, "pitch": round(cur["pitch"], 1),
                    "hfov": round(cur["hfov"], 1), "inliers": inl, "matches": mt, "spread": round(sp, 3),
                    "zoom": round(zm, 3), "roll": round(rl, 1),
                    "effective": round(effective(inl, sp, zm, rl), 1)}
        if cur_full["effective"] >= cur["effective"]:
            cur = cur_full
        if H is None or inl < 8:
            break
        est = recover_pose_from_H(H, still.size, cur["heading"], cur["pitch"], cur["hfov"], w, h)
        if est is None:
            break
        eh, ep, ef = est
        dh = abs(((eh - cur["heading"] + 180.0) % 360.0) - 180.0)
        if dh < 0.8 and abs(ep - cur["pitch"]) < 0.8 and abs(ef - cur["hfov"]) < 1.0:
            break
        nxt = search(still, source, [cur["pano"]], [eh], [round(ef, 1)], [round(ep, 1)], 1, width, nfeatures=4000)[0]
        if nxt["effective"] > cur["effective"]:
            cur = nxt
        else:
            break
    return cur


def refine(still: Still, source, rows: list[dict], workers: int, width: int, keep: int = 5) -> list[dict]:
    """Second pass around the best coarse panoramas: homography update + compact local 3D refinement."""
    seeds = []
    for r in rows:
        if all(r["pano"]["id"] != s["pano"]["id"] for s in seeds):
            seeds.append(r)
        if len(seeds) >= keep:
            break
    out = []
    for s in seeds:
        c = _h_step(still, source, s, width)
        out.append(c)
        hds = [c["heading"] + d for d in (-6.0, -3.0, 0.0, 3.0, 6.0)]
        pts = sorted({max(-55.0, min(65.0, round(c["pitch"] + d, 1))) for d in (-4.0, 0.0, 4.0)})
        fvs = sorted({max(12.0, min(115.0, round(c["hfov"] * k, 1))) for k in (0.86, 1.0, 1.16)})
        out += search(still, source, [c["pano"]], hds, fvs, pts, workers, width, nfeatures=4000)
    out.sort(key=lambda r: (-r["effective"], -r["inliers"], -r["matches"]))
    return out


def polish(still: Still, source, best: dict, workers: int, width: int) -> dict:
    """Last pass: homography step + coordinate-separable 1° polish + tight 3x3x3 neighborhood."""
    c = _h_step(still, source, best, width)
    # The three 1D sweeps all start at the same pose. Keep their tie order,
    # sharing exact scores only within this panorama and this polish call.
    scored = {}

    def evaluate(poses):
        missing = list(dict.fromkeys(pose for pose in poses if pose not in scored))
        jobs = [(best["pano"], *pose) for pose in missing]
        scored.update(zip(missing, _score_jobs(still, source, jobs, workers, width)))

    axes = [
        ([c["heading"] + d for d in (-3.0, -2.0, -1.0, 1.0, 2.0, 3.0)], [c["pitch"]], [c["hfov"]]),
        ([c["heading"]], sorted({max(-55.0, min(65.0, round(c["pitch"] + d, 1))) for d in (-3.0, -2.0, -1.0, 1.0, 2.0, 3.0)}), [c["hfov"]]),
        ([c["heading"]], [c["pitch"]], sorted({max(12.0, min(115.0, round(c["hfov"] * k, 1))) for k in (0.92, 0.96, 1.04, 1.08)})),
    ]
    sweeps = [[(hd, pt, fv) for hd in hds for pt in pts for fv in fvs] for hds, pts, fvs in axes]
    evaluate(pose for sweep in sweeps for pose in sweep)
    for sweep in sweeps:
        cand = min((scored[pose] for pose in sweep), key=_score_order)
        if cand["effective"] > c["effective"]:
            c = cand
    # Joint 3x3x3 neighborhood at 1° / ±3%
    hds = [c["heading"] + d for d in (-1.0, 0.0, 1.0)]
    pts = sorted({max(-55.0, min(65.0, round(c["pitch"] + d, 1))) for d in (-1.0, 0.0, 1.0)})
    fvs = sorted({max(12.0, min(115.0, round(c["hfov"] * k, 1))) for k in (0.97, 1.0, 1.03)})
    joint = [(hd, pt, fv) for hd in hds for pt in pts for fv in fvs]
    evaluate(joint)
    cand = min((scored[pose] for pose in joint), key=_score_order)
    return cand if cand["effective"] >= c["effective"] else c


def dedupe_rows(rows: list[dict], heading_tol: float = 4.0, pitch_tol: float = 4.0,
                fov_tol: float = 5.0) -> list[dict]:
    """Remove near-duplicate poses on the same panorama so top lists and sheets show distinct alternatives."""
    kept: list[dict] = []
    for r in rows:
        pid = r["pano"]["id"]
        dup = False
        for k in kept:
            if k["pano"]["id"] != pid:
                continue
            dh = abs(((r["heading"] - k["heading"] + 180.0) % 360.0) - 180.0)
            dp = abs(r["pitch"] - k["pitch"])
            df = abs(r["hfov"] - k["hfov"])
            if dh <= heading_tol and dp <= pitch_tol and df <= fov_tol:
                dup = True
                break
        if not dup:
            kept.append(r)
    return kept


def row_out(r: dict, center: tuple[float, float], still: Still, source) -> dict:
    p = r["pano"]
    aspect = still.size[0] / still.size[1]
    return {"pano_id": p["id"], "lat": round(p["lat"], 6), "lon": round(p["lon"], 6),
            "dist_from_center_m": round(geo.distance(center, (p["lat"], p["lon"])), 1),
            "heading": round(r["heading"] % 360.0, 1), "pitch": round(r["pitch"], 1),
            "hfov": round(r["hfov"], 1), "vfov": round(vfov_of(r["hfov"], aspect), 1),
            "equiv_focal_mm": round(equiv_focal_mm(r["hfov"]), 1),
            "inliers": r["inliers"], "matches": r["matches"], "spread": r.get("spread", 0.0),
            "zoom": r.get("zoom", 1.0), "roll": r.get("roll", 0.0),
            "effective": r.get("effective", 0.0), "date": p.get("date", ""), "road": p.get("road", "")}


def sheet(still: Still, rows: list[dict], source, out: Path, width: int) -> None:
    h = int(round(width * still.size[1] / still.size[0]))
    f = _vendor.font(max(14, width // 40))
    # Prefer distinct panoramas first so visual confirmation compares real spatial candidates.
    distinct_pano: list[dict] = []
    rest: list[dict] = []
    seen_p: set[str] = set()
    for r in rows:
        if r["pano"]["id"] not in seen_p:
            seen_p.add(r["pano"]["id"])
            distinct_pano.append(r)
        else:
            rest.append(r)
    top = (distinct_pano + rest)[:6]
    cols = 3
    rows_n = 1 + (len(top) + cols - 1) // cols
    S = Image.new("RGB", (cols * width, rows_n * (h + 26)), "black")
    d = ImageDraw.Draw(S)
    still_im = Image.fromarray(cv2.cvtColor(still.bgr, cv2.COLOR_BGR2RGB)).resize((width, h), Image.LANCZOS)
    S.paste(still_im, (0, 26))
    d.text((6, 3), "still (cleaned frame)", fill="yellow", font=f)
    b = rows[0]
    view = source.view(b["pano"], b["heading"], b["pitch"], b["hfov"], width, h)
    view_im = Image.fromarray(cv2.cvtColor(view, cv2.COLOR_BGR2RGB))
    S.paste(view_im, (width, 26))
    d.text((width + 6, 3), f"best view  h{b['heading'] % 360:.0f} p{b['pitch']:+.0f} fov{b['hfov']:.0f} "
                          f"inliers {b['inliers']}", fill="lime", font=f)
    blend = Image.blend(still_im, view_im, 0.5)
    S.paste(blend, (2 * width, 26))
    d.text((2 * width + 6, 3), "50/50 blend", fill="cyan", font=f)
    for i, r in enumerate(top):
        x, y = (i % cols) * width, (h + 26) + (i // cols) * (h + 26)
        v = source.view(r["pano"], r["heading"], r["pitch"], r["hfov"], width, h)
        S.paste(Image.fromarray(cv2.cvtColor(v, cv2.COLOR_BGR2RGB)), (x, y + 26))
        dt = f" {r['pano'].get('date')}" if r["pano"].get("date") else ""
        d.text((x + 6, y + 3), f"#{i + 1} inl {r['inliers']}/{r['matches']} h{r['heading'] % 360:.0f} "
                              f"p{r['pitch']:+.0f} fov{r['hfov']:.0f} {r['pano']['lat']:.5f},{r['pano']['lon']:.5f}{dt}",
               fill="white", font=f)
    S.save(out, quality=88)


def _year_of(date_str: str | None) -> int | None:
    try:
        return int(str(date_str)[:4])
    except (TypeError, ValueError):
        return None


def _run_dino_rank(still_path: Path, skip: list[tuple[float, float, float, float]],
                   source, panos: list[dict], headings: list[float], pitches: list[float],
                   proxy: str | None, top: int = 12,
                   focus: list[tuple[float, float, float, float]] | None = None) -> dict | None:
    """Invoke _dino.py lazily on rendered tangent views when RootSIFT struggles across domains."""
    dino_script = Path(__file__).resolve().parent / "_dino.py"
    if not dino_script.exists():
        return None
    w, h = 640, 480
    with _vendor.temp_dir(prefix="kino_dino_") as tmp:
        tdir = Path(tmp)
        meta = []
        idx = 0
        for p in panos:
            for hd in headings:
                for pt in pitches:
                    v = source.view(p, hd, pt, 90.0, w, h)
                    fp = tdir / f"v_{idx:04d}.jpg"
                    _vendor.imwrite_unicode(str(fp), v, [cv2.IMWRITE_JPEG_QUALITY, 90])
                    meta.append({"idx": idx, "pano_id": p["id"], "heading": float(hd), "pitch": float(pt),
                                 "hfov": 90.0, "w": w, "h": h, "file": str(fp)})
                    idx += 1
        meta_path = tdir / "views.json"
        out_path = tdir / "dino_rank.json"
        meta_path.write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
        cmd = [_vendor.uv_bin(), "run", str(dino_script), "rank-views",
               "--still", str(still_path), "--views-json", str(meta_path),
               "--top", str(top), "--out", str(out_path)]
        for x0, y0, x1, y1 in skip:
            cmd += ["--skip", f"{x0},{y0},{x1},{y1}"]
        for x0, y0, x1, y1 in (focus or []):
            cmd += ["--focus", f"{x0},{y0},{x1},{y1}"]
        if proxy:
            cmd += ["--proxy", proxy]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=_vendor.utf8_env(), timeout=180)
            if r.returncode != 0 or not out_path.exists():
                print(f"  dino fallback unavailable: {(r.stderr or r.stdout).strip()[:160]}", file=sys.stderr)
                return None
            return json.loads(out_path.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            print(f"  dino fallback skipped: {e}", file=sys.stderr)
            return None


def _run_dino_pairs(still_path: Path, skip: list[tuple[float, float, float, float]],
                    views: list[np.ndarray], proxy: str | None,
                    focus: list[tuple[float, float, float, float]] | None = None) -> list[dict | None]:
    """Score one or more candidate views in a single DINOv2 model load."""
    dino_script = Path(__file__).resolve().parent / "_dino.py"
    if not dino_script.exists() or not views:
        return [None] * len(views)
    with _vendor.temp_dir(prefix="kino_dinop_") as tmp:
        tdir = Path(tmp)
        targets = []
        for i, v in enumerate(views):
            vp = tdir / f"v_{i}.jpg"
            _vendor.imwrite_unicode(str(vp), v, [cv2.IMWRITE_JPEG_QUALITY, 92])
            targets.append({"idx": i, "file": str(vp)})
        tjson = tdir / "targets.json"
        out_path = tdir / "pairs.json"
        tjson.write_text(json.dumps(targets), encoding="utf-8")
        cmd = [_vendor.uv_bin(), "run", str(dino_script), "align-pairs",
               "--still", str(still_path), "--targets-json", str(tjson), "--out", str(out_path)]
        for x0, y0, x1, y1 in skip:
            cmd += ["--skip", f"{x0},{y0},{x1},{y1}"]
        for x0, y0, x1, y1 in (focus or []):
            cmd += ["--focus", f"{x0},{y0},{x1},{y1}"]
        if proxy:
            cmd += ["--proxy", proxy]
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", env=_vendor.utf8_env(), timeout=150)
            if r.returncode != 0 or not out_path.exists():
                return [None] * len(views)
            return json.loads(out_path.read_text(encoding="utf-8")).get("results", [None] * len(views))
        except Exception:  # noqa: BLE001
            return [None] * len(views)


def _dino_semantic_locked(d: dict | None, med_sim: float) -> bool:
    """Strict dual gate for accepting a semantic-geometric pose without >=15 SIFT inliers."""
    if not d:
        return False
    sim = float(d.get("glob_sim") or 0.0)
    inl = int(d.get("inliers") or 0)
    msim = float(d.get("mean_inlier_sim") or 0.0)
    sp = float(d.get("spread") or 0.0)
    zm = float(d.get("zoom") or 0.0)
    return (sim >= 0.62 and (sim - med_sim) >= 0.14 and inl >= 20 and msim >= 0.66
            and sp >= 0.20 and 0.72 <= zm <= 1.38)


def cmd_align(args) -> None:
    t0 = time.time()
    proxy = args.proxy
    cache = _vendor.cache_dir("gsv")
    center = _vendor.parse_latlon(args.at)
    skip = [tuple(float(v) for v in s.split(",")) for s in (args.skip or [])]
    focus = [tuple(float(v) for v in s.split(",")) for s in (args.focus or [])]
    if args.still_json:
        sj = json.loads(Path(args.still_json).read_text(encoding="utf-8"))
        skip += [tuple(b) for b in sj.get("skip_boxes_frac", [])]
    still = Still(args.still, skip, max_side=args.max_side, focus=focus or None, sift_backend=args.sift_backend)
    if not still.kp:
        raise SystemExit("no keypoints in the still after masking; check --skip boxes")
    source = make_source(args.engine, center[0], center[1], proxy, cache, args.zoom)
    raw_panos = (source.panos(center[0], center[1], args.radius, args.panos, args.spacing, include_tunnels=args.include_tunnels) if source.name == 'baidu' else source.panos(center[0], center[1], args.radius, args.panos, args.spacing))
    if not raw_panos:
        raise SystemExit(f"no {source.label} panorama within {args.radius:.0f} m of {center[0]},{center[1]}; "
                         "widen --radius, or switch --engine (Google has no coverage in mainland China)")
    nearest_pano_dist_m = round(min(geo.distance(center, (p["lat"], p["lon"])) for p in raw_panos), 1)
    print(f"{len(raw_panos)} {source.label} panoramas within {args.radius:.0f} m "
          f"(nearest {nearest_pano_dist_m} m); preparing …", file=sys.stderr)
    panos, dropped = source.prepare(raw_panos, args.allow_uncalibrated)
    if dropped:
        print(f"  {len(dropped)} panorama(s) could not be calibrated reliably and are left out "
              f"(--allow-uncalibrated keeps them)", file=sys.stderr)
    if not panos:
        raise SystemExit("every panorama around the spot was fetched but none could be calibrated to north; "
                         "retry with --allow-uncalibrated and treat headings as approximate, or widen --radius")
    meta = source.dates(panos)

    fovs = [float(x) for x in args.fov.split(",")]
    pitches = [float(x) for x in args.pitch.split(",")]
    width = args.view_width

    if args.coarse_mode == "grid":
        headings = parse_headings(args)
        coarse = search(still, source, panos, headings, fovs, pitches, args.workers, width)
        raw_inliers = [r["inliers"] for r in coarse]
        n_coarse = len(coarse)
    else:
        t_headings = _tangent_headings(args, step=45.0)
        t_pitches = _tangent_pitches(pitches)
        coarse, raw_inliers = tangent_coarse(still, source, panos, t_headings, t_pitches,
                                             args.workers, width, tangent_fov=90.0, tangent_w=960)
        n_coarse = len(panos) * len(t_headings) * len(t_pitches) + len(coarse)
        # Telephoto safety net: when narrow FOV is expected or wide 90° sweep is weak, also scan a 50° ring.
        if (not coarse or coarse[0]["inliers"] < 18) and min(fovs) <= 35.0:
            tele_h = _tangent_headings(args, step=25.0)
            tele_rows, tele_inl = tangent_coarse(still, source, panos, tele_h, t_pitches,
                                                 args.workers, width, tangent_fov=50.0, tangent_w=768)
            raw_inliers.extend(tele_inl)
            n_coarse += len(panos) * len(tele_h) * len(t_pitches) + len(tele_rows)
            coarse = sorted(coarse + tele_rows, key=lambda r: (-r["effective"], -r["inliers"], -r["matches"]))

    fine = refine(still, source, coarse, args.workers, width, keep=args.keep)
    best = polish(still, source, fine[0], args.workers, width)

    # Optional historical-capture check when --film-year is provided and latest panoramas are weak.
    history_tried: list[str] = []
    if (args.film_year or args.try_history) and best["inliers"] < 20 and meta.get("history"):
        hist = [h for h in meta["history"] if h.get("id") and h["id"] not in {p["id"] for p in panos}]
        if args.film_year:
            hist.sort(key=lambda h: abs((_year_of(h.get("date")) or 9999) - args.film_year))
        else:
            hist.sort(key=lambda h: h.get("date") or "9999")
        cand_hist = [{"id": h["id"], "lat": h["wgs"][0], "lon": h["wgs"][1],
                      "date": _vendor.fmt_date(h.get("date")), "road": ""} for h in hist[:3]]
        if cand_hist:
            print(f"  checking {len(cand_hist)} historical capture(s) nearer film year …", file=sys.stderr)
            h_kept, _ = source.prepare(cand_hist, allow_uncalibrated=True)
            if h_kept:
                history_tried = [f"{p['id']}({p.get('date') or '?'})" for p in h_kept]
                # Uncalibrated historical captures need a full 360° tangent sweep regardless of --heading.
                h_headings = [i * 45.0 for i in range(8)]
                h_coarse, h_inl = tangent_coarse(still, source, h_kept, h_headings, _tangent_pitches(pitches),
                                                 args.workers, width, tangent_fov=90.0, tangent_w=960)
                raw_inliers.extend(h_inl)
                n_coarse += len(h_kept) * 8 + len(h_coarse)
                if h_coarse:
                    h_fine = refine(still, source, h_coarse, args.workers, width, keep=min(3, len(h_kept)))
                    h_best = polish(still, source, h_fine[0], args.workers, width)
                    fine.extend(h_fine)
                    if h_best["effective"] > best["effective"]:
                        best = h_best

    # DINOv2 semantic + dense-patch geometric fallback when RootSIFT is below the 15-inlier floor
    # (cross-decade grain, twilight/night, snow/season change, CGI sky, or heavy foreground occlusion).
    dino_summary: dict | None = None
    best_dino: dict | None = None
    use_dino = (args.matcher == "dino") or (args.matcher == "auto" and best["inliers"] < 15)
    if use_dino:
        d_headings = _tangent_headings(args, step=45.0)
        d_pitches = _tangent_pitches(pitches)
        all_panos = list({p["id"]: p for p in panos}.values())
        dino_res = _run_dino_rank(args.still, skip, source, all_panos, d_headings, d_pitches, proxy, top=12, focus=focus or None)
        if dino_res and dino_res.get("top"):
            pano_map = {p["id"]: p for p in all_panos}
            med_sim = float(dino_res.get("median_crop_sim", 0.0))
            dino_seeds = []
            for item in dino_res["top"]:
                p_obj = pano_map.get(item["pano_id"])
                if not p_obj:
                    continue
                H_raw = item.get("H")
                est = None
                if H_raw is not None:
                    est = recover_pose_from_H(np.array(H_raw, dtype=np.float64),
                                              (still.bgr.shape[1], still.bgr.shape[0]),
                                              item["heading"], item["pitch"], item["hfov"], item["w"], item["h"])
                eh, ep, ef = est if est is not None else (item["heading"], item["pitch"], 50.0)
                cand = search(still, source, [p_obj], [eh], [round(ef, 1)], [round(ep, 1)], 1, width, nfeatures=4000)[0]
                cand["dino_crop_sim"] = item.get("crop_sim", 0.0)
                cand["dino_glob_sim"] = item.get("glob_sim", 0.0)
                cand["dino_inliers"] = item.get("inliers", 0)
                cand["dino_mean_sim"] = item.get("mean_inlier_sim", 0.0)
                dino_seeds.append(cand)
            if dino_seeds:
                # Re-score top distinct DINOv2-recovered poses with RootSIFT refine + exact DINO pair check.
                dino_seeds.sort(key=lambda r: (-(r["inliers"] >= 15), -r["effective"],
                                               -(r.get("dino_inliers", 0) * r.get("dino_mean_sim", 0.0) * max(0.2, r.get("dino_crop_sim", 0.0)))))
                d_fine = refine(still, source, dino_seeds[:3], args.workers, width, keep=min(3, len(dino_seeds)))
                d_best_sift = polish(still, source, d_fine[0], args.workers, width)
                fine.extend(d_fine)
                fine.extend(dino_seeds)
                if d_best_sift["effective"] > best["effective"]:
                    best = d_best_sift
                # If SIFT still did not reach 15, verify the strongest semantic-geometric DINOv2 candidate directly.
                if best["inliers"] < 15:
                    # Pick candidate with best combined DINOv2 + SIFT evidence (either d_best_sift or top dino_seed).
                    top_d = max(dino_seeds, key=lambda r: (r.get("dino_inliers", 0) * r.get("dino_mean_sim", 0.0)
                                                           * max(0.2, r.get("dino_crop_sim", 0.0))))
                    vh = int(round(width * still.size[1] / still.size[0]))
                    check_cands = [top_d]
                    if best["pano"]["id"] != top_d["pano"]["id"] or abs(best["heading"] - top_d["heading"]) > 10:
                        check_cands.append(best)
                    check_views = [source.view(c["pano"], c["heading"], c["pitch"], c["hfov"], width, vh) for c in check_cands]
                    pair_res = _run_dino_pairs(args.still, skip, check_views, proxy, focus=focus or None)
                    dp = pair_res[0]
                    if len(pair_res) > 1 and pair_res[1]:
                        dp_b = pair_res[1]
                        if not dp or (dp_b.get("glob_sim", 0) * max(1, dp_b.get("inliers", 0)) > dp.get("glob_sim", 0) * max(1, dp.get("inliers", 0))):
                            dp, top_d = dp_b, check_cands[1]
                    best_dino = dp
                    dino_summary = {
                        "median_crop_sim": med_sim,
                        "total_views": dino_res.get("total_views", 0),
                        "best_glob_sim": (dp or {}).get("glob_sim"),
                        "best_inliers": (dp or {}).get("inliers"),
                        "best_mean_sim": (dp or {}).get("mean_inlier_sim"),
                        "best_spread": (dp or {}).get("spread"),
                        "best_zoom": (dp or {}).get("zoom"),
                        "semantic_locked": _dino_semantic_locked(dp, med_sim),
                    }
                    # Adopt the DINOv2-recovered pose if it is semantically locked OR beats random SIFT noise strongly.
                    if dino_summary["semantic_locked"] or (top_d["inliers"] >= best["inliers"] and (dp or {}).get("glob_sim", 0) >= 0.60):
                        best = top_d

    rows = [best] + [r for r in fine if r is not best]
    rows.sort(key=lambda r: (0 if r is best else 1, -r["effective"], -r["inliers"], -r["matches"]))
    rows = dedupe_rows(rows)

    date_note = ""
    if not best["pano"].get("date") and hasattr(source, "date_of"):
        res = source.date_of(best["pano"])
        if "error" in res:
            date_note = res["error"]
        else:
            best["pano"]["date"] = res.get("date") or ""
            meta["dates_seen"] = sorted(set(meta.get("dates_seen") or []) | set(res.get("dates_seen") or []))
            if not meta.get("history"):
                meta["history"] = [{"id": h["id"], "wgs": h["wgs"], "date": h.get("date")}
                                   for h in res.get("history", [])]
                meta["current"] = {"id": res["id"], "wgs": res["wgs"], "date": res.get("date")}
            meta["address"] = meta.get("address") or res.get("address", "")

    # For Baidu, ensure captures reflects the winning panorama's own timeline if available.
    if source.name == "baidu" and best["pano"].get("timeline"):
        meta["current"] = {"id": best["pano"]["id"], "wgs": [best["pano"]["lat"], best["pano"]["lon"]],
                           "date": best["pano"].get("date")}
        meta["history"] = [{"id": t["id"], "wgs": [best["pano"]["lat"], best["pano"]["lon"]], "date": t.get("date")}
                           for t in best["pano"]["timeline"] if t["id"] != best["pano"]["id"]]
        meta["dates_seen"] = sorted(set(meta.get("dates_seen") or []) |
                                    {t["date"] for t in best["pano"]["timeline"] if t.get("date")})

    others = [r for r in rows[1:] if r["pano"]["id"] != best["pano"]["id"] and r["inliers"] >= 0.6 * best["inliers"]]
    spread = max((geo.distance((best["pano"]["lat"], best["pano"]["lon"]), (r["pano"]["lat"], r["pano"]["lon"]))
                  for r in others), default=0.0)
    coarse_sorted = sorted(raw_inliers)
    median = coarse_sorted[len(coarse_sorted) // 2] if coarse_sorted else 0
    second = next((r for r in rows[1:] if r["pano"]["id"] != best["pano"]["id"]), None)
    margin = {
        "coarse_median_inliers": median,
        "best_over_median": round(best["inliers"] / median, 1) if median else (float(best["inliers"]) if best["inliers"] else None),
        "next_panorama_inliers": second["inliers"] if second else None,
        "next_panorama_heading": round(second["heading"], 1) if second else None,
    }
    best_cal = (getattr(source, "cals", {}) or {}).get(best["pano"]["id"], {})
    out = {
        "still": str(args.still), "still_size": list(still.size), "skip_boxes_frac": [list(s) for s in skip], "focus_boxes_frac": [list(f) for f in focus],
        "engine": source.name, "engine_label": source.label,
        "search": {"center": list(center), "radius_m": args.radius, "panoramas": len(panos),
                   "nearest_pano_dist_m": nearest_pano_dist_m, "zoom": args.zoom,
                   "coarse_mode": args.coarse_mode, "fov": fovs, "pitch": pitches,
                   "coarse_evaluations": n_coarse, "refined_evaluations": len(fine),
                   "history_tried": history_tried,
                   "seconds": round(time.time() - t0, 1), "dates_seen": meta.get("dates_seen", []),
                   "address": meta.get("address", "")},
        "best": {**row_out(best, center, still, source),
                 "north_calibrated": bool(best_cal.get("usable", True)),
                 "semantic_locked": bool((dino_summary or {}).get("semantic_locked", False)),
                 "confidence_basis": ("sift" if best["inliers"] >= 15
                                      else "dino-semantic" if (dino_summary or {}).get("semantic_locked")
                                      else "unconfirmed"),
                 "dino": best_dino},
        "top": [row_out(r, center, still, source) for r in rows[:10]],
        "captures": {"current": meta.get("current"), "history": meta.get("history", []),
                     "dates_seen": meta.get("dates_seen", [])},
        "position_spread_m": round(spread, 1),
        "margin": margin,
        "dino": dino_summary,
        "date_note": date_note,
        "calibration": getattr(source, "cals", {}),
        "reading": {
            "margin": "best_over_median is the winner's inliers divided by the median of the coarse sweep; "
                      "next_panorama_* is the best pose from a different panorama. A small margin with a high "
                      "inlier count means a repetitive scene, not a confident pose",
            "inliers": "RootSIFT + RANSAC inliers between the still and the projected street view; >= 15 is a geometric "
                       "agreement worth opening, single digits means 'look at the sheet', not 'wrong place'",
            "position": "the street-view car's position; the film camera stood within a few metres of it unless the "
                        "frame shows otherwise",
            "position_spread_m": "distance to the farthest panorama that scored within 60% of the best: a lower bound "
                                 "on how well the position is pinned",
            "date": "capture date of the panorama the pose stands on; empty with a date_note when the metadata "
                    "endpoint could not be tied to it",
        },
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    view = source.high_res_view(best["pano"], best["heading"], best["pitch"], best["hfov"], 1280,
                                int(round(1280 * still.size[1] / still.size[0])))
    _vendor.imwrite_unicode(str(Path(args.out).with_name(Path(args.out).stem + "_best_view.jpg")), view,
                [cv2.IMWRITE_JPEG_QUALITY, 92])
    sheet(still, rows, source, Path(args.out).with_name(Path(args.out).stem + ".jpg"), width)
    print(f"engine {source.label}  mode {args.coarse_mode}  panoramas {len(panos)} (nearest {nearest_pano_dist_m} m)  "
          f"coarse {n_coarse}  refined {len(fine)}  {out['search']['seconds']}s")
    print(f"{'#':>2} {'eff':>6} {'inl':>4} {'match':>5} {'head':>5} {'pitch':>5} {'hfov':>5} {'focal':>5} {'zoom':>5} {'roll':>5}  position")
    for i, r in enumerate(out["top"][:8]):
        print(f"{i + 1:>2} {r['effective']:>6.0f} {r['inliers']:>4} {r['matches']:>5} {r['heading']:>5.0f} {r['pitch']:>5.0f} "
              f"{r['hfov']:>5.0f} {r['equiv_focal_mm']:>5.0f} {r['zoom']:>5.2f} {r['roll']:>5.0f}  {r['lat']:.5f},{r['lon']:.5f}  {r['date']}")
    print(f"position spread {out['position_spread_m']} m; captures seen: {', '.join(out['search']['dates_seen']) or 'unknown'}")
    if out["best"]["date"]:
        print(f"the pose stands on a capture from {out['best']['date']}")
    elif date_note:
        print(f"capture date of the pose's panorama: unknown ({date_note})")
    if not out["best"].get("north_calibrated", True):
        print("note: the winning panorama's compass north could not be calibrated (heading is in panorama coordinates)")
    if dino_summary:
        print(f"dino fallback: glob_sim={dino_summary.get('best_glob_sim')} (median {dino_summary.get('median_crop_sim')})  "
              f"patch_inliers={dino_summary.get('best_inliers')}  mean_sim={dino_summary.get('best_mean_sim')}  "
              f"semantic_locked={dino_summary.get('semantic_locked')}")
    if out["best"]["inliers"] < 15 and not out["best"].get("semantic_locked"):
        print("no confident pose. What that usually means, in order of likelihood:\n"
              f"  1. no {source.label} panorama stands where the camera stood (pedestrian areas, interiors, private "
              "grounds): widen --radius, or accept a place-level answer\n"
              "  2. the frame is a set or effects work: run setgate.py before spending more search\n"
              "  3. the frame is a long lens or a steep angle: try --fov 20,35,50 and --pitch 0,10,20, or --film-year YYYY\n"
              "  4. the place is wrong: go back to the candidate list")
    print(f"-> {args.out}  {Path(args.out).with_suffix('.jpg')}")


def cmd_render(args) -> None:
    pose = json.loads(Path(args.pose).read_text(encoding="utf-8"))
    b = pose["best"]
    sz = pose.get("still_size") or [16, 9]
    aspect = sz[0] / sz[1]
    hfov = args.hfov or b["hfov"]
    w = args.width
    h = int(round(w / aspect))
    source = make_source(pose.get("engine", "gsv"), b["lat"], b["lon"], args.proxy, _vendor.cache_dir("gsv"), args.zoom)
    pano = {"id": args.pano_id or b["pano_id"], "lat": b["lat"], "lon": b["lon"]}
    view = source.high_res_view(pano, args.heading if args.heading is not None else b["heading"],
                                args.pitch if args.pitch is not None else b["pitch"], hfov, w, h)
    _vendor.imwrite_unicode(str(args.out), view, [cv2.IMWRITE_JPEG_QUALITY, 93])
    print(args.out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--proxy", default=None, help=_vendor.PROXY_HELP)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("align")
    a.add_argument("still", type=Path)
    a.add_argument("--at", required=True, help="lat,lon: the candidate spot (a landmark, a street corner, a plaza)")
    a.add_argument("--radius", type=float, default=60, help="metres around --at to search for panoramas")
    a.add_argument("--panos", type=int, default=12, help="max panoramas to try")
    a.add_argument("--spacing", type=float, default=5.0, help="min metres between panoramas")
    a.add_argument("--engine", default="auto", choices=["auto", "gsv", "baidu"],
                   help="auto picks Baidu inside mainland China and Google elsewhere")
    a.add_argument("--coarse-mode", default="auto", choices=["auto", "grid"],
                   help="auto uses wide tangent views + closed-form homography recovery (fast); grid is brute-force")
    add_sift_backend(a)
    a.add_argument("--matcher", default="auto", choices=["auto", "sift", "dino"],
                   help="auto runs fast RootSIFT first and falls back to DINOv2 semantic-patch matching if SIFT < 15 inliers")
    a.add_argument("--include-tunnels", action="store_true",
                   help="Baidu engine: include underground tunnel (隧道) panoramas instead of preferring surface roads")
    a.add_argument("--headings", help="lo:hi[:step] in degrees, e.g. 0:360:12")
    a.add_argument("--heading", type=float, help="centre heading when the rough direction is known")
    a.add_argument("--spread", type=float, help="degrees either side of --heading (default 30)")
    a.add_argument("--heading-step", type=float, help="step for the --heading mode (default 6)")
    a.add_argument("--fov", default="30,50,75", help="horizontal fields of view in degrees (also guides telephoto fallback)")
    a.add_argument("--pitch", default="0,10,20",
                   help="coarse pitch values in degrees; default covers level to looking up")
    a.add_argument("--film-year", type=int, help="if latest panoramas are weak, also check historical captures near this year")
    a.add_argument("--try-history", action="store_true", help="check earliest historical captures if latest panoramas are weak")
    a.add_argument("--zoom", type=int, default=3, help="panorama zoom: 3 = 4096x2048, 4 = 8192x4096")
    a.add_argument("--view-width", type=int, default=640, help="width of the projected views used for scoring")
    a.add_argument("--max-side", type=int, default=960, help="working size of the still")
    a.add_argument("--skip", action="append", default=[], help="x0,y0,x1,y1 as fractions of the still: ignore this box "
                                                                "(subtitles, logos, faces)")
    a.add_argument("--focus", action="append", default=[], help="x0,y0,x1,y1 as fractions of the still: match only inside "
                                                                 "these architectural boxes (e.g. below a VFX sky or around actors)")
    a.add_argument("--still-json", type=Path, help="still.json from still.py: its skip boxes are added")
    a.add_argument("--keep", type=int, default=5, help="how many coarse panoramas to refine")
    a.add_argument("--allow-uncalibrated", action="store_true",
                   help="keep panoramas whose north could not be established (their headings may be wrong)")
    a.add_argument("--workers", type=int, default=8)
    a.add_argument("--out", type=Path, required=True)
    r = sub.add_parser("render")
    r.add_argument("--pose", type=Path, required=True, help="align.json")
    r.add_argument("--out", type=Path, required=True)
    r.add_argument("--zoom", type=int, default=4)
    r.add_argument("--width", type=int, default=1280)
    r.add_argument("--pano-id")
    r.add_argument("--heading", type=float)
    r.add_argument("--pitch", type=float)
    r.add_argument("--hfov", type=float)
    args = ap.parse_args(_vendor.neg_coords(sys.argv[1:]))
    {"align": cmd_align, "render": cmd_render}[args.cmd](args)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    main()
