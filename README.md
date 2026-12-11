# Wysp

**Quiet search for curious minds.** Wysp is a web search engine with no ads, no tracking, no accounts and no AI answers. It runs live at [askwysp.org](https://askwysp.org).

> Knowledge should be freely accessible and unbiased for those who seek it.

Wysp gives you a plain list of links from sources it names, plus quick answers worked out by ordinary code: a calculator, unit and currency converters, a dictionary, the weather, a periodic table, and quotes taken word for word from encyclopedia articles. Nothing is reworded or made up, searches are never stored against a person, and nothing anyone types is used to train AI.

Schools get their own addresses (`k5.`, `ms.`, `hs.` and `strict.`) with SafeSearch locked on and grade-appropriate sources. Everyone else gets the open web.

## What's in it

- **All, Images, Videos, Audio, News, Books and Scholar tabs.** Results are blended from many sources (see [Sources](#sources)) and every result says where it came from.
- **The Wysp index.** WyspBot, our own polite crawler, builds a full-text index of trusted learning sites: science agencies, museums, libraries, health sites and open textbooks. See [docs/CRAWLER.md](docs/CRAWLER.md).
- **Answer boxes.** Direct questions get a short quote from a named source, with a link to read the rest. Facts such as heights and dates are shown only when a second source agrees.
- **Tools.** Calculator, unit and currency converters, dictionary, translate (Wiktionary only), word counter, random picker, world clock, periodic table and weather.
- **Study help** (`/students`): lessons sorted by topic from free, ad-free sites, and practice problems made and checked by math rules.
- **Skills & Trades** (`/skills`): free, openly licensed trade textbooks that can be saved for offline reading.
- **Today on Wysp** (`/today`): four public domain picks a day, the same for everyone.
- **Offline corner** (`/offline`): a small bookshelf of public domain books and a game that keep working with no connection.
- **School controls:** grade bands, block lists, a strict address for Chromebook policies, and "report a wrongly blocked page".
- **No click tracking.** Ranking never learns from what people click. It uses link authority from the crawl, Wikipedia's own redirects and senses, hand-checked word lists, and a library of search tests.

## Running it

Wysp is a single Python program with no third-party packages. It needs Python 3.12 or newer (Ubuntu 24.04 has it).

```sh
git clone <this repo> wysp && cd wysp
ADMIN_PASSWORD=choose-one python3 server.py
```

Then open <http://127.0.0.1:8080>. The admin page is at `/admin`. Out of the box Wysp uses only free sources that need no key; you can switch sources on and off and paste API keys on the admin page.

Settings, keys, reports and the crawl index are written next to the code (`config.json`, `keys.json`, `reports.jsonl` and `data/`). None of them belong in git.

To build the Wysp index by hand:

```sh
python3 learnindex.py crawl      # visit the sites in crawl_seeds.txt
python3 learnindex.py stats      # pages per site
python3 learnindex.py search "volcanoes"
```

### Running it on a server

`deploy/setup.sh` sets up a fresh Ubuntu 24.04 server: it installs Caddy for HTTPS, creates a `wysp` system user, installs the systemd service and the nightly crawl timer, downloads the fonts and free lookup tables, and prints an admin password.

```sh
sudo DOMAIN=search.example.org bash deploy/setup.sh
```

A 1 GB server is enough to start. `deploy/searxng.sh` optionally adds a private SearXNG instance as a free backup source (only engines with public APIs or open data).

### Settings

These are read from the environment (on a server, from `/etc/wysp.env`):

| Variable | What it does |
|---|---|
| `ADMIN_PASSWORD` | Password for `/admin`. Required for the admin page. |
| `HOST`, `PORT` | Where to listen. Defaults: `127.0.0.1`, `8080`. |
| `DOMAIN` | Used by `deploy/setup.sh` for HTTPS and the grade-band addresses. |
| `STRICT_HOSTS` | Hostnames that always use strict SafeSearch, e.g. `strict.example.org`. |
| `BAND_HOSTS` | Hostname to grade band, e.g. `k5.example.org=k5,ms.example.org=6-8`. |
| `SITE_NAME`, `TAGLINE` | The name and tagline shown on pages. |
| `EMAIL_DOMAIN` | Domain used for contact addresses shown on pages. |
| `CONTACT_URL`, `CONTACT_EMAIL` | Sent to sources that ask callers to identify themselves (Wikimedia, Crossref, Unpaywall). |
| `BOT_UA` | WyspBot's user agent. Please change it if you run your own crawl. |

Every outside service's address can also be overridden (`WIKIPEDIA_URL`, `BRAVE_URL` and so on), which is handy for testing.

**If you run your own copy,** please change `SITE_NAME`, the contact settings and `BOT_UA` so that sources and site owners can reach you, not us, and replace `hello@askwysp.org` in the page footers of `today.py`, `students.py` and `skills.py`.

## Sources

Free, no key needed: Wikipedia, Wikidata, Wiktionary, Wikisource and Wikiquote; the Library of Congress; the Internet Archive; Project Gutenberg and Open Library; the Met, the Art Institute of Chicago and the Cleveland Museum of Art; Openverse; NASA; the National Weather Service and Open-Meteo; OpenStreetMap (Nominatim, Photon, Overpass); MedlinePlus and PubMed; arXiv, OpenAlex, Crossref, Unpaywall, ERIC and DOAJ; Stack Exchange; GDELT and newsroom RSS feeds; Marginalia and Wiby; Common Crawl.

With a free key: Smithsonian and USDA FoodData Central (api.data.gov), DPLA, Europeana, the National Archives, Trove, DigitalNZ, Harvard Art Museums, the Biodiversity Heritage Library, Pixabay, Pexels, YouTube (Videos tab only), Podcast Index, BALLDONTLIE and football-data.org.

Paid web indexes (optional): Mojeek and Brave Search. Wysp spends their searches carefully and has monthly caps on the admin page.

Each source's terms were read before it was added. Results always link to the original and name the source, and licences such as Marginalia's CC BY-NC-SA are credited on the page. Wysp never scrapes Google or any other search engine.

## Tests

Unit tests need no network and take a few seconds:

```sh
python3 -m unittest discover -s tests -t .
```

Search quality is checked separately by a library of real searches with expected results (`searchtests.py`, over 400 of them). Run them from the admin page ("Search tests"); the server also runs them each night against the free sources and reports what broke or got fixed. Searches reported as bad from the admin page become permanent tests. `tools/test_today.py` checks the Today page's public domain rules.

## Project layout

The web server is `server.py`; its docstring lists the modules it is split into. In short:

| Path | What it is |
|---|---|
| `server.py` | The request handler and `main()`. |
| `core.py`, `guard.py` | Settings, block lists, API keys and usage caps; bot checks and search limits. |
| `ranking.py`, `websources.py`, `blend.py` | Scoring, the web sources, and blending results from every source. |
| `pagekit.py`, `sitepages.py`, `results.py`, `admin.py` | The page frame, information pages, results pages for every tab, and the admin page. |
| `toolcards.py`, `answerbox.py`, `answers.py`, `quick.py`, `howto.py`, `intents.py` | Tool cards, the quoted answer box, quick answers, how-to steps and search intents (health, scores, comparisons, "go to"). |
| `opensources.py`, `media.py`, `places.py`, `discover.py` | Outside sources for web, images/video/audio, places and the homepage feeds. |
| `learnindex.py` | WyspBot and the Wysp index (SQLite FTS5). |
| `wordforms.py` | Hand-written irregular word forms and careful WordNet synonyms. |
| `students.py`, `skills.py`, `today.py`, `offline.py`, `translate.py`, `elements.py` | Study help, Skills & Trades, Today on Wysp, the offline shelf, Translate and the periodic table. |
| `jobs.py`, `counts.py`, `speed.py`, `linkcheck.py` | Background jobs, private daily visitor totals, source speed, and the dead link check. |
| `static/` | CSS, small scripts (no frameworks) and images. |
| `blocklists/`, `school_index.json` | Starter block lists and hand-picked learning sites for schools. |
| `crawl_seeds.txt` | The sites WyspBot starts from, with a page limit for each. |
| `tests/` | Unit tests. |
| `deploy/` | Server setup scripts. |
| `tools/` | Scripts that build the synonym list from WordNet, and small checks. |

## Contributing

Issues and pull requests are welcome. A few rules keep Wysp what it is:

- No AI-generated answers, summaries or rankings, and nothing that sends searches to an AI service.
- No click tracking or per-person logs. Counts are daily totals only.
- No ads, affiliate links, buying or booking features.
- Every result names its source, and a source's terms are read before it is added.
- With SafeSearch off, Wysp doesn't narrow or curate the web. Filtering happens only with SafeSearch on and on school addresses.

## Licence

Wysp is free software under the [GNU Affero General Public License v3.0](LICENSE). If you run a modified copy as a public service, the AGPL asks you to share your changes with its users.

The name "Wysp", the Wysp logos and the hand-drawn holiday art in `static/` are not covered by the licence; please use your own name and logo for your own copy. Third-party data and licences included here are listed in [NOTICE.md](NOTICE.md).

Questions: hello@askwysp.org
