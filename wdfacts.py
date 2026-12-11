"""Wysp's own "Did you know?" facts, written by code from Wikidata's open data.

No AI and nothing copied: each fact is one of our own sentence templates with
numbers, names and dates filled in from Wikidata (CC0 public-domain data), and
each one links to the Wikidata item it came from. The item list below is chosen
by hand to stay family friendly, and every finished sentence also passes the
same word filters as "On this day".

The facts are rebuilt once a week in the background and saved to
data/wdfacts.json, so a visitor never waits for Wikidata.
"""
import json
import re
import sys
import threading
import time

import answers

# (Wikipedia title, kind, the name to use in the sentence)
ITEMS = [
    # mountains: elevation
    ("Mount Everest", "mountain", "Mount Everest"), ("K2", "mountain", "K2"), ("Denali", "mountain", "Denali"),
    ("Mount Kilimanjaro", "mountain", "Mount Kilimanjaro"), ("Mont Blanc", "mountain", "Mont Blanc"),
    ("Mount Fuji", "mountain", "Mount Fuji"), ("Aconcagua", "mountain", "Aconcagua"), ("Mount Whitney", "mountain", "Mount Whitney"),
    ("Pikes Peak", "mountain", "Pikes Peak"), ("Mount Rainier", "mountain", "Mount Rainier"), ("Matterhorn", "mountain", "the Matterhorn"),
    ("Mauna Kea", "mountain", "Mauna Kea"),
    # rivers: length
    ("Nile", "river", "the Nile"), ("Amazon River", "river", "the Amazon River"), ("Mississippi River", "river", "the Mississippi River"),
    ("Missouri River", "river", "the Missouri River"), ("Yangtze", "river", "the Yangtze"), ("Danube", "river", "the Danube"),
    ("Thames", "river", "the River Thames"), ("Colorado River", "river", "the Colorado River"), ("Rio Grande", "river", "the Rio Grande"),
    ("Ohio River", "river", "the Ohio River"), ("Susquehanna River", "river", "the Susquehanna River"), ("Hudson River", "river", "the Hudson River"),
    # lakes: depth
    ("Lake Baikal", "lake", "Lake Baikal"), ("Lake Superior", "lake", "Lake Superior"), ("Lake Tahoe", "lake", "Lake Tahoe"),
    ("Crater Lake", "lake", "Crater Lake"), ("Lake Michigan", "lake", "Lake Michigan"), ("Lake Tanganyika", "lake", "Lake Tanganyika"),
    ("Loch Ness", "lake", "Loch Ness"), ("Great Salt Lake", "lake", "the Great Salt Lake"),
    # towers and buildings: height and year
    ("Eiffel Tower", "tower", "the Eiffel Tower"), ("Statue of Liberty", "tower", "the Statue of Liberty"),
    ("Empire State Building", "tower", "the Empire State Building"), ("Burj Khalifa", "tower", "the Burj Khalifa"),
    ("Space Needle", "tower", "the Space Needle"), ("Washington Monument", "tower", "the Washington Monument"),
    ("Gateway Arch", "tower", "the Gateway Arch"), ("CN Tower", "tower", "the CN Tower"), ("Leaning Tower of Pisa", "tower", "the Leaning Tower of Pisa"),
    ("Big Ben", "tower", "Big Ben's tower"), ("Tokyo Skytree", "tower", "Tokyo Skytree"),
    # bridges: length and year opened
    ("Golden Gate Bridge", "bridge", "the Golden Gate Bridge"), ("Brooklyn Bridge", "bridge", "the Brooklyn Bridge"),
    ("Tower Bridge", "bridge", "Tower Bridge"), ("Mackinac Bridge", "bridge", "the Mackinac Bridge"),
    ("Sydney Harbour Bridge", "bridge", "the Sydney Harbour Bridge"),
    # inventions: inventor and year
    ("Telephone", "invention", "the telephone"), ("Phonograph", "invention", "the phonograph"), ("Light bulb", "invention", "the light bulb"),
    ("Telescope", "invention", "the telescope"), ("Printing press", "invention", "the printing press"),
    ("Bicycle", "invention", "the bicycle"), ("Crayon", "invention", "the crayon"), ("Velcro", "invention", "Velcro"),
    ("Slinky", "invention", "the Slinky"), ("Frisbee", "invention", "the Frisbee"), ("Stethoscope", "invention", "the stethoscope"),
    ("World Wide Web", "invention", "the World Wide Web"), ("Braille", "invention", "braille"), ("Basketball", "invention", "basketball"),
    # paintings: artist and year
    ("Mona Lisa", "painting", "the Mona Lisa"), ("The Starry Night", "painting", "The Starry Night"),
    ("Girl with a Pearl Earring", "painting", "Girl with a Pearl Earring"), ("The Great Wave off Kanagawa", "painting", "The Great Wave off Kanagawa"),
    ("Water Lilies (Monet series)", "painting", "the Water Lilies paintings"), ("A Sunday Afternoon on the Island of La Grande Jatte", "painting", "A Sunday Afternoon on the Island of La Grande Jatte"),
    ("Sunflowers (Van Gogh series)", "painting", "the Sunflowers paintings"), ("American Gothic", "painting", "American Gothic"),
    ("Nighthawks (Hopper)", "painting", "Nighthawks"), ("The Birth of Venus", "painting", "The Birth of Venus"),
    # books: author and year
    ("Charlotte's Web", "book", "Charlotte's Web"), ("Where the Wild Things Are", "book", "Where the Wild Things Are"),
    ("The Cat in the Hat", "book", "The Cat in the Hat"), ("Alice's Adventures in Wonderland", "book", "Alice's Adventures in Wonderland"),
    ("The Wonderful Wizard of Oz", "book", "The Wonderful Wizard of Oz"), ("Little Women", "book", "Little Women"),
    ("The Hobbit", "book", "The Hobbit"), ("A Wrinkle in Time", "book", "A Wrinkle in Time"),
    ("The Very Hungry Caterpillar", "book", "The Very Hungry Caterpillar"), ("Goodnight Moon", "book", "Goodnight Moon"),
    ("The Secret Garden", "book", "The Secret Garden"), ("Winnie-the-Pooh (book)", "book", "Winnie-the-Pooh"),
    ("Anne of Green Gables", "book", "Anne of Green Gables"), ("Treasure Island", "book", "Treasure Island"),
    ("Pride and Prejudice", "book", "Pride and Prejudice"), ("The Lion, the Witch and the Wardrobe", "book", "The Lion, the Witch and the Wardrobe"),
    # elements: symbol and atomic number
    *[(n, "element", n.split(" ")[0].lower()) for n in [
        "Hydrogen", "Helium", "Carbon", "Nitrogen", "Oxygen", "Neon", "Sodium", "Aluminium", "Silicon", "Iron", "Copper",
        "Silver", "Gold", "Tin", "Lead", "Mercury (element)", "Calcium", "Potassium", "Tungsten", "Zinc", "Titanium", "Uranium"]],
    # planets and dwarf planets: a year in Earth days
    ("Mercury (planet)", "planet", "Mercury"), ("Venus", "planet", "Venus"), ("Mars", "planet", "Mars"), ("Jupiter", "planet", "Jupiter"),
    ("Saturn", "planet", "Saturn"), ("Uranus", "planet", "Uranus"), ("Neptune", "planet", "Neptune"), ("Pluto", "planet", "Pluto"),
    # countries: capital
    *[(n, "country", n) for n in [
        "Canada", "Mexico", "Brazil", "Argentina", "Peru", "Australia", "New Zealand", "Japan", "South Korea", "India", "Egypt",
        "Kenya", "Nigeria", "Ghana", "Morocco", "France", "Germany", "Italy", "Spain", "Portugal", "Norway", "Sweden", "Finland",
        "Iceland", "Ireland", "Poland", "Greece", "Turkey", "Vietnam", "Thailand", "Indonesia", "Philippines", "Chile", "Colombia"]],
    # space missions: launch date
    ("Voyager 1", "mission", "Voyager 1"), ("Voyager 2", "mission", "Voyager 2"), ("Hubble Space Telescope", "mission", "the Hubble Space Telescope"),
    ("James Webb Space Telescope", "mission", "the James Webb Space Telescope"), ("New Horizons", "mission", "New Horizons"),
    ("Sputnik 1", "mission", "Sputnik 1"), ("Perseverance (rover)", "mission", "the Perseverance rover"), ("Curiosity (rover)", "mission", "the Curiosity rover"),
    ("Cassini–Huygens", "mission", "the Cassini spacecraft"), ("Juno (spacecraft)", "mission", "the Juno spacecraft"),
]

PROPS = {
    "mountain": [("P2044", "Elevation")],
    "river": [("P2043", "Length")],
    "lake": [("P4511", "Depth")],
    "tower": [("P2048", "Height"), ("P571", "Built"), ("P1619", "Opened")],
    "bridge": [("P2043", "Length"), ("P1619", "Opened"), ("P571", "Built")],
    "invention": [("P61", "Inventor"), ("P575", "Year")],
    "painting": [("P170", "Artist"), ("P571", "Year")],
    "book": [("P50", "Author"), ("P577", "Published")],
    "element": [("P246", "Symbol"), ("P1086", "Number")],
    "planet": [("P2146", "Orbit")],
    "country": [("P36", "Capital")],
    "mission": [("P619", "Launched")],
}

_UNITS = {"m": ("meters", "feet", 3.28084), "km": ("kilometers", "miles", 0.621371)}


def _measure(v):
    """'8,849 m' -> '8,849 meters (29,032 feet)'. Anything else -> ""."""
    m = re.fullmatch(r"([\d,.]+) (m|km)", v or "")
    if not m:
        return ""
    n = float(m.group(1).replace(",", ""))
    name, other, k = _UNITS[m.group(2)]
    fmt = lambda x: f"{x:,.0f}" if x >= 10 else f"{x:,.1f}".rstrip("0").rstrip(".")
    return f"{fmt(n)} {name} ({fmt(n * k)} {other})"


def _year(v):
    m = re.search(r"(\d{3,4})( BC)?$", v or "")
    return (m.group(1) + (m.group(2) or "")) if m else ""


def _names(v):
    parts = [p.strip() for p in (v or "").split(", ") if p.strip()]
    if not parts or len(parts) > 2:
        return ""
    return " and ".join(parts)


def _cap(s):
    return s[:1].upper() + s[1:]


def sentence(kind, name, vals):
    """Our own sentence for one item, or "" when a needed value is missing."""
    g = vals.get
    if kind == "mountain" and _measure(g("Elevation")):
        return f"{_cap(name)} rises {_measure(g('Elevation'))} above sea level."
    if kind == "river" and _measure(g("Length")):
        return f"{_cap(name)} runs for about {_measure(g('Length'))} from its source to its mouth."
    if kind == "lake" and _measure(g("Depth")):
        return f"At its deepest point, {name} goes down {_measure(g('Depth'))}."
    if kind == "tower" and _measure(g("Height")):
        y = _year(g("Opened")) or _year(g("Built"))
        return f"{_cap(name)} stands {_measure(g('Height'))} tall" + (f" and was finished in {y}." if y else ".")
    if kind == "bridge" and _measure(g("Length")) and (_year(g("Opened")) or _year(g("Built"))):
        return f"{_cap(name)} opened in {_year(g('Opened')) or _year(g('Built'))}. From end to end it measures {_measure(g('Length'))}."
    if kind == "invention" and _names(g("Inventor")):
        y = _year(g("Year"))
        return f"{_cap(name)} was invented by {_names(g('Inventor'))}" + (f" in {y}." if y else ".")
    if kind == "painting" and _names(g("Artist")) and _year(g("Year")):
        return f"{_names(g('Artist'))} painted {name} around {_year(g('Year'))}."
    if kind == "book" and _names(g("Author")) and _year(g("Published")):
        return f"{_names(g('Author'))} wrote {name}, which first came out in {_year(g('Published'))}."
    if kind == "element" and g("Symbol") and re.fullmatch(r"\d{1,3}", g("Number") or ""):
        return f"The chemical symbol for {name} is {g('Symbol')}, and it is number {g('Number')} on the periodic table."
    if kind == "planet":
        m = re.match(r"([\d,.]+)", g("Orbit") or "")
        if m:
            d = float(m.group(1).replace(",", ""))
            if d > 1000:
                return f"One trip around the Sun takes {name} about {d / 365.25:,.0f} Earth years ({d:,.0f} Earth days)."
            return f"One trip around the Sun takes {name} about {d:,.0f} Earth days."
    if kind == "country" and _names(g("Capital")) and " and " not in _names(g("Capital")):
        return f"The capital city of {name} is {g('Capital')}."
    if kind == "mission" and re.search(r"[A-Z][a-z]+ \d{1,2}, \d{4}", g("Launched") or ""):
        return f"{_cap(name)} was launched on {g('Launched')}."
    return ""


def build(ua, ok=lambda text: True, pause=0.3):
    """Every fact we can write, as facts.json-style entries."""
    out = []
    for title, kind, name in ITEMS:
        try:
            qid = answers.wikidata_id(title, "en", ua)
            if not qid:
                continue
            vals = {label: text for label, text, _ in answers.wikidata_facts(qid, ua, PROPS[kind], limit=6)}
        except Exception as ex:
            print(f"wdfacts: {title} failed ({type(ex).__name__})", file=sys.stderr, flush=True)
            continue
        text = sentence(kind, name, vals)
        if text and ok(text):
            out.append({"fact": text, "topic": title.split(" (")[0], "source": "Wikidata",
                        "url": f"https://www.wikidata.org/wiki/{qid}", "own": True, "kind": kind})
        time.sleep(pause)
    return out


def load(path):
    try:
        d = json.loads(path.read_text())
        return d.get("facts", []) if isinstance(d, dict) else []
    except (OSError, ValueError):
        return []


def keep_fresh(path, ua, ok, days=7):
    """Rebuild data/wdfacts.json when it is missing or a week old. Runs forever in a background thread."""
    while True:
        try:
            age = time.time() - path.stat().st_mtime if path.exists() else 1e12
            if age > days * 86400 or not load(path):
                facts = build(ua, ok)
                if len(facts) >= 10:          # a half-failed run keeps the old file
                    path.parent.mkdir(parents=True, exist_ok=True)
                    tmp = path.with_suffix(".tmp")
                    tmp.write_text(json.dumps({"built": time.strftime("%Y-%m-%d"), "facts": facts}, indent=1))
                    tmp.replace(path)
                    print(f"wdfacts: wrote {len(facts)} facts", file=sys.stderr, flush=True)
        except Exception as ex:
            print(f"wdfacts: rebuild failed ({type(ex).__name__})", file=sys.stderr, flush=True)
        time.sleep(6 * 3600)


def start(path, ua, ok):
    threading.Thread(target=keep_fresh, args=(path, ua, ok), daemon=True).start()
