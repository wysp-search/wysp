"""Jan 1, 2027: a crawler with a new address for every page must not reach the sources; people must."""
from tests import _offline  # noqa: F401
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
import re
from unittest import mock

import guard
import server


class Rule(unittest.TestCase):
    def setUp(self):
        guard._newcomers.clear()

    def test_link_follower_without_script_is_checked(self):
        self.assertTrue(guard.needs_check("", False, True))

    def test_people_are_not(self):
        for cookie in ("js=1", "prefs=neon-strict; tz=America/New_York", "ok=1"):
            self.assertFalse(guard.needs_check(cookie, False, True))
        self.assertFalse(guard.needs_check("", True, True))         # typed in a Wysp search box, scripts off

    def test_arrivals_share_a_budget(self):
        got = [guard.needs_check("", False, False) for _ in range(guard.NEWCOMERS_A_MINUTE + 5)]
        self.assertEqual(got.count(True), 5)
        self.assertFalse(guard.needs_check("js=1", False, False))


class Live(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = server.WyspServer(("127.0.0.1", 0), server.Handler)
        cls.base = f"http://127.0.0.1:{cls.httpd.server_address[1]}"
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def get(self, path, **h):
        req = urllib.request.Request(self.base + path, headers={k.replace("_", "-"): v for k, v in h.items()})
        try:
            with self.opener.open(req, timeout=20) as r:
                return r.status, r.read().decode(), r.headers
        except urllib.error.HTTPError as ex:
            return ex.code, ex.read().decode(), ex.headers

    def test_crawler_never_reaches_the_sources(self):
        with mock.patch.object(server, "media_search", side_effect=AssertionError("asked the sources")), \
                mock.patch.object(server, "blended_search", side_effect=AssertionError("asked the sources")):
            for tab in ("", "&t=images", "&t=books"):
                status, body, _ = self.get("/search?q=Afroaves" + tab, Sec_Fetch_Site="same-origin", X_Forwarded_For="203.0.113.7")
                self.assertEqual(status, 429)
                self.assertIn("One quick step", body)

    def test_button_opens_the_results_and_is_remembered(self):
        h = {"Sec_Fetch_Site": "same-origin", "X_Forwarded_For": "203.0.113.8"}
        body = self.get("/search?q=15%25+of+80&t=all", **h)[1]
        form = body[body.index("<h2>One quick step"):]
        form = form[form.index("<form"):form.index("</form>")]
        args = dict(re.findall(r'name="([^"]+)" value="([^"]*)"', form))
        self.assertEqual((args["q"], args["t"]), ("15% of 80", "all"))
        status, _, head = self.get("/search?" + urllib.parse.urlencode(args), **h)
        self.assertEqual(status, 200)
        self.assertTrue(any(c.startswith("ok=1") for c in head.get_all("Set-Cookie") or []))

    def test_scripts_and_schools_go_straight_in(self):
        h = {"Sec_Fetch_Site": "same-origin", "X_Forwarded_For": "203.0.113.9"}
        self.assertEqual(self.get("/search?q=2%2B2", Cookie="js=1", **h)[0], 200)
        with mock.patch.dict(server.BAND_HOSTS, {"k5.askwysp.org": "k5"}):
            self.assertEqual(self.get("/search?q=2%2B2", Host="k5.askwysp.org", **h)[0], 200)
