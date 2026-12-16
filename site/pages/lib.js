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
  ["words", "Words", [["12", "12"], ["24", "24"]]],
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
  return g ? g(page.expected && page.expected[device]) : String(page[key]);
}

// Selection: {key: Set(values)}; a page matches when, for every key with a selection, its value is selected.
// The "dev" key is not a criterion: it chooses the device read by the result filters.
export function matches(page, sel) {
  const device = deviceOf(sel);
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

export function statusTag(exp) {
  if (!exp) return `<span class="tag">not tested</span>`;
  const [t, c] = STATUS[exp.status] || [exp.status, ""];
  return `<span class="tag ${c}">${esc(t)}</span>`;
}

export function shortCaption(p) {
  const bits = [`${p.words} words`, label("writing", p.writing).toLowerCase(), label("layout", p.layout).toLowerCase()];
  return bits.join(" · ");
}

// What the engine of each device read on this page, as HTML.
export function expectedHtml(p, device) {
  const e = p.expected && p.expected[device];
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
  const crit = ["words", "writing", "layout", "support", "numbers", "fingerprint", "code", "difficulty", "error"]
    .map((k) => `<dt>${esc(FILTERS.find((f) => f[0] === k)[1])}</dt><dd>${p[k] === null || p[k] === undefined ? "—" : esc(label(k, p[k]))}${k === "error" ? errorDetail(p.error_detail) : ""}</dd>`).join("");
  const written = p.words_written || p.seed || [];
  const seed = written.map((w, i) => `<li class="${p.seed && p.seed[i] !== w ? "bad" : ""}"><i>${i + 1}.</i>${esc(w)}</li>`).join("");
  const truthNote = p.error !== "none" && p.words_written ? `<p class="muted small">Red: differs from the real test seed (${esc((p.seed || []).join(" "))}).</p>` : "";
  const origin = p.source === "contributed"
    ? (p.origin === "project"
      ? `<p class="small">Real photo taken by the Haller project, published under <a href="https://creativecommons.org/publicdomain/zero/1.0/" rel="license">CC0 1.0</a>. Test seed only.</p>`
      : p.license === "open-training-dataset"
      ? `<p class="small">Real photo sent by a visitor to a previous Haller site, from its open training dataset. Test seed only.</p>`
      : `<p class="small">Real photo sent by a visitor, published under <a href="https://creativecommons.org/publicdomain/zero/1.0/" rel="license">${esc(p.license === "CC0-1.0" ? "CC0 1.0" : p.license || "")}</a>. Test seed only.</p>`)
    : `<p class="small muted">Generated page: handwriting and photo generated for testing.</p>`;
  return `<div class="detail"><div><img src="${esc(imgUrl(p))}" alt="${esc(p.title)}" width="${p.w || 1200}" height="${p.h || 1600}"></div><div>` +
    `${origin}<dl class="kv">${crit}</dl>` +
    `<h3 style="margin-top:16px">Words written on the page</h3><ul class="words">${seed}</ul>${truthNote}` +
    `<dl class="kv" style="margin-top:10px"><dt>Fingerprint</dt><dd class="mono">${esc(p.fingerprint_true)}${p.fingerprint_written && p.fingerprint_written !== p.fingerprint_true ? ` (written: ${esc(p.fingerprint_written)})` : ""}${p.fingerprint ? "" : " (not written)"}</dd>` +
    `<dt>Word Check Code</dt><dd class="mono">${esc(String(p.code_true || "").replace(/^(\w{3})(\w{3})$/, "$1 $2"))}${p.code_written && p.code_written !== p.code_true ? ` (written: ${esc(p.code_written)})` : ""}${p.code ? "" : " (not written)"}</dd></dl>` +
    ["pi", "esp32"].map((d) => `<h3 style="margin-top:16px">What Haller should read <span class="muted small">(${d === "esp32" ? "ESP32-P4" : "Pi Zero"})</span></h3>` +
      expectedHtml(p, d)).join("") + `</div></div>`;
}
