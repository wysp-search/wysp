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

class ArchiveAndBooks(unittest.TestCase):
    def test_archive_error_reply_is_a_failure(self):
        from unittest import mock
        import media
        with mock.patch.object(media, "_json", return_value={"error": "busy"}):
            with self.assertRaises(RuntimeError):
                media.archive_search("charlotte's web", "texts", 1, "ua")

    def test_same_title_keeps_read_online_link(self):
        # Dec 26 nightly: "charlotte's web" showed Open Library's copy without the Archive's Read online link.
        from unittest import mock
        import answers, core, media, results
        ol = [{"title": "Charlotte's Web", "authors": ["E. B. White"], "year": "1952", "editions": 40,
               "url": "https://openlibrary.org/works/X", "cover": "", "subjects": "pigs", "free": False}]
        ia = [{"title": "Charlotte's Web", "creator": ["White"], "year": "1952", "page": "https://archive.org/details/cw",
               "thumb": "", "subjects": "", "desc": ""}]
        cfg = dict(core.load_config(), wikisource=False, wikijunior=False)
        with mock.patch.object(answers, "books", return_value=ol), mock.patch.object(answers, "gutenberg", return_value=[]), \
                mock.patch.object(media, "archive_search", return_value=ia), \
                mock.patch.object(results, "api_key", side_effect=results.NotConfigured("x")):
            page = results.extra_tab_html("charlotte's web", "books", cfg, 1, False, False)
        self.assertIn("Read online", page)
        self.assertEqual(page.count('class="book"'), 1)


if __name__ == "__main__":
    unittest.main()
