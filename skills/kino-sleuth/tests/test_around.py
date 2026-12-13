#!/usr/bin/env python3
# /// script
# requires-python = ">=3.10"
# dependencies = ["pillow", "numpy", "opencv-python-headless", "segno"]
# ///
"""Offline checks for around.py. All provider imagery is synthetic."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import _vendor  # noqa: E402
import around  # noqa: E402
import card  # noqa: E402
import reframe  # noqa: E402


class AroundTests(unittest.TestCase):
    def setUp(self):
        self.gate = {"access": "public", "verdict": "location", "visitable": True, "visitable_status": "yes"}
        self.best = {"pano_id": "old-cap_1", "date": "200805", "north_calibrated": True,
                     "lat": 41.876838, "lon": -87.63519, "heading": 350.5, "pitch": 4,
                     "hfov": 51, "inliers": 15}
        self.pose = {"engine": "gsv", "best": self.best, "still_size": [1850, 1000],
                     "captures": {"current": {"id": "new", "date": "2026-10"}}}

    def test_offline_plan_and_google_links(self):
        result = around.plan(self.pose, self.gate, "zh")
        self.assertEqual(result["pano_id"], "old-cap_1")
        self.assertEqual(result["date"], "2008-05")
        reply = card.follow_up(_vendor.normalize_pose(self.pose), self.gate, "zh")
        self.assertEqual(reply["panorama"], result)
        self.assertIn("180°", reply["question"])
        views = {v["id"]: v for v in result["views"]}
        self.assertEqual({k: v["heading"] for k, v in views.items()},
                         {"film": 350.5, "left": 260.5, "right": 80.5, "behind": 170.5, "wide": 350.5})
        query = parse_qs(urlparse(views["behind"]["url"]).query)
        self.assertEqual(query, {"api": ["1"], "map_action": ["pano"], "pano": ["old-cap_1"],
                                 "viewpoint": ["41.876838,-87.635190"], "heading": ["170.5"],
                                 "pitch": ["0"], "fov": ["90"]})
        self.assertEqual(views["film"]["label"], "电影方向")
        self.assertEqual(views["film"]["pitch"], 4)
        self.assertGreater(views["wide"]["hfov"], 100)
        self.assertEqual(parse_qs(urlparse(views["wide"]["url"]).query)["fov"], ["100"])
        self.best.update(date="", heading=360)
        result = around.plan(self.pose, self.gate)
        self.assertEqual(result["views"][0]["heading"], 0)
        self.assertIsNone(result["date"])  # Never borrow another panorama's date.
        self.pose["captures"]["history"] = [{"id": "old-cap_1", "date": "200803"}]
        self.assertEqual(around.plan(self.pose, self.gate)["date"], "2008-03")

    def test_baidu_semantic_pose_and_hybrid_gate(self):
        self.gate["verdict"] = "hybrid"
        self.pose["engine"] = "baidu"
        self.best.update(date="20201126", inliers=4, semantic_locked=True)
        result = around.plan(self.pose, self.gate)
        self.assertEqual(result["date"], "2020-11-26")
        self.assertEqual(result["pano_id"], self.best["pano_id"])
        self.assertEqual(len(result["views"]), 5)
        self.assertNotIn("url", json.dumps(result))

    def test_fail_closed(self):
        for change in ({"access": "restricted"}, {"access": "private"}, {"access": "unknown"},
                       {"visitable_status": "no"}, {"visitable": False}, {"verdict": "studio-set"},
                       {"verdict": "unknown"}, {"verdict": "vfx"},
                       {"evidence": {"geometry": {"state": "weak", "inliers": 32}}},
                       {"evidence": {"geometry": {"state": "disagrees"}}}):
            with self.subTest(change=change):
                self.assertEqual(around.plan(self.pose, {**self.gate, **change})["status"], "skipped")
        for change in ({"north_calibrated": False}, {"north_calibrated": None}, {"inliers": 14},
                       {"inliers": 0, "semantic_locked": "false"}, {"heading": None}, {"lon": 181},
                       {"confidence_basis": "unconfirmed"}, {"pitch": float("nan")}, {"hfov": 0}, {"pano_id": "../x"}):
            with self.subTest(change=change):
                result = around.plan({**self.pose, "best": {**self.best, **change}}, self.gate)
                self.assertEqual(result["status"], "skipped")
                self.assertNotIn("old-cap", json.dumps(result))
        site = {**self.pose, "source_kind": "site", "verified": True, "lat": 35, "lon": 139}
        self.assertEqual(card.follow_up(_vendor.normalize_pose(site), self.gate, "en")["actions"], [])
        for pose in ({}, site, {"source_kind": "site"}, {"camera_ll": [40, 20]}):
            self.assertEqual(around.plan(pose, self.gate)["status"], "skipped")

    def test_only_a_public_calibrated_panorama_gets_one_question(self):
        active = _vendor.normalize_pose(self.pose)
        for lang, question in (("zh", "想原地转 180°，看看摄影机背后吗？"),
                               ("en", "Want to turn 180° and see what’s behind the camera?")):
            with patch.object(around, "render_sheet", side_effect=AssertionError("premature fetch")):
                reply = card.follow_up(active, self.gate, lang)
            self.assertEqual(reply["actions"], ["around"])
            self.assertEqual(reply["question"], question)
            self.assertEqual(len(reply["panorama"]["views"]), 5)
        for raw in (None, {"source_kind": "site", "verified": True, "lat": 20, "lon": 100},
                    {"camera_ll": [20, 100], "points": 7, "rms_px": 5, "dof": 3},
                    {**self.pose, "best": {**self.best, "north_calibrated": False}},
                    {**self.pose, "best": {**self.best, "inliers": 14}}):
            self.assertEqual(card.follow_up(_vendor.normalize_pose(raw), self.gate, "zh"), {"actions": []})
        for gate in (None, {**self.gate, "access": "restricted"}, {**self.gate, "access": "unknown"},
                     {**self.gate, "verdict": "vfx"}, {**self.gate, "verdict": "studio-set"}):
            self.assertEqual(card.follow_up(active, gate, "en"), {"actions": []})

    def test_public_card_then_restricted_card_clears_invitation_and_qr(self):
        with tempfile.TemporaryDirectory() as td, patch.object(card, "satellite", return_value=(None, "")), \
                patch.object(card, "render_qr", return_value=None) as qr:
            pose, gate, manifest, png = (Path(td) / n for n in ("pose.json", "gate.json", "explore.json", "card.png"))
            pose.write_text(json.dumps(self.pose), encoding="utf-8")
            gate.write_text(json.dumps(self.gate), encoding="utf-8")
            args = ["card.py", "--pose", str(pose), "--setgate", str(gate), "--out", str(png),
                    "--title", "海街日记", "--explore-out", str(manifest)]
            with patch.object(sys, "argv", args):
                card.main()
                self.assertTrue(png.read_bytes().startswith(b"\x89PNG"))
                self.assertEqual(json.loads(manifest.read_text(encoding="utf-8"))["actions"], ["around"])
                qr.assert_called_once()
                qr.reset_mock()
                gate.write_text(json.dumps({**self.gate, "access": "restricted"}), encoding="utf-8")
                card.main()
                self.assertEqual(json.loads(manifest.read_text(encoding="utf-8")), {"actions": []})
                qr.assert_not_called()

    def test_card_missing_gate_and_failed_rerun(self):
        with tempfile.TemporaryDirectory() as td, patch.object(card, "satellite", return_value=(None, "")), \
                patch.object(card, "render_qr", return_value=None) as qr:
            pose, gate, manifest, png = (Path(td) / n for n in ("pose.json", "gate.json", "explore.json", "card.png"))
            pose.write_text(json.dumps(self.pose), encoding="utf-8")
            args = ["card.py", "--pose", str(pose), "--out", str(png), "--explore-out", str(manifest)]
            with patch.object(sys, "argv", args):
                card.main()
            qr.assert_called_once()  # Legacy no-gate invocation.
            qr.reset_mock()
            with patch.object(sys, "argv", args + ["--setgate", str(gate)]):
                card.main()
                qr.assert_not_called()
                self.assertEqual(json.loads(manifest.read_text(encoding="utf-8")), {"actions": []})
                manifest.write_text('{"actions":["around"]}', encoding="utf-8")
                gate.write_text("{", encoding="utf-8")
                with self.assertRaises(json.JSONDecodeError):
                    card.main()
                self.assertEqual(json.loads(manifest.read_text(encoding="utf-8")), {"actions": []})

    @unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "requires bash")
    def test_run_case_stops_after_failure_and_resets_actions(self):
        runner = _vendor.SKILL_DIR / "tools" / "run_case.sh"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # Stub the script commands so the shell flow is exercised entirely offline.
            uv = root / "uv"
            uv.write_text('#!/bin/sh\nname=${2##*/}\necho "$name"\n[ "$name" != "$FAIL_STEP" ]\n',
                          encoding="utf-8")
            uv.chmod(0o755)
            for step in ("reframe.py", "setgate.py", "card.py"):
                with self.subTest(step=step):
                    manifest, gate = root / "explore.json", root / "setgate.json"
                    manifest.write_text('{"actions":["around"]}', encoding="utf-8")
                    gate.write_text(json.dumps(self.gate), encoding="utf-8")
                    env = dict(os.environ, PATH=td + os.pathsep + os.environ["PATH"], FAIL_STEP=step)
                    run = subprocess.run(["bash", str(runner), td, "1,2", "2008"], env=env, capture_output=True,
                                         text=True, timeout=15)
                    self.assertNotEqual(run.returncode, 0)
                    self.assertEqual(run.stdout.strip().splitlines()[-1], step, run.stderr)
                    self.assertEqual(json.loads(manifest.read_text(encoding="utf-8")), {"actions": []})
                    self.assertNotEqual(json.loads(gate.read_text(encoding="utf-8")), self.gate)

    def test_prepare_once_and_reproject_five_angles(self):
        eq = np.random.default_rng(21).integers(0, 255, (256, 512, 3), dtype=np.uint8)
        for engine in ("gsv", "baidu"):
            with self.subTest(engine=engine), tempfile.TemporaryDirectory() as td:
                self.pose["engine"] = engine
                out = Path(td) / "镜头之外.jpg"
                if engine == "gsv":
                    hires = Path(td) / "old-cap_1_z4" / "pano.jpg"
                    hires.parent.mkdir()
                    Image.fromarray(eq).save(hires)
                fetch = "north_equirect" if engine == "gsv" else "baidu_north_equirect"
                response = (eq, {"usable": True}) if engine == "gsv" else (eq, {"usable": True, "pitch_offset": 1}, {})
                with patch.object(_vendor, "cache_dir", return_value=Path(td)), \
                        patch.object(reframe, fetch, return_value=response) as provider, \
                        patch.object(reframe, "project", wraps=reframe.project) as project:
                    around.render_sheet(self.pose, around.plan(self.pose, self.gate), out, "en", None)
                provider.assert_called_once()
                self.assertEqual(provider.call_args.args[0], "old-cap_1")
                self.assertEqual(provider.call_args.args[-3], 4 if engine == "gsv" else 3)
                self.assertEqual(project.call_count, 5)
                self.assertEqual(project.call_args_list[0].args[2], 5 if engine == "baidu" else 4)
                with Image.open(out) as im:
                    self.assertEqual(im.width, 1680)
                    im.verify()

    def test_historical_thumbnail_fallback(self):
        with tempfile.TemporaryDirectory() as td:
            def render(pid, heading, pitch, fov, w, h, proxy, cache):
                return Image.linear_gradient("L").resize((w, h)).convert("RGB")
            with patch.object(_vendor, "cache_dir", return_value=Path(td)), \
                    patch.object(reframe.GsvSource, "prepare", return_value=([], [])), \
                    patch.object(reframe.gsv, "render", side_effect=render) as thumb:
                around.render_sheet(self.pose, around.plan(self.pose, self.gate, "zh"), Path(td) / "图.png", "zh", None)
            self.assertEqual(thumb.call_count, 5)
            self.assertEqual({c.args[0] for c in thumb.call_args_list}, {"old-cap_1"})

    def test_cli_default_offline_missing_gate_and_sheet_failure(self):
        with tempfile.TemporaryDirectory() as td:
            pose, gate, out, sheet = (Path(td) / n for n in ("pose.json", "gate.json", "out.json", "out.jpg"))
            pose.write_text(json.dumps(self.pose), encoding="utf-8")
            args = ["around.py", "--pose", str(pose), "--setgate", str(gate), "--out", str(out)]
            with patch.object(around, "render_sheet", side_effect=RuntimeError("offline")) as render:
                with patch.object(sys, "argv", args + ["--sheet", str(sheet)]):
                    around.main()
                self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["status"], "skipped")
                self.assertNotIn("old-cap", out.read_text(encoding="utf-8"))
                gate.write_text(json.dumps(self.gate), encoding="utf-8")
                with patch.object(sys, "argv", args):
                    around.main()
                self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["status"], "ok")
                render.assert_not_called()
                with patch.object(sys, "argv", args + ["--sheet", str(sheet)]):
                    around.main()
                result = json.loads(out.read_text(encoding="utf-8"))
                self.assertEqual(result["sheet_error"], "offline")
                self.assertEqual(len(result["views"]), 5)
                self.assertNotIn("sheet", result)


if __name__ == "__main__":
    unittest.main()
