"""Usage statistics of the site, kept by the site server itself in a local SQLite database. No third-party service.

Written by server/serve.py:
  - `hits`: one row per page shown (HTML pages only): date, page, referring domain (other sites only), coarse
    device (mobile, tablet, desktop, bot), browser family, country given by the proxy (`CF-IPCountry`), visitor key;
  - `gate`: views of the password page, successes, failures, lockouts;
  - `events`: feature events sent by the pages (`POST /collect/event`), name and a few short properties from a
    fixed list (EVENTS); never a photo, a word, a fingerprint, a code or anything typed.

Visits of the operator are not recorded; only their number per day is kept (`excluded`). They are recognised by the
exclusion cookie that the secret URL /_x/<token> sets (token in USAGE_EXCLUDE), by an address listed in
USAGE_EXCLUDED_ADDRESSES, or by the absence of a visitor address (direct requests to the server).

Visitor key: sha256 of (daily salt, address, user agent), 16 hex characters. The salt is random, kept in
`USAGE_SALT` for the current day only and replaced the next day: keys of two days cannot be linked, and the address
cannot be recovered. No address, user agent or full referrer is stored.

Retention: raw rows 90 days (RAW_DAYS); older days are folded into `daily` (counts and distinct visitors per day,
kind and key), then deleted. `fold()` runs at most once a day, from the first write of the day.

    python -m server.usage fold        # fold now (also done by the server)
    python -m server.usage summary     # JSON summary
    python -m server.usage export      # write the summaries to USAGE_EXPORT (when set)
"""
import datetime
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import settings  # noqa: E402

settings.load()
VAR = Path(__file__).resolve().parent.parent / "var"
DB = Path(os.environ.get("USAGE_DB") or VAR / "usage.db")
SALT_FILE = Path(os.environ.get("USAGE_SALT") or VAR / "salt.json")
EXCLUDE_FILE = Path(os.environ.get("USAGE_EXCLUDE") or VAR / "exclude.json")
EXCLUDE_COOKIE = "nx"
EXCLUDED_FILE = Path(os.environ.get("USAGE_EXCLUDED_ADDRESSES") or VAR / "excluded_addresses")
EXPORT = Path(os.environ["USAGE_EXPORT"]) if os.environ.get("USAGE_EXPORT") else None
EXPORT_EVERY = 60          # seconds between two exports, at most
WINDOWS = (1, 7, 30, 90)   # days
RAW_DAYS = 90
OWN = ("hallerseed.org",)

# Feature events: name -> allowed property names. Values: short tokens or numbers only (clean()).
EVENTS = {
    # emulator ready (pi, esp32), loading time in ms; Pi: ms from the start of its worker to Pyodide ready, packages
    # loaded, SeedSigner imported
    "emu_loaded": ("device", "ms", "pyodide_ms", "packages_ms", "imports_ms"),
    # reason from the fixed list of emu/emulator.js (network, import, memory, crash…), loading stage, class name of
    # the error (TypeError, MemoryError…): never the text of the error
    "emu_error": ("device", "reason", "stage", "error"),
    "page_chosen": ("device", "page"),           # test page of the library chosen in Demo (library id)
    "photo_opened": ("device",),                 # photo file opened in Demo (the photo is never sent here)
    "camera_used": ("device",),
    "share_choice": ("choice",),                 # share, keep
    "share_sent": ("ok",),
    "reading_started": ("device", "source"),     # source: library, photo, camera
    "reading_result": ("device", "status", "confidence"),   # verified, not_verified, no_seed; high/medium/low
    "review_started": ("device",),
    "review_done": ("device",),
    "speed_toggle": ("on",),
    "device_tab": ("device",),
    "library_filter": ("filter", "value"),
    "library_page": ("page",),                   # detail of a library page opened
    "library_try": ("device", "page"),
    "generate": ("words",),
    "generate_print": ("words",),
    "contribute_seed": ("words",),
    "contribute_sent": ("ok",),
    "contribute_error": (),
    "menu_open": (),
    "outbound": ("target",),                     # github, spec, ... (fixed names, not URLs)
}
TOKEN = re.compile(r"[A-Za-z0-9_.:-]{1,40}")
PAGE = re.compile(r"/[A-Za-z0-9_.\-/]{0,80}")
_state = {"day": None, "salt": None, "folded": None, "excluded": set(), "exported": 0.0}

SCHEMA = """
CREATE TABLE IF NOT EXISTS hits (ts INTEGER, day TEXT, page TEXT, ref TEXT, device TEXT, browser TEXT, country TEXT,
                                 visitor TEXT, operator INTEGER);
CREATE TABLE IF NOT EXISTS gate (ts INTEGER, day TEXT, kind TEXT, device TEXT, country TEXT, visitor TEXT,
                                 operator INTEGER);
CREATE TABLE IF NOT EXISTS events (ts INTEGER, day TEXT, name TEXT, props TEXT, page TEXT, device TEXT,
                                   country TEXT, visitor TEXT, operator INTEGER);
CREATE TABLE IF NOT EXISTS excluded (day TEXT PRIMARY KEY, n INTEGER);
CREATE TABLE IF NOT EXISTS daily (day TEXT, kind TEXT, key TEXT, n INTEGER, visitors INTEGER,
                                  PRIMARY KEY (day, kind, key));
CREATE INDEX IF NOT EXISTS hits_day ON hits(day);
CREATE INDEX IF NOT EXISTS gate_day ON gate(day);
CREATE INDEX IF NOT EXISTS events_day ON events(day);
"""


def connect(path: Path | None = None, ro: bool = False) -> sqlite3.Connection:
    p = Path(path or DB)
    if ro:
        return sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=5)
    p.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(p, timeout=5, isolation_level=None, check_same_thread=False)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript(SCHEMA)
    return db


_db: sqlite3.Connection | None = None
_lock = threading.Lock()   # one connection shared by the event loop and the thread pool of the server


def _conn() -> sqlite3.Connection:
    global _db
    if _db is None:
        _db = connect()
    return _db


def today() -> str:
    return datetime.date.today().isoformat()


def salt() -> str:
    d = today()
    if _state["day"] == d and _state["salt"]:
        return _state["salt"]
    s = None
    try:
        j = json.loads(SALT_FILE.read_text())
        s = j["salt"] if j.get("day") == d else None
    except (OSError, ValueError, KeyError):
        pass
    if s is None:
        s = secrets.token_hex(16)
        SALT_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = SALT_FILE.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump({"day": d, "salt": s}, fh)
        os.replace(tmp, SALT_FILE)
    _state["day"], _state["salt"] = d, s
    return s


def visitor(ip: str, ua: str) -> str:
    return hashlib.sha256(f"{salt()}|{ip}|{ua}".encode()).hexdigest()[:16]


def excluded_address(ip: str) -> int:
    """1 for a request without a visitor address (direct requests to the server) or from an address listed in
    EXCLUDED_FILE (one per line; the file is read again when it changes)."""
    try:
        st = EXCLUDED_FILE.stat().st_mtime
        if st != _state.get("excluded_mtime"):
            _state["excluded"] = {l.strip() for l in EXCLUDED_FILE.read_text().splitlines() if l.strip()}
            _state["excluded_mtime"] = st
    except OSError:
        _state["excluded"] = set()
    return int(ip in ("127.0.0.1", "::1", "") or ip in _state["excluded"])


def device(ua: str) -> str:
    u = ua or ""
    if not u or re.search(r"bot|crawl|spider|slurp|curl|wget|python|httpx|go-http|headless|preview|facebookexternal",
                          u, re.I):
        return "bot"
    if re.search(r"iPad|Tablet", u):
        return "tablet"
    if re.search(r"Mobi|Android|iPhone", u):
        return "mobile"
    return "desktop"


def browser(ua: str) -> str:
    u = ua or ""
    for pat, name in ((r"Edg/", "Edge"), (r"OPR/|Opera", "Opera"), (r"SamsungBrowser", "Samsung"),
                      (r"Firefox|FxiOS", "Firefox"), (r"Brave", "Brave"), (r"CriOS|Chrome|Chromium", "Chrome"),
                      (r"Safari", "Safari")):
        if re.search(pat, u):
            return name
    return "other"


def ref_domain(ref: str) -> str:
    host = (urlsplit(ref or "").hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if not host or any(host == o or host.endswith("." + o) for o in OWN):
        return ""
    return host[:60]


def exclude_secret() -> dict:
    """Token of the secret exclusion URL and key of the exclusion cookie (created on first use, 0600)."""
    try:
        return json.loads(EXCLUDE_FILE.read_text())
    except (OSError, ValueError):
        d = {"token": secrets.token_urlsafe(24), "key": secrets.token_hex(32)}
        EXCLUDE_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(EXCLUDE_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(d, fh)
        return d


def exclude_cookie_value() -> str:
    return hashlib.sha256(("exclude|" + exclude_secret()["key"]).encode()).hexdigest()[:32]


def is_excluded(headers, ip: str) -> bool:
    """Requests of the operator: from an excluded address (excluded_address), or from a browser holding the exclusion
    cookie (secret URL /_x/<token>)."""
    if excluded_address(ip):
        return True
    m = re.search(rf"(?:^|;\s*){EXCLUDE_COOKIE}=([0-9a-f]{{32}})", headers.get("cookie", "") or "")
    return bool(m) and hmac.compare_digest(m[1], exclude_cookie_value())


def _count_excluded() -> None:
    _write("INSERT INTO excluded VALUES (?, 1) ON CONFLICT(day) DO UPDATE SET n = n + 1", (today(),))


def _ctx(headers, ip: str) -> tuple:
    ua = headers.get("user-agent", "")
    country = (headers.get("cf-ipcountry") or "")[:2].upper()
    return device(ua), country if re.fullmatch(r"[A-Z]{2}", country) else "", visitor(ip, ua), excluded_address(ip)


def _write(sql: str, row: tuple) -> None:
    try:
        with _lock:
            db = _conn()
            db.execute(sql, row)
            if _state["folded"] != today():
                _state["folded"] = today()
                fold(db)
        if time.time() - _state["exported"] > EXPORT_EVERY:
            _state["exported"] = time.time()
            threading.Thread(target=export, daemon=True).start()
    except sqlite3.Error as e:   # statistics never break the site
        print(f"usage: {e}", file=sys.stderr)


def page_view(path: str, headers, ip: str) -> None:
    if is_excluded(headers, ip):
        return _count_excluded()
    dev, country, vis, op = _ctx(headers, ip)
    page = path if PAGE.fullmatch(path) else "/?"
    _write("INSERT INTO hits VALUES (?,?,?,?,?,?,?,?,?)",
           (int(time.time()), today(), page, ref_domain(headers.get("referer", "")), dev,
            browser(headers.get("user-agent", "")), country, vis, op))


def gate_event(kind: str, headers, ip: str) -> None:
    if is_excluded(headers, ip):
        return _count_excluded()
    dev, country, vis, op = _ctx(headers, ip)
    _write("INSERT INTO gate VALUES (?,?,?,?,?,?,?)", (int(time.time()), today(), kind, dev, country, vis, op))


def clean(name: str, props) -> dict | None:
    if name not in EVENTS:
        return None
    out = {}
    for k in EVENTS[name]:
        v = (props or {}).get(k) if isinstance(props, dict) else None
        if isinstance(v, bool):
            out[k] = int(v)
        elif isinstance(v, (int, float)) and abs(v) < 10 ** 9:
            out[k] = round(v)
        elif isinstance(v, str) and TOKEN.fullmatch(v):
            out[k] = v
    return out


def events(batch, headers, ip: str) -> int:
    """Stores up to 50 valid events of a batch [{"e": name, "p": {..}, "page": "/demo.html"}]; returns the count."""
    if not isinstance(batch, list):
        return 0
    if is_excluded(headers, ip):
        _count_excluded()
        return 0
    dev, country, vis, op = _ctx(headers, ip)
    n = 0
    for ev in batch[:50]:
        if not isinstance(ev, dict):
            continue
        props = clean(str(ev.get("e", "")), ev.get("p"))
        if props is None:
            continue
        page = ev.get("page") if isinstance(ev.get("page"), str) and PAGE.fullmatch(ev.get("page")) else ""
        _write("INSERT INTO events VALUES (?,?,?,?,?,?,?,?,?)",
               (int(time.time()), today(), ev["e"], json.dumps(props, separators=(",", ":")), page, dev, country,
                vis, op))
        n += 1
    return n


def fold(db: sqlite3.Connection, keep_days: int = RAW_DAYS) -> int:
    """Folds raw rows older than keep_days into `daily`, then deletes them. Returns the number of days folded."""
    limit = (datetime.date.today() - datetime.timedelta(days=keep_days)).isoformat()
    days = [r[0] for r in db.execute(
        "SELECT day FROM hits WHERE day < ? UNION SELECT day FROM gate WHERE day < ? "
        "UNION SELECT day FROM events WHERE day < ?", (limit, limit, limit))]
    for d in days:
        db.execute("BEGIN")
        for kind, sql in (
                ("page", "SELECT page, count(*), count(DISTINCT visitor) FROM hits WHERE day=? AND operator=0 "
                         "AND device!='bot' GROUP BY page"),
                ("all", "SELECT 'all', count(*), count(DISTINCT visitor) FROM hits WHERE day=? AND operator=0 "
                        "AND device!='bot'"),
                ("gate", "SELECT kind, count(*), count(DISTINCT visitor) FROM gate WHERE day=? AND operator=0 GROUP BY kind"),
                ("event", "SELECT name, count(*), count(DISTINCT visitor) FROM events WHERE day=? AND operator=0 "
                          "GROUP BY name")):
            for key, n, v in db.execute(sql, (d,)).fetchall():
                if n:
                    db.execute("INSERT OR REPLACE INTO daily VALUES (?,?,?,?,?)", (d, kind, key, n, v))
        for t in ("hits", "gate", "events"):
            db.execute(f"DELETE FROM {t} WHERE day=?", (d,))
        db.execute("COMMIT")
    return len(days)


def summary(path: Path | None = None, days: int = 30, include_operator: bool = False) -> dict:
    """Aggregates for the dashboard of the operator. People only: bots and (unless include_operator) the operator apart."""
    p = Path(path or DB)
    if not p.exists():
        return {"generated": datetime.datetime.now().isoformat(timespec="seconds"), "empty": True}
    db = connect(p, ro=True)
    since = (datetime.date.today() - datetime.timedelta(days=days - 1)).isoformat()
    h = (" AND device!='bot'") + ("" if include_operator else " AND operator=0")   # events and gate: people only
    q = lambda sql, *a: db.execute(sql, a).fetchall()  # noqa: E731
    people = f"day>=?{h}"
    per_day = {d: {"day": d, "views": 0, "visitors": 0, "gate_ok": 0, "gate_fail": 0, "readings": 0}
               for d in ((datetime.date.today() - datetime.timedelta(days=i)).isoformat() for i in range(days - 1, -1, -1))}
    for d, n, v in q(f"SELECT day, count(*), count(DISTINCT visitor) FROM hits WHERE {people} GROUP BY day", since):
        per_day[d].update(views=n, visitors=v)
    for d, k, n in q(f"SELECT day, kind, count(*) FROM gate WHERE day>=?{h} GROUP BY day, kind", since):
        if k in ("ok", "fail"):
            per_day[d]["gate_" + k] = n
    for d, n in q(f"SELECT day, count(*) FROM events WHERE day>=? AND name='reading_started'{h} GROUP BY day", since):
        per_day[d]["readings"] = n
    total = q(f"SELECT count(*), count(DISTINCT visitor) FROM hits WHERE {people}", since)[0]
    pages = [{"page": p_, "views": n, "visitors": v} for p_, n, v in
             q(f"SELECT page, count(*), count(DISTINCT visitor) FROM hits WHERE {people} GROUP BY page "
               "ORDER BY 2 DESC LIMIT 30", since)]
    refs = [{"ref": r, "views": n} for r, n in
            q(f"SELECT ref, count(*) FROM hits WHERE {people} AND ref!='' GROUP BY ref ORDER BY 2 DESC LIMIT 20",
              since)]
    devices = [{"key": k, "visitors": v} for k, v in
               q(f"SELECT device, count(DISTINCT visitor) FROM hits WHERE {people} GROUP BY device ORDER BY 2 DESC",
                 since)]
    browsers = [{"key": k, "visitors": v} for k, v in
                q(f"SELECT browser, count(DISTINCT visitor) FROM hits WHERE {people} GROUP BY browser "
                  "ORDER BY 2 DESC", since)]
    countries = [{"code": k or "??", "visitors": v} for k, v in
                 q(f"SELECT country, count(DISTINCT visitor) FROM hits WHERE {people} GROUP BY country "
                   "ORDER BY 2 DESC LIMIT 20", since)]
    gate = {k: {"n": n, "visitors": v} for k, n, v in
            q(f"SELECT kind, count(*), count(DISTINCT visitor) FROM gate WHERE day>=?{h} GROUP BY kind", since)}
    ev = {k: {"n": n, "visitors": v} for k, n, v in
          q(f"SELECT name, count(*), count(DISTINCT visitor) FROM events WHERE day>=?{h} GROUP BY name", since)}

    def props(name: str, key: str) -> list[dict]:
        rows = q(f"SELECT json_extract(props, '$.{key}'), count(*) FROM events WHERE day>=? AND name=?{h} "
                 "GROUP BY 1 ORDER BY 2 DESC LIMIT 20", since, name)
        return [{"key": str(k) if k is not None else "—", "n": n} for k, n in rows]

    def visitors_with(name: str) -> int:
        return q(f"SELECT count(DISTINCT visitor) FROM events WHERE day>=? AND name=?{h}", since, name)[0][0]

    demo_visitors = q(f"SELECT count(DISTINCT visitor) FROM hits WHERE {people} AND page='/demo.html'", since)[0][0]
    chosen = q(f"SELECT count(DISTINCT visitor) FROM events WHERE day>=? AND name IN "
               f"('page_chosen','photo_opened','camera_used'){h}", since)[0][0]
    funnel = [
        {"step": "Demo opened", "visitors": demo_visitors},
        {"step": "Emulator loaded", "visitors": visitors_with("emu_loaded")},
        {"step": "Page, photo or camera", "visitors": chosen},
        {"step": "Reading started", "visitors": visitors_with("reading_started")},
        {"step": "Result shown", "visitors": visitors_with("reading_result")},
        {"step": "Review started", "visitors": visitors_with("review_started")},
        {"step": "Review done", "visitors": visitors_with("review_done")},
    ]
    load = q(f"SELECT json_extract(props,'$.device'), count(*), avg(json_extract(props,'$.ms')) FROM events "
             f"WHERE day>=? AND name='emu_loaded'{h} GROUP BY 1", since)
    older = q("SELECT day, kind, key, n, visitors FROM daily WHERE day>=? ORDER BY day", since)
    # optional table `cloudflare` (day, operator, country, requests, visits, cached, gated): daily totals of the CDN
    # in front of the site, filled by a separate job; absent: no CDN totals
    cf = None
    if q("SELECT count(*) FROM sqlite_master WHERE name='cloudflare'")[0][0]:
        t = q("SELECT coalesce(sum(requests),0), coalesce(sum(visits),0), coalesce(sum(cached),0), "
              "coalesce(sum(gated),0) FROM cloudflare WHERE day>=? AND operator=0", since)[0]
        cf = {"requests": t[0], "visits": t[1], "cached": t[2], "gated": t[3],
              "operator_requests": q("SELECT coalesce(sum(requests),0) FROM cloudflare WHERE day>=? AND operator=1", since)[0][0],
              "per_day": [{"day": d, "requests": r, "visits": v} for d, r, v in
                          q("SELECT day, sum(requests), sum(visits) FROM cloudflare WHERE day>=? AND operator=0 "
                            "GROUP BY day ORDER BY day", since)],
              "countries": [{"code": c or "??", "requests": r, "visits": v} for c, r, v in
                            q("SELECT country, sum(requests), sum(visits) FROM cloudflare WHERE day>=? AND operator=0 "
                              "GROUP BY country ORDER BY 2 DESC LIMIT 15", since)],
              "last_day": q("SELECT max(day) FROM cloudflare")[0][0]}
    return {
        "generated": datetime.datetime.now().isoformat(timespec="seconds"),
        "days": days, "since": since, "include_operator": include_operator,
        "total": {"views": total[0], "visitors": total[1]},
        "per_day": list(per_day.values()), "pages": pages, "referrers": refs, "devices": devices,
        "browsers": browsers, "countries": countries, "gate": gate, "events": ev, "funnel": funnel,
        "results": props("reading_result", "status"), "confidence": props("reading_result", "confidence"),
        "sources": props("reading_started", "source"), "share": props("share_choice", "choice"),
        "test_pages": props("page_chosen", "page"), "filters": props("library_filter", "filter"),
        "outbound": props("outbound", "target"), "generate_words": props("generate", "words"),
        "emulator_load": [{"device": d or "—", "n": n, "avg_ms": round(a or 0)} for d, n, a in load],
        "contributions": {"seed_shown": ev.get("contribute_seed", {}).get("n", 0),
                          "sent": ev.get("contribute_sent", {}).get("n", 0),
                          "errors": ev.get("contribute_error", {}).get("n", 0),
                          "shared_from_demo": ev.get("share_sent", {}).get("n", 0)},
        "operator_views": q("SELECT coalesce(sum(n), 0) FROM excluded WHERE day>=?", since)[0][0],
        "bot_views": q("SELECT count(*) FROM hits WHERE day>=? AND device='bot'", since)[0][0],
        "cloudflare": cf,
        "folded": [{"day": d, "kind": k, "key": key, "n": n, "visitors": v} for d, k, key, n, v in older],
    }


def export(path: Path | None = None) -> Path | None:
    """Writes the summaries of WINDOWS to EXPORT (for a dashboard that does not open the database itself). Atomic
    replacement; errors are printed, never raised. Nothing is written when USAGE_EXPORT is not set."""
    if path is None and EXPORT is None:
        return None
    out = Path(path or EXPORT)
    try:
        data = {"generated": datetime.datetime.now().isoformat(timespec="seconds"),
                "windows": {str(d): summary(days=d) for d in WINDOWS}}
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
        os.replace(tmp, out)
        return out
    except (OSError, sqlite3.Error) as e:
        print(f"usage export: {e}", file=sys.stderr)
        return None


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "summary"
    if cmd == "fold":
        print(fold(connect()))
    elif cmd == "export":
        print(export())
    elif cmd == "summary":
        days = int(sys.argv[2]) if len(sys.argv) > 2 else 30
        print(json.dumps(summary(days=days, include_operator="--operator" in sys.argv), ensure_ascii=False))
    else:
        raise SystemExit(__doc__)
