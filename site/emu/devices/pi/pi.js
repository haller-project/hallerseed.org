// SeedSigner emulator (Raspberry Pi Zero, 240 x 240 screen, joystick and 3 keys) in the browser.
// SeedSigner (Python) runs under Pyodide in a Web Worker (pi-worker.js); the C engine of Haller is compiled to
// WebAssembly (Emscripten side module loaded by ctypes). No computation on a server.
// Common device contract (in-browser emulator page):
//   { id, label, screen, supported(), load(onProgress), start({photo}), frame(), key(name, pressed), keys(names),
//     setPhoto(ImageBitmap|Blob|ArrayBuffer, name), bench(), reference, setSlowdown(f), onEvent(cb) }
// Files served from base (same origin): pi.js, pi-worker.js, manifest.json, pyodide/, app-<sha>.zip,
// bench_page.jpg.

const KEYS = ["up", "down", "left", "right", "press", "key1", "key2", "key3"];
const MIN_HOLD_MS = 70;   // SeedSigner reads the pins every 10 ms; a shorter press can go unnoticed

// options.sync: forces the mode without JSPI (tests in Chrome); without JSPI, it is used by default.
export function createPi(base = new URL("./", import.meta.url).href, options = {}) {
  let worker = null, seq = 0, manifest = null;
  // Mode without JSPI (Firefox, Safari): after start-up, SeedSigner holds the worker and never yields; the messages
  // go through a mailbox in shared memory (see pi-worker.js), one at a time.
  const hasJspi = typeof WebAssembly !== "undefined" && typeof WebAssembly.Suspending === "function";
  const isolated = typeof SharedArrayBuffer !== "undefined" && globalThis.crossOriginIsolated;
  const sync = isolated && (Boolean(options.sync) || !hasJspi);
  const MAIL_BYTES = 16 << 20;
  const mailbox = sync ? { ctrl: new SharedArrayBuffer(16), data: new SharedArrayBuffer(MAIL_BYTES) } : null;
  const mailCtrl = sync ? new Int32Array(mailbox.ctrl) : null;
  const mailQueue = [];
  let booted = false, mailTimer = null;
  const pending = new Map();
  let lastFrame = null, frameChanged = false;
  const listeners = [];
  const pressedAt = {};
  let started = false, wantedPace = null;   // first view seen, wanted factors (setSlowdown)
  // keys in shared memory (isolated page): per key [held, number of presses], read by GPIO.input of the worker in
  // real time; otherwise messages to the worker
  const shared = typeof SharedArrayBuffer !== "undefined" && globalThis.crossOriginIsolated
    ? new Int32Array(new SharedArrayBuffer(4 * 2 * KEYS.length)) : null;

  function pumpMail() {
    while (mailQueue.length && Atomics.load(mailCtrl, 3) === Atomics.load(mailCtrl, 0)) {
      const { header, bytes } = mailQueue.shift();
      const h = new TextEncoder().encode(JSON.stringify(header));
      const n = bytes ? bytes.byteLength : 0;
      if (h.length + n > MAIL_BYTES) {
        const p = pending.get(header.id);
        pending.delete(header.id);
        if (p) p.reject(new Error("message too large for the mailbox"));
        continue;
      }
      const d = new Uint8Array(mailbox.data);
      d.set(h, 0);
      if (n) d.set(new Uint8Array(bytes), h.length);
      mailCtrl[1] = h.length;
      mailCtrl[2] = n;
      Atomics.add(mailCtrl, 0, 1);
    }
    if (mailQueue.length && !mailTimer) mailTimer = setTimeout(() => { mailTimer = null; pumpMail(); }, 10);
  }

  function call(t, data = {}, transfer = []) {
    return new Promise((resolve, reject) => {
      const id = ++seq;
      pending.set(id, { resolve, reject });
      if (sync && booted) {
        const { bytes, ...rest } = data;
        mailQueue.push({ header: { t, id, ...rest }, bytes: bytes || null });
        pumpMail();
      } else {
        worker.postMessage({ t, id, ...data }, transfer);
      }
    });
  }

  function onMessage(e) {
    const m = e.data;
    if (m.t === "frame") {
      lastFrame = { w: m.w, h: m.h, rgba: new Uint8ClampedArray(m.rgba) };
      frameChanged = true;
    } else if (m.t === "event") {
      if (m.event.kind === "view" && !started) {   // first SeedSigner screen: the slowdown starts
        started = true;
        if (wantedPace) call("pace", wantedPace);
      }
      for (const cb of listeners) cb(m.event);
    } else if (m.t === "progress") {
      device._onProgress && device._onProgress(m.stage, m.fraction);
    } else if (m.t === "reply") {
      const p = pending.get(m.id);
      pending.delete(m.id);
      if (p) m.error ? p.reject(new Error(m.error)) : p.resolve(m.result);
    }
  }

  async function photoBytes(photo) {
    if (photo == null) return null;
    if (photo instanceof ArrayBuffer) return photo;
    if (ArrayBuffer.isView(photo)) return photo.buffer.slice(photo.byteOffset, photo.byteOffset + photo.byteLength);
    if (photo instanceof Blob) return await photo.arrayBuffer();
    // ImageBitmap or canvas: re-encoded as JPEG (quality 0.95)
    const c = new OffscreenCanvas(photo.width, photo.height);
    c.getContext("2d").drawImage(photo, 0, 0);
    return await (await c.convertToBlob({ type: "image/jpeg", quality: 0.95 })).arrayBuffer();
  }

  const device = {
    id: "pi",
    label: "Raspberry Pi Zero (SeedSigner)",
    screen: { w: 240, h: 240 },
    keysAvailable: KEYS,
    // Device reference: the same benchmark (bench_calibration.py) measured on a Pi Zero
    reference: { device_bench_ms: 5756, device_python_ms: 1920, source: "Raspberry Pi Zero, 2026-12-03" },
    manifest: null,

    sync,
    supported() {
      if (typeof WebAssembly === "undefined") return { ok: false, reason: "WebAssembly not available" };
      if (sync) return { ok: true, mode: "sync" };
      if (typeof WebAssembly.Suspending !== "function")
        return { ok: false, reason: "this browser does not support JSPI (WebAssembly JavaScript Promise Integration), " +
                                    "needed by the SeedSigner threads: use Chrome or Edge 137 or later" };
      return { ok: true };
    },

    // Available builds (manifest.json: apps); options.branch chooses one, otherwise the default
    async branches() {
      manifest = manifest || await (await fetch(`${base}manifest.json`, { cache: "no-cache" })).json();
      return Object.entries(manifest.apps || { [manifest.branch]: manifest })
        .map(([branch, a]) => ({ branch, commit: a.commit, default: branch === (manifest.default || manifest.branch) }));
    },

    async load(onProgress, options = {}) {
      device._onProgress = onProgress;
      const stamps = { load_at: Date.now() };
      manifest = await (await fetch(`${base}manifest.json`, { cache: "no-cache" })).json();
      device.manifest = manifest;
      stamps.manifest_at = Date.now();
      worker = new Worker(new URL("./pi-worker.js", import.meta.url), { type: "module" });
      worker.onmessage = onMessage;
      worker.onerror = (e) => { for (const cb of listeners) cb({ kind: "crash", error: e.message || "worker" }); };
      const branch = options.branch && manifest.apps && manifest.apps[options.branch] ? options.branch
                     : (manifest.default || manifest.branch);
      const app = manifest.apps ? manifest.apps[branch] : manifest;
      // manifest.pyodide_url: versioned directory of Pyodide (public site, relative to the manifest); without it, base + "pyodide/"
      const pyodideUrl = manifest.pyodide_url ? new URL(manifest.pyodide_url, base).href : null;
      const r = await call("load", { baseUrl: base, pyodideUrl, app: app.app, keysBuffer: shared ? shared.buffer : null,
                                     syncMode: sync, mailbox });
      stamps.done_at = Date.now();
      return { ...r, stamps, branch, commit: app.commit, libMode: app.lib_mode || "" };
    },

    async start({ photo, photoName } = {}) {
      if (photo !== undefined) await device.setPhoto(photo, photoName);
      await call("start");
      booted = true;
    },

    frame() {
      if (!frameChanged) return null;
      frameChanged = false;
      return lastFrame;
    },

    lastFrame() { return lastFrame; },

    key(name, pressed) {
      if (!KEYS.includes(name)) return;
      if (shared) {
        const i = KEYS.indexOf(name);
        if (pressed) {
          pressedAt[name] = performance.now();
          Atomics.store(shared, 2 * i, 1);
          Atomics.add(shared, 2 * i + 1, 1);
        } else {
          const held = performance.now() - (pressedAt[name] || 0);
          const release = () => Atomics.store(shared, 2 * i, 0);
          held < MIN_HOLD_MS ? setTimeout(release, MIN_HOLD_MS - held) : release();
        }
        return;
      }
      if (pressed) {
        pressedAt[name] = performance.now();
        call("key", { name, pressed: true });
      } else {
        const held = performance.now() - (pressedAt[name] || 0);
        const release = () => call("key", { name, pressed: false, at: Date.now() });   // dated release (real time)
        held < MIN_HOLD_MS ? setTimeout(release, MIN_HOLD_MS - held) : release();
      }
    },

    // Several steps in a row (drag, wheel), a 150 ms press each
    keys(names) { return call("keys", { names: names.filter(n => KEYS.includes(n)) }); },

    async setPhoto(photo, name = "photo") {
      const bytes = await photoBytes(photo);
      await call("photo", { bytes, name }, bytes ? [bytes] : []);
    },

    // Calibration benchmark (about 1 s in a recent browser; loads the reading engine on the way):
    // { ms (engine), python_ms, engine_factor, python_factor, ... }
    async bench() {
      const r = await call("bench");
      return { ...r, ms: r.engine_s * 1000, python_ms: r.python_s * 1000 };
    },

    // f = device time / browser time (>= 1: the reading is lengthened; < 1: nothing is sped up)
    // python, screenMs: pacing as it runs (instrumented engine): factor of Python and Pillow, time to send one frame
    // to the screen of the Pi
    // Start-up is never slowed down (the emulator is ready almost at once): the factors are passed to the worker at
    // the first SeedSigner view ("view" event).
    async setSlowdown(f, enabled = true, python = 1, screenMs = 0, msPerCall = 0) {
      wantedPace = { readFactor: f, enabled, python, screenMs, msPerCall };
      if (started) await call("pace", wantedPace);
    },

    onEvent(cb) { listeners.push(cb); },

    stop() { if (worker) worker.terminate(); worker = null; },
  };
  return device;
}

export default createPi;
