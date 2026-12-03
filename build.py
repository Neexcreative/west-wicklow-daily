#!/usr/bin/env python3
"""Builds dist/index.html (one self-contained page) from data/edition.json and data/ads.json.

Photos: put JPG/PNG files in assets/photos/ and reference them in edition.json:
  "image": {"photo": "name.jpg", "alt": "...", "credit": "Photo: Marlon / Neex Creative"}
If a story has no photo, its "illustration" (src/illustrations/<name>.svg) is used instead.
"""
import base64, io, json, os, shutil, sys
from html import escape as e

ROOT = os.path.dirname(os.path.abspath(__file__))
def rd(*p):
    with open(os.path.join(ROOT, *p), encoding="utf-8") as f:
        return f.read()

ed = json.loads(rd("data", "edition.json"))
ads = json.loads(rd("data", "ads.json"))
site, edn, wx = ed["site"], ed["edition"], ed["weather"]

def rnd(x):
    return int(x + 0.5) if x >= 0 else -int(-x + 0.5)

# ---------- images ----------
def photo_data_uri(fname, width):
    path = os.path.join(ROOT, "assets", "photos", fname)
    try:
        from PIL import Image, ImageOps
        im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
        if im.width > width:
            im = im.resize((width, int(im.height * width / im.width)), Image.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, "JPEG", quality=78, optimize=True, progressive=True)
        data = buf.getvalue()
    except ImportError:
        data = open(path, "rb").read()
    return "data:image/jpeg;base64," + base64.b64encode(data).decode()

DIST = os.path.join(ROOT, "dist")
USED_PHOTOS = set()

def photo_src(fname, width):
    """Inline base64 (site.inline_photos true) or a relative path to dist/photos/ (default)."""
    if site.get("inline_photos"):
        return photo_data_uri(fname, width)
    os.makedirs(os.path.join(DIST, "photos"), exist_ok=True)
    if fname not in USED_PHOTOS:
        shutil.copy2(os.path.join(ROOT, "assets", "photos", fname), os.path.join(DIST, "photos", fname))
        USED_PHOTOS.add(fname)
    return "photos/" + fname

def photo_caption(img):
    """Author and licence, always visible; linked to the file page when known."""
    credit = img.get("credit", "")
    text = credit if credit.lower().startswith("photo") else (f"Photo: {credit}" if credit else "Photo")
    if img.get("license"):
        text += f" · {img['license']}"
    if img.get("source_url"):
        return f'<a href="{e(img["source_url"])}" rel="noopener">{e(text)}</a>'
    return e(text)

def figure(img, ratio, width, caption=True):
    """ratio: ar-lead | ar-row | ar-feature | ar-small"""
    cap_html = None
    if img.get("photo") and os.path.exists(os.path.join(ROOT, "assets", "photos", img["photo"])):
        inner = f'<img src="{photo_src(img["photo"], width)}" alt="{e(img.get("alt", ""))}" loading="lazy">'
        cap = img.get("credit", "Photo")
        cap_html = photo_caption(img)
    elif img.get("url") and site.get("allow_remote_images"):
        # Free-licensed image hosted elsewhere (e.g. Wikimedia Commons). Needs a normal website, not a private artifact.
        cap = img.get("credit", "") + (f" · {img['license']}" if img.get("license") else "")
        inner = f'<img src="{e(img["url"])}" alt="{e(img.get("alt", ""))}" loading="lazy" referrerpolicy="no-referrer">'
    else:
        svg = rd("src", "illustrations", img["illustration"] + ".svg")
        svg = svg.replace('<svg class="ph"', '<svg preserveAspectRatio="xMidYMid slice"', 1)
        inner = svg
        cap = "Illustration"
    c = f"<figcaption>{cap_html if cap_html is not None else e(cap)}</figcaption>" if (caption or cap_html is not None) else ""  # photos always show author + licence
    return f'<figure><div class="imgbox {ratio}">{inner}</div>{c}</figure>'

def meta(s):
    parts = [p for p in (s.get("source"), s.get("date_label")) if p]
    return f'<p class="mins">{e(" · ".join(parts))}</p>' if parts else ""

def dek(s):
    return f'<p class="dek">{e(s["summary"])}</p>' if s.get("summary") else ""

def link(s, cls=""):
    return f'<a href="{e(s["url"])}" rel="noopener">{e(s["title"])}</a>'

# ---------- weather ----------
ICONS = {
    "clear": '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="5" fill="#f2b705"/><g stroke="#f2b705" stroke-width="2" stroke-linecap="round"><path d="M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1"/></g></svg>',
    "night": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z" fill="#35507a"/></svg>',
    "partly_cloudy": '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="9" cy="9" r="4" fill="#f2b705"/><path d="M8 19a4 4 0 0 1 .5-8 5 5 0 0 1 9.6 1.4A3.3 3.3 0 0 1 17.5 19z" fill="#9fb0b8"/></svg>',
    "cloudy": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 18a4.5 4.5 0 0 1 .4-9 6 6 0 0 1 11.3 1.8A3.6 3.6 0 0 1 18 18z" fill="#8fa1aa"/></svg>',
    "drizzle": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 14a4.5 4.5 0 0 1 .4-9 6 6 0 0 1 11.3 1.8A3.6 3.6 0 0 1 18 14z" fill="#8fa1aa"/><g stroke="#3f7fa6" stroke-width="2" stroke-linecap="round"><path d="M8 17.5l-.8 2M12.5 17.5l-.8 2M17 17.5l-.8 2"/></g></svg>',
    "rain": '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 13a4.5 4.5 0 0 1 .4-9 6 6 0 0 1 11.3 1.8A3.6 3.6 0 0 1 18 13z" fill="#7f929b"/><g stroke="#2f6f9a" stroke-width="2" stroke-linecap="round"><path d="M8 16l-1.4 4M12.5 16l-1.4 4M17 16l-1.4 4"/></g></svg>',
}
def icon(cond, is_day=True):
    if cond == "clear" and not is_day:
        return ICONS["night"]
    return ICONS.get(cond, ICONS["cloudy"])

now = wx["now"]
days = "".join(
    f'<div class="day"><b>{e(d["day"])}</b>{icon(d["condition"])}<span>{rnd(d["high"])}° / {rnd(d["low"])}°</span></div>'
    for d in wx["next"]
)
weather_html = f'''<span class="wx" role="img" aria-label="{rnd(now["temp"])} degrees Celsius in {e(wx["place"])}">{icon(now["condition"], now.get("is_day", True))}<span>{rnd(now["temp"])}°C</span></span>'''

# ---------- ad slot ----------
sb = ads["sidebar"]; hs = ads["house"]
if sb.get("active") and sb.get("image"):
    ad_inner = (f'<a class="sold" href="{e(sb["link"])}" rel="sponsored noopener" aria-label="{e(sb.get("alt") or sb.get("advertiser", "Advertisement"))}">'
                f'<img src="{e(sb["image"])}" alt="{e(sb.get("alt", ""))}"></a>')
else:
    contact = hs.get("contact", "")
    cta = (f'<a class="cta" href="{e(contact)}" rel="noopener">{e(hs["cta"])}</a>' if contact
           else f'<span class="cta">{e(hs["cta"])}</span>')
    ad_inner = (f'<div class="slot"><span class="size">{e(hs["size"])}</span><h4>{e(hs["headline"])}</h4>'
                f'<p>{e(hs["text"])}</p>{cta}</div>')
ad_html = f'<aside class="ad" aria-label="Advertisement"><p class="label">Advertisement</p>{ad_inner}</aside>'

# ---------- sections ----------
L, L2 = ed["lead"], ed.get("lead_second")
second_html = f'<div class="second"><h3>{link(L2)}</h3>{meta(L2)}</div>' if L2 else ""
lead_html = f'''<section class="topbox" aria-labelledby="lead">
  <p class="banner"><span>Today's top stories</span></p>
  <div class="topgrid">
    <div class="texts">
      <h2 id="lead">{link(L)}</h2>
      {dek(L)}
      {meta(L)}
      {second_html}
    </div>
    <div class="imgcol">{figure(L["image"], "ar-lead", 1100)}</div>
  </div>
  <p class="foot">More from West Wicklow below.</p>
</section>'''

ids = ["environment", "council"]
rows_html = ""
for i, r in enumerate(ed.get("rows") or []):
    rid = ids[i] if i < len(ids) else f"story-{i}"
    rows_html += f'''<section class="row" id="{rid}" aria-labelledby="{rid}-h">
  <div><p class="kicker">{e(r["kicker"])}</p><h3 id="{rid}-h">{link(r)}</h3>{dek(r)}{meta(r)}</div>
  {figure(r["image"], "ar-row", 800)}
</section>'''

F = ed.get("feature")
feature_html = "" if not F else f'''<article class="feature" id="blessington">
  {figure(F["image"], "ar-feature", 800)}
  <p class="kicker" style="margin-top:12px">{e(F["kicker"])}</p>
  <h3 style="margin-top:0">{link(F)}</h3>
  {dek(F)}
  {meta(F)}
</article>'''

pair_html = '<div class="pair">' + "".join(
    f'''<article>{figure(p["image"], "ar-small", 600, caption=False)}<p class="kicker" style="margin-top:8px">{e(p["kicker"])}</p><h4>{link(p)}</h4>{meta(p)}</article>'''
    for p in (ed.get("pair") or [])) + "</div>"

B = ed.get("band_story")
travel = "".join(f'<li><a href="{e(t["url"])}" rel="noopener">{e(t["label"])}</a></li>' for t in ed["travel_links"])
band_html = f'''<section class="band" id="travel" aria-label="More">
  {f'<div><p class="kicker">{e(B["kicker"])}</p><h3>{link(B)}</h3>{dek(B)}{meta(B)}</div>' if B else ""}
  <div><p class="kicker">Check before you travel</p><ul>{travel}</ul></div>
  <div><p class="kicker">About this bulletin</p><p class="dek" style="margin-top:0">Each morning we gather the local stories that matter to Blessington and County Wicklow, with a link to every original source.</p></div>
</section>'''

stage_bar = '<div class="stage">Private test edition · not published</div>' if site.get("staging") else ""
robots = '<meta name="robots" content="noindex, nofollow">' if site.get("staging") else '<meta name="robots" content="index, follow">'
favicon = "data:image/svg+xml," + "%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'%3E%3Crect width='64' height='64' rx='10' fill='%230b6b73'/%3E%3Ctext x='32' y='45' font-family='Georgia,serif' font-weight='900' font-size='38' text-anchor='middle' fill='white'%3EW%3C/text%3E%3C/svg%3E"
css = rd("src", "style.css") + "\n" + rd("src", "extra.css")

page = f'''<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(site["name"])}</title>
<meta name="description" content="{e(site["description"])}">
{robots}
<meta property="og:title" content="{e(site["name"])}">
<meta property="og:description" content="{e(site["description"])}">
<meta property="og:type" content="website">
<link rel="icon" href="{favicon}">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Playfair+Display:wght@800;900&family=Source+Serif+4:opsz,wght@8..60,400;8..60,600;8..60,700&family=Libre+Franklin:wght@400;600;700&display=swap" rel="stylesheet">
<style>
{css}
</style>
</head>
<body>
{stage_bar}
<div class="page">
  <div class="util">
    <div class="datebox"><span class="date">{e(edn["date_label"])}</span>{weather_html}</div>
    <span class="free">Free to read · No sign-up</span>
  </div>
  <header class="mast">
    <h1>{e(site["name"])}</h1>
    <p>{e(site["tagline"])}</p>
  </header>
  <nav class="sections" aria-label="Sections">
    <a href="#top">Top stories</a><a href="#blessington">Blessington</a><a href="#environment">Environment</a><a href="#council">Council</a><a href="#travel">Travel</a>
  </nav>
  <div class="front" id="top">
    <div class="main-col">
      {lead_html}
      {rows_html}
    </div>
    <aside class="side-col" aria-label="More stories">
      {feature_html}
      {pair_html}
      {ad_html}
    </aside>
  </div>
  {band_html}
  <footer>
    <p>Summaries are written from public sources. Read the original for full details.</p>
    <p>An independent local bulletin. Not an official publication of Wicklow County Council. Edition: {e(edn["date_label"])}.</p>
  </footer>
</div>
</body>
</html>
'''
# remove photos from earlier editions that this page no longer uses
pdir = os.path.join(DIST, "photos")
if os.path.isdir(pdir):
    for f in os.listdir(pdir):
        if f not in USED_PHOTOS:
            os.remove(os.path.join(pdir, f))
out = os.path.join(DIST, "index.html")
os.makedirs(os.path.dirname(out), exist_ok=True)
with open(out, "w", encoding="utf-8") as f:
    f.write(page)
print("built", out, f"{len(page)//1024} KB")

# vercel.json: static dist/, no build step; X-Robots-Tag noindex only while site.staging is true
vercel = {
    "$schema": "https://openapi.vercel.sh/vercel.json",
    "buildCommand": "",
    "installCommand": "",
    "framework": None,
    "outputDirectory": "dist",
}
if site.get("staging"):
    vercel["headers"] = [{"source": "/(.*)", "headers": [{"key": "X-Robots-Tag", "value": "noindex, nofollow"}]}]
with open(os.path.join(ROOT, "vercel.json"), "w", encoding="utf-8") as f:
    json.dump(vercel, f, indent=2)
    f.write(chr(10))
