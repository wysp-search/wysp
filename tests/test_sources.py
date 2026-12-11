from tests import _offline  # noqa: F401
import unittest

import websources as W


class WikipediaFit(unittest.TestCase):
    def test_lists_must_match_fully(self):
        self.assertFalse(W.list_mismatch("frogs", "List of frogs"))
        self.assertFalse(W.wiki_title_fits("how to draw like marvel comics", "List of Marvel Comics characters: B"))

    def test_howto_needs_same_subject(self):
        self.assertFalse(W.wiki_title_fits("how do i build a campfire", "Campfire songs"))
        self.assertTrue(W.wiki_title_fits("how do i build a campfire", "Campfire"))
        self.assertTrue(W.wiki_title_fits("how to tie a bowline knot", "Bowline knot"))

    def test_name_only_matches(self):
        self.assertTrue(W.name_only("when does fall start", "Tacko Fall"))
        self.assertFalse(W.name_only("tacko fall", "Tacko Fall"))

    def test_songs_and_films_with_the_same_name(self):
        self.assertTrue(W.media_clash("thank you in latvian", "Thank God (Travis Scott song)"))
        self.assertFalse(W.media_clash("thank god travis scott song", "Thank God (Travis Scott song)"))


if __name__ == "__main__":
    unittest.main()
