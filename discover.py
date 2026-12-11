"""Discover: what the News, Books and Scholar tabs show before you search.

No AI and no personal picks. The feed is the same for everyone on the same
day; it's chosen by the calendar and by rotating through public sources, never
by what people click. Each item is labeled with its source. School addresses
for younger students put children's sources first and leave out mature items.
"""
import concurrent.futures as cf
import datetime as dt
import re

import answers

# --------------------------------------------------------------- news ----
# kids=True: written for young readers, shown first (and only these on k5).
NEWS_FEEDS = [
    {"name": "Science News Explores", "url": "https://www.snexplores.org/feed", "kids": True},
    {"name": "NASA", "url": "https://www.nasa.gov/news-release/feed/", "kids": True},
    {"name": "NASA Image of the Day", "url": "https://www.nasa.gov/feeds/iotd-feed/", "kids": True},
    {"name": "Smithsonian Magazine", "url": "https://www.smithsonianmag.com/rss/science-nature/", "kids": True},
    {"name": "NPR Science", "url": "https://feeds.npr.org/1007/rss.xml", "kids": False},
    {"name": "Science News", "url": "https://www.sciencenews.org/feed", "kids": False},
    {"name": "BBC Science", "url": "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml", "kids": False},
    {"name": "PBS NewsHour Science", "url": "https://www.pbs.org/newshour/feeds/rss/science", "kids": False},
]


def news(ua, band, ok, today, per_source=3, limit=15):
    """The newest few stories from each source, taken in turn so no source crowds out the rest.
    The starting source rotates by day."""
    feeds = NEWS_FEEDS
    if band == "k5":
        feeds = [f for f in feeds if f["kids"]]
    elif band == "6-8":
        feeds = [f for f in feeds if f["kids"]] + [f for f in feeds if not f["kids"]]
    else:
        start = today.toordinal() % len(feeds)
        feeds = feeds[start:] + feeds[:start]
    lists = []
    got = {f["name"]: _pool.submit(_try, answers._feed, f["url"], f["name"], ua) for f in feeds}
    for f in feeds:
        items = got[f["name"]].result()
        if not items:
            continue                      # Discover stays quiet about a missing source
        items = sorted(items, key=lambda it: it["when"] or dt.datetime.min, reverse=True)
        lists.append([it for it in items if ok(it["title"] + " " + it["desc"])][:per_source])
    out, seen = [], set()
    for i in range(per_source):
        for lst in lists:
            if i < len(lst) and lst[i]["url"] not in seen:
                seen.add(lst[i]["url"])
                out.append(lst[i])
    return out[:limit]


# -------------------------------------------------------------- books ----
# Authors with free books, by birthday (month, day). Books are looked up on Project Gutenberg.
AUTHORS = [
    ((1, 12), "Jack London"), ((1, 19), "Edgar Allan Poe"), ((1, 24), "Edith Wharton"), ((1, 27), "Lewis Carroll"),
    ((2, 7), "Charles Dickens"), ((2, 8), "Jules Verne"), ((2, 8), "Kate Chopin"), ((2, 12), "Charles Darwin"),
    ((2, 14), "Frederick Douglass"), ((2, 26), "Victor Hugo"), ((2, 27), "Henry Wadsworth Longfellow"),
    ((3, 8), "Kenneth Grahame"), ((3, 30), "Anna Sewell"), ((4, 2), "Hans Christian Andersen"),
    ((4, 3), "Washington Irving"), ((4, 21), "Charlotte Brontë"), ((4, 23), "William Shakespeare"),
    ((5, 9), "J. M. Barrie"), ((5, 12), "Edward Lear"), ((5, 15), "L. Frank Baum"), ((5, 22), "Arthur Conan Doyle"),
    ((5, 25), "Ralph Waldo Emerson"), ((5, 31), "Walt Whitman"), ((6, 2), "Thomas Hardy"),
    ((6, 14), "Harriet Beecher Stowe"), ((7, 3), "Charlotte Perkins Gilman"), ((7, 4), "Nathaniel Hawthorne"),
    ((7, 12), "Henry David Thoreau"), ((7, 24), "Alexandre Dumas"), ((7, 28), "Beatrix Potter"),
    ((7, 30), "Emily Brontë"), ((8, 1), "Herman Melville"), ((8, 30), "Mary Shelley"), ((9, 9), "Leo Tolstoy"),
    ((9, 21), "H. G. Wells"), ((10, 16), "Oscar Wilde"), ((11, 8), "Bram Stoker"), ((11, 11), "Fyodor Dostoyevsky"),
    ((11, 13), "Robert Louis Stevenson"), ((11, 22), "George Eliot"), ((11, 24), "Frances Hodgson Burnett"),
    ((11, 29), "Louisa May Alcott"), ((11, 30), "Mark Twain"), ((11, 30), "Jonathan Swift"),
    ((11, 30), "L. M. Montgomery"), ((12, 10), "Emily Dickinson"), ((12, 16), "Jane Austen"),
    ((12, 30), "Rudyard Kipling"),
]
# Gutenberg "topic" searches for each month (matched against subjects and bookshelves).
SEASONS = {
    1: ("Winter", "winter"), 2: ("Love stories and poems", "love"), 3: ("Gardens and spring", "gardening"),
    4: ("Poetry month", "poetry"), 5: ("Nature", "nature"), 6: ("Summer adventures", "adventure"),
    7: ("Sea stories", "sea stories"), 8: ("Travel", "travel"), 9: ("Back to school", "school"),
    10: ("Ghost stories", "ghost stories"), 11: ("Harvest and history", "history"), 12: ("Christmas and winter tales", "christmas"),
}
# Kept out of the popular list unless SafeSearch is off.
MATURE_SUBJECTS = re.compile(r"\b(sex|erotic|kama|obscen|pornograph)", re.I)


def birthdays_near(today, days=3):
    """Authors born within a few days of today, nearest first; if none, the next one coming up."""
    def gap(md):
        d = dt.date(today.year, md[0], md[1]) if not (md == (2, 29)) else dt.date(today.year, 3, 1)
        g = (d - today).days
        return g + 365 if g < -days else g
    near = sorted(((gap(md), md, name) for md, name in AUTHORS), key=lambda x: abs(x[0]) if abs(x[0]) <= days else 1000 + x[0])
    pick = [x for x in near if abs(x[0]) <= days]
    return (pick or near[:1])[:3]


_pool = cf.ThreadPoolExecutor(max_workers=8)


def _try(fn, *a, **k):
    try:
        return fn(*a, **k)
    except Exception:
        return []


def books(ua, band, ok, today, safe="strict"):
    """Sections: authors' birthdays, the season, and popular free classics.
    All the catalog calls run at once, and covers come from Open Library."""
    kids = band in ("k5", "6-8")
    keep = lambda b: ok(b["title"] + " " + b["subjects"]) and (safe == "off" or not MATURE_SUBJECTS.search(b["subjects"]))
    label, topic = SEASONS[today.month]
    page = today.toordinal() % 4 + 1          # a different slice of the most-read list each day
    born = birthdays_near(today)
    f_born = [_pool.submit(_try, answers.gutenberg, name, 1, ua) for _, _, name in born]
    f_season = _pool.submit(_try, answers.gutenberg, "", 1, ua, topic=("children " + topic) if kids else topic)
    f_season2 = _pool.submit(_try, answers.gutenberg, "", 1, ua, topic=topic) if kids else None
    f_pop = _pool.submit(_try, answers.gutenberg, "", page, ua, topic="children" if kids else "")
    sections = []
    for (gap, (m, d), name), f in zip(born, f_born):
        found = [b for b in f.result() if keep(b) and any(name.split()[-1].lower() in a.lower() for a in b["authors"])]
        if found:
            when = "today" if gap == 0 else dt.date(2000, m, d).strftime("%B %-d")
            sections.append({"title": f"Born {when}: {name}", "short": f"Born {when}", "items": found[:4]})
    season = [b for b in f_season.result() if keep(b)]
    if kids and len(season) < 3:
        season = [b for b in f_season2.result() if keep(b)]
    if season:
        sections.append({"title": label, "short": label, "items": season[:6]})
    pop = [b for b in f_pop.result() if keep(b)]
    if pop:
        sections.append({"title": "Popular free classics" if not kids else "Popular free books for young readers",
                         "short": "Popular", "items": pop[:6]})
    # Covers: Open Library's, looked up by title and author (cached for a month); Gutenberg's as a fallback.
    every = [b for s in sections for b in s["items"]]
    covers = [_pool.submit(_try, answers.ol_cover, b["title"].split(";")[0].split(":")[0], (b["authors"] or [""])[0], ua) for b in every]
    for b, f in zip(every, covers):
        try:
            c = f.result(timeout=10)
        except Exception:
            c = ""
        b["cover"] = c or b.get("cover", "")
    return sections


# ------------------------------------------------------------ scholar ----
TOPICS = ["coral reefs", "black holes", "honey bees", "renewable energy", "dinosaurs", "volcanoes", "sleep",
          "ocean plastic", "exoplanets", "bird migration", "earthquakes", "reading instruction", "rainforests",
          "vaccines", "Mars exploration", "climate change", "robotics", "ancient Egypt", "nutrition", "whales",
          "quantum computing", "glaciers", "antibiotic resistance", "photosynthesis"]


def scholar(ua, band, ok, today, n_topics=3):
    """A few topics a day, in turn. For each, the most cited papers of the last two years."""
    start = (today.toordinal() * n_topics) % len(TOPICS)
    picks = [TOPICS[(start + i) % len(TOPICS)] for i in range(n_topics)]
    since = (today - dt.timedelta(days=730)).isoformat()
    sections = []
    got = [_pool.submit(_try, answers.scholar, t, 1, ua, since=since, per_page=6) for t in picks]
    for t, f in zip(picks, got):
        papers = [p for p in f.result() if ok(p["title"] + " " + p["abstract"])]
        if papers:
            sections.append({"title": t[:1].upper() + t[1:], "topic": t, "items": papers[:4]})
    return sections


# ---------------------------------------------- images, videos, audio ----
# Rotating, on-brand topics: space, Earth and nature, science and technology.
SPACE_TOPICS = ["James Webb", "Hubble", "aurora", "Mars", "Earth from space", "Moon", "Jupiter", "nebula", "Artemis",
                "galaxy", "solar eclipse", "Saturn", "International Space Station", "comet"]
NATURE_TOPICS = ["coral reef", "rainforest", "hummingbird", "wildflowers", "butterfly", "glacier", "volcano", "sea turtle",
                 "owl", "mushrooms", "desert", "whale", "fox", "waterfall", "frog", "honeybee"]
TECH_TOPICS = ["rocket launch", "robot", "telescope", "microscope", "solar panels", "wind turbine", "laboratory",
               "satellite", "3D printing", "electric car"]
SOUND_TOPICS = ["birdsong", "rain", "ocean waves", "thunder", "whale song", "forest", "frogs", "river"]
PODCAST_FEEDS = [
    {"name": "NPR Short Wave", "url": "https://feeds.npr.org/510351/podcast.xml", "kids": True},
    {"name": "NASA Houston We Have a Podcast", "url": "https://www.nasa.gov/feeds/podcasts/houston-we-have-a-podcast", "kids": True},
]
MATURE_MEDIA = re.compile(r"\b(sex|sexual|nude|nudity|erotic|horror|gore|murder|drugs?|exploitation)\b", re.I)


def _pick(lst, today, k=0):
    return lst[(today.toordinal() + k) % len(lst)]


def _media_ok(ok, safe):
    return lambda it: ok(it["title"] + " " + it.get("desc", "")) and (safe == "off" or not MATURE_MEDIA.search(it["title"] + " " + it.get("desc", "")))


def images(ua, band, ok, today, safe="strict"):
    """New pictures: NASA's newest for the day's space topic, Openverse nature photos, and NASA science and technology."""
    import media
    keep = _media_ok(ok, safe)
    space, nature, tech = _pick(SPACE_TOPICS, today), _pick(NATURE_TOPICS, today), _pick(TECH_TOPICS, today)
    year = today.year - 1
    jobs = [("New from space", "Space", space, _pool.submit(_try, media._nasa, space, 1, "image", ua, year)),
            ("Nature", "Nature", nature, _pool.submit(_try, media.img_openverse, nature, 1, ua, safe)),
            ("Science and technology", "Science & tech", tech, _pool.submit(_try, media._nasa, tech, 1, "image", ua, year))]
    sections = []
    for title, short, topic, f in jobs:
        items = [it for it in f.result() if it.get("thumb") and keep(it)]
        if items:
            sections.append({"title": f"{title}: {topic}", "short": short, "topic": topic, "items": items[:8]})
    return sections


def videos(ua, band, ok, today, safe="strict"):
    """New NASA videos for the day's topics, and classic educational films the Internet Archive added lately."""
    import media
    keep = _media_ok(ok, safe)
    space, tech = _pick(SPACE_TOPICS, today, 3), _pick(TECH_TOPICS, today, 2)
    year = today.year - 1
    since = (today - dt.timedelta(days=365)).isoformat()
    films = lambda: [{"title": d["title"], "page": d["page"], "thumb": d["thumb"], "desc": d["desc"], "date": d["year"],
                      "site": "Internet Archive", "duration": d["runtime"] if re.fullmatch(r"\d{1,2}(:\d\d){1,2}", d["runtime"] or "") else ""}
                     for d in media.archive_search(f"addeddate:[{since} TO {today.isoformat()}]", "movies", 1, ua, safe, rows=30,
                                                   collections=["prelinger", "academic_films", "educationalfilms", "nasa"], sort="addeddate desc")]
    jobs = [("New from NASA", "New", space, _pool.submit(_try, media._nasa, space, 1, "video", ua, year)),
            ("Science and technology", "Science & tech", tech, _pool.submit(_try, media._nasa, tech, 1, "video", ua, year)),
            ("Classic educational films, newly added", "Classic films", "", _pool.submit(_try, films))]
    sections = []
    for title, short, topic, f in jobs:
        items = [it for it in f.result() if keep(it)]
        if items:
            sections.append({"title": f"{title}: {topic}" if topic else title, "short": short, "topic": topic, "items": items[:6]})
    return sections


def audio(ua, band, ok, today, safe="strict"):
    """Educational listening: new LibriVox audiobooks, science podcast episodes, and sounds of nature."""
    import media
    keep = _media_ok(ok, safe)
    since = (today - dt.timedelta(days=120)).isoformat()
    kids = band in ("k5", "6-8")
    sound = _pick(SOUND_TOPICS, today)

    def librivox():
        q = f"addeddate:[{since} TO {today.isoformat()}]" + (" AND subject:(children)" if kids else "")
        return [{"title": d["title"], "page": d["page"], "thumb": d["thumb"], "desc": d["desc"],
                 "site": "LibriVox", "credit": ", ".join(d["creator"][:1]), "duration": d["runtime"] if re.fullmatch(r"\d{1,2}(:\d\d){1,2}", d["runtime"] or "") else ""}
                for d in media.archive_search(q, "audio", 1, ua, safe, rows=20, collections=["librivoxaudio"], sort="addeddate desc")]

    def podcasts():
        out = []
        for f in PODCAST_FEEDS:
            eps = sorted(_try(answers._feed, f["url"], f["name"], ua), key=lambda it: it["when"] or dt.datetime.min, reverse=True)[:3]
            out.append([{"title": it["title"], "page": it["url"], "thumb": it.get("image", ""), "desc": it["desc"], "site": f["name"],
                         "date": it["when"].strftime("%b %-d") if it["when"] else ""} for it in eps])
        return [x for i in range(3) for lst in out if i < len(lst) for x in [lst[i]]]

    jobs = [("New audiobooks from LibriVox" + (" for young listeners" if kids else ""), "Audiobooks", "", _pool.submit(_try, librivox)),
            ("Science podcasts", "Podcasts", "", _pool.submit(_try, podcasts)),
            (f"Sounds of nature: {sound}", "Nature sounds", sound, _pool.submit(_try, media.aud_openverse, sound, 1, ua, safe))]
    sections = []
    for title, short, topic, f in jobs:
        items = [it for it in f.result() if keep(it) and str(it.get("page", "")).startswith("https://")]
        if items:
            sections.append({"title": title, "short": short, "topic": topic, "items": items[:6]})
    return sections
