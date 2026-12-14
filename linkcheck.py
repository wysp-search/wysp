"""Dead link check for Wysp's own hand-picked lists.

Once a month the server visits every address we chose by hand: the official-site list, the teacher
sites, the school picks, the "Did you know?" sources and WyspBot's crawl seeds. A page that is gone
(404/410), can't be reached, or now sends visitors to a different site is listed in admin. A problem
is listed only after two checks a day apart, so a site that was briefly down isn't flagged.
Nothing is changed or removed on its own: a person reads the list and fixes it.

Only our own addresses are visited. No search words or visitor details are involved.
"""
import json
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

STATE_NAME = "linkcheck.json"
EVERY_DAYS = 30
PAUSE = 1.0          # seconds between requests
_lock = threading.Lock()


# A signed-out visit to Gmail, Google Docs or Outlook is sent to the sign-in page: that's the site working.
SIGN_IN_HOSTS = {"accounts.google.com", "login.live.com", "login.microsoftonline.com", "signin.aws.amazon.com", "appleid.apple.com"}


def _host(url):
    h = (urllib.parse.urlsplit(url).hostname or "").lower()
    return h[4:] if h.startswith("www.") else h


def check(url, ua, timeout=15):
    """(status, code, final_url). status: ok, moved, gone, down, unsure (blocked us or rate-limited)."""
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, method=method, headers={"User-Agent": ua, "Accept": "text/html,*/*;q=0.5"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                final = r.geturl()
                if method == "GET":
                    r.read(2048)
                a, b = _host(url), _host(final)
                moved = a != b and not (b.endswith("." + a) or a.endswith("." + b)) and b not in SIGN_IN_HOSTS
                return ("moved" if moved else "ok"), r.status, final
        except urllib.error.HTTPError as ex:
            if ex.code in (405, 501) and method == "HEAD":
                continue                       # some sites refuse HEAD; try a normal visit
            if ex.code in (404, 410):
                if method == "HEAD":
                    continue                   # double-check with a normal visit before calling it gone
                return "gone", ex.code, url
            if ex.code in (401, 403, 405, 417, 429, 503) or ex.code == 400:     # 405/417: refused a robot
                if method == "HEAD":
                    continue
                return "unsure", ex.code, url  # a bot check or a rate limit: says nothing about the page
            if method == "HEAD":
                continue
            return "down", ex.code, url
        except Exception as ex:
            if method == "HEAD":
                continue
            if isinstance(ex, TimeoutError) or "timed out" in str(ex):
                return "unsure", "timed out", url   # busy, or ignoring robots: says nothing about the page
            return "down", type(ex).__name__, url
    return "down", "", url


def read_state(data_dir):
    try:
        d = json.loads((Path(data_dir) / STATE_NAME).read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(data_dir, st):
    p = Path(data_dir) / STATE_NAME
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, indent=1))
    tmp.replace(p)


def run(lists, data_dir, ua, only=None, log=print):
    """lists: [(url, where)]. only: the urls to check this time (None = all)."""
    if not _lock.acquire(blocking=False):
        return None
    try:
        st = read_state(data_dir)
        rows = st.get("rows", {})
        where = {}
        for url, w in lists:
            if url.startswith(("http://", "https://")):
                where.setdefault(url, [])
                if w not in where[url]:
                    where[url].append(w)
        todo = [u for u in where if only is None or u in only]
        for u in todo:
            status, code, final = check(u, ua)
            old = rows.get(u, {})
            bad = status in ("gone", "down", "moved")
            same = bad and old.get("status") == status
            rows[u] = {"where": where[u], "status": status, "code": code, "final": final if status == "moved" else "",
                       "fails": (old.get("fails", 0) + 1 if same else 1) if bad else 0, "t": time.time()}
            time.sleep(PAUSE)
        rows = {u: r for u, r in rows.items() if u in where}       # forget addresses no longer on any list
        if only is None:
            st["last_full"] = time.time()
        st["rows"] = rows
        _save(data_dir, st)
        n_bad = sum(1 for r in rows.values() if r["fails"] >= 2)
        log(f"linkcheck: checked {len(todo)} addresses, {n_bad} confirmed problems")
        return st
    finally:
        _lock.release()


def due(data_dir):
    """What to check now: ('all', None), ('recheck', urls) or (None, None)."""
    st = read_state(data_dir)
    if time.time() - st.get("last_full", 0) > EVERY_DAYS * 86400:
        return "all", None
    again = {u for u, r in st.get("rows", {}).items() if r.get("fails") == 1 and time.time() - r.get("t", 0) > 86400}
    return ("recheck", again) if again else (None, None)


UNSURE_CODES = {400, 401, 403, 405, 417, 429, 503, "timed out", "TimeoutError"}


def problems(data_dir, current=None):
    """Confirmed problems (failed twice in a row, a day or more apart), worst first. current: the addresses on
    our lists now; results for addresses we've since replaced aren't shown. Refusals and timeouts saved by an
    older check (before they counted as "unsure": a bot check says nothing about the page) aren't shown either."""
    st = read_state(data_dir)
    order = {"gone": 0, "down": 1, "moved": 2}
    rows = [(u, r) for u, r in st.get("rows", {}).items() if r.get("fails", 0) >= 2
            and (current is None or u in current) and not (r.get("status") == "down" and r.get("code") in UNSURE_CODES)]
    return sorted(rows, key=lambda ur: (order.get(ur[1]["status"], 9), ur[0])), st


def describe(status, code, final):
    if status == "gone":
        return f"page is gone ({code})"
    if status == "moved":
        return f"now sends visitors to {_host(final)}"
    return f"couldn't be reached ({code})" if code else "couldn't be reached"
