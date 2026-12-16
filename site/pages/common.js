// Shared header and footer of the Haller site. Each page has <header id="top"></header> and
// <footer id="foot"></footer>, and sets <body data-page="...">.
const PAGES = [
  ["how.html", "how", "How it works"],
  ["word-check-code.html", "check-code", "Word Check Code"],
  ["demo.html", "try", "Demo"],
  ["library.html", "library", "Test seeds"],
  ["contribute.html", "contribute", "Contribute"],
  ["install.html", "install", "Install"],
];

const MARK = `<svg viewBox="0 0 32 32" aria-hidden="true"><rect width="32" height="32" rx="7" fill="#15181c"/>` +
  `<path d="M8 11h12M8 16h16M8 21h9" stroke="#fff" stroke-width="2.4" stroke-linecap="round"/><circle cx="23" cy="21" r="2.6" fill="#e0621f"/></svg>`;

export function frame() {
  const page = document.body.dataset.page;
  const top = document.getElementById("top");
  if (top) {
    top.innerHTML =
      `<div class="top"><div class="wrap"><a class="brand" href="index.html">${MARK}Haller</a>` +
      `<button class="menu" type="button" aria-expanded="false" aria-controls="nav" aria-label="Open the menu"><span class="bar"></span><span class="bar"></span><span class="bar"></span></button>` +
      `<nav class="nav" id="nav">${PAGES.map(([h, k, t]) => `<a href="${h}"${k === page ? ' class="on" aria-current="page"' : ""}>${t}</a>`).join("")}</nav></div></div>`;
    const btn = top.querySelector(".menu"), nav = top.querySelector(".nav");
    btn.addEventListener("click", () => {
      const open = nav.classList.toggle("open");
      if (open) track("menu_open");
      btn.setAttribute("aria-expanded", open);
      btn.setAttribute("aria-label", open ? "Close the menu" : "Open the menu");
    });
  }
  const foot = document.getElementById("foot");
  if (foot) {
    foot.className = "foot";
    foot.innerHTML =
      `<div class="wrap"><span>Haller reads handwritten BIP39 seeds for signing devices. Open source.</span>` +
      `<span class="row"><a href="generate.html">Test seed generator</a><a href="spec.html">Word Check Code specification (draft)</a>` +
      `<a href="https://github.com/haller-project/haller">Haller on GitHub</a>` +
      `<a href="https://github.com/haller-project/seedsigner-haller">SeedSigner with Haller (GitHub)</a>` +
      `<a href="https://github.com/haller-project/hallerseed.org">Source of this site (GitHub)</a>` +
      `<a href="projects.html">Projects using Haller</a><a href="privacy.html">Privacy</a></span></div>`;
  }
}

// Usage statistics (see privacy.html): named events with a few short properties, sent in batches to the site
// itself (collect/event). Never a photo, a word, a fingerprint, a code or anything typed.
const queue = [];
let timer = null;
export function track(name, props = {}) {
  queue.push({ e: name, p: props, page: location.pathname });
  if (queue.length >= 20) flush();
  else if (!timer) timer = setTimeout(flush, 4000);
}
function flush() {
  clearTimeout(timer); timer = null;
  if (!queue.length) return;
  const body = JSON.stringify(queue.splice(0, 50));
  const url = new URL("collect/event", document.baseURI).href;
  try {
    if (!(navigator.sendBeacon && navigator.sendBeacon(url, new Blob([body], { type: "application/json" }))))
      fetch(url, { method: "POST", body, keepalive: true, headers: { "Content-Type": "application/json" } }).catch(() => {});
  } catch { /* statistics never break the page */ }
}
addEventListener("pagehide", flush);
addEventListener("visibilitychange", () => { if (document.visibilityState === "hidden") flush(); });
// outbound links and downloads of the printable card: fixed names, never the full address
document.addEventListener("click", (e) => {
  const a = e.target.closest && e.target.closest("a[href]");
  if (!a) return;
  const u = new URL(a.href, location.href);
  if (u.origin !== location.origin) {
    const repo = u.hostname === "github.com" ? u.pathname.split("/").filter(Boolean).slice(0, 2).join("-") : "";
    track("outbound", { target: repo ? `github:${repo}`.slice(0, 40) : u.hostname.slice(0, 40) });
  } else if (/\/spec\.html$/.test(u.pathname)) track("outbound", { target: "spec" });
  else if (/\/card\/.*\.pdf$/.test(u.pathname)) track("generate_print", { words: /24/.test(u.pathname) ? "24" : "12" });
}, true);

export function esc(s) {
  return String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

frame();

// Neutral display of a test seed: the warning on its own line, the words numbered in columns of 12 (1-12, then
// 13-24), and on their right the fingerprint and the Word Check Code with their labels. It suggests no layout for the backup.
export function seedBox(words, fp, cc) {
  const cols = [];
  for (let k = 0; k < words.length; k += 12)
    cols.push(`<ol class="sb-col">` + words.slice(k, k + 12).map((w, i) =>
      `<li><span class="sb-n">${k + i + 1}</span><span class="sb-w">${esc(w.toUpperCase())}</span></li>`).join("") + `</ol>`);
  return `<p class="sb-warn" role="note"><b>This is a test seed.</b> Never send funds to it.</p>` +
    `<div class="seedbox"><div class="sb-cols">${cols.join("")}</div><div class="sb-side">` +
    `<dl class="sb-extra"><div><dt>Fingerprint</dt><dd class="mono">${esc(fp)}</dd></div>` +
    `<div><dt>Word Check Code <span class="tag">experimental</span></dt><dd class="mono">${esc(cc)}</dd></div></dl></div></div>`;
}
