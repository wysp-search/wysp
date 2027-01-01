"""Wysp's shared basics: paths and settings from the environment, themes and age bands, the saved
config (config.json), block lists, API keys and monthly usage caps, the small source cache and
thread pool, and helpers every other part uses (e() escapes HTML).
"""
from pathlib import Path
import concurrent.futures as cf
import datetime as dt
import html
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import media
from bytecache import MB, ByteCache
import skills
import speed
import students
import today as todaypage


HERE = Path(__file__).resolve().parent
CONFIG_PATH = Path(os.environ.get("CONFIG_PATH", HERE / "config.json"))
REPORTS_PATH = Path(os.environ.get("REPORTS_PATH", HERE / "reports.jsonl"))
SCHOOL_INDEX_PATH = HERE / "school_index.json"
STATIC = HERE / "static"
WYSP_VERSION = "2027-01-01b"
students.VERSION = WYSP_VERSION
skills.VERSION = WYSP_VERSION
todaypage.VERSION = WYSP_VERSION
todaypage.IMG = media.img_url
SITE_NAME = os.environ.get("SITE_NAME", "Wysp")
TAGLINE = os.environ.get("TAGLINE", "Quiet search for curious minds.")
SCHOOL_TAGLINE = os.environ.get("SCHOOL_TAGLINE", "Search for school. Nothing else.")
FACTS_PATH = HERE / "facts.json"
ART_PATH = HERE / "art.json"          # featured student art; images live in static/art/
EMAIL_DOMAIN = os.environ.get("EMAIL_DOMAIN", "askwysp.org")
CORE_VALUE = os.environ.get("CORE_VALUE", "Knowledge should be freely accessible and unbiased for those who seek it.")
CONTACT_URL = os.environ.get("CONTACT_URL", "https://askwysp.org/contact")  # sent in our User-Agent, as Wikimedia asks

THEMES = ("auto", "light", "dark", "cream", "neon")
DEFAULT_THEME = "neon"          # Neon Black is what visitors see until they pick another
THEME_LABELS = {"auto": "Match my device", "light": "Calm Blue (light)", "dark": "Night Study (dark)",
                "cream": "Reading Cream (easier on the eyes for many readers, including people with dyslexia)",
                "neon": "Neon Black (dark, with a glowing LED search bar; the default)"}
BANDS = ["k5", "6-8", "9-12"]          # youngest first: lower index = stricter
BAND_LABELS = {"k5": "Grades K-5", "6-8": "Grades 6-8", "9-12": "Grades 9-12"}


def _env_set(name):
    return {h.strip().lower() for h in os.environ.get(name, "").split(",") if h.strip()}


def _env_map(name):
    out = {}
    for pair in os.environ.get(name, "").split(","):
        if "=" in pair:
            k, v = pair.split("=", 1)
            out[k.strip().lower()] = v.strip()
    return out


# Hostnames that are always strict, whatever the admin page says. Chrome
# policy points students' default search at one of these, so the lock follows
# the Chromebook home. A filter can also CNAME the main host to it.
STRICT_HOSTS = _env_set("STRICT_HOSTS")
# Hostname -> age band, e.g. "k5.askwysp.org=k5,ms.askwysp.org=6-8"
BAND_HOSTS = {h: b for h, b in _env_map("BAND_HOSTS").items() if b in BANDS}

ALL_SOURCES = ["school_index", "learn", "wikipedia", "loc", "mojeek", "brave", "searxng", "marginalia", "wiby", "demo"]
SOURCE_LABELS = {"harvard": "Harvard Art Museums", "rijks": "Rijksmuseum", "trove": "Trove (National Library of Australia)", "digitalnz": "DigitalNZ", "usda": "USDA FoodData Central", "bhl": "Biodiversity Heritage Library", "official": "Official site", "youtube": "YouTube", "smithsonian": "Smithsonian", "dpla": "DPLA", "europeana": "Europeana", "nara": "National Archives", "pixabay": "Pixabay", "pexels": "Pexels", "school_index": "Trusted pick", "learn": "Wysp index", "wikipedia": "Wikipedia", "loc": "Library of Congress",
                 "mojeek": "Mojeek", "brave": "Brave", "searxng": "SearXNG", "marginalia": "Marginalia", "wiby": "Wiby", "pdfs": "Free PDFs (ERIC, DOAJ)", "cookbook": "Wikibooks Cookbook", "podcastindex": "Podcast Index", "podcastindex_secret": "Podcast Index (secret)", "demo": "Demo",
                 "balldontlie": "BALLDONTLIE (live scores: NFL, NBA, MLB, NHL, WNBA)", "footballdata": "football-data.org (live soccer scores)"}

# Newsrooms across the spectrum and around the world, plus sports.
# Each one's own RSS feed, headlines and links only. Listed by name on the News tab; trim them in admin.
NEWS_FEEDS_DEC6 = [
    {"name": "CBS News", "url": "https://www.cbsnews.com/latest/rss/main"},
    {"name": "ABC News", "url": "https://abcnews.go.com/abcnews/topstories"},
    {"name": "NBC News", "url": "https://feeds.nbcnews.com/nbcnews/public/news"},
    {"name": "The Hill", "url": "https://thehill.com/feed/"},
    {"name": "Christian Science Monitor", "url": "https://rss.csmonitor.com/feeds/all"},
    {"name": "Fox News", "url": "https://moxie.foxnews.com/google-publisher/latest.xml"},
    {"name": "New York Post", "url": "https://nypost.com/feed/"},
    {"name": "The Guardian", "url": "https://www.theguardian.com/world/rss"},
    {"name": "New York Times", "url": "https://rss.nytimes.com/services/xml/rss/nyt/HomePage.xml"},
    {"name": "ProPublica", "url": "https://www.propublica.org/feeds/propublica/main"},
    {"name": "The Conversation", "url": "https://theconversation.com/us/articles.atom"},
    {"name": "Al Jazeera", "url": "https://www.aljazeera.com/xml/rss/all.xml"},
    {"name": "DW", "url": "https://rss.dw.com/xml/rss-en-all"},
    {"name": "France 24", "url": "https://www.france24.com/en/rss"},
    {"name": "CBC News", "url": "https://www.cbc.ca/webfeed/rss/rss-topstories"},
    {"name": "ABC Australia", "url": "https://www.abc.net.au/news/feed/2942460/rss.xml"},
    {"name": "BBC Sport", "url": "https://feeds.bbci.co.uk/sport/rss.xml"},
    {"name": "ESPN", "url": "https://www.espn.com/espn/rss/news"},
    {"name": "CBS Sports", "url": "https://www.cbssports.com/rss/headlines/"},
]

DEFAULT_CONFIG = {
    "sources": ["school_index", "learn", "wikipedia", "marginalia", "wiby", "demo"],   # which indexes to blend
    "source_weights": {"official": 4.0, "school_index": 3.0, "learn": 1.2, "wikipedia": 1.6, "loc": 1.0,
                       "mojeek": 0.9, "brave": 1.4, "searxng": 0.8, "marginalia": 0.7, "wiby": 0.5, "demo": 1.0},
    "rank_rev": 2,                  # bump to apply new default source weights to saved settings
    "trusted_sites": [],            # extra sites to lift in results (admin)
    "demoted_sites": [],            # extra sites to push down (admin)
    "safe_search_locked": False,    # main site: strict by default, adults may switch it off (school addresses are always locked)
    "config_rev": 5,
    "school_filter": True,          # apply the block lists below
    "default_band": "9-12",
    "blocked_domains": [],
    "blocked_keywords": [],
    "blocklist_files": ["blocklists/starter.txt"],
    "band_blocklist_files": {"k5": ["blocklists/k5.txt"], "6-8": ["blocklists/6-8.txt"]},
    # Phrases that a blocked word never blocks, so students can still find
    # health, safety and identity information. Shown publicly on /lists.
    "protected_terms": ["sex education", "sexual health", "breast cancer", "testicular cancer", "puberty",
                        "lgbt", "lgbtq", "gay rights", "transgender", "suicide prevention",
                        "self harm help", "drug abuse prevention", "domestic violence help",
                        "sexual abuse help", "holocaust", "slavery", "civil rights"],
    "school_index_extra": [],       # admin lines: "url | title | keywords | bands"
    "results_per_page": 10,
    "cache_seconds": 3600,          # shared result cache; keyed by query only, never by person
    "notice": "",
    "home_topics": [],              # optional topic links under the search box
    "show_facts": True,             # show a block under the search box
    # Blocks that take turns under the search box. "fact" uses facts.json; "word"
    # (Wiktionary) and "today" (Wikipedia's On this day) are fetched by the server
    # once a day, so visitors never contact anyone else.
    "home_blocks": ["fact", "word", "today"],
    "images": True,                 # Images tab (Openverse, NASA, Brave if a key is set)
    "videos": True,                 # Videos tab (Brave, which includes YouTube, plus NASA and PeerTube)
    "audio": True,                  # Audio tab (Internet Archive audiobooks, radio and recordings; Openverse sounds)
    "news": True,                   # News tab, from the RSS feeds below (hidden on k5. addresses)
    "grow_index": True,             # add pages shown from open sources to WyspBot's list (addresses only)
    "archive": True,                # Internet Archive in Images, Videos and Books, plus "Archived copy" links
    "books": True,                  # Books tab (Open Library)
    "digitalnz": False,             # DigitalNZ in Images and Books (no key needed; switched on in admin)
    "rijksmuseum": False,           # Rijksmuseum in Images (no key needed; switched on in admin; not on school addresses)
    "scholar": True,                # Scholar tab (OpenAlex)
    "instant_answers": True,
    "related": True,                # Related searches (Wikipedia) and People also ask (Stack Exchange) under results
    "offline": True,                # offline page: bookshelf and Spark Catcher, kept on the visitor's device by a service worker
    "brave_tabs": ["all", "videos"],  # where Brave's limited searches are spent (images have strong free sources)
    "mix_all": True,                # rows of images, videos and top stories between results on All (free sources only)
    "suggest": True,                # suggestions as you type (our list plus Wikipedia titles; nothing written down)
    "ip_location": True,            # guess a rough town from the visitor's connection (local DB-IP file, never stored)
    "seasonal_logos": True,         # e.g. the holiday-lights logo, Dec 1 to 31
    "cite": True,                   # "Cite" (MLA and APA) under each result
    "news_feeds": [
        {"name": "NPR", "url": "https://feeds.npr.org/1001/rss.xml"},
        {"name": "NPR World", "url": "https://feeds.npr.org/1004/rss.xml"},
        {"name": "NPR Science", "url": "https://feeds.npr.org/1007/rss.xml"},
        {"name": "NPR Health", "url": "https://feeds.npr.org/1128/rss.xml"},
        {"name": "NPR Technology", "url": "https://feeds.npr.org/1019/rss.xml"},
        {"name": "PBS NewsHour", "url": "https://www.pbs.org/newshour/feeds/rss/headlines"},
        {"name": "PBS NewsHour Science", "url": "https://www.pbs.org/newshour/feeds/rss/science"},
        {"name": "BBC News", "url": "https://feeds.bbci.co.uk/news/world/rss.xml"},
        {"name": "BBC Science", "url": "https://feeds.bbci.co.uk/news/science_and_environment/rss.xml"},
        {"name": "NASA", "url": "https://www.nasa.gov/news-release/feed/"},
    ] + NEWS_FEEDS_DEC6,
    # The YouTube Data API is off. Set this to true and save a YouTube key on the
    # admin page to add it (for example, a "learning channels only" K-5 mode).
    "youtube_api": True,          # YouTube on the Videos tab only (needs its key; the All tab never uses it)
    "wiki_panel": True,             # Wikipedia summary beside web results
    "logo_mark": "orbitwisp",       # one of LOGO_MARKS
    # Paid sources stop for the rest of the month after this many calls, so the
    # bill can't run away. Brave's free credit covers about 1,000 calls a month.
    "monthly_caps": {"brave": 2000, "mojeek": 2000},   # per month; set these to match your plans
    # Daily caps too, so a burst of bot traffic can use at most one day's share.
    # YouTube's free quota is 10,000 units a day and one search costs about 101.
    "daily_caps": {"brave": 65, "mojeek": 120, "youtube": 95},
    # Paid searches per visitor. Counted in memory only, by a keyed hash of the
    # IP address that changes every time Wysp restarts; never written to disk.
    "paid_per_visitor": {"10min": 10, "day": 15},     # was 100; one heavy visitor used up Brave's day
    "paid_max_page": 3,             # deeper pages use the free sources only
    "crawl_hours": 5.0,             # WyspBot's nightly run, from about 2 AM Eastern (was 3 hours)
    "cc_pages": 4000,               # pages read from Common Crawl's archive each night for the seed sites (0 = off)
    "auto_tests": True,             # run every search test (free sources) each night and after each update, and compare
    "follow_links": True,           # WyspBot also crawls non-commercial sites that 3+ trusted sites or Wikipedia link to
    "crawl_never": [],              # sites WyspBot must never crawl, one per line in admin
    "index_max_gb": 6.0,            # WyspBot stops adding pages when the Wysp index reaches this size (about 500,000 pages)
    # Tree planting with One Tree Planted. Hidden until tree_page_url is set.
    "tree_page_url": "",            # a tree fundraiser page, or the plain donate page
    "trees_count": 0,               # the total shown on that page, typed on the admin page
    "trees_unit": "trees",          # "trees" or "dollars", whichever the fundraiser page shows
    "public_counts": False,         # show the same daily totals on /about
    "trees_auto": True,             # read the total from Raisely's public API every 3 hours ($1 = 1 tree)
}

# The logo mark, drawn as inline SVG. Colors come from classes in style.css,
# so each theme recolors it. Pick one with "logo_mark" in config.json.
LOGO_MARKS = {
    "wisp": '<circle cx="30" cy="18" r="11" fill="url(#GRAD)"/><path d="M5 39 C 13 41, 19 36, 21.5 27" class="mk-t1"/><path d="M11 45 C 21 46, 27 40, 28.5 31" class="mk-t2"/>',
    "glint": '<circle cx="24" cy="24" r="19" fill="url(#GRAD)"/><circle cx="31" cy="16" r="4.5" class="mk-hi"/>',
    "ember": '<g transform="rotate(18 24 26)"><path d="M24 3 C 30 12, 38 20, 38 29 A 14 14 0 0 1 10 29 C 10 20, 18 12, 24 3 Z" fill="url(#GRAD)"/><circle cx="19" cy="31" r="4" class="mk-hi"/></g>',
    "lens": '<g fill="none" stroke="url(#GRAD)" stroke-width="5.5" stroke-linecap="round"><circle cx="20" cy="20" r="13"/><path d="M29.5 29.5 C 33 33, 36 38, 43 40"/></g>',
    "rise": '<circle cx="9" cy="39" r="5" class="mk-a2"/><circle cx="20" cy="28" r="7" fill="url(#GRAD)"/><circle cx="34" cy="15" r="10" class="mk-a"/>',
    "wave": '<path d="M7 17 C 9 30, 13 34, 16 34 C 20 34, 21 24, 24 24 C 27 24, 28 34, 32 34 C 35 34, 39 30, 41 17" fill="none" stroke="url(#GRAD)" stroke-width="5.5" stroke-linecap="round"/>',
    "comet": '<path d="M4 44 C 14 40, 20 34, 24 26" class="mk-t1 mk-thick"/><circle cx="31" cy="17" r="11" fill="url(#GRAD)"/>',
    "glow": '<circle cx="30" cy="18" r="10" fill="url(#GRAD)"/><path d="M16 22 A 15 15 0 0 0 26 32" class="mk-t1"/><path d="M8 24 A 23 23 0 0 0 24 40" class="mk-t2"/>',
    "dash": '<circle cx="31" cy="17" r="11" fill="url(#GRAD)"/><path d="M6 32 L 17 26" class="mk-t1"/><path d="M10 40 L 21 33" class="mk-t1"/><path d="M18 45 L 26 39" class="mk-t2"/>',
    "echo": '<circle cx="31" cy="17" r="11" fill="url(#GRAD)"/><path d="M9 39 C 12 32, 16 30, 21 28" class="mk-t1"/><circle cx="8" cy="40" r="4" class="mk-a2"/>',
    "horizon": '<circle cx="31" cy="15" r="10" fill="url(#GRAD)"/><path d="M3 30 C 12 25, 22 33, 31 29 C 36 27, 39 28, 43 30" class="mk-t1"/><path d="M8 39 C 17 34, 26 42, 36 37" class="mk-t2"/>',
    "swoop": '<circle cx="30" cy="17" r="10" fill="url(#GRAD)"/><path d="M6 20 C 8 34, 26 40, 41 31" class="mk-t1"/>',
    "orbit": '<circle cx="24" cy="24" r="17" class="mk-ring1"/><circle cx="24" cy="24" r="8.5" fill="url(#GRAD)"/><g class="mk-spin"><circle cx="24" cy="7" r="4" class="mk-a"/><circle cx="38.7" cy="32.5" r="4" fill="url(#GRAD)"/><circle cx="9.3" cy="32.5" r="4" class="mk-a2"/></g>',
    "trio": '<circle cx="24" cy="24" r="7.5" fill="url(#GRAD)"/><g class="mk-spin"><circle cx="24" cy="6" r="5.5" class="mk-a"/><circle cx="39.6" cy="33" r="4" fill="url(#GRAD)"/><circle cx="8.4" cy="33" r="3" class="mk-a2"/></g>',
    "orbitwisp": '<circle cx="24" cy="24" r="8" fill="url(#GRAD)"/><g class="mk-spin"><path d="M10.2 14 A 17 17 0 0 1 24 7" class="mk-tr"/><path d="M38.7 15.5 A 17 17 0 0 1 38.7 32.5" class="mk-tr"/><path d="M24 41 A 17 17 0 0 1 9.3 32.5" class="mk-tr mk-tr2"/><circle cx="24" cy="7" r="3.8" class="mk-a"/><circle cx="38.7" cy="32.5" r="3.8" fill="url(#GRAD)"/><circle cx="9.3" cy="32.5" r="3.8" class="mk-a2"/></g>',
}


def mark_svg(cfg, uid):
    """The logo mark as inline SVG. uid keeps gradient ids unique on a page."""
    body = LOGO_MARKS.get(cfg.get("logo_mark"), LOGO_MARKS["orbitwisp"]).replace("GRAD", uid)
    return (f'<svg class="mark" viewBox="0 0 48 48" aria-hidden="true" focusable="false"><defs>'
            f'<linearGradient id="{uid}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" class="mk-s1"/>'
            f'<stop offset=".5" class="mk-sm"/><stop offset="1" class="mk-s2"/></linearGradient></defs>{body}</svg>')

# Per-source cache limits that respect each provider's terms.
# Brave allows only transient storage, so it is never cached.
SOURCE_CACHE_MAX = {"brave": 0, "searxng": 600}

_config_lock = threading.Lock()
_report_lock = threading.Lock()
_blocklist_cache = {}
_cache = ByteCache(120 * MB)
_cache_lock = threading.Lock()


# ---------------------------------------------------------------- config ----

def load_config():
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if CONFIG_PATH.exists():
        try:
            saved = json.loads(CONFIG_PATH.read_text())
            cfg.update(saved)
            if int(saved.get("config_rev", 1)) < 2:
                # The main site moved to "strict by default, not locked".
                cfg.update(safe_search_locked=False, config_rev=2)
            if int(saved.get("rank_rev", 0)) < 1:
                # Brave leads the blend. Only untouched weights change.
                w = {**DEFAULT_CONFIG["source_weights"], **(saved.get("source_weights") or {})}
                for k, new in (("brave", 1.4), ("mojeek", 0.9)):
                    if float(w.get(k, 1.0)) == 1.0:
                        w[k] = new
                cfg.update(source_weights=w, rank_rev=1)
            if int(saved.get("config_rev", 1)) < 3:
                # Marginalia, a free web index of the small web; on by default.
                src = list(cfg.get("sources") or [])
                if "marginalia" not in src:
                    cfg.update(sources=src + ["marginalia"])
                cfg.update(config_rev=3)
            if int(saved.get("config_rev", 1)) < 4 and not saved.get("marginalia_added"):
                # Some older saved settings already said rev 3 without Marginalia, so it never got switched on.
                src = list(cfg.get("sources") or [])
                if "marginalia" not in src:
                    cfg.update(sources=src + ["marginalia"])
                cfg.update(config_rev=4, marginalia_added=True)
            if int(saved.get("config_rev", 1)) < 5:
                # Wiby (free, no key) as a second small-web source; on by default.
                src = list(cfg.get("sources") or [])
                if "wiby" not in src:
                    cfg.update(sources=src + ["wiby"])
                cfg.update(config_rev=5)
            if int(saved.get("news_rev", 0)) < 1:
                # More news sources. Saved lists get the new feeds once; ones removed later stay removed.
                have = {f.get("url") for f in (cfg.get("news_feeds") or [])}
                if saved.get("news_feeds"):
                    cfg["news_feeds"] = list(saved["news_feeds"]) + [f for f in NEWS_FEEDS_DEC6 if f["url"] not in have]
                cfg.update(news_rev=1)
            if int(saved.get("yt_rev", 0)) < 1:
                cfg.update(youtube_api=True, yt_rev=1)      # YouTube on Videos
            if int(saved.get("paid_rev", 0)) < 1:
                # At most 15 paid (Brave/Mojeek) searches per visitor a day, also in saved settings.
                ppv = {**DEFAULT_CONFIG["paid_per_visitor"], **(saved.get("paid_per_visitor") or {})}
                ppv["day"] = min(int(ppv.get("day", 15)), 15)
                cfg.update(paid_per_visitor=ppv, paid_rev=1)
            if int(saved.get("paid_rev", 0)) < 2:
                # Brave plan raised to 2,000 a month, so about 65 a day. Only old defaults change.
                mc = {**DEFAULT_CONFIG["monthly_caps"], **(saved.get("monthly_caps") or {})}
                dc = {**DEFAULT_CONFIG["daily_caps"], **(saved.get("daily_caps") or {})}
                if int(mc.get("brave", 0)) == 1000:
                    mc["brave"] = 2000
                if int(dc.get("brave", 0)) == 60:
                    dc["brave"] = 65
                cfg.update(monthly_caps=mc, daily_caps=dc, paid_rev=2)
            if int(saved.get("rank_rev", 0)) < 2:
                # Wysp's own index no longer outranks the big engines on weak matches.
                w = {**DEFAULT_CONFIG["source_weights"], **cfg.get("source_weights", {})}
                if float(w.get("learn", 2.0)) == 2.0:
                    w["learn"] = 1.2
                cfg.update(source_weights=w, rank_rev=2)
        except (OSError, ValueError, TypeError):
            pass
    return cfg


def save_config(cfg):
    with _config_lock:
        tmp = CONFIG_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(cfg, indent=2))
        tmp.replace(CONFIG_PATH)


def read_domain_files(files):
    """Domains from blocklist files (hosts format or one per line), cached by mtime."""
    paths = [HERE / p if not os.path.isabs(p) else Path(p) for p in files]
    key = tuple((str(p), p.stat().st_mtime if p.exists() else 0) for p in paths)
    if key in _blocklist_cache:
        return _blocklist_cache[key]
    domains = set()
    for p in paths:
        if not p.exists():
            continue
        for line in p.read_text(errors="ignore").splitlines():
            line = line.split("#", 1)[0].strip().lower()
            if line:
                d = line.split()[-1]
                if d not in ("localhost", "0.0.0.0", "127.0.0.1"):
                    domains.add(d)
    _blocklist_cache[key] = frozenset(domains)
    return _blocklist_cache[key]


def blocked_domains_for(cfg, band):
    files = list(cfg.get("blocklist_files", []))
    # A band gets its own extra list plus those of every older band,
    # so K-5 also inherits the 6-8 list.
    for b in BANDS:
        if BANDS.index(b) >= BANDS.index(band):
            files += cfg.get("band_blocklist_files", {}).get(b, [])
    return set(d.lower() for d in cfg["blocked_domains"]) | read_domain_files(files)


def host_blocked(url, blocked):
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    parts = host.split(".")
    return any(".".join(parts[i:]) in blocked for i in range(len(parts) - 1))


def blocked_word(text, keywords, protected):
    """The first blocked word in text, ignoring words inside protected phrases."""
    t = " " + text.lower() + " "
    for p in protected:
        if p:
            t = re.sub(r"\b" + re.escape(p.lower()) + r"\b", " ", t)
    for k in keywords:
        if k and re.search(r"\b" + re.escape(k.lower()) + r"\b", t):
            return k
    return None


# ----------------------------------------------------------- the sources ----

UA = f"Wysp/2.0 (+{CONTACT_URL})"
TIMEOUT = 2.5  # per source; a slow source is skipped, not waited for
def strip_tags(s):
    """Plain text from a source's HTML. Some pages encode their entities twice ("you&amp;#8217;re", seen on a Brave
    snippet), so a leftover &#8217; or &amp; is decoded once more; the result is escaped again when shown."""
    t = html.unescape(re.sub(r"<[^>]+>", "", s or ""))
    if re.search(r"&(?:#\d{2,6}|#x[0-9a-fA-F]{2,5}|[a-zA-Z]{2,8});", t):
        t = html.unescape(t)
    return t


def _get_json(url, headers=None):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


class NotConfigured(Exception):
    pass


KEYS_PATH = Path(os.environ.get("KEYS_PATH", HERE / "keys.json"))   # API keys pasted on the admin page
KEY_NAMES = {"mojeek": "MOJEEK_API_KEY", "brave": "BRAVE_API_KEY", "youtube": "YOUTUBE_API_KEY", "smithsonian": "SMITHSONIAN_API_KEY",
             "dpla": "DPLA_API_KEY", "europeana": "EUROPEANA_API_KEY", "nara": "NARA_API_KEY",
             "bhl": "BHL_API_KEY", "usda": "USDA_API_KEY", "harvard": "HARVARD_API_KEY", "trove": "TROVE_API_KEY",
             "pixabay": "PIXABAY_API_KEY", "pexels": "PEXELS_API_KEY",
             "digitalnz": "DIGITALNZ_API_KEY", "marginalia": "MARGINALIA_API_KEY",
             "podcastindex": "PODCASTINDEX_API_KEY", "podcastindex_secret": "PODCASTINDEX_API_SECRET",
             "balldontlie": "BALLDONTLIE_API_KEY", "footballdata": "FOOTBALLDATA_API_KEY"}
KEY_HELP = {"dpla": "free: request one at pro.dp.la/developers/policies",
            "pixabay": "free: make a Pixabay account, then copy the key shown on pixabay.com/api/docs (under “key”). Adds millions of free photos to Images, with SafeSearch",
            "pexels": "free: make a Pexels account, then ask for a key at pexels.com/api (new keys are sometimes paused; try again later). Adds free stock photos to Images",
            "europeana": "free: request one at pro.europeana.eu/page/get-api",
            "nara": "free: email Catalog_API@nara.gov to ask for one",
            "smithsonian": "free: sign up at api.data.gov",
            "usda": "free; not needed if the Smithsonian key above is saved, since both are api.data.gov keys. Adds nutrition answers like \u201ccalories in a banana\u201d",
            "harvard": "free, non-commercial use: request one with the form linked at github.com/harvardartmuseums/api-docs; adds Harvard art to Images (not on school addresses)",
            "trove": "free for non-commercial sites: make a Trove account, then request a key at trove.nla.gov.au/about/create-something/using-api (reviewed, can take a week or more; keys expire after 12 months); adds Australian historic photos, books and old newspapers",
            "digitalnz": "optional: DigitalNZ works without a key once switched on in the settings on this page; a free key from digitalnz.org (sign up, then \u201cMy API key\u201d) gives Wysp its own daily allowance",
            "bhl": "free: request one at biodiversitylibrary.org/getapikey; adds natural-history books to Books",
            "marginalia": "optional, free for non-commercial use: email contact@marginalia-search.com to ask for one. Without it Wysp uses Marginalia's shared \u201cpublic\u201d key, which is often busy. Switch Marginalia on under Sources above",
            "podcastindex": "free: sign up at api.podcastindex.org; paste the API key here and the secret in the next box. Adds podcasts to Audio",
            "podcastindex_secret": "the API secret that came with the Podcast Index key",
            "balldontlie": "free: sign up at app.balldontlie.io/signup, then copy the key from the dashboard. Adds live US scores to score searches like \u201ceagles score\u201d",
            "footballdata": "free: register at football-data.org/client/register; the key arrives by email. Adds live scores for 6 top soccer leagues"}


def read_keys():
    try:
        return json.loads(KEYS_PATH.read_text())
    except (OSError, ValueError):
        return {}


USAGE_PATH = HERE / "data" / "usage.json"   # counts per month only; never what was searched
_usage_lock = threading.Lock()


def cap_for(cfg, kind, source):
    caps = {**DEFAULT_CONFIG[kind], **(cfg.get(kind) or {})}
    return int(caps.get(source, 0) or 0)


def paced_cap(cfg, source, usage=None, today=None):
    """Today's cap for a paid source. The daily cap set in admin, but never more than an even share of what's
    left of the monthly cap over the days left in the month (today included), so a busy first half of the month
    can't use up the plan before it ends (Mojeek was on pace to pass 2,000 a month with a 120-a-day cap)."""
    cap_d, cap_m = cap_for(cfg, "daily_caps", source), cap_for(cfg, "monthly_caps", source)
    if not cap_m:
        return cap_d
    today = today or dt.date.today()
    usage = read_usage() if usage is None else usage
    used_m = usage.get(today.strftime("%Y-%m"), {}).get(source, 0)
    used_d = usage.get(today.isoformat(), {}).get(source, 0)
    nxt = (today.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    days_left = (nxt - today).days
    share = max(0, -(-(cap_m - (used_m - used_d)) // days_left))      # rounded up
    return min(cap_d, share) if cap_d else share


def read_usage():
    try:
        return json.loads(USAGE_PATH.read_text())
    except (OSError, ValueError):
        return {}


def spend(source, cfg):
    """Count one paid call. Raises NotConfigured once today's or this month's cap is reached."""
    day, month = dt.date.today().isoformat(), dt.date.today().strftime("%Y-%m")
    with _usage_lock:
        usage = read_usage()
        used_d = usage.get(day, {}).get(source, 0)
        used_m = usage.get(month, {}).get(source, 0)
        cap_d, cap_m = paced_cap(cfg, source, usage), cap_for(cfg, "monthly_caps", source)
        if cap_m and used_m >= cap_m:
            raise NotConfigured(f"{source} monthly cap reached")
        if cap_d and used_d >= cap_d:
            raise NotConfigured(f"{source} daily cap reached")
        usage = {k: v for k, v in usage.items() if k >= month}
        usage[day] = {**usage.get(day, {}), source: used_d + 1}
        usage[month] = {**usage.get(month, {}), source: used_m + 1}
        try:
            USAGE_PATH.parent.mkdir(parents=True, exist_ok=True)
            USAGE_PATH.write_text(json.dumps(usage))
        except OSError:
            pass


def api_key(source):
    """A key set in /etc/wysp.env wins; otherwise the one saved from the admin page."""
    return os.environ.get(KEY_NAMES[source]) or read_keys().get(source) or _raise(NotConfigured(KEY_NAMES[source]))


def optional_key(source):
    try:
        return api_key(source)
    except NotConfigured:
        return ""


def save_key(source, value):
    keys = read_keys()
    if value:
        keys[source] = value
    else:
        keys.pop(source, None)
    tmp = KEYS_PATH.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(keys, f)
    os.replace(tmp, KEYS_PATH)


def _raise(exc):
    raise exc


def gdelt_record(ex, seconds):
    """The background GDELT worker's timings, for the admin Source speed table."""
    speed.record(speed_name("news:gdelt"), seconds, err=ex is not None, reason=error_reason(ex) if ex is not None else "")


def speed_name(name):
    """A readable source name for the admin speed table ("videos:NASA" becomes "Videos: NASA")."""
    if ":" in name:
        tab, src = name.split(":", 1)
        return f"{tab.title()}: {src}"
    return SPEED_LABELS.get(name) or SOURCE_LABELS.get(name, name)


SPEED_LABELS = {"meaning": "Wikipedia meanings", "wikisum": "Wikipedia side panel", "homewx": "Home weather"}


def cached_call(name, fn, args, ttl):
    key = (name,) + tuple(args)
    now = time.time()
    if ttl > 0:
        with _cache_lock:
            hit = _cache.get(key)
            if hit and hit[0] > now:
                speed.record(speed_name(name), 0, hit=True)
                return hit[1]
    try:
        res = fn(*args)
    except Exception as ex:
        if getattr(ex, "resting", False):
            speed.record(speed_name(name), 0, rest=True, reason=str(ex))
        else:
            speed.record(speed_name(name), time.time() - now, err=True, reason=error_reason(ex))
        raise
    speed.record(speed_name(name), time.time() - now)
    if ttl > 0:
        with _cache_lock:
            if len(_cache) > 20000:  # keep memory bounded
                for k in [k for k, v in _cache.items() if v[0] <= now] or list(_cache)[:5000]:
                    _cache.pop(k, None)
            _cache[key] = (now + ttl, res)
    return res


class PoolBusy(RuntimeError):
    """Wysp itself had too much going on; says nothing about the source."""


BUSY = "Wysp was too busy to ask it (its work queue was full)"
MAX_QUEUE = 3.0      # seconds a job may wait for a free thread; the page that asked has stopped waiting by then


class WorkPool(cf.ThreadPoolExecutor):
    """A thread pool that drops jobs nobody is waiting for any more. Jan 1, 2027 nightly run: every kind of
    background work shared one 16-thread pool, and work for pages already sent kept its place in line. Once the
    line was longer than a page's time limit, no search got a source in time (even "2+2"), until it cleared."""

    def submit(self, fn, /, *args, **kwargs):
        queued = time.monotonic()

        def job():
            if time.monotonic() - queued > MAX_QUEUE:
                self._dropped()
                raise PoolBusy(BUSY)
            return fn(*args, **kwargs)
        return super().submit(job)

    def _dropped(self):
        """A line in the journal, at most one a minute, so an overload can be seen afterwards (no search words)."""
        self.dropped = getattr(self, "dropped", 0) + 1
        now = time.monotonic()
        if now - getattr(self, "said", -60) >= 60:
            self.said = now
            print(f"overload: the {self._thread_name_prefix} pool has dropped {self.dropped} jobs that waited over {MAX_QUEUE:g} s "
                  f"since the restart; {self._work_queue.qsize()} still in line", file=sys.stderr, flush=True)


# Separate pools, so a rush of one kind of work can't hold up the web results. A job may wait for jobs in a pool
# listed below its own, never in its own or one above.
_mix_pool = WorkPool(max_workers=12, thread_name_prefix="mix")         # picture/video rows and extra cards on All (they wait for the pools below)
_media_pool = WorkPool(max_workers=16, thread_name_prefix="media")    # Images, Videos and Audio sources
_pool = WorkPool(max_workers=16, thread_name_prefix="search")         # web sources and everything else a page waits for
_local_pool = WorkPool(max_workers=4, thread_name_prefix="local")     # the Wysp index and trusted picks: on this server, no network


def error_reason(ex):
    """A plain reason for the admin Source speed table, so an error says what to do about it."""
    code = getattr(ex, "code", None)
    if isinstance(ex, NotConfigured):
        # Spend() raises this too when the daily or monthly allowance is used up (the key is fine then).
        if "monthly cap reached" in str(ex):
            return "this month's allowance is used up (see Paid searches above); the key is fine, and it starts again next month"
        if "cap reached" in str(ex):
            return "today's allowance is used up (see Paid searches above); the key is fine, and it starts again tomorrow"
        return "no API key saved: paste one under API keys, or untick the source"
    if isinstance(code, int):
        return {401: "HTTP 401: the key was refused (check it under API keys)",
                403: "HTTP 403: refused (key wrong, or this server is blocked)",
                404: "HTTP 404: the address wasn't found (their API may have moved)",
                410: "HTTP 410: this API was retired",
                429: "HTTP 429: too many requests (a daily or per-minute limit)"}.get(
            code, f"HTTP {code}: their server had a problem" if code >= 500 else f"HTTP {code}")
    reason = getattr(ex, "reason", None)
    text = f"{reason or ex}"
    if isinstance(ex, TimeoutError) or "timed out" in text:
        return "timed out: their server was too slow to answer"
    if isinstance(ex, urllib.error.URLError):
        return f"couldn't connect: {text}"[:120]
    if isinstance(ex, ValueError) and "JSON" in type(ex).__name__ + text:
        return "answered with a web page, not data (often a busy or block page)"
    if type(ex) is RuntimeError:
        return text[:120]
    return f"{type(ex).__name__}: {text}"[:120]


# ------------------------------------------------------------- rendering ----

e = lambda s: html.escape(str(s), quote=True)


# ------------------------------------------------------ live tool cards ----
# The calculator, unit converter and currency answers are the tools themselves: edit the numbers and the
# answer changes on the visitor's own device (static/tools.js). Without JavaScript each is a plain form
# that runs a new search.

TOOL_WORDS = {"calc": {"calculator", "calc", "online calculator", "open calculator", "scientific calculator"},
              "conv": {"unit converter", "converter", "convert units", "unit conversion", "conversion calculator"},
              "fx": {"currency converter", "currency", "exchange rate", "exchange rates", "currency exchange", "convert currency"}}


def _quiet(fn, *a):
    try:
        return fn(*a)
    except Exception:
        return None
