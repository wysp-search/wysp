from tests import _offline  # noqa: F401
import datetime as dt
import json
import os
import tempfile
import time
import unittest
from pathlib import Path

import core as C
import linkcheck
import learnindex
import media
import opensources


class PaidPacing(unittest.TestCase):
    cfg = {"daily_caps": {"mojeek": 120}, "monthly_caps": {"mojeek": 2000}}

    def test_share_of_what_is_left(self):
        # 866 used before today, 18 days left -> 1134 / 18 = 63 a day
        today = dt.date(2026, 12, 14)
        usage = {"2026-12": {"mojeek": 867}, "2026-12-14": {"mojeek": 1}}
        self.assertEqual(C.paced_cap(self.cfg, "mojeek", usage, today), 63)

    def test_never_above_daily_cap(self):
        usage = {}
        self.assertEqual(C.paced_cap(self.cfg, "mojeek", usage, dt.date(2026, 12, 31)), 120)
        self.assertEqual(C.paced_cap(self.cfg, "mojeek", usage, dt.date(2026, 12, 1)), 65)

    def test_month_used_up(self):
        usage = {"2026-12": {"mojeek": 2000}}
        self.assertEqual(C.paced_cap(self.cfg, "mojeek", usage, dt.date(2026, 12, 20)), 0)

    def test_no_monthly_cap_keeps_daily(self):
        self.assertEqual(C.paced_cap({"daily_caps": {"youtube": 95}, "monthly_caps": {"youtube": 0}}, "youtube", {}, dt.date(2026, 12, 3)), 95)


class MarginaliaRest(unittest.TestCase):
    def test_busy_rest_grows_and_resets(self):
        import urllib.error
        from unittest import mock
        import opensources as O
        busy = urllib.error.HTTPError("u", 503, "busy", {}, None)
        O._marg_pause[0], O._marg_busy[0] = 0.0, 0
        with mock.patch.object(O, "_json", side_effect=busy):
            with self.assertRaises(urllib.error.HTTPError):
                O.web_marginalia("tomatoes", 1, 10, "strict", "", "ua")
            self.assertAlmostEqual(O.marginalia_resting(), 60, delta=2)
            with self.assertRaises(O.Resting):
                O.web_marginalia("tomatoes", 1, 10, "strict", "", "ua")
            O._marg_pause[0] = 0.0
            with self.assertRaises(urllib.error.HTTPError):
                O.web_marginalia("tomatoes", 1, 10, "strict", "", "ua")
            self.assertAlmostEqual(O.marginalia_resting(), 120, delta=2)
        O._marg_pause[0] = 0.0
        with mock.patch.object(O, "_json", return_value={"results": [{"url": "https://a.example/", "title": "A"}]}):
            self.assertEqual(len(O.web_marginalia("tomatoes", 1, 10, "strict", "", "ua")), 1)
        self.assertEqual(O._marg_busy[0], 0)


class Rests(unittest.TestCase):
    def test_gdelt_pause_grows_to_six_hours(self):
        self.assertEqual(opensources.gdelt_pause(1), 300)
        self.assertEqual(opensources.gdelt_pause(2), 600)
        self.assertEqual(opensources.gdelt_pause(20), 6 * 3600)

    def test_loc_daily_after_fourth_refusal(self):
        self.assertEqual([media._loc_minutes(n) for n in (1, 2, 3, 4, 9)], [65, 130, 260, 1440, 1440])

    def test_loc_blocked_text(self):
        with tempfile.TemporaryDirectory() as d:
            old = (media.LOC_STATE, media._loc_strikes[0], media._loc_pause[0], media._loc_why[0])
            media.LOC_STATE = Path(d) / "loc.json"
            try:
                media._loc_strikes[0] = 3
                media._loc_rest("HTTP 403")
                self.assertTrue(media.loc_status().startswith("blocked (HTTP 403)"))
                self.assertEqual(json.loads(media.LOC_STATE.read_text())["strikes"], 4)
            finally:
                media.LOC_STATE, media._loc_strikes[0], media._loc_pause[0], media._loc_why[0] = old


class LinkCheck(unittest.TestCase):
    def test_old_refusals_and_replaced_addresses_hidden(self):
        with tempfile.TemporaryDirectory() as d:
            rows = {"https://a.org/": {"where": ["seeds"], "status": "down", "code": 405, "final": "", "fails": 2, "t": 0},
                    "https://b.org/": {"where": ["seeds"], "status": "gone", "code": 404, "final": "", "fails": 2, "t": 0},
                    "https://c.org/": {"where": ["seeds"], "status": "down", "code": "URLError", "final": "", "fails": 2, "t": 0}}
            (Path(d) / linkcheck.STATE_NAME).write_text(json.dumps({"rows": rows}))
            bad, _ = linkcheck.problems(d, current={"https://a.org/", "https://c.org/"})
            self.assertEqual([u for u, _ in bad], ["https://c.org/"])


class CrawlRest(unittest.TestCase):
    def test_rest_doubles_and_clears(self):
        with tempfile.TemporaryDirectory() as d:
            old = learnindex.RESTING_PATH
            learnindex.RESTING_PATH = Path(d) / "r.json"
            try:
                now = time.time()
                r1 = learnindex.rest_site("bio.libretexts.org", 405, now)
                self.assertAlmostEqual(r1["until"] - now, 14 * 86400, delta=1)
                r2 = learnindex.rest_site("bio.libretexts.org", 405, now)
                self.assertAlmostEqual(r2["until"] - now, 28 * 86400, delta=1)
                learnindex.site_answered("bio.libretexts.org")
                self.assertEqual(learnindex.read_resting(), {})
            finally:
                learnindex.RESTING_PATH = old

    def test_weak_spots_ignore_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            old = learnindex.TESTS_REPORT
            learnindex.TESTS_REPORT = Path(d) / "rep.json"
            try:
                learnindex.TESTS_REPORT.write_text(json.dumps({"rows": [
                    {"q": "a", "cat": "recipes", "ok": False, "skipped": True},
                    {"q": "b", "cat": "recipes", "ok": True}]}))
                self.assertEqual(learnindex.weak_spots(), [])
            finally:
                learnindex.TESTS_REPORT = old



class HotCold(unittest.TestCase):
    def test_unit_letter_ends_sentence(self):
        import answers as A
        self.assertEqual(len(A.sentences("It has a temperature of about 4,100 K. The visible surface is hotter than that.")), 2)
        self.assertEqual(len(A.sentences("It was written by J. K. Rowling in 1997 for young readers.")), 1)

    def test_how_hot_skips_coolest_layer(self):
        import answers as A
        qa = A.question("how hot is the sun")
        text = ("The coolest layer of the Sun is a temperature minimum region extending to about 500 km above the photosphere, "
                "and has a temperature of about 4,100 K. The visible surface of the Sun, the photosphere, has a temperature of about 5,772 K (5,499 °C).")
        self.assertIn("5,772", A.best_sentence(qa, text, "Sun")[0])


if __name__ == "__main__":
    unittest.main()
