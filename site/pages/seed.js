// Test seeds in the browser: BIP39 mnemonic, BIP32 fingerprint of the words alone (empty passphrase) and the
// experimental six-letter Word Check Code (draft specification: spec.html).
// Cryptography: WebCrypto (SHA-256, PBKDF2-HMAC-SHA512, HMAC-SHA512) and vendored noble libraries (secp256k1 public
// key, RIPEMD-160), unmodified. Works in browsers and in Node >= 20 (globalThis.crypto).
import { getPublicKey } from "./vendor/noble-secp256k1/index.js";
import { ripemd160 } from "./vendor/noble-hashes/legacy.js";

const subtle = globalThis.crypto.subtle;
let WORDS = null;

export async function wordlist(loader) {
  if (!WORDS) {
    const text = loader ? await loader() : await (await fetch(new URL("./vendor/bip39-english.txt", import.meta.url))).text();
    WORDS = text.split(/\s+/).filter(Boolean);
    if (WORDS.length !== 2048) throw new Error("BIP39 word list: " + WORDS.length + " words");
  }
  return WORDS;
}

const sha256 = async (bytes) => new Uint8Array(await subtle.digest("SHA-256", bytes));
const hex = (bytes) => Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");

// mnemonic of 12 (128 bits) or 24 (256 bits) words from entropy bytes (random when omitted)
export async function mnemonic(length = 12, entropy = null) {
  const words = await wordlist();
  const n = length === 24 ? 32 : 16;
  const ent = entropy || globalThis.crypto.getRandomValues(new Uint8Array(n));
  if (ent.length !== n) throw new Error("entropy length");
  const cs = (await sha256(ent))[0];
  let bits = "";
  for (const b of ent) bits += b.toString(2).padStart(8, "0");
  bits += cs.toString(2).padStart(8, "0").slice(0, n / 4);
  const out = [];
  for (let i = 0; i < bits.length; i += 11) out.push(words[parseInt(bits.slice(i, i + 11), 2)]);
  return out;
}

// BIP32 fingerprint (8 hex digits) of the master key of the mnemonic, without passphrase
export async function fingerprint(words) {
  const enc = new TextEncoder();
  const pw = await subtle.importKey("raw", enc.encode(words.join(" ").normalize("NFKD")), "PBKDF2", false, ["deriveBits"]);
  const seed = new Uint8Array(await subtle.deriveBits({ name: "PBKDF2", hash: "SHA-512", salt: enc.encode("mnemonic"), iterations: 2048 }, pw, 512));
  const hk = await subtle.importKey("raw", enc.encode("Bitcoin seed"), { name: "HMAC", hash: "SHA-512" }, false, ["sign"]);
  const I = new Uint8Array(await subtle.sign("HMAC", hk, seed));
  const pub = getPublicKey(I.slice(0, 32), true);
  return hex(ripemd160(await sha256(pub)).slice(0, 4));
}

// ---- Word Check Code: Reed-Solomon parity over GF(2^12), two symbols written as six letters
const Q = 4096, POLY = 0x1053, VERSION_TAG = 0x5c1, ALPHABET = "GHJKMNPQRSTUWXYZ";
const EXP = new Uint16Array(2 * Q), LOG = new Uint16Array(Q);
{
  let x = 1;
  for (let i = 0; i < Q - 1; i++) { EXP[i] = x; LOG[x] = i; x <<= 1; if (x & Q) x ^= POLY; }
  for (let i = Q - 1; i < 2 * Q; i++) EXP[i] = EXP[i - (Q - 1)];
}
const mul = (a, b) => (a === 0 || b === 0 ? 0 : EXP[LOG[a] + LOG[b]]);

export async function checkCode(words) {
  const list = await wordlist();
  if (words.length < 12 || words.length > 24 || words.length % 3) throw new Error("a Word Check Code needs 12 to 24 words, by 3");
  const idx = words.map((w) => { const i = list.indexOf(w); if (i < 0) throw new Error("not a BIP39 word: " + w); return i; });
  const r = 2;
  let g = [1];
  for (let j = 1; j <= r; j++) {
    const root = EXP[j];
    const a = [...g, 0], b = [0, ...g];
    g = a.map((v, k) => v ^ mul(root, b[k]));
  }
  const rem = [VERSION_TAG, idx.length, ...idx, ...new Array(r).fill(0)];
  for (let i = 0; i < rem.length - r; i++) {
    const c = rem[i];
    if (c) for (let j = 1; j <= r; j++) rem[i + j] ^= mul(g[j], c);
  }
  const letters = rem.slice(-r).map((s) => [8, 4, 0].map((k) => ALPHABET[(s >> k) & 15]).join(""));
  return letters.join(" ");
}
