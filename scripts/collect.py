#!/usr/bin/env python3
"""Collects local stories for the edition.

Reads data/sources.json, keeps items that match the keywords and were published in the last
`window_hours`, removes duplicates, fetches a short excerpt (<= excerpt_chars) of each article
(respecting robots.txt) and writes data/candidates.json. A failing source never stops the others.
"""
import os, re, sys, time, xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import log, load_json, save_json, get, clean, article_text, meta, allowed
import common

CFG = load_json("data", "sources.json")
common.UA = CFG.get("user_agent", common.UA)
NOW = datetime.now(timezone.utc)
SINCE = NOW - timedelta(hours=CFG.get("window_hours", 48))
# Only when the 48 h window gives fewer than min_candidates, older items (up to fill_window_hours) top it up.
SINCE_FILL = NOW - timedelta(hours=CFG.get("fill_window_hours", 144))
MIN_CANDIDATES = CFG.get("min_candidates", 8)
MAX_CHARS = CFG.get("excerpt_chars", 1500)

def _kw_rx(words):
    return re.compile(r"(?<![\w])(" + "|".join(re.escape(w).replace(r"\ ", r"[\s.]+") for w in words) + r")(?![\w])", re.I)

KW = _kw_rx(CFG["keywords"])
PRIO = _kw_rx(CFG.get("priority_keywords", ["Blessington"]))

def matches(text):
    if KW.search(text):
        return True
    return any(all(re.search(re.escape(w), text, re.I) for w in pair) for pair in CFG.get("keyword_pairs", []))

def parse_date(s):
    if not s:
        return None
    s = s.strip()
    try:
        d = parsedate_to_datetime(s)
    except Exception:
        try:
            d = datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc)

def local(tag):
    return tag.rsplit("}", 1)[-1]

def child(el, *names):
    for c in el:
        if local(c.tag) in names:
            if local(c.tag) == "link" and c.get("href"):
                return c.get("href")
            return (c.text or "").strip()
    return ""

# ---------- source readers: each returns a list of dicts {title, url, date, summary} ----------
def read_rss(src):
    body, _, _ = get(src["url"], accept="application/rss+xml, application/atom+xml, application/xml, text/xml")
    root = ET.fromstring(body)
    out = []
    for it in root.iter():
        if local(it.tag) not in ("item", "entry"):
            continue
        out.append({
            "title": clean(child(it, "title")),
            "url": child(it, "link") or child(it, "guid", "id"),
            "date": parse_date(child(it, "pubDate", "published", "updated", "date")),
            "date_from": "feed",
            "summary": clean(child(it, "description", "summary", "encoded", "content"))[:600],
        })
    return out

MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december"]

def read_garda(src):
    out, seen = [], set()
    months = {(NOW.year, NOW.month), (SINCE_FILL.year, SINCE_FILL.month)}
    for y, m in sorted(months):
        url = src["url"].format(year=y, month=MONTHS[m - 1])
        body, _, final = get(url, accept="text/html")
        h = body.decode("utf-8", "replace")
        for m_ in re.finditer(r'<a[^>]+href="([^"]*/press-releases/\d{4}/[a-z]+/((\d{2})-(\d{2})-(\d{4})-[^"/]+)\.html)"[^>]*>([\s\S]*?)</a>', h):
            href, _, dd, mm, yy, label = m_.groups()
            full = urllib_join(final, href)
            if full in seen:
                continue
            seen.add(full)
            title = clean(label) or m_.group(2)[11:].replace("-", " ").capitalize()
            out.append({"title": title, "url": full,
                        "date": datetime(int(yy), int(mm), int(dd), 12, tzinfo=timezone.utc),
                        "date_from": "url", "summary": ""})
    return out

def read_met(src):
    body, _, _ = get(src["url"], accept="application/rss+xml")
    root = ET.fromstring(body)
    out = []
    for it in root.iter("item"):
        cap_url = (it.findtext("link") or "").strip()
        try:
            cb, _, _ = get(cap_url, accept="application/xml", check_robots=True)
            cap = ET.fromstring(cb)
        except Exception as ex:
            log(f"  met: CAP failed {cap_url}: {ex}")
            continue
        f = {local(e.tag): (e.text or "").strip() for e in cap.iter()}
        areas = f.get("areaDesc", "")
        if not any(a.lower() in areas.lower() for a in src.get("areas", ["Wicklow"])):
            continue
        headline = f.get("headline") or f.get("event", "")
        desc = clean(f.get("description", ""))
        onset, expires = parse_date(f.get("onset")), parse_date(f.get("expires"))
        if expires and expires < NOW:
            continue
        excerpt = f"{headline}. {desc} Valid from {fmt(onset)} to {fmt(expires)}. Areas: {areas}."
        out.append({"title": headline, "url": src.get("page_url", cap_url),
                    "date": parse_date(f.get("sent")), "date_from": "cap", "summary": desc,
                    "excerpt": excerpt[:MAX_CHARS], "match_text": "Co Wicklow " + headline})
    return out

def read_html_list(src):
    body, _, final = get(src["url"], accept="text/html")
    h = body.decode("utf-8", "replace")
    if "sucuri_cloudproxy" in h or "Javascript is required" in h:
        raise RuntimeError("bot challenge page (not bypassed)")
    out, seen = [], set()
    for m_ in re.finditer(r'<a[^>]+href="(' + src["link_pattern"] + r')"[^>]*>([\s\S]*?)</a>', h):
        full = urllib_join(final, m_.group(1))
        title = clean(m_.group(2))
        if full in seen or len(title) < 12:
            continue
        seen.add(full)
        out.append({"title": title, "url": full, "date": None, "date_from": "", "summary": "", "all_local": True})
        if len(out) >= 15:
            break
    return out

READERS = {"rss": read_rss, "garda_html": read_garda, "met_warnings": read_met, "html_list": read_html_list}

def urllib_join(base, href):
    import urllib.parse
    return urllib.parse.urljoin(base, href)

def fmt(d):
    return d.strftime("%d %b %Y %H:%M UTC") if d else "unknown"

# ---------- article page ----------
def fetch_article(url):
    """Returns (excerpt, published_datetime or None, note)."""
    if not allowed(url):
        return "", None, "robots.txt disallows article"
    try:
        body, headers, _ = get(url, accept="text/html", timeout=12)
    except Exception as ex:
        return "", None, f"article fetch failed: {str(ex)[:80]}"
    if "html" not in (headers.get("Content-Type") or "html"):
        return "", None, "not html"
    h = body.decode("utf-8", "replace")
    pub = parse_date(meta(h, "article:published_time") or meta(h, "datePublished") or meta(h, "date"))
    if not pub:
        m = re.search(r'"datePublished"\s*:\s*"([^"]+)"', h)
        pub = parse_date(m.group(1)) if m else None
    return article_text(h, MAX_CHARS), pub, ""

# ---------- dedupe ----------
def norm_url(u):
    u = re.sub(r"[?#].*$", "", u.strip()).rstrip("/").lower()
    return re.sub(r"^https?://(www\.)?", "", u)

def tokens(t):
    return {w for w in re.findall(r"[a-z0-9]+", t.lower()) if len(w) > 2}

def similar(a, b):
    ta, tb = tokens(a), tokens(b)
    return bool(ta and tb) and len(ta & tb) / len(ta | tb) >= 0.6

def main():
    found, report = [], {}
    for src in CFG["sources"]:
        t0 = time.time()
        try:
            items = READERS[src["type"]](src)
            kept = 0
            for it in items:
                if not it.get("title") or not it.get("url"):
                    continue
                d = it.get("date")
                if d and (d < SINCE_FILL or d > NOW + timedelta(hours=2)):
                    continue
                text = it.get("match_text") or f'{it["title"]} {it.get("summary", "")}'
                if not (src.get("all_local") or it.get("all_local") or matches(text)):
                    continue
                it["source"], it["source_id"] = src["name"], src["id"]
                found.append(it); kept += 1
            report[src["id"]] = f"ok: {len(items)} items, {kept} kept ({time.time() - t0:.1f}s)"
        except Exception as ex:
            report[src["id"]] = f"FAILED: {type(ex).__name__}: {str(ex)[:120]}"
        log(f"{src['name']}: {report[src['id']]}")

    # dedupe: same URL or near-identical title; keep the earliest-listed (local sources come first)
    uniq = []
    for it in found:
        if any(norm_url(it["url"]) == norm_url(u["url"]) or similar(it["title"], u["title"]) for u in uniq):
            continue
        uniq.append(it)

    # inside the 48 h window first (local priority, then newest); older items only to reach MIN_CANDIDATES
    def score(it):
        t = f'{it["title"]} {it.get("summary", "")}'
        return (1 if PRIO.search(t) else 0, it["date"].timestamp() if it.get("date") else 0)
    recent = [it for it in uniq if not it.get("date") or it["date"] >= SINCE]
    older = [it for it in uniq if it.get("date") and it["date"] < SINCE]
    recent.sort(key=score, reverse=True)
    older.sort(key=lambda it: it["date"], reverse=True)
    uniq = recent[: CFG.get("max_candidates", 30)] + older[: max(0, MIN_CANDIDATES - len(recent))]

    out = []
    for it in uniq:
        excerpt, pub, note = it.get("excerpt", ""), None, ""
        if not excerpt:
            excerpt, pub, note = fetch_article(it["url"])
        if not excerpt:
            excerpt = it.get("summary", "")[:MAX_CHARS]
            note = (note + "; " if note else "") + "excerpt from feed description"
        date = it.get("date") or pub
        date_from = it.get("date_from") if it.get("date") else ("article" if pub else "")
        if not date:
            log(f"  skip (no confirmed date): {it['title'][:70]}")
            continue
        if date < SINCE_FILL:
            continue
        out.append({
            "id": f"c{len(out) + 1}",
            "title": it["title"],
            "source": it["source"],
            "source_id": it["source_id"],
            "url": it["url"],
            "date_iso": date.isoformat(timespec="minutes"),
            "date_confirmed_by": date_from,
            "excerpt": excerpt,
            "note": note,
            "in_window": date >= SINCE,
        })
        log(f"  + [{it['source_id']}] {it['title'][:80]}")

    save_json({"generated_at": NOW.isoformat(timespec="seconds"), "window_hours": CFG.get("window_hours", 48),
               "sources": report, "candidates": out}, "data", "candidates.json")
    log(f"candidates: {len(out)} -> data/candidates.json")

if __name__ == "__main__":
    main()
