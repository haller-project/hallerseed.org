import io
import json
import re
import sqlite3

import pytest
from PIL import Image
from starlette.testclient import TestClient

from collect import config
from collect.server import app

API = "/api/contribute/"


def photo(size=(600, 800), exif=True) -> bytes:
    im = Image.new("RGB", size, "white")
    out = io.BytesIO()
    if exif:
        ex = Image.Exif()
        ex[0x010F] = "Camera maker"   # Make
        im.save(out, "JPEG", exif=ex)
    else:
        im.save(out, "JPEG")
    return out.getvalue()


@pytest.fixture()
def client():
    with TestClient(app, headers={"CF-Connecting-IP": "203.0.113.7"}) as c:
        yield c


def test_consent(client):
    r = client.get(API + "consent")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    body = r.json()
    assert body["version"] == 3 and body["license"]["id"] == "CC0-1.0" and "CC0" in body["library"]


def test_seed_has_fingerprint_and_check_code(client):
    r = client.post(API + "seed", json={"length": 24})
    body = r.json()
    assert r.status_code == 200 and body["length"] == 24 and len(body["words"]) == 24
    assert re.fullmatch(r"[0-9a-f]{8}", body["fingerprint"])
    assert re.fullmatch(r"[GHJKMNPQRSTUWXYZ]{3} [GHJKMNPQRSTUWXYZ]{3}", body["check_code"])
    assert client.post(API + "seed", json={"length": 13}).status_code == 400


def test_photo_stored_pending_without_metadata_and_deleted(client):
    seed = client.post(API + "seed", json={"length": 12}).json()
    r = client.post(API + "photo", data={"seed": seed["token"], "consent_library": "yes", "consent_version": "3",
                                         "writing": "capitals", "paper": "blank", "pen": "pen", "device": "file"},
                    files={"photo": ("p.jpg", photo(), "image/jpeg")})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["status"] == "pending" and body["length"] == 12
    assert body["delete_path"].startswith("/delete/") and "delete_url" not in body
    db = sqlite3.connect(config.DB_PATH)
    row = db.execute("SELECT status, library_status, consent_version, consent_train, writing, photo, library_note "
                     "FROM submissions ORDER BY rowid DESC LIMIT 1").fetchone()
    assert row[:5] == ("pending", "candidate", 3, 1, "capitals")
    assert json.loads(row[6]) == {"shared_from": "contribute"}
    stored = config.PHOTOS / row[5]
    assert stored.exists() and b"Camera maker" not in stored.read_bytes()
    assert not Image.open(stored).getexif()
    token = body["delete_path"].rsplit("/", 1)[1]
    assert client.get(f"/delete/{token}").status_code == 200
    assert client.post(f"/delete/{token}").status_code == 200
    assert not stored.exists()
    assert client.post(f"/delete/{token}").status_code == 404


def test_open_photo_without_seed(client):
    r = client.post(API + "open-photo", data={"consent_library": "yes", "consent_version": "3"},
                    files={"photo": ("p.jpg", photo(exif=False), "image/jpeg")})
    assert r.status_code == 201 and r.json()["length"] is None


def test_refusals(client):
    seed = client.post(API + "seed", json={}).json()
    no_consent = client.post(API + "photo", data={"seed": seed["token"]},
                             files={"photo": ("p.jpg", photo(), "image/jpeg")})
    assert no_consent.status_code == 400
    unknown = client.post(API + "photo", data={"seed": "nope", "consent_library": "yes", "consent_version": "3"},
                          files={"photo": ("p.jpg", photo(), "image/jpeg")})
    assert unknown.status_code == 404
    tiny = client.post(API + "photo", data={"seed": seed["token"], "consent_library": "yes", "consent_version": "3"},
                       files={"photo": ("p.jpg", photo((100, 100)), "image/jpeg")})
    assert tiny.status_code == 400
    not_image = client.post(API + "open-photo", data={"consent_library": "yes", "consent_version": "3"},
                            files={"photo": ("p.jpg", b"hello", "image/jpeg")})
    assert not_image.status_code == 400


def test_rate_limit_per_address():
    with TestClient(app, headers={"CF-Connecting-IP": "198.51.100.9"}) as c:
        codes = [c.post(API + "seed", json={}).status_code for _ in range(config.SEEDS_PER_HOUR + 1)]
    assert codes[:-1] == [200] * config.SEEDS_PER_HOUR and codes[-1] == 429


def test_only_the_contribution_routes(client):
    assert client.get("/").status_code == 404
    assert client.get("/api/seed").status_code == 404
    assert "server" not in client.get(API + "consent").headers
