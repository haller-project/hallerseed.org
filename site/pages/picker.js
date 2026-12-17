// Filter panel and thumbnail grid of the library, shared by library.html and the page picker of demo.html.
import { esc } from "./common.js";
import { FILTERS, loadLibrary, matches, valueOf, deviceOf, thumbUrl, shortCaption, statusTag, label, isWordsOnly,
  LAST_WORD_DEVICE } from "./lib.js";

const STEP = 60;

// opts: {filtersEl, thumbsEl, countEl, moreEl, sel, onChange(sel), onPick(page), device}
export async function picker(opts) {
  const lib = await loadLibrary();
  // mixed order, stable from one visit to the next (hash of the id), so that the first pages show the variety
  const h = (id) => { let x = 2166136261; for (const c of id) x = Math.imul(x ^ c.charCodeAt(0), 16777619); return x >>> 0; };
  // real photos sent by visitors first, then the generated pages; each group in the mixed order
  const real = (p) => (p.source === "contributed" ? 0 : 1);
  const pages = [...(lib.pages || [])].sort((a, b) => real(a) - real(b) || h(a.id) - h(b.id));
  const sel = opts.sel;
  let shown = STEP;

  // filters with a single value over the whole library are not shown (e.g. Source while no photo is contributed)
  const present = {};
  for (const [k] of FILTERS) present[k] = new Set(pages.map((p) => valueOf(p, k, "pi")));

  // the reference device of the result filters: the emulated device on the Try page, until the visitor chooses
  if (!sel.dev) sel.dev = new Set();
  if (!sel.dev.size && opts.device) sel.dev.add(opts.device);

  // pages for the last-word tool: offered only where that tool exists (the Pi Zero demo, and the library page)
  const usable = (p) => !(isWordsOnly(p) && opts.device && opts.device !== LAST_WORD_DEVICE);

  function counts(key) {
    // number of pages per value of key, given the other filters
    const others = { ...sel, [key]: new Set() };
    const device = deviceOf(sel);
    const c = {};
    // Words and Spelling: the hidden last-word pages are counted, so that their values can be chosen
    for (const p of pages) if (usable(p) && matches(p, others, key === "words" || (key === "abbreviated" && p.abbreviated))) { const v = valueOf(p, key, device); c[v] = (c[v] || 0) + 1; }
    return c;
  }

  function drawFilters() {
    const device = deviceOf(sel);
    opts.filtersEl.innerHTML = FILTERS.map(([k, t, vals]) => {
      if (k === "dev") {
        // one choice, always shown; it opens the section of the filters on the expected result (line above)
        return `<fieldset class="fsep"><legend>${esc(t)}</legend><div class="chips">` +
          vals.map(([v, l]) => `<button type="button" data-k="dev" data-v="${v}" class="${v === device ? "on" : ""}" aria-pressed="${v === device}">${esc(l)}</button>`).join("") +
          `</div></fieldset>`;
      }
      if (k === "source") {
        // always shown: the real photos, even while none is published
        const n = pages.filter((p) => p.source === "contributed" && matches(p, { ...sel, source: new Set() })).length;
        const on = sel.source.has("contributed");
        return `<fieldset><legend>${esc(t)}</legend><div class="chips"><button type="button" data-k="source" data-v="contributed" class="${on ? "on" : ""}" aria-pressed="${on}">Real photos only <span class="muted">${n}</span></button></div></fieldset>`;
      }
      if (present[k].size < 2 && !sel[k].size) return "";
      const c = counts(k);
      const note = k === "words" && (c["11"] || c["23"])
        ? `<p class="muted small" style="margin:6px 0 0">11 of 12 and 23 of 24: these pages have no last word. In the Pi Zero demo, SeedSigner calculates it: Tools → Calc 12th/24th word.</p>`
        : k === "abbreviated" && c["true"]
        ? `<p class="muted small" style="margin:6px 0 0">First 4 letters: each word is shortened to its first four letters, as on many metal backups (words of 3 or 4 letters stay whole). BIP39 words are unique by their first four letters, so Haller turns them back into full words. These pages carry only the first 11 or 23 words of a seed, for the Pi Zero demo's Tools → Calc 12th/24th word.</p>` : "";
      return `<fieldset><legend>${esc(t)}</legend><div class="chips">` +
        vals.filter(([v]) => c[v] || sel[k].has(v)).map(([v, l]) =>
          `<button type="button" data-k="${k}" data-v="${v}" class="${sel[k].has(v) ? "on" : ""}" aria-pressed="${sel[k].has(v)}">${esc(l)} <span class="muted">${c[v] || 0}</span></button>`).join("") +
        `</div>${note}</fieldset>`;
    }).join("");
  }

  function drawThumbs() {
    const hits = pages.filter((p) => usable(p) && matches(p, sel));
    // total: the pages that can be shown with the current word counts (last-word pages only when chosen)
    const total = pages.filter((p) => usable(p) && matches(p, { words: sel.words, abbreviated: sel.abbreviated })).length;
    opts.countEl.textContent = `${hits.length} of ${total} page${total === 1 ? "" : "s"}`;
    opts.thumbsEl.innerHTML = hits.slice(0, shown).map((p) =>
      `<button type="button" class="thumb" data-id="${esc(p.id)}" title="${esc(p.title)}">` +
      `<img loading="lazy" decoding="async" src="${esc(thumbUrl(p))}" alt="" width="180" height="240">` +
      `<div class="cap">${p.source === "contributed" ? `<span class="tag ok">Real photo</span><br>` : isWordsOnly(p) ? `<span class="tag">Last-word tool</span><br>` : ""}${esc(shortCaption(p))}<br>${p.error !== "none" ? `<span class="tag err">${esc(label("error", p.error))}</span> ` : ""}${statusTag(p.expected && p.expected[isWordsOnly(p) ? LAST_WORD_DEVICE : deviceOf(sel)], p)}</div></button>`).join("");
    if (!hits.length && sel.source.has("contributed"))
      opts.thumbsEl.innerHTML = `<p class="empty">No real photos yet. Be the first: <a href="contribute.html">Try it with your own handwriting →</a></p>`;
    if (opts.moreEl) opts.moreEl.hidden = hits.length <= shown;
    return hits.length;
  }

  function redraw() { drawFilters(); const n = drawThumbs(); if (opts.onChange) opts.onChange(sel, n, active()); }
  // number of filters chosen by the visitor (the reference device is a choice of view, not a filter)
  const active = () => Object.entries(sel).reduce((n, [k, s]) => n + (k === "dev" ? 0 : s.size), 0);

  opts.filtersEl.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-k]");
    if (!b) return;
    const set = sel[b.dataset.k];
    if (opts.track) opts.track("library_filter", { filter: b.dataset.k, value: String(b.dataset.v).slice(0, 40) });
    if (b.dataset.k === "dev") sel.dev = new Set([b.dataset.v]);
    else set.has(b.dataset.v) ? set.delete(b.dataset.v) : set.add(b.dataset.v);
    shown = STEP;
    redraw();
  });
  opts.thumbsEl.addEventListener("click", (e) => {
    const b = e.target.closest(".thumb");
    if (b) opts.onPick(pages.find((p) => p.id === b.dataset.id));
  });
  if (opts.moreEl) opts.moreEl.addEventListener("click", () => { shown += STEP; drawThumbs(); });

  redraw();
  return {
    pages, redraw,
    // the reference device is kept: it is a choice of view, not a criterion
    reset() { for (const k in sel) if (k !== "dev") sel[k].clear(); shown = STEP; redraw(); },
    setDevice(d) { opts.device = d; sel.dev = new Set([d]); shown = STEP; redraw(); },
  };
}
