/* AegisForge -- "Appareils" (Sentinel OS, lane Intrus).
 *
 * READ only: GET /api/intrus (the Intrus daemon's files, sanitised by intrus_view.py).
 * DECISIONS: each button is a plain link to a `sentinel-intrus:` URI. Inside the native
 * Sentinel window it is handed to the system, which opens the native decision window (it
 * re-reads the device and elevates through pkexec tiers). Nothing here mutates anything,
 * and a forged link can only open that window, never decide.
 *
 * DOM safety: same rule as app.js -- every node through h(), text via textContent, no HTML
 * string sink. Long secondary detail (MAC, sources, dates) stays behind "Voir plus".
 * Loaded AFTER app.js: it reuses h/$/get/show/clear/ico/icon/fmtAge/skeleton/emptyState/errBox.
 */
"use strict";

VIEW_ORDER.push("devices");

const dv = { data: null, tab: "all", busy: false, timer: null, open: new Set() };
const DV_STATUS = {
  suspicious: ["Suspect", "dv-bad"], new: ["Nouveau", "dv-amber"], known: ["Connu", "dv-sky"],
  trusted: ["De confiance", "dv-sky"], owner: ["Owner", "dv-pop"], blocked: ["Bloque", "dv-ember"],
  ignored: ["Ignore", "dv-dim"],
};
const DV_LEVEL = { ok: ["Tout est calme", "dv-calm"], info: ["Tout est calme", "dv-calm"], low: ["A regarder", "dv-sky"],
  medium: ["A regarder", "dv-amber"], high: ["Alerte", "dv-ember"], critical: ["Attaque possible", "dv-bad"],
  unknown: ["Capteur arrete", "dv-dim"] };
const DV_ACTIONS = [["trust", "Connu"], ["ignore", "Ignorer"], ["block", "Bloquer"]];

// un appareil owner n'est jamais bloque (le moteur refuse) : on ne propose pas ce qui echouerait
function dvActions(x) {
  if (x.status === "owner") return [];
  if (x.status === "blocked") return DV_ACTIONS.filter(([a]) => a !== "block");
  return DV_ACTIONS;
}

function dvLink(uri, label, cls) {
  // a plain link: the native window opens sentinel-intrus: URIs through the system handler
  return h("a", { class: "btn btn-xs " + (cls || "btn-ghost"), href: uri, rel: "noopener" }, label);
}

function dvHero(d) {
  const [word, tone] = DV_LEVEL[d.level] || DV_LEVEL.unknown;
  const c = d.counts || {};
  const tile = (k, v, t, note) => h("div", { class: "dv-tile " + (v ? t : "dv-zero") }, h("span", { class: "dv-n" }, String(v || 0)), h("span", { class: "dv-k" }, k), note ? h("span", { class: "dv-note" }, note) : null);
  const head = h("div", { class: "dv-hero-head" },
    h("div", { class: "dv-radar " + tone, "aria-hidden": "true" }, h("i"), h("i"), h("i")),
    h("div", { class: "dv-hero-text" },
      h("div", { class: "dv-word " + tone }, word),
      h("div", { class: "dv-sum" }, d.summary || (d.available ? "" : "Le demon Intrus ne tourne pas sur ce poste (sos-intrus status).")),
      d.stale && d.available ? h("div", { class: "dv-stale" }, "releve perime : le demon est-il arrete ?") : null));
  const tiles = h("div", { class: "dv-tiles" },
    tile("appareils", d.total, "dv-sky"),
    tile("nouveaux", c.new, "dv-amber"),
    tile("suspects", c.suspicious, "dv-bad"),
    tile("USB bloques", d.usb_blocked, "dv-ember", "24 h"),
    tile("sources bloquees", d.sources_blocked, "dv-ember", "balayages"));
  return h("div", { class: "card dv-hero" }, head, tiles,
    d.learning ? h("div", { class: "info" }, ico("info"), h("span", null, "Apprentissage : ce qui est vu est appris sans alerte jusqu'au " + new Date(d.learning_until * 1000).toLocaleString("fr-FR") + ". Les alertes critiques sonnent quand meme.")) : null);
}

// Les deux protections livrees COUPEES (owner 20/11 : observation d'abord, 24 h d'apprentissage).
// "Activer" = un lien sentinel-intrus:protect : la fenetre native explique puis attend un CLIC ;
// couper demande le mot de passe. Cette page ne change rien elle-meme.
ICONS.usb = "M6 2v3 M10 2v3 M4.5 5h7v3a3.5 3.5 0 0 1-7 0z M8 11.5V14";
const DV_PROTECT = [
  ["usb", "usb", "Protection USB", "Un clavier ou une cle inconnus sont bloques jusqu'a votre accord.",
    "Au clic, les peripheriques branches a cet instant (clavier, souris, disques, telephones de la ferme) sont reconnus par leur empreinte. Ensuite, tout nouveau peripherique attend votre accord ; si aucun clavier n'est reconnu, le premier branche passe toujours. Couper : sudo sos-intrus protect usb off --apply"],
  ["scan", "shield", "Blocage des balayages", "Un appareil inconnu qui sonde ce poste est coupe 60 min.",
    "Douze ports differents en 60 s depuis un appareil qui n'est ni a vous, ni le mesh, ni le hub, ni la box : sa source est jetee 60 min (10 blocages par heure au plus). Couper : sudo sos-intrus protect scan off --apply"],
];

function dvProtect(d) {
  const p = d.protection || {};
  const learn = d.learning && d.learning_until ? new Date(d.learning_until * 1000).toLocaleString("fr-FR", { weekday: "long", hour: "2-digit", minute: "2-digit" }) : "";
  const rows = DV_PROTECT.map(([key, ic, title, line, more]) => {
    const st = p[key] || {};
    const on = !!st.on;
    const open = dv.open.has("protect:" + key);
    const pill = h("span", { class: "dv-pill " + (on ? "is-on" : "is-off") }, h("span", { class: "dv-knob", "aria-hidden": "true" }), on ? "Active" : "Observe");
    let act;
    if (st.absent) act = h("span", { class: "muted dv-note" }, "usbguard absent");
    else if (on) act = dvLink(st.toggle, "Couper", "btn-ghost");
    else act = h("a", { class: "btn dv-go", href: st.toggle || "#", rel: "noopener" }, ico("zap"), "Activer");
    const btnMore = h("button", { class: "btn btn-xs btn-ghost", type: "button", "aria-expanded": open ? "true" : "false",
      onclick: () => { if (open) dv.open.delete("protect:" + key); else dv.open.add("protect:" + key); dvRender(); } }, open ? "Voir moins" : "Voir plus");
    return h("div", { class: "dv-prot " + (on ? "is-on" : "") },
      h("div", { class: "dv-prot-ico", "aria-hidden": "true" }, ico(ic)),
      h("div", { class: "dv-prot-text" }, h("div", { class: "dv-prot-title" }, h("b", null, title), pill), h("div", { class: "dv-prot-line" }, line),
        open ? h("div", { class: "dv-prot-more" }, more) : null),
      h("div", { class: "dv-prot-act" }, act, btnMore));
  });
  const anyOff = DV_PROTECT.some(([k]) => !(p[k] || {}).on);
  return h("div", { class: "card dv-protect" },
    h("div", { class: "card-head" }, h("h2", null, "Protections"), h("span", { class: "card-note" }, anyOff ? "observation seule pour l'instant" : "tout est arme")),
    learn && anyOff ? h("div", { class: "dv-learn" }, ico("clock"), h("span", null, "Conseil : laissez Intrus apprendre votre reseau jusqu'a " + learn + ", puis activez.")) : null,
    h("div", { class: "dv-prot-list" }, rows));
}

function dvRows(list) {
  const rows = [];
  for (const x of list) {
    const [label, tone] = DV_STATUS[x.bucket] || DV_STATUS.known;
    const more = dv.open.has(x.mac);
    const btnMore = h("button", { class: "btn btn-xs btn-ghost", type: "button", "aria-expanded": more ? "true" : "false",
      onclick: () => { if (dv.open.has(x.mac)) dv.open.delete(x.mac); else dv.open.add(x.mac); dvRender(); } }, more ? "Voir moins" : "Voir plus");
    rows.push(h("tr", { class: "dv-row" },
      h("td", null, h("span", { class: "dv-badge " + tone }, label)),
      h("td", { class: "dv-name" }, h("b", null, x.name), x.private ? h("span", { class: "dv-tag" }, "adresse privee") : null),
      h("td", { class: "dv-ip" }, x.ip || "--"),
      h("td", null, x.age_s == null ? "--" : "il y a " + fmtAge(x.age_s)),
      h("td", { class: "actions" }, dvActions(x).map(([a, lab]) => dvLink(x.decide + "&action=" + a, lab, a === "block" ? "btn-danger" : "btn-ghost")), btnMore)));
    if (more) {
      rows.push(h("tr", { class: "dv-more" }, h("td", { colspan: "5" }, kvRows([
        ["MAC", x.mac], ["Fabricant", x.vendor || "inconnu"], ["Nom annonce", x.hostname || "--"],
        ["Adresses", (x.ips || []).join(", ") || "--"], ["Vu par", (x.sources || []).join(", ") || "--"],
        ["Premiere vue", x.first_seen ? new Date(x.first_seen * 1000).toLocaleString("fr-FR") : "--"],
        ["Signaux", (x.flags || []).join(", ") || "aucun"]]))));
    }
  }
  return rows;
}

function dvRender() {
  const d = dv.data;
  if (!d) return;
  show($("dv-hero"), dvHero(d));
  show($("dv-protect"), d.available ? dvProtect(d) : null);
  const list = (d.devices || []).filter((x) => dv.tab === "all" || (dv.tab === "known" ? ["known", "trusted", "owner", "ignored"].includes(x.bucket) : x.bucket === dv.tab));
  if (!list.length) {
    show($("dv-list"), emptyState("radar", dv.tab === "all" ? "Aucun appareil vu pour l'instant" : "Rien dans cette liste", dv.tab === "suspicious" ? "Aucun conflit d'adresse, aucune usurpation." : "Le demon ecoute le reseau en passif ; la liste se remplit d'elle-meme."));
  } else {
    show($("dv-list"), h("table", { class: "table dv-table" },
      h("thead", null, h("tr", null, h("th", null, "Etat"), h("th", null, "Appareil"), h("th", null, "IP"), h("th", null, "Vu"), h("th", { class: "actions" }, "Decider"))),
      h("tbody", null, dvRows(list))));
  }
  const al = d.alerts || [];
  $("dv-alerts-note").textContent = al.length ? al.length + " recentes" : "";
  show($("dv-alerts"), al.length ? al.slice(0, 12).map((a) => h("div", { class: "finding sev-" + a.level },
    h("span", { class: "lvl" }, a.level),
    h("span", { class: "tx" }, h("b", null, a.title), h("span", { class: "dv-when" }, " -- " + new Date(a.ts * 1000).toLocaleString("fr-FR")), h("br"), a.body),
    a.decide ? dvLink(a.decide, "Decider", "btn-ghost") : null)) : emptyState("check", "Aucune alerte", "Rien de suspect n'a ete vu."));
  const ib = d.inbound_top || [];
  show($("dv-inbound"), ib.length ? h("div", { class: "kv" }, ib.map((r) => h("div", null, h("span", null, r.src), h("span", null, r.count + " essai(s) -- ports " + (r.ports || []).join(" "))))) : emptyState("lock", "Porte close", "Aucune tentative entrante journalisee."));
  const comp = d.components || {};
  show($("dv-sensors"), Object.keys(comp).length ? Object.entries(comp).map(([k, v]) => h("span", { class: "chip " + (v === "on" ? "dv-on" : (v === "failopen" || v === "down") ? "tone-bad" : "") }, h("span", { class: "dot" }), h("b", null, k), " " + v)) : h("span", { class: "muted" }, "aucun capteur rapporte"));
}

async function dvLoad() {
  if (dv.busy) return; dv.busy = true;
  if (!dv.data) { show($("dv-hero"), skeleton(3)); show($("dv-list"), skeleton(5)); }
  try { dv.data = await get("/api/intrus"); dvRender(); }
  catch (e) { show($("dv-hero"), errBox("appareils : " + e.message, dvLoad)); }
  finally { dv.busy = false; }
}

$("dv-tabs").addEventListener("click", (e) => {
  const b = e.target.closest(".tab"); if (!b) return;
  dv.tab = b.dataset.tab;
  document.querySelectorAll("#dv-tabs .tab").forEach((t) => { const on = t === b; t.classList.toggle("is-active", on); t.setAttribute("aria-selected", on ? "true" : "false"); });
  dvRender();
});

views.devices = { enter() { dvLoad(); clearInterval(dv.timer); dv.timer = setInterval(() => { if (current === "devices" && $("modal").hidden) dvLoad(); }, 15000); } };
