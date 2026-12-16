/* Service worker that makes a static site cross-origin isolated.
 *
 * Static hosts such as GitHub Pages cannot send the Cross-Origin-Opener-Policy and Cross-Origin-Embedder-Policy
 * headers that SharedArrayBuffer and WebAssembly threads require. This worker answers every same-origin request
 * of its scope with a copy of the network response carrying those headers. It must be served from the root of the
 * site (its scope is its own directory); every page loads coi.js, which registers it and reloads the page once.
 * Cross-origin requests are passed through untouched (a cross-origin resource without CORP or CORS is then
 * blocked by the browser: the site loads nothing from other origins).
 */
"use strict";

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.cache === "only-if-cached" && req.mode !== "same-origin") return;
  if (new URL(req.url).origin !== self.location.origin) return;
  event.respondWith((async () => {
    const res = await fetch(req);
    if (res.status === 0 || res.type === "opaque" || res.type === "opaqueredirect") return res;
    const headers = new Headers(res.headers);
    headers.set("Cross-Origin-Opener-Policy", "same-origin");
    headers.set("Cross-Origin-Embedder-Policy", "require-corp");
    headers.set("Cross-Origin-Resource-Policy", "same-origin");
    return new Response(res.body, { status: res.status, statusText: res.statusText, headers });
  })());
});
