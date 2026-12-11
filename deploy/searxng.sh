#!/usr/bin/env bash
# Adds a private SearXNG to this server as a free backup source for Wysp.
# Run as root from the unpacked folder:   bash deploy/searxng.sh
# SearXNG listens only inside the server (127.0.0.1:8888). Students never reach it,
# and it keeps no logs. Safe to run again.
set -euo pipefail

echo "== Installing Docker"
apt-get install -y -q docker.io openssl >/dev/null
systemctl enable --now docker >/dev/null

mkdir -p /opt/searxng
if [ ! -f /opt/searxng/settings.yml ]; then
  SECRET="$(openssl rand -hex 32)"
  # Only engines with public APIs or open data, so we don't scrape other search
  # engines (that breaks their terms, the same reason we never scrape Google).
  cat > /opt/searxng/settings.yml <<YAML
use_default_settings:
  engines:
    keep_only:
      - wikipedia
      - wikidata
      - wikibooks
      - wikiversity
      - wikivoyage
      - wikisource
      - wikiquote
      - wiktionary
      - openlibrary
      - arxiv
      - pubmed
      - crossref
      - semantic scholar
      - mwmbl
general:
  instance_name: "Wysp backup"
server:
  secret_key: "$SECRET"
  limiter: false
  public_instance: false
  image_proxy: false
search:
  safe_search: 2
  formats:
    - html
    - json
outgoing:
  request_timeout: 2.0
YAML
fi

echo "== Starting SearXNG (no logs, private to this server)"
docker rm -f searxng >/dev/null 2>&1 || true
docker run -d --name searxng --restart unless-stopped --log-driver none --memory 400m \
  -p 127.0.0.1:8888:8080 -v /opt/searxng:/etc/searxng \
  docker.io/searxng/searxng:latest >/dev/null

grep -q '^SEARXNG_URL=' /etc/wysp.env || echo 'SEARXNG_URL=http://127.0.0.1:8888' >> /etc/wysp.env
python3 - <<'PY'
import json, pathlib
p = pathlib.Path("/opt/wysp/config.json")
cfg = json.loads(p.read_text()) if p.exists() else {}
src = cfg.setdefault("sources", ["school_index", "learn", "wikipedia", "loc"])
if "searxng" not in src:
    src.append("searxng")
p.write_text(json.dumps(cfg, indent=2))
PY
chown wysp:wysp /opt/wysp/config.json
systemctl restart wysp

for i in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:8888/search?q=moon&format=json" >/dev/null 2>&1; then
    echo "== Done. SearXNG is answering, and Wysp now blends it in."
    exit 0
  fi
  sleep 2
done
echo "!! SearXNG didn't answer yet. Wait a minute and run:  docker ps  and send me what it shows."
exit 1
