// Inline SVG diagrams of the Haller site. An element <div data-diagram="pipeline"></div> receives the diagram,
// laid out in a row on wide screens and in a column on phones (classes d-wide and d-tall of style.css).
const INK = "#15181c", DIM = "#5a636d", LINE = "#dfe2e6", BLUE = "#1d2f7a", OK = "#1a7f37", WARN = "#8a5a00", ACC = "#b8430b";
const F = `font-family="system-ui, -apple-system, Segoe UI, Roboto, sans-serif"`;
const M = `font-family="ui-monospace, Menlo, Consolas, monospace"`;

function t(x, y, s, o = "") { return `<text x="${x}" y="${y}" ${F} ${o}>${s}</text>`; }

// one step: [illustration drawn in a 220 x 136 area, header drawn by title()]
const STEPS = [
  () => [`
    <rect x="70" y="16" width="80" height="104" rx="3" fill="#fff" stroke="${INK}" stroke-width="1.5"/>
    <path d="M80 34h30M80 46h40M80 58h26M80 70h36M80 82h30M80 94h24" stroke="${BLUE}" stroke-width="2" stroke-linecap="round"/>
    <path d="M80 108h22" stroke="${ACC}" stroke-width="2" stroke-linecap="round"/>
    <rect x="56" y="6" width="108" height="124" rx="6" fill="none" stroke="${DIM}" stroke-width="1.2" stroke-dasharray="5 4"/>`, title(1, "Scan", "point the camera at the page")],
  () => [`
    ${t(46, 43, "1", `class="hand" fill="${BLUE}" font-size="19"`)}${t(68, 43, "SETTLE", `class="hand" fill="${BLUE}" font-size="21"`)}
    ${t(46, 67, "2", `class="hand" fill="${BLUE}" font-size="19"`)}${t(68, 67, "MILLION", `class="hand" fill="${BLUE}" font-size="21"`)}
    ${t(46, 91, "3", `class="hand" fill="${BLUE}" font-size="19"`)}${t(68, 91, "RELIEF", `class="hand" fill="${BLUE}" font-size="21"`)}
    ${t(68, 114, "…", `fill="${DIM}" font-size="15" ${M}`)}`, title(2, "Read", "Haller reads the words")],
  () => [`
    ${[["BIP39 checksum", 26], ["Fingerprint", 52], ["Word Check Code", 78]].map(([s, y]) =>
      `<circle cx="32" cy="${y - 5}" r="9" fill="none" stroke="${OK}" stroke-width="1.6"/><path d="M27.5 ${y - 5}l3 3 5.5-6" stroke="${OK}" stroke-width="1.8" fill="none" stroke-linecap="round"/>` +
      t(50, y, s, `fill="${INK}" font-size="15"`)).join("")}
    <rect x="8" y="96" width="84" height="32" rx="7" fill="#fff" stroke="${OK}" stroke-width="1.6"/>
    ${t(50, 117, "Verified", `fill="${OK}" font-size="13" font-weight="700" text-anchor="middle"`)}
    <rect x="98" y="96" width="114" height="32" rx="7" fill="#fff" stroke="${WARN}" stroke-width="1.6"/>
    ${t(155, 117, "Not verified", `fill="${WARN}" font-size="13" font-weight="700" text-anchor="middle"`)}`, title(3, "Check", "Haller checks the words")],
  () => [`
    ${[["1", "SETTLE", 30], ["2", "MILLION", 62], ["3", "RELIEF", 94]].map(([n, w, y]) =>
      `<rect x="30" y="${y - 21}" width="160" height="28" rx="6" fill="#fff" stroke="${LINE}" stroke-width="1.2"/>` +
      t(42, y - 2, n, `fill="${DIM}" font-size="13" ${M}`) + t(62, y - 2, w, `fill="${INK}" font-size="15" font-weight="600" ${M}`) +
      `<circle cx="172" cy="${y - 7}" r="8" fill="${OK}"/><path d="M168 ${y - 7}l3 3 5-5.5" stroke="#fff" stroke-width="1.8" fill="none" stroke-linecap="round"/>`).join("")}
    ${t(110, 122, "…", `fill="${DIM}" font-size="15" text-anchor="middle" ${M}`)}`, title(4, "Review", "read the words back")],
  () => [`
    <rect x="40" y="8" width="140" height="120" rx="12" fill="${INK}"/>
    <rect x="52" y="20" width="116" height="96" rx="4" fill="#fff"/>
    <circle cx="110" cy="46" r="13" fill="${OK}"/><path d="M103.5 46l4.5 4.5 8-8.5" stroke="#fff" stroke-width="2.2" fill="none" stroke-linecap="round"/>
    ${t(110, 80, "Seed loaded", `fill="${INK}" font-size="14" font-weight="700" text-anchor="middle"`)}
    ${t(110, 101, "d01dc974", `fill="${DIM}" font-size="13" text-anchor="middle" ${M}`)}`, title(5, "Loaded", "your seed is ready to use")],
];

function title(n, name, sub) {
  return `<circle cx="26" cy="26" r="14" fill="${ACC}"/>` +
    t(26, 31, String(n), `style="fill:#fff" font-size="15" font-weight="700" text-anchor="middle"`) +
    t(50, 32, name, `fill="${INK}" font-size="19" font-weight="700"`) +
    t(14, 60, sub, `style="fill:${DIM}" font-size="13"`) +
    `<path d="M14 72H206" stroke="${LINE}" stroke-width="1.2"/>`;
}

function arrow(x1, y1, x2, y2) {
  const d = x2 < x1 ? -1 : 1;
  const h = x1 === x2 ? `M${x2 - 5} ${y2 - 7}L${x2} ${y2}L${x2 + 5} ${y2 - 7}` : `M${x2 - 7 * d} ${y2 - 5}L${x2} ${y2}L${x2 - 7 * d} ${y2 + 5}`;
  return `<path d="M${x1} ${y1}L${x2} ${y2}${h}" stroke="${INK}" stroke-width="1.5" fill="none" stroke-linejoin="round"/>`;
}

function pipeline() {
  // header (number, title, short description) on top; illustration below, scaled into the lower part of the box
  const box = (i, x, y) => {
    const [art, head] = STEPS[i]();
    return `<g transform="translate(${x} ${y})"><rect x="0.75" y="0.75" width="218.5" height="210.5" rx="10" fill="#fff" stroke="${LINE}" stroke-width="1.5"/>` +
      head + `<g transform="translate(11 78) scale(0.9)">${art}</g></g>`;
  };
  const label = "Scan, read, check (Verified or Not verified), review the words, seed loaded";
  const wide = `<svg class="diagram d-wide" viewBox="0 0 1192 214" role="img" aria-label="${label}">` +
    [0, 1, 2, 3, 4].map((i) => box(i, i * 243, 0)).join("") + [0, 1, 2, 3].map((i) => arrow(i * 243 + 222, 140, i * 243 + 240, 140)).join("") + `</svg>`;
  // phones: rows of two steps, read 1 → 2, down to 3, back left to 4, down to 5
  const tall = `<svg class="diagram d-tall" viewBox="0 0 470 698" role="img" aria-label="${label}">` +
    box(0, 0, 0) + box(1, 250, 0) + box(2, 250, 242) + box(3, 0, 242) + box(4, 0, 484) +
    arrow(222, 140, 247, 140) + arrow(360, 215, 360, 239) + arrow(248, 382, 223, 382) + arrow(110, 457, 110, 481) + `</svg>`;
  return wide + tall;
}

// A backup with its fingerprint and Word Check Code (one possible layout; their place is free).
function backup() {
  const words = ["SETTLE", "MILLION", "RELIEF", "VOCAL", "CHICKEN", "CARPET", "BALCONY", "PROJECT", "ENACT", "CAKE", "JAGUAR", "MIRROR"];
  const col = (k, x) => words.slice(k * 6, k * 6 + 6).map((w, i) =>
    t(x, 40 + i * 30, `${k * 6 + i + 1}`, `fill="${DIM}" font-size="13" ${M} text-anchor="end"`) +
    t(x + 10, 40 + i * 30, w, `fill="${BLUE}" font-size="17" font-weight="600" ${M}`) +
    `<path d="M${x - 22} ${46 + i * 30}h150" stroke="${LINE}"/>`).join("");
  return `<svg class="diagram" viewBox="0 0 400 330" role="img" aria-label="A paper backup: twelve words, a Word Check Code and a fingerprint" style="max-width:420px">` +
    `<rect x="1" y="1" width="398" height="328" rx="8" fill="#fbfaf6" stroke="${LINE}" stroke-width="1.5"/>` +
    col(0, 46) + col(1, 228) +
    t(214, 236, "ZJT SHT", `fill="${BLUE}" font-size="19" font-weight="700" ${M}`) +
    t(214, 256, "Word Check Code (6 letters)", `fill="${ACC}" font-size="12"`) +
    t(46, 296, "d01dc974", `fill="${BLUE}" font-size="19" font-weight="700" ${M}`) +
    t(46, 316, "fingerprint (8 characters)", `fill="${ACC}" font-size="12"`) +
    `</svg>`;
}

const DIAGRAMS = { pipeline, backup };
for (const el of document.querySelectorAll("[data-diagram]")) {
  const f = DIAGRAMS[el.dataset.diagram];
  if (f) el.innerHTML = f();
}
