#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow", "numpy"]
# ///
"""Bootstrap for the vendored geo-sleuth scripts plus the small helpers the film layer shares.

Importing this module puts vendor/geo-sleuth/scripts on sys.path, so the film-layer scripts can
`import gsv`, `import geo`, `import sun` … directly. Nothing under vendor/ is modified.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import contextmanager
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
VENDOR = SKILL_DIR / "vendor" / "geo-sleuth"
VENDOR_SCRIPTS = VENDOR / "scripts"
if str(VENDOR_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(VENDOR_SCRIPTS))

from _net import PROXY_HELP, curl_args, fetch_bytes, resolve_proxy  # noqa: E402

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
WIKI_UA = "kino-sleuth/1.2 (https://github.com/DonkeyKing01/kino-sleuth; film-location-research)"


def neg_coords(argv: list[str]) -> list[str]:
    """Prefix negative coordinate pairs (e.g. -33.86,151.21) with a space so argparse treats them as values."""
    return [" " + a if re.match(r"^-\d[\d.]*(,-?[\d.]+)+$", a) else a for a in argv]


def is_mainland_china(lat: float, lon: float) -> bool:
    """True for mainland China (Baidu Panoramas / GCJ-02); False for Hong Kong, Macau, Taiwan and overseas."""
    import geo
    if geo._out_of_china(lat, lon):
        return False
    # Exclude Hong Kong, Macau, and Taiwan (all have full Google Street View & WGS84 mapping).
    if 22.14 <= lat <= 22.56 and 113.82 <= lon <= 114.45:
        return False  # Hong Kong
    if 22.10 <= lat <= 22.22 and 113.52 <= lon <= 113.60:
        return False  # Macau
    if 21.85 <= lat <= 25.35 and 119.30 <= lon <= 122.10:
        return False  # Taiwan
    return True


def parse_latlon(s: str) -> tuple[float, float]:
    """Parse 'lat,lon' with range validation."""
    parts = [x.strip() for x in s.split(",")]
    if len(parts) != 2:
        raise ValueError(f"expected lat,lon; got {s!r}")
    lat, lon = float(parts[0]), float(parts[1])
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        raise ValueError(f"coordinates out of range: {lat},{lon}")
    return lat, lon


def fmt_date(d: str | None) -> str:
    """Format capture dates consistently: YYYYMMDD -> YYYY-MM-DD, leaving YYYY-MM untouched."""
    s = str(d or "").strip()
    if re.fullmatch(r"\d{8}", s):
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    if re.fullmatch(r"\d{6}", s):
        return f"{s[:4]}-{s[4:6]}"
    return s


_CJK_FONT_CANDIDATES = (
    # Windows (Simplified/Traditional Chinese & Japanese)
    "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyh.ttf", "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/Deng.ttf", "C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/simsun.ttc",
    # macOS
    "/System/Library/Fonts/PingFang.ttc", "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc", "/System/Library/Fonts/Supplemental/Songti.ttc",
    # Linux (Debian/Ubuntu/Fedora/Arch CJK & fallback fonts)
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/google-noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansSC-Regular.otf",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)


def uv_bin() -> str:
    """Locate uv even inside GUI agent harnesses (Codex, Cursor, Claude Desktop) with stripped PATH."""
    found = shutil.which("uv")
    if found:
        return found
    home = Path.home()
    ext = ".exe" if sys.platform == "win32" else ""
    for cand in (
        home / ".local" / "bin" / f"uv{ext}",
        home / ".cargo" / "bin" / f"uv{ext}",
        Path(f"/opt/homebrew/bin/uv{ext}"),
        Path(f"/usr/local/bin/uv{ext}"),
    ):
        if cand.is_file():
            return str(cand)
    return "uv"


def _ascii_win_base(dirname: str) -> Path | None:
    """Return a verified writable ASCII-only directory on Windows, or None."""
    if sys.platform != "win32":
        return None
    pub = Path(os.environ.get("PUBLIC", r"C:\Users\Public"))
    sysdrv = Path(os.environ.get("SystemDrive", "C:") + "\\")
    candidates = [
        pub / "Documents" / dirname,
        pub / dirname,
        sysdrv / "Temp" / dirname,
    ]
    for c in candidates:
        if not str(c).isascii():
            continue
        try:
            c.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryFile(dir=c):
                pass
            return c
        except OSError:
            continue
    return None


def cache_dir(name: str) -> Path:
    """Cache root: .kino-cache/<name> in cwd (or an ASCII-safe dir on Windows when cwd is non-ASCII)."""
    env_root = os.environ.get("KINO_CACHE") or os.environ.get("CINE_CACHE")
    if env_root:
        root = Path(env_root)
    elif sys.platform == "win32" and not str(Path.cwd()).isascii():
        root = _ascii_win_base(".kino-cache") or Path(".kino-cache")
    else:
        root = Path(".kino-cache")
    p = root / name
    p.mkdir(parents=True, exist_ok=True)
    return p


def find_font_path() -> str | None:
    """Return the first readable CJK/Unicode TrueType font path on this system (GEO_FONT overrides)."""
    from PIL import ImageFont
    win_dir = os.environ.get("WINDIR") or os.environ.get("SystemRoot")
    extra = (f"{win_dir}/Fonts/msyh.ttc", f"{win_dir}/Fonts/msyh.ttf") if win_dir else ()
    for p in (os.environ.get("GEO_FONT", "").strip(), *extra, *_CJK_FONT_CANDIDATES):
        if not p:
            continue
        try:
            ImageFont.truetype(p, 20)
            return p
        except Exception:  # noqa: BLE001
            continue
    return None


def font(size: int):
    """Cross-platform CJK-capable font with scalable Pillow fallback so font.size is always available."""
    from PIL import ImageFont
    p = find_font_path()
    if p:
        try:
            return ImageFont.truetype(p, size)
        except Exception:  # noqa: BLE001
            pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def utf8_env() -> dict[str, str]:
    """Environment dict forcing UTF-8 stdio and ASCII-safe GEO_CACHE on Chinese Windows working dirs."""
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    if sys.platform == "win32" and not env.get("GEO_CACHE") and not str(Path.cwd()).isascii():
        safe_geo = _ascii_win_base(".geo-cache")
        if safe_geo is not None:
            env["GEO_CACHE"] = str(safe_geo)
    return env


def win_curl_flags() -> list[str]:
    """Disable Schannel CRL revocation failures on Windows curl.exe."""
    return ["--ssl-no-revoke"] if sys.platform == "win32" else []


def _timeout_left(timeout: float, deadline: float | None) -> float:
    """Cap each blocking step, including fallbacks, by the same monotonic deadline."""
    if deadline is None:
        return timeout
    remaining = deadline - time.monotonic()
    if remaining < 0.01:  # curl interprets a timeout rounded down to zero as unlimited
        raise TimeoutError("request budget exhausted")
    return min(timeout, remaining)


def fetch_bytes_safe(url: str, proxy: str | None = None, timeout: int = 20,
                     headers: dict | None = None, *, deadline: float | None = None) -> bytes:
    """Fetch raw bytes via curl, falling back to Python OpenSSL urllib on Windows Schannel/TLS errors."""
    h = {"User-Agent": UA, **(headers or {})}
    curl_timeout = _timeout_left(timeout, deadline)
    cmd = ["curl", "-q", "-fsSL", "--max-time", str(curl_timeout), *win_curl_flags(), *curl_args(proxy)]
    for name, value in h.items():
        cmd += ["-H", f"{name}: {value}"]
    try:
        r = subprocess.run(cmd + [url], capture_output=True, timeout=_timeout_left(timeout + 5, deadline))
        if r.returncode == 0:
            return r.stdout
        curl_err = f"curl exit {r.returncode}"
    except (OSError, subprocess.TimeoutExpired) as e:
        curl_err = str(e)

    # OpenSSL urllib fallback (critical on Windows 10 where Schannel curl lacks TLS 1.3 or fails CRL checks)
    _timeout_left(timeout, deadline)
    val = resolve_proxy(proxy)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": val, "https": val} if val else {}))
    req = urllib.request.Request(url, headers=h)
    try:
        with opener.open(req, timeout=_timeout_left(timeout, deadline)) as resp:
            if deadline is None:
                return resp.read()
            # urllib's timeout is per socket operation. Check the budget between
            # reads too, so a trickle of data cannot indefinitely extend a lookup.
            data = bytearray()
            while True:
                _timeout_left(timeout, deadline)
                chunk = resp.read1(65536)
                if not chunk:
                    return bytes(data)
                data.extend(chunk)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(f"Request failed ({curl_err}; urllib: {exc})") from exc


def http_json(url: str, proxy: str | None = None, timeout: int = 30, headers: dict | None = None,
              retries: int = 2, backoff: float = 2.5, *, deadline: float | None = None) -> dict:
    """GET a JSON document with curl + Python OpenSSL fallback (same proxy semantics as vendored clients)."""
    h = {"User-Agent": UA, "Accept": "application/json", **(headers or {})}
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            payload = fetch_bytes_safe(url, proxy, timeout, h, deadline=deadline)
            return json.loads(payload.decode("utf-8", "replace"))
        except Exception as exc:  # noqa: BLE001
            last = exc
            if attempt < retries:
                delay = backoff * (attempt + 1)
                if deadline is not None and time.monotonic() + delay >= deadline:
                    raise TimeoutError("insufficient request budget for retry") from exc
                time.sleep(delay)
    raise RuntimeError(f"request failed after {retries + 1} attempts: {url[:120]} ({last})")


def http_text(url: str, proxy: str | None = None, timeout: int = 30, headers: dict | None = None) -> str:
    h = {"User-Agent": UA, **(headers or {})}
    return fetch_bytes_safe(url, proxy, timeout, h).decode("utf-8", "replace")


def http_file(url: str, out: Path, proxy: str | None = None, timeout: int = 60, headers: dict | None = None) -> Path:
    """Download to a file via Python write_bytes (100% safe for Chinese/non-ASCII paths on Windows)."""
    data = fetch_bytes_safe(url, proxy, timeout, headers)
    p = Path(out)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def imread_unicode(path: str | Path, flags: int | None = None):
    """Unicode-safe OpenCV image reader (avoids Windows cv2.imread failure on Chinese paths)."""
    import cv2
    import numpy as np
    p = Path(path)
    if not p.exists():
        return None
    raw = p.read_bytes()
    if not raw:
        return None
    arr = np.frombuffer(raw, dtype=np.uint8)
    return cv2.imdecode(arr, cv2.IMREAD_COLOR if flags is None else flags)


def imwrite_unicode(path: str | Path, img, params: list[int] | None = None) -> bool:
    """Unicode-safe OpenCV image writer (avoids Windows cv2.imwrite failure on Chinese paths)."""
    import cv2
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    ext = p.suffix or ".jpg"
    ok, buf = cv2.imencode(ext, img, params or [])
    if not ok:
        return False
    p.write_bytes(buf.tobytes())
    return True


@contextmanager
def temp_dir(prefix: str = "kino_"):
    """TemporaryDirectory that prefers a verified writable ASCII parent on Windows when TEMP is non-ASCII."""
    base = None
    if sys.platform == "win32" and not tempfile.gettempdir().isascii():
        safe = _ascii_win_base(".kino-tmp")
        if safe is not None:
            base = str(safe)
    with tempfile.TemporaryDirectory(prefix=prefix, dir=base) as d:
        yield d


def run_vendor(script: str, *args: str, check: bool = True, timeout: int = 900) -> subprocess.CompletedProcess:
    """Run a vendored geo-sleuth script the documented way: uv run vendor/geo-sleuth/scripts/<script> …"""
    path = VENDOR_SCRIPTS / script
    if not path.exists():
        raise FileNotFoundError(f"vendored script missing: {path}")
    cmd = [uv_bin(), "run", str(path), *[str(a) for a in args]]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                          check=check, encoding="utf-8", errors="replace", env=utf8_env())


def vendor_commit() -> str:
    f = VENDOR / "UPSTREAM_COMMIT"
    return f.read_text(encoding="utf-8").splitlines()[0].strip() if f.exists() else "unknown"



def resolve_file(path_str: str | None, base_dir: Path | None = None) -> Path | None:
    """Resolve a path recorded in JSON whether run from the original cwd or from another directory."""
    if not path_str:
        return None
    p = Path(path_str)
    if p.exists():
        return p
    if base_dir is not None:
        cand = base_dir / p.name
        if cand.exists():
            return cand
        cand2 = base_dir / p
        if cand2.exists():
            return cand2
    return None


def normalize_pose(raw: dict | None) -> dict | None:
    """Unify reframe.py align.json, vendored pose.py solve JSON, and site.py site.json into one view.

    Returns None when raw is None or holds no coordinate. Preserves clear provenance via source_kind
    and precision_level ('camera' vs 'site'):
      - 'street-view': from reframe.py (car position proxy, inliers / semantic_locked)
      - 'resection':   from vendor/geo-sleuth/scripts/pose.py (3D control-point resection, radius_m, rms_px)
      - 'site':        from site.py pin (confirmed filming venue when pixel-level pose cannot lock)
    """
    if not raw or not isinstance(raw, dict):
        return None
    if raw.get("source_kind") == "site" and raw.get("lat") is not None and raw.get("lon") is not None:
        lat, lon = float(raw["lat"]), float(raw["lon"])
        hd = float(raw["heading"]) % 360.0 if raw.get("heading") is not None else None
        hfov = float(raw.get("hfov") or 65.0)
        rad = float(raw.get("radius_m") if raw.get("radius_m") is not None else 80.0)
        ok_ll = (-90.0 <= lat <= 90.0) and (-180.0 <= lon <= 180.0)
        return {
            "source_kind": "site",
            "precision_level": "site",
            "verified": bool(raw.get("verified", True) and ok_ll),
            "lat": lat,
            "lon": lon,
            "heading": hd,
            "heading_approx": bool(raw.get("heading_approx", hd is not None)),
            "pitch": None,
            "hfov": hfov,
            "equiv_focal_mm": None,
            "roll": 0.0,
            "zoom": 1.0,
            "radius_m": rad,
            "spread_m": rad,
            "inliers": 0,
            "semantic_locked": False,
            "confidence_basis": "site-confirmed",
            "place_name": str(raw.get("place_name") or ""),
            "address": str(raw.get("address") or ""),
            "evidence_source": str(raw.get("evidence_source") or ""),
            "why_site_only": str(raw.get("why_site_only") or ""),
            "engine": "site.py",
            "engine_label": str(raw.get("evidence_source") or "Confirmed filming site"),
            "date": "",
            "still": None,
            "raw": raw,
        }
    if "best" in raw and isinstance(raw["best"], dict):
        b = raw["best"]
        inl = int(b.get("inliers", 0))
        sem = bool(b.get("semantic_locked"))
        mg = raw.get("margin") or {}
        spread = float(raw.get("position_spread_m") or 0.0)
        has_ll = b.get("lat") is not None and b.get("lon") is not None
        hfov = float(b.get("hfov") or 50.0)
        return {
            "source_kind": "street-view",
            "precision_level": "camera",
            "verified": bool(has_ll and (inl >= 15 or sem)),
            "lat": float(b["lat"]) if has_ll else 0.0,
            "lon": float(b["lon"]) if has_ll else 0.0,
            "heading": float(b.get("heading") or 0.0),
            "pitch": float(b.get("pitch") or 0.0),
            "hfov": hfov,
            "equiv_focal_mm": float(b.get("equiv_focal_mm") or (18.0 / math.tan(math.radians(hfov) / 2.0))),
            "roll": float(b.get("roll") or 0.0),
            "zoom": float(b.get("zoom") or 1.0),
            "inliers": inl,
            "semantic_locked": sem,
            "confidence_basis": b.get("confidence_basis") or ("sift" if inl >= 15 else "dino-semantic" if sem else "unconfirmed"),
            "dino": b.get("dino"),
            "spread_m": spread,
            "best_over_median": mg.get("best_over_median"),
            "coarse_median": mg.get("coarse_median_inliers"),
            "engine": raw.get("engine", "gsv"),
            "engine_label": raw.get("engine_label", "Google Street View"),
            "date": fmt_date(b.get("date")),
            "still": raw.get("still"),
            "raw": raw,
        }
    if "camera_ll" in raw and isinstance(raw["camera_ll"], list) and len(raw["camera_ll"]) == 2:
        lat, lon = float(raw["camera_ll"][0]), float(raw["camera_ll"][1])
        hfov = float(raw.get("hfov") or 50.0)
        rms = float(raw.get("rms_px") if raw.get("rms_px") is not None else 999.0)
        pts = int(raw.get("points") or 0)
        dof = int(raw.get("dof") or 0)
        rad = float(raw.get("radius_m") if raw.get("radius_m") is not None else 0.0)
        return {
            "source_kind": "resection",
            "precision_level": "camera",
            "verified": bool(pts >= 4 and rms <= 25.0 and dof >= 1),
            "lat": lat,
            "lon": lon,
            "heading": float(raw.get("heading") or 0.0),
            "pitch": float(raw.get("pitch") or 0.0),
            "hfov": hfov,
            "equiv_focal_mm": round(18.0 / math.tan(math.radians(hfov) / 2.0), 1),
            "roll": float(raw.get("roll") or 0.0),
            "zoom": 1.0,
            "height_m": raw.get("height"),
            "rms_px": rms,
            "points": pts,
            "dof": dof,
            "radius_m": rad,
            "spread_m": rad,
            "inliers": pts,
            "semantic_locked": False,
            "confidence_basis": "resection",
            "engine": "pose.py",
            "engine_label": "3D landmark resection (pose.py)",
            "date": "",
            "still": None,
            "raw": raw,
        }
    return None


def public_checkin(pose: dict | None, gate: dict | None) -> bool:
    """Check public access and pose evidence before sharing directions or panorama links."""
    if not pose or not pose["verified"] or pose.get("confidence_basis") == "unconfirmed":
        return False
    if (not isinstance(gate, dict) or gate.get("verdict") not in ("location", "hybrid")
            or gate.get("access") != "public" or gate.get("visitable_status") != "yes"
            or gate.get("visitable") is not True):
        return False
    if not (-90 <= pose["lat"] <= 90 and -180 <= pose["lon"] <= 180):
        return False
    geometry = (gate.get("evidence") or {}).get("geometry") or {}
    if geometry.get("state") == "disagrees":
        return False
    if pose["source_kind"] == "street-view":
        best = pose["raw"]["best"]
        return (geometry.get("state") in (None, "agrees", "weak")
                and geometry.get("source_kind") in (None, "street-view")
                and geometry.get("inliers", pose["inliers"]) == pose["inliers"]
                and (pose["inliers"] >= 15 or best.get("semantic_locked") is True))
    return True


__all__ = ["SKILL_DIR", "VENDOR", "VENDOR_SCRIPTS", "PROXY_HELP", "UA", "WIKI_UA", "cache_dir", "curl_args",
           "urllib", "fetch_bytes", "fetch_bytes_safe", "fmt_date", "font", "http_file", "http_json", "http_text", "imread_unicode", "imwrite_unicode", "find_font_path", "temp_dir", "utf8_env", "uv_bin", "win_curl_flags", "is_mainland_china", "neg_coords",
           "normalize_pose", "public_checkin", "parse_latlon", "resolve_file", "resolve_proxy", "run_vendor", "vendor_commit"]
