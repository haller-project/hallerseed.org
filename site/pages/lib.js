// Library of pre-generated test pages: loading, filters, labels. Used by library.html and demo.html.
// Data: library/index.json (version 1), images library/img/<id>.jpg, thumbnails library/thumb/<id>.webp.
import { esc } from "./common.js";

export const BASE = "library/";

// Filter definitions: key, label, values [value, label], and for the filters on the expected result, the function
// that gives the value of a page for the reference device. Filters on the page come first, then the device whose
// expected reading the result filters use (one choice), then the result filters.
export const DEVICES = [["pi", "Pi Zero"], ["esp32", "ESP32-P4"]];
export const DEFAULT_DEVICE = "pi";

function resultOf(e) {
  if (!e) return "";
  if (e.status === "NOT_FOUND") return "not-found";
  if (e.verified) return e.review_optional ? "verified-optional" : "verified-review";
  return "unverified-" + String(e.status || "").toLowerCase();
}
const exactOf = (e) => (e ? String(e.outcome === "verified-exact" || e.outcome === "exact") : "");
const codeReadOf = (e) => (e ? String(e.code === "MATCH" || e.code === "MISMATCH") : "");

export const FILTERS = [
  ["source", "Source", [["contributed", "Real photos only"]]],
  ["words", "Words", [["12", "12"], ["24", "24"], ["11", "11 of 12"], ["23", "23 of 24"]]],
  ["abbreviated", "Spelling", [["false", "Full words"], ["true", "First 4 letters"]]],
  ["writing", "Writing", [["capitals", "Capitals"], ["lowercase", "Lowercase"], ["cursive", "Cursive"]]],
  ["layout", "Layout", [["1col", "One column"], ["2col", "Two columns"], ["3col", "Three columns"], ["rows", "Rows"], ["card", "Printed card"]]],
  ["support", "Backup type", [["paper", "Paper"], ["seedsigner-card", "SeedSigner card"], ["haller-card", "Haller card"]]],
  ["numbers", "Word numbers", [["true", "With"], ["false", "Without"]]],
  ["fingerprint", "Fingerprint", [["true", "With"], ["false", "Without"]]],
  ["code", "Word Check Code", [["true", "With"], ["false", "Without"]]],
  ["difficulty", "Difficulty", [["easy", "Easy to read"], ["hard", "Hard to read"]]],
  ["error", "Mistake on the page", [["none", "None"], ["wrong-word", "Wrong word"], ["missing-word", "Missing word"],
    ["unknown-word", "Word not in the list"], ["swapped-words", "Swapped words"], ["bad-checksum", "Invalid BIP39 checksum"],
    ["wrong-fingerprint", "Wrong fingerprint"], ["wrong-code", "Wrong Word Check Code"]]],
  ["dev", "Expected result on", DEVICES],
  ["result", "Result", [["not-found", "No seed found"], ["unverified-low", "Not verified, low confidence"],
    ["unverified-medium", "Not verified, medium confidence"], ["unverified-high", "Not verified, high confidence"],
    ["verified-review", "Verified, word review required"], ["verified-optional", "Verified, review optional"]], resultOf],
  ["exact", "Words read", [["true", "All correct"], ["false", "Not all correct"]], exactOf],
  ["coderead", "Word Check Code read", [["true", "Read"], ["false", "Not read"]], codeReadOf],
];
// Pages with the first 11 or 23 words of a seed, for the last-word tool of the Pi Zero (Tools > Calc 12th/24th word >
// Scan written words). They are not a seed to scan: hidden until the visitor chooses 11 or 23 in the Words filter, or
// "First 4 letters" (pages with every word written as its first four letters, all of them for the last-word tool).
export const isWordsOnly = (p) => Boolean(p && p.words_only);
const revealed = (p, sel) => (sel.words && sel.words.has(String(p.words))) || (p.abbreviated && sel.abbreviated && sel.abbreviated.has("true"));
// menu path of the tool on the Pi Zero, for a page of n words (n + 1 = length of the seed)
export const lastWordPath = (n) => `Tools → Calc 12th/24th word → ${n + 1} words → Scan written words`;
export const LAST_WORD_DEVICE = "pi";

const GETTERS = Object.fromEntries(FILTERS.filter((f) => f[3]).map(([k, , , g]) => [k, g]));

const LABELS = Object.fromEntries(FILTERS.map(([k, , vals]) => [k, Object.fromEntries(vals)]));
export const label = (key, value) => (LABELS[key] || {})[String(value)] ?? String(value);

let cache = null;
export async function loadLibrary() {
  if (!cache) {
    cache = fetch(BASE + "index.json").then((r) => {
      if (!r.ok) throw new Error("The library could not be loaded. Reload the page.");
      return r.json();
    });
  }
  return cache;
}

// Reference device of a selection: the one chosen in the "dev" filter, otherwise the default.
export function deviceOf(sel) {
  const d = [...(sel.dev || [])][0];
  return DEVICES.some(([v]) => v === d) ? d : DEFAULT_DEVICE;
}

// Value of a filter for a page; the result filters read the expected reading on `device`.
export function valueOf(page, key, device) {
  const g = GETTERS[key];
  if (key === "source") return page.source || "synthetic";
  if (key === "abbreviated") return String(Boolean(page.abbreviated));
  return g ? g(page.expected && page.expected[device]) : String(page[key]);
}

// Selection: {key: Set(values)}; a page matches when, for every key with a selection, its value is selected.
// The "dev" key is not a criterion: it chooses the device read by the result filters. A page for the last-word tool
// matches only when its word count is chosen in the Words filter (`all`: counted anyway, for the counts of that filter).
export function matches(page, sel, all = false) {
  const device = deviceOf(sel);
  if (!all && isWordsOnly(page) && !revealed(page, sel)) return false;
  for (const [k, set] of Object.entries(sel)) {
    if (k === "dev" || !set.size) continue;
    if (!set.has(valueOf(page, k, device))) return false;
  }
  return true;
}

export function selFromParams(params) {
  const sel = {};
  for (const [k] of FILTERS) sel[k] = new Set((params.get(k) || "").split(",").filter(Boolean));
  if (sel.dev.size > 1) sel.dev = new Set([deviceOf(sel)]);
  return sel;
}

export function selToParams(sel, params = new URLSearchParams()) {
  for (const [k] of FILTERS) {
    const v = [...(sel[k] || [])].join(",");
    if (v && !(k === "dev" && v === DEFAULT_DEVICE)) params.set(k, v); else params.delete(k);
  }
  return params;
}

export function imgUrl(p) { return BASE + p.img; }
export function thumbUrl(p) { return BASE + p.thumb; }

const STATUS = {
  VERIFIED: ["Verified", "ok"], HIGH: ["Not verified, high confidence", "warn"], MEDIUM: ["Not verified, medium confidence", "warn"],
  LOW: ["Not verified, low confidence", "warn"], NOT_FOUND: ["No seed found", "err"],
};
export function statusText(status) {
  const k = String(status || "").toUpperCase();
  return (STATUS[k] || [k ? k.toLowerCase().replace(/_/g, " ") : "Not verified"])[0];
}

// Status of a last-word page: the words alone carry no checksum and no fingerprint, so only the confidence counts.
const WORDS_ONLY_STATUS = {
  HIGH: ["High confidence", "ok"], MEDIUM: ["Medium confidence", "warn"], LOW: ["Low confidence", "warn"],
  NOT_FOUND: ["No words found", "err"],
};

export function statusTag(exp, page) {
  if (isWordsOnly(page)) {
    if (!exp) return `<span class="tag">Pi Zero only</span>`;
    const [t, c] = WORDS_ONLY_STATUS[exp.status] || [exp.status, ""];
    return `<span class="tag ${c}">${esc(t)}</span>`;
  }
  if (!exp) return `<span class="tag">not tested</span>`;
  const [t, c] = STATUS[exp.status] || [exp.status, ""];
  return `<span class="tag ${c}">${esc(t)}</span>`;
}

export function shortCaption(p) {
  const bits = [`${p.words} words`, label("writing", p.writing).toLowerCase(), label("layout", p.layout).toLowerCase()];
  if (p.abbreviated) bits.splice(1, 0, "first 4 letters");
  return bits.join(" · ");
}

// What the engine of each device read on this page, as HTML.
export function expectedHtml(p, device) {
  const e = p.expected && p.expected[device];
  if (isWordsOnly(p)) return wordsOnlyExpectedHtml(p, e);
  if (!e) return `<p class="muted small">No expected result for this device yet.</p>`;
  const truth = p.words_written || p.seed || [];
  const doubt = new Set(e.doubtful || []);
  const words = (e.words || []).map((w, i) => {
    const cls = truth.length && truth[i] !== w ? "bad" : doubt.has(i + 1) ? "doubt" : "";
    return `<li class="${cls}"><i>${i + 1}.</i>${esc(w)}</li>`;
  }).join("");
  // State as read by Haller, set against what is written on the page (p.fingerprint, p.code).
  const state = (v, written) => {
    if (written === false && v !== "ABSENT") return "not on the page; Haller read other marks as one";
    if (written === true && v === "ABSENT") return "not found";
    return ({ MATCH: "matches", MISMATCH: "does not match", ABSENT: "not on the page", UNREADABLE: "unreadable" })[v] || v || "—";
  };
  return `<div class="row" style="margin-bottom:8px">${statusTag(e)}${e.verified ? "" : ""}</div>` +
    (e.summary ? `<p class="small">${esc(e.summary)}</p>` : "") +
    (words ? `<ul class="words">${words}</ul>` : "") +
    `<dl class="kv" style="margin-top:10px"><dt>Fingerprint</dt><dd>${state(e.fingerprint, p.fingerprint)}${e.fingerprint_read && e.fingerprint !== "MATCH" ? ` (read <span class="mono">${esc(e.fingerprint_read)}</span>)` : ""}</dd>` +
    `<dt>Word Check Code</dt><dd>${state(e.code, p.code)}${e.code_read && e.code !== "MATCH" ? ` (read <span class="mono">${esc(e.code_read)}</span>)` : ""}</dd></dl>` +
    `<p class="muted small" style="margin-top:8px">Orange: words Haller asks you to check. Red: words that differ from the words written on the page.</p>`;
}

function wordsOnlyExpectedHtml(p, e) {
  if (!e) return `<p class="muted small">The last-word tool is only in the Pi Zero demo.</p>`;
  const doubt = new Set(e.doubtful || []);
  const truth = p.seed || p.words_written || [];   // full words, also when the page has their first four letters
  const words = (e.words || []).map((w, i) => {
    const cls = truth.length && truth[i] !== w ? "bad" : doubt.has(i + 1) ? "doubt" : "";
    return `<li class="${cls}"><i>${i + 1}.</i>${esc(w)}</li>`;
  }).join("");
  return `<div class="row" style="margin-bottom:8px">${statusTag(e, p)}</div>` +
    (e.summary ? `<p class="small">${esc(e.summary)}</p>` : "") +
    (words ? `<ul class="words">${words}</ul>` : "") +
    `<p class="muted small" style="margin-top:8px">Orange: words Haller asks you to check. Red: words that differ from the words written on the page.</p>`;
}

// How to use a last-word page, and the last word that "Finalize with zeros" gives.
function lastWordHtml(p) {
  const n = p.seed_words || p.words + 1;
  return `<p class="small"><b>For the last-word tool.</b> This page has the first ${p.words} words of a ${n}-word test seed${p.abbreviated ? ", each shortened to its first 4 letters" : ""}. ` +
    `In the Pi Zero demo, open <b>${lastWordPath(p.words)}</b>. Check each word, then choose how SeedSigner completes the seed.` +
    (p.last_word_zeros ? ` If you choose <b>Finalize with zeros</b>, word ${n} is <b>${esc(p.last_word_zeros)}</b>. Coin flips or a chosen word give a different word ${n}.` : "") +
    `</p><p class="small">With ${p.words} words there is no BIP39 checksum and no fingerprint to check. Haller shows only how sure it is of each word.</p>`;
}

function errorDetail(d) {
  if (!d || typeof d !== "object") return "";
  if (d.positions) return ` — words ${d.positions.join(" and ")}`;
  const at = d.position ? `word ${d.position}` : "";
  if (d.written && d.true) return ` — ${at}: “${esc(d.written)}” instead of “${esc(d.true)}”`;
  if (d.true) return ` — ${at} (“${esc(d.true)}”) left out`;
  return at ? ` — ${at}` : "";
}

// Full description of a page (detail dialog).
export function pageHtml(p, device = "pi") {
  const crit = (isWordsOnly(p) ? ["words", "abbreviated", "writing", "layout", "support", "numbers", "difficulty"]
    : ["words", "writing", "layout", "support", "numbers", "fingerprint", "code", "difficulty", "error"])
    .map((k) => `<dt>${esc(FILTERS.find((f) => f[0] === k)[1])}</dt><dd>${k === "abbreviated" ? esc(label(k, valueOf(p, k))) : p[k] === null || p[k] === undefined ? "—" : esc(label(k, p[k]))}${k === "error" ? errorDetail(p.error_detail) : ""}</dd>`).join("");
  const written = p.words_written || p.seed || [];
  // a word written as its first four letters is shown with the full word it stands for
  const seed = written.map((w, i) => p.abbreviated
    ? `<li><i>${i + 1}.</i>${esc(w)}${p.seed && p.seed[i] !== w ? ` <span class="muted">(${esc(p.seed[i])})</span>` : ""}</li>`
    : `<li class="${p.seed && p.seed[i] !== w ? "bad" : ""}"><i>${i + 1}.</i>${esc(w)}</li>`).join("");
  if (isWordsOnly(p)) {
    return `<div class="detail"><div><img src="${esc(imgUrl(p))}" alt="${esc(p.title)}" width="${p.w || 1200}" height="${p.h || 1600}"></div><div>` +
      `<p class="small muted">Generated test page: the handwriting and the picture are synthetic.</p>${lastWordHtml(p)}<dl class="kv">${crit}</dl>` +
      (p.abbreviated
        ? `<h3 style="margin-top:16px">Words as written on the page</h3><ul class="words">${seed}</ul><p class="muted small">Full word in grey where the page shows an abbreviation.</p>`
        : `<h3 style="margin-top:16px">Words written on the page</h3><ul class="words">${seed}</ul>`) +
      `<h3 style="margin-top:16px">What Haller should read <span class="muted small">(Pi Zero${p.abbreviated ? "), as full words" : ")"}</span></h3>` +
      expectedHtml(p, LAST_WORD_DEVICE) + `</div></div>`;
  }
  const truthNote = p.error !== "none" && p.words_written ? `<p class="muted small">Red: differs from the real test seed (${esc((p.seed || []).join(" "))}).</p>` : "";
  const origin = p.source === "contributed"
    ? (p.origin === "project"
      ? `<p class="small">Real photo taken by the Haller project, published under <a href="https://creativecommons.org/publicdomain/zero/1.0/" rel="license">CC0 1.0</a>. Test seed only.</p>`
      : p.license === "open-training-dataset"
      ? `<p class="small">Real photo sent by a visitor to a previous Haller site, from its open training dataset. Test seed only.</p>`
      : `<p class="small">Real photo sent by a visitor, published under <a href="https://creativecommons.org/publicdomain/zero/1.0/" rel="license">${esc(p.license === "CC0-1.0" ? "CC0 1.0" : p.license || "")}</a>. Test seed only.</p>`)
    : `<p class="small muted">Generated test page: the handwriting and the picture are synthetic.</p>`;
  return `<div class="detail"><div><img src="${esc(imgUrl(p))}" alt="${esc(p.title)}" width="${p.w || 1200}" height="${p.h || 1600}"></div><div>` +
    `${origin}<dl class="kv">${crit}</dl>` +
    `<h3 style="margin-top:16px">Words written on the page</h3><ul class="words">${seed}</ul>${truthNote}` +
    `<dl class="kv" style="margin-top:10px"><dt>Fingerprint</dt><dd class="mono">${esc(p.fingerprint_true)}${p.fingerprint_written && p.fingerprint_written !== p.fingerprint_true ? ` (written: ${esc(p.fingerprint_written)})` : ""}${p.fingerprint ? "" : " (not written)"}</dd>` +
    `<dt>Word Check Code</dt><dd class="mono">${esc(String(p.code_true || "").replace(/^(\w{3})(\w{3})$/, "$1 $2"))}${p.code_written && p.code_written !== p.code_true ? ` (written: ${esc(p.code_written)})` : ""}${p.code ? "" : " (not written)"}</dd></dl>` +
    ["pi", "esp32"].map((d) => `<h3 style="margin-top:16px">What Haller should read <span class="muted small">(${d === "esp32" ? "ESP32-P4" : "Pi Zero"})</span></h3>` +
      expectedHtml(p, d)).join("") + `</div></div>`;
}
