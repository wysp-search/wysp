from tests import _offline  # noqa: F401
import unittest

import core as C
import guard as G


class Basics(unittest.TestCase):
    def test_escape(self):
        self.assertEqual(C.e('<a href="x">&'), "&lt;a href=&quot;x&quot;&gt;&amp;")
        self.assertEqual(C.e(5), "5")

    def test_strip_tags(self):
        self.assertEqual(C.strip_tags("<b>Hi</b> &amp; bye"), "Hi & bye")

    def test_default_config_loads(self):
        cfg = C.load_config()
        for k in ("sources", "blocked_keywords", "protected_terms", "safe_search_locked"):
            self.assertIn(k, cfg)

    def test_caps_fall_back_to_defaults(self):
        self.assertEqual(C.cap_for({}, "monthly_caps", "brave"), C.cap_for({"monthly_caps": {}}, "monthly_caps", "brave"))
        self.assertEqual(C.cap_for({"monthly_caps": {"brave": 7}}, "monthly_caps", "brave"), 7)


class Blocking(unittest.TestCase):
    def test_host_blocked_includes_subdomains(self):
        self.assertTrue(C.host_blocked("https://sub.bad.com/x", {"bad.com"}))
        self.assertFalse(C.host_blocked("https://notbad.com/x", {"bad.com"}))

    def test_blocked_word_and_protected_phrases(self):
        self.assertEqual(C.blocked_word("free casino games", ["casino"], []), "casino")
        self.assertIsNone(C.blocked_word("breast cancer facts", ["breast"], ["breast cancer"]))
        self.assertIsNone(C.blocked_word("casinos", ["casino"], []))       # whole words only


class Guard(unittest.TestCase):
    def test_visitor_id_is_stable_and_private(self):
        a = G.visitor_id("1.2.3.4")
        self.assertEqual(a, G.visitor_id("1.2.3.4"))
        self.assertNotEqual(a, G.visitor_id("5.6.7.8"))
        self.assertNotIn("1.2.3.4", a)

    def test_form_token(self):
        vid = G.visitor_id("1.2.3.4")
        tok = G.form_token(vid)
        self.assertTrue(G.token_ok(vid, tok))
        self.assertFalse(G.token_ok(vid, "bad"))
        self.assertFalse(G.token_ok(G.visitor_id("5.6.7.8"), tok))

    def test_searches_per_minute(self):
        vid = "unit-test-visitor"
        self.assertEqual([G.too_many_searches(vid, per_minute=3) for _ in range(4)], [False, False, False, True])


class MediaQuery(unittest.TestCase):
    def test_result_words_left_out_of_picture_searches(self):
        import results
        self.assertEqual(results.media_query("wwe results"), "wwe")
        self.assertEqual(results.media_query("nba scores tonight"), "nba")
        self.assertEqual(results.media_query("golden retriever puppy"), "golden retriever puppy")
        self.assertEqual(results.media_query("results"), "results")      # nothing else left: keep the search



if __name__ == "__main__":
    unittest.main()
