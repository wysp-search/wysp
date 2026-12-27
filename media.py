"""
Images, videos, site icons and the Wikipedia panel for Wysp.

Privacy: every picture a visitor sees (thumbnails, site icons, the Wikipedia
photo) is fetched by our server and passed through /img or /icon, so the
visitor's browser only ever talks to askwysp.org. Proxy URLs are signed, so
the proxy can't be used to fetch anything we didn't put on the page.

Safety: images and videos always use each source's strictest setting, even
when a visitor has chosen moderate SafeSearch for web results.
"""

import hashlib
import hmac
import html
import ipaddress
import json
import os
import re
import socket
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import OrderedDict
from pathlib import Path

SECRET = (os.environ.get("IMG_SECRET") or os.urandom(32).hex()).encode()
TIMEOUT = 2.5
MAX_IMG = 3_000_000
strip = lambda s: html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


# --------------------------------------------------------------- signing ----

def sign(value):
    return hmac.new(SECRET, value.encode(), hashlib.sha256).hexdigest()[:20]


def img_url(url, w=0, fb=""):
    """A same-origin, signed address for a remote picture. fb ("book" or "news") asks for a
    plain placeholder instead of a broken picture if the remote one can't be loaded."""
    if not url or not url.startswith(("http://", "https://")):
        return ""
    return "/img?" + urllib.parse.urlencode({"u": url, "s": sign(url), **({"fb": fb} if fb else {})})


def placeholder_svg(kind, seed=""):
    """A quiet stand-in picture made here (never fetched), tinted by the item so rows don't look identical."""
    hue = int(hashlib.md5(seed.encode()).hexdigest()[:2], 16) * 360 // 256
    if kind == "book":
        body = (f'<rect width="64" height="92" rx="4" fill="hsl({hue},28%,42%)"/><rect x="6" width="3" height="92" fill="hsl({hue},28%,32%)"/>'
                f'<rect x="16" y="26" width="38" height="3" rx="1.5" fill="#fff" opacity=".75"/><rect x="16" y="34" width="28" height="3" rx="1.5" fill="#fff" opacity=".5"/>')
        w, h = 64, 92
    else:
        body = (f'<rect width="96" height="64" rx="6" fill="hsl({hue},30%,45%)"/><circle cx="72" cy="20" r="8" fill="#fff" opacity=".55"/>'
                f'<path d="M0 64 L30 30 L52 50 L66 38 L96 64Z" fill="#fff" opacity=".35"/>')
        w, h = 96, 64
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">{body}</svg>'.encode()


def icon_url(host):
    host = (host or "").lower()
    if not re.fullmatch(r"[a-z0-9.-]{3,253}", host) or "." not in host:
        return ""
    return "/icon?" + urllib.parse.urlencode({"d": host, "s": sign("icon:" + host)})


def check_sig(value, sig):
    return bool(sig) and hmac.compare_digest(sign(value), sig)


# ------------------------------------------------------- safe fetching ----

def _public_host(host):
    """Refuse to fetch from private, loopback or link-local addresses."""
    if os.environ.get("MEDIA_ALLOW_PRIVATE") == "1":   # tests only
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    return True


class _SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        host = urllib.parse.urlsplit(newurl).hostname or ""
        if not _public_host(host):
            raise urllib.error.HTTPError(newurl, 403, "redirect to private address", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_SafeRedirect)


def fetch_image(url, ua, limit=MAX_IMG, timeout=7):
    s = urllib.parse.urlsplit(url)
    if s.scheme not in ("http", "https") or not _public_host(s.hostname or ""):
        return None, None
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "image/avif,image/webp,image/*;q=0.8"})
    with _opener.open(req, timeout=timeout) as r:
        ctype = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if not ctype.startswith("image/") or ctype == "image/svg+xml":   # SVG can carry scripts; skip it
            return None, None
        data = r.read(limit + 1)
        if len(data) > limit:
            return None, None
        return data, ctype


class LRU:
    def __init__(self, max_bytes=40_000_000):
        self.d, self.size, self.max, self.lock = OrderedDict(), 0, max_bytes, threading.Lock()

    def get(self, k):
        with self.lock:
            v = self.d.get(k)
            if v and v[2] > time.time():
                self.d.move_to_end(k)
                return v
            return None

    def put(self, k, data, ctype, ttl=86400):
        with self.lock:
            if k in self.d:
                self.size -= len(self.d.pop(k)[0])
            self.d[k] = (data, ctype, time.time() + ttl)
            self.size += len(data)
            while self.size > self.max and self.d:
                _, (old, _, _) = self.d.popitem(last=False)
                self.size -= len(old)


image_cache = LRU()


def letter_icon(host):
    """A small letter tile for sites without a usable icon."""
    name = re.sub(r"^(www|m|en|simple)\.", "", host or "?")
    letter = html.escape((name[:1] or "?").upper())
    hue = int(hashlib.md5(name.encode()).hexdigest()[:2], 16) * 360 // 256
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="8" '
            f'fill="hsl({hue},38%,42%)"/><text x="16" y="21.5" font-family="system-ui,sans-serif" font-size="16" '
            f'font-weight="700" text-anchor="middle" fill="#fff">{letter}</text></svg>').encode()


def get_icon(host, ua):
    key = "icon:" + host
    hit = image_cache.get(key)
    if hit:
        return hit[0], hit[1]
    data, ctype = None, None
    for path in ("/favicon.ico", "/apple-touch-icon.png"):
        try:
            data, ctype = fetch_image(f"https://{host}{path}", ua, limit=200_000, timeout=2)
        except Exception:
            data = None
        if data:
            break
    if not data:
        data, ctype = letter_icon(host), "image/svg+xml"
    image_cache.put(key, data, ctype, ttl=7 * 86400)
    return data, ctype


# How each picture host has done lately, so a host whose pictures keep failing isn't shown
# as a grid of broken boxes. Counts only, per host, for the last hour; nothing about visitors.
_host_stats, _host_lock = {}, threading.Lock()


def _host_note(url, ok):
    host = host_of(url)
    now = time.time()
    with _host_lock:
        st = _host_stats.get(host)
        if not st or now - st[2] > 6 * 3600:
            st = [0, 0, now]
        st[0 if ok else 1] += 1
        _host_stats[host] = st


def host_unreliable(url):
    """True when this host's recent pictures keep failing to load (every try so far, or most of them)."""
    with _host_lock:
        st = _host_stats.get(host_of(url))
    if not st or time.time() - st[2] > 6 * 3600:
        return False
    good, bad = st[0], st[1]
    return (bad >= 2 and good == 0) or (bad >= 4 and bad > good * 2)


def host_known(url):
    with _host_lock:
        st = _host_stats.get(host_of(url))
    return bool(st) and time.time() - st[2] <= 6 * 3600 and st[0] + st[1] >= 2


def drop_dead_hosts(items, ua, first=24, check=18):
    """Before showing a grid, try two pictures from each host we haven't heard from lately (the fetch also
    warms the picture cache). A host whose tries both fail is left out of this grid and the ones after it.
    (For example, K-5 "frogs": 3 of the first 12 pictures from catalog.archives.gov and historicpittsburgh.org
    didn't load): the first 12 pictures are also fetched (all at once, so it costs one short wait, and the
    browser then gets them from Wysp's cache), and any that didn't load move to the end of the grid."""
    tries = []
    for it in items[:first]:
        u = it.get("thumb", "")
        h = host_of(u)
        if not u or host_known(u) or sum(1 for _, hh in tries if hh == h) >= 2:
            continue
        tries.append((u, h))
    lead = [it.get("thumb", "") for it in items[:check] if it.get("thumb")]
    urls = list(dict.fromkeys([u for u, _ in tries] + lead))
    bad = set()
    if urls:
        import concurrent.futures as cf
        def one(u):
            try:
                data, _ = get_image(u, ua, timeout=3)
                return bool(data)
            except Exception:
                return False
        ex = cf.ThreadPoolExecutor(min(12, len(urls)))
        futs = {ex.submit(one, u): u for u in urls}
        done, pending = cf.wait(futs, timeout=4)
        ex.shutdown(wait=False)
        bad = {futs[f] for f in pending} | {futs[f] for f in done if not f.result()}
    keep = [it for it in items if not host_unreliable(it.get("thumb", ""))]
    return [it for it in keep if it.get("thumb", "") not in bad] + [it for it in keep if it.get("thumb", "") in bad]


def get_image(url, ua, timeout=7):
    hit = image_cache.get(url)
    if hit:
        return hit[0], hit[1]
    try:
        data, ctype = fetch_image(url, ua, timeout=timeout)
    except Exception:
        _host_note(url, False)
        raise
    _host_note(url, bool(data))
    if data:
        image_cache.put(url, data, ctype)
    return data, ctype


# ------------------------------------------------------------- sources ----

def _json(url, ua, headers=None, timeout=None):
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "application/json", **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout or TIMEOUT) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def host_of(url):
    return (urllib.parse.urlsplit(url).hostname or "").lower()


def small_thumb(url, fallback=""):
    """A small version of a Flickr or Wikimedia Commons picture, straight from its home site.
    Full-size originals are too big to pass through quickly, and Openverse's own
    thumbnail service is often slow for these two."""
    m = re.match(r"(https://(?:live|farm\d+)\.staticflickr\.com/\d+/\d+_[0-9a-f]+)(?:_[a-z0-9]{1,2})?\.(jpg|jpeg|png)$", url or "")
    if m:
        return f"{m.group(1)}_n.jpg"          # 320 pixels
    m = re.match(r"https://upload\.wikimedia\.org/wikipedia/commons/([0-9a-f])/([0-9a-f]{2})/([^/]+\.(?:jpe?g|png))$", url or "", re.I)
    if m:
        a, ab, name = m.groups()
        return f"https://upload.wikimedia.org/wikipedia/commons/thumb/{a}/{ab}/{name}/330px-{name}"
    return fallback or url


def img_openverse(q, page, ua, safe="strict", size=""):
    base = os.environ.get("OPENVERSE_URL", "https://api.openverse.org/v1/images/")
    headers = {"Authorization": "Bearer " + os.environ["OPENVERSE_TOKEN"]} if os.environ.get("OPENVERSE_TOKEN") else {}
    params = {"q": q, "page": page, "page_size": 20, "mature": "true" if safe == "off" else "false"}
    if size in ("small", "medium", "large"):
        params["size"] = size
    data = rested("openverse", _json, base + "?" + urllib.parse.urlencode(params), ua, headers)
    out = []
    for r in data.get("results", []):
        if r.get("mature") and safe != "off":
            continue
        lic = f'CC {r.get("license", "").upper()} {r.get("license_version", "")}'.strip() if r.get("license") not in ("pdm", "cc0") else "Public domain"
        out.append({"title": strip(r.get("title")) or "Untitled", "page": r.get("foreign_landing_url") or r.get("url", ""),
                    "thumb": small_thumb(r.get("url", ""), r.get("thumbnail") or r.get("url", "")), "site": strip(r.get("source", "")).replace("_", " ").title(),
                    "credit": strip(r.get("creator", "")), "license": lic, "src": "openverse",
                    "tags": " ".join(strip(str(t.get("name") or "")) for t in (r.get("tags") or [])[:20] if isinstance(t, dict))})
    return out


def _nasa(q, page, media, ua, year_start=None):
    base = os.environ.get("NASA_URL", "https://images-api.nasa.gov/search")
    params = {"q": q, "media_type": media, "page": page, "page_size": 20}
    if year_start:
        params["year_start"] = year_start
    data = _json(base + "?" + urllib.parse.urlencode(params), ua)
    out = []
    for it in (data.get("collection") or {}).get("items", []):
        d = (it.get("data") or [{}])[0]
        links = it.get("links") or [{}]
        nid = d.get("nasa_id", "")
        if not nid:
            continue
        out.append({"title": strip(d.get("title")), "page": f"https://images.nasa.gov/details/{urllib.parse.quote(nid)}",
                    "thumb": links[0].get("href", ""), "site": "NASA", "credit": strip(d.get("center", "")),
                    "license": "NASA media", "desc": strip(d.get("description", ""))[:200],
                    "date": (d.get("date_created") or "")[:4], "src": "nasa"})
    return out


def img_nasa(q, page, ua):
    return _nasa(q, page, "image", ua)


def vid_nasa(q, page, ua):
    return _nasa(q, page, "video", ua)


# Brave's free plan answers one request a second; a second one in the same second gets
# "429 Too Many Requests". Every Brave call waits its turn here, and a 429 is tried once more.
_brave_lock = threading.Lock()
_brave_last = [0.0]


def brave_turn():
    with _brave_lock:
        wait = _brave_last[0] + 1.05 - time.time()
        if wait > 0:
            time.sleep(wait)
        _brave_last[0] = time.time()


def brave_call(fn):
    brave_turn()
    try:
        return fn()
    except urllib.error.HTTPError as ex:
        if ex.code != 429:
            raise
        time.sleep(1.1)
        brave_turn()
        return fn()


def _brave(kind, q, page, ua, key, safe="strict"):
    base = os.environ.get("BRAVE_MEDIA_URL", "https://api.search.brave.com/res/v1/")
    # Brave's image search has only strict and off; its video search also has moderate.
    level = safe if safe in ("strict", "moderate", "off") else "strict"
    if kind == "images" and level == "moderate":
        level = "strict"
    params = {"q": q, "count": 20, "safesearch": level}
    if kind == "videos":
        params["offset"] = page - 1
    data = brave_call(lambda: _json(f"{base}{kind}/search?" + urllib.parse.urlencode(params), ua, {"X-Subscription-Token": key}))
    out = []
    for r in data.get("results", []):
        thumb = (r.get("thumbnail") or {}).get("src", "")
        page_url = r.get("url", "")
        item = {"title": strip(r.get("title")), "page": page_url, "thumb": thumb,
                "site": (r.get("meta_url") or {}).get("hostname") or r.get("source") or host_of(page_url), "src": "brave"}
        if kind == "videos":
            v = r.get("video") or {}
            creator = strip(v.get("creator") or (v.get("author") or {}).get("name") or "")
            item.update(desc=strip(r.get("description", ""))[:200], duration=v.get("duration", ""), date=strip(r.get("age", "")),
                        channel=creator, trusted=video_trusted(page_url, creator))
            if is_youtube(page_url):
                item["site"] = creator or "YouTube"   # the label says "opens on YouTube"
        out.append(item)
    return out


def img_brave(q, page, ua, key, safe="strict"):
    return _brave("images", q, page, ua, key, safe) if page == 1 else []   # Brave's image search has no pages


def vid_brave(q, page, ua, key, safe="strict"):
    return _brave("videos", q, page, ua, key, safe)


def interleave(lists):
    """Take turns from each source so one source can't fill the page."""
    out, seen = [], set()
    for i in range(max((len(l) for l in lists), default=0)):
        for l in lists:
            if i < len(l):
                k = l[i]["page"]
                if k and k not in seen:
                    seen.add(k)
                    out.append(l[i])
    return out


def wiki_summary(title, lang, ua):
    base = os.environ.get("WIKI_SUMMARY_URL", f"https://{lang}.wikipedia.org/api/rest_v1/page/summary/")
    d = _json(base + urllib.parse.quote(title.replace(" ", "_")), ua)
    if d.get("type") == "disambiguation" or not d.get("extract"):
        return None
    return {"title": d.get("title", title), "extract": d.get("extract", "")[:600],
            "thumb": (d.get("thumbnail") or {}).get("source", ""),
            "url": ((d.get("content_urls") or {}).get("desktop") or {}).get("page", f"https://{lang}.wikipedia.org/wiki/{urllib.parse.quote(title)}"),
            "desc": d.get("description", "")}


# ------------------------------------------------------ more sources ----

TRUSTED_CHANNELS = {c.lower() for c in [
    "Khan Academy", "Crash Course", "CrashCourse", "TED-Ed", "NASA", "NASA Jet Propulsion Laboratory", "PBS Eons",
    "PBS Space Time", "PBS NewsHour", "SciShow", "SciShow Kids", "National Geographic", "Nat Geo Kids", "Smithsonian Channel",
    "Smithsonian", "Kurzgesagt – In a Nutshell", "Veritasium", "Mark Rober", "MinutePhysics", "Numberphile",
    "3Blue1Brown", "Mometrix Academy", "Amoeba Sisters", "Bozeman Science", "The Organic Chemistry Tutor",
    "Free School", "Peekaboo Kidz", "Homeschool Pop", "Learn Bright", "Library of Congress", "Smarter Every Day",
    "Physics Girl", "It's Okay To Be Smart", "Scishow Psych", "Mathologer", "Professor Dave Explains", "BBC Earth",
    "BBC Teach", "Simple History", "Extra History", "Ted-Ed", "Scratch Garden", "Jack Hartmann Kids Music Channel",
    "Numberblocks", "Alphablocks", "Sesame Street", "Art for Kids Hub", "Cosmic Kids Yoga", "GoNoodle"]}


# Learning sites whose own videos are safe for grades K-5. YouTube videos count
# only when they come from a channel in TRUSTED_CHANNELS.
TRUSTED_VIDEO_SITES = {
    "nasa.gov", "pbskids.org", "pbslearningmedia.org", "pbs.org", "khanacademy.org", "ted.com", "ed.ted.com",
    "si.edu", "nationalgeographic.com", "natgeokids.com", "loc.gov", "noaa.gov", "usgs.gov", "nps.gov",
    "nih.gov", "kidshealth.org", "bbc.co.uk", "sciencekids.co.nz", "mysteryscience.com", "brainpop.com",
    "scratch.mit.edu", "code.org", "nsf.gov", "archives.gov"}


def is_youtube(url):
    h = host_of(url)
    return h == "youtu.be" or h == "youtube.com" or h.endswith(".youtube.com")


def video_trusted(url, channel=""):
    """True for a known learning channel on YouTube, or a video hosted on a learning site."""
    if is_youtube(url):
        return (channel or "").strip().lower() in TRUSTED_CHANNELS
    h = host_of(url)
    return any(h == d or h.endswith("." + d) for d in TRUSTED_VIDEO_SITES)


def _iso_duration(s):
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", s or "")
    if not m:
        return ""
    d, h, mi, se = (int(x or 0) for x in m.groups())
    h += d * 24
    return f"{h}:{mi:02d}:{se:02d}" if h else f"{mi}:{se:02d}"


def vid_youtube(q, page, ua, key, safe="strict"):
    """YouTube Data API v3: search.list (100 quota units) + videos.list for lengths (1 unit)."""
    if page > 1:
        return []          # each page costs another 100 units; we only use page one
    base = os.environ.get("YOUTUBE_URL", "https://www.googleapis.com/youtube/v3/")
    params = {"part": "snippet", "q": q, "type": "video", "maxResults": 20, "safeSearch": {"moderate": "moderate", "off": "none"}.get(safe, "strict"),
              "relevanceLanguage": "en", "key": key}
    data = _json(base + "search?" + urllib.parse.urlencode(params), ua)
    items = [it for it in data.get("items", []) if (it.get("id") or {}).get("videoId")]
    durations = {}
    if items:
        try:
            ids = ",".join(it["id"]["videoId"] for it in items)
            dd = _json(base + "videos?" + urllib.parse.urlencode({"part": "contentDetails", "id": ids, "key": key}), ua)
            durations = {v["id"]: _iso_duration((v.get("contentDetails") or {}).get("duration")) for v in dd.get("items", [])}
        except Exception:
            pass
    out = []
    for it in items:
        sn, vid = it.get("snippet") or {}, it["id"]["videoId"]
        thumbs = sn.get("thumbnails") or {}
        thumb = (thumbs.get("medium") or thumbs.get("high") or thumbs.get("default") or {}).get("url", "")
        channel = strip(sn.get("channelTitle", ""))
        out.append({"title": strip(sn.get("title")), "page": f"https://www.youtube.com/watch?v={vid}", "thumb": thumb,
                    "site": f"YouTube · {channel}" if channel else "YouTube", "desc": strip(sn.get("description", ""))[:200],
                    "date": (sn.get("publishedAt") or "")[:4], "duration": durations.get(vid, ""), "src": "youtube",
                    "trusted": channel.lower() in TRUSTED_CHANNELS})
    # Learning channels first, keeping YouTube's order otherwise.
    return sorted(out, key=lambda r: not r["trusted"])


def vid_peertube(q, page, ua, safe="strict"):
    """SepiaSearch indexes public PeerTube servers (open-source, ad-free video)."""
    base = os.environ.get("SEPIA_URL", "https://sepiasearch.org/api/v1/search/videos")
    data = _json(base + "?" + urllib.parse.urlencode({"search": q, "start": (page - 1) * 20, "count": 20, "nsfw": "both" if safe == "off" else "false",
                                                       "languageOneOf": "en"}), ua)
    out = []
    for v in data.get("data", []):
        if v.get("nsfw") and safe != "off":
            continue
        secs = int(v.get("duration") or 0)
        acct = v.get("channel") or v.get("account") or {}
        out.append({"title": strip(v.get("name")), "page": v.get("url", ""), "thumb": v.get("thumbnailUrl") or v.get("thumbnailPath", ""),
                    "site": f"PeerTube · {strip(acct.get('displayName', ''))}".rstrip(" ·"), "desc": strip(v.get("description", ""))[:200],
                    "duration": f"{secs // 60}:{secs % 60:02d}" if secs else "", "date": (v.get("publishedAt") or "")[:4], "src": "peertube"})
    return out


# ----------------------------------------------------- Library of Congress ----
# loc.gov allows 20 API requests a minute and blocks an address for an hour if
# that's exceeded. It's also often slow, and under load it answers 429 or a
# CAPTCHA page. So: at most 12 calls a minute from this server, an 8-second
# timeout, and a 65-minute pause after any refusal.
_loc_lock = threading.Lock()
_loc_calls, _loc_pause = [], [0.0]


class LocUnavailable(Exception):
    """Wysp is letting the Library of Congress rest; this is not a new error from it."""
    resting = True


# Science Museum Group answered 403/429 to all 385 calls, Openverse and GDELT timed
# out on most calls (both were also slow or down from an ordinary browser). Calling a source that has just
# refused or stalled again and again only adds to its load and ties up Wysp's threads, so after a refusal, or a
# few failures in a row, it rests (longer each time it's refused again), the same way Marginalia and LoC do.
class SourceResting(Exception):
    resting = True


_rest = {}          # source -> [until, misses in a row, refusals in a row]
_rest_lock = threading.Lock()


def rest_check(name):
    with _rest_lock:
        until = (_rest.get(name) or [0])[0]
    if time.time() < until:
        raise SourceResting(f"resting until {time.strftime('%H:%M UTC', time.gmtime(until))} after it refused or stalled")


def rest_ok(name):
    with _rest_lock:
        _rest.pop(name, None)


def rest_fail(name, ex, misses=3, slow_rest=600, refuse_rest=3600, max_rest=86400):
    """Count a failure. A 403 or 429 rests the source at once (1 h, doubling to a day); timeouts and server errors
    rest it for slow_rest seconds after `misses` in a row."""
    code = getattr(ex, "code", None)
    with _rest_lock:
        st = _rest.setdefault(name, [0.0, 0, 0])
        if code in (403, 429):
            st[2] += 1
            st[0] = time.time() + min(max_rest, refuse_rest * 2 ** (st[2] - 1))
        else:
            st[1] += 1
            if st[1] >= misses:
                st[0], st[1] = time.time() + slow_rest, 0


def rested(name, fn, *a, **kw):
    """Call fn for a source that rests after refusals or repeated failures."""
    rest_check(name)
    try:
        out = fn(*a, **kw)
    except Exception as ex:
        rest_fail(name, ex)
        raise
    rest_ok(name)
    return out


_loc_strikes = [0]      # refusals in a row: rests of 65 min, 2 h, 4 h, then once a day
_loc_why = [""]
_loc_since = [0.0]      # when the current run of refusals began
LOC_STATE = Path(__file__).resolve().parent / "data" / "loc_rest.json"


def _loc_minutes(strikes):
    """Minutes to rest after this many refusals in a row. From the 4th on, loc.gov has clearly blocked this
    server's address, so Wysp tries just once a day instead of every few hours."""
    return 65 * 2 ** (strikes - 1) if strikes <= 3 else 24 * 60


def _loc_until_text(ts):
    try:
        from zoneinfo import ZoneInfo
        import datetime as _dt
        return _dt.datetime.fromtimestamp(ts, ZoneInfo("America/New_York")).strftime("%b %-d, %-I:%M %p Eastern")
    except Exception:
        return time.strftime("%b %d, %H:%M UTC", time.gmtime(ts))


def _loc_save():
    try:
        LOC_STATE.parent.mkdir(parents=True, exist_ok=True)
        LOC_STATE.write_text(json.dumps({"strikes": _loc_strikes[0], "pause": _loc_pause[0], "since": _loc_since[0], "why": _loc_why[0]}))
    except OSError:
        pass


def _loc_load():
    """A restart (each update) used to forget the refusals, so a blocked server went back to trying every hour."""
    try:
        st = json.loads(LOC_STATE.read_text())
        _loc_strikes[0], _loc_pause[0] = int(st.get("strikes", 0)), float(st.get("pause", 0))
        _loc_since[0], _loc_why[0] = float(st.get("since", 0)), str(st.get("why", ""))
    except (OSError, ValueError, TypeError):
        pass


_loc_load()


def _loc_rest(why):
    with _loc_lock:
        if not _loc_strikes[0]:
            _loc_since[0] = time.time()
        _loc_strikes[0] += 1
        minutes = _loc_minutes(_loc_strikes[0])
        _loc_pause[0] = time.time() + minutes * 60
        until = _loc_until_text(_loc_pause[0])
        if _loc_strikes[0] > 3 and "403" in why:
            _loc_why[0] = (f"blocked (HTTP 403): loc.gov has refused this server {_loc_strikes[0]} times in a row since "
                           f"{_loc_until_text(_loc_since[0])}, so Wysp now tries once a day. Next try {until}")
        else:
            _loc_why[0] = f"resting until {until} after {why} (refusal {_loc_strikes[0]} in a row)"
        _loc_save()
    print(f"loc: {why}, pausing Library of Congress for {minutes} minutes (refusal {_loc_strikes[0]} in a row)", file=sys.stderr, flush=True)


def loc_status():
    """For the admin page: whether the Library of Congress is resting and why."""
    return _loc_why[0] if time.time() < _loc_pause[0] else ""


def loc_json(url, ua):
    now = time.time()
    with _loc_lock:
        if now < _loc_pause[0]:
            raise LocUnavailable(_loc_why[0] or "resting")
        _loc_calls[:] = [t for t in _loc_calls if now - t < 60]
        if len(_loc_calls) >= 10:        # loc.gov allows 20 a minute, and fewer when it's busy
            raise LocUnavailable("skipped: already 10 calls this minute (loc.gov allows 20)")
        _loc_calls.append(now)
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            body = r.read(5_000_000).decode("utf-8", "replace")
            ctype = r.headers.get("Content-Type", "")
    except urllib.error.HTTPError as ex:
        if ex.code in (403, 429, 503):
            _loc_rest(f"HTTP {ex.code}")
        raise
    except Exception as ex:
        print(f"loc: {type(ex).__name__}", file=sys.stderr, flush=True)
        raise
    if "json" not in ctype and not body.lstrip().startswith("{"):
        # Usually a CAPTCHA or "access denied" page; its title says which.
        t = re.search(r"(?is)<title[^>]*>(.*?)</title>", body)
        title = " ".join(html.unescape(t.group(1)).split())[:60] if t else ""
        _loc_rest(f'a web page instead of data ("{title}")' if title else "a web page instead of data")
        err = RuntimeError(f"answered with a web page, not data" + (f': "{title}"' if title else ""))
        raise err
    with _loc_lock:
        if _loc_strikes[0]:
            _loc_strikes[0], _loc_why[0] = 0, ""
            _loc_save()
    return json.loads(body)


def img_loc(q, page, ua):
    base = os.environ.get("LOC_PHOTOS_URL", "https://www.loc.gov/photos/")
    data = loc_json(base + "?" + urllib.parse.urlencode({"q": q, "fo": "json", "c": 20, "sp": page, "at": "results"}), ua)
    out = []
    for r in data.get("results", []):
        imgs = [u for u in (r.get("image_url") or []) if isinstance(u, str)]
        if not imgs:
            continue
        thumb = imgs[min(1, len(imgs) - 1)].split("#")[0]
        out.append({"title": strip(r.get("title")) or "Untitled", "page": r.get("url") or r.get("id", ""),
                    "thumb": ("https:" + thumb) if thumb.startswith("//") else thumb, "site": "Library of Congress",
                    "license": "See rights", "src": "loc"})
    return out


_met_pause = [0.0]


def met_backoff(seconds=900):
    """The Met's API is often slow or turns busy servers away; after a miss, leave it alone for a while."""
    _met_pause[0] = time.time() + seconds


def img_met(q, page, ua):
    """The Met's open-access collection. Art can include nudity, so it's off on school addresses."""
    if time.time() < _met_pause[0]:
        return []
    base = os.environ.get("MET_URL", "https://collectionapi.metmuseum.org/public/collection/v1/")
    # /v1/search was retired on 2026-10-01 (HTTP 410); /v1.1/search pages with offset and limit.
    # Objects are still read from /v1/objects.
    base11 = os.environ.get("MET_SEARCH_URL", base.replace("/v1/", "/v1.1/"))
    data = _json(base11 + "search?" + urllib.parse.urlencode({"q": q, "hasImages": "true", "limit": 8, "offset": (page - 1) * 8}), ua)
    ids = (data.get("objectIDs") or [])[:8]
    out, deadline = [], time.time() + 1.8
    for oid in ids:
        if time.time() > deadline:
            break
        try:
            o = _json(f"{base}objects/{oid}", ua)
        except Exception:
            continue
        if o.get("primaryImageSmall") and o.get("isPublicDomain"):
            out.append({"title": strip(o.get("title")) or "Untitled", "page": o.get("objectURL", ""), "thumb": o["primaryImageSmall"],
                        "site": "The Met", "credit": strip(o.get("artistDisplayName", "")), "license": "Public domain", "src": "met"})
    return out


def img_pixabay(q, page, ua, key, safe="strict"):
    """Pixabay, millions of free photos (Pixabay Content License). Its API asks that answers be
    kept for 24 hours (done by the caller) and that people see where pictures come from ("Pixabay" on each tile).
    Pictures are shown through our own /img address, for search results only, never stored for good."""
    base = os.environ.get("PIXABAY_URL", "https://pixabay.com/api/")
    data = _json(base + "?" + urllib.parse.urlencode({"key": key, "q": q[:100], "image_type": "photo", "per_page": 20, "page": page,
                                                      "safesearch": "false" if safe == "off" else "true", "lang": "en"}), ua)
    out = []
    for h in data.get("hits") or []:
        tags = strip(h.get("tags") or "")
        thumb, link = str(h.get("webformatURL") or h.get("previewURL") or ""), str(h.get("pageURL") or "")
        if not thumb.startswith("https://") or not link.startswith("https://pixabay.com/") or not _title_ok(tags, safe):
            continue
        title = tags[:1].upper() + tags[1:] if tags else "Photo"
        out.append({"title": title[:160], "page": link, "thumb": thumb, "site": "Pixabay", "credit": strip(h.get("user") or "")[:60],
                    "license": "Pixabay License", "tags": tags, "src": "pixabay"})
    return out


def img_pexels(q, page, ua, key, safe="strict"):
    """Pexels, free stock photos (Pexels License). Its terms ask for a clear link to Pexels wherever its
    photos show (the Images page credit line) and the photographer's name when possible (on each tile)."""
    base = os.environ.get("PEXELS_URL", "https://api.pexels.com/v1/search")
    data = _json(base + "?" + urllib.parse.urlencode({"query": q[:100], "per_page": 20, "page": page, "locale": "en-US"}), ua,
                 {"Authorization": key})
    out = []
    for p in data.get("photos") or []:
        alt = strip(p.get("alt") or "")
        src = p.get("src") or {}
        thumb, link = str(src.get("medium") or src.get("small") or ""), str(p.get("url") or "")
        if not thumb.startswith("https://") or not link.startswith("https://www.pexels.com/") or not _title_ok(alt, safe):
            continue
        who = strip(p.get("photographer") or "")[:60]
        out.append({"title": (alt or (f"Photo by {who}" if who else "Photo"))[:160], "page": link, "thumb": thumb,
                    "site": "Pexels" + (f" · {who}" if who else ""), "credit": who, "license": "Pexels License", "desc": alt, "src": "pexels"})
    return out


def img_smithsonian(q, page, ua, key, safe="strict"):
    base = os.environ.get("SMITHSONIAN_URL", "https://api.si.edu/openaccess/api/v1.0/search")
    data = _json(base + "?" + urllib.parse.urlencode({"q": f'{q} AND online_media_type:"Images"', "rows": 20,
                                                       "start": (page - 1) * 20, "api_key": key}), ua)
    out = []
    for r in ((data.get("response") or {}).get("rows") or []):
        dn = ((r.get("content") or {}).get("descriptiveNonRepeating") or {})
        med = ((dn.get("online_media") or {}).get("media") or [{}])[0]
        thumb = med.get("thumbnail", "")
        if not thumb:
            continue
        out.append({"title": strip(r.get("title")) or "Untitled", "page": dn.get("record_link") or dn.get("guid", ""),
                    "thumb": thumb, "site": "Smithsonian", "license": "CC0" if (med.get("usage") or {}).get("access") == "CC0" else "See rights",
                    "src": "smithsonian"})
    return out


def img_artic(q, page, ua):
    """Art Institute of Chicago, public-domain works only. No key. Art can include nudity, so it's off on school addresses."""
    base = os.environ.get("ARTIC_URL", "https://api.artic.edu/api/v1/artworks/search")
    params = {"q": q, "page": page, "limit": 20, "fields": "id,title,image_id,artist_title,date_display,is_public_domain",
              "query[term][is_public_domain]": "true"}
    data = _json(base + "?" + urllib.parse.urlencode(params), ua, {"AIC-User-Agent": "Wysp search (askwysp.org)"})
    iiif = ((data.get("config") or {}).get("iiif_url") or "https://www.artic.edu/iiif/2").rstrip("/")
    out = []
    for r in data.get("data") or []:
        if not r.get("image_id") or not r.get("is_public_domain") or not re.fullmatch(r"[0-9a-f-]{8,64}", str(r["image_id"])):
            continue
        out.append({"title": strip(r.get("title")) or "Untitled", "page": f"https://www.artic.edu/artworks/{int(r['id'])}",
                    "thumb": f"{iiif}/{r['image_id']}/full/843,/0/default.jpg", "site": "Art Institute of Chicago",
                    "credit": strip(r.get("artist_title") or ""), "license": "Public domain", "src": "artic"})
    return out


def img_dpla(q, page, ua, key, safe="strict"):
    """Digital Public Library of America: pictures from US libraries, archives and museums. Needs a free key."""
    base = os.environ.get("DPLA_URL", "https://api.dp.la/v2/items")
    params = {"q": q, "page": page, "page_size": 20, "sourceResource.type": "image", "api_key": key}
    data = _json(base + "?" + urllib.parse.urlencode(params), ua)
    out = []
    for d in data.get("docs") or []:
        sr = d.get("sourceResource") or {}
        title = sr.get("title")
        title = title[0] if isinstance(title, list) and title else title
        thumb = d.get("object") or ""
        thumb = thumb[0] if isinstance(thumb, list) and thumb else thumb
        link = d.get("isShownAt") or ""
        if not (title and isinstance(thumb, str) and thumb.startswith("http") and isinstance(link, str) and link.startswith("http")):
            continue
        prov = d.get("dataProvider") or (d.get("provider") or {}).get("name") or "DPLA"
        prov = prov[0] if isinstance(prov, list) and prov else prov
        prov = prov.get("name", "DPLA") if isinstance(prov, dict) else prov
        out.append({"title": strip(str(title))[:160], "page": link, "thumb": thumb, "site": f"DPLA · {strip(str(prov))[:60]}",
                    "license": "See rights", "src": "dpla"})
    return out


def img_europeana(q, page, ua, key, safe="strict"):
    """Europeana: European museums, libraries and archives. Openly licensed pictures only. Needs a free key."""
    base = os.environ.get("EUROPEANA_URL", "https://api.europeana.eu/record/v2/search.json")
    params = [("query", q), ("rows", 20), ("start", (page - 1) * 20 + 1), ("qf", "TYPE:IMAGE"),
              ("reusability", "open"), ("media", "true"), ("thumbnail", "true"), ("wskey", key)]
    data = _json(base + "?" + urllib.parse.urlencode(params), ua)
    first = lambda v: (v[0] if isinstance(v, list) and v else v) or ""
    out = []
    for it in data.get("items") or []:
        thumb, link = first(it.get("edmPreview")), first(it.get("guid")) or first(it.get("edmIsShownAt"))
        title = first(it.get("title"))
        if not (title and str(thumb).startswith("http") and str(link).startswith("http")):
            continue
        out.append({"title": strip(str(title))[:160], "page": str(link), "thumb": str(thumb),
                    "site": f"Europeana · {strip(str(first(it.get('dataProvider'))))[:60]}".rstrip(" ·"), "license": "Open license", "src": "europeana"})
    return out


def img_nara(q, page, ua, key, safe="strict"):
    """US National Archives catalog. Its API needs a free key, asked for by email. Pictures only."""
    base = os.environ.get("NARA_URL", "https://catalog.archives.gov/api/v2/records/search")
    params = {"q": q, "page": page, "limit": 20, "availableOnline": "true", "typeOfMaterials": "Photographs and other Graphic Materials"}
    data = _json(base + "?" + urllib.parse.urlencode(params), ua, {"x-api-key": key})
    hits = (((data.get("body") or {}).get("hits") or {}).get("hits")) or []
    out = []
    for h in hits:
        rec = ((h.get("_source") or {}).get("record")) or {}
        na = rec.get("naId")
        objs = [o for o in (rec.get("digitalObjects") or []) if str(o.get("objectUrl", "")).lower().endswith((".jpg", ".jpeg", ".png", ".gif"))]
        if not (na and objs and rec.get("title")):
            continue
        out.append({"title": strip(str(rec["title"]))[:160], "page": f"https://catalog.archives.gov/id/{int(na)}", "thumb": objs[0]["objectUrl"],
                    "site": "National Archives", "license": "Public domain (most records)", "src": "nara"})
    return out


# ---------------------------------------------------- Internet Archive ----
# archive.org's public search needs no key. Anyone can upload there, so unless
# SafeSearch is off we only search collections run by libraries and museums.
ARCHIVE_SAFE = {
    "texts": ["gutenberg", "americana", "internetarchivebooks", "biodiversity", "library_of_congress", "smithsonian", "nasa"],
    "movies": ["prelinger", "academic_films", "educationalfilms", "nasa", "smithsonian", "computerchronicles", "library_of_congress"],
    "audio": ["librivoxaudio", "oldtimeradio", "library_of_congress"],
    "image": ["nasa", "smithsonian", "flickrcommons", "library_of_congress", "metropolitanmuseumofart-gallery", "brooklynmuseum"],
}


# Words in an item's subjects or description that keep it off SafeSearch pages. Old films and
# radio shows include crime dramas, horror and "scare" films that aren't right for every age.
ARCHIVE_MATURE = re.compile(r"\b(sex|sexual|sexuality|nude|nudity|nudist|erotic|burlesque|striptease|exploitation|horror|"
                            r"gore|murder|drugs?|marijuana|narcotics|venereal|vd|hygiene film|pin-?up|stag|lynching|torture)\b", re.I)


ARCHIVE_TIMEOUT = 6     # archive.org's search is often slow; the Videos/Audio tabs wait longer for it when little else answered


def archive_search(q, mediatype, page, ua, safe="strict", rows=20, collections=None, sort="", timeout=None):
    base = os.environ.get("ARCHIVE_URL", "https://archive.org/advancedsearch.php")
    query = f"({q}) AND mediatype:{mediatype}"
    if collections or safe != "off":
        query += " AND collection:(" + " OR ".join(collections or ARCHIVE_SAFE[mediatype]) + ")"
    params = [("q", query), ("rows", rows), ("page", page), ("output", "json")] + ([("sort[]", sort)] if sort else []) + \
             [("fl[]", f) for f in ("identifier", "title", "creator", "year", "date", "description", "subject", "runtime", "collection")]
    data = _json(base + "?" + urllib.parse.urlencode(params), ua, timeout=timeout)
    if not isinstance(data, dict) or not isinstance(data.get("response"), dict):
        # When busy, the Archive can answer 200 with an error and no "response". That's a failure, not "no items":
        # raising keeps it out of the day-long cache, so the last good answer can stand in.
        raise RuntimeError("the Internet Archive's search gave no response" + (f" ({str(data.get('error'))[:80]})" if isinstance(data, dict) and data.get("error") else ""))
    docs = data["response"].get("docs", []) or []
    out = []
    for d in docs:
        ident = str(d.get("identifier") or "")
        if not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", ident) or not d.get("title"):
            continue
        first = lambda v: (v[0] if isinstance(v, list) and v else v) or ""
        out.append({"id": ident, "title": strip(str(first(d.get("title"))))[:160],
                    "creator": [strip(str(c))[:60] for c in (d.get("creator") if isinstance(d.get("creator"), list) else [d.get("creator")]) if c][:3],
                    "year": str(first(d.get("year")) or str(first(d.get("date")))[:4] or ""),
                    "desc": strip(str(first(d.get("description"))))[:200],
                    "full": strip(str(first(d.get("description"))))[:1500],
                    "subjects": " ".join(str(s) for s in (d.get("subject") if isinstance(d.get("subject"), list) else [d.get("subject") or ""]))[:300],
                    "runtime": str(first(d.get("runtime")))[:10],
                    "page": f"https://archive.org/details/{ident}", "thumb": f"https://archive.org/services/img/{ident}",
                    "collection": [str(c) for c in (d.get("collection") if isinstance(d.get("collection"), list) else [d.get("collection") or ""])]})
    for d in out:
        # What the Archive matched on, for Wysp's own topic check (for example, "1950s classroom film" found 30 films
        # whose titles don't say "1950s" or "classroom"): subjects, the whole description and the decade.
        y = re.match(r"(1[89]|20)\d\d", d["year"] or "")
        d["tags"] = f'{d["subjects"]} {d["full"]}' + (f' {y.group(0)[:3]}0s {y.group(0)[2]}0s' if y else "")
    if safe != "off" and mediatype in ("movies", "audio"):
        out = [d for d in out if not ARCHIVE_MATURE.search(f'{d["title"]} {d["subjects"]} {d["desc"]}')]
    return out


def img_archive(q, page, ua, safe="strict"):
    return [{"title": d["title"], "page": d["page"], "thumb": d["thumb"], "site": "Internet Archive", "src": "archive", "tags": d["tags"]}
            for d in archive_search(q, "image", page, ua, safe)]


def vid_archive(q, page, ua, safe="strict"):
    return [{"title": d["title"], "page": d["page"], "thumb": d["thumb"], "site": "Internet Archive" + (f" · {d['creator'][0]}" if d["creator"] else ""),
             "desc": d["desc"], "date": d["year"], "duration": d["runtime"] if re.fullmatch(r"\d{1,2}(:\d\d){1,2}", d["runtime"] or "") else "",
             "src": "archive", "tags": d["tags"]} for d in archive_search(q, "movies", page, ua, safe, timeout=ARCHIVE_TIMEOUT)]


# ------------------------------------------------------------------ audio ----
ARCHIVE_AUDIO_LABELS = {"librivoxaudio": "LibriVox audiobook", "oldtimeradio": "Old-time radio", "library_of_congress": "Library of Congress recording"}


def aud_archive(q, page, ua, safe="strict", band=""):
    """Audiobooks (LibriVox), old radio and historic recordings from the Internet Archive. Links out; nothing is embedded."""
    cols = [c for c in ARCHIVE_SAFE["audio"] if not (band == "k5" and c == "oldtimeradio")]
    out = []
    for d in archive_search(q, "audio", page, ua, safe, collections=cols, timeout=ARCHIVE_TIMEOUT):
        kind = next((ARCHIVE_AUDIO_LABELS[c] for c in d.get("collection", []) if c in ARCHIVE_AUDIO_LABELS), "Internet Archive")
        out.append({"title": d["title"], "page": d["page"], "thumb": d["thumb"], "site": "Internet Archive · " + kind,
                    "desc": d["desc"], "date": d["year"], "duration": d["runtime"] if re.fullmatch(r"\d{1,2}(:\d\d){1,2}", d["runtime"] or "") else "",
                    "credit": ", ".join(d["creator"][:2]), "license": "Public domain" if "librivoxaudio" in d.get("collection", []) else "",
                    "src": "archive", "tags": d["tags"]})
    return out


def aud_openverse(q, page, ua, safe="strict"):
    """Openly licensed sounds and music (Freesound, Jamendo, Wikimedia and others), with each license shown."""
    base = os.environ.get("OPENVERSE_AUDIO_URL", "https://api.openverse.org/v1/audio/")
    headers = {"Authorization": "Bearer " + os.environ["OPENVERSE_TOKEN"]} if os.environ.get("OPENVERSE_TOKEN") else {}
    data = rested("openverse", _json, base + "?" + urllib.parse.urlencode({"q": q, "page": page, "page_size": 20, "mature": "true" if safe == "off" else "false"}), ua, headers)
    out = []
    for r in data.get("results", []):
        if r.get("mature") and safe != "off":
            continue
        lic = f'CC {r.get("license", "").upper()} {r.get("license_version", "")}'.strip() if r.get("license") not in ("pdm", "cc0") else "Public domain"
        ms = r.get("duration") or 0
        dur = f"{int(ms // 60000)}:{int(ms // 1000 % 60):02d}" if isinstance(ms, (int, float)) and ms > 0 else ""
        out.append({"title": strip(r.get("title")) or "Untitled", "page": r.get("foreign_landing_url") or "",
                    "thumb": r.get("thumbnail") or "", "site": "Openverse · " + strip(r.get("source", "")).replace("_", " ").title(),
                    "credit": strip(r.get("creator", "")), "license": lic, "duration": dur, "desc": "", "date": "", "src": "openverse"})
    return [o for o in out if o["page"].startswith("https://")]


# ----------------------------------------------- more open museum images ----
def img_cleveland(q, page, ua):
    """Cleveland Museum of Art open access (CC0), no key."""
    base = os.environ.get("CLEVELAND_URL", "https://openaccess-api.clevelandart.org/api/artworks/")
    data = _json(base + "?" + urllib.parse.urlencode({"q": q, "has_image": 1, "cc0": 1, "limit": 20, "skip": (page - 1) * 20}), ua)
    out = []
    for r in data.get("data", []) or []:
        img = ((r.get("images") or {}).get("web") or {}).get("url", "")
        if not img or not r.get("url"):
            continue
        who = ((r.get("creators") or [{}])[0] or {}).get("description", "")
        out.append({"title": strip(str(r.get("title", "")))[:160], "page": r["url"], "thumb": img, "site": "Cleveland Museum of Art",
                    "credit": strip(who)[:80], "license": "Public domain (CC0)", "src": "cleveland"})
    return out




def books_bhl(q, page, ua, key):
    """Biodiversity Heritage Library: scanned natural-history books, free to read (free key)."""
    base = os.environ.get("BHL_URL", "https://www.biodiversitylibrary.org/api3")
    data = _json(base + "?" + urllib.parse.urlencode({"op": "PublicationSearch", "searchterm": q, "searchtype": "C", "page": page,
                                                      "apikey": key, "format": "json"}), ua)
    out = []
    for r in (data.get("Result") or [])[:20]:
        url = r.get("TitleUrl") or r.get("ItemUrl") or r.get("PartUrl") or ""
        if not r.get("Title") or not url.startswith("https://"):
            continue
        out.append({"title": strip(r["Title"])[:160], "authors": [strip(a.get("Name", ""))[:60] for a in (r.get("Authors") or [])][:3],
                    "year": str(r.get("PublicationDate") or "")[:4], "editions": 0, "url": url, "cover": "",
                    "subjects": " ".join(str(s) for s in (r.get("Subjects") or []))[:300] if isinstance(r.get("Subjects"), list) else "",
                    "free": True, "via": "Biodiversity Heritage Library", "read": url})
    return out


# ------------------------------------------- more museums and libraries ----
# Each one is off until a key is pasted on the admin page (or, for the
# two that need no key, until it's switched on there). Art can include nudity, so the
# art museums are off on school addresses, and titles that name nudity are skipped
# whenever SafeSearch is on.

NUDE_TITLE = re.compile(r"\b(nude|nudes|naked|nudity|topless|bare[- ]breasted|breasts?|erotic|sexual|lingerie|bikini|bathers?|"
                        r"odalisque|courtesan|brothel|lovers? embracing)\b", re.I)


def _title_ok(title, safe):
    return safe == "off" or not NUDE_TITLE.search(title or "")


_day_counts, _day_lock = {}, threading.Lock()


def _under_daily(name, cap):
    """A simple per-day counter, in memory only, so a source's daily limit can't be passed."""
    day = time.strftime("%Y-%m-%d", time.gmtime())
    with _day_lock:
        d, n = _day_counts.get(name, (day, 0))
        if d != day:
            n = 0
        if n >= cap:
            return False
        _day_counts[name] = (day, n + 1)
        return True


def img_harvard(q, page, ua, key, safe="strict"):
    """Harvard Art Museums (free key, non-commercial use, 2,500 calls a day). Every item links
    back to its page on harvardartmuseums.org, and pictures come from Harvard's own image
    service. Images marked "do not display" are skipped; the rest are shown small."""
    if not _under_daily("harvard", 2400):
        return []
    base = os.environ.get("HARVARD_URL", "https://api.harvardartmuseums.org/object")
    params = {"apikey": key, "q": q, "hasimage": 1, "size": 20, "page": page,
              "fields": "objectid,title,url,primaryimageurl,images,people,imagepermissionlevel,dated"}
    data = _json(base + "?" + urllib.parse.urlencode(params), ua)
    out = []
    for r in data.get("records") or []:
        title, link = strip(str(r.get("title") or "")), str(r.get("url") or "")
        if int(r.get("imagepermissionlevel") or 0) >= 2 or not title or not link.startswith("https://"):
            continue
        if not _title_ok(title, safe):
            continue
        imgs = r.get("images") or []
        iiif = str((imgs[0] if imgs else {}).get("iiifbaseuri") or "")
        prim = str(r.get("primaryimageurl") or "")
        if prim.startswith("https://"):
            thumb = prim + ("&" if "?" in prim else "?") + "width=400"
        elif iiif.startswith("https://"):
            thumb = iiif.rstrip("/") + "/full/400,/0/default.jpg"
        else:
            continue
        who = ", ".join(strip(str(p.get("name") or "")) for p in (r.get("people") or [])[:2] if p.get("name"))
        out.append({"title": title[:160], "page": link, "thumb": thumb, "site": "Harvard Art Museums", "credit": who[:80],
                    "license": "© President and Fellows of Harvard College", "src": "harvard"})
    return out


# Rijksmuseum: no key, mostly public domain (CC0), commercial use allowed, credit asked.
# Its new search gives only identifiers, so each result is looked up (object, then its
# picture, then the picture's address). Looked-up records are kept for a week.
_rijks_cache, _rijks_lock = OrderedDict(), threading.Lock()


def _rijks_get(url, ua):
    with _rijks_lock:
        hit = _rijks_cache.get(url)
        if hit and hit[0] > time.time():
            return hit[1]
    sep = "&" if "?" in url else "?"
    data = _json(url + sep + "_profile=la", ua, {"Accept": "application/ld+json"})
    with _rijks_lock:
        _rijks_cache[url] = (time.time() + 7 * 86400, data)
        while len(_rijks_cache) > 3000:
            _rijks_cache.popitem(last=False)
    return data


def _la_name(obj):
    """The English title of a Linked Art record, or its first title."""
    names = [n for n in (obj.get("identified_by") or []) if isinstance(n, dict) and n.get("type") == "Name" and n.get("content")]
    for n in names:
        langs = " ".join(str(l.get("id", "")) + str(l.get("_label", "")) for l in (n.get("language") or []) if isinstance(l, dict))
        if "300388277" in langs or "English" in langs:
            return str(n["content"])
    return str(names[0]["content"]) if names else str(obj.get("_label") or "")


def _la_maker(obj):
    prod = obj.get("produced_by") or {}
    parts = [prod] + [p for p in (prod.get("part") or []) if isinstance(p, dict)]
    for p in parts:
        for who in p.get("carried_out_by") or []:
            if isinstance(who, dict) and who.get("_label"):
                return str(who["_label"])
    return ""


def _rijks_item(oid, ua, safe):
    obj = _rijks_get(oid, ua)
    title = strip(_la_name(obj))
    if not title or not _title_ok(title, safe):
        return None
    vis = [v.get("id") for v in (obj.get("shows") or []) if isinstance(v, dict) and str(v.get("id", "")).startswith("https://id.rijksmuseum.nl/")]
    if not vis:
        return None
    vi = _rijks_get(vis[0], ua)
    dobs = [d.get("id") for d in (vi.get("digitally_shown_by") or []) if isinstance(d, dict) and str(d.get("id", "")).startswith("https://id.rijksmuseum.nl/")]
    if not dobs:
        return None
    do = _rijks_get(dobs[0], ua)
    img = next((str(a.get("id")) for a in (do.get("access_point") or []) if isinstance(a, dict) and str(a.get("id", "")).startswith("https://")), "")
    if not img:
        return None
    img = re.sub(r"/full/(max|full)/", "/full/400,/", img)
    return {"title": title[:160], "page": oid, "thumb": img, "site": "Rijksmuseum", "credit": strip(_la_maker(obj))[:80],
            "license": "Rijksmuseum (most works public domain)", "src": "rijks"}


def img_rijks(q, page, ua, safe="strict"):
    base = os.environ.get("RIJKS_URL", "https://data.rijksmuseum.nl/search/collection")
    data = _json(base + "?" + urllib.parse.urlencode({"title": q, "imageAvailable": "true"}), ua, {"Accept": "application/ld+json"})
    ids = [str(i.get("id")) for i in (data.get("orderedItems") or []) if isinstance(i, dict) and str(i.get("id", "")).startswith("https://id.rijksmuseum.nl/")]
    ids = ids[(page - 1) * 8: page * 8]
    out, results = [], {}
    threads = []
    for oid in ids:
        def run(oid=oid):
            try:
                results[oid] = _rijks_item(oid, ua, safe)
            except Exception:
                results[oid] = None
        t = threading.Thread(target=run, daemon=True)
        t.start()
        threads.append(t)
    deadline = time.time() + 2.2
    for t in threads:
        t.join(max(0, deadline - time.time()))
    for oid in ids:
        if results.get(oid):
            out.append(results[oid])
    return out


# Trove (National Library of Australia): free key, reviewed by the library, non-commercial use.
def _trove(q, category, page, ua, key, extra=()):
    base = os.environ.get("TROVE_URL", "https://api.trove.nla.gov.au/v3/result")
    params = [("q", q), ("category", category), ("encoding", "json"), ("n", 20), ("s", str((page - 1) * 20)), *extra]
    data = _json(base + "?" + urllib.parse.urlencode(params), ua, {"X-API-KEY": key})
    cats = data.get("category") or []
    recs = (cats[0].get("records") or {}) if cats else {}
    return recs


def _trove_first(v):
    if isinstance(v, list):
        v = v[0] if v else ""
    if isinstance(v, dict):
        v = v.get("value") or v.get("title") or ""
    return strip(str(v or ""))


def img_trove(q, page, ua, key, safe="strict"):
    recs = _trove(q, "image", page, ua, key, [("l-availability", "y"), ("reclevel", "full")])
    out = []
    for w in recs.get("work") or []:
        title, link = _trove_first(w.get("title")), str(w.get("troveUrl") or "")
        thumb = next((str(i.get("value")) for i in (w.get("identifier") or [])
                      if isinstance(i, dict) and i.get("linktype") == "thumbnail" and str(i.get("value", "")).startswith("http")), "")
        if not (title and thumb and link.startswith("http")) or not _title_ok(title, safe):
            continue
        out.append({"title": title[:160], "page": link.replace("http://", "https://", 1), "thumb": thumb, "site": "Trove · National Library of Australia",
                    "credit": _trove_first(w.get("contributor"))[:80], "license": "See rights", "src": "trove"})
    return out


def books_trove(q, page, ua, key):
    recs = _trove(q, "book", page, ua, key, [("l-availability", "y/f")])
    out = []
    for w in recs.get("work") or []:
        title, link = _trove_first(w.get("title")), str(w.get("troveUrl") or "").replace("http://", "https://", 1)
        if not title or not link.startswith("https://"):
            continue
        authors = w.get("contributor") or []
        out.append({"title": title[:160], "authors": [strip(str(a))[:60] for a in (authors if isinstance(authors, list) else [authors])][:3],
                    "year": str(w.get("issued") or "")[:4], "editions": 0, "url": link, "cover": "", "subjects": "",
                    "free": True, "via": "Trove", "read": link})
    return out


def papers_trove(q, page, ua, key):
    recs = _trove(q, "newspaper", page, ua, key)
    out = []
    for a in recs.get("article") or []:
        head, link = strip(str(a.get("heading") or "")), str(a.get("troveUrl") or "").replace("http://", "https://", 1)
        if not head or not link.startswith("https://"):
            continue
        paper = a.get("title") or {}
        out.append({"title": head[:160], "url": link, "paper": strip(str(paper.get("title") if isinstance(paper, dict) else paper))[:90],
                    "date": str(a.get("date") or "")[:10], "snippet": strip(str(a.get("snippet") or ""))[:240], "via": "Trove"})
    return out


# DigitalNZ: works without a key (a shared 10,000 calls a day); a free personal key gives
# its own 10,000. Non-commercial terms: show small thumbnails only, name the source and
# link each item to it.
def _dnz(q, category, page, ua, key):
    base = os.environ.get("DIGITALNZ_URL", "https://api.digitalnz.org/v3/records.json")
    params = [("text", q), ("and[category][]", category), ("per_page", 20), ("page", page)]
    data = _json(base + "?" + urllib.parse.urlencode(params), ua, {"Authentication-Token": key} if key else None)
    return ((data.get("search") or {}).get("results")) or []


def _dnz_first(v):
    if isinstance(v, list):
        v = v[0] if v else ""
    return strip(str(v or ""))


def _dnz_link(r):
    for k in ("source_url", "landing_url"):
        u = str(r.get(k) or "")
        if u.startswith("http"):
            return u
    return ""


def img_digitalnz(q, page, ua, key="", safe="strict"):
    out = []
    for r in _dnz(q, "Images", page, ua, key):
        title, link, thumb = _dnz_first(r.get("title")), _dnz_link(r), str(r.get("thumbnail_url") or "")
        if not (title and link and thumb.startswith("http")) or not _title_ok(title, safe):
            continue
        who = _dnz_first(r.get("display_content_partner") or r.get("content_partner"))
        out.append({"title": title[:160], "page": link, "thumb": thumb, "site": f"DigitalNZ · {who[:60]}".rstrip(" ·"),
                    "credit": _dnz_first(r.get("creator"))[:80], "license": "See rights", "src": "digitalnz"})
    return out


def books_digitalnz(q, page, ua, key=""):
    out = []
    for r in _dnz(q, "Books", page, ua, key):
        title, link = _dnz_first(r.get("title")), _dnz_link(r)
        if not (title and link.startswith("https://")):
            continue
        who = _dnz_first(r.get("display_content_partner") or r.get("content_partner"))
        creators = r.get("creator") or []
        out.append({"title": title[:160], "authors": [strip(str(a))[:60] for a in (creators if isinstance(creators, list) else [creators]) if a][:3],
                    "year": _dnz_first(r.get("date"))[:4], "editions": 0, "url": link, "cover": "", "subjects": "",
                    "free": True, "via": f"DigitalNZ · {who[:40]}".rstrip(" ·"), "read": link})
    return out


def papers_digitalnz(q, page, ua, key=""):
    out = []
    for r in _dnz(q, "Newspapers", page, ua, key):
        title, link = _dnz_first(r.get("title")), _dnz_link(r)
        if not (title and link.startswith("https://")):
            continue
        out.append({"title": title[:160], "url": link, "paper": _dnz_first(r.get("collection") or r.get("display_content_partner"))[:90],
                    "date": _dnz_first(r.get("date"))[:10], "snippet": _dnz_first(r.get("description"))[:240], "via": "Papers Past · DigitalNZ"})
    return out


FREE_LICENSE = re.compile(r"\b(public domain|cc0|cc[ -]by|creative commons|pdm|no known (copyright )?restrictions|nasa media)\b", re.I)


def free_to_use(it):
    """Public domain or a Creative Commons license, as the source itself labels it."""
    return bool(FREE_LICENSE.search(str(it.get("license") or "")))
