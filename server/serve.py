"""Site server of hallerseed.org.

Serves the assembled static site (output of site/build.py, `SITE_DIST`) with the isolation headers that the
emulators need (COOP same-origin, COEP require-corp: WebAssembly threads), and relays the contribution and deletion
routes, under `/collect/`, to the contribution server (`SITE_COLLECT`, `python -m collect`). Nothing else is relayed.
No access log.

The server is meant to run behind a proxy that gives the visitor address in `CF-Connecting-IP` (Cloudflare does),
on a local address that only the proxy reaches. Without that header, the address of the connection is used. The
address is passed on to the contribution server in the same header, for its hourly limits, and is never stored
(server/usage.py keeps a salted daily key only).

Optional password gate, active unless `SITE_GATE=off`: without a valid session cookie, every route answers with a
neutral password page (HTML, status 401) or a plain 401 (relay routes); only `/robots.txt` (disallow all), the POST
of the form, `/pub/` and the statistics opt-out URL `/_x/<token>` are open. With `SITE_GATE=off` the site is public and `/robots.txt` allows indexing. One
shared password, stored as a scrypt hash in `GATE_FILE` with the key that signs the session cookies (HttpOnly,
Secure, SameSite=Lax, 30 days). Attempts are limited per visitor address. Passwords are compared in lower case.
Setting a new password renews the key: every session is invalidated at once (the file is read on every request).

`/pub/` serves `DIST/pub/`: public third-party files only (the Pyodide distribution of the Pi emulator, each file
listed with its SHA-256 in site/emu/public_files.json, enforced by site/emu/assembler.py and site/check.py), under a
directory named after the digest of its contents. Answers are `Cache-Control: public, max-age=31536000, immutable`,
without cookie, so that a CDN can keep them near the visitor; unknown paths get a 404 that is never stored.

Plain-HTTP requests relayed by a proxy (`X-Forwarded-Proto: http`) are redirected to HTTPS on `SITE_HOST`, and
every answer carries HSTS.

    python -m server [--config FILE] [--port 8825]
    python -m server [--config FILE] set-password < file    # password on stdin
    python -m server [--config FILE] set-password --generate  # prints a new password
"""
import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import uvicorn

import settings

settings.load()

from . import usage  # noqa: E402
from starlette.applications import Starlette  # noqa: E402
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import FileResponse, RedirectResponse, Response
from starlette.routing import Route

REPO = Path(__file__).resolve().parent.parent
DIST = Path(os.environ.get("SITE_DIST") or REPO / "var" / "dist").resolve()
COLLECT = os.environ.get("SITE_COLLECT", "http://127.0.0.1:8826").rstrip("/")
COLLECT_PATH = re.compile(r"(api/contribute/(consent|seed|photo|open-photo)|delete/[A-Za-z0-9_-]{8,64})")
COLLECT_MAX = 32_505_856  # 31 MiB, above the 30 MB accepted by the contribution server
FILE_PATH = re.compile(r"[A-Za-z0-9_.\-/]{0,300}")
PUB = DIST / "pub"
PUB_PATH = re.compile(r"pyodide-[0-9a-f]{16}/[A-Za-z0-9_][A-Za-z0-9_.\-]{0,200}\.(?:mjs|wasm|zip|json|whl)")

HEADERS = {"Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Embedder-Policy": "require-corp",
           "Cross-Origin-Resource-Policy": "same-origin", "X-Content-Type-Options": "nosniff",
           "Referrer-Policy": "no-referrer", "Cache-Control": "no-cache"}
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".mjs": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".json": "application/json",
         ".wasm": "application/wasm", ".svg": "image/svg+xml", ".png": "image/png", ".jpg": "image/jpeg",
         ".jpeg": "image/jpeg", ".webp": "image/webp", ".ico": "image/x-icon", ".pdf": "application/pdf",
         ".txt": "text/plain; charset=utf-8", ".py": "text/plain; charset=utf-8", ".zip": "application/zip",
         ".whl": "application/octet-stream", ".tar": "application/x-tar", ".gz": "application/gzip",
         ".data": "application/octet-stream"}


PUB_HEADERS = {"Cross-Origin-Opener-Policy": "same-origin", "Cross-Origin-Embedder-Policy": "require-corp",
               "Cross-Origin-Resource-Policy": "same-origin", "X-Content-Type-Options": "nosniff",
               "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex, nofollow",
               "Cache-Control": "public, max-age=31536000, immutable"}
PUB_404 = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "X-Robots-Tag": "noindex, nofollow"}


GATE_ON = os.environ.get("SITE_GATE", "on") != "off"
SITE_HOST = os.environ.get("SITE_HOST", "hallerseed.org").lower()
GATE_FILE = Path(os.environ.get("GATE_FILE") or REPO / "var" / "gate.json")
COOKIE = "s"
SESSION_DAYS = 30
TRIES = 8              # failed attempts per address and window
TRIES_WINDOW = 900     # seconds
ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"   # no 0/o, 1/l
_fails: dict[str, list[float]] = {}

GATE_HEADERS = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store, private",
                "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; "
                                           "frame-ancestors 'none'; base-uri 'none'"}
PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow"><title>Password</title><link rel="icon" href="data:,">
<style>body{font:16px/1.4 system-ui,sans-serif;margin:0;min-height:100vh;display:flex;align-items:center;
justify-content:center;background:#fff;color:#222}form{display:flex;flex-direction:column;gap:10px;width:260px}
input,button{font:inherit;padding:10px;border:1px solid #bbb;border-radius:6px}button{background:#222;color:#fff;
border-color:#222;cursor:pointer}p{margin:0;color:#a00;font-size:14px}</style></head>
<body><form method="post" action="/__password"><input type="hidden" name="next" value="{next}">
<input type="password" name="password" aria-label="Password" placeholder="Password" autocomplete="current-password"
required autofocus><button type="submit">Enter</button>{msg}</form></body></html>
"""


def gate_load() -> dict | None:
    try:
        g = json.loads(GATE_FILE.read_text())
        return g if g.get("hash") and g.get("salt") and g.get("key") else None
    except (OSError, ValueError):
        return None


def _scrypt(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)


def set_password(password: str) -> None:
    salt = secrets.token_bytes(16)
    g = {"salt": salt.hex(), "hash": _scrypt(password, salt).hex(), "key": secrets.token_hex(32),
         "set": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    GATE_FILE.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = GATE_FILE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        json.dump(g, fh)
    os.replace(tmp, GATE_FILE)


def _sign(key: str, msg: str) -> str:
    return base64.urlsafe_b64encode(hmac.new(bytes.fromhex(key), msg.encode(), hashlib.sha256).digest()).decode().rstrip("=")


def session_ok(request: Request, g: dict | None) -> bool:
    if g is None:
        return False
    v = request.cookies.get(COOKIE, "")
    exp, _, sig = v.partition(".")
    if not exp.isdigit() or int(exp) < time.time():
        return False
    return hmac.compare_digest(sig, _sign(g["key"], exp))


def _client(request: Request) -> str:
    return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "")


def _safe_next(n: str) -> str:
    return n if re.fullmatch(r"/[A-Za-z0-9_.\-/?=&%]{0,300}", n or "") and not n.startswith("//") else "/"


def password_page(next_path: str, msg: str = "", status: int = 401) -> Response:
    esc = next_path.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
    body = PAGE.replace("{next}", esc).replace("{msg}", f"<p>{msg}</p>" if msg else "")
    return Response(body, status_code=status, media_type="text/html; charset=utf-8", headers=GATE_HEADERS)


async def password_post(request: Request) -> Response:
    ip, now = _client(request), time.time()
    recent = [t for t in _fails.get(ip, []) if now - t < TRIES_WINDOW]
    _fails[ip] = recent
    form = await request.form()
    nxt = _safe_next(str(form.get("next") or "/"))
    if len(recent) >= TRIES:
        usage.gate_event("locked", request.headers, ip)
        return password_page(nxt, "Too many attempts. Try again later.", 429)
    g = gate_load()
    pw = str(form.get("password") or "")[:200].strip().lower()
    ok = g is not None and hmac.compare_digest(_scrypt(pw, bytes.fromhex(g["salt"])), bytes.fromhex(g["hash"]))
    if not ok:
        recent.append(now)
        if len(_fails) > 10000:
            _fails.clear()
        usage.gate_event("fail", request.headers, ip)
        return password_page(nxt, "Wrong password.")
    usage.gate_event("ok", request.headers, ip)
    _fails.pop(ip, None)
    exp = str(int(now) + SESSION_DAYS * 86400)
    r = RedirectResponse(nxt, status_code=303, headers={"Cache-Control": "no-store, private"})
    r.set_cookie(COOKIE, f"{exp}.{_sign(g['key'], exp)}", max_age=SESSION_DAYS * 86400, path="/", secure=True,
                 httponly=True, samesite="lax")
    return r


async def robots(request: Request) -> Response:
    if not GATE_ON:
        return Response("User-agent: *\nAllow: /\n", media_type="text/plain", headers={"Cache-Control": "no-cache"})
    return Response("User-agent: *\nDisallow: /\n", media_type="text/plain", headers=GATE_HEADERS)


class HttpsOnly:
    """Middleware: plain-HTTP requests relayed by the proxy get a 301 to HTTPS; every response carries HSTS.

    The proxy sets `X-Forwarded-Proto` to the scheme the visitor used; local requests carry no such header and pass
    unchanged.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope.get("headers", []))
        if headers.get(b"x-forwarded-proto", b"").lower() == b"http":
            host = headers.get(b"host", SITE_HOST.encode()).decode("latin-1")
            if not re.fullmatch(r"(?:[a-z0-9-]+\.)*" + re.escape(SITE_HOST), host.lower()):
                host = SITE_HOST
            q = scope.get("query_string", b"").decode("latin-1")
            url = f"https://{host}{scope['path']}" + (f"?{q}" if q else "")
            resp = Response(status_code=301, headers={"location": url})
            return await resp(scope, receive, send)

        async def send_hsts(message):
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message.get("headers", []),
                                                  (b"strict-transport-security", b"max-age=31536000")]}
            await send(message)
        return await self.app(scope, receive, send_hsts)


class Gate:
    """Middleware: the site answers only to a valid session; everything else gets the password page."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope)
        path = scope["path"]
        if path == "/robots.txt" or (path == "/__password" and scope["method"] == "POST") or path.startswith("/_x/") \
                or path.startswith("/pub/"):
            return await self.app(scope, receive, send)
        if session_ok(request, gate_load()):
            async def send_private(message):
                if message["type"] == "http.response.start":
                    h = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"cache-control"]
                    h.append((b"cache-control", b"private, no-cache"))
                    message = {**message, "headers": h}
                await send(message)
            return await self.app(scope, receive, send_private)
        if path.startswith("/collect/") or scope["method"] not in ("GET", "HEAD"):
            resp = Response("Unauthorized\n", status_code=401, media_type="text/plain", headers=GATE_HEADERS)
        else:
            q = scope.get("query_string", b"").decode("latin-1")
            resp = password_page(_safe_next(path + (f"?{q}" if q else "")))
            if scope["method"] == "GET" and (path == "/" or path.endswith(".html")):
                usage.gate_event("view", request.headers, _client(request))
        await resp(scope, receive, send)


def not_found() -> Response:
    return Response("Not found\n", status_code=404, media_type="text/plain", headers=HEADERS)


def resolve(rel: str) -> Path | None:
    """Path of a file of the site, or None (unknown, hidden, or outside the site)."""
    if not FILE_PATH.fullmatch(rel) or any(p in ("..", ".") or p.startswith(".") for p in rel.split("/") if p):
        return None
    p = DIST / rel
    if p.is_dir():
        p = p / "index.html"
    try:
        p.resolve().relative_to(DIST)
    except ValueError:
        return None
    return p if p.is_file() else None


async def static(request: Request) -> Response:
    path = resolve(request.path_params["rel"])
    if path is None:
        return not_found()
    media = TYPES.get(path.suffix.lower(), "application/octet-stream")
    if request.method == "GET" and path.suffix == ".html" and "/" not in request.path_params["rel"].strip("/"):
        usage.page_view("/" + path.relative_to(DIST).as_posix(), request.headers, _client(request))
    # Revalidation (Cache-Control: no-cache): 304 when the copy of the browser is current. FileResponse sends ETag
    # and Last-Modified but always answers 200; without this, every visit would download the emulators again.
    st = path.stat()
    etag = '"' + hashlib.md5(f"{st.st_mtime}-{st.st_size}".encode(), usedforsecurity=False).hexdigest() + '"'
    inm = request.headers.get("if-none-match")
    if inm and etag in [t.strip().removeprefix("W/") for t in inm.split(",")]:
        return Response(status_code=304, headers={**HEADERS, "etag": etag})
    return FileResponse(path, media_type=media, headers=HEADERS, stat_result=st)


async def public(request: Request) -> Response:
    """Public immutable files (`/pub/`, outside the gate): only names of the form pyodide-<digest>/<file>."""
    rel = request.path_params["rel"]
    p = PUB / rel
    try:
        ok = bool(PUB_PATH.fullmatch(rel)) and p.resolve().relative_to(PUB.resolve()) is not None and p.is_file()
    except ValueError:
        ok = False
    if not ok:
        return Response("Not found\n", status_code=404, media_type="text/plain", headers=PUB_404)
    st = p.stat()
    etag = '"' + hashlib.md5(f"{st.st_mtime}-{st.st_size}".encode(), usedforsecurity=False).hexdigest() + '"'
    inm = request.headers.get("if-none-match")
    if inm and etag in [t.strip().removeprefix("W/") for t in inm.split(",")]:
        return Response(status_code=304, headers={**PUB_HEADERS, "etag": etag})
    return FileResponse(p, media_type=TYPES.get(p.suffix.lower(), "application/octet-stream"), headers=PUB_HEADERS,
                        stat_result=st)


def forward(method: str, rel: str, body: bytes | None, ctype: str | None, client: str | None):
    req = urllib.request.Request(f"{COLLECT}/{rel}", data=body, method=method)
    if ctype:
        req.add_header("Content-Type", ctype)
    if client:
        req.add_header("CF-Connecting-IP", client)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers)
    except OSError:
        return 503, b'{"error": "The server is not available. Please try again later."}', \
            {"Content-Type": "application/json"}


async def collect(request: Request) -> Response:
    rel = request.path_params["rel"]
    if not COLLECT_PATH.fullmatch(rel):
        return not_found()
    body = None
    if request.method == "POST":
        if int(request.headers.get("content-length") or 0) > COLLECT_MAX:
            return Response(b'{"error": "The photo is too large."}', status_code=413, media_type="application/json")
        body = await request.body()
        if len(body) > COLLECT_MAX:
            return Response(b'{"error": "The photo is too large."}', status_code=413, media_type="application/json")
    code, data, hdrs = await run_in_threadpool(forward, request.method, rel, body,
                                               request.headers.get("content-type"), _client(request))
    out = dict(HEADERS)
    for k, v in hdrs.items():
        if k.lower() == "content-type":
            out["Content-Type"] = v
        elif k.lower() == "cache-control":
            out["Cache-Control"] = v
    return Response(data, status_code=code, headers=out)


async def exclude(request: Request) -> Response:
    """Secret URL /_x/<token>: sets the long-lived cookie that leaves this browser out of the usage statistics."""
    token = request.path_params["token"]
    if not hmac.compare_digest(token.encode(), usage.exclude_secret()["token"].encode()):
        return Response("Not found\n", status_code=404, media_type="text/plain", headers=GATE_HEADERS)
    r = Response("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width'>"
                 "<title>OK</title><p style='font:16px system-ui;margin:2em'>This browser is now left out of the "
                 "statistics.</p>", media_type="text/html; charset=utf-8", headers=GATE_HEADERS)
    r.set_cookie(usage.EXCLUDE_COOKIE, usage.exclude_cookie_value(), max_age=10 * 365 * 86400, path="/",
                 secure=True, httponly=True, samesite="lax")
    return r


async def event(request: Request) -> Response:
    """Feature events of the pages (usage.EVENTS), sent in batches by navigator.sendBeacon."""
    if int(request.headers.get("content-length") or 0) > 16384:
        return Response(status_code=413)
    body = await request.body()
    try:
        batch = json.loads(body[:16384] or b"[]")
    except ValueError:
        return Response(status_code=400)
    await run_in_threadpool(usage.events, batch, request.headers, _client(request))
    return Response(status_code=204, headers={"Cache-Control": "no-store"})


site = Starlette(routes=[
    Route("/robots.txt", robots, methods=["GET", "HEAD"]),
    Route("/__password", password_post, methods=["POST"]),
    Route("/_x/{token}", exclude, methods=["GET"]),
    Route("/collect/event", event, methods=["POST"]),
    Route("/collect/{rel:path}", collect, methods=["GET", "POST"]),
    Route("/pub/{rel:path}", public, methods=["GET", "HEAD"]),
    Route("/{rel:path}", static, methods=["GET", "HEAD"]),
])
app = HttpsOnly(Gate(site) if GATE_ON else site)

def main(argv=None):
    argv = settings.strip_config_args(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["set-password"]:
        if "--generate" in argv:
            pw = "-".join("".join(secrets.choice(ALPHABET) for _ in range(4)) for _ in range(3))
            set_password(pw)
            print(pw)
        else:
            pw = sys.stdin.read().strip().lower()
            if len(pw) < 10:
                raise SystemExit("password too short (10 characters at least)")
            set_password(pw)
        print(f"written to {GATE_FILE}; every session is invalid from now on", file=sys.stderr)
        return
    ap = argparse.ArgumentParser(prog="python -m server")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8825)
    args = ap.parse_args(argv)
    threading.Thread(target=usage.export, daemon=True).start()   # summary up to date after a restart
    uvicorn.run(app, host=args.host, port=args.port, access_log=False, server_header=False,
                proxy_headers=False, log_level="warning")
