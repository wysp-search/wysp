"""The weather card at the top of the results: an icon drawn here for the kind of weather, the temperature now,
feels-like, wind, humidity, chance of rain or snow, air quality, sunrise and sunset, the next hours and days,
any National Weather Service alerts, and a photo of the town from Wikimedia Commons when there's a good one.
Icons are plain SVG made on our server, coloured by the theme's CSS (no inline styles, nothing fetched)."""
import datetime as dt
import math
import re

import media
import quick
from core import e

# --------------------------------------------------------------- icons ----

def wx_kind(short):
    """NWS / Open-Meteo words -> one of the icon kinds."""
    t = (short or "").lower()
    if "rain" in t and "snow" in t and "thunder" not in t:
        return "sleet"
    for kind, words in (("thunder", ("thunder", "t-storm", "tstorm")), ("sleet", ("sleet", "freezing", "ice pellets", "wintry mix")),
                        ("snow", ("snow", "flurr", "blizzard")), ("showers", ("shower",)), ("drizzle", ("drizzle", "sprinkle")),
                        ("rain", ("rain",)), ("fog", ("fog", "haze", "smoke", "mist", "dust")),
                        ("partly", ("partly",)), ("mostlyclear", ("mostly sunny", "mostly clear", "few clouds")),
                        ("mostlycloudy", ("mostly cloudy", "considerable cloud")), ("cloudy", ("cloud", "overcast")),
                        ("wind", ("wind", "breez", "blustery")), ("clear", ("sunny", "clear", "fair", "hot"))):
        if any(w in t for w in words):
            return kind
    return "partly" if t else "clear"


def _rays(cx, cy, r1, r2):
    out = []
    for i in range(8):
        a = math.radians(i * 45)
        out.append(f'M{cx + r1 * math.cos(a):.1f} {cy + r1 * math.sin(a):.1f}L{cx + r2 * math.cos(a):.1f} {cy + r2 * math.sin(a):.1f}')
    return "".join(out)


def _sun(cx, cy, r):
    return (f'<path class="wi-ray" d="{_rays(cx, cy, r * 1.45, r * 1.95)}"/>'
            f'<circle class="wi-sun" cx="{cx}" cy="{cy}" r="{r}"/>')


def _moon(cx, cy, r):
    # a crescent: a circle with a smaller bite taken out of its upper right
    return (f'<path class="wi-moon" d="M{cx + r * .35:.1f} {cy - r:.1f}A{r} {r} 0 1 0 {cx + r:.1f} {cy + r * .45:.1f}'
            f'A{r * .8:.1f} {r * .8:.1f} 0 0 1 {cx + r * .35:.1f} {cy - r:.1f}Z"/>')


def _cloud(x, y, s=1.0, cls="wi-cloud"):
    """A rounded cloud whose flat bottom-left corner sits at (x, y)."""
    def p(dx, dy):
        return f"{x + dx * s:.1f} {y + dy * s:.1f}"
    return (f'<path class="{cls}" d="M{p(6, 0)}H{p(36, 0)}A{9 * s:.1f} {9 * s:.1f} 0 0 0 {p(36, -18)}'
            f'A{12 * s:.1f} {12 * s:.1f} 0 0 0 {p(13, -20)}A{8 * s:.1f} {8 * s:.1f} 0 0 0 {p(6, 0)}Z"/>')


def _drops(xs, y, n_len=7):
    return "".join(f'<path class="wi-drop" d="M{x} {y}l-2.5 {n_len}"/>' for x in xs)


def _flakes(pts):
    out = []
    for x, y in pts:
        out.append(f'<path class="wi-flake" d="M{x} {y - 3.5}v7M{x - 3} {y - 1.75}l6 3.5M{x - 3} {y + 1.75}l6 -3.5"/>')
    return "".join(out)


def wx_svg(short, day=True, cls="wx-ic"):
    """The picture for a kind of weather, day or night. Sized and coloured by CSS."""
    k = wx_kind(short)
    sky = _sun if day else _moon
    if k == "clear":
        body = sky(32, 32, 12) if day else _moon(30, 32, 16)
    elif k == "mostlyclear":
        body = (sky(27, 26, 11) if day else _moon(26, 25, 13)) + _cloud(28, 52, .72)
    elif k == "partly":
        body = (sky(24, 24, 10) if day else _moon(23, 22, 12)) + _cloud(14, 52, 1.0)
    elif k == "mostlycloudy":
        body = (sky(20, 20, 8) if day else _moon(19, 18, 9)) + _cloud(24, 40, .7, "wi-cloud2") + _cloud(10, 54, 1.0)
    elif k == "cloudy":
        body = _cloud(24, 36, .75, "wi-cloud2") + _cloud(10, 52, 1.05)
    elif k in ("rain", "showers", "drizzle"):
        lead = (sky(22, 18, 8) if day else _moon(21, 16, 9)) if k == "showers" else ""
        xs = (22, 32) if k == "drizzle" else (20, 29, 38, 47)
        body = lead + _cloud(12, 42, 1.0) + _drops(xs, 47, 6 if k == "drizzle" else 9)
    elif k == "snow":
        body = _cloud(12, 42, 1.0) + _flakes([(21, 51), (34, 56), (46, 50)])
    elif k == "sleet":
        body = _cloud(12, 42, 1.0) + _drops((22, 42), 47, 8) + _flakes([(32, 54)])
    elif k == "thunder":
        body = (_cloud(12, 40, 1.0) + '<path class="wi-bolt" d="M34 38l-8 13h7l-4 11 11-15h-7l4-9z"/>'
                + _drops((20, 47), 45, 7))
    elif k == "fog":
        body = _cloud(12, 34, .95) + '<path class="wi-fog" d="M10 42h40M16 49h38M10 56h34"/>'
    else:      # wind
        body = '<path class="wi-wind" d="M8 26h30a6 6 0 1 0-6-6M8 36h42a7 7 0 1 1-7 7M8 46h22"/>'
    return (f'<svg class="{cls} wk-{k}" viewBox="0 0 64 64" aria-hidden="true" focusable="false">{body}</svg>')


# ------------------------------------------------------------- the card ----

def _deg(v, unit=""):
    return "–" if v is None or v == "" else f"{v}°{unit}"


def _short_day(name):
    n = (name or "").strip()
    if n.lower() in ("today", "this afternoon", "this morning", "overnight", "tonight", "this evening"):
        return "Today" if n.lower() not in ("tonight", "overnight", "this evening") else "Tonight"
    return n.split()[0][:3]


def forecast_days(periods, n=7):
    """NWS day/night periods (or Open-Meteo days) -> up to n days with high, low, words and chance of rain."""
    out = []
    i = 0
    while i < len(periods) and len(out) < n:
        p = periods[i]
        if "hi" in p:                                   # Open-Meteo gives whole days already
            out.append({"name": _short_day(p["name"]), "hi": p["hi"], "lo": p["lo"], "short": p["short"], "pop": p.get("pop"), "day": True})
            i += 1
            continue
        if p.get("day"):
            nxt = periods[i + 1] if i + 1 < len(periods) and not periods[i + 1].get("day") else None
            pops = [x for x in (p.get("pop"), nxt.get("pop") if nxt else None) if x is not None]
            out.append({"name": _short_day(p["name"]), "hi": p["temp"], "lo": nxt["temp"] if nxt else None,
                        "short": p["short"], "pop": max(pops) if pops else None, "day": True})
            i += 2 if nxt else 1
        else:                                           # it's evening: tonight first, with only a low
            out.append({"name": _short_day(p["name"]), "hi": None, "lo": p["temp"], "short": p["short"], "pop": p.get("pop"), "day": False})
            i += 1
    return out


def _pop(v, cls="wx-pop"):
    if not v:
        return ""
    return f'<span class="{cls}"><svg class="wx-dropi" viewBox="0 0 10 14" aria-hidden="true"><path d="M5 1C3 5 1 7 1 9.5a4 4 0 0 0 8 0C9 7 7 5 5 1z"/></svg>{e(v)}%</span>'


def _clock(t):
    return quick.clock(t) if t else ""


def _hour(t):
    h = t.hour % 12 or 12
    return f'{h} {"AM" if t.hour < 12 else "PM"}'


def card_html(town, fc, credit, *, hourly=None, alerts=None, aqi=None, sun=None, photo=None, note=""):
    """The whole weather card. fc[0] is now (a station reading or the first forecast period), fc[1:] the forecast."""
    now = fc[0]
    unit = now.get("unit", "F")
    rest = fc[1:] if now.get("name") == "Now" else fc
    days = forecast_days(rest)
    today = days[0] if days else None

    al = ""
    for a in (alerts or [])[:3]:
        m = re.search(r"\buntil (.+?)(?: by |$)", a.get("headline") or "")
        a = dict(a, headline=("Until " + m.group(1)) if m else "")
        al += (f'<p class="wx-alert wx-sev-{e((a.get("severity") or "x").lower())}"><svg class="wx-warn" viewBox="0 0 20 20" aria-hidden="true">'
               f'<path d="M10 2 19 18H1z"/><path class="wx-warn-mark" d="M10 8v4.5M10 15v.5"/></svg>'
               f'<span><b>{e(a["event"])}</b>{(" · " + e(a["headline"])) if a.get("headline") else ""}</span></p>')
    if al:
        al = f'<div class="wx-alerts">{al}<p class="wx-alert-more muted small">From the National Weather Service. ' \
             f'Follow local officials\' instructions.</p></div>'

    hi_lo = ""
    if today:
        bits = ([f"High {_deg(today['hi'])}"] if today.get("hi") is not None else []) + \
               ([f"Low {_deg(today['lo'])}"] if today.get("lo") is not None else [])
        hi_lo = " · ".join(bits)
    feels = now.get("feels")
    feel_t = f"Feels like {_deg(feels)}" if feels is not None and feels != now.get("temp") else ""
    sub = " · ".join(x for x in (feel_t, hi_lo) if x)

    pic = ""
    if photo:
        cred = " · ".join(e(x) for x in (photo.get("artist"), photo.get("license")) if x)
        pic = (f'<figure class="wx-photo"><img src="{e(media.img_url(photo["thumb"]))}" alt="{e(photo["title"])}" loading="lazy">'
               f'<figcaption><a href="{e(photo["page"])}" rel="noopener noreferrer">Photo</a>{(" · " + cred) if cred else ""}</figcaption></figure>')

    head = (f'<div class="wx-head{" has-photo" if pic else ""}">'
            f'<div class="wx-icon">{wx_svg(now.get("short"), now.get("day", True), "wx-ic wx-ic-big")}</div>'
            f'<div class="wx-main"><h2 class="wx-place">{e(town)}</h2>'
            f'<p class="wx-temp">{e(now["temp"])}<span class="wx-unit">°{e(unit)}</span></p>'
            f'<p class="wx-cond">{e(now.get("short") or "")}</p>'
            f'{f"<p class={chr(34)}wx-sub{chr(34)}>{e(sub)}</p>" if sub else ""}</div>{pic}</div>')

    facts = []
    if now.get("wind"):
        facts.append(("Wind", now["wind"]))
    if now.get("humidity") is not None:
        facts.append(("Humidity", f'{now["humidity"]}%'))
    pop_now = now.get("pop") if now.get("pop") is not None else (today or {}).get("pop")
    facts.append(("Rain or snow", f"{pop_now or 0}% chance"))
    if aqi:
        facts.append(("Air quality", f"{aqi[0]} · {aqi[1]}"))
    if sun:
        facts.append(("Sunrise · Sunset", f"{_clock(sun[0])} · {_clock(sun[1])}"))
    facts_h = "".join(f'<li><span class="wx-fl">{e(k)}</span><span class="wx-fv">{e(v)}</span></li>' for k, v in facts)
    facts_h = f'<ul class="wx-facts">{facts_h}</ul>'

    hours_h = ""
    if hourly:
        cells = "".join(f'<li><span class="wh-t">{"Now" if i == 0 else e(_hour(h["start"]))}</span>{wx_svg(h["short"], h["day"], "wx-ic wx-ic-sm")}'
                        f'<span class="wh-d">{e(_deg(h["temp"]))}</span>{_pop(h.get("pop") if (h.get("pop") or 0) >= 20 else 0)}</li>'
                        for i, h in enumerate(hourly))
        hours_h = f'<div class="wx-sec"><h3 class="wx-h">Next hours</h3><ul class="wx-hours">{cells}</ul></div>'

    days_h = ""
    if days:
        cells = "".join(f'<li><span class="wd-n">{e(d["name"])}</span>{wx_svg(d["short"], d["day"], "wx-ic wx-ic-sm")}'
                        f'<span class="wd-t"><b>{e(_deg(d["hi"]) if d["hi"] is not None else "")}</b>'
                        f'<span class="wd-lo">{e(_deg(d["lo"])) if d["lo"] is not None else ""}</span></span>'
                        f'{_pop(d.get("pop") if (d.get("pop") or 0) >= 20 else 0)}<span class="wd-s">{e(d["short"])}</span></li>'
                        for d in days)
        days_h = f'<div class="wx-sec"><h3 class="wx-h">Next days</h3><ul class="wx-week">{cells}</ul></div>'

    more = ""
    detail = [p for p in rest[:4] if p.get("detail")]
    if detail or now.get("dew") is not None or now.get("station"):
        rows = "".join(f'<p><b>{e(p["name"])}:</b> {e(p["detail"])}</p>' for p in detail)
        extra = []
        if now.get("dew") is not None:
            extra.append(f'Dew point {_deg(now["dew"])}')
        if now.get("station"):
            when = now.get("when")
            extra.append(f'Reading from weather station {e(now["station"])}'
                         + (f' at {e(_clock(when.astimezone(sun[0].tzinfo)))}' if when and sun else ""))
        more = (f'<details class="wx-more"><summary>More details</summary>{rows}'
                f'{f"<p class={chr(34)}muted small{chr(34)}>{" · ".join(extra)}</p>" if extra else ""}</details>')

    aq_credit = (' Air quality from <a href="https://open-meteo.com/en/docs/air-quality-api" rel="noopener noreferrer">Open-Meteo</a> '
                 '(CAMS model, US AQI).') if aqi else ""
    return (f'<aside class="answer wx wxc">{al}{head}{facts_h}{hours_h}{days_h}{more}'
            f'<p class="muted small wx-credit">{credit}{aq_credit}{" Sunrise and sunset worked out by Wysp." if sun else ""}</p>{note}</aside>')


def sun_for(lat, lon, tz):
    try:
        return quick.sun_times(lat, lon, dt.datetime.now(tz).date(), tz)
    except Exception:
        return None


def is_daytime(sun, tz):
    if not sun:
        return None
    now = dt.datetime.now(tz)
    return sun[0] <= now < sun[1]

