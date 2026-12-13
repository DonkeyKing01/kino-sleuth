"""Offline user journeys from a check-in card or a public landmark."""
import json
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import _vendor
import card
import nearby


PUBLIC = dict(verdict="location", access="public", visitable=True, visitable_status="yes")
STATION = dict(engine="gsv", best=dict(lat=35.309177, lon=139.528906, heading=280.9, pitch=4.2,
                                     hfov=48.8, pano_id="sample", north_calibrated=True, inliers=24))
CENTRAL = ["--at", "22.2816,114.159"]


def run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["nearby.py", *map(str, args)])
    nearby.main()


def case(tmp_path):
    for key, data in {"align": STATION, "gate": PUBLIC,
                      "film": {"best": {"qid": "Q19806501", "title": "Our Little Sister", "year": 2015}}}.items():
        nearby.write(tmp_path / f"{key}.json", data)
    return ["--pose", tmp_path / "align.json", "--setgate", tmp_path / "gate.json"]


def test_post_card_options_are_offline_and_conditional():
    pose = _vendor.normalize_pose(STATION)
    reply = card.follow_up(pose, PUBLIC, "zh")
    assert reply["actions"] == ["around", "nearby"] and reply["question"].count("？") == 1
    assert len(reply["panorama"]["views"]) == 5
    for raw in (dict(source_kind="site", verified=True, lat=20, lon=100),
                dict(camera_ll=[20, 100], points=7, rms_px=5, dof=3)):
        assert card.follow_up(_vendor.normalize_pose(raw), PUBLIC, "en")["actions"] == ["nearby"]
    for gate in (None, {**PUBLIC, "access": "restricted"}, {**PUBLIC, "verdict": "vfx"},
                 {**PUBLIC, "access": "unknown"}, {**PUBLIC, "verdict": "studio-set"}):
        assert card.follow_up(pose, gate, "zh") == {"actions": []}
    assert card.follow_up(None, PUBLIC, "zh") == {"actions": []}


def test_card_writes_manifest_after_image(tmp_path, monkeypatch):
    pose = case(tmp_path)
    manifest, png = tmp_path / "explore.json", tmp_path / "card.png"
    monkeypatch.setattr(card, "satellite", lambda *a, **kw: (None, ""))
    monkeypatch.setattr(sys, "argv", ["card.py", *map(str, pose), "--title", "海街日记",
                                      "--explore-out", str(manifest), "--out", str(png)])
    card.main()
    assert png.read_bytes().startswith(b"\x89PNG")
    assert nearby.read(manifest)["actions"] == ["around", "nearby"]
    nearby.write(tmp_path / "gate.json", {**PUBLIC, "access": "restricted"})
    qr = Mock(side_effect=AssertionError("restricted QR"))
    monkeypatch.setattr(card, "render_qr", qr)
    card.main()
    assert nearby.read(manifest) == {"actions": []} and not qr.called


def test_walk_from_central_with_filter_and_time_budget(tmp_path, monkeypatch):
    out, svg = tmp_path / "result.json", tmp_path / "电影.svg"
    monkeypatch.setattr(nearby.film, "films_at", Mock(side_effect=AssertionError("offline")))
    run(monkeypatch, "search", *CENTRAL, "--director", "王家卫", "--lang", "zh", "--offline",
        "--minutes", 60, "--start", "2026-12-13T15:00+08:00", "--map", svg, "--out", out)
    route = nearby.read(out)["route"]
    assert [s["place"] for s in route["stops"]] == ["兰桂坊街区", "中环至半山自动扶梯", "嘉咸街市集"]
    assert (route["total_distance_m"], route["total_min"]) == (967, 44)
    assert route["stops"][0]["arrival_time"].endswith("15:05+08:00")
    assert "重庆森林" in svg.read_text(encoding="utf-8")
    run(monkeypatch, "search", *CENTRAL, "--actor", "Faye Wong", "--year-to", 1999, "--minutes", 30,
        "--offline", "--out", out)
    assert len(nearby.read(out)["route"]["stops"]) == 2
    run(monkeypatch, "search", *CENTRAL, "--year-from", 2000, "--offline", "--out", out)
    assert [v["title"] for v in nearby.read(out)["verified"]] == ["The Dark Knight"]


def test_sparse_leads_never_become_stops(tmp_path, monkeypatch):
    out, svg = tmp_path / "result.json", tmp_path / "walk.svg"
    lead = dict(film_qid="Q999", title="A", place="Town", lat=1, lon=2, verified=False, distance_m=0)
    query = Mock(return_value={"status": "ok", "note": "P915", "candidates": [lead]})
    monkeypatch.setattr(nearby.film, "films_at", query)
    run(monkeypatch, "search", "--at", "1,2", "--minutes", 60, "--map", svg, "--out", out)
    data = nearby.read(out)
    assert data["candidates"] == [lead] and not data["verified"]
    assert not svg.exists() and "map" not in data and not data["route"]["stops"]
    for status in ("unavailable", "empty"):
        query.return_value = {"status": status, "note": status, "candidates": []}
        run(monkeypatch, "search", *CENTRAL, "--minutes", 60, "--out", out)
        data = nearby.read(out)
        assert data["wikidata_status"] == status and len(data["route"]["stops"]) == 3
        assert len(data["route"]["stops"][1]["also_here"]) == 1


def test_save_and_return_to_case(tmp_path, monkeypatch):
    pose = case(tmp_path)
    lib, out = tmp_path / "我的地图", tmp_path / "here.json"
    for _ in range(2):
        run(monkeypatch, "save", *pose, "--film", tmp_path / "film.json", "--place", "极乐寺站",
            "--source", "roof, sign and railing", "--library", lib, "--sun-rel", 10)
    assert len(list(lib.glob("*.kino.json"))) == 1
    run(monkeypatch, "search", *pose, "--library", lib, "--offline", "--minutes", 20, "--out", out)
    data = nearby.read(out)
    assert len(data["verified"]) == 1 and data["verified"][0]["precision_level"] == "camera"
    assert data["route"]["total_min"] == 10
    run(monkeypatch, "search", *pose, "--library", lib, "--exclude-film", "Q19806501", "--offline", "--out", out)
    assert nearby.read(out)["verified"] == []


def test_restricted_pose_never_reaches_lookup_or_library(tmp_path, monkeypatch):
    pose = case(tmp_path)
    nearby.write(tmp_path / "gate.json", {**PUBLIC, "access": "private"})
    query = Mock(side_effect=AssertionError("private origin"))
    monkeypatch.setattr(nearby.film, "films_at", query)
    with pytest.raises(SystemExit):
        run(monkeypatch, "search", *pose, "--out", tmp_path / "out.json")
    with pytest.raises(SystemExit):
        run(monkeypatch, "save", *pose, "--film", tmp_path / "film.json", "--place", "Example",
            "--source", "test", "--library", tmp_path)
    assert not query.called and not list(tmp_path.glob("*.kino.json"))


@pytest.mark.parametrize("bad", [["--radius", "-1"], ["--radius", "nan"], ["--limit", "0"], ["--limit", "501"],
                                 ["--minutes", "0"], ["--year-from", 2010, "--year-to", 1999],
                                 ["--minutes", 30, "--start", "2026-12-13T15:00"]])
def test_invalid_parameters(tmp_path, monkeypatch, bad):
    with pytest.raises(SystemExit):
        run(monkeypatch, "search", *CENTRAL, *bad, "--offline", "--out", tmp_path / "result.json")


def test_online_limit_applies_after_exclusion_and_local_dedup(tmp_path, monkeypatch):
    out = tmp_path / "result.json"
    leads = [dict(film_qid=qid, title=qid, place="Example", lat=22.280861, lon=114.155706,
                  verified=False, distance_m=349) for qid in ("Q9", "Q766263", "Q10", "Q11")]

    def lookup(*args, limit, **kwargs):
        assert 1 <= limit <= 500
        return {"status": "ok", "note": "P915", "candidates": leads[:limit]}

    monkeypatch.setattr(nearby.film, "films_at", lookup)
    run(monkeypatch, "search", *CENTRAL, "--exclude-film", "Q9", "--limit", 1, "--out", out)
    data = nearby.read(out)
    assert len(data["verified"]) == 1
    assert data["candidates"] == [leads[2]]


def test_local_camera_inherits_film_credits_before_filtering(tmp_path, monkeypatch):
    pose = case(tmp_path)
    lib, out = tmp_path / "trip", tmp_path / "result.json"
    run(monkeypatch, "save", *pose, "--film", tmp_path / "film.json", "--place", "Station",
        "--source", "verified station entrance", "--library", lib, "--sun-rel", 10)
    run(monkeypatch, "search", *pose, "--library", lib, "--director", "是枝裕和", "--actor", "Haruka",
        "--offline", "--minutes", 20, "--out", out)
    data = nearby.read(out)
    camera, = data["verified"]
    assert camera["precision_level"] == "camera" and camera["sun_rel"] == 10
    assert "是枝裕和" in camera["directors"] and "Haruka Ayase" in camera["actors"]
    assert data["route"]["stops"][0]["heading"] == STATION["best"]["heading"]
    nearby.write(lib / "private.kino.json", {**camera, "access": "private", "actors": ["Other"]})
    run(monkeypatch, "search", *pose, "--library", lib, "--actor", "Other", "--offline", "--out", out)
    assert nearby.read(out)["verified"] == []


@pytest.mark.parametrize("budget", ["0", "-1", "inf", "nan"])
def test_bad_online_budget_preserves_existing_map(tmp_path, monkeypatch, budget):
    query = Mock(side_effect=AssertionError("unexpected request"))
    monkeypatch.setattr(nearby.film, "films_at", query)
    out, svg = tmp_path / "result.json", tmp_path / "walk.svg"
    svg.write_text("original", encoding="utf-8")
    with pytest.raises(SystemExit):
        run(monkeypatch, "search", *CENTRAL, "--minutes", 60, "--map", svg, "--budget", budget, "--out", out)
    assert not query.called and not out.exists()
    assert svg.read_text(encoding="utf-8") == "original"
