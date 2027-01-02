"""Instant answers and extra tabs. No AI: every answer is worked out by plain code
or read from an open public source, and each one names its source.

- Calculator and unit converter: worked out here, nothing leaves the server.
- Dictionary: Wiktionary.          - Weather: the US National Weather Service.
- Books: Open Library.             - Scholar: OpenAlex.
- News: RSS feeds from public-interest newsrooms (listed in config.json).
- Facts for the Wikipedia panel: Wikidata.
"""
import ast
import concurrent.futures as cf
import datetime as dt
import html
import json
import math
import operator
import os
import re
import sys
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

from bytecache import MB, ByteCache

TIMEOUT = 5
_cache, _lock = ByteCache(60 * MB), threading.Lock()


def _cached(key, ttl, fn, short=None):
    """fn's answer, kept for ttl seconds. With short=(seconds, test), an answer that test finds incomplete
    (a page didn't load) is kept only that long, so one slow moment isn't remembered all day."""
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] > now:
            return hit[1]
    val = fn()
    if short and short[1](val):
        ttl = short[0]
    with _lock:
        if len(_cache) > 5000:
            for k in [k for k, v in _cache.items() if v[0] <= now] or list(_cache)[:1000]:
                _cache.pop(k, None)
        _cache[key] = (now + ttl, val)
    return val


def _get(url, ua, accept="application/json", limit=4_000_000, timeout=None):
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": accept})
    with urllib.request.urlopen(req, timeout=timeout or TIMEOUT) as r:
        return r.read(limit)


class WikiBusy(RuntimeError):
    """Wikipedia (or a sister project) answered, but only to say it couldn't search just now."""


_WIKI_BUSY = re.compile(r"^(?:cirrussearch-|internal_api_error|ratelimited|maxlag|readonly|failed-)")


def wiki_checked(data):
    """Wikipedia's API reports "too busy" with a normal HTTP 200 and an "error" part. Read as "no results", that was
    kept in the cache, so a search could miss its own article for hours (Jan 2, 2027: "jane goodall")."""
    err = data.get("error") if isinstance(data, dict) else None
    if isinstance(err, dict) and _WIKI_BUSY.match(str(err.get("code", ""))):
        raise WikiBusy(f"Wikipedia was busy ({str(err['code'])[:60]})")
    return data


def _json(url, ua, timeout=None):
    return wiki_checked(json.loads(_get(url, ua, timeout=timeout).decode("utf-8", "replace")))


def _strip(s):
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s or "")).split())


# --------------------------------------------------------- calculator ----
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Mod: operator.mod, ast.FloorDiv: operator.floordiv, ast.Pow: operator.pow,
        ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {"sqrt": math.sqrt, "sin": lambda x: math.sin(math.radians(x)), "cos": lambda x: math.cos(math.radians(x)),
          "tan": lambda x: math.tan(math.radians(x)), "log": math.log10, "ln": math.log, "abs": abs,
          "round": round, "floor": math.floor, "ceil": math.ceil, "exp": math.exp}
_CONSTS = {"pi": math.pi, "e": math.e}


def _eval(node):
    if isinstance(node, ast.Expression):
        return _eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        a, b = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and (abs(b) > 1000 or abs(a) > 1e6):
            raise ValueError("too big")
        return _OPS[type(node.op)](a, b)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and len(node.args) == 1:
        return _FUNCS[node.func.id](_eval(node.args[0]))
    if isinstance(node, ast.Name) and node.id in _CONSTS:
        return _CONSTS[node.id]
    raise ValueError("not allowed")


def _fmt(x):
    if isinstance(x, float):
        if x != x or x in (float("inf"), float("-inf")):
            raise ValueError("no number")
        if abs(x) >= 1e15 or (0 < abs(x) < 1e-6):
            return f"{x:.6g}"
        x = round(x, 10)
        if x == int(x):
            return f"{int(x):,}"
        return f"{x:,.10f}".rstrip("0").rstrip(".")
    return f"{x:,}"


def calculate(q):
    """'2+2', '15% of 80', 'sqrt(144)', 'what is 7*6' -> (expression, answer) or None."""
    s = q.lower().strip().rstrip("=?").strip()
    s = re.sub(r"^(what is|what's|whats|calculate|calc|compute|solve|how much is)\s+", "", s)
    m = re.fullmatch(r"(half|a third|one third|a quarter|one quarter|a fourth|double|twice|triple)\s+(?:of\s+)?([\d.,]+)", s)
    if m:
        f = {"half": 0.5, "a third": 1 / 3, "one third": 1 / 3, "a quarter": 0.25, "one quarter": 0.25, "a fourth": 0.25,
             "double": 2, "twice": 2, "triple": 3}[m.group(1)]
        return f"{m.group(1)} of {m.group(2)}" if f < 1 else f"{m.group(1)} {m.group(2)}", _fmt(f * float(m.group(2).replace(",", "")))
    words = {"times": "*", "multiplied by": "*", "divided by": "/", "over": "/", "plus": "+", "minus": "-",
             "squared": "^2", "cubed": "^3", "to the power of": "^"}
    if re.search(r"\d", s) and re.fullmatch(r"[\d\s.,+\-*/^%()]*(?:(?:times|multiplied by|divided by|over|plus|minus|squared|cubed|to the power of)[\d\s.,+\-*/^%()]*)+", s):
        for w, op in words.items():
            s = re.sub(rf"\s*\b{w}\b\s*", f" {op} ", s)
        s = " ".join(s.split())
    m = re.fullmatch(r"([\d.,]+)\s*%\s*of\s*([\d.,]+)", s)
    if m:
        a, b = (float(x.replace(",", "")) for x in m.groups())
        return f"{m.group(1)}% of {m.group(2)}", _fmt(a / 100 * b)
    if not re.fullmatch(r"[\d\s.,+\-*/^%()×÷x]+|.*\b(sqrt|sin|cos|tan|log|ln|abs|round|floor|ceil|exp|pi)\b.*", s):
        return None
    if not re.search(r"\d|pi", s) or not re.search(r"[+\-*/^%×÷x(]", s.replace(" ", "")):
        return None
    if re.search(r"[a-wyz]", re.sub(r"\b(sqrt|sin|cos|tan|log|ln|abs|round|floor|ceil|exp|pi|e)\b", "", s)):
        return None
    expr = s.replace("×", "*").replace("÷", "/").replace("^", "**").replace(",", "")
    expr = re.sub(r"(?<=[\d)\s])x(?=[\s\d(])", "*", expr)
    expr = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"(\1/100)", expr)
    if len(expr) > 120:
        return None
    try:
        val = _eval(ast.parse(expr, mode="eval"))
        return s, _fmt(val)
    except Exception:
        return None


# ----------------------------------------------------- unit converter ----
# Each unit: (dimension, factor to the base unit). Base units: m, kg, l, s, m2, km/h, byte.
_U = {}


def _add(dim, factor, *names):
    for n in names:
        _U[n] = (dim, factor)


_add("len", 1, "m", "meter", "meters", "metre", "metres")
_add("len", 1000, "km", "kilometer", "kilometers", "kilometre", "kilometres")
_add("len", 0.01, "cm", "centimeter", "centimeters")
_add("len", 0.001, "mm", "millimeter", "millimeters")
_add("len", 1609.344, "mi", "mile", "miles")
_add("len", 0.9144, "yd", "yard", "yards")
_add("len", 0.3048, "ft", "foot", "feet")
_add("len", 0.0254, "in", "inch", "inches")
_add("len", 1852, "nmi", "nautical mile", "nautical miles")
_add("mass", 1, "kg", "kilogram", "kilograms", "kilo", "kilos")
_add("mass", 0.001, "g", "gram", "grams")
_add("mass", 1e-6, "mg", "milligram", "milligrams")
_add("mass", 0.45359237, "lb", "lbs", "pound", "pounds")
_add("mass", 0.028349523125, "oz", "ounce", "ounces")
_add("mass", 6.35029318, "st", "stone", "stones")
_add("mass", 1000, "t", "tonne", "tonnes", "metric ton", "metric tons")
_add("mass", 907.18474, "ton", "tons", "short ton")
_add("vol", 1, "l", "liter", "liters", "litre", "litres")
_add("vol", 0.001, "ml", "milliliter", "milliliters", "millilitre", "millilitres")
_add("vol", 3.785411784, "gal", "gallon", "gallons")
_add("vol", 0.946352946, "qt", "quart", "quarts")
_add("vol", 0.473176473, "pt", "pint", "pints")
_add("vol", 0.2365882365, "cup", "cups")
_add("vol", 0.0295735296, "fl oz", "fluid ounce", "fluid ounces")
_add("vol", 0.0147867648, "tbsp", "tablespoon", "tablespoons")
_add("vol", 0.00492892159, "tsp", "teaspoon", "teaspoons")
_add("time", 1, "s", "sec", "second", "seconds")
_add("time", 60, "min", "minute", "minutes")
_add("time", 3600, "h", "hr", "hour", "hours")
_add("time", 86400, "day", "days")
_add("time", 604800, "week", "weeks")
_add("time", 31557600, "year", "years")
_add("area", 1, "m2", "square meter", "square meters", "sq m")
_add("area", 1e6, "km2", "square kilometer", "square kilometers", "sq km")
_add("area", 2589988.110336, "sq mi", "square mile", "square miles")
_add("area", 0.09290304, "sq ft", "square foot", "square feet")
_add("area", 4046.8564224, "acre", "acres")
_add("area", 10000, "ha", "hectare", "hectares")
_add("speed", 1, "km/h", "kph", "kmh", "kilometers per hour")
_add("speed", 1.609344, "mph", "miles per hour")
_add("speed", 3.6, "m/s", "meters per second")
_add("speed", 1.852, "knot", "knots", "kn")
_add("data", 1, "byte", "bytes", "b")
_add("data", 1e3, "kb", "kilobyte", "kilobytes")
_add("data", 1e6, "mb", "megabyte", "megabytes")
_add("data", 1e9, "gb", "gigabyte", "gigabytes")
_add("data", 1e12, "tb", "terabyte", "terabytes")
_TEMP = {"c": "C", "celsius": "C", "°c": "C", "f": "F", "fahrenheit": "F", "°f": "F", "k": "K", "kelvin": "K"}
_UNIT_RE = "|".join(sorted((re.escape(u) for u in list(_U) + list(_TEMP)), key=len, reverse=True))
_CONV = re.compile(rf"^(?:convert\s+)?(-?[\d.,]+)\s*({_UNIT_RE})\s+(?:to|in|into|=)\s+({_UNIT_RE})\??$", re.I)


_HOWMANY = re.compile(rf"^how many\s+({_UNIT_RE})\s+(?:are\s+)?(?:in|per)\s+(?:a|an|one|1)?\s*({_UNIT_RE})\??$", re.I)
_FEET_IN = re.compile(rf"^(\d+)\s*(?:feet|foot|ft|')\s*,?\s*(\d+(?:\.\d+)?)\s*(?:inches|inch|in|\")\s+(?:to|in|into)\s+({_UNIT_RE})\??$", re.I)


def convert(q):
    """'5 km to miles', '100 f in c', 'how many feet in a mile', '5 feet 6 inches in cm' -> (question, answer) or None."""
    s = " ".join(q.lower().split())
    m = _HOWMANY.match(s)
    if m:
        got = convert(f"1 {m.group(2)} in {m.group(1)}")
        return (f"1 {m.group(2)}", got[1]) if got else None
    m = _FEET_IN.match(s)
    if m and m.group(3) in _U and _U[m.group(3)][0] == "len":
        metres = int(m.group(1)) * 0.3048 + float(m.group(2)) * 0.0254
        return f"{m.group(1)} ft {_fmt(float(m.group(2)))} in", f"{_fmt(float(f'{metres / _U[m.group(3)][1]:.4g}'))} {m.group(3)}"
    m = _CONV.match(s)
    if not m:
        return None
    try:
        n = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    a, b = m.group(2), m.group(3)
    # "how many ounces in a cup": plain "ounces" next to a volume means fluid ounces.
    _floz = {"oz": "fl oz", "ounce": "fluid ounce", "ounces": "fluid ounces"}
    if a in _floz and b in _U and _U[b][0] == "vol":
        a = _floz[a]
    if b in _floz and a in _U and _U[a][0] == "vol":
        b = _floz[b]
    if a in _TEMP and b in _TEMP:
        ta, tb = _TEMP[a], _TEMP[b]
        k = {"C": n + 273.15, "F": (n - 32) * 5 / 9 + 273.15, "K": n}[ta]
        out = {"C": k - 273.15, "F": (k - 273.15) * 9 / 5 + 32, "K": k}[tb]
        return f"{_fmt(n)} °{ta}", f"{round(out, 2):g} {'K' if tb == 'K' else '°' + tb}"
    if a in _U and b in _U and _U[a][0] == _U[b][0]:
        out = n * _U[a][1] / _U[b][1]
        out = float(f"{out:.6g}")
        return f"{_fmt(n)} {a}", f"{_fmt(out)} {b}"
    return None


# The live converter's menus: (kind, label, [(unit, name), ...]). Factors come from _U above.
UNIT_MENU = [
    ("len", "Length", [("km", "Kilometers"), ("m", "Meters"), ("cm", "Centimeters"), ("mm", "Millimeters"), ("mi", "Miles"),
                       ("yd", "Yards"), ("ft", "Feet"), ("in", "Inches"), ("nmi", "Nautical miles")]),
    ("mass", "Weight", [("kg", "Kilograms"), ("g", "Grams"), ("mg", "Milligrams"), ("lb", "Pounds"), ("oz", "Ounces"),
                        ("st", "Stone"), ("t", "Metric tons"), ("ton", "US tons")]),
    ("temp", "Temperature", [("C", "Celsius"), ("F", "Fahrenheit"), ("K", "Kelvin")]),
    ("vol", "Volume", [("l", "Liters"), ("ml", "Milliliters"), ("gal", "US gallons"), ("qt", "US quarts"), ("pt", "US pints"),
                       ("cup", "US cups"), ("fl oz", "US fluid ounces"), ("tbsp", "Tablespoons"), ("tsp", "Teaspoons")]),
    ("speed", "Speed", [("km/h", "Kilometers per hour"), ("mph", "Miles per hour"), ("m/s", "Meters per second"), ("knot", "Knots")]),
    ("area", "Area", [("m2", "Square meters"), ("km2", "Square kilometers"), ("sq mi", "Square miles"), ("sq ft", "Square feet"),
                      ("acre", "Acres"), ("ha", "Hectares")]),
    ("time", "Time", [("s", "Seconds"), ("min", "Minutes"), ("h", "Hours"), ("day", "Days"), ("week", "Weeks"), ("year", "Years")]),
    ("data", "Data", [("byte", "Bytes"), ("kb", "Kilobytes"), ("mb", "Megabytes"), ("gb", "Gigabytes"), ("tb", "Terabytes")]),
]


def unit_catalog():
    """For the page: {kind: {"label":..., "units": [[unit, name, factor], ...]}}; temperature has no factors."""
    return {k: {"label": lbl, "units": [[u, n, _U[u][1] if k != "temp" else 0] for u, n in units]} for k, lbl, units in UNIT_MENU}


def menu_unit(alias):
    """The converter's own unit for anything a search may say ("miles" -> "mi", "°f" -> "F")."""
    if alias in _TEMP:
        return "temp", _TEMP[alias]
    if alias not in _U:
        return None, None
    dim, f = _U[alias]
    for k, _, units in UNIT_MENU:
        for u, _n in units:
            if k == dim and _U[u][1] == f:
                return k, u
    return None, None


def convert_parts(q):
    """(kind, number, from_unit, to_unit) in the converter's own units, or None."""
    s = " ".join(q.lower().split())
    m = _HOWMANY.match(s)
    if m:
        s = f"1 {m.group(2)} in {m.group(1)}"
    m = _CONV.match(s)
    if not m:
        return None
    try:
        n = float(m.group(1).replace(",", ""))
    except ValueError:
        return None
    ka, a = menu_unit(m.group(2))
    kb, b = menu_unit(m.group(3))
    if not ka or ka != kb:
        return None
    return ka, n, a, b


# ---------------------------------------------------------- dictionary ----
_DEFINE = re.compile(r"^(?:define|definition of|meaning of|what does)\s+([a-z][a-z' -]{0,40}?)(?:\s+mean)?\??$|^([a-z][a-z'-]{0,40})\s+(?:meaning|definition|define)$", re.I)


def define_word(q):
    m = _DEFINE.match(" ".join(q.split()))
    return (m.group(1) or m.group(2)).strip().lower() if m else None


# Wiktionary lists spellings and forms as if they were meanings ("Alternative letter-case form of Delta").
# Those are skipped so Word of the day shows what the word means.
FORM_OF = re.compile(r"^(?:\(.*?\)\s*)?(?:(?:an?|the)\s+)?(?:alternative|archaic|obsolete|dated|nonstandard|rare|eye dialect|informal)?\s*"
                     r"(?:letter-case|spelling|form|case form|capitali[sz]ation|plural|singular|abbreviation|initialism|acronym|"
                     r"misspelling|clipping|contraction|synonym|diminutive|comparative|superlative|past tense|present participle|"
                     r"past participle|third-person|inflection|romani[sz]ation|ellipsis)\b.*\bof\b", re.I)


def word_def_ok(text):
    t = text.strip()
    return len(t) >= 12 and not FORM_OF.search(t) and not re.search(r"(?i)\bletter-case\b|\bform of\b", t)


def dictionary(word, ua):
    base = os.environ.get("WIKTIONARY_URL", "https://en.wiktionary.org/api/rest_v1/page/definition/")

    def wiktionary():
        data = {}
        for w in dict.fromkeys((word, word.capitalize())):
            try:
                data = _json(base + urllib.parse.quote(w), ua)
            except urllib.error.HTTPError as ex:
                if ex.code != 404:
                    raise
                continue
            if data.get("en"):
                break
        def build(strict):
            out = []
            for entry in data.get("en", []):
                defs = [d for d in (_strip(d.get("definition")) for d in entry.get("definitions", [])) if d and (not strict or word_def_ok(d))][:3]
                if defs:
                    out.append({"pos": entry.get("partOfSpeech", ""), "defs": defs})
            return out[:3]
        # Real meanings first; "Plural of mouse" still shows for "mice", where it's all there is.
        return build(True) or build(False)

    def free_dictionary():
        # dictionaryapi.dev: free, no key, built from Wiktionary.
        fb = os.environ.get("FREEDICT_URL", "https://api.dictionaryapi.dev/api/v2/entries/en/")
        try:
            data = _json(fb + urllib.parse.quote(word), ua, timeout=4)
        except Exception:
            return []
        out = []
        for entry in (data if isinstance(data, list) else [])[:1]:
            for mn in entry.get("meanings", [])[:3]:
                defs = [str(d.get("definition", "")).strip() for d in mn.get("definitions", [])]
                defs = ([d for d in defs if d and word_def_ok(d)] or [d for d in defs if d])[:3]
                if defs:
                    out.append({"pos": mn.get("partOfSpeech", ""), "defs": defs})
        return out

    def go():
        try:
            out = wiktionary()
        except Exception as ex:
            print(f"dictionary: Wiktionary failed ({type(ex).__name__} {getattr(ex, 'code', '')})", file=sys.stderr, flush=True)
            out = []
        return out or free_dictionary()
    return _cached(("dict", word), 86400, go)


# ------------------------------------------------------------- weather ----
_WEATHER = re.compile(r"^(?:weather forecast|weather|forecast|temperature)(?:\s+(?:in|for|at|near)\s+(.+?))?(?:\s+(today|tomorrow|this week))?$"
                      r"|^(.+?)\s+(?:weather forecast|weather|forecast)(?:\s+(?:today|tomorrow|this week))?$"
                      r"|^(?:weather forecast|weather|forecast)\s+(.+?)$", re.I)
_STATE_TAIL = re.compile(r"(?:,?\s+(?:[A-Za-z]{2}|alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|"
                         r"florida|georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|maine|maryland|"
                         r"massachusetts|michigan|minnesota|mississippi|missouri|montana|nebraska|nevada|new hampshire|"
                         r"new jersey|new mexico|new york|north carolina|north dakota|ohio|oklahoma|oregon|pennsylvania|"
                         r"rhode island|south carolina|south dakota|tennessee|texas|utah|vermont|virginia|washington|"
                         r"west virginia|wisconsin|wyoming))$", re.I)


def weather_query(q):
    """'weather', 'weather in Denver', 'Denver weather' -> (place or "", True) or None."""
    s = " ".join(q.strip().rstrip("?").split())
    m = _WEATHER.match(s)
    if not m:
        return None
    place = (m.group(1) or m.group(3) or "").strip()
    if m.group(4):
        # "weather 17057" or "weather Denver, CO", but not "weather channel" or "weather balloon"
        bare = m.group(4).strip()
        if not (re.fullmatch(r"\d{5}(?:-\d{4})?", bare) or _STATE_TAIL.search(bare)):
            return None
        place = bare
    if place.lower() in ("me", "here", "my area", "today", "tomorrow", "now"):
        place = ""
    return place


_COMPASS = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]


def nws_observation(props, now=None, max_age=7200):
    """One station's latest reading from api.weather.gov as a "Now" period in °F, or None when it has no
    temperature or is more than max_age seconds old (stations sometimes stop reporting for hours)."""
    t = (props.get("temperature") or {}).get("value")
    if t is None:
        return None
    try:
        when = dt.datetime.fromisoformat(str(props.get("timestamp", "")).replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=dt.timezone.utc)
    if ((now or dt.datetime.now(dt.timezone.utc)) - when).total_seconds() > max_age:
        return None
    wind = ""
    ws, wd = (props.get("windSpeed") or {}).get("value"), (props.get("windDirection") or {}).get("value")
    if ws is not None:
        mph = round(ws / 1.609344)
        wind = "Calm" if mph == 0 else f"{mph} mph" + (f" {_COMPASS[int((wd % 360) / 22.5 + 0.5) % 16]}" if wd is not None else "")
    def f(key):
        v = (props.get(key) or {}).get("value")
        return None if v is None else round(v * 9 / 5 + 32)
    feels = f("windChill") if f("windChill") is not None else f("heatIndex")
    hum = (props.get("relativeHumidity") or {}).get("value")
    return {"name": "Now", "temp": round(t * 9 / 5 + 32), "unit": "F", "short": props.get("textDescription") or "",
            "wind": wind, "day": True, "obs": True, "feels": feels, "humidity": None if hum is None else round(hum),
            "dew": f("dewpoint"), "when": when}


def nws_point(lat, lon, ua):
    """api.weather.gov's facts for a map point: forecast and station addresses and the nearest town
    ("Middletown, PA"). Empty outside the US. Kept 30 days."""
    lat, lon = round(lat, 2), round(lon, 2)
    base = os.environ.get("NWS_URL", "https://api.weather.gov/")

    def point():
        try:
            pr = _json(f"{base}points/{lat},{lon}", ua).get("properties") or {}
        except urllib.error.HTTPError as ex:
            if ex.code == 404:
                return {}          # not a US location
            raise
        rl = (pr.get("relativeLocation") or {}).get("properties") or {}
        town = ", ".join(x for x in (str(rl.get("city") or "").strip(), str(rl.get("state") or "").strip()) if x)
        return {"forecast": pr.get("forecast") or "", "hourly": pr.get("forecastHourly") or "",
                "stations": pr.get("observationStations") or "", "town": town}
    return _cached(("nwspt3", lat, lon), 30 * 86400, point)


def nws_forecast(lat, lon, ua):
    """Forecast from api.weather.gov (US only), None outside the US. The first entry is the latest reading
    from the nearest reporting weather station ("Now") when one has reported in the last 2 hours; the forecast
    periods ("Tonight", "Friday"...) follow. Without it the first forecast period would stand in for "now",
    so at night the homepage would show tonight's low instead of the temperature outside."""
    pt = nws_point(lat, lon, ua)
    url = pt.get("forecast")
    if not url:
        return None

    def fc():
        periods = (_json(url, ua).get("properties") or {}).get("periods") or []
        return [{"name": p.get("name", ""), "temp": p.get("temperature"), "unit": p.get("temperatureUnit", "F"),
                 "short": p.get("shortForecast", ""), "wind": f'{p.get("windSpeed", "")} {p.get("windDirection", "")}'.strip(),
                 "day": bool(p.get("isDaytime")), "pop": (p.get("probabilityOfPrecipitation") or {}).get("value"),
                 "detail": p.get("detailedForecast", "")}
                for p in periods[:14]]
    periods = _cached(("nwsfc2", url), 1800, fc)
    now = nws_now(pt.get("stations"), ua)
    if now and periods:
        now = dict(now, short=now["short"] or periods[0]["short"], pop=periods[0].get("pop"))
    return ([now] + periods) if now else periods


def nws_hourly(lat, lon, ua, hours=12):
    """The next hours from api.weather.gov's hourly forecast: start time (local, as NWS gives it), °F,
    words, chance of rain or snow. [] when there's none. Kept 30 minutes."""
    url = nws_point(lat, lon, ua).get("hourly")
    if not url:
        return []

    def go():
        out = []
        for p in ((_json(url, ua, timeout=4).get("properties") or {}).get("periods") or [])[:36]:
            try:
                start = dt.datetime.fromisoformat(str(p.get("startTime", "")))
            except ValueError:
                continue
            out.append({"start": start, "temp": p.get("temperature"), "unit": p.get("temperatureUnit", "F"),
                        "short": p.get("shortForecast", ""), "day": bool(p.get("isDaytime")),
                        "pop": (p.get("probabilityOfPrecipitation") or {}).get("value")})
        return out
    now = dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=50)
    return [h for h in _cached(("nwshr", url), 1800, go) if h["start"] > now][:hours]


def nws_alerts(lat, lon, ua):
    """Active National Weather Service alerts for a point (warnings, watches, advisories), most serious first.
    Kept 5 minutes. [] when there are none or the service doesn't answer."""
    lat, lon = round(lat, 2), round(lon, 2)
    base = os.environ.get("NWS_URL", "https://api.weather.gov/")
    rank = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3}

    def go():
        try:
            feats = _json(f"{base}alerts/active?point={lat},{lon}", ua, timeout=3).get("features") or []
        except Exception:
            return None
        out, seen = [], set()
        for f in feats:
            pr = f.get("properties") or {}
            ev = str(pr.get("event") or "").strip()
            if not ev or ev in seen or pr.get("status", "Actual") != "Actual":
                continue
            seen.add(ev)
            out.append({"event": ev, "severity": pr.get("severity", ""), "headline": str(pr.get("headline") or "")[:200],
                        "ends": str(pr.get("ends") or pr.get("expires") or "")})
        return sorted(out, key=lambda a: rank.get(a["severity"], 4))
    return _cached(("nwsal", lat, lon), 300, go, short=(60, lambda v: v is None)) or []


AQI_WORDS = [(50, "Good"), (100, "Moderate"), (150, "Unhealthy for sensitive groups"), (200, "Unhealthy"),
             (300, "Very unhealthy"), (10 ** 6, "Hazardous")]


def air_quality(lat, lon, ua):
    """US Air Quality Index now, from Open-Meteo's free air quality service (CAMS model data; no key, nothing about
    the visitor is sent, only the rounded map point). (number, words) or None. Kept 1 hour."""
    lat, lon = round(lat, 1), round(lon, 1)
    base = os.environ.get("OPENMETEO_AQ_URL", "https://air-quality-api.open-meteo.com/v1/air-quality")

    def go():
        try:
            d = _json(base + "?" + urllib.parse.urlencode({"latitude": lat, "longitude": lon, "current": "us_aqi"}), ua, timeout=3)
        except Exception:
            return None
        v = (d.get("current") or {}).get("us_aqi")
        if v is None:
            return None
        v = round(v)
        return v, next(w for top, w in AQI_WORDS if v <= top)
    return _cached(("aqi", lat, lon), 3600, go, short=(300, lambda v: v is None))


def nws_now(stations_url, ua):
    """The latest reading from the nearest of the forecast point's stations that reported recently (NWS lists
    them nearest first). Kept 10 minutes; stations usually report once an hour. None if none answer."""
    if not stations_url:
        return None

    def ids():
        feats = _json(stations_url, ua).get("features") or []
        return [(f.get("properties") or {}).get("stationIdentifier") for f in feats[:3]]

    def go():
        try:
            sts = _cached(("nwsst", stations_url), 7 * 86400, ids)
        except Exception:
            return None
        base = os.environ.get("NWS_URL", "https://api.weather.gov/")
        for sid in [s for s in sts if s]:
            try:
                obs = nws_observation(_json(f"{base}stations/{sid}/observations/latest", ua, timeout=3).get("properties") or {})
            except Exception:
                continue
            if obs:
                obs["station"] = sid
                return obs
        return None
    return _cached(("nwsnow", stations_url), 600, go, short=(120, lambda v: v is None))


_NOT_A_PHOTO = re.compile(r"map|locat|seal|flag|logo|coat[ _]of[ _]arms|wappen|emblem|banner|diagram|\.svg$|\.gif$", re.I)


def town_photo(name, lat, lon, ua):
    """A photo of the town for the weather card: the lead picture of the town's Wikipedia article, from
    Wikimedia Commons, with its author and licence. Only when the article's own map point is within 25 km
    (so "Middletown, PA" never shows another Middletown) and the picture isn't a map, seal or flag.
    None when there's nothing suitable. Kept 30 days."""
    name = " ".join((name or "").split())
    if not name or name.lower().startswith(("zip ", "your location")):
        return None
    m = re.fullmatch(r"(.+?),\s*([A-Za-z]{2})", name)
    if m and m.group(2).upper() == "DC":
        name = "Washington, D.C."
    elif m and m.group(2).upper() in _US_ABBR:
        name = f"{m.group(1)}, {_US_ABBR[m.group(2).upper()]}"

    def article(title):
        wbase = os.environ.get("WIKI_SUMMARY_URL", "https://en.wikipedia.org/api/rest_v1/page/summary/")
        try:
            d = _json(wbase + urllib.parse.quote(title.replace(" ", "_")), ua, timeout=4)
        except Exception:
            return None
        c = d.get("coordinates") or {}
        if d.get("type") == "disambiguation" or "lat" not in c or "lon" not in c:
            return None
        dy, dx = (c["lat"] - lat) * 111.0, (c["lon"] - lon) * 111.0 * math.cos(math.radians(lat))
        return d if math.hypot(dx, dy) <= 25 else None

    def go():
        # "Middletown, Pennsylvania" first; then just "London" for "London, United Kingdom" (the 25 km check keeps it honest)
        d = article(name) or (article(name.split(",")[0]) if "," in name else None)
        if not d:
            return None
        src = (d.get("originalimage") or d.get("thumbnail") or {}).get("source", "")
        file = urllib.parse.unquote(src.rsplit("/", 1)[-1]) if src else ""
        if "/thumb/" in src:
            file = urllib.parse.unquote(src.split("/thumb/", 1)[1].split("/")[2])
        if not file or _NOT_A_PHOTO.search(file):
            return None
        cbase = os.environ.get("COMMONS_URL", "https://commons.wikimedia.org/w/api.php")
        params = {"action": "query", "titles": "File:" + file, "prop": "imageinfo", "iiprop": "url|extmetadata",
                  "iiurlwidth": 720, "format": "json", "formatversion": 2}
        try:
            pages = (_json(cbase + "?" + urllib.parse.urlencode(params), ua, timeout=4).get("query") or {}).get("pages") or []
        except Exception:
            return None
        ii = ((pages[0].get("imageinfo") if pages else None) or [{}])[0]
        md = ii.get("extmetadata") or {}
        thumb, page = str(ii.get("thumburl") or ""), str(ii.get("descriptionurl") or "")
        lic = _strip((md.get("LicenseShortName") or {}).get("value", ""))[:40]
        if not thumb.startswith("https://") or not page.startswith("https://") or not lic:
            return None
        return {"thumb": thumb, "page": page, "license": lic, "title": d.get("title", name),
                "artist": _strip((md.get("Artist") or {}).get("value", ""))[:60],
                "article": ((d.get("content_urls") or {}).get("desktop") or {}).get("page", "")}
    return _cached(("townpic", name.lower()), 30 * 86400, go, short=(3600, lambda v: v is None))


_US_ABBR = {"AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
            "CT": "Connecticut", "DE": "Delaware", "DC": "Washington, D.C.", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii",
            "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
            "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
            "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
            "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
            "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
            "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
            "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming", "PR": "Puerto Rico"}


_WMO = {0: "Clear", 1: "Mostly clear", 2: "Partly cloudy", 3: "Cloudy", 45: "Fog", 48: "Freezing fog", 51: "Light drizzle",
        53: "Drizzle", 55: "Heavy drizzle", 56: "Freezing drizzle", 57: "Freezing drizzle", 61: "Light rain", 63: "Rain",
        65: "Heavy rain", 66: "Freezing rain", 67: "Freezing rain", 71: "Light snow", 73: "Snow", 75: "Heavy snow",
        77: "Snow grains", 80: "Rain showers", 81: "Rain showers", 82: "Heavy showers", 85: "Snow showers",
        86: "Heavy snow showers", 95: "Thunderstorms", 96: "Thunderstorms with hail", 99: "Thunderstorms with hail"}


def open_meteo(lat, lon, ua):
    """Forecast outside the US from Open-Meteo (free, no key, open national weather service data), in °C."""
    lat, lon = round(lat, 2), round(lon, 2)
    base = os.environ.get("OPENMETEO_URL", "https://api.open-meteo.com/v1/forecast")

    def go():
        params = {"latitude": lat, "longitude": lon, "current": "temperature_2m,weather_code,wind_speed_10m,is_day",
                  "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
                  "timezone": "auto", "forecast_days": 7}
        d = _json(base + "?" + urllib.parse.urlencode(params), ua, timeout=5)
        cur, day = d.get("current") or {}, d.get("daily") or {}
        pops = day.get("precipitation_probability_max") or []
        out = [{"name": "Now", "temp": round(cur.get("temperature_2m", 0)), "unit": "C",
                "short": _WMO.get(cur.get("weather_code"), ""), "wind": f'{round(cur.get("wind_speed_10m", 0))} km/h',
                "day": cur.get("is_day", 1) != 0, "pop": pops[0] if pops else None}]
        for i, date in enumerate((day.get("time") or [])[:7]):
            try:
                name = "Today" if i == 0 else dt.date.fromisoformat(date).strftime("%A")
            except ValueError:
                name = date
            hi, lo = round(day["temperature_2m_max"][i]), round(day["temperature_2m_min"][i])
            out.append({"name": name, "temp": f"{hi}/{lo}", "hi": hi, "lo": lo, "unit": "C", "short": _WMO.get(day["weather_code"][i], ""),
                        "wind": "", "day": True, "pop": pops[i] if i < len(pops) else None})
        return out
    return _cached(("omfc2", lat, lon), 1800, go)


# --------------------------------------------------------------- books ----
def books(q, page, ua):
    base = os.environ.get("OPENLIBRARY_URL", "https://openlibrary.org/search.json")

    def go():
        params = {"q": q, "page": page, "limit": 20,
                  "fields": "key,title,author_name,first_publish_year,cover_i,edition_count,subject,ia,ebook_access"}
        data = _json(base + "?" + urllib.parse.urlencode(params), ua)
        out = []
        for d in data.get("docs", []):
            if not d.get("title") or not d.get("key"):
                continue
            out.append({"title": d["title"][:160], "authors": (d.get("author_name") or [])[:3],
                        "year": d.get("first_publish_year") or "", "editions": d.get("edition_count") or 0,
                        "url": "https://openlibrary.org" + d["key"],
                        "cover": f"https://covers.openlibrary.org/b/id/{d['cover_i']}-M.jpg" if d.get("cover_i") else "",
                        "subjects": " ".join((d.get("subject") or [])[:12])})
            ia = [i for i in (d.get("ia") or []) if re.fullmatch(r"[A-Za-z0-9._-]{1,100}", str(i))]
            access = d.get("ebook_access") or ""
            if ia and access == "public":
                # A free scan: open it straight in the Internet Archive's book reader.
                out[-1].update(free=True, via="Internet Archive", read=f"https://archive.org/details/{ia[0]}?view=theater")
            elif ia and access == "borrowable":
                out[-1].update(borrow="https://openlibrary.org" + d["key"])
        return out
    return _cached(("books2", q, page), 86400, go)


def gutenberg(q, page, ua, topic=""):
    """Project Gutenberg's free e-books, through the Gutendex catalog. No key.
    With no search words, the most downloaded books come first."""
    base = os.environ.get("GUTENDEX_URL", "https://gutendex.com/books/")

    def go():
        params = {"page": page, "languages": "en"}
        if q:
            params["search"] = q
        if topic:
            params["topic"] = topic
        data = _json(base + "?" + urllib.parse.urlencode(params), ua, timeout=15)
        out = []
        for b in (data.get("results") or [])[:20]:
            if not b.get("title") or not isinstance(b.get("id"), int):
                continue
            names = []
            for a in (b.get("authors") or [])[:3]:
                n = a.get("name") or ""
                if ", " in n:                       # "Shelley, Mary Wollstonecraft" -> "Mary Wollstonecraft Shelley"
                    last, first = n.split(", ", 1)
                    n = f"{first} {last}"
                names.append(n)
            cover = (b.get("formats") or {}).get("image/jpeg", "")
            out.append({"title": b["title"][:160], "authors": names, "year": "", "editions": 0,
                        "url": f"https://www.gutenberg.org/ebooks/{b['id']}", "cover": cover if cover.startswith("https://") else "",
                        "subjects": " ".join((b.get("subjects") or [])[:12]), "free": True, "via": "Project Gutenberg",
                        "read": f"https://www.gutenberg.org/ebooks/{b['id']}.html.images"})
        return out
    return _cached(("gutenberg", q, page, topic), 86400, go)


# ------------------------------------------------------------- scholar ----
def arxiv(q, page, ua):
    """arXiv preprints (physics, maths, computer science and more). No key. Free to read, not yet peer reviewed."""
    base = os.environ.get("ARXIV_URL", "https://export.arxiv.org/api/query")

    def go():
        params = {"search_query": "all:" + " AND all:".join(re.findall(r"[\w-]+", q)[:8]) if q.strip() else "all:*",
                  "start": (page - 1) * 10, "max_results": 10, "sortBy": "relevance"}
        root = ET.fromstring(_get(base + "?" + urllib.parse.urlencode(params), ua, "application/atom+xml", 3_000_000))
        ns = {"a": "http://www.w3.org/2005/Atom"}
        out = []
        for en in root.findall("a:entry", ns):
            title = " ".join((en.findtext("a:title", "", ns) or "").split())
            link = (en.findtext("a:id", "", ns) or "").strip()
            if not title or not link.startswith(("http://arxiv.org/", "https://arxiv.org/")):
                continue
            out.append({"title": title[:240], "year": (en.findtext("a:published", "", ns) or "")[:4],
                        "authors": [" ".join((a.findtext("a:name", "", ns) or "").split()) for a in en.findall("a:author", ns)][:6],
                        "source": "arXiv (preprint)", "doi": "", "url": link.replace("http://", "https://", 1), "open": True, "cited": None,
                        "abstract": " ".join((en.findtext("a:summary", "", ns) or "").split())[:300]})
        return out
    return _cached(("arxiv", q, page), 86400, go)


def pubmed(q, page, ua):
    """PubMed: medicine and life-science research from the US National Library of Medicine. No key."""
    base = os.environ.get("PUBMED_URL", "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/")

    def go():
        ids = _json(base + "esearch.fcgi?" + urllib.parse.urlencode(
            {"db": "pubmed", "term": q, "retmode": "json", "retmax": 10, "retstart": (page - 1) * 10, "sort": "relevance", "tool": "wysp"}), ua)
        ids = [i for i in ((ids.get("esearchresult") or {}).get("idlist") or []) if str(i).isdigit()]
        if not ids:
            return []
        res = _json(base + "esummary.fcgi?" + urllib.parse.urlencode(
            {"db": "pubmed", "id": ",".join(ids), "retmode": "json", "tool": "wysp"}), ua).get("result") or {}
        out = []
        for i in ids:
            r = res.get(i) or {}
            if not r.get("title"):
                continue
            aids = {a.get("idtype"): a.get("value") for a in (r.get("articleids") or [])}
            doi = f"https://doi.org/{aids['doi']}" if aids.get("doi") else ""
            pmc = aids.get("pmc") or aids.get("pmcid") or ""
            out.append({"title": _strip(r["title"])[:240], "year": (r.get("pubdate") or "")[:4],
                        "authors": [a.get("name", "") for a in (r.get("authors") or [])][:6],
                        "source": (r.get("fulljournalname") or r.get("source") or "")[:120] + " · PubMed",
                        "doi": doi, "url": f"https://pmc.ncbi.nlm.nih.gov/articles/{pmc}/" if re.fullmatch(r"PMC\d+", pmc) else f"https://pubmed.ncbi.nlm.nih.gov/{i}/",
                        "open": bool(re.fullmatch(r"PMC\d+", pmc)), "cited": None, "abstract": ""})
        return out
    return _cached(("pubmed", q, page), 86400, go)

def _openalex_abstract(inv):
    if not isinstance(inv, dict):
        return ""
    words = sorted(((p, w) for w, ps in inv.items() for p in ps))
    return " ".join(w for _, w in words)[:300]


def scholar(q, page, ua, since="", per_page=20):
    """OpenAlex works. With since (YYYY-MM-DD), only newer papers, most cited first."""
    base = os.environ.get("OPENALEX_URL", "https://api.openalex.org/works")

    def go():
        params = {"search": q, "page": page, "per-page": per_page,
                  "select": "id,display_name,publication_year,authorships,primary_location,open_access,doi,cited_by_count,abstract_inverted_index"}
        if since:
            params.update({"filter": f"from_publication_date:{since},type:article", "sort": "cited_by_count:desc"})
        data = _json(base + "?" + urllib.parse.urlencode(params), ua)
        out = []
        for w in data.get("results", []):
            if not w.get("display_name"):
                continue
            src = ((w.get("primary_location") or {}).get("source") or {}).get("display_name") or ""
            oa = (w.get("open_access") or {}).get("oa_url") or ""
            doi = w.get("doi") or ""
            out.append({"title": _strip(w["display_name"])[:240], "year": w.get("publication_year") or "",
                        "authors": [((a.get("author") or {}).get("display_name") or "") for a in (w.get("authorships") or [])[:6]],
                        "source": src[:120], "doi": doi if doi.startswith("https://doi.org/") else "",
                        "url": oa or doi or w.get("id", ""), "open": bool(oa), "cited": w.get("cited_by_count") or 0,
                        "abstract": _openalex_abstract(w.get("abstract_inverted_index"))})
        return out
    return _cached(("scholar", q, page, since, per_page), 86400, go)


# ---------------------------------------------------------------- news ----
_MEDIA = "{http://search.yahoo.com/mrss/}"
_CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"


def _item_image(it):
    """A picture for a feed item: media:thumbnail or media:content, an image enclosure,
    or the first <img> in the item's text. Fetched through our image proxy."""
    cands = []
    for tag in (_MEDIA + "thumbnail", _MEDIA + "content"):
        for el in it.iter(tag):
            if el.get("url") and (tag.endswith("thumbnail") or (el.get("medium") or el.get("type") or "image").startswith("image")):
                cands.append(el.get("url"))
    for el in it.findall("enclosure"):
        if (el.get("type") or "").startswith("image/"):
            cands.append(el.get("url"))
    for txt in (it.findtext(_CONTENT) or "", it.findtext("description") or ""):
        m = re.search(r"<img[^>]+src=[\"']([^\"']+)", txt)
        if m:
            cands.append(html.unescape(m.group(1)))
    for u in cands:
        u = (u or "").strip()
        if u.startswith(("https://", "http://")) and len(u) < 600:
            return u
    return ""


def ol_cover(title, author, ua):
    """An Open Library cover for a book found elsewhere (Gutenberg's own covers often won't load)."""
    base = os.environ.get("OPENLIBRARY_URL", "https://openlibrary.org/search.json")

    def go():
        params = {"title": title[:100], "author": author[:60], "limit": 1, "fields": "cover_i"}
        docs = _json(base + "?" + urllib.parse.urlencode(params), ua, timeout=8).get("docs") or []
        cid = docs[0].get("cover_i") if docs else None
        return f"https://covers.openlibrary.org/b/id/{int(cid)}-M.jpg" if cid else ""
    return _cached(("olcover", title.lower(), author.lower()), 30 * 86400, go)


def _feed(url, name, ua):
    def go():
        root = ET.fromstring(_get(url, ua, "application/rss+xml, application/xml, text/xml", 3_000_000))
        out = []
        for it in root.iter("item"):
            title, link = _strip(it.findtext("title")), (it.findtext("link") or "").strip()
            if not title or not link.startswith(("http://", "https://")):
                continue
            when = None
            try:
                when = dt.datetime.strptime((it.findtext("pubDate") or "").strip()[:25], "%a, %d %b %Y %H:%M:%S")
            except ValueError:
                pass
            out.append({"title": title[:200], "url": link, "desc": _strip(it.findtext("description"))[:260],
                        "source": name, "when": when, "image": _item_image(it)})
        A = "{http://www.w3.org/2005/Atom}"
        for it in root.iter(A + "entry"):      # Atom feeds (The Conversation)
            title = _strip(it.findtext(A + "title"))
            link = next((l.get("href", "") for l in it.findall(A + "link") if l.get("rel", "alternate") == "alternate"), "")
            if not title or not link.startswith(("http://", "https://")):
                continue
            when = None
            try:
                when = dt.datetime.strptime((it.findtext(A + "published") or it.findtext(A + "updated") or "")[:19], "%Y-%m-%dT%H:%M:%S")
            except ValueError:
                pass
            out.append({"title": title[:200], "url": link, "desc": _strip(it.findtext(A + "summary") or it.findtext(A + "content"))[:260],
                        "source": name, "when": when, "image": ""})
        return out
    return _cached(("feed", url), 900, go)


NEWS_WAIT = 2.5


def news(q, feeds, ua):
    """Recent stories from the configured feeds that mention the words searched for."""
    words = [w for w in re.findall(r"[a-z0-9']+", q.lower()) if w not in ("news", "the", "a", "an", "of", "in", "on", "and", "latest",
             "today", "todays", "headlines", "breaking", "update", "updates", "score", "scores")]
    items, failed = [], []
    # About 30 feeds now, so they're read side by side (each is cached 15 minutes).
    # The page waits at most NEWS_WAIT seconds for the feeds; a slower feed keeps loading in the background and
    # is cached for the next search, so one slow newsroom never holds up the News tab.
    ex = cf.ThreadPoolExecutor(max_workers=12)
    futs = [(f, ex.submit(_feed, f["url"], f["name"], ua)) for f in feeds]
    ex.shutdown(wait=False)
    cf.wait([fut for _, fut in futs], timeout=NEWS_WAIT)
    for f, fut in futs:
        if not fut.done():
            continue              # still loading: not a failure, it will be cached for next time
        try:
            items += fut.result()
        except Exception:
            failed.append(f["name"])
    seen, out = set(), []
    for it in items:
        text = (it["title"] + " " + it["desc"]).lower()
        if it["url"] in seen or (words and not all(re.search(rf"\b{re.escape(w)}", text) for w in words)):
            continue
        seen.add(it["url"])
        out.append(it)
    out.sort(key=lambda it: it["when"] or dt.datetime.min, reverse=True)
    # Stories with the searched words in the headline come first ("election" once led with three stories that
    # only mentioned it in passing, in the summary); each group stays newest first.
    def in_title(it):
        return all(re.search(rf"\b{re.escape(w)}", it["title"].lower()) for w in words)
    out = [it for it in out if in_title(it)] + [it for it in out if not in_title(it)]
    # Newest first, but no newsroom fills the page: at most 5 stories from each.
    per, kept = {}, []
    for it in out:
        per[it["source"]] = per.get(it["source"], 0) + 1
        if per[it["source"]] <= 5:
            kept.append(it)
    return kept[:40], sorted(set(failed))


# ------------------------------------------------------------ wikidata ----
_PROPS = [("P31", "Type"), ("P106", "Occupation"), ("P569", "Born"), ("P19", "Birthplace"), ("P570", "Died"),
          ("P17", "Country"), ("P36", "Capital"), ("P1082", "Population"), ("P2046", "Area"), ("P571", "Founded"),
          ("P112", "Founded by"), ("P159", "Headquarters"), ("P2048", "Height"), ("P225", "Scientific name"),
          ("P1376", "Capital of"), ("P61", "Discovered by"), ("P575", "Discovered"), ("P856", "Website")]


def wikidata_facts(qid, ua, props=None, limit=8):
    """A few plain facts about a Wikidata item, as [(label, value, link or "")]."""
    props = props or _PROPS
    if not re.fullmatch(r"Q\d{1,12}", qid or ""):
        return []
    base = os.environ.get("WIKIDATA_URL", "https://www.wikidata.org/w/api.php")

    def go():
        ent = _json(f"{base}?action=wbgetentities&ids={qid}&props=claims&format=json", ua).get("entities", {}).get(qid, {})
        claims = ent.get("claims", {})
        raw, need = [], set()
        for pid, label in props:
            vals = []
            for c in claims.get(pid, [])[:3]:
                if c.get("rank") == "deprecated":
                    continue
                dv = ((c.get("mainsnak") or {}).get("datavalue") or {})
                v, t = dv.get("value"), dv.get("type")
                if t == "wikibase-entityid":
                    need.add(v.get("id"))
                    vals.append(("item", v.get("id")))
                elif t == "time":
                    tm = v.get("time", "")
                    m = re.match(r"([+-])0*(\d+)-(\d\d)-(\d\d)", tm)
                    if m:
                        y = int(m.group(2)) * (-1 if m.group(1) == "-" else 1)
                        prec = v.get("precision", 11)
                        if prec >= 11 and m.group(3) != "00" and m.group(4) != "00" and y > 0:
                            vals.append(("text", dt.date(y, int(m.group(3)), int(m.group(4))).strftime("%B %-d, %Y")))
                        else:
                            vals.append(("text", f"{abs(y)}{' BC' if y < 0 else ''}"))
                elif t == "quantity":
                    amt = float(v.get("amount", "0"))
                    unit = v.get("unit", "")
                    suffix = {"http://www.wikidata.org/entity/Q712226": " km²", "http://www.wikidata.org/entity/Q11573": " m",
                              "http://www.wikidata.org/entity/Q174728": " cm",
                              "http://www.wikidata.org/entity/Q828224": " km", "http://www.wikidata.org/entity/Q11570": " kg",
                              "http://www.wikidata.org/entity/Q191118": " tonnes", "http://www.wikidata.org/entity/Q3710": " ft",
                              "http://www.wikidata.org/entity/Q100995": " lb", "http://www.wikidata.org/entity/Q41803": " g"}.get(unit, "")
                    if unit.endswith("/Q218593"):          # inches (heights of people): 93 -> 7 ft 9 in (2.36 m)
                        vals.append(("text", f"{int(amt // 12)} ft {round(amt % 12):g} in ({amt * 0.0254:.2f} m)"))
                    elif unit.endswith("/Q3710") and pid == "P2048":
                        vals.append(("text", f"{amt:g} ft ({amt * 0.3048:.2f} m)"))
                    elif unit.endswith("/Q174728") and pid == "P2048" and amt < 300:
                        vals.append(("text", f"{amt / 100:.2f} m"))
                    elif not suffix and unit not in ("", "1"):
                        continue                           # a unit we can't name: leave it out rather than show a bare number
                    else:
                        vals.append(("text", f"{amt:,.0f}{suffix}" if amt >= 100 else f"{amt:g}{suffix}"))
                    break   # the first (usually latest) figure is enough
                elif t == "string":
                    vals.append(("link" if pid == "P856" else "text", str(v)[:120]))
                    if pid == "P856":
                        break
            if vals:
                raw.append((label, vals))
        labels = {}
        if need:
            ids = "|".join(sorted(i for i in need if i)[:45])
            ents = _json(f"{base}?action=wbgetentities&ids={ids}&props=labels&languages=en&format=json", ua).get("entities", {})
            labels = {k: ((v.get("labels") or {}).get("en") or {}).get("value", "") for k, v in ents.items()}
        out = []
        for label, vals in raw:
            if label == "Website":
                url = vals[0][1]
                if url.startswith(("http://", "https://")):
                    out.append((label, re.sub(r"^https?://(www\.)?", "", url).rstrip("/")[:40], url))
                continue
            text = ", ".join(labels.get(v, "") if k == "item" else v for k, v in vals)
            text = ", ".join(t for t in text.split(", ") if t)
            if text:
                out.append((label, text[:120], ""))
        return out[:limit]
    return _cached(("wd", qid, tuple(p for p, _ in props)), 86400, go)


def wikidata_id(title, lang, ua):
    base = os.environ.get("WIKIPEDIA_API_URL", f"https://{lang}.wikipedia.org/w/api.php")

    def go():
        pages = _json(f"{base}?action=query&prop=pageprops&ppprop=wikibase_item&redirects=1&format=json&titles="
                      + urllib.parse.quote(title), ua).get("query", {}).get("pages", {})
        for p in pages.values():
            return (p.get("pageprops") or {}).get("wikibase_item", "")
        return ""
    return _cached(("wdid", lang, title), 86400, go)


def _wd_time(claims, pid):
    """(sort key "YYYY-MM-DD", precision, year, month, day) of an item's first usable date, or None."""
    for c in claims.get(pid, []) or []:
        if c.get("rank") == "deprecated":
            continue
        v = (((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")) or {}
        m = re.match(r"\+0*(\d{3,4})-(\d\d)-(\d\d)", str(v.get("time", "")))
        if not m:
            continue
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        prec = int(v.get("precision", 9))
        if prec < 11:
            d = 0
        if prec < 10:
            mo = 0
        return (f"{y:04d}-{mo:02d}-{d:02d}", prec, y, mo, d)
    return None


def _date_text(start, end=None):
    """"April 18–19, 2026", "April 2027", "2027": only as exact as Wikidata's own dates."""
    _, _, y, mo, d = start
    if not mo:
        return str(y)
    month = dt.date(2000, mo, 1).strftime("%B")
    if not d:
        return f"{month} {y}"
    if end and end[2] == y and end[3] == mo and end[4] and end[4] != d:
        return f"{month} {d}\u2013{end[4]}, {y}"
    if end and end[2] == y and end[3] and end[4] and (end[3], end[4]) != (mo, d):
        return f"{month} {d} \u2013 {dt.date(2000, end[3], 1).strftime('%B')} {end[4]}, {y}"
    return f"{month} {d}, {y}"


def series_dates(qid, ua, today=None):
    """For a recurring event (WrestleMania, the Olympics...), its last and next editions from Wikidata: items that are
    "part of the series" (P179) of qid, with their own dates (P585 point in time, else P580 start / P582 end).
    Returns {"last": {...} or None, "next": {...} or None, "count": n} or None when the series has no dated parts.
    Nothing is worked out or guessed: an edition with only a year shows only the year."""
    if not re.fullmatch(r"Q\d{1,12}", qid or ""):
        return None
    base = os.environ.get("WIKIDATA_URL", "https://www.wikidata.org/w/api.php")

    def go():
        res = _json(base + "?" + urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": f"haswbstatement:P179={qid}",
                                                         "srlimit": 200, "srprop": "", "format": "json"}), ua)
        ids = [r.get("title", "") for r in ((res.get("query") or {}).get("search") or []) if re.fullmatch(r"Q\d+", r.get("title", ""))]
        if len(ids) < 2:
            # Some series list their editions on the series item itself ("has part(s)", P527), or on its kinds:
            # The Olympic Games -> Summer and Winter Olympic Games, each listing its Games.
            sub = _json(base + "?" + urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": f"haswbstatement:P279={qid}",
                                                             "srlimit": 10, "srprop": "", "format": "json"}), ua)
            kinds = [qid] + [r.get("title", "") for r in ((sub.get("query") or {}).get("search") or []) if re.fullmatch(r"Q\d+", r.get("title", ""))]
            ents = _json(base + "?" + urllib.parse.urlencode({"action": "wbgetentities", "ids": "|".join(kinds[:11]), "props": "claims",
                                                              "format": "json"}), ua).get("entities", {}) or {}
            for k in kinds[:11]:
                for c in ((ents.get(k) or {}).get("claims") or {}).get("P527", []) or []:
                    v = (((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")) or {}
                    if re.fullmatch(r"Q\d+", str(v.get("id", ""))) and v["id"] not in ids:
                        ids.append(v["id"])
        ids = ids[:300]
        parts = []
        for i in range(0, len(ids), 50):
            ents = _json(base + "?" + urllib.parse.urlencode({"action": "wbgetentities", "ids": "|".join(ids[i:i + 50]),
                                                              "props": "labels|claims|sitelinks", "languages": "en",
                                                              "sitefilter": "enwiki", "format": "json"}), ua).get("entities", {}) or {}
            for q2, ent in ents.items():
                cl = ent.get("claims") or {}
                start = _wd_time(cl, "P580") or _wd_time(cl, "P585")
                pit = _wd_time(cl, "P585")
                if pit and start and pit[1] > start[1]:
                    start = pit
                if not start:
                    continue
                label = ((ent.get("labels") or {}).get("en") or {}).get("value", "")
                wiki = ((ent.get("sitelinks") or {}).get("enwiki") or {}).get("title", "")
                if label:
                    parts.append({"qid": q2, "label": label, "start": start, "end": _wd_time(cl, "P582"), "wiki": wiki})
        return parts
    parts = _cached(("series", qid), 6 * 3600, go)
    if len(parts or []) < 2:
        return None
    today = (today or dt.date.today()).isoformat()
    parts = sorted(parts, key=lambda p: p["start"][0])

    def ended(p):
        end = p["end"] or p["start"]
        key = end[0]
        if end[1] < 11:          # only a month or year known: it's over only once that whole month or year is
            key = f"{end[2]:04d}-{end[3] or 12:02d}-31"
        return key < today
    last = [p for p in parts if ended(p)]
    nxt = [p for p in parts if not ended(p)]
    out = lambda p: p and {**p, "when": _date_text(p["start"], p["end"])}
    return {"last": out(last[-1] if last else None), "next": out(nxt[0] if nxt else None), "count": len(parts)}


def official_site(name, ua):
    """'khan academy' -> 'https://www.khanacademy.org/', from Wikidata's "official website" (P856), or ""."""
    def go():
        base = os.environ.get("WIKIPEDIA_API_URL", "https://en.wikipedia.org/w/api.php")
        pages = _json(f"{base}?action=query&prop=pageprops&ppprop=wikibase_item|disambiguation&redirects=1&format=json&titles="
                      + urllib.parse.quote(name[:1].upper() + name[1:]), ua, timeout=4).get("query", {}).get("pages", {})
        qid = ""
        for p in pages.values():
            props = p.get("pageprops") or {}
            if "disambiguation" in props:
                return ""
            qid = props.get("wikibase_item", "")
        if not qid:
            return ""
        wd = os.environ.get("WIKIDATA_URL", "https://www.wikidata.org/w/api.php")
        ent = _json(f"{wd}?action=wbgetentities&ids={qid}&props=claims&format=json", ua, timeout=4).get("entities", {}).get(qid, {})
        for c in (ent.get("claims") or {}).get("P856", []):
            v = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
            if isinstance(v, str) and v.startswith(("https://", "http://")) and c.get("rank") != "deprecated":
                return v
        return ""
    return _cached(("official", name.lower()), 30 * 86400, go)


# ------------------------------------------------------ quoted answers ----
# A question gets a sentence quoted word for word from a trusted page, with a link
# to it. Nothing is written or reworded here: the code only picks which sentence
# to show. When no sentence clearly answers, the box says so instead of guessing.

_COLOR_WORDS = ("red|orange|yellow|green|blue|purple|violet|pink|brown|black|white|grey|gray|golden|gold|silver|"
                "cream|tan|beige|amber|crimson|scarlet|maroon|turquoise|indigo|ivory|dark|pale|bright|colou?r(?:ed|s)?")
_NUM = r"(?<![A-Za-z])(?:\d[\d,.]*|(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion|dozen)\b)"
_YEAR = r"(?:\b\d{3,4}\b|\bcentury\b|\b\d+(?:st|nd|rd|th) century\b|\bBC\b|\bAD\b)"
_SUPER = {"biggest": "largest|biggest", "largest": "largest|biggest", "smallest": "smallest|tiniest", "tallest": "tallest|highest",
          "highest": "highest|tallest", "longest": "longest", "fastest": "fastest", "oldest": "oldest", "deepest": "deepest",
          "heaviest": "heaviest", "hottest": "hottest", "coldest": "coldest", "closest": "closest|nearest", "first": "first"}
# Verb -> (words that answer it, Wikidata properties that answer it)
_WHO = {"invented": ("invent(?:ed|or|ion)|patent(?:ed)?", ["P61"]), "discovered": ("discover(?:ed|y|er)", ["P61"]),
        "wrote": (r"wr(?:ote|itten|iters?)\b|author(?:s|ed|ship)?\b|draft(?:ed|er|ers|ing)\b|penned", ["P50"]), "painted": ("paint(?:ed|er|ing)", ["P170"]),
        "founded": ("found(?:ed|er|ing)|establish(?:ed)?", ["P112"]), "created": ("creat(?:ed|or)", ["P170"]),
        "built": ("buil[dt]|construct(?:ed|ion)|design(?:ed)?", ["P84"]), "designed": ("design(?:ed|er)", ["P84"]),
        "composed": ("compos(?:ed|er)|wr(?:ote|itten)", ["P86"]), "directed": ("direct(?:ed|or)", ["P57"]),
        "sang": ("s(?:ang|ung|inger)|perform(?:ed|er)|record(?:ed)?", ["P175"]), "sings": ("s(?:ang|ung|inger)|perform(?:ed|er)|record(?:ed)?", ["P175"]),
        "killed": ("kill(?:ed)?|assassinat(?:ed|ion)|shot|murder(?:ed)?", []), "won": ("w[oi]n|winner|champion", ["P1346"]),
        "made": ("ma(?:de|ker)|creat(?:ed|or)|develop(?:ed|er)", ["P170", "P178"]), "named": ("nam(?:ed|ing)", ["P138"])}
_WHEN = {"born": ("born|birth", ["P569"]), "die": ("died|death|killed", ["P570"]), "died": ("died|death|killed", ["P570"]),
         "founded": ("found(?:ed|ing)|establish(?:ed)?", ["P571"]), "built": ("buil[dt]|construct(?:ed|ion)|complet(?:ed|ion)", ["P571", "P1619"]),
         "made": ("ma(?:de|nufactur)|creat(?:ed)|produc(?:ed)", ["P571"]), "invented": ("invent(?:ed|ion)", ["P575"]),
         "discovered": ("discover(?:ed|y)", ["P575"]), "written": ("wr(?:itten|ote)|publish(?:ed)", ["P577"]),
         "published": ("publish(?:ed)", ["P577"]), "released": ("releas(?:ed)", ["P577"]), "signed": ("sign(?:ed|ing)|adopt(?:ed)", ["P585"]),
         "opened": ("open(?:ed|ing)", ["P1619"]), "start": ("beg[au]n|start(?:ed)?|broke out", ["P580"]), "begin": ("beg[au]n|start(?:ed)?|broke out", ["P580"]),
         "end": ("end(?:ed)?|over|surrender(?:ed)?|armistice", ["P582"]), "happen": ("occurr?(?:ed)?|happen(?:ed)?|took place|on", ["P585"]),
         "erupt": ("erupt(?:ed|ion)", []), "sink": ("s[au]nk|sinking", ["P585"]), "land": ("land(?:ed|ing)", ["P585"])}
# "tall" asks Wikidata for height (people, buildings: P2048) and elevation (mountains: P2044).
_MEASURE = {"tall": ("tall|height|high|elevation|metres|meters|feet|ft\\b", ["P2048", "P2044"]), "high": ("high|height|tall|elevation|metres|meters|feet", ["P2044", "P2048"]),
            "big": ("large|big|size|area|diameter|across|long|metres|meters|km|miles|feet", ["P2046"]),
            "large": ("large|big|size|area|diameter|across|metres|meters|km|miles", ["P2046"]),
            "long": ("long|length|km|miles|metres|meters|feet|hours|minutes|days|years", ["P2043"]),
            "heavy": ("weigh|weight|mass|kg|kilograms?|pounds?|lbs?|tonnes?|tons?|grams?", ["P2067"]),
            "old": ("old|age|years|born|founded|built|formed|ago", ["P569", "P571"]),
            "far": ("away|distance|far|km|kilomet|miles|light-years?|au\\b", []), "deep": ("deep|depth|metres|meters|feet|km", ["P4511"]),
            "fast": ("speed|fast|km/h|mph|miles per hour|kilometres per hour|kilometers per hour|per second", []),
            "hot": ("hot|temperature|°|degrees", []), "cold": ("cold|temperature|°|degrees", [])}


# "Who is the current ___" questions: offices and titles one person holds at a time.
_ROLES = {r"champions?": "champion", r"(?:vice )?presidents?": "president", r"prime ministers?|pm": "prime minister",
          r"ceo|chief executive(?: officer)?": "ceo|chief executive", r"mayors?": "mayor", r"governors?": "governor",
          r"kings?": "king", r"queens?": "queen", r"monarchs?": "monarch", r"popes?": "pope", r"chancellors?": "chancellor",
          r"premiers?": "premier", r"(?:head )?coach(?:es)?": "coach", r"(?:team )?captains?": "captain", r"speaker": "speaker",
          r"chair(?:man|woman|person)?": "chair", r"commissioner": "commissioner", r"chief justice": "chief justice",
          r"secretary(?: general| of state)?": "secretary", r"(?:general )?manager": "manager", r"emperor": "emperor",
          r"dalai lama": "dalai lama", r"archbishop of \w+": "archbishop", r"leader": "leader", r"owner": "own",
          r"title ?holder": "champion"}
_ROLE_RX = "|".join(_ROLES)
# Which of those fit each kind of title (the page may be the office, or the country/company/team itself).
ROLE_PIDS = {"president": ["P1308", "P35"], "king": ["P1308", "P35"], "queen": ["P1308", "P35"], "monarch": ["P1308", "P35"],
             "emperor": ["P1308", "P35"], "prime minister": ["P1308", "P6"], "premier": ["P1308", "P6"], "chancellor": ["P1308", "P6"],
             "mayor": ["P1308", "P6"], "governor": ["P1308", "P6"], "ceo|chief executive": ["P1308", "P169"], "chair": ["P1308", "P488"],
             "coach": ["P286"], "captain": ["P634"], "manager": ["P1037", "P286"]}
# Questions that get no "won't guess" box when nothing clearly answers: the page stays as it was.
QUIET_KINDS = {"holder", "yesno", "year", "meaning", "distance"}
_YESNO_SKIP = re.compile(r"(?i)\b(i|me|my|you|your|we|our|us|it|its|this|that|there|he|she|they|them|down|open|closed|today|tonight|"
                         r"tomorrow|now|worth|good|bad|better|best|worse|worst|safe|legit|real|dead|alive|cancel+ed|coming|happening|"
                         r"ok|okay|right|wrong|should)\b")


def _plain_words(text):
    """Content words as typed (for the Wikipedia search), without stemming."""
    return [w for w in re.findall(r"[a-z0-9']+", text.lower()) if w not in _QSTOP and len(w) > 1]


WHY_CUE = r"because|due to|caused by|causes|reason|result of|so that|which is why|this is why|that is why|explains?|scatter\w*|absorb\w*|reflect\w*"
_WHY_LINK = re.compile(r"(?i)\b(?:which is why|this is why|that is why|is why|reason (?:why|that|for)|explains? (?:why|how)|why)\b")
_WHY_BECAUSE = re.compile(r"(?i)\b(?:because|due to|caused by|causes|result of|so that|since|as a result)\b")


def why_title_clash(q, title):
    """"Sky blue" (the colour) for "why is the sky blue": an article named after the question's own words
    put together is about something else, not the reason asked about."""
    qa = question(q) if isinstance(q, str) else q
    if not qa or qa.get("kind") != "why":
        return False
    tw = [w for w in re.findall(r"[a-z0-9']+", re.sub(r"\(.*?\)", "", title or "").lower()) if w not in _QSTOP]
    return bool(tw) and tw == qa["not_title"].split()


def why_ok(qa, sentence):
    """For a why question, the sentence must explain the thing asked about: the thing is named before
    "because"/"due to", or after "which is why"/"the reason". Words merely sitting near each other don't count."""
    thing = [re.compile(rf"(?i)\b{re.escape(w)}") for w in qa.get("thing") or []]
    if not thing:
        return True
    link = _WHY_LINK.search(sentence)
    if link and all(t.search(sentence, link.end()) for t in thing):
        return True
    bec = _WHY_BECAUSE.search(sentence)
    if bec and all(t.search(sentence[:bec.start()]) for t in thing):
        return True
    return False


def _q(rx):
    return re.compile(rx, re.I)


_QUESTIONS = [
    (_q(r"^who(?:'s| is| are| was)(?: the)? (?:current |reigning |present |new |incumbent |acting )?((?:[\w.&'-]+ ){0,4}?(?:" + _ROLE_RX + r")\b.*)$"), "holder"),
    (_q(r"^(?:the )?(?:current |reigning )((?:[\w.&'-]+ ){0,4}?(?:" + _ROLE_RX + r")\b.*)$"), "holder"),
    (_q(r"^how far (?:away )?(?:is|are) (?:the |a |an )?(.+?) from (?:the |a |an )?(.+)$|^(?:what is |what's )?the distance (?:from|between) (?:the )?(.+?) (?:to|and) (?:the )?(.+)$"), "distance"),
    (_q(r"^what colou?rs? (?:is|are|was|were|do|does) (?:a |an |the )?(.+?)(?: come in| have| turn)?$"), "color"),
    (_q(r"^(?:what is|what's) the colou?r of (?:a |an |the )?(.+)$"), "color"),
    (_q(r"^how (?:long|many years) (?:do|does|did|can) (?:a |an |the )?(.+?) live$"), "lifespan"),
    (_q(r"^how long (?:does|do|did|will) (?:it take (?:to |for )?)?(?:a |an |the )?(.+?)(?: take| last| to cook| to grow| to heal)?$"), "duration"),
    (_q(r"^(?:what(?:'s| is| are) )?(?:the )?differences? between (?:a |an |the )?(.+?) and (?:a |an |the )?(.+)$|^(.+?) vs\.? (.+)$"), "diff"),
    (_q(r"^what (?:does|do) (?:the )?(.+?) stand for$"), "acronym"),
    (_q(r"^where (?:can|do|should|could) (?:i|you|we|people) (?:buy|find|get|watch|see|download|go to see) (?:a |an |the )?(.+)$"), "where_find"),
    (_q(r"^how (tall|high|big|large|long|heavy|old|far|deep|fast|hot|cold) (?:is|are|was|were|can|does|do) (?:a |an |the )?(.+?)(?: get| grow| be| go| run| fly| swim| live| last| away)?$"), "measure"),
    (_q(r"^how much (?:does|do|did) (?:a |an |the )?(.+?) weigh$"), "weigh"),
    (_q(r"^how much (?:is|are|does|do|did) (?:a |an |the )?(.+?)(?: cost| costs| worth)?$"), "cost"),
    (_q(r"^(?:what is |what's )?(?:the )?(height|length|weight|size|age|depth|speed|temperature|area) of (?:a |an |the )?(.+)$"), "measure_of"),
    (_q(r"^(?:what is |what's )?(?:the )?population of (.+)$|^how many people live in (.+)$|^(.+?) population$"), "population"),
    (_q(r"^(?:what is |what's )?(?:the )?capital (?:city )?of (.+)$|^(?:what is |what's )?(.+?)(?:'s|s') capital$"), "capital"),
    (_q(r"^how many (\w+) (?:does|do|did|is|are|was|were|has|have) (?:a |an |the )?(.+?)(?: have| has| had| there)?$"), "count"),
    (_q(r"^how many (\w+) (?:are|were) (?:there )?in (?:a |an |the )?(.+)$"), "count"),
    (_q(r"^who (" + "|".join(_WHO) + r") (?:the |a |an )?(.+)$"), "who"),
    (_q(r"^who (?:was|were) the first (.+)$"), "first"),
    (_q(r"^when (?:was|were|is|did|does) (?:the |a |an )?(.+?) (" + "|".join(_WHEN) + r")$"), "when"),
    (_q(r"^(?:in )?what year (?:was|were|did) (?:the |a |an )?(.+?) (" + "|".join(_WHEN) + r")$"), "when"),
    (_q(r"^(?:in )?what year (?:was|were|did|is) (?:the |a |an )?(.+)$|^when (?:did|was|were) (?:the |a |an )?(.+)$"), "year"),
    (_q(r"^when (?:is|are) (.+)$"), "when_is"),
    (_q(r"^where (?:was|were|is) (?:the |a |an )?(.+?) (born|buried|made|invented|built|found|discovered|signed)$"), "where_verb"),
    (_q(r"^where (?:is|are|was|were) (?:the |a |an )?(.+?)(?: located| from)?$"), "where"),
    (_q(r"^where (?:do|does|did) (?:the |a |an )?(.+?) (live|come from|grow|originate)$"), "where_live"),
    (_q(r"^what (?:do|does|did) (?:the |a |an )?(.+?) (eat|eats)$"), "eat"),
    (_q(r"^(?:what|which) (?:is|was|are) the (" + "|".join(_SUPER) + r") (.+?)(?: in the world| on earth| ever| of all time)?$"), "super"),
    (_q(r"^why (is|are|do|does|did|was|were|can't|can|don't|doesn't) (?:the |a |an )?(.+)$"), "why"),
    (_q(r"^what (?:is|are) (?:a |an |the )?(.+?) made (?:of|from)$"), "made_of"),
    (_q(r"^(?:is|are|was|were|can|do|does|did|has|have) (.+)$"), "yesno"),
]

_WHERE_VERB = {"born": ("born", ["P19"]), "buried": ("buried|interred|grave", ["P119"]), "made": ("made|produced|manufactured", ["P495"]),
               "invented": ("invented", ["P495"]), "built": ("built|located", ["P131", "P17"]), "found": ("found|native|live", []),
               "discovered": ("discovered|found", []), "signed": ("signed", ["P276"])}


def question(q):
    """Read a question. Returns {"q", "subject", "cue", "need", "pids", "kind"} or None.

    subject: the words to look up. cue: a pattern a sentence must contain to answer.
    need: an extra pattern the sentence must also contain (a number, a year, a colour)."""
    s = " ".join(re.sub(r"[?!.]+$", "", (q or "").strip()).split())
    m = re.match(r"(?i)^what (?:does|do|did) (?:the )?(?:word |phrase |term |saying )?[\"']?(.+?)[\"']? mean$", s)
    if m and 6 <= len(s) <= 140:
        # Wiktionary answers first (the dictionary box); this only runs when it had nothing.
        subj = m.group(1).strip()
        if subj and len(subj) <= 60:
            return {"q": s, "subject": subj, "cue": r"means|meaning|refers? to|is a|is an|are|term|phrase|expression|translat\w*|literally",
                    "need": "", "all": _subject_words(subj), "pids": [], "kind": "meaning", "search": subj}
    if not (6 <= len(s) <= 140) or not re.match(r"(?i)(what|who|when|where|why|which|how|in what|is|are|was|were|can|do|does|did|has|have|the current|current|the reigning|reigning|differences? between|.+ vs\.? |(?:the )?(?:population|capital|height|length|weight|size|depth|area) of)\b|.+ (population|capital)$", s):
        return None
    if re.search(r"(?i)\b(near me|nearby|nearest|open now|define|meaning of|mean$)", s) or weather_query(s) is not None:
        return None
    for rx, kind in _QUESTIONS:
        m = rx.match(s)
        if not m:
            continue
        g = [x for x in m.groups() if x]
        subj, cue, need, pids = "", "", "", []
        if kind == "holder":
            subj = re.sub(r"(?i)\b(right now|now|today|currently|at the moment|in \d{4}|this year)\b", "", g[0]).strip(" ,")
            role = next((v for k, v in _ROLES.items() if re.search(rf"(?i)\b(?:{k})\b", subj)), "")
            if not role or (role == "own" and not re.search(r"(?i)\bowner of\b", subj)):
                continue
            cue = r"current(?:ly)?|incumbent|reigning"
            cue2 = r"serv(?:es|ing) as|has served as|holds? the|has held|has been the"     # only when no sentence says "current"
            pids = ROLE_PIDS.get(role, ["P1308"])
            need = r"(?-i:\b[A-Z][a-z'’.-]+(?:\s+(?:[a-z]{2,3}\s+)?[A-Z][\w'’.-]+)+)"
            subj = re.sub(r"(?i)^(?:the|a|an) ", "", subj)
            words = _subject_words(subj)
            # "WWE champion" is answered on the "WWE Championship" page
            search = re.sub(r"(?i)\bchampion\b(?!ship)", "championship", subj) if role == "champion" else subj
            return {"q": s, "subject": subj, "cue": cue, "need": need, "pids": pids, "kind": kind, "search": search,
                    "role": role, "cue2": cue2, "all_or_title": words}
        if kind == "distance":
            a, b = g[0], g[1]
            a = re.sub(r"(?i)^(?:the|a|an) ", "", a.strip())
            b = re.sub(r"(?i)^(?:the|a|an) ", "", b.strip())
            cue, _ = _MEASURE["far"]
            words = _subject_words(f"{a} {b}")
            if not words or len(words) > 6:
                return None
            # The subject's own article first, then Wikipedia's search for the distance itself ("Lunar distance"
            # for the Moon), so a second, separately written article can back up the number.
            return {"q": s, "subject": f"{a} {b}", "cue": cue, "need": _NUM, "pids": [], "kind": kind,
                    "search": f"{a} {b} distance", "lead": a, "all": _subject_words(b), "all_or_title": _subject_words(a)}
        if kind == "year":
            subj = re.sub(r"(?i)^(?:the|a|an) ", "", g[0].strip())
            words = _subject_words(subj)
            if not words or len(words) > 6 or re.fullmatch(r"(?i)it|this|that", subj) or re.search(r"(?i)\b(?:this|last|next) year\b", subj):
                return None
            return {"q": s, "subject": subj, "cue": "", "need": _YEAR, "pids": [], "kind": kind,
                    "search": " ".join(_plain_words(subj)), "all_or_title": words[:1], "min_hits": (len(words) + 1) // 2}
        if kind == "yesno":
            if _YESNO_SKIP.search(g[0]) or weather_query(s) is not None:
                return None
            words = _subject_words(g[0])
            if not (2 <= len(words) <= 5):
                return None
            # Every word of the question must be in the sentence; the sentence is shown, never a made-up yes or no.
            return {"q": s, "subject": " ".join(words), "cue": "|".join(re.escape(w) for w in words[1:]),
                    "need": "", "pids": [], "kind": kind, "search": " ".join(_plain_words(g[0])), "all": words[1:], "all_or_title": words[:1]}
        if kind == "color":
            subj, cue, need = g[0], _COLOR_WORDS, ""
        elif kind == "measure":
            adj, subj = g[0].lower(), g[1]
            cue, pids = _MEASURE[adj]
            need = _NUM
        elif kind == "weigh":
            subj, (cue, pids), need = g[0], _MEASURE["heavy"], _NUM
        elif kind == "measure_of":
            noun, subj = g[0].lower(), g[1]
            adj = {"height": "tall", "length": "long", "weight": "heavy", "size": "big", "age": "old", "depth": "deep",
                   "speed": "fast", "temperature": "hot", "area": "large"}[noun]
            cue, pids = _MEASURE[adj]
            need = _NUM
        elif kind == "population":
            subj, cue, need, pids = g[0], "population|inhabitants|residents|people", _NUM, ["P1082"]
        elif kind == "capital":
            subj, cue, pids = g[0], "capital", ["P36"]
        elif kind == "count":
            thing, subj = g[0].lower(), g[1]
            # "how many bones are in the human body" is read by the first pattern, so its subject
            # came out as "in the human body"; the place words go, leaving "human body".
            subj = re.sub(r"(?i)^(?:in|inside|on) (?:the |a |an )?(?=\w)", "", subj)
            stem = re.sub(r"(ies|es|s)$", "", thing)
            # "how many legs does a spider have" quoted "legs are on average 5 or 6 times the length of its
            # body". The number has to count the thing itself: "eight legs", "four pairs of legs", "the number of legs is 8".
            st = re.escape(stem)
            cue = rf"{st}\w*"
            need = (rf"{_NUM}(?:\s+pairs?\s+of)?(?:\s+(?!times\b|percent\b|per\b|or\b|to\b)[\w-]+){{0,2}}?\s+{st}\w*\b"
                    rf"|\bnumber of {st}\w*\s+(?:is|was|are)\s+(?:about |around |roughly |approximately )?{_NUM}")
        elif kind == "who":
            verb, subj = g[0].lower(), g[1]
            cue, pids = _WHO[verb]
        elif kind == "first":
            subj, cue = "first " + g[0], "first"
        elif kind == "when":
            subj, verb = g[0], g[1].lower()
            cue, pids = _WHEN[verb]
            need = _YEAR
        elif kind == "when_is":
            subj, cue, need = g[0], "celebrated|observed|held|falls|takes place|on the|each year|annually|begins|starts", r"\b(?:january|february|march|april|may|june|july|august|september|october|november|december|monday|tuesday|wednesday|thursday|friday|saturday|sunday|\d{1,2}(?:st|nd|rd|th)?)\b"
        elif kind == "where_verb":
            subj, verb = g[0], g[1].lower()
            cue, pids = _WHERE_VERB[verb]
        elif kind == "where":
            subj, cue, pids = g[0], "located|lies|situated|in the|is in|found in|borders?|north|south|east|west|capital", ["P131", "P17"]
        elif kind == "where_live":
            subj, cue = g[0], "live|lives|native|found in|habitat|range|originat|grow|grows|from"
        elif kind == "eat":
            subj, cue = g[0], "eat|eats|diet|feed|feeds|prey|herbivor|carnivor|omnivor|graze"
        elif kind == "super":
            adj, subj = g[0].lower(), g[1]
            cue = _SUPER[adj]
            subj = f"{adj} {subj}"
        elif kind == "why":
            # "why is the sky blue": the thing (sky) and what's asked about it (blue). The answer has to
            # explain the thing: "The sky appears blue because..." or "...which is why the sky is blue",
            # never a sentence that only uses the words ("...known as the albicelestes due to the sky blue
            # striping", from the colour's own article).
            verb, rest = g[0].lower(), g[1]
            ws = [w for w in re.findall(r"[a-z0-9']+", rest.lower())]
            content = [w for w in ws if w not in _QSTOP]
            if verb in ("is", "are", "was", "were") and len(content) >= 2:
                thing, prop = content[:-1], content[-1:]
            elif len(content) >= 2:
                thing, prop = content[:1], content[1:]
            else:
                thing, prop = content, []
            stem = lambda w: re.sub(r"(?<=\w{3})(?:es|s)$", "", w)
            subj = rest
            cue = WHY_CUE
            return {"q": s, "subject": re.sub(r"(?i)^(?:the|a|an) ", "", subj.strip()), "cue": cue, "need": "", "pids": [], "kind": kind,
                    "search": s, "all": [re.sub(r"^colou?r$", "colo", stem(w)) for w in prop][-1:] if verb in ("is", "are", "was", "were") else [],
                    "thing": [stem(w) for w in thing],
                    "not_title": " ".join(content)}
        elif kind == "made_of":
            subj, cue = g[0], "made (?:of|from|with)|consists? of|composed of|ingredients|contains?"
        elif kind == "duration":
            subj, cue, need = g[0], "takes?|took|lasts?|lasted|seconds|minutes|hours|days|weeks|months|years", _NUM
        elif kind == "diff":
            a, b = g[0], g[1]
            subj = a
            bw = [w for w in re.findall(r"[a-z0-9]+", b.lower()) if w not in _QSTOP] or [b.lower()]
            cue = "|".join(re.escape(re.sub(r"(?<=\w{3})(?:es|s)$", "", w)) for w in bw)
            # "generally/usually ...; the term toad ..." names the differences; count it too.
            need = (r"(?:\b(?:differ\w*|unlike|whereas|while|distinct\w*|compared|contrast|rather than|instead of|not the same|but|"
                    r"generally|usually|typically|tend\w* to)\b|;\s)")
        elif kind == "acronym":
            subj, cue = g[0], r"stands? for|short for|abbreviat\w*|acronym|initialism|means"
        elif kind == "where_find":
            subj, cue = g[0], r"sold|available|found|buy|purchase|stores?|shops?|streaming|watch|download|grown|native|lives?"
        elif kind == "cost":
            subj, cue, need = g[0], r"costs?|price[sd]?|priced|dollars?|\$|usd|euros?|pounds?|cents?", _NUM
        elif kind == "lifespan":
            # "Individuals live up to eighty years" can sit deep in a species article: see pos_limit below
            # "hatchlings spend the first three to five years of their lives..." matched "live" + "years".
            # Only a sentence about how long they live counts, never one about a stage of life.
            subj, need = g[0], _NUM
            cue = (r"lifespans?|life ?spans?|life expectancy|longevity|live (?:up )?to|lives? (?:for|about|around|over|more than|as long as|"
                   r"between|beyond|past|well over|to be)|live \d|years old|old age|age of \d|oldest known|can reach (?:an )?age")
        subj = re.sub(r"(?i)^(?:the|a|an) ", "", subj.strip(" ,'\"")).strip()
        if not subj or len(subj) > 80:
            return None
        search = f"{subj} {g[0]}" if kind == "count" else subj     # "bones" + "human body" finds Human skeleton
        return {"q": s, "subject": subj, "cue": cue, "need": need, "pids": pids, "kind": kind, "search": search,
                **({"pos_limit": 400} if kind == "lifespan" else {}),
                # "spider legs" found only the daddy long-legs articles; the subject's own article ("Spider") is read first.
                **({"lead": re.sub(r"(?i)^(?:in|on|of|at) (?:the |a |an )?", "", subj)} if kind == "count" else {})}
    return None


_SENT_SPLIT = re.compile(r"(?<=[.!?])[\"”’)]?\s+(?=[\"“(]?[A-Z0-9])")
_ABBR = re.compile(r"\b(?:Mr|Mrs|Ms|Dr|St|Mt|Jr|Sr|Inc|Ltd|Co|vs|approx|c|ca|e\.g|i\.e|U\.S|U\.K|No|Fig|Gen|Gov|Lt|Col|Rev|Prof)\.$")


def sentences(text):
    """Split plain text into whole sentences, word for word. Headings and lists are skipped."""
    out = []
    for para in (text or "").split("\n"):
        para = para.strip()
        if not para or para.startswith("=") or len(para) < 25:
            continue
        parts, buf = _SENT_SPLIT.split(para), ""
        for p in parts:
            buf = f"{buf} {p}".strip() if buf else p
            if _ABBR.search(buf) or (re.search(r"\b[A-Z]\.$", buf) and not re.search(r"\d\s?[KCF]\.$", buf)):
                continue       # "Mt. Everest", "J. K. Rowling": not the end of a sentence ("about 4,100 K." is)
            out.append(buf)
            buf = ""
        if buf:
            out.append(buf)
    return out


_QSTOP = set("a an the of in on at to for is are was were be been do does did what who when where why which how many much "
             "and or with by from about it its this that there their have has had can could will would".split())


def _subject_words(subject):
    """Topic words, with plurals cut back so "pandas" also finds "panda" (matching is by word start)."""
    return [re.sub(r"(?<=\w{3})(?:es|s)$", "", w) for w in re.findall(r"[a-z0-9]+", subject.lower()) if w not in _QSTOP and len(w) > 1]


_PARTS = (r"base ?camps?|camps?|region|area|valley|glacier|trail|trek|route|expeditions?|museum|airport|station|park|"
          r"national park|visitor cent(?:er|re)|village|town|county|district|reserve|massif|foothills|tunnel|hotel|lodge")


def _part_of(subject, low):
    """True when the sentence uses the subject's name for something next to it ("Everest base camp",
    "the Everest region") and never for the subject on its own."""
    words = _subject_words(subject)
    if not words:
        return False
    name = r"\s+".join(re.escape(w) for w in words[-2:] if w not in ("mount", "mt", "lake", "river"))
    if not name:
        return False
    uses = list(re.finditer(rf"\b{name}\w*(\s+(?:{_PARTS})\b)?", low))
    return bool(uses) and all(m.group(1) for m in uses)


_NOT_HOT = re.compile(r"(?i)\b(?:coolest|cooler|coldest|colder|minimum|lowest)\b")
_NOT_COLD = re.compile(r"(?i)\b(?:hottest|hotter|warmest|warmer|maximum|highest)\b")
_QUANTITY = re.compile(r"\d[\d,.]*\s*(?:\(|\[)?\s*(?:m|km|cm|mm|ft|feet|foot|metres?|meters?|miles?|mi|kilometres?|kilometers?|"
                       r"inches|in|kg|g|lb|lbs|pounds?|tons?|tonnes?|kilograms?|grams?|ounces?|oz|yards?|yd)\b", re.I)


def part_title(qa, title):
    """For a measuring question, an article about something next to the subject ("Everest base camps" for
    "how tall is mount everest") measures that thing, not the subject (the box once quoted it)."""
    return qa.get("kind") in ("measure", "measure_of", "weigh") and _part_of(qa["subject"], (title or "").lower())


_LIFE_STAGE = re.compile(r"(?i)\b(?:maturity|mature|hatchlings?|juveniles?|incubat\w*|gestation|spend the first|first (?:\w+ )?(?:to \w+ )?years)\b")
_LIFE_LONG = re.compile(r"(?i)\b(?:lifespans?|life ?span|life expectancy|live (?:up )?to|lives? (?:for|about|around|over|more than|up to)|in the wild)\b")
_DIFF_NONE = re.compile(r"(?i)\b(?:informal|purely cosmetic|cosmetic|no taxonomic|not much difference|arbitrary|no (?:real|scientific|clear) "
                        r"(?:difference|distinction)|has no \w* ?justification)\b")
_ETYMOLOGY = re.compile(r"(?i)\b(?:name|word|term)s? (?:\w+ ){0,3}(?:comes?|came|derives?|derived|originates?) from\b|\bfrom (?:the )?(?:ancient |old |middle |late )?"
                        r"(?:greek|latin|french|german|norse|english|arabic|sanskrit)\b|\betymolog")
_DIET = re.compile(r"(?i)\bdiet\b|\b(?:feeds?|lives?|subsists?) (?:almost |nearly )?(?:mainly|mostly|entirely|exclusively|chiefly|primarily|largely) on\b|"
                   r"\b(?:eats?|feeds? on) (?:mainly|mostly|almost|only)\b")
FOOD_COLOR_RX = r"\b(?:brown|white|black|red|green|yellow|golden)\s+(?:sugar|rice|bread|pepper|wine|tea|beans?|onions?|lentils?|flour|vinegar|syrup|cabbage|chil[ie]s?|meat)\b"
_FOOD_COLOR = re.compile(FOOD_COLOR_RX, re.I)
_BINOMIAL = re.compile(r"\([A-Z][a-z]+ [a-z]{3,}\)")
_EXAMPLE = re.compile(r"(?i)\b(?:for example|for instance|such as|an exception|exceptions?|e\.g\.)\b")
_DIFF_GENERAL = re.compile(r"(?i)\b(?:main|key|biggest|major|chief) differences?\b|\b(?:usually|generally|typically|tend to)\b.*\b(?:whereas|while|;|but|unlike)|;.*\b(?:usually|generally|typically)\b")
_DIFF_TRAIT = re.compile(r"(?i)\b(?:skins?|legs?|size|smaller|larger|bigger|shorter|longer|taller|heavier|lighter|smooth|rough|dry|"
                         r"moist|wet|warty|aquatic|terrestrial|habitat|water|land|colou?rs?|shape|teeth|snout|tail|wings?|fur|feathers|"
                         r"scales|diet|eggs?|bodies|body|faster|slower|warmer|colder)\b")


def best_sentence(qa, text, title="", first_bonus=True):
    """The one sentence of text that best answers the question, or ("", 0). Never reworded."""
    got = scored_sentences(qa, text, title, first_bonus)
    return got[0] if got else ("", 0.0)


def scored_sentences(qa, text, title="", first_bonus=True):
    """Every sentence that could answer the question, best first, as [(sentence, score)]."""
    cue = re.compile(rf"(?i)\b(?:{qa['cue']})") if qa["cue"] else None
    need = re.compile(rf"(?i){qa['need']}") if qa["need"] else None
    words = _subject_words(qa["subject"])
    tw = set(_subject_words(title))
    must = [re.compile(rf"(?i)\b{re.escape(w)}") for w in qa.get("all", [])]
    must_t = [w for w in qa.get("all_or_title", [])]
    found = []
    for i, s in enumerate(sentences(text)[:400]):
        if not (30 <= len(s) <= 420) or s.count("(") != s.count(")"):
            continue
        if cue and not cue.search(s):
            continue
        if any(not m.search(s) for m in must):
            continue       # every word of the question must be in the sentence itself
        if any(not re.search(rf"(?i)\b{re.escape(w)}", s) and not (i < 60 and any(t.startswith(w) or w.startswith(t) for t in tw))
               for w in must_t):
            continue       # ...or, for the thing asked about, be the page's own subject
        if need and not need.search(s if qa.get("kind") != "color" else _FOOD_COLOR.sub(" ", s)):
            continue       # "brown sugar" in a recipe names a sugar, not the colour of the pudding
        if qa.get("kind") == "why" and not why_ok(qa, s):
            continue
        if qa.get("kind") == "lifespan" and _LIFE_STAGE.search(s) and not _LIFE_LONG.search(s):
            continue       # about growing up (maturity, hatchlings), not about how long they live
        low = s.lower()
        hits = sum(1 for w in words if re.search(rf"\b{re.escape(w)}", low))
        # A sentence about the page's own subject may say "It" instead of the name.
        if hits == 0:
            on_page = tw and i < qa.get("pos_limit", 60) and all(any(t.startswith(w) or w.startswith(t) for t in tw) for w in words)
            # A count stated on a page about part of the subject
            # ("there are 206 bones" on Human skeleton) counts when the title shares a subject word.
            part_page = qa.get("kind") == "count" and tw and i < qa.get("pos_limit", 60) and \
                any(any(t.startswith(w) or w.startswith(t) for t in tw) for w in words)
            if not (on_page or part_page):
                continue
            hits = 1       # on the subject's own page, the sentence is about the subject
        if hits < qa.get("min_hits", 0):
            continue
        # Cue words count, but only twice: a sentence listing many heights isn't a better answer.
        sc = 2.0 + hits + min(2, len(cue.findall(s))) * 0.5 if cue else 1.0 + hits
        if qa.get("kind") in ("measure", "measure_of", "weigh") and _part_of(qa["subject"], low):
            sc -= 1.5      # "Everest base camp is at 5,364 m" measures a place near the subject, not the subject
        if qa.get("kind") in ("measure", "measure_of", "weigh") and _QUANTITY.search(s):
            sc += 1.5      # a number with a unit is the answer itself; "a climb of the entire height ... in 1990" isn't
        if qa.get("kind") in ("measure", "measure_of") and qa["cue"] in (_MEASURE["hot"][0], _MEASURE["cold"][0]):
            # "how hot is the sun" quoted "The coolest layer of the Sun is a temperature minimum region ... 4,100 K":
            # the opposite extreme of one part isn't how hot the thing is (and the other way round for "how cold").
            other = _NOT_HOT if qa["cue"] == _MEASURE["hot"][0] else _NOT_COLD
            if other.search(s):
                sc -= 2.5
        if qa.get("kind") not in ("meaning", "acronym") and _ETYMOLOGY.search(s):
            sc -= 2.5      # where a name comes from ("from Ancient Greek ... 'crimson-feathered'") isn't the answer
        if qa.get("kind") == "eat" and _DIET.search(s):
            sc += 1.5      # "its diet is almost entirely bamboo" beats "a thumb ... helps in holding bamboo"
        if qa.get("kind") == "diff":
            if _DIFF_NONE.search(s):
                sc -= 2.0  # "the distinction is informal / purely cosmetic" says there's no real line, not what differs
            if _BINOMIAL.search(s) or _EXAMPLE.search(s):
                sc -= 2.5  # one species as an example or exception ("The European fire-bellied toad (Bombina bombina)...")
            if _DIFF_GENERAL.search(s):
                sc += 1.0  # a general contrast: "the main difference", "frogs usually ...; toads generally ..."
            sc += min(2.0, 0.75 * len(_DIFF_TRAIT.findall(s)))   # names traits that differ: skin, legs, size, habitat...
        if first_bonus:
            sc += max(0.0, 1.5 - i * 0.05)        # the article's opening usually states the main facts
        if re.match(r"(?i)(however|but|although|also|this|these|it|they|he|she|many|some|others|other)\b", s):
            sc -= 0.4
        if re.match(r"(?i)(on the other hand|in contrast|by contrast|conversely|instead|therefore|thus|similarly|likewise|meanwhile)\b", s):
            sc -= 1.5      # answers the sentence before it, so it reads oddly on its own ("On the other hand, the ... distance")
        found.append((s, sc))
    if not found and qa.get("cue2"):
        return scored_sentences({**qa, "cue": qa["cue2"], "cue2": ""}, text, title, first_bonus)
    found.sort(key=lambda x: -x[1])
    return found


# Trust Wikipedia's own warnings. Editors tag a section or a whole article as
# disputed, out of date, original research and so on, and tag single sentences "citation needed" or
# "dubious". The plain text we quote from hides those tags, so the article's source (wikitext) is read
# in the same request, and flagged sections and sentences are left out before a sentence is picked.
_FLAG_BLOCK = (r"disputed|disputed[ _-]section|pov|pov[ _-]section|npov|factual[ _-]accuracy|accuracy|contradict(?:ory|s)?|"
               r"self[ _-]contradictory|update|update[ _-]section|outdated|out[ _-]of[ _-]date|unreliable[ _-]sources|"
               r"original[ _-]research|original[ _-]research[ _-]section|hoax|speculation|misleading|expert[ _-]needed")
_FLAG_INLINE = (r"citation[ _]needed|cn|fact|dubious|dubious[ _]–[ _]discuss|disputed[ _-]inline|better[ _]source[ _]needed|bsn|"
                r"failed[ _]verification|verification[ _]failed|according[ _]to[ _]whom|by[ _]whom|update[ _]inline|"
                r"update[ _]after|contradictory[ _]inline|unreliable[ _]source\??|self[ _-]published[ _]inline|"
                r"outdated[ _]inline|irrelevant[ _]citation|not[ _]in[ _]citation[ _]given")
_FLAG_BLOCK_RE = re.compile(rf"(?i)\{{\{{\s*(?:{_FLAG_BLOCK})\s*(?:\||\}}\}})")
_FLAG_INLINE_RE = re.compile(rf"(?i)\{{\{{\s*(?:{_FLAG_INLINE})\s*(?:\||\}}\}})")
# For a whole article only the "is it true?" warnings count; an article-wide "needs updating" note is too common
# (and too vague) to drop a whole article for, so only update tags on a section or a sentence count.
_FLAG_WHOLE_RE = re.compile(r"(?i)\{\{\s*(?:disputed|pov|npov|factual[ _-]accuracy|accuracy|contradict(?:ory|s)?|self[ _-]contradictory|"
                            r"unreliable[ _-]sources|original[ _-]research|hoax|misleading)\s*(?:\||\}\})")
_HEAD_RE = re.compile(r"(?m)^(={2,6})\s*(.*?)\s*\1\s*$")


def _flat_words(s):
    return " ".join(re.findall(r"[a-z0-9]+", s.lower()))


def _wikitext_plain(w):
    w = re.sub(r"(?is)<ref[^>/]*/>|<ref[^>]*>.*?</ref>|<!--.*?-->", "", w)
    for _ in range(3):
        w = re.sub(r"\{\{[^{}]*\}\}", "", w)
    w = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", w)
    return re.sub(r"'{2,}", "", w)


def wiki_flags(wikitext):
    """(whole article flagged, flagged section headings, flagged sentence phrases) from an article's source."""
    if not wikitext:
        return False, set(), []
    heads = list(_HEAD_RE.finditer(wikitext))
    lead_end = heads[0].start() if heads else len(wikitext)
    whole = bool(_FLAG_WHOLE_RE.search(wikitext[:lead_end]))
    flagged = set()
    for i, h in enumerate(heads):
        body_end = heads[i + 1].start() if i + 1 < len(heads) else len(wikitext)
        if _FLAG_BLOCK_RE.search(wikitext[h.end():body_end]):
            flagged.add(_flat_words(_wikitext_plain(h.group(2))))
    phrases = []
    for m in _FLAG_INLINE_RE.finditer(wikitext):
        before = _wikitext_plain(wikitext[max(0, m.start() - 800):m.start()])
        before = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(])|\n", before)[-1]
        words = re.findall(r"[a-z0-9]+", before.lower())[-6:]
        if len(words) >= 3:
            phrases.append(" ".join(words))
    return whole, flagged, phrases


def drop_flagged(text, wikitext):
    """The article's plain text without the sections and sentences Wikipedia's editors flagged."""
    whole, flagged, phrases = wiki_flags(wikitext)
    if whole:
        return ""
    if not flagged and not phrases:
        return text
    out, skip_level = [], 0
    for line in text.split("\n"):
        h = re.match(r"^(={2,6})\s*(.*?)\s*\1\s*$", line.strip())
        if h:
            level = len(h.group(1))
            if skip_level and level > skip_level:
                continue                                     # a subsection of a flagged section
            skip_level = level if _flat_words(h.group(2)) in flagged else 0
            out.append(line)
            continue
        if skip_level:
            continue
        if phrases and line.strip():
            parts = _SENT_SPLIT.split(line)
            line = " ".join(p for p in parts if not any(ph in _flat_words(p) for ph in phrases))
        out.append(line)
    return "\n".join(out)


def _wiki_text(base, title, ua):
    p = {"action": "query", "prop": "extracts|revisions", "explaintext": 1, "exsectionformat": "wiki", "redirects": 1,
         "rvprop": "content", "rvslots": "main", "titles": title, "format": "json", "formatversion": 2}
    pages = _json(base + "?" + urllib.parse.urlencode(p), ua, timeout=4).get("query", {}).get("pages", []) or []
    if isinstance(pages, dict):
        pages = list(pages.values())
    for pg in pages:
        if pg.get("extract"):
            text = pg["extract"][:120_000]
            try:
                src = ((pg.get("revisions") or [{}])[0].get("slots", {}).get("main", {}) or {}).get("content", "")
                text = drop_flagged(text, src)
            except Exception:
                pass                         # no source to read: quote as before
            return (pg.get("title", title), text) if text.strip() else ("", "")
    return ("", "")


_SKIP_TITLE = re.compile(r"(?i)\b(disambiguation|list of|in popular culture|\((?:song|film|album|band|tv series|novel|video game)\))")


def qa_pages(qa, lang, ua, n=3):
    """wiki_pages for a parsed question: a count question reads the subject's own article first."""
    return wiki_pages(qa["search"], lang, ua, n, lead=qa.get("lead", ""))


def wiki_pages(search, lang, ua, n=3, lead=""):
    """Up to n Wikipedia articles that may answer a question, as [(title, plain text)].
    The page named exactly like the subject comes first (Wikipedia's redirects send
    "Figgy pudding" to Christmas pudding), then the top search results. With lead, the article
    named like lead ("Spider" for "spider legs") comes before everything else."""
    base = os.environ.get("WIKIPEDIA_URL", f"https://{lang}.wikipedia.org/w/api.php")

    def go():
        titles = ([lead[:1].upper() + lead[1:]] if lead else []) + [search[:1].upper() + search[1:]]
        p = {"action": "query", "list": "search", "srsearch": search, "srlimit": 5, "format": "json", "srprop": ""}
        try:
            res = _json(base + "?" + urllib.parse.urlencode(p), ua, timeout=4).get("query", {}).get("search", []) or []
        except Exception:
            res = []
        else:
            failed[0] = False
        titles += [r.get("title", "") for r in res if r.get("title") and not _SKIP_TITLE.search(r["title"])]
        out, seen = [], set()
        with cf.ThreadPoolExecutor(max_workers=3) as ex:
            got = list(ex.map(lambda t: _quiet_text(base, t, ua), titles[:n + 1 + bool(lead)]))
        for title, text in got:
            if title is None:
                failed[0] = True       # the article didn't load (slow or busy), which isn't the same as no article
                continue
            if text and title not in seen and not _SKIP_TITLE.search(title):
                seen.add(title)
                out.append((title, text))
        return out[:n]
    # A list missing an article that didn't load is kept 10 minutes, not a day, so one slow moment (such as right
    # after an update, when the daily "Try asking" check runs) doesn't leave a question without its article all day.
    failed = [True]
    return _cached(("wqa3", lang, search.lower(), lead.lower()), 86400, go, short=(600, lambda _v: failed[0]))


def _quiet_text(base, title, ua):
    """(title, text); ("", "") when there's no such article; (None, "") when it didn't load."""
    try:
        return _wiki_text(base, title, ua)
    except Exception:
        return (None, "")




def wiki_suggest(q, lang, ua):
    """Wikipedia's own spelling suggestion for a search ("photosynthsis" -> "photosynthesis"), or ""."""
    base = os.environ.get("WIKIPEDIA_URL", f"https://{lang}.wikipedia.org/w/api.php")

    def go():
        p = {"action": "query", "list": "search", "srsearch": q, "srinfo": "suggestion", "srlimit": 1, "srprop": "", "format": "json"}
        sug = (_json(base + "?" + urllib.parse.urlencode(p), ua, timeout=3).get("query", {}).get("searchinfo") or {}).get("suggestion", "")
        return sug if isinstance(sug, str) else ""
    sug = _cached(("sug", lang, q.lower()), 86400, go)
    if not _typo_fix(q, sug):
        return ""
    # A word that's already a real, common word ("like" in "how to draw like marvel comics") is
    # never "corrected": Wikipedia finds it in thousands of articles.
    a, b = re.findall(r"[\w']+", q.lower()), re.findall(r"[\w']+", sug.lower())
    for x, y in zip(a, b):
        if x != y and _word_hits(x, lang, ua) >= 2000:
            return ""
    return sug


def _word_hits(word, lang, ua):
    base = os.environ.get("WIKIPEDIA_URL", f"https://{lang}.wikipedia.org/w/api.php")

    def go():
        p = {"action": "query", "list": "search", "srsearch": word, "srinfo": "totalhits", "srlimit": 1, "srprop": "",
             "srwhat": "text", "format": "json"}
        try:
            return int((_json(base + "?" + urllib.parse.urlencode(p), ua, timeout=3).get("query", {}).get("searchinfo") or {}).get("totalhits", 0))
        except Exception:
            return 0
    return _cached(("hits", lang, word), 7 * 86400, go)


def _typo_fix(q, sug):
    """Only spelling fixes: same number of words, at most two changed, each one a close match."""
    import difflib
    a, b = re.findall(r"[\w']+", (q or "").lower()), re.findall(r"[\w']+", (sug or "").lower())
    if not b or len(a) != len(b) or a == b:
        return False
    changed = [(x, y) for x, y in zip(a, b) if x != y]
    return len(changed) <= 2 and all(len(x) >= 4 and difflib.SequenceMatcher(None, x, y).ratio() >= 0.75 for x, y in changed)


def text_fragment(url, sentence):
    """Link straight to the quoted sentence: browsers that support it scroll to and highlight it."""
    w = sentence.split()
    enc = lambda t: urllib.parse.quote(t, safe="").replace("-", "%2D")
    frag = enc(" ".join(w)) if len(w) <= 8 else f"{enc(' '.join(w[:5]))},{enc(' '.join(w[-3:]))}"
    return f"{url.split('#')[0]}#:~:text={frag}"


def wikidata_props(qid, pids, ua):
    """Just the asked-for Wikidata facts, as [(label, value, link)]."""
    if not pids:
        return []
    labels = {p: l for p, l in _PROPS + _QA_PROPS}
    return wikidata_facts(qid, ua, [(p, labels.get(p, p)) for p in pids], limit=3)


_HOLDER_LABELS = {"P1308": "Holder now", "P35": "Head of state", "P6": "Head of government", "P169": "CEO", "P488": "Chair",
                  "P286": "Head coach", "P634": "Captain", "P1037": "Director or manager"}


def current_holders(qid, ua, pids=None):
    """Who holds an office or title now, from Wikidata: statements with no end date, the
    "preferred" one first. Returns [(label, name)], one per property, only when exactly one
    person fits (two current holders means Wikidata isn't sure, so nothing is shown)."""
    if not re.fullmatch(r"Q\d{1,12}", qid or ""):
        return []
    base = os.environ.get("WIKIDATA_URL", "https://www.wikidata.org/w/api.php")

    def go():
        claims = (_json(f"{base}?action=wbgetentities&ids={qid}&props=claims&format=json", ua, timeout=4)
                  .get("entities", {}).get(qid, {}).get("claims", {}))
        picks = []
        for pid in pids or ["P1308"]:
            now = [c for c in claims.get(pid, []) if c.get("rank") != "deprecated" and not (c.get("qualifiers") or {}).get("P582")
                   and ((c.get("mainsnak") or {}).get("datavalue") or {}).get("type") == "wikibase-entityid"]
            pref = [c for c in now if c.get("rank") == "preferred"]
            now = pref or now
            ids = {c["mainsnak"]["datavalue"]["value"].get("id") for c in now}
            if len(ids) == 1:
                picks.append((pid, ids.pop()))
        if not picks:
            return []
        ids = "|".join(sorted({i for _, i in picks}))
        ents = _json(f"{base}?action=wbgetentities&ids={ids}&props=labels&languages=en&format=json", ua, timeout=4).get("entities", {})
        out = []
        for pid, i in picks:
            name = ((ents.get(i, {}).get("labels") or {}).get("en") or {}).get("value", "")
            if name:
                out.append((_HOLDER_LABELS[pid], name))
        return out
    return _cached(("holders", qid, tuple(pids or ())), 6 * 3600, go)


_QA_PROPS = [("P50", "Author"), ("P170", "Creator"), ("P84", "Architect"), ("P86", "Composer"), ("P57", "Director"),
             ("P175", "Performer"), ("P1346", "Winner"), ("P178", "Developer"), ("P138", "Named after"), ("P577", "Published"),
             ("P585", "Date"), ("P1619", "Opened"), ("P580", "Began"), ("P582", "Ended"), ("P119", "Buried"), ("P495", "Country of origin"),
             ("P276", "Location"), ("P131", "Located in"), ("P2044", "Elevation"), ("P2043", "Length"), ("P2067", "Mass"), ("P4511", "Depth")]


# ------------------------------------------------------------ citations ----
TODAY = None          # server.py points this at the visitor's date


def _today():
    return TODAY() if TODAY else dt.date.today()


E = html.escape


def cite_web(title, url, site):
    title, url, site = E(title), E(url), E(site)
    d = _today()
    mla_d = d.strftime("%-d %b. %Y").replace("May.", "May").replace("Jun.", "June").replace("Jul.", "July")
    return {"mla": f"“{title}.” <i>{site}</i>, {url}. Accessed {mla_d}.",
            "apa": f"<i>{title}</i>. (n.d.). {site}. {url}"}


def _mla_names(authors):
    names = [a for a in authors if a]
    if not names:
        return ""
    first = names[0].split()
    lead = f"{first[-1]}, {' '.join(first[:-1])}" if len(first) > 1 else names[0]
    if len(names) == 1:
        return lead + ". "
    if len(names) == 2:
        return f"{lead}, and {names[1]}. "
    return f"{lead}, et al. "


def _apa_names(authors):
    out = []
    for a in [a for a in authors if a][:20]:
        parts = a.split()
        out.append(f"{parts[-1]}, {' '.join(p[0] + '.' for p in parts[:-1])}" if len(parts) > 1 else a)
    if not out:
        return ""
    return (", ".join(out[:-1]) + ", & " + out[-1] if len(out) > 1 else out[0]) + " "


def cite_book(b):
    b = {**b, "title": E(b["title"]), "authors": [E(a) for a in b["authors"]]}
    y = b.get("year") or "n.d."
    return {"mla": f"{_mla_names(b['authors'])}<i>{b['title']}</i>. {y}.",
            "apa": f"{_apa_names(b['authors'])}({y}). <i>{b['title']}</i>."}


def cite_paper(p):
    p = {**p, "title": E(p["title"]), "source": E(p.get("source", "")), "authors": [E(a) for a in p["authors"]],
         "doi": E(p.get("doi", "")), "url": E(p.get("url", ""))}
    y = p.get("year") or "n.d."
    link = p.get("doi") or p.get("url", "")
    src = f" <i>{p['source']}</i>," if p.get("source") else ""
    return {"mla": f"{_mla_names(p['authors'])}“{p['title']}.”{src} {y}, {link}.",
            "apa": f"{_apa_names(p['authors'])}({y}). {p['title']}.{(' <i>' + p['source'] + '</i>.') if p.get('source') else ''} {link}"}


# ------------------------------------------------ ranking rules ----

def wd_parents(qid, ua):
    """The items a Wikidata item sits under: subclass of (P279), parent taxon (P171), part of (P361). Cached a week."""
    if not re.fullmatch(r"Q\d{1,12}", qid or ""):
        return []
    base = os.environ.get("WIKIDATA_URL", "https://www.wikidata.org/w/api.php")

    def go():
        claims = (_json(f"{base}?action=wbgetentities&ids={qid}&props=claims&format=json", ua, timeout=3)
                  .get("entities", {}).get(qid, {}).get("claims", {}))
        out = []
        for pid in ("P279", "P171", "P361"):
            for c in claims.get(pid, [])[:4]:
                v = (((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")) or {}
                if isinstance(v, dict) and v.get("id"):
                    out.append(v["id"])
        return out
    return _cached(("wdpar", qid), 7 * 86400, go)


def wd_under(child_title, parent_title, lang, ua, depth=4):
    """True when Wikidata puts the child article's item somewhere under the parent's ("Kemp's ridley sea turtle"
    -> Lepidochelys -> Cheloniidae -> Chelonioidea, the sea turtles), up to depth steps."""
    a, b = wikidata_id(child_title, lang, ua), wikidata_id(parent_title, lang, ua)
    if not a or not b or a == b:
        return False
    seen, level = {a}, [a]
    for _ in range(depth):
        nxt = []
        for q in level[:6]:
            for p in wd_parents(q, ua):
                if p == b:
                    return True
                if p not in seen:
                    seen.add(p)
                    nxt.append(p)
        level = nxt
        if not level:
            break
    return False


_WORDNUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
            "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17,
            "eighteen": 18, "nineteen": 19, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "seventy": 70,
            "eighty": 80, "ninety": 90, "hundred": 100, "dozen": 12}
_SCALE = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}


def numbers_in(text, years=False):
    """The numbers a text states, as floats ("eighty" = 80, "8,848.86" = 8848.86, "1.4 million" = 1400000).
    Years (1000-2100) are left out unless years=True, so a date in a sentence doesn't count as the answer."""
    out = []
    low = (text or "").lower().replace("–", "-").replace("—", "-")
    for m in re.finditer(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d+))?(?:\s*(thousand|million|billion|trillion))?", low):
        v = float(m.group(1).replace(",", "") + ("." + m.group(2) if m.group(2) else ""))
        is_year = not m.group(2) and not m.group(3) and "," not in m.group(1) and 1000 <= v <= 2100
        if m.group(3):
            v *= _SCALE[m.group(3)]
        if is_year != years and (years or is_year):
            continue
        out.append(v)
    if not years:
        for m in re.finditer(r"\b(" + "|".join(_WORDNUM) + r")(?:[ -](one|two|three|four|five|six|seven|eight|nine))?(?:\s+(thousand|million|billion))?\b", low):
            v = _WORDNUM[m.group(1)] + (_WORDNUM[m.group(2)] if m.group(2) else 0)
            out.append(float(v) * (_SCALE[m.group(3)] if m.group(3) else 1))
    return out


def count_sentences(qa, text, limit=400):
    """Every sentence of an article that states a count of the asked thing ("206 separate bones"), for backing."""
    need = re.compile(rf"(?i){qa['need']}") if qa.get("kind") == "count" and qa.get("need") else None
    if not need:
        return []
    return [s for s in sentences(text)[:limit] if len(s) <= 420 and need.search(s)]


def counted_noun(qa):
    """The counted thing's article name: "how many bones are in the human body" -> "Bone"."""
    m = re.match(r"(?i)\s*how many ([a-z]+)", qa.get("q", ""))
    if not m or qa.get("kind") != "count":
        return ""
    w = m.group(1).lower()
    w = w[:-3] + "y" if w.endswith("ies") else w[:-2] if w.endswith(("ches", "shes", "sses", "xes")) else w[:-1] if w.endswith("s") and not w.endswith("ss") else w
    return w[:1].upper() + w[1:]


def counts_agree(qa, a, b):
    """True when two sentences give the same count of the asked thing: only the numbers right before the
    counted word are compared ("270 bones at birth ... 206 bones" and "a total of 206 separate bones")."""
    need = re.compile(rf"(?i){qa['need']}") if qa.get("need") else None
    if not need:
        return False
    span = lambda t: " ".join(m.group(0) for m in need.finditer(t or ""))
    sa, sb = span(a), span(b)
    return bool(sa and sb) and numbers_agree(sa, sb)


def numbers_agree(a, b, years=False):
    """True when two texts state the same number (equal, or within 2% for measurements given to different precision)."""
    na, nb = numbers_in(a, years), numbers_in(b, years)
    for x in na:
        for y in nb:
            if x == y or (not years and x > 20 and abs(x - y) <= 0.02 * max(x, y)):
                return True
    return False


def _syllables(word):
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    groups = re.findall(r"[aeiouy]+", w)
    n = len(groups)
    if w.endswith("e") and not w.endswith(("le", "ee", "ye")) and n > 1:
        n -= 1
    return max(1, n)


def reading_ease(text):
    """Flesch reading ease (higher = easier; 60-70 is plain English, 80+ is easy for children), or None when
    the text is too short to judge. The standard formula: 206.835 - 1.015 words/sentence - 84.6 syllables/word."""
    words = re.findall(r"[A-Za-z']+", text or "")
    if len(words) < 12:
        return None
    sents = max(1, len(re.findall(r"[.!?]+(?:\s|$)", text)))
    syl = sum(_syllables(w) for w in words)
    return 206.835 - 1.015 * (len(words) / sents) - 84.6 * (syl / len(words))
