"""
    Storage of the contributions: SQLite database and photos.

    Only dates are kept with the records (no time), and no client address or user agent. Site activity is counted
    apart, as totals per hour in `counters` (seeds handed out, photos received and refused): a counter holds a
    number, nothing about who or which record. Photos are named by a random id; their modification time is set to
    midnight of their date.

    The schema is shared with the review tools of the operator, which read the photos, establish their ground truth
    and decide on their publication in the test library (`library_status`). This server only hands out test seeds,
    stores the photos received with the library consent (status 'pending', no reading) and deletes a photo on
    request of its deletion link.
"""
import datetime
import hashlib
import json
import os
import secrets
import sqlite3
import time
from pathlib import Path

from . import config

# The schema is shared with the review tools of the operator (not part of this repository), which read the photos,
# establish their ground truth and decide on their publication. Values written by this server: seeds.origin NULL,
# submissions.source 'web', status 'pending', library_status 'candidate'; the other values come from those tools.
SCHEMA = """
CREATE TABLE IF NOT EXISTS seeds (
    id        INTEGER PRIMARY KEY,
    token     TEXT NOT NULL UNIQUE,
    words     TEXT NOT NULL,
    length    INTEGER NOT NULL,
    issued_on TEXT NOT NULL,
    origin    TEXT,           -- NULL: test seed handed out by this server; other values: ground truth set by a review
    note      TEXT            -- JSON note of the review
);
CREATE TABLE IF NOT EXISTS submissions (
    id            TEXT PRIMARY KEY,
    seed_id       INTEGER REFERENCES seeds(id),   -- the seed written on the photo; NULL: not known yet
    matched_by    TEXT,           -- how seed_id was found: 'issued' (the seed handed out for this photo), or a review
    source        TEXT NOT NULL,  -- 'web': received by this server
    received_on   TEXT NOT NULL,  -- date only (UTC), no time
    photo         TEXT NOT NULL,  -- file name under photos/ (random id)
    width         INTEGER,
    height        INTEGER,
    writing       TEXT,           -- choices of the contributor: capitals, lowercase, cursive
    paper         TEXT,
    pen           TEXT,
    consent_eval  INTEGER NOT NULL,
    consent_train INTEGER NOT NULL,
    engine        TEXT NOT NULL,  -- version of the reader that read the photo ('none': not read yet)
    result        TEXT NOT NULL,  -- JSON result of the reading
    status        TEXT NOT NULL,  -- 'pending' (not read yet), then the status of the reading
    words_right   INTEGER,
    words_total   INTEGER,
    delete_hash   TEXT NOT NULL UNIQUE,   -- SHA-256 of the deletion token
    device        TEXT,           -- coarse category of what took the photo: 'camera', 'webcam', 'file'
    source_mpx    REAL,           -- resolution of the photo as taken, megapixels, rounded
    sharpness     REAL,           -- blur of the ink edges, set by the reading
    provisional   TEXT,           -- seed read on the photo while its ground truth is not established
    consent_version INTEGER,      -- version of the consent wording accepted (collect.consent)
    library_status TEXT,          -- 'candidate' (in the review queue), then 'published' or 'private'
    library_note   TEXT           -- JSON note of the review ({"shared_from": "contribute" | "demo"} at reception)
);
-- Every reading of a photo, by reader version ('original': the first, 'reread': later ones), kept with the photo and
-- deleted with it.
CREATE TABLE IF NOT EXISTS readings (
    id            INTEGER PRIMARY KEY,
    submission_id TEXT NOT NULL,
    engine        TEXT NOT NULL,
    kind          TEXT NOT NULL,
    read_on       TEXT NOT NULL,
    result        TEXT NOT NULL,
    status        TEXT NOT NULL,
    words_right   INTEGER,
    words_total   INTEGER,
    UNIQUE (submission_id, engine, kind)
);
CREATE INDEX IF NOT EXISTS readings_submission ON readings (submission_id);
-- Activity totals per hour (UTC, 'YYYY-MM-DDTHH'), per channel (collect.server.channel) and per metric: numbers only,
-- nothing about who or which record.
CREATE TABLE IF NOT EXISTS counters (
    period  TEXT NOT NULL,
    channel TEXT NOT NULL,
    metric  TEXT NOT NULL,
    n       INTEGER NOT NULL,
    PRIMARY KEY (period, channel, metric)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def today() -> str:
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()


def hour() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H")


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _date_mtime(path: Path, day: str):
    midnight = time.mktime(datetime.date.fromisoformat(day).timetuple())
    os.utime(path, (midnight, midnight))


def _write(path: Path, data: bytes, day: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    _date_mtime(path, day)


class Store:
    def __init__(self, data: Path = None):
        self.data = Path(data or config.DATA)
        self.photos = self.data / "photos"
        self.data.mkdir(parents=True, exist_ok=True)
        os.chmod(self.data, 0o700)
        self.db = sqlite3.connect(self.data / "collect.db", check_same_thread=False, isolation_level=None)
        # Deleted rows are overwritten (deletion links), and no write-ahead log keeps old pages
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.executescript(SCHEMA)
        self._migrate()

    def _migrate(self):
        """Columns added to the schema over time, for a database created with an earlier one."""
        have = {row[1] for row in self.db.execute("PRAGMA table_info(submissions)")}
        for column, kind in (("device", "TEXT"), ("source_mpx", "REAL"), ("sharpness", "REAL"), ("provisional", "TEXT"),
                             ("consent_version", "INTEGER"), ("library_status", "TEXT"), ("library_note", "TEXT")):
            if column not in have:
                self.db.execute(f"ALTER TABLE submissions ADD COLUMN {column} {kind}")
        have_seeds = {row[1] for row in self.db.execute("PRAGMA table_info(seeds)")}
        for column in ("origin", "note"):
            if column not in have_seeds:
                self.db.execute(f"ALTER TABLE seeds ADD COLUMN {column} TEXT")

    # Counters

    def count(self, channel: str, *metrics: str):
        """Adds 1 to each metric for the current hour and the channel."""
        if not metrics:
            return
        period = hour()
        # One statement, hence one transaction and one write to disk, whatever the number of metrics
        values = ", ".join(["(?, ?, ?, 1)"] * len(metrics))
        self.db.execute(f"INSERT INTO counters VALUES {values} ON CONFLICT DO UPDATE SET n = n + 1",
                        [v for m in metrics for v in (period, channel, m)])

    # Seeds

    def issue_seed(self, words: list[str]) -> str:
        token = secrets.token_urlsafe(18)
        self.db.execute("INSERT INTO seeds (token, words, length, issued_on) VALUES (?, ?, ?, ?)",
                        (token, " ".join(words), len(words), today()))
        return token

    def purge_unused_seeds(self, days: int) -> int:
        """Deletes the seeds handed out by the site more than `days` days ago that no photo uses; returns their count."""
        cutoff = (datetime.datetime.now(datetime.timezone.utc).date() - datetime.timedelta(days=days)).isoformat()
        cur = self.db.execute("DELETE FROM seeds WHERE origin IS NULL AND issued_on < ? AND id NOT IN "
                              "(SELECT seed_id FROM submissions WHERE seed_id IS NOT NULL)", (cutoff,))
        return cur.rowcount

    def seed_by_token(self, token: str) -> tuple[int, list[str]] | None:
        row = self.db.execute("SELECT id, words FROM seeds WHERE token = ? AND origin IS NULL", (token,)).fetchone()
        return (row[0], row[1].split()) if row else None

    # Submissions

    def add_submission(self, jpeg: bytes, size: tuple[int, int], *, seed_id, matched_by, source, choices,
                       consent_train, engine, result, status, right, total, device=None, source_mpx=None,
                       sharpness=None, provisional=None, day=None, delete_hash=None,
                       consent_version=None, read: bool = True, library_status=None,
                       library_note: dict | None = None) -> str | None:
        """
            Stores a photo and its reading; returns the deletion token. `day`
            and `delete_hash` keep the date and the deletion link of a photo
            stored before (no new token is then returned). `consent_version`:
            version of the consent wording accepted (collect.consent); None is
            stored as unknown and never published. `read=False`: a photo
            received without reading (status 'pending'): no row in `readings`
            until a review tool reads it. `library_status`: 'candidate'
            for a photo sent with the library consent, with its
            `library_note` (JSON, e.g. {"shared_from": "demo"}).
        """
        sid, day = secrets.token_hex(12), day or today()
        token = None if delete_hash else secrets.token_urlsafe(24)
        photo = f"{sid}.jpg"
        _write(self.photos / photo, jpeg, day)
        self.db.execute(
            "INSERT INTO submissions (id, seed_id, matched_by, source, received_on, photo, width, height, writing, "
            "paper, pen, consent_eval, consent_train, engine, result, status, words_right, words_total, delete_hash, "
            "device, source_mpx, sharpness, provisional, consent_version, library_status, library_note) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (sid, seed_id, matched_by, source, day, photo, size[0], size[1], choices.get("writing"),
             choices.get("paper"), choices.get("pen"), int(bool(consent_train)), engine, json.dumps(result),
             status, right, total, delete_hash or token_hash(token), device, source_mpx, sharpness,
             " ".join(provisional) if provisional else None, consent_version, library_status,
             json.dumps(library_note) if library_note is not None else None))
        if not read:
            return token
        self.db.execute(
            "INSERT INTO readings (submission_id, engine, kind, read_on, result, status, words_right, words_total) "
            "VALUES (?, ?, 'original', ?, ?, ?, ?, ?)", (sid, engine, day, json.dumps(result), status, right, total))
        return token

    def delete(self, token: str) -> bool:
        """
            Deletes the photo of a deletion token and its record.
        """
        row = self.db.execute("SELECT id FROM submissions WHERE delete_hash = ?", (token_hash(token),)).fetchone()
        if row:
            self.delete_photo(row[0])
            return True
        return False

    def delete_photo(self, sid: str) -> bool:
        """
            Deletes a photo and its record, as its deletion link does; a seed
            recorded by hand for it (origin 'manual') goes with it.
        """
        row = self.db.execute("SELECT photo, seed_id FROM submissions WHERE id = ?", (sid,)).fetchone()
        if not row:
            return False
        self._delete_row(sid, row[0])
        if row[1] is not None and not self.db.execute("SELECT 1 FROM submissions WHERE seed_id = ?",
                                                      (row[1],)).fetchone():
            self.db.execute("DELETE FROM seeds WHERE id = ? AND origin = 'manual'", (row[1],))
        return True

    def _delete_row(self, row_id: str, file: str):
        (self.photos / file).unlink(missing_ok=True)
        self.db.execute("DELETE FROM submissions WHERE id = ?", (row_id,))
        self.db.execute("DELETE FROM readings WHERE submission_id = ?", (row_id,))

    def exists(self, token: str) -> bool:
        return bool(self.db.execute("SELECT 1 FROM submissions WHERE delete_hash = ?", (token_hash(token),)).fetchone())

    def photo_count(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM submissions WHERE consent_eval = 1").fetchone()[0]
