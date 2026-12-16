/* Cross-origin isolation for a static host (see coi-sw.js).
 *
 * Load this script first, synchronously, in the <head> of every page of the site:
 *   <script src="emu/coi.js"></script>      (path relative to the page)
 * coi-sw.js is expected at the root of the site, that is one directory above this script. When the page is not yet
 * isolated, the script registers the worker and reloads the page once it controls it (first visit only). A host that
 * already sends the headers needs nothing: the script does nothing when the page is isolated.
 * window.coiStatus tells the page what happened: "isolated", "reloading", "unsupported" or "failed".
 */
(function () {
  "use strict";
  var KEY = "coi-reloaded";
  if (window.crossOriginIsolated) {
    window.coiStatus = "isolated";
    try { sessionStorage.removeItem(KEY); } catch (e) { /* storage disabled */ }
    return;
  }
  if (!window.isSecureContext || !("serviceWorker" in navigator)) {
    window.coiStatus = "unsupported";
    return;
  }
  var script = document.currentScript && document.currentScript.src;
  var root = new URL("../", script || location.href);
  var reloaded = false;
  try { reloaded = sessionStorage.getItem(KEY) === "1"; } catch (e) { /* storage disabled */ }
  window.coiStatus = "reloading";
  navigator.serviceWorker.register(new URL("coi-sw.js", root).href, { scope: root.pathname }).then(function (reg) {
    function reload() {
      if (reloaded) { window.coiStatus = "failed"; return; }   // one attempt only: no reload loop
      try { sessionStorage.setItem(KEY, "1"); } catch (e) { /* storage disabled */ }
      location.reload();
    }
    if (navigator.serviceWorker.controller) { reload(); return; }
    navigator.serviceWorker.addEventListener("controllerchange", reload);
    var w = reg.installing || reg.waiting || reg.active;
    if (w && w.state === "activated" && !navigator.serviceWorker.controller) reload();
  }, function () { window.coiStatus = "failed"; });
})();
