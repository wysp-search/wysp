#!/usr/bin/env python3
"""
Wysp's own learning index: a small, polite crawler and a full-text index.

Phase 1 (this file): crawl trusted learning sites listed in crawl_seeds.txt and
keep a short record of each page (title, description, a few thousand characters
of text) in a SQLite FTS5 index. Wysp's server searches it as the "Wysp index"
source. Standard library only.

Phase 2 (also here): "commoncrawl" fills the index from Common Crawl's public
archive instead of the live site, so we learn about a site without visiting it.

Commands (run as the wysp user, from /opt/wysp):
  python3 learnindex.py crawl [--hours 5] [--max-new 60000]   (hours default: admin "crawl_hours")
  python3 learnindex.py commoncrawl nasa.gov [--limit 2000]
  python3 learnindex.py ccnight [--limit 4000]   # the nightly Common Crawl step on its own
  python3 learnindex.py search "photosynthesis"
  python3 learnindex.py stats
  python3 learnindex.py rank      # rebuild link ranks (also done after every crawl)

Rules WyspBot follows:
- Obeys robots.txt (including Crawl-delay) and noindex / nofollow.
- At most one request per site every DELAY seconds. Up to WORKERS different
  sites are visited at the same time (never two requests to one site at once).
- Identifies itself: "WyspBot/1.0 (+https://askwysp.org/bot)".
- Keeps only what a search result needs, and links back to the source.
"""

import argparse
import concurrent.futures as cf
import gzip
import hashlib
import html
import json
import os
import re
import shutil
import sqlite3
import wordforms
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
from collections import deque
from html.parser import HTMLParser
from pathlib import Path

HERE = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("LEARN_DB", HERE / "data" / "learn.db"))
SEEDS_PATH = Path(os.environ.get("LEARN_SEEDS", HERE / "crawl_seeds.txt"))
BOT_UA = os.environ.get("BOT_UA", "WyspBot/1.0 (+https://askwysp.org/bot)")
DELAY = float(os.environ.get("CRAWL_DELAY", "2.0"))   # seconds between requests to one site
RECRAWL_DAYS = int(os.environ.get("RECRAWL_DAYS", "30"))
MAX_BYTES = 2_000_000
KEEP_CHARS = 4000          # text kept per page: enough to search, small enough to stay lean
CONFIG_PATH = Path(os.environ.get("CONFIG_PATH", HERE / "config.json"))
DEFAULT_MAX_GB = 6.0       # about 500,000 pages at ~11.5 KB each; admin can change it ("index_max_gb")
MIN_FREE_GB = 3.0          # WyspBot stops adding pages when the disk has less free than this
KB_PER_PAGE = 11.5         # measured: 4,000 characters of text, its search index and links


WORKERS = int(os.environ.get("CRAWL_WORKERS", "4"))   # sites visited at the same time; each site still waits DELAY between requests
DEFAULT_HOURS = 5.0        # nightly run, 2 to 7 AM Eastern; admin "crawl_hours" (1 to 6)
DEFAULT_CC_PAGES = 4000    # pages read from Common Crawl each night; admin "cc_pages" (0 turns it off)


def setting(key, default):
    try:
        v = json.loads(CONFIG_PATH.read_text()).get(key)
        return default if v is None else v
    except (OSError, ValueError, TypeError, AttributeError):
        return default


def max_gb():
    try:
        return float(json.loads(CONFIG_PATH.read_text()).get("index_max_gb") or DEFAULT_MAX_GB)
    except (OSError, ValueError, TypeError, AttributeError):
        return DEFAULT_MAX_GB


def db_gb():
    n = 0
    for suffix in ("", "-wal"):
        try:
            n += Path(str(DB_PATH) + suffix).stat().st_size
        except OSError:
            pass
    return n / 1e9


def disk_free_gb():
    try:
        return shutil.disk_usage(DB_PATH.parent if DB_PATH.parent.exists() else HERE).free / 1e9
    except OSError:
        return 999.0


_room = {"t": 0.0, "why": ""}


def full():
    """Why WyspBot must stop adding pages, or "" while there is room. Checked at most once a minute."""
    if time.time() - _room["t"] > 60:
        why = ""
        if db_gb() >= max_gb():
            why = f"the Wysp index reached its size limit ({max_gb():g} GB, set on the admin page)"
        elif disk_free_gb() < MIN_FREE_GB:
            why = f"the server's disk has less than {MIN_FREE_GB:g} GB free"
        _room.update(t=time.time(), why=why)
    return _room["why"]
SKIP_EXT = re.compile(r"\.(pdf|jpe?g|png|gif|svg|webp|mp[34]|mov|avi|zip|gz|tgz|exe|dmg|docx?|xlsx?|pptx?|css|js|json|xml|rss|ics|woff2?)$", re.I)
SKIP_PATH = re.compile(r"/(login|logout|signin|signup|register|account|cart|checkout|search|calendar)(/|$|\?)", re.I)


# ------------------------------------------------------------------ store ----

def connect(path=DB_PATH, readonly=False):
    if readonly:
        return sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2, check_same_thread=False)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=30)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS pages(url TEXT PRIMARY KEY, host TEXT, fetched REAL, status INTEGER);
    CREATE VIRTUAL TABLE IF NOT EXISTS docs USING fts5(url UNINDEXED, host UNINDEXED, title, description, body,
        tokenize='porter unicode61 remove_diacritics 2');
    CREATE TABLE IF NOT EXISTS queue(url TEXT PRIMARY KEY, host TEXT, added REAL);
    CREATE TABLE IF NOT EXISTS links(src_host TEXT, dst_url TEXT, dst_host TEXT, seen REAL, PRIMARY KEY(src_host, dst_url));
    CREATE TABLE IF NOT EXISTS page_rank(url TEXT PRIMARY KEY, linkers INTEGER);
    CREATE TABLE IF NOT EXISTS host_rank(host TEXT PRIMARY KEY, score REAL);
    CREATE TABLE IF NOT EXISTS page_quality(url TEXT PRIMARY KEY, ads INTEGER);
    CREATE VIRTUAL TABLE IF NOT EXISTS anchors USING fts5(url UNINDEXED, text, tokenize='porter unicode61 remove_diacritics 2');
    CREATE TABLE IF NOT EXISTS page_meta(url TEXT PRIMARY KEY, host TEXT, hash TEXT, days REAL, due REAL, changes INTEGER DEFAULT 0);
    CREATE INDEX IF NOT EXISTS page_meta_due ON page_meta(host, due);
    """)
    try:
        db.execute("ALTER TABLE links ADD COLUMN anchor TEXT")    # the words other sites use when they link to a page
    except sqlite3.OperationalError:
        pass
    return db


# ---------------------------------------------------------- smart refresh ----
# Each page gets its own revisit time. News and blog listings start at a day,
# articles under news or dated folders at 3 days, everything else at 30. A page that changed since the
# last visit comes back twice as soon; one that didn't waits twice as long (1 to 90 days). Only a
# fingerprint of the text is kept to tell whether it changed.
LISTING = re.compile(r"/(news|newsroom|press|press-?releases?|blogs?|updates|alerts|announcements|whats-?new|latest)/?$", re.I)
NEWSY = re.compile(r"/(news|newsroom|press|press-?releases?|blogs?|stories|updates|alerts|announcements|whats-?new|latest)/|/20\d\d/\d\d?/", re.I)
MIN_DAYS, MAX_DAYS = 1.0, 90.0


def first_days(url):
    path = urllib.parse.urlsplit(url).path
    return 1.0 if LISTING.search(path) else 3.0 if NEWSY.search(path) else float(RECRAWL_DAYS)


def plan_refresh(db, url, host, text):
    h = hashlib.sha1(text.encode("utf-8", "ignore")).hexdigest()[:16]
    row = db.execute("SELECT hash, days, changes FROM page_meta WHERE url=?", (url,)).fetchone()
    if not row or not row[1]:
        days, changes = first_days(url), 0
    elif row[0] and row[0] != h:
        days, changes = max(MIN_DAYS, row[1] / 2), (row[2] or 0) + 1
    else:
        days, changes = min(MAX_DAYS, row[1] * 2), row[2] or 0
    db.execute("INSERT OR REPLACE INTO page_meta(url, host, hash, days, due, changes) VALUES(?,?,?,?,?,?)",
               (url, host, h, days, time.time() + days * 86400, changes))


def is_due(db, url):
    """True when a page should be fetched: never seen, or its revisit time has come."""
    row = db.execute("SELECT due FROM page_meta WHERE url=?", (url,)).fetchone()
    if row and row[0]:
        return row[0] <= time.time()
    row = db.execute("SELECT fetched FROM pages WHERE url=?", (url,)).fetchone()
    return not row or row[0] < time.time() - RECRAWL_DAYS * 86400


def due_pages(db, host, n):
    return [u for (u,) in db.execute("SELECT url FROM page_meta WHERE host=? AND due<=? ORDER BY due LIMIT ?", (host, time.time(), n))]


def save_doc(db, url, host, title, desc, body, ads=None):
    plan_refresh(db, url, host, title + "\n" + desc + "\n" + body)
    if ads is not None:
        db.execute("INSERT OR REPLACE INTO page_quality(url, ads) VALUES(?,?)", (url, int(ads)))
    db.execute("DELETE FROM docs WHERE url=?", (url,))
    db.execute("INSERT INTO docs(url,host,title,description,body) VALUES(?,?,?,?,?)", (url, host, title, desc, body))
    db.execute("INSERT OR REPLACE INTO pages(url,host,fetched,status) VALUES(?,?,?,200)", (url, host, time.time()))


def mark(db, url, host, status):
    db.execute("INSERT OR REPLACE INTO pages(url,host,fetched,status) VALUES(?,?,?,?)", (url, host, time.time(), status))
    # A page that failed or isn't indexable is tried again in a week (busy or down) or a month.
    wait = 7 if status in (429, 500, 502, 503, 504, 599) else RECRAWL_DAYS
    db.execute("INSERT INTO page_meta(url, host, days, due) VALUES(?,?,?,?) ON CONFLICT(url) DO UPDATE SET due=excluded.due",
               (url, host, None, time.time() + wait * 86400))
    if status != 200:
        db.execute("DELETE FROM docs WHERE url=?", (url,))


# ----------------------------------------------------------------- search ----

# Words too common to show that a page is about the search. Matching on them
# alone is what made unrelated pages appear.
STOPWORDS = set("""a an and are as at be but by can did do does for from get got had has have how i if in into is it its
me my near nearby of on or our so than that the their them then there these they this to too us vs was we were what
when where which who whom why will with you your best good free online find show tell about vs""".split())


def fts_query(q):
    words = re.findall(r"[\w']+", q.lower())[:12]
    words = [w.strip("'") for w in words if w.strip("'")]
    return [w for w in words if w not in STOPWORDS and len(w) > 1]


def search(q, n=10, page=1, path=DB_PATH):
    """Used by server.py. Returns [] if the index doesn't exist yet.
    A page must contain every meaningful word of the search, and at least one of them
    must be in its title or description, so a word buried once in a long page isn't enough."""
    if not Path(path).exists():
        return []
    words = fts_query(q)
    if not words:
        return []
    # Each word may also be found as its irregular form or a careful synonym (wordforms.py): "mice" finds
    # "mouse", "car" finds "automobile". Pages with the searched words themselves are ranked first below.
    alts = [[w] + sorted((wordforms.forms(w) | set(wordforms.synonyms(w))) - {w}) for w in words]
    quoted = ["(" + " OR ".join('"' + a.replace('"', "") + '"' for a in al) + ")" for al in alts]
    expr = " AND ".join(quoted) + " AND {title description} : (" + " OR ".join(quoted) + ")"
    db = connect(path, readonly=True)
    try:
        # Take the best text matches, then let links from trusted sites lift the ones the web vouches for.
        want = page * n
        rows = db.execute(
            "SELECT url, host, title, snippet(docs, 4, '', '', ' … ', 24), description, bm25(docs, 0, 0, 10.0, 4.0, 1.0) "
            "FROM docs WHERE docs MATCH ? ORDER BY bm25(docs, 0, 0, 10.0, 4.0, 1.0) LIMIT ?",
            (expr, min(300, want * 3))).fetchall()
        boost = link_boosts(db, rows)
        for u, f in anchor_and_quality(db, rows, words).items():
            boost[u] = boost.get(u, 1.0) * f
        for r in rows:
            text = set(re.findall(r"[\w']+", f"{r[2]} {r[3]} {r[4]}".lower()))
            if not all(w in text or any(f in text for f in wordforms.forms(w)) or any(t.startswith(w) for t in text) for w in words):
                boost[r[0]] = boost.get(r[0], 1.0) * 0.8      # matched only through a synonym
        rows.sort(key=lambda r: r[5] * boost.get(r[0], 1.0))     # bm25 is negative: lower is better
        rows = rows[(page - 1) * n: want]
        return [{"title": t or u, "url": u, "snippet": (d or s or "")[:300]} for u, h, t, s, d, _ in rows]
    finally:
        db.close()


def anchor_and_quality(db, rows, words):
    """x1.25 when other sites link to a page using the search words (anchor text, like a library's subject
    headings written by other people); x0.7 for pages WyspBot saw loading lots of ad and tracker scripts."""
    urls = [r[0] for r in rows]
    out = {}
    if not urls:
        return out
    marks = ",".join("?" * len(urls))
    try:
        quoted = " AND ".join('"' + w.replace('"', "") + '"' for w in words)
        hit = {u for (u,) in db.execute(f"SELECT url FROM anchors WHERE anchors MATCH ? AND url IN ({marks})", [quoted] + urls)}
        for u in hit:
            out[u] = 1.25
        for u, ads in db.execute(f"SELECT url, ads FROM page_quality WHERE url IN ({marks})", urls):
            if ads >= AD_HEAVY:
                out[u] = out.get(u, 1.0) * 0.7
    except sqlite3.Error:
        pass
    return out


AD_HEAVY = 4     # ad, pop-up or tracker scripts on one page before it counts as ad-heavy


def ad_counts(urls, path=DB_PATH):
    """{url: number of ad/tracker scripts WyspBot saw} for any result address it has visited (server.py uses this)."""
    if not urls or not Path(path).exists():
        return {}
    db = connect(path, readonly=True)
    try:
        return dict(db.execute(f"SELECT url, ads FROM page_quality WHERE url IN ({','.join('?' * len(urls))})", list(urls)))
    except sqlite3.Error:
        return {}
    finally:
        db.close()


# ------------------------------------------------------ link authority ----
# "Pages that trusted sites link to rank higher." WyspBot notes which other sites each trusted
# (seed) site links to. A page gains from every separate trusted site linking to it, and a whole
# site gains from how much trust flows to it (a small PageRank that starts only from the seed
# sites, sometimes called TrustRank). Nothing here comes from visitors or their searches.

def link_boosts(db, rows):
    """How much each result's text score is multiplied by. Relevance stays first: at most about x1.6."""
    urls = [r[0] for r in rows]
    hosts = list({r[1] for r in rows})
    if not urls:
        return {}
    try:
        pages = dict(db.execute(f"SELECT url, linkers FROM page_rank WHERE url IN ({','.join('?' * len(urls))})", urls))
        sites = dict(db.execute(f"SELECT host, score FROM host_rank WHERE host IN ({','.join('?' * len(hosts))})", hosts))
    except sqlite3.Error:
        return {}
    import math
    out = {}
    for u, h, *_ in rows:
        b = 1.0 + min(0.35, 0.12 * math.log1p(pages.get(u, 0))) + 0.25 * min(1.0, sites.get(h, 0.0))
        if b != 1.0:
            out[u] = b
    return out


def record_links(db, src_host, links, anchors=None):
    """Remember links from a trusted site to other sites: the address and the link's own words."""
    now, rows = time.time(), []
    anchors = anchors or {}
    for link in links[:400]:
        u = clean_url(link)
        if not u:
            continue
        h = urllib.parse.urlsplit(u).netloc.lower()
        if h and _site(h) != _site(src_host) and not SKIP_EXT.search(u):
            words = " ".join(anchors.get(link, "").split())[:120]
            if re.fullmatch(r"(?i)(click here|here|read more|more|learn more|link|website|this|home|visit( site)?|go)\W*", words):
                words = ""
            rows.append((src_host, u, h, now, words))
    if rows:
        db.executemany("INSERT OR REPLACE INTO links(src_host,dst_url,dst_host,seen,anchor) VALUES(?,?,?,?,?)", rows)


def _site(host):
    """example.org for www.example.org and kids.example.org, so a site's own subdomains don't vouch for it."""
    parts = host.lower().split(".")
    keep = 3 if len(parts) >= 3 and (parts[-2] in ("co", "ac", "gov", "edu", "org", "com", "net") and len(parts[-1]) == 2) else 2
    return ".".join(parts[-keep:])


def compute_ranks(db, trusted=None, log=print, suggest=200):
    """Rebuild page_rank and host_rank from the links table (links seen in the last 120 days)."""
    db.execute("DELETE FROM links WHERE seen < ?", (time.time() - 120 * 86400,))
    trusted = {h.lower() for h in (trusted or [])} or {h for (h,) in db.execute("SELECT DISTINCT src_host FROM links")}
    db.execute("DELETE FROM page_rank")
    db.execute("INSERT INTO page_rank(url, linkers) SELECT dst_url, count(DISTINCT src_host) FROM links GROUP BY dst_url")
    # Host graph: how many of a site's links point at each other site.
    edges = {}
    for src, dst, c in db.execute("SELECT src_host, dst_host, count(*) FROM links GROUP BY src_host, dst_host"):
        a, b = _site(src), _site(dst)
        if a != b:
            edges.setdefault(a, {})[b] = edges.setdefault(a, {}).get(b, 0) + min(c, 50)
    seeds = {_site(h) for h in trusted}
    nodes = set(edges) | {b for v in edges.values() for b in v} | seeds
    if not seeds or not nodes:
        db.execute("DELETE FROM host_rank")
        db.commit()
        return 0
    start = {h: (1.0 / len(seeds) if h in seeds else 0.0) for h in nodes}
    score = dict(start)
    for _ in range(25):
        nxt = {h: 0.15 * start[h] for h in nodes}
        for a, outs in edges.items():
            total = sum(outs.values())
            for b, c in outs.items():
                nxt[b] += 0.85 * score[a] * c / total
        score = nxt
    # Seed sites start with trust by definition; rank what they point to on a 0..1 scale.
    others = {h: v for h, v in score.items() if h not in seeds and v > 0}
    top = max(others.values(), default=0) or 1
    db.execute("DELETE FROM host_rank")
    db.executemany("INSERT INTO host_rank(host, score) VALUES(?,?)", [(h, round(v / top, 4)) for h, v in others.items()])
    # Seed sites themselves get a middling score, so a vouched-for outside site can still beat them.
    db.executemany("INSERT OR REPLACE INTO host_rank(host, score) VALUES(?,?)", [(h, 0.5) for h in seeds])
    # Anchor text: every distinct phrase other sites use when they link to a page, searchable on its own.
    db.execute("DELETE FROM anchors")
    db.execute("INSERT INTO anchors(url, text) SELECT dst_url, group_concat(anchor, ' | ') FROM "
               "(SELECT DISTINCT dst_url, anchor FROM links WHERE anchor IS NOT NULL AND anchor <> '') GROUP BY dst_url")
    # Pages trusted sites link to that the index doesn't have yet go on WyspBot's list to visit.
    if suggest:
        new = [u for (u,) in db.execute(
            "SELECT p.url FROM page_rank p LEFT JOIN pages g ON g.url = p.url WHERE g.url IS NULL AND p.linkers >= 2 "
            "ORDER BY p.linkers DESC LIMIT ?", (suggest,))]
        if new:
            SUGGEST_PATH.parent.mkdir(parents=True, exist_ok=True)
            with SUGGEST_PATH.open("a") as f:
                f.writelines(u + "\n" for u in new if not ADULT.search(u))
    db.commit()
    n = db.execute("SELECT count(*) FROM page_rank").fetchone()[0]
    log(f"Link ranks: {n:,} linked pages, {len(others):,} other sites ranked from {len(seeds)} trusted sites.")
    return n


# ------------------------------------------------------------------ parse ----

# Ad networks, pop-up and tracker scripts. A page loading several of them is usually built for ads first.
AD_SRC = re.compile(r"doubleclick\.net|googlesyndication|googletagservices|adservice\.|amazon-adsystem|taboola|outbrain|criteo|"
                    r"adnxs|pubmatic|rubiconproject|openx\.net|moatads|scorecardresearch|quantserve|hotjar|mgid\.com|revcontent|"
                    r"popads|propellerads|adsterra|optinmonster|sumo\.com/|privy\.com|ezoic|mediavine|adthrive|raptive", re.I)


class PageParser(HTMLParser):
    SKIP = {"script", "style", "noscript", "nav", "footer", "header", "aside", "form", "svg", "template", "iframe"}

    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.title = ""
        self.desc = ""
        self.lang = ""
        self.noindex = self.nofollow = False
        self.links = []
        self.text = []
        self._skip = 0
        self._in_title = False
        self._size = 0
        self.anchors = {}         # link -> the words inside it
        self._a = None
        self.ads = 0              # ad, pop-up and tracker scripts or frames on the page

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        if tag == "html":
            self.lang = a.get("lang", "").lower()
        elif tag == "title":
            self._in_title = True
        elif tag == "meta":
            name = (a.get("name") or a.get("property") or "").lower()
            if name in ("description", "og:description") and not self.desc:
                self.desc = a.get("content", "").strip()
            elif name in ("robots", "wyspbot"):
                c = a.get("content", "").lower()
                self.noindex |= "noindex" in c or "none" in c
                self.nofollow |= "nofollow" in c or "none" in c
        elif tag == "a" and a.get("href") and "nofollow" not in a.get("rel", "").lower():
            self.links.append(urllib.parse.urljoin(self.base, a["href"]))
            self._a = self.links[-1]
        elif tag in ("script", "iframe") and AD_SRC.search(a.get("src", "")):
            self.ads += 1
        elif tag == "base" and a.get("href"):
            self.base = urllib.parse.urljoin(self.base, a["href"])
        if tag in self.SKIP:
            self._skip += 1

    def handle_endtag(self, tag):
        if tag == "a":
            self._a = None
        if tag == "title":
            self._in_title = False
        if tag in self.SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if self._a and len(self.anchors.get(self._a, "")) < 120:
            self.anchors[self._a] = (self.anchors.get(self._a, "") + " " + data).strip()
        if self._in_title:
            self.title += data
        elif not self._skip and self._size < KEEP_CHARS * 2:
            d = data.strip()
            if d:
                self.text.append(d)
                self._size += len(d)


def parse(url, raw, ctype=""):
    m = re.search(r"charset=([\w-]+)", ctype or "")
    enc = m.group(1) if m else "utf-8"
    try:
        text = raw.decode(enc, "replace")
    except LookupError:
        text = raw.decode("utf-8", "replace")
    p = PageParser(url)
    try:
        p.feed(text)
    except Exception:
        pass
    body = re.sub(r"\s+", " ", " ".join(p.text))[:KEEP_CHARS]
    title = re.sub(r"\s+", " ", html.unescape(p.title)).strip()[:200]
    return p, title, p.desc[:400], body


def clean_url(u):
    u, _ = urllib.parse.urldefrag(u)
    s = urllib.parse.urlsplit(u)
    if s.scheme not in ("http", "https"):
        return None
    q = "&".join(kv for kv in s.query.split("&") if kv and not re.match(r"(utm_|fbclid|gclid|ref=|session)", kv, re.I))
    return urllib.parse.urlunsplit((s.scheme, s.netloc.lower(), s.path or "/", q, ""))


# ------------------------------------------------------------------ seeds ----

def read_seeds(path=SEEDS_PATH):
    """Lines: https://site/start-page   max_pages   (comments start with #)."""
    seeds = []
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        parts = line.split()
        url = parts[0] if "://" in parts[0] else "https://" + parts[0]
        cap = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 1000
        seeds.append((url, cap))
    return seeds


# ------------------------------------------------------------------ fetch ----

def fetch(url, timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": BOT_UA, "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9",
                                               "Accept-Encoding": "gzip", "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(MAX_BYTES + 1)
        if r.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
        return r.status, r.headers, raw[:MAX_BYTES], r.geturl()


class Site:
    def __init__(self, start, cap):
        s = urllib.parse.urlsplit(start)
        self.host = s.netloc.lower()
        self.root = f"{s.scheme}://{self.host}"
        self.prefix = s.path if s.path.endswith("/") else s.path.rsplit("/", 1)[0] + "/"
        self.start, self.cap = start, cap
        self.robots = urllib.robotparser.RobotFileParser()
        self.delay = DELAY
        self.next_ok = 0.0
        self.frontier = deque()
        self.refresh = deque()       # pages already in the index whose revisit time has come
        self.seen = set()
        self.ready = False
        self.found = False           # a site our trusted sites link to, not one from crawl_seeds.txt
        self.ok = 0                  # pages that came back fine tonight
        self.refused = 0             # pages refused (401/403/405/417/429) before any came back fine

    def allowed(self, url):
        s = urllib.parse.urlsplit(url)
        return (s.netloc.lower() == self.host and s.path.startswith(self.prefix) and not SKIP_EXT.search(s.path)
                and not SKIP_PATH.search(s.path) and self.robots.can_fetch(BOT_UA, url))

    def add(self, url):
        url = clean_url(url)
        if url and url not in self.seen and self.allowed(url):
            self.seen.add(url)
            self.frontier.append(url)

    def setup(self, log, queued=(), due=()):
        """Runs in a worker thread: robots.txt, then the sitemaps. queued = pages left over from last night,
        due = pages in the index whose revisit time has come (news first, since they come due soonest)."""
        self.ready = True
        try:
            _, _, raw, _ = fetch(self.root + "/robots.txt")
            self.robots.parse(raw.decode("utf-8", "replace").splitlines())
        except urllib.error.HTTPError as ex:
            # 4xx: no robots.txt, so everything is allowed. 5xx: stay away for now.
            self.robots.parse([] if ex.code < 500 else ["User-agent: *", "Disallow: /"])
        except Exception:
            self.robots.parse(["User-agent: *", "Disallow: /"])
        cd = self.robots.crawl_delay(BOT_UA)
        if cd:
            self.delay = max(self.delay, float(cd))
        for u in due:
            u = clean_url(u)
            if u and self.allowed(u):
                self.seen.add(u)
                self.refresh.append(u)
        self.add(self.start)
        for u in queued:
            self.add(u)
        for sm in (self.robots.site_maps() or [self.root + "/sitemap.xml"])[:5]:
            self.read_sitemap(sm, log, depth=0)
        log(f"  {self.host}: {len(self.frontier)} pages to look at, {len(self.refresh)} to refresh, one every {self.delay:g}s")

    def read_sitemap(self, url, log, depth):
        if depth > 2 or len(self.frontier) > self.cap * 3:
            return
        try:
            time.sleep(self.delay)
            _, _, raw, _ = fetch(url)
            if url.endswith(".gz"):
                raw = gzip.decompress(raw)
        except Exception:
            return
        locs = re.findall(r"<loc>\s*([^<\s]+)\s*</loc>", raw.decode("utf-8", "replace"))
        for loc in locs:
            loc = html.unescape(loc)
            if re.search(r"sitemap[^/]*\.xml(\.gz)?$", loc, re.I):
                self.read_sitemap(loc, log, depth + 1)
            else:
                self.add(loc)


def _visit(url):
    """Runs in a worker thread: fetch and read one page. The database is only touched by the main thread."""
    try:
        status, headers, raw, final = fetch(url)
    except urllib.error.HTTPError as ex:
        return ex.code, None
    except Exception:
        return 599, None
    ctype = headers.get("Content-Type") or ""
    if "html" not in ctype:
        return 415, None
    if "noindex" in (headers.get("X-Robots-Tag") or "").lower():
        return 403, None
    try:
        return 200, parse(final, raw, ctype)
    except Exception:
        return 599, None


# A site that refuses WyspBot outright (some answer 405 to every robot) stays on the
# seed list but rests: after REFUSE_LIMIT refusals in a row with nothing let through, WyspBot leaves it for
# REFUSE_DAYS, then tries again (twice as long each time it's still refused, up to 90 days). Common Crawl's copy
# of the site is still read, since that never visits the site itself.
REFUSE_LIMIT = 5
REFUSE_DAYS = 14
REFUSED_CODES = (401, 403, 405, 417, 429)
RESTING_PATH = Path(os.environ.get("LEARN_RESTING", HERE / "data" / "crawl_resting.json"))


def read_resting():
    """{host: {"until": time, "times": n, "code": last code}}"""
    try:
        d = json.loads(RESTING_PATH.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def rest_site(host, code, now=None):
    now = now or time.time()
    st = read_resting()
    times = int((st.get(host) or {}).get("times", 0)) + 1
    st[host] = {"until": now + min(90, REFUSE_DAYS * 2 ** (times - 1)) * 86400, "times": times, "code": code}
    try:
        RESTING_PATH.parent.mkdir(parents=True, exist_ok=True)
        RESTING_PATH.write_text(json.dumps(st, indent=1))
    except OSError:
        pass
    return st[host]


def site_answered(host):
    """A resting site let WyspBot in again: forget its rest."""
    st = read_resting()
    if host in st:
        st.pop(host)
        try:
            RESTING_PATH.write_text(json.dumps(st, indent=1))
        except OSError:
            pass


def crawl(hours=None, max_new=60000, log=print, cc_pages=None):
    hours = float(hours or setting("crawl_hours", DEFAULT_HOURS))
    cc_pages = int(setting("cc_pages", DEFAULT_CC_PAGES) if cc_pages is None else cc_pages)
    db = connect()
    t_start = time.time()
    stop_at = t_start + hours * 3600
    # The last quarter of the night goes to Common Crawl (it never visits the sites, so it doesn't slow them down).
    seeds_stop = stop_at - (hours * 3600 / 4 if cc_pages > 0 else 0)
    seeds = read_seeds()
    sites = [Site(u, cap) for u, cap in seeds]
    resting = {h: r for h, r in read_resting().items() if r.get("until", 0) > time.time()}
    if resting:
        log("WyspBot: resting sites that refused it: " + ", ".join(
            f"{h} (until {time.strftime('%Y-%m-%d', time.localtime(r['until']))})" for h, r in sorted(resting.items())))
        sites = [s for s in sites if s.host not in resting]
    # Gaps first (searches the tests and your reports found weak): their pages join tonight's list.
    try:
        fill_gaps(log)
    except Exception as ex:
        log(f"WyspBot: gaps skipped ({type(ex).__name__}: {ex})")
    # First, pages people were shown on Wysp (up to a fifth of the time).
    try:
        crawl_suggested(hours / 5, log)
    except Exception as ex:
        log(f"WyspBot: pages seen on Wysp skipped ({type(ex).__name__})")
    # Then sites our trusted sites and Wikipedia keep linking to.
    if setting("follow_links", True):
        try:
            pick_found_sites(db, [s.host for s in sites], log)
        except Exception as ex:
            log(f"WyspBot: following links skipped ({type(ex).__name__}: {ex})")
        seed_hosts = {s.host for s in sites}
        for u, cap in read_found():
            f = Site(u, cap)
            if f.host not in seed_hosts and f.host not in resting:
                f.found = True
                sites.append(f)
    counts = dict(db.execute("SELECT host, count(*) FROM docs GROUP BY host").fetchall())
    new = refreshed = 0
    n_known = db.execute("SELECT count(*) FROM pages").fetchone()[0]
    log(f"WyspBot: {len(sites)} sites, {n_known} pages known, {WORKERS} sites at a time, "
        f"until {time.strftime('%H:%M', time.localtime(seeds_stop))} or {max_new} pages")
    pool = cf.ThreadPoolExecutor(max_workers=WORKERS)
    busy = {}           # future -> (site, url or None for setup)
    host_next = {}      # host -> earliest time of the next request to it
    stopped = ""

    def handle(f):
        nonlocal new, refreshed
        site, url = busy.pop(f)
        site.next_ok = time.time() + site.delay
        host_next[site.host] = site.next_ok
        if url is None:
            try:
                f.result()
            except Exception as ex:
                log(f"  {site.host}: setup failed ({type(ex).__name__})")
            return
        status, parsed = f.result()
        if status != 200:
            mark(db, url, site.host, status)
            if status in (429, 503):   # the site asked us to slow down
                site.delay = min(site.delay * 2, 120)
            if status in REFUSED_CODES and not site.ok:
                site.refused += 1
                if site.refused >= REFUSE_LIMIT:
                    r = rest_site(site.host, status)
                    site.frontier.clear()
                    site.refresh.clear()
                    log(f"  {site.host}: refused WyspBot {site.refused} times in a row (HTTP {status}); resting it until "
                        f"{time.strftime('%Y-%m-%d', time.localtime(r['until']))}")
            return
        if not site.ok and site.refused:
            site_answered(site.host)
        site.ok += 1
        p, title, desc, body = parsed
        if p.lang and not p.lang.startswith("en"):
            mark(db, url, site.host, 406)
            return
        if p.noindex or (site.found and ADULT.search(title + " " + desc + " " + body[:1500])):
            mark(db, url, site.host, 403)
            return
        if len(body) > 200 or desc:
            had = db.execute("SELECT 1 FROM docs WHERE url=?", (url,)).fetchone()
            save_doc(db, url, site.host, title, desc, body, p.ads)
            if had:
                refreshed += 1
            else:
                counts[site.host] = counts.get(site.host, 0) + 1
            new += 1
            if new % 50 == 0:
                db.commit()
                log(f"  {new} pages indexed this run (latest: {url})")
        else:
            mark(db, url, site.host, 204)
        if not p.nofollow:
            for link in p.links:
                site.add(link)
            if not site.found:       # only trusted sites vouch for other sites
                record_links(db, site.host, p.links, p.anchors)

    while True:
        for f in [f for f in busy if f.done()]:
            handle(f)
        if not stopped:
            if time.time() >= seeds_stop:
                stopped = "time"
            elif new >= max_new:
                stopped = f"{max_new} pages"
            elif full():
                stopped = full()
                log(f"WyspBot: stopping early because {stopped}")
        if stopped:
            if not busy:
                break
            cf.wait(list(busy), timeout=1, return_when=cf.FIRST_COMPLETED)
            continue
        # Never two requests to one host at once, even when two seed lines share a host (weather.gov, usgs.gov).
        working = {site.host for site, _ in busy.values()}
        active = [s for s in sites if s.host not in working and (not s.ready or s.refresh or (s.frontier and counts.get(s.host, 0) < s.cap))]
        if not active and not busy:
            break
        if len(busy) >= WORKERS or not active:
            cf.wait(list(busy), timeout=1, return_when=cf.FIRST_COMPLETED)
            continue
        site = min(active, key=lambda s: max(s.next_ok, host_next.get(s.host, 0)))
        wait = max(site.next_ok, host_next.get(site.host, 0)) - time.time()
        if wait > 0:
            if busy:
                cf.wait(list(busy), timeout=min(wait, 1), return_when=cf.FIRST_COMPLETED)
            else:
                time.sleep(min(wait, 1))
            continue
        if not site.ready:
            queued = [u for (u,) in db.execute("SELECT url FROM queue WHERE host=? LIMIT ?", (site.host, site.cap * 3))]
            due = due_pages(db, site.host, max(50, site.cap // 4))
            site.ready = True          # set now so the site isn't set up twice
            busy[pool.submit(site.setup, log, queued, due)] = (site, None)
            continue
        if site.refresh:
            url = site.refresh.popleft()
        else:
            if counts.get(site.host, 0) >= site.cap:
                site.frontier.clear()
                continue
            url = site.frontier.popleft()
            if not is_due(db, url):        # visited recently and not due yet; skip it and move on
                continue
        site.next_ok = time.time() + site.delay
        busy[pool.submit(_visit, url)] = (site, url)
    pool.shutdown(wait=True)
    # Remember pages we found but didn't reach, so the next run carries on from here.
    for site in [s for s in sites if s.ready]:
        db.execute("DELETE FROM queue WHERE host=?", (site.host,))
        db.executemany("INSERT OR IGNORE INTO queue(url,host,added) VALUES(?,?,?)",
                       [(u, site.host, time.time()) for u in list(site.frontier)[: site.cap * 3]])
    db.commit()
    log(f"WyspBot: {new} pages from the sites in {(time.time() - t_start) / 3600:.1f} h ({refreshed} of them refreshed).")
    db.close()
    if cc_pages > 0 and not full() and time.time() < stop_at - 300:
        try:
            cc_nightly(cc_pages, stop_at, log)
        except Exception as ex:
            log(f"Common Crawl step skipped ({type(ex).__name__}: {ex})")
    db = connect()
    try:
        compute_ranks(db, [s.host for s in sites if not s.found] + [WIKI_HOST], log)
    except Exception as ex:
        log(f"Link ranks skipped ({type(ex).__name__}: {ex})")
    db.execute("INSERT INTO docs(docs) VALUES('optimize')")
    db.commit()
    log(f"WyspBot done: {new} pages added or refreshed from the sites themselves.")
    db.close()


# ------------------------------------------------------------ commoncrawl ----

CC_INDEX = os.environ.get("CC_INDEX", "https://index.commoncrawl.org")
CC_DATA = os.environ.get("CC_DATA", "https://data.commoncrawl.org")


def parse_warc_record(raw):
    """Split one gzipped WARC response record into (target_url, http_headers, body)."""
    data = gzip.decompress(raw)
    warc_head, _, rest = data.partition(b"\r\n\r\n")
    target = re.search(rb"WARC-Target-URI:\s*(\S+)", warc_head)
    http_head, _, body = rest.partition(b"\r\n\r\n")
    headers = {}
    for line in http_head.split(b"\r\n")[1:]:
        k, _, v = line.decode("latin-1").partition(":")
        headers[k.strip().lower()] = v.strip()
    return (target.group(1).decode() if target else ""), headers, body


CC_STATE = Path(os.environ.get("CC_STATE", HERE / "data" / "cc_state.json"))


def _cc_get(url, timeout=120, tries=3):
    """Common Crawl's index asks for one request at a time and sometimes answers 503 when busy."""
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": BOT_UA}), timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as ex:
            if ex.code in (429, 503) and i < tries - 1:
                time.sleep(10 * (i + 1))
                continue
            raise
    return b""


def cc_latest():
    return json.loads(_cc_get(CC_INDEX + "/collinfo.json", 30))[0]["id"]


def cc_import(target, limit, crawl_id, page=None, log=print, stop_at=None, skip_fresh=True, prefer=None):
    """Add up to `limit` pages under `target` (a domain, or a start URL with its folder) from one
    Common Crawl index page. Returns (pages added, captures listed). Never visits the site itself,
    except to read its robots.txt."""
    s = urllib.parse.urlsplit(target if "://" in target else "https://" + target)
    host = s.netloc.lower()
    prefix = s.path if s.path.endswith("/") else (s.path.rsplit("/", 1)[0] + "/" if s.path else "/")
    params = {"url": host + prefix, "matchType": "prefix" if prefix != "/" else "domain", "output": "json",
              "filter": ["=status:200", "~mime:.*html"], "fl": "url,filename,offset,length,languages"}
    if prefix == "/":
        params["url"] = host
    if page is None:
        params["limit"] = limit * 2
    else:
        params["page"] = page
    try:
        lines = _cc_get(f"{CC_INDEX}/{crawl_id}-index?{urllib.parse.urlencode(params, doseq=True)}").decode("utf-8", "replace").splitlines()
    except urllib.error.HTTPError as ex:
        if ex.code in (400, 404):      # past the last page, or nothing captured
            return 0, 0
        raise
    if prefer:
        # Help-center gaps: addresses that spell the search's words ("take-screenshots") are read first.
        pat = re.compile("|".join(re.escape(w[:7]) for w in prefer), re.I)
        lines.sort(key=lambda l: 0 if pat.search((re.search(r'"url":\s*"([^"]+)', l) or [None, ""])[1]) else 1)
    robots = urllib.robotparser.RobotFileParser()
    try:
        _, _, raw, _ = fetch(f"https://{host}/robots.txt")
        robots.parse(raw.decode("utf-8", "replace").splitlines())
    except urllib.error.HTTPError as ex:
        robots.parse([] if ex.code < 500 else ["User-agent: *", "Disallow: /"])
    except Exception:
        robots.parse(["User-agent: *", "Disallow: /"])
    db = connect()
    added, seen = 0, set()
    try:
        for line in lines:
            if added >= limit or (stop_at and time.time() > stop_at):
                break
            if full():
                log(f"Common Crawl import stopped because {full()}")
                break
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            url = clean_url(rec.get("url", ""))
            if not url or url in seen:
                continue
            seen.add(url)
            us = urllib.parse.urlsplit(url)
            if us.netloc.lower() != host or not us.path.startswith(prefix):
                continue
            if SKIP_EXT.search(us.path) or SKIP_PATH.search(us.path) or not robots.can_fetch(BOT_UA, url):
                continue
            if rec.get("languages") and "eng" not in rec["languages"]:
                continue
            if skip_fresh and not is_due(db, url):
                continue
            start, length = int(rec["offset"]), int(rec["length"])
            req = urllib.request.Request(f"{CC_DATA}/{rec['filename']}",
                                         headers={"User-Agent": BOT_UA, "Range": f"bytes={start}-{start + length - 1}"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    target_url, headers, body = parse_warc_record(r.read())
                p, title, desc, text = parse(url, body, headers.get("content-type", ""))
            except Exception:
                continue
            if p.noindex or (p.lang and not p.lang.startswith("en")) or (len(text) < 200 and not desc):
                continue
            if ADULT.search(title + " " + desc + " " + text[:1500]):
                continue
            save_doc(db, url, host, title, desc, text, p.ads)
            if not p.nofollow:
                record_links(db, host, p.links, p.anchors)
            added += 1
            if added % 100 == 0:
                db.commit()
                log(f"  {added} pages from the archive ({host})")
            time.sleep(0.2)
    finally:
        db.commit()
        db.close()
    return added, len(lines)


def commoncrawl(domain, limit=2000, crawl_id=None, log=print):
    """Fill the index for one domain from Common Crawl's archive, without visiting the site."""
    crawl_id = crawl_id or cc_latest()
    added, listed = cc_import(domain, limit, crawl_id, log=log)
    log(f"Common Crawl {crawl_id}: {listed} captures listed, {added} pages added for {domain}.")


def cc_nightly(limit=DEFAULT_CC_PAGES, stop_at=None, log=print):
    """The nightly Common Crawl step: works through the seed sites in turn, one index page at a
    time, carrying on where the last night stopped. Only seed sites (the trusted list) are read,
    each up to its page limit. It never visits the sites, apart from robots.txt, which it obeys."""
    stop_at = stop_at or time.time() + 3600
    try:
        state = json.loads(CC_STATE.read_text())
    except (OSError, ValueError):
        state = {}
    crawl_id = cc_latest()
    if state.get("crawl") != crawl_id:            # a newer archive: start over, it has newer pages
        state = {"crawl": crawl_id, "next": 0, "pages": {}, "done": []}
    seeds = read_seeds()
    db = connect()
    counts = dict(db.execute("SELECT host, count(*) FROM docs GROUP BY host").fetchall())
    db.close()
    log(f"Common Crawl {crawl_id}: up to {limit} pages tonight, from {len(seeds)} seed sites")
    added, tried = 0, 0
    while added < limit and tried < len(seeds) and time.time() < stop_at and not full():
        i = state.get("next", 0) % len(seeds)
        state["next"] = i + 1
        tried += 1
        url, cap = seeds[i]
        host = urllib.parse.urlsplit(url).netloc.lower()
        if url in state["done"] or counts.get(host, 0) >= cap:
            continue
        page = state["pages"].get(url, 0)
        want = min(cap - counts.get(host, 0), limit - added, 600)
        try:
            got, listed = cc_import(url, want, crawl_id, page, log, stop_at)
        except Exception as ex:
            log(f"  {host}: skipped tonight ({type(ex).__name__})")
            continue
        if got < want:      # this index page is used up; pages already added are skipped when it's read again
            state["pages"][url] = page + 1
        if not listed:
            state["done"].append(url)
        counts[host] = counts.get(host, 0) + got
        added += got
        if got:
            log(f"  {host}: {got} pages from the archive")
        time.sleep(1)       # one index request at a time, with a pause between
    CC_STATE.parent.mkdir(parents=True, exist_ok=True)
    CC_STATE.write_text(json.dumps(state))
    log(f"Common Crawl: {added} pages added tonight.")
    return added


# -------------------------------------------------------------------- cli ----

# --------------------------------------------------- pages seen on Wysp ----
# When Wysp shows a result from a source whose terms allow it (Wikipedia, our
# SearXNG's open-data engines, the Library of Congress, school picks), the
# server writes just that page's address to data/suggested.txt: never the
# search words, never who searched. WyspBot then visits each page itself,
# politely and following robots.txt, and keeps it only if it passes the usual
# checks. Brave and Mojeek results are never added: their terms forbid building
# an index from their results.
SUGGEST_PATH = Path(os.environ.get("LEARN_SUGGEST", HERE / "data" / "suggested.txt"))
SUGGEST_PER_RUN = int(os.environ.get("LEARN_SUGGEST_PER_RUN", "1500"))
ADULT = re.compile(r"\b(porn\w*|xxx|nsfw|hentai|escort|camgirl|onlyfans|nude|nudes|sex\s?cam|casino|betting|viagra)\b", re.I)


def read_suggested(limit):
    """Take up to `limit` addresses off the list, leaving the rest for next time."""
    if not SUGGEST_PATH.exists():
        return []
    lines = list(dict.fromkeys(l.strip() for l in SUGGEST_PATH.read_text(errors="ignore").splitlines() if l.strip()))
    take, rest = lines[:limit], lines[limit:]
    tmp = SUGGEST_PATH.with_suffix(".tmp")
    tmp.write_text("".join(u + "\n" for u in rest))
    tmp.replace(SUGGEST_PATH)
    return take


def crawl_suggested(hours=1.0, log=print):
    urls = read_suggested(SUGGEST_PER_RUN)
    if not urls:
        return 0
    db = connect()
    wiki_titles = [urllib.parse.unquote(u.split("/wiki/", 1)[1]).replace("_", " ") for u in urls
                   if re.match(r"https://en\.wikipedia\.org/wiki/[^:#?]+$", u)]
    hosts = {}
    for u in urls:
        u = clean_url(u)
        if not u or not is_due(db, u):
            continue
        s = urllib.parse.urlsplit(u)
        if SKIP_EXT.search(s.path) or SKIP_PATH.search(s.path):
            continue
        hosts.setdefault(f"{s.scheme}://{s.netloc.lower()}", deque()).append(u)
    log(f"WyspBot: {sum(len(q) for q in hosts.values())} pages seen on Wysp to visit, on {len(hosts)} sites")
    robots, next_ok, delay = {}, {}, {}
    stop_at, new = time.time() + hours * 3600, 0
    while hosts and time.time() < stop_at:
        if full():
            log(f"WyspBot: stopping early because {full()}")
            break
        host = min(hosts, key=lambda h: next_ok.get(h, 0))
        wait = next_ok.get(host, 0) - time.time()
        if wait > 0:
            time.sleep(min(wait, 5))
            continue
        if host not in robots:                       # read robots.txt once per site
            rp = urllib.robotparser.RobotFileParser()
            try:
                _, _, raw, _ = fetch(f"{host}/robots.txt")
                rp.parse(raw.decode("utf-8", "replace").splitlines())
            except urllib.error.HTTPError as ex:
                rp.parse([] if ex.code < 500 else ["User-agent: *", "Disallow: /"])
            except Exception:
                rp.parse(["User-agent: *", "Disallow: /"])
            robots[host], delay[host] = rp, max(DELAY, float(rp.crawl_delay(BOT_UA) or 0))
            next_ok[host] = time.time() + delay[host]
            continue
        url = hosts[host].popleft()
        if not hosts[host]:
            del hosts[host]
        if not robots[host].can_fetch(BOT_UA, url):
            continue
        next_ok[host] = time.time() + delay[host]
        name = host.split("://", 1)[1]
        try:
            status, headers, raw, final = fetch(url)
            if "html" not in (headers.get("Content-Type") or "") or "noindex" in (headers.get("X-Robots-Tag") or "").lower():
                mark(db, url, name, 415)
                continue
            p, title, desc, body = parse(final, raw, headers.get("Content-Type"))
            if (p.lang and not p.lang.startswith("en")) or p.noindex or ADULT.search(title + " " + desc + " " + body[:1500]):
                mark(db, url, name, 403)
            elif len(body) > 200 or desc:
                save_doc(db, url, name, title, desc, body, p.ads)
                new += 1
            else:
                mark(db, url, name, 204)
        except urllib.error.HTTPError as ex:
            mark(db, url, name, ex.code)
        except Exception:
            mark(db, url, name, 599)
        if new and new % 50 == 0:
            db.commit()
    db.commit()
    # The Wikipedia articles people were shown: the outside sites their editors cite count as trusted links.
    if wiki_titles:
        try:
            got = wiki_extlinks(wiki_titles[:200])
            for t, links in got.items():
                record_links(db, WIKI_HOST, links)
            db.commit()
            log(f"WyspBot: outside links read from {len(got)} Wikipedia articles")
        except Exception as ex:
            log(f"WyspBot: Wikipedia links skipped ({type(ex).__name__})")
    db.close()
    log(f"WyspBot: {new} pages seen on Wysp added to the index.")
    return new


# ------------------------------------------------- following trusted links ----
# Sites that several of our trusted seed sites, or Wikipedia's editors, keep
# linking to are crawled too, a few hundred pages each. Rules:
# - Only links from crawl_seeds.txt sites and Wikipedia count; a found site never vouches for another.
# - At least FOLLOW_MIN_LINKERS different trusted sites must link to it.
# - Only non-commercial addresses (.gov, .edu, .org, .museum, .int and the like) are picked by
#   themselves, because a person can't read each site's terms first. Others can be added to
#   crawl_seeds.txt by hand after reading their terms.
# - Never: the "Never crawl" list on the admin page, blocked or pushed-down sites, removed seeds.
# - robots.txt and the adult filter still apply to every page.
WIKI_HOST = "en.wikipedia.org"
WIKI_API = os.environ.get("WIKIPEDIA_API", "https://en.wikipedia.org/w/api.php")
FOUND_PATH = Path(os.environ.get("LEARN_FOUND", HERE / "data" / "found_sites.json"))
FOUND_CAP = 300                 # pages per found site
FOUND_PER_NIGHT = 20            # new found sites a night
FOUND_MAX = 400                 # found sites in all (about 1.4 GB at most)
FOLLOW_MIN_LINKERS = 3
OPEN_TLD = re.compile(r"\.(gov|edu|mil|int|museum|org)(\.[a-z]{2})?$|\.(gov|ac|edu|org|govt|nhs)\.[a-z]{2}$|\.gc\.ca$|\.europa\.eu$")
NEVER_FOLLOW = {"wikipedia.org", "wikimedia.org", "wikidata.org", "wiktionary.org", "wikiquote.org", "wikisource.org", "wikinews.org",
                "wikiversity.org", "mediawiki.org", "archive.org", "doi.org", "creativecommons.org", "w3.org", "schema.org", "purl.org",
                "worldcat.org", "jstor.org", "handle.net", "openstreetmap.org", "ietf.org", "iana.org", "icann.org", "wordpress.org",
                "gnu.org", "opensource.org", "orcid.org", "crossref.org", "issn.org", "isni.org", "viaf.org", "europeana.eu",
                "gutenberg.org", "openlibrary.org", "hathitrust.org", "unesco.org", "un.org"}
WIKIMEDIA = {d for d in NEVER_FOLLOW if d.startswith("wiki") or d in ("mediawiki.org", "wikimedia.org")}
PAGE_NEVER = re.compile(r"(^|\.)(facebook|instagram|twitter|x|tiktok|linkedin|youtube|youtu|pinterest|reddit|threads|snapchat|"
                        r"amazon|ebay|google|goo|bit|tinyurl|t|ow)\.\w+$", re.I)


def _api_json(params, timeout=20):
    req = urllib.request.Request(WIKI_API + "?" + urllib.parse.urlencode(params), headers={"User-Agent": BOT_UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def wiki_extlinks(titles, per_title=60):
    """The outside links in Wikipedia articles, as {title: [urls]}. 50 titles per request, one request a second."""
    out = {}
    for i in range(0, len(titles), 50):
        batch = titles[i:i + 50]
        params = {"action": "query", "prop": "extlinks", "titles": "|".join(batch), "ellimit": "max", "format": "json",
                  "redirects": 1, "formatversion": 2}
        for _ in range(4):                          # a few "continue" pages at most
            data = _api_json(params)
            for pg in (data.get("query") or {}).get("pages") or []:
                links = out.setdefault(pg.get("title", ""), [])
                for el in pg.get("extlinks") or []:
                    u = el.get("url", "")
                    if u.startswith("//"):
                        u = "https:" + u
                    if u.startswith(("http://", "https://")) and len(links) < per_title:
                        links.append(u)
            if "continue" not in data:
                break
            params.update(data["continue"])
            time.sleep(1)
        time.sleep(1)
    return out


def wiki_search(q, n=3):
    data = _api_json({"action": "query", "list": "search", "srsearch": q, "srlimit": n + 2, "srprop": "", "format": "json"})
    titles = [r["title"] for r in (data.get("query") or {}).get("search", []) if r.get("title")]
    return [t for t in titles if not re.search(r"(?i)disambiguation|^list of", t)][:n]


def _never_lists(builtin=True):
    """Sites WyspBot must not crawl: your admin lists, removed seeds and, for found sites, the built-in list."""
    never = set(NEVER_FOLLOW) if builtin else set(WIKIMEDIA)
    for key in ("crawl_never", "blocked_domains", "demoted_sites"):
        for d in setting(key, []) or []:
            d = re.sub(r"^https?://(www\.)?", "", str(d).strip().lower()).split("/")[0]
            if d:
                never.add(d)
    removed = HERE / "data" / "seeds_removed.txt"
    if removed.exists():
        for l in removed.read_text().splitlines():
            h = urllib.parse.urlsplit(l.strip()).netloc.lower()
            if h:
                never.add(_site(h))
    return never


def _blocked(host, never):
    host = host.lower()
    return any(host == d or host.endswith("." + d) for d in never)


def read_found_all():
    try:
        rows = json.loads(FOUND_PATH.read_text())
        return [r for r in rows if isinstance(r, dict) and r.get("start")]
    except (OSError, ValueError):
        return []


def read_found():
    never = _never_lists()
    return [(r["start"], int(r.get("cap", FOUND_CAP))) for r in read_found_all()
            if not _blocked(urllib.parse.urlsplit(r["start"]).netloc, never)]


def save_found(rows):
    FOUND_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = FOUND_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows[-FOUND_MAX:], indent=1))
    tmp.replace(FOUND_PATH)


def add_found(host, why, linkers=0, cap=FOUND_CAP):
    """Put one site on the found list (if its address is non-commercial and not ruled out). Returns True if added."""
    host = host.lower().strip()
    if not host or not OPEN_TLD.search(host.split(":")[0]) or ADULT.search(host) or _blocked(host, _never_lists()):
        return False
    rows = read_found_all()
    if any(_site(urllib.parse.urlsplit(r["start"]).netloc) == _site(host) for r in rows):
        return False
    if any(_site(urllib.parse.urlsplit(u).netloc) == _site(host) for u, _ in read_seeds()):
        return False
    rows.append({"start": f"https://{host}/", "cap": cap, "why": why, "linkers": linkers, "added": time.strftime("%Y-%m-%d")})
    save_found(rows)
    return True


def pick_found_sites(db, seed_hosts, log=print):
    """Add up to FOUND_PER_NIGHT sites that at least FOLLOW_MIN_LINKERS trusted sites link to."""
    if len(read_found_all()) >= FOUND_MAX:
        return 0
    trusted = {_site(h) for h in seed_hosts} | {_site(WIKI_HOST)}
    by_site, best_host = {}, {}
    for src, dst, c in db.execute("SELECT src_host, dst_host, count(*) FROM links GROUP BY src_host, dst_host"):
        a, b = _site(src or ""), _site(dst or "")
        if a in trusted and b != a and b not in trusted:
            by_site.setdefault(b, set()).add(a)
            hc = best_host.setdefault(b, {})
            hc[dst.lower()] = hc.get(dst.lower(), 0) + c
    cands = sorted(((len(v), b) for b, v in by_site.items() if len(v) >= FOLLOW_MIN_LINKERS), reverse=True)
    added = 0
    for n, b in cands:
        if added >= FOUND_PER_NIGHT:
            break
        host = max(best_host[b].items(), key=lambda kv: kv[1])[0].split(":")[0]
        if add_found(host, f"linked from {n} trusted sites", n):
            added += 1
            log(f"  following links: {host} (linked from {n} trusted sites)")
    if added:
        log(f"WyspBot: {added} new sites found through trusted links")
    return added


# ------------------------------------------------------------------ gaps ----
# Searches that came up weak become gaps to fill. A gap comes from the search
# tests (a failed or skipped search), a "Report" from a visitor about a bad result, or a search you
# saved as a test in admin. For each gap WyspBot asks Wikipedia for the best few articles on it and
# queues the outside pages those articles cite (chosen by Wikipedia's editors, never by Brave or
# Mojeek). A saved test that names the site it should find puts that site on the found list.
# Each gap is filled once a month at most. Only the search words already saved in those reports and
# tests are used; nothing new is written down about anyone.
GAPS_PATH = Path(os.environ.get("LEARN_GAPS", HERE / "data" / "gaps.json"))
TESTS_REPORT = Path(os.environ.get("TESTS_REPORT", HERE / "data" / "searchtests.json"))
CUSTOM_TESTS = Path(os.environ.get("CUSTOM_TESTS", HERE / "data" / "custom_tests.json"))
REPORTS_FILE = Path(os.environ.get("REPORTS_PATH", HERE / "reports.jsonl"))
TRYASK_FILE = Path(os.environ.get("TRYASK_PATH", HERE / "data" / "tryask.json"))   # homepage examples that got hidden
GAPS_PER_NIGHT = 25
PAGES_PER_GAP = 15
GAP_AGAIN_DAYS = 30


def _json_file(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def collect_gaps():
    """[(search words, where it came from, site it should find or "")], newest kinds first."""
    gaps = []
    for t in _json_file(CUSTOM_TESTS, []):
        if isinstance(t, dict) and t.get("q") and not t.get("tab"):
            gaps.append((t["q"], "your saved test", (t.get("site") or "").strip().lower()))
    if REPORTS_FILE.exists():
        for line in REPORTS_FILE.read_text(errors="ignore").splitlines()[-500:]:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if r.get("q") and r.get("kind") in ("result", "results", "answer"):
                gaps.append((r["q"], "a visitor's report", ""))
    rep = _json_file(TESTS_REPORT, {})
    for r in rep.get("rows", []) if isinstance(rep, dict) else []:
        if r.get("q") and not r.get("tab") and (not r.get("ok") or r.get("skipped")):
            gaps.append((r["q"], f"search tests ({r.get('cat', '')})", ""))
    ta = _json_file(TRYASK_FILE, {})
    for k, r in ta.items() if isinstance(ta, dict) else []:
        if isinstance(r, dict) and r.get("ok") is False:
            gaps.append(((k[2:] if k.startswith("k:") else k).rstrip("?"), "a hidden Try asking example", ""))
    seen, out = set(), []
    for q, why, site in gaps:
        k = " ".join(q.lower().split())
        if k and k not in seen:
            seen.add(k)
            out.append((q, why, site))
    return out


# How-to searches about a device or app ("take a screenshot on a chromebook") are answered by the
# maker's own help pages, which Wikipedia rarely cites. For such a gap WyspBot reads that help center's pages from
# Common Crawl's archive (never visiting the site, apart from robots.txt, which it obeys); pages whose address
# spells the search's words come first. Official help pages only: no ads, no reviews, no stores.
HELP_CENTERS = [
    (r"chromebooks?|chrome ?os", "https://support.google.com/chromebook/answer/", 400),
    (r"google docs?", "https://support.google.com/docs/answer/", 200),
    (r"google sheets?|google slides?", "https://support.google.com/docs/answer/", 200),
    (r"google drive", "https://support.google.com/drive/answer/", 150),
    (r"gmail", "https://support.google.com/mail/answer/", 200),
    (r"google classroom", "https://support.google.com/edu/classroom/answer/", 200),
    (r"android", "https://support.google.com/android/answer/", 200),
    (r"macbook|imac|macos|mac", "https://support.apple.com/guide/mac-help/", 80),
    (r"iphone", "https://support.apple.com/guide/iphone/", 80),
    (r"ipad", "https://support.apple.com/guide/ipad/", 80),
    (r"windows|pc|laptop", "https://support.microsoft.com/en-us/windows/", 80),
    (r"word|excel|powerpoint|outlook|onenote|microsoft teams|office", "https://support.microsoft.com/en-us/office/", 80),
    (r"firefox", "https://support.mozilla.org/en-US/kb/", 80),
]
HELP_PER_NIGHT = 6
_HELP_STOP = set("how do does can i you we to a an and or the on in of my with for from into is are what way ways".split())


def help_targets(q):
    """[(help-center prefix, page cap, words to look for in its addresses)] for a device/app how-to search."""
    low = " ".join(q.lower().split())
    out = []
    for pat, prefix, cap in HELP_CENTERS:
        m = re.search(rf"\b(?:{pat})\b", low)
        if m and prefix not in [o[0] for o in out]:
            rest = (low[:m.start()] + " " + low[m.end():])
            words = [w for w in re.findall(r"[a-z]+", rest) if w not in _HELP_STOP and len(w) > 2]
            out.append((prefix, cap, words))
    return out


def fill_help(gaps, done, log=print):
    """Common Crawl pages from the right help center for each device/app gap (each gap once a month, tracked
    apart from the Wikipedia step so gaps already looked at get this too). Returns pages added."""
    again = time.time() - GAP_AGAIN_DAYS * 86400
    jobs = []
    for q, _, _ in gaps:
        k = "help:" + " ".join(q.lower().split())
        ts = help_targets(q)
        if ts and done.get(k, 0) < again and len(jobs) < HELP_PER_NIGHT:
            done[k] = time.time()
            jobs += [(q, t) for t in ts]
    if not jobs:
        return 0
    try:
        crawl_id = cc_latest()
    except Exception as ex:
        log(f"WyspBot: help centers skipped, Common Crawl didn't answer ({type(ex).__name__})")
        return 0
    total = 0
    for q, (prefix, cap, words) in jobs:
        try:
            got, listed = cc_import(prefix, cap, crawl_id, log=log, prefer=words)
        except Exception as ex:
            log(f"  help {prefix}: skipped ({type(ex).__name__})")
            continue
        total += got
        log(f"  gap {q[:40]!r}: {got} help pages from {prefix} ({listed} listed)")
        time.sleep(1)
    return total


def fill_gaps(log=print, limit=GAPS_PER_NIGHT):
    state = _json_file(GAPS_PATH, {})
    done, history = state.get("done", {}), state.get("log", [])
    again = time.time() - GAP_AGAIN_DAYS * 86400
    gaps = collect_gaps()
    try:
        fill_help(gaps, done, log)
    except Exception as ex:
        log(f"WyspBot: help centers skipped ({type(ex).__name__}: {ex})")
    todo = [g for g in gaps if done.get(" ".join(g[0].lower().split()), 0) < again][:limit]
    if not todo:
        state["done"] = done
        GAPS_PATH.parent.mkdir(parents=True, exist_ok=True)
        GAPS_PATH.write_text(json.dumps(state, indent=1))
        return 0
    never, queued = _never_lists(builtin=False), []
    db = connect()
    try:
        for q, why, site in todo:
            k = " ".join(q.lower().split())
            done[k] = time.time()
            n_site = add_found(re.sub(r"^https?://(www\.)?", "", site).split("/")[0], f"named in {why}", cap=500) if site else False
            try:
                topic = re.sub(r"(?i)^(how (do|does|can|to) (i |you |we )?|what (is|are) |why (is|are|do|does) |where (is|are|can i) )", "", q)
                titles = wiki_search(topic or q)
                links = wiki_extlinks(titles) if titles else {}
            except Exception as ex:
                log(f"  gap {q[:40]!r}: Wikipedia didn't answer ({type(ex).__name__})")
                continue
            pages = []
            for t, us in links.items():
                record_links(db, WIKI_HOST, us)
                for u in us:
                    h = urllib.parse.urlsplit(u).netloc.lower()
                    if (h and not PAGE_NEVER.search(h) and not _blocked(h, never) and not SKIP_EXT.search(urllib.parse.urlsplit(u).path)
                            and not ADULT.search(u) and is_due(db, clean_url(u) or u)):
                        pages.append(u)
            pages = list(dict.fromkeys(pages))[:PAGES_PER_GAP]
            queued += pages
            history.append({"q": q[:120], "from": why, "date": time.strftime("%Y-%m-%d"), "articles": titles[:3],
                            "pages": len(pages), "site": site if n_site else ""})
            time.sleep(1)
        db.commit()
    finally:
        db.close()
    if queued:
        SUGGEST_PATH.parent.mkdir(parents=True, exist_ok=True)
        # Put gap pages first so tonight's run visits them.
        old = SUGGEST_PATH.read_text(errors="ignore") if SUGGEST_PATH.exists() else ""
        tmp = SUGGEST_PATH.with_suffix(".tmp")
        tmp.write_text("".join(u + "\n" for u in queued) + old)
        tmp.replace(SUGGEST_PATH)
    cut = time.time() - 120 * 86400
    state = {"done": {k: v for k, v in done.items() if v > cut}, "log": history[-200:]}
    GAPS_PATH.parent.mkdir(parents=True, exist_ok=True)
    GAPS_PATH.write_text(json.dumps(state, indent=1))
    log(f"WyspBot: {len(todo)} weak searches looked at, {len(queued)} pages queued from the articles Wikipedia cites")
    return len(queued)


def weak_spots():
    """Kinds of searches the last test run found weakest, for admin: [(kind, weak, total)]."""
    rep = _json_file(TESTS_REPORT, {})
    tally = {}
    for r in rep.get("rows", []) if isinstance(rep, dict) else []:
        if r.get("skipped"):
            continue          # skipped because the free web index didn't answer: says nothing about Wysp
        c = tally.setdefault(r.get("cat", "other"), [0, 0])
        c[1] += 1
        if not r.get("ok"):
            c[0] += 1
    return sorted(((k, v[0], v[1]) for k, v in tally.items() if v[0]), key=lambda x: (-x[1] / max(1, x[2]), -x[1]))


def learning_summary():
    """For admin: found sites, recent gaps and refresh numbers."""
    now = time.time()
    out = {"found": read_found_all(), "gaps": _json_file(GAPS_PATH, {}).get("log", [])[-12:][::-1], "weak": weak_spots(),
           "due_week": 0, "fast": 0, "resting": sorted((h, r) for h, r in read_resting().items() if r.get("until", 0) > now)}
    try:
        if DB_PATH.exists():
            db = connect(DB_PATH, readonly=True)
            try:
                out["due_week"] = db.execute("SELECT count(*) FROM page_meta WHERE due < ?", (time.time() + 7 * 86400,)).fetchone()[0]
                out["fast"] = db.execute("SELECT count(*) FROM page_meta WHERE days <= 3").fetchone()[0]
            finally:
                db.close()
    except Exception:
        pass
    return out


def summary():
    """For the admin page: index size and the waiting list."""
    out = {"pages": 0, "sites": 0, "mb": 0.0, "waiting": 0, "max_gb": DEFAULT_MAX_GB, "free_gb": 999.0, "full": ""}
    try:
        if DB_PATH.exists():
            db = connect(DB_PATH, readonly=True)
            try:
                out["pages"] = db.execute("SELECT count(*) FROM pages WHERE status=200").fetchone()[0]
                out["sites"] = db.execute("SELECT count(DISTINCT host) FROM pages WHERE status=200").fetchone()[0]
            finally:
                db.close()
            out["mb"] = db_gb() * 1000
        out.update(max_gb=max_gb(), free_gb=disk_free_gb(), full=full())
        if SUGGEST_PATH.exists():
            with SUGGEST_PATH.open("rb") as f:
                out["waiting"] = sum(1 for _ in f)
    except Exception:
        pass
    return out


def stats():
    if not DB_PATH.exists():
        print("No index yet. Run: python3 learnindex.py crawl")
        return
    db = connect(DB_PATH, readonly=True)
    total = db.execute("SELECT count(*) FROM docs").fetchone()[0]
    print(f"{total:,} pages in the Wysp index ({DB_PATH.stat().st_size / 1e6:.0f} MB)")
    for host, n in db.execute("SELECT host, count(*) c FROM docs GROUP BY host ORDER BY c DESC LIMIT 40"):
        print(f"  {n:7,}  {host}")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Wysp's learning index")
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("crawl")
    c.add_argument("--hours", type=float, default=None)
    c.add_argument("--max-new", type=int, default=60000)
    cn = sub.add_parser("ccnight")
    cn.add_argument("--limit", type=int, default=DEFAULT_CC_PAGES)
    cc = sub.add_parser("commoncrawl")
    cc.add_argument("domain")
    cc.add_argument("--limit", type=int, default=2000)
    cc.add_argument("--crawl-id")
    s = sub.add_parser("search")
    s.add_argument("q")
    sub.add_parser("stats")
    sub.add_parser("gaps")
    sub.add_parser("rank")
    a = ap.parse_args(argv)
    if a.cmd == "crawl":
        crawl(a.hours, a.max_new, log=lambda m: print(m, flush=True))
    elif a.cmd == "gaps":
        fill_gaps(log=lambda m: print(m, flush=True))
    elif a.cmd == "ccnight":
        cc_nightly(a.limit, time.time() + 2 * 3600, log=lambda m: print(m, flush=True))
    elif a.cmd == "commoncrawl":
        commoncrawl(a.domain, a.limit, a.crawl_id, log=lambda m: print(m, flush=True))
    elif a.cmd == "search":
        for r in search(a.q):
            print(f"- {r['title']}\n  {r['url']}\n  {r['snippet'][:160]}")
    elif a.cmd == "rank":
        db = connect()
        compute_ranks(db, [Site(u, c).host for u, c in read_seeds()] + [WIKI_HOST], log=lambda m: print(m, flush=True))
        db.close()
    else:
        stats()


if __name__ == "__main__":
    sys.exit(main())
