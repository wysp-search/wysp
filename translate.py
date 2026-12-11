"""Wysp's Translate tool: word and phrase translations from Wiktionary only.

No machine translation and no AI. An English word or phrase is looked up on English Wiktionary,
whose translation tables are written by volunteers. If Wiktionary has no entry, or no translation
into the chosen language, Wysp says so instead of guessing.

Calls (all on en.wiktionary.org's public API, cached by the caller):
  1. the English entry's wikitext (and its /translations subpage or a "see" page when it points there)
  2. one render of the chosen translations, only to get Wiktionary's own romanizations (Russian, Arabic...)
  3. the translated word's own page section, for its pronunciation (IPA), gender and meanings
"""
import html
import json
import os
import re
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

API = os.environ.get("WIKTIONARY_API", "https://en.wiktionary.org/w/api.php")
TIMEOUT = 4

# key, name shown, Wiktionary codes used in translation tables, section name on the word's own page,
# HTML lang, other names people type
LANGS = [
    ("es", "Spanish", ("es",), "Spanish", "es", ("espanol", "español", "castilian")),
    ("zh", "Chinese (Mandarin)", ("cmn", "zh"), "Chinese", "zh", ("chinese", "mandarin", "mandarin chinese")),
    ("tl", "Tagalog", ("tl",), "Tagalog", "tl", ("filipino", "pilipino")),
    ("vi", "Vietnamese", ("vi",), "Vietnamese", "vi", ()),
    ("ar", "Arabic", ("ar",), "Arabic", "ar", ()),
    ("fr", "French", ("fr",), "French", "fr", ("francais", "français")),
    ("ko", "Korean", ("ko",), "Korean", "ko", ()),
    ("ru", "Russian", ("ru",), "Russian", "ru", ()),
    ("pt", "Portuguese", ("pt",), "Portuguese", "pt", ("portugese", "brazilian portuguese")),
    ("ht", "Haitian Creole", ("ht",), "Haitian Creole", "ht", ("haitian", "creole", "kreyol", "kreyòl", "haitian kreyol")),
    ("hi", "Hindi", ("hi",), "Hindi", "hi", ()),
    ("de", "German", ("de",), "German", "de", ("deutsch",)),
    ("ja", "Japanese", ("ja",), "Japanese", "ja", ()),
    ("it", "Italian", ("it",), "Italian", "it", ("italiano",)),
    ("lv", "Latvian", ("lv",), "Latvian", "lv", ("lettish", "latviešu", "latviesu")),
    ("ga", "Irish", ("ga",), "Irish", "ga", ("irish gaelic", "gaelic", "gaeilge")),
    ("cs", "Czech", ("cs",), "Czech", "cs", ("czech language", "čeština", "cestina")),
]
BY_KEY = {l[0]: l for l in LANGS}
_NAMES = {}
for _l in LANGS:
    for _n in (_l[1].lower(), _l[3].lower()) + _l[5]:
        _NAMES[_n] = _l[0]
_LANG_RE = "|".join(sorted((re.escape(n) for n in _NAMES), key=len, reverse=True))

NON_LATIN = {"zh", "ar", "ko", "ru", "hi", "ja"}
GENDER = {"m": "masculine", "f": "feminine", "n": "neuter", "c": "common", "p": "plural", "s": "singular",
          "an": "animate", "in": "inanimate", "pr": "personal", "np": "non-personal", "d": "dual"}
POS = {"noun", "verb", "adjective", "adverb", "pronoun", "preposition", "conjunction", "interjection", "phrase",
       "proper noun", "numeral", "determiner", "article", "particle", "prepositional phrase", "proverb", "idiom"}


def lang_key(name):
    return _NAMES.get(" ".join((name or "").lower().split()))


# ------------------------------------------------------------- the search words ----
_Q = [
    re.compile(rf"^(?:how (?:do|would|can) (?:you|i|we) say|how to say|how is|how are|what(?:'s| is| are) the word for|what(?:'s| is| are))\s+(.+?)\s+in\s+({_LANG_RE})$"),
    re.compile(rf"^(?:translate|translation of|translations of|translation for)\s+(.+?)\s+(?:to|into|in)\s+({_LANG_RE})$"),
    re.compile(rf"^(?:translate|translation of)\s+(.+?)\s+(?:from english\s+)?(?:to|into)\s+({_LANG_RE})$"),
    re.compile(rf"^({_LANG_RE})\s+(?:word )?for\s+(.+)$"),
    re.compile(rf"^(.+?)\s+in\s+({_LANG_RE})(?:\s+(?:language|translation))?$"),
    re.compile(rf"^(.+?)\s+({_LANG_RE})\s+translation$"),
]
_TOOL_ONLY = {"translate", "translator", "translation", "wysp translate", "translate english",
              "dictionary translate", "translate words", "language translator", "word translator"}


def parse_query(q):
    """(english words, language key or "", explicit) for a translation search, else None.
    explicit is False only for the loose "<words> in <language>" forms, which show a card only on a hit.
    "cat in spanish", "how do you say thank you in latvian", "translate dog to irish", "spanish for cat",
    "translate" alone (empty tool), "translate cat" (no language yet)."""
    s = " ".join((q or "").lower().replace("“", '"').replace("”", '"').replace("’", "'").split()).strip(" ?!.")
    if not s:
        return None
    if s in _TOOL_ONLY:
        return ("", "", True)
    for i, rx in enumerate(_Q):
        m = rx.match(s)
        if not m:
            continue
        a, b = m.group(1), m.group(2)
        words, lang = (b, a) if i == 3 else (a, b)
        words = words.strip(" '\"?")
        words = re.sub(r"^(?:the word|the phrase|word|phrase)\s+", "", words).strip(" '\"")
        # "cat in spanish" is a translation; "restaurants in spanish harlem" never reaches here, and long
        # phrases like "books written in spanish" are searches, not lookups: keep plain "X in Y" short.
        n = len(words.split())
        if not words or n > 6 or (i >= 4 and n > 3) or lang_key(words):
            return None
        if i >= 4 and re.search(r"\b(books?|movies?|films?|songs?|music|news|bible|shows?|videos?|channels?|radio|tv|classes|courses?|lessons?|learn|speak|speaking|written|spoken|subtitles?|dubbed|translated|apps?)\b", words):
            return None
        return (words, lang_key(lang), i < 4)
    m = re.match(r"^translate\s+(.{1,60})$", s)
    if m and len(m.group(1).split()) <= 6:
        return (m.group(1).strip(" '\""), "", True)
    return None


# ------------------------------------------------------------------ Wiktionary ----
def _api(params, ua, post=False):
    params = {**params, "format": "json", "formatversion": "2"}
    data = urllib.parse.urlencode(params).encode() if post else None
    url = API if post else API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, data=data, headers={"User-Agent": ua, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.loads(r.read(6_000_000).decode("utf-8", "replace"))


def _wikitext(title, ua):
    """(page title, wikitext) or (None, "") when the page doesn't exist."""
    d = _api({"action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main",
              "titles": title, "redirects": "1"}, ua)
    pages = (d.get("query") or {}).get("pages") or []
    if not pages or pages[0].get("missing") or not pages[0].get("revisions"):
        return None, ""
    p = pages[0]
    return p.get("title", title), (((p["revisions"][0].get("slots") or {}).get("main") or {}).get("content") or "")


def _section(text, name, level=2):
    """The ==name== section of a page's wikitext."""
    eq = "=" * level
    m = re.search(rf"^{eq}\s*{re.escape(name)}\s*{eq}\s*$", text, re.M)
    if not m:
        return ""
    rest = text[m.end():]
    n = re.search(rf"^{eq}[^=].*?[^=]{eq}\s*$", rest, re.M)
    return rest[:n.start()] if n else rest


def _params(inner):
    """Split a template's inside on | (outside [[links]] and nested {{}}): (positional list, named dict)."""
    parts, depth, cur, i = [], 0, "", 0
    while i < len(inner):
        two = inner[i:i + 2]
        if two in ("[[", "{{"):
            depth += 1; cur += two; i += 2; continue
        if two in ("]]", "}}"):
            depth = max(0, depth - 1); cur += two; i += 2; continue
        if inner[i] == "|" and depth == 0:
            parts.append(cur); cur = ""
        else:
            cur += inner[i]
        i += 1
    parts.append(cur)
    pos, named = [], {}
    for p in parts[1:]:
        m = re.match(r"^\s*([a-z][a-z0-9_-]*)\s*=(.*)$", p, re.S)
        if m:
            named[m.group(1)] = m.group(2).strip()
        else:
            pos.append(p.strip())
    return parts[0].strip(), pos, named


def _plain(s):
    s = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", s or "")
    s = re.sub(r"\{\{[^{}]*\}\}", "", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = s.replace("'''", "").replace("''", "")
    return " ".join(html.unescape(s).split())


_TPL = re.compile(r"\{\{((?:[^{}]|\{\{[^{}]*\}\})*)\}\}")
_T_NAMES = {"t", "t+", "tt", "tt+", "t-check", "t+check", "t-simple", "t-needed"}
_Q_NAMES = {"q", "qual", "qualifier", "i", "qf", "gloss", "gl", "sense", "lb"}


def _terms(line, codes):
    """Translations for any of the language codes on one table line, in order, with qualifiers."""
    out, pending = [], ""
    pieces = list(_TPL.finditer(line))
    for k, m in enumerate(pieces):
        name, pos, named = _params(m.group(1))
        name = name.lower()
        if name in _Q_NAMES:
            q = ", ".join(_plain(p) for p in pos if p)
            between = line[pieces[k - 1].end():m.start()] if k else ","
            if out and "," not in between and ";" not in between:
                out[-1]["qual"] = (out[-1]["qual"] + "; " if out[-1]["qual"] else "") + q
            else:
                pending = q
            continue
        if name not in _T_NAMES or name == "t-needed" or len(pos) < 2 or pos[0] not in codes:
            continue
        word = _plain(pos[1])
        if not word:
            continue
        genders = [g for g in pos[2:] if re.fullmatch(r"[a-z]{1,3}(?:-[a-z]{1,3})*", g)] if name != "t-simple" else []
        out.append({"word": word, "code": pos[0], "tr": _plain(named.get("tr", "")), "ts": _plain(named.get("ts", "")),
                    "alt": _plain(named.get("alt", "")), "genders": genders, "qual": pending, "lit": _plain(named.get("lit", ""))})
        pending = ""
    return out


def _gloss_of(tpl):
    name, pos, named = _params(tpl)
    return _plain(pos[0]) if pos else ""


def translation_tables(text, codes):
    """[(part of speech, sense gloss, [terms])] for one language, from wikitext with {{trans-top}} tables."""
    out, pos_name, gloss, inside = [], "", "", False
    for line in text.splitlines():
        h = re.match(r"^(={3,6})\s*(.+?)\s*\1\s*$", line)
        if h:
            t = h.group(2).strip().lower()
            if t in POS:
                pos_name = t
            continue
        st = line.strip()
        m = re.match(r"^\{\{\s*(trans-top(?:-also)?|checktrans-top|ttbc-top)\s*(\|[^\n]*)?\}\}", st)
        if m:
            inside = True
            gloss = _gloss_of(st[2:-2]) if m.group(1) != "checktrans-top" else "unchecked"
            out.append([pos_name, gloss, []])
            continue
        if re.match(r"^\{\{\s*(trans-bottom|checktrans-bottom)\s*\}\}", st):
            inside = False
            continue
        if inside and st.startswith("*") and out:
            out[-1][2].extend(_terms(st, codes))
    return [(p, g, t) for p, g, t in out if t]


def _english_text(phrase, ua):
    """(title, English-section wikitext with translations) following subpages and {{trans-see}}."""
    tried = []
    for cand in dict.fromkeys((phrase, phrase.lower(), phrase[:1].upper() + phrase[1:])):
        title, text = _wikitext(cand, ua)
        tried.append(cand)
        if title and _section(text, "English"):
            break
    else:
        return None, ""
    eng = _section(text, "English")
    if re.search(r"\{\{\s*see translation subpage", eng):
        t2, sub = _wikitext(title + "/translations", ua)
        if sub:
            eng = eng + "\n" + (_section(sub, "English") or sub)
    sees = []
    for m in re.finditer(r"\{\{\s*trans-see\s*\|([^{}]*)\}\}", eng):
        _, pos, _ = _params("trans-see|" + m.group(1))
        target = (pos[1:] or pos[:1] or [""])[0]
        target = _plain(target.split("#")[0])
        if target and target.lower() != title.lower() and target not in sees:
            sees.append(target)
    if not re.search(r"\{\{\s*(trans-top|checktrans-top)", eng):
        for target in sees[:2]:
            t2, more = _wikitext(target, ua)
            if more:
                eng += "\n" + _section(more, "English")
                if re.search(r"\{\{\s*see translation subpage", more):
                    t3, sub = _wikitext(t2 + "/translations", ua)
                    eng += "\n" + (_section(sub, "English") or sub)
    return title, eng


_TR_SPAN = re.compile(r'<span[^>]*class="[^"]*\btr\b[^"]*"[^>]*>(.*?)</span>', re.S)


def fill_romanizations(terms, title, ua):
    """Ask Wiktionary to render the non-Latin terms once, and keep its own transliterations."""
    need = [t for t in terms if not t["tr"]]
    if not need:
        return
    text = "\n".join(f"* {{{{t|{t['code']}|{t['word']}}}}}" for t in need)
    d = _api({"action": "parse", "text": text, "title": title, "contentmodel": "wikitext", "prop": "text",
              "disablelimitreport": "1", "disableeditsection": "1"}, ua, post=True)
    body = ((d.get("parse") or {}).get("text") or "")
    items = re.findall(r"<li>(.*?)</li>", body, re.S)
    for t, li in zip(need, items):
        m = _TR_SPAN.search(li)
        if m:
            t["tr"] = _plain(m.group(1))


def _page_name(word, code):
    """Wiktionary's page names drop stress marks and Arabic vowel signs that dictionaries print."""
    s = unicodedata.normalize("NFD", word)
    if code in ("ru", "uk", "be", "la"):
        s = s.replace("́", "").replace("̀", "")
    if code == "ar":
        s = re.sub(r"[ً-ٰٟـ]", "", s)
    return unicodedata.normalize("NFC", s)


def word_details(word, lang_section, code, ua):
    """Pronunciation (IPA), genders and the first meanings of the translated word, from its own page."""
    page = _page_name(word, code)
    d = _api({"action": "parse", "page": page, "prop": "sections", "redirects": "1"}, ua)
    secs = (d.get("parse") or {}).get("sections") or []
    idx = next((s.get("index") for s in secs if str(s.get("level")) == "2" and _plain(s.get("line", "")) == lang_section
                and str(s.get("index", "")).isdigit()), None)
    if not idx:
        return {}
    d = _api({"action": "parse", "page": page, "prop": "text", "section": idx, "redirects": "1",
              "disablelimitreport": "1", "disableeditsection": "1"}, ua)
    body = ((d.get("parse") or {}).get("text") or "")
    if isinstance(body, dict):
        body = body.get("*", "")
    out = {"page": page}
    m = re.search(r'<span[^>]*class="[^"]*\bIPA\b[^"]*"[^>]*>(.*?)</span>', body, re.S)
    if m:
        ipa = _plain(m.group(1))
        if ipa and len(ipa) < 60:
            out["ipa"] = ipa
    m = re.search(r'<span[^>]*class="[^"]*\bgender\b[^"]*"[^>]*>(.*?)</span>', body, re.S)
    if m:
        out["gender"] = _plain(re.sub(r"<abbr[^>]*title=\"([^\"]*)\"[^>]*>.*?</abbr>", r" \1 ", m.group(1))).replace(" gender", "")
    m = re.search(r"<ol>(.*?)</ol>", body, re.S)
    senses = []
    if m:
        ol = m.group(1)
        ol = re.sub(r"<(ul|dl|ol)\b.*?</\1>", "", ol, flags=re.S)
        ol = re.sub(r'<span[^>]*class="[^"]*\b(?:HQToggle|maintenance-line|nyms|ib-brac|ib-content|qualifier|label)[^"]*"[^>]*>.*?</span>', "", ol, flags=re.S)
        for li in re.findall(r"<li[^>]*>(.*?)</li>", ol, re.S):
            t = _plain(re.sub(r"<sup[^>]*>.*?</sup>", "", li, flags=re.S))
            t = re.sub(r"^\(\s*\)\s*", "", t).strip(" :;")
            if t and len(t) < 160:
                senses.append(t)
    out["senses"] = senses[:4]
    return out


def gender_words(gs):
    out = []
    for g in gs:
        out.append(" ".join(GENDER.get(p, p) for p in g.split("-")))
    return ", ".join(dict.fromkeys(out))


def translate(phrase, key, ua):
    """Everything the card shows. {"status": "ok"|"no_entry"|"no_lang", ...}"""
    lang = BY_KEY[key]
    phrase = " ".join(phrase.split())[:80]
    title, eng = _english_text(phrase, ua)
    if not title:
        return {"status": "no_entry", "phrase": phrase, "lang": key}
    tables = translation_tables(eng, lang[2])
    if key in ("vi", "ko"):        # leave out Chữ Nôm and hanja spellings
        tables = [(p, g, [t for t in ts if not re.search(r"[㐀-鿿]", t["word"])]) for p, g, ts in tables]
        tables = [x for x in tables if x[2]]
    if key == "zh":                # prefer Mandarin (cmn); fall back to plain "zh" entries
        cm = [(p, g, [t for t in ts if t["code"] == "cmn"]) for p, g, ts in tables]
        cm = [x for x in cm if x[2]]
        tables = cm or tables
        for _, _, ts in tables:   # Wiktionary lists traditional, then simplified with the pinyin: show one entry
            i = 0
            while i + 1 < len(ts):
                a, b = ts[i], ts[i + 1]
                if not a["tr"] and b["tr"] and len(a["word"]) == len(b["word"]) and re.search(r"[\u3400-\u9fff]", a["word"]):
                    if a["word"] != b["word"]:
                        b["qual"] = ("traditional: " + a["word"] + ("; " + b["qual"] if b["qual"] else ""))
                    del ts[i]
                    continue
                i += 1
    if not tables:
        return {"status": "no_lang", "phrase": phrase, "title": title, "lang": key}
    tables = tables[:5]
    for p, g, ts in tables:
        del ts[5:]
    first = tables[0][2][0]
    if key in NON_LATIN:
        try:
            fill_romanizations([t for _, _, ts in tables for t in ts], title, ua)
        except Exception as ex:
            print(f"translate: romanization failed ({type(ex).__name__})", file=sys.stderr, flush=True)
    details = {}
    try:
        details = word_details(first["word"], lang[3], first["code"], ua)
    except Exception as ex:
        print(f"translate: word page failed ({type(ex).__name__} {getattr(ex, 'code', '')})", file=sys.stderr, flush=True)
    return {"status": "ok", "phrase": phrase, "title": title, "lang": key, "tables": tables, "first": first, "details": details}
