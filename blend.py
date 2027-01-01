"""blended_search(): asks the chosen sources at once, merges what they return, and ranks the mix.
Also search operators (site:, filetype:, quotes), Wikipedia meanings, and the Wysp index growth list.
"""
from collections import OrderedDict
import concurrent.futures as cf
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import answers
import howto
import intents
import learnindex
import quick
import speed
from core import (
    BUSY, DEFAULT_CONFIG, NotConfigured, SOURCE_CACHE_MAX, TIMEOUT, TOOL_WORDS, _get_json, _local_pool, _pool,
    cached_call, error_reason, speed_name,
)
from guard import PAID_SOURCES, _req, held_back
from ranking import (
    business_factor, business_words, drop_near_duplicates, entity_factor, freshness, general_factor,
    general_words, intent_factor, is_newsy, match_strength, page_intent, phrase_boost, quality,
    reading_factor, relevant, result_age_days, site_variety, syn_only, topic_words,
)
from websources import (
    EVENT_Q, SOURCES, _MEDIA_PAREN, list_mismatch, media_clash, src_school_index, wiki_phrase_article,
    wiki_weak,
)


# ---------------------------------------------------------------- blending ----

def norm_url(u):
    """A key that treats trivially different URLs as the same page."""
    s = urllib.parse.urlsplit(u.strip())
    host = (s.hostname or "").lower()
    host = re.sub(r"^(www\.|m\.)", "", host)
    host = host.replace(".m.wikipedia.org", ".wikipedia.org")
    path = re.sub(r"/+$", "", s.path) or "/"
    # The same article in its phone (AMP) or printer version.
    path = re.sub(r"(/amp|/print|\.amp)(?=/|\.html?$|$)|^/amp(?=/)", "", path, flags=re.I) or "/"
    query = "&".join(sorted(p for p in s.query.split("&") if p and not re.match(r"(utm_|fbclid|gclid|ref=|amp(=|$)|output=amp|print(=|$)|view=print)", p, re.I)))
    return f"{host}{urllib.parse.unquote(path)}?{query}"


QUIET_SOURCES = {"marginalia", "wiby", "pdfs", "cookbook", "The Met", "loc", "Library of Congress", "iNaturalist", "V&A Museum", "Wellcome Collection", "Science Museum Group",
                 "Wikimedia Commons", "Radio Browser", "Crossref", "DOAJ", "Europe PMC", "ERIC", "Wikisource", "Wikijunior", "GDELT"}


def osw(cfg, name):
    """Is one of the no-sign-up sources switched on? (All are on unless switched off in admin.)"""
    return (cfg.get("open_sources") or {}).get(name, True)


# Growing the Wysp index from what people are shown. Only the page
# address is written down: never the search words, never who searched. Only
# results from sources whose terms allow it; Brave's and Mojeek's API terms
# forbid using their results to build an index, so a page only they found is
# never added. WyspBot visits each page later (see learnindex.crawl_suggested).
INDEXABLE_SOURCES = {"wikipedia", "searxng", "loc", "school_index"}
SUGGEST_MAX_LINES = 20000           # the waiting list stops growing here until WyspBot catches up
_suggest_lock, _suggest_seen = threading.Lock(), OrderedDict()


def suggest_for_index(results, cfg):
    if not cfg.get("grow_index", True):
        return
    urls = [r["url"] for r in results
            if set(r.get("sources", [])) & INDEXABLE_SOURCES and r["url"].startswith(("http://", "https://")) and len(r["url"]) < 500]
    with _suggest_lock:
        fresh = [u for u in urls if u not in _suggest_seen]
        for u in fresh:
            _suggest_seen[u] = 1
        while len(_suggest_seen) > 50000:
            _suggest_seen.popitem(last=False)
        if not fresh:
            return
        try:
            path = learnindex.SUGGEST_PATH
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.exists() and path.stat().st_size > SUGGEST_MAX_LINES * 120:
                return
            with path.open("a") as f:
                f.write("".join(u + "\n" for u in fresh))
        except OSError:
            pass


LOOSE_SOURCES = {"learn", "searxng", "loc", "wiby", "pdfs", "marginalia"}   # small or loose indexes: keep only results about the search

# "how to tie a tie" pulled in the Bow Tie Nebula and tongue-tie pages from small indexes.
_HOWTO_CUE = re.compile(r"\b(how|guide|guides|step|steps|tutorial|instructions?|recipes?|tips|diy|ways?|easy|make|making|learn|lesson|basics)\b", re.I)


_HOWTO_FILLER = {"easy", "best", "simple", "quick", "homemade", "classic", "perfect", "good", "great", "recipe", "recipes"}


def howto_fits(q, words, title, snippet=""):
    """A loose-index page for a how-to search must name every topic word AND read like a guide."""
    words = [w for w in (topic_words(howto.topic(q)) or words) if w not in _HOWTO_FILLER] or words   # "banana bread recipe" -> banana, bread
    if match_strength(words, title, snippet, syn=True) < (1.0 if len(set(words)) <= 2 else 0.67):
        return False
    text = f"{title} {snippet}"
    if len(words) != len(set(words)):        # "tie a tie": the word has to show up twice
        w = words[0]
        if len(re.findall(rf"\b{re.escape(w)}", text, re.I)) < 2:
            return False
    return bool(_HOWTO_CUE.search(text))


_TITLE_JUNK = re.compile(r"(?<=[a-z0-9).])(?:Lock|\s+Lock\s*\(\s*\)|An official website of the United States government.*)$")


def clean_title(t):
    """Titles scraped from .gov pages can end with the padlock banner's word ("MedlinePlus: BreadsLock")."""
    return _TITLE_JUNK.sub("", t or "").strip()
WHEN_LABEL = {"day": "Past day", "week": "Past week", "month": "Past month", "year": "Past year"}
DATED_SOURCES = ("brave", "searxng")              # the sources that can limit results by date
OPERATOR_SOURCES = ("brave", "searxng", "mojeek", "marginalia")  # the web indexes that understand site: and filetype:


def parse_ops(q):
    """Search tools typed into the box: "exact words", -leave-out, site:nasa.gov and filetype:pdf."""
    phrases = [p.lower() for p in re.findall(r'"([^"]{2,80})"', q)]
    excludes = [w.lower() for w in re.findall(r'(?:^|\s)-([\w\'.]{2,40})', q)]
    site = (re.search(r'\bsite:([a-z0-9.-]+\.[a-z]{2,})', q, re.I) or [None, ""])[1].lower().removeprefix("www.")
    ftype = (re.search(r'\bfiletype:([a-z0-9]{2,5})\b', q, re.I) or [None, ""])[1].lower()
    plain = re.sub(r'\b(site|filetype):\S+', " ", q)
    plain = re.sub(r'(?:^|\s)-[\w\'.]{2,40}', " ", plain).replace('"', " ")
    return {"phrases": phrases, "excludes": excludes, "site": site, "filetype": ftype, "plain": " ".join(plain.split()),
            "any": bool(phrases or excludes or site or ftype)}


def ops_keep(r, ops):
    """Does a result honor the search tools? Checked here too, so every source follows them."""
    url = r.get("url", "")
    host = re.sub(r"^www\.", "", (urllib.parse.urlsplit(url).hostname or "").lower())
    if ops["site"] and not (host == ops["site"] or host.endswith("." + ops["site"])):
        return False
    if ops["filetype"] and not urllib.parse.urlsplit(url).path.lower().endswith("." + ops["filetype"]):
        return False
    text = (r.get("title", "") + " " + r.get("snippet", "") + " " + url).lower()
    if any(re.search(r"\b" + re.escape(x) + r"\b", text) for x in ops["excludes"]):
        return False
    srcs = set(r.get("sources") or [])
    if ops["phrases"] and (ops.get("strict_phrases") or not (srcs & set(OPERATOR_SOURCES))):
        # our own lists don't understand quotes, so their results must show the exact words. Punctuation doesn't
        # count: "To be, or not to be" has the words of "to be or not to be".
        flat = _flat(text)
        if not all(_flat(p) in flat for p in ops["phrases"]):
            return False
    return True


def _flat(t):
    return " " + " ".join(re.sub(r"[^\w\s]", " ", (t or "").lower().replace("'", "").replace("’", "")).split()) + " "


# ------------------------------------------------- meaning from Wikipedia ----
# Wikipedia's editors already record what words mean: redirects ("WWII" is "World War II",
# "fall season" is "Autumn") and disambiguation pages ("Mercury" is a planet, an element, a god...).
# Wysp reads those, with Wikidata's short descriptions, to widen and sharpen a search. No AI.

def wiki_meaning(phrase):
    """{"alias": canonical title when the phrase redirects elsewhere, "senses": {word: [titles]} for
    words whose Wikipedia page is a disambiguation page, "desc": short description}."""
    base = os.environ.get("WIKIPEDIA_URL", "https://en.wikipedia.org/w/api.php")
    words = phrase.split()
    titles = [phrase] + ([w for w in words if len(w) > 2][:3] if len(words) > 1 else [])
    # Multi-word names inside a longer search ("sea turtles" in "sea turtles hatching")
    # are looked up in the same call; the ones Wikipedia has an article for are treated as phrases.
    grams = [" ".join(words[i:i + n]) for n in (3, 2) for i in range(len(words) - n + 1) if n < len(words)]
    titles += [g for g in grams if g not in titles]
    data = _get_json(base + "?" + urllib.parse.urlencode({
        "action": "query", "titles": "|".join(titles), "redirects": 1, "prop": "pageprops|description",
        "ppprop": "disambiguation|wikibase_item", "format": "json", "formatversion": 2}))
    qd = data.get("query", {}) or {}
    pages = qd.get("pages") or []
    if isinstance(pages, dict):
        pages = list(pages.values())
    norm = {x.get("from", "").lower(): x.get("to", "") for x in qd.get("normalized") or []}
    redir = {x.get("from", ""): x.get("to", "") for x in qd.get("redirects") or []}
    def final(t):
        t = norm.get(t.lower(), t[:1].upper() + t[1:])     # Wikipedia capitalizes the first letter
        return redir.get(t, t)
    by_title = {p.get("title", ""): p for p in pages if not p.get("missing") and not p.get("invalid")}
    out = {"alias": "", "senses": {}, "desc": "", "entities": [g for g in grams if (lambda p: p and "disambiguation" not in (p.get("pageprops") or {}))(by_title.get(final(g)))]}
    main_t = final(phrase)
    main = by_title.get(main_t)
    if main and "disambiguation" not in (main.get("pageprops") or {}):
        out["desc"] = main.get("description", "")
        if main_t.lower() != phrase.lower() and set(topic_words(main_t)) != set(topic_words(phrase)):
            out["alias"] = main_t
    amb = [t for t in titles if (by_title.get(final(t)) or {}).get("pageprops", {}).get("disambiguation") is not None
           and "disambiguation" in (by_title.get(final(t)) or {}).get("pageprops", {})]
    for t in amb[:2]:
        links = _get_json(base + "?" + urllib.parse.urlencode({
            "action": "query", "titles": final(t), "prop": "links", "plnamespace": 0, "pllimit": 200,
            "format": "json", "formatversion": 2})).get("query", {}).get("pages") or []
        if isinstance(links, dict):
            links = list(links.values())
        out["senses"][t.lower()] = [l.get("title", "") for p in links for l in (p.get("links") or [])][:200]
    return out


def pick_sense(q, meaning):
    """For an ambiguous word, the Wikipedia article whose own name shares another word of the search:
    "mercury planet" picks "Mercury (planet)". Returns (word, title) or ("", "")."""
    words = topic_words(q)
    for w, titles in (meaning or {}).get("senses", {}).items():
        others = [x for x in words if x != w and match_strength([x], w) < 1]
        if not others:
            continue
        best, score = "", 0
        for t in titles:
            if not re.match(re.escape(w) + r"\b", t.lower()):
                continue
            sc = match_strength(others, t)
            if sc > score:
                best, score = t, sc
        if best:
            return w, best
    return "", ""


def search_meaning(q, cfg, ops):
    """Start looking up the search's meaning (cached for a week), or None when it can't help."""
    if not osw(cfg, "wikimeaning") or ops["site"] or ops["filetype"] or ops["phrases"]:
        return None
    words = topic_words(howto.topic(q) if howto.is_howto(q) else q)
    if not words or len(words) > 4:
        return None
    return _pool.submit(cached_call, "meaning2", wiki_meaning, (" ".join(words),), 7 * 86400)


SOURCE_ERRORS = {}    # the latest error from each source (no search words), for the test report


FREE_FIRST_WAIT = 0.8      # seconds the free sources get to show they've found enough before Brave/Mojeek are asked


def paid_skip(q):
    """True for searches a built-in tool answers (maths, units, money, time, weather, timers, definitions)."""
    bare = " ".join((q or "").lower().split()).rstrip("?")
    try:
        if quick.tool_query(q) or quick.currency_query(q) or quick.time_query(q) or quick.sun_query(q):
            return True
        if answers.calculate(q) or answers.convert_parts(q) or answers.convert(q) or answers.weather_query(q):
            return True
        if any(bare in v for v in TOOL_WORDS.values()):
            return True
        if re.match(r"(?i)^(?:define|definition of|meaning of|what does \w+ mean)\b", bare):
            return True
    except Exception:
        return False
    return False


def free_enough(q, ops, lists, names, n):
    """True when the free sources' answers already hold a full first page of good, varied pages:
    at least n pages that name every search word, from at least 6 different sites."""
    words = topic_words(ops["plain"] or q)
    if not words or ops["phrases"]:
        return False
    hosts, good = set(), 0
    for name, results in zip(names, lists):
        for r in results or []:
            if r.get("weak") or match_strength(words, r.get("title", ""), r.get("snippet", "")) < 1:
                continue
            good += 1
            hosts.add(re.sub(r"^www\.", "", (urllib.parse.urlsplit(r.get("url", "")).hostname or "").lower()))
    return good >= n and len(hosts) >= 6


def blended_search(q, page, cfg, safe, band, paid=True, region="", when=""):
    """Ask every enabled source at once, then merge with weighted reciprocal-rank fusion."""
    n = int(cfg["results_per_page"])
    names = ["official"] + [s for s in cfg["sources"] if s in SOURCES and s != "official" and (paid or s not in PAID_SOURCES)
                            and not (s == "brave" and "all" not in cfg.get("brave_tabs", DEFAULT_CONFIG["brave_tabs"]))]
    ops = parse_ops(q)
    _req.tools_note = ""
    if when:
        dated = [s for s in names if s in DATED_SOURCES]
        if dated:
            names = dated
        else:
            when = ""
            _req.tools_note = "Date filters need Brave or SearXNG, which aren't on right now, so these results aren't limited by date."
    if ops["site"] or ops["filetype"]:
        web = [s for s in names if s in OPERATOR_SOURCES]
        wiki_ok = ops["site"].endswith("wikipedia.org") and not ops["filetype"]
        names = web + (["wikipedia"] if wiki_ok and "wikipedia" in names else [])
        if ops["filetype"] == "pdf" and not ops["site"]:
            names.append("pdfs")       # free full-text PDFs, so filetype:pdf works with Brave off
        if not names:
            _req.tools_note = "site: and filetype: need Brave, Mojeek or SearXNG, which aren't on right now."
            return [], [], []
    if page == 1 and not ops["any"] and page_intent(q) == "recipe":
        names.append("cookbook")
    qn = " ".join(q.lower().split())
    meaning_f = search_meaning(q, cfg, ops)
    futures = {}
    # Brave and Mojeek are only asked when they can add something.
    # Searches a built-in tool answers don't use them, and when the free sources already found plenty of
    # good pages for the first page, they aren't asked either.
    paid_names = [x for x in names if x in PAID_SOURCES]
    if paid_names and page == 1 and paid_skip(q):
        names = [x for x in names if x not in PAID_SOURCES]
        held_back["smart"] = held_back.get("smart", 0) + 1
        paid_names = []
    late_paid = paid_names if page == 1 and not ops["any"] and not when else []
    for name in names:
        if name in late_paid:
            continue
        ttl = 86400 if name == "loc" else min(int(cfg.get("cache_seconds", 0)), SOURCE_CACHE_MAX.get(name, 10 ** 9))
        sq = qn if name in OPERATOR_SOURCES or name == "wikipedia" else " ".join(ops["plain"].lower().split()) or qn
        if name == "school_index":
            futures[_local_pool.submit(src_school_index, ops["plain"] or q, page, n, safe, band, cfg)] = name
        elif name in DATED_SOURCES:
            futures[_pool.submit(cached_call, name, SOURCES[name], (sq, page, n, safe, band, region, when), ttl)] = name
        else:
            pool = _local_pool if name == "learn" else _pool
            futures[pool.submit(cached_call, name, SOURCES[name], (sq, page, n, safe, band, region), ttl)] = name
    if late_paid:
        t0 = time.time()
        free_done, _ = cf.wait(futures, timeout=FREE_FIRST_WAIT)
        if free_enough(q, ops, [f.result() for f in free_done if not f.exception()], [futures[f] for f in free_done if not f.exception()], n):
            held_back["smart"] = held_back.get("smart", 0) + 1
        else:
            for name in late_paid:
                ttl = min(int(cfg.get("cache_seconds", 0)), SOURCE_CACHE_MAX.get(name, 10 ** 9))
                sq = qn if name in OPERATOR_SOURCES else " ".join(ops["plain"].lower().split()) or qn
                futures[_pool.submit(cached_call, name, SOURCES[name], (sq, page, n, safe, band, region), ttl)] = name
            done, not_done = cf.wait(futures, timeout=TIMEOUT + 0.5)      # Brave/Mojeek get their usual time
        if not any(n_ in late_paid for n_ in futures.values()):
            done, not_done = cf.wait(futures, timeout=max(0.5, TIMEOUT + 0.5 - (time.time() - t0)))
    else:
        done, not_done = cf.wait(futures, timeout=TIMEOUT + 0.5)
    # A slow source keeps running in the background and fills the cache for next time.
    # Library of Congress is slow and rate-limited, so it's skipped quietly, never shown as "didn't answer".
    failed = [futures[f] for f in not_done if futures[f] not in QUIET_SOURCES]
    _req.quiet_failed = [futures[f] for f in not_done if futures[f] in QUIET_SOURCES]   # for the search tests only
    for f in not_done:
        if f.cancel():       # still in line for a free thread: not the source's fault, and nobody needs it now
            SOURCE_ERRORS[futures[f]] = BUSY
            continue
        SOURCE_ERRORS[futures[f]] = f"slower than {TIMEOUT:g} s"
        speed.over_limit(speed_name(futures[f]))
    per_source = {}
    for f in done:
        name = futures[f]
        try:
            per_source[name] = f.result()
        except NotConfigured:
            failed.append(name)
        except Exception as ex:
            SOURCE_ERRORS[name] = error_reason(ex)
            if name not in QUIET_SOURCES:
                failed.append(name)
            else:
                _req.quiet_failed.append(name)

    meaning = {}
    if meaning_f is not None:
        try:
            meaning = meaning_f.result(timeout=0.8) or {}
        except Exception:
            meaning = {}
    _req.meaning = meaning
    alias = meaning.get("alias", "")
    alias_words = topic_words(alias) if alias else []
    sense_word, sense = pick_sense(q, meaning)
    if alias and "learn" in per_source and page == 1:
        # "wwii facts" also finds pages that say "World War II".
        try:
            have = {norm_url(r["url"]) for r in per_source["learn"]}
            per_source["learn"] += [r for r in learnindex.search(alias, n) if norm_url(r["url"]) not in have]
        except Exception:
            pass
    if sense and "wikipedia" in per_source:
        # "mercury planet": the planet's article leads, the other Mercurys are only fallbacks.
        wl = per_source["wikipedia"]
        for r in wl:
            t = r.get("title", "")
            if re.match(re.escape(sense_word) + r"\b", t.lower()) and t != sense and "(" in t + sense:
                r["weak"] = True
        if not any(r.get("title") == sense for r in wl):
            host = "simple.wikipedia.org" if band == "k5" else "en.wikipedia.org"
            if host == "en.wikipedia.org":
                wl.insert(0, {"title": sense, "url": "https://en.wikipedia.org/wiki/" + urllib.parse.quote(sense.replace(" ", "_")),
                              "snippet": "Wikipedia article, picked from the meanings of \u201c" + sense_word + "\u201d listed on Wikipedia."})

    ev = EVENT_Q.match(ops["plain"] or q)
    if ev and "wikipedia" in per_source and page == 1 and not ops["any"] and band != "k5":
        ew = topic_words(ev.group(1))
        if ew and not any(match_strength(ew, r.get("title", "")) >= 1 for r in per_source["wikipedia"][:3]):
            # No article is named like the event: look for one that quotes the name ("Brawl Out" is what fans and
            # reporters called the All Out 2022 backstage fight).
            try:
                hit = cached_call("nickname", wiki_phrase_article, (" ".join(ev.group(1).lower().split()),), 86400)
            except Exception:
                hit = None
            if hit:
                per_source["wikipedia"] = [hit] + [r for r in per_source["wikipedia"] if r.get("title") != hit["title"]]
    weights = cfg.get("source_weights", {})
    merged = {}
    words = topic_words(ops["plain"] or q)    # site: and filetype: are instructions, not topic words
    for name, results in per_source.items():
        w = float(weights.get(name, DEFAULT_CONFIG["source_weights"].get(name, 1.0)))
        if name == "wikipedia" and howto.is_howto(q):
            # "gluten free brownies recipe" listed "Free (Zac Brown Band song)" and "Lasagna (disambiguation)"
            hw = topic_words(howto.topic(q)) or words
            results = [r for r in results if not _MEDIA_PAREN.search(r.get("title", "")) and "(disambiguation)" not in r.get("title", "")
                       and match_strength(hw, r.get("title", ""), syn=True) >= 0.5]
            w *= 0.4      # "how do I ..." wants a guide; an encyclopedia article can still show, lower down
        for r in results:
            if r.get("title"):
                r["title"] = clean_title(r["title"])
        if name in LOOSE_SOURCES and howto.is_howto(q) and not ops.get("site"):
            results = [r for r in results if howto_fits(q, words, r.get("title", ""), r.get("snippet", ""))]
        elif name in ("wiby", "marginalia") and 0 < len(set(words)) <= 3:
            # Small outside indexes need the words in the title
            results = [r for r in results if match_strength(words, r.get("title", ""), syn=True) >= 1.0
                       or (alias_words and match_strength(alias_words, r.get("title", ""), syn=True) >= 1.0)]
        elif name in LOOSE_SOURCES:
            # Our own index, SearXNG and the Library of Congress match words anywhere on a page
            # ("sea turtles hatch" for "boil an egg"), so a result has to be about the search.
            results = [r for r in results if relevant(words, r.get("title", ""), r.get("snippet", ""))
                       or (alias_words and relevant(alias_words, r.get("title", ""), r.get("snippet", "")))]
        for rank, r in enumerate(results):
            url = r.get("url", "")
            if not url.startswith(("http://", "https://")):
                continue
            key = norm_url(url)
            score = w / (10 + rank)
            if key in merged:
                m = merged[key]
                m["score"] += score
                m["sources"].append(name)
                m["weak"] = m["weak"] or bool(r.get("weak")) or (name != "wikipedia" and wiki_weak(q, url, snippet=r.get("snippet", ""))) or ("wikipedia.org/wiki/" in url and (
                    media_clash(q, r.get("title", ""), r.get("snippet", "")) or answers.why_title_clash(q, r.get("title", ""))))
                if len(r.get("snippet", "")) > len(m["snippet"]) and name != "school_index":
                    m["snippet"] = r["snippet"]
                if w > m["best_w"]:  # the highest-weight source names the result
                    m.update(title=r.get("title") or m["title"], url=url, best_w=w)
            else:
                merged[key] = {"title": r.get("title") or url, "url": url, "snippet": r.get("snippet", ""), "date": r.get("date", ""),
                               "score": score, "sources": [name], "best_w": w, "generated": bool(r.get("generated")),
                               "weak": bool(r.get("weak")) or (name != "wikipedia" and wiki_weak(q, url, snippet=r.get("snippet", "")))
                                       or ("wikipedia.org/wiki/" in url and (media_clash(q, r.get("title", ""), r.get("snippet", ""))
                                                                            or answers.why_title_clash(q, r.get("title", ""))))}
    trusted = set(cfg.get("trusted_sites") or [])
    demoted = set(cfg.get("demoted_sites") or [])
    drop_near_duplicates(merged)
    newsy = is_newsy(q)
    try:
        ads = learnindex.ad_counts([m["url"] for m in merged.values()])
    except Exception:
        ads = {}
    entities = [x for x in (meaning.get("entities") or []) if len(x.split()) >= 2]
    gen_words = general_words(q)
    intent = page_intent(q)
    easy = band in ("k5", "6-8")
    shopping = intents.shopping_query(q)
    biz = business_words(ops["plain"] or q)
    for m in merged.values():
        if biz:
            m["score"] *= business_factor(biz, m["url"], m["title"], m["snippet"])
            if "wikipedia.org/wiki/" in m["url"] and match_strength(biz, m["title"]) < 1:
                m["weak"] = True       # an album or film company that shares two words isn't the business
            elif business_factor(biz, m["url"], m["title"], m["snippet"]) < 1:
                m["weak"] = True       # a fish hatchery's hours page isn't River Road Produce's
        m["score"] *= phrase_boost(words, m["title"], m["snippet"])
        if entities:
            m["score"] *= entity_factor(entities, m["title"], m["snippet"])
        if gen_words and "wikipedia.org/wiki/" in m["url"]:
            m["score"] *= general_factor(gen_words, m["title"])
        if intent:
            m["score"] *= intent_factor(intent, m["url"], m["title"], m["snippet"])
        if easy:
            m["score"] *= reading_factor(m["url"], m["title"], m["snippet"])
        if shopping:
            m["score"] *= intents.shop_factor(m["url"], m["title"], m["snippet"])
        if syn_only(words, m["title"], m["snippet"]):
            m["score"] *= 0.8          # found through a synonym only: the searched words themselves come first
        if newsy:
            m["score"] *= freshness(result_age_days(m))
        if ads.get(m["url"], 0) >= learnindex.AD_HEAVY:
            m["score"] *= 0.8          # WyspBot saw this page load lots of ad and tracker scripts
        # Pages that several independent sources agree on rise; then trusted sites up, spammy ones down.
        # The trusted-site lift only goes to results that are clearly about the question, so a
        # well-known site never jumps over a better answer just for its name.
        m["score"] *= 1 + 0.25 * (len(set(m["sources"])) - 1)
        f = quality(m["url"], m["title"], trusted, demoted)
        if f > 1 and "official" not in m["sources"] and match_strength(words, m["title"], m["snippet"]) < 1:
            f = 1.0
        m["score"] *= f
    # A link to another site's search page is a suggestion, never above real pages that match.
    real = sorted((m["score"] for m in merged.values() if not m["generated"]), reverse=True)
    if real:
        cap = real[min(len(real), 4) - 1] * 0.95
        for m in merged.values():
            if m["generated"]:
                m["score"] = min(m["score"], cap)
    ranked = sorted(merged.values(), key=lambda m: -m["score"])
    strong = [m for m in ranked if not m.get("weak")]
    # An article that only shares a word is a last resort: never shown beside real matches, and never for a how-to.
    # A "List of ..." article that doesn't cover the whole search ("List of WWE Women's Champions" for "wwe results")
    # isn't even a fallback: better a short page than a wrong first answer.
    # A song, film or album that merely shares a word ("Thank God (Travis Scott song)" for "thank you in latvian")
    # Isn't a fallback either (for example, in a free-sources run it was the only Wikipedia match).
    ranked = strong if strong or howto.is_howto(q) or biz else [m for m in ranked if m.get("weak") and not list_mismatch(q, m["title"])
                                                         and not ("wikipedia.org/wiki/" in m["url"] and media_clash(q, m["title"], m["snippet"]))]
    if ops["any"]:
        ranked = [m for m in ranked if ops_keep(m, ops)]
    if not ranked and ops["phrases"] and not getattr(_req, "phrase_retry", False):
        # Some indexes find nothing for a quoted phrase made of little words ("to be or not to be": Mojeek and the
        # free sources gave nothing). Ask again without the quotes, then keep only pages that really
        # show the exact words, from every source.
        plain_q = q.replace('"', " ")
        _req.phrase_retry = True
        try:
            again, failed2, used2 = blended_search(plain_q, page, cfg, safe, band, paid, region, when)
        finally:
            _req.phrase_retry = False
        strict = {**ops, "strict_phrases": True}
        ranked = [m for m in again if ops_keep(m, strict)]
        failed = list(failed) + list(failed2)
        per_source = {**{k: 1 for k in used2}, **per_source}
    ranked = site_variety(ranked, n + 3, q, ops)      # a page shows up to n + 3 (see server.py)
    return ranked, sorted(set(failed)), sorted(per_source)
