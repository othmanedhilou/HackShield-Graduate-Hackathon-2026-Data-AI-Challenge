/* VeriClaim web console: one script for the 4 pages, no framework, no build step.
 * Every value shown comes from the FastAPI server (same origin, /api/...).
 * Text from claims is inserted with textContent only (never innerHTML). */
"use strict";

// ---------------------------------------------------------------- helpers

const API = "/api";

async function api(path, opts) {
  const r = await fetch(API + path, opts);
  if (!r.ok) {
    let msg = r.status + " " + r.statusText;
    try { const j = await r.json(); if (j.detail) msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch (_) {}
    throw new Error(msg);
  }
  return r.json();
}

/** h("div.cls#id", {attr}, child, ...) -> element. Strings become text nodes. */
function h(tag, attrs, ...kids) {
  const [name, ...rest] = tag.split(/(?=[.#])/);
  const el = document.createElement(name || "div");
  for (const r of rest) {
    if (r[0] === ".") el.classList.add(r.slice(1));
    else el.id = r.slice(1);
  }
  if (attrs) {
    for (const [k, v] of Object.entries(attrs)) {
      if (v === null || v === undefined || v === false) continue;
      if (k === "style" && typeof v === "object") Object.assign(el.style, v);
      else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
      else el.setAttribute(k, v === true ? "" : v);
    }
  }
  for (const k of kids.flat(Infinity)) {
    if (k === null || k === undefined || k === false) continue;
    el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return el;
}
const $ = (sel) => document.querySelector(sel);
const fill = (el, ...kids) => { el.replaceChildren(...kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false)); return el; };
const params = new URLSearchParams(location.search);

const eur = (v) => (v === null || v === undefined) ? "—" :
  new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 2 }).format(v) + " €";
const num2 = (v) => (v === null || v === undefined) ? "—" : Number(v).toFixed(2).replace(".", ",");
const pct = (v) => (v === null || v === undefined) ? "n/a" : Math.round(v * 1000) / 10 + " %";
const frDate = (iso) => {
  if (!iso) return "—";
  const d = new Date(iso + "T00:00:00");
  return isNaN(d) ? iso : d.toLocaleDateString("fr-FR", { day: "numeric", month: "short", year: "numeric" });
};

// ---------------------------------------------------------------- vocabulary (French)

const DECISION = { covered: "Couvert", not_covered: "Non couvert", undetermined: "Indéterminé" };
const ROUTE = { automatic: "automatique", human_review: "Revue humaine", fraud_review: "Revue fraude" };
const RISK = { low: "Faible", medium: "Moyen", high: "Élevé", unknown: "Inconnu" };
const TYPE = { collision: "Collision", mechanical_failure: "Panne mécanique", theft: "Vol", glass: "Bris de glace" };
const SIGNAL = {
  quote_before_incident: "Devis daté avant le sinistre",
  claimed_far_above_quote: "Montant très supérieur au devis",
  quote_zone_mismatch: "Le devis ne concerne pas la zone déclarée",
  duplicate_photo: "Photo déjà utilisée dans un autre dossier",
  photo_taken_before_incident: "Photo prise avant le sinistre",
  vague_description: "Description vague",
  recent_policy: "Contrat très récent",
};
const RULES = [
  "Dossier complet et lisible",
  "Sinistre pendant la période du contrat",
  "Garantie active, pas d'exclusion",
  "Score fraude sous le seuil",
  "Type de sinistre clair",
  "Preuves complètes",
  "Pas de contradiction",
  "Couvert : devis moins franchise",
];
const STEP_FR = {
  validation: "Vérification du dossier", classification: "Type de sinistre", form_agent: "Formulaire et contrat",
  document_agent: "Lecture du devis", image_agent: "Analyse des photos", contract_agent: "Recherche dans le contrat",
  history: "Comparaison avec les dossiers passés", consistency: "Cohérence", fraud: "Score fraude",
  arbiter: "Arbitre aveugle", citations: "Vérification des citations",
};
const SOURCE_FR = { form: "formulaire", contract: "contrat", pdf: "devis", image: "photo", audio: "audio" };

function resultBadge(d) {
  if (d.route === "fraud_review") return h("span.badge.b-fraud", null, "Revue fraude");
  if (d.route === "human_review") return h("span.badge.b-warn", null, "Revue humaine");
  if (d.decision === "covered") return h("span.badge.b-ok", null, "Couvert · automatique");
  if (d.decision === "not_covered") return h("span.badge.b-bad", null, "Non couvert · automatique");
  return h("span.badge.b-plain", null, DECISION[d.decision] || d.decision);
}
function headline(d) {
  if (d.route === "fraud_review") return ["Revue fraude", "var(--fraud)"];
  if (d.route === "human_review") return ["Revue humaine", "var(--warn)"];
  if (d.decision === "covered") return ["Couvert", "var(--ok)"];
  if (d.decision === "not_covered") return ["Non couvert", "var(--bad)"];
  return [DECISION[d.decision] || d.decision, "var(--muted)"];
}
/** Short French note for the rule that decided (the arbiter writes its reasons in English for the logs). */
function ruleNote(d, n) {
  const r = (d.reasons || [])[0] || "";
  const after = r.split(": ").slice(1).join(": ");
  switch (n) {
    case 1: return "dossier incomplet ou illisible";
    case 2: return "sinistre hors période du contrat";
    case 3: { const m = /clause (C-\d+)/.exec(r); return m ? "exclu par la clause " + m[1] : "garantie absente du contrat"; }
    case 4: return `score ${num2(d.fraud_score)} ≥ 0,50 → revue fraude`;
    case 5: return "type de sinistre incertain";
    case 6: return "preuves incomplètes" + (after.includes(":") ? " : " + after.split(": ").slice(1).join(": ") : "");
    case 7: return "contradiction relevée";
    default: return after;
  }
}
const firedRule = (d) => {
  const m = /^rule (\d)/.exec((d.reasons || [])[0] || "");
  return m ? Number(m[1]) : null;
};
const chevron = () => {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  s.setAttribute("width", "14"); s.setAttribute("height", "14"); s.setAttribute("viewBox", "0 0 14 14");
  s.setAttribute("aria-hidden", "true"); s.classList.add("chev");
  s.innerHTML = '<path d="M5 2l5 5-5 5" fill="none" stroke="#A3ACBC" stroke-width="2" stroke-linecap="round"/>';
  return s;
};
const fold = (title, note, body, open) =>
  h("details.panel", { open: !!open }, h("summary", null, chevron(), h("h2", null, title), note ? h("span.small.muted", null, note) : null), h("div.body", null, body));
const showError = (where, err) => fill(where, h("div.notice.err", null, "Erreur : " + err.message + ". Le serveur VeriClaim est-il lancé ?"));

// ---------------------------------------------------------------- header status

async function headerStatus() {
  const el = $("#status");
  if (!el) return;
  try {
    const s = await api("/health");
    fill(el, h("span.dot.on"), s.vision_model ? "Pipeline en ligne · modèle de vision chargé" : "Pipeline en ligne · sans modèle de vision");
  } catch (_) {
    fill(el, h("span.dot"), "Serveur hors ligne");
  }
}

// ---------------------------------------------------------------- page: dossiers

async function pageQueue() {
  const state = { set: params.get("set") || "dev", route: "all", q: "" };
  const sets = await api("/sets").catch(() => [{ name: "dev", claims: 4 }]);
  const label = { dev: "Cas officiels", heldout: "Jeu réservé" };
  fill($("#set"), sets.map((s) => h("option", { value: s.name, selected: s.name === state.set }, `${label[s.name] || s.name} (${s.claims})`)));
  $("#set").addEventListener("change", (e) => { state.set = e.target.value; history.replaceState(null, "", "?set=" + state.set); load(); });
  $("#q").addEventListener("input", (e) => { state.q = e.target.value.toLowerCase(); render(); });
  document.querySelectorAll("[data-route]").forEach((b) => b.addEventListener("click", () => {
    state.route = b.dataset.route;
    document.querySelectorAll("[data-route]").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    render();
  }));

  let rows = [];
  async function load() {
    fill($("#rows"), h("tr", null, h("td", { colspan: 5 }, h("span.muted", null, "Analyse des dossiers…"))));
    try {
      const [claims, results] = await Promise.all([api(`/sets/${state.set}/claims`), api(`/sets/${state.set}/results`)]);
      const byId = Object.fromEntries(claims.map((c) => [c.claim_id, c]));
      rows = results.map((d) => ({ d, c: byId[d.claim_id] || {} }));
      render();
    } catch (err) { showError($("#rows").parentElement.parentElement, err); }
  }
  function render() {
    const n = rows.length;
    const auto = rows.filter((r) => r.d.route === "automatic").length;
    const fraud = rows.filter((r) => r.d.route === "fraud_review").length;
    const human = n - auto;
    fill($("#k-auto"), String(auto), " ", h("small", null, "sur " + n));
    fill($("#k-human"), String(human), " ", h("small", null, fraud ? `dont ${fraud} fraude` : ""));
    const invalid = rows.filter((r) => (r.d.error_states || []).includes("citation_invalid")).length;
    fill($("#k-cite"), String(invalid));
    $("#k-cite").style.color = invalid ? "var(--bad)" : "var(--ok)";

    const shown = rows.filter((r) => (state.route === "all" || r.d.route === state.route) &&
      (!state.q || [r.d.claim_id, r.c.policy_id, r.c.incident_type, r.c.description].join(" ").toLowerCase().includes(state.q)));
    if (!shown.length) { fill($("#rows"), h("tr", null, h("td", { colspan: 5 }, h("span.muted", null, "Aucun dossier.")))); return; }
    fill($("#rows"), shown.map(({ d, c }) => {
      const href = `claim.html?set=${encodeURIComponent(state.set)}&id=${encodeURIComponent(d.claim_id)}`;
      const risk = d.fraud_risk === "high" ? h("span", { style: { color: "var(--fraud)", fontWeight: 600 } }, `${RISK.high} · ${num2(d.fraud_score)}`)
        : h("span.muted", null, RISK[d.fraud_risk] || d.fraud_risk);
      const tr = h("tr", { onclick: (e) => { if (e.target.tagName !== "A") location.href = href; } },
        h("th", { scope: "row", style: { fontWeight: 400 } },
          h("div.stack", { style: { gap: "3px" } },
            h("a", { href }, `${TYPE[c.incident_type] || c.incident_type || "Sinistre"} · ${frDate(c.incident_date)}`),
            h("span.mono.tiny.faint", null, d.claim_id))),
        h("td.num", null, eur(c.amount_claimed_eur)),
        h("td", null, resultBadge(d)),
        h("td", null, risk),
        h("td.num", { style: { fontWeight: d.eligible_amount_eur != null ? 600 : 400 } },
          d.eligible_amount_eur != null ? eur(d.eligible_amount_eur) : (d.decision === "not_covered" ? "0 €" : "—")));
      return tr;
    }));
  }
  load();
}

// ---------------------------------------------------------------- page: analyse

async function pageClaim() {
  const set = params.get("set") || "dev";
  let id = params.get("id");
  const root = $("#claim");
  try {
    if (!id) {
      const res = await api(`/sets/${set}/results`);
      id = (res.find((d) => d.route === "fraud_review") || res[0]).claim_id;
    }
    const data = await api(`/sets/${encodeURIComponent(set)}/claims/${encodeURIComponent(id)}`);
    renderClaim(root, set, data);
  } catch (err) { showError(root, err); }
}

function renderClaim(root, set, data) {
  const { claim: c, decision: d, evidence_store: store } = data;
  const evs = store.evidences;
  const evById = Object.fromEntries(evs.map((e) => [e.evidence_id, e]));
  const amount = (prefix, key) => { const e = evs.find((x) => x.evidence_id.startsWith(prefix)); return e ? e.attributes[key] : null; };
  const quoteAmount = amount("ev-pdf-", "amount_eur");
  document.title = "VeriClaim - " + d.claim_id;

  // 1. verdict
  const [title, color] = headline(d);
  const verdict = h("section.panel.verdict", null,
    h("div", { style: { display: "flex", gap: "12px", flexWrap: "wrap", alignItems: "center" } },
      h("span.mono.small.muted", null, d.claim_id),
      h("span.small.muted", null, `${TYPE[c.incident_type] || c.incident_type} · ${frDate(c.incident_date)} · contrat `, h("span.mono", null, c.policy_id))),
    h("div", { style: { display: "flex", gap: "14px", flexWrap: "wrap", alignItems: "center" } },
      h("h1", { style: { color } }, title),
      d.route !== "automatic" && d.decision !== "undetermined" ? h("span.badge.b-plain", null, DECISION[d.decision]) : null,
      d.fraud_score > 0 ? h("span.badge", { style: { background: d.fraud_risk === "high" ? "var(--fraud)" : "var(--warn-bg)", color: d.fraud_risk === "high" ? "var(--bg)" : "var(--warn)" } }, "Score fraude " + num2(d.fraud_score)) : null),
    h("p", null, d.explanation),
    h("dl.amounts", null,
      h("div", null, h("dt", null, "Montant demandé"), h("dd", null, eur(c.amount_claimed_eur))),
      h("div", null, h("dt", null, "Devis du garage"), h("dd", null, quoteAmount != null ? eur(quoteAmount) : "absent")),
      h("div", null, h("dt", null, "Indemnité"), h("dd", { style: { color: d.eligible_amount_eur != null ? "var(--text)" : "var(--muted)" } },
        d.eligible_amount_eur != null ? eur(d.eligible_amount_eur) : (d.decision === "not_covered" ? "0 €" : "en attente")))));

  // 2. why
  const signals = (store.fraud.details || []).slice().sort((a, b) => b.weight - a.weight);
  const issues = (store.consistency.details || []).filter((x) => x.severity !== "info" && !signals.some((s) => s.code === x.code));
  const whyItems = [];
  const rule = firedRule(d);
  if (rule && rule !== 4 && rule !== 8) {  // the rule that decided comes first; fraud (4) is explained by its signals
    const decisive = { 1: "var(--warn)", 2: "var(--bad)", 3: "var(--bad)" }[rule] || "var(--warn)";
    whyItems.push({ title: ruleNote(d, rule).replace(/^./, (x) => x.toUpperCase()), text: "Règle " + rule + " de l'arbitre : " + RULES[rule - 1].toLowerCase(), w: "", color: decisive });
  }
  for (const s of signals) whyItems.push({ title: SIGNAL[s.code] || s.code, text: s.reason, w: "+" + num2(s.weight), color: s.weight >= 0.3 ? "var(--fraud)" : "var(--warn)" });
  for (const i of issues) whyItems.push({ title: i.message, text: "Incohérence " + (i.severity === "hard" ? "forte" : "à vérifier"), w: "", color: "var(--warn)" });
  if (!whyItems.length) {
    const r = (d.reasons || [])[0] || "";
    whyItems.push({ title: rule === 8 ? "Tous les contrôles sont passés" : ruleNote(d, rule), text: rule === 8 ? "Dates, zones et montants concordent ; indemnité = devis moins franchise." : "Règle " + rule + " : " + RULES[(rule || 1) - 1].toLowerCase(), w: "", color: rule === 8 ? "var(--ok)" : "var(--warn)" });
  }
  const main = whyItems.slice(0, 3), rest = whyItems.slice(3);
  const why = h("section.panel.stack", null, h("h2", null, "Pourquoi ?"),
    main.map((r) => h("div.reason", null, h("span.pip", { style: { background: r.color } }),
      h("div.stack", { style: { gap: "2px", flex: 1 } }, h("span", { style: { fontWeight: 500 } }, r.title), h("span.small.muted", null, r.text)),
      r.w ? h("span.w", null, r.w) : null)),
    rest.length ? h("span.small.muted", null, `+ ${rest.length} autre(s) : ` + rest.map((r) => `${r.title.toLowerCase()} (${r.w})`).join(", ") + ".") : null);

  // 3. evidence and sources
  const evBox = h("div.ev-list");
  const srcBox = h("div.source");
  const shown = evs.filter((e) => !e.evidence_id.startsWith("ev-contract-") || d.citations.includes(e.attributes.clause_id));
  let selected = shown.find((e) => e.source_type === "pdf") || shown[0];
  const attachments = c.attachments || [];
  const textCache = {};

  function attachmentFor(e) {
    const file = (e.source_ref || "").split("#")[0];
    return attachments.find((a) => a.split("/").pop() === file);
  }
  async function showSource(e) {
    fill(srcBox, h("span.tiny.muted", null, "Source · " + (SOURCE_FR[e.source_type] || e.source_type)));
    const att = attachmentFor(e);
    if (e.source_type === "image" && att) {
      const raster = !/\.svg$/i.test(att);
      const img = h("img", { src: `${API}/sets/${set}/file?path=${encodeURIComponent(att)}`, alt: "Pièce jointe : " + att.split("/").pop() });
      srcBox.append(img, h("span.tiny.muted", null, att.split("/").pop() + (e.attributes.mode === "svg-caption" ? " · zone lue dans la légende du dessin" : "")));
      if (raster) {
        const btn = h("button.chip", { type: "button" }, "Afficher ce que le modèle a détecté");
        btn.addEventListener("click", () => { btn.disabled = true; btn.textContent = "Analyse de la photo…"; img.src = `${API}/sets/${set}/vision?path=${encodeURIComponent(att)}`; img.onload = () => btn.remove(); });
        srcBox.append(btn);
      }
    } else if (e.source_type === "pdf" && att && /\.txt$/i.test(att)) {
      if (!(att in textCache)) textCache[att] = await fetch(`${API}/sets/${set}/file?path=${encodeURIComponent(att)}`).then((r) => r.text()).catch(() => "");
      const needles = Object.values(e.attributes).filter((v) => typeof v === "string" || typeof v === "number").map(String).filter((v) => v.length > 2);
      textCache[att].split(/\r?\n/).filter((l) => l.trim()).forEach((l) =>
        srcBox.append(h("div.line" + (needles.some((n) => l.includes(n)) ? ".hl" : ""), null, l)));
      srcBox.append(h("span.tiny.faint", null, att.split("/").pop()));
    } else if (e.source_type === "pdf" && att) {
      srcBox.append(h("iframe", { src: `${API}/sets/${set}/file?path=${encodeURIComponent(att)}`, title: "Devis " + att.split("/").pop() }),
        h("span.tiny.muted", null, "Valeur lue : " + Object.entries(e.attributes).filter(([, v]) => typeof v !== "object").map(([k, v]) => `${k} = ${v}`).join(" · ")));
    } else if (e.source_type === "contract" && e.attributes.text) {
      srcBox.append(h("div.line.hl", null, `${e.attributes.clause_id} · ${e.attributes.title}\n\n${e.attributes.text}`));
    } else {
      const formLines = [
        ["claim#/incident/date", "Date du sinistre : " + c.incident_date],
        ["claim#/incident/type", "Type déclaré : " + c.incident_type],
        ["claim#/incident/description", "Description : « " + (c.description || "") + " »"],
        ["claim#/estimated_amount_eur", "Montant demandé : " + eur(c.amount_claimed_eur)],
        ["claim#/attachments", "Pièces jointes : " + attachments.map((a) => a.split("/").pop()).join(", ")],
        ["policies#", "Contrat " + c.policy_id],
      ];
      for (const [ref, text] of formLines) srcBox.append(h("div.line" + ((e.source_ref || "").startsWith(ref) ? ".hl" : ""), null, text));
      if ((e.source_ref || "").startsWith("policies#")) srcBox.append(h("div.line.hl", null, e.claim));
    }
    srcBox.append(h("span.mono.tiny.faint", null, e.evidence_id + " · " + e.source_ref));
  }
  function renderEvidence() {
    fill(evBox, shown.map((e) => h("button.ev", { type: "button", "aria-pressed": String(e === selected), onclick: () => { selected = e; renderEvidence(); showSource(e); } },
      h("span", null, e.claim), h("span.c" + (e.confidence < 0.7 ? ".low" : ""), null, num2(e.confidence)))));
  }
  renderEvidence();
  if (selected) showSource(selected);
  const evidence = fold("Preuves et sources", `${evs.length} faits · cliquez sur un fait pour voir d'où il vient`, h("div.ev-grid", null, evBox, srcBox));

  // 4. how the decision was made
  const t = d.timings_ms || {};
  const total = Object.values(t).reduce((a, b) => a + b, 0);
  const outColor = headline(d)[1];
  const pipe = ["Réception", "Vérification", "Classification", "4 agents en parallèle", `Faits validés (${evs.length})`, "Cohérence + fraude", "Arbitre aveugle", headline(d)[0]];
  const steps = h("div.steps", null, pipe.map((p, i) => [
    h("span.step" + (i === 6 ? ".sealed" : i === pipe.length - 1 ? ".out" : ""), i === pipe.length - 1 ? { style: { background: outColor } } : null, p),
    i < pipe.length - 1 ? h("span.arrow", { "aria-hidden": "true" }, "→") : null]));
  const ladder = h("ol.rules", null, RULES.map((name, i) => {
    const n = i + 1, fired = rule === n && n !== 8, passed = rule === null ? false : (n < rule || (rule === 8 && n === 8));
    const note = fired ? ruleNote(d, n) : passed ? "ok" : "non atteint";
    return h("li" + (!fired && !passed ? ".off" : ""), null,
      h("span.rdot" + (passed ? ".pass" : fired ? ".fire" : ""), fired ? { style: { background: outColor } } : null, passed ? "✓" : fired ? "!" : ""),
      h("span", { style: { flex: 1, fontSize: "14px" } }, name),
      h("span.tiny", { style: { color: fired ? outColor : passed ? "var(--ok)" : "var(--faint)" } }, note));
  }));
  const clauses = d.citations.filter((x) => /^C-\d+$/.test(x));
  const evCites = d.citations.length - clauses.length;
  const invalid = (d.error_states || []).includes("citation_invalid");
  const timing = h("div.stack", { style: { gap: "6px" } }, Object.entries(t).map(([k, v]) =>
    h("div.bar", null, h("span.lbl.small", null, STEP_FR[k] || k),
      h("div.track", null, h("div.fill", { style: { width: Math.max(2, (v / Math.max(...Object.values(t))) * 100) + "%", background: "var(--accent)" } })),
      h("span.val.small.muted", null, v.toFixed(1).replace(".", ",") + " ms"))));
  const how = fold("Comment la décision a été prise", `${Object.keys(t).length} étapes · ${total.toFixed(1).replace(".", ",")} ms`, h("div.stack", { style: { gap: "18px" } },
    steps,
    h("p.small.muted", { style: { margin: 0 } }, "L'arbitre est « aveugle » : il ne lit que les faits validés, jamais les fichiers bruts. Les règles s'appliquent dans l'ordre ; la première qui se déclenche décide."),
    ladder,
    h("div", { style: { display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "center", borderTop: "1px solid var(--line)", paddingTop: "12px" } },
      h("span.tiny.muted", null, "Clauses citées"), clauses.map((x) => h("span.clause", null, x)),
      h("span.tiny", { style: { color: invalid ? "var(--bad)" : "var(--ok)" } }, invalid ? "citation invalide retirée" : `${evCites} preuves citées, toutes vérifiées`)),
    h("details", null, h("summary", { style: { padding: "4px 0" } }, chevron(), h("span.small", null, "Temps par étape")), timing)));

  // 5. letter draft (template, checked: only clauses the decision cites, never an accusation)
  const L = data.letter;
  const letter = L ? fold("Lettre au client", L.valid ? "brouillon à valider avant envoi" : "brouillon de secours : contrôle échoué",
    h("div.stack", { style: { gap: "10px" } },
      h("div.line", { style: { whiteSpace: "pre-wrap", fontFamily: "var(--sans)", fontSize: "14px", lineHeight: 1.6, color: "var(--text)" } }, L.text),
      h("div", { style: { display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap" } },
        h("button.chip", { type: "button", onclick: (e) => { navigator.clipboard.writeText(L.text).then(() => { e.target.textContent = "Copié"; }); } }, "Copier"),
        h("span.tiny", { style: { color: L.valid ? "var(--ok)" : "var(--bad)" } }, L.valid
          ? (L.citations.length ? `Clauses mentionnées vérifiées : ${L.citations.join(", ")}` : "Aucune clause mentionnée")
          : "Problème détecté : " + L.problems.join(" ; "))))) : null;

  // 6. reviewer panel
  const reviewBox = renderReview(set, d, data.reviews || []);

  fill(root, h("div.row", null,
    h("div.grow", null, h("a.small", { href: `index.html?set=${set}`, style: { textDecoration: "none" } }, "← Tous les dossiers"), verdict, why, evidence, how, letter),
    h("aside.side.panel.review", { style: { marginTop: "36px" } }, reviewBox)));
}

function renderReview(set, d, reviews) {
  const box = h("div.review");
  const actions = d.route === "fraud_review"
    ? [["escalate_fraud", "Confirmer la revue fraude"], ["request_information", "Demander des pièces"], ["approve", "Accepter le dossier"], ["reject", "Refuser le dossier"]]
    : [["approve", "Accepter la décision"], ["request_information", "Demander des pièces"], ["reject", "Refuser"], ["escalate_fraud", "Envoyer à l'équipe fraude"]];
  let action = actions[0][0];
  const group = h("div.stack", { role: "group", "aria-label": "Action", style: { gap: "6px" } });
  const drawActions = () => fill(group, actions.map(([id, label]) =>
    h("button.choice", { type: "button", "aria-pressed": String(id === action), onclick: () => { action = id; drawActions(); } }, label)));
  drawActions();
  const reviewer = h("input.input#reviewer", { type: "text", required: true, maxlength: "80", placeholder: "Votre nom", value: localStorage.getItem("vc-reviewer") || "" });
  const note = h("textarea.input#note", { rows: "3", maxlength: "2000", placeholder: "Ce que vous avez vérifié" });
  const msg = h("span.tiny.muted", { role: "status" }, "Votre avis est gardé à côté de la décision automatique, jamais à sa place.");
  const hist = h("div.history");
  const drawHistory = (list) => fill(hist, list.length ? [h("span.tiny.muted", null, "Historique"), ...list.slice().reverse().map((r) =>
    h("div.small", null, h("strong", null, r.reviewer), " · ", r.action.replace(/_/g, " "), " · ", h("span.faint", null, new Date(r.at).toLocaleString("fr-FR")), r.note ? h("div.muted", null, r.note) : null))] : []);
  drawHistory(reviews);
  const save = h("button.btn", { type: "button" }, "Enregistrer");
  save.addEventListener("click", async () => {
    if (!reviewer.value.trim()) { reviewer.focus(); msg.textContent = "Indiquez votre nom."; return; }
    save.disabled = true;
    try {
      localStorage.setItem("vc-reviewer", reviewer.value.trim());
      await api(`/sets/${set}/claims/${encodeURIComponent(d.claim_id)}/review`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, reviewer: reviewer.value.trim(), note: note.value.trim() }),
      });
      note.value = "";
      msg.textContent = "Avis enregistré.";
      const fresh = await api(`/sets/${set}/claims/${encodeURIComponent(d.claim_id)}`);
      drawHistory(fresh.reviews || []);
    } catch (err) { msg.textContent = "Échec : " + err.message; }
    save.disabled = false;
  });
  return fill(box, h("h2", null, "Votre décision"), group,
    h("div.field", null, h("label", { for: "reviewer" }, "Nom"), reviewer),
    h("div.field", null, h("label", { for: "note" }, "Note (facultatif)"), note), save, msg, hist);
}

// ---------------------------------------------------------------- page: déclarer un sinistre

async function pageSubmit() {
  const form = $("#claim-form");
  const pol = $("#policy");
  try {
    const policies = await api("/sets/dev/policies");
    fill(pol, policies.map((p) => h("option", { value: p.policy_id }, `${p.policy_id} · ${p.coverage.join(", ")}`)));
  } catch (err) { showError($("#result"), err); }
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const btn = $("#run");
    btn.disabled = true; btn.textContent = "Analyse en cours…";
    $("#result").style.borderColor = "var(--line)";
    // While the server works, show the pipeline order (the real timings replace it at the end).
    const order = ["validation", "classification", "form_agent", "document_agent", "image_agent", "contract_agent", "consistency", "fraud", "arbiter"];
    let i = 0;
    const tick = () => {
      fill($("#step-label"), STEP_FR[order[Math.min(i, order.length - 1)]]);
      fill($("#step-count"), `étape ${Math.min(i + 1, order.length)} sur ${order.length}`);
      $("#bar").style.width = Math.min(90, (i / order.length) * 100) + "%";
      i++;
    };
    tick();
    const timer = setInterval(tick, 400);
    fill($("#outcome"), h("p.small.muted", { style: { margin: 0 } }, "Les fichiers sont analysés sur cette machine. Une photo réelle prend environ 15 secondes sur processeur."));
    try {
      const body = new FormData(form);
      const out = await api("/claims/upload", { method: "POST", body });
      clearInterval(timer);
      showRun(out);
    } catch (err) {
      clearInterval(timer);
      fill($("#step-label"), "Échec"); fill($("#step-count"), "");
      showError($("#outcome"), err);
    }
    btn.disabled = false; btn.textContent = "Analyser le dossier";
  });
}

function showRun(out) {
  const d = out.decision, store = out.evidence_store;
  const [title, color] = headline(d);
  const t = d.timings_ms || {};
  const total = Object.values(t).reduce((a, b) => a + b, 0);
  $("#bar").style.width = "100%";
  fill($("#step-label"), "Analyse terminée");
  fill($("#step-count"), `${Object.keys(t).length} étapes · ${total < 1000 ? total.toFixed(0) + " ms" : (total / 1000).toFixed(1).replace(".", ",") + " s"}`);
  $("#result").style.borderColor = color;
  fill($("#outcome"), h("div.stack", null,
    h("div", { style: { display: "flex", alignItems: "center", gap: "12px", flexWrap: "wrap" } },
      h("span", { style: { fontFamily: "var(--display)", fontSize: "30px", fontWeight: 600, color } }, title), resultBadge(d)),
    d.eligible_amount_eur != null ? h("div.big", null, eur(d.eligible_amount_eur)) : null,
    h("p", { style: { margin: 0, color: "var(--text-2)", lineHeight: 1.5 } }, d.explanation),
    h("div", { style: { display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "center" } },
      d.citations.filter((x) => /^C-/.test(x)).map((x) => h("span.clause", null, x)),
      h("span.tiny", { style: { color: "var(--ok)" } }, `${d.citations.filter((x) => !/^C-/.test(x)).length} preuves citées, vérifiées`))));

  const img = store.evidences.find((e) => e.source_type === "image" && e.attributes.detections);
  fill($("#vision"), img ? h("div.stack", null,
    h("p.small", { style: { margin: 0 } }, img.claim),
    h("ul.small.muted", { style: { margin: 0, paddingLeft: "18px" } }, img.attributes.detections.map((x) => h("li", null, `${x.label} · confiance ${num2(x.confidence)}`))))
    : h("p.small.muted", { style: { margin: 0 } }, "Aucune photo analysée par le modèle (dessin SVG, photo absente ou modèle indisponible)."));
  fill($("#steps"), Object.entries(t).map(([k, v]) => h("li", null, h("span.rdot.pass", null, "✓"),
    h("span", { style: { flex: 1 } }, STEP_FR[k] || k), h("span.tiny.faint", null, v < 1000 ? v.toFixed(1).replace(".", ",") + " ms" : (v / 1000).toFixed(1).replace(".", ",") + " s"))));
  fill($("#evidence-count"), `${store.evidences.length} faits extraits`);
}

// ---------------------------------------------------------------- page: évaluation

// Vision results come from the Kaggle runs (VehiDE test split, 2 322 images); see the report.
const VISION = {
  mask: 0.488, box: 0.520,
  classes: [["bris de glace", 0.752], ["pièce manquante", 0.675], ["phare cassé", 0.546], ["perforation", 0.528], ["déchirure", 0.334], ["enfoncement", 0.294], ["rayure", 0.285]],
};

async function pageMetrics() {
  const root = $("#metrics");
  const which = params.get("set") || "dev";
  let m;
  try { m = await api(`/metrics/${which}`); }
  catch (err) {
    fill(root, h("div.notice", null, which === "heldout"
      ? "Le jeu réservé n'est pas encore mesuré : remplissez les descriptions, construisez le jeu, puis lancez scripts/evaluate.py heldout."
      : "Pas encore de mesures : lancez « python scripts/evaluate.py dev »."), visionSection());
    return;
  }
  const n = m.n_claims;
  const ok = m.per_claim.filter((r) => r.ok).length;
  const kpis = h("section.kpis", null,
    kpi("Bonnes décisions", `${ok} / ${n}`, "décision et orientation"),
    kpi("Décisions sans preuve valide", pct(m.decisions_without_valid_citation), "chaque citation est vérifiée", m.decisions_without_valid_citation ? "var(--bad)" : "var(--ok)"),
    kpi("Indemnités exactes", pct(m.payout_exact_match), "devis moins franchise"),
    kpi("Envoyés en revue humaine", pct(m.human_review_rate), "+ " + pct(m.fraud_review_rate) + " en revue fraude"));

  const R = ["automatic", "human_review", "fraud_review"];
  const routeT = h("table.m", null,
    h("thead", null, h("tr", null, h("th", { scope: "col", style: { textAlign: "left" } }, "attendu"), R.map((r) => h("th", { scope: "col" }, ROUTE[r].toLowerCase())))),
    h("tbody", null, R.map((a) => h("tr", null, h("th", { scope: "row" }, ROUTE[a].toLowerCase()),
      R.map((p) => h("td" + (a === p ? ".hit" : ""), null, String(m.route_confusion_matrix[a][p])))))));
  const f = m.fraud;
  const fraudT = h("table.m", null,
    h("thead", null, h("tr", null, h("th", { scope: "col", style: { textAlign: "left" } }, "réalité"), h("th", { scope: "col" }, "signalé"), h("th", { scope: "col" }, "non signalé"))),
    h("tbody", null,
      h("tr", null, h("th", { scope: "row" }, "fraude attendue"), h("td.hit", null, String(f.tp)), h("td", null, String(f.fn))),
      h("tr", null, h("th", { scope: "row" }, "pas de fraude"), h("td", null, String(f.fp)), h("td.hit", null, String(f.tn)))));
  const perClaim = h("div.table-box", null, h("table.t", { style: { minWidth: "640px" } },
    h("thead", null, h("tr", null, ["Dossier", "Attendu", "Obtenu", "Score", "OK"].map((x) => h("th", { scope: "col" }, x)))),
    h("tbody", null, m.per_claim.map((r) => h("tr", { style: { cursor: "default" } },
      h("th", { scope: "row" }, h("span.mono.small", null, r.claim_id)), h("td.small", null, r.expected), h("td.small", null, r.got),
      h("td.small", null, num2(r.fraud_score)), h("td", null, r.ok ? h("span", { style: { color: "var(--ok)" } }, "oui") : h("strong", { style: { color: "var(--bad)" } }, "non")))))));

  const deg = m.degraded_modes || {};
  const DEG = { no_vision_model: "le modèle de vision", photos_removed: "les photos", documents_removed: "les documents" };
  const degT = h("table.m", null,
    h("thead", null, h("tr", null, ["si on retire…", "plantages", "payés automatiquement", "envoyés à un humain"].map((x, i) => h("th", { scope: "col", style: i ? null : { textAlign: "left" } }, x)))),
    h("tbody", null, Object.entries(deg).map(([k, v]) => h("tr", null, h("th", { scope: "row" }, DEG[k] || k), h("td", null, String(v.crashes)),
      h("td", null, String(v.covered_automatically)), h("td", null, String((v.routes.human_review || 0) + (v.routes.fraud_review || 0)))))));
  const ext = m.extraction_exact_match;

  fill(root, kpis,
    fold("Orientation et fraude", `${pct(m.route_accuracy)} bien orientés · fraude : précision ${pct(f.precision)}, rappel ${pct(f.recall)}`,
      h("div.stack", { style: { gap: "20px" } }, h("div.two", null,
        h("div.stack", { style: { gap: "8px" } }, h("span.small.muted", null, "Lignes : orientation attendue · colonnes : décision de VeriClaim"), routeT),
        h("div.stack", { style: { gap: "8px" } }, h("span.small.muted", null, "Fraude, seuil " + num2(f.threshold)), fraudT)), perClaim)),
    visionSection(),
    fold("Robustesse et performance", `${Object.values(deg).reduce((a, v) => a + v.crashes, 0)} plantage · ${String(m.latency_ms.mean).replace(".", ",")} ms par dossier`,
      h("div.stack", { style: { gap: "16px" } }, degT,
        h("dl.facts", null,
          fact("Temps par dossier (moyen / p95)", `${String(m.latency_ms.mean).replace(".", ",")} ms / ${String(m.latency_ms.p95).replace(".", ",")} ms`),
          fact("Montant et date du devis lus", `${ext.quote_amount.correct} / ${ext.quote_amount.total} et ${ext.quote_date.correct} / ${ext.quote_date.total}`),
          fact("Erreurs de schéma", String(m.schema_errors)),
          fact("Coût par dossier", `${m.cost_per_claim_eur} € (tout tourne en local)`)))));
}
const kpi = (label, value, note, color) => h("div.kpi", null, h("div.small.muted", null, label), h("div.v", color ? { style: { color } } : null, value), h("div.tiny.faint", { style: { marginTop: "2px" } }, note));
const fact = (k, v) => h("div", null, h("dt", null, k), h("dd", null, v));
function visionSection() {
  return fold("Modèle de vision", `mAP50 masques ${VISION.mask.toFixed(3).replace(".", ",")} · boîtes ${VISION.box.toFixed(3).replace(".", ",")} · 2 322 images jamais vues`,
    h("div.stack", { style: { gap: "10px" } },
      VISION.classes.map(([n, v]) => h("div.bar", null, h("span.lbl", null, n),
        h("div.track", null, h("div.fill", { style: { width: v * 100 + "%", background: v < 0.4 ? "var(--fraud)" : "var(--accent)" } })),
        h("span.val", null, v.toFixed(3).replace(".", ",")))),
      h("p.small.muted", { style: { margin: "4px 0 0" } }, "YOLO11x-seg, 640 px, entraîné sur VehiDE. Essayé et écarté : version 1024 px (0,477, 2,8 fois plus lente), images agrandies sans réentraînement, augmentation au test.")));
}

// ---------------------------------------------------------------- boot

const PAGES = { queue: pageQueue, claim: pageClaim, submit: pageSubmit, metrics: pageMetrics };
document.addEventListener("DOMContentLoaded", () => {
  headerStatus();
  const page = document.body.dataset.page;
  if (PAGES[page]) PAGES[page]();
});
