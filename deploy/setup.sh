#!/usr/bin/env bash
# Sets up Wysp on a fresh Ubuntu 24.04 server. Run it as root, from inside the
# copied school-search folder:   sudo bash deploy/setup.sh
# Safe to run again after an update: it keeps your password, settings and reports.
set -euo pipefail

DOMAIN="${DOMAIN:-askwysp.org}"
APP=/opt/wysp
SRC="$(cd "$(dirname "$0")/.." && pwd)"

echo "== Installing Python, Caddy (web server with free HTTPS) and a firewall"
apt-get update -q
apt-get install -y -q python3 caddy ufw openssl

echo "== Copying Wysp to $APP"
id wysp >/dev/null 2>&1 || useradd --system --home "$APP" --shell /usr/sbin/nologin wysp
mkdir -p "$APP"
cp -r "$SRC"/*.py "$SRC/school_index.json" "$SRC/facts.json" "$SRC/words.json" "$SRC/static" "$SRC/blocklists" "$APP/"
# Files you may have edited on the server are copied only the first time.
[ -f "$APP/crawl_seeds.txt" ] || cp "$SRC/crawl_seeds.txt" "$APP/"
# New sites added to the packaged list are appended to the server's own list (sites already there, or removed by hand
# and listed in data/seeds_removed.txt, are left alone). Edits to the server's list are kept.
# Deploy/seeds_replace.txt lists seed addresses that moved or died ("old new", or "old -" to drop);
# the server's matching line is commented out, and the new address comes in below like any new site.
python3 - "$SRC/crawl_seeds.txt" "$APP/crawl_seeds.txt" "$APP/data/seeds_removed.txt" "$SRC/deploy/seeds_replace.txt" <<'PYSEEDS' || true
import sys
from pathlib import Path
src, dst, removed, repl = (Path(a) for a in sys.argv[1:5])
if repl.exists():
    old = {l.split()[0] for l in repl.read_text().splitlines() if l.strip() and not l.lstrip().startswith("#")}
    lines = dst.read_text().splitlines()
    out = [("# replaced by an update: " + l) if l.strip() and not l.lstrip().startswith("#") and l.split()[0] in old else l for l in lines]
    if out != lines:
        dst.write_text("\n".join(out) + "\n")
        print(f"WyspBot: {sum(1 for a, b in zip(lines, out) if a != b)} moved or dead seed sites replaced")
have = {l.split()[0] for l in dst.read_text().splitlines() if l.strip() and not l.lstrip().startswith("#")}
gone = {l.strip() for l in removed.read_text().splitlines()} if removed.exists() else set()
new = [l for l in src.read_text().splitlines() if l.strip() and not l.lstrip().startswith("#") and l.split()[0] not in have | gone]
if new:
    with dst.open("a") as f:
        f.write("\n# Added by an update\n" + "\n".join(new) + "\n")
    print(f"WyspBot: {len(new)} new sites added to crawl_seeds.txt")
PYSEEDS
[ -f "$APP/art.json" ] || cp "$SRC/art.json" "$APP/"
mkdir -p "$APP/data" "$APP/static/art"
if [ ! -f "$APP/config.json" ]; then
  # Free sources to start: trusted picks, the Wysp index, Wikipedia and the Library of Congress.
  echo '{"sources": ["school_index", "learn", "wikipedia", "loc"]}' > "$APP/config.json"
fi
# Turn on the Wysp index for servers set up before it existed.
python3 - "$APP/config.json" <<'PY'
import json, sys
p = sys.argv[1]
cfg = json.load(open(p))
if "learn" not in cfg.setdefault("sources", []):
    cfg["sources"].insert(1, "learn")
json.dump(cfg, open(p, "w"), indent=2)
PY
# Fonts: the server downloads them once from the free Fontsource CDN and serves them
# itself, so visitors' browsers never contact a font company. Skipped if already there.
mkdir -p "$APP/static/fonts"
FS=https://cdn.jsdelivr.net/npm
for pair in \
  "AtkinsonHyperlegible-Regular.woff2 @fontsource/atkinson-hyperlegible@5/files/atkinson-hyperlegible-latin-400-normal.woff2" \
  "AtkinsonHyperlegible-Bold.woff2 @fontsource/atkinson-hyperlegible@5/files/atkinson-hyperlegible-latin-700-normal.woff2" \
  "Fraunces-SemiBold.woff2 @fontsource/fraunces@5/files/fraunces-latin-600-normal.woff2" \
  "Fraunces-Italic.woff2 @fontsource/fraunces@5/files/fraunces-latin-400-italic.woff2"; do
  set -- $pair
  [ -s "$APP/static/fonts/$1" ] || curl -fsSL "$FS/$2" -o "$APP/static/fonts/$1" || echo "   (couldn't download $1; the page will use a system font)"
done
# US ZIP codes -> map points (Census Bureau gazetteer, public domain, about 1 MB).
# Lets "pizza near me" work from a ZIP code without asking an outside service.
if [ ! -s "$APP/data/zcta.zip" ]; then
  for y in 2024 2023 2022 2020; do
    curl -fsSL "https://www2.census.gov/geo/docs/maps-data/data/gazetteer/${y}_Gazetteer/${y}_Gaz_zcta_national.zip" \
      -o "$APP/data/zcta.zip" && break
  done || true
  [ -s "$APP/data/zcta.zip" ] && echo "   ZIP code table downloaded" || { rm -f "$APP/data/zcta.zip"; echo "   (couldn't download the ZIP code table; ZIP codes will be looked up on OpenStreetMap)"; }
fi
# Rough town from a visitor's connection (for weather and "near me" without Settings):
# DB-IP's free IP-to-City Lite database, CC BY 4.0, no sign-up. Lookups happen on this
# server only. Downloaded again when it is over a month old; a failed download is skipped.
cat > /usr/local/sbin/wysp-geoip <<'GEO'
#!/usr/bin/env bash
F=/opt/wysp/data/dbip-city-lite.mmdb
if [ -f "$F" ] && [ -z "$(find "$F" -mtime +32)" ]; then exit 0; fi
for m in "$(date +%Y-%m)" "$(date -d '-1 month' +%Y-%m)"; do
  if curl -fsSL --max-time 600 "https://download.db-ip.com/free/dbip-city-lite-$m.mmdb.gz" -o /tmp/dbip.mmdb.gz; then
    gunzip -c /tmp/dbip.mmdb.gz > "$F.tmp" && mv "$F.tmp" "$F" && chown wysp:wysp "$F"
    rm -f /tmp/dbip.mmdb.gz
    systemctl restart wysp 2>/dev/null || true
    exit 0
  fi
done
echo "Couldn't download the free town database this time. Wysp works without it."
GEO
chmod +x /usr/local/sbin/wysp-geoip
ln -sf /usr/local/sbin/wysp-geoip /etc/cron.weekly/wysp-geoip
echo "== Getting the free town database (DB-IP Lite), about 130 MB the first time"
/usr/local/sbin/wysp-geoip || true
chown -R wysp:wysp "$APP"

# A swap file gives the small server room for the crawler and SearXNG.
if ! swapon --show | grep -q .; then
  echo "== Adding 2 GB of swap space"
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

if [ ! -f /etc/wysp.env ]; then
  PW="$(openssl rand -base64 18)"
  cat > /etc/wysp.env <<EOF
ADMIN_PASSWORD=$PW
SITE_NAME=Wysp
STRICT_HOSTS=strict.$DOMAIN
BAND_HOSTS=k5.$DOMAIN=k5,ms.$DOMAIN=6-8,hs.$DOMAIN=9-12
CONTACT_URL=https://$DOMAIN/privacy
HOST=127.0.0.1
PORT=8080
# API keys for Mojeek and Brave can be pasted on the admin page instead.
EOF
  chmod 600 /etc/wysp.env
  echo
  echo "   Your admin password is:  $PW"
  echo "   Write it down. It is also saved in /etc/wysp.env"
  echo
fi

echo "== Starting Wysp as a service that restarts by itself"
cat > /etc/systemd/system/wysp.service <<EOF
[Unit]
Description=Wysp search
After=network-online.target

[Service]
User=wysp
WorkingDirectory=$APP
EnvironmentFile=/etc/wysp.env
# Fewer separate memory areas for Wysp's many threads, so freed memory is used again on the small server.
Environment=MALLOC_ARENA_MAX=2
ExecStart=/usr/bin/python3 $APP/server.py
Restart=always
NoNewPrivileges=true
ProtectSystem=full
ProtectHome=true
PrivateTmp=true
ReadWritePaths=$APP

[Install]
WantedBy=multi-user.target
EOF
echo "== Scheduling WyspBot, the crawler that builds the Wysp index (nightly; hours set on the admin page, 5 by default)"
cat > /etc/systemd/system/wysp-crawl.service <<EOF
[Unit]
Description=WyspBot crawl for the Wysp index
After=network-online.target

[Service]
Type=oneshot
User=wysp
WorkingDirectory=$APP
ExecStart=/usr/bin/python3 $APP/learnindex.py crawl
RuntimeMaxSec=7h
Nice=10
IOSchedulingClass=idle
MemoryMax=400M
NoNewPrivileges=true
ProtectSystem=full
ProtectHome=true
PrivateTmp=true
ReadWritePaths=$APP
EOF
cat > /etc/systemd/system/wysp-crawl.timer <<EOF
[Unit]
Description=Run WyspBot every night

[Timer]
OnCalendar=*-*-* 07:00:00 UTC
RandomizedDelaySec=30min
Persistent=true

[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
systemctl enable --now wysp
systemctl restart wysp
systemctl enable --now wysp-crawl.timer >/dev/null
# On a new server, start the first crawl now, in the background. Updates leave it to the nightly run, since a
# daytime crawl competes with searches on the small server. Watch it with:  journalctl -u wysp-crawl -f
[ -f "$APP/data/learn.db" ] || systemctl start --no-block wysp-crawl

echo "== Setting up HTTPS for $DOMAIN and the grade-band addresses"
# Caddy gets free Let's Encrypt certificates automatically. It writes no access logs unless told to, but its error log
# (when Wysp didn't answer) held the search and the visitor's address, so that is switched off too.
cat > /etc/caddy/Caddyfile <<EOF
{
	log default {
		exclude http.log.error
	}
}

www.$DOMAIN {
	redir https://$DOMAIN{uri} permanent
}

$DOMAIN, k5.$DOMAIN, ms.$DOMAIN, hs.$DOMAIN, strict.$DOMAIN {
	reverse_proxy 127.0.0.1:8080
	header -Server
}
EOF
systemctl reload caddy || systemctl restart caddy

echo "== Turning on the firewall (only SSH and web traffic allowed)"
ufw allow OpenSSH >/dev/null
ufw allow 80/tcp >/dev/null
ufw allow 443/tcp >/dev/null
ufw --force enable >/dev/null

# A small server can take a while to start, so keep asking for up to a minute.
echo "== Waiting for Wysp to answer"
up=""
for _ in $(seq 60); do
  if curl -fs --max-time 5 http://127.0.0.1:8080/healthz >/dev/null; then up=1; break; fi
  sleep 1
done
if [ -n "$up" ]; then
  echo "== Installed version: $(grep -ho 'WYSP_VERSION = "[^"]*"' $APP/core.py $APP/server.py 2>/dev/null | head -1 | cut -d'"' -f2)"
  echo "== Done. Wysp is running. Open https://$DOMAIN in a minute or two, once HTTPS is ready."
  echo "   Admin page: https://$DOMAIN/admin  (any username, the password above)"
else
  echo "!! Wysp didn't answer within a minute. Run:  journalctl -u wysp -n 50  and send the output."
  exit 1
fi
