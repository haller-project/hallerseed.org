"""
Shared parts of the content checks (check.py, opsec_check.py).

Generic patterns: private paths, local network addresses, time zones. An operator adds its own patterns and detectors
(host names, personal names, internal names, seeds of private test sets) in a private Python module whose path is
given by SITE_PRIVATE_CHECKS; it is not part of this repository, by design. The module may define:

    PATTERNS          list of regular expressions (case-insensitive) that must not appear in served files
    OPSEC_PATTERNS    more patterns for opsec_check.py only (which has exemptions for third-party content)
    EXEMPTIONS        list of (glob, regex, reason) added to the exemptions of opsec_check.py
    PUBLIC_MNEMONICS  list of mnemonics known to be public (removed before seed_check)
    line_findings(line) -> list of (kind, text)    extra detector run on every line of every served file
    seed_check(directory) -> list of str           findings for the text files copied under `directory`

A deployment must refuse to run when the module is expected but missing (require_private()).
"""
import importlib.util
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import settings  # noqa: E402

settings.load()

GENERIC_PATTERNS = [
    r"/(?:home|Users|var)/", r"(?<![\w/.-])~/",
    r"\b127\.0\.0\.1\b", r"\blocalhost\b", r"\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}\b", r"\b192\.168\.", r"\.lan\b",
    r"\b(?:Europe|America|Asia|Africa|Australia|Pacific)/[A-Z][a-z]+",
    r"\d\d:\d\d(?::\d\d)?(?:\.\d+)?[+-](?!00:?00)\d\d:?\d\d\b",
]

_private = []


def private():
    """The private checks module (SITE_PRIVATE_CHECKS), or None."""
    if not _private:
        path = os.environ.get("SITE_PRIVATE_CHECKS", "").strip()
        mod = None
        if path:
            spec = importlib.util.spec_from_file_location("site_private_checks", path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        _private.append(mod)
    return _private[0]


def require_private() -> None:
    if os.environ.get("SITE_REQUIRE_PRIVATE_CHECKS") == "1" and private() is None:
        raise SystemExit("SITE_REQUIRE_PRIVATE_CHECKS=1 but SITE_PRIVATE_CHECKS does not name a module")


def patterns(opsec: bool = False) -> re.Pattern:
    extra = list(getattr(private(), "PATTERNS", []) or [])
    if opsec:
        extra += list(getattr(private(), "OPSEC_PATTERNS", []) or [])
    return re.compile("|".join(f"(?:{m})" for m in GENERIC_PATTERNS + extra), re.I)


def describe() -> str:
    mod = private()
    return f"private checks: {'loaded' if mod else 'not loaded (SITE_PRIVATE_CHECKS unset)'}"
