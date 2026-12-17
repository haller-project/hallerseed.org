// Try page: one emulator (Pi Zero or ESP32-P4) in a same-origin iframe (emu/emulator.html), driven by postMessage.
// The photo in front of the camera comes from the library, a local file or the browser camera; a local file or a
// camera photo leaves the tab only when the visitor chooses to share it (dialog below).
import { esc, track } from "./common.js";
import { loadLibrary, imgUrl, thumbUrl, expectedHtml, FILTERS, statusText, isWordsOnly, lastWordPath } from "./lib.js";
import { picker } from "./picker.js";

const params = new URLSearchParams(location.search);
let device = params.get("device") === "esp32" ? "esp32" : "pi";
let current = null;      // {kind: "library"|"file"|"camera", page?, blob?, url}
let ready = false;
let reviewing = false;   // word-by-word review in progress (usage statistics)
// The iframe is replaced by a new one: on a back or forward navigation the browser restores the previous emulator
// page in the original iframe, and setDevice() would then cut that load (two emulators started, one aborted).
const frame = document.getElementById("emu").cloneNode(false);
document.getElementById("emu").replaceWith(frame);
const $ = (id) => document.getElementById(id);

function emulatorUrl() {
  let u = `emu/emulator.html?device=${device}`;
  if (current && current.kind === "library") u += "&photo=" + encodeURIComponent(new URL(current.url, location.href).href);
  return u;
}

function setDevice(d, reload = true) {
  device = d;
  document.querySelectorAll(".devices button").forEach((b) => {
    b.classList.toggle("on", b.dataset.device === d);
    b.setAttribute("aria-selected", b.dataset.device === d);
  });
  $("try").className = "try " + d;
  $("help-pi").hidden = d !== "pi";
  $("help-esp32").hidden = d !== "esp32";
  $("help-lastword").hidden = d !== "pi";
  $("emu-note").textContent = "";
  const u = new URLSearchParams(location.search); u.set("device", d);
  history.replaceState(null, "", "?" + u);
  ready = false;
  $("result-card").hidden = true;
  // the emulator needs an isolated page: wait for the reload made by emu/coi.js on a first visit
  if (reload && crossOriginIsolated) frame.src = emulatorUrl();
  showExpected();
  showCurrent();
  if (pk) pk.setDevice(d);
}

function sendPhoto() {
  if (!ready || !current) return;
  const msg = current.blob ? { type: "photo", blob: current.blob } : { type: "photo", url: new URL(current.url, location.href).href };
  frame.contentWindow.postMessage(msg, location.origin);
}

function showCurrent() {
  if (!current) return;
  const what = current.kind === "library" ? esc(current.page.title) : current.kind === "file" ? "Your photo" : "Photo from your camera";
  $("photo-now").innerHTML = `<img src="${esc(current.thumb || current.url)}" alt="">` +
    `<div><div>${what}</div>${current.page ? `<div class="muted small mono">${esc(current.page.id)} · <a href="library.html?page=${encodeURIComponent(current.page.id)}">details</a></div>` : ""}` +
    (isWordsOnly(current.page) ? `<div class="small" style="margin-top:4px">${device === "pi" ? `Open <b>${esc(lastWordPath(current.page.words))}</b>, then press ●.` : "The last-word tool is only in the Pi Zero demo."}</div>` : "") + `</div>`;
  if (isWordsOnly(current.page) && device === "pi") $("help-lastword").open = true;
}

function showExpected() {
  const p = current && current.page;
  $("expected-card").hidden = !p;
  if (p) $("expected").innerHTML = expectedHtml(p, device);
}

function choose(c) {
  if (current && current.objectUrl) URL.revokeObjectURL(current.objectUrl);
  current = c;
  showCurrent();
  showExpected();
  const u = new URLSearchParams(location.search);
  if (c.kind === "library") u.set("page", c.page.id); else u.delete("page");
  u.delete("local");
  history.replaceState(null, "", "?" + u);
  sendPhoto();
}

function pickPage(p) {
  track("page_chosen", { device, page: p.id });
  choose({ kind: "library", page: p, url: imgUrl(p), thumb: thumbUrl(p) });
  $("dlg-pick").close();
  requestAnimationFrame(() => frame.scrollIntoView({ behavior: "smooth", block: "center" }));
}

// A photo opened or taken here is loaded only after an explicit choice: share it (library consent, sent to the
// collection server, kept only if it shows a seed handed out by the Contribute page) or keep it in this browser.
const API = new URL(document.body.dataset.api || "collect/", location.href);
let consentText = null, pending = null;
async function askShare(blob, kind) {
  pending = { blob, kind };
  document.querySelectorAll("input[name=share]").forEach((r) => { r.checked = false; });
  $("share-consent").hidden = true; $("share-msg").textContent = ""; $("share-go").disabled = true;
  $("dlg-share").showModal();
}
function shareReady() {
  const v = (document.querySelector("input[name=share]:checked") || {}).value;
  const box = $("share-consent");
  box.hidden = v !== "share";
  $("share-go").disabled = !v || (v === "share" && !($("c-share") && $("c-share").checked && $("c-test").checked));
}
document.querySelectorAll("input[name=share]").forEach((r) => r.addEventListener("change", async () => {
  if (r.value === "share" && r.checked && !consentText) {
    try {
      const res = await fetch(new URL("api/contribute/consent", API));
      if (!res.ok) throw new Error(`Server error (${res.status}). Try again later.`);
      consentText = await res.json();
    } catch (err) { $("share-msg").textContent = "Sharing is not available right now. Try again later."; console.error(err); return; }
  }
  if (consentText) {
    const lic = consentText.license || {};
    $("share-consent").innerHTML = `<label style="display:flex;gap:10px"><input type="checkbox" id="c-share"><span class="small">${esc(consentText.library)}` +
      (lic.url ? ` License: <a href="${esc(lic.url)}" rel="license">${esc(lic.name || lic.id)}</a>.` : "") + `</span></label>` +
      `<label style="display:flex;gap:10px;margin-top:8px"><input type="checkbox" id="c-test"><span class="small"><b>I understand that I must only share a test seed, never a seed that holds or will hold funds.</b></span></label>`;
    $("c-share").addEventListener("change", shareReady); $("c-test").addEventListener("change", shareReady);
  }
  shareReady();
}));
$("share-cancel").onclick = () => { pending = null; $("dlg-share").close(); };
$("share-go").onclick = async () => {
  const { blob, kind } = pending || {};
  if (!blob) return;
  const v = document.querySelector("input[name=share]:checked").value;
  track("share_choice", { choice: v });
  if (v === "share") {
    $("share-go").disabled = true; $("share-msg").textContent = "Sending…";
    const fd = new FormData();
    fd.append("consent_library", "yes"); fd.append("consent_version", String(consentText.version));
    fd.append("device", kind === "camera" ? "camera" : "file"); fd.append("photo", blob, "photo.jpg");
    try {
      const res = await fetch(new URL("api/contribute/open-photo", API), { method: "POST", body: fd });
      const body = await res.json().catch(() => null);
      if (!res.ok) throw new Error((body && body.error) || `Server error (${res.status}). Try again later.`);
      const del = new URL("delete.html#t=" + encodeURIComponent(body.delete_path.split("/").pop()), location.href).href;
      track("share_sent", { ok: true });
      $("shared").hidden = false;
      $("shared").innerHTML = `<p class="small">Thank you: your photo was sent. It stays private until we check it. Keep this link to delete it. It is shown only once: <a href="${esc(del)}">${esc(del)}</a></p>`;
    } catch (err) { track("share_sent", { ok: false }); $("share-msg").textContent = err.message; $("share-go").disabled = false; return; }
  }
  pending = null; $("dlg-share").close();
  loadBlob(blob, kind);
};

function useBlob(blob, kind) { askShare(blob, kind); }

function loadBlob(blob, kind) {
  const url = URL.createObjectURL(blob);
  choose({ kind, blob, url, objectUrl: url });
  requestAnimationFrame(() => frame.scrollIntoView({ behavior: "smooth", block: "center" }));
}

addEventListener("message", (e) => {
  if (e.origin !== location.origin || e.source !== frame.contentWindow) return;
  const m = e.data || {};
  if (m.type === "size") { if (m.height > 0) frame.style.height = m.height + "px"; }
  else if (m.type === "ready") {
    ready = true;
    $("emu-note").textContent = "";
    track("emu_loaded", { device, ms: m.loadMs, ...(m.phases || {}) });
    sendPhoto();
  }
  else if (m.type === "view") {
    // screen names only: start of a reading, word-by-word review, end of the review
    if (m.name === "HandwrittenReadView") { reviewing = false; track("reading_started", { device, source: current ? current.kind : "none" }); }
    else if (m.name === "HandwrittenCheckView" && !reviewing) { reviewing = true; track("review_started", { device }); }
    else if (reviewing && /^Seed(Finalize|Options)View$/.test(m.name)) { reviewing = false; track("review_done", { device }); }
  } else if (m.type === "speed") track("speed_toggle", { on: m.on });
  else if (m.type === "result") {
    const st = String(m.status || "").toUpperCase();
    track("reading_result", { device, status: m.verified ? "verified" : (!st || st === "NOT_FOUND" || !/^(HIGH|MEDIUM|LOW|VERIFIED)$/.test(st)) ? "no_seed" : "not_verified",
      confidence: /^(HIGH|MEDIUM|LOW)$/.test(st) ? st.toLowerCase() : "none" });
    $("result-card").hidden = false;
    const ok = m.verified;
    const words = m.words ? ` · ${m.words} words` : "";
    if (/^(11|14|17|20|23)$/.test(String(m.words))) {
      // first words only (last-word tool): no checksum and no fingerprint, the confidence alone
      const conf = /^(HIGH|MEDIUM|LOW)$/.test(st) ? st.toLowerCase() + " confidence" : esc(statusText(m.status)).toLowerCase();
      $("result").innerHTML = `<p class="${st === "HIGH" ? "" : "res-bad"}" style="font-weight:700">${m.words} words read · ${conf}</p>` +
        `<p class="small">Next: check each word on the device.</p>` +
        (m.emulatedMs ? `<p class="muted small">Reading time on the device: ${(m.emulatedMs / 1000).toFixed(1)} s</p>` : "");
      return;
    }
    const times = m.emulatedMs ? `<p class="muted small">Reading time on the device: ${(m.emulatedMs / 1000).toFixed(1)} s</p>` : "";
    $("result").innerHTML = `<p class="${ok ? "res-ok" : "res-bad"}">${ok ? "Verified" : esc(statusText(m.status))}${words}${m.checksum === false ? " · BIP39 checksum failed" : ""}</p>` + times;
  } else if (m.type === "error") {
    track("emu_error", { device, reason: m.reason, stage: m.stage, error: m.error });
    $("emu-note").innerHTML = `<span style="color:var(--err)">${esc(m.message)}</span>`;
  }
});

// device tabs
document.querySelectorAll(".devices button").forEach((b) => b.addEventListener("click", () => { if (b.dataset.device !== device) { track("device_tab", { device: b.dataset.device }); setDevice(b.dataset.device); } }));

// file
$("file").addEventListener("change", () => { const f = $("file").files[0]; if (f) { track("photo_opened", { device }); useBlob(f, "file"); } $("file").value = ""; });

// camera
let stream = null;
$("cam").addEventListener("click", async () => {
  try {
    stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: "environment", width: { ideal: 2592 }, height: { ideal: 1944 } }, audio: false });
    $("video").srcObject = stream; await $("video").play();
    $("dlg-cam").showModal();
  } catch (err) { alert("Camera not available: " + err.message); }
});
function stopCam() { if (stream) stream.getTracks().forEach((t) => t.stop()); stream = null; $("dlg-cam").close(); }
$("cclose").onclick = stopCam;
$("snap").addEventListener("click", () => {
  const v = $("video"), c = document.createElement("canvas");
  c.width = v.videoWidth; c.height = v.videoHeight;
  c.getContext("2d").drawImage(v, 0, 0);
  c.toBlob((b) => { if (b) { track("camera_used", { device }); useBlob(b, "camera"); } stopCam(); }, "image/jpeg", 0.92);
});

// library picker
let pk = null;
$("pick").addEventListener("click", async () => {
  $("dlg-pick").showModal();
  if (!pk) {
    const sel = Object.fromEntries(FILTERS.map(([k]) => [k, new Set()]));
    pk = await picker({ filtersEl: $("pfbody"), thumbsEl: $("pthumbs"), countEl: $("pcount"), moreEl: $("pmore"), sel, onPick: pickPage, device, track,
      onChange(s, n, active) {
        $("pfopen").textContent = active ? `Filters (${active})` : "Filters";
        $("pfshow").textContent = `Show ${n} page${n === 1 ? "" : "s"}`;
      } });
  }
});
$("pfopen").onclick = () => $("pfilters").classList.add("open");
$("pfclose").onclick = $("pfshow").onclick = () => $("pfilters").classList.remove("open");
$("pfreset").onclick = () => pk && pk.reset();
$("pclose").onclick = () => $("dlg-pick").close();

// start: a photo handed over by another page of the site (Contribute, Generate), kept in this browser only
if (params.get("local")) {
  const data = sessionStorage.getItem("haller-try-photo");
  sessionStorage.removeItem("haller-try-photo");
  if (data) { const b = await (await fetch(data)).blob(); loadBlob(b, "file"); }   // "Demo only" chosen on Contribute
}
const pageId = params.get("page");
if (pageId) {
  try {
    const lib = await loadLibrary();
    const p = lib.pages.find((x) => x.id === pageId);
    if (p) { current = { kind: "library", page: p, url: imgUrl(p), thumb: thumbUrl(p) }; showCurrent(); track("page_chosen", { device, page: p.id }); }
  } catch { /* library missing: the emulator still starts */ }
}
setDevice(device);
