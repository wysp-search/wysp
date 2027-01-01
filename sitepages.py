"""The homepage and the information pages (about, privacy, for schools, contact, art, offline corner).
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

import answers
import counts
import media
import offline
import opensources as osrc
import places
import today as todaypage
import wdfacts
from core import (
    BAND_LABELS, CORE_VALUE, DEFAULT_THEME, EMAIL_DOMAIN, FACTS_PATH, SCHOOL_TAGLINE, SITE_NAME,
    SOURCE_LABELS, STATIC, TAGLINE, UA, WYSP_VERSION, _get_json, _pool, cached_call, e, mark_svg,
    strip_tags,
)
from guard import token_input
from blend import osw
from trees import tree_about, tree_foot
from pagekit import (
    COMMUNITY_FACTS_PATH, REPORT_REASONS, TEACHER_SITES, TIPS, TRY_ASK, TRY_ASK_KIDS,
    WDFACTS_PATH, _read_list, block_html, daily, featured_art, gentle_event, gleam_span, home_tabs, icon_tags,
    ip_town, listing_tags, local_today, robots_meta, safe_form, safe_toggle, seasonal_logo, site_name_tag, sw_script, youtube_key_saved,
)
from toolcards import (
    calc_card, conv_card, fx_card, periodic_card, picker_card, tool_answer, wordcount_card,
    worldclock_card,
)
from jobs import tryask_status


def try_asking(school=False):
    """Two example questions that show off the answer box. They change every day. Only examples that
    gave a real answer from the free sources at their last check are shown, so an example never
    leads to an empty or wrong-looking answer when Brave is out for the day."""
    st = tryask_status()
    full = TRY_ASK_KIDS if school else TRY_ASK
    pool = [q for q in full if st.get(("k:" if school else "") + q, {}).get("ok")]
    if len(pool) < 2:
        return ""
    i = local_today().toordinal() * 2 % len(pool)
    picks = [pool[i], pool[(i + 1) % len(pool)]]
    links = " or ".join(f'<a href="/search?{urllib.parse.urlencode({"q": q.rstrip("?")})}">{e(q)}</a>' for q in picks)
    return f'<p class="try-ask">Try asking {links}</p>'


_WX_ICON = [("thunder", "⛈"), ("snow", "❄"), ("flurr", "❄"), ("sleet", "🌨"), ("rain", "🌧"), ("shower", "🌦"), ("drizzle", "🌦"),
            ("fog", "🌫"), ("haze", "🌫"), ("smoke", "🌫"), ("partly", "⛅"), ("mostly sunny", "🌤"), ("mostly clear", "🌤"),
            ("cloud", "☁"), ("overcast", "☁"), ("sunny", "☀"), ("clear", "☀"), ("wind", "💨")]


def wx_icon(text):
    t = (text or "").lower()
    return next((ic for k, ic in _WX_ICON if k in t), "🌡")


def home_weather(prefs, school):
    """The small weather in the top corner: the saved town, or (not on school addresses) a rough guess
    from the connection. Waits at most a moment, so a slow weather service never holds up the page."""
    try:
        city = prefs.get("city", "")
        if city:
            fut = _pool.submit(cached_call, "geo", places.geocode, (city, UA, prefs.get("region", "")), 86400)
            g = fut.result(timeout=1.5)
            guessed = False
        else:
            g, guessed = ip_town(school), True
        if not g:
            return ""
        key = (round(g[0], 1), round(g[1], 1))

        def get():
            fc = answers.nws_forecast(g[0], g[1], UA)
            if fc is None:
                fc = answers.open_meteo(g[0], g[1], UA)
            return fc[0] if fc else None
        now = _pool.submit(cached_call, "homewx", lambda *_: get(), key, 600).result(timeout=1.5)
        if not now:
            return ""
    except Exception:
        return ""
    town = g[2].split(",")[0]
    title = "A rough guess from your connection, not saved" if guessed else "Your town from Settings"
    return (f'<details class="hwx"><summary title="{e(title)}"><span class="hwx-i" aria-hidden="true">{wx_icon(now["short"])}</span>'
            f'<span class="hwx-t">{e(now["temp"])}°{e(now["unit"])}</span><span class="hwx-c">{e(town)}</span></summary>'
            f'<div class="hwx-pop"><p><b>{e(g[2])}</b><br>{e(now["name"])}: {e(now["short"])}</p>'
            f'<p><a href="/search?q=weather">Full forecast</a></p>'
            f'<form method="post" action="/city"><label>{"Not your town? " if guessed else "Change town: "}ZIP code or town '
            f'<input name="city" maxlength="60" autocomplete="postal-code" placeholder="17057"></label><button>Save</button></form>'
            f'<p class="muted small">{"A rough guess from your internet connection. It isn\'t saved." if guessed else "Saved in a cookie on your device."}</p></div></details>')


NUDE = re.compile(r"\b(nude|nudes|naked|nudity|topless|bare[- ]breasted|breasts?|erotic|sexual|lingerie|bikini)\b", re.I)


def fetch_potd(day=None):
    """Wikimedia Commons' picture of the day, through Wikipedia's daily feed."""
    t = day or local_today()
    base = os.environ.get("FEATURED_URL", "https://en.wikipedia.org/api/rest_v1/feed/featured/")
    d = _get_json(f"{base}{t.year}/{t.month:02d}/{t.day:02d}").get("image") or {}
    thumb = (d.get("thumbnail") or {}).get("source", "")
    desc = strip_tags(((d.get("description") or {}).get("text") or (d.get("description") or {}).get("html") or ""))
    if not thumb or not desc or thumb.lower().endswith((".webm", ".ogv")):
        return None
    if NUDE.search(desc + " " + (d.get("title") or "")) or not gentle_event(desc):
        return None
    return {"thumb": thumb, "desc": desc, "url": d.get("file_page") or "https://commons.wikimedia.org/wiki/Main_Page",
            "artist": strip_tags((d.get("artist") or {}).get("text") or "")[:60],
            "license": strip_tags((d.get("license") or {}).get("type") or "")[:30]}


def potd_html(p):
    """Picture of the day: a small thumbnail in the top corner; tapping it opens the picture with its credit."""
    desc = p["desc"] if len(p["desc"]) <= 220 else p["desc"][:220].rsplit(" ", 1)[0] + " …"
    credit = " · ".join(e(x) for x in (p["artist"], p["license"]) if x)
    src = e(media.img_url(p["thumb"]))
    return (f'<details class="hpotd"><summary title="Picture of the day" aria-label="Picture of the day">'
            f'<img src="{src}" alt="" loading="lazy"></summary>'
            f'<div class="hwx-pop hpotd-pop"><p class="fact-lbl">Picture of the day</p>'
            f'<a class="potd-big" href="{e(p["url"])}" rel="noopener noreferrer"><img src="{src}" alt="{e(desc)}" loading="lazy"></a>'
            f'<p>{e(desc)}</p><p class="muted small">From <a href="{e(p["url"])}" rel="noopener noreferrer">Wikimedia Commons</a>'
            f'{(" · " + credit) if credit else ""}</p></div></details>')


def home_potd(cfg):
    if not cfg.get("potd", True):
        return ""
    pic = daily("potd", fetch_potd)
    return potd_html(pic) if pic else ""


TOOL_ICONS = [
    ("Calculator", "calculator", '<rect x="5" y="3" width="14" height="18" rx="2.5"/><path d="M8 7h8M8.5 12h.01M12 12h.01M15.5 12h.01M8.5 16h.01M12 16h.01M15.5 16h.01"/>'),
    ("Converter", "unit converter", '<path d="M4 8h13l-3-3M20 16H7l3 3"/>'),
    ("Currency", "currency converter", '<circle cx="12" cy="12" r="8.5"/><path d="M14.8 9.2c-.6-.9-1.6-1.4-2.8-1.4-1.6 0-2.8.8-2.8 2.1 0 3 5.8 1.5 5.8 4.3 0 1.3-1.3 2.1-3 2.1-1.3 0-2.4-.6-3-1.5M12 6v1.8M12 16.3V18"/>'),
    ("Translate", "translate", '<path d="M3.5 5.5h9M8 3.5v2M5.5 5.5c.7 2.7 2.5 4.9 5 6.3M10.5 5.5c-.8 2.9-2.9 5.3-6 6.8"/><path d="M12.5 20.5l4-10 4 10M14 17h5"/>'),
    ("Dictionary", "dictionary", '<path d="M5 4.5A1.5 1.5 0 0 1 6.5 3H19v15H6.5A1.5 1.5 0 0 0 5 19.5z"/><path d="M5 19.5A1.5 1.5 0 0 0 6.5 21H19v-3M9 7.5h6M9 11h4"/>'),
    ("Timer", "timer 5 minutes", '<circle cx="12" cy="13.5" r="7.5"/><path d="M12 13.5V9.5M9.5 3h5M18.5 6.5l1.5-1.5"/>'),
    ("Word count", "word counter", '<path d="M4 6h16M4 10h16M4 14h9M4 18h7"/><path d="M15 16.5h6M15 19.5h6M17 14.5v7M19 14.5v7"/>'),
    ("Clocks", "world clock", '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3c2.5 2.6 3.8 5.6 3.8 9s-1.3 6.4-3.8 9c-2.5-2.6-3.8-5.6-3.8-9S9.5 5.6 12 3z"/>'),
    ("Elements", "periodic table", '<circle cx="12" cy="12" r="1.3"/><ellipse cx="12" cy="12" rx="9.5" ry="3.6"/><ellipse cx="12" cy="12" rx="9.5" ry="3.6" transform="rotate(60 12 12)"/><ellipse cx="12" cy="12" rx="9.5" ry="3.6" transform="rotate(120 12 12)"/>'),
    ("Picker", "random name picker", '<path d="M3 7h4c4 0 6 10 10 10h4M3 17h4c1.6 0 2.8-1.5 3.9-3.4M13.1 10.4C14.2 8.5 15.4 7 17 7h4M18 4l3 3-3 3M18 14l3 3-3 3"/>'),
    ("Tip", "tip calculator", '<path d="M6 3h12v18l-2-1.5-2 1.5-2-1.5-2 1.5-2-1.5L6 21z"/><path d="M9 8h6M9 12h6M9 16h3"/>'),
    ("Dice", "roll a die", '<rect x="4" y="4" width="16" height="16" rx="3.5"/><path d="M8.5 8.5h.01M15.5 8.5h.01M12 12h.01M8.5 15.5h.01M15.5 15.5h.01"/>'),
    ("Color", "color picker", '<path d="M12 3a9 9 0 1 0 0 18c1.2 0 1.8-.8 1.8-1.7 0-1.2-1-1.6-1-2.6 0-1 .8-1.7 1.9-1.7H17a4 4 0 0 0 4-4C21 6.6 17 3 12 3z"/><path d="M7.5 11.5h.01M10 7.5h.01M14.5 7.5h.01"/>'),
    ("Weather", "weather", '<path d="M7 18h10a4 4 0 0 0 .4-8 6 6 0 0 0-11.5 1.6A3.3 3.3 0 0 0 7 18z"/>'),
]


def tool_icons():
    return ('<div class="tool-wrap"><button type="button" class="tool-arrow prev" aria-label="Scroll tools left" hidden>‹</button>'
            '<ul class="tool-row" aria-label="Tools">' + "".join(
        f'<li><a href="/search?{urllib.parse.urlencode({"q": q})}"><span class="ti" aria-hidden="true"><svg viewBox="0 0 24 24">{svg}</svg></span>{e(label)}</a></li>'
        for label, q, svg in TOOL_ICONS) + '</ul><button type="button" class="tool-arrow next" aria-label="Scroll tools right" hidden>›</button>'
        # People can put their own most-used tools first. The order is kept in this
        # browser only (localStorage "wysp-tool-order"); Wysp never sees it. Needs JavaScript.
        '<p class="tool-arrange"><button type="button" class="tool-edit" hidden>Arrange tools</button></p>'
        '<div class="tool-editbar" hidden><span>Use the arrows or drag to put your favorites first. Saved on this device only.</span>'
        ' <button type="button" class="tool-reset">Reset</button> <button type="button" class="tool-done">Done</button></div></div>')


def tips_row(school=False):
    tips = [t for t in TIPS if not (school and t[1] == "Places") and t[1] not in ("Calculator", "Converter", "Weather")]
    links = "".join(f'<li><a href="/search?{urllib.parse.urlencode({"q": q})}" title="{e(label)}"><span class="tip-k">{e(label)}</span> {e(q)}</a></li>' for q, label in tips)
    return tool_icons() + f'<ul class="tips tips-short" aria-label="Things to try">{links}<li><a href="/tips" class="tip-all">All tips →</a></li></ul>'


def tips_html(school=False):
    ex = lambda q: f'<a href="/search?{urllib.parse.urlencode({"q": q})}">{e(q)}</a>'
    places_part = "" if school else f"""
<h3>Places near you</h3>
<p>Add "near me" to a search, such as {ex("pizza near me")} or {ex("library near me")}, for a map and a list from OpenStreetMap.
Set your ZIP code or town in <a href="/settings">Settings</a>, or press "Use my location" when it's offered. Your location stays in a cookie on your own device.</p>"""
    return f"""<article class="prose">
<h2>Things Wysp can do</h2>
<p>Everything here is worked out by plain rules or comes straight from a public source. None of it is AI.</p>
<h3>Quick answers at the top of your results</h3>
<ul>
<li><b>Calculator:</b> {ex("15% of 80")}, {ex("sqrt(144) + 3^2")}, {ex("what is 7*6")}</li>
<li><b>Unit converter:</b> {ex("5 miles to km")}, {ex("100 f in c")}, {ex("2 cups in ml")}</li>
<li><b>Dictionary:</b> {ex("define curious")} (from Wiktionary)</li>
<li><b>Translate:</b> {ex("cat in spanish")}, {ex("how do you say thank you in latvian")}, {ex("translate")} (words and common phrases from Wiktionary's translation tables, written by people; no machine translation)</li>
<li><b>Weather:</b> {ex("weather")} uses your town from Settings, or try {ex("weather in Denver")} (US only, from the National Weather Service)</li>
<li><b>Encyclopedia panel:</b> search a topic such as {ex("Amelia Earhart")} for a Wikipedia summary and quick facts</li>
<li><b>Currency:</b> {ex("100 usd to eur")} (European Central Bank daily rates)</li>
<li><b>Time and dates:</b> {ex("time in tokyo")}, {ex("sunset")}, {ex("days until christmas")}, {ex("when is thanksgiving 2027")}</li>
<li><b>Words:</b> {ex("rhymes with cat")}, {ex("another word for happy")}</li>
<li><b>Science and places:</b> {ex("formula of caffeine")}, {ex("france facts")}, {ex("calories in a banana")}</li>
<li><b>Little tools:</b> {ex("timer 10 minutes")}, {ex("stopwatch")}, {ex("flip a coin")}, {ex("roll 2 dice")}, {ex("tip on $45")}, {ex("color picker")}</li>
<li><b>For class and homework:</b> {ex("word counter")}, {ex("random name picker")}, {ex("random number between 1 and 30")}, {ex("world clock")}</li>
<li><b>Words:</b> {ex("dictionary")}, {ex("define curious")}, {ex("synonyms for happy")}</li>
<li><b>Study help:</b> {ex("algebra help")}, {ex("slope practice")}, {ex("balancing equations practice")}, {ex("compound interest calculator")}, or open <a href="/students">study help</a></li>
<li><b>Chemistry:</b> {ex("periodic table")}, {ex("atomic number of gold")}, {ex("element 6")}</li>
<li><b>Tracking numbers:</b> paste a UPS, FedEx or USPS number for a link to the carrier. Wysp never sends it to a search engine.</li>
</ul>{places_part}
<h3 id="tools">Search tools</h3>
<ul>
<li><b>"Exact words":</b> put words in quotes, such as {ex('"the great gatsby"')}</li>
<li><b>Leave a word out:</b> put a minus sign in front, such as {ex("jaguar -car")}</li>
<li><b>One site only:</b> {ex("volcanoes site:nasa.gov")}</li>
<li><b>PDFs only:</b> {ex("water cycle filetype:pdf")}</li>
<li><b>By date:</b> press <b>Tools</b> above your results and pick Past day, week, month or year</li>
</ul>
<h3>Tabs</h3>
<p>Pick a tab above the search box, or switch tabs on the results page. Pick News, Books or Scholar and press Search with the box empty to see <b>Discover</b>: science stories, books for the season and authors' birthdays, and new research, picked by the calendar and the same for everyone.</p>
<ul>
<li><b>Images</b> and <b>Videos</b>: from museums, NASA, the Library of Congress, the Internet Archive and the open web</li>
{"" if school else "<li><b>News</b>: recent headlines from public news feeds</li>"}
<li><b>Books</b>: from Open Library and the Internet Archive, many free to read or borrow</li>
<li><b>Scholar</b>: research papers from OpenAlex, with free copies marked</li>
</ul>
<h3>Under each result</h3>
<ul>
<li><b>Cite</b>: a ready-made citation in MLA or APA style, for school papers</li>
<li><b>Archived copy</b>: the Internet Archive's saved copy, for pages that have moved or vanished</li>
<li><b>Report</b>: tell us a result is spam, broken, unsafe or off topic, so we can push it down</li>
</ul>
<h3>Your settings</h3>
<ul>
<li><b>SafeSearch switch</b>: the button with the little light. Green is on, amber is moderate, grey is off.{" Your school sets it here." if school else ""}</li>
<li><b>Light or dark look</b>, and your country and town, in <a href="/settings">Settings</a></li>
<li><a href="/default">Make Wysp your default search</a> in your browser</li>
</ul>
</article>"""


def today_chip(band=""):
    """One glowing line under the search box pointing to Today on Wysp,
    naming today's classic film (or whatever pick exists). Same for everyone that day."""
    try:
        p = todaypage.picks(local_today(), band)
    except Exception:
        return ""
    lead = p.get("film") or p.get("book") or p.get("learn")
    if not lead:
        return ""
    more = sum(1 for v in p.values() if v) - 1
    tail = (f'<span class="tc-long"> and {more} more free picks</span><span class="tc-short"> + {more} more</span>' if more > 0 else "")
    return (f'<a class="today-chip" href="/today"><span class="tc-dot" aria-hidden="true"></span>'
            f'<span class="tc-txt"><span class="tc-long">Today on Wysp:</span><span class="tc-short">Today:</span> <b>{e(lead["title"])}</b>{tail}</span>'
            f'<span class="tc-go" aria-hidden="true">&rarr;</span></a>')


def home(cfg, prefs, band, school=False, fact_n=None):
    notice = f'<p class="notice">{e(cfg["notice"])}</p>' if cfg.get("notice") else ""
    chips = "".join(f'<li><a href="/search?{urllib.parse.urlencode({"q": t})}">{e(t)}</a></li>' for t in cfg.get("home_topics", [])[:6])
    art = featured_art()
    if art:
        credit = e(art.get("credit", "a student artist"))
        logo = f"""<figure class="art-logo"><img src="/static/{e(art['image'])}" alt="{e(SITE_NAME)}: {e(art.get('alt', 'student artwork'))}">
<figcaption>Logo by {credit} · <a href="/art">Student art</a></figcaption></figure><h1 class="visually-hidden">{e(SITE_NAME)}</h1>"""
    elif cfg.get("seasonal_logos", True) and seasonal_logo():
        sl = seasonal_logo()
        light = sl.get("image_light") or sl["image"]
        if sl.get("lights") and (STATIC / sl["lights"]).is_file():
            glows = "".join(f'<span class="xm-glow xm-b{i} xm-c{k}" aria-hidden="true"></span>'
                            for i, k in enumerate(str(sl.get("bulbs", ""))) if k in "rybg")
            logo = (f'<h1 class="logo festive">{mark_svg(cfg, "mk-home")}<span class="xm-hand">'
                    f'<span class="xm-letters" aria-hidden="true"></span>'
                    f'<img class="xm-lights" src="/static/{e(sl["lights"])}?v={WYSP_VERSION}" alt="{e(sl["alt"])}">{glows}</span></h1>')
        else:
            logo = (f'<h1 class="logo festive">{mark_svg(cfg, "mk-home")}'
                    f'<span class="xm-wrap"><img class="xm xm-light" src="/static/{e(light)}?v={WYSP_VERSION}" alt="{e(sl["alt"])}">'
                    f'<img class="xm xm-dark" src="/static/{e(sl["image"])}?v={WYSP_VERSION}" alt=""></span></h1>')
    else:
        logo = f'<h1 class="logo">{mark_svg(cfg, "mk-home")}{e(SITE_NAME)}</h1>'
    if school:
        lock = "SafeSearch locked by your school" if cfg["safe_search_locked"] else "SafeSearch on"
        top_left = f'<span class="band">{e(BAND_LABELS[band])} · {e(lock)}</span>'
        nav = '<a href="/students">Study</a><a href="/lists">Block lists</a><a href="/privacy">Privacy</a><a href="/settings">Settings</a>'
        tagline = SCHOOL_TAGLINE
        foot = '<span>Set up by your school</span><span>Becoming a nonprofit · <a href="https://github.com/wysp-search/wysp" rel="noopener">Open source</a></span><a href="/offline">Offline corner</a>'
        placeholder = "Search the web"
    else:
        top_left = "<span></span>"
        nav = '<a href="/about">About</a><a href="/students">Study</a><a href="/skills">Skills</a><a href="/for-schools">Schools</a><a href="/art">Art</a><a href="/privacy">Privacy</a><a href="/settings">Settings</a>'
        tagline = TAGLINE
        foot = f'<span>Becoming a nonprofit · <a href="https://github.com/wysp-search/wysp" rel="noopener">Open source</a> · <a href="/default">Make Wysp your default</a></span>{tree_foot(cfg, school)}<span><a href="/offline">Offline corner</a> · <a href="/contact">Contact</a></span>'
        placeholder = "Search the web privately"
    promises = ("<li>No ads</li><li>No AI answers</li>" if school else
                '<li><a href="/ad-free-search">No ads</a></li><li><a href="/no-ai-search">No AI answers</a></li>') + "<li>No tracking</li>"
    fact = block_html(cfg, fact_n, school) if cfg.get("show_facts", True) else ""
    return f"""<!doctype html>
<html lang="en" data-theme="{e(prefs.get('theme', DEFAULT_THEME))}">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
{listing_tags(SITE_NAME + ": " + tagline, school)}
{robots_meta()}{"" if school else site_name_tag()}
<link rel="stylesheet" href="/static/style.css?v={WYSP_VERSION}">
{icon_tags(school)}
<link rel="search" type="application/opensearchdescription+xml" title="{e(SITE_NAME)}" href="/opensearch.xml"></head>
<body class="home" data-day="{local_today().isoformat()}">
<header class="home-top">{top_left}<div class="top-r"><nav>{nav}</nav><div class="today-c">{home_potd(cfg)}{home_weather(prefs, school) if cfg.get("home_weather", True) else ""}</div></div></header>
<main class="hero">
  {logo}
  <p class="tagline">{e(tagline)}</p>
  {notice}
  <form action="/search" method="get" role="search" class="home-form">{token_input()}
  <div class="hrow"><fieldset class="htabs"><legend class="visually-hidden">Search for</legend>
    {home_tabs(cfg, band)}
  </fieldset>{safe_toggle(cfg)}</div>
  <div class="sbox big">
    <input name="q" placeholder="{placeholder}" aria-label="Search" autofocus autocomplete="off">
    <button>Search</button>{gleam_span(cfg)}
  </div>
  </form>{"" if cfg["safe_search_locked"] else safe_form()}
  <ul class="promises">{promises}</ul>
  {today_chip(band if school else "")}
  {try_asking(school)}
  {f'<ul class="chips" aria-label="Try a topic">{chips}</ul>' if chips else ''}
  {tips_row(school)}
  <div id="home-blocks">{fact}</div>
  {'' if school else f'<p class="value"><a href="/about">{e(CORE_VALUE)}</a></p>'}
</main>
<footer class="home-foot">{foot}</footer>
<script src="/static/tz.js?v={WYSP_VERSION}"></script>
<script src="/static/home.js?v={WYSP_VERSION}"></script>
<script src="/static/calm.js?v={WYSP_VERSION}" defer></script>
{f'<script src="/static/suggest.js?v={WYSP_VERSION}" defer></script>' if cfg.get("suggest", True) else ""}
{sw_script(cfg)}
</body></html>"""


def sw_js(cfg):
    if not cfg.get("offline", True):
        # Switched off in admin: remove the saved copy and the worker itself.
        return """self.addEventListener("install", function () { self.skipWaiting(); });
self.addEventListener("activate", function (e) {
  e.waitUntil(caches.keys().then(function (ks) { return Promise.all(ks.filter(function (k) { return k.indexOf("wysp-offline-") === 0; }).map(function (k) { return caches.delete(k); })); })
    .then(function () { return self.registration.unregister(); }));
});"""
    books_v, _ = offline.shelf_json()
    v = WYSP_VERSION
    files = ["/offline", f"/static/style.css?v={v}", f"/static/offline.js?v={v}", f"/static/tools.js?v={v}", f"/static/favicon.svg?v={v}", "/static/icon-neon.svg", "/static/icon-neon-48.png"]
    return f"""// Wysp's offline helper. It keeps a copy of the offline page, its books and the game on this
// device, and shows that page only when another page can't load. It never saves searches.
var CACHE = "wysp-offline-{v}-{books_v}";
var FILES = {json.dumps(files)};
var BOOKS = "/offline/books.json?v={books_v}";
self.addEventListener("install", function (e) {{
  e.waitUntil(caches.open(CACHE).then(function (c) {{
    return c.addAll(FILES).then(function () {{ return c.add(BOOKS).catch(function () {{}}); }});
  }}).then(function () {{ return self.skipWaiting(); }}));
}});
self.addEventListener("activate", function (e) {{
  e.waitUntil(caches.keys().then(function (ks) {{
    return Promise.all(ks.filter(function (k) {{ return k.indexOf("wysp-offline-") === 0 && k !== CACHE; }}).map(function (k) {{ return caches.delete(k); }}));
  }}).then(function () {{ return self.registration.navigationPreload ? self.registration.navigationPreload.enable() : null; }})
    .then(function () {{ return self.clients.claim(); }}));
}});
self.addEventListener("fetch", function (e) {{
  var r = e.request, u = new URL(r.url);
  if (r.method !== "GET" || u.origin !== self.location.origin) return;
  if (u.pathname.indexOf("/skills/file/") === 0) {{
    // A guide saved from Skills & Trades opens from this device (also offline); others come from the server.
    e.respondWith(caches.open("wysp-saved").then(function (c) {{ return c.match(u.pathname); }}).then(function (m) {{ return m || fetch(r); }}));
    return;
  }}
  if (r.mode === "navigate") {{
    e.respondWith(Promise.resolve(e.preloadResponse).then(function (p) {{ return p || fetch(r); }})
      .then(function (res) {{
        // Visiting the offline page online refreshes the saved copy (and the saved currency rates in it).
        if (u.pathname === "/offline" && !u.search && res && res.ok) {{ var cp = res.clone(); caches.open(CACHE).then(function (c) {{ return c.put("/offline", cp); }}); }}
        return res;
      }})
      .catch(function () {{ return caches.open(CACHE).then(function (c) {{ return c.match("/offline"); }}); }}));
    return;
  }}
  var key = u.pathname === "/offline/books.json" ? BOOKS : u.pathname + u.search;
  if (FILES.indexOf(key) >= 0 || key === BOOKS) {{
    e.respondWith(caches.open(CACHE).then(function (c) {{ return c.match(key).then(function (m) {{ return m || fetch(r); }}); }}));
  }}
}});
"""


# ------------------------------------------------------ offline tools ----
# The tools that need no internet are also built into the offline corner, so they keep working
# with no connection. A search made while offline (say "timer") lands on the offline page, which
# opens the matching tool (static/offline.js).

def chance_card():
    """Dice and coin flip that roll in the browser, for the offline corner (the search answers roll on the server)."""
    opt = lambda vals, sel: "".join(f'<option{" selected" if v == sel else ""}>{v}</option>' for v in vals)
    return (f'<aside class="answer tool chance" data-tool="chance"><p class="a-q">Dice and coin</p>'
            f'<p class="a-big ch-out" aria-live="polite">🎲</p><p class="ch-sum muted"></p>'
            f'<p class="t-btns" hidden><button type="button" data-act="roll">Roll</button> '
            f'<label><select class="ch-n" aria-label="How many dice">{opt(range(1, 7), 1)}</select> '
            f'{"dice"} with <select class="ch-s" aria-label="Sides">{opt((4, 6, 8, 10, 12, 20, 100), 6)}</select> sides</label> '
            f'<button type="button" data-act="coin" class="btn-2">Flip a coin</button></p>'
            f'<noscript><p class="muted small">Dice need JavaScript here.</p></noscript>'
            f'<p class="muted small">Rolled fairly on your own device.</p></aside>')


OFFLINE_TOOLS = [  # (key, label, words that open it from an offline search)
    ("calc", "Calculator", "calculator calc scientific"), ("conv", "Converter", "convert converter unit units"),
    ("fx", "Currency", "currency exchange usd eur dollars euros"), ("timer", "Timer", "timer countdown"),
    ("stopwatch", "Stopwatch", "stopwatch"), ("wc", "Word count", "word count counter character characters"),
    ("picker", "Picker", "picker pick name names group groups random"), ("chance", "Dice and coin", "dice die roll coin flip heads tails"),
    ("wclock", "Clocks", "clock clocks time zone zones world"), ("ptable", "Elements", "periodic element elements atomic"),
    ("tip", "Tip", "tip"), ("color", "Color", "color colour hex rgb"),
]


def offline_tools_html(cfg):
    strip = lambda h: re.sub(r'<script src="/static/tools\.js[^"]*"></script>', "", h or "")
    cards = {
        "calc": calc_card(), "conv": conv_card(), "chance": chance_card(),
        "timer": tool_answer("timer 5 minutes", {}, False, cfg), "stopwatch": tool_answer("stopwatch", {}, False, cfg),
        "wc": wordcount_card(), "picker": picker_card(), "wclock": worldclock_card(), "ptable": periodic_card(),
        "tip": tool_answer("tip calculator", {}, False, cfg), "color": tool_answer("color picker", {}, False, cfg),
    }
    if osw(cfg, "frankfurter"):
        try:
            rates, day = cached_call("fx", osrc.rates, ("USD", UA), 3 * 3600)
            if rates:
                cards["fx"] = (fx_card(1.0, "USD", "EUR", rates, day)
                               .replace("</aside>", '<p class="muted small fx-saved">These are the rates saved the last time this '
                                        'page was loaded online, so they may be out of date.</p></aside>', 1))
        except Exception:
            pass
    tools = [t for t in OFFLINE_TOOLS if cards.get(t[0])]
    nav = "".join(f'<li><button type="button" data-k="{k}" data-w="{e(w)}" aria-pressed="false">{e(label)}</button></li>' for k, label, w in tools)
    panels = "".join(f'<div class="off-tool" data-k="{k}" hidden>{strip(cards[k])}</div>' for k, _, _ in tools)
    return (f'<section class="tools-card card" id="off-tools" aria-labelledby="ot-h"><h2 id="ot-h">Tools</h2>'
            f'<p class="muted small">These work with no connection. Pick one:</p>'
            f'<ul class="off-tools-nav">{nav}</ul>{panels}'
            f'<p class="muted small ot-net">Translate, the dictionary and the weather need the internet.</p>'
            f'<script src="/static/tools.js?v={WYSP_VERSION}"></script></section>')


def offline_html(cfg, qs):
    books = offline.shelf()
    _td = local_today()
    pick = offline.todays_pick(books, _td.toordinal(), _td.month)
    key = qs.get("read", [""])[0]
    book = next((b for b in books if b["key"] == key), None)
    if book:
        per = 40
        n = max(1, -(-len(book["paras"]) // per))
        try:
            p = max(1, min(n, int(qs.get("p", ["1"])[0])))
        except ValueError:
            p = 1
        paras = []
        for t in book["paras"][(p - 1) * per:p * per]:
            if t.startswith("## "):
                paras.append(f"<h3>{e(t[3:])}</h3>")
            elif "\n" in t:
                paras.append(f'<p class="verse">{e(t).replace(chr(10), "<br>")}</p>')
            else:
                paras.append(f"<p>{e(t)}</p>")
        nav = " ".join(x for x in (
            f'<a href="/offline?read={e(key)}&amp;p={p - 1}">← Back</a>' if p > 1 else "",
            f'<span class="muted">Page {p} of {n}</span>',
            f'<a href="/offline?read={e(key)}&amp;p={p + 1}">Next →</a>' if p < n else "") if x)
        return f"""<section class="off-read nojs-read"><p><a href="/offline">← Bookshelf</a></p>
<h1>{e(book["title"])}</h1><p class="muted">{e(book["author"])} · public domain</p>
<div class="reader-text">{"".join(paras)}</div><p class="rd-nav">{nav}</p></section>"""
    shelf = "".join(
        f'<li data-key="{e(b["key"])}" title="{e(b["blurb"])}"><a href="/offline?read={e(b["key"])}"><b>{e(b["title"])}</b></a>'
        f'<span class="muted">{e(b["author"])}</span><span class="blurb">{e(b["blurb"])}</span></li>' for b in books)
    return f"""<section class="offline">
<div class="off-head">
<h1>Offline corner</h1>
<p class="off-status" id="off-status">This page also works with no connection. Once you've visited Wysp, your browser keeps a copy of it, with a few books, a little game and the everyday tools, on your device.</p>
<p class="off-retry" id="off-retry" hidden><button type="button" id="off-reload">Try again</button></p>
</div>
<div class="off-grid">
<section class="game-card card" aria-labelledby="sc-h">
<h2 id="sc-h">Spark Catcher</h2>
<p class="muted small">Steer the Orbit Wisp through the sky. Tap, click or press Space to change direction. Catch sparks, dodge the clouds. It gets faster as you go.</p>
<div class="sc-wrap"><canvas id="sc" width="640" height="300" tabindex="0" aria-label="Spark Catcher game. Press Space or tap to start and to change direction." aria-describedby="sc-score"></canvas></div>
<p class="sc-bar"><span id="sc-score" aria-live="polite">Best score: <b id="sc-best">0</b></span> <button type="button" id="sc-pause" hidden>Pause</button></p>
<noscript><p class="note">The game needs JavaScript. The books below work without it.</p></noscript>
<p class="muted small">Sparks: blue 1 point, purple 2, pink 5. Your best score stays in this browser only.</p>
</section>
<section class="shelf-card card" aria-labelledby="sh-h">
<h2 id="sh-h">Bookshelf</h2>
{f'<p class="pick">Today&rsquo;s pick: <a href="/offline?read={e(pick["key"])}" data-key="{e(pick["key"])}">{e(pick["title"])}</a></p>' if pick else ""}
<ul class="shelf" id="shelf">{shelf}</ul>
<p class="muted small">Short classics in the public domain, kept on your device for reading offline. The poems come word for word from Wikisource. Wysp remembers your page in this browser only.</p>
</section>
{offline_tools_html(cfg)}
</div>
<section class="off-read" id="reader" hidden>
<div class="rdbar"><button type="button" id="rd-close">← Bookshelf</button><button type="button" id="rd-toc" hidden>☰ Contents</button><span class="sp"></span><span class="muted ch" id="rd-where"></span></div>
<div class="rdprog" id="rd-prog" role="img"></div>
<div id="rd-contents" hidden>
<h2 id="rd-title"></h2><p class="muted" id="rd-author"></p>
<p><button type="button" class="rd-go" id="rd-go"></button> <span class="muted small" id="rd-or"></span></p>
<p class="rd-findp" id="rd-findp" hidden><input type="search" id="rd-find" aria-label="Find in the contents" autocomplete="off"></p>
<ol class="rd-cont" id="rd-list"></ol>
</div>
<div id="rd-page" hidden>
<p class="muted rd-chl" id="rd-chl"></p><h2 id="rd-cht"></h2>
<div class="reader-text" id="rd-text" aria-live="polite"></div>
<div class="rd-foot"><button type="button" id="rd-prev">← Back a page</button><span class="mid" id="rd-pg"></span><button type="button" id="rd-next">Next page →</button></div>
<a class="rd-nextch" id="rd-nextch" href="#" hidden><span><small id="rd-nextl">Next</small><span id="rd-nextt"></span></span><b aria-hidden="true">→</b></a>
</div>
</section>
</section>
<script src="/static/offline.js?v={WYSP_VERSION}"></script>"""


def default_html(host):
    url = f"https://{e(host)}/search?q=%s"
    return f"""<article class="prose">
<h2>Make Wysp your default search</h2>
<p>Then every search you type in the address bar goes to Wysp. You can switch back any time the same way.</p>
<h3>Chrome</h3>
<ol><li>Search for anything on Wysp once, so Chrome learns about it.</li>
<li>Open <b>Settings</b>, then <b>Search engine</b>, then <b>Manage search engines and site search</b>.</li>
<li>Find <b>Wysp</b> under "Inactive shortcuts" or "Site search" and choose <b>Make default</b>.</li>
<li>If Wysp isn't listed, click <b>Add</b> next to "Site search". Name: <code>Wysp</code>. Shortcut: <code>wysp</code>. URL: <code>{url}</code>. Then choose <b>Make default</b>.</li></ol>
<h3>Edge</h3>
<ol><li>Search on Wysp once.</li>
<li>Open <b>Settings</b>, then <b>Privacy, search, and services</b>, then <b>Address bar and search</b>, then <b>Manage search engines</b>.</li>
<li>Next to <b>Wysp</b>, open the <b>…</b> menu and choose <b>Make default</b>. If it isn't listed, click <b>Add</b> and use the URL <code>{url}</code>.</li>
<li>Back on the last page, set "Search engine used in the address bar" to <b>Wysp</b>.</li></ol>
<h3>Firefox</h3>
<ol><li>On any Wysp page, right-click the address bar and choose <b>Add "Wysp"</b>. (Or click the magnifying glass at the left of the address bar, then the Wysp icon with a green plus.)</li>
<li>Open <b>Settings</b>, then <b>Search</b>, and choose <b>Wysp</b> under "Default Search Engine".</li></ol>
<h3>Safari</h3>
<p>Safari only offers a short built-in list, so Wysp can't be its default yet. Bookmark <a href="/">{e(host)}</a> instead.</p>
<h3>Phones</h3>
<p>On Android, Chrome adds Wysp after you search on it once: open <b>Settings</b>, then <b>Search engine</b>. On iPhone, Firefox lets you add Wysp under <b>Settings</b>, then <b>Search</b>, then <b>Add search engine</b>, using the URL above.</p>
<p class="muted">Wysp uses the standard OpenSearch format, so most browsers find it by themselves.</p>
</article>"""


def about_html(cfg=None, school=False):
    return f"""<article class="prose">
<h2>About {e(SITE_NAME)}</h2>
<blockquote class="core-value">{e(CORE_VALUE)}</blockquote>
<p>{e(SITE_NAME)} is a search engine being set up as a nonprofit. It shows a plain list of links to the pages that answer your question. There are no ads, no AI-written answers and no tracking, and nobody pays to rank higher.</p>
<h3>Where results come from</h3>
<ul>
<li><b>The Wysp index,</b> our own index of trusted learning sites, built by our crawler, <a href="/bot">WyspBot</a>.</li>
<li><b>Independent web indexes</b> such as Mojeek and Brave, which run their own crawlers, and <a href="https://marginalia-search.com" rel="noopener noreferrer">Marginalia</a>, which finds the small, non-commercial web (its results are shared under CC BY-NC-SA 4.0), and <a href="https://wiby.me" rel="noopener noreferrer">Wiby</a>, a hand-built index of hobbyist and classic web pages.</li>
<li><b>Open knowledge</b> such as Wikipedia and the Library of Congress.</li>
</ul>
<p>We blend them into one list and show which sources returned each result, so you can see why it's there.</p>
<h3>What you get with {e(SITE_NAME)}</h3>
<ul class="perks">
<li><b>Free books.</b> Over 70,000 free classics from Project Gutenberg, plus Internet Archive books to read online or borrow free, all in the Books tab.</li>
<li><b>Free audiobooks and audio.</b> LibriVox audiobooks read by volunteers, old-time radio, historic recordings from the Library of Congress, and science podcasts from NPR and NASA, in the Audio tab.</li>
<li><b>Learning videos.</b> NASA videos, classic educational films from the Internet Archive, and videos from trusted learning channels.</li>
<li><b>Pictures you can use.</b> Openverse, NASA, the Cleveland Museum of Art, the Art Institute of Chicago and The Met. Each picture shows its license, so you know how you may use it.</li>
<li><b>Answers in the source's own words.</b> Questions get a sentence quoted word for word from a trusted page, with a link to it. Weather, maths, unit conversions and definitions are worked out or looked up for you. No AI writes any of it.</li>
<li><b>Real research.</b> The Scholar tab searches OpenAlex, PubMed and arXiv, and every result has a ready-made MLA or APA citation.</li>
<li><b>History and primary sources.</b> Letters, photos, maps and recordings from the Library of Congress, and an archived copy from the Internet Archive when a page has moved or vanished.</li>
<li><b>Study help.</b> Free lessons from OpenStax, Illustrative Mathematics, Khan Academy, PhET and Purdue OWL, gathered by the topics students get stuck on, with practice problems that show every step and simple money calculators. <a href="/students">Study help</a>.</li>
<li><b>For teachers.</b> Free lessons and tools from OpenStax, PhET, CK-12, the Smithsonian, NASA STEM and DocsTeach, gathered on <a href="/teachers">one page</a>.</li>
<li><b>Discover.</b> Fresh books, news, science, pictures, videos and audio on the home page. Everyone sees the same picks, every source is named, and nothing is ranked by clicks.</li>
</ul>
<h3>What we promise</h3>
<ul>
<li>No ads, and no paid placement.{"" if school else ' <a href="/ad-free-search">What ad-free means here</a>.'}</li>
<li>No AI answers. You read the sources yourself.{"" if school else ' <a href="/no-ai-search">Search without AI answers</a>.'}</li>
<li>No tracking: no search logs, no profiles, no tracking cookies. <a href="/privacy">How privacy works</a>.</li>
<li>Our block lists are public, so you can see what is filtered and why. <a href="/lists">See the lists</a>.</li>
</ul>
{public_counts_html(cfg or {})}
<p>{e(SITE_NAME)} is free for everyone and free for every school. <a href="/for-schools">For schools</a> · <a href="/art">Student art</a> · <a href="/contact">Contact</a></p>
{"" if school or not cfg else tree_about(cfg)}
</article>"""


def more_links_html(links):
    # Just links: the search bar at the top of the page is enough.
    return f"""<h3>More about {e(SITE_NAME)}</h3>
<p>{" · ".join(f'<a href="{h}">{t}</a>' for h, t in links)}</p>"""


def ad_free_html():
    # Google took the first version of this page for an empty "no results" page (a "soft 404"), because it was short and
    # nearly every line began with "No". Keep the wording here positive and say what people do get.
    n = e(SITE_NAME)
    ex = lambda q: f'<a href="/search?{urllib.parse.urlencode({"q": q})}">{e(q)}</a>'
    return f"""<article class="prose">
<h2>An ad-free search engine that's free for everyone</h2>
<p>{n} is a search engine where every result earns its place. The whole page is given to links that match your search, from the first line to the last. It's free to use, and it works in any browser without an account.</p>
<h3>What you see when you search</h3>
<ul>
<li><b>Real matches first.</b> The top link is there because it fits your words, and money never changes the order.</li>
<li><b>The source of every link.</b> Each result shows which index or library found it, so you can judge it for yourself.</li>
<li><b>A calm page.</b> Links, a short description under each one, and sometimes a quick answer or a quote with its source.</li>
<li><b>Tabs for what you need.</b> Images, videos, audio, news, books and scholarly papers each have their own tab.</li>
</ul>
<h3>Why ads matter in search</h3>
<p>Most search engines are paid for by advertisers. Companies bid to appear for certain words, and their links are placed above or between the ordinary results. They are usually marked with a small label such as "Sponsored" or "Ad", which is easy to miss, especially on a phone.</p>
<p>Ads can also be a reason to collect information about you, because knowing what someone searches for helps decide which ads to show them. {n} has nothing to sell to advertisers, so it keeps your searches private and stores no search logs. <a href="/privacy">How {n} keeps your searches private</a>.</p>
<h3>Three ways to search without ads</h3>
<ol>
<li><b>Use an ad-free search engine</b> such as {n}. The page is clean from the start, on every device.</li>
<li><b>Pay for one.</b> Some search engines charge a monthly fee instead of showing ads.</li>
<li><b>Add an ad blocker</b> to your browser. It hides many ads on the search engine you already use, and on other websites too.</li>
</ol>
<p>The websites you open from {n} choose their own ads, so an ad blocker can still be handy alongside it.</p>
<h3>Where the results come from</h3>
<p>{n} blends its own index of trusted learning sites with independent web indexes such as Brave, Mojeek and Marginalia, and open sources such as Wikipedia and the Library of Congress. Our own crawler, <a href="/bot">WyspBot</a>, adds pages from science agencies, museums, libraries and open textbooks every night.</p>
<h3>Who runs {n}</h3>
<p>We believe knowledge should be freely accessible and unbiased for those who seek it. {n} is being set up as a nonprofit, and its code is <a href="https://github.com/wysp-search/wysp" rel="noopener">open source</a>, so anyone can check how results are ordered.</p>
<h3>Searches to start with</h3>
<p>{ex("how do volcanoes form")} · {ex("history of the telephone")} · {ex("easy bread recipe")}</p>
{more_links_html([("/default", f"Make {n} your default search engine"), ("/for-schools", f"{n} for schools"), ("/no-ai-search", "Search without AI answers")])}
</article>"""


def no_ai_html():
    n = e(SITE_NAME)
    return f"""<article class="prose">
<h2>A search engine without AI answers</h2>
<p>{n} gives you links to read, not a summary written by a machine. There is no AI answer above your results, no chatbot, and no setting to hunt for. It works this way for everyone, on every search.</p>
<h3>What you see instead</h3>
<ul>
<li><b>A plain list of links,</b> each labeled with the source that found it.</li>
<li><b>Quotes, not summaries.</b> Some questions get a sentence copied word for word from a named page, with a link so you can read the rest.</li>
<li><b>Answers worked out by ordinary code.</b> The calculator, unit converter, dates and time zones use fixed rules. Weather comes from the National Weather Service and definitions from Wiktionary.</li>
</ul>
<h3>What we promise about AI</h3>
<ul>
<li>We never use AI to write, reword or summarize your results.</li>
<li>We don't use AI to rank results. Our blending follows written rules, and the <a href="https://github.com/wysp-search/wysp" rel="noopener">code is public</a>. The outside indexes we ask have their own ways of ranking.</li>
<li>We never use your searches to train AI.</li>
</ul>
<p>Pages you open from {n} may have been written with AI. We can't always tell, but you can report a bad result under any link.</p>
<h3>Good for schoolwork</h3>
<p>Students read the sources themselves, and each result has a ready-made MLA or APA citation. Schools can use {n} free, with SafeSearch locked on.</p>
{more_links_html([("/default", f"Make {n} your default search engine"), ("/for-schools", f"{n} for schools"), ("/ad-free-search", "Ad-free search")])}
</article>"""


def teacher_html(q, picks):
    """The Teachers tab on school addresses, and the /teachers page."""
    rows = "".join(
        f'<li class="r"><h3 class="rt"><a href="{e(home)}" rel="noopener noreferrer">{e(name)}</a></h3><p class="sn">{e(desc)}</p>'
        + (f'<div class="tags"><a class="tag" href="{e(search.replace("{q}", urllib.parse.quote_plus(q)))}" rel="noopener noreferrer">Search {e(name)} for “{e(q)}” ↗</a></div>' if q and search else "")
        + "</li>" for name, host, desc, home, search in TEACHER_SITES)
    imgs = (f'<li class="r"><h3 class="rt"><a href="/search?{urllib.parse.urlencode({"q": q, "t": "images"})}">Classroom-safe images for “{e(q)}”</a></h3>'
            f'<p class="sn">Openly licensed and public-domain pictures from Openverse, NASA, the Internet Archive and museums, with each license shown.</p></li>') if q else (
            '<li class="r"><h3 class="rt">Classroom-safe images</h3><p class="sn">Search, then choose the Images tab: openly licensed and public-domain pictures from Openverse, NASA, the Internet Archive and museums, with each license shown.</p></li>')
    found = ""
    if q:
        found = ("<h2>From teaching sites</h2><ol class=\"results\">" + "".join(
            f'<li class="r"><div class="site"><span class="host">{e(re.sub(r"^www[.]", "", urllib.parse.urlsplit(r["url"]).hostname or ""))}</span></div>'
            f'<h3 class="rt"><a href="{e(r["url"])}" rel="noopener noreferrer">{e(r["title"])}</a></h3><p class="sn">{e(r["snippet"])}</p></li>' for r in picks)
            + "</ol>") if picks else '<p class="muted">No pages from the teaching sites below matched. Try their own search links.</p>'
    return f"""<div class="serp"><div class="serp-main teach">
<p class="muted">Free teaching collections with no ads, from publishers, universities, museums and the US government. Wysp keeps no record of what you search.</p>
{found}
<h2>Teaching collections</h2><ol class="results">{rows}{imgs}</ol>
</div></div>"""


def for_schools_html():
    return f"""<article class="prose">
<h2>{e(SITE_NAME)} for schools</h2>
<p>{e(SITE_NAME)} is free for every school. It gives students a plain list of links, with no ads, no AI answers and no tracking, and the school sets the rules.</p>
<ul>
<li><b>SafeSearch locked on our server.</b> It stays on at school, at home and on a hotspot.</li>
<li><b>Grade bands.</b> Point students at <code>k5.askwysp.org</code>, <code>ms.askwysp.org</code> or <code>hs.askwysp.org</code>. Younger grades get simpler sources and more blocked sites.</li>
<li><b>Block lists you control,</b> with protected health and safety topics that are never blocked, and a "wrongly blocked" button.</li>
<li><b>Fits your current setup.</b> Set it as the default search in Google Admin or Intune, and allow it in Lightspeed, Securly, GoGuardian or Umbrella.</li>
<li><b>Privacy paperwork ready:</b> a no-logs statement and a data privacy agreement for your district.</li>
<li><b>Study help for students.</b> <a href="/students">One page</a> of free, human-made lessons by topic, with practice problems made and checked by math rules. Younger grades see a simpler set. Practice counts stay on the student's device.</li>
<li><b>Teacher resources.</b> School addresses have a Teachers tab that searches free collections like OpenStax, PhET, CK-12, the Smithsonian Learning Lab, NASA STEM, DocsTeach and the Library of Congress. <a href="/teachers">See the collections</a>.</li>
</ul>
<p>Want to run a pilot? Email <b>schools@{e(EMAIL_DOMAIN)}</b>.</p>
</article>"""


def facts_page_html():
    d = e(EMAIL_DOMAIN)
    return f"""<article class="prose">
<h2>Send a fact for "Did you know?"</h2>
<p>The facts under the search box come from three places: ones we curated by hand, ones our code writes in its own words from <a href="https://www.wikidata.org" rel="noopener noreferrer">Wikidata</a>'s open data, and ones people send us. Every fact names its source, and no AI on this site writes or rewords them.</p>
<h3>How to send one</h3>
<ol>
<li>Write the fact in your own words, in one or two short sentences that a fourth grader could read.</li>
<li>Add a link to where you found it. Museums, libraries, NASA, NOAA, the Smithsonian, universities and encyclopedias are best.</li>
<li>Email both to <b>facts@{d}</b>. Students under 13 send through a teacher or parent.</li>
</ol>
<p>A person reads every fact and checks the source before it goes up. We pick facts that are true, surprising and kind, so we skip sad or scary ones.</p>
<h3>Credit</h3>
<p>We show the credit you choose: a first name or initials, a grade, and a school or class only if you agree, such as "Maya, grade 4, Lincoln Elementary". We never show last names of students, email addresses or anything else.</p>
<pre class="form">My fact: ______
Where I found it (link): ______
Credit to show (first name or initials, grade, school optional): ______
Sent by (if a teacher or parent): ______</pre>
</article>"""


def community_facts_admin():
    rows = "".join(
        f'<tr><td>{e(f.get("fact",""))}</td><td>{e(f.get("by",""))}</td><td><a href="{e(f.get("url",""))}" rel="noopener noreferrer">{e(f.get("source",""))}</a></td>'
        f'<td><form method="post" action="/admin/facts"><input type="hidden" name="remove" value="{i}"><button>Remove</button></form></td></tr>'
        for i, f in enumerate(_read_list(COMMUNITY_FACTS_PATH))) or '<tr><td colspan="4" class="muted">None yet.</td></tr>'
    n_own = len(wdfacts.load(WDFACTS_PATH))
    return f"""<h3 id="facts">"Did you know?" facts</h3>
<p class="muted">{len(_read_list(FACTS_PATH))} facts curated by hand (facts.json), {n_own} written by Wysp from Wikidata data (rebuilt weekly{"" if n_own else ", first build runs in the background after an update"}), and the community facts below. They take turns on the home page.</p>
<p class="muted">Facts people email to facts@{e(EMAIL_DOMAIN)} show here only after you add them. Check the source link first, and use only the credit they asked for.</p>
<form method="post" action="/admin/facts">
<label>Fact (one or two short sentences)<textarea name="fact" rows="2" maxlength="300" required></textarea></label>
<label>Topic to search (optional) <input name="topic" maxlength="60"></label>
<label>Source name <input name="source" maxlength="60" required placeholder="NASA"></label>
<label>Source link <input name="url" maxlength="400" required placeholder="https://..."></label>
<label>Credit (first name or initials, grade, school if agreed) <input name="by" maxlength="80"></label>
<button>Add fact</button></form>
<div class="tablebox"><table><thead><tr><th>Fact</th><th>Sent by</th><th>Source</th><th></th></tr></thead><tbody>{rows}</tbody></table></div>"""


def art_html():
    return f"""<article class="prose">
<h2>Draw the {e(SITE_NAME)} logo</h2>
<p>We swap our logo for art by students and young artists. A featured piece shows on the home page for a week, with credit, and then joins our gallery.</p>
<h3>How to send art</h3>
<ol>
<li>Make a drawing that includes the word "{e(SITE_NAME)}". Wide pictures work best, about three times as wide as tall. Any materials are fine; a clear photo or scan is enough.</li>
<li>A teacher or parent emails it to <b>art@{e(EMAIL_DOMAIN)}</b> with the permission form below. Artists 18 or older can send their own.</li>
<li>We review every piece before it is shown, and we reply with the week it will appear.</li>
</ol>
<h3>What we keep, and what we don't</h3>
<ul>
<li>We show the credit the family chooses: a first name or initials, a grade, and a school only if they agree.</li>
<li>We never ask for photos of the artist, home addresses or student accounts.</li>
<li>The artist keeps the copyright. Sending art gives {e(SITE_NAME)} permission to show it, with credit, on our site and in our gallery. Ask us at any time and we'll take it down.</li>
</ul>
<h3>Permission form</h3>
<p>Copy this into your email and fill it in:</p>
<pre class="form">Artist's credit (first name or initials): ______
Grade or age: ______
School to show (optional): ______
Sent by (name, and teacher or parent): ______
I am the artist's parent or guardian, or their teacher with the
school's permission, or the artist and 18 or older.
I give {e(SITE_NAME)} permission to show this art with the credit above.
I understand I can ask for it to be removed at any time.
Signed: ______   Date: ______</pre>
</article>"""


def bot_html():
    return """<article class="prose">
<h2>WyspBot</h2>
<p>WyspBot is the crawler behind the Wysp index, a search index of trusted learning sites: science agencies, museums, libraries, health sites and open textbooks. It identifies itself as <code>WyspBot/1.0 (+https://askwysp.org/bot)</code>.</p>
<ul>
<li>It obeys <code>robots.txt</code>, including <code>Crawl-delay</code>, and the <code>noindex</code> and <code>nofollow</code> tags.</li>
<li>It requests at most one page every two seconds from a site, and slows down if a site says it is busy.</li>
<li>It keeps only what a search result needs: the title, the description and a short excerpt, with a link back to the page.</li>
<li>It skips logins, carts, site search pages and files other than web pages.</li>
<li>It notes which other sites the trusted sites link to. A page that several trusted sites link to ranks a little higher in the Wysp index, and WyspBot may visit it. A non-commercial site (.gov, .edu, .org and the like) that at least three trusted sites, or the sources cited in Wikipedia articles, keep linking to may be visited too, up to a few hundred pages. Links marked <code>nofollow</code> don't count.</li>
<li>It comes back to news and blog pages within days, and to pages that rarely change only every month or few months.</li>
<li>It never uses what visitors search for. The only searches it learns from are ones someone chose to send us with the "Report a bad result" link, and our own test searches.</li>
</ul>
<p>To keep WyspBot out of your site, add this to your robots.txt:</p>
<pre class="form">User-agent: WyspBot
Disallow: /</pre>
<p>Questions: <b>hello@""" + e(EMAIL_DOMAIN) + """</b></p>
</article>"""


def contact_html():
    d = e(EMAIL_DOMAIN)
    return f"""<article class="prose">
<h2>Contact</h2>
<ul>
<li>General questions: <b>hello@{d}</b></li>
<li>Schools and pilots: <b>schools@{d}</b></li>
<li>Student art: <b>art@{d}</b></li>
<li>Fun facts for "Did you know?": <b>facts@{d}</b> (<a href="/facts">how to send one</a>)</li>
<li>Privacy and data requests: <b>privacy@{d}</b></li>
</ul>
</article>"""


YT_PRIVACY = (" On the Videos tab, Wysp uses YouTube API Services: our server sends YouTube only the search words, never who searched or "
              "your IP address. See the <a href=\"https://www.youtube.com/t/terms\" rel=\"noopener noreferrer\">YouTube Terms of Service</a> and the "
              "<a href=\"https://policies.google.com/privacy\" rel=\"noopener noreferrer\">Google Privacy Policy</a>.")


def privacy_html(cfg):
    yt_line = YT_PRIVACY if cfg.get("youtube_api") and youtube_key_saved() else ""
    srcs = ", ".join(SOURCE_LABELS[s] for s in cfg["sources"] if s in SOURCE_LABELS)
    return f"""
<article class="prose">
<h2>How this search page protects you</h2>
<ul>
<li><b>No logs.</b> The server doesn't write down searches, IP addresses or browser details.</li>
<li><b>Daily totals only.</b> The server adds one to a counter for each homepage visit and each search, such as "312 searches today, 140 homepage visits". It keeps those numbers per day for about a year, and nothing else: no words, no addresses, no browser details, no codes that tell people apart. Nobody can be traced from them. Bots and our own testing are left out.</li>
<li><b>Bot protection.</b> To stop bots from using up our paid searches, the server counts how many searches each visitor makes. It does this in memory only, using a scrambled code made from the IP address. The code changes every time the server restarts, it is never saved, and it is forgotten after a day. A browser that doesn't run scripts (no <code>js=1</code> cookie) gets a few searches a day from our paid sources, then free sources only.</li>
<li><b>No accounts, no tracking cookies.</b> The only cookie is optional and holds display settings you choose.</li>
<li><b>Your IP stays here.</b> This server asks each search index for results on your behalf, so they see the server, not you.</li>
<li><b>No third-party scripts.</b> The page loads nothing from other companies. Links open with no referrer, so sites you visit don't see what you searched.</li>
<li><b>No ads and no AI answers.</b> You get a plain list of links.</li>
<li><b>Images and videos.</b> Our server asks Brave Search, Openverse, NASA, the Library of Congress, the Met and others for results, and passes every picture through itself, so those sites never see you unless you click through. Video links, including YouTube, open on the site that hosts the video. We don't send YouTube anything about you.{yt_line}</li>
<li><b>Our own index.</b> WyspBot, our crawler, reads trusted learning sites the way other search engines do and follows their rules. <a href="/bot">About WyspBot</a>.</li>
<li><b>Shared cache.</b> Popular results are kept for up to an hour so the same search isn't paid for twice. The cache holds results only, never who searched.</li>
<li><b>Suggestions as you type.</b> The letters you type go to askwysp.org only, which answers from its own list and from Wikipedia article titles (asked by our server, so Wikipedia never sees you). Nothing you type is written down. A tracking number or anything with an @ is never looked up.</li>
<li><b>Offline page.</b> On your first visit your browser saves a copy of our offline page, its bookshelf and the Spark Catcher game, so they open when you have no connection. That copy lives on your device. Your reading place and best score are kept in your browser only and never sent to us. Searches are never saved this way.</li>
<li><b>Quick answers.</b> Time, dates, sunrise, coin flips, dice and the timer are worked out on our server or in your browser. Exchange rates come from the European Central Bank through Frankfurter. A tracking number is never sent to any search engine; it only becomes a link to the carrier. The word counter and random picker work only in your browser: what you type or paste into them is never sent to us.</li>
<li><b>Rough town.</b> For weather and "near me" searches, when you haven't set a town, the server looks up your IP address in a town list kept on our own server and uses the nearest town for that page only. Nothing is sent to another company, and nothing is saved. School addresses don't do this. Town data: <a href="https://db-ip.com" rel="noopener noreferrer">IP Geolocation by DB-IP</a> (CC BY 4.0).</li>
<li><b>Step lists and answers.</b> For how-to questions, the server itself reads the top result pages for the steps they publish, and asks Stack Exchange for answers, so those sites see our server, not you.</li>
<li><b>Time zone.</b> Your browser's time zone name (such as America/New_York) is kept in a cookie on your device, so "On this day" shows your date. It isn't stored on our server.</li>
<li><b>JavaScript check.</b> A cookie that just says <code>js=1</code>, the same for everyone, tells us your browser runs scripts. Then a slow answer box can fill in a moment after your results show, instead of holding up the page. It can't tell anyone apart. When a lot of automated traffic reaches us, a browser without it sees a short “One quick step” page before its results; pressing the button there sets <code>ok=1</code> for a month, also the same for everyone.</li>
<li><b>Reports.</b> If you press "This was wrongly blocked", report a bad result or press "Wrong answer?" on an answer box, only the search words, the result's address (or the start of the answer and its source), your reason, the date and your optional note are saved, for 30 days, so we can fix it.</li>
</ul>
<p>Results right now come from: <b>{e(srcs)}</b>, each under its published terms.</p>
</article>"""


def report_result_html(q, url):
    opts = "".join(f'<label class="rr"><input type="radio" name="reason" value="{k}"{" checked" if k == "spam" else ""}> {e(v)}</label>'
                   for k, v in REPORT_REASONS.items())
    return f"""<article class="prose">
<h2>Report a bad result</h2>
<p>Result: <b>{e(url)}</b><br>Search: <b>{e(q)}</b></p>
<form method="post" action="/report" class="report">
<input type="hidden" name="q" value="{e(q)}"><input type="hidden" name="u" value="{e(url)}"><input type="hidden" name="kind" value="result">
<fieldset><legend>What's wrong with it?</legend>{opts}</fieldset>
<label>Anything else? (optional) <input name="note" maxlength="300"></label>
<button>Send report</button>
<p class="muted">We save only the search words, the result's address, your reason, the date and your note. Nothing about you.</p>
</form></article>"""


# Countries Brave's API accepts for its country setting (also used as Mojeek's region boost).
REGIONS = {"": "No preference", "AR": "Argentina", "AU": "Australia", "AT": "Austria", "BE": "Belgium", "BR": "Brazil",
           "CA": "Canada", "CL": "Chile", "DK": "Denmark", "FI": "Finland", "FR": "France", "DE": "Germany",
           "HK": "Hong Kong", "IN": "India", "ID": "Indonesia", "IT": "Italy", "JP": "Japan", "KR": "South Korea",
           "MY": "Malaysia", "MX": "Mexico", "NL": "Netherlands", "NZ": "New Zealand", "NO": "Norway", "PL": "Poland",
           "PT": "Portugal", "PH": "Philippines", "SA": "Saudi Arabia", "ZA": "South Africa", "ES": "Spain",
           "SE": "Sweden", "CH": "Switzerland", "TW": "Taiwan", "TR": "Turkey", "GB": "United Kingdom", "US": "United States"}


def prefs_cookie(theme=DEFAULT_THEME, safe="strict", region="", city=""):
    """All of a visitor's choices live in this one cookie. Nothing is kept on the server."""
    city = " ".join(city.split())[:60]
    if (theme, safe, region, city) == (DEFAULT_THEME, "strict", "", ""):
        return "prefs=; Path=/; Max-Age=0; SameSite=Lax; HttpOnly; Secure"
    val = f"{theme}-{safe}-{region.lower() or 'xx'}-{urllib.parse.quote(city, safe='')}"
    return f"prefs={val}; Path=/; Max-Age=31536000; SameSite=Lax; HttpOnly; Secure"


def public_counts_html(cfg):
    if not cfg.get("public_counts"):
        return ""
    t7 = counts.total(7)
    today_r = counts.days(1)[0][1]
    return f"""<h3>How many people use {e(SITE_NAME)}</h3>
<p>Today so far: <b>{today_r.get("search", 0):,} searches</b> and <b>{today_r.get("home", 0):,} homepage visits</b>. Last 7 days: <b>{t7["search"]:,} searches</b> and <b>{t7["home"]:,} homepage visits</b>.</p>
<p class="muted">These are plain daily totals, the same ones we see. We count a search or a visit and keep nothing else: no words, no addresses, nothing that tells people apart. Bots and our own testing are left out.</p>"""
