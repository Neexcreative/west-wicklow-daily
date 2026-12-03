# West Wicklow Daily

Static morning news bulletin for Blessington and County Wicklow. Zero running cost: GitHub Actions (free minutes), the free Gemini API tier, Open-Meteo, Wikimedia Commons and a static site on Vercel. Python standard library only.

## Daily pipeline (`.github/workflows/daily.yml`, 06:15 UTC + manual run)
1. `scripts/collect.py` reads `data/sources.json`, keeps items that match the keywords and were published in the last 48 hours (older items, up to 6 days, only top up when fewer than 8 are found), removes duplicates and fetches a short excerpt (max 1,500 characters) of each article, respecting robots.txt and waiting 1 s between requests to a host. Output: `data/candidates.json` (not committed: it holds source text).
2. `scripts/summarize.py` sends only those excerpts to Gemini (free tier, `GEMINI_API_KEY`, no web search, strict JSON, model fallback, waits and retries on 429/503). It picks the stories, writes 1–3 sentence summaries in its own words and an `image.query`. URL, source and date always come from the collected item. If every model fails, a no-AI fallback publishes titles with source, date and link, without summaries.
3. `scripts/fetch_weather.py` writes the current temperature for Blessington into `weather.now`.
4. `scripts/fetch_images.py` finds free-licensed photos on Wikimedia Commons (CC0, public domain, CC BY, CC BY-SA only; no people, logos, maps or documents), saves ~1200 px copies to `assets/photos/` with author, licence and source page. Otherwise the illustration stays. Cache: `data/image_cache.json`.
5. `scripts/validate.py` checks every story (source, url, date within 7 days, photo credits) and that every number, euro amount and date in a summary appears in the source excerpt; unconfirmed summaries are removed. Fewer than 3 stories = the run fails, nothing is pushed and an issue is opened.
6. `build.py` writes `dist/index.html`, copies photos to `dist/photos/` and writes `vercel.json`.

Run it locally (PowerShell):
```
$env:GEMINI_API_KEY = "..."   # optional; without it the no-AI fallback is used
python scripts/collect.py; python scripts/summarize.py; python scripts/fetch_weather.py; python scripts/fetch_images.py; python scripts/validate.py; python build.py
python -m http.server 8765 --directory dist
```

## Sources
Working sources are in `data/sources.json` → `sources`. Sources that failed testing are under `disabled` with the reason (TheJournal.ie: robots.txt blocks feeds; wicklow.ie: bot challenge, not bypassed; Wicklow People / Wicklow Live: no feed). Move one back when it works.

## Layout slots in edition.json
`lead` (+ `lead_second`), `rows` (stories with image), `feature` (side column), `pair` (two small cards), `band_story`, `travel_links`. Each story: `title`, `url`, `source`, `date_label`, `summary`, `kicker`, `image` (`query`, `alt`, `illustration`, and when found `photo`, `credit`, `license`, `source_url`).

## Site settings (`site` in edition.json)
- `staging: true` shows the "Private test edition" bar, adds `noindex` and makes `build.py` write the `X-Robots-Tag: noindex` header into `vercel.json`. Set it to `false` to go live.
- `inline_photos: false` (default) serves photos from `dist/photos/` with relative paths; `true` embeds them as base64 (needs Pillow for resizing).
- `allow_remote_images: false`: hotlinked images are off; photos are downloaded and served from the site.

## Hosting
`dist/` is committed and served as is by Vercel (`vercel.json`: `outputDirectory: dist`, no build step).

## Advertising
The side-column slot is 300 x 250. When a space is sold, edit `data/ads.json`: set `sidebar.active` to `true` and fill `image`, `link`, `alt`, `advertiser`. Ads are marked "Advertisement" and linked with `rel="sponsored"`. Set `house.contact` to a link so the house ad becomes clickable.

## Before going live / selling ads
- **Weather licence:** the free Open-Meteo API is for **non-commercial use only**. Before selling ads, switch to a commercial Open-Meteo plan or to Met Éireann open data (CC BY 4.0, with attribution "Met Éireann").
- Photos: only your own photos or free-licensed images, always with author and licence in the caption (the pipeline does this). Never copy photos from news sites.
- Add a privacy notice and a corrections/contact line.
