"""The quoted answer box for direct questions ("how tall is mount everest?") and the how-to answer,
both quoting real pages word for word.
"""
import re
import sys
import threading
import urllib.error
import urllib.parse
import urllib.request

import answers
import howto
from core import UA, _quiet, blocked_word, e, strip_tags
from ranking import OFFICIAL_SITES, match_strength, quality, topic_words
from websources import WHEN_SERIES_Q
from pagekit import local_today


QUOTE_SKIP_HIGHLIGHT = {"meaning", "holder", "diff", "where_find", "where", "why", "made_of", "eat", "where_live", "first", "when_is", "who", "super", "capital"}


def _mark(sentence, pat):
    """Escape a quoted sentence and mark the words that answer the question. The words stay exactly as written."""
    if not pat:
        return e(sentence)
    out, last = [], 0
    for m in re.finditer(pat, sentence):
        if m.end() == m.start():
            continue
        out.append(e(sentence[last:m.start()]) + f"<mark>{e(m.group(0))}</mark>")
        last = m.end()
    return "".join(out) + e(sentence[last:])


def prefetch_quote(q, band):
    """Start looking up a question's article while the web search runs."""
    lang = "simple" if band == "k5" else "en"
    if 2 <= len(q) <= 80:
        threading.Thread(target=lambda: _quiet(answers.wiki_suggest, q, lang, UA), daemon=True).start()
    qa = answers.question(q)
    if qa and qa["kind"] != "meaning":         # "what does X mean" usually gets the dictionary box instead
        lang = "simple" if band == "k5" else "en"
        threading.Thread(target=lambda: _quiet(answers.qa_pages, qa, lang, UA), daemon=True).start()


_NUM_WORDS = r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion|dozen|half)\b"
_COLORS = r"\b(red|orange|yellow|green|blue|purple|violet|pink|brown|black|white|gr[ae]y|gold|golden|silver|tan|beige|cream|crimson|scarlet|maroon|cyan|turquoise|amber|ivory|colou?rs?|colou?red)\b"


_SHAPE_UNITS = [
    (r"\s*how fast\b", r"km/h|kph|mph|miles? (?:per|an) hour|kilomet\w+ (?:per|an) hour|knots?|m/s|metres? per second|meters? per second|per hour|per second|speed of"),
    (r"\s*how (?:hot|cold)\b|\s*what(?: is|'s)? the temperature\b", r"°|degrees?|celsius|fahrenheit|kelvin|\b\d+\s*[cfk]\b"),
    (r"\s*how (?:heavy\b|much (?:does|do|did) .+ weigh)", r"\b(?:kg|kilo\w*|g|grams?|tonnes?|tons?|pounds?|lbs?|ounces?|oz|stones?)\b"),
    (r"\s*how much (?:is|are|does|do|did) .+ (?:cost|costs|worth)\b", r"\$|€|£|¥|dollars?|cents?|euros?|pounds?|yen|usd|price"),
    (r"\s*how old (?:is|are|was|were)\b", r"years?|ago|centur|age|born|built|old|founded|since|\b1\d{3}\b|\b20\d{2}\b"),
    (r"\s*how (?:long|many years) (?:do|does|did|can) .+ live\b", r"\blives?|lifespan|life span|life expectancy|longevity|years old|age"),
    (r"\s*how (?:tall|high|deep|far|wide)\b", r"\b(?:m|km|cm|mm|ft|feet|foot|metres?|meters?|miles?|mi|kilomet\w+|inch\w*|in|yards?|light[- ]years?|au)\b|\d\s*(?:m|km|ft)\b"),
]


def answer_shape_ok(q, sentence):
    """A quick sanity check that a quoted sentence is the right kind of answer: a "how tall" answer
    has a number in it, a "when" answer has a date, a "what color" answer names a color."""
    ql, sl = q.lower(), sentence.lower()
    # The answer has to be the kind of thing asked for, not just any number.
    for rx, unit in _SHAPE_UNITS:
        if re.match(rx, ql) and not re.search(unit, sl):
            return False
    if re.match(r"\s*how (tall|high|far|deep|long|much|many|big|old|heavy|wide|fast|hot|cold|large|small)\b", ql):
        return bool(re.search(r"\d", sl) or re.search(_NUM_WORDS, sl))
    if re.match(r"\s*(when|what year)\b", ql):
        return bool(re.search(r"\b\d{3,4}\b|\b(century|bc|bce|ad|ce|ago|january|february|march|april|may|june|july|august|september|october|november|december)\b", sl))
    if re.match(r"\s*what colou?r\b", ql):
        return bool(re.search(_COLORS, re.sub(answers.FOOD_COLOR_RX, " ", sl)))
    if re.match(r"\s*who\b", ql):
        return bool(re.search(r"\b[A-Z][a-z]+(?:\s+[A-Z][a-z.]+)+", sentence))
    return True


def series_box(q, subject, title, results, filt, cfg):
    """"When is wrestlemania?": the last and the next edition of a recurring event, with Wikidata's dates.
    The two sentences are a fixed form filled in from Wikidata ("The next one is ..."), and both editions link
    to their sources. Shown only when the series has at least two dated editions."""
    # "when is the next olympics" tried "2024 Summer Olympics medal table" first. The
    # subject's own article (Wikipedia's redirect turns "Olympics" into "Olympic Games") comes first now.
    cands = [subject.strip()[:1].upper() + subject.strip()[1:]]
    if title:
        cands.append(title)
    for r in results[:5]:
        if "wikipedia.org/wiki/" in r.get("url", ""):
            cands.append(urllib.parse.unquote(r["url"].split("/wiki/", 1)[1].split("#")[0]).replace("_", " "))
    sw = topic_words(subject)
    for t in list(dict.fromkeys(cands))[:4]:
        if not sw or match_strength(sw, t) < 1:
            continue
        qid = _quiet(answers.wikidata_id, t, "en", UA) or ""
        data = _quiet(answers.series_dates, qid, UA, local_today()) if qid else None
        if not data or not (data["last"] or data["next"]):
            continue
        if filt and any(p and blocked_word(p["label"], cfg["blocked_keywords"], cfg["protected_terms"]) for p in (data["last"], data["next"])):
            return ""

        def link(p):
            url = ("https://en.wikipedia.org/wiki/" + urllib.parse.quote(p["wiki"].replace(" ", "_"))) if p["wiki"] else f"https://www.wikidata.org/wiki/{p['qid']}"
            return f'<a href="{e(url)}" rel="noopener noreferrer">{e(p["label"])}</a>'
        today = local_today().isoformat()
        n, l = data["next"], data["last"]
        if n and n["start"][1] >= 11 and n["start"][0] <= today:
            nxt = f'<p class="a-mid">{link(n)} is on now: {e(n["when"])}.</p>'
        elif n:
            nxt = f'<p class="a-mid">The next one is {link(n)}, {"on" if n["start"][1] >= 11 else "in"} {e(n["when"])}.</p>'
        else:
            nxt = '<p class="a-mid">No date for the next one is listed yet.</p>'
        last = f'<p>The last one was {link(l)}, {"on" if l["start"][1] >= 11 else "in"} {e(l["when"])}.</p>' if l else ""
        asked = e(q.strip().rstrip("?")[:1].upper() + q.strip().rstrip("?")[1:]) + "?"
        return (f'<aside class="answer quote series"><p class="a-q">{asked}</p>{nxt}{last}'
                f'<p class="a-src small">Dates from <a href="https://www.wikidata.org/wiki/{e(qid)}" rel="noopener noreferrer">Wikidata</a>, '
                f'the open database behind Wikipedia, for the {data["count"]} editions of {e(t)} listed there. '
                f'Dates can change, so check the organizer for the latest.</p></aside>')
    return ""


NUMBER_KINDS = {"measure", "measure_of", "weigh", "cost", "population", "count", "lifespan", "duration", "distance", "year"}


def quoted_answer(q, results, band, cfg, filt):
    """For a question, one sentence quoted word for word from a trusted page, linked to where it was found.
    No AI and no rewording: the code only chooses which whole sentence to show. If none clearly answers,
    the box says so instead of guessing."""
    qa = answers.question(q)
    if not qa:
        return ""
    lang = "simple" if band == "k5" else "en"
    cands = []      # (score, sentence, page url, page title, site name)
    title, best_wiki = "", 0.0
    for rank, (t, text) in enumerate(_quiet(answers.qa_pages, qa, lang, UA) or []):
        if answers.why_title_clash(qa, t) or answers.part_title(qa, t):
            continue
        found = answers.scored_sentences(qa, text, t)
        s, sc = found[0] if found else ("", 0.0)
        if s:
            sc += (0.5 if qa["kind"] != "why" else 0) - 0.3 * rank      # the closest article wins a tie
            url = f"https://{lang}.wikipedia.org/wiki/" + urllib.parse.quote(t.replace(" ", "_"))
            cands.append((sc, s, url, t, "Wikipedia"))
            if qa["kind"] in NUMBER_KINDS:
                # runners-up from the same article, so one that another source backs up can still be picked
                cands += [(sc2 + (0.5 - 0.3 * rank) - 0.01, s2, url, t, "Wikipedia") for s2, sc2 in found[1:8]]
            if sc > best_wiki:
                best_wiki = sc
                title = t
        elif rank == 0 and not title:
            title = t          # for Wikidata facts, even without a quote
    sm = WHEN_SERIES_Q.match(q)
    if sm and lang == "en":
        box = series_box(q, sm.group(1), title, results, filt, cfg)
        if box:
            return box
    for r in results[:10]:
        url = r.get("url", "")
        host = re.sub(r"^(www\.|m\.)", "", (urllib.parse.urlsplit(url).hostname or "").lower())
        if not host or "wikipedia.org" in host or quality(url, r.get("title", "")) <= 1.0:
            continue          # only careful, reliable sites (see TRUSTED_SITES), and not Wikipedia twice
        snip = re.sub(r"\s*(?:\.\.\.|…)\s*$", "", strip_tags(r.get("snippet", "")))
        if not snip:
            continue
        whole = [x for x in answers.sentences(snip) if x[:1].isupper() and x.rstrip("\"”’)")[-1:] in ".!?"]
        if answers.part_title(qa, r.get("title", "")):
            continue
        s, sc = answers.best_sentence(qa, "\n".join(whole), r.get("title", ""), first_bonus=False)
        if s:
            cands.append((sc, s, url, r.get("title", host), host))
    cands.sort(key=lambda c: -c[0])
    cands = [c for c in cands if answer_shape_ok(q, c[1])]
    if filt:
        cands = [c for c in cands if not blocked_word(c[1], cfg["blocked_keywords"], cfg["protected_terms"])]
    facts, qid, holder = [], "", ""
    if qa["kind"] == "holder" and title:
        # Who holds it now, from Wikidata. If the quoted sentence names someone else, the two sources
        # disagree (one of them is out of date), so no box is shown at all.
        qid = _quiet(answers.wikidata_id, title, lang, UA) or ""
        held = _quiet(answers.current_holders, qid, UA, qa["pids"]) or []
        names = list(dict.fromkeys(n for _, n in held))
        if len(names) > 1:
            held, names = [], []
        if names and cands:
            last = names[0].split()[-1].lower()
            if not re.search(rf"(?i)\b{re.escape(last)}\b", cands[0][1]):
                print(f"quote: holder sources disagree for {q[:60]!r}", file=sys.stderr, flush=True)
                return ""
        holder = names[0] if names else ""
        facts = [(label, name, "") for label, name in held[:1]]
    elif qa["pids"] and title:
        qid = _quiet(answers.wikidata_id, title, lang, UA) or ""
        facts = _quiet(answers.wikidata_props, qid, qa["pids"], UA) or []
        if filt:
            facts = [f for f in facts if not blocked_word(f[1], cfg["blocked_keywords"], cfg["protected_terms"])]
    if qa["kind"] == "where_find":
        site = OFFICIAL_SITES.get(qa["subject"].lower()) or _quiet(answers.official_site, qa["subject"], UA) or ""
        if site.startswith(("https://", "http://")):
            facts = [("Official site", re.sub(r"^https?://(www\.)?", "", site).rstrip("/")[:40], site)] + facts
            qid = qid if facts[1:] else ""
    # A number is shown only when a second, separate source states the same number
    # (another site among the results, or Wikidata). The first sentence that another source backs up wins,
    # so "live up to eighty years" (backed by a page saying 80) beats an unbacked "may live to 90 years".
    agree_h, unbacked = "", False
    if qa["kind"] in NUMBER_KINDS and cands:
        years = qa["kind"] == "year"
        hostof = lambda u: re.sub(r"^(www\.|m\.|en\.|simple\.)", "", (urllib.parse.urlsplit(u).hostname or "").lower())
        others = [(c[1], c[2], c[4]) for c in cands]
        others += [(f"{v}", f"https://www.wikidata.org/wiki/{qid}" if qid else "https://www.wikidata.org/", "Wikidata") for _, v, _ in facts]
        others += [(f'{r.get("title", "")} {strip_tags(r.get("snippet", ""))}', r.get("url", ""), hostof(r.get("url", ""))) for r in results[:10]]
        backed = None
        for c in cands[:8]:
            if not answers.numbers_in(c[1], years):
                continue
            for txt, url, name in others:
                # another site, Wikidata, or another Wikipedia article (written and sourced separately)
                if url and (hostof(url) != hostof(c[2]) or ("wikipedia.org/wiki/" in url and url.split("#")[0] != c[2].split("#")[0])) \
                        and answers.numbers_agree(c[1], txt, years):
                    backed = (c, url, name)
                    break
            if backed:
                break
        if not backed:
            # The other-language Wikipedia (Simple English for
            # English, and the reverse on K-5) is written separately by other editors, so its own best sentences
            # can back the number when no other site is in the results.
            alt = "en" if lang == "simple" else "simple"
            extra = []
            # Three articles and eight sentences each ("how many bones are in the human body?" on a school
            # address found the number once but no backing in two articles with four sentences each).
            for t2, text2 in (_quiet(answers.qa_pages, qa, alt, UA, 3) or []):
                u2 = f"https://{alt}.wikipedia.org/wiki/" + urllib.parse.quote(t2.replace(" ", "_"))
                extra += [(s2, u2, "Simple English Wikipedia" if alt == "simple" else "Wikipedia")
                          for s2, _ in (answers.scored_sentences(qa, text2, t2) or [])[:8]]
            for c in cands[:8]:
                if not answers.numbers_in(c[1], years):
                    continue
                hit = next(((u, nm) for txt, u, nm in extra if answers.numbers_agree(c[1], txt, years)), None)
                if hit:
                    backed = (c, hit[0], hit[1])
                    break
        if not backed and qa["kind"] == "count":
            # "How many bones": a separate Wikipedia article (either language) that states the same count anywhere,
            # not only in its best sentences ("Bone": "...leaving a total of 206 separate bones in the adult").
            # Only the number right before the counted word is compared. Same articles as above, so no new calls.
            extra, read = [], []
            noun = answers.counted_noun(qa)
            for lg in (lang, alt):
                # also the counted thing's own article ("Bone": "...leaving a total of 206 separate bones in the adult")
                pages = (_quiet(answers.qa_pages, qa, lg, UA, 3) or []) + ((_quiet(answers.wiki_pages, noun, lg, UA, 1) or []) if noun else [])
                read += [f"{lg}:{t2}" for t2, _ in pages]
                for t2, text2 in pages:
                    u2 = f"https://{lg}.wikipedia.org/wiki/" + urllib.parse.quote(t2.replace(" ", "_"))
                    extra += [(s2, u2, "Simple English Wikipedia" if lg == "simple" else "Wikipedia")
                              for s2 in answers.count_sentences(qa, text2)]
            for c in cands[:8]:
                hit = next(((u, nm) for txt, u, nm in extra
                            if u.split("#")[0] != c[2].split("#")[0] and answers.counts_agree(qa, c[1], txt)), None)
                if hit:
                    backed = (c, hit[0], hit[1])
                    break
            if not backed:      # for the journal, so a "won't guess" box can be traced (no visitor data, just article names)
                print(f"quote: no second source for the count in {q[:60]!r}; read {', '.join(read) or 'nothing'}; "
                      f"{len(extra)} count sentences", file=sys.stderr, flush=True)
        if backed:
            cands = [backed[0]] + [c for c in cands if c is not backed[0]]
            agree_h = (f'<p class="a-src small a-agree">The same number is on <a href="{e(backed[1])}" rel="noopener noreferrer">'
                       f'{e(backed[2] if backed[2] != "Wikidata" else "Wikidata")}</a>.</p>')
        else:
            cands, unbacked = [], True
    asked = e(qa["q"][:1].upper() + qa["q"][1:]) + "?"
    fact_h = ""
    if facts:
        rows = "".join(f'<div><dt>{e(l)}</dt><dd>{f"<a href={chr(34)}{e(link)}{chr(34)} rel={chr(34)}noopener noreferrer{chr(34)}>{e(v)}</a>" if link else e(v)}</dd></div>' for l, v, link in facts)
        fact_h = f'<dl class="a-facts">{rows}</dl>' + (f'<p class="a-src small">Facts from <a href="https://www.wikidata.org/wiki/{e(qid)}" '
                  f'rel="noopener noreferrer">Wikidata</a>, the open database behind Wikipedia.</p>' if qid else
                  '<p class="a-src small">Official site from Wikidata, the open database behind Wikipedia.</p>')
    if not cands:
        if fact_h:
            return f'<aside class="answer quote facts-only"><p class="a-q">{asked}</p>{fact_h}</aside>'
        if qa["kind"] in answers.QUIET_KINDS:
            return ""          # nothing clearly answers: no box, the page stays as it was
        if unbacked:
            return (f'<aside class="answer qnone"><p class="a-q">{asked}</p><p class="muted">Wysp found a number on one page, but no '
                    f'second source said the same, so it won\'t guess. The results below are the best places to look.</p></aside>')
        return (f'<aside class="answer qnone"><p class="a-q">{asked}</p><p class="muted">Wysp didn\'t find a sentence on a trusted page '
                f'that answers this word for word, so it won\'t guess. The results below are the best places to look.</p></aside>')
    sc, s, url, ptitle, site = cands[0]
    pat = None
    if qa["kind"] not in QUOTE_SKIP_HIGHLIGHT:
        pat = re.compile(rf"(?i)\b(?:{qa['need']})" if qa["need"] and qa["kind"] != "color" else rf"(?i)\b(?:{qa['cue']})\b")
    elif qa["kind"] == "holder":
        pat = re.compile(rf"\b{re.escape(holder)}\b" if holder and holder in s else qa["need"])
    link = answers.text_fragment(url, s)
    keep = ' data-keep="1"' if qa["kind"] in answers.QUIET_KINDS else ""     # added on top: everything else on the page stays
    return (f'<aside class="answer quote"{keep}><p class="a-q">{asked}</p>'
            f'<blockquote class="a-quote" cite="{e(url)}"><p>“{_mark(s, pat)}”</p></blockquote>'
            f'<p class="a-src">From <a href="{e(link)}" rel="noopener noreferrer">{e(ptitle)}</a> · {e(site)}</p>{agree_h}{fact_h}'
            f'<p class="muted small">Quoted word for word from the page. Wysp doesn\'t write or change answers, so check the source for the full story.</p></aside>')


_APPLIANCE = re.compile(r"(?i)\b(?:slow[- ]cooker|crock[- ]?pot|instant pot|air[- ]fryer|pressure cooker|dutch oven|sheet[- ]pan|one[- ]pot|stove[- ]?top)\b")


def how_answer(q, results, band, cfg, filt, school):
    """For "how to" searches: a step list a page publishes itself, or a Stack Exchange answer. Word for word."""
    if not howto.is_howto(q):
        return ""
    words = topic_words(howto.topic(q))
    # A recipe's name rarely says which appliance it was cooked in: "Classic Pot Roast" answers
    # "slow cooker pot roast recipe", so the dish words alone may also match.
    dish = topic_words(howto.topic(_APPLIANCE.sub(" ", q)))
    dish = dish if dish and dish != words else []
    match = lambda t: (match_strength(words, t) >= (1.0 if len(words) <= 2 else 0.6)
                       or bool(dish) and match_strength(dish, t) >= (1.0 if len(dish) <= 2 else 0.6))
    ok = (lambda t: not blocked_word(t, cfg["blocked_keywords"], cfg["protected_terms"])) if filt else (lambda t: True)
    asked = e(q[:1].upper() + q[1:].rstrip("?")) + "?"
    try:
        demoted = set(cfg.get("demoted_sites", []))
        pages = [r for r in results if quality(r["url"], r.get("title", ""), (), demoted) >= 1.0]
        # A FAQ answer must be to the same question: its first topic word, usually the action ("clean"), has to be
        # in it. For example, "best way to clean a cast iron pan" quoted the answer to "Can I soak my cast iron pan?".
        faq = lambda t: match(t) and (not words or match_strength(words[:1], t) >= 1)
        st = howto.best_steps(q, pages, UA, match, ok, faq_match=faq)
    except Exception as ex:
        print(f"howto: steps failed ({type(ex).__name__})", file=sys.stderr, flush=True)
        st = None
    if st:
        if st["kind"] == "faq":
            return (f'<aside class="answer quote howto"><p class="a-q">{asked}</p>'
                    f'<blockquote class="a-quote" cite="{e(st["url"])}"><p>“{e(st["steps"][0])}”</p></blockquote>'
                    f'<p class="a-src">From <a href="{e(st["url"])}" rel="noopener noreferrer">{e(st["title"] or st["site"])}</a> · {e(st["site"])}</p>'
                    f'<p class="muted small">The page\'s own answer to “{e(st["name"])}”, word for word.</p></aside>')
        ing = ""
        if st["ingredients"]:
            ing = (f'<details class="ing"><summary>Ingredients ({len(st["ingredients"])})</summary><ul>'
                   + "".join(f"<li>{e(i)}</li>" for i in st["ingredients"]) + "</ul></details>")
        steps = "".join(f"<li>{e(x)}</li>" if x != "…" else '<li class="more">More steps on the page</li>' for x in st["steps"])
        meta = f' · {e(st["time"])}' if st["time"] else ""
        return (f'<aside class="answer howto"><p class="a-q">{asked}</p><h2 class="a-word">{e(st["name"])}</h2>{ing}'
                f'<ol class="steps">{steps}</ol>'
                f'<p class="a-src">Steps from <a href="{e(st["url"])}" rel="noopener noreferrer">{e(st["site"])}</a>{meta}</p>'
                f'<p class="muted small">The page\'s own step list, word for word. Wysp doesn\'t write or change steps.</p></aside>')
    if band == "k5":
        return ""
    try:
        se = howto.stack_answer(q, UA, match, ok)
    except Exception as ex:
        print(f"howto: Stack Exchange failed ({type(ex).__name__})", file=sys.stderr, flush=True)
        se = None
    if not se:
        return ""
    body = ""
    for kind, t in se["parts"]:
        body += f"<pre>{e(t)}</pre>" if kind == "code" else (f"<p>• {e(t)}</p>" if kind == "li" else f"<p>{e(t)}</p>")
    badge = " · accepted answer" if se["accepted"] else ""
    return (f'<aside class="answer quote se"><p class="a-q">{asked}</p>'
            f'<p class="a-src">On {e(se["site_name"])}: <a href="{e(se["q_url"])}" rel="noopener noreferrer">{e(se["question"])}</a></p>'
            f'<blockquote class="a-quote" cite="{e(se["url"])}">{body}</blockquote>'
            f'<p class="a-src">Answer by {e(se["author"])} · {se["score"]} votes{badge} · <a href="{e(se["url"])}" rel="noopener noreferrer">Read the full answer</a></p>'
            f'<p class="muted small">Quoted from Stack Exchange under <a href="https://creativecommons.org/licenses/by-sa/4.0/" rel="noopener noreferrer">CC BY-SA 4.0</a>. '
            f'Wysp doesn\'t write or change answers.</p></aside>')
