"""
    Contribution server of the site (Starlette, served by uvicorn without access log). The site server relays to it,
    under /collect/, the routes below and nothing else:

      GET  /api/contribute/consent     wording and version of the library consent, license
      POST /api/contribute/seed        new test seed {length: 12|24} -> {token, length, words, fingerprint, check_code}
      POST /api/contribute/photo       photo of a seed handed out (multipart: seed, photo, consent_library,
                                       consent_version, writing, paper, pen, device) -> 201 {status, length,
                                       delete_path}: the deletion link of the site is delete.html#t=<token>, the
                                       last part of delete_path
      POST /api/contribute/open-photo  photo shared from the Demo page, without a seed handed out (same fields
                                       without seed)
      GET  /delete/{token}             is this deletion link valid? (200 or 404)
      POST /delete/{token}             deletes the photo and everything recorded with it (200 or 404)

    No cookie, no client address or user agent stored. Rate limits are kept in memory, keyed by a salted hash of the
    address that the site server passes on in CF-Connecting-IP (the visitor address it was given by the proxy in front
    of it, or the address of the connection). Photos are cleaned (collect.images) before anything is
    written, then stored without any reading (status 'pending'), as candidates of the test library: they stay
    private until the operator reviews them.
"""
import asyncio
import hashlib
import html
import logging
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse
from starlette.routing import Route

from . import config, consent, seeds
from .check_code import check_code
from .images import NotAnImage, clean, source_megapixels
from .store import Store

log = logging.getLogger("collect")

CONTRIBUTE = "/api/contribute/"
DEVICES = ("camera", "webcam", "file")   # coarse category of what took the photo, never a model
CHOICES = {
    "writing": ("capitals", "lowercase", "cursive"),
    "paper": ("blank", "ruled", "small_grid", "large_grid", "printed_card", "other"),
    "pen": ("pen", "marker", "pencil"),
}
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'self'; "
                               "frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Opener-Policy": "same-origin",
}


class RateLimit:
    """At most `limit` events per hour and per client. Clients are known by a hash of their address salted with a
    secret drawn at start, in memory only."""

    def __init__(self, limit: int):
        self.limit = limit
        self.events = defaultdict(deque)
        self.salt = secrets.token_bytes(16)

    def allow(self, request: Request) -> bool:
        key = hashlib.sha256(self.salt + client_address(request).encode()).digest()[:12]
        now = time.monotonic()
        q = self.events[key]
        while q and now - q[0] > 3600:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        if len(self.events) > 50_000:
            for k in [k for k, v in self.events.items() if not v or now - v[-1] > 3600]:
                del self.events[k]
        return True


def client_address(request: Request) -> str:
    return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "")


def channel(request: Request) -> str:
    """Channel of the activity counters: 'clear' for a request relayed by the site server (it carries the visitor
    address), 'local' for a request made directly to this server (tests, maintenance)."""
    return "clear" if request.headers.get("cf-connecting-ip") else "local"


def count(request: Request, *metrics: str):
    request.app.state.store.count(channel(request), *metrics)


def no_store(body: dict, status: int = 200) -> JSONResponse:
    return JSONResponse(body, status, headers={"Cache-Control": "no-store"})


def error(message: str, status: int = 400) -> JSONResponse:
    return no_store({"error": message}, status)


class Refused(Exception):
    def __init__(self, message: str, status: int = 400, reason: str = "form"):
        self.message, self.status, self.reason = message, status, reason   # reason: counters only


async def contribute_consent(request: Request):
    return no_store({"version": consent.LIBRARY_VERSION, "library": consent.LIBRARY, "license": consent.LICENSE})


async def contribute_seed(request: Request):
    if not request.app.state.seed_limit.allow(request):
        count(request, "seed.refused")
        return error("Too many seeds requested: please wait a little.", 429)
    try:
        body = await request.json()
        length = int(body.get("length", 12)) if isinstance(body, dict) else 12
    except Exception:
        length = 12
    if length not in seeds.LENGTHS:
        return error("A seed has 12 or 24 words here.")
    words = seeds.generate(length)
    store = request.app.state.store
    if config.UNUSED_SEED_DAYS > 0:
        store.purge_unused_seeds(config.UNUSED_SEED_DAYS)
    token = store.issue_seed(words)
    count(request, "seed.issued", f"seed.{length}", "seed.contribute")
    return no_store({"token": token, "length": length, "words": words, "fingerprint": seeds.fingerprint(words),
                     "check_code": check_code(words)})


async def contribute_photo(request: Request):
    """Photo of a seed handed out by contribute_seed."""
    count(request, "upload.attempt", "upload.contribute")
    return await _answer(request, open_photo=False)


async def contribute_open_photo(request: Request):
    """Photo shared from the Demo page, without a seed handed out: its seed is established by the review."""
    count(request, "upload.attempt", "upload.open")
    return await _answer(request, open_photo=True)


async def _answer(request: Request, open_photo: bool):
    try:
        shown = await _contribute(request, open_photo)
    except Refused as exc:
        count(request, f"upload.refused_{exc.reason}")
        return error(exc.message, exc.status)
    count(request, "upload.accepted", "result.pending", f"device.{request.state.device or 'other'}", "consent.train")
    path = f"/delete/{shown.pop('delete')}"
    return no_store({**shown, "delete_path": path}, 201)


async def _contribute(request: Request, open_photo: bool) -> dict:
    """Receives, cleans and stores a photo sent with the library consent (version 3). Raises Refused."""
    state = request.app.state
    if int(request.headers.get("content-length") or 0) > config.MAX_UPLOAD_BYTES + 100_000:
        raise Refused("The file is too large (30 MB at most).", 413, "too_large")
    if not state.upload_limit.allow(request):
        raise Refused("Too many photos sent: please wait a little.", 429, "rate_limited")
    try:
        async with request.form(max_files=1, max_fields=10, max_part_size=config.MAX_UPLOAD_BYTES + 1) as form:
            if form.get("consent_library") != "yes" or consent.from_form(form.get("consent_version")) \
                    != consent.LIBRARY_VERSION:
                raise Refused("The consent to add the photo to the library is needed to send it.",
                              reason="no_consent")
            issued = None if open_photo else state.store.seed_by_token(str(form.get("seed", "")))
            if issued is None and not open_photo:
                raise Refused("This seed is unknown: get a new test seed.", 404, "unknown_token")
            photo = form.get("photo")
            if photo is None or not hasattr(photo, "read"):
                raise Refused("No photo received.", reason="no_photo")
            data = await photo.read(config.MAX_UPLOAD_BYTES + 1)
            if not data:
                raise Refused("No photo received.", reason="no_photo")
            choices = {k: str(form.get(k)) for k, allowed in CHOICES.items() if form.get(k) in allowed}
            device = str(form.get("device") or "file")
            request.state.device = device if device in DEVICES else None
    except Refused:
        raise
    except Exception:
        raise Refused("The upload could not be read: please try again.", reason="unreadable_form")
    try:
        jpeg, gray = await asyncio.to_thread(clean, data)
        source_mpx = await asyncio.to_thread(source_megapixels, data)
    except NotAnImage as exc:
        raise Refused(str(exc), reason="not_image")
    del data
    token = await asyncio.to_thread(
        state.store.add_submission, jpeg, gray.size, seed_id=issued[0] if issued else None,
        matched_by="issued" if issued else None, source="web", choices=choices, consent_train=True, engine="none",
        result={"found": False, "pending": True}, status="pending", right=None, total=None,
        device=request.state.device, source_mpx=source_mpx, consent_version=consent.LIBRARY_VERSION, read=False,
        library_status="candidate", library_note={"shared_from": "demo" if open_photo else "contribute"})
    return {"status": "pending", "length": len(issued[1]) if issued else None, "delete": token}


PAGE = ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>{title}</title></head>"
        "<body style=\"font:16px/1.5 system-ui,sans-serif;max-width:36em;margin:2em auto;padding:0 1em\">"
        "<h1>{title}</h1>{body}</body></html>")


def page(title: str, body: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(PAGE.format(title=html.escape(title), body=body), status, headers={"Cache-Control": "no-store"})


async def delete(request: Request):
    token = request.path_params["token"]
    store = request.app.state.store
    if request.method == "POST":
        if store.delete(token):
            count(request, "delete.done")
            return page("Photo deleted", "<p>Your photo and everything recorded with it have been deleted.</p>")
        return page("Nothing to delete", "<p>This link is unknown or the photo was already deleted.</p>", 404)
    count(request, "view.delete")
    if not store.exists(token):
        return page("Nothing to delete", "<p>This link is unknown or the photo was already deleted.</p>", 404)
    return page("Delete your photo", "<p>This deletes your photo and everything recorded with it. It cannot be "
                "undone.</p>"
                f'<form method="post" action="{html.escape(token)}"><button type="submit">Delete my photo</button>'
                "</form>")


class Cors:
    """
        CORS for the contribution API only, for the origins listed in config.CORS_ORIGINS (exact values, never '*',
        no credentials). Other paths and other origins get no CORS header: the browser keeps them same-origin.
    """
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith(CONTRIBUTE) or not config.CORS_ORIGINS:
            return await self.app(scope, receive, send)
        origin = next((v.decode("latin-1") for k, v in scope["headers"] if k == b"origin"), None)
        allowed = origin in config.CORS_ORIGINS
        if scope["method"] == "OPTIONS" and allowed:
            headers = [(b"access-control-allow-origin", origin.encode()), (b"vary", b"Origin"),
                       (b"access-control-allow-methods", b"GET, POST"),
                       (b"access-control-allow-headers", b"Content-Type"), (b"access-control-max-age", b"600"),
                       (b"cache-control", b"no-store"), (b"content-length", b"0")]
            await send({"type": "http.response.start", "status": 204, "headers": headers})
            return await send({"type": "http.response.body", "body": b""})

        async def send_with_cors(message):
            if message["type"] == "http.response.start":
                extra = [(b"vary", b"Origin")]
                if allowed:
                    extra.append((b"access-control-allow-origin", origin.encode()))
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)
        await self.app(scope, receive, send_with_cors)


class Headers:
    """Security headers on every response, and no Server header."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"server"]
                present = {k.lower() for k, _ in headers}
                headers += [(k.lower().encode(), v.encode()) for k, v in SECURITY_HEADERS.items()
                            if k.lower().encode() not in present]
                message = {**message, "headers": headers}
            await send(message)
        await self.app(scope, receive, send_with_headers)


@asynccontextmanager
async def lifespan(app):
    app.state.store = Store()
    app.state.seed_limit = RateLimit(config.SEEDS_PER_HOUR)
    app.state.upload_limit = RateLimit(config.UPLOADS_PER_HOUR)
    yield


async def not_found(request, exc):
    return error("Not found.", 404)


async def server_error(request, exc):
    log.error("internal error: %s", type(exc).__name__)
    return error("Something went wrong: please try again in a moment.", 500)


routes = [
    Route(CONTRIBUTE + "consent", contribute_consent),
    Route(CONTRIBUTE + "seed", contribute_seed, methods=["POST"]),
    Route(CONTRIBUTE + "photo", contribute_photo, methods=["POST"]),
    Route(CONTRIBUTE + "open-photo", contribute_open_photo, methods=["POST"]),
    Route("/delete/{token}", delete, methods=["GET", "POST"]),
]
site = Starlette(routes=routes, lifespan=lifespan, exception_handlers={404: not_found, 405: not_found,
                                                                       500: server_error})
site.router.redirect_slashes = False
site.add_middleware(Cors)
app = Headers(site)
