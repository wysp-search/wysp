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

    def test_count_backing_reads_the_counted_number(self):
        # Dec 16 nightly: "how many bones" found 206 in "Human skeleton" but no second source; Simple English
        # "Human skeleton" says it outside its best sentences. Only the number before "bones" counts.
        qa = answers.question("how many bones are in the human body?")
        quote = ("It is composed of around 270 bones at birth – this total decreases to around 206 bones by adulthood "
                 "after some bones fuse together, not counting accessory bones.")
        text = "It is made up of about 300 bones at birth. As some bones join together, there are 206 bones in adulthood. It weighs 206 kg."
        found = answers.count_sentences(qa, text)
        self.assertIn("As some bones join together, there are 206 bones in adulthood.", found)
        self.assertTrue(any(answers.counts_agree(qa, quote, f) for f in found))
        self.assertFalse(answers.counts_agree(qa, quote, "The skeleton is 206 percent heavier. It has 12 bones."))
        self.assertEqual(answers.counted_noun(qa), "Bone")       # its own article backs the count too
        self.assertEqual(answers.counted_noun(answers.question("how many countries are in africa")), "Country")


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


class Weather(unittest.TestCase):
    """At night the first forecast period is "Tonight"'s low, not the temperature outside."""
    PTS = {"properties": {"forecast": "https://nws.test/gridpoints/CTP/1,1/forecast",
                          "observationStations": "https://nws.test/gridpoints/CTP/1,1/stations"}}
    FC = {"properties": {"periods": [
        {"name": "Tonight", "temperature": 19, "temperatureUnit": "F", "shortForecast": "Clear", "isDaytime": False},
        {"name": "Friday", "temperature": 36, "temperatureUnit": "F", "shortForecast": "Sunny", "isDaytime": True}]}}
    STS = {"features": [{"properties": {"stationIdentifier": "KMDT"}}, {"properties": {"stationIdentifier": "KCXY"}}]}

    def obs(self, temp_c, minutes_ago):
        when = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=minutes_ago)
        return {"properties": {"timestamp": when.isoformat(), "textDescription": "Clear",
                               "temperature": {"value": temp_c}, "windSpeed": {"value": 16.0}, "windDirection": {"value": 300}}}

    def run_fc(self, routes, lat):
        answers._cache.clear()

        def fake(url, ua, timeout=None):
            for k, v in routes.items():
                if url.endswith(k):
                    if isinstance(v, Exception):
                        raise v
                    return v
            raise AssertionError(url)
        with mock.patch.object(answers, "_json", side_effect=fake):
            return answers.nws_forecast(lat, -76.73, "test")

    def test_now_is_the_station_reading_not_tonights_low(self):
        fc = self.run_fc({"forecast": self.FC, "stations": self.STS, "/points/40.2,-76.73": self.PTS,
                          "KMDT/observations/latest": self.obs(-1.1, 20)}, 40.2)
        self.assertEqual((fc[0]["name"], fc[0]["temp"], fc[0]["unit"], fc[0]["station"]), ("Now", 30, "F", "KMDT"))
        self.assertEqual(fc[0]["wind"], "10 mph WNW")
        self.assertEqual([p["name"] for p in fc[1:]], ["Tonight", "Friday"])

    def test_stale_or_empty_station_falls_back(self):
        fc = self.run_fc({"forecast": self.FC, "stations": self.STS, "/points/40.21,-76.73": self.PTS,
                          "KMDT/observations/latest": self.obs(None, 5),
                          "KCXY/observations/latest": self.obs(0.0, 30)}, 40.21)
        self.assertEqual((fc[0]["temp"], fc[0]["station"]), (32, "KCXY"))
        fc = self.run_fc({"forecast": self.FC, "stations": self.STS, "/points/40.22,-76.73": self.PTS,
                          "KMDT/observations/latest": self.obs(5.0, 300),
                          "KCXY/observations/latest": OSError("down")}, 40.22)
        self.assertEqual(fc[0]["name"], "Tonight")     # no recent reading: the forecast, as before


class WeatherCard(unittest.TestCase):
    def test_icon_kinds(self):
        import weathercard as wc
        for words, kind in (("Sunny", "clear"), ("Mostly Clear", "mostlyclear"), ("Partly Cloudy", "partly"),
                            ("Chance Snow Showers", "snow"), ("Slight Chance Thunderstorms", "thunder"), ("Rain And Snow", "sleet"),
                            ("Patchy Fog", "fog"), ("Breezy", "wind"), ("Light Rain", "rain"), ("Overcast", "cloudy")):
            self.assertEqual(wc.wx_kind(words), kind, words)
        self.assertIn("wi-moon", wc.wx_svg("Clear", day=False))
        self.assertNotIn("style=", wc.wx_svg("Thunderstorms"))     # the CSP forbids inline styles

    def test_days_pair_highs_and_lows(self):
        import weathercard as wc
        p = [{"name": "Tonight", "temp": 19, "short": "Clear", "day": False, "pop": None},
             {"name": "Saturday", "temp": 36, "short": "Sunny", "day": True, "pop": 0},
             {"name": "Saturday Night", "temp": 22, "short": "Cloudy", "day": False, "pop": 30}]
        d = wc.forecast_days(p)
        self.assertEqual([(x["name"], x["hi"], x["lo"], x["pop"]) for x in d], [("Tonight", None, 19, None), ("Sat", 36, 22, 30)])

    def test_card_without_extras(self):
        import weathercard as wc
        fc = [{"name": "Now", "temp": 30, "unit": "F", "short": "Clear", "wind": "Calm", "day": False},
              {"name": "Tonight", "temp": 19, "unit": "F", "short": "Clear", "day": False, "pop": None, "detail": "Clear."}]
        h = wc.card_html("Middletown, PA", fc, "Forecast.")
        self.assertIn("wx-temp\">30<", h)
        self.assertIn("Low 19°", h)
        self.assertNotIn("wx-photo", h)
        self.assertNotIn("wx-alert", h)

    def test_town_photo_skips_maps_and_far_places(self):
        answers._cache.clear()
        summ = {"type": "standard", "title": "Middletown, Pennsylvania", "extract": "x", "coordinates": {"lat": 40.2, "lon": -76.73},
                "originalimage": {"source": "https://upload.wikimedia.org/wikipedia/commons/1/12/Dauphin_County_Pennsylvania_Incorporated_Map.png"}}
        with mock.patch.object(answers, "_json", return_value=summ):
            self.assertIsNone(answers.town_photo("Middletown, PA", 40.2, -76.73, "t"))
        answers._cache.clear()
        far = dict(summ, coordinates={"lat": 41.5, "lon": -74.4}, originalimage={"source": "https://x/Main_St.jpg"})
        with mock.patch.object(answers, "_json", return_value=far):
            self.assertIsNone(answers.town_photo("Middletown, PA", 40.2, -76.73, "t"))


class WeatherPlaces(unittest.TestCase):
    def test_short_place(self):
        import toolcards
        self.assertEqual(toolcards.short_place("Middletown, Dauphin County, Pennsylvania, United States"), "Middletown, Pennsylvania")
        self.assertEqual(toolcards.short_place("Denver"), "Denver")

    def test_famous_place_wins_over_namesake(self):
        import places
        data = [{"name": "London", "addresstype": "city", "place_rank": 16, "importance": 0.62, "lat": "42.98", "lon": "-81.24"},
                {"name": "London", "addresstype": "city", "place_rank": 16, "importance": 0.93, "lat": "51.5", "lon": "-0.12"}]
        self.assertEqual(places._pick_place(data, "London", near=(40.7, -74.0))["lat"], "51.5")

    def test_weather_card_counts_as_a_forecast(self):
        import searchtests
        src = open(searchtests.__file__).read()
        self.assertIn('"wx-temp" not in ans', src)
