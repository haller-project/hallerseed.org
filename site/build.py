#!/usr/bin/env python3
"""
Assembles the static site into DIST (default: SITE_BUILD_DIR, else var/dist.new in the repository).

    python site/build.py [DIST] [--config FILE] [--library DIR] [--contrib DIR] [--emu-build DIR] [--assets DIR]
                         [--no-emu]

- pages/ (HTML, CSS, JS of the site) copied to the root, then the assets that are not kept in the repository
  (--assets, default ASSETS_DIR: crops of real handwriting photos shown on the home page, img/writing/*.jpg) copied
  over them; without them these images are missing;
- emu/assembler.py: service worker at the root, emulator page, device modules and the prebuilt emulator files in emu/
  (--emu-build, default EMU_BUILD_DIR; without it, or with --no-emu, the site is built without emulators);
- test library (index.json, img/, thumb/; --library, default LIBRARY_DIR) copied into library/ (real copy: the
  output must be self-contained);
- published contributed photos (--contrib, default CONTRIB_DIR: export of the reviewed contributions, same layout)
  added to the library, source "contributed".
Content checks: check.py (run at the end; exit code 1 on any finding). The served directory is replaced only by a
deployment script of the operator, after check.py and opsec_check.py.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import settings  # noqa: E402

settings.load()
VAR = HERE.parent / "var"


# fields of the library index that are not served (build of the reader that produced the expected results, notes on
# how a test page was generated)
INTERNAL_PAGE_FIELDS = {"shot", "font", "ink"}
INTERNAL_READING_FIELDS = {"commit"}


# terms of the page titles brought to the vocabulary of the site filters (indexes made before this vocabulary)
TITLE_TERMS = [("SeedSigner backup card", "SeedSigner card"), ("Haller printable card", "Haller card"),
          ("hard shot", "hard to read"), ("ruled paper", "lined paper")]


def public_title(t: str) -> str:
    for a, b in TITLE_TERMS:
        t = t.replace(a, b)
    return t


def public_summary(s: str) -> str:
    """Reading summary without the status, which is shown next to it by its label: "Verified: 12 words read, ..."
    becomes "12 words read, ..."; "No seed: not 12 or 24 words" becomes "Not 12 or 24 words"."""
    for prefix in ("Verified: ", "No seed: "):
        if s.startswith(prefix):
            s = s[len(prefix):]
            break
    else:
        if s.startswith("Not verified (confidence ") and "): " in s:
            s = s.split("): ", 1)[1]
    return s[:1].upper() + s[1:]


# Reading summary matched with what is written on the page: the engine says ABSENT when it does not find the
# fingerprint or the code, even when they are written, and may read other marks (printed hint of a card, check
# code) as a fingerprint or a code that the page does not carry.
WRITTEN_NOT_FOUND = {"no fingerprint": "fingerprint not found", "no Word Check Code": "Word Check Code not found"}
NOT_WRITTEN_READ = {"fingerprint does not match": "no fingerprint on the page; other marks read as one",
                "fingerprint unreadable": "no fingerprint on the page; other marks read as one",
                "Word Check Code does not match": "no Word Check Code on the page; other marks read as one",
                "Word Check Code unreadable": "no Word Check Code on the page; other marks read as one"}


def page_summary(s: str, page: dict) -> str:
    parts = s.split(", ")
    for i, t in enumerate(parts):
        key = "fingerprint" if "fingerprint" in t else "code" if "Word Check Code" in t else None
        if key is None or page.get(key) is None:
            continue
        t0 = t if t.startswith("Word") else t[:1].lower() + t[1:]
        if page[key] and t0 in WRITTEN_NOT_FOUND:
            new_text = WRITTEN_NOT_FOUND[t0]
        elif not page[key] and t0 in NOT_WRITTEN_READ:
            new_text = NOT_WRITTEN_READ[t0]
        else:
            continue
        parts[i] = new_text[:1].upper() + new_text[1:] if i == 0 else new_text
    return ", ".join(parts)


def public_index(idx: dict) -> dict:
    out = {k: v for k, v in idx.items() if k not in ("engine",)}
    out["pages"] = []
    for p in idx.get("pages", []):
        q = {k: v for k, v in p.items() if k not in INTERNAL_PAGE_FIELDS}
        if isinstance(q.get("title"), str):
            q["title"] = public_title(q["title"])
        q["expected"] = {d: ({k: v for k, v in e.items() if k not in INTERNAL_READING_FIELDS} if e else e)
                         for d, e in (p.get("expected") or {}).items()}
        for e in q["expected"].values():
            if e and isinstance(e.get("summary"), str):
                e["summary"] = page_summary(public_summary(e["summary"]), p)
        out["pages"].append(q)
    return out


VERSIONED = (".js", ".css", ".webp", ".png", ".jpg", ".svg", ".pdf", ".json")


def add_versions(base: Path, dirs=("img", "card", "vendor")):
    """
        Adds ?v=<content hash> to the references to static resources in the pages and scripts of `base` (top-level
        .html and .js files): a browser or an intermediate cache can no longer serve an old version of a changed
        resource. Resources: top-level files and files under `dirs`. References built by code (library images) and
        the internal imports of the vendored libraries are not changed.
    """
    import hashlib
    import re
    files = [f for f in list(base.iterdir()) + [g for d in dirs if (base / d).is_dir() for g in (base / d).rglob("*")]
                if f.is_file() and f.suffix in VERSIONED]
    if not files:
        return
    names = sorted((f.relative_to(base).as_posix() for f in files), key=len, reverse=True)
    pattern = re.compile(r"""(?P<av>["'(=\s,])(?P<pt>\./)?(?P<ch>""" + "|".join(re.escape(k) for k in names)
                       + r""")(?:\?v=[0-9a-f]{10})?(?P<ap>["')\s#,])""")
    # Passes repeated until stable: the hash of a rewritten file (emulator.js, which imports the device modules) is
    # computed again after the rewrite, so that the page that references it changes too.
    for _ in range(6):
        hashes = {f.relative_to(base).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()[:10] for f in files}
        changed = False
        for f in base.iterdir():
            if f.is_file() and f.suffix in (".html", ".js"):
                t = f.read_text()
                n = pattern.sub(lambda m: f"{m['av']}{m['pt'] or ''}{m['ch']}?v={hashes[m['ch']]}{m['ap']}", t)
                if n != t:
                    f.write_text(n)
                    changed = True
        if not changed:
            return
    raise SystemExit(f"add_versions({base}): unstable hashes (circular references)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dist", nargs="?", default=os.environ.get("SITE_BUILD_DIR") or str(VAR / "dist.new"))
    ap.add_argument("--config", help="configuration file (settings.py)")
    ap.add_argument("--library", default=os.environ.get("LIBRARY_DIR", ""))
    ap.add_argument("--contrib", default=os.environ.get("CONTRIB_DIR", ""))
    ap.add_argument("--emu-build", default=os.environ.get("EMU_BUILD_DIR", ""))
    ap.add_argument("--assets", default=os.environ.get("ASSETS_DIR", ""))
    ap.add_argument("--no-emu", action="store_true")
    a = ap.parse_args()
    no_emu = a.no_emu or not a.emu_build
    dist = Path(a.dist)
    if dist.exists() and any(dist.iterdir()) and not (dist / "index.html").exists():
        raise SystemExit(f"{dist} is not empty and holds no built site: refusing to replace it")
    if dist.exists() and not a.no_emu:
        shutil.rmtree(dist)   # full assembly: nothing of a previous assembly is left
    dist.mkdir(parents=True, exist_ok=True)
    for f in (HERE / "pages").iterdir():
        if f.is_file():
            shutil.copy2(f, dist / f.name)
        elif f.is_dir():
            shutil.copytree(f, dist / f.name, dirs_exist_ok=True, ignore=shutil.ignore_patterns("README.md", "SHA256SUMS"))
    if a.assets and Path(a.assets).is_dir():
        shutil.copytree(a.assets, dist, dirs_exist_ok=True)
    if not no_emu:
        subprocess.run([sys.executable, str(HERE / "emu" / "assembler.py"), str(dist), "--build", a.emu_build],
                       check=True, stdout=subprocess.DEVNULL)
    else:
        print("built without emulators (no --emu-build)")
    lib = Path(a.library) if a.library else None
    if lib is not None and (lib / "index.json").exists():
        dst = dist / "library"
        dst.mkdir(exist_ok=True)
        idx = json.loads((lib / "index.json").read_text())
        contrib = Path(a.contrib) if a.contrib else None
        if contrib is not None and (contrib / "index.json").exists():
            pages = json.loads((contrib / "index.json").read_text())["pages"]
            for q in pages:
                q["source"] = "contributed"
                q["license"] = q.get("license") or "CC0-1.0"
            idx["pages"] = idx["pages"] + pages
            for sub in ("img", "thumb"):
                shutil.copytree(contrib / sub, dst / sub, dirs_exist_ok=True)
            print(f"{len(pages)} contributed photo(s) added")
        (dst / "index.json").write_text(json.dumps(public_index(idx), ensure_ascii=False, separators=(",", ":")))
        for sub in ("img", "thumb"):
            shutil.copytree(lib / sub, dst / sub, dirs_exist_ok=True)
    add_versions(dist)
    if (dist / "emu").is_dir():
        add_versions(dist / "emu", dirs=("esp32", "pi"))   # device modules imported by emulator.js
    r = subprocess.run([sys.executable, str(HERE / "check.py"), str(dist)], capture_output=True, text=True)
    print("\n".join(l for l in r.stdout.splitlines() if "checked" in l) or r.stderr[-300:])
    print(dist)
    sys.exit(r.returncode)


if __name__ == "__main__":
    main()
