"""The tree-planting counter in the footer (One Tree Planted through a Raisely page).
"""
import datetime as dt
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from core import _get_json, e


def tree_link(cfg):
    url = (cfg.get("tree_page_url") or "").strip()
    return url if re.match(r"https://([A-Za-z0-9-]+\.)*(raisely\.com|raiselysite\.com|onetreeplanted\.org)(/[A-Za-z0-9_./-]*)?/?$", url) else ""


def _find_total(d, path):
    """Pull the profile's total (in cents) out of one of Raisely's answers."""
    data = d.get("data") if isinstance(d, dict) else None
    items = data if isinstance(data, list) else [data] if isinstance(data, dict) else []
    for it in items:
        if not isinstance(it, dict):
            continue
        if isinstance(data, list) and str(it.get("path", "")).lower() != path.lower():
            continue
        cents = it.get("total")
        if isinstance(cents, (int, float)) and 0 <= cents < 10 ** 11:
            return int(cents)
    return None


def raisely_total(url):
    """Dollars raised on a public Raisely fundraiser page, from Raisely's public API.
    Raisely's docs don't say which public address works, so try the likely ones in
    turn. The answer is untrusted: only a plain number is kept from it."""
    m = re.match(r"https://([a-z0-9-]+)\.raisely(?:site)?\.com/([A-Za-z0-9_-]+)/?$", url)
    if not m:
        raise ValueError("not a Raisely page")
    camp, path = m.groups()
    base = os.environ.get("RAISELY_URL", "https://api.raisely.com/v3/")
    q = urllib.parse.quote
    tries = [f"{base}campaigns/{q(camp)}/profiles/{q(path)}",
             f"{base}profiles/{q(path)}?campaign={q(camp)}",
             f"{base}campaigns/{q(camp)}/profiles?path={q(path)}&private=false",
             f"{base}profiles?campaign={q(camp)}&path={q(path)}"]
    errors = []
    for t in tries:
        try:
            cents = _find_total(_get_json(t, {"Origin": f"https://{camp}.raiselysite.com"}), path)
        except Exception as ex:
            errors.append(f"{t.split('/v3/')[-1]}: {type(ex).__name__} {getattr(ex, 'code', '')}".strip())
            continue
        if cents is not None:
            return cents // 100
        errors.append(f"{t.split('/v3/')[-1]}: no total")
    raise ValueError("; ".join(errors))


# The fundraiser total is checked every 3 hours, in the background so pages never wait.
TREE_REFRESH = 3 * 3600
_tree = {"url": "", "dollars": None, "checked": 0.0, "ok_at": 0.0, "error": "", "busy": False}
_tree_lock = threading.Lock()


def _tree_refresh(url):
    try:
        val, err = raisely_total(url), ""
    except Exception as ex:
        val, err = None, str(ex)[:400]
    with _tree_lock:
        if _tree["url"] == url:
            if val is not None:
                _tree.update(dollars=val, ok_at=time.time())
            _tree.update(error=err, busy=False)


def tree_auto_dollars(cfg):
    url = tree_link(cfg)
    if not url or not cfg.get("trees_auto", True) or ".raisely" not in url:
        return None
    now = time.time()
    with _tree_lock:
        if _tree["url"] != url:
            _tree.update(url=url, dollars=None, checked=0.0, ok_at=0.0, error="", busy=False)
        wait = TREE_REFRESH if not _tree["error"] else 600
        if not _tree["busy"] and now - _tree["checked"] > wait:
            _tree.update(checked=now, busy=True)
            threading.Thread(target=_tree_refresh, args=(url,), daemon=True).start()
        return _tree["dollars"]


def tree_total(cfg):
    """(number, unit). With automatic updates on, the fundraiser's total is read every
    3 hours; in tree mode $1 counts as one tree. The higher of that and the typed number wins."""
    unit = "dollars" if cfg.get("trees_unit") == "dollars" else "trees"
    try:
        n = max(0, int(cfg.get("trees_count") or 0))
    except (TypeError, ValueError):
        n = 0
    auto = tree_auto_dollars(cfg)
    if auto is not None:
        n = max(n, auto)
    return n, unit


def tree_status_html(cfg):
    if not tree_link(cfg) or not cfg.get("trees_auto", True):
        return ""
    tree_auto_dollars(cfg)
    with _tree_lock:
        st = dict(_tree)
    if st["ok_at"]:
        when = dt.datetime.fromtimestamp(st["ok_at"]).strftime("%b %-d, %-I:%M %p")
        return f'<p class="muted">Automatic total: ${st["dollars"]:,}, last read {e(when)} (server time). It is read again every 3 hours.</p>'
    if st["error"]:
        return f'<p class="muted">Couldn\'t read the total automatically yet, so the number typed above is shown. Details: {e(st["error"])}</p>'
    return '<p class="muted">Reading the total from the fundraiser page now. Reload this page in a minute.</p>'


def tree_count_text(cfg):
    n, unit = tree_total(cfg)
    if not n:
        return ""
    return f"Wysp users have planted {n:,} tree{'s' if n != 1 else ''}" if unit == "trees" else f"Wysp users have raised ${n:,} for tree planting"


def tree_foot(cfg, school):
    url = tree_link(cfg)
    if school or not url:
        return ""
    t = tree_count_text(cfg)
    return f'<span class="trees">{e(t) + " · " if t else ""}<a href="{e(url)}" target="_blank" rel="noopener noreferrer">🌱 Plant a tree</a></span>'


def tree_about(cfg):
    url = tree_link(cfg)
    if not url:
        return ""
    t = tree_count_text(cfg)
    link = f'<a href="{e(url)}" target="_blank" rel="noopener noreferrer">Plant a tree →</a>'
    return f"""<h3>How green is Wysp?</h3>
<p>Wysp is built to be light. It runs on one small rented server. It uses no AI models, which use much more computing power per question than a normal search. It loads no ads, no trackers and no scripts, so each results page is small and quick to send. We don't claim to be carbon neutral, and we won't until we can prove it.</p>
<p>If you'd like to do more, you can plant a tree with One Tree Planted, a 501(c)(3) charity. Your gift goes straight to them, not to Wysp, and they email you a tax receipt. Wysp is not a partner of One Tree Planted and gets nothing from your donation. {link}</p>
{f'<p class="trees-count">{e(t)}.</p>' if t else ""}"""
