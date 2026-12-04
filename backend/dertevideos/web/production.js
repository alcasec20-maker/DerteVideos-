/* DerteVideos — autonomous production UI (Phase 2). Shares helpers/state with app.js. */
"use strict";

const PROD_STATUS = { planning: ["info", "planificando"], running: ["info", "en producción"], assembling: ["info", "montaje final"],
  needs_input: ["warn", "necesita tu intervención"], completed: ["ok", "terminado"], failed: ["err", "fallido"], cancelled: ["plan", "cancelado"], paused: ["plan", "en pausa"] };
const TASK_DOT = { done: "ok", skipped: "plan", running: "info", queued: "", pending: "", failed: "err", blocked: "warn", cancelled: "plan" };
const SHOT_ICON = { stock_video: "▶ vídeo", stock_image: "▣ foto", archive_image: "▤ archivo", generated_image: "✦ recreación IA",
  generated_video: "✦ vídeo IA", map: "◎ mapa", timeline: "─ cronología", title: "T título", quote: "❝ cita", text_reveal: "❝ texto" };
const AGENT_ORDER = ["director", "researcher", "scriptwriter", "retention", "cinematographer", "qc", "assets", "generator", "animator", "narrator", "sound", "editor", "delivery"];

function isProdView() { return ["home", "production", "library", "providers"].includes(S.view); }
function prodActive() { return S.view === "production" && S.prod && ["planning", "running", "assembling"].includes(S.prod.production.status); }
function prodTitle() {
  if (S.view === "production" && S.prod) return `<span class="crumb">Producción /</span> ${esc(S.prod.spec?.director?.title || "Nueva producción")}`;
  return { home: "Centro de producción", library: "Biblioteca audiovisual", providers: "Proveedores e integraciones", projects: "Editor avanzado" }[S.view] || "DerteVideos";
}
const fmtEta = (s) => (s == null ? "—" : s > 3600 ? `${Math.floor(s / 3600)} h ${Math.round((s % 3600) / 60)} min` : s > 60 ? `${Math.round(s / 60)} min` : `${s} s`);

async function loadProdView(r) {
  if (r.name === "home") {
    [S.prods, S.budget] = await Promise.all([api("/api/productions"), api("/api/budget")]);
  } else if (r.name === "production") {
    S.prod = await api(`/api/productions/${r.id}`);
  } else if (r.name === "library") {
    const q = S.libQ || "", k = S.libKind || "";
    [S.lib, S.acq, S.projects] = await Promise.all([api(`/api/library?q=${encodeURIComponent(q)}&kind=${k}`), api("/api/acquisitions"), api("/api/projects")]);
  } else if (r.name === "providers") {
    [S.provs, S.budget] = await Promise.all([api("/api/providers"), api("/api/budget")]);
  }
}

function prodView() {
  return { home: prodHome, production: prodDetail, library: libraryView, providers: providersView }[S.view]();
}

/* ------------------------------------------------------------------ home */
function prodHome() {
  const b = S.budget || {};
  const est = S.est;
  const pct = Math.min(100, (b.spent_usd / (b.monthly_budget_usd || 1)) * 100);
  const O = S.popts || (S.popts = { res: "4k", bud: Math.round(b.default_production_budget_usd || 40), burn: false, mode: "autonomous" });
  const sel = (v, cur) => (v === cur ? "selected" : "");
  return `
  <div class="hero card">
    <div class="eyebrow">Una instrucción entra · un documental sale</div>
    <textarea id="pcmd" class="hero-input" placeholder="Crea un documental cinematográfico de 15 minutos sobre la caída del Imperio romano, narrado en español de España, con recreaciones históricas, música épica y resolución 4K.">${esc(S.draft || "")}</textarea>
    <div class="row hero-opts">
      <label class="opt">Resolución <select id="pres"><option value="4k" ${sel("4k", O.res)}>4K · 3840×2160</option><option value="1080p" ${sel("1080p", O.res)}>1080p</option><option value="720p" ${sel("720p", O.res)}>720p (borrador)</option></select></label>
      <label class="opt">Presupuesto <input type="number" id="pbud" min="1" step="1" value="${O.bud}" style="width:90px"> USD</label>
      <label class="opt"><input type="checkbox" id="pburn" ${O.burn ? "checked" : ""}> Subtítulos incrustados</label>
      <label class="opt">Modo <select id="pmode"><option value="autonomous" ${sel("autonomous", O.mode)}>Autónomo</option><option value="manual" ${sel("manual", O.mode)}>Manual</option></select></label>
      <div class="spacer"></div>
      <button class="btn" id="pest">Estimar</button>
      <button class="btn primary big" id="pgo">Iniciar producción</button>
    </div>
    ${est ? `<div class="est">
      <div class="row" style="gap:18px">
        <div><span class="dim">Coste previsto</span><b>${usd(est.estimate.total)}</b></div>
        ${Object.entries(est.estimate.lines).map(([k, v]) => `<div><span class="dim">${esc(k)}</span>${usd(v)}</div>`).join("")}
        <div><span class="dim">Duración</span>${fmtS(est.estimate.duration_s)}</div>
      </div>
      ${est.blockers.length ? `<div class="blockers">${est.blockers.map((x) => `<div class="badge warn">⚠ ${esc(x.message)}</div>`).join("")} <a href="#/providers">Configurar proveedores →</a></div>` :
        `<div class="dim" style="margin-top:8px">Agentes listos · narración: ${esc(est.availability.tts.join(", "))} · fuentes: ${esc(est.availability.sources.join(", "))} · generación: ${esc(est.availability.generators.join(", ") || "ninguna")}</div>`}
    </div>` : ""}
  </div>
  <div class="grid" style="grid-template-columns:minmax(0,1fr) 320px;margin-top:18px">
    <div>
      <h2 class="section-h">Producciones</h2>
      ${(S.prods || []).length ? `<div class="prod-list">${S.prods.map((p) => { const [k, l] = PROD_STATUS[p.status] || ["", p.status];
        return `<a class="card prod-item" href="#/production/${p.id}"><div class="row" style="justify-content:space-between"><b>${esc(p.title || p.command.slice(0, 80))}</b><span class="badge ${k}">${esc(l)}</span></div>
          <div class="muted clamp">${esc(p.command)}</div><div class="dim" style="font-size:12px;margin-top:6px">${ago(p.created_at)} · ${usd(p.spent_usd)} de ${usd(p.budget_usd)}</div></a>`; }).join("")}</div>`
        : `<div class="empty">Escribe una instrucción y pulsa «Iniciar producción». No necesitas aportar vídeos, imágenes, guion ni música.</div>`}
    </div>
    <div class="card">
      <h2>Presupuesto mensual</h2>
      <div class="stat"><b>${usd(b.spent_usd)}</b><span class="muted">de ${usd(b.monthly_budget_usd)} (${Math.round(b.monthly_budget_eur || 0)} €) · ${esc(b.month || "")}</span></div>
      <div class="bar" style="margin:12px 0"><i style="width:${pct}%"></i></div>
      <div class="kvs"><span>Producciones este mes</span><b>${b.productions ?? 0}</b><span>Presupuesto por producción</span><b>${usd(b.default_production_budget_usd)}</b>
        <span>Ahorro por reutilización</span><b>${usd(b.saved_usd)}</b></div>
      <div class="dim" style="font-size:12px;margin-top:10px">Objetivo configurable con DV_MONTHLY_BUDGET_EUR y DV_PRODUCTIONS_PER_MONTH.</div>
    </div>
  </div>`;
}

/* ------------------------------------------------------------------ production detail */
function prodDetail() {
  const o = S.prod, p = o.production, [sk, sl] = PROD_STATUS[p.status] || ["", p.status];
  const d = o.spec?.director || {}, set = o.spec?.settings || {};
  const pct = Math.round(o.progress * 100);
  const agents = Object.fromEntries(o.agents.map((a) => [a.agent, a]));
  return `
  <div class="card prod-head">
    <div class="row" style="justify-content:space-between;align-items:flex-start">
      <div style="min-width:0">
        <div class="eyebrow">${esc(d.logline || "Interpretando la orden…")}</div>
        <div class="muted clamp" style="max-width:820px">${esc(p.command)}</div>
      </div>
      <div class="row">${["running", "assembling", "planning"].includes(p.status) ? `<button class="btn" data-pact="cancel">Cancelar</button>` : ""}
        ${["needs_input", "failed", "cancelled"].includes(p.status) ? `<button class="btn primary" data-pact="resume">Reanudar</button>` : ""}</div>
    </div>
    <div class="bigbar"><i style="width:${pct}%"></i></div>
    <div class="row metrics">
      <div><span class="dim">Estado</span><span class="badge ${sk}">${esc(sl)}</span></div>
      <div><span class="dim">Progreso</span><b>${pct}%</b></div>
      <div><span class="dim">Tiempo restante</span><b>${fmtEta(o.eta_s)}</b></div>
      <div><span class="dim">Coste</span><b>${usd(o.costs.spent_usd)}</b> <span class="dim">/ ${usd(p.budget_usd)}</span></div>
      <div><span class="dim">Previsto</span>${o.estimate ? usd(o.estimate.total) : "—"}</div>
      <div><span class="dim">Formato</span>${esc(set.resolution || "4k")} · ${esc(set.aspect || "16:9")} · ${esc(set.fps || 24)} fps</div>
      <div><span class="dim">Tokens</span>${(o.costs.tokens_in + o.costs.tokens_out).toLocaleString("es-ES")}</div>
      <div><span class="dim">Ahorro biblioteca</span>${usd(o.costs.savings_usd)}</div>
    </div>
  </div>
  ${o.blockers.length && p.status !== "completed" ? `<div class="card blocker-card">
    <h2>${p.status === "failed" ? "La producción se detuvo" : "Se necesita tu intervención"}</h2>
    ${o.blockers.map((b) => `<div class="blk"><span class="badge ${b.kind === "error" ? "err" : "warn"}">${esc({ credentials: "Credenciales", budget: "Presupuesto", rights: "Derechos", error: "Error" }[b.kind] || b.kind)}</span> ${esc(b.message)}</div>`).join("")}
    <div class="row" style="margin-top:12px">
      ${o.blockers.some((b) => b.kind === "credentials") ? `<a class="btn" href="#/providers">Configurar proveedores</a>` : ""}
      ${o.blockers.some((b) => b.kind === "budget") ? `<input type="number" id="newbud" min="1" step="1" value="${Math.ceil(Math.max(p.budget_usd * 1.5, (o.estimate?.total || 0) * 1.2))}" style="width:110px"> <button class="btn" id="setbud">Autorizar presupuesto</button>` : ""}
      <button class="btn primary" data-pact="resume">Reanudar producción</button>
    </div></div>` : ""}
  ${o.delivery ? resultCard(o) : ""}
  <h2 class="section-h">Agentes</h2>
  <div class="agents">${AGENT_ORDER.filter((a) => agents[a] || ["generator", "animator"].includes(a)).map((a) => agentCard(a, agents[a], agents)).join("")}</div>
  <h2 class="section-h">Storyboard · ${o.scenes.length} escenas</h2>
  ${o.scenes.length ? `<div class="scenes">${o.scenes.map(sceneCard).join("")}</div>` : `<div class="empty">El storyboard aparecerá cuando el Director cinematográfico y Control de calidad terminen.</div>`}
  <div class="grid g2" style="margin-top:18px">
    <div class="card"><h2>Coste por agente</h2>${costTable(o.costs.by_agent)}</div>
    <div class="card"><h2>Coste por proveedor</h2>${costTable(o.costs.by_provider)}</div>
  </div>
  ${o.notes.length ? `<div class="card" style="margin-top:16px"><h2>Notas de producción y calidad</h2><ul class="notes">${o.notes.map((n) => `<li><span class="badge ${n.kind === "downgrade" ? "warn" : ""}">${esc(n.kind)}</span>${n.scene ? ` <span class="dim">esc. ${n.scene}</span>` : ""} ${esc(n.message)}</li>`).join("")}</ul></div>` : ""}`;
}

const AGENT_FALLBACK = { generator: "06 Generador IA", animator: "07 Animación y 3D" };
function agentCard(key, a, all) {
  const label = a ? a.label : AGENT_FALLBACK[key];
  let st = "idle", sub = "en espera";
  if (key === "generator" || key === "animator") {
    const as = all.assets;   // generation/animation run inside the asset pipeline per scene
    st = as ? (as.running ? "running" : as.done === as.total ? "done" : "idle") : "idle";
    sub = key === "generator" ? "recreaciones bajo demanda" : "mapas, cronologías, títulos";
  } else if (a) {
    st = a.blocked ? "blocked" : a.failed ? "failed" : a.running ? "running" : a.done === a.total ? "done" : "idle";
    sub = a.running ? (a.stage || "trabajando") : `${a.done}/${a.total} tareas`;
  }
  return `<div class="agent ${st}"><div class="row" style="justify-content:space-between"><b>${esc(label)}</b><span class="pulse"></span></div>
    <div class="muted clamp1">${esc(sub)}</div>${a && a.cost_usd ? `<div class="dim mono">${usd(a.cost_usd)}</div>` : ""}</div>`;
}

function sceneCard(s) {
  const dot = (k, l) => `<span class="sdot ${TASK_DOT[s.status[k]] || ""}" title="${l}: ${esc(s.status[k] || "—")}">${l}</span>`;
  return `<div class="scene"><div class="row" style="justify-content:space-between"><b>${String(s.scene).padStart(2, "0")}</b><span class="dim clamp1" style="max-width:70%">${esc(s.seq_title)}</span></div>
    <div class="narr">${esc(s.narration.length > 180 ? s.narration.slice(0, 178) + "…" : s.narration)}</div>
    <div class="chips">${s.shots.map((x) => `<span class="chip-s" title="${esc(x.description)}">${esc(SHOT_ICON[x.visual_type] || x.visual_type)}</span>`).join("")}</div>
    <div class="row" style="justify-content:space-between;margin-top:8px"><div class="row" style="gap:4px">${dot("narration", "voz")}${dot("visuals", "recursos")}${dot("render", "render")}</div><span class="dim mono">${s.cost_usd ? usd(s.cost_usd) : ""}</span></div>
    ${s.status.render === "done" && ["completed", "failed"].includes(S.prod.production.status) ? `<div class="row" style="gap:6px;margin-top:8px"><button class="btn sm ghost" data-regen="${s.scene}" data-what="narration">Rehacer voz</button><button class="btn sm ghost" data-regen="${s.scene}" data-what="visuals">Rehacer imagen</button></div>` : ""}</div>`;
}

function costTable(obj) {
  const e = Object.entries(obj || {}).sort((a, b) => b[1] - a[1]);
  return e.length ? `<table>${e.map(([k, v]) => `<tr><td>${esc(k)}</td><td style="text-align:right">${usd(v)}</td></tr>`).join("")}</table>` : `<div class="muted">Sin costes todavía.</div>`;
}

function resultCard(o) {
  const d = o.delivery, q = o.quality || {}, f = d.files || {}, m = d.metadata || {};
  const dl = (id, label) => (id ? `<a class="btn sm" href="/api/assets/${id}/file?download=1">${label}</a>` : "");
  return `<div class="card result">
    <video controls preload="metadata" src="/api/assets/${f.video}/file" poster="/api/assets/${f.jpg}/file"></video>
    <div style="min-width:0">
      <div class="eyebrow">Documental entregado</div>
      <h2 style="font-size:20px;margin:4px 0 10px">${esc(m.title || "")}</h2>
      <div class="row" style="gap:6px;margin-bottom:10px">
        <span class="badge ${q.native_ratio === 1 ? "ok" : "warn"}">${esc(q.label || "")}</span>
        ${q.final_qc ? `<span class="badge ${q.final_qc.passed ? "ok" : "err"}">QC final ${q.final_qc.score}/100</span>` : ""}
        ${q.final_qc && q.final_qc.lufs != null ? `<span class="badge">${q.final_qc.lufs} LUFS</span>` : ""}
        ${q.visual_review ? `<span class="badge ${q.visual_review.ai_artifacts || q.visual_review.watermark ? "warn" : "ok"}">revisión visual ${q.visual_review.quality}/5</span>` : ""}
        ${q.subtitle_timing ? `<span class="badge">subtítulos: ${esc(Object.entries(q.subtitle_timing).map(([k, v]) => `${k} ×${v}`).join(", "))}</span>` : ""}
      </div>
      <div class="row" style="gap:6px">${dl(f.video, "Vídeo MP4")}${dl(f.srt, "Subtítulos SRT")}${dl(f.vtt, "VTT")}${dl(f.jpg, "Miniatura")}${dl(f.metadata, "Metadatos")}</div>
      <details style="margin-top:12px"><summary class="muted">Descripción para YouTube</summary><pre class="desc">${esc(m.description || "")}</pre></details>
    </div></div>`;
}

/* ------------------------------------------------------------------ library */
function libraryView() {
  const L = S.lib || { items: [], stats: {} }, st = L.stats;
  const pend = (S.acq || []).filter((a) => a.status === "pending");
  return `
  <div class="row" style="margin-bottom:16px">
    <input type="text" id="lq" placeholder="Busca por significado: «legionarios marchando», «ruinas del foro al atardecer»…" value="${esc(S.libQ || "")}" style="flex:1">
    <select id="lk" style="width:auto"><option value="">Todo</option>${["video", "image", "music", "sfx", "map", "animation", "texture", "model3d", "character", "set", "template"].map((k) => `<option ${S.libKind === k ? "selected" : ""}>${k}</option>`).join("")}</select>
    <button class="btn primary" id="lgo">Buscar</button>
  </div>
  <div class="grid g3" style="margin-bottom:16px">
    <div class="card stat"><span class="muted">Recursos</span><b>${st.n ?? 0}</b></div>
    <div class="card stat"><span class="muted">Usos acumulados</span><b>${st.uses ?? 0}</b></div>
    <div class="card stat"><span class="muted">Ahorro por reutilización</span><b>${usd(st.saved_usd)}</b></div>
  </div>
  ${L.items.length ? `<div class="assets">${L.items.map(libCard).join("")}</div>` : `<div class="empty">La biblioteca crece con cada producción: cada recurso descargado, generado o importado queda catalogado con su licencia.</div>`}
  <div class="grid g2" style="margin-top:18px">
    <div class="card"><h2>Importar recurso con licencia</h2>
      <div class="dim" style="font-size:12.5px;margin-bottom:10px">Para Envato Elements: descarga el recurso con tu suscripción, registra la licencia para el proyecto en Elements e impórtalo aquí con el código.</div>
      <div class="grid g2" style="gap:10px">
        <div class="field"><label>Archivo</label><input type="file" id="imf"></div>
        <div class="field"><label>Tipo</label><select id="imk">${["video", "image", "music", "sfx", "map", "texture", "model3d"].map((k) => `<option>${k}</option>`).join("")}</select></div>
        <div class="field"><label>Proveedor</label><select id="imp"><option value="envato_elements">Envato Elements</option><option value="user_upload">Propio</option><option value="other">Otro</option></select></div>
        <div class="field"><label>Licencia / código</label><input type="text" id="iml" placeholder="Código de licencia de Elements"></div>
        <div class="field"><label>Proyecto (licencia por proyecto)</label><select id="imj">${(S.projects || []).map((p) => `<option value="${p.id}">${esc(p.name.slice(0, 60))}</option>`).join("")}</select></div>
        <div class="field"><label>Etiquetas</label><input type="text" id="imt" placeholder="legión, marcha, niebla"></div>
        <div class="field"><label>Época</label><input type="text" id="ime" placeholder="Antigua Roma"></div>
        <div class="field"><label>Lugar</label><input type="text" id="imo" placeholder="Germania"></div>
      </div>
      <input type="hidden" id="imq" value="${esc(S.importQueue || "")}">
      <div class="row"><button class="btn primary" id="imgo">Importar</button><span id="improg" class="dim"></span></div>
    </div>
    <div class="card"><h2>Recursos pendientes de adquisición · ${pend.length}</h2>
      ${pend.length ? `<table><tr><th>Búsqueda</th><th>Proveedor</th><th></th></tr>${pend.map((a) => `<tr><td>${esc(a.query)}<div class="dim" style="font-size:11.5px">${esc(a.reason)}</div></td><td>${esc(a.provider)}</td>
        <td style="white-space:nowrap"><button class="btn sm" data-qimp="${a.id}" data-qq="${esc(a.query)}">Importar</button> <button class="btn sm ghost" data-qdis="${a.id}">Descartar</button></td></tr>`).join("")}</table>`
        : `<div class="muted">Nada pendiente. Cuando un agente quiera un recurso que solo puede obtenerse manualmente (p. ej. Envato Elements), aparecerá aquí.</div>`}
    </div>
  </div>`;
}

function libCard(a) {
  const visual = ["image", "map", "texture"].includes(a.kind);
  const media = visual ? `style="background-image:url('/api/library/${a.id}/file')"` : "";
  return `<div class="asset"><div class="thumb" ${media}>${a.kind === "video" || a.kind === "animation" ? `<video muted preload="metadata" src="/api/library/${a.id}/file#t=1"></video>` : ""}
      ${!visual && !["video", "animation"].includes(a.kind) ? `<span class="dim">♪ ${esc(a.kind)}</span>` : ""}<span class="badge kind">${esc(a.kind)}</span></div>
    <div class="meta"><div class="fn" title="${esc(a.description)}">${esc(a.description?.split(".")[0] || a.filename)}</div>
      <div class="row" style="gap:5px">${qBadge(a.quality_class)}<span class="badge">${esc(a.license)}</span>${a.score != null ? `<span class="badge info">${a.score}</span>` : ""}</div>
      <div class="dim" style="margin-top:6px">${esc(a.provider)} · ${a.usage_count} usos${a.era ? " · " + esc(a.era) : ""}${a.acquisition_cost_usd ? " · " + usd(a.acquisition_cost_usd) : ""}${a.project_scope.length ? " · limitado a proyecto" : ""}</div></div></div>`;
}

/* ------------------------------------------------------------------ providers */
function providersView() {
  const P = S.provs || { providers: [] }, B = S.budget || {}, C = S.pcheck;
  const caps = B.provider_caps_eur || {};
  return `
  <div class="grid g2" style="margin-bottom:16px">
    <div class="card"><h2>Presupuesto</h2>
      <div class="grid g2" style="gap:10px">
        <div class="field"><label>Mensual (€)</label><input type="number" id="bm" min="1" step="1" value="${B.monthly_eur ?? 150}"></div>
        <div class="field"><label>Máximo por documental (€)</label><input type="number" id="bp" min="1" step="1" value="${B.per_production_eur ?? 35}"></div>
        ${["anthropic", "openai", "elevenlabs", "runway", "render"].map((k) => `<div class="field"><label>Límite ${k} por documental (€)</label><input type="number" data-cap="${k}" min="0" step="0.5" value="${caps[k] ?? 0}"></div>`).join("")}
      </div>
      <label class="row" style="gap:8px;margin:4px 0 12px"><input type="checkbox" id="bvid" ${B.allow_video_generation !== false ? "checked" : ""}> Permitir vídeo IA (Runway) dentro de los límites</label>
      <div class="row"><button class="btn primary" id="bsave">Guardar presupuesto</button>
        <span class="dim">Este mes: ${(B.spent_eur ?? 0).toFixed(2)} € gastados · ${(B.reserved_usd ?? 0).toFixed(2)} USD reservados · quedan ${(B.remaining_eur ?? 0).toFixed(2)} €</span></div>
    </div>
    <div class="card"><h2>Conectividad</h2>
      <div class="muted" style="font-size:12.5px;margin-bottom:10px">Comprobación mínima por proveedor con endpoints gratuitos (modelos, cuota, saldo). No genera contenido ni consume créditos.</div>
      <button class="btn" id="pchk">Comprobar proveedores</button>
      ${C ? `<table style="margin-top:12px">${Object.entries(C).map(([k, v]) => `<tr><td><b>${esc(k)}</b></td><td><span class="badge ${v.ok ? "ok" : "err"}">${v.ok ? "operativo" : "sin conexión"}</span></td>
        <td class="dim" style="font-size:12px">${esc(v.ok ? [v.credits != null ? `créditos ${v.credits}` : "", v.chars_left != null ? `${v.chars_left} caracteres` : "", v.total != null ? `${v.total} resultados` : "", v.models ? `${v.models.length} modelos` : "", v.spanish_voices ? `${v.spanish_voices.length} voces ES` : ""].filter(Boolean).join(" · ") : (v.error || "").slice(0, 140))}</td></tr>`).join("")}</table>` : ""}
    </div>
  </div>
  <div class="provs">${P.providers.map((p) => `<div class="card prov ${p.configured ? "on" : ""}">
    <div class="row" style="justify-content:space-between"><b>${esc(p.label)}</b><span class="badge ${p.configured ? "ok" : ""}">${p.configured ? esc(p.source || "configurado") : "sin configurar"}</span></div>
    <div class="muted" style="font-size:12.5px;margin:6px 0 10px">${esc(p.unlocks)}</div>
    ${p.keyless ? `<div class="dim" style="font-size:12px">${p.env ? `Variable: ${esc(p.env)}` : "No requiere clave"}</div>` :
      `<div class="row"><input type="password" data-key="${p.id}" placeholder="${esc(p.env || "clave")}" autocomplete="off" style="flex:1"><button class="btn sm" data-save="${p.id}">Guardar</button>${p.source === "guardada (cifrada)" ? `<button class="btn sm ghost danger" data-rev="${p.id}">Quitar</button>` : ""}</div>`}
  </div>`).join("")}</div>
  <div class="dim" style="font-size:12px;margin-top:12px">Las claves se guardan cifradas (Fernet) y nunca se devuelven al navegador. Las variables de entorno del servidor también se reconocen.</div>`;
}

/* ------------------------------------------------------------------ bindings */
function bindProdView() {
  const on = (sel, ev, fn) => document.querySelectorAll(sel).forEach((el) => el.addEventListener(ev, fn));
  const bind = (id, fn) => { const el = $(id); if (el) el.onclick = fn; };
  const cmd = $("#pcmd");
  if (cmd) cmd.oninput = () => (S.draft = cmd.value);
  const keep = () => { if ($("#pres")) S.popts = { res: $("#pres").value, bud: +$("#pbud").value, burn: $("#pburn").checked, mode: $("#pmode").value }; };
  ["#pres", "#pbud", "#pburn", "#pmode"].forEach((id) => { const el = $(id); if (el) el.onchange = keep; });
  bind("#pest", async () => {
    if (!cmd.value.trim()) return toast("Escribe primero la instrucción", "err");
    keep();
    try { S.est = await api(`/api/productions/estimate?command=${encodeURIComponent(cmd.value)}`); render(); } catch (e) { toast(e.message, "err"); }
  });
  bind("#pgo", async () => {
    const btn = $("#pgo"); btn.disabled = true;
    try {
      const o = await api("/api/productions", { method: "POST", body: { command: cmd.value, budget_usd: +$("#pbud").value, mode: $("#pmode").value,
        overrides: { resolution: $("#pres").value, burn_subtitles: $("#pburn").checked } } });
      S.draft = ""; S.est = null;
      location.hash = `#/production/${o.production.id}`;
    } catch (e) { toast(e.message, "err"); btn.disabled = false; }
  });
  on("[data-pact]", "click", async (e) => {
    try { S.prod = await api(`/api/productions/${S.prod.production.id}/${e.currentTarget.dataset.pact}`, { method: "POST" }); render(); }
    catch (er) { toast(er.message, "err"); await refresh(); }
  });
  bind("#setbud", async () => {
    try { await api(`/api/productions/${S.prod.production.id}/budget`, { method: "POST", body: { budget_usd: +$("#newbud").value } }); toast("Presupuesto autorizado", "ok"); await refresh(); }
    catch (e) { toast(e.message, "err"); }
  });
  // library
  bind("#lgo", async () => { S.libQ = $("#lq").value; S.libKind = $("#lk").value; await refresh(); });
  const lq = $("#lq"); if (lq) lq.onkeydown = (e) => { if (e.key === "Enter") $("#lgo").click(); };
  on("[data-qdis]", "click", async (e) => { await api(`/api/acquisitions/${e.currentTarget.dataset.qdis}/dismiss`, { method: "POST" }); await refresh(); });
  on("[data-qimp]", "click", (e) => { $("#imq").value = e.currentTarget.dataset.qimp; $("#imt").value = e.currentTarget.dataset.qq; $("#imf").focus(); toast("Elige el archivo descargado y pulsa Importar"); });
  bind("#imgo", () => {
    const f = $("#imf").files[0];
    if (!f) return toast("Elige un archivo", "err");
    const q = new URLSearchParams({ filename: f.name, kind: $("#imk").value, provider: $("#imp").value, license: $("#iml").value || "user_owned",
      license_code: $("#iml").value, project_id: $("#imj").value || "", tags: $("#imt").value, era: $("#ime").value, location: $("#imo").value, queue_id: $("#imq").value });
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", `/api/library/import?${q}`);
    xhr.setRequestHeader("X-DV-CSRF", "1");
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) $("#improg").textContent = `${Math.round((e.loaded / e.total) * 100)}%`; };
    xhr.onload = async () => { if (xhr.status >= 300) toast(JSON.parse(xhr.responseText || "{}").error || "Error", "err"); else toast("Recurso catalogado en la biblioteca", "ok"); S.importQueue = ""; await refresh(); };
    xhr.send(f);
  });
  // providers
  on("[data-save]", "click", async (e) => {
    const id = e.currentTarget.dataset.save, v = document.querySelector(`[data-key="${id}"]`).value;
    try { await api(`/api/providers/${id}`, { method: "PUT", body: { secret: v } }); toast("Clave guardada cifrada", "ok"); await refresh(); } catch (er) { toast(er.message, "err"); }
  });
  on("[data-rev]", "click", async (e) => { await api(`/api/providers/${e.currentTarget.dataset.rev}`, { method: "DELETE" }); await refresh(); });
  bind("#pchk", async () => { $("#pchk").disabled = true; $("#pchk").textContent = "Comprobando…"; try { S.pcheck = await api("/api/providers/check", { method: "POST" }); } catch (e) { toast(e.message, "err"); } render(); });
  bind("#bsave", async () => {
    const caps = {}; document.querySelectorAll("[data-cap]").forEach((el) => (caps[el.dataset.cap] = +el.value));
    try { S.budget = await api("/api/budget", { method: "PUT", body: { monthly_eur: +$("#bm").value, per_production_eur: +$("#bp").value, provider_caps_eur: caps, allow_video_generation: $("#bvid").checked } }); S.popts = null; toast("Presupuesto guardado", "ok"); render(); }
    catch (e) { toast(e.message, "err"); }
  });
  on("[data-regen]", "click", async (e) => {
    const { regen, what } = e.currentTarget.dataset;
    try { S.prod = await api(`/api/productions/${S.prod.production.id}/scenes/${regen}/regenerate`, { method: "POST", body: { what } }); toast(`Escena ${regen}: regenerando ${what === "narration" ? "narración" : "recursos"}`, "ok"); render(); }
    catch (er) { toast(er.message, "err"); }
  });
}
