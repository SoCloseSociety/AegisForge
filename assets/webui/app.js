/* AegisForge.app -- the page.
 *
 * READS:   fetch("/api/...") against the loopback server (GET only).
 * ACTIONS: window.pywebview.api.<method>(...) -- pywebview's js_api bridge,
 *          which exists only inside the native window. Every mutating call
 *          is made from a funnel's confirm step, never on load or a timer.
 *
 * DOM safety: nothing engine-provided ever reaches an HTML-string sink. Every
 * node is built with h() (text via textContent), so a hostile process name or
 * alert line is inert. The test suite asserts no such sink exists in this file.
 *
 * WKWebView (macOS 26) returns js_api results as JSON *strings*: api() parses.
 *
 * Design system: see app.css (tokens, components). This file only builds
 * nodes with the classes the stylesheet defines; icons are inline SVG paths
 * (currentColor), so there is no image, font or script from the network.
 */
"use strict";

// ── tiny DOM helper ─────────────────────────────────────────────────────
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  if (attrs) for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style" && typeof v === "object") Object.assign(el.style, v);
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "dataset") Object.assign(el.dataset, v);
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, String(v));
  }
  for (const kid of kids.flat()) {
    if (kid == null || kid === false) continue;
    el.appendChild(typeof kid === "string" || typeof kid === "number" ? document.createTextNode(String(kid)) : kid);
  }
  return el;
}
const $ = (id) => document.getElementById(id);
function clear(el) { el.replaceChildren(); return el; }
function show(el, ...kids) { clear(el); for (const k of kids.flat()) if (k != null) el.appendChild(typeof k === "string" ? document.createTextNode(k) : k); return el; }
const NS = "http://www.w3.org/2000/svg";
function svg(tag, attrs) { const e = document.createElementNS(NS, tag); for (const [k, v] of Object.entries(attrs || {})) e.setAttribute(k, String(v)); return e; }

// ── icons (inline SVG paths, 16-unit grid; "mark" is the brand mono mark) ─
const ICONS = {
  pulse: "M2 8h3l2-5 3 10 2-5h4",
  cpu: "M5 5h6v6H5z M2 6h3M2 10h3M11 6h3M11 10h3M6 2v3M10 2v3M6 11v3M10 11v3",
  broom: "M11 2 7 6 M7 6l3 3 M4 9l3-3 3 3-3 5H4z",
  shield: "M8 2 13 4v4c0 3-2.5 5-5 6-2.5-1-5-3-5-6V4z",
  box: "M2 5l6-3 6 3v6l-6 3-6-3z M2 5l6 3 6-3 M8 8v6",
  disk: "M8 2a6 6 0 1 0 0 12A6 6 0 0 0 8 2z M8 6.5a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3z",
  ember: "M8 2c1 2 4 3.5 4 7a4 4 0 0 1-8 0c0-2 1-3 1.5-3.5C6 7 7 7.5 7 8.5 7.5 7 8 5 8 2z",
  check: "M3 8.5l3 3 7-7",
  x: "M4 4l8 8M12 4l-8 8",
  eye: "M2 8s2-4 6-4 6 4 6 4-2 4-6 4-6-4-6-4z M8 8m-1.5 0a1.5 1.5 0 1 0 3 0 1.5 1.5 0 1 0-3 0",
  clock: "M8 2a6 6 0 1 0 0 12A6 6 0 0 0 8 2z M8 5v3l2 1.5",
  search: "M7 3a4 4 0 1 0 0 8 4 4 0 0 0 0-8z M10 10l3.5 3.5",
  refresh: "M13 8a5 5 0 1 1-1.5-3.5 M13 2.5v3h-3",
  zap: "M9 2 4 9h4l-1 5 5-7H8z",
  lock: "M4 7h8v6H4z M5.5 7V5a2.5 2.5 0 0 1 5 0v2",
  trash: "M3 4h10 M6 4V2.5h4V4 M5 4l.6 9h4.8L11 4 M7 7v4M9 7v4",
  folder: "M2 4h4l1.5 1.5H14V13H2z",
  alert: "M8 2.5 14 13H2z M8 6.5v3 M8 11.2v.3",
  info: "M8 2a6 6 0 1 0 0 12A6 6 0 0 0 8 2z M8 7.5v4 M8 5v.3",
  pause: "M5 3v10 M11 3v10",
  play: "M5 3l8 5-8 5z",
  external: "M9 3h4v4 M13 3 7 9 M11 9v4H3V5h4",
  up: "M8 12V4 M4.5 7.5 8 4l3.5 3.5",
  down: "M8 4v8 M4.5 8.5 8 12l3.5-3.5",
  flat: "M3 8h10",
  inbox: "M2 9l2-6h8l2 6v4H2z M2 9h3.5l1 2h3l1-2H14",
  radar: "M8 2a6 6 0 1 0 6 6 M8 5a3 3 0 1 0 3 3 M8 8l4.5-4.5 M8 7.2a.8.8 0 1 0 0 1.6.8.8 0 0 0 0-1.6z",
  globe: "M8 2a6 6 0 1 0 0 12A6 6 0 0 0 8 2z M2 8h12 M8 2c2 1.8 2 10.2 0 12 M8 2c-2 1.8-2 10.2 0 12",
  mark: { box: 48, d: "M24 6 38 11V24C38 32 32 38 24 42 16 38 10 32 10 24V11Z M24 15.5 30.5 19.25V26.75L24 30.5 17.5 26.75V19.25Z M18 34.5H30" },
};
function icon(name) {
  const def = ICONS[name] || "", d = typeof def === "string" ? def : def.d, box = typeof def === "string" ? 16 : def.box;
  const s = svg("svg", { viewBox: `0 0 ${box} ${box}`, "aria-hidden": "true", focusable: "false" });
  s.appendChild(svg("path", { d }));
  return s;
}
function ico(name, cls) { return h("span", { class: "ico" + (cls ? " " + cls : "") }, icon(name)); }
document.querySelectorAll("[data-ico]").forEach((el) => el.appendChild(icon(el.dataset.ico)));

// ── formatting ──────────────────────────────────────────────────────────
function fmtBytes(n) { n = Number(n) || 0; const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; } return `${n.toFixed(i ? 1 : 0)} ${u[i]}`; }
function fmtAge(s) { if (s == null) return "?"; if (s < 60) return `${s}s`; if (s < 3600) return `${Math.floor(s / 60)}m`; if (s < 86400) return `${Math.floor(s / 3600)}h`; return `${Math.floor(s / 86400)}d`; }
function num(v, d = 1) { return v == null || Number.isNaN(Number(v)) ? "--" : Number(v).toFixed(d); }
const SEV_RANK = { critical: 4, high: 3, medium: 2, low: 1, info: 0, ok: -1 };

// ── shared states: skeleton / empty / error ─────────────────────────────
function skeleton(n = 3, cls) { return h("div", { class: "skel" + (cls ? " " + cls : ""), "aria-busy": "true", "aria-label": "loading" }, Array.from({ length: n }, () => h("i"))); }
function emptyState(name, title, hint) { return h("div", { class: "empty" }, ico(name), h("b", null, title), hint ? h("p", null, hint) : null); }
function errBox(msg, retry) { return h("div", { class: "errbox", role: "alert" }, ico("alert"), h("div", { class: "msg" }, msg), retry ? h("button", { class: "btn btn-xs btn-ghost", type: "button", onclick: retry }, "Retry") : null); }
function working(text) { return h("div", { class: "working" }, h("span", { class: "spinner", "aria-hidden": "true" }), text); }

// ── theme (follows the system; the sidebar toggle overrides) ────────────
function applyTheme(mode) {
  if (mode === "dark" || mode === "light") document.documentElement.dataset.theme = mode; else delete document.documentElement.dataset.theme;
  document.querySelectorAll("#theme-seg button").forEach((b) => b.classList.toggle("is-active", b.dataset.theme === (mode || "system")));
  try { if (mode === "dark" || mode === "light") localStorage.setItem("af.theme", mode); else localStorage.removeItem("af.theme"); } catch (e) { /* private mode */ }
}
$("theme-seg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) applyTheme(b.dataset.theme); });
try { applyTheme(localStorage.getItem("af.theme") || "system"); } catch (e) { applyTheme("system"); }

// ── the bridge (js_api) ─────────────────────────────────────────────────
const bridge = { ready: false, checked: false };
function setBridge(on, why) {
  bridge.ready = on; bridge.checked = true;
  const b = $("bridge"); b.className = "bridge " + (on ? "is-on" : "is-off");
  show(b, h("i"), h("span", null, on ? "Actions available" : why || "Read-only"));
  document.body.classList.toggle("is-readonly", !on);
  document.querySelectorAll("[data-needs-bridge]").forEach((el) => { el.disabled = !on; el.title = on ? "" : "Actions need the native AegisForge window (this tab is read-only)."; });
}
// A host window without js_api (Sentinel OS) may enable local_actions.py: the page then
// carries a per-launch token, and an action is a same-origin POST that echoes it.
const ACT = document.querySelector('meta[name="aegis-actions"]');
async function post(name, args) {
  const r = await fetch("/api/act/" + name, { method: "POST", cache: "no-store", headers: { "content-type": "application/json", "X-Aegis-Actions": ACT.content }, body: JSON.stringify(args.map((a) => a === undefined ? null : a)) });
  const d = await r.json();
  if (!r.ok) throw new Error(d.detail || String(r.status));
  if (d && typeof d === "object" && !("ok" in d)) d.ok = true;
  return d;
}
async function api(name, ...args) {
  if (ACT && !(window.pywebview && window.pywebview.api)) return post(name, args);
  if (!window.pywebview || !window.pywebview.api) throw new Error("native bridge unavailable: this is a read-only tab. Open AegisForge.app for actions.");
  const fn = window.pywebview.api[name];
  if (typeof fn !== "function") throw new Error(`bridge has no method ${name}`);
  let r = await fn(...args);
  if (typeof r === "string") { try { r = JSON.parse(r); } catch (e) { /* a plain string result stays a string */ } }
  if (r && typeof r === "object" && !("ok" in r)) r.ok = true;
  return r;
}
async function probeBridge() {
  if (ACT || (window.pywebview && window.pywebview.api)) {
    try { const r = await api("ping"); if (r && r.ok) { setBridge(true); return; } } catch (e) { /* fall through */ }
  }
  setBridge(false);
}
window.addEventListener("pywebviewready", probeBridge);
setTimeout(() => { if (!bridge.checked) probeBridge(); }, ACT ? 0 : 1800);
async function get(path) {
  const r = await fetch(path, { cache: "no-store" });
  if (!r.ok) { let m = `${r.status}`; try { m = (await r.json()).error || m; } catch (e) { /* text */ } throw new Error(m); }
  return r.json();
}

// ── toasts + confirm modal ──────────────────────────────────────────────
const TOAST_ICON = { ok: "check", bad: "alert", warn: "alert", ember: "ember", info: "info" };
function toast(msg, kind = "ok", ms = 4200) {
  let t;
  const dismiss = () => { if (!t.isConnected) return; t.classList.add("is-leaving"); setTimeout(() => t.remove(), 200); };
  t = h("div", { class: `toast t-${kind}` }, ico(TOAST_ICON[kind] || "info"), h("div", { class: "tx" }, msg),
    h("button", { class: "close", type: "button", "aria-label": "Dismiss", onclick: dismiss }, ico("x")));
  $("toasts").appendChild(t);
  setTimeout(dismiss, ms);
}
/** confirm({title, body: [nodes], ok, ack}) -> Promise<{ok, acked}>. With `ack`
 *  the Confirm button stays disabled until the acknowledgement is ticked.
 *  Focus is trapped inside the dialog and restored to the opener on close;
 *  Escape and a click on the backdrop cancel (they never confirm). */
function confirmModal({ title, body, ok = "Confirm", ack = null, danger = true }) {
  return new Promise((resolve) => {
    const back = $("modal"), box = back.firstElementChild, okBtn = $("modal-ok"), cancel = $("modal-cancel"), ackRow = $("modal-ack"), ackBox = $("modal-ack-box");
    const opener = document.activeElement;
    show($("modal-title"), ico(danger ? "alert" : "info"), h("span", null, title));
    show($("modal-body"), ...(Array.isArray(body) ? body : [body]));
    okBtn.textContent = ok; okBtn.className = danger ? "btn btn-danger is-solid" : "btn btn-primary";
    ackBox.checked = false;
    if (ack) { show($("modal-ack-text"), ack); ackRow.hidden = false; okBtn.disabled = true; } else { ackRow.hidden = true; okBtn.disabled = false; }
    const onAck = () => { okBtn.disabled = !ackBox.checked; };
    const focusables = () => [...box.querySelectorAll("button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex='-1'])")].filter((el) => !el.closest("[hidden]"));
    const done = (v) => {
      back.hidden = true;
      okBtn.removeEventListener("click", onOk); cancel.removeEventListener("click", onNo); ackBox.removeEventListener("change", onAck);
      document.removeEventListener("keydown", onKey); back.removeEventListener("mousedown", onBack);
      if (opener && typeof opener.focus === "function") opener.focus();
      resolve({ ok: v, acked: !!ack && ackBox.checked });
    };
    const onOk = () => done(true), onNo = () => done(false);
    const onBack = (e) => { if (e.target === back) done(false); };
    const onKey = (e) => {
      if (e.key === "Escape") { e.preventDefault(); done(false); return; }
      if (e.key !== "Tab") return;
      const f = focusables(); if (!f.length) return;
      const first = f[0], last = f[f.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    okBtn.addEventListener("click", onOk); cancel.addEventListener("click", onNo); ackBox.addEventListener("change", onAck);
    document.addEventListener("keydown", onKey); back.addEventListener("mousedown", onBack);
    back.hidden = false; (ack ? ackBox : okBtn).focus();
  });
}
function kvRows(pairs) { return h("div", { class: "kv" }, pairs.filter((p) => p[1] != null && p[1] !== "").map(([k, v]) => h("div", null, h("span", null, k), h("span", null, String(v))))); }
function infoLine(text) { return h("div", { class: "info" }, ico("info"), h("span", null, text)); }

// ── navigation ──────────────────────────────────────────────────────────
const views = {};
const VIEW_ORDER = ["overview", "processes", "clean", "security", "docker", "disk", "sentinel", "web"];
let current = "overview";
document.body.dataset.view = current;
function go(name) {
  current = name; document.body.dataset.view = name;
  document.querySelectorAll(".nav-item").forEach((b) => { if (b.dataset.view === name) b.hidden = false; const on = b.dataset.view === name; b.classList.toggle("is-active", on); if (on) b.setAttribute("aria-current", "page"); else b.removeAttribute("aria-current"); });
  document.querySelectorAll(".view").forEach((v) => v.classList.toggle("is-active", v.dataset.view === name));
  document.querySelector(".content").scrollTop = 0;   // never scrollIntoView: it drags the whole grid
  if (views[name] && views[name].enter) views[name].enter();
  try { localStorage.setItem("af.view", name); } catch (e) { /* private mode */ }
}
$("nav").addEventListener("click", (e) => { const b = e.target.closest(".nav-item"); if (b) go(b.dataset.view); });
$("nav").addEventListener("keydown", (e) => {
  const items = [...document.querySelectorAll(".nav-item")], i = items.indexOf(document.activeElement);
  if (i < 0) return;
  const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
  let j = null;
  if (step) j = (i + step + items.length) % items.length; else if (e.key === "Home") j = 0; else if (e.key === "End") j = items.length - 1;
  if (j == null) return;
  e.preventDefault(); items[j].focus(); go(items[j].dataset.view);
});
// 1..8 jump to a section (not while typing, not while a dialog is open)
document.addEventListener("keydown", (e) => {
  if (e.metaKey || e.ctrlKey || e.altKey || !$("modal").hidden) return;
  const t = e.target, typing = t && (t.tagName === "INPUT" || t.tagName === "SELECT" || t.tagName === "TEXTAREA" || t.isContentEditable);
  if (typing) return;
  const n = parseInt(e.key, 10);
  if (n >= 1 && n <= VIEW_ORDER.length) go(VIEW_ORDER[n - 1]);
});

// ── vitals + sparklines (top bar + overview) ────────────────────────────
const CORES = navigator.hardwareConcurrency || 8;
const VITALS = { cpu: ["CPU", "%", 100, 1], ram: ["RAM", "%", 100, 1], swap_gb: ["Swap", "GB", 32, 1], load1: ["Load", "", 2 * CORES, 1], disk_free_gb: ["Disk free", "GB", 512, 0] };
// Linux tells how long programs really waited for memory (psi): a big overflow nobody waits for is not a problem
function calmSwap() { const p = mc.vitals.psi; return !!p && (p.mem_full || 0) < 5 && (p.mem_some || 0) < 20; }
// ... and which volumes are low (vol_low: 1 low, 2 critical), whatever their size
function volLevel() { const l = mc.vitals.vol_low; return Array.isArray(l) ? l.reduce((a, x) => Math.max(a, x[2] || 0), 0) : null; }
// the engine sends the lines that fit this machine: 8 GB aside is a lot on a laptop, little on a workstation
function limit(k, d) { return Number(mc.limits[k]) || d; }
function tone(id, v) {
  v = Number(v) || 0;
  if (id === "swap_gb" && calmSwap()) return "";
  if (id === "swap_gb") { const l = limit("swap_used_gb", 8); return v > 2 * l ? "bad" : v > l ? "ember" : v > l / 2 ? "amber" : ""; }
  if (id === "ram") { const l = limit("ram_pct", 92); return v > l ? "bad" : v > l - 7 ? "ember" : v > l - 20 ? "amber" : ""; }
  if (id === "cpu") return v > 90 ? "ember" : v > 70 ? "amber" : "";
  if (id === "load1") return v > 2 * CORES ? "ember" : v > CORES ? "amber" : "";
  if (id === "disk_free_gb" && volLevel() != null) return ["", "amber", "bad"][volLevel()] || "";
  if (id === "disk_free_gb") { const l = limit("disk_free_gb", 15); return v < l / 3 ? "bad" : v < l ? "amber" : ""; }
  return "";
}
function pct(v, max) { return Math.max(0, Math.min(100, (Number(v) || 0) / max * 100)); }
function sparkline(vals, tn) {
  const w = 120, hh = 32, s = svg("svg", { class: "spark " + (tn ? "tone-" + tn : ""), viewBox: `0 0 ${w} ${hh}`, preserveAspectRatio: "none", "aria-hidden": "true" });
  const v = vals.filter((x) => x != null && !Number.isNaN(Number(x))).map(Number);
  if (v.length < 2) return h("div", { class: "spark-empty", "aria-hidden": "true" });
  const lo = Math.min(...v), hi = Math.max(...v), span = hi - lo || 1;
  const pts = v.map((y, i) => [i / (v.length - 1) * w, hh - 3 - (y - lo) / span * (hh - 8)]);
  const fmt = (p) => p.map((n) => n.toFixed(1)).join(",");
  s.appendChild(svg("polygon", { class: "fill", points: [[0, hh], ...pts, [w, hh]].map(fmt).join(" ") }));
  s.appendChild(svg("polyline", { points: pts.map(fmt).join(" ") }));
  const last = pts[pts.length - 1];
  s.appendChild(svg("circle", { class: "end", cx: last[0].toFixed(1), cy: last[1].toFixed(1), r: 2.2 }));
  return s;
}
/** Direction of a vital over the last few samples: up / down / flat. */
function trendOf(id, series) {
  const v = series.filter((x) => x != null && !Number.isNaN(Number(x))).map(Number);
  if (v.length < 4) return null;
  const tail = v.slice(-6), a = tail[0], b = tail[tail.length - 1], eps = Math.max(Math.abs(a) * 0.03, id === "cpu" || id === "ram" ? 1 : 0.05);
  return b - a > eps ? "up" : a - b > eps ? "down" : "flat";
}
let history = [];
function renderVitals(vitals) {
  const grid = clear($("vitals"));
  for (const [id, [label, unit, max, dec]] of Object.entries(VITALS)) {
    const val = vitals[id], tn = tone(id, val), series = history.map((r) => r[id]), dir = trendOf(id, series);
    const bar = h("div", { class: "bar " + (tn ? "tone-" + tn : ""), role: "progressbar", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": Math.round(pct(val, max)), "aria-label": label }, h("i", { style: { width: pct(val, max) + "%" } }));
    grid.appendChild(h("div", { class: "vital " + (tn ? "tone-" + tn : "") },
      h("div", { class: "k" }, h("span", null, label), dir ? ico(dir, "trend-" + dir) : null),
      h("div", { class: "v" }, num(val, dec), unit ? h("small", null, unit) : null), bar, sparkline(series, tn)));
  }
  const chips = clear($("chips"));
  for (const [id, [label, unit, , dec]] of Object.entries(VITALS)) {
    const tn = tone(id, vitals[id]);
    chips.appendChild(h("span", { class: "chip " + (tn ? "tone-" + tn : "tone-ok") }, h("i", { class: "dot" }), label, " ", h("b", null, num(vitals[id], dec) + (unit ? " " + unit : ""))));
  }
}
function findingNode(f) { return h("div", { class: "finding sev-" + f.severity }, h("span", { class: "lvl" }, f.severity), h("span", { class: "tx" }, f.text)); }
// An alert in plain words; the engine's own line stays one click away.
const ALERT_SAY = [
  [/^swap/, "swap", "Memory is overflowing", "Restart the heaviest apps to get it back."],
  [/^ram/, "cpu", "Memory is almost full", "Close what you no longer use."],
  [/^load/, "pulse", "The machine is overloaded", "See which process is using it."],
  [/^proc/, "cpu", "A process is running flat out", "See which one in Processes."],
  [/^swarm/, "alert", "A program keeps opening copies of itself", "Stop the one that starts them if you did not mean it."],
  [/^leaks|^auto_reap/, "trash", "Forgotten processes are still running", "Nothing was stopped without your say."],
  [/^inode/, "disk", "Too many small files", "Open Disk to find them."],
  [/^stall/, "alert", "The machine is short of memory", "Close the heaviest app."],
  [/^disk/, "disk", "The disk is almost full", "Free some space with Clean."],
  [/^net/, "globe", "The network is saturated", "A transfer is taking the whole line."],
  [/^gpu_lost/, "alert", "A graphics card stopped answering", "A restart usually brings it back."],
  [/^gpu_hot/, "alert", "A graphics card is getting hot", "Check the airflow around it."],
  [/^ollama/, "box", "An idle AI model is holding memory", "It can be unloaded, it reloads on demand."],
  [/^vm/, "box", "A virtual machine is holding memory", "Stop it if you are not using it."],
  [/^fleet/, "cpu", "Many AI sessions are open", "Close the ones you have finished with."],
  [/^guard_would/, "shield", "The guard would slow a process down", "Trial run: nothing was changed."],
  [/^guard/, "shield", "The guard acted on a runaway process", "It is reversible."],
  [/^security/, "shield", "The security check found something", "Open Security for the details."],
  [/^auto/, "zap", "Memory was freed automatically", "You turned this on in Sentinel."],
];
function alertNode(line) {
  const m = /^(\S+ \S+)\s+([\w:.-]+?): (.*)$/s.exec(String(line)), key = m ? m[2] : "", s = ALERT_SAY.find((r) => r[0].test(key));
  const at = m ? new Date(m[1].replace(" ", "T")).getTime() : NaN;
  return h("div", { class: "alert" }, h("span", { class: "alert-ico" }, ico(s && s[1] !== "swap" ? s[1] : "alert")),
    h("div", { class: "alert-body" }, h("b", null, s ? s[2] : "Alert"), s ? h("span", { class: "muted" }, s[3]) : null,
      h("details", { class: "more" }, h("summary", null, "Show more"), h("div", { class: "alert-raw" }, m ? m[3] : String(line)))),
    Number.isNaN(at) ? null : h("time", { class: "muted" }, fmtAge(Math.max(0, Math.round((Date.now() - at) / 1000))) + " ago"));
}
async function tick() {
  let d;
  try { d = await get("/api/status"); }
  catch (e) {
    const age = $("age"); age.lastElementChild.textContent = "engine unreachable"; age.classList.add("is-stale");
    if ($("findings").querySelector(".skel")) show($("findings"), errBox("status unavailable: " + e.message, tick));
    if ($("alerts").querySelector(".skel")) clear($("alerts"));
    return;
  }
  const age = $("age"); age.lastElementChild.textContent = d.age_label || ""; age.classList.toggle("is-stale", !!d.stale);
  document.body.classList.toggle("is-stale", !!d.stale);
  mc.vitals = d.vitals || {}; mc.limits = d.limits || {}; mc.worst = d.worst || "ok"; mc.findings = d.findings || [];
  const sev = overallSeverity(), worst = $("worst"); worst.className = "worst sev-" + sev;
  show(worst, h("i"), h("span", null, ({ ok: "All good", info: "All good", low: "All good", medium: "To watch", high: "Needs attention", critical: "Act now" })[sev] || "To watch"));
  renderVitals(mc.vitals); paintMachine();
  if (mc.findings.length && !tick.opened) { tick.opened = true; $("ov-more").open = true; }
  const F = clear($("findings"));
  if (d.error) F.appendChild(h("div", { class: "finding sev-medium" }, h("span", { class: "lvl" }, "engine"), h("span", { class: "tx" }, String(d.error))));
  if (!d.findings || !d.findings.length) F.appendChild(h("div", { class: "calm" }, ico("check"), "Nothing is drifting."));
  else for (const f of [...d.findings].sort((a, b) => (SEV_RANK[b.severity] || 0) - (SEV_RANK[a.severity] || 0))) F.appendChild(findingNode(f));
  const A = clear($("alerts"));
  if (!d.alerts || !d.alerts.length) A.appendChild(emptyState("inbox", "No recent alerts", "The sentinel writes here when a detector fires."));
  else for (const x of d.alerts) A.appendChild(alertNode(x));
}
async function pullHistory() { try { history = (await get("/api/history?n=60")).rows || []; $("forge-note").textContent = history.length ? `${history.length} samples` : ""; } catch (e) { /* keep old */ } }
function ring(score) {
  const r = 38, c = 2 * Math.PI * r, tn = score >= 80 ? "" : score >= 50 ? "amber" : "bad";
  const s = svg("svg", { viewBox: "0 0 92 92", "aria-hidden": "true" });
  s.appendChild(svg("circle", { class: "track", cx: 46, cy: 46, r }));
  s.appendChild(svg("circle", { class: "arc", cx: 46, cy: 46, r, "stroke-dasharray": c.toFixed(1), "stroke-dashoffset": (c * (1 - score / 100)).toFixed(1) }));
  return h("div", { class: "ring " + (tn ? "tone-" + tn : ""), role: "img", "aria-label": `score ${score} of 100` }, s, h("div", { class: "val" }, String(score), h("small", null, "/100")));
}
async function loadHealth(force) {
  const box = $("health");
  if (!force && box.dataset.at && Date.now() - Number(box.dataset.at) < 5 * 60e3) return;
  show(box, h("div", { class: "ring skel-ring", "aria-hidden": "true" }), skeleton(5, "grow"));
  try {
    const d = await get("/api/health"); box.dataset.at = String(Date.now());
    mc.health = d; paintMachine();
    const checks = [...(d.checks || [])].sort((a, b) => ({ fail: 0, warn: 1, pass: 2 }[a.status] ?? 3) - ({ fail: 0, warn: 1, pass: 2 }[b.status] ?? 3));
    show(box, ring(d.score), h("div", { class: "checks" }, checks.slice(0, 9).map((c) => h("div", { class: "check" }, h("span", { class: "st st-" + c.status }, c.status), h("span", { class: "nm" }, c.name), h("span", { class: "dt", title: c.detail }, c.detail))),
      checks.length > 9 ? h("div", { class: "muted", style: { fontSize: "11px" } }, `+${checks.length - 9} more (aegis health)`) : null));
  } catch (e) { show(box, errBox("health check failed: " + e.message, () => loadHealth(true))); }
}
// Everything at once: read-only, on demand (it takes a minute).
const CK_LEVEL = { fail: ["fail", "Important"], warn: ["warn", "To check"], info: ["", "Possible"] };
const CK_GO = { security: "security", clean: "clean", memory: "processes" };
function checkupItem(t) {
  const [tone, say] = CK_LEVEL[t.level] || CK_LEVEL.info;
  const cut = t.what.indexOf(": "), head = cut < 0 ? t.what : t.what.slice(0, cut), rest = cut < 0 ? "" : t.what.slice(cut + 2);
  return h("div", { class: "sec-item st-" + (t.level === "info" ? "unknown" : t.level) },
    h("div", { class: "row" }, h("span", { class: "badge" + (tone ? " badge-" + tone : "") }, say), h("span", { class: "nm" }, head), rest ? h("span", { class: "dt" }, rest) : null,
      CK_GO[t.part] ? h("button", { class: "btn btn-ghost btn-sm", type: "button", onclick: () => go(CK_GO[t.part]) }, "Open") : null),
    h("details", { class: "more" }, h("summary", null, "Show technical detail"), h("ul", { class: "raw" }, [t.how].concat(t.items || []).filter(Boolean).map((x) => h("li", null, x)))));
}
async function runCheckup() {
  const b = $("checkup-go"), box = $("checkup"); if (b.disabled) return; b.disabled = true;
  show(box, working("looking at the whole machine, about a minute..."), skeleton(4));
  try {
    const d = await get("/api/checkup?fresh=1"), parts = Object.values(d.parts || {});
    show(box, h("div", { class: "ck-parts" }, parts.map((p) => h("div", { class: "ck-part" + (p.error ? " is-bad" : "") }, h("span", null, p.name), h("b", null, p.summary)))),
      d.todo.length ? h("div", { class: "sec-list" }, d.todo.map(checkupItem)) : h("div", { class: "calm" }, ico("check"), d.failed.length ? "Nothing found in what could be read." : "Nothing to do."));
  } catch (e) { show(box, errBox("checkup failed: " + e.message, runCheckup)); }
  finally { b.disabled = false; }
}
$("checkup-go").addEventListener("click", runCheckup);
$("health-refresh").addEventListener("click", () => loadHealth(true));
views.overview = { enter() { tick(); loadHealth(false); } };

// ── Processes: list + kill / suspend / resume funnels ───────────────────
const ps = { rows: [], busy: false, timer: null };
function catBadge(c) { return h("span", { class: "badge " + ({ ide: "badge-sky", llm: "badge-ember", docker: "badge-sky", browser: "" }[c] || "") }, c); }
function skeletonRows(n, cols) { return Array.from({ length: n }, () => h("tr", { "aria-hidden": "true" }, Array.from({ length: cols }, () => h("td", null, h("span", { class: "skel-line" }))))); }
function renderProcs() {
  if (ps.total == null) return;   // nothing read yet: keep the placeholder, an empty table would be a lie
  const q = ($("ps-search").value || "").trim().toLowerCase();
  const rows = ps.rows.filter((p) => !q || p.name.toLowerCase().includes(q) || String(p.pid) === q || p.category.includes(q));
  const tb = clear($("ps-rows"));
  if (!rows.length) { tb.appendChild(h("tr", null, h("td", { colspan: 7, class: "cell-empty" }, emptyState("search", ps.rows.length ? "No match" : "No processes", ps.rows.length ? "Try a shorter name, a PID or a category." : null)))); return; }
  for (const p of rows.slice(0, 120)) {
    const stopped = p.status === "stopped";
    const acts = h("td", { class: "actions" });
    if (p.protected) acts.appendChild(h("span", { class: "badge badge-protected", title: "Never a target: protected by the engine." }, ico("lock"), "protected"));
    else {
      acts.appendChild(h("button", { class: "btn btn-xs btn-ghost", type: "button", disabled: !bridge.ready, onclick: () => signalFunnel(stopped ? "resume" : "suspend", p) }, stopped ? "Resume" : "Suspend"));
      acts.appendChild(h("button", { class: "btn btn-xs btn-danger", type: "button", disabled: !bridge.ready, onclick: () => signalFunnel("kill", p) }, "Kill"));
    }
    tb.appendChild(h("tr", { class: p.protected ? "is-protected" : "" },
      h("td", { class: "name", title: p.name }, p.name), h("td", { class: "num mono" }, String(p.pid)),
      h("td", { class: "num " + (p.cpu > 90 ? "hot" : p.cpu > 50 ? "warm" : "") }, num(p.cpu, 1)),
      h("td", { class: "num" }, p.ram_label), h("td", null, catBadge(p.category)),
      h("td", { class: stopped ? "warm" : "" }, p.status, p.age_s != null ? h("span", { class: "muted" }, ` · ${fmtAge(p.age_s)}`) : null), acts));
  }
  $("ps-note").textContent = `${rows.length} of ${ps.rows.length} shown`;
}
async function loadProcs() {
  if (ps.busy) return; ps.busy = true;
  if (!ps.rows.length) show($("ps-rows"), skeletonRows(8, 7));
  try { const d = await get("/api/processes?sort=" + encodeURIComponent($("ps-sort").value)); ps.rows = d.processes || []; ps.total = d.total; ps.sort = d.sort; renderProcs(); }
  catch (e) { show($("ps-rows"), h("tr", null, h("td", { colspan: 7, class: "cell-empty" }, errBox("could not list processes: " + e.message, loadProcs)))); }
  finally { ps.busy = false; }
}
$("ps-search").addEventListener("input", renderProcs);
$("ps-sort").addEventListener("change", loadProcs);
$("ps-refresh").addEventListener("click", loadProcs);
/** The signal funnel: guard check -> confirm (with acknowledgement when the
 *  sweep-style guard names it) -> bridge call -> toast + refresh. */
async function signalFunnel(verb, p) {
  let g;
  try { g = await api("process_guard", p.pid, p.created); } catch (e) { toast(e.message, "bad"); return; }
  if (!g.ok) { toast(g.detail || "refused", "bad"); loadProcs(); return; }
  const VERB = { kill: ["Kill", "Sends SIGTERM (graceful, never SIGKILL). The process may save state and exit; a stuck one may ignore it."], suspend: ["Suspend", "Sends SIGSTOP: the process freezes (and its windows stop responding) until you Resume it."], resume: ["Resume", "Sends SIGCONT: the process continues where it was frozen."] }[verb];
  const body = [kvRows([["process", g.name], ["pid", g.pid], ["user", g.user], ["command", g.cmd]]), infoLine(VERB[1])];
  if (g.in_service === true) body.push(h("div", { class: "warn" }, "This process (or a child) has an open or listening socket: something may be talking to it right now."));
  if (g.guard) body.push(h("div", { class: "warn" }, "AegisForge would never touch this one on its own: it looks like work in progress."));
  const { ok, acked } = await confirmModal({ title: `${VERB[0]} ${g.name}?`, body, ok: VERB[0], danger: verb !== "resume", ack: g.guard ? "I understand: I am doing this by hand, on a guarded process." : null });
  if (!ok) return;
  toast(`Asking ${g.name}...`, "warn", 1500);
  try {
    // (pid, create_time, override): the guard's own "ct" is echoed back so a
    // recycled PID is refused server-side; override only matters when guarded.
    const r = await api(`${verb}_process`, g.pid, g.ct != null ? g.ct : p.created, acked);
    toast(r.detail || (r.ok ? "done" : "refused"), r.ok ? (verb === "kill" ? "ember" : "ok") : "bad");
  } catch (e) { toast(e.message, "bad"); }
  setTimeout(loadProcs, 900);
}
$("ps-purge").addEventListener("click", async () => {
  const { ok } = await confirmModal({ title: "Free inactive memory?", ok: "Free it", danger: false, body: [h("p", null, "Nothing is closed. Apps may feel slower for a moment.")] });
  if (!ok) return;
  try { const r = await api("purge_ram"); toast(r.detail || "done", r.ok ? "ok" : "bad", 6000); } catch (e) { toast(e.message, "bad"); }
});
views.processes = { enter() { loadProcs(); clearInterval(ps.timer); ps.timer = setInterval(() => { if (current === "processes" && $("modal").hidden) loadProcs(); }, 15000); } };

// ── Clean: scan -> review -> confirm -> run -> done ─────────────────────
const clean = { state: "idle", scan: null, picked: new Set(), result: null, error: null };
function stepper(el, idx, doneAll) {
  [...el.children].forEach((li, i) => {
    const cur = i === idx && !doneAll, done = !!(i < idx || doneAll);   // booleans: toggle(name, undefined) would flip
    li.classList.toggle("is-current", cur); li.classList.toggle("is-done", done);
    if (cur) li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
  });
}
function roBanner(text) { return h("div", { class: "ro-banner" }, ico("eye"), h("span", null, text)); }
function renderClean() {
  const st = clear($("clean-stage")); st.className = "card stage";
  const s = clean.state;
  if (s === "idle" || s === "error") {
    stepper($("clean-stepper"), 0);
    st.appendChild(h("div", { class: "stage-hero" }, h("h3", null, "Scan for junk"), h("p", null, "Old logs, crash reports, temporary files and caches. Never your cookies, history or passwords. Looking changes nothing."),
      clean.error ? errBox(clean.error) : null,
      h("button", { class: "btn btn-primary", type: "button", disabled: !bridge.ready, onclick: cleanScan }, ico("search"), "Scan")));
    if (!bridge.ready) st.appendChild(roBanner("This read-only tab cannot clean. In a terminal: aegis clean"));
  } else if (s === "scanning") {
    stepper($("clean-stepper"), 0);
    st.appendChild(working("scanning system junk, browser, app and user caches..."));
    st.appendChild(skeleton(4));
  } else if (s === "review") {
    stepper($("clean-stepper"), 1);
    const cats = clean.scan.categories;
    const kept = clean.scan.kept || [];
    const keptBox = kept.length ? h("details", { class: "kept" }, h("summary", null, `Left alone: ${kept.length} more`), kept.map((k) => h("div", { class: "kept-row" }, h("span", null, k.name), h("b", null, k.size_label), h("small", null, k.how)))) : null;
    if (!cats.length) { st.appendChild(h("div", { class: "calm" }, ico("check"), "Nothing to clean -- the system is already clean.")); if (keptBox) st.appendChild(keptBox); st.appendChild(h("button", { class: "btn btn-ghost", type: "button", onclick: () => { clean.state = "idle"; renderClean(); } }, "Back")); return; }
    const picks = h("div", { class: "picks" }, cats.map((c) => h("label", { class: "pick" }, h("input", { type: "checkbox", checked: clean.picked.has(c.id), onchange: (e) => { if (e.target.checked) clean.picked.add(c.id); else clean.picked.delete(c.id); renderClean(); } }), h("span", { class: "pk-name" }, c.name, c.optional ? h("small", null, "Downloaded again when needed") : null), h("span", { class: "pk-count" }, `${c.count} item${c.count === 1 ? "" : "s"}`), h("span", { class: "pk-size" }, c.size_label))));
    const sel = cats.filter((c) => clean.picked.has(c.id)), selBytes = sel.reduce((a, c) => a + c.size, 0);
    st.appendChild(h("div", { class: "stage-hero" }, h("h3", null, "Review what goes to the Trash"), h("p", null, `Found ${clean.scan.total_label} across ${cats.length} categories. Untick anything you want to keep.`)));
    st.appendChild(picks);
    if (keptBox) st.appendChild(keptBox);
    if (clean.scan.notes && clean.scan.notes.length) st.appendChild(h("div", { class: "notes" }, clean.scan.notes.join("\n")));
    st.appendChild(h("div", { class: "summary" }, h("span", { class: "big" }, fmtBytes(selBytes), h("small", null, `selected in ${sel.length} categor${sel.length === 1 ? "y" : "ies"}`)), h("span", { class: "grow" }),
      h("button", { class: "btn btn-ghost btn-sm", type: "button", onclick: () => { clean.picked = new Set(cats.map((c) => c.id)); renderClean(); } }, "All"),
      h("button", { class: "btn btn-ghost btn-sm", type: "button", onclick: () => { clean.picked.clear(); renderClean(); } }, "None"),
      h("button", { class: "btn btn-danger is-solid", type: "button", disabled: !sel.length, onclick: cleanConfirm }, ico("trash"), `Clean ${fmtBytes(selBytes)}`)));
  } else if (s === "running") {
    stepper($("clean-stepper"), 2);
    st.appendChild(working("moving to the Trash..."));
  } else if (s === "done") {
    stepper($("clean-stepper"), 3, true);
    const r = clean.result;
    st.appendChild(h("div", { class: "stage-hero" }, h("h3", { class: "result-ok" }, "Cleaned"), h("div", { class: "big" }, `${r.freed_label}`, h("small", null, `${r.cleaned.length} categor${r.cleaned.length === 1 ? "y" : "ies"} -> Trash`)),
      h("p", null, r.cleaned.join(" · ")), h("p", null, "Empty the Trash to get the space back."), r.skipped ? h("div", { class: "warn-line" }, `${r.skipped} path(s) skipped (Trash refused them; nothing was force-deleted).`) : null,
      r.notes && r.notes.length ? h("div", { class: "notes" }, r.notes.join("\n")) : null,
      h("button", { class: "btn btn-ghost", type: "button", onclick: () => { clean.state = "idle"; clean.scan = null; renderClean(); } }, ico("refresh"), "Scan again")));
  }
}
async function cleanScan() {
  clean.state = "scanning"; clean.error = null; renderClean();
  try { const r = await api("clean_scan"); if (!r.ok) throw new Error(r.detail || "scan failed"); clean.scan = r; clean.picked = new Set(r.categories.filter((c) => !c.optional).map((c) => c.id)); clean.state = "review"; }
  catch (e) { clean.state = "error"; clean.error = e.message; }
  renderClean();
}
async function cleanConfirm() {
  const cats = clean.scan.categories.filter((c) => clean.picked.has(c.id)), bytes = cats.reduce((a, c) => a + c.size, 0);
  const { ok } = await confirmModal({ title: `Move ${fmtBytes(bytes)} to the Trash?`, ok: "Clean", body: [h("p", null, `${cats.length} categor${cats.length === 1 ? "y" : "ies"}: ${cats.map((c) => c.name).join(", ")}.`), infoLine("Trash-first: files go to the Trash (recoverable). Anything the Trash refuses is skipped -- never deleted permanently.")] });
  if (!ok) return;
  clean.state = "running"; renderClean();
  try { const r = await api("clean_execute", cats.map((c) => c.id)); if (!r.ok) throw new Error(r.detail || "clean refused"); clean.result = r; clean.state = "done"; toast(`${r.freed_label} moved to the Trash`, "ok"); }
  catch (e) { clean.state = "error"; clean.error = e.message; toast(e.message, "bad"); }
  renderClean();
}
views.clean = { enter() { renderClean(); } };

// ── Security: scan -> scored findings; quarantine funnel ────────────────
// One line per check, in plain words. Ports, paths, pids and commands sit behind a native
// <details>; the checks that pass are folded together: only what needs a look is on screen.
function secItems(f) {
  const items = (f.items || []).slice(0, 40).map(String);
  const cmd = /^(sudo|aegis|systemctl|brew|apt) /.test(f.fix_hint || "") ? f.fix_hint : "";
  if (!items.length && !cmd) return null;
  return h("details", { class: "more" }, h("summary", null, "Show technical detail"), h("ul", { class: "raw" }, (cmd ? [cmd] : []).concat(items).map((x) => h("li", null, x))));
}
const SEC_SAY = { fail2ban: "Turn on fail2ban: it blocks repeated password guesses" };
function secNode(f) {
  const act = f.status === "fail" || f.status === "warn", cmd = /^(sudo|aegis|systemctl|brew|apt) /.test(f.fix_hint || "");
  const hint = act ? SEC_SAY[f.name] || (cmd ? "" : f.fix_hint) : "";
  return h("div", { class: "sec-item st-" + f.status },
    h("div", { class: "row" }, h("span", { class: "badge badge-" + ({ pass: "ok", warn: "warn", fail: "fail" }[f.status] || "") }, f.status === "unknown" ? "n/a" : f.status), h("span", { class: "nm" }, f.name), h("span", { class: "dt" }, f.detail)),
    hint ? h("div", { class: "hint" }, hint) : null, secItems(f));
}
const sec = { busy: false };
async function secScan() {
  if (sec.busy) return; sec.busy = true; $("sec-scan").disabled = true;
  show($("sec-result"), h("div", { class: "card" }, working("firewall, encryption, updates, listening ports, remote tools, processes, startup items, SSH..."), skeleton(5)));
  try {
    const d = await get("/api/security");
    if (d.error) { show($("sec-result"), h("div", { class: "card" }, errBox(d.error))); $("sec-note").textContent = ""; return; }
    const order = { fail: 0, warn: 1, unknown: 2, pass: 3 };
    const items = [...(d.findings || [])].sort((a, b) => (order[a.status] ?? 4) - (order[b.status] ?? 4));
    const fails = items.filter((f) => f.status === "fail").length, warns = items.filter((f) => f.status === "warn").length;
    const unknown = items.filter((f) => f.status === "unknown").length;
    const look = items.filter((f) => f.status !== "pass"), fine = items.filter((f) => f.status === "pass");
    show($("sec-result"), h("div", { class: "card" },
      h("div", { class: "score-row" }, ring(d.score), h("div", null, h("div", { class: "score-say" }, fails ? "Several points need fixing." : warns ? "A few points deserve a look." : "Everything checked is fine."), h("div", { class: "muted" }, `${fails} fail · ${warns} warn · ${items.length - fails - warns - unknown} pass` + (unknown ? ` · ${unknown} need root (N/A)` : "")))),
      h("div", { class: "sec-list" }, look.map(secNode)),
      fine.length ? h("details", { class: "fold" }, h("summary", null, "What is already fine"), h("div", { class: "sec-list" }, fine.map(secNode))) : null));
    $("sec-note").textContent = `scanned ${new Date().toLocaleTimeString()}`;
  } catch (e) { show($("sec-result"), h("div", { class: "card" }, errBox("scan failed: " + e.message, secScan))); }
  finally { sec.busy = false; $("sec-scan").disabled = false; }
}
$("sec-scan").addEventListener("click", secScan);
$("q-pid").addEventListener("keydown", (e) => { if (e.key === "Enter" && !$("q-go").disabled) $("q-go").click(); });
$("q-go").addEventListener("click", async () => {
  const pid = parseInt($("q-pid").value, 10);
  if (!pid) { $("q-note").textContent = "enter a PID"; return; }
  let g; try { g = await api("process_guard", pid); } catch (e) { toast(e.message, "bad"); return; }
  if (!g.ok) { $("q-note").textContent = g.detail || "refused"; toast(g.detail || "refused", "bad"); return; }
  const body = [kvRows([["process", g.name], ["pid", g.pid], ["user", g.user], ["command", g.cmd]]), h("div", { class: "warn" }, "Kills the process (SIGTERM, then SIGKILL if it survives 1s) and adds its binary to the application firewall's block list (needs sudo; inbound only). The firewall step reports honestly if sudo needs a password.")];
  if (g.guard) body.push(h("div", { class: "warn" }, "AegisForge would never touch this one on its own: it looks like work in progress."));
  // Quarantine escalates (SIGTERM -> SIGKILL + firewall block), so it runs the
  // same funnel as kill: the acknowledgement is always required, and on a
  // guarded process it is what the bridge needs as `override`.
  const { ok, acked } = await confirmModal({ title: `Quarantine ${g.name} (PID ${g.pid})?`, ok: "Quarantine", body,
    ack: g.guard ? "I understand: I am doing this by hand, on a guarded process -- it will be killed and its binary blocked." : "I understand this kills the process and blocks its binary." });
  if (!ok) return;
  try { const r = await api("quarantine", g.pid, g.ct != null ? g.ct : null, !!g.guard && acked); $("q-note").textContent = r.detail || ""; toast(r.detail || (r.ok ? "quarantined" : "refused"), r.ok ? "ember" : "bad", 6000); if (r.lines) show($("q-note"), h("span", { class: "notes" }, r.lines.join("\n"))); } catch (e) { toast(e.message, "bad"); }
});
// Read-only, so the first visit runs it: an empty page with a button says nothing.
views.security = { enter() { if (!$("sec-result").childElementCount) secScan(); } };

// ── Docker: overview, tabs, guarded prune ───────────────────────────────
const dk = { data: null, tab: "containers", busy: false };
function dkTable(cols, rows, cell, emptyTitle) {
  if (!rows.length) return emptyState("box", emptyTitle || "Nothing here", null);
  return h("table", { class: "table" }, h("thead", null, h("tr", null, cols.map((c) => h("th", { class: c.num ? "num" : "" }, c.label)))), h("tbody", null, rows.map((r) => h("tr", null, cols.map((c) => h("td", { class: (c.num ? "num " : "") + (c.cls ? c.cls(r) : ""), title: String(cell(r, c.key) ?? "") }, cell(r, c.key)))))));
}
function renderDocker() {
  const d = dk.data, ov = clear($("dk-overview")), panel = clear($("dk-panel"));
  if (!d) return;
  if (!d.available) { ov.appendChild(h("div", { class: "stat", style: { gridColumn: "1 / -1" } }, h("div", { class: "k" }, "docker"), h("div", { class: "v muted" }, "not running / not installed"))); panel.appendChild(emptyState("box", "Docker is not available", "Start Docker Desktop (or the daemon) and refresh.")); $("dk-prune").disabled = true; return; }
  const o = d.overview || {}, dangling = o.dangling_images || 0;
  [["running", (o.running || []).length], ["stopped", (o.stopped || []).length], ["dangling images", dangling, dangling ? "warm" : ""], ["volumes", o.volumes || 0]].forEach(([k, v, cls]) => ov.appendChild(h("div", { class: "stat" }, h("div", { class: "k" }, k), h("div", { class: "v " + (cls || "") }, String(v)))));
  $("dk-prune").disabled = !bridge.ready || !dangling; show($("dk-prune"), ico("trash"), `Prune dangling images${dangling ? ` (${dangling})` : ""}`);
  document.querySelectorAll("#dk-tabs .tab").forEach((t) => { const on = t.dataset.tab === dk.tab; t.classList.toggle("is-active", on); t.setAttribute("aria-selected", on ? "true" : "false"); });
  const val = (r, k) => r[k] == null ? "" : String(r[k]);
  if (dk.tab === "containers") panel.appendChild(dkTable([{ key: "name", label: "Name" }, { key: "image", label: "Image" }, { key: "status", label: "Status", cls: (r) => r.state === "running" ? "result-ok" : r.state === "exited" ? "warm" : "" }, { key: "ports", label: "Ports" }, { key: "size", label: "Size", num: true }], d.containers || [], val, "No containers"));
  else if (dk.tab === "images") panel.appendChild(dkTable([{ key: "repository", label: "Repository", cls: (r) => r.repository === "<none>" ? "warm" : "" }, { key: "tag", label: "Tag" }, { key: "id", label: "ID" }, { key: "created", label: "Created" }, { key: "size", label: "Size", num: true }], d.images || [], val, "No images"));
  else if (dk.tab === "volumes") panel.appendChild(dkTable([{ key: "name", label: "Name" }, { key: "driver", label: "Driver" }, { key: "in_use", label: "In use", cls: (r) => r.in_use ? "result-ok" : "muted" }], d.volumes || [], (r, k) => k === "in_use" ? (r.in_use ? "yes" : "no") : val(r, k), "No volumes"));
  else panel.appendChild(dkTable([{ key: "type", label: "Type" }, { key: "total", label: "Total", num: true }, { key: "active", label: "Active", num: true }, { key: "size", label: "Size", num: true }, { key: "reclaimable", label: "Reclaimable", num: true }], o.disk_usage || [], val, "No usage data"));
}
async function loadDocker() {
  if (dk.busy) return; dk.busy = true;
  if (!dk.data) { show($("dk-panel"), h("div", { class: "pad" }, working("asking docker..."), skeleton(4))); }
  try { dk.data = await get("/api/docker"); renderDocker(); } catch (e) { show($("dk-panel"), h("div", { class: "pad" }, errBox("docker: " + e.message, loadDocker))); } finally { dk.busy = false; }
}
$("dk-tabs").addEventListener("click", (e) => { const t = e.target.closest(".tab"); if (t) { dk.tab = t.dataset.tab; renderDocker(); } });
$("dk-tabs").addEventListener("keydown", (e) => {
  const tabs = [...document.querySelectorAll("#dk-tabs .tab")], i = tabs.indexOf(document.activeElement);
  const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
  if (i < 0 || !step) return;
  e.preventDefault(); const t = tabs[(i + step + tabs.length) % tabs.length]; t.focus(); dk.tab = t.dataset.tab; renderDocker();
});
$("dk-refresh").addEventListener("click", loadDocker);
$("dk-prune").addEventListener("click", async () => {
  const n = (dk.data && dk.data.overview && dk.data.overview.dangling_images) || 0;
  const { ok } = await confirmModal({ title: `Prune ${n} dangling image${n === 1 ? "" : "s"}?`, ok: "Prune", body: [h("p", null, "Runs ", h("code", null, "docker image prune -f"), " -- dangling (untagged, unreferenced) images only."), infoLine("Never -a, never containers, volumes, build cache or networks. Those stay in aegis docker --prune, where you confirm them in the terminal.")] });
  if (!ok) return;
  $("dk-prune").disabled = true; toast("pruning...", "warn", 1500);
  try { const r = await api("docker_prune_dangling"); toast(r.detail || (r.ok ? "pruned" : "refused"), r.ok ? "ok" : "bad", 6000); } catch (e) { toast(e.message, "bad"); }
  dk.data = null; loadDocker();
});
views.docker = { enter() { loadDocker(); } };

const cutNote = (d) => d.partial ? h("div", { class: "muted" }, "Stopped after one minute, so this is a minimum. Choose a smaller folder for the exact figure.") : null;
// ── Disk: usage + big files (+ reveal) ──────────────────────────────────
function diskIdle() {
  show($("disk-usage"), emptyState("folder", "Analyze a folder", "See which folders take the most space. A big folder can take a minute."));
  show($("big-files"), emptyState("search", "Find big files", "Looks in the same folder as above."));
}
async function loadDisk() {
  const p = $("disk-path").value.trim() || "~", box = $("disk-usage"); $("disk-go").disabled = true;
  show(box, working(`sizing ${p} ...`), skeleton(6));
  try {
    const d = await get("/api/disk?path=" + encodeURIComponent(p));
    if (d.error) { show(box, errBox(d.error)); return; }
    if (!d.entries.length) { show(box, emptyState("folder", "Empty folder", d.path)); return; }
    const top = Math.max(...d.entries.map((e) => e.size), 1);
    show(box, h("div", { class: "muted", style: { marginBottom: "6px" } }, `${d.path} -- ${d.total_label} in ${d.entries.length} top-level entries`), cutNote(d),
      d.entries.map((e) => h("div", { class: "use-row" }, h("span", { class: "nm", title: e.path }, e.name), h("div", { class: "bar " + (e.size > 20 * 1024 ** 3 ? "tone-ember" : e.size > 5 * 1024 ** 3 ? "tone-amber" : "") }, h("i", { style: { width: (e.size / top * 100) + "%" } })), h("span", { class: "sz" }, e.size_label), h("span", { class: "pc" }, `${e.pct}%`))),
      (d.elsewhere || []).map((v) => h("div", { class: "muted" }, `On another disk, not counted here: ${v.path}, ${v.used_label} used`)));
  } catch (e) { show(box, errBox("disk: " + e.message, loadDisk)); }
  finally { $("disk-go").disabled = false; }
}
async function loadBig() {
  const p = $("disk-path").value.trim() || "~", box = $("big-files"); $("big-go").disabled = true;
  show(box, h("div", { class: "pad" }, working(`walking ${p} for files ${$("big-min").selectedOptions[0].textContent} ... (can take a while on a big home)`), skeleton(5)));
  try {
    const d = await get(`/api/bigfiles?path=${encodeURIComponent(p)}&min=${encodeURIComponent($("big-min").value)}`);
    if (d.error) { show(box, h("div", { class: "pad" }, errBox(d.error))); return; }
    if (!d.files.length) { show(box, h("div", { class: "pad calm" }, ico("check"), d.partial ? "Nothing that big seen in one minute. Choose a smaller folder." : "No file that big under " + d.path)); return; }
    show(box, h("table", { class: "table" }, h("thead", null, h("tr", null, h("th", null, "Path"), h("th", null, "Category"), h("th", null, "Modified"), h("th", { class: "num" }, "Size"), h("th", { class: "actions" }, ""))),
      h("tbody", null, d.files.map((f) => h("tr", null, h("td", { class: "path", title: f.path }, f.path.replace(/^\/Users\/[^/]+/, "~")), h("td", null, h("span", { class: "badge" }, f.category)), h("td", { class: "muted tnum" }, new Date(f.mtime * 1000).toISOString().slice(0, 10)), h("td", { class: "num" }, f.size_label),
        h("td", { class: "actions" }, h("button", { class: "btn btn-xs btn-ghost", type: "button", disabled: !bridge.ready, title: "Show in its folder", onclick: async () => { try { const r = await api("reveal", f.path); if (!r.ok) toast(r.detail, "bad"); } catch (e) { toast(e.message, "bad"); } } }, ico("external"), "Reveal")))))),
      h("div", { class: "pad muted" }, `${d.files.length} files, ${d.total_label} total. Nothing here deletes from here.`), cutNote(d));
  } catch (e) { show(box, h("div", { class: "pad" }, errBox("bigfiles: " + e.message, loadBig))); }
  finally { $("big-go").disabled = false; }
}
$("disk-go").addEventListener("click", loadDisk);
$("disk-path").addEventListener("keydown", (e) => { if (e.key === "Enter" && !$("disk-go").disabled) loadDisk(); });
$("big-go").addEventListener("click", loadBig);
// Both scans are explicit clicks: sizing a big home folder can take minutes.
diskIdle();
views.disk = { enter() { /* on demand */ } };

// ── Sentinel: status, trends, detectors, opt-in toggles ─────────────────
const sn = { data: null, busy: false };
function trendRow(label, value, note, level) { return h("div", { class: "trend lv-" + level }, h("span", { class: "lb" }, label), h("span", { class: "vl" }, value), h("span", { class: "nt" }, note)); }
function heading(slope, eta, crit, unit) { if (slope > 0 && eta != null) return eta <= 0 ? `past the ${crit}${unit} critical line` : `-> ${crit}${unit} in ~${Math.max(1, Math.round(eta))} min`; return Math.abs(slope) < 1e-9 ? "stable" : "falling"; }
function renderSentinel() {
  const d = sn.data; if (!d) return;
  const st = clear($("sn-status"));
  st.appendChild(h("div", { class: "status-line" }, h("span", { class: "lamp " + (d.sampler_active ? "on" : "off"), "aria-hidden": "true" }), h("b", null, d.sampler_active ? "ACTIVE" : "STOPPED"), h("span", { class: "muted" }, d.sampler_active ? "sampling every 60 s" : "paused -- no new samples, no alerts"), h("span", { class: "grow" }),
    d.sampler_active ? h("button", { class: "btn btn-warn btn-sm", type: "button", disabled: !bridge.ready, onclick: () => sentinelToggle("pause") }, ico("pause"), "Pause") : h("button", { class: "btn btn-primary btn-sm", type: "button", disabled: !bridge.ready, onclick: () => sentinelToggle("resume") }, ico("play"), "Resume")));
  const more = h("div", { class: "fold-body" }); st.appendChild(h("details", { class: "fold" }, h("summary", null, "Show more"), more));
  more.appendChild(kvRows([["weekly health agent", d.weekly_active == null ? "macOS only" : d.weekly_active ? "ACTIVE" : "STOPPED"], ["samples on disk", d.samples], ["metrics", d.metrics_path], ["passwordless purge", d.is_mac ? (d.purge_ready ? "configured" : "not configured (aegis sentinel --setup-purge)") : "macOS only"]]));
  const g = d.guard || {};
  if (g.mode) more.appendChild(kvRows([
    ["guard", ({ act: "ACT -- allow-listed, reversible, rate-limited", "dry-run": "DRY-RUN -- logs what it would do", off: "OFF" }[g.mode] || g.mode)],
    ["guard, last 24 h", `${g.acts_24h || 0} action(s) · ${g.would_24h || 0} dry-run line(s)`],
    ["guard may act on", (g.allow || []).join(", ") || "nothing"],
    ["paused by the guard", (g.suspended || []).join(", ") || "none"],
    ["last guard event", g.last ? g.last.msg : "none yet"]]));
  const tr = clear($("sn-trends")), t = d.trends || {};
  if (!t.points) { tr.appendChild(emptyState("clock", "No history yet", "The sampler needs a few minutes of samples before a slope means anything.")); $("sn-trend-note").textContent = ""; }
  else {
    $("sn-trend-note").textContent = `slope over ${t.points} pts / ${num(t.span_min, 0)} min`;
    const s = t.swap, r = t.ram, ld = t.load, lk = t.leaks;
    tr.appendChild(trendRow("Overflow memory", `${num(s.gb)} GB  ${s.slope >= 0 ? "+" : ""}${num(s.slope, 2)} GB/min`, heading(s.slope, s.eta, s.crit, " GB"), s.slope > 0.05 && s.gb >= 1 ? "medium" : "ok"));
    tr.appendChild(trendRow("Memory", `${num(r.pct, 0)}%  ${r.slope >= 0 ? "+" : ""}${num(r.slope)}%/min`, heading(r.slope, r.eta, r.crit, "%"), r.slope > 0.3 && r.pct >= 60 ? "medium" : "ok"));
    tr.appendChild(trendRow("Load", `${num(ld.load1)} / ${ld.ncpu} cores (${num(ld.ratio)}x)`, ld.sustained ? `${ld.sustained} sample(s) above ${num(ld.factor, 0)}x` : "nominal", ld.ratio > 1 ? "medium" : "ok"));
    const hl = t.swarm && t.swarm.headless;
    tr.appendChild(hl ? trendRow("Copies", `headless x${hl.count} (${hl.growth >= 0 ? "+" : ""}${hl.growth})`, `<- ${t.spawn || "unknown spawner"}`, "low") : trendRow("Copies", "none", "no runaway family", "ok"));
    tr.appendChild(trendRow("Forgotten", `${lk.leak || 0} proven / ${lk.p1 || 0} under PID 1`, (d.auto.auto_reap_orphans ? "auto-reap ON (opt-in)" : "auto-reap OFF -- notify-only") + (lk.names && lk.names.length ? "  " + lk.names.join(", ") : ""), lk.leak ? "low" : "ok"));
  }
  show($("sn-detectors"), (d.detectors || []).map((x) => h("div", { class: "det" }, h("span", { class: "nm" }, x.name), h("span", { class: "wh" }, x.what))));
  const au = clear($("sn-auto"));
  for (const [key, on] of Object.entries(d.auto || {})) {
    const label = d.auto_labels[key] || key;
    const sw = h("button", { class: "switch " + (on ? "is-on" : ""), type: "button", role: "switch", "aria-checked": on ? "true" : "false", "aria-label": label, disabled: !bridge.ready, onclick: () => autoToggle(key, !on, sw) });
    au.appendChild(h("div", { class: "switch-row" }, sw, h("div", { class: "sw-text" }, h("div", { class: "sw-lbl", title: key }, label)), h("span", { class: "chip " + (on ? "chip-ember" : "chip-dim") }, on ? "ON" : "OFF")));
  }
  if (!bridge.ready) au.appendChild(roBanner("This read-only tab cannot change settings. In a terminal: aegis sentinel --enable-auto"));
  show($("sn-thresholds"), Object.entries(d.thresholds || {}).map(([k, v]) => h("div", null, h("span", null, k), h("span", null, v == null ? "--" : String(v)))));
  $("sn-conf-path").textContent = d.conf_path ? `${d.conf_path} -- read-only here` : "";
}
async function loadSentinel() {
  if (sn.busy) return; sn.busy = true;
  if (!sn.data) { show($("sn-status"), skeleton(4)); show($("sn-trends"), skeleton(5)); show($("sn-detectors"), skeleton(5)); show($("sn-auto"), skeleton(4)); }
  try { sn.data = await get("/api/sentinel"); renderSentinel(); } catch (e) { show($("sn-status"), errBox("sentinel: " + e.message, loadSentinel)); } finally { sn.busy = false; }
}
async function sentinelToggle(verb) {
  const { ok } = await confirmModal({ title: verb === "pause" ? "Pause the sentinel?" : "Resume the sentinel?", ok: verb === "pause" ? "Pause" : "Resume", danger: verb === "pause", body: [h("p", null, verb === "pause" ? "No more measurements and no more alerts until you resume." : "It measures again every minute and warns you.")] });
  if (!ok) return;
  try { const r = await api(verb === "pause" ? "sentinel_pause" : "sentinel_resume"); toast(r.detail || "done", r.ok ? (verb === "pause" ? "warn" : "ok") : "bad"); } catch (e) { toast(e.message, "bad"); }
  setTimeout(loadSentinel, 600);
}
const AUTO_WARN = {
  auto_purge: "When memory is almost full, inactive memory is given back. Nothing is closed.",
  auto_unload_ollama: "When memory is almost full, AI models nobody is using are unloaded. They come back on demand.",
  auto_trim_fleet: "When memory is almost full, idle AI sessions are closed. They can be resumed.",
  auto_reap_orphans: "Processes left behind by a program that died are asked to close. Never one that is in use.",
};
async function autoToggle(key, on, sw) {
  if (on) {
    const { ok } = await confirmModal({ title: "Turn this on?", ok: "Turn on", ack: "I agree: AegisForge may do this on its own.", body: [h("div", { class: "warn" }, AUTO_WARN[key] || key), infoLine("You can turn it off here at any time.")] });
    if (!ok) return;
  }
  sw.classList.add("is-busy"); sw.disabled = true;
  try { const r = await api("sentinel_set_auto", key, on); if (!r.ok) throw new Error(r.detail || "refused"); toast(`${key}: ${r.on ? "ON" : "OFF"}`, r.on ? "ember" : "ok"); if (r.on && key === "auto_purge" && r.purge_ready === false) toast("auto_purge is ON but passwordless purge is not configured: run aegis sentinel --setup-purge (until then it is skipped, notifications still fire).", "warn", 9000); }
  catch (e) { toast(e.message, "bad"); }
  loadSentinel();
}
views.sentinel = { enter() { loadSentinel(); } };

// ── boot ────────────────────────────────────────────────────────────────
// ── Web shield (Sentinel OS bouclier web): read-only view of its status file ──
// This GET-only server never mutates anything. The Turn on / Turn off / Allow
// buttons are LINKS to the sentinel-webshield:// scheme: the native window hands
// a non-web scheme to the system, i.e. sentinel-webshield-switch, which asks the
// owner to confirm (native dialog) before polkit runs the root helper.
const ws = { data: null, busy: false };
const WS_LINK = "sentinel-webshield://";
const WS_STATE = {
  protected: ["ok", "Shield up", "Every lookup goes through the shield."],
  degraded: ["warn", "Shield up, with a catch", "Still filtering -- one thing needs a look."],
  bypassed: ["fail", "Shield bypassed", "Something answers DNS behind the shield's back."],
  down: ["fail", "Shield down", "Quad9 is answering alone (malware filter only)."],
  off: ["", "Shield off", "Malware, phishing and scam sites still load on this PC."],
};
function wsAgo(ts) { if (!ts) return "never"; return fmtAge(Math.max(0, Math.round(Date.now() / 1000 - ts))) + " ago"; }
function wsBadge(kind, label) { return h("span", { class: "badge ws-kind ws-" + (kind || "other") }, label || kind || "?"); }
function wsAllowFunnel(domain) {
  confirmModal({ title: `Allow ${domain}?`, ok: "Got it", danger: false, body: [
    h("p", null, "Allowing changes the shield for the whole PC, so it needs the owner's click outside this window."),
    h("ol", { class: "ws-steps" },
      h("li", null, "Click the ", h("b", null, "Site bloque"), " notification in the bell: it asks Allow 24 h / Always."),
      h("li", null, "Or in a terminal: ", h("code", { class: "ws-code" }, `sentinel-webshield-allow-ui ${domain}`))),
    infoLine("Only allow a site you know. Every allow is logged and notified, 20 per hour at most."),
  ] });
}
function wsAllowBtn(domain, oneClick) {
  if (oneClick) return h("a", { class: "btn btn-xs btn-ghost", href: WS_LINK + "allow/" + encodeURIComponent(domain), title: "Opens the Site bloque dialog: Allow 24 h / Always / Keep blocked" }, "Allow...");
  return h("button", { class: "btn btn-xs btn-ghost", type: "button", onclick: () => wsAllowFunnel(domain) }, "Allow...");
}
function wsRow(label, value, good) {
  return h("div", { class: "ws-item" }, h("div", { class: "ws-dom ws-label ws-wrap" }, label),
    h("div", { class: "ws-meta" }, h("span", { class: "badge " + (good === true ? "badge-ok" : good === false ? "badge-warn" : "") }, value)));
}
function renderChrome(c) {
  const box = clear($("ws-chrome"));
  c = c || {};
  $("ws-chrome-note").textContent = c.on ? "protection on" : "no Sentinel policy";
  if (!c.on) { box.appendChild(emptyState("globe", "Chrome runs on its own settings", "Sentinel OS: sudo bash install-webshield.sh --install sets the Chrome protection.")); return; }
  box.appendChild(h("div", { class: "ws-list" },
    wsRow("Safe Browsing", c.safe_browsing === "enhanced" ? "Enhanced" : c.safe_browsing, c.safe_browsing === "enhanced"),
    wsRow("Malicious downloads", c.malicious_downloads_blocked ? "Blocked" : "Allowed", !!c.malicious_downloads_blocked),
    wsRow("Password leak check", c.leak_detection ? "On" : "Off", !!c.leak_detection),
    wsRow("Secure DNS", c.doh_off ? "Through the shield" : "Chrome's own setting", null),
    wsRow("Extensions", c.extensions_locked ? `Locked to ${c.extensions_kept} kept` : "Yours, all kept", null)));
  box.appendChild(h("details", { class: "more" }, h("summary", null, "Show more: how it works"), h("ul", null,
    h("li", { class: "ws-wrap" }, "A warning page stays clickable through (Continue anyway): a false alarm never blocks work. .apk, .deb and .sh files still download."),
    h("li", { class: "ws-wrap" }, "Secure DNS is switched off only while the shield is up, so Chrome cannot go around it."),
    h("li", { class: "ws-wrap" }, h("code", { class: "ws-code" }, "sudo sentinel-webshield extensions lock|unlock")))));
}
function renderWeb() {
  const d = ws.data, hero = clear($("ws-hero")), stats = clear($("ws-stats"));
  if (!d) return;
  renderChrome(d.chrome);
  if (d.installed === false) {
    hero.appendChild(emptyState("globe", "The web shield is not installed on this PC", "Sentinel OS: sudo bash install-webshield.sh --install"));
    ["ws-top", "ws-sources", "ws-allow"].forEach((id) => clear($(id)));
    return;
  }
  if (d.error) { hero.appendChild(errBox("shield status: " + d.error, loadWeb)); return; }
  const off = d.state === "off" || !d.enabled;
  const [tone_, title, line] = off ? WS_STATE.off : (WS_STATE[d.state] || WS_STATE.off), t = d.today || {};
  const sites = t.sites || 0;
  const quip = off ? line
    : sites ? `${sites} shady site${sites === 1 ? "" : "s"} bounced today. ` + line
    : `Quiet day: nothing to bounce. ` + line;
  hero.appendChild(h("div", { class: "ws-hero-row" },
    h("div", { class: "ws-shield ws-tone-" + (tone_ || "off") }, ico("shield")),
    h("div", { class: "ws-hero-txt" }, h("div", { class: "ws-title" }, title), h("div", { class: "muted ws-wrap" }, quip),
      !off && d.stale ? h("div", { class: "warn" }, `Last check ${wsAgo(d.ts)}: the 60 s watch is not running.`) : null)));
  if (off) {
    hero.appendChild(h("div", { class: "ws-cta-box" },
      h("ul", { class: "ws-promise" },
        h("li", null, "Blocks malware, phishing and scam sites for the whole PC, before they load"),
        h("li", null, "Your work sites stay open (SoClose, clients, Google, Meta, TikTok...)"),
        h("li", null, "Wi-Fi, mesh and SSH are not touched; it undoes itself if a check fails")),
      d.one_click
        ? h("div", { class: "ws-cta-row" }, h("a", { class: "btn btn-primary ws-cta", href: WS_LINK + "on" }, ico("shield"), "Turn on the shield"),
            h("span", { class: "muted ws-wrap" }, "You confirm once. Turn it off here in one click."))
        : h("div", { class: "muted ws-wrap" }, "Turn it on: ", h("code", { class: "ws-code" }, "sudo sentinel-webshield enable"))));
  }
  const reasons = d.reasons || [];
  const more = [];
  if (!off && reasons.length) more.push(h("ul", null, reasons.map((r) => h("li", { class: "ws-wrap" }, r))));
  if (!off) more.push(d.one_click
    ? h("div", { class: "ws-cta-row" }, h("a", { class: "btn btn-sm btn-ghost", href: WS_LINK + "off" }, "Turn off the shield"), h("span", { class: "muted ws-wrap" }, "Back to the router's DNS; Chrome keeps its protection."))
    : h("div", { class: "muted ws-wrap" }, "Turn off: ", h("code", { class: "ws-code" }, "sudo sentinel-webshield-rollback")));
  if (more.length) hero.appendChild(h("details", { class: "more ws-reasons" }, h("summary", null, reasons.length && !off ? `Voir plus : why (${reasons.length}), turn off` : "Show more: turn off"), more));
  if (!off) {
    const pct = t.queries ? Math.round(1000 * (t.blocked || 0) / t.queries) / 10 : 0;
    [["blocked requests", t.blocked || 0, (t.blocked ? "warm" : "")], ["lookups today", t.queries || 0], ["share blocked", `${pct}%`], ["lists on", (d.sources || []).filter((x) => x.enabled).length]]
      .forEach(([k, v, cls]) => stats.appendChild(h("div", { class: "stat" }, h("div", { class: "k" }, k), h("div", { class: "v " + (cls || "") }, String(v)))));
  }
  // top blocked domains
  const top = d.top || [], tb = clear($("ws-top"));
  $("ws-top-note").textContent = top.length ? `${top.length} site${top.length === 1 ? "" : "s"}` : "";
  if (!top.length) tb.appendChild(emptyState("shield", off ? "Nothing to show yet" : "Nothing blocked today", off ? "Blocked sites show up here once the shield is on." : "Every lookup today was clean -- or the shield has not seen traffic yet."));
  else tb.appendChild(h("div", { class: "ws-list" }, top.map((x) => h("div", { class: "ws-item" },
    h("div", { class: "ws-dom ws-wrap" }, x.domain),
    h("div", { class: "ws-meta" }, wsBadge((d.sources || []).find((s) => s.name === x.source)?.kind, x.label), h("span", { class: "muted" }, `${x.count}x · ${wsAgo(x.last)}`),
      wsAllowBtn(x.domain, d.one_click))))));
  const recent = d.recent || [];
  if (recent.length) tb.appendChild(h("details", { class: "more" }, h("summary", null, `Show more: last ${recent.length} blocked`), h("ul", { class: "ws-recent" }, recent.map((r) => h("li", { class: "ws-wrap" }, `${new Date(r.ts * 1000).toLocaleTimeString()}  ${r.domain}  (${r.label}, ${r.qtype})`)))));
  // lists
  const sl = clear($("ws-sources"));
  if (!(d.sources || []).length) sl.appendChild(h("div", { class: "muted ws-wrap" }, off ? "URLhaus (malware), Phishing Army (phishing) and HaGeZi (threats) load when the shield turns on. Ad lists stay off: they would break ad and pixel work." : "No list read yet."));
  else sl.appendChild(h("div", { class: "ws-list" }, (d.sources || []).map((s) => h("div", { class: "ws-item" + (s.enabled ? "" : " ws-off") },
    h("div", { class: "ws-dom ws-wrap" }, s.label || s.name),
    h("div", { class: "ws-meta" },
      h("span", { class: "badge " + (!s.enabled ? "" : s.status === "ok" ? "badge-ok" : s.status === "rejected" || s.status === "fetch_failed" ? "badge-warn" : "") }, s.enabled ? (s.status || "?") : "off"),
      h("span", { class: "muted" }, s.enabled ? `${(s.entries || 0).toLocaleString()} names · ${wsAgo(s.updated)}` : (s.kind === "ads" ? "off: would break ad / pixel work" : "off")))))));
  sl.appendChild(h("details", { class: "more" }, h("summary", null, "Show more: sources"), h("ul", null,
    (d.upstream || ["Quad9 9.9.9.9 (DNS-over-TLS)", "Cloudflare 1.1.1.2 (DNS-over-TLS)"]).map((u) => h("li", { class: "ws-wrap" }, u)),
    h("li", { class: "ws-wrap" }, h("code", { class: "ws-code" }, "sudo sentinel-webshield source <name> on|off")))));
  // allow-list
  const al = clear($("ws-allow")), a = d.allow || {}, users = a.user || [];
  $("ws-allow-note").textContent = a.baseline ? `${a.baseline} built-in work domains` : "built-in work domains";
  if (!users.length) al.appendChild(h("div", { class: "muted ws-wrap" }, "SoClose, clients, Google, Meta, TikTok, X, Reddit... are never blocked. A site you allow from a notification shows up here with its expiry."));
  else al.appendChild(h("div", { class: "ws-list" }, users.map((u) => h("div", { class: "ws-item" },
    h("div", { class: "ws-dom ws-wrap" }, u.domain),
    h("div", { class: "ws-meta" }, h("span", { class: "badge badge-sky" }, u.until ? `until ${new Date(u.until * 1000).toLocaleString()}` : "always"), h("span", { class: "muted ws-wrap" }, u.by || ""))))));
  al.appendChild(h("details", { class: "more" }, h("summary", null, "Show more: from a terminal"), h("ul", null,
    h("li", null, h("code", { class: "ws-code" }, "sudo sentinel-webshield allow <domain> --for 1h|24h|7j|always")),
    h("li", null, h("code", { class: "ws-code" }, "sudo sentinel-webshield unallow <domain>")),
    h("li", null, h("code", { class: "ws-code" }, "sentinel-webshield check <domain>")),
    h("li", null, h("code", { class: "ws-code" }, "sudo sentinel-webshield-rollback")))));
}
async function loadWeb() {
  if (ws.busy) return; ws.busy = true;
  if (!ws.data) show($("ws-hero"), working("reading the shield..."), skeleton(2));
  try { ws.data = await get("/api/webshield"); renderWeb(); $("ws-note").textContent = `read ${new Date().toLocaleTimeString()}`; }
  catch (e) { show($("ws-hero"), errBox("web shield: " + e.message, loadWeb)); }
  finally { ws.busy = false; }
}
$("ws-refresh").addEventListener("click", loadWeb);
views.web = { enter() { loadWeb(); } };

/** Tabs that belong to Sentinel OS appear only where their service exists; keys 1..9 follow. */
async function optionalTabs() {
  const on = { web: get("/api/webshield").then((d) => d.installed !== false), devices: get("/api/intrus").then((d) => !!d.available) };
  await Promise.all(Object.entries(on).map(async ([v, p]) => { let ok = false; try { ok = await p; } catch (e) { /* stays hidden */ } const b = document.querySelector(`.nav-item[data-view="${v}"]`); if (b && (ok || current === v)) b.hidden = false; }));
  const shown = [...document.querySelectorAll("#nav .nav-item")].filter((b) => !b.hidden);
  VIEW_ORDER.splice(0, VIEW_ORDER.length, ...shown.map((b) => b.dataset.view));
  shown.forEach((b, i) => { const k = b.querySelector(".nav-kbd"); if (k) { k.textContent = String(i + 1); k.hidden = i > 8; } });
}
$("lang-seg").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) i18n.set(b.dataset.lang); });

// Nothing moves in a window that is hidden, in the background, or left alone for a minute.
const STILL_AFTER_MS = 60000;
let stillTimer = 0;
function setStill(on) { document.body.classList.toggle("is-still", on); }
function awake() { clearTimeout(stillTimer); setStill(document.hidden || !document.hasFocus()); stillTimer = setTimeout(() => setStill(true), STILL_AFTER_MS); }
["focus", "pointerdown", "keydown", "wheel"].forEach((e) => window.addEventListener(e, awake, { passive: true }));
window.addEventListener("pointermove", () => { if (document.body.classList.contains("is-still")) awake(); }, { passive: true });
window.addEventListener("blur", () => setStill(true));
document.addEventListener("visibilitychange", () => (document.hidden ? setStill(true) : (awake(), tick())));

(async function boot() {
  awake();
  if (document.readyState === "loading") await new Promise((r) => document.addEventListener("DOMContentLoaded", r));   // machine.js, i18n.js
  document.querySelectorAll("#lang-seg button").forEach((b) => b.classList.toggle("is-active", b.dataset.lang === i18n.lang));
  show($("health"), h("div", { class: "ring skel-ring", "aria-hidden": "true" }), skeleton(5, "grow"));
  show($("findings"), skeleton(3)); show($("alerts"), skeleton(3));
  await pullHistory(); await tick();
  let beat = 0;   // a hidden window asks nothing; one nobody uses asks three times less
  setInterval(() => { beat++; if (!document.hidden && (!document.body.classList.contains("is-still") || beat % 3 === 0)) tick(); }, 5000);
  setInterval(() => { if (!document.hidden) pullHistory(); }, 30000);
  let start = "overview"; try { start = localStorage.getItem("af.view") || "overview"; } catch (e) { /* private mode */ }
  // aegis-app --view <name> opens the window on a view (#web from a shield notification)
  const want = (location.hash || "").replace(/^#/, "");
  if (want && views[want]) start = want;
  go(views[start] ? start : "overview");
  optionalTabs();
  // once the bridge state is known, re-render the views whose buttons depend on it
  const reflow = () => { if (current === "processes") renderProcs(); if (current === "clean") renderClean(); if (current === "docker") renderDocker(); if (current === "sentinel") renderSentinel(); };
  window.addEventListener("pywebviewready", () => setTimeout(reflow, 50));
  setTimeout(reflow, 2000);
})();
