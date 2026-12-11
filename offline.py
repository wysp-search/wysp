"""The offline shelf: a few short public-domain classics people can read when Wysp is opened
without a connection.

The poems come word for word from Wikisource and the longer books are downloaded once by the server
from Project Gutenberg's plain-text files, checked against the expected title, trimmed to the
story itself and saved under data/offline/. Visitors' browsers then keep one copy of the shelf
(through the service worker), so reading works with no connection at all. Nothing about the
visitor is sent anywhere; the bookmark lives only on their own device.
"""
import hashlib
import json
import os
import re
import threading
import time
import html
import urllib.parse
import urllib.request
from pathlib import Path

SOURCE = os.environ.get("OFFLINE_BOOKS_URL", "https://www.gutenberg.org/cache/epub/{id}/pg{id}.txt")
MAX_CHARS = 800_000

# key, title, author, Gutenberg number, a word the file's Title line must contain, optional start/end headings
BOOKS = [
    {"key": "aesop", "title": "Aesop's Fables", "author": "Aesop, translated by George Fyler Townsend", "gid": 21, "check": "aesop",
     "blurb": "Short fables with a lesson at the end. Read one or twenty."},
    {"key": "velveteen", "title": "The Velveteen Rabbit", "author": "Margery Williams", "gid": 11757, "check": "velveteen",
     "blurb": "A toy rabbit who wants very much to be Real."},
    {"key": "peter", "title": "The Tale of Peter Rabbit", "author": "Beatrix Potter", "gid": 14838, "check": "peter rabbit",
     "blurb": "A naughty rabbit, a vegetable garden and Mr. McGregor."},
    {"key": "justso", "title": "Just So Stories", "author": "Rudyard Kipling", "gid": 2781, "check": "just so",
     "blurb": "How the whale got his throat, the camel his hump and more."},
    {"key": "holmes", "title": "A Scandal in Bohemia", "author": "Arthur Conan Doyle", "gid": 1661, "check": "sherlock",
     "start": r"(?:[IVX]+\.\s*)?A SCANDAL IN BOHEMIA", "end": r"(?:[IVX]+\.\s*)?THE RED-HEADED LEAGUE",
     "blurb": "The first Sherlock Holmes short story, and the woman who outwits him."},
    {"key": "alice", "title": "Alice's Adventures in Wonderland", "author": "Lewis Carroll", "gid": 11, "check": "alice",
     "blurb": "Down the rabbit hole, with a cat who grins."},
    {"key": "carol", "title": "A Christmas Carol", "author": "Charles Dickens", "gid": 46, "check": "christmas carol",
     "blurb": "Scrooge, three ghosts and one long Christmas Eve.", "month": 12},
    {"key": "frankenstein", "title": "Frankenstein", "author": "Mary Shelley", "gid": 84, "check": "frankenstein",
     "blurb": "A young scientist builds a living creature, then runs from what he made."},
    {"key": "leagues", "title": "Twenty Thousand Leagues Under the Seas", "author": "Jules Verne, translated by F. P. Walter", "gid": 2488, "check": "twenty thousand",
     "blurb": "Captain Nemo, the submarine Nautilus and a voyage around the world underwater."},
    {"key": "japanese", "title": "Japanese Fairy Tales", "author": "Yei Theodora Ozaki", "gid": 4018, "check": "japanese fairy",
     "blurb": "Momotaro the Peach Boy, the tongue-cut sparrow and other old tales from Japan."},
    {"key": "oz", "title": "The Wonderful Wizard of Oz", "author": "L. Frank Baum", "gid": 55, "check": "wizard of oz",
     "blurb": "A cyclone, a yellow brick road and three friends who want something from the Wizard."},
]

# The poems are fetched word for word from Wikisource, never typed in. Each one is found by an
# exact-phrase search for its first line, and kept only if the page names the poet and the
# title (or a short alias) and the poem text really starts with that first line.
WIKISOURCE = os.environ.get("WIKISOURCE_URL", "https://en.wikisource.org/w/api.php")
POEMS = [
    # title, poet, surname to check, first line (used only to find and check the poem), title aliases
    ("Stopping by Woods on a Snowy Evening", "Robert Frost", "frost", "Whose woods these are I think I know", ()),
    ("The Road Not Taken", "Robert Frost", "frost", "Two roads diverged in a yellow wood", ()),
    ("Who Has Seen the Wind?", "Christina Rossetti", "rossetti", "Who has seen the wind", ()),
    ("Hope is the thing with feathers", "Emily Dickinson", "dickinson", "is the thing with feathers", ("hope",)),
    ("My Shadow", "Robert Louis Stevenson", "stevenson", "I have a little shadow that goes in and out with me", ()),
    ("The Owl and the Pussy-cat", "Edward Lear", "lear", "The Owl and the Pussy-cat went to sea", ("owl and the pussy",)),
    ("The Tyger", "William Blake", "blake", "burning bright", ("tyger", "tiger")),
]
POEM_MAX = 4000

_dir = None
_lock = threading.Lock()
_tried = {}          # key -> last download attempt (time), so a failing download is retried once a day at most
_cache = {"v": None, "data": None}


def setup(data_dir):
    global _dir
    _dir = Path(data_dir)


def _norm(t):
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]+", " ", (t or "").lower())).strip()


def _api(params, ua):
    req = urllib.request.Request(WIKISOURCE + "?" + urllib.parse.urlencode(params), headers={"User-Agent": ua, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def _wiki_lines(block):
    """Plain poem text from Wikisource wikitext inside <poem> tags."""
    t = re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>|<!--.*?-->", "", block, flags=re.S)
    t = re.sub(r"\{\{(?:sc|smallcaps|small-caps|small|smaller|larger|nowrap|uc|lc|em|i|u)\|([^{}|]*)\}\}", r"\1", t, flags=re.I)
    for _ in range(5):
        t = re.sub(r"\{\{[^{}]*\}\}", "", t)
    t = re.sub(r"\[\[[^\]|]*\|([^\]]*)\]\]", r"\1", t)
    t = re.sub(r"\[\[([^\]]*)\]\]", r"\1", t)
    t = t.replace("'''", "").replace("''", "")
    t = re.sub(r"<br\s*/?>", "", t, flags=re.I)
    t = re.sub(r"<[^>]+>", "", t)
    t = html.unescape(t).replace("\u00a0", " ")
    lines = []
    for ln in t.split("\n"):
        m = re.match(r"^(:*)(.*)$", ln)
        lines.append("   " * len(m.group(1)) + m.group(2).rstrip())
    return "\n".join(lines).strip("\n")


_FOOTER = re.compile(r"public domain|^\s*this work\b|^\s*(notes?|footnotes|references|see also|about this)\s*$|\blicen[cs]e\b", re.I)


def _html_lines(htm):
    """Plain text, line by line, from a rendered Wikisource page."""
    t = re.sub(r"<(style|script)[^>]*>.*?</\1>", "", htm, flags=re.S | re.I)
    t = re.sub(r'<span[^>]*class="[^"]*pagenum[^"]*"[^>]*>.*?</span>', "", t, flags=re.S | re.I)
    t = re.sub(r"<sup[^>]*>.*?</sup>", "", t, flags=re.S | re.I)
    t = re.sub(r"\s*\n\s*", " ", t)
    t = re.sub(r"\s*<br\s*/?>\s*", "\n", t, flags=re.I)
    t = re.sub(r"</(p|div|h[1-6]|li|tr|table|blockquote)>", "\n\n", t, flags=re.I)
    t = re.sub(r"<[^>]+>", "", t)
    t = html.unescape(t).replace("\u00a0", " ")
    out = [re.sub(r" {2,}", " ", ln).strip() for ln in t.split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out))


def find_poem(poem, ua):
    """{"title", "author", "text", "url"} straight from Wikisource, or None."""
    title, poet, surname, first, aliases = poem
    data = _api({"action": "query", "list": "search", "srsearch": f'"{first}" {surname}', "srlimit": 6, "srnamespace": 0,
                 "format": "json", "formatversion": 2}, ua)
    for hit in ((data.get("query") or {}).get("search")) or []:
        page = str(hit.get("title") or "")
        if not page:
            continue
        try:
            wt = str(((_api({"action": "parse", "page": page, "prop": "wikitext", "format": "json", "formatversion": 2}, ua)
                       .get("parse")) or {}).get("wikitext") or "")
        except Exception:
            continue
        head = _norm(page + " " + wt[:3000])
        if surname not in head:
            continue
        if not any(a in head for a in (_norm(title),) + tuple(_norm(x) for x in aliases)):
            continue
        blocks = re.findall(r"<poem[^>]*>(.*?)</poem>", wt, re.S | re.I)
        text = "\n\n".join(_wiki_lines(b) for b in blocks)
        lines = text.split("\n")
        start = next((i for i, ln in enumerate(lines) if _norm(first) in _norm(ln)), None)
        if start is None:
            # Most Wikisource pages now pull the poem in from scanned pages (<pages .../>), so the
            # wikitext holds no poem. Read the page as Wikisource shows it instead.
            try:
                htm = str(((_api({"action": "parse", "page": page, "prop": "text", "format": "json", "formatversion": 2,
                                  "disablelimitreport": 1, "disableeditsection": 1}, ua).get("parse")) or {}).get("text") or "")
            except Exception:
                continue
            lines = _html_lines(htm).split("\n")
            start = next((i for i, ln in enumerate(lines) if _norm(first) in _norm(ln)), None)
            if start is None:
                continue
            end = next((i for i in range(start + 1, len(lines)) if _FOOTER.search(lines[i])), len(lines))
            lines = lines[:end]
        body = "\n".join(lines[start:]).strip()
        body = re.sub(r"\n{3,}", "\n\n", body)
        if len(body) > POEM_MAX or len(body) < 80:
            continue
        return {"title": title, "author": poet, "text": body,
                "url": "https://en.wikisource.org/wiki/" + urllib.parse.quote(page.replace(" ", "_"))}
    return None


def _fetch_poems(ua):
    found = []
    for poem in POEMS:
        try:
            p = find_poem(poem, ua)
        except Exception:
            p = None
        if p:
            found.append(p)
        else:
            print("offline: poem not found on Wikisource:", poem[0], flush=True)
        time.sleep(1)
    print(f"offline: {len(found)} of {len(POEMS)} poems found", flush=True)
    if len(found) >= 3:
        _dir.mkdir(parents=True, exist_ok=True)
        tmp = _path("poems").with_suffix(".tmp")
        tmp.write_text(json.dumps({"poems": found}, ensure_ascii=False), encoding="utf-8")
        tmp.replace(_path("poems"))


def poems_book():
    """The poems as one book, or None until they have been fetched."""
    try:
        poems = json.loads(_path("poems").read_text(encoding="utf-8"))["poems"] if _dir else None
    except (OSError, ValueError, KeyError):
        poems = None
    if not poems:
        return None
    paras = []
    for p in poems:
        paras.append("## " + p["title"])
        paras.append("\u2014 " + p["author"])
        paras.extend(x.strip("\n") for x in re.split(r"\n\s*\n", p["text"]) if x.strip())
    poets = []
    for p in poems:
        last = p["author"].split()[-1]
        if last not in poets:
            poets.append(last)
    who = ", ".join(poets[:-1]) + " and " + poets[-1] if len(poets) > 1 else poets[0]
    return {"key": "poems", "title": "A Handful of Poems", "author": who,
            "blurb": f"{len(poems)} short poems for a quiet minute.", "paras": paras}


def _paragraphs(text):
    """Joins the hard-wrapped lines of each paragraph; keeps short lines (verse, lists) as they are."""
    out = []
    for block in re.split(r"\n\s*\n", text):
        lines = [ln.rstrip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        if len(lines) > 1 and max(len(ln.strip()) for ln in lines) < 52:
            p = "\n".join(lines)
        else:
            p = " ".join(ln.strip() for ln in lines)
        p = re.sub(r"_([^_\n]+)_", r"\1", p)
        if re.search(r"gutenberg|^(produced by|e-?text prepared|transcriber)", p, re.I):
            continue
        if re.fullmatch(r"[\s*.·]+", p):
            continue
        out.append(p)
    return out


def clean(raw, book):
    """The story text from a Gutenberg plain-text file, or None if it is not the book we expected."""
    text = raw.replace("\r\n", "\n").replace("\r", "\n").lstrip("﻿")
    m = re.search(r"^Title:\s*(.+)$", text[:6000], re.M)
    if not m or book["check"] not in m.group(1).lower():
        return None
    s = re.search(r"^\*{3}\s*START OF (?:THE|THIS) PROJECT GUTENBERG.*$", text, re.M)
    t = re.search(r"^\*{3}\s*END OF (?:THE|THIS) PROJECT GUTENBERG.*$", text, re.M)
    if not s or not t or t.start() <= s.end():
        return None
    body = text[s.end():t.start()]
    body = re.sub(r"\[Illustration[^\]]*\]", "", body, flags=re.S)
    if book.get("start"):
        starts = list(re.finditer(rf"^\s*{book['start']}\s*$", body, re.M))
        piece = None
        for st in reversed(starts):
            en = re.search(rf"^\s*{book['end']}\s*$", body[st.end():], re.M)
            if en and en.start() > 15000:
                piece = body[st.end():st.end() + en.start()]
                break
        if piece is None:
            return None
        body = piece
    paras = _paragraphs(body)
    total = 0
    for i, p in enumerate(paras):
        total += len(p)
        if total > MAX_CHARS:
            paras = paras[:i]
            break
    return paras if len(paras) >= 8 else None


def _path(key):
    return _dir / f"{key}.json"


def _download(book, ua):
    url = SOURCE.format(id=book["gid"])
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "text/plain"})
    with urllib.request.urlopen(req, timeout=20) as r:
        raw = r.read(3_000_000).decode("utf-8", "replace")
    paras = clean(raw, book)
    if not paras:
        return False
    _dir.mkdir(parents=True, exist_ok=True)
    tmp = _path(book["key"]).with_suffix(".tmp")
    tmp.write_text(json.dumps({"paras": paras}, ensure_ascii=False), encoding="utf-8")
    tmp.replace(_path(book["key"]))
    return True


def fetch_missing(ua):
    """Downloads any book not saved yet. Each one is tried at most once a day. Safe to call often."""
    if _dir is None:
        return
    with _lock:
        for book in BOOKS:
            if _path(book["key"]).exists() or time.time() - _tried.get(book["key"], 0) < 86400:
                continue
            _tried[book["key"]] = time.time()
            try:
                _download(book, ua)
            except Exception:
                pass
            time.sleep(2)    # gentle: one file at a time
        if not _path("poems").exists() and time.time() - _tried.get("poems", 0) >= 86400:
            _tried["poems"] = time.time()
            try:
                _fetch_poems(ua)
            except Exception:
                pass


def start(data_dir, ua):
    setup(data_dir)
    threading.Thread(target=fetch_missing, args=(ua,), daemon=True).start()


def shelf():
    """Every book that is ready, poems first: [{"key", "title", "author", "blurb", "paras"}]."""
    books = [b for b in (poems_book(),) if b]
    for b in BOOKS:
        try:
            paras = json.loads(_path(b["key"]).read_text(encoding="utf-8"))["paras"] if _dir else None
        except (OSError, ValueError, KeyError):
            paras = None
        if paras:
            books.append({"key": b["key"], "title": b["title"], "author": b["author"], "blurb": b["blurb"], "paras": paras})
    return books


def shelf_json():
    """(version, json text) for the whole shelf. The version changes when a book is added."""
    books = shelf()
    sig = ",".join(b["key"] + ":" + str(len(b["paras"])) for b in books)
    if _cache["v"] != sig:
        body = json.dumps({"books": books}, ensure_ascii=False, separators=(",", ":"))
        _cache.update(v=sig, data=(hashlib.sha256(body.encode()).hexdigest()[:10], body))
    return _cache["data"]


def todays_pick(books, day_number, month=None):
    """Rotates through the shelf, one book a day, the same for everyone. A book with a "month"
    (A Christmas Carol in December) is the pick all through that month."""
    if not books:
        return None
    if month:
        seasonal = {b["key"] for b in BOOKS if b.get("month") == month}
        for b in books:
            if b["key"] in seasonal:
                return b
    return books[day_number % len(books)]
