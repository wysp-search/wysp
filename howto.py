"""How-to answers without AI.

1. Step lists that pages publish themselves. Recipe and how-to sites put their steps in
   schema.org data (the same data other search engines read for their recipe cards).
   We show those steps exactly as the page wrote them, with a link to the page.
2. Stack Exchange answers (Super User, Stack Overflow, Seasoned Advice, Home Improvement
   and others) through Stack Exchange's free public API. We quote the top answer's
   opening word for word, name the person who wrote it and link to it (CC BY-SA 4.0).

Nothing here is written or reworded by Wysp; the code only picks which list or answer
to show and cuts long text at a sentence, marked with "…".
"""
import concurrent.futures as cf
import gzip
import html
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request

import media
from bytecache import MB, ByteCache

_HOWTO = re.compile(r"(?i)^(?:how (?:to|do i|do you|can i|should i|would i|does one|do we)\b|steps? (?:to|for)\b|ways? to\b|"
                    r"best way to\b|instructions? (?:for|to)\b|tutorial\b|guide to\b)|\brecipes?$|^recipe for\b|\bhow to\b")
_pool = cf.ThreadPoolExecutor(max_workers=6)
_cache, _lock = ByteCache(20 * MB), threading.Lock()


def is_howto(q):
    return bool(_HOWTO.search(" ".join((q or "").split())))


def topic(q):
    """'how do I boil an egg?' -> 'boil an egg'."""
    s = re.sub(r"[?!.]+$", "", " ".join((q or "").split()))
    s = re.sub(r"(?i)^(?:how (?:to|do i|do you|can i|should i|would i|does one|do we)|steps? (?:to|for)|ways? to|best way to|"
               r"instructions? (?:for|to)|guide to|recipe for)\s+", "", s)
    return re.sub(r"(?i)\s+recipes?$", "", s).strip()


def _cached(key, ttl, fn):
    now = time.time()
    with _lock:
        hit = _cache.get(key)
        if hit and hit[0] > now:
            return hit[1]
    val = fn()
    with _lock:
        if len(_cache) > 2000:
            _cache.clear()
        _cache[key] = (now + ttl, val)
    return val


def _text(s):
    s = re.sub(r"(?i)<br\s*/?>", " ", str(s or ""))
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", s)).split())


def _cut(s, n):
    """Shorten at the end of a sentence, marking the cut with "…". The words are unchanged."""
    if len(s) <= n:
        return s
    part = s[:n]
    m = re.search(r"^(.*[.!?])\s", part, re.S)
    return (m.group(1) if m and len(m.group(1)) > n * 0.5 else part.rsplit(" ", 1)[0]) + " …"


# --------------------------------------------------------- step lists ----

def fetch_html(url, ua, limit=1_500_000, timeout=3.5):
    s = urllib.parse.urlsplit(url)
    if s.scheme not in ("http", "https") or not media._public_host(s.hostname or ""):
        return ""
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "text/html,application/xhtml+xml"})
    with media._opener.open(req, timeout=timeout) as r:
        if "html" not in (r.headers.get("Content-Type") or "").lower():
            return ""
        raw = r.read(limit)
        cs = r.headers.get_content_charset() or "utf-8"
    return raw.decode(cs, "replace")


_LD = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.I | re.S)


def _walk(node):
    if isinstance(node, list):
        for x in node:
            yield from _walk(x)
    elif isinstance(node, dict):
        yield node
        for k in ("@graph", "mainEntity", "mainEntityOfPage"):
            if isinstance(node.get(k), (list, dict)):
                yield from _walk(node[k])


def _types(d):
    t = d.get("@type", "")
    return {x.lower() for x in (t if isinstance(t, list) else [t]) if isinstance(x, str)}


def _steps(v):
    out = []
    if isinstance(v, str):
        parts = [p for p in re.split(r"\n+|(?<=\.)\s{2,}", _text(v) if "<" in v else v) if p.strip()]
        return [" ".join(p.split()) for p in parts]
    if isinstance(v, dict):
        v = [v]
    for x in v or []:
        if isinstance(x, str):
            out.append(_text(x))
        elif isinstance(x, dict):
            if "itemListElement" in x:                  # a section of steps
                out += _steps(x["itemListElement"])
            else:
                t = _text(x.get("text") or x.get("name") or x.get("description") or "")
                if t:
                    out.append(t)
    return [s for s in out if s]


def page_steps(html_text):
    """[{kind, name, steps, ingredients, time}] from a page's schema.org data, or []."""
    found = []
    for block in _LD.findall(html_text or "")[:12]:
        try:
            data = json.loads(block.strip().replace("\n", " "), strict=False)
        except ValueError:
            continue
        for d in _walk(data):
            ty = _types(d)
            if "recipe" in ty and d.get("recipeInstructions"):
                found.append({"kind": "recipe", "name": _text(d.get("name")), "steps": _steps(d["recipeInstructions"]),
                              "ingredients": [_text(i) for i in (d.get("recipeIngredient") or []) if isinstance(i, str)][:30],
                              "time": _duration(d.get("totalTime"))})
            elif "howto" in ty and d.get("step"):
                found.append({"kind": "howto", "name": _text(d.get("name")), "steps": _steps(d["step"]),
                              "ingredients": [], "time": _duration(d.get("totalTime"))})
            elif "faqpage" in ty:
                for qa in (d.get("mainEntity") or [])[:30] if isinstance(d.get("mainEntity"), list) else []:
                    if isinstance(qa, dict) and isinstance(qa.get("acceptedAnswer"), dict):
                        found.append({"kind": "faq", "name": _text(qa.get("name")), "steps": [_text(qa["acceptedAnswer"].get("text"))],
                                      "ingredients": [], "time": ""})
    found = [f for f in found if f["steps"]]
    return found or heading_steps(html_text)


_HEAD = re.compile(r"<h([2-4])[^>]*>(.*?)</h\1>", re.I | re.S)
_NUMBERED = re.compile(r"^(?:step\s*(\d{1,2})\s*[:.)\-–—]?|(\d{1,2})\s*[.):\-–—])\s*(.{3,160})$", re.I)
_OL = re.compile(r"<ol[^>]*>(.*?)</ol>", re.I | re.S)
_LI = re.compile(r"<li[^>]*>(.*?)</li>", re.I | re.S)


def heading_steps(html_text):
    """For pages with no schema.org data: numbered step headings ("Step 1: Pick a spot", "2. Gather tinder")
    or a numbered list right after a heading that says "steps" or "how to". Taken word for word."""
    h = re.sub(r"(?is)<(script|style|nav|footer|aside|header)[^>]*>.*?</\1>", " ", html_text or "")
    t = re.search(r"(?is)<title[^>]*>(.*?)</title>", html_text or "")
    name = re.sub(r"\s+[|–—-]\s+[^|–—-]{2,40}$", "", _text(t.group(1))) if t else ""
    nums, steps = [], []
    for m in _HEAD.finditer(h):
        txt = _text(m.group(2))
        n = _NUMBERED.match(txt)
        if not n:
            continue
        k = int(n.group(1) or n.group(2))
        if (nums and k != nums[-1] + 1) or (not nums and k != 1):
            if len(steps) >= 3:
                break
            nums, steps = ([1], [n.group(3).strip()]) if k == 1 else ([], [])
            continue
        nums.append(k)
        steps.append(n.group(3).strip())
    if 3 <= len(steps) <= 25:
        return [{"kind": "howto", "name": name, "steps": steps, "ingredients": [], "time": ""}]
    for m in _HEAD.finditer(h):
        head = _text(m.group(2))
        # Recipe pages (Wikibooks Cookbook) call the list "Procedure" or "Method"
        if not re.search(r"(?i)\b(steps?|how to|instructions|directions|procedure|method|preparation)\b", head):
            continue
        ol = _OL.search(h, m.end(), m.end() + 4000)
        if not ol:
            continue
        items = [_text(x) for x in _LI.findall(ol.group(1))]
        if 3 <= len(items) <= 25 and all(4 <= len(x) <= 600 for x in items) and sum(len(x) >= 12 for x in items) >= 0.75 * len(items):
            plain = re.fullmatch(r"(?i)\s*(procedure|method|preparation|directions|instructions|steps)\s*", head)
            return [{"kind": "howto", "name": re.sub(r"^Cookbook:", "", name) if plain or not head else head,
                     "steps": items, "ingredients": [], "time": ""}]
    return []


def _duration(v):
    """'PT1H20M' -> '1 hr 20 min'."""
    m = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:\d+S)?", str(v or ""))
    if not m or not any(m.groups()):
        return ""
    d, h, mi = (int(x or 0) for x in m.groups())
    h += d * 24
    return " ".join(p for p in (f"{h} hr" if h else "", f"{mi} min" if mi else "") if p)


def best_steps(q, results, ua, words_match, ok=lambda t: True, n_pages=6, faq_match=None):
    """Steps from the first of the top results that publishes a matching step list.
    words_match(name) says whether a list is about the search. Returns a dict or None."""
    pages = [r for r in results[:10] if r.get("url", "").startswith(("http://", "https://"))
             and "wikipedia.org/" not in r.get("url", "")][:n_pages]
    if not pages:
        return None
    futs = {_pool.submit(lambda u: _cached(("steps", u), 86400, lambda: page_steps(fetch_html(u, ua))), r["url"]): i
            for i, r in enumerate(pages)}
    got = {}
    done, _ = cf.wait(futs, timeout=4.5)
    for f in done:
        try:
            got[futs[f]] = f.result()
        except Exception:
            got[futs[f]] = []
    for i, r in enumerate(pages):
        for item in got.get(i, []):
            name = item["name"] or r.get("title", "")
            if item["kind"] == "faq":
                if not (faq_match or words_match)(name):
                    continue
            elif not (words_match(name) or words_match(r.get("title", ""))):
                continue
            steps = [_cut(s, 420) for s in item["steps"][:15]]
            if len(item["steps"]) > 15:
                steps.append("…")
            if not all(ok(s) for s in steps + item["ingredients"] + [name]):
                continue
            if item["kind"] != "faq" and len(steps) < 2:
                continue
            return {**item, "name": name, "steps": steps, "url": r["url"], "title": r.get("title", ""),
                    "site": re.sub(r"^www\.", "", urllib.parse.urlsplit(r["url"]).hostname or "")}
    return None


# ------------------------------------------------------ Stack Exchange ----

SE_SITES = [
    # (site id, name, words that send a question there)
    ("stackoverflow", "Stack Overflow", r"python|javascript|java\b|html|css|sql|php|c\+\+|c#|regex|json|api\b|git\b|github|npm|"
                                        r"code|coding|programming|compile|function|variable|array|loop|error message|exception|scratch\b"),
    ("superuser", "Super User", r"computer|windows|mac\b|macos|laptop|pc\b|keyboard|mouse|screen|screenshot|monitor|printer|wi-?fi|"
                                r"router|bluetooth|usb|chrome\b|chromebook|firefox|browser|excel|spreadsheet|word doc|powerpoint|pdf|"
                                r"file|folder|zip|download|install|update|password|email|gmail|outlook|shortcut|ctrl|copy|paste"),
    ("cooking", "Seasoned Advice", r"cook|bake|baking|boil|fry|roast|grill|recipe|oven|egg|eggs|bread|dough|rice|pasta|"
                                   r"sauce|soup|cake|cookie|meat|chicken|steak|knife|pan|freeze|thaw|marinate|season"),
    ("diy", "Home Improvement", r"fix|repair|paint|drywall|faucet|toilet|sink|leak|outlet|light switch|wall|door|drill|screw|nail|"
                               r"shelf|tile|caulk|pipe|furnace|thermostat|deck|fence|roof|gutter"),
    ("english", "English Language & Usage", r"grammar|comma|apostrophe|semicolon|plural|spell|spelling|pronounce|word for|"
                                            r"sentence|tense|verb|noun|adjective|adverb|idiom|phrase"),
    ("gardening", "Gardening & Landscaping", r"garden|plant|grow|seeds?|soil|lawn|grass|tomato|weeds?|prune|compost|houseplant"),
    ("bicycles", "Bicycles", r"bike|bicycle|chain|tire|tyre|brakes?|pedal"),
    ("pets", "Pets", r"dog|puppy|cat|kitten|hamster|fish tank|aquarium|pet\b|bird cage"),
]
_se_count = {"day": "", "n": 0}
SE_DAILY = 250          # the free API allows 300 requests a day without a key


def se_site(q):
    t = topic(q).lower()
    for site, name, words in SE_SITES:
        if re.search(rf"\b(?:{words})", t):
            return site, name
    return None


def _se_get(path, params, ua):
    today = time.strftime("%Y-%m-%d")
    with _lock:
        if _se_count["day"] != today:
            _se_count.update(day=today, n=0)
        if _se_count["n"] >= SE_DAILY:
            raise RuntimeError("Stack Exchange daily limit reached")
        _se_count["n"] += 1
    base = os.environ.get("STACKEXCHANGE_URL", "https://api.stackexchange.com/2.3/")
    req = urllib.request.Request(base + path + "?" + urllib.parse.urlencode(params),
                                 headers={"User-Agent": ua, "Accept": "application/json", "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=4) as r:
        raw = r.read(3_000_000)
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return json.loads(raw.decode("utf-8", "replace"))


def _answer_text(body):
    """The opening of an answer, word for word: its first paragraphs, list items and code."""
    parts = []
    for m in re.finditer(r"<(p|li|pre|h\d)[^>]*>(.*?)</\1>", body or "", re.S | re.I):
        tag, inner = m.group(1).lower(), m.group(2)
        if tag == "pre":
            code = html.unescape(re.sub(r"<[^>]+>", "", inner)).strip()
            if code:
                parts.append(("code", code[:400]))
        else:
            t = _text(inner)
            if t:
                parts.append(("li" if tag == "li" else "p", t))
    out, size = [], 0
    for kind, t in parts:
        if size > 650:
            break
        out.append((kind, _cut(t, 700 - size) if kind != "code" else t))
        size += len(t)
    return out


_SE_GENERIC = set("how what why when which who can could should would will do does did is are was were the a an to of for in on and or "
                  "my your i you we it this that best way ways properly proper perfect perfectly correct correctly right good easy easiest "
                  "quickly fast make get go there any some".split())


def _narrower(asked, title):
    """"how to boil an egg" quoted the answer to "Boil an egg in the microwave". A Stack
    Exchange question that adds its own topic word (microwave) asks something narrower, so its answer isn't used."""
    want = [w for w in re.findall(r"[a-z0-9]+", asked.lower()) if len(w) > 2]
    for w in re.findall(r"[a-z0-9]+", title.lower()):
        if len(w) <= 2 or w in _SE_GENERIC:
            continue
        if not any(w.startswith(x[:4]) or x.startswith(w[:4]) for x in want):
            return True
    return False


def stack_answer(q, ua, words_match, ok=lambda t: True):
    """The top answer to the closest matching Stack Exchange question, or None."""
    hit = se_site(q)
    if not hit:
        return None
    site, name = hit
    t = topic(q)

    def go():
        res = _se_get("search/advanced", {"order": "desc", "sort": "relevance", "q": t, "site": site, "answers": 1,
                                         "pagesize": 5, "filter": "default"}, ua).get("items", [])
        for item in res:
            title = _text(item.get("title"))
            if item.get("score", 0) < 2 or not words_match(title) or _narrower(t, title):
                continue
            ans = _se_get(f"questions/{int(item['question_id'])}/answers",
                          {"order": "desc", "sort": "votes", "site": site, "pagesize": 1, "filter": "withbody"}, ua).get("items", [])
            if not ans or ans[0].get("score", 0) < 3:
                continue
            a = ans[0]
            return {"site": site, "site_name": name, "question": title, "parts": _answer_text(a.get("body", "")),
                    "author": _text((a.get("owner") or {}).get("display_name", "")) or "a Stack Exchange member",
                    "score": a.get("score", 0), "accepted": bool(a.get("is_accepted")),
                    "url": f"https://{'stackoverflow.com' if site == 'stackoverflow' else 'superuser.com' if site == 'superuser' else site + '.stackexchange.com'}/a/{int(a['answer_id'])}",
                    "q_url": item.get("link", "")}
        return None
    found = _cached(("se2", site, t.lower()), 86400, go)
    if found and found["parts"] and all(ok(p) for _, p in found["parts"]) and ok(found["question"]):
        return found
    return None


def se_questions(q, ua, words_match, ok=lambda t: True):
    """"People also ask": real questions from the matching Stack Exchange site, each with the
    opening of its top answer, quoted word for word. Two calls, cached for a day."""
    hit = se_site(q)
    if not hit:
        return []
    site, name = hit
    t = topic(q)

    def go():
        items = _se_get("search/advanced", {"order": "desc", "sort": "relevance", "q": t, "site": site, "answers": 1,
                                            "pagesize": 8, "filter": "default"}, ua).get("items", [])
        items = [i for i in items if i.get("score", 0) >= 2 and words_match(_text(i.get("title")))][:4]
        if not items:
            return []
        ids = ";".join(str(int(i["question_id"])) for i in items)
        answers = _se_get(f"questions/{ids}/answers", {"order": "desc", "sort": "votes", "site": site, "pagesize": 40,
                                                       "filter": "withbody"}, ua).get("items", [])
        best = {}
        for a in answers:
            qid = a.get("question_id")
            if qid not in best or a.get("score", 0) > best[qid].get("score", 0):
                best[qid] = a
        out = []
        for i in items:
            a = best.get(i["question_id"])
            if not a or a.get("score", 0) < 1:
                continue
            text = " ".join(p for k, p in _answer_text(a.get("body", "")) if k != "code")
            out.append({"question": _text(i.get("title")), "url": i.get("link", ""), "site_name": name,
                        "answer": _cut(text, 320), "author": _text((a.get("owner") or {}).get("display_name", "")) or "a member",
                        "score": a.get("score", 0)})
        return out
    found = _cached(("seq", site, t.lower()), 86400, go) or []
    return [f for f in found if ok(f["question"]) and ok(f["answer"]) and str(f["url"]).startswith("https://")]
