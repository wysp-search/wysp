from tests import _offline  # noqa: F401  (must come first)
import unittest

import blend
import ranking as R


class TopicWords(unittest.TestCase):
    def test_drops_little_words_and_numbers(self):
        self.assertEqual(R.topic_words("How tall is Mount Everest?"), ["tall", "mount", "everest"])
        self.assertEqual(R.topic_words("the 1950s and 2024"), ["1950s"])

    def test_empty(self):
        self.assertEqual(R.topic_words(""), [])
        self.assertEqual(R.topic_words("what is the"), [])


class Stemmer(unittest.TestCase):
    def test_folds_endings(self):
        for a, b in [("folding", "fold"), ("folded", "fold"), ("folds", "fold"), ("berries", "berri"),
                     ("berry", "berri"), ("stopping", "stop"), ("running", "run")]:
            self.assertEqual(R.stem(a), b, a)

    def test_leaves_exceptions_alone(self):
        for w in ("news", "series", "species", "gas", "bus", "class"):
            self.assertEqual(R.stem(w), R.stem(w).lower())
        self.assertEqual(R.stem("news"), "news")
        self.assertEqual(R.stem("cat"), "cat")   # three letters or fewer: untouched


class MatchStrength(unittest.TestCase):
    def test_share_of_words_found(self):
        self.assertEqual(R.match_strength(["mount", "everest"], "Mount Everest - Wikipedia"), 1.0)
        self.assertEqual(R.match_strength(["mount", "everest"], "K2", "everest"), 0.5)
        self.assertEqual(R.match_strength(["frog"], "Bananas"), 0)

    def test_word_forms_count(self):
        self.assertEqual(R.match_strength(["mice"], "The house mouse"), 1.0)     # hand-written irregular form
        self.assertEqual(R.match_strength(["folding"], "How to fold a shirt"), 1.0)

    def test_relevant(self):
        self.assertTrue(R.relevant(["frogs", "toads"], "Frogs and toads"))
        self.assertFalse(R.relevant(["frogs", "toads"], "Banana bread"))


class Boosts(unittest.TestCase):
    def test_phrase_in_order_scores_higher(self):
        self.assertGreater(R.phrase_boost(["full", "moon"], "Full moon tonight", ""),
                           R.phrase_boost(["full", "moon"], "Moon is full", ""))

    def test_newsy_and_freshness(self):
        self.assertTrue(R.is_newsy("latest news on mars"))
        self.assertFalse(R.is_newsy("mars"))
        self.assertGreater(R.freshness(0), R.freshness(30))
        self.assertGreater(R.freshness(30), R.freshness(400))

    def test_quality_trusted_demoted_spammy(self):
        self.assertGreater(R.quality("https://www.nasa.gov/x", "Moon"), 1)
        self.assertLess(R.quality("https://www.pinterest.com/x", "Moon"), 1)
        self.assertLess(R.quality("https://foo.com/x", "Top 10 best moons of 2024"), 1)
        self.assertEqual(R.quality("https://foo.com/x", "Moon"), 1.0)


class SitesAndDuplicates(unittest.TestCase):
    def test_site_key(self):
        self.assertEqual(R.site_key("https://en.m.wikipedia.org/wiki/X"), "wikipedia.org")
        self.assertEqual(R.site_key("https://www.bbc.co.uk/news"), "bbc.co.uk")

    def _rows(self, host, n):
        return [{"url": f"https://{host}/{i}", "title": "t", "snippet": "", "sources": ["x"]} for i in range(n)]

    def test_two_per_site_on_first_page(self):
        rows = self._rows("a.com", 5) + self._rows("b.com", 5) + self._rows("c.com", 5)
        out = R.site_variety(rows, 6, "moon", blend.parse_ops("moon"))
        self.assertEqual(len(out), 15)
        first = [r["url"].split("/")[2] for r in out[:6]]
        self.assertEqual(first, ["a.com", "a.com", "b.com", "b.com", "c.com", "c.com"])

    def test_site_search_is_exempt(self):
        rows = self._rows("a.com", 5) + self._rows("b.com", 5)
        self.assertEqual(R.site_variety(rows, 4, "moon", blend.parse_ops("site:a.com moon")), rows)
        rows = self._rows("nasa.gov", 5) + self._rows("b.com", 5)
        self.assertEqual(R.site_variety(rows, 4, "nasa moon", blend.parse_ops("nasa moon"))[:4], rows[:4])

    def test_short_list_drops_third_from_one_site(self):
        # "why is the sky blue" showed NASA Space Place three times in a row on a short first page
        rows = self._rows("a.com", 2) + self._rows("spaceplace.nasa.gov", 3) + self._rows("b.com", 2)
        out = R.site_variety(rows, 13, "why is the sky blue", blend.parse_ops("why is the sky blue"))
        self.assertEqual(sum("nasa" in r["url"] for r in out), 2)
        self.assertEqual(len(out), 6)

    def test_renamed_team_is_weak_for_question(self):
        import websources as W
        snip = "Founded in 2006 as Jersey Sky Blue, the team was known as Sky Blue FC from 2008 until 2020"
        self.assertTrue(W.wiki_weak("why is the sky blue", "https://en.wikipedia.org/wiki/Gotham_FC", snippet=snip))
        self.assertFalse(W.media_clash("why is the sky blue", "Rayleigh scattering", "scattering of light by small particles"))
        self.assertFalse(W.media_clash("who won the 2020 world series", "Los Angeles Dodgers", "the team won the 2020 World Series"))
        self.assertFalse(W.media_clash("who founded sky blue fc", "Gotham FC", snip))

    def test_short_lists_untouched(self):
        rows = self._rows("a.com", 3)
        self.assertEqual(R.site_variety(rows, 10, "moon", blend.parse_ops("moon")), rows)


if __name__ == "__main__":
    unittest.main()
