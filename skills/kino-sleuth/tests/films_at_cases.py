"""Offline tests for Wikidata P915 lookups and legacy films-at output."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import film  # noqa: E402


def binding(film="Q1", loc="Q2", coord="Point(2 48.001)", **fields):
    values = {"film": f"http://www.wikidata.org/entity/{film}", "loc": f"http://www.wikidata.org/entity/{loc}",
              "coord": coord, **fields}
    return {k: {"value": v} for k, v in values.items()}


class FilmsAtTests(unittest.TestCase):
    def test_nearest_pairs_and_legacy_films(self):
        rows = [binding(loc="Q3", coord="Point(2 48.006)", locLabel="Bridge", date="2001-02-12"),
                binding(coord="Point(2 48.002)", locLabel="Road", filmLabel="Film", date="2004-04-15"),
                binding(date="2001-02-12"), binding(film="Q4"), binding(coord="garbage"),
                binding(film="Q5", coord="Point(2 48.1)"), binding(film="Q6", coord="Point(nan 48)"), {"film": None}, None]
        with patch.object(film._vendor, "http_json", return_value={"results": {"bindings": rows}}) as get:
            result = film.films_at(48, 2, 1)
        query = unquote(get.call_args.args[0])
        self.assertLess(query.index("wikibase:around"), query.index("wdt:P915"))
        self.assertNotIn("wdt:P161", query)
        self.assertNotIn("wdt:P840", query)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["films"], [
            {"qid": "Q4", "title": "Q4", "year": None, "places": ["Q2"]},
            {"qid": "Q1", "title": "Film", "year": 2001, "places": ["Road", "Bridge"]}])
        first, second, third = result["candidates"]
        self.assertEqual([first["place_qid"], second["film_qid"], third["place_qid"]], ["Q2", "Q4", "Q3"])
        self.assertEqual((first["lat"], first["lon"]), (48.001, 2))
        self.assertAlmostEqual(first["distance_m"], 111.2, delta=0.5)
        self.assertEqual(first["source"], "https://www.wikidata.org/wiki/Q1#P915")
        self.assertFalse(first["verified"])

    def test_multilingual_credit_and_year_filters_before_limit(self):
        director = binding(role="director", personLabel="王導", personEn="Wang Dao")
        cast = binding(role="actor", personLabel="李明", personEn="Ming Li")
        rows = [binding(film="Q9", coord="Point(2 48)"), director, director, cast,
                binding(date="2001-04-12"), binding(date="2000-12-12")]
        with patch.object(film._vendor, "http_json", return_value={"results": {"bindings": rows}}) as get:
            result = film.films_at(48, 2, 1, director="wAnG", actor="李", year_from=2000, year_to=2000, limit=1)
            self.assertIn("wdt:P161", unquote(get.call_args.args[0]))
            self.assertEqual(result["candidates"][0]["directors"], ["Wang Dao"])
            self.assertEqual(result["candidates"][0]["actors"], ["李明"])
            self.assertEqual(film.films_at(48, 2, 1, actor="MING", director="王")["status"], "ok")
            film.films_at(48, 2, 1, with_actors=True)
            self.assertIn("wdt:P161", unquote(get.call_args.args[0]))
            for filters in ({"year_from": 2001}, {"year_to": 1999}, {"actor": "Other"}, {"director": "Other"}):
                self.assertEqual(film.films_at(48, 2, 1, **filters)["status"], "empty")

    def test_release_rows_survive_label_lookup_without_adding_film_to_credits(self):
        rows = [binding(role="director", personLabel="王家卫", personEn="Wong Kar-wai"),
                binding(personLabel="重庆森林", date="1995-03-22T00:00:00Z"),
                binding(personLabel="重庆森林", date="1994-07-14T00:00:00Z")]
        with patch.object(film._vendor, "http_json", return_value={"results": {"bindings": rows}}) as get:
            result = film.films_at(48, 2, 1, director="王家卫", year_from=1994, year_to=1994)
        self.assertIn("wdt:P577 ?date . BIND(?film AS ?person)", unquote(get.call_args.args[0]))
        item, = result["candidates"]
        self.assertEqual((item["year"], item["directors"], item["actors"]), (1994, ["王家卫"], []))

    def test_empty_and_failed_queries_are_distinct(self):
        with patch.object(film._vendor, "http_json", side_effect=[{"results": {"bindings": []}}, TimeoutError()]) as get:
            self.assertEqual(film.films_at(48, 2, 1)["status"], "empty")
            out = film.films_at(48, 2, 1, budget=2)
            self.assertEqual(get.call_args.kwargs["timeout"], 2)
            self.assertEqual(get.call_args.kwargs["retries"], 0)
            self.assertEqual((out["status"], out["films"], out["candidates"]), ("unavailable", [], []))

    def test_invalid_input_rejected_before_request(self):
        with patch.object(film._vendor, "http_json") as get:
            for args in ({"limit": 0}, {"limit": 501}, {"year_from": 2020, "year_to": 2019}, {"budget": 0}):
                with self.assertRaises(ValueError):
                    film.films_at(48, 2, 1, **args)
            for radius in (0, -1, float("nan"), float("inf")):
                with self.assertRaises(ValueError):
                    film.films_at(48, 2, radius)
            get.assert_not_called()

    def test_cli_negative_latitude(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "films.json"
            argv = ["film.py", "films-at", "--at", "-33,151", "--limit", "1", "--out", str(path)]
            rows = [binding(coord="Point(151 -33)"), binding(film="Q3", coord="Point(151 -33.001)")]
            with patch.object(sys, "argv", argv), patch.object(film._vendor, "http_json",
                                                               return_value={"results": {"bindings": rows}}):
                film.main()
            out = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(out["at"], [-33, 151])
            self.assertEqual(len(out["candidates"]), 1)
            self.assertEqual(len(out["films"]), 1)
