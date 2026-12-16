// Contribute page. Two modes:
// - library (default): seed and consent wording from the collection server, photo sent with the library consent;
// - demo: seed generated in this browser (seed.js), photo handed to the Try page through the session storage.
//   Neither the seed nor the photo leaves the browser in this mode (usage events only, common.js). In library mode, a server seed is requested when the page opens
//   (or reused from this tab), and on New seed.
// API (collection server, same origin through a relay, base in <body data-api>):
//   GET  {api}api/contribute/consent  -> {version, library, license}
//   POST {api}api/contribute/seed     {length} -> {token, length, words, fingerprint, check_code}
//   POST {api}api/contribute/photo    multipart -> 201 {status, length, delete_path}
import { esc, seedBox, track } from "./common.js";
import { mnemonic, fingerprint, checkCode } from "./seed.js";

const API = new URL(document.body.dataset.api || "collect/", location.href);
const $ = (id) => document.getElementById(id);
let mode = "library", length = 12, seed = null, consent = null, file = null, device = "file";

async function call(path, init) {
  const r = await fetch(new URL(path, API), init);
  let body = null;
  try { body = await r.json(); } catch { /* not JSON */ }
  if (!r.ok) throw new Error((body && body.error) || `Server error (${r.status}). Try again later.`);
  return body;
}

function showSeed(s) {
  $("seed").innerHTML = seedBox(s.words, s.fingerprint, s.check_code);
}

// A server seed shown on arrival is kept in the session storage of this tab, per length, until a photo uses it:
// reloading the page shows the same seed and asks the server for nothing. Unused seeds are deleted by the server
// after seven days.
const KEPT = (n) => `haller-contrib-seed-${n}`;
function kept(n) { try { return JSON.parse(sessionStorage.getItem(KEPT(n)) || "null"); } catch { return null; } }

async function newSeed(reuse = false) {
  $("seed").innerHTML = `<span class="muted small">Loading…</span>`;
  seed = null;
  try {
    if (mode === "library") {
      const again = reuse === true ? kept(length) : null;
      const [s, c] = await Promise.all([
        again ? Promise.resolve(again) :
        call("api/contribute/seed", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ length }) }),
        consent ? Promise.resolve(consent) : call("api/contribute/consent"),
      ]);
      seed = s;
      try { sessionStorage.setItem(KEPT(length), JSON.stringify(s)); } catch { /* private mode: no reuse */ }
      if (!consent) { consent = c; showConsent(); }
    } else {
      const words = await mnemonic(length);
      const [fp, cc] = await Promise.all([fingerprint(words), checkCode(words)]);
      seed = { words, fingerprint: fp, check_code: cc, local: true };
    }
    showSeed(seed);
    track("contribute_seed", { words: String(length) });
    $("newseed").textContent = "New seed";
  } catch (e) {
    $("seed").innerHTML = `<p style="color:var(--err)">${esc(e.message)}</p>`;
  }
  update();
}

function showConsent() {
  const lic = consent.license || {};
  $("consent").innerHTML =
    `<label style="display:flex;gap:10px"><input type="checkbox" id="c-lib"><span>${esc(consent.library)}` +
    (lic.url ? `<br><span class="muted">License: <a href="${esc(lic.url)}" rel="license">${esc(lic.name || lic.id)}</a></span>` : "") +
    `</span></label>`;
  $("c-lib").addEventListener("change", update);
}

function update() {
  $("send").disabled = !(mode === "library" && seed && !seed.local && consent && file && $("c-lib") && $("c-lib").checked
    && $("c-test").checked);   // the test seed statement is required before any upload
  $("trylocal").disabled = !file;
}

function setMode(m) {
  mode = m;
  $("s4-library").hidden = m !== "library";
  $("s4-demo").hidden = m !== "demo";
  $("s1-help").textContent = m === "library" ? "" : "The seed is made in this browser. It is not sent.";
  $("s1-help").hidden = m === "library";
  // a seed of the other mode is not reused: a server seed is not needed in demo mode, a local seed cannot be sent
  $("msg").innerHTML = "";
  if (!seed || seed.local !== (m === "demo")) newSeed(true); else update();
}

document.querySelectorAll("input[name=mode]").forEach((r) => r.addEventListener("change", () => { if (r.checked) setMode(r.value); }));
document.querySelectorAll("#len button").forEach((b) => b.addEventListener("click", () => {
  length = +b.dataset.len;
  document.querySelectorAll("#len button").forEach((x) => x.classList.toggle("on", x === b));
  newSeed(true);
}));
$("newseed").onclick = () => newSeed();
$("c-test").addEventListener("change", update);

$("photo").addEventListener("change", () => {
  file = $("photo").files[0] || null;
  // a capture input opens the camera on phones; elsewhere it is a file picker
  device = matchMedia("(pointer: coarse)").matches ? "camera" : "file";
  $("photoname").textContent = file ? file.name : "No photo yet.";
  const img = $("preview");
  if (img.src) URL.revokeObjectURL(img.src);
  if (file) { img.src = URL.createObjectURL(file); img.hidden = false; } else img.hidden = true;
  update();
});

$("send").addEventListener("click", async () => {
  $("send").disabled = true;
  $("msg").innerHTML = `<p class="muted small">Sending…</p>`;
  const fd = new FormData();
  fd.append("photo", file);
  fd.append("seed", seed.token);
  fd.append("consent_library", "yes");
  fd.append("consent_version", String(consent.version));
  fd.append("device", device);
  for (const k of ["writing", "paper", "pen"]) if ($(k).value) fd.append(k, $(k).value);
  try {
    const r = await call("api/contribute/photo", { method: "POST", body: fd });
    const del = new URL("delete.html#t=" + encodeURIComponent(r.delete_path.split("/").pop()), location.href).href;
    track("contribute_sent", { ok: true });
    $("msg").innerHTML = `<div class="card" style="margin-top:12px;border-color:#a8d5b4"><p class="res-ok">Thank you, your photo was received.</p>` +
      `<p class="small">It will appear in the library after the check. Keep this personal link to delete it at any time. <b>It is shown only once.</b></p>` +
      `<p class="mono small" style="overflow-wrap:anywhere"><a href="${esc(del)}">${esc(del)}</a></p>` +
      `<p class="row"><button class="btn small" id="copy" type="button">Copy the link</button><button class="btn small" id="tryit" type="button">Open in the demo</button><button class="btn small" id="again" type="button">Contribute another page</button></p></div>`;
    $("msg").scrollIntoView({ behavior: "smooth", block: "center" });
    $("copy").onclick = () => navigator.clipboard.writeText(del).then(() => { $("copy").textContent = "Copied"; });
    $("tryit").onclick = () => toTry($("msg"));
    $("again").onclick = () => {
      file = null; $("photo").value = ""; $("preview").hidden = true; $("photoname").textContent = "No photo yet.";
      $("msg").innerHTML = ""; newSeed();
    };
    try { sessionStorage.removeItem(KEPT(seed.words.length)); } catch { /* nothing kept */ }
    seed = null; // a token is used once
  } catch (e) {
    track("contribute_error");
    $("msg").innerHTML = `<p style="color:var(--err)">${esc(e.message)}</p>`;
    update();
  }
});

// The photo stays in this browser: reduced to 2592 px on the long side (the size the device camera sees), then
// passed to the Try page through the same-origin session storage.
function toTry(out) {
  if (!file) return;
  createImageBitmap(file, { imageOrientation: "from-image" }).then((bmp) => {
    const k = Math.min(1, 2592 / Math.max(bmp.width, bmp.height));
    const c = document.createElement("canvas");
    c.width = Math.round(bmp.width * k); c.height = Math.round(bmp.height * k);
    c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
    try {
      sessionStorage.setItem("haller-try-photo", c.toDataURL("image/jpeg", 0.85));
      location.href = "demo.html?local=1";
    } catch {
      out.innerHTML = `<p style="color:var(--err)">This photo is too large to open in the demo directly. Open it from the Demo page with Open a photo.</p>`;
    }
  }).catch((err) => { out.innerHTML = `<p style="color:var(--err)">${esc(err.message)}</p>`; });
}
$("trylocal").addEventListener("click", () => toTry($("dmsg")));

setMode(document.querySelector("input[name=mode]:checked").value);
