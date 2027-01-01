from tests import _offline  # noqa: F401
import datetime as dt
import re
import time
import unittest

import admin
import answerbox
import core
import pagekit
import toolcards

PREFS = {"theme": "neon", "safe": "strict", "region": "", "city": ""}


def text(h):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", h or "")).strip()


class PageFrame(unittest.TestCase):
    def test_title_is_escaped(self):
        h = pagekit.page("A <b> title", "<p>body</p>", PREFS)
        self.assertTrue(h.startswith("<!doctype html>"))
        self.assertIn("<title>A &lt;b&gt; title</title>", h)
        self.assertIn("<p>body</p>", h)

    def test_holiday_logo_only_in_season(self):
        self.assertIsNotNone(pagekit.seasonal_logo(dt.date(2026, 12, 15)))
        self.assertIsNone(pagekit.seasonal_logo(dt.date(2026, 7, 4)))
        self.assertIsNotNone(pagekit.seasonal_logo(dt.date(2027, 12, 1)))
        self.assertIsNone(pagekit.seasonal_logo(dt.date(2027, 1, 1)))       # the normal logo is back on Jan 1


class ToolCards(unittest.TestCase):
    def setUp(self):
        self.cfg = core.load_config()

    def test_calculator(self):
        self.assertTrue(text(toolcards.instant_answer("15% of 80", PREFS, {}, False, self.cfg, {})).startswith("12"))

    def test_converter(self):
        self.assertIn("8.04672", toolcards.instant_answer("5 miles to km", PREFS, {}, False, self.cfg, {}))

    def test_plain_search_gets_no_card(self):
        self.assertFalse(toolcards.instant_answer("history of the roman empire", PREFS, {}, False, self.cfg, {}))


class AnswerShape(unittest.TestCase):
    def test_measure_questions_need_a_number(self):
        self.assertTrue(answerbox.answer_shape_ok("how tall is mount everest", "Mount Everest is 8,849 m tall."))


class AdminSignIn(unittest.TestCase):
    def test_cookie_round_trip(self):
        set_cookie = admin.admin_cookie("pw")
        value = set_cookie.split(";")[0]
        self.assertTrue(admin.admin_token_ok("other=1; " + value, "pw"))
        self.assertFalse(admin.admin_token_ok(value, "different password"))
        self.assertFalse(admin.admin_token_ok("", "pw"))
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=Strict", set_cookie)

    def test_expired_cookie_refused(self):
        exp = int(time.time()) - 10
        self.assertFalse(admin.admin_token_ok(f"{admin.ADMIN_COOKIE}={exp}.{admin._admin_sig('pw', exp)}", "pw"))

    def test_wrong_password_limit(self):
        ip = "203.0.113.9"
        for _ in range(10):
            self.assertTrue(admin.admin_try_ok(ip))
            admin.admin_try_failed(ip)
        self.assertFalse(admin.admin_try_ok(ip))


if __name__ == "__main__":
    unittest.main()
