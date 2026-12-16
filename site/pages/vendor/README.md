# Vendored libraries (unmodified)

| Library | Version | License | npm package (SHA-256 of the archive) | Files |
|---|---|---|---|---|
| @noble/secp256k1 | 2.3.0 | MIT | noble-secp256k1-2.3.0.tgz | index.js |
| @noble/hashes | 1.8.0 | MIT | noble-hashes-1.8.0.tgz | esm/legacy.js (RIPEMD-160), _md.js, utils.js, crypto.js |
| English BIP39 word list | official | — | bitcoin/bips bip-0039/english.txt | bip39-english.txt |
| Patrick Hand font (Patrick Wagesreiter) | 1.003 | SIL OFL 1.1 (`fonts/OFL.txt`) | Google Fonts `PatrickHand-Regular.ttf` (SHA-256 0f173b3e6cb6d1af25babf7f0057c5ac4ee11f9992b0469bb817e967ef4ad0fc) | fonts/PatrickHand-caps.woff2 |

Only change: in `noble-hashes/utils.js`, the import `'@noble/hashes/crypto'` (package name) is replaced by
`'./crypto.js'` (the same file of the package), because browsers do not resolve package names. `SHA256SUMS` holds
the sum of the changed file.
SHA-256 of the archives and of the files: `SHA256SUMS` (files) and below (archives).
PBKDF2-HMAC-SHA512, HMAC-SHA512 and SHA-256: WebCrypto of the browser.

    e8a765d92c04faaccba8776411c5038cb195f812ee629fce07e1d2e6aec80ea0  noble-hashes-1.8.0.tgz
    275ddff241df275379eab88190f3400cd0ef5c5172de9b5acd711bc7bc67c280  noble-secp256k1-2.3.0.tgz

Patrick Hand font: subset 0-9, A-Z and space as WOFF2 (`pyftsubset --unicodes=U+0030-0039,U+0041-005A,U+0020
--flavor=woff2 --layout-features='*' --name-IDs='*'`), the only change; used for the numbers and the words of the
Read step of the diagram (`diagram.js`, `style.css`). The font declares no Reserved Font Name.
