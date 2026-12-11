"""
Plain daily totals for the admin page: how many homepage visits and how many
searches (per tab) each day. That is all.

Privacy rules:
- No IP addresses, no search words, no browser details, no cookies or codes
  that tell visitors apart. Only one number per kind per day goes to disk.
- Bots, the search tests and any browser with the "Don't count me" flag are
  left out. (The tests call the search code directly and never pass through
  the web handler, so they can't be counted.)
- About 400 days are kept, then the oldest day is dropped.
"""
import datetime as dt
import json
import threading
import time
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    _TZ = ZoneInfo("America/New_York")      # days run midnight to midnight, Eastern time
except Exception:
    _TZ = None

KEEP_DAYS = 400
TABS = ["all", "images", "videos", "audio", "news", "books", "scholar", "teach"]
TAB_LABELS = {"all": "All", "images": "Images", "videos": "Videos", "audio": "Audio", "news": "News",
              "books": "Books", "scholar": "Scholar", "teach": "Teachers"}
NOCOUNT_COOKIE = "nocount"

_path = None
_days = {}
_lock = threading.Lock()
_dirty = False


def today():
    return (dt.datetime.now(_TZ) if _TZ else dt.datetime.now()).date().isoformat()


def start(path):
    """Load the saved totals and save changes once a minute."""
    global _path, _days
    _path = Path(path)
    try:
        data = json.loads(_path.read_text())
        _days = {k: v for k, v in data.get("days", {}).items() if isinstance(v, dict)}
    except (OSError, ValueError, AttributeError):
        _days = {}
    threading.Thread(target=_saver, daemon=True).start()


def _saver():
    while True:
        time.sleep(60)
        flush()


def flush():
    global _dirty
    if not _path:
        return
    with _lock:
        if not _dirty:
            return
        cut = (dt.date.fromisoformat(today()) - dt.timedelta(days=KEEP_DAYS)).isoformat()
        for d in [d for d in _days if d < cut]:
            del _days[d]
        data = json.dumps({"note": "Daily totals only. No IPs, search words, browser details or visitor codes.", "days": _days},
                          separators=(",", ":"))
        _dirty = False
    try:
        _path.parent.mkdir(parents=True, exist_ok=True)
        tmp = _path.with_suffix(".tmp")
        tmp.write_text(data)
        tmp.replace(_path)
    except OSError:
        pass


def add(kind, tab="", school=False):
    """kind is "home" or "search". tab is the search tab. Nothing else is kept."""
    global _dirty
    if kind not in ("home", "search"):
        return
    with _lock:
        day = _days.setdefault(today(), {})
        day[kind] = day.get(kind, 0) + 1
        if kind == "search":
            t = tab if tab in TABS else "all"
            tabs = day.setdefault("tabs", {})
            tabs[t] = tabs.get(t, 0) + 1
            if school:
                day["school"] = day.get("school", 0) + 1
        _dirty = True


def days(n):
    """The last n days, newest first, as (date, totals) with zeros for quiet days."""
    end = dt.date.fromisoformat(today())
    with _lock:
        return [((end - dt.timedelta(days=i)).isoformat(), json.loads(json.dumps(_days.get((end - dt.timedelta(days=i)).isoformat(), {}))))
                for i in range(n)]


def total(n=None):
    """Sum of the last n days (all saved days when n is None)."""
    if n is None:
        with _lock:
            rows = list(_days.values())
        since = min(_days) if _days else ""
    else:
        rows = [r for _, r in days(n)]
        since = ""
    out = {"home": 0, "search": 0, "school": 0, "tabs": {}}
    for r in rows:
        out["home"] += r.get("home", 0)
        out["search"] += r.get("search", 0)
        out["school"] += r.get("school", 0)
        for t, c in (r.get("tabs") or {}).items():
            out["tabs"][t] = out["tabs"].get(t, 0) + c
    out["since"] = since
    return out


def tab_text(tabs):
    parts = [f"{TAB_LABELS[t]} {tabs[t]:,}" for t in TABS if tabs.get(t)]
    return ", ".join(parts) or "none"
