#!/usr/bin/env python3
"""Wysp search tests: typical searches, each with simple expectations.

Runs on the server against the real sources and writes a pass/fail report that
the admin page shows. Nothing about real visitors is read or kept.

    sudo -u wysp python3 /opt/wysp/searchtests.py          # quick: 20 searches with every source
    sudo -u wysp python3 /opt/wysp/searchtests.py --all    # all searches, free sources only
    sudo -u wysp python3 /opt/wysp/searchtests.py --mojeek # all searches, free sources, up to 20 web checks with Mojeek
    sudo -u wysp python3 /opt/wysp/searchtests.py --failed # the last report's failures again, Brave on (up to 20)

Brave allows about 60 searches a day, so the quick run uses at most 20 of
them, and a full run skips Brave and Mojeek entirely. The quick run takes the
next 20 searches each time, so a week of quick runs covers the whole list.
"""
import html
import json
import re
import sys
import threading
import time
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPORT_PATH = HERE / "data" / "searchtests.json"
STATE_PATH = HERE / "data" / "searchtests-state.json"
QUICK_N = 20
PAUSE = 1.2          # seconds between searches, so no source sees a burst

EDU = ["wikipedia.org", "britannica.com", "khanacademy.org", "nationalgeographic.org", "nationalgeographic.com",
       "ck12.org", "pbslearningmedia.org", "kids.britannica.com", "ducksters.com", "dkfindout.com", "nasa.gov",
       "si.edu", "smithsonianmag.com", "loc.gov", "history.com", "bbc.co.uk", "sciencedirect.com", "libretexts.org",
       "openstax.org", "mathsisfun.com", "kiddle.co", "simple.wikipedia.org", "biologydictionary.net", "usgs.gov",
       "noaa.gov", "nih.gov", "cdc.gov", "nps.gov", "archives.gov", "kidshealth.org", "medlineplus.gov", "edu"]
WX = ["weather.gov", "accuweather.com", "weather.com", "wunderground.com", "timeanddate.com", "weatherbug.com"]


def C(q, cat, top=None, answer=None, places=False, city="", band="", school=False, nav=False, tab=""):
    return {"q": q, "cat": cat, "top": top or [], "answer": answer, "places": places, "city": city,
            "band": band, "school": school, "nav": nav, "tab": tab}


CASES = [
    # --- homework topics
    *[C(q, "homework", EDU) for q in [
        "photosynthesis", "water cycle", "american revolution", "causes of world war 1", "mitosis vs meiosis",
        "pythagorean theorem", "solar system planets", "plate tectonics", "the great depression", "civil rights movement",
        "ancient egypt pyramids", "food chain", "states of matter", "fractions", "volcano", "the cell membrane",
        "civil war battles", "declaration of independence", "renewable energy", "dna structure", "erosion and weathering",
        "the roman empire", "newton's laws of motion", "periodic table", "climate change", "the bill of rights",
        "black holes", "human digestive system", "magna carta", "electric circuits", "greek mythology gods",
        "the water cycle for kids", "industrial revolution", "rain forest animals", "how do vaccines work",
        "what is gravity", "who invented the light bulb", "why is the sky blue", "how do plants grow",
        "what causes earthquakes", "parts of a flower", "lewis and clark expedition", "the moon phases",
        "metaphor examples", "simple machines", "the french revolution", "constellations", "the human heart",
        "cold war", "martin luther king jr"]],
    # --- weather and near me (ZIP and town forms)
    C("17057 weather", "weather", WX, "wx"), C("weather 17057", "weather", WX, "wx"),
    C("10001 weather", "weather", WX, "wx"), C("weather 90210", "weather", WX, "wx"),
    C("weather in Denver", "weather", WX, "wx"), C("Denver weather", "weather", WX, "wx"),
    C("middletown pa weather", "weather", WX, "wx"), C("weather Middletown, PA", "weather", WX, "wx"),
    C("chicago weather tomorrow", "weather", WX, "wx"), C("forecast for Seattle", "weather", WX, "wx"),
    C("weather", "weather", [], "wx", city="17057"), C("weather today", "weather", [], "wx", city="60601"),
    C("harrisburg pa weather", "weather", WX, "wx"), C("weather in Springfield, IL", "weather", WX, "wx"),
    C("weather in London", "weather", [], "wx"),
    C("pizza near me", "near me", [], places=True, city="17057"), C("library near me", "near me", [], places=True, city="17057"),
    C("pizza 17057", "near me", [], places=True), C("parks near me", "near me", [], places=True, city="80202"),
    C("coffee near me", "near me", [], places=True, city="10001"), C("museums in Chicago", "near me", []),
    C("restaurants in middletown pa", "near me", []), C("hiking trails near harrisburg", "near me", []),
    # --- definitions
    *[C(q, "definition", ["wiktionary.org", "merriam-webster.com", "dictionary.com", "britannica.com", "vocabulary.com",
                          "cambridge.org", "collinsdictionary.com", "wikipedia.org", "oed.com"], "dict") for q in [
        "define photosynthesis", "meaning of ephemeral", "what does ubiquitous mean", "ephemeral definition",
        "define democracy", "define metaphor", "meaning of resilience", "what does empathy mean", "define osmosis",
        "define habitat"]],
    # --- maths and conversions
    *[C(q, "math", [], "calc") for q in ["12*7", "what is 15% of 80", "sqrt(144)", "2+2", "125/5", "3^4",
                                          "half of 50", "what is 7 times 8", "20% of 150", "1/4 + 1/2"]],
    *[C(q, "conversion", [], "conv") for q in ["5 miles in km", "100 f to c", "3 cups in ml", "10 kg in pounds",
                                                "how many feet in a mile", "1 gallon to liters", "60 mph in km/h",
                                                "2 hours in minutes", "5 feet 6 inches in cm", "350 f in c"]],
    # --- famous people
    *[C(q, "people", ["wikipedia.org", "britannica.com", "biography.com", "history.com", "nobelprize.org",
                      "whitehouse.gov", "nasa.gov", "loc.gov", "si.edu", "womenshistory.org", "nps.gov"]) for q in [
        "abraham lincoln", "marie curie", "albert einstein", "harriet tubman", "george washington carver",
        "amelia earhart", "frida kahlo", "nelson mandela", "rosa parks", "neil armstrong", "leonardo da vinci",
        "jane goodall", "sally ride", "benjamin franklin", "malala yousafzai"]],
    # --- how-to
    *[C(q, "how-to", []) for q in [
        "how to tie a tie", "how to make slime", "how to write a thesis statement", "how to cite a website in mla",
        "how to boil an egg", "how to change a tire", "how to make a paper airplane", "how to solve a rubik's cube",
        "how to write a cover letter", "how to plant tomatoes", "how to start a book report",
        "how to do long division", "how to make pancakes", "how to fold a fitted sheet", "how to draw a cat"]],
    # --- news-style
    *[C(q, "news", []) for q in [
        "nasa artemis mission", "latest science news", "election results", "hurricane season", "mars rover",
        "james webb telescope images", "world cup", "stock market today", "earthquake today", "olympics 2028"]],
    # --- navigational / site names
    *[C(q, "navigational", [d], nav=True) for q, d in [
        ("youtube", "youtube.com"), ("wikipedia", "wikipedia.org"), ("khan academy", "khanacademy.org"),
        ("google classroom", "classroom.google.com"), ("nasa", "nasa.gov"), ("national geographic", "nationalgeographic.com"),
        ("pbs kids", "pbskids.org"), ("library of congress", "loc.gov"), ("smithsonian", "si.edu"),
        ("britannica", "britannica.com"), ("duolingo", "duolingo.com"), ("scratch", "scratch.mit.edu"),
        ("code.org", "code.org"), ("noaa", "noaa.gov"), ("irs", "irs.gov"), ("amazon", "amazon.com"),
        ("weather.gov", "weather.gov"), ("cdc", "cdc.gov"), ("quizlet", "quizlet.com"), ("desmos", "desmos.com")]],
    # --- kid-style phrasing
    *[C(q, "kid phrasing", EDU) for q in [
        "why do cats purr", "how big is the sun", "what do sharks eat", "how do birds fly",
        "why do leaves change color", "how many bones are in the human body", "what is the biggest dinosaur",
        "how hot is lava", "why do we have to sleep", "what is the tallest mountain", "how do rainbows form",
        "what is the fastest animal", "how far away is the moon", "why is the ocean salty", "how do bees make honey"]],
    # --- school addresses: SafeSearch locked and the school filter on
    *[C(q, "school k5", EDU, band="k5", school=True) for q in [
        "volcano", "solar system", "animals of the rainforest", "dinosaurs", "weather for kids", "how plants grow",
        "abraham lincoln", "ocean animals", "the human body", "fractions for kids"]],
    *[C(q, "school 6-8", EDU, band="6-8", school=True) for q in [
        "photosynthesis", "american revolution", "plate tectonics", "cells", "ancient rome",
        "civil war", "chemical reactions", "the constitution", "food web", "renewable energy"]],
    *[C(q, "school 9-12", EDU, band="9-12", school=True) for q in [
        "world war 2", "cellular respiration", "the great gatsby themes", "quadratic formula", "supply and demand",
        "the cold war", "dna replication", "romeo and juliet summary", "the electoral college", "organic chemistry"]],
    # --- questions: a sentence quoted word for word from a trusted page, with Wikidata facts where they fit
    *[C(q, "questions", [], "quote") for q in [
        "what color is figgy pudding?", "how tall is mount everest", "how many legs does a spider have", "who invented the telephone",
        "when was abraham lincoln born", "what is the capital of australia", "population of canada", "how far is the moon from earth",
        "how much does a blue whale weigh", "what do pandas eat", "where was mozart born", "when did world war 2 end",
        "who wrote romeo and juliet", "who painted the mona lisa", "how long do sea turtles live", "what is the largest planet",
        "what color is a flamingo", "how many bones are in the human body", "when was the declaration of independence signed",
        "how deep is the mariana trench"]],
    *[C(q, "questions k5", [], "quote", band="k5", school=True) for q in [
        "how many legs does an insect have", "what do koalas eat", "what color is the sun"]],
    # --- how-to answers: a page's own step list, or a Stack Exchange answer
    *[C(q, "how-to answers", [], "howto") for q in [
        "how to boil an egg", "how to make pancakes", "how do i take a screenshot on a chromebook", "how to plant tomatoes",
        "how to make chocolate chip cookies", "how do i copy and paste on a mac", "how do i build a campfire?"]],
    # --- Searches run with Brave switched off: no stray "Did you mean", no off-topic Wikipedia list first
    *[C(q, "brave-off checks", [], "nodidyou") for q in ["how to draw like marvel comics", "how do i build a campfire?", "wwe results"]],
    *[C(q, "brave-off checks", [], tab="images") for q in ["wwe results", "golden retriever puppy", "eiffel tower at night"]],
    # --- more question shapes, and spelling
    *[C(q, "questions", [], "quote") for q in [
        "how long does it take to boil an egg", "difference between alligator and crocodile", "what does nasa stand for",
        "where can i buy a telescope"]],
    # --- A top answer box for direct questions, added above everything else on the page
    *[C(q, "direct questions", [], "quote") for q in [
        "who is the wwe champion?", "who is the current president of france", "who is the ceo of apple",
        "who is the prime minister of canada", "who is the mayor of chicago", "how old is the eiffel tower",
        "how far is the sun from earth", "where is mount kilimanjaro", "what year did the berlin wall fall",
        "what year did the beatles break up", "is a tomato a fruit", "is pluto a planet", "are bats blind",
        "is the sun a star"]],
    *[C(q, "direct questions", [], "noquote") for q in ["sami zayn", "who is taylor swift", "wwe"]],
    *[C(q, "spelling", [], "didyou") for q in ["photosynthsis", "volcanoe eruption", "dinosuar fossils"]],
    # --- Quick answers worked out by Wysp
    *[C(q, "currency", [], "conv fx") for q in ["100 usd to eur", "50 euros in dollars", "usd to gbp", "1000 yen to dollars"]],
    *[C(q, "time and dates", [], "sc time") for q in ["time in tokyo", "what time is it in london", "time in sydney"]],
    *[C(q, "time and dates", [], "sc sun") for q in ["sunset in denver", "sunrise in chicago"]],
    *[C(q, "time and dates", [], "conv date") for q in ["days until christmas", "when is thanksgiving 2027", "how many days until july 4th", "when is easter", "when is fall?", "first day of winter", "when is the summer solstice", "days until spring"]],
    *[C(q, "little tools", [], a) for q, a in [("flip a coin", "tool coin"), ("roll 2 dice", "tool dice"), ("timer 10 minutes", "tool timer"),
                                              ("stopwatch", "tool stopwatch"), ("tip on $45", "tool tip"), ("color picker", "tool color")]],
    # Tools: word counter, picker, random number, world clock, dictionary box, periodic table and elements
    *[C(q, "little tools", [], a) for q, a in [("word counter", "tool wc"), ("character count", "tool wc"), ("random name picker", "tool picker"),
                                              ("group generator", "tool picker"), ("random number between 1 and 30", "tool randnum"),
                                              ("world clock", "tool wclock"), ("dictionary", "trans dict-tool"), ("thesaurus", "trans dict-tool"),
                                              ("periodic table of elements", "tool ptable"), ("atomic number of gold", "sc element"),
                                              ("element 6", "sc element"), ("symbol for sodium", "sc element"), ("fe element", "sc element")]],
    # Study help (/students): practice problems, help pointer and money calculators
    *[C(q, "study help", [], a) for q, a in [("algebra help", "study"), ("homework help", "study"), ("slope practice", "study practice"),
                                            ("practice solving equations", "study practice"), ("pythagorean theorem practice", "study practice"),
                                            ("balancing equations practice", "study practice"), ("punnett square practice", "study practice"),
                                            ("compound interest calculator", "study calc-compound"), ("budget calculator", "study calc-budget")]],
    C("times tables practice", "study help", [], "study practice", band="k5", school=True),
    # Skills & Trades shelf (/skills): learning a trade gets the shelf card; plain topic searches don't
    *[C(q, "skills shelf", [], "skills") for q in ["learn welding", "plumbing textbook", "hvac training", "how to become an electrician",
                                                    "first aid training", "trade school books", "baking basics", "small business books"]],
    *[C(q, "words and facts", [], a) for q, a in [("rhymes with cat", "dict words"), ("another word for happy", "dict words"),
                                                 ("formula of caffeine", "sc chem"), ("france facts", "sc country"), ("flag of japan", "sc country"),
                                                 ("quotes by mark twain", "quotes"), ("albert einstein quotes", "quotes")]],
    # --- search tools typed in the box (need Brave, Mojeek or SearXNG)
    C("volcanoes site:nasa.gov", "search tools", ["nasa.gov"]),
    C("water cycle site:usgs.gov", "search tools", ["usgs.gov"]),
    C("photosynthesis filetype:pdf", "search tools"),
    C("jaguar -car", "search tools"),
    C('"to be or not to be"', "search tools"),
    C('"that is the question"', "search tools"),     # quoted phrases of little words retry without quotes
    # Events by their nickname, and "when is" for recurring events
    {**C("what happened at aew brawl out?", "questions"), "panel_not": "friedman|^cm punk$|kenny omega"},
    {**C("when is wrestlemania", "questions", [], "quote"), "answer_not": "is a professional wrestling premium live event",
     "answer_has": "next one|on now|no date for the next"},
    {**C("when is the next olympics", "questions", [], "quote"), "answer_has": "next one|on now|no date for the next"},
    # --- nutrition (USDA FoodData Central; needs the USDA or Smithsonian key)
    *[C(q, "nutrition", [], "nut") for q in [
        "calories in a banana", "how much protein is in an egg", "apple nutrition facts", "how many calories in broccoli",
        "sugar in strawberries"]],
    # --- the Audio, Images, Videos, Books and Teachers tabs (free sources, so they cost no Brave searches)
    *[C(q, "audio tab", tab="audio") for q in ["sherlock holmes", "the gettysburg address", "ocean waves", "pride and prejudice", "birdsong"]],
    *[C(q, "audio tab k5", tab="audio", band="k5", school=True) for q in ["fairy tales", "aesop's fables", "rain sounds"]],
    *[C(q, "images tab", tab="images") for q in ["vincent van gogh", "saturn", "monarch butterfly", "statue of liberty"]],
    *[C(q, "images tab k5", tab="images", band="k5", school=True) for q in ["frogs", "the moon", "dinosaur fossils"]],
    *[C(q, "videos tab", tab="videos") for q in ["apollo 11", "how airplanes fly", "1950s classroom film"]],
    *[C(q, "videos tab 6-8", tab="videos", band="6-8", school=True) for q in ["volcano", "the water cycle"]],
    *[C(q, "books tab", tab="books") for q in ["pride and prejudice", "frankenstein", "the call of the wild", "birds of america"]],
    *[C(q, "teachers tab", tab="teach", band="9-12", school=True) for q in ["photosynthesis", "the bill of rights", "fractions"]],

    # --- meaning from Wikipedia: same-name words and abbreviations
    {**C("when did fall start this year?", "time and dates", [], "conv date"), "avoid": ["tacko", "start the fire"]},
    {**C("when did the titanic sink", "questions", [], "quote"), "avoid": ["1997 film"]},
    # The homepage example quoted a football jersey sentence from the "Sky blue" colour article
    {**C("why is the sky blue", "questions", [], "quote"), "avoid": ["sky blue sky"], "quote_has": "scatter|wavelength|rayleigh|light",
     "quote_not": "albiceleste|jersey|football"},
    {**C("why is the ocean salty", "questions"), "quote_not": "jersey|football|album"},
    {**C("why is the sky blue?", "questions", [], "quote"), "panel_not": "gotham|sky blue fc|sky blue sky|^sky blue$"},
    # The box said frogs vs toads is "informal and purely cosmetic" instead of what differs
    {**C("difference between frogs and toads", "questions", [], "quote"), "quote_not": "informal|purely cosmetic"},
    # Answer-type matching. The quote has to be the kind of thing asked for.
    {**C("how fast is a cheetah", "answer types", [], "quote"), "quote_has": r"km/h|mph|miles? (?:per|an) hour|kilomet|per hour"},
    {**C("how much does a blue whale weigh", "answer types", [], "quote"), "quote_has": r"\btons?\b|tonnes?|\bkg\b|kilogram|pounds"},
    {**C("how hot is the sun", "answer types", [], "quote"), "quote_has": r"°|degrees?|kelvin|celsius|fahrenheit"},
    # Easier pages rise on the k5 and 6-8 addresses
    C("volcano", "reading level", ["simple.wikipedia.org", "kids.nationalgeographic.com", "kids.britannica.com", "dkfindout.com", "ducksters.com"], band="k5", school=True),
    # Quoted hatchlings' first years instead of a lifespan; panel showed one species (Kemp's ridley)
    {**C("how long do sea turtles live", "questions", [], "quote"), "quote_not": "hatchling|first three",
     "quote_has": "live|lifespan|life span|years old", "panel_not": "kemp|ridley|leatherback|hawksbill|loggerhead"},
    # Bug fixed: the answer quoted the base camps' heights instead of the summit's
    {**C("how tall is mount everest?", "questions", [], "quote"), "quote_not": "base ?camp|camp", "quote_has": "8,8\\d\\d|29,0\\d\\d|elevation|summit"},
    {**C("how high is mount everest", "questions", [], "quote"), "quote_not": "base ?camp|camp"},
    # Bug fixed: Word of the day "delta" showed "alternative letter-case form"
    {**C("define delta", "word meanings", [], "dict"), "answer_not": "letter-case|form of"},
    {**C("word of the day: delta", "word meanings"), "wotd": "delta"},
    {**C("why are flamingos pink", "questions"), "avoid": ["(band)", "(song)", "(album)"]},
    # "Thank God (Travis Scott song)" was the side panel and a result for a translation
    {**C("thank you in latvian", "word meanings"), "avoid": ["travis scott song"], "panel_not": r"\((?:[^)]*\s)?(song|album|film|band)\)"},
    {**C("hello in spanish", "word meanings"), "avoid": ["(adele song)"], "panel_not": r"\((?:[^)]*\s)?(song|album|film|band)\)"},
    C("treasure island", "books tab", tab="books"),
    C("charlotte's web", "books tab", tab="books"),
    # Human-written word knowledge (wordforms.py): irregular plurals fold, careful WordNet synonyms widen matching
    C("mice", "images tab", tab="images"),
    C("geese", "images tab", tab="images"),
    C("how do wolves hunt", "homework"),
    C("sofa", "images tab", tab="images"),
    # More found in live checks
    {**C("who wrote the declaration of independence", "questions", [], "quote"), "quote_has": "jefferson|draft|wr(?:ote|itten)",
     "quote_not": "catalan|catalonia|madrid"},
    {**C("best way to clean a cast iron pan", "how-to"), "answer_not": "can i soak"},
    C("beethoven moonlight sonata", "audio tab", tab="audio"),
    {**C("when is fall?", "word meanings"), "avoid": ["tacko", "constantinople", "(band)"]},
    {**C("mercury planet", "word meanings"), "avoid": ["mercury (element)", "freddie mercury"]},
    {**C("jupiter planet", "word meanings"), "avoid": ["jupiter (mythology)"]},
    C("wwii", "word meanings", ["wikipedia.org", "history.com", "nationalww2museum.org", "britannica.com"]),
    # Health, going to a site, scores, side-by-side comparisons
    C("flu symptoms", "health", ["medlineplus.gov", "cdc.gov", "wikipedia.org", "mayoclinic.org", "nih.gov"], "health"),
    C("diabetes", "health", [], "health"),
    C("what causes migraines", "health", [], "health"),
    C("high blood pressure", "health", [], "health"),
    {**C("apple", "health"), "answer_not": "Health topic"},
    {**C("mercury the planet", "health"), "answer_not": "Health topic"},
    C("youtube website", "going to a site", ["youtube.com"], "go", nav=True),
    C("gmail login", "going to a site", ["google.com"], "go", nav=True),
    C("amazon login", "going to a site", ["amazon.com"], "go", nav=True),
    C("netflix", "going to a site", ["netflix.com"], "go", nav=True),
    {**C("how do magnets work", "going to a site"), "answer_not": "Go to "},
    {**C("barack obama", "going to a site"), "answer_not": "Go to "},
    C("nba scores", "scores", [], "scores"),
    C("eagles score", "scores", [], "scores"),
    C("yankees schedule", "scores", [], "scores"),
    {**C("alligator vs crocodile", "comparisons", [], "compare"), "answer_not": "winner is|is better|we recommend", "answer_has": "Weight|Length|Lifespan|Diet"},
    {**C("iphone 15 vs pixel 8", "comparisons", [], "compare"), "answer_has": "RAM|Storage|Battery|Chip"},
    {**C("python vs java", "comparisons", [], "compare"), "answer_not": "island|Indonesia"},
    {**C("difference between a frog and a toad", "comparisons", [], "compare")},
    {**C("compare mars and venus", "comparisons", [], "compare")},
    {**C("best laptop for students", "comparisons"), "avoid": ["coupon", "promo code"]},
    C("election", "news tab", tab="news"),
    # Recipes are a common search and the results are good; these keep them that way. Each needs a
    # page's own step list (or ingredients) in the box and real recipe pages near the top.
    *[{**C(q, "recipes", [], "howto"), "recipe_top": 2, "avoid": ["pinterest"]} for q in [
        "chocolate chip cookie recipe", "banana bread recipe", "easy chicken soup recipe", "pancake recipe",
        "how to make lasagna", "recipe for apple pie", "vegetarian chili recipe", "gluten free brownies recipe",
        "how to make homemade pizza dough", "slow cooker pot roast recipe"]],
    # A local business's hours. The business's own site leads; no album, film company or meeting videos.
    {**C("river road produce hours", "local business", ["riverroadproduce.com"]), "panel_not": "happy hour|thunder road|kracker",
     "avoid": ["happy hour", "thunder road"]},
    {**C("river road produce phone number", "local business", ["riverroadproduce.com"]), "panel_not": "happy hour|thunder road|kracker",
     "avoid": ["happy hour", "thunder road"]},
    # "how many legs" quoted a leg-length sentence about cellar spiders, with a species panel.
    {**C("how many legs does a spider have?", "questions", [], "quote"), "quote_has": r"\b(?:eight|8)\b|four pairs",
     "quote_not": "times the length", "panel_not": "pholc"},
]
BASE_CASES = list(CASES)

# --- Searches reported as bad, added from the admin page; they stay tests for good
CUSTOM_PATH = HERE / "data" / "custom_tests.json"


def custom_tests():
    try:
        rows = json.loads(CUSTOM_PATH.read_text())
    except (OSError, ValueError):
        return []
    return [r for r in rows if isinstance(r, dict) and r.get("q")]


def save_custom(rows):
    CUSTOM_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CUSTOM_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, indent=1))
    tmp.replace(CUSTOM_PATH)


def add_custom(q, answer="", site="", avoid="", tab=""):
    q = " ".join((q or "").split())[:200]
    if not q:
        return
    rows = [r for r in custom_tests() if r["q"].lower() != q.lower() or r.get("tab", "") != tab]
    rows.append({"q": q, "answer": answer if answer in ANSWER_NAMES else "", "site": (site or "").strip().lower()[:100],
                 "avoid": [w.strip().lower() for w in (avoid or "").split(",") if w.strip()][:10],
                 "tab": tab if tab in ("images", "videos", "audio", "books") else "", "added": time.strftime("%Y-%m-%d")})
    save_custom(rows[-300:])


def remove_custom(q):
    save_custom([r for r in custom_tests() if r["q"] != q])


def refresh_cases():
    extra = []
    for r in custom_tests():
        c = C(r["q"], "your reported searches", [r["site"]] if r.get("site") else [], r.get("answer") or None, tab=r.get("tab", ""))
        c["avoid"] = r.get("avoid") or []
        extra.append(c)
    CASES[:] = BASE_CASES + extra + tryask_cases(BASE_CASES + extra) + reported_answer_cases()
    return CASES


# --- "Wrong answer?" on an answer box. Each report (kept 30 days, like every report) is a test
# that fails while the same words still show in the box for that search, so it stays on the failure list
# until the answer is fixed. Only the search words and the start of the shown answer are kept.
REPORTS_PATH = HERE / "reports.jsonl"


def answer_not_pattern(shown):
    words = re.findall(r"[^\W_]+", shown)[:10]
    return r"\W+".join(re.escape(w) for w in words) if len(words) >= 3 else ""


def reported_answer_cases(limit=40):
    out, seen = [], set()
    try:
        lines = REPORTS_PATH.read_text(errors="ignore").splitlines()
    except OSError:
        return []
    for line in lines[::-1]:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if not isinstance(r, dict) or r.get("kind") != "answer" or not r.get("q"):
            continue
        pat = answer_not_pattern(r.get("shown", ""))
        k = (r["q"].lower(), pat)
        if not pat or k in seen:
            continue
        seen.add(k)
        c = C(r["q"], "reported answers")
        c["answer_not"] = pat
        out.append(c)
        if len(out) >= limit:
            break
    return out


# --- The homepage "Try asking" examples are tests too, so one that gets hidden shows up
# as a failure to fix, not only as a missing link on the homepage. Read from data/tryask.json, which
# lists every example the server has checked (and the words a right answer must contain).
TRYASK_PATH = HERE / "data" / "tryask.json"


def tryask_state():
    try:
        st = json.loads(TRYASK_PATH.read_text())
    except (OSError, ValueError):
        return {}
    return st if isinstance(st, dict) else {}


def tryask_cases(have):
    import howto
    seen = {(c["q"].lower().rstrip("?"), bool(c.get("school"))) for c in have}
    out = []
    for key, r in tryask_state().items():
        if not isinstance(r, dict):
            continue
        school = key.startswith("k:")
        q = (key[2:] if school else key).rstrip("?")
        if (q.lower(), school) in seen:
            continue
        seen.add((q.lower(), school))
        c = C(q, "try asking (school)" if school else "try asking", [], "howto" if howto.is_howto(q) else "quote",
              band="6-8" if school else "", school=school)
        if r.get("expect"):
            c["quote_has"] = r["expect"]
        out.append(c)
    return out


def tryask_hidden_text():
    rows = [f"  - {'(school) ' if k.startswith('k:') else ''}{k[2:] if k.startswith('k:') else k}: {(r.get('said') or 'no answer box')[:200]}"
            for k, r in tryask_state().items() if isinstance(r, dict) and r.get("ok") is False]
    return ("\nTry asking examples hidden on the homepage (weak spots to fix):\n" + "\n".join(rows)) if rows else ""


def _host(url):
    return re.sub(r"^(www\.|m\.)", "", (urllib.parse.urlsplit(url).hostname or "").lower())


def _match_domain(host, dom):
    if dom == "edu":
        return host.endswith(".edu")
    return host == dom or host.endswith("." + dom) or (("/" in dom) and False)


def run_case(server, cfg, case, paid):
    """Run one search the way the search page does, then check it. Returns (problems, top results)."""
    band = case["band"] or cfg.get("default_band", "9-12")
    school = case["school"]
    safe = "strict"
    filt = (cfg.get("school_filter") or school) and safe != "off"
    prefs = {"city": case["city"], "safe": safe}
    server._req.prefs, server._req.band, server._req.q, server._req.path = prefs, band, case["q"], "/search"
    server._req.school = school
    if case.get("tab"):
        return run_tab(server, cfg, case, band, school, safe, filt, paid)
    if case.get("wotd"):
        # Word of the day: the definition shown must be a real meaning, not a spelling or form note.
        try:
            w = server.fetch_word(word=case["wotd"])
        except Exception as ex:
            return [f"Word of the day crashed ({type(ex).__name__})"], [], []
        if not w:
            return [f'Word of the day found no definition for "{case["wotd"]}"'], [], []
        if not server.word_def_ok(w["def"]):
            return [f'Word of the day shows a form note, not a meaning: {w["def"][:100]}'], [], []
        return [], [], []
    problems = []
    try:
        ans = server.instant_answer(case["q"], prefs, {}, school, cfg, filt) or ""
    except Exception as ex:
        ans = ""
        problems.append(f"the instant answer crashed ({type(ex).__name__})")
    places_h = ""
    if case["places"]:
        try:
            places_h = server.places_panel(case["q"], prefs, {}, school) or ""
        except Exception as ex:
            problems.append(f"the places list crashed ({type(ex).__name__})")
    results, failed, used = server.blended_search(server.local_query(case["q"], prefs, school), 1, cfg, safe, band, paid, "")
    # Quiet sources that failed (Library of Congress is left out: it pauses itself on purpose to keep under its rate limit).
    failed = list(failed) + [n for n in getattr(server._req, "quiet_failed", []) if n not in failed and n != "loc"]
    if filt:
        blocked = server.blocked_domains_for(cfg, band)
        results = [r for r in results if not server.host_blocked(r["url"], blocked)
                   and not server.blocked_word(r["title"] + " " + r["snippet"], cfg["blocked_keywords"], cfg["protected_terms"])]
    top = results[:10]
    for w in case.get("avoid") or []:
        hit = next((r for r in top[:5] if w in f'{r["title"]} {r["url"]}'.lower()), None)
        if hit:
            problems.append(f"\u201c{w}\u201d showed near the top again: {hit['title'][:80]}")
    if not ans and not places_h:
        try:      # the search page adds a quoted answer for questions once the results are in
            ans = server.quoted_answer(case["q"], results, band, cfg, filt) or ""
        except Exception as ex:
            problems.append(f"the quoted answer crashed ({type(ex).__name__})")
        if (not ans or 'class="answer qnone' in ans) and server.howto.is_howto(case["q"]):
            try:
                ans = server.how_answer(case["q"], results, band, cfg, filt, school) or ans
            except Exception as ex:
                problems.append(f"the how-to answer crashed ({type(ex).__name__})")
        try:      # comparison table, health summary or scores links, added under the answer box
            ans += server.extra_cards(case["q"], band, cfg, filt, school) or ""
        except Exception as ex:
            problems.append(f"the extra cards crashed ({type(ex).__name__})")
    try:          # the "Go to <site>" link on top
        ans = (server._quiet(server.intents.go_box, case["q"], server.OFFICIAL_SITES, server.UA, server.e) or "") + ans
    except Exception as ex:
        problems.append(f"the Go to link crashed ({type(ex).__name__})")

    # Expectations
    want = case["answer"]
    if want == "didyou":
        try:
            sug = server.answers.wiki_suggest(case["q"], "simple" if band == "k5" else "en", server.UA)
        except Exception:
            sug = ""
        if not sug:
            problems.append('no "Did you mean" spelling fix')
        want = None
    if want == "nut" and not (server.optional_key("usda") or server.optional_key("smithsonian")):
        want = None          # no api.data.gov key saved yet, so there's nothing to check
    if want == "nut" and 'class="answer nut' not in ans:
        try:      # say why, so a key or service problem is easy to spot
            fq = server.nutrition.food_query(case["q"])
            hit = server.nutrition.lookup(fq[0], server.optional_key("usda") or server.optional_key("smithsonian"), server.UA) if fq else None
            problems.append("USDA had no plain match for this food" if fq and not hit else
                            "the question wasn't read as a nutrition question" if not fq else "USDA answered, but the box didn't show")
        except Exception as ex:
            problems.append(f"USDA FoodData Central failed: {type(ex).__name__} {getattr(ex, 'code', '')} {str(ex)[:80]}")
        want = None
    if want == "nodidyou":
        sug = server._quiet(server.answers.wiki_suggest, case["q"], "simple" if band == "k5" else "en", server.UA) or ""
        if sug and server.spelling_doubt(case["q"], sug, results):
            problems.append(f'a "Did you mean {sug}" that isn\'t needed')
        for r in top[:3]:
            if "wikipedia.org/wiki/" in r["url"] and not server.wiki_title_fits(case["q"], r["title"]):
                problems.append(f"an off-topic Wikipedia article near the top: {r['title'][:80]}")
        want = None
    if case.get("answer_not") and re.search(rf"(?i){case['answer_not']}", " ".join(html.unescape(re.sub(r"<[^>]+>", " ", ans)).split())):
        problems.append(f"the answer box shows something it shouldn't ({case['answer_not']})")
    if case.get("answer_has") and not re.search(rf"(?i){case['answer_has']}", re.sub(r"<[^>]+>", " ", ans)):
        problems.append(f"the answer box doesn't say what it should ({case['answer_has']})")
    if case.get("quote_has") or case.get("quote_not"):
        qt = re.sub(r"<[^>]+>", "", (re.search(r'<blockquote class="a-quote".*?</blockquote>', ans, re.S) or [""])[0])
        if qt and case.get("quote_has") and not re.search(rf"(?i){case['quote_has']}", qt):
            problems.append(f"the quoted answer doesn't answer the question: {qt.strip()[:120]}")
        if qt and case.get("quote_not") and re.search(rf"(?i){case['quote_not']}", qt):
            problems.append(f"the quoted answer is off topic: {qt.strip()[:120]}")
    if case.get("panel_not"):
        try:      # the side panel the search page would show (it follows the quoted article)
            pw = None
            top_w = next((r for r in results[:6] if "wikipedia" in r["sources"] and "/wiki/" in r["url"] and not r.get("weak")
                          and not server.name_only(case["q"], r["title"])), None)
            if top_w:
                pw = server.panel_for(case["q"], server.urllib.parse.unquote(top_w["url"].split("/wiki/", 1)[1]), band, cfg, filt)
            pw = server.follow_quote(case["q"], ans, pw, band, cfg, filt)     # the same panel the search page ends up showing
            if pw and re.search(rf"(?i){case['panel_not']}", pw.get("title", "")):
                problems.append(f"the side panel shows an off-topic article: {pw.get('title', '')[:80]}")
        except Exception as ex:
            problems.append(f"the side panel check crashed ({type(ex).__name__})")
    if case.get("recipe_top"):
        rec = [r for r in top[:5] if re.search(r"(?i)recip", f'{r["title"]} {r["url"]}')]
        if top and len(rec) < case["recipe_top"]:
            problems.append(f"only {len(rec)} of the top 5 are recipe pages (want {case['recipe_top']})")
    if want == "noquote":
        if 'class="answer quote' in ans:
            problems.append("a top answer box on a plain name search (it should stay side panel only)")
        want = None
    if want == "howto":
        if not any(f'class="answer {c}' in ans for c in ("howto", "quote se", "quote howto")):
            problems.append("no how-to steps or Stack Exchange answer")
        want = None
    if want:
        if f'class="answer {want}' not in ans:
            problems.append(f"no {ANSWER_NAMES.get(want, want)} answer box")
        elif want == "quote" and "a-quote" not in ans and "a-facts" not in ans and 'class="a-mid"' not in ans:   # a-mid: "when is" series box
            problems.append("the question box found no quote to show")
        elif want == "wx" and "a-big" not in ans and "wx-temp" not in ans:
            problems.append("the weather box showed a message instead of a forecast: " + re.sub(r"<[^>]+>", " ", ans).strip()[:120])
    if case["places"] and 'class="places' not in places_h:
        problems.append("no list of nearby places")
    if not used:
        problems.append(NO_SOURCE)
    elif not top and not want and not (case["places"] and 'class="places' in places_h):
        problems.append("no results" if paid else
                        f"no results from the free sources ({', '.join(sorted(used)) or 'none answered'}); Brave or Mojeek would be needed")      # a near-me search is answered by the places list even when no web source has pages
    n = 5 if not paid else 3
    if case["top"] and top:
        hosts = [_host(r["url"]) for r in top[:n]]
        if not any(_match_domain(h, d) for h in hosts for d in case["top"]):
            problems.append(f"none of the top {n} is from an expected site ({', '.join(case['top'][:4])}{'…' if len(case['top']) > 4 else ''})")
    # Site-search pages must never sit above real pages.
    seen_real = 0
    for i, r in enumerate(top[:5]):
        if r.get("generated") and seen_real < min(3, sum(1 for x in top if not x.get("generated"))):
            problems.append(f"a link to another site's search page is at #{i + 1}: {r['title'][:80]}")
            break
        if not r.get("generated"):
            seen_real += 1
    # Off-topic results: nothing in the title or snippet matches the search's words (often a number or citation match).
    words = server.topic_words(case["q"])
    if words and not case["nav"] and not want:
        nums = set(re.findall(r"\d+", case["q"]))
        for i, r in enumerate(top[:5]):
            if set(r["sources"]) == {"school_index"}:
                continue        # a curated pick, matched on its own topic words
            if server.match_strength(words, r["title"], r["snippet"]) == 0:
                why = " (matched only a number)" if nums & set(re.findall(r"\d+", r["title"] + " " + r["snippet"])) else ""
                problems.append(f"#{i + 1} looks off topic{why}: {r['title'][:80]} ({_host(r['url'])})")
    if school:
        blocked = server.blocked_domains_for(cfg, band)
        for r in top:
            if server.host_blocked(r["url"], blocked):
                problems.append(f"a blocked site showed on a school address: {_host(r['url'])}")
    return problems, [{"title": r["title"][:100], "host": _host(r["url"]), "sources": sorted(set(r["sources"]))} for r in top[:5]], sorted(failed)


def _try_img(media, url, ua):
    try:
        return media.get_image(url, ua)
    except Exception:
        return None


def run_tab(server, cfg, case, band, school, safe, filt, paid):
    """Check one of the other tabs: it has results, they're about the search, and nothing mature shows on school addresses."""
    import media
    q, tab, problems, items = case["q"], case["tab"], [], []
    failed = []
    if tab in ("images", "videos", "audio"):
        items, failed = server.media_search(q, tab, 1, cfg, band, school, paid, safe)
        if filt:
            blocked = server.blocked_domains_for(cfg, band)
            items = [it for it in items if not server.host_blocked(it["page"], blocked)
                     and not server.blocked_word(it["title"] + " " + it.get("desc", ""), cfg["blocked_keywords"], cfg["protected_terms"])]
        rows = [{"title": it["title"], "url": it["page"], "text": it.get("desc", ""), "site": it.get("site", "")} for it in items]
    elif tab == "books":
        page = server.extra_tab_html(q, "books", cfg, 1, school, filt, safe)
        rows = [{"title": html.unescape(m), "url": "", "text": "", "site": ""} for m in re.findall(r'<h3 class="rt"><a [^>]*title="([^"]*)"', page)]
        if rows and "Read online" not in page:
            problems.append("no book has a Read online link")
        parts = [r["title"] for r in rows if re.search(r"(?i)/(?:chapter|introduction|preface|book|part)\b", r["title"])]
        if parts:      # Wikisource listed "Treasure Island (1909)/Chapter 31" as a book
            problems.append(f"single chapters listed as books, e.g. {parts[0][:80]}")
    elif tab == "news":     # more newsrooms + Wikipedia Current events; a common topic should never come up empty
        page = server.extra_tab_html(q, "news", cfg, 1, school, filt, safe)
        rows = [{"title": html.unescape(m), "url": "", "text": "", "site": ""} for m in re.findall(r'<h3 class="rt"><a [^>]*title="([^"]*)"', page)]
        if len(rows) < 5:
            problems.append(f"only {len(rows)} news stories")
        m = re.search(r"didn't answer this time \(([^)]*)\)", page)
        if m:
            failed = [x.strip() for x in m.group(1).split(",")]
    else:   # teach
        page = server.teacher_html(q, [])
        rows = [{"title": m, "url": "", "text": "", "site": ""} for m in re.findall(r"Search ([^<]+?) for “", page)]
        if len(rows) < 3:
            problems.append("fewer than 3 teaching collections offer a search link")
    if not rows:
        problems.append(f"no results on the {tab} tab")
    words = server.topic_words(q)
    if tab != "teach" and words and rows and not any(server.match_strength(words, r["title"], r["text"]) > 0 for r in rows[:5]):
        problems.append(f"none of the top 5 on the {tab} tab mention the search words")
    if tab == "images" and items:
        import concurrent.futures as cf
        thumbs = [it["thumb"] for it in items[:12] if it.get("thumb")]
        with cf.ThreadPoolExecutor(6) as ex:
            res = list(ex.map(lambda u: bool((lambda d: d and d[0])(_try_img(media, u, server.UA))), thumbs))
        bad = [_host(u) for u, ok_ in zip(thumbs, res) if not ok_]
        if len(bad) > 2:
            problems.append(f"{len(bad)} of the first {len(thumbs)} pictures didn't load (from {', '.join(sorted(set(bad)))})")
        pw = server.topic_words(server.media_query(q)) or words     # "wwe results": the pictures need only "wwe"
        off = [it["title"][:50] for it in items[:12] if server.match_strength(pw, it["title"], it.get("desc", "")) < (1.0 if len(pw) <= 2 else 0.67)]
        if len(off) > 3:
            problems.append(f"{len(off)} of the first 12 pictures don't match every word, e.g. {off[0]}")
    if school:
        for r in rows:
            if media.ARCHIVE_MATURE.search(r["title"] + " " + r["text"]):
                problems.append(f"a mature item showed on a school address: {r['title'][:80]}")
    top = [{"title": r["title"][:100], "host": r["site"] or _host(r["url"]), "sources": [tab]} for r in rows[:5]]
    return problems, top, sorted(failed)


ANSWER_NAMES = {"conv fx": "currency", "sc time": "time", "sc sun": "sunrise/sunset", "conv date": "date", "tool coin": "coin flip", "tool dice": "dice", "tool timer": "timer", "tool stopwatch": "stopwatch", "tool tip": "tip calculator", "tool color": "color picker", "tool wc": "word counter", "tool picker": "random picker", "tool randnum": "random number", "tool wclock": "world clock", "trans dict-tool": "dictionary box", "tool ptable": "periodic table", "study": "study help", "study practice": "practice problem", "study calc-compound": "compound interest calculator", "study calc-budget": "budget calculator", "skills": "Skills & Trades shelf", "sc element": "element", "dict words": "words (Datamuse)", "sc chem": "chemistry (PubChem)", "sc country": "country", "nodidyou": "no stray Did you mean", "quotes": "quotes (Wikiquote)", "nut": "nutrition", "wx": "weather", "calc": "calculator", "conv": "unit conversion", "dict": "dictionary", "quote": "quoted",
                "howto": "how-to steps or Stack Exchange", "didyou": '"Did you mean"', "health": "MedlinePlus health",
                "go": '"Go to" site link', "scores": "scores links", "compare": "side-by-side facts"}
_running = threading.Lock()
WEB_NEEDED = ("no results from the free sources", "no how-to steps", "no quoted answer box", "the question box found no quote")


def _read_json(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def _key(case_or_row):
    return (case_or_row["q"], case_or_row.get("band", ""), case_or_row.get("city", ""), case_or_row.get("tab", ""))


def failed_cases():
    """The searches that failed in the last report, so they can be checked again with Brave on."""
    refresh_cases()
    rep = last_report() or {}
    bad = {_key(r) for r in rep.get("rows", []) if not r.get("ok") and not r.get("skipped")}
    skip = {_key(r) for r in rep.get("rows", []) if r.get("skipped")}
    # Real failures first, then the searches skipped because the free web index didn't answer.
    return [i for i, c in enumerate(CASES) if _key(c) in bad] + [i for i, c in enumerate(CASES) if _key(c) in skip and _key(c) not in bad]


def recheck_counts():
    """(real failures, skipped) among the last report's searches that still exist, for the admin re-check button."""
    refresh_cases()
    rep = last_report() or {}
    have = {_key(c) for c in CASES}
    bad = {_key(r) for r in rep.get("rows", []) if not r.get("ok") and not r.get("skipped")} & have
    skip = {_key(r) for r in rep.get("rows", []) if r.get("skipped")} & have
    return len(bad), len(skip - bad)


def pick(full, mode=""):
    if mode == "failed":
        return failed_cases()[:QUICK_N], None
    if full:
        return list(range(len(CASES))), 0
    start = int(_read_json(STATE_PATH, {}).get("next", 0)) % len(CASES)
    idx = [(start + i) % len(CASES) for i in range(min(QUICK_N, len(CASES)))]
    return idx, (start + QUICK_N) % len(CASES)


MOJEEK_BUDGET = 20   # "all_mojeek" runs: at most this many searches re-checked with Mojeek (never Brave)


PREV_PATH = HERE / "data" / "searchtests-prev.json"   # the full run before the latest one, to compare with


def _is_full(rep):
    return "all searches" in (rep.get("mode") or "")


def compare(prev, rows):
    """What changed since the last full run: searches that newly fail, newly pass, or are new and failing."""
    before = {_key(r): r for r in prev.get("rows", [])}
    broken, fixed, new_bad = [], [], []
    for r in rows:
        if r.get("skipped"):
            continue
        b = before.get(_key(r))
        if b is None:
            if not r["ok"]:
                new_bad.append(r["q"])
        elif b.get("skipped"):
            continue
        elif b["ok"] and not r["ok"]:
            broken.append(r["q"])
        elif not b["ok"] and r["ok"]:
            fixed.append(r["q"])
    return {"since": prev.get("when", ""), "since_version": prev.get("version", ""),
            "broken": broken, "fixed": fixed, "new_failing": new_bad}


def changes_text(rep):
    ch = (rep or {}).get("changes")
    if not ch:
        return ""
    out = [f"Compared with the full run of {ch['since']} (version {ch['since_version']}): "
           f"{len(ch['broken'])} newly broken, {len(ch['fixed'])} newly fixed, {len(ch['new_failing'])} new tests failing."]
    if ch["broken"]:
        out.append("Newly broken: " + "; ".join(ch["broken"]))
    if ch["fixed"]:
        out.append("Newly fixed: " + "; ".join(ch["fixed"]))
    if ch["new_failing"]:
        out.append("New tests failing: " + "; ".join(ch["new_failing"]))
    return "\n".join(out)


def _own_marginalia_key(server):
    try:
        return server.optional_key("marginalia")
    except Exception:
        return ""


RECHECK_MAX = 30           # skipped searches tried again at the end of a full run
RECHECK_WAIT = 20 * 60     # at most this long waiting, in all, for Marginalia to finish resting


def recheck_skipped(server, cfg, rows, paid, log=print):
    """Marginalia's shared key is often busy, and each busy answer makes Wysp rest it for a while, so a whole
    stretch of searches gets skipped. At the end of a full run, try those searches again, one by one, each
    after Marginalia's rest is over. A search that passes now counts as passed; one that fails although
    Marginalia answered is a real failure. Returns {"tried", "passed", "failed"}."""
    import opensources
    todo = [r for r in rows if r.get("skipped")][:RECHECK_MAX]
    if not todo:
        return {}
    by_key = {_key(c): c for c in CASES}
    waited, out = 0.0, {"tried": 0, "passed": 0, "failed": 0}
    for r in todo:
        rest = opensources.marginalia_resting()
        if rest > 0:
            if waited + rest > RECHECK_WAIT:
                break
            time.sleep(rest + 1)
            waited += rest + 1
        case = by_key.get(_key(r))
        if not case:
            continue
        try:
            problems, top, failed = run_case(server, cfg, case, paid)
        except Exception as ex:
            problems, top, failed = [f"the search crashed ({type(ex).__name__}: {str(ex)[:100]})"], [], []
        out["tried"] += 1
        if "marginalia" in failed and problems and all(p.startswith(WEB_NEEDED) for p in problems):
            continue          # Marginalia was busy again: it stays skipped
        r.update(ok=not problems, skipped=False, problems=problems, top=top, rechecked=True)
        out["passed" if not problems else "failed"] += 1
        log(f"[recheck] {'PASS' if not problems else 'FAIL'}  {case['q']}")
        time.sleep(PAUSE)
    return out


NO_SOURCE = "no search source answered"
OUTAGE_MIN = 5             # this many searches with no source at all is Wysp's own trouble, not theirs
OUTAGE_WAIT = 60           # let it clear before trying them again
OUTAGE_RECHECK_MAX = 120


def recheck_outage(server, cfg, rows, paid, log=print):
    """Jan 1, 2027: for a stretch of the nightly run not one source was reached in time, so 95 healthy searches
    were listed as newly broken. Every one of those is tried once more at the end. The report always says it
    happened and when, also when they all pass the second time. Returns {} or what it found."""
    hit = [r for r in rows if NO_SOURCE in r["problems"]]
    if len(hit) < OUTAGE_MIN:
        return {}
    out = {"n": len(hit), "first": hit[0].get("at", ""), "last": hit[-1].get("at", ""), "tried": 0, "passed": 0}
    by_key = {_key(c): c for c in CASES}
    time.sleep(OUTAGE_WAIT)
    for r in hit[:OUTAGE_RECHECK_MAX]:
        case = by_key.get(_key(r))
        if not case:
            continue
        try:
            problems, top, failed = run_case(server, cfg, case, paid)
        except Exception as ex:
            problems, top, failed = [f"the search crashed ({type(ex).__name__}: {str(ex)[:100]})"], [], []
        skipped = bool(problems and "marginalia" in failed and all(p.startswith(WEB_NEEDED) for p in problems))
        out["tried"] += 1
        out["passed"] += not problems
        r.update(ok=not problems, skipped=skipped, problems=problems, top=top, rechecked=True)
        log(f"[outage recheck] {'PASS' if not problems else 'SKIP' if skipped else 'FAIL'}  {case['q']}")
        time.sleep(PAUSE * 3)
    return out


def run(full=False, log=print, mode="", auto=False):
    """Run the tests and save the report. Returns the report, or None if a run is already going."""
    if not _running.acquire(blocking=False):
        return None
    refresh_cases()
    try:
        main = sys.modules.get("__main__")
        if main is not None and hasattr(main, "blended_search"):
            server = main           # running inside the Wysp server (the admin button)
        else:
            sys.path.insert(0, str(HERE))
            import server
        cfg = server.load_config()
        getattr(server, "SOURCE_ERRORS", {}).clear()
        import opensources
        marg0 = dict(opensources.MARG_STATS)
        paid = not full
        mojeek_left = MOJEEK_BUDGET if full and mode == "all_mojeek" and "mojeek" in cfg.get("sources", []) else 0
        cfg_mojeek = dict(cfg, sources=[s for s in cfg.get("sources", []) if s != "brave"])
        used_mojeek = 0
        idx, nxt = pick(full, mode)
        if not idx:
            return None
        started = time.time()
        rows, sources_down = [], {}
        for k, i in enumerate(idx):
            case = CASES[i]
            try:
                problems, top, failed = run_case(server, cfg, case, paid)
            except Exception as ex:
                problems, top, failed = [f"the search crashed ({type(ex).__name__}: {str(ex)[:100]})"], [], []
            web_only = bool(problems) and all(p.startswith(WEB_NEEDED) for p in problems)
            if full and web_only and mojeek_left > 0:
                # The free sources had no ordinary web pages for this one: check it once with Mojeek (Brave stays off).
                mojeek_left -= 1
                used_mojeek += 1
                try:
                    problems, top, failed2 = run_case(server, cfg_mojeek, case, True)
                    failed = [f for f in failed if f in failed2]
                    problems = [p + " (also checked with Mojeek)" for p in problems]
                except Exception as ex:
                    problems = problems + [f"the Mojeek check crashed ({type(ex).__name__})"]
                web_only = False if not problems else web_only
            for f in failed:
                f = server.SOURCE_LABELS.get(f, f)
                sources_down[f] = sources_down.get(f, 0) + 1
            # Free-only runs: when the free web index (Marginalia) didn't answer, searches that need ordinary web pages
            # can't pass, and that says nothing about Wysp. Mark them skipped so the report shows real problems.
            skipped = bool(full and problems and "marginalia" in failed and "(also checked with Mojeek)" not in problems[0]
                           and all(p.startswith(WEB_NEEDED) for p in problems))
            rows.append({"q": case["q"], "cat": case["cat"], "band": case["band"], "city": case["city"], "tab": case.get("tab", ""),
                         "ok": not problems, "skipped": skipped, "problems": problems, "top": top,
                         "at": time.strftime("%H:%M", time.gmtime())})
            log(f"[{k + 1}/{len(idx)}] {'PASS' if not problems else 'FAIL'}  {case['q']}" + ("".join(f"\n        - {p}" for p in problems)))
            _write_progress(k + 1, len(idx))
            time.sleep(PAUSE * (3 if full else 1))     # a full run is long: go gently on Wikipedia and the other free sources
        outage = recheck_outage(server, cfg, rows, paid, log) if full else {}
        rechecked = recheck_skipped(server, cfg, rows, paid, log) if full else {}
        report = {"when": time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime()), "version": server.WYSP_VERSION,
                  "mode": (f"all searches, free sources, with {used_mojeek} of up to {MOJEEK_BUDGET} web checks done with Mojeek" if full and mode == "all_mojeek" else
                           "all searches, free sources only (no Brave or Mojeek)" if full else
                           f"last run's failures again, {len(idx)} searches with Brave on" if mode == "failed" else
                           f"quick, {len(idx)} searches with every source"),
                  "seconds": round(time.time() - started), "total": sum(not r.get("skipped") for r in rows),
                  "passed": sum(r["ok"] for r in rows), "skipped": sum(bool(r.get("skipped")) for r in rows),
                  "sources_down": sources_down, "rows": rows, "rechecked": rechecked, "outage": outage,
                  "marginalia": dict({k: opensources.MARG_STATS[k] - marg0.get(k, 0) for k in opensources.MARG_STATS},
                                     own_key=bool(_own_marginalia_key(server))),
                  "source_errors": {server.SOURCE_LABELS.get(k, k): v for k, v in getattr(server, "SOURCE_ERRORS", {}).items()}}
        if auto:
            report["mode"] = "nightly: " + report["mode"]
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        # Keep the last full run, and say what broke or got fixed since then.
        cur = last_report()
        if cur and _is_full(cur):
            PREV_PATH.write_text(json.dumps(cur, indent=1))
        if full:
            prev = _read_json(PREV_PATH, None)
            if prev and _is_full(prev):
                report["changes"] = compare(prev, rows)
        REPORT_PATH.write_text(json.dumps(report, indent=1))
        if nxt is not None and not full:
            STATE_PATH.write_text(json.dumps({"next": nxt}))
        return report
    finally:
        _write_progress(0, 0)
        _running.release()


_progress = {"done": 0, "of": 0}


def _write_progress(done, of):
    _progress.update(done=done, of=of)


def running():
    return _running.locked(), dict(_progress)


def last_report():
    return _read_json(REPORT_PATH, None)


def report_text(rep):
    """The failures as plain text, ready to copy and send back."""
    if not rep:
        return ""
    out = [f"Wysp search tests, {rep['when']}, version {rep['version']}, {rep['mode']}: {rep['passed']} of {rep['total']} passed."]
    og = rep.get("outage") or {}
    if og:
        out.append(f"WYSP TROUBLE: {og['n']} searches got no source at all between {og['first']} and {og['last']} UTC, so Wysp itself was "
                   f"overloaded or offline then (visitors would have noticed too). Tried {og['tried']} of them again after the run: {og['passed']} passed.")
    if rep.get("changes"):
        out.append(changes_text(rep))
    if rep.get("skipped"):
        out.append(f"Skipped {rep['skipped']} that need ordinary web pages, because Marginalia (the free web index) didn't answer: "
                   + "; ".join(r["q"] for r in rep["rows"] if r.get("skipped")))
    rc = rep.get("rechecked") or {}
    if rc.get("tried"):
        out.append(f"Tried {rc['tried']} skipped searches again at the end, after Marginalia's rest: {rc['passed']} passed, "
                   f"{rc['failed']} failed with Marginalia answering, {rc['tried'] - rc['passed'] - rc['failed']} still skipped (busy again).")
    mg = rep.get("marginalia") or {}
    if any(mg.get(k) for k in ("ok", "busy", "errors", "resting")):
        out.append(f"Marginalia during the run: answered {mg.get('ok', 0)}x, said it was busy {mg.get('busy', 0)}x, other errors "
                   f"{mg.get('errors', 0)}x, skipped while resting {mg.get('resting', 0)}x."
                   + ("" if mg.get("own_key") else " Busy answers come from the shared \u201cpublic\u201d key; a free key of Wysp's own "
                      "(pasted under API keys) would stop most of them."))
    if rep.get("sources_down"):
        errs = rep.get("source_errors") or {}
        out.append("Sources that didn't answer: " + ", ".join(f"{k} ({v}x" + (f", last: {errs[k]}" if errs.get(k) else "") + ")"
                                                               for k, v in rep["sources_down"].items()))
    for r in rep["rows"]:
        if r["ok"] or r.get("skipped"):
            continue
        where = f" [{r['band']}]" if r.get("band") else ""
        where += f" [ZIP {r['city']}]" if r.get("city") else ""
        out.append(f"\nFAIL: {r['q']}{where} ({r['cat']})")
        out += [f"  - {p}" for p in r["problems"]]
        out += [f"  {i + 1}. {t['title']} ({t['host']}, {'/'.join(t['sources'])})" for i, t in enumerate(r["top"][:3])]
    hidden = tryask_hidden_text()
    if hidden:
        out.append(hidden)
    return "\n".join(out)


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    full = "--all" in sys.argv or "--mojeek" in sys.argv
    mode = "failed" if "--failed" in sys.argv else "all_mojeek" if "--mojeek" in sys.argv else ""
    print(f"Running {'all ' + str(len(CASES)) + ' searches (free sources only)' if full else 'the last failures again with Brave on' if mode == 'failed' else str(QUICK_N) + ' searches (every source)'}. This takes a few minutes.\n")
    rep = run(full, mode=mode)
    if rep is None:
        sys.exit("Nothing to run: either a test run is already going, or the last report had no failures.")
    print("\n" + report_text(rep))
    print(f"\nThe report is also on the admin page, under Search tests.")
