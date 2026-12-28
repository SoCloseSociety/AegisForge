/* AegisForge -- "Your machine": the living drawing of the home screen.
 *
 * One screen, one intention: the machine is drawn, each part shows its own state, and
 * clicking a part explains it in one sentence with the one useful action. Numbers and
 * history stay behind "Show more". Built once, then only updated, so nothing flickers.
 * Loaded after app.js: uses h / svg / ico / show / num / tone / go / ring / sparkline.
 */
"use strict";

const mc = { zone: null, picked: false, vitals: {}, health: null, worst: "ok", findings: [], parts: {} };
const MZ_SAY = {
  cpu: { "": "Working comfortably.", amber: "Busy, nothing unusual.", ember: "Working flat out.", bad: "Working flat out." },
  ram: { "": "Plenty of room.", amber: "Filling up.", ember: "Almost full: close what you no longer use.", bad: "Full: the machine will slow down." },
  swap: { "": "Memory is not overflowing.", amber: "Some memory had to be set aside.", ember: "A lot of memory had to be set aside. Restarting heavy apps brings it back.", bad: "A lot of memory had to be set aside. Restarting heavy apps brings it back." },
  disk: { "": "Plenty of free space.", amber: "Getting tight.", ember: "Almost full: free some space.", bad: "Almost full: free some space." },
  shield: { "": "Your machine is healthy.", amber: "A few points deserve a look.", ember: "Several points need fixing.", bad: "Several points need fixing.", wait: "Checking your machine..." },
};
const MZ_NAME = { cpu: "Processor", ram: "Memory", swap: "Overflow memory", disk: "Disk", shield: "Health" };
const MZ_DO = {
  cpu: ["See what is using it", () => { $("ps-sort").value = "cpu"; go("processes"); }],
  ram: ["See what is using it", () => { $("ps-sort").value = "ram"; go("processes"); }],
  swap: ["See what is using it", () => { $("ps-sort").value = "ram"; go("processes"); }],
  disk: ["Free some space", () => go("clean")],
  shield: ["Check security", () => go("security")],
};
const MZ_VITAL = { cpu: "cpu", ram: "ram", swap: "swap_gb", disk: "disk_free_gb" };
const MZ_SEV = { "": "ok", amber: "medium", ember: "high", bad: "critical" };

function mzTone(z) {
  if (z === "shield") { const s = mc.health && mc.health.score; return s == null ? "" : s >= 80 ? "" : s >= 50 ? "amber" : "bad"; }
  return tone(MZ_VITAL[z], mc.vitals[MZ_VITAL[z]]);
}
function mzValue(z) {
  if (z === "shield") return mc.health && mc.health.score != null ? [String(mc.health.score), "/100"] : ["--", ""];
  const id = MZ_VITAL[z], [, unit, , dec] = VITALS[id];
  return [num(mc.vitals[id], z === "cpu" || z === "ram" ? 0 : dec), unit];
}
function mzSay(z) {
  if (z === "swap" && mc.vitals.swap_gb > VITALS.swap_gb[2] / 4 && calmSwap()) return "A lot of memory is set aside, but nothing is waiting for it.";
  return z === "shield" && !mc.health ? MZ_SAY.shield.wait : MZ_SAY[z][mzTone(z)];
}
/** 0..100, how full the part is drawn. */
function mzLevel(z) {
  const v = mc.vitals;
  if (z === "cpu") return pct(v.cpu, 100);
  if (z === "ram") return pct(v.ram, 100);
  if (z === "swap") return pct(v.swap_gb, VITALS.swap_gb[2]);
  if (z === "disk") return v.disk_pct != null ? pct(v.disk_pct, 100) : ({ "": 45, amber: 85, ember: 92, bad: 97 })[mzTone("disk")];
  return mc.health ? mc.health.score : 0;
}

function mzZone(z, box, label, ...kids) {
  const [x, y, w, hh] = box;
  const val = svg("text", { class: "mz-val", x: x + 16, y: y + hh - 14 });
  const g = svg("g", { class: "mz", tabindex: "0", role: "button", "data-zone": z, "aria-label": MZ_NAME[z], "aria-pressed": "false" });
  const lb = svg("text", { class: "mz-label", x: x + 16, y: y + 26 }); lb.textContent = label;
  g.appendChild(svg("rect", { class: "mz-hit", x, y, width: w, height: hh, rx: 18 }));
  for (const k of [lb, ...kids, val]) g.appendChild(k);
  g.addEventListener("click", () => mzPick(z));
  g.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); mzPick(z); } });
  mc.parts[z] = { g, val };
  return g;
}
function buildMachine() {
  const s = svg("svg", { class: "machine-svg", viewBox: "0 0 640 420", role: "group", "aria-label": "Your machine" });
  s.appendChild(svg("rect", { class: "m-case", x: 6, y: 6, width: 628, height: 408, rx: 28 }));
  // processor: a fan that turns with the load, a ring that fills with it
  const c = 2 * Math.PI * 70, fan = svg("g", { class: "m-fan" });
  for (let i = 0; i < 7; i++) fan.appendChild(svg("path", { d: "M130 150C126 128 134 106 152 98C160 116 152 138 130 150Z", transform: `rotate(${i * 360 / 7} 130 150)` }));
  const arc = svg("circle", { class: "m-arc", cx: 130, cy: 150, r: 70, "stroke-dasharray": c.toFixed(1), "stroke-dashoffset": c.toFixed(1), transform: "rotate(-90 130 150)" });
  s.appendChild(mzZone("cpu", [22, 22, 216, 250], "Processor", svg("circle", { class: "m-track", cx: 130, cy: 150, r: 70 }), arc, fan, svg("circle", { class: "m-hub", cx: 130, cy: 150, r: 13 })));
  // memory: four sticks that fill up
  const fills = [], sticks = [];
  for (let i = 0; i < 4; i++) {
    const x = 272 + i * 40, id = "m-clip-" + i, clip = svg("clipPath", { id });
    clip.appendChild(svg("rect", { x, y: 62, width: 26, height: 158, rx: 6 }));
    const f = svg("rect", { class: "m-fill", x, y: 62, width: 26, height: 158, "clip-path": `url(#${id})` });
    fills.push(f); sticks.push(clip, svg("rect", { class: "m-slot", x, y: 62, width: 26, height: 158, rx: 6 }), f);
  }
  s.appendChild(mzZone("ram", [252, 22, 184, 250], "Memory", ...sticks));
  // health: the AegisForge shield, its coal glows with the score
  s.appendChild(mzZone("shield", [450, 22, 168, 250], "Health",
    svg("path", { class: "m-shield", d: "M534 62L588 82V138C588 178 564 204 534 220C504 204 480 178 480 138V82Z" }),
    svg("path", { class: "m-coal", d: "M534 108L560 123V153L534 168L508 153V123Z" })));
  // disk and overflow memory: two drives that fill from the left
  const drive = (z, x, w, label) => {
    const f = svg("rect", { class: "m-fill", x: x + 16, y: 326, width: 0, height: 22, rx: 7 });
    mc.parts[z + "Fill"] = [f, w - 32];
    return mzZone(z, [x, 286, w, 112], label, svg("rect", { class: "m-slot", x: x + 16, y: 326, width: w - 32, height: 22, rx: 7 }), f);
  };
  s.appendChild(drive("disk", 22, 340, "Disk free"));
  s.appendChild(drive("swap", 376, 242, "Overflow memory"));
  Object.assign(mc.parts, { fan, arc, arcLen: c, fills });
  show($("machine"), s);
}
function mzPick(z) { mc.picked = true; mc.zone = z; paintMachine(); }
/** The part that most needs attention; the processor when all is well. */
function mzWorst() {
  const rank = { "": 0, amber: 1, ember: 2, bad: 3 };
  return ["disk", "swap", "ram", "shield", "cpu"].reduce((a, z) => rank[mzTone(z)] > rank[mzTone(a)] ? z : a, "cpu");
}
/** One severity for the whole page: a red part can never sit under "all clear". */
function overallSeverity() {
  const parts = ["cpu", "ram", "swap", "disk"].map((z) => MZ_SEV[mzTone(z)]);
  return [mc.worst || "ok", ...parts].reduce((a, s) => (SEV_RANK[s] ?? 0) > (SEV_RANK[a] ?? 0) ? s : a, "ok");
}
function paintMachine() {
  if (!mc.parts.cpu) buildMachine();
  if (!mc.picked) mc.zone = mzWorst();
  const p = mc.parts, load = mzLevel("cpu");
  for (const z of Object.keys(MZ_NAME)) {
    const t = mzTone(z), [v, unit] = mzValue(z), { g, val } = p[z];
    g.setAttribute("class", "mz" + (t ? " tone-" + t : "") + (mc.zone === z ? " is-picked" : ""));
    g.setAttribute("aria-pressed", mc.zone === z ? "true" : "false");
    val.textContent = `${v}${unit && unit !== "/100" && unit !== "%" ? " " : ""}${unit}`;
  }
  p.arc.setAttribute("stroke-dashoffset", (p.arcLen * (1 - load / 100)).toFixed(1));
  p.fan.style.animationDuration = (6 - 5.2 * load / 100).toFixed(1) + "s";
  const ram = 158 * mzLevel("ram") / 100;
  p.fills.forEach((f) => { f.setAttribute("y", (220 - ram).toFixed(1)); f.setAttribute("height", ram.toFixed(1)); });
  for (const z of ["disk", "swap"]) { const [f, w] = p[z + "Fill"]; f.setAttribute("width", (w * mzLevel(z) / 100).toFixed(1)); }
  paintInspector(); paintVerdict();
}
function paintInspector() {
  const z = mc.zone, t = mzTone(z), [v, unit] = mzValue(z), id = MZ_VITAL[z], [label, act] = MZ_DO[z];
  const checks = z === "shield" && mc.health ? mc.health.checks.filter((c) => c.status !== "pass").slice(0, 4) : [];
  show($("inspector"),
    h("div", { class: "in-name" }, MZ_NAME[z]),
    h("div", { class: "in-value " + (t ? "tone-" + t : "") }, v, unit ? h("small", null, unit) : null),
    z === "disk" ? h("div", { class: "muted" }, mc.vitals.disk_vol ? h("span", { class: "raw" }, mc.vitals.disk_vol) : "free") : null,
    h("p", { class: "in-say" }, mzSay(z)),
    id ? sparkline(history.map((r) => r[id]), t) : null,
    checks.length ? h("ul", { class: "in-list" }, checks.map((c) => h("li", null, h("b", null, c.name), " ", h("span", { class: "muted" }, c.detail)))) : null,
    h("div", { class: "in-actions" }, h("button", { class: "btn btn-primary", type: "button", onclick: act }, label)));
}
function paintVerdict() {
  const sev = overallSeverity(), w = mzWorst(), bad = mzTone(w);
  const top = mc.findings[0];
  if (bad && sev !== "ok") show($("verdict"), h("span", null, MZ_NAME[w]), ": ", h("span", null, mzSay(w)));
  else $("verdict").textContent = sev === "ok" ? "Everything is fine." : top ? "Something is changing: see the details below." : "Worth a look.";
  $("verdict").className = "verdict sev-" + sev;
}
