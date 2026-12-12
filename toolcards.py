"""Instant answers that appear above results: calculator, converters, currency, time, sunrise,
seasons, dates, dictionary, translate, elements, countries, quotes and the other tool cards.
"""
import concurrent.futures as cf
import datetime as dt
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import answers
import elements
import media
import nutrition
import opensources as osrc
import places
import quick
import skills
import students
import translate
import weathercard
from core import NotConfigured, TOOL_WORDS, UA, WYSP_VERSION, api_key, blocked_word, cached_call, e, optional_key
from guard import _req
from blend import osw
from pagekit import DEFAULT_TZ, _zone, guessed_note, home_point, ip_town, zone_at


def tool_form_query(qs):
    """The no-JavaScript Convert buttons send numbers and units; turn them back into a search."""
    g = lambda k: (qs.get(k, [""])[0] or "").strip()[:40]
    if g("cn") and g("ca") and g("cb"):
        n = re.sub(r"[^\d.,-]", "", g("cn"))
        return f"{n or 1} {g('ca').lower() if g('ca') not in ('C', 'F', 'K') else g('ca')} to {g('cb').lower() if g('cb') not in ('C', 'F', 'K') else g('cb')}"
    if g("tl") in translate.BY_KEY:
        tw = " ".join((qs.get("tw", [""])[0] or "").split())[:80]
        return f"translate {tw} to {translate.BY_KEY[g('tl')][3]}" if tw else "translate"
    if g("dm") in ("def", "syn"):
        dw = " ".join(re.sub(r"[^\w' -]", " ", g("dw")).split()).lower()
        return ("synonyms for " if g("dm") == "syn" else "define ") + dw if dw else "dictionary"
    if g("rn_lo") or g("rn_hi"):
        lo, hi = (re.sub(r"[^\d-]", "", g(k))[:12] for k in ("rn_lo", "rn_hi"))
        return f"random number between {lo or 1} and {hi or 100}" if re.fullmatch(r"-?\d+", lo or "1") and re.fullmatch(r"-?\d+", hi or "100") else "random number"
    if g("wcity"):
        return "time in " + " ".join(g("wcity").split())
    if g("fn") and re.fullmatch(r"[A-Z]{3}", g("fa")) and re.fullmatch(r"[A-Z]{3}", g("fb")):
        n = re.sub(r"[^\d.,]", "", g("fn"))
        return f"{n or 1} {g('fa')} to {g('fb')}"
    return ""


def _tools_js():
    return f'<script src="/static/tools.js?v={WYSP_VERSION}"></script>'


def calc_card(expr="", ans=""):
    show = expr.replace("*", "×").replace("/", "÷") if expr else ""
    k = lambda label, cls="", key=None: f'<button type="button" class="{cls}" data-k="{e(key if key is not None else label)}">{e(label)}</button>'
    basic = (k("AC", "fn", "clear") + k("(", "fn") + k(")", "fn") + k("÷", "op") +
             k("7", "n") + k("8", "n") + k("9", "n") + k("×", "op") +
             k("4", "n") + k("5", "n") + k("6", "n") + k("−", "op", "-") +
             k("1", "n") + k("2", "n") + k("3", "n") + k("+", "op") +
             k("0", "n") + k(".", "n") + k("⌫", "fn", "back") + k("=", "eq", "equals"))
    more = (k("%", "fn") + k("√", "fn", "√(") + k("x²", "fn", "^2") + k("xʸ", "fn", "^") + k("π", "fn") + k("e", "fn") +
            k("sin", "fn", "sin(") + k("cos", "fn", "cos(") + k("tan", "fn", "tan(") + k("log", "fn", "log(") + k("ln", "fn", "ln(") +
            k("Ans", "fn", "ans"))
    return (f'<aside class="answer calc live" data-tool="calc"><form class="calc-form" method="get" action="/search">'
            f'<div class="calc-disp"><input name="q" class="calc-in" value="{e(show + (" =" if ans else ""))}" aria-label="Sum to work out" autocomplete="off" spellcheck="false">'
            f'<output class="calc-res" aria-live="polite">{e(ans or "0")}</output></div>'
            f'<div class="calc-pad" hidden><div class="keys">{basic}</div>'
            f'<button type="button" class="more-tg" aria-expanded="false">More functions</button>'
            f'<div class="keys more" hidden>{more}</div></div>'
            f'<noscript><p class="muted small">Change the sum and press Enter to work it out.</p></noscript></form>'
            f'<p class="muted small">Worked out by Wysp\'s calculator on your own device. Angles are in degrees.</p>{_tools_js()}</aside>')


def conv_card(kind="len", n=1.0, a="mi", b="km"):
    cat = answers.unit_catalog()
    if kind not in cat:
        kind, a, b = "len", "mi", "km"
    def opts(sel):
        return "".join(f'<option value="{e(u)}"{" selected" if u == sel else ""}>{e(name)}</option>' for u, name, _ in cat[kind]["units"])
    got = answers.convert(f"{answers._fmt(n).replace(',', '')} {a} to {b}")
    out = re.sub(r"[^\d.,-]", "", got[1].split()[0]) if got else ""
    chips = ""
    for k_, v in cat.items():
        href = "/search?" + urllib.parse.urlencode({"q": "1 " + v["units"][0][0] + " to " + v["units"][1][0]})
        on = ' class="on" aria-current="true"' if k_ == kind else ""
        chips += f'<a href="{e(href)}" data-kind="{e(k_)}"{on}>{e(v["label"])}</a>'
    return (f'<aside class="answer conv live" data-tool="conv" data-kind="{e(kind)}" data-units="{e(json.dumps(cat, separators=(",", ":")))}">'
            f'<nav class="conv-kinds" aria-label="Kind of unit">{chips}</nav>'
            f'<form class="conv-form" method="get" action="/search"><div class="conv-row">'
            f'<div class="conv-box"><input name="cn" class="c-a" value="{e(answers._fmt(n).replace(",", ""))}" inputmode="decimal" aria-label="Amount">'
            f'<select name="ca" class="u-a" aria-label="From">{opts(a)}</select></div><span class="conv-eq" aria-hidden="true">=</span>'
            f'<div class="conv-box"><input class="c-b" value="{e(out)}" inputmode="decimal" aria-label="Result">'
            f'<select name="cb" class="u-b" aria-label="To">{opts(b)}</select></div></div>'
            f'<p class="conv-go"><button>Convert</button></p></form>'
            f'<p class="muted small">Type in either box. US gallons, cups and tons. Worked out on your own device.</p>{_tools_js()}</aside>')


def fx_card(n, a, b, rates, day):
    when = ""
    try:
        when = dt.date.fromisoformat(day).strftime("%B %-d, %Y")
    except ValueError:
        pass
    codes = sorted(rates, key=lambda c: (c not in ("USD", "EUR", "GBP", "CAD", "JPY", "MXN", "AUD"), c))
    label = lambda c: f"{quick.CURRENCY_LABEL.get(c, c)[:1].upper()}{quick.CURRENCY_LABEL.get(c, c)[1:]} ({c})" if c in quick.CURRENCY_LABEL else c
    opts = lambda sel: "".join(f'<option value="{c}"{" selected" if c == sel else ""}>{e(label(c))}</option>' for c in codes)
    out = n * rates.get(b, 0) / (rates.get(a) or 1)
    return (f'<aside class="answer conv fx live" data-tool="fx" data-rates="{e(json.dumps({c: round(v, 6) for c, v in rates.items()}, separators=(",", ":")))}">'
            f'<form class="conv-form" method="get" action="/search"><div class="conv-row">'
            f'<div class="conv-box"><input name="fn" class="c-a" value="{e(f"{n:.2f}".rstrip("0").rstrip("."))}" inputmode="decimal" aria-label="Amount">'
            f'<select name="fa" class="u-a" aria-label="From">{opts(a)}</select></div><span class="conv-eq" aria-hidden="true">=</span>'
            f'<div class="conv-box"><input class="c-b" value="{out:.2f}" inputmode="decimal" aria-label="Result">'
            f'<select name="fb" class="u-b" aria-label="To">{opts(b)}</select></div></div>'
            f'<p class="conv-go"><button>Convert</button></p></form>'
            f'<p class="muted small">European Central Bank reference rates{" for " + e(when) if when else ""}, via '
            f'<a href="https://frankfurter.dev" rel="noopener noreferrer">Frankfurter</a>. Set once each working day; '
            f'banks and card companies add their own fees.</p>{_tools_js()}</aside>')


def instant_answer(q, prefs, qs, school, cfg, filt):
    """A worked answer above the results: maths, units, a definition or the weather."""
    bare = " ".join(q.lower().split()).rstrip("?")
    c = answers.calculate(q)
    if c or bare in TOOL_WORDS["calc"]:
        return calc_card(*(c or ("", "")))
    cp = answers.convert_parts(q)
    if cp:
        return conv_card(*cp)
    c = answers.convert(q)
    if c:
        return (f'<aside class="answer conv"><p class="a-q">{e(c[0])} =</p><p class="a-big">{e(c[1])}</p>'
                f'<p class="muted small">Worked out by Wysp\'s unit converter. US gallons, cups and tons.</p></aside>')
    if bare in TOOL_WORDS["conv"]:
        return conv_card()
    if bare in TOOL_WORDS["fx"] and osw(cfg, "frankfurter"):
        q = "1 USD to EUR"
    for fn in (study_answer, translate_answer, currency_answer, tool_answer, element_answer, time_answer, sun_answer, date_answer, words_answer, chem_answer, country_answer, quotes_answer):
        try:
            got = fn(q, prefs, school, cfg)
        except Exception as ex:
            print(f"quick answer: {fn.__name__} failed ({type(ex).__name__} {ex})", file=sys.stderr, flush=True)
            got = ""
        if got:
            return got
    nut = nutrition_answer(q)
    if nut:
        return nut
    word = answers.define_word(q)
    if word:
        syn_box = {}
        syn_job = None
        if osw(cfg, "datamuse"):
            # Similar words from Datamuse (WordNet synonyms), fetched while Wiktionary answers.
            def _syn():
                try:
                    syn_box["w"] = cached_call("datamuse", osrc.datamuse, ("rel_syn", word, UA), 7 * 86400)
                except Exception:
                    syn_box["w"] = []
            syn_job = threading.Thread(target=_syn, daemon=True)
            syn_job.start()
        try:
            senses = answers.dictionary(word, UA)
        except Exception:
            senses = []
        if filt:
            senses = [{**s, "defs": [d for d in s["defs"] if not blocked_word(d, cfg["blocked_keywords"], cfg["protected_terms"])]} for s in senses]
            senses = [s for s in senses if s["defs"]]
        if senses:
            body = "".join(f'<p class="pos">{e(s["pos"].lower())}</p><ol>{"".join(f"<li>{e(d)}</li>" for d in s["defs"])}</ol>' for s in senses)
            syn = ""
            if syn_job:
                syn_job.join(2.5)
                words = [w for w in (syn_box.get("w") or []) if w != word]
                if filt or school:
                    words = [w for w in words if not blocked_word(w, cfg["blocked_keywords"], cfg["protected_terms"])]
                if words:
                    links = " ".join(f'<a href="/search?{e(urllib.parse.urlencode({"q": "define " + w}))}">{e(w)}</a>' for w in words[:12])
                    syn = (f'<p class="pos">similar words</p><p class="word-list">{links}</p>')
            dm_credit = ', similar words from <a href="https://www.datamuse.com/api/" rel="noopener noreferrer">Datamuse</a>'
            more = f'<a href="/search?{e(urllib.parse.urlencode({"q": "synonyms for " + word}))}">More words like “{e(word)}”</a> · '
            return (f'<aside class="answer dict"><h2 class="a-word">{e(word)}</h2>{body}{syn}'
                    f'<p class="muted small">{more}From <a href="https://en.wiktionary.org/wiki/{e(urllib.parse.quote(word))}" rel="noopener noreferrer">Wiktionary</a>'
                    f'{dm_credit if syn else ""}.</p>'
                    f'<details class="dict-again"><summary>Look up another word</summary>{dict_form()}</details></aside>')
        return ""
    place = answers.weather_query(q)
    if place is not None:
        guessed = False
        try:
            ll = qs.get("ll", [""])[0]
            m = re.fullmatch(r"(-?\d{1,2}(?:\.\d+)?),(-?\d{1,3}(?:\.\d+)?)", ll)
            if m and not school and not place:
                g = (round(float(m.group(1)), 2), round(float(m.group(2)), 2), "your location")
            elif place:
                g = places.geocode(place, UA, near=home_point(prefs))
            elif prefs.get("city"):
                g = places.geocode(prefs["city"], UA, prefs.get("region", ""))
            else:
                g = ip_town(school)
                guessed = bool(g)
            if not g:
                btn = "" if school else ('<button type="button" class="geo-btn" data-geo hidden>Use my location for this search</button>'
                                         f'<script src="/static/geo.js?v={WYSP_VERSION}"></script>')
                msg = f"Couldn\'t find “{e(place)}”." if place else f'Add a town, such as “weather in Denver”, or <a href="/settings">set your town in Settings</a>.'
                return f'<aside class="answer wx"><p class="muted">{msg}</p>{btn}</aside>'
            try:
                fc = answers.nws_forecast(g[0], g[1], UA)
            except Exception as ex:          # the weather service often fails once and works on a second try
                print(f"weather: NWS failed once ({type(ex).__name__} {getattr(ex, 'code', '')}), retrying", file=sys.stderr, flush=True)
                time.sleep(0.4)
                fc = answers.nws_forecast(g[0], g[1], UA)
        except Exception as ex:
            print(f"weather: no forecast ({type(ex).__name__} {getattr(ex, 'code', '')})", file=sys.stderr, flush=True)
            return '<aside class="answer wx"><p class="muted">The National Weather Service didn\'t answer this time.</p></aside>'
        credit = 'Forecast from the <a href="https://www.weather.gov" rel="noopener noreferrer">National Weather Service</a>.'
        if fc is None:
            # Outside the US: Open-Meteo, which passes on the national weather services' open data.
            try:
                fc = answers.open_meteo(g[0], g[1], UA)
                credit = ('Forecast from <a href="https://open-meteo.com" rel="noopener noreferrer">Open-Meteo</a>, '
                          'using national weather services\' open data. High/low in °C.')
            except Exception as ex:
                print(f"weather: Open-Meteo failed ({type(ex).__name__} {getattr(ex, 'code', '')})", file=sys.stderr, flush=True)
                return (f'<aside class="answer wx"><p class="muted">The weather service for {e(g[2])} didn\'t answer this time.</p></aside>')
        if not fc:
            return ""
        return weather_card(g, fc, credit, school, guessed)
    return ""


def short_place(name):
    """'Middletown, Dauphin County, Pennsylvania, United States' -> 'Middletown, Pennsylvania'."""
    parts = [p.strip() for p in (name or "").split(",") if p.strip()]
    while len(parts) > 1 and parts[-1].lower() in ("united states", "united states of america", "usa"):
        parts.pop()
    return ", ".join([parts[0], parts[-1]]) if len(parts) > 1 else (parts[0] if parts else "")


def weather_card(g, fc, credit, school, guessed):
    """The weather card's extras (next hours, alerts, air quality, town photo) are asked for side by side and
    each may take at most 2.5 s; any that don't answer are simply left off."""
    lat, lon, name = g
    us = fc[0].get("unit") == "F"
    pt = answers.nws_point(lat, lon, UA) if us else {}
    town = short_place(name)
    if name.lower().startswith(("zip ", "your location")) and pt.get("town"):
        town = pt["town"]          # a ZIP code or exact location: the Weather Service's nearest town
    jobs = {"aqi": (answers.air_quality, (lat, lon, UA)), "photo": (answers.town_photo, (town, lat, lon, UA)),
            "tz": (zone_at, (lat, lon))}
    if us:
        jobs.update({"hourly": (answers.nws_hourly, (lat, lon, UA)), "alerts": (answers.nws_alerts, (lat, lon, UA))})
    futs = {k: _wx_pool.submit(fn, *args) for k, (fn, args) in jobs.items()}
    got = {}
    deadline = time.time() + 2.5
    for k, f in futs.items():
        try:
            got[k] = f.result(timeout=max(0.05, deadline - time.time()))
        except Exception:
            got[k] = None
    tz = got.get("tz") or getattr(_req, "tz", None) or _zone(DEFAULT_TZ)
    sun = weathercard.sun_for(lat, lon, tz)
    now = fc[0]
    if now.get("name") == "Now":
        day = weathercard.is_daytime(sun, tz)
        if day is not None:
            fc = [dict(now, day=day)] + fc[1:]
    hourly = got.get("hourly") or []
    if hourly and hourly[0]["start"].tzinfo:
        sun = sun and (sun[0].astimezone(hourly[0]["start"].tzinfo), sun[1].astimezone(hourly[0]["start"].tzinfo))
    if fc[0].get("station"):
        credit = credit[:-1] + f', temperature now from weather station {e(fc[0]["station"])}.'
    if got.get("photo"):
        credit += ' Town photo from <a href="https://commons.wikimedia.org" rel="noopener noreferrer">Wikimedia Commons</a>.'
    label = town if not town.lower().startswith("your location") else "Your location"
    return weathercard.card_html(label, fc, credit, hourly=hourly, alerts=got.get("alerts"), aqi=got.get("aqi"), sun=sun,
                                 photo=got.get("photo"), note=guessed_note(town, school) if guessed else "")


_wx_pool = cf.ThreadPoolExecutor(max_workers=8, thread_name_prefix="wx")


def _now(tz=None):
    return dt.datetime.now(tz or getattr(_req, "tz", None) or _zone(DEFAULT_TZ))


def currency_answer(q, prefs, school, cfg):
    cq = quick.currency_query(q) if osw(cfg, "frankfurter") else None
    if not cq:
        return ""
    n, a, b = cq
    try:
        rates, day = cached_call("fx", osrc.rates, (a, UA), 3 * 3600)
    except Exception as ex:
        print(f"currency: Frankfurter failed ({type(ex).__name__})", file=sys.stderr, flush=True)
        return ""
    if b not in rates:
        return ""
    if cfg.get("live_tools", True):
        return fx_card(n, a, b, rates, day)
    out = n * rates[b]
    when = ""
    try:
        when = dt.date.fromisoformat(day).strftime("%B %-d, %Y")
    except ValueError:
        pass
    return (f'<aside class="answer conv fx"><p class="a-q">{quick.money(n, a)} {e(quick.CURRENCY_LABEL.get(a, a))} =</p>'
            f'<p class="a-big">{quick.money(out, b)} {e(quick.CURRENCY_LABEL.get(b, b))}</p>'
            f'<p class="muted small">1 {e(a)} = {rates[b]:.4g} {e(b)}. European Central Bank reference rate{" for " + e(when) if when else ""}, '
            f'via <a href="https://frankfurter.dev" rel="noopener noreferrer">Frankfurter</a>. Rates are set once each working day; '
            f'banks and card companies add their own fees.</p></aside>')


def place_for(place, prefs, school):
    """(lat, lon, name, guessed) for a typed place, else the saved town, else a rough guess."""
    if place:
        g = places.geocode(place, UA, near=home_point(prefs))
        return (g[0], g[1], g[2], False) if g else None
    if prefs.get("city"):
        g = places.geocode(prefs["city"], UA, prefs.get("region", ""))
        return (g[0], g[1], g[2], False) if g else None
    g = ip_town(school)
    return (g[0], g[1], g[2], True) if g else None


def time_answer(q, prefs, school, cfg):
    place = quick.time_query(q)
    if place is None:
        return ""
    here = _now()
    if not place:
        return (f'<aside class="answer sc time"><h2 class="a-word">Your time</h2><p class="a-big" data-clock="{e(here.tzinfo.key if hasattr(here.tzinfo, "key") else "")}">{e(quick.clock(here))}</p>'
                f'<p>{e(here.strftime("%A, %B %-d, %Y"))} · {e(here.tzname() or "")} ({e(quick.utc_offset(here))})</p>'
                f'<p class="muted small">From your device\'s time zone, or Eastern time if it hasn\'t told us. <a href="/settings">Change it in Settings</a>.</p>'
                f'<script src="/static/tools.js?v={WYSP_VERSION}"></script></aside>')
    key = place.lower().strip(" .")
    name, zname = place.title(), quick.ZONES.get(key)
    tz = _zone(zname) if zname else None
    if not tz:
        g = places.geocode(place, UA)
        if not g:
            return ""
        tz = zone_at(g[0], g[1])
        name = g[2]
        if not tz:
            return ""
    there = dt.datetime.now(tz)
    return (f'<aside class="answer sc time"><h2 class="a-word">Time in {e(name)}</h2><p class="a-big" data-clock="{e(tz.key)}">{e(quick.clock(there))}</p>'
            f'<p>{e(there.strftime("%A, %B %-d, %Y"))} · {e(there.tzname() or "")} ({e(quick.utc_offset(there))})</p>'
            f'<p class="muted small">{e(quick.diff_words(there, here)).capitalize()}. Worked out by Wysp from the world time zone database.</p>'
            f'<script src="/static/tools.js?v={WYSP_VERSION}"></script></aside>')


def sun_answer(q, prefs, school, cfg):
    sq = quick.sun_query(q)
    if not sq:
        return ""
    which, place, tomorrow = sq
    p = place_for(place, prefs, school)
    if not p:
        return (f'<aside class="answer sc sun"><p class="muted">Add a town, such as “{e(which)} in Denver”, or '
                f'<a href="/settings">set your town in Settings</a>.</p></aside>')
    lat, lon, name, guessed = p
    tz = (_zone(quick.ZONES[place.lower()]) if place and place.lower() in quick.ZONES else None) or (zone_at(lat, lon) if place else None) \
        or getattr(_req, "tz", None) or _zone(DEFAULT_TZ)
    day = dt.datetime.now(tz).date() + dt.timedelta(days=1 if tomorrow else 0)
    t = quick.sun_times(lat, lon, day, tz)
    if not t:
        return (f'<aside class="answer sc sun"><h2 class="a-word">{e(name)}</h2><p>The sun doesn\'t rise or set there on '
                f'{e(day.strftime("%B %-d"))} (polar day or night).</p></aside>')
    rise, sett = t
    big = rise if which == "sunrise" else sett
    length = sett - rise
    hrs, mins = int(length.total_seconds() // 3600), int(length.total_seconds() % 3600 // 60)
    return (f'<aside class="answer sc sun"><h2 class="a-word">{"Sunrise" if which == "sunrise" else "Sunset"} in {e(name)}</h2>'
            f'<p class="a-big">{e(quick.clock(big))}</p><p>{"Tomorrow" if tomorrow else "Today"}, {e(day.strftime("%A, %B %-d"))} · '
            f'{"sunset" if which == "sunrise" else "sunrise"} {e(quick.clock(sett if which == "sunrise" else rise))} · {hrs} h {mins} min of daylight</p>'
            f'<p class="muted small">Worked out by Wysp with NOAA\'s sunrise formula, usually within a minute or two. Local time ({e(big.tzname() or "")}).</p>'
            f'{guessed_note(name, school) if guessed else ""}</aside>')


def season_answer(dq, today):
    """"When is fall?": the next equinox or solstice, worked out by Wysp, in the visitor's own time zone."""
    _, _d, label, moment, event, season = dq
    tz = _now().tzinfo or dt.timezone.utc
    local = moment.astimezone(tz)
    days = (local.date() - today).days
    rel = ("today" if days == 0 else "tomorrow" if days == 1 else "yesterday" if days == -1 else
           f"in {days:,} days" if days > 0 else f"{-days:,} days ago")
    north_name = {"march": "spring", "june": "summer", "september": "fall", "december": "winter"}[event]
    who = season or north_name
    head = (f"First day of {who}" if season else
            {"march": "Spring (March) equinox", "june": "Summer (June) solstice", "september": "Fall (September) equinox",
             "december": "Winter (December) solstice"}[event])
    other = quick.season_moment(event, moment.year + (1 if days < 0 else -1)).astimezone(tz)
    south_ev = {"spring": "september", "summer": "december", "fall": "march", "autumn": "march", "winter": "june"}.get(who, "")
    south = ""
    if season and south_ev:
        sm = quick.season_moment(south_ev, today.year)
        if sm.astimezone(tz).date() < today:
            sm = quick.season_moment(south_ev, today.year + 1)
        south = f' In the Southern Hemisphere, {e(who)} starts at the {e(quick.EVENT_NAMES[south_ev])} instead: {e(sm.astimezone(tz).strftime("%B %-d, %Y"))}.'
    elif not season:
        south = f' In the Southern Hemisphere, this starts {e(quick.SOUTH[event])}.'
    meteo = {"spring": "March 1", "summer": "June 1", "fall": "September 1", "autumn": "September 1", "winter": "December 1"}.get(who, "")
    meteo_t = f" Weather forecasters count {e(who)} from {meteo} instead (meteorological {e(who)})." if season and meteo else ""
    zone_name = local.strftime("%Z") or "local time"
    return (f'<aside class="answer conv date season"><p class="a-q">{e(head)} {local.year}</p>'
            f'<p class="a-big">{e(local.strftime("%A, %B %-d, %Y"))}</p>'
            f'<p>At {e(local.strftime("%-I:%M %p"))} {e(zone_name)}, {e(rel)}. {"Next time" if days < 0 else "Last time"}: {e(other.strftime("%B %-d, %Y"))}.</p>'
            f'<p class="muted small">This is the {e(quick.EVENT_NAMES[event])}, when {e(who)} begins by the astronomical calendar in the Northern Hemisphere.'
            f'{meteo_t}{south} Worked out by Wysp with Jean Meeus\'s astronomical formulas; nothing is looked up.</p></aside>')


def date_answer(q, prefs, school, cfg):
    today = _now().date()
    dq = quick.date_query(q, today)
    if not dq:
        return ""
    if dq[0] == "season":
        return season_answer(dq, today)
    kind, d, label = dq
    nice = ("the " + label) if label.startswith("first day of ") else quick.title_holiday(label)
    days = (d - today).days
    weekday = d.strftime("%A, %B %-d, %Y")
    if kind == "when":
        rel = "today" if days == 0 else ("tomorrow" if days == 1 else (f"in {days:,} days" if days > 0 else f"{-days:,} days ago"))
        return (f'<aside class="answer conv date"><p class="a-q">{e(nice)}{" " + str(d.year) if not re.search(r"\d{4}", nice) else ""}</p>'
                f'<p class="a-big">{e(weekday)}</p><p class="muted small">That\'s {e(rel)}. Worked out by Wysp from the holiday\'s rule.</p></aside>')
    if kind == "until":
        if days == 0:
            big = f"{nice} is today!"
        else:
            big = f"{days:,} day{'s' if days != 1 else ''}"
        weeks = f" (about {days / 7:.1f} weeks)" if days >= 14 else ""
        sleeps = f" That's {days:,} sleep{'s' if days != 1 else ''}." if "sleep" in q.lower() and days > 0 else ""
        return (f'<aside class="answer conv date"><p class="a-q">Until {e(nice)}</p><p class="a-big">{e(big)}</p>'
                f'<p class="muted small">{e(weekday)}{e(weeks)}.{e(sleeps)} Counted from today, {e(today.strftime("%B %-d"))}.</p></aside>')
    days = -days
    return (f'<aside class="answer conv date"><p class="a-q">Since {e(nice)}</p><p class="a-big">{days:,} day{"s" if days != 1 else ""}</p>'
            f'<p class="muted small">{e(weekday)}. Counted to today, {e(today.strftime("%B %-d, %Y"))}.</p></aside>')


def study_answer(q, prefs, school, cfg):
    """Study help: "algebra help", "slope practice", "compound interest calculator" (students.py)."""
    return students.search_card(q, getattr(_req, "band", ""), school) or skills.search_card(q)


def tool_answer(q, prefs, school, cfg):
    t = quick.tool_query(q)
    if not t:
        return ""
    js = f'<script src="/static/tools.js?v={WYSP_VERSION}"></script>'
    again = f'/search?{urllib.parse.urlencode({"q": q})}'
    kind = t[0]
    if kind == "wordcount":
        return wordcount_card()
    if kind == "picker":
        return picker_card()
    if kind == "worldclock":
        return worldclock_card()
    if kind == "dictionary":
        return dict_tool_card()
    if kind == "randnum":
        return randnum_card(t[1], t[2])
    if kind == "coin":
        side = quick.flip()
        return (f'<aside class="answer tool coin"><p class="a-q">Coin flip</p><p class="a-big coin-face">{"🪙 " + side}</p>'
                f'<p><a class="btn-lite" href="{e(again)}" rel="nofollow">Flip again</a></p></aside>')
    if kind == "dice":
        _, n, sides = t
        rolls = quick.roll(n, sides)
        faces = "⚀⚁⚂⚃⚄⚅"
        show = " ".join(faces[r - 1] if sides == 6 else str(r) for r in rolls)
        total = f'<p>Total: <b>{sum(rolls)}</b> ({" + ".join(map(str, rolls))})</p>' if n > 1 else (f"<p>You rolled <b>{rolls[0]}</b>.</p>" if sides == 6 else "")
        return (f'<aside class="answer tool dice"><p class="a-q">{n} {"die" if n == 1 else "dice"}, {sides} sides</p>'
                f'<p class="a-big dice-face">{e(show)}</p>{total}<p><a class="btn-lite" href="{e(again)}" rel="nofollow">Roll again</a></p></aside>')
    if kind == "timer":
        secs = t[1]
        return (f'<aside class="answer tool timer" data-tool="timer" data-secs="{secs}"><p class="a-q">Timer</p>'
                f'<p class="a-big t-show">{e(quick.fmt_secs(secs))}</p>'
                f'<p class="t-btns" hidden><button type="button" data-act="start">Start</button> <button type="button" data-act="pause">Pause</button> '
                f'<button type="button" data-act="reset">Reset</button> <span class="t-add"><button type="button" data-add="60">+1 min</button> '
                f'<button type="button" data-add="300">+5 min</button></span></p>'
                f'<noscript><p class="muted small">The timer needs JavaScript.</p></noscript>'
                f'<p class="muted small">Runs on your own device and beeps at zero. Try “timer 10 minutes”.</p>{js}</aside>')
    if kind == "stopwatch":
        return (f'<aside class="answer tool stopwatch" data-tool="stopwatch"><p class="a-q">Stopwatch</p><p class="a-big t-show">0:00.0</p>'
                f'<p class="t-btns" hidden><button type="button" data-act="start">Start</button> <button type="button" data-act="lap">Lap</button> '
                f'<button type="button" data-act="reset">Reset</button></p><ol class="laps"></ol>'
                f'<noscript><p class="muted small">The stopwatch needs JavaScript.</p></noscript>{js}</aside>')
    if kind == "tip":
        _, bill, pct = t
        rows = ""
        if bill:
            rows = "".join(f'<li><span class="wn">{p:g}%</span><span class="wt">${bill * p / 100:,.2f} tip</span><span class="ws">${bill * (1 + p / 100):,.2f} total</span></li>'
                           for p in sorted({15.0, 18.0, 20.0, 25.0, pct}))
        return (f'<aside class="answer tool tip" data-tool="tip"><p class="a-q">Tip calculator</p>'
                f'<form class="tip-form" method="get" action="/search"><label>Bill $<input name="bill" inputmode="decimal" value="{f"{bill:.2f}" if bill else ""}" size="7"></label> '
                f'<label>Tip <input name="pct" inputmode="decimal" value="{pct:g}" size="3">%</label> '
                f'<label>People <input name="people" inputmode="numeric" value="1" size="2"></label>'
                f'<input type="hidden" name="q" value="tip calculator"></form>'
                f'<p class="a-big tip-out" hidden></p><ul class="wx-days tip-list">{rows}</ul>{js}</aside>')
    hexv = t[1]
    r, g, b = quick.hex_to_rgb(hexv)
    h, s_, l = quick.rgb_to_hsl(r, g, b)
    return (f'<aside class="answer tool color" data-tool="color"><p class="a-q">Color</p>'
            f'<div class="color-row"><input type="color" value="{e(hexv)}" aria-label="Pick a color" hidden>'
            f'<span class="swatch" data-hex="{e(hexv)}"></span>'
            f'<p class="color-vals"><b class="c-hex">{e(hexv.upper())}</b><br><span class="c-rgb">rgb({r}, {g}, {b})</span><br>'
            f'<span class="c-hsl">hsl({h}, {s_}%, {l}%)</span></p></div>'
            f'<p class="muted small">Click the swatch to pick another color.</p>{js}</aside>')


# ------------------------------------------------- tools: dictionary, word counter, picker, clocks, elements ----

def dict_form(word=""):
    """The Dictionary tool's box. Works without JavaScript: the buttons turn into "define X" or "synonyms for X"."""
    return (f'<form class="tr-form dict-form" method="get" action="/search" role="search" aria-label="Dictionary and thesaurus">'
            f'<input name="dw" class="tr-in" value="{e(word)}" placeholder="Type a word" aria-label="Word to look up" '
            f'autocomplete="off" maxlength="40" enterkeyhint="search">'
            f'<button name="dm" value="def">Define</button><button name="dm" value="syn" class="btn-2">Synonyms</button></form>')


def dict_tool_card():
    return (f'<aside class="answer trans dict-tool"><p class="a-q">Dictionary and thesaurus</p>{dict_form()}'
            f'<p class="muted small">Meanings come from <a href="https://en.wiktionary.org" rel="noopener noreferrer">Wiktionary</a>, '
            f'and similar words from <a href="https://www.datamuse.com/api/" rel="noopener noreferrer">Datamuse</a>. '
            f'You can also search “define curious” or “synonyms for happy”.</p></aside>')


def wordcount_card():
    stat = lambda k, label: f'<li><b class="wc-n" data-k="{k}">0</b><span>{label}</span></li>'
    return (f'<aside class="answer tool wc" data-tool="wc"><p class="a-q">Word counter</p>'
            f'<textarea class="wc-in" rows="7" aria-label="Your writing" placeholder="Paste or type your writing here" spellcheck="true"></textarea>'
            f'<ul class="wc-stats" hidden>{stat("words", "words")}{stat("chars", "characters")}{stat("nospace", "without spaces")}'
            f'{stat("sentences", "sentences")}{stat("paragraphs", "paragraphs")}{stat("read", "to read")}{stat("speak", "to say aloud")}</ul>'
            f'<p class="wc-top small" hidden></p>'
            f'<p class="t-btns" hidden><button type="button" data-act="clear">Clear</button></p>'
            f'<noscript><p class="muted small">The word counter needs JavaScript.</p></noscript>'
            f'<p class="muted small">Counted on your own device. What you type is never sent to Wysp or saved. '
            f'Reading time assumes about 200 words a minute, and speaking about 130.</p>{_tools_js()}</aside>')


def picker_card():
    return (f'<aside class="answer tool picker" data-tool="picker"><p class="a-q">Random picker</p>'
            f'<textarea class="pk-in" rows="6" aria-label="Names or choices, one per line" placeholder="Type names or choices, one per line (or separated by commas)"></textarea>'
            f'<p class="pk-opts" hidden><label><input type="checkbox" class="pk-norepeat" checked> Don\'t repeat until everyone is picked</label> '
            f'<label><input type="checkbox" class="pk-keep"> Remember this list on this device</label></p>'
            f'<p class="t-btns" hidden><button type="button" data-act="pick">Pick one</button> <button type="button" data-act="shuffle">Shuffle</button> '
            f'<button type="button" data-act="groups">Make groups</button> <label class="pk-size">of <select class="pk-n" aria-label="Group size">'
            + "".join(f'<option{" selected" if n == 3 else ""}>{n}</option>' for n in range(2, 9)) +
            f'</select></label> <button type="button" data-act="reset" class="btn-2">Start over</button></p>'
            f'<p class="a-big pk-out" aria-live="polite"></p><div class="pk-list"></div><p class="pk-left muted small"></p>'
            f'<noscript><p class="muted small">The picker needs JavaScript.</p></noscript>'
            f'<p class="muted small">Picked on your own device, never sent to Wysp. The list is kept only if you tick “Remember”, and only in this browser. '
            f'Also: <a href="/search?q=flip+a+coin" rel="nofollow">flip a coin</a> · <a href="/search?q=roll+a+die" rel="nofollow">roll a die</a> · '
            f'<a href="/search?q=random+number+between+1+and+100" rel="nofollow">random number</a></p>{_tools_js()}</aside>')


def randnum_card(lo, hi):
    n = quick.randnum(lo, hi)
    return (f'<aside class="answer tool randnum"><p class="a-q">Random number from {lo:,} to {hi:,}</p><p class="a-big">{n:,}</p>'
            f'<form class="rn-form" method="get" action="/search"><label>From <input name="rn_lo" inputmode="numeric" value="{lo}" size="6"></label> '
            f'<label>to <input name="rn_hi" inputmode="numeric" value="{hi}" size="6"></label> <button>Pick again</button></form>'
            f'<p class="muted small">Picked fairly by Wysp\'s server; every number in the range is equally likely.</p></aside>')


def _clock_row(name, tz, here, mine=False):
    there = dt.datetime.now(tz)
    day = there.strftime("%a")
    diff = "your time" if mine else quick.diff_words(there, here).replace(" you", "")
    return (f'<li data-tz="{e(tz.key)}"><span class="wcl-city">{e(name)}</span><b class="wcl-time" data-clock="{e(tz.key)}">{e(quick.clock(there))}</b>'
            f'<span class="wcl-note">{e(day)} · {e(diff)}</span>'
            + ("" if mine else f'<button type="button" class="wcl-x" aria-label="Remove {e(name)}" hidden>×</button>') + '</li>')


def worldclock_card():
    here = _now()
    mine = here.tzinfo if hasattr(here.tzinfo, "key") else _zone("America/New_York")
    rows = _clock_row("Your time", mine, here, mine=True) + "".join(
        _clock_row(n, _zone(z), here) for n, z in quick.WORLD_CITIES[:quick.WORLD_DEFAULT] if _zone(z))
    opts = "".join(f'<option value="{e(n)}" data-tz="{e(z)}">' for n, z in sorted(quick.WORLD_CITIES))
    return (f'<aside class="answer tool wclock" data-tool="wclock"><p class="a-q">World clock</p><ul class="wcl-list">{rows}</ul>'
            f'<form class="tr-form wcl-form" method="get" action="/search"><input name="wcity" class="tr-in" list="wcl-cities" '
            f'placeholder="Add a city or country" aria-label="City or country" autocomplete="off" maxlength="50">'
            f'<datalist id="wcl-cities">{opts}</datalist><button>Add</button></form>'
            f'<p class="muted small">Worked out from the world time zone database. Cities you add are kept only in this browser. '
            f'<a href="#" class="wcl-reset" hidden>Show the usual cities</a></p>{_tools_js()}</aside>')


def _el_cell(x):
    r, c = elements.grid_pos(x)
    return (f'<a class="el k-{x["cat"]} r{r} g{c}" href="/search?{e(urllib.parse.urlencode({"q": x["name"] + " element"}))}" '
            f'title="{e(x["name"])}" data-n="{x["n"]}" data-name="{e(x["name"])}" data-m="{e(x["mass"])}" '
            f'data-c="{e(elements.CATEGORY[x["cat"]])}" data-s="{e(x["state"])}" data-w="{e(elements.wiki_url(x))}">'
            f'<small>{x["n"]}</small><b>{e(x["sym"])}</b></a>')


def _el_legend():
    return '<ul class="pt-key">' + "".join(f'<li><span class="el k-{k}"></span>{e(v)}</li>' for k, v in elements.CATEGORY.items()) + '</ul>'


def periodic_card():
    cells = "".join(_el_cell(x) for x in elements.ELEMENTS)
    return (f'<aside class="answer tool ptable" data-tool="ptable"><p class="a-q">Periodic table</p>'
            f'<div class="pt-scroll"><div class="pt-grid">{cells}<span class="pt-gap r8 g1" aria-hidden="true"></span></div></div>'
            f'<div class="pt-info" aria-live="polite" hidden></div>{_el_legend()}'
            f'<p class="muted small">Tap an element for its facts. Masses are standard atomic weights; a number in brackets is the mass of the '
            f'longest-lasting form of an element that has no stable one. Built into Wysp, so it works even when sources are slow.</p>{_tools_js()}</aside>')


def element_card(x, what=None):
    mass = x["mass"] or "not measured"
    big = {"number": str(x["n"]), "mass": mass, "sym": x["sym"], "group": str(x["group"] or "none"), "period": str(x["period"])}.get(what)
    label = {"number": "Atomic number", "mass": "Atomic mass", "sym": "Symbol", "group": "Group", "period": "Period"}.get(what, "")
    head = (f'<p class="a-q">{e(label)} of {e(x["name"].lower())}</p><p class="a-big">{e(big)}</p>' if big else "")
    group = (str(x["group"]) if x["group"] else ("none (lanthanide row)" if x["cat"] == "lanthanide" else "none (actinide row)"))
    facts = [("Atomic number", str(x["n"])), ("Symbol", x["sym"]),
             ("Atomic mass", (x["mass"] + (" u" if not x["mass"].startswith("[") else "")) if x["mass"] else "Too short-lived to measure"),
             ("Type", elements.CATEGORY[x["cat"]]), ("At room temperature", x["state"].capitalize() if x["state"] != "unknown" else "Not known"),
             ("Group", group), ("Period", str(x["period"])), ("Protons and electrons", f'{x["n"]} each')]
    lis = "".join(f'<li><b>{e(k)}</b> {e(v)}</li>' for k, v in facts)
    return (f'<aside class="answer sc element">{head}<div class="el-head"><span class="el big k-{x["cat"]}"><small>{x["n"]}</small><b>{e(x["sym"])}</b>'
            f'<span>{e(x["name"])}</span></span><h2 class="a-word">{e(x["name"])}</h2></div><ul class="facts">{lis}</ul>'
            f'<p class="muted small"><a href="/search?q=periodic+table">See the periodic table</a> · '
            f'<a href="{e(elements.wiki_url(x))}" rel="noopener noreferrer">More on Wikipedia</a>. Facts built into Wysp from IUPAC\'s standard atomic weights.</p></aside>')


def element_answer(q, prefs, school, cfg):
    eq = elements.query(q) if cfg.get("elements", True) else None
    if not eq:
        return ""
    if eq[0] == "table":
        return periodic_card()
    return element_card(eq[1], eq[2])


# ---------------------------------------------------------------- Translate ----
# Words and common phrases only, from Wiktionary's translation tables (written by people).
# No machine translation and no AI: when Wiktionary has nothing, the card says so instead of guessing.

def _tr_clean(res, cfg):
    """With SafeSearch filtering on, leave out meanings and words that the blocked list catches."""
    bad = lambda t: blocked_word(t, cfg["blocked_keywords"], cfg["protected_terms"])
    tables = [(p, g, [t for t in ts if not bad(t["word"]) and not bad(t["tr"] or "")]) for p, g, ts in res["tables"] if not bad(g)]
    tables = [x for x in tables if x[2]]
    if not tables:
        return {**res, "status": "no_lang"}
    det = dict(res.get("details") or {})
    det["senses"] = [x for x in det.get("senses", []) if not bad(x)]
    return {**res, "tables": tables, "first": tables[0][2][0], "details": det if tables[0][2][0] is res["first"] else {}}


def _tr_term(t, lang, big=False):
    shown = t.get("alt") or t["word"]
    page = translate._page_name(t["word"], t["code"])
    url = "https://en.wiktionary.org/wiki/" + urllib.parse.quote(page.replace(" ", "_")) + "#" + urllib.parse.quote(lang[3].replace(" ", "_"))
    g = "".join(f' <abbr class="tr-g" title="{e(translate.gender_words([x]))}">{e(x.replace("-", " "))}</abbr>' for x in t["genders"])
    rom = t["tr"] or t.get("ts") or ""
    rom = f' <span class="tr-rom">({e(rom)})</span>' if rom and rom != shown else ""
    q = f' <span class="tr-q">{e(t["qual"])}</span>' if t.get("qual") else ""
    return f'<a href="{e(url)}" lang="{e(lang[4])}" rel="noopener noreferrer">{e(shown)}</a>{g}{rom}{q}'


def translate_body(res, phrase, key):
    lang = translate.BY_KEY.get(key) or translate.BY_KEY["es"]
    wk = lambda title: "https://en.wiktionary.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
    credit = ('<p class="muted small">From <a href="https://en.wiktionary.org" rel="noopener noreferrer">Wiktionary</a>, '
              'written by volunteers (<a href="https://creativecommons.org/licenses/by-sa/4.0/" rel="noopener noreferrer">CC BY-SA</a>). '
              'Words and common phrases only: no machine translation, nothing guessed.</p>')
    if not phrase:
        return ('<p class="tr-hint">Type an English word or a common phrase, like “cat” or “thank you”, then pick a language.</p>' + credit)
    if res is None:
        return '<p class="muted">Wiktionary didn\'t answer this time. Please try again in a moment.</p>' + credit
    if res["status"] == "no_entry":
        return (f'<p class="tr-none">Wiktionary has no entry for “{e(phrase)}”, so Wysp won\'t guess at it. '
                f'Try one word at a time, or a common phrase like “good morning”.</p>' + credit)
    if res["status"] == "no_lang":
        title = res.get("title") or phrase
        return (f'<p class="tr-none">Wiktionary has “<a href="{e(wk(title))}#Translations" rel="noopener noreferrer">{e(title)}</a>”, '
                f'but no {e(lang[1])} translation for it yet, so Wysp won\'t guess at one.</p>' + credit)
    f, det = res["first"], res.get("details") or {}
    shown = f.get("alt") or f["word"]
    bits = []
    rom = f["tr"] or f.get("ts")
    if rom and rom != shown:
        bits.append(f'<span class="tr-rom">{e(rom)}</span>')
    if det.get("ipa"):
        bits.append(f'<span class="tr-ipa" title="How it sounds (IPA)">{e(det["ipa"])}</span>')
    gw = det.get("gender") or translate.gender_words(f["genders"])
    if gw:
        bits.append(f'<span class="tr-gw">{e(gw)}</span>')
    if f.get("qual"):
        bits.append(f'<span class="tr-q">{e(f["qual"])}</span>')
    head = (f'<p class="tr-from">“{e(res["title"])}” in {e(lang[1])}</p>'
            f'<p class="tr-word" lang="{e(lang[4])}">{e(shown)}</p>'
            + (f'<p class="tr-sub">{" · ".join(bits)}</p>' if bits else ""))
    means = ""
    if det.get("senses"):
        means = (f'<div class="tr-means"><p class="tr-h">What <span lang="{e(lang[4])}">{e(shown)}</span> means in {e(lang[3])}</p>'
                 f'<ol>{"".join(f"<li>{e(x)}</li>" for x in det["senses"][:3])}</ol></div>')
    rows = []
    total = sum(len(ts) for _, _, ts in res["tables"])
    if total > 1:
        for p, g, ts in res["tables"]:
            label = " · ".join(x for x in (p, g) if x and x != "unchecked") or "translations"
            if g == "unchecked":
                label += " (not yet checked by Wiktionary editors)"
            rows.append(f'<dt>{e(label)}</dt><dd>{", ".join(_tr_term(t, lang) for t in ts)}</dd>')
    more = (f'<p class="tr-h">By meaning of “{e(res["title"])}”</p><dl class="tr-list">{"".join(rows)}</dl>') if rows else ""
    links = (f'<p class="muted small tr-links"><a href="{e(wk(res["title"]))}#Translations" rel="noopener noreferrer">All translations of “{e(res["title"])}”</a>'
             + (f' · <a href="{e(wk(det.get("page") or shown))}#{e(lang[3].replace(" ", "_"))}" rel="noopener noreferrer" lang="{e(lang[4])}">{e(shown)}</a> on Wiktionary' if shown else "")
             + '</p>')
    return head + means + more + links + credit


def translate_result(phrase, key, cfg, filt):
    try:
        res = cached_call("translate", translate.translate, (phrase, key, UA), 7 * 86400)
    except Exception as ex:
        print(f"translate: Wiktionary failed ({type(ex).__name__} {getattr(ex, 'code', '')})", file=sys.stderr, flush=True)
        return None
    if res and res["status"] == "ok" and filt:
        res = _tr_clean(res, cfg)
    return res


def translate_card(phrase, key, res, auto=False):
    names = sorted(translate.LANGS, key=lambda l: l[1])
    opts = "".join(f'<option value="{e(l[0])}"{" selected" if l[0] == key else ""}>{e(l[1])}</option>' for l in names)
    return (f'<aside class="answer trans live" data-tool="trans"{" data-auto" if auto else ""}>'
            f'<form class="tr-form" method="get" action="/search" role="search" aria-label="Translate">'
            f'<input name="tw" class="tr-in" value="{e(phrase)}" placeholder="English word or phrase" aria-label="English word or phrase" '
            f'autocomplete="off" maxlength="80" enterkeyhint="go">'
            f'<span class="tr-into" aria-hidden="true">in</span><select name="tl" class="tr-lang" aria-label="Language">{opts}</select>'
            f'<button>Translate</button></form>'
            f'<div class="tr-out" aria-live="polite">{translate_body(res, phrase, key)}</div>{_tools_js()}</aside>')


def translate_answer(q, prefs, school, cfg):
    pq = translate.parse_query(q) if osw(cfg, "translate") else None
    if not pq:
        return ""
    phrase, key, explicit = pq
    auto = not key
    key = key or "es"
    if not phrase:
        return translate_card("", key, None, auto=True)
    safe = "strict" if cfg["safe_search_locked"] else prefs.get("safe", "strict")
    filt = bool(cfg["school_filter"] and safe != "off") or school
    res = translate_result(phrase, key, cfg, filt)
    if not explicit and (not res or res["status"] != "ok"):
        return ""
    return translate_card(phrase, key, res, auto=auto)


def words_answer(q, prefs, school, cfg):
    wq = osrc.words_query(q) if osw(cfg, "datamuse") else None
    if not wq:
        return ""
    rel, word, label = wq
    words = cached_call("datamuse", osrc.datamuse, (rel, word, UA), 7 * 86400)
    if school or cfg.get("school_filter"):
        words = [w for w in words if not blocked_word(w, cfg["blocked_keywords"], cfg["protected_terms"])]
    if not words:
        return ""
    links = " ".join(f'<a href="/search?{e(urllib.parse.urlencode({"q": "define " + w}))}">{e(w)}</a>' for w in words[:24])
    return (f'<aside class="answer dict words"><h2 class="a-word">{e(label)} “{e(word)}”</h2><p class="word-list">{links}</p>'
            f'<p class="muted small">Words from <a href="https://www.datamuse.com/api/" rel="noopener noreferrer">Datamuse</a>. Click one for its meaning.</p>'
            f'<details class="dict-again"><summary>Look up another word</summary>{dict_form(word)}</details></aside>')


def chem_answer(q, prefs, school, cfg):
    cq = osrc.chem_query(q) if osw(cfg, "pubchem") else None
    if not cq:
        return ""
    name, what = cq
    c = cached_call("pubchem", osrc.pubchem, (name, UA), 30 * 86400)
    if not c or not c["formula"]:
        return ""
    sub = re.sub(r"(\d+)", r"<sub>\1</sub>", e(c["formula"]))
    big = sub if what in ("formula", "structure") else f'{e(c["weight"])} g/mol'
    return (f'<aside class="answer sc chem"><h2 class="a-word">{e(c["title"].capitalize() if c["title"].islower() else c["title"])}</h2>'
            f'<p class="a-big">{big}</p><img class="chem-img" src="{e(media.img_url(c["png"]))}" alt="Structure of {e(c["title"])}" loading="lazy">'
            f'<ul class="facts"><li><b>Formula</b> {sub}</li><li><b>Molar mass</b> {e(c["weight"])} g/mol</li>'
            f'{f"<li><b>IUPAC name</b> {e(c['iupac'])}</li>" if c["iupac"] and len(c["iupac"]) < 90 else ""}</ul>'
            f'<p class="muted small">From <a href="{e(c["url"])}" rel="noopener noreferrer">PubChem</a> (US National Library of Medicine).</p></aside>')


def country_answer(q, prefs, school, cfg):
    name = osrc.country_query(q) if osw(cfg, "countries") else ""
    if not name:
        return ""
    c = cached_call("country", osrc.country, (name, UA), 7 * 86400)
    if not c:
        return ""
    return country_card(c)


def quotes_answer(q, prefs, school, cfg):
    who = osrc.quotes_query(q) if osw(cfg, "wikiquote") else ""
    if not who:
        return ""
    safe = "strict" if school or cfg["safe_search_locked"] else prefs.get("safe", "strict")
    w = cached_call("wikiquote", osrc.wikiquote, (who, UA, safe), 7 * 86400)
    if not w:
        return ""
    quotes = w["quotes"]
    if safe != "off" and cfg.get("school_filter", True):
        quotes = [x for x in quotes if not blocked_word(x, cfg["blocked_keywords"], cfg["protected_terms"])]
    if not quotes:
        return ""
    lis = "".join(f"<li>\u201c{e(x)}\u201d</li>" for x in quotes)
    return (f'<aside class="answer quotes"><p class="a-q">Quotes by</p><h2 class="a-word">{e(w["name"])}</h2><ul class="qlist">{lis}</ul>'
            f'<p class="muted small">Sourced quotes, word for word, from <a href="{e(w["url"])}" rel="noopener noreferrer">Wikiquote</a> '
            f'(CC BY-SA 4.0), where each one lists where it was said or written.</p></aside>')


def park_html(p):
    img = f'<img class="sp-img" src="{e(media.img_url(p["thumb"]))}" alt="{e(p["alt"])}" loading="lazy">' if p["thumb"].startswith("https://") else ""
    rows = [("Where", p["states"]), ("Entrance", p["fee"]), ("Weather", p["weather"])]
    lis = "".join(f"<li><b>{e(k)}</b> {e(v)}</li>" for k, v in rows if v)
    link = f'<p class="sp-links"><a href="{e(p["url"])}" rel="noopener noreferrer">Plan a visit on NPS.gov</a></p>' if p["url"].startswith("https://") else ""
    return (f'<aside class="answer sc park">{img}<h2 class="a-word">{e(p["name"])}</h2>'
            f'{f"<p class=\"muted\">{e(p['designation'])}</p>" if p["designation"] else ""}<p>{e(p["text"])}</p><ul class="facts">{lis}</ul>{link}'
            f'<p class="muted small">From the National Park Service.{" Photo: " + e(p["credit"]) + "." if p["credit"] and img else ""}</p></aside>')


def country_card(c):
    rows = [("Capital", c["capital"]), ("Population", f'{c["population"]:,}' if c["population"] else ""),
            ("Area", f'{c["area"]:,.0f} km² ({c["area"] * 0.386102:,.0f} sq mi)' if c["area"] else ""), ("Region", c["region"]),
            ("Languages", c["languages"]), ("Currency", c["currencies"]),
            ("Economy (GDP)", f'${c["gdp"] / 1e9:,.0f} billion ({c["gdp_year"]}, World Bank)' if c.get("gdp") else "")]
    lis = "".join(f"<li><b>{e(k)}</b> {e(v)}</li>" for k, v in rows if v)
    flag = f'<img class="flag" src="{e(media.img_url(c["flag"]))}" alt="{e(c["flag_alt"] or "Flag of " + c["name"])}" loading="lazy">' if c["flag"].startswith("https://") else ""
    return (f'<aside class="answer sc country">{flag}<h2 class="a-word">{e(c["name"])}</h2>'
            f'{f"<p class=\"muted\">{e(c['official'])}</p>" if c["official"] and c["official"] != c["name"] else ""}<ul class="facts">{lis}</ul>'
            f'<p class="muted small">From <a href="https://www.wikidata.org/wiki/{e(c.get("qid", ""))}" rel="noopener noreferrer">Wikidata</a>'
            f'{" and the <a href=\"https://data.worldbank.org\" rel=\"noopener noreferrer\">World Bank</a>" if c.get("gdp") else ""}.</p></aside>')


def species_html(c):
    photo = f'<img class="sp-img" src="{e(media.img_url(c["thumb"]))}" alt="" loading="lazy">' if c["thumb"].startswith("http") else ""
    links = [f'<a href="{e(c["inat"])}" rel="noopener noreferrer">Photos and sightings on iNaturalist</a>']
    if c["gbif"]:
        links.append(f'<a href="{e(c["gbif"])}" rel="noopener noreferrer">Where it lives (GBIF map)</a>')
    common = c["common"].capitalize() if c["common"] else c["sci"]
    return (f'<aside class="answer sc species">{photo}<h2 class="a-word">{e(common)}</h2><p><i>{e(c["sci"])}</i> · {e(c["rank"])}</p>'
            f'<ul class="facts">{f"<li><b>Status</b> {e(c['status'])}</li>" if c["status"] else ""}'
            f'{f"<li><b>Sightings</b> {c['obs']:,} on iNaturalist</li>" if c["obs"] else ""}</ul>'
            f'<p class="sp-links">{" · ".join(links)}</p>'
            f'<p class="muted small">Photo: {e(c["credit"]) or "iNaturalist"}.</p></aside>')


def travel_html(v):
    img = f'<img class="sp-img" src="{e(media.img_url(v["thumb"]))}" alt="" loading="lazy">' if v["thumb"].startswith("https://") else ""
    return (f'<aside class="answer sc travel">{img}<h2 class="a-word">{e(v["title"])} travel guide</h2><p>{e(v["text"])}</p>'
            f'<p class="sp-links"><a href="{e(v["url"])}" rel="noopener noreferrer">Read the full guide on Wikivoyage</a></p>'
            f'<p class="muted small">From Wikivoyage, the free travel guide (CC BY-SA).</p></aside>')


def side_extras(q, wiki, cfg, school, band, filt):
    """Cards for the side column: a species card, a country card or a travel guide."""
    out = ""
    desc = ((wiki or {}).get("desc") or "").lower()
    try:
        if osw(cfg, "inaturalist") and re.search(r"\b(species|genus|family|order|subspecies) of\b", desc):
            c = cached_call("species", osrc.species_card, (q, UA, osw(cfg, "gbif")), 7 * 86400)
            if c:
                out += species_html(c)
        elif osw(cfg, "countries") and re.search(r"\b(country|sovereign state|island nation|kingdom|republic)\b", desc) and len(q.split()) <= 4:
            c = cached_call("country", osrc.country, (q.strip(), UA), 7 * 86400)
            if c:
                out += country_card(c)
        if osw(cfg, "nps") and (osrc.PARK_WORDS.search(q) or osrc.PARK_WORDS.search(desc)):
            key = optional_key("smithsonian") or optional_key("usda")
            p = cached_call("nps", osrc.nps_park, (q.strip(), key, UA), 7 * 86400) if key else None
            if p:
                out += park_html(p)
        place = osrc.travel_place(q) if osw(cfg, "wikivoyage") and band != "k5" else ""
        if place:
            v = cached_call("voyage", osrc.wikivoyage, (place, UA), 7 * 86400)
            if v and not (filt and blocked_word(v["text"], cfg["blocked_keywords"], cfg["protected_terms"])):
                out += travel_html(v)
    except Exception as ex:
        print(f"side card failed ({type(ex).__name__} {ex})", file=sys.stderr, flush=True)
    return out


def nutrition_answer(q):
    """Calories and the main nutrients per 100 grams, from USDA FoodData Central (public domain)."""
    fq = nutrition.food_query(q)
    if not fq:
        return ""
    try:
        key = api_key("usda")
    except NotConfigured:
        try:
            key = api_key("smithsonian")      # also an api.data.gov key
        except NotConfigured:
            return ""
    food, focus = fq
    try:
        hit = cached_call(f"usda:{food}", nutrition.lookup, (food, key, UA), 7 * 86400)
    except Exception as ex:
        print(f"nutrition: USDA failed ({type(ex).__name__} {getattr(ex, 'code', '')})", file=sys.stderr, flush=True)
        return ""
    if not hit:
        return ""
    vals = hit["values"]
    focus = focus if focus in vals else "calories"
    label = {k: (lab, unit) for k, lab, _n, unit in nutrition.NUTRIENTS}
    big_lab, big_unit = label[focus]
    big = (f'{nutrition.fmt(vals[focus])} {"Calories" if focus == "calories" else e(big_unit) + " of " + e(big_lab.lower())}')
    rows = "".join(f'<li><span class="wn">{e(label[k][0])}</span><span class="wt">{nutrition.fmt(vals[k])} {"" if k == "calories" else e(label[k][1])}</span></li>'
                   for k in ("calories", "protein", "fat", "carbs", "sugar", "fiber", "sodium") if k in vals and k != focus)
    link = f"https://fdc.nal.usda.gov/food-details/{hit['fdc']}/nutrients"
    return (f'<aside class="answer nut"><h2 class="a-word">{e(hit["name"])}</h2>'
            f'<p class="wx-now"><span class="a-big">{big}</span><span>in 100 grams (about 3½ ounces)</span></p>'
            f'<ul class="wx-days nut-list">{rows}</ul>'
            f'<p class="muted small">From <a href="{e(link)}" rel="noopener noreferrer">USDA FoodData Central</a>, the US Department of Agriculture\'s food database. '
            f'Amounts vary with size, ripeness and cooking.</p></aside>')
