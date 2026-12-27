"""Open sources that need no sign-up.

Each one has a switch on the admin page (all on to start). Only the search words are
sent, never anything about the visitor, and every result names where it came from.
Open collections (art, medicine, news, radio, video) stay off school addresses or K-5
as noted, and titles that name nudity are skipped while SafeSearch is on.

Environment variables like CROSSREF_URL point a source at a test server.
"""
import datetime as dt
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from media import _json, strip, _title_ok, rested

CONTACT = os.environ.get("CONTACT_EMAIL", "hello@askwysp.org")      # Crossref and Unpaywall ask callers to give a contact address
env = lambda k, d: os.environ.get(k, d)


def _q(params):
    return urllib.parse.urlencode(params, doseq=True)


# The switches shown on the admin page: key -> (label, where it shows up, who sees it)
SWITCHES = {
    "wikimeaning": ("Wikipedia meanings", "All: abbreviations and same-name words (WWII = World War II; mercury planet vs element)", "everyone"),
    "crossref": ("Crossref", "Scholar", "everyone"),
    "unpaywall": ("Unpaywall", "Scholar: “Free PDF” links", "everyone"),
    "doaj": ("DOAJ (open-access journals)", "Scholar", "everyone"),
    "europepmc": ("Europe PMC", "Scholar", "everyone"),
    "eric": ("ERIC (education research)", "Scholar", "everyone"),
    "wikisource": ("Wikisource", "Books", "everyone"),
    "wikijunior": ("Wikijunior", "Books", "everyone"),
    "wikivoyage": ("Wikivoyage", "a travel card beside results", "everyone"),
    "translate": ("Wiktionary translations", "the Translate tool and “cat in Spanish” answers (no machine translation)", "everyone"),
    "datamuse": ("Datamuse", "rhymes and synonyms answers", "everyone"),
    "inaturalist": ("iNaturalist", "Images, and a species card", "everyone"),
    "gbif": ("GBIF", "“where it lives” link on the species card", "everyone"),
    "pubchem": ("PubChem", "chemistry answers", "everyone"),
    "countries": ("Wikidata and the World Bank", "country fact cards", "everyone"),
    "frankfurter": ("Frankfurter (European Central Bank rates)", "currency answers", "everyone"),
    "vam": ("V&A Museum", "Images", "not school addresses"),
    "wellcome": ("Wellcome Collection", "Images", "not school addresses"),
    "sciencemuseum": ("Science Museum Group", "Images", "not K-5"),
    "gdelt": ("GDELT world news", "News", "not school addresses"),
    "currentevents": ("Wikipedia Current events", "News: the last 7 days, each line linking the newsroom it cites; also recent results on score cards", "everyone"),
    "medlineplus": ("MedlinePlus (National Library of Medicine)", "a health summary card for condition and symptom searches", "everyone"),
    "compare": ("Wikidata side-by-side facts", "a facts table for “X vs Y” and “difference between X and Y” searches", "everyone"),
    "scores": ("Official league and team pages", "a scores card of links for “eagles score” or “nba scores” (no live scores)", "everyone"),
    "radiobrowser": ("Radio Browser", "Audio: live radio stations", "not school addresses"),
    "commonsvideo": ("Wikimedia Commons video", "Videos", "not K-5"),
    "commonsimages": ("Wikimedia Commons pictures", "Images", "not K-5"),
    "nps": ("National Park Service", "a park card beside results (uses the api.data.gov key)", "everyone"),
    "wikiquote": ("Wikiquote", "quotes answers, like “quotes by Maya Angelou”", "everyone"),
    "podcastindex": ("Podcast Index", "Audio: podcasts (needs its free key and secret)", "everyone; explicit shows only with SafeSearch off"),
}


# --------------------------------------------------------------- Scholar ----

def crossref(q, page, ua):
    base = env("CROSSREF_URL", "https://api.crossref.org/works")
    params = {"query": q, "rows": 20, "offset": (page - 1) * 20, "mailto": CONTACT,
              "select": "DOI,title,author,container-title,issued,is-referenced-by-count,type"}
    data = _json(base + "?" + _q(params), ua)
    out = []
    for it in ((data.get("message") or {}).get("items") or []):
        title = strip(" ".join(it.get("title") or []))
        doi = str(it.get("DOI") or "")
        if not title or not doi or it.get("type") in ("component", "peer-review", "dataset"):
            continue
        year = ""
        parts = ((it.get("issued") or {}).get("date-parts") or [[None]])[0]
        if parts and parts[0]:
            year = str(parts[0])
        authors = [" ".join(x for x in (a.get("given"), a.get("family")) if x) or a.get("name", "") for a in (it.get("author") or [])][:6]
        out.append({"title": title[:240], "year": year, "authors": [a for a in authors if a],
                    "source": (strip(" ".join((it.get("container-title") or [])[:1])) or "Crossref")[:120],
                    "doi": f"https://doi.org/{doi}", "url": f"https://doi.org/{doi}", "open": False,
                    "cited": it.get("is-referenced-by-count"), "abstract": ""})
    return out


_oa_cache, _oa_lock = {}, threading.Lock()


def unpaywall(doi, ua):
    """A free, legal copy of a paper (PDF if there is one), or ""."""
    doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", doi or "")
    if not doi:
        return ""
    with _oa_lock:
        hit = _oa_cache.get(doi)
        if hit and hit[0] > time.time():
            return hit[1]
    base = env("UNPAYWALL_URL", "https://api.unpaywall.org/v2/")
    data = _json(base + urllib.parse.quote(doi) + "?" + _q({"email": CONTACT}), ua)
    best = data.get("best_oa_location") or {}
    url = str(best.get("url_for_pdf") or best.get("url") or "") if data.get("is_oa") else ""
    url = url if url.startswith("https://") else ""
    with _oa_lock:
        _oa_cache[doi] = (time.time() + 30 * 86400, url)
        if len(_oa_cache) > 50000:
            _oa_cache.clear()
    return url


def doaj(q, page, ua):
    base = env("DOAJ_URL", "https://doaj.org/api/search/articles/")
    data = _json(base + urllib.parse.quote(q, safe="") + "?" + _q({"page": page, "pageSize": 20}), ua)
    out = []
    for r in data.get("results") or []:
        b = r.get("bibjson") or {}
        title = strip(b.get("title") or "")
        links = [l.get("url") for l in (b.get("link") or []) if str(l.get("url", "")).startswith("http")]
        doi = next((i.get("id") for i in (b.get("identifier") or []) if str(i.get("type", "")).lower() == "doi" and i.get("id")), "")
        url = f"https://doi.org/{doi}" if doi else (links[0] if links else "")
        if not title or not url:
            continue
        out.append({"title": title[:240], "year": str(b.get("year") or ""), "authors": [strip(a.get("name", "")) for a in (b.get("author") or [])][:6],
                    "source": (strip((b.get("journal") or {}).get("title") or "") + " · DOAJ").strip(" ·")[:120],
                    "doi": f"https://doi.org/{doi}" if doi else "", "url": url, "open": True, "cited": None,
                    "abstract": strip(b.get("abstract") or "")[:300], "pdf": links[0] if links and links[0].startswith("https://") else ""})
    return out


def europepmc(q, page, ua):
    base = env("EUROPEPMC_URL", "https://www.ebi.ac.uk/europepmc/webservices/rest/search")
    data = rested("europepmc", _json, base + "?" + _q({"query": q, "format": "json", "pageSize": 20, "page": page, "resultType": "lite"}), ua)
    out = []
    for r in ((data.get("resultList") or {}).get("result") or []):
        title = strip(r.get("title") or "").rstrip(".")
        src, rid = str(r.get("source") or ""), str(r.get("id") or "")
        if not title or not re.fullmatch(r"[A-Z]{3}", src) or not re.fullmatch(r"[A-Za-z0-9]{1,20}", rid):
            continue
        pmcid = str(r.get("pmcid") or "")
        out.append({"title": title[:240], "year": str(r.get("pubYear") or ""),
                    "authors": [a.strip() for a in str(r.get("authorString") or "").rstrip(".").split(",") if a.strip()][:6],
                    "source": (strip(r.get("journalTitle") or "") + " · Europe PMC").strip(" ·")[:120],
                    "doi": f"https://doi.org/{r['doi']}" if r.get("doi") else "",
                    "url": f"https://europepmc.org/article/{src}/{rid}", "open": r.get("isOpenAccess") == "Y",
                    "cited": r.get("citedByCount"), "abstract": "",
                    "pdf": f"https://europepmc.org/articles/{pmcid}?pdf=render" if re.fullmatch(r"PMC\d+", pmcid) and r.get("isOpenAccess") == "Y" else ""})
    return out


def eric(q, page, ua):
    base = env("ERIC_URL", "https://api.ies.ed.gov/eric/")
    data = _json(base + "?" + _q({"search": q, "format": "json", "rows": 20, "start": (page - 1) * 20,
                                  "fields": "id,title,author,source,publicationdateyear,description,peerreviewed,e_fulltextauth"}), ua)
    out = []
    for r in ((data.get("response") or {}).get("docs") or []):
        rid, title = str(r.get("id") or ""), strip(r.get("title") or "")
        if not re.fullmatch(r"E[DJ]\d{5,8}", rid) or not title:
            continue
        full = str(r.get("e_fulltextauth")) in ("1", "True", "true")
        authors = r.get("author") or []
        out.append({"title": title[:240], "year": str(r.get("publicationdateyear") or ""),
                    "authors": [strip(a) for a in (authors if isinstance(authors, list) else [authors])][:6],
                    "source": (strip(r.get("source") or "") + " · ERIC").strip(" ·")[:120], "doi": "",
                    "url": f"https://eric.ed.gov/?id={rid}", "open": full, "cited": None,
                    "abstract": strip(r.get("description") or "")[:300],
                    "pdf": f"https://files.eric.ed.gov/fulltext/{rid}.pdf" if full and rid.startswith("ED") else ""})
    return out


# ------------------------------------------------------- Wikimedia sites ----

def _mw_search(host, q, ua, limit=10, ns=0, env_key=""):
    base = env(env_key, f"https://{host}/w/api.php") if env_key else f"https://{host}/w/api.php"
    data = _json(base + "?" + _q({"action": "query", "list": "search", "srsearch": q, "srnamespace": ns, "srlimit": limit,
                                  "format": "json", "formatversion": 2}), ua)
    return ((data.get("query") or {}).get("search")) or []


_WS_STOP = set("a an the of in on and or to for by with from at is are was were book books novel story stories poem poems "
               "read online free text full".split())
_WS_PART = re.compile(r"(?i)^(?:chapter|chap\.?|book|part|volume|vol\.?|section|canto|act|scene|letter|stave|introduction|preface|"
                      r"contents|index|appendix|notes?|footnotes?|prologue|epilogue|title page|illustrations?|errata)\b|^[ivxlc\d]+\.?$")


def _ws_words(text):
    return [w for w in re.findall(r"[a-z0-9]+", (text or "").lower().replace("'", "").replace("’", "")) if w not in _WS_STOP and len(w) > 1]


def wikisource(q, page, ua):
    """Whole works from Wikisource whose title names what was searched. Wikisource's full-text search also
    returns pages that only mention the words, and each chapter of a book (for example, "charlotte's web"
    listed "The Vanity Box", "treasure island" listed Chapter 1, Chapter 31...), so those are left out."""
    out, qw = [], _ws_words(q)
    for r in _mw_search("en.wikisource.org", q, ua, 20, 0, "WIKISOURCE_URL") if page == 1 else []:
        t = str(r.get("title") or "")
        parts = t.split("/")
        if not t or len(parts) > 2 or (len(parts) == 2 and _WS_PART.match(parts[1].strip())):
            continue
        tw = _ws_words(t)
        if not qw or not all(any(x.startswith(w) or w.startswith(x) for x in tw if len(x) > 2 or x == w) for w in qw):
            continue
        name = parts[-1] if len(parts) == 2 else t
        yr = re.search(r"\((\d{4})\)\s*$", parts[0])
        if yr:
            name = name.replace(yr.group(0), "").strip() if len(parts) == 1 else name
        url = "https://en.wikisource.org/wiki/" + urllib.parse.quote(t.replace(" ", "_"))
        out.append({"title": (name if len(parts) == 1 else f"{name} (in {parts[0]})")[:160], "authors": [],
                    "year": yr.group(1) if yr else "", "editions": 0, "url": url, "cover": "",
                    "subjects": strip(r.get("snippet") or "")[:300], "free": True, "via": "Wikisource", "read": url})
    return out[:6]


_CB_DROP = re.compile(r"(?i)\b(recipes?|how to|how do (?:i|you)|make|making|cook|cooking|bake|baking|prepare|homemade|easy|best|simple|quick|for|a|an|the)\b")


def _cb_same(w, x):
    """"boil"~"boiled", "egg"~"eggs", "lasagna"~"lasagne"; but "pot" is not "potatoes"."""
    if len(w) >= 5 and len(x) >= 5:
        return x[:5] == w[:5]
    return (x.startswith(w) and len(x) - len(w) <= 2) or (w.startswith(x) and len(w) - len(x) <= 2)


def cookbook(q, page, ua):
    """Recipe pages from the Wikibooks Cookbook (CC BY-SA). Only pages in its Recipes category, and only
    ones whose name shares a word with what was asked ("lasagna" -> Cookbook:Lasagna)."""
    if page != 1:
        return []
    term = " ".join(_CB_DROP.sub(" ", q or "").split())
    if not term:
        return []
    want = _ws_words(term)
    if not want:
        return []
    need = min(2, len(want))
    # "slow cooker pot roast" finds nothing as a whole, so shorter endings are tried ("pot roast").
    tries = [" ".join(want[i:]) for i in range(len(want)) if len(want) - i >= need]
    scored, loose, first_loose = [], [], None
    for t_q in tries:
        loose = []
        hits = _mw_search("en.wikibooks.org", f"{t_q} incategory:Recipes", ua, 8, 102, "WIKIBOOKS_URL")
        for rank, r in enumerate(hits):
            t = str(r.get("title") or "")
            if not t.startswith("Cookbook:") or "/" in t:
                continue
            nw = _ws_words(t.split(":", 1)[1])
            n = sum(1 for w in want if any(_cb_same(w, x) for x in nw))
            if n >= need:
                scored.append((-n, rank, t, r))
            elif n:
                loose.append((rank, t, r))
        if first_loose is None:
            first_loose = loose
        if scored:
            break
    loose = loose if scored else (first_loose or [])
    # When only one recipe is named like the search ("Pizza Dough"), the Cookbook's own search also finds
    # recipes that use it in their steps and share a word of the search ("Pizza Margherita"); these come after.
    if len(scored) < 2:
        names = {t for _, _, t, _ in scored}
        scored += [(1, rank, t, r) for rank, t, r in loose if t not in names][:2 - len(scored)]
    out, seen = [], set()
    for _, _, t, r in sorted(scored, key=lambda x: (x[0], x[1])):
        if t in seen:
            continue
        seen.add(t)
        name = t.split(":", 1)[1]
        out.append({"title": f"{name} recipe (Wikibooks Cookbook)"[:160],
                    "url": "https://en.wikibooks.org/wiki/" + urllib.parse.quote(t.replace(" ", "_"), safe=":"),
                    "snippet": strip(r.get("snippet") or "")[:300]})
    return out[:4]


def wikijunior(q, page, ua):
    out = []
    for r in _mw_search("en.wikibooks.org", f"{q} prefix:Wikijunior", ua, 8, 0, "WIKIBOOKS_URL") if page == 1 else []:
        t = str(r.get("title") or "")
        if not t.startswith("Wikijunior"):
            continue
        url = "https://en.wikibooks.org/wiki/" + urllib.parse.quote(t.replace(" ", "_"))
        out.append({"title": t.replace("Wikijunior:", "").replace("/", ": ")[:160], "authors": ["Wikijunior"], "year": "", "editions": 0,
                    "url": url, "cover": "", "subjects": strip(r.get("snippet") or "")[:300], "free": True, "via": "Wikijunior (for kids)", "read": url})
    return out


TRAVEL = re.compile(r"^(?:travel guide (?:to|for) |things to do in |what to do in |visiting |visit |trip to |vacation in |where to stay in )(.{2,60})$|"
                    r"^(.{2,60}?) (?:travel guide|travel|tourism|things to do|attractions|vacation)$", re.I)


def travel_place(q):
    m = TRAVEL.match((q or "").strip().rstrip("?"))
    if not m:
        return ""
    return (m.group(1) or m.group(2) or "").strip()


def wikivoyage(place, ua):
    base = env("WIKIVOYAGE_URL", "https://en.wikivoyage.org/w/api.php")
    data = _json(base + "?" + _q({"action": "query", "prop": "extracts|pageimages", "exintro": 1, "explaintext": 1, "exsentences": 3,
                                  "piprop": "thumbnail", "pithumbsize": 400, "redirects": 1, "titles": place, "format": "json", "formatversion": 2}), ua)
    pages = ((data.get("query") or {}).get("pages")) or []
    p = pages[0] if pages else {}
    if p.get("missing") or not p.get("extract"):
        return None
    return {"title": p["title"], "text": strip(p["extract"])[:480], "thumb": ((p.get("thumbnail") or {}).get("source") or ""),
            "url": "https://en.wikivoyage.org/wiki/" + urllib.parse.quote(p["title"].replace(" ", "_"))}


# ------------------------------------------------------------- Datamuse ----

WORDS_Q = [
    (re.compile(r"^(?:what )?(?:words? (?:that )?rhym(?:e|es|ing) with|rhymes? (?:for|with)) [\"“]?([a-z' -]{2,30}?)[\"”]?\??$", re.I), "rel_rhy", "Words that rhyme with"),
    (re.compile(r"^(?:another word for|other words for|synonyms? (?:for|of)|a word for|what(?:'s| is) another word for) [\"“]?([a-z' -]{2,40}?)[\"”]?\??$", re.I), "ml", "Other words for"),
    (re.compile(r"^(?:antonyms? (?:for|of)|opposite of|the opposite of|what(?:'s| is) the opposite of) [\"“]?([a-z' -]{2,30}?)[\"”]?\??$", re.I), "rel_ant", "Opposites of"),
    (re.compile(r"^words? (?:that )?(?:sound|sounds) like [\"“]?([a-z' -]{2,30}?)[\"”]?\??$", re.I), "sl", "Words that sound like"),
]


def words_query(q):
    s = re.sub(r"\s+", " ", (q or "").strip())
    for pat, rel, label in WORDS_Q:
        m = pat.match(s)
        if m:
            return rel, m.group(1).strip().lower(), label
    return None


def datamuse(rel, word, ua):
    base = env("DATAMUSE_URL", "https://api.datamuse.com/words")
    data = _json(base + "?" + _q({rel: word, "max": 40}), ua)
    words = [str(d.get("word")) for d in data if isinstance(d, dict) and re.fullmatch(r"[a-z' -]{1,30}", str(d.get("word", "")))]
    return [w for w in words if w != word][:30]


# ---------------------------------------------- iNaturalist and GBIF ----

def inat_taxa(q, ua):
    base = env("INAT_URL", "https://api.inaturalist.org/v1/")
    data = _json(base + "taxa?" + _q({"q": q, "per_page": 12, "is_active": "true"}), ua)
    return [r for r in (data.get("results") or []) if isinstance(r, dict) and r.get("id")]


def img_inat(q, page, ua, safe="strict"):
    if page > 1:
        return []
    out = []
    for r in inat_taxa(q, ua):
        ph = r.get("default_photo") or {}
        thumb = str(ph.get("medium_url") or ph.get("url") or "")
        if not thumb.startswith("http"):
            continue
        common = strip(r.get("preferred_common_name") or "")
        title = f"{common.capitalize()} ({r.get('name')})" if common else str(r.get("name") or "")
        lic = str(ph.get("license_code") or "").upper()
        out.append({"title": title[:160], "page": f"https://www.inaturalist.org/taxa/{int(r['id'])}", "thumb": thumb,
                    "site": "iNaturalist", "credit": strip(ph.get("attribution") or "")[:90],
                    "license": ("CC " + lic.replace("CC-", "")) if lic and lic != "CC0" else ("CC0" if lic == "CC0" else "See rights"), "src": "inat"})
    return out




def species_card(q, ua, gbif_on=True):
    """A species card when a search names a plant or animal closely: photo, names, links."""
    words = q.strip().lower()
    if len(words) > 50 or len(words.split()) > 5:
        return None
    taxa = inat_taxa(re.sub(r"\b(facts|about|info|information|pictures?|photos?)\b", "", words).strip() or words, ua)
    if not taxa:
        return None
    t = taxa[0]
    common = strip(t.get("preferred_common_name") or "").lower()
    sci = str(t.get("name") or "")
    plain = re.sub(r"\b(facts|about|info|information|pictures?|photos?|the|a|an)\b", " ", words)
    plain = re.sub(r"s\b", "", re.sub(r"\s+", " ", plain).strip())
    names = {re.sub(r"s\b", "", common), sci.lower()}
    if plain not in names or t.get("rank") not in ("species", "genus", "subspecies", "family", "order"):
        return None
    ph = t.get("default_photo") or {}
    card = {"common": common, "sci": sci, "rank": t.get("rank"), "inat": f"https://www.inaturalist.org/taxa/{int(t['id'])}",
            "thumb": str(ph.get("medium_url") or ""), "credit": strip(ph.get("attribution") or "")[:120],
            "obs": t.get("observations_count") or 0, "wiki": str(t.get("wikipedia_url") or ""), "gbif": "", "status": ""}
    cs = t.get("conservation_status") or {}
    if isinstance(cs, dict) and cs.get("status_name"):
        card["status"] = strip(str(cs["status_name"])).capitalize()
    if gbif_on and sci:
        try:
            g = _json(env("GBIF_URL", "https://api.gbif.org/v1/") + "species/match?" + _q({"name": sci}), ua)
            if g.get("usageKey") and g.get("matchType") in ("EXACT", "FUZZY"):
                card["gbif"] = f"https://www.gbif.org/species/{int(g['usageKey'])}"
        except Exception:
            pass
    return card


# --------------------------------------------------------------- PubChem ----

CHEM_Q = re.compile(r"^(?:what is the |what's the )?(?:chemical |molecular )?(formula|molecular weight|molar mass|structure)(?: of| for) ([a-z0-9 ,()'-]{2,50}?)\??$|"
                    r"^([a-z0-9 ,()'-]{2,40}?) (?:chemical |molecular )?(formula|molecular weight|molar mass)$", re.I)


def chem_query(q):
    m = CHEM_Q.match(re.sub(r"\s+", " ", (q or "").strip()))
    if not m:
        return None
    if re.search(r"\b(quadratic|area|volume|perimeter|slope|distance|circle|triangle|square|rectangle|sphere|cylinder|cone|speed|velocity|"
                 r"density|force|momentum|energy|power|interest|percent|percentage|average|mean|standard deviation|probability|pythagorean|"
                 r"midpoint|circumference|surface area|compound interest|bmi|one|excel|sheets|spreadsheet|baby|infant|pressure|work|acceleration)\b", q, re.I):
        return None
    what = (m.group(1) or m.group(4) or "").lower()
    name = (m.group(2) or m.group(3) or "").strip()
    return name, what


def pubchem(name, ua):
    base = env("PUBCHEM_URL", "https://pubchem.ncbi.nlm.nih.gov/rest/pug/")
    data = _json(base + "compound/name/" + urllib.parse.quote(name, safe="") + "/property/MolecularFormula,MolecularWeight,IUPACName,Title/JSON", ua)
    props = ((data.get("PropertyTable") or {}).get("Properties")) or []
    if not props:
        return None
    p = props[0]
    cid = int(p.get("CID") or 0)
    if not cid:
        return None
    return {"cid": cid, "formula": str(p.get("MolecularFormula") or ""), "weight": str(p.get("MolecularWeight") or ""),
            "iupac": str(p.get("IUPACName") or ""), "title": str(p.get("Title") or name),
            "png": f"{base}compound/cid/{cid}/PNG?image_size=300x300", "url": f"https://pubchem.ncbi.nlm.nih.gov/compound/{cid}"}


# ---------------------------------------- REST Countries and World Bank ----

COUNTRY_Q = re.compile(r"^(?:facts about |information about |info about )?(?:the )?([a-z .'-]{3,40}?)(?: country)?(?: facts| flag| currency| info| information| gdp| economy)$|"
                       r"^(?:flag|currency|gdp|languages?|official language) of (?:the )?([a-z .'-]{3,40})$|"
                       r"^what (?:currency|language|languages) (?:does|do they use in|do they speak in|is spoken in|is used in) (?:the )?([a-z .'-]{3,40}?)(?: use| speak)?\??$", re.I)


def country_query(q):
    m = COUNTRY_Q.match(re.sub(r"\s+", " ", (q or "").strip().rstrip("?")))
    if not m:
        return ""
    return (m.group(1) or m.group(2) or m.group(3) or "").strip()


COUNTRY_TYPES = {"Q6256", "Q3624078", "Q7275", "Q1763527", "Q112099", "Q51576574", "Q161243", "Q15634554"}


def _claims_vals(claims, pid):
    """The values of one Wikidata property, preferred rank first, deprecated ones left out."""
    cs = [c for c in claims.get(pid) or [] if c.get("rank") != "deprecated"]
    pref = [c for c in cs if c.get("rank") == "preferred"]
    return [((c.get("mainsnak") or {}).get("datavalue") or {}).get("value") for c in (pref or cs)]


def country(name, ua):
    """Country facts from Wikidata (no key; CC0), plus GDP from the World Bank. REST Countries
    retired its free v3.1 API in 2026, so Wysp asks Wikidata directly."""
    wp = env("WIKIPEDIA_API_URL", "https://en.wikipedia.org/w/api.php")
    pages = (_json(wp + "?" + _q({"action": "query", "prop": "pageprops", "ppprop": "wikibase_item", "redirects": 1,
                                   "titles": name[:1].upper() + name[1:], "format": "json", "formatversion": 2}), ua).get("query") or {}).get("pages") or []
    if isinstance(pages, dict):
        pages = list(pages.values())
    qid = ((pages[0] if pages else {}).get("pageprops") or {}).get("wikibase_item", "")
    title = (pages[0] if pages else {}).get("title", name)
    if not re.fullmatch(r"Q\d+", qid or ""):
        return None
    wd = env("WIKIDATA_URL", "https://www.wikidata.org/w/api.php")
    ent = (_json(wd + "?" + _q({"action": "wbgetentities", "ids": qid, "props": "claims|labels|descriptions", "languages": "en", "format": "json"}), ua)
           .get("entities") or {}).get(qid) or {}
    claims = ent.get("claims") or {}
    kinds = {v.get("id") for v in _claims_vals(claims, "P31") if isinstance(v, dict)}
    if not kinds & COUNTRY_TYPES:
        return None
    ids = lambda pid, n=4: [v.get("id") for v in _claims_vals(claims, pid)[:n] if isinstance(v, dict) and v.get("id")]
    capital, langs, money, cont = ids("P36", 2), ids("P37", 5), ids("P38", 2), ids("P30", 2)
    need = [x for x in capital + langs + money + cont if x]
    labels = {}
    if need:
        got = (_json(wd + "?" + _q({"action": "wbgetentities", "ids": "|".join(dict.fromkeys(need)), "props": "labels", "languages": "en",
                                     "format": "json"}), ua).get("entities") or {})
        labels = {k: ((v.get("labels") or {}).get("en") or {}).get("value", "") for k, v in got.items()}
    lab = lambda xs: ", ".join(labels[x] for x in xs if labels.get(x))
    pop, pop_t = 0, ""
    for c in claims.get("P1082") or []:
        if c.get("rank") == "deprecated":
            continue
        v = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value") or {}
        t = str((((c.get("qualifiers") or {}).get("P585") or [{}])[0].get("datavalue") or {}).get("value", {}).get("time", ""))
        try:
            amount = int(float(str(v.get("amount", "0")).lstrip("+")))
        except ValueError:
            continue
        if c.get("rank") == "preferred" or t > pop_t:
            pop, pop_t = amount, t
            if c.get("rank") == "preferred":
                break
    area = 0.0
    for v in _claims_vals(claims, "P2046"):
        if isinstance(v, dict) and str(v.get("unit", "")).endswith("/Q712226"):     # square kilometre
            try:
                area = float(str(v.get("amount", "0")).lstrip("+"))
                break
            except ValueError:
                pass
    flag_file = next((v for v in _claims_vals(claims, "P41") if isinstance(v, str)), "")
    flag = ("https://commons.wikimedia.org/wiki/Special:FilePath/" + urllib.parse.quote(flag_file.replace(" ", "_")) + "?width=320") if flag_file else ""
    iso3 = next((v for v in _claims_vals(claims, "P298") if isinstance(v, str)), "")
    out = {"name": ((ent.get("labels") or {}).get("en") or {}).get("value") or title, "official": "", "capital": lab(capital),
           "population": pop, "area": area, "region": lab(cont), "languages": lab(langs),
           "currencies": lab(money), "flag": flag, "flag_alt": "", "cca3": iso3, "gdp": None, "gdp_year": "", "qid": qid}
    if re.fullmatch(r"[A-Z]{3}", out["cca3"]):
        try:
            wb = _json(env("WORLDBANK_URL", "https://api.worldbank.org/v2/") + f"country/{out['cca3']}/indicator/NY.GDP.MKTP.CD?"
                       + _q({"format": "json", "mrnev": 1}), ua)
            row = (wb[1] or [{}])[0] if isinstance(wb, list) and len(wb) > 1 and wb[1] else {}
            if row.get("value"):
                out["gdp"], out["gdp_year"] = float(row["value"]), str(row.get("date") or "")
        except Exception:
            pass
    return out


# --------------------------------------------------------- Frankfurter ----

def rates(base_cur, ua):
    """Today's reference rates (European Central Bank, via Frankfurter): ({"EUR": 0.92, ...}, "2026-12-04")."""
    base = env("FRANKFURTER_URL", "https://api.frankfurter.dev/v1/latest")
    data = _json(base + "?" + _q({"base": base_cur}), ua)
    r = {k: float(v) for k, v in (data.get("rates") or {}).items() if re.fullmatch(r"[A-Z]{3}", k)}
    r[base_cur] = 1.0
    return r, str(data.get("date") or "")


# ---------------------------------------------------------------- Images ----

def img_vam(q, page, ua, safe="strict"):
    base = env("VAM_URL", "https://api.vam.ac.uk/v2/objects/search")
    data = _json(base + "?" + _q({"q": q, "page": page, "page_size": 20, "images_exist": 1}), ua)
    out = []
    for r in data.get("records") or []:
        sysno = str(r.get("systemNumber") or "")
        imgs = r.get("_images") or {}
        iiif = str(imgs.get("_iiif_image_base_url") or "")
        thumb = (iiif.rstrip("/") + "/full/!400,400/0/default.jpg") if iiif.startswith("http") else str(imgs.get("_primary_thumbnail") or "")
        title = strip(r.get("_primaryTitle") or r.get("objectType") or "")
        if not re.fullmatch(r"[A-Z0-9]{4,20}", sysno) or not thumb.startswith("http") or not title or not _title_ok(title, safe):
            continue
        out.append({"title": title[:160], "page": f"https://collections.vam.ac.uk/item/{sysno}/", "thumb": thumb,
                    "site": "V&A Museum", "credit": strip((r.get("_primaryMaker") or {}).get("name") or "")[:80],
                    "license": "© Victoria and Albert Museum, London", "src": "vam"})
    return out


def img_wellcome(q, page, ua, safe="strict"):
    base = env("WELLCOME_URL", "https://api.wellcomecollection.org/catalogue/v2/images")
    data = _json(base + "?" + _q({"query": q, "page": page, "pageSize": 20}), ua)
    out = []
    for r in data.get("results") or []:
        src = r.get("source") or {}
        title = strip(src.get("title") or "")
        info = str((r.get("thumbnail") or {}).get("url") or "")
        wid = str(src.get("id") or "")
        if not title or not info.startswith("http") or not re.fullmatch(r"[a-z0-9]{6,12}", wid) or not _title_ok(title, safe):
            continue
        thumb = re.sub(r"/info\.json$", "", info) + "/full/!400,400/0/default.jpg"
        lic = ((r.get("locations") or [{}])[0].get("license") or {})
        out.append({"title": title[:160], "page": f"https://wellcomecollection.org/works/{wid}", "thumb": thumb,
                    "site": "Wellcome Collection", "credit": "", "license": strip(lic.get("label") or "See rights")[:60], "src": "wellcome"})
    return out


def img_sciencemuseum(q, page, ua, safe="strict"):
    base = env("SMG_URL", "https://collection.sciencemuseumgroup.org.uk/search/images")
    data = rested("smg", _json, base + "?" + _q({"q": q, "page[number]": page - 1, "page[size]": 20}), ua, {"Accept": "application/json"})
    out = []
    for r in data.get("data") or []:
        a = r.get("attributes") or {}
        title = strip(((a.get("summary") or {}).get("title")) or "")
        link = str((r.get("links") or {}).get("self") or "")
        media = (a.get("multimedia") or [{}])[0] if a.get("multimedia") else {}
        proc = media.get("@processed") or {}
        loc = str((proc.get("medium_thumbnail") or proc.get("large_thumbnail") or proc.get("medium") or {}).get("location") or "")
        if loc and not loc.startswith("http"):
            loc = "https://coimages.sciencemuseumgroup.org.uk/" + loc.lstrip("/").replace("images/", "", 1) if loc.startswith("images/") else \
                  "https://coimages.sciencemuseumgroup.org.uk/" + loc.lstrip("/")
        if not title or not loc.startswith("http") or not link.startswith("http") or not _title_ok(title, safe):
            continue
        out.append({"title": title[:160], "page": link.replace("http://", "https://", 1), "thumb": loc,
                    "site": "Science Museum Group", "credit": "", "license": "See rights", "src": "smg"})
    return out


# ---------------------------------------------------------------- Videos ----

def img_commons(q, page, ua, safe="strict"):
    """Pictures from Wikimedia Commons: over 100 million freely licensed photos and drawings. No key."""
    base = env("COMMONS_URL", "https://commons.wikimedia.org/w/api.php")
    data = _json(base + "?" + _q({"action": "query", "generator": "search", "gsrsearch": f"{q} filetype:bitmap", "gsrnamespace": 6,
                                  "gsrlimit": 30, "gsroffset": (page - 1) * 30, "prop": "imageinfo", "iiprop": "url|extmetadata",
                                  "iiurlwidth": 400, "format": "json", "formatversion": 2}), ua)
    out = []
    for p in sorted(((data.get("query") or {}).get("pages")) or [], key=lambda p: p.get("index", 0)):
        ii = (p.get("imageinfo") or [{}])[0]
        md = ii.get("extmetadata") or {}
        title = re.sub(r"^File:|\.(jpe?g|png|gif|tiff?|webp)$", "", str(p.get("title") or ""), flags=re.I).replace("_", " ")
        desc = strip((md.get("ImageDescription") or {}).get("value", ""))[:200]
        thumb, link = str(ii.get("thumburl") or ""), str(ii.get("descriptionurl") or "")
        if not title or not thumb.startswith("http") or not link.startswith("https://") or not _title_ok(title + " " + desc, safe):
            continue
        out.append({"title": title[:160], "page": link, "thumb": thumb, "site": "Wikimedia Commons",
                    "credit": strip((md.get("Artist") or {}).get("value", ""))[:80],
                    "license": strip((md.get("LicenseShortName") or {}).get("value", ""))[:40], "desc": desc, "src": "commons"})
    return out


def vid_commons(q, page, ua, safe="strict"):
    base = env("COMMONS_URL", "https://commons.wikimedia.org/w/api.php")
    data = _json(base + "?" + _q({"action": "query", "generator": "search", "gsrsearch": f"{q} filetype:video", "gsrnamespace": 6,
                                  "gsrlimit": 20, "gsroffset": (page - 1) * 20, "prop": "imageinfo", "iiprop": "url|extmetadata",
                                  "iiurlwidth": 320, "format": "json", "formatversion": 2}), ua)
    out = []
    for p in sorted(((data.get("query") or {}).get("pages")) or [], key=lambda p: p.get("index", 0)):
        ii = (p.get("imageinfo") or [{}])[0]
        md = ii.get("extmetadata") or {}
        title = re.sub(r"^File:|\.(webm|ogv|ogg|mpg|mpeg)$", "", str(p.get("title") or ""), flags=re.I).replace("_", " ")
        thumb, link = str(ii.get("thumburl") or ""), str(ii.get("descriptionurl") or "")
        if not title or not link.startswith("https://") or not _title_ok(title + " " + strip((md.get("ImageDescription") or {}).get("value", "")), safe):
            continue
        out.append({"title": title[:160], "page": link, "thumb": thumb if thumb.startswith("http") else "",
                    "site": "Wikimedia Commons", "credit": strip((md.get("Artist") or {}).get("value", ""))[:80],
                    "license": strip((md.get("LicenseShortName") or {}).get("value", ""))[:40], "desc": "", "date": "",
                    "src": "commons"})
    return out


# ----------------------------------------------------------------- Audio ----

def aud_radio(q, page, ua, safe="strict"):
    base = env("RADIOBROWSER_URL", "https://all.api.radio-browser.info/json/stations/search")
    data = _json(base + "?" + _q({"name": q, "limit": 20, "offset": (page - 1) * 20, "hidebroken": "true", "order": "clickcount", "reverse": "true"}), ua)
    out = []
    for r in data if isinstance(data, list) else []:
        name = strip(r.get("name") or "")
        home = str(r.get("homepage") or "")
        if not name or not home.startswith("https://") or not _title_ok(name + " " + str(r.get("tags") or ""), safe):
            continue
        out.append({"title": name[:120], "page": home, "thumb": "", "site": "Radio Browser · live radio",
                    "credit": " · ".join(x for x in (strip(r.get("country") or ""), strip(r.get("language") or "")) if x)[:80],
                    "license": "", "duration": "Live", "desc": ", ".join(str(r.get("tags") or "").split(",")[:4]), "date": "", "src": "radio"})
    return out


# ------------------------------------------------------------------ News ----

# GDELT asks for at most one request every 5 seconds
# and often takes 10+ seconds to answer, so asking it while a visitor waits never worked (36 of 36 timed out).
# Now one background worker asks GDELT, one search at a time, at least 6 seconds apart, with a long timeout;
# answers are kept for an hour, so a News search shows GDELT's stories once they've arrived (the same search
# again, or anyone else's). Only the search words are sent, as before. After a "too many requests" answer the
# worker waits a minute, then longer.
GDELT_GAP = 6.0
GDELT_TTL = 3600
_gd_lock = threading.Lock()
_gd_cache = {}                       # search -> (expires, stories)
_gd_queue = []                       # searches waiting, oldest first (at most 40)
_gd_wake = threading.Event()
_gd_state = {"thread": None, "pause_until": 0.0, "refusals": 0}


def _gdelt_fetch(q, ua):
    base = env("GDELT_URL", "https://api.gdeltproject.org/api/v2/doc/doc")
    data = _json(base + "?" + _q({"query": f"{q} sourcelang:english", "mode": "artlist", "format": "json", "maxrecords": 20,
                                  "timespan": "3months", "sort": "hybridrel"}), ua, timeout=12)
    out = []
    for a in data.get("articles") or []:
        url, title = str(a.get("url") or ""), strip(a.get("title") or "")
        if not url.startswith("https://") or not title:
            continue
        when = None
        m = re.fullmatch(r"(\d{8})T(\d{6})Z", str(a.get("seendate") or ""))
        if m:
            when = dt.datetime.strptime(m.group(1) + m.group(2), "%Y%m%d%H%M%S")
        img = str(a.get("socialimage") or "")
        out.append({"title": title[:200], "url": url, "desc": "", "source": strip(a.get("domain") or "GDELT")[:60] + " · via GDELT",
                    "when": when, "image": img if img.startswith("https://") else ""})
    return out


def gdelt_pause(refusals):
    """Seconds to leave GDELT alone after this many refusals in a row."""
    return min(6 * 3600, 300 * 2 ** max(0, refusals - 1))


def _gdelt_worker(ua, record):
    last = 0.0
    while True:
        _gd_wake.wait(60)
        _gd_wake.clear()
        while True:
            with _gd_lock:
                if not _gd_queue:
                    break
                q = _gd_queue[0]
            now = time.time()
            wait = max(last + GDELT_GAP, _gd_state["pause_until"]) - now
            if wait > 0:
                time.sleep(wait)
            last = time.time()
            try:
                stories = _gdelt_fetch(q, ua)
                ok = True
            except Exception as ex:
                stories, ok = None, False
                code = getattr(ex, "code", None)
                if record:
                    record(ex, time.time() - last)
                if code in (403, 429) or isinstance(ex, ValueError):      # GDELT sometimes says "slow down" as plain text
                    # A 1-minute pause was too short (most calls were still refused): rest 5 minutes after a
                    # refusal, doubling up to 6 hours while it keeps refusing.
                    _gd_state["refusals"] += 1
                    _gd_state["pause_until"] = time.time() + gdelt_pause(_gd_state["refusals"])
                    continue          # try the same search again after the pause
            if ok:
                _gd_state["refusals"] = 0
                if record:
                    record(None, time.time() - last)
            with _gd_lock:
                if _gd_queue and _gd_queue[0] == q:
                    _gd_queue.pop(0)
                if stories is not None:
                    if len(_gd_cache) > 2000:
                        for k in [k for k, v in _gd_cache.items() if v[0] < time.time()] or list(_gd_cache)[:500]:
                            _gd_cache.pop(k, None)
                    _gd_cache[q] = (time.time() + GDELT_TTL, stories)


def news_gdelt(q, ua, record=None):
    """GDELT's stories for this search if they've already arrived (within the hour), else [] and the search is
    queued for the background worker. Never waits on GDELT."""
    q = " ".join((q or "").lower().split())[:120]
    if not q:
        return []
    with _gd_lock:
        hit = _gd_cache.get(q)
        if hit and hit[0] > time.time():
            return hit[1]
        if q not in _gd_queue:
            if len(_gd_queue) >= 40:
                _gd_queue.pop(0)          # the oldest waiting search gives way
            _gd_queue.append(q)
        if _gd_state["thread"] is None:
            _gd_state["thread"] = threading.Thread(target=_gdelt_worker, args=(ua, record), daemon=True, name="gdelt")
            _gd_state["thread"].start()
    _gd_wake.set()
    return []


# ----------------------------------------------------- related searches ----

def related_titles(title, q, lang, ua):
    """Articles Wikipedia itself says are like this one ("morelike"), for "Related searches"."""
    base = env("WIKIPEDIA_URL", f"https://{lang}.wikipedia.org/w/api.php")
    term = f'morelike:"{title}"' if title else q
    data = _json(base + "?" + _q({"action": "query", "list": "search", "srsearch": term, "srlimit": 10, "srnamespace": 0,
                                  "srprop": "", "format": "json", "formatversion": 2}), ua)
    out = []
    for r in ((data.get("query") or {}).get("search")) or []:
        t = str(r.get("title") or "")
        if not t or t.lower() in (title.lower(), q.lower()) or re.search(r"^(list of|index of|outline of|timeline of)|\(disambiguation\)", t, re.I):
            continue
        out.append(t)
    return out[:8]


# ------------------------------------------------------------ Marginalia ----

_marg_pause = [0.0]
_marg_busy = [0]          # "busy" answers in a row, for the growing rest
MARG_STATS = {"ok": 0, "busy": 0, "errors": 0, "resting": 0}    # since the server started, for the test report


class Resting(RuntimeError):
    """Wysp skipped the source on purpose while it rests after a "too busy" answer; not a new error."""
    resting = True


def marginalia_resting():
    """Seconds left in Marginalia's rest (0 when it can be asked)."""
    return max(0.0, _marg_pause[0] - time.time())


def web_marginalia(q, page, n, safe, key, ua):
    """Marginalia Search: an independent index of the small, non-commercial web (CC BY-NC-SA 4.0).
    Without a key of our own we use their shared “public” key, which is often busy."""
    base = env("MARGINALIA_URL", "https://api2.marginalia-search.com/search")
    params = {"query": q, "count": min(100, max(1, n)), "page": page}
    if safe != "off":
        params["nsfw"] = 1
    if time.time() < _marg_pause[0]:
        MARG_STATS["resting"] += 1
        raise Resting("resting a few minutes after Marginalia said it was busy" + ("" if key else " (the shared public key; your own key would help)"))
    try:
        data = _json(base + "?" + _q(params), ua, {"API-Key": key or "public"})
    except urllib.error.HTTPError as ex:
        if ex.code in (429, 503):
            # The shared "public" key has one rate limit for everyone; back off instead of adding to the queue.
            # The first busy answer rests a minute; busy again right after doubles it, up to 15 minutes. One good answer resets it.
            MARG_STATS["busy"] += 1
            _marg_busy[0] += 1
            _marg_pause[0] = time.time() + min(900, 60 * 2 ** (_marg_busy[0] - 1))
        else:
            MARG_STATS["errors"] += 1
        raise
    except Exception:
        MARG_STATS["errors"] += 1
        raise
    _marg_busy[0] = 0
    MARG_STATS["ok"] += 1
    out = []
    for r in data.get("results") or []:
        url = str(r.get("url") or "")
        if url.startswith(("http://", "https://")):
            out.append({"title": strip(r.get("title") or url)[:200], "url": url, "snippet": strip(r.get("description") or "")[:400]})
    return out


def web_wiby(q, page, safe, ua):
    """Wiby: a hand-built index of the hobbyist, non-commercial "classic" web. Its JSON terms ask that results
    link back to wiby.me, so Wysp names it beside each result and links it on the About page."""
    base = env("WIBY_URL", "https://wiby.me/json/")
    params = {"q": q}
    if page > 1:
        params["p"] = page
    if safe == "off":
        params["nsfw"] = ""          # SafeSearch off: no narrowing
    data = _json(base + "?" + _q(params), ua)
    rows = data if isinstance(data, list) else (data.get("results") or data.get("Results") or []) if isinstance(data, dict) else []
    out = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        k = {str(a).lower(): b for a, b in r.items()}
        url = str(k.get("url") or "")
        if url.startswith(("http://", "https://")):
            out.append({"title": strip(k.get("title") or url)[:200], "url": url, "snippet": strip(k.get("snippet") or k.get("description") or "")[:400]})
    return out


# ------------------------------------------------- National Park Service ----

PARK_WORDS = re.compile(r"\bnational (park|monument|historic(al)? site|historical park|seashore|lakeshore|recreation area|preserve|"
                        r"memorial|battlefield|military park|river|scenic trail|parkway)s?\b", re.I)


def nps_park(q, key, ua):
    """The best-matching park from the National Park Service, or None."""
    base = env("NPS_URL", "https://developer.nps.gov/api/v1/parks")
    data = _json(base + "?" + _q({"q": q, "limit": 5}), ua, {"X-Api-Key": key})
    want = set(re.findall(r"[a-z]{3,}", q.lower())) - {"national", "park", "parks", "the", "and", "monument", "visit", "hours", "near"}
    best, score = None, 0
    for p in data.get("data") or []:
        name = str(p.get("fullName") or "")
        have = set(re.findall(r"[a-z]{3,}", name.lower()))
        sc = len(want & have)
        if name and sc > score:
            best, score = p, sc
    if not best or score < max(1, len(want) // 2):
        return None
    img = next((i for i in best.get("images") or [] if str(i.get("url") or "").startswith("https://")), {})
    fees = best.get("entranceFees") or []
    fee = ""
    if fees:
        try:
            cost = float(fees[0].get("cost") or 0)
            fee = "Free" if cost == 0 else f"${cost:,.0f} ({strip(fees[0].get('title') or '')[:60]})"
        except (TypeError, ValueError):
            fee = ""
    return {"name": strip(best.get("fullName") or ""), "designation": strip(best.get("designation") or ""),
            "states": str(best.get("states") or "").replace(",", ", "), "text": strip(best.get("description") or "")[:520],
            "url": str(best.get("url") or ""), "fee": fee, "weather": strip(best.get("weatherInfo") or "")[:220],
            "thumb": str(img.get("url") or ""), "alt": strip(img.get("altText") or "")[:200], "credit": strip(img.get("credit") or "")[:80]}


# ------------------------------------------------------------- Wikiquote ----

QUOTES_Q = [re.compile(r"^(?:famous |best |some )?quotes? (?:by|from|of) (.{3,60}?)\??$", re.I),
            re.compile(r"^(.{3,60}?) (?:famous )?quotes?$", re.I),
            re.compile(r"^what did (.{3,60}?) say\??$", re.I)]
NOT_PERSON = re.compile(r"\b(love|life|inspirational|motivational|funny|friendship|success|happy|sad|good morning|birthday|short|"
                        r"car|insurance|price|stock|movie|day|of the day|bible|cute)\b", re.I)


def quotes_query(q):
    s = re.sub(r"\s+", " ", (q or "").strip())
    for pat in QUOTES_Q:
        m = pat.match(s)
        if m:
            who = m.group(1).strip(" \"“”'")
            if who and not NOT_PERSON.search(who):
                return who
    return ""


def _wiki_plain(t):
    t = re.sub(r"<ref[^>]*/>|<ref[^>]*>.*?</ref>|<!--.*?-->", "", t, flags=re.S)
    for _ in range(4):
        t = re.sub(r"\{\{[^{}]*\}\}", "", t)
    t = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", t)
    t = re.sub(r"\[https?://\S+ ([^\]]*)\]", r"\1", t)
    t = t.replace("'''", "").replace("''", "")
    t = re.sub(r"<br\s*/?>", " ", t, flags=re.I)
    return strip(re.sub(r"<[^>]+>", "", t)).strip()


STOP_SECTIONS = re.compile(r"(misattributed|disputed|about|quotes about|see also|external links|attributed|unsourced|sources|by others|"
                           r"quotations about|works about|notes|references|interviews about)", re.I)


def wikiquote(who, ua, safe="strict", limit=5):
    """Up to five sourced quotes from a person's Wikiquote page, word for word."""
    base = env("WIKIQUOTE_URL", "https://en.wikiquote.org/w/api.php")
    hits = (_json(base + "?" + _q({"action": "query", "list": "search", "srsearch": who, "srlimit": 3, "srnamespace": 0,
                                    "format": "json", "formatversion": 2}), ua).get("query") or {}).get("search") or []
    want = set(re.findall(r"[a-z]{2,}", who.lower()))
    for h in hits:
        title = str(h.get("title") or "")
        if not want or not want <= set(re.findall(r"[a-z]{2,}", title.lower())):
            continue
        wt = str(((_json(base + "?" + _q({"action": "parse", "page": title, "prop": "wikitext", "redirects": 1, "format": "json",
                                           "formatversion": 2}), ua).get("parse")) or {}).get("wikitext") or "")
        quotes, skip = [], False
        for line in wt.split("\n"):
            m = re.match(r"^(=+)\s*(.*?)\s*=+\s*$", line)
            if m:
                skip = bool(STOP_SECTIONS.search(m.group(2))) and len(m.group(1)) <= 3
                continue
            if skip or not re.match(r"^\*[^*:]", line):
                continue
            text = _wiki_plain(line[1:])
            if 20 <= len(text) <= 320 and _title_ok(text, safe):
                quotes.append(text)
            if len(quotes) >= limit:
                break
        if quotes:
            return {"name": title, "quotes": quotes, "url": "https://en.wikiquote.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))}
    return None


# --------------------------------------------------------- Podcast Index ----

def aud_podcasts(q, page, ua, safe, key, secret):
    """Podcasts from Podcast Index, the open podcast directory. Explicit shows only with SafeSearch off."""
    import hashlib
    base = env("PODCASTINDEX_URL", "https://api.podcastindex.org/api/1.0")
    now = str(int(time.time()))
    auth = hashlib.sha1((key + secret + now).encode()).hexdigest()
    params = {"q": q, "max": 40}
    url = base + "/search/byterm?" + _q(params) + ("&clean" if safe != "off" else "")
    data = _json(url, ua, {"X-Auth-Key": key, "X-Auth-Date": now, "Authorization": auth})
    out = []
    for f in data.get("feeds") or []:
        title = strip(f.get("title") or "")
        if not title or (safe != "off" and (f.get("explicit") or not _title_ok(title + " " + strip(f.get("description") or "")[:300], safe))):
            continue
        link = str(f.get("link") or "")
        fid = f.get("id")
        page_url = f"https://podcastindex.org/podcast/{fid}" if fid else link
        if not page_url.startswith("https://"):
            continue
        art = str(f.get("artwork") or f.get("image") or "")
        n = f.get("episodeCount") or 0
        out.append({"title": title[:120], "page": page_url, "thumb": art if art.startswith("http") else "",
                    "site": "Podcast Index · podcast", "credit": strip(f.get("author") or f.get("ownerName") or "")[:80],
                    "license": "", "duration": f"{n} episodes" if n else "Podcast", "desc": strip(f.get("description") or "")[:200],
                    "date": "", "src": "podcast"})
    start = (page - 1) * 20
    return out[start:start + 20]


def gdelt_pending(q):
    q = " ".join((q or "").lower().split())[:120]
    with _gd_lock:
        return q in _gd_queue
