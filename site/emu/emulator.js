// Emulator page of the static site (emulator.html). Uses the device modules, copied next to
// this file at build time: esp32/esp32.js (ESP32-P4 board, SeedSigner app with handwritten seed reading, touch
// screen 800 × 480) and pi/pi.js (Raspberry Pi Zero, SeedSigner in Python under Pyodide, screen 240 × 240, joystick
// and three keys). Compiled files sit in the same directories (esp32/, pi/).
//
// Query string: device=pi|esp32 (default esp32), photo=<URL of an image, same origin>, speed=0 (no slowdown).
// Parent page (same origin), messages received: {type:"photo", url} (absolute, or relative to emulator.html) or
// {type:"photo", blob}.
// Messages sent to the parent page (and to window.opener): {type:"ready", device}, {type:"photo-set", ok},
// {type:"result", device, status, verified, words (count), checksum (ESP32 only), browserMs, emulatedMs} after each reading
// (the words themselves never leave the emulator), {type:"view", device, name} (class name of each SeedSigner
// screen shown, for the usage statistics of the site), {type:"error", message, reason, stage, error}. "ready" carries
// loadMs, the time from the opening of the emulator page to the first SeedSigner screen, and phases (Pi: times in
// ms from the start of the worker to Pyodide ready, packages loaded, SeedSigner imported).
// "error" carries a reason from a fixed list (unsupported, isolation, network, import, memory, http, wasm, crash,
// other), the loading stage and the class name of the JavaScript or Python error: never the text of the error.
// Nothing is sent once the page is being left or replaced (the loads cut by the browser are not failures).
//
// Speed: a short benchmark (≤ 3 s) runs once per browser and build (cached in localStorage); the reading is then
// paced on the time of the real device (the start-up and the menus run at browser speed).

const params = new URLSearchParams(location.search);
const device = params.get("device") === "pi" ? "pi" : "esp32";
const $ = (id) => document.getElementById(id);
const parentWin = window.parent !== window ? window.parent : window.opener;

function emit(msg) {
  if (parentWin) {
    try { parentWin.postMessage(msg, location.origin); } catch { /* parent of another origin */ }
  }
}

// Loading state, shown inside the screen of the device until the SeedSigner screen appears.
function status(text, fraction, error = false) {
  $("load").hidden = false;
  $("status").textContent = text;
  $("load").classList.toggle("err", error);
  if (fraction !== undefined) {
    $("load").querySelector(".fill").style.width = `${Math.round(fraction * 100)}%`;
    $("load").querySelector(".pct").textContent = `${Math.round(fraction * 100)}%`;
  }
}

// Set when this page is left or replaced (navigation of the parent page, new src of the iframe): the downloads and
// imports cut by the browser then fail, which is not an error of the emulator.
let leaving = false;
addEventListener("pagehide", () => { leaving = true; });
addEventListener("beforeunload", () => { leaving = true; });
let stage = "start";   // loading stage, reported with an error

// Fixed list of failure reasons (usage statistics: never the text of an error).
function reasonOf(e) {
  const m = String(e && e.message || e);
  if (/memory|allocat|RangeError/i.test(m) || (e && e.name === "RangeError")) return "memory";
  if (/Importing a module script failed|module script|dynamically imported module|import/i.test(m)) return "import";
  if (/NetworkError|Failed to fetch|Load failed|network/i.test(m)) return "network";
  if (/HTTP \d{3}/.test(m)) return "http";
  if (/CompileError|LinkError|wasm|WebAssembly/i.test(m)) return "wasm";
  return "other";
}
const errorName = (e) => (/^[A-Za-z][A-Za-z0-9_]{0,39}$/.test(e && e.name || "") ? e.name : "");

function fail(text, reason = "other", error = "") {
  status(text, 0, true);
  if (leaving) return;
  emit({ type: "error", message: text, reason, stage, error });
}

// ---------- devices brought to one interface

async function esp32Device() {
  const d = (await import("./esp32/esp32.js")).default;
  return {
    id: "esp32", screen: d.screen, input: "touch", raw: d,
    supported: () => d.supported(),
    load: (cb) => d.load((f, t, st) => { stage = st === "download" ? "download" : "compile"; cb(f, st === "download" ? "Downloading" : "Loading"); },
      { app: "seedsigner", base: new URL("./esp32/", import.meta.url).href }),
    get buildId() { return d.buildId; },
    start: (photo, bench) => d.start({ app: "seedsigner", photo, bench }),
    bench: () => d.bench(),
    factor: (c) => d.speed(c).factor,
    setSlowdown: (f) => d.setSlowdown(f),
    frame: () => d.frame(),
    touch: (x, y, p) => d.touch(x, y, p),
    setPhoto: (bmp) => d.setPhoto(bmp),
    poll: () => d.poll().filter((e) => (e.ev === "read" && e.raw) || (e.ev === "view" && e.view)).map((e) => e.ev === "view"
      ? { view: String(e.view) }
      : { status: e.raw.status, verified: e.raw.status === "VERIFIED", words: e.raw.words, checksum: e.raw.checksum,
        browserMs: Math.round(e.nav_ms), emulatedMs: Math.round(e.emu_ms) }),
  };
}

async function piDevice() {
  const { createPi } = await import("./pi/pi.js");
  // coop=sync: forces the mode without JSPI (tests in Chrome; used by default in browsers without JSPI)
  const d = createPi(new URL("./pi/", import.meta.url).href, { sync: params.get("coop") === "sync" });
  const results = [];
  d.onEvent((e) => {
    if (e.kind === "read_end") {
      results.push({ status: String(e.status ?? ""), verified: Boolean(e.verified), words: e.words ?? null,
        browserMs: Math.round(e.browser_s * 1000),
        // the wall time of the Pi emulation is the time of the device only when the reading is paced on it
        emulatedMs: paced ? Math.round(e.emulated_s * 1000) : null });
    } else if (e.kind === "view" && e.name) {
      results.push({ view: String(e.name) });
    } else if (e.kind === "crash") {
      console.error("emulator crash:", e.error);
      // class name of the Python or JavaScript exception only (last "Name: …" line of the traceback)
      const names = String(e.error || "").match(/^([A-Za-z_][A-Za-z0-9_.]{0,60})(?=:|$)/gm) || [];
      const name = (names.at(-1) || "").split(".").at(-1).slice(0, 40);
      stage = "run";
      fail("The emulator stopped. Reload the page.", /MemoryError|memory/i.test(e.error || "") ? "memory" : "crash", name);
    }
  });
  let buildId = null, msPerCall = 0;
  return {
    id: "pi", screen: d.screen, input: "keys", raw: d,
    supported: () => d.supported(),
    async load(cb) {
      const r = await d.load((st, f) => { stage = st; cb(f, st === "app" ? "Downloading" : "Loading"); });
      buildId = r && r.commit ? String(r.commit).slice(0, 7) + (r.libMode ? "-" + r.libMode : "") : null;
      const t = (r && r.times) || {};
      const ms = (x) => (typeof x === "number" ? Math.round(x * 1000) : undefined);
      this.phases = { pyodide_ms: ms(t.pyodide_s), packages_ms: ms(t.packages_s), imports_ms: ms(t.ready_s) };
    },
    get buildId() { return buildId; },
    start: (photo) => d.start(photo ? { photo, photoName: "photo" } : {}),
    bench: () => d.bench(),
    factor(c) { msPerCall = c.instrumented ? c.ms_per_call || 0 : 0; return c.engine_factor; },
    // only the reading is slowed down, paced on the time of the Pi
    setSlowdown: (f) => d.setSlowdown(Math.max(1, f), f > 1, 1, msPerCall ? 0.001 : 0, msPerCall),
    frame() { const f = d.frame(); return f ? new ImageData(f.rgba, f.w, f.h) : null; },
    key: (k, p) => d.key(k, p),
    setPhoto: (bmp) => d.setPhoto(bmp, "photo"),
    poll: () => results.splice(0),
  };
}

// ---------- photo

let dev = null;
let pendingPhoto = null;   // photo received before the device is ready

async function bitmapFrom(source) {
  if (source instanceof Blob) return createImageBitmap(source, { imageOrientation: "from-image" });
  const url = new URL(String(source), location.href);
  if (url.origin !== location.origin && url.protocol !== "blob:" && url.protocol !== "data:") {
    throw new Error("photo must come from this site");
  }
  const r = await fetch(url.href);
  if (!r.ok) throw new Error(`photo: HTTP ${r.status}`);
  return createImageBitmap(await r.blob(), { imageOrientation: "from-image" });
}

async function setPhoto(source) {
  try {
    const bmp = await bitmapFrom(source);
    if (dev && dev.started) await dev.setPhoto(bmp);
    else pendingPhoto = bmp;
    emit({ type: "photo-set", ok: true });
  } catch (e) {
    emit({ type: "photo-set", ok: false, message: e.message });
  }
}

addEventListener("message", (e) => {
  if (e.origin !== location.origin || !e.data || e.data.type !== "photo") return;
  setPhoto(e.data.blob || e.data.url);
});

// ---------- screen and inputs

function wireScreen() {
  const cv = $("screen");
  cv.width = dev.screen.w;
  cv.height = dev.screen.h;
  const ctx = cv.getContext("2d");
  const loop = () => {
    const img = dev.frame();
    if (img) ctx.putImageData(img, 0, 0);
    for (const r of dev.poll()) emit(r.view ? { type: "view", device, name: r.view } : { type: "result", device, ...r });
    requestAnimationFrame(loop);
  };
  requestAnimationFrame(loop);
  if (dev.input === "touch") {
    const pt = (e) => {
      const r = cv.getBoundingClientRect();
      return [Math.round((e.clientX - r.left) * dev.screen.w / r.width), Math.round((e.clientY - r.top) * dev.screen.h / r.height)];
    };
    let down = 0, last = null;
    cv.addEventListener("pointerdown", (e) => {
      down = performance.now();
      try { cv.setPointerCapture(e.pointerId); } catch { /* pointer already gone */ }
      last = pt(e);
      dev.touch(...last, 1);
    });
    cv.addEventListener("pointermove", (e) => {
      if (!down) return;
      last = pt(e);
      dev.touch(...last, 1);
    });
    const end = (e) => {
      if (!down) return;
      const p = e.type === "pointercancel" ? last : pt(e);
      const rest = Math.max(0, 100 - (performance.now() - down));   // the screen samples touches every ≈ 30 ms
      down = 0;
      dev.touch(...p, 1);
      setTimeout(() => dev.touch(...p, 0), rest);
    };
    cv.addEventListener("pointerup", end);
    cv.addEventListener("pointercancel", end);
  } else {
    for (const b of document.querySelectorAll("#device button[data-key]")) {
      const k = b.dataset.key;
      // touch and mouse alike: the key is held at least 150 ms, as a GPIO click, so that a short tap is seen
      let since = 0;
      const press = (e) => {
        e.preventDefault();
        if (b.setPointerCapture && e.pointerId !== undefined) { try { b.setPointerCapture(e.pointerId); } catch { /* no capture */ } }
        b.classList.add("down"); since = performance.now(); dev.key(k, true);
      };
      const release = () => {
        if (!b.classList.contains("down")) return;
        const wait = Math.max(0, 150 - (performance.now() - since));
        setTimeout(() => { b.classList.remove("down"); dev.key(k, false); }, wait);
      };
      b.addEventListener("pointerdown", press);
      for (const t of ["pointerup", "pointercancel", "lostpointercapture"]) b.addEventListener(t, release);
      b.addEventListener("contextmenu", (e) => e.preventDefault());
    }
    const map = { ArrowLeft: "left", ArrowRight: "right", ArrowUp: "up", ArrowDown: "down", Enter: "press", " ": "press",
      1: "key1", 2: "key2", 3: "key3" };
    addEventListener("keydown", (e) => { if (map[e.key] && !e.repeat) { e.preventDefault(); dev.key(map[e.key], true); } });
    addEventListener("keyup", (e) => { if (map[e.key]) dev.key(map[e.key], false); });
  }
}

// ---------- speed

const calibKey = () => `haller-emu-calibration-${dev.id}-${dev.buildId || "0"}`;
let calib = null;
let paced = false;   // reading slowed down to the time of the device

async function applySpeed() {
  const raw = calib ? dev.factor(calib) : 1;
  const on = $("real-speed").checked && raw > 1;
  await dev.setSlowdown(on ? raw : 1);
  paced = on;
  $("speed-text").textContent = !calib ? ""
    : raw < 1 ? "This browser is slower than the device."
      : on ? "" : `Reading ${raw.toFixed(0)}× faster than on the device`;
}

// ---------- start

async function main() {
  document.body.classList.add(device);
  // height of the content, so that the parent page sizes the iframe without empty space
  new ResizeObserver(() => emit({ type: "size", height: Math.ceil(document.querySelector("main").getBoundingClientRect().height) }))
    .observe(document.querySelector("main"));
  // screen size of the device from the start, so that nothing moves when the emulator is ready
  [$("screen").width, $("screen").height] = device === "pi" ? [240, 240] : [800, 480];
  if (params.get("speed") === "0") $("real-speed").checked = false;
  else $("real-speed").checked = localStorage.getItem("haller-emu-real-speed") !== "0";
  if (!crossOriginIsolated) {
    if (window.coiStatus === "reloading") { status("Preparing the page…"); return; }
    console.error(window.parent !== window ? "emulator: the parent page is not cross-origin isolated"
      : "emulator: service workers or SharedArrayBuffer unavailable");
    fail("This browser cannot run the emulator. Try another browser.", "isolation");
    return;
  }
  stage = "module";
  dev = await (device === "pi" ? piDevice() : esp32Device());
  const sup = dev.supported();
  if (!sup.ok) {
    // the reasons given by the device modules are technical notes: only the console shows them
    console.error("emulator not supported:", sup.reason);
    fail(device === "pi" && /JSPI/.test(sup.reason)
      ? "The Pi Zero emulator needs Chrome or Edge 137 or later. The ESP32-P4 emulator works in all current browsers."
      : "This browser cannot run the emulator. Use a recent Chrome, Edge, Firefox or Safari.", "unsupported");
    return;
  }
  const photoP = params.get("photo") ? bitmapFrom(params.get("photo")).catch(() => null) : Promise.resolve(null);
  stage = "download";
  await dev.load((f, text) => status(`${text}…`, f));
  stage = "start";
  try { calib = JSON.parse(localStorage.getItem(calibKey()) || "null"); } catch { calib = null; }
  status("Starting…", 1);
  wireScreen();
  const photo = pendingPhoto || await photoP;
  pendingPhoto = null;
  await dev.start(photo, !calib);
  dev.started = true;
  if (pendingPhoto) { await dev.setPhoto(pendingPhoto); pendingPhoto = null; }
  try { sessionStorage.removeItem("haller-emu-retry"); } catch { /* storage disabled */ }
  $("load").hidden = true;
  stage = "run";
  emit({ type: "ready", device, loadMs: Math.round(performance.now()), phases: dev.phases || null });
  $("real-speed").addEventListener("change", () => {
    localStorage.setItem("haller-emu-real-speed", $("real-speed").checked ? "1" : "0");
    emit({ type: "speed", device, on: $("real-speed").checked });
    applySpeed();
  });
  if (!calib) {
    await applySpeed();
    calib = { ...(await dev.bench()), at: new Date().toISOString() };
    localStorage.setItem(calibKey(), JSON.stringify(calib));
  }
  await applySpeed();
}

// A network error right after the first visit (service worker just installed) is retried once by reloading.
main().catch((e) => {
  if (leaving) return;
  const msg = String(e && e.message || e);
  let retried = false;
  try { retried = sessionStorage.getItem("haller-emu-retry") === "1"; } catch { /* storage disabled */ }
  if (/NetworkError|Failed to fetch|Load failed|network/i.test(msg) && !retried) {
    try { sessionStorage.setItem("haller-emu-retry", "1"); } catch { /* storage disabled */ }
    status("Retrying…");
    location.reload();
    return;
  }
  // the messages of the device modules are technical: the visitor gets a plain instruction
  console.error(e);
  fail("The emulator failed to load. Reload the page.", reasonOf(e), errorName(e));
});
