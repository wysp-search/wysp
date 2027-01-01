#!/usr/bin/env python3
"""
Wysp: a private, ad-free, AI-free search engine for everyone, with
safety settings that schools can lock on.

- Pure Python standard library. No dependencies, no build step.
- Blends results from several indexes at once: the school's own curated
  index (ranked first), Wikipedia or Simple English Wikipedia, the Library of
  Congress, and licensed web indexes (Mojeek, Brave) or your own SearXNG.
  Duplicates are merged, and if one source fails the others still answer.
- The server fetches every result itself, so no search company ever sees a
  student's IP address.
- No request logs, no analytics, no third-party scripts, no tracking cookies.
  Only plain daily totals (homepage visits, searches per tab) are kept (counts.py).
- School safety: strict SafeSearch locked on the server (so it works on any
  network), age bands (K-5, 6-8, 9-12), block lists the school controls,
  protected health and identity topics, public lists, and a "this was
  wrongly blocked" button.

Run:  ADMIN_PASSWORD=change-me python3 server.py
Unit tests (no network, a few seconds):  python3 -m unittest discover -s tests -t .

This file is the web server itself (the request handler and main()). The rest lives in:
  core.py        settings, saved config, block lists, API keys, usage caps, shared helpers
  guard.py       bot checks, form tokens, search limits, the paid-search share
  ranking.py     scoring helpers: word matching, stemming, boosts, duplicates, site lists
  websources.py  the web sources and the "does this Wikipedia article fit" checks
  blend.py       blended_search(): ask the sources, merge, rank
  trees.py       the tree-planting counter
  pagekit.py     the page frame and small shared page pieces (date, logos, facts, tabs)
  toolcards.py   instant answers and tool cards (calculator, converters, time, translate...)
  weathercard.py the weather card (icons drawn here, hours, days, alerts, town photo)
  answerbox.py   the quoted answer box and how-to answers
  results.py     the results pages for every tab, places, Discover feeds, late answers
  jobs.py        background jobs: homepage example checks, link check, nightly tests
  sitepages.py   the homepage and information pages
  admin.py       the admin page and sign-in
Each file only imports from the ones listed above it.
"""
import base64
import concurrent.futures as cf
import datetime as dt
import hashlib
import hmac
import html
import json
import os
import random
import re
import shutil
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import answers
import counts
import howto
import intents
import media
import nutrition
import offline
import opensources as osrc
import places
import quick
import skills
import speed
import students
import today as todaypage
import translate
import wdfacts
from core import (
    ALL_SOURCES, BANDS, BAND_HOSTS, CONFIG_PATH, DEFAULT_CONFIG, DEFAULT_THEME, EMAIL_DOMAIN, HERE,
    KEY_NAMES, LOGO_MARKS, REPORTS_PATH, SITE_NAME, SOURCE_LABELS, STATIC, STRICT_HOSTS, THEMES,
    THEME_LABELS, UA, WYSP_VERSION, _pool, _quiet, _report_lock, blocked_domains_for, blocked_word, e,
    host_blocked, load_config, optional_key, save_config, save_key,
)
from guard import (
    BOT_UA, NOJS_FREE_PAID, PAID_NOTES, PAID_SOURCES, _req, held_back, paid_budget_half_spent,
    paid_used_today, take_paid_slot, token_input, token_ok, too_many_searches, visitor_id, needs_check,
)
from ranking import OFFICIAL_SITES, _site_in, business_words, match_strength, topic_words
from websources import SOURCES, name_only, panel_for, spelling_doubt, wiki_title_fits
from blend import SOURCE_ERRORS, WHEN_LABEL, blended_search, osw, paid_skip, parse_ops, suggest_for_index
from trees import tree_link
from pagekit import (
    COMMUNITY_FACTS_PATH, REPORT_REASONS, TAB_LABELS, TEACHER_HOSTS, WDFACTS_PATH, _read_list, _zone,
    fetch_word, gentle_event, indexable, load_facts, local_today, page, report_form, robots_txt, sitemap_xml,
    suggestions, tab_kinds, word_def_ok, zone_for_prefs,
)
from toolcards import instant_answer, side_extras, tool_form_query, translate_body, translate_result
from answerbox import how_answer, prefetch_quote, quoted_answer
from results import (
    ANSWER_REASONS, DISC_KINDS, EXTRA_LIMIT, LATE_FAST, _late_pool, business_card, discover_html,
    extra_cards, extra_tab_html, follow_quote, img_filters, late_answer_job, late_json, late_slot,
    lists_html, local_query, media_html, media_query, media_search, mix_rows, mix_start, places_panel, related_bits,
    related_html, report_answer_html, results_html, search_tools_html, tabs_html, warm_discover,
)
from jobs import auto_tests_loop, linkcheck_loop, tryask_refresh
from sitepages import (
    REGIONS, about_html, ad_free_html, art_html, bot_html, contact_html, default_html, facts_page_html,
    for_schools_html, home, no_ai_html, offline_html, prefs_cookie, privacy_html, report_result_html, sw_js,
    teacher_html, tips_html,
)
from admin import (
    ADMIN_COOKIE, admin_cookie, admin_html, admin_login_html, admin_token_ok, admin_try_failed,
    admin_try_ok, nocount_cookie, read_reports,
)
# searchtests.py runs inside this server (the admin button) and reaches these through it, so they are
# imported here although the handler doesn't use them: nutrition, SOURCE_LABELS, optional_key,
# wiki_title_fits, fetch_word, word_def_ok, how_answer, quoted_answer, extra_cards, follow_quote.


# --------------------------------------------------------------- handler ----

SEC_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; connect-src 'self'; style-src 'self'; img-src 'self'; media-src https://archive.org https://*.archive.org; font-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Permissions-Policy": "interest-cohort=(), browsing-topics=(), camera=(), microphone=(), geolocation=(self)",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cache-Control": "no-store",
}


class Handler(BaseHTTPRequestHandler):
    server_version = "Wysp"
    sys_version = ""

    def log_message(self, *args):  # privacy: never log requests
        pass

    def log_error(self, *args):
        pass

    def send(self, status, body, ctype="text/html; charset=utf-8", extra=None):
        data = body.encode() if isinstance(body, str) else body
        t0 = getattr(self, "_t0", 0)
        if t0 and status == 200 and self.command == "GET" and self.path.startswith("/search?"):
            # Whole results page, by tab: only the time is kept, never the search.
            tab = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("t", ["all"])[0]
            tab = tab if tab in ("images", "videos", "audio", "news", "books", "scholar", "teach") else "all"
            speed.record("Whole page: " + TAB_LABELS.get(tab, tab.title()), time.time() - t0)
            self._t0 = 0
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        headers = {**SEC_HEADERS, **(extra or {})}
        if not (getattr(_req, "index", False) and status == 200) and "X-Robots-Tag" not in headers \
                and not self.path.startswith(("/static/", "/favicon.ico", "/robots.txt", "/sitemap.xml")):
            headers["X-Robots-Tag"] = "noindex"      # only the listed info pages may appear in search engines
        if self.school():      # school addresses never ask for a student's location
            headers["Permissions-Policy"] = headers["Permissions-Policy"].replace("geolocation=(self)", "geolocation=()")
        for k, v in headers.items():
            self.send_header(k, v)
        if getattr(self, "_ok_cookie", False):
            self.send_header("Set-Cookie", "ok=1; Path=/; Max-Age=2592000; SameSite=Lax; Secure; HttpOnly")
            self._ok_cookie = False
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def host(self):
        return self.headers.get("Host", "").split(":")[0].lower()

    def client_ip(self):
        """Caddy passes the visitor's address in X-Forwarded-For; it is only hashed, never stored."""
        ip = self.client_address[0]
        if ip in ("127.0.0.1", "::1"):
            ip = (self.headers.get("X-Forwarded-For", "").split(",")[-1].strip() or ip)
        return ip

    def paid_allowed(self, qs, page_no, cfg):
        """Decide whether this search may use the paid sources. Returns (allowed, reason)."""
        ua = self.headers.get("User-Agent", "")
        if not ua or BOT_UA.search(ua):
            return False, "bot"
        if page_no > int(cfg.get("paid_max_page", DEFAULT_CONFIG["paid_max_page"])):
            return False, "deep_page"
        # A real browser either submitted our search box (it carries a fresh token)
        # or navigated here itself, such as from the address bar or a link.
        browser_nav = (self.headers.get("Sec-Fetch-Mode") == "navigate" and self.headers.get("Sec-Fetch-Dest") == "document"
                       and "text/html" in self.headers.get("Accept", ""))
        if not (token_ok(_req.vid, qs.get("k", [""])[0]) or browser_nav):
            return False, "no_form"
        if paid_skip(qs.get("q", [""])[0]):
            return False, "smart"
        if self.school_address():
            return True, ""            # schools have no per-visitor limit (a whole school can share one connection)
        # A browser that has never run
        # our page script (no js=1 or tz cookie, the same value for everyone) is most likely a script. It still gets
        # full results from the free sources every time, and its first few paid searches each day; after that, or
        # once half of today's Brave budget is used, Brave and Mojeek are kept for browsers that run scripts.
        if not re.search(r"(?:^|;\s*)(?:js=1|tz=)", self.headers.get("Cookie", "")) and \
                (paid_used_today(_req.vid) >= NOJS_FREE_PAID or paid_budget_half_spent(cfg)):
            return False, "nojs"
        if not take_paid_slot(_req.vid, cfg):
            return False, "limit"
        return True, ""

    def from_own_page(self):
        """True when this request follows a link on one of Wysp's own pages."""
        if self.headers.get("Sec-Fetch-Site"):
            return self.headers.get("Sec-Fetch-Site") == "same-origin"
        return (urllib.parse.urlsplit(self.headers.get("Referer", "")).hostname or "") == self.host()

    def visitor_zone(self, prefs):
        m = re.search(r"(?:^|;\s*)tz=([A-Za-z_]+(?:/[A-Za-z0-9_+-]+){0,2})", self.headers.get("Cookie", ""))
        return (_zone(m.group(1)) if m else None) or _zone(zone_for_prefs(prefs))

    def prefs(self):
        m = re.search(r"(?:^|;\s*)prefs=([a-z]+)-([a-z]+)(?:-([a-z]{2})(?:-([A-Za-z0-9%._~-]{0,200}))?)?", self.headers.get("Cookie", ""))
        if not m or m.group(1) not in THEMES or m.group(2) not in ("strict", "moderate", "off"):
            return {}
        region = (m.group(3) or "").upper()
        return {"theme": m.group(1), "safe": m.group(2), "region": region if region in REGIONS else "",
                "city": " ".join(urllib.parse.unquote(m.group(4) or "").split())[:60]}

    def strict_forced(self):
        return self.host() in STRICT_HOSTS or self.host() in BAND_HOSTS or self.headers.get("X-School-Strict") == "1"

    def school(self):
        """True on a school address (k5., ms., hs., strict.) or when a school's filter says so."""
        return self.strict_forced() or self.headers.get("X-School-Band") in BANDS

    def band(self, cfg, qs=None):
        """Band from the hostname or filter header, else the school default.
        A ?band= in the URL can only make it stricter, never looser."""
        band = BAND_HOSTS.get(self.host()) or (self.headers.get("X-School-Band") if self.headers.get("X-School-Band") in BANDS else None) \
            or (cfg["default_band"] if cfg["default_band"] in BANDS else "9-12")
        asked = (qs or {}).get("band", [""])[0]
        if asked in BANDS and BANDS.index(asked) < BANDS.index(band):
            band = asked
        return band

    def effective(self, cfg):
        cfg = dict(cfg)
        if self.strict_forced():
            cfg.update(safe_search_locked=True, school_filter=True)
        return cfg

    def is_admin(self):
        pw = os.environ.get("ADMIN_PASSWORD")
        if pw and admin_token_ok(self.headers.get("Cookie", ""), pw):
            return True
        auth = self.headers.get("Authorization", "")
        if not pw or not auth.startswith("Basic "):
            return False
        try:
            _, _, given = base64.b64decode(auth[6:]).decode().partition(":")
        except Exception:
            return False
        return hmac.compare_digest(hashlib.sha256(given.encode()).digest(), hashlib.sha256(pw.encode()).digest())

    def same_origin(self):
        """Refuse form posts from other sites.
        Our Referrer-Policy is no-referrer, which makes browsers send "Origin: null"
        on our own forms, so we trust the browser's Sec-Fetch-Site header first."""
        site = self.headers.get("Sec-Fetch-Site")
        if site:
            return site in ("same-origin", "none")
        origin = self.headers.get("Origin")
        if not origin or origin == "null":
            return True
        return urllib.parse.urlsplit(origin).netloc.lower() == (self.headers.get("Host") or "").lower()

    def school_address(self):
        """For the daily totals only: true just on the k5./ms./hs./strict. addresses.
        Admin settings (default band, safety filter, SafeSearch lock) never make a search count as a school one."""
        h = self.host()
        return bool(h) and (h in STRICT_HOSTS or h in BAND_HOSTS)

    def has_js(self):
        """True when this browser has run Wysp's scripts before (its tz or js cookie is set), so a slow
        answer box can fill in after the page shows. Nothing is stored about it."""
        return bool(re.search(r"(?:^|;\s*)(tz|js)=", self.headers.get("Cookie", "") or ""))

    def counted(self):
        """True when this visit may be added to the daily totals: a real browser page load,
        not a bot, a link preview or prefetch, a HEAD check, or a browser marked "Don't count me"."""
        ua = self.headers.get("User-Agent", "")
        if self.command != "GET" or not ua or BOT_UA.search(ua):
            return False
        if (self.headers.get("Sec-Purpose", "") + self.headers.get("Purpose", "") + self.headers.get("X-Moz", "")).lower().find("prefetch") >= 0:
            return False
        if self.headers.get("Sec-Fetch-Dest", "document") != "document":
            return False
        return not re.search(r"(?:^|;\s*)" + counts.NOCOUNT_COOKIE + r"=1(?:;|$)", self.headers.get("Cookie", ""))

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        self._t0 = time.time()
        _req.vid = visitor_id(self.client_ip())
        _req.prefs, _req.path = self.prefs(), self.path
        _req.ip = self.client_ip()          # used only to guess a town for this page; never written down
        _req.band, _req.cite, _req.archive, _req.school = "", True, True, False
        _req.when, _req.tools_note, _req.related_h, _req.ifl = "", "", "", {}
        _req.otd, _req.fact_n = 0, 0
        _req.tz = self.visitor_zone(_req.prefs)
        u = urllib.parse.urlsplit(self.path)
        qs = urllib.parse.parse_qs(u.query)
        prefs = self.prefs()
        cfg = self.effective(load_config())
        band = self.band(cfg, qs)
        _req.band, _req.cite, _req.archive = band, cfg.get("cite", True), cfg.get("archive", True)
        path = u.path
        _req.index, _req.index_path = indexable(self.host(), path, u.query), path
        school = self.school()
        _req.school = school
        pg = lambda title, body, q="", tab="": page(title, body, prefs, q, school, cfg, tab)

        if path == "/":
            try:
                fact_n = int(qs["fact"][0]) if "fact" in qs else None
            except ValueError:
                fact_n = None
            if fact_n is None:
                fact_n = random.randrange(max(1, len(load_facts())))
                if "otd" not in qs and self.counted():
                    counts.add("home")
            try:
                _req.otd = max(0, min(50, int(qs.get("otd", ["0"])[0])))
            except ValueError:
                _req.otd = 0
            _req.fact_n = fact_n
            _req.path = f"/?fact={fact_n}" + (f"&otd={_req.otd}" if _req.otd else "")   # the SafeSearch switch comes back to the same cards
            return self.send(200, home(cfg, prefs, band, school, fact_n))
        if path == "/discover-part":
            kind = qs.get("t", [""])[0]
            if kind not in DISC_KINDS or kind not in tab_kinds(cfg, band):
                return self.send(404, "", "text/plain")
            safe = "strict" if cfg["safe_search_locked"] else prefs.get("safe", "strict")
            filt = cfg["school_filter"] and safe != "off"
            return self.send(200, discover_html(kind, cfg, band, school, filt, safe, part=True))
        if path == "/translate-part":
            w = " ".join((qs.get("w", [""])[0]).split())[:80]
            key = qs.get("l", ["es"])[0]
            if key not in translate.BY_KEY or not osw(cfg, "translate"):
                return self.send(404, "", "text/plain")
            safe = "strict" if cfg["safe_search_locked"] else prefs.get("safe", "strict")
            filt = bool(cfg["school_filter"] and safe != "off") or school
            if w and not self.school_address() and too_many_searches(_req.vid):
                return self.send(429, '<p class="muted">Too many lookups in a minute. Please wait a moment.</p>', extra={"Retry-After": "60"})
            if w and filt and blocked_word(w, cfg["blocked_keywords"], cfg["protected_terms"]):
                return self.send(200, f'<p class="notice">{"Your school has blocked this word." if school else "This word is blocked by our safety filter."}</p>')
            res = translate_result(w.lower(), key, cfg, filt) if w else None
            return self.send(200, translate_body(res, w.lower(), key), extra={"Cache-Control": "private, max-age=600"})
        if path == "/tips":
            return self.send(200, pg("Things Wysp can do", tips_html(school)))
        if path == "/default":
            return self.send(200, pg("Make Wysp your default search", default_html(self.host() or "askwysp.org")))
        if path == "/about":
            return self.send(200, pg("About", about_html(cfg, school)))
        if path == "/ad-free-search" and not school:
            return self.send(200, pg("Ad-free search engine", ad_free_html()))
        if path == "/no-ai-search" and not school:
            return self.send(200, pg("Search without AI answers", no_ai_html()))
        if path == "/for-schools":
            return self.send(200, pg("For schools", for_schools_html()))
        if path == "/teachers":
            return self.send(200, pg(f"Teacher resources - {SITE_NAME}", teacher_html("", [])))
        if path == "/today":
            # Today on Wysp (today.py): four public domain picks, the same for everyone that day.
            return self.send(200, pg(f"Today on {SITE_NAME}", todaypage.today_html(local_today(), band, school)))
        m = re.fullmatch(r"/today/book/(\d{1,6})\.json", path)
        if m:
            body = todaypage.book_json(m.group(1))
            if not body:
                return self.send(404, '{"error":"not ready"}', "application/json; charset=utf-8")
            return self.send(200, body, "application/json; charset=utf-8", extra={"Cache-Control": "public, max-age=86400", "X-Robots-Tag": "noindex"})
        if path == "/students":
            return self.send(200, pg(f"Study help - {SITE_NAME}", students.students_html(band, school, qs)))
        if path == "/skills":
            # Skills & Trades (skills.py): free, openly licensed trade textbooks and manuals.
            return self.send(200, pg(f"Skills & Trades - {SITE_NAME}", skills.skills_html()))
        m = re.fullmatch(r"/skills/file/([a-z0-9-]{1,40})\.pdf", path)
        if m:
            # The publisher's own PDF, unchanged, from the copy the server downloaded once. Streamed, never held in memory.
            got = skills.file_for(m.group(1))
            if not got:
                return self.send(404, "Not ready yet. Read it online from the Skills & Trades page.", "text/plain; charset=utf-8")
            fpath, fname = got
            try:
                size = fpath.stat().st_size
                fh = open(fpath, "rb")
            except OSError:
                return self.send(404, "Not ready yet.", "text/plain; charset=utf-8")
            with fh:
                self.send_response(200)
                hdrs = {**SEC_HEADERS, "Content-Type": "application/pdf", "Content-Length": str(size),
                        "Content-Security-Policy": "frame-ancestors 'none'", "Cache-Control": "public, max-age=604800",
                        "Content-Disposition": f'inline; filename="{fname}"', "X-Robots-Tag": "noindex"}
                for k, v in hdrs.items():
                    self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    try:
                        shutil.copyfileobj(fh, self.wfile, 1 << 16)
                    except (BrokenPipeError, ConnectionResetError):
                        pass
            return
        if path == "/students/practice":
            kind = qs.get("k", [""])[0]
            code = students.BAND_CODE.get(band, "") if school else ""
            if kind not in students.KINDS or not students.visible(students.KINDS[kind][2], code):
                return self.send(302, "", extra={"Location": "/students"})
            try:
                seed = max(0, min(10 ** 12, int(qs.get("s", [""])[0])))
            except ValueError:
                return self.send(302, "", extra={"Location": students.practice_href(kind)})
            form = {k: v[0][:40] for k, v in qs.items() if re.fullmatch(r"[ab]|c\d|show", k)}
            return self.send(200, pg(f"Practice: {students.KINDS[kind][0]} - {SITE_NAME}",
                                     students.practice_html(kind, seed, form, band, school)), extra={"X-Robots-Tag": "noindex, nofollow"})
        if path == "/art":
            return self.send(200, pg("Student art", art_html()))
        if path == "/sw.js":
            return self.send(200, sw_js(cfg), "text/javascript; charset=utf-8", extra={"Cache-Control": "no-cache"})
        if path == "/offline":
            return self.send(200, pg(f"Offline corner - {SITE_NAME}", offline_html(cfg, qs)))
        if path == "/offline/books.json":
            v, body = offline.shelf_json()
            return self.send(200, body, "application/json; charset=utf-8", extra={"Cache-Control": "public, max-age=3600"})
        if path == "/suggest":
            return self.send(200, json.dumps(suggestions(qs.get("q", [""])[0], cfg, school, band, prefs)), "application/json; charset=utf-8",
                             extra={"Cache-Control": "private, max-age=300"})
        if path == "/facts":
            return self.send(200, pg("Send a fact", facts_page_html()))
        if path == "/contact":
            return self.send(200, pg("Contact", contact_html()))
        if path == "/bot":
            return self.send(200, pg("WyspBot", bot_html()))
        m = re.fullmatch(r"/tile/(\d{1,2})/(\d{1,6})/(\d{1,6})\.png", path)
        if m:
            try:
                data = places.get_tile(int(m.group(1)), int(m.group(2)), int(m.group(3)), UA)
            except Exception:
                data = None
            if not data:
                return self.send(404, "Not found", "text/plain")
            return self.send(200, data, "image/png", {"Cache-Control": "public, max-age=604800"})
        if path == "/favicon.ico":      # the address browsers and search engines try by themselves
            name = "favicon.svg" if school else "favicon.ico"
            return self.send(200, (STATIC / name).read_bytes(), "image/svg+xml" if school else "image/x-icon",
                             {"Cache-Control": "public, max-age=86400"})
        if path == "/robots.txt":
            return self.send(200, robots_txt(), "text/plain")
        if path == "/sitemap.xml":
            return self.send(200, sitemap_xml(), "application/xml; charset=utf-8", extra={"Cache-Control": "public, max-age=86400"})
        if path == "/healthz":
            return self.send(200, f"ok {WYSP_VERSION}", "text/plain")
        if path == "/.well-known/school-search.json":
            # For filter vendors: proves this host enforces strict mode.
            info = {"name": SITE_NAME, "spec": "https://askwysp.org/integration-spec", "version": 1,
                    "strict": cfg["safe_search_locked"] and cfg["school_filter"], "band": band,
                    "ai_answers": False, "ads": False, "request_logs": False,
                    "strict_hosts": sorted(STRICT_HOSTS | set(BAND_HOSTS)), "strict_header": "X-School-Strict: 1"}
            return self.send(200, json.dumps(info, indent=2), "application/json")
        if path.startswith("/static/"):
            f = (STATIC / path[len("/static/"):]).resolve()
            if STATIC.resolve() in f.parents and f.is_file():
                ctype = {".css": "text/css", ".js": "text/javascript", ".svg": "image/svg+xml", ".png": "image/png", ".ico": "image/x-icon", ".jpg": "image/jpeg", ".webp": "image/webp", ".woff2": "font/woff2"}.get(f.suffix, "application/octet-stream")
                return self.send(200, f.read_bytes(), ctype, {"Cache-Control": "public, max-age=86400"})
            return self.send(404, "Not found", "text/plain")
        if path.startswith("/lists/file/"):
            name = path.rsplit("/", 1)[-1]
            f = (HERE / "blocklists" / name).resolve()
            if (HERE / "blocklists").resolve() in f.parents and f.is_file():
                return self.send(200, f.read_bytes(), "text/plain; charset=utf-8")
            return self.send(404, "Not found", "text/plain")
        if path == "/lists":
            return self.send(200, pg("Block lists", lists_html(cfg, band, school)))
        if path == "/opensearch.xml":
            host = e(self.headers.get("Host", "localhost"))
            xml = f"""<?xml version="1.0"?><OpenSearchDescription xmlns="http://a9.com/-/spec/opensearch/1.1/">
<ShortName>{e(SITE_NAME)}</ShortName><InputEncoding>UTF-8</InputEncoding>
<Url type="text/html" method="get" template="https://{host}/search?q={{searchTerms}}"/></OpenSearchDescription>"""
            return self.send(200, xml, "application/opensearchdescription+xml")
        if path == "/privacy":
            return self.send(200, pg("Privacy", privacy_html(cfg)))
        if path == "/report-result":
            u = qs.get("u", [""])[0][:500]
            if not u.startswith(("http://", "https://")):
                return self.send(400, pg("Report", '<p class="notice">That link can\'t be reported.</p>'))
            return self.send(200, pg("Report a bad result", report_result_html(qs.get("q", [""])[0][:300], u)))
        if path == "/report-answer":
            u = qs.get("u", [""])[0][:400]
            return self.send(200, pg("Report a wrong answer", report_answer_html(qs.get("q", [""])[0][:200], qs.get("s", [""])[0][:160],
                                                                               u if u.startswith(("http://", "https://")) else "")))
        if path == "/reported":
            return self.send(200, pg("Thanks", '<p class="notice">Thanks. We\'ll look at it and fix the list if it\'s wrong.</p>'))
        if path == "/settings":
            theme = prefs.get("theme", DEFAULT_THEME)
            opts = "".join(f'<label><input type="radio" name="theme" value="{t}"{" checked" if t == theme else ""}> {THEME_LABELS[t]}</label>' for t in THEMES)
            if cfg["safe_search_locked"]:
                safe_ui = f'<fieldset><legend>SafeSearch</legend><p class="muted">Strict. Locked on{" by your school" if school else ""}.</p></fieldset>'
            else:
                cur = prefs.get("safe", "strict")
                safe_ui = '<fieldset><legend>SafeSearch</legend>' + "".join(
                    f'<label><input type="radio" name="safe" value="{v}"{" checked" if v == cur else ""}> {v.title()}</label>' for v in ("strict", "moderate", "off")) + '<p class="muted">Moderate hides explicit pictures and videos. Off shows everything, with no filtering, on the All, Images and Videos tabs.</p></fieldset>'
            reg_opts = "".join(f'<option value="{k}"{" selected" if k == prefs.get("region", "") else ""}>{e(v)}</option>' for k, v in REGIONS.items())
            region_ui = f"""<fieldset><legend>Your area</legend>
<label>Country <select name="region">{reg_opts}</select></label>
<label>ZIP code, town or city (optional) <input name="city" value="{e(prefs.get('city', ''))}" maxlength="60" placeholder="For example: 17057 or Middletown, PA" autocomplete="off"></label>
<p class="muted">Your country helps web results favor sites from there. Your ZIP code or town is used only for searches such as "pizza near me" or "weather". US ZIP codes are looked up on our own server. Both are kept only in your browser's cookie, never on our server.</p></fieldset>"""
            body = f"""<article class="prose"><h2>Settings</h2><form method="post" action="/settings">
<fieldset><legend>Colors</legend>{opts}</fieldset>{safe_ui}{region_ui}
<p class="muted">Saving stores one small cookie with only these choices. Leave the defaults and no cookie is set.</p>
<button>Save</button></form></article>"""
            return self.send(200, pg("Settings", body))
        if path == "/admin":
            if not self.is_admin():
                # A plain password form: some browsers stopped showing their own login box for this page.
                return self.send(401, pg("Admin sign-in", admin_login_html(qs.get("e", [""])[0] == "1")))
            nc = counts.NOCOUNT_COOKIE + "=1" in self.headers.get("Cookie", "")
            return self.send(200, pg("Admin", admin_html(load_config(), nocount=nc)),
                             extra={"Set-Cookie": nocount_cookie(True)} if nc else None)
        if path == "/img":
            u, sig = qs.get("u", [""])[0], qs.get("s", [""])[0]
            if not media.check_sig(u, sig):
                return self.send(403, "Forbidden", "text/plain")
            try:
                data, ctype = media.get_image(u, UA)
            except Exception:
                data = None
            if not data:
                fb = qs.get("fb", [""])[0]
                if fb in ("book", "news"):
                    return self.send(200, media.placeholder_svg(fb, u), "image/svg+xml", {"Cache-Control": "private, max-age=3600"})
                return self.send(404, "Not found", "text/plain")
            return self.send(200, data, ctype, {"Cache-Control": "private, max-age=86400"})
        if path == "/icon":
            d, sig = qs.get("d", [""])[0], qs.get("s", [""])[0]
            if not media.check_sig("icon:" + d, sig):
                return self.send(403, "Forbidden", "text/plain")
            data, ctype = media.get_icon(d, UA)
            return self.send(200, data, ctype, {"Cache-Control": "private, max-age=604800"})
        if path == "/late":
            # The answer box for a results page that showed before it was ready (static/late.js).
            body = json.dumps(late_json(qs.get("k", [""])[0][:40]))
            return self.send(200, body, "application/json", {"Cache-Control": "no-store"})
        if path == "/search":
            q = " ".join((qs.get("q", [""])[0]).split())[:300]
            q = tool_form_query(qs) or q
            if not q:
                kind = qs.get("t", ["all"])[0]
                if kind == "teach" and kind in tab_kinds(cfg, band):
                    return self.send(200, pg(f"Teacher resources - {SITE_NAME}", tabs_html("", "teach", cfg) + teacher_html("", [])))
                if kind in DISC_KINDS and kind in tab_kinds(cfg, band):
                    safe = "strict" if cfg["safe_search_locked"] else prefs.get("safe", "strict")
                    filt = cfg["school_filter"] and safe != "off"
                    return self.send(200, pg(f"Discover - {kind.title()} - {SITE_NAME}", discover_html(kind, cfg, band, school, filt, safe), "", kind))
                return self.send(302, "", extra={"Location": "/"})
            try:
                page_no = max(1, min(10, int(qs.get("p", ["1"])[0])))
            except ValueError:
                page_no = 1
            title = f"{q} - {SITE_NAME}"
            safe = "strict" if cfg["safe_search_locked"] else prefs.get("safe", "strict")
            filt = cfg["school_filter"] and safe != "off"
            if not self.school_address():
                form_ok = token_ok(_req.vid, qs.get("k", [""])[0])
                if needs_check(self.headers.get("Cookie", ""), form_ok, self.from_own_page()):
                    held_back["check"] = held_back.get("check", 0) + 1
                    return self.send(429, pg("One quick step", check_html(qs), q), extra={"Retry-After": "60", "Cache-Control": "no-store"})
                if form_ok and qs.get("ok", [""])[0] == "1":      # pressed the button: don't ask this browser again
                    self._ok_cookie = True
            if not self.school_address() and too_many_searches(_req.vid):    # a whole class shares one connection
                held_back["too_fast"] = held_back.get("too_fast", 0) + 1
                return self.send(429, pg("Slow down", '<p class="notice">Too many searches in a minute. Please wait a moment and try again.</p>', q),
                                 extra={"Retry-After": "60"})
            if filt and blocked_word(q, cfg["blocked_keywords"], cfg["protected_terms"]):
                body = f'<p class="notice">{"Your school has blocked this search." if school else "This search is blocked by our safety filter."}</p>' + report_form(q, "search", school)
                return self.send(200, pg(title, body, q))
            trk = quick.tracking(q)
            if trk:
                if self.counted():
                    counts.add("search", "all", self.school_address())
                # A tracking number is never sent to any search source; it only becomes a link to the carrier.
                carrier, num, url = trk
                body = (f'<div class="serp"><div class="serp-main"><aside class="answer conv track"><p class="a-q">{e(carrier)} tracking number</p>'
                        f'<p class="a-big track-num">{e(num)}</p><p><a class="btn-lite" href="{e(url)}" rel="noopener noreferrer">Track it on {e(carrier)}.com ↗</a></p>'
                        f'<p class="muted small">Wysp didn\'t send this number to any search engine. It only goes to {e(carrier)} if you click the link. '
                        f'Wrong carrier? Try <a href="https://www.ups.com/track?tracknum={e(num)}" rel="noopener noreferrer">UPS</a>, '
                        f'<a href="https://www.fedex.com/fedextrack/?trknbr={e(num)}" rel="noopener noreferrer">FedEx</a> or '
                        f'<a href="https://tools.usps.com/go/TrackConfirmAction?tLabels={e(num)}" rel="noopener noreferrer">USPS</a>.</p></aside></div></div>')
                return self.send(200, pg(f"Tracking number - {SITE_NAME}", tabs_html(q, "all", cfg) + body, q))
            kind = qs.get("t", ["all"])[0]
            if page_no == 1 and self.counted():
                counts.add("search", kind, self.school_address())
            paid, why = self.paid_allowed(qs, page_no, cfg)
            if not paid:
                held_back[why] += 1
            limited = PAID_NOTES.get(why, "") if not paid and any(s in cfg["sources"] for s in PAID_SOURCES) else ""
            if kind in ("news", "books", "scholar") and cfg.get(kind, True) and not (kind == "news" and band == "k5"):
                return self.send(200, pg(f"{q} - {kind.title()} - {SITE_NAME}", extra_tab_html(q, kind, cfg, page_no, school, filt, safe), q, kind))
            if kind == "teach" and kind in tab_kinds(cfg, band):
                results, failed, used = blended_search(q, page_no, cfg, safe, band, paid, prefs.get("region", ""))
                picks = [r for r in results if _site_in(re.sub(r"^www\.", "", urllib.parse.urlsplit(r["url"]).hostname or ""), TEACHER_HOSTS)]
                if filt:
                    blocked = blocked_domains_for(cfg, band)
                    picks = [r for r in picks if not host_blocked(r["url"], blocked)
                             and not blocked_word(r["title"] + " " + r["snippet"], cfg["blocked_keywords"], cfg["protected_terms"])]
                return self.send(200, pg(f"{q} - Teachers - {SITE_NAME}", tabs_html(q, "teach", cfg) + teacher_html(q, picks[:10]), q, "teach"))
            if kind in ("images", "videos", "audio") and cfg.get(kind, True):
                ifl = img_filters(qs) if kind == "images" else {}
                _req.ifl = ifl
                items, failed = media_search(q, kind, page_no, cfg, band, school, paid, safe, ifl)
                kept = items
                if filt:
                    blocked = blocked_domains_for(cfg, band)
                    kept = [it for it in items if not host_blocked(it["page"], blocked)
                            and not blocked_word(it["title"] + " " + it.get("desc", ""), cfg["blocked_keywords"], cfg["protected_terms"])]
                body = limited + media_html(q, kind, kept, cfg, page_no, failed, len(items) - len(kept), school, safe)
                return self.send(200, pg(f"{q} - {kind.title()} - {SITE_NAME}", body, q, kind))
            _req.q = q
            if page_no == 1 and cfg.get("instant_answers", True):
                prefetch_quote(q, band)
            when = qs.get("d", [""])[0] if qs.get("d", [""])[0] in WHEN_LABEL else ""
            _req.when = when
            _req.mix = {}
            mix_f = mix_start(q, cfg, band, school, safe) if page_no == 1 and not when and cfg.get("mix_all", True) else {}
            results, failed, used = blended_search(local_query(q, prefs, school), page_no, cfg, safe, band, paid, prefs.get("region", ""), when)
            if not used and getattr(_req, "tools_note", ""):
                body = tabs_html(q, "all", cfg) + f'<div class="serp"><div class="serp-main">{search_tools_html(q, when)}<p class="notice">{e(_req.tools_note)}</p></div></div>'
                return self.send(200, pg(title, body, q))
            if not used:
                body = f'<p class="notice">No search source answered. Please try again in a moment. If this keeps happening, email hello@{EMAIL_DOMAIN}.</p>'
                return self.send(502, pg(title, body, q))
            kept = results
            if filt:
                blocked = blocked_domains_for(cfg, band)
                kept = [r for r in results if not host_blocked(r["url"], blocked)
                        and not blocked_word(r["title"] + " " + r["snippet"], cfg["blocked_keywords"], cfg["protected_terms"])]
            removed = len(results) - len(kept)
            kept = kept[: int(cfg["results_per_page"]) + 3]  # a page shows up to 10 web results plus school picks
            if safe != "off":
                suggest_for_index(kept, cfg)
            wiki = None
            if page_no == 1 and cfg.get("wiki_panel", True) and not answers.convert(q):   # "Big Gulp" on ounces-in-a-cup
                top = next((r for r in kept[:6] if "wikipedia" in r["sources"] and "/wiki/" in r["url"] and not r.get("weak")
                            and not name_only(q, r["title"])
                            and (not howto.is_howto(q) or match_strength(topic_words(howto.topic(q)), r["title"]) >= 1)), None)
                if top:
                    wiki = panel_for(q, urllib.parse.unquote(top["url"].split("/wiki/", 1)[1]), band, cfg, filt)
            rel_f = None
            if page_no == 1 and cfg.get("related", True) and not parse_ops(q)["any"] and not quick.tool_query(q) and not business_words(q):
                rel_f = _pool.submit(related_bits, q, (wiki or {}).get("title", ""), band, cfg, filt)
            places_h = places_panel(q, prefs, qs, school) if page_no == 1 else ""
            if page_no == 1 and not places_h and business_words(q):
                places_h = business_card(q, prefs, school)       # OpenStreetMap card when it knows the place
            answer_h = instant_answer(q, prefs, qs, school, cfg, filt) if page_no == 1 and cfg.get("instant_answers", True) and not places_h else ""
            if not answer_h and page_no == 1 and cfg.get("instant_answers", True) and not places_h:
                # The quoted answer and how-to steps read whole articles and pages, so they get a firm time limit.
                # With JavaScript the results show at once and the box fills in when it's ready (/late);
                # without it the page waits a little longer, and a box that still isn't ready is left out.
                js = self.has_js()
                fut = _late_pool.submit(late_answer_job, dict(vars(_req)), q, kept, band, cfg, filt, school, wiki)
                try:
                    answer_h, wiki = fut.result(timeout=LATE_FAST if js else EXTRA_LIMIT)
                except cf.TimeoutError:
                    speed.over_limit("Answer box")
                    answer_h = late_slot(fut, wiki) if js else ""
            if page_no == 1 and 2 <= len(q) <= 80 and not re.search(r"\d{3,}", q):
                sug = _quiet(answers.wiki_suggest, q, "simple" if band == "k5" else "en", UA) or ""
                if sug and not spelling_doubt(q, sug, kept):
                    sug = ""
                if sug and sug.lower() != q.lower().strip() and not (filt and blocked_word(sug, cfg["blocked_keywords"], cfg["protected_terms"])):
                    answer_h = (f'<p class="didyou">Did you mean <a href="/search?{e(urllib.parse.urlencode({"q": sug}))}">{e(sug)}</a>?</p>'
                                + answer_h)
            if page_no == 1 and not places_h:
                places_h = side_extras(q, wiki, cfg, school, band, filt)
            if page_no == 1 and not when:
                # Someone heading to a site ("youtube", "gmail login") gets a clear "Go to" link on top.
                # Wikidata is only asked when the official-site source already found a site for these words.
                gb = _quiet(intents.go_box, q, OFFICIAL_SITES, UA, e, any("official" in r["sources"] for r in kept)) or ""
                if gb and filt and host_blocked(html.unescape(re.search(r'href="([^"]+)"', gb).group(1)), blocked_domains_for(cfg, band)):
                    gb = ""
                answer_h = gb + answer_h
            if rel_f:
                try:
                    rel, paa = rel_f.result(timeout=1.5)
                    _req.related_h = related_html(rel, [p for p in paa if ('data-keep="1"' in answer_h or e(p["url"]) not in answer_h) and e(p["question"]) not in answer_h])
                except Exception:
                    _req.related_h = ""
            if mix_f and not places_h:
                try:
                    _req.mix = mix_rows(q, mix_f, cfg, band, filt, len(kept))
                except Exception as ex:
                    print(f"mix rows failed ({type(ex).__name__} {ex})", file=sys.stderr, flush=True)
            body = limited + results_html(q, kept, removed, cfg, page_no, used, failed, safe, band, school, wiki, places_h, answer_h)
            return self.send(200, pg(title, body, q))
        return self.send(404, pg("Not found", "<p>Page not found.</p>"))

    def do_POST(self):
        _req.index = False
        length = min(int(self.headers.get("Content-Length", 0) or 0), 200_000)
        form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        get = lambda k: form.get(k, [""])[0]
        path = urllib.parse.urlsplit(self.path).path
        if not self.same_origin():
            return self.send(403, "Cross-site request refused", "text/plain")
        if path == "/admin/login":
            pw = os.environ.get("ADMIN_PASSWORD") or ""
            ip = self.client_ip()
            if not admin_try_ok(ip):
                return self.send(429, page("Admin sign-in", '<article class="prose"><h2>Too many tries</h2><p>Wait 15 minutes, then try again.</p></article>', {}, cfg=load_config()))
            given = get("password")
            if pw and hmac.compare_digest(hashlib.sha256(given.encode()).digest(), hashlib.sha256(pw.encode()).digest()):
                return self.send(303, "", extra={"Location": "/admin", "Set-Cookie": admin_cookie(pw)})
            admin_try_failed(ip)
            return self.send(303, "", extra={"Location": "/admin?e=1"})
        if path == "/admin/logout":
            return self.send(303, "", extra={"Location": "/", "Set-Cookie": f"{ADMIN_COOKIE}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Strict"})
        if path == "/settings":
            old = self.prefs()
            theme = get("theme") if get("theme") in THEMES else DEFAULT_THEME
            safe_p = get("safe") if get("safe") in ("moderate", "off") else ("strict" if "safe" in form else old.get("safe", "strict"))
            region = get("region") if get("region") in REGIONS else ""
            city = re.sub(r"[^\w .,'\-]", "", get("city"))[:60]
            cookie = prefs_cookie(theme, safe_p, region, city)
            return self.send(303, "", extra={"Location": "/settings", "Set-Cookie": cookie})
        if path == "/city":
            # The town from the home page weather. Kept in the visitor's own cookie, like Settings.
            old = self.prefs()
            city = re.sub(r"[^\w .,'\-]", "", get("city"))[:60]
            cookie = prefs_cookie(old.get("theme", DEFAULT_THEME), old.get("safe", "strict"), old.get("region", ""), city)
            return self.send(303, "", extra={"Location": "/", "Set-Cookie": cookie})
        if path == "/safe":
            # The SafeSearch switch. Keeps the color choice and changes only SafeSearch.
            old = self.prefs()
            safe_p = get("safe") if get("safe") in ("moderate", "off") else "strict"
            cookie = prefs_cookie(old.get("theme", DEFAULT_THEME), safe_p, old.get("region", ""), old.get("city", ""))
            back = get("back")
            if not re.fullmatch(r"/(?!/)[^\s\\]{0,1500}", back or ""):
                back = "/"
            return self.send(303, "", extra={"Location": back, "Set-Cookie": cookie})
        if path == "/report":
            # Saves only the words, the day and the note. No IP, cookie or browser details.
            rec = {"date": dt.date.today().isoformat(), "q": get("q")[:300],
                   "kind": get("kind") if get("kind") in ("search", "results", "result", "answer") else "search", "note": get("note")[:300]}
            if rec["kind"] == "answer":
                u = get("u")[:400]
                rec.update(url=u if u.startswith(("http://", "https://")) else "", shown=get("s")[:160],
                           reason=get("reason") if get("reason") in ANSWER_REASONS else "other")
            if rec["kind"] == "result":
                u = get("u")[:500]
                rec.update(url=u if u.startswith(("http://", "https://")) else "",
                           reason=get("reason") if get("reason") in REPORT_REASONS else "other")
            cutoff = (dt.date.today() - dt.timedelta(days=30)).isoformat()
            with _report_lock:
                keep = [r for r in read_reports(5000)[::-1] if r.get("date", "") >= cutoff][-4999:]
                REPORTS_PATH.write_text("".join(json.dumps(r) + "\n" for r in keep + [rec]))
            return self.send(303, "", extra={"Location": "/reported"})
        if path == "/admin/facts":
            if not self.is_admin():
                return self.send(303, "", extra={"Location": "/admin"})
            with _report_lock:
                facts = _read_list(COMMUNITY_FACTS_PATH)
                if get("remove").isdigit() and int(get("remove")) < len(facts):
                    facts.pop(int(get("remove")))
                else:
                    url = get("url").strip()
                    fact = " ".join(get("fact").split())[:300]
                    if fact and get("source").strip() and url.startswith("https://"):
                        facts.append({"fact": fact, "topic": " ".join(get("topic").split())[:60], "source": get("source").strip()[:60],
                                      "url": url[:400], "by": " ".join(get("by").split())[:80], "added": dt.date.today().isoformat()})
                COMMUNITY_FACTS_PATH.parent.mkdir(parents=True, exist_ok=True)
                COMMUNITY_FACTS_PATH.write_text(json.dumps(facts, indent=1))
            return self.send(303, "", extra={"Location": "/admin#facts"})
        if path == "/admin/tests/custom":
            if not self.is_admin():
                return self.send(303, "", extra={"Location": "/admin"})
            import searchtests
            if get("remove"):
                searchtests.remove_custom(get("remove"))
            else:
                searchtests.add_custom(get("q"), get("answer"), get("site"), get("avoid"), get("tab"))
            return self.send(303, "", extra={"Location": "/admin#mytests"})
        if path == "/admin/nocount":
            if not self.is_admin():
                return self.send(303, "", extra={"Location": "/admin"})
            return self.send(303, "", extra={"Location": "/admin#visitors", "Set-Cookie": nocount_cookie(get("on") == "1")})
        if path == "/admin/tests":
            if not self.is_admin():
                return self.send(303, "", extra={"Location": "/admin"})
            import searchtests
            if not searchtests.running()[0]:
                threading.Thread(target=searchtests.run, kwargs={"full": get("mode") in ("all", "all_mojeek"), "mode": get("mode") if get("mode") in ("failed", "all_mojeek") else "",
                                                                 "log": lambda m: None}, daemon=True).start()
                time.sleep(0.3)
            return self.send(303, "", extra={"Location": "/admin#tests"})
        if path == "/admin":
            if not self.is_admin():
                return self.send(303, "", extra={"Location": "/admin"})
            cfg = load_config()
            lines = lambda k: [x.strip() for x in get(k).splitlines() if x.strip()][:5000]
            low = lambda k: [x.lower() for x in lines(k)]
            tree_url = get("tree_page_url").strip()
            tree_ok = not tree_url or bool(tree_link({"tree_page_url": tree_url}))
            cfg.update(
                safe_search_locked="safe_search_locked" in form,
                school_filter="school_filter" in form,
                sources=[s for s in ALL_SOURCES if f"src_{s}" in form] or cfg["sources"],
                default_band=get("default_band") if get("default_band") in BANDS else cfg["default_band"],
                blocked_domains=[re.sub(r"^https?://", "", d).split("/")[0] for d in low("blocked_domains")],
                blocked_keywords=low("blocked_keywords"),
                protected_terms=low("protected_terms"),
                trusted_sites=[re.sub(r"^https?://(www\.)?", "", d).split("/")[0] for d in low("trusted_sites")],
                demoted_sites=[re.sub(r"^https?://(www\.)?", "", d).split("/")[0] for d in low("demoted_sites")],
                school_index_extra=lines("school_index_extra"),
                notice=get("notice")[:200],
                show_facts="show_facts" in form,
                images="images" in form, videos="videos" in form, audio="audio" in form, wiki_panel="wiki_panel" in form,
                grow_index="grow_index" in form,
                suggest="suggest" in form, related="related" in form, offline="offline" in form, mix_all="mix_all" in form, brave_tabs=[k for k in ("all", "videos", "images") if f"brave_{k}" in form],
                digitalnz="digitalnz" in form, rijksmuseum="rijksmuseum" in form,
                open_sources={k: f"os_{k}" in form for k in osrc.SWITCHES},
                logo_mark=get("logo_mark") if get("logo_mark") in LOGO_MARKS else cfg.get("logo_mark", "wisp"),
                tree_page_url=tree_url if tree_ok else cfg.get("tree_page_url", ""),
                crawl_hours=max(1.0, min(6.0, float(get("crawl_hours")))) if re.fullmatch(r"\d+(\.\d+)?", get("crawl_hours").strip()) else cfg.get("crawl_hours", 5.0),
                cc_pages=max(0, min(20000, int(get("cc_pages")))) if get("cc_pages").strip().isdigit() else cfg.get("cc_pages", 4000),
                daily_caps={**DEFAULT_CONFIG["daily_caps"], **(cfg.get("daily_caps") or {}),
                            **{src: min(100000, int(get(f"cap_{src}_d"))) for src in ("brave", "mojeek", "youtube") if get(f"cap_{src}_d").strip().isdigit()}},
                monthly_caps={**DEFAULT_CONFIG["monthly_caps"], **(cfg.get("monthly_caps") or {}),
                              **{src: min(1000000, int(get(f"cap_{src}_m"))) for src in ("brave", "mojeek") if get(f"cap_{src}_m").strip().isdigit()}},
                follow_links="follow_links" in form, auto_tests="auto_tests" in form,
                crawl_never=[re.sub(r"^https?://(www\.)?", "", d).split("/")[0] for d in low("crawl_never")][:500],
                index_max_gb=max(0.5, min(100.0, float(get("index_max_gb")))) if re.fullmatch(r"\d+(\.\d+)?", get("index_max_gb").strip()) else cfg.get("index_max_gb", 6.0),
                trees_count=int(get("trees_count")) if get("trees_count").strip().isdigit() else cfg.get("trees_count", 0),
                trees_unit="dollars" if get("trees_unit") == "dollars" else "trees",
                trees_auto="trees_auto" in form,
                public_counts="public_counts" in form,
            )
            admin_pw = os.environ.get("ADMIN_PASSWORD") or ""
            for k in KEY_NAMES:
                v = get(f"key_{k}").strip()
                # A browser's password manager can fill a key box with the admin password: never save that as a key.
                if v and admin_pw and hmac.compare_digest(hashlib.sha256(v.encode()).digest(), hashlib.sha256(admin_pw.encode()).digest()):
                    continue
                if v.lower() == "remove":
                    save_key(k, "")
                elif v and re.fullmatch(r"[A-Za-z0-9._\-]{8,200}" if k != "podcastindex_secret" else r"[!-~]{8,200}", v):
                    save_key(k, v)
                    if k in SOURCES and k not in cfg["sources"]:
                        cfg["sources"].append(k)
            save_config(cfg)
            msg = "Saved." if tree_ok else ("Saved, except the tree page link. It must start with https:// and be a Raisely "
                                           "(raisely.com or raiselysite.com) or One Tree Planted address, so the old link was kept.")
            return self.send(200, page("Admin", admin_html(cfg, msg, nocount=counts.NOCOUNT_COOKIE + "=1" in self.headers.get("Cookie", "")), self.prefs(), cfg=cfg))
        return self.send(404, "Not found", "text/plain")


def check_html(qs):
    """The page a search without the script cookie gets first (see guard.needs_check). Scripts skip it by themselves."""
    keep = "".join(f'<input type="hidden" name="{e(k[:20])}" value="{e(v[0][:300])}">' for k, v in list(qs.items())[:20] if k not in ("k", "ok"))
    return (f'<article class="prose"><h2>One quick step</h2><p>A lot of automated traffic is reaching Wysp right now. '
            f'Your results open by themselves in a moment. If they don\'t, press the button.</p>'
            f'<form action="/search" method="get">{keep}<input type="hidden" name="ok" value="1">{token_input()}<button>Show my results</button></form>'
            f'<p class="muted">This keeps searches fast for everyone. Nothing about you or your search is saved.</p></article>'
            f'<script src="/static/check.js?v={WYSP_VERSION}"></script>')


class WyspServer(ThreadingHTTPServer):
    def handle_error(self, request, client_address):
        """A visitor who leaves before the page is ready isn't an error; those filled the journal with tracebacks."""
        if not isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            super().handle_error(request, client_address)


def main():
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "8080"))
    if not CONFIG_PATH.exists():
        save_config(load_config())
    print(f"{SITE_NAME} on http://{host}:{port}  (sources: {', '.join(load_config()['sources'])}; request logging is off)")
    threading.Thread(target=warm_discover, daemon=True).start()
    wdfacts.start(WDFACTS_PATH, UA, gentle_event)
    offline.start(HERE / "data" / "offline", UA)
    todaypage.start(HERE / "data" / "today", UA)
    skills.start(HERE / "data" / "skills", UA)     # Skills & Trades shelf: open textbook PDFs, downloaded once
    counts.start(HERE / "data" / "counts.json")
    speed.start(HERE / "data" / "speed.json")
    import signal
    def _stop(*_):
        counts.flush()          # keep the last minute of totals when the server restarts
        speed.flush()
        os._exit(0)             # not sys.exit: that waits for every queued job (Dec 30: systemd gave up after 90 s, and searches were down)
    signal.signal(signal.SIGTERM, _stop)
    import faulthandler      # "systemctl kill -s USR1 --kill-whom=main wysp" writes what every thread is doing to the journal (code lines only)
    faulthandler.register(signal.SIGUSR1, all_threads=True)
    threading.Thread(target=tryask_refresh, daemon=True).start()
    threading.Thread(target=auto_tests_loop, daemon=True).start()
    threading.Thread(target=linkcheck_loop, daemon=True).start()
    WyspServer((host, port), Handler).serve_forever()


if __name__ == "__main__":
    main()

