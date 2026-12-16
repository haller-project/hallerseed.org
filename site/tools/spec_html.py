"""Served rendering of the Word Check Code (WCC) draft specification and of its test vectors.

    uv run --no-project --with markdown python site/tools/spec_html.py DRAFT.md VECTORS.json

DRAFT.md is the Markdown source of the draft and VECTORS.json its test vectors (the file the site serves as
check-code-vectors.json). The draft is edited outside this repository until it is submitted; spec.html is its
published form.

Writes site/pages/spec.html (page of the site) and site/pages/check-code-vectors.json (copy of the vectors of the
specification). For the site, a status banner is inserted after the preamble, the section "Reference
implementation" describes the files served by the site, and the https:// addresses of the section "Related work"
become "source" links to the official repositories cited (allow list SOURCES_OK, the same as in site/check.py; any
other address stops the rendering). Run again after any change of the draft or of the vectors.
"""
import json
import re
from pathlib import Path

import markdown

import sys

ROOT = Path(__file__).resolve().parents[1]
SOURCES_OK = ("https://github.com/bitcoin/bips/", "https://github.com/satoshilabs/slips/", "https://electrum.readthedocs.io/",
              "https://github.com/lightningnetwork/lnd/", "https://github.com/SeedSigner/seedsigner/")
PAGES = ROOT / "pages"

STATUS = ("> Experimental proposal, version 0.1.0. It has not been submitted to the BIP process and has no BIP "
          "number. Comments are welcome.")
IMPLEMENTATION = """## Reference implementation

- [`seed.js`](seed.js), served by this site: BIP39 mnemonic, fingerprint and code in the browser (encoding).
- [`check-code-vectors.json`](check-code-vectors.json): all test vectors of this specification (`vectors.json`).

"""


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    draft, vectors = Path(sys.argv[1]), Path(sys.argv[2])
    md = draft.read_text()
    md = re.sub(r"(Authors?: [^<\n]+?) <[^>\n]+@[^>\n]+>", r"\1", md)   # no e-mail address on the site
    md = re.sub(r"(\A```\n.*?\n```\n)", lambda m: m.group(1) + "\n" + STATUS + "\n", md, count=1, flags=re.S)
    md = re.sub(r"## Reference implementation\n.*?(?=## Test vectors)", IMPLEMENTATION, md, count=1, flags=re.S)
    assert STATUS in md and "seed.js" in md, "unexpected structure of the draft"
    md = md.replace("`vectors.json` contains", "[`check-code-vectors.json`](check-code-vectors.json) contains")
    # links to the official sources cited (allow list of site/check.py, EXTERNAL_OK); any other link is refused
    def source(m):
        url = m.group(1)
        assert url.startswith(SOURCES_OK), f"external address not allowed: {url}"
        return f"([source]({url}))"
    md = re.sub(r"\((https://[^)\s]+)\)", source, md)
    assert "http://" not in md, "plain http address left"
    body = markdown.markdown(md, extensions=["tables", "fenced_code"])
    body = body.replace("<table>", '<div class="scroll"><table>').replace("</table>", "</table></div>")
    page = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<script src="emu/coi.js"></script>
<link rel="stylesheet" href="style.css">
<link rel="icon" href="icon.svg" type="image/svg+xml">
<title>Word Check Code — draft specification</title>
<meta name="description" content="Draft specification of the Word Check Code (WCC), an experimental error-correcting check for BIP39 backups.">
</head>
<body data-page="check-code">
<header id="top"></header>
<main class="wrap text spec">
<p class="small"><a href="check-code.html">← The check code, explained</a></p>
<!-- generated from the draft; do not edit by hand -->
{body}
</main>
<footer id="foot"></footer>
<script type="module" src="common.js"></script>
</body>
</html>
"""
    (PAGES / "spec.html").write_text(page)
    v = json.loads(vectors.read_text())
    (PAGES / "check-code-vectors.json").write_text(json.dumps(v, indent=1, ensure_ascii=False) + "\n")
    print(f"spec.html ({len(page)} bytes), {len(v['valid'])} encoding vectors, "
          f"{len(v['verify']) + len(v['correct']) + len(v['missing_word'])} decoding cases")


if __name__ == "__main__":
    main()
