import hashlib
import importlib
import os

import pytest
from starlette.testclient import TestClient

from server import serve

DIST = serve.DIST


@pytest.fixture(autouse=True)
def site():
    (DIST / "index.html").write_text("<!doctype html><title>Home</title>")
    (DIST / "style.css").write_text("body{}")
    (DIST / ".hidden").write_text("secret")
    yield


def client(app=None):
    return TestClient(app or serve.app, base_url="https://testserver")


def test_static_with_isolation_headers():
    r = client().get("/")
    assert r.status_code == 200 and "Home" in r.text
    for h in ("cross-origin-opener-policy", "cross-origin-embedder-policy", "cross-origin-resource-policy"):
        assert r.headers[h] == ("same-origin" if h != "cross-origin-embedder-policy" else "require-corp")
    assert r.headers["strict-transport-security"].startswith("max-age=")
    etag = r.headers["etag"]
    assert client().get("/", headers={"If-None-Match": etag}).status_code == 304


def test_unknown_hidden_and_outside_paths():
    c = client()
    assert c.get("/nothing.html").status_code == 404
    assert c.get("/.hidden").status_code == 404
    assert c.get("/../etc/passwd").status_code == 404


def test_plain_http_redirected_to_site_host():
    r = client().get("/style.css?v=1", headers={"X-Forwarded-Proto": "http", "Host": "evil.example"},
                     follow_redirects=False)
    assert r.status_code == 301 and r.headers["location"] == f"https://{serve.SITE_HOST}/style.css?v=1"


def test_robots_public():
    assert "Allow: /" in client().get("/robots.txt").text


def test_relay_only_known_routes(monkeypatch):
    calls = []

    def forward(method, rel, body, ctype, ip):
        calls.append((method, rel, ip))
        return 201, b'{"status": "pending"}', {"Content-Type": "application/json", "Set-Cookie": "x=1"}
    monkeypatch.setattr(serve, "forward", forward)
    c = client()
    r = c.post("/collect/api/contribute/photo", content=b"x", headers={"CF-Connecting-IP": "203.0.113.1"})
    assert r.status_code == 201 and "set-cookie" not in r.headers
    assert calls == [("POST", "api/contribute/photo", "203.0.113.1")]
    assert c.get("/collect/api/seed").status_code == 404
    assert c.get("/collect/delete/short").status_code == 404
    assert c.get("/collect/delete/abcdefgh12345678").status_code == 201


def test_pub_files(tmp_path):
    pub = serve.PUB / "pyodide-0123456789abcdef"
    pub.mkdir(parents=True, exist_ok=True)
    (pub / "pyodide.mjs").write_text("export {}")
    c = client()
    r = c.get("/pub/pyodide-0123456789abcdef/pyodide.mjs")
    assert r.status_code == 200 and "immutable" in r.headers["cache-control"] and "set-cookie" not in r.headers
    miss = c.get("/pub/other/pyodide.mjs")
    assert miss.status_code == 404 and miss.headers["cache-control"] == "no-store"


def test_password_gate(monkeypatch):
    monkeypatch.setenv("SITE_GATE", "on")
    gated = importlib.reload(serve)
    try:
        gated.set_password("correct horse battery")
        c = client(gated.app)
        r = c.get("/", follow_redirects=False)
        assert r.status_code == 401 and "Password" in r.text
        assert c.post("/collect/api/contribute/seed").status_code == 401
        assert "Disallow: /" in c.get("/robots.txt").text
        bad = c.post("/__password", data={"password": "wrong", "next": "/"}, follow_redirects=False)
        assert bad.status_code == 401
        ok = c.post("/__password", data={"password": "Correct Horse Battery", "next": "/style.css"},
                    follow_redirects=False)
        assert ok.status_code == 303 and ok.headers["location"] == "/style.css"
        assert c.get("/style.css").status_code == 200
    finally:
        monkeypatch.setenv("SITE_GATE", "off")
        importlib.reload(serve)


def test_usage_events_and_page_views():
    from server import usage
    c = client()
    c.get("/index.html", headers={"CF-Connecting-IP": "203.0.113.2", "User-Agent": "Mozilla/5.0 Firefox/1"})
    r = c.post("/collect/event", json=[{"e": "menu_open"}, {"e": "unknown_event"}],
               headers={"CF-Connecting-IP": "203.0.113.2", "User-Agent": "Mozilla/5.0 Firefox/1"})
    assert r.status_code == 204
    db = usage.connect()
    assert db.execute("SELECT count(*) FROM hits WHERE page='/index.html'").fetchone()[0] >= 1
    names = [n for (n,) in db.execute("SELECT name FROM events")]
    assert "menu_open" in names and "unknown_event" not in names
    # no address or user agent is stored
    dump = "\n".join(db.iterdump())
    assert "203.0.113.2" not in dump and "Firefox/1" not in dump


def test_excluded_addresses_are_counted_not_recorded():
    from server import usage
    usage.EXCLUDED_FILE.write_text("198.51.100.77\n")
    db = usage.connect()
    before = db.execute("SELECT count(*) FROM hits").fetchone()[0]
    client().get("/index.html", headers={"CF-Connecting-IP": "198.51.100.77", "User-Agent": "Mozilla/5.0"})
    assert db.execute("SELECT count(*) FROM hits").fetchone()[0] == before
    assert db.execute("SELECT sum(n) FROM excluded").fetchone()[0] >= 1
