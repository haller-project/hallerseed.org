// "ESP32-P4" device module of the in-browser emulator page (device contract: see pi.js).
// Application of the Waveshare ESP32-P4 board (MicroPython SeedSigner port with Haller) compiled to
// WebAssembly with Emscripten: WebAssembly threads (the main program runs in a Web Worker, PROXY_TO_PTHREAD),
// 800 x 480 RGB565 screen read from shared memory, touch through emu_web_touch, photo written to the in-memory file
// system. Compiled files next to this module (esp32emu.js, esp32emu.wasm, emu_boot.py, haller_app.py, build.json).

// Two builds: esp32-integration/ (the SeedSigner app with the handwritten seed reading built in, used when present)
// and esp32/ (a demo build of Haller on the board, which also contains the app)
const BASE = new URL("./", import.meta.url).href;
const BASE_INTEGRATION = new URL("../esp32-integration/", import.meta.url).href;
let base = BASE;
const W = 800, H = 480;
const CAM_W = 960, CAM_H = 1280;   // sensor field in screen orientation
const SESSION = "/session";

// /main.py of the board for each application
const MAIN_PY = {
  poc: 'import sys\nsys.path.insert(0, "/overlay")\ntry:\n    import haller_app\n    haller_app.main()\n' +
    'except Exception as e:\n    sys.print_exception(e)\n    print("[main] camera demo stopped; REPL.")\n',
  seedsigner: "import sys\nsys.path.insert(0, '/overlay')\nimport time\n" +
    "print('[boot-ms] main.py start:', time.ticks_ms())\ntry:\n" +
    "    from seedsigner.controller import Controller\n    _c = Controller.get_instance()\n" +
    "    _c.start()\nexcept Exception as e:\n    sys.print_exception(e)\n" +
    "    print('[main] Controller exited via exception; dropping to REPL.')\n",
};

let mod = null;
let wasm = null;
const files = {};
let lastFrame = -1;
let rgba = null;
let evPos = 0;
const benchWaiters = [];
let benchMs = null;

// Compiled files kept in the Cache Storage and revalidated by their ETag (304: the copy is used); the WebKit HTTP
// cache does not always keep or revalidate large files. Without Cache Storage: plain fetch.
const CACHE = "haller-emu-1";
async function cachedFetch(url) {
  let cache = null, copy = null;
  try { cache = await caches.open(CACHE); copy = await cache.match(url); } catch { cache = null; copy = null; }
  const etag = copy && copy.headers.get("ETag");
  const r = await fetch(url, { credentials: "same-origin", cache: "no-store", headers: etag ? { "If-None-Match": etag } : {} });
  if (r.status === 304 && copy) return copy;
  if (cache && r.status === 200 && r.headers.get("ETag")) cache.put(url, r.clone()).catch(() => {});
  return r;
}

async function fetchProgress(url, onBytes) {
  const r = await cachedFetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  const total = Number(r.headers.get("Content-Length")) || 0;
  // Null body: empty response read back from the Cache Storage (Chrome gives body === null for a 0-byte file), or a
  // response without a stream. Read in one go.
  if (!r.body) {
    const all = await r.arrayBuffer();
    onBytes(all.byteLength, total);
    return all;
  }
  const reader = r.body.getReader();
  const parts = [];
  let n = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    parts.push(value);
    n += value.length;
    onBytes(n, total);
  }
  const out = new Uint8Array(n);
  let o = 0;
  for (const p of parts) { out.set(p, o); o += p.length; }
  return out.buffer;
}

function loadScript(url) {
  return new Promise((ok, ko) => {
    const s = document.createElement("script");
    s.src = url;
    s.onload = ok;
    s.onerror = () => ko(new Error(`script ${url} not loaded`));
    document.head.appendChild(s);
  });
}

// photo -> 960 x 1280 RGB565 sensor field: photo scaled to fit the field, centered,
// borders of its mean color; RGB565 by truncation
function photoRgb565(bmp) {
  const s = Math.min(CAM_W / bmp.width, CAM_H / bmp.height);
  const w = Math.max(1, Math.round(bmp.width * s)), h = Math.max(1, Math.round(bmp.height * s));
  const small = new OffscreenCanvas(32, 32).getContext("2d");
  small.drawImage(bmp, 0, 0, 32, 32);
  const m = small.getImageData(0, 0, 32, 32).data;
  let r = 0, g = 0, b = 0;
  for (let i = 0; i < m.length; i += 4) { r += m[i]; g += m[i + 1]; b += m[i + 2]; }
  const k = m.length / 4;
  const cv = new OffscreenCanvas(CAM_W, CAM_H);
  const ctx = cv.getContext("2d");
  ctx.fillStyle = `rgb(${Math.floor(r / k)},${Math.floor(g / k)},${Math.floor(b / k)})`;
  ctx.fillRect(0, 0, CAM_W, CAM_H);
  ctx.imageSmoothingQuality = "high";
  ctx.drawImage(bmp, Math.floor((CAM_W - w) / 2), Math.floor((CAM_H - h) / 2), w, h);
  const px = ctx.getImageData(0, 0, CAM_W, CAM_H).data;
  const out = new Uint16Array(CAM_W * CAM_H);
  for (let i = 0, j = 0; j < out.length; i += 4, j++) {
    out[j] = ((px[i] >> 3) << 11) | ((px[i + 1] >> 2) << 5) | (px[i + 2] >> 3);
  }
  return new Uint8Array(out.buffer);   // little-endian, as on the board
}

const fmt = (v, digits = 1) => v.toLocaleString("en-US", { maximumFractionDigits: digits });

const esp32 = {
  id: "esp32",
  label: "ESP32-P4",
  screen: { w: W, h: H },
  input: "touch",
  apps: [{ id: "poc", label: "Haller camera demo" }, { id: "seedsigner", label: "SeedSigner" }],
  buildId: null,
  // Benchmark (emu_boot.py, EMU_BENCH): 300 secp256k1 public keys (C module of every firmware); board: 1957 ms.
  // Per firmware: reading of a page on the board (page_ms) and ratio page reading / benchmark of the WebAssembly code
  // (page_per_bench).
  references: {
    poc: {
      bench_ms: 1957, page_ms: 9930, page_per_bench: 8.66,
      source: "Camera demo: reading on the board = mean of the 3 pages of the identity check (10.5 / 9.4 / 9.9 s); " +
        "WebAssembly: 266 ms per page for 30.7 ms of benchmark",
    },
    // reading measured on the board: 16 demonstration pages, mean 5.25 s (3.5 to 8.2 s); WebAssembly: ratio
    // reading / benchmark 14.9
    integration: {
      bench_ms: 1957, page_ms: 5247, page_per_bench: 14.9,
      // reading paced on the board: board ms per instrumented engine call = total time of the 16 pages on the board
      // (84.0 s) / their calls counted under Node (5,049,082 calls). To be counted again when the engine changes.
      ms_per_call: 0.01663,
      source: "Handwritten seed reading: mean of the 16 demonstration pages on the board (5.2 s); " +
        "WebAssembly: 14.9 x benchmark",
    },
  },
  get reference() { return this.references[this.integration ? "integration" : "poc"]; },
  // Pacing as it runs ("paced" build, build.json): engine factor (above) and general factor (MicroPython
  // interpreter, LVGL, screens, bindings): ratio board / browser of the interpreter benchmark (bench_mp.py); the
  // secp256k1 benchmark (C) is shown, not applied; screen: at most one frame per scan of the ST7701 panel (16.7 ms).
  // Board: secp256k1 1037 ms, interpreter 179 ms (application stopped).
  pacedReference: { bench_ms: 1037, mp_ms: 179, screen_ms: 16.7 },
  paced: false,
  lastSpeed: null,
  onPrint: () => {},

  // reading of a page estimated in this browser = benchmark x (reading / benchmark, specific to the WebAssembly
  // code); factor = reading on the board / estimated reading here
  speed(c) {
    const r = this.reference;
    const pageNav = c.ms * r.page_per_bench;
    const f = r.page_ms / pageNav;
    const L = this.pacedReference;
    const fc = L.bench_ms / c.ms, fmp = c.mp_ms > 0 ? L.mp_ms / c.mp_ms : fc;
    this.lastSpeed = { engine: f, general: fmp, c: fc, mp: fmp };
    const s = (ms) => (ms >= 1000 ? fmt(ms / 1000) + " s" : Math.round(ms) + " ms");
    return {
      factor: f,
      text: `Reading a page: about ${s(pageNav)} of computation here, ${s(r.page_ms)} on the board.` +
        (this.paced ? ` Benchmark here ${s(c.ms)}. Only the reading is slowed down, paced on the board` +
          (r.ms_per_call ? ` (${(r.ms_per_call * 1000).toFixed(1)} µs of board time per engine call)` : "") +
          `; start-up, menus and screens run at browser speed.` +
          (f > 1 ? "" : " This browser is slower than the board: nothing is added.") : ""),
    };
  },

  supported() {
    if (typeof SharedArrayBuffer === "undefined" || !crossOriginIsolated) {
      return { ok: false, reason: "SharedArrayBuffer not available (page not cross-origin isolated)" };
    }
    if (typeof WebAssembly !== "object") return { ok: false, reason: "WebAssembly not available" };
    // WebAssembly exceptions and 128-bit SIMD: Chrome >= 95, Firefox >= 100, Safari >= 16.4
    const simd = new Uint8Array([0, 97, 115, 109, 1, 0, 0, 0, 1, 5, 1, 96, 0, 1, 123, 3, 2, 1, 0, 10, 10, 1, 8, 0,
      65, 0, 253, 15, 253, 98, 11]);
    if (!WebAssembly.validate(simd)) return { ok: false, reason: "WebAssembly SIMD not available (browser too old)" };
    return { ok: true };
  },

  // options.base: directory of the compiled files of the SeedSigner app with the built-in reading, used as is
  // (emulator page of the static site, where they sit next to this module); without it, esp32/ or esp32-integration/
  // onProgress(fraction, text, stage): stage is "download" or "compile"
  async load(onProgress, { app, base: wantedBase } = {}) {
    base = BASE;
    if (wantedBase) {
      base = new URL(wantedBase, location.href).href;
    } else if (app === "seedsigner") {
      const r = await fetch(BASE_INTEGRATION + "build.json", { credentials: "same-origin" });
      if (r.ok) base = BASE_INTEGRATION;
    }
    this.integration = Boolean(wantedBase) || base === BASE_INTEGRATION;
    const meta = await fetch(base + "build.json", { credentials: "same-origin" }).then((r) => (r.ok ? r.json() : {}));
    this.buildId = meta.id || null;
    this.paced = meta.paced === true;
    for (const f of ["emu_boot.py", "haller_app.py"]) {
      files[f] = new Uint8Array(await fetchProgress(base + f, () => {}));
    }
    files["bench_mp.py"] = this.paced ? new Uint8Array(await fetchProgress(base + "bench_mp.py", () => {})) : null;
    const t0 = performance.now();
    wasm = await fetchProgress(base + "esp32emu.wasm", (n, total) => {
      const mb = (x) => fmt(x / 1e6);
      onProgress(total ? 0.9 * n / total : 0.5, `Downloading: ${mb(n)}${total ? " / " + mb(total) : ""} MB`, "download");
    });
    onProgress(0.92, `Downloaded in ${((performance.now() - t0) / 1000).toFixed(1)} s; compiling…`, "compile");
    await loadScript(base + "esp32emu.js");
  },

  async start({ app, photo, bench }) {
    const print = (s) => this.onPrint(s);
    const integration = this.integration;
    const paced = this.paced;
    const cam = photo ? photoRgb565(photo) : null;
    const binary = wasm;
    mod = await globalThis.createEsp32Emu({
      // instantiated by the page from the binary already downloaded (wasmBinary alone is not enough: the module
      // downloaded it again); Emscripten passes the compiled module to the threads
      instantiateWasm: (imports, receive) => {
        WebAssembly.instantiate(binary, imports).then((r) => receive(r.instance, r.module));
        return {};
      },
      mainScriptUrlOrBlob: base + "esp32emu.js",
      locateFile: (p) => base + p,
      print,
      printErr: print,
      preRun: [(m) => {
        // environment and files before initialization: the C library reads the environment once
        m.ENV.EMU_DIR = SESSION;
        m.ENV.HOME = SESSION;
        m.ENV.EMU_SLOWDOWN_FILE = "slowdown";
        if (bench) m.ENV.EMU_BENCH = "1";
        if (paced) m.ENV.EMU_PACE = "1";
        const FS = m.FS;
        for (const d of [SESSION, SESSION + "/flash", SESSION + "/sd"]) FS.mkdir(d);
        FS.writeFile("/emu_boot.py", files["emu_boot.py"]);
        if (files["haller_app.py"].length) FS.writeFile(SESSION + "/flash/haller_app.py", files["haller_app.py"]);
        if (integration && app === "seedsigner") {
          // advanced setting "Handwritten seeds" enabled on the SD card
          FS.writeFile(SESSION + "/sd/settings.json", JSON.stringify({ persistent_settings: "E", handwritten_seeds: "E" }));
        }
        FS.writeFile(SESSION + "/flash/main.py", MAIN_PY[app] || MAIN_PY.poc);
        FS.writeFile(SESSION + "/slowdown", "1");
        if (files["bench_mp.py"]) FS.writeFile(SESSION + "/bench_mp.py", files["bench_mp.py"]);
        if (cam) FS.writeFile(SESSION + "/camera.rgb565", cam);
      }],
    });
    wasm = null;
    mod.callMain(["-X", "heapsize=64K", "/emu_boot.py", SESSION + "/flash", SESSION + "/sd"]);
  },

  // benchmark run at start-up (start({bench: true}): EMU_BENCH), result read from the log by poll()
  bench() {
    if (benchMs !== null) return Promise.resolve({ ...benchMs });
    return new Promise((ok) => benchWaiters.push((b) => ok({ ...b })));
  },

  frame() {
    if (!mod) return null;
    const n = mod._emu_web_frame();
    const fb = mod._emu_web_fb();
    if (n === lastFrame || !fb) return null;
    lastFrame = n;
    const px = new Uint16Array(mod.HEAPU16.buffer, fb, W * H);
    if (!rgba) rgba = new ImageData(W, H);
    const d = rgba.data;
    for (let i = 0, j = 0; i < px.length; i++, j += 4) {
      const v = px[i];
      d[j] = ((v >> 11) << 3) | (v >> 13);
      d[j + 1] = (((v >> 5) & 63) << 2) | ((v >> 9) & 3);
      d[j + 2] = ((v & 31) << 3) | ((v >> 2) & 7);
      d[j + 3] = 255;
    }
    return rgba;
  },

  touch(x, y, pressed) {
    if (mod) mod._emu_web_touch(x, y, pressed ? 1 : 0);
  },

  async setPhoto(bmp) {
    if (mod) mod.FS.writeFile(SESSION + "/camera.rgb565", photoRgb565(bmp));
  },

  // f: engine factor chosen by the page (1: no slowdown). "Paced" build: factors passed to the C code
  // (pace_factors, pace_screen_ms), the factor is only logged by emu_boot.py; otherwise a pause after the reading.
  // Start-up is never slowed down (the WebAssembly start-up does work the board does not do at the same cost): the
  // factors are only set at the first view of the app ("view" event of emu_boot.py, read by poll()).
  wantedFactors: null,
  started: false,
  async setSlowdown(f) {
    if (!mod) return;
    mod.FS.writeFile(SESSION + "/slowdown", String(f));
    const on = f > 1 && this.lastSpeed;
    // only the reading is slowed down; navigation, screens and menus run at browser speed (nearly instant on the
    // board, and factors derived from benchmarks over-slowed phones)
    this.wantedFactors = { engine: on ? f : 1, general: 1, screen: 0, msPerCall: on ? (this.reference.ms_per_call || 0) : 0 };
    this.applyFactors();
  },
  applyFactors() {
    if (!mod || !this.paced || !mod._pace_factors || !this.wantedFactors) return;
    const v = this.started ? this.wantedFactors : { engine: 1, general: 1, screen: 0, msPerCall: 0 };
    mod._pace_factors(v.engine, v.general);
    mod._pace_screen_ms(v.screen);
    // reading paced on the board by counting calls (builds that have it); otherwise elapsed time x factor
    if (mod._pace_engine_ms_per_call) mod._pace_engine_ms_per_call(v.msPerCall || 0);
  },

  // new lines of the emulator log (emu_events.jsonl, without the words read)
  poll() {
    if (!mod) return [];
    let data;
    try {
      const st = mod.FS.stat(SESSION + "/emu_events.jsonl");
      if (st.size <= evPos) return [];
      data = mod.FS.readFile(SESSION + "/emu_events.jsonl").subarray(evPos);
    } catch { return []; }
    const nl = data.lastIndexOf(10);
    if (nl < 0) return [];
    evPos += nl + 1;
    const out = [];
    for (const line of new TextDecoder().decode(data.subarray(0, nl)).split("\n")) {
      try {
        const ev = JSON.parse(line);
        if (ev.ev === "view" && !esp32.started) {   // first screen of the app: the slowdown starts
          esp32.started = true;
          esp32.applyFactors();
        }
        if (ev.ev === "bench") {
          benchMs = { ms: ev.ms, mp_ms: ev.mp_ms };
          benchWaiters.splice(0).forEach((f) => f(benchMs));
        }
        const f = ev.factor || 1;
        // computation already paced: host_ms is the emulated time, the browser time is estimated
        const times = () => (esp32.paced ? { nav_ms: ev.host_ms / f, emu_ms: ev.host_ms }
          : { nav_ms: ev.host_ms, emu_ms: ev.host_ms * f });
        if (ev.ev === "read") {   // camera demo reading
          out.push({ ev: "read", ...times(), factor: f,
            details: [["Word boxes", String(ev.boxes)], ["Words read with p ≥ 0.5", String(ev.sure)]] });
        } else if (ev.ev === "seed_read") {   // reading built into the SeedSigner app, without the words
          out.push({ ev: "read", ...times(), factor: f,
            raw: ev,   // fields of the event (status, word count, checksum...), without the words
            details: [["Status", ev.status], ["Words", String(ev.words)], ["BIP39 checksum", ev.checksum ? "valid" : "invalid"],
              ["Review", ev.review_optional ? "optional" : "required"], ["Uncertain words", String(ev.doubtful)]] });
        } else {
          out.push(ev);
        }
      } catch { /* incomplete line */ }
    }
    return out;
  },
};

export default esp32;
