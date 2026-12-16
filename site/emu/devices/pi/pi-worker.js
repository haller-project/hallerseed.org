// SeedSigner emulator (Pi Zero) in the browser: Web Worker that runs Pyodide and SeedSigner.
// SeedSigner code unchanged; emulation layer: emu/web_emu.py and emu/coop.py of the archive. Messages: see pi.js.
let py = null;       // Pyodide instance
let emu = null;      // Python module web_emu
let base = "";       // URL of the files (pi.js, pyodide/, app-*.zip)
let pyo = "";        // URL of the Pyodide files: base + "pyodide/", or versioned directory of the manifest (pyodideUrl)
let pyoFixed = false; // versioned pyo: immutable content, copy of the Cache Storage served without a request
// Mode without JSPI (Firefox, Safari): SeedSigner runs on the worker stack and never yields; the messages of the page
// then arrive through a mailbox in shared memory, read by Python at each pass of the scheduler (coop_gen.py):
// ctrl = [number written, header bytes, data bytes, number processed], data = JSON header then data (photo).
let sync = false;
let mailCtrl = null, mailData = null, benchBytes = null;

const post = (m, transfer = []) => postMessage(m, transfer);

// Emulator files (under base) kept in the Cache Storage and revalidated by their ETag: an unchanged version comes back
// as 304 and the copy is used. The HTTP cache is not enough: WebKit does not always keep or revalidate large files
// (Pyodide, WebAssembly) and each visit downloaded the emulator again (about 13 MB). Pyodide downloads its files with
// fetch: the global function of the worker is replaced. Without Cache Storage (private browsing...): plain fetch.
// Pyodide in a versioned directory (pyoFixed, public site: /pub/pyodide-<digest>/, served by the CDN with
// Cache-Control immutable): the copy is used without a request; otherwise a plain request (HTTP cache allowed).
const CACHE = "haller-emu-1";
const rawFetch = globalThis.fetch.bind(globalThis);
const checked = new Set();    // URLs revalidated by this worker: copy served without a new request
const pending = new Map();    // URL -> write of the copy in progress
async function cachedFetch(input, init = {}) {
  const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
  const fixed = pyoFixed && url.startsWith(pyo);
  if (!base || !(url.startsWith(base) || fixed) || (init.method && init.method !== "GET") || typeof caches === "undefined")
    return rawFetch(input, init);
  let cache = null, copy = null;
  try {
    if (pending.has(url)) await pending.get(url);
    cache = await caches.open(CACHE);
    copy = await cache.match(url);
  } catch { cache = null; copy = null; }
  if (copy && (fixed || checked.has(url))) return copy;
  const etag = !fixed && copy && copy.headers.get("ETag");
  const opts = fixed ? { credentials: "same-origin" } : { credentials: "same-origin", cache: "no-store" };
  if (etag) opts.headers = { "If-None-Match": etag };
  else if (init.integrity) opts.integrity = init.integrity;
  const r = await rawFetch(url, opts);
  if (r.status === 304 && copy) { checked.add(url); return copy; }
  if (cache && r.status === 200 && (fixed || r.headers.get("ETag"))) {
    const p = cache.put(url, r.clone()).then(() => checked.add(url)).catch(() => {});
    pending.set(url, p);
    p.finally(() => pending.delete(url));
  }
  return r;
}
globalThis.fetch = cachedFetch;

// Application archives of another version removed from the cache (one per build), as well as the copies of Pyodide
// no longer used: another versioned directory, or base + "pyodide/" when pyo is versioned.
async function purgeArchives(app) {
  try {
    const cache = await caches.open(CACHE);
    for (const req of await cache.keys())
      if ((req.url.startsWith(base) && /\/app-[0-9a-f]+\.zip$/.test(req.url) && !req.url.endsWith("/" + app))
          || (pyoFixed && !req.url.startsWith(pyo)
              && (/\/pub\/pyodide-[0-9a-f]+\//.test(req.url) || req.url.startsWith(base + "pyodide/"))))
        await cache.delete(req);
  } catch { /* cache not available */ }
}

// Blocking wait of the worker thread for pacing (pace.c, pace.py): Atomics.wait on shared memory (isolated page,
// COOP/COEP); otherwise a busy wait.
const paceCell = typeof SharedArrayBuffer !== "undefined" ? new Int32Array(new SharedArrayBuffer(4)) : null;
globalThis.emuPaceWait = (ms) => {
  if (!(ms > 0)) return;
  if (paceCell) { Atomics.wait(paceCell, 0, 0, ms); return; }
  const end = performance.now() + ms;
  while (performance.now() < end) { /* busy wait */ }
};
const progress = (stage, fraction) => post({ t: "progress", stage, fraction });

const bridge = {
  frame(buf, w, h) {
    const rgba = new Uint8ClampedArray(buf.length);
    rgba.set(buf);
    post({ t: "frame", w, h, rgba: rgba.buffer }, [rgba.buffer]);
  },
  event(json) { post({ t: "event", event: JSON.parse(json) }); },
};

async function fetchWithProgress(url, onFraction) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url}: HTTP ${r.status}`);
  const total = +r.headers.get("content-length") || 0;
  if (!total || !r.body) return new Uint8Array(await r.arrayBuffer());
  const reader = r.body.getReader();
  const out = new Uint8Array(total);
  let got = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    if (got + value.length > out.length) { // announced size is the compressed one: fallback
      const chunks = [out.slice(0, got), value];
      for (;;) { const n = await reader.read(); if (n.done) break; chunks.push(n.value); }
      return new Uint8Array(await new Blob(chunks).arrayBuffer());
    }
    out.set(value, got); got += value.length;
    onFraction(got / total);
  }
  return out.subarray(0, got);
}

const handlers = {
  async load({ baseUrl, pyodideUrl, app, keysBuffer, syncMode, mailbox }) {
    base = baseUrl;
    pyoFixed = Boolean(pyodideUrl);
    pyo = pyodideUrl || `${base}pyodide/`;
    const t0 = performance.now();
    const times = { received_at: Date.now() };
    progress("pyodide", 0);
    const appBytes = fetchWithProgress(`${base}${app}`, f => progress("app", f));
    // numpy and Pillow downloaded now, in parallel with Pyodide (loadPackage only asks for them once Pyodide has
    // started): loadPackage then takes them from the HTTP cache of the browser (revalidation 304). Failure ignored:
    // loadPackage then downloads them itself.
    const prefetch = fetch(`${pyo}pyodide-lock.json`).then(r => r.json())
      .then(lock => Promise.all(["numpy", "pillow"].map(n => lock.packages[n]
        && fetch(`${pyo}${lock.packages[n].file_name}`).then(r => r.arrayBuffer()).then(() => null))))
      .catch(() => null);
    const benchP = syncMode ? fetch(`${base}bench_page.jpg`).then(r => r.arrayBuffer()) : null;
    const { loadPyodide } = await import(`${pyo}pyodide.mjs`);
    py = await loadPyodide({ indexURL: pyo, stdout: s => console.log(s), stderr: s => console.warn(s) });
    times.pyodide_s = (performance.now() - t0) / 1000;
    progress("packages", 0.5);
    await prefetch;
    await py.loadPackage(["numpy", "pillow"], { messageCallback: () => {} });
    times.packages_s = (performance.now() - t0) / 1000;
    py.unpackArchive(await appBytes, "zip", { extractDir: "/app" });
    progress("imports", 0.8);
    py.globals.set("bridge", bridge);
    sync = Boolean(syncMode);
    if (sync) {
      mailCtrl = new Int32Array(mailbox.ctrl);
      mailData = new Uint8Array(mailbox.data);
      benchBytes = new Uint8Array(await benchP);
    }
    py.globals.set("COOP_SYNC", sync);
    py.runPython(`
import sys
sys.path[:0] = ["/app/emu", "/app/deps", "/app/src"]
import web_emu, coop
web_emu.S.bridge = bridge
import inspect
if "sync" in inspect.signature(web_emu.prepare).parameters:
    web_emu.prepare(sync=COOP_SYNC)
elif COOP_SYNC:
    raise RuntimeError("archive without the mode without JSPI (coop_gen)")
else:
    web_emu.prepare()
`);
    emu = py.globals.get("web_emu");
    // keys in shared memory (recent archives: set_shared_keys); otherwise "key" messages
    if (keysBuffer && emu.set_shared_keys) emu.set_shared_keys(new Int32Array(keysBuffer));
    times.ready_s = (performance.now() - t0) / 1000;
    times.ready_at = Date.now();
    purgeArchives(app);
    progress("ready", 1);
    return { times };
  },
  async start() {
    if (sync) {
      // reply first: boot never yields (the next messages go through the mailbox)
      setTimeout(() => {
        try { py.runPython(`web_emu.boot(bridge)`); }
        catch (err) { post({ t: "event", event: { kind: "crash", error: String(err && err.message || err).slice(-2000) } }); }
      }, 0);
      return { sync: true };
    }
    py.runPython(`coop.spawn(web_emu.boot, bridge)`);
    return {};
  },
  async key({ name, pressed, at }) { emu.set_pin(name, pressed, at || null); return {}; },
  async keys({ names }) { emu.press_queue(py.toPy(names)); return {}; },
  async photo({ bytes, name }) { emu.set_photo(bytes ? new Uint8Array(bytes) : null, name || null); return {}; },
  async pace({ readFactor, enabled, python, screenMs, msPerCall }) {
    // archive from before pacing as it runs: set_pace(read_factor, render_factor, enabled)
    if (screenMs) emu.set_pace(readFactor, python || 1.0, enabled, screenMs, msPerCall || 0);
    else emu.set_pace(readFactor, 1.0, enabled);
    return {};
  },
  async bench() {
    const r = await fetch(`${base}bench_page.jpg`);
    const bytes = new Uint8Array(await r.arrayBuffer());
    py.globals.set("bench_bytes", bytes);
    const out = await py.runPythonAsync(`
import json
from pyodide.ffi import run_sync
res = await coop.spawn(web_emu.calibrate, bench_bytes.to_py())
json.dumps(res)
`);
    return JSON.parse(out);
  },
};

// Mode without JSPI: messages of the mailbox, handled synchronously (called by coop_gen from Python)
function syncDispatch(m, payload) {
  switch (m.t) {
    case "photo": emu.set_photo(payload && payload.length ? payload : null, m.name || null); return {};
    case "key": emu.set_pin(m.name, m.pressed, m.at || null); return {};
    case "keys": emu.press_queue(py.toPy(m.names)); return {};
    case "pace":
      if (m.screenMs) emu.set_pace(m.readFactor, m.python || 1.0, m.enabled, m.screenMs, m.msPerCall || 0);
      else emu.set_pace(m.readFactor, 1.0, m.enabled);
      return {};
    case "bench": {
      py.globals.set("bench_bytes", benchBytes);
      return JSON.parse(py.runPython(`import json; json.dumps(web_emu.calibrate(bench_bytes.to_py()))`));
    }
    default: throw new Error("unknown message: " + m.t);
  }
}

globalThis.emuPollMailbox = () => {
  if (!mailCtrl) return;
  const n = Atomics.load(mailCtrl, 0);
  if (n === Atomics.load(mailCtrl, 3)) return;
  const hl = mailCtrl[1], dl = mailCtrl[2];
  const m = JSON.parse(new TextDecoder().decode(mailData.slice(0, hl)));
  const payload = dl ? mailData.slice(hl, hl + dl) : null;
  Atomics.store(mailCtrl, 3, n);
  Atomics.notify(mailCtrl, 3);
  try {
    post({ t: "reply", id: m.id, result: syncDispatch(m, payload) });
  } catch (err) {
    post({ t: "reply", id: m.id, error: String(err && err.message || err).slice(-4000) });
  }
};

onmessage = async (e) => {
  const m = e.data;
  try {
    const result = await handlers[m.t](m);
    post({ t: "reply", id: m.id, result });
  } catch (err) {
    post({ t: "reply", id: m.id, error: String(err && err.message || err).slice(-4000) });
  }
};
