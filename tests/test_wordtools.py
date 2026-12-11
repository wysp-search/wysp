from tests import _offline  # noqa: F401
import datetime as dt
import unittest

import quick
import wordforms


class WordForms(unittest.TestCase):
    def test_irregular_forms(self):
        self.assertEqual(wordforms.base("mice"), "mouse")
        self.assertEqual(wordforms.base("flew"), "fly")
        self.assertIn("mice", wordforms.forms("mouse"))

    def test_hand_synonyms(self):
        self.assertIn("movie", wordforms.synonyms("film"))


class Dates(unittest.TestCase):
    def test_easter(self):
        self.assertEqual(quick.easter(2027), dt.date(2027, 3, 28))
        self.assertEqual(quick.easter(2026), dt.date(2026, 4, 5))

    def test_thanksgiving(self):
        self.assertEqual(quick.nth_weekday(2026, 11, 3, 4), dt.date(2026, 11, 26))   # 4th Thursday


if __name__ == "__main__":
    unittest.main()
