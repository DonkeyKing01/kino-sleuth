#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow", "numpy", "segno"]
# ///
"""Editorial check-in card for a movie filming location: hero comparison strip, satellite view wedge,
anti-aliased compass & FOV telemetry dial, 24-hour daylight/golden-hour timeline, confidence pills,
and a scannable map QR code.

  card.py --film film.json [--pose align.json|pose.json|site.json] [--site site.json]
          [--still still.json] [--thennow thennow.json] [--now-photo today.jpg]
          [--light light.json] [--setgate setgate.json] [--notes notes.md]
          [--lang auto|en|zh] [--explore-out explore.json] --out card.png

Accepts three localization tiers:
  1. reframe.py align.json (pixel-locked street-view camera pose)
  2. vendor/geo-sleuth/scripts/pose.py solved JSON (3D control-point resection)
  3. site.py site.json or --site-at LAT,LON (confirmed real filming venue when the spot was rebuilt
     or lies off-road without pixel lock)
Coordinates and QR navigation are withheld when the set-vs-location gate classifies the frame as a
studio set or VFX, or when neither a verified camera pose nor a confirmed site is supplied.

When a gate is supplied, navigation and follow-up actions require verified public access.
The still is shown small and credited; movie stills belong to their owners and the card is for the
fan's own use.
"""
from __future__ import annotations

import argparse
import io
import json
import math
import re
import sys
import tempfile
from datetime import date, datetime
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _vendor  # noqa: E402
import geo  # noqa: E402  (vendored)

W = 1600
MARGIN = 56
GAP = 26
LEFT_W = 844
RIGHT_W = W - 2 * MARGIN - GAP - LEFT_W   # 618 px

BG_PAGE = (245, 242, 235)
BG_CARD = (255, 255, 255)
BG_SUBTLE = (249, 247, 242)
BG_HEADER = (19, 23, 32)
BORDER = (224, 217, 205)
ACCENT = (224, 140, 56)       # Kodak warm amber
INK = (26, 30, 38)
MUTED = (104, 110, 122)
SOFT = (146, 152, 164)

C_GREEN = (26, 135, 84)
C_GREEN_BG = (232, 247, 239)
C_AMBER = (194, 112, 20)
C_AMBER_BG = (253, 243, 226)
C_RED = (188, 56, 56)
C_RED_BG = (253, 236, 236)
C_SLATE = (94, 104, 120)
C_SLATE_BG = (238, 241, 246)

NO_START = set("。，、；：！？）》”’】」』〉》.,!?;:)]}%~·")
NO_END = set("（《“‘【「『〈([{")
TOKEN_RE = re.compile(r"https?://\S+|[A-Za-z0-9]+(?:[._:/@?=&%+\-#'][A-Za-z0-9]+)*|\s+|.", re.UNICODE)
CJK_RE = re.compile(r"[\u4e00-\u9fff]")

STRINGS = {
    "zh": {
        "unconfirmed_film": "未确认影片",
        "director": "导演 ",
        "default_scene": "电影取景地打卡卡",
        "sec_camera": "机位与镜头参数",
        "sec_site": "取景场址与定位精度",
        "sec_frame": "画面与片源读数",
        "sec_gate": "实景 / 棚拍证据权重",
        "sec_light": "光照与黄金时刻",
        "sec_conf": "置信度与现场可达性",
        "sec_nav": "扫码导航",
        "sec_notes": "站位与现场变化",
        "sec_thennow": "今昔抓拍对照",
        "sec_withheld": "未给出坐标说明",
        "kpi_focal": "等效焦段",
        "kpi_pitch": "俯仰 / 倾斜",
        "kpi_spread": "机位邻域",
        "kpi_radius": "95% 误差半径",
        "kpi_match": "特征内点",
        "kpi_dino": "DINOv2 对齐",
        "kpi_rms": "重投影残差",
        "kpi_level": "定位层级",
        "kpi_site_rad": "场址范围",
        "kpi_bearing": "朝向参考",
        "kpi_source": "位置依据",
        "conf_film": "影片识别",
        "conf_pos": "位置",
        "conf_angle": "机位角度",
        "conf_gate": "实景/棚拍",
        "conf_visit": "可打卡",
        "tier": {"high": "高", "medium": "中", "low": "低", "unconfirmed": "未确认", "unsolved": "未求得",
                 "site": "中（场址）", "approx": "概略", "onsite": "待微调"},
        "gate": {"location": "实景", "hybrid": "混合场景", "studio-set": "棚内搭景", "vfx": "特效合成", "unknown": "未定"},
        "visit": {"yes": "可打卡", "restricted": "受限可访", "unknown": "可达性待核", "no": "不可打卡"},
        "visit_short": {"yes": "是", "restricted": "受限可访", "unknown": "未核实", "no": "否"},
        "access": {
            "public": "公共区域，可自由抵达",
            "restricted": "受限区域（可能需购票、预约或限时段）",
            "private": "私人或封闭区域（请止步于最近公共点）",
            "unknown": "可达性未核实，出行前请确认开放情况",
        },
        "still_cap": "电影剧照（用户提供）",
        "then_cap": "历史街景 · {date}",
        "now_ref_cap": "现代实拍 · {date}",
        "now_sv_cap": "同机位街景 · {date}",
        "now_unmatched_cap": "附近街景（不匹配，仅参照）",
        "sat_google": "Google 卫星影像 · WGS84",
        "sat_esri": "Esri 卫星影像 · WGS84",
        "sat_google_site": "Google 卫星影像 · WGS84 · 场址定位",
        "sat_esri_site": "Esri 卫星影像 · WGS84 · 场址定位",
        "marker": "机位",
        "amap": "高德地图",
        "bmap": "百度地图",
        "scan_hint_cn": "国内支持高德与 Google 双码导航",
        "scan_hint_global": "手机扫码打开 Google Maps 定位",
        "nav_also": "支持导航：Google Maps · Apple Maps · OSM",
        "nav_also_cn": "支持导航：高德 · 百度 · Apple · Google",
        "sunrise": "日出",
        "sunset": "日落",
        "golden_m": "晨光黄金",
        "golden_e": "傍晚黄金",
        "best_light": "最接近剧照光线",
        "sat_meter": "色彩饱和度",
        "grain_meter": "胶片颗粒/纹理",
        "bar_loc": "实景线索",
        "bar_set": "搭景线索",
        "bar_vfx": "特效线索",
        "no_pose": "当前没有达到校验门槛的机位解，本卡不输出坐标与导航二维码。",
        "pose_low_sv": "最佳街景位姿仅有 {inl} 个内点（门槛 15），属街景未覆盖或视角差异过大，本卡不强行给出坐标。",
        "pose_low_res": "三维控点反解未达门槛（{pts} 点，RMS {rms:.1f} px），本卡不给出坐标。",
        "pose_gate_block": "实景/棚拍闸门判定为「{v}」，非可直接复拍的地面实景，因此不给出街景机位坐标。",
        "footer": ("本卡由 kino-sleuth 生成：坐标来自街景对齐、三维控点反解或实址地理编码，非影片官方资料。剧照版权归原作者所有，"
                   "仅供个人打卡参考；请勿进入私人领地、攀爬或拍摄受限区域。"),
    },
    "en": {
        "unconfirmed_film": "Unconfirmed Film",
        "director": "Dir. ",
        "default_scene": "Filming Location Field Card",
        "sec_camera": "Camera & Pose Telemetry",
        "sec_site": "Confirmed Site & Precision",
        "sec_frame": "Frame & Film Stock",
        "sec_gate": "Real Location vs. Set Evidence",
        "sec_light": "Daylight & Golden Hour",
        "sec_conf": "Confidence & Site Access",
        "sec_nav": "Scan to Navigate",
        "sec_notes": "Field Notes & What Changed",
        "sec_thennow": "Then vs. Now Ledger",
        "sec_withheld": "Coordinate Withheld",
        "kpi_focal": "35mm Equiv.",
        "kpi_pitch": "Pitch / Roll",
        "kpi_spread": "Position Spread",
        "kpi_radius": "95% Error Radius",
        "kpi_match": "RootSIFT Inliers",
        "kpi_dino": "DINOv2 Lock",
        "kpi_rms": "Reproj. RMS",
        "kpi_level": "Precision",
        "kpi_site_rad": "Site Radius",
        "kpi_bearing": "Viewing Dir.",
        "kpi_source": "Provenance",
        "conf_film": "Film ID",
        "conf_pos": "Position",
        "conf_angle": "Camera Angle",
        "conf_gate": "Place / Set",
        "conf_visit": "Visitable",
        "tier": {"high": "High", "medium": "Medium", "low": "Low", "unconfirmed": "Unconfirmed", "unsolved": "Unsolved",
                 "site": "Medium (Site)", "approx": "Approx.", "onsite": "On-site"},
        "gate": {"location": "Real Location", "hybrid": "Hybrid Set", "studio-set": "Studio Set", "vfx": "VFX", "unknown": "Unknown"},
        "visit": {"yes": "Visitable", "restricted": "Restricted", "unknown": "Access Unverified", "no": "Not Visitable"},
        "visit_short": {"yes": "Yes", "restricted": "Restricted", "unknown": "Unverified", "no": "No"},
        "access": {
            "public": "Public space, open access",
            "restricted": "Restricted access (tickets, hours, or permit may apply)",
            "private": "Private or closed site — stop at nearest public viewpoint",
            "unknown": "Access unverified; verify site rules before visiting",
        },
        "still_cap": "Film still (user-supplied)",
        "then_cap": "Historical · {date}",
        "now_ref_cap": "Reference photo · {date}",
        "now_sv_cap": "Matched Street View · {date}",
        "now_unmatched_cap": "Nearby Street View (unmatched)",
        "sat_google": "Google Satellite · WGS84",
        "sat_esri": "Esri World Imagery · WGS84",
        "sat_google_site": "Google Satellite · WGS84 · Site Pin",
        "sat_esri_site": "Esri World Imagery · WGS84 · Site Pin",
        "marker": "Camera",
        "amap": "Amap (GCJ-02)",
        "bmap": "Baidu Maps (BD-09)",
        "scan_hint_cn": "Dual QR: Amap (GCJ-02) & Google Maps (WGS84)",
        "scan_hint_global": "Scan with phone to open in Google Maps",
        "nav_also": "Maps: Google · Apple · OpenStreetMap",
        "nav_also_cn": "Maps: Amap · Baidu · Apple · Google",
        "sunrise": "Sunrise",
        "sunset": "Sunset",
        "golden_m": "Morning Golden",
        "golden_e": "Evening Golden",
        "best_light": "Best Light Match",
        "sat_meter": "Saturation",
        "grain_meter": "Film Grain / Texture",
        "bar_loc": "Location",
        "bar_set": "Studio Set",
        "bar_vfx": "VFX",
        "no_pose": "No verified camera pose is available; coordinates and QR navigation are withheld.",
        "pose_low_sv": "Best street-view alignment reached only {inl} inliers (floor 15), indicating missing coverage or vantage gap; coordinates are withheld.",
        "pose_low_res": "3D landmark resection did not meet verification floor ({pts} pts, RMS {rms:.1f} px); coordinates are withheld.",
        "pose_gate_block": "The set-vs-location gate returned {v}; no visitable street-level coordinate is printed.",
        "footer": ("Generated by kino-sleuth: coordinates come from street-view alignment, 3D landmark resection, or geocoded site records, "
                   "not official studio records. Film stills belong to their copyright holders; personal reference only. "
                   "Respect private property and site photography rules."),
    },
}


def load(p: Path | None) -> dict | None:
    if p and p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return None


def detect_lang(choice: str, title: str, scene: str | None, notes: str) -> str:
    if choice in ("en", "zh"):
        return choice
    sample = " ".join(x for x in (scene or "", notes, title) if x)
    return "zh" if CJK_RE.search(sample) else "en"


def wrap(d: ImageDraw.ImageDraw, text: str, font, width: int) -> list[str]:
    """Word- and CJK-aware line wrap with kinsoku (keeps English words intact and avoids orphan punctuation)."""
    raw_tokens = TOKEN_RE.findall(text)
    tokens: list[str] = []
    carry = ""
    for tok in raw_tokens:
        if tok.isspace():
            if carry:
                tokens.append(carry)
                carry = ""
            tokens.append(" ")
        elif tok in NO_END:
            carry += tok
        elif tok in NO_START and tokens and tokens[-1] != " " and not carry:
            tokens[-1] += tok
        else:
            tokens.append(carry + tok)
            carry = ""
    if carry:
        tokens.append(carry)

    lines: list[str] = []
    cur = ""
    for tok in tokens:
        if tok == " ":
            if cur and not cur.endswith(" "):
                if d.textlength(cur + " ", font=font) <= width:
                    cur += " "
            continue
        trial = cur + tok
        if d.textlength(trial, font=font) <= width:
            cur = trial
            continue
        if cur.strip():
            lines.append(cur.rstrip())
            cur = ""
        if d.textlength(tok, font=font) <= width:
            cur = tok
        else:
            piece = ""
            for ch in tok:
                if piece and d.textlength(piece + ch, font=font) > width:
                    lines.append(piece)
                    piece = ch
                else:
                    piece += ch
            cur = piece
    if cur.strip():
        lines.append(cur.rstrip())
    return lines or [""]


def confidence(pose: dict | None, film: dict | None, gate: dict | None, lang: str = "zh",
               site: dict | None = None) -> dict:
    """Public confidence tier helper (kept compatible with tests and downstream tools)."""
    L = STRINGS[lang]
    T = L["tier"]
    out = {}
    if film and film.get("best"):
        cands = film.get("candidates") or []
        top = film["best"].get("score", 0)
        best_qid = film["best"].get("qid")
        second = next((c["score"] for c in cands
                       if c["title"] != film["best"]["title"] and (not best_qid or c.get("qid") != best_qid)), 0)
        gap = top - second
        same_qid_langs = len({c.get("lang") for c in cands if best_qid and c.get("qid") == best_qid and c.get("score", 0) > 0})
        if (gap >= 2 and top >= 2) or (same_qid_langs >= 2 and top >= 4):
            out[L["conf_film"]] = T["high"]
        elif gap >= 1 and top >= 2:
            out[L["conf_film"]] = T["medium"]
        else:
            out[L["conf_film"]] = T["low"]
    else:
        out[L["conf_film"]] = T["unconfirmed"]

    np_pose = _vendor.normalize_pose(pose)
    np_site = _vendor.normalize_pose(site)
    gate_ok_site = (gate is None or gate.get("verdict") in ("location", "hybrid"))
    has_verified_site = bool(
        gate_ok_site and (
            (np_pose and np_pose["precision_level"] == "site" and np_pose["verified"])
            or (np_site and np_site["verified"])
        )
    )
    if np_pose and np_pose["precision_level"] == "camera" and (np_pose["verified"] or not has_verified_site):
        if np_pose["source_kind"] == "resection":
            rms, rad, pts, dof = np_pose["rms_px"], np_pose["radius_m"], np_pose["points"], np_pose["dof"]
            pos_key = ("high" if rms <= 8.0 and rad <= 25.0 and pts >= 5 and dof >= 2
                       else "medium" if np_pose["verified"] else "low")
            ang_key = ("high" if pos_key == "high" and abs(np_pose["roll"]) <= 5.0
                       else "medium" if np_pose["verified"] else "low")
        else:
            inl, sem = np_pose["inliers"], np_pose["semantic_locked"]
            bom, spread = np_pose["best_over_median"] or 0, np_pose["spread_m"]
            pos_key = ("high" if inl >= 30 and bom >= 10 and spread <= 15
                       else "medium" if (inl >= 15 or sem) else "low")
            ang_key = ("high" if pos_key == "high" and 0.9 <= np_pose["zoom"] <= 1.1 and abs(np_pose["roll"]) <= 5
                       else "medium" if (inl >= 15 or sem) else "low")
        out[L["conf_pos"]] = T[pos_key]
        out[L["conf_angle"]] = T[ang_key]
    elif np_pose and np_pose["precision_level"] == "site" and np_pose["verified"] and gate_ok_site:
        out[L["conf_pos"]] = T["site"]
        out[L["conf_angle"]] = T["approx"] if np_pose.get("heading") is not None else T["onsite"]
    elif np_site and np_site["verified"] and gate_ok_site:
        out[L["conf_pos"]] = T["site"]
        out[L["conf_angle"]] = T["approx"] if np_site.get("heading") is not None else T["onsite"]
    elif np_pose and np_pose["precision_level"] == "camera":
        out[L["conf_pos"]] = out[L["conf_angle"]] = T["low"]
    else:
        out[L["conf_pos"]] = out[L["conf_angle"]] = T["unsolved"]

    if gate:
        out[L["conf_gate"]] = L["gate"].get(gate.get("verdict", ""), L["gate"]["unknown"])
        vs = gate.get("visitable_status")
        if vs is None:
            vs = "yes" if gate.get("visitable") else "no"
        out[L["conf_visit"]] = L["visit_short"].get(vs, L["visit_short"]["no"])
    return out


def links(lat: float, lon: float, lang: str = "zh") -> list[tuple[str, str]]:
    L = STRINGS[lang]
    out = [("Google Maps", f"https://www.google.com/maps/search/?api=1&query={lat:.6f},{lon:.6f}"),
           ("Apple Maps", f"https://maps.apple.com/?ll={lat:.6f},{lon:.6f}&q={lat:.6f},{lon:.6f}"),
           ("OpenStreetMap", f"https://www.openstreetmap.org/?mlat={lat:.6f}&mlon={lon:.6f}#map=19/{lat:.6f}/{lon:.6f}")]
    if _vendor.is_mainland_china(lat, lon):
        glat, glon = geo.wgs2gcj(lat, lon)
        out.append((L["amap"], f"https://uri.amap.com/marker?position={glon:.6f},{glat:.6f}"))
        blat, blon = geo.gcj2bd(glat, glon)
        out.append((L["bmap"], f"https://api.map.baidu.com/marker?location={blat:.6f},{blon:.6f}&output=html"))
    return out


def _overlay_site_pin(raw_im: Image.Image, meta: dict, lat: float, lon: float,
                      radius_m: float, heading: float | None, hfov: float) -> Image.Image:
    """Draw anti-aliased site uncertainty ring, center pin, and optional approximate view cone."""
    z = int(meta["zoom"])
    ox, oy = meta["origin_tile"]
    m_per_px = max(0.05, float(meta.get("m_per_px") or geo.meters_per_px(z, lat)))
    px, py = geo.ll2px(z, lat, lon)
    cx, cy = px - ox * 256.0, py - oy * 256.0
    w, h = raw_im.size
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)

    r_px = max(26.0, min(min(w, h) * 0.34, float(radius_m) / m_per_px))
    # Translucent warm amber site footprint disk + ring
    od.ellipse([cx - r_px, cy - r_px, cx + r_px, cy + r_px],
               fill=(224, 140, 56, 44), outline=(245, 198, 92, 235), width=3)

    # Optional approximate direction sector (visually distinct softer amber cone vs. yellow camera wedge)
    if heading is not None:
        cone_r = max(r_px * 1.65, 125.0)
        a0 = (heading - hfov / 2.0 - 90.0) % 360.0
        a1 = (heading + hfov / 2.0 - 90.0) % 360.0
        od.pieslice([cx - cone_r, cy - cone_r, cx + cone_r, cy + cone_r], start=a0, end=a1,
                    fill=(245, 198, 92, 54), outline=(255, 226, 130, 215), width=2)
        ha = math.radians(heading - 90.0)
        od.line([(cx, cy), (cx + cone_r * math.cos(ha), cy + cone_r * math.sin(ha))],
                fill=(255, 230, 150, 190), width=2)

    # Crisp center target pin (white halo + vermilion marker + bright core)
    od.ellipse([cx - 12, cy - 12, cx + 12, cy + 12], fill=(255, 255, 255, 240))
    od.ellipse([cx - 8, cy - 8, cx + 8, cy + 8], fill=(214, 64, 48, 255))
    od.ellipse([cx - 3, cy - 3, cx + 3, cy + 3], fill=(255, 255, 255, 255))
    return Image.alpha_composite(raw_im.convert("RGBA"), overlay).convert("RGB")


def satellite(lat: float, lon: float, heading: float | None, hfov: float, work: Path,
              lang: str = "zh", proxy: str | None = None, timeout: int = 90,
              mode: str = "camera", radius_m: float = 60.0) -> tuple[Image.Image | None, str]:
    """Satellite crop with camera FOV wedge (camera mode) or venue pin & radius ring (site mode)."""
    L = STRINGS[lang]
    work.mkdir(parents=True, exist_ok=True)
    zoom = "19" if (mode == "camera" or radius_m <= 120) else "18" if radius_m <= 300 else "17"
    pts = work / "map_pts.json"
    pts.write_text(json.dumps({L["marker"]: [lat, lon]}, ensure_ascii=False), encoding="utf-8")
    proxy_args = ["--proxy", proxy] if proxy else []
    sources = (
        (("google", L["sat_google_site"]), ("esri", L["sat_esri_site"]))
        if mode == "site"
        else (("google", L["sat_google"]), ("esri", L["sat_esri"]))
    )
    for src, label in sources:
        raw = work / f"map_raw_{src}.png"
        out = work / f"map_{src}.png"
        try:
            _vendor.run_vendor("tiles.py", "fetch", f"{lat},{lon}", "--zoom", zoom, "--radius", "3",
                               "--source", src, *proxy_args, "--out", str(raw), timeout=timeout)
            if not raw.exists():
                continue
            raw_im = Image.open(raw).convert("RGB")
            if float(np.asarray(raw_im.resize((64, 64))).mean()) <= 12.0:
                print(f"  {src} satellite tiles came back empty; trying next source", file=sys.stderr)
                continue
            if mode == "site" or heading is None:
                meta_p = raw.with_suffix(".json")
                if meta_p.exists():
                    meta = json.loads(meta_p.read_text(encoding="utf-8"))
                    return _overlay_site_pin(raw_im, meta, lat, lon, radius_m, heading, hfov), label
                return raw_im, label
            _vendor.run_vendor("tiles.py", "mark", str(raw), "--points", str(pts), "--label", "--sector",
                               f"{lat},{lon},{heading:.1f},{hfov:.1f},120", "--out", str(out), timeout=timeout)
            if out.exists():
                return Image.open(out).convert("RGB"), label
        except Exception as e:  # noqa: BLE001
            print(f"  {src} satellite map skipped: {str(e)[:120]}", file=sys.stderr)
    return None, ""


# ---------------------------------------------------------------- 3x supersampled vector widgets

def _cardinal(deg: float) -> str:
    dirs = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
    return dirs[int(((deg % 360.0) + 22.5) // 45.0) % 8]


def _round_image(im: Image.Image, radius: int) -> Image.Image:
    """Clip an RGB image to crisp anti-aliased rounded corners (RGBA)."""
    w, h = im.size
    ss = 3
    mask = Image.new("L", (w * ss, h * ss), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, w * ss - 1, h * ss - 1], radius=radius * ss, fill=255)
    mask = mask.resize((w, h), Image.LANCZOS)
    out = im.convert("RGBA")
    out.putalpha(mask)
    return out


def render_compass_dial(heading: float, hfov: float, size: int = 196, approx: bool = False) -> Image.Image:
    """3x supersampled compass rose showing camera heading needle and translucent FOV wedge."""
    ss = 3
    S = size * ss
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx = cy = S / 2.0
    r_outer = S * 0.44
    r_inner = S * 0.36
    r_fov = S * 0.34

    # Outer bezel & dial face
    d.ellipse([cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer],
              fill=(249, 247, 242, 255), outline=(210, 202, 188, 255), width=ss * 2)
    d.ellipse([cx - r_inner, cy - r_inner, cx + r_inner, cy + r_inner],
              fill=(255, 255, 255, 255), outline=(230, 224, 214, 255), width=ss)

    # 36 degree ticks around rim
    for deg in range(0, 360, 10):
        ang = math.radians(deg - 90.0)
        major = (deg % 90 == 0)
        mid = (deg % 30 == 0)
        r0 = r_inner - (ss * 7 if major else ss * 4 if mid else ss * 2)
        r1 = r_inner
        col = (40, 48, 62, 220) if major else (150, 156, 168, 170)
        d.line([(cx + r0 * math.cos(ang), cy + r0 * math.sin(ang)),
                (cx + r1 * math.cos(ang), cy + r1 * math.sin(ang))],
               fill=col, width=ss * (2 if major else 1))

    # Translucent golden FOV sector (Pillow angles: 0=east/3-o'clock, clockwise; compass 0=north=-90)
    a0 = (heading - hfov / 2.0 - 90.0) % 360.0
    a1 = (heading + hfov / 2.0 - 90.0) % 360.0
    fov_layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    fd = ImageDraw.Draw(fov_layer)
    fd.pieslice([cx - r_fov, cy - r_fov, cx + r_fov, cy + r_fov], start=a0, end=a1,
                fill=(224, 140, 56, 75), outline=(224, 140, 56, 210), width=ss * 2)
    im = Image.alpha_composite(im, fov_layer)
    d = ImageDraw.Draw(im)

    # Heading needle & arrowhead
    ha = math.radians(heading - 90.0)
    tip_r = r_fov * 0.94
    tail_r = S * 0.11
    tx, ty = cx + tip_r * math.cos(ha), cy + tip_r * math.sin(ha)
    bx, by = cx - tail_r * math.cos(ha), cy - tail_r * math.sin(ha)
    d.line([(bx, by), (tx, ty)], fill=(204, 62, 48, 255), width=ss * 3)
    # Arrowhead triangle
    perp = ha + math.pi / 2.0
    ah_len = ss * 12
    ah_w = ss * 6
    ax, ay = cx + (tip_r - ah_len) * math.cos(ha), cy + (tip_r - ah_len) * math.sin(ha)
    d.polygon([
        (tx, ty),
        (ax + ah_w * math.cos(perp), ay + ah_w * math.sin(perp)),
        (ax - ah_w * math.cos(perp), ay - ah_w * math.sin(perp)),
    ], fill=(204, 62, 48, 255))

    # Centre hub pill with heading readout
    hub_r = S * 0.155
    d.ellipse([cx - hub_r, cy - hub_r, cx + hub_r, cy + hub_r],
              fill=(19, 23, 32, 245), outline=(255, 255, 255, 255), width=ss * 2)
    f_deg = _vendor.font((15 if approx else 17) * ss)
    f_dir = _vendor.font(11 * ss)
    deg_txt = f"~{heading % 360:.0f}°" if approx else f"{heading % 360:.0f}°"
    dir_txt = _cardinal(heading)
    dw = d.textlength(deg_txt, font=f_deg)
    cw = d.textlength(dir_txt, font=f_dir)
    d.text((cx - dw / 2, cy - 14 * ss), deg_txt, fill=(255, 255, 255, 255), font=f_deg)
    d.text((cx - cw / 2, cy + 5 * ss), dir_txt, fill=(240, 178, 96, 255), font=f_dir)

    # Cardinal labels outside inner ring
    f_card = _vendor.font(12 * ss)
    for lbl, deg, col in (("N", 0, (204, 62, 48, 255)), ("E", 90, (70, 78, 92, 230)),
                          ("S", 180, (70, 78, 92, 230)), ("W", 270, (70, 78, 92, 230))):
        ang = math.radians(deg - 90.0)
        rr = r_inner + (r_outer - r_inner) * 0.56
        d.text((cx + rr * math.cos(ang), cy + rr * math.sin(ang)), lbl, fill=col, font=f_card, anchor="mm")

    return im.resize((size, size), Image.LANCZOS)


def render_site_radar(radius_m: float, size: int = 192, lang: str = "zh") -> Image.Image:
    """3x supersampled concentric site-precision target widget when camera heading is unknown."""
    ss = 3
    S = size * ss
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx = cy = S / 2.0
    r_outer = S * 0.44
    r_mid = S * 0.34
    r_in = S * 0.24

    d.ellipse([cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer],
              fill=(249, 247, 242, 255), outline=(210, 202, 188, 255), width=ss * 2)
    d.ellipse([cx - r_mid, cy - r_mid, cx + r_mid, cy + r_mid],
              fill=(253, 243, 226, 255), outline=(224, 140, 56, 210), width=ss * 2)
    d.ellipse([cx - r_in, cy - r_in, cx + r_in, cy + r_in],
              fill=(255, 250, 242, 255), outline=(224, 140, 56, 120), width=ss)
    # Crosshair lines
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        d.line([(cx + dx * r_in, cy + dy * r_in), (cx + dx * r_outer, cy + dy * r_outer)],
               fill=(185, 178, 166, 170), width=ss)

    hub_r = S * 0.19
    d.ellipse([cx - hub_r, cy - hub_r, cx + hub_r, cy + hub_r],
              fill=(19, 23, 32, 245), outline=(255, 255, 255, 255), width=ss * 2)
    f_val = _vendor.font(14 * ss)
    f_sub = _vendor.font(10 * ss)
    v_txt = f"±{radius_m:.0f}m"
    s_txt = "场址级" if lang == "zh" else "SITE"
    vw = d.textlength(v_txt, font=f_val)
    sw = d.textlength(s_txt, font=f_sub)
    d.text((cx - vw / 2, cy - 13 * ss), v_txt, fill=(255, 255, 255, 255), font=f_val)
    d.text((cx - sw / 2, cy + 5 * ss), s_txt, fill=(245, 198, 92, 255), font=f_sub)
    return im.resize((size, size), Image.LANCZOS)


def render_aspect_icon(aspect: float, w: int = 108, h: int = 66) -> Image.Image:
    """3x supersampled proportional viewfinder diagram depicting the frame aspect ratio."""
    ss = 3
    W3, H3 = w * ss, h * ss
    im = Image.new("RGBA", (W3, H3), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    max_w, max_h = W3 - 10 * ss, H3 - 10 * ss
    a = max(0.6, min(3.0, aspect))
    if max_w / max_h > a:
        bh = max_h
        bw = bh * a
    else:
        bw = max_w
        bh = bw / a
    x0, y0 = (W3 - bw) / 2, (H3 - bh) / 2
    x1, y1 = x0 + bw, y0 + bh
    d.rounded_rectangle([x0, y0, x1, y1], radius=4 * ss, fill=(24, 30, 42, 255), outline=(224, 140, 56, 255), width=ss * 2)
    # Viewfinder corner ticks
    tl = 8 * ss
    pad = 5 * ss
    for px, py, dx, dy in ((x0 + pad, y0 + pad, tl, tl), (x1 - pad, y0 + pad, -tl, tl),
                           (x0 + pad, y1 - pad, tl, -tl), (x1 - pad, y1 - pad, -tl, -tl)):
        d.line([(px, py), (px + dx, py)], fill=(255, 255, 255, 175), width=ss)
        d.line([(px, py), (px, py + dy)], fill=(255, 255, 255, 175), width=ss)
    f = _vendor.font(13 * ss)
    txt = f"{aspect:.2f}:1"
    tw = d.textlength(txt, font=f)
    d.text(((W3 - tw) / 2, (H3 - 15 * ss) / 2), txt, fill=(255, 255, 255, 255), font=f)
    return im.resize((w, h), Image.LANCZOS)


def _hhmm_to_hours(s: str | None) -> float | None:
    if not s or ":" not in s:
        return None
    try:
        hh, mm = s.split(":")[:2]
        return int(hh) + int(mm) / 60.0
    except ValueError:
        return None


def render_daylight_bar(d0: dict, match_win: tuple[str, str] | None, width: int, lang: str = "en") -> Image.Image:
    """24-hour visual daylight & golden-hour timeline bar."""
    L = STRINGS[lang]
    h = 74
    ss = 2
    im = Image.new("RGBA", (width * ss, h * ss), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    bar_y0, bar_y1 = 22 * ss, 42 * ss
    bx0, bx1 = 4 * ss, (width - 4) * ss
    bw = bx1 - bx0

    def x_of(hr: float) -> float:
        return bx0 + max(0.0, min(24.0, hr)) / 24.0 * bw

    sr = _hhmm_to_hours(d0.get("sunrise"))
    gm = _hhmm_to_hours(d0.get("golden_morning_end"))
    ge = _hhmm_to_hours(d0.get("golden_evening"))
    sset = _hhmm_to_hours(d0.get("sunset"))

    # Base night bar
    d.rounded_rectangle([bx0, bar_y0, bx1, bar_y1], radius=9 * ss, fill=(32, 41, 62, 255))
    if sr is not None and sset is not None and sset > sr:
        d.rectangle([x_of(sr), bar_y0, x_of(sset), bar_y1], fill=(116, 178, 224, 255))
        if gm is not None and gm > sr:
            d.rectangle([x_of(sr), bar_y0, x_of(gm), bar_y1], fill=(242, 166, 73, 255))
        if ge is not None and sset > ge:
            d.rectangle([x_of(ge), bar_y0, x_of(sset), bar_y1], fill=(235, 130, 56, 255))
    # Target sun-match highlight band
    if match_win:
        m0, m1 = _hhmm_to_hours(match_win[0]), _hhmm_to_hours(match_win[1])
        if m0 is not None and m1 is not None:
            mx0, mx1 = x_of(m0), max(x_of(m1), x_of(m0) + 10 * ss)
            d.rounded_rectangle([mx0, bar_y0 - 3 * ss, mx1, bar_y1 + 3 * ss], radius=4 * ss,
                                fill=(255, 214, 70, 235), outline=(19, 23, 32, 255), width=ss * 2)

    # Hour tick marks (0, 6, 12, 18, 24)
    f_sm = _vendor.font(13 * ss)
    f_lbl = _vendor.font(14 * ss)
    for hr in (0, 6, 12, 18, 24):
        xx = x_of(hr)
        d.line([(xx, bar_y1 + 2 * ss), (xx, bar_y1 + 6 * ss)], fill=(150, 156, 168, 200), width=ss)
        lbl = f"{hr:02d}:00"
        lw = d.textlength(lbl, font=f_sm)
        lx = max(bx0, min(bx1 - lw, xx - lw / 2))
        d.text((lx, bar_y1 + 9 * ss), lbl, fill=(115, 122, 134, 255), font=f_sm)

    # Top sunrise/sunset callout labels
    if sr is not None and d0.get("sunrise"):
        st = f"{L['sunrise']} {d0['sunrise']}"
        d.text((max(bx0, x_of(sr) - 10 * ss), 2 * ss), st, fill=(194, 112, 20, 255), font=f_lbl)
    if sset is not None and d0.get("sunset"):
        et = f"{L['sunset']} {d0['sunset']}"
        ew = d.textlength(et, font=f_lbl)
        d.text((min(bx1 - ew, max(bx0 + bw * 0.45, x_of(sset) - ew / 2)), 2 * ss), et, fill=(194, 112, 20, 255), font=f_lbl)

    return im.resize((width, h), Image.LANCZOS)


def render_qr(url: str, size: int = 132) -> Image.Image | None:
    """Generate a pixel-exact integer-scaled scannable QR code with >= 4-module white quiet zone."""
    try:
        import segno
    except ImportError:
        return None
    qr = segno.make(url, error="m")
    mod_w, _ = qr.symbol_size(scale=1, border=4)
    sc = max(1, size // mod_w)
    buf = io.BytesIO()
    qr.save(buf, kind="png", scale=sc, border=4, dark="#131720", light="#FFFFFF")
    buf.seek(0)
    raw = Image.open(buf).convert("RGB")
    out_sz = max(size, raw.size[0])
    out = Image.new("RGB", (out_sz, out_sz), (255, 255, 255))
    out.paste(raw, ((out_sz - raw.size[0]) // 2, (out_sz - raw.size[1]) // 2))
    return out


def _draw_dot(img: Image.Image, cx: int, cy: int, r: int, color: tuple[int, int, int]) -> None:
    """Draw a smooth anti-aliased solid dot via 3x supersampling (avoids Unicode symbol tofu)."""
    ss = 3
    s = (r * 2 + 4) * ss
    dot = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(dot).ellipse([ss * 2, ss * 2, s - ss * 2 - 1, s - ss * 2 - 1], fill=(*color, 255))
    dot = dot.resize((r * 2 + 4, r * 2 + 4), Image.LANCZOS)
    img.paste(dot, (cx - r - 2, cy - r - 2), dot)


def _draw_pill(img: Image.Image, d: ImageDraw.ImageDraw, x: int, y: int, text: str, font,
               bg: tuple[int, int, int], fg: tuple[int, int, int],
               dot: tuple[int, int, int] | None = None, pad_x: int = 14, h: int = 34) -> int:
    """Draw a rounded status pill and return its rendered width."""
    tw = int(d.textlength(text, font=font))
    dot_w = 18 if dot else 0
    w = pad_x * 2 + dot_w + tw
    d.rounded_rectangle([x, y, x + w, y + h], radius=h // 2, fill=bg)
    tx = x + pad_x
    if dot:
        _draw_dot(img, x + pad_x + 5, y + h // 2, 5, dot)
        tx += dot_w
    d.text((tx, y + (h - font.size) // 2 - 1), text, fill=fg, font=font)
    return w


def _tier_colors(val: str) -> tuple[tuple[int, int, int], tuple[int, int, int], tuple[int, int, int]]:
    v = val.lower()
    if v in ("高", "high", "是", "yes", "实景", "real location", "可打卡", "visitable"):
        return C_GREEN_BG, C_GREEN, C_GREEN
    if v in ("中", "medium", "中（场址）", "medium (site)", "概略", "approx.",
             "受限可访", "restricted", "混合场景", "hybrid set", "未核实", "unverified"):
        return C_AMBER_BG, C_AMBER, C_AMBER
    if v in ("棚内搭景", "studio set", "特效合成", "vfx", "否", "no", "不可打卡", "not visitable"):
        return C_RED_BG, C_RED, C_RED
    return C_SLATE_BG, C_SLATE, C_SLATE


class _GrowCanvas:
    """RGB canvas that grows vertically on demand so long check-in cards never clip."""

    def __init__(self, width: int, init_h: int = 1800, bg: tuple[int, int, int] = BG_PAGE):
        self.width = width
        self.bg = bg
        self.img = Image.new("RGB", (width, init_h), bg)
        self.draw = ImageDraw.Draw(self.img)

    def ensure(self, min_h: int) -> None:
        if min_h <= self.img.size[1]:
            return
        new_h = max(min_h + 400, int(self.img.size[1] * 1.5))
        bigger = Image.new("RGB", (self.width, new_h), self.bg)
        bigger.paste(self.img, (0, 0))
        self.img = bigger
        self.draw = ImageDraw.Draw(self.img)

    def card_box(self, x: int, y: int, w: int, h: int, fill: tuple[int, int, int] = BG_CARD,
                 outline: tuple[int, int, int] = BORDER, accent_left: tuple[int, int, int] | None = None) -> None:
        self.ensure(y + h + 40)
        self.draw.rounded_rectangle([x, y, x + w, y + h], radius=16, fill=fill, outline=outline, width=2)
        if accent_left:
            self.draw.rounded_rectangle([x + 2, y + 14, x + 8, y + h - 14], radius=3, fill=accent_left)


def _verdict_text(v: str, lang: str) -> str:
    if lang == "en":
        return v
    if v == "same view":
        return "同视角高置信对齐"
    if v.startswith("weak match"):
        return "弱特征匹配，请目视核对"
    if v.startswith("does not show"):
        return "该期抓拍未覆盖同视角"
    if v == "aligned reference photo":
        return "实拍参考已几何对齐"
    if v.startswith("weak geometric"):
        return "实拍参考弱对齐"
    if v.startswith("same landmark"):
        return "同地标确认（机位视差较大，无拉伸并排）"
    if v.startswith("unaligned"):
        return "实拍参考并排对照"
    return v


def _fit_crop(im: Image.Image, tw: int, th: int, bias_x: float = 0.0, bias_y: float = 0.0) -> Image.Image:
    w, h = im.size
    sc = max(tw / w, th / h)
    nw, nh = int(round(w * sc)), int(round(h * sc))
    r = im.resize((nw, nh), Image.LANCZOS)
    ex, ey = max(0, nw - tw), max(0, nh - th)
    x0 = int(round(ex * (0.5 + max(-0.4, min(0.4, bias_x)))))
    y0 = int(round(ey * (0.5 + max(-0.4, min(0.4, bias_y)))))
    return r.crop((x0, y0, x0 + tw, y0 + th))


def _paste_photo_with_tag(canvas: _GrowCanvas, im: Image.Image, x: int, y: int, w: int, h: int,
                          tag: str, f_tag, sub_tag: str | None = None,
                          tag_pos: str = "top-left", bias_x: float = 0.0, bias_y: float = 0.0) -> None:
    """Paste a rounded, framed photo with dark translucent corner tags (top-left keeps subtitles clear)."""
    canvas.ensure(y + h + 20)
    cropped = _fit_crop(im, w, h, bias_x=bias_x, bias_y=bias_y)
    rounded = _round_image(cropped, radius=14)
    canvas.draw.rounded_rectangle([x - 1, y - 1, x + w + 1, y + h + 1], radius=15, outline=BORDER, width=2)
    canvas.img.paste(rounded, (x, y), rounded)

    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    max_tw = w - 36
    t = tag
    while t and od.textlength(t, font=f_tag) > max_tw:
        t = t[:-2] + "…" if len(t) > 2 else ""
    tw = int(od.textlength(t, font=f_tag))
    ph = f_tag.size + 14
    ty0 = 12 if tag_pos == "top-left" else (h - ph - 12)
    od.rounded_rectangle([12, ty0, 12 + tw + 22, ty0 + ph], radius=8, fill=(14, 18, 26, 205))
    od.text((23, ty0 + 6), t, fill=(248, 248, 246, 255), font=f_tag)
    if sub_tag:
        sw = int(od.textlength(sub_tag, font=f_tag))
        od.rounded_rectangle([w - sw - 34, 12, w - 12, 12 + ph], radius=8, fill=(14, 18, 26, 205))
        od.text((w - sw - 23, 18), sub_tag, fill=(245, 198, 92, 255), font=f_tag)
    base_crop = canvas.img.crop((x, y, x + w, y + h)).convert("RGBA")
    comp = Image.alpha_composite(base_crop, overlay).convert("RGB")
    canvas.img.paste(comp, (x, y))


def _draw_gate_card(canvas: _GrowCanvas, x: int, y: int, w: int, gate: dict, lang: str, f_sec, f_sm, f_xs) -> int:
    """Horizontal evidence bars for Location / Set / VFX scores from setgate.json."""
    L = STRINGS[lang]
    scores = gate.get("scores") or {}
    bars = [
        (L["bar_loc"], int(scores.get("location", 0)), C_GREEN),
        (L["bar_set"], int(scores.get("set", 0)), C_AMBER),
        (L["bar_vfx"], int(scores.get("vfx", 0)), C_RED),
    ]
    vmax = max(6, max(v for _, v, _ in bars))
    ch = 162
    canvas.card_box(x, y, w, ch)
    canvas.draw.text((x + 22, y + 16), L["sec_gate"], fill=INK, font=f_sec)
    by = y + 54
    lbl_w = 104
    bar_w = w - 22 - lbl_w - 58
    for lbl, val, col in bars:
        canvas.draw.text((x + 22, by), lbl, fill=MUTED, font=f_sm)
        bx = x + 22 + lbl_w
        canvas.draw.rounded_rectangle([bx, by + 5, bx + bar_w, by + 19], radius=7, fill=(238, 234, 226))
        if val > 0:
            fw = max(14, int(bar_w * min(1.0, val / float(vmax))))
            canvas.draw.rounded_rectangle([bx, by + 5, bx + fw, by + 19], radius=7, fill=col)
        canvas.draw.text((bx + bar_w + 12, by), str(val), fill=INK, font=f_sm)
        by += 32
    return ch


def _draw_frame_card(canvas: _GrowCanvas, x: int, y: int, w: int, still: dict, lang: str, f_sec, f_sm, f_xs) -> int:
    """Visual aspect-ratio viewfinder + saturation & grain micro-bars from still.json."""
    L = STRINGS[lang]
    ch = 152
    canvas.card_box(x, y, w, ch)
    canvas.draw.text((x + 22, y + 16), L["sec_frame"], fill=INK, font=f_sec)
    icon = render_aspect_icon(float(still.get("aspect") or 1.78), w=114, h=70)
    canvas.img.paste(icon, (x + 22, y + 58), icon)

    rx = x + 154
    rw = w - 176
    fmt_name = (still.get("format") or {}).get("format", "")
    # Fit format label cleanly on 1 line
    fl = fmt_name
    while fl and canvas.draw.textlength(fl, font=f_sm) > rw:
        fl = fl[:-2] + "…" if len(fl) > 2 else ""
    canvas.draw.text((rx, y + 52), fl, fill=INK, font=f_sm)

    sat = float(((still.get("colour") or {}).get("mean_saturation")) or 0.0)
    grain = float(((still.get("grain") or {}).get("sigma")) or 0.0)
    my = y + 82
    for lbl, frac, txt, col in (
        (L["sat_meter"], min(1.0, sat / 0.50), f"{sat:.2f}", (64, 134, 198)),
        (L["grain_meter"], min(1.0, grain / 8.0), f"σ {grain:.1f}", (130, 118, 102)),
    ):
        canvas.draw.text((rx, my), lbl, fill=MUTED, font=f_xs)
        canvas.draw.text((rx + rw - int(canvas.draw.textlength(txt, font=f_xs)), my), txt, fill=INK, font=f_xs)
        by = my + 20
        canvas.draw.rounded_rectangle([rx, by, rx + rw, by + 8], radius=4, fill=(236, 232, 224))
        fw = max(8, int(rw * frac)) if frac > 0.01 else 0
        if fw:
            canvas.draw.rounded_rectangle([rx, by, rx + fw, by + 8], radius=4, fill=col)
        my += 32
    return ch


def follow_up(active: dict | None, gate: dict | None, lang: str) -> dict:
    """Offer a single question after delivery. No new search, image or network request."""
    if not _vendor.public_checkin(active, gate):
        return {"actions": []}
    import around

    zh = lang == "zh"
    plan = around.plan(active["raw"], gate, lang)
    if plan["status"] == "ok":
        question = ("想原地转 180°，看看摄影机背后吗？也可以说「附近」找其他取景地。" if zh else
                    'Want to turn 180° and see behind the camera? You can also say "nearby" to find other filming locations.')
        return {"actions": ["around", "nearby"], "question": question, "panorama": plan}
    return {"actions": ["nearby"], "question": "想从这里出发找附近的电影取景地吗？" if zh else
            "Want to explore other filming locations near here?"}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--film", type=Path)
    ap.add_argument("--still", type=Path, help="still.json from still.py")
    ap.add_argument("--pose", type=Path, help="align.json from reframe.py, solved JSON from pose.py, or site.json from site.py")
    ap.add_argument("--site", type=Path, help="site.json from site.py pin (Tier-3 confirmed filming venue fallback)")
    ap.add_argument("--site-at", help="inline confirmed venue WGS84 lat,lon (shorthand when site.json is not passed)")
    ap.add_argument("--site-name", default="", help="inline venue name for --site-at")
    ap.add_argument("--site-address", default="", help="inline venue address for --site-at")
    ap.add_argument("--site-radius", type=float, default=60.0, help="site-level radius in metres for --site-at")
    ap.add_argument("--site-heading", type=float, default=None, help="optional approximate viewing bearing for --site-at")
    ap.add_argument("--site-source", default="", help="provenance note for --site-at")
    ap.add_argument("--site-reason", default="", help="why pixel-level pose could not lock for --site-at")
    ap.add_argument("--thennow", type=Path, help="thennow.json")
    ap.add_argument("--now-photo", type=Path, help="optional modern site photo to display beside the still")
    ap.add_argument("--now-date", default="", help="capture date label for --now-photo (e.g. 2025-04)")
    ap.add_argument("--now-caption", default="", help="custom caption override for --now-photo")
    ap.add_argument("--light", type=Path, help="light.json")
    ap.add_argument("--setgate", type=Path, help="setgate.json")
    ap.add_argument("--notes", type=Path, help="markdown or plain text: what changed, how to get there, safety")
    ap.add_argument("--title", help="override the film title on the card")
    ap.add_argument("--scene", help="one line naming the scene, e.g. 'Mouth of Truth, morning'")
    ap.add_argument("--lang", default="auto", choices=["auto", "en", "zh"],
                    help="card UI language (auto infers zh if title/scene/notes has Chinese, else en)")
    ap.add_argument("--proxy", default=None, help=_vendor.PROXY_HELP)
    ap.add_argument("--compact-png", action="store_true", help="spend more time compressing lossless PNG output")
    ap.add_argument("--explore-out", type=Path, help="write eligible follow-ups and panorama links offline")
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(_vendor.neg_coords(sys.argv[1:]))

    if args.explore_out:
        other_paths = (v for k, v in vars(args).items() if k != "explore_out" and isinstance(v, Path))
        if args.explore_out.resolve() in (p.resolve() for p in other_paths):
            ap.error("--explore-out needs a separate path from inputs and --out")
        # A failed rerun must never offer the last card's actions.
        if args.explore_out.exists():
            args.explore_out.write_text('{"actions": []}\n', encoding="utf-8")
    film, pose_raw, still = load(args.film), load(args.pose), load(args.still)
    site_raw = load(args.site)
    if site_raw is None and args.site_at:
        slat, slon = _vendor.parse_latlon(args.site_at)
        site_raw = {
            "source_kind": "site", "precision_level": "site", "verified": True,
            "lat": slat, "lon": slon, "radius_m": args.site_radius,
            "heading": args.site_heading, "heading_approx": args.site_heading is not None,
            "place_name": args.site_name, "address": args.site_address,
            "evidence_source": args.site_source, "why_site_only": args.site_reason,
        }
    thennow, light, gate = load(args.thennow), load(args.light), load(args.setgate)
    if args.setgate is not None and gate is None:
        print("  gate unavailable: navigation and follow-up actions withheld", file=sys.stderr)
    if thennow and thennow.get("error"):
        thennow = None
    notes = args.notes.read_text(encoding="utf-8").strip() if args.notes and args.notes.exists() else ""

    raw_title = args.title or ((film or {}).get("best") or {}).get("title") or ""
    lang = detect_lang(args.lang, raw_title, args.scene, notes)
    L = STRINGS[lang]
    if not raw_title:
        raw_title = L["unconfirmed_film"]
    f_title = re.sub(r"\s*\((?:\d{4}\s+film|film|\d{4}年?电[影視]|电[影視]|電影)\)$", "", raw_title, flags=re.I).strip() or raw_title
    f_year = ((film or {}).get("best") or {}).get("year")
    f_dir = ", ".join(
        ((d.get("name_en") if lang == "en" else None) or d["name"])
        for d in (((film or {}).get("best") or {}).get("wikidata") or {}).get("directors", [])
        if not re.fullmatch(r"Q\d+", str(d.get("name", "")))
    )

    conf = confidence(pose_raw, film, gate, lang=lang, site=site_raw)
    np_pose = _vendor.normalize_pose(pose_raw)
    np_site = _vendor.normalize_pose(site_raw)
    gate_allows_camera = (gate is None or gate.get("verdict") in ("location", "hybrid", "unknown"))
    gate_allows_site = (gate is None or gate.get("verdict") in ("location", "hybrid"))

    loc_mode = "withheld"   # "camera" | "site" | "withheld"
    active_loc = None
    if np_pose and np_pose["precision_level"] == "camera" and np_pose["verified"] and gate_allows_camera:
        loc_mode = "camera"
        active_loc = np_pose
    elif np_pose and np_pose["precision_level"] == "site" and np_pose["verified"] and gate_allows_site:
        loc_mode = "site"
        active_loc = np_pose
    elif np_site and np_site["verified"] and gate_allows_site:
        loc_mode = "site"
        active_loc = np_site

    pose_ok = (loc_mode == "camera")
    loc_ok = (loc_mode in ("camera", "site") and active_loc is not None)
    pose_reason = ""
    if not loc_ok:
        if (np_pose and np_pose["verified"]) or (np_site and np_site["verified"]):
            v_lbl = L["gate"].get((gate or {}).get("verdict", ""), (gate or {}).get("verdict", ""))
            pose_reason = L["pose_gate_block"].format(v=v_lbl)
        elif np_pose and not np_pose["verified"]:
            if np_pose["source_kind"] == "resection":
                pose_reason = L["pose_low_res"].format(pts=np_pose["points"], rms=np_pose["rms_px"])
            else:
                pose_reason = L["pose_low_sv"].format(inl=np_pose["inliers"])
        else:
            pose_reason = L["no_pose"]
        conf[L["conf_pos"]] = conf[L["conf_angle"]] = L["tier"]["unsolved"]

    # Gather visual gallery panels
    imgs: list[tuple[Image.Image, str]] = []
    still_path = (_vendor.resolve_file((still.get("files") or {}).get("frame"), args.still.parent if args.still else None)
                  if still else None)
    if not still_path and np_pose:
        still_path = _vendor.resolve_file(np_pose.get("still"), args.pose.parent if args.pose else None)
    if still_path:
        imgs.append((Image.open(still_path).convert("RGB"), L["still_cap"]))

    tn_base = args.thennow.parent if args.thennow else None
    if thennow and (thennow.get("files") or {}).get("then_view"):
        t_cap = (thennow.get("captures") or {}).get("then") or {}
        if not str(t_cap.get("verdict", "")).startswith("does not show"):
            tp = _vendor.resolve_file(thennow["files"]["then_view"], tn_base)
            if tp:
                tim = Image.open(tp).convert("RGB")
                if float(np.asarray(tim.resize((64, 64))).mean()) > 5.0:
                    td = _vendor.fmt_date(t_cap.get("date")) or "?"
                    gap_y = (thennow.get("metrics") or {}).get("years_film_to_then")
                    td_s = f"{td} ({gap_y:+d}y)" if gap_y is not None else td
                    imgs.append((tim, L["then_cap"].format(date=td_s)))

    now_added = False
    if thennow and (thennow.get("files") or {}).get("now_view"):
        np_path = _vendor.resolve_file(thennow["files"]["now_view"], tn_base)
        if np_path:
            nc = (thennow.get("captures") or {}).get("now") or {}
            nd = _vendor.fmt_date(nc.get("date")) or "?"
            gap_n = (thennow.get("metrics") or {}).get("years_film_to_now")
            nd_s = f"{nd} ({gap_n:+d}y)" if gap_n is not None else nd
            cap = L["now_ref_cap"].format(date=nd_s) if thennow.get("mode") == "reference-photo" else L["now_sv_cap"].format(date=nd_s)
            imgs.append((Image.open(np_path).convert("RGB"), cap))
            now_added = True
    if not now_added and args.now_photo and args.now_photo.exists():
        nd = _vendor.fmt_date(args.now_date) or ("现状参考" if lang == "zh" else "current")
        cap = args.now_caption or L["now_ref_cap"].format(date=nd)
        imgs.append((Image.open(args.now_photo).convert("RGB"), cap))
        now_added = True
    if not now_added and args.pose and loc_mode != "site":
        cand = args.pose.with_name(args.pose.stem + "_best_view.jpg")
        if cand.exists():
            dt = (np_pose or {}).get("date") or "?"
            cap = L["now_sv_cap"].format(date=dt) if pose_ok else L["now_unmatched_cap"]
            imgs.append((Image.open(cand).convert("RGB"), cap))

    map_img, map_label = (None, "")
    if loc_ok and active_loc:
        with _vendor.temp_dir(prefix="kino_card_") as tmp_card_dir:
            map_img, map_label = satellite(
                active_loc["lat"], active_loc["lon"], active_loc.get("heading"),
                active_loc["hfov"], Path(tmp_card_dir), lang=lang, proxy=args.proxy,
                mode=loc_mode, radius_m=float(active_loc.get("radius_m") or 60.0),
            )

    # Fonts
    f_h1 = _vendor.font(46)
    f_sec = _vendor.font(24)
    f_kpi = _vendor.font(28)
    f_body = _vendor.font(22)
    f_sm = _vendor.font(19)
    f_xs = _vendor.font(16)
    f_tag = _vendor.font(18)

    canvas = _GrowCanvas(W)

    # ================================================================ 1. CINEMA HEADER BAND
    hdr_h = 136
    canvas.draw.rectangle([0, 0, W, hdr_h], fill=BG_HEADER)
    canvas.draw.rectangle([0, 0, 10, hdr_h], fill=ACCENT)
    canvas.draw.rectangle([0, hdr_h - 3, W, hdr_h], fill=(42, 49, 64))

    title_str = f_title
    canvas.draw.text((MARGIN, 24), title_str, fill=(255, 255, 255), font=f_h1)
    if f_year:
        tw_t = int(canvas.draw.textlength(title_str, font=f_h1))
        yx = MARGIN + tw_t + 18
        if yx + 110 < W - 360:
            _draw_pill(canvas.img, canvas.draw, yx, 32, str(f_year), f_sm, bg=(40, 48, 66), fg=(245, 198, 92), pad_x=14, h=34)

    sub_str = (f"{L['director']}{f_dir}  ·  " if f_dir else "") + (args.scene or L["default_scene"])
    # Truncate subtitle cleanly before right-hand badges
    max_sub_w = W - 2 * MARGIN - 360
    while sub_str and canvas.draw.textlength(sub_str, font=f_sm) > max_sub_w:
        sub_str = sub_str[:-2] + "…" if len(sub_str) > 2 else ""
    canvas.draw.text((MARGIN, 88), sub_str, fill=(182, 192, 210), font=f_sm)

    # Top-right verdict + visitable status pill
    if gate:
        v_key = gate.get("verdict", "unknown")
        vs_key = gate.get("visitable_status") or ("yes" if gate.get("visitable") else "no")
        badge_txt = f"{L['gate'].get(v_key, v_key)} · {L['visit'].get(vs_key, vs_key)}"
        bg_b, fg_b, dot_b = _tier_colors(L["gate"].get(v_key, ""))
        if v_key == "location" and vs_key != "yes":
            bg_b, fg_b, dot_b = C_AMBER_BG, C_AMBER, C_AMBER
        bw = int(canvas.draw.textlength(badge_txt, font=f_sm)) + 48
        _draw_pill(canvas.img, canvas.draw, W - MARGIN - bw, 48, badge_txt, f_sm, bg=bg_b, fg=fg_b, dot=dot_b, pad_x=16, h=40)
    elif loc_ok:
        badge_txt = (("SOLVED" if lang == "en" else "机位已解算") if loc_mode == "camera"
                     else ("SITE CONFIRMED" if lang == "en" else "实址已确认"))
        bw = int(canvas.draw.textlength(badge_txt, font=f_sm)) + 48
        bg_b, fg_b, dot_b = (C_GREEN_BG, C_GREEN, C_GREEN) if loc_mode == "camera" else (C_AMBER_BG, C_AMBER, C_AMBER)
        _draw_pill(canvas.img, canvas.draw, W - MARGIN - bw, 48, badge_txt, f_sm, bg=bg_b, fg=fg_b, dot=dot_b, pad_x=16, h=40)

    y = hdr_h + 28

    # ================================================================ 2. HERO GALLERY STRIP
    if len(imgs) >= 2:
        n_img = min(len(imgs), 3)
        slot_w = (W - 2 * MARGIN - GAP * (n_img - 1)) // n_img
        still_asp = imgs[0][0].size[0] / float(max(1, imgs[0][0].size[1]))
        row_h = (440 if still_asp < 1.70 else 380) if n_img == 2 else 286
        for i, (im, cap) in enumerate(imgs[:n_img]):
            _paste_photo_with_tag(canvas, im, MARGIN + i * (slot_w + GAP), y, slot_w, row_h, cap, f_tag)
        y += row_h + GAP

    # ================================================================ 3. TWO-COLUMN BENTO GRID
    lx = MARGIN
    rx = MARGIN + LEFT_W + GAP
    yl = y
    yr = y

    # 1-still layout sits cleanly at the top of the left column so the right column stacks with zero vertical gap.
    if len(imgs) == 1:
        im, cap = imgs[0]
        im_aspect = max(1.0, im.size[0] / float(im.size[1]))
        hero_h = max(360, min(520, int(round(LEFT_W / im_aspect))))
        _paste_photo_with_tag(canvas, im, lx, yl, LEFT_W, hero_h, cap, f_tag)
        yl += hero_h + GAP

    # ---- LEFT COLUMN: Satellite Map (or Withheld Callout) + Then/Now Ledger + Standing Notes ----
    if loc_ok and active_loc and map_img is not None:
        map_h = 416
        coord_tag = f"{active_loc['lat']:.6f}, {active_loc['lon']:.6f}"
        hd_v = active_loc.get("heading")
        bias_y = -0.18 * math.cos(math.radians(hd_v)) if (loc_mode == "camera" and hd_v is not None) else 0.0
        _paste_photo_with_tag(canvas, map_img, lx, yl, LEFT_W, map_h, map_label, f_tag,
                              sub_tag=coord_tag, tag_pos="bottom-left", bias_y=bias_y)
        yl += map_h + GAP
    elif not loc_ok:
        # Warm amber callout card explaining honestly why coordinates are withheld
        w_lines = wrap(canvas.draw, pose_reason, f_body, LEFT_W - 52)
        ch = 64 + 32 * len(w_lines) + 20
        canvas.card_box(lx, yl, LEFT_W, ch, fill=(254, 250, 242), outline=(235, 206, 160), accent_left=ACCENT)
        canvas.draw.text((lx + 26, yl + 18), L["sec_withheld"], fill=C_AMBER, font=f_sec)
        ty = yl + 56
        for ln in w_lines:
            canvas.draw.text((lx + 26, ty), ln, fill=INK, font=f_body)
            ty += 32
        yl += ch + GAP

    # Compact Then/Now Ledger card (always preserves exact capture dates & year gaps per SKILL.md Rule 4)
    if thennow:
        caps = thennow.get("captures") or {}
        metrics = thennow.get("metrics") or {}
        t_rows: list[tuple[str, str]] = []
        if thennow.get("mode") == "reference-photo" and "now" in caps:
            c = caps["now"]
            vt = _verdict_text(c.get("verdict", ""), lang)
            t_rows.append(("Photo" if lang == "en" else "参考实拍", f"{c.get('date', '?')} · {c.get('source', '')} ({vt})"))
        else:
            if "then" in caps:
                td = _vendor.fmt_date(caps["then"].get("date")) or "?"
                gp = metrics.get("years_film_to_then")
                gs = f" ({gp:+d}y)" if gp is not None else ""
                vt = _verdict_text(caps["then"].get("verdict", ""), lang)
                t_rows.append(("Historical" if lang == "en" else "历史抓拍", f"{td}{gs} — {vt}"))
            if "now" in caps:
                nd = _vendor.fmt_date(caps["now"].get("date")) or "?"
                gn = metrics.get("years_film_to_now")
                gs = f" ({gn:+d}y)" if gn is not None else ""
                t_rows.append(("Latest" if lang == "en" else "最新抓拍", f"{nd}{gs}"))
        chg_pct = (metrics["changed_area_fraction"] * 100.0
                   if metrics.get("change_map_reliable") and metrics.get("changed_area_fraction") is not None else None)
        if t_rows or chg_pct is not None:
            # Measure exact height
            lbl_col = 112 if lang == "en" else 98
            wrapped_t = [(k, wrap(canvas.draw, v, f_sm, LEFT_W - lbl_col - 56)) for k, v in t_rows]
            ch = 58 + sum(28 * len(ls) + 8 for _, ls in wrapped_t) + (38 if chg_pct is not None else 0) + 14
            canvas.card_box(lx, yl, LEFT_W, ch)
            canvas.draw.text((lx + 24, yl + 16), L["sec_thennow"], fill=INK, font=f_sec)
            ty = yl + 54
            for k, ls in wrapped_t:
                canvas.draw.text((lx + 24, ty), k, fill=MUTED, font=f_sm)
                for ln in ls:
                    canvas.draw.text((lx + 24 + lbl_col, ty), ln, fill=INK, font=f_sm)
                    ty += 28
                ty += 8
            if chg_pct is not None:
                bx = lx + 24 + lbl_col
                bw = LEFT_W - lbl_col - 110
                canvas.draw.text((lx + 24, ty + 2), ("Changed" if lang == "en" else "画面变化"), fill=MUTED, font=f_sm)
                canvas.draw.rounded_rectangle([bx, ty + 8, bx + bw, ty + 20], radius=6, fill=(236, 232, 224))
                fw = max(12, int(bw * min(1.0, chg_pct / 100.0)))
                canvas.draw.rounded_rectangle([bx, ty + 8, bx + fw, ty + 20], radius=6, fill=ACCENT)
                canvas.draw.text((bx + bw + 12, ty + 2), f"{chg_pct:.0f}%", fill=INK, font=f_sm)
            yl += ch + GAP

    # Standing Guide & Field Notes Card (dynamically grows without clipping)
    if notes:
        paras = [p.strip() for p in notes.split("\n") if p.strip()]
        wrapped_paras = [wrap(canvas.draw, p, f_body, LEFT_W - 56) for p in paras]
        body_h = sum(34 * len(ls) + 12 for ls in wrapped_paras)
        ch = 62 + body_h + 16
        canvas.card_box(lx, yl, LEFT_W, ch, accent_left=ACCENT)
        canvas.draw.text((lx + 26, yl + 18), L["sec_notes"], fill=INK, font=f_sec)
        ty = yl + 58
        for ls in wrapped_paras:
            for ln in ls:
                canvas.draw.text((lx + 26, ty), ln, fill=INK, font=f_body)
                ty += 34
            ty += 12
        yl += ch + GAP

    # ---- RIGHT COLUMN: Visual Telemetry Widgets ----
    # 1. Camera Rig & Compass Dial Card (camera mode) OR Confirmed Site Telemetry Card (site mode)
    if loc_mode == "camera" and active_loc:
        np_pose = active_loc
        dial = render_compass_dial(np_pose["heading"], np_pose["hfov"], size=192)
        # Prepare 2x2 KPI tiles
        focal_val = f"{np_pose['equiv_focal_mm']:.0f} mm"
        focal_sub = f"FOV {np_pose['hfov']:.0f}°"
        p_clean = 0.0 if abs(np_pose["pitch"]) < 0.5 else np_pose["pitch"]
        pitch_val = "0°" if p_clean == 0.0 else f"{p_clean:+.0f}°"
        pitch_sub = (f"Roll {np_pose['roll']:+.0f}°" if abs(np_pose["roll"]) >= 1.0
                     else ("Level" if lang == "en" else "水平"))
        if np_pose["source_kind"] == "resection":
            sp_lbl, sp_val = L["kpi_radius"], f"±{np_pose['radius_m']:.0f} m"
            sp_sub = f"H {np_pose['height_m']} m" if np_pose.get("height_m") is not None else f"{np_pose['points']} pts"
            mt_lbl, mt_val, mt_sub = L["kpi_rms"], f"{np_pose['rms_px']:.1f} px", f"{np_pose['points']} pts"
            prov = "3D landmark resection (pose.py)" if lang == "en" else "三维控点反解（pose.py）"
        else:
            sp_lbl, sp_val = L["kpi_spread"], f"±{np_pose['spread_m']:.0f} m"
            sp_sub = "Street View car" if lang == "en" else "街景车邻域"
            if np_pose["confidence_basis"] == "dino-semantic":
                d_info = np_pose.get("dino") or {}
                mt_lbl = L["kpi_dino"]
                mt_val = f"sim {d_info.get('glob_sim', 0):.2f}"
                mt_sub = f"{d_info.get('inliers', 0)}p / SIFT {np_pose['inliers']}"
            else:
                mt_lbl = L["kpi_match"]
                mt_val = str(np_pose["inliers"])
                mt_sub = f"med {np_pose['coarse_median']}" if lang == "en" else f"扫描中位 {np_pose['coarse_median']}"
            eng = "Baidu Panoramas" if (lang == "en" and np_pose["engine_label"] == "百度街景") else np_pose["engine_label"]
            prov = f"{eng} · {np_pose['date']}" if np_pose["date"] else eng

        kpis = [
            (L["kpi_focal"], focal_val, focal_sub),
            (L["kpi_pitch"], pitch_val, pitch_sub),
            (sp_lbl, sp_val, sp_sub),
            (mt_lbl, mt_val, mt_sub),
        ]
        ch = 296
        canvas.card_box(rx, yr, RIGHT_W, ch)
        canvas.draw.text((rx + 22, yr + 16), L["sec_camera"], fill=INK, font=f_sec)
        canvas.img.paste(dial, (rx + 18, yr + 56), dial)

        gx = rx + 224
        gw = (RIGHT_W - 246 - 12) // 2
        gh = 90
        for idx, (kl, kv, ks) in enumerate(kpis):
            tx = gx + (idx % 2) * (gw + 12)
            ty = yr + 56 + (idx // 2) * (gh + 12)
            canvas.draw.rounded_rectangle([tx, ty, tx + gw, ty + gh], radius=10, fill=BG_SUBTLE, outline=(234, 228, 218), width=1)
            canvas.draw.text((tx + 12, ty + 8), kl, fill=MUTED, font=f_xs)
            # Fit KPI value cleanly inside tile width
            v_font = f_kpi if canvas.draw.textlength(kv, font=f_kpi) <= gw - 20 else f_sec
            canvas.draw.text((tx + 12, ty + 30), kv, fill=INK, font=v_font)
            canvas.draw.text((tx + 12, ty + 64), ks, fill=SOFT, font=f_xs)

        canvas.draw.text((rx + 22, yr + ch - 30), prov, fill=MUTED, font=f_xs)
        yr += ch + GAP
    elif loc_mode == "site" and active_loc:
        s_hd = active_loc.get("heading")
        s_rad = float(active_loc.get("radius_m") or 60.0)
        widget = (render_compass_dial(s_hd, active_loc["hfov"], size=192, approx=True)
                  if s_hd is not None else render_site_radar(s_rad, size=192, lang=lang))
        lvl_val = "场址级" if lang == "zh" else "Site-level"
        lvl_sub = "实址已确认" if lang == "zh" else "Venue confirmed"
        rad_val = f"±{s_rad:.0f} m"
        rad_sub = "到场微调机位" if lang == "zh" else "Refine on site"
        if s_hd is not None:
            brg_val = f"~{s_hd:.0f}° {_cardinal(s_hd)}"
            brg_sub = "地理概略视向" if lang == "zh" else "Approx. sightline"
        else:
            brg_val = "待现场微调" if lang == "zh" else "On-site"
            brg_sub = "以实景为准" if lang == "zh" else "Match by eye"
        src_raw = active_loc.get("evidence_source") or ("实址地理编码" if lang == "zh" else "Geocoded venue")
        parts_s = [p.strip() for p in re.split(r"[+·/]", src_raw) if p.strip()]
        src_val = " · ".join(parts_s[:2]) if parts_s else src_raw.strip()
        src_sub = "可溯源实址" if lang == "zh" else "Verified record"

        kpis = [
            (L["kpi_level"], lvl_val, lvl_sub),
            (L["kpi_site_rad"], rad_val, rad_sub),
            (L["kpi_bearing"], brg_val, brg_sub),
            (L["kpi_source"], src_val, src_sub),
        ]
        why_note = active_loc.get("why_site_only") or (
            "原景已改建或街景未覆盖，本卡提供实址坐标与导航，精确机位可到场微调。"
            if lang == "zh" else
            "Rebuilt or off-road venue without pixel lock; coordinates guide you to the confirmed site."
        )
        why_lines = wrap(canvas.draw, why_note, f_xs, RIGHT_W - 44)[:2]
        ch = 264 + 20 * len(why_lines) + 14
        canvas.card_box(rx, yr, RIGHT_W, ch)
        canvas.draw.text((rx + 22, yr + 16), L["sec_site"], fill=INK, font=f_sec)
        canvas.img.paste(widget, (rx + 18, yr + 56), widget)

        gx = rx + 224
        gw = (RIGHT_W - 246 - 12) // 2
        gh = 90
        for idx, (kl, kv, ks) in enumerate(kpis):
            tx = gx + (idx % 2) * (gw + 12)
            ty = yr + 56 + (idx // 2) * (gh + 12)
            canvas.draw.rounded_rectangle([tx, ty, tx + gw, ty + gh], radius=10, fill=BG_SUBTLE, outline=(234, 228, 218), width=1)
            canvas.draw.text((tx + 12, ty + 8), kl, fill=MUTED, font=f_xs)
            kv_fit = kv
            v_font = f_kpi if canvas.draw.textlength(kv_fit, font=f_kpi) <= gw - 20 else f_sec if canvas.draw.textlength(kv_fit, font=f_sec) <= gw - 20 else f_sm
            while kv_fit and canvas.draw.textlength(kv_fit, font=v_font) > gw - 20:
                kv_fit = kv_fit[:-2] + "…" if len(kv_fit) > 2 else ""
            canvas.draw.text((tx + 12, ty + (30 if v_font is f_kpi else 34)), kv_fit, fill=INK, font=v_font)
            canvas.draw.text((tx + 12, ty + 64), ks, fill=SOFT, font=f_xs)

        ny = yr + 258
        for ln in why_lines:
            canvas.draw.text((rx + 22, ny), ln, fill=MUTED, font=f_xs)
            ny += 20
        yr += ch + GAP

    # 2. Frame & Set-Gate Visual Cards
    if still:
        yr += _draw_frame_card(canvas, rx, yr, RIGHT_W, still, lang, f_sec, f_sm, f_xs) + GAP
    if gate and not loc_ok:
        yr += _draw_gate_card(canvas, rx, yr, RIGHT_W, gate, lang, f_sec, f_sm, f_xs) + GAP

    # 3. 24h Daylight & Golden Hour Timeline Card
    if light:
        bm = light.get("by_month") or {}
        days = light.get("days") or []
        today = datetime.now().date().isoformat()
        d0 = min(days, key=lambda d: abs((date.fromisoformat(d["date"]) - date.fromisoformat(today)).days)) if days else {}
        match_win = None
        match_note = ""
        if bm and light.get("heading") is not None:
            best_m = max(bm.items(), key=lambda kv: kv[1]["days"])
            parts = best_m[1]["window"].replace("-", "–").split("–")
            if len(parts) == 2:
                match_win = (parts[0], parts[1])
            az = (light["heading"] + (light["sun_rel"] or 0)) % 360
            match_note = (f"{L['best_light']}: {best_m[0]} {best_m[1]['window']} ({az:.0f}°)"
                          if lang == "en" else f"{L['best_light']}：{best_m[0]} 前后 {best_m[1]['window']}（太阳 {az:.0f}°）")
        else:
            gm = d0.get("golden_morning_end") or "?"
            ge = d0.get("golden_evening") or "?"
            dt_s = d0.get("date", "")
            match_note = (f"{L['golden_m']} to {gm} · {L['golden_e']} from {ge} ({dt_s})"
                          if lang == "en" else f"{L['golden_m']}至 {gm} · {L['golden_e']}自 {ge}（{dt_s}）")

        bar_im = render_daylight_bar(d0, match_win, width=RIGHT_W - 44, lang=lang)
        note_lines = wrap(canvas.draw, match_note, f_xs, RIGHT_W - 44)
        ch = 54 + bar_im.size[1] + 10 + 22 * len(note_lines) + 16
        canvas.card_box(rx, yr, RIGHT_W, ch)
        canvas.draw.text((rx + 22, yr + 16), L["sec_light"], fill=INK, font=f_sec)
        canvas.img.paste(bar_im, (rx + 22, yr + 52), bar_im)
        ny = yr + 52 + bar_im.size[1] + 8
        for ln in note_lines:
            canvas.draw.text((rx + 22, ny), ln, fill=MUTED, font=f_xs)
            ny += 22
        yr += ch + GAP

    # 4. Confidence Pill Matrix & Site Access Card
    pill_items = list(conf.items())
    # Lay pills out in wrapping rows inside RIGHT_W - 44
    pill_rows: list[list[tuple[str, str, int]]] = [[]]
    cur_w = 0
    max_row_w = RIGHT_W - 44
    for k, v in pill_items:
        txt = f"{k}: {v}"
        pw = int(canvas.draw.textlength(txt, font=f_xs)) + 42
        if pill_rows[-1] and cur_w + pw + 10 > max_row_w:
            pill_rows.append([])
            cur_w = 0
        pill_rows[-1].append((txt, v, pw))
        cur_w += pw + 10
    acc_txt = L["access"].get((gate or {}).get("access", "unknown"), L["access"]["unknown"]) if gate else ""
    acc_lines = wrap(canvas.draw, acc_txt, f_xs, RIGHT_W - 44) if acc_txt else []
    ch = 54 + len(pill_rows) * 42 + (14 + 22 * len(acc_lines) if acc_lines else 0) + 14
    canvas.card_box(rx, yr, RIGHT_W, ch)
    canvas.draw.text((rx + 22, yr + 16), L["sec_conf"], fill=INK, font=f_sec)
    py = yr + 54
    for prow in pill_rows:
        px = rx + 22
        for txt, v, _ in prow:
            bg_p, fg_p, dot_p = _tier_colors(v)
            pw = _draw_pill(canvas.img, canvas.draw, px, py, txt, f_xs, bg=bg_p, fg=fg_p, dot=dot_p, pad_x=12, h=32)
            px += pw + 10
        py += 42
    if acc_lines:
        canvas.draw.line([(rx + 22, py + 2), (rx + RIGHT_W - 22, py + 2)], fill=(236, 232, 224), width=1)
        py += 12
        for ln in acc_lines:
            canvas.draw.text((rx + 22, py), ln, fill=MUTED, font=f_xs)
            py += 22
    yr += ch + GAP

    # 5. Scannable Map QR Code Card (camera mode OR confirmed site mode)
    # Rule: mainland China -> dual QR (Amap GCJ-02 + Google Maps WGS84); outside China -> Google Maps only.
    if loc_ok and active_loc and (args.setgate is None or _vendor.public_checkin(active_loc, gate)):
        nav_lat, nav_lon = active_loc["lat"], active_loc["lon"]
        in_cn = _vendor.is_mainland_china(nav_lat, nav_lon)
        nav = links(nav_lat, nav_lon, lang=lang)
        google_url = nav[0][1]
        amap_url = next((u for n, u in nav if ("高德" in n or "Amap" in n)), None)
        if in_cn and amap_url:
            qr_amap = render_qr(amap_url, size=140)
            qr_goog = render_qr(google_url, size=140)
            glat, glon = geo.wgs2gcj(nav_lat, nav_lon)
            q_sz = max((qr_amap.size[0] if qr_amap else 128), (qr_goog.size[0] if qr_goog else 128))
            tile_w = (RIGHT_W - 44 - 16) // 2
            tile_h = q_sz + 46
            ch = 56 + tile_h + 64
            canvas.card_box(rx, yr, RIGHT_W, ch)
            canvas.draw.text((rx + 22, yr + 16), L["sec_nav"], fill=INK, font=f_sec)
            pair_spec = [
                (qr_amap, "高德地图 · GCJ-02" if lang == "zh" else "Amap · GCJ-02"),
                (qr_goog, "Google Maps · WGS84"),
            ]
            for idx, (qim, qlbl) in enumerate(pair_spec):
                tx0 = rx + 22 + idx * (tile_w + 16)
                ty0 = yr + 52
                canvas.draw.rounded_rectangle([tx0, ty0, tx0 + tile_w, ty0 + tile_h], radius=12,
                                              fill=BG_SUBTLE, outline=(232, 226, 216), width=1)
                if qim is not None:
                    qx = tx0 + (tile_w - qim.size[0]) // 2
                    qy = ty0 + 8
                    canvas.draw.rounded_rectangle([qx - 3, qy - 3, qx + qim.size[0] + 3, qy + qim.size[1] + 3],
                                                  radius=8, fill=(255, 255, 255), outline=(224, 218, 208), width=1)
                    canvas.img.paste(qim, (qx, qy))
                lw = int(canvas.draw.textlength(qlbl, font=f_xs))
                canvas.draw.text((tx0 + (tile_w - lw) // 2, ty0 + tile_h - 28), qlbl, fill=INK, font=f_xs)
            cy = yr + 52 + tile_h + 12
            canvas.draw.text((rx + 22, cy), f"WGS84  {nav_lat:.6f}, {nav_lon:.6f}", fill=ACCENT, font=f_xs)
            canvas.draw.text((rx + 22, cy + 22), f"GCJ-02 {glat:.6f}, {glon:.6f}", fill=MUTED, font=f_xs)
            yr += ch + GAP
        else:
            qr_im = render_qr(google_url, size=140)
            q_box = (qr_im.size[0] + 8) if qr_im is not None else 0
            ch = max(198, 66 + q_box)
            canvas.card_box(rx, yr, RIGHT_W, ch)
            canvas.draw.text((rx + 22, yr + 16), L["sec_nav"], fill=INK, font=f_sec)
            if qr_im is not None:
                qx, qy = rx + 22, yr + 50
                canvas.draw.rounded_rectangle([qx, qy, qx + q_box, qy + q_box], radius=10,
                                              fill=(255, 255, 255), outline=(224, 218, 208), width=1)
                canvas.img.paste(qr_im, (qx + 4, qy + 4))
                tx = qx + q_box + 20
            else:
                tx = rx + 22
            tw_box = rx + RIGHT_W - 20 - tx
            h_lines = wrap(canvas.draw, L["scan_hint_global"], f_sm, tw_box)
            ty = yr + 54
            for ln in h_lines[:2]:
                canvas.draw.text((tx, ty), ln, fill=INK, font=f_sm)
                ty += 26
            ty += 8
            canvas.draw.text((tx, ty), f"WGS84  {nav_lat:.6f}, {nav_lon:.6f}", fill=ACCENT, font=f_xs)
            ty += 26
            for ln in wrap(canvas.draw, L["nav_also"], f_xs, tw_box)[:2]:
                canvas.draw.text((tx, ty), ln, fill=SOFT, font=f_xs)
                ty += 20
            yr += ch + GAP

    # ================================================================ 4. FOOTER
    y_end = max(yl, yr) + 4
    foot_lines = wrap(canvas.draw, L["footer"], f_xs, W - 2 * MARGIN)
    canvas.ensure(y_end + 28 + 24 * len(foot_lines) + MARGIN)
    canvas.draw.line([(MARGIN, y_end), (W - MARGIN, y_end)], fill=BORDER, width=2)
    fy = y_end + 14
    for ln in foot_lines:
        canvas.draw.text((MARGIN, fy), ln, fill=SOFT, font=f_xs)
        fy += 24

    final = canvas.img.crop((0, 0, W, fy + MARGIN - 16))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    if args.out.suffix.lower() == ".png":
        final.save(args.out, format="PNG", optimize=args.compact_png)
    else:
        final.save(args.out, quality=95, subsampling=0)
    print(f"card ({lang}): {args.out}  ({final.size[0]}x{final.size[1]})")
    if loc_mode == "camera" and active_loc:
        print(f"  coords (camera): {active_loc['lat']:.6f}, {active_loc['lon']:.6f}  h{active_loc['heading']:.0f} p{active_loc['pitch']:+.0f} fov{active_loc['hfov']:.0f} ({active_loc['equiv_focal_mm']:.0f}mm)")
    elif loc_mode == "site" and active_loc:
        hd_s = f"  approx h{active_loc['heading']:.0f}" if active_loc.get("heading") is not None else "  heading on-site"
        print(f"  coords (site ±{active_loc['radius_m']:.0f}m): {active_loc['lat']:.6f}, {active_loc['lon']:.6f}{hd_s}")
    else:
        print(f"  coords: withheld ({pose_reason})")
    for k, v in conf.items():
        print(f"  {k}: {v}")
    if args.explore_out:
        extra = follow_up(active_loc, gate, lang)
        args.explore_out.parent.mkdir(parents=True, exist_ok=True)
        args.explore_out.write_text(json.dumps(extra, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if extra["actions"]:
            print(f"  {extra['question']}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
    main()
