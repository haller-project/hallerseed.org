"""
    Settings of the contribution server, read from the environment (see config/example.env).

    COLLECT_DATA            data directory (database collect.db, photos/); default var/collect in the repository
    COLLECT_CORS_ORIGINS    origins allowed to call the contribution API from another origin, exact values
                            separated by commas (https://site.example); empty (default): same origin only
    COLLECT_SEEDS_PER_HOUR  test seeds handed out per client address and per hour (default 60)
    COLLECT_UPLOADS_PER_HOUR  photos received per client address and per hour (default 30)
    COLLECT_UNUSED_SEED_DAYS  test seeds that no photo uses are deleted after this many days (0: kept; default 7)
"""
import os
from pathlib import Path

import settings

settings.load()

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("COLLECT_DATA") or ROOT / "var" / "collect").resolve()
CORS_ORIGINS = frozenset(o.strip().rstrip("/") for o in os.environ.get("COLLECT_CORS_ORIGINS", "").split(",")
                         if o.strip() and o.strip() != "*")

DB_PATH = DATA / "collect.db"
PHOTOS = DATA / "photos"

# Upload limits: size of the request, pixels of the decoded image, shortest side
MAX_UPLOAD_BYTES = 30 * 1024 * 1024
MAX_PIXELS = 60_000_000
MIN_SIDE = 300

# Long side of the grayscale copy made for a reader (resolution of the SeedSigner camera)
READ_LONG_SIDE = 2592

# Rate limits, per client address and per hour, kept in memory only
SEEDS_PER_HOUR = int(os.environ.get("COLLECT_SEEDS_PER_HOUR", "60"))
UPLOADS_PER_HOUR = int(os.environ.get("COLLECT_UPLOADS_PER_HOUR", "30"))
UNUSED_SEED_DAYS = int(os.environ.get("COLLECT_UNUSED_SEED_DAYS", "7"))
