// Generate page: random test seed, its fingerprint and Word Check Code, shown in a neutral format to copy.
import { esc, seedBox, track } from "./common.js";
import { mnemonic, fingerprint, checkCode } from "./seed.js";

const $ = (id) => document.getElementById(id);
let length = 12;

async function draw() {
  $("hcard").innerHTML = `<span class="muted small">Generating…</span>`;
  try {
    const words = await mnemonic(length);
    const [fp, cc] = await Promise.all([fingerprint(words), checkCode(words)]);
    $("hcard").innerHTML = seedBox(words, fp, cc);
    track("generate", { words: String(length) });
  } catch (e) {
    $("hcard").innerHTML = `<span style="color:var(--err)">${esc(e.message)}</span>`;
  }
}

document.querySelectorAll("#len button").forEach((b) => b.addEventListener("click", () => {
  length = +b.dataset.len;
  document.querySelectorAll("#len button").forEach((x) => x.classList.toggle("on", x === b));
  draw();
}));
$("gen").onclick = draw;
draw();
