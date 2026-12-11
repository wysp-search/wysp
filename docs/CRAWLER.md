# Building Wysp's own index

Big search engines started small. Google began with about 26 million pages in 1998, and Mojeek began in a bedroom in 2004 and now holds billions of pages. Wysp starts the same way: crawl the sites that matter most for learning, do it well, and grow.

## How it works today

**WyspBot** is our crawler. It's in `learnindex.py`, uses no outside software, and runs on the same small server as the search site.

- **What it crawls:** the sites in `crawl_seeds.txt`, which lists about 35 trusted learning sites. These include NASA, NOAA, USGS, the National Park Service, the Library of Congress, the Smithsonian, KidsHealth, MedlinePlus, Purdue OWL, Math is Fun, OpenStax and LibreTexts. Each site has a page limit, and the file can be edited at any time.
- **How it finds pages:** it reads each site's sitemap, then follows links, but only below the starting folder.
- **Manners:**
  - It obeys `robots.txt`, including `Crawl-delay`, and the `noindex` and `nofollow` tags.
  - It fetches one page every 2 seconds per site, and slows down when a site says it's busy.
  - It names itself (`WyspBot/1.0 (+https://askwysp.org/bot)`) and has a public page at `/bot`.
- **What it keeps:** the title, the description and the first 4,000 characters of text, in a SQLite full-text index (FTS5) at `/opt/wysp/data/learn.db`. Search results link back to the original page.
- **When it runs:** every night from about 2 AM Eastern, for 5 hours by default (admin "Hours WyspBot crawls each night", 1 to 6), using a systemd timer. Up to 4 sites are visited at the same time, but each site still gets at most one request every 2 seconds. Pages are refreshed every 30 days. Each night continues where the last one stopped.
- **Nightly Common Crawl step:** the last quarter of each night reads pages of the same seed sites from Common Crawl's public archive (`learnindex.py ccnight`), up to 4,000 pages a night (admin "Pages to read from Common Crawl each night"; 0 turns it off). It works through the seed sites in turn and remembers where it stopped in `data/cc_state.json`. robots.txt is still checked first.
- **How it ranks:** the Wysp index is blended with the other sources at weight 2.0. That puts it below trusted picks (3.0) and above Wikipedia (1.6) and the web indexes (1.0). Within the index, a match in the title counts most, then the description, then the body text.

**Expected size on the current server:** 3 hours a night at 1 page every 2 seconds per site, across about 35 sites, adds up to about 20,000 pages a night at first. The first full pass over the seed list (about 80,000 pages) takes about a week. That works out to about 4 KB per page, or 300 to 400 MB on disk. Searches stay well under 50 ms, and the 1 GB server handles it.

**Useful commands** (in the server console):

```
journalctl -u wysp-crawl -f                                      # watch WyspBot work
sudo -u wysp python3 /opt/wysp/learnindex.py stats               # pages per site
sudo -u wysp python3 /opt/wysp/learnindex.py search "volcanoes"  # try the index alone
```

## Phase 2: learn from Common Crawl (weeks 2 to 8)

[Common Crawl](https://commoncrawl.org) is a free, public archive of billions of web pages, recrawled every month or two. Instead of visiting a site ourselves, we can read that site's pages from the archive.

```
sudo -u wysp python3 /opt/wysp/learnindex.py commoncrawl nasa.gov --limit 5000
```

This asks Common Crawl's index which pages it has for the domain, downloads only those records, and adds them to the Wysp index. It still checks the site's `robots.txt` first.

Good next domains:

- Science and health: `si.edu`, `noaa.gov`, `usgs.gov`, `nih.gov`
- History: `loc.gov`, `archives.gov`
- Universities: `.edu` sites, such as the education pages of large state universities
- Open textbooks: `openstax.org`, `libretexts.org`

The aim is 1 to 2 million pages. At that size the database is about 6 to 8 GB, which needs about $5 a month of extra disk (a DigitalOcean volume) and a 2 GB server ($12 a month). SQLite still works well at that size.

## Phase 3: a real search engine core (at about 2 million pages and up)

Once the index outgrows SQLite, move it to a dedicated open-source search engine:

| Option | Why | Server |
|---|---|---|
| **Tantivy** (Rust library, used by Quickwit and others) | Very fast and memory-light. Handles 50 to 100 million pages per server. | 4 to 8 GB RAM, about 200 GB SSD |
| **Meilisearch** | Easiest to run, good typo handling. Best under about 10 million documents. | 4 to 8 GB RAM |
| **OpenSearch** | Scales across many machines; heavier to run. | 3 or more servers |

Our recommendation is Tantivy for the main web index, with Meilisearch an option for the curated school picks.

Ranking improves in steps:

1. **Link analysis.** Count the links between pages, as PageRank does. A page that many trusted pages link to ranks higher.
2. **Quality signals.** Boost pages with a real author or organization, a reading level that suits the grade band, and few ads or trackers.
3. **Feedback without tracking.** Use the counts of "wrongly blocked" reports and anonymous totals, never anything about a person.

## Phase 4: grow beyond learning sites

Mojeek and Brave each run their own crawler over billions of pages. Wysp doesn't need to match them in order to be useful:

- **Our index** covers learning and reference topics, where we can be the best.
- **Mojeek and Brave** cover the rest of the web through their APIs.
- **Reduce paid calls over time.** As our index improves, we send fewer searches to the paid APIs, which lowers cost.

## Rules we keep

- Only crawl what `robots.txt` allows. Honor removal requests within a week (for askwysp.org, email hello@askwysp.org).
- Read each site's terms before adding it to the seed list. Skip sites that forbid indexing, even if `robots.txt` allows it.
- Store only what a search result needs, and always link to the source.
- Never crawl anything behind a login, and never store personal data from pages.

## How WyspBot learns

- **Follow trusted links.** Sites that at least 3 trusted sites (the seed list, plus the sources cited in Wikipedia articles people were shown) link to are added to `data/found_sites.json`, 20 a night, up to 400 sites and 300 pages each. Only non-commercial addresses (.gov, .edu, .org, .museum, .int and similar) are picked automatically, because nobody reads their terms first; add commercial sites to `crawl_seeds.txt` by hand after checking their terms. Found sites never vouch for other sites. Admin has a switch and a "Never crawl" list.
- **Smart refresh.** Each page has its own revisit time in the `page_meta` table: news and blog listings 1 day, dated or news articles 3 days, everything else 30 days. Changed since last time: twice as soon. Unchanged: twice as long (1 to 90 days). Only a fingerprint of the text is kept. Due pages are visited first each night, even for sites at their page limit.
- **Fill weak spots.** Failed or skipped search tests, "Report a bad result" reports and admin saved tests become gaps (`data/gaps.json`). For up to 25 gaps a night, WyspBot reads the top Wikipedia articles and queues the outside pages they cite (Wikipedia's editors chose them, never Brave or Mojeek). A saved test naming a site adds that site to the found list. Each gap is revisited at most monthly. Console: `sudo -u wysp python3 /opt/wysp/learnindex.py gaps`
- **Seeds for weak kinds of searches:** home and garden how-to (Energy Saver, Clemson HGIC, Oregon State and Michigan State extension, FSIS), product help (CPSC recalls, Energy Star, fueleconomy.gov, NHTSA, FCC consumer guides, Mozilla support, Ubuntu help, ArchWiki) and local outdoors info (Forest Service, BLM).
