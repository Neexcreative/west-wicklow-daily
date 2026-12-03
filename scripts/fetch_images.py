#!/usr/bin/env python3
"""Free-licensed photos from Wikimedia Commons for each story's image.query.

Accepts only CC0, public domain, CC BY and CC BY-SA files with a named author and no extra restrictions.
Rejects logos, maps, documents, portraits and photos of people or children; prefers landscapes,
buildings and places in Wicklow / Ireland. Downloads a ~1200 px wide version to assets/photos/ and
writes image.photo, image.credit, image.license, image.source_url. If nothing safe is found the
story keeps its illustration. Results are cached in data/image_cache.json.

The official MediaWiki API (commons.wikimedia.org/w/api.php) is used, as Wikimedia asks for automated
access, with a descriptive User-Agent and one request at a time.
"""
import os, re, sys, time, urllib.parse
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import log, load_json, save_json, get, get_json, clean, ROOT
import common

API = "https://commons.wikimedia.org/w/api.php"
PHOTOS = os.path.join(ROOT, "assets", "photos")
CACHE_DAYS_EMPTY = 7  # retry queries that found nothing after a week
SLOTS = [("lead", False), ("rows", True), ("feature", False), ("pair", True)]  # slots that show a picture

OK_LICENSE = re.compile(r"^(cc0|pd|public ?domain|cc[- ]by(-sa)?([- ]\d(\.\d)?)?([- ][a-z]{2,})?)$", re.I)
BAD_LICENSE = re.compile(r"\b(nc|nd|non-?commercial|no ?deriv|fair use|copyrighted)\b", re.I)
BAD_SUBJECT = re.compile(
    r"\b(logo|logos|map|maps|locator|coat of arms|flag|flags|seal|emblem|crest|diagram|chart|graph|document|"
    r"documents|scan|scanned|letter|newspaper|poster|leaflet|signature|text|screenshot|svg|plan|"
    r"portrait|portraits|people|person|persons|man|men|woman|women|boy|boys|girl|girls|child|children|kid|kids|"
    r"baby|babies|teen|teenager|pupils|students|family|selfie|face|faces|crowd|wedding|funeral|politician|"
    r"footballer|player|players|team|athlete|actor|actress|singer|musician|bishop|priest|nude|naked)\b", re.I)
GOOD_SUBJECT = re.compile(
    r"\b(lake|lakes|reservoir|mountain|mountains|hill|hills|river|valley|village|town|street|church|chapel|"
    r"bridge|building|buildings|house|castle|landscape|view|views|scenery|park|forest|woods|bog|glen|"
    r"harbour|beach|coast|cliff|square|market|road|monastery|abbey|tower|station|countryside|field|fields)\b", re.I)

def commons_search(query):
    params = {
        "action": "query", "format": "json", "formatversion": "2",
        "generator": "search", "gsrnamespace": "6", "gsrlimit": "20",
        "gsrsearch": f"{query} filetype:bitmap",
        "prop": "imageinfo|categories", "cllimit": "max", "clshow": "!hidden",
        "iiprop": "url|size|mime|extmetadata", "iiurlwidth": "1200",
        "iiextmetadatafilter": "LicenseShortName|License|Artist|Credit|Restrictions|UsageTerms|NonFree|ImageDescription|Categories|AttributionRequired",
    }
    data = get_json(API + "?" + urllib.parse.urlencode(params))
    return (data.get("query") or {}).get("pages", [])

def clean_artist(a):
    return re.sub(r"\s+", " ", re.sub(r"\(\s*(talk|contribs?)\s*\)|\bTalk\b:?", "", a or "", flags=re.I)).strip(" ,;-")

def md(ii, k):
    return clean(((ii.get("extmetadata") or {}).get(k) or {}).get("value", ""))

def evaluate(page, query):
    """Returns (score, info) for a safe image, or (None, reason)."""
    ii = (page.get("imageinfo") or [{}])[0]
    title = page.get("title", "")
    if ii.get("mime") != "image/jpeg":
        return None, "not a jpeg photo"
    if (ii.get("width") or 0) < 900 or (ii.get("height") or 0) > (ii.get("width") or 1):
        return None, "too small or portrait orientation"
    lic, lic_name = md(ii, "License").lower(), md(ii, "LicenseShortName")
    if md(ii, "NonFree").lower() in ("true", "1") or BAD_LICENSE.search(lic + " " + lic_name):
        return None, f"licence not free: {lic_name}"
    if not (OK_LICENSE.match(lic) or OK_LICENSE.match(lic_name) or lic_name.lower().startswith(("public domain", "cc0"))):
        return None, f"licence not accepted: {lic_name or lic}"
    if md(ii, "Restrictions"):
        return None, "has restrictions: " + md(ii, "Restrictions")
    artist = clean_artist(md(ii, "Artist"))
    if not artist or len(artist) > 120:
        return None, "no usable author"
    cats = " ".join(c.get("title", "") for c in page.get("categories", [])) + " " + md(ii, "Categories")
    desc = md(ii, "ImageDescription")[:500]
    text = f"{title} {cats} {desc}"
    bad = BAD_SUBJECT.search(f"{title} {cats} {desc}".replace("_", " "))
    if bad:
        return None, f"subject rejected ({bad.group(0)})"
    words = [w for w in re.findall(r"[A-Za-zÀ-ÿ]{4,}", query) if w.lower() not in ("wicklow", "county", "ireland", "irish")]
    if words and not any(re.search(re.escape(w), text, re.I) for w in words):
        return None, "not about the place"
    score = 0
    score += 4 if re.search(r"wicklow", text, re.I) else 0
    score += 2 if re.search(r"ireland|irish|éire", text, re.I) else 0
    score += 2 if GOOD_SUBJECT.search(text) else 0
    score += 1 if (ii.get("width") or 0) >= 1600 else 0
    return score, {
        "pageid": page.get("pageid"), "thumb": ii.get("thumburl") or ii.get("url"),
        "source_url": ii.get("descriptionurl") or f"https://commons.wikimedia.org/wiki/{urllib.parse.quote(title)}",
        "credit": artist, "license": lic_name or lic.upper(), "title": title,
    }

def find(query, cache):
    now = datetime.now(timezone.utc)
    hit = cache.get(query.lower())
    if hit and (hit.get("results") or datetime.fromisoformat(hit["checked"]) > now - timedelta(days=CACHE_DAYS_EMPTY)):
        return hit.get("results", [])
    results = []
    try:
        scored = []
        for p in commons_search(query):
            score, info = evaluate(p, query)
            if score is not None:
                scored.append((score, info))
        scored.sort(key=lambda x: -x[0])
        results = [i for _, i in scored[:5]]
    except Exception as ex:
        log(f"  commons search failed for '{query}': {ex}")
        return []
    cache[query.lower()] = {"checked": now.isoformat(timespec="seconds"), "results": results}
    return results

def download(info):
    os.makedirs(PHOTOS, exist_ok=True)
    fname = f"commons-{info['pageid']}.jpg"
    path = os.path.join(PHOTOS, fname)
    if not os.path.exists(path):
        body, headers, _ = get(info["thumb"], accept="image/jpeg", check_robots=False, max_bytes=6_000_000)
        if not (headers.get("Content-Type") or "").startswith("image/"):
            raise ValueError("not an image")
        with open(path, "wb") as f:
            f.write(body)
    return fname

def stories(ed):
    for slot, many in SLOTS:
        v = ed.get(slot)
        for s in (v or []) if many else ([v] if v else []):
            yield s

def main():
    ed = load_json("data", "edition.json")
    cache = load_json("data", "image_cache.json", default={})
    used, placed = set(), 0
    for s in stories(ed):
        img = s.setdefault("image", {})
        for k in ("photo", "credit", "license", "source_url"):
            img.pop(k, None)
        q = (img.get("query") or "").strip()
        if not q:
            continue
        options = find(q, cache)
        if not options and " " in q:  # broaden once: "Aughrim Wicklow village" -> "Aughrim Wicklow"
            options = find(" ".join(q.split()[:2]), cache)
        for info in options:
            if info["pageid"] in used:
                continue
            try:
                img["photo"] = download(info)
            except Exception as ex:
                log(f"  download failed {info['title']}: {ex}")
                continue
            img.update({"credit": clean_artist(info["credit"]), "license": info["license"], "source_url": info["source_url"]})
            used.add(info["pageid"]); placed += 1
            log(f"  photo for '{q}': {info['title']} ({info['license']}, {info['credit'][:40]})")
            break
        else:
            log(f"  no safe photo for '{q}', keeping illustration '{img.get('illustration')}'")
    # keep the repo small: drop Commons photos this edition does not use
    if os.path.isdir(PHOTOS):
        keep = {s["image"].get("photo") for s in stories(ed) if s.get("image")}
        for f in os.listdir(PHOTOS):
            if f.startswith("commons-") and f not in keep:
                os.remove(os.path.join(PHOTOS, f))
    save_json(cache, "data", "image_cache.json")
    save_json(ed, "data", "edition.json")
    log(f"images: {placed} photos placed")

if __name__ == "__main__":
    main()
