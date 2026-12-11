from tests import _offline  # noqa: F401
import unittest

import blend as B


class Operators(unittest.TestCase):
    def test_parse(self):
        ops = B.parse_ops('site:nasa.gov moon filetype:pdf "full moon" -cheese')
        self.assertEqual(ops["site"], "nasa.gov")
        self.assertEqual(ops["filetype"], "pdf")
        self.assertEqual(ops["phrases"], ["full moon"])
        self.assertIn("cheese", ops["excludes"])
        self.assertTrue(ops["any"])
        self.assertNotIn("site:", ops["plain"])

    def test_plain_search_has_no_operators(self):
        ops = B.parse_ops("moon landing")
        self.assertFalse(ops["any"])
        self.assertEqual(ops["plain"], "moon landing")

    def test_keep(self):
        ops = B.parse_ops('site:nasa.gov "full moon"')
        self.assertTrue(B.ops_keep({"url": "https://www.nasa.gov/a", "title": "Full moon", "snippet": ""}, ops))
        self.assertFalse(B.ops_keep({"url": "https://www.esa.int/a", "title": "Full moon", "snippet": ""}, ops))
        self.assertFalse(B.ops_keep({"url": "https://www.nasa.gov/a", "title": "Moon, full", "snippet": ""}, ops))


class Urls(unittest.TestCase):
    def test_norm_url_merges_same_page(self):
        self.assertEqual(B.norm_url("https://www.Example.com/a/?utm_source=x#frag"), B.norm_url("http://example.com/a"))
        self.assertNotEqual(B.norm_url("https://example.com/a"), B.norm_url("https://example.com/b"))


if __name__ == "__main__":
    unittest.main()
