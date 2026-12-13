"""Offline coverage of geocoding budgets, fallbacks and original lookup defaults."""
from __future__ import annotations

import importlib.util
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

spec = importlib.util.spec_from_file_location("kino_site", Path(__file__).resolve().parents[1] / "scripts/site.py")
site = importlib.util.module_from_spec(spec)
spec.loader.exec_module(site)


class SiteBudgetTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        clock = patch.object(site, "time")
        self.addCleanup(clock.stop)
        self.clock = clock.start()
        self.clock.monotonic.side_effect = lambda: self.now
        last_call = patch.object(site, "_last_nom", 0)
        last_call.start()
        self.addCleanup(last_call.stop)

    def run_cli(self, *flags):
        argv = ["site.py", "resolve", "中環站", "--country", "hk", *flags]
        with patch.object(sys, "argv", argv), patch.object(sys, "stdout", new_callable=io.StringIO) as out:
            site.main()
        return out.getvalue()

    def test_slow_osm_leaves_time_for_direct_wikipedia(self):
        def get(url, **kwargs):
            if url.startswith(site.NOMINATIM):
                self.now = kwargs["deadline"]
                raise TimeoutError
            return {"query": {"pages": {"1": {"title": "中環站", "coordinates": [{"lat": 22.2816, "lon": 114.159}]}}}}

        with patch.object(site._vendor, "http_json", side_effect=get) as http:
            output = self.run_cli("--budget", "20")
        self.assertIn("22.281600,114.159000  [wiki-zh]", output)
        nom, direct = http.call_args_list
        self.assertEqual(nom.kwargs["deadline"], 110)
        self.assertIn("titles=中環站", unquote(direct.args[0]))
        self.assertEqual(direct.kwargs["deadline"], 115)
        self.assertEqual(direct.kwargs["retries"], 0)

    def test_direct_wikidata_fallback_and_search_share_deadline(self):
        def get(url, **kwargs):
            if "titles=" in url:
                return {"query": {"pages": {"1": {"title": "中環站", "pageprops": {"wikibase_item": "Q1"}}}}}
            self.now = kwargs["deadline"]
            raise TimeoutError

        with patch.object(site._vendor, "http_json", side_effect=get) as http:
            with self.assertRaisesRegex(SystemExit, "budget expired"):
                self.run_cli("--budget", "20")
        self.assertEqual([c.kwargs["deadline"] for c in http.call_args_list], [110, 115, 115, 120])
        self.assertIn("wikidata.org", http.call_args_list[2].args[0])
        self.assertIn("generator=search", http.call_args_list[3].args[0])
        self.assertEqual(self.now, 120)
        self.clock.sleep.assert_not_called()

    def test_budget_covers_mainland_provider_and_osm_spacing(self):
        def get(url, **kwargs):
            self.now = kwargs["deadline"]
            raise TimeoutError

        with patch.object(site._vendor, "http_json", side_effect=get) as http:
            with self.assertRaisesRegex(SystemExit, "budget expired"):
                self.run_cli("--country", "cn", "--budget", "6")
            self.assertEqual([c.kwargs["deadline"] for c in http.call_args_list], [102, 104, 106])
            self.assertIn("map.so.com", http.call_args.args[0])
            site._last_nom = self.now
            self.assertEqual(site.search_nominatim("Paris", deadline=self.now + 0.2), [])
            self.assertEqual(http.call_count, 3)
            self.clock.sleep.assert_not_called()

    def test_defaults_keep_retries_and_invalid_budget_rejected(self):
        with patch.object(site._vendor, "http_json", return_value={}) as http:
            site.search_wiki_coords("中環站", country="hk")
            self.assertIn("generator=search", http.call_args_list[0].args[0])
            self.assertIsNone(http.call_args.kwargs["deadline"])
            self.assertEqual(http.call_args.kwargs["retries"], 1)
            http.reset_mock()
            for invalid in ("0", "-1", "nan", "inf"):
                with self.assertRaisesRegex(SystemExit, "--budget"):
                    self.run_cli("--budget", invalid)
            http.assert_not_called()
