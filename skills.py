"""Wysp's /skills page: a Skills & Trades shelf of free, openly licensed textbooks and training manuals.

Subjects: trades basics, electrical, plumbing,
heating and cooling, welding, carpentry and building maintenance, cooking and food safety, nursing
assistant, first aid and disaster readiness, bookkeeping and small business, computers and IT,
auto and diesel, gardening and farming.

Rules:
  - Only books that people already wrote and published for free: open textbooks (Creative Commons)
    and US government training material (public domain). Nothing rewritten, nothing made by AI.
  - Every book shows who made it and its licence, and links to the original.
  - "Save for offline" only where the licence allows copies (public domain or Creative Commons).
    The saved file is the publisher's own file, unchanged, so "no derivatives" licences are kept too.
    Books that are free to read but not free to copy are links only.
  - The server downloads each allowed file once (data/skills/), checks it really is a PDF, and only
    then offers Save, with its size. Nothing is downloaded to a visitor's device until they tap Save.
    The saved copy sits in that browser's "wysp-saved" cache; Wysp keeps no record of who saved what.
  - Canadian textbooks are labelled: their skills carry over, their codes and rules may not.
  - Licensed work (electrical, plumbing, gas) carries "For learning. Check your local rules."

Book pages and licences were checked by hand when added. Download links for some books could not be
tried from the build machine; the server tries them itself and simply leaves Save off for any that fail.
"""
import html
import re
import shutil
import threading
import time
import urllib.request
from pathlib import Path

e = lambda s: html.escape(str(s), quote=True)
VERSION = ""          # server.py sets this to WYSP_VERSION for the script link

MAX_FILE = 90_000_000        # one book: at most 90 MB
MAX_TOTAL = 1_500_000_000    # the whole shelf on the server: at most 1.5 GB
MIN_FREE = 3_000_000_000     # never download when the disk has less than 3 GB free

LICENCES = {
    "pd": ("Public domain", "US government work, free to copy", "https://www.usa.gov/government-copyright"),
    "by": ("CC BY 4.0", "Free to copy and share with credit", "https://creativecommons.org/licenses/by/4.0/"),
    "by-sa": ("CC BY-SA", "Free to copy and share with credit, same licence", "https://creativecommons.org/licenses/by-sa/4.0/"),
    "by-nc": ("CC BY-NC 4.0", "Free to copy and share with credit, not for sale", "https://creativecommons.org/licenses/by-nc/4.0/"),
    "by-nc-sa": ("CC BY-NC-SA 4.0", "Free to copy and share with credit, not for sale, same licence", "https://creativecommons.org/licenses/by-nc-sa/4.0/"),
    "dsl": ("Design Science License", "Free to copy and share", "https://www.ibiblio.org/kuphaldt/electricCircuits/DC/DC_A3.html"),
    "read": ("Free to read", "Free to read online; not free to copy, so Wysp only links to it", ""),
}
COPY_OK = {"pd", "by", "by-sa", "by-nc", "by-nc-sa", "dsl"}

ECO = "https://openlibrary-repo.ecampusontario.ca/jspui"
TCC = "Trades Access Common Core, BCcampus / SkilledTradesBC"


def B(id, title, by, lic, url, file="", note="", ca=False):
    return {"id": id, "title": title, "by": by, "lic": lic, "url": url, "file": file if lic in COPY_OK else "",
            "note": note, "ca": ca}


def pb(host, slug):
    """A Pressbooks book: (read online, PDF download)."""
    return f"https://{host}/{slug}/", f"https://{host}/{slug}/open/download?type=pdf"


SUBJECTS = [
    dict(id="basics", title="Trades basics", licensed=False,
         blurb="Where every trade starts: working safely, hand and power tools, ladders, trades math and reading drawings.",
         words="trade trades tradesperson apprentice apprenticeship vocational blueprint blueprints construction", phrases="skilled trades|trades math|power tools|hand tools",
         books=[
             B("tcc-a1", "Control Workplace Hazards (Common Core A-1)", TCC, "by", f"{ECO}/handle/123456789/278", f"{ECO}/bitstream/123456789/278/4/A1.pdf", ca=True),
             B("tcc-a4", "Personal Safety (Common Core A-4)", TCC, "by", f"{ECO}/handle/123456789/272", f"{ECO}/bitstream/123456789/272/4/A4.pdf", ca=True),
             B("tcc-c1", "Hand Tools (Common Core C-1)", TCC, "by", f"{ECO}/handle/123456789/317", f"{ECO}/bitstream/123456789/317/5/C1.pdf", ca=True),
             B("tcc-c2", "Power Tools (Common Core C-2)", TCC, "by", f"{ECO}/handle/123456789/280", f"{ECO}/bitstream/123456789/280/5/C2.pdf", ca=True),
             B("tcc-d1", "Trades Math (Common Core D-1)", TCC, "by", f"{ECO}/handle/123456789/327", f"{ECO}/bitstream/123456789/327/4/D1.pdf", ca=True),
             B("tcc-d3", "Read Drawings and Specifications (Common Core D-3)", TCC, "by", f"{ECO}/handle/123456789/415", f"{ECO}/bitstream/123456789/415/5/D3.pdf", ca=True),
             B("mathtrades1", "Math for Trades: Volume 1", "Chad Flinn and Mark Overgaard, BCcampus", "by", *pb("opentextbc.ca", "mathfortrades1"), ca=True),
             B("blueprint", "Basic Blueprint Reading", "Ric Costin, Open Oregon Educational Resources", "by", *pb("openoregon.pressbooks.pub", "blueprint")),
             B("osha-tools", "Hand and Power Tools", "OSHA, US Department of Labor", "pd", "https://www.osha.gov/publications/bytopic/hand-and-power-tools", "https://www.osha.gov/Publications/osha3080.pdf"),
             B("osha-ladders", "Stairways and Ladders", "OSHA, US Department of Labor", "pd", "https://www.osha.gov/publications/bytopic/stairways-and-ladders", "https://www.osha.gov/Publications/osha3124.pdf"),
         ]),
    dict(id="electrical", title="Electrical", licensed=True,
         blurb="How electricity works, circuits, meters and staying safe around power.",
         words="electrical electrician electricians electricity wiring circuits multimeter breadboard breadboards", phrases="electric circuits|electronics projects|wire an led|led circuit",
         books=[
             B("tcc-e1", "Basic Electricity (Common Core E-1)", TCC, "by", f"{ECO}/handle/123456789/419", f"{ECO}/bitstream/123456789/419/5/E1.pdf", ca=True),
             B("tcc-e4", "Use Multimeters (Common Core E-4)", TCC, "by", f"{ECO}/handle/123456789/423", f"{ECO}/bitstream/123456789/423/4/E4.pdf", ca=True),
             B("lec", "Lessons in Electric Circuits (6 volumes)", "Tony R. Kuphaldt", "dsl", "https://www.ibiblio.org/kuphaldt/electricCircuits/",
               note="A classic free textbook, DC to AC to digital. Read it chapter by chapter online."),
             B("osha-elec", "Controlling Electrical Hazards", "OSHA, US Department of Labor", "pd", "https://www.osha.gov/electrical", "https://www.osha.gov/sites/default/files/publications/osha3075.pdf"),
             # Hands-on breadboard and LED projects. SparkFun's tutorials are CC BY-SA 4.0 (stated on each page).
             B("sfe-circuit", "What is a Circuit?", "SparkFun Electronics", "by-sa", "https://learn.sparkfun.com/tutorials/what-is-a-circuit/all",
               "https://learn.sparkfun.com/tutorials/what-is-a-circuit/all.pdf", note="Start here: how electricity flows in a loop, and what a short circuit is."),
             B("sfe-breadboard", "How to Use a Breadboard", "SparkFun Electronics", "by-sa", "https://learn.sparkfun.com/tutorials/how-to-use-a-breadboard/all",
               "https://learn.sparkfun.com/tutorials/how-to-use-a-breadboard/all.pdf", note="How a breadboard's rows connect, then build your first LED circuit."),
             B("sfe-led", "Light-Emitting Diodes (LEDs)", "SparkFun Electronics", "by-sa", "https://learn.sparkfun.com/tutorials/light-emitting-diodes-leds/all",
               "https://learn.sparkfun.com/tutorials/light-emitting-diodes-leds/all.pdf", note="Which way an LED goes in, and how to pick its resistor so it doesn't burn out."),
             B("lec-exp", "Lessons in Electric Circuits, Volume VI: Experiments", "Tony R. Kuphaldt", "dsl", "https://www.ibiblio.org/kuphaldt/electricCircuits/Exper/",
               "https://www.ibiblio.org/kuphaldt/electricCircuits/Exper/EXP.pdf", note="Real projects with batteries, wires, breadboards and parts, LEDs included (chapter 5)."),
         ]),
    dict(id="plumbing", title="Plumbing", licensed=True,
         blurb="Pipes, fittings, valves and fixtures, from first-year apprentice books.",
         words="plumbing plumber plumbers piping pipefitting pipefitter", phrases="",
         books=[
             B("plumb-d", "Piping and Components (Plumbing Level 1, Block D)", "SkilledTradesBC, adapted by TRU Open Press", "by-nc-sa",
               "https://d-pipingcomponents-bcplumbingapprl1.pressbooks.tru.ca/", "https://barabus.tru.ca/media/plumbing1/BlockD/Block_D_Piping_and_Components.pdf", ca=True),
             B("plumb-a", "Safety Related Functions (Plumbing Level 1, Block A)", "SkilledTradesBC, adapted by TRU Open Press", "by-nc-sa",
               "https://a-safetyfunctions-bcplumbingapprl1.pressbooks.tru.ca/", ca=True),
             B("plumb-b", "Tools and Equipment (Plumbing Level 1, Block B)", "SkilledTradesBC, adapted by TRU Open Press", "by-nc-sa",
               "https://b-handmeasuringtools-bcplumbingapprl1.pressbooks.tru.ca/", ca=True),
             B("plumb-3f", "Hydronic Heating and Cooling Systems (Plumbing Level 3, Block F)", "Industry Training Authority BC, BCcampus", "by-nc-sa",
               *pb("opentextbc.ca", "plumbing3f"), ca=True),
         ]),
    dict(id="hvac", title="Heating and cooling (HVAC)", licensed=True,
         blurb="Thermostats, furnaces, fans and air conditioning, explained from the ground up.",
         words="hvac furnace furnaces ventilation refrigeration", phrases="air conditioning|heat pump|heat pumps|heating and cooling",
         books=[
             B("basichvac", "Basic HVAC", "Aaron Lee, BCcampus", "by", *pb("opentextbc.ca", "basichvac"), ca=True),
         ]),
    dict(id="welding", title="Welding", licensed=False,
         blurb="Welding processes, safety, and reading the drawings welders work from.",
         words="welding welder welders brazing", phrases="mig welding|tig welding|metal fabrication",
         books=[
             B("welding1", "Introduction to Welding", "Washington State Board for Community and Technical Colleges", "by", *pb("openwa.pressbooks.pub", "welding1")),
             B("blueprint-w", "Basic Blueprint Reading", "Ric Costin, Open Oregon Educational Resources", "by", *pb("openoregon.pressbooks.pub", "blueprint"),
               note="Also under Trades basics: welders read the same drawings."),
         ]),
    dict(id="carpentry", title="Carpentry and building maintenance", licensed=False,
         blurb="Tools, repairs and upkeep for buildings, and staying safe on ladders and sites.",
         words="carpentry carpenter carpenters woodworking framing handyman drywall", phrases="building maintenance|home repair|home repairs",
         books=[
             B("buildmaint", "Building Maintenance & Construction: Tools and Maintenance Tasks", "Clifford Rutherford, University of Hawaiʻi", "by",
               *pb("pressbooks.oer.hawaii.edu", "buildingmaint")),
             B("osha-ladders-c", "Stairways and Ladders", "OSHA, US Department of Labor", "pd", "https://www.osha.gov/publications/bytopic/stairways-and-ladders",
               "https://www.osha.gov/Publications/osha3124.pdf"),
         ]),
    dict(id="cooking", title="Cooking, baking and food safety", licensed=False,
         blurb="Kitchen basics from professional cook training: safe food handling, ingredients, baking and meat cutting.",
         words="cooking cook chef chefs culinary baking baker bakers pastry butcher butchery", phrases="food safety|meat cutting|kitchen skills|line cook",
         books=[
             B("foodsafety", "Food Safety, Sanitation, and Personal Hygiene", "BC Cook Articulation Committee, BCcampus", "by", *pb("opentextbc.ca", "foodsafety"), ca=True),
             B("kitchen", "Basic Kitchen and Food Service Management", "BC Cook Articulation Committee, BCcampus", "by",
               *pb("opentextbc.ca", "basickitchenandfoodservicemanagement"), ca=True),
             B("ingredients", "Understanding Ingredients for the Canadian Baker", "BC Cook Articulation Committee, BCcampus", "by", *pb("opentextbc.ca", "ingredients"), ca=True),
             B("meatcutting", "Meat Cutting and Processing for Food Service", "BC Cook Articulation Committee, BCcampus", "by", *pb("opentextbc.ca", "meatcutting"), ca=True),
         ]),
    dict(id="cna", title="Nursing assistant (CNA)", licensed=True,
         blurb="Caring for people: the skills nursing assistants learn before their state test.",
         words="cna caregiver caregiving", phrases="nursing assistant|nurse aide|nursing skills|home health aide|patient care",
         books=[
             B("nurseassist", "Nursing Assistant", "Chippewa Valley Technical College (Open RN)", "by", *pb("wtcs.pressbooks.pub", "nurseassist")),
             B("nursingskills", "Nursing Skills 2e", "Open RN, WisTech Open", "by", *pb("wtcs.pressbooks.pub", "nursingskills")),
         ]),
    dict(id="firstaid", title="First aid and disaster readiness", licensed=False,
         blurb="Helping when something goes wrong: disaster first aid, fire safety, light search and rescue, and getting ready.",
         words="cpr preparedness prepper", phrases="first aid|disaster preparedness|emergency preparedness|search and rescue|cert training",
         books=[
             B("cert", "CERT Basic Training: Participant Manual", "FEMA, US Department of Homeland Security", "pd",
               "https://www.ready.gov/cert", "https://www.ready.gov/sites/default/files/2019.CERT_.Basic_.PM_.FINAL_.508c.pdf",
               note="The free course community emergency teams take. A class with practice is the best way to learn it."),
             B("areyouready", "Are You Ready? An In-Depth Guide to Citizen Preparedness", "FEMA, US Department of Homeland Security", "pd",
               "https://www.ready.gov/collection/are-you-ready", "https://www.ready.gov/sites/default/files/2021-03/are-you-ready-guide.pdf"),
         ]),
    dict(id="business", title="Bookkeeping and small business", licensed=False,
         blurb="Keeping the books and starting something of your own.",
         words="bookkeeping bookkeeper accounting entrepreneurship", phrases="small business|start a business|starting a business",
         books=[
             B("osx-acct", "Principles of Accounting, Volume 1: Financial Accounting", "OpenStax, Rice University", "by-nc-sa",
               "https://openstax.org/details/books/principles-financial-accounting", note="Free PDF on the OpenStax page."),
             B("osx-entre", "Entrepreneurship", "OpenStax, Rice University", "by", "https://openstax.org/details/books/entrepreneurship",
               note="Free PDF on the OpenStax page."),
             B("osx-bus", "Introduction to Business", "OpenStax, Rice University", "by", "https://openstax.org/details/books/introduction-business",
               note="Free PDF on the OpenStax page."),
         ]),
    dict(id="computers", title="Computers and IT", licensed=False,
         blurb="Everyday computer skills for work, and a first step into programming.",
         words="computers spreadsheets coding programming", phrases="computer skills|computer basics|information technology|microsoft office|python programming",
         books=[
             B("osx-workplace", "Workplace Software and Skills", "OpenStax, Rice University", "by", "https://openstax.org/details/books/workplace-software-skills",
               note="Email, documents, spreadsheets and slides. Free PDF on the OpenStax page."),
             B("osx-python", "Introduction to Python Programming", "OpenStax, Rice University", "by", "https://openstax.org/details/books/introduction-python-programming",
               note="Free PDF on the OpenStax page."),
             B("gcf", "GCFGlobal Learn Free", "Goodwill Community Foundation", "read", "https://edu.gcfglobal.org/en/",
               note="Short free lessons on computer basics, email and the internet."),
         ]),
    dict(id="auto", title="Auto and diesel", licensed=False, starter=True,
         blurb="Free open books for car and truck repair are still rare. These are a start.",
         words="automotive mechanic mechanics diesel", phrases="auto repair|car repair|auto mechanic|small engine|small engines|engine repair",
         books=[
             B("wb-auto", "Automotive Systems", "Wikibooks contributors", "by-sa", "https://en.wikibooks.org/wiki/Automotive_Systems",
               note="A volunteer-written wiki book. Some chapters are short."),
             B("sc-diesel", "Diesel Drivetrain Systems (course)", "SkillsCommons (US Department of Labor-funded college course)", "by",
               "https://www.skillscommons.org/discover?query=diesel+drivetrain+systems"),
         ]),
    dict(id="growing", title="Gardening and farming", licensed=False,
         blurb="How plants grow, soil, and keeping a garden, from university teaching and extension books.",
         words="gardening gardener farming farmer farmers horticulture agriculture", phrases="soil science|growing vegetables|vegetable garden",
         books=[
             B("sciplants", "The Science of Plants", "University of Minnesota", "by-nc", "https://open.lib.umn.edu/horticulture/",
               "https://open.lib.umn.edu/horticulture/open/download?type=pdf"),
             B("vcegardener", "Virginia Cooperative Extension Gardener Handbook", "Virginia Cooperative Extension, Virginia Tech", "by-nc-sa",
               "https://doi.org/10.21061/vcegardener", "https://pressbooks.lib.vt.edu/emgtraining/open/download?type=pdf"),
         ]),
]

LEARN_NOTE = "For learning. This kind of work often needs a licence: check your local rules before doing it yourself."
CA_NOTE = "Canadian textbook: the skills carry over, but the codes and rules it names may differ where you live."

BOOKS = {b["id"]: b for s in SUBJECTS for b in s["books"]}

# ------------------------------------------------------------ server copies ----
_dir = None
_lock = threading.Lock()
_tried = {}
_meta = {}      # file url -> {"size": bytes, "at": time} for files on disk; {"bad": time} after a failure


def _fkey(url):
    return re.sub(r"[^a-z0-9]+", "-", url.lower())[-120:].strip("-")


def _fpath(url):
    return _dir / (_fkey(url) + ".pdf")


def setup(data_dir):
    global _dir
    _dir = Path(data_dir)
    _dir.mkdir(parents=True, exist_ok=True)


def file_info(book):
    """(path, size) when the server has a good copy of this book's file, else None."""
    if not _dir or not book.get("file"):
        return None
    p = _fpath(book["file"])
    try:
        n = p.stat().st_size
    except OSError:
        return None
    return (p, n) if n > 1000 else None


def _total():
    try:
        return sum(p.stat().st_size for p in _dir.glob("*.pdf"))
    except OSError:
        return 0


def _download(url, ua):
    req = urllib.request.Request(url, headers={"User-Agent": ua, "Accept": "application/pdf,*/*;q=0.5"})
    tmp = _fpath(url).with_suffix(".tmp")
    got = 0
    with urllib.request.urlopen(req, timeout=60) as r, open(tmp, "wb") as f:
        first = r.read(8)
        if not first.startswith(b"%PDF-"):
            raise ValueError("not a PDF")
        f.write(first)
        got = len(first)
        while True:
            chunk = r.read(1 << 16)
            if not chunk:
                break
            got += len(chunk)
            if got > MAX_FILE:
                raise ValueError("too big")
            f.write(chunk)
    tmp.replace(_fpath(url))
    return got


def fetch_missing(ua):
    """Downloads each allowed book file once. A failed one is tried again a day later. Safe to call often."""
    if _dir is None:
        return
    with _lock:
        seen = set()
        for b in BOOKS.values():
            url = b.get("file")
            if not url or url in seen:
                continue
            seen.add(url)
            if file_info(b) or time.time() - _tried.get(url, 0) < 86400:
                continue
            _tried[url] = time.time()
            try:
                if shutil.disk_usage(_dir).free < MIN_FREE or _total() > MAX_TOTAL:
                    return
                _download(url, ua)
            except Exception:
                try:
                    _fpath(url).with_suffix(".tmp").unlink()
                except OSError:
                    pass
            time.sleep(3)    # gentle: one file at a time


def start(data_dir, ua):
    setup(data_dir)

    def loop():
        while True:
            fetch_missing(ua)
            time.sleep(6 * 3600)
    threading.Thread(target=loop, daemon=True).start()


def file_for(book_id):
    """(path, download name) for /skills/file/<id>.pdf, or None."""
    b = BOOKS.get(book_id)
    info = file_info(b) if b else None
    if not info:
        return None
    name = re.sub(r"[^A-Za-z0-9]+", "-", b["title"]).strip("-")[:80] + ".pdf"
    return info[0], name


def _mb(n):
    return f"{n / 1_000_000:.0f} MB" if n >= 1_500_000 else f"{max(n, 100_000) / 1_000_000:.1f} MB"


# ---------------------------------------------------------------- the page ----

def book_html(b):
    name, plain, lic_url = LICENCES[b["lic"]]
    lic = f'<a href="{e(lic_url)}" rel="noopener noreferrer">{e(name)}</a>' if lic_url else e(name)
    info = file_info(b)
    save = ""
    if info:
        save = (f'<button type="button" class="sk-save" data-id="{e(b["id"])}" data-title="{e(b["title"])}" data-by="{e(b["by"])}" '
                f'data-size="{info[1]}" hidden>Save for offline ({_mb(info[1])})</button>'
                f'<a class="sk-pdf" href="/skills/file/{e(b["id"])}.pdf">PDF, {_mb(info[1])}</a>')
    tags = f'<span class="sk-ca" title="{e(CA_NOTE)}">Canadian textbook</span>' if b["ca"] else ""
    note = f'<span class="sk-note">{e(b["note"])}</span>' if b["note"] else ""
    return (f'<li class="sk-book"><a class="sk-title" href="{e(b["url"])}" rel="noopener noreferrer">{e(b["title"])}</a>'
            f'<span class="sk-by muted">{e(b["by"])}</span>{note}'
            f'<span class="sk-meta"><span class="sk-lic" title="{e(plain)}">{lic}</span>{tags}</span>'
            f'<span class="sk-acts"><a class="sk-read" href="{e(b["url"])}" rel="noopener noreferrer">Read online</a>{save}</span>'
            f'<span class="sk-msg muted small" aria-live="polite"></span></li>')


def skills_html():
    nav = "".join(f'<li><a href="#{s["id"]}">{e(s["title"])}</a></li>' for s in SUBJECTS)
    cards = []
    for s in SUBJECTS:
        extra = ""
        if s.get("licensed"):
            extra += f'<p class="sk-warn">{e(LEARN_NOTE)}</p>'
        if s.get("starter"):
            extra += '<p class="muted small">A starter list. We add better books as they turn up.</p>'
        cards.append(f'<article class="sk-card" id="{s["id"]}"><h3>{e(s["title"])}</h3><p class="sk-blurb">{e(s["blurb"])}</p>{extra}'
                     f'<ul class="sk-books">{"".join(book_html(b) for b in s["books"])}</ul></article>')
    return f"""<div class="skills">
<header class="sk-head"><h2>Skills &amp; Trades</h2>
<p>Free textbooks and training manuals for hands-on work, written by colleges, trade boards and government agencies. Read them online, or save a copy to this device for when you have no connection.</p>
<p class="muted small">Every book is free to read, and its licence is shown with it: openly licensed ones can also be saved for offline. Wysp didn't write or change any of them. Saved books stay in this browser and show in the <a href="/offline">offline corner</a>; Wysp keeps no record of who saved what.</p>
<nav class="sk-nav" aria-label="Subjects"><ul>{nav}</ul></nav></header>
<div class="sk-grid">{"".join(cards)}</div>
<p class="muted small sk-foot">Know a free, openly licensed trade book we should add? Write to <a href="mailto:hello@askwysp.org">hello@askwysp.org</a>.</p>
</div>
<script src="/static/skills.js?v={e(VERSION)}" defer></script>"""


# ------------------------------------------------------------- search card ----
_CUE = re.compile(r"(?i)\b(learn(?:ing)?|textbooks?|books?|manuals?|training|courses?|basics|for beginners|"
                  r"how to become|become an?|school|apprentice(?:ship)?|careers?)\b")
_ANY = re.compile(r"(?i)\b(skills? (?:and|&) trades?|trade school books?|trades? (?:books?|textbooks?|training)|vocational (?:books?|training)|"
                  r"free (?:trade|vocational) (?:books?|training|textbooks?))\b")


def search_kind(q):
    """The subject a search is about, when it asks to learn a skill or trade. None for plain topic searches."""
    s = (q or "").lower().strip()
    if not s or len(s) > 80:
        return None
    if _ANY.search(s):
        return "all"
    if not _CUE.search(s):
        return None
    flat = " " + " ".join(re.findall(r"[a-z]+", s)) + " "
    words = set(flat.split())
    for subj in SUBJECTS:
        if any(p and f" {p} " in flat for p in subj["phrases"].split("|")):
            return subj["id"]
    for subj in SUBJECTS:
        if words & set(subj["words"].split()):
            return subj["id"]
    return None


def search_card(q):
    k = search_kind(q)
    if not k:
        return ""
    if k == "all":
        names = ", ".join(s["title"].lower() for s in SUBJECTS[:6])
        return ('<aside class="answer skills"><p class="a-q">Skills &amp; Trades</p>'
                f'<p>Free textbooks and training manuals: {e(names)} and more. Read online or save them for offline.</p>'
                '<p><a class="btn-lite" href="/skills">Open Skills &amp; Trades</a></p></aside>')
    s = next(x for x in SUBJECTS if x["id"] == k)
    first = "".join(f'<li><a href="{e(b["url"])}" rel="noopener noreferrer">{e(b["title"])}</a> <span class="muted small">{e(b["by"])}</span></li>'
                    for b in s["books"][:3])
    return (f'<aside class="answer skills"><p class="a-q">Free books: {e(s["title"])}</p>'
            f'<p>{e(s["blurb"])}</p><ul class="sk-mini">{first}</ul>'
            f'<p><a class="btn-lite" href="/skills#{e(k)}">All {e(s["title"].lower())} books</a> '
            f'<a class="btn-lite" href="/skills">Skills &amp; Trades</a></p></aside>')


def check():
    """Problems in the lists above (for tests)."""
    bad = []
    ids = set()
    for s in SUBJECTS:
        for b in s["books"]:
            if b["id"] in ids:
                bad.append(f"duplicate id {b['id']}")
            ids.add(b["id"])
            if b["lic"] not in LICENCES:
                bad.append(f"{b['id']}: unknown licence")
            if b["file"] and b["lic"] not in COPY_OK:
                bad.append(f"{b['id']}: file offered for a licence that doesn't allow copies")
            if not b["url"].startswith("https://"):
                bad.append(f"{b['id']}: url not https")
    return bad
