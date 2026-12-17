// Library page: filters in the URL (shareable link), detail dialog, links to the Try page.
import { esc, track } from "./common.js";
import { selFromParams, selToParams, pageHtml, isWordsOnly } from "./lib.js";
import { picker } from "./picker.js";

const params = new URLSearchParams(location.search);
const sel = selFromParams(params);
const dlg = document.getElementById("dlg");
for (const d of ["pi", "esp32"])
  document.getElementById(`try-${d}`).addEventListener("click", () => {
    const id = new URLSearchParams(location.search).get("page");
    track("library_try", { device: d, page: id || "none" });
  });

function open(p) {
  if (!p) return;
  document.getElementById("dtitle").textContent = p.title || p.id;
  document.getElementById("did").textContent = p.title ? p.id : "";
  document.getElementById("dbody").innerHTML = pageHtml(p, "pi");
  document.getElementById("try-pi").href = `demo.html?device=pi&page=${encodeURIComponent(p.id)}`;
  document.getElementById("try-esp32").href = `demo.html?device=esp32&page=${encodeURIComponent(p.id)}`;
  document.getElementById("try-esp32").hidden = isWordsOnly(p);   // the last-word tool is only in the Pi Zero demo
  const u = new URLSearchParams(location.search); u.set("page", p.id);
  history.replaceState(null, "", "?" + u);
  if (!dlg.open) dlg.showModal();
  track("library_page", { page: p.id });
}
function close() {
  dlg.close();
}
dlg.addEventListener("close", () => {
  const u = new URLSearchParams(location.search); u.delete("page");
  history.replaceState(null, "", u.toString() ? "?" + u : location.pathname);
});
document.getElementById("dclose").onclick = close;
dlg.addEventListener("click", (e) => { if (e.target === dlg) close(); });

// phones: the filters open as a full-screen sheet
const fbox = document.getElementById("filters");
const openSheet = (on) => { fbox.classList.toggle("open", on); document.body.style.overflow = on ? "hidden" : ""; };
document.getElementById("fopen").onclick = () => openSheet(true);
document.getElementById("fclose").onclick = () => openSheet(false);
document.getElementById("fshow").onclick = () => { openSheet(false); scrollTo({ top: 0 }); };

function summary(n, active) {
  document.getElementById("fopen").textContent = active ? `Filters (${active})` : "Filters";
  document.getElementById("fshow").textContent = `Show ${n} page${n === 1 ? "" : "s"}`;
  document.getElementById("count2").textContent = `${n} page${n === 1 ? "" : "s"}`;
}

try {
  const pk = await picker({
    filtersEl: document.getElementById("fbody"),
    thumbsEl: document.getElementById("thumbs"),
    countEl: document.getElementById("count"),
    moreEl: document.getElementById("more"),
    sel,
    onChange(s, n, active) {
      const u = selToParams(s, new URLSearchParams(location.search));
      history.replaceState(null, "", u.toString() ? "?" + u : location.pathname);
      summary(n, active);
    },
    onPick: open,
    track,
  });
  document.getElementById("reset").onclick = () => pk.reset();
  document.getElementById("reset2").onclick = () => pk.reset();
  if (params.get("page")) open(pk.pages.find((p) => p.id === params.get("page")));
} catch (err) {
  document.getElementById("count").innerHTML = `<span style="color:var(--err)">${esc(err.message)}</span>`;
}
