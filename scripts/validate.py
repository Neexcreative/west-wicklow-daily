#!/usr/bin/env python3
"""Checks data/edition.json before it is built and published.

- every story needs source, url and date_label; its date must be within 7 days
- every photo needs a licence, an author and a source page (otherwise the illustration is used)
- every number, euro amount, date, month or weekday in a summary (or an AI-written headline) must
  appear in the excerpt of the source it came from. If not, the summary is removed (the story stays
  as headline + source + link) and an AI headline goes back to the published title.
- fails (exit 1) with a clear message when fewer than 3 stories remain.
"""
import os, re, sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import log, load_json, save_json, ROOT

MIN_STORIES = 3
MAX_AGE = timedelta(days=7)
SINGLE = ["lead", "lead_second", "feature", "band_story"]
LISTS = ["rows", "pair"]
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september",
          "october", "november", "december"]
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
NUMWORDS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
            "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
            "hundred": 100, "thousand": 1000, "dozen": 12, "half": None, "million": None, "billion": None}

def norm(t):
    t = (t or "").lower().replace("’", "'")
    t = re.sub(r"(\d),(\d{3})", r"\1\2", t)          # 1,500 -> 1500
    t = re.sub(r"(\d)\s*(m|mn)\b", r"\1 million", t)  # €12m -> €12 million
    t = re.sub(r"(\d)\s*(bn|b)\b", r"\1 billion", t)
    t = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", t)       # 2nd -> 2
    return t

def unconfirmed(text, excerpt):
    """List of facts in `text` that the excerpt does not contain."""
    t, x = norm(text), norm(excerpt)
    missing = []
    for n in re.findall(r"\d+(?:\.\d+)?", t):
        if not re.search(r"(?<![\d.])" + re.escape(n) + r"(?![\d]|\.\d)", x):
            missing.append(n)
    for m in re.finditer(r"(\d+(?:\.\d+)?)\s*(million|billion)", t):
        if not re.search(re.escape(m.group(1)) + r"\s*" + m.group(2), x):
            missing.append(m.group(0))
    if "€" in t and "€" not in x and "euro" not in x:
        missing.append("€")
    for w in MONTHS + DAYS:
        if re.search(r"\b" + w + r"\b", t) and not re.search(r"\b" + w[:3], x):
            missing.append(w)
    for w, n in NUMWORDS.items():
        if re.search(r"\b" + w + r"\b", t) and not re.search(r"\b" + w + r"\b", x) \
                and not (n and re.search(r"(?<!\d)" + str(n) + r"(?!\d)", x)):
            missing.append(w)
    for y in re.findall(r"\b(?:19|20)\d{2}\b", t):
        if y not in x:
            missing.append(y)
    return sorted(set(missing))

def check_photo(img, where, notes):
    if not img or not img.get("photo"):
        return
    ok = img.get("license") and img.get("credit") and img.get("source_url") \
        and os.path.exists(os.path.join(ROOT, "assets", "photos", img["photo"]))
    if not ok:
        notes.append(f"{where}: photo without licence/author/source -> illustration")
        for k in ("photo", "credit", "license", "source_url"):
            img.pop(k, None)
    if not img.get("illustration"):
        img["illustration"] = "rural"

def check_story(s, where, cands, notes, now):
    """Returns the story (possibly reduced) or None when it cannot be published."""
    for k in ("source", "url", "date_label", "title"):
        if not s.get(k):
            notes.append(f"{where}: missing {k} -> removed")
            return None
    if not re.match(r"^https?://", s["url"]):
        notes.append(f"{where}: bad url -> removed")
        return None
    c = cands.get(s.get("candidate_id"))
    iso = s.get("date_iso") or (c or {}).get("date_iso")
    if not iso:
        notes.append(f"{where}: no confirmed date -> removed")
        return None
    d = datetime.fromisoformat(iso)
    d = d if d.tzinfo else d.replace(tzinfo=timezone.utc)
    if d < now - MAX_AGE or d > now + timedelta(days=1):
        notes.append(f"{where}: date {iso} outside 7 days -> removed")
        return None
    excerpt = (c or {}).get("excerpt", "")
    if s.get("summary"):
        miss = unconfirmed(s["summary"], excerpt) if excerpt else ["no excerpt"]
        if miss:
            notes.append(f"{where}: summary not confirmed by source ({', '.join(miss)}) -> summary removed")
            s["summary"] = ""
    if c and s.get("title") != c["title"]:
        miss = unconfirmed(s["title"], excerpt + " " + c["title"])
        if miss:
            notes.append(f"{where}: headline not confirmed ({', '.join(miss)}) -> original title")
            s["title"] = c["title"]
    check_photo(s.get("image"), where, notes)
    return s

def main():
    try:
        ed = load_json("data", "edition.json")
    except Exception as ex:
        sys.exit(f"VALIDATION FAILED: data/edition.json is not valid JSON: {ex}")
    for k in ("site", "edition", "weather"):
        if k not in ed:
            sys.exit(f"VALIDATION FAILED: edition.json has no '{k}' section")
    cands = {c["id"]: c for c in (load_json("data", "candidates.json", default={}) or {}).get("candidates", [])}
    now = datetime.now(timezone.utc)
    notes = []
    for slot in SINGLE:
        if ed.get(slot):
            ed[slot] = check_story(ed[slot], slot, cands, notes, now)
    for slot in LISTS:
        ed[slot] = [x for x in (check_story(s, f"{slot}[{i}]", cands, notes, now)
                                for i, s in enumerate(ed.get(slot) or [])) if x]
    # the page needs a lead: promote the next story if the lead was removed
    if not ed.get("lead"):
        for slot in ("rows", "feature", "pair", "lead_second", "band_story"):
            v = ed.get(slot)
            if isinstance(v, list) and v:
                ed["lead"] = v.pop(0); break
            if isinstance(v, dict):
                ed["lead"], ed[slot] = v, None; break
        if ed.get("lead"):
            ed["lead"]["kicker"] = "Top story"
            ed["lead"].setdefault("summary", "")
            ed["lead"].setdefault("image", {"illustration": "rural"})
            notes.append("lead removed -> next story promoted")
    for img_slot in ("lead", "feature"):
        if ed.get(img_slot) and not ed[img_slot].get("image"):
            ed[img_slot]["image"] = {"illustration": "rural", "alt": ""}
    for s in ed.get("rows", []) + ed.get("pair", []):
        s.setdefault("image", {"illustration": "rural", "alt": ""})
        s.setdefault("kicker", "Wicklow")
    total = sum(1 for s in SINGLE if ed.get(s)) + sum(len(ed.get(s) or []) for s in LISTS)
    for n in notes:
        log("  " + n)
    ed.setdefault("edition", {})["validation"] = {"checked_at": now.isoformat(timespec="seconds"),
                                                  "stories": total, "notes": notes}
    save_json(ed, "data", "edition.json")
    if total < MIN_STORIES:
        sys.exit(f"VALIDATION FAILED: only {total} publishable stories (minimum {MIN_STORIES}). "
                 f"Check data/candidates.json: sources may be down or nothing local was published.")
    log(f"validation ok: {total} stories, {len(notes)} notes")

if __name__ == "__main__":
    main()
