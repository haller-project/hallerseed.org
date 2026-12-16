import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def build(out: Path, *extra) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), str(out), *extra], capture_output=True,
                          text=True)


def test_build_without_emulators_passes_the_checks(tmp_path):
    r = build(tmp_path / "dist")
    assert r.returncode == 0, r.stdout + r.stderr
    dist = tmp_path / "dist"
    assert (dist / "index.html").exists() and (dist / "vendor" / "bip39-english.txt").exists()
    assert "?v=" in (dist / "index.html").read_text()   # versioned references
    assert "hallerseed.org" in (dist / "common.js").read_text()


def test_build_with_a_library(tmp_path):
    lib = tmp_path / "lib"
    (lib / "img").mkdir(parents=True)
    (lib / "thumb").mkdir()
    (lib / "index.json").write_text(json.dumps({"engine": "x", "pages": [
        {"id": "p1", "title": "SeedSigner backup card, hard shot", "shot": "internal", "expected": {
            "pi": {"summary": "Verified: 12 words read", "commit": "abc"}}}]}))
    r = build(tmp_path / "dist", "--library", str(lib))
    assert r.returncode == 0, r.stdout + r.stderr
    idx = json.loads((tmp_path / "dist" / "library" / "index.json").read_text())
    page = idx["pages"][0]
    assert "engine" not in idx and "shot" not in page and "commit" not in page["expected"]["pi"]
    assert page["title"] == "SeedSigner card, hard to read" and page["expected"]["pi"]["summary"] == "12 words read"


def test_check_finds_a_private_path(tmp_path):
    assert build(tmp_path / "dist").returncode == 0
    (tmp_path / "dist" / "extra.html").write_text("<p>see /Users/someone/notes</p>")
    r = subprocess.run([sys.executable, str(ROOT / "site" / "check.py"), str(tmp_path / "dist")], capture_output=True,
                       text=True)
    assert r.returncode == 1 and "/Users/" in r.stdout


def test_private_checks_module(tmp_path):
    mod = tmp_path / "private.py"
    mod.write_text("PATTERNS = [r'\\bsecretname\\b']\n"
                   "def seed_check(d):\n    return ['seed found'] if 'abandon' in open(d + '/extra.txt').read() else []\n")
    assert build(tmp_path / "dist").returncode == 0
    (tmp_path / "dist" / "extra.html").write_text("<p>secretname abandon</p>")
    env = {"PATH": "/usr/bin:/bin", "SITE_PRIVATE_CHECKS": str(mod)}
    r = subprocess.run([sys.executable, str(ROOT / "site" / "check.py"), str(tmp_path / "dist")], capture_output=True,
                       text=True, env=env)
    assert r.returncode == 1 and "secretname" in r.stdout and "seed found" in r.stdout
    env = {"PATH": "/usr/bin:/bin", "SITE_REQUIRE_PRIVATE_CHECKS": "1"}
    r = subprocess.run([sys.executable, str(ROOT / "site" / "check.py"), str(tmp_path / "dist")], capture_output=True,
                       text=True, env=env)
    assert r.returncode != 0 and "SITE_PRIVATE_CHECKS" in r.stdout + r.stderr


@pytest.mark.skipif(not (shutil.which("exiftool") and shutil.which("strings") and shutil.which("pdftotext")),
                    reason="exiftool, strings and pdftotext are needed")
def test_opsec_check(tmp_path):
    assert build(tmp_path / "dist").returncode == 0
    cmd = [sys.executable, str(ROOT / "site" / "opsec_check.py"), str(tmp_path / "dist")]
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    (tmp_path / "dist" / "note.txt").write_text("built at 2026-01-01T10:00:00+09:00 on 10.0.0.4\n")
    r = subprocess.run(cmd, capture_output=True, text=True)
    assert r.returncode == 1 and "10.0.0.4" in r.stdout and "+09:00" in r.stdout
