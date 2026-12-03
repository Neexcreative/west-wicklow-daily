#!/usr/bin/env python3
"""Fills the story slots of data/edition.json from data/candidates.json.

Gemini (free tier, key in GEMINI_API_KEY) sees ONLY the collected excerpts, has no web search,
and returns strict JSON. URL, source and date always come from the candidate, never from the model.
If every model fails (or there is no key), a no-AI fallback places titles with source, date and link,
without summaries, instead of failing.
"""
import json, os, re, sys, time, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import log, load_json, save_json

MODELS = [os.environ.get("GEMINI_MODEL") or "gemini-flash-latest",
          "gemini-flash-latest", "gemini-flash-lite-latest", "gemini-2.5-flash", "gemini-2.5-flash-lite"]
MODELS = list(dict.fromkeys(MODELS))
ILLUSTRATIONS = ["flood", "aughrim", "rural", "xmas", "glendalough", "cliff"]
KICKERS = ["Top story", "Blessington", "West Wicklow", "Environment", "Council", "Community", "Transport",
           "Weather", "Business", "Sport", "Courts", "Garda", "Health", "Housing", "Education", "Wicklow"]
SLOTS = [("lead", 1), ("lead_second", 1), ("rows", 2), ("feature", 1), ("pair", 2), ("band_story", 1)]

# ---------- Irish time (no tzdata needed): UTC+1 from last Sunday of March to last Sunday of October ----------
def _last_sunday(y, m):
    d = datetime(y, m + 1, 1, tzinfo=timezone.utc) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() + 1) % 7)

def irish_now(dt=None):
    dt = dt or datetime.now(timezone.utc)
    start = _last_sunday(dt.year, 3).replace(hour=1)
    end = _last_sunday(dt.year, 10).replace(hour=1)
    return dt + timedelta(hours=1 if start <= dt < end else 0)

def date_label(iso):
    d = irish_now(datetime.fromisoformat(iso).astimezone(timezone.utc))
    return f"{d.day} {d.strftime('%b')}"

# ---------- Gemini ----------
SYSTEM = """You are the editor of West Wicklow Daily, a free English-language morning bulletin for people who live in Blessington and County Wicklow, Ireland.
You receive candidate stories, each with an id, title, source, date and a short EXCERPT from the original article. You have no web access: the excerpt is all you know.
Choose what matters most to a reader in Blessington (West Wicklow first, then the rest of Co Wicklow, then national stories with a clear Wicklow angle).
Rules:
- Write in plain British/Irish English, in your own words. Do not copy sentences from the excerpt.
- Use only facts stated in that story's excerpt. Never add numbers, euro amounts, dates, names, places or quotes that are not in the excerpt. If unsure, leave the detail out.
- Each summary is 1 to 3 short sentences. Headlines are short (max 12 words), factual, title case, no clickbait, and must not contain numbers that are not in the excerpt.
- Use each candidate id at most once. Leave a slot out (null, or a shorter list) if there are not enough good candidates.
- image.query: 2 to 5 words naming a PLACE, landscape or building linked to the story, suitable for searching Wikimedia Commons (e.g. "Blessington Lakes", "Aughrim Wicklow village", "Wicklow Mountains"). Never people, logos or maps.
- image.alt: a short description of such a photo.
- illustration: one of %s, the closest fallback drawing.
- kicker: one of %s.
Return only JSON with this shape:
{"lead": ITEM, "lead_second": ITEM, "rows": [ITEM, ITEM], "feature": ITEM, "pair": [ITEM, ITEM], "band_story": ITEM}
ITEM = {"id": "c1", "kicker": "...", "title": "...", "summary": "...", "image": {"query": "...", "alt": "..."}, "illustration": "..."}
lead = the most important story for Blessington today. feature = the best story about Blessington or West Wicklow (side column). lead_second, pair and band_story are shorter items.""" % (ILLUSTRATIONS, KICKERS)

def gemini(system, user, key):
    body = json.dumps({
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": user}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3, "maxOutputTokens": 8192},
    }).encode()
    trail = []
    for model in MODELS:
        for attempt in range(2):  # then move on to the next model
            req = urllib.request.Request(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                data=body, method="POST",
                headers={"Content-Type": "application/json", "x-goog-api-key": key})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    data = json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as ex:
                trail.append(f"{model}:{ex.code}")
                if ex.code in (429, 500, 502, 503, 504):
                    ra = ex.headers.get("Retry-After")
                    wait = min(int(ra), 30) if ra and ra.isdigit() else 5 + 10 * attempt
                    log(f"  {model}: HTTP {ex.code}, waiting {wait}s")
                    time.sleep(wait)
                    continue
                break  # 400/403/404: try the next model
            except Exception as ex:
                trail.append(f"{model}:network")
                log(f"  {model}: {type(ex).__name__}")
                time.sleep(3)
                continue
            text = "".join(p.get("text", "") for p in (data.get("candidates") or [{}])[0].get("content", {}).get("parts", []))
            try:
                a, b = text.find("{"), text.rfind("}")
                return json.loads(text[a:b + 1]), model
            except Exception:
                trail.append(f"{model}:bad-json")
                break
    raise RuntimeError("Gemini unavailable: " + ", ".join(trail))

# ---------- building items ----------
def base_item(c):
    return {"candidate_id": c["id"], "title": c["title"], "url": c["url"], "source": c["source"],
            "date_iso": c["date_iso"], "date_label": date_label(c["date_iso"])}

PLACES = ["Blessington Lakes", "Poulaphouca", "Valleymount", "Ballyknockan", "Glendalough", "Roundwood",
          "Enniskerry", "Greystones", "Bray", "Arklow", "Aughrim", "Baltinglass", "Dunlavin", "Rathdrum",
          "Tinahely", "Carnew", "Kilcoole", "Delgany", "Ashford", "Newtownmountkennedy", "Donard", "Kiltegan", "Wicklow"]

def guess_query(text):
    for p in PLACES:
        if re.search(r"\b" + re.escape(p.split()[0]) + r"\b", text, re.I):
            return p if p != "Wicklow" else "Wicklow Mountains"
    return "Wicklow Mountains"

def guess_illustration(text):
    t = text.lower()
    for words, ill in ((("flood", "rain", "storm", "river"), "flood"), (("aughrim", "wastewater", "uisce"), "aughrim"),
                       (("christmas", "festive", "lights"), "xmas"), (("glendalough", "heritage", "monastic"), "glendalough"),
                       (("cliff", "coast", "beach", "sea"), "cliff")):
        if any(w in t for w in words):
            return ill
    return "rural"

def image_for(item_ai, c):
    img = (item_ai or {}).get("image") or {}
    text = f'{c["title"]} {c["excerpt"][:300]}'
    ill = (item_ai or {}).get("illustration")
    return {"query": (img.get("query") or guess_query(text))[:80],
            "alt": (img.get("alt") or f"Photo related to: {c['title']}")[:160],
            "illustration": ill if ill in ILLUSTRATIONS else guess_illustration(text)}

def make(c, ai=None, slot=""):
    it = base_item(c)
    ai = ai or {}
    if ai.get("title"):
        it["title"] = ai["title"].strip()
    it["kicker"] = ai.get("kicker") if ai.get("kicker") in KICKERS else ("Top story" if slot == "lead" else "Wicklow")
    if slot != "lead_second":
        it["summary"] = (ai.get("summary") or "").strip()
    it["image"] = image_for(ai, c)
    it["ai"] = bool(ai.get("summary") or ai.get("title"))
    return it

def fallback(cands):
    """No AI: candidates in collected order (local priority first), titles as published, no summaries."""
    pool = list(cands)
    ed = {}
    for slot, n in SLOTS:
        picked = [make(pool.pop(0), None, slot) for _ in range(n) if pool]
        ed[slot] = picked if n > 1 else (picked[0] if picked else None)
    return ed

def from_ai(result, cands):
    by_id = {c["id"]: c for c in cands}
    used, ed = set(), {}
    for slot, n in SLOTS:
        val = result.get(slot)
        vals = val if isinstance(val, list) else ([val] if val else [])
        items = []
        for v in vals[:n]:
            if not isinstance(v, dict) or v.get("id") not in by_id or v["id"] in used:
                continue
            used.add(v["id"])
            items.append(make(by_id[v["id"]], v, slot))
        ed[slot] = items if n > 1 else (items[0] if items else None)
    # fill empty slots with unused candidates (title only) so the page stays complete
    rest = [c for c in cands if c["id"] not in used]
    for slot, n in SLOTS:
        if n > 1:
            while len(ed[slot]) < n and rest:
                ed[slot].append(make(rest.pop(0), None, slot))
        elif ed[slot] is None and rest:
            ed[slot] = make(rest.pop(0), None, slot)
    return ed

def main():
    cands = load_json("data", "candidates.json", default={}).get("candidates", [])
    ed = load_json("data", "edition.json")
    if not cands:
        log("no candidates: nothing to summarise (validate.py will fail the run)")
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    slots, mode = None, "fallback"
    if cands and key:
        listing = "\n\n".join(
            f'id: {c["id"]}\ntitle: {c["title"]}\nsource: {c["source"]}\npublished: {c["date_iso"]}'
            f'{"" if c.get("in_window", True) else " (older than 48 hours)"}\nexcerpt: {c["excerpt"]}' for c in cands)
        try:
            result, model = gemini(SYSTEM, "Candidate stories:\n\n" + listing, key)
            slots, mode = from_ai(result, cands), f"gemini ({model})"
        except Exception as ex:
            log(f"Gemini failed on every model, using no-AI fallback: {ex}")
    elif cands:
        log("GEMINI_API_KEY not set: using no-AI fallback")
    if slots is None:
        slots = fallback(cands)

    for slot, _ in SLOTS:
        ed[slot] = slots.get(slot)
    now = irish_now()
    ed["edition"] = {"date_iso": now.strftime("%Y-%m-%d"),
                     "date_label": f"{now.strftime('%A, %B')} {now.day}, {now.year}",
                     "updated": now.strftime("%H:%M"),
                     "mode": mode}
    save_json(ed, "data", "edition.json")
    filled = sum(len(v) if isinstance(v, list) else (1 if v else 0) for v in (ed[s] for s, _ in SLOTS))
    log(f"edition {ed['edition']['date_iso']}: {filled} stories placed, mode: {mode}")

if __name__ == "__main__":
    main()
