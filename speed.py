"""
How fast each source answers, for the admin "Source speed" table.

Only timings are kept: which source, how long it took, whether it was a
cache hit, ran past its time limit or failed. No search words, no addresses,
nothing about visitors. Days run midnight to midnight, Eastern time, and the
last 7 days are kept in data/speed.json.
"""
import datetime as dt
import json
import threading
import time
from pathlib import Path

try:
    from zoneinfo import ZoneInfo
    _TZ = ZoneInfo("America/New_York")
except Exception:
    _TZ = None

KEEP_DAYS = 7
SAMPLES = 300           # the latest timings kept per source per day, enough for a fair median
_path = None
_days = {}              # day -> source -> {"n", "hits", "slow", "err", "ms": [...]}
_lock = threading.Lock()
_dirty = False


def today():
    return (dt.datetime.now(_TZ) if _TZ else dt.datetime.now()).date().isoformat()


def start(path):
    global _path, _days
    _path = Path(path)
    try:
        _days = {k: v for k, v in json.loads(_path.read_text()).get("days", {}).items() if isinstance(v, dict)}
    except (OSError, ValueError, AttributeError):
        _days = {}
    threading.Thread(target=_saver, daemon=True).start()


def _saver():
    while True:
        time.sleep(300)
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
        data = json.dumps({"note": "Source timings only. No search words or visitor details.", "days": _days}, separators=(",", ":"))
        _dirty = False
    try:
        _path.parent.mkdir(parents=True, exist_ok=True)
        tmp = _path.with_suffix(".tmp")
        tmp.write_text(data)
        tmp.replace(_path)
    except OSError:
        pass


def _row(source):
    day = _days.setdefault(today(), {})
    return day.setdefault(source[:60], {"n": 0, "hits": 0, "slow": 0, "err": 0, "rest": 0, "ms": []})


def _clock():
    return (dt.datetime.now(_TZ) if _TZ else dt.datetime.now()).strftime("%-I:%M %p")


def record(source, seconds, hit=False, err=False, rest=False, reason=""):
    """One call to a source. A cache hit has no timing worth keeping. rest = Wysp itself skipped the
    source because it is resting after being told to slow down (not a new error). reason = why it failed,
    such as "HTTP 429" (never search words)."""
    global _dirty
    with _lock:
        r = _row(source)
        r["n"] += 1
        if rest:
            r["rest"] = r.get("rest", 0) + 1
            r["rest_why"] = reason[:160]
        elif hit:
            r["hits"] += 1
        else:
            if err:
                r["err"] += 1
                r["why"] = f"{reason[:160] or 'failed'} (last at {_clock()})"
                kinds = r.setdefault("kinds", {})
                k = (reason or "failed").split(":")[0][:40]
                kinds[k] = kinds.get(k, 0) + 1
            r["ms"].append(int(seconds * 1000))
            if len(r["ms"]) > SAMPLES:
                del r["ms"][: len(r["ms"]) - SAMPLES]
        _dirty = True


def over_limit(source):
    """The page stopped waiting for this source (it may still finish later and fill the cache)."""
    global _dirty
    with _lock:
        _row(source)["slow"] += 1
        _dirty = True


def _pct(ms, p):
    if not ms:
        return 0
    s = sorted(ms)
    return s[min(len(s) - 1, int(len(s) * p))]


def table(days=1):
    """Rows for the admin page, slowest first: name, calls, cache hits, median ms, slowest-tenth ms, over limit, errors."""
    end = dt.date.fromisoformat(today())
    want = {(end - dt.timedelta(days=i)).isoformat() for i in range(days)}
    agg = {}
    with _lock:
        for d, srcs in _days.items():
            if d not in want:
                continue
            for name, r in srcs.items():
                a = agg.setdefault(name, {"n": 0, "hits": 0, "slow": 0, "err": 0, "rest": 0, "ms": [], "kinds": {}, "why": "", "rest_why": "", "d": ""})
                for k in ("n", "hits", "slow", "err", "rest"):
                    a[k] += r.get(k, 0)
                a["ms"] += r.get("ms", [])
                for k, c in (r.get("kinds") or {}).items():
                    a["kinds"][k] = a["kinds"].get(k, 0) + c
                if d >= a["d"]:          # the newest day's last reasons
                    a["d"] = d
                    a["why"] = r.get("why", a["why"]) or a["why"]
                    a["rest_why"] = r.get("rest_why", a["rest_why"]) or a["rest_why"]
    rows = [{"name": n, "calls": a["n"], "hits": a["hits"], "median": _pct(a["ms"], 0.5), "p90": _pct(a["ms"], 0.9),
             "slow": a["slow"], "err": a["err"], "rest": a["rest"], "why": a["why"], "rest_why": a["rest_why"],
             "kinds": sorted(a["kinds"].items(), key=lambda kv: -kv[1])} for n, a in agg.items()]
    rows.sort(key=lambda r: (-r["p90"], r["name"]))
    return rows
