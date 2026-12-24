"""Background jobs: the homepage example checks (Try asking), the monthly link check and the
nightly search tests.
"""
import html
import json
import re
import sys
import time

import answers
import howto
import learnindex
import linkcheck
from core import FACTS_PATH, HERE, SCHOOL_INDEX_PATH, UA, WYSP_VERSION, e, load_config
from guard import _req
from ranking import OFFICIAL_SITES, match_strength, topic_words
from blend import blended_search
from pagekit import COMMUNITY_FACTS_PATH, TEACHER_SITES, TRY_ASK, TRY_ASK_KIDS
from toolcards import instant_answer
from answerbox import how_answer, quoted_answer


# Words a right answer to an example is sure to contain. A quote without them is wrong-looking
# ("why is the sky blue?" once quoted a football jersey sentence), so the example is hidden.
TRYASK_EXPECT = {"why is the sky blue": r"scatter|wavelength|rayleigh|sunlight|light", "why do leaves change color": r"chlorophyll|pigment|green",
                 "what do pandas eat": r"bamboo", "who invented the telephone": r"bell|meucci", "how far is the moon from earth": r"\d",
                 "how tall is mount everest": r"\d", "what is the largest planet": r"jupiter", "how big is the sun": r"\d",
                 "how long do sea turtles live": r"live|lifespan|life span|years old",
                 "difference between frogs and toads": r"skin|legs|warty|smooth|dry|body|bodies|eggs"}
TRYASK_PATH = HERE / "data" / "tryask.json"   # which example questions answered well last time (questions only)


def tryask_status():
    try:
        return json.loads(TRYASK_PATH.read_text())
    except (OSError, ValueError):
        return {}


def tryask_check(q, school):
    """Does this example get a real answer box from the free sources alone (no Brave, no Mojeek)?"""
    cfg = load_config()
    band = "6-8" if school else cfg.get("default_band", "9-12")
    filt = bool(cfg.get("school_filter")) or school
    prefs = {"safe": "strict"}
    _req.prefs, _req.band, _req.q, _req.path, _req.school = prefs, band, q, "/search", school
    results, _failed, _used = blended_search(q, 1, cfg, "strict", band, False, "")
    ans = instant_answer(q, prefs, {}, school, cfg, filt) or quoted_answer(q, results, band, cfg, filt) or ""
    if (not ans or 'class="answer qnone' in ans) and howto.is_howto(q):
        ans = how_answer(q, results, band, cfg, filt, school) or ans
    good = bool(ans) and 'class="answer qnone' not in ans and ("a-quote" in ans or "a-facts" in ans or 'class="steps' in ans or "a-big" in ans
                                                              or 'class="a-mid"' in ans)      # a-mid: the "when is <event>" series box
    said = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", ans))).strip()
    if good and "a-quote" in ans:
        quote = html.unescape(re.sub(r"<[^>]+>", "", (re.search(r'<blockquote class="a-quote".*?</blockquote>', ans, re.S) or [""])[0]))
        expect = TRYASK_EXPECT.get(q.lower().rstrip("?"))
        # The subject's own words, checked against the quote and the page it came from: a sentence on the
        # "Mount Everest" page may say "Its height..." (correct quotes were once hidden as "about something else").
        qa = answers.question(q)
        words = topic_words(qa["subject"]) if qa else topic_words(q)
        src = re.search(r'class="a-src">From <a [^>]*>([^<]*)</a>', ans)
        if expect and not re.search(rf"(?i){expect}", quote):
            good, said = False, "the quote doesn't look like an answer: " + said
        elif words and match_strength(words, quote + " " + html.unescape(src.group(1) if src else "")) < 0.5:
            good, said = False, "the quote is about something else: " + said
    if not good and "marginalia" in set(_failed) | set(getattr(_req, "quiet_failed", None) or []):
        # The free web index (Marginalia) didn't answer this time, and many answers need its ordinary web pages
        # (a how-to's steps, a second site backing "what color is figgy pudding?"). That says nothing about the
        # example, so it isn't marked a weak spot, the same way the search tests skip it. Checked again within the hour.
        return None, "Marginalia didn't answer"
    return good, said[:300]


def tryask_refresh():
    """Checks every example question once a day, slowly, and keeps the ones that answer well."""
    time.sleep(90)
    while True:
        st = tryask_status()
        for school, pool in ((False, TRY_ASK), (True, TRY_ASK_KIDS)):
            for q in pool:
                key = ("k:" if school else "") + q
                last = st.get(key, {})
                if time.time() - last.get("t", 0) < (86400 if last.get("ok") is not False else 3 * 3600) and last.get("v") == WYSP_VERSION:
                    continue          # checked today with this version (a new version checks again); a hidden one after 3 hours,
                                      # in case a source was only slow or busy at the time
                try:
                    ok, said = tryask_check(q.rstrip("?"), school)
                except Exception as ex:
                    ok, said = None, f"check failed ({type(ex).__name__})"
                if ok is not None:
                    # "expect" goes along so the search tests can hold the example to the same words
                    st[key] = {"ok": ok, "t": time.time(), "said": said, "v": WYSP_VERSION,
                               "expect": TRYASK_EXPECT.get(q.lower().rstrip("?"), "")}
                    try:
                        TRYASK_PATH.parent.mkdir(parents=True, exist_ok=True)
                        TRYASK_PATH.write_text(json.dumps(st, indent=1))
                    except OSError:
                        pass
                time.sleep(4)
        time.sleep(3600)


def own_link_lists():
    """Every address Wysp chose by hand, with where it's listed (for the monthly dead link check)."""
    out = [(url, "official sites") for url in set(OFFICIAL_SITES.values())]
    out += [(home, "teacher sites") for _, _, _, home, _ in TEACHER_SITES]
    for path, label in ((SCHOOL_INDEX_PATH, "school picks"), (FACTS_PATH, "Did you know? sources"),
                        (COMMUNITY_FACTS_PATH, "Did you know? sources")):
        try:
            for r in json.loads(path.read_text()):
                if isinstance(r, dict) and r.get("url"):
                    out.append((r["url"], label))
        except (OSError, ValueError, TypeError):
            pass
    try:
        out += [(u, "WyspBot crawl seeds") for u, _ in learnindex.read_seeds()]
    except (OSError, ValueError):
        pass
    return out


def linkcheck_loop():
    """Monthly check of our own link lists, in the afternoon (UTC), away from the nightly tests and crawl."""
    time.sleep(1800)
    while True:
        try:
            kind, urls = linkcheck.due(HERE / "data")
            if kind and 14 <= time.gmtime().tm_hour <= 20:
                linkcheck.run(own_link_lists(), HERE / "data", UA, only=urls,
                              log=lambda m: print(m, file=sys.stderr, flush=True))
        except Exception as ex:
            print(f"linkcheck: failed ({type(ex).__name__}: {ex})", file=sys.stderr, flush=True)
        time.sleep(3600)


def linkcheck_admin():
    bad, st = linkcheck.problems(HERE / "data", current={u for u, _ in own_link_lists()})
    when = time.strftime("%Y-%m-%d", time.gmtime(st["last_full"])) if st.get("last_full") else "not yet"
    n = len(st.get("rows", {}))
    head = (f'<h4 id="links">Our own link lists</h4><p class="muted">Once a month Wysp visits every address we picked by hand '
            f'(official sites, teacher sites, school picks, “Did you know?” sources, WyspBot’s crawl seeds): {n} addresses, last full check {e(when)}. '
            'A problem is listed only after two checks a day apart. Nothing is removed on its own.</p>')
    if not bad:
        return head + ("<p>No broken or moved addresses.</p>" if st.get("last_full") else "")
    rows = "".join(f'<tr><td><small>{e(u)}</small></td><td>{e(", ".join(r["where"]))}</td><td>{e(linkcheck.describe(r["status"], r["code"], r["final"]))}</td></tr>'
                   for u, r in bad)
    text = "\n".join(f"{u} ({', '.join(r['where'])}): {linkcheck.describe(r['status'], r['code'], r['final'])}" for u, r in bad)
    return (head + f'<div class="tablebox"><table><thead><tr><th>Address</th><th>Listed in</th><th>Problem</th></tr></thead><tbody>{rows}</tbody></table></div>'
            f'<label>As text, to copy and send back<textarea rows="5" readonly>{e("Wysp link check:" + chr(10) + text)}</textarea></label>')


AUTOTESTS_PATH = HERE / "data" / "autotests.json"


def auto_tests_loop():
    """Every search test runs by itself, free sources only, each night at about midnight
    Eastern (05:00 UTC, before WyspBot's crawl at 07:00) and about 10 minutes after a new version starts.
    The report says what newly broke or got fixed since the last full run."""
    import searchtests
    time.sleep(600)
    while True:
        try:
            cfg = load_config()
            st = tryask_status_file(AUTOTESTS_PATH)
            now = time.gmtime()
            today = time.strftime("%Y-%m-%d", now)
            rep = searchtests.last_report() or {}
            new_version = st.get("version") != WYSP_VERSION and rep.get("version") != WYSP_VERSION
            nightly = now.tm_hour == 5 and st.get("day") != today
            if cfg.get("auto_tests", True) and (nightly or new_version) and not searchtests.running()[0]:
                st.update(day=today if nightly else st.get("day", ""), version=WYSP_VERSION, started=time.time())
                AUTOTESTS_PATH.parent.mkdir(parents=True, exist_ok=True)
                AUTOTESTS_PATH.write_text(json.dumps(st))
                print(f"search tests: {'nightly' if nightly else 'new version'} run started", file=sys.stderr, flush=True)
                r = searchtests.run(full=True, log=lambda m: None, auto=True)
                if r:
                    ch = r.get("changes") or {}
                    print(f"search tests: {r['passed']} of {r['total']} passed; {len(ch.get('broken', []))} newly broken, "
                          f"{len(ch.get('fixed', []))} newly fixed", file=sys.stderr, flush=True)
        except Exception as ex:
            print(f"search tests: nightly run failed ({type(ex).__name__}: {ex})", file=sys.stderr, flush=True)
        time.sleep(600)


def tryask_status_file(path):
    try:
        d = json.loads(path.read_text())
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def tryask_admin():
    st = tryask_status()
    rows = []
    for school, pool in ((False, TRY_ASK), (True, TRY_ASK_KIDS)):
        for q in pool:
            r = st.get(("k:" if school else "") + q)
            mark = "not checked yet" if not r else ("shown" if r["ok"] else "hidden: " + (r.get("said") or "no answer box")[:140])
            rows.append(f"<li>{'(school) ' if school else ''}{e(q)} <span class=\"muted\">{e(mark)}</span></li>")
    hidden = [f"{'(school) ' if k.startswith('k:') else ''}{k[2:] if k.startswith('k:') else k}: {r.get('said') or 'no answer box'}"
              for k, r in st.items() if isinstance(r, dict) and r.get("ok") is False]
    copy = (f'<label>Hidden examples as text, to copy and send back<textarea rows="4" readonly>{e(chr(10).join(hidden))}</textarea></label>'
            if hidden else "")
    return ('<h4>“Try asking” examples</h4><p class="muted">Each example is checked once a day with the free sources only. '
            'An example is shown on the homepage only if it got a real answer box. A hidden example is a weak spot: it is also '
            'a search test (category “try asking”), its reason is added to the search test failures text, and WyspBot looks for '
            'better pages on it at night.</p><ul class="small">' + "".join(rows) + "</ul>" + copy)
