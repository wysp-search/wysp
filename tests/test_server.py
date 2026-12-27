"""The whole server, started on a spare port with the network off: pages answer and nothing crashes."""
from tests import _offline  # noqa: F401
import threading
import unittest
from unittest import mock
import urllib.error
import urllib.request
import urllib.robotparser
from http.server import ThreadingHTTPServer

import server


class Smoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        cls.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def get(self, path):
        try:
            with self.opener.open(f"http://127.0.0.1:{self.port}{path}", timeout=20) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as ex:
            return ex.code, ex.read().decode()

    def test_pages(self):
        for path in ("/", "/about", "/privacy", "/contact", "/offline", "/sw.js", "/robots.txt",
                     "/search?q=15%25+of+80", "/search?q=world+clock"):
            with self.subTest(path=path):
                status, body = self.get(path)
                self.assertEqual(status, 200)
                self.assertTrue(body)

    def head(self, path):
        with self.opener.open(f"http://127.0.0.1:{self.port}{path}", timeout=20) as r:
            return r.headers.get("X-Robots-Tag"), r.read().decode()

    def test_only_info_pages_indexed(self):
        for path in ("/", "/about", "/students", "/today"):
            with self.subTest(path=path):
                tag, body = self.head(path)
                self.assertIsNone(tag)
                self.assertNotIn('name="robots"', body)
                self.assertIn('rel="canonical" href="https://askwysp.org' + path + '"', body)
        for path in ("/search?q=frogs", "/?fact=2", "/settings", "/about?x=1"):
            with self.subTest(path=path):
                tag, body = self.head(path)
                self.assertEqual(tag, "noindex")
                self.assertIn('<meta name="robots" content="noindex">', body)
        robots = self.get("/robots.txt")[1]
        self.assertIn("Disallow: /search", robots)
        self.assertIn("Sitemap: https://askwysp.org/sitemap.xml", robots)
        status, xml = self.get("/sitemap.xml")
        self.assertEqual(status, 200)
        self.assertIn("<loc>https://askwysp.org/for-schools</loc>", xml)
        self.assertNotIn("/search", xml)
        for path in ("/robots.txt", "/sitemap.xml"):
            self.assertIsNone(self.head(path)[0])

    def test_listing_wording(self):
        import html
        import pagekit
        for path, (title, desc) in pagekit.LISTING.items():
            with self.subTest(path=path):
                self.assertIn(path, pagekit.INDEX_PAGES)
                self.assertLessEqual(len(title), 66)
                self.assertLessEqual(len(desc), 160)
                status, raw = self.get(path)
                body = html.unescape(raw)
                self.assertEqual(status, 200)
                self.assertEqual(raw.count("<title>"), 1)
                self.assertIn(f"<title>{title}</title>", body)
                self.assertIn(f'<meta name="description" content="{desc}">', body)
        # A search engine took a short page full of "No ..." lines for an empty results page
        page = self.get("/ad-free-search")[1].split("<main>")[1].split("</main>")[0]
        self.assertNotIn("<b>No ", page)
        for path in ("/ad-free-search", "/no-ai-search"):
            self.assertEqual(self.get(path)[1].count('role="search"'), 1)      # one search bar, at the top
        self.assertGreater(len(html.unescape(page).split()), 400)
        home = self.get("/")[1]
        self.assertIn('"@type": "WebSite", "name": "Wysp"', home)
        self.assertIn('<a href="/ad-free-search">No ads</a>', home)
        self.assertIn("<loc>https://askwysp.org/no-ai-search</loc>", self.get("/sitemap.xml")[1])
        rules = urllib.robotparser.RobotFileParser()
        rules.parse(self.get("/robots.txt")[1].splitlines())
        for path in pagekit.INDEX_PAGES:        # "Disallow: /search" also covers any address starting with /search
            self.assertTrue(rules.can_fetch("Googlebot", "https://askwysp.org" + path), path)
        self.assertFalse(rules.can_fetch("Googlebot", "https://askwysp.org/search?q=frogs"))
        self.assertIn("frogs", self.get("/search?q=frogs")[1].split("</title>")[0])

    def test_school_addresses_keep_their_wording(self):
        def school_get(path):
            req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", headers={"Host": "k5.askwysp.org"})
            try:
                with self.opener.open(req, timeout=20) as r:
                    return r.status, r.read().decode()
            except urllib.error.HTTPError as ex:
                return ex.code, ex.read().decode()
        with mock.patch.object(server, "BAND_HOSTS", {"k5.askwysp.org": "k5"}):
            home = school_get("/")[1]
            self.assertNotIn("/ad-free-search", home + school_get("/about")[1])
            self.assertNotIn("ld+json", home)
            self.assertIn("Search for school", home.split("</title>")[0])
            self.assertIn("favicon.svg", home)
            self.assertEqual(school_get("/ad-free-search")[0], 404)

    def test_icon(self):
        body = self.get("/about")[1]
        for name in ("icon-neon-192.png", "icon-neon-48.png", "icon-neon.svg", "icon-neon-180.png"):
            self.assertIn(f'href="/static/{name}"', body)       # no ?v=: search engines want a steady address
            self.assertIn(f'href="/static/{name}"', self.get("/")[1])
        for path in ("/favicon.ico", "/static/icon-neon-192.png"):
            with self.opener.open(f"http://127.0.0.1:{self.port}{path}", timeout=20) as r:
                self.assertEqual(r.status, 200)
                self.assertTrue(r.headers["Content-Type"].startswith("image/"))
                self.assertIsNone(r.headers.get("X-Robots-Tag"))

    def test_another_fact_not_followed(self):
        body = self.get("/")[1]
        self.assertIn('<a rel="nofollow" href="/?fact=', body)
        self.assertNotIn('<a href="/?fact=', body)
        self.assertNotIn("fact", self.get("/robots.txt")[1])     # Google must be able to see their noindex

    def test_unknown_page_and_admin(self):
        self.assertEqual(self.get("/no-such-page")[0], 404)
        self.assertIn(self.get("/admin")[0], (200, 401))

    def test_searchtests_names_reachable(self):
        # searchtests.py runs inside the server and reaches these through it
        for name in ("blended_search", "instant_answer", "quoted_answer", "how_answer", "extra_cards", "follow_quote",
                     "fetch_word", "word_def_ok", "places_panel", "panel_for", "wiki_title_fits", "name_only",
                     "spelling_doubt", "media_search", "extra_tab_html", "teacher_html", "local_query", "_req", "_quiet"):
            self.assertTrue(hasattr(server, name), name)


if __name__ == "__main__":
    unittest.main()
