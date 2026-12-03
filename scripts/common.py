"""Shared helpers: polite HTTP (robots.txt, per-host delay), JSON files, HTML text. Standard library only."""
import gzip, html, json, os, re, ssl, sys, time, urllib.error, urllib.parse, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
UA = "WestWicklowDaily/1.0 (+local news digest; https://github.com/Neexcreative/west-wicklow-daily)"
HOST_DELAY = 1.0
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass  # seconds between requests to the same host

def log(*a):
    print(*a, file=sys.stderr, flush=True)

def load_json(*p, default=None):
    path = os.path.join(ROOT, *p)
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)

def save_json(data, *p):
    path = os.path.join(ROOT, *p)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")

# ---------- robots.txt (supports * and $ wildcards, longest match wins) ----------
_robots = {}

def _robots_rules(origin):
    if origin in _robots:
        return _robots[origin]
    rules = []
    try:
        body, _, _ = _raw_get(origin + "/robots.txt", timeout=10)
        groups, agents, cur, last_was_agent = [], [], [], False
        for line in body.decode("utf-8", "replace").splitlines():
            line = line.split("#", 1)[0].strip()
            if ":" not in line:
                continue
            k, v = [x.strip() for x in line.split(":", 1)]
            k = k.lower()
            if k == "user-agent":
                if not last_was_agent and (agents or cur):
                    groups.append((agents, cur)); agents, cur = [], []
                agents.append(v.lower()); last_was_agent = True
            elif k in ("allow", "disallow"):
                cur.append((k, v)); last_was_agent = False
        groups.append((agents, cur))
        mine = [rule for a, rs in groups if any(x and x != "*" and x in UA.lower() for x in a) for rule in rs]
        rules = mine or [rule for a, rs in groups if "*" in a for rule in rs]
    except urllib.error.HTTPError as ex:
        rules = [("disallow", "/")] if ex.code in (401, 403) else []
    except Exception:
        rules = []
    _robots[origin] = rules
    return rules

def _pat(rule):
    rx = re.escape(rule).replace(r"\*", ".*")
    if rx.endswith(r"\$"):
        rx = rx[:-2] + "$"
    return re.compile(rx)

def allowed(url):
    u = urllib.parse.urlsplit(url)
    path = (u.path or "/") + ("?" + u.query if u.query else "")
    best = None
    for kind, rule in _robots_rules(f"{u.scheme}://{u.netloc}"):
        if not rule:
            continue
        if _pat(rule).match(path):
            if best is None or len(rule) > len(best[1]) or (len(rule) == len(best[1]) and kind == "allow"):
                best = (kind, rule)
    return best is None or best[0] == "allow"

# ---------- HTTP ----------
_last = {}
# Some servers (e.g. garda.ie) do not send their intermediate certificate. Browsers and Windows fetch it
# themselves; Linux runners do not. We add the official DigiCert intermediate (scripts/certs/) to the trust
# store; full verification still applies.
SSL_CTX = ssl.create_default_context()
_extra = os.path.join(os.path.dirname(os.path.abspath(__file__)), "certs", "extra-intermediates.pem")
if os.path.exists(_extra):
    SSL_CTX.load_verify_locations(cafile=_extra)

def _raw_get(url, timeout=15, accept="*/*", max_bytes=2_000_000):
    host = urllib.parse.urlsplit(url).netloc
    wait = HOST_DELAY - (time.time() - _last.get(host, 0))
    if wait > 0:
        time.sleep(wait)
    _last[host] = time.time()
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=timeout, context=SSL_CTX) as r:
        body = r.read(max_bytes)
        if r.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        return body, r.headers, r.geturl()

def get(url, timeout=15, accept="*/*", max_bytes=2_000_000, check_robots=True):
    """Returns (bytes, headers, final_url). Raises PermissionError when robots.txt disallows the URL."""
    if check_robots and not allowed(url):
        raise PermissionError(f"robots.txt disallows {url}")
    return _raw_get(url, timeout=timeout, accept=accept, max_bytes=max_bytes)

def get_json(url, timeout=20):
    body, _, _ = get(url, timeout=timeout, accept="application/json", check_robots=False)
    return json.loads(body.decode("utf-8"))

# ---------- text ----------
def clean(s):
    s = re.sub(r"<[^>]+>", " ", s or "")
    s = html.unescape(s).replace("\xa0", " ")
    return re.sub(r"\s+", " ", s).strip()

_BOILER = re.compile(r"cookie|subscribe|newsletter|all rights reserved|sign up|log in|javascript|advertis", re.I)

def article_text(raw_html, max_chars=1500):
    """Main text of an article page: description + body paragraphs, up to max_chars."""
    h = re.sub(r"<(script|style|noscript|svg|nav|footer|header|aside|form)[\s\S]*?</\1>", " ", raw_html, flags=re.I)
    m = re.search(r"<article[\s\S]*?</article>", h, re.I)
    scope = m.group(0) if m and len(m.group(0)) > 1500 else h
    paras = [clean(p) for p in re.findall(r"<p[^>]*>([\s\S]*?)</p>", scope, re.I)]
    paras = [p for p in paras if len(p) > 60 and not _BOILER.search(p)]
    out = ""
    for p in paras:
        if out and len(out) + len(p) + 1 > max_chars:
            break
        out += (" " if out else "") + p
    if not out:
        d = meta(raw_html, "og:description") or meta(raw_html, "description")
        out = d or ""
    return out[:max_chars].strip()

def meta(raw_html, name):
    for pat in (
        rf'<meta[^>]+(?:property|name|itemprop)=["\']{re.escape(name)}["\'][^>]*content=["\']([^"\']+)["\']',
        rf'<meta[^>]+content=["\']([^"\']+)["\'][^>]*(?:property|name|itemprop)=["\']{re.escape(name)}["\']',
    ):
        m = re.search(pat, raw_html, re.I)
        if m:
            return clean(m.group(1))
    return ""
