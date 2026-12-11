"""Checks for Today on Wysp (today.py). Run: python3 tools/test_today.py  (no network needed)."""
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import today  # noqa: E402

fails = []


def ok(cond, msg):
    if not cond:
        fails.append(msg)


ok(today.selfcheck() == [], f"selfcheck: {today.selfcheck()}")

film = next(i for i in today.FILMS if i["id"] == "his_girl_friday")
learn = next(i for i in today.LEARN if i["id"] == "Gemini4")
music = next(i for i in today.MUSIC if i["id"] == "musopen-smetana-vltava-compressed")
rec = lambda **md: {"metadata": md, "files": []}
ok(today.judge(film, rec(mediatype="movies", title="His Girl Friday", licenseurl="http://creativecommons.org/licenses/publicdomain/",
                         collection=["feature_films"], runtime="1:31:44")) == (True, "", "1 h 32 min"), "PD feature passes with runtime")
ok(not today.judge(film, rec(mediatype="movies", title="His Girl Friday", licenseurl="http://creativecommons.org/licenses/by/3.0/",
                             collection=["feature_films"]))[0], "CC BY feature refused")
ok(not today.judge(film, rec(mediatype="movies", title="His Girl Friday", collection=["feature_films"]))[0], "no licence, not a PD collection: refused")
ok(not today.judge(film, rec(mediatype="movies", title="Something else", licenseurl="http://creativecommons.org/licenses/publicdomain/"))[0], "title changed: refused")
ok(not today.judge(film, rec(mediatype="audio", title="His Girl Friday", licenseurl="http://creativecommons.org/licenses/publicdomain/"))[0], "wrong media: refused")
ok(today.judge(learn, rec(mediatype="movies", title="Gemini 4", collection=["nasa"]))[0], "NASA collection counts as public domain")
ok(today.judge(music, rec(mediatype="audio", title="MUSOPEN: Smetana: Vltava (Compressed)", collection=["musopen"]))[0], "Musopen collection counts")
ok(not today.judge(film, {})[0], "missing item refused")
ok(not today.judge(film, {"metadata": {"mediatype": "movies", "title": "His Girl Friday"}, "is_dark": True})[0], "dark item refused")
audio = {"metadata": {"mediatype": "audio", "title": "Vltava", "collection": "musopen"},
         "files": [{"name": "a.mp3", "source": "original", "length": "300"}, {"name": "b.mp3", "source": "original", "length": "420.5"}]}
ok(today.judge(music, audio)[2] == "12 min", "audio length adds up tracks")

# Playable files: the h.264 MP4 for films, VBR MP3 tracks in album order for music.
vid = {"files": [{"name": "x.avi", "format": "Cinepack"}, {"name": "x_512kb.mp4", "format": "512Kb MPEG4"}, {"name": "x.mp4", "format": "h.264", "length": "642"}]}
ok([f["name"] for f in today.media_files(film, vid)] == ["x.mp4"], "film plays the h.264 mp4")
alb = {"files": [{"name": "b.mp3", "format": "VBR MP3", "track": "2", "title": "Two"}, {"name": "a.mp3", "format": "VBR MP3", "track": "1/2", "title": "One", "length": "1:05"},
                 {"name": "a.flac", "format": "Flac"}]}
mf = today.media_files(music, alb)
ok([f["title"] for f in mf] == ["One", "Two"] and mf[0]["secs"] == 65, f"album tracks in order: {mf}")
ok(today.media_files(film, {"files": [{"name": "x.avi", "format": "Cinepack"}]}) == [], "no playable file: link only")
today._meta[film["id"]] = {"ok": True, "t": 9e18, "runtime": "", "files": [{"name": "x y.mp4", "title": "x", "secs": 0}]}
card = today._card_archive(film, "film")
ok('preload="none"' in card and "https://archive.org/download/his_girl_friday/x%20y.mp4" in card and 'target="_blank"' in card, "film card has a click-to-play player and a new-tab link")
today._meta.pop(film["id"])
ok('target="_blank"' in today._card_archive(film, "film") and "<video" not in today._card_archive(film, "film"), "without files: a new-tab link, no player")

# Same picks for the same day, different picks on different days, December holiday films every other day.
d = dt.date(2026, 12, 6)
ok(today.picks(d) == today.picks(d), "deterministic")
ok(len({today.pick("book", d + dt.timedelta(days=i))["id"] for i in range(20)}) == 20, "20 different books in 20 days")
dec = [today.pick("film", dt.date(2026, 12, n)) for n in range(1, 32)]
ok(sum(1 for f in dec if f.get("months")) >= 14, "holiday films about every other day in December")
ok(not any(today.pick("film", dt.date(2026, 7, n)).get("months") for n in range(1, 32)), "no holiday films in July")

# School bands only ever see picks marked for them.
for band, levels in today.LEVELS.items():
    for n in range(400):
        p = today.picks(d + dt.timedelta(days=n), band)
        for k, it in p.items():
            ok(it is not None and it["level"] in levels, f"{band} {k} day {n}: {it and it['level']}")
            if not it or it["level"] not in levels:
                break

# A pick the Archive check refused is skipped for the next one.
first = today.pick("film", d)
today._meta[first["id"]] = {"ok": False, "t": 9e18}
ok(today.pick("film", d)["id"] != first["id"], "refused pick skipped")
today._meta.pop(first["id"])

html = today.today_html(d, "k5", True)
ok("Book of the day" in html and "Music of the day" in html and "Earlier this week" in html, "page sections")
ok("Detour" not in html and "Nosferatu" not in html, "k5 page has no grown-up films")

print("today tests:", "all passed" if not fails else f"{len(fails)} failed")
for f in fails[:30]:
    print(" -", f)
sys.exit(1 if fails else 0)
