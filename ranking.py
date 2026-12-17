"""Scoring helpers for search results: topic words and a light stemmer, how well a title matches,
the special boosts and penalties (businesses, how-to guides, news freshness, phrases), near-duplicate
merging, site variety, and the trusted/demoted site lists. No network calls here.
"""
import datetime as dt
import re
import urllib.error
import urllib.parse
import urllib.request

import answers
import howto
import learnindex
import wordforms
from core import strip_tags


PAPER_SITES = {"ncbi.nlm.nih.gov", "pubmed.gov", "europepmc.org", "arxiv.org", "doi.org", "semanticscholar.org",
               "crossref.org", "biorxiv.org", "medrxiv.org", "sciencedirect.com", "springer.com", "wiley.com"}


_TOPIC_STOP = set("a an the of in on and or to for is are was were be been what what's whats how why who when where which does do "
                  "did with by from about near me my at as it its this that these those vs can could should would will make "
                  "made get i we you your our they them their he she his her has have had much many some any there into "
                  "out up so if than then also just only one way ways".split())


MEDIUM_WORDS = {"film", "films", "video", "videos", "movie", "movies", "clip", "clips", "footage", "picture", "pictures",
                "photo", "photos", "image", "images", "recording", "recordings", "audio"}
# Words that ask for the latest news about a thing ("wwe results", "nba scores"). On Images and Videos they say
# what kind of page was wanted, not what the picture shows, so they're left out of the picture search.
RESULT_WORDS = {"result", "results", "score", "scores", "standings", "schedule", "schedules", "latest", "tonight"}


def topic_words(q):
    """The words a result has to be about: no little words, no bare numbers."""
    return [w for w in re.findall(r"[a-z0-9']+", q.lower()) if w not in _TOPIC_STOP and not w.isdigit()]


_NO_STEM = {"news", "series", "species", "physics", "mathematics", "always", "lens", "gas", "bias", "atlas", "chaos", "this", "his", "was", "has", "does"}


def stem(w):
    """A light English stemmer: fold, folds, folding and folded all become "fold"; berries -> berri, berry -> berri."""
    w = w.lower().strip("'")
    if len(w) <= 3 or w in _NO_STEM:
        return w
    for suf, keep in (("ational", "ate"), ("ization", "ize"), ("fulness", "ful"), ("ousness", "ous"), ("iveness", "ive"),
                      ("ies", "i"), ("ied", "i"), ("ing", ""), ("edly", ""), ("ingly", ""), ("ed", ""), ("ly", ""), ("es", ""), ("s", "")):
        if w.endswith(suf) and len(w) - len(suf) >= 3 and not (suf == "s" and w.endswith(("ss", "us", "is"))):
            w = w[: len(w) - len(suf)] + keep
            break
    if len(w) > 3 and w[-1] == w[-2] and w[-1] not in "lsz":     # stopp(ing) -> stop
        w = w[:-1]
    if w.endswith("y") and len(w) > 3:
        w = w[:-1] + "i"
    if w.endswith("e") and len(w) > 3:
        w = w[:-1]
    return w


def match_strength(words, title, snippet="", syn=False):
    """Share of the query's topic words found in a result's title and snippet (0 to 1).
    Irregular forms always count as the same word ("mice" finds "mouse", see wordforms.py). With syn=True a
    word also counts when the text has one of its careful WordNet synonyms ("car" finds "automobile")."""
    if not words:
        return 1.0
    text = set(re.findall(r"[a-z0-9']+", f"{title} {snippet}".lower()))
    stems = {stem(t) for t in text}

    def hit1(w):
        return (w in text or stem(w) in stems or w + "s" in text or w + "es" in text or (len(w) >= 4 and any(t.startswith(w) and len(t) - len(w) <= 3 for t in text))   # boil -> boiled
                or (len(w) > 4 and any(t.startswith(w[:-1]) or w.startswith(t) and len(t) > 4 for t in text)))

    def hit(w):
        if hit1(w) or any(f in text or stem(f) in stems for f in wordforms.forms(w)):
            return True
        return syn and any((x in text or stem(x) in stems) for x in wordforms.synonyms(w))
    return sum(1 for w in words if hit(w)) / len(words)


def syn_only(words, title, snippet=""):
    """True when a result matches the search only through synonyms: it may show, but below the exact matches."""
    return bool(words) and match_strength(words, title, snippet) < 1 and match_strength(words, title, snippet, syn=True) >= 1


def _stem_toks(t):
    return [stem(x) for x in re.findall(r"[a-z0-9']+", (t or "").lower()) if x not in _TOPIC_STOP]


def general_words(q):
    """The thing a search is about, for general-before-specific: a question's subject ("sea turtles"), or a short
    plain search. "" for people, why-questions and longer searches."""
    qa = answers.question(q)
    if qa:
        return [] if qa.get("kind") in ("holder", "why", "who", "first") else answers._subject_words(qa["subject"])
    w = topic_words(q)
    return answers._subject_words(" ".join(w)) if 1 <= len(w) <= 3 else []


def general_factor(sw, title):
    """"how long do sea turtles live" put "Kemp's ridley sea turtle" first.
    A Wikipedia article named exactly for the thing asked about gets x1.15; one whose name is that plus more
    words (one species, one place: a narrower article) gets x0.8. Nothing is hidden."""
    tw = answers._subject_words(re.sub(r"\(.*?\)", "", title or ""))
    pre = lambda a, b: a.startswith(b) or b.startswith(a)
    if not tw or not all(any(pre(t, w) for t in tw) for w in sw):
        return 1.0
    if len(tw) == len(sw):
        return 1.15
    return 0.8 if len(tw) > len(sw) else 1.0


def entity_factor(entities, title, snippet):
    """A name of more than one word that Wikipedia has an article for ("sea turtles",
    "new york") is one thing. A result that has those words together gets x1.1; one that has them only
    apart ("sea" here, "turtles" there) gets x0.9. Between x0.8 and x1.25 in all."""
    f = 1.0
    tt = _stem_toks(f"{title} . {snippet}")
    for ent in entities[:3]:
        want = [stem(w) for w in re.findall(r"[a-z0-9']+", ent.lower()) if w not in _TOPIC_STOP]
        if len(want) < 2:
            continue
        if any(tt[i:i + len(want)] == want for i in range(len(tt) - len(want) + 1)):
            f *= 1.1
        elif all(w in tt for w in want):
            f *= 0.9
    return max(0.8, min(1.25, f))


_RECIPE_Q = re.compile(r"(?i)\brecipes?\b|^how (?:to|do (?:i|you)) (?:make|cook|bake|boil|prepare|grill|roast|fry)\b")
_GUIDE_URL = re.compile(r"(?i)how-?to|/guides?/|/tutorials?/|/steps?/|/instructions?/|wikihow\.com|instructables\.com|/diy/|/learn/")
_GUIDE_TITLE = re.compile(r"(?i)^how to\b|\bhow to\b|\bguide\b|\bstep[- ]by[- ]step\b|\btutorial\b|\binstructions\b|\bsteps\b")


# "river road produce hours" put an Uncle Kracker EP ("Happy Hour: The South River Road Sessions")
# first, with its side panel, plus "Thunder Road Films" and council-meeting videos. A search for a place's hours or
# phone number is about one business: pages must name the whole business, and its own website comes first.
_BIZ_Q = re.compile(r"(?i)^\s*(?:(?:what time|when) (?:does|do|is|will) (?:the )?(?P<a>.{3,60}?) (?:open|close|closing)(?: today| tomorrow| now| on \w+)?"
                    r"|is (?:the )?(?P<b>.{3,60}?) open(?: today| tomorrow| now| on \w+)?"
                    r"|(?:the )?(?P<c>.{3,60}?)(?:'s)? (?:store |shop |business |opening |office )?(?:hours(?: of operation)?(?: today| tomorrow| on \w+)?"
                    r"|open (?:today|now|on \w+)|opening times|phone(?: number)?|telephone(?: number)?))\s*\??\s*$")


def business_words(q):
    """The name's words when a search asks for one business's hours or phone number, else []."""
    m = _BIZ_Q.match(q or "")
    if not m or answers.weather_query(q):
        return []
    name = next(x for x in m.groups() if x)
    w = topic_words(name)
    return w if 1 <= len(w) <= 6 else []


def business_name(q):
    """The business's name as typed ("river road produce"), or ""."""
    m = _BIZ_Q.match(q or "")
    return " ".join(next(x for x in m.groups() if x).split()) if m and business_words(q) else ""


_FB_PAGE = re.compile(r"^https://(?:www\.|m\.)?facebook\.com/(?!search|sharer|share|login|groups/?$|events/?$)[^?#]{2,}", re.I)


def business_fb(q, results):
    """The business's own Facebook page when one came up in the results (named like the business), else ""."""
    bw = business_words(q)
    for r in results or []:
        if _FB_PAGE.match(r.get("url", "")) and match_strength(bw, r.get("title", ""), r.get("url", "").replace("-", " ").replace(".", " ")) >= 1:
            return r["url"]
    return ""


def business_factor(bw, url, title, snippet):
    """For a business lookup: the business's own site (its address spells the name: riverroadproduce.com) x1.6,
    pages naming every word of the name stay, other pages x0.5. Wikipedia articles that don't name it are marked
    weak in blended_search (only shown when nothing else is found)."""
    host = re.sub(r"^www\.", "", (urllib.parse.urlsplit(url).hostname or "").lower())
    joined = "".join(bw)
    if len(joined) >= 6 and joined in host.replace("-", "").replace(".", ""):
        return 1.6
    return 1.0 if match_strength(bw, title, snippet) >= 1 else 0.5


def page_intent(q):
    """What kind of page the search wants: "recipe", "guide" or "" (official sites are their own source)."""
    if _RECIPE_Q.search(q or ""):
        return "recipe"
    return "guide" if howto.is_howto(q) else ""


def intent_factor(intent, url, title, snippet):
    """Recipe searches lift recipe pages (x1.2), how-to searches lift guides (x1.12)."""
    if intent == "recipe":
        return 1.2 if re.search(r"(?i)/recipes?/|recipe", url) or re.search(r"(?i)\brecipe\b", title) else 1.0
    if intent == "guide":
        return 1.12 if _GUIDE_URL.search(url) or _GUIDE_TITLE.search(title) else 1.0
    return 1.0


def reading_factor(url, title, snippet):
    """K5 and 6-8 addresses only: easier pages rise a little, by the standard Flesch
    reading-ease formula on the title and snippet (x0.9 for very hard text up to x1.12 for easy text).
    Simple English Wikipedia is written for young readers and gets x1.15. Nothing is hidden."""
    if "simple.wikipedia.org" in url:
        return 1.15
    ease = answers.reading_ease(f"{title}. {strip_tags(snippet)}")
    if ease is None:
        return 1.0
    return 1.0 + max(-0.1, min(0.12, (ease - 55) / 250))


def phrase_boost(words, title, snippet):
    """x1.15 when the search's words appear together, in order, in the title; x1.08 in the snippet;
    x1.04 when they're all close together (within 8 words). Single-word searches get nothing."""
    if len(words) < 2:
        return 1.0
    want = [stem(w) for w in words]
    for text, f in ((title, 1.15), (snippet, 1.08)):
        tt = _stem_toks(text)
        for i in range(len(tt) - len(want) + 1):
            if tt[i:i + len(want)] == want:
                return f
    tt = _stem_toks(f"{title} . {snippet}")
    pos = {}
    for i, t in enumerate(tt):
        if t in want:
            pos.setdefault(t, []).append(i)
    if len(pos) == len(set(want)):
        spots = sorted((i, t) for t, ii in pos.items() for i in ii)
        for a in range(len(spots)):
            seen = set()
            for b in range(a, len(spots)):
                if spots[b][0] - spots[a][0] > 8:
                    break
                seen.add(spots[b][1])
                if len(seen) == len(set(want)):
                    return 1.04
    return 1.0


NEWSY = re.compile(r"\b(news|today|tonight|yesterday|latest|breaking|this (week|month)|right now|current(ly)?|update[sd]?|"
                   r"announce[ds]?|election|score[sd]?|standings|recall|outage|closings?|delays?|forecast)\b", re.I)


def is_newsy(q):
    """Searches where a newer page is usually the better page. Everything else is ranked without regard to age."""
    return bool(NEWSY.search(q)) or str(dt.date.today().year) in q


def result_age_days(r):
    """Days since a result was published, from the source's date or a date in its address; None when unknown."""
    d = str(r.get("date") or "")
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", d) or re.search(r"/(20\d\d)/(\d{1,2})/(\d{1,2})(?:/|$)", r.get("url", ""))
    try:
        if m:
            return (dt.date.today() - dt.date(int(m[1]), int(m[2]), int(m[3]))).days
        m = re.search(r"/(20\d\d)/(\d{1,2})/", r.get("url", ""))
        if m:
            return (dt.date.today() - dt.date(int(m[1]), int(m[2]), 15)).days
    except ValueError:
        pass
    return None


def freshness(age):
    if age is None:
        return 1.0
    return 1.3 if age <= 2 else 1.15 if age <= 7 else 1.05 if age <= 30 else 0.85 if age > 365 else 1.0


def site_key(url):
    host = re.sub(r"^(www\.|m\.)", "", (urllib.parse.urlsplit(url).hostname or "").lower())
    return learnindex._site(host) if host else ""


def _dup_title(t):
    t = re.sub(r"\s+[-|\u2013\u2014:\u00b7]\s+[^-|\u2013\u2014:\u00b7]{2,40}$", "", (t or "").lower())   # "Title - Site name"
    return " ".join(re.findall(r"[a-z0-9]+", t))


def drop_near_duplicates(merged):
    """Mirrors, syndicated copies and reposts: the same title and nearly the same snippet on another site.
    The best-scored copy stays and gains a little from the agreement; the others go."""
    groups = {}
    for k, m in merged.items():
        t = _dup_title(m["title"])
        if len(t.split()) >= 3:
            groups.setdefault(t, []).append(k)
    for keys in groups.values():
        if len(keys) < 2:
            continue
        keys.sort(key=lambda k: -merged[k]["score"])
        keep = merged[keys[0]]
        a = set(re.findall(r"[a-z0-9]+", keep["snippet"].lower()))
        for k in keys[1:]:
            m = merged[k]
            b = set(re.findall(r"[a-z0-9]+", m["snippet"].lower()))
            same = (len(a | b) and len(a & b) / len(a | b) >= 0.7) or (not a and not b)
            if same and site_key(m["url"]) != site_key(keep["url"]):
                keep["score"] += 0.5 * m["score"]
                keep["sources"] += [x for x in m["sources"] if x not in keep["sources"]]
                del merged[k]


def site_variety(ranked, n, q, ops):
    """At most two results from one site in the first n (the whole first page); the rest wait further down.
    When there aren't enough other results to push them past the page, the extra ones are left out,
    unless that would leave fewer than 3 results. Searching for the site itself (its name, or site:) is exempt."""
    if ops.get("site"):
        return ranked
    qn = re.sub(r"[^a-z0-9]", "", q.lower())
    first, later, count = [], [], {}
    for m in ranked:
        k = site_key(m["url"])
        name = k.split(".")[0] if k else ""
        if len(first) < n and (count.get(k, 0) < 2 or (len(name) > 2 and name in qn) or "official" in m["sources"]):
            first.append(m)
            count[k] = count.get(k, 0) + 1
        else:
            later.append(m)
    if len(first) >= n:
        return first + later
    if len(first) >= 3:
        return first
    return ranked


def bold_words(text_html, q):
    """Snippet with the search's words (and their other forms) in bold. Takes and returns escaped HTML."""
    want = {stem(w) for w in topic_words(q or "")}
    if not want:
        return text_html
    return re.sub(r"(?<![&#\w])([A-Za-z0-9']{2,})(?![\w;])", lambda m: f"<b>{m[1]}</b>" if stem(m[1]) in want else m[1], text_html)


def relevant(words, title, snippet=""):
    """Is a result about the search? Short searches need every word; longer ones most of them."""
    need = 1.0 if len(words) <= 2 else 0.6
    return match_strength(words, title, snippet, syn=True) >= need


# Official sites for names people type to go somewhere. Shown first, even when Brave is off.
OFFICIAL_SITES = {
    "youtube": "https://www.youtube.com/", "wikipedia": "https://www.wikipedia.org/", "khan academy": "https://www.khanacademy.org/",
    "google classroom": "https://classroom.google.com/", "google docs": "https://docs.google.com/", "google drive": "https://drive.google.com/",
    "gmail": "https://mail.google.com/", "google maps": "https://maps.google.com/", "nasa": "https://www.nasa.gov/",
    "national geographic": "https://www.nationalgeographic.com/", "nat geo": "https://www.nationalgeographic.com/",
    "national geographic kids": "https://kids.nationalgeographic.com/", "pbs": "https://www.pbs.org/", "pbs kids": "https://pbskids.org/",
    "pbs learningmedia": "https://www.pbslearningmedia.org/", "library of congress": "https://www.loc.gov/",
    "smithsonian": "https://www.si.edu/", "britannica": "https://www.britannica.com/", "encyclopedia britannica": "https://www.britannica.com/",
    "britannica kids": "https://kids.britannica.com/", "duolingo": "https://www.duolingo.com/", "scratch": "https://scratch.mit.edu/",
    "code.org": "https://code.org/", "noaa": "https://www.noaa.gov/", "irs": "https://www.irs.gov/", "amazon": "https://www.amazon.com/",
    "weather.gov": "https://www.weather.gov/", "national weather service": "https://www.weather.gov/", "cdc": "https://www.cdc.gov/",
    "quizlet": "https://quizlet.com/", "desmos": "https://www.desmos.com/", "kahoot": "https://kahoot.it/", "canvas": "https://www.instructure.com/canvas",
    "schoology": "https://www.schoology.com/", "clever": "https://clever.com/", "ixl": "https://www.ixl.com/", "brainpop": "https://www.brainpop.com/",
    "epic": "https://www.getepic.com/", "prodigy": "https://www.prodigygame.com/", "blooket": "https://www.blooket.com/",
    "gimkit": "https://www.gimkit.com/", "newsela": "https://newsela.com/", "commonlit": "https://www.commonlit.org/",
    "readworks": "https://www.readworks.org/", "ck12": "https://www.ck12.org/", "ck-12": "https://www.ck12.org/",
    "math is fun": "https://www.mathsisfun.com/", "coolmath": "https://www.coolmathgames.com/", "typing club": "https://www.typingclub.com/",
    "typingclub": "https://www.typingclub.com/", "nps": "https://www.nps.gov/", "national park service": "https://www.nps.gov/",
    "usps": "https://www.usps.com/", "ups": "https://www.ups.com/", "fedex": "https://www.fedex.com/", "dmv": "https://www.usa.gov/state-motor-vehicle-services",
    "usa.gov": "https://www.usa.gov/", "white house": "https://www.whitehouse.gov/", "congress": "https://www.congress.gov/",
    "social security": "https://www.ssa.gov/", "fafsa": "https://studentaid.gov/", "college board": "https://www.collegeboard.org/",
    "khan academy kids": "https://learn.khanacademy.org/khan-academy-kids/", "open library": "https://openlibrary.org/",
    "project gutenberg": "https://www.gutenberg.org/", "internet archive": "https://archive.org/", "wayback machine": "https://web.archive.org/",
    "github": "https://github.com/", "reddit": "https://www.reddit.com/", "facebook": "https://www.facebook.com/",
    "instagram": "https://www.instagram.com/", "netflix": "https://www.netflix.com/", "spotify": "https://www.spotify.com/",
    "ebay": "https://www.ebay.com/", "walmart": "https://www.walmart.com/", "target": "https://www.target.com/",
    "espn": "https://www.espn.com/", "npr": "https://www.npr.org/", "bbc": "https://www.bbc.com/", "ap news": "https://apnews.com/",
    "reuters": "https://www.reuters.com/", "merriam-webster": "https://www.merriam-webster.com/", "dictionary": "https://www.merriam-webster.com/",
    "thesaurus": "https://www.thesaurus.com/", "google translate": "https://translate.google.com/", "zoom": "https://www.zoom.com/",
    "microsoft teams": "https://www.microsoft.com/microsoft-teams", "outlook": "https://outlook.live.com/", "office": "https://m365.cloud.microsoft/",
    "minecraft": "https://www.minecraft.net/", "roblox": "https://www.roblox.com/", "wysp": "https://askwysp.org/",
}


# Sites that are usually careful and reliable: encyclopedias, governments, universities,
# museums, libraries and archives. They get a lift, never a guaranteed top spot.
TRUSTED_SUFFIXES = (".gov", ".edu", ".mil", ".int", ".gov.uk", ".ac.uk", ".gc.ca", ".edu.au", ".gov.au", ".ac.nz", ".govt.nz")
TRUSTED_SITES = {
    "wikipedia.org", "wikimedia.org", "wiktionary.org", "britannica.com", "si.edu", "archive.org", "openlibrary.org", "gutenberg.org",
    "metmuseum.org", "artic.edu", "moma.org", "getty.edu", "britishmuseum.org", "nhm.ac.uk", "amnh.org", "nypl.org", "bl.uk",
    "europeana.eu", "dp.la", "worldcat.org", "khanacademy.org", "ck12.org", "nationalgeographic.com", "pbs.org", "pbslearningmedia.org",
    "npr.org", "bbc.co.uk", "bbc.com", "apnews.com", "reuters.com", "nature.com", "science.org", "scientificamerican.com",
    "who.int", "un.org", "mayoclinic.org", "clevelandclinic.org", "merriam-webster.com", "dictionary.com", "openstax.org",
    "arxiv.org", "plos.org", "doi.org", "jstor.org", "history.com", "smithsonianmag.com", "nasa.gov", "noaa.gov", "usgs.gov",
}
# Sites that tend to crowd results with sign-up walls, copied answers or pins.
DEMOTED_SITES = {
    "pinterest.com", "pinterest.co.uk", "quora.com", "answers.com", "ehow.com", "chegg.com", "coursehero.com", "studocu.com",
    "brainly.com", "scribd.com", "slideshare.net", "bartleby.com", "ipsnews.net", "msn.com", "yahoo.com",
}
_SPAMMY_TITLE = re.compile(r"\b(top \d+ best|best \w+ (?:of|in) 20\d\d|\d+ best .* (?:reviews?|20\d\d)|you won'?t believe|coupon|promo code|free download|crack(?:ed)?|keygen)\b", re.I)


def _site_in(host, sites):
    parts = host.split(".")
    return any(".".join(parts[i:]) in sites for i in range(len(parts) - 1))


def quality(url, title, extra_trusted=(), extra_demoted=()):
    host = re.sub(r"^(www\.|m\.)", "", (urllib.parse.urlsplit(url).hostname or "").lower())
    f = 1.0
    if _site_in(host, DEMOTED_SITES) or _site_in(host, extra_demoted):
        f *= 0.55
    elif host.endswith(TRUSTED_SUFFIXES) or _site_in(host, TRUSTED_SITES) or _site_in(host, extra_trusted):
        f *= 1.3
    elif re.search(r"(^|[.-])(library|libraries|museum|archives?)([.-]|$)", host):
        f *= 1.15
    if _SPAMMY_TITLE.search(title or ""):
        f *= 0.75
    if host.count("-") >= 3 or len(host) > 40:   # keyword-stuffed web addresses
        f *= 0.8
    return f
