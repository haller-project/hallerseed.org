import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

# Every test runs against a scratch state directory, never the var/ of the repository.
STATE = Path(tempfile.mkdtemp(prefix="hallerseed-tests-"))
os.environ.update({
    "COLLECT_DATA": str(STATE / "collect"),
    "COLLECT_SEEDS_PER_HOUR": "5",
    "COLLECT_UPLOADS_PER_HOUR": "5",
    "SITE_DIST": str(STATE / "dist"),
    "SITE_GATE": "off",
    "GATE_FILE": str(STATE / "gate.json"),
    "USAGE_DB": str(STATE / "usage.db"),
    "USAGE_SALT": str(STATE / "salt.json"),
    "USAGE_EXCLUDE": str(STATE / "exclude.json"),
    "USAGE_EXCLUDED_ADDRESSES": str(STATE / "excluded_addresses"),
    "USAGE_EXPORT": "",
    "SITE_PRIVATE_CHECKS": "",
})
(STATE / "dist").mkdir(parents=True, exist_ok=True)
