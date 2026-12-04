/* DerteVideos — AI Cinema Studio SPA (dependency-free). Core helpers, auth, routing, shell and the
   advanced manual editor. Autonomous-production screens live in production.js.
   All dynamic text goes through esc() before reaching innerHTML. */
"use strict";

const $ = (s, el = document) => el.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const fmtS = (s) => (s == null ? "—" : s >= 60 ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, "0")}` : `${(+s).toFixed(1)} s`);
const fmtB = (b) => (b > 1e9 ? (b / 1e9).toFixed(2) + " GB" : b > 1e6 ? (b / 1e6).toFixed(1) + " MB" : Math.round(b / 1e3) + " KB");
const usd = (v) => ((+v > 0 && +v < 0.01) ? "< $0.01" : `$${(+v || 0).toFixed(2)}`);
const ago = (iso) => { if (!iso) return ""; const d = (Date.now() - new Date(iso)) / 1000; return d < 60 ? "ahora" : d < 3600 ? `hace ${Math.round(d / 60)} min` : d < 86400 ? `hace ${Math.round(d / 3600)} h` : new Date(iso).toLocaleDateString("es-ES"); };

const S = { user: null, caps: null, projects: [], p: null, assets: [], tl: null, jobs: [], renders: [], blueprints: [], costs: null,
  lic: [], notes: [], sel: null, tab: "command", uploads: {}, lastBlueprint: null, view: "home" };

async function api(path, opts = {}) {
  const o = { method: opts.method || "GET", headers: { "X-DV-CSRF": "1" }, credentials: "same-origin" };
  if (opts.body !== undefined) { o.headers["Content-Type"] = "application/json"; o.body = JSON.stringify(opts.body); }
  const r = await fetch(path, o);
  let data = null;
  try { data = await r.json(); } catch { /* empty */ }
  if (!r.ok) { const e = new Error((data && data.error) || `Error ${r.status}`); e.status = r.status; e.data = data; throw e; }
  return data;
}

function toast(msg, kind = "", action) {
  const t = document.createElement("div");
  t.className = "t " + kind; t.setAttribute("role", kind === "err" ? "alert" : "status");
  t.textContent = msg;
  if (action) { const b = document.createElement("button"); b.className = "btn sm"; b.textContent = action.label; b.onclick = () => { action.run(); t.remove(); }; t.appendChild(b); }
  $("#toast").appendChild(t);
  setTimeout(() => t.remove(), action ? 15000 : 5200);
}

/* ------------------------------------------------------------------ routing */
function route() {
  const h = location.hash.replace(/^#\/?/, "");
  const parts = h.split("?")[0].split("/");
  return { name: parts[0] || "home", id: parts[1], tab: parts[2] };
}
window.addEventListener("hashchange", () => { closeSheet(true); load().then(() => window.scrollTo(0, 0)).catch((e) => toast(e.message, "err")); });

async function load() {
  if (!S.user) {
    try { S.user = await api("/api/auth/me"); } catch { S.user = null; }
  }
  if (!S.user) return renderAuth();
  if (!S.caps) S.caps = await api("/api/system/capabilities").catch(() => null);
  const r = route();
  if (r.name === "project" && r.id) {
    S.view = "project";
    liveDisconnect();
    S.tab = r.tab || "command";
    if (!S.p || S.p.id !== r.id) { S.sel = null; S.lastBlueprint = null; }
    await loadProject(r.id);
  } else if (r.name === "editor") {
    S.view = "editor"; S.p = null; liveDisconnect();
    S.projects = await api("/api/projects");
  } else {
    S.p = null;
    if (!["home", "create", "projects", "production", "watch", "library", "settings", "providers", "intel"].includes(r.name)) r.name = "home";
    await loadProdView(r);
  }
  S.notes = await api("/api/notifications").catch(() => S.notes || []);
  render();
}

async function loadProject(id) {
  try {
    const [p, assets, tl, jobs, renders, bps] = await Promise.all([
      api(`/api/projects/${id}`), api(`/api/projects/${id}/assets`), api(`/api/projects/${id}/timeline`),
      api(`/api/jobs?project_id=${id}`), api(`/api/projects/${id}/renders`), api(`/api/projects/${id}/blueprints`)]);
    Object.assign(S, { p, assets, tl, jobs, renders, blueprints: bps });
    if (S.tab === "costs") S.costs = await api(`/api/projects/${id}/costs`);
    if (S.tab === "assets") S.lic = await api(`/api/projects/${id}/licenses`);
  } catch (e) {
    if (e.status === 404) { toast("Proyecto no encontrado", "err"); location.hash = "#/editor"; }
    else throw e;
  }
}

/* ------------------------------------------------------------------ auth */
function renderAuth(mode = "login") {
  liveDisconnect();
  $("#app").innerHTML = `
  <div class="auth">
    <div class="auth-card">
      <div class="logo" aria-hidden="true"></div>
      <h1>DerteVideos</h1>
      <p class="lead">AI Cinema Studio · Una instrucción. Una producción completa.</p>
      <div class="seg" role="tablist" style="margin:18px 0 16px">
        <button type="button" role="tab" data-mode="login" class="${mode === "login" ? "on" : ""}" aria-selected="${mode === "login"}">Entrar</button>
        <button type="button" role="tab" data-mode="register" class="${mode === "register" ? "on" : ""}" aria-selected="${mode === "register"}">Crear cuenta</button></div>
      <form id="authf">
        ${mode === "register" ? `<div class="field"><label for="an">Nombre</label><input id="an" type="text" name="display_name" autocomplete="name"></div>` : ""}
        <div class="field"><label for="ae">Email</label><input id="ae" type="email" name="email" required autocomplete="email" inputmode="email" autocapitalize="off"></div>
        <div class="field"><label for="ap">Contraseña ${mode === "register" ? "(mín. 10 caracteres)" : ""}</label><input id="ap" type="password" name="password" required minlength="${mode === "register" ? 10 : 1}" autocomplete="${mode === "register" ? "new-password" : "current-password"}"></div>
        <button class="btn primary xl block" id="authgo">${mode === "register" ? "Crear cuenta" : "Entrar"}</button>
      </form>
    </div>
  </div>`;
  document.querySelectorAll("[data-mode]").forEach((b) => (b.onclick = () => renderAuth(b.dataset.mode)));
  $("#authf").onsubmit = async (ev) => {
    ev.preventDefault();
    const btn = $("#authgo"); if (btn.disabled) return; btn.disabled = true;
    const f = Object.fromEntries(new FormData(ev.target));
    try {
      await api(`/api/auth/${mode}`, { method: "POST", body: f });
      S.user = await api("/api/auth/me");
      location.hash = "#/"; load();
    } catch (e) { toast(e.message, "err"); btn.disabled = false; }
  };
}

/* ------------------------------------------------------------------ shell */
const TABS = [["command", "Comando IA"], ["assets", "Material"], ["editor", "Editor"], ["renders", "Render y calidad"], ["costs", "Costes"]];

function render() {
  let v;
  if (S.p) {
    const p = S.p;
    v = { title: esc(p.name), back: "#/editor", wide: true,
      actions: `<span class="pill">${usd(p.spent_usd)} / ${usd(p.budget_usd)}</span>`,
      html: `<div class="chips" style="margin-bottom:16px">${TABS.map(([k, l]) => `<a class="chip ${S.tab === k ? "on" : ""}" href="#/project/${p.id}/${k}">${l}</a>`).join("")}</div>
        <div class="legacy">${projectView()}</div>` };
  } else if (S.view === "editor") {
    v = { title: "Editor avanzado", back: "#/projects", wide: true, html: `<div class="legacy">${dashboard()}</div>` };
  } else {
    v = prodView();
  }
  $("#app").innerHTML = appShell(v);
  bindCommon();
  if (S.p) bindProject(); else if (S.view === "editor") bindDashboard(); else bindProdView();
  schedulePoll();
}

function bindCommon() {
  const b = $("#bell"); if (b) b.onclick = notesSheet;
}

/* ------------------------------------------------------------------ advanced editor: project list */
function dashboard() {
  const caps = S.caps || {};
  return `
  <p class="muted" style="margin-top:0">Monta a mano tu propio material con el timeline multipista. La producción autónoma no lo necesita.</p>
  <div class="grid editor-dash">
    <div>
      <div class="section-head"><h2>Proyectos</h2><span class="dim" style="font-size:12.5px">${caps.planner && caps.planner.claude ? "Planificador: Claude + reglas" : "Planificador: solo reglas"}</span></div>
      ${S.projects.length ? `<div class="list">${S.projects.map((p) => `
        <a class="list-row" href="#/project/${p.id}/command"><span class="grow"><span class="t" style="display:block">${esc(p.name)}</span>
          <span class="s" style="display:block">${p.asset_count} archivos · ${p.render_count} renders · ${ago(p.updated_at)}</span></span>
          <span class="badge">${p.mode === "autonomous" ? "autónomo" : "supervisado"}</span>${icon("chev", "chev sm")}</a>`).join("")}</div>`
        : `<div class="empty"><h3>Sin proyectos manuales</h3><p>Crea uno para subir tu material y montarlo.</p></div>`}
    </div>
    <div class="card">
      <h2>Nuevo proyecto</h2>
      <form id="newp">
        <div class="field"><label for="npn">Nombre</label><input id="npn" type="text" name="name" required placeholder="Lugares abandonados — TikTok"></div>
        <div class="grid g2" style="gap:10px">
          <div class="field"><label for="npb">Presupuesto máx. (USD)</label><input id="npb" type="number" name="budget_usd" value="5" min="0" step="0.5" inputmode="decimal"></div>
          <div class="field"><label for="npq">Calidad</label><select id="npq" name="quality_mode"><option value="economy">Económica</option><option value="balanced" selected>Equilibrada</option><option value="professional">Profesional</option><option value="maximum">Máxima</option></select></div>
        </div>
        <div class="field"><label for="npm">Modo</label><select id="npm" name="mode"><option value="supervised">Supervisado (apruebas el plan)</option><option value="autonomous">Autónomo (ejecuta directamente)</option></select></div>
        <button class="btn primary block">Crear proyecto</button>
      </form>
    </div>
  </div>`;
}

function bindDashboard() {
  const f = $("#newp");
  if (f) f.onsubmit = async (ev) => {
    ev.preventDefault();
    const d = Object.fromEntries(new FormData(f));
    d.budget_usd = +d.budget_usd;
    try { const p = await api("/api/projects", { method: "POST", body: d }); location.hash = `#/project/${p.id}/assets`; }
    catch (e) { toast(e.message, "err"); }
  };
}

/* ------------------------------------------------------------------ project */
function projectView() {
  return { command: commandTab, assets: assetsTab, editor: editorTab, renders: rendersTab, costs: costsTab }[S.tab]?.() || commandTab();
}

const ST = { ready: ["ok", "listo"], needs_llm: ["warn", "requiere Claude"], needs_input: ["warn", "falta material"] };
function statusBadge(st) {
  if (st && st.startsWith("planned")) return `<span class="badge plan">Fase ${esc(st.split(":")[1])}</span>`;
  const [k, l] = ST[st] || ["", st];
  return `<span class="badge ${k}">${esc(l)}</span>`;
}

const SECTION_LABEL = { script: "Guion", hook: "Gancho", narrative_structure: "Estructura narrativa", storyboard: "Storyboard", timeline: "Timeline",
  required_footage: "Material necesario", stock_searches: "Búsquedas de stock", generated_images: "Imágenes generadas", generated_animations: "Animaciones",
  voice_over: "Voz en off", music: "Música", sound_effects: "Efectos de sonido", subtitle_plan: "Subtítulos", transitions: "Transiciones",
  color_grading: "Etalonaje", thumbnail: "Miniatura", platform_versions: "Versiones por plataforma", metadata: "Metadatos", estimated_cost: "Coste estimado",
  estimated_time: "Tiempo estimado" };

function sectionBody(key, sec) {
  const v = sec.value;
  let html = "";
  if (v == null) html = "";
  else if (key === "storyboard" && Array.isArray(v)) html = v.map((s) => `<div>#${esc(s.scene)} · ${fmtS(s.start_s)}–${fmtS(s.end_s)} · ${esc(s.visual || "")} <span class="dim">${esc(s.source || "")}</span></div>`).join("");
  else if (key === "estimated_cost") html = `<b style="color:var(--text)">${usd(v.total)}</b> · ${Object.entries(v.lines).map(([k, x]) => `${esc(k)} ${usd(x)}`).join(" · ")}`;
  else if (key === "estimated_time") html = `~${fmtS(v.seconds)}`;
  else if (key === "platform_versions") html = v.map((x) => `${esc(x.platform)} · ${esc(x.aspect)} · ${esc(x.resolution)}`).join("<br>");
  else if (typeof v === "string") html = esc(v);
  else if (Array.isArray(v)) html = v.map((x) => esc(typeof x === "string" ? x : JSON.stringify(x))).join("<br>");
  else html = Object.entries(v).map(([k, x]) => `<div><span class="dim">${esc(k)}:</span> ${esc(typeof x === "object" ? JSON.stringify(x) : x)}</div>`).join("");
  return html + (sec.note ? `<div class="dim" style="margin-top:4px">${esc(sec.note)}</div>` : "");
}

const STAGES = [["Investigación", "research"], ["Guion", "script"], ["Storyboard", "storyboard"], ["Material", "assets"], ["Voz", "voice_over"],
  ["Edición", "edit"], ["Animación", "anim"], ["Sonido", "music"], ["Color", "color"], ["Render", "render"], ["Control calidad", "qc"],
  ["Plataformas", "platforms"], ["Publicación", "publish"]];

function stageState(key, bp) {
  const sec = bp && bp.sections;
  const running = S.jobs.some((j) => ["queued", "running"].includes(j.status));
  const renderJobs = S.jobs.filter((j) => j.type === "render");
  switch (key) {
    case "research": return sec && sec.script.status === "ready" && bp.request && S.caps?.planner?.claude ? "done" : "planned";
    case "script": case "storyboard": case "voice_over": case "music":
      return !sec ? "" : sec[key].status === "ready" ? "done" : sec[key].status.startsWith("planned") ? "planned" : "";
    case "assets": return S.assets.some((a) => a.origin === "upload") ? "done" : "";
    case "edit": return S.tl && S.tl.timeline.tracks[0].clips.length ? "done" : S.jobs.some((j) => ["auto_edit", "execute_blueprint"].includes(j.type) && j.status === "running") ? "active" : "";
    case "anim": case "color": case "publish": return "planned";
    case "render": return renderJobs.some((j) => ["queued", "running"].includes(j.status)) ? "active" : S.renders.length ? "done" : "";
    case "qc": return S.renders.some((r) => r.qc_report && r.qc_report.score != null) ? "done" : running ? "" : "";
    case "platforms": return new Set(S.renders.map((r) => r.preset.split("/")[0])).size > 1 ? "done" : "";
  }
  return "";
}

function commandTab() {
  const bp = S.lastBlueprint || (S.blueprints[0] && { blueprint_id: S.blueprints[0].id, blueprint: S.blueprints[0].blueprint, planner: S.blueprints[0].planner, status: S.blueprints[0].status });
  const b = bp && bp.blueprint;
  const examples = ["Crea un TikTok de 30 segundos con música y subtítulos. guion: Tres lugares abandonados que nadie se atreve a visitar.",
    "Quita los primeros 3 segundos", "Hazlo 5 segundos más corto", "Mueve la segunda escena al principio", "Pon los subtítulos arriba"];
  return `
  <div class="card command">
    <h2>Centro de mando</h2>
    <textarea id="cmd" placeholder="Describe el vídeo o el cambio: «Crea un TikTok de 45 segundos sobre el Imperio Romano, tono cinematográfico, subtítulos…» o «Quita los primeros 3 segundos»"></textarea>
    <div class="actions">
      <label class="row" style="margin:0;gap:8px"><input type="checkbox" id="execnow" ${S.p.mode === "autonomous" ? "checked disabled" : ""}> Ejecutar sin esperar aprobación</label>
      <button class="btn primary" id="send">Enviar instrucción</button>
    </div>
    <div class="examples">${examples.map((e) => `<button class="chip" data-ex="${esc(e)}">${esc(e.length > 60 ? e.slice(0, 58) + "…" : e)}</button>`).join("")}</div>
    <div class="dim" style="margin-top:12px;font-size:12px">Planificador: ${S.caps?.planner?.claude ? `Claude (${esc(S.caps.planner.claude_model)}) para la parte creativa + reglas deterministas para parámetros.` : "reglas deterministas. Sin ANTHROPIC_API_KEY no se generan guiones: inclúyelo con «guion: …»."}</div>
  </div>
  <div class="card" style="margin-top:16px">
    <h2>Pipeline de producción</h2>
    <div class="pipeline">${STAGES.map(([l, k]) => { const s = stageState(k, b); return `<div class="stage ${s}"><div class="dot"></div>${l}</div>`; }).join("")}</div>
    <div class="dim" style="font-size:12px">Puntos discontinuos: etapas de fases futuras de la hoja de ruta, aún no ejecutables.</div>
  </div>
  ${b ? `
  <div class="card" style="margin-top:16px">
    <div class="row" style="justify-content:space-between;margin-bottom:12px">
      <h2 style="margin:0">Blueprint de producción <span class="badge" style="margin-left:6px">${esc(bp.planner)}</span> <span class="badge">${esc(bp.status || "proposed")}</span></h2>
      <div class="row">
        ${(bp.status || "proposed") === "proposed" ? `<button class="btn" data-bp="reject">Rechazar</button><button class="btn primary" data-bp="approve" ${b.executable ? "" : "disabled"}>Aprobar y producir</button>` : ""}
      </div>
    </div>
    ${b.llm_error ? `<div class="badge err" style="margin-bottom:10px">Claude no disponible: ${esc(b.llm_error)}</div>` : ""}
    ${!b.executable ? `<div class="badge warn" style="margin-bottom:10px">Sube al menos un vídeo o imagen en «Material» para poder ejecutarlo.</div>` : ""}
    ${b.publish ? `<div class="badge plan" style="margin-bottom:10px">Publicación solicitada en ${esc((b.publish.destinations || []).join(", ") || "—")}${b.publish.schedule ? " · " + esc(b.publish.schedule) : ""}: ${esc(b.publish.note)}</div>` : ""}
    <div class="bp-sections">${b.order.map((k) => `<div class="bp-sec ${["script", "storyboard"].includes(k) ? "full" : ""}"><div class="head">${esc(SECTION_LABEL[k] || k)} ${statusBadge(b.sections[k].status)}</div><div class="body">${sectionBody(k, b.sections[k])}</div></div>`).join("")}</div>
  </div>` : ""}
  ${jobsCard(5)}`;
}

function jobsCard(limit = 30) {
  const jobs = S.jobs.slice(0, limit);
  if (!jobs.length) return "";
  const lbl = { ingest_asset: "Análisis", auto_edit: "Edición auto", render: "Render", tts: "Voz", execute_blueprint: "Producción" };
  const cls = { succeeded: "ok", failed: "err", running: "info", queued: "", cancelled: "plan" };
  return `<div class="card" style="margin-top:16px"><h2>Trabajos</h2>${jobs.map((j) => `
    <div class="job">
      <div><b>${esc(lbl[j.type] || j.type)}</b><div class="dim mono">${esc(j.id.slice(4, 12))}</div></div>
      <div><div class="muted">${esc(j.stage)}${j.error ? ` — <span style="color:var(--err)">${esc(j.error.slice(0, 220))}</span>` : ""}</div>
        ${["running", "queued"].includes(j.status) ? `<div class="bar" style="margin-top:6px"><i style="width:${Math.round(j.progress * 100)}%"></i></div>` : ""}</div>
      <div><span class="badge ${cls[j.status]}">${esc(j.status)}</span></div>
      <div>${["running", "queued"].includes(j.status) ? `<button class="btn sm" data-job="${j.id}" data-act="cancel">Cancelar</button>` : ["failed", "cancelled"].includes(j.status) ? `<button class="btn sm" data-job="${j.id}" data-act="retry">Reintentar</button>` : ""}</div>
    </div>`).join("")}</div>`;
}

/* ------------------------------------------------------------------ assets */
function assetsTab() {
  const ups = Object.entries(S.uploads);
  return `
  <div class="card">
    <h2>Subir material</h2>
    <label class="drop" id="drop">Arrastra vídeos, imágenes o audio aquí, o haz clic para elegir.<br><span class="dim" style="font-size:12px">Para música, incluye «music» en el nombre del archivo. Al subir declaras que tienes derecho a usar el material.</span>
      <input type="file" id="file" multiple hidden accept="video/*,image/*,audio/*"></label>
    <div class="uploads">${ups.map(([n, u]) => `<div class="up"><span style="width:200px" class="mono">${esc(n)}</span><div class="bar"><i style="width:${u}%"></i></div><span>${u}%</span></div>`).join("")}</div>
  </div>
  ${S.assets.length ? `<div class="assets">${S.assets.filter((a) => a.origin !== "render").map(assetCard).join("")}</div>` : `<div class="empty" style="margin-top:16px">Sin material todavía.</div>`}
  ${S.lic.length ? `<div class="card" style="margin-top:16px"><h2>Registro de licencias</h2><table><tr><th>Archivo</th><th>Proveedor</th><th>Licencia</th><th>Estado</th><th>Fecha</th></tr>
    ${S.lic.map((l) => `<tr><td>${esc(l.filename || "(eliminado)")}</td><td>${esc(l.provider)}</td><td>${esc(l.license_type)}</td><td><span class="badge">${esc(l.license_status)}</span></td><td class="dim">${ago(l.created_at)}</td></tr>`).join("")}</table></div>` : ""}`;
}

function qBadge(q) {
  if (!q) return "";
  const m = { native_4k: ["ok", "4K nativo"], "1440p": ["ok", "1440p"], "1080p": ["info", "1080p"], "720p": ["warn", "720p"], sd: ["err", "SD"] };
  const [k, l] = m[q] || ["", q];
  return `<span class="badge ${k}">${l}</span>`;
}

function assetCard(a) {
  const pending = a.kind === "other" && !a.duration_s && S.jobs.some((j) => j.type === "ingest_asset" && j.payload.asset_id === a.id && ["queued", "running"].includes(j.status));
  const thumb = a.has_thumb ? `style="background-image:url('/api/assets/${a.id}/thumb')"` : "";
  const add = ["video", "image"].includes(a.kind) ? `<button class="btn sm" data-add="${a.id}" data-track="V1">+ V1</button>` : a.kind === "audio" ? `<button class="btn sm" data-add="${a.id}" data-track="A1" data-role="voiceover">+ Voz</button><button class="btn sm" data-add="${a.id}" data-track="A2" data-role="music">+ Música</button>` : "";
  return `<div class="asset"><div class="thumb" ${thumb}><span class="badge kind">${esc(pending ? "analizando…" : a.kind)}</span>${a.has_thumb ? "" : esc(a.kind === "audio" ? "♪ audio" : "")}</div>
    <div class="meta"><div class="fn" title="${esc(a.filename)}">${esc(a.filename)}</div>
      <div class="row" style="gap:6px">${qBadge(a.quality_class)}${a.duration_s ? `<span class="badge">${fmtS(a.duration_s)}</span>` : ""}${a.width ? `<span class="dim">${a.width}×${a.height}</span>` : ""}</div>
      <div class="dim" style="margin:6px 0">${fmtB(a.size_bytes)}${a.analysis.silence_ratio != null ? ` · silencio ${Math.round(a.analysis.silence_ratio * 100)}%` : ""}${a.analysis.shots ? ` · ${a.analysis.shots.length} planos` : ""}</div>
      <div class="row" style="gap:6px">${add}<button class="btn sm danger" data-del="${a.id}">Eliminar</button></div></div></div>`;
}

function uploadFiles(files) {
  for (const f of files) {
    const xhr = new XMLHttpRequest();
    S.uploads[f.name] = 0;
    xhr.open("PUT", `/api/projects/${S.p.id}/assets?filename=${encodeURIComponent(f.name)}`);
    xhr.setRequestHeader("X-DV-CSRF", "1");
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) { S.uploads[f.name] = Math.round((e.loaded / e.total) * 100); updateUploads(); } };
    xhr.onload = async () => {
      delete S.uploads[f.name];
      if (xhr.status >= 300) toast(`${f.name}: ${JSON.parse(xhr.responseText || "{}").error || xhr.status}`, "err");
      else toast(`${f.name} subido; analizando…`, "ok");
      await refresh();
    };
    xhr.onerror = () => { delete S.uploads[f.name]; toast(`${f.name}: error de red`, "err"); render(); };
    xhr.send(f);
  }
  render();
}
function updateUploads() { if (S.tab === "assets") { const box = $(".uploads"); if (box) box.innerHTML = Object.entries(S.uploads).map(([n, u]) => `<div class="up"><span style="width:200px" class="mono">${esc(n)}</span><div class="bar"><i style="width:${u}%"></i></div><span>${u}%</span></div>`).join(""); } }

/* ------------------------------------------------------------------ editor */
function editorTab() {
  const T = S.tl.timeline, dur = Math.max(S.tl.duration, 1);
  const layout = Object.fromEntries(S.tl.layout.map((l) => [l.clip_id, l.start]));
  const pps = Math.max(28, Math.min(160, 900 / dur));
  const width = Math.ceil(dur * pps) + 40;
  const aName = (id) => (S.assets.find((a) => a.id === id) || {}).filename || id;
  const ticks = [];
  const step = dur > 120 ? 30 : dur > 40 ? 10 : dur > 12 ? 2 : 1;
  for (let t = 0; t <= dur; t += step) ticks.push(`<span style="left:${t * pps}px">${fmtS(t)}</span>`);
  const trackRow = (tr) => `<div class="track"><div class="tname"><b>${esc(tr.id)}</b><span class="dim">${esc(tr.role)}</span>
      <div class="tools">${["muted", "hidden", "locked"].filter((k) => tr.kind === "video" || k !== "hidden").map((k) => `<button class="${tr[k] ? "on" : ""}" data-tt="${tr.id}" data-k="${k}">${{ muted: "M", hidden: "H", locked: "L" }[k]}</button>`).join("")}</div></div>
    <div class="lane" style="min-width:${width}px">${tr.clips.map((c) => { const st = tr.id === "V1" ? layout[c.id] : c.start; const d = c.out_s - c.in_s;
      return `<div class="clip ${tr.kind === "audio" ? (tr.role === "music" ? "music" : "audio") : ""} ${S.sel && S.sel.clip === c.id ? "sel" : ""}" data-clip="${c.id}" data-tr="${tr.id}" style="left:${st * pps}px;width:${Math.max(6, d * pps - 2)}px" title="${esc(aName(c.asset_id))}">${esc(c.label || aName(c.asset_id))}</div>`; }).join("")}</div></div>`;
  const sel = S.sel && T.tracks.find((t) => t.id === S.sel.track)?.clips.find((c) => c.id === S.sel.clip);
  const selAsset = sel && S.assets.find((a) => a.id === sel.asset_id);
  const lastRender = S.renders[0];
  let viewer = `<span class="dim">Selecciona un clip para previsualizarlo</span>`;
  if (selAsset && selAsset.kind === "video") viewer = `<video id="pv" controls muted preload="metadata" src="/api/assets/${selAsset.id}/${selAsset.has_proxy ? "proxy" : "file"}#t=${sel.in_s},${sel.out_s}"></video>`;
  else if (selAsset && selAsset.kind === "image") viewer = `<img src="/api/assets/${selAsset.id}/file" alt="">`;
  else if (selAsset && selAsset.kind === "audio") viewer = `<audio controls src="/api/assets/${selAsset.id}/file#t=${sel.in_s},${sel.out_s}"></audio>`;
  else if (lastRender) viewer = `<video controls preload="metadata" src="/api/assets/${lastRender.output_asset_id}/file"></video>`;
  return `
  <div class="editor">
    <div>
      <div class="viewer">${viewer}</div>
      <div class="timeline">
        <div class="row" style="justify-content:space-between;margin-bottom:6px">
          <div class="muted">v${S.tl.version} · ${fmtS(S.tl.duration)} · ${esc(T.settings.aspect)} · ${esc(T.settings.resolution)} · ${T.settings.fps} fps</div>
          <div class="row"><button class="btn sm" id="autoedit">Edición automática</button><button class="btn sm primary" id="rendernow" ${T.tracks[0].clips.length ? "" : "disabled"}>Renderizar</button></div>
        </div>
        <div class="ruler" style="min-width:${width}px">${ticks.join("")}</div>
        ${T.tracks.map(trackRow).join("")}
        <div class="track"><div class="tname"><b>SUB</b><span class="dim">${T.subtitle_style.enabled ? "activos" : "ocultos"}</span></div>
          <div class="lane" style="min-width:${width}px">${T.cues.map((c) => `<div class="clip cue" style="left:${c.start * pps}px;width:${Math.max(6, (c.end - c.start) * pps - 2)}px" title="${esc(c.text)}">${esc(c.text)}</div>`).join("")}</div></div>
        ${T.tracks[0].clips.length ? "" : `<div class="empty" style="margin-top:12px">Timeline vacío: añade clips desde «Material» o usa «Edición automática».</div>`}
      </div>
    </div>
    <div class="grid" style="align-content:start">
      <div class="card inspector">
        <h2>Inspector</h2>
        ${sel ? `<div class="kv">
          <span class="muted">Clip</span><span class="mono">${esc(sel.label || aName(sel.asset_id))}</span>
          <span class="muted">Entrada (s)</span><input type="number" step="0.1" min="0" id="cin" value="${sel.in_s}">
          <span class="muted">Salida (s)</span><input type="number" step="0.1" min="0" id="cout" value="${sel.out_s}">
          <span class="muted">Duración</span><span>${fmtS(sel.out_s - sel.in_s)}</span>
          ${S.sel.track === "V1" ? `<span class="muted">Corte</span><span><input type="number" step="0.1" id="cat" value="${((layout[sel.id] || 0) + (sel.out_s - sel.in_s) / 2).toFixed(1)}" style="width:80px;display:inline-block"> <button class="btn sm" id="csplit">Dividir</button></span>` : ""}
        </div>
        <div class="row" style="margin-top:12px;gap:6px">
          <button class="btn sm" id="ctrim">Aplicar recorte</button>
          ${S.sel.track === "V1" ? `<button class="btn sm" data-mv="-1">← Antes</button><button class="btn sm" data-mv="1">Después →</button>` : ""}
          <button class="btn sm danger" id="cdel">Quitar</button>
        </div>` : `<div class="muted">Haz clic en un clip del timeline.</div>`}
      </div>
      <div class="card">
        <h2>Formato</h2>
        <div class="grid g3" style="gap:8px">
          <select id="saspect">${["9:16", "16:9", "1:1", "4:5"].map((x) => `<option ${x === T.settings.aspect ? "selected" : ""}>${x}</option>`).join("")}</select>
          <select id="sres">${["720p", "1080p", "4k"].map((x) => `<option ${x === T.settings.resolution ? "selected" : ""}>${x}</option>`).join("")}</select>
          <select id="sfps">${[24, 25, 30, 50, 60].map((x) => `<option ${x === T.settings.fps ? "selected" : ""}>${x}</option>`).join("")}</select>
        </div>
      </div>
      <div class="card">
        <h2>Subtítulos</h2>
        <textarea id="script" rows="4" placeholder="Pega el guion: se reparte en subtítulos cortos a lo largo del vídeo (sin ASR, timing proporcional)."></textarea>
        <div class="row" style="margin-top:8px;justify-content:space-between">
          <select id="spos" style="width:auto">${[["bottom", "Abajo"], ["center", "Centro"], ["top", "Arriba"]].map(([k, l]) => `<option value="${k}" ${T.subtitle_style.position === k ? "selected" : ""}>${l}</option>`).join("")}</select>
          <button class="btn sm" id="gencues">Generar subtítulos</button>
        </div>
      </div>
      <div class="card"><h2>Historial</h2><div class="history">${S.tl.history.map((h) => `<div><b>v${h.version}</b> <span class="badge">${esc(h.author)}</span> <span class="muted">${esc(h.note)}</span><div class="dim">${ago(h.created_at)}</div></div>`).join("")}</div></div>
    </div>
  </div>`;
}

async function op(body, okMsg) {
  try {
    await api(`/api/projects/${S.p.id}/timeline/ops`, { method: "POST", body: { ...body, base_version: S.tl.version } });
    if (okMsg) toast(okMsg, "ok");
  } catch (e) { toast(e.status === 409 ? "El timeline cambió; recargando" : e.message, "err"); }
  await refresh();
}

/* ------------------------------------------------------------------ renders */
function rendersTab() {
  const T = S.tl.timeline;
  return `
  <div class="card">
    <h2>Nuevo render</h2>
    <div class="row">
      <select id="raspect" style="width:auto">${["9:16", "16:9", "1:1", "4:5"].map((x) => `<option ${x === T.settings.aspect ? "selected" : ""}>${x}</option>`).join("")}</select>
      <select id="rres" style="width:auto">${["720p", "1080p", "4k"].map((x) => `<option ${x === T.settings.resolution ? "selected" : ""}>${x}</option>`).join("")}</select>
      <select id="rplat" style="width:auto"><option value="">Genérico</option><option value="tiktok">TikTok</option><option value="youtube_shorts">YouTube Shorts</option><option value="instagram_reels">Instagram Reels</option><option value="youtube">YouTube</option></select>
      <button class="btn primary" id="rgo" ${T.tracks[0].clips.length ? "" : "disabled"}>Renderizar timeline v${S.tl.version}</button>
      <span class="dim">Se renderiza en el servidor: puedes cerrar la pestaña y te avisaremos.</span>
    </div>
  </div>
  ${jobsCard()}
  <h2 style="font-size:15px;margin:22px 0 12px">Vídeos renderizados</h2>
  ${S.renders.length ? S.renders.map((r) => {
    const q = r.quality_report, qc = r.qc_report, srt = S.assets.find((a) => a.kind === "subtitle" && a.filename === (r.filename || "").replace(".mp4", ".srt"));
    return `<div class="card render" style="margin-bottom:14px">
      <video controls preload="metadata" src="/api/assets/${r.output_asset_id}/file"></video>
      <div>
        <div class="row" style="justify-content:space-between"><b>${esc(r.filename)}</b><span class="dim">${ago(r.created_at)}</span></div>
        <div class="row" style="gap:6px;margin:10px 0">
          <span class="badge ${q.native ? "ok" : "warn"}">${esc(q.label)}</span>
          <span class="badge ${qc.passed ? "ok" : "err"}">QC ${qc.score}/100</span>
          <span class="badge">${esc(r.preset)}</span><span class="badge">timeline v${r.timeline_version}</span>
          ${qc.measured.integrated_lufs != null ? `<span class="badge">${qc.measured.integrated_lufs} LUFS</span>` : ""}
          ${r.size_bytes ? `<span class="badge">${fmtB(r.size_bytes)}</span>` : ""}
        </div>
        ${qc.findings.length ? `<ul class="findings">${qc.findings.map((f) => `<li><span class="badge ${f.level === "error" ? "err" : "warn"}">${esc(f.level)}</span> ${esc(f.message)}</li>`).join("")}</ul>` : `<div class="muted">Sin incidencias en los controles realizados.</div>`}
        <div class="dim" style="font-size:12px;margin:8px 0">No comprobado aún: ${esc(qc.not_checked.join("; "))}</div>
        <div class="row"><a class="btn sm" href="/api/assets/${r.output_asset_id}/file?download=1">Descargar MP4</a>${srt ? `<a class="btn sm" href="/api/assets/${srt.id}/file?download=1">Descargar SRT</a>` : ""}</div>
      </div></div>`; }).join("") : `<div class="empty">Aún no hay renders.</div>`}`;
}

function costsTab() {
  const c = S.costs;
  if (!c) return `<div class="muted">Cargando…</div>`;
  const pct = Math.min(100, (c.spent_usd / (c.budget_usd || 1)) * 100);
  return `<div class="grid g2">
    <div class="card"><h2>Presupuesto</h2><div class="stat"><b>${usd(c.spent_usd)} <span class="muted" style="font-size:14px">de ${usd(c.budget_usd)}</span></b></div>
      <div class="bar" style="margin:12px 0"><i style="width:${pct}%"></i></div>
      <div class="row"><input type="number" id="budget" value="${c.budget_usd}" min="0" step="0.5" style="width:120px"><button class="btn sm" id="savebudget">Guardar presupuesto</button></div>
      <div class="dim" style="font-size:12px;margin-top:10px">Ningún trabajo se ejecuta si su coste estimado supera el presupuesto restante.</div></div>
    <div class="card"><h2>Desglose</h2>${c.breakdown.length ? `<table><tr><th>Categoría</th><th>Tipo</th><th>Importe</th><th>N</th></tr>${c.breakdown.map((b) => `<tr><td>${esc(b.category)}</td><td>${b.kind === "actual" ? "real" : "estimado"}</td><td>${usd(b.total)}</td><td>${b.n}</td></tr>`).join("")}</table>` : `<div class="muted">Sin costes registrados.</div>`}</div>
    <div class="card" style="grid-column:1/-1"><h2>Tabla de precios (configurable)</h2><table><tr><th>Concepto</th><th>USD</th></tr>${Object.entries(c.prices).map(([k, v]) => `<tr><td class="mono">${esc(k)}</td><td>${v}</td></tr>`).join("")}</table>
      <div class="dim" style="font-size:12px;margin-top:8px">Supuestos editables con DV_PRICE_TABLE_JSON. Revísalos con los precios vigentes de cada proveedor.</div></div>
  </div>`;
}

/* ------------------------------------------------------------------ bindings */
function bindProject() {
  const on = (sel, ev, fn) => document.querySelectorAll(sel).forEach((el) => el.addEventListener(ev, fn));
  on("[data-ex]", "click", (e) => { $("#cmd").value = e.currentTarget.dataset.ex; $("#cmd").focus(); });
  const send = $("#send");
  if (send) send.onclick = async () => {
    const text = $("#cmd").value.trim();
    if (!text) return;
    send.disabled = true;
    try {
      const r = await api(`/api/projects/${S.p.id}/command`, { method: "POST", body: { command: text, execute: $("#execnow").checked } });
      if (r.type === "edit") toast(`${r.summary} → timeline v${r.timeline_version}`, "ok");
      else { S.lastBlueprint = { ...r, status: r.job_id ? "approved" : "proposed" }; toast(r.job_id ? "Plan aprobado: producción en marcha" : "Blueprint listo para revisar", "ok"); }
      $("#cmd").value = "";
    } catch (e) { toast(e.message, "err"); }
    send.disabled = false;
    await refresh();
  };
  on("[data-bp]", "click", async (e) => {
    const bp = S.lastBlueprint || { blueprint_id: S.blueprints[0].id };
    try {
      await api(`/api/projects/${S.p.id}/blueprints/${bp.blueprint_id}/${e.currentTarget.dataset.bp}`, { method: "POST" });
      S.lastBlueprint = null;
      toast(e.currentTarget.dataset.bp === "approve" ? "Producción en marcha" : "Plan rechazado", "ok");
    } catch (er) { toast(er.message, "err"); }
    await refresh();
  });
  on("[data-job]", "click", async (e) => {
    const { job, act } = e.currentTarget.dataset;
    try { await api(`/api/jobs/${job}/${act}`, { method: "POST" }); } catch (er) { toast(er.message, "err"); }
    await refresh();
  });
  // assets
  const drop = $("#drop");
  if (drop) {
    $("#file").onchange = (e) => uploadFiles(e.target.files);
    drop.ondragover = (e) => { e.preventDefault(); drop.classList.add("over"); };
    drop.ondragleave = () => drop.classList.remove("over");
    drop.ondrop = (e) => { e.preventDefault(); drop.classList.remove("over"); uploadFiles(e.dataTransfer.files); };
  }
  on("[data-add]", "click", (e) => { const d = e.currentTarget.dataset; op({ op: "add", asset_id: d.add, track: d.track, role: d.role }, "Añadido al timeline"); });
  on("[data-del]", "click", async (e) => {
    if (!confirm("¿Eliminar este archivo del proyecto?")) return;
    try { await api(`/api/assets/${e.currentTarget.dataset.del}`, { method: "DELETE" }); } catch (er) { toast(er.message, "err"); }
    await refresh();
  });
  // editor
  on("[data-clip]", "click", (e) => { S.sel = { clip: e.currentTarget.dataset.clip, track: e.currentTarget.dataset.tr }; render(); });
  on("[data-tt]", "click", (e) => { const d = e.currentTarget.dataset; const tr = S.tl.timeline.tracks.find((t) => t.id === d.tt); op({ op: "track", track: d.tt, [d.k]: !tr[d.k] }); });
  on("[data-mv]", "click", (e) => { const clips = S.tl.timeline.tracks[0].clips; const i = clips.findIndex((c) => c.id === S.sel.clip); op({ op: "move", clip_id: S.sel.clip, index: i + +e.currentTarget.dataset.mv }); });
  const bind = (id, fn) => { const el = $(id); if (el) el.onclick = fn; };
  bind("#ctrim", () => op({ op: "trim", track: S.sel.track, clip_id: S.sel.clip, in_s: +$("#cin").value, out_s: +$("#cout").value }, "Recorte aplicado"));
  bind("#csplit", () => op({ op: "split", track: S.sel.track, clip_id: S.sel.clip, at: +$("#cat").value }, "Clip dividido"));
  bind("#cdel", () => { const s = S.sel; S.sel = null; op({ op: "remove", track: s.track, clip_id: s.clip }, "Clip quitado"); });
  bind("#gencues", () => op({ op: "cues_from_script", script: $("#script").value }, "Subtítulos generados"));
  ["#saspect", "#sres", "#sfps"].forEach((id) => { const el = $(id); if (el) el.onchange = () => op({ op: "settings", aspect: $("#saspect").value, resolution: $("#sres").value, fps: +$("#sfps").value }); });
  const spos = $("#spos"); if (spos) spos.onchange = () => op({ op: "subtitle_style", style: { position: spos.value } });
  bind("#autoedit", async () => {
    const d = prompt("Duración objetivo en segundos", String(Math.round(S.tl.duration) || 30));
    if (!d) return;
    const T = S.tl.timeline;
    try { await api(`/api/projects/${S.p.id}/auto-edit`, { method: "POST", body: { duration_s: +d, aspect: T.settings.aspect, resolution: T.settings.resolution, fps: T.settings.fps } }); toast("Edición automática en cola", "ok"); }
    catch (e) { toast(e.message, "err"); }
    await refresh();
  });
  const doRender = async (body) => {
    try { const r = await api(`/api/projects/${S.p.id}/render`, { method: "POST", body }); toast(`Render en cola · coste estimado ${usd(r.estimate.render_cpu + r.estimate.storage + r.estimate.egress)}`, "ok"); }
    catch (e) { toast(e.message, "err"); }
    await refresh();
  };
  bind("#rendernow", () => doRender({}));
  bind("#rgo", () => doRender({ aspect: $("#raspect").value, resolution: $("#rres").value, platform: $("#rplat").value || undefined }));
  bind("#savebudget", async () => { try { await api(`/api/projects/${S.p.id}`, { method: "PATCH", body: { budget_usd: +$("#budget").value } }); toast("Presupuesto guardado", "ok"); } catch (e) { toast(e.message, "err"); } await refresh(); });
}

/* ------------------------------------------------------------------ polling (SSE covers the live studio; this is the safety net) */
let pollTimer = null;
async function refresh() {
  if (S.p) await loadProject(S.p.id);
  else if (S.view === "editor") S.projects = await api("/api/projects");
  else await loadProdView(route());
  render();
}
function schedulePoll() {
  clearTimeout(pollTimer);
  const editorActive = S.p && S.jobs.some((j) => ["queued", "running"].includes(j.status));
  const homeActive = S.view === "home" && (S.prods || []).some((p) => ["planning", "running", "assembling"].includes(p.status));
  const prodLive = S.view === "production" && S.prod && ["planning", "running", "assembling"].includes(S.prod.production.status);
  const sseOk = prodLive && S.live?.connected;
  const delay = editorActive ? 1500 : prodLive ? (sseOk ? 20000 : 4000) : homeActive ? 6000 : 15000;
  pollTimer = setTimeout(async () => {
    if (document.hidden) return schedulePoll();
    const typing = document.activeElement && ["TEXTAREA", "INPUT", "SELECT"].includes(document.activeElement.tagName);
    const playing = [...document.querySelectorAll("video,audio")].some((m) => !m.paused);
    if (Object.keys(S.uploads).length || (S.p && (typing || playing))) return schedulePoll();
    const before = (S.notes || []).filter((n) => !n.read_at).length;
    S.notes = await api("/api/notifications").catch(() => S.notes);
    const after = (S.notes || []).filter((n) => !n.read_at);
    if (after.length > before && after[0].link !== location.hash) toast(after[0].title, "ok", after[0].link ? { label: "Abrir", run: () => (location.hash = after[0].link) } : null);
    try {
      if (S.p) { if (editorActive) { await loadProject(S.p.id); render(); return; } }
      else if (prodLive) { await liveRefresh(); }
      else if (homeActive && !sheetOpen() && !typing) { await loadProdView(route()); softRender(); }
      else if (after.length > before) { const d = $("#bell"); if (d && !d.querySelector(".dot")) d.insertAdjacentHTML("beforeend", '<span class="dot"></span>'); }
    } catch { /* transient */ }
    schedulePoll();
  }, delay);
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && S.user && S.view === "production") liveRefresh(); });

/* ------------------------------------------------------------------ PWA: service worker + update prompt */
if ("serviceWorker" in navigator && location.protocol === "https:" || location.hostname === "localhost") {
  window.addEventListener("load", () => {
    navigator.serviceWorker?.register("/sw.js").then((reg) => {
      const prompt = (w) => toast("Hay una nueva versión de DerteVideos", "", { label: "Actualizar", run: () => w.postMessage("skip-waiting") });
      if (reg.waiting && navigator.serviceWorker.controller) prompt(reg.waiting);
      reg.addEventListener("updatefound", () => { const w = reg.installing; w?.addEventListener("statechange", () => { if (w.state === "installed" && navigator.serviceWorker.controller) prompt(w); }); });
    }).catch(() => {});
    let reloaded = false;
    navigator.serviceWorker?.addEventListener("controllerchange", () => { if (!reloaded) { reloaded = true; location.reload(); } });
  });
}

load().catch((e) => { $("#app").innerHTML = `<div class="auth"><div class="auth-card"><h1>No se pudo cargar</h1><p class="muted">${esc(e.message)}</p><button class="btn primary block" onclick="location.reload()">Reintentar</button></div></div>`; });
