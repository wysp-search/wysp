"""Keeping Wysp fair to its sources: bot checks, the form token, searches-per-minute limits and the
daily share of paid searches (Brave, Mojeek, YouTube) each visitor may use. Also holds _req, the
per-request scratch space (threading.local) the handler fills in.
"""
import datetime as dt
import hashlib
import hmac
import os
import re
import threading
import time

from core import DEFAULT_CONFIG, SOURCE_LABELS, cap_for, paced_cap, read_usage


# ------------------------------------------------- bot protection ----
# Paid sources (Brave, Mojeek, YouTube) cost money per call, so they only run
# for searches that look like a person at a browser. Everyone else, and anyone
# over the per-visitor limit, still gets results from the free sources.

PAID_SOURCES = {"brave", "mojeek", "youtube"}
BOT_UA = re.compile(r"bot\b|bot/|crawl|spider|slurp|curl|wget|python|httpx|aiohttp|go-http|java/|okhttp|libwww|"
                    r"scrapy|axios|node-fetch|undici|headless|phantom|selenium|puppeteer|playwright|httpclient|"
                    r"postman|insomnia|powershell|perl|ruby|php/|feedfetcher|monitor|uptime|preview", re.I)
_GUARD_KEY = os.urandom(32)          # new every restart, so the hashes below can't be linked over time
_visits, _visits_lock = {}, threading.Lock()
held_back = {"bot": 0, "no_form": 0, "limit": 0, "deep_page": 0, "smart": 0, "nojs": 0}   # counts since the last restart


def visitor_id(ip):
    return hmac.new(_GUARD_KEY, ip.encode(), hashlib.sha256).hexdigest()[:16]


_req = threading.local()
PAID_NOTES = {
    "limit": '<p class="notice">You\'ve searched a lot in a short time, so these results come from our free sources only. Full results come back in a few minutes.</p>',
    "no_form": '<p class="notice">These results come from our free sources only. Search again from the box above for full results.</p>',
    "nojs": '<p class="notice">These results come from our free sources only, because this browser isn\'t running scripts. '
            'Turning on JavaScript for this site brings back full results.</p>',
}


def token_input():
    vid = getattr(_req, "vid", None)
    return f'<input type="hidden" name="k" value="{form_token(vid)}">' if vid else ""


def form_token(vid, offset=0):
    hour = int(time.time() // 3600) - offset
    return hmac.new(_GUARD_KEY, f"{hour}:{vid}".encode(), hashlib.sha256).hexdigest()[:12]


def token_ok(vid, tok):
    return bool(tok) and any(hmac.compare_digest(tok, form_token(vid, o)) for o in (0, 1, 2))


# Jan 1, 2027: a crawler using a different address for nearly every page asked for about 100,000 result pages a day
# and filled the server, so the per-visitor limit below never saw it. It follows links on Wysp's own pages but never
# runs the page script, so it lacks the js=1 cookie that every browser with scripts has by its second page.
# Nobody is refused: a browser that runs scripts goes straight on, and anyone else presses one button.
NEWCOMERS_A_MINUTE = 30      # searches a minute, all together, for browsers arriving from elsewhere without the cookie
_newcomers = []


def needs_check(cookie, form_ok, from_own_page):
    """True when a search should show the "One quick step" page first. Looks only at this request; keeps nothing."""
    if form_ok or re.search(r"(?:^|;\s*)(?:js=1|tz=|ok=1)", cookie or ""):
        return False             # a script ran, or the search came from a Wysp search box
    if from_own_page:
        return True              # a link on a Wysp page, in a browser that never ran that page's script
    now = time.time()
    with _visits_lock:
        _newcomers[:] = [t for t in _newcomers if t > now - 60]
        if len(_newcomers) >= NEWCOMERS_A_MINUTE:
            return True
        _newcomers.append(now)
    return False


_hits = {}


def too_many_searches(vid, per_minute=40):
    """Any visitor searching more than this a minute is a script; slow it down for everyone's sake."""
    now = time.time()
    with _visits_lock:
        times = [t for t in _hits.get(vid, ()) if t > now - 60]
        times.append(now)
        _hits[vid] = times
        if len(_hits) > 50000:
            for k in [k for k, v in _hits.items() if v[-1] < now - 60] or list(_hits)[:10000]:
                _hits.pop(k, None)
        return len(times) > per_minute


def usage_html(cfg):
    """Paid-search counts for the admin page. Counts only, never what was searched."""
    u = read_usage()
    day, month = dt.date.today().isoformat(), dt.date.today().strftime("%Y-%m")
    def cell(used, cap):
        return f"{used:,} of {cap:,}" if cap else f"{used:,}"
    rows = "".join(f"<tr><td>{SOURCE_LABELS.get(src, src.title())}</td>"
                   f"<td>{cell(u.get(day, {}).get(src, 0), paced_cap(cfg, src, u))}</td>"
                   f"<td>{cell(u.get(month, {}).get(src, 0), cap_for(cfg, 'monthly_caps', src))}</td></tr>"
                   for src in ("brave", "mojeek", "youtube") if src != "youtube" or cfg.get("youtube_api"))
    hb = held_back
    cap_boxes = "".join(
        f'<label>{SOURCE_LABELS.get(src, src.title())} a day <input name="cap_{src}_d" inputmode="numeric" size="6" value="{cap_for(cfg, "daily_caps", src)}"></label>'
        + (f'<label>{SOURCE_LABELS.get(src, src.title())} a month <input name="cap_{src}_m" inputmode="numeric" size="7" value="{cap_for(cfg, "monthly_caps", src)}"></label>'
           if src != "youtube" else "")
        for src in ("brave", "mojeek", "youtube"))
    return f"""<fieldset><legend>Paid searches</legend>
<table class="usage"><tr><th>Source</th><th>Today</th><th>This month</th></tr>{rows}</table>
<p class="muted">Searches kept on free sources since Wysp last restarted: {hb['bot']:,} from bots and scripts,
{hb['no_form']:,} that didn't come from a browser or the search box, {hb['limit']:,} over the per-visitor limit,
{hb['deep_page']:,} past page {int(cfg.get('paid_max_page', 3))}, {hb.get('too_fast', 0):,} turned away for searching too fast,
{hb.get('check', 0):,} shown the “One quick step” page (almost all crawlers; nobody is refused),
{hb.get('nojs', 0):,} from browsers that never ran the page script (after their first {NOJS_FREE_PAID} a day, or once half of today's Brave cap was used),
and {hb.get('smart', 0):,} that didn't need them (a built-in tool answered, or the free sources already found a full page of good results).</p>
<div class="caps">{cap_boxes}</div>
<p class="muted">Set each cap to match your plan with that service (Brave's monthly plan count, divided by about 31, makes a safe daily cap). 0 means no cap. Wysp stops asking a paid source once a cap is reached and uses the free sources instead. Today's cap is the daily cap, or less when needed so the rest of the monthly cap lasts until the month ends. The per-visitor limit is <code>paid_per_visitor</code> in <code>/opt/wysp/config.json</code>.</p></fieldset>"""


NOJS_FREE_PAID = 3       # paid searches a day for browsers that don't run scripts, before the guard applies


def paid_used_today(vid):
    """How many paid searches this visitor code used in the last day (memory only, like take_paid_slot)."""
    now = time.time()
    with _visits_lock:
        return sum(t > now - 86400 for t in _visits.get(vid, ()))


def paid_budget_half_spent(cfg):
    """True once more than half of today's Brave cap is used."""
    cap = paced_cap(cfg, "brave")
    return bool(cap) and read_usage().get(dt.date.today().isoformat(), {}).get("brave", 0) > cap / 2


def take_paid_slot(vid, cfg):
    """Record one paid search for this visitor. False when they are over the limit."""
    lim = {**DEFAULT_CONFIG["paid_per_visitor"], **(cfg.get("paid_per_visitor") or {})}
    now = time.time()
    with _visits_lock:
        times = [t for t in _visits.get(vid, ()) if t > now - 86400]
        if len(times) >= int(lim["day"]) or sum(t > now - 600 for t in times) >= int(lim["10min"]):
            _visits[vid] = times
            return False
        times.append(now)
        _visits[vid] = times
        if len(_visits) > 50000:          # keep memory bounded
            for k in list(_visits)[:10000]:
                _visits.pop(k, None)
        return True
