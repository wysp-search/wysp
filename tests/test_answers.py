from tests import _offline  # noqa: F401
import datetime as dt
import unittest
from unittest import mock

import answerbox
import core
import answers
import opensources


class CountQuestions(unittest.TestCase):
    def test_place_words_leave_the_subject(self):
        qa = answers.question("how many bones are in the human body?")
        self.assertEqual(qa["kind"], "count")
        self.assertEqual(qa["subject"], "human body")
        self.assertEqual(qa["search"], "human body bones")
        self.assertEqual(answers.question("how many legs does a spider have")["subject"], "spider")

    def test_count_sentences(self):
        qa = answers.question("how many bones are in the human body?")
        got = answers.scored_sentences(qa, "The adult human body has 206 bones. Bones are hard.", "Human skeleton")
        self.assertEqual([s for s, _ in got], ["The adult human body has 206 bones."])
        self.assertTrue(answers.numbers_agree("about 206 bones", "206 separate bones"))
        self.assertFalse(answers.numbers_agree("about 206 bones", "300 bones at birth"))


class News(unittest.TestCase):
    def test_headline_matches_first(self):
        now = dt.datetime(2026, 12, 11, 12)
        stories = [
            {"title": "Plan for families", "desc": "Before the election, a plan", "url": "u1", "source": "A", "when": now},
            {"title": "Election day nears", "desc": "", "url": "u2", "source": "B", "when": now - dt.timedelta(hours=5)},
            {"title": "Weather", "desc": "rain", "url": "u3", "source": "C", "when": now},
        ]
        with mock.patch.object(answers, "_feed", lambda url, name, ua: [s for s in stories if s["source"] == name]):
            got, failed = answers.news("election", [{"url": "x", "name": n} for n in "ABC"], "ua")
        self.assertEqual([s["url"] for s in got], ["u2", "u1"])
        self.assertEqual(failed, [])


class Cookbook(unittest.TestCase):
    def search(self, db):
        return lambda host, q, *a: [{"title": t, "snippet": ""} for t in db.get(q.replace(" incategory:Recipes", ""), [])]

    def test_second_recipe_that_uses_the_dish(self):
        db = {"pizza dough": ["Cookbook:Pizza Dough", "Cookbook:Pizza Margherita", "Cookbook:Bread"]}
        with mock.patch.object(opensources, "_mw_search", self.search(db)):
            got = [r["title"] for r in opensources.cookbook("how to make homemade pizza dough", 1, "ua")]
        self.assertEqual(got, ["Pizza Dough recipe (Wikibooks Cookbook)", "Pizza Margherita recipe (Wikibooks Cookbook)"])

    def test_shorter_ending(self):
        db = {"pot roast": ["Cookbook:Classic Pot Roast", "Cookbook:Roast Beef", "Cookbook:Beef Stew"]}
        with mock.patch.object(opensources, "_mw_search", self.search(db)):
            got = [r["title"] for r in opensources.cookbook("slow cooker pot roast recipe", 1, "ua")]
        self.assertEqual(got, ["Classic Pot Roast recipe (Wikibooks Cookbook)", "Roast Beef recipe (Wikibooks Cookbook)"])

    def test_named_matches_are_not_padded(self):
        db = {"lasagna": ["Cookbook:Lasagna", "Cookbook:Vegetable Lasagna", "Cookbook:Pasta"]}
        with mock.patch.object(opensources, "_mw_search", self.search(db)):
            got = [r["title"] for r in opensources.cookbook("how to make lasagna", 1, "ua")]
        self.assertEqual(got, ["Lasagna recipe (Wikibooks Cookbook)", "Vegetable Lasagna recipe (Wikibooks Cookbook)"])

    def test_appliance_words(self):
        self.assertEqual(answerbox._APPLIANCE.sub(" ", "slow cooker pot roast").split(), ["pot", "roast"])
        self.assertEqual(answerbox._APPLIANCE.sub(" ", "pot roast").split(), ["pot", "roast"])


class WikiPages(unittest.TestCase):
    def test_distance_reads_the_distance_article_too(self):
        qa = answers.question("how far is the moon from earth?")
        self.assertEqual(qa["kind"], "distance")
        self.assertEqual(qa["lead"], "moon")
        self.assertIn("distance", qa["search"])

    def test_moon_quote_backed_by_lunar_distance(self):
        moon = ("The Moon is the only natural satellite of Earth. It orbits Earth in an elliptical path, at a distance that varies "
                "over the year, averaging around 378,000 kilometers (235,000 mi).")
        ld = ("The instantaneous Earth-Moon distance is the distance from the center of Earth to the center of the Moon. On the other "
              "hand, the time-averaged distance between the centers of Earth and the Moon is 385,000.6 km (239,228.3 mi).")
        pages = lambda qa, lang, ua, n=3: [("Moon", moon), ("Lunar distance", ld)] if lang == "en" else []
        with mock.patch.object(answers, "qa_pages", pages), mock.patch.object(answers, "wikidata_id", return_value=""):
            box = answerbox.quoted_answer("how far is the moon from earth", [], "9-12", core.load_config(), True)
        self.assertIn("a-quote", box)
        self.assertIn("378,000", box)
        self.assertIn("wiki/Lunar_distance", box)      # the second article backs the number

    def test_article_that_did_not_load_is_not_kept_all_day(self):
        calls = []

        def text(base, title, ua):
            calls.append(title)
            if title == "Frog" and len(calls) <= 3:
                raise TimeoutError
            return (title, title + " text about toads.")
        search = {"query": {"search": [{"title": "Frog"}, {"title": "The Frogs"}]}}
        with mock.patch.object(answers, "_json", return_value=search), mock.patch.object(answers, "_wiki_text", side_effect=text):
            first = answers.wiki_pages("frogs zz1", "en", "ua")
            self.assertNotIn("Frog", [t for t, _ in first])
            key = ("wqa3", "en", "frogs zz1", "")
            self.assertLess(answers._cache[key][0] - __import__("time").time(), 700)   # kept minutes, not a day
            answers._cache.pop(key)
            again = answers.wiki_pages("frogs zz1", "en", "ua")
            self.assertIn("Frog", [t for t, _ in again])
            self.assertGreater(answers._cache[key][0] - __import__("time").time(), 80000)


if __name__ == "__main__":
    unittest.main()
