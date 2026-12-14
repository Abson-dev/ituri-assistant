// Browser client of the Ituri assistant, ported from wfp-chad-data-assistant. Text from the model and the data goes
// through textContent only: nothing it says runs as HTML.
(function () {
  const $ = (id) => document.getElementById(id);
  const EXAMPLES = [
    ["Zones les plus touchées", "Quelles zones de santé ont été les plus touchées par les infections respiratoires aiguës sur les quatre dernières semaines ?"],
    ["Situation de la semaine", "Quelle est la situation épidémiologique de la dernière semaine : maladies, alertes et zones absentes ?"],
    ["Suivre une maladie", "Comment ont évolué les cas de rougeole dans la province depuis le début de l'année ?"],
    ["Qualité des données", "Quelles zones ont mal rapporté ces quatre dernières semaines, et y a-t-il des ruptures de confirmation du paludisme ?"],
  ];
  // chats: the account's chat list from the server; current: the open chat {id, title, turns}.
  let chats = [], current = null, running = false, limits = {}, threshold = null;
  function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined) e.textContent = text; return e; }

  // Small safe renderer: headings, lists, tables, bold and inline code, built as DOM nodes.
  function inline(parent, text) {
    text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g).forEach((p) => {
      if (p.startsWith("**") && p.endsWith("**") && p.length > 4) parent.append(el("strong", "", p.slice(2, -2)));
      else if (p.startsWith("`") && p.endsWith("`") && p.length > 2) parent.append(el("code", "", p.slice(1, -1)));
      else if (p) parent.append(document.createTextNode(p));
    });
  }
  function markdown(container, text) {
    const lines = text.split(/\r?\n/);
    for (let i = 0; i < lines.length;) {
      const l = lines[i];
      if (!l.trim()) { i++; continue; }
      if (/^\|.*\|\s*$/.test(l) && /^\|[\s:|-]+\|\s*$/.test(lines[i + 1] || "")) {
        const cells = (s) => s.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
        const t = el("table", "md"), head = t.createTHead().insertRow();
        cells(l).forEach((c) => { const th = el("th"); inline(th, c); head.append(th); });
        const body = t.createTBody();
        for (i += 2; i < lines.length && /^\|.*\|\s*$/.test(lines[i]); i++) { const r = body.insertRow(); cells(lines[i]).forEach((c) => inline(r.insertCell(), c)); }
        container.append(t); continue;
      }
      const h = l.match(/^(#{1,4})\s+(.*)/);
      if (h) { const e = el("h4"); inline(e, h[2]); container.append(e); i++; continue; }
      if (/^\s*([-*]|\d+\.)\s+/.test(l)) {
        const list = el(/^\s*\d/.test(l) ? "ol" : "ul");
        for (; i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i]); i++) { const li = el("li"); inline(li, lines[i].replace(/^\s*([-*]|\d+\.)\s+/, "")); list.append(li); }
        container.append(list); continue;
      }
      // The closing sources line (file, fingerprint, result id) is for checking, not reading: set apart, in small type.
      const p = el("p", /^Sources?\s*:/.test(l) ? "answer-sources" : "");
      inline(p, l);
      container.append(p); i++;
    }
  }

  function fmt(v) {
    if (v === null || v === undefined) return "n/d";
    if (typeof v === "number") return Number.isInteger(v) ? v.toLocaleString("fr-FR") : v.toLocaleString("fr-FR", { maximumFractionDigits: 1 });
    if (typeof v === "boolean") return v ? "oui" : "non";
    if (Array.isArray(v)) return v.map(fmt).join(" / ");
    return String(v);
  }
  function csvCell(v) {
    let s = v === null || v === undefined ? "" : String(v);
    if (/^[=+\-@\t\r]/.test(s) && typeof v !== "number") s = "'" + s; // a text cell cannot run as a spreadsheet formula
    return /[",\n]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
  }
  function download(name, text, type) {
    const a = el("a");
    a.href = URL.createObjectURL(new Blob(["﻿" + text], { type }));
    a.download = name;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  function table(pub) {
    const box = el("div", "result-table");
    const bar = el("div", "table-bar");
    const filter = el("input");
    filter.type = "search"; filter.placeholder = "Filtrer les lignes"; filter.setAttribute("aria-label", "Filtrer les lignes");
    const count = el("span", "muted");
    const csv = el("button", "small", "Télécharger le CSV");
    csv.type = "button";
    bar.append(filter, count, csv);
    const wrap = el("div", "table-wrap"), t = el("table", "data");
    const head = t.createTHead().insertRow(), body = t.createTBody();
    let shown = pub.rows.slice(), sortBy = null, up = true;
    pub.columns.forEach((c) => {
      const th = el("th");
      const b = el("button", "sort", c.replace(/_/g, " "));
      b.type = "button";
      b.onclick = () => { up = sortBy === c ? !up : true; sortBy = c; paint(); };
      th.append(b); head.append(th);
    });
    function paint() {
      const q = filter.value.trim().toLowerCase();
      shown = pub.rows.filter((r) => !q || pub.columns.some((c) => String(r[c] ?? "").toLowerCase().includes(q)));
      if (sortBy) shown.sort((a, b) => { const x = a[sortBy], y = b[sortBy]; if (x === y) return 0; if (x === null || x === undefined) return 1; if (y === null || y === undefined) return -1; return (x > y ? 1 : -1) * (up ? 1 : -1); });
      body.textContent = "";
      shown.forEach((r) => {
        const tr = body.insertRow();
        pub.columns.forEach((c) => { const td = tr.insertCell(); td.textContent = fmt(r[c]); td.title = fmt(r[c]); if (typeof r[c] === "number") td.className = "num"; });
      });
      count.textContent = `${shown.length} lignes sur ${pub.rows.length}`;
    }
    filter.oninput = paint;
    csv.onclick = () => download(`Ituri_${pub.result_id}.csv`, [pub.columns.join(",")].concat(shown.map((r) => pub.columns.map((c) => csvCell(r[c])).join(","))).join("\n"), "text/csv");
    paint();
    wrap.append(t); box.append(bar, wrap);
    return box;
  }

  function sources(entry) {
    const d = el("details", "sources");
    d.append(el("summary", "", `Sources et appels d'outils (${(entry.tool_calls || []).length})`));
    const ol = el("ol");
    (entry.tool_calls || []).forEach((c) => {
      const li = el("li");
      li.append(el("code", "", c.tool), document.createTextNode(" " + Object.entries(c.args || {}).map(([k, v]) => `${k}=${v}`).join(", ")));
      ol.append(li);
    });
    d.append(ol);
    return d;
  }

  // The engine's check of the answer's figures and of the direction of the changes it states (verifier in ituri.py).
  function verification(entry) {
    const v = entry.verification;
    if (!v || v.chiffres_controles === undefined) return null;
    const skipped = v.chiffres_non_controles ? ` ${v.chiffres_non_controles} non contrôlé(s) (entiers de 0 à 12 sans unité, années).` : "";
    const unit = v.chiffres_unite_non_controlee ? ` Unité non contrôlée pour ${v.chiffres_unite_non_controlee} chiffre(s) trouvé(s) sans unité écrite.` : "";
    const corrected = v.corrige ? " La réponse a été réécrite une fois après que le contrôle a trouvé un sens contredit par les chiffres." : "";
    const mismatch = v.direction_mismatch || [];
    // Figures found only in the passages of the documents: figures of the documents, shown apart, never as checked data.
    const nDocs = v.chiffres_depuis_documents || 0;
    const fromDocs = (v.depuis_documents || []).length ? ` Chiffres tirés des documents cités, pas des tables (non vérifiés comme chiffres des données) : ${v.depuis_documents.join(", ")}.` : "";
    const unattributed = v.documents_sans_attribution || [], mixed = v.documents_et_tables_meme_phrase || [];
    if (!(v.non_verifies || []).length && !(v.repris_de_la_question_non_verifies || []).length && !mismatch.length && !unattributed.length && !mixed.length) {
      const found = !v.chiffres_controles ? "Aucun chiffre à contrôler dans cette réponse."
        : nDocs ? `Les ${v.chiffres_controles - nDocs} chiffre(s) contrôlé(s) des tables sont trouvés dans les résultats des outils.`
        : `Les ${v.chiffres_controles} chiffre(s) contrôlé(s) de cette réponse sont trouvés dans les résultats des outils.`;
      return el("p", "grounding ok", found + fromDocs + skipped + unit + corrected);
    }
    const box = el("div", "grounding warn");
    box.title = "L'assistant doit tirer chaque chiffre de ses outils, et énoncer les changements dans le sens de leurs chiffres.";
    const parts = [];
    if ((v.non_verifies || []).length) parts.push(`Non trouvés dans les résultats des outils, à vérifier avant usage : ${v.non_verifies.join(", ")}.`);
    if ((v.repris_de_la_question_non_verifies || []).length) parts.push(`Repris de la question, non vérifiés : ${v.repris_de_la_question_non_verifies.join(", ")}.`);
    box.append(el("p", "", (parts.join(" ") || `${v.chiffres_controles} chiffre(s) contrôlé(s).`) + fromDocs + skipped + unit + corrected));
    if (mismatch.length || unattributed.length || mixed.length) {
      const ul = el("ul");
      mismatch.forEach((d) => ul.append(el("li", "", `Sens contredit par les chiffres : la réponse dit ${d.sens_ecrit}, mais ils vont de ${d.de} à ${d.a} (« ${d.phrase} »).`)));
      unattributed.forEach((s) => ul.append(el("li", "", `Chiffre d'un document sans attribution (organisation, année, page) : « ${s} »`)));
      mixed.forEach((s) => ul.append(el("li", "", `Chiffres d'un document et des tables dans la même phrase, à séparer sans les combiner : « ${s} »`)));
      box.append(ul);
    }
    return box;
  }

  // What produced an answer or a table (provenance of the engine): data mode, export, assistant, model, weeks.
  function provenanceParts(p) {
    const parts = [], e = p.export || {}, a = p.assistant || {};
    if (p.donnees) parts.push(p.donnees === "synthetiques" ? "Données synthétiques" : p.donnees === "reelles" ? "Données réelles" : "Aucune donnée");
    const exp = [e.date ? `export du ${String(e.date).slice(0, 10)}` : "", e.revision !== undefined ? `révision ${e.revision}` : "",
      e.commit_pipeline ? `pipeline ${String(e.commit_pipeline).slice(0, 7)}` : "", e.semaines ? `${e.semaines}` : ""].filter(Boolean);
    if (exp.length) parts.push("Export : " + exp.join(", "));
    const agent = [a.version ? `version ${a.version}` : "", a.commit ? `commit ${String(a.commit).slice(0, 7)}` : ""].filter(Boolean);
    if (agent.length) parts.push("Assistant : " + agent.join(", "));
    if (p.modele) parts.push(`Modèle : ${p.modele}`);
    if ((p.periodes || []).length) parts.push(p.periodes.join(" ; "));
    const d = p.index_documents;
    if (d && d.construit_le) parts.push(`Documents : index du ${String(d.construit_le).slice(0, 10)}, ${d.documents} documents, manifeste ${String(d.empreinte_manifeste || "").slice(0, 12)}`);
    else if (d && d.etat === "absent") parts.push("Documents : index absent");
    return parts;
  }
  function answerProvenance(entry) {
    const parts = entry.provenance ? provenanceParts(entry.provenance) : [];
    if (!parts.length) return null;
    const p = el("p", "provenance");
    p.append(el("strong", "", "Provenance. "), document.createTextNode(parts.join(" · ") + "."));
    return p;
  }
  function tableProvenance(pub) {
    const s = pub.source;
    if (!s) return null;
    const box = el("div", "provenance");
    const args = Object.entries(s.args || {}).map(([k, v]) => `${k}=${v}`).join(", ");
    const head = el("p");
    head.append(el("strong", "", "Source. "), el("code", "", s.tool), document.createTextNode(`${args ? ` (${args})` : ""}, ${s.file}, empreinte `),
      el("code", "", s.sha256), document.createTextNode(`, ${pub.result_id}. ${provenanceParts(s.provenance || {}).join(" · ")}.`));
    box.append(head);
    return box;
  }

  // The reference documents the answer cites (ituri_agent/tools.py cited_documents): title, organisation, year, pages and
  // a link to the source. Only http(s) links; the PDFs themselves are not served by this app.
  function documentsCited(entry) {
    const list = entry.documents || [];
    if (!list.length) return null;
    const box = el("div", "documents");
    box.append(el("p", "documents-title", "Documents cités"));
    const ul = el("ul");
    list.forEach((d) => {
      const li = el("li");
      if (/^https?:\/\//.test(d.url || "")) {
        const a = el("a", "", d.titre || d.id);
        a.href = d.url; a.target = "_blank"; a.rel = "noopener noreferrer";
        li.append(a);
      } else li.append(el("span", "", d.titre || d.id));
      const pages = (d.pages || []).length ? `, p. ${d.pages.join(", ")}` : "";
      li.append(document.createTextNode(` · ${[d.organisation, d.annee].filter(Boolean).join(", ")}${pages} [${d.id}]`));
      ul.append(li);
    });
    box.append(ul);
    return box;
  }

  // The cautions of all the tool results of the question (ituri_agent/tools.py), from the server: shown whatever the
  // model wrote and whether or not it published a table.
  function cautions(entry) {
    const list = entry.caveats || [];
    if (!list.length) return null;
    const box = el("div", "cautions");
    box.setAttribute("role", "note");
    box.append(el("p", "cautions-title", "À lire avec prudence (tiré des résultats des outils, quoi que dise la réponse)"));
    const ul = el("ul");
    list.forEach((c) => ul.append(el("li", "", c)));
    box.append(ul);
    return box;
  }

  // Everything behind an answer, to audit or rebuild it: question, answer, tool calls and what they returned, model and export.
  function traceButton(entry) {
    const b = el("button", "trace", "Télécharger la trace (JSON)");
    b.type = "button";
    b.onclick = () => download(`Ituri_trace_${new Date().toISOString().slice(0, 19).replace(/[:T]/g, "")}.json`,
      JSON.stringify({ question: entry.question, answer: entry.text, verification: entry.verification, caveats: entry.caveats || [], provenance: entry.provenance, documents: entry.documents || [],
        tool_calls: entry.tool_calls, tool_outputs: entry.tool_outputs, published: entry.published }, null, 2), "application/json");
    return b;
  }

  // An opinion on the answer: kept with the account on the server, to find weak answers and new evaluation questions.
  function feedbackBox(entry, index) {
    const box = el("div", "feedback");
    if (entry.feedback) { box.append(el("span", "muted", "Merci : votre avis est enregistré.")); return box; }
    if (!current || !current.id) return box;
    box.append(el("span", "", "Cette réponse vous a-t-elle été utile ?"));
    const comment = el("textarea");
    comment.rows = 2; comment.maxLength = 1000; comment.hidden = true;
    comment.placeholder = "Facultatif : qu'est-ce qui est faux ou manque ?";
    const send = el("button", "small", "Envoyer");
    send.type = "button"; send.hidden = true;
    let rating = null;
    const choose = (r, b) => {
      rating = r;
      box.querySelectorAll(".rate").forEach((x) => x.classList.toggle("on", x === b));
      comment.hidden = false; send.hidden = false; comment.focus();
    };
    [["up", "👍 Oui"], ["down", "👎 Non"]].forEach(([r, label]) => {
      const b = el("button", "rate", label);
      b.type = "button"; b.setAttribute("aria-label", r === "up" ? "Utile" : "Pas utile");
      b.onclick = () => choose(r, b);
      box.append(b);
    });
    send.onclick = async () => {
      send.disabled = true;
      const body = { chat_id: current.id, turn: index, rating, comment: comment.value.trim() };
      const res = await fetch("/api/feedback", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).catch(() => null);
      if (res && res.ok) { entry.feedback = rating; box.replaceWith(feedbackBox(entry, index)); }
      else { send.disabled = false; box.append(el("span", "error", " Non enregistré, réessayez.")); }
    };
    box.append(comment, send);
    return box;
  }

  function renderTurn(entry, index) {
    const turn = el("article", "turn");
    turn.append(el("div", "q", entry.question));
    if (entry.example) turn.append(el("p", "example-tag", "Exemple · écrit par le serveur à partir des tables, sans modèle"));
    const a = el("div", "a");
    if (entry.error) a.append(el("p", "error", entry.error));
    else {
      const text = el("div", "answer-text");
      if (entry.text) markdown(text, entry.text);
      else text.append(el("p", "muted no-text", "Pas de réponse écrite du modèle."));
      a.append(text);
      const pub = entry.published;
      if (pub) {
        const r = el("div", "result");
        r.append(el("h3", "", pub.title));
        if (pub.chart) {
          const c = el("div", "chart");
          r.append(c);
          requestAnimationFrame(() => window.ituriChart.draw(c, pub).catch(() => c.replaceWith(el("p", "error", "Le graphique n'a pas pu être dessiné ; le tableau ci-dessous donne les chiffres."))));
        }
        if (pub.note) r.append(el("p", "note", pub.note));
        r.append(table(pub));
        if (pub.columns.some((c) => /_cellules_masquees$/.test(c))) {
          r.append(el("p", "ranges-note", "Décès vides : total qui inclut des semaines aux décès masqués, donné entre les colonnes _min et _max."));
        }
        const tp = tableProvenance(pub);
        if (tp) r.append(tp);
        a.append(r);
      }
      const docs = documentsCited(entry);
      if (docs) a.append(docs);
      const k = cautions(entry);
      if (k) a.append(k);
      const g = verification(entry);
      if (g) a.append(g);
      const prov = answerProvenance(entry);
      if (prov) a.append(prov);
      a.append(sources(entry));
      if (entry.tool_calls && entry.tool_calls.length) a.append(traceButton(entry));
      a.append(feedbackBox(entry, index));
    }
    turn.append(a);
    return turn;
  }

  function paintSidebar() {
    const ul = $("history");
    ul.textContent = "";
    chats.forEach((c) => {
      const li = el("li"), b = el("button", current && c.id === current.id ? "active" : "", c.title);
      b.type = "button";
      b.onclick = () => openChat(c.id);
      const del = el("button", "delete", "×");
      del.type = "button"; del.title = "Supprimer cette conversation"; del.setAttribute("aria-label", `Supprimer la conversation ${c.title}`);
      del.onclick = () => deleteChat(c);
      li.append(b, del); ul.append(li);
    });
    const n = current ? current.turns.reduce((s, t) => s + (t.tool_calls || []).length, 0) : 0;
    $("tool-count").textContent = n;
    $("tool-note").textContent = n ? "Dans cette conversation" : "Aucun dans cette conversation";
  }
  function paintAll() {
    $("info").hidden = true;
    $("thread").hidden = false;
    const thread = $("thread");
    thread.textContent = "";
    $("welcome").hidden = !!(current && current.turns.length);
    if (current) current.turns.forEach((t, i) => thread.append(renderTurn(t, i)));
    paintSidebar();
    thread.lastElementChild && thread.lastElementChild.scrollIntoView({ block: "start" });
  }

  // The chats are kept with the account on the server; the browser keeps nothing.
  async function api(path, options) {
    const res = await fetch(path, options);
    if (res.status === 401) { boot(); throw new Error("Votre session a pris fin : reconnectez-vous."); }
    const j = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(j.detail || `Le serveur a répondu ${res.status}.`);
    return j;
  }
  async function loadChats() { chats = await api("/api/chats").catch(() => []); paintSidebar(); }
  async function openChat(id) {
    if (running) return;
    try { current = await api(`/api/chats/${encodeURIComponent(id)}`); } catch (e) { current = null; }
    paintAll();
  }
  async function deleteChat(c) {
    if (running || !window.confirm(`Supprimer la conversation « ${c.title} » ?`)) return;
    await api(`/api/chats/${encodeURIComponent(c.id)}`, { method: "DELETE" }).catch(() => null);
    if (current && current.id === c.id) current = null;
    await loadChats();
    paintAll();
  }

  async function ask(question) {
    if (running) return;
    if (!current) current = { id: null, title: question.slice(0, 60), turns: [] };
    running = true;
    $("send").disabled = true;
    $("welcome").hidden = true; $("info").hidden = true; $("thread").hidden = false;
    const live = el("article", "turn");
    live.append(el("div", "q", question));
    const steps = el("ol", "steps");
    const wait = el("p", "working", "Recherche en cours…");
    live.append(wait, steps);
    $("thread").append(live);
    live.scrollIntoView({ block: "start" });
    const entry = { question, tool_calls: [] };
    let answered = false;
    try {
      const res = await fetch("/api/chat/stream", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ question, chat_id: current.id }) });
      if (res.status === 401) { boot(); throw new Error("Votre session a pris fin : reconnectez-vous."); }
      if (!res.ok) { const j = await res.json().catch(() => ({})); throw new Error(j.detail || `Le serveur a répondu ${res.status}.`); }
      const reader = res.body.getReader(), dec = new TextDecoder();
      let buf = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let cut;
        while ((cut = buf.indexOf("\n\n")) >= 0) {
          const line = buf.slice(0, cut); buf = buf.slice(cut + 2);
          if (!line.startsWith("data: ")) continue;
          const ev = JSON.parse(line.slice(6));
          if (ev.type === "tool") { steps.append(el("li", "", `${ev.tool} ${Object.values(ev.args || {}).join(" · ")}`)); $("tool-count").textContent = Number($("tool-count").textContent) + 1; }
          if (ev.type === "answer") { const { type, chat_id, ...turn } = ev; Object.assign(entry, turn); current.id = chat_id; answered = true; }
          if (ev.type === "error") { entry.error = ev.message; current.id = ev.chat_id; }
        }
      }
      // An answer that arrived with no text still has its table and its cautions: only a missing answer is an error.
      if (!answered && !entry.error) entry.error = "La connexion s'est fermée avant la réponse.";
    } catch (e) {
      entry.error = e.message;
    }
    current.turns.push(entry);
    refreshUsage();
    running = false;
    $("send").disabled = false;
    live.remove();
    $("thread").append(renderTurn(entry, current.turns.length - 1));
    await loadChats();
    $("thread").lastElementChild.scrollIntoView({ block: "start" });
  }

  function showUsage(u) {
    if (!u) return;
    const left = Math.max(0, u.per_day - u.today);
    $("usage").textContent = `Questions aujourd'hui : ${u.today} sur ${u.per_day}` + (left ? "" : " · limite atteinte, l'exemple reste disponible");
  }
  function refreshUsage() { fetch("/api/status").then((r) => r.json()).then((s) => showUsage(s.usage)).catch(() => {}); }

  // The fixed example: a new chat holding one answer written by the server, at no cost.
  async function showExample() {
    if (running) return;
    running = true;
    try {
      const j = await api("/api/example", { method: "POST" });
      current = { id: j.chat_id, title: "Exemple", turns: [j.turn] };
      await loadChats();
    } catch (e) {
      current = { id: null, title: "Exemple", turns: [{ question: "Exemple", error: e.message, tool_calls: [] }] };
    }
    running = false;
    paintAll();
  }

  function mdTable(rows, cols, names) {
    const t = el("table", "md"), head = t.createTHead().insertRow();
    cols.forEach((c) => head.append(el("th", "", names[c] || c)));
    const tb = t.createTBody();
    rows.forEach((r) => { const tr = tb.insertRow(); cols.forEach((c) => { tr.insertCell().textContent = fmt(r[c]); }); });
    const wrap = el("div", "table-wrap");
    wrap.append(t);
    return wrap;
  }

  // "Comment ça marche" and "Zones et données", filled from /api/about.
  async function showInfo(kind) {
    const body = $("info-body");
    body.textContent = "";
    $("welcome").hidden = true; $("thread").hidden = true; $("info").hidden = false;
    const about = await api("/api/about").catch(() => ({}));
    const data = about.data || {}, lim = about.limits || {}, mask = about.masking || {};
    if (kind === "how") {
      body.append($("how-it-works").content.cloneNode(true));
      body.querySelectorAll("[data-fill]").forEach((n) => {
        const k = n.dataset.fill, v = k === "masking_threshold" ? mask.threshold : lim[k];
        if (v !== undefined && v !== null) n.textContent = String(v);
      });
      return;
    }
    body.append(el("h2", "", "Zones et données"));
    const cat = about.catalogue || {};
    if (!about.data) body.append(el("p", "error", about.no_export || "Export introuvable."));
    else if (data.refused) body.append(el("p", "error", data.refused));
    else {
      const e = data.export || {};
      body.append(el("p", "", `Export ${data.file} (empreinte ${data.sha256}) : ${data.zones} zones de santé, ${data.diseases} maladies suivies, `
        + `semaines S1 à S${data.last_week} (du ${data.first_day} au ${data.last_day}). Export du ${String(e.date || "inconnue").slice(0, 10)}, `
        + `révision ${e.revision ?? "inconnue"}, commit du pipeline ${String(e.commit_pipeline || "inconnu").slice(0, 7)}.`));
      if (data.synthetic) body.append(el("p", "error", "DONNÉES SYNTHÉTIQUES : aucune valeur n'est réelle."));
      else body.append(el("p", "error", "DONNÉES RÉELLES : réponses à vérifier par une personne, à ne pas diffuser sans validation."));
    }
    const agent = about.agent || {};
    body.append(el("p", "muted", `Assistant version ${agent.version || "inconnue"}, commit ${String(agent.commit || "inconnu").slice(0, 7)}. `
      + "Chaque réponse et chaque tableau publié donnent cette provenance."));
    if ((cat.zones || []).length) {
      body.append(el("h3", "", "Zones de santé"));
      body.append(mdTable(cat.zones, ["code", "nom", "population"], { code: "Code", nom: "Zone de santé", population: "Population" }));
    }
    if ((cat.maladies || []).length) {
      body.append(el("h3", "", "Maladies suivies"));
      body.append(mdTable(cat.maladies, ["code", "nom", "lignes_dans_la_base"], { code: "Code", nom: "Maladie", lignes_dans_la_base: "Lignes dans la base" }));
      body.append(el("p", "muted", "Une maladie sans ligne dans la base est suivie, mais n'a aucune notification dans l'export. « Paludisme » seul est ambigu : suspect ou confirmé."
        + (cat.semaine_declaration_ebola ? ` Semaine de déclaration de l'épidémie d'Ebola : S${cat.semaine_declaration_ebola}. Les cas confirmés d'Ebola ne sont pas dans ces tables.` : "")));
    }
    body.append(el("h3", "", "Ce qui est masqué, et pourquoi"));
    const ul = el("ul");
    [`Décès : une semaine avec 1 à ${(mask.threshold || 5) - 1} décès dans une zone de santé est donnée sans sa valeur (moins de ${mask.threshold || 5}), pour protéger les personnes. Un total qui inclut de telles valeurs (province, période, classement) est donné en fourchette, jamais en valeur exacte. Règle provisoire (version ${mask.rule_version || "?"}), à valider avec les propriétaires des données. Les cas ne sont pas masqués.`,
      "Colonnes : l'outil ne lit une table que si ses colonnes sont exactement celles de la liste autorisée ; aucune colonne ne peut identifier une personne.",
      "Conflits : seuls les totaux de cas en conflit sont transmis ; tout autre texte du champ d'origine est retiré.",
      "Données réelles : utilisées seulement avec un accord écrit valide sur ce poste, qui autorise le fournisseur du modèle.",
      "Documents de référence : des guides et rapports publics (OMS, OCHA, MSF...) donnent le contexte, les définitions et les seuils. Leurs chiffres sont attribués à leur source, jamais mêlés aux chiffres des tables, et ne complètent jamais une valeur masquée. Les documents restent sur ce poste et ne sont pas redistribués."].forEach((t) => ul.append(el("li", "", t)));
    body.append(ul);
    body.append(el("h3", "", "Les outils de l'assistant"));
    const tl = el("ul");
    (about.tools || []).forEach((t) => { const li = el("li"); li.append(el("code", "", t.name), document.createTextNode(" " + t.does)); tl.append(li); });
    body.append(tl);
    body.append(el("h3", "", "Limites"));
    body.append(el("p", "", `Au plus ${lim.max_tool_rounds} tours d'outils et ${lim.seconds_per_question} secondes par question, ${lim.questions_per_day_per_user} questions par jour et par compte, ${lim.max_rows_shown} lignes par tableau publié.`));
  }

  function open(kind) {
    if (kind === "example") showExample(); else showInfo(kind);
  }

  function show(id) { ["lock", "change", "app"].forEach((x) => { $(x).hidden = x !== id; }); }

  // The password form: required while the password is temporary, optional from the side bar.
  function askNewPassword(required) {
    show("change");
    $("change-why").textContent = required ? "Votre mot de passe est temporaire : choisissez le vôtre pour continuer." : "Changez votre mot de passe. Vos autres sessions seront fermées.";
    $("change-cancel").hidden = required;
    $("pw-rule").textContent = `Au moins ${limits.password_min_chars || 10} caractères, variés, sans votre adresse.`;
    ["pw-current", "pw-new", "pw-again"].forEach((x) => { $(x).value = ""; });
    $("change-error").textContent = "";
    $("pw-current").focus();
  }

  function start(status) {
    show("app");
    limits = status.limits || limits;
    // Name and email on two lines: a long address is cut at the end of its own line, not the name.
    $("who").replaceChildren(el("span", "who-name", status.user.name), el("span", "who-email", status.user.email));
    const banner = $("banner");
    const notes = [];
    const data = status.data;
    if (data && data.refused) notes.push(data.refused);
    else if (data && data.synthetic) notes.push("DONNÉES SYNTHÉTIQUES : aucune valeur n'est réelle.");
    else if (data) notes.push("DONNÉES RÉELLES : réponses à vérifier par une personne, à ne pas diffuser sans validation.");
    if (!data) notes.push(status.no_export || "Export introuvable.");
    if (!status.has_api_key) notes.push("Aucune clé d'API n'est définie (ANTHROPIC_API_KEY) : l'assistant ne peut pas encore répondre. L'exemple et les pages d'aide fonctionnent.");
    banner.textContent = notes.join(" "); banner.hidden = !notes.length;
    if (data && !data.refused) {
      threshold = data.masking_threshold;
      $("kicker").textContent = `${data.zones} zones de santé · ${data.diseases} maladies · semaines S1 à S${data.last_week}`;
      document.querySelectorAll("#welcome [data-fill=masking_threshold]").forEach((n) => { n.textContent = String(threshold); });
    }
    const box = $("examples");
    box.textContent = "";
    EXAMPLES.forEach(([title, q], i) => {
      const b = el("button", "example");
      b.type = "button";
      // The card shows the question it sends: a click asks it at once.
      const words = el("span", "example-words");
      words.append(el("span", "example-title", title), el("span", "example-q", q));
      b.append(el("span", "num", String(i + 1).padStart(2, "0")), words);
      b.onclick = () => { $("question").value = q; ask(q); $("question").value = ""; };
      box.append(b);
    });
    showUsage(status.usage);
    current = null;
    paintAll();
    loadChats();
  }

  document.querySelectorAll("[data-open]").forEach((b) => { b.onclick = () => open(b.dataset.open); });
  $("info-back").onclick = () => paintAll();
  $("ask").addEventListener("submit", (e) => { e.preventDefault(); const q = $("question").value.trim(); if (q) { $("question").value = ""; ask(q); } });
  $("question").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("ask").requestSubmit(); } });
  $("new-chat").onclick = () => { if (!running) { current = null; paintAll(); $("question").focus(); } };
  $("lock").addEventListener("submit", async (e) => {
    e.preventDefault();
    const res = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: $("email").value, password: $("password").value }) });
    $("password").value = "";
    if (res.ok) { $("lock-error").textContent = ""; boot(); }
    else { const j = await res.json().catch(() => ({})); $("lock-error").textContent = j.detail || "Connexion impossible."; }
  });
  $("change").addEventListener("submit", async (e) => {
    e.preventDefault();
    if ($("pw-new").value !== $("pw-again").value) { $("change-error").textContent = "Les deux nouveaux mots de passe diffèrent."; return; }
    const res = await fetch("/api/password", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ current: $("pw-current").value, new: $("pw-new").value }) });
    const j = await res.json().catch(() => ({}));
    if (res.ok) { ["pw-current", "pw-new", "pw-again"].forEach((x) => { $(x).value = ""; }); boot(); }
    else $("change-error").textContent = j.detail || "Le mot de passe n'a pas pu être changé.";
  });
  $("change-open").onclick = () => askNewPassword(false);
  $("change-cancel").onclick = () => show("app");
  $("sign-out").onclick = async () => {
    await fetch("/api/logout", { method: "POST" }).catch(() => null);
    chats = []; current = null;
    $("thread").textContent = "";
    boot();
  };

  async function boot() {
    const status = await fetch("/api/status").then((r) => r.json()).catch(() => ({ locked: true }));
    if (status.locked) { show("lock"); $("email").focus(); }
    else if (status.user.must_change) askNewPassword(true);
    else start(status);
  }
  boot();
})();
