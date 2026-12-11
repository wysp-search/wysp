# Third-party material

Wysp's own code is licensed under the AGPL-3.0 (see [LICENSE](LICENSE)). This file lists material from others that is included in, or downloaded by, this repository, and the terms that come with it.

## Included in this repository

- **WordNet 3.1**, Princeton University. The synonym list in `wordforms.py` was built from WordNet by `tools/build_syn.py` and `tools/gen_module.py` (reading the `wordnet-db` npm package). WordNet's licence asks that its notice appear on every copy; it is kept in full at the top of `wordforms.py` and in `tools/gen_module.py`.
- **Public domain poems** in `offline.py` and the public domain book lists in `today.py` and `offline.py` (Project Gutenberg, the Internet Archive and Wikisource). Books downloaded from Project Gutenberg are trimmed to the story text, without Project Gutenberg's header, licence or trademark, as its terms allow for public domain works.
- **Starter facts** in `facts.json` are short sentences written for Wysp, each with a link to the page it comes from (mostly NASA, NOAA, USGS, the Smithsonian and similar public sources).
- **Skills & Trades books** listed in `skills.py` are not included; the server downloads each publisher's own PDF unchanged, and only for books whose licence allows sharing (public domain, Creative Commons, Design Science License). Each book's licence is shown next to it.

## Downloaded by `deploy/setup.sh`

- **Atkinson Hyperlegible** (Braille Institute) and **Fraunces** (Undercase Type), both under the SIL Open Font License 1.1, from the Fontsource packages on jsDelivr.
- **DB-IP IP to City Lite**, © DB-IP.com, CC BY 4.0, used on the server only to guess a visitor's town for weather. Credited on the privacy page.
- **US Census Bureau ZCTA gazetteer** (public domain), for turning ZIP codes into map points.

## Results from outside sources

Search results, pictures, media and answers shown by Wysp stay under their owners' terms. Each one names its source and links to it. Some sources ask for specific credit, which Wysp shows on the page: Marginalia Search (results under CC BY-NC-SA 4.0), Pixabay, Pexels, OpenStreetMap contributors (ODbL), Wikipedia and its sister projects (CC BY-SA), and the museum and library APIs listed in the README.
