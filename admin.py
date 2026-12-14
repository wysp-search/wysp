"""The admin page and its sign-in.
"""
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import counts
import geoip
import learnindex
import media
import opensources as osrc
import speed
from core import (
    ALL_SOURCES, BANDS, BAND_LABELS, DEFAULT_CONFIG, KEY_HELP, KEY_NAMES, LOGO_MARKS, REPORTS_PATH,
    SOURCE_LABELS, TIMEOUT, WYSP_VERSION, e, read_keys,
)
from guard import usage_html
from blend import SUGGEST_MAX_LINES, osw
from trees import tree_status_html
from pagekit import REPORT_REASONS
from results import ANSWER_REASONS
from jobs import linkcheck_admin, tryask_admin
from sitepages import community_facts_admin


def read_reports(limit=100):
    try:
        lines = REPORTS_PATH.read_text().splitlines()
    except OSError:
        return []
    out = []
    for line in lines[-limit:][::-1]:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def index_stats_html(cfg=None):
    st = learnindex.summary()
    cap = float(st.get("max_gb") or learnindex.DEFAULT_MAX_GB)
    used = st["mb"] / 1000
    fits = int(cap * 1e9 / (learnindex.KB_PER_PAGE * 1024))
    warn = ""
    if st.get("full"):
        warn = f'<p class="note warn"><b>WyspBot has stopped adding pages:</b> {e(st["full"])}. Raise the limit below if the disk has room, or remove a big site from crawl_seeds.txt.</p>'
    elif used >= cap * 0.85 or st.get("free_gb", 999) < learnindex.MIN_FREE_GB + 2:
        warn = (f'<p class="note warn"><b>The Wysp index is getting full:</b> {used:.1f} GB of its {cap:g} GB limit, '
                f'{st.get("free_gb", 0):.1f} GB free on the disk. WyspBot stops adding pages at the limit or when the disk has less than {learnindex.MIN_FREE_GB:g} GB free.</p>')
    return (f'<p class="muted">Wysp index: {st["pages"]:,} pages from {st["sites"]:,} sites ({st["mb"]:.0f} MB). '
            f'Waiting for WyspBot: {st["waiting"]:,} pages (the list stops growing at {SUGGEST_MAX_LINES:,}). '
            f'WyspBot visits them during its nightly run.</p>'
            f'<p class="muted">Space: {used:.2f} GB used of a {cap:g} GB limit (room for about {fits:,} pages at {learnindex.KB_PER_PAGE:g} KB each). '
            f'Disk free: {st.get("free_gb", 0):.1f} GB.</p>{warn}'
            f'<label>Wysp index size limit, in GB <input name="index_max_gb" inputmode="decimal" size="5" value="{cap:g}"></label>'
            f'<label>Hours WyspBot crawls each night, from about 2 AM Eastern (1 to 6) <input name="crawl_hours" inputmode="decimal" size="4" value="{float((cfg or {}).get("crawl_hours", 5.0)):g}"></label>'
            f'<label>Pages to read from Common Crawl each night (0 turns it off) <input name="cc_pages" inputmode="numeric" size="6" value="{int((cfg or {}).get("cc_pages", 4000))}"></label>'
            f'<p class="muted">WyspBot visits up to {learnindex.WORKERS} sites at the same time, but never more than one page every {learnindex.DELAY:g} seconds from any one site, and always follows robots.txt. '
            f'The last quarter of each night reads pages of the same trusted sites from <a href="https://commoncrawl.org">Common Crawl</a>\'s free public archive instead, so the sites themselves aren\'t visited at all. '
            f'Run it by hand in the console: <code>sudo -u wysp python3 /opt/wysp/learnindex.py ccnight</code></p>'
            f'<p class="muted">Keep the limit well under half of the free disk: WyspBot tidies the index after each nightly crawl, and that briefly needs extra room.</p>'
            + learning_admin_html(cfg or DEFAULT_CONFIG))


def learning_admin_html(cfg):
    """WyspBot's learning: sites found through trusted links, weak searches it filled, and smart refresh."""
    try:
        L = learnindex.learning_summary()
    except Exception:
        L = {"found": [], "gaps": [], "weak": [], "due_week": 0, "fast": 0, "resting": []}
    resting = L.get("resting") or []
    rest_p = ('<p class="muted"><b>Resting.</b> These sites refused WyspBot (they block robots), so it leaves them alone for a while '
              'and then tries again; they stay on the list, and their pages still come in from Common Crawl: '
              + "; ".join(f'{e(h)} (HTTP {e(str(r.get("code", "")))}, until {time.strftime("%b %-d", time.localtime(r["until"]))})' for h, r in resting)
              + '.</p>') if resting else ""
    found = L["found"]
    f_rows = "".join(f'<tr><td>{e(urllib.parse.urlsplit(r["start"]).netloc)}</td><td>{e(r.get("why", ""))}</td><td>{e(r.get("added", ""))}</td></tr>'
                     for r in found[::-1][:15])
    f_tbl = (f'<div class="tablebox"><table><thead><tr><th>Site</th><th>Why</th><th>Added</th></tr></thead><tbody>{f_rows}</tbody></table></div>'
             if f_rows else '<p class="muted">None yet. The first ones are picked after the next nightly crawl.</p>')
    g_rows = "".join(f'<tr><td>{e(g["q"])}</td><td>{e(g["from"])}</td><td>{e(", ".join(g.get("articles") or []))}</td><td>{g.get("pages", 0)}</td><td>{e(g.get("date", ""))}</td></tr>'
                     for g in L["gaps"])
    g_tbl = (f'<div class="tablebox"><table><thead><tr><th>Weak search</th><th>From</th><th>Wikipedia articles read</th><th>Pages queued</th><th>Date</th></tr></thead><tbody>{g_rows}</tbody></table></div>'
             if g_rows else '<p class="muted">No weak searches handled yet.</p>')
    w = "; ".join(f"{e(k)} {a} of {b}" for k, a, b in L["weak"][:8])
    never = e("\n".join(cfg.get("crawl_never", [])))
    return f"""<fieldset id="wyspbot-learning"><legend>How WyspBot learns</legend>
<label><input type="checkbox" name="auto_tests"{" checked" if cfg.get("auto_tests", True) else ""}> Run all search tests by itself every night (about midnight Eastern) and after each update, with the free sources only, and show what newly broke or got fixed.</label>
<label><input type="checkbox" name="follow_links"{" checked" if cfg.get("follow_links", True) else ""}> Follow trusted links: also crawl sites that at least {learnindex.FOLLOW_MIN_LINKERS} of our trusted sites (or Wikipedia's editors) link to, up to {learnindex.FOUND_CAP} pages each and {learnindex.FOUND_PER_NIGHT} new sites a night. Only non-commercial addresses (.gov, .edu, .org and the like) are picked on their own.</label>
<p class="muted">Sites found so far: {len(found)} of at most {learnindex.FOUND_MAX}.</p>{f_tbl}
{rest_p}
<label>Never crawl these sites, one per line (also removes them from the found list){f'<textarea name="crawl_never" rows="3">{never}</textarea>'}</label>
<p class="muted"><b>Weak spots.</b> Searches that failed in the last test run, a visitor reported, or you saved as a test become gaps. Each night WyspBot reads the Wikipedia articles on up to {learnindex.GAPS_PER_NIGHT} of them and visits the outside pages those articles cite. A saved test that names a site puts that site on the found list. {("Weakest kinds in the last test run: " + w + ".") if w else ""}</p>{g_tbl}
<p class="muted"><b>Smart refresh.</b> News and blog pages are checked again within days and pages that keep changing come back sooner, while reference pages that never change wait up to 90 days. Pages due in the next 7 days: {L["due_week"]:,}. Pages checked every 3 days or more often: {L["fast"]:,}.</p>
</fieldset>"""


def admin_html(cfg, msg="", nocount=False):
    chk = lambda k: " checked" if cfg.get(k) else ""
    src_boxes = "".join(
        f'<label class="inline"><input type="checkbox" name="src_{s}"{" checked" if s in cfg["sources"] else ""}> {SOURCE_LABELS[s]}</label>'
        for s in ALL_SOURCES)
    band_opts = "".join(f'<option value="{b}"{" selected" if cfg["default_band"] == b else ""}>{BAND_LABELS[b]}</option>' for b in BANDS)
    where = lambda r: (f"Bad result: {REPORT_REASONS.get(r.get('reason'), '')}" if r.get("kind") == "result" else
                       f"Wrong answer: {ANSWER_REASONS.get(r.get('reason'), '')}. It said: “{r.get('shown', '')}”" if r.get("kind") == "answer" else
                       "Wrongly blocked")
    reports = "".join(f"<tr><td>{e(r.get('date',''))}</td><td>{e(r.get('q',''))}</td><td>{e(where(r))}{('<br><small>' + e(r['url']) + '</small>') if r.get('url') else ''}</td><td>{e(r.get('note',''))}</td></tr>"
                      for r in read_reports(50)) or '<tr><td colspan="4" class="muted">No reports yet.</td></tr>'
    ta = lambda k, rows: f'<textarea name="{k}" rows="{rows}">{e(chr(10).join(cfg[k]))}</textarea>'
    keys = read_keys()
    key_rows = "".join(
        f'<label>{SOURCE_LABELS[k]} API key ({"saved" if keys.get(k) or os.environ.get(v) else "not set"}{"; " + KEY_HELP[k] if k in KEY_HELP and not (keys.get(k) or os.environ.get(v)) else ""}) '
        f'<input name="key_{k}" type="text" class="keybox" autocomplete="off" autocapitalize="off" spellcheck="false" data-lpignore="true" data-1p-ignore data-bwignore placeholder="Paste a new key"></label>' for k, v in KEY_NAMES.items() if k != "youtube" or cfg.get("youtube_api"))
    logo_opts = "".join(f'<option value="{m}"{" selected" if cfg.get("logo_mark") == m else ""}>{m.title()}</option>' for m in LOGO_MARKS)
    return f"""<article class="prose admin">
<h2>Admin settings</h2>
<p class="live-version">Live version: <strong>{WYSP_VERSION}</strong></p>
{f'<p class="notice">{e(msg)}</p>' if msg else ''}
<form method="post" action="/admin">
<label><input type="checkbox" name="safe_search_locked"{chk('safe_search_locked')}> Lock SafeSearch on (visitors can't turn it off). School addresses are always locked.</label>
<label><input type="checkbox" name="school_filter"{chk('school_filter')}> Use the safety filter (block lists below). School addresses always use it.</label>
<fieldset><legend>Search sources to blend</legend>{src_boxes}
<p class="muted">Trusted picks always rank first. Mojeek and Brave need an API key below. SearXNG needs <code>deploy/searxng.sh</code> on the server.</p></fieldset>
{usage_html(cfg)}
<fieldset><legend>API keys</legend>{key_rows}
<p class="muted">Keys are saved on this server only, in a file only Wysp can read. They are never shown again. Leave a box empty to keep the saved key, or type <code>remove</code> to delete it.</p></fieldset>
<fieldset><legend>Home page</legend>
<label>Logo <select name="logo_mark">{logo_opts}</select></label>
<fieldset><legend>Plant a tree</legend>
<label>Fundraiser page link (leave empty to hide) <input name="tree_page_url" value="{e(cfg.get('tree_page_url', ''))}" placeholder="https://forest-fundraiser.raisely.com/wysp"></label>
<label>Total shown on that page <input name="trees_count" inputmode="numeric" value="{int(cfg.get('trees_count') or 0)}"></label>
<label>It counts <select name="trees_unit"><option value="trees"{" selected" if cfg.get("trees_unit") != "dollars" else ""}>Trees</option><option value="dollars"{" selected" if cfg.get("trees_unit") == "dollars" else ""}>Dollars raised</option></select></label>
<label><input type="checkbox" name="trees_auto"{chk('trees_auto')}> Update automatically from the fundraiser page every 3 hours (in tree mode, each $1 counts as one tree). The higher of that and the number above is shown.</label>
{tree_status_html(cfg)}
<p class="muted">Only One Tree Planted or Raisely links are accepted. The link opens in a new tab with no tracking. School addresses don't show it.</p></fieldset>
<label><input type="checkbox" name="images"{chk('images')}> Images tab</label>
<label><input type="checkbox" name="videos"{chk('videos')}> Videos tab</label>
<label><input type="checkbox" name="audio"{chk('audio')}> Audio tab (LibriVox audiobooks, old radio and historic recordings from the Internet Archive; openly licensed sounds from Openverse)</label>
<label><input type="checkbox" name="wiki_panel"{chk('wiki_panel')}> Wikipedia summary beside results</label>
<label><input type="checkbox" name="grow_index"{chk('grow_index')}> Grow the Wysp index from pages people are shown (only from Wikipedia, our SearXNG, the Library of Congress and school picks; only the page address is kept)</label>
<label><input type="checkbox" name="offline"{chk('offline')}> Offline page: a small bookshelf and the Spark Catcher game, kept on the visitor's own device so they work with no connection (<a href="/offline">see it</a>)</label>
<fieldset><legend>Where Brave's daily searches go</legend>{"".join(f'<label class="inline"><input type="checkbox" name="brave_{k}"{" checked" if k in cfg.get("brave_tabs", DEFAULT_CONFIG["brave_tabs"]) else ""}> {lab}</label>' for k, lab in (("all", "All (web results)"), ("videos", "Videos"), ("images", "Images")))}
<p class="muted">Each search on a ticked tab uses one of Brave's searches for the day. Images now have strong free sources, so leaving Images off makes the daily allowance last longer for web results and videos.</p></fieldset>
<label><input type="checkbox" name="mix_all"{chk('mix_all')}> Rows of images, videos and top stories between the results on All (free sources only; Brave isn't used for them)</label>
<label><input type="checkbox" name="suggest"{chk('suggest')}> Suggestions as you type (Wysp's own list plus Wikipedia titles; nothing is written down)</label>
<label><input type="checkbox" name="related"{chk('related')}> Related searches and “People also ask” under results (Wikipedia and Stack Exchange)</label>
<label><input type="checkbox" name="digitalnz"{chk('digitalnz')}> DigitalNZ in Images and Books: New Zealand libraries, museums and archives, plus old newspapers from Papers Past (no key needed; a key below is optional)</label>
<label><input type="checkbox" name="rijksmuseum"{chk('rijksmuseum')}> Rijksmuseum in Images: Dutch art and history, mostly public domain (no key needed; never on school addresses)</label>
<fieldset><legend>Open sources with no sign-up</legend>{"".join(f'<label class="inline"><input type="checkbox" name="os_{k}"{" checked" if osw(cfg, k) else ""}> {e(lab)} <span class="muted">({e(where)}; {e(who)})</span></label>' for k, (lab, where, who) in osrc.SWITCHES.items())}
<p class="muted">All are free and need no key. Only the search words are sent to them. Untick one to stop using it.</p></fieldset>
{index_stats_html(cfg)}
<label><input type="checkbox" name="show_facts"{chk('show_facts')}> Show a block under the search box ("Did you know?", Word of the day, On this day)</label></fieldset>
<label>Default age band <select name="default_band">{band_opts}</select></label>
<label>Blocked sites, one per line (subdomains are blocked too){ta('blocked_domains', 5)}</label>
<label>Blocked search words, one per line{ta('blocked_keywords', 4)}</label>
<label>Sites to lift in results, one per line (on top of the built-in list of encyclopedias, .gov, .edu, museums and libraries){ta('trusted_sites', 3)}</label>
<label>Sites to push down in results, one per line{ta('demoted_sites', 3)}</label>
<label>Always-allowed phrases (a blocked word never blocks these){ta('protected_terms', 5)}</label>
<label>Extra school picks, one per line: <code>URL | Title | keywords, comma, separated | k5,6-8,9-12</code>{ta('school_index_extra', 4)}</label>
<label>Banner text on the home page <input name="notice" value="{e(cfg.get('notice',''))}"></label>
<label><input type="checkbox" name="public_counts"{chk('public_counts')}> Show the daily visitor totals on the About page too (the same plain numbers you see under Visitors).</label>
<button>Save settings</button>
</form>
{visitors_admin_html(nocount)}
{speed_admin_html()}
{search_tests_html()}
{community_facts_admin()}
<h3>Reports from visitors (last 30 days)</h3>
<div class="tablebox"><table><thead><tr><th>Date</th><th>Search</th><th>What</th><th>Note</th></tr></thead><tbody>{reports}</tbody></table></div>
</article>"""


# ------------------------------------------------------------- admin sign-in ----
# The admin page takes the password in a plain form and keeps a signed cookie for 12 hours. The cookie holds only an
# expiry time and a signature made with the password, so changing ADMIN_PASSWORD signs everyone out. Basic auth still works.
ADMIN_COOKIE = "wysp_admin"
ADMIN_HOURS = 12
_admin_tries, _admin_lock = {}, threading.Lock()


def _admin_sig(pw, exp):
    return hmac.new(hashlib.sha256(("wysp-admin:" + pw).encode()).digest(), str(exp).encode(), hashlib.sha256).hexdigest()


def admin_cookie(pw):
    exp = int(time.time()) + ADMIN_HOURS * 3600
    return f"{ADMIN_COOKIE}={exp}.{_admin_sig(pw, exp)}; Path=/; Max-Age={ADMIN_HOURS * 3600}; HttpOnly; Secure; SameSite=Strict"


def admin_token_ok(cookie_header, pw):
    m = re.search(rf"(?:^|;\s*){ADMIN_COOKIE}=(\d+)\.([0-9a-f]{{64}})", cookie_header or "")
    if not m or int(m.group(1)) < time.time():
        return False
    return hmac.compare_digest(m.group(2), _admin_sig(pw, int(m.group(1))))


def admin_try_ok(ip):
    """At most 10 wrong passwords per address in 15 minutes (kept in memory only, as a hash)."""
    key, now = hashlib.sha256(ip.encode()).hexdigest()[:16], time.time()
    with _admin_lock:
        tries = [t for t in _admin_tries.get(key, []) if now - t < 900]
        _admin_tries[key] = tries
        return len(tries) < 10


def admin_try_failed(ip):
    key = hashlib.sha256(ip.encode()).hexdigest()[:16]
    with _admin_lock:
        _admin_tries.setdefault(key, []).append(time.time())


def admin_login_html(wrong=False):
    err = '<p class="muted"><strong>That password didn\'t match.</strong> Try again.</p>' if wrong else ""
    return f"""<article class="prose"><h2>Admin sign-in</h2>{err}
<form method="post" action="/admin/login"><p><label>Password<br><input type="password" name="password" autocomplete="current-password" required autofocus></label></p>
<button>Sign in</button></form>
<p class="muted small">You stay signed in on this browser for {ADMIN_HOURS} hours. Only a signed timestamp is kept in a cookie, never the password.</p></article>"""


def nocount_cookie(on):
    """The "Don't count me" flag. Every flagged browser gets the same value, so it can't tell anyone apart."""
    if on:
        return f"{counts.NOCOUNT_COOKIE}=1; Path=/; Max-Age={400 * 86400}; HttpOnly; Secure; SameSite=Lax"
    return f"{counts.NOCOUNT_COOKIE}=; Path=/; Max-Age=0; HttpOnly; Secure; SameSite=Lax"


def speed_admin_html():
    """How fast each source answered today and over the last 7 days. Timings only, no search words."""
    def tbl(rows):
        if not rows:
            return '<p class="muted">No searches timed yet.</p>'
        lim = TIMEOUT + 0.5
        cell = lambda ms: f'<b class="slowcell">{ms / 1000:.1f} s</b>' if ms > lim * 1000 else f"{ms / 1000:.1f} s"
        def why(r):
            bits = []
            if r["err"]:
                kinds = ", ".join(f"{k} ×{c}" for k, c in r["kinds"][:3]) if len(r["kinds"]) > 1 else ""
                bits.append(f'<b>Last error:</b> {e(r["why"])}' + (f' <span class="muted">({e(kinds)})</span>' if kinds else ""))
            if r["rest"]:
                bits.append(f'<b>Skipped {r["rest"]:,}×</b> while resting: {e(r["rest_why"])}')
            return "<br>".join(bits)
        body = "".join(f'<tr><td>{e(r["name"])}</td><td>{r["calls"]:,}</td><td>{r["hits"]:,}</td><td>{cell(r["median"])}</td>'
                       f'<td>{cell(r["p90"])}</td><td>{r["slow"]:,}</td><td>{r["err"]:,}</td><td class="small">{why(r)}</td></tr>' for r in rows)
        return ('<div class="tablebox"><table><thead><tr><th>Source</th><th>Calls</th><th>From the cache</th><th>Typical time</th>'
                f'<th>Slowest tenth</th><th>Page stopped waiting</th><th>Errors</th><th>Why</th></tr></thead><tbody>{body}</tbody></table></div>')
    loc = media.loc_status()
    if loc.startswith("blocked"):
        loc_h = (f'<p class="note warn"><b>Library of Congress:</b> {e(loc)}. Searches go on without it in the meantime. '
                 f'If it stays blocked for weeks, you could untick it under Search sources, or ask loc.gov to lift the block.</p>')
    elif loc:
        loc_h = (f'<p class="note warn"><b>Library of Congress:</b> {e(loc)}. loc.gov allows 20 requests a minute, fewer when it\'s busy, '
                 f'and blocks an address for an hour if that\'s passed, so Wysp waits instead of adding to the block (longer each time it\'s refused in a row, '
                 f'and once a day after the fourth refusal).</p>')
    else:
        loc_h = ""
    return f"""<h3 id="speed">Source speed</h3>
<p class="muted">How long each source took to answer, slowest first. Each source gets {TIMEOUT + 0.5:g} seconds; after that the page goes on without it, and its answer, when it comes, is kept for the next person who searches the same words. "Typical time" is the median, so half the calls were quicker. Only timings are kept here, never search words. Brave is never cached, because its terms don't allow it.</p>
<p class="muted">"Errors" are real failures, with the last reason in the "Why" column. "Skipped while resting" isn't a new error: after a source says it's too busy, Wysp leaves it alone for a while instead of making things worse. Errors from Brave, Mojeek or a keyed source that say "429" usually mean a daily or monthly allowance is used up.</p>
{loc_h}
<details open><summary>Today</summary>{tbl(speed.table(1))}</details>
<details><summary>Last 7 days</summary>{tbl(speed.table(7))}</details>"""


def visitors_admin_html(nocount=False):
    first = counts.total()["since"] or counts.today()     # no empty rows from before counting began
    rows = "".join(
        f'<tr><td>{e(dt.date.fromisoformat(d).strftime("%a %b %-d"))}</td><td>{r.get("home", 0):,}</td><td>{r.get("search", 0):,}</td>'
        f'<td>{e(counts.tab_text(r.get("tabs") or {}))}</td><td>{r.get("school", 0):,}</td></tr>'
        for d, r in counts.days(14) if d >= first)
    t7, t30, ta = counts.total(7), counts.total(30), counts.total()
    since = f' (since {e(dt.date.fromisoformat(ta["since"]).strftime("%b %-d, %Y"))})' if ta["since"] else ""
    tot = lambda label, t: (f'<tr><th>{label}</th><td>{t["home"]:,}</td><td>{t["search"]:,}</td><td>{e(counts.tab_text(t["tabs"]))}</td><td>{t["school"]:,}</td></tr>')
    me = ('<div class="nocount"><p><b>This browser is not counted.</b> Your visits and searches here are left out of the totals.</p>'
          '<form method="post" action="/admin/nocount" class="inline"><input type="hidden" name="on" value="0"><button>Count this browser again</button></form></div>'
          if nocount else
          '<div class="nocount"><p><b>This browser is counted.</b> Turn this on in each browser and device you use for Wysp, so your own checking doesn\'t show up in the totals.</p>'
          '<form method="post" action="/admin/nocount" class="inline"><input type="hidden" name="on" value="1"><button>Don\'t count me on this browser</button></form></div>')
    return f"""<h3 id="visitors">Visitors</h3>
<p class="muted">Plain daily totals, counted on this server: one is added for each homepage visit and each search (first page only). No IP addresses, search words, browser details or visitor codes are kept, so these can't tell how many different people came. Bots, link previews, the search tests and browsers marked below are left out. Days run midnight to midnight, Eastern time, and about a year is kept.</p>
{me}
<div class="tablebox"><table><thead><tr><th>Day</th><th>Homepage visits</th><th>Searches</th><th>By tab</th><th>On k5., ms., hs. or strict. addresses</th></tr></thead>
<tbody>{tot("Last 7 days", t7)}{tot("Last 30 days", t30)}{tot("All kept" + since, ta)}{rows}</tbody></table></div>"""


def search_tests_html():
    import searchtests
    busy, prog = searchtests.running()
    rep = searchtests.last_report()
    n_failed, n_skipped = (0, 0) if busy else searchtests.recheck_counts()
    if n_failed:
        recheck_label = f"Re-check the {min(n_failed + n_skipped, searchtests.QUICK_N)} failures" + (" and skipped searches" if n_skipped else "") + " with Brave"
    else:
        recheck_label = f"Check the {min(n_skipped, searchtests.QUICK_N)} skipped searches with Brave"
    if busy:
        status = f'<p class="notice">Tests are running: {prog["done"]} of {prog["of"]} done. Reload this page to see progress.</p>'
    elif rep:
        status = (f'<p>Last run {e(rep["when"])} (version {e(rep["version"])}, {e(rep["mode"])}): '
                  f'<b>{rep["passed"]} of {rep["total"]} passed</b> in {rep["seconds"]} seconds.'
                  + (f' {rep["skipped"]} more were skipped because the free web index didn\'t answer (they need ordinary web pages).' if rep.get("skipped") else "")
                  + '</p>')
        ch = rep.get("changes")
        if ch:
            lst = lambda xs: e("; ".join(xs[:30]) + (" …" if len(xs) > 30 else ""))
            status += (f'<p class="{"note warn" if ch["broken"] else "muted"}">Since the full run of {e(ch["since"])} (version {e(ch["since_version"])}): '
                       f'<b>{len(ch["broken"])} newly broken</b>{": " + lst(ch["broken"]) if ch["broken"] else ""}. '
                       f'{len(ch["fixed"])} newly fixed{": " + lst(ch["fixed"]) if ch["fixed"] else ""}. '
                       f'{len(ch["new_failing"])} new tests failing{": " + lst(ch["new_failing"]) if ch["new_failing"] else ""}.</p>')
    else:
        status = '<p class="muted">No test run yet.</p>'
    fails = ""
    if rep and not busy:
        rows = "".join(f'<tr><td>{e(r["q"])}{(" <small>(" + e(r["band"]) + ")</small>") if r.get("band") else ""}{(" <small>(ZIP " + e(r["city"]) + ")</small>") if r.get("city") else ""}</td>'
                       f'<td>{e(r["cat"])}</td><td>{"<br>".join(e(p) for p in r["problems"])}</td>'
                       f'<td>{"<br>".join(e(t["host"]) for t in r["top"][:3])}</td></tr>'
                       for r in rep["rows"] if not r["ok"] and not r.get("skipped"))
        if rows:
            fails = (f'<div class="tablebox"><table><thead><tr><th>Search</th><th>Kind</th><th>What went wrong</th><th>Top 3 sites</th></tr></thead><tbody>{rows}</tbody></table></div>'
                     f'<label>The failures as text, to copy and send back<textarea rows="8" readonly>{e(searchtests.report_text(rep))}</textarea></label>')
        elif rep["total"]:
            fails = '<p>Every search passed.</p>'
    town_db = ("Town database (DB-IP Lite) is loaded, so weather and \"near me\" can guess a visitor's town." if geoip.available()
               else "Town database (DB-IP Lite) isn't downloaded yet. The next update downloads it.")
    return f"""<h3 id="tests">Search tests</h3>
<p class="muted">{e(town_db)}</p>
<p class="muted">{len(searchtests.refresh_cases())} typical searches (homework, weather, near me, definitions, maths, people, how-to, news, site names, kid phrasing and the school addresses), each checked for the right answer box, a sensible site near the top and nothing off topic. A quick run uses up to {searchtests.QUICK_N} of today's 60 Brave searches and takes the next {searchtests.QUICK_N} each time. A full run checks all of them with the free sources only.</p>
{status}
<form method="post" action="/admin/tests"><button name="mode" value="quick"{" disabled" if busy else ""}>Run {searchtests.QUICK_N} search tests</button> <button name="mode" value="all"{" disabled" if busy else ""}>Run all {len(searchtests.CASES)} (free sources)</button> <button name="mode" value="all_mojeek"{" disabled" if busy else ""}>Run all, with up to {searchtests.MOJEEK_BUDGET} Mojeek checks</button>{f' <button name="mode" value="failed"{" disabled" if busy else ""}>{e(recheck_label)}</button>' if n_failed or n_skipped else ""}</form>
<p class="muted">“With up to {searchtests.MOJEEK_BUDGET} Mojeek checks” is the full free run, but a search that fails only because the free sources had no ordinary web pages is checked once more with Mojeek (never Brave), at most {searchtests.MOJEEK_BUDGET} times a run.</p>
<p class="muted">The re-check button runs only the searches that failed or were skipped last time, with Brave and Mojeek on, so no Brave searches are spent on ones that already pass. It uses at most {searchtests.QUICK_N}.</p>
{fails}
{custom_tests_admin(busy)}
{tryask_admin()}
{linkcheck_admin()}"""


def custom_tests_admin(busy):
    """A search that went wrong becomes a permanent test, so a fix can't quietly slip back."""
    import searchtests
    rows = searchtests.custom_tests()
    opts = "".join(f'<option value="{e(k)}">{e(v)}</option>' for k, v in sorted(searchtests.ANSWER_NAMES.items(), key=lambda kv: kv[1]))
    listed = "".join(
        f'<tr><td>{e(r["q"])}{" (" + e(r["tab"]) + ")" if r.get("tab") else ""}</td>'
        f'<td>{e(", ".join(x for x in [searchtests.ANSWER_NAMES.get(r.get("answer"), "") and searchtests.ANSWER_NAMES[r["answer"]] + " box", r.get("site") and r["site"] + " near the top", r.get("avoid") and "not: " + ", ".join(r["avoid"])] if x) or "has results")}</td>'
        f'<td>{e(r.get("added", ""))}</td><td><form method="post" action="/admin/tests/custom"><input type="hidden" name="remove" value="{e(r["q"])}"><button>Remove</button></form></td></tr>'
        for r in rows)
    table = (f'<div class="tablebox"><table><thead><tr><th>Search</th><th>Checked for</th><th>Added</th><th></th></tr></thead><tbody>{listed}</tbody></table></div>'
             if rows else '<p class="muted">None yet.</p>')
    return f"""<h4 id="mytests">Searches you reported</h4>
<p class="muted">Add any search that came out wrong. It joins every test run from then on, so once it's fixed it stays fixed. Only the words you type here are kept, on this server.</p>
<form method="post" action="/admin/tests/custom" class="form">
<label>Search<input name="q" maxlength="200" required placeholder="when is fall?"></label>
<label>Tab<select name="tab"><option value="">All</option><option value="images">Images</option><option value="videos">Videos</option><option value="audio">Audio</option><option value="books">Books</option></select></label>
<label>Should show this answer box (optional)<select name="answer"><option value="">Any, or none</option>{opts}</select></label>
<label>A site that should be near the top (optional)<input name="site" maxlength="100" placeholder="nasa.gov"></label>
<label>Words that should NOT be near the top, comma-separated (optional)<input name="avoid" maxlength="200" placeholder="tacko, constantinople"></label>
<button>Add as a test</button></form>
{table}"""
