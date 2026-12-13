#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow", "numpy", "opencv-python-headless", "segno", "tzdata", "pyyaml", "pytest"]
# ///
"""Offline unit tests for kino-sleuth scripts (zero network required)."""
from __future__ import annotations

import json
import math
import re
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image, ImageDraw

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import _vendor  # noqa: E402
import card  # noqa: E402
import film  # noqa: E402
import reframe  # noqa: E402
import setgate  # noqa: E402
import still  # noqa: E402
import thennow  # noqa: E402


# ---------------------------------------------------------------- _vendor

def test_neg_coords_and_parse_latlon():
    argv = ["--at", "-33.8688,151.2093", "--heading", "90"]
    fixed = _vendor.neg_coords(argv)
    assert fixed[1] == " -33.8688,151.2093"
    assert _vendor.parse_latlon(fixed[1]) == (-33.8688, 151.2093)
    assert _vendor.fmt_date("20200221") == "2020-02-21"
    assert _vendor.fmt_date("201905") == "2019-05"
    assert _vendor.fmt_date("2009-05") == "2009-05"


# ---------------------------------------------------------------- still.py

def test_still_clean_bars_no_sub_and_grid(tmp_path: Path):
    # 640x480 image with 60px top/bottom black letterbox bars -> 640x360 (16:9)
    arr = np.zeros((480, 640, 3), dtype=np.uint8)
    rng = np.random.default_rng(42)
    arr[60:420, :, :] = rng.integers(40, 200, size=(360, 640, 3), dtype=np.uint8)
    src = tmp_path / "letterbox.jpg"
    Image.fromarray(arr).save(src, quality=95)

    out_dir = tmp_path / "out"
    info = still.clean(src, out_dir, masks=[], sub_band=None, keep_bars=False, no_sub=True)
    assert info["bars_px"]["top"] == 60
    assert info["bars_px"]["bottom"] == 60
    assert info["frame_size"] == [640, 360]
    assert info["subtitle_band"] is None
    assert "16:9" in info["format"]["format"]
    assert (out_dir / "frame_grid.jpg").exists()


# ---------------------------------------------------------------- film.py

def test_film_chinese_year_and_sentence_split():
    # Chinese year followed immediately by 年 previously failed \b word boundary regex.
    page = {
        "lang": "zh",
        "title": "黑暗骑士 (电影)",
        "url": "https://zh.wikipedia.org/wiki/黑暗骑士",
        "extract": "《黑暗骑士》是一部2008年上映的超级英雄电影。本片主要在芝加哥实地拍摄！部分内景在摄影棚搭建。",
    }
    sc, why = film.score_page(page, ["黑暗骑士"], year=2008)
    assert any("year 2008 matches" in w for w in why), f"Chinese year missed: {why}"
    assert any("title matches exactly" in w for w in why), f"Parenthetical suffix broke exact match: {why}"
    assert sc >= 7.0

    sents = film.split_sentences(page["extract"])
    assert len(sents) == 3, f"Chinese sentences were not split: {sents}"
    fs = film.filming_sentences(page)
    assert len(fs["sentences"]) == 2


def test_film_expand_titles():
    en = film.expand_titles(["Psycho"], "en", 1960)
    assert "Psycho (film)" in en and "Psycho (1960 film)" in en
    zh = film.expand_titles(["惊魂记"], "zh", 1960)
    assert "惊魂记 (电影)" in zh and "惊魂记 (1960年电影)" in zh


# ---------------------------------------------------------------- reframe.py

def _synthetic_equirect(w: int = 2048, h: int = 1024) -> np.ndarray:
    """Rich procedural equirectangular scene with non-repetitive textured blocks for SIFT self-tests."""
    rng = np.random.default_rng(1234)
    img = np.full((h, w, 3), 120, dtype=np.uint8)
    for _ in range(900):
        x = int(rng.integers(0, w - 40))
        y = int(rng.integers(int(h * 0.15), int(h * 0.85)))
        bw = int(rng.integers(12, 70))
        bh = int(rng.integers(12, 70))
        col = tuple(int(c) for c in rng.integers(10, 245, size=3))
        cv2.rectangle(img, (x, y), (min(w - 1, x + bw), min(h - 1, y + bh)), col, -1)
        cv2.rectangle(img, (x, y), (min(w - 1, x + bw), min(h - 1, y + bh)), (255 - col[0], 255 - col[1], 255 - col[2]), 2)
    return img


def test_reframe_project_and_recover_pose_from_H(tmp_path: Path):
    eq = _synthetic_equirect()
    # Ground-truth camera looking at heading=137°, pitch=+11°, hfov=48°
    truth_h, truth_p, truth_f = 137.0, 11.0, 48.0
    still_bgr = reframe.project(eq, truth_h, truth_p, truth_f, 800, 450)
    still_path = tmp_path / "synth_still.jpg"
    _vendor.imwrite_unicode(str(still_path), still_bgr, [cv2.IMWRITE_JPEG_QUALITY, 95])
    st = reframe.Still(still_path, [], max_side=800)

    # Render a wide 90° tangent view offset by 18° in heading and 6° in pitch!
    tang = reframe.project(eq, 120.0, 5.0, 90.0, 960, 720)
    inl, mt, sp, zm, rl, H = st.score_with_H(tang)
    assert inl >= 40, f"expected strong RootSIFT match on synthetic tangent view, got {inl}"
    assert H is not None
    est = reframe.recover_pose_from_H(H, st.size, 120.0, 5.0, 90.0, 960, 720)
    assert est is not None
    eh, ep, ef = est
    assert abs(((eh - truth_h + 180) % 360) - 180) < 1.5, f"heading error too large: {eh} vs {truth_h}"
    assert abs(ep - truth_p) < 1.5, f"pitch error too large: {ep} vs {truth_p}"
    assert abs(ef - truth_f) < 2.0, f"hfov error too large: {ef} vs {truth_f}"


def test_reframe_rejects_reflected_homography(tmp_path: Path):
    eq = _synthetic_equirect()
    v = reframe.project(eq, 80.0, 0.0, 60.0, 640, 480)
    p = tmp_path / "orig.jpg"
    _vendor.imwrite_unicode(str(p), v)
    st = reframe.Still(p, [], max_side=640)
    flipped = cv2.flip(v, 1)
    inl, _, _, _, _, H = st.score_with_H(flipped)
    assert inl == 0 and H is None, "chirality check must reject horizontal mirror reflection"


def test_reframe_dedupe_rows():
    pano = {"id": "P1", "lat": 0.0, "lon": 0.0}
    rows = [
        {"pano": pano, "heading": 80.0, "pitch": 2.0, "hfov": 40.0, "effective": 30},
        {"pano": pano, "heading": 81.5, "pitch": 1.0, "hfov": 41.0, "effective": 28},
        {"pano": pano, "heading": 120.0, "pitch": 2.0, "hfov": 40.0, "effective": 20},
    ]
    deduped = reframe.dedupe_rows(rows)
    assert len(deduped) == 2


# ---------------------------------------------------------------- setgate.py

def test_setgate_uncovered_uses_nearest_pano_dist():
    align_far = {
        "best": {"inliers": 7, "dist_from_center_m": 12.0, "spread": 0.3},
        "search": {"panoramas": 5, "nearest_pano_dist_m": 42.0},
        "margin": {"best_over_median": 1.2, "coarse_median_inliers": 6},
        "position_spread_m": 15.0,
    }
    ge = setgate.geometry_evidence(align_far)
    assert ge["state"] == "uncovered"

    align_near_miss = {
        "best": {"inliers": 7, "dist_from_center_m": 8.0, "spread": 0.3},
        "search": {"panoramas": 5, "nearest_pano_dist_m": 6.0},
        "margin": {"best_over_median": 1.2, "coarse_median_inliers": 6},
        "position_spread_m": 15.0,
    }
    assert setgate.geometry_evidence(align_near_miss)["state"] == "unmatched"
    assert setgate.geometry_evidence(align_near_miss, contradicts=True)["state"] == "disagrees"
    assert setgate.visitable_of("location", "unknown") == (False, "unknown")
    assert setgate.visitable_of("location", "public") == (True, "yes")
    assert setgate.visitable_of("studio-set", "public") == (False, "no")


# ---------------------------------------------------------------- thennow.py

def test_thennow_photo_mode_aligned(tmp_path: Path):
    eq = _synthetic_equirect()
    still_bgr = reframe.project(eq, 50.0, 2.0, 55.0, 800, 450)
    now_bgr = reframe.project(eq, 54.0, 4.0, 62.0, 800, 450)
    # Paint a "new building" rectangle on now_bgr so change_map sees real difference
    cv2.rectangle(now_bgr, (560, 120), (740, 360), (20, 20, 220), -1)
    p_still = tmp_path / "still.jpg"
    p_now = tmp_path / "now.jpg"
    _vendor.imwrite_unicode(str(p_still), still_bgr, [cv2.IMWRITE_JPEG_QUALITY, 95])
    _vendor.imwrite_unicode(str(p_now), now_bgr, [cv2.IMWRITE_JPEG_QUALITY, 95])
    out_json = tmp_path / "thennow.json"
    r = subprocess.run(
        [sys.executable, str(SCRIPTS / "thennow.py"), str(p_still),
         "--now-photo", str(p_now), "--now-date", "2026-05", "--now-source", "test photo",
         "--film-year", "1990", "--width", "640", "--out", str(out_json)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=_vendor.utf8_env(), check=True,
    )
    data = json.loads(out_json.read_text(encoding="utf-8"))
    assert data["mode"] == "reference-photo"
    assert data["metrics"]["aligned"] is True
    assert data["metrics"]["still_vs_now_inliers"] >= 20
    assert data["metrics"]["years_film_to_now"] == 36
    assert (tmp_path / "thennow.png").exists()
    assert Image.open(tmp_path / "thennow.png").format == "PNG"
    assert (tmp_path / "change_map.jpg").exists()


# ---------------------------------------------------------------- card.py

def test_card_wrap_no_midword_split_or_orphan_punct():
    im = Image.new("RGB", (600, 200), "white")
    d = ImageDraw.Draw(im)
    f = _vendor.font(24)
    lines = card.wrap(d, "这一段是步行区，Google Street View 在台阶上没有全景（太阳在画面左后方）。", f, 360)
    for ln in lines:
        assert not ln[0] in card.NO_START, f"orphan leading punctuation in {lines}"
    joined = " ".join(lines)
    assert "Google" in joined and "Street" in joined
    # Ensure 'Google' was never broken across two lines as 'Go' + 'ogle'
    assert any("Google" in ln for ln in lines), f"English word broken across lines: {lines}"


def test_card_confidence_angle_requires_position_high():
    # Position is medium (spread 30m > 15m), so angle must NOT be high even if inliers >= 30 and roll == 0.
    pose = {
        "best": {"inliers": 35, "zoom": 1.0, "roll": 1.0},
        "margin": {"best_over_median": 12.0},
        "position_spread_m": 30.0,
    }
    conf = card.confidence(pose, None, {"verdict": "location", "visitable": False, "visitable_status": "unknown"})
    assert conf["位置"] == "中"
    assert conf["机位角度"] == "中"
    assert conf["可打卡"] == "未核实"


def test_card_dynamic_height_no_clipping(tmp_path: Path):
    # Long notes (> 80 lines) must expand canvas beyond 2400px without truncating.
    notes = tmp_path / "notes.md"
    notes.write_text("\n\n".join(f"第 {i} 条实地打卡提示：保持安全距离，对照建筑立面与窗格节奏。" for i in range(1, 60)),
                     encoding="utf-8")
    out_jpg = tmp_path / "card.png"
    subprocess.run(
        [sys.executable, str(SCRIPTS / "card.py"), "--title", "长文本测试", "--notes", str(notes), "--out", str(out_jpg)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=_vendor.utf8_env(), check=True,
    )
    im = Image.open(out_jpg)
    assert im.format == "PNG" and im.size[1] > 2400, f"expected dynamic height > 2400, got {im.size}"


def test_reframe_trim_gsv_padding():
    # Legacy 2008 GSV pano: 3328x1664 valid pixels padded inside 4096x2048 black canvas
    padded = np.zeros((2048, 4096, 3), dtype=np.uint8)
    padded[:1664, :3328, :] = 120
    trimmed = reframe._trim_gsv_padding(padded)
    assert trimmed is not None and trimmed.shape == (1664, 3328, 3)

    # All-black zoom=4 canvas returns None so fetch_equirect steps down to zoom=3
    black = np.zeros((1024, 2048, 3), dtype=np.uint8)
    assert reframe._trim_gsv_padding(black) is None


def test_thennow_dedupe_captures():
    caps = [
        {"id": "A", "date": "2020-02-21"},
        {"id": "A", "date": "2020-02-21"},
        {"id": "B", "date": "2015-12-29"},
    ]
    out = thennow._dedupe_captures(caps)
    assert [c["id"] for c in out] == ["A", "B"]


def test_still_strips_white_screenshot_margins(tmp_path: Path):
    arr = np.full((420, 640, 3), 255, dtype=np.uint8)
    rng = np.random.default_rng(7)
    arr[30:390, :, :] = rng.integers(30, 180, size=(360, 640, 3), dtype=np.uint8)
    src = tmp_path / "white_margin.jpg"
    Image.fromarray(arr).save(src, quality=95)
    info = still.clean(src, tmp_path / "out", masks=[], sub_band=None, keep_bars=False, no_sub=True)
    assert info["bars_px"]["top"] >= 28 and info["bars_px"]["bottom"] >= 28
    assert info["frame_size"][1] <= 364


def test_dino_semantic_gate_thresholds():
    # Must reject weak similarity or low margin over median
    assert reframe._dino_semantic_locked(
        {"glob_sim": 0.78, "inliers": 32, "mean_inlier_sim": 0.72, "spread": 0.45, "zoom": 1.02}, med_sim=0.35
    ) is True
    assert reframe._dino_semantic_locked(
        {"glob_sim": 0.50, "inliers": 32, "mean_inlier_sim": 0.72, "spread": 0.45, "zoom": 1.02}, med_sim=0.35
    ) is False
    assert reframe._dino_semantic_locked(
        {"glob_sim": 0.72, "inliers": 32, "mean_inlier_sim": 0.72, "spread": 0.45, "zoom": 1.02}, med_sim=0.65
    ) is False


def test_film_adaptation_lead_not_penalized():
    page = {
        "lang": "en",
        "title": "Forrest Gump",
        "url": "https://en.wikipedia.org/wiki/Forrest_Gump",
        "extract": "Forrest Gump is a 1994 American comedy-drama film directed by Robert Zemeckis. An adaptation of the 1986 novel by Winston Groom.",
    }
    sc, why = film.score_page(page, ["Forrest Gump"], year=1994)
    assert sc >= 7.0 and "summary reads like something else" not in why


def test_card_bilingual_same_qid_high_confidence():
    f = {
        "best": {"title": "Forrest Gump", "qid": "Q134773", "score": 7.0},
        "candidates": [
            {"lang": "en", "title": "Forrest Gump", "qid": "Q134773", "score": 7.0},
            {"lang": "zh", "title": "阿甘正传", "qid": "Q134773", "score": 7.0},
        ],
    }
    assert card.confidence(None, f, None)["影片识别"] == "高"


def test_reframe_focus_preserves_full_frame_optical_center(tmp_path: Path):
    eq = _synthetic_equirect()
    truth_h, truth_p, truth_f = 215.0, 4.0, 52.0
    still_bgr = reframe.project(eq, truth_h, truth_p, truth_f, 800, 450)
    # Paint the top 45% solid grey (simulating CGI sky) and focus strictly on lower 55%!
    still_bgr[:200, :, :] = 128
    p = tmp_path / "vfx_sky.jpg"
    _vendor.imwrite_unicode(str(p), still_bgr, [cv2.IMWRITE_JPEG_QUALITY, 95])
    st = reframe.Still(p, [], max_side=800, focus=[(0.0, 0.45, 1.0, 1.0)])
    tang = reframe.project(eq, 210.0, 0.0, 90.0, 960, 720)
    inl, _, _, _, _, H = st.score_with_H(tang)
    assert inl >= 25 and H is not None
    est = reframe.recover_pose_from_H(H, st.size, 210.0, 0.0, 90.0, 960, 720)
    assert est is not None
    eh, ep, ef = est
    assert abs(((eh - truth_h + 180) % 360) - 180) < 2.0, f"focus shifted heading: {eh} vs {truth_h}"
    assert abs(ep - truth_p) < 2.0, f"focus shifted pitch: {ep} vs {truth_p}"
    assert abs(ef - truth_f) < 3.0, f"focus shifted hfov: {ef} vs {truth_f}"


def test_pose_py_resection_bridge_and_english_card(tmp_path: Path):
    # Vendored geo-sleuth pose.py solve output JSON
    pose_json = {
        "camera_ll": [48.8584, 2.2945], "height": 42.0, "heading": 135.0, "pitch": -4.0, "roll": 1.2,
        "hfov": 50.0, "rms_px": 4.2, "points": 7, "unknowns": 6, "dof": 8, "radius_m": 12.5,
    }
    np_pose = _vendor.normalize_pose(pose_json)
    assert np_pose is not None and np_pose["source_kind"] == "resection" and np_pose["verified"] is True
    assert setgate.geometry_evidence(pose_json)["state"] == "agrees"
    conf_en = card.confidence(pose_json, None, {"verdict": "location", "visitable_status": "yes"}, lang="en")
    assert conf_en["Position"] == "High" and conf_en["Camera Angle"] == "High" and conf_en["Visitable"] == "Yes"

    # Render an English check-in card from pose.py JSON without network (no satellite via bogus proxy? just pass unverified/resection)
    p_file = tmp_path / "pose_solved.json"
    p_file.write_text(json.dumps(pose_json), encoding="utf-8")
    lt_file = tmp_path / "light.json"
    subprocess.run([sys.executable, str(SCRIPTS / "lightmatch.py"), "--pose", str(p_file), "--tz", "Europe/Paris",
                    "--out", str(lt_file)], check=True, capture_output=True, env=_vendor.utf8_env())
    lt = json.loads(lt_file.read_text(encoding="utf-8"))
    assert abs(lt["at"][0] - 48.8584) < 1e-4 and lt["heading"] == 135.0


def test_card_visual_widgets():
    dial = card.render_compass_dial(231.0, 28.0, size=192)
    assert dial.size == (192, 192) and dial.mode == "RGBA"
    icon = card.render_aspect_icon(2.39, w=108, h=66)
    assert icon.size == (108, 66)
    bar = card.render_daylight_bar({"sunrise": "07:30", "golden_morning_end": "08:00",
                                    "golden_evening": "16:30", "sunset": "17:00"}, ("08:00", "09:10"), width=500, lang="en")
    assert bar.size[0] == 500
    url = "https://www.google.com/maps/search/?api=1&query=37.101235,-109.991216"
    qr = card.render_qr(url, size=128)
    assert qr is not None and qr.size[0] >= 128
    decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(np.asarray(qr))
    assert decoded == url, f"QR failed to decode cleanly: {decoded!r}"


def test_card_china_dual_qr(tmp_path: Path):
    # Mainland China coordinates must generate both Amap (GCJ-02) and Google Maps (WGS84) scannable QR links
    nav_cn = card.links(31.243822, 121.474356, lang="zh")
    amap_url = next(u for n, u in nav_cn if "高德" in n)
    google_url = next(u for n, u in nav_cn if n == "Google Maps")
    for u in (amap_url, google_url):
        qr = card.render_qr(u, size=128)
        assert qr is not None
        decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(np.asarray(qr))
        assert decoded == u

    # Outside China must emit Google Maps without Amap
    nav_us = card.links(37.101235, -109.991216, lang="en")
    assert all("amap" not in u.lower() for _, u in nav_us)


def test_film_wikidata_mul_english_label():
    ent = {
        "id": "Q25191",
        "labels": {
            "mul": {"language": "mul", "value": "Christopher Nolan"},
            "zh": {"language": "zh", "value": "克里斯托弗·诺兰"},
        },
    }
    assert "mul" in film.LABELS
    assert film.label_of(ent) == "克里斯托弗·诺兰"
    assert film.label_of(ent, ("en", "mul", *film.LABELS)) == "Christopher Nolan"


def test_site_pin_with_look_toward_and_normalize(tmp_path: Path):
    site_file = tmp_path / "site.json"
    subprocess.run(
        [sys.executable, str(SCRIPTS / "site.py"), "pin",
         "--at", "24.96678,121.92252", "--name", "大里车站临海月台",
         "--address", "台湾宜兰县头城镇滨海路六段 326 号",
         "--radius", "60", "--look-toward", "24.96550,121.92800",
         "--source", "OSM 坐标 + 台铁实址",
         "--reason", "1989 年木栅栏已改建，且月台无街景车覆盖",
         "--out", str(site_file)],
        check=True, capture_output=True, text=True, encoding="utf-8", errors="replace", env=_vendor.utf8_env(),
    )
    raw = json.loads(site_file.read_text(encoding="utf-8"))
    np_site = _vendor.normalize_pose(raw)
    assert np_site is not None
    assert np_site["source_kind"] == "site" and np_site["precision_level"] == "site"
    assert np_site["verified"] is True
    assert 95.0 <= np_site["heading"] <= 120.0   # ESE toward Pacific coastline
    assert np_site["radius_m"] == 60.0
    # Load scripts/site.py directly (avoid stdlib site module name collision)
    import importlib.util
    spec = importlib.util.spec_from_file_location("kino_site", SCRIPTS / "site.py")
    kino_site = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(kino_site)
    qs = kino_site._nominatim_queries("大里車站", "宜蘭")
    assert any("station" in q and "大里" in q for q in qs)
    # Hong Kong & Macau must map to countrycodes=cn + bounded SAR viewbox for OSM Nominatim
    hk_p = kino_site._nominatim_params("石澳健康院", "hk", None, 5)
    assert hk_p["countrycodes"] == "cn" and hk_p["bounded"] == 1 and "113.82" in hk_p["viewbox"]
    mo_p = kino_site._nominatim_params("大三巴牌坊", "mo", None, 5)
    assert mo_p["countrycodes"] == "cn" and mo_p["bounded"] == 1 and "113.52" in mo_p["viewbox"]


def test_lightmatch_heading_optional_for_site(tmp_path: Path):
    site_file = tmp_path / "site.json"
    site_file.write_text(json.dumps({
        "source_kind": "site", "verified": True, "lat": 24.96678, "lon": 121.92252,
        "radius_m": 60.0, "heading": None, "place_name": "Dali Station",
    }), encoding="utf-8")
    lt_file = tmp_path / "light.json"
    subprocess.run(
        [sys.executable, str(SCRIPTS / "lightmatch.py"), "--pose", str(site_file),
         "--tz", "Asia/Taipei", "--step-days", "30", "--out", str(lt_file)],
        check=True, capture_output=True, text=True, encoding="utf-8", errors="replace", env=_vendor.utf8_env(),
    )
    lt = json.loads(lt_file.read_text(encoding="utf-8"))
    assert lt["heading"] is None and len(lt["days"]) >= 12 and lt["days"][0]["sunrise"]

    # --sun-rel without heading must still fail clearly
    bad = subprocess.run(
        [sys.executable, str(SCRIPTS / "lightmatch.py"), "--pose", str(site_file),
         "--sun-rel", "30", "--out", str(tmp_path / "bad.json")],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=_vendor.utf8_env(),
    )
    assert bad.returncode != 0


def test_setgate_site_neutral_no_circular_boost():
    site_raw = {"source_kind": "site", "verified": True, "lat": 24.96678, "lon": 121.92252,
                "radius_m": 60.0, "place_name": "大里车站临海月台"}
    ge = setgate.geometry_evidence(site_raw)
    assert ge["state"] == "site-only"
    # Neutral: neither boosts score_loc nor adds unmatched penalty to score_set
    d = setgate.decide({"set": [], "location": [], "vfx": []}, [], ge)
    assert d["scores"] == {"set": 0, "location": 0, "vfx": 0}


def test_thennow_rejects_site_pose_with_guidance(tmp_path: Path):
    still_p = tmp_path / "still.jpg"
    Image.new("RGB", (320, 240), (90, 110, 120)).save(still_p)
    site_p = tmp_path / "site.json"
    site_p.write_text(json.dumps({"source_kind": "site", "verified": True, "lat": 24.96678, "lon": 121.92252}),
                      encoding="utf-8")
    r = subprocess.run(
        [sys.executable, str(SCRIPTS / "thennow.py"), str(still_p), "--pose", str(site_p),
         "--out", str(tmp_path / "tn.json")],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=_vendor.utf8_env(),
    )
    assert r.returncode != 0 and "--now-photo" in (r.stderr + r.stdout)


def test_card_site_level_renders_qr_and_respects_set_gate(tmp_path: Path):
    still_p = tmp_path / "frame.jpg"
    Image.new("RGB", (640, 480), (70, 105, 118)).save(still_p)
    still_json = tmp_path / "still.json"
    still_json.write_text(json.dumps({
        "aspect": 1.33, "format": {"format": "Academy 1.37"},
        "colour": {"mean_saturation": 0.24}, "grain": {"sigma": 0.6},
        "files": {"frame": str(still_p)},
    }), encoding="utf-8")
    align_json = tmp_path / "align.json"
    align_json.write_text(json.dumps({
        "best": {"lat": 24.966, "lon": 121.922, "heading": 90.0, "hfov": 50.0, "inliers": 3},
        "search": {"panoramas": 4},
    }), encoding="utf-8")
    Image.new("RGB", (640, 480), (200, 30, 30)).save(tmp_path / "align_best_view.jpg")
    site_json = tmp_path / "site.json"
    site_json.write_text(json.dumps({
        "source_kind": "site", "verified": True, "lat": 24.96678, "lon": 121.92252,
        "radius_m": 60.0, "heading": None, "place_name": "大里车站临海月台",
        "evidence_source": "OSM 坐标 + 台铁实址",
        "why_site_only": "木栅栏已改建且月台无街景覆盖",
    }), encoding="utf-8")
    gate_loc = tmp_path / "gate_loc.json"
    gate_loc.write_text(json.dumps({"verdict": "location", "access": "public", "visitable": True,
                                    "visitable_status": "yes", "scores": {"location": 7, "set": 0, "vfx": 0}}),
                        encoding="utf-8")
    lt_file = tmp_path / "light.json"
    subprocess.run([sys.executable, str(SCRIPTS / "lightmatch.py"), "--pose", str(site_json),
                    "--tz", "Asia/Taipei", "--step-days", "30", "--out", str(lt_file)],
                   check=True, capture_output=True, env=_vendor.utf8_env())

    out_ok = tmp_path / "site_card.png"
    r1 = subprocess.run(
        [sys.executable, str(SCRIPTS / "card.py"), "--title", "悲情城市", "--scene", "宜兰大里车站 · 临海月台",
         "--still", str(still_json), "--pose", str(align_json), "--site", str(site_json),
         "--light", str(lt_file), "--setgate", str(gate_loc),
         "--proxy", "http://127.0.0.1:1", "--out", str(out_ok)],
        check=True, capture_output=True, text=True, encoding="utf-8", errors="replace", env=_vendor.utf8_env(),
    )
    assert "coords (site ±60m): 24.966780, 121.922520" in r1.stdout
    assert "位置: 中（场址）" in r1.stdout and "机位角度: 待微调" in r1.stdout
    im_ok = Image.open(out_ok)
    assert im_ok.format == "PNG"
    decoded, _, _ = cv2.QRCodeDetector().detectAndDecode(np.asarray(im_ok))
    assert "24.966780,121.922520" in decoded

    gate_set = tmp_path / "gate_set.json"
    gate_set.write_text(json.dumps({"verdict": "studio-set", "access": "unknown", "visitable": False,
                                    "visitable_status": "no", "scores": {"location": 0, "set": 6, "vfx": 0}}),
                        encoding="utf-8")
    out_blk = tmp_path / "set_card.png"
    r2 = subprocess.run(
        [sys.executable, str(SCRIPTS / "card.py"), "--title", "棚拍测试",
         "--still", str(still_json), "--site", str(site_json), "--setgate", str(gate_set),
         "--proxy", "http://127.0.0.1:1", "--out", str(out_blk)],
        check=True, capture_output=True, text=True, encoding="utf-8", errors="replace", env=_vendor.utf8_env(),
    )
    assert "coords: withheld" in r2.stdout


def test_route_handles_site_stop_without_heading(tmp_path: Path):
    p1 = tmp_path / "a.align.json"
    p1.write_text(json.dumps({"best": {"lat": 24.9660, "lon": 121.9220, "heading": 90.0, "hfov": 50.0, "inliers": 30}}),
                  encoding="utf-8")
    p2 = tmp_path / "b.site.json"
    p2.write_text(json.dumps({"source_kind": "site", "verified": True, "lat": 24.9670, "lon": 121.9230, "heading": None}),
                  encoding="utf-8")
    out_r = tmp_path / "route.json"
    subprocess.run(
        [sys.executable, str(SCRIPTS / "route.py"), "--poses", str(p1), str(p2),
         "--names", "Station Road,Seaside Platform", "--out", str(out_r)],
        check=True, capture_output=True, text=True, encoding="utf-8", errors="replace", env=_vendor.utf8_env(),
    )
    rt = json.loads(out_r.read_text(encoding="utf-8"))
    assert len(rt["stops"]) == 2 and rt["stops"][1]["source_kind"] == "site" and rt["stops"][1]["heading"] is None


def test_is_mainland_china_excludes_hk_macau_taiwan():
    assert _vendor.is_mainland_china(31.2438, 121.4744) is True   # Shanghai
    assert _vendor.is_mainland_china(29.5626, 106.5778) is True   # Chongqing
    assert _vendor.is_mainland_china(22.2915, 114.2082) is False  # Hong Kong
    assert _vendor.is_mainland_china(22.1987, 113.5439) is False  # Macau
    assert _vendor.is_mainland_china(25.0330, 121.5654) is False  # Taipei
    assert _vendor.is_mainland_china(35.3092, 139.5289) is False  # Kamakura



def test_skill_md_codex_compliance():
    root = SCRIPTS.parent
    skill_md = (root / "SKILL.md").read_text(encoding="utf-8")
    m = re.search(r"^name:\s*(.+)$", skill_md, re.M)
    d = re.search(r"^description:\s*(.+)$", skill_md, re.M)
    assert m and m.group(1).strip() == "kino-sleuth"
    assert d and 40 < len(d.group(1).strip()) <= 1024, f"description length {len(d.group(1).strip()) if d else 0} exceeds Codex 1024 limit"
    oai = (root / "agents" / "openai.yaml").read_text(encoding="utf-8")
    assert "display_name:" in oai and "short_description:" in oai


def test_unicode_chinese_temp_path_end_to_end(tmp_path: Path):
    cdir = tmp_path / "中文临时路径_港片测试"
    cdir.mkdir(parents=True, exist_ok=True)
    eq = _synthetic_equirect()
    still_bgr = reframe.project(eq, 50.0, 2.0, 55.0, 640, 360)
    now_bgr = reframe.project(eq, 53.0, 3.0, 60.0, 640, 360)
    p_still = cdir / "剧照_输入.jpg"
    p_now = cdir / "现场_参考.jpg"
    assert _vendor.imwrite_unicode(p_still, still_bgr, [cv2.IMWRITE_JPEG_QUALITY, 95])
    assert _vendor.imwrite_unicode(p_now, now_bgr, [cv2.IMWRITE_JPEG_QUALITY, 95])
    read_back = _vendor.imread_unicode(p_still)
    assert read_back is not None and read_back.shape == still_bgr.shape

    # Run still.py, thennow.py (--now-photo), lightmatch.py (--tz Asia/Hong_Kong), and card.py inside Chinese path
    still_dir = cdir / "清洗输出"
    subprocess.run([sys.executable, str(SCRIPTS / "still.py"), "clean", str(p_still), "--no-sub", "--out-dir", str(still_dir)],
                   check=True, capture_output=True, text=True, encoding="utf-8", errors="replace", env=_vendor.utf8_env())
    tn_json = cdir / "今昔.json"
    subprocess.run([sys.executable, str(SCRIPTS / "thennow.py"), str(still_dir / "frame.jpg"),
                    "--now-photo", str(p_now), "--now-date", "2026-05", "--now-source", "中文来源",
                    "--width", "480", "--out", str(tn_json)],
                   check=True, capture_output=True, text=True, encoding="utf-8", errors="replace", env=_vendor.utf8_env())
    assert (cdir / "thennow.png").exists()
    lt_json = cdir / "光照.json"
    subprocess.run([sys.executable, str(SCRIPTS / "lightmatch.py"), "--at", "22.2991,114.1728",
                    "--tz", "Asia/Hong_Kong", "--step-days", "40", "--out", str(lt_json)],
                   check=True, capture_output=True, text=True, encoding="utf-8", errors="replace", env=_vendor.utf8_env())
    card_png = cdir / "港片打卡卡.png"
    subprocess.run([sys.executable, str(SCRIPTS / "card.py"), "--title", "中文路径测试",
                    "--still", str(still_dir / "still.json"), "--site-at", "22.299072,114.172834",
                    "--site-source", "OSM 坐标", "--light", str(lt_json),
                    "--proxy", "http://127.0.0.1:1", "--out", str(card_png)],
                   check=True, capture_output=True, text=True, encoding="utf-8", errors="replace", env=_vendor.utf8_env())
    im_bgr = _vendor.imread_unicode(card_png)
    assert im_bgr is not None
    dec, _, _ = cv2.QRCodeDetector().detectAndDecode(im_bgr)
    assert "22.299072,114.172834" in dec


def test_lightmatch_tz_utc_offset_and_iana(tmp_path: Path):
    for tz_arg in ("Asia/Hong_Kong", "UTC+8", "+09:00"):
        out = tmp_path / f"lt_{tz_arg.replace('/', '_').replace(':', '')}.json"
        subprocess.run([sys.executable, str(SCRIPTS / "lightmatch.py"), "--at", "22.2991,114.1728",
                        "--tz", tz_arg, "--step-days", "60", "--out", str(out)],
                       check=True, capture_output=True, text=True, encoding="utf-8", errors="replace", env=_vendor.utf8_env())
        d = json.loads(out.read_text(encoding="utf-8"))
        assert len(d["days"]) >= 6 and d["days"][0]["sunrise"]


def test_doctor_no_devnull_and_overpass_mirrors():
    doc_src = (SCRIPTS / "doctor.py").read_text(encoding="utf-8")
    assert "os.devnull" not in doc_src, "avoid -o os.devnull (-o nul) on Windows Git-Bash/MSYS curl"
    assert "OVERPASS_MIRRORS" in doc_src and "/api/interpreter" in doc_src
    assert "tz_check" in doc_src and '"tzdata"' in doc_src



def test_single_skill_md_clean_layout_and_font_fallback():
    import yaml
    skill_root = SCRIPTS.parent
    skill_mds = list(skill_root.rglob("SKILL.md"))
    assert len(skill_mds) == 1 and skill_mds[0] == skill_root / "SKILL.md", f"unexpected nested SKILL.md: {skill_mds}"
    assert not (skill_root / "vendor" / "geo-sleuth" / "SKILL.md").exists()
    assert not (skill_root / "plugin.json").exists(), "plugin.json belongs at repo root, not inside installable skill dir"
    assert not (skill_root / ".claude-plugin").exists()
    text = (skill_root / "SKILL.md").read_text(encoding="utf-8")
    fm = text.split("---", 2)[1]
    meta = yaml.safe_load(fm)
    assert meta["name"] == "kino-sleuth" and len(meta["description"]) <= 1024
    oai = yaml.safe_load((skill_root / "agents" / "openai.yaml").read_text(encoding="utf-8"))
    assert oai["interface"]["display_name"] == "Kino Sleuth"
    f = _vendor.font(24)
    assert hasattr(f, "size") or hasattr(f, "getbbox")


# ------------------------------------------------------------- performance regressions

def test_budget_skips_backoff_and_uses_remaining_time_for_fallback(monkeypatch):
    from types import SimpleNamespace
    clock = [100.0]
    calls = []

    def curl(cmd, **kwargs):
        calls.append((float(cmd[cmd.index("--max-time") + 1]), kwargs["timeout"]))
        clock[0] += 3
        return SimpleNamespace(returncode=28)

    def fallback(req, timeout):
        calls.append(timeout)
        raise TimeoutError("offline")

    monkeypatch.setattr(_vendor, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(_vendor.subprocess, "run", curl)
    monkeypatch.setattr(_vendor.urllib.request, "build_opener", lambda *a: SimpleNamespace(open=fallback))
    with pytest.raises(TimeoutError, match="budget"):
        _vendor.http_json("https://example.invalid/", deadline=104, retries=2, backoff=4)
    assert calls == [(4, 4), 1]


def test_budget_limits_slow_stream(monkeypatch):
    from contextlib import nullcontext
    from types import SimpleNamespace
    clock = [100.0]

    def read1(size):
        clock[0] += 1
        assert clock[0] <= 103
        return b"x"

    opener = SimpleNamespace(open=lambda *a, **kw: nullcontext(SimpleNamespace(read1=read1)))
    monkeypatch.setattr(_vendor, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(_vendor.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=28))
    monkeypatch.setattr(_vendor.urllib.request, "build_opener", lambda *a: opener)
    with pytest.raises(RuntimeError, match="budget exhausted"):
        _vendor.fetch_bytes_safe("https://example.invalid/", deadline=103)
    assert clock[0] == 103


def test_film_budget_allows_cache_but_skips_wait_and_requests(tmp_path, monkeypatch):
    monkeypatch.setattr(_vendor, "cache_dir", lambda name: tmp_path)
    monkeypatch.setattr(_vendor, "http_json", lambda *a, **kw: pytest.fail("unexpected network call"))
    monkeypatch.setattr(film, "_deadline", film.time.monotonic() + 0.1)
    monkeypatch.setattr(film, "_last_wiki", film.time.monotonic())
    with pytest.raises(film.Budget):
        film.wiki_get("en", {"query": "test"}, None)
    monkeypatch.setattr(film, "_deadline", 0.0)
    (tmp_path / "Q1.json").write_text('{"id":"Q1"}', encoding="utf-8")
    assert film.wd_entities(["Q1", "Q2"], None) == {"Q1": {"id": "Q1"}}


def test_film_stops_per_entity_fallback_at_deadline(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(film, "_deadline", film.time.monotonic() + 30)
    monkeypatch.setattr(film, "_wd_last_call", 0.0)
    monkeypatch.setattr(_vendor, "cache_dir", lambda name: tmp_path)

    def fetch(url, proxy, **kwargs):
        assert kwargs["deadline"] == film._deadline
        calls.append(url)
        if len(calls) == 1:
            raise RuntimeError("batch unavailable")
        film._deadline = 0.0
        return {"entities": {"Q1": {"id": "Q1"}}}

    monkeypatch.setattr(_vendor, "http_json", fetch)
    assert film.wd_entities(["Q1", "Q2", "Q3"], None) == {"Q1": {"id": "Q1"}}
    assert len(calls) == 2


def test_trim_padding_exact_thresholds_and_noncontiguous_input():
    pano = np.full((192, 768, 3), 3, np.uint8)[:, ::2]
    assert reframe._trim_gsv_padding(pano) is None
    pano[:128, :256] = 5
    cropped = reframe._trim_gsv_padding(pano)
    assert np.array_equal(cropped, pano[:128, :256])
    pano[:] = 0
    assert reframe._trim_gsv_padding(pano) is None


def test_polish_reuses_exact_poses_and_preserves_ties(monkeypatch):
    seed = {"pano": {"id": "A"}, "heading": 90., "pitch": 5., "hfov": 55., "effective": 20}
    seen = []
    monkeypatch.setattr(reframe, "_h_step", lambda *a: seed)

    def score(still, source, jobs, workers, width):
        rows = []
        for pano, hd, pt, fv in jobs:
            seen.append((hd, pt, fv))
            # Heading wins the inter-axis tie even if the pitch has more inliers.
            tied = (hd, pt, fv) in [(87., 5., 55.), (90., 8., 55.)]
            rows.append({"pano": pano, "heading": hd, "pitch": pt, "hfov": fv,
                         "effective": 30 if tied else 12, "inliers": int(pt), "matches": 35})
        return rows

    monkeypatch.setattr(reframe, "_score_jobs", score)
    winner = reframe.polish(None, None, seed, 8, 640)
    assert (winner["heading"], winner["pitch"], winner["hfov"]) == (87., 5., 55.)
    assert len(seen) == len(set(seen)) < 43


def test_change_map_no_overlap_and_black_threshold():
    rng = np.random.default_rng(42)
    now = rng.integers(35, 250, (128, 160, 3), np.uint8)
    then = np.full_like(now, (3, 2, 0))
    heat, fraction = thennow.change_map(then, now, None)
    assert fraction == 0 and np.array_equal(heat, now)
    then[:] = (3, 2, 1)
    heat, fraction = thennow.change_map(then, now, None)
    assert fraction > 0 and not np.array_equal(heat, now)
    shift = np.float64([[1, 0, 500], [0, 1, 0], [0, 0, 1]])
    heat, fraction = thennow.change_map(then, now, shift)
    assert fraction == 0 and np.array_equal(heat, now)


def test_change_map_warp_matches_identity_for_valid_pixels():
    rng = np.random.default_rng(4)
    a = rng.integers(25, 255, (173, 222, 3), np.uint8)
    b = a.copy()
    b[40:90, 35:125] = 150
    raw, frac = thennow.change_map(a, b, None)
    warped, other = thennow.change_map(a, b, np.eye(3))
    assert np.array_equal(raw, warped) and 0 < frac == other < 1


def test_png_compression_modes_preserve_pixels(tmp_path, monkeypatch):
    src = tmp_path / "still.png"
    Image.new("RGB", (256, 128), (20, 45, 70)).save(src)
    for module, args, output in [
        (card, ["--title", "Test", "--now-photo", str(src), "--out", str(tmp_path / "card.png")], "card.png"),
        (thennow, [str(src), "--now-photo", str(src), "--width", "256", "--no-dino",
                   "--out", str(tmp_path / "tn.json")], "thennow.png"),
    ]:
        pixels = []
        for flags in ([], ["--compact-png"]):
            monkeypatch.setattr(sys, "argv", [module.__name__, *args, *flags])
            module.main()
            with Image.open(tmp_path / output) as im:
                assert im.format == "PNG"
                pixels.append((im.size, im.mode, im.tobytes()))
        assert pixels[0] == pixels[1]


def test_sift_ratio_backends_agree_with_duplicate_descriptors():
    rng = np.random.default_rng(56)
    train = reframe._rootsift(rng.random((175, 128), dtype=np.float32))
    train[1] = train[0]
    query = np.vstack([train, train[:103]])
    matcher = cv2.BFMatcher(cv2.NORM_L2)
    reference = reframe._ratio_pairs(query, train, matcher, False)
    assert reference and reference == reframe._ratio_pairs(query, train, matcher, True)
    assert all(j > 1 for _, j in reference)


if __name__ == "__main__":
    cases = sorted(Path(__file__).parent.glob("*_cases.py"))
    raise SystemExit(pytest.main([__file__, *map(str, cases), "-v"]))
