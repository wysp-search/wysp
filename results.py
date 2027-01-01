"""Drawing the results pages: All, News, Books, Scholar, Images, Videos and Audio, the places panel,
the Discover feeds, mixed rows, the side panel and the late-arriving answer box.
"""
from pathlib import Path
import base64
import concurrent.futures as cf
import datetime as dt
import html
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import answers
import discover
import howto
import intents
import media
import opensources as osrc
import places
import quick
import speed
from core import (
    BANDS, BAND_LABELS, BUSY, DEFAULT_CONFIG, NotConfigured, SOURCE_LABELS, TIMEOUT, UA, WYSP_VERSION,
    _cache, _cache_lock, _media_pool, _mix_pool, _pool, _quiet, api_key, blocked_domains_for, blocked_word, cached_call, e,
    error_reason, gdelt_record, host_blocked, load_config, optional_key, read_domain_files, speed_name,
    spend,
)
from bytecache import MB, ByteCache
from guard import _req
from ranking import MEDIUM_WORDS, RESULT_WORDS, bold_words, business_fb, business_name, business_words, match_strength, topic_words
from websources import panel_for
from blend import QUIET_SOURCES, SOURCE_ERRORS, WHEN_LABEL, osw, parse_ops, search_meaning
from pagekit import (
    DEFAULT_TZ, GRIM, TAB_LABELS, _zone, guessed_note, home_point, ip_town, local_today, report_form,
    safe_form, safe_toggle, tab_kinds, youtube_key_saved, zone_at,
)
from answerbox import how_answer, quoted_answer


def business_links_html(q, found, results=None, card=False):
    """When someone looks up one business and its own page isn't found, offer a link out
    to OpenStreetMap's search (plain link; nothing is sent until the visitor clicks). Facebook is named only when
    the business's own Facebook page came up, never as a general search."""
    name = business_name(q)
    if not name or (found and card):
        return ""
    fb = business_fb(q, results)
    bits = []
    if not card:
        bits.append(f'<a href="https://www.openstreetmap.org/search?query={urllib.parse.quote(name)}" rel="noopener noreferrer">OpenStreetMap</a> (map and address)')
    if fb:
        bits.append(f'<a href="{e(fb)}" rel="noopener noreferrer">its Facebook page</a> (many small businesses post their hours there)')
    if found and not fb:
        return ""
    if not bits:
        return ""
    lead = "" if found else f"Wysp couldn't find a page from {e(name)} itself this time. "
    return f'<p class="biz-links">{lead}Look up <b>{e(name)}</b> on {" · ".join(bits)}</p>'


def business_card(q, prefs, school):
    """A side card from OpenStreetMap for a business lookup, or "" when OSM doesn't know the place."""
    name, words = business_name(q), business_words(q)
    if not name:
        return ""
    near = home_point(prefs)
    if not near:
        t = ip_town(school)
        near = (t[0], t[1]) if t else None
    try:
        p = _pool.submit(places.business_place, name, words, UA, near).result(timeout=3)
    except Exception as ex:
        print(f"places: business lookup failed: {type(ex).__name__}", file=sys.stderr, flush=True)   # no search words logged
        return ""
    if not p:
        return ""
    hours = ""
    if p["hours"]:
        try:
            now = dt.datetime.now(zone_at(p["lat"], p["lon"]) or getattr(_req, "tz", None) or _zone(DEFAULT_TZ))
        except Exception:
            now = dt.datetime.now(getattr(_req, "tz", None) or _zone(DEFAULT_TZ))
        st = quick.open_now(p["hours"], now)
        state = (f'<b class="ph-{st[0]}">{"Open now" if st[0] == "open" else "Closed"}</b>{(" · " + e(st[1])) if st[1] else ""} · ' if st else "")
        hours = f'<p class="biz-hours">{state}<span class="ph-raw">{e(p["hours"])}</span></p>'
    links = []
    if p["site"]:
        links.append(f'<a href="{e(p["site"])}" rel="noopener noreferrer">Website</a>')
    if p["phone"]:
        links.append(f'<a href="tel:{e(re.sub(r"[^0-9+]", "", p["phone"]))}">{e(p["phone"])}</a>')
    links += [f'<a href="{e(u)}" rel="noopener noreferrer">{e(lbl)}</a>' for lbl, u in p["social"]]
    links.append(f'<a href="{e(p["osm"])}" rel="noopener noreferrer">Map</a>')
    pin = {"name": p["name"], "lat": p["lat"], "lon": p["lon"]}
    addr_h = f'<p class="biz-addr">{e(p["addr"])}</p>' if p["addr"] else ""
    return (f'<aside class="places biz-card"><h2 class="places-h">{e(p["name"])}</h2>'
            f'{places.map_svg((p["lat"], p["lon"]), [pin], h=200, me=False)}'
            f'{addr_h}{hours}'
            f'<p class="biz-l">{" · ".join(links)}</p>'
            f'<p class="muted small">From <a href="https://www.openstreetmap.org/copyright" rel="noopener noreferrer">OpenStreetMap contributors</a>, '
            f'who map places by hand. {"Hours may be out of date, so check with the business. " if p["hours"] else ""}</p></aside>')


def places_panel(q, prefs, qs, school):
    """Places near you, for searches like "library near me" or "museums in Denver"."""
    intent = places.local_intent(q, school)
    if not intent:
        return ""
    (tag, label), place, near_me = intent
    center, where, guessed = None, "", False
    fail = '<aside class="places"><p class="muted">Places from OpenStreetMap didn\'t answer this time.</p></aside>'
    try:
        ll = qs.get("ll", [""])[0]
        m = re.fullmatch(r"(-?\d{1,2}(?:\.\d+)?),(-?\d{1,3}(?:\.\d+)?)", ll)
        if m and not school and near_me:
            lat, lon = round(float(m.group(1)), 2), round(float(m.group(2)), 2)   # about 1 km, never more exact
            if -85 <= lat <= 85 and -180 <= lon <= 180:
                center, where = (lat, lon), "your location"
        if not center and place:
            g = places.geocode(place, UA, near=home_point(prefs))
            if g:
                center, where = (g[0], g[1]), g[2]
        if not center and near_me and not prefs.get("city"):
            g = ip_town(school)
            if g:
                center, where, guessed = (g[0], g[1]), g[2], True
        if not center and near_me and prefs.get("city"):
            g = places.geocode(prefs["city"], UA, prefs.get("region", ""))
            if g:
                center, where = (g[0], g[1]), g[2]
            else:
                return (f'<aside class="places"><h2 class="places-h">{e(label)} near you</h2>'
                        f'<p class="muted">OpenStreetMap couldn\'t find your town, “{e(prefs["city"])}”. '
                        f'Try writing it another way in <a href="/settings">Settings</a>, such as “Middletown, Pennsylvania”, '
                        f'or add the town to your search, such as “{e(q.lower().replace("near me", "in Middletown"))}”.</p></aside>')
    except Exception as ex:
        print(f"places: geocoding failed: {type(ex).__name__} {getattr(ex, 'code', '')}", file=sys.stderr, flush=True)   # no search words logged
        return fail
    geo_btn = "" if school else ('<button type="button" class="geo-btn" data-geo hidden>Use my location for this search</button>'
                                 f'<script src="/static/geo.js?v={WYSP_VERSION}"></script>')
    if not center:
        if place:
            return f'<aside class="places"><p class="muted">Couldn\'t find a town called “{e(place)}” on OpenStreetMap.</p></aside>'
        return (f'<aside class="places"><h2 class="places-h">{e(label)} near you</h2>'
                f'<p class="muted">Wysp doesn\'t know where you are. {"" if school else "Use your location for this one search, or "}'
                f'<a href="/settings">set your town in Settings</a>.</p>{geo_btn}</aside>')
    try:
        found = places.nearby(tag, center[0], center[1], UA)
    except Exception as ex:
        print(f"places: Overpass failed: {type(ex).__name__} {getattr(ex, 'code', '')}", file=sys.stderr, flush=True)
        return fail
    again = geo_btn if near_me and where != "your location" else ""
    if guessed:
        again = guessed_note(where, school)
    if not found:
        return (f'<aside class="places"><h2 class="places-h">{e(label)} near {e(where)}</h2>'
                f'<p class="muted">None found within about 4 km on OpenStreetMap.</p>{again}</aside>')
    miles = prefs.get("region", "") in ("US", "GB", "")
    unit = (lambda km: f"{km * 0.621:.1f} mi") if miles else (lambda km: f"{km:.1f} km")
    tz = None
    if any(p["hours"] for p in found):
        try:
            tz = zone_at(center[0], center[1])
        except Exception:
            tz = None
    now = dt.datetime.now(tz or getattr(_req, "tz", None) or _zone(DEFAULT_TZ))

    def hours_bit(p):
        if not p["hours"]:
            return ""
        st = quick.open_now(p["hours"], now)
        if not st:
            return f' · <span class="ph-raw">{e(p["hours"][:60])}</span>'
        word = "Open now" if st[0] == "open" else "Closed"
        return (f' · <span class="ph-{st[0]}" title="{e(p["hours"])}">{word}</span>{(" · " + e(st[1])) if st[1] else ""}')
    rows = "".join(
        f'<li><span class="pn">{i}</span><span class="pbody"><a href="{e(p["site"] or p["osm"])}" rel="noopener noreferrer">{e(p["name"])}</a>'
        f'<span class="pmeta">{e(unit(p["km"]))}{" · " + e(p["addr"]) if p["addr"] else ""}{hours_bit(p)}'
        f' · <a href="{e(p["osm"])}" rel="noopener noreferrer">Map</a></span></span></li>' for i, p in enumerate(found, 1))
    return (f'<aside class="places"><h2 class="places-h">{e(label)} near {e(where)}</h2>'
            f'{places.map_svg(center, found)}<ol class="plist">{rows}</ol>'
            f'<p class="muted small">Map data © <a href="https://www.openstreetmap.org/copyright" rel="noopener noreferrer">OpenStreetMap contributors</a>. '
            f'{"Open now is worked out from the hours on OpenStreetMap; holiday hours may differ. " if any(p["hours"] for p in found) else ""}'
            f'{"Your location was used for this search only and was not saved." if where == "your location" else ""}</p>{again}</aside>')


def book_cover_src(b):
    return media.img_url(b["cover"], fb="book") if b.get("cover") else media.img_url("https://placeholder.invalid/" + urllib.parse.quote(b["title"][:60]), fb="book")


def book_cover(b):
    return f'<img src="{e(book_cover_src(b))}" alt="" loading="lazy">'


def news_thumb(n):
    return f'<img class="nthumb" src="{e(media.img_url(n["image"], fb="news"))}" alt="" loading="lazy">' if n.get("image") else ""


def book_li(b):
    return (
        f'<li class="book">{book_cover(b)}'
        f'<div><h3 class="rt"><a href="{e(b["url"])}" title="{e(b["title"])}" rel="noopener noreferrer">{e(b["title"])}</a></h3>'
        f'<p class="sn">{e(", ".join(b["authors"]) or "Unknown author")}{" · " + e(b["year"]) if b["year"] else ""}'
        f'{" · " + e(b["editions"]) + " editions" if b["editions"] and b["editions"] > 1 else ""}</p>'
        f'<div class="tags">{f"<span class=\"tag t-open\">Free to read · {e(b.get('via', 'Internet Archive'))}</span>" if b.get("free") else ""}'
        f'{f"<a class=\"tag t-read\" href=\"{e(b['read'])}\" rel=\"noopener noreferrer\">Read online ↗</a>" if str(b.get("read", "")).startswith("https://") else ""}'
        f'{f"<a class=\"tag\" href=\"{e(b['borrow'])}\" rel=\"noopener noreferrer\">Borrow free ↗</a>" if str(b.get("borrow", "")).startswith("https://") else ""}'
        f'{cite_html(answers.cite_book(b))}</div></div></li>')


def paper_li(p):
    return (
        f'<li class="r"><h3 class="rt"><a href="{e(p["url"])}" title="{e(p["title"])}" rel="noopener noreferrer">{e(p["title"])}</a></h3>'
        f'<p class="sn">{e(", ".join(a for a in p["authors"][:4] if a))}{" et al." if len(p["authors"]) > 4 else ""}'
        f'{" · " + e(p["source"]) if p["source"] else ""}{" · " + e(p["year"]) if p["year"] else ""}</p>'
        f'{f"<p class=\"sn\">{e(p['abstract'])}…</p>" if p["abstract"] else ""}'
        f'<div class="tags">{"<span class=\"tag t-open\">Free to read</span>" if p["open"] else ""}'
        f'{f"<a class=\"tag t-read\" href=\"{e(p['pdf'])}\" rel=\"noopener noreferrer\">Free PDF ↗</a>" if str(p.get("pdf", "")).startswith("https://") else ""}'
        f'{cited_tag(p)}{cite_html(answers.cite_paper(p))}</div></li>')


def news_li(n):
    return (
        f'<li class="r{" has-thumb" if n.get("image") else ""}">{news_thumb(n)}<div class="site"><span class="host">{e(n["source"])}</span>'
        f'<span class="crumb">{" · " + e(n["when"].strftime("%b %-d, %-I:%M %p")) + " UTC" if n["when"] else ""}</span></div>'
        f'<h3 class="rt"><a href="{e(n["url"])}" title="{e(n["title"])}" rel="noopener noreferrer">{e(n["title"])}</a></h3>'
        f'<p class="sn">{e(n["desc"])}</p></li>')


class DiscoverPending(Exception):
    pass


_disc_inflight, _disc_lock = {}, threading.Lock()
_disc_pool = cf.ThreadPoolExecutor(max_workers=4, thread_name_prefix="discover")   # slow catalogs; these jobs always run to the end


def disc_get(key, today, fn, ttl, part):
    """Discover data from the cache; if it isn't ready, start it once in the background and
    wait only briefly, so the page never hangs on a slow catalog."""
    ck = (key, today.isoformat())
    now = time.time()
    with _cache_lock:
        hit = _cache.get(ck)
        if hit and hit[0] > now:
            return hit[1]
    with _disc_lock:
        fut = _disc_inflight.get(ck)
        if fut is None:
            def job():
                try:
                    res = fn()
                    with _cache_lock:
                        _cache[ck] = (time.time() + ttl, res)
                    return res
                finally:
                    with _disc_lock:
                        _disc_inflight.pop(ck, None)
            fut = _disc_inflight[ck] = _disc_pool.submit(job)
    try:
        return fut.result(timeout=3.5 if part else 12)
    except cf.TimeoutError:
        raise DiscoverPending()


DISC_KINDS = ("news", "books", "scholar", "images", "videos", "audio")
DISC_FN = {"images": discover.images, "videos": discover.videos, "audio": discover.audio}


def warm_discover():
    """Fill the Discover caches in the background (catalogs like Gutendex can take seconds),
    so the first visitor of the day doesn't wait. Every 2 hours."""
    while True:
        today, ok = local_today(), (lambda text: True)
        for fn, args in ((discover.books, (UA, "", ok, today)), (discover.books, (UA, "k5", ok, today)),
                         (discover.news, (UA, "", ok, today)), (discover.scholar, (UA, "", ok, today))):
            try:
                fn(*args)
            except Exception as ex:
                print(f"discover: warming failed ({type(ex).__name__})", file=sys.stderr, flush=True)
        try:      # and the finished feeds for the main site's usual settings
            cfg = load_config()
            for kind in DISC_KINDS:
                discover_html(kind, cfg, "", False, cfg["school_filter"], "strict", part=True)
        except Exception:
            pass
        time.sleep(2 * 3600)


def discover_html(kind, cfg, band, school, filt, safe="strict", part=False):
    """What News, Books and Scholar show before a search. Same for everyone; see discover.py."""
    ok = lambda text: not (filt or band in ("k5", "6-8")) or not (
        blocked_word(text, cfg["blocked_keywords"], cfg["protected_terms"]) or (band in ("k5", "6-8") and GRIM.search(text)))
    today = local_today()
    key = f"discover:{kind}:{band or 'all'}:{safe if kind in ('books', 'images', 'videos', 'audio') else ''}:{filt}"
    try:
        if kind in DISC_FN:
            secs = disc_get(key, today, lambda: DISC_FN[kind](UA, band, ok, today, safe), 3 * 3600, part)
            if kind == "images":
                sec_body = lambda sec: '<ul class="img-grid">' + "".join(
                    f"""<li class="tile"><a href="{e(it['page'])}" rel="noopener noreferrer" title="{e(it['title'])}"><span class="thumb"><img src="{e(media.img_url(it['thumb']))}" alt="{e(it['title'])}" loading="lazy"></span>"""
                    f"""<span class="cap"><span class="ct">{e(it['title'])}</span><span class="cs">{e(it.get('site', ''))}{f" · {e(it['license'])}" if it.get('license') else ""}</span></span></a></li>"""
                    for it in sec["items"]) + "</ul>"
            else:
                sec_body = lambda sec: f'<ul class="vid-list{" aud-list" if kind == "audio" else ""}">' + "".join(
                    f"""<li class="vid{" aud" if kind == "audio" else ""}"><a href="{e(it['page'])}" rel="noopener noreferrer" title="{e(it['title'])}">"""
                    f"""<span class="vthumb">{f'<img src="{e(media.img_url(it["thumb"], fb="news"))}" alt="" loading="lazy">' if it.get("thumb") else ""}{f'<span class="dur">{e(it["duration"])}</span>' if it.get("duration") else ""}<span class="play" aria-hidden="true"></span></span>"""
                    f"""<span class="vbody"><span class="vt">{e(it['title'])}</span><span class="cs">{e(it.get('site', ''))}{f" · {e(it['credit'])}" if it.get('credit') else ""}{f" · {e(it['date'])}" if it.get('date') else ""}</span>"""
                    f"""{f'<span class="vd">{e(it["desc"][:160])}</span>' if it.get("desc") else ""}</span></a></li>""" for it in sec["items"]) + "</ul>"
            more_link = lambda sec: (f' <a class="disc-more" href="/search?{urllib.parse.urlencode({"q": sec["topic"], "t": kind})}">More →</a>' if sec.get("topic") else "")
            body = "".join(f'<section class="disc-sec"><h3 class="disc-h">{e(sec["title"])}{more_link(sec)}</h3>{sec_body(sec)}</section>' for sec in secs)
        elif kind == "news":
            items = disc_get(key, today, lambda: discover.news(UA, band, ok, today), 900, part)
            items = items[:6] if part else items
            body = f'<ol class="results">{"".join(news_li(n) for n in items)}</ol>' if items else ""
        elif kind == "books":
            secs = disc_get(key, today, lambda: discover.books(UA, band, ok, today, safe), 6 * 3600, part)
            secs = [{**x, "items": x["items"][:3]} for x in secs] if part else secs
            body = "".join(f'<section class="disc-sec"><h3 class="disc-h">{e(sec["title"])}</h3>'
                           f'<ol class="books">{"".join(book_li(b) for b in sec["items"])}</ol></section>' for sec in secs)
        else:
            secs = disc_get(key, today, lambda: discover.scholar(UA, band, ok, today), 6 * 3600, part)
            secs = [{**x, "items": x["items"][:2]} for x in secs[:3]] if part else secs
            body = "".join(f'<section class="disc-sec"><h3 class="disc-h">{e(sec["title"])} '
                           f'<a class="disc-more" href="/search?{urllib.parse.urlencode({"q": sec["topic"], "t": "scholar"})}">More →</a></h3>'
                           f'<ol class="results">{"".join(paper_li(p) for p in sec["items"])}</ol></section>' for sec in secs)
    except DiscoverPending:
        if part:
            return '<section class="home-disc discover" data-retry="1"><p class="fact-lbl">Discover</p><p class="muted">Gathering today\'s picks…</p></section>'
        body = '<p class="muted">Still gathering today\'s picks. Refresh in a few seconds.</p>'
    except Exception:
        body = ""
    how = {"news": "The newest science, nature and space stories, a few from each source in turn.",
           "books": "Picked by the calendar: authors born this week, books for the season, and the most-read free classics on Project Gutenberg.",
           "scholar": "A few topics each day, in turn, with the most cited papers of the last two years from OpenAlex.",
           "images": "New pictures from NASA, nature photos from Openverse, and science and technology, on topics that change each day.",
           "videos": "New NASA videos on topics that change each day, and classic educational films the Internet Archive added lately.",
           "audio": "New LibriVox audiobooks, the latest science podcast episodes, and sounds of nature from Openverse."}[kind]
    if school and band in ("k5", "6-8"):
        how += " Sources written for young readers come first."
    empty = "" if body else '<p class="empty">Nothing to show right now. Type something above to search.</p>'
    if part:     # the homepage version, swapped in by static/home.js: six tiles in two columns (four on phones)
        more = f'/search?{urllib.parse.urlencode({"q": "", "t": kind})}'
        if kind == "news":
            tiles = [(n["url"], n["title"], f'{n["source"]}{" · " + n["when"].strftime("%b %-d") if n["when"] else ""}',
                      media.img_url(n["image"], fb="news") if n.get("image") else "", "news") for n in items[:6]]
        elif kind == "books":
            flat = [(sec["short"], b) for i in range(6) for sec in secs if i < len(sec["items"]) for b in [sec["items"][i]]]
            seen, pick = set(), []
            for lbl, b in flat:                 # take from each shelf in turn
                if b["url"] not in seen and len(pick) < 6:
                    seen.add(b["url"])
                    pick.append((b["url"], b["title"].split(";")[0], f'{lbl} · {(b["authors"] or [""])[0]}', book_cover_src(b), "book"))
            tiles = pick
        elif kind in DISC_FN:
            tiles = [(it["page"], it["title"], f'{sec["short"]} · {it.get("site", "").split(" · ")[0]}', media.img_url(it["thumb"], fb="news") if it.get("thumb") else "",
                      {"images": "img", "videos": "vid", "audio": "aud"}[kind])
                     for i in range(6) for sec in secs if i < len(sec["items"]) for it in [sec["items"][i]]][:6]
        else:
            tiles = [(p["url"], p["title"], f'{sec["title"]} · {p["source"].split(" · ")[0]}{" · " + str(p["year"]) if p["year"] else ""}', "", "paper")
                     for i in range(3) for sec in secs if i < len(sec["items"]) for p in [sec["items"][i]]][:6]
        cells = "".join(
            f'<li class="dt dt-{k}">{f"<img src=\"{e(img)}\" alt=\"\" loading=\"lazy\">" if img else ""}'
            f'<span class="dt-b"><a href="{e(u)}" title="{e(t)}" rel="noopener noreferrer">{e(t)}</a><span class="dt-m" title="{e(m)}">{e(m)}</span></span></li>'
            for u, t, m, img, k in tiles)
        grid = f'<ul class="dtiles">{cells}</ul>' if tiles else '<p class="muted">Nothing to show right now.</p>'
        return (f'<section class="home-disc discover" aria-label="Discover {kind}"><p class="fact-lbl">Discover · {kind.title()}</p>'
                f'{grid}<p class="muted small disc-foot"><a href="{more}">See more</a> · Picked by the calendar and by source, '
                f'the same for everyone.</p></section>')
    return f"""{tabs_html("", kind, cfg)}<div class="serp"><div class="serp-main discover">
<h2 class="disc-title">Discover</h2>
<p class="muted small">{e(how)} The same for everyone. No AI, no tracking, and never ranked by clicks. Search above to see results instead.</p>
{body}{empty}</div></div>"""


def extra_tab_html(q, kind, cfg, page_no, school, filt, safe="strict"):
    """News, Books and Scholar tabs."""
    ok = lambda text: not filt or not blocked_word(text, cfg["blocked_keywords"], cfg["protected_terms"])
    failed, removed = [], 0
    if kind == "books":
        jobs = {"Open Library": _pool.submit(answers.books, q, page_no, UA),
                "Project Gutenberg": _pool.submit(answers.gutenberg, q, page_no, UA)}
        if cfg.get("archive", True):
            jobs["Internet Archive"] = _pool.submit(cached_call, "books:archive", media.archive_search, (q, "texts", page_no, UA, safe), 86400)
        try:
            jobs["Biodiversity Heritage Library"] = _pool.submit(cached_call, "books:bhl", media.books_bhl, (q, page_no, UA, api_key("bhl")), 86400)
        except NotConfigured:
            pass
        papers = {}
        if not school or getattr(_req, "band", "") != "k5":
            try:
                tk = api_key("trove")
                jobs["Trove"] = _pool.submit(cached_call, "books:trove", media.books_trove, (q, page_no, UA, tk), 86400)
                papers["Trove"] = _pool.submit(cached_call, "papers:trove", media.papers_trove, (q, page_no, UA, tk), 86400)
            except NotConfigured:
                pass
            if cfg.get("digitalnz"):
                dk = optional_key("digitalnz")
                jobs["DigitalNZ"] = _pool.submit(cached_call, "books:dnz", media.books_digitalnz, (q, page_no, UA, dk), 3600)
                papers["DigitalNZ"] = _pool.submit(cached_call, "papers:dnz", media.papers_digitalnz, (q, page_no, UA, dk), 3600)
        if osw(cfg, "wikisource") and getattr(_req, "band", "") != "k5":
            jobs["Wikisource"] = _pool.submit(cached_call, "books:wikisource", osrc.wikisource, (q, page_no, UA), 86400)
        if osw(cfg, "wikijunior"):
            jobs["Wikijunior"] = _pool.submit(cached_call, "books:wikijunior", osrc.wikijunior, (q, page_no, UA), 86400)
        got = {}
        t0 = time.time()
        for name, f in jobs.items():
            if name == "Internet Archive":
                continue
            try:
                got[name] = f.result(timeout=max(0.1, TIMEOUT + 0.5 - (time.time() - t0)))
            except Exception:
                if name not in QUIET_SOURCES:
                    failed.append(name)
        if "Internet Archive" in jobs:
            # The Archive is where most "Read online" links come from, and its search is often slow (Dec 18 nightly:
            # "charlotte's web" had no Read online link when it was late). When nothing else can be read online, wait
            # for it a little longer, and when it fails, its last good answer for the same search stands in.
            readable = any(str(b.get("read", "")).startswith("https://") for lst in got.values() for b in lst or [])
            wait = (TIMEOUT + 0.5 if readable else media.ARCHIVE_TIMEOUT) - (time.time() - t0)
            ia_key = ("books", q.lower(), page_no, safe)
            try:
                got["Internet Archive"] = jobs["Internet Archive"].result(timeout=max(0.1, wait))
                if not got["Internet Archive"] and ia_key in _ia_last_good:
                    got["Internet Archive"] = _ia_last_good[ia_key]     # nothing this time, though it had books before
                elif got["Internet Archive"]:
                    with _cache_lock:
                        if len(_ia_last_good) > 3000:
                            _ia_last_good.pop(next(iter(_ia_last_good)))
                        _ia_last_good[ia_key] = got["Internet Archive"]
            except Exception:
                if ia_key in _ia_last_good:
                    got["Internet Archive"] = _ia_last_good[ia_key]
                elif "Internet Archive" not in QUIET_SOURCES:
                    failed.append("Internet Archive")
        ia = [{"title": d["title"], "authors": d["creator"], "year": d["year"], "editions": 0, "url": d["page"],
               "cover": d["thumb"], "subjects": d["subjects"] + " " + d["desc"], "free": True, "read": d["page"] + "?view=theater"}
              for d in got.get("Internet Archive", [])]
        ol = got.get("Open Library", [])
        pg_books = got.get("Project Gutenberg", [])
        items, seen = [], {}
        for b in media.interleave([[{**x, "page": x["url"]} for x in lst] for lst in (ol, pg_books, ia, got.get("Biodiversity Heritage Library", []), got.get("Trove", []), got.get("DigitalNZ", []),
                                                                                  got.get("Wikijunior", []), got.get("Wikisource", []))]):
            key = b["title"].lower()[:60]
            if key not in seen:
                seen[key] = b
                items.append(b)
            elif str(b.get("read", "")).startswith("https://") and not str(seen[key].get("read", "")).startswith("https://"):
                # The same book from another library: keep its Read online link on the first one ("Charlotte's Web"
                # from Open Library had none, while the Archive's copy of the same title did).
                seen[key] = dict(seen[key], read=b["read"], free=True, via=b.get("via") or seen[key].get("via") or "Internet Archive")
                items[items.index(next(x for x in items if x["title"].lower()[:60] == key))] = seen[key]
        keep = [b for b in items if ok(b["title"] + " " + b["subjects"])]
        # Books named like the search first, then ones that mention it, then the rest, each in the sources' own
        # order (for example, "charlotte's web" opened with "E.B. White", "Newsletter" and a school practice book).
        bw = topic_words(q)
        if bw:
            keep.sort(key=lambda b: (-min(1.0, match_strength(bw, b["title"])),
                                     -match_strength(bw, b["title"], f'{b["subjects"]} {" ".join(b.get("authors") or [])}')))
        removed = len(items) - len(keep)
        rows = "".join(book_li(b) for b in keep)
        credit = ('Books from <a href="https://openlibrary.org" rel="noopener noreferrer">Open Library</a>, '
                  '<a href="https://www.gutenberg.org" rel="noopener noreferrer">Project Gutenberg</a> and the '
                  '<a href="https://archive.org" rel="noopener noreferrer">Internet Archive</a>. Many can be read or borrowed free.')
        listing = f'<ol class="books">{rows}</ol>'
        old = []
        for name, f in papers.items():
            try:
                old.append(f.result(timeout=TIMEOUT + 0.5))
            except Exception:
                failed.append(name)
        old = [a for a in media.interleave([[{**x, "page": x["url"]} for x in lst] for lst in old]) if ok(a["title"] + " " + a["snippet"])][:8]
        if old:
            lis = "".join(f'<li class="r"><h3 class="rt"><a href="{e(a["url"])}" rel="noopener noreferrer">{e(a["title"])}</a></h3>'
                          f'<p class="sn">{e(" · ".join(x for x in (a["paper"], a["date"]) if x))}</p>'
                          f'{f"<p class=\"sn\">{e(a['snippet'])}</p>" if a["snippet"] else ""}'
                          f'<div class="tags"><span class="tag t-open">Free to read · {e(a["via"])}</span></div></li>' for a in old)
            listing += f'<h2 class="old-papers">From old newspapers</h2><ol class="results">{lis}</ol>'
        extra = [n for n, ok_ in (("Trove", "Trove" in jobs), ("DigitalNZ", "DigitalNZ" in jobs)) if ok_]
        if extra:
            credit = credit[:-len(" Many can be read or borrowed free.")] + (
                " Also from " + " and ".join({"Trove": '<a href="https://trove.nla.gov.au" rel="noopener noreferrer">Trove</a> (National Library of Australia)',
                                              "DigitalNZ": '<a href="https://digitalnz.org" rel="noopener noreferrer">DigitalNZ</a>'}[n] for n in extra)
                + ". Many can be read or borrowed free.")
    elif kind == "scholar":
        jobs = {"OpenAlex": _pool.submit(answers.scholar, q, page_no, UA),
                "PubMed": _pool.submit(answers.pubmed, q, page_no, UA),
                "arXiv": _pool.submit(answers.arxiv, q, page_no, UA)}
        for name, sw, fn in (("Crossref", "crossref", osrc.crossref), ("DOAJ", "doaj", osrc.doaj),
                             ("Europe PMC", "europepmc", osrc.europepmc), ("ERIC", "eric", osrc.eric)):
            if osw(cfg, sw):
                jobs[name] = _pool.submit(cached_call, "scholar:" + sw, fn, (q, page_no, UA), 86400)
        got = {}
        for name, f in jobs.items():
            try:
                got[name] = f.result(timeout=TIMEOUT + 0.5)
            except Exception:
                if name not in QUIET_SOURCES:
                    failed.append(name)
        items, seen = [], set()
        # OpenAlex leads (it ranks by relevance across all fields); PubMed and arXiv fill in.
        for p in media.interleave([[{**x, "page": x["url"]} for x in got.get(n, [])] for n in ("OpenAlex", "Crossref", "PubMed", "Europe PMC", "DOAJ", "ERIC", "arXiv")]):
            key = re.sub(r"\W+", "", p["title"].lower())[:70]
            if key not in seen:
                seen.add(key)
                items.append(p)
        keep = [p for p in items if ok(p["title"] + " " + p["abstract"])]
        removed = len(items) - len(keep)
        sw = topic_words(q)
        if sw:
            # Papers named like the search first, each source's order kept (for example, ERIC manuals on lead and
            # sodium were mixed in near the top of "microplastics in drinking water").
            sneed = 1.0 if len(sw) <= 2 else 0.67
            keep.sort(key=lambda p: match_strength(sw, p["title"], syn=True) < sneed)
        if osw(cfg, "unpaywall"):          # "Free PDF" links for papers with a DOI (Unpaywall, cached a month)
            need = [p for p in keep[:12] if p.get("doi") and not p.get("pdf")]
            futs = {_pool.submit(osrc.unpaywall, p["doi"], UA): p for p in need}
            done_, _ = cf.wait(futs, timeout=1.5)
            for f in done_:
                try:
                    pdf = f.result()
                except Exception:
                    pdf = ""
                if pdf:
                    futs[f]["pdf"], futs[f]["open"] = pdf, True
        rows = "".join(paper_li(p) for p in keep)
        credit = ('Research from <a href="https://openalex.org" rel="noopener noreferrer">OpenAlex</a>, '
                  '<a href="https://pubmed.ncbi.nlm.nih.gov" rel="noopener noreferrer">PubMed</a> and '
                  '<a href="https://arxiv.org" rel="noopener noreferrer">arXiv</a>, plus Crossref, Europe PMC, DOAJ and ERIC. Free PDFs found by Unpaywall. "Free to read" links go to an open copy. arXiv papers are preprints, not yet peer reviewed.')
        listing = f'<ol class="results">{rows}</ol>'
    else:
        try:
            items, failed = answers.news(q, cfg.get("news_feeds") or DEFAULT_CONFIG["news_feeds"], UA)
        except Exception:
            items, failed = [], ["news feeds"]
        world, gdelt_note = [], ""
        if osw(cfg, "gdelt") and not school and q.strip():
            try:
                world = osrc.news_gdelt(q, UA, gdelt_record)      # never waits; fetched in the background at GDELT's pace
            except Exception:
                world = []
            if not world and osrc.gdelt_pending(q):
                gdelt_note = ('<p class="muted small">More world news from GDELT is on its way: GDELT asks for one search every few '
                              'seconds, so its stories for this search will be here if you search again in a minute.</p>')
            have = {n["url"] for n in items}
            items = items + [w for w in world if w["url"] not in have]
        ce = []
        if osw(cfg, "currentevents") and q.strip():
            # Wikipedia's Current events portal, last 7 days, each line linking the newsroom it cites.
            try:
                ce = cached_call("news:ce", intents.current_events_search, (q, UA), 900)
            except Exception:
                ce = []
            have = {n["url"] for n in items}
            items = items + [c for c in ce if c["url"] not in have]
        keep = [n for n in items if ok(n["title"] + " " + n["desc"])]
        removed = len(items) - len(keep)
        rows = "".join(news_li(n) for n in keep)
        names = sorted({re.sub(r"\s+(?:Science|World|Health|Technology|Image of the Day)$", "", f["name"])
                        for f in cfg.get("news_feeds") or DEFAULT_CONFIG["news_feeds"]})
        credit = (f'News from the latest stories published by {e(", ".join(names))}, newest first, at most 5 from each. Only recent stories are searched.'
                  + (' Lines from <a href="https://en.wikipedia.org/wiki/Portal:Current_events" rel="noopener noreferrer">Wikipedia Current events</a> '
                     '(written by volunteers, CC BY-SA) link to the newsroom each one cites.' if ce else "")
                  + (' More world coverage from the last three months comes from <a href="https://www.gdeltproject.org" rel="noopener noreferrer">GDELT</a>, '
                     'listed below the newsrooms.' if world else ""))
        listing = f'<ol class="results">{rows}</ol>{gdelt_note}'
    empty = "" if keep else f'<p class="empty">No {"recent stories" if kind == "news" else kind} found. Try different words.</p>'
    warn = f'<p class="muted">Some sources didn\'t answer this time ({e(", ".join(failed))}).</p>' if failed else ""
    note = f'<p class="muted">{removed} hidden by {"your school\'s" if school else "the safety"} filter.</p>' if removed else ""
    pager = ""
    if kind != "news":
        prev_l = f'<a href="/search?{urllib.parse.urlencode({"q": q, "t": kind, "p": page_no - 1})}">← Previous</a>' if page_no > 1 else ""
        next_l = f'<a href="/search?{urllib.parse.urlencode({"q": q, "t": kind, "p": page_no + 1})}">Next →</a>' if items else ""
        pager = f'<nav class="pager">{prev_l} <span>Page {page_no}</span> {next_l}</nav>'
    return f"""{tabs_html(q, kind, cfg)}<div class="serp"><div class="serp-main">{warn}{note}{listing}{empty}{pager}
<p class="muted small">{credit}</p></div></div>"""


def cited_tag(p):
    return f'<span class="tag">Cited {p["cited"]:,} times</span>' if p.get("cited") else ""


def kind_of(qs):
    k = qs.get("t", ["all"])[0]
    return k if k in ("images", "videos", "audio", "news", "books", "scholar", "teach") else "all"


def tabs_html(q, active, cfg):
    tabs = [("all", "All")] + [(k, TAB_LABELS.get(k, k.title())) for k in tab_kinds(cfg, getattr(_req, "band", ""))]
    links = "".join(
        f'<a href="/search?{urllib.parse.urlencode({"q": q, **({"t": t} if t != "all" else {})})}"{" aria-current=\"page\"" if t == active else ""}>{label}</a>'
        for t, label in tabs)
    return f'<div class="tabrow"><nav class="tabs" aria-label="Result types">{links}</nav>{safe_toggle(cfg, active)}{"" if cfg["safe_search_locked"] else safe_form()}</div>'


def crumbs(url):
    s = urllib.parse.urlsplit(url)
    host = re.sub(r"^www\.", "", s.hostname or "")
    parts = [p for p in s.path.split("/") if p][:3]
    parts = [urllib.parse.unquote(p).replace("-", " ").replace("_", " ")[:28] for p in parts]
    return host, (" › " + " › ".join(parts)) if parts else ""


def result_li(r):
    host, path = crumbs(r["url"])
    icon = media.icon_url(urllib.parse.urlsplit(r["url"]).hostname or "")
    tags = "".join((f'<a class="tag t-{e(s)}" href="https://wiby.me/" rel="noopener noreferrer">Wiby</a>' if s == "wiby" else  # Wiby's terms: link back
                    f'<span class="tag t-{e(s)}">{e(SOURCE_LABELS.get(s, s))}</span>') for s in dict.fromkeys(r["sources"]))
    pick = " pick" if "school_index" in r["sources"] else ""
    return f"""<li class="r{pick}"><div class="site"><img class="fav" src="{e(icon)}" alt="" width="20" height="20" loading="lazy">
<span class="host">{e(host)}</span><span class="crumb">{e(path)}</span></div>
<h3 class="rt"><a href="{e(r['url'])}" rel="noopener noreferrer">{e(r['title'])}</a></h3>
<p class="sn">{bold_words(e(r['snippet']), getattr(_req, "q", ""))}</p><div class="tags">{tags}{cite_html(answers.cite_web(r['title'], r['url'], site_name(host))) if getattr(_req, "cite", True) else ""}{wayback_link(r['url'])}{report_link(r['url'])}</div></li>"""


def local_query(q, prefs, school=False):
    """'pizza near me' -> 'pizza in Middletown, PA' for the web sources, when a town is set in Settings."""
    city = prefs.get("city", "")
    if school or not places.NEAR_ME.search(q):
        return q
    if not city:
        g = ip_town(school)
        city = g[2] if g else ""
    if not city:
        return q
    if re.fullmatch(r"\d{5}(?:-\d{4})?", city.strip()):
        city = city.strip()[:5]
    return " ".join(places.NEAR_ME.sub(f"in {city}", q).split())


def report_link(url):
    q = getattr(_req, "q", "")
    return f'<a class="wb rep" href="/report-result?{e(urllib.parse.urlencode({"q": q, "u": url}))}" rel="nofollow" title="Tell us this result is spam, broken, unsafe or off topic">Report</a>'


def wayback_link(url):
    """A link to the Internet Archive's saved copy, for pages that have moved or vanished. No call is made until it's clicked."""
    if not getattr(_req, "archive", True):
        return ""
    return f'<a class="wb" href="https://web.archive.org/web/2/{e(url)}" rel="noopener noreferrer" title="Open the Internet Archive\'s saved copy of this page">Archived copy</a>'


def site_name(host):
    """A readable site name for citations, e.g. nasa.gov -> NASA, en.wikipedia.org -> Wikipedia."""
    known = {"wikipedia.org": "Wikipedia", "nasa.gov": "NASA", "britannica.com": "Britannica", "loc.gov": "Library of Congress",
             "si.edu": "Smithsonian", "nationalgeographic.com": "National Geographic", "noaa.gov": "NOAA", "usgs.gov": "USGS",
             "nps.gov": "National Park Service", "nih.gov": "National Institutes of Health", "cdc.gov": "CDC",
             "khanacademy.org": "Khan Academy", "pbs.org": "PBS", "npr.org": "NPR", "bbc.co.uk": "BBC", "bbc.com": "BBC"}
    for d, name in known.items():
        if host == d or host.endswith("." + d):
            return name
    return host


def cite_html(c):
    """MLA and APA for one source, in a closed box. The citation text is already escaped."""
    return (f'<details class="cite"><summary>Cite</summary><p><b>MLA</b> {c["mla"]}</p><p><b>APA</b> {c["apa"]}</p>'
            f'<p class="muted small">Check your teacher\'s style guide. Add the author and date if the page shows them.</p></details>')


def wiki_panel_html(w):
    if not w:
        return ""
    img = f'<img src="{e(media.img_url(w["thumb"]))}" alt="" loading="lazy">' if w.get("thumb") else ""
    facts = "".join(f'<dt>{e(k)}</dt><dd>{f"<a href=\"{e(link)}\" rel=\"noopener noreferrer\">{e(v)}</a>" if link else e(v)}</dd>'
                    for k, v, link in w.get("facts") or [])
    facts = f'<dl class="wfacts">{facts}</dl><p class="muted small">Facts from <a href="https://www.wikidata.org" rel="noopener noreferrer">Wikidata</a>.</p>' if facts else ""
    return f"""<aside class="panel-wiki" aria-label="From Wikipedia">{img}
<h2>{e(w["title"])}</h2>{f'<p class="wdesc">{e(w["desc"])}</p>' if w.get("desc") else ""}
<p>{e(w["extract"])}</p>{facts}<p class="wmore"><a href="{e(w["url"])}" rel="noopener noreferrer">Read more on Wikipedia</a></p></aside>"""


MORE_BLURBS = {"images": "pictures you're free to use", "videos": "learning videos", "audio": "audiobooks and recordings",
               "news": "public-interest newsrooms", "books": "free books to read or borrow", "scholar": "research with citations",
               "teach": "lessons and teaching tools"}


def more_wysp_html(q, cfg, band):
    """A side card that points to Wysp's other tabs for the same search."""
    rows = "".join(f'<li><a href="/search?{e(urllib.parse.urlencode({"q": q, "t": k}))}">{e(TAB_LABELS.get(k, k.title()))}</a>'
                   f'<span class="muted"> · {e(MORE_BLURBS.get(k, ""))}</span></li>' for k in tab_kinds(cfg, band))
    return f'<aside class="more-wysp"><h2>More for “{e(q[:60])}”</h2><ul>{rows}</ul></aside>' if rows else ""


def related_bits(q, title, band, cfg, filt):
    """Related searches (Wikipedia's own "more like this") and People also ask (Stack Exchange)."""
    ok = (lambda t: not blocked_word(t, cfg["blocked_keywords"], cfg["protected_terms"])) if filt else (lambda t: True)
    lang = "simple" if band == "k5" else "en"
    rel, paa = [], []
    try:
        rel = cached_call("related", osrc.related_titles, (title, q if not title else "", lang, UA), 86400)
        rel = [t for t in rel if ok(t) and not media.NUDE_TITLE.search(t)][:8]
    except Exception:
        rel = []
    if band != "k5" and howto.se_site(q):
        words = topic_words(howto.topic(q))
        match = lambda t: match_strength(words, t) >= (1.0 if len(words) <= 2 else 0.6)
        try:
            paa = howto.se_questions(q, UA, match, ok)[:4]
        except Exception:
            paa = []
    return rel, paa


def related_html(rel, paa):
    out = ""
    if paa:
        items = "".join(f'<details class="paa-q"><summary>{e(p["question"])}</summary><div class="paa-a"><p>“{e(p["answer"])}”</p>'
                        f'<p class="muted small">Top answer by {e(p["author"])} on <a href="{e(p["url"])}" rel="noopener noreferrer">{e(p["site_name"] if p["site_name"] in ("Super User", "Stack Overflow", "Ask Ubuntu") else p["site_name"] + " Stack Exchange")}</a> '
                        f'(CC BY-SA). <a href="{e(p["url"])}" rel="noopener noreferrer">Read the whole answer ↗</a></p></div></details>' for p in paa)
        out += f'<section class="paa"><h2>People also ask</h2>{items}<p class="muted small">Real questions people asked on Stack Exchange.</p></section>'
    if rel:
        chips = "".join(f'<li><a href="/search?{e(urllib.parse.urlencode({"q": t}))}">{e(t)}</a></li>' for t in rel)
        out += f'<section class="related"><h2>Related searches</h2><ul>{chips}</ul><p class="muted small">Similar topics, found by Wikipedia&rsquo;s own search.</p></section>'
    return out


def search_tools_html(q, when):
    """A quiet row under the tabs: limit by date, and a reminder of the words you can type."""
    def link(key, label):
        params = {"q": q, **({"d": key} if key else {})}
        cur = ' aria-current="true"' if key == when else ""
        return f'<a href="/search?{e(urllib.parse.urlencode(params))}"{cur}>{e(label)}</a>'
    times = link("", "Any time") + "".join(link(k, v) for k, v in WHEN_LABEL.items())
    return (f'<details class="stools"{" open" if when else ""}><summary>Tools{": " + e(WHEN_LABEL[when]) if when else ""}</summary>'
            f'<div class="st-row"><span class="st-times">{times}</span></div>'
            f'<p class="muted small st-help">Type these in the search box: <code>"exact words"</code> · <code>-leave-out</code> · '
            f'<code>site:nasa.gov</code> · <code>filetype:pdf</code>. <a href="/tips#tools">More tips</a></p></details>')


# --------------------------------------------------- mixed rows on All ----
# Like other search engines, the All tab mixes in a row of pictures, a row of videos and top
# stories between the web results. They come from the free sources only (never Brave), so they
# cost nothing, and they are filtered the same way as the Images, Videos and News tabs.

def mix_start(q, cfg, band, school, safe):
    if parse_ops(q)["any"] or quick.tool_query(q) or quick.tracking(q) or len(q) > 120 or business_words(q):
        return {}          # a business's hours don't need picture, video or news rows (for example, council-meeting videos)
    futs = {}
    if cfg.get("images", True):
        futs["images"] = _mix_pool.submit(media_search, q, "images", 1, cfg, band, school, False, safe, {})
    if cfg.get("videos", True):
        futs["videos"] = _mix_pool.submit(media_search, q, "videos", 1, cfg, band, school, False, safe, {})
    if cfg.get("news", True) and band != "k5":
        feeds = tuple((f["name"], f["url"]) for f in cfg.get("news_feeds") or DEFAULT_CONFIG["news_feeds"])
        futs["news"] = _mix_pool.submit(cached_call, "mixnews", _mix_news, (q, feeds), 600)
    return futs


def _mix_news(q, feeds):
    return answers.news(q, [{"name": n, "url": u} for n, u in feeds], UA)[0]


def _age_days(when):
    if not when:
        return 99
    now = dt.datetime.now(dt.timezone.utc) if when.tzinfo else dt.datetime.utcnow()
    return (now - when).total_seconds() / 86400


def mix_rows(q, futs, cfg, band, filt, n_results):
    """{position after which to insert: html} for the All tab."""
    out = {}
    if not futs or n_results < 3:
        return out
    blocked = blocked_domains_for(cfg, band) if filt else ()
    ok = (lambda it, text: not host_blocked(it, blocked) and not blocked_word(text, cfg["blocked_keywords"], cfg["protected_terms"])) if filt else (lambda it, text: True)
    deadline = time.time() + 1.2

    def got(name):
        f = futs.get(name)
        if not f:
            return None
        try:
            return f.result(timeout=max(0.05, deadline - time.time()))
        except Exception:
            return None
    news = got("news")
    if news:
        items = [n for n in news if ok(n["url"], n["title"] + " " + n.get("desc", ""))]
        fresh = [n for n in items if _age_days(n.get("when")) < 4][:3]
        if len(fresh) >= 2:
            lis = "".join(f'<li><a href="{e(n["url"])}" rel="noopener noreferrer"><b>{e(n["title"])}</b></a>'
                          f'<span class="muted small">{e(n["source"])} · {e(n["when"].strftime("%b %-d"))}</span></li>' for n in fresh)
            out[2] = (f'<li class="mixrow mix-news"><h2 class="mix-h">Top stories</h2><ul class="mrow-news">{lis}</ul>'
                      f'<a class="mix-more" href="/search?{e(urllib.parse.urlencode({"q": q, "t": "news"}))}">More news →</a></li>')
    imgs = got("images")
    if imgs:
        tiles = [it for it in imgs[0] if it.get("thumb") and ok(it["page"], it["title"] + " " + it.get("desc", ""))][:6]
        if len(tiles) >= 3:
            lis = "".join(f'<li><a href="{e(it["page"])}" rel="noopener noreferrer" title="{e(it["title"])}"><img src="{e(media.img_url(it["thumb"]))}" alt="{e(it["title"])}" loading="lazy"></a></li>' for it in tiles)
            out[4] = (f'<li class="mixrow mix-img"><h2 class="mix-h">Images</h2><ul class="mrow">{lis}</ul>'
                      f'<a class="mix-more" href="/search?{e(urllib.parse.urlencode({"q": q, "t": "images"}))}">More images →</a>'
                      f'<script src="/static/media.js?v={WYSP_VERSION}"></script></li>')
    vids = got("videos")
    if vids:
        tiles = [it for it in vids[0] if it.get("thumb") and ok(it["page"], it["title"] + " " + it.get("desc", ""))][:4]
        if len(tiles) >= 2:
            lis = "".join(f'<li class="mv"><a href="{e(it["page"])}" rel="noopener noreferrer"><span class="vthumb"><img src="{e(media.img_url(it["thumb"], fb="news"))}" alt="" loading="lazy">'
                          f'{f"<span class={chr(34)}dur{chr(34)}>{e(it[chr(100) + chr(117) + chr(114) + chr(97) + chr(116) + chr(105) + chr(111) + chr(110)])}</span>" if it.get("duration") else ""}<span class="play" aria-hidden="true"></span></span>'
                          f'<b>{e(it["title"])}</b></a><span class="muted small">{e(it.get("site", ""))}</span></li>' for it in tiles)
            out[7 if n_results >= 8 else n_results] = (f'<li class="mixrow mix-vid"><h2 class="mix-h">Videos</h2><ul class="mrow mrow-v">{lis}</ul>'
                                                       f'<a class="mix-more" href="/search?{e(urllib.parse.urlencode({"q": q, "t": "videos"}))}">More videos →</a></li>')
    return out


LATE_FAST = 1.2      # seconds the page waits for the answer box when JavaScript can fill it in afterwards
EXTRA_LIMIT = 6.0    # seconds it waits without JavaScript; a box that isn't ready by then is left out
_late_pool = cf.ThreadPoolExecutor(max_workers=8)
_late = {}           # random key -> (expires, future); kept in memory for a minute, never written down
_late_lock = threading.Lock()


def general_panel(q, wiki, band, cfg, filt):
    """"how long do sea turtles live" showed "Kemp's ridley sea turtle" in the side panel. For a
    question about a thing that has its own article ("Sea turtle"), a narrower article whose name holds that
    name plus more words (one species, one place) gives way to the general one."""
    qa = answers.question(q)
    if not qa or not wiki or qa.get("kind") in ("holder", "why"):
        return wiki
    pages = _quiet(answers.qa_pages, qa, "simple" if band == "k5" else "en", UA) or []
    if not pages:
        return wiki
    own = pages[0][0]
    same = lambda a, b: (lambda x, y: bool(x) and len(x) == len(y) and all(any(p.startswith(w) or w.startswith(p) for p in y) for w in x))(
        answers._subject_words(a), answers._subject_words(b))
    cur = wiki.get("title", "").replace("_", " ")
    cw, ow = answers._subject_words(cur), answers._subject_words(own)
    narrower = len(cw) > len(ow) and all(any(c.startswith(w) or w.startswith(c) for c in cw) for w in ow)
    if same(own, qa["subject"]) and cur != own and not narrower:
        # Wikidata knows the family tree even when the names differ ("Leatherback" sits under the sea turtles).
        narrower = bool(_quiet(answers.wd_under, cur, own, "simple" if band == "k5" else "en", UA))
    if same(own, qa["subject"]) and cur != own and narrower:
        return panel_for(q, own, band, cfg, filt) or wiki
    return wiki


_MEDIA_DESC = re.compile(r"\b(film|movie|song|album|single|band|television series|tv series|video game|musical|soundtrack)\b", re.I)


def follow_quote(q, answer_h, wiki, band, cfg, filt):
    """The side panel follows the article the answer box quoted ("Diffuse sky radiation" for
    "why is the sky blue?"), never a name match like a team or album."""
    if not cfg.get("wiki_panel", True):
        return wiki
    wiki = general_panel(q, wiki, band, cfg, filt)
    if 'class="answer quote' not in answer_h:
        return wiki
    m = re.search(r'From <a href="https://(?:en|simple)\.wikipedia\.org/wiki/([^"#]+)', answer_h)
    qt = urllib.parse.unquote(html.unescape(m.group(1))).replace("_", " ") if m else ""
    # Other questions keep their panel when it's about the search (add, don't subtract).
    kind = (answers.question(q) or {}).get("kind", "")
    # "who wrote romeo and juliet" quoted the play but the panel showed the 1996 film. A panel about a
    # film/song/album the question never asked for gives way to the quoted article too.
    media_panel = bool(wiki and _MEDIA_DESC.search(wiki.get("desc", "") or "") and not _MEDIA_DESC.search(q))
    if qt and (not wiki or (wiki.get("title", "").replace("_", " ") != qt
                            and (kind == "why" or media_panel or match_strength(topic_words(q), wiki.get("title", "")) <= 0))):
        wiki = panel_for(q, qt, band, cfg, filt, quoted=True) or wiki
    return wiki


ANSWER_REASONS = {"wrong": "The answer is wrong", "offtopic": "It answers a different question", "outdated": "It's out of date",
                  "other": "Something else"}


def answer_shown(ans):
    """The start of what an answer box says (its quote, date line or first step), for a "Wrong answer?" report."""
    m = (re.search(r'<blockquote class="a-quote".*?</blockquote>', ans, re.S) or re.search(r'<p class="a-mid">.*?</p>', ans, re.S)
         or re.search(r'<li[^>]*>.*?</li>', ans, re.S))
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", m.group(0) if m else "")).split())[:160]


def with_wrong_link(q, ans):
    """A "Wrong answer?" link on quoted, date and how-to boxes. A report becomes a search test."""
    m = re.search(r'<aside class="answer (?:quote|howto)\b', ans or "")
    if not m or 'class="answer qnone' in ans:
        return ans
    end = ans.find("</aside>", m.start())
    shown = answer_shown(ans[m.start():end])
    if end < 0 or not shown:
        return ans
    src = re.search(r'class="a-src[^"]*">[^<]*<a href="(https?://[^"]+)"', ans[m.start():end])
    args = {"q": q[:200], "s": shown, **({"u": html.unescape(src.group(1)).split("#")[0][:400]} if src else {})}
    link = (f'<p class="a-rep small"><a href="/report-answer?{e(urllib.parse.urlencode(args))}" rel="nofollow" '
            f'title="Tell us this answer is wrong, off topic or out of date">Wrong answer?</a></p>')
    return ans[:end] + link + ans[end:]


def report_answer_html(q, shown, url):
    opts = "".join(f'<label class="rr"><input type="radio" name="reason" value="{k}"{" checked" if k == "wrong" else ""}> {e(v)}</label>'
                   for k, v in ANSWER_REASONS.items())
    return f"""<article class="prose">
<h2>Report a wrong answer</h2>
<p>Search: <b>{e(q)}</b><br>The answer box said: <i>{e(shown)}</i>{('<br>From: <b>' + e(url) + '</b>') if url else ''}</p>
<form method="post" action="/report" class="report">
<input type="hidden" name="q" value="{e(q)}"><input type="hidden" name="s" value="{e(shown)}"><input type="hidden" name="u" value="{e(url)}"><input type="hidden" name="kind" value="answer">
<fieldset><legend>What's wrong with it?</legend>{opts}</fieldset>
<label>What should it say? (optional) <input name="note" maxlength="300"></label>
<button>Send report</button>
<p class="muted">We save only the search words, the start of the answer, its source, your reason, the date and your note, for 30 days. Nothing about you. The search becomes one of our tests, so we see it until the answer is fixed.</p>
</form></article>"""


def extra_cards(q, band, cfg, filt, school):
    """Cards added under the answer box, never in place of anything.
    A side-by-side facts table for comparisons, a MedlinePlus health summary, and a scores card of links."""
    ok = (lambda t: not blocked_word(t, cfg["blocked_keywords"], cfg["protected_terms"])) if filt or school else (lambda t: True)
    jobs = []
    if osw(cfg, "compare") and intents.compare_query(q):
        jobs.append(("Comparison table", _pool.submit(intents.compare_card, q, UA, e, ok)))
    if osw(cfg, "scores") and intents.score_query(q):
        ce = []
        if osw(cfg, "currentevents"):
            ce = _quiet(cached_call, "news:ce", intents.current_events_search, (intents.score_query(q), UA), 900) or []
        keys = {"balldontlie": optional_key("balldontlie"), "footballdata": optional_key("footballdata")}
        jobs.append(("Scores card", _pool.submit(intents.scores_card, q, UA, e, ce, keys)))
    elif osw(cfg, "medlineplus") and not intents.compare_query(q) and intents.health_topic_words(q):
        jobs.append(("Health card", _pool.submit(intents.health_card, q, UA, e, ok)))
    out = ""
    for name, f in jobs:
        try:
            out += f.result(timeout=6) or ""
        except Exception as ex:
            print(f"{name}: failed ({type(ex).__name__} {getattr(ex, 'code', '')})", file=sys.stderr, flush=True)
    return out


def late_answer_job(req_vars, q, kept, band, cfg, filt, school, wiki):
    """The quoted answer (or how-to steps) and the side panel that goes with it."""
    for k, v in req_vars.items():
        setattr(_req, k, v)
    t0 = time.time()
    extra_f = _mix_pool.submit(extra_cards, q, band, cfg, filt, school)
    answer_h = ""
    try:
        answer_h = quoted_answer(q, kept, band, cfg, filt)
    except Exception as ex:
        print(f"quote: failed ({type(ex).__name__})", file=sys.stderr, flush=True)
    if (not answer_h or 'class="answer qnone' in answer_h) and howto.is_howto(q):
        try:
            answer_h = how_answer(q, kept, band, cfg, filt, school) or answer_h
        except Exception as ex:
            print(f"howto: failed ({type(ex).__name__})", file=sys.stderr, flush=True)
    speed.record("Answer box", time.time() - t0)
    new_wiki = follow_quote(q, answer_h, wiki, band, cfg, filt)
    try:
        answer_h = with_wrong_link(q, answer_h)
    except Exception as ex:
        print(f"answer report link failed ({type(ex).__name__})", file=sys.stderr, flush=True)
    try:
        answer_h += extra_f.result(timeout=max(0.5, 7 - (time.time() - t0)))
    except Exception as ex:
        print(f"extra cards: failed ({type(ex).__name__})", file=sys.stderr, flush=True)
    return answer_h, new_wiki


def late_slot(fut, wiki):
    """An empty spot that static/late.js fills when the answer box is ready."""
    key = base64.urlsafe_b64encode(os.urandom(12)).decode()
    now = time.time()
    with _late_lock:
        for k in [k for k, v in _late.items() if v[0] < now]:
            _late.pop(k, None)
        _late[key] = (now + 60, fut, wiki)
    return f'<div class="late-ans" data-late="{key}" aria-live="polite"></div><script src="/static/late.js?v={WYSP_VERSION}" defer></script>'


def late_json(key):
    """What /late sends back: the answer box and, if it changed, the side panel."""
    with _late_lock:
        item = _late.get(key)
    if not item:
        return {"answer": "", "panel": ""}
    try:
        answer_h, new_wiki = item[1].result(timeout=max(0.1, min(10.0, item[0] - time.time())))
    except Exception:
        return {"answer": "", "panel": ""}
    with _late_lock:
        _late.pop(key, None)
    changed = new_wiki is not item[2] and new_wiki
    return {"answer": answer_h or "", "panel": wiki_panel_html(new_wiki) if changed else ""}


def results_html(q, results, removed, cfg, page_no, used, failed, safe, band, school=False, wiki=None, places_h="", answer_h=""):
    mix = getattr(_req, "mix", None) or {}
    items = "".join(result_li(r) + mix.get(i + 1, "") for i, r in enumerate(results))
    biz_h = business_links_html(q, bool(results), results, "biz-card" in places_h) if page_no == 1 else ""
    if not items:
        items = '' if biz_h or places_h else '<li class="empty">No results. Try different words.</li>'
    note = ""
    if removed:
        note = f'<details class="hidden-note"><summary>{removed} result(s) hidden by {"your school\'s" if school else "the safety"} filter.</summary>{report_form(q, "results", school)}</details>'
    warn = ""
    if failed:
        warn = f'<p class="muted">Some sources didn\'t answer this time ({e(", ".join(SOURCE_LABELS.get(f, f) for f in failed))}), so results may be fewer.</p>'
    safe_t = "SafeSearch strict, locked" if cfg["safe_search_locked"] else {"strict": "SafeSearch strict", "moderate": "SafeSearch moderate"}.get(safe, "SafeSearch off, no filtering")
    when = getattr(_req, "when", "")
    dq = {"d": when} if when else {}
    prev_l = f'<a href="/search?{e(urllib.parse.urlencode({"q": q, "p": page_no - 1, **dq}))}">← Previous</a>' if page_no > 1 else ""
    next_l = f'<a href="/search?{e(urllib.parse.urlencode({"q": q, "p": page_no + 1, **dq}))}">Next →</a>' if results else ""
    tools_note = f'<p class="muted">{e(_req.tools_note)}</p>' if getattr(_req, "tools_note", "") else ""
    src_t = ", ".join(SOURCE_LABELS.get(s, s) for s in used)
    band_t = f" · {e(BAND_LABELS[band])}" if school else ""
    # Maps and encyclopedia cards go in the side column on wide screens (above the results on phones).
    # Direct answers and how-to steps stay at the top of the results.
    side_cards = places_h
    # On phones a tool someone picked (calculator, timer, weather, world clock...) comes first, above the side panel.
    tool_first = bool(re.search(r'<aside class="answer (?:tool|trans|calc|conv|dict|wx|sc (?:time|element|sun))\b', answer_h))
    # Weather stays at the top of the results as a full-width card; other place cards go to the side.
    m = re.search(r'<aside class="answer sc\b.*?</aside>', answer_h, re.S)
    if m:
        side_cards += m.group(0)
        answer_h = answer_h.replace(m.group(0), "", 1)
    more = more_wysp_html(q, cfg, band) if page_no == 1 else ""
    side = f'<div class="serp-side">{side_cards}{wiki_panel_html(wiki)}{more}</div>'
    return f"""{tabs_html(q, "all", cfg)}
<div class="serp{" tool-first" if tool_first else ""}"><div class="serp-main">{search_tools_html(q, when)}<p class="meta">{safe_t}{band_t}{" · " + e(WHEN_LABEL[when]) if when else ""} · From {e(src_t)}</p>
{tools_note}{warn}{note}{answer_h}{biz_h}<ol class="results">{items}</ol>{getattr(_req, "related_h", "") if page_no == 1 else ""}<nav class="pager">{prev_l} <span>Page {page_no}</span> {next_l}</nav></div>
{side}</div>"""


def stock_credit(items):
    """Pixabay asks that people see where its pictures come from; Pexels asks for a clear link to Pexels."""
    got = {it.get("src") for it in items}
    bits = ([' <a href="https://pixabay.com/" rel="noopener noreferrer">Pixabay</a>'] if "pixabay" in got else []) + \
           ([' <a href="https://www.pexels.com" rel="noopener noreferrer">Pexels</a>'] if "pexels" in got else [])
    return f'<p class="muted small">Free photos also come from{" and".join(bits)}.</p>' if bits else ""


def media_html(q, kind, items, cfg, page_no, failed, removed, school, safe="strict"):
    if kind == "images":
        cells = "".join(f"""<li class="tile"><a href="{e(it['page'])}" rel="noopener noreferrer">
<span class="thumb"><img src="{e(media.img_url(it['thumb']))}" alt="{e(it['title'])}" loading="lazy"></span>
<span class="cap"><span class="ct">{e(it['title'])}</span><span class="cs">{e(it.get('site', ''))}{f" · {e(it['license'])}" if it.get('license') else ""}</span></span></a></li>"""
                        for it in items if it.get("thumb"))
        grid = (f'<ul class="img-grid">{cells}</ul><script src="/static/media.js?v={WYSP_VERSION}"></script>' if cells
                else '<p class="empty">No images found. Try different words.</p>')
        credit = '<p class="muted small">Openly licensed images come from <a href="https://openverse.org" rel="noopener noreferrer">Openverse</a>. Check each image\'s license before reusing it.</p>' + stock_credit(items)
    elif kind == "audio":
        cells = "".join(f"""<li class="vid aud"><a href="{e(it['page'])}" rel="noopener noreferrer">
<span class="vthumb">{f'<img src="{e(media.img_url(it["thumb"], fb="news"))}" alt="" loading="lazy">' if it.get("thumb") else ""}{f'<span class="dur">{e(it["duration"])}</span>' if it.get("duration") else ""}<span class="play" aria-hidden="true"></span></span>
<span class="vbody"><span class="vt">{e(it['title'])}</span><span class="cs">{e(it.get('site', ''))}{f" · {e(it['credit'])}" if it.get('credit') else ""}{f" · {e(it['date'])}" if it.get('date') else ""}{f" · {e(it['license'])}" if it.get('license') else ""} · <span class="ext">listen there ↗</span></span>
{f'<span class="vd">{e(it["desc"])}</span>' if it.get("desc") else ""}</span></a></li>""" for it in items)
        grid = f'<ul class="vid-list">{cells}</ul>' if cells else '<p class="empty">No recordings found. Try different words.</p>'
        credit = ('<p class="muted small">Audiobooks from <a href="https://librivox.org" rel="noopener noreferrer">LibriVox</a> volunteers, old radio shows and historic recordings '
                  'come from the <a href="https://archive.org" rel="noopener noreferrer">Internet Archive</a>; openly licensed sounds and music come from '
                  '<a href="https://openverse.org" rel="noopener noreferrer">Openverse</a>, with each license shown. Recordings play on the site that hosts them; '
                  'nothing loads from there until you choose to go.</p>')
    else:
        cells = "".join(f"""<li class="vid"><a href="{e(it['page'])}" rel="noopener noreferrer">
<span class="vthumb"><img src="{e(media.img_url(it['thumb']))}" alt="" loading="lazy">{f'<span class="dur">{e(it["duration"])}</span>' if it.get("duration") else ""}<span class="play" aria-hidden="true"></span></span>
<span class="vbody"><span class="vt">{e(it['title'])}</span><span class="cs">{e(it.get('site', ''))}{f" · {e(it['date'])}" if it.get('date') else ""}{' · <span class="ext">opens on YouTube ↗</span>' if media.is_youtube(it['page']) else ""}</span>
{f'<span class="vd">{e(it["desc"])}</span>' if it.get("desc") else ""}</span></a></li>""" for it in items)
        grid = f'<ul class="vid-list">{cells}</ul>' if cells else '<p class="empty">No videos found. Try different words.</p>'
        credit = ('<p class="muted small">Videos open on the site that hosts them, such as YouTube. We never embed players, so nothing loads from video sites until you choose to go there. '
                  'Video results come from Brave Search, NASA, PeerTube and the Internet Archive (public-domain and educational films).'
                  + (' Some YouTube results come from the YouTube API Services; see the <a href="https://www.youtube.com/t/terms" rel="noopener noreferrer">YouTube Terms of Service</a> '
                     'and <a href="https://policies.google.com/privacy" rel="noopener noreferrer">Google Privacy Policy</a>.' if cfg.get("youtube_api") and youtube_key_saved() else "")
                  + " Videos from learning channels and learning sites are listed first. On K-5 addresses, only those are shown.</p>")
    warn = f'<p class="muted">Some sources didn\'t answer this time ({e(", ".join(failed))}).</p>' if failed else ""
    note = f'<p class="muted">{removed} hidden by {"your school\'s" if school else "the safety"} filter.</p>' if removed else ""
    ifl = getattr(_req, "ifl", {}) if kind == "images" else {}
    prev_l = f'<a href="/search?{e(urllib.parse.urlencode({"q": q, "t": kind, "p": page_no - 1, **ifl}))}">← Previous</a>' if page_no > 1 else ""
    next_l = f'<a href="/search?{e(urllib.parse.urlencode({"q": q, "t": kind, "p": page_no + 1, **ifl}))}">Next →</a>' if items else ""
    tools = img_filters_html(q, ifl) if kind == "images" else ""
    return f"""{tabs_html(q, kind, cfg)}<div class="media{" audio" if kind == "audio" else ""}">{tools}<p class="meta">{"SafeSearch strict, locked" if cfg["safe_search_locked"] else {"strict": "SafeSearch strict", "moderate": "SafeSearch moderate"}.get(safe, "SafeSearch off, no filtering")}</p>{warn}{note}{grid}
<nav class="pager">{prev_l} <span>Page {page_no}</span> {next_l}</nav>{credit}</div>"""


IMG_SIZES = {"large": "Large", "medium": "Medium", "small": "Small"}
IMG_COLORS = ["red", "orange", "yellow", "green", "blue", "purple", "pink", "brown", "black", "white", "gray"]


def img_filters(qs):
    f = {"size": qs.get("size", [""])[0], "color": qs.get("color", [""])[0], "lic": qs.get("lic", [""])[0]}
    return {k: v for k, v in f.items() if (k == "size" and v in IMG_SIZES) or (k == "color" and v in IMG_COLORS) or (k == "lic" and v == "free")}


def img_filters_html(q, filt):
    def link(key, val, label, cls=""):
        nf = {**filt}
        if val:
            nf[key] = val
        else:
            nf.pop(key, None)
        cur = ' aria-current="true"' if filt.get(key, "") == val else ""
        return f'<a{cls} href="/search?{e(urllib.parse.urlencode({"q": q, "t": "images", **nf}))}"{cur}>{label}</a>'
    sizes = link("size", "", "Any") + "".join(link("size", k, v) for k, v in IMG_SIZES.items())
    colors = link("color", "", "Any") + "".join(link("color", c, f'<span class="visually-hidden">{c}</span>', f' class="cdot c-{c}" title="{c.title()}"') for c in IMG_COLORS)
    lic = link("lic", "", "Any license") + link("lic", "free", "Free to use")
    note = []
    if filt.get("size"):
        note.append("Size uses Openverse, the only image source here that knows picture sizes.")
    if filt.get("color"):
        note.append(f"Color adds “{e(filt['color'])}” to your search words.")
    if filt.get("lic"):
        note.append("Free to use shows public-domain and Creative Commons pictures, as each source labels them. Check the license before reusing one.")
    return (f'<details class="stools ifl"{" open" if filt else ""}><summary>Tools{": " + e(", ".join(IMG_SIZES.get(v, v.title()) if k != "lic" else "Free to use" for k, v in filt.items())) if filt else ""}</summary>'
            f'<div class="st-row"><span class="st-times"><b>Size</b> {sizes}</span></div>'
            f'<div class="st-row"><span class="st-times"><b>Color</b> {colors}</span></div>'
            f'<div class="st-row"><span class="st-times"><b>License</b> {lic}</span></div>'
            f'{f"<p class=\"muted small\">{' '.join(note)}</p>" if note else ""}</details>')


_ia_last_good = ByteCache(20 * MB)    # (tab, search, page, safe) -> the Internet Archive's last non-empty answer, in memory only


_PHOTO_SRC = {"inat", "openverse", "commons", "smithsonian", "pixabay", "pexels"}
_PAPER_TITLE = re.compile(r"(?i)\b(?:letters?|cards?|pages?|manuscripts?|newspapers?|catalog(?:ue)?s?|documents?|texts?|tickets?|"
                          r"programs?|programmes?|certificates?|records?|forms?|leaflets?|pamphlets?|playbills?|sheet music|title page|"
                          r"typescripts?|correspondence|memorandum|report)\b")


def school_photo_rank(it):
    """0 for nature and photo collections, 1 for the rest, 2 for scanned papers (by their title)."""
    if _PAPER_TITLE.search(it.get("title", "")):
        return 2
    return 0 if it.get("src") in _PHOTO_SRC else 1


def drop_same_titles(items):
    """"Scientists Use NASA Landsat..." showed 3 times in "dinosaur fossils" (one item, several copies).
    Items with the same title of 3 or more words are kept once; short titles like "Frogs" name different pictures."""
    out, seen = [], set()
    for it in items:
        t = " ".join(re.findall(r"\w+", (it.get("title") or "").lower()))
        if len(t.split()) >= 3:
            if t in seen:
                continue
            seen.add(t)
        out.append(it)
    return out


def media_query(q):
    """The search sent to picture and video collections: "wwe results" -> "wwe". Their searches need every word,
    and no photo is titled "results", so a news-style word emptied the Images tab (Dec 16 nightly test)."""
    words = q.split()
    keep = [w for w in words if w.lower().strip("?!.,") not in RESULT_WORDS]
    return " ".join(keep) if keep and len(keep) < len(words) and topic_words(" ".join(keep)) else q


def media_search(q, kind, page_no, cfg, band, school=False, paid=True, safe="strict", filters=None):
    """Images, videos or audio from every source at once, strictest safety settings."""
    ua = UA
    jobs = {}
    filters = filters or {}
    if kind in ("images", "videos"):
        q = media_query(q)
    if kind == "images" and filters.get("color"):
        q = f"{q} {filters['color']}"
    # Wikipedia's own name for the thing ("northern lights" -> "Aurora"), looked up while the sources answer.
    meaning_f = search_meaning(q, cfg, {"site": "", "filetype": "", "phrases": []}) if kind in ("images", "videos") else None

    def keyed(name, fn, capped=None):
        if capped and not paid:
            return
        if name == "brave" and kind not in cfg.get("brave_tabs", DEFAULT_CONFIG["brave_tabs"]):
            return          # Brave's daily searches are kept for the tabs where free sources are weakest
        try:
            key = api_key(name)
        except NotConfigured:
            return
        def job(*_):
            if capped:
                spend(capped, cfg)
            return fn(q, page_no, ua, key, safe)
        jobs[SOURCE_LABELS.get(name, name)] = (job, (q, page_no, safe))

    if kind == "images":
        jobs["Openverse"] = (media.img_openverse, (q, page_no, ua, safe, filters.get("size", "")))
        if cfg.get("archive", True):
            jobs["Internet Archive"] = (media.img_archive, (q, page_no, ua, safe))
        jobs["NASA"] = (media.img_nasa, (q, page_no, ua))
        if band != "k5":
            jobs["Library of Congress"] = (media.img_loc, (q, page_no, ua))
        if not school:
            jobs["The Met"] = (media.img_met, (q, page_no, ua))
            jobs["Art Institute of Chicago"] = (media.img_artic, (q, page_no, ua))
        keyed("smithsonian", media.img_smithsonian)
        # Pixabay asks that answers be kept 24 hours; Pexels allows 200 calls an hour, so it's kept a day too.
        keyed("pixabay", lambda q_, p_, ua_, key_, safe_="strict": cached_call("img:pixabay", media.img_pixabay, (q_, p_, ua_, key_, safe_), 86400))
        if band != "k5":      # Pexels has no SafeSearch of its own
            keyed("pexels", lambda q_, p_, ua_, key_, safe_="strict": cached_call("img:pexels", media.img_pexels, (q_, p_, ua_, key_, safe_), 86400))
        keyed("dpla", media.img_dpla)
        keyed("europeana", media.img_europeana)
        keyed("nara", media.img_nara)
        if not school:
            keyed("harvard", media.img_harvard)
        if band != "k5":
            keyed("trove", media.img_trove)
        if cfg.get("digitalnz") and band != "k5":
            jobs["DigitalNZ"] = (media.img_digitalnz, (q, page_no, ua, optional_key("digitalnz"), safe))
        if cfg.get("rijksmuseum") and not school:
            jobs["Rijksmuseum"] = (media.img_rijks, (q, page_no, ua, safe))
        if not school:
            jobs["Cleveland Museum of Art"] = (media.img_cleveland, (q, page_no, ua))
        if osw(cfg, "inaturalist"):
            jobs["iNaturalist"] = (osrc.img_inat, (q, page_no, ua, safe))
        if osw(cfg, "vam") and not school:
            jobs["V&A Museum"] = (osrc.img_vam, (q, page_no, ua, safe))
        if osw(cfg, "wellcome") and not school:
            jobs["Wellcome Collection"] = (osrc.img_wellcome, (q, page_no, ua, safe))
        if osw(cfg, "sciencemuseum") and band != "k5":
            jobs["Science Museum Group"] = (osrc.img_sciencemuseum, (q, page_no, ua, safe))
        if osw(cfg, "commonsimages") and band != "k5":
            jobs["Wikimedia Commons"] = (osrc.img_commons, (q, page_no, ua, safe))
        if "brave" in cfg["sources"]:
            keyed("brave", media.img_brave, "brave")
        order = ["Brave", "Pixabay", "Openverse", "Pexels", "Wikimedia Commons", "Smithsonian", "NASA", "National Archives", "Library of Congress", "DPLA", "Internet Archive",
                 "Europeana", "Trove (National Library of Australia)", "DigitalNZ", "The Met", "Harvard Art Museums", "Rijksmuseum", "Art Institute of Chicago", "Cleveland Museum of Art",
                 "iNaturalist", "V&A Museum", "Science Museum Group", "Wellcome Collection"]
    elif kind == "audio":
        jobs["Internet Archive"] = (media.aud_archive, (q, page_no, ua, safe, band))
        jobs["Openverse"] = (media.aud_openverse, (q, page_no, ua, safe))
        if osw(cfg, "radiobrowser") and not school:
            jobs["Radio Browser"] = (osrc.aud_radio, (q, page_no, ua, safe))
        pk, ps = optional_key("podcastindex"), optional_key("podcastindex_secret")
        if osw(cfg, "podcastindex") and pk and ps:
            jobs["Podcast Index"] = (osrc.aud_podcasts, (q, page_no, ua, safe, pk, ps))
        order = ["Internet Archive", "Podcast Index", "Openverse", "Radio Browser"]
    else:
        jobs["NASA"] = (media.vid_nasa, (q, page_no, ua))
        if not school:
            jobs["PeerTube"] = (media.vid_peertube, (q, page_no, ua, safe))
        if cfg.get("archive", True):
            jobs["Internet Archive"] = (media.vid_archive, (q, page_no, ua, safe))
        if cfg.get("youtube_api"):
            keyed("youtube", media.vid_youtube, "youtube")
        if "brave" in cfg["sources"]:
            keyed("brave", media.vid_brave, "brave")
        if osw(cfg, "commonsvideo") and band != "k5":
            jobs["Wikimedia Commons"] = (osrc.vid_commons, (q, page_no, ua, safe))
        order = ["Brave", "YouTube", "NASA", "Internet Archive", "Wikimedia Commons", "PeerTube"]
    # Paid or capped sources are cached for a day (YouTube allows up to 30); Brave's terms allow none.
    ttl = {"Brave": 0, "YouTube": 86400, "Library of Congress": 86400, "Harvard Art Museums": 86400, "Rijksmuseum": 86400}
    futures = {_media_pool.submit(cached_call, f"{kind}:{name}", fn, args, ttl.get(name, 3600)): name
               for name, (fn, args) in jobs.items()}
    done, not_done = cf.wait(futures, timeout=TIMEOUT + 0.5)
    # On Videos and Audio the Internet Archive is often the main free
    # source and its search is slow. When it's still working and the others found little, wait a bit longer.
    slow = [f for f in not_done if futures[f] == "Internet Archive"]
    if slow and kind in ("videos", "audio"):
        found = sum(len(f.result() or []) for f in done if not f.exception())
        if found < 8:
            more, _ = cf.wait(slow, timeout=media.ARCHIVE_TIMEOUT - TIMEOUT)
            done, not_done = done | more, not_done - more
    got, failed = {}, [futures[f] for f in not_done if futures[f] not in QUIET_SOURCES]
    for f in not_done:
        if f.cancel():       # still in line for a free thread: not the source's fault, and nobody needs it now
            SOURCE_ERRORS[futures[f]] = BUSY
            continue
        SOURCE_ERRORS[futures[f]] = f"slower than {TIMEOUT + 0.5:g} s"
        speed.over_limit(speed_name(f"{kind}:{futures[f]}"))
    for f in done:
        try:
            got[futures[f]] = f.result()
        except Exception as ex:
            SOURCE_ERRORS[futures[f]] = error_reason(ex)
            if futures[f] not in QUIET_SOURCES:
                failed.append(futures[f])
    if "The Met" in jobs and "The Met" not in got:
        media.met_backoff()       # slow or refused: skip it quietly for 15 minutes
    # The Archive's last good answer for the same search stands in when it is slow or down this time.
    ia_key = (kind, q.lower(), page_no, safe)
    if "Internet Archive" in jobs:
        if "Internet Archive" in got:
            if got["Internet Archive"]:
                with _cache_lock:
                    if len(_ia_last_good) > 3000:
                        _ia_last_good.pop(next(iter(_ia_last_good)))
                    _ia_last_good[ia_key] = got["Internet Archive"]
        elif ia_key in _ia_last_good:
            got["Internet Archive"] = _ia_last_good[ia_key]
            failed = [f for f in failed if f != "Internet Archive"]
    if kind == "videos":
        for name in ("Brave", "YouTube"):
            if name not in got:
                continue
            if band == "k5":   # grades K-5: only learning channels and learning sites
                got[name] = [v for v in got[name] if v.get("trusted")]
            else:              # everyone else: learning channels and sites first
                got[name] = sorted(got[name], key=lambda v: not v.get("trusted"))
    if kind == "images" and filters.get("size"):
        got = {n: v for n, v in got.items() if n == "Openverse"}
        failed = [f for f in failed if f == "Openverse"]
    if kind in ("images", "videos"):
        # Every meaningful word has to be in the title or description ("wwe results" is not a
        # painting called "Frightful Result"), and pictures from a host whose pictures keep failing
        # to load are left out. Brave and YouTube already rank by relevance, so they're trusted.
        words = topic_words(q)
        # On these tabs "film", "video" or "photo" says what kind of result is wanted, not what it's about.
        words = [w for w in words if w not in MEDIUM_WORDS] or words
        need = 1.0 if len(words) <= 2 else 0.67
        # Pictures that also use Wikipedia's name for the subject come first among equal matches: for "northern lights"
        # an aurora photo before a plate, a flower or a theatre poster called "Northern Lights".
        alias_w = []
        try:
            alias = ((meaning_f.result(timeout=0.5) if meaning_f else None) or {}).get("alias", "")
            alias_w = [w for w in topic_words(re.sub(r"\s*\(.*\)$", "", alias)) if w not in words]
        except Exception:
            alias_w = []
        for n in list(got):
            if n in ("Brave", "YouTube"):
                continue
            # The Archive's own search already needs every word somewhere in an item's record, so half is enough here.
            nd = min(need, 0.5) if n == "Internet Archive" else need
            keep = [it for it in got[n] if match_strength(words, it.get("title", ""), f'{it.get("desc", "")} {it.get("tags", "")}', syn=True) >= nd
                    and not media.host_unreliable(it.get("thumb", ""))]
            keep.sort(key=lambda it: (-match_strength(words, it.get("title", "")),
                                      -(match_strength(alias_w, it.get("title", ""), f'{it.get("desc", "")} {it.get("tags", "")}') if alias_w else 0),
                                      -match_strength(words, it.get("title", ""), f'{it.get("desc", "")} {it.get("tags", "")}')))
            got[n] = keep
    items = media.interleave([got[n] for n in order if n in got])
    tw = [w for w in topic_words(q) if w not in MEDIUM_WORDS] or topic_words(q)
    if tw:
        # Items named like the search come before ones that only mention it in a long description
        # (for example, "beethoven moonlight sonata" on Audio opened with a Wilkie Collins radio serial).
        tneed = 1.0 if len(tw) <= 2 else 0.67

        def tier(it):
            # Order (K-5 "dinosaur fossils" once had 5 of the first 12 matching only through keywords or half the words):
            # named like the search, then saying every word in the title or description, then keyword/synonym
            # matches, then partial ones. Only the order changes; nothing is taken away.
            t, d = it.get("title", ""), it.get("desc", "")
            if match_strength(tw, t, syn=True) >= tneed:
                return 0
            if match_strength(tw, t, d) >= tneed:
                return 1
            if match_strength(tw, t, f'{d} {it.get("tags", "")}', syn=True) >= tneed:
                return 2
            return 3
        if kind == "images" and (school or band in ("k5", "6-8")):
            # On school addresses, within each tier, photos from nature and photo
            # collections come first and scanned papers last. Only the order changes; nothing is taken away.
            items.sort(key=lambda it: (tier(it), school_photo_rank(it)))
        else:
            items.sort(key=tier)
    if kind in ("images", "videos"):
        items = drop_same_titles(items)
    if school or band == "k5":
        # Stock photos tagged "horror" showed on a school address.
        items = [it for it in items if not media.ARCHIVE_MATURE.search(f'{it.get("title", "")} {it.get("desc", "")} {it.get("tags", "")}')]
    if kind == "images":
        items = media.drop_dead_hosts(items, UA)
    if kind == "images" and filters.get("lic") == "free":
        items = [it for it in items if media.free_to_use(it)]
    return items, sorted(failed)


def lists_html(cfg, band, school=False):
    files = list(cfg["blocklist_files"])
    for b in BANDS:
        if BANDS.index(b) >= BANDS.index(band):
            files += cfg.get("band_blocklist_files", {}).get(b, [])
    file_rows = "".join(f"<li><a href=\"/lists/file/{e(Path(f).name)}\">{e(f)}</a>: {len(read_domain_files([f])):,} sites</li>" for f in files)
    li = lambda xs: "".join(f"<li>{e(x)}</li>" for x in xs) or "<li class='muted'>None</li>"
    return f"""<article class="prose">
<h2>{"What this school blocks" if school else "What our safety filter blocks"}</h2>
<p>We publish every list so anyone can see what is filtered and ask for changes.{f" Shown for {e(BAND_LABELS[band])}." if school else ""}</p>
<h3>Block list files</h3><ul>{file_rows}</ul>
<h3>Sites added by hand</h3><ul>{li(cfg['blocked_domains'])}</ul>
<h3>Blocked search words</h3><ul>{li(cfg['blocked_keywords'])}</ul>
<h3>Always allowed</h3>
<p>A blocked word never blocks these phrases, so people can always find health, safety and history information:</p>
<ul>{li(cfg['protected_terms'])}</ul>
</article>"""
