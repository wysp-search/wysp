"""Search intents: health, going to a site, news and scores, comparisons.

Everything here follows Wysp's promises: no AI, nothing reworded, no verdicts,
nothing ranked by clicks, sources named and linked.

- Health: a MedlinePlus (US National Library of Medicine) summary for a condition
  or symptom search, quoted word for word, with a "not medical advice" note.
  MedlinePlus health topic summaries are public domain; NLM asks for the credit
  "Source: MedlinePlus, National Library of Medicine", no logo, no endorsement,
  at most 85 requests a minute (cached a day here).
- Going somewhere: the official site of a brand or service ("youtube", "gmail
  login"), from Wysp's own list or Wikidata's "official website" (P856).
- News: Wikipedia's Current events portal (written by volunteers, each line cites
  its newsroom; CC BY-SA), searched for the words typed. Scores: links to the
  official league scoreboard, the team's own site and the season article. No
  free, open source allows showing live scores, so Wysp links out.
- Comparisons: "X vs Y" gets the facts of both side by side from Wikidata (CC0).
  No winner, no recommendation, no product ranking: the visitor judges.
"""
import concurrent.futures as cf
import datetime as dt
import html
import re
import urllib.parse
import xml.etree.ElementTree as ET

import answers

_cached, _strip = answers._cached, answers._strip


def _get(*a, **k):
    return answers._get(*a, **k)


def _json(url, ua, timeout=None):
    return answers.json.loads(_get(url, ua, timeout=timeout).decode("utf-8", "replace"))
WD = "https://www.wikidata.org/w/api.php"
WP = "https://en.wikipedia.org/w/api.php"


def _wd_base():
    return answers.os.environ.get("WIKIDATA_URL", WD)


def _wp_base():
    return answers.os.environ.get("WIKIPEDIA_API_URL", WP)


def _words(s):
    return re.findall(r"[a-z0-9]+", (s or "").lower())


def _sing(w):
    return w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w


# ------------------------------------------------------------------ health ----
_HEALTH_STOP = set("""what whats is are the a an of for in on to do does did i my me you your can could should how why when who
which about with and or get got rid having have has am be being feel feeling cause causes caused causing symptom symptoms sign signs
treatment treatments treat treating cure cures cured remedy remedies home natural diagnosis diagnosed test tests risk risks factor
factors prevent prevention preventing contagious side effect effects long last lasts it its that this there early stages stage
common type types overview information info medlineplus definition""".split())
_HEALTH_CUE = re.compile(r"(?i)\b(symptoms?|signs? of|caus(?:e|es|ed)|treat(?:ment|ments|ed|ing)?|cures?|remed(?:y|ies)|diagnos\w*|"
                         r"contagious|side effects?|risk factors?|prevent\w*|disease|disorder|syndrome|infection|pain|ache)\b")


def health_topic_words(q):
    """'what are the symptoms of the flu' -> ['flu']; None when the search is long or has nothing left."""
    ws = [w for w in _words(q) if w not in _HEALTH_STOP]
    return ws if 0 < len(ws) <= 4 else None


_ml_lock, _ml_calls = answers.threading.Lock(), []


def medlineplus(term, ua):
    """MedlinePlus health topics for a search term: [{title, url, alts, summary, groups}]."""
    base = answers.os.environ.get("MEDLINEPLUS_URL", "https://wsearch.nlm.nih.gov/ws/query")

    def go():
        now = answers.time.time()
        with _ml_lock:
            _ml_calls[:] = [t for t in _ml_calls if t > now - 60]
            if len(_ml_calls) >= 60:          # NLM allows 85 a minute; stay well under (not cached, so it's tried again later)
                raise RuntimeError("MedlinePlus: over Wysp's own per-minute limit")
            _ml_calls.append(now)
        # Rettype=topic wraps everything in one <health-topic> element, so use the default
        # (brief) shape: <content name="title">, "altTitle", "FullSummary", "groupName", with markup escaped inside.
        params = {"db": "healthTopics", "term": term, "retmax": 5, "tool": "wysp"}
        root = ET.fromstring(_get(base + "?" + urllib.parse.urlencode(params), ua, "application/xml, text/xml", 2_000_000))
        out = []
        for doc in root.iter("document"):
            f = {}
            for c in doc.findall("content"):
                f.setdefault((c.get("name") or "").lower(), []).append("".join(c.itertext()))
            title = _strip((f.get("title") or [""])[0])
            summ = (f.get("fullsummary") or [""])[0]
            if title and doc.get("url", "").startswith("https://"):
                out.append({"title": title, "url": doc.get("url"), "alts": [_strip(a) for a in f.get("alttitle", [])],
                            "summary": summ, "groups": [_strip(g) for g in f.get("groupname", [])]})
        return out
    return _cached(("medlineplus", term.lower()), 86400, go)


def _same_name(ws, name):
    a = [_sing(w) for w in ws]
    b = [_sing(w) for w in _words(name)]
    return bool(a) and sorted(a) == sorted(b)


def health_topic(q, ua):
    """The MedlinePlus topic named exactly like what was searched ("flu", "symptoms of diabetes"), or None.
    An exact name (or one of MedlinePlus's own "also called" names) is required, so "apple" or
    "mercury the planet" never get a health card."""
    ws = health_topic_words(q)
    if not ws:
        return None
    for t in medlineplus(" ".join(ws), ua):
        if _same_name(ws, t["title"]) or any(_same_name(ws, a) for a in t["alts"]):
            return t
    return None


def summary_paras(summary_html, limit=620):
    """The first paragraphs of a MedlinePlus summary, word for word, cut at a sentence end."""
    paras = [_strip(p) for p in re.findall(r"(?is)<p[^>]*>(.*?)</p>", html.unescape(summary_html or ""))]
    paras = [p for p in paras if len(p) > 30]
    out, size = [], 0
    for p in paras:
        if size + len(p) > limit and out:
            break
        if len(p) > limit:
            cut = p[:limit]
            end = max(cut.rfind(". "), cut.rfind("? "))
            p = cut[:end + 1] if end > 80 else cut.rsplit(" ", 1)[0] + " …"
        out.append(p)
        size += len(p)
    return out


def health_card(q, ua, e, ok=lambda s: True):
    t = health_topic(q, ua)
    if not t:
        return ""
    paras = summary_paras(t["summary"])
    if not paras or not ok(t["title"] + " " + " ".join(paras)):
        return ""
    alts = [a for a in t["alts"] if a.lower() != t["title"].lower()][:4]
    body = "".join(f"<p>{e(p)}</p>" for p in paras)
    return (f'<aside class="answer health"><p class="a-q">Health topic</p><h2 class="a-word">{e(t["title"])}</h2>'
            f'{f"""<p class="muted small">Also called: {e(", ".join(alts))}</p>""" if alts else ""}'
            f'<div class="h-sum">{body}</div>'
            f'<p class="a-src"><a href="{e(t["url"])}" rel="noopener noreferrer">Read the whole page on MedlinePlus ↗</a></p>'
            f'<p class="h-note small"><b>General information, not medical advice.</b> For your own health, ask a doctor, nurse or pharmacist. '
            f'In an emergency, call 911 or your local emergency number.</p>'
            f'<p class="muted small">Source: MedlinePlus, National Library of Medicine. Quoted word for word.</p></aside>')


# ------------------------------------------------------------ going somewhere ----
_NAV_WORDS = re.compile(r"(?i)\b(log ?in|sign ?in|sign ?up|website|web site|homepage|home page|official site|go to|open|account)\b")
_DOMAIN = re.compile(r"(?i)^(?:https?://)?(?:www\.)?((?:[a-z0-9-]+\.)+(?:com|org|net|gov|edu|io|co|us|uk|ca|tv|app|me|ai|dev|info))/?$")


def nav_name(q):
    ql = " ".join(q.lower().strip().rstrip("?").split())
    return re.sub(r"^(?:go to|open|the)\s+|\s+(?:website|site|homepage|home page|login|log in|sign in|sign up|official site|account)$", "", ql)


def official_info(name, ua):
    """{'url', 'nav'} from Wikidata's official website (P856). nav is False for a person, place, living
    thing or creative work: their sites exist, but a plain name search there wants to learn about them."""
    def go():
        base = _wp_base()
        pages = _json(f"{base}?action=query&prop=pageprops&ppprop=wikibase_item|disambiguation&redirects=1&format=json&titles="
                      + urllib.parse.quote(name[:1].upper() + name[1:]), ua, timeout=4).get("query", {}).get("pages", {})
        qid = ""
        for p in pages.values():
            props = p.get("pageprops") or {}
            if "disambiguation" in props:
                return None
            qid = props.get("wikibase_item", "")
        if not qid:
            return None
        ent = _json(f"{_wd_base()}?action=wbgetentities&ids={qid}&props=claims&format=json", ua, timeout=4).get("entities", {}).get(qid, {})
        claims = ent.get("claims") or {}
        url = ""
        for c in claims.get("P856", []):
            v = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
            if isinstance(v, str) and v.startswith(("https://", "http://")) and c.get("rank") != "deprecated":
                url = v
                break
        if not url:
            return None
        kinds = {((c.get("mainsnak") or {}).get("datavalue") or {}).get("value", {}).get("id") for c in claims.get("P31", [])}
        person_place = "Q5" in kinds or any(p in claims for p in ("P625", "P569", "P225", "P577", "P50", "P57"))
        return {"url": url, "nav": not person_place, "qid": qid}
    return _cached(("official_info", name.lower()), 30 * 86400, go)


def go_target(q, official_sites, ua, wd=True):
    """(url, how) when the search is someone heading to a site, else None. how: 'list', 'wikidata' or 'typed'."""
    ql = nav_name(q)
    if not ql or len(ql) > 60:
        return None
    m = _DOMAIN.match(ql)
    if m and " " not in ql:
        return "https://" + m.group(1).lower() + "/", "typed"
    url = official_sites.get(ql)
    if url:
        return url, "list"
    if not wd or len(ql.split()) > 3 or compare_query(q) or re.search(r"\d{3,}|\?", q):
        return None
    try:
        info = official_info(ql, ua)
    except Exception:
        info = None
    if info and (info["nav"] or _NAV_WORDS.search(q)):
        return info["url"], "wikidata"
    return None


def host_of(url):
    return re.sub(r"^www\.", "", urllib.parse.urlsplit(url).hostname or "")


def go_box(q, official_sites, ua, e, wd=True):
    got = go_target(q, official_sites, ua, wd)
    if not got:
        return ""
    url, how = got
    host = host_of(url)
    why = {"list": "The official site, from Wysp's list of sites people head to.",
           "wikidata": "The official site, as listed on Wikidata, the open database behind Wikipedia.",
           "typed": "The address you typed."}[how]
    return (f'<aside class="answer go"><a class="go-link" href="{e(url)}" rel="noopener noreferrer">Go to <b>{e(host)}</b> '
            f'<span aria-hidden="true">↗</span></a><p class="muted small">{why}</p></aside>')


# ------------------------------------------------------------------- news ----
def _ce_clean(s):
    s = re.sub(r"(?s)<!--.*?-->|<ref[^>]*?/>|<ref[^>]*>.*?</ref>", "", s)
    for _ in range(3):
        s = re.sub(r"\{\{[^{}]*\}\}", "", s)
    s = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", s)
    s = re.sub(r"'{2,}", "", s)
    return s


_EXT = re.compile(r"\[(https?://[^\s\]]+)\s*([^\]]*)\]")


def current_events_day(day, ua):
    """One day of Wikipedia's Current events portal: [{text, url, sources, context, section, date}]."""
    title = f"Portal:Current events/{day.year} {day.strftime('%B')} {day.day}"
    base = answers.os.environ.get("WIKIPEDIA_INDEX_URL", "https://en.wikipedia.org/w/index.php")

    def go():
        try:
            raw = _get(base + "?" + urllib.parse.urlencode({"title": title, "action": "raw"}), ua, "text/plain", 1_000_000).decode("utf-8", "replace")
        except Exception as ex:
            if getattr(ex, "code", 0) == 404:
                return []
            raise
        return parse_current_events(raw, day)
    ttl = 1800 if day >= dt.date.today() - dt.timedelta(days=1) else 86400
    return _cached(("ce", day.isoformat()), ttl, go)


def parse_current_events(raw, day):
    lines = raw.splitlines()
    section, stack, out = "", [], []
    bullets = []
    for ln in lines:
        s = ln.strip()
        m = re.match(r"^(?:'''|;)\s*([^'*].*?)\s*(?:''')?$", s)
        if m and not s.startswith("*"):
            section = _ce_clean(m.group(1)).strip(" :")
            continue
        m = re.match(r"^(\*+)\s*(.*)$", s)
        if m:
            bullets.append((len(m.group(1)), m.group(2), section))
    for i, (depth, text, sec) in enumerate(bullets):
        stack = stack[:depth - 1]
        while len(stack) < depth - 1:
            stack.append("")
        srcs = [(u, _ce_clean(lbl).strip(" ()")) for u, lbl in _EXT.findall(text)]
        plain = _ce_clean(_EXT.sub("", text))
        plain = " ".join(re.sub(r"\(\s*\)", "", plain).split()).strip()
        stack.append(plain)
        leaf = i + 1 >= len(bullets) or bullets[i + 1][0] <= depth
        if leaf and len(plain) >= 40 and srcs:
            out.append({"text": plain[:400], "url": srcs[0][0], "sources": [l for _, l in srcs if l][:4],
                        "context": " › ".join(x for x in stack[:-1] if x)[:160], "section": sec, "date": day})
    return out


def current_events(ua, days=7):
    today = dt.date.today()
    want = [today - dt.timedelta(days=i) for i in range(days)]
    out = []
    with cf.ThreadPoolExecutor(max_workers=4) as ex:
        for got in ex.map(lambda d: _quiet(current_events_day, d, ua), want):
            out += got or []
    return out


def _quiet(fn, *a):
    try:
        return fn(*a)
    except Exception:
        return None


_NEWS_SKIP = {"news", "the", "a", "an", "of", "in", "on", "and", "latest", "today", "todays", "update", "updates", "headlines",
              "breaking", "score", "scores", "game", "games", "result", "results", "what", "happened", "whats", "is", "going"}


def news_words(q):
    return [w for w in re.findall(r"[a-z0-9']+", q.lower()) if w not in _NEWS_SKIP]


def current_events_search(q, ua, limit=12):
    """Current events lines (last 7 days) that mention every word searched for, newest day first,
    shaped like news items. The line itself is Wikipedia's; the link goes to the newsroom it cites."""
    words = news_words(q)
    if not words:
        return []
    out = []
    for it in sorted(current_events(ua), key=lambda x: x["date"], reverse=True):
        text = f'{it["text"]} {it["context"]}'.lower()
        if all(re.search(rf"\b{re.escape(w)}", text) for w in words):
            out.append({"title": it["text"][:240], "url": it["url"],
                        "desc": " › ".join(x for x in (it["section"], it["context"]) if x)[:200],
                        "source": f'Wikipedia Current events, {it["date"].strftime("%b %-d")}'
                                  + (f' · {", ".join(it["sources"][:2])}' if it["sources"] else ""),
                        "when": None, "image": "", "ce": True})
    return out[:limit]


# ----------------------------------------------------------------- scores ----
_SCORE_Q = re.compile(r"(?i)^(.+?)\s+(?:score|scores|game|games|result|results|standings|schedule|fixtures|match|matches|"
                      r"game (?:last night|today|tonight)|last night|tonight|today)(?:\s+(?:today|tonight|last night|now))?\??$")
# League -> (name, official scores page). Links only: nothing is read from these sites.
LEAGUES = {
    "nfl": ("NFL", "https://www.nfl.com/scores/"), "national football league": ("NFL", "https://www.nfl.com/scores/"),
    "nba": ("NBA", "https://www.nba.com/games"), "national basketball association": ("NBA", "https://www.nba.com/games"),
    "wnba": ("WNBA", "https://www.wnba.com/schedule"), "women's national basketball association": ("WNBA", "https://www.wnba.com/schedule"),
    "mlb": ("MLB", "https://www.mlb.com/scores"), "major league baseball": ("MLB", "https://www.mlb.com/scores"),
    "nhl": ("NHL", "https://www.nhl.com/scores"), "national hockey league": ("NHL", "https://www.nhl.com/scores"),
    "mls": ("MLS", "https://www.mlssoccer.com/schedule/scores"), "major league soccer": ("MLS", "https://www.mlssoccer.com/schedule/scores"),
    "nwsl": ("NWSL", "https://www.nwslsoccer.com/schedule/regular-season"), "national women's soccer league": ("NWSL", "https://www.nwslsoccer.com/schedule/regular-season"),
    "premier league": ("Premier League", "https://www.premierleague.com/results"), "epl": ("Premier League", "https://www.premierleague.com/results"),
    "la liga": ("LaLiga", "https://www.laliga.com/en-GB/laliga-easports/results"), "laliga": ("LaLiga", "https://www.laliga.com/en-GB/laliga-easports/results"),
    "bundesliga": ("Bundesliga", "https://www.bundesliga.com/en/bundesliga/matchday"),
    "serie a": ("Serie A", "https://www.legaseriea.it/en"), "ligue 1": ("Ligue 1", "https://ligue1.com/"),
    "champions league": ("UEFA Champions League", "https://www.uefa.com/uefachampionsleague/fixtures-results/"),
    "uefa champions league": ("UEFA Champions League", "https://www.uefa.com/uefachampionsleague/fixtures-results/"),
    "cfl": ("CFL", "https://www.cfl.ca/schedule/"), "canadian football league": ("CFL", "https://www.cfl.ca/schedule/"),
}


def score_query(q):
    """'eagles score' -> 'eagles'; 'nba scores' -> 'nba'; else ''."""
    m = _SCORE_Q.match(" ".join(q.strip().split()))
    if not m:
        return ""
    name = re.sub(r"(?i)^(?:the|what was the|what's the|whats the|who won the)\s+", "", m.group(1)).strip()
    return name if 0 < len(name.split()) <= 4 else ""


def team_info(name, ua):
    """A sports team on Wikidata: {label, title, site, league, sport, qid}, or None when the name isn't a team."""
    def go():
        base = _wp_base()
        res = _json(base + "?" + urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": name + " team",
                                                           "srlimit": 4, "format": "json", "srprop": ""}), ua, timeout=4)
        titles = [r["title"] for r in (res.get("query") or {}).get("search", []) if r.get("title")]
        ws = [_sing(w) for w in _words(name)]
        titles = [t for t in titles if all(any(_sing(x).startswith(w) for x in _words(t)) for w in ws)
                  and not re.search(r"(?i)\b(season|list of|draft|history of)\b", t)]
        if not titles:
            return None
        items = wiki_items([titles[0]], ua)
        qid = (items.get(titles[0]) or {}).get("qid")
        if not qid:
            return None
        ent = _json(f"{_wd_base()}?action=wbgetentities&ids={qid}&props=claims|labels&languages=en&format=json", ua, timeout=4)["entities"][qid]
        claims = ent.get("claims") or {}
        league = _first_item(claims, "P118")
        if not league:
            return None
        lab = _labels([league], ua)
        site = ""
        for c in claims.get("P856", []):
            v = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
            if isinstance(v, str) and v.startswith("http"):
                site = v
                break
        label = ((ent.get("labels") or {}).get("en") or {}).get("value") or titles[0]
        return {"label": label, "title": items[titles[0]]["title"], "site": site, "league": lab.get(league, ""), "qid": qid}
    return _cached(("team", name.lower()), 7 * 86400, go)


def season_article(team_label, ua, today=None):
    """This season's Wikipedia article for a team ("2026 Philadelphia Eagles season" or "2026–27 ... season")."""
    y = (today or dt.date.today()).year
    cands = [f"{y}–{str(y + 1)[2:]} {team_label} season", f"{y} {team_label} season", f"{y - 1}–{str(y)[2:]} {team_label} season"]
    got = wiki_items(cands, ua)
    for c in cands:
        if (got.get(c) or {}).get("qid") or (got.get(c) or {}).get("exists"):
            return got[c]["title"]
    return ""


# Live scores, using free keys pasted on the admin page. Both sources' terms allow showing scores on a site:
# BALLDONTLIE (US leagues; free plan 5 calls a minute, Teams and Games) and football-data.org
# (free plan: 12 top soccer competitions, 10 calls a minute; asks for the credit line below).
# One call per league is shared by every visitor and cached 2 minutes while games are on, 10 otherwise.
BDL = {"NBA": "https://api.balldontlie.io/v1", "NFL": "https://api.balldontlie.io/nfl/v1", "MLB": "https://api.balldontlie.io/mlb/v1",
       "NHL": "https://api.balldontlie.io/nhl/v1", "WNBA": "https://api.balldontlie.io/wnba/v1"}
FD_LEAGUES = {"Premier League": "PL", "LaLiga": "PD", "Bundesliga": "BL1", "Serie A": "SA", "Ligue 1": "FL1",
              "UEFA Champions League": "CL"}
_denied = {}


def _team_name(t):
    t = t or {}
    return t.get("full_name") or t.get("display_name") or t.get("shortName") or t.get("name") or ""


def bdl_games(league, key, ua, today=None):
    """Games from 4 days ago to 3 days ahead: [{home, away, hs, as_, state, status, when}]."""
    if not key or league not in BDL or _denied.get(league, 0) > answers.time.time():
        return []
    today = today or dt.date.today()

    def go():
        days = [(today + dt.timedelta(days=i)).isoformat() for i in range(-4, 4)]
        url = BDL[league] + "/games?" + urllib.parse.urlencode([("per_page", 100)] + [("dates[]", d) for d in days])
        req = answers.urllib.request.Request(url, headers={"User-Agent": ua, "Authorization": key, "Accept": "application/json"})
        try:
            with answers.urllib.request.urlopen(req, timeout=4) as r:
                data = answers.json.loads(r.read(3_000_000).decode("utf-8", "replace"))
        except answers.urllib.error.HTTPError as ex:
            if ex.code in (401, 403):
                _denied[league] = answers.time.time() + 6 * 3600     # not in this key's plan: stop asking for 6 hours
            raise
        out = []
        for g in data.get("data") or []:
            st = (g.get("status_state") or "").lower() or ("final" if str(g.get("status", "")).lower().startswith("final") else "scheduled")
            out.append({"home": _team_name(g.get("home_team")), "away": _team_name(g.get("visitor_team") or g.get("away_team")),
                        "hs": g.get("home_team_score"), "as_": g.get("visitor_team_score", g.get("away_team_score")),
                        "state": st, "status": str(g.get("status") or ""), "when": str(g.get("date") or "")[:10]})
        return out
    return _cached_live(("bdl", league, today.isoformat()), go)


def fd_games(code, key, ua, today=None):
    if not key or not code:
        return []
    today = today or dt.date.today()

    def go():
        url = (answers.os.environ.get("FOOTBALLDATA_URL", "https://api.football-data.org/v4") + f"/competitions/{code}/matches?"
               + urllib.parse.urlencode({"dateFrom": (today - dt.timedelta(days=4)).isoformat(), "dateTo": (today + dt.timedelta(days=3)).isoformat()}))
        req = answers.urllib.request.Request(url, headers={"User-Agent": ua, "X-Auth-Token": key, "Accept": "application/json"})
        with answers.urllib.request.urlopen(req, timeout=4) as r:
            data = answers.json.loads(r.read(3_000_000).decode("utf-8", "replace"))
        out = []
        for m in data.get("matches") or []:
            ft = ((m.get("score") or {}).get("fullTime") or {})
            stt = m.get("status", "")
            st = "final" if stt in ("FINISHED", "AWARDED") else "in_progress" if stt in ("IN_PLAY", "PAUSED", "LIVE") else "scheduled"
            out.append({"home": _team_name(m.get("homeTeam")), "away": _team_name(m.get("awayTeam")), "hs": ft.get("home"), "as_": ft.get("away"),
                        "state": st, "status": stt.replace("_", " ").title(), "when": str(m.get("utcDate") or "")[:10]})
        return out
    return _cached_live(("fd", code, today.isoformat()), go)


_live, _live_lock = {}, answers.threading.Lock()


def _cached_live(key, fn):
    now = answers.time.time()
    with _live_lock:
        hit = _live.get(key)
        if hit and hit[0] > now:
            return hit[1]
    val = fn()
    ttl = 120 if any(g["state"] == "in_progress" for g in val) else 600
    with _live_lock:
        _live[key] = (now + ttl, val)
    return val


def _same_team(name, label):
    a, b = _words(name), _words(label)
    return bool(a) and bool(b) and (a == b or a[-len(b):] == b or b[-len(a):] == a)


def pick_games(games, team_label="", today=None):
    """A team: its last 2 results and next game. A league: today's games, else the latest day's results and the next day's games."""
    today = (today or dt.date.today()).isoformat()
    if team_label:
        games = [g for g in games if _same_team(g["home"], team_label) or _same_team(g["away"], team_label)]
        done = [g for g in games if g["state"] != "scheduled"][-2:]
        nxt = [g for g in games if g["state"] == "scheduled"][:1]
        return done + nxt
    tod = [g for g in games if g["when"] == today]
    if tod:
        return tod[:12]
    past = [g for g in games if g["when"] < today and g["state"] != "scheduled"]
    last_day = past[-1]["when"] if past else ""
    fut = [g for g in games if g["when"] > today]
    next_day = fut[0]["when"] if fut else ""
    return [g for g in past if g["when"] == last_day][:8] + [g for g in fut if g["when"] == next_day][:6]


def game_li(g, e):
    try:
        day = dt.date.fromisoformat(g["when"]).strftime("%a %b %-d")
    except ValueError:
        day = ""
    if g["state"] == "scheduled":
        tm = g["status"] if re.search(r"\d:\d\d|\bET\b|PM|AM", g["status"]) else ""
        return f'<li class="gm sched"><span class="gm-t">{e(g["away"])} at {e(g["home"])}</span><span class="gm-s">{e(day)}{" · " + e(tm) if tm else ""}</span></li>'
    live = g["state"] == "in_progress"
    hs, as_ = g["hs"], g["as_"]
    tag = f'<b class="gm-live">Live</b> {e(g["status"])}' if live else "Final"
    return (f'<li class="gm"><span class="gm-t">{e(g["away"])} <b>{e(as_ if as_ is not None else "-")}</b>, '
            f'{e(g["home"])} <b>{e(hs if hs is not None else "-")}</b></span><span class="gm-s">{tag} · {e(day)}</span></li>')


def live_scores(league_name, keys, ua, team_label=""):
    """(games, credit html) from whichever key covers the league, or ([], "")."""
    if league_name in BDL and keys.get("balldontlie"):
        g = _quiet(bdl_games, league_name, keys["balldontlie"], ua) or []
        return pick_games(g, team_label), 'Scores from <a href="https://www.balldontlie.io" rel="noopener noreferrer">BALLDONTLIE</a>.'
    if league_name in FD_LEAGUES and keys.get("footballdata"):
        g = _quiet(fd_games, FD_LEAGUES[league_name], keys["footballdata"], ua) or []
        return pick_games(g, team_label), 'Football data provided by the <a href="https://www.football-data.org" rel="noopener noreferrer">Football-Data.org</a> API.'
    return [], ""



def scores_card(q, ua, e, ce_lines=None, keys=None):
    name = score_query(q)
    if not name:
        return ""
    league = LEAGUES.get(name.lower())
    links, head, team = [], "", None
    if league:
        head = f"{league[0]} scores"
        links.append((f"{league[0]} scores and schedule (official)", league[1]))
        season = _quiet(season_article, league[0], ua)
        if season:
            links.append((f"{season} on Wikipedia (results and standings, kept by volunteers)",
                          "https://en.wikipedia.org/wiki/" + urllib.parse.quote(season.replace(" ", "_"))))
    else:
        team = _quiet(team_info, name, ua)
        if not team:
            return ""
        head = f"{team['label']}: scores and schedule"
        lg = LEAGUES.get(team["league"].lower())
        if team["site"]:
            links.append((f"{team['label']} official site", team["site"]))
        if lg:
            links.append((f"{lg[0]} scores (official)", lg[1]))
        season = _quiet(season_article, team["label"], ua)
        if season:
            links.append((f"{season} on Wikipedia (results so far, kept by volunteers)",
                          "https://en.wikipedia.org/wiki/" + urllib.parse.quote(season.replace(" ", "_"))))
    if not links:
        return ""
    lg_name = league[0] if league else (LEAGUES.get((team or {}).get("league", "").lower()) or ("",))[0]
    games, credit = live_scores(lg_name, keys or {}, ua, (team or {}).get("label", "")) if lg_name else ([], "")
    games_h = f'<ul class="games">{"".join(game_li(g, e) for g in games)}</ul>' if games else ""
    lis = "".join(f'<li><a href="{e(u)}" rel="noopener noreferrer">{e(t)} ↗</a></li>' for t, u in links)
    recent = ""
    lines = [x for x in (ce_lines or []) if re.search(r"(?i)sport", x.get("desc", ""))][:3]
    if lines:
        recent = ('<p class="pos">Recent results on Wikipedia Current events</p><ul class="sc-recent">'
                  + "".join(f'<li>{e(x["title"])} <a href="{e(x["url"])}" rel="noopener noreferrer">{e(x["source"])}</a></li>' for x in lines) + "</ul>")
    note = (f'{credit} Scores can lag a few minutes; the official pages above are the record.' if games else
            "Wysp shows live scores once a free scores key is saved for this league; until then these go to the official pages.")
    return (f'<aside class="answer scores"><h2 class="a-word">{e(head)}</h2>{games_h}<ul class="sc-links">{lis}</ul>{recent}'
            f'<p class="muted small">{note}</p></aside>')


# ------------------------------------------------------------- comparisons ----
_CMP = [
    re.compile(r"(?i)^(?:what(?:'s| is| are)\s+)?(?:the\s+)?(?:main\s+)?differences?\s+between\s+(?:an?\s+|the\s+)?(.+?)\s+and\s+(?:an?\s+|the\s+)?(.+?)\??$"),
    re.compile(r"(?i)^(?:compare|comparing|comparison of|comparison between)\s+(?:an?\s+|the\s+)?(.+?)\s+(?:and|with|to|vs\.?|versus)\s+(?:an?\s+|the\s+)?(.+?)\??$"),
    re.compile(r"(?i)^(?:which is better[,:]?|what is better[,:]?|should i (?:get|buy|choose|pick|use|learn)|is it better to (?:get|buy|use))\s+(?:an?\s+|the\s+)?(.+?),?\s+or\s+(?:an?\s+|the\s+)?(.+?)\??$"),
    re.compile(r"(?i)^(?:an?\s+|the\s+)?(.+?)\s+(?:vs\.?|versus|v\.?|compared (?:to|with))\s+(?:an?\s+|the\s+)?(.+?)"
               r"(?:\s*[,:-]?\s*(?:which is better|what'?s the difference|differences?|comparison|specs|size|price))?\??$"),
]


def compare_query(q):
    """('alligator', 'crocodile') for "alligator vs crocodile", "difference between X and Y", "compare X and Y"... else None."""
    s = " ".join((q or "").strip().split())
    for rx in _CMP:
        m = rx.match(s)
        if m:
            a, b = m.group(1).strip(" ,.?"), m.group(2).strip(" ,.?")
            if a and b and a.lower() != b.lower() and len(a.split()) <= 5 and len(b.split()) <= 5 and not re.search(r"(?i)\b(vs|and)\b", a + " " + b):
                return a, b
    return None


_BEST_Q = re.compile(r"(?i)^(?:what(?:'s| is| are) the\s+)?(?:best|top(?:\s+\d+)?|cheapest|most reliable)\s+\w|\bbest\s+\w+(?:\s+\w+)?\s+(?:for|under|to buy)\b|\breviews?$|\bworth (?:it|buying)\b")


def shopping_query(q):
    return bool(compare_query(q) or _BEST_Q.search(" ".join((q or "").split())))


_AFFIL_URL = re.compile(r"(?i)[?&](?:tag|affid|aff_id|affiliate|aff|irclickid|clickid|ascsubtag)=|/(?:go|out|recommends|refer)/|"
                        r"amzn\.to|shareasale|awin1|skimlinks|linksynergy|redirectingat")
_AFFIL_TEXT = re.compile(r"(?i)\b(?:we may earn|earns? a commission|affiliate (?:links?|commission)|as an amazon associate|sponsored|"
                         r"promo codes?|coupons?|buy now|best prices?|lowest prices?|\d+% off|deals? (?:on|of the day))\b")
_LISTICLE = re.compile(r"(?i)\b(?:\d+\s+best|best\s+\d+|top\s+\d+)\b|\b(?:best|top)\b.*\b20\d\d\b|\b(?:tested|ranked)\b.*\b20\d\d\b")
_INDEPENDENT = ("wikipedia.org", "wikidata.org", "consumerreports.org", "energystar.gov", "fueleconomy.gov", "iihs.org", "nhtsa.gov",
                "epa.gov", "nist.gov", "cpsc.gov", "ftc.gov", "consumer.gov", "which.co.uk", "choice.com.au", "ifixit.com")


def shop_factor(url, title, snippet):
    """Comparison and "best X" searches: independent and official pages up a little, affiliate and
    deal pages down. Nothing is hidden and no product is ranked; only the pages about them move."""
    host = host_of(url)
    text = f"{title} {snippet}"
    if _AFFIL_URL.search(url) or _AFFIL_TEXT.search(text):
        return 0.8
    if _LISTICLE.search(title):
        return 0.88
    if host.endswith((".gov", ".edu")) or any(host == d or host.endswith("." + d) for d in _INDEPENDENT):
        return 1.12
    return 1.0


def wiki_items(titles, ua):
    """{asked title: {title, qid, disamb, exists}} through Wikipedia's redirects."""
    titles = [t for t in titles if t][:20]
    if not titles:
        return {}
    data = _json(f"{_wp_base()}?action=query&prop=pageprops&ppprop=wikibase_item|disambiguation&redirects=1&format=json&titles="
                 + urllib.parse.quote("|".join(titles)), ua, timeout=4).get("query", {})
    hop = {}
    for k in ("normalized", "redirects"):
        for x in data.get(k) or []:
            hop[x["from"]] = x["to"]
    by_title = {p.get("title"): p for p in (data.get("pages") or {}).values()}
    out = {}
    for t in titles:
        cur = t
        for _ in range(3):
            if cur in hop:
                cur = hop[cur]
        p = by_title.get(cur) or {}
        props = p.get("pageprops") or {}
        out[t] = {"title": cur, "qid": props.get("wikibase_item", ""), "disamb": "disambiguation" in props,
                  "exists": bool(p) and "missing" not in p}
    return out


def _search_titles(text, ua, n=6):
    res = _json(_wp_base() + "?" + urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": text, "srlimit": n,
                                                           "format": "json", "srprop": ""}), ua, timeout=4)
    return [r["title"] for r in (res.get("query") or {}).get("search", []) if r.get("title")
            and not re.search(r"(?i)^(list of|comparison of|outline of|index of)\b|\(disambiguation\)", r["title"])]


def _covers(side, title):
    tw = [_sing(x) for x in _words(re.sub(r"\s*\(.*\)$", "", title))]
    sw = [_sing(x) for x in _words(side)]
    return bool(sw) and all(any(t.startswith(w) or w.startswith(t) for t in tw) for w in sw) and len(tw) <= len(sw) + 2




# (property, row name). Rows both sides have come first, in this order.
CMP_PROPS = [
    ("P31", "Is a"), ("P279", "Kind of"), ("P171", "Belongs to (group)"), ("P141", "Conservation status"),
    ("P176", "Made by"), ("P178", "Developer"), ("P170", "Created by"), ("P112", "Founded by"), ("P50", "Author"), ("P57", "Director"),
    ("P577", "Released"), ("P571", "Started"), ("P576", "Ended"), ("P495", "Country of origin"), ("P17", "Country"),
    ("P159", "Headquarters"), ("P452", "Industry"), ("P1128", "Employees"), ("P2139", "Revenue"),
    ("P306", "Operating system"), ("P880", "Processor"), ("P348", "Latest version"), ("P275", "License"), ("P277", "Written in"),
    ("P3966", "Paradigm"), ("P136", "Genre"), ("P407", "Language"), ("P2047", "Length (time)"),
    ("P2067", "Weight (mass)"), ("P2048", "Height"), ("P2043", "Length"), ("P2049", "Width"), ("P2386", "Diameter"), ("P2120", "Radius"),
    ("P2050", "Wingspan"), ("P2250", "Life expectancy"), ("P2052", "Top speed"), ("P2109", "Power"), ("P2073", "Range"),
    ("P2044", "Elevation"), ("P2046", "Area"), ("P1082", "Population"), ("P36", "Capital"), ("P37", "Official language"),
    ("P38", "Currency"), ("P2131", "GDP (nominal)"), ("P1081", "Human Development Index"),
    ("P274", "Chemical formula"), ("P1086", "Atomic number"), ("P2101", "Melting point"), ("P2102", "Boiling point"), ("P2054", "Density"),
    ("P397", "Orbits"), ("P2146", "Orbital period"), ("P2147", "Rotation period"), ("P2583", "Distance from Earth"),
    ("P569", "Born"), ("P570", "Died"), ("P27", "Citizenship"), ("P106", "Occupation"), ("P641", "Sport"), ("P118", "League"),
    ("P413", "Position"), ("P115", "Home venue"), ("P286", "Head coach"),
]
_UNIT = {"Q11570": "kg", "Q41803": "g", "Q191118": "t", "Q100995": "lb", "Q11573": "m", "Q174728": "cm", "Q174789": "mm",
         "Q828224": "km", "Q3710": "ft", "Q218593": "in", "Q253276": "mi", "Q712226": "km²", "Q232291": "sq mi", "Q25343": "m²",
         "Q577": "years", "Q573": "days", "Q25235": "hours", "Q7727": "minutes", "Q11574": "seconds", "Q25267": "°C", "Q42289": "°F",
         "Q11579": "K", "Q13147228": "g/cm³", "Q844211": "kg/m³", "Q180154": "km/h", "Q211256": "mph", "Q182429": "m/s",
         "Q25236": "W", "Q6859652": "mm", "Q1811": "AU", "Q531": "light-years", "Q35852": "ha", "Q81454": "ångström"}
_MONEY = {"Q4917": "$", "Q4916": "€", "Q25224": "£", "Q8146": "¥"}


def _first_item(claims, pid):
    for c in claims.get(pid, []):
        v = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
        if isinstance(v, dict) and v.get("id") and c.get("rank") != "deprecated":
            return v["id"]
    return ""


def _labels(ids, ua):
    ids = sorted({i for i in ids if i and re.fullmatch(r"Q\d+", i)})
    out = {}
    for k in range(0, len(ids), 50):
        ents = _json(f"{_wd_base()}?action=wbgetentities&ids={'|'.join(ids[k:k + 50])}&props=labels&languages=en&format=json", ua, timeout=4).get("entities", {})
        out.update({q: ((v.get("labels") or {}).get("en") or {}).get("value", "") for q, v in ents.items()})
    return out


def _big(n):
    for size, word in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if abs(n) >= size:
            return f"{n / size:.3g} {word}"
    return f"{n:,.0f}" if abs(n) >= 1000 else f"{n:.4g}"


def _pick_claims(cl):
    """Usable statements, preferred first; for figures that change (population, GDP), the newest one."""
    cl = [c for c in cl if c.get("rank") != "deprecated" and ((c.get("mainsnak") or {}).get("datavalue"))]
    pref = [c for c in cl if c.get("rank") == "preferred"]
    cl = pref or cl

    def when(c):
        for q in ((c.get("qualifiers") or {}).get("P585") or []):
            t = ((q.get("datavalue") or {}).get("value") or {}).get("time", "")
            return t[1:5] if t else ""
        return ""
    if any(when(c) for c in cl):
        cl = sorted(cl, key=when, reverse=True)
    return cl, when


def claim_tokens(claims, pid):
    """[('item', Qid) | ('text', s) | ('unit', amount, unit Qid, year)] for a property, at most 3."""
    cl, when = _pick_claims(claims.get(pid, []))
    out = []
    for c in cl:
        dv = c["mainsnak"]["datavalue"]
        v, t = dv.get("value"), dv.get("type")
        if t == "wikibase-entityid":
            out.append(("item", v.get("id")))
        elif t == "time":
            m = re.match(r"([+-])0*(\d+)-(\d\d)-(\d\d)", v.get("time", ""))
            if m:
                y = int(m.group(2)) * (-1 if m.group(1) == "-" else 1)
                prec = v.get("precision", 11)
                if prec >= 11 and m.group(3) != "00" and m.group(4) != "00" and y > 0:
                    out.append(("text", dt.date(y, int(m.group(3)), int(m.group(4))).strftime("%B %-d, %Y")))
                elif prec == 10 and m.group(3) != "00" and y > 0:
                    out.append(("text", dt.date(y, int(m.group(3)), 1).strftime("%B %Y")))
                else:
                    out.append(("text", f"{abs(y)}{' BC' if y < 0 else ''}"))
            break          # one date is enough
        elif t == "quantity":
            amt = float(v.get("amount", "0"))
            unit = (v.get("unit") or "").rsplit("/", 1)[-1]
            out.append(("unit", amt, unit if unit != "1" else "", when(c)))
            break          # the first (preferred or newest) figure
        elif t in ("string", "monolingualtext"):
            out.append(("text", (v.get("text") if isinstance(v, dict) else str(v))[:80]))
        if len(out) >= 3:
            break
    return out


def render_tokens(toks, labels):
    parts = []
    for tk in toks:
        if tk[0] == "item":
            lab = labels.get(tk[1], "")
            if lab:
                parts.append(lab)
        elif tk[0] == "text":
            parts.append(tk[1])
        else:
            _, amt, unit, year = tk
            if unit in _MONEY:
                s = f"{_MONEY[unit]}{_big(amt)}"
            elif unit == "Q218593" and amt < 200:
                s = f"{amt:g} in ({amt * 2.54:.1f} cm)"
            else:
                sym = _UNIT.get(unit) or labels.get(unit, "") if unit else ""
                if unit and not sym:
                    continue
                s = f"{_big(amt)}{(' ' + sym) if sym else ''}"
            parts.append(s + (f" ({year})" if year else ""))
    return ", ".join(parts)


# ---- facts that matter for the kind of thing compared ----
# Each profile lists rows in order: (row name, Wikidata properties, Wikipedia infobox fields). Phones and
# other gadgets read the article's infobox first (Wikidata rarely has RAM or battery); the rest read Wikidata
# first. A row shows only the source's own words or figures. Rows both sides have come first.
PROFILES = {
    "device": [("Made by", ["P176"], ["brand", "manufacturer"]), ("Released", ["P577"], ["released", "releasedate", "firstreleased", "available", "launchdate", "release"]),
               ("Price at launch", ["P2284"], ["price", "introductoryprice", "launchprice", "introductionprice"]),
               ("Chip (SoC)", ["P880"], ["soc", "systemonchip", "chipset"]), ("Processor (CPU)", [], ["cpu", "processor"]),
               ("Graphics (GPU)", ["P2560"], ["gpu", "graphics"]), ("RAM", [], ["memory", "ram"]), ("Storage", [], ["storage", "internalstorage"]),
               ("Screen", [], ["display", "screen"]), ("Battery", [], ["battery"]), ("Charging", [], ["charging", "power"]),
               ("Rear camera", [], ["rearcamera", "camera", "primarycamera"]), ("Front camera", [], ["frontcamera", "secondarycamera"]),
               ("Operating system", ["P306"], ["os", "operatingsystem"]), ("Weight", ["P2067"], ["weight", "mass"]),
               ("Size", [], ["dimensions", "size"]), ("Water resistance", [], ["waterresistance", "ingressprotection"])],
    "car": [("Made by", ["P176"], ["manufacturer"]), ("Made from", ["P571"], ["production"]), ("Class", [], ["class"]),
            ("Body style", [], ["bodystyle"]), ("Engine", [], ["engine"]), ("Electric motor", [], ["electricmotor", "motor"]),
            ("Power", ["P2109"], ["power"]), ("Battery", [], ["battery"]), ("Range", ["P2073"], ["range", "electricrange"]),
            ("Transmission", [], ["transmission"]), ("Length", ["P2043"], ["length"]), ("Weight", ["P2067"], ["weight", "curbweight"]),
            ("Price", ["P2284"], ["price"])],
    "animal": [("Group", ["P171"], []), ("Weight", ["P2067"], []), ("Length", ["P2043"], []), ("Height", ["P2048"], []),
               ("Lifespan", ["P2250", "P4214"], []), ("Diet", ["P1034"], []), ("Habitat", ["P2974"], []), ("Lives in", ["P183", "P9714"], []),
               ("Skin", [], []), ("Legs and body", [], []), ("Top speed", ["P2052"], []), ("Gestation", ["P3063"], []),
               ("Conservation status", ["P141"], ["status"]),
               ("Scientific name", ["P225"], [])],
    "country": [("Capital", ["P36"], ["capital"]), ("Population", ["P1082"], []), ("Area", ["P2046"], []), ("GDP (nominal)", ["P2131"], []),
                ("GDP per person", ["P2132"], []), ("Life expectancy", ["P2250"], []), ("Human Development Index", ["P1081"], []),
                ("Currency", ["P38"], ["currency"]), ("Official language", ["P37"], []), ("Government", ["P122"], ["governmenttype"]),
                ("Continent", ["P30"], []), ("Drives on", ["P1622"], [])],
    "city": [("Country", ["P17"], []), ("Population", ["P1082"], []), ("Area", ["P2046"], []), ("Elevation", ["P2044"], []),
             ("Founded", ["P571"], []), ("Head of government", ["P6"], []), ("Time zone", ["P421"], [])],
    "proglang": [("Paradigm", ["P3966"], ["paradigm"]), ("Typing", ["P7078"], ["typing"]), ("First appeared", ["P571"], ["released", "firstappeared"]),
                 ("Designed by", ["P287"], ["designer"]), ("Developer", ["P178"], ["developer"]), ("Latest version", ["P348"], ["latestreleaseversion"]),
                 ("License", ["P275"], ["license"]), ("File extensions", ["P1195"], ["fileext"]), ("Influenced by", ["P737"], [])],
    "astro": [("Kind", ["P31"], []), ("Mass", ["P2067"], []), ("Radius", ["P2120"], []), ("Diameter", ["P2386"], []),
              ("Surface gravity", ["P7015"], []), ("Orbital period", ["P2146"], []), ("Day length (rotation)", ["P2147"], []),
              ("Average temperature", ["P2076"], []), ("Orbits", ["P397"], []), ("Distance from Earth", ["P2583"], [])],
    "chem": [("Formula", ["P274"], []), ("Atomic number", ["P1086"], []), ("Mass", ["P2067"], []), ("Melting point", ["P2101"], []),
             ("Boiling point", ["P2102"], []), ("Density", ["P2054"], []), ("Discovered", ["P575"], []), ("Discovered by", ["P61"], [])],
    "person": [("Born", ["P569"], []), ("Died", ["P570"], []), ("Citizenship", ["P27"], []), ("Occupation", ["P106"], []),
               ("Height", ["P2048"], []), ("Sport", ["P641"], []), ("Position", ["P413"], []), ("Known for", ["P800"], [])],
    "company": [("Founded", ["P571"], ["founded"]), ("Founded by", ["P112"], ["founders", "founder"]), ("Headquarters", ["P159"], ["hqlocation"]),
                ("Industry", ["P452"], ["industry"]), ("Chief executive", ["P169"], []), ("Employees", ["P1128"], []),
                ("Revenue", ["P2139"], []), ("Owned by", ["P127"], [])],
    "work": [("Created by", ["P50", "P57", "P170", "P86"], []), ("Released", ["P577"], []), ("Genre", ["P136"], []),
             ("Length", ["P2047"], []), ("Budget", ["P2130"], []), ("Box office", ["P2142"], []), ("Language", ["P364", "P407"], []),
             ("Based on", ["P144"], [])],
    "team": [("Sport", ["P641"], []), ("League", ["P118"], ["league"]), ("Founded", ["P571"], ["founded"]), ("Home", ["P115"], ["stadium", "arena", "ballpark", "ground"]),
             ("Head coach", ["P286"], ["headcoach", "coach", "manager"]), ("City", ["P131", "P159"], ["city", "location"])],
}
_KIND_WORDS = [
    ("device", r"smartphone|mobile phone|phone model|tablet computer|tablet|laptop|notebook computer|personal computer|computer model|video game console|game console|smartwatch|e-book reader|digital camera|headphones|earbuds"),
    ("car", r"automobile|car model|vehicle model|motorcycle model|electric vehicle"),
    ("proglang", r"programming language|scripting language|markup language|query language"),
    ("country", r"^country$|sovereign state|island country|member state"),
    ("city", r"\bcity\b|\btown\b|metropolis|capital city|municipality|human settlement"),
    ("astro", r"planet|dwarf planet|natural satellite|\bstar\b|moon|galaxy|asteroid"),
    ("chem", r"chemical element|chemical compound|group of chemical|metal\b|alloy"),
    ("company", r"\bcompany\b|business|enterprise|corporation|brand\b|subsidiary|online service"),
    ("work", r"\bfilm\b|novel|\bbook\b|video game|television series|album|\bsong\b|musical work"),
    ("team", r"sports team|football club|basketball team|baseball team|ice hockey team|association football club|american football team"),
    ("animal", r"taxon|organisms known by a particular common name|\bbreed\b|species|animal"),
]


def kind_of(ent, labels):
    claims = ent.get("claims") or {}
    kinds = [labels.get(t[1], "") for t in claim_tokens(claims, "P31") + claim_tokens(claims, "P279") if t[0] == "item"]
    if any(t == ("item", "Q5") for t in claim_tokens(claims, "P31")):
        return "person"
    if claims.get("P225") or claims.get("P171"):
        return "animal"
    for kind, rx in _KIND_WORDS:
        if any(re.search(rx, k, re.I) for k in kinds if k):
            return kind
    return ""


def _norm_key(k):
    return re.sub(r"[^a-z]", "", (k or "").lower())


def infobox_fields(title, ua):
    """{normalised field name: plain text} from the article's first infobox (wikitext of the lead section)."""
    def go():
        data = _json(_wp_base() + "?" + urllib.parse.urlencode({"action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main",
                                                                 "rvsection": 0, "titles": title, "format": "json", "formatversion": 2, "redirects": 1}), ua, timeout=4)
        pages = (data.get("query") or {}).get("pages") or []
        wt = ""
        for p in pages:
            for r in p.get("revisions") or []:
                wt = ((r.get("slots") or {}).get("main") or {}).get("content", "")
        return parse_infobox(wt)
    return _cached(("infobox", title), 86400, go)


def _split_top(body, sep="|"):
    parts, depth, cur, i = [], 0, [], 0
    while i < len(body):
        two = body[i:i + 2]
        if two in ("{{", "[["):
            depth += 1; cur.append(two); i += 2; continue
        if two in ("}}", "]]"):
            depth -= 1; cur.append(two); i += 2; continue
        if body[i] == sep and depth == 0:
            parts.append("".join(cur)); cur = []; i += 1; continue
        cur.append(body[i]); i += 1
    parts.append("".join(cur))
    return parts


def parse_infobox(wt):
    wt = re.sub(r"(?s)<!--.*?-->", "", wt or "")
    m = re.search(r"\{\{\s*Infobox[^|}]*", wt, re.I)
    if not m:
        return {}
    depth, i = 0, m.start()
    while i < len(wt):
        if wt.startswith("{{", i):
            depth += 1; i += 2; continue
        if wt.startswith("}}", i):
            depth -= 1; i += 2
            if depth == 0:
                break
            continue
        i += 1
    body = wt[m.end():i - 2]
    out = {}
    for part in _split_top(body)[1:]:
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        v = clean_value(v)
        if v:
            out[_norm_key(k)] = v
    return out


_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def _tpl(m):
    inner = m.group(1)
    parts = [p.strip() for p in _split_top(inner)]
    name = parts[0].lower().strip()
    args = [p for p in parts[1:] if "=" not in p or re.match(r"^\s*\d", p)]
    kw = dict(p.split("=", 1) for p in parts[1:] if "=" in p and not re.match(r"^\s*\d", p))
    if name in ("convert", "cvt") and args:
        return f"{args[0]} {args[1] if len(args) > 1 and not re.match(r'^[\d.]', args[1]) else (args[2] if len(args) > 2 else '')}".strip()
    if name.startswith(("start date", "release date", "film date", "birth date", "death date", "start and age")) and args:
        y = args[0]
        try:
            mo = _MONTHS[int(args[1]) - 1] if len(args) > 1 and args[1].isdigit() else ""
            d = str(int(args[2])) if len(args) > 2 and args[2].isdigit() else ""
        except (ValueError, IndexError):
            mo, d = "", ""
        return " ".join(x for x in (mo, (d + ",") if d else "", y) if x).replace(" ,", ",")
    if name in ("ubl", "unbulleted list", "plainlist", "flatlist", "hlist", "plain list", "bulleted list", "ublist", "collapsible list"):
        items = [a for a in args if a] or [v for k, v in kw.items() if k.strip() not in ("title", "class", "style")]
        return ", ".join(items)
    if name in ("nowrap", "nobr", "small", "abbr", "lang", "tooltip", "nowr"):
        return args[0] if name != "lang" else (args[1] if len(args) > 1 else "")
    if name in ("us$", "usd") and args:
        return "US$" + args[0]
    if name in ("increase", "decrease", "steady", "efn", "efn-ua", "refn", "sfn", "citation needed", "cn", "ref", "nbsp"):
        return " " if name == "nbsp" else ""
    if name in ("val",) and args:
        return args[0] + (" " + kw.get("u", "").strip() if kw.get("u") else "")
    return ""


def clean_value(v):
    v = re.sub(r"(?is)<ref[^>]*/>|<ref[^>]*>.*?</ref>", "", v)
    for _ in range(4):
        new = re.sub(r"\{\{([^{}]*)\}\}", _tpl, v)
        if new == v:
            break
        v = new
    v = re.sub(r"\[\[(?:File|Image):[^\]]*\]\]", "", v, flags=re.I)
    v = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", v)
    v = re.sub(r"\[https?://\S+\s+([^\]]*)\]", r"\1", v)
    v = re.sub(r"(?i)<br\s*/?>|\n\s*[*#]\s*", ", ", v)
    v = re.sub(r"<[^>]+>|'{2,}|\{\{|\}\}", "", v)
    v = html.unescape(v).replace("\xa0", " ")
    v = " ".join(v.split()).strip(" ,;:*")
    v = re.sub(r"(,\s*){2,}", ", ", v)
    return v[:170] + ("…" if len(v) > 170 else "")


def _candidates(side, ua):
    """Articles a comparison side may name: the exact title first (unless it's a disambiguation page),
    then titles holding the words ("intitle:" search), then the plain search."""
    exact = side[:1].upper() + side[1:]
    out = [exact]
    for srch in (f"intitle:{side}", side):
        try:
            out += [t for t in _search_titles(srch, ua, 8) if _covers(side, t)]
        except Exception:
            pass
    seen, uniq = set(), []
    for t in out:
        if t.lower() not in seen:
            seen.add(t.lower())
            uniq.append(t)
    return uniq[:6]


def compare_resolve(q, ua):
    """Both sides of a comparison as Wikidata items: [{side, title, qid, claims, label, desc, site}] or None.
    "python vs java" took the island. Now each side gets a few candidate articles and the
    first pair of the same kind wins (Python (programming language) + Java (programming language)); the
    exact titles stay when they already agree (Frog + Toad)."""
    pair = compare_query(q)
    if not pair:
        return None

    def go():
        a, b = pair
        with cf.ThreadPoolExecutor(max_workers=2) as ex:
            ca, cb = ex.map(lambda sd: _candidates(sd, ua), (a, b))
        items = wiki_items(ca + cb, ua)
        ra = [items[t] for t in ca if items.get(t, {}).get("qid") and not items[t]["disamb"]]
        rb = [items[t] for t in cb if items.get(t, {}).get("qid") and not items[t]["disamb"]]
        if not ra or not rb:
            return None
        qids = list(dict.fromkeys([r["qid"] for r in ra + rb]))[:40]
        ents = {}
        for k in range(0, len(qids), 20):
            ents.update(_fetch(qids[k:k + 20], ua))
        kind_ids = {t[1] for qd in qids for pid in ("P31", "P279") for t in claim_tokens((ents.get(qd) or {}).get("claims") or {}, pid) if t[0] == "item"}
        kl = _labels(kind_ids, ua) if kind_ids else {}
        kinds = {qd: kind_of(ents.get(qd) or {}, kl) for qd in qids}
        best = None
        for i, x in enumerate(ra):
            for j, y in enumerate(rb):
                if x["qid"] == y["qid"]:
                    continue
                same = bool(kinds[x["qid"]]) and kinds[x["qid"]] == kinds[y["qid"]]
                score = (same, _shared(ents, x["qid"], y["qid"]) >= 3, -(i + j))
                if best is None or score > best[0]:
                    best = (score, x, y)
        if not best:
            return None
        _, xa, xb = best
        out = []
        for side, r in ((a, xa), (b, xb)):
            ent = ents.get(r["qid"]) or {}
            claims = ent.get("claims") or {}
            site = ""
            for c in claims.get("P856", []):
                v = ((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
                if isinstance(v, str) and v.startswith("http") and c.get("rank") != "deprecated":
                    site = v
                    break
            out.append({"side": side, "title": r["title"], "qid": r["qid"], "claims": claims, "site": site, "kind": kinds.get(r["qid"], ""),
                        "label": ((ent.get("labels") or {}).get("en") or {}).get("value") or r["title"],
                        "desc": ((ent.get("descriptions") or {}).get("en") or {}).get("value", "")})
        return out
    return _cached(("compare2", pair[0].lower(), pair[1].lower()), 86400, go)


def _fetch(qids, ua):
    return _json(f"{_wd_base()}?action=wbgetentities&ids={'|'.join(qids)}&props=claims|labels|descriptions&languages=en&format=json",
                 ua, timeout=5).get("entities", {})


def _shared(ents, qa, qb):
    ca, cb = (ents.get(qa) or {}).get("claims") or {}, (ents.get(qb) or {}).get("claims") or {}
    return sum(1 for p, _ in CMP_PROPS if p != "P31" and ca.get(p) and cb.get(p))


# Wikidata rarely has an animal's size, weight, lifespan or diet (for example, "alligator vs crocodile"
# had none). Those rows then quote the first sentence of each Wikipedia article that states it, word for word.
_NUMU = r"\d[\d,.]*(?:\s*(?:–|-|to)\s*\d[\d,.]*)?\s*"
TEXT_ROWS = {
    "Size": re.compile(rf"(?i)(?=.*\b(?:long|length|tall|height|measur\w*|size|grow\w* (?:up )?to)\b)(?=.*{_NUMU}(?:m|cm|mm|ft|feet|foot|in|inches|metres?|meters?|centimet\w+|millimet\w+)\b)"),
    "Weight": re.compile(rf"(?i)(?=.*\b(?:weigh\w*|mass)\b)(?=.*{_NUMU}(?:kg|g|lb|lbs|kilograms?|grams?|pounds?|tonnes?|tons?|ounces?|oz)\b)"),
    "Lifespan": re.compile(r"(?i)(?=.*\b(?:live[sd]?|lifespan|life span|life expectancy|years old|longevity)\b)(?=.*\d[\d,.]*\s*(?:–|-|to)?\s*\d*\s*years\b)"),
    "Diet": re.compile(r"(?i)\b(?:eats?|feeds? (?:on|mainly|mostly|primarily)|diet|prey (?:on|upon)|carnivor\w*|herbivor\w*|omnivor\w*|insectivor\w*|predators? of)\b"),
    "Habitat": re.compile(r"(?i)\b(?:found in|lives? in|inhabit\w*|habitats?|native to|distributed (?:across|throughout|in)|terrestrial|aquatic|semi-aquatic|arboreal)\b"),
    # (frog vs toad had no table: the Toad article has no size, weight or lifespan sentences)
    "Skin": re.compile(r"(?i)\b(?:skin|scales|scaly|fur|feathers|warts?)\b"),
    "Legs and body": re.compile(r"(?i)\b(?:(?:short|long|hind|front|back|webbed) (?:legs|limbs|feet)|no tail|tailless|stout body|limbs folded)\b"),
}
TEXT_FOR = {"animal": {"Length": "Size", "Height": "Size", "Weight": "Weight", "Lifespan": "Lifespan", "Diet": "Diet", "Habitat": "Habitat",
                      "Skin": "Skin", "Legs and body": "Legs and body"}}


def article_sentences(title, ua):
    def go():
        base = _wp_base()
        got = answers._quiet_text(base, title, ua)
        text = (got or ("", ""))[1] if isinstance(got, tuple) else ""
        text = re.sub(r"(?m)^=+.*=+\s*$", " ", text or "")
        text = re.split(r"(?m)^\s*(?:See also|References|External links|Further reading|Notes)\s*$", text)[0]
        sents = re.split(r"(?<=[.!?])\s+(?=[A-Z\"“(])", " ".join(text.split()))
        return [x for x in sents if 30 <= len(x) <= 400]
    return _cached(("sents", title), 86400, go)


def quote_row(sents, row, skip=()):
    rx = TEXT_ROWS[row]
    for x in sents:
        if x not in skip and rx.search(x) and not re.search(r"(?i)\b(fossil|extinct|prehistoric|largest (?:known|ever)|record)\b", x):
            return "“" + (x if len(x) <= 220 else x[:217].rsplit(" ", 1)[0] + " …") + "”", x
    return "", ""


def compare_rows(sides, ua, max_rows=16):
    """([(row name, value for A, value for B)], rows both have, kind). Values are the sources' own."""
    A, B = sides
    kind_ids = {t[1] for sd in sides for pid in ("P31", "P279") for t in claim_tokens(sd["claims"], pid) if t[0] == "item"}
    kl = _labels(kind_ids, ua) if kind_ids else {}
    ka, kb = A.get("kind") or kind_of(A, kl), B.get("kind") or kind_of(B, kl)
    kind = ka if ka == kb or not kb else kb if not ka else ka
    texts = [[], []]
    if kind in TEXT_FOR:
        with cf.ThreadPoolExecutor(max_workers=2) as ex:
            texts = [t or [] for t in ex.map(lambda sd: _quiet(article_sentences, sd["title"], ua), sides)]
    spec = PROFILES.get(kind) or [(n, [p], []) for p, n in CMP_PROPS]
    boxes = [{}, {}]
    if any(f for _, _, f in spec):
        with cf.ThreadPoolExecutor(max_workers=2) as ex:
            boxes = [b or {} for b in ex.map(lambda sd: _quiet(infobox_fields, sd["title"], ua), sides)]
    box_first = kind in ("device", "car")
    toks = []
    for name, pids, fields in spec:
        row = []
        for sd, box in zip(sides, boxes):
            wd = next((tk for p in pids for tk in [claim_tokens(sd["claims"], p)] if tk), [])
            ib = next((box[_norm_key(f)] for f in fields if box.get(_norm_key(f))), "")
            row.append((wd, ib))
        toks.append((name, pids, row))
    need = set(kl)
    for _, _, row in toks:
        for wd, _ in row:
            for tk in wd:
                if tk[0] == "item" and tk[1] not in kl:
                    need.add(tk[1])
                elif tk[0] == "unit" and tk[2] and tk[2] not in _UNIT and tk[2] not in _MONEY:
                    need.add(tk[2])
    labels = {**kl, **(_labels(need - set(kl), ua) if need - set(kl) else {})}
    both, one = [], []
    quoted, used_q = False, set()
    for name, pids, row in toks:
        vals = []
        for k, (wd, ib) in enumerate(row):
            w = render_tokens(wd, labels)
            v = (ib or w) if box_first and name != "Made by" else (w or ib)   # the maker, not the contract factory
            tr = TEXT_FOR.get(kind, {}).get(name)
            if not v and tr and (k, tr) not in used_q:
                v, sent = quote_row(texts[k], tr, used_q)       # each sentence quoted once per side
                if v:
                    used_q.update({(k, tr), sent})
                    quoted = True
            vals.append(v)
        va, vb = vals
        if pids == ["P31"] and re.fullmatch(r"(?i)taxon|", va) and re.fullmatch(r"(?i)taxon|", vb):
            continue
        if va and vb:
            both.append((name, va, vb))
        elif va or vb:
            one.append((name, va, vb))
    if A["desc"] or B["desc"]:
        both.insert(0, ("What it is", A["desc"], B["desc"]))
    return (both + one)[:max_rows], len(both), kind + ("+quotes" if quoted else "")


def shown_label(s):
    """"difference between a frog and a toad" was titled "Anura and toad" (Wikidata's label for frogs is the
    order's Latin name). When the label shares no word with what was searched, show the searched word instead."""
    side = re.sub(r"(?i)^(?:an?|the)\s+", "", str(s.get("side") or "").strip())
    label = str(s.get("label") or "")
    stem = lambda w: w.lower().rstrip("s")[:5]
    if not side or {stem(w) for w in re.findall(r"\w+", side)} & {stem(w) for w in re.findall(r"\w+", label)}:
        return label or side
    return side[:1].upper() + side[1:]


def compare_card(q, ua, e, ok=lambda s: True):
    sides = compare_resolve(q, ua)
    if not sides:
        return ""
    rows, n_both, kind = compare_rows(sides, ua)
    if n_both < 3 and not (kind.startswith("animal") and n_both >= 2 and len(rows) >= 4):
        return ""       # too little in common to line up: no table rather than a lopsided one
        # (for example, animals whose article is short, like "Toad", may share only 2 rows but still have a fair table)
    if not ok(" ".join(f"{a} {b}" for _, a, b in rows) + " " + sides[0]["label"] + " " + sides[1]["label"]):
        return ""
    sides = [{**s, "label": shown_label(s)} for s in sides]
    A, B = sides
    wl = lambda s: "https://en.wikipedia.org/wiki/" + urllib.parse.quote(s["title"].replace(" ", "_"))
    head = "".join(f'<th scope="col"><a href="{e(wl(s))}" rel="noopener noreferrer">{e(s["label"])}</a></th>' for s in sides)
    body = "".join(f'<tr><th scope="row">{e(n)}</th><td>{e(a) or "<span class=\"muted\">not listed</span>"}</td>'
                   f'<td>{e(b) or "<span class=\"muted\">not listed</span>"}</td></tr>' for n, a, b in rows)
    site_l = ""
    if any(s["site"] for s in sides):     # both named, so neither side looks better for having a link
        site_l = ('<p class="small">Official pages: ' + " · ".join(
            f'<a href="{e(s["site"])}" rel="noopener noreferrer">{e(s["label"])} ↗</a>' if s["site"]
            else f'{e(s["label"])} <span class="muted">(not listed)</span>' for s in sides) + "</p>")
    wd = " and ".join(f'<a href="https://www.wikidata.org/wiki/{e(s["qid"])}" rel="noopener noreferrer">{e(s["label"])}</a>' for s in sides)
    return (f'<aside class="answer compare"><p class="a-q">Side by side</p><h2 class="a-word">{e(A["label"])} and {e(B["label"])}</h2>'
            f'<div class="cmp-wrap"><table class="cmp"><thead><tr><th scope="col"><span class="visually-hidden">Fact</span></th>{head}</tr></thead>'
            f'<tbody>{body}</tbody></table></div>{site_l}'
            f'<p class="muted small">Facts from {"the Wikipedia articles’ fact boxes and " if kind in ("device", "car") else ""}Wikidata ({wd}){"; text in quotation marks is quoted word for word from each Wikipedia article" if kind.endswith("+quotes") else ""}, lined up so you can judge for yourself. '
            f'Wysp doesn\'t pick a winner. “Not listed” means the sources don\'t have it yet, and figures can be out of date.</p></aside>')
