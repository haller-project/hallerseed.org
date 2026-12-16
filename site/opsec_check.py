#!/usr/bin/env python3
"""
Blocking check of everything the site serves: `opsec_check.py DIST [--max N] [--json]`.

Nothing served may contain a private path, a local network address, a time zone, or any pattern of the private
checks module of the operator (SITE_PRIVATE_CHECKS, see checks_common.py), nor anything its line detector reports.

Walks the whole of DIST, file by file, including:
- the path of every file (directories and name);
- text files (HTML, JS, CSS, SVG, JSON, Python, TXT) line by line; minified lines are split at JSON/JS separators;
- archives (zip, whl): names and contents of the entries, dates of the entries; binaries inside an archive and served
  binaries (wasm) through their printable strings (`strings -n 6`), keeping only strings that look like text;
- metadata of images and PDF files (exiftool), and the text of PDF files (pdftotext);
- the Pyodide distribution under `pub/` is not read (check.py compares every file with the SHA-256 listed in
  emu/public_files.json, taken from the official distribution); only its paths are checked.

Exemptions are few, each with its reason, in EXEMPTIONS (plus those of the private module). Exit code 1 on any
finding: a deployment must then refuse to publish.
"""
import fnmatch
import io
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import checks_common  # noqa: E402

# (glob on the location "file" or "archive!entry", regex of the accepted line, reason[, scope]); scope "extra": the
# entry silences only the line detector of the private module, never the patterns
EXEMPTIONS = [
    ("vendor/**", r"Paul Miller|paulmillr", "author of the noble libraries (MIT license)"),
    ("vendor/fonts/OFL.txt", r".*", "official text of the SIL Open Font License of the font"),
    ("emu/pi/app-*.zip!deps/**", r".*", "third-party Python packages copied unmodified (embit, qrcode, urtypes): "
     "their own wording", "extra"),
    ("emu/esp32/esp32emu.js", r"[/]home[/]web_user", "home directory created by the Emscripten runtime"),
    ("emu/esp32/esp32emu.wasm*", r"~/\.micropython/lib", "default module path of MicroPython"),
    ("spec.html", r"Spanish list", "quotes a word of the Spanish BIP39 list"),
    ("install.html", r"https://github\.com/haller-project/", "links to the public repositories"),
]

TEXT = {".html", ".js", ".mjs", ".css", ".svg", ".json", ".txt", ".py", ".md", ".xml", ".toml", ".cfg", ".ini", ".sh",
        ".pot", ".po", ".csv", ".yml", ".yaml", ".c", ".h", ".typed", ".in"}
MEDIA = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".pdf", ".svg", ".woff2", ".ico"}
ARCHIVES = {".zip", ".whl"}
RX = None
EXTRA = None


def exemptions():
    return EXEMPTIONS + list(getattr(checks_common.private(), "EXEMPTIONS", []) or [])


def exempt(where: str, line: str, kind: str = "pattern") -> bool:
    base = re.sub(r"(:\d+(#\d+)?| \((strings|text)\)| \[[^\]]*\])+$", "", where)
    for e in exemptions():
        g, rx = e[0], e[1]
        scope = e[3] if len(e) > 3 else "all"
        if scope == "extra" and kind == "pattern":
            continue
        if fnmatch.fnmatch(base, g) and re.search(rx, line):
            return True
    return False


def findings(line: str):
    out = []
    m = RX.search(line)
    if m:
        out.append(("pattern", m.group(0)))
    if EXTRA is not None:
        out += [(k, x) for k, x in EXTRA(line)]
    return out


def textlike(s: str) -> bool:
    """A printable string from a binary that reads as text (identifier, message, path), not as random bytes."""
    s = s.strip()
    if len(s) < 6:
        return False
    good = sum(c.isalnum() or c in " _-./:'%,()" for c in s)
    return good / len(s) >= 0.85 and re.search(r"[A-Za-z]{3}", s) is not None


class Report:
    def __init__(self):
        self.items = []
        self.files = 0

    def line(self, where: str, line: str):
        for kind, x in findings(line):
            if not exempt(where, line, kind):
                self.items.append((where, kind, x, line.strip()[:160]))

    def text(self, where: str, t: str):
        for n, l in enumerate(t.splitlines(), 1):
            if len(l) > 2000:   # minified line: split at separators so that no word is cut
                for i, part in enumerate(re.split(r"(?<=[,;{}\[\]])", l)):
                    if part.strip():
                        self.line(f"{where}:{n}#{i}", part)
            else:
                self.line(f"{where}:{n}", l)

    def strings(self, where: str, data: bytes):
        s = subprocess.run(["strings", "-n", "6"], input=data, capture_output=True).stdout.decode("latin-1")
        try:
            s = s.encode("latin-1").decode("utf-8")
        except UnicodeDecodeError:
            pass
        self.text(where + " (strings)", "\n".join(x for x in s.splitlines() if textlike(x)))

    def path(self, rel: str):
        for kind, x in findings(rel.replace("/", " ")):
            if not exempt(rel, rel, kind):
                self.items.append((rel, "path: " + kind, x, rel))


def as_text(data: bytes):
    if b"\0" in data[:8000]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def archive(r: Report, rel: str, data: bytes):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        dates = set()
        for it in z.infolist():
            where = f"{rel}!{it.filename}"
            r.path(where)
            dates.add(it.date_time)
            if it.is_dir():
                continue
            d = z.read(it)
            t = as_text(d)
            if t is not None:
                r.text(where, t)
            elif Path(it.filename).suffix in (".so", ".wasm", ".pyc", ".mpy", ".bin", ""):
                r.strings(where, d)
        if dates - {(1980, 1, 1, 0, 0, 0)}:
            r.items.append((rel, "entry dates", f"{len(dates)} distinct dates", str(sorted(dates)[:3])))


def metadata(r: Report, dist: Path, files):
    """exiftool on images and PDF files, in batches: every text value goes through the detectors; a served image
    carries no capture date, software, author or position."""
    for i in range(0, len(files), 200):
        batch = files[i:i + 200]
        p = subprocess.run(["exiftool", "-j", "-a", "-G1", "-q", "-q", *map(str, batch)], capture_output=True, text=True)
        try:
            items = json.loads(p.stdout or "[]")
        except ValueError:
            continue
        for it in items:
            rel = Path(it["SourceFile"]).relative_to(dist).as_posix()
            for k, v in it.items():
                grp = k.split(":")[0]
                if k == "SourceFile" or grp in ("ExifTool", "System", "File", "Composite"):
                    continue
                if grp in ("ExifIFD", "IFD0", "GPS", "XMP-exif", "XMP-xmp", "XMP-dc", "XMP-tiff", "XMP-photoshop",
                           "IPTC", "XMP-xmpMM") and not re.search(r"Orientation|ResolutionUnit|[XY]Resolution|"
                                                                  r"ColorSpace|ExifVersion|YCbCrPositioning|"
                                                                  r"ExifImage(Width|Height)|Format", k):
                    r.items.append((rel, "metadata", k, str(v)[:120]))
                    continue
                if isinstance(v, str):
                    r.line(f"{rel} [{k}]", v)


def main(argv):
    global RX, EXTRA
    checks_common.require_private()
    print(checks_common.describe(), file=sys.stderr)
    RX = checks_common.patterns(opsec=True)
    EXTRA = getattr(checks_common.private(), "line_findings", None)
    dist = Path(argv[0]).resolve()
    r = Report()
    media = []
    for f in sorted(p for p in dist.rglob("*") if p.is_file()):
        rel = f.relative_to(dist).as_posix()
        r.files += 1
        r.path(rel)
        if rel.startswith("pub/pyodide-"):
            continue   # official Pyodide distribution, compared bit for bit by check.py
        suf = f.suffix.lower()
        if suf in MEDIA:
            media.append(f)
        data = f.read_bytes()
        if suf in ARCHIVES:
            archive(r, rel, data)
        elif suf == ".pdf":
            t = subprocess.run(["pdftotext", "-q", str(f), "-"], capture_output=True, text=True).stdout
            r.text(rel + " (text)", t)
            r.strings(rel, data)
        elif suf in TEXT:
            t = as_text(data)
            if t is None:
                r.strings(rel, data)
            else:
                r.text(rel, t)
        elif suf not in MEDIA:
            r.strings(rel, data)
    metadata(r, dist, media)
    if "--json" in argv:
        print(json.dumps(r.items, ensure_ascii=False, indent=0))
    else:
        lim = int(argv[argv.index("--max") + 1]) if "--max" in argv else 400
        for e in r.items[:lim]:
            print(" | ".join(e))
        if len(r.items) > lim:
            print(f"... {len(r.items) - lim} more")
    print(f"opsec_check: {r.files} served files checked, {len(r.items)} finding(s)", file=sys.stderr)
    return 1 if r.items else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
