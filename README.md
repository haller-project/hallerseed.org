# hallerseed.org

Source of [hallerseed.org](https://hallerseed.org), the site of the Haller project: a reader of handwritten BIP39
seeds for signing devices. The site explains how Haller works, runs SeedSigner emulators with Haller in the browser,
shows a library of test seeds, generates test seeds and printable cards, publishes the Word Check Code draft, and
receives photos of handwritten test seeds that visitors choose to share.

The live site is built and served from this repository, with a configuration that stays on the server (paths,
ports, password, statistics salt) and data that are not part of the code (the test library, the shared photos,
the compiled emulators).

Other repositories of the project: [haller](https://github.com/haller-project/haller) (models, training recipes,
releases) and [seedsigner-haller](https://github.com/haller-project/seedsigner-haller) (SeedSigner with Haller).

## Layout

| Path | What it is |
|---|---|
| `site/pages/` | pages, styles and browser scripts of the site (no build step: plain HTML, CSS and JavaScript modules) |
| `site/pages/vendor/` | vendored third-party libraries, unmodified (see its README) |
| `site/build.py` | assembles the site into one directory: pages, emulators, test library, versioned references |
| `site/emu/` | emulator page and its scripts, device modules (`devices/`), assembly of the prebuilt emulator files (`assembler.py`) |
| `site/check.py`, `site/opsec_check.py` | content checks run before every deployment (see "Checks") |
| `site/tools/spec_html.py` | renders the Word Check Code draft into `spec.html` and `check-code-vectors.json` |
| `server/` | site server: static files with the isolation headers the emulators need, relay of the contribution routes, optional password gate, usage statistics |
| `collect/` | contribution server: test seeds handed out to contributors, photos received, deletion links |
| `settings.py`, `config/example.env` | configuration (environment variables, or a file passed with `--config`) |
| `tests/` | tests (pytest) |

## Requirements

- Python 3.11 or later, and [uv](https://docs.astral.sh/uv/) (or pip with `requirements.txt`);
- for the build: `strings` (binutils); for `site/opsec_check.py` also `exiftool` and `pdftotext` (poppler-utils);
- optional: Node.js, to check the syntax of the served scripts during the build.

## Build and run locally

    uv sync
    uv run python site/build.py var/dist                        # the site, without emulators or library
    uv run python -m collect --config config/example.env &      # contribution server, 127.0.0.1:8826
    uv run python -m server --config config/example.env         # site server, http://127.0.0.1:8825

`config/example.env` keeps every state file under `var/` (ignored by git). Open http://127.0.0.1:8825: the pages
work, and the Contribute page hands out test seeds and stores the photos under `var/collect/`. To use other ports,
pass `--port` to each server and set `SITE_COLLECT` to the address of the contribution server.

The site server is meant to run behind a proxy (such as Cloudflare) that gives the visitor address in the header
`CF-Connecting-IP`; without it, the address of the connection is used for the hourly limits.

Three inputs are not in this repository:

- **Emulators** (`EMU_BUILD_DIR` or `--emu-build`): the Demo page runs SeedSigner in the browser. Its compiled files
  (the Raspberry Pi Zero app under Pyodide, the ESP32-P4 firmware as WebAssembly) are built from the public
  repositories of [SeedSigner with Haller](https://github.com/haller-project/seedsigner-haller) and of its
  [ESP32-P4 port](https://github.com/haller-project/seedsigner-haller/tree/handwritten-seed/tools/esp32p4);
  `site/emu/assembler.py` describes the expected layout. Without them the site is built without emulators.
- **Test library** (`LIBRARY_DIR`, `CONTRIB_DIR`): `index.json`, `img/` and `thumb/` of the test pages and of the
  reviewed contributions. Without them the library is empty.
- **Assets** (`ASSETS_DIR`, `--assets`): the two handwriting samples of the home page (`img/writing/capitals.jpg`,
  `lowercase.jpg`) are crops of real photos published in the test library; they are copied over the pages at build
  time. Without them these two images are missing.

## Tests

    uv run pytest

## Configuration

Every setting is an environment variable; `config/example.env` lists them with their meaning. A configuration file
can be passed with `--config FILE` (or `HALLERSEED_CONFIG=FILE`); variables already set in the environment win.

The password gate is on unless `SITE_GATE=off`. Set its password with `uv run python -m server --config FILE
set-password --generate`.

## Checks

`site/build.py` runs `site/check.py` on what it builds: no private path, local address or time zone in the texts
of the site; external links only to an allow list; the public files under `pub/` listed with their SHA-256 in
`site/emu/public_files.json` (official Pyodide distribution). `site/opsec_check.py` checks every served file the
same way, including archive entries, strings of binaries and image and PDF metadata. The live site is published only
when both exit with 0.

An operator adds its own patterns and a check of the seeds of its private test sets in a Python module outside this
repository, named by `SITE_PRIVATE_CHECKS`. Its interface is described in `site/checks_common.py`. It stays private
because a list of what must not leak would itself leak it.

## Privacy

What the site records is described on its [privacy page](https://hallerseed.org/privacy.html) (`site/pages/privacy.html`):
no access log, no address or user agent stored, usage statistics kept by the server itself with a daily salt, photos
re-encoded without metadata before they are written, and a personal deletion link for every photo.

## License

MIT (`LICENSE`). The vendored libraries keep their own licenses (MIT for the noble libraries, SIL Open Font License
for the Patrick Hand font).
