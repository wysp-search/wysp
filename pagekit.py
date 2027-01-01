"""The page frame every page shares (page()), and the small pieces many pages use: the visitor's
date and time zone, seasonal logos, facts, the word of the day, On this day, tabs, the SafeSearch
button and the report form.
"""
import datetime as dt
import json
import os
import random
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
try:
    from zoneinfo import ZoneInfo
except ImportError:          # pragma: no cover
    ZoneInfo = None

import answers
import geoip
import media
import places
import quick
import wdfacts
from core import (
    ART_PATH, DEFAULT_CONFIG, DEFAULT_THEME, EMAIL_DOMAIN, FACTS_PATH, HERE, SITE_NAME, STATIC,
    WYSP_VERSION, _get_json, api_key, blocked_word, cached_call, e, load_config, mark_svg, strip_tags,
)
from guard import _req, token_input
from trees import tree_foot


SITE_URL = f"https://{EMAIL_DOMAIN}"


def og_tags(title, desc, path="/"):
    """What Facebook, X, Slack and texting apps show when someone shares a Wysp link."""
    return (f'<meta property="og:type" content="website"><meta property="og:site_name" content="{e(SITE_NAME)}">'
            f'<meta property="og:title" content="{e(title)}"><meta property="og:description" content="{e(desc)}">'
            f'<meta property="og:url" content="{SITE_URL}{path}"><meta property="og:image" content="{SITE_URL}/static/og-wysp.png">'
            f'<meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">'
            f'<meta property="og:image:alt" content="The Wysp logo on a dark background">'
            f'<meta name="twitter:card" content="summary_large_image"><meta name="twitter:image" content="{SITE_URL}/static/og-wysp.png">')


def icon_tags(school=False):
    """The tab icon, which Google also shows beside our results. The main site wears the Neon Black brand look, school
    addresses the calm one. These addresses have no ?v= on purpose: Google asks for an icon address that stays the
    same, and it doesn't list SVG among the formats it reads, so the PNG comes first."""
    if school:
        return f'<link rel="icon" href="/static/favicon.svg?v={WYSP_VERSION}" type="image/svg+xml">'
    return ('<link rel="icon" href="/static/icon-neon-192.png" type="image/png" sizes="192x192">'
            '<link rel="icon" href="/static/icon-neon-48.png" type="image/png" sizes="48x48">'
            '<link rel="icon" href="/static/icon-neon.svg" type="image/svg+xml" sizes="any">'
            '<link rel="apple-touch-icon" href="/static/icon-neon-180.png">')


OG_DESC = "A private search engine with no ads, no AI answers and no tracking."


# Search engines may list only these info pages, on the main address and with no ?query. Everything else
# (results, images, admin, tools, school addresses) gets noindex, so no one's search ever shows up in Google or Bing.
INDEX_PAGES = ("/", "/about", "/for-schools", "/students", "/today", "/skills", "/offline", "/tips",
               "/default", "/teachers", "/art", "/privacy", "/contact", "/bot", "/lists",
               "/ad-free-search", "/no-ai-search")

# What search engines show for our main pages: (title, description). They use the words people search for,
# such as "ad-free search engine". Say "no AI answers", never "no AI anywhere".
LISTING = {
    "/": (f"{SITE_NAME}: ad-free, private search engine with no AI answers",
          f"{SITE_NAME} is a free search engine with no ads, no AI answers and no tracking. "
          "You get a plain list of links, and every result says where it came from."),
    "/about": (f"About {SITE_NAME}, the ad-free search engine with no AI answers",
               f"What {SITE_NAME} is, where its results come from and what it promises: "
               "no ads, no paid placement, no AI answers and no tracking."),
    "/for-schools": (f"Search engine for schools: no ads, no AI answers - {SITE_NAME}",
                     "A free search engine for schools with SafeSearch locked on, grade bands, public block lists, "
                     "and no ads, AI answers or student tracking."),
    "/students": (f"Free study help and practice problems - {SITE_NAME}",
                  "Free lessons sorted by topic, and practice problems that show every step. "
                  "Made by people and checked by math rules. No sign-up."),
    "/teachers": (f"Free teacher resources and lessons - {SITE_NAME}",
                  "Free lessons and classroom tools from OpenStax, PhET, CK-12, the Smithsonian, NASA and more, "
                  "gathered on one page."),
    "/privacy": (f"How {SITE_NAME} keeps your searches private",
                 "No search logs, no accounts and no tracking cookies. What the server does and doesn't keep, in plain words."),
    "/default": (f"Make {SITE_NAME} your default search engine",
                 f"Steps for Chrome, Edge, Firefox and phones to send address bar searches to {SITE_NAME}, "
                 "a search engine with no ads and no AI answers."),
    "/ad-free-search": (f"Ad-free search engine, free for everyone - {SITE_NAME}",
                        f"Search the web on a clean page where every result earns its place. {SITE_NAME} is a free, "
                        "ad-free, private search engine that shows where each link came from."),
    "/no-ai-search": (f"Search engine without AI answers or summaries - {SITE_NAME}",
                           f"Looking for an AI-free search engine? {SITE_NAME} shows links, not AI summaries. "
                           "Nothing to turn off, and we never use your searches to train AI."),
}


def listing_tags(title, school=False):
    """The <title>, description and share tags. Pages search engines may list use LISTING; every other page,
    and every school address, keeps its own title."""
    path = _req.index_path if getattr(_req, "index", False) and not school else ""
    title, desc = LISTING.get(path, (title, ""))
    meta = f'<meta name="description" content="{e(desc)}">\n' if desc else ""
    return f"<title>{e(title)}</title>\n{meta}{og_tags(title, desc or OG_DESC, path or '/')}"


def site_name_tag():
    """Tells search engines the site is called Wysp, so they needn't show the bare address. Data, not a script that runs."""
    data = {"@context": "https://schema.org", "@type": "WebSite", "name": SITE_NAME,
            "alternateName": [f"{SITE_NAME} Search", EMAIL_DOMAIN], "url": f"{SITE_URL}/"}
    return f'<script type="application/ld+json">{json.dumps(data).replace("<", chr(92) + "u003c")}</script>'


def indexable(host, path, query=""):
    host = (host or "").split(":")[0].lower()
    return path in INDEX_PAGES and not query and host in (EMAIL_DOMAIN, "", "localhost", "127.0.0.1")


def robots_meta():
    """noindex for a page that isn't on the list above; a canonical address for one that is."""
    if getattr(_req, "index", False):
        return f'<link rel="canonical" href="{SITE_URL}{_req.index_path}">'
    return '<meta name="robots" content="noindex">'


def sitemap_xml():
    urls = "".join(f"<url><loc>{SITE_URL}{p}</loc></url>" for p in INDEX_PAGES)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>\n'


def robots_txt():
    # /?fact= stays crawlable on purpose: Google has to open those pages to see their noindex and drop them.
    return ("User-agent: *\nDisallow: /search\nDisallow: /img\nDisallow: /icon\nDisallow: /tile\nDisallow: /admin\n"
            "Disallow: /report\nDisallow: /students/practice\nDisallow: /today/book/\nDisallow: /skills/file/\n"
            "Disallow: /late\nDisallow: /suggest\nDisallow: /discover-part\nDisallow: /translate-part\n"
            f"\nSitemap: {SITE_URL}/sitemap.xml\n")


def page(title, body, prefs, q="", school=False, cfg=None, tab=""):
    return f"""<!doctype html>
<html lang="en" data-theme="{e(prefs.get('theme', DEFAULT_THEME))}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
{listing_tags(title, school)}
{robots_meta()}
<link rel="stylesheet" href="/static/style.css?v={WYSP_VERSION}">
{icon_tags(school)}
<link rel="search" type="application/opensearchdescription+xml" title="{e(SITE_NAME)}" href="/opensearch.xml">
</head>
<body>
<header class="top">
  <a class="brand" href="/">{mark_svg(cfg or DEFAULT_CONFIG, "mk-top")}{e(SITE_NAME)}</a>
  <form class="sbox" action="/search" method="get" role="search">
    <input name="q" value="{e(q)}" placeholder="Search the web" aria-label="Search" autocomplete="off">{f'<input type="hidden" name="t" value="{e(tab)}">' if tab else ''}{token_input()}
    <button>Search</button>{gleam_span(cfg)}
  </form>
  <nav><a href="/today">Today</a> <a href="/students">Study</a> <a href="/skills">Skills</a> {'<a href="/lists">Block lists</a>' if school else '<a href="/for-schools">Schools</a> <a href="/art">Art</a>'} <a href="/privacy">Privacy</a> <a href="/settings">Settings</a></nav>
</header>
<main>{body}</main>
<footer>No ads. No AI answers. No tracking. <a href="/privacy">How this works</a>{(" · " + tree_foot(cfg, school)) if cfg and tree_foot(cfg, school) else ""}</footer>
{f'<script src="/static/suggest.js?v={WYSP_VERSION}" defer></script>' if (cfg or DEFAULT_CONFIG).get("suggest", True) else ""}
<script src="/static/calm.js?v={WYSP_VERSION}" defer></script>
{sw_script(cfg or DEFAULT_CONFIG)}
</body>
</html>"""


COMMUNITY_FACTS_PATH = HERE / "data" / "community_facts.json"   # facts people sent to facts@, approved in admin
WDFACTS_PATH = HERE / "data" / "wdfacts.json"                   # our own sentences from Wikidata data (wdfacts.py)


def _read_list(path):
    try:
        d = json.loads(path.read_text())
        return d if isinstance(d, list) else []
    except (OSError, ValueError):
        return []


def load_facts():
    """The hand-curated facts, Wysp's own Wikidata facts and approved community facts, taking turns."""
    good = lambda f: f.get("fact") and f.get("source")
    groups = [[f for f in _read_list(FACTS_PATH) if good(f)],
              [f for f in wdfacts.load(WDFACTS_PATH) if good(f) and gentle_event(f["fact"])],
              [f for f in _read_list(COMMUNITY_FACTS_PATH) if good(f)]]
    out, i = [], 0
    while any(i < len(g) for g in groups):
        out += [g[i] for g in groups if i < len(g)]
        i += 1
    return out
# ------------------------------------------------------ visitor's date ----
# The server runs on UTC, so "today" must come from the visitor's time zone:
# 1) the tz cookie that static/tz.js sets from the browser (a zone name such as America/New_York),
# 2) else a US ZIP code saved in Settings (its longitude picks the zone),
# 3) else US Eastern time.
DEFAULT_TZ = "America/New_York"
answers.TODAY = lambda: local_today()


def _zone(name):
    try:
        return ZoneInfo(name) if ZoneInfo and re.fullmatch(r"[A-Za-z_]+(?:/[A-Za-z0-9_+-]+){0,2}", name or "") else None
    except Exception:
        return None


def home_point(prefs):
    """The visitor's saved ZIP as a rough map point (from the local table only), to break ties between towns."""
    m = re.fullmatch(r"(\d{5})(?:-\d{4})?", (prefs or {}).get("city", "").strip())
    return places._load_zips().get(m.group(1)) if m else None


def zone_for_prefs(prefs):
    city = (prefs or {}).get("city", "").strip()
    m = re.fullmatch(r"(\d{5})(?:-\d{4})?", city)
    if m:
        hit = places._load_zips().get(m.group(1))
        if hit:
            lat, lon = hit
            if lon < -150:
                return "Pacific/Honolulu" if lat < 30 else "America/Anchorage"
            if lon < -114.5:
                return "America/Los_Angeles"
            if lon < -101.5:
                return "America/Denver"
            if lon < -86.5:
                return "America/Chicago"
            if lon < -67:
                return "America/New_York"
            return "America/Puerto_Rico"
    return DEFAULT_TZ


def local_today():
    """The visitor's date. Outside a request, US Eastern."""
    tz = getattr(_req, "tz", None) or _zone(DEFAULT_TZ)
    return dt.datetime.now(tz).date() if tz else dt.date.today()


def featured_art(today=None):
    """The student art scheduled for today, if any. See /art and art.json."""
    today = (today or local_today()).isoformat()
    try:
        items = json.loads(ART_PATH.read_text())
    except (OSError, ValueError):
        return None
    for a in items:
        img = str(a.get("image", ""))
        if a.get("start", "") <= today <= a.get("end", "") and (STATIC / img).is_file() and ".." not in img:
            return a
    return None


# Seasonal homepage logos, by month-day. They replace the usual logo between the dates.
SEASONAL_LOGOS = [
    # Holiday wordmarks replace only the word "Wysp"; the logo mark stays. One picture for light pages, one for dark.
    # Only hand-made art (for example a student design sent through art@), never AI-made. Example:
    # {"image": "art/winter-dark.png", "image_light": "art/winter-light.png", "start": "12-01", "end": "01-06",
    #  "alt": "Wysp, drawn by ...", "bulbs": 0},
    # Hand-drawn lights. "lights" is the drawing alone, laid over the letters, which are
    # drawn from static/art/xmas-letters-mask.png in each theme's text colour (see .xm-hand in style.css).
    # "bulbs" gives each bulb's colour in order (r, y, b, g); positions are in style.css (.xm-b0 ...).
    {"image": "art/xmas-dark.png", "image_light": "art/xmas-light.png", "lights": "art/xmas-lights.png",
     "start": "12-01", "end": "12-31", "alt": "Wysp, wrapped in hand-drawn holiday lights", "bulbs": "ygryrrybrbybggrbbyyrbggbgry"},
]


def gleam_span(cfg):
    """The star at the head of the Neon Black light trail (hidden in every other theme)."""
    n = (cfg or {}).get("neon_gleam", 1)
    return (f'<span class="gleam g{n if n in (1, 2, 3, 4) else 1}" aria-hidden="true"></span>'
            '<span class="spark s1" aria-hidden="true"></span><span class="spark s2" aria-hidden="true"></span>')


def seasonal_logo(today=None):
    md = (today or local_today()).strftime("%m-%d")
    for s in SEASONAL_LOGOS:
        inside = s["start"] <= md <= s["end"] if s["start"] <= s["end"] else (md >= s["start"] or md <= s["end"])
        if inside and (STATIC / s["image"]).is_file():
            return s
    return None


def fact_html(n=None):
    facts = load_facts()
    if not facts:
        return ""
    i = (n if n is not None else random.randrange(len(facts))) % len(facts)
    f = facts[i]
    url = f.get("url", "")
    src = f'<a href="{e(url)}" rel="noopener noreferrer">{e(f["source"])}</a>' if url.startswith("https://") else e(f["source"])
    if f.get("own"):
        src += " data, in Wysp's words"
    search = f'<a href="/search?{urllib.parse.urlencode({"q": f["topic"]})}">Search “{e(f["topic"])}”</a>' if f.get("topic") else ""
    by = f'<span>Sent by {e(f["by"])} · <a href="/facts">Send a fact</a></span>' if f.get("by") else ""
    return f"""<aside class="fact" aria-label="Did you know?"><span class="fact-k" aria-hidden="true">✦</span>
<p class="fact-lbl">Did you know?</p><p class="fact-t">{e(f["fact"])}</p>
<p class="fact-links"><span>Source: {src}</span>{by}{search}<a rel="nofollow" href="/?fact={(i + 1) % len(facts)}{f"&amp;otd={_req.otd}" if getattr(_req, "otd", 0) else ""}">Another fact</a></p></aside>"""


WORDS_PATH = HERE / "words.json"
_daily = {}
_daily_lock = threading.Lock()
# On this day skips events with these words, so the block stays gentle for kids.
GRIM = re.compile(r"\b(kill|killed|killing|dies|died|death|dead|war|wars|attack|attacked|bomb|bombing|massacre|murder|"
                  r"shoot|shooting|shot|crash|disaster|execut|assassin|terror|genocide|riot|invade|invasion|battle|"
                  r"earthquake|hurricane|fire|sank|sinks|explosion|hostage|nuclear|weapon|army|troops|slave|abuse|suicide)", re.I)


def daily(key, fn):
    """Fetch something once per day and keep it in memory. The day is the visitor's own date,
    so people in different time zones each see their own day. A failure is retried after 10 minutes."""
    day, now = local_today(), time.time()
    k = (key, day.isoformat())
    with _daily_lock:
        hit = _daily.get(k)
        if hit and (hit[0] or now - hit[1] < 600):
            return hit[0]
    try:
        val = fn(day)
    except Exception:
        val = None
    with _daily_lock:
        _daily[k] = (val, now)
        for old in [x for x in _daily if x[1] < (day - dt.timedelta(days=2)).isoformat()]:
            del _daily[old]
    return val


word_def_ok = answers.word_def_ok


def fetch_word(day=None, word=None):
    words = json.loads(WORDS_PATH.read_text())
    word = word or words[(day or local_today()).toordinal() % len(words)]
    base = os.environ.get("WIKTIONARY_URL", "https://en.wiktionary.org/api/rest_v1/page/definition/")
    data = _get_json(base + urllib.parse.quote(word))
    for entry in data.get("en", []):
        if entry.get("partOfSpeech", "") in ("Symbol", "Letter", "Proper noun"):
            continue
        for d in entry.get("definitions", []):
            text = strip_tags(d.get("definition", "")).strip()
            if text and not GRIM.search(text) and word_def_ok(text):
                return {"word": word, "pos": entry.get("partOfSpeech", ""), "def": text[:240],
                        "url": f"https://en.wiktionary.org/wiki/{urllib.parse.quote(word)}"}
    return None


# Wikipedia's "On this day" text points at its own photos, as in "(pictured)".
# We show no photo there, so those notes come out.
PICTURE_NOTE = re.compile(r"\s*\((?:[^()]*\b)?(?:pictured|illustrated|depicted|shown|portrayed|seen here|photographed)\b[^()]*\)", re.I)


def drop_picture_notes(text):
    return re.sub(r"\s+([,.;:])", r"\1", PICTURE_NOTE.sub("", text)).strip()


# On this day is shown to everyone on the homepage, children included, so it keeps to gentle events:
# science, inventions, arts, exploration, sports and firsts. Anything about crime, courts, violence,
# conflict, disasters, illness or racially charged incidents is skipped.
OTD_SKIP = re.compile(
    r"\b(assault\w*|beat(?:en|ing)?|lynch\w*|rac(?:ial|ism|ist)\w*|segregat\w*|supremac\w*|apartheid|ethnic|hate|"
    r"(?:black|white|asian|hispanic|latino|jewish|muslim|arab)\s+(?:teen\w*|student\w*|m[ae]n|wom[ae]n|people|youths?|boys?|girls?|residents?|americans?|civilians?|population)|"
    r"court\w*|trial|tried|convict\w*|sentenc\w*|arrest\w*|prison\w*|jail\w*|police|crime\w*|criminal\w*|injustice|cause c[ée]l[èe]bre|"
    r"protest\w*|rebel\w*|revolt\w*|coup|uprising|insurgen\w*|militant\w*|violen\w*|rape\w*|sexual\w*|kidnap\w*|hijack\w*|guns?|gunm[ae]n|"
    r"armed|military|soldiers?|navy|fleet|siege|surrender\w*|occup(?:y|ied|ation)|annex\w*|martial|strikes?|airstrike\w*|missile\w*|"
    r"casualt\w*|victims?|wounded|injur\w*|fatal\w*|collaps\w*|derail\w*|capsiz\w*|wreck\w*|flood\w*|tsunami|tornado|cyclone|famine|"
    r"pandemic|epidemic|plague|outbreak|disease|virus|poison\w*|scandal\w*|impeach\w*|deport\w*|expel\w*|persecut\w*|holocaust|nazi\w*|"
    r"concentration camp|hang(?:ed|ing)|burn(?:ed|t|ing)|torture\w*|drown\w*|starv\w*|refugees?|exile\w*|overthr\w*|depos(?:ed|e)|"
    r"dictator\w*|regime|extremis\w*|gang\w*|mafia|drugs?|cartel|smuggl\w*|stab\w*|fight\w*|clash\w*|unrest|violence)\b", re.I)
# Events like these go first when the day has them.
OTD_GOOD = re.compile(r"\b(launch\w*|discover\w*|invent\w*|patent\w*|first|premier\w*|publish\w*|open(?:ed|s)|found(?:ed)?|"
                      r"land(?:ed|s|ing)|record|completed|flight|orbit\w*|telescope|museum|library|park|national park|"
                      r"symphony|opera|novel|album|film|painting|art|science|scientist|astronaut|olympic\w*|won|wins|award\w*|prize)\b", re.I)


def gentle_event(text):
    return bool(text) and not GRIM.search(text) and not OTD_SKIP.search(text)


def fetch_today(day=None):
    t = day or local_today()
    base = os.environ.get("ONTHISDAY_URL", "https://en.wikipedia.org/api/rest_v1/feed/onthisday/selected/")
    data = _get_json(f"{base}{t.month:02d}/{t.day:02d}")
    out = []
    for ev in data.get("selected", []):
        text = drop_picture_notes(strip_tags(ev.get("text", "")))
        if not gentle_event(text):
            continue
        pages = ev.get("pages") or [{}]
        url = (((pages[0].get("content_urls") or {}).get("desktop") or {}).get("page")) or "https://en.wikipedia.org/wiki/Main_Page"
        topic = strip_tags((pages[0].get("titles") or {}).get("normalized", "")) or text[:40]
        out.append({"year": ev.get("year", ""), "text": text[:260], "url": url, "topic": topic})
    out.sort(key=lambda x: 0 if OTD_GOOD.search(x["text"]) else 1)   # stable: keeps Wikipedia's order within each group
    return out[:12] or None


def word_html(w):
    return f"""<aside class="fact mini" aria-label="Word of the day"><span class="fact-k" aria-hidden="true">Aa</span>
<p class="fact-lbl">Word of the day</p><p class="fact-t"><b>{e(w["word"])}</b>{f' <i>({e(w["pos"].lower())})</i>' if w.get("pos") else ""}: {e(w["def"])}</p>
<p class="fact-links"><span>Source: <a href="{e(w["url"])}" rel="noopener noreferrer">Wiktionary</a></span><a href="/search?{urllib.parse.urlencode({"q": w["word"]})}">Search “{e(w["word"])}”</a></p></aside>"""


def today_html(events):
    """One of the day's events; "Another event" steps through the rest."""
    if isinstance(events, dict):
        events = [events]
    i = (getattr(_req, "otd", 0) or 0) % len(events)
    t = events[i]
    nxt = f'<a rel="nofollow" href="/?{urllib.parse.urlencode({"fact": getattr(_req, "fact_n", 0) or 0, "otd": (i + 1) % len(events)})}">Another event</a>' if len(events) > 1 else ""
    day = local_today().strftime("%B %-d")
    return f"""<aside class="fact mini" aria-label="On this day"><span class="fact-k" aria-hidden="true">◷</span>
<p class="fact-lbl">On this day, {e(day)}{f", {e(t['year'])}" if t.get("year") else ""}</p><p class="fact-t">{e(drop_picture_notes(t["text"]))}</p>
<p class="fact-links"><span>Source: <a href="{e(t["url"])}" rel="noopener noreferrer">Wikipedia</a></span><a href="/search?{urllib.parse.urlencode({"q": t["topic"]})}">Search “{e(t["topic"])}”</a>{nxt}</p></aside>"""


def block_html(cfg, fact_n=None, school=False):
    """The fact card, then Word of the day and On this day side by side beneath it."""
    kinds = cfg.get("home_blocks", ["fact", "word", "today"])
    out = fact_html(fact_n) if "fact" in kinds else ""
    small = []
    if "word" in kinds:
        w = daily("word", fetch_word)
        if w:
            small.append(word_html(w))
    if "today" in kinds and not school:      # history can be heavy; school addresses skip it
        t = daily("today", fetch_today)
        if t:
            small.append(today_html(t))
    cards = ([out] if out else []) + small
    if len(cards) < 2:
        return out
    # The cards sit in one row that scrolls sideways like the tool icons and moves
    # on by itself every 10 seconds (static/home.js; never for people who ask for reduced motion).
    return ('<div class="cards-wrap"><button type="button" class="tool-arrow prev" aria-label="Previous card" hidden>‹</button>'
            f'<div class="cards-row" aria-label="Did you know, word of the day and on this day">{"".join(cards)}</div>'
            '<button type="button" class="tool-arrow next" aria-label="Next card" hidden>›</button>'
            f'<p class="cards-dots" aria-hidden="true">{"".join("<span></span>" for _ in cards)}</p></div>')


def suggestions(text, cfg, school, band, prefs):
    """Up to 8 suggestions as someone types: our own list first, then Wikipedia article titles.
    Nothing is written down. Wikipedia only sees the letters typed, sent from our server."""
    if not cfg.get("suggest", True):
        return []
    t = " ".join((text or "").lower().split())[:60]
    if len(t) < 2 or quick.tracking(t) or re.search(r"\d{6,}|@", t):
        return []
    own = list(dict.fromkeys(SUGGEST_LIST + [x.rstrip("?") for x in TRY_ASK + TRY_ASK_KIDS]))
    out = [x for x in own if x.startswith(t) and x != t][:4]
    out += [x for x in own if f" {t}" in f" {x}" and x not in out and x != t][:max(0, 3 - len(out))]
    try:
        lang = "simple" if band == "k5" else "en"
        titles = cached_call("suggest", answers_wiki_titles, (t, lang), 86400)
    except Exception:
        titles = []
    typed = re.findall(r"[a-z0-9]+", t)
    for title in titles:
        low = title.lower()
        if low != t and low not in out and len(out) < 8 and suggest_fits(typed, low):
            out.append(low)
    safe = "strict" if cfg["safe_search_locked"] else prefs.get("safe", "strict")
    if school or cfg.get("school_filter") or safe != "off":
        out = [x for x in out if not blocked_word(x, cfg["blocked_keywords"], cfg["protected_terms"]) and not media.NUDE_TITLE.search(x)]
    return out[:8]


def suggest_fits(typed, title):
    """Wikipedia's search fills gaps loosely ("how many leg" offered "flowers in the dirt"), so a title is
    offered only when it has every word typed so far, the last one as the start of a word."""
    words = re.findall(r"[a-z0-9]+", title)
    if not typed:
        return True
    *whole, last = typed
    return all(w in words or any(x.startswith(w) and len(w) >= 4 for x in words) for w in whole) and any(x.startswith(last) for x in words)


def answers_wiki_titles(t, lang):
    base = os.environ.get("WIKIPEDIA_URL", f"https://{lang}.wikipedia.org/w/api.php")
    d = _get_json(base + "?" + urllib.parse.urlencode({"action": "opensearch", "search": t, "limit": 8, "namespace": 0, "format": "json",
                                                       "redirects": "resolve"}))
    return [str(x) for x in (d[1] if isinstance(d, list) and len(d) > 1 else []) if not re.search(r"\(disambiguation\)|^list of ", str(x), re.I)]


def tab_kinds(cfg, band):
    school = getattr(_req, "school", False)
    return [k for k in ("images", "videos", "audio", "news", "books", "scholar", "teach")
            if cfg.get(k, True) and not (k == "news" and band == "k5") and (k != "teach" or school)]


TAB_LABELS = {"teach": "Teachers"}


def home_tabs(cfg, band):
    return '<label><input type="radio" name="t" value="all" checked><span>All</span></label>' + "".join(
        f'<label><input type="radio" name="t" value="{k}"><span>{TAB_LABELS.get(k, k.title())}</span></label>' for k in tab_kinds(cfg, band))


# Example searches on the homepage, so people find the built-in tools.
# Built-in suggestions, offered as you type before (and alongside) Wikipedia titles.
SUGGEST_LIST = [
    "weather", "weather tomorrow", "time in tokyo", "time in london", "sunset", "sunrise", "days until christmas", "flip a coin", "roll a die",
    "timer 5 minutes", "timer 10 minutes", "stopwatch", "tip calculator", "color picker", "100 usd to eur", "usd to gbp", "calories in a banana",
    "how to boil an egg", "how to make pancakes", "how to tie a tie", "how to take a screenshot", "how to plant tomatoes",
    "why is the sky blue", "why do leaves change color", "how do volcanoes work", "how does photosynthesis work",
    "how many planets are there", "how far is the moon", "how hot is the sun", "how tall is mount everest", "how deep is the ocean",
    "what do pandas eat", "what is a black hole", "what is dna", "what is gravity", "what is the speed of light",
    "who invented the light bulb", "who was the first president", "when was the declaration of independence signed",
    "capital of france", "capital of japan", "population of the united states", "solar system", "dinosaurs", "volcanoes", "photosynthesis",
    "fractions", "multiplication table", "periodic table", "parts of speech", "the water cycle", "american revolution", "civil war",
    "ancient egypt", "ancient rome", "world war 2", "climate change", "the human body", "the heart", "the brain", "plate tectonics",
    "rhymes with cat", "another word for happy", "define curious", "library near me", "pizza near me", "thanksgiving 2027",
    "formula of water", "france facts", "red panda", "monarch butterfly", "bald eagle",
]
TIPS = [("15% of 80", "Calculator"), ("5 miles to km", "Converter"), ("define curious", "Dictionary"),
        ("forecast for Chicago", "Weather"), ("library near me", "Places")]


# ------------------------------------------------- home page extras ----
TRY_ASK = ["what color is figgy pudding?", "how tall is mount everest?", "how many legs does a spider have?",
           "who invented the telephone?", "how far is the moon from earth?", "what do pandas eat?", "why is the sky blue?",
           "how to boil an egg", "what does nasa stand for?", "how deep is the mariana trench?", "when was the eiffel tower built?",
           "what is the capital of australia?", "how long do sea turtles live?", "difference between frogs and toads",
           "how do i take a screenshot on a chromebook?", "who painted the mona lisa?", "how much does a blue whale weigh?"]
TRY_ASK_KIDS = ["how many legs does a spider have?", "what do pandas eat?", "how tall is a giraffe?", "why is the sky blue?",
                "what color is a flamingo?", "how far is the moon from earth?", "who invented the light bulb?",
                "how many bones are in the human body?", "what do koalas eat?", "difference between frogs and toads",
                "how big is the sun?", "what is the largest planet?"]


# ----------------------------------------------------------- offline ----
# A service worker keeps the offline page, its bookshelf and the game on the visitor's device.
# It never stores searches or any other page: it only steps in when a page can't load.

def sw_script(cfg):
    return f'<script src="/static/sw-reg.js?v={WYSP_VERSION}" defer></script>' if cfg.get("offline", True) else ""


# Free, ad-free teaching collections run by publishers, universities, museums and the government.
# A search link is given only where the site has a search page we know works.
TEACHER_SITES = [
    ("OpenStax", "openstax.org", "Free, peer-reviewed textbooks for high school and college, with teacher guides.", "https://openstax.org/subjects", ""),
    ("PhET Interactive Simulations", "phet.colorado.edu", "Free science and math simulations from the University of Colorado Boulder.", "https://phet.colorado.edu/en/simulations/browse", ""),
    ("CK-12", "ck12.org", "Free lessons, practice and simulations for K-12 math and science.", "https://www.ck12.org/", "https://www.ck12.org/search/?q={q}"),
    ("Smithsonian Learning Lab", "learninglab.si.edu", "Millions of museum pictures, recordings and texts, with collections teachers have built.", "https://learninglab.si.edu/", "https://learninglab.si.edu/search?st={q}"),
    ("NASA STEM", "nasa.gov", "Lessons, activities and challenges from NASA for every grade.", "https://www.nasa.gov/learning-resources/", ""),
    ("DocsTeach", "docsteach.org", "Primary sources and ready-made activities from the National Archives.", "https://www.docsteach.org/", ""),
    ("Library of Congress for teachers", "loc.gov", "Primary-source sets, lesson plans and guides from the Library of Congress.", "https://www.loc.gov/programs/teachers/", "https://www.loc.gov/classroom-materials/?q={q}"),
]
TEACHER_HOSTS = {h for _, h, _, _, _ in TEACHER_SITES} | {"pbslearningmedia.org", "khanacademy.org", "smithsonianeducation.org", "edsitement.neh.gov",
                                                         "nationalgeographic.org", "si.edu", "archives.gov", "noaa.gov", "usgs.gov", "nps.gov"}


def youtube_key_saved():
    try:
        return bool(api_key("youtube"))
    except Exception:
        return False


REPORT_REASONS = {"spam": "Spam, ads or a copied page", "broken": "Broken or wrong page", "unsafe": "Not safe for children",
                  "offtopic": "Has nothing to do with my search", "other": "Something else"}


def report_form(q, kind, school=False):
    return f"""<form method="post" action="/report" class="report">
<input type="hidden" name="q" value="{e(q)}"><input type="hidden" name="kind" value="{e(kind)}">
<label>{"Need this for school? Tell your school, and they can fix the list." if school else "Think this was blocked by mistake? Tell us and we'll check the list."}
<input name="note" maxlength="300" placeholder="Optional: what were you looking for?"></label>
<button>This was wrongly blocked</button>
<p class="muted">We save only the search words, today's date and your note. Nothing about you.</p>
</form>"""


def zone_at(lat, lon):
    """The time zone at a point, from Open-Meteo (free, no key), cached for a month."""
    def go(la, lo):
        base = os.environ.get("OPENMETEO_URL", "https://api.open-meteo.com/v1/forecast")
        d = _get_json(base + "?" + urllib.parse.urlencode({"latitude": la, "longitude": lo, "timezone": "auto", "forecast_days": 1,
                                                          "daily": "sunrise"}))
        return str(d.get("timezone") or "")
    return _zone(cached_call("zone", go, (round(lat, 2), round(lon, 2)), 30 * 86400))


def ip_town(school):
    """A rough town from the visitor's connection, from the database file on our own server.
    Not on school addresses, and only when the visitor hasn't set a town. Nothing is stored."""
    if school or not load_config().get("ip_location", True):
        return None
    return geoip.town(getattr(_req, "ip", "") or "")


def guessed_note(town, school):
    """The line under an answer that used the connection's town, with ways to change it."""
    btn = "" if school else ('<button type="button" class="geo-btn" data-geo hidden>Use my exact location instead</button>'
                             f'<script src="/static/geo.js?v={WYSP_VERSION}"></script>')
    return (f'<p class="muted small guess">Near {e(town)}, a rough guess from your internet connection. It isn\'t saved. '
            f'<a href="/settings">Set your town</a></p>{btn}')


SAFE_NEXT = {"strict": "moderate", "moderate": "off", "off": "strict"}
SAFE_LABEL = {"strict": '<span>Safe<span class="ss">Search</span>: On</span>', "moderate": '<span>Safe<span class="ss">Search</span>: Moderate</span>', "off": '<span>Safe<span class="ss">Search</span>: Off</span>'}
SAFE_HINT = {"strict": "Click for moderate: hides explicit pictures and videos only",
             "moderate": "Click to turn SafeSearch off: no filtering at all",
             "off": "Click to turn SafeSearch back on (strict)"}


def safe_toggle(cfg, kind="all"):
    """SafeSearch switch with a small light, shown at the right of the tab row."""
    locked = cfg["safe_search_locked"]
    if locked:
        why = "Locked"
        return (f'<span class="safe-tg is-on is-locked" title="{why}"><span class="led" aria-hidden="true"></span>'
                f'<span>Safe<span class="ss">Search</span>: On</span><span class="visually-hidden"> ({why.lower()})</span></span>')
    cur = (getattr(_req, "prefs", None) or {}).get("safe", "strict")
    cur = cur if cur in SAFE_NEXT else "strict"
    cls = {"strict": " is-on", "moderate": " is-mid", "off": ""}[cur]
    return (f'<button class="safe-tg{cls}" form="safe-form" name="safe" value="{SAFE_NEXT[cur]}" '
            f'title="{SAFE_HINT[cur]}"><span class="led" aria-hidden="true"></span>{SAFE_LABEL[cur]}</button>')


def safe_form():
    back = getattr(_req, "path", "/") or "/"
    return (f'<form id="safe-form" method="post" action="/safe" hidden>'
            f'<input type="hidden" name="back" value="{e(back)}"></form>')
