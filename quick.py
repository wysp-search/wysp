"""Quick answers worked out on our own server: currency (from published daily rates), time
and dates, sunrise and sunset, holidays, tracking-number links, and little tools.

Nothing here is guessed or made up. Dates and sun times are calculated; exchange rates are
the European Central Bank's reference rates (passed in by the caller); a tracking number is
only turned into a link to the carrier's own tracking page, and is never sent anywhere.
"""
import datetime as dt
import math
import random
import re

# ------------------------------------------------------------- currency ----

CURRENCY_NAMES = {
    "usd": "USD", "us dollar": "USD", "us dollars": "USD", "dollar": "USD", "dollars": "USD", "american dollars": "USD", "bucks": "USD", "$": "USD",
    "eur": "EUR", "euro": "EUR", "euros": "EUR", "€": "EUR",
    "gbp": "GBP", "pound": "GBP", "pounds": "GBP", "british pound": "GBP", "british pounds": "GBP", "pound sterling": "GBP", "sterling": "GBP", "quid": "GBP", "£": "GBP",
    "jpy": "JPY", "yen": "JPY", "japanese yen": "JPY", "¥": "JPY",
    "cad": "CAD", "canadian dollar": "CAD", "canadian dollars": "CAD",
    "aud": "AUD", "australian dollar": "AUD", "australian dollars": "AUD",
    "nzd": "NZD", "new zealand dollar": "NZD", "new zealand dollars": "NZD", "nz dollars": "NZD",
    "mxn": "MXN", "peso": "MXN", "pesos": "MXN", "mexican peso": "MXN", "mexican pesos": "MXN",
    "inr": "INR", "rupee": "INR", "rupees": "INR", "indian rupee": "INR", "indian rupees": "INR", "₹": "INR",
    "cny": "CNY", "yuan": "CNY", "renminbi": "CNY", "rmb": "CNY", "chinese yuan": "CNY",
    "chf": "CHF", "swiss franc": "CHF", "swiss francs": "CHF", "franc": "CHF", "francs": "CHF",
    "krw": "KRW", "won": "KRW", "korean won": "KRW",
    "brl": "BRL", "real": "BRL", "reais": "BRL", "brazilian real": "BRL",
    "zar": "ZAR", "rand": "ZAR", "south african rand": "ZAR",
    "sek": "SEK", "swedish krona": "SEK", "swedish kronor": "SEK",
    "nok": "NOK", "norwegian krone": "NOK", "norwegian kroner": "NOK",
    "dkk": "DKK", "danish krone": "DKK", "danish kroner": "DKK",
    "pln": "PLN", "zloty": "PLN", "polish zloty": "PLN",
    "hkd": "HKD", "hong kong dollar": "HKD", "hong kong dollars": "HKD",
    "sgd": "SGD", "singapore dollar": "SGD", "singapore dollars": "SGD",
    "try": "TRY", "lira": "TRY", "turkish lira": "TRY",
    "ils": "ILS", "shekel": "ILS", "shekels": "ILS", "israeli shekel": "ILS",
    "czk": "CZK", "koruna": "CZK", "czech koruna": "CZK",
    "huf": "HUF", "forint": "HUF", "hungarian forint": "HUF",
    "isk": "ISK", "krona": "ISK", "icelandic krona": "ISK",
    "php": "PHP", "philippine peso": "PHP", "philippine pesos": "PHP",
    "thb": "THB", "baht": "THB", "thai baht": "THB",
    "idr": "IDR", "rupiah": "IDR", "indonesian rupiah": "IDR",
    "myr": "MYR", "ringgit": "MYR", "malaysian ringgit": "MYR",
    "ron": "RON", "leu": "RON", "romanian leu": "RON",
    "bgn": "BGN", "lev": "BGN", "bulgarian lev": "BGN",
}
CURRENCY_LABEL = {"USD": "US dollars", "EUR": "euros", "GBP": "British pounds", "JPY": "Japanese yen", "CAD": "Canadian dollars",
                  "AUD": "Australian dollars", "NZD": "New Zealand dollars", "MXN": "Mexican pesos", "INR": "Indian rupees",
                  "CNY": "Chinese yuan", "CHF": "Swiss francs", "KRW": "South Korean won", "BRL": "Brazilian reais",
                  "ZAR": "South African rand", "SEK": "Swedish kronor", "NOK": "Norwegian kroner", "DKK": "Danish kroner",
                  "PLN": "Polish zloty", "HKD": "Hong Kong dollars", "SGD": "Singapore dollars", "TRY": "Turkish lira",
                  "ILS": "Israeli shekels", "CZK": "Czech koruna", "HUF": "Hungarian forint", "ISK": "Icelandic krónur",
                  "PHP": "Philippine pesos", "THB": "Thai baht", "IDR": "Indonesian rupiah", "MYR": "Malaysian ringgit",
                  "RON": "Romanian lei", "BGN": "Bulgarian lev"}
_CUR = "|".join(sorted((re.escape(k) for k in CURRENCY_NAMES), key=len, reverse=True))
_NUM = r"(\d[\d,]*(?:\.\d+)?)\s*(k|thousand|million|m)?"
_CUR_PATS = [
    re.compile(rf"^(?:convert |how much is |what is |what's )?(?:({_CUR})\s*)?{_NUM}\s*({_CUR})?\s+(?:to|in|into|=|in terms of)\s+({_CUR})\??$"),
    re.compile(rf"^(?:exchange rate |rate )?(?:from )?({_CUR})\s+(?:to|in|into|vs|/)\s+({_CUR})(?: exchange rate| rate)?\??$"),
    re.compile(rf"^({_CUR}) (?:exchange rate|to dollars?|rate)$"),
]


def currency_query(q):
    """(amount, "USD", "EUR") or None."""
    s = " ".join((q or "").lower().replace("us$", "$").split())
    m = _CUR_PATS[0].match(s)
    if m:
        sym, num, mult, cur1, cur2 = m.groups()
        a = sym or cur1
        if not a:
            return None
        n = float(num.replace(",", ""))
        n *= {"k": 1e3, "thousand": 1e3, "million": 1e6, "m": 1e6}.get(mult or "", 1)
        fa, fb = CURRENCY_NAMES[a], CURRENCY_NAMES[m.group(5)]
        return (n, fa, fb) if fa != fb else None
    m = _CUR_PATS[1].match(s)
    if m:
        fa, fb = CURRENCY_NAMES[m.group(1)], CURRENCY_NAMES[m.group(2)]
        return (1.0, fa, fb) if fa != fb else None
    m = _CUR_PATS[2].match(s)
    if m:
        fa = CURRENCY_NAMES[m.group(1)]
        return (1.0, fa, "USD") if fa != "USD" else (1.0, "USD", "EUR")
    return None


def money(n, cur):
    digits = 0 if cur in ("JPY", "KRW", "HUF", "IDR", "ISK") else 2
    if n and abs(n) < 0.01:
        digits = 4
    return f"{n:,.{digits}f}"


# -------------------------------------------------------------- time zones ----
# Places people often ask about. Anything else is looked up by the caller (map + Open-Meteo).
ZONES = {
    "new york": "America/New_York", "nyc": "America/New_York", "boston": "America/New_York", "washington dc": "America/New_York",
    "washington d.c.": "America/New_York", "philadelphia": "America/New_York", "miami": "America/New_York", "atlanta": "America/New_York",
    "detroit": "America/Detroit", "pittsburgh": "America/New_York", "harrisburg": "America/New_York", "orlando": "America/New_York",
    "chicago": "America/Chicago", "houston": "America/Chicago", "dallas": "America/Chicago", "austin": "America/Chicago",
    "new orleans": "America/Chicago", "minneapolis": "America/Chicago", "st. louis": "America/Chicago", "nashville": "America/Chicago",
    "denver": "America/Denver", "salt lake city": "America/Denver", "phoenix": "America/Phoenix", "arizona": "America/Phoenix",
    "los angeles": "America/Los_Angeles", "la": "America/Los_Angeles", "san francisco": "America/Los_Angeles", "seattle": "America/Los_Angeles",
    "portland": "America/Los_Angeles", "las vegas": "America/Los_Angeles", "san diego": "America/Los_Angeles",
    "anchorage": "America/Anchorage", "alaska": "America/Anchorage", "honolulu": "Pacific/Honolulu", "hawaii": "Pacific/Honolulu",
    "toronto": "America/Toronto", "montreal": "America/Toronto", "ottawa": "America/Toronto", "vancouver": "America/Vancouver",
    "calgary": "America/Edmonton", "halifax": "America/Halifax", "mexico city": "America/Mexico_City", "mexico": "America/Mexico_City",
    "puerto rico": "America/Puerto_Rico", "havana": "America/Havana", "bogota": "America/Bogota", "lima": "America/Lima",
    "santiago": "America/Santiago", "buenos aires": "America/Argentina/Buenos_Aires", "argentina": "America/Argentina/Buenos_Aires",
    "sao paulo": "America/Sao_Paulo", "são paulo": "America/Sao_Paulo", "rio de janeiro": "America/Sao_Paulo", "brazil": "America/Sao_Paulo",
    "london": "Europe/London", "uk": "Europe/London", "england": "Europe/London", "scotland": "Europe/London", "edinburgh": "Europe/London",
    "dublin": "Europe/Dublin", "ireland": "Europe/Dublin", "lisbon": "Europe/Lisbon", "portugal": "Europe/Lisbon",
    "paris": "Europe/Paris", "france": "Europe/Paris", "berlin": "Europe/Berlin", "germany": "Europe/Berlin", "madrid": "Europe/Madrid",
    "spain": "Europe/Madrid", "barcelona": "Europe/Madrid", "rome": "Europe/Rome", "italy": "Europe/Rome", "milan": "Europe/Rome",
    "amsterdam": "Europe/Amsterdam", "netherlands": "Europe/Amsterdam", "brussels": "Europe/Brussels", "zurich": "Europe/Zurich",
    "geneva": "Europe/Zurich", "switzerland": "Europe/Zurich", "vienna": "Europe/Vienna", "prague": "Europe/Prague", "warsaw": "Europe/Warsaw",
    "stockholm": "Europe/Stockholm", "oslo": "Europe/Oslo", "copenhagen": "Europe/Copenhagen", "helsinki": "Europe/Helsinki",
    "athens": "Europe/Athens", "greece": "Europe/Athens", "istanbul": "Europe/Istanbul", "turkey": "Europe/Istanbul", "kyiv": "Europe/Kyiv",
    "kiev": "Europe/Kyiv", "ukraine": "Europe/Kyiv", "moscow": "Europe/Moscow", "reykjavik": "Atlantic/Reykjavik", "iceland": "Atlantic/Reykjavik",
    "cairo": "Africa/Cairo", "egypt": "Africa/Cairo", "lagos": "Africa/Lagos", "nigeria": "Africa/Lagos", "nairobi": "Africa/Nairobi",
    "kenya": "Africa/Nairobi", "johannesburg": "Africa/Johannesburg", "cape town": "Africa/Johannesburg", "south africa": "Africa/Johannesburg",
    "casablanca": "Africa/Casablanca", "accra": "Africa/Accra", "addis ababa": "Africa/Addis_Ababa",
    "dubai": "Asia/Dubai", "abu dhabi": "Asia/Dubai", "riyadh": "Asia/Riyadh", "jerusalem": "Asia/Jerusalem", "tel aviv": "Asia/Jerusalem",
    "israel": "Asia/Jerusalem", "tehran": "Asia/Tehran", "karachi": "Asia/Karachi", "pakistan": "Asia/Karachi",
    "delhi": "Asia/Kolkata", "new delhi": "Asia/Kolkata", "mumbai": "Asia/Kolkata", "bangalore": "Asia/Kolkata", "india": "Asia/Kolkata",
    "kolkata": "Asia/Kolkata", "kathmandu": "Asia/Kathmandu", "dhaka": "Asia/Dhaka", "bangkok": "Asia/Bangkok", "thailand": "Asia/Bangkok",
    "hanoi": "Asia/Bangkok", "jakarta": "Asia/Jakarta", "singapore": "Asia/Singapore", "kuala lumpur": "Asia/Kuala_Lumpur",
    "manila": "Asia/Manila", "philippines": "Asia/Manila", "hong kong": "Asia/Hong_Kong", "beijing": "Asia/Shanghai", "shanghai": "Asia/Shanghai",
    "china": "Asia/Shanghai", "taipei": "Asia/Taipei", "taiwan": "Asia/Taipei", "seoul": "Asia/Seoul", "south korea": "Asia/Seoul",
    "korea": "Asia/Seoul", "tokyo": "Asia/Tokyo", "osaka": "Asia/Tokyo", "japan": "Asia/Tokyo",
    "sydney": "Australia/Sydney", "melbourne": "Australia/Melbourne", "brisbane": "Australia/Brisbane", "perth": "Australia/Perth",
    "adelaide": "Australia/Adelaide", "auckland": "Pacific/Auckland", "wellington": "Pacific/Auckland", "new zealand": "Pacific/Auckland",
    "fiji": "Pacific/Fiji", "utc": "UTC", "gmt": "UTC",
    "eastern time": "America/New_York", "est": "America/New_York", "edt": "America/New_York", "central time": "America/Chicago",
    "cst": "America/Chicago", "mountain time": "America/Denver", "mst": "America/Denver", "pacific time": "America/Los_Angeles",
    "pst": "America/Los_Angeles", "pdt": "America/Los_Angeles",
}
_TIME_Q = re.compile(r"^(?:what(?:'s| is) )?(?:the )?(?:current |local )?time(?: right)?(?: now)?(?: is it)?(?: right now)?(?: in| at)? ?(.{0,50}?)(?: right now| now)?\??$|"
                     r"^what time is it(?: right now)?(?: in| at)? ?(.{0,50}?)(?: right now)?\??$|"
                     r"^(.{2,50}?) (?:time|time now|local time|current time)$|^time ?zone (?:of|in|for) (.{2,50})$|^(.{2,50}) time ?zone$")


def time_query(q):
    """"" for "what time is it", a place name for "time in Tokyo", or None."""
    s = " ".join((q or "").lower().split()).rstrip("?")
    if s in ("time", "what time is it", "current time", "time now", "what's the time", "what is the time", "local time"):
        return ""
    m = re.match(r"^time ?zone (?:of|in|for) (.{2,50})$|^(.{2,50}) time ?zone$", s)
    if m:
        return (m.group(1) or m.group(2)).strip()
    m = _TIME_Q.match(s)
    if not m:
        return None
    place = next((g for g in m.groups() if g), "").strip()
    if place.startswith(("the ", "a ")):
        place = place.split(" ", 1)[1]
    if not place or re.search(r"\b(out|travel|machine|management|lapse|square|signature|period|table|limit|zone|complexity|of day|flies|"
                              r"capsule|crisis|warp|loop|stamp|sheet|card|clock|tracker|value|series|bottle|after time|again)\b", place):
        return None if place else ""
    if place in ("me", "here", "my area", "my town"):
        return ""
    return place


def utc_offset(now):
    off = now.utcoffset() or dt.timedelta(0)
    mins = int(off.total_seconds() // 60)
    sign = "+" if mins >= 0 else "−"
    h, m = divmod(abs(mins), 60)
    return f"UTC{sign}{h}" + (f":{m:02d}" if m else "")


def diff_words(there, here):
    d = ((there.utcoffset() or dt.timedelta(0)) - (here.utcoffset() or dt.timedelta(0))).total_seconds() / 3600
    if abs(d) < 0.01:
        return "the same time as you"
    hrs = abs(d)
    txt = (f"{hrs:g} hour" + ("" if hrs == 1 else "s")) if hrs == int(hrs) else f"{int(hrs)} hours {int(round(hrs % 1 * 60))} minutes"
    return f"{txt} {'ahead of' if d > 0 else 'behind'} you"


def clock(t):
    return t.strftime("%-I:%M %p")


# ------------------------------------------------------- sunrise and sunset ----

def sun_times(lat, lon, day, tz):
    """Sunrise and sunset (NOAA's method, about a minute's accuracy) as local datetimes, or None in polar day/night."""
    n = day.timetuple().tm_yday
    out = []
    for rising in (True, False):
        lng_hour = lon / 15
        t = n + ((6 if rising else 18) - lng_hour) / 24
        M = 0.9856 * t - 3.289
        L = (M + 1.916 * math.sin(math.radians(M)) + 0.020 * math.sin(math.radians(2 * M)) + 282.634) % 360
        RA = math.degrees(math.atan(0.91764 * math.tan(math.radians(L)))) % 360
        RA = (RA + (math.floor(L / 90) * 90 - math.floor(RA / 90) * 90)) / 15
        sin_dec = 0.39782 * math.sin(math.radians(L))
        cos_dec = math.cos(math.asin(sin_dec))
        cos_h = (math.cos(math.radians(90.833)) - sin_dec * math.sin(math.radians(lat))) / (cos_dec * math.cos(math.radians(lat)))
        if cos_h > 1 or cos_h < -1:
            return None
        H = (360 - math.degrees(math.acos(cos_h))) if rising else math.degrees(math.acos(cos_h))
        T = H / 15 + RA - 0.06571 * t - 6.622
        ut = (T - lng_hour) % 24
        base = dt.datetime(day.year, day.month, day.day, tzinfo=dt.timezone.utc) + dt.timedelta(hours=ut)
        local = base.astimezone(tz)
        # keep it on the asked-for local day
        if local.date() != day:
            local = (base + dt.timedelta(days=(day - local.date()).days)).astimezone(tz)
        out.append(local)
    return tuple(out)


_SUN_Q = re.compile(r"^(?:what time is |when is |when's |time of )?(?:the )?(sunrise|sunset|sun ?rise|sun ?set|sun up|sundown)(?: time)?(?: today| tomorrow)?(?: in| at| for)? ?(.{0,50}?)(?: today| tomorrow)?\??$|"
                    r"^what time does the sun (rise|set)(?: today| tomorrow)?(?: in| at)? ?(.{0,50}?)(?: today| tomorrow)?\??$")


def sun_query(q):
    s = " ".join((q or "").lower().split())
    m = _SUN_Q.match(s)
    if not m:
        return None
    which = (m.group(1) or m.group(3) or "").replace(" ", "")
    which = "sunrise" if which in ("sunrise", "rise", "sunup") else "sunset"
    place = (m.group(2) or m.group(4) or "").strip()
    return which, place, "tomorrow" in s


# ------------------------------------------------------- holidays and dates ----

def easter(y):
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return dt.date(y, month, day)


def nth_weekday(y, month, weekday, n):
    """n-th weekday (0=Monday) of a month; n=-1 is the last one."""
    if n > 0:
        d = dt.date(y, month, 1)
        d += dt.timedelta(days=(weekday - d.weekday()) % 7)
        return d + dt.timedelta(weeks=n - 1)
    d = dt.date(y + (month == 12), month % 12 + 1, 1) - dt.timedelta(days=1)
    return d - dt.timedelta(days=(d.weekday() - weekday) % 7)


HOLIDAYS = {   # US holidays and well-known days whose dates follow a fixed rule
    "new year's day": lambda y: dt.date(y, 1, 1),
    "martin luther king jr. day": lambda y: nth_weekday(y, 1, 0, 3),
    "groundhog day": lambda y: dt.date(y, 2, 2),
    "valentine's day": lambda y: dt.date(y, 2, 14),
    "presidents' day": lambda y: nth_weekday(y, 2, 0, 3),
    "pi day": lambda y: dt.date(y, 3, 14),
    "st. patrick's day": lambda y: dt.date(y, 3, 17),
    "april fools' day": lambda y: dt.date(y, 4, 1),
    "easter": easter,
    "good friday": lambda y: easter(y) - dt.timedelta(days=2),
    "earth day": lambda y: dt.date(y, 4, 22),
    "cinco de mayo": lambda y: dt.date(y, 5, 5),
    "mother's day": lambda y: nth_weekday(y, 5, 6, 2),
    "memorial day": lambda y: nth_weekday(y, 5, 0, -1),
    "flag day": lambda y: dt.date(y, 6, 14),
    "father's day": lambda y: nth_weekday(y, 6, 6, 3),
    "juneteenth": lambda y: dt.date(y, 6, 19),
    "independence day": lambda y: dt.date(y, 7, 4),
    "labor day": lambda y: nth_weekday(y, 9, 0, 1),
    "grandparents day": lambda y: nth_weekday(y, 9, 0, 1) + dt.timedelta(days=6),
    "columbus day / indigenous peoples' day": lambda y: nth_weekday(y, 10, 0, 2),
    "halloween": lambda y: dt.date(y, 10, 31),
    "election day": lambda y: nth_weekday(y, 11, 0, 1) + dt.timedelta(days=1),
    "veterans day": lambda y: dt.date(y, 11, 11),
    "thanksgiving": lambda y: nth_weekday(y, 11, 3, 4),
    "black friday": lambda y: nth_weekday(y, 11, 3, 4) + dt.timedelta(days=1),
    "christmas eve": lambda y: dt.date(y, 12, 24),
    "christmas": lambda y: dt.date(y, 12, 25),
    "new year's eve": lambda y: dt.date(y, 12, 31),
}
HOLIDAY_ALIASES = {
    "new years": "new year's day", "new year": "new year's day", "new years day": "new year's day", "new year's": "new year's day",
    "mlk day": "martin luther king jr. day", "martin luther king day": "martin luther king jr. day", "mlk": "martin luther king jr. day",
    "valentines day": "valentine's day", "valentines": "valentine's day", "valentine's": "valentine's day",
    "presidents day": "presidents' day", "president's day": "presidents' day",
    "st patricks day": "st. patrick's day", "st. patricks day": "st. patrick's day", "saint patrick's day": "st. patrick's day",
    "st patrick's day": "st. patrick's day", "april fools day": "april fools' day", "april fools": "april fools' day",
    "easter sunday": "easter", "mothers day": "mother's day", "fathers day": "father's day",
    "fourth of july": "independence day", "4th of july": "independence day", "july 4th": "independence day", "july fourth": "independence day",
    "columbus day": "columbus day / indigenous peoples' day", "indigenous peoples day": "columbus day / indigenous peoples' day",
    "indigenous peoples' day": "columbus day / indigenous peoples' day", "veterans' day": "veterans day",
    "thanksgiving day": "thanksgiving", "christmas day": "christmas", "xmas": "christmas", "new years eve": "new year's eve",
    "grandparents' day": "grandparents day", "national grandparents day": "grandparents day",
}
MONTHS = {m.lower(): i for i, m in enumerate(["", "January", "February", "March", "April", "May", "June", "July", "August",
                                              "September", "October", "November", "December"]) if m}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})
MONTHS["sept"] = 9


def holiday_name(s):
    s = s.strip().lower().rstrip("?").strip()
    s = re.sub(r"^(the )", "", s)
    if s in HOLIDAYS:
        return s
    return HOLIDAY_ALIASES.get(s, "")


# ---------------------------------------------------------------- seasons ----
# Equinoxes and solstices from Jean Meeus, "Astronomical Algorithms" (ch. 27): accurate to about
# a minute for years 1000 to 3000. Worked out here; nothing is looked up.

_EQ_BASE = {
    "march": (2451623.80984, 365242.37404, 0.05169, -0.00411, -0.00057),
    "june": (2451716.56767, 365241.62603, 0.00325, 0.00888, -0.00030),
    "september": (2451810.21715, 365242.01767, -0.11575, 0.00337, 0.00078),
    "december": (2451900.05952, 365242.74049, -0.06223, -0.00823, 0.00032),
}
_EQ_TERMS = [(485, 324.96, 1934.136), (203, 337.23, 32964.467), (199, 342.08, 20.186), (182, 27.85, 445267.112),
             (156, 73.14, 45036.886), (136, 171.52, 22518.443), (77, 222.54, 65928.934), (74, 296.72, 3034.906),
             (70, 243.58, 9037.513), (58, 119.81, 33718.147), (52, 297.17, 150.678), (50, 21.02, 2281.226),
             (45, 247.54, 29929.562), (44, 325.15, 31555.956), (29, 60.93, 4443.417), (18, 155.12, 67555.328),
             (17, 288.79, 4562.452), (16, 198.04, 62894.029), (14, 199.76, 31436.921), (12, 95.39, 14577.848),
             (12, 287.11, 31931.756), (12, 320.81, 34777.259), (9, 227.73, 1222.114), (8, 15.45, 16859.074)]


def season_moment(event, year):
    """The equinox or solstice ("march", "june", "september", "december") of a year, as a UTC datetime."""
    a, b, c, d, e_ = _EQ_BASE[event]
    y = (year - 2000) / 1000
    jde0 = a + b * y + c * y ** 2 + d * y ** 3 + e_ * y ** 4
    t = (jde0 - 2451545.0) / 36525
    w = math.radians(35999.373 * t - 2.47)
    dl = 1 + 0.0334 * math.cos(w) + 0.0007 * math.cos(2 * w)
    s_ = sum(A * math.cos(math.radians(B + C * t)) for A, B, C in _EQ_TERMS)
    jde = jde0 + 0.00001 * s_ / dl
    delta_t = 69 + 0.3 * max(0, year - 2020)        # seconds between Terrestrial Time and UTC, roughly
    return dt.datetime(2000, 1, 1, 12, tzinfo=dt.timezone.utc) + dt.timedelta(days=jde - 2451545.0, seconds=-delta_t)


SEASON_WORDS = {   # name -> (event in the Northern Hemisphere, label, season it starts in the north)
    "spring": ("march", "spring", "spring"), "summer": ("june", "summer", "summer"), "fall": ("september", "fall", "fall"),
    "autumn": ("september", "autumn", "autumn"), "winter": ("december", "winter", "winter"),
}
EVENT_WORDS = {
    "spring equinox": "march", "vernal equinox": "march", "march equinox": "march",
    "summer solstice": "june", "june solstice": "june", "longest day": "june", "longest day of the year": "june",
    "fall equinox": "september", "autumn equinox": "september", "autumnal equinox": "september", "september equinox": "september",
    "winter solstice": "december", "december solstice": "december", "shortest day": "december", "shortest day of the year": "december",
}
EVENT_NAMES = {"march": "March equinox", "june": "June solstice", "september": "September equinox", "december": "December solstice"}
SOUTH = {"march": "fall", "june": "winter", "september": "spring", "december": "summer"}


def season_key(s, loose=False):
    """"first day of fall" / "winter solstice" (or just "fall" when loose, after "when is") -> (event, season name or "")."""
    s = re.sub(r"^(the |first day of |start of |beginning of |the start of |the first day of )+", "", s.strip().lower())
    s = re.sub(r"\s+(start|begin|starts|begins|officially start|officially begin)$", "", s)
    if s in EVENT_WORDS:
        return EVENT_WORDS[s], ""
    if s in SEASON_WORDS:
        return SEASON_WORDS[s][0], SEASON_WORDS[s][1]
    return None


def season_day(s, today, loose=False):
    """(date, label, utc moment, event, season) for the next such equinox/solstice, or None."""
    s = " ".join(s.lower().split()).rstrip("?").strip()
    year = None
    m = re.search(r"\s(\d{4})$", s)
    if m and 1000 <= int(m.group(1)) <= 3000:
        year, s = int(m.group(1)), s[:m.start()].strip()
    strict = re.match(r"(the )?(first day of|start of|beginning of)\b", s) or re.search(r"(solstice|equinox|longest day|shortest day)", s)
    if not strict and not loose:
        return None
    k = season_key(s)
    if not k:
        return None
    event, season = k
    y = year or today.year
    when = season_moment(event, y)
    if not year and when.date() < today:
        y += 1
        when = season_moment(event, y)
    label = f"first day of {season}" if season else EVENT_NAMES[event].lower()
    return when.date(), label, when, event, season


def parse_day(s, today):
    """A holiday, "march 3", "march 3 2027", "3/14", "2027-03-14", "my birthday" (no) -> (date, label) or None."""
    s = " ".join(s.lower().replace(",", " ").split()).rstrip("?").strip()
    s = re.sub(r"^(the )", "", s)
    year = None
    m = re.search(r"\s(\d{4})$", s)
    if m and 1900 <= int(m.group(1)) <= 2200:
        year = int(m.group(1))
        s = s[:m.start()].strip()
    sd = season_day(s + (f" {year}" if year else ""), today, loose=True)
    if sd:
        return sd[0], sd[1]
    h = holiday_name(s)
    if h:
        y = year or today.year
        d = HOLIDAYS[h](y)
        if not year and d < today:
            d = HOLIDAYS[h](y + 1)
        return d, h
    m = re.fullmatch(r"([a-z]+)\.? (\d{1,2})(?:st|nd|rd|th)?", s) or re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)? (?:of )?([a-z]+)", s)
    if m:
        a, b = m.groups()
        mon, day = (a, b) if a.isalpha() else (b, a)
        if mon in MONTHS:
            try:
                d = dt.date(year or today.year, MONTHS[mon], int(day))
            except ValueError:
                return None
            if not year and d < today:
                d = d.replace(year=d.year + 1)
            return d, d.strftime("%B %-d, %Y")
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", s) or None
    if m:
        try:
            d = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            return d, d.strftime("%B %-d, %Y")
        except ValueError:
            return None
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?", s)
    if m:
        y = int(m.group(3)) if m.group(3) else (year or today.year)
        y = y + 2000 if y < 100 else y
        try:
            d = dt.date(y, int(m.group(1)), int(m.group(2)))
        except ValueError:
            return None
        if not m.group(3) and not year and d < today:
            d = d.replace(year=d.year + 1)
        return d, d.strftime("%B %-d, %Y")
    return None


_UNTIL = re.compile(r"^(?:how many (days|weeks|sleeps) (?:until|till|til|to|before)|(days|weeks|sleeps) (?:until|till|til|to|left until|left till)|"
                    r"how long (?:until|till|til|is it until)|countdown to|time until) (.{2,40}?)\??$")
_SINCE = re.compile(r"^(?:how many (days|weeks) (?:since|ago was)|(days|weeks) since|how long (?:since|ago was|has it been since)) (.{2,40}?)\??$")
_WHEN = re.compile(r"^(?:when is|when's|what day is|what date is|what day does|date of|when does)(?: the)? (.{2,50}?)(?: this year| fall| land| fall on| start| begin)?\??$|"
                   r"^(.{2,40}?) (?:date|day)(?: (\d{4}))?$|^(.{2,40}?) (\d{4})$")


_SEASON_Q = re.compile(r"^(?:(?:when|what day|what date) (?:is|does|will|do|did|was)(?: the)?|when's(?: the)?|date of(?: the)?)\s+(.{3,50}?)"
                       r"(?:\s+(?:start|begin|starts|begins|started|began|officially start|officially begin|officially started|happen|happened|fall on|fell on))?"
                       r"(?:\s+(?:in\s+)?(\d{4}|this year|last year|next year))?\??$")


def date_query(q, today):
    """("until"|"since"|"when", date, label) or ("season", date, label, moment, event, season) or None."""
    s = " ".join((q or "").lower().split())
    m = _SEASON_Q.match(s)
    sd = None
    if m:
        yr = m.group(2) or ""
        yr = {"this year": str(today.year), "last year": str(today.year - 1), "next year": str(today.year + 1)}.get(yr, yr)
        past = re.match(r"(when|what day|what date) (did|was)\b", s)
        sd = season_day(m.group(1) + (" " + yr if yr else ""), today, loose=True)
        if sd and past and not yr and sd[0] > today:
            # "when did fall start?": the most recent one, not the next
            sd = season_day(m.group(1) + f" {sd[0].year - 1}", today, loose=True)
    else:
        sd = season_day(s, today)
    if sd:
        return ("season",) + sd
    m = _UNTIL.match(s)
    if m:
        got = parse_day(m.group(3), today)
        return ("until", got[0], got[1]) if got else None
    m = _SINCE.match(s)
    if m:
        got = parse_day(m.group(3), today)
        if got:
            d = got[0]
            if d > today:
                d = d.replace(year=d.year - 1) if not re.search(r"\d{4}", m.group(3)) else d
            return ("since", d, d.strftime("%B %-d, %Y") if "," in got[1] else got[1])
        return None
    m = _WHEN.match(s)
    if m:
        if m.group(1):
            txt = m.group(1)
        elif m.group(2) is not None:
            txt = m.group(2) + (" " + m.group(3) if m.group(3) else "")
        else:
            txt = m.group(4) + " " + m.group(5)
        # only holidays here, so "when is the next eclipse" still gets a normal search
        base = re.sub(r"\s\d{4}$", "", txt.strip())
        if not holiday_name(base):
            return None
        got = parse_day(txt, today)
        return ("when", got[0], got[1]) if got else None
    return None


def title_holiday(name):
    special = {"martin luther king jr. day": "Martin Luther King Jr. Day", "columbus day / indigenous peoples' day": "Columbus Day / Indigenous Peoples' Day",
               "new year's day": "New Year's Day", "new year's eve": "New Year's Eve", "st. patrick's day": "St. Patrick's Day",
               "april fools' day": "April Fools' Day", "presidents' day": "Presidents' Day"}
    return special.get(name, name[:1].upper() + name[1:] if name and name[0].isalpha() and "," not in name else name).replace("'S ", "'s ")


# -------------------------------------------------------- tracking numbers ----

def tracking(q):
    """(carrier, number, url) when the whole search is a shipping tracking number."""
    s = re.sub(r"[\s-]", "", (q or "").strip()).upper()
    s = re.sub(r"^(TRACK(ING)?(NUMBER|NO\.?|#)?|TRACKPACKAGE)", "", s)
    if re.fullmatch(r"1Z[0-9A-Z]{16}", s):
        return "UPS", s, f"https://www.ups.com/track?tracknum={s}"
    if re.fullmatch(r"(94|93|92|95|82)\d{18,20}", s) or re.fullmatch(r"[A-Z]{2}\d{9}US", s) or re.fullmatch(r"420\d{5}(91|92|93|94|95)\d{20,22}", s):
        return "USPS", s, f"https://tools.usps.com/go/TrackConfirmAction?tLabels={s}"
    if re.fullmatch(r"\d{12}|\d{15}|96\d{20}|\d{20}", s):
        return "FedEx", s, f"https://www.fedex.com/fedextrack/?trknbr={s}"
    return None


# ------------------------------------------------------------- little tools ----

_TIMER = re.compile(r"^(?:set (?:a |an )?)?(?:timer|countdown)(?: for)?(?: (\d+(?:\.\d+)?) ?(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h))?$|"
                    r"^(\d+(?:\.\d+)?) ?(seconds?|secs?|s|minutes?|mins?|m|hours?|hrs?|h) (?:timer|countdown)$")
_DICE = re.compile(r"^(?:roll (?:a |an |the )?(?:(\d{1,2}|one|two|three|four|five|six) )?(?:dice|die|d(\d{1,3}))|dice roll(?:er)?|roll dice|(\d{0,2})d(\d{1,3}))$")
_TIP = re.compile(r"^(?:tip calculator|calculate (?:a )?tip|tip)(?: (?:on|for) \$?(\d+(?:\.\d{1,2})?))?$|"
                  r"^(\d{1,2}(?:\.\d+)?)% tip (?:on|for) \$?(\d+(?:\.\d{1,2})?)$|^(?:how much (?:should i )?tip|tip) (?:on|for) (?:a )?\$?(\d+(?:\.\d{1,2})?)(?: bill)?$")
_COLOR = re.compile(r"^(?:#|hex )?([0-9a-f]{6}|[0-9a-f]{3})$|^rgb\(?\s*(\d{1,3})[ ,]+(\d{1,3})[ ,]+(\d{1,3})\s*\)?$|^(color picker|colour picker|pick a colou?r|hex colou?r picker)$")
WORDCOUNT_WORDS = {"word counter", "word count", "words counter", "word count tool", "count words", "word counter tool", "character counter",
                   "character count", "letter counter", "letter count", "count characters", "essay word counter", "online word counter",
                   "word and character counter", "character counter tool", "reading time calculator"}
PICKER_WORDS = {"random name picker", "name picker", "random picker", "pick a name", "pick a random name", "random student picker",
                "student picker", "random name selector", "name selector", "random group generator", "group generator", "group maker",
                "make groups", "random groups", "random team generator", "team generator", "team picker", "random list picker",
                "pick from a list", "random choice", "random chooser"}
WORLDCLOCK_WORDS = {"world clock", "world clocks", "world time", "world time zones", "time zones", "time zone converter", "timezone converter",
                    "time zone map", "time around the world", "times around the world", "international time", "clock", "clocks",
                    "time zone", "timezone", "timezones", "world time clock"}
DICT_WORDS = {"dictionary", "thesaurus", "online dictionary", "dictionary and thesaurus", "dictionary thesaurus", "english dictionary",
              "synonym finder", "synonyms", "find synonyms", "word finder", "define", "definitions", "definition", "look up a word",
              "online thesaurus", "kids dictionary", "dictionary for kids"}
_RANDNUM = re.compile(r"^(?:(?:generate |pick |give me |choose )?an? )?(?:random number|number generator|random number generator|rng|"
                      r"pick a number|pick a random number|choose a random number|random integer)"
                      r"(?: (?:between|from) (-?\d{1,12}) (?:and|to|-) (-?\d{1,12})| (-?\d{1,12}) ?(?:-|to) ?(-?\d{1,12}))?$")
WORD_NUM = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}


def tool_query(q):
    """("timer", seconds) / ("stopwatch",) / ("coin",) / ("wordcount",) / ("picker",) / ("worldclock",) / ("dictionary",) / ("randnum", lo, hi) / ("dice", n, sides) / ("tip", bill, pct) / ("color", hex) or None."""
    s = " ".join((q or "").lower().split()).rstrip("?").strip()
    if s in ("stopwatch", "stop watch", "start stopwatch", "online stopwatch"):
        return ("stopwatch",)
    if s in WORDCOUNT_WORDS:
        return ("wordcount",)
    if s in PICKER_WORDS:
        return ("picker",)
    if s in WORLDCLOCK_WORDS:
        return ("worldclock",)
    if s in DICT_WORDS:
        return ("dictionary",)
    m = _RANDNUM.match(s)
    if m:
        lo, hi = (int(m.group(1)), int(m.group(2))) if m.group(1) else (int(m.group(3)), int(m.group(4))) if m.group(3) else (1, 100)
        lo, hi = min(lo, hi), max(lo, hi)
        if hi - lo > 10 ** 12:
            return None
        return ("randnum", lo, hi)
    if s in ("flip a coin", "coin flip", "flip coin", "toss a coin", "coin toss", "heads or tails", "flip a coin heads or tails"):
        return ("coin",)
    m = _TIMER.match(s)
    if m:
        n, unit = (m.group(1), m.group(2)) if m.group(1) else (m.group(3), m.group(4))
        secs = 300
        if n:
            mult = 3600 if unit.startswith("h") else 60 if unit.startswith("m") else 1
            secs = int(float(n) * mult)
        return ("timer", max(1, min(secs, 24 * 3600)))
    m = _DICE.match(s)
    if m:
        count = m.group(1) or m.group(3) or "1"
        count = WORD_NUM.get(count, int(count) if count.isdigit() else 1)
        sides = int(m.group(2) or m.group(4) or 6)
        if not (1 <= count <= 12 and 2 <= sides <= 100):
            return None
        return ("dice", count, sides)
    m = _TIP.match(s)
    if m:
        bill = m.group(1) or m.group(3) or m.group(4)
        pct = float(m.group(2)) if m.group(2) else 18.0
        return ("tip", float(bill) if bill else None, pct)
    m = _COLOR.match(s)
    if m:
        if m.group(5):
            return ("color", "#7c5cff")
        if m.group(1):
            h = m.group(1)
            if len(h) == 3:
                h = "".join(c * 2 for c in h)
            if not s.startswith(("#", "hex")):
                return None      # "decade" or "123456" are words and numbers, not colours
            return ("color", "#" + h)
        r, g, b = (int(x) for x in m.group(2, 3, 4))
        if max(r, g, b) > 255:
            return None
        return ("color", f"#{r:02x}{g:02x}{b:02x}")
    return None


def randnum(lo, hi, rng=random.SystemRandom()):
    return rng.randint(lo, hi)


def roll(count, sides, rng=random.SystemRandom()):
    return [rng.randint(1, sides) for _ in range(count)]


def flip(rng=random.SystemRandom()):
    return rng.choice(("Heads", "Tails"))


def hex_to_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def rgb_to_hsl(r, g, b):
    r, g, b = r / 255, g / 255, b / 255
    mx, mn = max(r, g, b), min(r, g, b)
    l = (mx + mn) / 2
    if mx == mn:
        return 0, 0, round(l * 100)
    d = mx - mn
    s = d / (2 - mx - mn) if l > 0.5 else d / (mx + mn)
    if mx == r:
        h = (g - b) / d + (6 if g < b else 0)
    elif mx == g:
        h = (b - r) / d + 2
    else:
        h = (r - g) / d + 4
    return round(h * 60), round(s * 100), round(l * 100)


def fmt_secs(n):
    h, rem = divmod(int(n), 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


# --------------------------------------------------------- "open now" ----
# OpenStreetMap's opening_hours, for the common forms only: "24/7", "Mo-Fr 09:00-17:00; Sa 10:00-14:00",
# "Su off", times past midnight ("18:00-02:00"). Anything fancier (months, holidays, sunrise) is left
# unanswered rather than guessed.

_DAYS = ["mo", "tu", "we", "th", "fr", "sa", "su"]


def _day_set(spec):
    out = set()
    for part in spec.split(","):
        part = part.strip().lower()
        if not part:
            continue
        m = re.fullmatch(r"(mo|tu|we|th|fr|sa|su)(?:-(mo|tu|we|th|fr|sa|su))?", part)
        if not m:
            return None
        a = _DAYS.index(m.group(1))
        b = _DAYS.index(m.group(2)) if m.group(2) else a
        i = a
        while True:
            out.add(i)
            if i == b:
                break
            i = (i + 1) % 7
    return out


def _minutes(t):
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def parse_hours(text):
    """{weekday: [(start_min, end_min), ...]} (end may pass 24:00), or None if the form isn't understood."""
    s = (text or "").strip()
    if not s:
        return None
    if s.replace(" ", "") == "24/7":
        return {d: [(0, 1440)] for d in range(7)}
    week = {}
    for rule in s.split(";"):
        rule = rule.strip()
        if not rule:
            continue
        if re.match(r"^(PH|SH)\b", rule):
            continue                      # public/school holiday rules: skipped (we don't know the holidays)
        m = re.fullmatch(r"((?:(?:Mo|Tu|We|Th|Fr|Sa|Su)(?:-(?:Mo|Tu|We|Th|Fr|Sa|Su))?\s*,\s*)*(?:Mo|Tu|We|Th|Fr|Sa|Su)(?:-(?:Mo|Tu|We|Th|Fr|Sa|Su))?)?"
                         r"(?:\s*,\s*PH)?\s*(.*)", rule)
        if not m:
            return None
        days = _day_set(m.group(1)) if m.group(1) else set(range(7))
        if days is None:
            return None
        rest = m.group(2).strip()
        if rest.lower() in ("off", "closed"):
            spans = []
        elif rest == "24/7" or rest == "00:00-24:00":
            spans = [(0, 1440)]
        else:
            spans = []
            for t in rest.split(","):
                tm = re.fullmatch(r"\s*(\d{1,2}:\d\d)\s*-\s*(\d{1,2}:\d\d)\+?\s*", t)
                if not tm:
                    return None
                a, b = _minutes(tm.group(1)), _minutes(tm.group(2))
                if b <= a:
                    b += 1440             # past midnight
                spans.append((a, b))
        for d in days:
            week[d] = spans               # a later rule replaces an earlier one for its days
    return week if week else None


def _fmt_min(mins):
    mins %= 1440
    h, m = divmod(mins, 60)
    ap = "AM" if h < 12 else "PM"
    h = h % 12 or 12
    return f"{h}:{m:02d} {ap}" if m else f"{h} {ap}"


def open_now(text, now):
    """("open", "closes 9 PM") / ("closed", "opens 8 AM Mon") / None when the hours can't be read."""
    week = parse_hours(text)
    if week is None or not any(week.values()):
        return None
    wd, mins = now.weekday(), now.hour * 60 + now.minute
    # today's spans, plus last night's spans that run past midnight
    for a, b in week.get(wd, []):
        if a <= mins < b:
            return ("open", "open 24 hours" if (a, b) == (0, 1440) and all(week.get(d) == [(0, 1440)] for d in range(7)) else f"closes {_fmt_min(b)}")
    for a, b in week.get((wd - 1) % 7, []):
        if b > 1440 and mins < b - 1440:
            return ("open", f"closes {_fmt_min(b)}")
    for k in range(0, 8):
        d = (wd + k) % 7
        if k == 7:
            break
        for a, b in sorted(week.get(d, [])):        # days the hours don't mention are closed
            if k == 0 and a <= mins:
                continue
            when = "" if k == 0 else (" tomorrow" if k == 1 else " " + ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][d])
            return ("closed", f"opens {_fmt_min(a)}{when}")
    return ("closed", "")


# ------------------------------------------------------------ world clock ----
# Cities offered by the World clock tool (name, IANA zone). The first ten show unless someone picks their own.
WORLD_CITIES = [
    ("Los Angeles", "America/Los_Angeles"), ("Chicago", "America/Chicago"), ("New York", "America/New_York"),
    ("London", "Europe/London"), ("Paris", "Europe/Paris"), ("Dubai", "Asia/Dubai"), ("New Delhi", "Asia/Kolkata"),
    ("Beijing", "Asia/Shanghai"), ("Tokyo", "Asia/Tokyo"), ("Sydney", "Australia/Sydney"),
    ("Honolulu", "Pacific/Honolulu"), ("Anchorage", "America/Anchorage"), ("Seattle", "America/Los_Angeles"),
    ("Denver", "America/Denver"), ("Phoenix", "America/Phoenix"), ("Dallas", "America/Chicago"), ("Houston", "America/Chicago"),
    ("Atlanta", "America/New_York"), ("Miami", "America/New_York"), ("Boston", "America/New_York"), ("Washington, D.C.", "America/New_York"),
    ("Toronto", "America/Toronto"), ("Vancouver", "America/Vancouver"), ("Halifax", "America/Halifax"), ("Mexico City", "America/Mexico_City"),
    ("San Juan", "America/Puerto_Rico"), ("Havana", "America/Havana"), ("Bogotá", "America/Bogota"), ("Lima", "America/Lima"),
    ("Santiago", "America/Santiago"), ("Buenos Aires", "America/Argentina/Buenos_Aires"), ("São Paulo", "America/Sao_Paulo"),
    ("Reykjavík", "Atlantic/Reykjavik"), ("Dublin", "Europe/Dublin"), ("Lisbon", "Europe/Lisbon"), ("Madrid", "Europe/Madrid"),
    ("Rome", "Europe/Rome"), ("Berlin", "Europe/Berlin"), ("Amsterdam", "Europe/Amsterdam"), ("Stockholm", "Europe/Stockholm"),
    ("Riga", "Europe/Riga"), ("Prague", "Europe/Prague"), ("Warsaw", "Europe/Warsaw"), ("Athens", "Europe/Athens"),
    ("Kyiv", "Europe/Kyiv"), ("Istanbul", "Europe/Istanbul"), ("Moscow", "Europe/Moscow"), ("Cairo", "Africa/Cairo"),
    ("Lagos", "Africa/Lagos"), ("Nairobi", "Africa/Nairobi"), ("Johannesburg", "Africa/Johannesburg"), ("Jerusalem", "Asia/Jerusalem"),
    ("Riyadh", "Asia/Riyadh"), ("Tehran", "Asia/Tehran"), ("Karachi", "Asia/Karachi"), ("Mumbai", "Asia/Kolkata"),
    ("Dhaka", "Asia/Dhaka"), ("Bangkok", "Asia/Bangkok"), ("Hanoi", "Asia/Ho_Chi_Minh"), ("Jakarta", "Asia/Jakarta"),
    ("Singapore", "Asia/Singapore"), ("Manila", "Asia/Manila"), ("Hong Kong", "Asia/Hong_Kong"), ("Taipei", "Asia/Taipei"),
    ("Seoul", "Asia/Seoul"), ("Perth", "Australia/Perth"), ("Brisbane", "Australia/Brisbane"), ("Auckland", "Pacific/Auckland"),
]
WORLD_DEFAULT = 10


# ------------------------------------------------------------ word counter ----
def word_stats(text):
    """The same counts the word counter shows in the browser (used by tests; the page counts on the device)."""
    words = re.findall(r"[\w’'-]+", text or "", re.U)
    words = [w for w in words if re.search(r"\w", w)]
    chars = len(text or "")
    nospace = len(re.sub(r"\s", "", text or ""))
    sentences = len([s for s in re.split(r"[.!?]+(?:\s|$)", (text or "").strip()) if re.search(r"\w", s)])
    paras = len([p for p in re.split(r"\n\s*\n", (text or "").strip()) if p.strip()])
    return {"words": len(words), "chars": chars, "nospace": nospace, "sentences": sentences, "paragraphs": paras,
            "read_min": len(words) / 200, "speak_min": len(words) / 130}
