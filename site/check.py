#!/usr/bin/env python3
"""
Content checks of the assembled site, before anything goes online:  check.py [DIST]

1. patterns: the generic patterns of checks_common.py (private paths, local network addresses, time zones) and those
   of the private checks module of the operator (SITE_PRIVATE_CHECKS, see checks_common.py) in the text files
   written for the site (pages, emu/*.html|js, cards, library index), in the served Python (emu/*/*.py, archives
   emu/*/app-*.zip) and in the strings of the PDF files;
2. external addresses: only https://github.com/haller-project/, the CC0 license of the contributed photos, the
   SeedSigner repository (credit for its Rugged Pill enclosure, drawn on the home page), the official sources cited by spec.html (bips, slips,
   Electrum, lnd) and, on projects.html only, the repositories of the projects it lists, as links in the pages of
   the site; no resource loaded from another domain (src, <link href>, import, url());
3. seeds: the text files of the site are handed to seed_check() of the private checks module (seeds of private test
   sets must never be served). Removed first: the mnemonics of the test vectors of the Word Check Code draft
   (pages/check-code-vectors.json, public by nature), those listed in PUBLIC_MNEMONICS of the private module, and in
   library/index.json the pages of real photos published with consent (license open-training-dataset, or origin
   "project"), whose seeds are public with the photo;
4. public files (`pub/`, served outside the password gate and cached by the CDN): every file must be listed in
   emu/public_files.json with the same SHA-256 (official Pyodide distribution only), under a pyodide-<16 hex>
   directory; any other file is a finding.
The full check of every served file (archives, binaries and metadata included) is opsec_check.py.
Exit code 1 on any finding (all listed).
"""
import hashlib
import json
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import checks_common  # noqa: E402

DIST = Path(sys.argv[1] if len(sys.argv) > 1 else HERE.parent / "var" / "dist.new")
# files written for the site (compiled third-party files - Pyodide, wasm, archives - are not texts of the site)
OURS = ["*.html", "*.js", "*.css", "*.svg", "emu/*.html", "emu/*.js", "emu/esp32/esp32.js", "emu/pi/pi.js",
        "emu/pi/pi-worker.js", "card/*.svg", "library/index.json", "coi-sw.js", "check-code-vectors.json"]
EXTERNAL_OK = ("https://github.com/haller-project/", "https://creativecommons.org/publicdomain/zero/1.0/",
               "https://github.com/SeedSigner/seedsigner/",   # Rugged Pill case (MIT), SeedQR cited by spec.html
               # official sources cited by spec.html
               "https://github.com/bitcoin/bips/", "https://github.com/satoshilabs/slips/",
               "https://electrum.readthedocs.io/", "https://github.com/lightningnetwork/lnd/")
# repositories of the third-party projects listed on projects.html (links accepted on that page only)
EXTERNAL_PROJECTS = ("https://github.com/getAlby/goldfish", "https://github.com/bitsagarob/doomsigner",
                     "https://github.com/bitcoinpasada/faraday")


def public_mnemonics() -> list[str]:
    """Mnemonics of the Word Check Code test vectors (served by the site) and PUBLIC_MNEMONICS of the private module."""
    out = set(getattr(checks_common.private(), "PUBLIC_MNEMONICS", []) or [])
    vectors = HERE / "pages" / "check-code-vectors.json"

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k.endswith("mnemonic") and isinstance(v, str):
                    out.add(v)
                else:
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(json.loads(vectors.read_text()))
    return sorted(out)


def main():
    err = []
    checks_common.require_private()
    print(checks_common.describe())
    rx = checks_common.patterns()
    files = sorted({f for g in OURS for f in DIST.glob(g) if f.is_file()} - set(DIST.glob("vendor/**/*")))
    for f in files:
        t = f.read_text(errors="replace")
        for n, l in enumerate(t.splitlines(), 1):
            m = rx.search(l)
            if m:
                err.append(f"pattern '{m.group(0)}': {f.relative_to(DIST)}:{n}")
        if f.suffix in (".html", ".js", ".css") and f.parent == DIST or f.name == "emulator.html":
            for u in re.findall(r"https?://[^\s\"'<>)`]+", t):
                if not u.startswith(EXTERNAL_OK + (EXTERNAL_PROJECTS if f.name == "projects.html" else ())):
                    err.append(f"external address: {f.relative_to(DIST)}: {u}")
            if re.search(r"""src=["']https?://|<link[^>]*href=["']https?://|url\(["']?https?://|import[^;]*["']https?://""", t):
                err.append(f"resource from another domain: {f.relative_to(DIST)}")
    # code of the devices served to the visitor: Python of the emulator and archives of the application (app-*.zip)
    for f in sorted(DIST.glob("emu/*/*.py")):
        for n, l in enumerate(f.read_text(errors="replace").splitlines(), 1):
            m = rx.search(l)
            if m:
                err.append(f"pattern '{m.group(0)}': {f.relative_to(DIST)}:{n}")
    for z in sorted(DIST.glob("emu/*/app-*.zip")):
        with zipfile.ZipFile(z) as zf:
            for name in zf.namelist():
                if not name.endswith((".py", ".txt", ".json", ".md", ".cfg", ".toml")):
                    continue
                for n, l in enumerate(zf.read(name).decode(errors="replace").splitlines(), 1):
                    m = rx.search(l)
                    if m:
                        err.append(f"pattern '{m.group(0)}': {z.relative_to(DIST)}!{name}:{n}")
    for f in DIST.rglob("*.pdf"):
        s = subprocess.run(["strings", str(f)], capture_output=True, text=True).stdout
        m = rx.search(s)
        if m:
            err.append(f"pattern '{m.group(0)}' in the PDF {f.relative_to(DIST)}")
    # public files served outside the gate (pub/): allow list by hash
    public = json.loads((HERE / "emu" / "public_files.json").read_text())["files"]
    n_pub = 0
    for f in sorted(DIST.glob("pub/**/*")):
        if f.is_dir():
            continue
        n_pub += 1
        rel = f.relative_to(DIST).as_posix()
        if not re.fullmatch(r"pub/pyodide-[0-9a-f]{16}/[^/]+", rel):
            err.append(f"public file outside the pub/pyodide-<digest>/ pattern: {rel}")
        elif public.get(f.name, {}).get("sha256") != hashlib.sha256(f.read_bytes()).hexdigest():
            err.append(f"public file missing from emu/public_files.json (or different hash): {rel}")
    print(f"{n_pub} public files (pub/) checked")
    # seeds of private test sets (private checks module)
    seed_check = getattr(checks_common.private(), "seed_check", None)
    if seed_check is not None:
        vectors = public_mnemonics()
        with tempfile.TemporaryDirectory() as d:
            for f in files + [DIST / "library" / "index.json"]:
                if f.exists() and f.suffix in (".json", ".js", ".html"):
                    dest = Path(d) / f.relative_to(DIST).with_suffix(".json" if f.suffix == ".json" else ".txt")
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    text = f.read_text(errors="replace")
                    for m in vectors:   # public mnemonics, removed before the check
                        text = re.sub(r"[^a-z]+".join(map(re.escape, m.split())), " ", text)
                    if f.name == "index.json":   # real photos published with consent: their seed is public
                        idx = json.loads(text)
                        idx["pages"] = [q for q in idx.get("pages", []) if q.get("license") != "open-training-dataset"
                                        and q.get("origin") != "project"]
                        text = json.dumps(idx)
                    dest.write_text(text)
            err += seed_check(d)
    else:
        print("seed check: skipped (no private checks module)")
    print(f"{len(files)} site files checked; {len(err)} finding(s)")
    for e in err:
        print("  x", e)
    sys.exit(1 if err else 0)


if __name__ == "__main__":
    main()
