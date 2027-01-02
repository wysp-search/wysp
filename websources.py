"""The web sources Wysp asks for results (Mojeek, Brave, SearXNG, Wikipedia, Library of Congress,
the school picks, the Wysp index, Marginalia, Wiby...), plus the checks that tell whether a Wikipedia
article really fits a search (name-only matches, songs and films with the same name).
"""
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request

import answers
import howto
import intents
import learnindex
import media
import opensources as osrc
import places
import translate
from core import (
    BANDS, NotConfigured, SCHOOL_INDEX_PATH, UA, _get_json, _quiet, _raise, api_key, blocked_word,
    cached_call, load_config, optional_key, spend, strip_tags,
)
from ranking import OFFICIAL_SITES, PAPER_SITES, _TOPIC_STOP, _site_in, match_strength, relevant, topic_words


def src_mojeek(q, page, n, safe, band, region=""):
    key = api_key("mojeek")
    spend("mojeek", load_config())
    base = os.environ.get("MOJEEK_URL", "https://api.mojeek.com/search")
    params = {"q": q, "api_key": key, "fmt": "json", "t": n, "s": (page - 1) * n + 1, "safe": 1 if safe == "strict" else 0}
    if region:
        params.update(rb=region, rbb=10)          # Mojeek's region boost
    res = _get_json(base + "?" + urllib.parse.urlencode(params)).get("response", {}).get("results", []) or []
    return [{"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("desc", "")} for r in res]


def src_brave(q, page, n, safe, band, region="", when=""):
    key = api_key("brave")
    spend("brave", load_config())
    base = os.environ.get("BRAVE_URL", "https://api.search.brave.com/res/v1/web/search")
    params = {"q": q, "count": n, "offset": page - 1, "safesearch": safe if safe in ("strict", "moderate", "off") else "strict"}
    if region:
        params["country"] = region.lower()
    if when in WHEN_BRAVE:
        params["freshness"] = WHEN_BRAVE[when]
    res = (media.brave_call(lambda: _get_json(base + "?" + urllib.parse.urlencode(params), {"X-Subscription-Token": key})).get("web") or {}).get("results", []) or []
    return [{"title": strip_tags(r.get("title")), "url": r.get("url", ""), "snippet": strip_tags(r.get("description")),
             "date": str(r.get("page_age") or "")[:10]} for r in res]


def src_searxng(q, page, n, safe, band, region="", when=""):
    base = (os.environ.get("SEARXNG_URL") or _raise(NotConfigured("SEARXNG_URL"))).rstrip("/")
    params = {"q": q, "format": "json", "pageno": page, "safesearch": {"strict": 2, "moderate": 1, "off": 0}.get(safe, 2),
              "categories": os.environ.get("SEARXNG_CATEGORIES", "general"), "language": "en"}
    if when in WHEN_BRAVE:
        params["time_range"] = when
    data = _get_json(base + "/search?" + urllib.parse.urlencode(params))
    res = data.get("results", []) or []
    if not res and data.get("unresponsive_engines"):
        # SearXNG answers even when every engine behind it failed; count that as not answering,
        # so the search tests and the "didn't answer" note show it.
        raise RuntimeError("SearXNG engines didn't answer: " + ", ".join(str(x[0]) for x in data["unresponsive_engines"][:5]))
    # Research papers belong on the Scholar tab. On All they buried everything else (weather, pizza, coffee).
    res = [r for r in res if not _site_in(re.sub(r"^www\.", "", (urllib.parse.urlsplit(r.get("url", "")).hostname or "").lower()), PAPER_SITES)]
    return [{"title": r.get("title", ""), "url": r.get("url", ""), "snippet": r.get("content", "")} for r in res][:n]


def src_official(q, page, n, safe, band, region=""):
    """The site someone is looking for: a known name, a word to look up, or the weather service for a place."""
    if page > 1:
        return []
    ql = " ".join(q.lower().strip().rstrip("?").split())
    ql = re.sub(r"^(?:go to|open|the)\s+|\s+(?:website|site|homepage|home page|login|log in|sign in|official site)$", "", ql)
    out = []
    url = OFFICIAL_SITES.get(ql)
    if not url and 0 < len(ql.split()) <= 3 and not re.search(r"\d{3,}", ql) and not set(ql.split()) & _TOPIC_STOP \
            and not answers.weather_query(q) and not answers.define_word(q):
        try:
            url = answers.official_site(ql, UA)
        except Exception:
            url = ""
    if url:
        host = re.sub(r"^www\.", "", urllib.parse.urlsplit(url).hostname or "")
        out.append({"title": f"{host}: official site", "url": url,
                    "snippet": f"The official website, {host}."})
    if not url and intents.compare_query(q):
        # A comparison lists the official page of each side, in the order typed (from Wikidata).
        sides = _quiet(intents.compare_resolve, q, UA) or []
        for sd in sides if all(x["site"] for x in sides) else []:     # both or neither, so one side isn't favoured
            if sd["site"]:
                host = re.sub(r"^www\.", "", urllib.parse.urlsplit(sd["site"]).hostname or "")
                out.append({"title": f"{sd['label']}: official site ({host})", "url": sd["site"],
                            "snippet": f"The official page for {sd['label']}, {host}."})
    word = answers.define_word(q)
    if word:
        out.append({"title": f"{word}: Wiktionary, the free dictionary", "url": "https://en.wiktionary.org/wiki/" + urllib.parse.quote(word),
                    "snippet": f"Meanings, pronunciation and origin of “{word}”."})
        out.append({"title": f"{word.capitalize()} Definition & Meaning | Merriam-Webster", "url": "https://www.merriam-webster.com/dictionary/" + urllib.parse.quote(word),
                    "snippet": f"The meaning of {word}, with examples."})
    place = answers.weather_query(q)
    if place:
        try:
            g = places.geocode(place, UA)
        except Exception:
            g = None
        if g and 18 <= g[0] <= 72 and -180 <= g[1] <= -64:
            out.append({"title": f"7-day forecast for {g[2]} | National Weather Service",
                        "url": f"https://forecast.weather.gov/MapClick.php?lat={g[0]:.4f}&lon={g[1]:.4f}",
                        "snippet": "Hour-by-hour and 7-day forecast, alerts and radar from the US National Weather Service."})
    return out


def _wiki_get(url):
    """Asks Wikipedia, and once more when it says it's busy. Still busy counts as "didn't answer", never as no results."""
    try:
        return answers.wiki_checked(_get_json(url))
    except answers.WikiBusy:
        return answers.wiki_checked(_get_json(url))


def src_wikipedia(q, page, n, safe, band, region=""):
    # K-5 gets Simple English Wikipedia, written for younger readers.
    host = "simple.wikipedia.org" if band == "k5" else "en.wikipedia.org"
    base = os.environ.get("WIKIPEDIA_URL", f"https://{host}/w/api.php")
    k = min(n, 4)
    # A ZIP code or other long number matches page numbers and references in
    # every article ("17057 weather" found Mammal and African elephant), and
    # each article has to mention every topic word of the search.
    words = topic_words(q)
    if not words or re.search(r"(?<![\w-])\d{5}(?:-\d{4})?(?![\w-])|\d{6,}", q):
        return []      # a ZIP code search wants a place, which Wikipedia can't give
    if answers.weather_query(q):
        return []      # "Denver weather" found Broncos seasons; the forecast box answers it
    # Questions are searched by their topic words ("what is the biggest dinosaur" -> "biggest dinosaur"),
    # since every word must appear in a Wikipedia match.
    sq = answers.define_word(q) or " ".join(t for t in re.findall(r"[\w'.-]+", q.lower()) if t not in _TOPIC_STOP) or q
    params = {"action": "query", "list": "search", "srsearch": sq, "format": "json",
              "srlimit": k + 4, "sroffset": (page - 1) * k, "srprop": "snippet"}
    res = _wiki_get(base + "?" + urllib.parse.urlencode(params)).get("query", {}).get("search", []) or []
    if not res and len(words) > 1:
        params["srsearch"] = " OR ".join(words)
        res = _wiki_get(base + "?" + urllib.parse.urlencode(params)).get("query", {}).get("search", []) or []
    out = []
    for r in res:
        snip = strip_tags(r.get("snippet", ""))
        if not relevant(words, r["title"], snip):
            continue
        if len(out) >= k:
            break
        # An article that only mentions the topic is kept as a fallback, used only when there's little else.
        out.append({"title": r["title"], "url": f"https://{host}/wiki/" + urllib.parse.quote(r["title"].replace(" ", "_")),
                    "snippet": snip + "...", "weak": not wiki_title_fits(q, r["title"]) or (bool(out) and name_only(q, r["title"])) or media_clash(q, r["title"], snip)
                             or answers.why_title_clash(q, r["title"])})
    return out


_LIST_OF = re.compile(r"(?i)(list|lists|index|outline|glossary|timeline) of\b")   # "List of ...", "Outline of ..." pages


def wiki_title_fits(q, title):
    """An article has to be about the search, not just mention it: "Campfire songs" is not an answer to
    "how do I build a campfire", and "List of Marvel Comics characters: B" isn't one to "how to draw like Marvel comics"."""
    words = topic_words(howto.topic(q)) if howto.is_howto(q) else topic_words(q)
    if not words:
        return True
    if _LIST_OF.match(title) and match_strength(words, title) < 1:
        return False
    if not howto.is_howto(q):
        return True
    tw = topic_words(re.sub(r"\(.*?\)", "", title))
    extra = [w for w in tw if match_strength([w], " ".join(words)) < 1]
    got = match_strength(words, title)
    if len(words) == 1:
        # "Campfire songs" is a different subject from "campfire"; "Bowline knot" is the same one.
        return got >= 1 and all(w in _SAME_SUBJECT for w in extra)
    return (got >= 0.5 and not extra) or (got >= 0.6 and len(extra) <= 1) or (got >= 1 and len(extra) <= 2)


def list_mismatch(q, title):
    words = topic_words(howto.topic(q)) if howto.is_howto(q) else topic_words(q)
    return bool(words) and bool(_LIST_OF.match(title or "")) and match_strength(words, title) < 1


_SAME_SUBJECT = {"knot", "method", "technique", "process", "recipe", "cooking", "procedure", "skill", "craft", "design", "construction", "basics"}


_ASKING = re.compile(r"(?i)^\s*(when|what|whats|what's|who|whos|who's|where|why|which|is|are|was|were|do|does|did|can|how (many|much|long|old|big|far|tall|high|deep))\b")


def name_only(q, title):
    """For a short question, an article whose title adds other names ("Tacko Fall", "Fall of Constantinople",
    "The Fall (band)" for "when is fall?") is about something else that happens to share the word."""
    if not _ASKING.match(q or "") or howto.is_howto(q):
        return False
    words = topic_words(q)
    if not words or len(words) > 3:
        return False
    if match_strength(words, title) <= 0:
        return False     # "Autumn" for "when is fall?" is the search's own match, not a name clash
    tw = topic_words(title.replace("(", " ").replace(")", " "))
    extra = [w for w in tw if match_strength([w], " ".join(words)) < 1]
    return bool(extra) or bool(re.match(r"(?i)the\s", title) and not re.search(r"(?i)\bthe\b", q))


_MEDIA_KINDS = (r"song|single|album|ep|film|movie|band|novel|play|musical|tv series|series|miniseries|episode|video game|game|"
                r"comics?|manga|anime|soundtrack|opera|poem|painting|magazine|newspaper|podcast")
_MEDIA_PAREN = re.compile(rf"(?i)\((?:[^()]*\s)?({_MEDIA_KINDS})\)\s*$")


_MEDIA_LEAD = re.compile(rf"(?i)^[^.]{{0,90}}?\b(?:is|was|are|were) (?:a|an|the) (?:[\w'’-]+ ){{0,4}}?({_MEDIA_KINDS})\b(?: (?:by|from|released|written|directed|recorded|starring)\b|,)")


_ORG_SIGN = re.compile(r"(?i)\b(?:the|a|an) (?:[\w'’-]+ ){0,4}?(?:team|club|franchise|company|corporation|band|record label|airline|brand)\b"
                       r"|\b(?:F\.?C|S\.?C|A\.?F\.?C|Inc|Ltd|LLC)\b")


def renamed_clash(q, title, snippet=""):
    """For a question, a team, club, band or company whose own name shares no word with the search and that only
    matched through an old or other name: "Gotham FC" ("known as Sky Blue FC") for "why is the sky blue"."""
    if not _ASKING.match(q or "") or howto.is_howto(q):
        return False
    words = topic_words(q)
    if not words or match_strength(words, title or "") > 0:
        return False
    snip = re.sub(r"\s+", " ", strip_tags(snippet or ""))
    return bool(re.search(r"(?i)\b(?:known as|formerly|renamed|founded as|previously called|originally called)\b", snip)
                and _ORG_SIGN.search((title or "") + " . " + snip))


def media_clash(q, title, snippet=""):
    """A question that doesn't ask about a song, film, band... isn't answered by an article that Wikipedia itself
    labels as one: "We Didn't Start the Fire (Fall Out Boy song)" for "when did fall start this year?".
    Wikipedia uses the bracket to tell same-named things apart, so it's a reliable sign of a different subject."""
    if howto.is_howto(q):
        return False
    if renamed_clash(q, title, snippet):
        return True
    m = _MEDIA_PAREN.search(title or "")
    tq = translate.parse_query(q or "")
    if m and tq and tq[0] and tq[1]:
        return True            # "hello in spanish" is a translation, never a search for "Hello (Adele song)"
    if not _ASKING.match(q or ""):
        # Not a question ("thank you in latvian"): a song/film/album page still doesn't fit when its own name
        # has words the search never used ("Thank God (Travis Scott song)"). A search for the
        # name itself ("thriller", "frozen") keeps its album or film.
        if not m:
            return False
        base = topic_words(title[:m.start()])
        qw = set(topic_words(q or ""))
        if not base or all(match_strength([w], " ".join(qw)) >= 1 for w in base) \
                or all(match_strength([w], " ".join(base)) >= 1 for w in qw):
            return False       # "harry potter" still keeps "Harry Potter and the Philosopher's Stone (film)"
    if not m:
        # No bracket ("Sky Blue Sky" for "why is the sky blue"), but the article opens by saying what it is:
        # "Sky Blue Sky is the sixth studio album by the American rock band Wilco".
        lead = re.sub(r"\s+", " ", strip_tags(snippet or "")).strip(" .…")
        m = _MEDIA_LEAD.search(lead) if lead else None
    if not m:
        return False
    kind = m.group(1).lower()
    asked = re.sub(r"(?i)\b(songs?|singles?|albums?|films?|movies?|bands?|novels?|books?|shows?|series|episodes?|games?|comics?|"
                   r"characters?|lyrics|sing|sang|sung|singers?|wrote|written|author|directed|director|starred|cast|actors?|played|plays|music|"
                   r"record(?:ed)?|releas(?:e|ed)|came out|come out|premiered?|aired|published|painted|painter|chart\w*|episodes?)\b", "MEDIA", q or "")
    return "MEDIA" not in asked and not re.search(rf"(?i)\b{re.escape(kind)}", q or "")


def wiki_weak(q, url, first=False, snippet=""):
    """Weak Wikipedia match for this search (shared by every source that returns a Wikipedia page)."""
    if "wikipedia.org/wiki/" not in url:
        return False
    title = urllib.parse.unquote(url.split("/wiki/", 1)[1].split("#")[0]).replace("_", " ")
    return media_clash(q, title, snippet) or answers.why_title_clash(q, title) or (not first and name_only(q, title))


_ORG_OR_WORK = re.compile(rf"(?i)^[^.]{{0,120}}?\b(?:is|was|are|were) (?:a|an|the) (?:[\w'’-]+ ){{0,5}}?(?:{_MEDIA_KINDS}|team|club|"
                          r"franchise|company|corporation|brand|organi[sz]ation|label|newspaper|magazine|website|restaurant|airline)\b")


def panel_clash(q, w):
    """For a question, a side-panel article that only matches through another name (a redirect or a mention:
    "Gotham FC", once "Sky Blue FC", for "why is the sky blue?") and opens by saying it's a team, company,
    album, song... is about something else."""
    if not w or not _ASKING.match(q or ""):
        return False
    words = topic_words(q)
    if not words or match_strength(words, w.get("title", "")) > 0:
        return False
    return bool(_ORG_OR_WORK.search(re.sub(r"\s+", " ", w.get("extract", ""))))


# "what happened at aew brawl out?": a question about an event, often by a name fans gave it.
EVENT_Q = re.compile(r"(?i)^\s*(?:what|whats|what's|what\s+all)\s+(?:happened|went\s+down|went\s+on)\s+(?:at|in|during|on|with)\s+(?:the\s+)?(.{3,60}?)\s*\??\s*$")
# "when is wrestlemania?", "when is the next olympics", "when does comic-con start"
WHEN_SERIES_Q = re.compile(r"(?i)^\s*when\s+(?:is|are|does|do|will)\s+(?:the\s+)?(?:next\s+)?(.{3,60}?)(?:\s+(?:happening|held|start|begin|take\s+place|this\s+year|next\s+year))?\s*\??\s*$")


def wiki_phrase_article(event):
    """The Wikipedia article that quotes an event's nickname, for when no article is named that way:
    "aew brawl out" -> the "Brawl Out" phrase, searched with "aew" -> All Out (2022). Wikipedia's own
    phrase search, so the article really contains those words in that order. Returns {title, url, snippet} or None."""
    toks = [t for t in re.findall(r"[\w'&.-]+", event.lower()) if t not in ("the", "a", "an")]
    base = os.environ.get("WIKIPEDIA_URL", "https://en.wikipedia.org/w/api.php")
    for i in range(0, max(1, len(toks) - 1)):
        phrase, rest = toks[i:], toks[:i]
        if len(phrase) < 2:
            break
        sq = '"' + " ".join(phrase) + '"' + (" " + " ".join(rest) if rest else "")
        res = _get_json(base + "?" + urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": sq, "srlimit": 3,
                                                               "srprop": "snippet", "format": "json"})).get("query", {}).get("search", []) or []
        res = [r for r in res if not re.search(r"(?i)\b(disambiguation|list of)\b", r.get("title", ""))]
        if res:
            t = res[0]["title"]
            return {"title": t, "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(t.replace(" ", "_")),
                    "snippet": strip_tags(res[0].get("snippet", "")), "nickname": " ".join(phrase)}
    return None


def panel_for(q, title, band, cfg, filt, quoted=False):
    """The Wikipedia side panel for an article, with a few Wikidata facts, or None."""
    lang = "simple" if band == "k5" else "en"
    try:
        wiki = cached_call("wikisum", media.wiki_summary, (title, lang, UA), 86400)
    except Exception:
        return None
    if not wiki or (filt and blocked_word(wiki["extract"], cfg["blocked_keywords"], cfg["protected_terms"])):
        return None
    if not quoted and (panel_clash(q, wiki) or media_clash(q, wiki.get("title", ""), wiki.get("extract", ""))
                       or answers.why_title_clash(q, wiki.get("title", ""))):
        return None
    try:
        facts = answers.wikidata_facts(answers.wikidata_id(title, lang, UA), UA)
        if filt:
            facts = [f for f in facts if not blocked_word(f[1], cfg["blocked_keywords"], cfg["protected_terms"])]
        wiki = {**wiki, "facts": facts}
    except Exception:
        pass
    if EVENT_Q.match(q or "") and any(l == "Type" and v == "human" for l, v, *_ in wiki.get("facts") or []):
        return None        # "what happened at <event>" asks about the event, not one of the people in it
    return wiki


def spelling_doubt(q, sug, results):
    """Only offer "Did you mean" when the search really looks misspelled: the words it would change
    don't turn up in the results, and the results don't already match the search well."""
    words = topic_words(q)
    changed = [w for w in re.findall(r"[a-z0-9']+", q.lower()) if w not in set(re.findall(r"[a-z0-9']+", sug.lower()))]
    if not changed:
        return False
    text = " ".join(f"{r.get('title', '')} {r.get('snippet', '')}" for r in results[:8]).lower()
    seen = set(re.findall(r"[a-z0-9']+", text))
    if all(w in seen for w in changed):
        return False
    good = sum(1 for r in results[:6] if match_strength(words, r.get("title", ""), r.get("snippet", "")) >= 0.99)
    return good < 3


def src_loc(q, page, n, safe, band, region=""):
    base = os.environ.get("LOC_URL", "https://www.loc.gov/search/")
    params = {"q": q, "fo": "json", "c": 3, "sp": page, "at": "results"}
    res = media.loc_json(base + "?" + urllib.parse.urlencode(params), UA).get("results", []) or []
    out = []
    for r in res:
        desc = r.get("description") or ""
        if isinstance(desc, list):
            desc = " ".join(desc)
        out.append({"title": r.get("title", ""), "url": r.get("url") or r.get("id", ""), "snippet": desc[:240]})
    return out


def _load_school_index(cfg):
    entries = []
    try:
        entries = json.loads(SCHOOL_INDEX_PATH.read_text())
    except (OSError, ValueError):
        pass
    for line in cfg.get("school_index_extra", []):
        parts = [p.strip() for p in line.split("|")]
        if len(parts) >= 3 and parts[0].startswith(("http://", "https://")):
            entries.append({"url": parts[0], "title": parts[1], "description": "Added by your school.",
                            "keywords": [k.strip() for k in parts[2].split(",") if k.strip()],
                            "bands": [b.strip() for b in parts[3].split(",")] if len(parts) > 3 and parts[3] else BANDS})
    return entries


STOP = set("a an the of in on and or to for is are was what how why who when where does do with by from about".split())


def src_school_index(q, page, n, safe, band, cfg=None):
    """The school's curated index of trusted sites. Matches on topic keywords."""
    if page > 1:
        return []
    words = [w for w in re.findall(r"[a-z0-9]+", q.lower()) if w not in STOP]
    ql = " " + " ".join(words) + " "
    # Numbers (ZIP codes, model numbers) or local and shopping words mean the visitor wants a place
    # or a thing, not another site's search page.
    generic_skip = bool(re.search(r"\d{3,}", q)) or bool(set(words) & {
        "weather", "forecast", "near", "open", "hours", "restaurant", "restaurants", "pizza", "food", "buy", "price",
        "store", "shop", "tickets", "directions", "login", "sign"})
    scored = []
    for ent in _load_school_index(cfg or load_config()):
        if band not in ent.get("bands", BANDS):
            continue
        score = 0
        for kw in ent.get("keywords", []):
            kwl = kw.lower()
            if (" " + kwl + " ") in ql:
                score += 3 * len(kwl.split())
            elif any(w == kwl or (len(w) > 3 and kwl.startswith(w)) for w in words):
                score += 1
        if score >= 3:
            if ent.get("search_url") and (generic_skip or score < 6):
                continue          # a link to another site's search page only for a clear school-topic question
            url = ent["search_url"].replace("{q}", urllib.parse.quote_plus(q)) if ent.get("search_url") else ent["url"]
            title = f'{ent["title"]}: results for "{q}"' if ent.get("search_url") else ent["title"]
            r = {"title": title, "url": url, "snippet": ent.get("description", "")}
            if ent.get("search_url"):
                r["generated"] = True
            scored.append((score, r))
    scored.sort(key=lambda x: -x[0])
    return [r for _, r in scored[:3]]


DEMO_RESULTS = [
    {"title": "Photosynthesis | National Geographic Education", "url": "https://education.nationalgeographic.org/resource/photosynthesis/",
     "snippet": "Plants use sunlight, water, and carbon dioxide to create oxygen and energy in the form of sugar."},
    {"title": "Photosynthesis - Wikipedia", "url": "https://en.wikipedia.org/wiki/Photosynthesis",
     "snippet": "Photosynthesis is a biological process by which plants, algae and some bacteria convert light energy into chemical energy."},
    {"title": "Free casino spins photosynthesis bonus", "url": "https://spammy-casino.example/bonus",
     "snippet": "This demo result is on the starter block list, so the school filter removes it."},
]


def src_demo(q, page, n, safe, band, region=""):
    return [dict(r) for r in DEMO_RESULTS] if page == 1 else []


def src_learn(q, page, n, safe, band, region=""):
    """Wysp's own index of trusted learning sites, built by learnindex.py (WyspBot)."""
    return learnindex.search(q, n, page)


def src_marginalia(q, page, n, safe, band, region=""):
    """Marginalia Search, an independent index of the small, non-commercial web (results under CC BY-NC-SA 4.0)."""
    return osrc.web_marginalia(q, page, n, safe, optional_key("marginalia"), UA)


def src_wiby(q, page, n, safe, band, region=""):
    """Wiby, a hand-built index of the hobbyist "classic" web (terms: link back to wiby.me with the results)."""
    return osrc.web_wiby(q, page, safe, UA)[:n]


def src_cookbook(q, page, n, safe, band, region=""):
    """Free recipes from the Wikibooks Cookbook (CC BY-SA), so recipe searches have real recipe pages with
    Brave off and Marginalia resting."""
    return osrc.cookbook(q, page, UA)


def src_pdfs(q, page, n, safe, band, region=""):
    """For filetype:pdf without a big web index: free full-text PDFs from ERIC (education reports, lesson
    guides) and open-access journals in DOAJ. Each link goes straight to the PDF."""
    plain = " ".join(re.sub(r"\b(site|filetype):\S+", " ", q).split())
    out = []
    for fn in (osrc.eric, osrc.doaj):
        try:
            for r in fn(plain, page, UA):
                pdf = r.get("pdf") or ""
                if pdf.lower().split("?")[0].endswith(".pdf"):
                    out.append({"title": r["title"], "url": pdf, "snippet": (r.get("abstract") or r.get("source") or "")[:300]})
        except Exception:
            continue
    return out[:n]


SOURCES = {"official": src_official, "school_index": src_school_index, "learn": src_learn, "wikipedia": src_wikipedia, "loc": src_loc,
           "mojeek": src_mojeek, "brave": src_brave, "searxng": src_searxng, "marginalia": src_marginalia, "wiby": src_wiby, "pdfs": src_pdfs, "cookbook": src_cookbook, "demo": src_demo}


WHEN_BRAVE = {"day": "pd", "week": "pw", "month": "pm", "year": "py"}
