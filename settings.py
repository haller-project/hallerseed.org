"""
    Configuration file of the site server and the contribution server.

    Every setting is an environment variable. A configuration file can hold them instead: lines KEY=VALUE, blank
    lines and lines starting with # ignored, optional quotes around the value. Its path is given by the option
    --config PATH on the command line or by the variable HALLERSEED_CONFIG. A variable already set in the environment
    wins over the file. config/example.env lists every setting with values for a local run.
"""
import os
import sys
from pathlib import Path

_loaded = []


def config_path(argv=None) -> Path | None:
    argv = sys.argv if argv is None else argv
    for i, a in enumerate(argv):
        if a == "--config" and i + 1 < len(argv):
            return Path(argv[i + 1])
        if a.startswith("--config="):
            return Path(a.split("=", 1)[1])
    p = os.environ.get("HALLERSEED_CONFIG", "").strip()
    return Path(p) if p else None


def parse(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = (s.strip() for s in line.split("=", 1))
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        if key.replace("_", "").isalnum():
            out[key] = value
    return out


def load(argv=None) -> Path | None:
    """Reads the configuration file once (if any) into os.environ, without overriding the environment."""
    if _loaded:
        return _loaded[0]
    path = config_path(argv)
    if path is not None:
        for k, v in parse(path.read_text()).items():
            os.environ.setdefault(k, v)
    _loaded.append(path)
    return path


def strip_config_args(argv: list[str]) -> list[str]:
    """argv without --config PATH / --config=PATH (for the argument parsers of the commands)."""
    out, skip = [], False
    for a in argv:
        if skip:
            skip = False
        elif a == "--config":
            skip = True
        elif not a.startswith("--config="):
            out.append(a)
    return out
