#!/usr/bin/env python3
"""
Assemble the emulator part of the static site into DIST (called by site/build.py, or by hand for tests).

    assembler.py DIST --build DIR [--pi-branch BRANCH]

Writes:
  DIST/coi-sw.js                      service worker (root of the site: its scope is its own directory)
  DIST/emu/coi.js, emulator.html, emulator.js
  DIST/emu/esp32/esp32.js             device module of the ESP32-P4 emulator (devices/esp32/esp32.js)
  DIST/emu/esp32/<compiled files>     BUILD/esp32-integration/ (esp32emu.js, esp32emu.wasm, emu_boot.py,
                                      haller_app.py, bench_mp.py, build.json); bench_mp.py and the "paced" flag
                                      of build.json serve the pacing: the emulators measure the speed of the
                                      browser and slow the reading down to the time it takes on the real device
  DIST/emu/pi/pi.js, pi-worker.js     device module of the Raspberry Pi Zero emulator (devices/pi/)
  DIST/emu/pi/<compiled files>        BUILD/pi/: bench_page.jpg (test page read once to measure the speed of the
                                      browser), the archive of one branch only and a
                                      manifest.json that lists only that branch, under the public branch name
                                      (default branch of BUILD/pi/manifest.json unless --pi-branch)
  DIST/pub/pyodide-<digest>/          BUILD/pi/pyodide/: the Pyodide distribution, served by the site server outside
                                      the password gate and cached by the CDN; every file must be listed with its
                                      sha256 in public_files.json (assembly stops otherwise); <digest> is computed
                                      from that list, so a changed file gets a new directory; manifest.json
                                      "pyodide_url" points to it

The scripts of the emulator page and the device modules (esp32.js, pi.js, pi-worker.js) are served without their
comments (strip_js_comments); the code itself is unchanged and is checked with `node --check` when node is
available. Same for the Python of the emulation layer, without its
comments and docstrings: the .py files of the ESP32 directory and emu/*.py inside the Pi archive (strip_py), whose
entries get a fixed date (ZIP_DATE). The Pi manifest lists the served files only (archive, bench page), with
the size and SHA-256 of the files written here.

Precompressed .gz files and the demo/ pages of BUILD/pi are not copied (a static host compresses by itself; the
photos of the site belong to its own library). BUILD holds the emulators compiled from the public repositories of
the project (SeedSigner with Haller and its ESP32-P4 port); the site serves the same files under emu/. Prints a JSON
summary (files, bytes).
"""
import argparse
import ast
import hashlib
import json
import io
import shutil
import subprocess
import tokenize
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
PUBLIC_BRANCH = "handwritten-seed"   # name of the branch of the public repository
ESP32_FILES = ["esp32emu.js", "esp32emu.wasm", "emu_boot.py", "haller_app.py", "bench_mp.py", "build.json"]


def strip_js_comments(src: str) -> str:
    """JavaScript without // and /* */ comments. Strings, template literals (with ${} nesting) and regular expression
    literals are copied as they are; blank lines left by the comments are dropped."""
    out, i, n = [], 0, len(src)
    stack = []                       # template literal nesting: brace depth at each ${
    depth = 0
    last = ""                        # last significant character, to tell a regex from a division
    while i < n:
        c = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if c == "/" and nxt == "/":
            j = src.find("\n", i)
            i = n if j < 0 else j
            continue
        if c == "/" and nxt == "*":
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        if c in "'\"":
            j = i + 1
            while j < n and src[j] != c:
                j += 2 if src[j] == "\\" else 1
            out.append(src[i:j + 1]); i = j + 1; last = c
            continue
        if c == "`" or (c == "}" and stack and depth == stack[-1]):
            if c == "}":
                stack.pop()
            j = i + 1
            while j < n:
                if src[j] == "\\":
                    j += 2; continue
                if src[j] == "`":
                    break
                if src[j] == "$" and j + 1 < n and src[j + 1] == "{":
                    stack.append(depth); j += 1
                    break
                j += 1
            out.append(src[i:j + 1]); i = j + 1; last = "`"
            continue
        if c == "/" and (last == "" or last in "(,=:[!&|?{};+-*%<>~^" or out and "".join(out[-8:]).rstrip().endswith(
                ("return", "typeof", "case"))):
            j, cls = i + 1, False
            while j < n and (src[j] != "/" or cls):
                if src[j] == "\\":
                    j += 1
                elif src[j] == "[":
                    cls = True
                elif src[j] == "]":
                    cls = False
                j += 1
            j += 1
            while j < n and src[j].isalpha():
                j += 1
            out.append(src[i:j]); i = j; last = "/"
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        out.append(c)
        if not c.isspace():
            last = c
        i += 1
    lines = [l.rstrip() for l in "".join(out).split("\n")]
    return "\n".join(l for l in lines if l.strip()) + "\n"


def strip_py_comments(src: str) -> str:
    """Python without its # comments (tokenize: strings and code untouched, line numbers of the code kept except for
    the lines that only held a comment, which are dropped). Runs under CPython and MicroPython alike."""
    lines = src.splitlines(keepends=True)
    cuts = {}
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT:
            cuts[tok.start[0] - 1] = tok.start[1]
    out = []
    for i, line in enumerate(lines):
        if i in cuts:
            kept = line[:cuts[i]].rstrip()
            if not kept.strip():
                continue
            line = kept + "\n"
        out.append(line)
    return "".join(out)


def strip_py_docstrings(src: str) -> str:
    """Python without the docstrings of its module, classes and functions (development notes). A
    docstring is removed only when it fills whole lines; a body left empty gets `pass`. The other lines are copied
    as they are, so the result runs under CPython and MicroPython alike."""
    lines = src.splitlines(keepends=True)
    drop, passes = set(), {}
    for node in ast.walk(ast.parse(src)):
        if not isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) or not node.body:
            continue
        doc = node.body[0]
        if not (isinstance(doc, ast.Expr) and isinstance(doc.value, ast.Constant) and isinstance(doc.value.value, str)):
            continue
        first, last = doc.lineno - 1, doc.end_lineno - 1
        indent = lines[first][:len(lines[first]) - len(lines[first].lstrip())]
        if doc.col_offset != len(indent) or lines[last][doc.end_col_offset:].strip() not in ("", ";"):
            continue
        drop.update(range(first, last + 1))
        if len(node.body) == 1 and not isinstance(node, ast.Module):
            passes[first] = indent + "pass\n"
    out = [passes.get(i, "") if i in drop else line for i, line in enumerate(lines)]
    return "".join(out)


def strip_py(src: str, name: str) -> str:
    """strip_py_comments then strip_py_docstrings, checked by compile()."""
    text = strip_py_docstrings(strip_py_comments(src))
    compile(text, name, "exec")
    return text


ZIP_DATE = (1980, 1, 1, 0, 0, 0)   # fixed date of every entry: no local time of the build in the archive


def strip_zip_py(src: Path, dst: Path, prefix: str) -> None:
    """Copy of the archive src where the Python files under `prefix` (emulation layer) lose their comments and
    docstrings; every entry gets the same fixed date."""
    with zipfile.ZipFile(src) as zi, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zo:
        for it in zi.infolist():
            data = zi.read(it)
            if it.filename.startswith(prefix) and it.filename.endswith(".py"):
                data = strip_py(data.decode(), it.filename).encode()
            elif it.filename.endswith("/haller-weights.json"):
                # the engine only reads "weights" (SHA-256 of the blob): release links and states are not served
                m = json.loads(data)
                data = json.dumps({k: m[k] for k in ("version", "weights") if k in m}, indent=1).encode()
            info = zipfile.ZipInfo(it.filename, ZIP_DATE)
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, it.external_attr
            zo.writestr(info, data)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dist")
    ap.add_argument("--build", required=True, help="directory of the prebuilt emulator files")
    ap.add_argument("--pi-branch", default="")
    a = ap.parse_args()
    dist, web, app = Path(a.dist), Path(a.build), HERE / "devices"
    emu = dist / "emu"
    copied = []

    def cp(src: Path, dst: Path):
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied.append((str(dst.relative_to(dist)), dst.stat().st_size))

    for d in (emu, dist / "pub"):
        if d.exists():
            shutil.rmtree(d)

    def cp_js(src: Path, dst: Path):
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(strip_js_comments(src.read_text()))
        if shutil.which("node"):
            subprocess.run(["node", "--check", str(dst)], check=True)
        copied.append((str(dst.relative_to(dist)), dst.stat().st_size))

    # pages and scripts of the emulator page: scripts served without their comments
    cp_js(HERE / "coi-sw.js", dist / "coi-sw.js")
    for f in ("coi.js", "emulator.js"):
        cp_js(HERE / f, emu / f)
    cp(HERE / "emulator.html", emu / "emulator.html")
    cp_js(app / "esp32" / "esp32.js", emu / "esp32" / "esp32.js")
    for f in ESP32_FILES:
        src = web / "esp32-integration" / f
        if src.is_file() and f.endswith(".py"):
            dst = emu / "esp32" / f
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_text(strip_py(src.read_text(), f))
            copied.append((str(dst.relative_to(dist)), dst.stat().st_size))
        elif f == "build.json" and src.is_file():
            # served build description: identifier and pacing flag only (no installation time, no host data)
            meta = json.loads(src.read_text())
            dst = emu / "esp32" / f
            dst.write_text(json.dumps({"id": meta.get("id"), "paced": bool(meta.get("paced"))}))
            copied.append((str(dst.relative_to(dist)), dst.stat().st_size))
        elif src.is_file():
            cp(src, emu / "esp32" / f)
        elif f not in ("bench_mp.py",):
            raise SystemExit(f"missing {src}")

    for f in ("pi.js", "pi-worker.js"):
        cp_js(app / "pi" / f, emu / "pi" / f)
    manifest = json.loads((web / "pi" / "manifest.json").read_text())
    apps = manifest.get("apps") or {manifest.get("branch"): manifest}
    branch = a.pi_branch or manifest.get("default") or manifest.get("branch")
    if branch not in apps:
        raise SystemExit(f"branch {branch} not in {sorted(apps)}")
    entry = apps[branch]
    (emu / "pi").mkdir(parents=True, exist_ok=True)
    strip_zip_py(web / "pi" / entry["app"], emu / "pi" / entry["app"], "emu/")
    copied.append((f"emu/pi/{entry['app']}", (emu / "pi" / entry["app"]).stat().st_size))
    cp(web / "pi" / "bench_page.jpg", emu / "pi" / "bench_page.jpg")
    served = {}                      # manifest "files": the files served here only, with their size and SHA-256
    for name in (entry["app"], "bench_page.jpg"):
        data = (emu / "pi" / name).read_bytes()
        served[name] = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    # Pyodide: public files (public_files.json), served outside the password gate under a versioned directory
    # pub/pyodide-<digest>/ (immutable, cached by the CDN); the manifest points the worker to it.
    allowed = json.loads((HERE / "public_files.json").read_text())["files"]
    pyo = sorted(f for f in (web / "pi" / "pyodide").iterdir() if f.is_file() and not f.name.endswith(".gz"))
    for f in pyo:
        h = hashlib.sha256(f.read_bytes()).hexdigest()
        if allowed.get(f.name, {}).get("sha256") != h:
            raise SystemExit(f"{f} is not listed in public_files.json (sha256 {h})")
    digest = hashlib.sha256("".join(f"{allowed[f.name]['sha256']}  {f.name}\n" for f in pyo).encode()).hexdigest()[:16]
    for f in pyo:
        cp(f, dist / "pub" / f"pyodide-{digest}" / f.name)
    # the demo pages of the build (demo/, demo_pages) and the archives of the other builds are not served: left out
    small = {k: v for k, v in manifest.items() if k not in ("apps", "default", "files", "demo_pages")}
    # the app is listed under the name of the branch of the public repository
    small.update({"apps": {PUBLIC_BRANCH: entry}, "default": PUBLIC_BRANCH, "pyodide_url": f"../../pub/pyodide-{digest}/",
                  "files": served, "branch": PUBLIC_BRANCH, "commit": entry.get("commit"), "app": entry["app"]})
    (emu / "pi" / "manifest.json").write_text(json.dumps(small, indent=1))
    copied.append(("emu/pi/manifest.json", (emu / "pi" / "manifest.json").stat().st_size))

    print(json.dumps({"dist": str(dist), "files": len(copied), "bytes": sum(s for _, s in copied),
                      "pi_branch": branch, "pi_commit": entry.get("commit")}, indent=1))


if __name__ == "__main__":
    main()
