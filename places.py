"""Places near a location, from OpenStreetMap. No Google, no tracking.

- Nominatim (geocoding): at most 1 request a second for the whole server, a
  named User-Agent, and every answer cached for a week, as its usage policy asks.
  https://operations.osmfoundation.org/policies/nominatim/
- Overpass (places): one small query per search, cached for a day.
- Map tiles: fetched by our server (so visitors' addresses never reach OSM),
  cached for a week, with the attribution the tile policy requires.
  https://operations.osmfoundation.org/policies/tiles/

Nothing about a visitor's location is written to disk or logged.
"""
import concurrent.futures as cf
import json
import math
import os
import re
import sys
import threading
import time
import urllib.parse
import urllib.request

from bytecache import MB, ByteCache

NOMINATIM = os.environ.get("NOMINATIM_URL", "https://nominatim.openstreetmap.org/search")
# Public Overpass servers, tried in order: the main one is often busy, so mirrors back it up.
# The public Overpass server is often overloaded, and its mirrors put up browser
# checks that a server can't pass. So when it fails, Wysp searches for the places
# through Photon, then Nominatim, which are built on the same OpenStreetMap data.
OVERPASS = [u for u in os.environ.get("OVERPASS_URL", "https://overpass-api.de/api/interpreter").split(",") if u]
# Photon (by Komoot, built on OpenStreetMap data) answers when Nominatim doesn't.
PHOTON = os.environ.get("PHOTON_URL", "https://photon.komoot.io/api/")
TILES = os.environ.get("OSM_TILE_URL", "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
TIMEOUT = 6

# Search words -> (OpenStreetMap tag, label, fine for school addresses)
CATEGORIES = [
    (("library", "libraries"), 'amenity"="library', "Libraries", True),
    (("museum", "museums"), 'tourism"="museum', "Museums", True),
    (("park", "parks"), 'leisure"="park', "Parks", True),
    (("playground", "playgrounds"), 'leisure"="playground', "Playgrounds", True),
    (("zoo", "zoos"), 'tourism"="zoo', "Zoos", True),
    (("aquarium", "aquariums"), 'tourism"="aquarium', "Aquariums", True),
    (("science center", "planetarium"), 'amenity"="planetarium', "Planetariums", True),
    (("school", "schools"), 'amenity"="school', "Schools", True),
    (("swimming pool", "pool", "pools"), 'leisure"="swimming_pool', "Swimming pools", True),
    (("bookstore", "bookshop", "book store", "bookstores"), 'shop"="books', "Bookstores", True),
    (("post office", "post offices"), 'amenity"="post_office', "Post offices", True),
    (("hospital", "hospitals", "emergency room"), 'amenity"="hospital', "Hospitals", True),
    (("urgent care", "clinic", "clinics", "doctor", "doctors"), 'amenity"="clinic', "Clinics", True),
    (("pharmacy", "pharmacies", "drugstore"), 'amenity"="pharmacy', "Pharmacies", True),
    (("police", "police station"), 'amenity"="police', "Police stations", True),
    (("fire station",), 'amenity"="fire_station', "Fire stations", True),
    (("coffee", "cafe", "cafes", "coffee shop"), 'amenity"="cafe', "Cafés", True),
    (("restaurant", "restaurants", "food"), 'amenity"="restaurant', "Restaurants", False),
    (("pizza",), 'cuisine"="pizza', "Pizza", True),
    (("bakery", "bakeries"), 'shop"="bakery', "Bakeries", True),
    (("grocery", "groceries", "supermarket", "grocery store"), 'shop"="supermarket', "Grocery stores", True),
    (("gas station", "gas", "petrol"), 'amenity"="fuel', "Gas stations", False),
    (("ev charging", "charging station"), 'amenity"="charging_station', "EV charging", False),
    (("bank", "banks"), 'amenity"="bank', "Banks", False),
    (("atm", "atms"), 'amenity"="atm', "ATMs", False),
    (("hotel", "hotels"), 'tourism"="hotel', "Hotels", False),
    (("bus stop", "bus station"), 'highway"="bus_stop', "Bus stops", True),
    (("train station", "station"), 'railway"="station', "Train stations", True),
    (("hardware store",), 'shop"="hardware', "Hardware stores", False),
    (("vet", "veterinarian"), 'amenity"="veterinary', "Vets", True),
    (("dentist", "dentists"), 'amenity"="dentist', "Dentists", True),
    (("gym", "gyms", "fitness"), 'leisure"="fitness_centre', "Gyms", False),
    (("bar", "bars", "pub", "pubs"), 'amenity"="bar', "Bars", False),
]
NEAR_ME = re.compile(r"\b(near me|nearby|near here|close to me|close by|around me|around here|in my area)\b", re.I)
NEAR_PLACE = re.compile(r"\b(?:near|in|around|close to)\s+([a-z0-9 .,'\-]{2,60})$", re.I)


def local_intent(q, school=False):
    """(category, place text or "", wants "near me"), or None when the search isn't about places."""
    ql = " " + " ".join(q.lower().split()) + " "
    cat = None
    for words, tag, label, kid_ok in CATEGORIES:
        if any(f" {w} " in ql for w in words):
            if school and not kid_ok:
                return None
            cat = (tag, label)
            break
    if not cat:
        return None
    near_me = bool(NEAR_ME.search(q))
    place = ""
    if not near_me:
        m = NEAR_PLACE.search(q.strip())
        place = m.group(1).strip(" ,.") if m else ""
        if not place:          # "pizza 17057": a ZIP code next to a kind of place
            z = re.search(r"(?<![\w-])(\d{5})(?:-\d{4})?(?![\w-])", q)
            place = z.group(1) if z else ""
        if place.lower() in ("the area", "town", "the city"):
            place, near_me = "", True
    if not (near_me or place):
        return None
    return cat, place, near_me


# ------------------------------------------------------------ caching ----
_cache, _lock = ByteCache(15 * MB), threading.Lock()
_pool = cf.ThreadPoolExecutor(max_workers=6)


def _cached(key, ttl, fn):
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] > now:
            return hit[1]
    val = fn()
    with _lock:
        if len(_cache) > 5000:
            for k in [k for k, v in _cache.items() if v[0] <= now] or list(_cache)[:1000]:
                _cache.pop(k, None)
        _cache[key] = (now + ttl, val)
    return val


def _get(url, ua, data=None, accept="application/json", timeout=TIMEOUT):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": ua, "Accept": accept})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(3_000_000)


_nom_lock, _nom_last = threading.Lock(), [0.0]


US_STATES = {"AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
             "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia",
             "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
             "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts",
             "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana",
             "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico",
             "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
             "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
             "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
             "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming", "PR": "Puerto Rico"}


def _expand_state(text, country):
    """'Middletown, PA' -> 'Middletown, Pennsylvania'. OpenStreetMap doesn't always know the short forms."""
    m = re.fullmatch(r"(.+?)[,\s]+([A-Za-z]{2})\.?", text.strip())
    if m and m.group(2).upper() in US_STATES and country.lower() in ("", "us"):
        return f"{m.group(1).strip(' ,')}, {US_STATES[m.group(2).upper()]}", "us"
    return text, country


# US ZIP codes -> map points, from the Census Bureau's ZCTA gazetteer file
# (public domain). deploy/setup.sh downloads it to data/zcta.zip. Looked up
# here on the server, so a ZIP code never leaves it.
ZCTA_PATH = os.environ.get("ZCTA_PATH", os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "zcta.zip"))
_zips, _zip_lock = None, threading.Lock()


def _load_zips():
    global _zips
    with _zip_lock:
        if _zips is not None:
            return _zips
        table = {}
        try:
            import zipfile
            with zipfile.ZipFile(ZCTA_PATH) as z:
                name = next(n for n in z.namelist() if n.lower().endswith(".txt"))
                lines = z.read(name).decode("utf-8", "replace").splitlines()
            head = [h.strip().upper() for h in lines[0].split("\t")]
            gi, la, lo = head.index("GEOID"), head.index("INTPTLAT"), head.index("INTPTLONG")
            for line in lines[1:]:
                f = line.split("\t")
                try:
                    table[f[gi].strip()] = (float(f[la]), float(f[lo]))
                except (IndexError, ValueError):
                    continue
        except Exception as ex:
            _log(f"ZIP code table not loaded ({_err(ex)})")
        _zips = table
        return table


def zip_point(text, ua=None):
    """'17057' -> (lat, lon, 'ZIP 17057'), from the Census table, or OpenStreetMap if the table is missing."""
    m = re.fullmatch(r"(\d{5})(?:-\d{4})?", text.strip())
    if not m:
        return None
    z = m.group(1)
    hit = _load_zips().get(z)
    if hit:
        return hit[0], hit[1], f"ZIP {z}"
    if ua:
        def go():
            params = {"postalcode": z, "countrycodes": "us", "format": "jsonv2", "limit": 1}
            with _nom_lock:
                wait = 1.1 - (time.time() - _nom_last[0])
                if wait > 0:
                    time.sleep(wait)
                _nom_last[0] = time.time()
                data = json.loads(_get(NOMINATIM + "?" + urllib.parse.urlencode(params), ua))
            return (float(data[0]["lat"]), float(data[0]["lon"]), f"ZIP {z}") if data else None
        try:
            return _cached(("zip", z), 30 * 86400, go)
        except Exception as ex:
            _log(f"ZIP lookup failed ({_err(ex)})")
    return None


def geocode(text, ua, country="", near=None):
    """Place name or US ZIP code -> (lat, lon, display name), or None. One request a second at most.
    Tries the words as typed, then with a US state written out, then without the country limit."""
    text = " ".join(text.split())[:120]
    if not text:
        return None
    if re.fullmatch(r"\d{5}(?:-\d{4})?", text) and country.lower() in ("", "us"):
        return zip_point(text, ua)
    full, cc = _expand_state(text, country)
    tries = []
    for t, c in ((full, cc), (text, country), (full, "")):
        if (t, c) not in tries:
            tries.append((t, c))
    for t, c in tries:
        g = _geocode_one(t, ua, c, near)
        if g:
            return g
    return None


def _log(msg):
    print("places: " + msg, file=sys.stderr, flush=True)      # which service failed, never what was searched


def _err(ex):
    return f"{type(ex).__name__} {getattr(ex, 'code', '') or getattr(ex, 'reason', '')}".strip()


def _photon(text, ua, country=""):
    params = {"q": text, "limit": 3, "lang": "en"}
    feats = json.loads(_get(PHOTON + "?" + urllib.parse.urlencode(params), ua)).get("features", [])
    for f in feats:
        p = f.get("properties") or {}
        if country and str(p.get("countrycode", "")).lower() != country.lower():
            continue
        if p.get("type") in ("country", "state"):
            continue
        lon, lat = (f.get("geometry") or {}).get("coordinates", [None, None])[:2]
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)):
            name = ", ".join(x for x in (p.get("name"), p.get("state"), p.get("country")) if x)
            return float(lat), float(lon), name or text
    return None


def _geocode_one(text, ua, country="", near=None):
    near = (round(near[0], 1), round(near[1], 1)) if near else None

    def go():
        try:
            return _nominatim(text, ua, country, near)
        except Exception as ex:
            _log(f"Nominatim failed ({_err(ex)}), trying Photon")
            return _photon(text, ua, country)
    return _cached(("geo2", text.lower(), country, near), 7 * 86400, go)


# A town people name is the city, borough or village, not the township or
# county that shares its name ("Middletown, PA" is the borough, not
# Middletown Township in another county).
_TOWNISH = {"city", "town", "village", "borough", "hamlet", "suburb", "neighbourhood", "quarter", "locality"}
_AREAISH = {"township", "municipality", "county", "district", "administrative", "state_district", "region"}


def _pick_place(data, text, near=None):
    first = re.split(r"[,]", text)[0].strip().lower()
    best, best_s = None, None
    for i, d in enumerate(data):
        if int(d.get("place_rank") or 30) < 12:
            continue
        kind = str(d.get("addresstype") or d.get("type") or "").lower()
        name = str(d.get("name") or "").lower()
        s = -i * 0.5                               # keep the service's own order as a tiebreak
        try:
            s += float(d.get("importance") or 0) * 4   # "London" is the one in England, not the one in Ontario
        except ValueError:
            pass
        if kind in _TOWNISH:
            s += 4
        elif kind in _AREAISH or "township" in name or "county" in name:
            s -= 4
        if name == first:
            s += 2
        if near:
            try:
                s -= min(_dist_km(near, (float(d["lat"]), float(d["lon"]))) / 100, 5)
            except (KeyError, ValueError):
                pass
        if best_s is None or s > best_s:
            best, best_s = d, s
    return best


def _nominatim(text, ua, country="", near=None):
    with _nom_lock:
        wait = 1.1 - (time.time() - _nom_last[0])
        if wait > 0:
            time.sleep(wait)
        _nom_last[0] = time.time()
        params = {"q": text, "format": "jsonv2", "limit": 8, "accept-language": "en"}
        if country:
            params["countrycodes"] = country.lower()
        data = json.loads(_get(NOMINATIM + "?" + urllib.parse.urlencode(params), ua))
    d = _pick_place(data or [], text, near)       # a whole country or state is too big to list places in
    if not d:
        return None
    name = ", ".join(p.strip() for p in str(d.get("display_name", text)).split(",")[:3])
    return float(d["lat"]), float(d["lon"]), name


def _dist_km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def nearby(tag, lat, lon, ua, radius=4000, limit=8):
    """Named places with this tag around a point, closest first."""
    lat, lon = round(lat, 3), round(lon, 3)

    def overpass():
        q = f'[out:json][timeout:7];nwr["{tag}"]["name"](around:{radius},{lat},{lon});out center 40;'
        last = None
        for url in OVERPASS:
            try:
                return json.loads(_get(url, ua, urllib.parse.urlencode({"data": q}).encode(), timeout=7))
            except Exception as ex:
                last = ex
                _log(f"Overpass {urllib.parse.urlsplit(url).hostname} failed ({_err(ex)})")
        raise last or RuntimeError("no Overpass server")

    def go():
        # Ask Overpass (best details) and Photon/Nominatim (more dependable) at the same time.
        f_op = _pool.submit(overpass)
        f_fb = _pool.submit(_fallback_places, tag, lat, lon, ua, radius)
        try:
            data = f_op.result(timeout=7.5)
        except Exception:
            data = None
        if data is None:
            try:
                out = f_fb.result(timeout=8)
            except Exception:
                out = None
            if out is None:
                raise RuntimeError("no place service answered")
            out.sort(key=lambda p: p["km"])
            return out[:limit]
        out = []
        for el in data.get("elements", []):
            t = el.get("tags") or {}
            plat = el.get("lat") or (el.get("center") or {}).get("lat")
            plon = el.get("lon") or (el.get("center") or {}).get("lon")
            if not (t.get("name") and isinstance(plat, (int, float)) and isinstance(plon, (int, float))):
                continue
            street = " ".join(x for x in (t.get("addr:housenumber", ""), t.get("addr:street", "")) if x)
            addr = ", ".join(x for x in (street, t.get("addr:city", "")) if x)
            site = t.get("website") or t.get("contact:website") or ""
            out.append({"name": t["name"][:80], "lat": plat, "lon": plon, "addr": addr[:100],
                        "hours": t.get("opening_hours", "")[:255],
                        "site": site if site.startswith(("http://", "https://")) else "",
                        "osm": f"https://www.openstreetmap.org/{el.get('type', 'node')}/{el.get('id')}",
                        "km": _dist_km((lat, lon), (plat, plon))})
        out.sort(key=lambda p: p["km"])
        return out[:limit]
    return _cached(("near", tag, lat, lon, radius), 86400, go)


_PHOTON_KEYS = ("amenity", "shop", "tourism", "leisure", "railway", "highway")


def _word_for(tag):
    for words, t, label, kid_ok in CATEGORIES:
        if t == tag:
            return words[0]
    return tag.split('"="')[-1].replace("_", " ")


def _place(name, plat, plon, center, addr="", osm=""):
    return {"name": str(name)[:80], "lat": plat, "lon": plon, "addr": addr[:100], "hours": "", "site": "",
            "osm": osm or f"https://www.openstreetmap.org/?mlat={plat:.5f}&mlon={plon:.5f}#map=18/{plat:.5f}/{plon:.5f}",
            "km": _dist_km(center, (plat, plon))}


def _fallback_places(tag, lat, lon, ua, radius):
    """Places near a point from Photon, then Nominatim. None if both fail."""
    word, key_val = _word_for(tag), tag.split('"="')
    max_km = max(radius / 1000 * 2, 6)
    osm_types = {"N": "node", "W": "way", "R": "relation", "node": "node", "way": "way", "relation": "relation"}
    try:
        d = 0.08
        params = [("q", word), ("lat", lat), ("lon", lon), ("limit", 25), ("lang", "en"), ("location_bias_scale", 0.1),
                  ("bbox", f"{lon - d * 1.3:.4f},{lat - d:.4f},{lon + d * 1.3:.4f},{lat + d:.4f}")]
        if key_val[0] in _PHOTON_KEYS:
            params.append(("osm_tag", f"{key_val[0]}:{key_val[1]}"))
        feats = json.loads(_get(PHOTON + "?" + urllib.parse.urlencode(params), ua)).get("features", [])
        out = []
        for f in feats:
            p = f.get("properties") or {}
            plon, plat = ((f.get("geometry") or {}).get("coordinates") or [None, None])[:2]
            if not p.get("name") or not isinstance(plat, (int, float)) or not isinstance(plon, (int, float)):
                continue
            street = " ".join(x for x in (p.get("housenumber", ""), p.get("street", "")) if x)
            addr = ", ".join(x for x in (street, p.get("city", "")) if x)
            osm = f"https://www.openstreetmap.org/{osm_types.get(p.get('osm_type'), 'node')}/{p['osm_id']}" if p.get("osm_id") else ""
            pl = _place(p["name"], plat, plon, (lat, lon), addr, osm)
            if pl["km"] <= max_km:
                out.append(pl)
        if out:
            return out
    except Exception as ex:
        _log(f"Photon places failed ({_err(ex)}), trying Nominatim")
    try:
        d = 0.07
        with _nom_lock:
            wait = 1.1 - (time.time() - _nom_last[0])
            if wait > 0:
                time.sleep(wait)
            _nom_last[0] = time.time()
            params = {"q": word, "format": "jsonv2", "limit": 20, "bounded": 1, "addressdetails": 1,
                      "viewbox": f"{lon - d * 1.3},{lat + d},{lon + d * 1.3},{lat - d}", "accept-language": "en"}
            data = json.loads(_get(NOMINATIM + "?" + urllib.parse.urlencode(params), ua))
        out = []
        for r in data:
            a = r.get("address") or {}
            name = r.get("name") or (str(r.get("display_name", "")).split(",")[0])
            street = " ".join(x for x in (a.get("house_number", ""), a.get("road", "")) if x)
            addr = ", ".join(x for x in (street, a.get("city") or a.get("town") or a.get("village") or "") if x)
            osm = f"https://www.openstreetmap.org/{r.get('osm_type', 'node')}/{r.get('osm_id')}" if r.get("osm_id") else ""
            out.append(_place(name, float(r["lat"]), float(r["lon"]), (lat, lon), addr, osm))
        return out
    except Exception as ex:
        _log(f"Nominatim places failed ({_err(ex)})")
        return None


# --------------------------------------------------------------- map ----

def _px(lat, lon, z):
    n = 256 * 2 ** z
    lat = max(-85.0, min(85.0, lat))
    x = (lon + 180) / 360 * n
    y = (1 - math.log(math.tan(math.radians(lat)) + 1 / math.cos(math.radians(lat))) / math.pi) / 2 * n
    return x, y


def map_svg(center, places, w=640, h=260, me=True):
    """A small map: OSM tiles (through our server) with numbered pins, as inline SVG."""
    pts = [center] + [(p["lat"], p["lon"]) for p in places]
    z = 16
    while z > 3:
        xs, ys = zip(*(_px(a, b, z) for a, b in pts))
        if max(xs) - min(xs) < w - 60 and max(ys) - min(ys) < h - 60:
            break
        z -= 1
    xs, ys = zip(*(_px(a, b, z) for a, b in pts))
    cx, cy = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
    left, top = cx - w / 2, cy - h / 2
    n = 2 ** z
    tiles = []
    for tx in range(int(left // 256), int((left + w) // 256) + 1):
        for ty in range(int(top // 256), int((top + h) // 256) + 1):
            if 0 <= ty < n:
                tiles.append(f'<image href="/tile/{z}/{tx % n}/{ty}.png" x="{tx * 256 - left:.0f}" y="{ty * 256 - top:.0f}" width="256" height="256"/>')
    pins = []
    x0, y0 = _px(center[0], center[1], z)
    if me:
        pins.append(f'<circle class="map-me" cx="{x0 - left:.1f}" cy="{y0 - top:.1f}" r="7"/>')
    for i, p in enumerate(places, 1):
        x, y = _px(p["lat"], p["lon"], z)
        x, y = x - left, y - top
        pins.append(f'<g class="map-pin"><circle cx="{x:.1f}" cy="{y:.1f}" r="11"/><text x="{x:.1f}" y="{y + 4:.1f}">{i}</text></g>')
    return (f'<svg class="map" viewBox="0 0 {w} {h}" role="img" aria-label="Map of the places listed">'
            f'{"".join(tiles)}{"".join(pins)}</svg>')


_tile_cache, _tile_lock, _tile_bytes = {}, threading.Lock(), [0]
TILE_CACHE_MAX = 60 * 1024 * 1024


def get_tile(z, x, y, ua):
    """A map tile, cached for a week. Our server asks OSM, so visitors' addresses never reach it."""
    if not (0 <= z <= 17 and 0 <= x < 2 ** z and 0 <= y < 2 ** z):
        return None
    key, now = (z, x, y), time.time()
    with _tile_lock:
        hit = _tile_cache.get(key)
        if hit and hit[0] > now:
            return hit[1]
    data = _get(TILES.format(z=z, x=x, y=y), ua, accept="image/png")
    if not data.startswith(b"\x89PNG"):
        return None
    with _tile_lock:
        _tile_cache[key] = (now + 7 * 86400, data)
        _tile_bytes[0] += len(data)
        while _tile_bytes[0] > TILE_CACHE_MAX and _tile_cache:
            old = next(iter(_tile_cache))
            _tile_bytes[0] -= len(_tile_cache.pop(old)[1])
    return data


# ------------------------------------------------------ one business ----
# A search for one business's hours ("river road produce hours") gets a small card
# when OpenStreetMap knows the place: map pin, address, hours, phone, website and the social pages its
# mappers listed. Only shown when every word of the name is in the place's name, so a different business
# that shares a word never gets a card. Small farms are often missing from OSM; then there's simply no card.

_BIZ_KINDS = {"shop", "amenity", "craft", "tourism", "leisure", "office", "healthcare", "club", "man_made", "landuse", "building"}
_SOCIAL = (("Facebook", ("contact:facebook", "facebook"), "https://www.facebook.com/"),
           ("Instagram", ("contact:instagram", "instagram"), "https://www.instagram.com/"))


def _norm_words(s):
    return re.findall(r"[a-z0-9]+", (s or "").lower().replace("'", ""))


def _social_url(val, base):
    val = str(val or "").strip()
    if val.startswith(("https://", "http://")):
        host = (urllib.parse.urlsplit(val).hostname or "").lower()
        return val if host.endswith(urllib.parse.urlsplit(base).hostname.replace("www.", "")) else ""
    val = val.lstrip("@")
    return base + urllib.parse.quote(val) if re.fullmatch(r"[A-Za-z0-9._-]{2,80}", val) else ""


def business_place(name, words, ua, near=None):
    """The OpenStreetMap place for a business name, or None. near = (lat, lon) of the visitor's town, if known."""
    name = " ".join(name.split())[:80]
    if not name or not words:
        return None
    near_r = (round(near[0], 1), round(near[1], 1)) if near else None

    def go():
        with _nom_lock:
            wait = 1.1 - (time.time() - _nom_last[0])
            if wait > 0:
                time.sleep(wait)
            _nom_last[0] = time.time()
            params = {"q": name, "format": "jsonv2", "limit": 10, "extratags": 1, "addressdetails": 1, "accept-language": "en"}
            if near_r:     # prefer places around the visitor's town, without leaving out the rest
                params["viewbox"] = f"{near_r[1] - 1},{near_r[0] + 1},{near_r[1] + 1},{near_r[0] - 1}"
            data = json.loads(_get(NOMINATIM + "?" + urllib.parse.urlencode(params), ua))
        best, best_km = None, None
        for d in data or []:
            if str(d.get("category") or "") not in _BIZ_KINDS:
                continue
            have = set(_norm_words(d.get("name")))
            if not all(any(h == w or h.rstrip("s") == w.rstrip("s") for h in have) for w in words):
                continue
            try:
                lat, lon = float(d["lat"]), float(d["lon"])
            except (KeyError, ValueError):
                continue
            km = _dist_km(near_r, (lat, lon)) if near_r else 0
            if near_r and km > 150:
                continue          # same name, far away: not the one someone nearby means
            if best is None or km < best_km:
                best, best_km = (d, lat, lon), km
        if not best:
            return None
        d, lat, lon = best
        t = d.get("extratags") or {}
        a = d.get("address") or {}
        street = " ".join(x for x in (a.get("house_number", ""), a.get("road", "")) if x)
        town = a.get("city") or a.get("town") or a.get("village") or a.get("hamlet") or a.get("municipality") or ""
        addr = ", ".join(x for x in (street, town, a.get("state", "")) if x)
        site = t.get("website") or t.get("contact:website") or ""
        social = []
        for label, keys, base in _SOCIAL:
            u = next((_social_url(t.get(k), base) for k in keys if t.get(k)), "")
            if u:
                social.append((label, u))
        return {"name": str(d.get("name"))[:80], "lat": lat, "lon": lon, "addr": addr[:140],
                "hours": str(t.get("opening_hours") or "")[:255],
                "phone": str(t.get("phone") or t.get("contact:phone") or "")[:40],
                "site": site if site.startswith(("http://", "https://")) else "", "social": social,
                "osm": f"https://www.openstreetmap.org/{d.get('osm_type', 'node')}/{d.get('osm_id')}",
                "km": best_km}
    return _cached(("biz", name.lower(), near_r), 7 * 86400, go)
